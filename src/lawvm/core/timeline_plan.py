"""Incumbent prewrite decisions and one-way legacy diagnostic projections.

The private immutable incumbent plan owns the actual temporal/dependency order
consumed by the timeline writer. Legacy TimelineCompilationPlan is an explicit
observation projection; it cannot choose execution or confer checked-plan,
source, state, or mutation authority.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from typing import TYPE_CHECKING, Literal

from lawvm.contracts import WireValue
from lawvm.core.branch_authority import BranchContext, DEFAULT_ENACTED_CONTEXT
from lawvm.core.certificate_hashing import leaf_hash
from lawvm.core.ir import LegalAddress, LegalOperation, require_exact_legal_address_projection
from lawvm.substrate.canonical_json import JsonValue
from lawvm.core.timeline_identity import timeline_identity_hash

TIMELINE_PLAN_SCHEMA = "timeline_compilation_plan_observation.v1"
TIMELINE_PLAN_RULE_ID = "timeline.compilation_plan_observation.v1"
TARGET_VERSION_NEW_INSERT_INDEPENDENCE_RULE_ID = "timeline.target_version_dependency.new_insert_independent.v1"
TIMELINE_HISTORY_ORDER_POLICY_SCHEMA = "timeline.history_order_policy.internal.v1"
TIMELINE_HISTORY_ORDER_POLICY_ID = "timeline.history_order_policy.internal.v0_incumbent"
TIMELINE_PLAN_STATUSES = frozenset({"complete", "degraded", "unavailable"})
TIMELINE_PLAN_IDENTITY_CAPTURE_STATUSES = frozenset(
    {"complete", "partial", "unavailable"}
)
TIMELINE_PLAN_EXECUTION_OBSERVATION_STATUSES = frozenset(
    {"observed", "not_observed"}
)
TIMELINE_PLAN_OPERATION_DISPOSITIONS = frozenset(
    {"planned", "withheld", "excluded_authority_context"}
)
TIMELINE_PLAN_OPERATION_IDENTITY_UNAVAILABLE = (
    "TIMELINE_PLAN_OPERATION_IDENTITY_UNAVAILABLE"
)


def _require_text(value: JsonValue, name: str, *, allow_empty: bool = False) -> str:
    if type(value) is not str:
        raise TypeError(f"{name} must be a string")
    if not allow_empty and not value.strip():
        raise ValueError(f"{name} must be non-empty")
    if allow_empty and value and not value.strip():
        raise ValueError(f"{name} must be empty or non-blank")
    return value


def _timeline_history_order_policy_root(
    policy: TimelineHistoryOrderPolicy,
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
) -> str:
    return _identity_hash({"schema": policy.schema, "policy_id": policy.policy_id})


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineHistoryOrderPolicy:
    """Shared order/conflict policy identity.

    The timeline has one named policy identity, distinct from this module's
    :class:`TimelineCompilationPlan` observer, consulted by two phase-local
    evaluators: compile planning owns dependency/membership conflicts
    (``evaluate_compile_phase_order`` in ``timeline.py``), and PIT selection
    owns active-frontier conflicts (``evaluate_pit_phase_order`` in
    ``timeline_selection.py``). This carrier names the policy both evaluators
    share; it does not alter either evaluator's algorithm or outcome. A future
    policy revision can therefore be versioned explicitly instead of
    reintroducing the same order relations under unnamed defaults. It carries
    no permission, capability, or authority field.
    """

    policy_id: str = TIMELINE_HISTORY_ORDER_POLICY_ID
    schema: str = TIMELINE_HISTORY_ORDER_POLICY_SCHEMA

    def __post_init__(
        self,
        _require_text: Callable[..., str] = _require_text,
    ) -> None:
        _require_text(self.schema, "TimelineHistoryOrderPolicy.schema")
        _require_text(self.policy_id, "TimelineHistoryOrderPolicy.policy_id")
        if self.schema != TIMELINE_HISTORY_ORDER_POLICY_SCHEMA:
            raise ValueError("TimelineHistoryOrderPolicy.schema is not supported")
        if self.policy_id != TIMELINE_HISTORY_ORDER_POLICY_ID:
            raise ValueError(
                "TimelineHistoryOrderPolicy.policy_id is not a registered "
                "registered timeline order policy"
            )

    @property
    def policy_root(
        self,
        _resolve_root: Callable[[TimelineHistoryOrderPolicy], str] = (
            _timeline_history_order_policy_root
        ),
    ) -> str:
        return _resolve_root(self)


TIMELINE_PLAN_DEPENDENCY_DISPOSITIONS = frozenset(
    {"none", "admitted", "withheld", "independent_new_insert"}
)
TIMELINE_DIAGNOSTIC_CAPTURE_STATUSES = frozenset({"available", "unavailable"})
TIMELINE_DIAGNOSTIC_MATERIALIZATION_STATUSES = frozenset(
    {"materialized", "degraded_missing_scope", "degraded_timeline_issues", "unavailable"}
)

def _address_wire(address: LegalAddress | None) -> WireValue:
    if address is None:
        return None
    return {
        "path": [
            {"kind": kind, "label": label}
            for kind, label in address.path
        ],
        "ordinals": [
            {"path_index": index, "ordinal": ordinal}
            for index, ordinal in address.ordinals
        ],
        "root": address.root,
        "special": (
            address.special.value if address.special is not None else None
        ),
    }


TimelinePlanStatus = Literal["complete", "degraded", "unavailable"]
TimelinePlanIdentityCaptureStatus = Literal["complete", "partial", "unavailable"]
TimelinePlanExecutionObservationStatus = Literal["observed", "not_observed"]
TimelinePlanOperationDisposition = Literal[
    "planned", "withheld", "excluded_authority_context"
]
TimelinePlanDependencyDisposition = Literal[
    "none", "admitted", "withheld", "independent_new_insert"
]
TimelinePlanIdentityStatus = Literal[
    "resolved", "partial", "unresolved", "unavailable"
]
TIMELINE_PLAN_OPERATION_IDENTITY_SCHEMA = "lawvm.operation_identity.observation.v1"


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelinePlanOperationIdentity:
    """Evidence status for an operation's intrinsic effect/occurrence identity."""

    effect_id: str = ""
    occurrence_id: str | None = None
    identity_status: TimelinePlanIdentityStatus = "unavailable"
    residual_codes: tuple[str, ...] = ()
    identity_schema: str = TIMELINE_PLAN_OPERATION_IDENTITY_SCHEMA

    def __post_init__(
        self,
        _require_text: Callable[..., str] = _require_text,
    ) -> None:
        _require_text(self.effect_id, "TimelinePlanOperationIdentity.effect_id", allow_empty=True)
        if self.occurrence_id is not None:
            _require_text(
                self.occurrence_id,
                "TimelinePlanOperationIdentity.occurrence_id",
            )
            if not self.effect_id:
                raise ValueError(
                    "TimelinePlanOperationIdentity.occurrence_id requires effect_id"
                )
        _require_text(
            self.identity_status,
            "TimelinePlanOperationIdentity.identity_status",
        )
        if self.identity_status not in {
            "resolved",
            "partial",
            "unresolved",
            "unavailable",
        }:
            raise ValueError(
                "TimelinePlanOperationIdentity.identity_status is not supported"
            )
        status_has_effect = bool(self.effect_id)
        status_has_occurrence = self.occurrence_id is not None
        expected_shape = {
            "resolved": (True, True),
            "partial": (True, False),
            "unresolved": (False, False),
            "unavailable": (False, False),
        }[self.identity_status]
        if (status_has_effect, status_has_occurrence) != expected_shape:
            raise ValueError(
                "TimelinePlanOperationIdentity.identity_status does not match "
                "its effect/occurrence identity shape"
            )
        if type(self.residual_codes) is not tuple or any(
            type(value) is not str or not value.strip() for value in self.residual_codes
        ):
            raise TypeError(
                "TimelinePlanOperationIdentity.residual_codes must be a tuple of non-blank strings"
            )
        if tuple(sorted(set(self.residual_codes))) != self.residual_codes:
            raise ValueError(
                "TimelinePlanOperationIdentity.residual_codes must be unique and sorted"
            )
        _require_text(
            self.identity_schema,
            "TimelinePlanOperationIdentity.identity_schema",
        )
        if self.identity_schema != TIMELINE_PLAN_OPERATION_IDENTITY_SCHEMA:
            raise ValueError(
                "TimelinePlanOperationIdentity.identity_schema is not supported"
            )

    def to_wire(self) -> dict[str, WireValue]:
        return {
            "effect_id": self.effect_id,
            "occurrence_id": self.occurrence_id,
            "identity_status": self.identity_status,
            "residual_codes": list(self.residual_codes),
            "identity_schema": self.identity_schema,
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelinePlanApplicability:
    """One applicability predicate retained by the timeline owner."""

    dimension: str
    includes: tuple[str, ...]

    def __post_init__(
        self,
        _require_text: Callable[..., str] = _require_text,
    ) -> None:
        _require_text(self.dimension, "TimelinePlanApplicability.dimension")
        if type(self.includes) is not tuple or any(
            type(value) is not str or not value.strip() for value in self.includes
        ):
            raise TypeError(
                "TimelinePlanApplicability.includes must be a tuple of non-blank strings"
            )
        if tuple(sorted(self.includes)) != self.includes:
            raise ValueError(
                "TimelinePlanApplicability.includes must be canonically sorted"
            )

    def to_wire(self) -> dict[str, WireValue]:
        return {"dimension": self.dimension, "includes": list(self.includes)}


def _branch_context_wire(context: BranchContext) -> dict[str, WireValue]:
    return {
        "authority_layer": context.authority_layer,
        "legal_status": context.legal_status,
        "branch_id": context.branch_id,
        "scenario_id": context.scenario_id,
    }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelinePlanInputResidual:
    """Exact compile-input residual retained by the plan observation account."""

    code: str
    detail: str
    subject: str = ""
    blocking: bool = True

    def __post_init__(
        self,
        _require_text: Callable[..., str] = _require_text,
    ) -> None:
        _require_text(self.code, "TimelinePlanInputResidual.code")
        _require_text(self.detail, "TimelinePlanInputResidual.detail")
        _require_text(self.subject, "TimelinePlanInputResidual.subject", allow_empty=True)
        if type(self.blocking) is not bool:
            raise TypeError("TimelinePlanInputResidual.blocking must be bool")

    def to_wire(self) -> dict[str, WireValue]:
        return {
            "code": self.code,
            "detail": self.detail,
            "subject": self.subject,
            "blocking": self.blocking,
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelinePlanIssue:
    """Complete typed issue row emitted by the incumbent timeline owner."""

    kind: str
    rule_id: str
    message: str
    address: LegalAddress | None = None
    source_statute: str = ""
    witness_event_ids: tuple[str, ...] = ()
    witness_source_statutes: tuple[str, ...] = ()
    witness_execution_dates: tuple[str, ...] = ()
    blocking: bool = True

    def __post_init__(
        self,
        _require_text: Callable[..., str] = _require_text,
    ) -> None:
        _require_text(self.kind, "TimelinePlanIssue.kind")
        _require_text(self.rule_id, "TimelinePlanIssue.rule_id")
        _require_text(self.message, "TimelinePlanIssue.message")
        if self.address is not None and type(self.address) is not LegalAddress:
            raise TypeError("TimelinePlanIssue.address must be LegalAddress or None")
        _require_text(self.source_statute, "TimelinePlanIssue.source_statute", allow_empty=True)
        for name, values in (
            ("witness_event_ids", self.witness_event_ids),
            ("witness_source_statutes", self.witness_source_statutes),
            ("witness_execution_dates", self.witness_execution_dates),
        ):
            if type(values) is not tuple or any(
                type(value) is not str or not value.strip() for value in values
            ):
                raise TypeError(f"TimelinePlanIssue.{name} must be a tuple of non-blank strings")
            expected_values = (
                tuple(sorted(values))
                if name == "witness_event_ids"
                else tuple(sorted(set(values)))
            )
            if expected_values != values:
                raise ValueError(
                    f"TimelinePlanIssue.{name} must be canonically sorted"
                )
        if type(self.blocking) is not bool:
            raise TypeError("TimelinePlanIssue.blocking must be bool")

    def to_wire(
        self,
        _address_wire: Callable[[LegalAddress | None], WireValue] = _address_wire,
    ) -> dict[str, WireValue]:
        return {
            "kind": self.kind,
            "rule_id": self.rule_id,
            "message": self.message,
            "address": _address_wire(self.address),
            "source_statute": self.source_statute,
            "witness_event_ids": list(self.witness_event_ids),
            "witness_source_statutes": list(self.witness_source_statutes),
            "witness_execution_dates": list(self.witness_execution_dates),
            "blocking": self.blocking,
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelinePlanOperationRef:
    """Planner coordinate plus separately reported identity evidence.

    ``operation_id`` and ``sequence`` are incumbent-owner coordinates.  They
    are retained for joining the observation back to the live planner, but are
    not claimed as intrinsic history identity.  The nested identity carrier
    reports the independently computed effect/occurrence status when available.
    ``occurrence_index`` disambiguates repeated operation objects or duplicate
    producer coordinates; it is an accounting coordinate, not semantic identity.
    """

    source_statute: str
    operation_id: str
    sequence: int
    target: LegalAddress
    occurrence_index: int
    identity: TimelinePlanOperationIdentity = field(
        default_factory=TimelinePlanOperationIdentity
    )

    def __post_init__(
        self,
        _identity_type: type[TimelinePlanOperationIdentity] = (
            TimelinePlanOperationIdentity
        ),
        _require_text: Callable[..., str] = _require_text,
    ) -> None:
        _require_text(self.source_statute, "TimelinePlanOperationRef.source_statute", allow_empty=True)
        _require_text(
            self.operation_id,
            "TimelinePlanOperationRef.operation_id",
            allow_empty=True,
        )
        if type(self.sequence) is not int or self.sequence < 0:
            raise ValueError("TimelinePlanOperationRef.sequence must be a non-negative int")
        if type(self.target) is not LegalAddress:
            raise TypeError("TimelinePlanOperationRef.target must be LegalAddress")
        if type(self.occurrence_index) is not int or self.occurrence_index < 0:
            raise ValueError(
                "TimelinePlanOperationRef.occurrence_index must be a non-negative int"
            )
        if type(self.identity) is not _identity_type:
            raise TypeError(
                "TimelinePlanOperationRef.identity must be TimelinePlanOperationIdentity"
            )
        if (
            not self.operation_id
            and self.identity.identity_status == "unavailable"
            and TIMELINE_PLAN_OPERATION_IDENTITY_UNAVAILABLE
            not in self.identity.residual_codes
        ):
            raise ValueError(
                "an unavailable blank-id TimelinePlanOperationRef must carry "
                "the explicit unavailable residual"
            )

    def to_wire(
        self,
        _address_wire: Callable[[LegalAddress | None], WireValue] = _address_wire,
        _identity_wire: Callable[
            [TimelinePlanOperationIdentity], dict[str, WireValue]
        ] = TimelinePlanOperationIdentity.to_wire,
    ) -> dict[str, WireValue]:
        return {
            "source_statute": self.source_statute,
            "operation_id": self.operation_id,
            "sequence": self.sequence,
            "target": _address_wire(self.target),
            "occurrence_index": self.occurrence_index,
            "identity": _identity_wire(self.identity),
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelinePlanOperation:
    """One input operation and the incumbent planner's disposition."""

    reference: TimelinePlanOperationRef
    action: str
    effective: str
    disposition: TimelinePlanOperationDisposition
    selected_event_ids: tuple[str, ...] = ()
    claimed_event_ids: tuple[str, ...] = ()
    invalid_event_ids: tuple[str, ...] = ()
    applicability: tuple[TimelinePlanApplicability, ...] = ()
    unsupported_applicability_dimensions: tuple[str, ...] = ()
    authority_context: BranchContext = DEFAULT_ENACTED_CONTEXT

    def __post_init__(
        self,
        _require_text: Callable[..., str] = _require_text,
    ) -> None:
        if type(self.reference) is not TimelinePlanOperationRef:
            raise TypeError("TimelinePlanOperation.reference must be TimelinePlanOperationRef")
        _require_text(self.action, "TimelinePlanOperation.action")
        _require_text(self.effective, "TimelinePlanOperation.effective", allow_empty=True)
        _require_text(self.disposition, "TimelinePlanOperation.disposition")
        if self.disposition not in TIMELINE_PLAN_OPERATION_DISPOSITIONS:
            raise ValueError("TimelinePlanOperation.disposition is not supported")
        for name, values in (
            ("selected_event_ids", self.selected_event_ids),
            ("claimed_event_ids", self.claimed_event_ids),
            ("invalid_event_ids", self.invalid_event_ids),
        ):
            if type(values) is not tuple or any(type(value) is not str for value in values):
                raise TypeError(f"TimelinePlanOperation.{name} must be a tuple of strings")
            if tuple(sorted(values)) != values:
                raise ValueError(f"TimelinePlanOperation.{name} must be canonically sorted")
        if type(self.applicability) is not tuple or any(
            type(value) is not TimelinePlanApplicability for value in self.applicability
        ):
            raise TypeError(
                "TimelinePlanOperation.applicability must contain exact applicability carriers"
            )
        if tuple(
            sorted(self.applicability, key=lambda value: (value.dimension, value.includes))
        ) != self.applicability:
            raise ValueError("TimelinePlanOperation.applicability must be canonically sorted")
        if type(self.unsupported_applicability_dimensions) is not tuple or any(
            type(value) is not str or not value.strip()
            for value in self.unsupported_applicability_dimensions
        ):
            raise TypeError(
                "TimelinePlanOperation.unsupported_applicability_dimensions must be a tuple of non-blank strings"
            )
        if tuple(sorted(set(self.unsupported_applicability_dimensions))) != (
            self.unsupported_applicability_dimensions
        ):
            raise ValueError(
                "TimelinePlanOperation.unsupported_applicability_dimensions must be unique and sorted"
            )
        if type(self.authority_context) is not BranchContext:
            raise TypeError("TimelinePlanOperation.authority_context must be BranchContext")

    def to_wire(
        self,
        _reference_wire: Callable[..., dict[str, WireValue]] = (
            TimelinePlanOperationRef.to_wire
        ),
        _address_wire: Callable[[LegalAddress | None], WireValue] = _address_wire,
        _applicability_wire: Callable[
            [TimelinePlanApplicability], dict[str, WireValue]
        ] = TimelinePlanApplicability.to_wire,
        _branch_context_wire: Callable[
            [BranchContext], dict[str, WireValue]
        ] = _branch_context_wire,
    ) -> dict[str, WireValue]:
        return {
            "reference": _reference_wire(
                self.reference,
                _address_wire=_address_wire,
            ),
            "action": self.action,
            "effective": self.effective,
            "disposition": self.disposition,
            "selected_event_ids": list(self.selected_event_ids),
            "claimed_event_ids": list(self.claimed_event_ids),
            "invalid_event_ids": list(self.invalid_event_ids),
            "applicability": [
                _applicability_wire(value) for value in self.applicability
            ],
            "unsupported_applicability_dimensions": list(
                self.unsupported_applicability_dimensions
            ),
            "authority_context": _branch_context_wire(self.authority_context),
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelinePlanEvent:
    """One supplied temporal event and its selection/accounting status.

    ``occurrence_coordinate`` is the exact input-account occurrence
    coordinate this row reports on: the accounting index into the same typed
    ``TimelineHistoryEventOccurrencePopulation`` bound by the workspace. It
    lets binding join a plan row to its canonical event by coordinate instead
    of by ``event_id`` alone, so a plan row cannot silently drift from the
    event it claims to report on while keeping the same id.
    """

    event_id: str
    kind: str
    effective: str
    expires: str
    source_statute: str
    binding_mode: str
    selected: bool
    standalone: bool
    excluded_authority_context: bool
    occurrence_coordinate: int
    authority_context: BranchContext = DEFAULT_ENACTED_CONTEXT

    def __post_init__(
        self,
        _require_text: Callable[..., str] = _require_text,
    ) -> None:
        _require_text(self.event_id, "TimelinePlanEvent.event_id")
        _require_text(self.kind, "TimelinePlanEvent.kind")
        _require_text(self.effective, "TimelinePlanEvent.effective", allow_empty=True)
        _require_text(self.expires, "TimelinePlanEvent.expires", allow_empty=True)
        _require_text(self.source_statute, "TimelinePlanEvent.source_statute", allow_empty=True)
        _require_text(self.binding_mode, "TimelinePlanEvent.binding_mode")
        for name, value in (
            ("selected", self.selected),
            ("standalone", self.standalone),
            ("excluded_authority_context", self.excluded_authority_context),
        ):
            if type(value) is not bool:
                raise TypeError(f"TimelinePlanEvent.{name} must be bool")
        if (
            type(self.occurrence_coordinate) is not int
            or self.occurrence_coordinate < 0
        ):
            raise ValueError(
                "TimelinePlanEvent.occurrence_coordinate must be a "
                "non-negative int"
            )
        if type(self.authority_context) is not BranchContext:
            raise TypeError("TimelinePlanEvent.authority_context must be BranchContext")

    def to_wire(
        self,
        _branch_context_wire: Callable[
            [BranchContext], dict[str, WireValue]
        ] = _branch_context_wire,
    ) -> dict[str, WireValue]:
        return {
            "event_id": self.event_id,
            "kind": self.kind,
            "effective": self.effective,
            "expires": self.expires,
            "source_statute": self.source_statute,
            "binding_mode": self.binding_mode,
            "selected": self.selected,
            "standalone": self.standalone,
            "excluded_authority_context": self.excluded_authority_context,
            "occurrence_coordinate": self.occurrence_coordinate,
            "authority_context": _branch_context_wire(self.authority_context),
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelinePlanMigration:
    """One frontend-owned migration event presented to the timeline owner."""

    event_id: str
    kind: str
    from_address: LegalAddress
    to_address: LegalAddress
    effective: str
    source_statute: str

    def __post_init__(
        self,
        _require_text: Callable[..., str] = _require_text,
    ) -> None:
        _require_text(self.event_id, "TimelinePlanMigration.event_id")
        _require_text(self.kind, "TimelinePlanMigration.kind")
        if type(self.from_address) is not LegalAddress or type(self.to_address) is not LegalAddress:
            raise TypeError("TimelinePlanMigration addresses must be LegalAddress")
        _require_text(self.effective, "TimelinePlanMigration.effective", allow_empty=True)
        _require_text(self.source_statute, "TimelinePlanMigration.source_statute", allow_empty=True)

    def to_wire(
        self,
        _address_wire: Callable[[LegalAddress | None], WireValue] = _address_wire,
    ) -> dict[str, WireValue]:
        return {
            "event_id": self.event_id,
            "kind": self.kind,
            "from_address": _address_wire(self.from_address),
            "to_address": _address_wire(self.to_address),
            "effective": self.effective,
            "source_statute": self.source_statute,
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelinePlanDependency:
    """One target-version dependency decision from the incumbent planner."""

    dependent: TimelinePlanOperationRef
    disposition: TimelinePlanDependencyDisposition
    cited: tuple[TimelinePlanOperationRef, ...] = ()
    source_statute: str = ""
    target: LegalAddress | None = None
    effective: str = ""
    rule_id: str = ""

    def __post_init__(
        self,
        _require_text: Callable[..., str] = _require_text,
    ) -> None:
        if type(self.dependent) is not TimelinePlanOperationRef:
            raise TypeError("TimelinePlanDependency.dependent must be TimelinePlanOperationRef")
        _require_text(self.disposition, "TimelinePlanDependency.disposition")
        if self.disposition not in TIMELINE_PLAN_DEPENDENCY_DISPOSITIONS:
            raise ValueError("TimelinePlanDependency.disposition is not supported")
        if type(self.cited) is not tuple or any(
            type(reference) is not TimelinePlanOperationRef for reference in self.cited
        ):
            raise TypeError("TimelinePlanDependency.cited must contain exact operation references")
        if tuple(sorted(self.cited, key=lambda reference: (
            reference.source_statute,
            reference.operation_id,
            reference.sequence,
            reference.occurrence_index,
            str(reference.target),
        ))) != self.cited:
            raise ValueError("TimelinePlanDependency.cited must be canonically sorted")
        _require_text(self.source_statute, "TimelinePlanDependency.source_statute", allow_empty=True)
        if self.target is not None and type(self.target) is not LegalAddress:
            raise TypeError("TimelinePlanDependency.target must be LegalAddress or None")
        _require_text(self.effective, "TimelinePlanDependency.effective", allow_empty=True)
        _require_text(self.rule_id, "TimelinePlanDependency.rule_id", allow_empty=True)

    def to_wire(
        self,
        _reference_wire: Callable[..., dict[str, WireValue]] = (
            TimelinePlanOperationRef.to_wire
        ),
        _address_wire: Callable[[LegalAddress | None], WireValue] = _address_wire,
    ) -> dict[str, WireValue]:
        return {
            "dependent": _reference_wire(
                self.dependent,
                _address_wire=_address_wire,
            ),
            "disposition": self.disposition,
            "cited": [
                _reference_wire(reference, _address_wire=_address_wire)
                for reference in self.cited
            ],
            "source_statute": self.source_statute,
            "target": _address_wire(self.target),
            "effective": self.effective,
            "rule_id": self.rule_id,
        }


def _timeline_compilation_plan_identity_wire(
    plan: TimelineCompilationPlan,
    _address_wire: Callable[[LegalAddress | None], WireValue] = _address_wire,
    _operation_wire: Callable[..., dict[str, WireValue]] = (
        TimelinePlanOperation.to_wire
    ),
    _event_wire: Callable[[TimelinePlanEvent], dict[str, WireValue]] = (
        TimelinePlanEvent.to_wire
    ),
    _migration_wire: Callable[..., dict[str, WireValue]] = (
        TimelinePlanMigration.to_wire
    ),
    _operation_ref_wire: Callable[..., dict[str, WireValue]] = (
        TimelinePlanOperationRef.to_wire
    ),
    _dependency_wire: Callable[..., dict[str, WireValue]] = (
        TimelinePlanDependency.to_wire
    ),
    _input_residual_wire: Callable[
        [TimelinePlanInputResidual], dict[str, WireValue]
    ] = TimelinePlanInputResidual.to_wire,
    _issue_wire: Callable[..., dict[str, WireValue]] = TimelinePlanIssue.to_wire,
) -> dict[str, WireValue]:
    return {
        "schema": plan.schema,
        "input_account_root": plan.input_account_root,
        "observation_status": plan.observation_status,
        "declared_population_status": plan.declared_population_status,
        "identity_capture_status": plan.identity_capture_status,
        "execution_observation_status": plan.execution_observation_status,
        "operations": [
            _operation_wire(operation, _address_wire=_address_wire)
            for operation in plan.operations
        ],
        "events": [_event_wire(event) for event in plan.events],
        "migrations": [
            _migration_wire(migration, _address_wire=_address_wire)
            for migration in plan.migrations
        ],
        "selected_operation_order": [
            _operation_ref_wire(reference, _address_wire=_address_wire)
            for reference in plan.selected_operation_order
        ],
        "standalone_event_ids": list(plan.standalone_event_ids),
        "dependencies": [
            _dependency_wire(
                dependency,
                _operation_ref_wire,
                _address_wire,
            )
            for dependency in plan.dependencies
        ],
        "issue_kinds": list(plan.issue_kinds),
        "issue_count": plan.issue_count,
        "input_residuals": [
            _input_residual_wire(residual) for residual in plan.input_residuals
        ],
        "issues": [
            _issue_wire(issue, _address_wire=_address_wire)
            for issue in plan.issues
        ],
        "replay_authorized": plan.replay_authorized,
    }


def _timeline_compilation_plan_observation_root(
    plan: TimelineCompilationPlan,
    _identity_wire: Callable[[TimelineCompilationPlan], dict[str, WireValue]] = (
        _timeline_compilation_plan_identity_wire
    ),
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
) -> str:
    return _identity_hash(_identity_wire(plan))


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineCompilationPlan:
    """One-way observation of the owned incumbent prewrite decision.

    The field names deliberately distinguish observation status, declared
    input-population totality, identity-capture availability, and whether the
    incumbent execution was actually observed.  This carrier is not a future
    pre-execution plan or a replay authority.  ``observation_status="complete"``
    means only that this bounded observer account was constructed without a
    blocking observer residual; it does not claim execution completeness or
    legal correctness.  The historical ``Plan`` class/schema name is retained
    only as a private transitional diagnostic surface.
    """

    input_account_root: str
    observation_status: TimelinePlanStatus
    declared_population_status: TimelinePlanStatus
    identity_capture_status: TimelinePlanIdentityCaptureStatus
    execution_observation_status: TimelinePlanExecutionObservationStatus
    operations: tuple[TimelinePlanOperation, ...]
    events: tuple[TimelinePlanEvent, ...]
    migrations: tuple[TimelinePlanMigration, ...]
    selected_operation_order: tuple[TimelinePlanOperationRef, ...]
    standalone_event_ids: tuple[str, ...]
    dependencies: tuple[TimelinePlanDependency, ...]
    issue_kinds: tuple[str, ...] = ()
    issue_count: int = 0
    input_residuals: tuple[TimelinePlanInputResidual, ...] = ()
    issues: tuple[TimelinePlanIssue, ...] = ()
    schema: str = TIMELINE_PLAN_SCHEMA
    replay_authorized: bool = False

    def __post_init__(
        self,
        _require_text: Callable[..., str] = _require_text,
    ) -> None:
        _require_text(
            self.input_account_root,
            "TimelineCompilationPlan.input_account_root",
            allow_empty=True,
        )
        if (
            self.input_account_root
            and not self.input_account_root.startswith("sha256:")
        ):
            raise ValueError("TimelineCompilationPlan.input_account_root must be sha256-rooted")
        if not self.input_account_root and self.declared_population_status != "unavailable":
            raise ValueError(
                "TimelineCompilationPlan.input_account_root may be empty only "
                "for an unavailable declared population"
            )
        for name, value in (
            ("observation_status", self.observation_status),
            ("declared_population_status", self.declared_population_status),
            ("identity_capture_status", self.identity_capture_status),
            ("execution_observation_status", self.execution_observation_status),
            ("schema", self.schema),
        ):
            _require_text(value, f"TimelineCompilationPlan.{name}")
        if self.observation_status not in TIMELINE_PLAN_STATUSES:
            raise ValueError("TimelineCompilationPlan.observation_status is not supported")
        if self.declared_population_status not in TIMELINE_PLAN_STATUSES:
            raise ValueError(
                "TimelineCompilationPlan.declared_population_status is not supported"
            )
        if self.identity_capture_status not in TIMELINE_PLAN_IDENTITY_CAPTURE_STATUSES:
            raise ValueError(
                "TimelineCompilationPlan.identity_capture_status is not supported"
            )
        if self.execution_observation_status not in TIMELINE_PLAN_EXECUTION_OBSERVATION_STATUSES:
            raise ValueError(
                "TimelineCompilationPlan.execution_observation_status is not supported"
            )
        if self.schema != TIMELINE_PLAN_SCHEMA:
            raise ValueError("TimelineCompilationPlan.schema is not supported")
        for name, values, value_type in (
            ("operations", self.operations, TimelinePlanOperation),
            ("events", self.events, TimelinePlanEvent),
            ("migrations", self.migrations, TimelinePlanMigration),
            ("selected_operation_order", self.selected_operation_order, TimelinePlanOperationRef),
            ("dependencies", self.dependencies, TimelinePlanDependency),
        ):
            if type(values) is not tuple or any(type(value) is not value_type for value in values):
                raise TypeError(f"TimelineCompilationPlan.{name} contains an unexpected carrier")
        operation_occurrence_indices = tuple(
            operation.reference.occurrence_index for operation in self.operations
        )
        if len(operation_occurrence_indices) != len(set(operation_occurrence_indices)):
            raise ValueError(
                "TimelineCompilationPlan.operations must retain one row per "
                "input occurrence coordinate"
            )
        event_occurrence_coordinates = tuple(
            event.occurrence_coordinate for event in self.events
        )
        if len(event_occurrence_coordinates) != len(set(event_occurrence_coordinates)):
            raise ValueError(
                "TimelineCompilationPlan.events must retain one row per "
                "input occurrence coordinate"
            )
        if set(event_occurrence_coordinates) != set(range(len(self.events))):
            # Uniqueness alone lets a complete plan carry an out-of-population
            # coordinate (e.g. its sole row claims
            # coordinate 99 while it declares exactly one event) while a
            # real coordinate silently has no row at all. Every declared
            # event row must own exactly one coordinate in the dense
            # population range this plan itself declares -- total
            # coordinate-set equality, not per-row uniqueness.
            raise ValueError(
                "TimelineCompilationPlan.events occurrence coordinates must "
                "form the exact dense population range 0..len(events)-1 "
                "with no out-of-population or missing coordinate"
            )
        for name, values, value_type in (
            ("input_residuals", self.input_residuals, TimelinePlanInputResidual),
            ("issues", self.issues, TimelinePlanIssue),
        ):
            if type(values) is not tuple or any(type(value) is not value_type for value in values):
                raise TypeError(f"TimelineCompilationPlan.{name} contains an unexpected carrier")
        if type(self.standalone_event_ids) is not tuple or any(
            type(value) is not str for value in self.standalone_event_ids
        ):
            raise TypeError("TimelineCompilationPlan.standalone_event_ids must be a tuple of strings")
        if tuple(sorted(self.standalone_event_ids)) != self.standalone_event_ids:
            raise ValueError("TimelineCompilationPlan.standalone_event_ids must be canonically sorted")
        if type(self.issue_kinds) is not tuple or any(type(value) is not str for value in self.issue_kinds):
            raise TypeError("TimelineCompilationPlan.issue_kinds must be a tuple of strings")
        if tuple(sorted(self.issue_kinds)) != self.issue_kinds:
            raise ValueError("TimelineCompilationPlan.issue_kinds must be canonically sorted")
        if type(self.issue_count) is not int or self.issue_count < 0:
            raise ValueError("TimelineCompilationPlan.issue_count must be a non-negative int")
        if tuple(
            sorted(
                self.input_residuals,
                key=lambda residual: (
                    residual.code,
                    residual.subject,
                    residual.detail,
                    residual.blocking,
                ),
            )
        ) != self.input_residuals:
            raise ValueError("TimelineCompilationPlan.input_residuals must be canonically sorted")
        if tuple(
            sorted(
                self.issues,
                key=lambda issue: (
                    issue.rule_id,
                    issue.kind,
                    issue.source_statute,
                    str(issue.address),
                    issue.message,
                    issue.blocking,
                ),
            )
        ) != self.issues:
            raise ValueError("TimelineCompilationPlan.issues must be canonically sorted")
        if self.issue_count != len(self.issues):
            raise ValueError(
                "TimelineCompilationPlan.issue_count must equal the complete issue population"
            )
        if type(self.replay_authorized) is not bool or self.replay_authorized:
            raise ValueError("TimelineCompilationPlan.replay_authorized is fixed false")

    def _identity_wire(
        self,
        _project_identity: Callable[
            [TimelineCompilationPlan], dict[str, WireValue]
        ] = _timeline_compilation_plan_identity_wire,
    ) -> dict[str, WireValue]:
        return _project_identity(self)

    @property
    def observation_root(
        self,
        _resolve_root: Callable[[TimelineCompilationPlan], str] = (
            _timeline_compilation_plan_observation_root
        ),
    ) -> str:
        return _resolve_root(self)

    def to_wire(
        self,
        _project_identity: Callable[
            [TimelineCompilationPlan], dict[str, WireValue]
        ] = _timeline_compilation_plan_identity_wire,
        _resolve_root: Callable[[TimelineCompilationPlan], str] = (
            _timeline_compilation_plan_observation_root
        ),
        _rule_id: str = TIMELINE_PLAN_RULE_ID,
    ) -> dict[str, WireValue]:
        body = _project_identity(self)
        body["rule_id"] = _rule_id
        body["observation_root"] = _resolve_root(self)
        return body


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineDiagnosticExplanation:
    """Typed diagnose-phase projection of compile-input and plan observations.

    This carrier is deliberately a report, not a replay input.  Empty or
    partial capture is explicit: a diagnostic call cannot turn missing sinks
    into a complete timeline account.
    """

    diagnostic_status: TimelinePlanStatus
    capture_status: Literal["available", "unavailable"]
    capture_code: str
    input_account_root: str = ""
    input_account_complete: bool = False
    plan: TimelineCompilationPlan | None = None
    compilation_issue_rule_ids: tuple[str, ...] = ()
    materialization_status: Literal[
        "materialized", "degraded_missing_scope", "degraded_timeline_issues", "unavailable"
    ] = "unavailable"
    materialization_issue_rule_ids: tuple[str, ...] = ()
    materialization_as_of: str = ""
    materialization_query_type: Literal["governing", "in_force"] = "governing"
    planner_profile_id: str = "core.timeline.diagnostic.default.v1"
    materialization_profile_id: str = "core.pit.diagnostic.far_future.governing.v1"
    label_policy_capture: Literal["captured", "not_captured", "unavailable"] = "not_captured"
    production_equivalence: Literal["exact", "not_claimed", "unavailable"] = "not_claimed"
    replay_authorized: bool = False

    def __post_init__(
        self,
        _require_text: Callable[..., str] = _require_text,
    ) -> None:
        if self.diagnostic_status not in TIMELINE_PLAN_STATUSES:
            raise ValueError("TimelineDiagnosticExplanation.diagnostic_status is not supported")
        if self.capture_status not in TIMELINE_DIAGNOSTIC_CAPTURE_STATUSES:
            raise ValueError("TimelineDiagnosticExplanation.capture_status is not supported")
        _require_text(self.capture_code, "TimelineDiagnosticExplanation.capture_code")
        if self.capture_status == "available" and not self.input_account_root.startswith("sha256:"):
            raise ValueError(
                "TimelineDiagnosticExplanation.input_account_root must be sha256-rooted "
                "when capture is available"
            )
        if type(self.input_account_complete) is not bool:
            raise TypeError("TimelineDiagnosticExplanation.input_account_complete must be bool")
        if self.plan is not None and type(self.plan) is not TimelineCompilationPlan:
            raise TypeError("TimelineDiagnosticExplanation.plan must be TimelineCompilationPlan or None")
        for name, values in (
            ("compilation_issue_rule_ids", self.compilation_issue_rule_ids),
            ("materialization_issue_rule_ids", self.materialization_issue_rule_ids),
        ):
            if type(values) is not tuple or any(type(value) is not str for value in values):
                raise TypeError(f"TimelineDiagnosticExplanation.{name} must be a tuple of strings")
            if tuple(sorted(values)) != values:
                raise ValueError(f"TimelineDiagnosticExplanation.{name} must be canonically sorted")
        if self.materialization_status not in TIMELINE_DIAGNOSTIC_MATERIALIZATION_STATUSES:
            raise ValueError("TimelineDiagnosticExplanation.materialization_status is not supported")
        _require_text(
            self.materialization_as_of,
            "TimelineDiagnosticExplanation.materialization_as_of",
            allow_empty=True,
        )
        if self.materialization_query_type not in {"governing", "in_force"}:
            raise ValueError("TimelineDiagnosticExplanation.materialization_query_type is not supported")
        _require_text(
            self.planner_profile_id,
            "TimelineDiagnosticExplanation.planner_profile_id",
        )
        _require_text(
            self.materialization_profile_id,
            "TimelineDiagnosticExplanation.materialization_profile_id",
        )
        if self.label_policy_capture not in {"captured", "not_captured", "unavailable"}:
            raise ValueError("TimelineDiagnosticExplanation.label_policy_capture is not supported")
        if self.production_equivalence not in {"exact", "not_claimed", "unavailable"}:
            raise ValueError("TimelineDiagnosticExplanation.production_equivalence is not supported")
        if type(self.replay_authorized) is not bool or self.replay_authorized:
            raise ValueError("TimelineDiagnosticExplanation.replay_authorized is fixed false")

    def to_wire(
        self,
        _plan_wire: Callable[
            [TimelineCompilationPlan], dict[str, WireValue]
        ] = TimelineCompilationPlan.to_wire,
    ) -> dict[str, WireValue]:
        return {
            "rule_id": "timeline.diagnose_phase_explanation.v1",
            "diagnostic_status": self.diagnostic_status,
            "capture_status": self.capture_status,
            "capture_code": self.capture_code,
            "input_account_root": self.input_account_root,
            "input_account_complete": self.input_account_complete,
            "plan": _plan_wire(self.plan) if self.plan is not None else None,
            "compilation_issue_rule_ids": list(self.compilation_issue_rule_ids),
            "materialization_status": self.materialization_status,
            "materialization_issue_rule_ids": list(self.materialization_issue_rule_ids),
            "materialization_as_of": self.materialization_as_of,
            "materialization_query_type": self.materialization_query_type,
            "planner_profile_id": self.planner_profile_id,
            "materialization_profile_id": self.materialization_profile_id,
            "label_policy_capture": self.label_policy_capture,
            "production_equivalence": self.production_equivalence,
            "replay_authorized": self.replay_authorized,
        }


if TYPE_CHECKING:
    from lawvm.core.timeline_temporal_events import TemporalOperationSelectionRow, TemporalStandaloneEvent
    from lawvm.core.timeline_results import TimelineIssue


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class IncumbentTargetVersionCommitment:
    """The exact cited write expected before a dependent incumbent operation."""

    address: LegalAddress
    operation_sequence: int
    payload_hash: str

    def __post_init__(self) -> None:
        require_exact_legal_address_projection(self.address)
        if type(self.operation_sequence) is not int or self.operation_sequence < 0:
            raise ValueError("incumbent producer sequence must be a non-negative exact int")
        _require_text(self.payload_hash, "IncumbentTargetVersionCommitment.payload_hash", allow_empty=True)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class IncumbentOperationPlanningInput:
    """Closed observations captured at the incumbent's existing phase cuts."""

    info: TimelinePlanOperation
    original_operation: LegalOperation
    selection_row: "TemporalOperationSelectionRow | None"  # pep649-forward-ref: temporal/occurrence/planner import cycle
    normalized_target: LegalAddress
    present_after_seed: bool


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class IncumbentOperationDecision:
    """One original input's actual temporal and dependency decision."""

    info: TimelinePlanOperation
    selection_row: "TemporalOperationSelectionRow | None"  # pep649-forward-ref: temporal/occurrence/planner import cycle
    dependency: TimelinePlanDependency
    producer_commitment: IncumbentTargetVersionCommitment | None


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class IncumbentPrewritePlan:
    """One nonportable incumbent decision; no checked programme/base claim.

    The B_COMPATIBLE qualification is parity over closed incumbent inputs.
    Other incumbent profiles keep their existing compatibility semantics. This
    value is not EffectiveTimePlanProduced, admission or legal-state closure.
    """

    input_account_root: str
    operation_members: tuple[IncumbentOperationDecision, ...]
    events: tuple[TimelinePlanEvent, ...]
    selected_operation_order: tuple[TimelinePlanOperationRef, ...]
    standalone_events: tuple["TemporalStandaloneEvent", ...]
    issues: tuple["TimelineIssue", ...]

    def _require_atomic_shape(self) -> None:
        """Compose existing atom owners before this graph is compared/indexed."""
        from lawvm.core.timeline_temporal_events import TemporalOpOverrides, TemporalOperationSelectionRow, TemporalStandaloneEvent
        from lawvm.core.timeline_results import TimelineIssue

        def require_context(context: BranchContext) -> None:
            if type(context) is not BranchContext:
                raise TypeError("incumbent branch requires its exact owning carrier")
            for value in (context.authority_layer, context.legal_status, context.branch_id, context.scenario_id):
                _require_text(value, "incumbent branch field", allow_empty=True)
            BranchContext.__post_init__(context)

        def require_reference(reference: TimelinePlanOperationRef) -> None:
            if type(reference) is not TimelinePlanOperationRef:
                raise TypeError("incumbent references require the exact owning carrier")
            TimelinePlanOperationRef.__post_init__(reference)
            TimelinePlanOperationIdentity.__post_init__(reference.identity)
            require_exact_legal_address_projection(reference.target)

        _require_text(self.input_account_root, "IncumbentPrewritePlan.input_account_root")
        if not self.input_account_root.startswith("sha256:"):
            raise ValueError("incumbent plan must bind its original input account")
        if type(self.operation_members) is not tuple or any(type(row) is not IncumbentOperationDecision for row in self.operation_members):
            raise TypeError("incumbent plan requires exact operation decisions")
        for member in self.operation_members:
            if type(member.info) is not TimelinePlanOperation or type(member.dependency) is not TimelinePlanDependency:
                raise TypeError("incumbent operation requires its owned facts and dependency")
            require_reference(member.info.reference)
            if type(member.info.applicability) is not tuple or any(type(value) is not TimelinePlanApplicability for value in member.info.applicability):
                raise TypeError("incumbent applicability requires its exact owning atoms")
            for value in member.info.applicability:
                TimelinePlanApplicability.__post_init__(value)
            require_context(member.info.authority_context)
            TimelinePlanOperation.__post_init__(member.info)
            require_reference(member.dependency.dependent)
            if type(member.dependency.cited) is not tuple:
                raise TypeError("incumbent cited references require an exact tuple")
            for reference in member.dependency.cited:
                require_reference(reference)
            TimelinePlanDependency.__post_init__(member.dependency)
            if member.dependency.target is not None:
                require_exact_legal_address_projection(member.dependency.target)
            if member.selection_row is not None:
                if type(member.selection_row) is not TemporalOperationSelectionRow or type(member.selection_row.resolution) is not TemporalOpOverrides:
                    raise TypeError("incumbent operation requires the admitted temporal row")
                _require_text(member.selection_row.resolution.effective, "incumbent admitted effective", allow_empty=True)
            if member.producer_commitment is not None:
                if type(member.producer_commitment) is not IncumbentTargetVersionCommitment:
                    raise TypeError("incumbent dependency requires its exact producer commitment")
                IncumbentTargetVersionCommitment.__post_init__(member.producer_commitment)
        if type(self.selected_operation_order) is not tuple:
            raise TypeError("incumbent order requires exact original references")
        for reference in self.selected_operation_order:
            require_reference(reference)
        if type(self.events) is not tuple or any(type(row) is not TimelinePlanEvent for row in self.events):
            raise TypeError("incumbent events require exact original rows")
        for event in self.events:
            TimelinePlanEvent.__post_init__(event)
            require_context(event.authority_context)
        if type(self.issues) is not tuple or any(type(issue) is not TimelineIssue for issue in self.issues):
            raise TypeError("incumbent plan issues require exact owned issue rows")
        if type(self.standalone_events) is not tuple or any(type(row) is not TemporalStandaloneEvent for row in self.standalone_events):
            raise TypeError("incumbent standalone schedule requires exact temporal rows")
        for row in self.standalone_events:
            _require_text(row.execution_date, "incumbent standalone execution_date", allow_empty=True)
            _require_text(row.event_id, "incumbent standalone event_id")

    def __post_init__(self) -> None:
        IncumbentPrewritePlan._require_atomic_shape(self)
        coordinates = tuple(row.info.reference.occurrence_index for row in self.operation_members)
        if coordinates != tuple(range(len(coordinates))):
            raise ValueError("incumbent plan must retain every original operation coordinate exactly once")
        for member in self.operation_members:
            if (member.info.disposition == "excluded_authority_context") != (member.selection_row is None):
                raise ValueError("incumbent authority exclusion disagrees with admitted temporal membership")
            if member.selection_row is not None and member.info.effective != member.selection_row.resolution.effective:
                raise ValueError("incumbent member changed the admitted temporal resolution")
            if member.dependency.dependent is not member.info.reference:
                raise ValueError("incumbent dependency changed its exact original reference")
        planned = {row.info.reference.occurrence_index for row in self.operation_members if row.info.disposition == "planned"}
        ordered = tuple(ref.occurrence_index for ref in self.selected_operation_order)
        if len(ordered) != len(planned) or set(ordered) != planned:
            raise ValueError("incumbent order must consume each planned operation exactly once")
        for ref in self.selected_operation_order:
            if ref is not self.operation_members[ref.occurrence_index].info.reference:
                raise ValueError("incumbent order changed its original member reference")
        positions = {ref.occurrence_index: position for position, ref in enumerate(self.selected_operation_order)}
        source_order: dict[tuple[str, str], list[TimelinePlanOperationRef]] = {}
        for ref in self.selected_operation_order:
            if ref.source_statute:
                source_order.setdefault((ref.source_statute, self.operation_members[ref.occurrence_index].info.effective), []).append(ref)
        for refs in source_order.values():
            if refs != sorted(refs, key=lambda ref: (ref.sequence, ref.occurrence_index)):
                raise ValueError("incumbent order contradicts declared source sequence")
        for member in self.operation_members:
            if member.info.disposition != "planned" or member.dependency.disposition != "admitted":
                continue
            if not member.dependency.cited or any(
                cited.occurrence_index not in positions
                or positions[cited.occurrence_index] >= positions[member.info.reference.occurrence_index]
                for cited in member.dependency.cited
            ):
                raise ValueError("incumbent order does not land its cited producers first")
        if tuple(row.occurrence_coordinate for row in self.events) != tuple(range(len(self.events))):
            raise ValueError("incumbent plan must retain every original event coordinate")

    def require_original_population(
        self, inputs: tuple[IncumbentOperationPlanningInput, ...], events: tuple[TimelinePlanEvent, ...],
        *, input_account_root: str,
    ) -> None:
        """Bind one private result to the exact computation's original operands."""
        IncumbentPrewritePlan.__post_init__(self)
        if self.input_account_root != input_account_root or len(inputs) != len(self.operation_members) or self.events is not events:
            raise ValueError("incumbent plan changed its original input population")
        for expected, actual in zip(inputs, self.operation_members, strict=True):
            if (actual.info.reference is not expected.info.reference
                or actual.selection_row is not expected.selection_row):
                raise ValueError("incumbent plan changed an original input member")

    @property
    def operations(self) -> tuple[TimelinePlanOperation, ...]:
        """Existing atomic member facts; not a legacy observer reconstruction."""
        return tuple(member.info for member in self.operation_members)

    @property
    def dependencies(self) -> tuple[TimelinePlanDependency, ...]:
        return tuple(member.dependency for member in self.operation_members)

    @property
    def standalone_event_ids(self) -> tuple[str, ...]:
        return tuple(sorted(row.event_id for row in self.standalone_events))


def compute_incumbent_prewrite_plan(
    *, input_account_root: str,
    inputs: tuple[IncumbentOperationPlanningInput, ...],
    events: tuple[TimelinePlanEvent, ...],
    standalone_events: tuple["TemporalStandaloneEvent", ...],
    normalized_addresses: Mapping[LegalAddress, LegalAddress],
) -> IncumbentPrewritePlan:
    """Run the incumbent dependency policy on frozen current-cut facts only."""
    from dataclasses import replace
    from lawvm.core.ir_helpers import irnode_content_hash
    from lawvm.core.semantic_types import StructuralAction
    from lawvm.core.timeline_results import TimelineIssue, TimelineIssueKind
    from lawvm.core.timeline import evaluate_compile_phase_order

    facts_by_coordinate = {fact.info.reference.occurrence_index: fact for fact in inputs}
    admitted_rows = tuple(fact.selection_row for fact in inputs if fact.selection_row is not None)
    facts_by_row = {id(fact.selection_row): fact for fact in inputs if fact.selection_row is not None}
    issues: list[TimelineIssue] = []
    issue_sink = issues

    def _ops_occurrence_index_for(row: TemporalOperationSelectionRow) -> int:
        fact = facts_by_row[id(row)]
        if fact.selection_row is not row:
            raise ValueError("incumbent row lost its exact original occurrence")
        return fact.info.reference.occurrence_index

    def _plan_ref(operation: LegalOperation, *, occurrence_index: int) -> TimelinePlanOperationRef:
        fact = facts_by_coordinate[occurrence_index]
        if fact.selection_row is None or fact.selection_row.operation is not operation:
            raise ValueError("incumbent dependency changed its exact original input")
        return fact.info.reference

    def _norm_addr(address: LegalAddress) -> LegalAddress:
        return normalized_addresses[address]

    def _dependency_region_contains(region: LegalAddress, candidate: LegalAddress) -> bool:
        return (region.root == candidate.root
                and all(candidate.ordinal_at(index) == region.ordinal_at(index) for index in range(len(region.path)))
                and candidate.has_prefix(region))

    present_after_seed = frozenset(fact.normalized_target for fact in inputs if fact.present_after_seed)

    def _has_timeline(address: LegalAddress) -> bool:
        return address in present_after_seed

    def _new_insert_target_version_dependency_is_independent(operation: LegalOperation) -> bool:
        return operation.action is StructuralAction.INSERT and operation.payload is not None and _norm_addr(operation.target) not in present_after_seed

    def _record_timeline_issue(issue_sink: list[TimelineIssue], *, kind: TimelineIssueKind,
                               message: str, address: LegalAddress | None = None,
                               source_statute: str = "") -> None:
        issue_sink.append(TimelineIssue(kind=kind, message=message, address=address, source_statute=source_statute))

    rows_by_effective: dict[str, list[TemporalOperationSelectionRow]] = {}
    for row in admitted_rows:
        rows_by_effective.setdefault(row.resolution.effective, []).append(row)
    dependency_source_rows: dict[str, list[TemporalOperationSelectionRow]] = {}
    for row in admitted_rows:
        source = row.operation.source
        source_id = source.statute_id if source is not None else ""
        if source_id:
            dependency_source_rows.setdefault(source_id, []).append(row)
    same_moment_producer_commitments: dict[
        int,
        IncumbentTargetVersionCommitment,
    ] = {}
    independent_new_insert_dependencies: set[int] = set()
    dependency_cited_refs: dict[
        TimelinePlanOperationRef,
        tuple[TimelinePlanOperationRef, ...],
    ] = {}
    dependency_withheld_refs: set[TimelinePlanOperationRef] = set()
    sorted_operation_rows: list[TemporalOperationSelectionRow] = []
    for row_effective in sorted(rows_by_effective):
        same_moment_rows = rows_by_effective[row_effective]
        outgoing: dict[int, set[int]] = {
            index: set() for index in range(len(same_moment_rows))
        }
        dependency_outgoing: dict[int, set[int]] = {
            index: set() for index in range(len(same_moment_rows))
        }
        indegree = [0] * len(same_moment_rows)
        indexes_by_source: dict[str, list[int]] = {}
        for index, row in enumerate(same_moment_rows):
            source = row.operation.source
            source_id = source.statute_id if source is not None else ""
            if source_id:
                indexes_by_source.setdefault(source_id, []).append(index)
        for source_indexes in indexes_by_source.values():
            ordered_source_indexes = sorted(
                source_indexes,
                key=lambda index: (
                    same_moment_rows[index].operation.sequence,
                    index,
                ),
            )
            for prior, later in zip(
                ordered_source_indexes[:-1],
                ordered_source_indexes[1:],
                strict=True,
            ):
                outgoing[prior].add(later)
                indegree[later] += 1
        withheld_indexes: set[int] = set()
        for dependent_index, row in enumerate(same_moment_rows):
            dependency = row.operation.target_version_dependency
            if dependency is None:
                continue
            dependent_source = row.operation.source
            dependent_source_id = (
                dependent_source.statute_id
                if dependent_source is not None
                else ""
            )
            if dependency.source_statute_id == dependent_source_id:
                _record_timeline_issue(
                    issue_sink,
                    kind="same_moment_target_version_dependency_missing",
                    message=(
                        "compile_timelines: withholding target-version-dependent "
                        f"op {row.operation.op_id!r}: a source cannot prove its "
                        "own prerequisite target version"
                    ),
                    address=dependency.target,
                    source_statute=dependent_source_id,
                )
                withheld_indexes.add(dependent_index)
                continue
            dependent_paths_bound = all(
                _dependency_region_contains(dependency.target, address)
                for address in row.touched_addresses
            )
            normalized_dependency_target = _norm_addr(dependency.target)
            normalized_dependent_touches = tuple(
                _norm_addr(address) for address in row.touched_addresses
            )
            cited_region_rows = tuple(
                cited_row
                for cited_row in (
                    dependency_source_rows[dependency.source_statute_id]
                    if dependency.source_statute_id in dependency_source_rows
                    else ()
                )
                if _dependency_region_contains(
                    normalized_dependency_target,
                    _norm_addr(cited_row.operation.target),
                )
            )
            cited_rows = tuple(
                cited_row
                for cited_row in cited_region_rows
                if all(
                    _dependency_region_contains(
                        _norm_addr(cited_row.operation.target),
                        touched_address,
                    )
                    for touched_address in normalized_dependent_touches
                )
            )
            eligible_cited_rows = tuple(
                cited_row
                for cited_row in cited_rows
                if cited_row.resolution.effective <= row_effective
            )
            if not dependent_paths_bound:
                _record_timeline_issue(
                    issue_sink,
                    kind="same_moment_target_version_dependency_missing",
                    message=(
                        "compile_timelines: withholding target-version-dependent "
                        f"op {row.operation.op_id!r}: dependent touched paths "
                        "escape the declared cited target; dependency="
                        f"{dependency.source_statute_id!r} at {dependency.target}"
                    ),
                    address=row.operation.target,
                    source_statute=(
                        row.operation.source.statute_id
                        if row.operation.source is not None
                        else ""
                    ),
                )
                withheld_indexes.add(dependent_index)
                continue
            if not eligible_cited_rows:
                if (
                    cited_region_rows
                    and _new_insert_target_version_dependency_is_independent(
                        row.operation
                    )
                ):
                    independent_new_insert_dependencies.add(
                        _ops_occurrence_index_for(row)
                    )
                    _record_timeline_issue(
                        issue_sink,
                        kind=(
                            "same_moment_target_version_dependency_new_insert_independent"
                        ),
                        message=(
                            "compile_timelines: admitted a source-owned INSERT "
                            f"at new target {row.operation.target}; cited "
                            f"scope {dependency.source_statute_id!r} has "
                            "context rows but no producer for the new target, "
                            f"under {TARGET_VERSION_NEW_INSERT_INDEPENDENCE_RULE_ID!r}"
                        ),
                        address=row.operation.target,
                        source_statute=dependent_source_id,
                    )
                    continue
                _record_timeline_issue(
                    issue_sink,
                    kind="same_moment_target_version_dependency_missing",
                    message=(
                        "compile_timelines: withholding target-version-dependent "
                        f"op {row.operation.op_id!r}: no selected exact producer "
                        f"from {dependency.source_statute_id!r} exists at or "
                        f"before {row_effective}"
                    ),
                    address=dependency.target,
                    source_statute=dependent_source_id,
                )
                withheld_indexes.add(dependent_index)
                continue
            same_moment_cited_rows = tuple(
                cited_row
                for cited_row in eligible_cited_rows
                if cited_row.resolution.effective == row_effective
            )
            same_moment_cited_region_rows = tuple(
                cited_row
                for cited_row in cited_region_rows
                if cited_row.resolution.effective == row_effective
            )
            cited_occurrence_indexes = {
                _ops_occurrence_index_for(cited)
                for cited in same_moment_cited_rows
            }
            cited_indexes = tuple(
                index
                for index, candidate in enumerate(same_moment_rows)
                if _ops_occurrence_index_for(candidate) in cited_occurrence_indexes
            )
            if cited_indexes:
                dependency_cited_refs[
                    _plan_ref(
                        row.operation,
                        occurrence_index=_ops_occurrence_index_for(row),
                    )
                ] = tuple(
                    sorted(
                        (
                            _plan_ref(
                                same_moment_rows[index].operation,
                                occurrence_index=_ops_occurrence_index_for(
                                    same_moment_rows[index]
                                ),
                            )
                            for index in cited_indexes
                        ),
                        key=lambda reference: (
                            reference.source_statute,
                            reference.operation_id,
                            reference.sequence,
                            reference.occurrence_index,
                            str(reference.target),
                        ),
                    )
                )
            cited_region_occurrence_indexes = {
                _ops_occurrence_index_for(cited)
                for cited in same_moment_cited_region_rows
            }
            cited_region_indexes = tuple(
                index
                for index, candidate in enumerate(same_moment_rows)
                if _ops_occurrence_index_for(candidate)
                in cited_region_occurrence_indexes
            )
            if not cited_indexes:
                _record_timeline_issue(
                    issue_sink,
                    kind="same_moment_target_version_dependency_unsupported",
                    message=(
                        "compile_timelines: withholding target-version-dependent "
                        f"op {row.operation.op_id!r}: cited exact producer is not "
                        "at the dependent operation's effective instant"
                    ),
                    address=dependency.target,
                    source_statute=dependent_source_id,
                )
                withheld_indexes.add(dependent_index)
                continue
            overlapping_writer_indexes = tuple(
                index
                for index, candidate in enumerate(same_moment_rows)
                if any(
                    _dependency_region_contains(
                        normalized_dependency_target,
                        _norm_addr(touched_address),
                    )
                    or _dependency_region_contains(
                        _norm_addr(touched_address),
                        normalized_dependency_target,
                    )
                    for touched_address in candidate.touched_addresses
                )
            )

            competing_writer_indexes: list[int] = []
            for index in overlapping_writer_indexes:
                candidate_operation = same_moment_rows[index].operation
                candidate_source = candidate_operation.source
                is_same_dependency_member = (
                    candidate_source is not None
                    and candidate_source.statute_id == dependent_source_id
                    and candidate_operation.target_version_dependency
                    == dependency
                )
                if (
                    index not in cited_indexes
                    and index not in cited_region_indexes
                    and not is_same_dependency_member
                ):
                    competing_writer_indexes.append(index)
            competing_writers = tuple(competing_writer_indexes)
            dependency_order_evaluation = evaluate_compile_phase_order(
                cited_count=len(cited_indexes),
                competing_writer_count=len(competing_writers),
            )
            if dependency_order_evaluation.is_withheld:
                _record_timeline_issue(
                    issue_sink,
                    kind="same_moment_target_version_dependency_ambiguous",
                    message=(
                        "compile_timelines: withholding target-version-dependent "
                        f"op {row.operation.op_id!r}: expected one unique exact "
                        "same-moment producer, found "
                        f"cited={dependency_order_evaluation.cited_count} "
                        f"competing={dependency_order_evaluation.competing_writer_count}"
                    ),
                    address=dependency.target,
                    source_statute=dependent_source_id,
                )
                withheld_indexes.add(dependent_index)
                continue
            if any(
                same_moment_rows[cited_index].operation.source is None
                for cited_index in cited_indexes
            ):
                _record_timeline_issue(
                    issue_sink,
                    kind="same_moment_target_version_dependency_missing",
                    message=(
                        "compile_timelines: withholding target-version-dependent "
                        f"op {row.operation.op_id!r}: cited producer source "
                        "identity is missing"
                    ),
                    address=row.operation.target,
                    source_statute=(
                        row.operation.source.statute_id
                        if row.operation.source is not None
                        else ""
                    ),
                )
                withheld_indexes.add(dependent_index)
                continue
            for cited_index in cited_region_indexes:
                if cited_index == dependent_index:
                    continue
                if dependent_index not in outgoing[cited_index]:
                    outgoing[cited_index].add(dependent_index)
                    dependency_outgoing[cited_index].add(dependent_index)
                    indegree[dependent_index] += 1
            cited_operation = same_moment_rows[cited_indexes[0]].operation
            same_moment_producer_commitments[
                _ops_occurrence_index_for(row)
            ] = IncumbentTargetVersionCommitment(
                address=_norm_addr(cited_operation.target),
                operation_sequence=cited_operation.sequence,
                payload_hash=(
                    irnode_content_hash(cited_operation.payload)
                    if (
                        (
                            cited_operation.action
                            is StructuralAction.REPLACE
                            or (
                                cited_operation.action
                                is StructuralAction.INSERT
                                and not _has_timeline(_norm_addr(cited_operation.target))
                            )
                        )
                        and cited_operation.payload is not None
                    )
                    else ""
                ),
            )
        # Topo worklist (not a candidate population): zero-indegree indexes,
        # re-sorted by (operation.sequence, index) after each enqueue.
        open_indexes = sorted(
            (
                index
                for index, count in enumerate(indegree)
                if count == 0
            ),
            key=lambda index: (
                same_moment_rows[index].operation.sequence,
                index,
            ),
        )
        ordered_indexes: list[int] = []
        while open_indexes:
            current = open_indexes.pop(0)
            ordered_indexes.append(current)
            for dependent in sorted(outgoing[current]):
                indegree[dependent] -= 1
                if indegree[dependent] == 0:
                    open_indexes.append(dependent)
                    open_indexes.sort(
                        key=lambda index: (
                            same_moment_rows[index].operation.sequence,
                            index,
                        )
                    )
        if len(ordered_indexes) != len(same_moment_rows):
            remaining = tuple(
                index
                for index in range(len(same_moment_rows))
                if index not in ordered_indexes
            )
            _record_timeline_issue(
                issue_sink,
                kind="same_moment_target_version_dependency_cycle",
                message=(
                    "compile_timelines: cyclic target-version dependencies at "
                    f"{row_effective}; same-moment precedence remains unresolved"
                ),
            )
            for index in remaining:
                cyclic_row = same_moment_rows[index]
                cyclic_dependency = (
                    cyclic_row.operation.target_version_dependency
                )
                if cyclic_dependency is None:
                    continue
                _record_timeline_issue(
                    issue_sink,
                    kind="same_moment_target_version_dependency_ambiguous",
                    message=(
                        "compile_timelines: withholding target-version-dependent "
                        f"op {cyclic_row.operation.op_id!r}: reciprocal or cyclic "
                        "same-moment producers do not prove a unique predecessor"
                    ),
                    address=cyclic_dependency.target,
                    source_statute=(
                        cyclic_row.operation.source.statute_id
                        if cyclic_row.operation.source is not None
                        else ""
                    ),
                )
            withheld_indexes.update(remaining)
        changed = True
        while changed:
            before = len(withheld_indexes)
            for current in tuple(withheld_indexes):
                withheld_indexes.update(dependency_outgoing[current])
            changed = len(withheld_indexes) != before
        for index in sorted(withheld_indexes):
            withheld_row = same_moment_rows[index]
            dependency_withheld_refs.add(
                _plan_ref(
                    withheld_row.operation,
                    occurrence_index=_ops_occurrence_index_for(withheld_row),
                )
            )
            dependency = withheld_row.operation.target_version_dependency
            _record_timeline_issue(
                issue_sink,
                kind="same_moment_target_version_dependency_withheld",
                message=(
                    "compile_timelines: withheld same-effective-date op "
                    f"{withheld_row.operation.op_id!r} because its dependency "
                    "could not be proven"
                ),
                address=(
                    dependency.target
                    if dependency is not None
                    else withheld_row.operation.target
                ),
                source_statute=(
                    withheld_row.operation.source.statute_id
                    if withheld_row.operation.source is not None
                    else ""
                ),
            )
        for index in ordered_indexes:
            if index in withheld_indexes:
                continue
            sorted_operation_rows.append(same_moment_rows[index])

    planned_indices = {_ops_occurrence_index_for(row) for row in sorted_operation_rows}
    members: list[IncumbentOperationDecision] = []
    for fact in inputs:
        coordinate = fact.info.reference.occurrence_index
        disposition: TimelinePlanOperationDisposition = (
            "excluded_authority_context" if fact.selection_row is None
            else "planned" if coordinate in planned_indices else "withheld"
        )
        source_info: TimelinePlanOperation = fact.info
        info = replace(source_info, disposition=disposition)
        operation = fact.original_operation
        dependency = operation.target_version_dependency
        dependency_disposition: TimelinePlanDependencyDisposition = (
            "none" if dependency is None
            else "independent_new_insert" if coordinate in independent_new_insert_dependencies
            else "withheld" if info.reference in dependency_withheld_refs
            else "admitted" if coordinate in planned_indices else "withheld"
        )
        members.append(IncumbentOperationDecision(
            info=info, selection_row=fact.selection_row,
            dependency=TimelinePlanDependency(
                dependent=info.reference, disposition=dependency_disposition,
                # Only dependents with a same-moment cited row are indexed;
                # every other dependent cites no planned operation.
                cited=(
                    dependency_cited_refs[info.reference]
                    if info.reference in dependency_cited_refs
                    else ()
                ),
                source_statute=info.reference.source_statute,
                target=None if dependency is None else dependency.target,
                effective=info.effective,
                rule_id="" if dependency is None else dependency.rule_id,
            ),
            producer_commitment=same_moment_producer_commitments.get(coordinate),
        ))
    return IncumbentPrewritePlan(
        input_account_root=input_account_root,
        operation_members=tuple(members), events=events,
        selected_operation_order=tuple(members[_ops_occurrence_index_for(row)].info.reference for row in sorted_operation_rows),
        standalone_events=standalone_events, issues=tuple(issues),
    )


# ---------------------------------------------------------------------------
# PlannedGenesisOrigin — planner-owned base-history-origin algebra.
#
# Design:  and
# notes/LAWVM_BASE_ORIGIN_PROGRAM.md §9. This slice defines the carrier and
# its independent partition/date checker only. No consumer, no plan status
# change, and no serving authorization yet.
# ---------------------------------------------------------------------------

PLANNED_GENESIS_ORIGIN_PROFILE_ID = "lawvm.core.planned_genesis_origin.v1"
_PLANNED_GENESIS_ORIGIN_DOMAIN = "lawvm.core.planned_genesis_origin.v1"


class WithheldGenesisTerminal(StrEnum):
    """Closed reasons a programme member is not placed in a genesis wave."""

    EXCLUDED = "excluded"
    UNAVAILABLE = "unavailable"
    CONTRADICTED = "contradicted"
    INVALID = "invalid"
    UNRESOLVED = "unresolved"


def _require_genesis_root(value: str, name: str) -> str:
    if (
        type(value) is not str
        or not value.startswith("sha256:")
        or len(value) != len("sha256:") + 64
        or any(character not in "0123456789abcdef" for character in value[7:])
    ):
        raise ValueError(f"{name} must be an exact sha256 root")
    return value


def _require_genesis_date(value: str, name: str) -> str:
    if type(value) is not str:
        raise TypeError(f"{name} must be an exact ISO date string")
    date.fromisoformat(value)
    return value


def _require_genesis_text(value: str, name: str) -> str:
    if type(value) is not str or not value.strip():
        raise ValueError(f"{name} must be non-empty canonical text")
    return value


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class GenesisWave:
    """One source-owned commencement instant and its ordered members."""

    instant: str
    member_refs: tuple[str, ...]

    def __post_init__(self) -> None:
        _require_genesis_date(self.instant, "instant")
        if type(self.member_refs) is not tuple or not self.member_refs:
            raise ValueError("a genesis wave requires at least one member ref")
        if len(set(self.member_refs)) != len(self.member_refs):
            raise ValueError("genesis wave member refs must be unique")
        for member_ref in self.member_refs:
            _require_genesis_root(member_ref, "member_ref")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class WithheldGenesisMember:
    """One programme member that no wave may place."""

    member_ref: str
    terminal: WithheldGenesisTerminal
    reason_root: str

    def __post_init__(self) -> None:
        _require_genesis_root(self.member_ref, "member_ref")
        if type(self.terminal) is not WithheldGenesisTerminal:
            raise TypeError("withheld member terminal must be the exact enum")
        _require_genesis_root(self.reason_root, "reason_root")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class GenesisMemberDateBinding:
    """One checked programme member's source-owned calendar date."""

    member_ref: str
    calendar_date: str

    def __post_init__(self) -> None:
        _require_genesis_root(self.member_ref, "member_ref")
        _require_genesis_date(self.calendar_date, "calendar_date")


def _planned_genesis_member_population_root(member_refs: tuple[str, ...]) -> str:
    return leaf_hash(_PLANNED_GENESIS_ORIGIN_DOMAIN, {
        "profile_id": PLANNED_GENESIS_ORIGIN_PROFILE_ID,
        "member_refs": list(member_refs),
    })


def _planned_genesis_origin_root(
    *,
    programme_reference_root: str,
    member_population_root: str,
    waves: tuple[GenesisWave, ...],
    withheld_members: tuple[WithheldGenesisMember, ...],
    branch_id: str,
    applicability_root: str,
    policy_id: str,
    policy_root: str,
) -> str:
    return leaf_hash(_PLANNED_GENESIS_ORIGIN_DOMAIN, {
        "profile_id": PLANNED_GENESIS_ORIGIN_PROFILE_ID,
        "programme_reference_root": programme_reference_root,
        "member_population_root": member_population_root,
        "waves": [
            {"instant": wave.instant, "member_refs": list(wave.member_refs)}
            for wave in waves
        ],
        "withheld_members": [
            {
                "member_ref": member.member_ref,
                "terminal": member.terminal.value,
                "reason_root": member.reason_root,
            }
            for member in withheld_members
        ],
        "branch_id": branch_id,
        "applicability_root": applicability_root,
        "policy_id": policy_id,
        "policy_root": policy_root,
    })


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class PlannedGenesisOrigin:
    """One checked genesis programme partitioned into waves and withheld members.

    The partition is total: each member ref appears exactly once, either in
    one wave or in ``withheld_members``. Wave instants are source-owned and
    strictly increasing. The root commits the programme, the complete member
    population, every wave, every withheld reason, branch/applicability, and
    the construction policy. It is not a legal-state value and does not
    authorize serving.
    """

    programme_reference_root: str
    member_refs: tuple[str, ...]
    waves: tuple[GenesisWave, ...]
    withheld_members: tuple[WithheldGenesisMember, ...]
    branch_id: str
    applicability_root: str
    policy_id: str
    policy_root: str
    member_population_root: str = field(init=False)
    origin_root: str = field(init=False)

    def __post_init__(self) -> None:
        _require_genesis_root(self.programme_reference_root, "programme_reference_root")
        if type(self.member_refs) is not tuple or not self.member_refs:
            raise ValueError("planned genesis origin requires a member population")
        if len(set(self.member_refs)) != len(self.member_refs):
            raise ValueError("programme member refs must be unique")
        for member_ref in self.member_refs:
            _require_genesis_root(member_ref, "member_ref")
        _require_genesis_text(self.branch_id, "branch_id")
        _require_genesis_root(self.applicability_root, "applicability_root")
        _require_genesis_text(self.policy_id, "policy_id")
        _require_genesis_root(self.policy_root, "policy_root")
        if type(self.waves) is not tuple or any(
            type(wave) is not GenesisWave for wave in self.waves
        ):
            raise TypeError("waves must be a tuple of exact GenesisWave")
        if not self.waves:
            raise ValueError("planned genesis origin requires at least one wave")
        if type(self.withheld_members) is not tuple or any(
            type(member) is not WithheldGenesisMember
            for member in self.withheld_members
        ):
            raise TypeError(
                "withheld_members must be a tuple of exact WithheldGenesisMember"
            )
        instants = tuple(wave.instant for wave in self.waves)
        if len(set(instants)) != len(instants):
            raise ValueError("genesis wave instants must be unique")
        if instants != tuple(sorted(instants)):
            raise ValueError("genesis wave instants must be strictly increasing")
        wave_refs = tuple(
            member_ref for wave in self.waves for member_ref in wave.member_refs
        )
        withheld_refs = tuple(
            member.member_ref for member in self.withheld_members
        )
        if len(set(wave_refs)) != len(wave_refs):
            raise ValueError("a programme member may appear in only one wave")
        if len(set(withheld_refs)) != len(withheld_refs):
            raise ValueError("a programme member may be withheld only once")
        if set(wave_refs) & set(withheld_refs):
            raise ValueError(
                "a programme member cannot be both waved and withheld"
            )
        if set(wave_refs) | set(withheld_refs) != set(self.member_refs):
            raise ValueError(
                "genesis member partition is not total over the programme population"
            )
        member_population_root = _planned_genesis_member_population_root(
            self.member_refs
        )
        object.__setattr__(self, "member_population_root", member_population_root)
        object.__setattr__(
            self,
            "origin_root",
            _planned_genesis_origin_root(
                programme_reference_root=self.programme_reference_root,
                member_population_root=member_population_root,
                waves=self.waves,
                withheld_members=self.withheld_members,
                branch_id=self.branch_id,
                applicability_root=self.applicability_root,
                policy_id=self.policy_id,
                policy_root=self.policy_root,
            ),
        )

    @property
    def single_wave_instant(self) -> str | None:
        """The one instant that can seed the whole origin, or None.

        The incumbent timeline base seed places every base row at one
        effective date. A multi-wave origin, or one that withholds a member,
        has no single seed instant and must not be collapsed to one.
        """

        if len(self.waves) != 1 or self.withheld_members:
            return None
        return self.waves[0].instant


def check_planned_genesis_origin(
    origin: PlannedGenesisOrigin,
    *,
    programme_reference_root: str,
    member_refs: tuple[str, ...],
    member_date_bindings: tuple[GenesisMemberDateBinding, ...],
    closure_dates: tuple[str, ...],
    branch_id: str,
    applicability_root: str,
    policy_id: str,
    policy_root: str,
) -> tuple[str, ...]:
    """Independently recompute the origin's partition, dates, and root.

    ``closure_dates`` are the source-owned closure's admitted dates; a wave
    instant outside them is not a genesis instant. The checker does not
    interpret source or execute anything. Returns stable violation codes.
    """

    if type(origin) is not PlannedGenesisOrigin:
        raise TypeError("planned genesis check requires its exact carrier")
    violations: list[str] = []
    if origin.programme_reference_root != programme_reference_root:
        violations.append("programme_reference_mismatch")
    if origin.member_refs != member_refs:
        violations.append("member_population_mismatch")
    if origin.branch_id != branch_id:
        violations.append("branch_mismatch")
    if origin.applicability_root != applicability_root:
        violations.append("applicability_mismatch")
    if origin.policy_id != policy_id:
        violations.append("policy_id_mismatch")
    if origin.policy_root != policy_root:
        violations.append("policy_root_mismatch")
    admitted_dates = {_require_genesis_date(value, "closure_date") for value in closure_dates}
    if not origin.waves:
        violations.append("genesis_origin_has_no_wave")
    binding_by_member: dict[str, str] = {}
    if type(member_date_bindings) is not tuple or any(
        type(binding) is not GenesisMemberDateBinding
        for binding in member_date_bindings
    ):
        raise TypeError(
            "member_date_bindings must be a tuple of exact "
            "GenesisMemberDateBinding"
        )
    for binding in member_date_bindings:
        if binding.member_ref in binding_by_member:
            violations.append(
                f"duplicate_member_date_binding:{binding.member_ref}"
            )
            continue
        binding_by_member[binding.member_ref] = binding.calendar_date
        if binding.member_ref not in member_refs:
            violations.append(
                f"member_date_binding_unknown_member:{binding.member_ref}"
            )
        if binding.calendar_date not in admitted_dates:
            violations.append(
                f"member_date_binding_outside_closure:{binding.member_ref}"
            )
    for wave in origin.waves:
        if wave.instant not in admitted_dates:
            violations.append(f"wave_instant_not_in_closure:{wave.instant}")
        for member_ref in wave.member_refs:
            bound_date = binding_by_member.get(member_ref)
            if bound_date is None:
                violations.append(
                    f"member_date_binding_missing:{member_ref}"
                )
            elif bound_date != wave.instant:
                violations.append(
                    f"member_date_binding_disagrees:{member_ref}"
                )
    wave_instants = tuple(wave.instant for wave in origin.waves)
    if len(set(wave_instants)) != len(wave_instants):
        violations.append("duplicate_genesis_wave_instant")
    if wave_instants != tuple(sorted(wave_instants)):
        violations.append("genesis_waves_not_strictly_increasing")
    wave_refs = tuple(
        member_ref for wave in origin.waves for member_ref in wave.member_refs
    )
    withheld_refs = tuple(
        member.member_ref for member in origin.withheld_members
    )
    if len(set(wave_refs)) != len(wave_refs):
        violations.append("member_waved_more_than_once")
    if len(set(withheld_refs)) != len(withheld_refs):
        violations.append("member_withheld_more_than_once")
    if set(wave_refs) & set(withheld_refs):
        violations.append("member_both_waved_and_withheld")
    if set(wave_refs) | set(withheld_refs) != set(member_refs):
        violations.append("member_partition_not_total")
    for member in origin.withheld_members:
        if type(member.terminal) is not WithheldGenesisTerminal:
            violations.append(
                f"withheld_member_terminal_not_closed:{member.member_ref}"
            )
    expected_population_root = _planned_genesis_member_population_root(member_refs)
    if origin.member_population_root != expected_population_root:
        violations.append("member_population_root_mismatch")
    recomputed = _planned_genesis_origin_root(
        programme_reference_root=programme_reference_root,
        member_population_root=expected_population_root,
        waves=origin.waves,
        withheld_members=origin.withheld_members,
        branch_id=branch_id,
        applicability_root=applicability_root,
        policy_id=policy_id,
        policy_root=policy_root,
    )
    if origin.origin_root != recomputed:
        violations.append("origin_root_mismatch")
    return tuple(violations)
