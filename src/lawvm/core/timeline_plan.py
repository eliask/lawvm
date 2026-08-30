"""Observation-only account of the incumbent effective-time timeline planner.

This module deliberately does not contain a planner or an executor.  The
``compile_timelines`` loop remains the sole owner of temporal selection,
same-moment dependency ordering, withholding, and version execution.  The
carriers here are a typed, deterministic projection of that owner for the
diagnostic surface only.  They expose observation and residual accounting;
they do not introduce a second planner or execution authority.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

from lawvm.contracts import WireValue
from lawvm.core.branch_authority import BranchContext, DEFAULT_ENACTED_CONTEXT
from lawvm.core.ir import LegalAddress
from lawvm.substrate.canonical_json import JsonValue
from lawvm.core.timeline_identity import timeline_identity_hash

TIMELINE_PLAN_SCHEMA = "timeline_compilation_plan_observation.v1"
TIMELINE_PLAN_RULE_ID = "timeline.compilation_plan_observation.v1"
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
    temporal-event population the finalizer's
    ``TimelineHistoryEventOccurrencePopulation`` carries. It lets the
    finalizer join a plan row to its canonical event by coordinate instead of
    by ``event_id`` alone, so a plan row cannot silently drift from the event
    it claims to report on while keeping the same id.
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
    """Pre-write compilation-plan account consumed by the incumbent fold.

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
