"""Typed source-manifestation accounts for U.S. window evaluation.

The annual bench historically treated a missing Public Law blob as a reason to
discard the whole window.  This module gives the acquisition plane a complete
account instead: every requested manifestation has one available/unavailable
row, an exact digest when bytes exist, and a role that is never inferred from
text similarity.  A caller may therefore run the available subset while keeping
the window explicitly partial (or blocked when a required edition is absent).

The account is evidence, not replay authority.  It does not choose a fallback
manifestation and it does not assert that two roles are semantically equivalent.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from dataclasses import replace as dataclass_replace
from enum import StrEnum
from collections.abc import Callable, Iterable, Mapping

from lawvm.substrate.canonical_json import JsonValue


SOURCE_ACCOUNT_UNAVAILABLE_RULE_ID = "us_source_account_manifestation_unavailable"
SOURCE_ACCOUNT_PARTIAL_RULE_ID = "us_source_account_partial_window"
SOURCE_ACCOUNT_BLOCKED_RULE_ID = "us_source_account_required_source_blocked"
SOURCE_MANIFESTATION_RELATIONSHIP_RULE_ID = (
    "us_source_account_manifestation_relationship_unproved"
)
SOURCE_MANIFESTATION_RELATIONSHIP_TARGET_RULE_ID = (
    "us_source_account_manifestation_relationship_target_unresolved"
)


class USSourceRole(StrEnum):
    """Closed roles in the official-source manifestation ladder."""

    USC_BEFORE = "usc_before"
    USC_AFTER = "usc_after"
    USC_PRIOR = "usc_prior"
    PUBLIC_LAW_USLM = "public_law_uslm"
    SLIP_LAW_HTML = "slip_law_html"
    SLIP_LAW_PDF = "slip_law_pdf"
    STATUTES_AT_LARGE_USLM = "statutes_at_large_uslm"
    STATUTES_AT_LARGE_PDF = "statutes_at_large_pdf"
    ENROLLED_BILL = "enrolled_bill"


class USSourceStatus(StrEnum):
    """Availability of one exact source locator."""

    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"


class USSourceWindowStatus(StrEnum):
    """Window-level source closure status."""

    COMPLETE = "complete"
    PARTIAL = "partial"
    BLOCKED = "blocked"


@dataclass(frozen=True, slots=True)
class USSourceRequest:
    """One explicitly requested source manifestation."""

    source_id: str
    locator: str
    role: USSourceRole
    required: bool = True
    relation_to: str = ""

    def __post_init__(self) -> None:
        for name, value in (("source_id", self.source_id), ("locator", self.locator)):
            if not value.strip():
                raise ValueError(f"{name} must be non-empty")
        if not isinstance(self.role, USSourceRole):
            raise TypeError("role must be USSourceRole")
        if self.relation_to and self.relation_to == self.source_id:
            raise ValueError("a source manifestation cannot relate to itself")

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "source_id": self.source_id,
            "locator": self.locator,
            "role": self.role.value,
            "required": self.required,
            "relation_to": self.relation_to,
        }


@dataclass(frozen=True, slots=True)
class USOfficialManifestationLadder:
    """One primary official source plus explicitly related manifestations.

    The ladder is an acquisition account, not a fallback selector.  Every
    alternate is optional and must name the exact primary source identity; the
    caller still decides which typed source lane, if any, can feed parsing.
    """

    primary: USSourceRequest
    alternates: tuple[USSourceRequest, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.primary, USSourceRequest):
            raise TypeError("USOfficialManifestationLadder.primary must be USSourceRequest")
        if self.primary.relation_to:
            raise ValueError(
                f"{SOURCE_MANIFESTATION_RELATIONSHIP_RULE_ID}: primary manifestation "
                "cannot name an alternate source"
            )
        alternates = tuple(self.alternates)
        if any(not isinstance(row, USSourceRequest) for row in alternates):
            raise TypeError(
                "USOfficialManifestationLadder.alternates must contain USSourceRequest values"
            )
        ids = (self.primary.source_id, *(row.source_id for row in alternates))
        if len(ids) != len(set(ids)):
            raise ValueError("USOfficialManifestationLadder contains duplicate source ids")
        for alternate in alternates:
            if alternate.required:
                raise ValueError(
                    f"{SOURCE_MANIFESTATION_RELATIONSHIP_RULE_ID}: alternate "
                    "manifestations must be optional"
                )
            if alternate.relation_to != self.primary.source_id:
                raise ValueError(
                    f"{SOURCE_MANIFESTATION_RELATIONSHIP_RULE_ID}: alternate "
                    "manifestation must relate to the primary source"
                )
        object.__setattr__(self, "alternates", alternates)

    @property
    def requests(self) -> tuple[USSourceRequest, ...]:
        return (self.primary, *self.alternates)

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "primary": self.primary.to_jsonable(),
            "alternates": [row.to_jsonable() for row in self.alternates],
            "truth_claim": "official_manifestation_relationship_not_semantic_equivalence",
        }


@dataclass(frozen=True, slots=True)
class USSourceManifestation:
    """The terminal account row for one requested source."""

    request: USSourceRequest
    status: USSourceStatus
    digest: str = ""
    byte_length: int = 0
    finding_rule_id: str = ""
    finding_message: str = ""
    relationship_rule_id: str = ""
    relationship_message: str = ""

    def __post_init__(self) -> None:
        if self.status is USSourceStatus.AVAILABLE:
            if not self.digest.startswith("sha256:") or len(self.digest) != 71:
                raise ValueError("available manifestation needs an exact sha256 digest")
            if self.byte_length <= 0:
                raise ValueError("available manifestation needs a positive byte length")
        elif self.status is USSourceStatus.UNAVAILABLE:
            if not self.finding_rule_id:
                raise ValueError("unavailable manifestation needs a named finding")
            if self.digest or self.byte_length:
                raise ValueError("unavailable manifestation cannot carry bytes")
        else:
            raise TypeError("status must be USSourceStatus")
        expected_relationship = relationship_finding(self.request)
        if expected_relationship is None:
            allowed = {
                "",
                SOURCE_MANIFESTATION_RELATIONSHIP_TARGET_RULE_ID,
            }
            if self.relationship_rule_id not in allowed or (
                self.relationship_rule_id == SOURCE_MANIFESTATION_RELATIONSHIP_TARGET_RULE_ID
                and not self.request.relation_to
            ):
                raise ValueError(
                    "relationship finding is not allowed for a related/primary manifestation"
                )
        else:
            if self.relationship_rule_id and self.relationship_rule_id != expected_relationship:
                raise ValueError("relationship_rule_id does not match the source role")
            object.__setattr__(self, "relationship_rule_id", expected_relationship)
            if not self.relationship_message:
                object.__setattr__(
                    self,
                    "relationship_message",
                    "secondary manifestation has no typed relation to a primary source",
                )

    @property
    def available(self) -> bool:
        return self.status is USSourceStatus.AVAILABLE

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            **self.request.to_jsonable(),
            "status": self.status.value,
            "digest": self.digest,
            "byte_length": self.byte_length,
            "finding_rule_id": self.finding_rule_id,
            "finding_message": self.finding_message,
            "relationship_rule_id": self.relationship_rule_id,
            "relationship_message": self.relationship_message,
        }


@dataclass(frozen=True, slots=True)
class USSourceAccount:
    """Conservation account for all requested manifestations in a window."""

    manifestations: tuple[USSourceManifestation, ...]
    status: USSourceWindowStatus
    findings: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        ids = [row.request.source_id for row in self.manifestations]
        if len(ids) != len(set(ids)):
            raise ValueError("source account contains duplicate source ids")
        required_unavailable = any(
            row.request.required and not row.available for row in self.manifestations
        )
        unavailable = any(not row.available for row in self.manifestations)
        expected = (
            USSourceWindowStatus.BLOCKED
            if required_unavailable
            else USSourceWindowStatus.PARTIAL
            if unavailable
            else USSourceWindowStatus.COMPLETE
        )
        if self.status is not expected:
            raise ValueError(
                f"source account status {self.status.value!r} does not match "
                f"manifestation availability ({expected.value})"
            )

    @property
    def requested_count(self) -> int:
        return len(self.manifestations)

    @property
    def available_count(self) -> int:
        return sum(row.available for row in self.manifestations)

    @property
    def unavailable_count(self) -> int:
        return self.requested_count - self.available_count

    @property
    def required_unavailable_count(self) -> int:
        return sum(row.request.required and not row.available for row in self.manifestations)

    def bytes_by_id(self, data_by_id: Mapping[str, bytes]) -> dict[str, bytes]:
        """Return only bytes that belong to available account rows.

        The method is a projection helper: it does not grant a source role or
        infer equivalence for a missing row.
        """

        allowed = {
            row.request.source_id for row in self.manifestations if row.available
        }
        return {source_id: data for source_id, data in data_by_id.items() if source_id in allowed}

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "status": self.status.value,
            "requested_count": self.requested_count,
            "available_count": self.available_count,
            "unavailable_count": self.unavailable_count,
            "required_unavailable_count": self.required_unavailable_count,
            "findings": list(self.findings),
            "manifestations": [row.to_jsonable() for row in self.manifestations],
            "truth_claim": "source_acquisition_account_not_semantic_equivalence",
        }


Reader = Callable[[str], bytes | None]


def build_source_account(
    requests: Iterable[USSourceRequest],
    reader: Reader,
) -> tuple[USSourceAccount, dict[str, bytes]]:
    """Read every request once and return the account plus available bytes.

    A reader returning ``None`` is a typed unavailability, not a skipped row.
    Reader exceptions intentionally propagate: acquisition failures must retain
    their concrete boundary rather than being collapsed into "unavailable".
    """

    requested = tuple(requests)
    requested_ids = frozenset(request.source_id for request in requested)
    manifestations: list[USSourceManifestation] = []
    available: dict[str, bytes] = {}
    findings: list[str] = []
    for request in requested:
        relationship_rule = relationship_finding(request)
        if relationship_rule is not None:
            findings.append(
                f"{relationship_rule}:source {request.source_id} has no typed "
                f"relationship to a primary manifestation ({request.role.value})"
            )
        data = reader(request.locator)
        if data is None:
            manifestations.append(
                USSourceManifestation(
                    request=request,
                    status=USSourceStatus.UNAVAILABLE,
                    finding_rule_id=SOURCE_ACCOUNT_UNAVAILABLE_RULE_ID,
                    finding_message=(
                        f"source locator {request.locator} was unavailable for "
                        f"role {request.role.value}"
                    ),
                    relationship_rule_id=relationship_rule or "",
                )
            )
            continue
        if not data:
            raise ValueError(
                f"{SOURCE_ACCOUNT_UNAVAILABLE_RULE_ID}: empty bytes for {request.locator}"
            )
        available[request.source_id] = data
        manifestations.append(
            USSourceManifestation(
                request=request,
                status=USSourceStatus.AVAILABLE,
                digest="sha256:" + hashlib.sha256(data).hexdigest(),
                byte_length=len(data),
                relationship_rule_id=relationship_rule or "",
            )
        )

    resolved_manifestations: list[USSourceManifestation] = []
    for manifestation in manifestations:
        relationship_rule = relationship_target_finding(
            manifestation.request,
            requested_ids,
        )
        if relationship_rule is not None:
            manifestation = dataclass_replace(
                manifestation,
                relationship_rule_id=relationship_rule,
                relationship_message=(
                    f"secondary manifestation relates to unknown source "
                    f"{manifestation.request.relation_to!r}"
                ),
            )
            findings.append(
                f"{relationship_rule}:source {manifestation.request.source_id} "
                f"names absent relation target {manifestation.request.relation_to!r}"
            )
        resolved_manifestations.append(manifestation)
    manifestations = resolved_manifestations

    unavailable = [row for row in manifestations if not row.available]
    if unavailable:
        findings.append(
            SOURCE_ACCOUNT_BLOCKED_RULE_ID
            if any(row.request.required for row in unavailable)
            else SOURCE_ACCOUNT_PARTIAL_RULE_ID
        )
    status = (
        USSourceWindowStatus.BLOCKED
        if any(row.request.required and not row.available for row in manifestations)
        else USSourceWindowStatus.PARTIAL
        if unavailable
        else USSourceWindowStatus.COMPLETE
    )
    return USSourceAccount(tuple(manifestations), status=status, findings=tuple(findings)), available


def relationship_finding(request: USSourceRequest) -> str | None:
    """Return a named residual when a secondary manifestation lacks a relation."""

    if request.role in {
        USSourceRole.PUBLIC_LAW_USLM,
        USSourceRole.USC_BEFORE,
        USSourceRole.USC_AFTER,
        USSourceRole.USC_PRIOR,
    }:
        return None
    if request.relation_to:
        return None
    return SOURCE_MANIFESTATION_RELATIONSHIP_RULE_ID


def relationship_target_finding(
    request: USSourceRequest,
    source_ids: Iterable[str],
) -> str | None:
    """Return a residual when a declared relation names no requested source.

    Relation existence is an acquisition-account fact, not semantic equivalence.
    A source may be unavailable while still being a valid relation target; only
    an absent source identity is classified here.
    """

    if not request.relation_to:
        return None
    if request.relation_to in frozenset(source_ids):
        return None
    return SOURCE_MANIFESTATION_RELATIONSHIP_TARGET_RULE_ID
