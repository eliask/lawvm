"""Exact acquisition-to-substrate source crosswalk.

The extraction pipeline and the substrate source owner intentionally expose
phase-distinct ``SourceManifestation`` carriers.  This module binds one
existing pair without re-keying either object and without claiming that either
manifestation is authentic, current, or fit to authorize replay.

The crosswalk is deliberately narrower than a source-policy result.  It only
checks facts both typed manifestations already carry: the raw-byte digest,
locator value, media type, fetch timestamp, and source-record parent.  A
frontend's source-role taxonomy is retained as acquisition evidence but is not
silently mapped into the substrate's logical-kind vocabulary.
"""

from dataclasses import dataclass, replace
from datetime import datetime, UTC
from enum import StrEnum
import hashlib
from typing import ClassVar, Final

from lawvm.core.source_document.extraction import (
    SourceManifestation as AcquisitionSourceManifestation,
)
from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.roots import leaf_hash
from lawvm.substrate.source import SourceManifestation, SourceRecord

_SHA256_LENGTH: Final[int] = 64
_SHA256_PREFIX: Final[str] = "sha256:"


class SourceAcquisitionCrosswalkError(ValueError):
    """A crosswalk input is malformed or does not bind exactly."""


class SourceAcquisitionCrosswalkStatus(StrEnum):
    """Whether the two phase-distinct manifestations bind exactly."""

    EXACT = "exact"
    BLOCKED = "blocked"


class SourceAcquisitionCrosswalkCode(StrEnum):
    """Closed mismatch vocabulary for the acquisition crosswalk."""

    INPUT_TYPE = "acquisition_crosswalk_input_type"
    DIGEST_FORMAT = "acquisition_crosswalk_digest_format"
    BYTE_DIGEST_MISMATCH = "acquisition_crosswalk_byte_digest_mismatch"
    MANIFESTATION_DIGEST_MISMATCH = "acquisition_crosswalk_manifestation_digest_mismatch"
    SOURCE_RECORD_MISMATCH = "acquisition_crosswalk_source_record_mismatch"
    LOCATOR_MISMATCH = "acquisition_crosswalk_locator_mismatch"
    LOCATOR_BYTE_COUNT_MISMATCH = "acquisition_crosswalk_locator_byte_count_mismatch"
    MEDIA_TYPE_MISMATCH = "acquisition_crosswalk_media_type_mismatch"
    FETCH_TIME_MISMATCH = "acquisition_crosswalk_fetch_time_mismatch"
    FETCH_TIME_FORMAT = "acquisition_crosswalk_fetch_time_format"


@dataclass(frozen=True, slots=True, match_args=False)
class SourceAcquisitionCrosswalkIssue:
    """A retained, typed disagreement between acquisition and substrate."""

    code: SourceAcquisitionCrosswalkCode
    detail: str
    source_evidence_refs: tuple[str, ...] = ()
    blocking: bool = True

    def __post_init__(self) -> None:
        if not isinstance(self.code, SourceAcquisitionCrosswalkCode):
            raise TypeError("code must be SourceAcquisitionCrosswalkCode")
        if type(self.detail) is not str or not self.detail.strip():
            raise ValueError("detail must be non-empty text")
        if type(self.source_evidence_refs) is not tuple:
            raise TypeError("source_evidence_refs must be tuple[str, ...]")
        if any(type(item) is not str or not item.strip() for item in self.source_evidence_refs):
            raise ValueError("source_evidence_refs must contain non-empty text")
        if len(set(self.source_evidence_refs)) != len(self.source_evidence_refs):
            raise ValueError("source_evidence_refs must not contain duplicates")
        if type(self.blocking) is not bool:
            raise TypeError("blocking must be bool")

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "code": self.code.value,
            "detail": self.detail,
            "source_evidence_refs": list(self.source_evidence_refs),
            "blocking": self.blocking,
        }


@dataclass(frozen=True, slots=True, match_args=False)
class SourceAcquisitionCrosswalkCheckResult:
    """Independent evidence from checking one acquisition/source pair."""

    status: SourceAcquisitionCrosswalkStatus
    source_record_id: str
    manifestation_id: str
    acquisition_artifact_digest: str
    observed_byte_digest: str
    issues: tuple[SourceAcquisitionCrosswalkIssue, ...] = ()
    result_root: str = ""

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not isinstance(self.status, SourceAcquisitionCrosswalkStatus):
            raise TypeError("status must be SourceAcquisitionCrosswalkStatus")
        for field_name in ("source_record_id", "manifestation_id"):
            value = getattr(self, field_name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"{field_name} must be non-empty text")
        for field_name in ("acquisition_artifact_digest", "observed_byte_digest"):
            value = getattr(self, field_name)
            if type(value) is not str:
                raise TypeError(f"{field_name} must be text")
        if type(self.issues) is not tuple:
            raise TypeError("issues must be tuple[SourceAcquisitionCrosswalkIssue, ...]")
        if any(type(item) is not SourceAcquisitionCrosswalkIssue for item in self.issues):
            raise TypeError("issues must contain exactly SourceAcquisitionCrosswalkIssue values")
        if self.result_root:
            if not _is_prefixed_sha256(self.result_root):
                raise ValueError("result_root must be a sha256 identifier")
        else:
            object.__setattr__(self, "result_root", self.recompute_result_root())

    def with_fields(self, **changes: object) -> "SourceAcquisitionCrosswalkCheckResult":
        """Named successor: patch init fields; recomputes empty result_root."""
        allowed = {
            "status",
            "source_record_id",
            "manifestation_id",
            "acquisition_artifact_digest",
            "observed_byte_digest",
            "issues",
            "result_root",
        }
        unknown = set(changes) - allowed
        if unknown:
            raise TypeError(
                "SourceAcquisitionCrosswalkCheckResult.with_fields() got unexpected "
                "field(s): " + ", ".join(sorted(unknown))
            )
        body_keys = allowed - {"result_root"}
        if body_keys & set(changes) and "result_root" not in changes:
            changes = {**changes, "result_root": ""}
        return replace(self, **changes)  # type: ignore[arg-type]

    @property
    def valid(self) -> bool:
        return (
            self.status is SourceAcquisitionCrosswalkStatus.EXACT
            and not self.issues
            and self.result_root == self.recompute_result_root()
        )

    @property
    def result_id(self) -> str:
        return leaf_hash("source_acquisition_crosswalk_check", self.to_canonical_dict())

    def recompute_result_root(self) -> str:
        return leaf_hash("source_acquisition_crosswalk_result", self._body())

    def _body(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.source_acquisition_crosswalk_check.internal.v1",
            "status": self.status.value,
            "source_record_id": self.source_record_id,
            "manifestation_id": self.manifestation_id,
            "acquisition_artifact_digest": self.acquisition_artifact_digest,
            "observed_byte_digest": self.observed_byte_digest,
            "issues": [item.to_canonical_dict() for item in self.issues],
            "authorizes_mutation": False,
            "replay_authorized": False,
        }

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._body(), "result_root": self.result_root}


@dataclass(frozen=True, slots=True, match_args=False)
class SourceAcquisitionCrosswalk:
    """An exact, immutable binding of acquisition and substrate records.

    Construction is the admission boundary: a carrier cannot represent a
    mismatch.  Call :func:`check_source_acquisition_crosswalk` when a caller
    needs a retained blocked result instead of an admitted crosswalk.
    """

    source_record_id: str
    manifestation_id: str
    acquisition_artifact_digest: str
    acquisition_locator: str
    acquisition_source_role: str
    acquisition_fetched_at: str
    acquisition_media_type: str
    substrate_locator: str
    substrate_fetched_at: str
    substrate_media_type: str
    observed_byte_digest: str

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        for field_name in (
            "source_record_id",
            "manifestation_id",
            "acquisition_artifact_digest",
            "acquisition_locator",
            "acquisition_source_role",
            "acquisition_fetched_at",
            "substrate_locator",
            "substrate_fetched_at",
            "observed_byte_digest",
        ):
            value = getattr(self, field_name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"{field_name} must be non-empty text")
        for field_name in ("acquisition_media_type", "substrate_media_type"):
            value = getattr(self, field_name)
            if type(value) is not str:
                raise TypeError(f"{field_name} must be text")
        if not _is_bare_sha256(self.acquisition_artifact_digest):
            raise ValueError("acquisition_artifact_digest must be lowercase bare SHA-256 hex")
        if not _is_prefixed_sha256(self.manifestation_id):
            raise ValueError("manifestation_id must be a sha256 identifier")
        if not _is_prefixed_sha256(self.source_record_id):
            raise ValueError("source_record_id must be a sha256 identifier")
        if self.observed_byte_digest != _SHA256_PREFIX + self.acquisition_artifact_digest:
            raise ValueError("observed_byte_digest must match acquisition_artifact_digest")
        if self.acquisition_locator != self.substrate_locator:
            raise ValueError("acquisition and substrate locator values must agree")
        if self.acquisition_media_type != self.substrate_media_type:
            raise ValueError("acquisition and substrate media types must agree")
        acquisition_time = _parse_substrate_time(self.acquisition_fetched_at)
        substrate_time = _parse_substrate_time(self.substrate_fetched_at)
        if acquisition_time is None or substrate_time is None:
            raise ValueError("crosswalk fetched_at values must be ISO-8601 timestamps")
        if _acquisition_time(acquisition_time) != _acquisition_time(substrate_time):
            raise ValueError("acquisition and substrate fetch times must agree")

    @property
    def crosswalk_id(self) -> str:
        return leaf_hash("source_acquisition_crosswalk", self.to_canonical_dict(include_id=False))

    def to_canonical_dict(self, *, include_id: bool = True) -> dict[str, JsonValue]:
        body: dict[str, JsonValue] = {
            "schema": "lawvm.source_acquisition_crosswalk.internal.v1",
            "source_record_id": self.source_record_id,
            "manifestation_id": self.manifestation_id,
            "acquisition_artifact_digest": self.acquisition_artifact_digest,
            "acquisition_locator": self.acquisition_locator,
            "acquisition_source_role": self.acquisition_source_role,
            "acquisition_fetched_at": self.acquisition_fetched_at,
            "acquisition_media_type": self.acquisition_media_type,
            "substrate_locator": self.substrate_locator,
            "substrate_fetched_at": self.substrate_fetched_at,
            "substrate_media_type": self.substrate_media_type,
            "observed_byte_digest": self.observed_byte_digest,
            "authorizes_mutation": False,
            "replay_authorized": False,
        }
        if include_id:
            body["crosswalk_id"] = self.crosswalk_id
        return body


def _issue(
    code: SourceAcquisitionCrosswalkCode,
    detail: str,
    *refs: str,
) -> SourceAcquisitionCrosswalkIssue:
    return SourceAcquisitionCrosswalkIssue(code, detail, tuple(refs))


def _is_bare_sha256(value: str) -> bool:
    return (
        type(value) is str
        and len(value) == _SHA256_LENGTH
        and all(char in "0123456789abcdef" for char in value)
    )


def _is_prefixed_sha256(value: str) -> bool:
    return (
        type(value) is str
        and value.startswith(_SHA256_PREFIX)
        and _is_bare_sha256(value.removeprefix(_SHA256_PREFIX))
    )


def _observed_digest(manifestation: AcquisitionSourceManifestation) -> str:
    return _SHA256_PREFIX + hashlib.sha256(bytes(manifestation.source_bytes)).hexdigest()


def _acquisition_time(value: datetime) -> str:
    if value.tzinfo is None:
        return value.isoformat(timespec="microseconds")
    utc_value = value.astimezone(UTC)
    return utc_value.isoformat(timespec="microseconds").replace("+00:00", "Z")


def _parse_substrate_time(value: str) -> datetime | None:
    candidate = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        return datetime.fromisoformat(candidate)
    except ValueError:
        return None


def check_source_acquisition_crosswalk(
    source_record: SourceRecord,
    acquisition: AcquisitionSourceManifestation,
    substrate: SourceManifestation,
) -> SourceAcquisitionCrosswalkCheckResult:
    """Check an exact crosswalk without admitting or mutating source state."""

    if type(source_record) is not SourceRecord:
        return SourceAcquisitionCrosswalkCheckResult(
            SourceAcquisitionCrosswalkStatus.BLOCKED,
            "invalid-source-record",
            "invalid-manifestation",
            "",
            "",
            (_issue(SourceAcquisitionCrosswalkCode.INPUT_TYPE, "source_record must be exactly SourceRecord"),),
        )
    if type(acquisition) is not AcquisitionSourceManifestation:
        return SourceAcquisitionCrosswalkCheckResult(
            SourceAcquisitionCrosswalkStatus.BLOCKED,
            source_record.source_record_id,
            "invalid-manifestation",
            "",
            "",
            (_issue(SourceAcquisitionCrosswalkCode.INPUT_TYPE, "acquisition must be exactly core SourceManifestation"),),
        )
    if type(substrate) is not SourceManifestation:
        return SourceAcquisitionCrosswalkCheckResult(
            SourceAcquisitionCrosswalkStatus.BLOCKED,
            source_record.source_record_id,
            "invalid-manifestation",
            acquisition.artifact_digest,
            "",
            (_issue(SourceAcquisitionCrosswalkCode.INPUT_TYPE, "substrate must be exactly substrate SourceManifestation"),),
        )

    observed_digest = _observed_digest(acquisition)
    issues: list[SourceAcquisitionCrosswalkIssue] = []
    if not _is_bare_sha256(acquisition.artifact_digest):
        issues.append(
            _issue(
                SourceAcquisitionCrosswalkCode.DIGEST_FORMAT,
                "acquisition artifact_digest must be lowercase bare SHA-256 hex",
                acquisition.artifact_digest,
            )
        )
    if observed_digest != _SHA256_PREFIX + acquisition.artifact_digest:
        issues.append(
            _issue(
                SourceAcquisitionCrosswalkCode.BYTE_DIGEST_MISMATCH,
                "acquisition source_bytes do not hash to acquisition artifact_digest",
                acquisition.artifact_digest,
                observed_digest,
            )
        )
    if substrate.raw_witness_hash != observed_digest:
        issues.append(
            _issue(
                SourceAcquisitionCrosswalkCode.MANIFESTATION_DIGEST_MISMATCH,
                "substrate raw_witness_hash does not match acquisition bytes",
                substrate.manifestation_id,
                observed_digest,
                substrate.raw_witness_hash,
            )
        )
    if substrate.source_record_id != source_record.source_record_id:
        issues.append(
            _issue(
                SourceAcquisitionCrosswalkCode.SOURCE_RECORD_MISMATCH,
                "substrate manifestation belongs to a different source record",
                source_record.source_record_id,
                substrate.source_record_id,
            )
        )
    if substrate.locator.value != acquisition.locator:
        issues.append(
            _issue(
                SourceAcquisitionCrosswalkCode.LOCATOR_MISMATCH,
                "substrate locator value differs from acquisition locator",
                acquisition.locator,
                substrate.locator.value,
            )
        )
    if substrate.locator.byte_count is not None and substrate.locator.byte_count != len(acquisition.source_bytes):
        issues.append(
            _issue(
                SourceAcquisitionCrosswalkCode.LOCATOR_BYTE_COUNT_MISMATCH,
                "substrate locator byte_count differs from acquisition source_bytes length",
                str(substrate.locator.byte_count),
                str(len(acquisition.source_bytes)),
            )
        )
    if substrate.media_type != acquisition.media_type:
        issues.append(
            _issue(
                SourceAcquisitionCrosswalkCode.MEDIA_TYPE_MISMATCH,
                "substrate media_type differs from acquisition media_type",
                acquisition.media_type,
                substrate.media_type,
            )
        )
    acquisition_time = _acquisition_time(acquisition.fetched_at)
    substrate_time = _parse_substrate_time(substrate.fetched_at)
    if substrate_time is None:
        issues.append(
            _issue(
                SourceAcquisitionCrosswalkCode.FETCH_TIME_FORMAT,
                "substrate fetched_at is not an ISO-8601 timestamp",
                substrate.fetched_at,
            )
        )
    elif _acquisition_time(substrate_time) != acquisition_time:
        issues.append(
            _issue(
                SourceAcquisitionCrosswalkCode.FETCH_TIME_MISMATCH,
                "substrate fetched_at differs from acquisition fetched_at",
                acquisition_time,
                substrate.fetched_at,
            )
        )
    return SourceAcquisitionCrosswalkCheckResult(
        SourceAcquisitionCrosswalkStatus.BLOCKED if issues else SourceAcquisitionCrosswalkStatus.EXACT,
        source_record.source_record_id,
        substrate.manifestation_id,
        acquisition.artifact_digest,
        observed_digest,
        tuple(issues),
    )


def build_source_acquisition_crosswalk(
    source_record: SourceRecord,
    acquisition: AcquisitionSourceManifestation,
    substrate: SourceManifestation,
) -> SourceAcquisitionCrosswalk:
    """Admit one exact crosswalk, retaining mismatches as a typed failure."""

    checked = check_source_acquisition_crosswalk(source_record, acquisition, substrate)
    if not checked.valid:
        first = checked.issues[0] if checked.issues else None
        detail = (
            f"source acquisition crosswalk blocked: {first.code.value}: {first.detail}"
            if first is not None
            else "source acquisition crosswalk blocked without a retained issue"
        )
        raise SourceAcquisitionCrosswalkError(detail)
    return SourceAcquisitionCrosswalk(
        source_record_id=source_record.source_record_id,
        manifestation_id=substrate.manifestation_id,
        acquisition_artifact_digest=acquisition.artifact_digest,
        acquisition_locator=acquisition.locator,
        acquisition_source_role=acquisition.source_role,
        acquisition_fetched_at=_acquisition_time(acquisition.fetched_at),
        acquisition_media_type=acquisition.media_type,
        substrate_locator=substrate.locator.value,
        substrate_fetched_at=substrate.fetched_at,
        substrate_media_type=substrate.media_type,
        observed_byte_digest=checked.observed_byte_digest,
    )


__all__ = [
    "SourceAcquisitionCrosswalk",
    "SourceAcquisitionCrosswalkCheckResult",
    "SourceAcquisitionCrosswalkCode",
    "SourceAcquisitionCrosswalkError",
    "SourceAcquisitionCrosswalkIssue",
    "SourceAcquisitionCrosswalkStatus",
    "build_source_acquisition_crosswalk",
    "check_source_acquisition_crosswalk",
]
