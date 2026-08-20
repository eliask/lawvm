"""U.S.-local release-point state coordinates and straddle resolution.

The annual-edition bench used a year pair as if it were a complete legal-state
coordinate.  OLRC release points are more precise: a title is current through a
Public Law pin, and a pin may explicitly exclude a law (for example
``119-68not60``).  This module keeps that keeper/source coordinate typed and
requires a proved prior/after pair before a structured comparison can proceed.

No class in this module authorizes replay.  A coordinate is source/evidence
footing; the straddle result is an admission report consumed by a later,
phase-local structured-state seam.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from enum import StrEnum
from collections.abc import Iterable

from lawvm.core.evidence_contracts import CorpusFindingEvidenceRow
from lawvm.core.frozen_values import require_frozen_diagnostic_mapping
from lawvm.core.quirks_disposition import QuirksDisposition
from lawvm.substrate.canonical_json import JsonValue
from lawvm.us_federal.sources import UsArchiveReader, UscUslmReleaseIdentity


RELEASE_POINT_PARSE_RULE_ID = "us_release_point_coordinate_parse"
RELEASE_POINT_SOURCE_UNAVAILABLE_RULE_ID = "us_release_point_source_unavailable"
RELEASE_POINT_BASE_ROLE_RULE_ID = "us_release_point_oracle_cannot_be_replay_base"
RELEASE_POINT_STRADDLE_RULE_ID = "us_release_point_straddle_resolution"
RELEASE_POINT_EXCLUSION_RULE_ID = "us_release_point_exclusion_account"


class ReleasePointRole(StrEnum):
    """Role of a release-point artifact in a comparison."""

    BASE = "base"
    ORACLE = "oracle"
    AMENDMENT_SOURCE = "amendment_source"
    UNKNOWN = "unknown"


class StraddleStatus(StrEnum):
    """Closed straddle-resolution outcomes."""

    EXACT = "exact"
    AMBIGUOUS = "ambiguous"
    MISSING = "missing"
    INCOMMENSURATE = "incommensurate"


@dataclass(frozen=True, order=True, slots=True)
class PublicLawRef:
    """Congress/public-law pair used in an incorporation account."""

    congress: int
    number: int

    def __post_init__(self) -> None:
        if self.congress <= 0 or self.number <= 0:
            raise ValueError("PublicLawRef congress and number must be positive")

    @property
    def label(self) -> str:
        return f"{self.congress}-{self.number}"

    @classmethod
    def parse(cls, value: str) -> "PublicLawRef":
        match = re.fullmatch(r"(?P<congress>[1-9][0-9]*)-(?P<number>[1-9][0-9]*)", value.strip())
        if match is None:
            raise ValueError(f"{RELEASE_POINT_PARSE_RULE_ID}: invalid Public Law label {value!r}")
        return cls(int(match.group("congress")), int(match.group("number")))


@dataclass(frozen=True, slots=True)
class IncorporationAccount:
    """Explicit included/excluded Public-Law account for one keeper pin."""

    incorporated: tuple[PublicLawRef, ...] = ()
    excluded: tuple[PublicLawRef, ...] = ()

    def __post_init__(self) -> None:
        included = tuple(sorted(set(self.incorporated)))
        excluded = tuple(sorted(set(self.excluded)))
        overlap = set(included) & set(excluded)
        if overlap:
            labels = ", ".join(ref.label for ref in sorted(overlap))
            raise ValueError(
                f"{RELEASE_POINT_EXCLUSION_RULE_ID}: a law cannot be both incorporated "
                f"and excluded ({labels})"
            )
        object.__setattr__(self, "incorporated", included)
        object.__setattr__(self, "excluded", excluded)

    def contains(self, law: PublicLawRef) -> bool:
        return law in self.incorporated

    def excludes(self, law: PublicLawRef) -> bool:
        return law in self.excluded

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "incorporated": [law.label for law in self.incorporated],
            "excluded": [law.label for law in self.excluded],
        }


@dataclass(frozen=True, slots=True)
class ReleasePointCoordinate:
    """Evidence coordinate for one title release-point document."""

    release_label: str
    title_code: str
    source_locator: str
    digest: str
    role: ReleasePointRole
    incorporation: IncorporationAccount
    current_through: PublicLawRef | None = None

    def __post_init__(self) -> None:
        if not self.release_label.strip():
            raise ValueError("release_label must be non-empty")
        if not re.fullmatch(r"[0-9]+(?:[a-zA-Z])?", self.title_code.strip()):
            raise ValueError(f"invalid US title code: {self.title_code!r}")
        if not self.source_locator.strip():
            raise ValueError("source_locator must be non-empty")
        if not re.fullmatch(r"sha256:[0-9a-f]{64}", self.digest):
            raise ValueError("release-point digest must be sha256:<64 lowercase hex>")
        if not isinstance(self.role, ReleasePointRole):
            raise TypeError("role must be ReleasePointRole")
        if not isinstance(self.incorporation, IncorporationAccount):
            raise TypeError("incorporation must be IncorporationAccount")
        parse_release_point_label(self.release_label)
        object.__setattr__(self, "release_label", self.release_label.strip())
        object.__setattr__(self, "title_code", self.title_code.strip().lower())
        object.__setattr__(self, "source_locator", self.source_locator.strip())

    @property
    def release_point(self) -> str:
        return parse_release_point_label(self.release_label).release_point

    def includes(self, law: PublicLawRef) -> bool:
        return self.incorporation.contains(law)

    def excludes(self, law: PublicLawRef) -> bool:
        return self.incorporation.excludes(law)

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "release_label": self.release_label,
            "release_point": self.release_point,
            "title_code": self.title_code,
            "source_locator": self.source_locator,
            "digest": self.digest,
            "role": self.role.value,
            "incorporation": self.incorporation.to_jsonable(),
            "current_through": self.current_through.label if self.current_through else None,
        }


@dataclass(frozen=True, slots=True)
class ParsedReleasePointLabel:
    """Parsed ``congress-number`` plus explicit exclusions."""

    release_point: str
    congress: int
    number: int
    excluded_numbers: tuple[int, ...] = ()

    @property
    def excluded(self) -> tuple[PublicLawRef, ...]:
        return tuple(PublicLawRef(self.congress, number) for number in self.excluded_numbers)


@dataclass(frozen=True, slots=True)
class ReleasePointSourceUnavailable(Exception):
    """Named acquisition gap carrying the exact missing locator."""

    locator: str
    rule_id: str = RELEASE_POINT_SOURCE_UNAVAILABLE_RULE_ID

    def __str__(self) -> str:
        return f"{self.rule_id}: release-point source is unavailable at {self.locator}"


@dataclass(frozen=True, slots=True)
class ReleasePointBaseRoleViolation(Exception):
    """The after/oracle coordinate was supplied as a replay base."""

    coordinate: ReleasePointCoordinate
    rule_id: str = RELEASE_POINT_BASE_ROLE_RULE_ID

    def __str__(self) -> str:
        return (
            f"{self.rule_id}: {self.coordinate.source_locator} has role "
            f"{self.coordinate.role.value}, not base"
        )


@dataclass(frozen=True, slots=True)
class ReleasePointStraddle:
    """Typed result of selecting one proved prior and one after coordinate."""

    status: StraddleStatus
    after: ReleasePointCoordinate
    candidates: tuple[ReleasePointCoordinate, ...]
    required_laws: tuple[PublicLawRef, ...]
    reason: str
    rule_id: str = RELEASE_POINT_STRADDLE_RULE_ID

    @property
    def base(self) -> ReleasePointCoordinate | None:
        if self.status is not StraddleStatus.EXACT:
            return None
        return self.candidates[0]

    @property
    def comparable(self) -> bool:
        return self.status is StraddleStatus.EXACT

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "rule_id": self.rule_id,
            "status": self.status.value,
            "after": self.after.to_jsonable(),
            "candidates": [candidate.to_jsonable() for candidate in self.candidates],
            "required_laws": [law.label for law in self.required_laws],
            "reason": self.reason,
            "comparable": self.comparable,
        }

    def as_finding(self) -> CorpusFindingEvidenceRow:
        """Project a blocked result into evidence without granting authority."""

        return CorpusFindingEvidenceRow(
            finding_id=(
                f"us-release-point-straddle:{self.after.release_label}:"
                f"{self.after.title_code}:{self.status.value}"
            ),
            frontend_id="us_federal",
            family="release_point_currency",
            rule_id=self.rule_id,
            phase="acquire",
            message=self.reason,
            source_artifact_id=self.after.source_locator,
            source_unit_id=f"title{self.after.title_code}",
            blocking=not self.comparable,
            strict_disposition="block" if not self.comparable else "warn",
            quirks_disposition=QuirksDisposition.RECORD_RESIDUAL_WITHOUT_REPAIRING_TO_ORACLE,
            evidence=require_frozen_diagnostic_mapping(
                {
                    "status": self.status.value,
                    "required_laws": [law.label for law in self.required_laws],
                    "candidate_count": len(self.candidates),
                    "after": self.after.to_jsonable(),
                },
                path="CorpusFindingEvidenceRow.evidence",
            ),
        )


def parse_release_point_label(value: str) -> ParsedReleasePointLabel:
    """Parse a release label such as ``119-68not60``.

    The exclusion suffix is part of the source coordinate.  It is never reduced
    to a scalar maximum Public Law number.
    """

    match = re.fullmatch(
        r"(?P<congress>[1-9][0-9]*)-(?P<number>[1-9][0-9]*)"
        r"(?:not(?P<excluded>[1-9][0-9]*(?:,[1-9][0-9]*)*))?",
        value.strip(),
    )
    if match is None:
        raise ValueError(f"{RELEASE_POINT_PARSE_RULE_ID}: invalid release label {value!r}")
    excluded_text = match.group("excluded")
    excluded = tuple(sorted({int(item) for item in excluded_text.split(",")})) if excluded_text else ()
    return ParsedReleasePointLabel(
        release_point=f"{match.group('congress')}-{match.group('number')}",
        congress=int(match.group("congress")),
        number=int(match.group("number")),
        excluded_numbers=excluded,
    )


def coordinate_from_archive(
    archive: UsArchiveReader,
    identity: UscUslmReleaseIdentity,
    *,
    release_label: str | None = None,
    role: ReleasePointRole,
    incorporation: IncorporationAccount,
    current_through: PublicLawRef | None = None,
) -> ReleasePointCoordinate:
    """Read one existing USLM release document and mint its evidence coordinate."""

    data = archive.get(identity.locator)
    if data is None:
        raise ReleasePointSourceUnavailable(identity.locator)
    digest = "sha256:" + hashlib.sha256(data).hexdigest()
    label = release_label or identity.release_point
    return ReleasePointCoordinate(
        release_label=label,
        title_code=identity.title_code,
        source_locator=identity.locator,
        digest=digest,
        role=role,
        incorporation=incorporation,
        current_through=current_through,
    )


def reject_oracle_as_replay_base(coordinate: ReleasePointCoordinate) -> None:
    """Reject a comparison/oracle coordinate at the replay-base boundary."""

    if coordinate.role is not ReleasePointRole.BASE:
        raise ReleasePointBaseRoleViolation(coordinate)


def resolve_straddle(
    candidates: Iterable[ReleasePointCoordinate],
    after: ReleasePointCoordinate,
    *,
    required_laws: Iterable[PublicLawRef],
    title_code: str | None = None,
) -> ReleasePointStraddle:
    """Resolve one exact base for a source-proved after release point.

    A candidate is eligible only when it is a base-role coordinate for the same
    title and none of the required laws is incorporated in it.  The after point
    must incorporate every required law and must not exclude one.  Zero or
    multiple eligible candidates remain typed blocked outcomes.
    """

    required = tuple(sorted(set(required_laws)))
    expected_title = (title_code or after.title_code).strip().lower()
    if after.title_code != expected_title:
        return ReleasePointStraddle(
            status=StraddleStatus.INCOMMENSURATE,
            after=after,
            candidates=(),
            required_laws=required,
            reason=(
                f"{RELEASE_POINT_STRADDLE_RULE_ID}: requested title {expected_title!r} "
                f"does not match after title {after.title_code!r}"
            ),
        )
    if after.role is not ReleasePointRole.ORACLE:
        return ReleasePointStraddle(
            status=StraddleStatus.INCOMMENSURATE,
            after=after,
            candidates=(),
            required_laws=required,
            reason=(
                f"{RELEASE_POINT_STRADDLE_RULE_ID}: after coordinate must have oracle "
                f"role, got {after.role.value}"
            ),
        )
    after_missing = tuple(law.label for law in required if not after.includes(law))
    after_excluded = tuple(law.label for law in required if after.excludes(law))
    if after_missing or after_excluded:
        return ReleasePointStraddle(
            status=StraddleStatus.INCOMMENSURATE,
            after=after,
            candidates=(),
            required_laws=required,
            reason=(
                f"{RELEASE_POINT_STRADDLE_RULE_ID}: after coordinate does not prove "
                f"required incorporation; missing={after_missing!r}, "
                f"excluded={after_excluded!r}"
            ),
        )

    same_title = tuple(candidate for candidate in candidates if candidate.title_code == expected_title)
    role_mismatch = tuple(candidate for candidate in same_title if candidate.role is not ReleasePointRole.BASE)
    if role_mismatch:
        return ReleasePointStraddle(
            status=StraddleStatus.INCOMMENSURATE,
            after=after,
            candidates=role_mismatch,
            required_laws=required,
            reason=(
                f"{RELEASE_POINT_STRADDLE_RULE_ID}: candidate supplied with non-base "
                "role; the oracle/after tree cannot be used as replay base"
            ),
        )
    eligible = tuple(
        candidate
        for candidate in same_title
        if all(not candidate.includes(law) for law in required)
    )
    if len(eligible) == 1:
        return ReleasePointStraddle(
            status=StraddleStatus.EXACT,
            after=after,
            candidates=eligible,
            required_laws=required,
            reason="one source-proved prior release point straddles all required laws",
        )
    if len(eligible) == 0:
        status = StraddleStatus.MISSING
        reason = "no source-proved prior release point excludes every required law"
    else:
        status = StraddleStatus.AMBIGUOUS
        reason = f"{len(eligible)} source-proved prior release points remain eligible"
    return ReleasePointStraddle(
        status=status,
        after=after,
        candidates=eligible,
        required_laws=required,
        reason=f"{RELEASE_POINT_STRADDLE_RULE_ID}: {reason}",
    )


def coordinate_identity_body(coordinate: ReleasePointCoordinate) -> dict[str, JsonValue]:
    """Canonical identity body used by reports and future manifests."""

    return {
        "release_label": coordinate.release_label,
        "title_code": coordinate.title_code,
        "source_locator": coordinate.source_locator,
        "digest": coordinate.digest,
        "role": coordinate.role.value,
        "incorporation": coordinate.incorporation.to_jsonable(),
        "current_through": coordinate.current_through.label
        if coordinate.current_through
        else None,
    }
