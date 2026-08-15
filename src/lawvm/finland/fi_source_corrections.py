"""FI source/consolidation accounting for untouched units.

This is an evidence lane, not a spelling-repair lane.  It compares caller-
supplied ``SourceUnit`` witnesses and reuses the substrate correction and delta
carriers.  No row changes replay text and an unresolved difference remains a
blocking ``SourceDeltaClassification`` rather than being treated as Finlex
truth.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
import hashlib
from typing import ClassVar, Final, TypeAlias
from urllib.parse import urlsplit

from lawvm.substrate.source import (
    Availability,
    ExtractionCorrectionAssertion,
    KeeperCorrectionEvent,
    KeeperVersionHints,
    Locator,
    ManifestationDelta,
    OfficialCorrigendumEvent,
    RecomputeScope,
    SourceDeltaClassification,
    SourceManifestation,
    SourceRecord,
    SourceUnitDelta,
)
from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.roots import leaf_hash
from lawvm.substrate.source_history import ManifestationObservationEvent, SourceAccount


FI_SOURCE_CORRECTION_RULE_ID = "fi.fi.source_correction_census.v1"

# SM2 is deliberately an observation-only source-history packet.  It records
# the keeper's correction vertical, but does not decide currentness, legal
# effect, relation-back, or replay admission.
FI_SM2_OFFICIAL_CORRECTION_RULE_ID: Final[str] = (
    "fi.sm2.official_correction_observation.v1"
)
FI_SM2_OFFICIAL_RELATION: Final[str] = "official_correction_notice"
FI_SM2_NOT_COMPUTED: Final[str] = "not_computed"
FI_SM2_SDK_100_2013_WORK_ID: Final[str] = "fi:statute:100/2013"
FI_SM2_SDK_100_2013_EXPRESSION_ID: Final[str] = "fi:expression:100/2013:fin"
FI_SM2_SDK_100_2013_ORIGINAL_HASH: Final[str] = (
    "sha256:f5971480c96b8bdd8938838d0b624318a1be92c2add3b8097df3ca5b6d3af2f4"
)
FI_SM2_SDK_100_2013_CORRECTED_HASH: Final[str] = (
    "sha256:29de07a4735abb54aa48094d8dcdc4e7c3531c140846058254a7eb59c59b6cbe"
)
FI_SM2_SDK_100_2013_NOTICE_HASH: Final[str] = (
    "sha256:c4676655957a6df398cc044095ef5592b55cd0aff50ce09e8d74aa5ebf3210b7"
)


class FiSM2ManifestationRole(StrEnum):
    ORIGINAL_STATUTORY_SURFACE = "original_statutory_surface"
    CORRECTED_KEEPER_SURFACE = "corrected_keeper_surface"
    OFFICIAL_CORRECTION_NOTICE = "official_correction_notice"


class FiSM2ObservationStatus(StrEnum):
    QUALIFIED = "qualified"
    BLOCKED = "blocked"


class FiSM2IssueCode(StrEnum):
    INPUT_TYPE = "fi_sm2_input_type"
    ROLE_SET = "fi_sm2_manifestation_role_set"
    RECORD_BINDING = "fi_sm2_source_record_binding"
    LOCATOR_SCHEME = "fi_sm2_locator_scheme"
    LOCATOR_DOMAIN = "fi_sm2_locator_domain"
    LOCATOR_REDIRECT = "fi_sm2_locator_redirect"
    RESPONSE_STATUS = "fi_sm2_response_status"
    BYTE_LENGTH = "fi_sm2_byte_length"
    CONTENT_LENGTH = "fi_sm2_content_length"
    RELATION_ENDPOINT = "fi_sm2_relation_endpoint"
    RELATION_MARKER = "fi_sm2_relation_marker"
    RELATION_STATUS = "fi_sm2_relation_status"
    EVENT_BINDING = "fi_sm2_event_binding"
    SOURCE_ACCOUNT = "fi_sm2_source_account"
    PROFILE_BINDING = "fi_sm2_fixed_profile_binding"
    ROOT_MISMATCH = "fi_sm2_root_mismatch"
    AUTHORITY_FLAG = "fi_sm2_authority_flag"


@dataclass(frozen=True, slots=True)
class FiSM2TlsObservation:
    """Explicit TLS evidence, including an honest unobserved disposition."""

    tls_status: str
    detail: str
    tls_chain_sha256: str | None = None

    def __post_init__(self) -> None:
        if self.tls_status not in {"captured", "not_captured", "unavailable"}:
            raise ValueError("TLS status must be captured, not_captured, or unavailable")
        if type(self.detail) is not str or not self.detail.strip():
            raise ValueError("TLS detail must be non-empty")
        if self.tls_chain_sha256 is not None and not _fi_sha256_witness(
            self.tls_chain_sha256
        ):
            raise ValueError("certificate_chain_sha256 must be a sha256 witness")
        if self.tls_status == "captured" and self.tls_chain_sha256 is None:
            raise ValueError("captured TLS evidence requires a certificate-chain hash")

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "tls_status": self.tls_status,
            "detail": self.detail,
            "tls_chain_sha256": self.tls_chain_sha256,
        }


@dataclass(frozen=True, slots=True)
class FiSM2HttpObservation:
    """Response metadata retained alongside the immutable source manifestation."""

    status_code: int
    content_type: str
    etag: str | None
    last_modified: str | None
    cache_control: str | None
    content_length: int | None
    redirects: tuple[str, ...]
    strict_transport_security: str | None
    strict_transport_security_observed: bool
    tls: FiSM2TlsObservation

    def __post_init__(self) -> None:
        if type(self.status_code) is not int or not 100 <= self.status_code <= 599:
            raise ValueError("HTTP status_code must be a valid status")
        if type(self.content_type) is not str or not self.content_type.strip():
            raise ValueError("content_type must be non-empty")
        for name in ("etag", "last_modified", "cache_control", "strict_transport_security"):
            value = getattr(self, name)
            if value is not None and (type(value) is not str or not value.strip()):
                raise ValueError(f"{name} must be stripped text when present")
        if self.content_length is not None and (
            type(self.content_length) is not int or self.content_length < 0
        ):
            raise ValueError("content_length must be a non-negative integer when present")
        if type(self.redirects) is not tuple or any(
            type(item) is not str or not item.strip() for item in self.redirects
        ):
            raise ValueError("redirects must be a tuple of non-empty locators")
        if type(self.strict_transport_security_observed) is not bool:
            raise TypeError("strict_transport_security_observed must be bool")
        if not self.strict_transport_security_observed and self.strict_transport_security is not None:
            raise ValueError("an unobserved security header cannot carry a value")
        if type(self.tls) is not FiSM2TlsObservation:
            raise TypeError("tls must be FiSM2TlsObservation")

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "status_code": self.status_code,
            "content_type": self.content_type,
            "etag": self.etag,
            "last_modified": self.last_modified,
            "cache_control": self.cache_control,
            "content_length": self.content_length,
            "redirects": list(self.redirects),
            "strict_transport_security": self.strict_transport_security,
            "strict_transport_security_observed": self.strict_transport_security_observed,
            "tls": self.tls.to_canonical_dict(),
        }


@dataclass(frozen=True, slots=True)
class FiSM2ManifestationObservation:
    """One keeper response bound to one substrate manifestation."""

    role: FiSM2ManifestationRole
    manifestation: SourceManifestation
    requested_locator: str
    final_locator: str
    response: FiSM2HttpObservation
    byte_length: int
    jurisdiction: str
    work_id: str
    expression_id: str
    language: str
    source_role: str

    def __post_init__(self) -> None:
        if not isinstance(self.role, FiSM2ManifestationRole):
            raise TypeError("role must be FiSM2ManifestationRole")
        if type(self.manifestation) is not SourceManifestation:
            raise TypeError("manifestation must be exactly SourceManifestation")
        for name in (
            "requested_locator",
            "final_locator",
            "jurisdiction",
            "work_id",
            "expression_id",
            "language",
            "source_role",
        ):
            value = getattr(self, name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"{name} must be non-empty stripped text")
        if type(self.byte_length) is not int or self.byte_length <= 0:
            raise ValueError("byte_length must be positive")
        if self.manifestation.locator.value != self.final_locator:
            raise ValueError("manifestation locator must equal final_locator")
        if self.manifestation.locator.byte_count != self.byte_length:
            raise ValueError("manifestation locator byte_count must equal byte_length")
        if not _fi_sha256_witness(self.manifestation.raw_witness_hash):
            raise ValueError("manifestation raw_witness_hash must be a sha256 witness")
        if type(self.response) is not FiSM2HttpObservation:
            raise TypeError("response must be FiSM2HttpObservation")

    @property
    def manifestation_id(self) -> str:
        return self.manifestation.manifestation_id

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "role": self.role.value,
            "manifestation": self.manifestation.to_canonical_dict(),
            "manifestation_id": self.manifestation_id,
            "requested_locator": self.requested_locator,
            "final_locator": self.final_locator,
            "response": self.response.to_canonical_dict(),
            "byte_length": self.byte_length,
            "jurisdiction": self.jurisdiction,
            "work_id": self.work_id,
            "expression_id": self.expression_id,
            "language": self.language,
            "source_role": self.source_role,
        }


@dataclass(frozen=True, slots=True)
class FiSM2Issue:
    code: FiSM2IssueCode
    detail: str
    evidence_refs: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.code, FiSM2IssueCode):
            raise TypeError("code must be FiSM2IssueCode")
        if type(self.detail) is not str or not self.detail.strip():
            raise ValueError("detail must be non-empty")
        if type(self.evidence_refs) is not tuple or any(
            type(item) is not str or not item.strip() for item in self.evidence_refs
        ):
            raise ValueError("evidence_refs must be a tuple of non-empty text")
        if len(set(self.evidence_refs)) != len(self.evidence_refs):
            raise ValueError("evidence_refs must not contain duplicates")

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "code": self.code.value,
            "detail": self.detail,
            "evidence_refs": list(self.evidence_refs),
        }


@dataclass(frozen=True, slots=True)
class FiSM2CorrectionRelation:
    source_record_id: str
    from_manifestation_id: str
    to_manifestation_id: str
    notice_manifestation_id: str
    before_marker: str
    after_marker: str
    relation_kind: str = FI_SM2_OFFICIAL_RELATION
    legal_effect: str = FI_SM2_NOT_COMPUTED
    currentness: str = FI_SM2_NOT_COMPUTED
    notice_root: str = ""

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        for name in (
            "source_record_id",
            "from_manifestation_id",
            "to_manifestation_id",
            "notice_manifestation_id",
        ):
            if not _fi_sha256_witness(getattr(self, name)):
                raise ValueError(f"{name} must be a sha256 witness")
        for name in ("before_marker", "after_marker", "relation_kind", "legal_effect", "currentness"):
            value = getattr(self, name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"{name} must be non-empty stripped text")
        if self.relation_kind != FI_SM2_OFFICIAL_RELATION:
            raise ValueError("SM2 relation kind is not registered")
        if self.legal_effect != FI_SM2_NOT_COMPUTED or self.currentness != FI_SM2_NOT_COMPUTED:
            raise ValueError("SM2 must not classify legal effect or currentness")
        expected = self.recompute_notice_root()
        if self.notice_root:
            if self.notice_root != expected:
                raise ValueError("notice_root does not match relation evidence")
        else:
            object.__setattr__(self, "notice_root", expected)

    def recompute_notice_root(self) -> str:
        return leaf_hash(
            "fi_sm2_official_correction_notice",
            {
                "source_record_id": self.source_record_id,
                "from_manifestation_id": self.from_manifestation_id,
                "to_manifestation_id": self.to_manifestation_id,
                "notice_manifestation_id": self.notice_manifestation_id,
                "before_marker": self.before_marker,
                "after_marker": self.after_marker,
                "relation_kind": self.relation_kind,
            },
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "source_record_id": self.source_record_id,
            "from_manifestation_id": self.from_manifestation_id,
            "to_manifestation_id": self.to_manifestation_id,
            "notice_manifestation_id": self.notice_manifestation_id,
            "before_marker": self.before_marker,
            "after_marker": self.after_marker,
            "relation_kind": self.relation_kind,
            "legal_effect": self.legal_effect,
            "currentness": self.currentness,
            "notice_root": self.notice_root,
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class FiSM2OfficialCorrectionObservation:
    source_record: SourceRecord
    source_account: SourceAccount
    manifestations: tuple[FiSM2ManifestationObservation, ...]
    events: tuple[ManifestationObservationEvent, ...]
    relation: FiSM2CorrectionRelation
    capture_window: str
    root: str = ""

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.source_record) is not SourceRecord:
            raise TypeError("source_record must be exactly SourceRecord")
        if type(self.source_account) is not SourceAccount:
            raise TypeError("source_account must be exactly SourceAccount")
        if type(self.manifestations) is not tuple or any(
            type(item) is not FiSM2ManifestationObservation for item in self.manifestations
        ):
            raise TypeError("manifestations must contain exact FI SM2 manifestation observations")
        if type(self.events) is not tuple:
            raise TypeError("events must be a tuple")
        if any(type(event) is not ManifestationObservationEvent for event in self.events):
            raise TypeError("events must contain ManifestationObservationEvent values")
        if type(self.relation) is not FiSM2CorrectionRelation:
            raise TypeError("relation must be FiSM2CorrectionRelation")
        if type(self.capture_window) is not str or not self.capture_window.strip():
            raise ValueError("capture_window must be non-empty")
        ordered_manifestations = tuple(
            sorted(self.manifestations, key=lambda item: (item.role.value, item.manifestation_id))
        )
        ordered_events = tuple(sorted(self.events, key=lambda event: event.account_seq))
        object.__setattr__(self, "manifestations", ordered_manifestations)
        object.__setattr__(self, "events", ordered_events)
        if self.root:
            if self.root != self.recompute_root():
                raise ValueError("SM2 observation root does not match its payload")
        else:
            object.__setattr__(self, "root", self.recompute_root())

    def recompute_root(self) -> str:
        return leaf_hash(
            FI_SM2_OFFICIAL_CORRECTION_RULE_ID,
            {
                "source_record": self.source_record.to_canonical_dict(),
                "source_account_head": self.source_account.account_head.to_canonical_dict(),
                "manifestations": [item.to_canonical_dict() for item in self.manifestations],
                "events": [event.to_canonical_dict() for event in self.events],
                "relation": self.relation.to_canonical_dict(),
                "capture_window": self.capture_window,
                "authorizes_mutation": False,
                "replay_authorized": False,
            },
        )

    @property
    def valid(self) -> bool:
        return self.root == self.recompute_root() and not self.relation.authorizes_mutation

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.fi.sm2.official_correction_observation.v1",
            "source_record": self.source_record.to_canonical_dict(),
            "source_account_head": self.source_account.account_head.to_canonical_dict(),
            "manifestations": [item.to_canonical_dict() for item in self.manifestations],
            "events": [event.to_canonical_dict() for event in self.events],
            "relation": self.relation.to_canonical_dict(),
            "capture_window": self.capture_window,
            "root": self.root,
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class FiSM2ObservationCheck:
    observation_status: FiSM2ObservationStatus
    observation: FiSM2OfficialCorrectionObservation | None
    issues: tuple[FiSM2Issue, ...] = ()
    result_root: str = ""

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not isinstance(self.observation_status, FiSM2ObservationStatus):
            raise TypeError("observation_status must be FiSM2ObservationStatus")
        if self.observation is not None and type(self.observation) is not FiSM2OfficialCorrectionObservation:
            raise TypeError("observation must be FiSM2OfficialCorrectionObservation or None")
        if type(self.issues) is not tuple or any(type(item) is not FiSM2Issue for item in self.issues):
            raise TypeError("issues must contain FiSM2Issue values")
        if self.observation_status is FiSM2ObservationStatus.QUALIFIED and (self.observation is None or self.issues):
            raise ValueError("qualified SM2 check requires one issue-free observation")
        if self.observation_status is FiSM2ObservationStatus.BLOCKED and not self.issues:
            raise ValueError("blocked SM2 check requires retained issues")
        expected = self.recompute_result_root()
        if self.result_root:
            if self.result_root != expected:
                raise ValueError("SM2 result_root does not match result")
        else:
            object.__setattr__(self, "result_root", expected)

    @property
    def valid(self) -> bool:
        return self.observation_status is FiSM2ObservationStatus.QUALIFIED and self.observation is not None

    def recompute_result_root(self) -> str:
        return leaf_hash(
            "fi_sm2_observation_check",
            {
                "observation_status": self.observation_status.value,
                "observation_root": self.observation.root if self.observation is not None else None,
                "issues": [item.to_canonical_dict() for item in self.issues],
                "authorizes_mutation": False,
                "replay_authorized": False,
            },
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.fi.sm2.observation_check.v1",
                "observation_status": self.observation_status.value,
            "observation": self.observation.to_canonical_dict() if self.observation is not None else None,
            "issues": [item.to_canonical_dict() for item in self.issues],
            "result_root": self.result_root,
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


def _fi_sha256_witness(value: str) -> bool:
    return (
        type(value) is str
        and value.startswith("sha256:")
        and len(value) == len("sha256:") + 64
        and all(char in "0123456789abcdef" for char in value[len("sha256:") :])
    )


def _fi_sm2_issue(
    code: FiSM2IssueCode,
    detail: str,
    *evidence_refs: str,
) -> FiSM2Issue:
    return FiSM2Issue(code, detail, tuple(dict.fromkeys(evidence_refs)))


def check_fi_sm2_official_correction_observation(
    observation: FiSM2OfficialCorrectionObservation,
) -> FiSM2ObservationCheck:
    """Check the fixed SM2 observation without promoting it to source authority."""

    if type(observation) is not FiSM2OfficialCorrectionObservation:
        issue = _fi_sm2_issue(
            FiSM2IssueCode.INPUT_TYPE,
            "SM2 checker requires the exact observation carrier",
        )
        return FiSM2ObservationCheck(FiSM2ObservationStatus.BLOCKED, None, (issue,))

    issues: list[FiSM2Issue] = []
    expected_roles = set(FiSM2ManifestationRole)
    actual_roles = {item.role for item in observation.manifestations}
    if len(observation.manifestations) != len(expected_roles) or actual_roles != expected_roles:
        issues.append(
            _fi_sm2_issue(
                FiSM2IssueCode.ROLE_SET,
                "SM2 requires exactly one original, corrected, and notice manifestation",
            )
        )
    record_id = observation.source_record.source_record_id
    if any(item.manifestation.source_record_id != record_id for item in observation.manifestations):
        issues.append(
            _fi_sm2_issue(
                FiSM2IssueCode.RECORD_BINDING,
                "all SM2 manifestations must remain under one Finlex source record",
                record_id,
            )
        )
    if (
        observation.source_account.records != (observation.source_record,)
        or tuple(
            sorted(
                observation.source_account.manifestations,
                key=lambda item: item.manifestation_id,
            )
        )
        != tuple(
            sorted(
                (item.manifestation for item in observation.manifestations),
                key=lambda item: item.manifestation_id,
            )
        )
        or tuple(sorted(observation.source_account.events, key=lambda item: item.event_id))
        != tuple(sorted(observation.events, key=lambda item: item.event_id))
        or observation.source_account.validate()
    ):
        issues.append(
            _fi_sm2_issue(
                FiSM2IssueCode.SOURCE_ACCOUNT,
                "SM2 source-account manifestations/events must close over the observation packet",
                record_id,
            )
        )
    if (
        observation.source_record.jurisdiction != "FI"
        or observation.source_record.keeper != "finlex"
        or observation.source_record.logical_kind != "official_correction_vertical"
        or observation.source_record.logical_key != "sdk:100/2013"
        or observation.source_record.work_id_hint != FI_SM2_SDK_100_2013_WORK_ID
    ):
        issues.append(
            _fi_sm2_issue(
                FiSM2IssueCode.PROFILE_BINDING,
                "SM2 fixed witness must remain bound to the Finlex SDK 100/2013 correction profile",
                record_id,
            )
        )

    allowed_hosts = {"data.finlex.fi", "www.finlex.fi"}
    for item in observation.manifestations:
        expected_hash = {
            FiSM2ManifestationRole.ORIGINAL_STATUTORY_SURFACE: FI_SM2_SDK_100_2013_ORIGINAL_HASH,
            FiSM2ManifestationRole.CORRECTED_KEEPER_SURFACE: FI_SM2_SDK_100_2013_CORRECTED_HASH,
            FiSM2ManifestationRole.OFFICIAL_CORRECTION_NOTICE: FI_SM2_SDK_100_2013_NOTICE_HASH,
        }.get(item.role)
        if (
            item.jurisdiction != "FI"
            or item.work_id != FI_SM2_SDK_100_2013_WORK_ID
            or item.expression_id != FI_SM2_SDK_100_2013_EXPRESSION_ID
            or item.language != "fin"
            or item.source_role != item.role.value
            or expected_hash is None
            or item.manifestation.raw_witness_hash != expected_hash
        ):
            issues.append(
                _fi_sm2_issue(
                    FiSM2IssueCode.PROFILE_BINDING,
                    "SM2 manifestation metadata or raw witness is outside the fixed SDK 100/2013 profile",
                    item.manifestation_id,
                )
            )
        requested = urlsplit(item.requested_locator)
        final = urlsplit(item.final_locator)
        if requested.scheme != "https" or final.scheme != "https":
            issues.append(
                _fi_sm2_issue(
                    FiSM2IssueCode.LOCATOR_SCHEME,
                    "SM2 keeper locators must use HTTPS",
                    item.requested_locator,
                    item.final_locator,
                )
            )
        if requested.hostname not in allowed_hosts or final.hostname not in allowed_hosts:
            issues.append(
                _fi_sm2_issue(
                    FiSM2IssueCode.LOCATOR_DOMAIN,
                    "SM2 keeper locators must remain on an allowed Finlex host",
                    item.requested_locator,
                    item.final_locator,
                )
            )
        if item.requested_locator != item.final_locator and not item.response.redirects:
            issues.append(
                _fi_sm2_issue(
                    FiSM2IssueCode.LOCATOR_REDIRECT,
                    "a changed requested/final locator requires retained redirect evidence",
                    item.requested_locator,
                    item.final_locator,
                )
            )
        if item.response.status_code != 200:
            issues.append(
                _fi_sm2_issue(
                    FiSM2IssueCode.RESPONSE_STATUS,
                    "the fixed SM2 packet requires successful keeper responses",
                    item.final_locator,
                )
            )
        if item.response.content_length is not None and item.response.content_length != item.byte_length:
            issues.append(
                _fi_sm2_issue(
                    FiSM2IssueCode.CONTENT_LENGTH,
                    "response content length does not equal the observed byte length",
                    item.final_locator,
                )
            )
        if item.byte_length <= 0 or item.manifestation.locator.byte_count != item.byte_length:
            issues.append(
                _fi_sm2_issue(
                    FiSM2IssueCode.BYTE_LENGTH,
                    "manifestation and response must retain a positive byte length",
                    item.final_locator,
                )
            )

    by_role = {item.role: item for item in observation.manifestations}
    original = by_role.get(FiSM2ManifestationRole.ORIGINAL_STATUTORY_SURFACE)
    corrected = by_role.get(FiSM2ManifestationRole.CORRECTED_KEEPER_SURFACE)
    notice = by_role.get(FiSM2ManifestationRole.OFFICIAL_CORRECTION_NOTICE)
    relation = observation.relation
    if original is None or corrected is None or notice is None:
        issues.append(
            _fi_sm2_issue(
                FiSM2IssueCode.RELATION_ENDPOINT,
                "SM2 relation cannot be checked without all three manifestation roles",
            )
        )
    else:
        expected_final_locators = {
            FiSM2ManifestationRole.ORIGINAL_STATUTORY_SURFACE: "https://www.finlex.fi/fi/lainsaadanto/saadoskokoelma/2013/100",
            FiSM2ManifestationRole.CORRECTED_KEEPER_SURFACE: "https://www.finlex.fi/api/media/statute/704807/mainPdf/main.pdf?timestamp=2013-01-30T22%3A00%3A00.000Z",
            FiSM2ManifestationRole.OFFICIAL_CORRECTION_NOTICE: "https://data.finlex.fi/assets/oikaisu_fi.pdf",
        }
        for item in (original, corrected, notice):
            if item.final_locator != expected_final_locators[item.role]:
                issues.append(
                    _fi_sm2_issue(
                        FiSM2IssueCode.PROFILE_BINDING,
                        "SM2 final locator is outside the fixed SDK 100/2013 official evidence profile",
                        item.manifestation_id,
                    )
                )
        if relation.source_record_id != record_id or (
            relation.from_manifestation_id != original.manifestation_id
            or relation.to_manifestation_id != corrected.manifestation_id
            or relation.notice_manifestation_id != notice.manifestation_id
        ):
            issues.append(
                _fi_sm2_issue(
                    FiSM2IssueCode.RELATION_ENDPOINT,
                    "official correction relation endpoints do not match the role-owned manifestations",
                    relation.notice_root,
                )
            )
        if relation.before_marker != "(99/20013)" or relation.after_marker != "(99/2013)":
            issues.append(
                _fi_sm2_issue(
                    FiSM2IssueCode.RELATION_MARKER,
                    "SM2 fixed witness must retain the exact erroneous and corrected markers",
                    relation.before_marker,
                    relation.after_marker,
                )
            )
    expected_event_ids = {
        item.manifestation_id
        for item in observation.manifestations
    }
    event_ids = {event.manifestation_id for event in observation.events}
    if event_ids != expected_event_ids or any(
        event.source_record_id != record_id for event in observation.events
    ):
        issues.append(
            _fi_sm2_issue(
                FiSM2IssueCode.EVENT_BINDING,
                "manifestation observation events must cover exactly the three role-owned manifestations",
                record_id,
            )
        )
    else:
        manifestation_by_id = {
            item.manifestation_id: item for item in observation.manifestations
        }
        if any(
            manifestation_by_id[event.manifestation_id].final_locator
            not in event.source_evidence_refs
            for event in observation.events
        ):
            issues.append(
                _fi_sm2_issue(
                    FiSM2IssueCode.EVENT_BINDING,
                    "SM2 observation events must retain the final locator as source evidence",
                    record_id,
                )
            )
    if relation.legal_effect != FI_SM2_NOT_COMPUTED or relation.currentness != FI_SM2_NOT_COMPUTED:
        issues.append(
            _fi_sm2_issue(
                FiSM2IssueCode.RELATION_STATUS,
                "SM2 must leave legal effect and currentness not_computed",
                relation.notice_root,
            )
        )
    if observation.root != observation.recompute_root():
        issues.append(
            _fi_sm2_issue(
                FiSM2IssueCode.ROOT_MISMATCH,
                "SM2 observation root does not rederive from the retained account",
                observation.root,
            )
        )
    if observation.authorizes_mutation or observation.replay_authorized:
        issues.append(
            _fi_sm2_issue(
                FiSM2IssueCode.AUTHORITY_FLAG,
                "SM2 observation is evidence-only and cannot carry mutation authority",
                observation.root,
            )
        )

    status = FiSM2ObservationStatus.QUALIFIED if not issues else FiSM2ObservationStatus.BLOCKED
    return FiSM2ObservationCheck(status, observation, tuple(issues))


def build_fi_sm2_official_correction_observation(
    observation: FiSM2OfficialCorrectionObservation,
) -> FiSM2OfficialCorrectionObservation:
    """Admit a checked SM2 packet, retaining a typed blocker on failure."""

    checked = check_fi_sm2_official_correction_observation(observation)
    if not checked.valid:
        first = checked.issues[0] if checked.issues else None
        detail = first.detail if first is not None else "SM2 observation is invalid"
        raise ValueError(f"SM2 observation blocked: {detail}")
    return observation


def _fi_sm2_fixed_manifestation(
    source_record_id: str,
    *,
    role: FiSM2ManifestationRole,
    locator: str,
    digest: str,
    byte_length: int,
    media_type: str,
    etag: str | None,
    last_modified: str | None,
    cache_control: str | None,
    content_length: int | None,
    source_role: str,
) -> FiSM2ManifestationObservation:
    fetched_at = "2026-08-15T12:57:20Z"
    manifestation = SourceManifestation(
        source_record_id=source_record_id,
        raw_witness_hash=digest,
        media_type=media_type,
        fetched_at=fetched_at,
        locator=Locator("url", locator, byte_length),
        availability=Availability.DIGEST_ONLY,
        keeper_version_hints=KeeperVersionHints(
            etag=etag,
            last_modified=last_modified,
        ),
    )
    return FiSM2ManifestationObservation(
        role=role,
        manifestation=manifestation,
        requested_locator=locator,
        final_locator=locator,
        response=FiSM2HttpObservation(
            status_code=200,
            content_type=media_type,
            etag=etag,
            last_modified=last_modified,
            cache_control=cache_control,
            content_length=content_length,
            redirects=(),
            strict_transport_security=None,
            strict_transport_security_observed=True,
            tls=FiSM2TlsObservation(
                tls_status="not_captured",
                detail="certificate chain not captured by the discovery pass",
            ),
        ),
        byte_length=byte_length,
        jurisdiction="FI",
        work_id=FI_SM2_SDK_100_2013_WORK_ID,
        expression_id=FI_SM2_SDK_100_2013_EXPRESSION_ID,
        language="fin",
        source_role=source_role,
    )


def fi_sm2_sdk_100_2013_observation() -> FiSM2OfficialCorrectionObservation:
    """Return the exact official SDK 100/2013 evidence packet from the handoff note."""

    record = SourceRecord(
        jurisdiction="FI",
        keeper="finlex",
        logical_kind="official_correction_vertical",
        logical_key="sdk:100/2013",
        work_id_hint=FI_SM2_SDK_100_2013_WORK_ID,
    )
    original = _fi_sm2_fixed_manifestation(
        record.source_record_id,
        role=FiSM2ManifestationRole.ORIGINAL_STATUTORY_SURFACE,
        locator="https://www.finlex.fi/fi/lainsaadanto/saadoskokoelma/2013/100",
        digest=FI_SM2_SDK_100_2013_ORIGINAL_HASH,
        byte_length=775518,
        media_type="text/html; charset=utf-8",
        etag='"v96rbohxl0ggeg"',
        last_modified=None,
        cache_control="s-maxage=31536000",
        content_length=775518,
        source_role="original_statutory_surface",
    )
    corrected = _fi_sm2_fixed_manifestation(
        record.source_record_id,
        role=FiSM2ManifestationRole.CORRECTED_KEEPER_SURFACE,
        locator="https://www.finlex.fi/api/media/statute/704807/mainPdf/main.pdf?timestamp=2013-01-30T22%3A00%3A00.000Z",
        digest=FI_SM2_SDK_100_2013_CORRECTED_HASH,
        byte_length=94057,
        media_type="application/pdf",
        etag=None,
        last_modified=None,
        cache_control="s-maxage=31536000",
        content_length=None,
        source_role="corrected_keeper_surface",
    )
    notice = _fi_sm2_fixed_manifestation(
        record.source_record_id,
        role=FiSM2ManifestationRole.OFFICIAL_CORRECTION_NOTICE,
        locator="https://data.finlex.fi/assets/oikaisu_fi.pdf",
        digest=FI_SM2_SDK_100_2013_NOTICE_HASH,
        byte_length=708567,
        media_type="application/pdf",
        etag='W/"acfd7-19fa3a5d108"',
        last_modified="Mon, 27 Jul 2026 12:56:21 GMT",
        cache_control="public, max-age=0",
        content_length=708567,
        source_role="official_correction_notice",
    )
    manifestations = (original, corrected, notice)
    events = tuple(
        ManifestationObservationEvent(
            account_seq=index,
            source_record_id=record.source_record_id,
            manifestation_id=item.manifestation_id,
            source_evidence_refs=(item.final_locator,),
        )
        for index, item in enumerate(manifestations, start=1)
    )
    relation = FiSM2CorrectionRelation(
        source_record_id=record.source_record_id,
        from_manifestation_id=original.manifestation_id,
        to_manifestation_id=corrected.manifestation_id,
        notice_manifestation_id=notice.manifestation_id,
        before_marker="(99/20013)",
        after_marker="(99/2013)",
    )
    source_account = SourceAccount(
        records=(record,),
        manifestations=tuple(item.manifestation for item in manifestations),
        events=events,
    )
    observation = FiSM2OfficialCorrectionObservation(
        source_record=record,
        source_account=source_account,
        manifestations=manifestations,
        events=events,
        relation=relation,
        capture_window="2026-08-15T12:57:05Z/2026-08-15T12:57:20Z",
    )
    return build_fi_sm2_official_correction_observation(observation)


class FiSourceCorrectionKind(StrEnum):
    KEEPER_CORRECTION = "keeper_correction"
    EXTRACTION_CORRECTION = "extraction_correction"
    OFFICIAL_CORRIGENDUM = "official_corrigendum"
    UNRESOLVED = "unresolved"


_FI_VALIDATED_CORRECTION_RULE_ID = (
    "fi.source_correction.validated_official_instrument.v1"
)
_FI_OFFICIAL_CORRECTION_RELATION = "officially_identifies_source_correction"


class FiSourceUnitDisposition(StrEnum):
    UNCHANGED = "unchanged"
    TOUCHED_BY_AMENDMENT = "touched_by_amendment"
    UNTOUCHED_DIFFERENCE = "untouched_difference"


CorrectionEvent: TypeAlias = (
    KeeperCorrectionEvent | ExtractionCorrectionAssertion | OfficialCorrigendumEvent
)


@dataclass(frozen=True, slots=True)
class FiValidatedOfficialCorrectionInstrument:
    """Validated evidence for one official correction instrument.

    This carrier is deliberately narrower than ``FiUntouchedSourceComparison``.
    A caller's correction enum or reference is not validation.  The carrier
    binds the observed instrument bytes (by digest), affected source record
    and unit pair, and the named official relationship.  Even a validated
    carrier emits an evidence-only event here; legal relation-back remains a
    separate, unimplemented policy decision.
    """

    source_record_id: str
    old_source_unit_id: str
    new_source_unit_id: str
    affected_work_id: str
    instrument_ref: str
    instrument_witness_hash: str
    official_relation: str
    validation_rule_id: str = _FI_VALIDATED_CORRECTION_RULE_ID

    def __post_init__(self) -> None:
        for field_name in (
            "source_record_id",
            "old_source_unit_id",
            "new_source_unit_id",
            "affected_work_id",
            "instrument_ref",
            "instrument_witness_hash",
            "official_relation",
            "validation_rule_id",
        ):
            value = getattr(self, field_name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"{field_name} must be non-empty text")
        if not self.instrument_witness_hash.startswith("sha256:"):
            raise ValueError("instrument_witness_hash must be a sha256 witness")
        if len(self.instrument_witness_hash) != len("sha256:") + 64:
            raise ValueError("instrument_witness_hash must be a full sha256 witness")
        if self.official_relation != _FI_OFFICIAL_CORRECTION_RELATION:
            raise ValueError("official correction relation is not registered")
        if self.validation_rule_id != _FI_VALIDATED_CORRECTION_RULE_ID:
            raise ValueError("official correction validation rule is not registered")

    @classmethod
    def from_observed_instrument(
        cls,
        *,
        source_record_id: str,
        old_source_unit_id: str,
        new_source_unit_id: str,
        affected_work_id: str,
        instrument_ref: str,
        instrument_bytes: bytes,
    ) -> "FiValidatedOfficialCorrectionInstrument":
        """Build the carrier only from observed instrument bytes.

        The caller cannot select the legal effect or correction relation.  A
        future acquisition owner may replace this constructor with a stricter
        official-response verifier without changing the census boundary.
        """

        if type(instrument_bytes) is not bytes or not instrument_bytes:
            raise ValueError("official correction instrument bytes are required")
        return cls(
            source_record_id=source_record_id,
            old_source_unit_id=old_source_unit_id,
            new_source_unit_id=new_source_unit_id,
            affected_work_id=affected_work_id,
            instrument_ref=instrument_ref,
            instrument_witness_hash=(
                "sha256:" + hashlib.sha256(instrument_bytes).hexdigest()
            ),
            official_relation=_FI_OFFICIAL_CORRECTION_RELATION,
        )


@dataclass(frozen=True, slots=True)
class FiUntouchedSourceComparison:
    """Two exact source-unit witnesses supplied by an acquisition census."""

    work_id: str
    address: str
    source_record_id: str
    raw_manifestation_id: str
    raw_source_unit_id: str
    consolidated_manifestation_id: str
    consolidated_source_unit_id: str
    raw_text: str
    consolidated_text: str
    amendment_touched: bool
    correction_kind: FiSourceCorrectionKind = FiSourceCorrectionKind.UNRESOLVED
    correction_reason: str = ""
    corrigendum_ref: str = ""
    validated_official_instrument: FiValidatedOfficialCorrectionInstrument | None = None

    def __post_init__(self) -> None:
        for name in (
            "work_id",
            "address",
            "source_record_id",
            "raw_manifestation_id",
            "raw_source_unit_id",
            "consolidated_manifestation_id",
            "consolidated_source_unit_id",
        ):
            value = getattr(self, name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"{name} must be non-empty text")
        if type(self.raw_text) is not str or type(self.consolidated_text) is not str:
            raise TypeError("source comparison texts must be text")
        if type(self.amendment_touched) is not bool:
            raise TypeError("amendment_touched must be bool")
        if type(self.correction_kind) is not FiSourceCorrectionKind:
            raise TypeError("correction_kind must be FiSourceCorrectionKind")
        if self.validated_official_instrument is not None and type(
            self.validated_official_instrument
        ) is not FiValidatedOfficialCorrectionInstrument:
            raise TypeError(
                "validated_official_instrument must be an exact validated carrier"
            )

    @property
    def raw_witness_hash(self) -> str:
        return "sha256:" + hashlib.sha256(self.raw_text.encode("utf-8")).hexdigest()

    @property
    def consolidated_witness_hash(self) -> str:
        return "sha256:" + hashlib.sha256(self.consolidated_text.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class FiSourceCorrectionRow:
    work_id: str
    address: str
    disposition: FiSourceUnitDisposition
    correction_kind: FiSourceCorrectionKind
    raw_witness_hash: str
    consolidated_witness_hash: str
    correction_event_id: str
    delta_id: str
    reason: str
    witness_rule_id: str = FI_SOURCE_CORRECTION_RULE_ID

    def __post_init__(self) -> None:
        if not self.work_id.strip() or not self.address.strip():
            raise ValueError("source correction row requires work/address")
        if type(self.disposition) is not FiSourceUnitDisposition:
            raise TypeError("disposition must be FiSourceUnitDisposition")
        if type(self.correction_kind) is not FiSourceCorrectionKind:
            raise TypeError("correction_kind must be FiSourceCorrectionKind")
        if not self.raw_witness_hash.startswith("sha256:") or not self.consolidated_witness_hash.startswith("sha256:"):
            raise ValueError("source correction row hashes must be sha256 witnesses")
        if len(self.reason) > 400:
            raise ValueError("source correction reason must be at most 400 characters")

    def to_dict(self) -> dict[str, str]:
        return {
            "record_type": "source_correction",
            "rule_id": self.witness_rule_id,
            "work_id": self.work_id,
            "address": self.address,
            "disposition": self.disposition.value,
            "correction_kind": self.correction_kind.value,
            "raw_witness_hash": self.raw_witness_hash,
            "consolidated_witness_hash": self.consolidated_witness_hash,
            "correction_event_id": self.correction_event_id,
            "delta_id": self.delta_id,
            "reason": self.reason,
        }


def _correction_event(comparison: FiUntouchedSourceComparison) -> CorrectionEvent | None:
    reason = comparison.correction_reason.strip() or comparison.correction_kind.value
    if comparison.correction_kind is FiSourceCorrectionKind.KEEPER_CORRECTION:
        return KeeperCorrectionEvent(
            source_record_id=comparison.source_record_id,
            old_manifestation_id=comparison.raw_manifestation_id,
            new_manifestation_id=comparison.consolidated_manifestation_id,
            old_source_unit_id=comparison.raw_source_unit_id,
            new_source_unit_id=comparison.consolidated_source_unit_id,
            reason=reason,
            legal_effect="evidence_only",
        )
    if comparison.correction_kind is FiSourceCorrectionKind.EXTRACTION_CORRECTION:
        return ExtractionCorrectionAssertion(
            manifestation_id=comparison.raw_manifestation_id,
            old_source_unit_id=comparison.raw_source_unit_id,
            new_source_unit_id=comparison.consolidated_source_unit_id,
            reason=reason,
            legal_effect="evidence_only",
        )
    if comparison.correction_kind is FiSourceCorrectionKind.OFFICIAL_CORRIGENDUM:
        instrument = comparison.validated_official_instrument
        if instrument is None:
            return None
        if (
            instrument.source_record_id != comparison.source_record_id
            or instrument.old_source_unit_id != comparison.raw_source_unit_id
            or instrument.new_source_unit_id != comparison.consolidated_source_unit_id
            or instrument.affected_work_id != comparison.work_id
            or instrument.instrument_ref != comparison.corrigendum_ref.strip()
        ):
            return None
        return OfficialCorrigendumEvent(
            source_record_id=comparison.source_record_id,
            old_source_unit_id=comparison.raw_source_unit_id,
            new_source_unit_id=comparison.consolidated_source_unit_id,
            instrument_ref=instrument.instrument_ref,
            correction_kind="text_fix",
            legal_effect="evidence_only",
            reason=(
                "validated official correction instrument observed; legal effect "
                "not computed"
            ),
        )
    return None


def _delta(comparison: FiUntouchedSourceComparison) -> SourceDeltaClassification | None:
    if comparison.raw_text == comparison.consolidated_text:
        return None
    if comparison.correction_kind is FiSourceCorrectionKind.EXTRACTION_CORRECTION:
        unit_delta = SourceUnitDelta.EXTRACTION_CHANGED
    elif comparison.correction_kind is FiSourceCorrectionKind.UNRESOLVED:
        unit_delta = SourceUnitDelta.UNCLASSIFIED
    else:
        unit_delta = SourceUnitDelta.TEXT_CHANGED
    return SourceDeltaClassification(
        source_record_id=comparison.source_record_id,
        from_manifestation_id=comparison.raw_manifestation_id,
        to_manifestation_id=comparison.consolidated_manifestation_id,
        manifestation_delta=ManifestationDelta.BYTE_CHANGED.value,
        from_source_unit_id=comparison.raw_source_unit_id,
        to_source_unit_id=comparison.consolidated_source_unit_id,
        source_unit_delta=unit_delta.value,
        recompute_scope=RecomputeScope.LEGAL_STATE.value,
        classifier_profile=FI_SOURCE_CORRECTION_RULE_ID,
    )


@dataclass(frozen=True, slots=True)
class FiSourceCorrectionCensus:
    """Named account emitted by the untouched-source census.

    ``rows``, ``events``, and ``deltas`` are distinct evidence lanes.  Callers
    consume the named fields so the source-correction, event, and recompute
    accounts cannot be confused by positional unpacking.
    """

    rows: tuple[FiSourceCorrectionRow, ...]
    events: tuple[CorrectionEvent, ...]
    deltas: tuple[SourceDeltaClassification, ...]

def census_untouched_fi_units(
    comparisons: tuple[FiUntouchedSourceComparison, ...] | list[FiUntouchedSourceComparison],
) -> FiSourceCorrectionCensus:
    """Classify every supplied unit and preserve unresolved source evidence."""
    rows: list[FiSourceCorrectionRow] = []
    events: list[CorrectionEvent] = []
    deltas: list[SourceDeltaClassification] = []
    seen: set[tuple[str, str]] = set()
    for comparison in comparisons:
        if type(comparison) is not FiUntouchedSourceComparison:
            raise TypeError("FI source census comparisons must be FiUntouchedSourceComparison")
        identity = (comparison.work_id, comparison.address)
        if identity in seen:
            raise ValueError(f"duplicate FI source comparison {identity!r}")
        seen.add(identity)
        changed = comparison.raw_text != comparison.consolidated_text
        if not changed:
            disposition = FiSourceUnitDisposition.UNCHANGED
        elif comparison.amendment_touched:
            disposition = FiSourceUnitDisposition.TOUCHED_BY_AMENDMENT
        else:
            disposition = FiSourceUnitDisposition.UNTOUCHED_DIFFERENCE
        event = (
            _correction_event(comparison)
            if disposition is FiSourceUnitDisposition.UNTOUCHED_DIFFERENCE
            else None
        )
        delta = _delta(comparison) if changed else None
        if event is not None:
            events.append(event)
        if delta is not None:
            deltas.append(delta)
        reason = comparison.correction_reason.strip() or (
            "untouched source differs from consolidation"
            if disposition is FiSourceUnitDisposition.UNTOUCHED_DIFFERENCE
            else disposition.value
        )
        if (
            disposition is FiSourceUnitDisposition.UNTOUCHED_DIFFERENCE
            and comparison.correction_kind is FiSourceCorrectionKind.OFFICIAL_CORRIGENDUM
            and event is None
        ):
            reason = (
                "official correction proposal retained without a validated "
                "instrument; legal effect not computed"
            )
        rows.append(
            FiSourceCorrectionRow(
                work_id=comparison.work_id,
                address=comparison.address,
                disposition=disposition,
                correction_kind=comparison.correction_kind,
                raw_witness_hash=comparison.raw_witness_hash,
                consolidated_witness_hash=comparison.consolidated_witness_hash,
                correction_event_id=(event.correction_event_id if event is not None else ""),
                delta_id=(delta.delta_id if delta is not None else ""),
                reason=reason[:400],
            )
        )
    return FiSourceCorrectionCensus(
        rows=tuple(rows),
        events=tuple(events),
        deltas=tuple(deltas),
    )


__all__ = [
    "FI_SOURCE_CORRECTION_RULE_ID",
    "FI_SM2_NOT_COMPUTED",
    "FI_SM2_OFFICIAL_CORRECTION_RULE_ID",
    "FI_SM2_OFFICIAL_RELATION",
    "FI_SM2_SDK_100_2013_CORRECTED_HASH",
    "FI_SM2_SDK_100_2013_EXPRESSION_ID",
    "FI_SM2_SDK_100_2013_NOTICE_HASH",
    "FI_SM2_SDK_100_2013_ORIGINAL_HASH",
    "FI_SM2_SDK_100_2013_WORK_ID",
    "FiSM2CorrectionRelation",
    "FiSM2HttpObservation",
    "FiSM2Issue",
    "FiSM2IssueCode",
    "FiSM2ManifestationObservation",
    "FiSM2ManifestationRole",
    "FiSM2ObservationCheck",
    "FiSM2ObservationStatus",
    "FiSM2OfficialCorrectionObservation",
    "FiSM2TlsObservation",
    "FiSourceCorrectionKind",
    "FiSourceUnitDisposition",
    "FiUntouchedSourceComparison",
    "FiSourceCorrectionRow",
    "FiValidatedOfficialCorrectionInstrument",
    "FiSourceCorrectionCensus",
    "build_fi_sm2_official_correction_observation",
    "census_untouched_fi_units",
    "check_fi_sm2_official_correction_observation",
    "fi_sm2_sdk_100_2013_observation",
]
