"""Frozen synthetic test-model module; not an active production owner.

Public reliance certificate carriers.

A reliance certificate is an evidence/projection envelope over an already-computed
semantic output.  Assumptions stay outside semantic object hashes, but the
assumption register root, live assumption assessments, policy, external checker
identity/result, source currentness, and lifecycle head are identity-bearing for
this certificate (public-reliance lifecycle contract).

Constructing a certificate never authorizes mutation, grants a portable permit,
or marks legal/official finality.  ``authorizes_mutation`` is permanently false.

Assurance-case / META-1 consumption of this family remains prohibited until an
owning live-head join is composed into the query surface
(``PUBLIC_RELIANCE_ASSURANCE_CONSUMPTION_PROHIBITED``).
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import ClassVar, Final

from lawvm.core.assumption_register import assumption_register_root
from .assumption_expiry import (
    AssumptionAssessment,
    AssumptionUniverseStatus,
    AssumptionWorldSnapshot,
    assumption_assessments_root,
    blocks_clean_claim,
)
from lawvm.substrate.canonical_json import JsonValue, nfc
from lawvm.substrate.roots import leaf_hash

SCHEMA_CHECKER_IDENTITY: Final[str] = (
    "lawvm.public_reliance.external_checker_identity.internal.v0"
)
SCHEMA_CHECKER_RESULT: Final[str] = (
    "lawvm.public_reliance.external_checker_result.internal.v0"
)
SCHEMA_RELIANCE_CERTIFICATE: Final[str] = (
    "lawvm.public_reliance.certificate.internal.v0"
)

_DOMAIN_CHECKER_IDENTITY: Final[str] = "public_reliance_checker_identity"
_DOMAIN_CHECKER_RESULT: Final[str] = "public_reliance_checker_result"
_DOMAIN_CERTIFICATE: Final[str] = "public_reliance_certificate"

# Quarantine: META-1 / assurance composition must not consume this family as a
# sealed premise while current-head join remains local-ledger-only.
PUBLIC_RELIANCE_ASSURANCE_CONSUMPTION_PROHIBITED: Final[bool] = True


class PublicRelianceCertificateError(ValueError):
    """Malformed public reliance certificate carrier."""


def assert_public_reliance_not_assurance_premise() -> None:
    """Fail closed when an assurance case tries to consume public reliance."""

    if PUBLIC_RELIANCE_ASSURANCE_CONSUMPTION_PROHIBITED:
        raise PublicRelianceCertificateError(
            "public reliance certificates are quarantined from assurance-case "
            "premises until assumption population closure, status rederivation, "
            "and owning-current-head join are closed"
        )


class ExternalCheckerDisposition(StrEnum):
    """Closed checker outcomes bound into a reliance certificate."""

    PASSED = "passed"
    FAILED = "failed"
    BLOCKED = "blocked"
    UNSUPPORTED = "unsupported"
    NOT_RUN = "not_run"


class ReliancePublicStatus(StrEnum):
    """Public status derived at mint from assessments + checker result.

    Query surfaces may further classify certificates as current / stale /
    historical / withdrawn; this field is the mint-time posture only.
    """

    RELIANCE_QUALIFIED = "reliance_qualified"
    QUALIFIED_WITH_RESIDUALS = "qualified_with_residuals"
    BLOCKED_BY_ASSUMPTION = "blocked_by_assumption"
    BLOCKED_BY_CHECKER = "blocked_by_checker"
    NOT_RELIANCE_GRADE = "not_reliance_grade"


def _text[T](value: T, field_name: str) -> str:
    if type(value) is not str or not value.strip() or value != nfc(value):
        raise PublicRelianceCertificateError(
            f"{field_name} must be canonical NFC text"
        )
    if value != value.strip():
        raise PublicRelianceCertificateError(
            f"{field_name} must not carry surrounding whitespace"
        )
    return value


def _hash[T](value: T, field_name: str) -> str:
    text = _text(value, field_name)
    if len(text) != 71 or not text.startswith("sha256:"):
        raise PublicRelianceCertificateError(
            f"{field_name} must be a sha256 content hash"
        )
    try:
        int(text[7:], 16)
    except ValueError as exc:
        raise PublicRelianceCertificateError(
            f"{field_name} has non-hex digest text"
        ) from exc
    return text


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ExternalCheckerIdentity:
    """Independent checker implementation bound into reliance identity."""

    checker_id: str
    implementation_digest: str
    version: str
    identity_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "checker_id", _text(self.checker_id, "checker_id"))
        object.__setattr__(
            self,
            "implementation_digest",
            _hash(self.implementation_digest, "implementation_digest"),
        )
        object.__setattr__(self, "version", _text(self.version, "version"))
        object.__setattr__(
            self, "identity_root", leaf_hash(_DOMAIN_CHECKER_IDENTITY, self._body())
        )

    def _body(self) -> dict[str, JsonValue]:
        return {
            "schema": SCHEMA_CHECKER_IDENTITY,
            "checker_id": self.checker_id,
            "implementation_digest": self.implementation_digest,
            "version": self.version,
        }

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._body(), "identity_root": self.identity_root}


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ExternalCheckerResult:
    """One checker run result bound into reliance identity."""

    identity: ExternalCheckerIdentity
    disposition: ExternalCheckerDisposition
    result_digest: str
    detail: str
    result_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not isinstance(self.identity, ExternalCheckerIdentity):
            raise PublicRelianceCertificateError(
                "identity must be ExternalCheckerIdentity"
            )
        if not isinstance(self.disposition, ExternalCheckerDisposition):
            raise PublicRelianceCertificateError(
                "disposition must be ExternalCheckerDisposition"
            )
        object.__setattr__(
            self, "result_digest", _hash(self.result_digest, "result_digest")
        )
        object.__setattr__(self, "detail", _text(self.detail, "detail"))
        object.__setattr__(
            self, "result_root", leaf_hash(_DOMAIN_CHECKER_RESULT, self._body())
        )

    def _body(self) -> dict[str, JsonValue]:
        return {
            "schema": SCHEMA_CHECKER_RESULT,
            "checker_identity_root": self.identity.identity_root,
            "disposition": self.disposition.value,
            "result_digest": self.result_digest,
            "detail": self.detail,
        }

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            **self._body(),
            "result_root": self.result_root,
            "identity": self.identity.to_canonical_dict(),
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class PublicRelianceCertificate:
    """Public reliance envelope over a semantic output root.

    ``semantic_output_root`` is referenced, never re-hashed into a semantic
    object.  Changing assumptions, policy, checker, source currentness, or
    lifecycle head changes ``reliance_certificate_root``.
    """

    subject_id: str
    semantic_output_root: str
    assumption_register_root: str
    assumption_universe_status: AssumptionUniverseStatus
    assumption_assessments: tuple[AssumptionAssessment, ...]
    assumption_assessments_root: str
    policy_root: str
    checker_result: ExternalCheckerResult
    source_currentness_root: str
    lifecycle_head: str
    world_snapshot_id: str
    public_status: ReliancePublicStatus
    reliance_certificate_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "subject_id", _text(self.subject_id, "subject_id"))
        object.__setattr__(
            self,
            "semantic_output_root",
            _hash(self.semantic_output_root, "semantic_output_root"),
        )
        object.__setattr__(
            self,
            "assumption_register_root",
            _hash(self.assumption_register_root, "assumption_register_root"),
        )
        if not isinstance(self.assumption_universe_status, AssumptionUniverseStatus):
            raise PublicRelianceCertificateError(
                "assumption_universe_status must be AssumptionUniverseStatus"
            )
        if type(self.assumption_assessments) is not tuple:
            raise PublicRelianceCertificateError(
                "assumption_assessments must be exactly tuple"
            )
        for index, assessment in enumerate(self.assumption_assessments):
            if not isinstance(assessment, AssumptionAssessment):
                raise PublicRelianceCertificateError(
                    f"assumption_assessments[{index}] must be AssumptionAssessment"
                )
        expected_assessments_root = assumption_assessments_root(
            self.assumption_assessments
        )
        object.__setattr__(
            self,
            "assumption_assessments_root",
            _hash(self.assumption_assessments_root, "assumption_assessments_root"),
        )
        if self.assumption_assessments_root != expected_assessments_root:
            raise PublicRelianceCertificateError(
                "assumption_assessments_root must equal the SetRoot of assessments"
            )
        object.__setattr__(self, "policy_root", _hash(self.policy_root, "policy_root"))
        if not isinstance(self.checker_result, ExternalCheckerResult):
            raise PublicRelianceCertificateError(
                "checker_result must be ExternalCheckerResult"
            )
        object.__setattr__(
            self,
            "source_currentness_root",
            _hash(self.source_currentness_root, "source_currentness_root"),
        )
        object.__setattr__(
            self, "lifecycle_head", _hash(self.lifecycle_head, "lifecycle_head")
        )
        object.__setattr__(
            self,
            "world_snapshot_id",
            _hash(self.world_snapshot_id, "world_snapshot_id"),
        )
        if not isinstance(self.public_status, ReliancePublicStatus):
            raise PublicRelianceCertificateError(
                "public_status must be ReliancePublicStatus"
            )
        expected_status = derive_public_status(
            self.assumption_assessments,
            self.checker_result,
            assumption_universe_status=self.assumption_universe_status,
        )
        if self.public_status is not expected_status:
            raise PublicRelianceCertificateError(
                "public_status must rederive from assessments, checker "
                f"disposition, and assumption_universe_status (got "
                f"{self.public_status.value!r}, expected {expected_status.value!r})"
            )
        object.__setattr__(
            self,
            "reliance_certificate_root",
            leaf_hash(_DOMAIN_CERTIFICATE, self._identity_body()),
        )

    def _identity_body(self) -> dict[str, JsonValue]:
        return {
            "schema": SCHEMA_RELIANCE_CERTIFICATE,
            "subject_id": self.subject_id,
            "semantic_output_root": self.semantic_output_root,
            "assumption_register_root": self.assumption_register_root,
            "assumption_universe_status": self.assumption_universe_status.value,
            "assumption_assessments_root": self.assumption_assessments_root,
            "policy_root": self.policy_root,
            "checker_identity_root": self.checker_result.identity.identity_root,
            "checker_result_root": self.checker_result.result_root,
            "source_currentness_root": self.source_currentness_root,
            "lifecycle_head": self.lifecycle_head,
            "world_snapshot_id": self.world_snapshot_id,
            "public_status": self.public_status.value,
            "authorizes_mutation": False,
            "grants_execution_permit": False,
        }

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            **self._identity_body(),
            "reliance_certificate_root": self.reliance_certificate_root,
            "assumption_assessments": [
                a.to_canonical_dict() for a in self.assumption_assessments
            ],
            "checker_result": self.checker_result.to_canonical_dict(),
        }


def derive_public_status(
    assessments: Sequence[AssumptionAssessment],
    checker_result: ExternalCheckerResult,
    *,
    assumption_universe_status: AssumptionUniverseStatus,
) -> ReliancePublicStatus:
    """Mint-time public posture from universe closure + assessments + checker."""

    if not isinstance(assumption_universe_status, AssumptionUniverseStatus):
        raise PublicRelianceCertificateError(
            "assumption_universe_status must be AssumptionUniverseStatus"
        )
    if assumption_universe_status is not AssumptionUniverseStatus.CLOSED:
        return ReliancePublicStatus.NOT_RELIANCE_GRADE
    if blocks_clean_claim(assessments):
        return ReliancePublicStatus.BLOCKED_BY_ASSUMPTION
    if checker_result.disposition in {
        ExternalCheckerDisposition.FAILED,
        ExternalCheckerDisposition.BLOCKED,
    }:
        return ReliancePublicStatus.BLOCKED_BY_CHECKER
    if checker_result.disposition is ExternalCheckerDisposition.PASSED:
        if any(a.effect == "qualifies" for a in assessments):
            return ReliancePublicStatus.QUALIFIED_WITH_RESIDUALS
        return ReliancePublicStatus.RELIANCE_QUALIFIED
    return ReliancePublicStatus.NOT_RELIANCE_GRADE


def mint_public_reliance_certificate[T](
    *,
    subject_id: str,
    semantic_output_root: str,
    assumptions: Sequence[T],
    assessments: Sequence[AssumptionAssessment],
    assumption_universe_status: AssumptionUniverseStatus,
    policy_root: str,
    checker_result: ExternalCheckerResult,
    source_currentness_root: str,
    lifecycle_head: str,
    world: AssumptionWorldSnapshot,
) -> PublicRelianceCertificate:
    """Mint a reliance certificate; never a mutation permit.

    Requires a closed assumption universe and a one-to-one join between
    assumption register ids and assessed assumption ids.
    """

    from lawvm.core.assumption_register import AssumptionRegister

    typed_assumptions: list[AssumptionRegister] = []
    for index, item in enumerate(assumptions):
        if not isinstance(item, AssumptionRegister):
            raise PublicRelianceCertificateError(
                f"assumptions[{index}] must be AssumptionRegister"
            )
        typed_assumptions.append(item)
    typed_assessments = tuple(assessments)
    assumption_ids = {item.assumption_id() for item in typed_assumptions}
    assessed_ids = {item.assumption_id for item in typed_assessments}
    if assumption_ids != assessed_ids:
        raise PublicRelianceCertificateError(
            "assumption register ids must equal assessed assumption ids exactly "
            f"(register={tuple(sorted(assumption_ids))!r}, "
            f"assessed={tuple(sorted(assessed_ids))!r})"
        )
    status = derive_public_status(
        typed_assessments,
        checker_result,
        assumption_universe_status=assumption_universe_status,
    )
    return PublicRelianceCertificate(
        subject_id=subject_id,
        semantic_output_root=semantic_output_root,
        assumption_register_root=assumption_register_root(typed_assumptions),
        assumption_universe_status=assumption_universe_status,
        assumption_assessments=typed_assessments,
        assumption_assessments_root=assumption_assessments_root(typed_assessments),
        policy_root=policy_root,
        checker_result=checker_result,
        source_currentness_root=source_currentness_root,
        lifecycle_head=lifecycle_head,
        world_snapshot_id=world.snapshot_id,
        public_status=status,
    )
