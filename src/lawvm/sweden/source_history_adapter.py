"""Sweden-to-substrate source-history crosswalk.

The Swedish frontend has a source family whose publication/version shape is
different from the Finnish XML/corrigendum lane: SFS ids, RK current records,
official PDF manifestations, and an explicit amendment register.  This module
projects that typed frontend evidence into the substrate source-history owner.
It never parses text, chooses legal meaning, or emits replay operations.

The caller supplies the commitments produced by the Sweden acquisition and
extraction owners.  Missing commitments are a typed construction error rather
than an inferred hash or a fallback to rendered text.
"""

from dataclasses import dataclass, replace
from enum import StrEnum
from typing import ClassVar

from lawvm.core.promotion_chain_carriers.hashing import is_content_hash
from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.roots import leaf_hash
from lawvm.substrate.source import (
    Availability,
    CorrigendumKind,
    ExtractionCorrectionAssertion,
    KeeperCorrectionEvent,
    LegalEffect,
    Locator,
    OfficialCorrigendumEvent,
    SourceManifestation,
    SourceRecord,
)
from lawvm.substrate.source_history import (
    AvailabilityEvent,
    DesignationAction,
    ManifestationDesignationEvent,
    ManifestationObservationEvent,
    SourceAccount,
    SourceCorrectionClosure,
    SourceCorrectionEvent,
    SourceCorrectionRecord,
    SourceChange,
    SourceCurrentnessResult,
    SourceCurrentnessStatus,
    SourceDerivedArtifact,
    SourceHistoryBundle,
    SourceHistoryPolicy,
    SourceHistoryProductionAdapter,
    SourceHistoryResidual,
    SourceInvalidationPlan,
    SourcePolicyMode,
    SourceRecomputeClass,
    SourceEvent,
    SourceSelectionResult,
    SourceSelectionStatus,
    SourceUnitDeltaAccount,
    SourceUnitCoordinate,
    SourceUnitRevision,
    UnitCorrespondence,
    UnitDeltaRelation,
    UnitRevisionDesignationEvent,
    assess_source_correction,
    assess_source_delta,
    check_source_correction_closure,
    compare_bundle_currentness,
    compare_source_currentness,
    compute_source_invalidation_plan,
    build_source_history_production_adapter,
    freeze_bundle,
    select_sources,
    source_change_from_correction,
    source_change_from_delta,
)
from lawvm.substrate.source_account_checker import (
    SourceAccountCheckInput,
    SourceAccountCheckCode,
    SourceAccountCheckIssue,
    SourceAccountCheckResult,
    SourceAccountCheckStatus,
    SourceAccountExpectedUniverse,
    check_source_account,
)
from lawvm.sweden.fetch import SESourceBundle

class SESourceHistoryAdapterError(ValueError):
    """A typed Sweden source-history crosswalk failure."""


class SESourceHistoryQualificationStatus(StrEnum):
    """Qualification state for the deliberately narrow Sweden crosswalk."""

    QUALIFIED_SINGLE_VERSION = "qualified_single_version"
    QUALIFIED_MULTI_VERSION = "qualified_multi_version"
    BLOCKED_MULTI_VERSION = "blocked_multi_version"
    BLOCKED_CORRIGENDUM_EFFECT = "blocked_corrigendum_effect"


class SESourceHistoryBlockerCode(StrEnum):
    """Closed blocker vocabulary for unsupported source-history shapes."""

    MULTI_VERSION_REGISTER_UNREPRESENTED = "se_source_history_multi_version_unrepresented"
    MULTI_VERSION_REGISTER_INCOMPLETE = "se_source_history_multi_version_register_incomplete"
    CORRIGENDUM_EFFECT_UNRESOLVED = "se_source_history_corrigendum_effect_unresolved"
    REVALIDATION_UNRESOLVED = "se_source_history_revalidation_unresolved"


@dataclass(frozen=True, slots=True)
class SESourceHistoryBlocker:
    """Evidence that the one-version adapter cannot claim complete history."""

    code: SESourceHistoryBlockerCode
    subject: str
    detail: str
    evidence_refs: tuple[str, ...] = ()

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not isinstance(self.code, SESourceHistoryBlockerCode):
            raise TypeError("code must be SESourceHistoryBlockerCode")
        if (
            type(self.subject) is not str
            or not self.subject.strip()
            or self.subject != self.subject.strip()
        ):
            raise SESourceHistoryAdapterError(
                "blocker.subject must be non-empty stripped text"
            )
        if (
            type(self.detail) is not str
            or not self.detail.strip()
            or self.detail != self.detail.strip()
        ):
            raise SESourceHistoryAdapterError(
                "blocker.detail must be non-empty stripped text"
            )
        if type(self.evidence_refs) is not tuple or any(
            type(value) is not str or not value.strip() or value != value.strip()
            for value in self.evidence_refs
        ):
            raise SESourceHistoryAdapterError("blocker.evidence_refs must be stripped text")

    @property
    def blocker_id(self) -> str:
        return leaf_hash("se_source_history_blocker", self.to_canonical_dict())

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "code": self.code.value,
            "subject": self.subject,
            "detail": self.detail,
            "evidence_refs": list(self.evidence_refs),
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


class SESourceHistoryTransitionKind(StrEnum):
    """Typed source-history transition supplied by the Sweden owner.

    These are source/evidence events only.  In particular, an official
    corrigendum is retained as a correction witness and never lowered to a
    legal operation by this adapter.
    """

    KEEPER_REPUBLICATION = "keeper_republication"
    EXTRACTION_REVISION = "extraction_revision"
    OFFICIAL_CORRIGENDUM = "official_corrigendum"


@dataclass(frozen=True, slots=True)
class SESourceHistoryTransition:
    """Explicit witness for one adjacent Sweden source-version transition."""

    kind: SESourceHistoryTransitionKind
    reason: str
    relation: UnitDeltaRelation = UnitDeltaRelation.REPLACED
    legal_effect: LegalEffect = LegalEffect.EVIDENCE_ONLY
    instrument_ref: str = ""
    effect_from: str = ""
    reviewed: bool = False
    corrigendum_kind: CorrigendumKind = CorrigendumKind.TEXT_FIX
    source_evidence_refs: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.kind, SESourceHistoryTransitionKind):
            raise TypeError("transition.kind must be SESourceHistoryTransitionKind")
        if not isinstance(self.relation, UnitDeltaRelation):
            raise TypeError("transition.relation must be UnitDeltaRelation")
        if not isinstance(self.legal_effect, LegalEffect):
            raise TypeError("transition.legal_effect must be LegalEffect")
        if not isinstance(self.corrigendum_kind, CorrigendumKind):
            raise TypeError("transition.corrigendum_kind must be CorrigendumKind")
        if type(self.reason) is not str or not self.reason.strip() or self.reason != self.reason.strip():
            raise SESourceHistoryAdapterError("transition.reason must be non-empty stripped text")
        if type(self.instrument_ref) is not str or self.instrument_ref != self.instrument_ref.strip():
            raise SESourceHistoryAdapterError("transition.instrument_ref must be stripped text")
        if type(self.effect_from) is not str or self.effect_from != self.effect_from.strip():
            raise SESourceHistoryAdapterError("transition.effect_from must be stripped text")
        if type(self.reviewed) is not bool:
            raise TypeError("transition.reviewed must be bool")
        if type(self.source_evidence_refs) is not tuple or any(
            type(value) is not str or not value.strip() or value != value.strip()
            for value in self.source_evidence_refs
        ):
            raise SESourceHistoryAdapterError(
                "transition.source_evidence_refs must be stripped text"
            )


class SESourceCorrectionVerticalResidualCode(StrEnum):
    """Blockers owned by the bounded three-vertical SM6 ledger."""

    REQUIRED_KIND_MISSING = "se_source_correction_vertical_required_kind_missing"
    UNKNOWN_KIND = "se_source_correction_vertical_unknown_kind"
    CLOSURE_MISSING = "se_source_correction_vertical_closure_missing"
    REVALIDATION_PLAN_MISSING = "se_source_correction_vertical_revalidation_plan_missing"


@dataclass(frozen=True, slots=True)
class SESourceCorrectionVerticalResidual:
    """A retained vertical-account gap; never an authority signal."""

    code: SESourceCorrectionVerticalResidualCode
    subject: str
    detail: str
    evidence_refs: tuple[str, ...] = ()

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not isinstance(self.code, SESourceCorrectionVerticalResidualCode):
            raise TypeError("vertical residual code must be closed")
        _require_text(self.subject, "vertical residual subject")
        _require_text(self.detail, "vertical residual detail")
        if type(self.evidence_refs) is not tuple or any(
            type(value) is not str or not value.strip() or value != value.strip()
            for value in self.evidence_refs
        ):
            raise SESourceHistoryAdapterError(
                "vertical residual evidence_refs must be stripped text"
            )
        object.__setattr__(self, "evidence_refs", tuple(sorted(set(self.evidence_refs))))

    @property
    def residual_id(self) -> str:
        return leaf_hash("se_source_correction_vertical_residual", self.to_canonical_dict())

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "code": self.code.value,
            "subject": self.subject,
            "detail": self.detail,
            "evidence_refs": list(self.evidence_refs),
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class SESourceCorrectionVerticalRow:
    """One correction event joined to its delta assessment and revalidation plan."""

    correction_event_id: str
    delta_account_id: str
    kind: SESourceHistoryTransitionKind | None
    change_id: str
    plan_id: str | None
    from_manifestation_id: str
    to_manifestation_id: str
    legal_effect: str
    effect_from: str
    instrument_ref: str
    reviewed: bool
    recompute_class: SourceRecomputeClass
    source_evidence_refs: tuple[str, ...] = ()
    residuals: tuple[SourceHistoryResidual, ...] = ()

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        for field_name in (
            "correction_event_id",
            "delta_account_id",
            "change_id",
            "from_manifestation_id",
            "to_manifestation_id",
        ):
            _require_hash(getattr(self, field_name), field_name)
        if self.kind is not None and not isinstance(
            self.kind, SESourceHistoryTransitionKind
        ):
            raise TypeError("vertical row kind must be a known transition kind or None")
        if self.plan_id is not None:
            _require_hash(self.plan_id, "plan_id")
        _require_text(self.legal_effect, "vertical row legal_effect")
        if type(self.effect_from) is not str or self.effect_from != self.effect_from.strip():
            raise SESourceHistoryAdapterError(
                "vertical row effect_from must be stripped text"
            )
        if type(self.instrument_ref) is not str or self.instrument_ref != self.instrument_ref.strip():
            raise SESourceHistoryAdapterError(
                "vertical row instrument_ref must be stripped text"
            )
        if type(self.reviewed) is not bool:
            raise TypeError("vertical row reviewed must be bool")
        if not isinstance(self.recompute_class, SourceRecomputeClass):
            raise TypeError("vertical row recompute_class must be SourceRecomputeClass")
        if type(self.source_evidence_refs) is not tuple or any(
            type(value) is not str or not value.strip() or value != value.strip()
            for value in self.source_evidence_refs
        ):
            raise SESourceHistoryAdapterError(
                "vertical row source_evidence_refs must be stripped text"
            )
        if type(self.residuals) is not tuple or any(
            type(value) is not SourceHistoryResidual for value in self.residuals
        ):
            raise TypeError("vertical row residuals must be SourceHistoryResidual values")
        object.__setattr__(
            self,
            "source_evidence_refs",
            tuple(sorted(set(self.source_evidence_refs))),
        )
        object.__setattr__(
            self,
            "residuals",
            tuple(sorted(self.residuals, key=lambda value: value.residual_id)),
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "correction_event_id": self.correction_event_id,
            "delta_account_id": self.delta_account_id,
            "kind": self.kind.value if self.kind is not None else None,
            "change_id": self.change_id,
            "plan_id": self.plan_id,
            "from_manifestation_id": self.from_manifestation_id,
            "to_manifestation_id": self.to_manifestation_id,
            "legal_effect": self.legal_effect,
            "effect_from": self.effect_from,
            "instrument_ref": self.instrument_ref,
            "reviewed": self.reviewed,
            "recompute_class": self.recompute_class.value,
            "source_evidence_refs": list(self.source_evidence_refs),
            "residuals": [item.to_canonical_dict() for item in self.residuals],
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class SESourceCorrectionVerticalQualification:
    """Total, non-authorizing account for the three SM6 correction verticals.

    The report joins each existing substrate correction record to its typed
    delta assessment and dependency invalidation plan.  It does not create a
    second source account and it never lowers a correction into legal replay.
    """

    rows: tuple[SESourceCorrectionVerticalRow, ...]
    missing_kinds: tuple[SESourceHistoryTransitionKind, ...] = ()
    residuals: tuple[SESourceCorrectionVerticalResidual, ...] = ()
    source_residuals: tuple[SourceHistoryResidual, ...] = ()

    REQUIRED_KINDS: ClassVar[tuple[SESourceHistoryTransitionKind, ...]] = (
        SESourceHistoryTransitionKind.KEEPER_REPUBLICATION,
        SESourceHistoryTransitionKind.EXTRACTION_REVISION,
        SESourceHistoryTransitionKind.OFFICIAL_CORRIGENDUM,
    )
    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.rows) is not tuple or any(
            type(value) is not SESourceCorrectionVerticalRow for value in self.rows
        ):
            raise TypeError("vertical rows must be exactly typed tuple")
        if len({item.correction_event_id for item in self.rows}) != len(self.rows):
            raise ValueError("vertical rows must contain one row per correction event")
        if type(self.missing_kinds) is not tuple or any(
            not isinstance(value, SESourceHistoryTransitionKind)
            for value in self.missing_kinds
        ):
            raise TypeError("missing_kinds must contain transition kinds")
        if len(set(self.missing_kinds)) != len(self.missing_kinds):
            raise ValueError("missing_kinds must not repeat a transition kind")
        if any(value not in self.REQUIRED_KINDS for value in self.missing_kinds):
            raise ValueError("missing_kinds contains an unknown required kind")
        if type(self.residuals) is not tuple or any(
            type(value) is not SESourceCorrectionVerticalResidual
            for value in self.residuals
        ):
            raise TypeError("vertical residuals must be exactly typed tuple")
        if type(self.source_residuals) is not tuple or any(
            type(value) is not SourceHistoryResidual for value in self.source_residuals
        ):
            raise TypeError("source residuals must be exactly typed tuple")
        object.__setattr__(
            self,
            "rows",
            tuple(sorted(self.rows, key=lambda value: value.correction_event_id)),
        )
        object.__setattr__(
            self,
            "missing_kinds",
            tuple(sorted(set(self.missing_kinds), key=lambda value: value.value)),
        )
        object.__setattr__(
            self,
            "residuals",
            tuple(sorted(self.residuals, key=lambda value: value.residual_id)),
        )
        object.__setattr__(
            self,
            "source_residuals",
            tuple(sorted({value.residual_id: value for value in self.source_residuals}.values(), key=lambda value: value.residual_id)),
        )

    @property
    def qualified(self) -> bool:
        return not self.missing_kinds and not self.residuals and not self.source_residuals and all(
            row.plan_id is not None for row in self.rows
        )

    @property
    def report_id(self) -> str:
        return leaf_hash("se_source_correction_vertical_qualification", self.to_canonical_dict())

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.se_source_correction_vertical_qualification.internal.v1",
            "required_kinds": [item.value for item in self.REQUIRED_KINDS],
            "rows": [item.to_canonical_dict() for item in self.rows],
            "missing_kinds": [item.value for item in self.missing_kinds],
            "residuals": [item.to_canonical_dict() for item in self.residuals],
            "source_residuals": [item.to_canonical_dict() for item in self.source_residuals],
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


class SESourceCorrectionVerticalStrictError(SESourceHistoryAdapterError):
    """Strict mode rejected an incomplete three-vertical correction account."""

    def __init__(self, report: SESourceCorrectionVerticalQualification) -> None:
        if type(report) is not SESourceCorrectionVerticalQualification:
            raise TypeError("strict error requires a vertical qualification report")
        self.report = report
        super().__init__(
            "SM6 correction vertical qualification is blocked: "
            + ", ".join(
                item.code.value for item in report.residuals
            )
            + ("; missing=" + ",".join(item.value for item in report.missing_kinds) if report.missing_kinds else "")
        )


def _require_hash(value: str, field_name: str) -> str:
    if type(value) is not str or not is_content_hash(value):
        raise SESourceHistoryAdapterError(
            f"{field_name} must be a lowercase sha256 content hash"
        )
    return value


def _require_text(value: str, field_name: str) -> str:
    if type(value) is not str or not value.strip() or value != value.strip():
        raise SESourceHistoryAdapterError(f"{field_name} must be non-empty stripped text")
    return value


def qualify_se_source_correction_verticals(
    account: SourceAccount,
    closure: SourceCorrectionClosure,
    invalidation_plans: tuple[SourceInvalidationPlan, ...]
    | list[SourceInvalidationPlan],
    *,
    strict: bool = False,
) -> SESourceCorrectionVerticalQualification:
    """Account for keeper, extraction, and official correction verticals.

    This is a composition seam over the substrate's existing correction,
    delta, closure, and dependency owners.  It deliberately does not infer a
    kind from bytes, text, labels, or a rendered current surface.  An unknown
    account kind, missing closure edge, or missing revalidation plan remains a
    typed residual.  ``strict`` rejects the report only after retaining it on
    :class:`SESourceCorrectionVerticalStrictError`; it never grants replay or
    source authority.
    """

    if type(account) is not SourceAccount:
        raise TypeError("account must be exactly SourceAccount")
    if type(closure) is not SourceCorrectionClosure:
        raise TypeError("closure must be exactly SourceCorrectionClosure")
    if type(invalidation_plans) not in {tuple, list} or any(
        type(item) is not SourceInvalidationPlan for item in invalidation_plans
    ):
        raise TypeError(
            "invalidation_plans must contain exactly SourceInvalidationPlan values"
        )
    plans = tuple(invalidation_plans)
    plan_by_change = {item.change_id: item for item in plans}
    vertical_residuals: list[SESourceCorrectionVerticalResidual] = []
    source_residuals: list[SourceHistoryResidual] = []
    rows: list[SESourceCorrectionVerticalRow] = []
    observed_kinds: set[SESourceHistoryTransitionKind] = set()

    for correction in sorted(
        account.corrections,
        key=lambda item: item.correction_event_id,
    ):
        assessment = assess_source_correction(account, correction)
        source_residuals.extend(assessment.residuals)
        kind = next(
            (
                value
                for value in SESourceHistoryTransitionKind
                if value.value == correction.correction_kind
            ),
            None,
        )
        if kind is None:
            vertical_residuals.append(
                SESourceCorrectionVerticalResidual(
                    SESourceCorrectionVerticalResidualCode.UNKNOWN_KIND,
                    correction.correction_event_id,
                    "source account correction kind is outside the Sweden three-vertical vocabulary",
                    correction.source_evidence_refs,
                )
            )
        else:
            observed_kinds.add(kind)
        if correction.correction_event_id not in closure.correction_event_ids:
            vertical_residuals.append(
                SESourceCorrectionVerticalResidual(
                    SESourceCorrectionVerticalResidualCode.CLOSURE_MISSING,
                    correction.correction_event_id,
                    "correction record is not present in the total source correction closure",
                    correction.source_evidence_refs,
                )
            )
        plan = plan_by_change.get(assessment.assessment_id())
        if plan is None:
            vertical_residuals.append(
                SESourceCorrectionVerticalResidual(
                    SESourceCorrectionVerticalResidualCode.REVALIDATION_PLAN_MISSING,
                    correction.correction_event_id,
                    "correction assessment has no dependency-directed revalidation plan",
                    correction.source_evidence_refs,
                )
            )
        row = SESourceCorrectionVerticalRow(
            correction_event_id=correction.correction_event_id,
            delta_account_id=correction.delta_account_id,
            kind=kind,
            change_id=assessment.assessment_id(),
            plan_id=plan.plan_id() if plan is not None else None,
            from_manifestation_id=correction.from_manifestation_id,
            to_manifestation_id=correction.to_manifestation_id,
            legal_effect=correction.legal_effect,
            effect_from=correction.effect_from,
            instrument_ref=correction.instrument_ref,
            reviewed=correction.reviewed,
            recompute_class=assessment.recompute_class,
            source_evidence_refs=correction.source_evidence_refs,
            residuals=assessment.residuals,
        )
        rows.append(row)

    missing_kinds = tuple(
        kind for kind in SESourceCorrectionVerticalQualification.REQUIRED_KINDS
        if kind not in observed_kinds
    )
    for kind in missing_kinds:
        vertical_residuals.append(
            SESourceCorrectionVerticalResidual(
                SESourceCorrectionVerticalResidualCode.REQUIRED_KIND_MISSING,
                account.records[0].source_record_id() if account.records else "se:source-account",
                f"source correction account has no {kind.value} transition witness",
            )
        )
    report = SESourceCorrectionVerticalQualification(
        rows=tuple(rows),
        missing_kinds=missing_kinds,
        residuals=tuple(vertical_residuals),
        source_residuals=tuple(source_residuals),
    )
    if strict and not report.qualified:
        raise SESourceCorrectionVerticalStrictError(report)
    return report


def _correspondence_rationale_code(
    transition: SESourceHistoryTransition,
) -> str:
    """Return a stable token while retaining prose reason on correction evidence.

    ``UnitCorrespondence.rationale_code`` is an identity-bearing token, not a
    free-form explanation.  The transition's human-readable ``reason`` is
    already carried by the typed correction/event records; deriving this code
    from the closed kind/relation vocabulary avoids whitespace normalization or
    silently dropping that witness.
    """

    return (
        "se.source_history."
        f"{transition.kind.value}.{transition.relation.value}"
    )


@dataclass(frozen=True, slots=True)
class SESourceHistoryInput:
    """Typed commitments supplied by the Swedish acquisition/extraction owners."""

    bundle: SESourceBundle
    raw_witness_hash: str
    semantic_text_hash: str
    structure_root: str
    fetched_at: str
    locator: str
    source_anchor_hash: str
    availability: Availability = Availability.AVAILABLE_IN_EXTERNAL_ARCHIVE
    extraction_profile_id: str = "se.official_pdf.reviewed.v1"
    extraction_basis: str = "se_official_pdf"
    media_type: str = "application/pdf"

    def __post_init__(self) -> None:
        if type(self.bundle) is not SESourceBundle:
            raise TypeError("bundle must be exactly SESourceBundle")
        _require_hash(self.raw_witness_hash, "raw_witness_hash")
        _require_hash(self.semantic_text_hash, "semantic_text_hash")
        _require_hash(self.structure_root, "structure_root")
        _require_text(self.fetched_at, "fetched_at")
        _require_text(self.locator, "locator")
        _require_text(self.extraction_profile_id, "extraction_profile_id")
        _require_text(self.extraction_basis, "extraction_basis")
        _require_text(self.media_type, "media_type")
        if not isinstance(self.availability, Availability):
            raise TypeError("availability must be Availability")
        _require_hash(self.source_anchor_hash, "source_anchor_hash")


@dataclass(frozen=True, slots=True)
class SESourceHistoryVersionInput:
    """One typed Sweden manifestation/reading plus its prior transition.

    The tuple passed to :func:`build_se_source_history_versions` is ordered by
    the caller's source-account chronology.  No chronology, identity, or
    legal effect is inferred from source text or a rendered current surface.
    """

    source_input: SESourceHistoryInput
    transition: SESourceHistoryTransition | None = None

    def __post_init__(self) -> None:
        if type(self.source_input) is not SESourceHistoryInput:
            raise TypeError("version.source_input must be exactly SESourceHistoryInput")
        if self.transition is not None and type(self.transition) is not SESourceHistoryTransition:
            raise TypeError(
                "version.transition must be SESourceHistoryTransition or None"
            )


@dataclass(frozen=True, slots=True)
class SESourceHistoryProjection:
    """One non-authorizing Sweden source-history projection."""

    account: SourceAccount
    policy: SourceHistoryPolicy
    selection: SourceSelectionResult
    bundle: SourceHistoryBundle | None
    source_record_id: str
    manifestation_id: str
    coordinate_id: str
    revision_id: str
    qualification_status: SESourceHistoryQualificationStatus = (
        SESourceHistoryQualificationStatus.QUALIFIED_SINGLE_VERSION
    )
    blockers: tuple[SESourceHistoryBlocker, ...] = ()

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    @property
    def qualified(self) -> bool:
        """Whether this narrow adapter has no unsupported history shape."""

        return (
            self.qualification_status
            in {
                SESourceHistoryQualificationStatus.QUALIFIED_SINGLE_VERSION,
                SESourceHistoryQualificationStatus.QUALIFIED_MULTI_VERSION,
            }
            and self.selection.status is SourceSelectionStatus.SELECTED
            and self.bundle is not None
            and not self.blockers
        )


@dataclass(frozen=True, slots=True)
class SESourceHistoryQualification:
    """Bounded, non-authorizing qualification report for a Sweden account.

    The account checker, correction closure, currentness comparison, and
    dependency revalidation plans remain separate observations.  Combining
    them here is only a frontend wiring seam; it does not turn any result into
    source, replay, or mutation authority.
    """

    account_check: SourceAccountCheckResult
    correction_closure: SourceCorrectionClosure
    production_adapter: SourceHistoryProductionAdapter | None = None
    currentness: SourceCurrentnessResult | None = None
    invalidation_plans: tuple[SourceInvalidationPlan, ...] = ()
    correction_verticals: SESourceCorrectionVerticalQualification | None = None
    blockers: tuple[SESourceHistoryBlocker, ...] = ()

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    @property
    def qualified(self) -> bool:
        return (
            self.account_check.valid()
            and self.correction_closure.closed()
            and (
                self.currentness is None
                or self.currentness.status is SourceCurrentnessStatus.EXACT_CURRENT
            )
            and all(not plan.residuals for plan in self.invalidation_plans)
            and not self.blockers
        )


def _metadata_root(bundle: SESourceBundle) -> str:
    record = bundle.source_record
    metadata: dict[str, JsonValue] = {
        "sfs_id": record.sfs_id,
        "title": record.title,
        "act_type": record.act_type,
        "issued_date": record.issued_date,
        "published_date": record.published_date,
        "amended_through_sfs": record.amended_through_sfs,
        "source_text_kind": record.source_text_kind,
        "source_confidence": record.source_confidence.value,
        "amendment_register": [
            {
                "base_sfs_id": item.base_sfs_id,
                "amending_sfs_id": item.amending_sfs_id,
                "effective_date": item.effective_date,
            }
            for item in record.amendment_register
        ],
    }
    return leaf_hash("se_source_history_metadata", metadata)


def build_se_source_history(
    source_input: SESourceHistoryInput,
    *,
    corpus_version: str,
) -> SESourceHistoryProjection:
    """Build and select a Sweden source account from typed frontend facts.

    The resulting account is deliberately one-record/one-coordinate for this
    first cross-family qualification lane.  A multi-act SFS corpus must add
    explicit coordinates and designation events rather than widening this
    adapter implicitly.
    """

    if type(source_input) is not SESourceHistoryInput:
        raise TypeError("source_input must be exactly SESourceHistoryInput")
    _require_text(corpus_version, "corpus_version")
    record_data = source_input.bundle.source_record
    if not record_data.sfs_id.strip():
        raise SESourceHistoryAdapterError("Swedish source record has no SFS identifier")

    blockers: tuple[SESourceHistoryBlocker, ...] = ()
    if record_data.amendment_register or record_data.amended_through_sfs:
        blockers = (
            SESourceHistoryBlocker(
                code=SESourceHistoryBlockerCode.MULTI_VERSION_REGISTER_UNREPRESENTED,
                subject=record_data.sfs_id,
                detail=(
                    "the Sweden source record advertises amendment history, but this "
                    "qualification adapter admits only one explicit source version; "
                    "supply versioned coordinates, revisions, and designation events"
                ),
                evidence_refs=(f"se:sfs:{record_data.sfs_id}", source_input.locator),
            ),
        )

    record = SourceRecord(
        jurisdiction="se",
        keeper="swedish_sfs",
        logical_kind="official_pdf",
        logical_key=record_data.sfs_id,
        work_id_hint=record_data.sfs_id,
    )
    manifestation = SourceManifestation(
        source_record_id=record.source_record_id(),
        raw_witness_hash=source_input.raw_witness_hash,
        media_type=source_input.media_type,
        fetched_at=source_input.fetched_at,
        locator=Locator("url", source_input.locator),
        availability=source_input.availability,
    )
    coordinate = SourceUnitCoordinate(
        source_record_id=record.source_record_id(),
        work_id=f"se:{record_data.sfs_id}",
        unit_kind="statute",
        unit_key=record_data.sfs_id,
        source_role="enacted",
    )
    revision = SourceUnitRevision(
        coordinate_id=coordinate.coordinate_id(),
        manifestation_id=manifestation.manifestation_id(),
        extraction_profile_id=source_input.extraction_profile_id,
        semantic_text_hash=source_input.semantic_text_hash,
        structure_root=source_input.structure_root,
        semantic_metadata_root=_metadata_root(source_input.bundle),
        source_anchor_hash=source_input.source_anchor_hash,
        extraction_basis=source_input.extraction_basis,
        source_evidence_refs=(
            f"se:sfs:{record_data.sfs_id}",
            source_input.locator,
        ),
    )
    events = (
        ManifestationObservationEvent(
            1,
            record.source_record_id(),
            manifestation.manifestation_id(),
            source_evidence_refs=(source_input.locator,),
        ),
        ManifestationDesignationEvent(
            2,
            source_input.fetched_at,
            "se:sfs:keeper",
            record.source_record_id(),
            DesignationAction.DESIGNATE,
            manifestation.manifestation_id(),
            source_evidence_refs=(f"se:sfs:{record_data.sfs_id}",),
        ),
        UnitRevisionDesignationEvent(
            3,
            source_input.fetched_at,
            "se:sfs:extraction",
            coordinate.coordinate_id(),
            DesignationAction.DESIGNATE,
            revision.revision_id(),
            source_evidence_refs=(source_input.locator,),
        ),
        AvailabilityEvent(
            4,
            source_input.fetched_at,
            "se:sfs:archive",
            manifestation.manifestation_id(),
            source_input.availability,
            source_evidence_refs=(source_input.locator,),
        ),
    )
    account = SourceAccount(
        records=(record,),
        manifestations=(manifestation,),
        coordinates=(coordinate,),
        revisions=(revision,),
        events=events,
    )
    policy = SourceHistoryPolicy(
        policy_id="se:sfs:official-current.v1",
        mode=SourcePolicyMode.LATEST_DESIGNATED,
        trusted_manifestation_authorities=("se:sfs:keeper",),
        trusted_unit_authorities=("se:sfs:extraction",),
        trusted_availability_observers=("se:sfs:archive",),
        allowed_extraction_bases=(source_input.extraction_basis,),
    )
    selection = select_sources(account, policy)
    history_bundle: SourceHistoryBundle | None = None
    if selection.status is SourceSelectionStatus.SELECTED and not blockers:
        history_bundle = freeze_bundle(
            selection,
            corpus_version=corpus_version,
            checkable_under_policy=policy,
        )
    return SESourceHistoryProjection(
        account=account,
        policy=policy,
        selection=selection,
        bundle=history_bundle,
        source_record_id=record.source_record_id(),
        manifestation_id=manifestation.manifestation_id(),
        coordinate_id=coordinate.coordinate_id(),
        revision_id=revision.revision_id(),
        qualification_status=(
            SESourceHistoryQualificationStatus.BLOCKED_MULTI_VERSION
            if blockers
            else SESourceHistoryQualificationStatus.QUALIFIED_SINGLE_VERSION
        ),
        blockers=blockers,
    )


def _transition_correction(
    transition: SESourceHistoryTransition,
    *,
    source_record_id: str,
    old_manifestation_id: str,
    new_manifestation_id: str,
    old_revision_id: str,
    new_revision_id: str,
) -> (
    KeeperCorrectionEvent
    | ExtractionCorrectionAssertion
    | OfficialCorrigendumEvent
):
    """Project a typed Sweden transition into an existing source correction."""

    legal_effect = transition.legal_effect.value
    if transition.kind is SESourceHistoryTransitionKind.KEEPER_REPUBLICATION:
        return KeeperCorrectionEvent(
            source_record_id=source_record_id,
            old_manifestation_id=old_manifestation_id,
            new_manifestation_id=new_manifestation_id,
            old_source_unit_id=old_revision_id,
            new_source_unit_id=new_revision_id,
            reason=transition.reason,
            legal_effect=legal_effect,
        )
    if transition.kind is SESourceHistoryTransitionKind.EXTRACTION_REVISION:
        return ExtractionCorrectionAssertion(
            manifestation_id=old_manifestation_id,
            old_source_unit_id=old_revision_id,
            new_source_unit_id=new_revision_id,
            reason=transition.reason,
            legal_effect=legal_effect,
            asserted_under_review=transition.reviewed,
        )
    if transition.kind is SESourceHistoryTransitionKind.OFFICIAL_CORRIGENDUM:
        return OfficialCorrigendumEvent(
            source_record_id=source_record_id,
            old_source_unit_id=old_revision_id,
            new_source_unit_id=new_revision_id,
            instrument_ref=transition.instrument_ref,
            correction_kind=transition.corrigendum_kind.value,
            legal_effect=legal_effect,
            reason=transition.reason,
        )
    raise AssertionError(f"unhandled Sweden source transition kind: {transition.kind!r}")


def _transition_blockers(
    transition: SESourceHistoryTransition,
    *,
    source_sfs_id: str,
    locator: str,
) -> tuple[SESourceHistoryBlocker, ...]:
    """Retain source-effect uncertainty without deciding it in replay."""

    if (
        transition.kind is SESourceHistoryTransitionKind.OFFICIAL_CORRIGENDUM
        and transition.legal_effect is LegalEffect.UNRESOLVED
    ):
        return (
            SESourceHistoryBlocker(
                code=SESourceHistoryBlockerCode.CORRIGENDUM_EFFECT_UNRESOLVED,
                subject=source_sfs_id,
                detail=(
                    "official corrigendum legal effect is unresolved; retain the "
                    "instrument and before/after source commitments until an owner "
                    "classifies its effective interval"
                ),
                evidence_refs=(f"se:sfs:{source_sfs_id}", locator, *transition.source_evidence_refs),
            ),
        )
    return ()


def build_se_source_history_versions(
    versions: tuple[SESourceHistoryVersionInput, ...] | list[SESourceHistoryVersionInput],
    *,
    corpus_version: str,
    source_work_id: str,
) -> SESourceHistoryProjection:
    """Build a bounded multi-version Sweden source account.

    The caller supplies one immutable manifestation/reading commitment per
    version and an explicit typed transition for every adjacent pair.  The
    adapter does not infer a version graph from SFS prose, amendment-register
    strings, or a current rendered surface.  A register that advertises rows
    absent from the supplied version tuple remains a blocking source-history
    finding instead of being silently treated as complete.
    """

    if type(versions) not in {tuple, list} or not versions:
        raise SESourceHistoryAdapterError(
            "versions must be a non-empty tuple/list of source-history versions"
        )
    version_rows = tuple(versions)
    if len(version_rows) < 2:
        raise SESourceHistoryAdapterError(
            "multi-version qualification requires at least two explicit versions"
        )
    if any(type(item) is not SESourceHistoryVersionInput for item in version_rows):
        raise TypeError(
            "versions must contain exactly SESourceHistoryVersionInput values"
        )
    _require_text(corpus_version, "corpus_version")
    _require_text(source_work_id, "source_work_id")
    if version_rows[0].transition is not None:
        raise SESourceHistoryAdapterError(
            "the first source version cannot carry an incoming transition"
        )
    if any(item.transition is None for item in version_rows[1:]):
        raise SESourceHistoryAdapterError(
            "every source version after the first requires an explicit transition"
        )

    first_data = version_rows[0].source_input.bundle.source_record
    if not first_data.sfs_id.strip():
        raise SESourceHistoryAdapterError("Swedish source record has no SFS identifier")
    record = SourceRecord(
        jurisdiction="se",
        keeper="swedish_sfs",
        logical_kind="official_pdf",
        logical_key=first_data.sfs_id,
        work_id_hint=source_work_id,
    )
    coordinate = SourceUnitCoordinate(
        source_record_id=record.source_record_id(),
        work_id=source_work_id,
        unit_kind="statute",
        unit_key=source_work_id,
        source_role="enacted",
    )

    advertised_sfs_ids = {
        first_data.sfs_id,
        *(item.amending_sfs_id for item in first_data.amendment_register if item.amending_sfs_id),
    }
    provided_sfs_ids = {
        item.source_input.bundle.source_record.sfs_id for item in version_rows
    }
    blockers: list[SESourceHistoryBlocker] = []
    missing_sfs_ids = tuple(sorted(advertised_sfs_ids - provided_sfs_ids))
    if missing_sfs_ids or (
        first_data.amended_through_sfs
        and first_data.amended_through_sfs not in provided_sfs_ids
    ):
        advertised = missing_sfs_ids or (first_data.amended_through_sfs,)
        blockers.append(
            SESourceHistoryBlocker(
                code=SESourceHistoryBlockerCode.MULTI_VERSION_REGISTER_INCOMPLETE,
                subject=first_data.sfs_id,
                detail=(
                    "the Sweden source record advertises source-version ids that "
                    "are absent from the explicit version commitments: "
                    + ", ".join(advertised)
                ),
                evidence_refs=(
                    f"se:sfs:{first_data.sfs_id}",
                    *tuple(
                        item.source_input.locator for item in version_rows
                    ),
                ),
            )
        )

    manifestations: list[SourceManifestation] = []
    revisions: list[SourceUnitRevision] = []
    deltas: list[SourceUnitDeltaAccount] = []
    corrections: list[SourceCorrectionRecord] = []
    events: list[SourceEvent] = []
    next_sequence = 1

    for index, version in enumerate(version_rows):
        source_input = version.source_input
        source_data = source_input.bundle.source_record
        if not source_data.sfs_id.strip():
            raise SESourceHistoryAdapterError(
                f"version {index} source record has no SFS identifier"
            )
        manifestation = SourceManifestation(
            source_record_id=record.source_record_id(),
            raw_witness_hash=source_input.raw_witness_hash,
            media_type=source_input.media_type,
            fetched_at=source_input.fetched_at,
            locator=Locator("url", source_input.locator),
            availability=source_input.availability,
        )
        revision = SourceUnitRevision(
            coordinate_id=coordinate.coordinate_id(),
            manifestation_id=manifestation.manifestation_id(),
            extraction_profile_id=source_input.extraction_profile_id,
            semantic_text_hash=source_input.semantic_text_hash,
            structure_root=source_input.structure_root,
            semantic_metadata_root=_metadata_root(source_input.bundle),
            source_anchor_hash=source_input.source_anchor_hash,
            extraction_basis=source_input.extraction_basis,
            source_evidence_refs=(
                f"se:sfs:{source_data.sfs_id}",
                source_input.locator,
            ),
        )
        repeated_manifestation = manifestation.manifestation_id() in {
            item.manifestation_id() for item in manifestations
        }
        if repeated_manifestation:
            # Extraction correction is the one SM6 transition whose raw
            # manifestation is intentionally unchanged.  Keep one immutable
            # manifestation row and append only the new reviewed revision;
            # every other repeated manifestation remains an identity error.
            transition = version.transition
            if (
                transition is None
                or transition.kind is not SESourceHistoryTransitionKind.EXTRACTION_REVISION
                or not manifestations
                or manifestations[-1].manifestation_id() != manifestation.manifestation_id()
            ):
                raise SESourceHistoryAdapterError(
                    "version tuple repeats a manifestation identity outside an "
                    "adjacent extraction revision; supply one observation per "
                    "immutable manifestation"
                )
        if revision.revision_id() in {item.revision_id() for item in revisions}:
            raise SESourceHistoryAdapterError(
                "version tuple repeats a source-unit revision identity"
            )
        previous_manifestation = manifestations[-1] if manifestations else None
        previous_revision = revisions[-1] if revisions else None
        if not repeated_manifestation:
            manifestations.append(manifestation)
        revisions.append(revision)

        if previous_manifestation is None or previous_revision is None:
            events.append(
                ManifestationObservationEvent(
                    next_sequence,
                    record.source_record_id(),
                    manifestation.manifestation_id(),
                    source_evidence_refs=(source_input.locator,),
                )
            )
            next_sequence += 1
            events.append(
                ManifestationDesignationEvent(
                    next_sequence,
                    source_input.fetched_at,
                    "se:sfs:keeper",
                    record.source_record_id(),
                    DesignationAction.DESIGNATE,
                    manifestation.manifestation_id(),
                    source_evidence_refs=(f"se:sfs:{source_data.sfs_id}",),
                )
            )
            next_sequence += 1
            events.append(
                UnitRevisionDesignationEvent(
                    next_sequence,
                    source_input.fetched_at,
                    "se:sfs:extraction",
                    coordinate.coordinate_id(),
                    DesignationAction.DESIGNATE,
                    revision.revision_id(),
                    source_evidence_refs=(source_input.locator,),
                )
            )
            next_sequence += 1
            events.append(
                AvailabilityEvent(
                    next_sequence,
                    source_input.fetched_at,
                    "se:sfs:archive",
                    manifestation.manifestation_id(),
                    source_input.availability,
                    source_evidence_refs=(source_input.locator,),
                )
            )
            next_sequence += 1
            continue

        transition = version.transition
        if transition is None:
            raise AssertionError("invariant violated: transition is not None")
        if (
            transition.kind is SESourceHistoryTransitionKind.KEEPER_REPUBLICATION
            and previous_manifestation.manifestation_id() == manifestation.manifestation_id()
        ):
            raise SESourceHistoryAdapterError(
                "keeper republication requires two distinct manifestation commitments"
            )
        if (
            transition.kind is SESourceHistoryTransitionKind.EXTRACTION_REVISION
            and previous_manifestation.manifestation_id() != manifestation.manifestation_id()
        ):
            raise SESourceHistoryAdapterError(
                "extraction revision requires the same raw manifestation commitment"
            )
        blockers.extend(
            _transition_blockers(
                transition,
                source_sfs_id=source_data.sfs_id,
                locator=source_input.locator,
            )
        )
        correction_source = _transition_correction(
            transition,
            source_record_id=record.source_record_id(),
            old_manifestation_id=previous_manifestation.manifestation_id(),
            new_manifestation_id=manifestation.manifestation_id(),
            old_revision_id=previous_revision.revision_id(),
            new_revision_id=revision.revision_id(),
        )
        delta = SourceUnitDeltaAccount(
            source_record_id=record.source_record_id(),
            from_manifestation_id=previous_manifestation.manifestation_id(),
            to_manifestation_id=manifestation.manifestation_id(),
            old_revision_ids=(previous_revision.revision_id(),),
            new_revision_ids=(revision.revision_id(),),
            correspondences=(
                UnitCorrespondence(
                    relation=transition.relation,
                    old_revision_ids=(previous_revision.revision_id(),),
                    new_revision_ids=(revision.revision_id(),),
                    rationale_code=_correspondence_rationale_code(transition),
                    source_evidence_refs=transition.source_evidence_refs,
                ),
            ),
        )
        deltas.append(delta)
        previous_source_input = version_rows[index - 1].source_input
        evidence_refs = tuple(
            sorted(
                {
                    *transition.source_evidence_refs,
                    previous_source_input.locator,
                    source_input.locator,
                }
            )
        )
        correction_record = SourceCorrectionRecord.from_existing(
            correction_source,
            account_seq=next_sequence
            + (1 if manifestation.manifestation_id() != previous_manifestation.manifestation_id() else 0),
            source_record_id=record.source_record_id(),
            from_manifestation_id=previous_manifestation.manifestation_id(),
            to_manifestation_id=manifestation.manifestation_id(),
            delta_account_id=delta.delta_account_id(),
            source_evidence_refs=evidence_refs,
            effect_from=transition.effect_from,
        )
        if manifestation.manifestation_id() != previous_manifestation.manifestation_id():
            events.append(
                ManifestationObservationEvent(
                    next_sequence,
                    record.source_record_id(),
                    manifestation.manifestation_id(),
                    source_evidence_refs=(source_input.locator,),
                )
            )
            next_sequence += 1
        correction_seq = next_sequence
        corrections.append(correction_record)
        events.append(
            SourceCorrectionEvent.from_existing(
                correction_source,
                account_seq=correction_seq,
                recorded_at=source_input.fetched_at,
                source_record_id=record.source_record_id(),
                from_manifestation_id=previous_manifestation.manifestation_id(),
                to_manifestation_id=manifestation.manifestation_id(),
                delta_account_id=delta.delta_account_id(),
                source_evidence_refs=evidence_refs,
                effect_from=transition.effect_from,
            )
        )
        next_sequence += 1
        if manifestation.manifestation_id() != previous_manifestation.manifestation_id():
            events.append(
                ManifestationDesignationEvent(
                    next_sequence,
                    source_input.fetched_at,
                    "se:sfs:keeper",
                    record.source_record_id(),
                    DesignationAction.DESIGNATE,
                    manifestation.manifestation_id(),
                    source_evidence_refs=(f"se:sfs:{source_data.sfs_id}",),
                )
            )
            next_sequence += 1
        events.append(
            UnitRevisionDesignationEvent(
                next_sequence,
                source_input.fetched_at,
                "se:sfs:extraction",
                coordinate.coordinate_id(),
                DesignationAction.DESIGNATE,
                revision.revision_id(),
                source_evidence_refs=(source_input.locator,),
            )
        )
        next_sequence += 1
        previous_availability = str(previous_manifestation.availability)
        current_availability = str(manifestation.availability)
        if (
            manifestation.manifestation_id() != previous_manifestation.manifestation_id()
            or previous_availability != current_availability
        ):
            events.append(
                AvailabilityEvent(
                    next_sequence,
                    source_input.fetched_at,
                    "se:sfs:archive",
                    manifestation.manifestation_id(),
                    source_input.availability,
                    source_evidence_refs=(source_input.locator,),
                )
            )
            next_sequence += 1

    account = SourceAccount(
        records=(record,),
        manifestations=tuple(manifestations),
        coordinates=(coordinate,),
        revisions=tuple(revisions),
        delta_accounts=tuple(deltas),
        corrections=tuple(corrections),
        events=tuple(events),
    )
    policy = SourceHistoryPolicy(
        policy_id="se:sfs:official-current.v1",
        mode=SourcePolicyMode.LATEST_DESIGNATED,
        trusted_manifestation_authorities=("se:sfs:keeper",),
        trusted_unit_authorities=("se:sfs:extraction",),
        trusted_availability_observers=("se:sfs:archive",),
        allowed_extraction_bases=tuple(
            sorted({item.source_input.extraction_basis for item in version_rows})
        ),
    )
    selection = select_sources(account, policy)
    history_bundle: SourceHistoryBundle | None = None
    if selection.status is SourceSelectionStatus.SELECTED and not blockers:
        history_bundle = freeze_bundle(
            selection,
            corpus_version=corpus_version,
            checkable_under_policy=policy,
        )
    qualification_status = (
        SESourceHistoryQualificationStatus.BLOCKED_CORRIGENDUM_EFFECT
        if any(
            item.code is SESourceHistoryBlockerCode.CORRIGENDUM_EFFECT_UNRESOLVED
            for item in blockers
        )
        else SESourceHistoryQualificationStatus.BLOCKED_MULTI_VERSION
        if blockers or selection.status is not SourceSelectionStatus.SELECTED
        else SESourceHistoryQualificationStatus.QUALIFIED_MULTI_VERSION
    )
    return SESourceHistoryProjection(
        account=account,
        policy=policy,
        selection=selection,
        bundle=history_bundle,
        source_record_id=record.source_record_id(),
        manifestation_id=manifestations[-1].manifestation_id(),
        coordinate_id=coordinate.coordinate_id(),
        revision_id=revisions[-1].revision_id(),
        qualification_status=qualification_status,
        blockers=tuple(blockers),
    )


def compare_se_source_history_currentness(
    historical: SESourceHistoryProjection,
    current: SESourceHistoryProjection,
) -> SourceCurrentnessResult:
    """Compare a pinned Sweden history bundle with a current source query."""

    if type(historical) is not SESourceHistoryProjection:
        raise TypeError("historical must be exactly SESourceHistoryProjection")
    if type(current) is not SESourceHistoryProjection:
        raise TypeError("current must be exactly SESourceHistoryProjection")
    if historical.bundle is not None:
        return compare_bundle_currentness(
            current.account,
            historical.bundle,
            current.policy,
        )
    return compare_source_currentness(historical.selection, current.selection)


def check_se_source_history_account(
    projection: SESourceHistoryProjection,
    expected: SourceAccountExpectedUniverse,
) -> SourceAccountCheckResult:
    """Check a Sweden source-history projection against external expectations.

    The expected universe is deliberately supplied by the caller.  This
    adapter does not derive an anchor from the projection (which would only
    compare an account with itself), and it does not turn a successful check
    into source, replay, or mutation authority.  Keeping the call at the
    frontend crosswalk gives production acquisition/extraction code an
    explicit qualification seam while the independent checker remains owned
    by :mod:`lawvm.substrate.source_account_checker`.
    """

    if type(projection) is not SESourceHistoryProjection:
        raise TypeError("projection must be exactly SESourceHistoryProjection")
    if type(expected) is not SourceAccountExpectedUniverse:
        raise TypeError("expected must be exactly SourceAccountExpectedUniverse")
    checked = check_source_account(
        SourceAccountCheckInput(account=projection.account, expected=expected)
    )
    if not projection.blockers:
        return checked

    # The independent checker can prove that the admitted one-version account
    # matches the supplied fixture universe, but it cannot turn an explicitly
    # advertised multi-version source into a complete history account. Keep
    # that qualification frontier in the checked result rather than allowing
    # a producer-side ``VERIFIED`` to erase it. This is evidence only: the
    # result remains non-authorizing and no replay operation is emitted.
    blocker_issues = tuple(
        SourceAccountCheckIssue(
            code=SourceAccountCheckCode.SOURCE_HISTORY_BLOCKER,
            subject=blocker.subject,
            detail=blocker.detail,
            evidence_refs=(*blocker.evidence_refs, blocker.blocker_id),
        )
        for blocker in projection.blockers
    )
    issues = tuple(
        sorted(
            (*checked.issues, *blocker_issues),
            key=lambda issue: issue.residual_id,
        )
    )
    status = (
        SourceAccountCheckStatus.UNSUPPORTED
        if checked.status is SourceAccountCheckStatus.VERIFIED
        else checked.status
    )
    return replace(checked, status=status, issues=issues)


def qualify_se_source_history(
    projection: SESourceHistoryProjection,
    expected: SourceAccountExpectedUniverse,
    *,
    historical: SESourceHistoryProjection | None = None,
    artifacts: tuple[SourceDerivedArtifact, ...] | list[SourceDerivedArtifact] = (),
) -> SESourceHistoryQualification:
    """Run the bounded Sweden source-account qualification bundle.

    ``expected`` is caller-owned and must come from an independent census or
    fixture.  Optional ``historical`` and ``artifacts`` arguments add explicit
    currentness and dependency-revalidation evidence; neither is synthesized
    from the projection's own roots.
    """

    if type(projection) is not SESourceHistoryProjection:
        raise TypeError("projection must be exactly SESourceHistoryProjection")
    if type(expected) is not SourceAccountExpectedUniverse:
        raise TypeError("expected must be exactly SourceAccountExpectedUniverse")
    if historical is not None and type(historical) is not SESourceHistoryProjection:
        raise TypeError(
            "historical must be SESourceHistoryProjection or None"
        )
    if type(artifacts) not in {tuple, list}:
        raise TypeError("artifacts must be a tuple/list of SourceDerivedArtifact")
    artifact_rows = tuple(artifacts)
    if any(type(item) is not SourceDerivedArtifact for item in artifact_rows):
        raise TypeError("artifacts must contain exactly SourceDerivedArtifact values")

    account_check = check_se_source_history_account(projection, expected)
    correction_closure = check_source_correction_closure(
        projection.account,
        projection.policy,
    )
    correction_delta_ids: set[str] = set()
    changes: list[SourceChange] = []
    invalidation_plans: list[SourceInvalidationPlan] = []
    for correction in sorted(
        projection.account.corrections,
        key=lambda item: item.correction_event_id,
    ):
        correction_delta_ids.add(correction.delta_account_id)
        assessment = assess_source_correction(projection.account, correction)
        change = source_change_from_correction(assessment)
        changes.append(change)
        invalidation_plans.append(
            compute_source_invalidation_plan(
                projection.account,
                artifact_rows,
                change,
            )
        )
    for delta in sorted(
        projection.account.delta_accounts,
        key=lambda item: item.delta_account_id(),
    ):
        if delta.delta_account_id() in correction_delta_ids:
            continue
        assessment = assess_source_delta(projection.account, delta)
        change = source_change_from_delta(assessment)
        changes.append(change)
        invalidation_plans.append(
            compute_source_invalidation_plan(
                projection.account,
                artifact_rows,
                change,
            )
        )
    invalidation_plans.sort(key=lambda item: item.change_id)
    revalidation_blockers = tuple(
        SESourceHistoryBlocker(
            code=SESourceHistoryBlockerCode.REVALIDATION_UNRESOLVED,
            subject=residual.subject,
            detail=(
                "source dependency revalidation retained a blocking residual: "
                + residual.detail
            ),
            evidence_refs=(
                plan.plan_id(),
                residual.residual_id,
                *residual.source_evidence_refs,
            ),
        )
        for plan in invalidation_plans
        for residual in plan.residuals
    )
    production_adapter = build_source_history_production_adapter(
        projection.account,
        projection.policy,
        selection=(historical.selection if historical is not None else projection.selection),
        historical_bundle=(historical.bundle if historical is not None else None),
        current_account=(projection.account if historical is not None else None),
        current_policy=projection.policy if historical is not None else None,
        current_selection=(projection.selection if historical is not None else None),
        artifacts=artifact_rows,
        changes=tuple(changes),
    )
    correction_verticals = qualify_se_source_correction_verticals(
        projection.account,
        correction_closure,
        production_adapter.invalidation_plans,
    )
    # The adapter owns the exact dependency plans.  Keep the existing
    # qualification shape source-compatible while exposing the composed view
    # to production callers.
    return SESourceHistoryQualification(
        account_check=account_check,
        correction_closure=correction_closure,
        production_adapter=production_adapter,
        currentness=production_adapter.currentness,
        invalidation_plans=production_adapter.invalidation_plans,
        correction_verticals=correction_verticals,
        blockers=(*projection.blockers, *revalidation_blockers),
    )


__all__ = [
    "SESourceHistoryAdapterError",
    "SESourceHistoryBlocker",
    "SESourceHistoryBlockerCode",
    "SESourceHistoryInput",
    "SESourceHistoryProjection",
    "SESourceHistoryQualificationStatus",
    "SESourceHistoryQualification",
    "SESourceCorrectionVerticalResidualCode",
    "SESourceCorrectionVerticalResidual",
    "SESourceCorrectionVerticalRow",
    "SESourceCorrectionVerticalQualification",
    "SESourceCorrectionVerticalStrictError",
    "SESourceHistoryTransition",
    "SESourceHistoryTransitionKind",
    "SESourceHistoryVersionInput",
    "build_se_source_history",
    "build_se_source_history_versions",
    "check_se_source_history_account",
    "compare_se_source_history_currentness",
    "qualify_se_source_correction_verticals",
    "qualify_se_source_history",
]
