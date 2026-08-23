"""Shared timeline/materialization result carriers."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import TYPE_CHECKING, Literal, final, get_args

if TYPE_CHECKING:
    from lawvm.core.temporary_expiry_presence import TemporaryExpiryPresenceAccount
    from lawvm.core.timeline_occurrence import (
        TimelineProducedVersionJoinPopulations,
        TimelineProducedVersionLedger,
    )

from lawvm.contracts import TransportEnvelope, ProcessingStatus, WireValue, to_wire_jsonable
from lawvm.core.ir import (
    IRStatute,
    LegalAddress,
    LegalOperation,
    ProvisionTimeline,
    ProvisionVersion,
    ScopePredicate,
    build_legal_operation_without_scope_confidence,
)
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.phase_result import Finding, OBLIGATION_ROLE, OBSERVATION_ROLE
from lawvm.core.provenance import ExpiryOverride, MigrationEvent, OperationSource
from lawvm.core.temporal import TemporalEvent
from lawvm.core.quirks_disposition import QuirksDisposition
from lawvm.core.timeline_selection import validate_selection_query
from lawvm.core.stage_result import (
    EMPTY_EVIDENCE,
    NEUTRAL_AUTHORITY,
    CoverageCertificate,
    Residual,
    StageResult,
)
from lawvm.substrate.canonical_json import JsonValue, semantic_hash

from lawvm.core.timeline_plan import TimelineCompilationPlan
from lawvm.core.timeline_occurrence import (
    TimelineCompleteVersionIndexAccount,
    TimelineVersionIndexAccount,
)

Timelines = dict[LegalAddress, ProvisionTimeline]
_LINEAGE_PLAN_MODES = frozenset(
    {"raw_with_migrations", "rekeyed_with_migrations", "rekeyed_only"}
)
_LINEAGE_TIMELINE_SOURCES = frozenset({"raw", "rekeyed"})
_UNLABELED_IR_NODE_KIND_VALUES = frozenset(
    {
        IRNodeKind.CONTENT.value,
        IRNodeKind.HEADING.value,
        IRNodeKind.INTRO.value,
        IRNodeKind.NUM.value,
    }
)
_IR_NODE_KIND_VALUES = frozenset(member.value for member in IRNodeKind)
_TOMBSTONE_VARIANT_KINDS = frozenset({"permanent", "temporary"})
_TOMBSTONE_DISPOSITIONS = frozenset({"repeal", "temporary_expiry"})

TIMELINE_INPUT_ACCOUNT_SCHEMA = "lawvm.timeline_compilation_input_account.v3"
TIMELINE_INPUT_ACCOUNT_RULE_ID = "timeline.compilation_input_account.v1"
TIMELINE_BASE_SEED_ACCOUNT_SCHEMA = "timeline_base_seed_account.v1"
TIMELINE_BASE_SEED_ACCOUNT_RULE_ID = "timeline.base_seed_account.v1"
TIMELINE_PREEXECUTION_OBSERVATION_SCHEMA = "timeline_preexecution_observation.v1"
TIMELINE_PREEXECUTION_OBSERVATION_RULE_ID = "timeline.preexecution_observation.v1"
TIMELINE_ABSENCE_ADMISSION_SCHEMA = "timeline.replay_bound_absence_admission.v1"
TIMELINE_ABSENCE_ADMISSION_RULE_ID = "timeline.replay_bound_absence_admission.v1"
TIMELINE_CONTRIBUTION_POLICY_SCHEMA = "timeline.contribution_policy.internal.v1"
TIMELINE_CONTRIBUTION_POLICY_RULE_ID = "timeline.contribution_policy.v1"
TIMELINE_COMPLETE_HISTORY_INPUT_ACCOUNT_SCHEMA = (
    "timeline.complete_history_input_account.internal.v1"
)
TIMELINE_COMPLETE_HISTORY_INPUT_ACCOUNT_RULE_ID = (
    "timeline.complete_history_input_account.v1"
)
# Packet B ships exactly one closed, proved-empty policy identity (Q-6).  A
# later packet may register a further named id under its own reliance
# review; this frozenset is the closed Packet B admission list and must not
# silently widen to admit an enabling policy.  This is an internal
# discriminator, never a public/consumer-visible serialized schema id
# (`A-34` scope 8/`B2-1`).
_TIMELINE_CONTRIBUTION_POLICY_IDS = frozenset(
    {"timeline.contribution_policy.internal.v0_empty"}
)
_TIMELINE_ABSENCE_COMPILE_TOKEN = object()
_TIMELINE_INPUT_RESIDUAL_CODES = frozenset(
    {
        "TIMELINE_INPUT_BASE_PROJECTION_UNAVAILABLE",
        "TIMELINE_INPUT_OPERATION_PROJECTION_UNAVAILABLE",
        "TIMELINE_INPUT_TEMPORAL_EVENT_PROJECTION_UNAVAILABLE",
        "TIMELINE_INPUT_MIGRATION_WITNESS_UNPROJECTED",
        "TIMELINE_INPUT_LABEL_NORMALIZATION_UNROOTED",
        "TIMELINE_INPUT_LABEL_NORMALIZATION_POLICY_WITHOUT_CALLABLE",
        "TIMELINE_INPUT_AUTHORIZATION_PROJECTION_UNAVAILABLE",
    }
)

def _require_text(value: JsonValue, name: str, *, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    if not allow_empty and not value.strip():
        raise ValueError(f"{name} must be non-empty")
    if allow_empty and value and not value.strip():
        raise ValueError(f"{name} must be empty or non-blank")
    return value


def _require_choice(value: JsonValue, allowed: frozenset[str], name: str) -> str:
    typed_value = _require_text(value, name)
    if typed_value not in allowed:
        raise ValueError(f"unsupported {name}: {typed_value!r}")
    return typed_value


def _require_sha256_root(value: JsonValue, name: str) -> str:
    if type(value) is not str or not value.startswith("sha256:"):
        raise TypeError(f"{name} must be an exact sha256: root")
    digest = value.removeprefix("sha256:")
    if len(digest) != 64 or any(char not in "0123456789abcdef" for char in digest):
        raise ValueError(f"{name} must be a lowercase sha256 root")
    return value


def _absence_address_wire(address: LegalAddress) -> dict[str, WireValue]:
    """Canonical address projection used by the private absence ledger."""

    def _kind_wire(kind: JsonValue) -> str:
        if isinstance(kind, str):
            return kind
        if isinstance(kind, IRNodeKind):
            return kind.value
        raise TypeError(
            "absence address path kinds must be strings or IRNodeKind"
        )

    return {
        "path": [[_kind_wire(kind), label] for kind, label in address.path],
        "special": address.special.value if address.special is not None else None,
        "ordinals": [list(pair) for pair in address.ordinals],
        "root": address.root,
    }


def _scope_predicate_projection(predicate: ScopePredicate) -> dict[str, WireValue]:
    return {
        "dimension": predicate.dimension,
        "includes": to_wire_jsonable(sorted(predicate.includes)),
    }


def _expiry_override_projection(override: ExpiryOverride) -> dict[str, WireValue]:
    return {
        "source_statute_id": override.source_statute_id,
        "source_title": override.source_title,
        "enacted": override.enacted,
        "effective": override.effective,
        "new_expires": override.new_expires,
        "section_labels": to_wire_jsonable(sorted(override.section_labels)),
    }


def _operation_source_projection(
    source: OperationSource | None,
) -> WireValue:
    if source is None:
        return None
    source_anchor: WireValue = (
        source.source_anchor.as_jsonable()
        if source.source_anchor is not None
        else None
    )
    return {
        "statute_id": source.statute_id,
        "title": source.title,
        "enacted": source.enacted,
        "effective": source.effective,
        "expires": source.expires,
        "expires_original": source.expires_original,
        "expiry_chain": [
            _expiry_override_projection(override)
            for override in source.expiry_chain
        ],
        "raw_text": source.raw_text,
        "source_anchor": source_anchor,
        "corrected_by": source.corrected_by,
        "commencement_source": source.commencement_source,
        "commencement_title": source.commencement_title,
        "authority_layer": source.authority_layer,
        "legal_status": source.legal_status,
        "branch_id": source.branch_id,
        "scenario_id": source.scenario_id,
        "expected_apply_count": source.expected_apply_count,
    }


def _origin_projection(version: ProvisionVersion) -> WireValue:
    origin = version.replay_origin
    if origin is None:
        return None
    return {
        "op_id": origin.op_id,
        "action": origin.action.value,
        "original_target": _absence_address_wire(origin.original_target),
        "landed_target": _absence_address_wire(origin.landed_target),
        "declared_destination": (
            _absence_address_wire(origin.declared_destination)
            if origin.declared_destination is not None
            else None
        ),
        "resolved_effective": origin.resolved_effective,
    }


def timeline_version_state_root(version: ProvisionVersion) -> str:
    """Hash every selection-relevant field of one immutable version.

    The absence ledger must detect edits to applicability, temporal/enacted
    coordinates, provenance, content, or origin after compilation.  This root
    is private integrity evidence; it is not a replay permit or public schema.
    """

    applicability = sorted(
        (
            predicate.dimension,
            tuple(sorted(predicate.includes)),
        )
        for predicate in version.applicability
    )
    content: WireValue = (
        version.content.to_jsonable_dict() if version.content is not None else None
    )
    return semantic_hash(
        {
            "schema": "lawvm.timeline_version_state.v1",
            "effective": version.effective,
            "enacted": version.enacted,
            "expires": version.expires,
            "variant_kind": version.variant_kind,
            "content": content,
            "content_hash": version.content_hash,
            "source": _operation_source_projection(version.source),
            "operation_sequence": version.operation_sequence,
            "applicability": [
                _scope_predicate_projection(
                    ScopePredicate(dimension=dimension, includes=frozenset(includes))
                )
                for dimension, includes in applicability
            ],
            "replay_origin": _origin_projection(version),
        }
    )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineCompilationInputResidual:
    """Typed loss account for one non-projectable timeline input.

    The input account is deliberately observation-only.  A residual therefore
    records the exact phase-local reason a root cannot claim a complete closed
    projection instead of dropping an unsupported witness or inventing a
    fallback identity.
    """

    code: str
    detail: str
    subject: str = ""
    blocking: bool = True

    def __post_init__(self) -> None:
        if self.code not in _TIMELINE_INPUT_RESIDUAL_CODES:
            raise ValueError(
                "TimelineCompilationInputResidual.code is not a registered input residual"
            )
        _require_text(self.detail, "TimelineCompilationInputResidual.detail")
        _require_text(self.subject, "TimelineCompilationInputResidual.subject", allow_empty=True)
        if type(self.blocking) is not bool:
            raise TypeError("TimelineCompilationInputResidual.blocking must be bool")

    def to_wire(self) -> dict[str, WireValue]:
        return {
            "rule_id": TIMELINE_INPUT_ACCOUNT_RULE_ID,
            "code": self.code,
            "detail": self.detail,
            "subject": self.subject,
            "blocking": self.blocking,
        }


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineCompilationInputAccount:
    """Complete input-population account at the timeline call boundary.

    This is TM-1A only: it commits the inputs presented to the incumbent
    timeline owner, not the operations it later admits, orders, or executes.
    ``replay_authorized`` is fixed false so the carrier cannot become a permit
    or a hidden second execution path.
    """

    base_statute_id: str
    base_date: str
    base_enacted_date: str
    base_root: str
    operation_root: str
    temporal_event_root: str
    migration_event_root: str
    authorization_root: str
    authority_context_root: str
    label_normalization_root: str
    operation_count: int
    temporal_event_count: int
    migration_event_count: int
    authorization_count: int
    label_normalization_policy_id: str | None = None
    residuals: tuple[TimelineCompilationInputResidual, ...] = ()
    schema: str = TIMELINE_INPUT_ACCOUNT_SCHEMA
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        if self.schema != TIMELINE_INPUT_ACCOUNT_SCHEMA:
            raise ValueError(
                "TimelineCompilationInputAccount.schema is not supported"
            )
        _require_text(
            self.base_statute_id,
            "TimelineCompilationInputAccount.base_statute_id",
        )
        _require_text(
            self.base_date,
            "TimelineCompilationInputAccount.base_date",
            allow_empty=True,
        )
        _require_text(
            self.base_enacted_date,
            "TimelineCompilationInputAccount.base_enacted_date",
            allow_empty=True,
        )
        for field_name, value in (
            ("base_root", self.base_root),
            ("operation_root", self.operation_root),
            ("temporal_event_root", self.temporal_event_root),
            ("migration_event_root", self.migration_event_root),
            ("authorization_root", self.authorization_root),
            ("authority_context_root", self.authority_context_root),
            ("label_normalization_root", self.label_normalization_root),
        ):
            _require_sha256_root(
                value,
                f"TimelineCompilationInputAccount.{field_name}",
            )
        for field_name, value in (
            ("operation_count", self.operation_count),
            ("temporal_event_count", self.temporal_event_count),
            ("migration_event_count", self.migration_event_count),
            ("authorization_count", self.authorization_count),
        ):
            if type(value) is not int or value < 0:
                raise ValueError(
                    f"TimelineCompilationInputAccount.{field_name} must be a non-negative int"
                )
        if self.label_normalization_policy_id is not None:
            _require_text(
                self.label_normalization_policy_id,
                "TimelineCompilationInputAccount.label_normalization_policy_id",
            )
        if type(self.residuals) is not tuple or any(
            type(residual) is not TimelineCompilationInputResidual
            for residual in self.residuals
        ):
            raise TypeError(
                "TimelineCompilationInputAccount.residuals must contain exact "
                "TimelineCompilationInputResidual values"
            )
        ordered_residuals = tuple(
            sorted(
                self.residuals,
                key=lambda residual: (
                    residual.code,
                    residual.subject,
                    residual.detail,
                    residual.blocking,
                ),
            )
        )
        object.__setattr__(self, "residuals", ordered_residuals)
        if type(self.replay_authorized) is not bool or self.replay_authorized:
            raise ValueError(
                "TimelineCompilationInputAccount.replay_authorized is fixed false"
            )

    @property
    def complete(self) -> bool:
        """Whether every supplied input has a closed account projection."""

        return not self.residuals

    @property
    def account_root(self) -> str:
        """Return the deterministic root over all input-plane subroots."""

        from lawvm.substrate.canonical_json import semantic_hash

        body: dict[str, WireValue] = {
            "schema": self.schema,
            "base_statute_id": self.base_statute_id,
            "base_date": self.base_date,
            "base_enacted_date": self.base_enacted_date,
            "base_root": self.base_root,
            "operation_root": self.operation_root,
            "temporal_event_root": self.temporal_event_root,
            "migration_event_root": self.migration_event_root,
            "authorization_root": self.authorization_root,
            "authority_context_root": self.authority_context_root,
            "label_normalization_root": self.label_normalization_root,
            "label_normalization_policy_id": self.label_normalization_policy_id,
            "operation_count": self.operation_count,
            "temporal_event_count": self.temporal_event_count,
            "migration_event_count": self.migration_event_count,
            "authorization_count": self.authorization_count,
            "residuals": [residual.to_wire() for residual in self.residuals],
            "replay_authorized": self.replay_authorized,
        }
        return semantic_hash(body)

    def to_wire(self) -> dict[str, WireValue]:
        return {
            "schema": self.schema,
            "rule_id": TIMELINE_INPUT_ACCOUNT_RULE_ID,
            "base_statute_id": self.base_statute_id,
            "base_date": self.base_date,
            "base_enacted_date": self.base_enacted_date,
            "base_root": self.base_root,
            "operation_root": self.operation_root,
            "temporal_event_root": self.temporal_event_root,
            "migration_event_root": self.migration_event_root,
            "authorization_root": self.authorization_root,
            "authority_context_root": self.authority_context_root,
            "label_normalization_root": self.label_normalization_root,
            "label_normalization_policy_id": self.label_normalization_policy_id,
            "operation_count": self.operation_count,
            "temporal_event_count": self.temporal_event_count,
            "migration_event_count": self.migration_event_count,
            "authorization_count": self.authorization_count,
            "account_root": self.account_root,
            "residuals": [residual.to_wire() for residual in self.residuals],
            "replay_authorized": self.replay_authorized,
        }


_EMPTY_CONTRIBUTION_POPULATION_ROOT = semantic_hash(
    {"schema": "timeline.input.contributions.internal.v1", "rows": []}
)

TIMELINE_ORDERED_TEMPORAL_EVENT_ROOT_SCHEMA = (
    "lawvm.timeline_input.temporal_events.ordered.v1"
)


def _ordered_temporal_event_population_root(
    events: tuple[TemporalEvent, ...],
) -> str:
    """Domain-separated, order-sensitive temporal-event population root (`B8-1`).

    The legacy ``TimelineCompilationInputAccount.temporal_event_root`` is a
    deliberately order-independent sorted-row commitment, retained solely as
    a byte-stable compatibility projection (Sol AMEND
    ``sol_adjudication_2026-08-22_fi_bplus_packet_b_v7.md``): reordering two
    distinct events never changes it, so a finalization that only rejoined
    that root could not detect a reordered-event forge. This root instead
    hashes the exact projection of each event in the caller's exact tuple
    order -- reversing two distinct events changes this root even when the
    set of rows is identical.

    Both call sites invoke this with the identical ``temporal_events`` tuple
    they also pass to ``_build_timeline_compilation_input_account``, which
    independently projects each event and emits a
    ``TIMELINE_INPUT_TEMPORAL_EVENT_PROJECTION_UNAVAILABLE`` residual for any
    event that fails typed projection. This function does not duplicate that
    residual; it degrades to the identical byte-stable fallback row so the
    two roots stay mutually consistent for the same failure, and the
    diagnostic is owned once, by the paired legacy-account call.
    """

    from lawvm.core.timeline import _timeline_input_temporal_event_projection

    rows: list[JsonValue] = []
    for event in events:
        try:
            rows.append(_timeline_input_temporal_event_projection(event))
        except (TypeError, ValueError):
            if type(event) is TemporalEvent:
                rows.append(
                    {
                        "event_id": event.event_id,
                        "kind": event.kind,
                        "effective": event.effective,
                        "projection_status": "unavailable",
                    }
                )
            else:
                raise
    return semantic_hash(
        {
            "schema": TIMELINE_ORDERED_TEMPORAL_EVENT_ROOT_SCHEMA,
            "rows": rows,
        }
    )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineContributionPolicy:
    """Minimal frozen policy identity for the committed-contribution population.

    Packet A V2 `Q-6` requires a real minimal frozen internal policy carrier
    and root for the proved-empty contribution case, with no permission or
    capability field and no way to enable a nonempty contribution
    population. Packet B admits exactly one closed policy id -- the
    proved-empty policy -- via ``_TIMELINE_CONTRIBUTION_POLICY_IDS``. A later
    packet may register a further named policy id under its own reliance
    review and Sol ``ACCEPT``; this carrier alone never grants admission.

    Non-authority is structural (`A-34` `B2-6`): the closed identity set is
    the only proof this carrier offers.  It deliberately carries no
    ``admits_nonempty_contribution``/permission/capability boolean -- a
    fixed-false rider on a closed enum is a permission-shaped surface
    reproducing incumbent debt (`A-22`), not evidence.  It is also
    internal: no public schema id and no public ``to_wire()`` projection
    (`B2-1`).
    """

    policy_id: str = "timeline.contribution_policy.internal.v0_empty"
    schema: str = TIMELINE_CONTRIBUTION_POLICY_SCHEMA

    def __post_init__(self) -> None:
        if self.schema != TIMELINE_CONTRIBUTION_POLICY_SCHEMA:
            raise ValueError("TimelineContributionPolicy.schema is not supported")
        if self.policy_id not in _TIMELINE_CONTRIBUTION_POLICY_IDS:
            raise ValueError(
                "TimelineContributionPolicy.policy_id is not a registered "
                "Packet B contribution policy"
            )

    @property
    def policy_root(self) -> str:
        return semantic_hash({"schema": self.schema, "policy_id": self.policy_id})


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineCompleteHistoryInputAccount:
    """Canonical complete history-input account (Packet A V2 `A-2`, `A-15`).

    This is the new internal complete account required by `A-34` scope item
    1: it accounts for every population that can change the returned
    timelines, including the committed-contribution population and the
    contribution policy in force, alongside the exact incumbent
    :class:`TimelineCompilationInputAccount` retained as a named,
    byte-identical legacy compatibility projection (`legacy_input_account`).
    Packet B never supplies a nonempty contribution population at any call
    site: ``contribution_count`` is always zero and
    ``contribution_population_root`` is always the domain-separated empty
    root, enforced by construction, not by convention. This carrier is
    internal, provisional, and unserialized/unpersisted (`A-14`) -- it is
    never substituted into the legacy ``input_account`` field, root, or
    wire, and its own ``account_root`` is a distinct hash domain from
    ``TimelineCompilationInputAccount.account_root`` (`A-15`, `Q-3`).  It is
    constructed unconditionally on every ``compile_timelines_ex`` call
    (`A-34` `B2-2`): there is no caller-selectable policy and no sink-gated
    existence.  It carries no ``replay_authorized``/permission field and no
    public ``to_wire()`` projection (`B2-1`, `B2-6`) -- non-authority is
    structural: the zero-population invariant enforced in
    ``__post_init__`` is the only proof this carrier offers.
    """

    legacy_input_account: TimelineCompilationInputAccount
    contribution_policy: TimelineContributionPolicy
    ordered_temporal_event_root: str
    contribution_population_root: str = _EMPTY_CONTRIBUTION_POPULATION_ROOT
    contribution_count: int = 0
    schema: str = TIMELINE_COMPLETE_HISTORY_INPUT_ACCOUNT_SCHEMA

    def __post_init__(self) -> None:
        if self.schema != TIMELINE_COMPLETE_HISTORY_INPUT_ACCOUNT_SCHEMA:
            raise ValueError(
                "TimelineCompleteHistoryInputAccount.schema is not supported"
            )
        if type(self.legacy_input_account) is not TimelineCompilationInputAccount:
            raise TypeError(
                "TimelineCompleteHistoryInputAccount.legacy_input_account must "
                "be an exact TimelineCompilationInputAccount"
            )
        if type(self.contribution_policy) is not TimelineContributionPolicy:
            raise TypeError(
                "TimelineCompleteHistoryInputAccount.contribution_policy must "
                "be an exact TimelineContributionPolicy"
            )
        _require_sha256_root(
            self.ordered_temporal_event_root,
            "TimelineCompleteHistoryInputAccount.ordered_temporal_event_root",
        )
        _require_sha256_root(
            self.contribution_population_root,
            "TimelineCompleteHistoryInputAccount.contribution_population_root",
        )
        if (
            type(self.contribution_count) is not int
            or self.contribution_count < 0
        ):
            raise ValueError(
                "TimelineCompleteHistoryInputAccount.contribution_count must "
                "be a non-negative int"
            )
        if (
            self.contribution_count != 0
            or self.contribution_population_root != _EMPTY_CONTRIBUTION_POPULATION_ROOT
        ):
            raise ValueError(
                "TimelineCompleteHistoryInputAccount admits only the "
                "proved-empty Packet B contribution population; a nonempty "
                "population is Packet C scope, not Packet B"
            )

    @classmethod
    def from_legacy(
        cls,
        legacy_input_account: TimelineCompilationInputAccount,
        *,
        ordered_temporal_event_root: str,
    ) -> TimelineCompleteHistoryInputAccount:
        """Compose the canonical complete account from the exact legacy account.

        Packet B never supplies a nonempty contribution population at any
        call site (`B2-2`): the sole registered Packet B policy is always
        instantiated internally, never caller-selectable.

        ``ordered_temporal_event_root`` (`B8-1`) must be captured
        independently, by the caller, from the exact temporal-event tuple
        presented at compile-input construction (via
        :func:`_ordered_temporal_event_population_root`) -- it is
        deliberately NOT re-derived here from ``legacy_input_account``,
        which retains only the order-independent sorted compatibility root
        and cannot recover the caller's true tuple order.
        """

        _require_sha256_root(
            ordered_temporal_event_root,
            "TimelineCompleteHistoryInputAccount.from_legacy ordered_temporal_event_root",
        )
        return cls(
            legacy_input_account=legacy_input_account,
            contribution_policy=TimelineContributionPolicy(),
            ordered_temporal_event_root=ordered_temporal_event_root,
        )

    @property
    def complete(self) -> bool:
        """Whether the legacy projection has no projection residuals.

        The contribution population itself never contributes a residual in
        Packet B: it is declared empty by construction, not merely
        observed empty.
        """

        return self.legacy_input_account.complete

    @property
    def account_root(self) -> str:
        """Domain-separated canonical complete-input root (`A-15`, `Q-3`).

        This root is never substituted for
        ``TimelineCompilationInputAccount.account_root``; it commits the
        legacy account's own root plus the contribution population/policy
        commitments and the domain-separated ordered temporal-event root
        (`B8-1`) the legacy account does not carry.
        """

        body: dict[str, WireValue] = {
            "schema": self.schema,
            "legacy_input_account_root": self.legacy_input_account.account_root,
            "ordered_temporal_event_root": self.ordered_temporal_event_root,
            "contribution_population_root": self.contribution_population_root,
            "contribution_count": self.contribution_count,
            "contribution_policy_root": self.contribution_policy.policy_root,
        }
        return semantic_hash(body)


def _absence_operation_population_root(
    operations: tuple[LegalOperation, ...],
) -> str:
    """Recompute the core operation population root independently.

    ``scope_confidence`` is a frontend rider deliberately left in the exact
    TM-1A input account as a residual.  This separate absence-context root
    commits the core-owned projection while leaving that rider visible on the
    original account.
    """

    from lawvm.core.promotion_chain_carriers.execution_subject import (
        closed_legal_operation_projection,
    )

    rows = []
    for operation in operations:
        core_operation = build_legal_operation_without_scope_confidence(operation)
        rows.append(to_wire_jsonable(closed_legal_operation_projection(core_operation)))
    return semantic_hash(
        {
            "schema": "lawvm.timeline_input.operations.v1",
            "rows": sorted(rows, key=lambda row: semantic_hash(row)),
        }
    )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineAbsenceWriteBinding:
    """One exact write occurrence emitted by a compile-owned timeline fold.

    This is an integrity witness, not a replay permit.  Materialization must
    find exactly one row matching the selected version, its immutable origin,
    and the compile context root before it may suppress base state.
    """

    address: LegalAddress
    op_id: str
    action: StructuralAction
    original_target: LegalAddress
    landed_target: LegalAddress
    declared_destination: LegalAddress | None
    effective: str
    operation_sequence: int
    source_statute: str
    content_hash: str
    version_state_root: str
    compile_context_root: str
    accepted_operation_root: str

    def __post_init__(self) -> None:
        for field_name, value in (
            ("address", self.address),
            ("original_target", self.original_target),
            ("landed_target", self.landed_target),
        ):
            if type(value) is not LegalAddress:
                raise TypeError(f"TimelineAbsenceWriteBinding.{field_name} must be LegalAddress")
        if self.declared_destination is not None and type(self.declared_destination) is not LegalAddress:
            raise TypeError(
                "TimelineAbsenceWriteBinding.declared_destination must be LegalAddress or None"
            )
        if type(self.op_id) is not str or not self.op_id:
            raise ValueError("TimelineAbsenceWriteBinding.op_id must be non-empty")
        if not isinstance(self.action, StructuralAction):
            raise TypeError("TimelineAbsenceWriteBinding.action must be StructuralAction")
        if type(self.effective) is not str or not self.effective:
            raise ValueError("TimelineAbsenceWriteBinding.effective must be non-empty")
        if type(self.operation_sequence) is not int:
            raise TypeError("TimelineAbsenceWriteBinding.operation_sequence must be int")
        for field_name, value in (
            ("source_statute", self.source_statute),
            ("content_hash", self.content_hash),
            ("version_state_root", self.version_state_root),
            ("compile_context_root", self.compile_context_root),
            ("accepted_operation_root", self.accepted_operation_root),
        ):
            if type(value) is not str:
                raise TypeError(f"TimelineAbsenceWriteBinding.{field_name} must be string")
        _require_sha256_root(
            self.version_state_root,
            "TimelineAbsenceWriteBinding.version_state_root",
        )
        _require_sha256_root(
            self.compile_context_root,
            "TimelineAbsenceWriteBinding.compile_context_root",
        )
        _require_sha256_root(
            self.accepted_operation_root,
            "TimelineAbsenceWriteBinding.accepted_operation_root",
        )

    @classmethod
    def from_version(
        cls,
        address: LegalAddress,
        version: ProvisionVersion,
    ) -> TimelineAbsenceWriteBinding | None:
        origin = version.replay_origin
        if origin is None or not origin.compile_context_root:
            return None
        source_statute = version.source.statute_id if version.source is not None else ""
        return cls(
            address=address,
            op_id=origin.op_id,
            action=origin.action,
            original_target=origin.original_target,
            landed_target=origin.landed_target,
            declared_destination=origin.declared_destination,
            effective=version.effective,
            operation_sequence=version.operation_sequence,
            source_statute=source_statute,
            content_hash=version.content_hash,
            version_state_root=timeline_version_state_root(version),
            compile_context_root=origin.compile_context_root,
            accepted_operation_root=origin.accepted_operation_root,
        )

    def to_wire(self) -> dict[str, WireValue]:
        return {
            "address": {
                "path": [list(pair) for pair in self.address.path],
                "special": self.address.special.value if self.address.special is not None else None,
                "ordinals": [list(pair) for pair in self.address.ordinals],
                "root": self.address.root,
            },
            "op_id": self.op_id,
            "action": self.action.value,
            "original_target": {
                "path": [list(pair) for pair in self.original_target.path],
                "special": self.original_target.special.value if self.original_target.special is not None else None,
                "ordinals": [list(pair) for pair in self.original_target.ordinals],
                "root": self.original_target.root,
            },
            "landed_target": {
                "path": [list(pair) for pair in self.landed_target.path],
                "special": self.landed_target.special.value if self.landed_target.special is not None else None,
                "ordinals": [list(pair) for pair in self.landed_target.ordinals],
                "root": self.landed_target.root,
            },
            "declared_destination": (
                {
                    "path": [list(pair) for pair in self.declared_destination.path],
                    "special": self.declared_destination.special.value if self.declared_destination.special is not None else None,
                    "ordinals": [list(pair) for pair in self.declared_destination.ordinals],
                    "root": self.declared_destination.root,
                }
                if self.declared_destination is not None
                else None
            ),
            "effective": self.effective,
            "operation_sequence": self.operation_sequence,
            "source_statute": self.source_statute,
            "content_hash": self.content_hash,
            "version_state_root": self.version_state_root,
            "compile_context_root": self.compile_context_root,
            "accepted_operation_root": self.accepted_operation_root,
        }


def _absence_write_bindings_root(
    bindings: tuple[TimelineAbsenceWriteBinding, ...],
) -> str:
    return semantic_hash(
        {
            "schema": "lawvm.timeline_absence_write_bindings.v1",
            "rows": [binding.to_wire() for binding in bindings],
        }
    )


def absence_write_bindings_from_timelines(
    timelines: Mapping[LegalAddress, ProvisionTimeline],
) -> tuple[TimelineAbsenceWriteBinding, ...]:
    """Collect the immutable write rows emitted by one timeline population."""

    bindings: list[TimelineAbsenceWriteBinding] = []
    for address, timeline in timelines.items():
        for version in timeline.versions:
            binding = TimelineAbsenceWriteBinding.from_version(address, version)
            if binding is not None:
                bindings.append(binding)
    return tuple(bindings)


@dataclass(frozen=True, slots=True, match_args=False)
class _TimelineAbsenceAdmissionSeal:
    """Private immutable snapshot preventing ``dataclasses.replace`` edits."""

    input_account: TimelineCompilationInputAccount
    operations: tuple[LegalOperation, ...]
    compile_context_root: str
    accepted_operation_root: str
    write_bindings: tuple[TimelineAbsenceWriteBinding, ...]


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineAbsenceAdmissionContext:
    """Complete typed operation context required to admit a selected absence.

    The private compile seal on a :class:`ProvisionWriteOrigin` is only an
    integrity check.  This context is an out-product of one compile fold: it
    carries the core operation population, the invocation root stamped into
    every write, and the exact write rows emitted by that fold.  A context
    rebuilt around a caller-curated operation subset cannot match a selected
    version's binding root.
    """

    input_account: TimelineCompilationInputAccount
    operations: tuple[LegalOperation, ...]
    compile_context_root: str
    accepted_operation_root: str
    write_bindings: tuple[TimelineAbsenceWriteBinding, ...] = ()
    schema: str = TIMELINE_ABSENCE_ADMISSION_SCHEMA
    replay_authorized: bool = False
    _compile_token: JsonValue = field(
        default=None,
        repr=False,
        compare=False,
    )
    _compile_seal: _TimelineAbsenceAdmissionSeal | None = field(
        default=None,
        repr=False,
        compare=False,
    )

    @classmethod
    def _from_compile(
        cls,
        *,
        input_account: TimelineCompilationInputAccount,
        operations: tuple[LegalOperation, ...],
        compile_context_root: str,
        accepted_operation_root: str,
        write_bindings: tuple[TimelineAbsenceWriteBinding, ...],
    ) -> TimelineAbsenceAdmissionContext:
        ordered_bindings = tuple(
            sorted(
                write_bindings,
                key=lambda binding: (
                    binding.address.path,
                    binding.address.ordinals,
                    binding.address.root or "",
                    binding.effective,
                    binding.operation_sequence,
                    binding.op_id,
                ),
            )
        )
        seal = _TimelineAbsenceAdmissionSeal(
            input_account=input_account,
            operations=operations,
            compile_context_root=compile_context_root,
            accepted_operation_root=accepted_operation_root,
            write_bindings=ordered_bindings,
        )
        return cls(
            input_account=input_account,
            operations=operations,
            compile_context_root=compile_context_root,
            accepted_operation_root=accepted_operation_root,
            write_bindings=ordered_bindings,
            _compile_token=_TIMELINE_ABSENCE_COMPILE_TOKEN,
            _compile_seal=seal,
        )

    def __post_init__(self) -> None:
        if type(self.input_account) is not TimelineCompilationInputAccount:
            raise TypeError(
                "TimelineAbsenceAdmissionContext.input_account must be an exact "
                "TimelineCompilationInputAccount"
            )
        if self._compile_token is not _TIMELINE_ABSENCE_COMPILE_TOKEN:
            raise ValueError(
                "TimelineAbsenceAdmissionContext must be emitted by the actual "
                "compile_timelines owner"
            )
        if type(self._compile_seal) is not _TimelineAbsenceAdmissionSeal:
            raise ValueError(
                "TimelineAbsenceAdmissionContext must retain its immutable "
                "compile-owned population seal"
            )
        if self.schema != TIMELINE_ABSENCE_ADMISSION_SCHEMA:
            raise ValueError("TimelineAbsenceAdmissionContext.schema is not supported")
        if type(self.operations) is not tuple or any(
            type(operation) is not LegalOperation for operation in self.operations
        ):
            raise TypeError(
                "TimelineAbsenceAdmissionContext.operations must contain exact "
                "LegalOperation values"
            )
        _require_sha256_root(
            self.compile_context_root,
            "TimelineAbsenceAdmissionContext.compile_context_root",
        )
        _require_sha256_root(
            self.accepted_operation_root,
            "TimelineAbsenceAdmissionContext.accepted_operation_root",
        )
        if _absence_operation_population_root(self.operations) != self.accepted_operation_root:
            raise ValueError(
                "TimelineAbsenceAdmissionContext accepted operation root does not "
                "match its exact operation population"
            )
        if type(self.write_bindings) is not tuple or any(
            type(binding) is not TimelineAbsenceWriteBinding
            for binding in self.write_bindings
        ):
            raise TypeError(
                "TimelineAbsenceAdmissionContext.write_bindings must contain exact "
                "TimelineAbsenceWriteBinding values"
            )
        ordered_bindings = tuple(
            sorted(
                self.write_bindings,
                key=lambda binding: (
                    binding.address.path,
                    binding.address.ordinals,
                    binding.address.root or "",
                    binding.effective,
                    binding.operation_sequence,
                    binding.op_id,
                ),
            )
        )
        object.__setattr__(self, "write_bindings", ordered_bindings)
        seal = self._compile_seal
        if (
            seal.input_account is not self.input_account
            or seal.operations != self.operations
            or seal.compile_context_root != self.compile_context_root
            or seal.accepted_operation_root != self.accepted_operation_root
            or seal.write_bindings != ordered_bindings
        ):
            raise ValueError(
                "TimelineAbsenceAdmissionContext fields do not match the "
                "immutable compile-owned population seal"
            )
        if any(
            binding.compile_context_root != self.compile_context_root
            or binding.accepted_operation_root != self.accepted_operation_root
            for binding in ordered_bindings
        ):
            raise ValueError(
                "TimelineAbsenceAdmissionContext write binding root does not "
                "match the compile invocation root"
            )
        if self.input_account.operation_count < len(self.operations):
            raise ValueError(
                "TimelineAbsenceAdmissionContext accepted operation population "
                "cannot exceed the exact TM-1A input population"
            )
        if type(self.replay_authorized) is not bool or self.replay_authorized:
            raise ValueError(
                "TimelineAbsenceAdmissionContext.replay_authorized is fixed false"
            )

    @property
    def write_bindings_root(self) -> str:
        return _absence_write_bindings_root(self.write_bindings)


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineBaseSeedAccount:
    """Private account of the exact timeline state seeded before transitions.

    This is an observation-only Q2 prerequisite.  It commits the base forest
    and the effective/enacted seed coordinates used by the incumbent owner,
    but it does not carry mutable timelines, select operations, or authorize
    replay.  ``TimelineCompilationResult.to_wire_artifact`` deliberately omits
    this carrier until an exact production owner composes it with Q1.
    """

    input_account_root: str
    base_statute_id: str
    effective_seed_date: str
    enacted_seed_date: str
    base_root: str
    seeded_address_root: str
    seeded_address_count: int
    title_root: str
    supplements_root: str
    label_normalization_root: str
    seed_status: Literal["complete", "degraded", "unavailable"] = "complete"
    residuals: tuple[TimelineCompilationInputResidual, ...] = ()
    # Packet B (`A-34` scope 2) addition: the exact per-address base-seed
    # identity root population in traversal order, used only to build the
    # new canonical complete version-index base receipts
    # (``finalize_timeline_version_index``). It is additive: not
    # included in ``account_root``/``to_wire()`` below, so the legacy
    # account root and wire stay byte-identical (`A-15`, `Q-3`).
    seeded_occurrence_roots: tuple[str, ...] = ()
    schema: str = TIMELINE_BASE_SEED_ACCOUNT_SCHEMA
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        _require_sha256_root(
            self.input_account_root,
            "TimelineBaseSeedAccount.input_account_root",
        )
        _require_text(
            self.base_statute_id,
            "TimelineBaseSeedAccount.base_statute_id",
        )
        _require_text(
            self.effective_seed_date,
            "TimelineBaseSeedAccount.effective_seed_date",
        )
        _require_text(
            self.enacted_seed_date,
            "TimelineBaseSeedAccount.enacted_seed_date",
        )
        for field_name, value in (
            ("base_root", self.base_root),
            ("seeded_address_root", self.seeded_address_root),
            ("title_root", self.title_root),
            ("supplements_root", self.supplements_root),
            ("label_normalization_root", self.label_normalization_root),
        ):
            _require_sha256_root(value, f"TimelineBaseSeedAccount.{field_name}")
        if type(self.seeded_address_count) is not int or self.seeded_address_count < 0:
            raise ValueError(
                "TimelineBaseSeedAccount.seeded_address_count must be a non-negative int"
            )
        if type(self.seeded_occurrence_roots) is not tuple or any(
            type(item) is not str for item in self.seeded_occurrence_roots
        ):
            raise TypeError(
                "TimelineBaseSeedAccount.seeded_occurrence_roots must be a "
                "tuple of str roots"
            )
        for occurrence_root in self.seeded_occurrence_roots:
            _require_sha256_root(
                occurrence_root,
                "TimelineBaseSeedAccount.seeded_occurrence_roots item",
            )
        if (
            self.seeded_occurrence_roots
            and len(self.seeded_occurrence_roots) != self.seeded_address_count
        ):
            raise ValueError(
                "TimelineBaseSeedAccount.seeded_occurrence_roots must "
                "conserve seeded_address_count 1:1 when supplied"
            )
        if self.seed_status not in {"complete", "degraded", "unavailable"}:
            raise ValueError("TimelineBaseSeedAccount.seed_status is not supported")
        if type(self.residuals) is not tuple or any(
            type(residual) is not TimelineCompilationInputResidual
            for residual in self.residuals
        ):
            raise TypeError(
                "TimelineBaseSeedAccount.residuals must contain exact "
                "TimelineCompilationInputResidual values"
            )
        ordered_residuals = tuple(
            sorted(
                self.residuals,
                key=lambda residual: (
                    residual.code,
                    residual.subject,
                    residual.detail,
                    residual.blocking,
                ),
            )
        )
        object.__setattr__(self, "residuals", ordered_residuals)
        if self.schema != TIMELINE_BASE_SEED_ACCOUNT_SCHEMA:
            raise ValueError("TimelineBaseSeedAccount.schema is not supported")
        if type(self.replay_authorized) is not bool or self.replay_authorized:
            raise ValueError("TimelineBaseSeedAccount.replay_authorized is fixed false")

    @property
    def complete(self) -> bool:
        """Whether the base seed has no projection residuals."""

        return self.seed_status == "complete" and not self.residuals

    @property
    def account_root(self) -> str:
        from lawvm.substrate.canonical_json import semantic_hash

        return semantic_hash(
            {
                "schema": self.schema,
                "input_account_root": self.input_account_root,
                "base_statute_id": self.base_statute_id,
                "effective_seed_date": self.effective_seed_date,
                "enacted_seed_date": self.enacted_seed_date,
                "base_root": self.base_root,
                "seeded_address_root": self.seeded_address_root,
                "seeded_address_count": self.seeded_address_count,
                "title_root": self.title_root,
                "supplements_root": self.supplements_root,
                "label_normalization_root": self.label_normalization_root,
                "seed_status": self.seed_status,
                "residuals": [residual.to_wire() for residual in self.residuals],
                "replay_authorized": self.replay_authorized,
            }
        )

    def to_wire(self) -> dict[str, WireValue]:
        return {
            "schema": self.schema,
            "rule_id": TIMELINE_BASE_SEED_ACCOUNT_RULE_ID,
            "input_account_root": self.input_account_root,
            "base_statute_id": self.base_statute_id,
            "effective_seed_date": self.effective_seed_date,
            "enacted_seed_date": self.enacted_seed_date,
            "base_root": self.base_root,
            "seeded_address_root": self.seeded_address_root,
            "seeded_address_count": self.seeded_address_count,
            "title_root": self.title_root,
            "supplements_root": self.supplements_root,
            "label_normalization_root": self.label_normalization_root,
            "seed_status": self.seed_status,
            "account_root": self.account_root,
            "residuals": [residual.to_wire() for residual in self.residuals],
            "replay_authorized": self.replay_authorized,
        }


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelinePreExecutionObservation:
    """One joined, private account of the incumbent pre-transition subject.

    The carrier joins already-owned typed accounts; it does not plan, execute,
    materialize, or authorize anything.  ``footprint_status`` is deliberately
    explicit because this core slice has not yet proven a conservative
    read/write footprint for reuse claims.
    """

    input_account: TimelineCompilationInputAccount
    base_seed_account: TimelineBaseSeedAccount
    plan: TimelineCompilationPlan
    capture_status: Literal["available", "degraded", "unavailable"]
    population_disposition_status: Literal["complete", "degraded", "unavailable"]
    identity_status: Literal["complete", "partial", "unavailable"]
    dependency_account_status: Literal["complete", "degraded", "unavailable"]
    footprint_status: Literal["complete", "incomplete", "not_computed", "not_applicable"]
    planning_issue_status: Literal["none", "present"]
    execution_observation_status: Literal["not_observed"] = "not_observed"
    schema: str = TIMELINE_PREEXECUTION_OBSERVATION_SCHEMA
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        from lawvm.core.timeline_plan import TimelineCompilationPlan

        if type(self.input_account) is not TimelineCompilationInputAccount:
            raise TypeError(
                "TimelinePreExecutionObservation.input_account must be an exact "
                "TimelineCompilationInputAccount"
            )
        if type(self.base_seed_account) is not TimelineBaseSeedAccount:
            raise TypeError(
                "TimelinePreExecutionObservation.base_seed_account must be an exact "
                "TimelineBaseSeedAccount"
            )
        if type(self.plan) is not TimelineCompilationPlan:
            raise TypeError(
                "TimelinePreExecutionObservation.plan must be an exact "
                "TimelineCompilationPlan"
            )
        if self.schema != TIMELINE_PREEXECUTION_OBSERVATION_SCHEMA:
            raise ValueError("TimelinePreExecutionObservation.schema is not supported")
        if self.capture_status not in {"available", "degraded", "unavailable"}:
            raise ValueError("TimelinePreExecutionObservation.capture_status is not supported")
        if self.population_disposition_status not in {
            "complete",
            "degraded",
            "unavailable",
        }:
            raise ValueError(
                "TimelinePreExecutionObservation.population_disposition_status "
                "is not supported"
            )
        if self.identity_status not in {"complete", "partial", "unavailable"}:
            raise ValueError("TimelinePreExecutionObservation.identity_status is not supported")
        if self.dependency_account_status not in {"complete", "degraded", "unavailable"}:
            raise ValueError(
                "TimelinePreExecutionObservation.dependency_account_status "
                "is not supported"
            )
        if self.footprint_status not in {
            "complete",
            "incomplete",
            "not_computed",
            "not_applicable",
        }:
            raise ValueError(
                "TimelinePreExecutionObservation.footprint_status is not supported"
            )
        if self.planning_issue_status not in {"none", "present"}:
            raise ValueError(
                "TimelinePreExecutionObservation.planning_issue_status is not supported"
            )
        if self.execution_observation_status != "not_observed":
            raise ValueError(
                "TimelinePreExecutionObservation.execution_observation_status "
                "is fixed to not_observed"
            )
        if type(self.replay_authorized) is not bool or self.replay_authorized:
            raise ValueError(
                "TimelinePreExecutionObservation.replay_authorized is fixed false"
            )

    @property
    def observation_root(self) -> str:
        from lawvm.substrate.canonical_json import semantic_hash

        return semantic_hash(
            {
                "schema": self.schema,
                "input_account_root": self.input_account.account_root,
                "base_seed_account_root": self.base_seed_account.account_root,
                "plan_root": self.plan.observation_root,
                "capture_status": self.capture_status,
                "population_disposition_status": self.population_disposition_status,
                "identity_status": self.identity_status,
                "dependency_account_status": self.dependency_account_status,
                "footprint_status": self.footprint_status,
                "planning_issue_status": self.planning_issue_status,
                "execution_observation_status": self.execution_observation_status,
                "replay_authorized": self.replay_authorized,
            }
        )

    def to_wire(self) -> dict[str, WireValue]:
        return {
            "schema": self.schema,
            "rule_id": TIMELINE_PREEXECUTION_OBSERVATION_RULE_ID,
            "input_account": self.input_account.to_wire(),
            "base_seed_account": self.base_seed_account.to_wire(),
            "plan": self.plan.to_wire(),
            "capture_status": self.capture_status,
            "population_disposition_status": self.population_disposition_status,
            "identity_status": self.identity_status,
            "dependency_account_status": self.dependency_account_status,
            "footprint_status": self.footprint_status,
            "planning_issue_status": self.planning_issue_status,
            "execution_observation_status": self.execution_observation_status,
            "observation_root": self.observation_root,
            "replay_authorized": self.replay_authorized,
        }


def _normalize_string_tuple(field_name: str, value: JsonValue, *, dedupe: bool = False) -> tuple[str, ...]:
    """Normalize witness collections without splitting scalar strings."""
    if isinstance(value, str) or not isinstance(value, Iterable):
        raise TypeError(
            f"{field_name} must be an iterable of strings, not a string or scalar"
        )
    values = tuple(value)
    if any(not isinstance(item, str) for item in values):
        raise TypeError(f"{field_name} must contain strings")
    if dedupe:
        return tuple(sorted(set(values)))
    return tuple(sorted(values))


def _normalize_timelines(timelines: Mapping[LegalAddress, ProvisionTimeline]) -> Mapping[LegalAddress, ProvisionTimeline]:
    if not isinstance(timelines, Mapping):
        raise TypeError("timelines must be a mapping")
    normalized: dict[LegalAddress, ProvisionTimeline] = {}
    for address, timeline in timelines.items():
        if not isinstance(address, LegalAddress):
            raise TypeError("timeline keys must be LegalAddress")
        if not isinstance(timeline, ProvisionTimeline):
            raise TypeError("timeline values must be ProvisionTimeline")
        if timeline.address != address:
            raise ValueError("timeline address must match mapping key")
        normalized[address] = timeline
    return MappingProxyType(normalized)


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class MaterializationLineagePlan:
    """Typed PIT lineage plan chosen by a producer or caller."""

    mode: Literal["raw_with_migrations", "rekeyed_with_migrations", "rekeyed_only"]
    migration_events: tuple[MigrationEvent, ...] = ()

    def __post_init__(self) -> None:
        if self.mode not in _LINEAGE_PLAN_MODES:
            raise ValueError("MaterializationLineagePlan.mode is not supported")
        object.__setattr__(self, "migration_events", tuple(self.migration_events))
        if any(not isinstance(event, MigrationEvent) for event in self.migration_events):
            raise TypeError(
                "MaterializationLineagePlan.migration_events must contain MigrationEvent"
            )
        # D2 APPLY.LINEAGE_DAG_ACYCLICITY (§1.6 unstated migration / §2.8 lineage
        # identity): a cycle in the migration graph breaks materialization
        # convergence (`lineage_segments` would silently traverse it forever, only
        # masked by a visited-set). Reject at typed-carrier construction so the
        # production path (`materialize_pit_ex` builds the plan) surfaces the
        # invariant before quiet non-termination.
        try:
            assert_acyclic(self.migration_events)
        except LineageCycleError as exc:
            raise ValueError(
                "MaterializationLineagePlan.migration_events form a directed cycle; "
                "lineage resolution would not terminate. "
                f"Cycle events: {tuple(ev.event_id for ev in exc.cycle_events)}"
            ) from exc


class LineageCycleError(Exception):
    """Raised when migration events form a directed cycle in the lineage graph.

    A back-edge in ``from_address -> to_address`` edges means
    :func:`lineage_segments` resolution would not terminate. The audit
    discriminates a true cycle (a directed back-edge through the resolved
    graph) from reflexive ``from == to`` events, which are benign identity
    no-ops.
    """

    cycle_events: tuple[MigrationEvent, ...]

    def __init__(self, cycle_events: tuple[MigrationEvent, ...]) -> None:
        if not isinstance(cycle_events, tuple):
            raise TypeError("LineageCycleError.cycle_events must be a tuple")
        if not cycle_events:
            raise ValueError("LineageCycleError.cycle_events must be non-empty")
        if any(not isinstance(ev, MigrationEvent) for ev in cycle_events):
            raise TypeError("LineageCycleError.cycle_events must contain MigrationEvent")
        self.cycle_events = cycle_events
        super().__init__(
            "lineage migration events form a directed cycle: "
            + " -> ".join(ev.event_id for ev in cycle_events)
        )


def assert_acyclic(migration_events: tuple[MigrationEvent, ...]) -> None:
    """Raise :class:`LineageCycleError` if the migration-event graph has a cycle.

    Nodes are canonical :class:`LegalAddress` values keyed by the typed address
    itself; edges are non-degenerate ``MigrationEvent`` instances where
    ``from_address != to_address``.  Reflexive events (``from == to``) are
    ignored: a renumber-to-self is a benign identity no-op, not a cycle.

    Implements §1.6 (no unstated migration) and §2.8 (lineage/identity).  A
    cycle in the migration graph would make :func:`lineage_segments` resolution
    non-terminating without this guard; the typed carrier
    :class:`MaterializationLineagePlan` calls this in ``__post_init__`` so any
    production caller that builds a lineage plan fails loud at construction.
    """
    adjacency: dict[LegalAddress, list[MigrationEvent]] = {}
    for event in migration_events:
        if event.from_address == event.to_address:
            continue  # reflexive: benign identity no-op
        adjacency.setdefault(event.from_address, []).append(event)

    WHITE, GRAY, BLACK = 0, 1, 2
    color: dict[LegalAddress, int] = {}
    parent_edge: dict[LegalAddress, MigrationEvent] = {}

    def _visit(root: LegalAddress) -> tuple[MigrationEvent, ...] | None:
        # Iterative DFS; returns cycle events in chronological order if found.
        stack: list[tuple[LegalAddress, int]] = [(root, 0)]
        color[root] = GRAY
        while stack:
            node, idx = stack[-1]
            edges = adjacency[node] if node in adjacency else []
            if idx < len(edges):
                stack[-1] = (node, idx + 1)
                edge = edges[idx]
                target = edge.to_address
                target_color = color.get(target, WHITE)
                if target_color == GRAY:
                    # Back-edge: cycle.  Walk parent_edge back from `node` to
                    # `target`, collecting the cycle edges in chronological
                    # order: [target->...->node, node->target].
                    cycle: list[MigrationEvent] = []
                    walker = node
                    while walker != target:
                        p_edge = parent_edge.get(walker)
                        if p_edge is None:
                            break  # safety: should not happen, but don't hang
                        cycle.append(p_edge)
                        walker = p_edge.from_address
                    cycle.append(edge)  # closing back-edge
                    return tuple(cycle)
                if target_color == WHITE and target in adjacency:
                    color[target] = GRAY
                    parent_edge[target] = edge
                    stack.append((target, 0))
            else:
                color[node] = BLACK
                stack.pop()
        return None

    for root in adjacency:
        if color.get(root, WHITE) != WHITE:
            continue
        cycle = _visit(root)
        if cycle is not None:
            raise LineageCycleError(cycle)


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class MaterializationLineageDecision:
    """Typed PIT lineage decision coupling timeline source and execution plan."""

    timelines: Timelines
    timeline_source: Literal["raw", "rekeyed"]
    lineage_plan: MaterializationLineagePlan
    reason: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "timelines", _normalize_timelines(self.timelines))
        if self.timeline_source not in _LINEAGE_TIMELINE_SOURCES:
            raise ValueError("MaterializationLineageDecision.timeline_source is not supported")
        if not isinstance(self.lineage_plan, MaterializationLineagePlan):
            raise TypeError(
                "MaterializationLineageDecision.lineage_plan must be MaterializationLineagePlan"
            )
        if not isinstance(self.reason, str):
            raise TypeError("MaterializationLineageDecision.reason must be a string")

TimelineIssueKind = Literal[
    "ambiguous_suffix",
    "ambiguous_suffix_prefix",
    "temporal_authority_source_expires",
    "temporal_event_not_matched",
    "temporal_event_id_duplicate",
    "temporal_operation_identity_duplicate",
    "temporal_operation_identity_unaddressable",
    "temporal_group_event_conflict",
    "temporal_group_event_unmatched",
    "temporal_operation_selector_unmatched",
    "temporal_operation_selector_ambiguous",
    "temporal_operation_selector_conflict",
    "temporal_operation_selector_scope_mismatch",
    "temporal_operation_selector_supersession_mismatch",
    "unsupported_applicability_dimension",
    "skipped_contingent_unresolved",
    "excluded_authority_context",
    "ambiguous_missing_scope",
    "equal_rank_same_source_selection_conflict",
    "cross_source_same_moment_selection_conflict",
    "ambiguous_migration_branch",
    "ambiguous_projection_collision",
    "empty_same_day_interval",
    # Base-less PIT reconstruction can still produce a legal-state tree, but
    # the resulting statute container has no source identity. Keep the
    # compatibility placeholder visible as an observation rather than letting
    # ``unknown/unknown`` masquerade as an authoritative statute id.
    "missing_materialization_base_identity",
    "missing_operation_date",
    "missing_renumber_destination",
    "missing_renumber_source",
    "range_migration_payload_forbidden",
    "range_migration_source_missing",
    "range_migration_destination_occupied",
    "renumber_destination_payload_root_mismatch",
    "renumber_source_bound_from_active_ancestor",
    "renumber_source_shadowed_by_active_ancestor",
    "renumber_text_split_preimage_gap",
    "renumber_source_bound_from_migration_history",
    "same_moment_target_version_dependency_applied",
    "same_moment_target_version_dependency_new_insert_independent",
    "same_moment_target_version_dependency_ambiguous",
    "same_moment_target_version_dependency_cycle",
    "same_moment_target_version_dependency_missing",
    "same_moment_target_version_dependency_producer_unproved",
    "same_moment_target_version_dependency_unsupported",
    "same_moment_target_version_dependency_withheld",
    "missing_insert_payload",
    "missing_replace_payload",
    "missing_replace_target",
    "target_bound_from_active_ancestor",
    "schedule_root_presentation_alias_bound",
    "same_wave_migration_destination_bound",
    "same_wave_renumber_transit_lineage_selected",
    "same_wave_renumber_vacated_destination_selected",
    "unsupported_facet_target",
    "unsupported_text_action",
    "duplicate_normalized_sibling_override",
    "duplicate_base_address_descendant_overlay",
    "duplicate_selected_address_descendant_overlay",
    "duplicate_selected_child_replaced_by_exact_child_overlay",
    "duplicate_sparse_overlay_child_ambiguous",
    "duplicate_sparse_overlay_unlabeled_child_ambiguous",
    "duplicate_same_label_child_valid_temporal_overlay",
    "duplicate_same_label_child_migration_collision",
    "duplicate_same_label_child_carried_continuity",
    "duplicate_same_label_child_stale_source_shadow",
    "duplicate_same_label_child_unresolved",
    # D7 / LS-23 COMMENCEMENT.EFFECT_TOTALITY: an op reached compile-timelines
    # without a matching commence/revive TemporalEvent and without a
    # pending/unresolved/manual-frontier classification. Mirrors the
    # registry code COMMENCEMENT.OP_WITHOUT_TEMPORAL_AUTHORIZATION; surfaced
    # as a TimelineIssue here so a compile_timelines consumer that does not
    # route PhaseResult.Observations still sees it on the issue_sink.
    "commencement_op_without_temporal_authorization",
    # D8 OVERLAY.DEFAULT_EFFECT_EXECUTION_AUTHORIZATION_FALSE: an overlay-tagged IRNode
    # carrying effect_execution_authorization=True reached compile_timelines without a
    # matching typed ExecutionAuthorization promotion event (§2.10
    # deterministic-firewall breach). Mirrors the D7-commencement TimelineIssue
    # discipline: the audit emits Observations only; this TimelineIssue value
    # routes the breach to consumers that don't read PhaseResult.Observations
    # so a strict-profile consumer can flip the strict_fail finding to a
    # strict barrier.
    "overlay_unauthorized_promotion",
    "temporary_expiry_presence_account_invalid",
    "selected_absence_missing_replay_origin",
    "selected_absence_unchecked_replay_origin",
    "selected_absence_missing_source_witness",
    "selected_absence_operation_context_missing",
    "selected_absence_compile_context_mismatch",
    "selected_absence_write_binding_mismatch",
    "selected_absence_operation_occurrence_mismatch",
    "selected_absence_migration_evidence_missing",
    "selected_absence_non_repeal_origin",
    "selected_absence_replay_origin_target_mismatch",
]


MaterializationStatus = Literal[
    "materialized",
    "degraded_missing_scope",
    "degraded_timeline_issues",
]

_TIMELINE_ISSUE_KINDS = frozenset(get_args(TimelineIssueKind))
_MATERIALIZATION_STATUSES = frozenset(get_args(MaterializationStatus))
_MATERIALIZATION_QUERY_TYPES = frozenset({"governing", "in_force"})
MATERIALIZATION_MISSING_SCOPE_RESIDUAL_REASON = (
    "materialization_degraded_missing_scope"
)
MATERIALIZATION_MISSING_COVERAGE_RESIDUAL_REASON = (
    "materialization_missing_coverage_certificate"
)


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class MaterializationCoverage:
    """Positive certificate summarizing one PIT materialization decision."""

    as_of: str
    query_type: Literal["governing", "in_force"]
    territory: str | None = None
    selected_address_count: int = 0
    ambiguous_address_count: int = 0
    required_dimensions: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.as_of, str) or not self.as_of:
            raise ValueError("MaterializationCoverage.as_of must be a non-empty string")
        if not isinstance(self.query_type, str) or not self.query_type:
            raise ValueError("MaterializationCoverage.query_type must be a non-empty string")
        if self.query_type not in _MATERIALIZATION_QUERY_TYPES:
            raise ValueError("MaterializationCoverage.query_type is not supported")
        validate_selection_query(as_of=self.as_of, query_type=self.query_type)
        if self.territory is not None and not isinstance(self.territory, str):
            raise TypeError("MaterializationCoverage.territory must be a string or None")
        if type(self.selected_address_count) is not int:
            raise TypeError("MaterializationCoverage.selected_address_count must be an integer")
        if type(self.ambiguous_address_count) is not int:
            raise TypeError("MaterializationCoverage.ambiguous_address_count must be an integer")
        if self.selected_address_count < 0:
            raise ValueError("MaterializationCoverage.selected_address_count must be non-negative")
        if self.ambiguous_address_count < 0:
            raise ValueError("MaterializationCoverage.ambiguous_address_count must be non-negative")
        if isinstance(self.required_dimensions, str):
            raise TypeError(
                "MaterializationCoverage.required_dimensions must be an iterable of strings, "
                "not a string"
            )
        object.__setattr__(self, "required_dimensions", tuple(self.required_dimensions))
        if any(not isinstance(dimension, str) or not dimension for dimension in self.required_dimensions):
            raise ValueError("MaterializationCoverage.required_dimensions must contain strings")
        if len(set(self.required_dimensions)) != len(self.required_dimensions):
            raise ValueError(
                "MaterializationCoverage.required_dimensions must have unique dimensions"
            )


def _address_wire_path(address: LegalAddress | None) -> tuple[dict[str, str], ...]:
    if address is None:
        return ()
    return tuple({"kind": kind, "label": label} for kind, label in address.path)


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineIssue:
    """Typed diagnostic emitted while compiling timelines."""

    kind: TimelineIssueKind
    message: str
    address: LegalAddress | None = None
    source_statute: str = ""
    witness_event_ids: tuple[str, ...] = ()
    witness_source_statutes: tuple[str, ...] = ()
    witness_execution_dates: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.kind not in _TIMELINE_ISSUE_KINDS:
            raise ValueError("TimelineIssue.kind is not supported")
        if not isinstance(self.message, str) or not self.message:
            raise ValueError("TimelineIssue.message must be a non-empty string")
        if self.address is not None and not isinstance(self.address, LegalAddress):
            raise TypeError("TimelineIssue.address must be LegalAddress or None")
        if not isinstance(self.source_statute, str):
            raise TypeError("TimelineIssue.source_statute must be a string")
        object.__setattr__(
            self,
            "witness_event_ids",
            _normalize_string_tuple(
                "TimelineIssue.witness_event_ids",
                self.witness_event_ids,
            ),
        )
        object.__setattr__(
            self,
            "witness_source_statutes",
            _normalize_string_tuple(
                "TimelineIssue.witness_source_statutes",
                self.witness_source_statutes,
                dedupe=True,
            ),
        )
        object.__setattr__(
            self,
            "witness_execution_dates",
            _normalize_string_tuple(
                "TimelineIssue.witness_execution_dates",
                self.witness_execution_dates,
                dedupe=True,
            ),
        )

    @property
    def rule_id(self) -> str:
        """Stable rule/finding identifier for persisted timeline evidence."""
        return f"timeline.{self.kind}"

    @property
    def phase(self) -> Literal["timeline"]:
        return "timeline"

    @property
    def blocking(self) -> bool:
        """Timeline issues represent unproven timeline execution in strict mode."""
        if self.kind in {
            "empty_same_day_interval",
            "renumber_source_bound_from_active_ancestor",
            "renumber_source_shadowed_by_active_ancestor",
            "renumber_source_bound_from_migration_history",
            "target_bound_from_active_ancestor",
            "same_moment_target_version_dependency_applied",
            "same_moment_target_version_dependency_new_insert_independent",
            "same_wave_migration_destination_bound",
            "same_wave_renumber_transit_lineage_selected",
            "same_wave_renumber_vacated_destination_selected",
            "missing_materialization_base_identity",
        }:
            return False
        return True

    @property
    def strict_disposition(self) -> Literal["block", "record"]:
        return "block" if self.blocking else "record"

    @property
    def quirks_disposition(self) -> QuirksDisposition:
        return QuirksDisposition.RECORD

    def to_jsonable_dict(self) -> dict[str, WireValue]:
        """Return the stable wire shape for this timeline issue."""
        return {
            "kind": self.kind,
            "rule_id": self.rule_id,
            "phase": self.phase,
            "message": self.message,
            "address": to_wire_jsonable(_address_wire_path(self.address)),
            "source_statute": self.source_statute,
            "witness_event_ids": to_wire_jsonable(self.witness_event_ids),
            "witness_source_statutes": to_wire_jsonable(self.witness_source_statutes),
            "witness_execution_dates": to_wire_jsonable(self.witness_execution_dates),
            "blocking": self.blocking,
            "strict_disposition": self.strict_disposition,
            "quirks_disposition": self.quirks_disposition,
        }


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineIssueFindingDetail:
    """Typed projection carrier for one ``TimelineIssue`` finding.

    ``TimelineIssue`` owns the timeline diagnostic semantics.  This wrapper
    owns the TIME finding projection boundary so the producer does not pass an
    untyped detail mapping directly into ``Finding``.  It is intentionally
    evidence-only: projecting a timeline issue cannot grant replay authority
    or alter the issue's blocking/severity decision.
    """

    issue: TimelineIssue

    def __post_init__(self) -> None:
        if type(self.issue) is not TimelineIssue:
            raise TypeError("TimelineIssueFindingDetail.issue must be TimelineIssue")

    def _to_jsonable(self) -> dict[str, WireValue]:
        """Project the established timeline finding detail without mutation.

        The projection is deliberately private: it is a compatibility wire
        mapping for the legacy ``Finding.detail`` boundary, not a second
        public semantic carrier.
        """
        return self.issue.to_jsonable_dict()


def timeline_issue_to_finding(issue: TimelineIssue) -> Finding:
    """Project one timeline issue into the governed finding ledger shape.

    Timeline issues are execution diagnostics, not compile-time findings stored
    on ``CompileDossier``. Report/tool boundaries can use this projection when
    they need one unified evidence surface.
    """

    if issue.kind == "empty_same_day_interval":
        kind = "TIME.EMPTY_SAME_DAY_INTERVAL"
        role = OBSERVATION_ROLE
    elif issue.kind == "missing_materialization_base_identity":
        kind = "TIME.MATERIALIZATION_BASE_IDENTITY_MISSING"
        role = OBSERVATION_ROLE
    elif issue.kind == "same_wave_migration_destination_bound":
        kind = "TIME.SAME_WAVE_MIGRATION_DESTINATION_BOUND"
        role = OBSERVATION_ROLE
    elif issue.kind == "same_wave_renumber_transit_lineage_selected":
        kind = "TIME.SAME_WAVE_RENUMBER_TRANSIT_LINEAGE_SELECTED"
        role = OBSERVATION_ROLE
    elif issue.kind == "same_wave_renumber_vacated_destination_selected":
        kind = "TIME.SAME_WAVE_RENUMBER_VACATED_DESTINATION_SELECTED"
        role = OBSERVATION_ROLE
    elif issue.kind == "renumber_source_bound_from_active_ancestor":
        kind = "TIME.RENUMBER_SOURCE_BOUND_FROM_ACTIVE_ANCESTOR"
        role = OBSERVATION_ROLE
    elif issue.kind == "renumber_source_shadowed_by_active_ancestor":
        kind = "TIME.RENUMBER_SOURCE_SHADOWED_BY_ACTIVE_ANCESTOR"
        role = OBSERVATION_ROLE
    elif issue.kind == "renumber_source_bound_from_migration_history":
        kind = "TIME.RENUMBER_SOURCE_BOUND_FROM_MIGRATION_HISTORY"
        role = OBSERVATION_ROLE
    elif issue.kind == "target_bound_from_active_ancestor":
        kind = "TIME.TARGET_BOUND_FROM_ACTIVE_ANCESTOR"
        role = OBSERVATION_ROLE
    elif issue.kind == "renumber_destination_payload_root_mismatch":
        kind = "TIME.RENUMBER_DESTINATION_PAYLOAD_ROOT_MISMATCH"
        role = "violation"
    elif issue.kind == "same_moment_target_version_dependency_applied":
        kind = "TIME.SAME_MOMENT_TARGET_VERSION_DEPENDENCY_APPLIED"
        role = OBSERVATION_ROLE
    elif issue.kind == "same_moment_target_version_dependency_new_insert_independent":
        kind = "TIME.SAME_MOMENT_TARGET_VERSION_DEPENDENCY_NEW_INSERT_INDEPENDENT"
        role = OBSERVATION_ROLE
    else:
        kind = "TIME.TIMELINE_EXECUTION_ISSUE"
        role = OBLIGATION_ROLE
    return Finding(
        kind=kind,
        role=role,
        stage=issue.phase,
        source_statute=issue.source_statute,
        blocking=issue.blocking,
        detail=TimelineIssueFindingDetail(issue=issue)._to_jsonable(),
    )


def timeline_issues_to_findings(issues: tuple[TimelineIssue, ...]) -> tuple[Finding, ...]:
    """Project timeline issues into findings, preserving issue order."""

    return tuple(timeline_issue_to_finding(issue) for issue in issues)


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TombstoneRecord:
    """Typed tombstone for an address whose selected PIT version is a sourced repeal.

    A tombstone is a materialization-time absence with an underlying repeal op:
    the address's selected version at the PIT ``as_of`` carries ``content=None``
    (the silent placeholder) AND a sourced repeal (``version.source`` is set, so
    the absence traces to a statute — never a base-state artifact). The IR tree
    produced by :func:`materialize_pit` drops such an address silently; this
    carrier surfaces each dropped address with metadata so a projection surface
    (``lawvm show`` / ``lawvm dump``) can render the tombstone inline at its
    target position rather than letting over-repeal stay invisible
    (AGENTS.md §0 — over-repeal visibility).

    The carrier is *evidence*, not legal state: surfacing a tombstone here never
    re-mints the address in the IR tree.  For a repeal disposition, ``op_id`` is
    copied from the exact non-empty :class:`ProvisionWriteOrigin` admitted at
    the pre-materialization boundary; an empty id therefore cannot authorize or
    project a repeal tombstone.

    ``disposition`` distinguishes the two ways an address becomes a §0
    accounted-for absence: ``"repeal"`` (default) is the classic sourced repeal —
    a selected version carries ``content=None`` (the silent repeal placeholder).
    ``"temporary_expiry"`` is the lifecycle absence of a provision that was
    inserted as a ``variant_kind="temporary"`` version with an explicit
    ``expires`` date now in the past and was NEVER repealed: the active-version
    selector returns ``None`` so no repeal placeholder exists, yet the provision
    has silently dropped out of the materialized state. Both dispositions surface
    here so over-repeal AND sunset-expiry are equally visible (AGENTS.md §0); the
    distinction lets a projection render "kumottu" vs "määräaikainen — vanhentunut".
    """

    address: LegalAddress
    kind: str
    label: str
    source_statute: str
    effective: str = ""
    enacted: str = ""
    variant_kind: Literal["permanent", "temporary"] = "permanent"
    op_id: str = ""
    disposition: Literal["repeal", "temporary_expiry"] = "repeal"

    def __post_init__(self) -> None:
        if not isinstance(self.address, LegalAddress):
            raise TypeError("TombstoneRecord.address must be a LegalAddress")
        if not self.address.path:
            raise ValueError("TombstoneRecord.address must have a non-empty path")
        _require_choice(self.kind, _IR_NODE_KIND_VALUES, "TombstoneRecord.kind")
        _require_text(self.label, "TombstoneRecord.label", allow_empty=True)
        if not self.label and self.kind not in _UNLABELED_IR_NODE_KIND_VALUES:
            raise ValueError(
                "TombstoneRecord.label may be empty only for an intrinsically "
                "unlabeled IR node kind"
            )
        leaf_kind, leaf_label = self.address.path[-1]
        if self.kind != leaf_kind or self.label != leaf_label:
            raise ValueError(
                "TombstoneRecord kind/label must match the address leaf "
                f"({leaf_kind!r}, {leaf_label!r})"
            )
        _require_text(self.source_statute, "TombstoneRecord.source_statute")
        for field_name, value in (
            ("effective", self.effective),
            ("enacted", self.enacted),
            ("op_id", self.op_id),
        ):
            _require_text(value, f"TombstoneRecord.{field_name}", allow_empty=True)
        _require_choice(
            self.variant_kind,
            _TOMBSTONE_VARIANT_KINDS,
            "TombstoneRecord.variant_kind",
        )
        _require_choice(
            self.disposition,
            _TOMBSTONE_DISPOSITIONS,
            "TombstoneRecord.disposition",
        )

    def to_jsonable_dict(self) -> dict[str, WireValue]:
        """Return the complete wire representation of this typed absence.

        Tombstones are evidence for materialization-time absences, not nodes in
        the legal-state tree.  They nevertheless belong in every durable
        materialization artifact: omitting one at this boundary would make a
        sourced repeal or temporary expiry indistinguishable from an
        unaccounted drop.
        """
        return {
            "address": to_wire_jsonable(_address_wire_path(self.address)),
            "kind": self.kind,
            "label": self.label,
            "source_statute": self.source_statute,
            "effective": self.effective,
            "enacted": self.enacted,
            "variant_kind": self.variant_kind,
            "op_id": self.op_id,
            "disposition": self.disposition,
        }


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class MaterializationResult:
    """Explicit PIT materialization result with degradation metadata."""

    materialization_status: MaterializationStatus
    statute: IRStatute
    required_dimensions: tuple[str, ...] = ()
    ambiguous_addresses: tuple[LegalAddress, ...] = ()
    issues: tuple[TimelineIssue, ...] = ()
    certificate: MaterializationCoverage | None = None
    # Sourced-repeal tombstones dropped from the materialized IR tree. Each
    # record is an address whose selected version at PIT ``as_of`` carries
    # ``content=None`` and a sourced repeal (AGENTS.md §0 — over-repeal
    # visibility). Surfaced as additive evidence so projections can render the
    # tombstone inline at the target address's position; never re-mints the
    # address in the IR tree.
    tombstones: tuple["TombstoneRecord", ...] = ()
    # Internal typed evidence for temporary-expiry absences.  Optional keeps
    # the legacy wire shape unchanged when no candidate was selected.
    temporary_expiry_presence_account: "TemporaryExpiryPresenceAccount | None" = None  # pep649-forward-ref: import cycle with temporary_expiry_presence

    def __post_init__(self) -> None:
        if self.materialization_status not in _MATERIALIZATION_STATUSES:
            raise ValueError("MaterializationResult.materialization_status is not supported")
        if not isinstance(self.statute, IRStatute):
            raise TypeError("MaterializationResult.statute must be IRStatute")
        if isinstance(self.required_dimensions, str):
            raise TypeError(
                "MaterializationResult.required_dimensions must be an iterable of strings, "
                "not a string"
            )
        object.__setattr__(self, "required_dimensions", tuple(self.required_dimensions))
        if any(not isinstance(dimension, str) or not dimension for dimension in self.required_dimensions):
            raise ValueError("MaterializationResult.required_dimensions must contain strings")
        if len(set(self.required_dimensions)) != len(self.required_dimensions):
            raise ValueError(
                "MaterializationResult.required_dimensions must have unique dimensions"
            )
        object.__setattr__(self, "ambiguous_addresses", tuple(self.ambiguous_addresses))
        if any(not isinstance(address, LegalAddress) for address in self.ambiguous_addresses):
            raise TypeError("MaterializationResult.ambiguous_addresses must contain LegalAddress")
        if len(set(self.ambiguous_addresses)) != len(self.ambiguous_addresses):
            raise ValueError(
                "MaterializationResult.ambiguous_addresses must have unique addresses"
            )
        object.__setattr__(self, "issues", tuple(self.issues))
        if any(not isinstance(issue, TimelineIssue) for issue in self.issues):
            raise TypeError("MaterializationResult.issues must contain TimelineIssue")
        if self.certificate is not None and not isinstance(
            self.certificate, MaterializationCoverage
        ):
            raise TypeError("MaterializationResult.certificate must be MaterializationCoverage or None")
        object.__setattr__(self, "tombstones", tuple(self.tombstones))
        if any(not isinstance(tomb, TombstoneRecord) for tomb in self.tombstones):
            raise TypeError("MaterializationResult.tombstones must contain TombstoneRecord")
        if self.temporary_expiry_presence_account is not None:
            from lawvm.core.temporary_expiry_presence import TemporaryExpiryPresenceAccount

            if not isinstance(
                self.temporary_expiry_presence_account,
                TemporaryExpiryPresenceAccount,
            ):
                raise TypeError(
                    "MaterializationResult.temporary_expiry_presence_account must be "
                    "TemporaryExpiryPresenceAccount or None"
                )
        tombstone_addresses = tuple(tomb.address for tomb in self.tombstones)
        if len(set(tombstone_addresses)) != len(tombstone_addresses):
            raise ValueError("MaterializationResult.tombstones must have unique addresses")

        blocking_issues = tuple(issue for issue in self.issues if issue.blocking)
        if self.materialization_status == "materialized" and blocking_issues:
            raise ValueError("MaterializationResult materialized status cannot carry blocking issues")
        if (
            self.materialization_status == "degraded_missing_scope"
            and not self.required_dimensions
            and not self.ambiguous_addresses
        ):
            raise ValueError("MaterializationResult degraded_missing_scope requires required_dimensions")
        if self.materialization_status == "degraded_timeline_issues" and not blocking_issues:
            raise ValueError("MaterializationResult degraded_timeline_issues requires blocking issues")
        if self.certificate is not None:
            if self.certificate.ambiguous_address_count != len(self.ambiguous_addresses):
                raise ValueError(
                    "MaterializationResult certificate ambiguous_address_count "
                    "must match ambiguous_addresses"
                )
            if self.certificate.required_dimensions != self.required_dimensions:
                raise ValueError(
                    "MaterializationResult certificate required_dimensions "
                    "must match result required_dimensions"
                )

    @property
    def is_degraded(self) -> bool:
        return self.materialization_status != "materialized"

    def to_wire_artifact(
        self,
        *,
        producer: str = "lawvm.core.timeline",
        version: str = "1",
    ) -> TransportEnvelope[dict[str, JsonValue]]:
        """Wrap the PIT materialization account in a non-reliance transport envelope."""
        blockers = tuple(issue.rule_id for issue in self.issues if issue.blocking)
        account_blockers: list[str] = []
        if self.materialization_status == "degraded_missing_scope":
            account_blockers.append(MATERIALIZATION_MISSING_SCOPE_RESIDUAL_REASON)
        if self.certificate is None:
            # The wire artifact must not claim completion when its selected
            # address denominator was never certified.  Keep the same stable
            # residual rule used by the StageResult adapter so all output waists
            # fail closed consistently.
            account_blockers.append(
                MATERIALIZATION_MISSING_COVERAGE_RESIDUAL_REASON
            )
        blockers = (*account_blockers, *blockers)
        status = ProcessingStatus(kind="partial", blockers=blockers) if blockers else ProcessingStatus(kind="complete")
        certificate_payload: dict[str, JsonValue] | None = None
        if self.certificate is not None:
            certificate_payload = {
                "as_of": self.certificate.as_of,
                "query_type": self.certificate.query_type,
                "territory": self.certificate.territory,
                "selected_address_count": self.certificate.selected_address_count,
                "ambiguous_address_count": self.certificate.ambiguous_address_count,
                "required_dimensions": self.certificate.required_dimensions,
            }
        return TransportEnvelope(
            schema="lawvm.materialization_result",
            producer=producer,
            version=version,
            payload={
                "materialization_status": self.materialization_status,
                "statute_id": self.statute.statute_id,
                "required_dimensions": self.required_dimensions,
                "ambiguous_addresses": tuple(
                    _address_wire_path(address) for address in self.ambiguous_addresses
                ),
                "issues": tuple(issue.to_jsonable_dict() for issue in self.issues),
                "certificate": certificate_payload,
                "tombstones": tuple(
                    tombstone.to_jsonable_dict() for tombstone in self.tombstones
                ),
            },
            processing_status=status,
        )


def materialization_result_to_stage_account(
    result: MaterializationResult,
    *,
    compilation_issues: tuple[TimelineIssue, ...] = (),
) -> StageResult[IRStatute]:
    """Project a :class:`MaterializationResult` onto the canonical stage contract.

    This is the StageResult-endgame adapter for the timeline/materialization
    waist (program spine ). The PIT
    materialization already computes the rich account
    (:class:`MaterializationCoverage` + typed :class:`TimelineIssue` issues +
    ambiguous addresses); ``compilation_issues`` carries diagnostics emitted
    by the timeline compiler that produced the input timelines. This surfaces
    that complete account on a
    ``StageResult[IRStatute]`` instead of discarding everything but
    ``result.statute``.

    The four-class coverage partition (``unit="addresses"``):

      * ``owned`` = selected (cleanly materialized) addresses;
      * ``residual`` = ambiguous addresses (a typed frontier, not a failure);
      * ``violation`` = BLOCKING timeline issues + (1 when the status is
        ``degraded_missing_scope``) — the genuine unowned-signal failure class.
        A ``degraded_missing_scope`` status (which carries ``required_dimensions``)
        is itself a violation: a PIT selection the engine could not resolve
        without explicit scope.
      * ``total`` = ``owned + residual + violation`` so the four classes
        partition exactly (``is_partition`` holds); ``totality_claimed`` is True.

    The blocking signal is carried REDUNDANTLY in ``coverage.violation`` (the
    branch the certificate dossier asserts) AND a blocking ``unowned_violation``
    residual, so a consumer can branch on either without re-deriving it.

    Residuals: one blocking ``unowned_violation`` residual when the status is
    ``degraded_missing_scope`` (so the incompleteness forbids a clean claim, per
    the §LEDGER requirement), plus one non-blocking ``typed_residual`` per
    ambiguous address (the tag-don't-guess frontier). Findings reuse the ready
    :func:`timeline_issues_to_findings` projection. Evidence/authority stay at
    the identity defaults — materialization mints no new source identity and
    carries no replay authority (Pro §3.A / §8 authority firewall).
    """

    if any(not isinstance(issue, TimelineIssue) for issue in compilation_issues):
        raise TypeError(
            "materialization_result_to_stage_account.compilation_issues "
            "must contain TimelineIssue"
        )
    issues = (*tuple(compilation_issues), *result.issues)
    certificate = result.certificate
    missing_certificate = certificate is None
    selected = certificate.selected_address_count if certificate is not None else 0
    ambiguous = len(result.ambiguous_addresses)
    blocking_issue_count = sum(1 for issue in issues if issue.blocking)
    degraded_missing_scope = result.materialization_status == "degraded_missing_scope"
    # A missing-scope degradation is itself an unowned-signal violation even when
    # it emits no blocking timeline issue (the missing dimension is the signal).
    # A missing coverage certificate is likewise a blocking accounting residual:
    # without the producer's selected-address denominator, treating the result as
    # zero-selected would silently turn an incomplete account into a clean one.
    violation = (
        blocking_issue_count
        + (1 if degraded_missing_scope else 0)
        + (1 if missing_certificate else 0)
    )

    coverage = CoverageCertificate(
        unit="addresses",
        total=selected + ambiguous + violation,
        owned=selected,
        residual=ambiguous,
        violation=violation,
        # The certificate owns the denominator.  If it is absent, preserve the
        # known residual/violation rows but explicitly withhold a totality claim.
        totality_claimed=not missing_certificate,
    )

    residuals: list[Residual] = []
    for issue in issues:
        if not issue.blocking:
            continue
        residuals.append(
            Residual(
                kind="unowned_violation",
                reason=issue.rule_id,
                scope=(
                    str(issue.address)
                    if issue.address is not None
                    else issue.source_statute or result.statute.statute_id
                ),
                text=issue.message,
                blocking=True,
            )
        )
    if degraded_missing_scope:
        residuals.append(
            Residual(
                kind="unowned_violation",
                reason=MATERIALIZATION_MISSING_SCOPE_RESIDUAL_REASON,
                scope=result.statute.statute_id,
                text=(
                    "PIT selection degraded by missing scope: "
                    f"{', '.join(result.required_dimensions)}"
                ),
                blocking=True,
            )
        )
    if missing_certificate:
        residuals.append(
            Residual(
                kind="unowned_violation",
                reason=MATERIALIZATION_MISSING_COVERAGE_RESIDUAL_REASON,
                scope=result.statute.statute_id,
                text=(
                    "Materialization result has no coverage certificate; "
                    "selected-address accounting is unavailable."
                ),
                blocking=True,
            )
        )
    for address in result.ambiguous_addresses:
        residuals.append(
            Residual(
                kind="typed_residual",
                reason="ambiguous_address",
                scope=str(address),
                blocking=False,
            )
        )

    return StageResult(
        value=result.statute,
        evidence=EMPTY_EVIDENCE,
        residuals=tuple(residuals),
        findings=timeline_issues_to_findings(issues),
        coverage=coverage,
        authority=NEUTRAL_AUTHORITY,
    )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineCompilationResult:
    """Explicit compile_timelines result with typed diagnostics."""

    timelines: Timelines
    issues: tuple[TimelineIssue, ...] = ()
    input_account: TimelineCompilationInputAccount | None = None
    # Private context used only when a downstream materializer is expected to
    # admit a selected ``content=None`` write.  It is intentionally omitted
    # from every durable artifact and never carries replay authority.
    absence_admission_context: TimelineAbsenceAdmissionContext | None = None
    # Private Q2 prerequisite.  This is retained only for opt-in plan
    # observation and is intentionally omitted from the durable artifact.
    base_seed_account: TimelineBaseSeedAccount | None = None
    # Joined private Q2 observation; omitted from the durable artifact.
    preexecution_observation: TimelinePreExecutionObservation | None = None
    # Observation-only TM-1B projection.  The incumbent timeline loop remains
    # the sole planner/executor; this carrier is populated only by an explicit
    # diagnostic observer and is intentionally absent from the durable result
    # artifact below.
    timeline_plan: TimelineCompilationPlan | None = None
    version_index_account: TimelineVersionIndexAccount | None = None
    # Packet B (`A-34` scopes 1-3) canonical complete owners.  Always
    # populated by ``compile_timelines_ex`` regardless of ``include_plan``
    # or which legacy sinks a caller requests (`B2-2`, `B2-3`); internal,
    # unserialized, and intentionally omitted from the durable artifact
    # below.
    complete_history_input_account: TimelineCompleteHistoryInputAccount | None = None
    complete_version_index_account: TimelineCompleteVersionIndexAccount | None = None
    produced_version_ledger: "TimelineProducedVersionLedger | None" = None
    join_populations: "TimelineProducedVersionJoinPopulations | None" = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "timelines", _normalize_timelines(self.timelines))
        object.__setattr__(self, "issues", tuple(self.issues))
        if any(not isinstance(issue, TimelineIssue) for issue in self.issues):
            raise TypeError("TimelineCompilationResult.issues must contain TimelineIssue")
        if self.input_account is not None and type(self.input_account) is not TimelineCompilationInputAccount:
            raise TypeError(
                "TimelineCompilationResult.input_account must contain an exact "
                "TimelineCompilationInputAccount or None"
            )
        if self.absence_admission_context is not None and type(
            self.absence_admission_context
        ) is not TimelineAbsenceAdmissionContext:
            raise TypeError(
                "TimelineCompilationResult.absence_admission_context must contain "
                "an exact TimelineAbsenceAdmissionContext or None"
            )
        if self.absence_admission_context is not None:
            if self.input_account is None:
                raise ValueError(
                    "TimelineCompilationResult.absence_admission_context requires "
                    "the input account"
                )
            if self.absence_admission_context.input_account is not self.input_account:
                raise ValueError(
                    "TimelineCompilationResult.absence_admission_context must join "
                    "the exact result-owned input account"
                )
        if self.base_seed_account is not None and type(self.base_seed_account) is not TimelineBaseSeedAccount:
            raise TypeError(
                "TimelineCompilationResult.base_seed_account must contain an exact "
                "TimelineBaseSeedAccount or None"
            )
        if (
            self.preexecution_observation is not None
            and type(self.preexecution_observation) is not TimelinePreExecutionObservation
        ):
            raise TypeError(
                "TimelineCompilationResult.preexecution_observation must contain an "
                "exact TimelinePreExecutionObservation or None"
            )
        if self.preexecution_observation is not None:
            if self.input_account is None or self.base_seed_account is None or self.timeline_plan is None:
                raise ValueError(
                    "TimelineCompilationResult.preexecution_observation requires "
                    "the exact input, base-seed, and plan carriers"
                )
            if (
                self.preexecution_observation.input_account is not self.input_account
                or self.preexecution_observation.base_seed_account is not self.base_seed_account
                or self.preexecution_observation.plan is not self.timeline_plan
            ):
                raise ValueError(
                    "TimelineCompilationResult.preexecution_observation must join "
                    "the exact result-owned carriers"
                )
        if self.timeline_plan is not None:
            from lawvm.core.timeline_plan import TimelineCompilationPlan

            if type(self.timeline_plan) is not TimelineCompilationPlan:
                raise TypeError(
                    "TimelineCompilationResult.timeline_plan must contain an exact "
                    "TimelineCompilationPlan or None"
                )
        if self.version_index_account is not None:
            from lawvm.core.timeline_occurrence import TimelineVersionIndexAccount

            if type(self.version_index_account) is not TimelineVersionIndexAccount:
                raise TypeError(
                    "TimelineCompilationResult.version_index_account must contain "
                    "an exact TimelineVersionIndexAccount or None"
                )
        if (
            self.complete_history_input_account is not None
            and type(self.complete_history_input_account)
            is not TimelineCompleteHistoryInputAccount
        ):
            raise TypeError(
                "TimelineCompilationResult.complete_history_input_account must "
                "contain an exact TimelineCompleteHistoryInputAccount or None"
            )
        if self.complete_history_input_account is not None:
            if self.input_account is None:
                raise ValueError(
                    "TimelineCompilationResult.complete_history_input_account "
                    "requires the exact result-owned input account"
                )
            if (
                self.complete_history_input_account.legacy_input_account
                is not self.input_account
            ):
                raise ValueError(
                    "TimelineCompilationResult.complete_history_input_account "
                    "must join the exact result-owned input account"
                )
        if (
            self.complete_version_index_account is not None
            and type(self.complete_version_index_account)
            is not TimelineCompleteVersionIndexAccount
        ):
            raise TypeError(
                "TimelineCompilationResult.complete_version_index_account must "
                "contain an exact TimelineCompleteVersionIndexAccount or None"
            )
        if self.complete_version_index_account is not None:
            if self.version_index_account is None:
                raise ValueError(
                    "TimelineCompilationResult.complete_version_index_account "
                    "requires the exact result-owned version index account"
                )
            if (
                self.complete_version_index_account.legacy_index_account
                is not self.version_index_account
            ):
                raise ValueError(
                    "TimelineCompilationResult.complete_version_index_account "
                    "must join the exact result-owned version index account"
                )
            if self.complete_history_input_account is not None and (
                self.complete_version_index_account.complete_history_input_root
                != self.complete_history_input_account.account_root
            ):
                raise ValueError(
                    "TimelineCompilationResult.complete_version_index_account "
                    "must bind the exact complete-history-input account root"
                )
        if self.produced_version_ledger is not None:
            from lawvm.core.timeline_occurrence import TimelineProducedVersionLedger

            if type(self.produced_version_ledger) is not TimelineProducedVersionLedger:
                raise TypeError(
                    "TimelineCompilationResult.produced_version_ledger must "
                    "contain an exact TimelineProducedVersionLedger or None"
                )
        if self.join_populations is not None:
            from lawvm.core.timeline_occurrence import TimelineProducedVersionJoinPopulations

            if type(self.join_populations) is not TimelineProducedVersionJoinPopulations:
                raise TypeError(
                    "TimelineCompilationResult.join_populations must contain "
                    "an exact TimelineProducedVersionJoinPopulations or None"
                )
        if self.complete_version_index_account is not None and self.join_populations is None:
            raise ValueError(
                "TimelineCompilationResult.join_populations is required when "
                "complete_version_index_account is populated"
            )

    def to_wire_artifact(
        self,
        *,
        producer: str = "lawvm.core.timeline",
        version: str = "1",
    ) -> TransportEnvelope[dict[str, JsonValue]]:
        """Wrap timeline compilation metadata in a non-reliance transport envelope."""
        blockers = tuple(issue.rule_id for issue in self.issues if issue.blocking)
        status = ProcessingStatus(kind="partial", blockers=blockers) if blockers else ProcessingStatus(kind="complete")
        return TransportEnvelope(
            schema="lawvm.timeline_compilation_result",
            producer=producer,
            version=version,
            payload={
                "timelines_count": len(self.timelines),
                "issues": tuple(issue.to_jsonable_dict() for issue in self.issues),
                "input_account": (
                    self.input_account.to_wire()
                    if self.input_account is not None
                    else None
                ),
            },
            processing_status=status,
        )
