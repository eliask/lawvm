"""Independent, non-authorizing checker for a :class:`SourceAccount`.

The source-history producer already exposes ``SourceAccount.validate`` and a
derived head.  Those checks are useful for the owner, but they cannot by
themselves prove that the account contains the *declared* source universe: a
producer can hash a truncated population and then compare the hash with itself.
This module is the small read-only seam required by SM7.  A caller supplies an
expected universe (and, optionally, an expected head); the checker reconstructs
identities, event roots, membership roots, and reference closure from the
primitive rows without calling the producer validator or head derivation.

The result is evidence only.  It never grants source, replay, certificate, or
mutation authority.  Unsupported/missing expected rows remain typed residuals;
they are not silently treated as an empty universe.
"""

from dataclasses import dataclass, field
from enum import StrEnum
from typing import ClassVar, TypeAlias, TypeVar
from collections.abc import Iterable

from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.roots import leaf_hash, seq_root, set_root
from lawvm.substrate.source import (
    SourceManifestation,
    SourceRecord,
)
from lawvm.substrate.source_history import (
    AvailabilityEvent,
    ManifestationDesignationEvent,
    ManifestationObservationEvent,
    SourceAccount,
    SourceAccountHead,
    SourceCorrectionEvent,
    SourceCorrectionRecord,
    SourceEvent,
    SourceUnitCoordinate,
    SourceUnitDeltaAccount,
    SourceUnitRevision,
    UnitDeltaRelation,
    UnitCorrespondence,
    UnitRevisionDesignationEvent,
)

class SourceAccountCheckerError(ValueError):
    """Malformed checker input."""


class SourceAccountCheckStatus(StrEnum):
    VERIFIED = "verified"
    MISMATCH = "mismatch"
    UNSUPPORTED = "unsupported"
    UNCHECKABLE = "uncheckable"


class SourceAccountCheckCode(StrEnum):
    INPUT_TYPE = "source_account_checker_input_type"
    EXPECTED_UNIVERSE_TYPE = "source_account_checker_expected_universe_type"
    EXPECTED_DUPLICATE = "source_account_checker_expected_duplicate"
    ACTUAL_DUPLICATE = "source_account_checker_actual_duplicate"
    EXPECTED_MISSING = "source_account_checker_expected_missing"
    ACTUAL_SURPLUS = "source_account_checker_actual_surplus"
    UNSUPPORTED_ROW = "source_account_checker_unsupported_row"
    ID_MISMATCH = "source_account_checker_id_mismatch"
    EVENT_SEQUENCE = "source_account_checker_event_sequence"
    EVENT_ID_MISMATCH = "source_account_checker_event_id_mismatch"
    REFERENCE_CLOSURE = "source_account_checker_reference_closure"
    DELTA_CLOSURE = "source_account_checker_delta_closure"
    CORRECTION_CLOSURE = "source_account_checker_correction_closure"
    ROOT_MISMATCH = "source_account_checker_root_mismatch"
    EXPECTED_HEAD_MISMATCH = "source_account_checker_expected_head_mismatch"
    AUTHORITY_FLAG = "source_account_checker_authority_flag"
    SOURCE_HISTORY_BLOCKER = "source_account_checker_source_history_blocker"
    EMPTY_POPULATION = "source_account_checker_empty_population"


@dataclass(frozen=True, slots=True, match_args=False)
class SourceAccountExpectedEvent:
    """One independently supplied event-sequence expectation."""

    sequence: int
    event_id: str

    def __post_init__(self) -> None:
        if type(self.sequence) is not int or self.sequence <= 0:
            raise SourceAccountCheckerError("expected event sequence must be positive")
        if type(self.event_id) is not str or not self.event_id.strip():
            raise SourceAccountCheckerError("expected event id must be non-empty text")
        if self.event_id != self.event_id.strip() or any(
            char.isspace() for char in self.event_id
        ):
            raise SourceAccountCheckerError("expected event id must be a token")

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {"sequence": self.sequence, "event_id": self.event_id}


@dataclass(frozen=True, slots=True, match_args=False)
class SourceAccountExpectedUniverse:
    """The exact primitive population expected by an external checker.

    The tuples intentionally retain caller order.  The checker reports
    duplicate expectations instead of normalizing them away; root derivation
    sorts only after duplicate/shape accounting has been performed.
    """

    source_record_ids: tuple[str, ...]
    manifestation_ids: tuple[str, ...]
    coordinate_ids: tuple[str, ...]
    revision_ids: tuple[str, ...]
    delta_account_ids: tuple[str, ...]
    correction_event_ids: tuple[str, ...]
    events: tuple[SourceAccountExpectedEvent, ...]
    expected_head: SourceAccountHead | None = None

    def __post_init__(self) -> None:
        fields = (
            ("source_record_ids", self.source_record_ids),
            ("manifestation_ids", self.manifestation_ids),
            ("coordinate_ids", self.coordinate_ids),
            ("revision_ids", self.revision_ids),
            ("delta_account_ids", self.delta_account_ids),
            ("correction_event_ids", self.correction_event_ids),
        )
        for field_name, values in fields:
            if type(values) is not tuple:
                raise SourceAccountCheckerError(f"{field_name} must be tuple[str, ...]")
            if any(
                type(value) is not str
                or not value.strip()
                or value != value.strip()
                or any(char.isspace() for char in value)
                for value in values
            ):
                raise SourceAccountCheckerError(f"{field_name} contains an invalid token")
        if type(self.events) is not tuple or not all(
            type(item) is SourceAccountExpectedEvent for item in self.events
        ):
            raise SourceAccountCheckerError(
                "events must be exactly tuple[SourceAccountExpectedEvent, ...]"
            )
        if self.expected_head is not None and type(self.expected_head) is not SourceAccountHead:
            raise SourceAccountCheckerError("expected_head must be SourceAccountHead or None")

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "source_record_ids": list(self.source_record_ids),
            "manifestation_ids": list(self.manifestation_ids),
            "coordinate_ids": list(self.coordinate_ids),
            "revision_ids": list(self.revision_ids),
            "delta_account_ids": list(self.delta_account_ids),
            "correction_event_ids": list(self.correction_event_ids),
            "events": [item.to_canonical_dict() for item in self.events],
            "expected_head": (
                self.expected_head.to_canonical_dict()
                if self.expected_head is not None
                else None
            ),
        }


@dataclass(frozen=True, slots=True, match_args=False)
class SourceAccountCheckInput:
    account: SourceAccount
    expected: SourceAccountExpectedUniverse


@dataclass(frozen=True, slots=True, match_args=False)
class SourceAccountCheckIssue:
    code: SourceAccountCheckCode
    subject: str
    detail: str
    blocking: bool = True
    evidence_refs: tuple[str, ...] = ()
    residual_id: str = field(init=False)

    def __post_init__(self) -> None:
        if not isinstance(self.code, SourceAccountCheckCode):
            raise SourceAccountCheckerError("issue code must be SourceAccountCheckCode")
        if type(self.subject) is not str or not self.subject.strip():
            raise SourceAccountCheckerError("issue subject must be non-empty text")
        if type(self.detail) is not str or not self.detail.strip():
            raise SourceAccountCheckerError("issue detail must be non-empty text")
        if type(self.blocking) is not bool:
            raise SourceAccountCheckerError("issue blocking must be bool")
        if type(self.evidence_refs) is not tuple or any(
            type(item) is not str or not item.strip() for item in self.evidence_refs
        ):
            raise SourceAccountCheckerError("issue evidence_refs must be tuple[str, ...]")
        object.__setattr__(
            self,
            "residual_id",
            leaf_hash(
                "source_account_checker_issue",
                {
                    "code": self.code.value,
                    "subject": self.subject,
                    "detail": self.detail,
                    "blocking": self.blocking,
                    "evidence_refs": list(self.evidence_refs),
                },
            ),
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "code": self.code.value,
            "subject": self.subject,
            "detail": self.detail,
            "blocking": self.blocking,
            "evidence_refs": list(self.evidence_refs),
            "residual_id": self.residual_id,
        }


def _require_source_account_status_issues_coupling(
    check_status: SourceAccountCheckStatus,
    issues: tuple[SourceAccountCheckIssue, ...],
) -> None:
    """Fail loud when status and the issue bag disagree (pro §6 / checker owner).

    Checker-derived law: VERIFIED requires an empty issue bag;
    MISMATCH/UNSUPPORTED/UNCHECKABLE require at least one issue.
    """

    empty = not issues
    if check_status is SourceAccountCheckStatus.VERIFIED:
        if not empty:
            raise SourceAccountCheckerError(
                f"status {check_status.value} forbids issues; got {len(issues)}"
            )
        return
    if check_status in {
        SourceAccountCheckStatus.MISMATCH,
        SourceAccountCheckStatus.UNSUPPORTED,
        SourceAccountCheckStatus.UNCHECKABLE,
    }:
        if empty:
            raise SourceAccountCheckerError(
                f"status {check_status.value} requires at least one issue"
            )
        return
    raise SourceAccountCheckerError(f"unknown source-account check status {check_status!r}")


@dataclass(frozen=True, slots=True, match_args=False)
class SourceAccountCheckResult:
    status: SourceAccountCheckStatus
    issues: tuple[SourceAccountCheckIssue, ...]
    actual_head: SourceAccountHead | None
    expected_universe_root: str | None
    actual_universe_root: str | None
    result_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not isinstance(self.status, SourceAccountCheckStatus):
            raise SourceAccountCheckerError(
                "result status must be SourceAccountCheckStatus"
            )
        if type(self.issues) is not tuple or not all(
            isinstance(issue, SourceAccountCheckIssue) for issue in self.issues
        ):
            raise SourceAccountCheckerError("result issues must typed tuple")
        _require_source_account_status_issues_coupling(self.status, self.issues)
        object.__setattr__(
            self,
            "result_root",
            leaf_hash("source_account_checker_result", self._body()),
        )

    def _body(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.source_account_checker.result.internal.v1",
            "status": self.status.value,
            "issues": [item.to_canonical_dict() for item in self.issues],
            "actual_head": (
                self.actual_head.to_canonical_dict() if self.actual_head is not None else None
            ),
            "expected_universe_root": self.expected_universe_root,
            "actual_universe_root": self.actual_universe_root,
            "authorizes_mutation": False,
            "replay_authorized": False,
        }

    def recompute_result_root(self) -> str:
        return leaf_hash("source_account_checker_result", self._body())

    def result_root_matches_body(self) -> bool:
        try:
            return type(self.result_root) is str and self.result_root == self.recompute_result_root()
        except (AttributeError, TypeError, ValueError):
            return False

    def valid(self) -> bool:
        return (
            self.status is SourceAccountCheckStatus.VERIFIED
            and not self.issues
            and self.result_root_matches_body()
        )

    def has_code(self, code: SourceAccountCheckCode) -> bool:
        return any(issue.code is code for issue in self.issues)

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._body(), "result_root": self.result_root}


_SourceAccountRows: TypeAlias = (
    tuple[SourceRecord, ...]
    | tuple[SourceManifestation, ...]
    | tuple[SourceUnitCoordinate, ...]
    | tuple[SourceUnitRevision, ...]
    | tuple[SourceUnitDeltaAccount, ...]
    | tuple[SourceCorrectionRecord, ...]
)

_SourceRowT = TypeVar("_SourceRowT")


def _validate_population(
    field_name: str,
    rows: tuple[_SourceRowT, ...],
    expected_type: type[_SourceRowT],
    issues: list[SourceAccountCheckIssue],
) -> bool:
    """Validate one closed population without a dynamic ``object`` carrier."""

    if type(rows) is not tuple:
        issues.append(
            _issue(
                SourceAccountCheckCode.UNSUPPORTED_ROW,
                field_name,
                "source-account population must be an exact tuple of typed rows",
            )
        )
        return False
    valid = True
    for index, row in enumerate(rows):
        if type(row) is not expected_type:
            issues.append(
                _issue(
                    SourceAccountCheckCode.UNSUPPORTED_ROW,
                    f"{field_name}[{index}]",
                    (
                        "source-account row is outside the closed typed "
                        f"vocabulary ({expected_type.__name__} required)"
                    ),
                )
            )
            valid = False
    return valid


def _validate_account_shape(
    account: SourceAccount,
    issues: list[SourceAccountCheckIssue],
) -> bool:
    """Admit only the closed primitive populations to independent checking.

    ``SourceAccount`` intentionally leaves validation to its consumers.  The
    checker therefore has to reject malformed tuple/row shapes before any
    closure walk or root reconstruction dereferences a row.  Without this
    preflight, an object placed in a typed tuple can either be filtered from
    the id comparison or raise ``AttributeError`` while checking references;
    neither outcome is a typed residual.
    """

    valid = all(
        (
            _validate_population("records", account.records, SourceRecord, issues),
            _validate_population(
                "manifestations", account.manifestations, SourceManifestation, issues
            ),
            _validate_population(
                "coordinates", account.coordinates, SourceUnitCoordinate, issues
            ),
            _validate_population(
                "revisions", account.revisions, SourceUnitRevision, issues
            ),
            _validate_population(
                "delta_accounts", account.delta_accounts, SourceUnitDeltaAccount, issues
            ),
            _validate_population(
                "corrections", account.corrections, SourceCorrectionRecord, issues
            ),
        )
    )

    if type(account.events) is not tuple:
        issues.append(
            _issue(
                SourceAccountCheckCode.UNSUPPORTED_ROW,
                "events",
                "source-account events must be an exact tuple of typed events",
            )
        )
        return False
    event_types = {
        ManifestationObservationEvent,
        ManifestationDesignationEvent,
        UnitRevisionDesignationEvent,
        AvailabilityEvent,
        SourceCorrectionEvent,
    }
    for index, event in enumerate(account.events):
        if type(event) not in event_types:
            issues.append(
                _issue(
                    SourceAccountCheckCode.UNSUPPORTED_ROW,
                    f"events[{index}]",
                    "source-account event is outside the closed typed vocabulary",
                )
            )
            valid = False
    return valid


def _expected_identity_fields(
    expected: SourceAccountExpectedUniverse,
) -> tuple[tuple[str, tuple[str, ...]], ...]:
    """Expose the fixed identity waist without reflective field access."""

    return (
        ("source_record_ids", expected.source_record_ids),
        ("manifestation_ids", expected.manifestation_ids),
        ("coordinate_ids", expected.coordinate_ids),
        ("revision_ids", expected.revision_ids),
        ("delta_account_ids", expected.delta_account_ids),
        ("correction_event_ids", expected.correction_event_ids),
    )


def _account_rows_for_field(
    account: SourceAccount,
    expected_field: str,
) -> _SourceAccountRows:
    """Select one closed source-account row population by its named waist."""

    if expected_field == "source_record_ids":
        return account.records
    if expected_field == "manifestation_ids":
        return account.manifestations
    if expected_field == "coordinate_ids":
        return account.coordinates
    if expected_field == "revision_ids":
        return account.revisions
    if expected_field == "delta_account_ids":
        return account.delta_accounts
    if expected_field == "correction_event_ids":
        return account.corrections
    raise SourceAccountCheckerError(f"unsupported expected field {expected_field!r}")


def _expected_row_type(
    expected_field: str,
) -> type[SourceRecord] | type[SourceManifestation] | type[SourceUnitCoordinate] | type[SourceUnitRevision] | type[SourceUnitDeltaAccount] | type[SourceCorrectionRecord]:
    """Return the exact row class owned by one identity field."""

    if expected_field == "source_record_ids":
        return SourceRecord
    if expected_field == "manifestation_ids":
        return SourceManifestation
    if expected_field == "coordinate_ids":
        return SourceUnitCoordinate
    if expected_field == "revision_ids":
        return SourceUnitRevision
    if expected_field == "delta_account_ids":
        return SourceUnitDeltaAccount
    if expected_field == "correction_event_ids":
        return SourceCorrectionRecord
    raise SourceAccountCheckerError(f"unsupported expected field {expected_field!r}")


def _issue(
    code: SourceAccountCheckCode,
    subject: str,
    detail: str,
    *refs: str,
) -> SourceAccountCheckIssue:
    return SourceAccountCheckIssue(code, subject, detail, True, tuple(refs))


def _duplicates(values: Iterable[str]) -> tuple[str, ...]:
    seen: set[str] = set()
    duplicates: set[str] = set()
    for value in values:
        if value in seen:
            duplicates.add(value)
        seen.add(value)
    return tuple(sorted(duplicates))


def _event_sequence_density_issues(
    label: str,
    sequences: Iterable[int],
) -> tuple[SourceAccountCheckIssue, ...]:
    """Retain every missing sequence in a purported dense event ledger.

    ``SourceAccount.validate`` owns this invariant for the producer-facing
    account, but the independent checker must carry it across its own waist as
    well.  Comparing two equally sparse sequence maps is not proof of a dense
    ledger: the missing sequence would otherwise disappear from the checker
    result and an invalid account could be reported as verified.
    """

    ordered = tuple(sequences)
    issues: list[SourceAccountCheckIssue] = []
    valid = tuple(value for value in ordered if type(value) is int and value > 0)
    for value in ordered:
        if type(value) is not int or value <= 0:
            issues.append(
                _issue(
                    SourceAccountCheckCode.EVENT_SEQUENCE,
                    f"{label}:invalid",
                    f"{label} event sequence must be a positive integer, got {type(value).__name__}",
                )
            )
    if not valid:
        return tuple(issues)
    highest = max(valid)
    present = set(valid)
    issues.extend(
        _issue(
            SourceAccountCheckCode.EVENT_SEQUENCE,
            f"{label}:{sequence}",
            f"{label} event sequence is not dense from one; sequence {sequence} is absent",
        )
        for sequence in sorted(set(range(1, highest + 1)) - present)
    )
    return tuple(issues)


def _recompute_event_id(event: SourceEvent) -> str | None:
    if isinstance(event, ManifestationObservationEvent):
        return leaf_hash("source_manifestation_observation_event", event.to_canonical_dict())
    if isinstance(event, ManifestationDesignationEvent):
        return leaf_hash("source_manifestation_designation_event", event.to_canonical_dict())
    if isinstance(event, UnitRevisionDesignationEvent):
        return leaf_hash("source_unit_revision_designation_event", event.to_canonical_dict())
    if isinstance(event, AvailabilityEvent):
        return leaf_hash("source_availability_event", event.to_canonical_dict())
    if isinstance(event, SourceCorrectionEvent):
        return leaf_hash("source_correction_account_event", event.to_canonical_dict())
    return None


def _event_sequence_and_id(event: SourceEvent) -> tuple[int, str] | None:
    """Read the common event waist through the closed event union."""

    if isinstance(
        event,
        (
            ManifestationObservationEvent,
            ManifestationDesignationEvent,
            UnitRevisionDesignationEvent,
            AvailabilityEvent,
            SourceCorrectionEvent,
        ),
    ):
        return event.account_seq, event.event_id()
    return None


def _event_carries_authority(event: SourceEvent) -> bool:
    """Check authority flags only on the typed event that declares them."""

    if isinstance(event, SourceCorrectionEvent):
        return event.authorizes_mutation or event.replay_authorized
    return False


def _actual_ids(account: SourceAccount, expected_field: str) -> tuple[str, ...]:
    if expected_field == "source_record_ids":
        return tuple(
            item.source_record_id() for item in account.records if type(item) is SourceRecord
        )
    if expected_field == "manifestation_ids":
        return tuple(
            item.manifestation_id()
            for item in account.manifestations
            if type(item) is SourceManifestation
        )
    if expected_field == "coordinate_ids":
        return tuple(
            item.coordinate_id()
            for item in account.coordinates
            if type(item) is SourceUnitCoordinate
        )
    if expected_field == "revision_ids":
        return tuple(
            item.revision_id() for item in account.revisions if type(item) is SourceUnitRevision
        )
    if expected_field == "delta_account_ids":
        return tuple(
            item.delta_account_id()
            for item in account.delta_accounts
            if type(item) is SourceUnitDeltaAccount
        )
    if expected_field == "correction_event_ids":
        return tuple(
            item.correction_event_id
            for item in account.corrections
            if type(item) is SourceCorrectionRecord
        )
    raise SourceAccountCheckerError(f"unsupported expected field {expected_field!r}")


def _expected_root(expected: SourceAccountExpectedUniverse) -> tuple[str, SourceAccountHead]:
    ordered_events = tuple(sorted(expected.events, key=lambda item: item.sequence))
    event_ids = tuple(item.event_id for item in ordered_events)
    event_root = seq_root("source_account_event", event_ids)
    source_record_root = set_root("source_record", expected.source_record_ids)
    coordinate_root = set_root("source_unit_coordinate", expected.coordinate_ids)
    manifestation_root = set_root("source_manifestation", expected.manifestation_ids)
    revision_root = set_root("source_unit_revision", expected.revision_ids)
    delta_root = set_root("source_unit_delta_account", expected.delta_account_ids)
    correction_root = set_root("source_correction", expected.correction_event_ids)
    source_ledger_head = max((item.sequence for item in ordered_events), default=0)
    body: dict[str, JsonValue] = {
        "source_ledger_head": source_ledger_head,
        "event_root": event_root,
        "source_record_root": source_record_root,
        "coordinate_root": coordinate_root,
        "manifestation_root": manifestation_root,
        "revision_root": revision_root,
        "delta_root": delta_root,
        "correction_root": correction_root,
    }
    root = leaf_hash("source_account", body)
    return root, SourceAccountHead(
        source_ledger_head,
        event_root,
        source_record_root,
        coordinate_root,
        manifestation_root,
        revision_root,
        delta_root,
        correction_root,
        root,
    )


def _root_from_actual(account: SourceAccount) -> tuple[str, SourceAccountHead]:
    """Reconstruct the account head without calling ``account.account_head``."""
    events = tuple(sorted(account.events, key=lambda item: item.account_seq))
    event_ids = tuple(item.event_id() for item in events)
    event_root = seq_root("source_account_event", event_ids)
    source_record_root = set_root(
        "source_record", tuple(item.source_record_id() for item in account.records)
    )
    coordinate_root = set_root(
        "source_unit_coordinate", tuple(item.coordinate_id() for item in account.coordinates)
    )
    manifestation_root = set_root(
        "source_manifestation", tuple(item.manifestation_id() for item in account.manifestations)
    )
    revision_root = set_root(
        "source_unit_revision", tuple(item.revision_id() for item in account.revisions)
    )
    delta_root = set_root(
        "source_unit_delta_account", tuple(item.delta_account_id() for item in account.delta_accounts)
    )
    correction_root = set_root(
        "source_correction", tuple(item.correction_event_id for item in account.corrections)
    )
    source_ledger_head = max((item.account_seq for item in events), default=0)
    body: dict[str, JsonValue] = {
        "source_ledger_head": source_ledger_head,
        "event_root": event_root,
        "source_record_root": source_record_root,
        "coordinate_root": coordinate_root,
        "manifestation_root": manifestation_root,
        "revision_root": revision_root,
        "delta_root": delta_root,
        "correction_root": correction_root,
    }
    root = leaf_hash("source_account", body)
    return root, SourceAccountHead(
        source_ledger_head,
        event_root,
        source_record_root,
        coordinate_root,
        manifestation_root,
        revision_root,
        delta_root,
        correction_root,
        root,
    )


def _check_references(account: SourceAccount) -> list[SourceAccountCheckIssue]:
    """Check cross-row closure from local maps, without owner validators."""
    issues: list[SourceAccountCheckIssue] = []
    records = {item.source_record_id(): item for item in account.records}
    manifestations = {item.manifestation_id(): item for item in account.manifestations}
    coordinates = {item.coordinate_id(): item for item in account.coordinates}
    revisions = {item.revision_id(): item for item in account.revisions}
    deltas = {item.delta_account_id(): item for item in account.delta_accounts}
    corrections = {item.correction_event_id: item for item in account.corrections}

    for item in account.manifestations:
        if item.source_record_id not in records:
            issues.append(_issue(SourceAccountCheckCode.REFERENCE_CLOSURE, item.manifestation_id(), "manifestation source record is absent", item.source_record_id))
        superseded_id = item.supersedes_manifestation_id
        if superseded_id is not None:
            superseded = manifestations.get(superseded_id)
            if superseded is None:
                issues.append(
                    _issue(
                        SourceAccountCheckCode.REFERENCE_CLOSURE,
                        item.manifestation_id(),
                        "manifestation supersedes an absent manifestation",
                        superseded_id,
                    )
                )
            elif superseded_id == item.manifestation_id():
                issues.append(
                    _issue(
                        SourceAccountCheckCode.REFERENCE_CLOSURE,
                        item.manifestation_id(),
                        "manifestation cannot supersede itself",
                    )
                )
            elif superseded.source_record_id != item.source_record_id:
                issues.append(
                    _issue(
                        SourceAccountCheckCode.REFERENCE_CLOSURE,
                        item.manifestation_id(),
                        "manifestation supersession crosses source records",
                        item.source_record_id,
                        superseded.source_record_id,
                    )
                )
    for item in account.coordinates:
        if item.source_record_id not in records:
            issues.append(_issue(SourceAccountCheckCode.REFERENCE_CLOSURE, item.coordinate_id(), "coordinate source record is absent", item.source_record_id))
    for item in account.revisions:
        coordinate = coordinates.get(item.coordinate_id)
        manifestation = manifestations.get(item.manifestation_id)
        if coordinate is None or manifestation is None:
            issues.append(_issue(SourceAccountCheckCode.REFERENCE_CLOSURE, item.revision_id(), "revision coordinate or manifestation is absent", item.coordinate_id, item.manifestation_id))
        elif coordinate.source_record_id != manifestation.source_record_id:
            issues.append(_issue(SourceAccountCheckCode.REFERENCE_CLOSURE, item.revision_id(), "revision joins different source records", coordinate.source_record_id, manifestation.source_record_id))

    for delta in account.delta_accounts:
        left = manifestations.get(delta.from_manifestation_id)
        right = manifestations.get(delta.to_manifestation_id)
        if left is None or right is None:
            issues.append(_issue(SourceAccountCheckCode.DELTA_CLOSURE, delta.delta_account_id(), "delta manifestation endpoint is absent", delta.from_manifestation_id, delta.to_manifestation_id))
        elif left.source_record_id != delta.source_record_id or right.source_record_id != delta.source_record_id:
            issues.append(_issue(SourceAccountCheckCode.DELTA_CLOSURE, delta.delta_account_id(), "delta endpoints do not close over source_record_id", delta.source_record_id))
        old_seen: list[str] = []
        new_seen: list[str] = []
        for correspondence in delta.correspondences:
            if type(correspondence) is not UnitCorrespondence:
                issues.append(_issue(SourceAccountCheckCode.UNSUPPORTED_ROW, delta.delta_account_id(), "delta contains an unsupported correspondence row"))
                continue
            if type(correspondence.relation) is not UnitDeltaRelation:
                issues.append(
                    _issue(
                        SourceAccountCheckCode.UNSUPPORTED_ROW,
                        delta.delta_account_id,
                        "delta correspondence relation is outside the closed vocabulary",
                    )
                )
                continue
            old_seen.extend(correspondence.old_revision_ids)
            new_seen.extend(correspondence.new_revision_ids)
            if correspondence.relation is UnitDeltaRelation.UNCLASSIFIED:
                issues.append(_issue(SourceAccountCheckCode.DELTA_CLOSURE, correspondence.correspondence_id(), "unclassified unit correspondence remains blocking"))
            for revision_id in (*correspondence.old_revision_ids, *correspondence.new_revision_ids):
                if revision_id not in revisions:
                    issues.append(_issue(SourceAccountCheckCode.DELTA_CLOSURE, revision_id, "delta correspondence references an absent revision"))
            if correspondence.relation is UnitDeltaRelation.EQUIVALENT:
                if len(correspondence.old_revision_ids) != 1 or len(correspondence.new_revision_ids) != 1:
                    issues.append(
                        _issue(
                            SourceAccountCheckCode.DELTA_CLOSURE,
                            delta.delta_account_id(),
                            "equivalent unit correspondence must retain exactly one old and one new revision",
                        )
                    )
                    continue
                old_revision = revisions.get(correspondence.old_revision_ids[0])
                new_revision = revisions.get(correspondence.new_revision_ids[0])
                if old_revision is not None and new_revision is not None:
                    old_commitment = (
                        old_revision.semantic_text_hash,
                        old_revision.structure_root,
                        old_revision.semantic_metadata_root,
                    )
                    new_commitment = (
                        new_revision.semantic_text_hash,
                        new_revision.structure_root,
                        new_revision.semantic_metadata_root,
                    )
                    if old_commitment != new_commitment:
                        issues.append(
                            _issue(
                                SourceAccountCheckCode.DELTA_CLOSURE,
                                correspondence.correspondence_id(),
                                "equivalent unit correspondence changes a semantic commitment",
                                correspondence.old_revision_ids[0],
                                correspondence.new_revision_ids[0],
                            )
                        )
        if len(old_seen) != len(set(old_seen)) or set(old_seen) != set(delta.old_revision_ids):
            issues.append(_issue(SourceAccountCheckCode.DELTA_CLOSURE, delta.delta_account_id(), "old revision population is not exactly covered"))
        if len(new_seen) != len(set(new_seen)) or set(new_seen) != set(delta.new_revision_ids):
            issues.append(_issue(SourceAccountCheckCode.DELTA_CLOSURE, delta.delta_account_id(), "new revision population is not exactly covered"))

    for correction in account.corrections:
        delta = deltas.get(correction.delta_account_id)
        if delta is None:
            issues.append(_issue(SourceAccountCheckCode.CORRECTION_CLOSURE, correction.correction_event_id, "correction delta account is absent", correction.delta_account_id))
        elif (
            delta.source_record_id != correction.source_record_id
            or delta.from_manifestation_id != correction.from_manifestation_id
            or delta.to_manifestation_id != correction.to_manifestation_id
        ):
            issues.append(_issue(SourceAccountCheckCode.CORRECTION_CLOSURE, correction.correction_event_id, "correction does not close over its delta account", correction.delta_account_id))
        linked_events = [
            event
            for event in account.events
            if isinstance(event, SourceCorrectionEvent)
            and event.correction_event_id == correction.correction_event_id
        ]
        if not linked_events:
            issues.append(
                _issue(
                    SourceAccountCheckCode.CORRECTION_CLOSURE,
                    correction.correction_event_id,
                    "correction record has no linked correction event",
                )
            )
        elif len(linked_events) > 1:
            issues.append(
                _issue(
                    SourceAccountCheckCode.CORRECTION_CLOSURE,
                    correction.correction_event_id,
                    "correction record has multiple linked correction events",
                )
            )
        else:
            event = linked_events[0]
            if (
                event.source_record_id != correction.source_record_id
                or event.from_manifestation_id != correction.from_manifestation_id
                or event.to_manifestation_id != correction.to_manifestation_id
                or event.delta_account_id != correction.delta_account_id
            ):
                issues.append(
                    _issue(
                        SourceAccountCheckCode.CORRECTION_CLOSURE,
                        event.event_id(),
                        "correction event endpoints do not match its retained correction record",
                        correction.correction_event_id,
                    )
                )
            if event.account_seq != correction.account_seq:
                issues.append(
                    _issue(
                        SourceAccountCheckCode.CORRECTION_CLOSURE,
                        event.event_id(),
                        "correction event sequence does not match its retained correction record",
                        str(correction.account_seq),
                        str(event.account_seq),
                    )
                )
            if (
                event.legal_effect != correction.legal_effect
                or event.correction_kind != correction.correction_kind
                or event.instrument_ref != correction.instrument_ref
                or event.effect_from != correction.effect_from
                or event.reviewed != correction.reviewed
            ):
                issues.append(
                    _issue(
                        SourceAccountCheckCode.CORRECTION_CLOSURE,
                        event.event_id(),
                        "correction event semantic fields do not match its retained correction record",
                        correction.correction_event_id,
                    )
                )

    for event in account.events:
        if type(event) not in {
            ManifestationObservationEvent,
            ManifestationDesignationEvent,
            UnitRevisionDesignationEvent,
            AvailabilityEvent,
            SourceCorrectionEvent,
        }:
            issues.append(_issue(SourceAccountCheckCode.UNSUPPORTED_ROW, repr(type(event)), "event class is outside the closed source-account vocabulary"))
            continue
        if isinstance(event, (ManifestationObservationEvent, ManifestationDesignationEvent)):
            if event.source_record_id not in records:
                issues.append(_issue(SourceAccountCheckCode.REFERENCE_CLOSURE, event.event_id(), "manifestation event source record is absent", event.source_record_id))
            if isinstance(event, ManifestationObservationEvent) or event.manifestation_id is not None:
                manifestation_id = event.manifestation_id
                if manifestation_id not in manifestations:
                    issues.append(_issue(SourceAccountCheckCode.REFERENCE_CLOSURE, event.event_id(), "manifestation event target is absent", manifestation_id or ""))
                elif manifestations[manifestation_id].source_record_id != event.source_record_id:
                    issues.append(_issue(SourceAccountCheckCode.REFERENCE_CLOSURE, event.event_id(), "manifestation event joins a different source record", event.source_record_id, manifestations[manifestation_id].source_record_id))
        elif isinstance(event, AvailabilityEvent):
            if event.manifestation_id not in manifestations:
                issues.append(_issue(SourceAccountCheckCode.REFERENCE_CLOSURE, event.event_id(), "availability event manifestation is absent", event.manifestation_id))
        elif isinstance(event, UnitRevisionDesignationEvent):
            revision = revisions.get(event.revision_id or "")
            if event.coordinate_id not in coordinates or (event.revision_id is not None and (revision is None or revision.coordinate_id != event.coordinate_id)):
                issues.append(_issue(SourceAccountCheckCode.REFERENCE_CLOSURE, event.event_id(), "unit designation does not close over coordinate/revision", event.coordinate_id, event.revision_id or ""))
        elif isinstance(event, SourceCorrectionEvent):
            if event.correction_event_id not in corrections or event.delta_account_id not in deltas:
                issues.append(_issue(SourceAccountCheckCode.REFERENCE_CLOSURE, event.event_id(), "correction event does not reference retained correction/delta rows", event.correction_event_id, event.delta_account_id))
    return issues


def check_source_account(
    request: SourceAccountCheckInput,
) -> SourceAccountCheckResult:
    """Check an account against an independently supplied expected universe."""
    if type(request) is not SourceAccountCheckInput:
        issue = _issue(SourceAccountCheckCode.INPUT_TYPE, "request", "request must be exactly SourceAccountCheckInput")
        return SourceAccountCheckResult(SourceAccountCheckStatus.UNCHECKABLE, (issue,), None, None, None)
    if type(request.account) is not SourceAccount:
        issue = _issue(SourceAccountCheckCode.INPUT_TYPE, "account", "account must be exactly SourceAccount")
        return SourceAccountCheckResult(SourceAccountCheckStatus.UNCHECKABLE, (issue,), None, None, None)
    if type(request.expected) is not SourceAccountExpectedUniverse:
        issue = _issue(SourceAccountCheckCode.EXPECTED_UNIVERSE_TYPE, "expected", "expected must be exactly SourceAccountExpectedUniverse")
        return SourceAccountCheckResult(SourceAccountCheckStatus.UNCHECKABLE, (issue,), None, None, None)

    expected = request.expected
    account = request.account
    issues: list[SourceAccountCheckIssue] = []
    if not _validate_account_shape(account, issues):
        # The expected root is still independently computable, but no actual
        # head may be claimed when a primitive population cannot be admitted
        # to the closed checker vocabulary.
        expected_universe_root, _expected_head = _expected_root(expected)
        ordered = tuple(
            sorted(
                issues,
                key=lambda item: item.residual_id,
            )
        )
        return SourceAccountCheckResult(
            SourceAccountCheckStatus.UNSUPPORTED,
            ordered,
            None,
            expected_universe_root,
            None,
        )
    for expected_field, expected_values in _expected_identity_fields(expected):
        duplicate_values = _duplicates(expected_values)
        for value in duplicate_values:
            issues.append(_issue(SourceAccountCheckCode.EXPECTED_DUPLICATE, value, f"expected universe repeats {expected_field} identity"))
        rows = _account_rows_for_field(account, expected_field)
        expected_type = _expected_row_type(expected_field)
        for row in rows:
            if type(row) is not expected_type:
                issues.append(_issue(SourceAccountCheckCode.UNSUPPORTED_ROW, expected_field, f"row type {type(row).__name__} is outside the closed source-account vocabulary"))
        actual_values = _actual_ids(account, expected_field)
        for value in _duplicates(actual_values):
            issues.append(_issue(SourceAccountCheckCode.ACTUAL_DUPLICATE, value, f"account repeats {expected_field} identity"))
        expected_set = set(expected_values)
        actual_set = set(actual_values)
        for value in sorted(expected_set - actual_set):
            issues.append(_issue(SourceAccountCheckCode.EXPECTED_MISSING, value, f"expected {expected_field} row is absent from account"))
        for value in sorted(actual_set - expected_set):
            issues.append(_issue(SourceAccountCheckCode.ACTUAL_SURPLUS, value, f"account contains an unlisted {expected_field} row"))

    expected_events = {item.sequence: item.event_id for item in expected.events}
    if len(expected_events) != len(expected.events):
        issues.append(_issue(SourceAccountCheckCode.EXPECTED_DUPLICATE, "events", "expected event sequence is duplicated"))
    for event_id in _duplicates(item.event_id for item in expected.events):
        issues.append(
            _issue(
                SourceAccountCheckCode.EXPECTED_DUPLICATE,
                event_id,
                "expected event identity is duplicated across sequences",
            )
        )
    issues.extend(
        _event_sequence_density_issues(
            "expected",
            (item.sequence for item in expected.events),
        )
    )
    actual_events: dict[int, str] = {}
    for event in account.events:
        event_shape = _event_sequence_and_id(event)
        if event_shape is None:
            issues.append(_issue(SourceAccountCheckCode.UNSUPPORTED_ROW, repr(type(event)), "event lacks a typed sequence or identity"))
            continue
        sequence, event_id = event_shape
        if sequence in actual_events:
            issues.append(_issue(SourceAccountCheckCode.ACTUAL_DUPLICATE, str(sequence), "account event sequence is duplicated"))
        actual_events[sequence] = event_id
        recomputed_id = _recompute_event_id(event)
        if recomputed_id is None:
            issues.append(_issue(SourceAccountCheckCode.UNSUPPORTED_ROW, str(sequence), "event cannot be independently reconstructed"))
        elif recomputed_id != event_id:
            issues.append(_issue(SourceAccountCheckCode.EVENT_ID_MISMATCH, event_id, "event id does not match independently reconstructed event body", recomputed_id))
        if _event_carries_authority(event):
            issues.append(_issue(SourceAccountCheckCode.AUTHORITY_FLAG, event_id, "source-account event carries an authority flag"))
    for event_id in _duplicates(actual_events.values()):
        issues.append(
            _issue(
                SourceAccountCheckCode.ACTUAL_DUPLICATE,
                event_id,
                "account event identity is duplicated across sequences",
            )
        )
    issues.extend(
        _event_sequence_density_issues(
            "account",
            (event.account_seq for event in account.events),
        )
    )
    if actual_events != expected_events:
        for sequence in sorted(set(expected_events) - set(actual_events)):
            issues.append(_issue(SourceAccountCheckCode.EVENT_SEQUENCE, str(sequence), "expected event sequence is absent"))
        for sequence in sorted(set(actual_events) - set(expected_events)):
            issues.append(_issue(SourceAccountCheckCode.EVENT_SEQUENCE, str(sequence), "account event sequence is not in expected universe"))
        for sequence in sorted(set(actual_events) & set(expected_events)):
            if actual_events[sequence] != expected_events[sequence]:
                issues.append(_issue(SourceAccountCheckCode.EVENT_SEQUENCE, str(sequence), "account event identity differs from expected sequence", actual_events[sequence], expected_events[sequence]))

    issues.extend(_check_references(account))
    try:
        expected_universe_root, expected_head = _expected_root(expected)
        actual_universe_root, actual_head = _root_from_actual(account)
    except (AttributeError, TypeError, ValueError) as exc:
        issue = _issue(SourceAccountCheckCode.ROOT_MISMATCH, "account", f"root reconstruction failed: {exc}")
        return SourceAccountCheckResult(SourceAccountCheckStatus.UNCHECKABLE, tuple(issues + [issue]), None, None, None)
    if expected.expected_head is not None and expected.expected_head != expected_head:
        issues.append(_issue(SourceAccountCheckCode.EXPECTED_HEAD_MISMATCH, "expected_head", "supplied expected head does not match expected primitive universe", expected.expected_head.source_account_root, expected_head.source_account_root))
    if actual_universe_root != expected_universe_root:
        issues.append(_issue(SourceAccountCheckCode.ROOT_MISMATCH, "source_account_root", "independently reconstructed account root differs from expected universe root", actual_universe_root, expected_universe_root))
    if expected.expected_head is not None and actual_head != expected.expected_head:
        issues.append(_issue(SourceAccountCheckCode.ROOT_MISMATCH, "account_head", "actual account head differs from externally supplied expected head", actual_head.source_account_root, expected.expected_head.source_account_root))

    # A default-empty account paired with an empty expected universe has no
    # source record, manifestation, coordinate, or revision to check.  Matching
    # empty roots are not a verified legal source.  There is no separate
    # "explicit empty" admission on this carrier; absence stays uncheckable.
    if (
        not account.records
        and not account.manifestations
        and not account.coordinates
        and not account.revisions
        and not expected.source_record_ids
        and not expected.manifestation_ids
        and not expected.coordinate_ids
        and not expected.revision_ids
    ):
        issues.append(
            _issue(
                SourceAccountCheckCode.EMPTY_POPULATION,
                "source_population",
                "no source record, manifestation, coordinate, or revision was supplied",
            )
        )

    unique = {item.residual_id: item for item in issues}
    ordered = tuple(sorted(unique.values(), key=lambda item: item.residual_id))
    unsupported = any(item.code is SourceAccountCheckCode.UNSUPPORTED_ROW for item in ordered)
    empty_only = bool(ordered) and all(
        item.code is SourceAccountCheckCode.EMPTY_POPULATION for item in ordered
    )
    status = (
        SourceAccountCheckStatus.UNSUPPORTED
        if unsupported
        else SourceAccountCheckStatus.UNCHECKABLE
        if empty_only
        else SourceAccountCheckStatus.MISMATCH
        if ordered
        else SourceAccountCheckStatus.VERIFIED
    )
    return SourceAccountCheckResult(status, ordered, actual_head, expected_universe_root, actual_universe_root)


__all__ = [
    "SourceAccountCheckerError",
    "SourceAccountCheckStatus",
    "SourceAccountCheckCode",
    "SourceAccountExpectedEvent",
    "SourceAccountExpectedUniverse",
    "SourceAccountCheckInput",
    "SourceAccountCheckIssue",
    "SourceAccountCheckResult",
    "check_source_account",
]
