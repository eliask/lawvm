"""Shared timeline/materialization result carriers.

Checked-transition history input (Core-neutral, non-serving)
-------------------------------------------------------------

The tail of this module owns the Core-neutral history-input algebra that a
frontend adapter releases after its own receiving check.  The relations it
establishes are exactly:

| Relation | Actual inputs | Obligation | Typed outcome |
| --- | --- | --- | --- |
| CORE-1 closed-account closure | one deeply owned ``TimelineCheckedTransitionHistoryInputAccount`` | exact species, intrinsic identities, staged counts, canonical roots, affected-work anchors, explicit known/unknown instant and scope, origin-independent candidate facts, singleton output cardinality, absence of operation-shaped or permission-shaped data | ``TimelineCompleteHistoryInputAgreement`` or ``TimelineCompleteHistoryInputDisagreement`` |
| CORE-2 committed terminal to producer | one ``TimelineCommittedVersionInput`` | recompute the intrinsic contribution occurrence identity, then derive exactly one ``CommittedContributionVersionProducer`` whose root is a function of that identity only | ``TimelineCommittedContributionProducerDerivation``; no producer population is declared and nothing is written |
| PIT-1 (pure relation only) | one influence and one exact query | known instant activates on/after; unknown instant activates every query of the affected work; exact scope narrows by path prefix; unknown scope covers the affected work | ``TimelineInfluenceActivation`` |

The committed terminal is the single semantic owner of the positive facts.
It carries no write origin, producer root, ``ProvisionVersion`` candidate,
output role, output subject, ``OutputKey``, workspace handle, final
coordinate, or receipt; those relations wait for their own owners.  Every
count, identity, and root below is derived (``init=False``); a caller
supplies no count, root, completeness boolean, policy, or authority bit.
The private compile opt-in may carry the influence account into
``compile_timelines_ex`` / ``materialize_pit_ex`` for PIT-1 classification.
That path is still non-serving and mints no replay authority.
"""

import datetime
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from enum import Enum, StrEnum
from types import MappingProxyType
from typing import TYPE_CHECKING, ClassVar, Literal, final, get_args

if TYPE_CHECKING:
    from lawvm.core.temporary_expiry_presence import TemporaryExpiryPresenceAccount

from lawvm.contracts import TransportEnvelope, ProcessingStatus, WireValue, to_wire_jsonable
from lawvm.core.ir import (
    TIMELINE_SNAPSHOT_OWNERSHIP_VALUES,
    COMMITTED_CONTRIBUTION_WRITE_ORIGIN_CODEC,
    CommittedContributionWriteOrigin,
    IRNode,
    IRStatute,
    LegalAddress,
    LegalOperation,
    ProvisionTimeline,
    ProvisionVersion,
    ProvisionWriteOrigin,
    require_exact_legal_address_projection,
    ScopePredicate,
    build_legal_operation_without_scope_confidence,
    operation_write_origin_or_none,
)
from lawvm.core.ir_helpers import irnode_content_hash
from lawvm.core.promotion_chain_carriers.state_snapshot import ImmutableIRStateSnapshot
from lawvm.core.semantic_types import FacetKind, IRNodeKind, StructuralAction
from lawvm.core.phase_result import Finding, OBLIGATION_ROLE, OBSERVATION_ROLE
from lawvm.core.promotion_chain_carriers.execution_subject import (
    closed_ir_projection,
    closed_legal_operation_projection,
    closed_source_anchor_projection,
)
from lawvm.core.provenance import (
    ExpiryOverride,
    MigrationEvent,
    OperationSource,
    SourceAnchor,
)
from lawvm.core.quirks_disposition import QuirksDisposition
from lawvm.core.timeline_selection import (
    VersionSelectionCandidateState,
    validate_selection_query,
)
from lawvm.core.stage_result import (
    EMPTY_EVIDENCE,
    NEUTRAL_AUTHORITY,
    CoverageCertificate,
    Residual,
    StageResult,
)
from lawvm.substrate.canonical_json import JsonValue
from lawvm.core.timeline_identity import timeline_identity_hash

from lawvm.core.timeline_plan import TimelineCompilationPlan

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
_TIMELINE_VERSION_STATE_ROOT_SCHEMA = "lawvm.timeline_version_state.v1"
_TIMELINE_ISSUE_CANDIDATE_SOURCE_SCHEMA = (
    "timeline.issue_candidate_source.internal.v1"
)
_TIMELINE_ISSUE_CANDIDATE_REPLAY_ORIGIN_SCHEMA = (
    "timeline.issue_candidate_replay_origin.internal.v1"
)
_TIMELINE_ISSUE_CANDIDATE_STATE_SCHEMA = (
    "timeline.issue_candidate_state.internal.v1"
)
# Complete-history contribution policies. v0_empty admits only the proved-empty
# population. v1_checked_population admits a population only when the account
# carries the owned occurrence roots and recomputes count/root from them; it
# never grants replay, compile, or serving authority. Any additional policy
# must be added to this registry together with its own validation. This is an
# internal discriminator, not a public or consumer-visible serialized schema id.
_TIMELINE_CONTRIBUTION_POLICY_EMPTY = (
    "timeline.contribution_policy.internal.v0_empty"
)
_TIMELINE_CONTRIBUTION_POLICY_CHECKED = (
    "timeline.contribution_policy.internal.v1_checked_population"
)
_TIMELINE_CONTRIBUTION_POLICY_IDS = frozenset(
    {
        _TIMELINE_CONTRIBUTION_POLICY_EMPTY,
        _TIMELINE_CONTRIBUTION_POLICY_CHECKED,
    }
)
_TIMELINE_CONTRIBUTION_INPUT_POPULATION_SCHEMA = (
    "timeline.input.contributions.internal.v1"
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
    if type(value) is not str:
        raise TypeError(f"{name} must be an exact string")
    if not allow_empty and not value.strip():
        raise ValueError(f"{name} must be non-empty")
    if allow_empty and value and not value.strip():
        raise ValueError(f"{name} must be empty or non-blank")
    return value


def _require_choice(
    value: JsonValue,
    allowed: frozenset[str],
    name: str,
    _require_text: Callable[..., str] = _require_text,
) -> str:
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


def _absence_address_wire(
    address: LegalAddress,
    _address_type: type[LegalAddress] = LegalAddress,
    _kind_type: type[IRNodeKind] = IRNodeKind,
    _facet_type: type[FacetKind] = FacetKind,
) -> dict[str, WireValue]:
    """Canonical address projection used by the private absence ledger."""

    if type(address) is not _address_type:
        raise TypeError("absence address projection requires an exact LegalAddress")
    path: list[list[WireValue]] = []
    if type(address.path) is not tuple:
        raise TypeError("absence address path must be an exact tuple")
    for index, pair in enumerate(address.path):
        if type(pair) is not tuple or len(pair) != 2:
            raise TypeError(f"absence address path[{index}] must be an exact pair")
        kind, label = pair
        if type(kind) is str:
            kind_wire = kind
        elif type(kind) is _kind_type:
            kind_wire = kind.value
        else:
            raise TypeError(
                "absence address path kinds must be exact strings or IRNodeKind"
            )
        if type(label) is not str:
            raise TypeError("absence address path labels must be exact strings")
        path.append([kind_wire, label])

    special: WireValue = None
    if address.special is not None:
        if type(address.special) is not _facet_type:
            raise TypeError("absence address special must be an exact FacetKind")
        special = address.special.value

    if type(address.ordinals) is not tuple:
        raise TypeError("absence address ordinals must be an exact tuple")
    ordinals: list[list[WireValue]] = []
    for index, pair in enumerate(address.ordinals):
        if type(pair) is not tuple or len(pair) != 2:
            raise TypeError(
                f"absence address ordinals[{index}] must be an exact pair"
            )
        path_index, ordinal = pair
        if type(path_index) is not int or type(ordinal) is not int:
            raise TypeError("absence address ordinals must contain exact integers")
        ordinals.append([path_index, ordinal])
    if address.root is not None and type(address.root) is not str:
        raise TypeError("absence address root must be an exact string or None")

    return {
        "path": path,
        "special": special,
        "ordinals": ordinals,
        "root": address.root,
    }


def _scope_predicate_projection(
    predicate: ScopePredicate,
    _predicate_type: type[ScopePredicate] = ScopePredicate,
) -> dict[str, WireValue]:
    if type(predicate) is not _predicate_type:
        raise TypeError("version-state scope projection requires a ScopePredicate")
    if type(predicate.dimension) is not str or not predicate.dimension:
        raise TypeError("version-state scope dimension must be an exact string")
    if type(predicate.includes) is not frozenset or any(
        type(value) is not str or not value for value in predicate.includes
    ):
        raise TypeError(
            "version-state scope includes must be an exact frozenset of exact "
            "strings, each non-empty"
        )
    return {
        "dimension": predicate.dimension,
        "includes": sorted(predicate.includes),
    }


def _expiry_override_projection(
    override: ExpiryOverride,
    _override_type: type[ExpiryOverride] = ExpiryOverride,
) -> dict[str, WireValue]:
    if type(override) is not _override_type:
        raise TypeError("version-state expiry projection requires an ExpiryOverride")
    if type(override.section_labels) is not frozenset or any(
        type(label) is not str for label in override.section_labels
    ):
        raise TypeError(
            "version-state expiry section labels must be an exact frozenset of strings"
        )
    return {
        "source_statute_id": override.source_statute_id,
        "source_title": override.source_title,
        "enacted": override.enacted,
        "effective": override.effective,
        "new_expires": override.new_expires,
        "section_labels": sorted(override.section_labels),
    }


def _operation_source_projection(
    source: OperationSource | None,
    _source_type: type[OperationSource] = OperationSource,
    _project_expiry_override: Callable[
        [ExpiryOverride], dict[str, WireValue]
    ] = _expiry_override_projection,
    _project_source_anchor: Callable[
        [SourceAnchor], dict[str, JsonValue]
    ] = closed_source_anchor_projection,
) -> WireValue:
    if source is None:
        return None
    if type(source) is not _source_type:
        raise TypeError(
            "version-state source projection requires an exact OperationSource"
        )
    if type(source.expiry_chain) is not tuple:
        raise TypeError("version-state source expiry chain must be an exact tuple")
    source_anchor: WireValue = (
        _project_source_anchor(source.source_anchor)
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
            _project_expiry_override(override)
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


def _origin_projection(
    version: ProvisionVersion,
    _version_type: type[ProvisionVersion] = ProvisionVersion,
    _origin_type: type[ProvisionWriteOrigin] = ProvisionWriteOrigin,
    _action_type: type[StructuralAction] = StructuralAction,
    _project_address: Callable[
        [LegalAddress], dict[str, WireValue]
    ] = _absence_address_wire,
) -> WireValue:
    if type(version) is not _version_type:
        raise TypeError("version-state origin projection requires a ProvisionVersion")
    origin = version.replay_origin
    if origin is None:
        return None
    if type(origin) is not _origin_type:
        raise TypeError(
            "version-state origin projection requires an exact ProvisionWriteOrigin"
        )
    if type(origin.action) is not _action_type:
        raise TypeError("version-state origin action must be a StructuralAction")
    return {
        "op_id": origin.op_id,
        "action": origin.action.value,
        "original_target": _project_address(origin.original_target),
        "landed_target": _project_address(origin.landed_target),
        "declared_destination": (
            _project_address(origin.declared_destination)
            if origin.declared_destination is not None
            else None
        ),
        "resolved_effective": origin.resolved_effective,
    }


def timeline_version_state_root(
    version: ProvisionVersion,
    _version_type: type[ProvisionVersion] = ProvisionVersion,
    _project_content: Callable[[IRNode | None], JsonValue] = closed_ir_projection,
    _project_source: Callable[[OperationSource | None], WireValue] = (
        _operation_source_projection
    ),
    _project_scope: Callable[
        [ScopePredicate], dict[str, WireValue]
    ] = _scope_predicate_projection,
    _project_origin: Callable[[ProvisionVersion], WireValue] = _origin_projection,
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
    _schema: str = _TIMELINE_VERSION_STATE_ROOT_SCHEMA,
) -> str:
    """Hash every selection-relevant field of one immutable version.

    The absence ledger must detect edits to applicability, temporal/enacted
    coordinates, provenance, content, or origin after compilation.  This root
    is private integrity evidence; it is not a replay permit or public schema.
    """

    if type(version) is not _version_type:
        raise TypeError("timeline_version_state_root requires a ProvisionVersion")
    if type(version.applicability) is not tuple:
        raise TypeError("ProvisionVersion.applicability must be an exact tuple")
    applicability_predicates: tuple[ScopePredicate, ...] = tuple(
        version.applicability
    )
    applicability_rows: list[
        tuple[str, tuple[str, ...], int, dict[str, WireValue]]
    ] = []
    for index, predicate in enumerate(applicability_predicates):
        projection = _project_scope(predicate)
        applicability_rows.append(
            (
                predicate.dimension,
                tuple(sorted(predicate.includes)),
                index,
                projection,
            )
        )
    applicability = sorted(
        applicability_rows,
        key=lambda row: (row[0], row[1], row[2]),
    )
    content = _project_content(version.content)
    return _identity_hash(
        {
            "schema": _schema,
            "effective": version.effective,
            "enacted": version.enacted,
            "expires": version.expires,
            "variant_kind": version.variant_kind,
            "content": content,
            "content_hash": version.content_hash,
            "source": _project_source(version.source),
            "operation_sequence": version.operation_sequence,
            "applicability": [
                projection
                for _dimension, _includes, _index, projection in applicability
            ],
            "replay_origin": _project_origin(version),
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

    def __post_init__(
        self,
        _require_text: Callable[..., str] = _require_text,
    ) -> None:
        _require_text(
            self.code,
            "TimelineCompilationInputResidual.code",
        )
        if self.code not in _TIMELINE_INPUT_RESIDUAL_CODES:
            raise ValueError(
                "TimelineCompilationInputResidual.code is not a registered input residual"
            )
        _require_text(self.detail, "TimelineCompilationInputResidual.detail")
        _require_text(self.subject, "TimelineCompilationInputResidual.subject", allow_empty=True)
        if type(self.blocking) is not bool:
            raise TypeError("TimelineCompilationInputResidual.blocking must be bool")

    def to_wire(
        self,
        _rule_id: str = TIMELINE_INPUT_ACCOUNT_RULE_ID,
    ) -> dict[str, WireValue]:
        return {
            "rule_id": _rule_id,
            "code": self.code,
            "detail": self.detail,
            "subject": self.subject,
            "blocking": self.blocking,
        }


def _timeline_compilation_input_account_root(
    account: TimelineCompilationInputAccount,
    _residual_wire: Callable[
        [TimelineCompilationInputResidual], dict[str, WireValue]
    ] = TimelineCompilationInputResidual.to_wire,
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
) -> str:
    body: dict[str, WireValue] = {
        "schema": account.schema,
        "base_statute_id": account.base_statute_id,
        "base_date": account.base_date,
        "base_enacted_date": account.base_enacted_date,
        "base_root": account.base_root,
        "operation_root": account.operation_root,
        "temporal_event_root": account.temporal_event_root,
        "migration_event_root": account.migration_event_root,
        "authorization_root": account.authorization_root,
        "authority_context_root": account.authority_context_root,
        "label_normalization_root": account.label_normalization_root,
        "label_normalization_policy_id": account.label_normalization_policy_id,
        "operation_count": account.operation_count,
        "temporal_event_count": account.temporal_event_count,
        "migration_event_count": account.migration_event_count,
        "authorization_count": account.authorization_count,
        "residuals": [
            _residual_wire(residual) for residual in account.residuals
        ],
        "replay_authorized": account.replay_authorized,
    }
    return _identity_hash(body)


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineCompilationInputAccount:
    """Complete input-population account at the timeline call boundary.

    This account commits the inputs presented to the incumbent timeline owner,
    not the operations it later admits, orders, or executes.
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

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue, str], str] = _require_sha256_root,
        _require_text: Callable[..., str] = _require_text,
    ) -> None:
        _require_text(self.schema, "TimelineCompilationInputAccount.schema")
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
            _require_root(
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
    def account_root(
        self,
        _resolve_root: Callable[[TimelineCompilationInputAccount], str] = (
            _timeline_compilation_input_account_root
        ),
    ) -> str:
        """Return the deterministic root over all input-plane subroots."""

        return _resolve_root(self)

    def to_wire(
        self,
        _resolve_root: Callable[[TimelineCompilationInputAccount], str] = (
            _timeline_compilation_input_account_root
        ),
        _residual_wire: Callable[
            [TimelineCompilationInputResidual], dict[str, WireValue]
        ] = TimelineCompilationInputResidual.to_wire,
        _rule_id: str = TIMELINE_INPUT_ACCOUNT_RULE_ID,
    ) -> dict[str, WireValue]:
        return {
            "schema": self.schema,
            "rule_id": _rule_id,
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
            "account_root": _resolve_root(self),
            "residuals": [
                _residual_wire(residual) for residual in self.residuals
            ],
            "replay_authorized": self.replay_authorized,
        }


def _contribution_input_population_root(
    occurrence_roots: tuple[str, ...],
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
    _schema: str = _TIMELINE_CONTRIBUTION_INPUT_POPULATION_SCHEMA,
) -> str:
    """Commit one ordered contribution-occurrence population.

    The complete-history account must carry these roots and recompute this
    digest; a caller-invented population root alone is not admission.
    """

    return _identity_hash(
        {
            "schema": _schema,
            "rows": [
                {"contribution_occurrence_root": root}
                for root in occurrence_roots
            ],
        }
    )


_EMPTY_CONTRIBUTION_POPULATION_ROOT = _contribution_input_population_root(())


def _timeline_contribution_policy_root(
    policy: TimelineContributionPolicy,
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
) -> str:
    return _identity_hash({"schema": policy.schema, "policy_id": policy.policy_id})


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineContributionPolicy:
    """Minimal frozen policy identity for the committed-contribution population.

    The complete-history account registers two policies: the proved-empty
    contribution policy and the checked owned-population policy. The policy
    has a root so the account commits which policy was applied, but it has no
    permission or capability field. The registry
    ``_TIMELINE_CONTRIBUTION_POLICY_IDS`` is the admission boundary; this
    carrier alone never grants admission.

    Non-authority is structural: the closed identity set records the only
    contribution-policy proposition this carrier establishes. It deliberately
    carries no ``admits_nonempty_contribution``/permission/capability boolean -- a
    fixed-false rider on a closed enum is a permission-shaped surface, not
    evidence. It is also internal: it has no
    public schema id and no public ``to_wire()`` projection.
    """

    policy_id: str = _TIMELINE_CONTRIBUTION_POLICY_EMPTY
    schema: str = TIMELINE_CONTRIBUTION_POLICY_SCHEMA

    def __post_init__(
        self,
        _require_text: Callable[..., str] = _require_text,
    ) -> None:
        _require_text(self.schema, "TimelineContributionPolicy.schema")
        _require_text(self.policy_id, "TimelineContributionPolicy.policy_id")
        if self.schema != TIMELINE_CONTRIBUTION_POLICY_SCHEMA:
            raise ValueError("TimelineContributionPolicy.schema is not supported")
        if self.policy_id not in _TIMELINE_CONTRIBUTION_POLICY_IDS:
            raise ValueError(
                "TimelineContributionPolicy.policy_id is not a registered "
                "complete-history contribution policy"
            )

    @property
    def policy_root(
        self,
        _resolve_root: Callable[[TimelineContributionPolicy], str] = (
            _timeline_contribution_policy_root
        ),
    ) -> str:
        return _resolve_root(self)


def _timeline_complete_history_input_account_root(
    account: TimelineCompleteHistoryInputAccount,
    _legacy_account_root: Callable[[TimelineCompilationInputAccount], str] = (
        TimelineCompilationInputAccount.account_root.fget
    ),
    _policy_root: Callable[[TimelineContributionPolicy], str] = (
        TimelineContributionPolicy.policy_root.fget
    ),
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
) -> str:
    body: dict[str, WireValue] = {
        "schema": account.schema,
        "legacy_input_account_root": _legacy_account_root(
            account.legacy_input_account
        ),
        "ordered_temporal_event_root": account.ordered_temporal_event_root,
        "contribution_population_root": account.contribution_population_root,
        "contribution_count": account.contribution_count,
        "contribution_policy_root": _policy_root(account.contribution_policy),
    }
    return _identity_hash(body)


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineCompleteHistoryInputAccount:
    """Canonical complete history-input account.

    This internal account covers every population that can change the
    returned timelines, including the committed-contribution population and
    the policy in force. It retains the exact incumbent
    :class:`TimelineCompilationInputAccount` as a named, byte-identical
    legacy compatibility projection in ``legacy_input_account``.

    Under the proved-empty policy, ``contribution_count`` is zero, the owned
    occurrence-root tuple is empty, and ``contribution_population_root`` is the
    domain-separated empty root. Under the checked-population policy, a
    population is admitted only when the account carries the owned occurrence
    roots and recomputes both count and population root from that tuple; a
    caller-invented root or miscounted cardinality is refused.
    ``from_legacy`` still instantiates the proved-empty policy, so the default
    compile route stays contribution-free.

    The account is constructed on every ``compile_timelines_ex`` call. It is
    internal and is not serialized or persisted; it is never substituted for
    the legacy ``input_account`` field, root, or wire representation. Its
    ``account_root`` uses a distinct hash domain from
    ``TimelineCompilationInputAccount.account_root``. It has no
    ``replay_authorized`` or permission field and no public ``to_wire()``
    projection.
    """

    legacy_input_account: TimelineCompilationInputAccount
    contribution_policy: TimelineContributionPolicy
    ordered_temporal_event_root: str
    contribution_occurrence_roots: tuple[str, ...] = ()
    contribution_population_root: str = _EMPTY_CONTRIBUTION_POPULATION_ROOT
    contribution_count: int = 0
    schema: str = TIMELINE_COMPLETE_HISTORY_INPUT_ACCOUNT_SCHEMA

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue, str], str] = _require_sha256_root,
        _require_text: Callable[..., str] = _require_text,
        _legacy_input_type: type[TimelineCompilationInputAccount] = (
            TimelineCompilationInputAccount
        ),
        _contribution_policy_type: type[TimelineContributionPolicy] = (
            TimelineContributionPolicy
        ),
        _empty_policy: str = _TIMELINE_CONTRIBUTION_POLICY_EMPTY,
        _checked_policy: str = _TIMELINE_CONTRIBUTION_POLICY_CHECKED,
        _population_root: Callable[[tuple[str, ...]], str] = (
            _contribution_input_population_root
        ),
    ) -> None:
        _require_text(
            self.schema,
            "TimelineCompleteHistoryInputAccount.schema",
        )
        if self.schema != TIMELINE_COMPLETE_HISTORY_INPUT_ACCOUNT_SCHEMA:
            raise ValueError(
                "TimelineCompleteHistoryInputAccount.schema is not supported"
            )
        if type(self.legacy_input_account) is not _legacy_input_type:
            raise TypeError(
                "TimelineCompleteHistoryInputAccount.legacy_input_account must "
                "be an exact TimelineCompilationInputAccount"
            )
        if type(self.contribution_policy) is not _contribution_policy_type:
            raise TypeError(
                "TimelineCompleteHistoryInputAccount.contribution_policy must "
                "be an exact TimelineContributionPolicy"
            )
        _require_root(
            self.ordered_temporal_event_root,
            "TimelineCompleteHistoryInputAccount.ordered_temporal_event_root",
        )
        _require_root(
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
        if type(self.contribution_occurrence_roots) is not tuple:
            raise TypeError(
                "TimelineCompleteHistoryInputAccount.contribution_occurrence_roots "
                "must be an exact tuple"
            )
        for index, occurrence_root in enumerate(self.contribution_occurrence_roots):
            _require_root(
                occurrence_root,
                "TimelineCompleteHistoryInputAccount."
                f"contribution_occurrence_roots[{index}]",
            )
        if len(self.contribution_occurrence_roots) != self.contribution_count:
            raise ValueError(
                "TimelineCompleteHistoryInputAccount.contribution_count must "
                "equal the owned contribution occurrence-root cardinality"
            )
        expected_population_root = _population_root(
            self.contribution_occurrence_roots
        )
        if self.contribution_population_root != expected_population_root:
            raise ValueError(
                "TimelineCompleteHistoryInputAccount.contribution_population_root "
                "does not recompute from the owned contribution occurrence roots"
            )
        policy_id = self.contribution_policy.policy_id
        if policy_id == _empty_policy:
            if self.contribution_count != 0:
                raise ValueError(
                    "TimelineCompleteHistoryInputAccount under the proved-empty "
                    "policy admits only the empty contribution population"
                )
        elif policy_id == _checked_policy:
            # Owned-root reconstruction above is the sole nonempty admission
            # check; empty and nonempty checked populations are both valid.
            pass
        else:
            raise ValueError(
                "TimelineCompleteHistoryInputAccount.contribution_policy is not "
                "a registered complete-history contribution policy"
            )

    @classmethod
    def from_legacy(
        cls,
        legacy_input_account: TimelineCompilationInputAccount,
        *,
        ordered_temporal_event_root: str,
        _require_root: Callable[[JsonValue, str], str] = _require_sha256_root,
        _contribution_policy_type: type[TimelineContributionPolicy] = (
            TimelineContributionPolicy
        ),
    ) -> TimelineCompleteHistoryInputAccount:
        """Compose the canonical complete account from the exact legacy account.

        The proved-empty contribution policy is instantiated internally and is
        not caller-selectable. The account is therefore constructed with the
        same policy at every call site.

        ``ordered_temporal_event_root`` must be captured independently by the
        caller from the exact temporal-event tuple presented at compile-input
        construction (via
        :func:`_ordered_temporal_event_population_root`) -- it is
        deliberately NOT re-derived here from ``legacy_input_account``,
        which retains only the order-independent sorted compatibility root
        and cannot recover the caller's true tuple order.
        """

        _require_root(
            ordered_temporal_event_root,
            "TimelineCompleteHistoryInputAccount.from_legacy ordered_temporal_event_root",
        )
        return cls(
            legacy_input_account=legacy_input_account,
            contribution_policy=_contribution_policy_type(),
            ordered_temporal_event_root=ordered_temporal_event_root,
        )

    @classmethod
    def from_legacy_with_checked_contribution_population(
        cls,
        legacy_input_account: TimelineCompilationInputAccount,
        *,
        ordered_temporal_event_root: str,
        contribution_occurrence_roots: tuple[str, ...],
        _require_root: Callable[[JsonValue, str], str] = _require_sha256_root,
        _contribution_policy_type: type[TimelineContributionPolicy] = (
            TimelineContributionPolicy
        ),
        _checked_policy: str = _TIMELINE_CONTRIBUTION_POLICY_CHECKED,
        _population_root: Callable[[tuple[str, ...]], str] = (
            _contribution_input_population_root
        ),
    ) -> TimelineCompleteHistoryInputAccount:
        """Private checked-population composition over owned occurrence roots.

        This does not alter ``from_legacy`` or the default compile route. The
        checked policy is selected internally; callers supply only the owned
        contribution occurrence roots. Count and population root are derived
        from that tuple and refuse any invented substitute.
        """

        _require_root(
            ordered_temporal_event_root,
            "TimelineCompleteHistoryInputAccount."
            "from_legacy_with_checked_contribution_population "
            "ordered_temporal_event_root",
        )
        if type(contribution_occurrence_roots) is not tuple:
            raise TypeError(
                "contribution_occurrence_roots must be an exact tuple"
            )
        for index, occurrence_root in enumerate(contribution_occurrence_roots):
            _require_root(
                occurrence_root,
                f"contribution_occurrence_roots[{index}]",
            )
        return cls(
            legacy_input_account=legacy_input_account,
            contribution_policy=_contribution_policy_type(
                policy_id=_checked_policy
            ),
            ordered_temporal_event_root=ordered_temporal_event_root,
            contribution_occurrence_roots=contribution_occurrence_roots,
            contribution_count=len(contribution_occurrence_roots),
            contribution_population_root=_population_root(
                contribution_occurrence_roots
            ),
        )

    @property
    def complete(self) -> bool:
        """Whether the compatibility projection has no projection residuals.

        Contribution-population emptiness is enforced by the registered policy
        and owned-root reconstruction, not by this property.
        """

        return self.legacy_input_account.complete

    @property
    def account_root(
        self,
        _resolve_root: Callable[[TimelineCompleteHistoryInputAccount], str] = (
            _timeline_complete_history_input_account_root
        ),
    ) -> str:
        """Return the domain-separated root for this complete account.

        This root is never substituted for
        ``TimelineCompilationInputAccount.account_root``; it commits the
        legacy account's own root plus the contribution population/policy
        commitments and the ordered temporal-event root the legacy account
        does not carry.
        """

        return _resolve_root(self)


def _timeline_complete_history_input_account_from_legacy(
    legacy_input_account: TimelineCompilationInputAccount,
    *,
    ordered_temporal_event_root: str,
    _account_type: type[TimelineCompleteHistoryInputAccount] = (
        TimelineCompleteHistoryInputAccount
    ),
    _from_legacy: Callable[..., TimelineCompleteHistoryInputAccount] = (
        TimelineCompleteHistoryInputAccount.from_legacy.__func__
    ),
) -> TimelineCompleteHistoryInputAccount:
    return _from_legacy(
        _account_type,
        legacy_input_account,
        ordered_temporal_event_root=ordered_temporal_event_root,
    )


from lawvm.core.timeline_occurrence import (  # noqa: E402
    TIMELINE_ORDERED_TEMPORAL_EVENT_ROOT_SCHEMA as TIMELINE_ORDERED_TEMPORAL_EVENT_ROOT_SCHEMA,
    TimelineFrozenOutputProduct,
    TimelineVersionIndexAccount,
    _ordered_temporal_event_population_root as _ordered_temporal_event_population_root,
    _require_timeline_map_key_address_join,
)
from lawvm.core.timeline_output_verification import (  # noqa: E402
    TimelineOutputVerificationAgreement,
)


def _absence_operation_population_root(
    operations: tuple[LegalOperation, ...],
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
    _without_scope_confidence: Callable[[LegalOperation], LegalOperation] = (
        build_legal_operation_without_scope_confidence
    ),
    _project_operation: Callable[[LegalOperation], dict[str, JsonValue]] = (
        closed_legal_operation_projection
    ),
    _wire_value: Callable[[dict[str, JsonValue]], WireValue] = to_wire_jsonable,
) -> str:
    """Recompute the core operation population root independently.

    ``scope_confidence`` is a frontend rider deliberately left in the exact
    compile-input account as a residual.  This separate absence-context root
    commits the core-owned projection while leaving that rider visible on the
    original account.
    """

    rows = []
    for operation in operations:
        core_operation = _without_scope_confidence(operation)
        rows.append(_wire_value(_project_operation(core_operation)))
    return _identity_hash(
        {
            "schema": "lawvm.timeline_input.operations.v1",
            "rows": sorted(rows, key=_identity_hash),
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

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue, str], str] = _require_sha256_root,
    ) -> None:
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
        _require_root(
            self.version_state_root,
            "TimelineAbsenceWriteBinding.version_state_root",
        )
        _require_root(
            self.compile_context_root,
            "TimelineAbsenceWriteBinding.compile_context_root",
        )
        _require_root(
            self.accepted_operation_root,
            "TimelineAbsenceWriteBinding.accepted_operation_root",
        )

    @classmethod
    def from_version(
        cls,
        address: LegalAddress,
        version: ProvisionVersion,
        *,
        _version_type: type[ProvisionVersion] = ProvisionVersion,
        _version_state_root: Callable[[ProvisionVersion], str] = (
            timeline_version_state_root
        ),
    ) -> TimelineAbsenceWriteBinding | None:
        if type(version) is not _version_type:
            raise TypeError(
                "TimelineAbsenceWriteBinding.from_version requires a ProvisionVersion"
            )
        origin = operation_write_origin_or_none(version.replay_origin)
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
            version_state_root=_version_state_root(version),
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
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
) -> str:
    return _identity_hash(
        {
            "schema": "lawvm.timeline_absence_write_bindings.v1",
            "rows": [binding.to_wire() for binding in bindings],
        }
    )


def absence_write_bindings_from_timelines(
    timelines: Mapping[LegalAddress, ProvisionTimeline],
    _binding_type: type[TimelineAbsenceWriteBinding] = TimelineAbsenceWriteBinding,
    _from_version: Callable[
        [
            type[TimelineAbsenceWriteBinding],
            LegalAddress,
            ProvisionVersion,
        ],
        TimelineAbsenceWriteBinding | None,
    ] = TimelineAbsenceWriteBinding.from_version.__func__,
) -> tuple[TimelineAbsenceWriteBinding, ...]:
    """Collect the immutable write rows emitted by one timeline population."""

    bindings: list[TimelineAbsenceWriteBinding] = []
    for address, timeline in timelines.items():
        for version in timeline.versions:
            binding = _from_version(_binding_type, address, version)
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

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue, str], str] = _require_sha256_root,
        _operation_population_root: Callable[
            [tuple[LegalOperation, ...]], str
        ] = _absence_operation_population_root,
        _require_text: Callable[..., str] = _require_text,
    ) -> None:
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
        _require_text(
            self.schema,
            "TimelineAbsenceAdmissionContext.schema",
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
        _require_root(
            self.compile_context_root,
            "TimelineAbsenceAdmissionContext.compile_context_root",
        )
        _require_root(
            self.accepted_operation_root,
            "TimelineAbsenceAdmissionContext.accepted_operation_root",
        )
        if _operation_population_root(self.operations) != self.accepted_operation_root:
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
                "cannot exceed the exact compile-input population"
            )
        if type(self.replay_authorized) is not bool or self.replay_authorized:
            raise ValueError(
                "TimelineAbsenceAdmissionContext.replay_authorized is fixed false"
            )

    @property
    def write_bindings_root(self) -> str:
        return _absence_write_bindings_root(self.write_bindings)


def _timeline_base_seed_account_root(
    account: TimelineBaseSeedAccount,
    _residual_wire: Callable[
        [TimelineCompilationInputResidual], dict[str, WireValue]
    ] = TimelineCompilationInputResidual.to_wire,
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
) -> str:
    return _identity_hash(
        {
            "schema": account.schema,
            "input_account_root": account.input_account_root,
            "base_statute_id": account.base_statute_id,
            "effective_seed_date": account.effective_seed_date,
            "enacted_seed_date": account.enacted_seed_date,
            "base_root": account.base_root,
            "seeded_address_root": account.seeded_address_root,
            "seeded_address_count": account.seeded_address_count,
            "title_root": account.title_root,
            "supplements_root": account.supplements_root,
            "label_normalization_root": account.label_normalization_root,
            "seed_status": account.seed_status,
            "residuals": [
                _residual_wire(residual) for residual in account.residuals
            ],
            "replay_authorized": account.replay_authorized,
        }
    )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineBaseSeedAccount:
    """Private account of the exact timeline state seeded before transitions.

    This is an observation-only pre-execution prerequisite.  It commits the base forest
    and the effective/enacted seed coordinates used by the incumbent owner,
    but it does not carry mutable timelines, select operations, or authorize
    replay.  ``TimelineCompilationResult.to_wire_artifact`` deliberately omits
    this carrier until an exact production owner composes it with the selected
    seed-input account.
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
    # The optional plan observation retains exact per-address base-seed roots
    # in traversal order. This field is not included in ``account_root`` or
    # ``to_wire()`` below, so the account root and wire remain byte-identical.
    seeded_occurrence_roots: tuple[str, ...] = ()
    schema: str = TIMELINE_BASE_SEED_ACCOUNT_SCHEMA
    replay_authorized: bool = False

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue, str], str] = _require_sha256_root,
        _require_text: Callable[..., str] = _require_text,
    ) -> None:
        _require_root(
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
            _require_root(value, f"TimelineBaseSeedAccount.{field_name}")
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
            _require_root(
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
        _require_text(
            self.seed_status,
            "TimelineBaseSeedAccount.seed_status",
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
        _require_text(
            self.schema,
            "TimelineBaseSeedAccount.schema",
        )
        if self.schema != TIMELINE_BASE_SEED_ACCOUNT_SCHEMA:
            raise ValueError("TimelineBaseSeedAccount.schema is not supported")
        if type(self.replay_authorized) is not bool or self.replay_authorized:
            raise ValueError("TimelineBaseSeedAccount.replay_authorized is fixed false")

    @property
    def complete(self) -> bool:
        """Whether the base seed has no projection residuals."""

        return self.seed_status == "complete" and not self.residuals

    @property
    def account_root(
        self,
        _resolve_root: Callable[[TimelineBaseSeedAccount], str] = (
            _timeline_base_seed_account_root
        ),
    ) -> str:
        return _resolve_root(self)

    def to_wire(
        self,
        _resolve_root: Callable[[TimelineBaseSeedAccount], str] = (
            _timeline_base_seed_account_root
        ),
        _residual_wire: Callable[
            [TimelineCompilationInputResidual], dict[str, WireValue]
        ] = TimelineCompilationInputResidual.to_wire,
        _rule_id: str = TIMELINE_BASE_SEED_ACCOUNT_RULE_ID,
    ) -> dict[str, WireValue]:
        return {
            "schema": self.schema,
            "rule_id": _rule_id,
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
            "account_root": _resolve_root(self),
            "residuals": [
                _residual_wire(residual) for residual in self.residuals
            ],
            "replay_authorized": self.replay_authorized,
        }


def _timeline_preexecution_observation_root(
    observation: TimelinePreExecutionObservation,
    _input_account_root: Callable[[TimelineCompilationInputAccount], str] = (
        TimelineCompilationInputAccount.account_root.fget
    ),
    _base_seed_account_root: Callable[[TimelineBaseSeedAccount], str] = (
        TimelineBaseSeedAccount.account_root.fget
    ),
    _plan_root: Callable[[TimelineCompilationPlan], str] = (
        TimelineCompilationPlan.observation_root.fget
    ),
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
) -> str:
    return _identity_hash(
        {
            "schema": observation.schema,
            "input_account_root": _input_account_root(observation.input_account),
            "base_seed_account_root": _base_seed_account_root(
                observation.base_seed_account
            ),
            "plan_root": _plan_root(observation.plan),
            "capture_status": observation.capture_status,
            "population_disposition_status": (
                observation.population_disposition_status
            ),
            "identity_status": observation.identity_status,
            "dependency_account_status": observation.dependency_account_status,
            "footprint_status": observation.footprint_status,
            "planning_issue_status": observation.planning_issue_status,
            "execution_observation_status": (
                observation.execution_observation_status
            ),
            "replay_authorized": observation.replay_authorized,
        }
    )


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

    def __post_init__(
        self,
        _require_text: Callable[..., str] = _require_text,
        _input_account_type: type[TimelineCompilationInputAccount] = (
            TimelineCompilationInputAccount
        ),
        _base_seed_type: type[TimelineBaseSeedAccount] = TimelineBaseSeedAccount,
        _plan_type: type[TimelineCompilationPlan] = TimelineCompilationPlan,
    ) -> None:
        if type(self.input_account) is not _input_account_type:
            raise TypeError(
                "TimelinePreExecutionObservation.input_account must be an exact "
                "TimelineCompilationInputAccount"
            )
        if type(self.base_seed_account) is not _base_seed_type:
            raise TypeError(
                "TimelinePreExecutionObservation.base_seed_account must be an exact "
                "TimelineBaseSeedAccount"
            )
        if type(self.plan) is not _plan_type:
            raise TypeError(
                "TimelinePreExecutionObservation.plan must be an exact "
                "TimelineCompilationPlan"
            )
        for name, value in (
            ("capture_status", self.capture_status),
            (
                "population_disposition_status",
                self.population_disposition_status,
            ),
            ("identity_status", self.identity_status),
            ("dependency_account_status", self.dependency_account_status),
            ("footprint_status", self.footprint_status),
            ("planning_issue_status", self.planning_issue_status),
            ("execution_observation_status", self.execution_observation_status),
            ("schema", self.schema),
        ):
            _require_text(value, f"TimelinePreExecutionObservation.{name}")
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
    def observation_root(
        self,
        _resolve_root: Callable[[TimelinePreExecutionObservation], str] = (
            _timeline_preexecution_observation_root
        ),
    ) -> str:
        return _resolve_root(self)

    def to_wire(
        self,
        _input_account_wire: Callable[
            [TimelineCompilationInputAccount], dict[str, WireValue]
        ] = TimelineCompilationInputAccount.to_wire,
        _base_seed_wire: Callable[
            [TimelineBaseSeedAccount], dict[str, WireValue]
        ] = TimelineBaseSeedAccount.to_wire,
        _plan_wire: Callable[
            [TimelineCompilationPlan], dict[str, WireValue]
        ] = TimelineCompilationPlan.to_wire,
        _resolve_root: Callable[[TimelinePreExecutionObservation], str] = (
            _timeline_preexecution_observation_root
        ),
        _rule_id: str = TIMELINE_PREEXECUTION_OBSERVATION_RULE_ID,
    ) -> dict[str, WireValue]:
        return {
            "schema": self.schema,
            "rule_id": _rule_id,
            "input_account": _input_account_wire(self.input_account),
            "base_seed_account": _base_seed_wire(self.base_seed_account),
            "plan": _plan_wire(self.plan),
            "capture_status": self.capture_status,
            "population_disposition_status": self.population_disposition_status,
            "identity_status": self.identity_status,
            "dependency_account_status": self.dependency_account_status,
            "footprint_status": self.footprint_status,
            "planning_issue_status": self.planning_issue_status,
            "execution_observation_status": self.execution_observation_status,
            "observation_root": _resolve_root(self),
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


def _normalize_timelines(
    timelines: Mapping[LegalAddress, ProvisionTimeline],
    _validate_timeline_map: Callable[
        [Mapping[LegalAddress, ProvisionTimeline]], None
    ] = _require_timeline_map_key_address_join,
) -> Mapping[LegalAddress, ProvisionTimeline]:
    if not isinstance(timelines, Mapping):
        raise TypeError("timelines must be a mapping")
    _validate_timeline_map(timelines)
    normalized: dict[LegalAddress, ProvisionTimeline] = {}
    for address, timeline in timelines.items():
        if not isinstance(address, LegalAddress):
            raise TypeError("timeline keys must be LegalAddress")
        if not isinstance(timeline, ProvisionTimeline):
            raise TypeError("timeline values must be ProvisionTimeline")
        normalized[address] = timeline
    return MappingProxyType(normalized)


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class MaterializationLineagePlan:
    """Typed PIT lineage plan chosen by a producer or caller."""

    mode: Literal["raw_with_migrations", "rekeyed_with_migrations", "rekeyed_only"]
    migration_events: tuple[MigrationEvent, ...] = ()

    def __post_init__(
        self,
        _require_text: Callable[..., str] = _require_text,
    ) -> None:
        if self.mode not in _LINEAGE_PLAN_MODES:
            raise ValueError("MaterializationLineagePlan.mode is not supported")
        object.__setattr__(self, "migration_events", tuple(self.migration_events))
        if any(not isinstance(event, MigrationEvent) for event in self.migration_events):
            raise TypeError(
                "MaterializationLineagePlan.migration_events must contain MigrationEvent"
            )
        # Lineage DAG acyclicity (§1.6 unstated migration / §2.8 lineage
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
    :func:`lineage_segments` resolution would not terminate. Validation
    distinguishes a true cycle (a directed back-edge through the resolved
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

    def __post_init__(
        self,
        _normalize: Callable[
            [Mapping[LegalAddress, ProvisionTimeline]],
            Mapping[LegalAddress, ProvisionTimeline],
        ] = _normalize_timelines,
        _plan_type: type[MaterializationLineagePlan] = MaterializationLineagePlan,
        _timeline_sources: frozenset[str] = _LINEAGE_TIMELINE_SOURCES,
    ) -> None:
        object.__setattr__(self, "timelines", _normalize(self.timelines))
        if self.timeline_source not in _timeline_sources:
            raise ValueError("MaterializationLineageDecision.timeline_source is not supported")
        if not isinstance(self.lineage_plan, _plan_type):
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
    # LS-23 COMMENCEMENT.EFFECT_TOTALITY: an op reached compile-timelines
    # without a matching commence/revive TemporalEvent and without a
    # pending/unresolved/manual-frontier classification. Mirrors the
    # registry code COMMENCEMENT.OP_WITHOUT_TEMPORAL_AUTHORIZATION; surfaced
    # as a TimelineIssue here so a compile_timelines consumer that does not
    # route PhaseResult.Observations still sees it on the issue_sink.
    "commencement_op_without_temporal_authorization",
    # OVERLAY.DEFAULT_EFFECT_EXECUTION_AUTHORIZATION_FALSE: an overlay-tagged IRNode
    # carrying effect_execution_authorization=True reached compile_timelines without a
    # matching typed ExecutionAuthorization promotion event (§2.10
    # deterministic-firewall breach). Like the commencement check, the
    # detector emits Observations only; this TimelineIssue value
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
    # PIT-1: query-local classification of compile-produced required-effect
    # influence. Never changes selected history; degrades the PIT result.
    "required_effect_influence_active",
    "required_effect_influence_missing_base",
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


def _address_wire_full(address: LegalAddress) -> dict[str, JsonValue]:
    """Project every identity-bearing LegalAddress discriminator."""

    special = address.special.value if address.special is not None else None
    return {
        "path": tuple({"kind": kind, "label": label} for kind, label in address.path),
        "special": special,
        "ordinals": tuple(
            {"path_index": index, "ordinal": ordinal}
            for index, ordinal in address.ordinals
        ),
        "root": address.root,
        "text": str(address),
    }


def _timeline_issue_wire_full(issue: TimelineIssue) -> dict[str, JsonValue]:
    """Project a timeline issue with its complete address identity."""

    payload = issue.to_jsonable_dict()
    if issue.address is not None:
        payload["address"] = _address_wire_full(issue.address)
    return payload


def _tombstone_wire_full(tombstone: TombstoneRecord) -> dict[str, JsonValue]:
    """Project a tombstone without dropping LegalAddress identity."""

    payload = tombstone.to_jsonable_dict()
    payload["address"] = _address_wire_full(tombstone.address)
    return payload


def _temporary_expiry_account_wire_full(
    account: "TemporaryExpiryPresenceAccount",  # pep649-forward-ref: import cycle with temporary_expiry_presence
) -> dict[str, JsonValue]:
    """Project temporary-expiry evidence with full address-bearing rows."""

    payload = dict(account.to_wire())
    rows: list[dict[str, JsonValue]] = []
    for row in account.rows:
        row_payload = dict(row.to_wire())
        row_payload["source_address"] = _address_wire_full(row.source_address)
        row_payload["address"] = _address_wire_full(row.address)
        rows.append(row_payload)
    payload["rows"] = tuple(rows)
    residuals: list[dict[str, JsonValue]] = []
    for residual in account.residuals:
        residual_payload = dict(residual.to_wire())
        if residual.address is not None:
            residual_payload["address"] = _address_wire_full(residual.address)
        residuals.append(residual_payload)
    payload["residuals"] = tuple(residuals)
    return payload


def _materialization_residual_wire(residual: Residual) -> dict[str, JsonValue]:
    """Project one materialization account residual at the JSON boundary."""

    return {
        "kind": residual.kind,
        "reason": residual.reason,
        "scope": residual.scope,
        "source_unit_id": residual.source_unit_id,
        "char_start": residual.char_start,
        "char_end": residual.char_end,
        "text": residual.text,
        "blocking": residual.blocking,
    }


def _timeline_issue_candidate_source_commitment(
    source: OperationSource | None,
    _project_source: Callable[[OperationSource | None], WireValue] = (
        _operation_source_projection
    ),
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
    _schema: str = _TIMELINE_ISSUE_CANDIDATE_SOURCE_SCHEMA,
) -> str:
    """Commit the complete source carrier owned by one candidate state."""

    return _identity_hash(
        {
            "schema": _schema,
            "source": _project_source(source),
        }
    )


def _timeline_issue_candidate_replay_origin_commitment(
    origin: ProvisionWriteOrigin | CommittedContributionWriteOrigin | None,
    _operation_origin_type: type[ProvisionWriteOrigin] = ProvisionWriteOrigin,
    _contribution_origin_type: type[CommittedContributionWriteOrigin] = (
        CommittedContributionWriteOrigin
    ),
    _action_type: type[StructuralAction] = StructuralAction,
    _project_address: Callable[
        [LegalAddress], dict[str, WireValue]
    ] = _absence_address_wire,
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
    _schema: str = _TIMELINE_ISSUE_CANDIDATE_REPLAY_ORIGIN_SCHEMA,
) -> str:
    """Commit the exact visible replay-origin relation for one candidate."""

    origin_projection: WireValue = None
    if origin is None:
        origin_projection = None
    elif type(origin) is _operation_origin_type:
        if type(origin.action) is not _action_type:
            raise TypeError(
                "candidate replay-origin action must be exactly StructuralAction"
            )
        origin_projection = {
            "op_id": origin.op_id,
            "action": origin.action.value,
            "original_target": _project_address(origin.original_target),
            "landed_target": _project_address(origin.landed_target),
            "declared_destination": (
                _project_address(origin.declared_destination)
                if origin.declared_destination is not None
                else None
            ),
            "resolved_effective": origin.resolved_effective,
        }
    elif type(origin) is _contribution_origin_type:
        # Conflict/identity evidence only: commit the contribution's own root.
        # This is not the deferred tagged serving projection.
        origin_projection = {
            "species": "committed_contribution",
            "origin_root": origin.origin_root,
        }
    else:
        raise TypeError(
            "candidate replay origin must be exactly ProvisionWriteOrigin, "
            "CommittedContributionWriteOrigin, or None"
        )
    return _identity_hash(
        {
            "schema": _schema,
            "replay_origin": origin_projection,
        }
    )


def _timeline_issue_candidate_state_root(
    *,
    source_statute: str,
    source_commitment: str,
    content_commitment: str,
    operation_sequence: int,
    expires: str,
    applicability: tuple[tuple[str, tuple[str, ...]], ...],
    replay_origin_commitment: str,
    effective: str,
    enacted: str,
    variant_kind: str,
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
    _schema: str = _TIMELINE_ISSUE_CANDIDATE_STATE_SCHEMA,
) -> str:
    """Commit one candidate row without separating its state dimensions."""

    return _identity_hash(
        {
            "schema": _schema,
            "source_statute": source_statute,
            "source_commitment": source_commitment,
            "content_commitment": content_commitment,
            "operation_sequence": operation_sequence,
            "expires": expires,
            "applicability": [
                [dimension, list(includes)]
                for dimension, includes in applicability
            ],
            "replay_origin_commitment": replay_origin_commitment,
            "effective": effective,
            "enacted": enacted,
            "variant_kind": variant_kind,
        }
    )


class TimelineIssueEventFact(StrEnum):
    """Closed semantic facts for one standalone temporal-event subject."""

    NO_MATCHING_ADDRESS = "no_matching_address"
    MISSING_EXECUTION_DATE = "missing_execution_date"
    UNSUPPORTED_APPLICABILITY_DIMENSION = (
        "unsupported_applicability_dimension"
    )
    NO_ACTIVE_CONTENT = "no_active_content"
    EMPTY_SAME_DAY_INTERVAL = "empty_same_day_interval"
    NO_PRIOR_SUBSTANTIVE_CONTENT = "no_prior_substantive_content"


class TimelineIssueSelectionConflictKind(StrEnum):
    """Closed selection-conflict families retained by the output account."""

    SAME_SOURCE_EQUAL_RANK = "same_source_equal_rank"
    CROSS_SOURCE_SAME_MOMENT = "cross_source_same_moment"


class TimelineIssueExpectedObservedFact(StrEnum):
    """Closed planner facts that carry an expected/observed comparison."""

    EVENT_OCCURRENCE = "event_occurrence"
    BINDING_MODE = "binding_mode"
    TARGET_STATUTE = "target_statute"
    AUTHORITY_SOURCE = "authority_source"
    SELECTED_OPERATION = "selected_operation"
    BRANCH_CONTEXT = "branch_context"
    POLICY = "policy"
    SNAPSHOT_COMMITMENT = "snapshot_commitment"


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineIssueEventSemanticDetail:
    """One event subject and a closed event-state fact."""

    event_id: str
    fact: TimelineIssueEventFact
    values: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if type(self.event_id) is not str or not self.event_id:
            raise ValueError("event semantic detail requires a non-empty event_id")
        if type(self.fact) is not TimelineIssueEventFact:
            raise TypeError("event semantic detail fact must use the closed enum")
        if type(self.values) is not tuple or any(
            type(value) is not str for value in self.values
        ):
            raise TypeError("event semantic detail values must be exact strings")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineIssueCandidateStateCommitment:
    """Canonical commitment preserving one candidate's exact state pairing."""

    source_statute: str
    source_commitment: str
    content_commitment: str
    operation_sequence: int
    expires: str
    applicability: tuple[tuple[str, tuple[str, ...]], ...]
    replay_origin_commitment: str
    effective: str
    enacted: str
    variant_kind: str
    state_commitment: str

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue, str], str] = _require_sha256_root,
        _resolve_root: Callable[..., str] = _timeline_issue_candidate_state_root,
    ) -> None:
        for field_name, value in (
            ("source_statute", self.source_statute),
            ("content_commitment", self.content_commitment),
            ("expires", self.expires),
            ("effective", self.effective),
            ("enacted", self.enacted),
            ("variant_kind", self.variant_kind),
        ):
            if type(value) is not str:
                raise TypeError(
                    f"candidate-state {field_name} must be an exact string"
                )
        if not self.content_commitment:
            raise ValueError(
                "candidate-state content_commitment must be non-empty"
            )
        if not self.effective or not self.variant_kind:
            raise ValueError(
                "candidate-state effective and variant_kind must be non-empty"
            )
        if type(self.operation_sequence) is not int or self.operation_sequence < 0:
            raise TypeError(
                "candidate-state operation_sequence must be a non-negative exact int"
            )
        _require_root(
            self.source_commitment,
            "TimelineIssueCandidateStateCommitment.source_commitment",
        )
        _require_root(
            self.replay_origin_commitment,
            "TimelineIssueCandidateStateCommitment.replay_origin_commitment",
        )
        _require_root(
            self.state_commitment,
            "TimelineIssueCandidateStateCommitment.state_commitment",
        )
        if type(self.applicability) is not tuple:
            raise TypeError("candidate-state applicability must be an exact tuple")
        for index, row in enumerate(self.applicability):
            if type(row) is not tuple or len(row) != 2:
                raise TypeError(
                    f"candidate-state applicability[{index}] must be an exact pair"
                )
            dimension, includes = row
            if type(dimension) is not str or not dimension:
                raise TypeError(
                    "candidate-state applicability dimensions must be non-empty strings"
                )
            if type(includes) is not tuple or any(
                type(value) is not str or not value for value in includes
            ):
                raise TypeError(
                    "candidate-state applicability includes must be exact "
                    "string tuples, each exact string non-empty"
                )
            if includes != tuple(sorted(set(includes))):
                raise ValueError(
                    "candidate-state applicability includes must be sorted and unique"
                )
        if self.applicability != tuple(sorted(self.applicability)):
            raise ValueError(
                "candidate-state applicability rows must use Python string/tuple order"
            )
        expected_root = _resolve_root(
            source_statute=self.source_statute,
            source_commitment=self.source_commitment,
            content_commitment=self.content_commitment,
            operation_sequence=self.operation_sequence,
            expires=self.expires,
            applicability=self.applicability,
            replay_origin_commitment=self.replay_origin_commitment,
            effective=self.effective,
            enacted=self.enacted,
            variant_kind=self.variant_kind,
        )
        if self.state_commitment != expected_root:
            raise ValueError(
                "candidate-state commitment does not recompute from its paired facts"
            )


def build_timeline_issue_candidate_state_commitment(
    state: VersionSelectionCandidateState,
    *,
    effective: str,
    enacted: str,
    variant_kind: str,
    _state_type: type[VersionSelectionCandidateState] = (
        VersionSelectionCandidateState
    ),
    _source_commitment: Callable[[OperationSource | None], str] = (
        _timeline_issue_candidate_source_commitment
    ),
    _origin_commitment: Callable[
        [ProvisionWriteOrigin | CommittedContributionWriteOrigin | None], str
    ] = (
        _timeline_issue_candidate_replay_origin_commitment
    ),
    _state_root: Callable[..., str] = _timeline_issue_candidate_state_root,
) -> TimelineIssueCandidateStateCommitment:
    """Build the sorted applicability multiset for one selection candidate."""

    if type(state) is not _state_type:
        raise TypeError(
            "candidate-state commitment builder requires an exact selection state"
        )
    applicability = tuple(
        sorted(
            (
                predicate.dimension,
                tuple(sorted(predicate.includes)),
            )
            for predicate in state.applicability
        )
    )
    source_statute = state.source_statute
    source_commitment = _source_commitment(state.source)
    replay_origin_commitment = _origin_commitment(state.replay_origin)
    state_commitment = _state_root(
        source_statute=source_statute,
        source_commitment=source_commitment,
        content_commitment=state.content_hash,
        operation_sequence=state.operation_sequence,
        expires=state.expires,
        applicability=applicability,
        replay_origin_commitment=replay_origin_commitment,
        effective=effective,
        enacted=enacted,
        variant_kind=variant_kind,
    )
    return TimelineIssueCandidateStateCommitment(
        source_statute=source_statute,
        source_commitment=source_commitment,
        content_commitment=state.content_hash,
        operation_sequence=state.operation_sequence,
        expires=state.expires,
        applicability=applicability,
        replay_origin_commitment=replay_origin_commitment,
        effective=effective,
        enacted=enacted,
        variant_kind=variant_kind,
        state_commitment=state_commitment,
    )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineIssueCandidateSelectionSemanticDetail:
    """Complete semantic detail for one unresolved candidate population."""

    event_id: str
    conflict_kind: TimelineIssueSelectionConflictKind
    candidate_count: int
    source_statutes: tuple[str, ...]
    operation_sequences: tuple[int, ...]
    effective: str
    enacted: str
    variant_kind: str
    candidate_states: tuple[TimelineIssueCandidateStateCommitment, ...]

    def __post_init__(self) -> None:
        if type(self.event_id) is not str or not self.event_id:
            raise ValueError(
                "candidate-selection detail requires a non-empty event_id"
            )
        if type(self.conflict_kind) is not TimelineIssueSelectionConflictKind:
            raise TypeError(
                "candidate-selection conflict_kind must use the closed enum"
            )
        if type(self.candidate_count) is not int or self.candidate_count < 2:
            raise ValueError(
                "candidate-selection candidate_count must be at least two"
            )
        if type(self.source_statutes) is not tuple or not self.source_statutes or any(
            type(value) is not str or not value
            for value in self.source_statutes
        ):
            raise TypeError(
                "candidate-selection source_statutes must be non-empty exact strings"
            )
        if type(self.operation_sequences) is not tuple or any(
            type(value) is not int or value < 0
            for value in self.operation_sequences
        ):
            raise TypeError(
                "candidate-selection operation_sequences must be non-negative exact ints"
            )
        if type(self.effective) is not str or type(self.enacted) is not str:
            raise TypeError(
                "candidate-selection dates must be exact strings"
            )
        if type(self.variant_kind) is not str or not self.variant_kind:
            raise ValueError(
                "candidate-selection variant_kind must be a non-empty exact string"
            )
        if type(self.candidate_states) is not tuple or any(
            type(state) is not TimelineIssueCandidateStateCommitment
            for state in self.candidate_states
        ):
            raise TypeError(
                "candidate-selection candidate_states must contain exact commitments"
            )
        canonical_states = tuple(
            sorted(
                self.candidate_states,
                key=lambda state: state.state_commitment,
            )
        )
        if len(canonical_states) != self.candidate_count:
            raise ValueError(
                "candidate-selection count must equal its committed state population"
            )
        if len({state.state_commitment for state in canonical_states}) != len(
            canonical_states
        ):
            raise ValueError(
                "candidate-selection state commitments must be unique"
            )
        if self.source_statutes != tuple(sorted(set(self.source_statutes))):
            raise ValueError(
                "candidate-selection source_statutes must be canonical"
            )
        if self.operation_sequences != tuple(
            sorted(set(self.operation_sequences))
        ):
            raise ValueError(
                "candidate-selection operation_sequences must be canonical"
            )
        if self.source_statutes != tuple(
            sorted({state.source_statute for state in canonical_states})
        ):
            raise ValueError(
                "candidate-selection source marginals must match committed states"
            )
        if self.operation_sequences != tuple(
            sorted({state.operation_sequence for state in canonical_states})
        ):
            raise ValueError(
                "candidate-selection sequence marginals must match committed states"
            )
        if any(
            state.effective != self.effective
            or state.enacted != self.enacted
            or state.variant_kind != self.variant_kind
            for state in canonical_states
        ):
            raise ValueError(
                "candidate-selection variant facts must match every committed state"
            )
        if self.candidate_states != canonical_states:
            raise ValueError(
                "candidate-selection states must be in canonical commitment order"
            )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineIssueExpectedObservedSemanticDetail:
    """One planner subject and its exact expected/observed fact."""

    event_id: str
    fact: TimelineIssueExpectedObservedFact
    expected: str
    observed: str

    def __post_init__(self) -> None:
        if type(self.event_id) is not str or not self.event_id:
            raise ValueError(
                "expected/observed detail requires a non-empty event_id"
            )
        if type(self.fact) is not TimelineIssueExpectedObservedFact:
            raise TypeError(
                "expected/observed detail fact must use the closed enum"
            )
        if type(self.expected) is not str or type(self.observed) is not str:
            raise TypeError(
                "expected/observed detail values must be exact strings"
            )


type TimelineIssueSemanticDetail = (
    TimelineIssueEventSemanticDetail
    | TimelineIssueCandidateSelectionSemanticDetail
    | TimelineIssueExpectedObservedSemanticDetail
)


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
    semantic_detail: TimelineIssueSemanticDetail | None = None

    def __post_init__(self) -> None:
        if self.kind not in _TIMELINE_ISSUE_KINDS:
            raise ValueError("TimelineIssue.kind is not supported")
        if not isinstance(self.message, str) or not self.message:
            raise ValueError("TimelineIssue.message must be a non-empty string")
        if self.address is not None and not isinstance(self.address, LegalAddress):
            raise TypeError("TimelineIssue.address must be LegalAddress or None")
        if not isinstance(self.source_statute, str):
            raise TypeError("TimelineIssue.source_statute must be a string")
        if self.semantic_detail is not None and type(self.semantic_detail) not in {
            TimelineIssueEventSemanticDetail,
            TimelineIssueCandidateSelectionSemanticDetail,
            TimelineIssueExpectedObservedSemanticDetail,
        }:
            raise TypeError(
                "TimelineIssue.semantic_detail must use a closed detail variant or None"
            )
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

    def __post_init__(
        self,
        _require_text: Callable[..., str] = _require_text,
    ) -> None:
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
        """Return the legacy standalone wire representation of this absence.

        Tombstones are evidence for materialization-time absences, not nodes in
        the legal-state tree.  They nevertheless belong in every durable
        materialization artifact: omitting one at this boundary would make a
        sourced repeal or temporary expiry indistinguishable from an
        unaccounted drop.  The standalone artifact keeps its historical
        path-only address shape; :class:`MaterializationAccount` owns the
        full-address serving projection.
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


def _validate_temporary_expiry_selector(
    account: "TemporaryExpiryPresenceAccount",  # pep649-forward-ref: import cycle with temporary_expiry_presence
    *,
    as_of: str,
    query_type: str,
    territory: str | None,
    owner: str,
) -> None:
    if account.as_of != as_of:
        raise ValueError(f"{owner} temporary-expiry account as_of must match")
    if account.query_type != query_type:
        raise ValueError(f"{owner} temporary-expiry account query_type must match")
    if account.territory != territory:
        raise ValueError(f"{owner} temporary-expiry account territory must match")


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
    account: MaterializationAccount = field(init=False, repr=False)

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
            if self.certificate is not None:
                _validate_temporary_expiry_selector(
                    self.temporary_expiry_presence_account,
                    as_of=self.certificate.as_of,
                    query_type=self.certificate.query_type,
                    territory=self.certificate.territory,
                    owner="MaterializationResult",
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
        object.__setattr__(self, "account", MaterializationAccount.from_result(self))

    @property
    def is_degraded(self) -> bool:
        # A positive status without its coverage denominator is not a clean
        # serving value.  Keep the producer status intact for diagnosis, but
        # let value-only consumers treat the missing certificate as blocking.
        return (
            self.materialization_status != "materialized"
            or self.certificate is None
        )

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


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class MaterializationAccount:
    """Typed account transported with a PIT materialization decision.

    This is an evidence carrier, not a permit to serve or mutate the retained
    statute.  It intentionally keeps the complete result account at a waist:
    status, selector dimensions, ambiguous addresses, every timeline issue,
    coverage certificate, and typed absence records all travel together.
    """

    materialization_status: MaterializationStatus
    statute_id: str
    as_of: str | None = None
    query_type: str | None = None
    territory: str | None = None
    required_dimensions: tuple[str, ...] = ()
    ambiguous_addresses: tuple[LegalAddress, ...] = ()
    issues: tuple[TimelineIssue, ...] = ()
    certificate: MaterializationCoverage | None = None
    tombstones: tuple[TombstoneRecord, ...] = ()
    temporary_expiry_presence_account: "TemporaryExpiryPresenceAccount | None" = None  # pep649-forward-ref: import cycle with temporary_expiry_presence
    residuals: tuple[Residual, ...] = ()
    is_degraded: bool = field(init=False)
    blocking_rule_ids: tuple[str, ...] = field(init=False)

    def __post_init__(self) -> None:
        if self.materialization_status not in _MATERIALIZATION_STATUSES:
            raise ValueError("MaterializationAccount.materialization_status is not supported")
        if not isinstance(self.statute_id, str) or not self.statute_id.strip():
            raise ValueError("MaterializationAccount.statute_id must be non-empty")
        if self.as_of is not None and not isinstance(self.as_of, str):
            raise TypeError("MaterializationAccount.as_of must be a string or None")
        if self.query_type is not None and not isinstance(self.query_type, str):
            raise TypeError("MaterializationAccount.query_type must be a string or None")
        if (self.as_of is None) != (self.query_type is None):
            raise ValueError(
                "MaterializationAccount.as_of and query_type must be supplied together"
            )
        if self.query_type is not None:
            if self.query_type not in _MATERIALIZATION_QUERY_TYPES:
                raise ValueError("MaterializationAccount.query_type is not supported")
            validate_selection_query(as_of=self.as_of or "", query_type=self.query_type)
        if self.territory is not None and not isinstance(self.territory, str):
            raise TypeError("MaterializationAccount.territory must be a string or None")

        if isinstance(self.required_dimensions, str):
            raise TypeError(
                "MaterializationAccount.required_dimensions must be an iterable of strings, "
                "not a string"
            )
        dimensions = tuple(self.required_dimensions)
        object.__setattr__(self, "required_dimensions", dimensions)
        if any(not isinstance(dimension, str) or not dimension for dimension in dimensions):
            raise ValueError("MaterializationAccount.required_dimensions must contain strings")
        if len(set(dimensions)) != len(dimensions):
            raise ValueError("MaterializationAccount.required_dimensions must be unique")

        ambiguous_addresses = tuple(self.ambiguous_addresses)
        object.__setattr__(self, "ambiguous_addresses", ambiguous_addresses)
        if any(not isinstance(address, LegalAddress) for address in ambiguous_addresses):
            raise TypeError(
                "MaterializationAccount.ambiguous_addresses must contain LegalAddress"
            )
        if len(set(ambiguous_addresses)) != len(ambiguous_addresses):
            raise ValueError("MaterializationAccount.ambiguous_addresses must be unique")

        issues = tuple(self.issues)
        object.__setattr__(self, "issues", issues)
        if any(not isinstance(issue, TimelineIssue) for issue in issues):
            raise TypeError("MaterializationAccount.issues must contain TimelineIssue")

        if self.certificate is not None and not isinstance(
            self.certificate, MaterializationCoverage
        ):
            raise TypeError(
                "MaterializationAccount.certificate must be MaterializationCoverage or None"
            )
        if self.certificate is not None:
            certificate = self.certificate
            if self.as_of != certificate.as_of:
                raise ValueError("MaterializationAccount.as_of must match certificate")
            if self.query_type != certificate.query_type:
                raise ValueError("MaterializationAccount.query_type must match certificate")
            if self.territory != certificate.territory:
                raise ValueError("MaterializationAccount.territory must match certificate")
            if self.required_dimensions != certificate.required_dimensions:
                raise ValueError(
                    "MaterializationAccount.required_dimensions must match certificate"
                )
            if certificate.ambiguous_address_count != len(ambiguous_addresses):
                raise ValueError(
                    "MaterializationAccount certificate ambiguous address count must match"
                )

        tombstones = tuple(self.tombstones)
        object.__setattr__(self, "tombstones", tombstones)
        if any(not isinstance(tombstone, TombstoneRecord) for tombstone in tombstones):
            raise TypeError("MaterializationAccount.tombstones must contain TombstoneRecord")
        tombstone_addresses = tuple(tombstone.address for tombstone in tombstones)
        if len(set(tombstone_addresses)) != len(tombstone_addresses):
            raise ValueError("MaterializationAccount.tombstones must have unique addresses")

        if self.temporary_expiry_presence_account is not None:
            from lawvm.core.temporary_expiry_presence import TemporaryExpiryPresenceAccount

            if not isinstance(
                self.temporary_expiry_presence_account,
                TemporaryExpiryPresenceAccount,
            ):
                raise TypeError(
                    "MaterializationAccount.temporary_expiry_presence_account must be "
                    "TemporaryExpiryPresenceAccount or None"
                )
            if self.as_of is not None and self.query_type is not None:
                _validate_temporary_expiry_selector(
                    self.temporary_expiry_presence_account,
                    as_of=self.as_of,
                    query_type=self.query_type,
                    territory=self.territory,
                    owner="MaterializationAccount",
                )

        residuals = tuple(self.residuals)
        object.__setattr__(self, "residuals", residuals)
        if any(not isinstance(residual, Residual) for residual in residuals):
            raise TypeError("MaterializationAccount.residuals must contain Residual")
        residual_reasons = {residual.reason for residual in residuals}
        blocking_residual_reasons = {
            residual.reason for residual in residuals if residual.blocking
        }
        if self.certificate is None:
            if MATERIALIZATION_MISSING_COVERAGE_RESIDUAL_REASON not in blocking_residual_reasons:
                raise ValueError(
                    "MaterializationAccount without a certificate must carry its "
                    "blocking coverage residual"
                )
        elif MATERIALIZATION_MISSING_COVERAGE_RESIDUAL_REASON in residual_reasons:
            raise ValueError(
                "MaterializationAccount with a certificate cannot carry its "
                "missing-certificate residual"
            )
        if self.materialization_status == "degraded_missing_scope":
            if not dimensions and not ambiguous_addresses:
                raise ValueError(
                    "MaterializationAccount degraded_missing_scope requires dimensions"
                )
            if MATERIALIZATION_MISSING_SCOPE_RESIDUAL_REASON not in blocking_residual_reasons:
                raise ValueError(
                    "MaterializationAccount degraded_missing_scope must carry its "
                    "blocking scope residual"
                )
        elif MATERIALIZATION_MISSING_SCOPE_RESIDUAL_REASON in residual_reasons:
            raise ValueError(
                "MaterializationAccount missing-scope residual has an incompatible status"
            )

        blocking_issues = tuple(issue for issue in issues if issue.blocking)
        if self.materialization_status == "materialized" and blocking_issues:
            raise ValueError(
                "MaterializationAccount materialized status cannot carry blocking issues"
            )
        if self.materialization_status == "materialized" and any(
            residual.blocking
            and residual.reason != MATERIALIZATION_MISSING_COVERAGE_RESIDUAL_REASON
            for residual in residuals
        ):
            raise ValueError(
                "MaterializationAccount materialized status cannot carry blocking residuals"
            )
        if self.materialization_status == "degraded_timeline_issues" and not blocking_issues:
            raise ValueError(
                "MaterializationAccount degraded_timeline_issues requires blocking issues"
            )

        blocking_rule_ids: list[str] = []
        for issue in issues:
            if issue.blocking and issue.rule_id not in blocking_rule_ids:
                blocking_rule_ids.append(issue.rule_id)
        for residual in residuals:
            if residual.blocking and residual.reason not in blocking_rule_ids:
                blocking_rule_ids.append(residual.reason)
        object.__setattr__(self, "blocking_rule_ids", tuple(blocking_rule_ids))
        object.__setattr__(
            self,
            "is_degraded",
            (
                self.materialization_status != "materialized"
                or self.certificate is None
                or bool(blocking_issues)
                or any(residual.blocking for residual in residuals)
            ),
        )

    def with_selector_context(
        self,
        *,
        statute_id: str,
        as_of: str,
        query_type: str,
        territory: str | None,
    ) -> MaterializationAccount:
        """Build a validated successor with an explicit refusal selector.

        A refusal may receive selector context from an adapter even when the
        producer's account had no coverage certificate. This successor keeps
        every evidence-bearing field and lets the account constructor
        recompute its derived degradation and blocking projections. A
        certificate, when present, remains authoritative for its selector;
        contradictory context is rejected before the successor is created.
        """

        if self.certificate is not None:
            for field, requested_value, observed_value in (
                ("as_of", as_of, self.certificate.as_of),
                ("query_type", query_type, self.certificate.query_type),
                ("territory", territory, self.certificate.territory),
            ):
                if requested_value != observed_value:
                    raise MaterializationSelectorContextMismatch(
                        field=field,
                        requested=requested_value,
                        observed=observed_value,
                    )
        return MaterializationAccount(
            materialization_status=self.materialization_status,
            statute_id=statute_id,
            as_of=as_of,
            query_type=query_type,
            territory=territory,
            required_dimensions=self.required_dimensions,
            ambiguous_addresses=self.ambiguous_addresses,
            issues=self.issues,
            certificate=self.certificate,
            tombstones=self.tombstones,
            temporary_expiry_presence_account=self.temporary_expiry_presence_account,
            residuals=self.residuals,
        )

    @classmethod
    def from_result(cls, result: MaterializationResult) -> MaterializationAccount:
        certificate = result.certificate
        residuals: list[Residual] = []
        if result.materialization_status == "degraded_missing_scope":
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
        if certificate is None:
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
        return cls(
            materialization_status=result.materialization_status,
            statute_id=result.statute.statute_id,
            as_of=certificate.as_of if certificate is not None else None,
            query_type=certificate.query_type if certificate is not None else None,
            territory=certificate.territory if certificate is not None else None,
            required_dimensions=result.required_dimensions,
            ambiguous_addresses=result.ambiguous_addresses,
            issues=result.issues,
            certificate=certificate,
            tombstones=result.tombstones,
            temporary_expiry_presence_account=result.temporary_expiry_presence_account,
            residuals=tuple(residuals),
        )

    def to_jsonable_dict(self) -> dict[str, JsonValue]:
        """Project the complete account at an explicit JSON boundary."""

        temporary_expiry: JsonValue = None
        if self.temporary_expiry_presence_account is not None:
            temporary_expiry = _temporary_expiry_account_wire_full(
                self.temporary_expiry_presence_account
            )
        certificate: JsonValue = None
        if self.certificate is not None:
            certificate = {
                "as_of": self.certificate.as_of,
                "query_type": self.certificate.query_type,
                "territory": self.certificate.territory,
                "selected_address_count": self.certificate.selected_address_count,
                "ambiguous_address_count": self.certificate.ambiguous_address_count,
                "required_dimensions": self.certificate.required_dimensions,
            }
        return {
            "materialization_status": self.materialization_status,
            "statute_id": self.statute_id,
            "as_of": self.as_of,
            "query_type": self.query_type,
            "territory": self.territory,
            "required_dimensions": self.required_dimensions,
            "ambiguous_addresses": tuple(
                _address_wire_full(address) for address in self.ambiguous_addresses
            ),
            "issues": tuple(_timeline_issue_wire_full(issue) for issue in self.issues),
            "certificate": certificate,
            "tombstones": tuple(_tombstone_wire_full(tombstone) for tombstone in self.tombstones),
            "temporary_expiry_presence_account": temporary_expiry,
            "residuals": tuple(
                _materialization_residual_wire(residual)
                for residual in self.residuals
            ),
        }


class MaterializationSelectorContextMismatch(ValueError):
    """A refusal context disagrees with the result's typed selector."""

    field: str
    requested: str | None
    observed: str | None

    def __init__(
        self,
        *,
        field: str,
        requested: str | None,
        observed: str | None,
    ) -> None:
        self.field = field
        self.requested = requested
        self.observed = observed
        super().__init__(
            f"materialization selector {field!r} disagrees with the typed "
            f"result: requested={requested!r}, observed={observed!r}"
        )


def _reconcile_selector_value(
    *,
    field: str,
    requested: str | None,
    observed: str | None,
) -> str | None:
    if requested is not None and observed is not None and requested != observed:
        raise MaterializationSelectorContextMismatch(
            field=field,
            requested=requested,
            observed=observed,
        )
    return requested if requested is not None else observed


class MaterializationUnavailableError(RuntimeError):
    """A value-only consumer attempted to use a non-clean PIT result.

    The core owns this refusal and its complete account.  API adapters may
    choose an HTTP representation, but they must not replace the account with
    a status-only exception.  Missing selector scope is a request problem
    (422), while blocking timeline evidence or a missing coverage certificate
    is temporary unavailability (503). Selector overrides are reconciled
    against the typed certificate; a mismatch is rejected rather than copied
    into a contradictory account.

    Production callers pass the result so no evidence is lost; adapters must
    construct a real typed result when testing the refusal path.
    """

    result: MaterializationResult
    account: MaterializationAccount
    consumer: str
    as_of: str
    statute_id: str
    query_type: str | None
    territory: str | None
    materialization_status: MaterializationStatus
    required_dimensions: tuple[str, ...]
    ambiguous_addresses: tuple[LegalAddress, ...]
    issues: tuple[TimelineIssue, ...]
    certificate: MaterializationCoverage | None
    tombstones: tuple[TombstoneRecord, ...]
    residuals: tuple[Residual, ...]
    blocking_rule_ids: tuple[str, ...]
    error_code: str
    http_status: int

    def __init__(
        self,
        result: MaterializationResult,
        *,
        consumer: str = "",
        as_of: str | None = None,
        statute_id: str | None = None,
        query_type: str | None = None,
        territory: str | None = None,
    ) -> None:
        if not consumer.strip():
            raise ValueError("MaterializationUnavailableError.consumer must be non-empty")
        if not result.is_degraded:
            raise ValueError(
                "MaterializationUnavailableError requires a blocking materialization result"
            )
        account = result.account
        effective_status = result.materialization_status
        effective_statute_id = (
            statute_id if statute_id is not None else result.statute.statute_id
        )
        if not effective_statute_id.strip():
            raise ValueError("MaterializationUnavailableError.statute_id must be non-empty")
        effective_as_of = _reconcile_selector_value(
            field="as_of",
            requested=as_of,
            observed=account.as_of,
        ) or ""
        effective_query_type = _reconcile_selector_value(
            field="query_type",
            requested=query_type,
            observed=account.query_type,
        )
        effective_territory = _reconcile_selector_value(
            field="territory",
            requested=territory,
            observed=account.territory,
        )
        if not effective_as_of:
            raise ValueError("MaterializationUnavailableError.as_of must be non-empty")
        if effective_query_type is None:
            raise ValueError("MaterializationUnavailableError.query_type must be non-empty")
        if effective_query_type not in _MATERIALIZATION_QUERY_TYPES:
            raise ValueError("MaterializationUnavailableError.query_type is unsupported")
        try:
            validate_selection_query(
                as_of=effective_as_of,
                query_type=effective_query_type,
            )
        except ValueError as exc:
            raise ValueError(
                f"MaterializationUnavailableError selector is invalid: {exc}"
            ) from exc
        account = account.with_selector_context(
            statute_id=effective_statute_id,
            as_of=effective_as_of,
            query_type=effective_query_type,
            territory=effective_territory,
        )
        self.result = result
        self.account = account
        self.consumer = consumer
        self.as_of = effective_as_of
        self.statute_id = effective_statute_id
        self.query_type = effective_query_type
        self.territory = effective_territory
        self.materialization_status = effective_status
        self.required_dimensions = account.required_dimensions
        self.ambiguous_addresses = account.ambiguous_addresses
        self.issues = account.issues
        self.certificate = account.certificate
        self.tombstones = account.tombstones
        self.residuals = account.residuals
        self.blocking_rule_ids = account.blocking_rule_ids
        if self.materialization_status == "degraded_missing_scope":
            self.error_code = "LAWVM_MATERIALIZATION_SCOPE_REQUIRED"
            self.http_status = 422
            detail = "requires explicit selector scope"
        elif any(
            residual.reason == MATERIALIZATION_MISSING_COVERAGE_RESIDUAL_REASON
            and residual.blocking
            for residual in account.residuals
        ):
            self.error_code = "LAWVM_MATERIALIZATION_UNAVAILABLE"
            self.http_status = 503
            detail = "has no coverage certificate"
        else:
            self.error_code = "LAWVM_MATERIALIZATION_UNAVAILABLE"
            self.http_status = 503
            detail = "has blocking timeline evidence"
        super().__init__(
            f"PIT materialization for {self.statute_id} as of {self.as_of} "
            f"{detail}; status={self.materialization_status!r}; "
            f"consumer={consumer!r}"
        )

    @property
    def blocking_issues(self) -> tuple[TimelineIssue, ...]:
        return tuple(issue for issue in self.issues if issue.blocking)

    def to_jsonable_dict(self) -> dict[str, JsonValue]:
        """Return the full refusal account for an outward transport."""

        return {
            "code": self.error_code,
            "statute_id": self.statute_id,
            "as_of": self.as_of,
            "consumer": self.consumer,
            "query_type": self.query_type,
            "territory": self.territory,
            "materialization": self.account.to_jsonable_dict(),
            "required_dimensions": self.required_dimensions,
            "ambiguous_addresses": tuple(
                _address_wire_full(address) for address in self.ambiguous_addresses
            ),
            "issues": tuple(_timeline_issue_wire_full(issue) for issue in self.issues),
            "blocking_rule_ids": self.blocking_rule_ids,
            "residuals": tuple(
                _materialization_residual_wire(residual)
                for residual in self.residuals
            ),
            "materialization_status": self.materialization_status,
            "detail": str(self),
        }


def require_materialized_statute(
    result: MaterializationResult,
    *,
    consumer: str,
    as_of: str | None = None,
    statute_id: str | None = None,
    query_type: str | None = None,
    territory: str | None = None,
) -> IRStatute:
    """Admit a PIT statute only when its materialization status is clean.

    This is the shared refusal owner for value-only consumers.  Diagnostic or
    state-accounting callers must consume :class:`MaterializationResult`
    directly and carry :attr:`MaterializationResult.account` forward.
    """

    if result.is_degraded:
        raise MaterializationUnavailableError(
            result,
            consumer=consumer,
            as_of=as_of,
            statute_id=statute_id,
            query_type=query_type,
            territory=territory,
        )
    return result.statute


def materialization_result_to_stage_account(
    result: MaterializationResult,
    *,
    compilation_issues: tuple[TimelineIssue, ...] = (),
) -> StageResult[IRStatute]:
    """Project a :class:`MaterializationResult` onto the canonical stage contract.

    The PIT materialization already computes the rich account
    (:class:`MaterializationCoverage` + typed :class:`TimelineIssue` issues +
    ambiguous addresses); ``compilation_issues`` carries diagnostics emitted
    by the timeline compiler that produced the input timelines. This surfaces
    that complete account alongside the value in
    ``StageResult[IRStatute]``.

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
    ambiguous address. Findings reuse the existing
    :func:`timeline_issues_to_findings` projection. Evidence/authority stay at
    the identity defaults — materialization mints no new source identity and
    carries no replay authority (the authority firewall).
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
    # Private pre-execution prerequisite.  This is retained only for opt-in plan
    # observation and is intentionally omitted from the durable artifact.
    base_seed_account: TimelineBaseSeedAccount | None = None
    # Joined private pre-execution observation; omitted from the durable artifact.
    preexecution_observation: TimelinePreExecutionObservation | None = None
    # Observation-only plan projection.  The incumbent timeline loop remains
    # the sole planner/executor; this carrier is populated only by an explicit
    # diagnostic observer and is intentionally absent from the durable result
    # artifact below.
    timeline_plan: TimelineCompilationPlan | None = None
    version_index_account: TimelineVersionIndexAccount | None = None
    # The complete input denominator and positively verified frozen output are
    # always populated by ``compile_timelines_ex``. They are internal,
    # unserialized, and omitted from the durable artifact below.
    complete_history_input_account: TimelineCompleteHistoryInputAccount | None = None
    frozen_output_product: TimelineFrozenOutputProduct | None = None
    output_verification_agreement: TimelineOutputVerificationAgreement | None = None
    # Compile-produced required-effect influence for later PIT-1. None on the
    # default empty-contribution compile. Omitted from the durable artifact.
    required_effect_influence_account: "TimelineRequiredEffectInfluenceAccount | None" = None  # pep649-forward-ref: same-module class defined later

    def __post_init__(
        self,
        _normalize: Callable[
            [Mapping[LegalAddress, ProvisionTimeline]],
            Mapping[LegalAddress, ProvisionTimeline],
        ] = _normalize_timelines,
        _issue_type: type[TimelineIssue] = TimelineIssue,
        _input_account_type: type[TimelineCompilationInputAccount] = (
            TimelineCompilationInputAccount
        ),
        _absence_context_type: type[TimelineAbsenceAdmissionContext] = (
            TimelineAbsenceAdmissionContext
        ),
        _base_seed_type: type[TimelineBaseSeedAccount] = TimelineBaseSeedAccount,
        _preexecution_type: type[TimelinePreExecutionObservation] = (
            TimelinePreExecutionObservation
        ),
        _plan_type: type[TimelineCompilationPlan] = TimelineCompilationPlan,
        _version_index_type: type[TimelineVersionIndexAccount] = (
            TimelineVersionIndexAccount
        ),
        _complete_history_type: type[TimelineCompleteHistoryInputAccount] = (
            TimelineCompleteHistoryInputAccount
        ),
        _verification_agreement_type: type[TimelineOutputVerificationAgreement] = (
            TimelineOutputVerificationAgreement
        ),
    ) -> None:
        object.__setattr__(self, "timelines", _normalize(self.timelines))
        object.__setattr__(self, "issues", tuple(self.issues))
        if any(not isinstance(issue, _issue_type) for issue in self.issues):
            raise TypeError("TimelineCompilationResult.issues must contain TimelineIssue")
        if self.input_account is not None and type(self.input_account) is not _input_account_type:
            raise TypeError(
                "TimelineCompilationResult.input_account must contain an exact "
                "TimelineCompilationInputAccount or None"
            )
        if self.absence_admission_context is not None and type(
            self.absence_admission_context
        ) is not _absence_context_type:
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
        if self.base_seed_account is not None and type(self.base_seed_account) is not _base_seed_type:
            raise TypeError(
                "TimelineCompilationResult.base_seed_account must contain an exact "
                "TimelineBaseSeedAccount or None"
            )
        if (
            self.preexecution_observation is not None
            and type(self.preexecution_observation) is not _preexecution_type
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
            if type(self.timeline_plan) is not _plan_type:
                raise TypeError(
                    "TimelineCompilationResult.timeline_plan must contain an exact "
                    "TimelineCompilationPlan or None"
                )
        if self.version_index_account is not None:
            if type(self.version_index_account) is not _version_index_type:
                raise TypeError(
                    "TimelineCompilationResult.version_index_account must contain "
                    "an exact TimelineVersionIndexAccount or None"
                )
        if (
            self.complete_history_input_account is not None
            and type(self.complete_history_input_account)
            is not _complete_history_type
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
            self.frozen_output_product is not None
            and type(self.frozen_output_product) is not TimelineFrozenOutputProduct
        ):
            raise TypeError(
                "TimelineCompilationResult.frozen_output_product must contain "
                "an exact TimelineFrozenOutputProduct or None"
            )
        if self.output_verification_agreement is not None and (
            type(self.output_verification_agreement)
            is not _verification_agreement_type
        ):
            raise TypeError(
                "TimelineCompilationResult.output_verification_agreement must "
                "contain an exact TimelineOutputVerificationAgreement or None"
            )
        if (self.frozen_output_product is None) != (
            self.output_verification_agreement is None
        ):
            raise ValueError(
                "TimelineCompilationResult requires the frozen output product "
                "and verifier agreement together"
            )
        if self.frozen_output_product is not None:
            agreement = self.output_verification_agreement
            if agreement is None:
                raise RuntimeError("verified frozen output pair lost its agreement")
            inventory = self.frozen_output_product.root_inventory
            if (
                agreement.value_map_root != inventory.value_map.baseline_root
                or agreement.occurrence_mapping_root
                != inventory.occurrence_mapping.baseline_root
                or agreement.output_account_root
                != inventory.output_account.baseline_root
            ):
                raise ValueError(
                    "TimelineCompilationResult verifier agreement must join all "
                    "three frozen output roots"
                )
        if self.required_effect_influence_account is not None:
            from lawvm.core.timeline_results import (  # noqa: PLC0415
                TimelineRequiredEffectInfluenceAccount as _InfluenceAccount,
            )

            if type(self.required_effect_influence_account) is not _InfluenceAccount:
                raise TypeError(
                    "TimelineCompilationResult.required_effect_influence_account "
                    "must contain an exact TimelineRequiredEffectInfluenceAccount "
                    "or None"
                )

    def to_wire_artifact(
        self,
        *,
        producer: str = "lawvm.core.timeline",
        version: str = "1",
        _input_account_wire: Callable[
            [TimelineCompilationInputAccount], dict[str, WireValue]
        ] = TimelineCompilationInputAccount.to_wire,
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
                    _input_account_wire(self.input_account)
                    if self.input_account is not None
                    else None
                ),
            },
            processing_status=status,
        )


# ---------------------------------------------------------------------------
# Checked-transition history input: Core-neutral terminal union, complete
# staged account, CORE-1 closed-account checker, CORE-2 producer derivation,
# and required-effect influence carriers with the pure activation relation.
#
# This region is additive and non-serving.  It imports nothing from any
# frontend, is not reached by ``compile_timelines_ex`` or ``TimelineMapWorkspace``,
# constructs no ``ProvisionVersion``, ``ProvisionWriteOrigin``, output subject,
# ``OutputKey``, or receipt, and mints no replay authority.
# ---------------------------------------------------------------------------

from lawvm.core.timeline_occurrence import (  # noqa: E402
    _COMMITTED_CONTRIBUTION_VERSION_PRODUCER_SCHEMA,
    _closed_output_subject_for_producer,
    _provision_version_root,
    CommittedContributionVersionProducer,
    OutputKey,
    TimelineCommittedContributionPrimaryOutputSubject,
    TimelineProducedVersionOutputRole,
    TimelineProducedVersionOutputSubject,
    TimelineProducedVersionRow,
)

TIMELINE_CHECKED_TRANSITION_HISTORY_INPUT_ACCOUNT_SCHEMA = (
    "timeline.checked_transition_history_input_account.internal.v1"
)
TIMELINE_CHECKED_TRANSITION_HISTORY_INPUT_ACCOUNT_RULE_ID = (
    "timeline.checked_transition_history_input_account.v1"
)
_TIMELINE_HISTORY_INPUT_TERMINAL_SCHEMA = (
    "timeline.history_input_terminal.internal.v1"
)
_TIMELINE_CONTRIBUTION_OCCURRENCE_SCHEMA = (
    "timeline.contribution_occurrence.internal.v1"
)
_TIMELINE_CONTRIBUTION_CANDIDATE_FACTS_SCHEMA = (
    "timeline.contribution_candidate_facts.internal.v1"
)
_TIMELINE_HISTORY_INPUT_POPULATION_SCHEMA = (
    "timeline.history_input_terminal_population.internal.v1"
)
_TIMELINE_CHECKED_TRANSITION_SOURCE_ROOTS_SCHEMA = (
    "timeline.checked_transition_source_account_roots.internal.v1"
)
_TIMELINE_REQUIRED_EFFECT_INFLUENCE_SCHEMA = (
    "timeline.required_effect_influence.internal.v1"
)
_TIMELINE_REQUIRED_EFFECT_INFLUENCE_ACCOUNT_SCHEMA = (
    "timeline.required_effect_influence_account.internal.v1"
)
_TIMELINE_COMPLETE_HISTORY_INPUT_CHECK_SCHEMA = (
    "timeline.complete_history_input_check.internal.v1"
)
_TIMELINE_COMMITTED_CONTRIBUTION_PRODUCER_DERIVATION_SCHEMA = (
    "timeline.committed_contribution_producer_derivation.internal.v1"
)
_TIMELINE_COMMITTED_CONTRIBUTION_ORIGIN_DERIVATION_SCHEMA = (
    "timeline.committed_contribution_origin_derivation.internal.v1"
)
_TIMELINE_COMMITTED_CONTRIBUTION_CANDIDATE_DERIVATION_SCHEMA = (
    "timeline.committed_contribution_candidate_derivation.internal.v1"
)
_TIMELINE_COMMITTED_CONTRIBUTION_CANDIDATE_VERSION_SCHEMA = (
    "timeline.committed_contribution_candidate_version.internal.v1"
)
_TIMELINE_COMMITTED_CONTRIBUTION_PRIMARY_OUTPUT_DERIVATION_SCHEMA = (
    "timeline.committed_contribution_primary_output_derivation.internal.v1"
)
_TIMELINE_COMMITTED_CONTRIBUTION_VERSION_INDEX_ITEM_SCHEMA = (
    "timeline.committed_contribution_version_index_item.internal.v1"
)
_TIMELINE_CONTRIBUTION_VERSION_INDEX_SCHEMA = (
    "timeline.contribution_version_index.internal.v1"
)
_TIMELINE_COMMITTED_CONTRIBUTION_ZERO_OUTPUT_RECEIPT_SCHEMA = (
    "timeline.committed_contribution_zero_output_receipt.internal.v1"
)
_TIMELINE_CONTRIBUTION_ZERO_OUTPUT_RECEIPTS_SCHEMA = (
    "timeline.contribution_zero_output_receipts.internal.v1"
)
_TIMELINE_CHECKED_TRANSITION_HISTORY_INPUT_FROZEN_SCHEMA = (
    "timeline.checked_transition_history_input.frozen.v4"
)
_TIMELINE_INFLUENCE_ACCOUNT_CLASSIFICATION_SCHEMA = (
    "timeline.required_effect_influence_account_classification.internal.v1"
)
_CONTRIBUTION_ZERO_OUTPUT_SPECIES = frozenset({"benign", "exclusion", "unresolved"})
_CONTRIBUTION_SNAPSHOT_OWNERSHIP = "complete_subtree"
_CONTRIBUTION_VARIANT_KIND = "permanent"


class TimelineHistoryInputSourceTerminalKind(Enum):
    """Closed source-kind discriminator for one checked-transition history input.

    These names classify history inputs; none is an executable transition
    command and the enum carries no permission.  Membership of a kind in one
    terminal species is fixed by the closed relation tables below.
    """

    REPLACE_SUCCESSOR_INPUT = "replace_successor_input"
    REPLACE_BENIGN_HEAD_PRESERVED = "replace_benign_head_preserved"
    REPLACE_ATTEMPT_REJECTED = "replace_attempt_rejected"
    REPLACE_ATTEMPT_WITHHELD = "replace_attempt_withheld"
    REPLACE_ATTEMPT_UNAVAILABLE = "replace_attempt_unavailable"
    REPLACE_ATTEMPT_CONTRADICTED = "replace_attempt_contradicted"
    EXCLUDED_HISTORY_DOMAIN = "excluded_history_domain"
    EXCLUDED_APPLICABILITY = "excluded_applicability"
    UNAVAILABLE_FIXED_DATE_FACT = "unavailable_fixed_date_fact"
    CONTRADICTED_FIXED_DATE_FACT = "contradicted_fixed_date_fact"
    INVALID_BOUNDARY_INPUT = "invalid_boundary_input"
    W2A_NON_POSITIVE_MEMBER = "w2a_non_positive_member"
    UNREADABLE_NON_POSITIVE_MEMBER_SLOT = "unreadable_non_positive_member_slot"
    W2A_UPSTREAM_RESIDUAL = "w2a_upstream_residual"
    UNREADABLE_UPSTREAM_RESIDUAL_SLOT = "unreadable_upstream_residual_slot"
    W2B_ACCOUNT_ONLY_CLOSURE_RESIDUAL = "w2b_account_only_closure_residual"
    W2C_ACCOUNT_ONLY_TRANSITION_RESIDUAL = "w2c_account_only_transition_residual"
    W2B_INCLUDED_OCCURRENCE_WITHOUT_PRODUCED_PLAN = (
        "w2b_included_occurrence_without_produced_plan"
    )


_K = TimelineHistoryInputSourceTerminalKind
_COMMITTED_VERSION_KINDS = frozenset({_K.REPLACE_SUCCESSOR_INPUT})
_BENIGN_NO_WRITE_KINDS = frozenset({_K.REPLACE_BENIGN_HEAD_PRESERVED})
_PROVED_EXCLUSION_KINDS = frozenset(
    {_K.EXCLUDED_HISTORY_DOMAIN, _K.EXCLUDED_APPLICABILITY}
)
_REPLACE_ATTEMPT_NEGATIVE_KINDS = frozenset(
    {
        _K.REPLACE_ATTEMPT_REJECTED,
        _K.REPLACE_ATTEMPT_WITHHELD,
        _K.REPLACE_ATTEMPT_UNAVAILABLE,
        _K.REPLACE_ATTEMPT_CONTRADICTED,
    }
)
_PLAN_CLOSURE_NEGATIVE_KINDS = frozenset(
    {
        _K.UNAVAILABLE_FIXED_DATE_FACT,
        _K.CONTRADICTED_FIXED_DATE_FACT,
        _K.INVALID_BOUNDARY_INPUT,
    }
)
_UNRESOLVED_REQUIRED_EFFECT_KINDS = frozenset(
    {
        *_REPLACE_ATTEMPT_NEGATIVE_KINDS,
        *_PLAN_CLOSURE_NEGATIVE_KINDS,
        _K.W2A_NON_POSITIVE_MEMBER,
        _K.UNREADABLE_NON_POSITIVE_MEMBER_SLOT,
        _K.W2A_UPSTREAM_RESIDUAL,
        _K.UNREADABLE_UPSTREAM_RESIDUAL_SLOT,
        _K.W2B_ACCOUNT_ONLY_CLOSURE_RESIDUAL,
        _K.W2C_ACCOUNT_ONLY_TRANSITION_RESIDUAL,
        _K.W2B_INCLUDED_OCCURRENCE_WITHOUT_PRODUCED_PLAN,
    }
)
# The invalid-or-unreadable arm is declared by the closed union but no
# first-profile source kind populates it: malformed bodies, checker
# disagreements, and implementation faults stay in their fail-loud channels.
_INVALID_OR_UNREADABLE_KINDS: frozenset[TimelineHistoryInputSourceTerminalKind] = (
    frozenset()
)


def contribution_zero_output_species_for_source_terminal_kind(
    kind: TimelineHistoryInputSourceTerminalKind,
) -> str:
    """Map one closed source-terminal kind to its conserved W1-4 species.

    The kind partitions are the same closed tables the terminal carriers already
    use.  A carried species string that disagrees with its kind is refused.
    """

    if type(kind) is not TimelineHistoryInputSourceTerminalKind:
        raise TypeError(
            "zero-output species requires an exact "
            "TimelineHistoryInputSourceTerminalKind"
        )
    if kind in _BENIGN_NO_WRITE_KINDS:
        return "benign"
    if kind in _PROVED_EXCLUSION_KINDS:
        return "exclusion"
    if kind in _UNRESOLVED_REQUIRED_EFFECT_KINDS:
        return "unresolved"
    raise ValueError(
        f"source terminal kind {kind.value!r} admits no zero-output species"
    )


_ACCOUNT_RESIDUAL_STAGE_KINDS = frozenset(
    {
        _K.W2A_UPSTREAM_RESIDUAL,
        _K.UNREADABLE_UPSTREAM_RESIDUAL_SLOT,
        _K.W2B_ACCOUNT_ONLY_CLOSURE_RESIDUAL,
        _K.W2C_ACCOUNT_ONLY_TRANSITION_RESIDUAL,
    }
)
_MEMBER_STAGE_KINDS = frozenset(
    kind for kind in _K if kind not in _ACCOUNT_RESIDUAL_STAGE_KINDS
)
def _require_canonical_path(
    value: tuple[tuple[str, str], ...],
    name: str,
) -> tuple[tuple[str, str], ...]:
    if type(value) is not tuple or not value:
        raise ValueError(f"{name} must be a non-empty exact path tuple")
    for index, step in enumerate(value):
        if type(step) is not tuple or len(step) != 2:
            raise TypeError(f"{name}[{index}] must be an exact (kind, label) pair")
        kind, label = step
        if type(kind) is not str or not kind.strip() or kind != kind.strip():
            raise TypeError(f"{name}[{index}] kind must be non-blank canonical text")
        if type(label) is not str or label != label.strip():
            raise TypeError(f"{name}[{index}] label must be canonical text")
    return value


def _path_wire(path: tuple[tuple[str, str], ...]) -> list[list[str]]:
    return [[kind, label] for kind, label in path]


def _require_iso_date(
    value: JsonValue,
    name: str,
    _require_text: Callable[..., str] = _require_text,
) -> str:
    typed = _require_text(value, name)
    if len(typed) != 10:
        raise ValueError(f"{name} must be an exact YYYY-MM-DD date")
    try:
        parsed = datetime.date.fromisoformat(typed)
    except ValueError as error:
        raise ValueError(f"{name} must be an exact YYYY-MM-DD date") from error
    if parsed.isoformat() != typed:
        raise ValueError(f"{name} must be an exact YYYY-MM-DD date")
    return typed


def _require_non_negative_int(value: JsonValue, name: str) -> int:
    if type(value) is not int or value < 0:
        raise ValueError(f"{name} must be a non-negative int")
    return value


def _require_kind(
    value: TimelineHistoryInputSourceTerminalKind,
    allowed: frozenset[TimelineHistoryInputSourceTerminalKind],
    name: str,
) -> TimelineHistoryInputSourceTerminalKind:
    if type(value) is not TimelineHistoryInputSourceTerminalKind:
        raise TypeError(f"{name} must be an exact TimelineHistoryInputSourceTerminalKind")
    if value not in allowed:
        raise ValueError(f"{name} {value.value!r} is not admitted by this terminal species")
    return value


def _require_reason_codes(value: tuple[str, ...], name: str) -> tuple[str, ...]:
    if type(value) is not tuple or not value:
        raise ValueError(f"{name} must be a non-empty exact tuple")
    for index, code in enumerate(value):
        if type(code) is not str or not code.strip() or code != code.strip():
            raise TypeError(f"{name}[{index}] must be non-blank canonical text")
    return value


def _require_content_hash(value: JsonValue, name: str) -> str:
    if type(value) is not str or len(value) != 64 or any(
        char not in "0123456789abcdef" for char in value
    ):
        raise ValueError(f"{name} must be a lowercase sha256 hex digest")
    return value


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class KnownEffectiveInstant:
    """Exact ISO-date instant on and after which an influence is active.

    Independent semantic value: ``value``.  Nothing is derived; it carries no
    scope, work, or permission.
    """

    value: str

    def __post_init__(
        self,
        _require_date: Callable[[JsonValue, str], str] = _require_iso_date,
    ) -> None:
        _require_date(self.value, "KnownEffectiveInstant.value")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class UnknownEffectiveInstant:
    """Explicitly unknown activation instant.

    An unknown instant activates for every query of the affected work.  It is
    a closed variant, never ``None`` and never an empty string.
    """


TimelineEffectiveInstantActivation = KnownEffectiveInstant | UnknownEffectiveInstant


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ExactInfluenceScope:
    """Exact write region plus opaque upstream dependency coordinates.

    Independent semantic values: ``write_region`` (canonical path) and
    ``dependency_paths`` (opaque upstream text coordinates that Core does not
    interpret).  A non-empty dependency list widens activation to the whole
    affected work because Core owns no codec for those coordinates.
    """

    write_region: tuple[tuple[str, str], ...]
    dependency_paths: tuple[str, ...]

    def __post_init__(
        self,
        _require_path: Callable[
            [tuple[tuple[str, str], ...], str], tuple[tuple[str, str], ...]
        ] = _require_canonical_path,
    ) -> None:
        _require_path(self.write_region, "ExactInfluenceScope.write_region")
        if type(self.dependency_paths) is not tuple:
            raise TypeError("ExactInfluenceScope.dependency_paths must be an exact tuple")
        for index, path in enumerate(self.dependency_paths):
            if type(path) is not str or not path.strip():
                raise TypeError(
                    f"ExactInfluenceScope.dependency_paths[{index}] must be non-blank text"
                )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class UnknownInfluenceScope:
    """Explicitly unknown scope: the influence covers the whole affected work."""


TimelineInfluenceScope = ExactInfluenceScope | UnknownInfluenceScope


class _TimelineUnresolvedFieldPresence(Enum):
    """Declared presence of one unresolved-terminal field."""

    REQUIRED = "required"
    OPTIONAL = "optional"
    ABSENT = "absent"


class _TimelineUnresolvedScopeShape(Enum):
    """Declared scope variant for one unresolved-terminal kind."""

    EXACT = "exact"
    UNKNOWN = "unknown"


class _TimelineUnresolvedActivationShape(Enum):
    """Declared activation variant for one unresolved-terminal kind."""

    KNOWN = "known"
    UNKNOWN = "unknown"


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _TimelineUnresolvedKindConstraintShape:
    """Single declaration consumed by constructor and receiving grammars."""

    source_terminal_kind: TimelineHistoryInputSourceTerminalKind
    input_owner_ref: _TimelineUnresolvedFieldPresence
    source_member_order: _TimelineUnresolvedFieldPresence
    affecting_work_id: _TimelineUnresolvedFieldPresence
    compiled_occurrence_root: _TimelineUnresolvedFieldPresence
    plan_member_ref: _TimelineUnresolvedFieldPresence
    checked_transition_outcome_root: _TimelineUnresolvedFieldPresence
    outer_result_reason: _TimelineUnresolvedFieldPresence
    scope: _TimelineUnresolvedScopeShape
    activation: _TimelineUnresolvedActivationShape


_REQUIRED_UNRESOLVED_FIELD = _TimelineUnresolvedFieldPresence.REQUIRED
_OPTIONAL_UNRESOLVED_FIELD = _TimelineUnresolvedFieldPresence.OPTIONAL
_ABSENT_UNRESOLVED_FIELD = _TimelineUnresolvedFieldPresence.ABSENT
_EXACT_UNRESOLVED_SCOPE = _TimelineUnresolvedScopeShape.EXACT
_UNKNOWN_UNRESOLVED_SCOPE = _TimelineUnresolvedScopeShape.UNKNOWN
_KNOWN_UNRESOLVED_ACTIVATION = _TimelineUnresolvedActivationShape.KNOWN
_UNKNOWN_UNRESOLVED_ACTIVATION = _TimelineUnresolvedActivationShape.UNKNOWN

_TIMELINE_UNRESOLVED_KIND_CONSTRAINT_SHAPES = (
    *(
        _TimelineUnresolvedKindConstraintShape(
            source_terminal_kind=kind,
            input_owner_ref=_REQUIRED_UNRESOLVED_FIELD,
            source_member_order=_REQUIRED_UNRESOLVED_FIELD,
            affecting_work_id=_REQUIRED_UNRESOLVED_FIELD,
            compiled_occurrence_root=_REQUIRED_UNRESOLVED_FIELD,
            plan_member_ref=_REQUIRED_UNRESOLVED_FIELD,
            checked_transition_outcome_root=_REQUIRED_UNRESOLVED_FIELD,
            outer_result_reason=_ABSENT_UNRESOLVED_FIELD,
            scope=_EXACT_UNRESOLVED_SCOPE,
            activation=_KNOWN_UNRESOLVED_ACTIVATION,
        )
        for kind in (
            _K.REPLACE_ATTEMPT_REJECTED,
            _K.REPLACE_ATTEMPT_WITHHELD,
            _K.REPLACE_ATTEMPT_UNAVAILABLE,
            _K.REPLACE_ATTEMPT_CONTRADICTED,
        )
    ),
    *(
        _TimelineUnresolvedKindConstraintShape(
            source_terminal_kind=kind,
            input_owner_ref=_REQUIRED_UNRESOLVED_FIELD,
            source_member_order=_REQUIRED_UNRESOLVED_FIELD,
            affecting_work_id=_REQUIRED_UNRESOLVED_FIELD,
            compiled_occurrence_root=_REQUIRED_UNRESOLVED_FIELD,
            plan_member_ref=_ABSENT_UNRESOLVED_FIELD,
            checked_transition_outcome_root=_ABSENT_UNRESOLVED_FIELD,
            outer_result_reason=_ABSENT_UNRESOLVED_FIELD,
            scope=_EXACT_UNRESOLVED_SCOPE,
            activation=_UNKNOWN_UNRESOLVED_ACTIVATION,
        )
        for kind in (
            _K.UNAVAILABLE_FIXED_DATE_FACT,
            _K.CONTRADICTED_FIXED_DATE_FACT,
            _K.INVALID_BOUNDARY_INPUT,
        )
    ),
    _TimelineUnresolvedKindConstraintShape(
        source_terminal_kind=_K.W2B_INCLUDED_OCCURRENCE_WITHOUT_PRODUCED_PLAN,
        input_owner_ref=_REQUIRED_UNRESOLVED_FIELD,
        source_member_order=_REQUIRED_UNRESOLVED_FIELD,
        affecting_work_id=_REQUIRED_UNRESOLVED_FIELD,
        compiled_occurrence_root=_REQUIRED_UNRESOLVED_FIELD,
        plan_member_ref=_ABSENT_UNRESOLVED_FIELD,
        checked_transition_outcome_root=_ABSENT_UNRESOLVED_FIELD,
        outer_result_reason=_REQUIRED_UNRESOLVED_FIELD,
        scope=_EXACT_UNRESOLVED_SCOPE,
        activation=_UNKNOWN_UNRESOLVED_ACTIVATION,
    ),
    _TimelineUnresolvedKindConstraintShape(
        source_terminal_kind=_K.W2A_NON_POSITIVE_MEMBER,
        input_owner_ref=_REQUIRED_UNRESOLVED_FIELD,
        source_member_order=_REQUIRED_UNRESOLVED_FIELD,
        affecting_work_id=_OPTIONAL_UNRESOLVED_FIELD,
        compiled_occurrence_root=_ABSENT_UNRESOLVED_FIELD,
        plan_member_ref=_ABSENT_UNRESOLVED_FIELD,
        checked_transition_outcome_root=_ABSENT_UNRESOLVED_FIELD,
        outer_result_reason=_ABSENT_UNRESOLVED_FIELD,
        scope=_UNKNOWN_UNRESOLVED_SCOPE,
        activation=_UNKNOWN_UNRESOLVED_ACTIVATION,
    ),
    *(
        _TimelineUnresolvedKindConstraintShape(
            source_terminal_kind=kind,
            input_owner_ref=_ABSENT_UNRESOLVED_FIELD,
            source_member_order=_ABSENT_UNRESOLVED_FIELD,
            affecting_work_id=_OPTIONAL_UNRESOLVED_FIELD,
            compiled_occurrence_root=_ABSENT_UNRESOLVED_FIELD,
            plan_member_ref=_ABSENT_UNRESOLVED_FIELD,
            checked_transition_outcome_root=_ABSENT_UNRESOLVED_FIELD,
            outer_result_reason=_ABSENT_UNRESOLVED_FIELD,
            scope=_UNKNOWN_UNRESOLVED_SCOPE,
            activation=_UNKNOWN_UNRESOLVED_ACTIVATION,
        )
        for kind in (
            _K.UNREADABLE_NON_POSITIVE_MEMBER_SLOT,
            _K.W2A_UPSTREAM_RESIDUAL,
            _K.UNREADABLE_UPSTREAM_RESIDUAL_SLOT,
            _K.W2B_ACCOUNT_ONLY_CLOSURE_RESIDUAL,
            _K.W2C_ACCOUNT_ONLY_TRANSITION_RESIDUAL,
        )
    ),
)


def _timeline_unresolved_kind_constraint_shape(
    kind: TimelineHistoryInputSourceTerminalKind,
) -> _TimelineUnresolvedKindConstraintShape:
    for shape in _TIMELINE_UNRESOLVED_KIND_CONSTRAINT_SHAPES:
        if shape.source_terminal_kind is kind:
            return shape
    raise ValueError(f"unresolved terminal kind {kind.value!r} has no constraint shape")


def _require_unresolved_constructor_field_presence(
    *,
    value: str | int | None,
    presence: _TimelineUnresolvedFieldPresence,
    name: str,
    kind: TimelineHistoryInputSourceTerminalKind,
) -> None:
    if presence is _TimelineUnresolvedFieldPresence.REQUIRED and value is None:
        raise ValueError(f"{name} is required for the kind {kind.value!r}")
    if presence is _TimelineUnresolvedFieldPresence.ABSENT and value is not None:
        raise ValueError(f"{name} must be absent for the kind {kind.value!r}")


def _activation_wire(
    activation: TimelineEffectiveInstantActivation,
) -> dict[str, WireValue]:
    if type(activation) is KnownEffectiveInstant:
        return {"kind": "known", "value": activation.value}
    if type(activation) is UnknownEffectiveInstant:
        return {"kind": "unknown", "value": None}
    raise TypeError(
        "activation must be an exact KnownEffectiveInstant or UnknownEffectiveInstant"
    )


def _scope_wire(
    scope: TimelineInfluenceScope,
    _project_path: Callable[[tuple[tuple[str, str], ...]], list[list[str]]] = _path_wire,
) -> dict[str, WireValue]:
    if type(scope) is ExactInfluenceScope:
        return {
            "kind": "exact",
            "write_region": _project_path(scope.write_region),
            "dependency_paths": list(scope.dependency_paths),
        }
    if type(scope) is UnknownInfluenceScope:
        return {"kind": "unknown", "write_region": None, "dependency_paths": None}
    raise TypeError("scope must be an exact ExactInfluenceScope or UnknownInfluenceScope")


class TimelineContributionSourceRepresentation(Enum):
    """Closed statement of how a committed contribution represents its source.

    The first profile carries no lossless ``OperationSource``; the candidate's
    ``source`` is the ruled empty representation and the source work lives in
    ``affecting_work_id``.
    """

    ABSENT_OPERATION_SOURCE = "absent_operation_source"


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineContributionCandidateFacts:
    """Origin-independent ``ProvisionVersion`` facts for one committed terminal.

    Four-way field freedom: every field here is DERIVED by
    ``TimelineCommittedVersionInput`` from its admitted terminal facts and the
    fixed first-profile policy; nothing is independently supplied and nothing
    references an origin, producer, role, subject, key, or receipt.  The
    constructor is public only so the CORE-1 checker can recompute the same
    value; it rejects any value outside the fixed profile.
    """

    effective: str
    enacted: str
    expires: str
    variant_kind: str
    source_representation: TimelineContributionSourceRepresentation
    operation_sequence: int
    applicability_count: int
    content_hash: str
    snapshot_ownership: str
    facts_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(
        self,
        _require_date: Callable[[JsonValue, str], str] = _require_iso_date,
        _require_hash: Callable[[JsonValue, str], str] = _require_content_hash,
        _require_int: Callable[[JsonValue, str], int] = _require_non_negative_int,
        _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
        _schema: str = _TIMELINE_CONTRIBUTION_CANDIDATE_FACTS_SCHEMA,
    ) -> None:
        _require_date(self.effective, "TimelineContributionCandidateFacts.effective")
        if type(self.enacted) is not str or self.enacted != "":
            raise ValueError(
                "TimelineContributionCandidateFacts.enacted is the fixed empty absence"
            )
        if type(self.expires) is not str or self.expires != "":
            raise ValueError(
                "TimelineContributionCandidateFacts.expires is fixed empty by profile"
            )
        if type(self.variant_kind) is not str or (
            self.variant_kind != _CONTRIBUTION_VARIANT_KIND
        ):
            raise ValueError(
                "TimelineContributionCandidateFacts.variant_kind is fixed permanent"
            )
        if type(self.source_representation) is not TimelineContributionSourceRepresentation:
            raise TypeError(
                "TimelineContributionCandidateFacts.source_representation must be exact"
            )
        _require_int(
            self.operation_sequence,
            "TimelineContributionCandidateFacts.operation_sequence",
        )
        if type(self.applicability_count) is not int or self.applicability_count != 0:
            raise ValueError(
                "TimelineContributionCandidateFacts.applicability_count is fixed zero"
            )
        _require_hash(self.content_hash, "TimelineContributionCandidateFacts.content_hash")
        if (
            type(self.snapshot_ownership) is not str
            or self.snapshot_ownership != _CONTRIBUTION_SNAPSHOT_OWNERSHIP
            or self.snapshot_ownership not in TIMELINE_SNAPSHOT_OWNERSHIP_VALUES
        ):
            raise ValueError(
                "TimelineContributionCandidateFacts.snapshot_ownership is fixed "
                "complete_subtree"
            )
        object.__setattr__(
            self,
            "facts_root",
            _identity_hash(
                {
                    "schema": _schema,
                    "effective": self.effective,
                    "enacted": self.enacted,
                    "expires": self.expires,
                    "variant_kind": self.variant_kind,
                    "source_representation": self.source_representation.value,
                    "operation_sequence": self.operation_sequence,
                    "applicability_count": self.applicability_count,
                    "content_hash": self.content_hash,
                    "snapshot_ownership": self.snapshot_ownership,
                }
            ),
        )


def _contribution_occurrence_root(
    *,
    profile_id: str,
    source_terminal_kind: TimelineHistoryInputSourceTerminalKind,
    compiled_occurrence_root: str,
    plan_value_root: str,
    plan_member_ref: str,
    checked_transition_outcome_root: str,
    affecting_work_id: str,
    affected_work_id: str,
    resolved_target_path: tuple[tuple[str, str], ...],
    transition_instant: str,
    state_revision: int,
    source_member_order: int,
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
    _project_path: Callable[[tuple[tuple[str, str], ...]], list[list[str]]] = _path_wire,
    _schema: str = _TIMELINE_CONTRIBUTION_OCCURRENCE_SCHEMA,
) -> str:
    """Intrinsic contribution occurrence identity (§4.1/§4.3).

    Landed content, source-witness evidence, checker agreements, account
    roots, workspace handles, list coordinates, and final map positions do
    not enter this identity.
    """

    return _identity_hash(
        {
            "schema": _schema,
            "profile_id": profile_id,
            "source_terminal_kind": source_terminal_kind.value,
            "compiled_occurrence_root": compiled_occurrence_root,
            "plan_value_root": plan_value_root,
            "plan_member_ref": plan_member_ref,
            "checked_transition_outcome_root": checked_transition_outcome_root,
            "affecting_work_id": affecting_work_id,
            "affected_work_id": affected_work_id,
            "resolved_target_path": _project_path(resolved_target_path),
            "transition_instant": transition_instant,
            "state_revision": state_revision,
            "source_member_order": source_member_order,
        }
    )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineCommittedVersionInput:
    """One checked committed-version terminal: the single positive owner.

    Four-way field freedom:

    * Independent semantic values: the detached ``landed_section`` snapshot is
      a separately supplied immutable value; it is never synthesized from any
      root.
    * Jointly constrained: occurrence, plan member, affecting/affected work,
      canonical target, instant, transition outcome, pre-attempt revision,
      source order, returned afterstate, checked postcondition, and landed
      content must satisfy the frontend's FI joins; this carrier requires the
      Core-visible joins (target/landed-node agreement, postcondition equal to
      returned afterstate).
    * Derived (``init=False``): ``landed_section_root``,
      ``contribution_occurrence_root`` (intrinsic identity),
      ``candidate_facts`` (origin-independent), and ``terminal_root``.
    * Independent evidence that may disagree: ``transition_check_root`` and
      ``disposition_root`` are retained evidence roots; they enter the
      terminal root but never the intrinsic occurrence identity.

    The terminal carries NO write origin, producer root, candidate root,
    output role, output subject, ``OutputKey``, workspace handle, final
    coordinate, or receipt.
    """

    profile_id: str
    source_terminal_kind: TimelineHistoryInputSourceTerminalKind
    input_unit_ref: str
    input_owner_ref: str
    compiled_occurrence_root: str
    plan_value_root: str
    plan_member_ref: str
    checked_transition_outcome_root: str
    transition_check_root: str
    disposition_root: str
    affecting_work_id: str
    affected_work_id: str
    resolved_target_path: tuple[tuple[str, str], ...]
    transition_instant: str
    state_revision: int
    source_member_order: int
    landed_section: ImmutableIRStateSnapshot
    checked_postcondition_root: str
    returned_afterstate_root: str
    landed_section_root: str = field(init=False)
    contribution_occurrence_root: str = field(init=False)
    candidate_facts: TimelineContributionCandidateFacts = field(init=False)
    terminal_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue, str], str] = _require_sha256_root,
        _require_text: Callable[..., str] = _require_text,
        _require_date: Callable[[JsonValue, str], str] = _require_iso_date,
        _require_int: Callable[[JsonValue, str], int] = _require_non_negative_int,
        _require_path: Callable[
            [tuple[tuple[str, str], ...], str], tuple[tuple[str, str], ...]
        ] = _require_canonical_path,
        _require_kind: Callable[..., TimelineHistoryInputSourceTerminalKind] = (
            _require_kind
        ),
        _content_hash: Callable[[IRNode | None], str] = irnode_content_hash,
        _occurrence_root: Callable[..., str] = _contribution_occurrence_root,
        _facts_type: type[TimelineContributionCandidateFacts] = (
            TimelineContributionCandidateFacts
        ),
        _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
        _schema: str = _TIMELINE_HISTORY_INPUT_TERMINAL_SCHEMA,
    ) -> None:
        name = "TimelineCommittedVersionInput"
        _require_text(self.profile_id, f"{name}.profile_id")
        _require_kind(
            self.source_terminal_kind,
            _COMMITTED_VERSION_KINDS,
            f"{name}.source_terminal_kind",
        )
        for field_name, value in (
            ("input_unit_ref", self.input_unit_ref),
            ("input_owner_ref", self.input_owner_ref),
            ("compiled_occurrence_root", self.compiled_occurrence_root),
            ("plan_value_root", self.plan_value_root),
            ("plan_member_ref", self.plan_member_ref),
            ("checked_transition_outcome_root", self.checked_transition_outcome_root),
            ("transition_check_root", self.transition_check_root),
            ("disposition_root", self.disposition_root),
            ("checked_postcondition_root", self.checked_postcondition_root),
            ("returned_afterstate_root", self.returned_afterstate_root),
        ):
            _require_root(value, f"{name}.{field_name}")
        _require_text(self.affecting_work_id, f"{name}.affecting_work_id")
        _require_text(self.affected_work_id, f"{name}.affected_work_id")
        _require_path(self.resolved_target_path, f"{name}.resolved_target_path")
        _require_date(self.transition_instant, f"{name}.transition_instant")
        _require_int(self.state_revision, f"{name}.state_revision")
        _require_int(self.source_member_order, f"{name}.source_member_order")
        if type(self.landed_section) is not ImmutableIRStateSnapshot:
            raise TypeError(f"{name}.landed_section must be an exact ImmutableIRStateSnapshot")
        if self.landed_section.snapshot_root != self.landed_section.recompute_root():
            raise ValueError(f"{name}.landed_section root does not recompute")
        landed = self.landed_section.to_ir_node()
        target_kind, target_label = self.resolved_target_path[-1]
        landed_label = landed.label if landed.label is not None else ""
        if landed.kind.value != target_kind or landed_label != target_label:
            raise ValueError(
                f"{name}.landed_section is not the node named by the exact target path"
            )
        if self.checked_postcondition_root != self.returned_afterstate_root:
            raise ValueError(
                f"{name}.checked_postcondition_root must equal the returned afterstate root"
            )
        object.__setattr__(self, "landed_section_root", self.landed_section.snapshot_root)
        object.__setattr__(
            self,
            "contribution_occurrence_root",
            _occurrence_root(
                profile_id=self.profile_id,
                source_terminal_kind=self.source_terminal_kind,
                compiled_occurrence_root=self.compiled_occurrence_root,
                plan_value_root=self.plan_value_root,
                plan_member_ref=self.plan_member_ref,
                checked_transition_outcome_root=self.checked_transition_outcome_root,
                affecting_work_id=self.affecting_work_id,
                affected_work_id=self.affected_work_id,
                resolved_target_path=self.resolved_target_path,
                transition_instant=self.transition_instant,
                state_revision=self.state_revision,
                source_member_order=self.source_member_order,
            ),
        )
        object.__setattr__(
            self,
            "candidate_facts",
            _facts_type(
                effective=self.transition_instant,
                enacted="",
                expires="",
                variant_kind=_CONTRIBUTION_VARIANT_KIND,
                source_representation=(
                    TimelineContributionSourceRepresentation.ABSENT_OPERATION_SOURCE
                ),
                operation_sequence=self.source_member_order,
                applicability_count=0,
                content_hash=_content_hash(landed),
                snapshot_ownership=_CONTRIBUTION_SNAPSHOT_OWNERSHIP,
            ),
        )
        object.__setattr__(
            self,
            "terminal_root",
            _identity_hash(
                {
                    "schema": _schema,
                    "species": "committed_version",
                    "profile_id": self.profile_id,
                    "source_terminal_kind": self.source_terminal_kind.value,
                    "input_unit_ref": self.input_unit_ref,
                    "input_owner_ref": self.input_owner_ref,
                    "contribution_occurrence_root": self.contribution_occurrence_root,
                    "transition_check_root": self.transition_check_root,
                    "disposition_root": self.disposition_root,
                    "landed_section_root": self.landed_section_root,
                    "checked_postcondition_root": self.checked_postcondition_root,
                    "returned_afterstate_root": self.returned_afterstate_root,
                    "candidate_facts_root": self.candidate_facts.facts_root,
                }
            ),
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineBenignNoWriteInput:
    """One independently proved benign no-write terminal (zero versions).

    Four-way field freedom: every join fact is jointly constrained by the
    frontend FI relations; ``idempotence_account_root`` is retained evidence;
    ``terminal_root`` is derived.  The terminal yields no candidate and no
    influence; it carries a known instant and an exact write region.
    """

    profile_id: str
    source_terminal_kind: TimelineHistoryInputSourceTerminalKind
    input_unit_ref: str
    input_owner_ref: str
    compiled_occurrence_root: str
    plan_value_root: str
    plan_member_ref: str
    checked_transition_outcome_root: str
    transition_check_root: str
    disposition_root: str
    idempotence_account_root: str
    affecting_work_id: str
    affected_work_id: str
    resolved_target_path: tuple[tuple[str, str], ...]
    transition_instant: str
    state_revision: int
    source_member_order: int
    terminal_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue, str], str] = _require_sha256_root,
        _require_text: Callable[..., str] = _require_text,
        _require_date: Callable[[JsonValue, str], str] = _require_iso_date,
        _require_int: Callable[[JsonValue, str], int] = _require_non_negative_int,
        _require_path: Callable[
            [tuple[tuple[str, str], ...], str], tuple[tuple[str, str], ...]
        ] = _require_canonical_path,
        _require_kind: Callable[..., TimelineHistoryInputSourceTerminalKind] = (
            _require_kind
        ),
        _project_path: Callable[[tuple[tuple[str, str], ...]], list[list[str]]] = (
            _path_wire
        ),
        _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
        _schema: str = _TIMELINE_HISTORY_INPUT_TERMINAL_SCHEMA,
    ) -> None:
        name = "TimelineBenignNoWriteInput"
        _require_text(self.profile_id, f"{name}.profile_id")
        _require_kind(
            self.source_terminal_kind,
            _BENIGN_NO_WRITE_KINDS,
            f"{name}.source_terminal_kind",
        )
        for field_name, value in (
            ("input_unit_ref", self.input_unit_ref),
            ("input_owner_ref", self.input_owner_ref),
            ("compiled_occurrence_root", self.compiled_occurrence_root),
            ("plan_value_root", self.plan_value_root),
            ("plan_member_ref", self.plan_member_ref),
            ("checked_transition_outcome_root", self.checked_transition_outcome_root),
            ("transition_check_root", self.transition_check_root),
            ("disposition_root", self.disposition_root),
            ("idempotence_account_root", self.idempotence_account_root),
        ):
            _require_root(value, f"{name}.{field_name}")
        _require_text(self.affecting_work_id, f"{name}.affecting_work_id")
        _require_text(self.affected_work_id, f"{name}.affected_work_id")
        _require_path(self.resolved_target_path, f"{name}.resolved_target_path")
        _require_date(self.transition_instant, f"{name}.transition_instant")
        _require_int(self.state_revision, f"{name}.state_revision")
        _require_int(self.source_member_order, f"{name}.source_member_order")
        object.__setattr__(
            self,
            "terminal_root",
            _identity_hash(
                {
                    "schema": _schema,
                    "species": "benign_no_write",
                    "profile_id": self.profile_id,
                    "source_terminal_kind": self.source_terminal_kind.value,
                    "input_unit_ref": self.input_unit_ref,
                    "input_owner_ref": self.input_owner_ref,
                    "compiled_occurrence_root": self.compiled_occurrence_root,
                    "plan_value_root": self.plan_value_root,
                    "plan_member_ref": self.plan_member_ref,
                    "checked_transition_outcome_root": (
                        self.checked_transition_outcome_root
                    ),
                    "transition_check_root": self.transition_check_root,
                    "disposition_root": self.disposition_root,
                    "idempotence_account_root": self.idempotence_account_root,
                    "affecting_work_id": self.affecting_work_id,
                    "affected_work_id": self.affected_work_id,
                    "resolved_target_path": _project_path(self.resolved_target_path),
                    "transition_instant": self.transition_instant,
                    "state_revision": self.state_revision,
                    "source_member_order": self.source_member_order,
                }
            ),
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineProvedExclusionInput:
    """One checked history-domain or applicability exclusion (zero versions).

    A proved exclusion is one of the two first-profile nonblocking zero-output
    terminal families, beside independently proved benign no-write.  It
    carries an affected-work anchor but no activation and no scope because
    nothing is required of the affected work.
    ``exclusion_relation_root`` is retained evidence; ``terminal_root`` is
    derived.
    """

    profile_id: str
    source_terminal_kind: TimelineHistoryInputSourceTerminalKind
    input_unit_ref: str
    input_owner_ref: str
    compiled_occurrence_root: str
    exclusion_relation_root: str
    affecting_work_id: str
    affected_work_id: str
    source_member_order: int
    terminal_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue, str], str] = _require_sha256_root,
        _require_text: Callable[..., str] = _require_text,
        _require_int: Callable[[JsonValue, str], int] = _require_non_negative_int,
        _require_kind: Callable[..., TimelineHistoryInputSourceTerminalKind] = (
            _require_kind
        ),
        _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
        _schema: str = _TIMELINE_HISTORY_INPUT_TERMINAL_SCHEMA,
    ) -> None:
        name = "TimelineProvedExclusionInput"
        _require_text(self.profile_id, f"{name}.profile_id")
        _require_kind(
            self.source_terminal_kind,
            _PROVED_EXCLUSION_KINDS,
            f"{name}.source_terminal_kind",
        )
        for field_name, value in (
            ("input_unit_ref", self.input_unit_ref),
            ("input_owner_ref", self.input_owner_ref),
            ("compiled_occurrence_root", self.compiled_occurrence_root),
            ("exclusion_relation_root", self.exclusion_relation_root),
        ):
            _require_root(value, f"{name}.{field_name}")
        _require_text(self.affecting_work_id, f"{name}.affecting_work_id")
        _require_text(self.affected_work_id, f"{name}.affected_work_id")
        _require_int(self.source_member_order, f"{name}.source_member_order")
        object.__setattr__(
            self,
            "terminal_root",
            _identity_hash(
                {
                    "schema": _schema,
                    "species": "proved_exclusion",
                    "profile_id": self.profile_id,
                    "source_terminal_kind": self.source_terminal_kind.value,
                    "input_unit_ref": self.input_unit_ref,
                    "input_owner_ref": self.input_owner_ref,
                    "compiled_occurrence_root": self.compiled_occurrence_root,
                    "exclusion_relation_root": self.exclusion_relation_root,
                    "affecting_work_id": self.affecting_work_id,
                    "affected_work_id": self.affected_work_id,
                    "source_member_order": self.source_member_order,
                }
            ),
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineRequiredEffectUnresolvedInput:
    """One unresolved required-effect terminal (zero versions, one influence).

    Presence of the optional join facts is a function of ``source_terminal_kind``
    (see the per-kind presence table), never a caller choice: a compiled
    occurrence, plan member, transition outcome, outer result reason, exact
    scope, and known instant are each required for exactly the kinds that own
    them and rejected for every other kind.  ``upstream_unresolved_root`` is
    the exact upstream coordinate that keeps the unit's owner visible.
    ``terminal_root`` is derived.  The affected work is never unknown.
    """

    profile_id: str
    source_terminal_kind: TimelineHistoryInputSourceTerminalKind
    input_unit_ref: str
    input_owner_ref: str | None
    source_member_order: int | None
    affected_work_id: str
    affecting_work_id: str | None
    compiled_occurrence_root: str | None
    plan_member_ref: str | None
    checked_transition_outcome_root: str | None
    outer_result_reason: str | None
    upstream_unresolved_root: str
    scope: TimelineInfluenceScope
    activation: TimelineEffectiveInstantActivation
    reason_codes: tuple[str, ...]
    terminal_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue, str], str] = _require_sha256_root,
        _require_text: Callable[..., str] = _require_text,
        _require_int: Callable[[JsonValue, str], int] = _require_non_negative_int,
        _require_kind: Callable[..., TimelineHistoryInputSourceTerminalKind] = (
            _require_kind
        ),
        _require_reasons: Callable[[tuple[str, ...], str], tuple[str, ...]] = (
            _require_reason_codes
        ),
        _require_presence: Callable[..., None] = (
            _require_unresolved_constructor_field_presence
        ),
        _project_scope: Callable[[TimelineInfluenceScope], dict[str, WireValue]] = (
            _scope_wire
        ),
        _project_activation: Callable[
            [TimelineEffectiveInstantActivation], dict[str, WireValue]
        ] = _activation_wire,
        _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
        _schema: str = _TIMELINE_HISTORY_INPUT_TERMINAL_SCHEMA,
    ) -> None:
        name = "TimelineRequiredEffectUnresolvedInput"
        _require_text(self.profile_id, f"{name}.profile_id")
        kind = _require_kind(
            self.source_terminal_kind,
            _UNRESOLVED_REQUIRED_EFFECT_KINDS,
            f"{name}.source_terminal_kind",
        )
        shape = _timeline_unresolved_kind_constraint_shape(kind)
        _require_root(self.input_unit_ref, f"{name}.input_unit_ref")
        _require_root(self.upstream_unresolved_root, f"{name}.upstream_unresolved_root")
        _require_text(self.affected_work_id, f"{name}.affected_work_id")
        if self.affecting_work_id is not None:
            _require_text(self.affecting_work_id, f"{name}.affecting_work_id")
        _require_presence(
            value=self.input_owner_ref,
            presence=shape.input_owner_ref,
            name=f"{name}.input_owner_ref",
            kind=kind,
        )
        _require_presence(
            value=self.source_member_order,
            presence=shape.source_member_order,
            name=f"{name}.source_member_order",
            kind=kind,
        )
        _require_presence(
            value=self.affecting_work_id,
            presence=shape.affecting_work_id,
            name=f"{name}.affecting_work_id",
            kind=kind,
        )
        _require_presence(
            value=self.compiled_occurrence_root,
            presence=shape.compiled_occurrence_root,
            name=f"{name}.compiled_occurrence_root",
            kind=kind,
        )
        _require_presence(
            value=self.plan_member_ref,
            presence=shape.plan_member_ref,
            name=f"{name}.plan_member_ref",
            kind=kind,
        )
        _require_presence(
            value=self.checked_transition_outcome_root,
            presence=shape.checked_transition_outcome_root,
            name=f"{name}.checked_transition_outcome_root",
            kind=kind,
        )
        _require_presence(
            value=self.outer_result_reason,
            presence=shape.outer_result_reason,
            name=f"{name}.outer_result_reason",
            kind=kind,
        )
        for field_name, value in (
            ("input_owner_ref", self.input_owner_ref),
            ("compiled_occurrence_root", self.compiled_occurrence_root),
            ("plan_member_ref", self.plan_member_ref),
            (
                "checked_transition_outcome_root",
                self.checked_transition_outcome_root,
            ),
        ):
            if value is not None:
                _require_root(value, f"{name}.{field_name}")
        if self.source_member_order is not None:
            _require_int(self.source_member_order, f"{name}.source_member_order")
        if self.outer_result_reason is not None:
            _require_text(self.outer_result_reason, f"{name}.outer_result_reason")
        if type(self.scope) not in {ExactInfluenceScope, UnknownInfluenceScope}:
            raise TypeError(f"{name}.scope must be an exact closed scope variant")
        if (type(self.scope) is ExactInfluenceScope) != (
            shape.scope is _TimelineUnresolvedScopeShape.EXACT
        ):
            raise ValueError(
                f"{name}.scope exactness does not follow the kind {kind.value!r}"
            )
        if type(self.activation) not in {KnownEffectiveInstant, UnknownEffectiveInstant}:
            raise TypeError(f"{name}.activation must be an exact closed instant variant")
        if (type(self.activation) is KnownEffectiveInstant) != (
            shape.activation is _TimelineUnresolvedActivationShape.KNOWN
        ):
            raise ValueError(
                f"{name}.activation knowledge does not follow the kind {kind.value!r}"
            )
        _require_reasons(self.reason_codes, f"{name}.reason_codes")
        object.__setattr__(
            self,
            "terminal_root",
            _identity_hash(
                {
                    "schema": _schema,
                    "species": "required_effect_unresolved",
                    "profile_id": self.profile_id,
                    "source_terminal_kind": self.source_terminal_kind.value,
                    "input_unit_ref": self.input_unit_ref,
                    "input_owner_ref": self.input_owner_ref,
                    "source_member_order": self.source_member_order,
                    "affected_work_id": self.affected_work_id,
                    "affecting_work_id": self.affecting_work_id,
                    "compiled_occurrence_root": self.compiled_occurrence_root,
                    "plan_member_ref": self.plan_member_ref,
                    "checked_transition_outcome_root": (
                        self.checked_transition_outcome_root
                    ),
                    "outer_result_reason": self.outer_result_reason,
                    "upstream_unresolved_root": self.upstream_unresolved_root,
                    "scope": _project_scope(self.scope),
                    "activation": _project_activation(self.activation),
                    "reason_codes": list(self.reason_codes),
                }
            ),
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineInvalidOrUnreadableInput:
    """Declared invalid-or-unreadable arm of the closed terminal union.

    The union names this arm so the terminal algebra is closed, but no
    first-profile source terminal kind populates it: W2A non-positive and
    unreadable units, W2B unavailable/contradicted/invalid units, and all
    account residuals are unresolved required-effect terminals, while
    malformed bodies, checker disagreements, and implementation faults stay
    in their fail-loud channels.  The constructor therefore rejects every
    kind; the account's ``invalid_or_unreadable_terminal_count`` is zero by
    construction rather than by convention.
    """

    profile_id: str
    source_terminal_kind: TimelineHistoryInputSourceTerminalKind
    input_unit_ref: str
    affected_work_id: str
    detail: str
    terminal_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(
        self,
        _require_kind: Callable[..., TimelineHistoryInputSourceTerminalKind] = (
            _require_kind
        ),
    ) -> None:
        _require_kind(
            self.source_terminal_kind,
            _INVALID_OR_UNREADABLE_KINDS,
            "TimelineInvalidOrUnreadableInput.source_terminal_kind",
        )
        raise RuntimeError(
            "TimelineInvalidOrUnreadableInput admits no first-profile source kind"
        )


TimelineHistoryInputTerminal = (
    TimelineCommittedVersionInput
    | TimelineBenignNoWriteInput
    | TimelineProvedExclusionInput
    | TimelineRequiredEffectUnresolvedInput
    | TimelineInvalidOrUnreadableInput
)
_HISTORY_INPUT_TERMINAL_TYPES: frozenset[type] = frozenset(
    {
        TimelineCommittedVersionInput,
        TimelineBenignNoWriteInput,
        TimelineProvedExclusionInput,
        TimelineRequiredEffectUnresolvedInput,
        TimelineInvalidOrUnreadableInput,
    }
)


class TimelineInfluenceDischarge(Enum):
    """Closed discharge state of one required-effect influence.

    Every influence is blocking until a separately specified checked
    discharge relation exists; none is specified here, so the only member is
    ``UNDISCHARGED``.  There is no caller-authored ``blocking`` flag.
    """

    UNDISCHARGED = "undischarged"


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineRequiredEffectInfluence:
    """Non-authorizing blocking influence for one unresolved terminal.

    Four-way field freedom: every field is a projection of the exact
    unresolved terminal (derived through
    :func:`derive_timeline_required_effect_influence`); ``discharge`` is fixed
    ``UNDISCHARGED``; ``influence_root`` is derived.  The influence writes no
    version and classifies no query by itself; the pure activation relation
    is :func:`classify_timeline_required_effect_influence`.
    """

    history_input_terminal_root: str
    source_terminal_kind: TimelineHistoryInputSourceTerminalKind
    affected_work_id: str
    affecting_work_id: str | None
    compiled_occurrence_root: str | None
    plan_member_ref: str | None
    checked_transition_outcome_root: str | None
    upstream_unresolved_root: str
    scope: TimelineInfluenceScope
    activation: TimelineEffectiveInstantActivation
    reason_codes: tuple[str, ...]
    discharge: TimelineInfluenceDischarge = TimelineInfluenceDischarge.UNDISCHARGED
    influence_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue, str], str] = _require_sha256_root,
        _require_text: Callable[..., str] = _require_text,
        _require_kind: Callable[..., TimelineHistoryInputSourceTerminalKind] = (
            _require_kind
        ),
        _require_reasons: Callable[[tuple[str, ...], str], tuple[str, ...]] = (
            _require_reason_codes
        ),
        _project_scope: Callable[[TimelineInfluenceScope], dict[str, WireValue]] = (
            _scope_wire
        ),
        _project_activation: Callable[
            [TimelineEffectiveInstantActivation], dict[str, WireValue]
        ] = _activation_wire,
        _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
        _schema: str = _TIMELINE_REQUIRED_EFFECT_INFLUENCE_SCHEMA,
    ) -> None:
        name = "TimelineRequiredEffectInfluence"
        _require_root(self.history_input_terminal_root, f"{name}.history_input_terminal_root")
        _require_kind(
            self.source_terminal_kind,
            _UNRESOLVED_REQUIRED_EFFECT_KINDS,
            f"{name}.source_terminal_kind",
        )
        _require_text(self.affected_work_id, f"{name}.affected_work_id")
        if self.affecting_work_id is not None:
            _require_text(self.affecting_work_id, f"{name}.affecting_work_id")
        for field_name, value in (
            ("compiled_occurrence_root", self.compiled_occurrence_root),
            ("plan_member_ref", self.plan_member_ref),
            ("checked_transition_outcome_root", self.checked_transition_outcome_root),
        ):
            if value is not None:
                _require_root(value, f"{name}.{field_name}")
        _require_root(self.upstream_unresolved_root, f"{name}.upstream_unresolved_root")
        if type(self.scope) not in {ExactInfluenceScope, UnknownInfluenceScope}:
            raise TypeError(f"{name}.scope must be an exact closed scope variant")
        if type(self.activation) not in {KnownEffectiveInstant, UnknownEffectiveInstant}:
            raise TypeError(f"{name}.activation must be an exact closed instant variant")
        _require_reasons(self.reason_codes, f"{name}.reason_codes")
        if (
            type(self.discharge) is not TimelineInfluenceDischarge
            or self.discharge is not TimelineInfluenceDischarge.UNDISCHARGED
        ):
            raise ValueError(f"{name}.discharge is fixed UNDISCHARGED")
        object.__setattr__(
            self,
            "influence_root",
            _identity_hash(
                {
                    "schema": _schema,
                    "history_input_terminal_root": self.history_input_terminal_root,
                    "source_terminal_kind": self.source_terminal_kind.value,
                    "affected_work_id": self.affected_work_id,
                    "affecting_work_id": self.affecting_work_id,
                    "compiled_occurrence_root": self.compiled_occurrence_root,
                    "plan_member_ref": self.plan_member_ref,
                    "checked_transition_outcome_root": (
                        self.checked_transition_outcome_root
                    ),
                    "upstream_unresolved_root": self.upstream_unresolved_root,
                    "scope": _project_scope(self.scope),
                    "activation": _project_activation(self.activation),
                    "reason_codes": list(self.reason_codes),
                    "discharge": self.discharge.value,
                }
            ),
        )


def derive_timeline_required_effect_influence(
    terminal: TimelineRequiredEffectUnresolvedInput,
    _terminal_type: type[TimelineRequiredEffectUnresolvedInput] = (
        TimelineRequiredEffectUnresolvedInput
    ),
    _influence_type: type[TimelineRequiredEffectInfluence] = (
        TimelineRequiredEffectInfluence
    ),
) -> TimelineRequiredEffectInfluence:
    """Project exactly one influence from one unresolved terminal (FI-6/§8.1)."""

    if type(terminal) is not _terminal_type:
        raise TypeError(
            "influence derivation requires an exact TimelineRequiredEffectUnresolvedInput"
        )
    return _influence_type(
        history_input_terminal_root=terminal.terminal_root,
        source_terminal_kind=terminal.source_terminal_kind,
        affected_work_id=terminal.affected_work_id,
        affecting_work_id=terminal.affecting_work_id,
        compiled_occurrence_root=terminal.compiled_occurrence_root,
        plan_member_ref=terminal.plan_member_ref,
        checked_transition_outcome_root=terminal.checked_transition_outcome_root,
        upstream_unresolved_root=terminal.upstream_unresolved_root,
        scope=terminal.scope,
        activation=terminal.activation,
        reason_codes=terminal.reason_codes,
    )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineRequiredEffectInfluenceAccount:
    """Complete influence population for one affected work.

    ``influences`` must be in ascending ``history_input_terminal_root`` order
    (encoding order, not precedence) with unique terminal roots, so the
    account root is independent of the order in which terminals were
    presented.  ``influence_count`` and ``influence_account_root`` are derived.
    """

    affected_work_id: str
    influences: tuple[TimelineRequiredEffectInfluence, ...]
    influence_count: int = field(init=False)
    influence_account_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(
        self,
        _require_text: Callable[..., str] = _require_text,
        _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
        _schema: str = _TIMELINE_REQUIRED_EFFECT_INFLUENCE_ACCOUNT_SCHEMA,
    ) -> None:
        name = "TimelineRequiredEffectInfluenceAccount"
        _require_text(self.affected_work_id, f"{name}.affected_work_id")
        if type(self.influences) is not tuple or any(
            type(influence) is not TimelineRequiredEffectInfluence
            for influence in self.influences
        ):
            raise TypeError(f"{name}.influences must contain exact influences")
        roots = [influence.history_input_terminal_root for influence in self.influences]
        if roots != sorted(roots) or len(roots) != len(set(roots)):
            raise ValueError(
                f"{name}.influences must be unique and in ascending terminal-root order"
            )
        if any(
            influence.affected_work_id != self.affected_work_id
            for influence in self.influences
        ):
            raise ValueError(f"{name} influences must anchor the exact affected work")
        object.__setattr__(self, "influence_count", len(self.influences))
        object.__setattr__(
            self,
            "influence_account_root",
            _identity_hash(
                {
                    "schema": _schema,
                    "affected_work_id": self.affected_work_id,
                    "influence_count": len(self.influences),
                    "influence_roots": [
                        influence.influence_root for influence in self.influences
                    ],
                }
            ),
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineCheckedTransitionSourceAccountRoots:
    """Retained evidence roots of the checked upstream stage accounts.

    These are independent evidence that may disagree with the frontend
    bodies; the frontend receiving checker joins them.  Core keeps them
    visible in the account root without interpreting any preimage.  A
    transition root and a disposition root are present together or absent
    together (``None`` means the stage did not run because no produced plan
    member reached it).
    """

    checked_input_account_root: str
    checked_closure_root: str
    checked_plan_account_root: str
    plan_value_root: str | None
    checked_transition_root: str | None
    checked_disposition_root: str | None
    roots_root: str = field(init=False)

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue, str], str] = _require_sha256_root,
        _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
        _schema: str = _TIMELINE_CHECKED_TRANSITION_SOURCE_ROOTS_SCHEMA,
    ) -> None:
        name = "TimelineCheckedTransitionSourceAccountRoots"
        for field_name, value in (
            ("checked_input_account_root", self.checked_input_account_root),
            ("checked_closure_root", self.checked_closure_root),
            ("checked_plan_account_root", self.checked_plan_account_root),
        ):
            _require_root(value, f"{name}.{field_name}")
        for field_name, value in (
            ("plan_value_root", self.plan_value_root),
            ("checked_transition_root", self.checked_transition_root),
            ("checked_disposition_root", self.checked_disposition_root),
        ):
            if value is not None:
                _require_root(value, f"{name}.{field_name}")
        if (self.checked_transition_root is None) != (
            self.checked_disposition_root is None
        ):
            raise ValueError(
                f"{name} transition and disposition roots must be present together"
            )
        if self.checked_transition_root is not None and self.plan_value_root is None:
            raise ValueError(f"{name} a transition root requires a produced plan value")
        object.__setattr__(
            self,
            "roots_root",
            _identity_hash(
                {
                    "schema": _schema,
                    "checked_input_account_root": self.checked_input_account_root,
                    "checked_closure_root": self.checked_closure_root,
                    "checked_plan_account_root": self.checked_plan_account_root,
                    "plan_value_root": self.plan_value_root,
                    "checked_transition_root": self.checked_transition_root,
                    "checked_disposition_root": self.checked_disposition_root,
                }
            ),
        )


def _terminal_stage_kind(
    terminal: TimelineHistoryInputTerminal,
) -> TimelineHistoryInputSourceTerminalKind:
    if type(terminal) not in _HISTORY_INPUT_TERMINAL_TYPES:
        raise TypeError("history input terminal is outside the closed terminal union")
    return terminal.source_terminal_kind


@final
@dataclass(
    frozen=True,
    slots=True,
    kw_only=True,
    match_args=False,
)
class TimelineHistoryInputTerminalOrderKey:
    """Canonical encoding key; all fields are independent ordering values."""

    unknown_order: int
    source_member_order: int
    source_terminal_kind: str
    terminal_root: str

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineHistoryInputUnitKey:
    """Intrinsic account-unit key; all fields are independent identity values."""

    source_terminal_kind: str
    input_unit_ref: str
    input_owner_ref: str | None

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False


def _terminal_order_key(
    terminal: TimelineHistoryInputTerminal,
) -> TimelineHistoryInputTerminalOrderKey:
    """Canonical encoding order: known source order first, then kind, then root.

    The population is one stage's terminal tuple; the key is exact and the
    terminal root is a complete tie-breaker because roots are unique.  This
    order is encoding-only and never legal precedence.
    """

    order = _terminal_source_member_order(terminal)
    if order is None:
        return TimelineHistoryInputTerminalOrderKey(
            unknown_order=1,
            source_member_order=0,
            source_terminal_kind=terminal.source_terminal_kind.value,
            terminal_root=terminal.terminal_root,
        )
    return TimelineHistoryInputTerminalOrderKey(
        unknown_order=0,
        source_member_order=order,
        source_terminal_kind=terminal.source_terminal_kind.value,
        terminal_root=terminal.terminal_root,
    )


def _terminal_order_precedes(
    left: TimelineHistoryInputTerminalOrderKey,
    right: TimelineHistoryInputTerminalOrderKey,
) -> bool:
    if left.unknown_order != right.unknown_order:
        return left.unknown_order < right.unknown_order
    if left.source_member_order != right.source_member_order:
        return left.source_member_order < right.source_member_order
    if left.source_terminal_kind != right.source_terminal_kind:
        return left.source_terminal_kind < right.source_terminal_kind
    return left.terminal_root < right.terminal_root


def _sort_history_input_terminals(
    terminals: Iterable[TimelineHistoryInputTerminal],
    *,
    _order_key: Callable[
        [TimelineHistoryInputTerminal], TimelineHistoryInputTerminalOrderKey
    ] = _terminal_order_key,
    _precedes: Callable[
        [TimelineHistoryInputTerminalOrderKey, TimelineHistoryInputTerminalOrderKey],
        bool,
    ] = _terminal_order_precedes,
) -> tuple[TimelineHistoryInputTerminal, ...]:
    ordered: list[TimelineHistoryInputTerminal] = []
    for terminal in terminals:
        terminal_key = _order_key(terminal)
        insert_at = len(ordered)
        for index, existing in enumerate(ordered):
            if _precedes(terminal_key, _order_key(existing)):
                insert_at = index
                break
        ordered.insert(insert_at, terminal)
    return tuple(ordered)


def _terminal_source_member_order(
    terminal: TimelineHistoryInputTerminal,
) -> int | None:
    if type(terminal) is TimelineCommittedVersionInput:
        return terminal.source_member_order
    if type(terminal) is TimelineBenignNoWriteInput:
        return terminal.source_member_order
    if type(terminal) is TimelineProvedExclusionInput:
        return terminal.source_member_order
    if type(terminal) is TimelineRequiredEffectUnresolvedInput:
        return terminal.source_member_order
    if type(terminal) is TimelineInvalidOrUnreadableInput:
        return None
    raise TypeError("history input terminal is outside the closed terminal union")


def _terminal_input_owner_ref(
    terminal: TimelineHistoryInputTerminal,
) -> str | None:
    if type(terminal) is TimelineCommittedVersionInput:
        return terminal.input_owner_ref
    if type(terminal) is TimelineBenignNoWriteInput:
        return terminal.input_owner_ref
    if type(terminal) is TimelineProvedExclusionInput:
        return terminal.input_owner_ref
    if type(terminal) is TimelineRequiredEffectUnresolvedInput:
        return terminal.input_owner_ref
    if type(terminal) is TimelineInvalidOrUnreadableInput:
        return None
    raise TypeError("history input terminal is outside the closed terminal union")


def _terminal_unit_key(
    terminal: TimelineHistoryInputTerminal,
) -> TimelineHistoryInputUnitKey:
    return TimelineHistoryInputUnitKey(
        source_terminal_kind=terminal.source_terminal_kind.value,
        input_unit_ref=terminal.input_unit_ref,
        input_owner_ref=_terminal_input_owner_ref(terminal),
    )


def _terminal_affecting_work(terminal: TimelineHistoryInputTerminal) -> str | None:
    if type(terminal) is TimelineCommittedVersionInput:
        return terminal.affecting_work_id
    if type(terminal) is TimelineBenignNoWriteInput:
        return terminal.affecting_work_id
    if type(terminal) is TimelineProvedExclusionInput:
        return terminal.affecting_work_id
    if type(terminal) is TimelineRequiredEffectUnresolvedInput:
        return terminal.affecting_work_id
    if type(terminal) is TimelineInvalidOrUnreadableInput:
        return None
    raise TypeError("history input terminal is outside the closed terminal union")


def _history_input_population_root(
    terminals: tuple[TimelineHistoryInputTerminal, ...],
    *,
    stage: str,
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
    _schema: str = _TIMELINE_HISTORY_INPUT_POPULATION_SCHEMA,
) -> str:
    return _identity_hash(
        {
            "schema": _schema,
            "stage": stage,
            "count": len(terminals),
            "terminal_roots": [terminal.terminal_root for terminal in terminals],
        }
    )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineCheckedTransitionHistoryInputAccount:
    """Complete staged history-input account for one checked transition wave.

    Staged denominator (§3.2): ``member_terminals`` holds exactly one terminal
    per upstream input-member crosswalk row; ``account_residual_terminals``
    holds exactly one terminal per upstream residual, closure residual, and
    transition residual outside the member denominator.  Every count and root
    is derived (``init=False``):

    ``history_input_terminal_count == member_terminal_count + account_residual_terminal_count``
    ``history_input_terminal_count == committed + benign + exclusion + unresolved + invalid``
    ``candidate_count == produced_timeline_occurrence_count == committed_version_terminal_count``
    ``influence_count == unresolved_required_effect_terminal_count``
    ``all_other_terminal_successor_count == 0``

    Four-way field freedom: the terminal tuples and the retained source
    account roots are the independent values; the affected/affecting work and
    profile anchors are jointly constrained (every terminal must anchor them);
    counts, contribution occurrence roots, the influence account, population
    roots, and ``history_input_account_root`` are derived; the source account
    roots are independent evidence the frontend checker joins.  Both terminal tuples
    must already be in canonical encoding order (see ``from_terminals``), so a
    permutation of the same terminals cannot produce a second root.
    """

    profile_id: str
    affecting_work_id: str
    affected_work_id: str
    member_terminals: tuple[TimelineHistoryInputTerminal, ...]
    account_residual_terminals: tuple[TimelineHistoryInputTerminal, ...]
    source_account_roots: TimelineCheckedTransitionSourceAccountRoots
    schema: str = TIMELINE_CHECKED_TRANSITION_HISTORY_INPUT_ACCOUNT_SCHEMA
    member_terminal_count: int = field(init=False)
    account_residual_terminal_count: int = field(init=False)
    history_input_terminal_count: int = field(init=False)
    committed_version_terminal_count: int = field(init=False)
    benign_no_write_terminal_count: int = field(init=False)
    proved_exclusion_terminal_count: int = field(init=False)
    unresolved_required_effect_terminal_count: int = field(init=False)
    invalid_or_unreadable_terminal_count: int = field(init=False)
    candidate_count: int = field(init=False)
    produced_timeline_occurrence_count: int = field(init=False)
    influence_count: int = field(init=False)
    all_other_terminal_successor_count: int = field(init=False)
    contribution_occurrence_roots: tuple[str, ...] = field(init=False)
    influence_account: TimelineRequiredEffectInfluenceAccount = field(init=False)
    member_terminal_population_root: str = field(init=False)
    account_residual_terminal_population_root: str = field(init=False)
    history_input_account_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    @classmethod
    def from_terminals(
        cls,
        *,
        profile_id: str,
        affecting_work_id: str,
        affected_work_id: str,
        member_terminals: tuple[TimelineHistoryInputTerminal, ...],
        account_residual_terminals: tuple[TimelineHistoryInputTerminal, ...],
        source_account_roots: TimelineCheckedTransitionSourceAccountRoots,
        _order_key: Callable[
            [TimelineHistoryInputTerminal], TimelineHistoryInputTerminalOrderKey
        ] = _terminal_order_key,
    ) -> TimelineCheckedTransitionHistoryInputAccount:
        """Named factory: take ownership of the terminals in canonical order."""

        if type(member_terminals) is not tuple or type(account_residual_terminals) is not tuple:
            raise TypeError("from_terminals requires exact terminal tuples")
        for terminal in (*member_terminals, *account_residual_terminals):
            if type(terminal) not in _HISTORY_INPUT_TERMINAL_TYPES:
                raise TypeError(
                    "history input terminal is outside the closed terminal union"
                )
        return cls(
            profile_id=profile_id,
            affecting_work_id=affecting_work_id,
            affected_work_id=affected_work_id,
            member_terminals=_sort_history_input_terminals(
                member_terminals,
                _order_key=_order_key,
            ),
            account_residual_terminals=_sort_history_input_terminals(
                account_residual_terminals,
                _order_key=_order_key,
            ),
            source_account_roots=source_account_roots,
        )

    def __post_init__(
        self,
        _require_text: Callable[..., str] = _require_text,
        _order_key: Callable[
            [TimelineHistoryInputTerminal], TimelineHistoryInputTerminalOrderKey
        ] = _terminal_order_key,
        _order_precedes: Callable[
            [TimelineHistoryInputTerminalOrderKey, TimelineHistoryInputTerminalOrderKey],
            bool,
        ] = _terminal_order_precedes,
        _unit_key: Callable[
            [TimelineHistoryInputTerminal], TimelineHistoryInputUnitKey
        ] = _terminal_unit_key,
        _affecting_work: Callable[[TimelineHistoryInputTerminal], str | None] = (
            _terminal_affecting_work
        ),
        _derive_influence: Callable[
            [TimelineRequiredEffectUnresolvedInput], TimelineRequiredEffectInfluence
        ] = derive_timeline_required_effect_influence,
        _influence_account_type: type[TimelineRequiredEffectInfluenceAccount] = (
            TimelineRequiredEffectInfluenceAccount
        ),
        _population_root: Callable[..., str] = _history_input_population_root,
        _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
    ) -> None:
        name = "TimelineCheckedTransitionHistoryInputAccount"
        _require_text(self.schema, f"{name}.schema")
        if self.schema != TIMELINE_CHECKED_TRANSITION_HISTORY_INPUT_ACCOUNT_SCHEMA:
            raise ValueError(f"{name}.schema is not supported")
        _require_text(self.profile_id, f"{name}.profile_id")
        _require_text(self.affecting_work_id, f"{name}.affecting_work_id")
        _require_text(self.affected_work_id, f"{name}.affected_work_id")
        if type(self.source_account_roots) is not TimelineCheckedTransitionSourceAccountRoots:
            raise TypeError(f"{name}.source_account_roots must be exactly typed")
        for stage_name, terminals, stage_kinds in (
            ("member_terminals", self.member_terminals, _MEMBER_STAGE_KINDS),
            (
                "account_residual_terminals",
                self.account_residual_terminals,
                _ACCOUNT_RESIDUAL_STAGE_KINDS,
            ),
        ):
            if type(terminals) is not tuple:
                raise TypeError(f"{name}.{stage_name} must be an exact tuple")
            for terminal in terminals:
                if _terminal_stage_kind(terminal) not in stage_kinds:
                    raise ValueError(
                        f"{name}.{stage_name} contains a terminal of the wrong stage"
                    )
            previous_key: TimelineHistoryInputTerminalOrderKey | None = None
            for terminal in terminals:
                order_key = _order_key(terminal)
                if previous_key is not None and _order_precedes(
                    order_key, previous_key
                ):
                    raise ValueError(
                        f"{name}.{stage_name} must be in canonical order; "
                        "use from_terminals"
                    )
                previous_key = order_key
        every = (*self.member_terminals, *self.account_residual_terminals)
        roots = [terminal.terminal_root for terminal in every]
        if len(roots) != len(set(roots)):
            raise ValueError(f"{name} contains a duplicate terminal")
        unit_keys = [_unit_key(terminal) for terminal in every]
        if len(unit_keys) != len(set(unit_keys)):
            raise ValueError(f"{name} contains a duplicate input unit")
        for terminal in every:
            if terminal.profile_id != self.profile_id:
                raise ValueError(f"{name} terminal profile does not anchor the account")
            if terminal.affected_work_id != self.affected_work_id:
                raise ValueError(
                    f"{name} terminal affected work does not anchor the account"
                )
            affecting = _affecting_work(terminal)
            if affecting is not None and affecting != self.affecting_work_id:
                raise ValueError(
                    f"{name} terminal affecting work does not anchor the account"
                )
        committed = tuple(
            terminal for terminal in every if type(terminal) is TimelineCommittedVersionInput
        )
        benign = tuple(
            terminal for terminal in every if type(terminal) is TimelineBenignNoWriteInput
        )
        exclusions = tuple(
            terminal for terminal in every if type(terminal) is TimelineProvedExclusionInput
        )
        unresolved = tuple(
            terminal
            for terminal in every
            if type(terminal) is TimelineRequiredEffectUnresolvedInput
        )
        invalid = tuple(
            terminal
            for terminal in every
            if type(terminal) is TimelineInvalidOrUnreadableInput
        )
        if len(committed) + len(benign) + len(exclusions) + len(unresolved) + len(invalid) != len(every):
            raise TypeError(f"{name} contains a terminal outside the closed union")
        contribution_roots = tuple(
            terminal.contribution_occurrence_root for terminal in committed
        )
        if len(contribution_roots) != len(set(contribution_roots)):
            raise ValueError(f"{name} contains a duplicate contribution occurrence")
        influences = tuple(
            sorted(
                (_derive_influence(terminal) for terminal in unresolved),
                key=lambda influence: influence.history_input_terminal_root,
            )
        )
        influence_account = _influence_account_type(
            affected_work_id=self.affected_work_id,
            influences=influences,
        )
        member_root = _population_root(self.member_terminals, stage="member")
        residual_root = _population_root(
            self.account_residual_terminals, stage="account_residual"
        )
        object.__setattr__(self, "member_terminal_count", len(self.member_terminals))
        object.__setattr__(
            self,
            "account_residual_terminal_count",
            len(self.account_residual_terminals),
        )
        object.__setattr__(self, "history_input_terminal_count", len(every))
        object.__setattr__(self, "committed_version_terminal_count", len(committed))
        object.__setattr__(self, "benign_no_write_terminal_count", len(benign))
        object.__setattr__(self, "proved_exclusion_terminal_count", len(exclusions))
        object.__setattr__(
            self,
            "unresolved_required_effect_terminal_count",
            len(unresolved),
        )
        object.__setattr__(self, "invalid_or_unreadable_terminal_count", len(invalid))
        object.__setattr__(self, "candidate_count", len(committed))
        object.__setattr__(self, "produced_timeline_occurrence_count", len(committed))
        object.__setattr__(self, "influence_count", influence_account.influence_count)
        object.__setattr__(self, "all_other_terminal_successor_count", 0)
        object.__setattr__(self, "contribution_occurrence_roots", contribution_roots)
        object.__setattr__(self, "influence_account", influence_account)
        object.__setattr__(self, "member_terminal_population_root", member_root)
        object.__setattr__(
            self,
            "account_residual_terminal_population_root",
            residual_root,
        )
        object.__setattr__(
            self,
            "history_input_account_root",
            _identity_hash(
                {
                    "schema": self.schema,
                    "profile_id": self.profile_id,
                    "affecting_work_id": self.affecting_work_id,
                    "affected_work_id": self.affected_work_id,
                    "member_terminal_count": len(self.member_terminals),
                    "account_residual_terminal_count": len(
                        self.account_residual_terminals
                    ),
                    "committed_version_terminal_count": len(committed),
                    "benign_no_write_terminal_count": len(benign),
                    "proved_exclusion_terminal_count": len(exclusions),
                    "unresolved_required_effect_terminal_count": len(unresolved),
                    "invalid_or_unreadable_terminal_count": len(invalid),
                    "member_terminal_population_root": member_root,
                    "account_residual_terminal_population_root": residual_root,
                    "contribution_occurrence_roots": list(contribution_roots),
                    "influence_account_root": influence_account.influence_account_root,
                    "source_account_roots_root": self.source_account_roots.roots_root,
                }
            ),
        )


# --- CORE-1: closed-account checker ----------------------------------------


class TimelineCompleteHistoryInputDisagreementCode(Enum):
    """Closed disagreement vocabulary of the CORE-1 checker."""

    SPECIES = "species"
    IDENTITY = "identity"
    COUNT = "count"
    ROOT = "root"
    ANCHOR = "anchor"
    ACTIVATION = "activation"
    CANDIDATE_FACTS = "candidate_facts"
    CARDINALITY = "cardinality"
    PERMISSION = "permission"
    RELATION = "relation"


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineCompleteHistoryInputAgreement:
    """Non-authorizing CORE-1 agreement bound to one exact account root."""

    history_input_account_root: str
    history_input_terminal_count: int
    committed_version_terminal_count: int
    influence_count: int
    check_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue, str], str] = _require_sha256_root,
        _require_int: Callable[[JsonValue, str], int] = _require_non_negative_int,
        _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
        _schema: str = _TIMELINE_COMPLETE_HISTORY_INPUT_CHECK_SCHEMA,
    ) -> None:
        _require_root(
            self.history_input_account_root,
            "TimelineCompleteHistoryInputAgreement.history_input_account_root",
        )
        for field_name, value in (
            ("history_input_terminal_count", self.history_input_terminal_count),
            ("committed_version_terminal_count", self.committed_version_terminal_count),
            ("influence_count", self.influence_count),
        ):
            _require_int(value, f"TimelineCompleteHistoryInputAgreement.{field_name}")
        object.__setattr__(
            self,
            "check_root",
            _identity_hash(
                {
                    "schema": _schema,
                    "disposition": "agreement",
                    "history_input_account_root": self.history_input_account_root,
                    "history_input_terminal_count": self.history_input_terminal_count,
                    "committed_version_terminal_count": (
                        self.committed_version_terminal_count
                    ),
                    "influence_count": self.influence_count,
                }
            ),
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineCompleteHistoryInputDisagreement:
    """Typed CORE-1 refusal; never a domain residual and never a terminal."""

    code: TimelineCompleteHistoryInputDisagreementCode
    path: str
    detail: str
    check_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(
        self,
        _require_text: Callable[..., str] = _require_text,
        _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
        _schema: str = _TIMELINE_COMPLETE_HISTORY_INPUT_CHECK_SCHEMA,
    ) -> None:
        if type(self.code) is not TimelineCompleteHistoryInputDisagreementCode:
            raise TypeError("TimelineCompleteHistoryInputDisagreement.code must be exact")
        _require_text(self.path, "TimelineCompleteHistoryInputDisagreement.path")
        _require_text(self.detail, "TimelineCompleteHistoryInputDisagreement.detail")
        object.__setattr__(
            self,
            "check_root",
            _identity_hash(
                {
                    "schema": _schema,
                    "disposition": "disagreement",
                    "code": self.code.value,
                    "path": self.path,
                    "detail": self.detail[:400],
                }
            ),
        )


TimelineCompleteHistoryInputCheckResult = (
    TimelineCompleteHistoryInputAgreement | TimelineCompleteHistoryInputDisagreement
)


class _TimelineHistoryInputCheckFailure(ValueError):
    """Private typed failure carrying the closed disagreement code and path."""

    code: TimelineCompleteHistoryInputDisagreementCode
    path: str

    def __init__(
        self,
        code: TimelineCompleteHistoryInputDisagreementCode,
        path: str,
        detail: str,
    ) -> None:
        self.code = code
        self.path = path
        super().__init__(detail)


def _check_failure(
    code: TimelineCompleteHistoryInputDisagreementCode,
    path: str,
    detail: str,
) -> _TimelineHistoryInputCheckFailure:
    return _TimelineHistoryInputCheckFailure(code, path, detail)


def _recompute_activation_wire(
    activation: TimelineEffectiveInstantActivation,
) -> dict[str, WireValue]:
    if type(activation) is KnownEffectiveInstant:
        return {"kind": "known", "value": activation.value}
    if type(activation) is UnknownEffectiveInstant:
        return {"kind": "unknown", "value": None}
    raise _check_failure(
        TimelineCompleteHistoryInputDisagreementCode.ACTIVATION,
        "activation",
        "activation is outside the closed instant union",
    )


def _recompute_scope_wire(scope: TimelineInfluenceScope) -> dict[str, WireValue]:
    if type(scope) is ExactInfluenceScope:
        return {
            "kind": "exact",
            "write_region": [[kind, label] for kind, label in scope.write_region],
            "dependency_paths": list(scope.dependency_paths),
        }
    if type(scope) is UnknownInfluenceScope:
        return {"kind": "unknown", "write_region": None, "dependency_paths": None}
    raise _check_failure(
        TimelineCompleteHistoryInputDisagreementCode.ACTIVATION,
        "scope",
        "scope is outside the closed scope union",
    )


def _recompute_contribution_occurrence_root(
    terminal: TimelineCommittedVersionInput,
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
) -> str:
    return _identity_hash(
        {
            "schema": "timeline.contribution_occurrence.internal.v1",
            "profile_id": terminal.profile_id,
            "source_terminal_kind": terminal.source_terminal_kind.value,
            "compiled_occurrence_root": terminal.compiled_occurrence_root,
            "plan_value_root": terminal.plan_value_root,
            "plan_member_ref": terminal.plan_member_ref,
            "checked_transition_outcome_root": terminal.checked_transition_outcome_root,
            "affecting_work_id": terminal.affecting_work_id,
            "affected_work_id": terminal.affected_work_id,
            "resolved_target_path": [
                [kind, label] for kind, label in terminal.resolved_target_path
            ],
            "transition_instant": terminal.transition_instant,
            "state_revision": terminal.state_revision,
            "source_member_order": terminal.source_member_order,
        }
    )


def _recompute_candidate_facts_root(
    facts: TimelineContributionCandidateFacts,
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
) -> str:
    return _identity_hash(
        {
            "schema": "timeline.contribution_candidate_facts.internal.v1",
            "effective": facts.effective,
            "enacted": facts.enacted,
            "expires": facts.expires,
            "variant_kind": facts.variant_kind,
            "source_representation": facts.source_representation.value,
            "operation_sequence": facts.operation_sequence,
            "applicability_count": facts.applicability_count,
            "content_hash": facts.content_hash,
            "snapshot_ownership": facts.snapshot_ownership,
        }
    )


def _recompute_terminal_root(
    terminal: TimelineHistoryInputTerminal,
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
    _recompute_scope_wire: Callable[[TimelineInfluenceScope], dict[str, WireValue]] = (
        _recompute_scope_wire
    ),
    _recompute_activation_wire: Callable[
        [TimelineEffectiveInstantActivation], dict[str, WireValue]
    ] = _recompute_activation_wire,
) -> str:
    schema = "timeline.history_input_terminal.internal.v1"
    if type(terminal) is TimelineCommittedVersionInput:
        return _identity_hash(
            {
                "schema": schema,
                "species": "committed_version",
                "profile_id": terminal.profile_id,
                "source_terminal_kind": terminal.source_terminal_kind.value,
                "input_unit_ref": terminal.input_unit_ref,
                "input_owner_ref": terminal.input_owner_ref,
                "contribution_occurrence_root": terminal.contribution_occurrence_root,
                "transition_check_root": terminal.transition_check_root,
                "disposition_root": terminal.disposition_root,
                "landed_section_root": terminal.landed_section_root,
                "checked_postcondition_root": terminal.checked_postcondition_root,
                "returned_afterstate_root": terminal.returned_afterstate_root,
                "candidate_facts_root": terminal.candidate_facts.facts_root,
            }
        )
    if type(terminal) is TimelineBenignNoWriteInput:
        return _identity_hash(
            {
                "schema": schema,
                "species": "benign_no_write",
                "profile_id": terminal.profile_id,
                "source_terminal_kind": terminal.source_terminal_kind.value,
                "input_unit_ref": terminal.input_unit_ref,
                "input_owner_ref": terminal.input_owner_ref,
                "compiled_occurrence_root": terminal.compiled_occurrence_root,
                "plan_value_root": terminal.plan_value_root,
                "plan_member_ref": terminal.plan_member_ref,
                "checked_transition_outcome_root": (
                    terminal.checked_transition_outcome_root
                ),
                "transition_check_root": terminal.transition_check_root,
                "disposition_root": terminal.disposition_root,
                "idempotence_account_root": terminal.idempotence_account_root,
                "affecting_work_id": terminal.affecting_work_id,
                "affected_work_id": terminal.affected_work_id,
                "resolved_target_path": [
                    [kind, label] for kind, label in terminal.resolved_target_path
                ],
                "transition_instant": terminal.transition_instant,
                "state_revision": terminal.state_revision,
                "source_member_order": terminal.source_member_order,
            }
        )
    if type(terminal) is TimelineProvedExclusionInput:
        return _identity_hash(
            {
                "schema": schema,
                "species": "proved_exclusion",
                "profile_id": terminal.profile_id,
                "source_terminal_kind": terminal.source_terminal_kind.value,
                "input_unit_ref": terminal.input_unit_ref,
                "input_owner_ref": terminal.input_owner_ref,
                "compiled_occurrence_root": terminal.compiled_occurrence_root,
                "exclusion_relation_root": terminal.exclusion_relation_root,
                "affecting_work_id": terminal.affecting_work_id,
                "affected_work_id": terminal.affected_work_id,
                "source_member_order": terminal.source_member_order,
            }
        )
    if type(terminal) is TimelineRequiredEffectUnresolvedInput:
        return _identity_hash(
            {
                "schema": schema,
                "species": "required_effect_unresolved",
                "profile_id": terminal.profile_id,
                "source_terminal_kind": terminal.source_terminal_kind.value,
                "input_unit_ref": terminal.input_unit_ref,
                "input_owner_ref": terminal.input_owner_ref,
                "source_member_order": terminal.source_member_order,
                "affected_work_id": terminal.affected_work_id,
                "affecting_work_id": terminal.affecting_work_id,
                "compiled_occurrence_root": terminal.compiled_occurrence_root,
                "plan_member_ref": terminal.plan_member_ref,
                "checked_transition_outcome_root": (
                    terminal.checked_transition_outcome_root
                ),
                "outer_result_reason": terminal.outer_result_reason,
                "upstream_unresolved_root": terminal.upstream_unresolved_root,
                "scope": _recompute_scope_wire(terminal.scope),
                "activation": _recompute_activation_wire(terminal.activation),
                "reason_codes": list(terminal.reason_codes),
            }
        )
    raise _check_failure(
        TimelineCompleteHistoryInputDisagreementCode.SPECIES,
        "terminal",
        "terminal is outside the closed history input union",
    )


def _recompute_influence_root(
    influence: TimelineRequiredEffectInfluence,
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
    _recompute_scope_wire: Callable[[TimelineInfluenceScope], dict[str, WireValue]] = (
        _recompute_scope_wire
    ),
    _recompute_activation_wire: Callable[
        [TimelineEffectiveInstantActivation], dict[str, WireValue]
    ] = _recompute_activation_wire,
) -> str:
    return _identity_hash(
        {
            "schema": "timeline.required_effect_influence.internal.v1",
            "history_input_terminal_root": influence.history_input_terminal_root,
            "source_terminal_kind": influence.source_terminal_kind.value,
            "affected_work_id": influence.affected_work_id,
            "affecting_work_id": influence.affecting_work_id,
            "compiled_occurrence_root": influence.compiled_occurrence_root,
            "plan_member_ref": influence.plan_member_ref,
            "checked_transition_outcome_root": influence.checked_transition_outcome_root,
            "upstream_unresolved_root": influence.upstream_unresolved_root,
            "scope": _recompute_scope_wire(influence.scope),
            "activation": _recompute_activation_wire(influence.activation),
            "reason_codes": list(influence.reason_codes),
            "discharge": influence.discharge.value,
        }
    )


def _check_scope_and_activation_closed_grammar(
    *,
    scope: TimelineInfluenceScope,
    activation: TimelineEffectiveInstantActivation,
    path: str,
    _require_path: Callable[
        [tuple[tuple[str, str], ...], str],
        tuple[tuple[str, str], ...],
    ] = _require_canonical_path,
    _require_date: Callable[[JsonValue, str], str] = _require_iso_date,
) -> None:
    """Validate supplied scope and instant variants before projecting either."""

    code = TimelineCompleteHistoryInputDisagreementCode
    try:
        if type(scope) is ExactInfluenceScope:
            _require_path(scope.write_region, f"{path}.scope.write_region")
            if type(scope.dependency_paths) is not tuple:
                raise TypeError(f"{path}.scope.dependency_paths must be an exact tuple")
            for index, dependency_path in enumerate(scope.dependency_paths):
                if type(dependency_path) is not str or not dependency_path.strip():
                    raise TypeError(
                        f"{path}.scope.dependency_paths[{index}] must be non-blank text"
                    )
        elif type(scope) is not UnknownInfluenceScope:
            raise _check_failure(
                code.SPECIES,
                f"{path}.scope",
                "scope is outside the closed exact-or-unknown union",
            )
        if type(activation) is KnownEffectiveInstant:
            _require_date(activation.value, f"{path}.activation.value")
        elif type(activation) is not UnknownEffectiveInstant:
            raise _check_failure(
                code.SPECIES,
                f"{path}.activation",
                "activation is outside the closed known-or-unknown union",
            )
    except _TimelineHistoryInputCheckFailure:
        raise
    except (TypeError, ValueError) as error:
        raise _check_failure(code.ACTIVATION, path, str(error)) from error


def _check_terminal_closed_grammar(
    terminal: TimelineHistoryInputTerminal,
    path: str,
    _require_text_value: Callable[..., str] = _require_text,
    _require_root: Callable[[JsonValue, str], str] = _require_sha256_root,
    _require_kind_value: Callable[
        [
            TimelineHistoryInputSourceTerminalKind,
            frozenset[TimelineHistoryInputSourceTerminalKind],
            str,
        ],
        TimelineHistoryInputSourceTerminalKind,
    ] = _require_kind,
    _require_path: Callable[
        [tuple[tuple[str, str], ...], str],
        tuple[tuple[str, str], ...],
    ] = _require_canonical_path,
    _require_date: Callable[[JsonValue, str], str] = _require_iso_date,
    _require_int: Callable[[JsonValue, str], int] = _require_non_negative_int,
    _require_hash: Callable[[JsonValue, str], str] = _require_content_hash,
    _require_reasons: Callable[[tuple[str, ...], str], tuple[str, ...]] = (
        _require_reason_codes
    ),
    _check_scope_and_activation: Callable[..., None] = (
        _check_scope_and_activation_closed_grammar
    ),
    _terminal_types: frozenset[type] = _HISTORY_INPUT_TERMINAL_TYPES,
    _committed_kinds: frozenset[TimelineHistoryInputSourceTerminalKind] = (
        _COMMITTED_VERSION_KINDS
    ),
    _benign_kinds: frozenset[TimelineHistoryInputSourceTerminalKind] = (
        _BENIGN_NO_WRITE_KINDS
    ),
    _exclusion_kinds: frozenset[TimelineHistoryInputSourceTerminalKind] = (
        _PROVED_EXCLUSION_KINDS
    ),
    _unresolved_kinds: frozenset[TimelineHistoryInputSourceTerminalKind] = (
        _UNRESOLVED_REQUIRED_EFFECT_KINDS
    ),
    _contribution_variant_kind: str = _CONTRIBUTION_VARIANT_KIND,
    _snapshot_ownership: str = _CONTRIBUTION_SNAPSHOT_OWNERSHIP,
) -> None:
    """Validate one supplied terminal's primitive domains and local relations."""

    code = TimelineCompleteHistoryInputDisagreementCode
    species = type(terminal)
    if species not in _terminal_types:
        raise _check_failure(code.SPECIES, path, "terminal is outside the closed union")
    if type(terminal) is TimelineInvalidOrUnreadableInput:
        raise _check_failure(
            code.CARDINALITY,
            path,
            "the invalid-or-unreadable terminal arm is uninhabited in this profile",
        )
    try:
        _require_text_value(terminal.profile_id, f"{path}.profile_id")
        if type(terminal.source_terminal_kind) is not TimelineHistoryInputSourceTerminalKind:
            raise _check_failure(
                code.SPECIES,
                f"{path}.source_terminal_kind",
                "source terminal kind is not exact",
            )
        _require_root(terminal.input_unit_ref, f"{path}.input_unit_ref")
        _require_root(terminal.terminal_root, f"{path}.terminal_root")
        if type(terminal) is TimelineCommittedVersionInput:
            _require_kind_value(
                terminal.source_terminal_kind,
                _committed_kinds,
                f"{path}.source_terminal_kind",
            )
            for field_name, value in (
                ("input_owner_ref", terminal.input_owner_ref),
                ("compiled_occurrence_root", terminal.compiled_occurrence_root),
                ("plan_value_root", terminal.plan_value_root),
                ("plan_member_ref", terminal.plan_member_ref),
                (
                    "checked_transition_outcome_root",
                    terminal.checked_transition_outcome_root,
                ),
                ("transition_check_root", terminal.transition_check_root),
                ("disposition_root", terminal.disposition_root),
                ("checked_postcondition_root", terminal.checked_postcondition_root),
                ("returned_afterstate_root", terminal.returned_afterstate_root),
                ("landed_section_root", terminal.landed_section_root),
                (
                    "contribution_occurrence_root",
                    terminal.contribution_occurrence_root,
                ),
            ):
                _require_root(value, f"{path}.{field_name}")
            _require_text_value(terminal.affecting_work_id, f"{path}.affecting_work_id")
            _require_text_value(terminal.affected_work_id, f"{path}.affected_work_id")
            _require_path(
                terminal.resolved_target_path,
                f"{path}.resolved_target_path",
            )
            _require_date(terminal.transition_instant, f"{path}.transition_instant")
            _require_int(terminal.state_revision, f"{path}.state_revision")
            _require_int(
                terminal.source_member_order,
                f"{path}.source_member_order",
            )
            if type(terminal.landed_section) is not ImmutableIRStateSnapshot:
                raise _check_failure(
                    code.SPECIES,
                    f"{path}.landed_section",
                    "landed section is not an exact immutable snapshot",
                )
            landed_root = terminal.landed_section.recompute_root()
            if terminal.landed_section.snapshot_root != landed_root:
                raise _check_failure(
                    code.ROOT,
                    f"{path}.landed_section.snapshot_root",
                    "snapshot root does not recompute",
                )
            if terminal.landed_section_root != landed_root:
                raise _check_failure(
                    code.ROOT,
                    f"{path}.landed_section_root",
                    "does not equal the supplied snapshot root",
                )
            landed = terminal.landed_section.to_ir_node()
            target_kind, target_label = terminal.resolved_target_path[-1]
            landed_label = landed.label if landed.label is not None else ""
            if landed.kind.value != target_kind or landed_label != target_label:
                raise _check_failure(
                    code.RELATION,
                    f"{path}.landed_section",
                    "landed section is not the node named by the supplied target",
                )
            if terminal.checked_postcondition_root != terminal.returned_afterstate_root:
                raise _check_failure(
                    code.RELATION,
                    f"{path}.checked_postcondition_root",
                    "postcondition does not equal the returned afterstate",
                )
            facts = terminal.candidate_facts
            if type(facts) is not TimelineContributionCandidateFacts:
                raise _check_failure(
                    code.SPECIES,
                    f"{path}.candidate_facts",
                    "candidate facts are not exactly typed",
                )
            if (
                facts.authorizes_mutation
                or facts.replay_authorized
                or facts.grants_execution_permit
                or facts.executes_operations
            ):
                raise _check_failure(
                    code.PERMISSION,
                    f"{path}.candidate_facts",
                    "candidate facts claim a permission",
                )
            _require_date(facts.effective, f"{path}.candidate_facts.effective")
            if type(facts.enacted) is not str or facts.enacted != "":
                raise ValueError(f"{path}.candidate_facts.enacted must be exactly empty")
            if type(facts.expires) is not str or facts.expires != "":
                raise ValueError(f"{path}.candidate_facts.expires must be exactly empty")
            if type(facts.variant_kind) is not str or (
                facts.variant_kind != _contribution_variant_kind
            ):
                raise ValueError(
                    f"{path}.candidate_facts.variant_kind must be fixed permanent"
                )
            if (
                type(facts.source_representation)
                is not TimelineContributionSourceRepresentation
                or facts.source_representation
                is not TimelineContributionSourceRepresentation.ABSENT_OPERATION_SOURCE
            ):
                raise _check_failure(
                    code.SPECIES,
                    f"{path}.candidate_facts.source_representation",
                    "source representation is not the exact admitted variant",
                )
            _require_int(
                facts.operation_sequence,
                f"{path}.candidate_facts.operation_sequence",
            )
            if type(facts.applicability_count) is not int or facts.applicability_count != 0:
                raise ValueError(
                    f"{path}.candidate_facts.applicability_count must be fixed zero"
                )
            _require_hash(
                facts.content_hash,
                f"{path}.candidate_facts.content_hash",
            )
            if type(facts.snapshot_ownership) is not str or (
                facts.snapshot_ownership != _snapshot_ownership
            ):
                raise ValueError(
                    f"{path}.candidate_facts.snapshot_ownership must be complete_subtree"
                )
            _require_root(facts.facts_root, f"{path}.candidate_facts.facts_root")
            return
        if type(terminal) is TimelineBenignNoWriteInput:
            _require_kind_value(
                terminal.source_terminal_kind,
                _benign_kinds,
                f"{path}.source_terminal_kind",
            )
            for field_name, value in (
                ("input_owner_ref", terminal.input_owner_ref),
                ("compiled_occurrence_root", terminal.compiled_occurrence_root),
                ("plan_value_root", terminal.plan_value_root),
                ("plan_member_ref", terminal.plan_member_ref),
                (
                    "checked_transition_outcome_root",
                    terminal.checked_transition_outcome_root,
                ),
                ("transition_check_root", terminal.transition_check_root),
                ("disposition_root", terminal.disposition_root),
                ("idempotence_account_root", terminal.idempotence_account_root),
            ):
                _require_root(value, f"{path}.{field_name}")
            _require_text_value(terminal.affecting_work_id, f"{path}.affecting_work_id")
            _require_text_value(terminal.affected_work_id, f"{path}.affected_work_id")
            _require_path(
                terminal.resolved_target_path,
                f"{path}.resolved_target_path",
            )
            _require_date(terminal.transition_instant, f"{path}.transition_instant")
            _require_int(terminal.state_revision, f"{path}.state_revision")
            _require_int(
                terminal.source_member_order,
                f"{path}.source_member_order",
            )
            return
        if type(terminal) is TimelineProvedExclusionInput:
            _require_kind_value(
                terminal.source_terminal_kind,
                _exclusion_kinds,
                f"{path}.source_terminal_kind",
            )
            for field_name, value in (
                ("input_owner_ref", terminal.input_owner_ref),
                ("compiled_occurrence_root", terminal.compiled_occurrence_root),
                ("exclusion_relation_root", terminal.exclusion_relation_root),
            ):
                _require_root(value, f"{path}.{field_name}")
            _require_text_value(terminal.affecting_work_id, f"{path}.affecting_work_id")
            _require_text_value(terminal.affected_work_id, f"{path}.affected_work_id")
            _require_int(
                terminal.source_member_order,
                f"{path}.source_member_order",
            )
            return
        if type(terminal) is TimelineRequiredEffectUnresolvedInput:
            _require_kind_value(
                terminal.source_terminal_kind,
                _unresolved_kinds,
                f"{path}.source_terminal_kind",
            )
            _require_text_value(terminal.affected_work_id, f"{path}.affected_work_id")
            if terminal.affecting_work_id is not None:
                _require_text_value(
                    terminal.affecting_work_id,
                    f"{path}.affecting_work_id",
                )
            for field_name, value in (
                ("input_owner_ref", terminal.input_owner_ref),
                ("compiled_occurrence_root", terminal.compiled_occurrence_root),
                ("plan_member_ref", terminal.plan_member_ref),
                (
                    "checked_transition_outcome_root",
                    terminal.checked_transition_outcome_root,
                ),
            ):
                if value is not None:
                    _require_root(value, f"{path}.{field_name}")
            if terminal.source_member_order is not None:
                _require_int(
                    terminal.source_member_order,
                    f"{path}.source_member_order",
                )
            if terminal.outer_result_reason is not None:
                _require_text_value(
                    terminal.outer_result_reason,
                    f"{path}.outer_result_reason",
                )
            _require_root(
                terminal.upstream_unresolved_root,
                f"{path}.upstream_unresolved_root",
            )
            _check_scope_and_activation(
                scope=terminal.scope,
                activation=terminal.activation,
                path=path,
            )
            _require_reasons(terminal.reason_codes, f"{path}.reason_codes")
            _check_unresolved_shape(terminal, path)
            return
        raise _check_failure(code.SPECIES, path, "terminal species is not admitted")
    except _TimelineHistoryInputCheckFailure:
        raise
    except (TypeError, ValueError) as error:
        raise _check_failure(code.RELATION, path, str(error)) from error


def _check_influence_closed_grammar(
    influence: TimelineRequiredEffectInfluence,
    path: str,
    _require_root: Callable[[JsonValue, str], str] = _require_sha256_root,
    _require_kind_value: Callable[
        [
            TimelineHistoryInputSourceTerminalKind,
            frozenset[TimelineHistoryInputSourceTerminalKind],
            str,
        ],
        TimelineHistoryInputSourceTerminalKind,
    ] = _require_kind,
    _require_text_value: Callable[..., str] = _require_text,
    _check_scope_and_activation: Callable[..., None] = (
        _check_scope_and_activation_closed_grammar
    ),
    _require_reasons: Callable[[tuple[str, ...], str], tuple[str, ...]] = (
        _require_reason_codes
    ),
    _unresolved_kinds: frozenset[TimelineHistoryInputSourceTerminalKind] = (
        _UNRESOLVED_REQUIRED_EFFECT_KINDS
    ),
) -> None:
    """Validate one supplied influence before comparing its terminal projection."""

    code = TimelineCompleteHistoryInputDisagreementCode
    if type(influence) is not TimelineRequiredEffectInfluence:
        raise _check_failure(code.SPECIES, path, "influence is not exactly typed")
    try:
        if (
            influence.authorizes_mutation
            or influence.replay_authorized
            or influence.grants_execution_permit
            or influence.executes_operations
        ):
            raise _check_failure(code.PERMISSION, path, "influence claims a permission")
        _require_root(
            influence.history_input_terminal_root,
            f"{path}.history_input_terminal_root",
        )
        _require_kind_value(
            influence.source_terminal_kind,
            _unresolved_kinds,
            f"{path}.source_terminal_kind",
        )
        _require_text_value(influence.affected_work_id, f"{path}.affected_work_id")
        if influence.affecting_work_id is not None:
            _require_text_value(
                influence.affecting_work_id,
                f"{path}.affecting_work_id",
            )
        for field_name, value in (
            ("compiled_occurrence_root", influence.compiled_occurrence_root),
            ("plan_member_ref", influence.plan_member_ref),
            (
                "checked_transition_outcome_root",
                influence.checked_transition_outcome_root,
            ),
        ):
            if value is not None:
                _require_root(value, f"{path}.{field_name}")
        _require_root(
            influence.upstream_unresolved_root,
            f"{path}.upstream_unresolved_root",
        )
        _check_scope_and_activation(
            scope=influence.scope,
            activation=influence.activation,
            path=path,
        )
        _require_reasons(influence.reason_codes, f"{path}.reason_codes")
        if (
            type(influence.discharge) is not TimelineInfluenceDischarge
            or influence.discharge is not TimelineInfluenceDischarge.UNDISCHARGED
        ):
            raise ValueError(f"{path}.discharge must be fixed UNDISCHARGED")
        _require_root(influence.influence_root, f"{path}.influence_root")
    except _TimelineHistoryInputCheckFailure:
        raise
    except (TypeError, ValueError) as error:
        raise _check_failure(code.RELATION, path, str(error)) from error


def _check_source_account_roots_closed_grammar(
    roots: TimelineCheckedTransitionSourceAccountRoots,
    _require_root: Callable[[JsonValue, str], str] = _require_sha256_root,
) -> None:
    """Validate supplied source-account roots before rebuilding their commitment."""

    code = TimelineCompleteHistoryInputDisagreementCode
    path = "account.source_account_roots"
    if type(roots) is not TimelineCheckedTransitionSourceAccountRoots:
        raise _check_failure(code.SPECIES, path, "roots are not exactly typed")
    try:
        for field_name, value in (
            ("checked_input_account_root", roots.checked_input_account_root),
            ("checked_closure_root", roots.checked_closure_root),
            ("checked_plan_account_root", roots.checked_plan_account_root),
        ):
            _require_root(value, f"{path}.{field_name}")
        for field_name, value in (
            ("plan_value_root", roots.plan_value_root),
            ("checked_transition_root", roots.checked_transition_root),
            ("checked_disposition_root", roots.checked_disposition_root),
        ):
            if value is not None:
                _require_root(value, f"{path}.{field_name}")
        _require_root(roots.roots_root, f"{path}.roots_root")
        if (roots.checked_transition_root is None) != (
            roots.checked_disposition_root is None
        ):
            raise ValueError("transition and disposition roots must be present together")
        if roots.checked_transition_root is not None and roots.plan_value_root is None:
            raise ValueError("a transition root requires a produced plan value")
    except (TypeError, ValueError) as error:
        raise _check_failure(code.RELATION, path, str(error)) from error


def _check_unresolved_shape(
    terminal: TimelineRequiredEffectUnresolvedInput,
    path: str,
) -> None:
    code = TimelineCompleteHistoryInputDisagreementCode
    kind = terminal.source_terminal_kind
    shape = _timeline_unresolved_kind_constraint_shape(kind)

    def check_presence(
        *,
        value: str | int | None,
        presence: _TimelineUnresolvedFieldPresence,
        field_name: str,
    ) -> None:
        if presence is _TimelineUnresolvedFieldPresence.REQUIRED and value is None:
            raise _check_failure(
                code.ACTIVATION,
                f"{path}.{field_name}",
                f"required presence does not follow the kind {kind.value!r}",
            )
        if presence is _TimelineUnresolvedFieldPresence.ABSENT and value is not None:
            raise _check_failure(
                code.ACTIVATION,
                f"{path}.{field_name}",
                f"required absence does not follow the kind {kind.value!r}",
            )

    check_presence(
        value=terminal.input_owner_ref,
        presence=shape.input_owner_ref,
        field_name="input_owner_ref",
    )
    check_presence(
        value=terminal.source_member_order,
        presence=shape.source_member_order,
        field_name="source_member_order",
    )
    check_presence(
        value=terminal.affecting_work_id,
        presence=shape.affecting_work_id,
        field_name="affecting_work_id",
    )
    check_presence(
        value=terminal.compiled_occurrence_root,
        presence=shape.compiled_occurrence_root,
        field_name="compiled_occurrence_root",
    )
    check_presence(
        value=terminal.plan_member_ref,
        presence=shape.plan_member_ref,
        field_name="plan_member_ref",
    )
    check_presence(
        value=terminal.checked_transition_outcome_root,
        presence=shape.checked_transition_outcome_root,
        field_name="checked_transition_outcome_root",
    )
    check_presence(
        value=terminal.outer_result_reason,
        presence=shape.outer_result_reason,
        field_name="outer_result_reason",
    )
    if (type(terminal.scope) is ExactInfluenceScope) != (
        shape.scope is _TimelineUnresolvedScopeShape.EXACT
    ):
        raise _check_failure(
            code.ACTIVATION,
            f"{path}.scope",
            f"scope exactness does not follow the kind {kind.value!r}",
        )
    if (type(terminal.activation) is KnownEffectiveInstant) != (
        shape.activation is _TimelineUnresolvedActivationShape.KNOWN
    ):
        raise _check_failure(
            code.ACTIVATION,
            f"{path}.activation",
            f"activation knowledge does not follow the kind {kind.value!r}",
        )


def _check_complete_history_input_account_or_raise(
    account: TimelineCheckedTransitionHistoryInputAccount,
    *,
    _require_text_value: Callable[..., str] = _require_text,
    _require_int: Callable[[JsonValue, str], int] = _require_non_negative_int,
    _require_root: Callable[[JsonValue, str], str] = _require_sha256_root,
    _check_source_roots: Callable[
        [TimelineCheckedTransitionSourceAccountRoots],
        None,
    ] = _check_source_account_roots_closed_grammar,
    _check_influence: Callable[
        [TimelineRequiredEffectInfluence, str],
        None,
    ] = _check_influence_closed_grammar,
    _check_terminal: Callable[[TimelineHistoryInputTerminal, str], None] = (
        _check_terminal_closed_grammar
    ),
    _content_hash: Callable[[IRNode | None], str] = irnode_content_hash,
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
    _recompute_terminal_root: Callable[[TimelineHistoryInputTerminal], str] = (
        _recompute_terminal_root
    ),
    _recompute_contribution_occurrence_root: Callable[
        [TimelineCommittedVersionInput], str
    ] = _recompute_contribution_occurrence_root,
    _recompute_candidate_facts_root: Callable[
        [TimelineContributionCandidateFacts], str
    ] = _recompute_candidate_facts_root,
    _recompute_influence_root: Callable[[TimelineRequiredEffectInfluence], str] = (
        _recompute_influence_root
    ),
) -> None:
    code = TimelineCompleteHistoryInputDisagreementCode
    if type(account) is not TimelineCheckedTransitionHistoryInputAccount:
        raise _check_failure(code.SPECIES, "account", "account is not the exact Core species")
    try:
        _require_text_value(account.schema, "account.schema")
        _require_text_value(account.profile_id, "account.profile_id")
        _require_text_value(account.affecting_work_id, "account.affecting_work_id")
        _require_text_value(account.affected_work_id, "account.affected_work_id")
    except (TypeError, ValueError) as error:
        raise _check_failure(code.RELATION, "account", str(error)) from error
    if account.schema != TIMELINE_CHECKED_TRANSITION_HISTORY_INPUT_ACCOUNT_SCHEMA:
        raise _check_failure(code.SPECIES, "account.schema", "schema is not supported")
    _check_source_roots(account.source_account_roots)
    influence_account = account.influence_account
    if type(influence_account) is not TimelineRequiredEffectInfluenceAccount:
        raise _check_failure(
            code.SPECIES,
            "account.influence_account",
            "influence account is not exactly typed",
        )
    for carrier, path in (
        (account, "account"),
        (influence_account, "account.influence_account"),
    ):
        if (
            carrier.authorizes_mutation
            or carrier.replay_authorized
            or carrier.grants_execution_permit
            or carrier.executes_operations
        ):
            raise _check_failure(code.PERMISSION, path, "carrier claims a permission")
    try:
        _require_text_value(
            influence_account.affected_work_id,
            "account.influence_account.affected_work_id",
        )
        if type(influence_account.influences) is not tuple:
            raise TypeError("account.influence_account.influences must be an exact tuple")
        _require_int(
            influence_account.influence_count,
            "account.influence_account.influence_count",
        )
        _require_root(
            influence_account.influence_account_root,
            "account.influence_account.influence_account_root",
        )
    except (TypeError, ValueError) as error:
        raise _check_failure(
            code.RELATION,
            "account.influence_account",
            str(error),
        ) from error
    if influence_account.influence_count != len(influence_account.influences):
        raise _check_failure(
            code.COUNT,
            "account.influence_account.influence_count",
            "retained count does not equal the supplied influence population",
        )
    supplied_influence_terminal_roots: list[str] = []
    for index, influence in enumerate(influence_account.influences):
        influence_path = f"account.influence_account.influences[{index}]"
        _check_influence(influence, influence_path)
        supplied_influence_terminal_roots.append(influence.history_input_terminal_root)
        if influence.affected_work_id != influence_account.affected_work_id:
            raise _check_failure(
                code.ANCHOR,
                f"{influence_path}.affected_work_id",
                "influence does not anchor its supplied account",
            )
    if (
        supplied_influence_terminal_roots != sorted(supplied_influence_terminal_roots)
        or len(supplied_influence_terminal_roots)
        != len(set(supplied_influence_terminal_roots))
    ):
        raise _check_failure(
            code.IDENTITY,
            "account.influence_account.influences",
            "influences are not unique in canonical terminal-root order",
        )
    counts = {
        "committed": 0,
        "benign": 0,
        "exclusion": 0,
        "unresolved": 0,
        "invalid": 0,
    }
    seen_roots: set[str] = set()
    seen_units: set[TimelineHistoryInputUnitKey] = set()
    contribution_roots: list[str] = []
    expected_influences: list[TimelineRequiredEffectInfluence] = []
    for stage_name, terminals, stage_kinds in (
        ("member_terminals", account.member_terminals, _MEMBER_STAGE_KINDS),
        (
            "account_residual_terminals",
            account.account_residual_terminals,
            _ACCOUNT_RESIDUAL_STAGE_KINDS,
        ),
    ):
        if type(terminals) is not tuple:
            raise _check_failure(code.SPECIES, f"account.{stage_name}", "not an exact tuple")
        previous_key: TimelineHistoryInputTerminalOrderKey | None = None
        for index, terminal in enumerate(terminals):
            path = f"account.{stage_name}[{index}]"
            species = type(terminal)
            if species not in _HISTORY_INPUT_TERMINAL_TYPES:
                raise _check_failure(code.SPECIES, path, "terminal is outside the closed union")
            _check_terminal(terminal, path)
            if (
                terminal.authorizes_mutation
                or terminal.replay_authorized
                or terminal.grants_execution_permit
                or terminal.executes_operations
            ):
                raise _check_failure(code.PERMISSION, path, "terminal claims a permission")
            kind = terminal.source_terminal_kind
            if type(kind) is not TimelineHistoryInputSourceTerminalKind:
                raise _check_failure(code.SPECIES, f"{path}.source_terminal_kind", "not exact")
            if kind not in stage_kinds:
                raise _check_failure(code.COUNT, path, "terminal kind is in the wrong stage")
            if species is TimelineCommittedVersionInput:
                admitted = _COMMITTED_VERSION_KINDS
            elif species is TimelineBenignNoWriteInput:
                admitted = _BENIGN_NO_WRITE_KINDS
            elif species is TimelineProvedExclusionInput:
                admitted = _PROVED_EXCLUSION_KINDS
            elif species is TimelineRequiredEffectUnresolvedInput:
                admitted = _UNRESOLVED_REQUIRED_EFFECT_KINDS
            else:
                admitted = _INVALID_OR_UNREADABLE_KINDS
            if kind not in admitted:
                raise _check_failure(code.SPECIES, path, "terminal kind does not match species")
            if terminal.profile_id != account.profile_id:
                raise _check_failure(code.ANCHOR, f"{path}.profile_id", "profile anchor differs")
            if terminal.affected_work_id != account.affected_work_id:
                raise _check_failure(
                    code.ANCHOR, f"{path}.affected_work_id", "affected work anchor differs"
                )
            affecting = _terminal_affecting_work(terminal)
            if affecting is not None and affecting != account.affecting_work_id:
                raise _check_failure(
                    code.ANCHOR, f"{path}.affecting_work_id", "affecting work anchor differs"
                )
            if _recompute_terminal_root(terminal) != terminal.terminal_root:
                raise _check_failure(code.ROOT, f"{path}.terminal_root", "does not recompute")
            if terminal.terminal_root in seen_roots:
                raise _check_failure(code.IDENTITY, path, "duplicate terminal root")
            seen_roots.add(terminal.terminal_root)
            unit_key = _terminal_unit_key(terminal)
            if unit_key in seen_units:
                raise _check_failure(code.IDENTITY, path, "duplicate input unit")
            seen_units.add(unit_key)
            order_key = _terminal_order_key(terminal)
            if previous_key is not None and _terminal_order_precedes(
                order_key, previous_key
            ):
                raise _check_failure(code.ROOT, path, "terminals are not in canonical order")
            previous_key = order_key
            if type(terminal) is TimelineCommittedVersionInput:
                counts["committed"] += 1
                if _recompute_contribution_occurrence_root(terminal) != (
                    terminal.contribution_occurrence_root
                ):
                    raise _check_failure(
                        code.IDENTITY,
                        f"{path}.contribution_occurrence_root",
                        "intrinsic identity does not recompute",
                    )
                if terminal.contribution_occurrence_root in contribution_roots:
                    raise _check_failure(
                        code.IDENTITY, path, "duplicate contribution occurrence"
                    )
                contribution_roots.append(terminal.contribution_occurrence_root)
                if terminal.checked_postcondition_root != terminal.returned_afterstate_root:
                    raise _check_failure(
                        code.RELATION,
                        f"{path}.checked_postcondition_root",
                        "postcondition does not equal the returned afterstate",
                    )
                if terminal.landed_section.recompute_root() != terminal.landed_section_root:
                    raise _check_failure(
                        code.ROOT, f"{path}.landed_section_root", "does not recompute"
                    )
                facts = terminal.candidate_facts
                if type(facts) is not TimelineContributionCandidateFacts:
                    raise _check_failure(
                        code.CANDIDATE_FACTS, f"{path}.candidate_facts", "not exact"
                    )
                landed = terminal.landed_section.to_ir_node()
                if (
                    facts.effective != terminal.transition_instant
                    or facts.enacted != ""
                    or facts.expires != ""
                    or facts.variant_kind != "permanent"
                    or facts.source_representation
                    is not TimelineContributionSourceRepresentation.ABSENT_OPERATION_SOURCE
                    or facts.operation_sequence != terminal.source_member_order
                    or facts.applicability_count != 0
                    or facts.content_hash != _content_hash(landed)
                    or facts.snapshot_ownership != "complete_subtree"
                ):
                    raise _check_failure(
                        code.CANDIDATE_FACTS,
                        f"{path}.candidate_facts",
                        "candidate facts are not the origin-independent projection",
                    )
                if _recompute_candidate_facts_root(facts) != facts.facts_root:
                    raise _check_failure(
                        code.ROOT, f"{path}.candidate_facts.facts_root", "does not recompute"
                    )
            elif type(terminal) is TimelineBenignNoWriteInput:
                counts["benign"] += 1
            elif type(terminal) is TimelineProvedExclusionInput:
                counts["exclusion"] += 1
            elif type(terminal) is TimelineRequiredEffectUnresolvedInput:
                counts["unresolved"] += 1
                expected_influences.append(
                    TimelineRequiredEffectInfluence(
                        history_input_terminal_root=terminal.terminal_root,
                        source_terminal_kind=terminal.source_terminal_kind,
                        affected_work_id=terminal.affected_work_id,
                        affecting_work_id=terminal.affecting_work_id,
                        compiled_occurrence_root=terminal.compiled_occurrence_root,
                        plan_member_ref=terminal.plan_member_ref,
                        checked_transition_outcome_root=(
                            terminal.checked_transition_outcome_root
                        ),
                        upstream_unresolved_root=terminal.upstream_unresolved_root,
                        scope=terminal.scope,
                        activation=terminal.activation,
                        reason_codes=terminal.reason_codes,
                    )
                )
            else:
                counts["invalid"] += 1
    total = len(account.member_terminals) + len(account.account_residual_terminals)
    expected_counts = (
        ("member_terminal_count", account.member_terminal_count, len(account.member_terminals)),
        (
            "account_residual_terminal_count",
            account.account_residual_terminal_count,
            len(account.account_residual_terminals),
        ),
        ("history_input_terminal_count", account.history_input_terminal_count, total),
        (
            "committed_version_terminal_count",
            account.committed_version_terminal_count,
            counts["committed"],
        ),
        ("benign_no_write_terminal_count", account.benign_no_write_terminal_count, counts["benign"]),
        (
            "proved_exclusion_terminal_count",
            account.proved_exclusion_terminal_count,
            counts["exclusion"],
        ),
        (
            "unresolved_required_effect_terminal_count",
            account.unresolved_required_effect_terminal_count,
            counts["unresolved"],
        ),
        (
            "invalid_or_unreadable_terminal_count",
            account.invalid_or_unreadable_terminal_count,
            counts["invalid"],
        ),
        ("candidate_count", account.candidate_count, counts["committed"]),
        (
            "produced_timeline_occurrence_count",
            account.produced_timeline_occurrence_count,
            counts["committed"],
        ),
        ("influence_count", account.influence_count, counts["unresolved"]),
        ("all_other_terminal_successor_count", account.all_other_terminal_successor_count, 0),
    )
    for field_name, actual, expected in expected_counts:
        if type(actual) is not int or actual != expected:
            raise _check_failure(code.COUNT, f"account.{field_name}", "count does not recount")
    if sum(counts.values()) != total:
        raise _check_failure(code.COUNT, "account", "species counts do not partition")
    if counts["invalid"] != 0:
        raise _check_failure(
            code.CARDINALITY,
            "account.invalid_or_unreadable_terminal_count",
            "first-profile accounts have no invalid-or-unreadable terminal",
        )
    if type(account.contribution_occurrence_roots) is not tuple:
        raise _check_failure(
            code.SPECIES,
            "account.contribution_occurrence_roots",
            "must be an exact tuple",
        )
    for index, contribution_root in enumerate(account.contribution_occurrence_roots):
        try:
            _require_root(
                contribution_root,
                f"account.contribution_occurrence_roots[{index}]",
            )
        except (TypeError, ValueError) as error:
            raise _check_failure(
                code.RELATION,
                f"account.contribution_occurrence_roots[{index}]",
                str(error),
            ) from error
    if tuple(contribution_roots) != account.contribution_occurrence_roots:
        raise _check_failure(
            code.IDENTITY,
            "account.contribution_occurrence_roots",
            "contribution occurrence roots do not recompute",
        )
    expected_ordered = tuple(
        sorted(expected_influences, key=lambda item: item.history_input_terminal_root)
    )
    if influence_account.affected_work_id != account.affected_work_id:
        raise _check_failure(code.ANCHOR, "account.influence_account", "affected work differs")
    if influence_account.influence_count != len(expected_ordered):
        raise _check_failure(
            code.COUNT,
            "account.influence_account.influence_count",
            "retained count does not equal the reconstructed influence population",
        )
    if len(influence_account.influences) != len(expected_ordered):
        raise _check_failure(code.COUNT, "account.influence_account", "influence count differs")
    for index, (actual, expected) in enumerate(
        zip(influence_account.influences, expected_ordered, strict=True)
    ):
        if actual != expected:
            raise _check_failure(
                code.RELATION,
                f"account.influence_account.influences[{index}]",
                "influence is not the projection of its unresolved terminal",
            )
        if _recompute_influence_root(actual) != actual.influence_root:
            raise _check_failure(
                code.ROOT,
                f"account.influence_account.influences[{index}].influence_root",
                "does not recompute",
            )
    expected_influence_account_root = _identity_hash(
        {
            "schema": "timeline.required_effect_influence_account.internal.v1",
            "affected_work_id": account.affected_work_id,
            "influence_count": len(expected_ordered),
            "influence_roots": [item.influence_root for item in expected_ordered],
        }
    )
    if influence_account.influence_account_root != expected_influence_account_root:
        raise _check_failure(
            code.ROOT,
            "account.influence_account.influence_account_root",
            "does not recompute",
        )
    member_root = _identity_hash(
        {
            "schema": "timeline.history_input_terminal_population.internal.v1",
            "stage": "member",
            "count": len(account.member_terminals),
            "terminal_roots": [t.terminal_root for t in account.member_terminals],
        }
    )
    residual_root = _identity_hash(
        {
            "schema": "timeline.history_input_terminal_population.internal.v1",
            "stage": "account_residual",
            "count": len(account.account_residual_terminals),
            "terminal_roots": [
                t.terminal_root for t in account.account_residual_terminals
            ],
        }
    )
    if (
        member_root != account.member_terminal_population_root
        or residual_root != account.account_residual_terminal_population_root
    ):
        raise _check_failure(code.ROOT, "account.population_roots", "do not recompute")
    roots = account.source_account_roots
    expected_roots_root = _identity_hash(
        {
            "schema": "timeline.checked_transition_source_account_roots.internal.v1",
            "checked_input_account_root": roots.checked_input_account_root,
            "checked_closure_root": roots.checked_closure_root,
            "checked_plan_account_root": roots.checked_plan_account_root,
            "plan_value_root": roots.plan_value_root,
            "checked_transition_root": roots.checked_transition_root,
            "checked_disposition_root": roots.checked_disposition_root,
        }
    )
    if expected_roots_root != roots.roots_root:
        raise _check_failure(
            code.ROOT, "account.source_account_roots.roots_root", "does not recompute"
        )
    if counts["committed"] and roots.checked_transition_root is None:
        raise _check_failure(
            code.RELATION,
            "account.source_account_roots.checked_transition_root",
            "a committed terminal requires a checked transition root",
        )
    expected_account_root = _identity_hash(
        {
            "schema": account.schema,
            "profile_id": account.profile_id,
            "affecting_work_id": account.affecting_work_id,
            "affected_work_id": account.affected_work_id,
            "member_terminal_count": len(account.member_terminals),
            "account_residual_terminal_count": len(account.account_residual_terminals),
            "committed_version_terminal_count": counts["committed"],
            "benign_no_write_terminal_count": counts["benign"],
            "proved_exclusion_terminal_count": counts["exclusion"],
            "unresolved_required_effect_terminal_count": counts["unresolved"],
            "invalid_or_unreadable_terminal_count": counts["invalid"],
            "member_terminal_population_root": member_root,
            "account_residual_terminal_population_root": residual_root,
            "contribution_occurrence_roots": list(contribution_roots),
            "influence_account_root": expected_influence_account_root,
            "source_account_roots_root": expected_roots_root,
        }
    )
    if expected_account_root != account.history_input_account_root:
        raise _check_failure(
            code.ROOT, "account.history_input_account_root", "does not recompute"
        )


def check_timeline_complete_history_input_account(
    account: TimelineCheckedTransitionHistoryInputAccount,
) -> TimelineCompleteHistoryInputCheckResult:
    """CORE-1: return a typed agreement/disagreement for one exact account.

    The checker reconstructs species, intrinsic identities, staged counts,
    canonical roots, anchors, known/unknown activation and scope,
    origin-independent candidate facts, singleton cardinality, and the
    absence of permission-shaped data.  It calls no compiler, workspace,
    producer, origin, candidate, or PIT owner, and it imports no frontend.
    """

    try:
        _check_complete_history_input_account_or_raise(account)
    except _TimelineHistoryInputCheckFailure as failure:
        return TimelineCompleteHistoryInputDisagreement(
            code=failure.code,
            path=failure.path,
            detail=str(failure)[:400] or type(failure).__name__,
        )
    except (TypeError, ValueError) as error:
        return TimelineCompleteHistoryInputDisagreement(
            code=TimelineCompleteHistoryInputDisagreementCode.RELATION,
            path="account",
            detail=str(error)[:400] or type(error).__name__,
        )
    return TimelineCompleteHistoryInputAgreement(
        history_input_account_root=account.history_input_account_root,
        history_input_terminal_count=account.history_input_terminal_count,
        committed_version_terminal_count=account.committed_version_terminal_count,
        influence_count=account.influence_count,
    )


# --- CORE-2: committed terminal to producer ---------------------------------


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineCommittedContributionProducerDerivation:
    """One private occurrence-to-producer derivation (CORE-2), undeclared.

    ``producer`` is a real ``CommittedContributionVersionProducer`` whose root
    is a function of the intrinsic occurrence root only; it is NOT declared
    into a workspace population by this derivation alone and reaches no
    workspace. ``derivation_root`` is derived.
    """

    contribution_occurrence_root: str
    producer: CommittedContributionVersionProducer
    derivation_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue, str], str] = _require_sha256_root,
        _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
        _producer_schema: str = _COMMITTED_CONTRIBUTION_VERSION_PRODUCER_SCHEMA,
        _schema: str = _TIMELINE_COMMITTED_CONTRIBUTION_PRODUCER_DERIVATION_SCHEMA,
    ) -> None:
        name = "TimelineCommittedContributionProducerDerivation"
        _require_root(self.contribution_occurrence_root, f"{name}.contribution_occurrence_root")
        if type(self.producer) is not CommittedContributionVersionProducer:
            raise TypeError(f"{name}.producer must be an exact CommittedContributionVersionProducer")
        if self.producer.contribution_occurrence_root != self.contribution_occurrence_root:
            raise ValueError(f"{name}.producer does not derive from the occurrence root")
        expected_producer_root = _identity_hash(
            {
                "schema": _producer_schema,
                "contribution_occurrence_root": self.contribution_occurrence_root,
            }
        )
        if self.producer.producer_root != expected_producer_root:
            raise ValueError(f"{name}.producer root is not a function of the occurrence root")
        object.__setattr__(
            self,
            "derivation_root",
            _identity_hash(
                {
                    "schema": _schema,
                    "contribution_occurrence_root": self.contribution_occurrence_root,
                    "producer_root": self.producer.producer_root,
                }
            ),
        )


def _derive_committed_contribution_version_producer(
    terminal: TimelineCommittedVersionInput,
    _recompute_occurrence: Callable[[TimelineCommittedVersionInput], str] = (
        _recompute_contribution_occurrence_root
    ),
) -> TimelineCommittedContributionProducerDerivation:
    """Definition-time-bound CORE-2 implementation."""

    if type(terminal) is not TimelineCommittedVersionInput:
        raise TypeError("producer derivation requires an exact TimelineCommittedVersionInput")
    occurrence_root = _recompute_occurrence(terminal)
    if occurrence_root != terminal.contribution_occurrence_root:
        raise ValueError("committed terminal intrinsic identity does not recompute")
    return TimelineCommittedContributionProducerDerivation(
        contribution_occurrence_root=occurrence_root,
        producer=CommittedContributionVersionProducer(
            contribution_occurrence_root=occurrence_root
        ),
    )


def derive_committed_contribution_version_producer(
    terminal: TimelineCommittedVersionInput,
) -> TimelineCommittedContributionProducerDerivation:
    """CORE-2: recompute the intrinsic identity, then derive one producer.

    The public relation exposes no checker or constructor substitution.
    """

    return _derive_committed_contribution_version_producer(terminal)


def derive_committed_contribution_version_producers(
    account: TimelineCheckedTransitionHistoryInputAccount,
) -> tuple[TimelineCommittedContributionProducerDerivation, ...]:
    """CORE-2 over one account: exactly one producer per committed terminal."""

    if type(account) is not TimelineCheckedTransitionHistoryInputAccount:
        raise TypeError(
            "producer derivation requires an exact TimelineCheckedTransitionHistoryInputAccount"
        )
    derivations: list[TimelineCommittedContributionProducerDerivation] = []
    for terminal in (*account.member_terminals, *account.account_residual_terminals):
        if type(terminal) is TimelineCommittedVersionInput:
            derivations.append(derive_committed_contribution_version_producer(terminal))
    producer_roots = [item.producer.producer_root for item in derivations]
    if len(producer_roots) != len(set(producer_roots)):
        raise ValueError("committed contribution producer roots collide")
    if len(derivations) != account.committed_version_terminal_count:
        raise ValueError("producer count does not equal the committed terminal count")
    return tuple(derivations)


# --- CORE-3: producer to origin ----------------------------------------------


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineCommittedContributionOriginDerivation:
    """One private terminal-and-producer-to-origin derivation (CORE-3).

    ``origin`` is a real ``CommittedContributionWriteOrigin`` projected from
    §5.1 fields of the exact checked terminal plus the already derived
    producer root.  It is not attached to any ``ProvisionVersion``, declared
    in any producer population, or written to any workspace; CORE-4 owns the
    candidate.  ``derivation_root`` is derived.
    """

    terminal_root: str
    producer_root: str
    origin: CommittedContributionWriteOrigin
    derivation_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue, str], str] = _require_sha256_root,
        _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
        _schema: str = _TIMELINE_COMMITTED_CONTRIBUTION_ORIGIN_DERIVATION_SCHEMA,
    ) -> None:
        name = "TimelineCommittedContributionOriginDerivation"
        _require_root(self.terminal_root, f"{name}.terminal_root")
        _require_root(self.producer_root, f"{name}.producer_root")
        if type(self.origin) is not CommittedContributionWriteOrigin:
            raise TypeError(
                f"{name}.origin must be an exact CommittedContributionWriteOrigin"
            )
        if self.origin.contribution_producer_root != self.producer_root:
            raise ValueError(f"{name}.origin does not carry the derived producer root")
        object.__setattr__(
            self,
            "derivation_root",
            _identity_hash(
                {
                    "schema": _schema,
                    "terminal_root": self.terminal_root,
                    "producer_root": self.producer_root,
                    "origin_root": self.origin.origin_root,
                }
            ),
        )


def _derive_committed_contribution_write_origin(
    terminal: TimelineCommittedVersionInput,
    producer_derivation: TimelineCommittedContributionProducerDerivation,
    _origin_type: type[CommittedContributionWriteOrigin] = (
        CommittedContributionWriteOrigin
    ),
) -> TimelineCommittedContributionOriginDerivation:
    """Definition-time-bound CORE-3 implementation."""

    if type(terminal) is not TimelineCommittedVersionInput:
        raise TypeError("origin derivation requires an exact TimelineCommittedVersionInput")
    if type(producer_derivation) is not TimelineCommittedContributionProducerDerivation:
        raise TypeError(
            "origin derivation requires an exact "
            "TimelineCommittedContributionProducerDerivation"
        )
    # The producer must be the one derived from THIS terminal.  Without this
    # join a caller could pair a terminal with another unit's producer and mint
    # an origin that misattributes the contribution.
    if (
        producer_derivation.contribution_occurrence_root
        != terminal.contribution_occurrence_root
    ):
        raise ValueError("producer derivation does not belong to this committed terminal")
    return TimelineCommittedContributionOriginDerivation(
        terminal_root=terminal.terminal_root,
        producer_root=producer_derivation.producer.producer_root,
        origin=_origin_type(
            compiled_occurrence_root=terminal.compiled_occurrence_root,
            plan_value_root=terminal.plan_value_root,
            plan_member_ref=terminal.plan_member_ref,
            checked_transition_outcome_root=terminal.checked_transition_outcome_root,
            affecting_work_id=terminal.affecting_work_id,
            affected_work_id=terminal.affected_work_id,
            resolved_target_path=terminal.resolved_target_path,
            transition_instant=terminal.transition_instant,
            state_revision=terminal.state_revision,
            contribution_producer_root=producer_derivation.producer.producer_root,
        ),
    )


def derive_committed_contribution_write_origin(
    terminal: TimelineCommittedVersionInput,
    producer_derivation: TimelineCommittedContributionProducerDerivation,
) -> TimelineCommittedContributionOriginDerivation:
    """CORE-3: project only §5.1 fields into one exact committed origin.

    The relation reads the checked terminal and the already derived producer.
    It calls no operation-origin factory, performs no descendant retarget, and
    exposes no constructor substitution.  Evidence roots the terminal carries
    for disagreement (``transition_check_root``, ``disposition_root``) are
    deliberately NOT projected: the origin commits to the checked relation,
    not to the evidence that may disagree about it.
    """

    return _derive_committed_contribution_write_origin(terminal, producer_derivation)


# --- CORE-4: origin to candidate ---------------------------------------------


def _contribution_candidate_version_root(
    version: ProvisionVersion,
    _version_type: type[ProvisionVersion] = ProvisionVersion,
    _origin_type: type[CommittedContributionWriteOrigin] = CommittedContributionWriteOrigin,
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
    _schema: str = _TIMELINE_COMMITTED_CONTRIBUTION_CANDIDATE_VERSION_SCHEMA,
) -> str:
    """Hash the complete §5.2 candidate without the operation frozen projection."""

    if type(version) is not _version_type:
        raise TypeError("candidate version root requires an exact ProvisionVersion")
    origin = version.replay_origin
    if type(origin) is not _origin_type:
        raise TypeError(
            "candidate version root requires an exact CommittedContributionWriteOrigin"
        )
    if type(version.applicability) is not tuple:
        raise TypeError("ProvisionVersion.applicability must be an exact tuple")
    return _identity_hash(
        {
            "schema": _schema,
            "effective": version.effective,
            "enacted": version.enacted,
            "expires": version.expires,
            "variant_kind": version.variant_kind,
            "content_hash": version.content_hash,
            "operation_sequence": version.operation_sequence,
            "applicability_count": len(version.applicability),
            "source": None,
            "snapshot_ownership": version.snapshot_ownership,
            "replay_origin_root": origin.origin_root,
        }
    )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineCommittedContributionCandidateDerivation:
    """One private terminal-to-candidate derivation (CORE-4), undeclared.

    ``candidate`` is a real ``ProvisionVersion`` whose §5.2 fields are fixed by
    the checked terminal and the exact just-derived committed origin.  It is not
    written to any workspace, declared in any producer population, or attached
    to any output subject or key.  ``candidate_version_root`` and
    ``derivation_root`` are derived.
    """

    terminal_root: str
    producer_root: str
    origin_root: str
    candidate: ProvisionVersion
    candidate_version_root: str = field(init=False)
    derivation_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue, str], str] = _require_sha256_root,
        _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
        _version_type: type[ProvisionVersion] = ProvisionVersion,
        _origin_type: type[CommittedContributionWriteOrigin] = (
            CommittedContributionWriteOrigin
        ),
        _schema: str = _TIMELINE_COMMITTED_CONTRIBUTION_CANDIDATE_DERIVATION_SCHEMA,
        _candidate_version_root: Callable[[ProvisionVersion], str] = (
            _contribution_candidate_version_root
        ),
    ) -> None:
        name = "TimelineCommittedContributionCandidateDerivation"
        _require_root(self.terminal_root, f"{name}.terminal_root")
        _require_root(self.producer_root, f"{name}.producer_root")
        _require_root(self.origin_root, f"{name}.origin_root")
        if type(self.candidate) is not _version_type:
            raise TypeError(f"{name}.candidate must be an exact ProvisionVersion")
        origin = self.candidate.replay_origin
        if type(origin) is not _origin_type:
            raise TypeError(
                f"{name}.candidate.replay_origin must be an exact "
                "CommittedContributionWriteOrigin"
            )
        if origin.origin_root != self.origin_root:
            raise ValueError(f"{name}.candidate does not carry the derived origin root")
        if origin.contribution_producer_root != self.producer_root:
            raise ValueError(
                f"{name}.candidate does not carry the derived producer root"
            )
        if self.candidate.source is not None:
            raise ValueError(f"{name}.candidate.source must be the ruled empty absence")
        if self.candidate.enacted != "" or self.candidate.expires != "":
            raise ValueError(f"{name}.candidate carries non-empty enactment or expiry")
        if self.candidate.variant_kind != _CONTRIBUTION_VARIANT_KIND:
            raise ValueError(f"{name}.candidate.variant_kind is not fixed permanent")
        if self.candidate.applicability != ():
            raise ValueError(f"{name}.candidate.applicability must be exactly empty")
        if self.candidate.snapshot_ownership != _CONTRIBUTION_SNAPSHOT_OWNERSHIP:
            raise ValueError(
                f"{name}.candidate.snapshot_ownership is not complete_subtree"
            )
        recomputed_content_hash = irnode_content_hash(self.candidate.content)
        if self.candidate.content_hash != recomputed_content_hash:
            raise ValueError(f"{name}.candidate.content_hash does not recompute")
        expected_candidate_version_root = _candidate_version_root(self.candidate)
        object.__setattr__(
            self,
            "candidate_version_root",
            expected_candidate_version_root,
        )
        object.__setattr__(
            self,
            "derivation_root",
            _identity_hash(
                {
                    "schema": _schema,
                    "terminal_root": self.terminal_root,
                    "producer_root": self.producer_root,
                    "origin_root": self.origin_root,
                    "candidate_version_root": expected_candidate_version_root,
                }
            ),
        )


def _derive_committed_contribution_candidate(
    terminal: TimelineCommittedVersionInput,
    producer_derivation: TimelineCommittedContributionProducerDerivation,
    origin_derivation: TimelineCommittedContributionOriginDerivation,
    _version_type: type[ProvisionVersion] = ProvisionVersion,
    _facts_type: type[TimelineContributionCandidateFacts] = (
        TimelineContributionCandidateFacts
    ),
) -> TimelineCommittedContributionCandidateDerivation:
    """Definition-time-bound CORE-4 implementation."""

    if type(terminal) is not TimelineCommittedVersionInput:
        raise TypeError(
            "candidate derivation requires an exact TimelineCommittedVersionInput"
        )
    if type(producer_derivation) is not TimelineCommittedContributionProducerDerivation:
        raise TypeError(
            "candidate derivation requires an exact "
            "TimelineCommittedContributionProducerDerivation"
        )
    if type(origin_derivation) is not TimelineCommittedContributionOriginDerivation:
        raise TypeError(
            "candidate derivation requires an exact "
            "TimelineCommittedContributionOriginDerivation"
        )
    if (
        producer_derivation.contribution_occurrence_root
        != terminal.contribution_occurrence_root
    ):
        raise ValueError("producer derivation does not belong to this committed terminal")
    if origin_derivation.terminal_root != terminal.terminal_root:
        raise ValueError("origin derivation does not belong to this committed terminal")
    if origin_derivation.producer_root != producer_derivation.producer.producer_root:
        raise ValueError("origin derivation does not carry the derived producer root")
    facts = terminal.candidate_facts
    if type(facts) is not _facts_type:
        raise TypeError("committed terminal candidate facts must be exact")
    content = terminal.landed_section.to_ir_node()
    candidate = _version_type(
        effective=facts.effective,
        enacted=facts.enacted,
        expires=facts.expires,
        variant_kind="permanent",
        content=content,
        source=None,
        operation_sequence=facts.operation_sequence,
        applicability=(),
        content_hash=facts.content_hash,
        replay_origin=origin_derivation.origin,
        snapshot_ownership=facts.snapshot_ownership,
    )
    return TimelineCommittedContributionCandidateDerivation(
        terminal_root=terminal.terminal_root,
        producer_root=producer_derivation.producer.producer_root,
        origin_root=origin_derivation.origin.origin_root,
        candidate=candidate,
    )


def derive_committed_contribution_candidate(
    terminal: TimelineCommittedVersionInput,
    producer_derivation: TimelineCommittedContributionProducerDerivation,
    origin_derivation: TimelineCommittedContributionOriginDerivation,
) -> TimelineCommittedContributionCandidateDerivation:
    """CORE-4: derive one exact §5.2 ``ProvisionVersion`` candidate.

    The relation reads the checked terminal, the already derived producer, and
    the exact just-derived committed origin.  It performs no workspace write,
    declares no producer population, and exposes no constructor substitution.
    Non-positive terminals cannot call this constructor.
    """

    return _derive_committed_contribution_candidate(
        terminal,
        producer_derivation,
        origin_derivation,
    )


# --- W1-1: candidate to primary subject/key ----------------------------------


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineCommittedContributionPrimaryOutputDerivation:
    """One private candidate-to-primary-subject derivation (W1-1), undeclared.

    ``output_subject`` and ``output_key`` bind the already derived producer and
    §5.2 candidate to one exact checked target address and the workspace
    version identity.  Nothing is written to any workspace.
    ``derivation_root`` is derived.
    """

    producer_root: str
    candidate_version_root: str
    address: LegalAddress
    output_subject: TimelineCommittedContributionPrimaryOutputSubject
    output_key: OutputKey
    derivation_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue, str], str] = _require_sha256_root,
        _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
        _schema: str = _TIMELINE_COMMITTED_CONTRIBUTION_PRIMARY_OUTPUT_DERIVATION_SCHEMA,
        _subject_type: type[TimelineCommittedContributionPrimaryOutputSubject] = (
            TimelineCommittedContributionPrimaryOutputSubject
        ),
        _key_type: type[OutputKey] = OutputKey,
        _role: TimelineProducedVersionOutputRole = (
            TimelineProducedVersionOutputRole.COMMITTED_CONTRIBUTION_PRIMARY
        ),
    ) -> None:
        name = "TimelineCommittedContributionPrimaryOutputDerivation"
        _require_root(self.producer_root, f"{name}.producer_root")
        _require_root(self.candidate_version_root, f"{name}.candidate_version_root")
        if type(self.address) is not LegalAddress:
            raise TypeError(f"{name}.address must be an exact LegalAddress")
        if type(self.output_subject) is not _subject_type:
            raise TypeError(
                f"{name}.output_subject must be an exact "
                "TimelineCommittedContributionPrimaryOutputSubject"
            )
        if type(self.output_key) is not _key_type:
            raise TypeError(f"{name}.output_key must be an exact OutputKey")
        if self.output_key.output_role is not _role:
            raise ValueError(f"{name}.output_key role must be committed_contribution_primary")
        if self.output_key.producer_root != self.producer_root:
            raise ValueError(f"{name}.output_key producer root mismatch")
        if self.output_subject.candidate_version_root != self.candidate_version_root:
            raise ValueError(f"{name}.output_subject candidate root mismatch")
        if self.output_key.final_version_root != self.candidate_version_root:
            raise ValueError(f"{name}.output_key final version root mismatch")
        object.__setattr__(
            self,
            "derivation_root",
            _identity_hash(
                {
                    "schema": _schema,
                    "producer_root": self.producer_root,
                    "candidate_version_root": self.candidate_version_root,
                    "output_subject_identity_root": self.output_subject.identity_root,
                    "output_key_root": self.output_key.key_root,
                }
            ),
        )


def derive_committed_contribution_primary_output(
    *,
    producer: CommittedContributionVersionProducer,
    candidate_derivation: TimelineCommittedContributionCandidateDerivation,
    address: LegalAddress | None = None,
    _producer_type: type[CommittedContributionVersionProducer] = (
        CommittedContributionVersionProducer
    ),
    _subject_type: type[TimelineCommittedContributionPrimaryOutputSubject] = (
        TimelineCommittedContributionPrimaryOutputSubject
    ),
    _key_type: type[OutputKey] = OutputKey,
    _role: TimelineProducedVersionOutputRole = (
        TimelineProducedVersionOutputRole.COMMITTED_CONTRIBUTION_PRIMARY
    ),
    _origin_type: type[CommittedContributionWriteOrigin] = (
        CommittedContributionWriteOrigin
    ),
    _build_subject: Callable[
        ..., TimelineProducedVersionOutputSubject
    ] = _closed_output_subject_for_producer,
    _candidate_version_root: Callable[[ProvisionVersion], str] = (
        _contribution_candidate_version_root
    ),
    _output_version_root: Callable[[ProvisionVersion], str] = (
        _provision_version_root
    ),
    _require_address: Callable[[LegalAddress], LegalAddress] = (
        require_exact_legal_address_projection
    ),
) -> TimelineCommittedContributionPrimaryOutputDerivation:
    """W1-1: derive one contribution-primary subject and ``OutputKey``.

    The relation reads the already derived producer and exact CORE-4 candidate.
    Subject and ``OutputKey`` use the workspace version identity after the
    CORE-4 candidate root recomputes.  It performs no workspace write and
    exposes no constructor substitution.
    """

    if type(producer) is not _producer_type:
        raise TypeError(
            "W1-1 requires an exact CommittedContributionVersionProducer"
        )
    if type(candidate_derivation) is not TimelineCommittedContributionCandidateDerivation:
        raise TypeError(
            "W1-1 requires an exact TimelineCommittedContributionCandidateDerivation"
        )
    if producer.producer_root != candidate_derivation.producer_root:
        raise ValueError("W1-1 producer does not match the candidate derivation")
    replay_origin = candidate_derivation.candidate.replay_origin
    if type(replay_origin) is not _origin_type:
        raise TypeError(
            "W1-1 candidate must carry an exact CommittedContributionWriteOrigin"
        )
    target_address = (
        LegalAddress(path=replay_origin.resolved_target_path)
        if address is None
        else address
    )
    _require_address(target_address)
    if address is not None and address.path != replay_origin.resolved_target_path:
        raise ValueError("W1-1 address must bind the checked target path")
    version = candidate_derivation.candidate
    core4_root = _candidate_version_root(version)
    if core4_root != candidate_derivation.candidate_version_root:
        raise ValueError("W1-1 candidate version root does not recompute")
    version_root = _output_version_root(version)
    subject_candidate = _build_subject(
        output_role=_role,
        address=target_address,
        producer=producer,
        candidate_version_root=version_root,
    )
    if type(subject_candidate) is not _subject_type:
        raise TypeError("W1-1 subject construction returned the wrong variant")
    subject = subject_candidate
    output_key = _key_type(
        producer_root=producer.producer_root,
        output_role=_role,
        output_subject_identity_root=subject.identity_root,
        address=target_address,
        final_version_root=version_root,
    )
    return TimelineCommittedContributionPrimaryOutputDerivation(
        producer_root=producer.producer_root,
        candidate_version_root=version_root,
        address=target_address,
        output_subject=subject,
        output_key=output_key,
    )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineCommittedContributionVersionIndexItem:
    """One contribution final occurrence joined into the frozen version index.

    Private finish/frozen relation only.  It does not publish a serving map,
    activate PIT, or qualify a default compile route.
    """

    origin_root: str
    producer_root: str
    output_key_root: str
    address: LegalAddress
    population_coordinate: int
    version_root: str
    snapshot_ownership: str
    placement_row_root: str
    item_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue, str], str] = _require_sha256_root,
        _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
        _schema: str = _TIMELINE_COMMITTED_CONTRIBUTION_VERSION_INDEX_ITEM_SCHEMA,
        _ownership: str = _CONTRIBUTION_SNAPSHOT_OWNERSHIP,
    ) -> None:
        name = "TimelineCommittedContributionVersionIndexItem"
        for field_name, value in (
            ("origin_root", self.origin_root),
            ("producer_root", self.producer_root),
            ("output_key_root", self.output_key_root),
            ("version_root", self.version_root),
            ("placement_row_root", self.placement_row_root),
        ):
            _require_root(value, f"{name}.{field_name}")
        if type(self.address) is not LegalAddress:
            raise TypeError(f"{name}.address must be an exact LegalAddress")
        if type(self.population_coordinate) is not int or self.population_coordinate < 0:
            raise ValueError(f"{name}.population_coordinate must be a non-negative int")
        if self.snapshot_ownership != _ownership:
            raise ValueError(f"{name}.snapshot_ownership must be complete_subtree")
        object.__setattr__(
            self,
            "item_root",
            _identity_hash(
                {
                    "schema": _schema,
                    "origin_root": self.origin_root,
                    "producer_root": self.producer_root,
                    "output_key_root": self.output_key_root,
                    "address_path": [
                        [kind, label] for kind, label in self.address.path
                    ],
                    "population_coordinate": self.population_coordinate,
                    "version_root": self.version_root,
                    "snapshot_ownership": self.snapshot_ownership,
                    "placement_row_root": self.placement_row_root,
                }
            ),
        )


def contribution_index_items(
    rows: tuple[TimelineProducedVersionRow, ...],
) -> tuple[TimelineCommittedContributionVersionIndexItem, ...]:
    """Derive the frozen contribution index from produced primary rows."""

    items: list[TimelineCommittedContributionVersionIndexItem] = []
    for row in rows:
        if (
            row.output_role
            is not TimelineProducedVersionOutputRole.COMMITTED_CONTRIBUTION_PRIMARY
        ):
            continue
        origin = row.final_version.replay_origin
        if type(origin) is not CommittedContributionWriteOrigin:
            raise TypeError(
                "contribution index requires an exact CommittedContributionWriteOrigin"
            )
        items.append(
            TimelineCommittedContributionVersionIndexItem(
                origin_root=origin.origin_root,
                producer_root=row.producer.producer_root,
                output_key_root=row.output_key.key_root,
                address=row.address,
                population_coordinate=row.population_coordinate,
                version_root=row.output_key.final_version_root,
                snapshot_ownership=row.final_version.snapshot_ownership,
                placement_row_root=row.row_root,
            )
        )
    return tuple(items)


def contribution_index_projection(
    items: tuple[TimelineCommittedContributionVersionIndexItem, ...],
    _schema: str = _TIMELINE_COMMITTED_CONTRIBUTION_VERSION_INDEX_ITEM_SCHEMA,
) -> list[JsonValue]:
    """Project contribution index items into frozen JSON primitives."""

    return [
        {
            "schema": _schema,
            "origin_root": item.origin_root,
            "producer_root": item.producer_root,
            "output_key_root": item.output_key_root,
            "address_path": [[kind, label] for kind, label in item.address.path],
            "population_coordinate": item.population_coordinate,
            "version_root": item.version_root,
            "snapshot_ownership": item.snapshot_ownership,
            "placement_row_root": item.placement_row_root,
            "item_root": item.item_root,
        }
        for item in items
    ]


def contribution_version_index_projection(
    rows: tuple[TimelineProducedVersionRow, ...],
    _index_schema: str = _TIMELINE_CONTRIBUTION_VERSION_INDEX_SCHEMA,
    _project_items: Callable[
        [tuple[TimelineCommittedContributionVersionIndexItem, ...]], list[JsonValue]
    ] = contribution_index_projection,
) -> dict[str, JsonValue]:
    """Freeze the private contribution version-index account section."""

    return {
        "schema": _index_schema,
        "index_items": _project_items(contribution_index_items(rows)),
    }


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineCommittedContributionZeroOutputReceipt:
    """One conserved zero-output receipt for a non-positive history terminal.

    Private finish/frozen W1-4 relation only.  It does not publish a serving
    map, activate PIT, or qualify a default compile route.
    """

    terminal_root: str
    source_terminal_kind: TimelineHistoryInputSourceTerminalKind
    species: str
    influence_count: int
    receipt_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue, str], str] = _require_sha256_root,
        _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
        _schema: str = _TIMELINE_COMMITTED_CONTRIBUTION_ZERO_OUTPUT_RECEIPT_SCHEMA,
        _species: frozenset[str] = _CONTRIBUTION_ZERO_OUTPUT_SPECIES,
    ) -> None:
        name = "TimelineCommittedContributionZeroOutputReceipt"
        _require_root(self.terminal_root, f"{name}.terminal_root")
        if type(self.source_terminal_kind) is not TimelineHistoryInputSourceTerminalKind:
            raise TypeError(f"{name}.source_terminal_kind must be exact")
        if type(self.species) is not str or self.species not in _species:
            raise ValueError(f"{name}.species must be one closed zero-output species")
        expected_species = contribution_zero_output_species_for_source_terminal_kind(
            self.source_terminal_kind
        )
        if self.species != expected_species:
            raise ValueError(
                f"{name}.species must join source_terminal_kind "
                f"({expected_species!r})"
            )
        if type(self.influence_count) is not int or self.influence_count < 0:
            raise ValueError(f"{name}.influence_count must be a non-negative int")
        if self.species == "unresolved" and self.influence_count != 1:
            raise ValueError(
                "unresolved zero-output receipts require exactly one influence"
            )
        if self.species != "unresolved" and self.influence_count != 0:
            raise ValueError(
                "non-unresolved zero-output receipts carry zero influences"
            )
        object.__setattr__(
            self,
            "receipt_root",
            _identity_hash(
                {
                    "schema": _schema,
                    "terminal_root": self.terminal_root,
                    "source_terminal_kind": self.source_terminal_kind.value,
                    "species": self.species,
                    "influence_count": self.influence_count,
                }
            ),
        )


def contribution_zero_output_species_for_terminal(
    terminal: TimelineHistoryInputTerminal,
) -> str:
    """Map one non-positive history terminal to its closed W1-4 species."""

    if type(terminal) is TimelineBenignNoWriteInput:
        return "benign"
    if type(terminal) is TimelineProvedExclusionInput:
        return "exclusion"
    if type(terminal) is TimelineRequiredEffectUnresolvedInput:
        return "unresolved"
    raise TypeError("zero-output receipt requires a non-positive history terminal")


def contribution_zero_output_terminals_from_account(
    account: TimelineCheckedTransitionHistoryInputAccount,
) -> tuple[TimelineHistoryInputTerminal, ...]:
    """Extract the conserved W1-4 non-positive terminals from one CORE-1 account."""

    if type(account) is not TimelineCheckedTransitionHistoryInputAccount:
        raise TypeError(
            "zero-output terminals require an exact "
            "TimelineCheckedTransitionHistoryInputAccount"
        )
    terminals: list[TimelineHistoryInputTerminal] = []
    for terminal in (*account.member_terminals, *account.account_residual_terminals):
        species = type(terminal)
        if species is TimelineCommittedVersionInput:
            continue
        if species is TimelineInvalidOrUnreadableInput:
            raise TypeError(
                "zero-output terminals refuse invalid-or-unreadable history inputs"
            )
        if species not in (
            TimelineBenignNoWriteInput,
            TimelineProvedExclusionInput,
            TimelineRequiredEffectUnresolvedInput,
        ):
            raise TypeError("zero-output terminal requires an exact history terminal")
        terminals.append(terminal)
    return tuple(sorted(terminals, key=lambda terminal: terminal.terminal_root))


def contribution_zero_output_receipts_from_terminals(
    terminals: tuple[TimelineHistoryInputTerminal, ...],
) -> tuple[TimelineCommittedContributionZeroOutputReceipt, ...]:
    """Derive conserved W1-4 receipts from declared non-positive terminals."""

    if type(terminals) is not tuple:
        raise TypeError("zero-output terminals must be an exact tuple")
    receipts: list[TimelineCommittedContributionZeroOutputReceipt] = []
    seen: set[str] = set()
    for terminal in terminals:
        if type(terminal) is TimelineCommittedVersionInput:
            raise TypeError(
                "zero-output receipts refuse committed-version positive terminals"
            )
        if type(terminal) not in _HISTORY_INPUT_TERMINAL_TYPES:
            raise TypeError("zero-output receipt requires an exact history terminal")
        if terminal.terminal_root in seen:
            raise ValueError("zero-output terminal roots must be unique")
        seen.add(terminal.terminal_root)
        species = contribution_zero_output_species_for_terminal(terminal)
        receipts.append(
            TimelineCommittedContributionZeroOutputReceipt(
                terminal_root=terminal.terminal_root,
                source_terminal_kind=terminal.source_terminal_kind,
                species=species,
                influence_count=1 if species == "unresolved" else 0,
            )
        )
    return tuple(sorted(receipts, key=lambda receipt: receipt.terminal_root))


def contribution_zero_output_receipt_projection(
    receipt: TimelineCommittedContributionZeroOutputReceipt,
    _schema: str = _TIMELINE_COMMITTED_CONTRIBUTION_ZERO_OUTPUT_RECEIPT_SCHEMA,
) -> dict[str, JsonValue]:
    """Project one zero-output receipt into frozen JSON primitives."""

    return {
        "schema": _schema,
        "terminal_root": receipt.terminal_root,
        "source_terminal_kind": receipt.source_terminal_kind.value,
        "species": receipt.species,
        "influence_count": receipt.influence_count,
        "receipt_root": receipt.receipt_root,
    }


def contribution_zero_output_receipts_projection(
    receipts: tuple[TimelineCommittedContributionZeroOutputReceipt, ...],
    _account_schema: str = _TIMELINE_CONTRIBUTION_ZERO_OUTPUT_RECEIPTS_SCHEMA,
    _project_receipt: Callable[
        [TimelineCommittedContributionZeroOutputReceipt], dict[str, JsonValue]
    ] = contribution_zero_output_receipt_projection,
) -> dict[str, JsonValue]:
    """Freeze the private contribution zero-output receipts account section."""

    if type(receipts) is not tuple:
        raise TypeError("zero-output receipts must be an exact tuple")
    ordered = tuple(sorted(receipts, key=lambda receipt: receipt.terminal_root))
    terminals = [
        {
            "terminal_root": receipt.terminal_root,
            "source_terminal_kind": receipt.source_terminal_kind.value,
            "species": receipt.species,
        }
        for receipt in ordered
    ]
    projected = [_project_receipt(receipt) for receipt in ordered]
    influence_count = sum(receipt.influence_count for receipt in ordered)
    return {
        "schema": _account_schema,
        "terminals": terminals,
        "receipts": projected,
        "influence_count": influence_count,
    }


def contribution_checked_transition_history_input_projection(
    account: TimelineCheckedTransitionHistoryInputAccount,
    _schema: str = _TIMELINE_CHECKED_TRANSITION_HISTORY_INPUT_FROZEN_SCHEMA,
    _zero_output: Callable[
        [TimelineCheckedTransitionHistoryInputAccount],
        tuple[TimelineHistoryInputTerminal, ...],
    ] = contribution_zero_output_terminals_from_account,
    _receipts: Callable[
        [tuple[TimelineHistoryInputTerminal, ...]],
        tuple[TimelineCommittedContributionZeroOutputReceipt, ...],
    ] = contribution_zero_output_receipts_from_terminals,
    _producer_schema: str = _COMMITTED_CONTRIBUTION_VERSION_PRODUCER_SCHEMA,
    _candidate_schema: str = _TIMELINE_COMMITTED_CONTRIBUTION_CANDIDATE_VERSION_SCHEMA,
    _origin_codec: str = COMMITTED_CONTRIBUTION_WRITE_ORIGIN_CODEC,
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
    _project_path: Callable[[tuple[tuple[str, str], ...]], list[list[str]]] = _path_wire,
    _variant_kind: str = _CONTRIBUTION_VARIANT_KIND,
    _snapshot_ownership: str = _CONTRIBUTION_SNAPSHOT_OWNERSHIP,
) -> dict[str, JsonValue]:
    """Freeze CORE-1 facts the independent checker reconstructs the account root from.

    Committed-terminal rows remain exogenous CORE-1 facts.  The frozen checker
    reconstructs CORE-3 origin fields, every ``ProvisionVersion`` field, the
    CORE-4 candidate root, ``landed_section_root`` from the frozen landed IR
    JSON, each committed terminal root, benign and exclusion zero-output
    terminal roots from those species' frozen CORE-1 preimages, and
    ``history_input_account_root`` from those rows plus the staged
    terminal-root lists, source-account roots, and influence-account root.
    Unresolved zero-output rows stay three-field stubs.  It does not call
    producer constructors.
    """

    if type(account) is not TimelineCheckedTransitionHistoryInputAccount:
        raise TypeError(
            "history-input projection requires an exact "
            "TimelineCheckedTransitionHistoryInputAccount"
        )
    receipts = _receipts(_zero_output(account))
    committed_terminals: list[dict[str, JsonValue]] = []
    for terminal in (*account.member_terminals, *account.account_residual_terminals):
        if type(terminal) is not TimelineCommittedVersionInput:
            continue
        resolved_target_path = _project_path(terminal.resolved_target_path)
        producer_root = _identity_hash(
            {
                "schema": _producer_schema,
                "contribution_occurrence_root": terminal.contribution_occurrence_root,
            }
        )
        origin_root = _identity_hash(
            {
                "codec": _origin_codec,
                "kind": "committed_contribution",
                "compiled_occurrence_root": terminal.compiled_occurrence_root,
                "plan_value_root": terminal.plan_value_root,
                "plan_member_ref": terminal.plan_member_ref,
                "checked_transition_outcome_root": (
                    terminal.checked_transition_outcome_root
                ),
                "affecting_work_id": terminal.affecting_work_id,
                "affected_work_id": terminal.affected_work_id,
                "resolved_target_path": resolved_target_path,
                "transition_instant": terminal.transition_instant,
                "state_revision": terminal.state_revision,
                "contribution_producer_root": producer_root,
            }
        )
        candidate_version_root = _identity_hash(
            {
                "schema": _candidate_schema,
                "effective": terminal.transition_instant,
                "enacted": "",
                "expires": "",
                "variant_kind": _variant_kind,
                "content_hash": terminal.candidate_facts.content_hash,
                "operation_sequence": terminal.source_member_order,
                "applicability_count": 0,
                "source": None,
                "snapshot_ownership": _snapshot_ownership,
                "replay_origin_root": origin_root,
            }
        )
        committed_terminals.append(
            {
                "contribution_occurrence_root": terminal.contribution_occurrence_root,
                "profile_id": terminal.profile_id,
                "source_terminal_kind": terminal.source_terminal_kind.value,
                "input_unit_ref": terminal.input_unit_ref,
                "input_owner_ref": terminal.input_owner_ref,
                "compiled_occurrence_root": terminal.compiled_occurrence_root,
                "plan_value_root": terminal.plan_value_root,
                "plan_member_ref": terminal.plan_member_ref,
                "checked_transition_outcome_root": (
                    terminal.checked_transition_outcome_root
                ),
                "transition_check_root": terminal.transition_check_root,
                "disposition_root": terminal.disposition_root,
                "affecting_work_id": terminal.affecting_work_id,
                "affected_work_id": terminal.affected_work_id,
                "resolved_target_path": resolved_target_path,
                "transition_instant": terminal.transition_instant,
                "state_revision": terminal.state_revision,
                "source_member_order": terminal.source_member_order,
                "landed_section": terminal.landed_section.to_ir_node().to_jsonable_dict(),
                "landed_section_root": terminal.landed_section_root,
                "checked_postcondition_root": terminal.checked_postcondition_root,
                "returned_afterstate_root": terminal.returned_afterstate_root,
                "candidate_version_root": candidate_version_root,
            }
        )
    benign_terminals: list[dict[str, JsonValue]] = []
    exclusion_terminals: list[dict[str, JsonValue]] = []
    for terminal in (*account.member_terminals, *account.account_residual_terminals):
        if type(terminal) is TimelineBenignNoWriteInput:
            benign_terminals.append(
                {
                    "profile_id": terminal.profile_id,
                    "source_terminal_kind": terminal.source_terminal_kind.value,
                    "input_unit_ref": terminal.input_unit_ref,
                    "input_owner_ref": terminal.input_owner_ref,
                    "compiled_occurrence_root": terminal.compiled_occurrence_root,
                    "plan_value_root": terminal.plan_value_root,
                    "plan_member_ref": terminal.plan_member_ref,
                    "checked_transition_outcome_root": (
                        terminal.checked_transition_outcome_root
                    ),
                    "transition_check_root": terminal.transition_check_root,
                    "disposition_root": terminal.disposition_root,
                    "idempotence_account_root": terminal.idempotence_account_root,
                    "affecting_work_id": terminal.affecting_work_id,
                    "affected_work_id": terminal.affected_work_id,
                    "resolved_target_path": _project_path(terminal.resolved_target_path),
                    "transition_instant": terminal.transition_instant,
                    "state_revision": terminal.state_revision,
                    "source_member_order": terminal.source_member_order,
                }
            )
            continue
        if type(terminal) is TimelineProvedExclusionInput:
            exclusion_terminals.append(
                {
                    "profile_id": terminal.profile_id,
                    "source_terminal_kind": terminal.source_terminal_kind.value,
                    "input_unit_ref": terminal.input_unit_ref,
                    "input_owner_ref": terminal.input_owner_ref,
                    "compiled_occurrence_root": terminal.compiled_occurrence_root,
                    "exclusion_relation_root": terminal.exclusion_relation_root,
                    "affecting_work_id": terminal.affecting_work_id,
                    "affected_work_id": terminal.affected_work_id,
                    "source_member_order": terminal.source_member_order,
                }
            )
    roots = account.source_account_roots
    return {
        "schema": _schema,
        "history_input_account_root": account.history_input_account_root,
        "profile_id": account.profile_id,
        "affecting_work_id": account.affecting_work_id,
        "affected_work_id": account.affected_work_id,
        "source_account_roots": {
            "checked_input_account_root": roots.checked_input_account_root,
            "checked_closure_root": roots.checked_closure_root,
            "checked_plan_account_root": roots.checked_plan_account_root,
            "plan_value_root": roots.plan_value_root,
            "checked_transition_root": roots.checked_transition_root,
            "checked_disposition_root": roots.checked_disposition_root,
        },
        "influence_account_root": account.influence_account.influence_account_root,
        "member_terminal_roots": [
            terminal.terminal_root for terminal in account.member_terminals
        ],
        "account_residual_terminal_roots": [
            terminal.terminal_root for terminal in account.account_residual_terminals
        ],
        "contribution_occurrence_roots": list(account.contribution_occurrence_roots),
        "committed_terminals": committed_terminals,
        "benign_terminals": benign_terminals,
        "exclusion_terminals": exclusion_terminals,
        "zero_output_terminals": [
            {
                "terminal_root": receipt.terminal_root,
                "source_terminal_kind": receipt.source_terminal_kind.value,
                "species": receipt.species,
            }
            for receipt in receipts
        ],
    }


# --- PIT-1 pure relation: known/unknown activation ---------------------------


class TimelineInfluenceQueryType(Enum):
    """Closed PIT query types classified by the influence relation."""

    GOVERNING = "governing"
    IN_FORCE = "in_force"


class TimelineInfluenceActivation(Enum):
    """Closed activation outcome of one influence for one exact query."""

    ACTIVE = "active"
    INACTIVE = "inactive"


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineInfluenceQuery:
    """One exact query: affected work, ISO instant, query type, optional path.

    ``requested_path`` ``None`` means the whole affected work is queried.
    """

    affected_work_id: str
    instant: str
    query_type: TimelineInfluenceQueryType
    requested_path: tuple[tuple[str, str], ...] | None

    def __post_init__(
        self,
        _require_text: Callable[..., str] = _require_text,
        _require_date: Callable[[JsonValue, str], str] = _require_iso_date,
        _require_path: Callable[
            [tuple[tuple[str, str], ...], str], tuple[tuple[str, str], ...]
        ] = _require_canonical_path,
    ) -> None:
        _require_text(self.affected_work_id, "TimelineInfluenceQuery.affected_work_id")
        _require_date(self.instant, "TimelineInfluenceQuery.instant")
        if type(self.query_type) is not TimelineInfluenceQueryType:
            raise TypeError("TimelineInfluenceQuery.query_type must be exact")
        if self.requested_path is not None:
            _require_path(self.requested_path, "TimelineInfluenceQuery.requested_path")


def _paths_intersect(
    left: tuple[tuple[str, str], ...],
    right: tuple[tuple[str, str], ...],
) -> bool:
    shorter = min(len(left), len(right))
    return left[:shorter] == right[:shorter]


def classify_timeline_required_effect_influence(
    *,
    influence: TimelineRequiredEffectInfluence,
    query: TimelineInfluenceQuery,
) -> TimelineInfluenceActivation:
    """Pure §8.4 relation: no PIT, no history, no state.

    * a known instant activates ``governing`` and ``in_force`` on and after
      that instant; an unknown instant activates every query;
    * an exact scope narrows only by canonical path prefix and only when its
      dependency list is empty (Core owns no codec for those coordinates);
      an unknown scope covers the whole affected work;
    * a query for a different work is a pairing defect and is rejected.
    """

    if type(influence) is not TimelineRequiredEffectInfluence:
        raise TypeError("classification requires an exact TimelineRequiredEffectInfluence")
    if type(query) is not TimelineInfluenceQuery:
        raise TypeError("classification requires an exact TimelineInfluenceQuery")
    if query.affected_work_id != influence.affected_work_id:
        raise ValueError("influence and query name different affected works")
    if influence.discharge is not TimelineInfluenceDischarge.UNDISCHARGED:
        raise ValueError("only undischarged influences are classified")
    activation = influence.activation
    if type(activation) is KnownEffectiveInstant:
        instant_active = query.instant >= activation.value
    elif type(activation) is UnknownEffectiveInstant:
        instant_active = True
    else:
        raise TypeError("influence activation is outside the closed instant union")
    scope = influence.scope
    if type(scope) is ExactInfluenceScope:
        if query.requested_path is None or scope.dependency_paths:
            scope_active = True
        else:
            scope_active = _paths_intersect(query.requested_path, scope.write_region)
    elif type(scope) is UnknownInfluenceScope:
        scope_active = True
    else:
        raise TypeError("influence scope is outside the closed scope union")
    if instant_active and scope_active:
        return TimelineInfluenceActivation.ACTIVE
    return TimelineInfluenceActivation.INACTIVE


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineInfluenceAccountClassification:
    """Query-local classification of one influence account; not a PIT result."""

    query: TimelineInfluenceQuery
    influence_account_root: str
    active_influence_roots: tuple[str, ...]
    activation: TimelineInfluenceActivation
    classification_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue, str], str] = _require_sha256_root,
        _project_path: Callable[[tuple[tuple[str, str], ...]], list[list[str]]] = (
            _path_wire
        ),
        _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
        _schema: str = _TIMELINE_INFLUENCE_ACCOUNT_CLASSIFICATION_SCHEMA,
    ) -> None:
        name = "TimelineInfluenceAccountClassification"
        if type(self.query) is not TimelineInfluenceQuery:
            raise TypeError(f"{name}.query must be exact")
        _require_root(self.influence_account_root, f"{name}.influence_account_root")
        if type(self.active_influence_roots) is not tuple:
            raise TypeError(f"{name}.active_influence_roots must be an exact tuple")
        for index, root in enumerate(self.active_influence_roots):
            _require_root(root, f"{name}.active_influence_roots[{index}]")
        if type(self.activation) is not TimelineInfluenceActivation:
            raise TypeError(f"{name}.activation must be exact")
        if (self.activation is TimelineInfluenceActivation.ACTIVE) != bool(
            self.active_influence_roots
        ):
            raise ValueError(f"{name}.activation does not follow the active roots")
        object.__setattr__(
            self,
            "classification_root",
            _identity_hash(
                {
                    "schema": _schema,
                    "affected_work_id": self.query.affected_work_id,
                    "instant": self.query.instant,
                    "query_type": self.query.query_type.value,
                    "requested_path": (
                        None
                        if self.query.requested_path is None
                        else _project_path(self.query.requested_path)
                    ),
                    "influence_account_root": self.influence_account_root,
                    "active_influence_roots": list(self.active_influence_roots),
                    "activation": self.activation.value,
                }
            ),
        )


def classify_timeline_required_effect_influence_account(
    *,
    account: TimelineRequiredEffectInfluenceAccount,
    query: TimelineInfluenceQuery,
) -> TimelineInfluenceAccountClassification:
    """Classify every influence of one account for one exact query (pure)."""

    if type(account) is not TimelineRequiredEffectInfluenceAccount:
        raise TypeError("classification requires an exact TimelineRequiredEffectInfluenceAccount")
    if type(query) is not TimelineInfluenceQuery:
        raise TypeError("classification requires an exact TimelineInfluenceQuery")
    if query.affected_work_id != account.affected_work_id:
        raise ValueError("influence account and query name different affected works")
    active: list[str] = []
    for influence in account.influences:
        if (
            classify_timeline_required_effect_influence(
                influence=influence,
                query=query,
            )
            is TimelineInfluenceActivation.ACTIVE
        ):
            active.append(influence.influence_root)
    return TimelineInfluenceAccountClassification(
        query=query,
        influence_account_root=account.influence_account_root,
        active_influence_roots=tuple(active),
        activation=(
            TimelineInfluenceActivation.ACTIVE
            if active
            else TimelineInfluenceActivation.INACTIVE
        ),
    )
