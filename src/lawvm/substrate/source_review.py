"""Typed review attestation for extraction-correction evidence.

The correction assertion, source delta account, and source-account correction
record remain the source-plane owners of lineage.  This module only records a
review proposition over those exact objects.  A positive conclusion is never
an execution or mutation permit.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import ClassVar

from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.roots import leaf_hash, set_root
from lawvm.substrate.source import ExtractionCorrectionAssertion
from lawvm.substrate.source_history import (
    SourceAccount,
    SourceHistoryResidual,
    SourceResidualCode,
)


_HASH_PREFIX = "sha256:"
_HASH_LENGTH = len(_HASH_PREFIX) + 64


def _hash(value: str, field_name: str) -> None:
    if type(value) is not str or not value.startswith(_HASH_PREFIX) or len(value) != _HASH_LENGTH:
        raise ValueError(f"{field_name} must be a sha256: identifier")
    try:
        int(value[len(_HASH_PREFIX) :], 16)
    except ValueError as exc:
        raise ValueError(f"{field_name} must contain hexadecimal digest text") from exc


def _token(value: str, field_name: str) -> None:
    if type(value) is not str or not value or value != value.strip() or any(
        char.isspace() for char in value
    ):
        raise ValueError(f"{field_name} must be non-empty token text")


def _text(value: str, field_name: str) -> None:
    if type(value) is not str or not value or value != value.strip():
        raise ValueError(f"{field_name} must be non-empty stripped text")


class ExtractionCorrectionReviewConclusion(StrEnum):
    """Closed outcomes for one exact correction-review proposition."""

    ACCEPTED = "accepted"
    REJECTED = "rejected"
    UNRESOLVED = "unresolved"
    WITHDRAWN = "withdrawn"


class ExtractionCorrectionSubjectStatus(StrEnum):
    """Whether a later subject change invalidates this review."""

    STABLE = "stable"
    INVALIDATED = "invalidated"


@dataclass(frozen=True, slots=True)
class ExtractionCorrectionReviewAttestation:
    """Review evidence for one exact extraction-correction assertion.

    The old/new revision roots and correspondence root are copied from the
    source delta account at review time.  They are commitments, not a command
    to apply the correction.  ``subject_status`` makes invalidation explicit;
    it is not inferred from a stale Boolean on a legacy correction row.
    """

    correction_event_id: str
    delta_account_id: str
    old_revision_root: str
    new_revision_root: str
    manifestation_id: str
    input_root: str
    subject_root: str
    reviewer_id: str
    reviewer_capacity: str
    protocol_id: str
    policy_root: str
    conclusion: ExtractionCorrectionReviewConclusion
    recorded_at: str
    evidence_root: str
    subject_status: ExtractionCorrectionSubjectStatus = ExtractionCorrectionSubjectStatus.STABLE
    supersedes_attestation_id: str | None = None
    retracts_attestation_id: str | None = None
    schema: str = "lawvm.extraction_correction_review_attestation.internal.v1"

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        for value, field_name in (
            (self.correction_event_id, "correction_event_id"),
            (self.delta_account_id, "delta_account_id"),
            (self.old_revision_root, "old_revision_root"),
            (self.new_revision_root, "new_revision_root"),
            (self.manifestation_id, "manifestation_id"),
            (self.input_root, "input_root"),
            (self.subject_root, "subject_root"),
            (self.policy_root, "policy_root"),
            (self.evidence_root, "evidence_root"),
        ):
            _hash(value, field_name)
        for value, field_name in (
            (self.reviewer_id, "reviewer_id"),
            (self.reviewer_capacity, "reviewer_capacity"),
            (self.protocol_id, "protocol_id"),
        ):
            _token(value, field_name)
        if not isinstance(self.conclusion, ExtractionCorrectionReviewConclusion):
            raise TypeError("conclusion must be ExtractionCorrectionReviewConclusion")
        if not isinstance(self.subject_status, ExtractionCorrectionSubjectStatus):
            raise TypeError("subject_status must be ExtractionCorrectionSubjectStatus")
        _text(self.recorded_at, "recorded_at")
        for value, field_name in (
            (self.supersedes_attestation_id, "supersedes_attestation_id"),
            (self.retracts_attestation_id, "retracts_attestation_id"),
        ):
            if value is not None:
                _hash(value, field_name)
                if value == self.attestation_id:
                    raise ValueError("attestation cannot refer to itself")

    def to_canonical_dict(self, *, include_id: bool = True) -> dict[str, JsonValue]:
        body: dict[str, JsonValue] = {
            "schema": self.schema,
            "correction_event_id": self.correction_event_id,
            "delta_account_id": self.delta_account_id,
            "old_revision_root": self.old_revision_root,
            "new_revision_root": self.new_revision_root,
            "manifestation_id": self.manifestation_id,
            "input_root": self.input_root,
            "subject_root": self.subject_root,
            "reviewer_id": self.reviewer_id,
            "reviewer_capacity": self.reviewer_capacity,
            "protocol_id": self.protocol_id,
            "policy_root": self.policy_root,
            "conclusion": self.conclusion.value,
            "recorded_at": self.recorded_at,
            "evidence_root": self.evidence_root,
            "subject_status": self.subject_status.value,
            "supersedes_attestation_id": self.supersedes_attestation_id,
            "retracts_attestation_id": self.retracts_attestation_id,
        }
        if include_id:
            body["attestation_id"] = self.attestation_id
        return body

    @property
    def attestation_id(self) -> str:
        return leaf_hash(
            "extraction_correction_review_attestation",
            self.to_canonical_dict(include_id=False),
        )


def _residual(
    code: SourceResidualCode,
    subject: str,
    detail: str,
    refs: tuple[str, ...] = (),
) -> SourceHistoryResidual:
    return SourceHistoryResidual(
        code=code,
        subject=subject,
        detail=detail,
        source_evidence_refs=refs,
    )


def _compare(
    residuals: list[SourceHistoryResidual],
    *,
    expected: str,
    actual: str,
    subject: str,
    detail: str,
    code: SourceResidualCode,
) -> None:
    if expected != actual:
        residuals.append(_residual(code, subject, detail, (expected, actual)))


def check_extraction_correction_review(
    account: SourceAccount,
    assertion: ExtractionCorrectionAssertion,
    attestation: ExtractionCorrectionReviewAttestation,
    *,
    expected_policy_root: str | None = None,
) -> tuple[SourceHistoryResidual, ...]:
    """Close one review against retained correction and delta evidence."""

    if type(account) is not SourceAccount:
        raise TypeError("account must be exactly SourceAccount")
    if type(assertion) is not ExtractionCorrectionAssertion:
        raise TypeError("assertion must be exactly ExtractionCorrectionAssertion")
    if type(attestation) is not ExtractionCorrectionReviewAttestation:
        raise TypeError("attestation must be exactly ExtractionCorrectionReviewAttestation")
    if expected_policy_root is not None:
        _hash(expected_policy_root, "expected_policy_root")
    residuals: list[SourceHistoryResidual] = []
    subject = attestation.attestation_id
    _compare(
        residuals,
        expected=assertion.correction_event_id,
        actual=attestation.correction_event_id,
        subject=subject,
        detail="review attestation does not name the supplied extraction correction",
        code=SourceResidualCode.EXTRACTION_REVIEW_ASSERTION_MISMATCH,
    )
    _compare(
        residuals,
        expected=assertion.manifestation_id,
        actual=attestation.manifestation_id,
        subject=subject,
        detail="review attestation manifestation does not close over the assertion",
        code=SourceResidualCode.EXTRACTION_REVIEW_MANIFESTATION_MISMATCH,
    )
    correction = account.correction_map.get(attestation.correction_event_id)
    if correction is None:
        residuals.append(
            _residual(
                SourceResidualCode.EXTRACTION_REVIEW_CORRECTION_UNKNOWN,
                subject,
                "review attestation names a correction absent from the source account",
                (attestation.correction_event_id,),
            )
        )
    else:
        _compare(
            residuals,
            expected=correction.delta_account_id,
            actual=attestation.delta_account_id,
            subject=subject,
            detail="review attestation delta does not close over the correction record",
            code=SourceResidualCode.EXTRACTION_REVIEW_DELTA_MISMATCH,
        )
        _compare(
            residuals,
            expected=correction.from_manifestation_id,
            actual=attestation.manifestation_id,
            subject=subject,
            detail="review attestation does not name the correction input manifestation",
            code=SourceResidualCode.EXTRACTION_REVIEW_MANIFESTATION_MISMATCH,
        )
        _compare(
            residuals,
            expected=correction.to_manifestation_id,
            actual=attestation.manifestation_id,
            subject=subject,
            detail="extraction review must stay on one manifestation input",
            code=SourceResidualCode.EXTRACTION_REVIEW_MANIFESTATION_MISMATCH,
        )
        if correction.correction_kind != "extraction_revision":
            residuals.append(
                _residual(
                    SourceResidualCode.EXTRACTION_REVIEW_ASSERTION_MISMATCH,
                    subject,
                    "review attestation is attached to a non-extraction correction record",
                    (correction.correction_kind,),
                )
            )
    manifestation = account.manifestation_map.get(attestation.manifestation_id)
    if manifestation is None:
        residuals.append(
            _residual(
                SourceResidualCode.EXTRACTION_REVIEW_MANIFESTATION_MISMATCH,
                subject,
                "review attestation names a manifestation absent from the source account",
                (attestation.manifestation_id,),
            )
        )
    else:
        _compare(
            residuals,
            expected=manifestation.raw_witness_hash,
            actual=attestation.input_root,
            subject=subject,
            detail="review attestation input root differs from the manifestation byte witness",
            code=SourceResidualCode.EXTRACTION_REVIEW_INPUT_ROOT_MISMATCH,
        )
    delta = account.delta_map.get(attestation.delta_account_id)
    if delta is None:
        residuals.append(
            _residual(
                SourceResidualCode.EXTRACTION_REVIEW_DELTA_UNKNOWN,
                subject,
                "review attestation names a delta account absent from the source account",
                (attestation.delta_account_id,),
            )
        )
    else:
        if correction is not None:
            _compare(
                residuals,
                expected=correction.source_record_id,
                actual=delta.source_record_id,
                subject=subject,
                detail="review delta does not belong to the correction source record",
                code=SourceResidualCode.EXTRACTION_REVIEW_DELTA_MISMATCH,
            )
            _compare(
                residuals,
                expected=correction.from_manifestation_id,
                actual=delta.from_manifestation_id,
                subject=subject,
                detail="review delta starts at a different manifestation",
                code=SourceResidualCode.EXTRACTION_REVIEW_DELTA_MISMATCH,
            )
            _compare(
                residuals,
                expected=correction.to_manifestation_id,
                actual=delta.to_manifestation_id,
                subject=subject,
                detail="review delta ends at a different manifestation",
                code=SourceResidualCode.EXTRACTION_REVIEW_DELTA_MISMATCH,
            )
        _compare(
            residuals,
            expected=set_root("source_unit_revision", delta.old_revision_ids),
            actual=attestation.old_revision_root,
            subject=subject,
            detail="review attestation old revision root differs from the total delta population",
            code=SourceResidualCode.EXTRACTION_REVIEW_OLD_ROOT_MISMATCH,
        )
        _compare(
            residuals,
            expected=set_root("source_unit_revision", delta.new_revision_ids),
            actual=attestation.new_revision_root,
            subject=subject,
            detail="review attestation new revision root differs from the total delta population",
            code=SourceResidualCode.EXTRACTION_REVIEW_NEW_ROOT_MISMATCH,
        )
        _compare(
            residuals,
            expected=delta.correspondence_root,
            actual=attestation.subject_root,
            subject=subject,
            detail="review attestation subject root differs from the delta correspondence root",
            code=SourceResidualCode.EXTRACTION_REVIEW_SUBJECT_ROOT_MISMATCH,
        )
        if assertion.old_source_unit_id not in delta.old_revision_ids:
            residuals.append(
                _residual(
                    SourceResidualCode.EXTRACTION_REVIEW_OLD_REVISION_MISMATCH,
                    subject,
                    "assertion old source unit is outside the reviewed old revision population",
                    (assertion.old_source_unit_id,),
                )
            )
        if assertion.new_source_unit_id not in delta.new_revision_ids:
            residuals.append(
                _residual(
                    SourceResidualCode.EXTRACTION_REVIEW_NEW_REVISION_MISMATCH,
                    subject,
                    "assertion new source unit is outside the reviewed new revision population",
                    (assertion.new_source_unit_id,),
                )
            )
    if expected_policy_root is not None:
        _compare(
            residuals,
            expected=expected_policy_root,
            actual=attestation.policy_root,
            subject=subject,
            detail="review attestation was recorded under a different policy root",
            code=SourceResidualCode.EXTRACTION_REVIEW_POLICY_MISMATCH,
        )
    if (
        attestation.supersedes_attestation_id is not None
        and attestation.retracts_attestation_id is not None
    ):
        residuals.append(
            _residual(
                SourceResidualCode.EXTRACTION_REVIEW_RELATION_INVALID,
                subject,
                "review attestation cannot supersede and retract in one relation",
            )
        )
    if (
        attestation.retracts_attestation_id is not None
        and attestation.conclusion is not ExtractionCorrectionReviewConclusion.WITHDRAWN
    ):
        residuals.append(
            _residual(
                SourceResidualCode.EXTRACTION_REVIEW_RELATION_INVALID,
                subject,
                "a retraction relation requires a withdrawn review conclusion",
            )
        )
    if (
        attestation.subject_status is ExtractionCorrectionSubjectStatus.INVALIDATED
        and attestation.conclusion is ExtractionCorrectionReviewConclusion.ACCEPTED
    ):
        residuals.append(
            _residual(
                SourceResidualCode.EXTRACTION_REVIEW_SUBJECT_INVALIDATION,
                subject,
                "an invalidated review subject cannot retain an accepted conclusion",
            )
        )
    return tuple(residuals)


__all__ = [
    "ExtractionCorrectionReviewAttestation",
    "ExtractionCorrectionReviewConclusion",
    "ExtractionCorrectionSubjectStatus",
    "check_extraction_correction_review",
]
