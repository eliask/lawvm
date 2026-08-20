"""Typed temporal accounting and temporary overlays for the U.S. frontend.

The U.S. dry-run used to recognise a sunset reversion as a comparison-side
classification only.  This module supplies the next, deliberately narrow seam:
source operations receive one typed temporal disposition, temporary provisions
can be materialised over a retained permanent background, and release-point
comparisons are refused when their legal or keeper coordinates do not match.

The carriers in this module are evidence and phase-local admission records.  In
particular, an :class:`OperationSource` date is provenance; it is never an
execution permit.  Replay authority remains on the core temporal/event and
timeline seams.  An unresolved record is therefore preserved in the account
instead of being silently converted into an immediate operation.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, replace
from enum import StrEnum
from collections.abc import Iterable, Mapping

from lawvm.core.branch_authority import COMMENCED_STATUS, PENDING_CONDITION_STATUS
from lawvm.core.filter_result import (
    FilterResult,
    PendingItem,
    RejectedItem,
    check_filter_result_conservation,
    FilterConservationReport,
)
from lawvm.core.ir import IRNode, LegalAddress, LegalOperation, ProvisionVersion
from lawvm.core.ir_helpers import irnode_content_hash
from lawvm.core.provenance import OperationSource
from lawvm.core.semantic_types import IRNodeKind
from lawvm.substrate.canonical_json import JsonValue
from lawvm.us_federal.release_points import ReleasePointCoordinate, ReleasePointRole
from lawvm.us_federal.sunset import (
    DISPOSITION_SUNSET_REVERSION,
    SunsetClassification,
)


# Stable rule vocabulary.  Each literal is cataloged in
# ``spec_ledger_us_catalog._US_RULE_SPECS`` so a new temporal residual cannot
# enter the frontend without a believed-spec hypothesis.
US_TEMPORAL_DISPOSITION_ACCOUNT_RULE_ID = "us_temporal_operation_disposition_account"
US_TEMPORAL_SOURCE_MISSING_RULE_ID = "us_temporal_source_missing"
US_TEMPORAL_EFFECTIVE_SCHEDULED_RULE_ID = "us_temporal_effective_date_scheduled"
US_TEMPORAL_CONDITION_PENDING_RULE_ID = "us_temporal_condition_pending"
US_TEMPORAL_APPLICABILITY_PENDING_RULE_ID = "us_temporal_applicability_unresolved"
US_TEMPORAL_EXPIRY_RULE_ID = "us_temporal_temporary_expired"
US_TEMPORAL_SAVED_CASE_RULE_ID = "us_temporal_saved_case_overlay"
US_TEMPORAL_TEMPORARY_ACTIVE_RULE_ID = "us_temporal_temporary_overlay_active"
US_TEMPORAL_IMMEDIATE_RULE_ID = "us_temporal_immediate_at_enactment"
US_TEMPORAL_DISPOSITION_TOTALITY_RULE_ID = "us_temporal_disposition_totality"
US_TEMPORAL_OVERLAY_RULE_ID = "us_temporal_temporary_overlay"
US_TEMPORAL_REVERSION_RULE_ID = "us_temporal_sunset_reversion_materialized"
US_TEMPORAL_OVERLAY_UNRESOLVED_RULE_ID = "us_temporal_overlay_content_unresolved"
US_TEMPORAL_KEEPER_COORDINATE_RULE_ID = "us_temporal_keeper_coordinate"
US_TEMPORAL_KEEPER_COMMENSURABILITY_RULE_ID = "us_temporal_keeper_legal_commensurability"
US_TEMPORAL_KEEPER_INCOMMENSURATE_RULE_ID = "us_temporal_keeper_incommensurate"
US_TEMPORAL_KEEPER_MISSING_RULE_ID = "us_temporal_keeper_coordinate_missing"
US_TEMPORAL_SAME_MOMENT_BLOCKED_RULE_ID = "us_temporal_same_moment_conflict_blocked"
US_TEMPORAL_FILTER_CONSERVATION_RULE_ID = "us_temporal_operation_filter_conservation"

_TEMPORAL_DATE_RULE_ID = "us_temporal_coordinate_date_shape"


class USTemporalDisposition(StrEnum):
    """Closed temporal classification for one source operation."""

    IMMEDIATE = "immediate"
    SCHEDULED = "scheduled"
    TEMPORARY_ACTIVE = "temporary_active"
    CONDITION_PENDING = "condition_pending"
    APPLICABILITY_PENDING = "applicability_pending"
    EXPIRED = "expired"
    SAVED_CASE = "saved_case"
    UNRESOLVED = "unresolved"


class USTemporalAccountStatus(StrEnum):
    """Whether the per-operation temporal account is closed."""

    COMPLETE = "complete"
    BLOCKED = "blocked"


class USOverlaySelection(StrEnum):
    """Which version a temporary-overlay materialization selected."""

    BACKGROUND = "background"
    TEMPORARY = "temporary"
    WITHHELD = "withheld"


class KeeperCommensurability(StrEnum):
    """Outcome of comparing two legal/keeper coordinates."""

    COMMENSURATE = "commensurate"
    INCOMMENSURATE = "incommensurate"
    UNRESOLVED = "unresolved"


def _validate_date(value: str, *, field: str, required: bool = False) -> None:
    if type(value) is not str:
        raise TypeError(f"{_TEMPORAL_DATE_RULE_ID}: {field} must be a string")
    if not value:
        if required:
            raise ValueError(f"{_TEMPORAL_DATE_RULE_ID}: {field} is required")
        return
    try:
        parsed = dt.date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(
            f"{_TEMPORAL_DATE_RULE_ID}: {field} must be an exact YYYY-MM-DD date"
        ) from exc
    if parsed.isoformat() != value:
        raise ValueError(
            f"{_TEMPORAL_DATE_RULE_ID}: {field} must be an exact YYYY-MM-DD date"
        )


def _require_text(value: str, *, field: str) -> str:
    if type(value) is not str or not value.strip():
        raise ValueError(f"{US_TEMPORAL_DISPOSITION_TOTALITY_RULE_ID}: {field} must be non-empty text")
    if value != value.strip():
        raise ValueError(f"{US_TEMPORAL_DISPOSITION_TOTALITY_RULE_ID}: {field} must be canonical text")
    return value


def _scope_key(operation: LegalOperation) -> tuple[str, ...]:
    """Canonical, typed projection of operation applicability predicates."""

    keys: list[str] = []
    for predicate in operation.applicability:
        includes = ",".join(sorted(predicate.includes))
        keys.append(f"{predicate.dimension}={includes}")
    return tuple(keys)


@dataclass(frozen=True, slots=True)
class USLegalTimeCoordinate:
    """Separate legal-time axes used when comparing two materializations."""

    as_of: str
    enactment_cutoff: str = ""
    effectiveness_cutoff: str = ""
    applicability_key: str = ""
    condition_key: str = ""
    expiry_horizon: str = ""
    saved_case_key: str = ""

    def __post_init__(self) -> None:
        _validate_date(self.as_of, field="USLegalTimeCoordinate.as_of", required=True)
        for field in (
            "enactment_cutoff",
            "effectiveness_cutoff",
            "expiry_horizon",
        ):
            _validate_date(getattr(self, field), field=f"USLegalTimeCoordinate.{field}")
        for field in ("applicability_key", "condition_key", "saved_case_key"):
            value = getattr(self, field)
            if type(value) is not str:
                raise TypeError(f"{_TEMPORAL_DATE_RULE_ID}: {field} must be a string")
            if value != value.strip():
                raise ValueError(f"{_TEMPORAL_DATE_RULE_ID}: {field} must be canonical text")

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "as_of": self.as_of,
            "enactment_cutoff": self.enactment_cutoff,
            "effectiveness_cutoff": self.effectiveness_cutoff,
            "applicability_key": self.applicability_key,
            "condition_key": self.condition_key,
            "expiry_horizon": self.expiry_horizon,
            "saved_case_key": self.saved_case_key,
        }


@dataclass(frozen=True, slots=True)
class USKeeperCoordinate:
    """A release-point keeper plus the legal-time coordinate it contains."""

    release: ReleasePointCoordinate
    comparison_group: str
    legal: USLegalTimeCoordinate

    def __post_init__(self) -> None:
        if not isinstance(self.release, ReleasePointCoordinate):
            raise TypeError("USKeeperCoordinate.release must be ReleasePointCoordinate")
        _require_text(self.comparison_group, field="USKeeperCoordinate.comparison_group")
        if not isinstance(self.legal, USLegalTimeCoordinate):
            raise TypeError("USKeeperCoordinate.legal must be USLegalTimeCoordinate")

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "release": self.release.to_jsonable(),
            "comparison_group": self.comparison_group,
            "legal": self.legal.to_jsonable(),
        }


@dataclass(frozen=True, slots=True)
class USKeeperComparison:
    """Admission report for a keeper/legal state comparison.

    ``comparable`` is deliberately the only positive projection.  It never
    grants replay authority, and a blocked result retains its concrete reason.
    """

    left: USKeeperCoordinate
    right: USKeeperCoordinate
    status: KeeperCommensurability
    rule_id: str
    reason: str
    same_moment_conflict: bool = False

    @property
    def comparable(self) -> bool:
        return self.status is KeeperCommensurability.COMMENSURATE and not self.same_moment_conflict

    @property
    def comparison_blocked(self) -> bool:
        return not self.comparable

    @property
    def replay_authorized(self) -> bool:
        return False

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "left": self.left.to_jsonable(),
            "right": self.right.to_jsonable(),
            "status": self.status.value,
            "rule_id": self.rule_id,
            "reason": self.reason,
            "same_moment_conflict": self.same_moment_conflict,
            "comparable": self.comparable,
            "replay_authorized": False,
        }


def compare_us_keeper_coordinates(
    left: USKeeperCoordinate,
    right: USKeeperCoordinate,
) -> USKeeperComparison:
    """Compare two states only when their legal and keeper coordinates match."""

    if not isinstance(left, USKeeperCoordinate) or not isinstance(right, USKeeperCoordinate):
        raise TypeError("compare_us_keeper_coordinates requires USKeeperCoordinate values")
    if left.release.title_code != right.release.title_code:
        return USKeeperComparison(
            left, right, KeeperCommensurability.INCOMMENSURATE,
            US_TEMPORAL_KEEPER_INCOMMENSURATE_RULE_ID,
            "release-point title codes differ",
        )
    if left.comparison_group != right.comparison_group:
        return USKeeperComparison(
            left, right, KeeperCommensurability.INCOMMENSURATE,
            US_TEMPORAL_KEEPER_INCOMMENSURATE_RULE_ID,
            "keeper comparison groups differ",
        )
    roles = {left.release.role, right.release.role}
    if roles != {ReleasePointRole.BASE, ReleasePointRole.ORACLE}:
        status = (
            KeeperCommensurability.UNRESOLVED
            if ReleasePointRole.UNKNOWN in roles
            else KeeperCommensurability.INCOMMENSURATE
        )
        rule_id = (
            US_TEMPORAL_KEEPER_MISSING_RULE_ID
            if status is KeeperCommensurability.UNRESOLVED
            else US_TEMPORAL_KEEPER_INCOMMENSURATE_RULE_ID
        )
        return USKeeperComparison(left, right, status, rule_id, "keeper roles are not one base and one oracle")
    if left.legal != right.legal:
        return USKeeperComparison(
            left, right, KeeperCommensurability.INCOMMENSURATE,
            US_TEMPORAL_KEEPER_COMMENSURABILITY_RULE_ID,
            "legal enactment/effectiveness/applicability/condition/expiry coordinates differ",
        )
    return USKeeperComparison(
        left, right, KeeperCommensurability.COMMENSURATE,
        US_TEMPORAL_KEEPER_COORDINATE_RULE_ID,
        "keeper and legal coordinates are commensurate",
    )


def admit_us_temporal_comparison(
    left: USKeeperCoordinate,
    right: USKeeperCoordinate,
    *,
    same_moment_conflict: bool = False,
) -> USKeeperComparison:
    """Apply the existing same-moment conflict seam before text comparison."""

    comparison = compare_us_keeper_coordinates(left, right)
    if not same_moment_conflict:
        return comparison
    return USKeeperComparison(
        left,
        right,
        KeeperCommensurability.INCOMMENSURATE,
        US_TEMPORAL_SAME_MOMENT_BLOCKED_RULE_ID,
        "same-moment incompatible temporal payload is blocked before text comparison",
        same_moment_conflict=True,
    )


@dataclass(frozen=True, slots=True)
class USConditionResolution:
    """Typed fact resolving one conditional operation."""

    operation_id: str
    resolved: bool
    effective: str = ""
    witness: str = ""

    def __post_init__(self) -> None:
        _require_text(self.operation_id, field="USConditionResolution.operation_id")
        _validate_date(self.effective, field="USConditionResolution.effective")
        _require_text(self.witness, field="USConditionResolution.witness")
        if type(self.resolved) is not bool:
            raise TypeError("USConditionResolution.resolved must be bool")


@dataclass(frozen=True, slots=True)
class USApplicabilityResolution:
    """Typed fact resolving an operation's applicability predicates."""

    operation_id: str
    scope_key: str
    applies: bool
    witness: str

    def __post_init__(self) -> None:
        _require_text(self.operation_id, field="USApplicabilityResolution.operation_id")
        if type(self.scope_key) is not str:
            raise TypeError("USApplicabilityResolution.scope_key must be a string")
        _require_text(self.witness, field="USApplicabilityResolution.witness")
        if type(self.applies) is not bool:
            raise TypeError("USApplicabilityResolution.applies must be bool")


@dataclass(frozen=True, slots=True)
class USSavedCaseResolution:
    """Typed saved-case fact that can retain an expired temporary provision."""

    operation_id: str
    applies: bool
    valid_until: str = ""
    witness: str = ""

    def __post_init__(self) -> None:
        _require_text(self.operation_id, field="USSavedCaseResolution.operation_id")
        _validate_date(self.valid_until, field="USSavedCaseResolution.valid_until")
        _require_text(self.witness, field="USSavedCaseResolution.witness")
        if type(self.applies) is not bool:
            raise TypeError("USSavedCaseResolution.applies must be bool")


@dataclass(frozen=True, slots=True)
class USOperationTemporalRecord:
    """One total temporal disposition row for one operation."""

    op_id: str
    source_statute_id: str
    enacted: str
    effective: str
    expires: str
    applicability_scopes: tuple[str, ...]
    condition_key: str
    saved_case_key: str
    disposition: USTemporalDisposition
    rule_id: str
    witness: str

    def __post_init__(self) -> None:
        _require_text(self.op_id, field="USOperationTemporalRecord.op_id")
        if type(self.source_statute_id) is not str:
            raise TypeError("USOperationTemporalRecord.source_statute_id must be a string")
        for field in ("enacted", "effective", "expires"):
            _validate_date(getattr(self, field), field=f"USOperationTemporalRecord.{field}")
        object.__setattr__(self, "applicability_scopes", tuple(self.applicability_scopes))
        if not isinstance(self.disposition, USTemporalDisposition):
            raise TypeError("USOperationTemporalRecord.disposition must be USTemporalDisposition")
        _require_text(self.rule_id, field="USOperationTemporalRecord.rule_id")
        _require_text(self.witness, field="USOperationTemporalRecord.witness")
        if self.effective and self.expires and self.effective > self.expires:
            raise ValueError(
                f"{US_TEMPORAL_DISPOSITION_TOTALITY_RULE_ID}: effective date is after expiry"
            )

    @property
    def blocked(self) -> bool:
        return self.disposition in {
            USTemporalDisposition.CONDITION_PENDING,
            USTemporalDisposition.APPLICABILITY_PENDING,
            USTemporalDisposition.UNRESOLVED,
        }

    @property
    def replay_authorized(self) -> bool:
        return False

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "op_id": self.op_id,
            "source_statute_id": self.source_statute_id,
            "enacted": self.enacted,
            "effective": self.effective,
            "expires": self.expires,
            "applicability_scopes": list(self.applicability_scopes),
            "condition_key": self.condition_key,
            "saved_case_key": self.saved_case_key,
            "disposition": self.disposition.value,
            "rule_id": self.rule_id,
            "witness": self.witness,
            "blocked": self.blocked,
            "replay_authorized": False,
        }


def _record(
    operation: LegalOperation,
    *,
    source: OperationSource | None,
    disposition: USTemporalDisposition,
    rule_id: str,
    witness: str,
    effective: str = "",
) -> USOperationTemporalRecord:
    return USOperationTemporalRecord(
        op_id=operation.op_id,
        source_statute_id=source.statute_id if source else "",
        enacted=source.enacted if source else "",
        effective=effective,
        expires=source.expires if source else "",
        applicability_scopes=_scope_key(operation),
        condition_key=source.legal_status if source and source.legal_status != COMMENCED_STATUS else "",
        saved_case_key="",
        disposition=disposition,
        rule_id=rule_id,
        witness=witness,
    )


def derive_us_temporal_disposition(
    operation: LegalOperation,
    as_of: str,
    *,
    condition_resolutions: Mapping[str, USConditionResolution] | None = None,
    applicability_resolutions: Mapping[str, USApplicabilityResolution] | None = None,
    saved_case_resolutions: Mapping[str, USSavedCaseResolution] | None = None,
) -> USOperationTemporalRecord:
    """Derive exactly one temporal disposition without granting replay authority."""

    if not isinstance(operation, LegalOperation):
        raise TypeError("derive_us_temporal_disposition requires LegalOperation")
    _validate_date(as_of, field="derive_us_temporal_disposition.as_of", required=True)
    conditions = condition_resolutions or {}
    applicability = applicability_resolutions or {}
    saved_cases = saved_case_resolutions or {}
    source = operation.source
    if source is None:
        return _record(
            operation,
            source=None,
            disposition=USTemporalDisposition.UNRESOLVED,
            rule_id=US_TEMPORAL_SOURCE_MISSING_RULE_ID,
            witness="operation has no typed OperationSource; temporal authority is withheld",
        )

    for field in ("enacted", "effective", "expires"):
        _validate_date(getattr(source, field), field=f"OperationSource.{field}")

    effective = source.effective or source.enacted if source.legal_status == COMMENCED_STATUS else ""
    if source.legal_status == PENDING_CONDITION_STATUS:
        resolution = conditions.get(operation.op_id)
        if resolution is None:
            return _record(
                operation,
                source=source,
                disposition=USTemporalDisposition.CONDITION_PENDING,
                rule_id=US_TEMPORAL_CONDITION_PENDING_RULE_ID,
                witness="typed condition-resolution fact is absent",
            )
        if not resolution.resolved:
            return _record(
                operation,
                source=source,
                disposition=USTemporalDisposition.CONDITION_PENDING,
                rule_id=US_TEMPORAL_CONDITION_PENDING_RULE_ID,
                witness=f"condition remains unresolved by {resolution.witness}",
            )
        if not resolution.effective:
            return _record(
                operation,
                source=source,
                disposition=USTemporalDisposition.UNRESOLVED,
                rule_id=US_TEMPORAL_DISPOSITION_TOTALITY_RULE_ID,
                witness=f"resolved condition {resolution.witness} carries no effective date",
            )
        effective = resolution.effective

    if source.legal_status != COMMENCED_STATUS and source.legal_status != PENDING_CONDITION_STATUS:
        return _record(
            operation,
            source=source,
            disposition=USTemporalDisposition.UNRESOLVED,
            rule_id=US_TEMPORAL_CONDITION_PENDING_RULE_ID,
            witness=(
                f"source legal_status={source.legal_status!r} does not prove commencement; "
                "source timing remains evidence only"
            ),
        )

    scope_keys = _scope_key(operation)
    if scope_keys:
        resolution = applicability.get(operation.op_id)
        if resolution is None or resolution.scope_key != "|".join(scope_keys) or not resolution.applies:
            witness = (
                "typed applicability-resolution fact is absent or does not prove the "
                "operation scope"
                if resolution is None
                else f"applicability is not proved by {resolution.witness}"
            )
            return _record(
                operation,
                source=source,
                disposition=USTemporalDisposition.APPLICABILITY_PENDING,
                rule_id=US_TEMPORAL_APPLICABILITY_PENDING_RULE_ID,
                witness=witness,
                effective=effective,
            )

    if not effective:
        return _record(
            operation,
            source=source,
            disposition=USTemporalDisposition.UNRESOLVED,
            rule_id=US_TEMPORAL_DISPOSITION_TOTALITY_RULE_ID,
            witness="commenced source carries neither an effective nor enacted date",
        )
    if source.expires and effective > source.expires:
        return _record(
            operation,
            source=source,
            disposition=USTemporalDisposition.UNRESOLVED,
            rule_id=US_TEMPORAL_DISPOSITION_TOTALITY_RULE_ID,
            witness="source effective date is after its expiry cutoff",
            effective=effective,
        )
    if effective > as_of:
        return _record(
            operation,
            source=source,
            disposition=USTemporalDisposition.SCHEDULED,
            rule_id=US_TEMPORAL_EFFECTIVE_SCHEDULED_RULE_ID,
            witness=f"typed effective date {effective} is after as_of {as_of}",
            effective=effective,
        )
    if source.expires and as_of >= source.expires:
        saved = saved_cases.get(operation.op_id)
        if saved is not None and saved.applies and (not saved.valid_until or as_of < saved.valid_until):
            return _record(
                operation,
                source=source,
                disposition=USTemporalDisposition.SAVED_CASE,
                rule_id=US_TEMPORAL_SAVED_CASE_RULE_ID,
                witness=f"saved-case overlay applies by {saved.witness}",
                effective=effective,
            )
        return _record(
            operation,
            source=source,
            disposition=USTemporalDisposition.EXPIRED,
            rule_id=US_TEMPORAL_EXPIRY_RULE_ID,
            witness=f"exclusive expiry cutoff {source.expires} has passed",
            effective=effective,
        )
    if source.expires:
        return _record(
            operation,
            source=source,
            disposition=USTemporalDisposition.TEMPORARY_ACTIVE,
            rule_id=US_TEMPORAL_TEMPORARY_ACTIVE_RULE_ID,
            witness=f"temporary provision remains active before {source.expires}",
            effective=effective,
        )
    return _record(
        operation,
        source=source,
        disposition=USTemporalDisposition.IMMEDIATE,
        rule_id=US_TEMPORAL_IMMEDIATE_RULE_ID,
        witness=f"commenced source is effective at or before {as_of}",
        effective=effective,
    )


@dataclass(frozen=True, slots=True)
class USTemporalAccount:
    """Conserved temporal account: one row for every input operation."""

    records: tuple[USOperationTemporalRecord, ...]
    operation_count: int
    status: USTemporalAccountStatus

    def __post_init__(self) -> None:
        records = tuple(self.records)
        if any(not isinstance(record, USOperationTemporalRecord) for record in records):
            raise TypeError("USTemporalAccount.records must contain temporal records")
        if len({record.op_id for record in records}) != len(records):
            raise ValueError(f"{US_TEMPORAL_DISPOSITION_TOTALITY_RULE_ID}: duplicate operation id")
        if type(self.operation_count) is not int or self.operation_count != len(records):
            raise ValueError(
                f"{US_TEMPORAL_DISPOSITION_TOTALITY_RULE_ID}: one record is required for every operation"
            )
        if not isinstance(self.status, USTemporalAccountStatus):
            raise TypeError("USTemporalAccount.status must be USTemporalAccountStatus")
        expected = (
            USTemporalAccountStatus.BLOCKED
            if any(record.blocked for record in records)
            else USTemporalAccountStatus.COMPLETE
        )
        if self.status is not expected:
            raise ValueError(f"{US_TEMPORAL_DISPOSITION_TOTALITY_RULE_ID}: account status is not total")
        object.__setattr__(self, "records", records)

    @property
    def blocked_count(self) -> int:
        return sum(record.blocked for record in self.records)

    @property
    def replay_authorized(self) -> bool:
        return False

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "rule_id": US_TEMPORAL_DISPOSITION_ACCOUNT_RULE_ID,
            "records": [record.to_jsonable() for record in self.records],
            "operation_count": self.operation_count,
            "blocked_count": self.blocked_count,
            "status": self.status.value,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class USTemporalOperationAdmission:
    """Lossless temporal admission result for a typed operation batch."""

    account: USTemporalAccount
    result: FilterResult[LegalOperation]
    conservation: FilterConservationReport
    rule_id: str = US_TEMPORAL_FILTER_CONSERVATION_RULE_ID

    def __post_init__(self) -> None:
        if not isinstance(self.account, USTemporalAccount):
            raise TypeError("USTemporalOperationAdmission.account must be USTemporalAccount")
        if not isinstance(self.result, FilterResult):
            raise TypeError("USTemporalOperationAdmission.result must be FilterResult")
        if not isinstance(self.conservation, FilterConservationReport):
            raise TypeError(
                "USTemporalOperationAdmission.conservation must be FilterConservationReport"
            )
        if not self.conservation.is_conserved:
            raise ValueError(
                f"{US_TEMPORAL_FILTER_CONSERVATION_RULE_ID}: temporal operation lanes are not conserved"
            )

    @property
    def accepted_operations(self) -> tuple[LegalOperation, ...]:
        return self.result.accepted_items

    @property
    def replay_authorized(self) -> bool:
        return False

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "rule_id": self.rule_id,
            "account": self.account.to_jsonable(),
            "accepted_operation_ids": [operation.op_id for operation in self.result.accepted_items],
            "rejected_operation_ids": [item.item.op_id for item in self.result.rejected_items],
            "pending_operation_ids": [item.item.op_id for item in self.result.pending_items],
            "conservation": {
                "input_count": self.conservation.input_count,
                "accepted_count": self.conservation.accepted_count,
                "rejected_count": self.conservation.rejected_count,
                "pending_count": self.conservation.pending_count,
                "status": self.conservation.conservation_status,
            },
            "replay_authorized": False,
        }


def build_us_temporal_account(
    operations: Iterable[LegalOperation],
    as_of: str,
    *,
    condition_resolutions: Mapping[str, USConditionResolution] | None = None,
    applicability_resolutions: Mapping[str, USApplicabilityResolution] | None = None,
    saved_case_resolutions: Mapping[str, USSavedCaseResolution] | None = None,
) -> USTemporalAccount:
    """Build a conserved account, retaining blocked rows in input order."""

    operation_tuple = tuple(operations)
    if any(not isinstance(operation, LegalOperation) for operation in operation_tuple):
        raise TypeError("build_us_temporal_account requires LegalOperation values")
    records = tuple(
        derive_us_temporal_disposition(
            operation,
            as_of,
            condition_resolutions=condition_resolutions,
            applicability_resolutions=applicability_resolutions,
            saved_case_resolutions=saved_case_resolutions,
        )
        for operation in operation_tuple
    )
    status = (
        USTemporalAccountStatus.BLOCKED
        if any(record.blocked for record in records)
        else USTemporalAccountStatus.COMPLETE
    )
    return USTemporalAccount(records=records, operation_count=len(operation_tuple), status=status)


def build_us_temporal_operation_admission(
    operations: Iterable[LegalOperation],
    as_of: str,
    *,
    condition_resolutions: Mapping[str, USConditionResolution] | None = None,
    applicability_resolutions: Mapping[str, USApplicabilityResolution] | None = None,
    saved_case_resolutions: Mapping[str, USSavedCaseResolution] | None = None,
) -> USTemporalOperationAdmission:
    """Partition operations by typed temporal disposition without dropping any.

    Immediate, active-temporary, and saved-case operations are the only values
    admitted to the execution lane.  Scheduled and unresolved-condition rows
    remain pending; expired and otherwise unresolved rows remain explicit
    rejections.  The returned conservation report proves that every input
    operation occupies exactly one lane.
    """

    operation_tuple = tuple(operations)
    account = build_us_temporal_account(
        operation_tuple,
        as_of,
        condition_resolutions=condition_resolutions,
        applicability_resolutions=applicability_resolutions,
        saved_case_resolutions=saved_case_resolutions,
    )
    records_by_id = {record.op_id: record for record in account.records}
    if len(records_by_id) != len(operation_tuple) or {
        operation.op_id for operation in operation_tuple
    } != set(records_by_id):
        raise ValueError(
            f"{US_TEMPORAL_FILTER_CONSERVATION_RULE_ID}: operation and temporal account IDs differ"
        )

    accepted: list[LegalOperation] = []
    rejected: list[RejectedItem[LegalOperation]] = []
    pending: list[PendingItem[LegalOperation]] = []
    for operation in operation_tuple:
        record = records_by_id[operation.op_id]
        if record.disposition in {
            USTemporalDisposition.IMMEDIATE,
            USTemporalDisposition.TEMPORARY_ACTIVE,
            USTemporalDisposition.SAVED_CASE,
        }:
            accepted.append(operation)
        elif record.disposition is USTemporalDisposition.SCHEDULED:
            pending.append(
                PendingItem(
                    item=operation,
                    reason=record.witness,
                    reason_code=record.rule_id,
                    condition="computed",
                )
            )
        elif record.disposition in {
            USTemporalDisposition.CONDITION_PENDING,
            USTemporalDisposition.APPLICABILITY_PENDING,
        }:
            pending.append(
                PendingItem(
                    item=operation,
                    reason=record.witness,
                    reason_code=record.rule_id,
                    condition="external_event",
                )
            )
        else:
            rejected.append(
                RejectedItem(
                    item=operation,
                    reason=record.witness,
                    reason_code=record.rule_id,
                    blocking=record.disposition is USTemporalDisposition.UNRESOLVED,
                )
            )

    result = FilterResult(
        accepted_items=tuple(accepted),
        rejected_items=tuple(rejected),
        pending_items=tuple(pending),
    )
    conservation = check_filter_result_conservation(operation_tuple, result)
    return USTemporalOperationAdmission(
        account=account,
        result=result,
        conservation=conservation,
    )


@dataclass(frozen=True, slots=True)
class USTemporaryOverlay:
    """A temporary version layered over a retained permanent background."""

    address: LegalAddress
    background: ProvisionVersion
    temporary: ProvisionVersion
    lineage_event_id: str
    rule_id: str = US_TEMPORAL_OVERLAY_RULE_ID

    def __post_init__(self) -> None:
        if not isinstance(self.address, LegalAddress):
            raise TypeError("USTemporaryOverlay.address must be LegalAddress")
        if not isinstance(self.background, ProvisionVersion) or self.background.variant_kind != "permanent":
            raise ValueError("USTemporaryOverlay.background must be a permanent ProvisionVersion")
        if not isinstance(self.temporary, ProvisionVersion) or self.temporary.variant_kind != "temporary":
            raise ValueError("USTemporaryOverlay.temporary must be a temporary ProvisionVersion")
        if not self.temporary.expires:
            raise ValueError("USTemporaryOverlay.temporary must carry an expiry cutoff")
        _require_text(self.lineage_event_id, field="USTemporaryOverlay.lineage_event_id")
        _require_text(self.rule_id, field="USTemporaryOverlay.rule_id")


@dataclass(frozen=True, slots=True)
class USOverlayMaterialization:
    """Point-in-time result of selecting a temporary overlay version."""

    address: LegalAddress
    as_of: str
    selection: USOverlaySelection
    selected_version: ProvisionVersion | None
    reverted: bool
    lineage_event_id: str
    rule_id: str
    saved_case: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.address, LegalAddress):
            raise TypeError("USOverlayMaterialization.address must be LegalAddress")
        _validate_date(self.as_of, field="USOverlayMaterialization.as_of", required=True)
        if not isinstance(self.selection, USOverlaySelection):
            raise TypeError("USOverlayMaterialization.selection must be USOverlaySelection")
        if self.selected_version is not None and not isinstance(self.selected_version, ProvisionVersion):
            raise TypeError("USOverlayMaterialization.selected_version must be ProvisionVersion or None")
        _require_text(self.lineage_event_id, field="USOverlayMaterialization.lineage_event_id")
        _require_text(self.rule_id, field="USOverlayMaterialization.rule_id")
        if type(self.reverted) is not bool or type(self.saved_case) is not bool:
            raise TypeError("USOverlayMaterialization flags must be bool")

    @property
    def replay_authorized(self) -> bool:
        return False

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "address": str(self.address),
            "as_of": self.as_of,
            "selection": self.selection.value,
            "selected_version": self.selected_version.content_hash if self.selected_version else None,
            "reverted": self.reverted,
            "saved_case": self.saved_case,
            "lineage_event_id": self.lineage_event_id,
            "rule_id": self.rule_id,
            "replay_authorized": False,
        }


def materialize_us_temporary_overlay(
    overlay: USTemporaryOverlay,
    as_of: str,
    *,
    saved_case: bool = False,
) -> USOverlayMaterialization:
    """Select background/temporary state and explicitly reconstruct expiry reversion."""

    if not isinstance(overlay, USTemporaryOverlay):
        raise TypeError("materialize_us_temporary_overlay requires USTemporaryOverlay")
    _validate_date(as_of, field="materialize_us_temporary_overlay.as_of", required=True)
    temporary = overlay.temporary
    if as_of < temporary.effective:
        selection = USOverlaySelection.BACKGROUND
        selected = overlay.background
        reverted = False
    elif as_of < temporary.expires or saved_case:
        selection = USOverlaySelection.TEMPORARY
        selected = temporary
        reverted = False
    else:
        selection = USOverlaySelection.BACKGROUND
        selected = overlay.background
        reverted = True
    if selected.content is None:
        return USOverlayMaterialization(
            address=overlay.address,
            as_of=as_of,
            selection=USOverlaySelection.WITHHELD,
            selected_version=None,
            reverted=reverted,
            lineage_event_id=overlay.lineage_event_id,
            rule_id=US_TEMPORAL_OVERLAY_UNRESOLVED_RULE_ID,
            saved_case=saved_case and not reverted,
        )
    return USOverlayMaterialization(
        address=overlay.address,
        as_of=as_of,
        selection=selection,
        selected_version=selected,
        reverted=reverted,
        lineage_event_id=overlay.lineage_event_id,
        rule_id=US_TEMPORAL_REVERSION_RULE_ID if reverted else US_TEMPORAL_OVERLAY_RULE_ID,
        saved_case=saved_case and not reverted,
    )


def build_us_sunset_overlay(
    classification: SunsetClassification,
    address: LegalAddress,
    permanent_content: IRNode,
    temporary_content: IRNode,
    lineage_event_id: str,
) -> USTemporaryOverlay:
    """Turn a proven sunset classification into a content-bearing overlay."""

    if not isinstance(classification, SunsetClassification):
        raise TypeError("build_us_sunset_overlay requires SunsetClassification")
    if classification.disposition != DISPOSITION_SUNSET_REVERSION:
        raise ValueError(
            f"{US_TEMPORAL_REVERSION_RULE_ID}: classification is not a proven sunset reversion"
        )
    if not isinstance(permanent_content, IRNode) or not isinstance(temporary_content, IRNode):
        raise TypeError("sunset overlay contents must be IRNode values")
    witness = classification.witness
    if witness.permanent_version is None or witness.temporary_version is None:
        raise ValueError(
            f"{US_TEMPORAL_REVERSION_RULE_ID}: sunset witness lacks permanent/temporary versions"
        )
    permanent = replace(
        witness.permanent_version,
        content=permanent_content,
        content_hash=irnode_content_hash(permanent_content),
    )
    temporary = replace(
        witness.temporary_version,
        content=temporary_content,
        content_hash=irnode_content_hash(temporary_content),
    )
    return USTemporaryOverlay(
        address=address,
        background=permanent,
        temporary=temporary,
        lineage_event_id=lineage_event_id,
        rule_id=US_TEMPORAL_REVERSION_RULE_ID,
    )


def build_us_sunset_overlay_contents(
    *,
    title: int,
    section: str,
    before_year: str,
    after_year: str,
    before_text: str,
    after_text: str,
) -> tuple[IRNode, IRNode]:
    """Build the typed source contents for one proven sunset overlay.

    This is a source/overlay construction seam, not PIT materialization.  The
    dry-run owns classification and selection; keeping the IR construction here
    prevents the orchestration function from becoming a second replay kernel.
    """

    permanent_content = IRNode(
        kind=IRNodeKind.SECTION,
        label=section,
        text=after_text,
        attrs={
            "title": str(title),
            "section": section,
            "source_year": after_year,
            "source_role": "usc_after",
        },
    )
    temporary_content = IRNode(
        kind=IRNodeKind.SECTION,
        label=section,
        text=before_text,
        attrs={
            "title": str(title),
            "section": section,
            "source_year": before_year,
            "source_role": "usc_before",
        },
    )
    return permanent_content, temporary_content


__all__ = [
    "US_TEMPORAL_DISPOSITION_ACCOUNT_RULE_ID",
    "US_TEMPORAL_SOURCE_MISSING_RULE_ID",
    "US_TEMPORAL_EFFECTIVE_SCHEDULED_RULE_ID",
    "US_TEMPORAL_CONDITION_PENDING_RULE_ID",
    "US_TEMPORAL_APPLICABILITY_PENDING_RULE_ID",
    "US_TEMPORAL_EXPIRY_RULE_ID",
    "US_TEMPORAL_SAVED_CASE_RULE_ID",
    "US_TEMPORAL_TEMPORARY_ACTIVE_RULE_ID",
    "US_TEMPORAL_IMMEDIATE_RULE_ID",
    "US_TEMPORAL_DISPOSITION_TOTALITY_RULE_ID",
    "US_TEMPORAL_OVERLAY_RULE_ID",
    "US_TEMPORAL_REVERSION_RULE_ID",
    "US_TEMPORAL_OVERLAY_UNRESOLVED_RULE_ID",
    "US_TEMPORAL_KEEPER_COORDINATE_RULE_ID",
    "US_TEMPORAL_KEEPER_COMMENSURABILITY_RULE_ID",
    "US_TEMPORAL_KEEPER_INCOMMENSURATE_RULE_ID",
    "US_TEMPORAL_KEEPER_MISSING_RULE_ID",
    "US_TEMPORAL_SAME_MOMENT_BLOCKED_RULE_ID",
    "US_TEMPORAL_FILTER_CONSERVATION_RULE_ID",
    "USTemporalDisposition",
    "USTemporalAccountStatus",
    "USOverlaySelection",
    "KeeperCommensurability",
    "USLegalTimeCoordinate",
    "USKeeperCoordinate",
    "USKeeperComparison",
    "compare_us_keeper_coordinates",
    "admit_us_temporal_comparison",
    "USConditionResolution",
    "USApplicabilityResolution",
    "USSavedCaseResolution",
    "USOperationTemporalRecord",
    "derive_us_temporal_disposition",
    "USTemporalAccount",
    "build_us_temporal_account",
    "USTemporalOperationAdmission",
    "build_us_temporal_operation_admission",
    "USTemporaryOverlay",
    "USOverlayMaterialization",
    "materialize_us_temporary_overlay",
    "build_us_sunset_overlay",
    "build_us_sunset_overlay_contents",
]
