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
from itertools import pairwise
from dataclasses import dataclass, field
from enum import Enum, StrEnum
from types import MappingProxyType
from typing import TYPE_CHECKING, ClassVar, Literal, assert_never, final, get_args

if TYPE_CHECKING:
    from lawvm.core.timeline_occurrence import TimelineMapWorkspaceFinishBundle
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
    OperationOccurrenceDerivation,
    ProvisionTimeline,
    ProvisionVersion,
    ProvisionWriteOrigin,
    require_exact_legal_address_projection,
    ScopePredicate,
    build_legal_operation_without_scope_confidence,
    operation_write_origin_or_none,
)
from lawvm.core.ir_helpers import irnode_content_hash
from lawvm.core.mutation_boundary import TreePath
from lawvm.core.payload_elaboration import PayloadCompletenessWitness
from lawvm.core.promotion_chain_carriers.state_snapshot import ImmutableIRStateSnapshot
from lawvm.core.semantic_types import FacetKind, IRNodeKind, StructuralAction
from lawvm.core.scope_confidence import ScopeConfidence, UnregisteredScopeConfidence
from lawvm.core.phase_result import Finding, OBLIGATION_ROLE, OBSERVATION_ROLE
from lawvm.core.promotion_chain_carriers.execution_subject import (
    closed_address_projection,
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
from lawvm.core.observed_write_audit import (
    ObservedCompleteSectionReplaceAuditRefinement,
    ObservedWriteAudit,
    build_observed_write_audit,
)
from lawvm.core.mutation_events import MutationEvent
from lawvm.core.branch_authority import BranchContext
from lawvm.core.execution_authorization import ExecutionAuthorization
from lawvm.core.temporal import TemporalEvent
from lawvm.core.write_receipt import DivergenceKind, WriteReceipt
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
from lawvm.core.frozen_values import freeze_mapping

from lawvm.core.timeline_plan import (
    TimelineCompilationPlan,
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


TIMELINE_CHECKED_TRANSITION_HISTORY_INPUT_ZERO_ONLY_FROZEN_SCHEMA = (
    "timeline.checked_transition_history_input.frozen.v5"
)
TIMELINE_CHECKED_HISTORY_ZERO_OUTPUT_RECEIPTS_SCHEMA = (
    "timeline.checked_history_input_zero_output_receipts.internal.v1"
)


from lawvm.core.timeline_occurrence import (  # noqa: E402
    TIMELINE_ORDERED_TEMPORAL_EVENT_ROOT_SCHEMA as TIMELINE_ORDERED_TEMPORAL_EVENT_ROOT_SCHEMA,
    TimelineFrozenOutputProduct,
    TimelineInputOccurrenceRef,
    TimelineInputPopulationKind,
    TimelineVersionIndexAccount,
    _ordered_temporal_event_population_root as _ordered_temporal_event_population_root,
    _require_timeline_map_key_address_join,
    timeline_temporal_event_occurrence_root,
)
from lawvm.core.timeline_output_verification import (  # noqa: E402
    TimelineCheckedHistoryOutputBindingAgreement,
    TimelineOrdinaryHistoryOutputBindingAgreement,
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
        # Occupancy acyclicity. A known-date return or same-time swap is a
        # finite wave step. An undated loop can still repeat, because a
        # missing instant may coincide with any edge. Reject that at
        # construction so materialization does not inherit it.
        try:
            assert_acyclic(self.migration_events)
        except LineageCycleError as exc:
            raise ValueError(
                "MaterializationLineagePlan.migration_events form a directed cycle; "
                "lineage resolution would not terminate. "
                f"Cycle events: {tuple(ev.event_id for ev in exc.cycle_events)}"
            ) from exc


class LineageCycleError(Exception):
    """Raised when occupancy can repeat an undated migration walk.

    A later return and a same-time swap are finite wave steps, not cycles.
    Reflexive ``from == to`` events are benign identity no-ops.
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
    """Raise :class:`LineageCycleError` when occupancy can repeat.

    The decision is ``timeline_lineage.check_lineage_acyclic``. A later
    return and a same-time swap are finite wave steps. A missing effective
    date may coincide with any edge, so an undated loop still fails.
    Reflexive events are identity no-ops and are not edges.
    """

    from lawvm.core.provenance import migration_event_sort_key
    from lawvm.core.timeline_lineage import check_lineage_acyclic

    result = check_lineage_acyclic(migration_events)
    if result.acyclic:
        return
    unused = [
        event
        for event in migration_events
        if event.from_address != event.to_address
    ]
    cycle_events: list[MigrationEvent] = []
    for source, destination in pairwise(result.cycle):
        candidates = [
            event
            for event in unused
            if event.from_address == source and event.to_address == destination
        ]
        if not candidates:
            raise LineageCycleError(tuple(cycle_events) or tuple(unused[:1]))
        chosen = min(candidates, key=migration_event_sort_key)
        unused.remove(chosen)
        cycle_events.append(chosen)
    raise LineageCycleError(tuple(cycle_events))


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
    # PIT active-set filter receipt. The address was selected, then removed
    # by parent masking, unique section-label absorption, or temporary-ancestor
    # masking. Non-blocking: the filter is the decision; the issue is its
    # rejected lane. Insertion order is not the authority.
    "selected_address_filtered_from_active_set",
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
            "selected_address_filtered_from_active_set",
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
    elif issue.kind == "selected_address_filtered_from_active_set":
        kind = "TIME.SELECTED_ADDRESS_FILTERED_FROM_ACTIVE_SET"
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
    finish_bundle: "TimelineMapWorkspaceFinishBundle | None" = None  # pep649-forward-ref: TimelineMapWorkspaceFinishBundle owned in timeline_occurrence
    checked_history_output_binding_agreement: (
        TimelineCheckedHistoryOutputBindingAgreement | None
    ) = None
    checked_history_composition: "TimelineCheckedHistoryComposition | None" = None  # pep649-forward-ref: same-module class defined later
    ordinary_history_composition: "TimelineOrdinaryHistoryComposition | None" = None  # pep649-forward-ref: same-module class defined later
    parent_composition_output_binding_agreement: "TimelineParentCompositionOutputBindingAgreement | None" = None  # pep649-forward-ref: same-module class defined later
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
        _history_binding_agreement_type: type[
            TimelineCheckedHistoryOutputBindingAgreement
        ] = TimelineCheckedHistoryOutputBindingAgreement,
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
        if self.finish_bundle is not None:
            from lawvm.core.timeline_occurrence import TimelineMapWorkspaceFinishBundle

            if type(self.finish_bundle) is not TimelineMapWorkspaceFinishBundle:
                raise TypeError(
                    "TimelineCompilationResult.finish_bundle must contain the exact "
                    "one-finish bundle or None"
                )
            if self.frozen_output_product is not self.finish_bundle.frozen_product:
                raise ValueError(
                    "TimelineCompilationResult frozen product differs from its actual finish bundle"
                )
        if self.checked_history_output_binding_agreement is not None and (
            type(self.checked_history_output_binding_agreement)
            is not _history_binding_agreement_type
        ):
            raise TypeError(
                "TimelineCompilationResult.checked_history_output_binding_agreement "
                "must contain an exact checked-history output binding agreement or None"
            )
        if self.checked_history_composition is not None and type(
            self.checked_history_composition
        ) is not TimelineCheckedHistoryComposition:
            raise TypeError(
                "TimelineCompilationResult.checked_history_composition must be "
                "an exact composition or None"
            )
        if self.parent_composition_output_binding_agreement is not None and type(
            self.parent_composition_output_binding_agreement
        ) is not TimelineParentCompositionOutputBindingAgreement:
            raise TypeError(
                "TimelineCompilationResult parent output binding must be exact"
            )
        if self.parent_composition_output_binding_agreement is not None:
            binding = self.parent_composition_output_binding_agreement
            if self.finish_bundle is None or binding.finish_bundle is not self.finish_bundle:
                raise ValueError(
                    "TimelineCompilationResult parent output binding must retain its exact finish bundle"
                )
            if binding.bound_product is not self.frozen_output_product:
                raise ValueError(
                    "TimelineCompilationResult parent output binding must retain its exact frozen product"
                )
            if len(self.timelines) != len(self.finish_bundle.timelines) or any(
                address not in self.timelines
                or self.timelines[address] is not timeline
                for address, timeline in self.finish_bundle.timelines.items()
            ):
                raise ValueError(
                    "TimelineCompilationResult serving rows differ from its exact finish bundle"
                )
        if (self.frozen_output_product is None) != (
            self.output_verification_agreement is None
        ):
            raise ValueError(
                "TimelineCompilationResult requires the frozen output product "
                "and verifier agreement together"
            )
        if (self.frozen_output_product is None) != (
            self.checked_history_output_binding_agreement is None
        ):
            raise ValueError(
                "TimelineCompilationResult requires the frozen output product "
                "and checked-history binding agreement together"
            )
        if self.frozen_output_product is not None:
            agreement = self.output_verification_agreement
            binding_agreement = self.checked_history_output_binding_agreement
            if agreement is None:
                raise RuntimeError("verified frozen output pair lost its agreement")
            if binding_agreement is None:
                raise RuntimeError("verified output lost its checked-history binding")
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
            if binding_agreement.output_account_root != inventory.output_account.baseline_root:
                raise ValueError(
                    "TimelineCompilationResult checked-history binding must join "
                    "the frozen output account root"
                )
            if self.checked_history_composition is None:
                if self.ordinary_history_composition is None:
                    if binding_agreement.expected_history_composition_root is not None:
                        raise ValueError(
                            "TimelineCompilationResult composition binding has no typed composition"
                        )
                elif (
                    binding_agreement.expected_history_input_account_root is not None
                    or binding_agreement.expected_history_composition_root
                    != self.ordinary_history_composition.composition_root
                ):
                    raise ValueError(
                        "TimelineCompilationResult ordinary composition binding "
                        "does not join its exact typed input"
                    )
            elif self.ordinary_history_composition is not None:
                raise ValueError(
                    "TimelineCompilationResult cannot join both checked and ordinary composition"
                )
            elif (
                binding_agreement.expected_history_input_account_root is not None
                or binding_agreement.expected_history_composition_root
                != self.checked_history_composition.composition_root
            ):
                raise ValueError(
                    "TimelineCompilationResult composition binding does not join "
                    "its exact typed input"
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
# This region is additive and non-serving. ``compile_timelines_ex`` consumes
# its exact account only after CORE-1 agrees, then retains the checked subject
# and population facts while the workspace builds the proposed output. The
# compile return path binds those facts to the finished product separately
# from the standalone product-only self-consistency verifier. This region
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
_TIMELINE_SOURCE_COMPILATION_PROVENANCE_ROOTS_SCHEMA = (
    "timeline.source_compilation_provenance_roots.internal.v2"
)
_TIMELINE_CHECKED_TRANSITION_HISTORY_INPUT_ACCOUNT_SCHEMA_V2 = (
    "timeline.checked_transition_history_input_account.internal.v2"
)
_TIMELINE_SOURCE_COMPILATION_COUNTED_OVERFLOW_SCHEMA = (
    "timeline.source_compilation_counted_overflow.internal.v2"
)
_TIMELINE_SOURCE_COMPILATION_ACTION_OVERFLOW_SCHEMA = (
    "timeline.source_compilation_action_overflow.internal.v2"
)
_TIMELINE_SOURCE_COMPILATION_UNIT_ROW_SCHEMA = (
    "timeline.source_compilation_unit_row.internal.v2"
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
    SOURCE_COMPILATION_UNIT_UNRESOLVED = "source_compilation_unit_unresolved"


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
        _K.SOURCE_COMPILATION_UNIT_UNRESOLVED,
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
    _TimelineUnresolvedKindConstraintShape(
        source_terminal_kind=_K.SOURCE_COMPILATION_UNIT_UNRESOLVED,
        input_owner_ref=_REQUIRED_UNRESOLVED_FIELD,
        source_member_order=_OPTIONAL_UNRESOLVED_FIELD,
        affecting_work_id=_REQUIRED_UNRESOLVED_FIELD,
        compiled_occurrence_root=_ABSENT_UNRESOLVED_FIELD,
        plan_member_ref=_ABSENT_UNRESOLVED_FIELD,
        checked_transition_outcome_root=_ABSENT_UNRESOLVED_FIELD,
        outer_result_reason=_REQUIRED_UNRESOLVED_FIELD,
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


class TimelineSourceCompilationCheckedMemberOutcome(Enum):
    """Closed checked-member outcome retained in a source-unit crosswalk."""

    COMMITTED = "committed"
    BENIGN_NO_WRITE = "benign_no_write"
    REQUIRED_EFFECT_UNRESOLVED = "required_effect_unresolved"


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineSourceCompilationCountedOverflow:
    """Omitted-member overflow conservation: original root, count, digest.

    Omitted identities are never invented. Zero omitted count keeps root and
    digest absent; a nonzero count requires both.
    """

    original_overflow_root: str | None
    omitted_count: int
    omitted_digest: str | None
    overflow_aggregate_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue, str], str] = _require_sha256_root,
        _require_int: Callable[[JsonValue, str], int] = _require_non_negative_int,
        _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
        _schema: str = _TIMELINE_SOURCE_COMPILATION_COUNTED_OVERFLOW_SCHEMA,
    ) -> None:
        name = "TimelineSourceCompilationCountedOverflow"
        _require_int(self.omitted_count, f"{name}.omitted_count")
        if self.omitted_count == 0:
            if (
                self.original_overflow_root is not None
                or self.omitted_digest is not None
            ):
                raise ValueError(
                    f"{name} original_overflow_root and omitted_digest must be "
                    "absent when omitted_count is 0"
                )
        else:
            if self.original_overflow_root is None or self.omitted_digest is None:
                raise ValueError(
                    f"{name} original_overflow_root and omitted_digest are "
                    "required when omitted_count is nonzero"
                )
            _require_root(
                self.original_overflow_root,
                f"{name}.original_overflow_root",
            )
            _require_root(self.omitted_digest, f"{name}.omitted_digest")
        object.__setattr__(
            self,
            "overflow_aggregate_root",
            _identity_hash(
                {
                    "schema": _schema,
                    "original_overflow_root": self.original_overflow_root,
                    "omitted_count": self.omitted_count,
                    "omitted_digest": self.omitted_digest,
                }
            ),
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineSourceCompilationActionOverflowMetadata:
    """Action-overflow metadata that never charges denominator unit weight."""

    action_overflow_root: str | None
    action_overflow_metadata_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue, str], str] = _require_sha256_root,
        _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
        _schema: str = _TIMELINE_SOURCE_COMPILATION_ACTION_OVERFLOW_SCHEMA,
    ) -> None:
        name = "TimelineSourceCompilationActionOverflowMetadata"
        if self.action_overflow_root is not None:
            _require_root(self.action_overflow_root, f"{name}.action_overflow_root")
        object.__setattr__(
            self,
            "action_overflow_metadata_root",
            _identity_hash(
                {
                    "schema": _schema,
                    "action_overflow_root": self.action_overflow_root,
                    "denominator_weight": 0,
                }
            ),
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineSourceCompilationSourceNegativeArm:
    """Source-compilation unresolved disposition for one eligibility terminal.

    ``history_terminal_root`` names the resulting required-effect history
    terminal. ``upstream_negative_root`` names the genuine eligibility-negative
    or blocked-handoff footing; it is not assumed identical to the row's
    eligibility terminal.
    """

    history_terminal_root: str
    upstream_negative_root: str

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue, str], str] = _require_sha256_root,
    ) -> None:
        name = "TimelineSourceCompilationSourceNegativeArm"
        _require_root(self.history_terminal_root, f"{name}.history_terminal_root")
        _require_root(self.upstream_negative_root, f"{name}.upstream_negative_root")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineSourceCompilationCheckedMemberRef:
    """One checked-member crosswalk entry with its history terminal.

    Contribution occurrence roots are not stored here; for committed members
    they derive from the joined history terminal.
    """

    member_ref: str
    history_terminal_root: str
    member_outcome: TimelineSourceCompilationCheckedMemberOutcome

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue, str], str] = _require_sha256_root,
    ) -> None:
        name = "TimelineSourceCompilationCheckedMemberRef"
        _require_root(self.member_ref, f"{name}.member_ref")
        _require_root(self.history_terminal_root, f"{name}.history_terminal_root")
        if type(self.member_outcome) is not TimelineSourceCompilationCheckedMemberOutcome:
            raise TypeError(
                f"{name}.member_outcome must be exactly "
                "TimelineSourceCompilationCheckedMemberOutcome"
            )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineSourceCompilationCheckedMemberArm:
    """Complete checked-member crosswalk for one eligibility terminal.

    Retains committed, benign, and unresolved members. Contribution roots alone
    are not a complete crosswalk.
    """

    member_crosswalk: tuple[TimelineSourceCompilationCheckedMemberRef, ...]

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(self) -> None:
        name = "TimelineSourceCompilationCheckedMemberArm"
        if type(self.member_crosswalk) is not tuple or not self.member_crosswalk:
            raise ValueError(f"{name}.member_crosswalk must be a non-empty exact tuple")
        seen_members: set[str] = set()
        seen_terminals: set[str] = set()
        for index, entry in enumerate(self.member_crosswalk):
            if type(entry) is not TimelineSourceCompilationCheckedMemberRef:
                raise TypeError(
                    f"{name}.member_crosswalk[{index}] must be exactly "
                    "TimelineSourceCompilationCheckedMemberRef"
                )
            if entry.member_ref in seen_members:
                raise ValueError(f"{name}.member_crosswalk member_ref must be unique")
            if entry.history_terminal_root in seen_terminals:
                raise ValueError(
                    f"{name}.member_crosswalk history_terminal_root must be unique"
                )
            seen_members.add(entry.member_ref)
            seen_terminals.add(entry.history_terminal_root)


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineSourceCompilationOrdinaryHandoffArm:
    """Ordinary outside-family handoff disposition for one eligibility terminal.

    Presence of this arm is not applied-state success. Exactly one of a complete
    ordinary operation population root or a genuine zero-output receipt root is
    required. Full population membership join against parent/ordinary owners
    requires ``TimelineSourceCompilationOrdinaryHandoffJoinInput``.
    """

    checked_partition_handoff_ref: str
    ordinary_operation_population_root: str | None
    ordinary_zero_output_receipt_root: str | None

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue, str], str] = _require_sha256_root,
    ) -> None:
        name = "TimelineSourceCompilationOrdinaryHandoffArm"
        _require_root(
            self.checked_partition_handoff_ref,
            f"{name}.checked_partition_handoff_ref",
        )
        has_population = self.ordinary_operation_population_root is not None
        has_zero = self.ordinary_zero_output_receipt_root is not None
        if has_population == has_zero:
            raise ValueError(
                f"{name} requires exactly one of ordinary_operation_population_root "
                "or ordinary_zero_output_receipt_root"
            )
        if has_population:
            _require_root(
                self.ordinary_operation_population_root,
                f"{name}.ordinary_operation_population_root",
            )
        if has_zero:
            _require_root(
                self.ordinary_zero_output_receipt_root,
                f"{name}.ordinary_zero_output_receipt_root",
            )


TimelineSourceCompilationUnitDisposition = (
    TimelineSourceCompilationSourceNegativeArm
    | TimelineSourceCompilationCheckedMemberArm
    | TimelineSourceCompilationOrdinaryHandoffArm
)
_SOURCE_COMPILATION_UNIT_DISPOSITION_TYPES: frozenset[type] = frozenset(
    {
        TimelineSourceCompilationSourceNegativeArm,
        TimelineSourceCompilationCheckedMemberArm,
        TimelineSourceCompilationOrdinaryHandoffArm,
    }
)


def _source_compilation_disposition_wire(
    disposition: TimelineSourceCompilationUnitDisposition,
) -> dict[str, WireValue]:
    if type(disposition) is TimelineSourceCompilationSourceNegativeArm:
        return {
            "arm": "source_negative",
            "history_terminal_root": disposition.history_terminal_root,
            "upstream_negative_root": disposition.upstream_negative_root,
        }
    if type(disposition) is TimelineSourceCompilationCheckedMemberArm:
        return {
            "arm": "checked_member",
            "member_crosswalk": [
                {
                    "member_ref": entry.member_ref,
                    "history_terminal_root": entry.history_terminal_root,
                    "member_outcome": entry.member_outcome.value,
                }
                for entry in disposition.member_crosswalk
            ],
        }
    if type(disposition) is TimelineSourceCompilationOrdinaryHandoffArm:
        return {
            "arm": "ordinary_handoff",
            "checked_partition_handoff_ref": (
                disposition.checked_partition_handoff_ref
            ),
            "ordinary_operation_population_root": (
                disposition.ordinary_operation_population_root
            ),
            "ordinary_zero_output_receipt_root": (
                disposition.ordinary_zero_output_receipt_root
            ),
        }
    raise TypeError("source-compilation disposition is outside the closed arm union")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineSourceCompilationUnitRow:
    """One closed source-unit row for one retained eligibility terminal."""

    source_unit_root: str
    eligibility_terminal_root: str
    represented_unit_count: int
    disposition: TimelineSourceCompilationUnitDisposition
    row_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue, str], str] = _require_sha256_root,
        _require_int: Callable[[JsonValue, str], int] = _require_non_negative_int,
        _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
        _schema: str = _TIMELINE_SOURCE_COMPILATION_UNIT_ROW_SCHEMA,
    ) -> None:
        name = "TimelineSourceCompilationUnitRow"
        _require_root(self.source_unit_root, f"{name}.source_unit_root")
        _require_root(
            self.eligibility_terminal_root,
            f"{name}.eligibility_terminal_root",
        )
        _require_int(self.represented_unit_count, f"{name}.represented_unit_count")
        if self.represented_unit_count < 1:
            raise ValueError(f"{name}.represented_unit_count must be >= 1")
        if type(self.disposition) not in _SOURCE_COMPILATION_UNIT_DISPOSITION_TYPES:
            raise TypeError(
                f"{name}.disposition must be an exact closed source-compilation arm"
            )
        object.__setattr__(
            self,
            "row_root",
            _identity_hash(
                {
                    "schema": _schema,
                    "source_unit_root": self.source_unit_root,
                    "eligibility_terminal_root": self.eligibility_terminal_root,
                    "represented_unit_count": self.represented_unit_count,
                    "disposition": _source_compilation_disposition_wire(
                        self.disposition
                    ),
                }
            ),
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineSourceCompilationOrdinaryHandoffJoinInput:
    """Phase-local witness for ordinary-handoff population membership join.

    Complete-account checking validates ordinary-arm closed grammar without this
    input and never treats arm presence as applied success. Full ordinary
    population reconstruction against parent/ordinary owners requires this exact
    input; fabricating that join inside Core is refused.
    """

    checked_partition_handoff_ref: str
    ordinary_operation_population_root: str | None
    ordinary_zero_output_receipt_root: str | None
    ordinary_operation_refs: tuple[str, ...]

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue, str], str] = _require_sha256_root,
    ) -> None:
        name = "TimelineSourceCompilationOrdinaryHandoffJoinInput"
        _require_root(
            self.checked_partition_handoff_ref,
            f"{name}.checked_partition_handoff_ref",
        )
        has_population = self.ordinary_operation_population_root is not None
        has_zero = self.ordinary_zero_output_receipt_root is not None
        if has_population == has_zero:
            raise ValueError(
                f"{name} requires exactly one of ordinary_operation_population_root "
                "or ordinary_zero_output_receipt_root"
            )
        if type(self.ordinary_operation_refs) is not tuple:
            raise TypeError(f"{name}.ordinary_operation_refs must be an exact tuple")
        if has_population:
            _require_root(
                self.ordinary_operation_population_root,
                f"{name}.ordinary_operation_population_root",
            )
            for index, ref in enumerate(self.ordinary_operation_refs):
                _require_root(ref, f"{name}.ordinary_operation_refs[{index}]")
            if len(self.ordinary_operation_refs) != len(
                set(self.ordinary_operation_refs)
            ):
                raise ValueError(f"{name}.ordinary_operation_refs must be unique")
        else:
            _require_root(
                self.ordinary_zero_output_receipt_root,
                f"{name}.ordinary_zero_output_receipt_root",
            )
            if self.ordinary_operation_refs:
                raise ValueError(
                    f"{name}.ordinary_operation_refs must be empty for a "
                    "zero-output ordinary receipt"
                )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineSourceCompilationProvenanceRoots:
    """Closed source-compilation provenance with typed unit rows and overflows.

    Alternative to ``TimelineCheckedTransitionSourceAccountRoots`` for units that
    never reach checked occurrence/plan stages, and for mixed accounts that also
    retain checked-stage provenance. One row per retained eligibility terminal.
    Expression and residual overflow conserve omitted members only as
    root/count/digest. Action overflow is metadata with denominator weight 0.
    Represented unit weight, retained source-negative count, and checked-member
    ref count are distinct populations.
    """

    affecting_work_id: str
    affected_work_id: str
    acquired_revision_root: str
    denominator_account_root: str
    receiving_relation_root: str
    eligibility_account_root: str
    unit_rows: tuple[TimelineSourceCompilationUnitRow, ...]
    expression_overflow: TimelineSourceCompilationCountedOverflow
    residual_overflow: TimelineSourceCompilationCountedOverflow
    action_overflow: TimelineSourceCompilationActionOverflowMetadata
    roots_root: str = field(init=False)
    represented_unit_weight: int = field(init=False)
    retained_source_negative_count: int = field(init=False)
    checked_member_ref_count: int = field(init=False)
    ordinary_handoff_row_count: int = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue, str], str] = _require_sha256_root,
        _require_text: Callable[..., str] = _require_text,
        _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
        _schema: str = _TIMELINE_SOURCE_COMPILATION_PROVENANCE_ROOTS_SCHEMA,
    ) -> None:
        name = "TimelineSourceCompilationProvenanceRoots"
        _require_text(self.affecting_work_id, f"{name}.affecting_work_id")
        _require_text(self.affected_work_id, f"{name}.affected_work_id")
        if self.affecting_work_id == self.affected_work_id:
            raise ValueError(f"{name} affecting and affected work ids must differ")
        for field_name, value in (
            ("acquired_revision_root", self.acquired_revision_root),
            ("denominator_account_root", self.denominator_account_root),
            ("receiving_relation_root", self.receiving_relation_root),
            ("eligibility_account_root", self.eligibility_account_root),
        ):
            _require_root(value, f"{name}.{field_name}")
        if type(self.unit_rows) is not tuple:
            raise TypeError(f"{name}.unit_rows must be an exact tuple")
        if type(self.expression_overflow) is not TimelineSourceCompilationCountedOverflow:
            raise TypeError(
                f"{name}.expression_overflow must be exactly "
                "TimelineSourceCompilationCountedOverflow"
            )
        if type(self.residual_overflow) is not TimelineSourceCompilationCountedOverflow:
            raise TypeError(
                f"{name}.residual_overflow must be exactly "
                "TimelineSourceCompilationCountedOverflow"
            )
        if type(self.action_overflow) is not (
            TimelineSourceCompilationActionOverflowMetadata
        ):
            raise TypeError(
                f"{name}.action_overflow must be exactly "
                "TimelineSourceCompilationActionOverflowMetadata"
            )
        eligibility_roots: list[str] = []
        source_negative = 0
        checked_member_refs = 0
        ordinary_rows = 0
        represented_weight = 0
        for index, row in enumerate(self.unit_rows):
            if type(row) is not TimelineSourceCompilationUnitRow:
                raise TypeError(
                    f"{name}.unit_rows[{index}] must be exactly "
                    "TimelineSourceCompilationUnitRow"
                )
            eligibility_roots.append(row.eligibility_terminal_root)
            represented_weight += row.represented_unit_count
            disposition = row.disposition
            if type(disposition) is TimelineSourceCompilationSourceNegativeArm:
                source_negative += 1
            elif type(disposition) is TimelineSourceCompilationCheckedMemberArm:
                checked_member_refs += len(disposition.member_crosswalk)
            elif type(disposition) is TimelineSourceCompilationOrdinaryHandoffArm:
                ordinary_rows += 1
        if len(eligibility_roots) != len(set(eligibility_roots)):
            raise ValueError(
                f"{name}.unit_rows eligibility_terminal_root values must be unique"
            )
        object.__setattr__(self, "represented_unit_weight", represented_weight)
        object.__setattr__(self, "retained_source_negative_count", source_negative)
        object.__setattr__(self, "checked_member_ref_count", checked_member_refs)
        object.__setattr__(self, "ordinary_handoff_row_count", ordinary_rows)
        object.__setattr__(
            self,
            "roots_root",
            _identity_hash(
                {
                    "schema": _schema,
                    "affecting_work_id": self.affecting_work_id,
                    "affected_work_id": self.affected_work_id,
                    "acquired_revision_root": self.acquired_revision_root,
                    "denominator_account_root": self.denominator_account_root,
                    "receiving_relation_root": self.receiving_relation_root,
                    "eligibility_account_root": self.eligibility_account_root,
                    "unit_rows": [
                        {
                            "source_unit_root": row.source_unit_root,
                            "eligibility_terminal_root": row.eligibility_terminal_root,
                            "represented_unit_count": row.represented_unit_count,
                            "disposition": _source_compilation_disposition_wire(
                                row.disposition
                            ),
                            "row_root": row.row_root,
                        }
                        for row in self.unit_rows
                    ],
                    "expression_overflow_root": (
                        self.expression_overflow.overflow_aggregate_root
                    ),
                    "residual_overflow_root": (
                        self.residual_overflow.overflow_aggregate_root
                    ),
                    "action_overflow_metadata_root": (
                        self.action_overflow.action_overflow_metadata_root
                    ),
                    "represented_unit_weight": represented_weight,
                    "retained_source_negative_count": source_negative,
                    "checked_member_ref_count": checked_member_refs,
                    "ordinary_handoff_row_count": ordinary_rows,
                }
            ),
        )


def _empty_source_compilation_counted_overflow() -> (
    TimelineSourceCompilationCountedOverflow
):
    return TimelineSourceCompilationCountedOverflow(
        original_overflow_root=None,
        omitted_count=0,
        omitted_digest=None,
    )


def _empty_source_compilation_action_overflow() -> (
    TimelineSourceCompilationActionOverflowMetadata
):
    return TimelineSourceCompilationActionOverflowMetadata(action_overflow_root=None)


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
    provenance arms are the independent values; the affected/affecting work and
    profile anchors are jointly constrained (every terminal must anchor them);
    counts, contribution occurrence roots, the influence account, population
    roots, and ``history_input_account_root`` are derived.  Checked-stage
    ``source_account_roots`` remain mandatory and fully shaped whenever that arm
    is present; ``source_compilation_provenance`` is the closed alternative for
    pre-occurrence unresolved units and may appear alone or mixed.  Both
    terminal tuples must already be in canonical encoding order (see
    ``from_terminals``), so a permutation of the same terminals cannot produce a
    second root.
    """

    profile_id: str
    affecting_work_id: str
    affected_work_id: str
    member_terminals: tuple[TimelineHistoryInputTerminal, ...]
    account_residual_terminals: tuple[TimelineHistoryInputTerminal, ...]
    source_account_roots: TimelineCheckedTransitionSourceAccountRoots | None = None
    source_compilation_provenance: TimelineSourceCompilationProvenanceRoots | None = (
        None
    )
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
        source_account_roots: TimelineCheckedTransitionSourceAccountRoots | None = None,
        source_compilation_provenance: (
            TimelineSourceCompilationProvenanceRoots | None
        ) = None,
        schema: str = TIMELINE_CHECKED_TRANSITION_HISTORY_INPUT_ACCOUNT_SCHEMA,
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
            source_compilation_provenance=source_compilation_provenance,
            schema=schema,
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
        _require_text(self.profile_id, f"{name}.profile_id")
        _require_text(self.affecting_work_id, f"{name}.affecting_work_id")
        _require_text(self.affected_work_id, f"{name}.affected_work_id")
        has_checked_roots = self.source_account_roots is not None
        has_compilation_provenance = self.source_compilation_provenance is not None
        if not has_checked_roots and not has_compilation_provenance:
            raise ValueError(
                f"{name} requires checked-stage roots and/or source-compilation provenance"
            )
        if has_checked_roots and type(self.source_account_roots) is not (
            TimelineCheckedTransitionSourceAccountRoots
        ):
            raise TypeError(f"{name}.source_account_roots must be exactly typed")
        if has_compilation_provenance and type(
            self.source_compilation_provenance
        ) is not TimelineSourceCompilationProvenanceRoots:
            raise TypeError(
                f"{name}.source_compilation_provenance must be exactly typed"
            )
        if has_compilation_provenance:
            if (
                self.schema
                != _TIMELINE_CHECKED_TRANSITION_HISTORY_INPUT_ACCOUNT_SCHEMA_V2
            ):
                raise ValueError(
                    f"{name}.schema must be v2 when source-compilation provenance is present"
                )
            if (
                self.source_compilation_provenance.affecting_work_id
                != self.affecting_work_id
                or self.source_compilation_provenance.affected_work_id
                != self.affected_work_id
            ):
                raise ValueError(
                    f"{name} source-compilation provenance work pair must anchor the account"
                )
        elif self.schema != TIMELINE_CHECKED_TRANSITION_HISTORY_INPUT_ACCOUNT_SCHEMA:
            raise ValueError(
                f"{name}.schema must remain v1 for checked-stage-only accounts"
            )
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
        compilation_unresolved = tuple(
            terminal
            for terminal in unresolved
            if terminal.source_terminal_kind
            is TimelineHistoryInputSourceTerminalKind.SOURCE_COMPILATION_UNIT_UNRESOLVED
        )
        checked_stage_terminals = tuple(
            terminal
            for terminal in every
            if terminal.source_terminal_kind
            is not TimelineHistoryInputSourceTerminalKind.SOURCE_COMPILATION_UNIT_UNRESOLVED
        )
        if compilation_unresolved and not has_compilation_provenance:
            raise ValueError(
                f"{name} source-compilation unresolved terminals require "
                "source_compilation_provenance"
            )
        if checked_stage_terminals and not has_checked_roots:
            raise ValueError(
                f"{name} checked-stage terminals require source_account_roots"
            )
        if (
            has_compilation_provenance
            and not compilation_unresolved
            and not has_checked_roots
        ):
            raise ValueError(
                f"{name} source-compilation provenance without matching unresolved "
                "terminals is refused"
            )
        root_payload: dict[str, WireValue] = {
            "schema": self.schema,
            "profile_id": self.profile_id,
            "affecting_work_id": self.affecting_work_id,
            "affected_work_id": self.affected_work_id,
            "member_terminal_count": len(self.member_terminals),
            "account_residual_terminal_count": len(self.account_residual_terminals),
            "committed_version_terminal_count": len(committed),
            "benign_no_write_terminal_count": len(benign),
            "proved_exclusion_terminal_count": len(exclusions),
            "unresolved_required_effect_terminal_count": len(unresolved),
            "invalid_or_unreadable_terminal_count": len(invalid),
            "member_terminal_population_root": member_root,
            "account_residual_terminal_population_root": residual_root,
            "contribution_occurrence_roots": list(contribution_roots),
            "influence_account_root": influence_account.influence_account_root,
        }
        if has_checked_roots:
            root_payload["source_account_roots_root"] = (
                self.source_account_roots.roots_root
            )
        if has_compilation_provenance:
            root_payload["source_compilation_provenance_root"] = (
                self.source_compilation_provenance.roots_root
            )
        object.__setattr__(
            self,
            "history_input_account_root",
            _identity_hash(root_payload),
        )


class TimelineCompositionMemberDisposition(Enum):
    """Actual checked transition result retained at the Core-neutral boundary."""

    APPLIED = "applied"
    BENIGN = "benign"
    NEGATIVE = "negative"
    NOT_ATTEMPTED = "not_attempted"


class TimelineCompositionConsumerDisposition(Enum):
    """Whether the existing consumer installed its complete private fold."""

    INSTALLED_CHANGED = "installed_changed"
    INSTALLED_UNCHANGED = "installed_unchanged"
    BLOCKED = "blocked"


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineHistoryCompositionExpectedWave:
    """Pre-outcome source/plan subject for one selected amendment wave.

    This subject deliberately excludes transition outcomes and process poststate.
    It can therefore remain an independently captured denominator when a
    result row is missing or moved.  The checked transition and consumer roots
    are retained only on the resulting wave evidence.
    """

    affecting_work_id: str
    affected_work_id: str
    checked_input_account_root: str
    checked_closure_root: str
    checked_plan_account_root: str
    plan_value_root: str | None
    effective_date: str | None
    source_member_refs: tuple[str, ...]
    unpositioned_source_member_refs: tuple[str, ...]
    account_residual_refs: tuple[str, ...]
    plan_member_refs: tuple[str, ...]
    plan_member_source_refs: tuple[str, ...]
    source_subject_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(
        self,
        _require_text: Callable[..., str] = _require_text,
        _require_root: Callable[[JsonValue, str], str] = _require_sha256_root,
        _require_date: Callable[[JsonValue, str], str] = _require_iso_date,
        _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
    ) -> None:
        name = "TimelineHistoryCompositionExpectedWave"
        _require_text(self.affecting_work_id, f"{name}.affecting_work_id")
        _require_text(self.affected_work_id, f"{name}.affected_work_id")
        for field_name, root in (
            ("checked_input_account_root", self.checked_input_account_root),
            ("checked_closure_root", self.checked_closure_root),
            ("checked_plan_account_root", self.checked_plan_account_root),
        ):
            _require_root(root, f"{name}.{field_name}")
        if self.plan_value_root is not None:
            _require_root(self.plan_value_root, f"{name}.plan_value_root")
        if self.effective_date is not None:
            _require_date(self.effective_date, f"{name}.effective_date")
        for field_name, values in (
            ("source_member_refs", self.source_member_refs),
            ("unpositioned_source_member_refs", self.unpositioned_source_member_refs),
            ("account_residual_refs", self.account_residual_refs),
            ("plan_member_refs", self.plan_member_refs),
            ("plan_member_source_refs", self.plan_member_source_refs),
        ):
            if type(values) is not tuple:
                raise TypeError(f"{name}.{field_name} must be an exact tuple")
            for index, value in enumerate(values):
                _require_root(value, f"{name}.{field_name}[{index}]")
            if len(values) != len(set(values)):
                raise ValueError(f"{name}.{field_name} must preserve unique identities")
        source_refs = set(self.source_member_refs) | set(
            self.unpositioned_source_member_refs
        )
        if source_refs & set(self.account_residual_refs):
            raise ValueError(f"{name} source members and account residuals must be disjoint")
        if self.plan_value_root is None and self.plan_member_refs:
            raise ValueError(f"{name} plan members require a produced plan value")
        if len(self.plan_member_refs) != len(self.plan_member_source_refs):
            raise ValueError(f"{name} plan member references require exact source joins")
        if not set(self.plan_member_source_refs).issubset(source_refs):
            raise ValueError(f"{name} plan member source references must join source members")
        object.__setattr__(
            self,
            "source_member_refs",
            tuple(self.source_member_refs),
        )
        object.__setattr__(
            self,
            "unpositioned_source_member_refs",
            tuple(self.unpositioned_source_member_refs),
        )
        object.__setattr__(
            self,
            "account_residual_refs",
            tuple(self.account_residual_refs),
        )
        object.__setattr__(
            self,
            "plan_member_refs",
            tuple(self.plan_member_refs),
        )
        object.__setattr__(
            self,
            "plan_member_source_refs",
            tuple(self.plan_member_source_refs),
        )
        object.__setattr__(
            self,
            "source_subject_root",
            _identity_hash(
                {
                    "schema": "timeline.history_composition_source_subject.v1",
                    "affecting_work_id": self.affecting_work_id,
                    "affected_work_id": self.affected_work_id,
                    "checked_input_account_root": self.checked_input_account_root,
                    "checked_closure_root": self.checked_closure_root,
                    "checked_plan_account_root": self.checked_plan_account_root,
                    "plan_value_root": self.plan_value_root,
                    "effective_date": self.effective_date,
                    "source_member_refs": list(self.source_member_refs),
                    "unpositioned_source_member_refs": list(
                        self.unpositioned_source_member_refs
                    ),
                    "account_residual_refs": list(self.account_residual_refs),
                    "plan_member_refs": list(self.plan_member_refs),
                    "plan_member_source_refs": list(self.plan_member_source_refs),
                }
            ),
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineHistoryCompositionMemberEvidence:
    """One source unit's actual membership in a private transition sequence."""

    source_terminal_kind: TimelineHistoryInputSourceTerminalKind
    input_unit_ref: str
    input_owner_ref: str | None
    source_member_order: int | None
    terminal_root: str
    plan_member_ref: str | None
    checked_transition_outcome_root: str | None
    disposition: TimelineCompositionMemberDisposition
    sequence_index: int | None
    private_before_state_root: str | None
    private_after_state_root: str | None
    private_pre_attempt_revision: int | None
    evidence_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue, str], str] = _require_sha256_root,
        _require_text: Callable[..., str] = _require_text,
        _require_int: Callable[[JsonValue, str], int] = _require_non_negative_int,
        _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
    ) -> None:
        name = "TimelineHistoryCompositionMemberEvidence"
        if type(self.source_terminal_kind) is not TimelineHistoryInputSourceTerminalKind:
            raise TypeError(f"{name}.source_terminal_kind must be exact")
        if type(self.disposition) is not TimelineCompositionMemberDisposition:
            raise TypeError(f"{name}.disposition must be exact")
        _require_root(self.input_unit_ref, f"{name}.input_unit_ref")
        _require_root(self.terminal_root, f"{name}.terminal_root")
        for field_name, value in (
            ("input_owner_ref", self.input_owner_ref),
            ("plan_member_ref", self.plan_member_ref),
            ("checked_transition_outcome_root", self.checked_transition_outcome_root),
        ):
            if value is not None:
                _require_root(value, f"{name}.{field_name}")
        if self.source_member_order is not None:
            _require_int(self.source_member_order, f"{name}.source_member_order")
        attempted = self.disposition is not TimelineCompositionMemberDisposition.NOT_ATTEMPTED
        for field_name, value in (
            ("private_before_state_root", self.private_before_state_root),
            ("private_after_state_root", self.private_after_state_root),
        ):
            if value is not None:
                _require_root(value, f"{name}.{field_name}")
        if attempted:
            if (
                self.plan_member_ref is None
                or self.checked_transition_outcome_root is None
                or self.sequence_index is None
                or self.private_before_state_root is None
                or self.private_after_state_root is None
                or self.private_pre_attempt_revision is None
            ):
                raise ValueError(f"{name} attempted row lacks its exact transition evidence")
            _require_int(self.sequence_index, f"{name}.sequence_index")
            _require_int(
                self.private_pre_attempt_revision,
                f"{name}.private_pre_attempt_revision",
            )
        elif any(
            value is not None
            for value in (
                self.plan_member_ref,
                self.checked_transition_outcome_root,
                self.sequence_index,
                self.private_before_state_root,
                self.private_after_state_root,
                self.private_pre_attempt_revision,
            )
        ):
            raise ValueError(f"{name} unattempted row must state explicit absence")
        object.__setattr__(
            self,
            "evidence_root",
            _identity_hash(
                {
                    "schema": "timeline.history_composition_member_evidence.v1",
                    "source_terminal_kind": self.source_terminal_kind.value,
                    "input_unit_ref": self.input_unit_ref,
                    "input_owner_ref": self.input_owner_ref,
                    "source_member_order": self.source_member_order,
                    "terminal_root": self.terminal_root,
                    "plan_member_ref": self.plan_member_ref,
                    "checked_transition_outcome_root": self.checked_transition_outcome_root,
                    "disposition": self.disposition.value,
                    "sequence_index": self.sequence_index,
                    "private_before_state_root": self.private_before_state_root,
                    "private_after_state_root": self.private_after_state_root,
                    "private_pre_attempt_revision": self.private_pre_attempt_revision,
                }
            ),
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineHistoryCompositionWaveEvidence:
    """Lossless neutral projection of one intact checked-history wave."""

    source_subject_root: str
    account: TimelineCheckedTransitionHistoryInputAccount
    process_pre_state_root: str
    process_pre_revision: int
    process_post_state_root: str
    process_post_revision: int
    consumer_disposition: TimelineCompositionConsumerDisposition
    consumer_result_root: str
    members: tuple[TimelineHistoryCompositionMemberEvidence, ...]
    sequence_evidence_root: str = field(init=False)
    execution_evidence_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue, str], str] = _require_sha256_root,
        _require_int: Callable[[JsonValue, str], int] = _require_non_negative_int,
        _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
    ) -> None:
        name = "TimelineHistoryCompositionWaveEvidence"
        _require_root(self.source_subject_root, f"{name}.source_subject_root")
        if type(self.account) is not TimelineCheckedTransitionHistoryInputAccount:
            raise TypeError(f"{name}.account must be an exact checked wave account")
        for field_name, root in (
            ("process_pre_state_root", self.process_pre_state_root),
            ("process_post_state_root", self.process_post_state_root),
            ("consumer_result_root", self.consumer_result_root),
        ):
            _require_root(root, f"{name}.{field_name}")
        for field_name, revision in (
            ("process_pre_revision", self.process_pre_revision),
            ("process_post_revision", self.process_post_revision),
        ):
            _require_int(revision, f"{name}.{field_name}")
        if type(self.consumer_disposition) is not TimelineCompositionConsumerDisposition:
            raise TypeError(f"{name}.consumer_disposition must be exact")
        if type(self.members) is not tuple or not all(
            type(member) is TimelineHistoryCompositionMemberEvidence
            for member in self.members
        ):
            raise TypeError(f"{name}.members must be an exact tuple of evidence rows")
        sequence_members = tuple(
            member
            for member in self.members
            if member.sequence_index is not None
        )
        sequence_members = tuple(
            sorted(sequence_members, key=lambda member: member.sequence_index)
        )
        indexes = tuple(member.sequence_index for member in sequence_members)
        if indexes != tuple(range(len(sequence_members))):
            raise ValueError(f"{name}.members sequence indexes must be contiguous")
        if self.account.affected_work_id != self.account.influence_account.affected_work_id:
            raise ValueError(f"{name}.account influence work does not join")
        object.__setattr__(
            self,
            "sequence_evidence_root",
            _identity_hash(
                {
                    "schema": "timeline.history_composition_private_sequence.v1",
                    "members": [member.evidence_root for member in self.members],
                }
            ),
        )
        object.__setattr__(
            self,
            "execution_evidence_root",
            _identity_hash(
                {
                    "schema": "timeline.history_composition_execution_evidence.v1",
                    "source_subject_root": self.source_subject_root,
                    "history_input_account_root": self.account.history_input_account_root,
                    "sequence_evidence_root": self.sequence_evidence_root,
                    "process_pre_state_root": self.process_pre_state_root,
                    "process_pre_revision": self.process_pre_revision,
                    "process_post_state_root": self.process_post_state_root,
                    "process_post_revision": self.process_post_revision,
                    "consumer_disposition": self.consumer_disposition.value,
                    "consumer_result_root": self.consumer_result_root,
                }
            ),
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineCheckedHistoryCompositionRunInput:
    """Run-owned source expectations and process returns for Core receiving."""

    selected_source_work_ids: tuple[str, ...]
    expected_waves: tuple[TimelineHistoryCompositionExpectedWave, ...]
    waves: tuple[TimelineHistoryCompositionWaveEvidence, ...]
    initial_state_root: str
    initial_revision: int
    final_state_root: str
    final_revision: int
    source_run_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(
        self,
        _require_text: Callable[..., str] = _require_text,
        _require_root: Callable[[JsonValue, str], str] = _require_sha256_root,
        _require_int: Callable[[JsonValue, str], int] = _require_non_negative_int,
        _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
    ) -> None:
        name = "TimelineCheckedHistoryCompositionRunInput"
        if type(self.selected_source_work_ids) is not tuple or not self.selected_source_work_ids:
            raise ValueError(f"{name}.selected_source_work_ids must be a non-empty exact tuple")
        for index, work_id in enumerate(self.selected_source_work_ids):
            _require_text(work_id, f"{name}.selected_source_work_ids[{index}]")
        if len(self.selected_source_work_ids) != len(set(self.selected_source_work_ids)):
            raise ValueError(f"{name}.selected_source_work_ids must preserve unique selected sources")
        if type(self.expected_waves) is not tuple or not self.expected_waves:
            raise ValueError(f"{name}.expected_waves requires at least one retained wave")
        if not all(type(wave) is TimelineHistoryCompositionExpectedWave for wave in self.expected_waves):
            raise TypeError(f"{name}.expected_waves must contain exact source expectations")
        if type(self.waves) is not tuple or not all(
            type(wave) is TimelineHistoryCompositionWaveEvidence for wave in self.waves
        ):
            raise TypeError(f"{name}.waves must contain exact process evidence")
        if len(self.waves) != len(self.expected_waves):
            raise ValueError(f"{name} must retain one actual return per expected wave")
        positions: list[int] = []
        for index, (expected, wave) in enumerate(
            zip(self.expected_waves, self.waves, strict=True)
        ):
            if wave.source_subject_root != expected.source_subject_root:
                raise ValueError(f"{name}.waves[{index}] differs from its pre-outcome expectation")
            matches = tuple(
                position
                for position, selected_id in enumerate(self.selected_source_work_ids)
                if selected_id == expected.affecting_work_id
            )
            if len(matches) != 1:
                raise ValueError(f"{name}.expected_waves[{index}] does not join one selected source")
            (selected_position,) = matches
            positions.append(selected_position)
        if positions != sorted(positions) or len(positions) != len(set(positions)):
            raise ValueError(f"{name}.expected_waves must preserve selected source-run order")
        _require_root(self.initial_state_root, f"{name}.initial_state_root")
        _require_root(self.final_state_root, f"{name}.final_state_root")
        _require_int(self.initial_revision, f"{name}.initial_revision")
        _require_int(self.final_revision, f"{name}.final_revision")
        object.__setattr__(
            self,
            "source_run_root",
            _identity_hash(
                {
                    "schema": "timeline.checked_history_composition_source_run.v1",
                    "selected_source_work_ids": list(self.selected_source_work_ids),
                    "source_subject_roots": [
                        wave.source_subject_root for wave in self.expected_waves
                    ],
                }
            ),
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineHistoryCompositionOrdinaryInterval:
    """Owned ordinary operation interval between observed process checkpoints."""

    before_source_subject_root: str | None
    after_source_subject_root: str | None
    before_state_root: str
    after_state_root: str
    before_revision: int
    after_revision: int
    operation_occurrence_roots: tuple[str, ...]
    temporal_event_occurrence_roots: tuple[str, ...]
    migration_event_occurrence_roots: tuple[str, ...]
    interval_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue, str], str] = _require_sha256_root,
        _require_int: Callable[[JsonValue, str], int] = _require_non_negative_int,
        _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
    ) -> None:
        name = "TimelineHistoryCompositionOrdinaryInterval"
        for field_name, root in (
            ("before_source_subject_root", self.before_source_subject_root),
            ("after_source_subject_root", self.after_source_subject_root),
        ):
            if root is not None:
                _require_root(root, f"{name}.{field_name}")
        # Both subjects may be null only for the sole zero-wave influence
        # interval (no checked wave boundaries). Non-empty wave compositions
        # still require at least one subject join via ExpectedPopulation.
        _require_root(self.before_state_root, f"{name}.before_state_root")
        _require_root(self.after_state_root, f"{name}.after_state_root")
        _require_int(self.before_revision, f"{name}.before_revision")
        _require_int(self.after_revision, f"{name}.after_revision")
        for field_name, roots in (
            ("operation_occurrence_roots", self.operation_occurrence_roots),
            ("temporal_event_occurrence_roots", self.temporal_event_occurrence_roots),
            ("migration_event_occurrence_roots", self.migration_event_occurrence_roots),
        ):
            if type(roots) is not tuple:
                raise TypeError(f"{name}.{field_name} must be an exact tuple")
            for index, root in enumerate(roots):
                _require_root(root, f"{name}.{field_name}[{index}]")
            if len(roots) != len(set(roots)):
                raise ValueError(
                    f"{name}.{field_name} must preserve unique occurrences"
                )
        if (
            not self.operation_occurrence_roots
            and not self.temporal_event_occurrence_roots
            and not self.migration_event_occurrence_roots
            and (
                self.before_state_root != self.after_state_root
                or self.before_revision != self.after_revision
            )
        ):
            raise ValueError(f"{name} cannot change state without an ordinary input occurrence")
        object.__setattr__(
            self,
            "interval_root",
            _identity_hash(
                {
                    "schema": "timeline.history_composition_ordinary_interval.v1",
                    "before_source_subject_root": self.before_source_subject_root,
                    "after_source_subject_root": self.after_source_subject_root,
                    "before_state_root": self.before_state_root,
                    "after_state_root": self.after_state_root,
                    "before_revision": self.before_revision,
                    "after_revision": self.after_revision,
                    "operation_occurrence_roots": list(self.operation_occurrence_roots),
                    "temporal_event_occurrence_roots": list(self.temporal_event_occurrence_roots),
                    "migration_event_occurrence_roots": list(self.migration_event_occurrence_roots),
                }
            ),
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineCheckedHistorySiblingSourceNegative:
    """One source-compilation negative beside exactly one checked wave.

    The negative emits zero positive versions and retains its exact influence.
    It is not a checked wave and does not mint checked origin.
    """

    source_work_id: str
    source_slot_order: int
    account: TimelineCheckedTransitionHistoryInputAccount

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(self) -> None:
        name = "TimelineCheckedHistorySiblingSourceNegative"
        if type(self.source_work_id) is not str or not self.source_work_id:
            raise ValueError(f"{name}.source_work_id must be non-empty text")
        if type(self.source_slot_order) is not int or self.source_slot_order < 0:
            raise ValueError(f"{name}.source_slot_order must be a non-negative int")
        account = self.account
        if type(account) is not TimelineCheckedTransitionHistoryInputAccount:
            raise TypeError(f"{name}.account must be an exact history input account")
        if account.affecting_work_id != self.source_work_id:
            raise ValueError(f"{name}.account must join its source work")
        if account.committed_version_terminal_count != 0:
            raise ValueError(f"{name} emits zero positive versions")
        if account.influence_count < 1:
            raise ValueError(f"{name} requires positive retained unresolved influence")
        if account.source_account_roots is not None:
            raise ValueError(f"{name} refuses checked-stage source account roots")
        if account.source_compilation_provenance is None:
            raise ValueError(f"{name} requires source-compilation provenance")
        terminals = (*account.member_terminals, *account.account_residual_terminals)
        if not terminals or any(
            type(terminal) is not TimelineRequiredEffectUnresolvedInput
            or terminal.source_terminal_kind
            is not TimelineHistoryInputSourceTerminalKind.SOURCE_COMPILATION_UNIT_UNRESOLVED
            for terminal in terminals
        ):
            raise ValueError(
                f"{name} retains only source-compilation unresolved terminals"
            )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineCheckedHistoryCompositionExpectedPopulation:
    """Independently retained source denominator and actual base anchor."""

    affected_work_id: str
    source_run_root: str
    compiler_input_account_root: str
    base_value_root: str
    base_snapshot_root: str
    base_revision: int
    final_snapshot_root: str
    final_revision: int
    waves: tuple[TimelineHistoryCompositionExpectedWave, ...]
    ordinary_intervals: tuple[TimelineHistoryCompositionOrdinaryInterval, ...]
    retained_unresolved_influence_account: (
        TimelineCheckedTransitionHistoryInputAccount | None
    ) = None
    sibling_source_negative: TimelineCheckedHistorySiblingSourceNegative | None = None
    selected_source_subject_root: str = field(init=False)
    expected_population_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(
        self,
        _require_text: Callable[..., str] = _require_text,
        _require_root: Callable[[JsonValue, str], str] = _require_sha256_root,
        _require_int: Callable[[JsonValue, str], int] = _require_non_negative_int,
        _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
    ) -> None:
        name = "TimelineCheckedHistoryCompositionExpectedPopulation"
        _require_text(self.affected_work_id, f"{name}.affected_work_id")
        for field_name, root in (
            ("source_run_root", self.source_run_root),
            ("compiler_input_account_root", self.compiler_input_account_root),
            ("base_value_root", self.base_value_root),
            ("base_snapshot_root", self.base_snapshot_root),
            ("final_snapshot_root", self.final_snapshot_root),
        ):
            _require_root(root, f"{name}.{field_name}")
        _require_int(self.base_revision, f"{name}.base_revision")
        _require_int(self.final_revision, f"{name}.final_revision")
        if type(self.waves) is not tuple:
            raise TypeError(f"{name}.waves must be an exact tuple")
        if not all(type(wave) is TimelineHistoryCompositionExpectedWave for wave in self.waves):
            raise TypeError(f"{name}.waves must contain exact expected waves")
        if type(self.ordinary_intervals) is not tuple or not all(
            type(interval) is TimelineHistoryCompositionOrdinaryInterval
            for interval in self.ordinary_intervals
        ):
            raise TypeError(f"{name}.ordinary_intervals must be an exact tuple")
        retained_account = self.retained_unresolved_influence_account
        sibling = self.sibling_source_negative
        if retained_account is not None and sibling is not None:
            raise ValueError(
                f"{name} cannot join zero-wave retained influence and a "
                "sibling source-negative"
            )
        zero_wave_influence = retained_account is not None
        if sibling is not None:
            if type(sibling) is not TimelineCheckedHistorySiblingSourceNegative:
                raise TypeError(f"{name}.sibling_source_negative must be exact")
            if len(self.waves) != 1:
                raise ValueError(
                    f"{name} single-wave sibling source-negative requires exactly one wave"
                )
            if len(self.ordinary_intervals) != len(self.waves) + 1:
                raise ValueError(
                    f"{name}.ordinary_intervals must include prefix, every inter-wave bridge, and suffix"
                )
            if sibling.account.affected_work_id != self.affected_work_id:
                raise ValueError(
                    f"{name}.sibling_source_negative must join the affected work"
                )
        elif zero_wave_influence:
            if type(retained_account) is not TimelineCheckedTransitionHistoryInputAccount:
                raise TypeError(
                    f"{name}.retained_unresolved_influence_account must be exact"
                )
            if self.waves:
                raise ValueError(
                    f"{name} zero-wave retained influence refuses nonempty waves"
                )
            if len(self.ordinary_intervals) != 1:
                raise ValueError(
                    f"{name} zero-wave retained influence requires exactly one ordinary interval"
                )
            if retained_account.affected_work_id != self.affected_work_id:
                raise ValueError(
                    f"{name}.retained_unresolved_influence_account must join the affected work"
                )
            if retained_account.influence_count < 1:
                raise ValueError(
                    f"{name} zero-wave retained influence requires positive unresolved influence"
                )
            if (
                retained_account.source_account_roots is None
                and retained_account.source_compilation_provenance is None
            ):
                raise ValueError(
                    f"{name} zero-wave retained influence requires source-account or "
                    "compilation provenance custody"
                )
        else:
            if not self.waves:
                raise ValueError(f"{name}.waves requires at least one exact wave")
            if len(self.ordinary_intervals) != len(self.waves) + 1:
                raise ValueError(
                    f"{name}.ordinary_intervals must include prefix, every inter-wave bridge, and suffix"
                )
        if any(wave.affected_work_id != self.affected_work_id for wave in self.waves):
            raise ValueError(f"{name}.waves must join the affected work")
        subjects = tuple(wave.source_subject_root for wave in self.waves)
        if len(subjects) != len(set(subjects)):
            raise ValueError(f"{name}.waves contains a duplicate source subject")
        for index, interval in enumerate(self.ordinary_intervals):
            expected_before = subjects[index - 1] if index > 0 else None
            expected_after = subjects[index] if index < len(subjects) else None
            if (
                interval.before_source_subject_root != expected_before
                or interval.after_source_subject_root != expected_after
            ):
                raise ValueError(
                    f"{name}.ordinary_intervals[{index}] must be the exact prefix, between, or suffix bridge"
                )
            if (
                zero_wave_influence
                and (
                    interval.before_source_subject_root is not None
                    or interval.after_source_subject_root is not None
                )
            ):
                raise ValueError(
                    f"{name}.ordinary_intervals[{index}] zero-wave span cannot name a checked wave subject"
                )
        object.__setattr__(
            self,
            "selected_source_subject_root",
            _identity_hash(
                {
                    "schema": "timeline.history_composition_selected_source_population.v1",
                    "affected_work_id": self.affected_work_id,
                    "source_run_root": self.source_run_root,
                    "source_subject_roots": list(subjects),
                }
            ),
        )
        population_preimage: dict[str, JsonValue] = {
            "schema": "timeline.checked_history_composition_expected_population.v1",
            "affected_work_id": self.affected_work_id,
            "source_run_root": self.source_run_root,
            "compiler_input_account_root": self.compiler_input_account_root,
            "base_value_root": self.base_value_root,
            "base_snapshot_root": self.base_snapshot_root,
            "base_revision": self.base_revision,
            "final_snapshot_root": self.final_snapshot_root,
            "final_revision": self.final_revision,
            "selected_source_subject_root": self.selected_source_subject_root,
            "source_subject_roots": list(subjects),
            "ordinary_interval_roots": [
                interval.interval_root for interval in self.ordinary_intervals
            ],
        }
        if zero_wave_influence:
            if retained_account is None:
                raise TypeError(
                    "zero-wave influence composition requires retained influence account"
                )
            population_preimage["influence_account_root"] = (
                retained_account.influence_account.influence_account_root
            )
        if sibling is not None:
            population_preimage["sibling_source_work_id"] = sibling.source_work_id
            population_preimage["sibling_source_slot_order"] = sibling.source_slot_order
            population_preimage["sibling_influence_account_root"] = (
                sibling.account.influence_account.influence_account_root
            )
            population_preimage["sibling_history_input_account_root"] = (
                sibling.account.history_input_account_root
            )
        object.__setattr__(
            self,
            "expected_population_root",
            _identity_hash(population_preimage),
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineCheckedHistoryComposition:
    """Intact checked waves plus their retained process and ordinary intervals."""

    expected_population: TimelineCheckedHistoryCompositionExpectedPopulation
    waves: tuple[TimelineHistoryCompositionWaveEvidence, ...]
    ordinary_intervals: tuple[TimelineHistoryCompositionOrdinaryInterval, ...]
    parent_receiving_input: "TimelineParentCompositionReceivingInput | None" = None  # pep649-forward-ref: same-module class defined later
    retained_unresolved_influence_account: (
        TimelineCheckedTransitionHistoryInputAccount | None
    ) = None
    sibling_source_negative: TimelineCheckedHistorySiblingSourceNegative | None = None
    composition_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(
        self,
        _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
    ) -> None:
        if type(self.expected_population) is not TimelineCheckedHistoryCompositionExpectedPopulation:
            raise TypeError("composition requires exact independently retained expectations")
        if type(self.waves) is not tuple or not all(
            type(wave) is TimelineHistoryCompositionWaveEvidence for wave in self.waves
        ):
            raise TypeError("composition.waves must be an exact tuple of wave evidence")
        if type(self.ordinary_intervals) is not tuple or not all(
            type(interval) is TimelineHistoryCompositionOrdinaryInterval
            for interval in self.ordinary_intervals
        ):
            raise TypeError("composition.ordinary_intervals must be an exact tuple")
        retained_account = self.retained_unresolved_influence_account
        expected_retained = self.expected_population.retained_unresolved_influence_account
        sibling = self.sibling_source_negative
        expected_sibling = self.expected_population.sibling_source_negative
        if retained_account is not None and sibling is not None:
            raise ValueError(
                "composition cannot join zero-wave retained influence and a "
                "sibling source-negative"
            )
        if (retained_account is None) != (expected_retained is None):
            raise ValueError(
                "composition retained unresolved influence must join its expected population"
            )
        if (sibling is None) != (expected_sibling is None):
            raise ValueError(
                "composition sibling source-negative must join its expected population"
            )
        if sibling is not None:
            if type(sibling) is not TimelineCheckedHistorySiblingSourceNegative:
                raise TypeError("composition.sibling_source_negative must be exact")
            if sibling is not expected_sibling:
                raise ValueError(
                    "composition sibling source-negative differs from expected population"
                )
            if len(self.waves) != 1 or len(self.expected_population.waves) != 1:
                raise ValueError(
                    "single-wave sibling source-negative composition requires "
                    "exactly one checked wave"
                )
            if self.ordinary_intervals != self.expected_population.ordinary_intervals:
                raise ValueError(
                    "single-wave sibling source-negative ordinary intervals differ "
                    "from expected population"
                )
        if retained_account is not None:
            if type(retained_account) is not TimelineCheckedTransitionHistoryInputAccount:
                raise TypeError(
                    "composition.retained_unresolved_influence_account must be exact"
                )
            if retained_account is not expected_retained:
                raise ValueError(
                    "composition retained unresolved influence differs from expected population"
                )
            if self.waves or self.expected_population.waves:
                raise ValueError(
                    "zero-wave retained influence composition refuses nonempty waves"
                )
            if self.ordinary_intervals != self.expected_population.ordinary_intervals:
                raise ValueError(
                    "zero-wave composition ordinary intervals differ from expected population"
                )
        elif self.waves != self.expected_population.waves:
            # Non-zero-wave compositions still join wave evidence separately via
            # expected_population.waves (expectations) vs self.waves (returns).
            pass
        if self.parent_receiving_input is not None:
            if type(self.parent_receiving_input) is not TimelineParentCompositionReceivingInput:
                raise TypeError("composition parent subject must be exact Core-neutral custody")
            checked_terminals = tuple(
                terminal
                for terminal in self.parent_receiving_input.source_terminals
                if terminal.checked_wave_evidence is not None
            )
            if tuple(
                terminal.expected_source_wave for terminal in checked_terminals
            ) != self.expected_population.waves or tuple(
                terminal.checked_wave_evidence for terminal in checked_terminals
            ) != self.waves:
                raise ValueError(
                    "parent-bound composition waves differ from its actual checked source terminals"
                )
            if retained_account is not None:
                history_accounts = tuple(
                    terminal.source_compilation_history_account
                    for terminal in self.parent_receiving_input.source_terminals
                    if terminal.source_compilation_history_account is not None
                )
                if len(history_accounts) != 1 or history_accounts[0] is not retained_account:
                    raise ValueError(
                        "zero-wave parent composition retained influence must be the "
                        "exact sole source-compilation history account"
                    )
            if sibling is not None:
                slot_matches = tuple(
                    terminal
                    for terminal in self.parent_receiving_input.source_terminals
                    if (
                        terminal.source_work_id == sibling.source_work_id
                        and terminal.order_index == sibling.source_slot_order
                        and terminal.checked_wave_evidence is None
                        and terminal.source_compilation_history_account is sibling.account
                    )
                )
                if len(slot_matches) != 1:
                    raise ValueError(
                        "parent-bound sibling source-negative does not join its "
                        "exact source slot"
                    )
            if self.parent_receiving_input.prepared_input_relation is None:
                raise ValueError(
                    "parent-bound composition requires the exact prepared input relation"
                )
        composition_preimage: dict[str, JsonValue] = {
            "schema": "timeline.checked_history_composition.internal.v1",
            "expected_population_root": self.expected_population.expected_population_root,
            "wave_execution_roots": [
                wave.execution_evidence_root for wave in self.waves
            ],
            "ordinary_interval_roots": [
                interval.interval_root for interval in self.ordinary_intervals
            ],
        }
        if retained_account is not None:
            composition_preimage["influence_account_root"] = (
                retained_account.influence_account.influence_account_root
            )
        if sibling is not None:
            composition_preimage["sibling_source_work_id"] = sibling.source_work_id
            composition_preimage["sibling_source_slot_order"] = sibling.source_slot_order
            composition_preimage["sibling_influence_account_root"] = (
                sibling.account.influence_account.influence_account_root
            )
            composition_preimage["sibling_history_input_account_root"] = (
                sibling.account.history_input_account_root
            )
        object.__setattr__(
            self,
            "composition_root",
            _identity_hash(composition_preimage),
        )


class TimelineCheckedHistoryCompositionDisagreementCode(Enum):
    """Closed refusal species for a malformed or unsupported composition."""

    POPULATION = "population"
    WAVE = "wave"
    MEMBER = "member"
    PRESTATE = "prestate"
    REVISION = "revision"
    CONSUMER = "consumer"
    DEPENDENCY = "dependency"
    ORDINARY_INTERVAL = "ordinary_interval"
    COMPILER_INPUT = "compiler_input"


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineCheckedHistoryCompositionAgreement:
    """Non-authorizing check result bound to one exact composition root."""

    composition_root: str
    checked_wave_count: int
    checked_terminal_count: int
    checked_committed_count: int
    checked_influence_count: int
    agreement_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue, str], str] = _require_sha256_root,
        _require_int: Callable[[JsonValue, str], int] = _require_non_negative_int,
        _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
    ) -> None:
        _require_root(self.composition_root, "composition agreement root")
        for name, value in (
            ("checked_wave_count", self.checked_wave_count),
            ("checked_terminal_count", self.checked_terminal_count),
            ("checked_committed_count", self.checked_committed_count),
            ("checked_influence_count", self.checked_influence_count),
        ):
            _require_int(value, f"composition agreement.{name}")
        object.__setattr__(
            self,
            "agreement_root",
            _identity_hash(
                {
                    "schema": "timeline.checked_history_composition_agreement.v1",
                    "composition_root": self.composition_root,
                    "checked_wave_count": self.checked_wave_count,
                    "checked_terminal_count": self.checked_terminal_count,
                    "checked_committed_count": self.checked_committed_count,
                    "checked_influence_count": self.checked_influence_count,
                }
            ),
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineCheckedHistoryCompositionDisagreement:
    """Typed refusal which leaves every submitted wave and bridge available."""

    code: TimelineCheckedHistoryCompositionDisagreementCode
    path: str
    detail: str
    composition_root: str
    composition: TimelineCheckedHistoryComposition
    supplied_expected_population: (
        TimelineCheckedHistoryCompositionExpectedPopulation | None
    )

    def __post_init__(self) -> None:
        if type(self.code) is not TimelineCheckedHistoryCompositionDisagreementCode:
            raise TypeError("composition disagreement requires its exact refusal code")
        if type(self.composition) is not TimelineCheckedHistoryComposition:
            raise TypeError("composition disagreement requires its exact submitted body")
        if self.supplied_expected_population is not None and type(
            self.supplied_expected_population
        ) is not TimelineCheckedHistoryCompositionExpectedPopulation:
            raise TypeError("composition disagreement requires an exact optional expectation")
        if self.composition_root != self.composition.composition_root:
            raise ValueError("composition disagreement names a different submitted body")



@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineOrdinaryHistoryCompositionExpectedRetainedAccount:
    """One independently retained source-bound history account expectation."""

    source_work_id: str
    source_subject_root: str
    history_input_account_root: str
    influence_account_root: str
    influence_count: int

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(
        self,
        _require_text: Callable[..., str] = _require_text,
        _require_root: Callable[[JsonValue, str], str] = _require_sha256_root,
        _require_int: Callable[[JsonValue, str], int] = _require_non_negative_int,
    ) -> None:
        name = "TimelineOrdinaryHistoryCompositionExpectedRetainedAccount"
        _require_text(self.source_work_id, f"{name}.source_work_id")
        _require_root(self.source_subject_root, f"{name}.source_subject_root")
        _require_root(self.history_input_account_root, f"{name}.history_input_account_root")
        _require_root(self.influence_account_root, f"{name}.influence_account_root")
        _require_int(self.influence_count, f"{name}.influence_count")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineOrdinaryHistoryCompositionExpectedPopulation:
    """Independently retained multi-source ordinary denominator."""

    affected_work_id: str
    selected_source_work_ids: tuple[str, ...]
    selected_source_subject_roots: tuple[str, ...]
    source_run_root: str
    compiler_input_account_root: str
    base_value_root: str
    base_snapshot_root: str
    base_revision: int
    final_snapshot_root: str
    final_revision: int
    ordinary_intervals: tuple[TimelineHistoryCompositionOrdinaryInterval, ...]
    retained_accounts: tuple[TimelineOrdinaryHistoryCompositionExpectedRetainedAccount, ...]
    influence_only_unresolved_source_subject_root: str | None = None
    selected_source_subject_root: str = field(init=False)
    expected_population_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(
        self,
        _require_text: Callable[..., str] = _require_text,
        _require_root: Callable[[JsonValue, str], str] = _require_sha256_root,
        _require_int: Callable[[JsonValue, str], int] = _require_non_negative_int,
        _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
    ) -> None:
        name = "TimelineOrdinaryHistoryCompositionExpectedPopulation"
        _require_text(self.affected_work_id, f"{name}.affected_work_id")
        if type(self.selected_source_work_ids) is not tuple or len(self.selected_source_work_ids) < 2:
            raise ValueError(f"{name} requires at least two selected sources")
        for index, work_id in enumerate(self.selected_source_work_ids):
            _require_text(work_id, f"{name}.selected_source_work_ids[{index}]")
        if len(self.selected_source_work_ids) != len(set(self.selected_source_work_ids)):
            raise ValueError(f"{name}.selected_source_work_ids must be unique")
        if (
            type(self.selected_source_subject_roots) is not tuple
            or len(self.selected_source_subject_roots)
            != len(self.selected_source_work_ids)
        ):
            raise ValueError(
                f"{name}.selected_source_subject_roots must join every selected source"
            )
        for index, subject in enumerate(self.selected_source_subject_roots):
            _require_root(subject, f"{name}.selected_source_subject_roots[{index}]")
        if len(self.selected_source_subject_roots) != len(
            set(self.selected_source_subject_roots)
        ):
            raise ValueError(f"{name}.selected_source_subject_roots must be unique")
        expected_source_run_root = _timeline_ordinary_history_source_run_root(
            selected_source_work_ids=self.selected_source_work_ids,
            selected_source_subject_roots=self.selected_source_subject_roots,
        )
        if self.source_run_root != expected_source_run_root:
            raise ValueError(
                f"{name}.source_run_root does not reconstruct from selected source custody"
            )
        for field_name, root in (
            ("source_run_root", self.source_run_root),
            ("compiler_input_account_root", self.compiler_input_account_root),
            ("base_value_root", self.base_value_root),
            ("base_snapshot_root", self.base_snapshot_root),
            ("final_snapshot_root", self.final_snapshot_root),
        ):
            _require_root(root, f"{name}.{field_name}")
        _require_int(self.base_revision, f"{name}.base_revision")
        _require_int(self.final_revision, f"{name}.final_revision")
        if type(self.ordinary_intervals) is not tuple or not all(
            type(interval) is TimelineHistoryCompositionOrdinaryInterval
            for interval in self.ordinary_intervals
        ):
            raise TypeError(f"{name}.ordinary_intervals must be an exact tuple")
        if len(self.ordinary_intervals) != len(self.selected_source_work_ids) + 1:
            raise ValueError(f"{name}.ordinary_intervals must include prefix, between, and suffix bridges")
        if type(self.retained_accounts) is not tuple or len(self.retained_accounts) < 2:
            raise ValueError(f"{name}.retained_accounts requires at least two exact rows")
        if not all(
            type(row) is TimelineOrdinaryHistoryCompositionExpectedRetainedAccount
            for row in self.retained_accounts
        ):
            raise TypeError(f"{name}.retained_accounts must contain exact rows")
        if len(self.retained_accounts) > len(self.selected_source_work_ids):
            raise ValueError(
                f"{name}.retained_accounts cannot exceed the selected source denominator"
            )
        selected_index = {
            work_id: index for index, work_id in enumerate(self.selected_source_work_ids)
        }
        retained_subjects: list[str] = []
        previous_selected_index = -1
        for row_index, row in enumerate(self.retained_accounts):
            source_index = selected_index.get(row.source_work_id)
            if source_index is None:
                raise ValueError(
                    f"{name}.retained_accounts[{row_index}] names a source outside "
                    "the selected population"
                )
            if source_index <= previous_selected_index:
                raise ValueError(
                    f"{name}.retained_accounts must preserve selected-source order"
                )
            previous_selected_index = source_index
            expected_subject = self.selected_source_subject_roots[source_index]
            if row.source_subject_root != expected_subject:
                raise ValueError(
                    f"{name}.retained_accounts[{row_index}] source subject "
                    "differs from the selected-source relation"
                )
            retained_subjects.append(row.source_subject_root)
        if len(retained_subjects) != len(set(retained_subjects)):
            raise ValueError(f"{name}.retained_accounts contains duplicate source subjects")
        subjects = self.selected_source_subject_roots
        for index, interval in enumerate(self.ordinary_intervals):
            expected_before = subjects[index - 1] if index > 0 else None
            expected_after = subjects[index] if index < len(subjects) else None
            if (
                interval.before_source_subject_root != expected_before
                or interval.after_source_subject_root != expected_after
            ):
                raise ValueError(
                    f"{name}.ordinary_intervals[{index}] must be the exact prefix, between, or suffix bridge"
                )
        if self.influence_only_unresolved_source_subject_root is not None:
            _require_root(
                self.influence_only_unresolved_source_subject_root,
                f"{name}.influence_only_unresolved_source_subject_root",
            )
            if (
                self.influence_only_unresolved_source_subject_root not in subjects
            ):
                raise ValueError(
                    f"{name}.influence_only_unresolved_source_subject_root must join "
                    "the selected source population"
                )
        object.__setattr__(
            self,
            "selected_source_subject_root",
            _identity_hash(
                {
                    "schema": "timeline.history_composition_selected_source_population.v1",
                    "affected_work_id": self.affected_work_id,
                    "source_run_root": self.source_run_root,
                    "source_subject_roots": list(subjects),
                }
            ),
        )
        population_preimage: dict[str, JsonValue] = {
            "schema": "timeline.ordinary_history_composition_expected_population.v1",
            "affected_work_id": self.affected_work_id,
            "source_run_root": self.source_run_root,
            "compiler_input_account_root": self.compiler_input_account_root,
            "base_value_root": self.base_value_root,
            "base_snapshot_root": self.base_snapshot_root,
            "base_revision": self.base_revision,
            "final_snapshot_root": self.final_snapshot_root,
            "final_revision": self.final_revision,
            "selected_source_subject_root": self.selected_source_subject_root,
            "selected_source_work_ids": list(self.selected_source_work_ids),
            "selected_source_subject_roots": list(self.selected_source_subject_roots),
            "ordinary_interval_roots": [
                interval.interval_root for interval in self.ordinary_intervals
            ],
            "retained_account_roots": [
                row.history_input_account_root for row in self.retained_accounts
            ],
            "influence_only_unresolved_source_subject_root": (
                self.influence_only_unresolved_source_subject_root
            ),
        }
        object.__setattr__(
            self,
            "expected_population_root",
            _identity_hash(population_preimage),
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineOrdinaryHistoryCompositionRetainedSourceAccount:
    """One returned source-bound history account in an ordinary composition."""

    source_work_id: str
    source_subject_root: str
    account: TimelineCheckedTransitionHistoryInputAccount

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(
        self,
        _require_text: Callable[..., str] = _require_text,
        _require_root: Callable[[JsonValue, str], str] = _require_sha256_root,
    ) -> None:
        name = "TimelineOrdinaryHistoryCompositionRetainedSourceAccount"
        _require_text(self.source_work_id, f"{name}.source_work_id")
        _require_root(self.source_subject_root, f"{name}.source_subject_root")
        if type(self.account) is not TimelineCheckedTransitionHistoryInputAccount:
            raise TypeError(f"{name}.account must be exact")
        if self.account.affecting_work_id != self.source_work_id:
            raise ValueError(f"{name}.account must join its source work id")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineOrdinaryHistoryComposition:
    """Multi-source ordinary history without checked waves."""

    expected_population: TimelineOrdinaryHistoryCompositionExpectedPopulation
    ordinary_intervals: tuple[TimelineHistoryCompositionOrdinaryInterval, ...]
    retained_source_accounts: tuple[TimelineOrdinaryHistoryCompositionRetainedSourceAccount, ...]
    parent_receiving_input: "TimelineParentCompositionReceivingInput | None" = None  # pep649-forward-ref: same-module class defined later
    composition_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(
        self,
        _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
    ) -> None:
        if type(self.expected_population) is not TimelineOrdinaryHistoryCompositionExpectedPopulation:
            raise TypeError("ordinary composition requires exact independently retained expectations")
        if self.ordinary_intervals != self.expected_population.ordinary_intervals:
            raise ValueError("ordinary composition intervals differ from expected population")
        if type(self.retained_source_accounts) is not tuple or len(
            self.retained_source_accounts
        ) < 2:
            raise ValueError("ordinary composition requires at least two retained source accounts")
        if not all(
            type(row) is TimelineOrdinaryHistoryCompositionRetainedSourceAccount
            for row in self.retained_source_accounts
        ):
            raise TypeError("ordinary composition retained_source_accounts must be exact")
        if len(self.retained_source_accounts) != len(
            self.expected_population.retained_accounts
        ):
            raise ValueError(
                "ordinary composition retained account population differs from expectation"
            )
        for index, (row, expected) in enumerate(
            zip(
                self.retained_source_accounts,
                self.expected_population.retained_accounts,
                strict=True,
            )
        ):
            if row.source_work_id != expected.source_work_id:
                raise ValueError(
                    f"ordinary composition retained_source_accounts[{index}] "
                    "order differs from expected population"
                )
            if (
                row.source_subject_root != expected.source_subject_root
                or row.account.history_input_account_root
                != expected.history_input_account_root
                or row.account.influence_account.influence_account_root
                != expected.influence_account_root
                or row.account.influence_count != expected.influence_count
            ):
                raise ValueError(
                    f"ordinary composition retained_source_accounts[{index}] "
                    "differs from expectation"
                )
        if self.parent_receiving_input is not None:
            if type(self.parent_receiving_input) is not TimelineParentCompositionReceivingInput:
                raise TypeError("ordinary composition parent subject must be exact")
            if any(
                terminal.checked_wave_evidence is not None
                or terminal.expected_source_wave is not None
                for terminal in self.parent_receiving_input.source_terminals
            ):
                raise ValueError("ordinary composition refuses checked-wave terminals")
        object.__setattr__(
            self,
            "composition_root",
            _identity_hash(
                {
                    "schema": "timeline.ordinary_history_composition.internal.v1",
                    "expected_population_root": self.expected_population.expected_population_root,
                    "ordinary_interval_roots": [
                        interval.interval_root for interval in self.ordinary_intervals
                    ],
                    "retained_account_roots": [
                        row.account.history_input_account_root
                        for row in self.retained_source_accounts
                    ],
                }
            ),
        )


class TimelineOrdinaryHistoryCompositionDisagreementCode(Enum):
    """Closed refusal species for malformed ordinary composition."""

    POPULATION = "population"
    ACCOUNT = "account"
    INFLUENCE = "influence"
    ORDINARY_INTERVAL = "ordinary_interval"
    COMPILER_INPUT = "compiler_input"
    UNRESOLVED = "unresolved"
    ORIGINAL_CUSTODY = "original_custody"


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineOrdinaryHistoryOriginalSourceCustody:
    """Original custody of one selected source slot, fixed before any candidate.

    The slot's position in the owning custody is its sequence evidence; the
    carrier has no order field and no account-derived identity.
    """

    source_work_id: str
    source_parent_id: str
    effective_date: str
    edge_kind: str
    checked_source_formula_requested: bool
    terminal_kind: str
    source_formula_request_present: bool
    input_state_root: str
    input_revision: int
    returned_state_root: str | None
    returned_revision: int | None
    process_before_apply_revision: int | None
    process_attempted_revision: int | None
    process_returned_revision: int | None
    rollback_present: bool
    forwarded_operation_count: int
    forwarded_temporal_event_count: int
    forwarded_migration_event_count: int
    influence_only_unresolved_proven: bool
    history_account: TimelineCheckedTransitionHistoryInputAccount | None
    terminal_root: str

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(
        self,
        _require_text: Callable[..., str] = _require_text,
        _require_root: Callable[[JsonValue, str], str] = _require_sha256_root,
        _require_int: Callable[[JsonValue, str], int] = _require_non_negative_int,
    ) -> None:
        name = "TimelineOrdinaryHistoryOriginalSourceCustody"
        _require_root(self.terminal_root, f"{name}.terminal_root")
        _require_text(self.source_work_id, f"{name}.source_work_id")
        _require_text(self.source_parent_id, f"{name}.source_parent_id")
        _require_text(self.edge_kind, f"{name}.edge_kind")
        _require_text(self.terminal_kind, f"{name}.terminal_kind")
        if type(self.effective_date) is not str:
            raise TypeError(f"{name}.effective_date must be exact text")
        for flag_name, flag in (
            ("checked_source_formula_requested", self.checked_source_formula_requested),
            ("source_formula_request_present", self.source_formula_request_present),
            ("rollback_present", self.rollback_present),
            ("influence_only_unresolved_proven", self.influence_only_unresolved_proven),
        ):
            if type(flag) is not bool:
                raise TypeError(f"{name}.{flag_name} must be an exact bool")
        _require_root(self.input_state_root, f"{name}.input_state_root")
        _require_int(self.input_revision, f"{name}.input_revision")
        if (self.returned_state_root is None) != (self.returned_revision is None):
            raise ValueError(f"{name} returned state and revision must join")
        if self.returned_state_root is not None:
            _require_root(self.returned_state_root, f"{name}.returned_state_root")
        for revision_name, revision in (
            ("returned_revision", self.returned_revision),
            ("process_before_apply_revision", self.process_before_apply_revision),
            ("process_attempted_revision", self.process_attempted_revision),
            ("process_returned_revision", self.process_returned_revision),
        ):
            if revision is not None:
                _require_int(revision, f"{name}.{revision_name}")
        for count_name, count in (
            ("forwarded_operation_count", self.forwarded_operation_count),
            ("forwarded_temporal_event_count", self.forwarded_temporal_event_count),
            ("forwarded_migration_event_count", self.forwarded_migration_event_count),
        ):
            _require_int(count, f"{name}.{count_name}")
        if self.history_account is not None:
            if type(self.history_account) is not TimelineCheckedTransitionHistoryInputAccount:
                raise TypeError(f"{name}.history_account must be exact")
            if self.history_account.affecting_work_id != self.source_work_id:
                raise ValueError(f"{name}.history_account must join its source work id")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineOrdinaryHistoryOriginalFinalizationCustody:
    """Original finalization custody retained beside the selected sources."""

    before_state_root: str
    before_revision: int
    returned_state_root: str
    returned_revision: int
    installed_state_root: str
    installed_revision: int
    raw_parent_return_root: str
    raw_parent_return_revision: int
    replay_mode: str
    normalize_replay_text: bool
    invocation_count: int
    finalization_root: str

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(
        self,
        _require_text: Callable[..., str] = _require_text,
        _require_root: Callable[[JsonValue, str], str] = _require_sha256_root,
        _require_int: Callable[[JsonValue, str], int] = _require_non_negative_int,
    ) -> None:
        name = "TimelineOrdinaryHistoryOriginalFinalizationCustody"
        _require_root(self.finalization_root, f"{name}.finalization_root")
        for root_name, root in (
            ("before_state_root", self.before_state_root),
            ("returned_state_root", self.returned_state_root),
            ("installed_state_root", self.installed_state_root),
            ("raw_parent_return_root", self.raw_parent_return_root),
        ):
            _require_root(root, f"{name}.{root_name}")
        for revision_name, revision in (
            ("before_revision", self.before_revision),
            ("returned_revision", self.returned_revision),
            ("installed_revision", self.installed_revision),
            ("raw_parent_return_revision", self.raw_parent_return_revision),
            ("invocation_count", self.invocation_count),
        ):
            _require_int(revision, f"{name}.{revision_name}")
        _require_text(self.replay_mode, f"{name}.replay_mode")
        if type(self.normalize_replay_text) is not bool:
            raise TypeError(f"{name}.normalize_replay_text must be an exact bool")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineOrdinaryHistoryOriginalCustody:
    """Complete original selected-source and process custody for one parent.

    Built from the original receiving custody (never from a returned
    composition candidate) and frozen into the ordinary output beside, not
    inside, the candidate relation. Selected-sequence order is the tuple
    position of ``source_slots``.
    """

    affected_work_id: str
    initial_state_root: str
    initial_revision: int
    process_pre_state_root: str
    process_pre_revision: int
    source_slots: tuple[TimelineOrdinaryHistoryOriginalSourceCustody, ...]
    finalization: TimelineOrdinaryHistoryOriginalFinalizationCustody
    population_root: str
    prepared_input_root: str | None
    selected_source_work_ids: tuple[str, ...] = field(init=False)
    selected_source_subject_roots: tuple[str, ...] = field(init=False)
    source_run_root: str = field(init=False)
    influence_only_unresolved_source_subject_root: str | None = field(init=False)
    receiving_input_root: str = field(init=False)
    custody_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(
        self,
        _require_text: Callable[..., str] = _require_text,
        _require_root: Callable[[JsonValue, str], str] = _require_sha256_root,
        _require_int: Callable[[JsonValue, str], int] = _require_non_negative_int,
    ) -> None:
        name = "TimelineOrdinaryHistoryOriginalCustody"
        _require_text(self.affected_work_id, f"{name}.affected_work_id")
        _require_root(self.initial_state_root, f"{name}.initial_state_root")
        _require_root(self.process_pre_state_root, f"{name}.process_pre_state_root")
        _require_int(self.initial_revision, f"{name}.initial_revision")
        _require_int(self.process_pre_revision, f"{name}.process_pre_revision")
        _require_root(self.population_root, f"{name}.population_root")
        if self.prepared_input_root is not None:
            _require_root(self.prepared_input_root, f"{name}.prepared_input_root")
        if (
            type(self.source_slots) is not tuple
            or len(self.source_slots) < 2
            or not all(
                type(slot) is TimelineOrdinaryHistoryOriginalSourceCustody
                for slot in self.source_slots
            )
        ):
            raise ValueError(f"{name}.source_slots requires at least two exact slots")
        if type(self.finalization) is not TimelineOrdinaryHistoryOriginalFinalizationCustody:
            raise TypeError(f"{name}.finalization must be exact")
        work_ids = tuple(slot.source_work_id for slot in self.source_slots)
        if len(work_ids) != len(set(work_ids)):
            raise ValueError(f"{name}.source_slots must name unique source works")
        for slot in self.source_slots:
            account = slot.history_account
            if account is not None and account.affected_work_id != self.affected_work_id:
                raise ValueError(f"{name} history account must join the affected work")
        proven = tuple(
            index
            for index, slot in enumerate(self.source_slots)
            if slot.influence_only_unresolved_proven
        )
        if len(proven) > 1:
            raise ValueError(
                f"{name} admits at most one influence-only unresolved source"
            )
        subjects = tuple(
            _timeline_ordinary_history_source_subject_root(
                source_work_id=work_id,
                affected_work_id=self.affected_work_id,
            )
            for work_id in work_ids
        )
        object.__setattr__(self, "selected_source_work_ids", work_ids)
        object.__setattr__(self, "selected_source_subject_roots", subjects)
        object.__setattr__(
            self,
            "source_run_root",
            _timeline_ordinary_history_source_run_root(
                selected_source_work_ids=work_ids,
                selected_source_subject_roots=subjects,
            ),
        )
        object.__setattr__(
            self,
            "influence_only_unresolved_source_subject_root",
            subjects[proven[0]] if proven else None,
        )
        object.__setattr__(
            self,
            "receiving_input_root",
            _ordinary_history_receiving_input_root(
                population_root=self.population_root,
                pre_process_state_root=self.process_pre_state_root,
                pre_process_revision=self.process_pre_revision,
                terminal_roots=tuple(slot.terminal_root for slot in self.source_slots),
                prepared_input_root=self.prepared_input_root,
                finalization_root=self.finalization.finalization_root,
            ),
        )
        object.__setattr__(
            self,
            "custody_root",
            timeline_identity_hash(_ordinary_history_original_custody_preimage(self)),
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineOrdinaryHistoryCompositionAgreement:
    """Non-authorizing ordinary composition check result."""

    composition_root: str
    retained_source_count: int
    retained_account_count: int
    influence_count: int
    agreement_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue, str], str] = _require_sha256_root,
        _require_int: Callable[[JsonValue, str], int] = _require_non_negative_int,
        _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
    ) -> None:
        _require_root(self.composition_root, "ordinary composition agreement root")
        for name, value in (
            ("retained_source_count", self.retained_source_count),
            ("retained_account_count", self.retained_account_count),
            ("influence_count", self.influence_count),
        ):
            _require_int(value, f"ordinary composition agreement.{name}")
        object.__setattr__(
            self,
            "agreement_root",
            _identity_hash(
                {
                    "schema": "timeline.ordinary_history_composition_agreement.v1",
                    "composition_root": self.composition_root,
                    "retained_source_count": self.retained_source_count,
                    "retained_account_count": self.retained_account_count,
                    "influence_count": self.influence_count,
                }
            ),
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineOrdinaryHistoryCompositionDisagreement:
    """Typed ordinary composition refusal."""

    code: TimelineOrdinaryHistoryCompositionDisagreementCode
    path: str
    detail: str
    composition_root: str
    composition: TimelineOrdinaryHistoryComposition
    supplied_expected_population: TimelineOrdinaryHistoryCompositionExpectedPopulation | None

    def __post_init__(self) -> None:
        if type(self.code) is not TimelineOrdinaryHistoryCompositionDisagreementCode:
            raise TypeError("ordinary composition disagreement requires exact code")
        if type(self.composition) is not TimelineOrdinaryHistoryComposition:
            raise TypeError("ordinary composition disagreement requires exact body")
        if self.supplied_expected_population is not None and type(
            self.supplied_expected_population
        ) is not TimelineOrdinaryHistoryCompositionExpectedPopulation:
            raise TypeError("ordinary composition disagreement requires exact optional expectation")
        if self.composition_root != self.composition.composition_root:
            raise ValueError("ordinary composition disagreement names a different body")


TimelineOrdinaryHistoryCompositionCheckResult = (
    TimelineOrdinaryHistoryCompositionAgreement
    | TimelineOrdinaryHistoryCompositionDisagreement
)



class TimelineParentCompositionRefusalCode(Enum):
    """Reasons a private parent receiving candidate must remain unqualified."""

    SOURCE_POPULATION_CARDINALITY = "parent_source_population_cardinality"
    SOURCE_POPULATION_ORDER = "parent_source_population_order"
    SOURCE_TERMINAL = "parent_source_terminal"
    PROCESS_JOIN = "parent_source_process_join"
    COMPILER_BASE = "parent_compiler_base"
    REPLAY_PROFILE = "parent_replay_profile"
    COMPOSITION_UNREPRESENTABLE = "parent_composition_unrepresentable"
    ORDINARY_PROOF_ABSENT = "parent_ordinary_proof_absent"
    COMPILER_INPUT_MEMBERSHIP = "parent_compiler_input_membership"
    COMPILER_INPUT_PREPARATION = "parent_compiler_input_preparation"
    COMPILER_CONTEXT = "parent_compiler_context"
    FINALIZATION_BODY_LOSS = "parent_finalization_body_loss"
    FINALIZATION_INSTALLATION = "parent_finalization_installation"
    OUTPUT_BINDING = "parent_output_binding"
    CHECKED_COMPOSITION = "parent_checked_composition_missing_or_foreign"


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineParentCompositionSourceSlot:
    """One exact selected source subject, with order stored separately."""

    source_work_id: str
    order_index: int
    source_parent_id: str
    effective_date: str
    edge_kind: str
    checked_source_formula_requested: bool

    def __post_init__(self) -> None:
        for name, value in (
            ("source_work_id", self.source_work_id),
            ("source_parent_id", self.source_parent_id),
            ("edge_kind", self.edge_kind),
        ):
            if type(value) is not str or not value:
                raise ValueError(f"parent source slot {name} must be non-empty text")
        if type(self.order_index) is not int or self.order_index < 0:
            raise ValueError("parent source slot order index must be non-negative")
        if type(self.effective_date) is not str:
            raise TypeError("parent source slot effective date must be exact text")
        if type(self.checked_source_formula_requested) is not bool:
            raise TypeError("parent source request marker must be exact bool")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineParentSelectionResidual:
    """Neutral copy of one retained source-selection residual."""

    source_work_id: str
    rule_id: str
    blocking: bool

    def __post_init__(self) -> None:
        if type(self.source_work_id) is not str or not self.source_work_id:
            raise ValueError("parent selection residual requires its source id")
        if type(self.rule_id) is not str or not self.rule_id:
            raise ValueError("parent selection residual requires its rule id")
        if type(self.blocking) is not bool:
            raise TypeError("parent selection residual blocking marker must be exact bool")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineParentCompositionSourcePopulation:
    """Independent selected-plan population, retained before outcomes."""

    parent_id: str
    replay_mode: str
    cutoff_date: str
    synthesize_repeal_placeholders: bool
    replace_same_numbered_section_insert: bool
    replace_same_numbered_container_insert: bool
    normalize_replay_text: bool
    allows_context_dependent_anchor_resolution: bool
    source_slots: tuple[TimelineParentCompositionSourceSlot, ...]
    selection_residuals: tuple[TimelineParentSelectionResidual, ...]
    initial_state: ImmutableIRStateSnapshot
    initial_revision: int

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.parent_id) is not str or not self.parent_id:
            raise ValueError("parent source population requires its parent id")
        if type(self.replay_mode) is not str or not self.replay_mode:
            raise ValueError("parent source population requires the replay mode")
        if type(self.cutoff_date) is not str:
            raise TypeError("parent source population cutoff must be exact text")
        for field_name, value in (
            ("synthesize_repeal_placeholders", self.synthesize_repeal_placeholders),
            ("replace_same_numbered_section_insert", self.replace_same_numbered_section_insert),
            ("replace_same_numbered_container_insert", self.replace_same_numbered_container_insert),
            ("normalize_replay_text", self.normalize_replay_text),
            ("allows_context_dependent_anchor_resolution", self.allows_context_dependent_anchor_resolution),
        ):
            if type(value) is not bool:
                raise TypeError(f"parent source population {field_name} must be exact bool")
        if type(self.source_slots) is not tuple or not all(
            type(slot) is TimelineParentCompositionSourceSlot
            for slot in self.source_slots
        ):
            raise TypeError("parent source population requires exact ordered slots")
        if tuple(slot.order_index for slot in self.source_slots) != tuple(
            range(len(self.source_slots))
        ):
            raise ValueError("parent source population order must be contiguous")
        if type(self.selection_residuals) is not tuple or not all(
            type(row) is TimelineParentSelectionResidual
            for row in self.selection_residuals
        ):
            raise TypeError("parent source population residuals must be exact")
        if type(self.initial_state) is not ImmutableIRStateSnapshot:
            raise TypeError("parent source population requires a complete initial body")
        if type(self.initial_revision) is not int or self.initial_revision < 0:
            raise ValueError("parent source population revision must be non-negative")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineParentAppliedPathState:
    """One actual apply observation; () is the receipt frame's tree root."""

    path: tuple[tuple[str, str], ...]
    before_node: IRNode | None
    after_node: IRNode | None

    def __post_init__(self) -> None:
        if type(self.path) is not tuple or self.path != ():
            _require_canonical_path(self.path, "TimelineParentAppliedPathState.path")
        for name, node in (("before_node", self.before_node), ("after_node", self.after_node)):
            if node is not None and type(node) is not IRNode:
                raise TypeError(f"parent applied path {name} must be an exact IRNode or None")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineParentAppliedMemberEvidence:
    """Neutral custody for one resolved FI member and its actual apply facts."""

    source_operation: LegalOperation | None
    normalized_operation: LegalOperation | None
    disposition: str
    write_receipt: WriteReceipt | None
    write_audit: ObservedWriteAudit | None
    boundary_disposition: str
    boundary_diagnostic_code: str
    out_of_scope_paths: tuple[tuple[tuple[str, str], ...], ...]
    path_states: tuple[TimelineParentAppliedPathState, ...]
    exact_target_state: TimelineParentAppliedPathState | None
    migration_events: tuple[MigrationEvent, ...]
    apply_sequence: int
    process_before_revision: int | None
    process_after_revision: int | None
    full_tree_before: ImmutableIRStateSnapshot | None
    full_tree_after: ImmutableIRStateSnapshot | None
    complete_section_replace_audit_refinement: (
        ObservedCompleteSectionReplaceAuditRefinement | None
    ) = None

    def __post_init__(self) -> None:
        for name, operation in (
            ("source_operation", self.source_operation),
            ("normalized_operation", self.normalized_operation),
        ):
            if operation is not None and type(operation) is not LegalOperation:
                raise TypeError(f"parent applied member {name} must be exact LegalOperation or None")
        if type(self.disposition) is not str or self.disposition not in {
            "APPLIED", "APPLY_FAILED", "NO_APPLY_PASS"
        }:
            raise ValueError("parent applied member disposition is unsupported")
        if (self.write_receipt is None) != (self.write_audit is None):
            raise ValueError("parent applied member receipt and audit must travel together")
        if self.write_receipt is not None and type(self.write_receipt) is not WriteReceipt:
            raise TypeError("parent applied member receipt must be exact")
        if self.write_audit is not None and type(self.write_audit) is not ObservedWriteAudit:
            raise TypeError("parent applied member audit must be exact")
        if type(self.boundary_disposition) is not str or self.boundary_disposition not in {
            "clear", "violation"
        }:
            raise ValueError("parent applied member boundary disposition is unsupported")
        if type(self.boundary_diagnostic_code) is not str:
            raise TypeError("parent applied member boundary code must be exact text")
        if type(self.out_of_scope_paths) is not tuple or any(
            type(path) is not tuple or not path
            or any(type(part) is not tuple or len(part) != 2 for part in path)
            for path in self.out_of_scope_paths
        ):
            raise TypeError("parent applied member boundary paths must be exact")
        if type(self.path_states) is not tuple or any(
            type(row) is not TimelineParentAppliedPathState for row in self.path_states
        ):
            raise TypeError("parent applied member path states must be exact")
        if self.exact_target_state is not None and type(
            self.exact_target_state
        ) is not TimelineParentAppliedPathState:
            raise TypeError("parent applied member target state must be exact")
        if type(self.migration_events) is not tuple or any(
            type(row) is not MigrationEvent for row in self.migration_events
        ):
            raise TypeError("parent applied member migration rows must be exact")
        if type(self.apply_sequence) is not int or self.apply_sequence < 0:
            raise ValueError("parent applied member sequence must be non-negative")
        if (self.process_before_revision is None) != (self.process_after_revision is None):
            raise ValueError("parent applied member revisions must be jointly present")
        for revision in (self.process_before_revision, self.process_after_revision):
            if revision is not None and (type(revision) is not int or revision < 0):
                raise ValueError("parent applied member revisions must be non-negative")
        if self.full_tree_before is not None and type(
            self.full_tree_before
        ) is not ImmutableIRStateSnapshot:
            raise TypeError("parent applied member before tree must be an exact snapshot")
        if self.full_tree_after is not None and type(
            self.full_tree_after
        ) is not ImmutableIRStateSnapshot:
            raise TypeError("parent applied member after tree must be an exact snapshot")
        if (self.full_tree_before is None) != (self.full_tree_after is None):
            raise ValueError("parent applied member full tree endpoints must travel together")
        if (
            self.complete_section_replace_audit_refinement is not None
            and type(self.complete_section_replace_audit_refinement)
            is not ObservedCompleteSectionReplaceAuditRefinement
        ):
            raise TypeError(
                "parent applied member complete-section audit refinement must be exact"
            )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineParentCandidateRejection:
    """One retained candidate identity rejection, including its exact input."""

    candidate_position: int
    reason_code: str
    operation: LegalOperation

    def __post_init__(self) -> None:
        if type(self.candidate_position) is not int or self.candidate_position < 0:
            raise ValueError("parent candidate rejection position must be non-negative")
        if type(self.reason_code) is not str or not self.reason_code:
            raise ValueError("parent candidate rejection requires its reason code")
        if type(self.operation) is not LegalOperation:
            raise TypeError("parent candidate rejection requires its exact operation")



@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class UnassignedSparseCarriedPreserveRow:
    """One preserved sibling subsection slot under fragmentary subsection REPLACE."""

    slot_token: str
    carried_canonical_path: TreePath
    carried_storage_path: TreePath
    enclosing_section_path: TreePath
    before_node_hash: str
    after_node_hash: str
    preparation_revision: int

    def __post_init__(self) -> None:
        if type(self.slot_token) is not str or not self.slot_token:
            raise ValueError("carried preserve row requires its slot token")
        for name, path in (
            ("carried_canonical_path", self.carried_canonical_path),
            ("carried_storage_path", self.carried_storage_path),
            ("enclosing_section_path", self.enclosing_section_path),
        ):
            if type(path) is not tuple or not path:
                raise TypeError(f"{name} must be a non-empty exact TreePath")
        if type(self.before_node_hash) is not str or not self.before_node_hash:
            raise ValueError("carried preserve row requires its before node hash")
        if type(self.after_node_hash) is not str or not self.after_node_hash:
            raise ValueError("carried preserve row requires its after node hash")
        if type(self.preparation_revision) is not int or self.preparation_revision < 0:
            raise ValueError("carried preserve row preparation revision must be non-negative")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class UnassignedSparseSiblingPreserveCorrespondence:
    """Fragmentary subsection REPLACE with proved preserved unassigned-sparse siblings.

    Closed member-emission correspondence species only — not general omitted-source
    authority, portable mutation authorization, or provision lineage.
    """

    payload_completeness: PayloadCompletenessWitness
    leftover_tokens: tuple[str, ...]
    rows: tuple[UnassignedSparseCarriedPreserveRow, ...]

    def __post_init__(self) -> None:
        if type(self.payload_completeness) is not PayloadCompletenessWitness:
            raise TypeError(
                "unassigned sparse preserve correspondence requires its completeness witness"
            )
        if type(self.leftover_tokens) is not tuple or any(
            type(token) is not str or not token for token in self.leftover_tokens
        ):
            raise TypeError("leftover tokens must be an exact non-empty string tuple")
        if not self.leftover_tokens:
            raise ValueError("leftover tokens must be non-empty for sparse preserve")
        if type(self.rows) is not tuple or any(
            type(row) is not UnassignedSparseCarriedPreserveRow for row in self.rows
        ):
            raise TypeError("unassigned sparse preserve rows must be exact")
        if len(self.leftover_tokens) != len(self.rows):
            raise ValueError("leftover token population must equal the row population")
        row_tokens = tuple(row.slot_token for row in self.rows)
        if row_tokens != self.leftover_tokens:
            raise ValueError("leftover tokens must equal the ordered row slot tokens")
        canonical_rows = tuple(
            sorted(self.rows, key=lambda row: (row.slot_token, row.carried_canonical_path))
        )
        if self.rows != canonical_rows:
            raise ValueError(
                "unassigned sparse preserve rows must be canonically ordered by "
                "(slot_token, carried_canonical_path)"
            )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ExactSectionPayloadCorrespondence:
    """Finite exact whole-section payload correspondence for one member emission."""

    payload_completeness: PayloadCompletenessWitness

    def __post_init__(self) -> None:
        if type(self.payload_completeness) is not PayloadCompletenessWitness:
            raise TypeError("exact section payload correspondence requires its completeness witness")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ExactSubsectionPayloadCorrespondence:
    """Finite exact whole-subsection payload correspondence for one member emission.

    Sibling of ExactSectionPayloadCorrespondence. Does not overload the section
    carrier; leaf kind must be subsection at the checker arm.
    """

    payload_completeness: PayloadCompletenessWitness

    def __post_init__(self) -> None:
        if type(self.payload_completeness) is not PayloadCompletenessWitness:
            raise TypeError(
                "exact subsection payload correspondence requires its completeness witness"
            )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CarriedSectionHeadingCorrespondence:
    """Finite carried-heading correspondence locating one unchanged heading after NUM."""

    payload_completeness: PayloadCompletenessWitness
    heading_position: int

    def __post_init__(self) -> None:
        if type(self.payload_completeness) is not PayloadCompletenessWitness:
            raise TypeError("carried heading correspondence requires its completeness witness")
        if type(self.heading_position) is not int or self.heading_position < 0:
            raise ValueError("carried heading correspondence position must be non-negative")


TimelineParentPayloadCorrespondence = (
    ExactSectionPayloadCorrespondence
    | ExactSubsectionPayloadCorrespondence
    | CarriedSectionHeadingCorrespondence
    | UnassignedSparseSiblingPreserveCorrespondence
)


def _parent_storage_prefix_shape(storage_root_prefix: TreePath) -> None:
    if type(storage_root_prefix) is not tuple:
        raise TypeError("member emission storage prefix must be an exact TreePath or None")
    for index, step in enumerate(storage_root_prefix):
        if (
            type(step) is not tuple
            or len(step) != 2
            or type(step[0]) is not str
            or type(step[1]) is not str
        ):
            raise TypeError(
                f"member emission storage prefix step {index} must be an exact string pair"
            )
        if not step[0] or step[0] != step[0].strip():
            raise ValueError(
                f"member emission storage prefix kind at step {index} must be canonical"
            )
        if step[1] != step[1].strip():
            raise ValueError(
                f"member emission storage prefix label at step {index} must be canonical"
            )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineParentMemberEmissionRelation:
    """Finite proposed member-to-emitted-operation relation for one process occurrence."""

    member: TimelineParentAppliedMemberEvidence
    emitted_operation: LegalOperation
    payload_correspondence: TimelineParentPayloadCorrespondence
    storage_root_prefix: TreePath | None = None

    def __post_init__(self) -> None:
        if type(self.member) is not TimelineParentAppliedMemberEvidence:
            raise TypeError("member emission relation requires exact applied-member evidence")
        if type(self.emitted_operation) is not LegalOperation:
            raise TypeError("member emission relation requires the exact emitted LegalOperation")
        if type(self.payload_correspondence) not in (
            ExactSectionPayloadCorrespondence,
            ExactSubsectionPayloadCorrespondence,
            CarriedSectionHeadingCorrespondence,
            UnassignedSparseSiblingPreserveCorrespondence,
        ):
            raise TypeError("member emission relation requires a closed payload correspondence")
        if self.storage_root_prefix is not None:
            _parent_storage_prefix_shape(self.storage_root_prefix)


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineProjectedSparseAttributeRemoval:
    """One complete attribute value removed by a neutral tree projection.

    Core deliberately does not interpret the attribute name or value.  This
    carrier only records the exact before value so the structural checker can
    reject additions, replacements, and copied/partial removal witnesses.
    The frontend that owns the projection policy decides whether a particular
    attribute is removable.
    """

    name: str
    original_value: JsonValue

    def __post_init__(self) -> None:
        if type(self.name) is not str or not self.name or self.name.strip() != self.name:
            raise ValueError("projected sparse removed attribute name must be canonical text")
        # Attribute values cross a frozen semantic boundary.  The neutral
        # carrier owns a recursive immutable snapshot, but does not decide
        # whether the named attribute is removable; that is a frontend rule
        # checked outside this carrier.
        object.__setattr__(
            self,
            "original_value",
            freeze_mapping(
                {"value": self.original_value},
                path="TimelineProjectedSparseAttributeRemoval.original_value",
            )["value"],
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineProjectedSparseNodeDelta:
    """Immutable recursive full-node witness for one attribute-only delta."""

    before_node: IRNode
    after_node: IRNode
    removed_attributes: tuple[TimelineProjectedSparseAttributeRemoval, ...] = ()
    child_deltas: tuple["TimelineProjectedSparseNodeDelta", ...] = ()

    def __post_init__(self) -> None:
        if type(self.before_node) is not IRNode or type(self.after_node) is not IRNode:
            raise TypeError("projected sparse node delta requires exact IRNode endpoints")
        if type(self.removed_attributes) is not tuple:
            raise TypeError("projected sparse node delta removals must be an exact tuple")
        if type(self.child_deltas) is not tuple:
            raise TypeError("projected sparse node delta children must be an exact tuple")
        if any(
            type(row) is not TimelineProjectedSparseAttributeRemoval
            for row in self.removed_attributes
        ):
            raise TypeError("projected sparse node delta removals must be exact typed rows")
        if any(
            type(row) is not TimelineProjectedSparseNodeDelta
            for row in self.child_deltas
        ):
            raise TypeError("projected sparse node delta children must be exact typed rows")


def check_timeline_projected_sparse_node_delta(
    delta: TimelineProjectedSparseNodeDelta,
) -> tuple[bool, str]:
    """Recheck a recursive neutral delta independently of its producer.

    The result is structural only.  It does not decide which attributes a
    frontend may remove and therefore cannot authorize a legal-state write.
    """

    if type(delta) is not TimelineProjectedSparseNodeDelta:
        return False, "projected sparse delta is not an exact typed delta"

    def check(
        current: TimelineProjectedSparseNodeDelta,
        *,
        path: str,
    ) -> tuple[bool, str]:
        if type(current.before_node) is not IRNode or type(current.after_node) is not IRNode:
            return False, f"{path} has non-IRNode endpoints"
        if type(current.removed_attributes) is not tuple:
            return False, f"{path}.removed_attributes is not an exact tuple"
        if type(current.child_deltas) is not tuple:
            return False, f"{path}.child_deltas is not an exact tuple"
        if any(
            type(row) is not TimelineProjectedSparseAttributeRemoval
            for row in current.removed_attributes
        ):
            return False, f"{path}.removed_attributes contains a foreign row"
        if any(
            type(row) is not TimelineProjectedSparseNodeDelta
            for row in current.child_deltas
        ):
            return False, f"{path}.child_deltas contains a foreign row"
        names = tuple(row.name for row in current.removed_attributes)
        if any(type(name) is not str or not name or name.strip() != name for name in names):
            return False, f"{path}.removed_attributes contains a non-canonical name"
        if names != tuple(sorted(names)):
            return False, f"{path}.removed_attributes is not canonically ordered"
        if len(names) != len(set(names)):
            return False, f"{path}.removed_attributes contains duplicate names"
        before = current.before_node
        after = current.after_node
        if before.kind is not after.kind:
            return False, f"{path} changes node kind"
        if before.label != after.label:
            return False, f"{path} changes node label"
        if before.text != after.text:
            return False, f"{path} changes node text"
        if len(before.children) != len(after.children):
            return False, f"{path} changes child cardinality"
        if len(current.child_deltas) != len(before.children):
            return False, f"{path} does not account for every child"
        expected_attrs = {
            key: value for key, value in before.attrs.items() if key not in names
        }
        if dict(after.attrs) != expected_attrs:
            return False, f"{path} changes or adds an attribute outside the removal set"
        for row in current.removed_attributes:
            if row.name not in before.attrs:
                return False, f"{path} names an absent attribute {row.name!r}"
            if before.attrs[row.name] != row.original_value:
                return False, f"{path} removed attribute {row.name!r} has a copied value"
        for index, child_delta in enumerate(current.child_deltas):
            if child_delta.before_node is not before.children[index]:
                return False, f"{path}.child_deltas[{index}] lost before-node custody"
            if child_delta.after_node is not after.children[index]:
                return False, f"{path}.child_deltas[{index}] lost after-node custody"
            child_ok, child_detail = check(
                child_delta,
                path=f"{path}.child_deltas[{index}]",
            )
            if not child_ok:
                return False, child_detail
        return True, ""

    return check(delta, path="delta")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineProjectedSparseOperationPair:
    """One actual candidate-to-final sanitizer call/return pair.

    Equal-valued copied endpoints are intentionally not accepted: identity
    pairs require the exact same operation object, and non-identity pairs must
    carry a delta rooted in the exact candidate/final payload objects.
    """

    candidate_operation: LegalOperation
    final_operation: LegalOperation
    payload_delta: TimelineProjectedSparseNodeDelta | None
    provenance_before: tuple[str, ...]
    provenance_after: tuple[str, ...]

    def __post_init__(self) -> None:
        if type(self.candidate_operation) is not LegalOperation or type(self.final_operation) is not LegalOperation:
            raise TypeError("projected sparse operation pair requires exact LegalOperation endpoints")
        if type(self.provenance_before) is not tuple or type(self.provenance_after) is not tuple:
            raise TypeError("projected sparse operation provenance must be exact tuples")
        if any(type(tag) is not str for tag in self.provenance_before + self.provenance_after):
            raise TypeError("projected sparse operation provenance must be exact string tuples")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineParentProjectedSparseMemberEmissionRelation:
    """Distinct Core relation retaining ``g`` while checking its successor ``f``."""

    member: TimelineParentAppliedMemberEvidence
    original_candidate: LegalOperation
    final_operation: LegalOperation
    payload_correspondence: TimelineParentPayloadCorrespondence
    operation_pair: TimelineProjectedSparseOperationPair
    storage_root_prefix: TreePath | None = None

    def __post_init__(self) -> None:
        if type(self.member) is not TimelineParentAppliedMemberEvidence:
            raise TypeError("projected sparse relation requires exact applied-member evidence")
        if type(self.original_candidate) is not LegalOperation or type(self.final_operation) is not LegalOperation:
            raise TypeError("projected sparse relation requires exact operation endpoints")
        if type(self.payload_correspondence) is not UnassignedSparseSiblingPreserveCorrespondence:
            raise TypeError(
                "projected sparse relation requires the unchanged unassigned-sparse "
                "sibling-preserve correspondence"
            )
        if type(self.operation_pair) is not TimelineProjectedSparseOperationPair:
            raise TypeError("projected sparse relation requires an exact operation pair")
        if self.storage_root_prefix is not None:
            _parent_storage_prefix_shape(self.storage_root_prefix)


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineParentProjectedSparseTargetRegion:
    """One exact, disjoint storage region used by a projected state account."""

    operation_pair: TimelineProjectedSparseOperationPair
    storage_path: TreePath
    before_node: IRNode | None
    attempted_node: IRNode | None
    returned_node: IRNode | None

    def __post_init__(self) -> None:
        if type(self.operation_pair) is not TimelineProjectedSparseOperationPair:
            raise TypeError("projected sparse region requires an exact operation pair")
        if type(self.storage_path) is not tuple or not self.storage_path:
            raise TypeError("projected sparse region requires a non-empty storage path")
        for index, step in enumerate(self.storage_path):
            if type(step) is not tuple or len(step) != 2 or any(type(value) is not str for value in step):
                raise TypeError(f"projected sparse region path step {index} must be an exact string pair")
            if not step[0] or step[0].strip() != step[0] or step[1].strip() != step[1]:
                raise ValueError("projected sparse region path must be canonical")
        for name, node in (
            ("before_node", self.before_node),
            ("attempted_node", self.attempted_node),
            ("returned_node", self.returned_node),
        ):
            if node is not None and type(node) is not IRNode:
                raise TypeError(f"projected sparse region {name} must be exact IRNode or None")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineParentProjectedSparseProcessAccount:
    """Neutral whole-state custody for the retained ``g`` → ``f`` pairs."""

    before_apply_state: ImmutableIRStateSnapshot
    before_apply_revision: int
    attempted_state: ImmutableIRStateSnapshot
    attempted_revision: int
    returned_state: ImmutableIRStateSnapshot
    returned_revision: int
    pairs: tuple[TimelineProjectedSparseOperationPair, ...]
    target_regions: tuple[TimelineParentProjectedSparseTargetRegion, ...]

    def __post_init__(self) -> None:
        for name, snapshot in (
            ("before_apply_state", self.before_apply_state),
            ("attempted_state", self.attempted_state),
            ("returned_state", self.returned_state),
        ):
            if type(snapshot) is not ImmutableIRStateSnapshot:
                raise TypeError(f"projected sparse account {name} must be an exact snapshot")
        for name, revision in (
            ("before_apply_revision", self.before_apply_revision),
            ("attempted_revision", self.attempted_revision),
            ("returned_revision", self.returned_revision),
        ):
            if type(revision) is not int or revision < 0:
                raise ValueError(f"projected sparse account {name} must be non-negative")
        if type(self.pairs) is not tuple:
            raise TypeError("projected sparse account pairs must be an exact tuple")
        if type(self.target_regions) is not tuple:
            raise TypeError("projected sparse account target regions must be an exact tuple")
        if any(type(row) is not TimelineProjectedSparseOperationPair for row in self.pairs):
            raise TypeError("projected sparse account pairs must be exact")
        if any(type(row) is not TimelineParentProjectedSparseTargetRegion for row in self.target_regions):
            raise TypeError("projected sparse account target regions must be exact")


TimelineParentMemberEmissionRelationVariant = (
    TimelineParentMemberEmissionRelation
    | TimelineParentProjectedSparseMemberEmissionRelation
)


class TimelineParentUnresolvedMemberEmissionReason(Enum):
    """Closed missing-proof reasons for an unresolved member-emission population."""

    ABSENT_ORIGINALS = "absent_originals"
    AMBIGUOUS_OCCURRENCE_JOIN = "ambiguous_occurrence_join"
    UNSUPPORTED_PAYLOAD_PROFILE = "unsupported_payload_profile"
    UNSUPPORTED_POPULATION_TRANSFORMATION = "unsupported_population_transformation"
    COPY_MISMATCH = "copy_mismatch"
    STRUCTURAL_MISMATCH = "structural_mismatch"
    EMPTY_CAPTURE_NOT_ZERO = "empty_capture_not_zero_effect"


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineParentUnresolvedMemberEmissionPopulation:
    """Retain full member/emission populations without claiming a qualified join."""

    applied_members: tuple[TimelineParentAppliedMemberEvidence, ...]
    coalescence_input_operations: tuple[LegalOperation, ...]
    emitted_operations: tuple[LegalOperation, ...]
    reason: TimelineParentUnresolvedMemberEmissionReason
    detail: str = ""

    def __post_init__(self) -> None:
        if type(self.applied_members) is not tuple or any(
            type(member) is not TimelineParentAppliedMemberEvidence
            for member in self.applied_members
        ):
            raise TypeError("unresolved member-emission population requires exact members")
        for name, rows in (
            ("coalescence_input_operations", self.coalescence_input_operations),
            ("emitted_operations", self.emitted_operations),
        ):
            if type(rows) is not tuple or any(type(row) is not LegalOperation for row in rows):
                raise TypeError(f"unresolved member-emission {name} must retain exact operations")
        if type(self.reason) is not TimelineParentUnresolvedMemberEmissionReason:
            raise TypeError("unresolved member-emission population requires a closed reason")
        if type(self.detail) is not str:
            raise TypeError("unresolved member-emission detail must be exact text")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineParentProcessExecutionEvidence:
    """Finite neutral projection of resolved, applied, coalesced, and admitted facts."""

    resolved_source_operations: tuple[LegalOperation | None, ...]
    applied_members: tuple[TimelineParentAppliedMemberEvidence, ...]
    coalescence_input_operations: tuple[LegalOperation, ...]
    coalesced_candidate_operations: tuple[LegalOperation, ...]
    admission_input_operations: tuple[LegalOperation, ...]
    admission_accepted_operations: tuple[LegalOperation, ...]
    admission_rejections: tuple[TimelineParentCandidateRejection, ...]
    emitted_operations: tuple[LegalOperation, ...]
    member_emission_relations: tuple[TimelineParentMemberEmissionRelationVariant, ...] = ()
    unresolved_member_emission_population: (
        TimelineParentUnresolvedMemberEmissionPopulation | None
    ) = None
    projected_sparse_process_account: TimelineParentProjectedSparseProcessAccount | None = None

    def __post_init__(self) -> None:
        if type(self.resolved_source_operations) is not tuple or any(
            operation is not None and type(operation) is not LegalOperation
            for operation in self.resolved_source_operations
        ):
            raise TypeError("parent resolved source operation rows must be exact or retained absent")
        if type(self.applied_members) is not tuple or any(
            type(member) is not TimelineParentAppliedMemberEvidence
            for member in self.applied_members
        ):
            raise TypeError("parent process applied member rows must be exact")
        for name, rows in (
            ("coalescence_input_operations", self.coalescence_input_operations),
            ("coalesced_candidate_operations", self.coalesced_candidate_operations),
            ("admission_input_operations", self.admission_input_operations),
            ("admission_accepted_operations", self.admission_accepted_operations),
            ("emitted_operations", self.emitted_operations),
        ):
            if type(rows) is not tuple or any(type(row) is not LegalOperation for row in rows):
                raise TypeError(f"parent process {name} must retain exact operations")
        if type(self.admission_rejections) is not tuple or any(
            type(row) is not TimelineParentCandidateRejection
            for row in self.admission_rejections
        ):
            raise TypeError("parent candidate rejection rows must be exact")
        if type(self.member_emission_relations) is not tuple or any(
            type(row) not in (
                TimelineParentMemberEmissionRelation,
                TimelineParentProjectedSparseMemberEmissionRelation,
            )
            for row in self.member_emission_relations
        ):
            raise TypeError("parent member emission relations must be exact")
        if self.unresolved_member_emission_population is not None and type(
            self.unresolved_member_emission_population
        ) is not TimelineParentUnresolvedMemberEmissionPopulation:
            raise TypeError("parent unresolved member-emission population must be exact")
        if self.projected_sparse_process_account is not None and type(
            self.projected_sparse_process_account
        ) is not TimelineParentProjectedSparseProcessAccount:
            raise TypeError("parent projected sparse process account must be exact")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineParentSourceSlotIdentity:
    """Identity of one selected source slot.

    ``source_formula_request_present`` is observer provenance. It is not
    legal-value equivalence and it does not authorize a wave or a mutation.
    """

    source_work_id: str
    order_index: int
    source_formula_request_present: bool

    def __post_init__(self) -> None:
        if type(self.source_work_id) is not str or not self.source_work_id:
            raise ValueError("parent process terminal requires its source id")
        if type(self.order_index) is not int or self.order_index < 0:
            raise ValueError("parent process order index must be non-negative")
        if type(self.source_formula_request_present) is not bool:
            raise TypeError("parent process source request marker must be exact bool")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineParentProcessReturnCustody:
    """One joined process return. Absence of this record is an absent return."""

    state: ImmutableIRStateSnapshot
    revision: int

    def __post_init__(self) -> None:
        if type(self.state) is not ImmutableIRStateSnapshot:
            raise TypeError("parent process return body must be an exact snapshot")
        if type(self.revision) is not int or self.revision < 0:
            raise ValueError("parent process returned revision must be non-negative")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineParentProcessEvidenceCustody:
    """Complete process observation, including its execution custody.

    Snapshots, revisions, and execution are one record. There is no separate
    presence flag that can disagree with them.
    """

    initial_state: ImmutableIRStateSnapshot
    before_apply_state: ImmutableIRStateSnapshot
    before_apply_revision: int
    attempted_state: ImmutableIRStateSnapshot
    attempted_revision: int
    returned_state: ImmutableIRStateSnapshot
    returned_revision: int
    execution: TimelineParentProcessExecutionEvidence

    def __post_init__(self) -> None:
        for name, snapshot in (
            ("initial_state", self.initial_state),
            ("before_apply_state", self.before_apply_state),
            ("attempted_state", self.attempted_state),
            ("returned_state", self.returned_state),
        ):
            if type(snapshot) is not ImmutableIRStateSnapshot:
                raise TypeError(f"parent process evidence {name} must be an exact snapshot")
        for name, revision in (
            ("before_apply_revision", self.before_apply_revision),
            ("attempted_revision", self.attempted_revision),
            ("returned_revision", self.returned_revision),
        ):
            if type(revision) is not int or revision < 0:
                raise ValueError(f"parent process evidence {name} must be non-negative")
        if type(self.execution) is not TimelineParentProcessExecutionEvidence:
            raise TypeError("parent process execution projection must be exact")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineParentCheckedWaveCustody:
    """One expected source wave joined to its checked wave evidence."""

    expected_source_wave: TimelineHistoryCompositionExpectedWave
    checked_wave_evidence: TimelineHistoryCompositionWaveEvidence

    def __post_init__(self) -> None:
        if type(self.expected_source_wave) is not TimelineHistoryCompositionExpectedWave:
            raise TypeError("parent expected source wave must be exact Core evidence")
        if type(self.checked_wave_evidence) is not TimelineHistoryCompositionWaveEvidence:
            raise TypeError("parent checked wave must be exact Core evidence")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineParentProcessEffectRails:
    """Effect rows retained for one source, whether or not process evidence exists."""

    rollback_present: bool
    operations: tuple[LegalOperation, ...] = ()
    write_receipts: tuple[WriteReceipt, ...] = ()
    temporal_events: tuple[TemporalEvent, ...] = ()
    migration_events: tuple[MigrationEvent, ...] = ()
    unresolved_detail: str = ""
    attempted_write_receipts: tuple[WriteReceipt, ...] = ()
    attempted_temporal_events: tuple[TemporalEvent, ...] = ()
    attempted_migration_events: tuple[MigrationEvent, ...] = ()
    mutation_events: tuple[MutationEvent, ...] = ()
    attempted_mutation_events: tuple[MutationEvent, ...] = ()
    write_audits: tuple[ObservedWriteAudit, ...] = ()
    attempted_write_audits: tuple[ObservedWriteAudit, ...] = ()

    def __post_init__(self) -> None:
        if type(self.operations) is not tuple or any(
            type(operation) is not LegalOperation for operation in self.operations
        ):
            raise TypeError("parent process operations must be exact typed rows")
        for name, rows, member_type in (
            ("write_receipts", self.write_receipts, WriteReceipt),
            ("temporal_events", self.temporal_events, TemporalEvent),
            ("migration_events", self.migration_events, MigrationEvent),
            ("attempted_write_receipts", self.attempted_write_receipts, WriteReceipt),
            ("attempted_temporal_events", self.attempted_temporal_events, TemporalEvent),
            ("attempted_migration_events", self.attempted_migration_events, MigrationEvent),
            ("mutation_events", self.mutation_events, MutationEvent),
            ("attempted_mutation_events", self.attempted_mutation_events, MutationEvent),
            ("write_audits", self.write_audits, ObservedWriteAudit),
            ("attempted_write_audits", self.attempted_write_audits, ObservedWriteAudit),
        ):
            if type(rows) is not tuple or any(type(row) is not member_type for row in rows):
                raise TypeError(f"parent process {name} must be exact typed rows")
        if type(self.rollback_present) is not bool:
            raise TypeError("parent process rollback marker must be exact bool")
        if type(self.unresolved_detail) is not str or len(self.unresolved_detail) > 400:
            raise ValueError("parent process unresolved detail must be bounded text")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineParentProcessSharedCustody:
    """Input, return, process evidence, and effect rails for one source slot.

    Return and process evidence are closed subrecords. ``None`` is absence of
    that observation, not a second disposition flag.
    """

    identity: TimelineParentSourceSlotIdentity
    input_state: ImmutableIRStateSnapshot
    input_revision: int
    returned: TimelineParentProcessReturnCustody | None
    process_evidence: TimelineParentProcessEvidenceCustody | None
    rails: TimelineParentProcessEffectRails
    source_compilation_history_account: TimelineCheckedTransitionHistoryInputAccount | None = None

    def __post_init__(self) -> None:
        if type(self.identity) is not TimelineParentSourceSlotIdentity:
            raise TypeError("parent process custody requires its source-slot identity")
        if type(self.input_state) is not ImmutableIRStateSnapshot:
            raise TypeError("parent process terminal requires its full input body")
        if type(self.input_revision) is not int or self.input_revision < 0:
            raise ValueError("parent process input revision must be non-negative")
        if self.returned is not None and type(self.returned) is not TimelineParentProcessReturnCustody:
            raise TypeError("parent process return custody must be exact")
        if (
            self.process_evidence is not None
            and type(self.process_evidence) is not TimelineParentProcessEvidenceCustody
        ):
            raise TypeError("parent process evidence custody must be exact")
        if type(self.rails) is not TimelineParentProcessEffectRails:
            raise TypeError("parent process effect rails must be exact")
        account = self.source_compilation_history_account
        if account is not None and type(account) is not TimelineCheckedTransitionHistoryInputAccount:
            raise TypeError("parent process source_compilation_history_account must be exact")
        if account is not None and account.source_compilation_provenance is None:
            raise ValueError("parent process source_compilation_history_account requires provenance")


class _ParentProcessTerminalReads:
    """Flat names read custody and wave. This is not a carrier and stores nothing."""

    __slots__ = ()

    custody: TimelineParentProcessSharedCustody
    wave: TimelineParentCheckedWaveCustody | None

    @property
    def source_work_id(self) -> str:
        return self.custody.identity.source_work_id

    @property
    def order_index(self) -> int:
        return self.custody.identity.order_index

    @property
    def source_formula_request_present(self) -> bool:
        return self.custody.identity.source_formula_request_present

    @property
    def input_state(self) -> ImmutableIRStateSnapshot:
        return self.custody.input_state

    @property
    def input_revision(self) -> int:
        return self.custody.input_revision

    @property
    def returned_state(self) -> ImmutableIRStateSnapshot | None:
        returned = self.custody.returned
        return None if returned is None else returned.state

    @property
    def returned_revision(self) -> int | None:
        returned = self.custody.returned
        return None if returned is None else returned.revision

    @property
    def process_evidence_present(self) -> bool:
        return self.custody.process_evidence is not None

    @property
    def process_initial_state(self) -> ImmutableIRStateSnapshot | None:
        process = self.custody.process_evidence
        return None if process is None else process.initial_state

    @property
    def process_before_apply_state(self) -> ImmutableIRStateSnapshot | None:
        process = self.custody.process_evidence
        return None if process is None else process.before_apply_state

    @property
    def process_before_apply_revision(self) -> int | None:
        process = self.custody.process_evidence
        return None if process is None else process.before_apply_revision

    @property
    def process_attempted_state(self) -> ImmutableIRStateSnapshot | None:
        process = self.custody.process_evidence
        return None if process is None else process.attempted_state

    @property
    def process_attempted_revision(self) -> int | None:
        process = self.custody.process_evidence
        return None if process is None else process.attempted_revision

    @property
    def process_returned_state(self) -> ImmutableIRStateSnapshot | None:
        process = self.custody.process_evidence
        return None if process is None else process.returned_state

    @property
    def process_returned_revision(self) -> int | None:
        process = self.custody.process_evidence
        return None if process is None else process.returned_revision

    @property
    def execution_evidence(self) -> TimelineParentProcessExecutionEvidence | None:
        process = self.custody.process_evidence
        return None if process is None else process.execution

    @property
    def expected_source_wave(self) -> TimelineHistoryCompositionExpectedWave | None:
        wave = self.wave
        return None if wave is None else wave.expected_source_wave

    @property
    def checked_wave_evidence(self) -> TimelineHistoryCompositionWaveEvidence | None:
        wave = self.wave
        return None if wave is None else wave.checked_wave_evidence

    @property
    def operations(self) -> tuple[LegalOperation, ...]:
        return self.custody.rails.operations

    @property
    def write_receipts(self) -> tuple[WriteReceipt, ...]:
        return self.custody.rails.write_receipts

    @property
    def temporal_events(self) -> tuple[TemporalEvent, ...]:
        return self.custody.rails.temporal_events

    @property
    def migration_events(self) -> tuple[MigrationEvent, ...]:
        return self.custody.rails.migration_events

    @property
    def rollback_present(self) -> bool:
        return self.custody.rails.rollback_present

    @property
    def unresolved_detail(self) -> str:
        return self.custody.rails.unresolved_detail

    @property
    def attempted_write_receipts(self) -> tuple[WriteReceipt, ...]:
        return self.custody.rails.attempted_write_receipts

    @property
    def attempted_temporal_events(self) -> tuple[TemporalEvent, ...]:
        return self.custody.rails.attempted_temporal_events

    @property
    def attempted_migration_events(self) -> tuple[MigrationEvent, ...]:
        return self.custody.rails.attempted_migration_events

    @property
    def mutation_events(self) -> tuple[MutationEvent, ...]:
        return self.custody.rails.mutation_events

    @property
    def attempted_mutation_events(self) -> tuple[MutationEvent, ...]:
        return self.custody.rails.attempted_mutation_events

    @property
    def write_audits(self) -> tuple[ObservedWriteAudit, ...]:
        return self.custody.rails.write_audits

    @property
    def attempted_write_audits(self) -> tuple[ObservedWriteAudit, ...]:
        return self.custody.rails.attempted_write_audits

    @property
    def source_compilation_history_account(
        self,
    ) -> TimelineCheckedTransitionHistoryInputAccount | None:
        return self.custody.source_compilation_history_account


def _require_parent_process_outcome(
    terminal: _ParentProcessTerminalReads,
    *,
    wave_required: bool,
) -> None:
    custody = terminal.custody
    wave = terminal.wave
    if type(custody) is not TimelineParentProcessSharedCustody:
        raise TypeError("parent process terminal requires its shared custody")
    if wave_required:
        if type(wave) is not TimelineParentCheckedWaveCustody:
            raise TypeError("checked parent process terminal requires its wave custody")
    elif wave is not None and type(wave) is not TimelineParentCheckedWaveCustody:
        raise TypeError("parent process wave custody must be exact")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineParentCheckedProcessTerminal(_ParentProcessTerminalReads):
    """Checked wave custody is required. Process evidence stays on the shared custody and may be absent."""

    custody: TimelineParentProcessSharedCustody
    wave: TimelineParentCheckedWaveCustody

    disposition_token: ClassVar[str] = "checked"

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _require_parent_process_outcome(self, wave_required=True)


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineParentOrdinaryProcessTerminal(_ParentProcessTerminalReads):
    """Ordinary disposition. A checked wave, when retained, is a hostile or demoted witness, not this outcome's authority."""

    custody: TimelineParentProcessSharedCustody
    wave: TimelineParentCheckedWaveCustody | None = None

    disposition_token: ClassVar[str] = "ordinary"

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _require_parent_process_outcome(self, wave_required=False)


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineParentZeroOutputProcessTerminal(_ParentProcessTerminalReads):
    """Zero-output disposition. Emptiness is checked later; it is not a constructor flag."""

    custody: TimelineParentProcessSharedCustody
    wave: TimelineParentCheckedWaveCustody | None = None

    disposition_token: ClassVar[str] = "zero_output"

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _require_parent_process_outcome(self, wave_required=False)


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineParentUnavailableProcessTerminal(_ParentProcessTerminalReads):
    """Unavailable source disposition."""

    custody: TimelineParentProcessSharedCustody
    wave: TimelineParentCheckedWaveCustody | None = None

    disposition_token: ClassVar[str] = "unavailable"

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _require_parent_process_outcome(self, wave_required=False)


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineParentRejectedProcessTerminal(_ParentProcessTerminalReads):
    """Rejected source disposition."""

    custody: TimelineParentProcessSharedCustody
    wave: TimelineParentCheckedWaveCustody | None = None

    disposition_token: ClassVar[str] = "rejected"

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _require_parent_process_outcome(self, wave_required=False)


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineParentUnresolvedProcessTerminal(_ParentProcessTerminalReads):
    """Unresolved source disposition, including an influence-only source negative."""

    custody: TimelineParentProcessSharedCustody
    wave: TimelineParentCheckedWaveCustody | None = None

    disposition_token: ClassVar[str] = "unresolved"

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _require_parent_process_outcome(self, wave_required=False)

TimelineParentCompositionProcessTerminal = (
    TimelineParentCheckedProcessTerminal
    | TimelineParentOrdinaryProcessTerminal
    | TimelineParentZeroOutputProcessTerminal
    | TimelineParentUnavailableProcessTerminal
    | TimelineParentRejectedProcessTerminal
    | TimelineParentUnresolvedProcessTerminal
)


def is_timeline_parent_process_terminal(
    value: object,
) -> bool:
    """Exact admission of one parent-process outcome variant."""

    return type(value) in {
        TimelineParentCheckedProcessTerminal,
        TimelineParentOrdinaryProcessTerminal,
        TimelineParentZeroOutputProcessTerminal,
        TimelineParentUnavailableProcessTerminal,
        TimelineParentRejectedProcessTerminal,
        TimelineParentUnresolvedProcessTerminal,
    }


def parent_process_terminal_disposition(
    terminal: TimelineParentCompositionProcessTerminal,
) -> str:
    """Closed disposition token. The strings are the historical terminal-kind roots."""

    match terminal:
        case TimelineParentCheckedProcessTerminal() if (
            type(terminal) is TimelineParentCheckedProcessTerminal
        ):
            return terminal.disposition_token
        case TimelineParentOrdinaryProcessTerminal() if (
            type(terminal) is TimelineParentOrdinaryProcessTerminal
        ):
            return terminal.disposition_token
        case TimelineParentZeroOutputProcessTerminal() if (
            type(terminal) is TimelineParentZeroOutputProcessTerminal
        ):
            return terminal.disposition_token
        case TimelineParentUnavailableProcessTerminal() if (
            type(terminal) is TimelineParentUnavailableProcessTerminal
        ):
            return terminal.disposition_token
        case TimelineParentRejectedProcessTerminal() if (
            type(terminal) is TimelineParentRejectedProcessTerminal
        ):
            return terminal.disposition_token
        case TimelineParentUnresolvedProcessTerminal() if (
            type(terminal) is TimelineParentUnresolvedProcessTerminal
        ):
            return terminal.disposition_token
        case _:
            assert_never(terminal)


class TimelineParentInputOccurrenceDisposition(Enum):
    """Proposed disposition of one captured parent compiler input occurrence."""

    FORWARDED_UNCHANGED = "forwarded_unchanged"
    REJECTED_CITED_SNAPSHOT = "rejected_cited_snapshot"
    UNSUPPORTED_TRANSFORMATION = "unsupported_transformation"
    PREPARED_BY_NAMED_RULE = "prepared_by_named_rule"


# Closed Core allowlist: FI owns rule soundness; Core only admits these ids on
# PREPARED_BY_NAMED_RULE rows that still conserve the prepared compiler tuple.
PARENT_COMPILER_SUPPORTED_PREPARATION_RULE_IDS: frozenset[str] = frozenset(
    {
        "fi.replay.parent_compiler.repeal_expires_clear.v1",
        "fi.replay.parent_compiler.detached_horizon_absent_mark.v1",
        "fi.replay.parent_compiler.repeal_expires_clear_then_detached_horizon_absent_mark.v1",
    }
)


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineParentOperationInputOccurrence:
    """One source operation occurrence and its proposed compiler-input row."""

    source_terminal_index: int
    source_occurrence_index: int
    prepared_occurrence_index: int | None
    source_operation: LegalOperation
    prepared_operation: LegalOperation | None
    disposition: TimelineParentInputOccurrenceDisposition
    rule_id: str

    def __post_init__(self) -> None:
        for name, value in (
            ("source_terminal_index", self.source_terminal_index),
            ("source_occurrence_index", self.source_occurrence_index),
        ):
            if type(value) is not int or value < 0:
                raise ValueError(f"parent operation occurrence {name} must be non-negative")
        if self.prepared_occurrence_index is not None and (
            type(self.prepared_occurrence_index) is not int
            or self.prepared_occurrence_index < 0
        ):
            raise ValueError("parent prepared operation coordinate must be non-negative")
        if type(self.source_operation) is not LegalOperation:
            raise TypeError("parent operation occurrence requires its exact source operation")
        if self.prepared_operation is not None and type(self.prepared_operation) is not LegalOperation:
            raise TypeError("parent operation occurrence prepared value must be exact")
        if type(self.disposition) is not TimelineParentInputOccurrenceDisposition:
            raise TypeError("parent operation occurrence disposition must be exact")
        if type(self.rule_id) is not str:
            raise TypeError("parent operation occurrence rule id must be exact text")
        if (self.prepared_occurrence_index is None) != (self.prepared_operation is None):
            raise ValueError("parent prepared operation coordinate and value must join")
        if self.disposition is TimelineParentInputOccurrenceDisposition.FORWARDED_UNCHANGED:
            if self.prepared_operation != self.source_operation or self.rule_id:
                raise ValueError("unchanged parent operation row must preserve its full value")
        elif self.disposition is TimelineParentInputOccurrenceDisposition.REJECTED_CITED_SNAPSHOT:
            if self.prepared_occurrence_index is not None or not self.rule_id:
                raise ValueError("rejected parent operation row requires its named receipt")
        elif self.disposition is TimelineParentInputOccurrenceDisposition.UNSUPPORTED_TRANSFORMATION:
            if self.prepared_occurrence_index is None:
                raise ValueError("unsupported operation transform must retain its actual output row")
        elif self.disposition is TimelineParentInputOccurrenceDisposition.PREPARED_BY_NAMED_RULE:
            if self.prepared_occurrence_index is None or self.prepared_operation is None:
                raise ValueError("named preparation must retain its actual prepared occurrence")
            if not self.rule_id:
                raise ValueError("named preparation requires its exact rule id")
            if self.rule_id not in PARENT_COMPILER_SUPPORTED_PREPARATION_RULE_IDS:
                raise ValueError("named preparation rule id is not in the Core allowlist")
            if self.prepared_operation == self.source_operation:
                raise ValueError("named preparation must change the operation value")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineParentTemporalEventInputOccurrence:
    """One direct event occurrence joined to its actual prepared coordinate."""

    source_terminal_index: int | None
    source_occurrence_index: int | None
    prepared_occurrence_index: int
    source_event: TemporalEvent
    prepared_event: TemporalEvent
    disposition: TimelineParentInputOccurrenceDisposition

    def __post_init__(self) -> None:
        if (self.source_terminal_index is None) != (self.source_occurrence_index is None):
            raise ValueError("parent source event coordinates must be jointly present")
        for name, value in (
            ("source_terminal_index", self.source_terminal_index),
            ("source_occurrence_index", self.source_occurrence_index),
            ("prepared_occurrence_index", self.prepared_occurrence_index),
        ):
            if value is not None and (type(value) is not int or value < 0):
                raise ValueError(f"parent event occurrence {name} must be non-negative")
        if type(self.prepared_occurrence_index) is not int:
            raise TypeError("parent event prepared coordinate must be exact")
        if type(self.source_event) is not TemporalEvent or type(self.prepared_event) is not TemporalEvent:
            raise TypeError("parent event occurrence requires exact before and after events")
        if type(self.disposition) is not TimelineParentInputOccurrenceDisposition:
            raise TypeError("parent event occurrence disposition must be exact")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineParentMigrationInputOccurrence:
    """One semantic migration occurrence and its prepared Core input row."""

    source_terminal_index: int | None
    source_occurrence_index: int | None
    prepared_occurrence_index: int
    source_event: MigrationEvent
    prepared_event: MigrationEvent
    disposition: TimelineParentInputOccurrenceDisposition

    def __post_init__(self) -> None:
        if (self.source_terminal_index is None) != (self.source_occurrence_index is None):
            raise ValueError("parent source migration coordinates must be jointly present")
        for name, value in (
            ("source_terminal_index", self.source_terminal_index),
            ("source_occurrence_index", self.source_occurrence_index),
            ("prepared_occurrence_index", self.prepared_occurrence_index),
        ):
            if value is not None and (type(value) is not int or value < 0):
                raise ValueError(f"parent migration occurrence {name} must be non-negative")
        if type(self.prepared_occurrence_index) is not int:
            raise TypeError("parent migration prepared coordinate must be exact")
        if type(self.source_event) is not MigrationEvent or type(self.prepared_event) is not MigrationEvent:
            raise TypeError("parent migration occurrence requires exact before and after events")
        if type(self.disposition) is not TimelineParentInputOccurrenceDisposition:
            raise TypeError("parent migration occurrence disposition must be exact")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineParentCompilerInputRelation:
    """Actual prepared tuples and ordered occurrence crosswalks for one run."""

    source_operations: tuple[LegalOperation, ...]
    operations_before_preparation: tuple[LegalOperation, ...]
    prepared_operations: tuple[LegalOperation, ...]
    operation_occurrences: tuple[TimelineParentOperationInputOccurrence, ...]
    temporal_events_before_preparation: tuple[TemporalEvent, ...]
    prepared_temporal_events: tuple[TemporalEvent, ...]
    temporal_event_occurrences: tuple[TimelineParentTemporalEventInputOccurrence, ...]
    migrations_before_preparation: tuple[MigrationEvent, ...]
    prepared_migrations: tuple[MigrationEvent, ...]
    migration_occurrences: tuple[TimelineParentMigrationInputOccurrence, ...]
    base_state: ImmutableIRStateSnapshot
    base_date: str
    base_enacted_date: str
    authority_context: BranchContext
    authorizations: tuple[ExecutionAuthorization, ...]
    label_normalization_policy_id: str | None

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(self) -> None:
        for name, rows, member_type in (
            ("source_operations", self.source_operations, LegalOperation),
            ("operations_before_preparation", self.operations_before_preparation, LegalOperation),
            ("prepared_operations", self.prepared_operations, LegalOperation),
            ("temporal_events_before_preparation", self.temporal_events_before_preparation, TemporalEvent),
            ("prepared_temporal_events", self.prepared_temporal_events, TemporalEvent),
            ("migrations_before_preparation", self.migrations_before_preparation, MigrationEvent),
            ("prepared_migrations", self.prepared_migrations, MigrationEvent),
            ("authorizations", self.authorizations, ExecutionAuthorization),
        ):
            if type(rows) is not tuple or any(type(row) is not member_type for row in rows):
                raise TypeError(f"parent compiler relation {name} must contain exact typed rows")
        for name, rows, member_type in (
            ("operation_occurrences", self.operation_occurrences, TimelineParentOperationInputOccurrence),
            ("temporal_event_occurrences", self.temporal_event_occurrences, TimelineParentTemporalEventInputOccurrence),
            ("migration_occurrences", self.migration_occurrences, TimelineParentMigrationInputOccurrence),
        ):
            if type(rows) is not tuple or any(type(row) is not member_type for row in rows):
                raise TypeError(f"parent compiler relation {name} must contain exact occurrence rows")
        if type(self.base_state) is not ImmutableIRStateSnapshot:
            raise TypeError("parent compiler relation requires the complete actual base body")
        if type(self.base_date) is not str or type(self.base_enacted_date) is not str:
            raise TypeError("parent compiler relation dates must be exact text")
        if type(self.authority_context) is not BranchContext:
            raise TypeError("parent compiler relation requires the actual authority context")
        if self.label_normalization_policy_id is not None and type(self.label_normalization_policy_id) is not str:
            raise TypeError("parent compiler relation policy id must be exact text or None")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineParentFinalizationCustody:
    """One actual complete-body finalizer call and its installed parent return."""

    before_state: ImmutableIRStateSnapshot
    before_revision: int
    returned_state: ImmutableIRStateSnapshot
    returned_revision: int
    installed_state: ImmutableIRStateSnapshot
    installed_revision: int
    raw_parent_return: ImmutableIRStateSnapshot
    raw_parent_return_revision: int
    replay_mode: str
    normalize_replay_text: bool
    invocation_count: int
    operations_before: tuple[LegalOperation, ...]
    operations_after: tuple[LegalOperation, ...]
    temporal_events_before: tuple[TemporalEvent, ...]
    temporal_events_after: tuple[TemporalEvent, ...]
    migration_events_before: tuple[MigrationEvent, ...]
    migration_events_after: tuple[MigrationEvent, ...]
    write_receipts_before: tuple[WriteReceipt, ...]
    write_receipts_after: tuple[WriteReceipt, ...]

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(self) -> None:
        for name, snapshot in (
            ("before_state", self.before_state),
            ("returned_state", self.returned_state),
            ("installed_state", self.installed_state),
            ("raw_parent_return", self.raw_parent_return),
        ):
            if type(snapshot) is not ImmutableIRStateSnapshot:
                raise TypeError(f"parent finalization {name} must be a full snapshot")
        for name, revision in (
            ("before_revision", self.before_revision),
            ("returned_revision", self.returned_revision),
            ("installed_revision", self.installed_revision),
            ("raw_parent_return_revision", self.raw_parent_return_revision),
        ):
            if type(revision) is not int or revision < 0:
                raise ValueError(f"parent finalization {name} must be non-negative")
        if type(self.replay_mode) is not str or not self.replay_mode:
            raise ValueError("parent finalization must retain the replay mode")
        if type(self.normalize_replay_text) is not bool:
            raise TypeError("parent finalization normalization input must be exact bool")
        if type(self.invocation_count) is not int or self.invocation_count != 1:
            raise ValueError("parent finalization custody requires exactly one call")
        for name, rows, member_type in (
            ("operations_before", self.operations_before, LegalOperation),
            ("operations_after", self.operations_after, LegalOperation),
            ("temporal_events_before", self.temporal_events_before, TemporalEvent),
            ("temporal_events_after", self.temporal_events_after, TemporalEvent),
            ("migration_events_before", self.migration_events_before, MigrationEvent),
            ("migration_events_after", self.migration_events_after, MigrationEvent),
            ("write_receipts_before", self.write_receipts_before, WriteReceipt),
            ("write_receipts_after", self.write_receipts_after, WriteReceipt),
        ):
            if type(rows) is not tuple or any(type(row) is not member_type for row in rows):
                raise TypeError(f"parent finalization {name} must be exact typed rows")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineParentCompositionReceivingInput:
    """Core-neutral originals for same-invocation parent receiving."""

    expected_population: TimelineParentCompositionSourcePopulation
    source_terminals: tuple[TimelineParentCompositionProcessTerminal, ...]
    pre_process_state: ImmutableIRStateSnapshot
    pre_process_revision: int
    finalization: TimelineParentFinalizationCustody
    prepared_input_relation: TimelineParentCompilerInputRelation | None = None

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.expected_population) is not TimelineParentCompositionSourcePopulation:
            raise TypeError("parent receiving input requires the separate source population")
        if type(self.source_terminals) is not tuple or not all(
            is_timeline_parent_process_terminal(terminal)
            for terminal in self.source_terminals
        ):
            raise TypeError("parent receiving input requires exact source terminals")
        if type(self.pre_process_state) is not ImmutableIRStateSnapshot:
            raise TypeError("parent receiving input requires the pre-process body")
        if type(self.pre_process_revision) is not int or self.pre_process_revision < 0:
            raise ValueError("parent receiving pre-process revision must be non-negative")
        if type(self.finalization) is not TimelineParentFinalizationCustody:
            raise TypeError("parent receiving input requires actual finalization custody")
        if self.prepared_input_relation is not None and type(
            self.prepared_input_relation
        ) is not TimelineParentCompilerInputRelation:
            raise TypeError("parent receiving input requires exact prepared-input custody")



@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineParentCheckedCompositionRelation:
    """One checked composition and the expectation that composition owns."""

    composition: TimelineCheckedHistoryComposition
    expected_population: TimelineCheckedHistoryCompositionExpectedPopulation

    def __post_init__(self) -> None:
        if type(self.composition) is not TimelineCheckedHistoryComposition:
            raise TypeError("checked parent composition must be exact")
        if type(self.expected_population) is not TimelineCheckedHistoryCompositionExpectedPopulation:
            raise TypeError("checked parent expectation must be exact")
        if self.expected_population is not self.composition.expected_population:
            raise ValueError(
                "checked parent composition does not own the supplied expectation"
            )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineParentOrdinaryCompositionRelation:
    """One ordinary composition and the expectation that composition owns."""

    composition: TimelineOrdinaryHistoryComposition
    expected_population: TimelineOrdinaryHistoryCompositionExpectedPopulation

    def __post_init__(self) -> None:
        if type(self.composition) is not TimelineOrdinaryHistoryComposition:
            raise TypeError("ordinary parent composition must be exact")
        if type(self.expected_population) is not TimelineOrdinaryHistoryCompositionExpectedPopulation:
            raise TypeError("ordinary parent expectation must be exact")
        if self.expected_population is not self.composition.expected_population:
            raise ValueError(
                "ordinary parent composition does not own the supplied expectation"
            )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineParentCheckedOutputComposition:
    """Checked parent history joined to its verified output binding."""

    relation: TimelineParentCheckedCompositionRelation
    output_binding: TimelineCheckedHistoryOutputBindingAgreement

    def __post_init__(self) -> None:
        if type(self.relation) is not TimelineParentCheckedCompositionRelation:
            raise TypeError("checked parent output requires its checked relation")
        if type(self.output_binding) is not TimelineCheckedHistoryOutputBindingAgreement:
            raise TypeError("checked parent output requires its checked output binding")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineParentOrdinaryOutputComposition:
    """Ordinary parent history joined to its verified output binding."""

    relation: TimelineParentOrdinaryCompositionRelation
    output_binding: TimelineOrdinaryHistoryOutputBindingAgreement

    def __post_init__(self) -> None:
        if type(self.relation) is not TimelineParentOrdinaryCompositionRelation:
            raise TypeError("ordinary parent output requires its ordinary relation")
        if type(self.output_binding) is not TimelineOrdinaryHistoryOutputBindingAgreement:
            raise TypeError("ordinary parent output requires its ordinary output binding")


TimelineParentCompositionHistory = (
    TimelineParentCheckedCompositionRelation | TimelineParentOrdinaryCompositionRelation
)
TimelineParentOutputComposition = (
    TimelineParentCheckedOutputComposition | TimelineParentOrdinaryOutputComposition
)


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineParentCompositionAgreement:
    """Independent Core agreement over the actual compiler input tuples."""

    parent_receiving_input: TimelineParentCompositionReceivingInput
    actual_input_account: TimelineCompilationInputAccount
    operation_occurrence_refs: tuple[TimelineInputOccurrenceRef, ...]
    temporal_event_occurrence_refs: tuple[TimelineInputOccurrenceRef, ...]
    migration_occurrence_refs: tuple[TimelineInputOccurrenceRef, ...]
    history: TimelineParentCompositionHistory

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.parent_receiving_input) is not TimelineParentCompositionReceivingInput:
            raise TypeError("Core parent agreement requires its exact original input")
        if type(self.actual_input_account) is not TimelineCompilationInputAccount:
            raise TypeError("Core parent agreement requires the rebuilt input account")
        for name, rows in (
            ("operation_occurrence_refs", self.operation_occurrence_refs),
            ("temporal_event_occurrence_refs", self.temporal_event_occurrence_refs),
            ("migration_occurrence_refs", self.migration_occurrence_refs),
        ):
            if type(rows) is not tuple or any(
                type(row) is not TimelineInputOccurrenceRef for row in rows
            ):
                raise TypeError(f"Core parent agreement {name} must be exact refs")
        history = self.history
        match history:
            case TimelineParentCheckedCompositionRelation() if (
                type(history) is TimelineParentCheckedCompositionRelation
            ):
                composition = history.composition
                expected_population = history.expected_population
                if type(composition) is not TimelineCheckedHistoryComposition:
                    raise TypeError("Core parent agreement composition must be exact")
                if type(expected_population) is not TimelineCheckedHistoryCompositionExpectedPopulation:
                    raise TypeError("Core parent agreement population must be exact")
                if composition.parent_receiving_input is not self.parent_receiving_input:
                    raise ValueError(
                        "Core parent agreement composition changed the exact original input"
                    )
                if expected_population is not composition.expected_population:
                    raise ValueError(
                        "Core parent agreement changed the separate history expectation"
                    )
            case TimelineParentOrdinaryCompositionRelation() if (
                type(history) is TimelineParentOrdinaryCompositionRelation
            ):
                ordinary_composition = history.composition
                ordinary_expected = history.expected_population
                if type(ordinary_composition) is not TimelineOrdinaryHistoryComposition:
                    raise TypeError("Core parent agreement ordinary composition must be exact")
                if type(ordinary_expected) is not TimelineOrdinaryHistoryCompositionExpectedPopulation:
                    raise TypeError("Core parent agreement ordinary population must be exact")
                if ordinary_composition.parent_receiving_input is not self.parent_receiving_input:
                    raise ValueError(
                        "Core parent agreement ordinary composition changed the exact original input"
                    )
                if ordinary_expected is not ordinary_composition.expected_population:
                    raise ValueError(
                        "Core parent agreement changed the separate ordinary expectation"
                    )
            case _:
                raise TypeError("Core parent agreement history must be one closed composition")
class TimelineParentOutputBindingDisagreementCode(Enum):
    FOREIGN_PRODUCT = "parent_output_foreign_product"
    OUTPUT_VERIFICATION = "parent_output_verification_mismatch"
    INPUT_RELATION = "parent_output_input_relation_mismatch"
    SERVING_OUTPUT = "parent_output_serving_map_mismatch"


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineParentCompositionOutputBindingAgreement:
    """External binding of the same receiving relation to one finished product."""

    parent_agreement: TimelineParentCompositionAgreement
    input_account: TimelineCompilationInputAccount
    finished_product: TimelineFrozenOutputProduct
    bound_product: TimelineFrozenOutputProduct
    output_verification: TimelineOutputVerificationAgreement
    output_composition: TimelineParentOutputComposition
    finish_bundle: "TimelineMapWorkspaceFinishBundle"  # pep649-forward-ref: TimelineMapWorkspaceFinishBundle owned in timeline_occurrence
    returned_timelines: Mapping[LegalAddress, ProvisionTimeline]

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    executes_operations: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.parent_agreement) is not TimelineParentCompositionAgreement:
            raise TypeError("parent output binding requires its Core input agreement")
        if type(self.input_account) is not TimelineCompilationInputAccount:
            raise TypeError("parent output binding requires the actual input account")
        if self.input_account is not self.parent_agreement.actual_input_account:
            raise ValueError("parent output binding changed the agreed input account")
        if type(self.finished_product) is not TimelineFrozenOutputProduct or type(
            self.bound_product
        ) is not TimelineFrozenOutputProduct:
            raise TypeError("parent output binding requires exact frozen products")
        if self.finished_product is not self.bound_product:
            raise ValueError("parent output binding substituted a foreign finished product")
        if type(self.output_verification) is not TimelineOutputVerificationAgreement:
            raise TypeError("parent output binding requires independent frozen verification")
        from lawvm.core.timeline_occurrence import TimelineMapWorkspaceFinishBundle

        if type(self.finish_bundle) is not TimelineMapWorkspaceFinishBundle:
            raise TypeError("parent output binding requires the actual one-finish bundle")
        if type(self.returned_timelines) not in (dict, MappingProxyType):
            raise TypeError("parent output binding requires the actual returned serving map")
        output_composition = self.output_composition
        history = self.parent_agreement.history
        match output_composition:
            case TimelineParentCheckedOutputComposition() if (
                type(output_composition) is TimelineParentCheckedOutputComposition
            ):
                if type(history) is not TimelineParentCheckedCompositionRelation or (
                    output_composition.relation is not history
                ):
                    raise ValueError(
                        "parent output binding changed the original composition subject"
                    )
                composition = output_composition.relation.composition
                expected_population = output_composition.relation.expected_population
                verified_binding = output_composition.output_binding
                if type(verified_binding) is not TimelineCheckedHistoryOutputBindingAgreement:
                    raise TypeError(
                        "parent output binding requires the verified checked-history relation"
                    )
                if (
                    verified_binding.expected_history_composition_root
                    != composition.composition_root
                    or verified_binding.output_account_root
                    != self.finished_product.root_inventory.output_account.baseline_root
                ):
                    raise ValueError(
                        "parent output binding does not join the checked composition to the finished product"
                    )
            case TimelineParentOrdinaryOutputComposition() if (
                type(output_composition) is TimelineParentOrdinaryOutputComposition
            ):
                if type(history) is not TimelineParentOrdinaryCompositionRelation or (
                    output_composition.relation is not history
                ):
                    raise ValueError(
                        "parent output binding changed the original composition subject"
                    )
                composition = output_composition.relation.composition
                expected_population = output_composition.relation.expected_population
                ordinary_binding = output_composition.output_binding
                if type(ordinary_binding) is not TimelineOrdinaryHistoryOutputBindingAgreement:
                    raise TypeError(
                        "parent output binding requires the verified ordinary-history relation"
                    )
                if (
                    ordinary_binding.expected_history_composition_root
                    != composition.composition_root
                    or ordinary_binding.output_account_root
                    != self.finished_product.root_inventory.output_account.baseline_root
                ):
                    raise ValueError(
                        "parent output binding does not join the ordinary composition to the finished product"
                    )
            case _:
                raise TypeError("parent output binding requires one closed composition")
        if (
            composition.parent_receiving_input
            is not self.parent_agreement.parent_receiving_input
            or composition.expected_population is not expected_population
        ):
            raise ValueError("parent output binding changed the original composition subject")
        if self.finish_bundle.frozen_product is not self.finished_product:
            raise ValueError("parent output binding changed the product returned by finish")
        if len(self.returned_timelines) != len(self.finish_bundle.timelines) or any(
            address not in self.returned_timelines
            or self.returned_timelines[address] is not timeline
            for address, timeline in self.finish_bundle.timelines.items()
        ):
            raise ValueError("parent output binding changed the serving map returned by finish")
        if (
            self.output_verification.output_account_root
            != self.finished_product.root_inventory.output_account.baseline_root
            or self.output_verification.value_map_root
            != self.finished_product.root_inventory.value_map.baseline_root
            or self.output_verification.occurrence_mapping_root
            != self.finished_product.root_inventory.occurrence_mapping.baseline_root
        ):
            raise ValueError("parent output binding does not join the verified product")



@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineParentCompositionOutputBindingDisagreement:
    code: TimelineParentOutputBindingDisagreementCode
    path: str
    detail: str
    parent_agreement: TimelineParentCompositionAgreement
    input_account: TimelineCompilationInputAccount
    finished_product: TimelineFrozenOutputProduct
    submitted_product: TimelineFrozenOutputProduct
    output_verification: TimelineOutputVerificationAgreement
    finish_bundle: "TimelineMapWorkspaceFinishBundle"  # pep649-forward-ref: TimelineMapWorkspaceFinishBundle owned in timeline_occurrence
    returned_timelines: Mapping[LegalAddress, ProvisionTimeline]

    def __post_init__(self) -> None:
        if type(self.code) is not TimelineParentOutputBindingDisagreementCode:
            raise TypeError("parent output disagreement requires an exact code")
        if type(self.path) is not str or not self.path:
            raise ValueError("parent output disagreement requires a path")
        if type(self.detail) is not str or len(self.detail) > 400:
            raise ValueError("parent output disagreement detail must be bounded")
        if type(self.parent_agreement) is not TimelineParentCompositionAgreement:
            raise TypeError("parent output disagreement requires its input agreement")
        if type(self.input_account) is not TimelineCompilationInputAccount:
            raise TypeError("parent output disagreement requires its exact input account")
        if type(self.finished_product) is not TimelineFrozenOutputProduct or type(
            self.submitted_product
        ) is not TimelineFrozenOutputProduct:
            raise TypeError("parent output disagreement requires exact frozen products")
        if type(self.output_verification) is not TimelineOutputVerificationAgreement:
            raise TypeError("parent output disagreement requires verifier evidence")
        from lawvm.core.timeline_occurrence import TimelineMapWorkspaceFinishBundle

        if type(self.finish_bundle) is not TimelineMapWorkspaceFinishBundle:
            raise TypeError("parent output disagreement requires the actual finish bundle")
        if type(self.returned_timelines) not in (dict, MappingProxyType):
            raise TypeError("parent output disagreement requires the returned serving map")


TimelineParentCompositionOutputBindingResult = (
    TimelineParentCompositionOutputBindingAgreement
    | TimelineParentCompositionOutputBindingDisagreement
)


def bind_timeline_parent_composition_to_frozen_output(
    *,
    parent_agreement: TimelineParentCompositionAgreement,
    input_account: TimelineCompilationInputAccount,
    finished_product: TimelineFrozenOutputProduct,
    submitted_product: TimelineFrozenOutputProduct,
    output_verification: TimelineOutputVerificationAgreement,
    output_composition: TimelineParentOutputComposition,
    finish_bundle: "TimelineMapWorkspaceFinishBundle",  # pep649-forward-ref: TimelineMapWorkspaceFinishBundle owned in timeline_occurrence
    returned_timelines: Mapping[LegalAddress, ProvisionTimeline],
) -> TimelineParentCompositionOutputBindingResult:
    """Bind one checked parent input relation to the exact verified finish."""

    if type(parent_agreement) is not TimelineParentCompositionAgreement:
        raise TypeError("parent output binder requires an exact Core agreement")
    if type(input_account) is not TimelineCompilationInputAccount:
        raise TypeError("parent output binder requires the actual input account")
    if type(finished_product) is not TimelineFrozenOutputProduct or type(
        submitted_product
    ) is not TimelineFrozenOutputProduct:
        raise TypeError("parent output binder requires exact frozen products")
    if type(output_verification) is not TimelineOutputVerificationAgreement:
        raise TypeError("parent output binder requires independent verifier agreement")
    from lawvm.core.timeline_occurrence import TimelineMapWorkspaceFinishBundle

    if type(finish_bundle) is not TimelineMapWorkspaceFinishBundle:
        raise TypeError("parent output binder requires the actual finish bundle")
    if type(returned_timelines) not in (dict, MappingProxyType):
        raise TypeError("parent output binder requires the actual returned serving map")

    def disagreement(
        code: TimelineParentOutputBindingDisagreementCode,
        path: str,
        detail: str,
    ) -> TimelineParentCompositionOutputBindingDisagreement:
        return TimelineParentCompositionOutputBindingDisagreement(
            code=code,
            path=path,
            detail=detail,
            parent_agreement=parent_agreement,
            input_account=input_account,
            finished_product=finished_product,
            submitted_product=submitted_product,
            output_verification=output_verification,
            finish_bundle=finish_bundle,
            returned_timelines=returned_timelines,
        )

    if input_account is not parent_agreement.actual_input_account:
        return disagreement(
            TimelineParentOutputBindingDisagreementCode.INPUT_RELATION,
            "input_account",
            "returned binder input account differs from the checked parent subject",
        )
    if submitted_product is not finished_product:
        return disagreement(
            TimelineParentOutputBindingDisagreementCode.FOREIGN_PRODUCT,
            "frozen_product",
            "the submitted frozen product is not the exact product returned by finish",
        )
    if finish_bundle.frozen_product is not finished_product:
        return disagreement(
            TimelineParentOutputBindingDisagreementCode.FOREIGN_PRODUCT,
            "finish_bundle.frozen_product",
            "the submitted product differs from the product emitted by the actual finish bundle",
        )
    if len(returned_timelines) != len(finish_bundle.timelines) or any(
        address not in returned_timelines
        or returned_timelines[address] is not timeline
        for address, timeline in finish_bundle.timelines.items()
    ):
        return disagreement(
            TimelineParentOutputBindingDisagreementCode.SERVING_OUTPUT,
            "returned_timelines",
            "the returned serving map differs from the actual finish bundle rows",
        )
    if (
        output_verification.output_account_root
        != finished_product.root_inventory.output_account.baseline_root
        or output_verification.value_map_root
        != finished_product.root_inventory.value_map.baseline_root
        or output_verification.occurrence_mapping_root
        != finished_product.root_inventory.occurrence_mapping.baseline_root
    ):
        return disagreement(
            TimelineParentOutputBindingDisagreementCode.OUTPUT_VERIFICATION,
            "output_verification",
            "independent verification belongs to a different finished product",
        )
    return TimelineParentCompositionOutputBindingAgreement(
        parent_agreement=parent_agreement,
        input_account=input_account,
        finished_product=finished_product,
        bound_product=submitted_product,
        output_verification=output_verification,
        output_composition=output_composition,
        finish_bundle=finish_bundle,
        returned_timelines=returned_timelines,
    )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineParentCompositionRefusalFinding:
    code: TimelineParentCompositionRefusalCode
    path: str
    detail: str

    def __post_init__(self) -> None:
        if type(self.code) is not TimelineParentCompositionRefusalCode:
            raise TypeError("parent composition refusal finding requires exact code")
        if type(self.path) is not str or not self.path:
            raise ValueError("parent composition refusal finding requires its path")
        if type(self.detail) is not str or len(self.detail) > 400:
            raise ValueError("parent composition refusal detail must be bounded text")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineParentCompositionDisagreement:
    """Independent Core refusal over the actual compiler boundary inputs."""

    code: TimelineParentCompositionRefusalCode
    path: str
    detail: str
    findings: tuple[TimelineParentCompositionRefusalFinding, ...]
    parent_receiving_input: TimelineParentCompositionReceivingInput

    def __post_init__(self) -> None:
        if type(self.code) is not TimelineParentCompositionRefusalCode:
            raise TypeError("parent composition disagreement requires exact code")
        if type(self.path) is not str or not self.path:
            raise ValueError("parent composition disagreement requires its path")
        if type(self.detail) is not str or len(self.detail) > 400:
            raise ValueError("parent composition disagreement detail must be bounded")
        if type(self.findings) is not tuple or not self.findings or not all(
            type(finding) is TimelineParentCompositionRefusalFinding
            for finding in self.findings
        ):
            raise TypeError("parent composition disagreement requires typed findings")
        if self.findings[0].code is not self.code or self.findings[0].path != self.path:
            raise ValueError("parent composition primary disagreement must be its first finding")
        if type(self.parent_receiving_input) is not TimelineParentCompositionReceivingInput:
            raise TypeError("parent composition disagreement lost original receiving input")


TimelineParentCompositionCheckResult = (
    TimelineParentCompositionAgreement | TimelineParentCompositionDisagreement
)



def _parent_member_emission_operation_riders_agree(
    left: LegalOperation,
    right: LegalOperation,
) -> bool:
    """Compare equality-excluded riders the dataclass equality omits."""

    return left.producer_occurrence_derivation == right.producer_occurrence_derivation


def _projected_sparse_paths_overlap(left: TreePath, right: TreePath) -> bool:
    return left[: len(right)] == right or right[: len(left)] == left


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _TimelineProjectedSparseMemberRelationCheckResult:
    """Typed result of the projected member occurrence-join check."""

    member: TimelineParentAppliedMemberEvidence | None
    candidate_operation: LegalOperation | None
    final_operation: LegalOperation | None

    def __post_init__(self) -> None:
        if self.member is not None and type(self.member) is not TimelineParentAppliedMemberEvidence:
            raise TypeError("projected sparse relation check result member must be exact or None")
        if self.candidate_operation is not None and type(self.candidate_operation) is not LegalOperation:
            raise TypeError(
                "projected sparse relation check result candidate must be exact or None"
            )
        if self.final_operation is not None and type(self.final_operation) is not LegalOperation:
            raise TypeError(
                "projected sparse relation check result final must be exact or None"
            )


# Compare-participating LegalOperation fields that a projected sparse pair must
# leave unchanged. Payload and provenance_tags are the only allowed endpoint
# deltas; compare=False riders are owned by the explicit identity checks below.
# Keep in lockstep with LegalOperation via the projected-sparse field-coverage
# regression (tests may use dataclasses.fields; production must not).
_PROJECTED_SPARSE_PAIR_FIXED_OPERATION_FIELD_NAMES: frozenset[str] = frozenset(
    {
        "op_id",
        "sequence",
        "action",
        "target",
        "anchor",
        "destination",
        "source",
        "applicability",
        "text_patch",
        "group_id",
        "witness_rule_id",
        "parse_witness",
        "scope_confidence",
        "move_destination",
        "raw_text",
        "execution_authorization",
        "target_version_dependency",
        "text_split",
        "parameter_update",
        "insert_order",
        "range_migration",
        "snapshot_ownership",
    }
)


def _projected_sparse_fixed_operation_fields_agree(
    candidate: LegalOperation,
    final: LegalOperation,
) -> bool:
    """Typed equality for fixed operation fields; no reflective access."""

    return (
        final.op_id == candidate.op_id
        and final.sequence == candidate.sequence
        and final.action == candidate.action
        and final.target == candidate.target
        and final.anchor == candidate.anchor
        and final.destination == candidate.destination
        and final.source == candidate.source
        and final.applicability == candidate.applicability
        and final.text_patch == candidate.text_patch
        and final.group_id == candidate.group_id
        and final.witness_rule_id == candidate.witness_rule_id
        and final.parse_witness == candidate.parse_witness
        and final.scope_confidence == candidate.scope_confidence
        and final.move_destination == candidate.move_destination
        and final.raw_text == candidate.raw_text
        and final.execution_authorization == candidate.execution_authorization
        and final.target_version_dependency == candidate.target_version_dependency
        and final.text_split == candidate.text_split
        and final.parameter_update == candidate.parameter_update
        and final.insert_order == candidate.insert_order
        and final.range_migration == candidate.range_migration
        and final.snapshot_ownership == candidate.snapshot_ownership
    )


def _projected_sparse_operation_pair_holds(
    pair: TimelineProjectedSparseOperationPair,
) -> tuple[bool, str]:
    """Neutral pair check; marker names and projection policy stay frontend-owned."""

    if type(pair) is not TimelineProjectedSparseOperationPair:
        return False, "projected sparse process account contains a foreign operation pair"
    if (
        type(pair.candidate_operation) is not LegalOperation
        or type(pair.final_operation) is not LegalOperation
    ):
        return False, "projected sparse pair contains a foreign operation endpoint"
    if (
        type(pair.provenance_before) is not tuple
        or type(pair.provenance_after) is not tuple
        or any(
            type(tag) is not str
            for tag in pair.provenance_before + pair.provenance_after
        )
    ):
        return False, "projected sparse pair contains malformed provenance custody"
    if pair.provenance_before != pair.candidate_operation.provenance_tags:
        return False, "projected sparse pair before provenance differs from candidate"
    if pair.provenance_after != pair.final_operation.provenance_tags:
        return False, "projected sparse pair after provenance differs from final operation"
    if pair.final_operation is pair.candidate_operation:
        if pair.payload_delta is not None or pair.provenance_before != pair.provenance_after:
            return False, "identity projected sparse pair carries a changed delta or provenance"
        return True, ""
    if pair.payload_delta is None:
        return False, "non-identity projected sparse pair omits its recursive delta"
    if type(pair.payload_delta) is not TimelineProjectedSparseNodeDelta:
        return False, "non-identity projected sparse pair contains a foreign recursive delta"
    if pair.candidate_operation.payload is None or pair.final_operation.payload is None:
        return False, "non-identity projected sparse pair omits a payload endpoint"
    if pair.payload_delta.before_node is not pair.candidate_operation.payload:
        return False, "projected sparse pair delta is not rooted at the exact candidate payload"
    if pair.payload_delta.after_node is not pair.final_operation.payload:
        return False, "projected sparse pair delta is not rooted at the exact final payload"
    if pair.candidate_operation == pair.final_operation:
        return False, "non-identity projected sparse pair endpoints compare equal"
    delta_ok, delta_detail = check_timeline_projected_sparse_node_delta(pair.payload_delta)
    if not delta_ok:
        return False, f"projected sparse recursive delta is invalid: {delta_detail}"
    if not _parent_member_emission_operation_riders_agree(
        pair.candidate_operation, pair.final_operation
    ):
        return False, "projected sparse pair changed occurrence derivation"
    if (
        pair.candidate_operation.producer_occurrence_derivation
        is not pair.final_operation.producer_occurrence_derivation
    ):
        return False, "projected sparse pair copied its occurrence derivation rider"
    if pair.candidate_operation.scope_confidence is not pair.final_operation.scope_confidence:
        return False, "projected sparse pair copied its scope-confidence rider"
    # Payload and provenance are the only allowed endpoint deltas for this
    # pair; compare every other equality-participating field through explicit
    # typed access (no dataclasses.fields / getattr; hard-zero reflection).
    if not _projected_sparse_fixed_operation_fields_agree(
        pair.candidate_operation, pair.final_operation
    ):
        return False, "projected sparse pair changed an unsupported operation field"
    return True, ""


def _projected_sparse_pair_refusal_path(
    pair: TimelineProjectedSparseOperationPair,
    *,
    path: str,
    index: int,
) -> str:
    """Route pair failures to the accepted neutral projection subfields."""

    pair_path = f"{path}.projection.pairs[{index}]"
    if type(pair) is not TimelineProjectedSparseOperationPair:
        return pair_path
    if pair.final_operation is pair.candidate_operation:
        return f"{pair_path}.endpoints"
    delta = pair.payload_delta
    if (
        delta is None
        or type(delta) is not TimelineProjectedSparseNodeDelta
        or pair.candidate_operation.payload is None
        or pair.final_operation.payload is None
        or delta.before_node is not pair.candidate_operation.payload
        or delta.after_node is not pair.final_operation.payload
    ):
        return f"{path}.projection.delta"
    delta_ok, _detail = check_timeline_projected_sparse_node_delta(delta)
    if not delta_ok:
        return f"{path}.projection.delta"
    return f"{pair_path}.endpoints"


def _check_projected_sparse_member_relation(
    relation: TimelineParentProjectedSparseMemberEmissionRelation,
    execution: TimelineParentProcessExecutionEvidence,
    *,
    relation_path: str,
    refuse: Callable[[TimelineParentCompositionRefusalCode, str, str], None],
) -> _TimelineProjectedSparseMemberRelationCheckResult:
    """Check the old sparse relation on ``g`` and the neutral pair on ``f``."""

    member_matches = tuple(member for member in execution.applied_members if member is relation.member)
    candidate_matches = tuple(
        operation
        for operation in execution.coalescence_input_operations
        if operation is relation.original_candidate
    )
    accepted_matches = tuple(
        operation
        for operation in execution.admission_accepted_operations
        if operation is relation.original_candidate
    )
    final_matches = tuple(
        operation for operation in execution.emitted_operations if operation is relation.final_operation
    )
    if len(member_matches) != 1:
        refuse(
            TimelineParentCompositionRefusalCode.PROCESS_JOIN,
            f"{relation_path}.member",
            "projected sparse relation member is missing or ambiguously repeated",
        )
    if len(candidate_matches) != 1 or len(accepted_matches) != 1:
        refuse(
            TimelineParentCompositionRefusalCode.PROCESS_JOIN,
            f"{relation_path}.original_candidate",
            "projected sparse relation candidate is missing or foreign in coalescence/admission",
        )
    if len(final_matches) != 1:
        refuse(
            TimelineParentCompositionRefusalCode.PROCESS_JOIN,
            f"{relation_path}.final_operation",
            "projected sparse relation final operation is missing or ambiguous in final output",
        )
    pair_ok, pair_detail = _projected_sparse_operation_pair_holds(relation.operation_pair)
    if not pair_ok:
        refuse(
            TimelineParentCompositionRefusalCode.PROCESS_JOIN,
            f"{relation_path}.operation_pair",
            pair_detail,
        )
    if relation.operation_pair.candidate_operation is not relation.original_candidate:
        refuse(
            TimelineParentCompositionRefusalCode.PROCESS_JOIN,
            f"{relation_path}.operation_pair.candidate_operation",
            "projected sparse relation pair candidate is not its exact original candidate",
        )
    if relation.operation_pair.final_operation is not relation.final_operation:
        refuse(
            TimelineParentCompositionRefusalCode.PROCESS_JOIN,
            f"{relation_path}.operation_pair.final_operation",
            "projected sparse relation pair final is not its exact final operation",
        )
    if len(member_matches) != 1 or len(candidate_matches) != 1 or len(final_matches) != 1:
        # Cardinality-proven singleton extraction only; missing/duplicate rows
        # stay None so the partial refusal result does not invent a winner.
        member_only = None
        if len(member_matches) == 1:
            (member_only,) = member_matches
        candidate_only = None
        if len(candidate_matches) == 1:
            (candidate_only,) = candidate_matches
        final_only = None
        if len(final_matches) == 1:
            (final_only,) = final_matches
        return _TimelineProjectedSparseMemberRelationCheckResult(
            member=member_only,
            candidate_operation=candidate_only,
            final_operation=final_only,
        )
    (member,) = member_matches
    (candidate,) = candidate_matches
    (final,) = final_matches
    normalized = member.normalized_operation
    source = member.source_operation
    if normalized is None or source is None:
        refuse(
            TimelineParentCompositionRefusalCode.PROCESS_JOIN,
            f"{relation_path}.operations",
            "projected sparse relation lacks source or normalized LegalOperation",
        )
        return _TimelineProjectedSparseMemberRelationCheckResult(
            member=member,
            candidate_operation=candidate,
            final_operation=final,
        )
    if type(relation.payload_correspondence) is not UnassignedSparseSiblingPreserveCorrespondence:
        refuse(
            TimelineParentCompositionRefusalCode.PROCESS_JOIN,
            f"{relation_path}.payload_correspondence",
            "projected sparse relation lost its unchanged unassigned-sparse correspondence",
        )
        return _TimelineProjectedSparseMemberRelationCheckResult(
            member=member,
            candidate_operation=candidate,
            final_operation=final,
        )
    if source != normalized:
        refuse(
            TimelineParentCompositionRefusalCode.PROCESS_JOIN,
            f"{relation_path}.source_to_normalized",
            "projected sparse source and normalized operations disagree",
        )
        return _TimelineProjectedSparseMemberRelationCheckResult(
            member=member,
            candidate_operation=candidate,
            final_operation=final,
        )
    if not _parent_member_emission_operation_riders_agree(source, normalized):
        refuse(
            TimelineParentCompositionRefusalCode.PROCESS_JOIN,
            f"{relation_path}.source_to_normalized.excluded_riders",
            "equality-excluded operation riders differ on source-to-normalized without a proved transport rule",
        )
        return _TimelineProjectedSparseMemberRelationCheckResult(
            member=member,
            candidate_operation=candidate,
            final_operation=final,
        )
    unsupported_ok, unsupported_detail = _parent_member_emission_unsupported_riders_absent(
        source
    )
    if not unsupported_ok:
        refuse(
            TimelineParentCompositionRefusalCode.PROCESS_JOIN,
            f"{relation_path}.source_to_normalized.unsupported_riders",
            unsupported_detail,
        )
        return _TimelineProjectedSparseMemberRelationCheckResult(
            member=member,
            candidate_operation=candidate,
            final_operation=final,
        )
    transport_ok, transport_detail = _parent_member_emission_transport_agrees(
        normalized=normalized,
        emitted=candidate,
        member=member,
    )
    if not transport_ok:
        refuse(
            TimelineParentCompositionRefusalCode.PROCESS_JOIN,
            f"{relation_path}.original_candidate",
            transport_detail,
        )
    correspondence = relation.payload_correspondence
    sparse_ok, sparse_detail = _parent_member_emission_unassigned_sparse_sibling_preserve_holds(
        normalized=normalized,
        emitted=candidate,
        member=member,
        correspondence=correspondence,
        storage_root_prefix=relation.storage_root_prefix,
    )
    if not sparse_ok:
        refuse(
            TimelineParentCompositionRefusalCode.PROCESS_JOIN,
            f"{relation_path}.payload_correspondence",
            sparse_detail,
        )
    occupancy_ok, occupancy_detail = _parent_member_emission_unassigned_sparse_occupancy_and_complement_hold(
        normalized=normalized,
        member=member,
        storage_root_prefix=relation.storage_root_prefix,
        correspondence=correspondence,
    )
    if not occupancy_ok:
        refuse(
            TimelineParentCompositionRefusalCode.PROCESS_JOIN,
            f"{relation_path}.occupancy",
            occupancy_detail,
        )
    return _TimelineProjectedSparseMemberRelationCheckResult(
        member=member,
        candidate_operation=candidate,
        final_operation=final,
    )


def _check_projected_sparse_process_account(
    account: TimelineParentProjectedSparseProcessAccount | None,
    execution: TimelineParentProcessExecutionEvidence,
    terminal: TimelineParentCompositionProcessTerminal,
    *,
    path: str,
    refuse: Callable[[TimelineParentCompositionRefusalCode, str, str], None],
) -> None:
    """Check pair custody and exact attempted→returned region reconstruction."""

    from lawvm.core import tree_ops
    from lawvm.core.mutation_boundary import tree_path_from_legal_address

    if type(account) is not TimelineParentProjectedSparseProcessAccount:
        refuse(
            TimelineParentCompositionRefusalCode.PROCESS_JOIN,
            f"{path}.projection.pairs.missing",
            "projected sparse process account is foreign or absent",
        )
        return
    if (
        terminal.process_before_apply_state is None
        or terminal.process_attempted_state is None
        or terminal.process_returned_state is None
        or terminal.process_before_apply_revision is None
        or terminal.process_attempted_revision is None
        or terminal.process_returned_revision is None
    ):
        refuse(
            TimelineParentCompositionRefusalCode.PROCESS_JOIN,
            f"{path}.projection.state_regions.snapshots",
            "projected sparse account requires complete process snapshots",
        )
        return
    terminal_before_apply_state = terminal.process_before_apply_state
    terminal_before_apply_revision = terminal.process_before_apply_revision
    terminal_attempted_state = terminal.process_attempted_state
    terminal_attempted_revision = terminal.process_attempted_revision
    terminal_returned_state = terminal.process_returned_state
    terminal_returned_revision = terminal.process_returned_revision

    def check_state(
        state_name: str,
        account_state: ImmutableIRStateSnapshot,
        terminal_state: ImmutableIRStateSnapshot,
        account_revision: int,
        terminal_revision: int,
    ) -> None:
        if account_state is not terminal_state or account_revision != terminal_revision:
            refuse(
                TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                f"{path}.projection.state_regions.{state_name}",
                "projected sparse account snapshot or revision differs from the actual process terminal",
            )

    check_state(
        "before_apply",
        account.before_apply_state,
        terminal_before_apply_state,
        account.before_apply_revision,
        terminal_before_apply_revision,
    )
    check_state(
        "attempted",
        account.attempted_state,
        terminal_attempted_state,
        account.attempted_revision,
        terminal_attempted_revision,
    )
    check_state(
        "returned",
        account.returned_state,
        terminal_returned_state,
        account.returned_revision,
        terminal_returned_revision,
    )

    def require_reference_population(
        population_name: str,
        left: tuple[LegalOperation, ...],
        right: tuple[LegalOperation, ...],
    ) -> None:
        """Recheck a process population by occurrence identity, not equality."""

        if len(left) != len(right):
            refuse(
                TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                f"{path}.projection.population.{population_name}",
                "projected sparse account population changed cardinality",
            )
            return
        for index, (left_operation, right_operation) in enumerate(zip(left, right, strict=True)):
            if left_operation is not right_operation:
                refuse(
                    TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                    f"{path}.projection.population.{population_name}[{index}]",
                    "projected sparse account population lost an exact operation occurrence",
                )

    # The account is independently responsible for the complete original
    # coalescence-to-admission chain.  The enclosing checker also compares
    # these fields for incumbent direct processes, but equality there is not
    # sufficient once a projected account can carry equal-valued foreign
    # operations.  Keep this identity join account-scoped so direct semantics
    # remain unchanged when no projected account is present.
    require_reference_population(
        "coalescence",
        execution.coalescence_input_operations,
        execution.coalesced_candidate_operations,
    )
    require_reference_population(
        "admission_input",
        execution.coalesced_candidate_operations,
        execution.admission_input_operations,
    )
    rejected_by_position: dict[int, TimelineParentCandidateRejection] = {}
    for rejection_index, rejection in enumerate(execution.admission_rejections):
        candidate_position = rejection.candidate_position
        if candidate_position in rejected_by_position:
            refuse(
                TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                f"{path}.projection.population.rejections[{rejection_index}]",
                "projected sparse account repeats a rejection coordinate",
            )
            continue
        rejected_by_position[candidate_position] = rejection
        if candidate_position >= len(execution.admission_input_operations):
            refuse(
                TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                f"{path}.projection.population.rejections[{rejection_index}]",
                "projected sparse account rejection coordinate is outside admission input",
            )
        elif rejection.operation is not execution.admission_input_operations[candidate_position]:
            refuse(
                TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                f"{path}.projection.population.rejections[{rejection_index}].operation",
                "projected sparse account rejection lost its exact candidate occurrence",
            )
    accepted_cursor = 0
    for candidate_position, operation in enumerate(execution.admission_input_operations):
        if candidate_position in rejected_by_position:
            continue
        if accepted_cursor >= len(execution.admission_accepted_operations):
            refuse(
                TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                f"{path}.projection.population.accepted",
                "projected sparse account admission omitted an accepted candidate occurrence",
            )
            break
        accepted_operation = execution.admission_accepted_operations[accepted_cursor]
        if accepted_operation is not operation:
            refuse(
                TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                f"{path}.projection.population.accepted[{accepted_cursor}]",
                "projected sparse account accepted population lost an exact candidate occurrence",
            )
        accepted_cursor += 1
    if accepted_cursor != len(execution.admission_accepted_operations):
        refuse(
            TimelineParentCompositionRefusalCode.PROCESS_JOIN,
            f"{path}.projection.population.accepted",
            "projected sparse account retains accepted candidates without original coordinates",
        )
    projected_relations = tuple(
        relation
        for relation in execution.member_emission_relations
        if type(relation) is TimelineParentProjectedSparseMemberEmissionRelation
    )
    pair_ids = tuple(id(pair) for pair in account.pairs)
    pair_id_set = set(pair_ids)
    if len(pair_ids) != len(set(pair_ids)):
        refuse(
            TimelineParentCompositionRefusalCode.PROCESS_JOIN,
            f"{path}.projection.pairs",
            "projected sparse account repeats an operation-pair occurrence",
        )
    for relation_index, relation in enumerate(projected_relations):
        if id(relation.operation_pair) not in pair_id_set:
            refuse(
                TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                f"{path}.projection.pairs.endpoints[{relation_index}]",
                "projected member relation references a foreign account pair",
            )
    candidate_ids = tuple(id(pair.candidate_operation) for pair in account.pairs)
    if len(candidate_ids) != len(set(candidate_ids)):
        refuse(
            TimelineParentCompositionRefusalCode.PROCESS_JOIN,
            f"{path}.projection.pairs.endpoints",
            "projected sparse account repeats an accepted candidate occurrence",
        )
    final_ids = tuple(id(pair.final_operation) for pair in account.pairs)
    if len(final_ids) != len(set(final_ids)):
        refuse(
            TimelineParentCompositionRefusalCode.PROCESS_JOIN,
            f"{path}.projection.pairs.endpoints",
            "projected sparse account repeats a final operation occurrence",
        )
    if len(account.pairs) != len(execution.admission_accepted_operations) or len(account.pairs) != len(execution.emitted_operations):
        refuse(
            TimelineParentCompositionRefusalCode.PROCESS_JOIN,
            f"{path}.projection.population",
            "projected sparse account pair population does not cover accepted and final populations",
        )
    else:
        for index, pair in enumerate(account.pairs):
            pair_ok, pair_detail = _projected_sparse_operation_pair_holds(pair)
            if not pair_ok:
                refuse(
                    TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                    _projected_sparse_pair_refusal_path(
                        pair,
                        path=path,
                        index=index,
                    ),
                    pair_detail,
                )
            if pair.candidate_operation is not execution.admission_accepted_operations[index]:
                refuse(
                    TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                    f"{path}.projection.pairs[{index}].candidate",
                    "projected sparse pair candidate is not the exact accepted occurrence",
                )
            if pair.final_operation is not execution.emitted_operations[index]:
                refuse(
                    TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                    f"{path}.projection.pairs[{index}].final",
                    "projected sparse pair final is not the exact final occurrence",
                )
            if not any(
                pair.candidate_operation is operation
                for operation in execution.coalescence_input_operations
            ):
                refuse(
                    TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                    f"{path}.projection.pairs[{index}].candidate",
                    "projected sparse pair candidate is absent from original coalescence population",
                )
    for rejection_index, rejection in enumerate(execution.admission_rejections):
        if any(pair.candidate_operation is rejection.operation for pair in account.pairs):
            refuse(
                TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                f"{path}.projection.pairs.rejections[{rejection_index}]",
                "rejected candidate occurrence must not have a projected pair",
            )
    region_paths = tuple(region.storage_path for region in account.target_regions)
    for left_index, left in enumerate(region_paths):
        for right in region_paths[left_index + 1 :]:
            if _projected_sparse_paths_overlap(left, right):
                refuse(
                    TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                    f"{path}.projection.state_regions.overlap",
                    "projected sparse state target regions overlap",
                )
    attempted = account.attempted_state.to_ir_node()
    returned = account.returned_state.to_ir_node()
    before_apply = account.before_apply_state.to_ir_node()
    projected_removals: list[TimelineProjectedSparseAttributeRemoval] = []

    def retain_delta_removals(delta: TimelineProjectedSparseNodeDelta) -> None:
        projected_removals.extend(delta.removed_attributes)
        for child_delta in delta.child_deltas:
            retain_delta_removals(child_delta)

    for pair in account.pairs:
        delta = pair.payload_delta
        if type(delta) is TimelineProjectedSparseNodeDelta:
            retain_delta_removals(delta)

    def fixed_point_has_removed_value(node: IRNode) -> bool:
        if any(
            removal.name in node.attrs
            and node.attrs[removal.name] == removal.original_value
            for removal in projected_removals
        ):
            return True
        return any(fixed_point_has_removed_value(child) for child in node.children)

    if projected_removals and fixed_point_has_removed_value(before_apply):
        refuse(
            TimelineParentCompositionRefusalCode.PROCESS_JOIN,
            f"{path}.projection.state_regions.before_apply_fixed_point",
            "before-apply state contains a witnessed projected value and is not a neutral fixed point",
        )
    reconstructed = attempted
    for region_index, region in enumerate(account.target_regions):
        if id(region.operation_pair) not in pair_id_set:
            refuse(
                TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                f"{path}.projection.state_regions[{region_index}]",
                "projected sparse region references a foreign pair",
            )
            continue
        relation_matches = tuple(
            relation
            for relation in projected_relations
            if relation.operation_pair is region.operation_pair
        )
        if len(relation_matches) != 1:
            refuse(
                TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                f"{path}.projection.state_regions[{region_index}].operation_pair",
                "projected sparse region is not associated with exactly one projected member relation",
            )
            continue
        (relation,) = relation_matches
        try:
            canonical_path = tree_path_from_legal_address(
                region.operation_pair.candidate_operation.target
            )
        except (KeyError, TypeError, ValueError):
            refuse(
                TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                f"{path}.projection.state_regions[{region_index}].storage_path",
                "projected sparse region candidate target cannot be converted to a canonical storage path",
            )
            continue
        storage_root_prefix = relation.storage_root_prefix
        if storage_root_prefix is None:
            refuse(
                TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                f"{path}.projection.state_regions[{region_index}].storage_path",
                "projected sparse region lacks the original proved storage prefix",
            )
            continue
        expected_storage_path = storage_root_prefix + canonical_path
        if region.storage_path != expected_storage_path:
            refuse(
                TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                f"{path}.projection.state_regions[{region_index}].storage_path",
                "projected sparse region path differs from the original proved storage target",
            )
            continue
        attempted_node = _parent_member_emission_storage_path_node(
            attempted,
            storage_root_prefix=storage_root_prefix,
            canonical_path=canonical_path,
        )
        returned_node = _parent_member_emission_storage_path_node(
            returned,
            storage_root_prefix=storage_root_prefix,
            canonical_path=canonical_path,
        )
        before_node = _parent_member_emission_storage_path_node(
            before_apply,
            storage_root_prefix=storage_root_prefix,
            canonical_path=canonical_path,
        )
        if attempted_node is None or returned_node is None or before_node is None:
            refuse(
                TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                f"{path}.projection.state_regions[{region_index}].storage_path",
                "projected sparse state region is missing or ambiguous at a full snapshot",
            )
            continue
        if (
            region.before_node is None
            or region.attempted_node is None
            or region.returned_node is None
        ):
            refuse(
                TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                f"{path}.projection.state_regions[{region_index}].nodes",
                "projected sparse state region has an absent endpoint",
            )
            continue
        target_state = relation.member.exact_target_state
        if target_state is None or target_state.before_node is None:
            refuse(
                TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                f"{path}.projection.state_regions[{region_index}].before_node",
                "projected sparse region lacks the original member before endpoint",
            )
        elif region.before_node is not target_state.before_node:
            refuse(
                TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                f"{path}.projection.state_regions[{region_index}].before_node",
                "projected sparse region before endpoint is an equal foreign object",
            )
        if attempted_node != region.attempted_node or returned_node != region.returned_node or before_node != region.before_node:
            refuse(
                TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                f"{path}.projection.state_regions[{region_index}].nodes",
                "projected sparse state region endpoints differ from the actual snapshots",
            )
        pair = region.operation_pair
        if pair.candidate_operation.payload is None or pair.final_operation.payload is None:
            refuse(
                TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                f"{path}.projection.state_regions[{region_index}].payload",
                "projected sparse state region pair lacks payload endpoints",
            )
        else:
            if region.attempted_node is not pair.candidate_operation.payload:
                refuse(
                    TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                    f"{path}.projection.state_regions[{region_index}].attempted_node",
                    "attempted target node does not equal the landed candidate payload",
                )
            if region.returned_node is not pair.final_operation.payload:
                refuse(
                    TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                    f"{path}.projection.state_regions[{region_index}].returned_node",
                    "returned target node does not equal the final pair payload",
                )
        member_index = next(
            (
                index
                for index, member in enumerate(execution.applied_members)
                if member is relation.member
            ),
            None,
        )
        if member_index is None:
            refuse(
                TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                f"{path}.projection.state_regions[{region_index}].intervening_write",
                "projected sparse region member is absent from the applied sequence",
            )
        else:
            for later_member in execution.applied_members[member_index + 1 :]:
                receipt = later_member.write_receipt
                if receipt is None:
                    refuse(
                        TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                        f"{path}.projection.state_regions[{region_index}].intervening_write",
                        "a later applied member lacks its write receipt",
                    )
                    continue
                later_paths = (
                    *receipt.created_paths,
                    *receipt.replaced_paths,
                    *receipt.removed_paths,
                    *receipt.consumed_paths,
                    *receipt.placeholder_created_paths,
                    *receipt.placeholder_consumed_paths,
                    *(path_item for pair_item in receipt.renumbered_paths for path_item in pair_item),
                )
                canonical_target_path = canonical_path
                if any(
                    _projected_sparse_paths_overlap(region.storage_path, later_path)
                    or _projected_sparse_paths_overlap(canonical_target_path, later_path)
                    for later_path in later_paths
                ):
                    refuse(
                        TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                        f"{path}.projection.state_regions[{region_index}].intervening_write",
                        "a later applied member writes through a projected sparse target region",
                    )
        try:
            reconstructed = tree_ops.replace_at_required(
                reconstructed,
                region.storage_path,
                region.returned_node,
            )
        except (IndexError, KeyError, TypeError, ValueError):
            refuse(
                TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                f"{path}.projection.state_regions[{region_index}].storage_path",
                "projected sparse state region cannot be applied to the attempted snapshot",
            )
    if reconstructed != returned:
        refuse(
            TimelineParentCompositionRefusalCode.PROCESS_JOIN,
            f"{path}.projection.state_regions.returned_body",
            "projected sparse target regions do not reconstruct the actual returned full state",
        )
    nonidentity_pairs = tuple(pair for pair in account.pairs if pair.final_operation is not pair.candidate_operation)
    nonidentity_regions = tuple(region.operation_pair for region in account.target_regions)
    for pair in nonidentity_pairs:
        if sum(region_pair is pair for region_pair in nonidentity_regions) != 1:
            refuse(
                TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                f"{path}.projection.state_regions",
                "every non-identity projected pair must bind exactly one target region",
            )
    for pair in account.pairs:
        if pair.final_operation is pair.candidate_operation and any(region_pair is pair for region_pair in nonidentity_regions):
            refuse(
                TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                f"{path}.projection.state_regions",
                "identity projected pair must not claim a non-identity state region",
            )
    if not projected_relations and nonidentity_pairs:
        refuse(
            TimelineParentCompositionRefusalCode.PROCESS_JOIN,
            f"{path}.projection.pairs",
            "non-identity projected sparse pair requires a projected member relation",
        )


def _parent_member_emission_transport_agrees(
    *,
    normalized: LegalOperation,
    emitted: LegalOperation,
    member: TimelineParentAppliedMemberEvidence,
) -> tuple[bool, str]:
    """Require exact riders except proved payload and observed output labels."""

    if normalized.action is not emitted.action:
        return False, "emitted action differs from the normalized typed action"
    if normalized.target != emitted.target:
        return False, "emitted target differs from the normalized typed target"
    if emitted.sequence != member.apply_sequence:
        return False, "emitted sequence does not equal the actual member sequence"
    if not _parent_member_emission_operation_riders_agree(normalized, emitted):
        return False, "equality-excluded operation riders differ without a proved transport rule"
    if normalized.anchor != emitted.anchor:
        return False, "operation rider anchor changed without a proved transport rule"
    if normalized.destination != emitted.destination:
        return False, "operation rider destination changed without a proved transport rule"
    if normalized.source != emitted.source:
        return False, "operation rider source changed without a proved transport rule"
    if normalized.applicability != emitted.applicability:
        return False, "operation rider applicability changed without a proved transport rule"
    if normalized.text_patch != emitted.text_patch:
        return False, "operation rider text_patch changed without a proved transport rule"
    if normalized.witness_rule_id != emitted.witness_rule_id:
        return False, "operation rider witness_rule_id changed without a proved transport rule"
    if normalized.parse_witness != emitted.parse_witness:
        return False, "operation rider parse_witness changed without a proved transport rule"
    if normalized.scope_confidence != emitted.scope_confidence:
        return False, "operation rider scope_confidence changed without a proved transport rule"
    if normalized.move_destination != emitted.move_destination:
        return False, "operation rider move_destination changed without a proved transport rule"
    if normalized.raw_text != emitted.raw_text:
        return False, "operation rider raw_text changed without a proved transport rule"
    if normalized.execution_authorization != emitted.execution_authorization:
        return False, "operation rider execution_authorization changed without a proved transport rule"
    if normalized.target_version_dependency != emitted.target_version_dependency:
        return False, "operation rider target_version_dependency changed without a proved transport rule"
    if normalized.text_split != emitted.text_split:
        return False, "operation rider text_split changed without a proved transport rule"
    if normalized.parameter_update != emitted.parameter_update:
        return False, "operation rider parameter_update changed without a proved transport rule"
    if normalized.insert_order != emitted.insert_order:
        return False, "operation rider insert_order changed without a proved transport rule"
    if normalized.range_migration != emitted.range_migration:
        return False, "operation rider range_migration changed without a proved transport rule"
    if normalized.snapshot_ownership != emitted.snapshot_ownership:
        return False, "operation rider snapshot_ownership changed without a proved transport rule"
    unsupported_ok, unsupported_detail = _parent_member_emission_unsupported_riders_absent(
        normalized
    )
    if not unsupported_ok:
        return False, unsupported_detail
    unsupported_ok, unsupported_detail = _parent_member_emission_unsupported_riders_absent(
        emitted
    )
    if not unsupported_ok:
        return False, unsupported_detail
    return True, ""


def _parent_member_emission_unsupported_riders_absent(
    operation: LegalOperation,
) -> tuple[bool, str]:
    """Reject semantic riders the member-emission profile does not admit."""

    if operation.text_patch is not None:
        return False, "text_patch rider is unsupported for the member-emission profile"
    if operation.move_destination is not None:
        return False, "move_destination rider is unsupported for the member-emission profile"
    if operation.text_split is not None:
        return False, "text_split rider is unsupported for the member-emission profile"
    if operation.range_migration is not None:
        return False, "range_migration rider is unsupported for the member-emission profile"
    if operation.parameter_update is not None:
        return False, "parameter_update rider is unsupported for the member-emission profile"
    return True, ""


def _parent_member_emission_completeness_supported(
    witness: PayloadCompletenessWitness,
) -> bool:
    return (
        type(witness) is PayloadCompletenessWitness
        and witness.kind == "complete"
        and witness.tail_policy == "replace_if_target_scope_requires"
    )


def _parent_member_emission_exact_payload_holds(
    *,
    normalized: LegalOperation,
    emitted: LegalOperation,
    member: TimelineParentAppliedMemberEvidence,
    correspondence: ExactSectionPayloadCorrespondence,
) -> tuple[bool, str]:
    if not _parent_member_emission_completeness_supported(correspondence.payload_completeness):
        return False, "exact payload correspondence lacks the complete receiving completeness witness"
    target = member.exact_target_state
    if target is None or target.after_node is None:
        return False, "exact payload correspondence lacks the actual after target node"
    if normalized.payload is None or emitted.payload is None:
        return False, "exact payload correspondence requires both normalized and emitted payloads"
    if (
        normalized.payload != target.after_node
        or emitted.payload != target.after_node
        or normalized.payload != emitted.payload
    ):
        return False, "exact payload correspondence requires normalized, landed, and emitted payloads equal"
    if normalized.action not in (StructuralAction.INSERT, StructuralAction.REPLACE):
        return False, "exact payload profile admits only whole-section INSERT or REPLACE"
    if normalized.target.leaf_kind() != "section":
        return False, "exact payload profile requires a whole-section target"
    return True, ""


def _parent_member_emission_exact_subsection_payload_holds(
    *,
    normalized: LegalOperation,
    emitted: LegalOperation,
    member: TimelineParentAppliedMemberEvidence,
    correspondence: ExactSubsectionPayloadCorrespondence,
) -> tuple[bool, str]:
    if not _parent_member_emission_completeness_supported(correspondence.payload_completeness):
        return (
            False,
            "exact subsection payload correspondence lacks the complete receiving completeness witness",
        )
    target = member.exact_target_state
    if target is None or target.after_node is None:
        return False, "exact subsection payload correspondence lacks the actual after target node"
    if normalized.payload is None or emitted.payload is None:
        return (
            False,
            "exact subsection payload correspondence requires both normalized and emitted payloads",
        )
    if (
        normalized.payload != target.after_node
        or emitted.payload != target.after_node
        or normalized.payload != emitted.payload
    ):
        return (
            False,
            "exact subsection payload correspondence requires normalized, landed, and emitted payloads equal",
        )
    if normalized.action not in (StructuralAction.INSERT, StructuralAction.REPLACE):
        return False, "exact subsection payload profile admits only whole-subsection INSERT or REPLACE"
    if normalized.target.leaf_kind() != "subsection":
        return False, "exact subsection payload profile requires a whole-subsection target"
    return True, ""


def _parent_member_emission_unassigned_sparse_completeness_supported(
    witness: PayloadCompletenessWitness,
) -> bool:
    return (
        type(witness) is PayloadCompletenessWitness
        and witness.kind == "fragmentary"
        and witness.tail_policy == "preserve_unstated_tail"
    )


def _parent_member_emission_unassigned_sparse_sibling_preserve_holds(
    *,
    normalized: LegalOperation,
    emitted: LegalOperation,
    member: TimelineParentAppliedMemberEvidence,
    correspondence: UnassignedSparseSiblingPreserveCorrespondence,
    storage_root_prefix: TreePath | None,
) -> tuple[bool, str]:
    if not _parent_member_emission_unassigned_sparse_completeness_supported(
        correspondence.payload_completeness
    ):
        return (
            False,
            "unassigned sparse preserve correspondence lacks the fragmentary receiving witness",
        )
    if normalized.action is not StructuralAction.REPLACE:
        return False, "unassigned sparse preserve profile admits only REPLACE"
    if normalized.target.leaf_kind() != "subsection":
        return False, "unassigned sparse preserve profile requires a whole-subsection target"
    target = member.exact_target_state
    if (
        target is None
        or target.before_node is None
        or target.after_node is None
        or type(target.before_node) is not IRNode
        or type(target.after_node) is not IRNode
    ):
        return False, "unassigned sparse preserve correspondence lacks exact before/after nodes"
    if normalized.payload is None or emitted.payload is None:
        return False, "unassigned sparse preserve requires normalized and emitted payloads"
    if (
        normalized.payload != target.after_node
        or emitted.payload != target.after_node
        or normalized.payload != emitted.payload
    ):
        return (
            False,
            "unassigned sparse preserve requires normalized, landed, and emitted payloads equal",
        )
    from lawvm.core.ir_helpers import structural_subtree_hash

    if member.full_tree_before is None or member.full_tree_after is None:
        return False, "unassigned sparse preserve requires complete before/after trees"
    before_tree = member.full_tree_before.to_ir_node()
    after_tree = member.full_tree_after.to_ir_node()
    storage_ok, storage_detail = _parent_member_emission_storage_prefix_proves_subsection(
        normalized=normalized,
        member=member,
        storage_root_prefix=storage_root_prefix,
    )
    if not storage_ok:
        return False, storage_detail
    if storage_root_prefix is None:
        return False, "unassigned sparse preserve requires a proved storage root prefix"
    section_path = target.path[:-1]
    if not section_path or section_path[-1][0] != "section":
        return False, "unassigned sparse preserve requires a direct section child target"
    before_section = _parent_member_emission_storage_path_node(
        before_tree, storage_root_prefix=storage_root_prefix, canonical_path=section_path
    )
    after_section = _parent_member_emission_storage_path_node(
        after_tree, storage_root_prefix=storage_root_prefix, canonical_path=section_path
    )
    if before_section is None or after_section is None:
        return False, "unassigned sparse preserve section route is missing or ambiguous"
    # Derive the denominator from both snapshots, independently of proposed rows.
    # Compare positions as well as values: path-based diffs can erase reordering.
    if len(before_section.children) != len(after_section.children):
        return False, "unassigned sparse preserve section child population changed"
    sibling_paths: set[TreePath] = set()
    for before_child, after_child in zip(
        before_section.children, after_section.children, strict=True
    ):
        child_path = section_path + ((before_child.kind.value, before_child.label or ""),)
        if child_path == target.path:
            if before_child != target.before_node or after_child != target.after_node:
                return False, "unassigned sparse preserve target occurrence changed position"
            continue
        if before_child != after_child:
            return False, "unassigned sparse preserve non-target child changed value or order"
        if before_child.kind is IRNodeKind.SUBSECTION:
            if child_path in sibling_paths:
                return False, "unassigned sparse preserve sibling occurrence is ambiguous"
            sibling_paths.add(child_path)
    seen_tokens: set[str] = set()
    seen_paths: set[TreePath] = set()
    replaced_label = target.path[-1][1] if target.path else ""
    for row in correspondence.rows:
        if (
            row.enclosing_section_path != section_path
            or row.carried_canonical_path not in sibling_paths
            or row.carried_storage_path != storage_root_prefix + row.carried_canonical_path
        ):
            return False, "unassigned sparse preserve row is not an exact sibling storage binding"
        if row.slot_token in seen_tokens:
            return False, "unassigned sparse preserve row slot token repeats"
        seen_tokens.add(row.slot_token)
        if row.carried_canonical_path in seen_paths:
            return False, "unassigned sparse preserve carried path repeats"
        seen_paths.add(row.carried_canonical_path)
        if row.slot_token == replaced_label:
            return False, "unassigned sparse slot token must not equal the replaced subsection label"
        for tree, hash_value, label in (
            (before_tree, row.before_node_hash, "before"),
            (after_tree, row.after_node_hash, "after"),
        ):
            node = _parent_member_emission_storage_path_node(
                tree,
                storage_root_prefix=storage_root_prefix,
                canonical_path=row.carried_canonical_path,
            )
            if node is None:
                return (
                    False,
                    f"unassigned sparse preserve {label} carried route is missing or ambiguous",
                )
            if structural_subtree_hash(node) != hash_value:
                return (
                    False,
                    f"unassigned sparse preserve {label} carried node hash does not match the tree",
                )
    if seen_tokens != set(correspondence.leftover_tokens):
        return False, "unassigned sparse leftover token population does not match rows"
    if seen_paths != sibling_paths:
        return False, "unassigned sparse preserve rows do not close the tree sibling population"
    return True, ""


def _parent_member_emission_storage_prefix_proves_subsection(
    *,
    normalized: LegalOperation,
    member: TimelineParentAppliedMemberEvidence,
    storage_root_prefix: TreePath | None,
) -> tuple[bool, str]:
    if storage_root_prefix is None:
        return False, "member emission relation lacks a proved storage root prefix"
    if len(storage_root_prefix) > 1:
        return False, (
            "member emission storage prefix must be empty or one declared step"
        )
    target_state = member.exact_target_state
    if target_state is None:
        return False, "storage correspondence requires the exact target path state"
    if member.full_tree_before is None or member.full_tree_after is None:
        return False, "storage correspondence requires complete before/after trees"
    if normalized.action is not StructuralAction.REPLACE:
        return False, "storage correspondence admits only whole-subsection REPLACE"
    from lawvm.core.mutation_boundary import tree_path_from_legal_address

    typed_path = tree_path_from_legal_address(normalized.target)
    if (
        not typed_path
        or target_state.path != typed_path
        or normalized.target.special is not None
        or normalized.target.ordinals
        or normalized.target.root is not None
        or normalized.target.leaf_kind() != "subsection"
    ):
        return False, "storage correspondence requires an unqualified body subsection target"
    storage_path = storage_root_prefix + typed_path
    if storage_path[-len(typed_path) :] != typed_path:
        return False, "supplied storage path does not retain the exact canonical target suffix"
    before_tree = member.full_tree_before.to_ir_node()
    after_tree = member.full_tree_after.to_ir_node()
    before_node = _parent_member_emission_storage_path_node(
        before_tree,
        storage_root_prefix=storage_root_prefix,
        canonical_path=typed_path,
    )
    after_node = _parent_member_emission_storage_path_node(
        after_tree,
        storage_root_prefix=storage_root_prefix,
        canonical_path=typed_path,
    )
    if before_node is None or after_node is None:
        return False, (
            "supplied storage prefix has a missing, ambiguous, aliased, or "
            "non-literal normalized route at a full snapshot"
        )
    if before_node != target_state.before_node or after_node != target_state.after_node:
        return False, "proved storage target endpoints differ from the retained exact target values"
    return True, ""


def _parent_member_emission_unassigned_sparse_occupancy_and_complement_hold(
    *,
    normalized: LegalOperation,
    member: TimelineParentAppliedMemberEvidence,
    storage_root_prefix: TreePath | None,
    correspondence: UnassignedSparseSiblingPreserveCorrespondence,
) -> tuple[bool, str]:
    if member.full_tree_before is None or member.full_tree_after is None:
        return False, "member emission relation requires complete before/after trees"
    target_state = member.exact_target_state
    if target_state is None:
        return False, "member emission relation requires the exact target path state"
    from lawvm.core.mutation_boundary import (
        diff_ir_paths_identity_pruned,
        operation_storage_boundary_prefixes,
        partition_changed_paths,
        project_tree_paths_through_prefix,
        tree_path_from_legal_address,
    )

    before_tree = member.full_tree_before.to_ir_node()
    after_tree = member.full_tree_after.to_ir_node()
    typed_path = tree_path_from_legal_address(normalized.target)
    if target_state.path != typed_path:
        return False, "exact target path does not equal the normalized typed target"
    if normalized.action is not StructuralAction.REPLACE:
        return False, "unassigned sparse member emission storage correspondence admits only REPLACE"
    if normalized.target.leaf_kind() != "subsection":
        return False, "unassigned sparse occupancy requires a whole-subsection target"
    storage_ok, storage_detail = _parent_member_emission_storage_prefix_proves_subsection(
        normalized=normalized,
        member=member,
        storage_root_prefix=storage_root_prefix,
    )
    if not storage_ok:
        return False, storage_detail
    if storage_root_prefix is None:
        return False, "member emission relation lacks a proved storage root prefix"
    storage_path = storage_root_prefix + typed_path
    changed_paths = tuple(diff_ir_paths_identity_pruned(before_tree, after_tree))
    for row in correspondence.rows:
        if row.carried_storage_path in changed_paths:
            return False, "carried sibling subsection changed outside the replaced target"
        if row.carried_canonical_path == typed_path:
            return False, "carried preserve row must not name the replaced subsection target"
    outside = tuple(
        path
        for path in changed_paths
        if path != storage_path and not _path_starts_with(path, storage_path)
    )
    if outside:
        return False, "full-tree diff changes paths outside the proved storage target region"
    projection = project_tree_paths_through_prefix(
        changed_paths,
        storage_root_prefix,
        before=before_tree,
        after=after_tree,
    )
    if len(projection.projected_paths) + len(projection.unprojectable_paths) != len(
        changed_paths
    ):
        return False, "full-tree path projection does not account for every raw changed path"
    if projection.unprojectable_paths:
        return False, "full-tree path projection retains an unprojectable raw changed path"
    declared_prefixes = operation_storage_boundary_prefixes(normalized)
    if declared_prefixes != (typed_path,):
        return False, "whole-subsection REPLACE does not have the exact canonical target boundary"
    storage_prefixes = tuple(
        storage_root_prefix + prefix for prefix in declared_prefixes
    )
    boundary_partition = partition_changed_paths(changed_paths, storage_prefixes)
    if boundary_partition.unexplained_changed_paths:
        return False, "full-tree diff exceeds the canonical target boundary in storage coordinates"
    if member.migration_events:
        return False, "member emission profile admits no migration events"
    if member.boundary_disposition != "clear" or member.out_of_scope_paths:
        return False, "member emission profile requires a clear mutation boundary"
    return True, ""


def _parent_member_emission_carried_heading_holds(
    *,
    normalized: LegalOperation,
    emitted: LegalOperation,
    member: TimelineParentAppliedMemberEvidence,
    correspondence: CarriedSectionHeadingCorrespondence,
) -> tuple[bool, str]:
    if not _parent_member_emission_completeness_supported(correspondence.payload_completeness):
        return False, "carried heading correspondence lacks the complete receiving completeness witness"
    if normalized.action is not StructuralAction.REPLACE:
        return False, "carried heading profile admits only REPLACE"
    if normalized.target.leaf_kind() != "section":
        return False, "carried heading profile requires a whole-section target"
    target = member.exact_target_state
    if (
        target is None
        or target.before_node is None
        or target.after_node is None
        or type(target.before_node) is not IRNode
        or type(target.after_node) is not IRNode
    ):
        return False, "carried heading correspondence lacks exact before/after section nodes"
    before = target.before_node
    after = target.after_node
    if before.kind is not IRNodeKind.SECTION or after.kind is not IRNodeKind.SECTION:
        return False, "carried heading before/after targets must be sections"
    if normalized.payload is None or type(normalized.payload) is not IRNode:
        return False, "carried heading requires the normalized section payload"
    if any(child.kind is IRNodeKind.HEADING for child in normalized.payload.children):
        return False, "carried heading canonical payload must not retain a heading child"
    position = correspondence.heading_position
    if position >= len(before.children) or position >= len(after.children):
        return False, "carried heading position is outside the before/after children"
    before_headings = tuple(
        (index, child)
        for index, child in enumerate(before.children)
        if child.kind is IRNodeKind.HEADING
    )
    after_headings = tuple(
        (index, child)
        for index, child in enumerate(after.children)
        if child.kind is IRNodeKind.HEADING
    )
    if len(before_headings) != 1 or len(after_headings) != 1:
        return False, "carried heading profile requires exactly one heading before and after"
    if before_headings[0] != after_headings[0]:
        return False, "carried heading must be unchanged at the same position"
    if before_headings[0][0] != position or after_headings[0][0] != position:
        return False, "carried heading position does not match the unique heading child"
    num_indices = tuple(
        index for index, child in enumerate(after.children) if child.kind is IRNodeKind.NUM
    )
    if num_indices and position != num_indices[0] + 1:
        return False, "carried heading must sit immediately after NUM"
    # Compare the normalized payload to the after-section with only the carried
    # heading removed, without a generic IRNode reconstruction.
    expected_children = tuple(
        child for index, child in enumerate(after.children) if index != position
    )
    if (
        normalized.payload.kind != after.kind
        or normalized.payload.label != after.label
        or normalized.payload.text != after.text
        or normalized.payload.attrs != after.attrs
        or normalized.payload.children != expected_children
    ):
        return False, "removing only the carried heading does not recover the exact normalized payload"
    if emitted.payload != after:
        return False, "emitted payload must equal the actual after target including the carried heading"
    return True, ""


def _parent_member_emission_occupancy_and_complement_hold(
    *,
    normalized: LegalOperation,
    member: TimelineParentAppliedMemberEvidence,
    storage_root_prefix: TreePath | None,
) -> tuple[bool, str]:
    if member.full_tree_before is None or member.full_tree_after is None:
        return False, "member emission relation requires complete before/after trees"
    target_state = member.exact_target_state
    if target_state is None:
        return False, "member emission relation requires the exact target path state"
    from lawvm.core.mutation_boundary import (
        diff_ir_paths_identity_pruned,
        operation_storage_boundary_prefixes,
        partition_changed_paths,
        project_tree_paths_through_prefix,
        tree_path_from_legal_address,
    )

    before_tree = member.full_tree_before.to_ir_node()
    after_tree = member.full_tree_after.to_ir_node()
    typed_path = tree_path_from_legal_address(normalized.target)
    if target_state.path != typed_path:
        return False, "exact target path does not equal the normalized typed target"
    if storage_root_prefix is None:
        return False, "member emission relation lacks a proved storage root prefix"
    if normalized.action is not StructuralAction.REPLACE:
        return False, "member emission storage correspondence admits only whole-section REPLACE"
    if (
        normalized.target.special is not None
        or normalized.target.ordinals
        or normalized.target.root is not None
        or normalized.target.leaf_kind() != "section"
        or not typed_path
    ):
        return False, "member emission storage correspondence requires an unqualified body section target"
    before_node = target_state.before_node
    after_node = target_state.after_node
    if before_node is None or after_node is None:
        return False, "REPLACE occupancy requires presence before and after"
    storage_ok, storage_detail = _parent_member_emission_storage_prefix_proves(
        normalized=normalized,
        member=member,
        storage_root_prefix=storage_root_prefix,
    )
    if not storage_ok:
        return False, storage_detail
    changed_paths = tuple(diff_ir_paths_identity_pruned(before_tree, after_tree))
    storage_path = storage_root_prefix + typed_path
    outside = tuple(
        path
        for path in changed_paths
        if path != storage_path and not _path_starts_with(path, storage_path)
    )
    if outside:
        return False, "full-tree diff changes paths outside the proved storage target region"
    projection = project_tree_paths_through_prefix(
        changed_paths,
        storage_root_prefix,
        before=before_tree,
        after=after_tree,
    )
    if len(projection.projected_paths) + len(projection.unprojectable_paths) != len(
        changed_paths
    ):
        return False, "full-tree path projection does not account for every raw changed path"
    if projection.unprojectable_paths:
        return False, "full-tree path projection retains an unprojectable raw changed path"
    expected_projected_paths = tuple(
        path[len(storage_root_prefix) :]
        if _path_starts_with(path, storage_root_prefix)
        else path
        for path in changed_paths
    )
    if projection.projected_paths != expected_projected_paths:
        return False, "full-tree path projection does not preserve every ordered changed path"
    declared_prefixes = operation_storage_boundary_prefixes(normalized)
    if declared_prefixes != (typed_path,):
        return False, "whole-section REPLACE does not have the exact canonical target boundary"
    storage_prefixes = tuple(
        storage_root_prefix + prefix for prefix in declared_prefixes
    )
    boundary_partition = partition_changed_paths(changed_paths, storage_prefixes)
    if boundary_partition.unexplained_changed_paths:
        return False, "full-tree diff exceeds the canonical target boundary in storage coordinates"
    if member.migration_events:
        return False, "member emission profile admits no migration events"
    if member.boundary_disposition != "clear" or member.out_of_scope_paths:
        return False, "member emission profile requires a clear mutation boundary"
    return True, ""


def _parent_normalized_route_node(
    root: IRNode,
    path: TreePath,
    *,
    storage_root_prefix: TreePath = (),
) -> IRNode | None:
    """Join one supplied storage route when every admitted edge is unique and literal.

    Strict unique-literal walk is the default. Duplicate edges are admitted only
    when callers already supplied an exact one-step ``storage_root_prefix`` that
    is the leading step of ``path``. Complete-route uniqueness then selects the
    one literal occurrence; every legal suffix edge stays unique and literal.
    """

    from lawvm.core.tree_ops import find_all, normalized_label_key

    if not path:
        return root

    def strict_unique_literal_walk(
        start: IRNode,
        steps: TreePath,
    ) -> IRNode | None:
        frontier = (start,)
        for kind, label in steps:
            candidates = tuple(
                child
                for parent in frontier
                for child in parent.children
                if child.kind.value == kind
                and normalized_label_key(child.label)
                == normalized_label_key(label)
            )
            if len(candidates) != 1:
                return None
            (candidate,) = candidates
            if (candidate.kind.value, candidate.label or "") != (kind, label):
                return None
            frontier = (candidate,)
        return frontier[0]

    if storage_root_prefix == ():
        return strict_unique_literal_walk(root, path)

    if len(storage_root_prefix) != 1 or path[:1] != storage_root_prefix:
        return None

    strict = strict_unique_literal_walk(root, path)
    if strict is not None:
        return strict

    # Duplicate admission only at the already-declared one-step prefix.
    frontier = (root,)
    kind, label = storage_root_prefix[0]
    candidates = tuple(
        child
        for parent in frontier
        for child in parent.children
        if child.kind.value == kind
        and normalized_label_key(child.label)
        == normalized_label_key(label)
    )
    prefix_candidates = tuple(
        child
        for child in candidates
        if (child.kind.value, child.label or "") == (kind, label)
    )
    if len(prefix_candidates) < 2:
        return None
    final_kind, final_label = path[-1]
    all_paths = tuple(find_all(root, final_kind, final_label))
    literal_complete = tuple(
        candidate for candidate in all_paths if candidate == path
    )
    normalized_complete = tuple(
        candidate
        for candidate in all_paths
        if len(candidate) == len(path)
        and all(
            step_kind == wanted_kind
            and normalized_label_key(step_label)
            == normalized_label_key(wanted_label)
            for (step_kind, step_label), (wanted_kind, wanted_label) in zip(
                candidate, path, strict=True
            )
        )
    )
    if (
        len(literal_complete) != 1
        or len(normalized_complete) != 1
        or literal_complete[0] != path
        or normalized_complete[0] != path
    ):
        return None
    selected: IRNode | None = None
    for child in prefix_candidates:
        hosted = strict_unique_literal_walk(child, path[1:])
        if hosted is None:
            continue
        if selected is not None:
            return None
        selected = hosted
    return selected


def _parent_normalized_route_has_candidate_or_duplicate(
    root: IRNode,
    path: TreePath,
) -> bool:
    """Find direct aliases, including normalized-only and duplicate ancestors."""

    from lawvm.core.tree_ops import normalized_label_key

    frontier = (root,)
    for kind, label in path:
        candidates = tuple(
            child
            for parent in frontier
            for child in parent.children
            if child.kind.value == kind
            and normalized_label_key(child.label) == normalized_label_key(label)
        )
        if len(candidates) > 1:
            return True
        if not candidates:
            return False
        frontier = candidates
    return bool(frontier)


def _parent_member_emission_storage_path_node(
    root: IRNode,
    *,
    storage_root_prefix: TreePath,
    canonical_path: TreePath,
) -> IRNode | None:
    """Join one canonical receipt path to its unique full-tree storage route."""

    if storage_root_prefix and _parent_normalized_route_has_candidate_or_duplicate(
        root, canonical_path
    ):
        return None
    return _parent_normalized_route_node(
        root,
        storage_root_prefix + canonical_path,
        storage_root_prefix=storage_root_prefix,
    )


def _parent_member_emission_storage_prefix_proves(
    *,
    normalized: LegalOperation,
    member: TimelineParentAppliedMemberEvidence,
    storage_root_prefix: TreePath | None,
) -> tuple[bool, str]:
    """Prove one supplied prefix maps the canonical whole-section target."""

    if storage_root_prefix is None:
        return False, "member emission relation lacks a proved storage root prefix"
    if len(storage_root_prefix) > 1:
        return False, (
            "member emission storage prefix must be empty or one declared step"
        )
    target_state = member.exact_target_state
    if target_state is None:
        return False, "storage correspondence requires the exact target path state"
    if member.full_tree_before is None or member.full_tree_after is None:
        return False, "storage correspondence requires complete before/after trees"
    if normalized.action is not StructuralAction.REPLACE:
        return False, "storage correspondence admits only whole-section REPLACE"
    from lawvm.core.mutation_boundary import tree_path_from_legal_address

    typed_path = tree_path_from_legal_address(normalized.target)
    if (
        not typed_path
        or target_state.path != typed_path
        or normalized.target.special is not None
        or normalized.target.ordinals
        or normalized.target.root is not None
        or normalized.target.leaf_kind() != "section"
    ):
        return False, "storage correspondence requires an unqualified body section target"
    storage_path = storage_root_prefix + typed_path
    if storage_path[-len(typed_path) :] != typed_path:
        return False, "supplied storage path does not retain the exact canonical target suffix"
    before_tree = member.full_tree_before.to_ir_node()
    after_tree = member.full_tree_after.to_ir_node()
    before_node = _parent_member_emission_storage_path_node(
        before_tree,
        storage_root_prefix=storage_root_prefix,
        canonical_path=typed_path,
    )
    after_node = _parent_member_emission_storage_path_node(
        after_tree,
        storage_root_prefix=storage_root_prefix,
        canonical_path=typed_path,
    )
    if before_node is None or after_node is None:
        return False, (
            "supplied storage prefix has a missing, ambiguous, aliased, or "
            "non-literal normalized route at a full snapshot"
        )
    if before_node != target_state.before_node or after_node != target_state.after_node:
        return False, "proved storage target endpoints differ from the retained exact target values"
    return True, ""


def check_complete_section_replace_audit_refinement_relation(
    *,
    refinement: ObservedCompleteSectionReplaceAuditRefinement,
    before: IRNode,
    after: IRNode,
    refined_receipt: WriteReceipt,
    refined_audit: ObservedWriteAudit,
    storage_root_prefix: TreePath | None = None,
    enclosing_source_operation: LegalOperation | None = None,
) -> str | None:
    """Check the generic complete-section raw-to-target audit relation.

    Reconstructs the structural relation from the neutral member's retained
    inputs and the existing storage-prefix / path-node machinery. Returns
    ``None`` when the relation holds. Does not interpret FI ResolvedOp rules,
    recognizer tags, or wrapper conventions. Does not convert a physical
    violation into clean. Record presence alone is not admission.
    """

    from lawvm.core.mutation_boundary import (
        dedupe_tree_paths,
        diff_ir_paths_identity_pruned,
        partition_changed_paths,
        project_tree_paths_through_prefix,
        tree_path_from_legal_address,
    )

    if type(refinement) is not ObservedCompleteSectionReplaceAuditRefinement:
        return "refinement witness must be the exact complete-section record"
    if type(before) is not IRNode or type(after) is not IRNode:
        return "refinement endpoints must be exact IRNode trees"
    if type(refined_receipt) is not WriteReceipt:
        return "refined receipt must be exact WriteReceipt"
    if type(refined_audit) is not ObservedWriteAudit:
        return "refined audit must be exact ObservedWriteAudit"
    if storage_root_prefix is not None and type(storage_root_prefix) is not tuple:
        return "storage root prefix must be an exact TreePath or None"

    if (
        enclosing_source_operation is None
        or type(enclosing_source_operation) is not LegalOperation
    ):
        return (
            "complete-section refinement requires the enclosing member "
            "source_operation"
        )
    if refinement.original_operation is not enclosing_source_operation:
        return (
            "refinement original operation is not the enclosing member "
            "source_operation reference"
        )

    operation = refinement.original_operation
    if operation.action is not StructuralAction.REPLACE:
        return "complete-section refinement requires an exact REPLACE operation"
    payload = operation.payload
    if type(payload) is not IRNode or payload.kind is not IRNodeKind.SECTION:
        return "complete-section refinement requires an exact section payload"

    selected = refinement.refinement_selected_paths
    if len(selected) != 1 or not selected[0] or selected[0][-1][0] != "section":
        return "refinement-selected paths must be exactly one section target"
    selected_path = selected[0]
    operation_target = tree_path_from_legal_address(operation.target)
    if not operation_target:
        return "complete-section refinement requires a present operation target"
    if (
        len(selected_path) < len(operation_target)
        or selected_path[-len(operation_target) :] != operation_target
    ):
        return "refinement-selected target does not preserve the operation target suffix"

    producer = refinement.producer_observed_paths
    canonicalized = refinement.canonicalized_observed_paths
    if not producer:
        return "producer-observed paths are absent"
    if len(set(producer)) != len(producer):
        return "producer-observed paths omit or repeat coordinates"
    if not canonicalized:
        return "canonicalized observed paths are absent"

    physical_diff = dedupe_tree_paths(diff_ir_paths_identity_pruned(before, after))
    if dedupe_tree_paths(producer) != physical_diff:
        return (
            "producer source-witness projected diff must equal the complete "
            "physical diff before normalization"
        )

    prefix = () if storage_root_prefix is None else storage_root_prefix
    selected_storage_path = prefix + selected_path
    if any(
        len(path) <= len(selected_storage_path)
        or path[: len(selected_storage_path)] != selected_storage_path
        for path in producer
    ):
        return "producer-observed paths are not strict descendants of the selected section"

    projection = project_tree_paths_through_prefix(
        producer,
        prefix,
        before=before,
        after=after,
    )
    if projection.unprojectable_paths:
        return "canonicalized path projection retains unprojectable physical residue"
    if len(projection.projected_paths) != len(producer):
        return "canonicalized path projection omits or repeats physical coordinates"
    if projection.projected_paths != canonicalized:
        return (
            "canonicalized observed paths do not equal the ordered physical "
            "projection through the proved storage prefix"
        )

    before_target = _parent_member_emission_storage_path_node(
        before,
        storage_root_prefix=prefix,
        canonical_path=selected_path,
    )
    after_target = _parent_member_emission_storage_path_node(
        after,
        storage_root_prefix=prefix,
        canonical_path=selected_path,
    )
    if before_target is None or after_target is None:
        return "selected section endpoints are absent from the original trees"
    if after_target != payload:
        return "selected after-node does not equal the typed section payload"
    if (
        before_target.kind != after_target.kind
        or before_target.label != after_target.label
    ):
        return "selected section identity changed outside the REPLACE payload"

    partition = partition_changed_paths(physical_diff, (selected_storage_path,))
    if partition.unexplained_changed_paths:
        return "actual tree diff changes paths outside the selected section complement"
    if dedupe_tree_paths(partition.covered_changed_paths) != physical_diff:
        return "selected-section boundary and complete physical diff disagree"

    pre = refinement.pre_refinement_receipt
    if type(pre) is not WriteReceipt:
        return "pre-refinement receipt must be exact WriteReceipt"
    if pre.op_id != operation.op_id:
        return "pre-refinement receipt names a different original operation"
    if pre.action != "replace":
        return "pre-refinement receipt action is not the REPLACE recipe"
    if refined_receipt.action != "replace":
        return "refined receipt action is not the REPLACE recipe"
    if pre.helper != refined_receipt.helper:
        return "pre-to-final rewrite changed helper identity"
    if pre.source_anchor is not refined_receipt.source_anchor:
        return "pre-to-final rewrite changed source-anchor identity"
    if pre.bound_target_path != operation_target:
        return "pre-refinement bound target is not the original operation target"
    if pre.landed_primary_path != canonicalized[0]:
        return "pre-refinement landed path is not the first canonicalized descendant"
    if pre.replaced_paths != canonicalized:
        return (
            "pre-refinement replaced paths are not the checked canonicalized "
            "descendants"
        )
    if (
        pre.created_paths
        or pre.removed_paths
        or pre.consumed_paths
        or pre.placeholder_created_paths
        or pre.placeholder_consumed_paths
        or pre.renumbered_paths
    ):
        return "pre-refinement receipt carries unexpected footprint populations"
    if pre.pre_hashes or pre.post_hashes:
        return "pre-refinement receipt hash maps must remain empty"
    if pre.divergence_kind is not None:
        return (
            "pre-refinement divergence_kind must remain absent at the "
            "complete-section retention point"
        )
    if (
        pre.recovery_rule_ids
        or pre.migration_rule_ids
        or pre.fallback_rule_ids
        or refined_receipt.recovery_rule_ids
        or refined_receipt.migration_rule_ids
        or refined_receipt.fallback_rule_ids
    ):
        return (
            "complete-section refinement refuses unsupported recovery, "
            "migration, or fallback riders"
        )
    if (
        pre.recovery_rule_ids != refined_receipt.recovery_rule_ids
        or pre.migration_rule_ids != refined_receipt.migration_rule_ids
        or pre.fallback_rule_ids != refined_receipt.fallback_rule_ids
    ):
        return "pre-to-final rewrite changed rider populations or order"

    if refined_receipt.op_id != operation.op_id:
        return "refined receipt names a different original operation"
    if refined_audit.op_id != operation.op_id:
        return "refined audit names a different original operation"
    if refined_receipt.declared_footprint != selected:
        return "refined receipt footprint is not the refinement-selected section"
    if (
        refined_receipt.bound_target_path != selected_path
        or refined_receipt.landed_primary_path != selected_path
        or refined_receipt.replaced_paths != selected
    ):
        return "refined receipt paths are not the refinement-selected section"
    if refined_receipt.divergence_kind is not DivergenceKind.EXACT_MATCH:
        return (
            "refined receipt divergence_kind must be EXACT_MATCH after proved "
            "equal nonempty bound/landed paths and empty no-recovery riders"
        )

    if (
        refined_receipt.created_paths
        or refined_receipt.removed_paths
        or refined_receipt.consumed_paths
        or refined_receipt.placeholder_created_paths
        or refined_receipt.placeholder_consumed_paths
        or refined_receipt.renumbered_paths
    ):
        return "refined receipt carries unexpected footprint populations"

    # Rebuild both audits only after recipe and conservation proof.
    # An arbitrary receipt with a self-consistent rebuilt audit is not proof.
    rebuilt_physical = build_observed_write_audit(
        before,
        after,
        pre,
    )
    physical_detail = _parent_observed_write_audit_fields_disagree(
        rebuilt_physical,
        refinement.complete_physical_audit,
        account="complete physical",
    )
    if physical_detail is not None:
        return physical_detail

    expected_refined = build_observed_write_audit(
        before,
        after,
        refined_receipt,
        observed_paths=selected,
    )
    refined_detail = _parent_observed_write_audit_fields_disagree(
        expected_refined,
        refined_audit,
        account="refined",
    )
    if refined_detail is not None:
        return refined_detail
    if refinement.complete_physical_audit.audit_status == "violation" and (
        refined_audit.audit_status == "clean"
        and refinement.complete_physical_audit.observed_changed_paths
        == refined_audit.observed_changed_paths
    ):
        return "physical audit violation must remain distinct from the refined account"
    return None


def _parent_observed_write_audit_fields_disagree(
    expected: ObservedWriteAudit,
    actual: ObservedWriteAudit,
    *,
    account: str,
) -> str | None:
    """Compare every ObservedWriteAudit field after recipe proof."""

    if type(expected) is not ObservedWriteAudit or type(actual) is not ObservedWriteAudit:
        return f"{account} audit must be exact ObservedWriteAudit"
    field_pairs = (
        ("op_id", expected.op_id, actual.op_id),
        (
            "observed_changed_paths",
            expected.observed_changed_paths,
            actual.observed_changed_paths,
        ),
        (
            "receipt_declared_paths",
            expected.receipt_declared_paths,
            actual.receipt_declared_paths,
        ),
        ("undeclared_paths", expected.undeclared_paths, actual.undeclared_paths),
        (
            "unobserved_declared_paths",
            expected.unobserved_declared_paths,
            actual.unobserved_declared_paths,
        ),
        ("audit_status", expected.audit_status, actual.audit_status),
        ("matched_rule_ids", expected.matched_rule_ids, actual.matched_rule_ids),
    )
    for field_name, left, right in field_pairs:
        if left != right:
            if account == "complete physical":
                return (
                    "complete physical audit differs from an independent "
                    f"full-tree rebuild ({field_name})"
                )
            return (
                "refined audit fields do not equal the checked complete-section "
                f"relation ({field_name})"
            )
    return None


def _path_starts_with(
    path: tuple[tuple[str, str], ...],
    prefix: tuple[tuple[str, str], ...],
) -> bool:
    return len(path) >= len(prefix) and path[: len(prefix)] == prefix


def _path_is_prefix(
    prefix: tuple[tuple[str, str], ...],
    path: tuple[tuple[str, str], ...],
) -> bool:
    return _path_starts_with(path, prefix)


def _parent_influence_only_source_negative_is_proven(
    terminal: TimelineParentCompositionProcessTerminal,
    *,
    parent_id: str,
) -> bool:
    """Prove influence-only source-negative custody without a successful wave.

    Admits UNRESOLVED terminals that retain sole source-compilation history
    influence, omit process/execution rails, and conserve an unchanged returned
    body. Does not qualify EMPTY_CAPTURE or other unresolved member-emission
    accounts as a successful ordinary relation.
    """

    if type(terminal) is not TimelineParentUnresolvedProcessTerminal:
        return False
    account = terminal.source_compilation_history_account
    if (
        account is None
        or type(account) is not TimelineCheckedTransitionHistoryInputAccount
        or account.influence_count < 1
        or account.source_compilation_provenance is None
        or account.affected_work_id != parent_id
        or account.affecting_work_id != terminal.source_work_id
    ):
        return False
    if (
        terminal.expected_source_wave is not None
        or terminal.checked_wave_evidence is not None
        or terminal.process_evidence_present
        or terminal.execution_evidence is not None
        or terminal.rollback_present
    ):
        return False
    if terminal.returned_state is None or terminal.returned_revision is None:
        return False
    if (
        terminal.returned_state.to_ir_node() != terminal.input_state.to_ir_node()
        or terminal.returned_revision != terminal.input_revision
    ):
        return False
    # Caller source-formula request presence is observer accounting only; it
    # must not block influence-only source-negative admission.
    return not any(
        (
            terminal.operations,
            terminal.write_receipts,
            terminal.write_audits,
            terminal.temporal_events,
            terminal.migration_events,
            terminal.mutation_events,
            terminal.attempted_write_receipts,
            terminal.attempted_write_audits,
            terminal.attempted_temporal_events,
            terminal.attempted_migration_events,
            terminal.attempted_mutation_events,
        )
    )


def _parent_empty_ordinary_process_rails_are_proven(
    terminal: TimelineParentCompositionProcessTerminal,
    execution: TimelineParentProcessExecutionEvidence,
) -> bool:
    """Prove empty ordinary process/apply/admission rails for one terminal."""

    if (
        not is_timeline_parent_process_terminal(terminal)
        or type(execution) is not TimelineParentProcessExecutionEvidence
        or not terminal.process_evidence_present
        or terminal.process_initial_state is None
        or terminal.process_before_apply_state is None
        or terminal.process_before_apply_revision is None
        or terminal.process_attempted_state is None
        or terminal.process_attempted_revision is None
        or terminal.process_returned_state is None
        or terminal.process_returned_revision is None
        or terminal.returned_state is None
        or terminal.returned_revision is None
        or terminal.rollback_present
        or execution.unresolved_member_emission_population is not None
    ):
        return False
    if (
        terminal.process_initial_state.to_ir_node()
        != terminal.input_state.to_ir_node()
        or terminal.process_attempted_state.to_ir_node()
        != terminal.process_before_apply_state.to_ir_node()
        or terminal.process_returned_state.to_ir_node()
        != terminal.process_attempted_state.to_ir_node()
        or terminal.returned_state.to_ir_node()
        != terminal.process_returned_state.to_ir_node()
        or terminal.process_attempted_revision
        != terminal.process_before_apply_revision
        or terminal.process_returned_revision != terminal.process_attempted_revision
        or terminal.returned_revision != terminal.process_returned_revision
    ):
        return False
    return not any(
        (
            execution.resolved_source_operations,
            execution.applied_members,
            execution.coalescence_input_operations,
            execution.coalesced_candidate_operations,
            execution.admission_input_operations,
            execution.admission_accepted_operations,
            execution.admission_rejections,
            execution.emitted_operations,
            execution.member_emission_relations,
            terminal.operations,
            terminal.write_receipts,
            terminal.write_audits,
            terminal.temporal_events,
            terminal.migration_events,
            terminal.mutation_events,
            terminal.attempted_write_receipts,
            terminal.attempted_write_audits,
            terminal.attempted_temporal_events,
            terminal.attempted_migration_events,
            terminal.attempted_mutation_events,
        )
    )


def _parent_checked_empty_ordinary_interval_is_proven(
    terminal: TimelineParentCompositionProcessTerminal | None,
    execution: TimelineParentProcessExecutionEvidence,
) -> bool:
    """Prove an empty ordinary interval after a retained checked transition."""

    if (
        terminal is None
        or type(terminal) is not TimelineParentCheckedProcessTerminal
        or terminal.expected_source_wave is None
        or terminal.checked_wave_evidence is None
    ):
        return False
    if not _parent_empty_ordinary_process_rails_are_proven(terminal, execution):
        return False

    wave = terminal.checked_wave_evidence
    if (
        terminal.process_before_apply_state is None
        or terminal.returned_state is None
    ):
        return False
    return (
        wave.process_pre_state_root == terminal.input_state.snapshot_root
        and wave.process_pre_revision == terminal.input_revision
        and wave.process_post_state_root
        == terminal.process_before_apply_state.snapshot_root
        and wave.process_post_revision == terminal.process_before_apply_revision
        and wave.process_post_state_root == terminal.returned_state.snapshot_root
        and wave.process_post_revision == terminal.returned_revision
    )


def _parent_zero_output_empty_ordinary_interval_is_proven(
    terminal: TimelineParentCompositionProcessTerminal | None,
    execution: TimelineParentProcessExecutionEvidence,
) -> bool:
    """Prove an empty ordinary interval for a ZERO_OUTPUT process terminal.

    Admits empty rails without inventing EMPTY_CAPTURE. Does not qualify
    unchecked ORDINARY emptiness or unresolved member-emission accounts.
    """

    if (
        terminal is None
        or type(terminal) is not TimelineParentZeroOutputProcessTerminal
        or terminal.expected_source_wave is not None
        or terminal.checked_wave_evidence is not None
    ):
        return False
    if not _parent_empty_ordinary_process_rails_are_proven(terminal, execution):
        return False
    if (
        terminal.process_before_apply_state is None
        or terminal.returned_state is None
    ):
        return False
    return (
        terminal.process_before_apply_state.to_ir_node()
        == terminal.input_state.to_ir_node()
        and terminal.process_before_apply_revision == terminal.input_revision
        and terminal.returned_state.to_ir_node() == terminal.input_state.to_ir_node()
        and terminal.returned_revision == terminal.input_revision
    )


def check_timeline_parent_member_emission_relations(
    execution: TimelineParentProcessExecutionEvidence,
    *,
    path: str,
    refuse: Callable[[TimelineParentCompositionRefusalCode, str, str], None],
    terminal: TimelineParentCompositionProcessTerminal | None = None,
) -> None:
    """Canonical ordinary member-to-emission receiving owner.

    Binds complete ordered original source/member/emission relations, riders,
    exact emitted payload to the actual retained target, and full-tree
    complement. Representation differences require the declared typed
    correspondence and its independently checked structural evidence.
    """

    if type(execution) is not TimelineParentProcessExecutionEvidence:
        raise TypeError("member emission checker requires exact process execution evidence")
    relations = tuple(
        (relation_index, relation)
        for relation_index, relation in enumerate(execution.member_emission_relations)
        if type(relation) is TimelineParentMemberEmissionRelation
    )
    projected_relations = tuple(
        (relation_index, relation)
        for relation_index, relation in enumerate(execution.member_emission_relations)
        if type(relation) is TimelineParentProjectedSparseMemberEmissionRelation
    )
    unresolved = execution.unresolved_member_emission_population
    joined_all_members_by_relation: list[tuple[int, TimelineParentAppliedMemberEvidence]] = []
    joined_all_candidates_by_relation: list[tuple[int, LegalOperation]] = []
    joined_all_finals_by_relation: list[tuple[int, LegalOperation]] = []
    for relation_index, relation in projected_relations:
        relation_result = _check_projected_sparse_member_relation(
            relation,
            execution,
            relation_path=f"{path}.member_emission_relations[{relation_index}]",
            refuse=refuse,
        )
        member = relation_result.member
        candidate = relation_result.candidate_operation
        final = relation_result.final_operation
        if member is not None and candidate is not None and final is not None:
            joined_all_members_by_relation.append((relation_index, member))
            joined_all_candidates_by_relation.append((relation_index, candidate))
            joined_all_finals_by_relation.append((relation_index, final))
    for relation_index, relation in relations:
        relation_path = f"{path}.member_emission_relations[{relation_index}]"
        member_matches = tuple(
            member for member in execution.applied_members if member is relation.member
        )
        if len(member_matches) != 1:
            refuse(
                TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                f"{relation_path}.member",
                "member emission relation member is missing or ambiguously repeated",
            )
            continue
        emission_matches = tuple(
            operation
            for operation in execution.coalescence_input_operations
            if operation is relation.emitted_operation
        )
        if len(emission_matches) != 1:
            refuse(
                TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                f"{relation_path}.emitted_operation",
                "member emission relation emitted operation is missing or ambiguous in coalescence input",
            )
            continue
        process_emission_matches = tuple(
            operation
            for operation in execution.emitted_operations
            if operation is relation.emitted_operation
        )
        if len(process_emission_matches) != 1:
            refuse(
                TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                f"{relation_path}.emitted_operation",
                "member emission relation emitted operation is missing or ambiguous in process emissions",
            )
            continue
        joined_all_members_by_relation.append((relation_index, relation.member))
        joined_all_candidates_by_relation.append((relation_index, relation.emitted_operation))
        joined_all_finals_by_relation.append((relation_index, relation.emitted_operation))
        member = relation.member
        normalized = member.normalized_operation
        source = member.source_operation
        emitted = relation.emitted_operation
        if normalized is None or source is None:
            refuse(
                TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                f"{relation_path}.operations",
                "member emission relation lacks source or normalized LegalOperation",
            )
            continue
        if source != normalized:
            refuse(
                TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                f"{relation_path}.source_to_normalized",
                "member emission profile requires source and normalized LegalOperation values to agree",
            )
            continue
        if not _parent_member_emission_operation_riders_agree(source, normalized):
            refuse(
                TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                f"{relation_path}.source_to_normalized.excluded_riders",
                "equality-excluded operation riders differ on source-to-normalized without a proved transport rule",
            )
            continue
        unsupported_ok, unsupported_detail = _parent_member_emission_unsupported_riders_absent(
            source
        )
        if not unsupported_ok:
            refuse(
                TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                f"{relation_path}.source_to_normalized.unsupported_riders",
                unsupported_detail,
            )
            continue
        transport_ok, transport_detail = _parent_member_emission_transport_agrees(
            normalized=normalized,
            emitted=emitted,
            member=member,
        )
        if not transport_ok:
            refuse(
                TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                f"{relation_path}.transport",
                transport_detail,
            )
            continue
        correspondence = relation.payload_correspondence
        if type(correspondence) is ExactSectionPayloadCorrespondence:
            ok, detail = _parent_member_emission_exact_payload_holds(
                normalized=normalized,
                emitted=emitted,
                member=member,
                correspondence=correspondence,
            )
        elif type(correspondence) is ExactSubsectionPayloadCorrespondence:
            ok, detail = _parent_member_emission_exact_subsection_payload_holds(
                normalized=normalized,
                emitted=emitted,
                member=member,
                correspondence=correspondence,
            )
        elif type(correspondence) is CarriedSectionHeadingCorrespondence:
            ok, detail = _parent_member_emission_carried_heading_holds(
                normalized=normalized,
                emitted=emitted,
                member=member,
                correspondence=correspondence,
            )
        elif type(correspondence) is UnassignedSparseSiblingPreserveCorrespondence:
            ok, detail = _parent_member_emission_unassigned_sparse_sibling_preserve_holds(
                normalized=normalized,
                emitted=emitted,
                member=member,
                correspondence=correspondence,
                storage_root_prefix=relation.storage_root_prefix,
            )
        else:
            ok, detail = False, "payload correspondence variant is unsupported"
        if not ok:
            refuse(
                TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                f"{relation_path}.payload_correspondence",
                detail,
            )
            continue
        if type(correspondence) is UnassignedSparseSiblingPreserveCorrespondence:
            occupancy_ok, occupancy_detail = (
                _parent_member_emission_unassigned_sparse_occupancy_and_complement_hold(
                    normalized=normalized,
                    member=member,
                    storage_root_prefix=relation.storage_root_prefix,
                    correspondence=correspondence,
                )
            )
        else:
            occupancy_ok, occupancy_detail = _parent_member_emission_occupancy_and_complement_hold(
                normalized=normalized,
                member=member,
                storage_root_prefix=relation.storage_root_prefix,
            )
        if not occupancy_ok:
            refuse(
                TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                f"{relation_path}.occupancy",
                occupancy_detail,
            )
            continue
        if member.write_receipt is None or member.write_audit is None:
            refuse(
                TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                f"{relation_path}.receipt_audit",
                "member emission relation requires the original receipt and audit",
            )
            continue
        if member.exact_target_state is None:
            refuse(
                TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                f"{relation_path}.exact_target_state",
                "member emission relation requires the exact target path state",
            )
            continue
        if member.write_receipt.action != normalized.action.value:
            refuse(
                TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                f"{relation_path}.write_receipt.action",
                "receipt action differs from the normalized typed operation",
            )
            continue
        if member.write_receipt.bound_target_path != member.exact_target_state.path:
            refuse(
                TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                f"{relation_path}.write_receipt.target",
                "receipt bound path differs from the exact target path",
            )
            continue
        if member.write_receipt.landed_primary_path != member.exact_target_state.path:
            refuse(
                TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                f"{relation_path}.write_receipt.landed_target",
                "receipt landed path differs from the exact target path",
            )
            continue
    if relations or projected_relations:
        # Order/multiplicity after occurrence joins: relations must preserve
        # applied-member order and coalescence-input order among joined rows.
        # Compare length and same REFERENCE after unique joins — never value
        # equality, which erases equal-valued distinct occurrence reversals.
        ordered_members = tuple(
            member
            for _relation_index, member in sorted(
                joined_all_members_by_relation,
                key=lambda row: row[0],
            )
        )
        ordered_candidates = tuple(
            operation
            for _relation_index, operation in sorted(
                joined_all_candidates_by_relation,
                key=lambda row: row[0],
            )
        )
        ordered_finals = tuple(
            operation
            for _relation_index, operation in sorted(
                joined_all_finals_by_relation,
                key=lambda row: row[0],
            )
        )
        expected_members = tuple(
            member
            for member in execution.applied_members
            if any(member is joined for joined in ordered_members)
        )
        if len(ordered_members) != len(expected_members) or not all(
            left is right
            for left, right in zip(ordered_members, expected_members, strict=True)
        ):
            refuse(
                TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                f"{path}.member_emission_relations.order",
                "member emission relation order does not preserve applied-member occurrence order",
            )
        expected_coalescence = tuple(
            operation
            for operation in execution.coalescence_input_operations
            if any(operation is joined for joined in ordered_candidates)
        )
        if len(ordered_candidates) != len(expected_coalescence) or not all(
            left is right
            for left, right in zip(ordered_candidates, expected_coalescence, strict=True)
        ):
            refuse(
                TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                f"{path}.member_emission_relations.emission_order",
                "member emission relation order does not preserve coalescence-input occurrence order",
            )
        expected_process_emissions = tuple(
            operation
            for operation in execution.emitted_operations
            if any(operation is joined for joined in ordered_finals)
        )
        if len(ordered_finals) != len(expected_process_emissions) or not all(
            left is right
            for left, right in zip(
                ordered_finals, expected_process_emissions, strict=True
            )
        ):
            refuse(
                TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                f"{path}.member_emission_relations.process_emission_order",
                "member emission relation order does not preserve process-emitted occurrence order",
            )
    joined_all_members = tuple(
        member
        for _relation_index, member in sorted(
            joined_all_members_by_relation,
            key=lambda row: row[0],
        )
    )
    joined_all_candidates = tuple(
        operation
        for _relation_index, operation in sorted(
            joined_all_candidates_by_relation,
            key=lambda row: row[0],
        )
    )
    joined_all_finals = tuple(
        operation
        for _relation_index, operation in sorted(
            joined_all_finals_by_relation,
            key=lambda row: row[0],
        )
    )
    unmatched_members = tuple(
        member
        for member in execution.applied_members
        if not any(member is joined for joined in joined_all_members)
    )
    unmatched_coalescence = tuple(
        operation
        for operation in execution.coalescence_input_operations
        if not any(operation is joined for joined in joined_all_candidates)
    )
    unmatched_emitted = tuple(
        operation
        for operation in execution.emitted_operations
        if not any(operation is joined for joined in joined_all_finals)
    )
    if not relations and not projected_relations:
        # Empty or otherwise uncovered populations are not a successful
        # coverage proof; retain any unresolved account and still block.
        # Reverse coverage of emitted_operations is included: a nonempty
        # emitted-only population without members/coalescence/relations/
        # account must refuse here, not fall through as bare success.
        if unresolved is None:
            if (
                execution.applied_members
                or execution.coalescence_input_operations
                or execution.emitted_operations
            ):
                refuse(
                    TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                    f"{path}.unresolved_member_emission_population",
                    "nonempty member or emission population lacks relations and a typed unresolved account",
                )
            elif not (
                _parent_checked_empty_ordinary_interval_is_proven(
                    terminal,
                    execution,
                )
                or _parent_zero_output_empty_ordinary_interval_is_proven(
                    terminal,
                    execution,
                )
            ):
                refuse(
                    TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                    f"{path}.unresolved_member_emission_population",
                    "empty member and emission populations require a typed unresolved account unless the checked or zero-output source proves its complete empty ordinary interval",
                )
        else:
            if not (
                len(unresolved.applied_members) == len(execution.applied_members)
                and all(
                    left is right
                    for left, right in zip(
                        unresolved.applied_members,
                        execution.applied_members,
                        strict=True,
                    )
                )
            ):
                refuse(
                    TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                    f"{path}.unresolved_member_emission_population.applied_members",
                    "unresolved account must retain the full original applied-member population",
                )
            if not (
                len(unresolved.coalescence_input_operations)
                == len(execution.coalescence_input_operations)
                and all(
                    left is right
                    for left, right in zip(
                        unresolved.coalescence_input_operations,
                        execution.coalescence_input_operations,
                        strict=True,
                    )
                )
            ):
                refuse(
                    TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                    f"{path}.unresolved_member_emission_population.coalescence_input_operations",
                    "unresolved account must retain the full coalescence-input population",
                )
            if not (
                len(unresolved.emitted_operations) == len(execution.emitted_operations)
                and all(
                    left is right
                    for left, right in zip(
                        unresolved.emitted_operations,
                        execution.emitted_operations,
                        strict=True,
                    )
                )
            ):
                refuse(
                    TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                    f"{path}.unresolved_member_emission_population.emitted_operations",
                    "unresolved account must retain the full emitted population",
                )
            refuse(
                TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                f"{path}.unresolved_member_emission_population",
                "member-emission population remains unqualified; "
                "the retained unresolved account does not admit a successful relation",
            )
    elif unmatched_members or unmatched_coalescence or unmatched_emitted:
        if unresolved is None:
            refuse(
                TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                f"{path}.unresolved_member_emission_population",
                "unmatched member or emission population lacks a typed unresolved account",
            )
        else:
            if not (
                len(unresolved.applied_members) == len(execution.applied_members)
                and all(
                    left is right
                    for left, right in zip(
                        unresolved.applied_members,
                        execution.applied_members,
                        strict=True,
                    )
                )
            ):
                refuse(
                    TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                    f"{path}.unresolved_member_emission_population.applied_members",
                    "unresolved account must retain the full original applied-member population",
                )
            if not (
                len(unresolved.coalescence_input_operations)
                == len(execution.coalescence_input_operations)
                and all(
                    left is right
                    for left, right in zip(
                        unresolved.coalescence_input_operations,
                        execution.coalescence_input_operations,
                        strict=True,
                    )
                )
            ):
                refuse(
                    TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                    f"{path}.unresolved_member_emission_population.coalescence_input_operations",
                    "unresolved account must retain the full coalescence-input population",
                )
            if not (
                len(unresolved.emitted_operations) == len(execution.emitted_operations)
                and all(
                    left is right
                    for left, right in zip(
                        unresolved.emitted_operations,
                        execution.emitted_operations,
                        strict=True,
                    )
                )
            ):
                refuse(
                    TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                    f"{path}.unresolved_member_emission_population.emitted_operations",
                    "unresolved account must retain the full emitted population",
                )
            refuse(
                TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                f"{path}.unresolved_member_emission_population",
                "unmatched member or emission population remains unqualified; "
                "the retained unresolved account does not admit the missing relation",
            )
    if unresolved is not None and (relations or projected_relations) and not (
        unmatched_members or unmatched_coalescence or unmatched_emitted
    ):
        # Relations already cover the populations; an unresolved account must
        # not silently claim a competing complement.
        refuse(
            TimelineParentCompositionRefusalCode.PROCESS_JOIN,
            f"{path}.unresolved_member_emission_population",
            "unresolved member-emission account is present after a complete qualified join",
        )


def check_timeline_parent_composition_receiving(
    receiving_input: TimelineParentCompositionReceivingInput,
    *,
    actual_base: IRStatute,
    actual_input_account: TimelineCompilationInputAccount,
    actual_operations: tuple[LegalOperation, ...] | None = None,
    actual_temporal_events: tuple[TemporalEvent, ...] | None = None,
    actual_migration_events: tuple[MigrationEvent, ...] | None = None,
    actual_authority_context: BranchContext | None = None,
    actual_authorizations: tuple[ExecutionAuthorization, ...] | None = None,
    actual_base_date: str | None = None,
    actual_base_enacted_date: str | None = None,
    actual_label_normalization_policy_id: str | None = None,
    actual_checked_history_composition: TimelineCheckedHistoryComposition | None = None,
    actual_checked_history_expected_population: (
        TimelineCheckedHistoryCompositionExpectedPopulation | None
    ) = None,
    actual_ordinary_history_composition: TimelineOrdinaryHistoryComposition | None = None,
    actual_ordinary_history_expected_population: (
        TimelineOrdinaryHistoryCompositionExpectedPopulation | None
    ) = None,
    _input_account_root: Callable[[TimelineCompilationInputAccount], str] = (
        TimelineCompilationInputAccount.account_root.fget
    ),
    _temporal_event_occurrence_root: Callable[[TemporalEvent], str] = (
        timeline_temporal_event_occurrence_root
    ),
) -> TimelineParentCompositionCheckResult:
    """Independently refuse unsupported parent custody before timeline writes."""

    if type(receiving_input) is not TimelineParentCompositionReceivingInput:
        raise TypeError("Core parent receiver requires exact neutral custody")
    if type(actual_base) is not IRStatute:
        raise TypeError("Core parent receiver requires the actual compiler base")
    if type(actual_input_account) is not TimelineCompilationInputAccount:
        raise TypeError("Core parent receiver requires the actual compiler input account")
    actual_populations = (
        ("operations", actual_operations, LegalOperation),
        ("temporal_events", actual_temporal_events, TemporalEvent),
        ("migration_events", actual_migration_events, MigrationEvent),
        ("authorizations", actual_authorizations, ExecutionAuthorization),
    )
    for name, population, member_type in actual_populations:
        if population is not None and (
            type(population) is not tuple
            or any(type(row) is not member_type for row in population)
        ):
            raise TypeError(f"Core parent receiver requires exact actual {name}")
    if actual_authority_context is not None and type(actual_authority_context) is not BranchContext:
        raise TypeError("Core parent receiver requires the exact actual authority context")
    if actual_base_date is not None and type(actual_base_date) is not str:
        raise TypeError("Core parent receiver base date must be exact text")
    if actual_base_enacted_date is not None and type(actual_base_enacted_date) is not str:
        raise TypeError("Core parent receiver enacted date must be exact text")
    if actual_label_normalization_policy_id is not None and type(
        actual_label_normalization_policy_id
    ) is not str:
        raise TypeError("Core parent receiver normalization policy must be exact text")
    if (actual_checked_history_composition is None) != (
        actual_checked_history_expected_population is None
    ):
        raise ValueError("Core parent receiver composition and expectation must join")
    if (actual_ordinary_history_composition is None) != (
        actual_ordinary_history_expected_population is None
    ):
        raise ValueError("Core parent receiver ordinary composition and expectation must join")
    if (actual_checked_history_composition is not None) and (
        actual_ordinary_history_composition is not None
    ):
        raise ValueError("Core parent receiver cannot combine checked and ordinary composition")
    if actual_checked_history_composition is not None and type(
        actual_checked_history_composition
    ) is not TimelineCheckedHistoryComposition:
        raise TypeError("Core parent receiver composition must be exact")
    if actual_checked_history_expected_population is not None and type(
        actual_checked_history_expected_population
    ) is not TimelineCheckedHistoryCompositionExpectedPopulation:
        raise TypeError("Core parent receiver expected population must be exact")
    actual_ops = actual_operations if actual_operations is not None else ()
    actual_events = (
        actual_temporal_events if actual_temporal_events is not None else ()
    )
    actual_migrations = (
        actual_migration_events if actual_migration_events is not None else ()
    )
    actual_auths = actual_authorizations if actual_authorizations is not None else ()
    findings: list[TimelineParentCompositionRefusalFinding] = []

    def refuse(
        code: TimelineParentCompositionRefusalCode,
        path: str,
        detail: str,
    ) -> None:
        findings.append(
            TimelineParentCompositionRefusalFinding(
                code=code,
                path=path,
                detail=detail[:400],
            )
        )

    population = receiving_input.expected_population
    slots = population.source_slots
    terminals = receiving_input.source_terminals
    if len(slots) != len(terminals):
        refuse(
            TimelineParentCompositionRefusalCode.SOURCE_POPULATION_CARDINALITY,
            "source_terminals",
            "actual source terminal count differs from the separate selected-plan population",
        )
    selected_ids = tuple(slot.source_work_id for slot in slots)
    terminal_ids = tuple(terminal.source_work_id for terminal in terminals)
    if selected_ids != terminal_ids or len(selected_ids) != len(set(selected_ids)):
        refuse(
            TimelineParentCompositionRefusalCode.SOURCE_POPULATION_ORDER,
            "source_terminals.source_work_id",
            "actual source order, multiplicity, or identity differs from the frozen population",
        )
    if population.parent_id != actual_base.statute_id:
        refuse(
            TimelineParentCompositionRefusalCode.COMPILER_BASE,
            "compiler_base.statute_id",
            "the selected parent subject differs from the actual compiler base",
        )
    if (
        receiving_input.finalization.replay_mode != population.replay_mode
        or receiving_input.finalization.normalize_replay_text
        != population.normalize_replay_text
    ):
        refuse(
            TimelineParentCompositionRefusalCode.REPLAY_PROFILE,
            "finalization.replay_profile",
            "actual finalizer mode or normalization input differs from the frozen replay profile",
        )
    if receiving_input.expected_population.initial_state.to_ir_node() != actual_base.body:
        refuse(
            TimelineParentCompositionRefusalCode.COMPILER_BASE,
            "compiler_base.body",
            "the frozen initial parent body differs from the actual compiler base body",
        )
    if (
        actual_input_account.base_statute_id != actual_base.statute_id
        or actual_input_account.operation_count < 0
        or actual_input_account.temporal_event_count < 0
        or actual_input_account.migration_event_count < 0
    ):
        refuse(
            TimelineParentCompositionRefusalCode.COMPILER_BASE,
            "compiler_input_account",
            "the compiler input account does not name the actual parent base",
        )
    if not slots:
        refuse(
            TimelineParentCompositionRefusalCode.COMPOSITION_UNREPRESENTABLE,
            "source_slots",
            "the retained composition relation requires at least one source slot",
        )
    if population.selection_residuals:
        refuse(
            TimelineParentCompositionRefusalCode.SOURCE_TERMINAL,
            "selection_residuals",
            "the selected parent population retains unresolved source-selection residuals",
        )
    if (
        receiving_input.pre_process_state.to_ir_node()
        != population.initial_state.to_ir_node()
        or receiving_input.pre_process_revision != population.initial_revision
    ):
        refuse(
            TimelineParentCompositionRefusalCode.PROCESS_JOIN,
            "pre_process_state",
            "pre-loop state differs from the separately retained initial parent state",
        )

    previous_state = receiving_input.pre_process_state
    previous_revision = receiving_input.pre_process_revision
    for index in range(min(len(slots), len(terminals))):
        slot = slots[index]
        terminal = terminals[index]
        path = f"source_terminals[{index}]"
        if terminal.order_index != slot.order_index or (
            terminal.source_formula_request_present
            != slot.checked_source_formula_requested
        ):
            refuse(
                TimelineParentCompositionRefusalCode.SOURCE_POPULATION_ORDER,
                f"{path}.subject",
                "actual process slot differs from its independent source/request subject",
            )
        # Checked-wave join is producer-owned. Caller request/sink presence is
        # observer accounting only and must not impose expected/checked waves.
        if terminal.checked_wave_evidence is not None:
            expected_wave = terminal.expected_source_wave
            wave_evidence = terminal.checked_wave_evidence
            if expected_wave is None:
                refuse(
                    TimelineParentCompositionRefusalCode.SOURCE_TERMINAL,
                    f"{path}.checked_wave_evidence",
                    "producer-owned checked wave lacks its expected source wave",
                )
            elif (
                expected_wave.affecting_work_id != slot.source_work_id
                or expected_wave.affected_work_id != population.parent_id
                or wave_evidence.source_subject_root
                != expected_wave.source_subject_root
                or wave_evidence.account.affecting_work_id != slot.source_work_id
                or wave_evidence.account.affected_work_id != population.parent_id
            ):
                refuse(
                    TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                    f"{path}.checked_wave_evidence",
                    "producer-owned checked-wave subject does not join the frozen source slot",
                )
        if terminal.input_state.to_ir_node() != previous_state.to_ir_node() or (
            terminal.input_revision != previous_revision
        ):
            refuse(
                TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                f"{path}.input_state",
                "actual process input does not join the preceding returned parent state",
            )
        influence_only = _parent_influence_only_source_negative_is_proven(
            terminal,
            parent_id=population.parent_id,
        )
        if (
            type(terminal) in {
                TimelineParentUnavailableProcessTerminal,
                TimelineParentRejectedProcessTerminal,
            }
            or (
                type(terminal) is TimelineParentUnresolvedProcessTerminal
                and not influence_only
            )
            or terminal.returned_state is None
        ):
            refuse(
                TimelineParentCompositionRefusalCode.SOURCE_TERMINAL,
                f"{path}.terminal_kind",
                "selected source has no complete returned process terminal "
                f"({parent_process_terminal_disposition(terminal)})",
            )
            continue
        if influence_only:
            # Influence-only source-negative: conserve returned body and skip
            # ordinary/checked process rails. Member-emission remains fail-closed
            # whenever execution_evidence invents an unresolved account.
            if terminal.returned_revision is None or terminal.returned_state is None:
                refuse(
                    TimelineParentCompositionRefusalCode.SOURCE_TERMINAL,
                    f"{path}.returned_revision",
                    "influence-only terminal lacks a complete returned body",
                )
                continue
            previous_state = terminal.returned_state
            previous_revision = terminal.returned_revision
            continue
        if (
            type(terminal) is TimelineParentCheckedProcessTerminal
            and terminal.checked_wave_evidence is None
        ):
            refuse(
                TimelineParentCompositionRefusalCode.SOURCE_TERMINAL,
                f"{path}.checked_wave_evidence",
                "checked terminal kind lacks retained checked wave evidence",
            )
        if terminal.process_evidence_present:
            if (
                terminal.process_initial_state is None
                or terminal.process_returned_state is None
                or terminal.process_returned_revision is None
            ):
                refuse(
                    TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                    f"{path}.process_evidence",
                    "process evidence is marked present but lacks an original or returned snapshot/revision",
                )
            elif (
                terminal.process_initial_state.to_ir_node()
                != terminal.input_state.to_ir_node()
                or terminal.process_returned_state.to_ir_node()
                != terminal.returned_state.to_ir_node()
                or terminal.process_returned_revision != terminal.returned_revision
            ):
                refuse(
                    TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                    f"{path}.process_evidence",
                    "full process-owned body or revision differs from the actual terminal",
                )
            if terminal.process_before_apply_revision is None or (
                terminal.process_attempted_revision is None
                or terminal.process_returned_revision is None
            ):
                refuse(
                    TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                    f"{path}.process_revisions",
                    "process initial/pre-apply/attempted/returned revisions are incomplete",
                )
            if (
                terminal.checked_wave_evidence is None
                and terminal.process_initial_state is not None
                and terminal.process_before_apply_state is not None
                and (
                    terminal.process_initial_state.to_ir_node()
                    != terminal.process_before_apply_state.to_ir_node()
                    or terminal.process_before_apply_revision
                    != terminal.input_revision
                )
            ):
                refuse(
                    TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                    f"{path}.process_initial_to_pre_apply",
                    "the actual process initial body/revision does not join its pre-apply body/revision",
                )
            if terminal.checked_wave_evidence is not None:
                checked_wave = terminal.checked_wave_evidence
                if checked_wave.process_pre_state_root != terminal.input_state.snapshot_root:
                    refuse(
                        TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                        f"{path}.checked_wave_evidence.process_pre_state_root",
                        "checked-wave process prestate does not join the selected source input",
                    )
                if checked_wave.process_pre_revision != terminal.input_revision:
                    refuse(
                        TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                        f"{path}.checked_wave_evidence.process_pre_revision",
                        "checked-wave process prerevision does not join the selected source revision",
                    )
                if (
                    terminal.process_before_apply_state is None
                    or checked_wave.process_post_state_root
                    != terminal.process_before_apply_state.snapshot_root
                ):
                    refuse(
                        TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                        f"{path}.checked_wave_evidence.process_post_state_root",
                        "checked-wave poststate does not join the process pre-ordinary-apply snapshot",
                    )
                if (
                    terminal.process_before_apply_revision is None
                    or checked_wave.process_post_revision
                    != terminal.process_before_apply_revision
                ):
                    refuse(
                        TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                        f"{path}.checked_wave_evidence.process_post_revision",
                        "checked-wave postrevision does not join the process pre-ordinary-apply revision",
                    )
                if checked_wave.process_post_state_root != terminal.returned_state.snapshot_root:
                    refuse(
                        TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                        f"{path}.checked_wave_evidence.returned_state_root",
                        "checked-wave poststate does not join the actual process return",
                    )
                if checked_wave.process_post_revision != terminal.returned_revision:
                    refuse(
                        TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                        f"{path}.checked_wave_evidence.returned_revision",
                        "checked-wave postrevision does not join the actual process return",
                    )
            execution = terminal.execution_evidence
            if execution is None:
                refuse(
                    TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                    f"{path}.execution_evidence",
                    "process capture omitted resolved-member, apply, coalescence, or admission facts",
                )
            else:
                from lawvm.core.ir_helpers import structural_subtree_hash
                from lawvm.core.mutation_boundary import (
                    build_mutation_boundary_report,
                    build_operation_mutation_boundary_report,
                    diff_ir_paths_identity_pruned,
                    operation_storage_boundary_prefixes,
                    tree_path_from_legal_address,
                )
                from lawvm.core.observed_write_audit import build_observed_write_audit
                from lawvm.core.write_receipt import receipt_address_string

                if terminal.operations != execution.emitted_operations:
                    refuse(
                        TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                        f"{path}.execution_evidence.emitted_operations",
                        "emitted operations differ from the exact outer process terminal tuple",
                    )
                member_source_operations = tuple(
                    member.source_operation for member in execution.applied_members
                )
                if (
                    any(operation is None for operation in execution.resolved_source_operations)
                    or any(operation is None for operation in member_source_operations)
                    or execution.resolved_source_operations != member_source_operations
                    or len(execution.resolved_source_operations)
                    != len(execution.applied_members)
                ):
                    refuse(
                        TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                        f"{path}.execution_evidence.applied_members",
                        "resolved source operations do not join every exact member in order and multiplicity",
                    )
                check_timeline_parent_member_emission_relations(
                    execution,
                    path=f"{path}.execution_evidence",
                    refuse=refuse,
                    terminal=terminal,
                )
                projected_sparse_relations_present = any(
                    type(relation)
                    is TimelineParentProjectedSparseMemberEmissionRelation
                    for relation in execution.member_emission_relations
                )
                if (
                    projected_sparse_relations_present
                    or execution.projected_sparse_process_account is not None
                ):
                    _check_projected_sparse_process_account(
                        execution.projected_sparse_process_account,
                        execution,
                        terminal,
                        path=f"{path}.execution_evidence",
                        refuse=refuse,
                    )
                normalized_member_operations = tuple(
                    member.normalized_operation
                    for member in execution.applied_members
                )
                if any(operation is None for operation in normalized_member_operations):
                    refuse(
                        TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                        f"{path}.execution_evidence.normalized_operations",
                        "an original resolved member has no normalized semantic operation",
                    )
                for member_index, member in enumerate(execution.applied_members):
                    member_path = f"{path}.execution_evidence.applied_members[{member_index}]"
                    operation = member.source_operation
                    normalized = member.normalized_operation
                    if member.apply_sequence != member_index + 1:
                        refuse(
                            TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                            f"{member_path}.apply_sequence",
                            "member sequence does not preserve the exact one-based process order",
                        )
                    if operation is None or normalized is None:
                        refuse(
                            TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                            f"{member_path}.source_to_normalized_operation",
                            "the actual source or normalized operation is absent",
                        )
                    elif operation != normalized:
                        refuse(
                            TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                            f"{member_path}.source_to_normalized_operation",
                            "the current Core relation cannot explain a source-to-normalized semantic change",
                        )
                member_receipts = tuple(
                    member.write_receipt
                    for member in execution.applied_members
                    if member.write_receipt is not None
                )
                member_audits = tuple(
                    member.write_audit
                    for member in execution.applied_members
                    if member.write_audit is not None
                )
                if member_receipts != terminal.write_receipts or member_audits != terminal.write_audits:
                    refuse(
                        TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                        f"{path}.execution_evidence.receipts_and_audits",
                        "per-member receipts/audits do not conserve the original process output tuples",
                    )
                if (
                    member_receipts != terminal.attempted_write_receipts
                    or member_audits != terminal.attempted_write_audits
                ):
                    refuse(
                        TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                        f"{path}.execution_evidence.attempted_receipts_and_audits",
                        "per-member landed receipts/audits do not conserve the original attempted process slices",
                    )
                member_migrations = tuple(
                    event
                    for member in execution.applied_members
                    for event in member.migration_events
                )
                if member_migrations != terminal.attempted_migration_events:
                    refuse(
                        TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                        f"{path}.execution_evidence.attempted_migrations",
                        "per-member migration evidence does not conserve the original attempted process slice",
                    )
                for member_index, member in enumerate(execution.applied_members):
                    member_path = f"{path}.execution_evidence.applied_members[{member_index}]"
                    if (
                        member.boundary_disposition != "clear"
                        or member.boundary_diagnostic_code
                        or member.out_of_scope_paths
                    ):
                        refuse(
                            TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                            f"{member_path}.mutation_boundary",
                            "an ordinary process member has an unresolved or violating mutation boundary",
                        )
                    operation = member.source_operation
                    if operation is not None:
                        if member.write_receipt is not None and (
                            member.write_receipt.op_id != operation.op_id
                        ):
                            refuse(
                                TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                                f"{member_path}.write_receipt",
                                "member receipt names a different original operation subject",
                            )
                        if member.write_audit is not None and (
                            member.write_audit.op_id != operation.op_id
                        ):
                            refuse(
                                TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                                f"{member_path}.write_audit",
                                "member audit names a different original operation subject",
                            )
                    normalized = member.normalized_operation
                    if member.disposition == "APPLIED" and normalized is not None:
                        member_storage_prefix: TreePath | None = None
                        relation_matches = tuple(
                            relation
                            for relation in execution.member_emission_relations
                            if relation.member is member
                        )
                        if len(relation_matches) == 1:
                            (relation,) = relation_matches
                            proposed_prefix = relation.storage_root_prefix
                            storage_proved, _storage_detail = (
                                _parent_member_emission_storage_prefix_proves(
                                    normalized=normalized,
                                    member=member,
                                    storage_root_prefix=proposed_prefix,
                                )
                            )
                            if storage_proved:
                                member_storage_prefix = proposed_prefix
                        if (
                            member.write_receipt is None
                            or member.write_audit is None
                            or member.full_tree_before is None
                            or member.full_tree_after is None
                        ):
                            refuse(
                                TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                                f"{member_path}.applied_state",
                                "an applied member lacks its complete operation, receipt, audit, or before/after trees",
                            )
                        else:
                            receipt = member.write_receipt
                            audit = member.write_audit
                            before_tree = member.full_tree_before.to_ir_node()
                            after_tree = member.full_tree_after.to_ir_node()
                            target_path = tree_path_from_legal_address(
                                normalized.target
                            )
                            changed_paths = diff_ir_paths_identity_pruned(
                                before_tree,
                                after_tree,
                            )
                            try:
                                if member_storage_prefix is None:
                                    boundary_report = build_operation_mutation_boundary_report(
                                        before_tree,
                                        after_tree,
                                        normalized,
                                    )
                                else:
                                    canonical_prefixes = operation_storage_boundary_prefixes(
                                        normalized
                                    )
                                    if canonical_prefixes != (target_path,):
                                        refuse(
                                            TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                                            f"{member_path}.actual_write_boundary.canonical_scope",
                                            "whole-section REPLACE does not declare exactly its canonical target boundary",
                                        )
                                    storage_prefixes = tuple(
                                        member_storage_prefix + prefix
                                        for prefix in canonical_prefixes
                                    )
                                    boundary_report = build_mutation_boundary_report(
                                        before_tree,
                                        after_tree,
                                        storage_prefixes,
                                    )
                            except (TypeError, ValueError, KeyError) as error:
                                refuse(
                                    TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                                    f"{member_path}.actual_write_boundary",
                                    "the typed operation cannot be joined to its actual tree diff: "
                                    f"{type(error).__name__}: {error}",
                                )
                            else:
                                if boundary_report.unexplained_changed_paths:
                                    refuse(
                                        TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                                        f"{member_path}.actual_write_boundary.complement",
                                        "the actual member diff changes paths outside its typed operation boundary",
                                    )
                                if boundary_report.changed_paths != changed_paths:
                                    refuse(
                                        TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                                        f"{member_path}.actual_write_boundary.diff",
                                        "the operation boundary and identity-pruned member diff disagree",
                                    )
                            refinement = member.complete_section_replace_audit_refinement
                            if refinement is None:
                                try:
                                    rebuilt_audit = build_observed_write_audit(
                                        before_tree,
                                        after_tree,
                                        receipt,
                                        strip_root_prefix=(
                                            member_storage_prefix
                                            if member_storage_prefix is not None
                                            else ()
                                        ),
                                    )
                                except (TypeError, ValueError, KeyError) as error:
                                    refuse(
                                        TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                                        f"{member_path}.write_audit.rebuild",
                                        "the original receipt audit could not be rebuilt from complete trees: "
                                        f"{type(error).__name__}: {error}",
                                    )
                                else:
                                    if audit != rebuilt_audit:
                                        refuse(
                                            TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                                            f"{member_path}.write_audit.rebuilt",
                                            "the complete retained write audit differs from an independent full-tree rebuild",
                                        )
                            else:
                                refinement_detail = (
                                    check_complete_section_replace_audit_refinement_relation(
                                        refinement=refinement,
                                        before=before_tree,
                                        after=after_tree,
                                        refined_receipt=receipt,
                                        refined_audit=audit,
                                        storage_root_prefix=member_storage_prefix,
                                        enclosing_source_operation=member.source_operation,
                                    )
                                )
                                if refinement_detail is not None:
                                    refuse(
                                        TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                                        f"{member_path}.complete_section_replace_audit_refinement",
                                        refinement_detail,
                                    )
                            if (
                                audit.audit_status != "clean"
                                or audit.receipt_declared_paths
                                != receipt.declared_footprint
                                or audit.undeclared_paths
                                or audit.unobserved_declared_paths
                                or not receipt.divergence_explained
                            ):
                                refuse(
                                    TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                                    f"{member_path}.write_audit.receipt_relation",
                                    "the original audit does not establish a clean exact receipt-to-diff relation",
                                )
                            if tuple(state.path for state in member.path_states) != (
                                receipt.declared_footprint
                            ):
                                refuse(
                                    TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                                    f"{member_path}.path_states",
                                    "captured path states do not preserve the exact declared receipt paths",
                                )
                            receipt_addresses = tuple(
                                receipt_address_string(state.path)
                                for state in member.path_states
                            )
                            expected_receipt_addresses = frozenset(receipt_addresses)
                            if (
                                len(receipt_addresses) != len(expected_receipt_addresses)
                                or len(receipt.pre_hashes) != len(receipt_addresses)
                                or len(receipt.post_hashes) != len(receipt_addresses)
                                or frozenset(receipt.pre_hashes) != expected_receipt_addresses
                                or frozenset(receipt.post_hashes) != expected_receipt_addresses
                            ):
                                refuse(
                                    TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                                    f"{member_path}.write_receipt.hash_population",
                                    "receipt pre/post hash populations do not exactly cover the original canonical path-state keys",
                                )
                            for path_state in member.path_states:
                                state_prefix = (
                                    member_storage_prefix
                                    if member_storage_prefix is not None
                                    else ()
                                )
                                before_node = _parent_member_emission_storage_path_node(
                                    before_tree,
                                    storage_root_prefix=state_prefix,
                                    canonical_path=path_state.path,
                                )
                                after_node = _parent_member_emission_storage_path_node(
                                    after_tree,
                                    storage_root_prefix=state_prefix,
                                    canonical_path=path_state.path,
                                )
                                if normalized.action is StructuralAction.REPLACE and (
                                    before_node is None
                                    or after_node is None
                                    or path_state.before_node is None
                                    or path_state.after_node is None
                                ):
                                    refuse(
                                        TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                                        f"{member_path}.path_states.endpoint_presence",
                                        "bounded REPLACE receipt paths require present original before/after endpoints",
                                    )
                                    continue
                                if (
                                    before_node != path_state.before_node
                                    or after_node != path_state.after_node
                                ):
                                    refuse(
                                        TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                                        f"{member_path}.path_states.actual_tree",
                                        "captured path nodes do not equal the original complete before/after trees",
                                    )
                                address = receipt_address_string(path_state.path)
                                before_hash = receipt.pre_hashes.get(address)
                                after_hash = receipt.post_hashes.get(address)
                                if normalized.action is StructuralAction.REPLACE and (
                                    before_hash is None or after_hash is None
                                ):
                                    refuse(
                                        TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                                        f"{member_path}.path_states.receipt_hash_presence",
                                        "bounded REPLACE receipt paths require present original before/after hashes",
                                    )
                                    continue
                                if (
                                    before_hash
                                    != structural_subtree_hash(path_state.before_node)
                                    or after_hash
                                    != structural_subtree_hash(path_state.after_node)
                                ):
                                    refuse(
                                        TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                                        f"{member_path}.path_states.receipt_hashes",
                                        "the original receipt hashes do not match their captured actual path states",
                                    )
                            target_state = member.exact_target_state
                            if (
                                target_state is None
                                or target_state.path != target_path
                            ):
                                refuse(
                                    TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                                    f"{member_path}.exact_target_state",
                                    "the exact captured target path does not equal the normalized operation target",
                                )
                            elif (
                                _parent_member_emission_storage_path_node(
                                    before_tree,
                                    storage_root_prefix=(
                                        member_storage_prefix
                                        if member_storage_prefix is not None
                                        else ()
                                    ),
                                    canonical_path=target_path,
                                )
                                != target_state.before_node
                                or _parent_member_emission_storage_path_node(
                                    after_tree,
                                    storage_root_prefix=(
                                        member_storage_prefix
                                        if member_storage_prefix is not None
                                        else ()
                                    ),
                                    canonical_path=target_path,
                                )
                                != target_state.after_node
                            ):
                                refuse(
                                    TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                                    f"{member_path}.exact_target_state.actual_tree",
                                    "the exact target nodes do not equal the original complete before/after trees",
                                )
                            if receipt.bound_target_path != target_path:
                                refuse(
                                    TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                                    f"{member_path}.write_receipt.target",
                                    "the receipt bound path does not equal the normalized typed target",
                                )
                            if receipt.landed_primary_path != target_path:
                                refuse(
                                    TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                                    f"{member_path}.write_receipt.landed_target",
                                    "the receipt landed path is not the exact normalized typed target",
                                )
                            if receipt.action != normalized.action.value:
                                refuse(
                                    TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                                    f"{member_path}.write_receipt.action",
                                    "the receipt action differs from the normalized typed operation",
                                )
                    if member.disposition == "APPLIED" and (
                        member.write_receipt is None
                        or member.full_tree_before is None
                        or member.full_tree_after is None
                    ):
                        refuse(
                            TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                            f"{member_path}.applied_state",
                            "an applied member lacks its exact receipt or complete before/after tree",
                        )
                    if member.disposition == "APPLIED" and not member.path_states:
                        refuse(
                            TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                            f"{member_path}.path_states",
                            "an applied member omits the actual states for its declared receipt paths",
                        )
                    if member.disposition == "APPLIED" and member.exact_target_state is None:
                        refuse(
                            TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                            f"{member_path}.exact_target_state",
                            "an applied member omits its exact target before/after state",
                        )
                if (
                    execution.coalescence_input_operations
                    != execution.coalesced_candidate_operations
                ):
                    refuse(
                        TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                        f"{path}.execution_evidence.coalescence",
                        "coalescence changed the ordinary source population without a neutral member relation",
                    )
                if execution.admission_input_operations != execution.coalesced_candidate_operations:
                    refuse(
                        TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                        f"{path}.execution_evidence.admission_input",
                        "candidate admission input does not join the retained coalescence output",
                    )
                rejected_by_position = {
                    row.candidate_position: row
                    for row in execution.admission_rejections
                }
                if len(rejected_by_position) != len(execution.admission_rejections) or any(
                    position >= len(execution.admission_input_operations)
                    for position in rejected_by_position
                ):
                    refuse(
                        TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                        f"{path}.execution_evidence.admission_rejections",
                        "candidate admission rejection coordinates are duplicate or outside the original population",
                    )
                accepted_cursor = 0
                for candidate_position, operation in enumerate(
                    execution.admission_input_operations
                ):
                    rejection = rejected_by_position.get(candidate_position)
                    if rejection is not None:
                        if rejection.operation != operation:
                            refuse(
                                TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                                f"{path}.execution_evidence.admission_rejections[{candidate_position}]",
                                "rejection does not retain the exact original candidate",
                            )
                    elif (
                        accepted_cursor >= len(execution.admission_accepted_operations)
                        or execution.admission_accepted_operations[accepted_cursor]
                        != operation
                    ):
                        refuse(
                            TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                            f"{path}.execution_evidence.admission_accepted",
                            "accepted candidates do not preserve original order and multiplicity",
                        )
                    else:
                        accepted_cursor += 1
                if accepted_cursor != len(execution.admission_accepted_operations):
                    refuse(
                        TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                        f"{path}.execution_evidence.admission_accepted",
                        "admission retains accepted rows without original candidate coordinates",
                    )
                if (
                    not projected_sparse_relations_present
                    and execution.admission_accepted_operations
                    != execution.emitted_operations
                ):
                    refuse(
                        TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                        f"{path}.execution_evidence.emitted_operations",
                        "emitted compiler operations differ from the actual admitted candidate population",
                    )
                if terminal.rollback_present:
                    if not execution.admission_rejections:
                        refuse(
                            TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                            f"{path}.execution_evidence.rollback_cause",
                            "the captured rollback has no original candidate rejection to join its process outcome",
                        )
                    refuse(
                        TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                        f"{path}.execution_evidence.rollback",
                        "the checked ordinary composition grammar does not represent rolled-back attempted writes",
                    )
                    if (
                        terminal.process_before_apply_state is None
                        or terminal.process_returned_state is None
                        or terminal.process_before_apply_state.to_ir_node()
                        != terminal.process_returned_state.to_ir_node()
                        or terminal.process_before_apply_revision
                        != terminal.process_returned_revision
                        or terminal.write_receipts
                        or terminal.write_audits
                        or terminal.mutation_events
                        or terminal.temporal_events
                        or terminal.migration_events
                    ):
                        refuse(
                            TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                            f"{path}.execution_evidence.rollback_return",
                            "the actual rollback does not return the complete pre-apply state with cleared output slices",
                        )
                elif projected_sparse_relations_present:
                    # The projected arm has its own checked attempted→returned
                    # state relation.  Do not re-apply the incumbent body
                    # equality here; every receipt, rollback, revision, event,
                    # and migration obligation above remains active.
                    account = execution.projected_sparse_process_account
                    if type(account) is TimelineParentProjectedSparseProcessAccount:
                        if (
                            terminal.process_attempted_state is None
                            or terminal.process_returned_state is None
                            or account.attempted_state is not terminal.process_attempted_state
                            or account.returned_state is not terminal.process_returned_state
                            or account.attempted_revision != account.returned_revision
                            or terminal.attempted_temporal_events
                            != terminal.temporal_events
                            or terminal.attempted_migration_events
                            != terminal.migration_events
                            or terminal.attempted_mutation_events
                            != terminal.mutation_events
                        ):
                            refuse(
                                TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                                f"{path}.projection.state_regions.returned_body",
                                "projected sparse process account endpoints differ from the actual terminal",
                            )
                elif (
                    terminal.process_attempted_state is None
                    or terminal.process_returned_state is None
                    or terminal.process_attempted_state.to_ir_node()
                    != terminal.process_returned_state.to_ir_node()
                    or terminal.process_attempted_revision
                    != terminal.process_returned_revision
                    or terminal.attempted_temporal_events
                    != terminal.temporal_events
                    or terminal.attempted_migration_events
                    != terminal.migration_events
                    or terminal.attempted_mutation_events
                    != terminal.mutation_events
                ):
                    refuse(
                        TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                        f"{path}.execution_evidence.attempted_to_returned",
                        "the actual non-rollback return does not preserve its attempted body, revision, and event slices",
                    )
                if execution.admission_rejections and not terminal.rollback_present:
                    refuse(
                        TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                        f"{path}.execution_evidence.rollback",
                        "rejected candidates lack the original process rollback terminal",
                    )
                if execution.applied_members:
                    member_states = execution.applied_members
                    if any(
                        member.full_tree_before is None or member.full_tree_after is None
                        for member in member_states
                    ):
                        refuse(
                            TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                            f"{path}.execution_evidence.member_states",
                            "the applied-member population omits complete before/after trees",
                        )
                    else:
                        first_member = member_states[0]
                        first_before = first_member.full_tree_before
                        if (
                            terminal.process_before_apply_state is None
                            or first_before is None
                            or first_before.to_ir_node()
                            != terminal.process_before_apply_state.to_ir_node()
                        ):
                            refuse(
                                TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                                f"{path}.execution_evidence.first_before_state",
                                "first apply member does not start at the actual pre-apply snapshot",
                            )
                        if member_states[0].process_before_revision != (
                            terminal.process_before_apply_revision
                        ):
                            refuse(
                                TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                                f"{path}.execution_evidence.first_before_revision",
                                "first apply member revision differs from actual pre-apply revision",
                            )
                        for member_index, (before_member, after_member) in enumerate(
                            pairwise(member_states)
                        ):
                            if before_member.full_tree_after != after_member.full_tree_before:
                                refuse(
                                    TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                                    f"{path}.execution_evidence.member_states[{member_index + 1}]",
                                    "member before/after snapshots do not preserve the actual apply sequence",
                                )
                            if before_member.process_after_revision != (
                                after_member.process_before_revision
                            ):
                                refuse(
                                    TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                                    f"{path}.execution_evidence.member_revisions[{member_index + 1}]",
                                    "member revision endpoints do not preserve the actual apply sequence",
                                )
                        last_after = member_states[-1].full_tree_after
                        if terminal.process_attempted_state is None or (
                            last_after is None
                            or last_after.to_ir_node()
                            != terminal.process_attempted_state.to_ir_node()
                        ):
                            refuse(
                                TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                                f"{path}.execution_evidence.attempted_state",
                                "actual attempted process snapshot differs from the final applied-member afterstate",
                            )
                        if member_states[-1].process_after_revision != (
                            terminal.process_attempted_revision
                        ):
                            refuse(
                                TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                                f"{path}.execution_evidence.attempted_revision",
                                "actual attempted revision differs from the final applied-member revision",
                            )
                elif terminal.process_before_apply_state is not None and (
                    terminal.process_attempted_state is None
                    or terminal.process_before_apply_state.to_ir_node()
                    != terminal.process_attempted_state.to_ir_node()
                    or terminal.process_before_apply_revision
                    != terminal.process_attempted_revision
                ):
                    refuse(
                        TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                        f"{path}.execution_evidence.attempted_state",
                        "attempted body or revision changed without any captured apply member",
                    )
        elif type(terminal) in {
            TimelineParentOrdinaryProcessTerminal,
            TimelineParentZeroOutputProcessTerminal,
        }:
            refuse(
                TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                f"{path}.process_evidence",
                "ordinary source terminal lacks its complete original process, apply, and admission evidence",
            )
        elif type(terminal) is TimelineParentCheckedProcessTerminal:
            refuse(
                TimelineParentCompositionRefusalCode.SOURCE_TERMINAL,
                f"{path}.process_evidence",
                "checked process terminal lacks its complete retained process evidence",
            )
        if terminal.returned_state is not None and terminal.returned_revision is not None:
            unchanged_body = (
                terminal.returned_state.to_ir_node()
                == terminal.input_state.to_ir_node()
            )
            unchanged_revision = terminal.returned_revision == terminal.input_revision
            has_neutral_output = any(
                (
                    terminal.operations,
                    terminal.write_receipts,
                    terminal.temporal_events,
                    terminal.migration_events,
                    terminal.rollback_present,
                )
            )
            observed_zero_output = (
                unchanged_body and unchanged_revision and not has_neutral_output
            )
            if (
                type(terminal) is TimelineParentZeroOutputProcessTerminal
                and not observed_zero_output
            ) or (
                type(terminal) is TimelineParentOrdinaryProcessTerminal
                and observed_zero_output
            ):
                refuse(
                    TimelineParentCompositionRefusalCode.PROCESS_JOIN,
                    f"{path}.terminal_kind",
                    "ordinary versus zero-output terminal does not match neutral body, revision, and receipt evidence",
                )
        previous_state = terminal.returned_state
        if terminal.returned_revision is None:
            refuse(
                TimelineParentCompositionRefusalCode.SOURCE_TERMINAL,
                f"{path}.returned_revision",
                "actual process return lacks its revision",
            )
        else:
            previous_revision = terminal.returned_revision

    relation = receiving_input.prepared_input_relation
    operation_refs: tuple[TimelineInputOccurrenceRef, ...] = ()
    event_refs: tuple[TimelineInputOccurrenceRef, ...] = ()
    migration_refs: tuple[TimelineInputOccurrenceRef, ...] = ()
    if relation is None:
        refuse(
            TimelineParentCompositionRefusalCode.ORDINARY_PROOF_ABSENT,
            "ordinary_refinement",
            "no independently checked ordinary-input refinement was supplied",
        )
    else:
        if any(
            population is None
            for population in (
                actual_operations,
                actual_temporal_events,
                actual_migration_events,
                actual_authority_context,
                actual_authorizations,
                actual_base_date,
                actual_base_enacted_date,
            )
        ):
            refuse(
                TimelineParentCompositionRefusalCode.COMPILER_CONTEXT,
                "actual_compiler_arguments",
                "the Core entry did not supply every actual tuple and context value",
            )
        else:
            if actual_base.body != relation.base_state.to_ir_node():
                refuse(
                    TimelineParentCompositionRefusalCode.COMPILER_BASE,
                    "prepared_input_relation.base_state",
                    "the prepared relation's full base body differs from the actual compiler base",
                )
            if (
                actual_ops != relation.prepared_operations
                or actual_events != relation.prepared_temporal_events
                or actual_migrations != relation.prepared_migrations
            ):
                refuse(
                    TimelineParentCompositionRefusalCode.COMPILER_INPUT_MEMBERSHIP,
                    "prepared_input_relation.actual_population",
                    "the prepared ordered tuples differ from the actual compiler arguments",
                )
            if (
                actual_authority_context != relation.authority_context
                or actual_auths != relation.authorizations
                or actual_base_date != relation.base_date
                or actual_base_enacted_date != relation.base_enacted_date
                or actual_label_normalization_policy_id
                != relation.label_normalization_policy_id
                or actual_input_account.base_date != actual_base_date
                or actual_input_account.base_enacted_date != actual_base_enacted_date
                or actual_input_account.label_normalization_policy_id
                != actual_label_normalization_policy_id
            ):
                refuse(
                    TimelineParentCompositionRefusalCode.COMPILER_CONTEXT,
                    "prepared_input_relation.context",
                    "actual authority, authorization, date, or normalization context differs from its retained original",
                )

            source_operations = tuple(
                operation
                for terminal in terminals
                for operation in terminal.operations
            )
            if (
                relation.source_operations != source_operations
                or relation.operations_before_preparation != source_operations
            ):
                refuse(
                    TimelineParentCompositionRefusalCode.COMPILER_INPUT_MEMBERSHIP,
                    "prepared_input_relation.source_operations",
                    "the process operation population does not join its ordered pre-preparation tuple",
                )
            expected_operation_sources = tuple(
                (terminal_index, occurrence_index, operation)
                for terminal_index, terminal in enumerate(terminals)
                for occurrence_index, operation in enumerate(terminal.operations)
            )
            actual_operation_sources = tuple(
                (
                    row.source_terminal_index,
                    row.source_occurrence_index,
                    row.source_operation,
                )
                for row in relation.operation_occurrences
            )
            if actual_operation_sources != expected_operation_sources:
                refuse(
                    TimelineParentCompositionRefusalCode.COMPILER_INPUT_MEMBERSHIP,
                    "prepared_input_relation.operation_occurrences",
                    "the operation crosswalk omits, duplicates, reorders, or changes a process occurrence",
                )
            accepted_operation_coordinates: list[int] = []
            for row_index, row in enumerate(relation.operation_occurrences):
                if row.disposition is TimelineParentInputOccurrenceDisposition.FORWARDED_UNCHANGED:
                    if row.prepared_occurrence_index is None or row.prepared_operation is None:
                        refuse(
                            TimelineParentCompositionRefusalCode.COMPILER_INPUT_PREPARATION,
                            f"prepared_input_relation.operation_occurrences[{row_index}]",
                            "forwarded operation row lost its prepared occurrence",
                        )
                    else:
                        accepted_operation_coordinates.append(row.prepared_occurrence_index)
                        if (
                            row.prepared_operation != row.source_operation
                            or row.prepared_occurrence_index >= len(actual_ops)
                            or actual_ops[row.prepared_occurrence_index]
                            != row.prepared_operation
                        ):
                            refuse(
                                TimelineParentCompositionRefusalCode.COMPILER_INPUT_PREPARATION,
                                f"prepared_input_relation.operation_occurrences[{row_index}]",
                                "the declared unchanged operation row differs from its actual compiler occurrence",
                            )
                elif row.disposition is TimelineParentInputOccurrenceDisposition.REJECTED_CITED_SNAPSHOT:
                    refuse(
                        TimelineParentCompositionRefusalCode.COMPILER_INPUT_PREPARATION,
                        f"prepared_input_relation.operation_occurrences[{row_index}]",
                        "this input was filtered and has no independently checked neutral rejection receipt",
                    )
                elif row.disposition is TimelineParentInputOccurrenceDisposition.PREPARED_BY_NAMED_RULE:
                    if (
                        row.prepared_occurrence_index is None
                        or row.prepared_operation is None
                        or row.rule_id not in PARENT_COMPILER_SUPPORTED_PREPARATION_RULE_IDS
                    ):
                        refuse(
                            TimelineParentCompositionRefusalCode.COMPILER_INPUT_PREPARATION,
                            f"prepared_input_relation.operation_occurrences[{row_index}]",
                            "named preparation row lost its prepared occurrence or allowlisted rule id",
                        )
                    else:
                        accepted_operation_coordinates.append(row.prepared_occurrence_index)
                        if (
                            row.prepared_occurrence_index >= len(actual_ops)
                            or actual_ops[row.prepared_occurrence_index]
                            != row.prepared_operation
                            or row.prepared_operation == row.source_operation
                        ):
                            refuse(
                                TimelineParentCompositionRefusalCode.COMPILER_INPUT_PREPARATION,
                                f"prepared_input_relation.operation_occurrences[{row_index}]",
                                "named preparation row does not match its actual compiler occurrence",
                            )
                else:
                    refuse(
                        TimelineParentCompositionRefusalCode.COMPILER_INPUT_PREPARATION,
                        f"prepared_input_relation.operation_occurrences[{row_index}]",
                        "the operation preparation change is retained but unsupported by this relation",
                    )
            if tuple(accepted_operation_coordinates) != tuple(range(len(actual_ops))):
                refuse(
                    TimelineParentCompositionRefusalCode.COMPILER_INPUT_MEMBERSHIP,
                    "prepared_input_relation.prepared_operations",
                    "accepted operation coordinates do not conserve the actual tuple in order and multiplicity",
                )

            if relation.temporal_events_before_preparation != tuple(
                row.source_event for row in relation.temporal_event_occurrences
            ) or relation.prepared_temporal_events != tuple(
                row.prepared_event for row in relation.temporal_event_occurrences
            ):
                refuse(
                    TimelineParentCompositionRefusalCode.COMPILER_INPUT_MEMBERSHIP,
                    "prepared_input_relation.temporal_event_occurrences",
                    "temporal event occurrence rows do not conserve their ordered before and after tuples",
                )
            expected_event_coordinates: list[int] = []
            source_event_coordinates: list[tuple[int, int]] = []
            for row_index, row in enumerate(relation.temporal_event_occurrences):
                if row.prepared_occurrence_index != row_index:
                    refuse(
                        TimelineParentCompositionRefusalCode.COMPILER_INPUT_MEMBERSHIP,
                        f"prepared_input_relation.temporal_event_occurrences[{row_index}]",
                        "temporal event occurrence coordinates are reordered or duplicated",
                    )
                expected_event_coordinates.append(row.prepared_occurrence_index)
                if row.source_terminal_index is not None and row.source_occurrence_index is not None:
                    source_event_coordinates.append(
                        (row.source_terminal_index, row.source_occurrence_index)
                    )
                    if (
                        row.source_terminal_index >= len(terminals)
                        or row.source_occurrence_index
                        >= len(terminals[row.source_terminal_index].temporal_events)
                        or terminals[row.source_terminal_index].temporal_events[
                            row.source_occurrence_index
                        ]
                        != row.source_event
                    ):
                        refuse(
                            TimelineParentCompositionRefusalCode.COMPILER_INPUT_MEMBERSHIP,
                            f"prepared_input_relation.temporal_event_occurrences[{row_index}].source",
                            "temporal event row differs from its source process occurrence",
                        )
                if (
                    row.disposition is not TimelineParentInputOccurrenceDisposition.FORWARDED_UNCHANGED
                    or row.prepared_event != row.source_event
                    or row.prepared_occurrence_index >= len(actual_events)
                    or actual_events[row.prepared_occurrence_index]
                    != row.prepared_event
                ):
                    refuse(
                        TimelineParentCompositionRefusalCode.COMPILER_INPUT_PREPARATION,
                        f"prepared_input_relation.temporal_event_occurrences[{row_index}]",
                        "the temporal event preparation row is changed, absent, or foreign",
                    )
            if tuple(expected_event_coordinates) != tuple(range(len(actual_events))):
                refuse(
                    TimelineParentCompositionRefusalCode.COMPILER_INPUT_MEMBERSHIP,
                    "prepared_input_relation.prepared_temporal_events",
                    "temporal event coordinates do not conserve the actual tuple",
                )
            expected_source_event_coordinates = tuple(
                (terminal_index, occurrence_index)
                for terminal_index, terminal in enumerate(terminals)
                for occurrence_index, _event in enumerate(terminal.temporal_events)
            )
            if tuple(source_event_coordinates) != expected_source_event_coordinates:
                refuse(
                    TimelineParentCompositionRefusalCode.COMPILER_INPUT_MEMBERSHIP,
                    "prepared_input_relation.source_temporal_events",
                    "process event occurrences are missing, duplicated, or reordered in the direct input crosswalk",
                )

            if relation.migrations_before_preparation != tuple(
                row.source_event for row in relation.migration_occurrences
            ) or relation.prepared_migrations != tuple(
                row.prepared_event for row in relation.migration_occurrences
            ):
                refuse(
                    TimelineParentCompositionRefusalCode.COMPILER_INPUT_MEMBERSHIP,
                    "prepared_input_relation.migration_occurrences",
                    "migration occurrence rows do not conserve their ordered before and after tuples",
                )
            expected_migration_coordinates: list[int] = []
            source_migration_coordinates: list[tuple[int, int]] = []
            for row_index, row in enumerate(relation.migration_occurrences):
                if row.prepared_occurrence_index != row_index:
                    refuse(
                        TimelineParentCompositionRefusalCode.COMPILER_INPUT_MEMBERSHIP,
                        f"prepared_input_relation.migration_occurrences[{row_index}]",
                        "migration occurrence coordinates are reordered or duplicated",
                    )
                expected_migration_coordinates.append(row.prepared_occurrence_index)
                if row.source_terminal_index is not None and row.source_occurrence_index is not None:
                    source_migration_coordinates.append(
                        (row.source_terminal_index, row.source_occurrence_index)
                    )
                    if (
                        row.source_terminal_index >= len(terminals)
                        or row.source_occurrence_index
                        >= len(terminals[row.source_terminal_index].migration_events)
                        or terminals[row.source_terminal_index].migration_events[
                            row.source_occurrence_index
                        ]
                        != row.source_event
                    ):
                        refuse(
                            TimelineParentCompositionRefusalCode.COMPILER_INPUT_MEMBERSHIP,
                            f"prepared_input_relation.migration_occurrences[{row_index}].source",
                            "migration event row differs from its source process occurrence",
                        )
                if (
                    row.disposition is not TimelineParentInputOccurrenceDisposition.FORWARDED_UNCHANGED
                    or row.prepared_event != row.source_event
                    or row.prepared_occurrence_index >= len(actual_migrations)
                    or actual_migrations[row.prepared_occurrence_index]
                    != row.prepared_event
                ):
                    refuse(
                        TimelineParentCompositionRefusalCode.COMPILER_INPUT_PREPARATION,
                        f"prepared_input_relation.migration_occurrences[{row_index}]",
                        "the migration preparation row is changed, absent, or foreign",
                    )
            if tuple(expected_migration_coordinates) != tuple(range(len(actual_migrations))):
                refuse(
                    TimelineParentCompositionRefusalCode.COMPILER_INPUT_MEMBERSHIP,
                    "prepared_input_relation.prepared_migrations",
                    "migration coordinates do not conserve the actual tuple",
                )
            expected_source_migration_coordinates = tuple(
                (terminal_index, occurrence_index)
                for terminal_index, terminal in enumerate(terminals)
                for occurrence_index, _event in enumerate(terminal.migration_events)
            )
            if tuple(source_migration_coordinates) != expected_source_migration_coordinates:
                refuse(
                    TimelineParentCompositionRefusalCode.COMPILER_INPUT_MEMBERSHIP,
                    "prepared_input_relation.source_migrations",
                    "process migration occurrences are missing, duplicated, or reordered in the direct input crosswalk",
                )
            if relation.prepared_migrations:
                refuse(
                    TimelineParentCompositionRefusalCode.COMPOSITION_UNREPRESENTABLE,
                    "prepared_input_relation.prepared_migrations",
                    "the current ordinary interval grammar has no approved migration occurrence commitment; original migration rows remain retained",
                )

            if not findings:
                from lawvm.core.timeline_occurrence import bind_timeline_input_occurrence

                operation_refs = tuple(
                    bind_timeline_input_occurrence(
                        input_account_root=_input_account_root(actual_input_account),
                        population_kind=TimelineInputPopulationKind.OPERATION_ROW,
                        population=actual_ops,
                        occurrence_coordinate=index,
                        occurrence=operation,
                    )
                    for index, operation in enumerate(actual_ops)
                )
                event_refs = tuple(
                    bind_timeline_input_occurrence(
                        input_account_root=_input_account_root(actual_input_account),
                        population_kind=TimelineInputPopulationKind.TEMPORAL_EVENT,
                        population=actual_events,
                        occurrence_coordinate=index,
                        occurrence=event,
                    )
                    for index, event in enumerate(actual_events)
                )
                migration_refs = tuple(
                    bind_timeline_input_occurrence(
                        input_account_root=_input_account_root(actual_input_account),
                        population_kind=TimelineInputPopulationKind.MIGRATION_EVENT,
                        population=actual_migrations,
                        occurrence_coordinate=index,
                        occurrence=event,
                    )
                    for index, event in enumerate(actual_migrations)
                )

    checked_composition: TimelineCheckedHistoryComposition | None = (
        actual_checked_history_composition
    )
    checked_expected: TimelineCheckedHistoryCompositionExpectedPopulation | None = (
        actual_checked_history_expected_population
    )
    ordinary_composition: TimelineOrdinaryHistoryComposition | None = (
        actual_ordinary_history_composition
    )
    ordinary_expected: TimelineOrdinaryHistoryCompositionExpectedPopulation | None = (
        actual_ordinary_history_expected_population
    )
    if ordinary_composition is not None and ordinary_expected is not None:
        if ordinary_composition.parent_receiving_input is None:
            refuse(
                TimelineParentCompositionRefusalCode.CHECKED_COMPOSITION,
                "ordinary_history_composition.parent_receiving_input",
                "ordinary parent composition requires the exact original receiving custody subject",
            )
        elif ordinary_composition.parent_receiving_input is not receiving_input:
            refuse(
                TimelineParentCompositionRefusalCode.CHECKED_COMPOSITION,
                "ordinary_history_composition.parent_receiving_input",
                "ordinary composition subject differs from the exact original parent input",
            )
        if ordinary_expected is not ordinary_composition.expected_population:
            refuse(
                TimelineParentCompositionRefusalCode.CHECKED_COMPOSITION,
                "ordinary_history_composition.expected_population",
                "the independently retained ordinary population is not the exact population bound into the composition",
            )
        if (
            ordinary_expected.affected_work_id != actual_base.statute_id
            or ordinary_expected.compiler_input_account_root
            != _input_account_root(actual_input_account)
            or ordinary_expected.base_value_root != actual_input_account.base_root
            or ordinary_expected.base_snapshot_root != population.initial_state.snapshot_root
            or ordinary_expected.base_revision != population.initial_revision
            or ordinary_expected.final_snapshot_root
            != receiving_input.finalization.before_state.snapshot_root
            or ordinary_expected.final_revision
            != receiving_input.finalization.before_revision
        ):
            refuse(
                TimelineParentCompositionRefusalCode.CHECKED_COMPOSITION,
                "ordinary_history_composition.expected_population",
                "ordinary population compiler, base, initial, or pre-finalizer endpoint differs from the actual parent invocation",
            )
        composition_check = check_timeline_ordinary_history_composition(
            ordinary_composition,
            expected_population=ordinary_expected,
            actual_operations=actual_ops,
            actual_temporal_events=actual_events,
            actual_migration_events=actual_migrations,
        )
        if type(composition_check) is not TimelineOrdinaryHistoryCompositionAgreement:
            refuse(
                TimelineParentCompositionRefusalCode.CHECKED_COMPOSITION,
                composition_check.path,
                composition_check.detail,
            )
    elif checked_composition is None or checked_expected is None:
        refuse(
            TimelineParentCompositionRefusalCode.CHECKED_COMPOSITION,
            "checked_history_composition",
            "the actual parent receiver did not receive both the typed composition and its separate expected population",
        )
    else:
        if checked_composition.parent_receiving_input is not receiving_input:
            refuse(
                TimelineParentCompositionRefusalCode.CHECKED_COMPOSITION,
                "checked_history_composition.parent_receiving_input",
                "lower composition subject is missing or differs from the exact original parent input",
            )
        if checked_expected is not checked_composition.expected_population:
            refuse(
                TimelineParentCompositionRefusalCode.CHECKED_COMPOSITION,
                "checked_history_composition.expected_population",
                "the independently retained parent composition population is not the exact population bound into the composition",
            )
        if (
            checked_expected.affected_work_id != actual_base.statute_id
            or checked_expected.compiler_input_account_root
            != _input_account_root(actual_input_account)
            or checked_expected.base_value_root != actual_input_account.base_root
            or checked_expected.base_snapshot_root
            != population.initial_state.snapshot_root
            or checked_expected.base_revision != population.initial_revision
            or checked_expected.final_snapshot_root
            != receiving_input.finalization.before_state.snapshot_root
            or checked_expected.final_revision
            != receiving_input.finalization.before_revision
        ):
            refuse(
                TimelineParentCompositionRefusalCode.CHECKED_COMPOSITION,
                "checked_history_composition.expected_population",
                "checked population compiler, base, initial, or pre-finalizer source-run final endpoint differs from the actual parent invocation",
            )
        checked_terminals = tuple(
            terminal
            for terminal in terminals
            if terminal.checked_wave_evidence is not None
        )
        expected_waves = tuple(
            terminal.expected_source_wave for terminal in checked_terminals
        )
        checked_waves = tuple(
            terminal.checked_wave_evidence for terminal in checked_terminals
        )
        if (
            any(wave is None for wave in expected_waves)
            or any(wave is None for wave in checked_waves)
            or tuple(wave for wave in expected_waves if wave is not None)
            != checked_expected.waves
            or tuple(wave for wave in checked_waves if wave is not None)
            != checked_composition.waves
        ):
            refuse(
                TimelineParentCompositionRefusalCode.CHECKED_COMPOSITION,
                "checked_history_composition.waves",
                "actual checked source terminals do not preserve the original selected checked-wave population",
            )
        else:
            exact_expected_waves = tuple(
                wave for wave in expected_waves if wave is not None
            )
            exact_waves = tuple(wave for wave in checked_waves if wave is not None)
            checked_slot_indexes = tuple(
                index
                for index, terminal in enumerate(terminals)
                if terminal.checked_wave_evidence is not None
            )
            selected_ids = frozenset(
                terminal.source_work_id for terminal in checked_terminals
            )
            if checked_slot_indexes != tuple(sorted(checked_slot_indexes)):
                refuse(
                    TimelineParentCompositionRefusalCode.CHECKED_COMPOSITION,
                    "checked_history_composition.wave_order",
                    "selected checked source waves are not in original plan order",
                )
            if relation is not None and all(
                value is not None
                for value in (
                    actual_operations,
                    actual_temporal_events,
                    actual_migration_events,
                )
            ):
                from bisect import bisect_right

                from lawvm.core.operation_calculus import (
                    project_operation_identity_population,
                )
                slot_indexes = {
                    slot.source_work_id: slot.order_index for slot in slots
                }
                wave_dates = tuple(wave.effective_date for wave in exact_expected_waves)
                if any(date is None for date in wave_dates):
                    refuse(
                        TimelineParentCompositionRefusalCode.CHECKED_COMPOSITION,
                        "checked_history_composition.wave_dates",
                        "an original checked source wave has no fixed effective date",
                    )
                else:
                    typed_wave_dates = tuple(
                        date for date in wave_dates if date is not None
                    )

                    def ordinary_interval_index(
                        source_work_id: str | None,
                        effective: str,
                    ) -> int:
                        if effective:
                            return bisect_right(typed_wave_dates, effective)
                        if source_work_id is None or source_work_id not in slot_indexes:
                            raise ValueError(
                                "ordinary event lacks both its original source slot and effective date"
                            )
                        source_slot = slot_indexes[source_work_id]
                        return sum(index < source_slot for index in checked_slot_indexes)

                    interval_operation_roots: list[list[str]] = [
                        [] for _ in range(len(exact_waves) + 1)
                    ]
                    core_operations = tuple(
                        build_legal_operation_without_scope_confidence(operation)
                        for operation in actual_ops
                    )
                    identity_rows = project_operation_identity_population(
                        core_operations
                    ).rows
                    if len(identity_rows) != len(actual_ops):
                        refuse(
                            TimelineParentCompositionRefusalCode.CHECKED_COMPOSITION,
                            "checked_history_composition.operation_occurrences",
                            "the actual prepared operation tuple does not have one identity row per occurrence",
                        )
                    else:
                        for coordinate, operation in enumerate(actual_ops):
                            if operation.source is None:
                                refuse(
                                    TimelineParentCompositionRefusalCode.CHECKED_COMPOSITION,
                                    f"prepared_operations[{coordinate}].source",
                                    "ordinary compiler operation lost its exact original source subject",
                                )
                                continue
                            source_id = operation.source.statute_id
                            source_slot = slot_indexes.get(source_id)
                            if source_slot is None or source_id in selected_ids:
                                refuse(
                                    TimelineParentCompositionRefusalCode.CHECKED_COMPOSITION,
                                    f"prepared_operations[{coordinate}].source",
                                    "ordinary compiler operation is foreign or re-emits an original checked selected source",
                                )
                                continue
                            interval_index = sum(
                                index < source_slot for index in checked_slot_indexes
                            )
                            interval_operation_roots[interval_index].append(
                                identity_rows[coordinate]
                                .producer_identity.producer_occurrence_root
                            )

                    interval_event_roots: list[list[str]] = [
                        [] for _ in range(len(exact_waves) + 1)
                    ]
                    for row in relation.temporal_event_occurrences:
                        event = row.prepared_event
                        source_id = (
                            slots[row.source_terminal_index].source_work_id
                            if row.source_terminal_index is not None
                            else event.source.statute_id
                            if event.source is not None
                            else None
                        )
                        try:
                            interval_index = ordinary_interval_index(
                                source_id, event.effective
                            )
                        except ValueError as exc:
                            refuse(
                                TimelineParentCompositionRefusalCode.CHECKED_COMPOSITION,
                                "prepared_temporal_events",
                                str(exc),
                            )
                        else:
                            interval_event_roots[interval_index].append(
                                _temporal_event_occurrence_root(event)
                            )

                    interval_migration_roots: list[list[str]] = [
                        [] for _ in range(len(exact_waves) + 1)
                    ]

                    expected_intervals: list[
                        TimelineHistoryCompositionOrdinaryInterval
                    ] = []
                    for interval_index in range(len(exact_waves) + 1):
                        before_wave = (
                            exact_waves[interval_index - 1]
                            if interval_index > 0
                            else None
                        )
                        after_wave = (
                            exact_waves[interval_index]
                            if interval_index < len(exact_waves)
                            else None
                        )
                        operation_occurrence_roots = tuple(
                            interval_operation_roots[interval_index]
                        )
                        temporal_event_occurrence_roots = tuple(
                            interval_event_roots[interval_index]
                        )
                        migration_event_occurrence_roots = tuple(
                            interval_migration_roots[interval_index]
                        )
                        duplicate_occurrence_field = next(
                            (
                                field_name
                                for field_name, roots in (
                                    (
                                        "operation_occurrence_roots",
                                        operation_occurrence_roots,
                                    ),
                                    (
                                        "temporal_event_occurrence_roots",
                                        temporal_event_occurrence_roots,
                                    ),
                                    (
                                        "migration_event_occurrence_roots",
                                        migration_event_occurrence_roots,
                                    ),
                                )
                                if len(roots) != len(set(roots))
                            ),
                            None,
                        )
                        if duplicate_occurrence_field is not None:
                            refuse(
                                TimelineParentCompositionRefusalCode.CHECKED_COMPOSITION,
                                (
                                    "checked_history_composition.ordinary_intervals"
                                    f"[{interval_index}].{duplicate_occurrence_field}"
                                ),
                                (
                                    "ordinary interval occurrence roots must preserve "
                                    "unique occurrences before interval construction"
                                ),
                            )
                            continue
                        expected_intervals.append(
                            TimelineHistoryCompositionOrdinaryInterval(
                                before_source_subject_root=(
                                    None
                                    if before_wave is None
                                    else before_wave.source_subject_root
                                ),
                                after_source_subject_root=(
                                    None
                                    if after_wave is None
                                    else after_wave.source_subject_root
                                ),
                                before_state_root=(
                                    population.initial_state.snapshot_root
                                    if before_wave is None
                                    else before_wave.process_post_state_root
                                ),
                                after_state_root=(
                                    receiving_input.finalization.before_state.snapshot_root
                                    if after_wave is None
                                    else after_wave.process_pre_state_root
                                ),
                                before_revision=(
                                    population.initial_revision
                                    if before_wave is None
                                    else before_wave.process_post_revision
                                ),
                                after_revision=(
                                    receiving_input.finalization.before_revision
                                    if after_wave is None
                                    else after_wave.process_pre_revision
                                ),
                                operation_occurrence_roots=operation_occurrence_roots,
                                temporal_event_occurrence_roots=(
                                    temporal_event_occurrence_roots
                                ),
                                migration_event_occurrence_roots=(
                                    migration_event_occurrence_roots
                                ),
                            )
                        )
                    if tuple(expected_intervals) != checked_composition.ordinary_intervals:
                        refuse(
                            TimelineParentCompositionRefusalCode.CHECKED_COMPOSITION,
                            "checked_history_composition.ordinary_intervals",
                            "retained ordinary interval endpoints and occurrence roots do not reconstruct from this invocation's parent checkpoints and prepared tuples",
                        )

        influence_siblings = tuple(
            terminal
            for terminal in terminals
            if (
                terminal.checked_wave_evidence is None
                and terminal.source_compilation_history_account is not None
                and terminal.source_compilation_history_account.influence_count >= 1
            )
        )
        sibling_negative = checked_composition.sibling_source_negative
        if checked_composition.waves:
            if sibling_negative is None and influence_siblings:
                refuse(
                    TimelineParentCompositionRefusalCode.CHECKED_COMPOSITION,
                    "checked_history_composition.sibling_source_negative",
                    "missing sibling source-compilation influence account is not a proved vacancy",
                )
            elif sibling_negative is not None:
                matching_siblings = tuple(
                    terminal
                    for terminal in influence_siblings
                    if (
                        terminal.source_compilation_history_account
                        is sibling_negative.account
                        and terminal.source_work_id == sibling_negative.source_work_id
                        and terminal.order_index == sibling_negative.source_slot_order
                    )
                )
                if (
                    len(matching_siblings) != 1
                    or len(influence_siblings) != 1
                    or sibling_negative.account.affected_work_id != population.parent_id
                ):
                    refuse(
                        TimelineParentCompositionRefusalCode.CHECKED_COMPOSITION,
                        "checked_history_composition.sibling_source_negative",
                        "sibling source-negative does not join the exact parent source slot",
                    )
        elif sibling_negative is not None:
            refuse(
                TimelineParentCompositionRefusalCode.CHECKED_COMPOSITION,
                "checked_history_composition.sibling_source_negative",
                "zero-wave retained influence composition refuses a sibling source-negative",
            )

        composition_result = check_timeline_checked_history_composition(
            checked_composition,
            expected_population=checked_expected,
        )
        if type(composition_result) is not TimelineCheckedHistoryCompositionAgreement:
            refuse(
                TimelineParentCompositionRefusalCode.CHECKED_COMPOSITION,
                "checked_history_composition",
                f"the independent Core checked-composition relation refused: {composition_result.code.value}:{composition_result.path}",
            )

    finalization = receiving_input.finalization
    if (
        finalization.before_state.to_ir_node() != previous_state.to_ir_node()
        or finalization.before_revision != previous_revision
    ):
        refuse(
            TimelineParentCompositionRefusalCode.FINALIZATION_INSTALLATION,
            "finalization.before_state",
            "actual finalizer input does not join the last parent process return",
        )
    if finalization.returned_state.to_ir_node() != finalization.before_state.to_ir_node():
        refuse(
            TimelineParentCompositionRefusalCode.FINALIZATION_BODY_LOSS,
            "finalization.returned_state",
            "actual finalizer changed the complete canonical parent body",
        )
    if (
        finalization.installed_state.to_ir_node()
        != finalization.returned_state.to_ir_node()
        or finalization.raw_parent_return.to_ir_node()
        != finalization.installed_state.to_ir_node()
        or finalization.installed_revision != finalization.before_revision + 1
        or finalization.returned_revision != finalization.installed_revision
        or finalization.raw_parent_return_revision != finalization.installed_revision
    ):
        refuse(
            TimelineParentCompositionRefusalCode.FINALIZATION_INSTALLATION,
            "finalization.installed_state",
            "finalizer result, actual installation, and raw parent return do not join",
        )
    if (
        finalization.operations_before != finalization.operations_after
        or finalization.temporal_events_before != finalization.temporal_events_after
        or finalization.migration_events_before != finalization.migration_events_after
        or finalization.write_receipts_before != finalization.write_receipts_after
    ):
        refuse(
            TimelineParentCompositionRefusalCode.FINALIZATION_INSTALLATION,
            "finalization.process_populations",
            "finalizer changed an operation, event, migration, or write-receipt population",
        )
    if not findings:
        checked_complete = checked_composition is not None and checked_expected is not None
        ordinary_complete = ordinary_composition is not None and ordinary_expected is not None
        if (checked_composition is None) != (checked_expected is None):
            raise ValueError("Core parent agreement composition and population must join")
        if (ordinary_composition is None) != (ordinary_expected is None):
            raise ValueError(
                "Core parent agreement ordinary composition and population must join"
            )
        if checked_complete and ordinary_complete:
            raise ValueError(
                "Core parent agreement cannot join checked and ordinary composition"
            )
        if checked_complete:
            if (
                type(checked_composition) is not TimelineCheckedHistoryComposition
                or type(checked_expected) is not TimelineCheckedHistoryCompositionExpectedPopulation
            ):
                raise TypeError("Core parent agreement composition must be exact")
            history: TimelineParentCompositionHistory = TimelineParentCheckedCompositionRelation(
                composition=checked_composition,
                expected_population=checked_expected,
            )
        elif ordinary_complete:
            if (
                type(ordinary_composition) is not TimelineOrdinaryHistoryComposition
                or type(ordinary_expected)
                is not TimelineOrdinaryHistoryCompositionExpectedPopulation
            ):
                raise TypeError("Core parent agreement ordinary composition must be exact")
            history = TimelineParentOrdinaryCompositionRelation(
                composition=ordinary_composition,
                expected_population=ordinary_expected,
            )
        else:
            raise ValueError("Core parent agreement composition and population must join")
        return TimelineParentCompositionAgreement(
            parent_receiving_input=receiving_input,
            actual_input_account=actual_input_account,
            operation_occurrence_refs=operation_refs,
            temporal_event_occurrence_refs=event_refs,
            migration_occurrence_refs=migration_refs,
            history=history,
        )
    return TimelineParentCompositionDisagreement(
        code=findings[0].code,
        path=findings[0].path,
        detail=findings[0].detail,
        findings=tuple(findings),
        parent_receiving_input=receiving_input,
    )


TimelineCheckedHistoryCompositionCheckResult = (
    TimelineCheckedHistoryCompositionAgreement
    | TimelineCheckedHistoryCompositionDisagreement
)


def check_timeline_checked_history_composition(
    composition: TimelineCheckedHistoryComposition,
    *,
    expected_population: TimelineCheckedHistoryCompositionExpectedPopulation | None = None,
) -> TimelineCheckedHistoryCompositionCheckResult:
    """Reconstruct the prestate sequence and whole-population joins.

    This checker consumes intact per-wave accounts.  It never creates an
    aggregate history account, selects a precedence order, or writes a
    timeline.  Expected source members and process checkpoints are separate
    immutable inputs captured before this candidate relation is assembled.
    """

    if type(composition) is not TimelineCheckedHistoryComposition:
        raise TypeError("composition checker requires an exact composition carrier")

    def disagreement(
        code: TimelineCheckedHistoryCompositionDisagreementCode,
        path: str,
        detail: str,
    ) -> TimelineCheckedHistoryCompositionDisagreement:
        return TimelineCheckedHistoryCompositionDisagreement(
            code=code,
            path=path,
            detail=detail[:400],
            composition_root=composition.composition_root,
            composition=composition,
            supplied_expected_population=expected_population,
        )

    if expected_population is not None and type(
        expected_population
    ) is not TimelineCheckedHistoryCompositionExpectedPopulation:
        raise TypeError("composition receiver requires an exact retained expectation")
    expected = (
        composition.expected_population
        if expected_population is None
        else expected_population
    )
    if composition.expected_population != expected:
        return disagreement(
            TimelineCheckedHistoryCompositionDisagreementCode.POPULATION,
            "expected_population",
            "returned composition differs from the separately retained source and interval expectation",
        )
    retained_account = composition.retained_unresolved_influence_account
    if retained_account is not None:
        if composition.waves or expected.waves:
            return disagreement(
                TimelineCheckedHistoryCompositionDisagreementCode.POPULATION,
                "waves",
                "zero-wave retained influence refuses nonempty waves",
            )
        if composition.ordinary_intervals != expected.ordinary_intervals:
            return disagreement(
                TimelineCheckedHistoryCompositionDisagreementCode.ORDINARY_INTERVAL,
                "ordinary_intervals",
                "ordinary bridge population differs from the independently retained intervals",
            )
        if len(composition.ordinary_intervals) != 1:
            return disagreement(
                TimelineCheckedHistoryCompositionDisagreementCode.ORDINARY_INTERVAL,
                "ordinary_intervals",
                "zero-wave influence composition requires exactly one ordinary interval",
            )
        core1 = check_timeline_complete_history_input_account(retained_account)
        if type(core1) is not TimelineCompleteHistoryInputAgreement:
            return disagreement(
                TimelineCheckedHistoryCompositionDisagreementCode.POPULATION,
                "retained_unresolved_influence_account",
                "retained influence account does not independently satisfy CORE-1 closure",
            )
        if retained_account.influence_count < 1:
            return disagreement(
                TimelineCheckedHistoryCompositionDisagreementCode.POPULATION,
                "retained_unresolved_influence_account.influence_count",
                "zero-wave retained influence requires positive unresolved influence",
            )
        return TimelineCheckedHistoryCompositionAgreement(
            composition_root=composition.composition_root,
            checked_wave_count=0,
            checked_terminal_count=(
                retained_account.history_input_terminal_count
            ),
            checked_committed_count=(
                retained_account.committed_version_terminal_count
            ),
            checked_influence_count=retained_account.influence_count,
        )
    sibling = composition.sibling_source_negative
    sibling_influence_count = 0
    if (
        composition.parent_receiving_input is not None
        and composition.waves
        and sibling is None
    ):
        omitted_siblings = tuple(
            terminal
            for terminal in composition.parent_receiving_input.source_terminals
            if (
                terminal.checked_wave_evidence is None
                and terminal.source_compilation_history_account is not None
                and terminal.source_compilation_history_account.influence_count >= 1
            )
        )
        if omitted_siblings:
            return disagreement(
                TimelineCheckedHistoryCompositionDisagreementCode.POPULATION,
                "sibling_source_negative",
                "missing sibling source-compilation influence account is not a proved vacancy",
            )
    if sibling is not None:
        if len(composition.waves) != 1 or len(expected.waves) != 1:
            return disagreement(
                TimelineCheckedHistoryCompositionDisagreementCode.POPULATION,
                "waves",
                "single-wave sibling source-negative composition requires exactly one checked wave",
            )
        sibling_account = sibling.account
        if sibling_account.affected_work_id != expected.affected_work_id:
            return disagreement(
                TimelineCheckedHistoryCompositionDisagreementCode.POPULATION,
                "sibling_source_negative.account.affected_work_id",
                "sibling source-negative must join the affected work",
            )
        if sibling_account.committed_version_terminal_count != 0:
            return disagreement(
                TimelineCheckedHistoryCompositionDisagreementCode.POPULATION,
                "sibling_source_negative.account.committed_version_terminal_count",
                "sibling source-negative emits zero positive versions",
            )
        if (
            sibling_account.source_account_roots is not None
            or sibling_account.source_compilation_provenance is None
        ):
            return disagreement(
                TimelineCheckedHistoryCompositionDisagreementCode.POPULATION,
                "sibling_source_negative.account",
                "sibling source-negative refuses checked origin and requires compilation provenance",
            )
        if sibling_account.influence_count < 1:
            return disagreement(
                TimelineCheckedHistoryCompositionDisagreementCode.POPULATION,
                "sibling_source_negative.account.influence_count",
                "sibling source-negative requires positive retained unresolved influence",
            )
        sibling_core = check_timeline_complete_history_input_account(sibling_account)
        if type(sibling_core) is not TimelineCompleteHistoryInputAgreement:
            return disagreement(
                TimelineCheckedHistoryCompositionDisagreementCode.POPULATION,
                "sibling_source_negative.account",
                "sibling source-negative account does not independently satisfy CORE-1 closure",
            )
        wave_history_roots = tuple(
            wave.account.history_input_account_root for wave in composition.waves
        )
        if sibling_account.history_input_account_root in wave_history_roots:
            return disagreement(
                TimelineCheckedHistoryCompositionDisagreementCode.POPULATION,
                "sibling_source_negative.account.history_input_account_root",
                "sibling source-negative duplicates a checked wave history account",
            )
        wave_influence_roots = {
            influence.history_input_terminal_root
            for wave in composition.waves
            for influence in wave.account.influence_account.influences
        }
        sibling_influence_roots = {
            influence.history_input_terminal_root
            for influence in sibling_account.influence_account.influences
        }
        if wave_influence_roots.intersection(sibling_influence_roots):
            return disagreement(
                TimelineCheckedHistoryCompositionDisagreementCode.POPULATION,
                "sibling_source_negative.account.influence_account",
                "sibling source-negative duplicates a checked wave influence terminal",
            )
        if composition.parent_receiving_input is not None:
            slot_matches = tuple(
                terminal
                for terminal in composition.parent_receiving_input.source_terminals
                if (
                    terminal.source_work_id == sibling.source_work_id
                    and terminal.order_index == sibling.source_slot_order
                    and terminal.checked_wave_evidence is None
                    and terminal.source_compilation_history_account is sibling_account
                )
            )
            if len(slot_matches) != 1:
                return disagreement(
                    TimelineCheckedHistoryCompositionDisagreementCode.POPULATION,
                    "sibling_source_negative",
                    "sibling source-negative does not join its exact parent source slot",
                )
        sibling_influence_count = sibling_account.influence_count
    if len(composition.waves) != len(expected.waves):
        return disagreement(
            TimelineCheckedHistoryCompositionDisagreementCode.POPULATION,
            "waves",
            "returned wave count differs from the independently retained source population",
        )
    # Establish exact retained account/source joins before date admission.  A
    # mandatory wave consumer claim cannot be admitted when its owned
    # disposition account is absent; this refusal does not supply a date or
    # discard the independently retained source population.
    for wave_index, (wave, source_expectation) in enumerate(
        zip(composition.waves, expected.waves, strict=True)
    ):
        path = f"waves[{wave_index}]"
        account = wave.account
        core1 = check_timeline_complete_history_input_account(account)
        if type(core1) is not TimelineCompleteHistoryInputAgreement:
            return disagreement(
                TimelineCheckedHistoryCompositionDisagreementCode.WAVE,
                f"{path}.account",
                "wave account does not independently satisfy CORE-1 closure",
            )
        source_roots = account.source_account_roots
        if source_roots is None:
            return disagreement(
                TimelineCheckedHistoryCompositionDisagreementCode.WAVE,
                f"{path}.account.source_account_roots",
                "checked composition waves require checked-stage source account roots",
            )
        if (
            wave.source_subject_root != source_expectation.source_subject_root
            or account.affecting_work_id != source_expectation.affecting_work_id
            or account.affected_work_id != source_expectation.affected_work_id
            or source_roots.checked_input_account_root
            != source_expectation.checked_input_account_root
            or source_roots.checked_closure_root
            != source_expectation.checked_closure_root
            or source_roots.checked_plan_account_root
            != source_expectation.checked_plan_account_root
            or source_roots.plan_value_root != source_expectation.plan_value_root
        ):
            return disagreement(
                TimelineCheckedHistoryCompositionDisagreementCode.WAVE,
                path,
                "wave source/plan subject differs from its pre-outcome expectation",
            )
        if source_roots.checked_disposition_root is None:
            return disagreement(
                TimelineCheckedHistoryCompositionDisagreementCode.CONSUMER,
                f"{path}.consumer_result_root",
                "mandatory wave consumer claim lacks its retained checked disposition account",
            )
    effective_dates = tuple(wave.effective_date for wave in expected.waves)
    if any(date is None for date in effective_dates):
        return disagreement(
            TimelineCheckedHistoryCompositionDisagreementCode.WAVE,
            "waves.effective_date",
            "composition requires a known fixed date for every checked wave",
        )
    typed_effective_dates = tuple(
        date for date in effective_dates if date is not None
    )
    if any(
        earlier >= later
        for earlier, later in pairwise(typed_effective_dates)
    ):
        return disagreement(
            TimelineCheckedHistoryCompositionDisagreementCode.ORDINARY_INTERVAL,
            "waves.effective_date",
            "checked waves have equal or reversed execution dates",
        )
    if composition.ordinary_intervals != expected.ordinary_intervals:
        return disagreement(
            TimelineCheckedHistoryCompositionDisagreementCode.ORDINARY_INTERVAL,
            "ordinary_intervals",
            "ordinary bridge population differs from the independently retained intervals",
        )
    all_terminal_count = 0
    committed_count = 0
    influence_count = 0
    blocked_private_positive_seen = False
    expected_wave_subjects = tuple(
        wave.source_subject_root for wave in expected.waves
    )
    for wave_index, (wave, source_expectation) in enumerate(
        zip(composition.waves, expected.waves, strict=True)
    ):
        path = f"waves[{wave_index}]"
        account = wave.account
        core1 = check_timeline_complete_history_input_account(account)
        if type(core1) is not TimelineCompleteHistoryInputAgreement:
            return disagreement(
                TimelineCheckedHistoryCompositionDisagreementCode.WAVE,
                f"{path}.account",
                "wave account does not independently satisfy CORE-1 closure",
            )
        source_roots = account.source_account_roots
        if source_roots is None:
            return disagreement(
                TimelineCheckedHistoryCompositionDisagreementCode.WAVE,
                f"{path}.account.source_account_roots",
                "checked composition waves require checked-stage source account roots",
            )
        if (
            wave.source_subject_root != source_expectation.source_subject_root
            or account.affecting_work_id != source_expectation.affecting_work_id
            or account.affected_work_id != source_expectation.affected_work_id
            or source_roots.checked_input_account_root
            != source_expectation.checked_input_account_root
            or source_roots.checked_closure_root != source_expectation.checked_closure_root
            or source_roots.checked_plan_account_root
            != source_expectation.checked_plan_account_root
            or source_roots.plan_value_root != source_expectation.plan_value_root
        ):
            return disagreement(
                TimelineCheckedHistoryCompositionDisagreementCode.WAVE,
                path,
                "wave source/plan subject differs from its pre-outcome expectation",
            )
        checked_disposition_root = source_roots.checked_disposition_root
        if wave.consumer_result_root != checked_disposition_root:
            return disagreement(
                TimelineCheckedHistoryCompositionDisagreementCode.CONSUMER,
                f"{path}.consumer_result_root",
                "consumer result differs from the checked source-account disposition",
            )
        terminals = (*account.member_terminals, *account.account_residual_terminals)
        all_terminal_count += len(terminals)
        committed_count += account.committed_version_terminal_count
        influence_count += account.influence_count
        if len(wave.members) != len(terminals):
            return disagreement(
                TimelineCheckedHistoryCompositionDisagreementCode.MEMBER,
                f"{path}.members",
                "sequence evidence does not account for every member and residual terminal",
            )
        terminal_by_key: dict[tuple[str, str | None, str], TimelineHistoryInputTerminal] = {}
        for terminal in terminals:
            key = (
                terminal.source_terminal_kind.value,
                _terminal_input_owner_ref(terminal),
                terminal.input_unit_ref,
            )
            if key in terminal_by_key:
                return disagreement(
                    TimelineCheckedHistoryCompositionDisagreementCode.MEMBER,
                    f"{path}.account",
                    "duplicate typed source unit within wave account",
                )
            terminal_by_key[key] = terminal
        evidence_by_key: dict[tuple[str, str | None, str], TimelineHistoryCompositionMemberEvidence] = {}
        for member in wave.members:
            key = (
                member.source_terminal_kind.value,
                member.input_owner_ref,
                member.input_unit_ref,
            )
            if key in evidence_by_key:
                return disagreement(
                    TimelineCheckedHistoryCompositionDisagreementCode.MEMBER,
                    f"{path}.members",
                    "duplicate sequence evidence for a source unit",
                )
            evidence_by_key[key] = member
        if set(evidence_by_key) != set(terminal_by_key):
            return disagreement(
                TimelineCheckedHistoryCompositionDisagreementCode.MEMBER,
                f"{path}.members",
                "sequence rows do not join the exact terminal population",
            )
        source_members_by_order: dict[int, str] = {}
        unpositioned_source_refs: list[str] = []
        member_unit_keys = frozenset(
            _terminal_unit_key(terminal) for terminal in account.member_terminals
        )
        for key, terminal in terminal_by_key.items():
            member = evidence_by_key[key]
            if member.terminal_root != terminal.terminal_root:
                return disagreement(
                    TimelineCheckedHistoryCompositionDisagreementCode.MEMBER,
                    f"{path}.members.{terminal.input_unit_ref}",
                    "sequence row is bound to a different terminal root",
                )
            source_member_order = _terminal_source_member_order(terminal)
            if _terminal_unit_key(terminal) in member_unit_keys:
                if source_member_order is None:
                    unpositioned_source_refs.append(terminal.input_unit_ref)
                elif source_member_order in source_members_by_order:
                    return disagreement(
                        TimelineCheckedHistoryCompositionDisagreementCode.POPULATION,
                        f"{path}.source_member_refs",
                        "source member order is duplicated within the retained denominator",
                    )
                else:
                    source_members_by_order[source_member_order] = terminal.input_unit_ref
            expected_plan_ref: str | None = None
            expected_outcome_root: str | None = None
            if (
                type(terminal) is TimelineCommittedVersionInput
                or type(terminal) is TimelineBenignNoWriteInput
            ):
                expected_plan_ref = terminal.plan_member_ref
                expected_outcome_root = terminal.checked_transition_outcome_root
            elif type(terminal) is TimelineRequiredEffectUnresolvedInput:
                expected_plan_ref = terminal.plan_member_ref
                expected_outcome_root = terminal.checked_transition_outcome_root
            expected_disposition = (
                TimelineCompositionMemberDisposition.APPLIED
                if type(terminal) is TimelineCommittedVersionInput
                else TimelineCompositionMemberDisposition.BENIGN
                if type(terminal) is TimelineBenignNoWriteInput
                else TimelineCompositionMemberDisposition.NEGATIVE
                if expected_plan_ref is not None and expected_outcome_root is not None
                else TimelineCompositionMemberDisposition.NOT_ATTEMPTED
            )
            if (
                member.source_member_order
                != _terminal_source_member_order(terminal)
                or member.plan_member_ref != expected_plan_ref
                or member.checked_transition_outcome_root != expected_outcome_root
                or member.disposition is not expected_disposition
            ):
                return disagreement(
                    TimelineCheckedHistoryCompositionDisagreementCode.MEMBER,
                    f"{path}.members.{terminal.input_unit_ref}",
                    "sequence row species or intrinsic member reference differs from its terminal",
                )
            if expected_plan_ref is not None:
                if (
                    member.sequence_index is not None
                    and (
                        type(terminal) is TimelineCommittedVersionInput
                        or type(terminal) is TimelineBenignNoWriteInput
                    )
                    and member.private_pre_attempt_revision != terminal.state_revision
                ):
                    return disagreement(
                        TimelineCheckedHistoryCompositionDisagreementCode.REVISION,
                        f"{path}.members.{terminal.input_unit_ref}.private_pre_attempt_revision",
                        "private revision differs from the retained terminal revision",
                    )
                if (
                    (
                        type(terminal) is TimelineCommittedVersionInput
                        or type(terminal) is TimelineBenignNoWriteInput
                    )
                    and terminal.transition_instant != source_expectation.effective_date
                ):
                    return disagreement(
                        TimelineCheckedHistoryCompositionDisagreementCode.MEMBER,
                        f"{path}.members.{terminal.input_unit_ref}.transition_instant",
                        "terminal legal instant differs from the retained plan date",
                    )
                if (
                    type(terminal) is TimelineRequiredEffectUnresolvedInput
                    and type(terminal.activation) is KnownEffectiveInstant
                    and terminal.activation.value != source_expectation.effective_date
                ):
                    return disagreement(
                        TimelineCheckedHistoryCompositionDisagreementCode.MEMBER,
                        f"{path}.members.{terminal.input_unit_ref}.transition_instant",
                        "unresolved terminal legal instant differs from the retained plan date",
                    )
                if (
                    type(terminal) is TimelineCommittedVersionInput
                    and member.private_after_state_root
                    != terminal.returned_afterstate_root
                ):
                    return disagreement(
                        TimelineCheckedHistoryCompositionDisagreementCode.MEMBER,
                        f"{path}.members.{terminal.input_unit_ref}.private_after_state_root",
                        "applied private successor differs from the terminal returned afterstate",
                    )
        ordered_source_refs = tuple(
            source_members_by_order[index]
            for index in sorted(source_members_by_order)
        )
        if ordered_source_refs != source_expectation.source_member_refs:
            return disagreement(
                TimelineCheckedHistoryCompositionDisagreementCode.POPULATION,
                f"{path}.source_member_refs",
                "account membership differs from the retained pre-outcome source denominator",
            )
        if tuple(sorted(unpositioned_source_refs)) != source_expectation.unpositioned_source_member_refs:
            return disagreement(
                TimelineCheckedHistoryCompositionDisagreementCode.POPULATION,
                f"{path}.unpositioned_source_member_refs",
                "unpositioned source members differ from their pre-outcome denominator",
            )
        residual_refs = tuple(
            terminal.input_unit_ref for terminal in account.account_residual_terminals
        )
        if set(residual_refs) != set(source_expectation.account_residual_refs):
            return disagreement(
                TimelineCheckedHistoryCompositionDisagreementCode.POPULATION,
                f"{path}.account_residual_refs",
                "account-only residuals differ from their pre-outcome source denominator",
            )
        sequence_members = tuple(
            member
            for member in wave.members
            if member.sequence_index is not None
        )
        sequence_members = tuple(
            sorted(sequence_members, key=lambda member: member.sequence_index)
        )
        if tuple(member.plan_member_ref for member in sequence_members) != source_expectation.plan_member_refs:
            return disagreement(
                TimelineCheckedHistoryCompositionDisagreementCode.POPULATION,
                f"{path}.plan_member_refs",
                "private sequence differs from the independently retained plan-member order",
            )
        if tuple(member.input_unit_ref for member in sequence_members) != source_expectation.plan_member_source_refs:
            return disagreement(
                TimelineCheckedHistoryCompositionDisagreementCode.POPULATION,
                f"{path}.plan_member_source_refs",
                "private plan members do not join their independently retained source units",
            )
        expected_before = wave.process_pre_state_root
        applied_before = 0
        for sequence_index, member in enumerate(sequence_members):
            row_path = f"{path}.sequence[{sequence_index}]"
            if member.sequence_index != sequence_index:
                return disagreement(
                    TimelineCheckedHistoryCompositionDisagreementCode.MEMBER,
                    row_path,
                    "private sequence index is not contiguous",
                )
            if member.private_before_state_root != expected_before:
                return disagreement(
                    TimelineCheckedHistoryCompositionDisagreementCode.PRESTATE,
                    row_path,
                    "private predecessor root does not join the preceding whole-state root",
                )
            if member.private_pre_attempt_revision != wave.process_pre_revision + applied_before:
                return disagreement(
                    TimelineCheckedHistoryCompositionDisagreementCode.REVISION,
                    row_path,
                    "private revision does not equal process pre revision plus prior applied members",
                )
            if member.disposition is TimelineCompositionMemberDisposition.APPLIED:
                if member.private_after_state_root == member.private_before_state_root:
                    return disagreement(
                        TimelineCheckedHistoryCompositionDisagreementCode.PRESTATE,
                        row_path,
                        "an applied private member must witness a changed whole state",
                    )
                expected_before = member.private_after_state_root
                applied_before += 1
            else:
                if member.private_after_state_root != member.private_before_state_root:
                    return disagreement(
                        TimelineCheckedHistoryCompositionDisagreementCode.PRESTATE,
                        row_path,
                        "non-applied private member must preserve its whole-state root",
                    )
        process_changed = wave.process_post_state_root != wave.process_pre_state_root
        if wave.consumer_disposition is TimelineCompositionConsumerDisposition.BLOCKED:
            if process_changed or wave.process_post_revision != wave.process_pre_revision:
                return disagreement(
                    TimelineCheckedHistoryCompositionDisagreementCode.CONSUMER,
                    f"{path}.process_post",
                    "blocked consumer must retain private positives without installing process state",
                )
        elif wave.consumer_disposition is TimelineCompositionConsumerDisposition.INSTALLED_CHANGED:
            if (
                not process_changed
                or wave.process_post_state_root != expected_before
                or wave.process_post_revision != wave.process_pre_revision + 1
            ):
                return disagreement(
                    TimelineCheckedHistoryCompositionDisagreementCode.CONSUMER,
                    f"{path}.process_post",
                    "changed consumer installation must equal the complete private fold at one process revision",
                )
        elif (
            process_changed
            or wave.process_post_revision != wave.process_pre_revision
            or expected_before != wave.process_pre_state_root
        ):
            return disagreement(
                TimelineCheckedHistoryCompositionDisagreementCode.CONSUMER,
                f"{path}.process_post",
                "unchanged consumer result must install no process state",
            )
        current_private_positives = tuple(
            terminal
            for key, terminal in terminal_by_key.items()
            if type(terminal) is TimelineCommittedVersionInput
            and evidence_by_key[key].disposition
            is TimelineCompositionMemberDisposition.APPLIED
        )
        if blocked_private_positive_seen and current_private_positives:
            later_terminal = current_private_positives[0]
            return disagreement(
                TimelineCheckedHistoryCompositionDisagreementCode.DEPENDENCY,
                f"{path}.members.{later_terminal.input_unit_ref}",
                "later positive follows private positive history from a blocked wave whose process state was not installed, and no retained typed prestate sufficiency relation supports that sequence",
            )
        if (
            wave.consumer_disposition is TimelineCompositionConsumerDisposition.BLOCKED
            and current_private_positives
        ):
            blocked_private_positive_seen = True
    if tuple(wave.source_subject_root for wave in composition.waves) != expected_wave_subjects:
        return disagreement(
            TimelineCheckedHistoryCompositionDisagreementCode.WAVE,
            "waves.source_subject_root",
            "process wave order differs from the retained source/run order",
        )
    previous_source: str | None = None
    previous_state = expected.base_snapshot_root
    previous_revision = expected.base_revision
    if expected.ordinary_intervals[0].before_state_root != previous_state:
        return disagreement(
            TimelineCheckedHistoryCompositionDisagreementCode.ORDINARY_INTERVAL,
            "ordinary_intervals[0].before_state_root",
            "ordinary prefix does not begin at the retained initial snapshot",
        )
    if expected.ordinary_intervals[0].before_revision != previous_revision:
        return disagreement(
            TimelineCheckedHistoryCompositionDisagreementCode.ORDINARY_INTERVAL,
            "ordinary_intervals[0].before_revision",
            "ordinary prefix does not begin at the retained initial revision",
        )
    for index, wave in enumerate(composition.waves):
        interval = expected.ordinary_intervals[index]
        if (
            interval.before_source_subject_root != previous_source
            or interval.after_source_subject_root != wave.source_subject_root
            or interval.before_state_root != previous_state
            or interval.after_state_root != wave.process_pre_state_root
            or interval.before_revision != previous_revision
            or interval.after_revision != wave.process_pre_revision
        ):
            return disagreement(
                TimelineCheckedHistoryCompositionDisagreementCode.ORDINARY_INTERVAL,
                f"ordinary_intervals[{index}]",
                "ordinary interval endpoints do not join the actual process checkpoint",
            )
        previous_source = wave.source_subject_root
        previous_state = wave.process_post_state_root
        previous_revision = wave.process_post_revision
    suffix = expected.ordinary_intervals[-1]
    if (
        suffix.before_source_subject_root != previous_source
        or suffix.after_source_subject_root is not None
        or suffix.before_state_root != previous_state
        or suffix.after_state_root != expected.final_snapshot_root
        or suffix.before_revision != previous_revision
        or suffix.after_revision != expected.final_revision
    ):
        return disagreement(
            TimelineCheckedHistoryCompositionDisagreementCode.ORDINARY_INTERVAL,
            f"ordinary_intervals[{len(expected.ordinary_intervals) - 1}]",
            "ordinary suffix does not join the last actual process checkpoint",
        )
    if len(composition.ordinary_intervals) != len(expected.ordinary_intervals):
        return disagreement(
            TimelineCheckedHistoryCompositionDisagreementCode.ORDINARY_INTERVAL,
            "ordinary_intervals",
            "ordinary interval count differs from the independently retained input population",
        )
    return TimelineCheckedHistoryCompositionAgreement(
        composition_root=composition.composition_root,
        checked_wave_count=len(composition.waves),
        checked_terminal_count=all_terminal_count,
        checked_committed_count=committed_count,
        checked_influence_count=influence_count + sibling_influence_count,
    )


def _frozen_required_effect_unresolved_terminal_wire(
    terminal: TimelineRequiredEffectUnresolvedInput,
) -> dict[str, JsonValue]:
    """Freeze one unresolved terminal body for independent influence reconstruction."""

    if type(terminal) is not TimelineRequiredEffectUnresolvedInput:
        raise TypeError(
            "frozen unresolved terminal wire requires TimelineRequiredEffectUnresolvedInput"
        )
    scope = terminal.scope
    if type(scope) is ExactInfluenceScope:
        scope_wire: dict[str, JsonValue] = {
            "kind": "exact",
            "write_region": [[kind, label] for kind, label in scope.write_region],
            "dependency_paths": list(scope.dependency_paths),
        }
    else:
        scope_wire = {"kind": "unknown", "write_region": None, "dependency_paths": None}
    activation = terminal.activation
    if type(activation) is KnownEffectiveInstant:
        activation_wire: dict[str, JsonValue] = {
            "kind": "known",
            "value": activation.value,
        }
    else:
        activation_wire = {"kind": "unknown", "value": None}
    return {
        "profile_id": terminal.profile_id,
        "source_terminal_kind": terminal.source_terminal_kind.value,
        "input_unit_ref": terminal.input_unit_ref,
        "input_owner_ref": terminal.input_owner_ref,
        "source_member_order": terminal.source_member_order,
        "affected_work_id": terminal.affected_work_id,
        "affecting_work_id": terminal.affecting_work_id,
        "compiled_occurrence_root": terminal.compiled_occurrence_root,
        "plan_member_ref": terminal.plan_member_ref,
        "checked_transition_outcome_root": terminal.checked_transition_outcome_root,
        "outer_result_reason": terminal.outer_result_reason,
        "upstream_unresolved_root": terminal.upstream_unresolved_root,
        "scope": scope_wire,
        "activation": activation_wire,
        "reason_codes": list(terminal.reason_codes),
    }


def _zero_wave_retained_unresolved_influence_projection(
    account: TimelineCheckedTransitionHistoryInputAccount,
) -> dict[str, JsonValue]:
    """Project a CORE-1 history account into the v11 retained-influence wire."""

    from lawvm.core.timeline_occurrence import (
        TIMELINE_CHECKED_HISTORY_ZERO_WAVE_RETAINED_INFLUENCE_SCHEMA,
    )

    unresolved = tuple(
        terminal
        for terminal in (
            *account.member_terminals,
            *account.account_residual_terminals,
        )
        if type(terminal) is TimelineRequiredEffectUnresolvedInput
    )
    if not unresolved:
        raise ValueError(
            "zero-wave retained influence requires reconstructible unresolved terminals"
        )
    if len(unresolved) != account.influence_count:
        raise ValueError(
            "zero-wave retained influence count does not match unresolved terminals"
        )
    ordered = tuple(sorted(unresolved, key=lambda item: item.terminal_root))

    source_account_roots_root: str | None = None
    source_compilation_provenance_root: str | None = None
    if account.source_account_roots is not None:
        source_account_roots_root = account.source_account_roots.roots_root
    if account.source_compilation_provenance is not None:
        source_compilation_provenance_root = (
            account.source_compilation_provenance.roots_root
        )
    return {
        "schema": TIMELINE_CHECKED_HISTORY_ZERO_WAVE_RETAINED_INFLUENCE_SCHEMA,
        "influence_account_root": account.influence_account.influence_account_root,
        "influence_count": account.influence_count,
        "unresolved_terminals": [
            _frozen_required_effect_unresolved_terminal_wire(terminal)
            for terminal in ordered
        ],
        "source_history_input_account_root": account.history_input_account_root,
        "profile_id": account.profile_id,
        "affecting_work_id": account.affecting_work_id,
        "source_account_roots_root": source_account_roots_root,
        "source_compilation_provenance_root": source_compilation_provenance_root,
    }


def timeline_checked_history_composition_output_projection(
    composition: TimelineCheckedHistoryComposition,
    *,
    expected_population: TimelineCheckedHistoryCompositionExpectedPopulation,
) -> dict[str, JsonValue]:
    """Capture the intact per-wave history and interval input before Core writes."""

    if type(composition) is not TimelineCheckedHistoryComposition:
        raise TypeError("composition output projection requires an exact composition")
    if type(expected_population) is not TimelineCheckedHistoryCompositionExpectedPopulation:
        raise TypeError("composition output projection requires exact retained expectations")
    if composition.expected_population != expected_population:
        raise ValueError("composition does not join the separately retained expectation")
    checked = check_timeline_checked_history_composition(
        composition,
        expected_population=expected_population,
    )
    if type(checked) is not TimelineCheckedHistoryCompositionAgreement:
        raise ValueError(
            "composition output projection requires an independently checked composition: "
            f"{checked.path}: {checked.detail}"
        )

    wave_rows: list[JsonValue] = []
    for wave in composition.waves:
        account = wave.account
        history_input = contribution_checked_transition_history_input_projection(
            account,
            _schema="timeline.checked_transition_history_input.frozen.v4",
        )
        zero_terminals = contribution_zero_output_terminals_from_account(account)
        zero_receipts = contribution_zero_output_receipts_from_terminals(
            zero_terminals
        )
        wave_rows.append(
            {
                "schema": "timeline.checked_history_composition_output_wave.v1",
                "source_subject_root": wave.source_subject_root,
                "execution_evidence_root": wave.execution_evidence_root,
                "sequence_evidence_root": wave.sequence_evidence_root,
                "process_pre_state_root": wave.process_pre_state_root,
                "process_pre_revision": wave.process_pre_revision,
                "process_post_state_root": wave.process_post_state_root,
                "process_post_revision": wave.process_post_revision,
                "consumer_disposition": wave.consumer_disposition.value,
                "consumer_result_root": wave.consumer_result_root,
                "history_input_account_root": account.history_input_account_root,
                "history_input": history_input,
                "zero_output_receipts": contribution_zero_output_receipts_projection(
                    zero_receipts
                ),
                "members": [
                    {
                        "source_terminal_kind": member.source_terminal_kind.value,
                        "input_unit_ref": member.input_unit_ref,
                        "input_owner_ref": member.input_owner_ref,
                        "source_member_order": member.source_member_order,
                        "terminal_root": member.terminal_root,
                        "plan_member_ref": member.plan_member_ref,
                        "checked_transition_outcome_root": (
                            member.checked_transition_outcome_root
                        ),
                        "disposition": member.disposition.value,
                        "sequence_index": member.sequence_index,
                        "private_before_state_root": member.private_before_state_root,
                        "private_after_state_root": member.private_after_state_root,
                        "private_pre_attempt_revision": (
                            member.private_pre_attempt_revision
                        ),
                        "evidence_root": member.evidence_root,
                    }
                    for member in wave.members
                ],
            }
        )
    interval_rows: list[JsonValue] = []
    for interval in composition.ordinary_intervals:
        interval_rows.append(
            {
                "schema": "timeline.checked_history_composition_output_interval.v1",
                "before_source_subject_root": interval.before_source_subject_root,
                "after_source_subject_root": interval.after_source_subject_root,
                "before_state_root": interval.before_state_root,
                "after_state_root": interval.after_state_root,
                "before_revision": interval.before_revision,
                "after_revision": interval.after_revision,
                "operation_occurrence_roots": list(
                    interval.operation_occurrence_roots
                ),
                "temporal_event_occurrence_roots": list(
                    interval.temporal_event_occurrence_roots
                ),
                "migration_event_occurrence_roots": list(
                    interval.migration_event_occurrence_roots
                ),
                "interval_root": interval.interval_root,
            }
        )
    projection: dict[str, JsonValue] = {
        "schema": "timeline.checked_history_composition_output.v1",
        "composition_root": composition.composition_root,
        "expected_population_root": expected_population.expected_population_root,
        "affected_work_id": expected_population.affected_work_id,
        "source_run_root": expected_population.source_run_root,
        "compiler_input_account_root": expected_population.compiler_input_account_root,
        "selected_source_subject_root": expected_population.selected_source_subject_root,
        "base_value_root": expected_population.base_value_root,
        "base_snapshot_root": expected_population.base_snapshot_root,
        "base_revision": expected_population.base_revision,
        "final_snapshot_root": expected_population.final_snapshot_root,
        "final_revision": expected_population.final_revision,
        "waves": wave_rows,
        "ordinary_intervals": interval_rows,
    }
    retained_account = composition.retained_unresolved_influence_account
    if retained_account is not None:
        projection["retained_unresolved_influence"] = (
            _zero_wave_retained_unresolved_influence_projection(retained_account)
        )
    sibling = composition.sibling_source_negative
    if sibling is not None:
        from lawvm.core.timeline_occurrence import (
            TIMELINE_CHECKED_HISTORY_SINGLE_WAVE_SIBLING_SOURCE_NEGATIVE_SCHEMA,
        )

        projection["sibling_source_negative"] = {
            "schema": (
                TIMELINE_CHECKED_HISTORY_SINGLE_WAVE_SIBLING_SOURCE_NEGATIVE_SCHEMA
            ),
            "source_work_id": sibling.source_work_id,
            "source_slot_order": sibling.source_slot_order,
            "retained_unresolved_influence": (
                _zero_wave_retained_unresolved_influence_projection(sibling.account)
            ),
        }
    return projection


def _timeline_ordinary_history_source_subject_root(
    *,
    source_work_id: str,
    affected_work_id: str,
    history_input_account_root: str | None = None,
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
) -> str:
    """Account-independent source subject: the work pair, never its position.

    Selected-sequence order is evidence carried by the ordered selected
    population and the original custody; it is not part of source identity.
    """

    if history_input_account_root is not None:
        raise ValueError(
            "ordinary selected-source subject must not be derived from a history account root"
        )
    return _identity_hash(
        {
            "schema": "timeline.ordinary_history_composition_process_source_subject.v2",
            "source_work_id": source_work_id,
            "affected_work_id": affected_work_id,
        }
    )


def _timeline_ordinary_history_source_run_root(
    *,
    selected_source_work_ids: tuple[str, ...],
    selected_source_subject_roots: tuple[str, ...],
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
) -> str:
    """Reconstruct the ordinary multi-source process run root from selected custody."""

    if len(selected_source_work_ids) != len(selected_source_subject_roots):
        raise ValueError(
            "ordinary source run root requires parallel selected work ids and subject roots"
        )
    return _identity_hash(
        {
            "schema": "timeline.ordinary_history_composition_source_run.v1",
            "selected_source_work_ids": list(selected_source_work_ids),
            "source_subject_roots": list(selected_source_subject_roots),
        }
    )


def _timeline_ordinary_migration_event_occurrence_root(
    event: MigrationEvent,
    *,
    _event_type: type[MigrationEvent] = MigrationEvent,
    _projection: Callable[[MigrationEvent], JsonValue] | None = None,
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
) -> str:
    from lawvm.core.timeline import _timeline_input_migration_projection

    if type(event) is not _event_type:
        raise TypeError("migration occurrence root requires an exact MigrationEvent")
    project = _projection or _timeline_input_migration_projection
    return _identity_hash(
        {
            "schema": "timeline.migration_event_occurrence.internal.v1",
            "event": project(event),
        }
    )


def _reconstruct_ordinary_history_interval_occurrence_assignments(
    *,
    selected_source_work_ids: tuple[str, ...],
    operations: tuple[LegalOperation, ...],
    temporal_events: tuple[TemporalEvent, ...],
    migration_events: tuple[MigrationEvent, ...],
    prepared_input_relation: TimelineParentCompilerInputRelation | None = None,
) -> tuple[tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]], ...]:
    """Rebuild per-interval occurrence populations from actual compiler tuples."""

    from lawvm.core.operation_calculus import project_operation_identity_population

    interval_count = len(selected_source_work_ids) + 1
    slot_indexes = {
        work_id: index for index, work_id in enumerate(selected_source_work_ids)
    }
    interval_operation_roots: list[list[str]] = [[] for _ in range(interval_count)]
    core_operations = tuple(
        build_legal_operation_without_scope_confidence(operation)
        for operation in operations
    )
    identity_rows = project_operation_identity_population(core_operations).rows
    if len(identity_rows) != len(operations):
        raise ValueError(
            "ordinary composition operation identity rows do not join the actual tuple"
        )
    for coordinate, operation in enumerate(operations):
        if operation.source is None:
            raise ValueError(
                f"prepared_operations[{coordinate}] lacks its original source subject"
            )
        slot_index = slot_indexes.get(operation.source.statute_id)
        if slot_index is None:
            raise ValueError(
                "ordinary composition operation names a foreign or duplicate source subject"
            )
        interval_operation_roots[slot_index].append(
            identity_rows[coordinate].producer_identity.producer_occurrence_root
        )

    interval_event_roots: list[list[str]] = [[] for _ in range(interval_count)]
    if prepared_input_relation is not None:
        for row in prepared_input_relation.temporal_event_occurrences:
            event = row.prepared_event
            if row.source_terminal_index is not None:
                interval_index = row.source_terminal_index
            elif event.source is not None:
                slot_index = slot_indexes.get(event.source.statute_id)
                if slot_index is None:
                    raise ValueError(
                        "temporal event lacks a terminal join and names a foreign source"
                    )
                interval_index = slot_index
            else:
                raise ValueError("temporal event lacks a source terminal join")
            interval_event_roots[interval_index].append(
                timeline_temporal_event_occurrence_root(event)
            )
    else:
        for event in temporal_events:
            if event.source is None:
                raise ValueError("temporal event lacks its original source subject")
            slot_index = slot_indexes.get(event.source.statute_id)
            if slot_index is None:
                raise ValueError("temporal event names a foreign source subject")
            interval_event_roots[slot_index].append(
                timeline_temporal_event_occurrence_root(event)
            )

    interval_migration_roots: list[list[str]] = [[] for _ in range(interval_count)]
    if prepared_input_relation is not None:
        for row in prepared_input_relation.migration_occurrences:
            event = row.prepared_event
            if row.source_terminal_index is not None:
                interval_index = row.source_terminal_index
            elif event.source_statute:
                slot_index = slot_indexes.get(event.source_statute)
                if slot_index is None:
                    raise ValueError(
                        "migration event lacks a terminal join and names a foreign statute"
                    )
                interval_index = slot_index
            else:
                raise ValueError("migration event lacks a source terminal join")
            interval_migration_roots[interval_index].append(
                _timeline_ordinary_migration_event_occurrence_root(event)
            )
    else:
        for event in migration_events:
            if not event.source_statute:
                raise ValueError("migration event lacks its source statute")
            slot_index = slot_indexes.get(event.source_statute)
            if slot_index is None:
                raise ValueError("migration event names a foreign source statute")
            interval_migration_roots[slot_index].append(
                _timeline_ordinary_migration_event_occurrence_root(event)
            )

    assignments: list[tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]]] = []
    for index in range(interval_count):
        operation_occurrence_roots = tuple(interval_operation_roots[index])
        temporal_event_occurrence_roots = tuple(interval_event_roots[index])
        migration_event_occurrence_roots = tuple(interval_migration_roots[index])
        for field_name, roots in (
            ("operation_occurrence_roots", operation_occurrence_roots),
            ("temporal_event_occurrence_roots", temporal_event_occurrence_roots),
            ("migration_event_occurrence_roots", migration_event_occurrence_roots),
        ):
            if len(roots) != len(set(roots)):
                raise ValueError(
                    f"ordinary_intervals[{index}].{field_name} duplicate occurrence roots"
                )
        assignments.append(
            (
                operation_occurrence_roots,
                temporal_event_occurrence_roots,
                migration_event_occurrence_roots,
            )
        )
    return tuple(assignments)


def _reconstruct_ordinary_history_selected_subjects_from_receiving(
    receiving_input: TimelineParentCompositionReceivingInput,
) -> tuple[str, ...]:
    """Rebuild the complete ordered selected-source subject relation."""

    if type(receiving_input) is not TimelineParentCompositionReceivingInput:
        raise TypeError("ordinary subject reconstruction requires exact receiving input")
    affected_work_id = receiving_input.expected_population.parent_id
    slots = receiving_input.expected_population.source_slots
    terminals = receiving_input.source_terminals
    if len(slots) != len(terminals):
        raise ValueError("receiving source slots and terminals are not aligned")
    subjects: list[str] = []
    for slot, terminal in zip(slots, terminals, strict=True):
        if slot.source_work_id != terminal.source_work_id:
            raise ValueError("receiving terminal order differs from selected slots")
        subjects.append(
            _timeline_ordinary_history_source_subject_root(
                source_work_id=terminal.source_work_id,
                affected_work_id=affected_work_id,
            )
        )
    return tuple(subjects)


def _reconstruct_ordinary_history_expected_retained_accounts_from_receiving(
    receiving_input: TimelineParentCompositionReceivingInput,
    *,
    selected_source_subject_roots: tuple[str, ...],
) -> tuple[TimelineOrdinaryHistoryCompositionExpectedRetainedAccount, ...]:
    """Rebuild the sparse retained-account subrelation from receiving custody."""

    if len(selected_source_subject_roots) != len(
        receiving_input.source_terminals
    ):
        raise ValueError("selected source subjects do not join receiving terminals")
    retained: list[TimelineOrdinaryHistoryCompositionExpectedRetainedAccount] = []
    for index, terminal in enumerate(receiving_input.source_terminals):
        account = terminal.source_compilation_history_account
        if account is None or account.influence_count < 1:
            continue
        retained.append(
            TimelineOrdinaryHistoryCompositionExpectedRetainedAccount(
                source_work_id=terminal.source_work_id,
                source_subject_root=selected_source_subject_roots[index],
                history_input_account_root=account.history_input_account_root,
                influence_account_root=account.influence_account.influence_account_root,
                influence_count=account.influence_count,
            )
        )
    return tuple(retained)


_ORDINARY_HISTORY_ORIGINAL_CUSTODY_SCHEMA = "timeline.ordinary_history_original_custody.v2"
_ORDINARY_HISTORY_ORIGINAL_SLOT_SCHEMA = "timeline.ordinary_history_original_source_slot.v2"
_ORDINARY_HISTORY_ORIGINAL_FINALIZATION_SCHEMA = (
    "timeline.ordinary_history_original_finalization.v2"
)
_ORDINARY_HISTORY_ORIGINAL_HISTORY_ACCOUNT_SCHEMA = (
    "timeline.ordinary_history_original_history_account.v2"
)
_ORDINARY_HISTORY_RECEIVING_INPUT_SCHEMA = "timeline.ordinary_history_receiving_input.v1"
_ORDINARY_HISTORY_RECEIVING_POPULATION_SCHEMA = (
    "timeline.ordinary_history_receiving_population.v1"
)
_ORDINARY_HISTORY_RECEIVING_TERMINAL_SCHEMA = (
    "timeline.ordinary_history_receiving_terminal.v2"
)
_ORDINARY_HISTORY_RECEIVING_PREPARED_SCHEMA = (
    "timeline.ordinary_history_receiving_prepared_input.v1"
)
_ORDINARY_HISTORY_RECEIVING_FINALIZATION_SCHEMA = (
    "timeline.ordinary_history_receiving_finalization.v1"
)


def _ordinary_history_receiving_input_root(
    *,
    population_root: str,
    pre_process_state_root: str,
    pre_process_revision: int,
    terminal_roots: tuple[str, ...],
    prepared_input_root: str | None,
    finalization_root: str,
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
) -> str:
    """Full receiving-input root recomputable from its component roots."""

    return _identity_hash(
        {
            "schema": _ORDINARY_HISTORY_RECEIVING_INPUT_SCHEMA,
            "population_root": population_root,
            "pre_process_state_root": pre_process_state_root,
            "pre_process_revision": pre_process_revision,
            "terminal_roots": list(terminal_roots),
            "prepared_input_root": prepared_input_root,
            "finalization_root": finalization_root,
        }
    )


def _commit_paths(paths: tuple[TreePath, ...]) -> list[JsonValue]:
    return [[[kind, label] for kind, label in path] for path in paths]


def _commit_optional_path(path: TreePath | None) -> JsonValue:
    if path is None:
        return None
    return [[kind, label] for kind, label in path]


def _commit_snapshot(snapshot: ImmutableIRStateSnapshot | None) -> JsonValue:
    if snapshot is None:
        return None
    if type(snapshot) is not ImmutableIRStateSnapshot:
        raise TypeError("receiving commitment requires an exact full-state snapshot")
    return snapshot.snapshot_root


def _commit_frontend_scope_carrier(scope: ScopeConfidence | None) -> JsonValue:
    """Exact detached value of the frontend-private scope carrier.

    Core does not interpret the carrier: it invokes the frontend-owned
    detachment, requires fresh same-type ownership, and commits the exact
    concrete type identity plus the frontend's exact field projection.  The
    detached copy must project identically to the original.
    """

    if scope is None:
        return None
    if ScopeConfidence not in type(scope).__mro__:
        raise UnregisteredScopeConfidence(scope)
    detached = scope.detached_scope_confidence()
    if type(detached) is not type(scope):
        raise TypeError("scope-confidence detachment must preserve its exact type")
    if detached is scope:
        raise TypeError("scope-confidence detachment must return fresh ownership")
    carried = scope.custody_projection()
    if detached.custody_projection() != carried:
        raise TypeError("scope-confidence detachment must preserve its exact value")
    return {
        "carrier_type": f"{type(scope).__module__}.{type(scope).__qualname__}",
        "fields": carried,
    }


def _commit_producer_occurrence_derivation(
    derivation: OperationOccurrenceDerivation | None,
) -> JsonValue:
    if derivation is None:
        return None
    if type(derivation) is not OperationOccurrenceDerivation:
        raise TypeError("receiving commitment requires an exact occurrence derivation")
    return {
        "rule_id": derivation.rule_id,
        "parent_effect_id": derivation.parent_effect_id,
        "parent_action": derivation.parent_action.value,
        "parent_target": closed_address_projection(derivation.parent_target),
    }


def _commit_operation(operation: LegalOperation) -> dict[str, JsonValue]:
    """Exact operation custody: every core field plus both detached riders.

    The closed projection excludes the frontend-private scope carrier and the
    compile-local occurrence-derivation rider.  Custody commits both so two
    operations that differ only in either rider cannot share a root; neither
    rider becomes mutation authority or core-interpreted state.
    """

    if type(operation) is not LegalOperation:
        raise TypeError("receiving commitment requires an exact LegalOperation")
    return {
        "operation": closed_legal_operation_projection(
            build_legal_operation_without_scope_confidence(operation)
        ),
        "frontend_private_scope_carrier": _commit_frontend_scope_carrier(
            operation.scope_confidence
        ),
        "producer_occurrence_derivation": _commit_producer_occurrence_derivation(
            operation.producer_occurrence_derivation
        ),
    }


def _commit_optional_operation(operation: LegalOperation | None) -> JsonValue:
    return None if operation is None else _commit_operation(operation)


def _commit_temporal_event(event: TemporalEvent) -> JsonValue:
    from lawvm.core.timeline_occurrence import _timeline_input_temporal_event_projection

    return _timeline_input_temporal_event_projection(event)


def _commit_migration_event(event: MigrationEvent) -> JsonValue:
    from lawvm.core.timeline import _timeline_input_migration_projection

    return _timeline_input_migration_projection(event)


def _commit_write_receipt(receipt: WriteReceipt) -> dict[str, JsonValue]:
    if type(receipt) is not WriteReceipt:
        raise TypeError("receiving commitment requires an exact WriteReceipt")
    divergence = receipt.divergence_kind
    anchor = receipt.source_anchor
    return {
        "op_id": receipt.op_id,
        "helper": receipt.helper,
        "action": receipt.action,
        "bound_target_path": _commit_optional_path(receipt.bound_target_path),
        "landed_primary_path": _commit_optional_path(receipt.landed_primary_path),
        "created_paths": _commit_paths(receipt.created_paths),
        "replaced_paths": _commit_paths(receipt.replaced_paths),
        "removed_paths": _commit_paths(receipt.removed_paths),
        "consumed_paths": _commit_paths(receipt.consumed_paths),
        "renumbered_paths": [
            [
                [[kind, label] for kind, label in before],
                [[kind, label] for kind, label in after],
            ]
            for before, after in receipt.renumbered_paths
        ],
        "placeholder_created_paths": _commit_paths(receipt.placeholder_created_paths),
        "placeholder_consumed_paths": _commit_paths(receipt.placeholder_consumed_paths),
        "recovery_rule_ids": list(receipt.recovery_rule_ids),
        "migration_rule_ids": list(receipt.migration_rule_ids),
        "fallback_rule_ids": list(receipt.fallback_rule_ids),
        "pre_hashes": {key: receipt.pre_hashes[key] for key in sorted(receipt.pre_hashes)},
        "post_hashes": {key: receipt.post_hashes[key] for key in sorted(receipt.post_hashes)},
        "divergence_kind": None if divergence is None else divergence.value,
        "source_anchor": (
            None if anchor is None else closed_source_anchor_projection(anchor)
        ),
    }


def _commit_optional_write_receipt(receipt: WriteReceipt | None) -> JsonValue:
    return None if receipt is None else _commit_write_receipt(receipt)


def _commit_write_audit(audit: ObservedWriteAudit) -> dict[str, JsonValue]:
    if type(audit) is not ObservedWriteAudit:
        raise TypeError("receiving commitment requires an exact ObservedWriteAudit")
    return {
        "op_id": audit.op_id,
        "observed_changed_paths": _commit_paths(audit.observed_changed_paths),
        "receipt_declared_paths": _commit_paths(audit.receipt_declared_paths),
        "undeclared_paths": _commit_paths(audit.undeclared_paths),
        "unobserved_declared_paths": _commit_paths(audit.unobserved_declared_paths),
        "audit_status": audit.audit_status,
        "matched_rule_ids": list(audit.matched_rule_ids),
    }


def _commit_optional_write_audit(audit: ObservedWriteAudit | None) -> JsonValue:
    return None if audit is None else _commit_write_audit(audit)


def _commit_mutation_event(event: MutationEvent) -> dict[str, JsonValue]:
    from lawvm.core.frozen_values import _jsonable_value

    if type(event) is not MutationEvent:
        raise TypeError("receiving commitment requires an exact MutationEvent")
    witness = event.operation_parse_witness
    witness_row: JsonValue = None
    if witness is not None:
        resolution = witness.resolution
        resolution_row: JsonValue = None
        if resolution is not None:
            resolution_row = {
                "resolver_rule_id": resolution.resolver_rule_id,
                "antecedent_span": (
                    None
                    if resolution.antecedent_span is None
                    else [resolution.antecedent_span[0], resolution.antecedent_span[1]]
                ),
                "context": _jsonable_value(
                    resolution.context,
                    path="MutationEvent.operation_parse_witness.resolution.context",
                ),
            }
        witness_row = {
            "rule_id": witness.rule_id,
            "source_span": (
                None
                if witness.source_span is None
                else [witness.source_span[0], witness.source_span[1]]
            ),
            "resolution": resolution_row,
        }
    return {
        "op_id": event.op_id,
        "source_statute": event.source_statute,
        "action": event.action,
        "helper": event.helper,
        "outcome": event.outcome,
        "source_effective": event.source_effective,
        "resolved_target_ordinals": [
            [index, ordinal] for index, ordinal in event.resolved_target_ordinals
        ],
        "resolved_destination_ordinals": [
            [index, ordinal] for index, ordinal in event.resolved_destination_ordinals
        ],
        "intrinsic_operation_id": event.intrinsic_operation_id,
        "operation_parse_witness": witness_row,
        "resolved_target_path": _commit_optional_path(event.resolved_target_path),
        "parent_path": _commit_optional_path(event.parent_path),
        "declared_allowances": [
            {
                "kind": allowance.kind,
                "paths": _commit_paths(allowance.paths),
                "rule_id": allowance.rule_id,
                "note": allowance.note,
            }
            for allowance in event.declared_allowances
        ],
        "consumed_paths": _commit_paths(event.consumed_paths),
        "created_paths": _commit_paths(event.created_paths),
        "removed_paths": _commit_paths(event.removed_paths),
        "replaced_paths": _commit_paths(event.replaced_paths),
        "replaced_coordinates": [
            {
                "root": coordinate.root,
                "path": [[kind, label] for kind, label in coordinate.path],
                "ordinals": [[index, ordinal] for index, ordinal in coordinate.ordinals],
            }
            for coordinate in event.replaced_coordinates
        ],
        "renumbered_paths": [
            [
                [[kind, label] for kind, label in before],
                [[kind, label] for kind, label in after],
            ]
            for before, after in event.renumbered_paths
        ],
        "placeholder_created_paths": _commit_paths(event.placeholder_created_paths),
        "placeholder_consumed_paths": _commit_paths(event.placeholder_consumed_paths),
        "used_fallback_tags": list(event.used_fallback_tags),
        "failure_reason": event.failure_reason,
        "reason_code": event.reason_code,
    }


def _commit_path_state(state: TimelineParentAppliedPathState | None) -> JsonValue:
    if state is None:
        return None
    return {
        "path": [[kind, label] for kind, label in state.path],
        "before_node": closed_ir_projection(state.before_node),
        "after_node": closed_ir_projection(state.after_node),
    }


def _commit_audit_refinement(
    refinement: ObservedCompleteSectionReplaceAuditRefinement | None,
) -> JsonValue:
    if refinement is None:
        return None
    return {
        "profile_id": refinement.profile_id,
        "original_operation": _commit_operation(refinement.original_operation),
        "pre_refinement_receipt": _commit_write_receipt(refinement.pre_refinement_receipt),
        "complete_physical_audit": _commit_write_audit(refinement.complete_physical_audit),
        "producer_observed_paths": _commit_paths(refinement.producer_observed_paths),
        "canonicalized_observed_paths": _commit_paths(
            refinement.canonicalized_observed_paths
        ),
        "refinement_selected_paths": _commit_paths(refinement.refinement_selected_paths),
    }


def _commit_applied_member(
    member: TimelineParentAppliedMemberEvidence,
) -> dict[str, JsonValue]:
    return {
        "source_operation": _commit_optional_operation(member.source_operation),
        "normalized_operation": _commit_optional_operation(member.normalized_operation),
        "disposition": member.disposition,
        "write_receipt": _commit_optional_write_receipt(member.write_receipt),
        "write_audit": _commit_optional_write_audit(member.write_audit),
        "boundary_disposition": member.boundary_disposition,
        "boundary_diagnostic_code": member.boundary_diagnostic_code,
        "out_of_scope_paths": _commit_paths(member.out_of_scope_paths),
        "path_states": [_commit_path_state(row) for row in member.path_states],
        "exact_target_state": _commit_path_state(member.exact_target_state),
        "migration_events": [
            _commit_migration_event(event) for event in member.migration_events
        ],
        "apply_sequence": member.apply_sequence,
        "process_before_revision": member.process_before_revision,
        "process_after_revision": member.process_after_revision,
        "full_tree_before": _commit_snapshot(member.full_tree_before),
        "full_tree_after": _commit_snapshot(member.full_tree_after),
        "complete_section_replace_audit_refinement": _commit_audit_refinement(
            member.complete_section_replace_audit_refinement
        ),
    }


def _commit_projected_sparse_node_delta(
    delta: TimelineProjectedSparseNodeDelta,
) -> dict[str, JsonValue]:
    if type(delta) is not TimelineProjectedSparseNodeDelta:
        raise TypeError("receiving commitment requires an exact projected sparse delta")
    return {
        "before_node": closed_ir_projection(delta.before_node),
        "after_node": closed_ir_projection(delta.after_node),
        "removed_attributes": [
            {
                "name": row.name,
                "original_value": to_wire_jsonable(row.original_value),
            }
            for row in delta.removed_attributes
        ],
        "child_deltas": [
            _commit_projected_sparse_node_delta(row) for row in delta.child_deltas
        ],
    }


def _commit_projected_sparse_operation_pair(
    pair: TimelineProjectedSparseOperationPair,
) -> dict[str, JsonValue]:
    if type(pair) is not TimelineProjectedSparseOperationPair:
        raise TypeError("receiving commitment requires an exact projected sparse pair")
    return {
        "candidate_operation": _commit_operation(pair.candidate_operation),
        "final_operation": _commit_operation(pair.final_operation),
        "payload_delta": (
            None
            if pair.payload_delta is None
            else _commit_projected_sparse_node_delta(pair.payload_delta)
        ),
        "provenance_before": list(pair.provenance_before),
        "provenance_after": list(pair.provenance_after),
    }


def _commit_projected_sparse_region(
    region: TimelineParentProjectedSparseTargetRegion,
) -> dict[str, JsonValue]:
    if type(region) is not TimelineParentProjectedSparseTargetRegion:
        raise TypeError("receiving commitment requires an exact projected sparse region")
    return {
        "operation_pair": _commit_projected_sparse_operation_pair(region.operation_pair),
        "storage_path": _commit_optional_path(region.storage_path),
        "before_node": closed_ir_projection(region.before_node),
        "attempted_node": closed_ir_projection(region.attempted_node),
        "returned_node": closed_ir_projection(region.returned_node),
    }


def _commit_projected_sparse_relation(
    relation: TimelineParentProjectedSparseMemberEmissionRelation,
) -> dict[str, JsonValue]:
    if type(relation) is not TimelineParentProjectedSparseMemberEmissionRelation:
        raise TypeError("receiving commitment requires an exact projected sparse relation")
    correspondence = relation.payload_correspondence
    if type(correspondence) is not UnassignedSparseSiblingPreserveCorrespondence:
        raise TypeError(
            "receiving commitment requires the unchanged unassigned-sparse correspondence"
        )
    return {
        "kind": type(relation).__name__,
        "member": _commit_applied_member(relation.member),
        "original_candidate": _commit_operation(relation.original_candidate),
        "final_operation": _commit_operation(relation.final_operation),
        "payload_correspondence": {
            "kind": type(correspondence).__name__,
            "payload_completeness": dict(
                to_wire_jsonable(correspondence.payload_completeness.to_dict())
            ),
            "leftover_tokens": list(correspondence.leftover_tokens),
            "rows": [
                {
                    "slot_token": row.slot_token,
                    "carried_canonical_path": _commit_optional_path(row.carried_canonical_path),
                    "carried_storage_path": _commit_optional_path(row.carried_storage_path),
                    "enclosing_section_path": _commit_optional_path(row.enclosing_section_path),
                    "before_node_hash": row.before_node_hash,
                    "after_node_hash": row.after_node_hash,
                    "preparation_revision": row.preparation_revision,
                }
                for row in correspondence.rows
            ],
        },
        "operation_pair": _commit_projected_sparse_operation_pair(relation.operation_pair),
        "storage_root_prefix": _commit_optional_path(relation.storage_root_prefix),
    }


def _commit_projected_sparse_process_account(
    account: TimelineParentProjectedSparseProcessAccount | None,
) -> JsonValue:
    if account is None:
        return None
    if type(account) is not TimelineParentProjectedSparseProcessAccount:
        raise TypeError("receiving commitment requires an exact projected sparse account")
    return {
        "before_apply_state": _commit_snapshot(account.before_apply_state),
        "before_apply_revision": account.before_apply_revision,
        "attempted_state": _commit_snapshot(account.attempted_state),
        "attempted_revision": account.attempted_revision,
        "returned_state": _commit_snapshot(account.returned_state),
        "returned_revision": account.returned_revision,
        "pairs": [
            _commit_projected_sparse_operation_pair(pair) for pair in account.pairs
        ],
        "target_regions": [
            _commit_projected_sparse_region(region)
            for region in account.target_regions
        ],
    }


def _commit_execution_evidence(
    evidence: TimelineParentProcessExecutionEvidence | None,
) -> JsonValue:
    if evidence is None:
        return None
    relations: list[JsonValue] = []
    for relation in evidence.member_emission_relations:
        if type(relation) is TimelineParentProjectedSparseMemberEmissionRelation:
            relations.append(_commit_projected_sparse_relation(relation))
            continue
        correspondence = relation.payload_correspondence
        correspondence_row: dict[str, JsonValue] = {
            "kind": type(correspondence).__name__,
            "payload_completeness": dict(
                to_wire_jsonable(correspondence.payload_completeness.to_dict())
            ),
        }
        if type(correspondence) is CarriedSectionHeadingCorrespondence:
            correspondence_row["heading_position"] = correspondence.heading_position
        elif type(correspondence) is UnassignedSparseSiblingPreserveCorrespondence:
            correspondence_row["leftover_tokens"] = list(correspondence.leftover_tokens)
            correspondence_row["rows"] = [
                {
                    "slot_token": row.slot_token,
                    "carried_canonical_path": _commit_optional_path(row.carried_canonical_path),
                    "carried_storage_path": _commit_optional_path(row.carried_storage_path),
                    "enclosing_section_path": _commit_optional_path(row.enclosing_section_path),
                    "before_node_hash": row.before_node_hash,
                    "after_node_hash": row.after_node_hash,
                    "preparation_revision": row.preparation_revision,
                }
                for row in correspondence.rows
            ]
        relations.append(
            {
                "member": _commit_applied_member(relation.member),
                "emitted_operation": _commit_operation(relation.emitted_operation),
                "payload_correspondence": correspondence_row,
                "storage_root_prefix": _commit_optional_path(relation.storage_root_prefix),
            }
        )
    unresolved = evidence.unresolved_member_emission_population
    unresolved_row: JsonValue = None
    if unresolved is not None:
        unresolved_row = {
            "applied_members": [
                _commit_applied_member(member) for member in unresolved.applied_members
            ],
            "coalescence_input_operations": [
                _commit_operation(row) for row in unresolved.coalescence_input_operations
            ],
            "emitted_operations": [
                _commit_operation(row) for row in unresolved.emitted_operations
            ],
            "reason": unresolved.reason.value,
            "detail": unresolved.detail,
        }
    return {
        "resolved_source_operations": [
            _commit_optional_operation(row) for row in evidence.resolved_source_operations
        ],
        "applied_members": [
            _commit_applied_member(member) for member in evidence.applied_members
        ],
        "coalescence_input_operations": [
            _commit_operation(row) for row in evidence.coalescence_input_operations
        ],
        "coalesced_candidate_operations": [
            _commit_operation(row) for row in evidence.coalesced_candidate_operations
        ],
        "admission_input_operations": [
            _commit_operation(row) for row in evidence.admission_input_operations
        ],
        "admission_accepted_operations": [
            _commit_operation(row) for row in evidence.admission_accepted_operations
        ],
        "admission_rejections": [
            {
                "candidate_position": row.candidate_position,
                "reason_code": row.reason_code,
                "operation": _commit_operation(row.operation),
            }
            for row in evidence.admission_rejections
        ],
        "emitted_operations": [
            _commit_operation(row) for row in evidence.emitted_operations
        ],
        "member_emission_relations": relations,
        "unresolved_member_emission_population": unresolved_row,
        "projected_sparse_process_account": _commit_projected_sparse_process_account(
            evidence.projected_sparse_process_account
        ),
    }


def ordinary_history_unresolved_terminal_bodies(
    account: TimelineCheckedTransitionHistoryInputAccount,
) -> list[JsonValue]:
    """Complete unresolved terminal bodies, in terminal-root order.

    These bodies live only in the ordinary original-custody grammar; the
    generic frozen history-input projection never carries them.
    """

    if type(account) is not TimelineCheckedTransitionHistoryInputAccount:
        raise TypeError("unresolved terminal bodies require an exact history account")
    rows: list[tuple[str, dict[str, JsonValue]]] = []
    for terminal in (*account.member_terminals, *account.account_residual_terminals):
        if type(terminal) is TimelineRequiredEffectUnresolvedInput:
            rows.append(
                (
                    terminal.terminal_root,
                    _frozen_required_effect_unresolved_terminal_wire(terminal),
                )
            )
    rows.sort(key=lambda item: item[0])
    return [wire for _, wire in rows]


def _commit_history_account(
    account: TimelineCheckedTransitionHistoryInputAccount | None,
) -> JsonValue:
    if account is None:
        return None
    return {
        "schema": _ORDINARY_HISTORY_ORIGINAL_HISTORY_ACCOUNT_SCHEMA,
        "history_input_account_root": account.history_input_account_root,
        "influence_account_root": account.influence_account.influence_account_root,
        "influence_count": account.influence_count,
        "history_input": (
            contribution_checked_transition_history_input_projection(account)
            if account.influence_count >= 1
            else None
        ),
        "unresolved_terminals": (
            ordinary_history_unresolved_terminal_bodies(account)
            if account.influence_count >= 1
            else []
        ),
    }


def _ordinary_receiving_population_root(
    population: TimelineParentCompositionSourcePopulation,
    *,
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
) -> str:
    return _identity_hash(
        {
            "schema": _ORDINARY_HISTORY_RECEIVING_POPULATION_SCHEMA,
            "parent_id": population.parent_id,
            "replay_mode": population.replay_mode,
            "cutoff_date": population.cutoff_date,
            "synthesize_repeal_placeholders": population.synthesize_repeal_placeholders,
            "replace_same_numbered_section_insert": (
                population.replace_same_numbered_section_insert
            ),
            "replace_same_numbered_container_insert": (
                population.replace_same_numbered_container_insert
            ),
            "normalize_replay_text": population.normalize_replay_text,
            "allows_context_dependent_anchor_resolution": (
                population.allows_context_dependent_anchor_resolution
            ),
            "source_slots": [
                {
                    "source_work_id": slot.source_work_id,
                    "order_index": slot.order_index,
                    "source_parent_id": slot.source_parent_id,
                    "effective_date": slot.effective_date,
                    "edge_kind": slot.edge_kind,
                    "checked_source_formula_requested": (
                        slot.checked_source_formula_requested
                    ),
                }
                for slot in population.source_slots
            ],
            "selection_residuals": [
                {
                    "source_work_id": row.source_work_id,
                    "rule_id": row.rule_id,
                    "blocking": row.blocking,
                }
                for row in population.selection_residuals
            ],
            "initial_state_root": _commit_snapshot(population.initial_state),
            "initial_revision": population.initial_revision,
        }
    )


def _ordinary_receiving_terminal_root(
    terminal: TimelineParentCompositionProcessTerminal,
    *,
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
) -> str:
    if (
        terminal.checked_wave_evidence is not None
        or terminal.expected_source_wave is not None
    ):
        raise ValueError("ordinary receiving custody refuses checked-wave terminals")
    return _identity_hash(
        {
            "schema": _ORDINARY_HISTORY_RECEIVING_TERMINAL_SCHEMA,
            "source_work_id": terminal.source_work_id,
            "order_index": terminal.order_index,
            "terminal_kind": parent_process_terminal_disposition(terminal),
            "source_formula_request_present": terminal.source_formula_request_present,
            "input_state_root": _commit_snapshot(terminal.input_state),
            "input_revision": terminal.input_revision,
            "returned_state_root": _commit_snapshot(terminal.returned_state),
            "returned_revision": terminal.returned_revision,
            "process_evidence_present": terminal.process_evidence_present,
            "process_initial_state_root": _commit_snapshot(terminal.process_initial_state),
            "process_before_apply_state_root": _commit_snapshot(
                terminal.process_before_apply_state
            ),
            "process_before_apply_revision": terminal.process_before_apply_revision,
            "process_attempted_state_root": _commit_snapshot(
                terminal.process_attempted_state
            ),
            "process_attempted_revision": terminal.process_attempted_revision,
            "process_returned_state_root": _commit_snapshot(
                terminal.process_returned_state
            ),
            "process_returned_revision": terminal.process_returned_revision,
            "operations": [_commit_operation(row) for row in terminal.operations],
            "write_receipts": [_commit_write_receipt(row) for row in terminal.write_receipts],
            "temporal_events": [_commit_temporal_event(row) for row in terminal.temporal_events],
            "migration_events": [
                _commit_migration_event(row) for row in terminal.migration_events
            ],
            "rollback_present": terminal.rollback_present,
            "unresolved_detail": terminal.unresolved_detail,
            "attempted_write_receipts": [
                _commit_write_receipt(row) for row in terminal.attempted_write_receipts
            ],
            "attempted_temporal_events": [
                _commit_temporal_event(row) for row in terminal.attempted_temporal_events
            ],
            "attempted_migration_events": [
                _commit_migration_event(row) for row in terminal.attempted_migration_events
            ],
            "mutation_events": [
                _commit_mutation_event(row) for row in terminal.mutation_events
            ],
            "attempted_mutation_events": [
                _commit_mutation_event(row) for row in terminal.attempted_mutation_events
            ],
            "write_audits": [_commit_write_audit(row) for row in terminal.write_audits],
            "attempted_write_audits": [
                _commit_write_audit(row) for row in terminal.attempted_write_audits
            ],
            "execution_evidence": _commit_execution_evidence(terminal.execution_evidence),
            "history_account": _commit_history_account(
                terminal.source_compilation_history_account
            ),
        }
    )


def _ordinary_receiving_prepared_input_root(
    relation: TimelineParentCompilerInputRelation | None,
    *,
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
) -> str | None:
    if relation is None:
        return None
    return _identity_hash(
        {
            "schema": _ORDINARY_HISTORY_RECEIVING_PREPARED_SCHEMA,
            "source_operations": [_commit_operation(row) for row in relation.source_operations],
            "operations_before_preparation": [
                _commit_operation(row) for row in relation.operations_before_preparation
            ],
            "prepared_operations": [
                _commit_operation(row) for row in relation.prepared_operations
            ],
            "operation_occurrences": [
                {
                    "source_terminal_index": row.source_terminal_index,
                    "source_occurrence_index": row.source_occurrence_index,
                    "prepared_occurrence_index": row.prepared_occurrence_index,
                    "source_operation": _commit_operation(row.source_operation),
                    "prepared_operation": _commit_optional_operation(row.prepared_operation),
                    "disposition": row.disposition.value,
                    "rule_id": row.rule_id,
                }
                for row in relation.operation_occurrences
            ],
            "temporal_events_before_preparation": [
                _commit_temporal_event(row)
                for row in relation.temporal_events_before_preparation
            ],
            "prepared_temporal_events": [
                _commit_temporal_event(row) for row in relation.prepared_temporal_events
            ],
            "temporal_event_occurrences": [
                {
                    "source_terminal_index": row.source_terminal_index,
                    "source_occurrence_index": row.source_occurrence_index,
                    "prepared_occurrence_index": row.prepared_occurrence_index,
                    "source_event": _commit_temporal_event(row.source_event),
                    "prepared_event": _commit_temporal_event(row.prepared_event),
                    "disposition": row.disposition.value,
                }
                for row in relation.temporal_event_occurrences
            ],
            "migrations_before_preparation": [
                _commit_migration_event(row) for row in relation.migrations_before_preparation
            ],
            "prepared_migrations": [
                _commit_migration_event(row) for row in relation.prepared_migrations
            ],
            "migration_occurrences": [
                {
                    "source_terminal_index": row.source_terminal_index,
                    "source_occurrence_index": row.source_occurrence_index,
                    "prepared_occurrence_index": row.prepared_occurrence_index,
                    "source_event": _commit_migration_event(row.source_event),
                    "prepared_event": _commit_migration_event(row.prepared_event),
                    "disposition": row.disposition.value,
                }
                for row in relation.migration_occurrences
            ],
            "base_state_root": _commit_snapshot(relation.base_state),
            "base_date": relation.base_date,
            "base_enacted_date": relation.base_enacted_date,
            "authority_context": {
                "authority_layer": relation.authority_context.authority_layer,
                "legal_status": relation.authority_context.legal_status,
                "branch_id": relation.authority_context.branch_id,
                "scenario_id": relation.authority_context.scenario_id,
            },
            "authorizations": [
                to_wire_jsonable(row.to_dict()) for row in relation.authorizations
            ],
            "label_normalization_policy_id": relation.label_normalization_policy_id,
        }
    )


def _ordinary_receiving_finalization_root(
    finalization: TimelineParentFinalizationCustody,
    *,
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
) -> str:
    return _identity_hash(
        {
            "schema": _ORDINARY_HISTORY_RECEIVING_FINALIZATION_SCHEMA,
            "before_state_root": _commit_snapshot(finalization.before_state),
            "before_revision": finalization.before_revision,
            "returned_state_root": _commit_snapshot(finalization.returned_state),
            "returned_revision": finalization.returned_revision,
            "installed_state_root": _commit_snapshot(finalization.installed_state),
            "installed_revision": finalization.installed_revision,
            "raw_parent_return_root": _commit_snapshot(finalization.raw_parent_return),
            "raw_parent_return_revision": finalization.raw_parent_return_revision,
            "replay_mode": finalization.replay_mode,
            "normalize_replay_text": finalization.normalize_replay_text,
            "invocation_count": finalization.invocation_count,
            "operations_before": [
                _commit_operation(row) for row in finalization.operations_before
            ],
            "operations_after": [
                _commit_operation(row) for row in finalization.operations_after
            ],
            "temporal_events_before": [
                _commit_temporal_event(row) for row in finalization.temporal_events_before
            ],
            "temporal_events_after": [
                _commit_temporal_event(row) for row in finalization.temporal_events_after
            ],
            "migration_events_before": [
                _commit_migration_event(row) for row in finalization.migration_events_before
            ],
            "migration_events_after": [
                _commit_migration_event(row) for row in finalization.migration_events_after
            ],
            "write_receipts_before": [
                _commit_write_receipt(row) for row in finalization.write_receipts_before
            ],
            "write_receipts_after": [
                _commit_write_receipt(row) for row in finalization.write_receipts_after
            ],
        }
    )


def _ordinary_history_original_custody_preimage(
    custody: TimelineOrdinaryHistoryOriginalCustody,
) -> dict[str, JsonValue]:
    """Canonical preimage of the original custody, excluding its own root."""

    slot_rows: list[JsonValue] = []
    for slot in custody.source_slots:
        slot_rows.append(
            {
                "schema": _ORDINARY_HISTORY_ORIGINAL_SLOT_SCHEMA,
                "source_work_id": slot.source_work_id,
                "source_parent_id": slot.source_parent_id,
                "effective_date": slot.effective_date,
                "edge_kind": slot.edge_kind,
                "checked_source_formula_requested": slot.checked_source_formula_requested,
                "terminal_kind": slot.terminal_kind,
                "source_formula_request_present": slot.source_formula_request_present,
                "input_state_root": slot.input_state_root,
                "input_revision": slot.input_revision,
                "returned_state_root": slot.returned_state_root,
                "returned_revision": slot.returned_revision,
                "process_before_apply_revision": slot.process_before_apply_revision,
                "process_attempted_revision": slot.process_attempted_revision,
                "process_returned_revision": slot.process_returned_revision,
                "rollback_present": slot.rollback_present,
                "forwarded_operation_count": slot.forwarded_operation_count,
                "forwarded_temporal_event_count": slot.forwarded_temporal_event_count,
                "forwarded_migration_event_count": slot.forwarded_migration_event_count,
                "influence_only_unresolved_proven": slot.influence_only_unresolved_proven,
                "history_account": _commit_history_account(slot.history_account),
                "terminal_root": slot.terminal_root,
            }
        )
    finalization = custody.finalization
    return {
        "schema": _ORDINARY_HISTORY_ORIGINAL_CUSTODY_SCHEMA,
        "affected_work_id": custody.affected_work_id,
        "initial_state_root": custody.initial_state_root,
        "initial_revision": custody.initial_revision,
        "process_pre_state_root": custody.process_pre_state_root,
        "process_pre_revision": custody.process_pre_revision,
        "population_root": custody.population_root,
        "source_slots": slot_rows,
        "prepared_input_root": custody.prepared_input_root,
        "finalization": {
            "schema": _ORDINARY_HISTORY_ORIGINAL_FINALIZATION_SCHEMA,
            "before_state_root": finalization.before_state_root,
            "before_revision": finalization.before_revision,
            "returned_state_root": finalization.returned_state_root,
            "returned_revision": finalization.returned_revision,
            "installed_state_root": finalization.installed_state_root,
            "installed_revision": finalization.installed_revision,
            "raw_parent_return_root": finalization.raw_parent_return_root,
            "raw_parent_return_revision": finalization.raw_parent_return_revision,
            "replay_mode": finalization.replay_mode,
            "normalize_replay_text": finalization.normalize_replay_text,
            "invocation_count": finalization.invocation_count,
            "finalization_root": finalization.finalization_root,
        },
        "receiving_input_root": custody.receiving_input_root,
    }


def timeline_ordinary_history_original_custody_projection(
    custody: TimelineOrdinaryHistoryOriginalCustody,
) -> dict[str, JsonValue]:
    """Frozen original-custody section: its preimage plus its own root."""

    if type(custody) is not TimelineOrdinaryHistoryOriginalCustody:
        raise TypeError("original custody projection requires an exact custody")
    projection = _ordinary_history_original_custody_preimage(custody)
    projection["custody_root"] = custody.custody_root
    return projection


def timeline_ordinary_history_original_custody_from_receiving(
    receiving_input: TimelineParentCompositionReceivingInput,
) -> TimelineOrdinaryHistoryOriginalCustody:
    """Freeze original selected-source/process custody from receiving custody.

    Reads only the FI-retained receiving input; never a returned composition.
    """

    if type(receiving_input) is not TimelineParentCompositionReceivingInput:
        raise TypeError("original custody requires exact receiving input")
    population = receiving_input.expected_population
    slots = population.source_slots
    terminals = receiving_input.source_terminals
    if len(slots) != len(terminals):
        raise ValueError("receiving source slots and terminals are not aligned")
    sources: list[TimelineOrdinaryHistoryOriginalSourceCustody] = []
    for position, (slot, terminal) in enumerate(zip(slots, terminals, strict=True)):
        if slot.source_work_id != terminal.source_work_id:
            raise ValueError("receiving terminal order differs from selected slots")
        if slot.order_index != position or terminal.order_index != position:
            raise ValueError("receiving source order evidence is not the selected sequence")
        returned = terminal.returned_state
        sources.append(
            TimelineOrdinaryHistoryOriginalSourceCustody(
                source_work_id=slot.source_work_id,
                source_parent_id=slot.source_parent_id,
                effective_date=slot.effective_date,
                edge_kind=slot.edge_kind,
                checked_source_formula_requested=slot.checked_source_formula_requested,
                terminal_kind=parent_process_terminal_disposition(terminal),
                source_formula_request_present=terminal.source_formula_request_present,
                input_state_root=terminal.input_state.snapshot_root,
                input_revision=terminal.input_revision,
                returned_state_root=None if returned is None else returned.snapshot_root,
                returned_revision=terminal.returned_revision,
                process_before_apply_revision=terminal.process_before_apply_revision,
                process_attempted_revision=terminal.process_attempted_revision,
                process_returned_revision=terminal.process_returned_revision,
                rollback_present=terminal.rollback_present,
                forwarded_operation_count=len(terminal.operations),
                forwarded_temporal_event_count=len(terminal.temporal_events),
                forwarded_migration_event_count=len(terminal.migration_events),
                influence_only_unresolved_proven=(
                    _parent_influence_only_source_negative_is_proven(
                        terminal,
                        parent_id=population.parent_id,
                    )
                ),
                history_account=terminal.source_compilation_history_account,
                terminal_root=_ordinary_receiving_terminal_root(terminal),
            )
        )
    finalization = receiving_input.finalization
    return TimelineOrdinaryHistoryOriginalCustody(
        affected_work_id=population.parent_id,
        initial_state_root=population.initial_state.snapshot_root,
        initial_revision=population.initial_revision,
        process_pre_state_root=receiving_input.pre_process_state.snapshot_root,
        process_pre_revision=receiving_input.pre_process_revision,
        source_slots=tuple(sources),
        finalization=TimelineOrdinaryHistoryOriginalFinalizationCustody(
            before_state_root=finalization.before_state.snapshot_root,
            before_revision=finalization.before_revision,
            returned_state_root=finalization.returned_state.snapshot_root,
            returned_revision=finalization.returned_revision,
            installed_state_root=finalization.installed_state.snapshot_root,
            installed_revision=finalization.installed_revision,
            raw_parent_return_root=finalization.raw_parent_return.snapshot_root,
            raw_parent_return_revision=finalization.raw_parent_return_revision,
            replay_mode=finalization.replay_mode,
            normalize_replay_text=finalization.normalize_replay_text,
            invocation_count=finalization.invocation_count,
            finalization_root=_ordinary_receiving_finalization_root(finalization),
        ),
        population_root=_ordinary_receiving_population_root(population),
        prepared_input_root=_ordinary_receiving_prepared_input_root(
            receiving_input.prepared_input_relation
        ),
    )


def _ordinary_history_original_custody_mismatch(
    composition: TimelineOrdinaryHistoryComposition,
    expected: TimelineOrdinaryHistoryCompositionExpectedPopulation,
    custody: TimelineOrdinaryHistoryOriginalCustody,
) -> tuple[str, str] | None:
    """Join a returned candidate to the separately frozen original custody.

    Every candidate claim is compared against ``custody``; nothing about the
    custody is read back out of the candidate.
    """

    if expected.affected_work_id != custody.affected_work_id:
        return ("expected_population.affected_work_id", "affected parent differs from original custody")
    if expected.selected_source_work_ids != custody.selected_source_work_ids:
        return (
            "expected_population.selected_source_work_ids",
            "selected source population differs from original custody",
        )
    if expected.selected_source_subject_roots != custody.selected_source_subject_roots:
        return (
            "expected_population.selected_source_subject_roots",
            "selected source subjects differ from original custody",
        )
    if expected.source_run_root != custody.source_run_root:
        return ("expected_population.source_run_root", "source run root differs from original custody")
    if (
        expected.base_snapshot_root != custody.initial_state_root
        or expected.base_revision != custody.initial_revision
    ):
        return ("expected_population.base_snapshot_root", "base footing differs from original custody")
    if (
        expected.final_snapshot_root != custody.finalization.before_state_root
        or expected.final_revision != custody.finalization.before_revision
    ):
        return ("expected_population.final_snapshot_root", "final footing differs from original finalization custody")
    if (
        expected.influence_only_unresolved_source_subject_root
        != custody.influence_only_unresolved_source_subject_root
    ):
        return (
            "expected_population.influence_only_unresolved_source_subject_root",
            "influence-only unresolved source differs from original custody",
        )
    state_chain: list[str] = [custody.initial_state_root]
    revision_chain: list[int] = [custody.initial_revision]
    for slot in custody.source_slots:
        if slot.returned_state_root is None or slot.returned_revision is None:
            return (
                "original_custody.source_slots",
                "original custody lacks a returned state for a selected source",
            )
        state_chain.append(slot.returned_state_root)
        revision_chain.append(slot.returned_revision)
    state_chain.append(custody.finalization.before_state_root)
    revision_chain.append(custody.finalization.before_revision)
    for index, interval in enumerate(composition.ordinary_intervals):
        if (
            interval.before_state_root != state_chain[index]
            or interval.after_state_root != state_chain[index + 1]
            or interval.before_revision != revision_chain[index]
            or interval.after_revision != revision_chain[index + 1]
        ):
            return (
                f"ordinary_intervals[{index}]",
                "ordinary interval state/revision chain differs from original process custody",
            )
    custody_retained = tuple(
        (position, slot)
        for position, slot in enumerate(custody.source_slots)
        if slot.history_account is not None and slot.history_account.influence_count >= 1
    )
    if (
        len(composition.retained_source_accounts) != len(custody_retained)
        or len(expected.retained_accounts) != len(custody_retained)
    ):
        return (
            "retained_source_accounts",
            "retained account population differs from original custody",
        )
    for index, ((position, slot), retained, expected_row) in enumerate(
        zip(
            custody_retained,
            composition.retained_source_accounts,
            expected.retained_accounts,
            strict=True,
        )
    ):
        original = slot.history_account
        if original is None:
            raise RuntimeError("original custody retained row lost its account")
        path = f"retained_source_accounts[{index}]"
        if (
            retained.source_work_id != slot.source_work_id
            or expected_row.source_work_id != slot.source_work_id
            or retained.source_subject_root != custody.selected_source_subject_roots[position]
            or expected_row.source_subject_root != custody.selected_source_subject_roots[position]
        ):
            return (path, "retained account source differs from original custody")
        if (
            retained.account.history_input_account_root != original.history_input_account_root
            or expected_row.history_input_account_root != original.history_input_account_root
            or retained.account.influence_account.influence_account_root
            != original.influence_account.influence_account_root
            or expected_row.influence_account_root
            != original.influence_account.influence_account_root
            or retained.account.influence_count != original.influence_count
            or expected_row.influence_count != original.influence_count
        ):
            return (path, "retained account roots differ from original custody")
        if contribution_checked_transition_history_input_projection(
            retained.account
        ) != contribution_checked_transition_history_input_projection(original):
            return (
                f"{path}.account",
                "retained influence terminal bodies differ from original custody",
            )
        if ordinary_history_unresolved_terminal_bodies(
            retained.account
        ) != ordinary_history_unresolved_terminal_bodies(original):
            return (
                f"{path}.account.unresolved_terminals",
                "retained unresolved terminal bodies differ from original custody",
            )
    return None


def check_timeline_ordinary_history_composition(
    composition: TimelineOrdinaryHistoryComposition,
    *,
    expected_population: TimelineOrdinaryHistoryCompositionExpectedPopulation | None = None,
    actual_operations: tuple[LegalOperation, ...] | None = None,
    actual_temporal_events: tuple[TemporalEvent, ...] | None = None,
    actual_migration_events: tuple[MigrationEvent, ...] | None = None,
    original_custody: TimelineOrdinaryHistoryOriginalCustody | None = None,
) -> TimelineOrdinaryHistoryCompositionCheckResult:
    """Reconstruct multi-source ordinary history without checked waves."""

    if type(composition) is not TimelineOrdinaryHistoryComposition:
        raise TypeError("ordinary composition checker requires an exact composition")

    def disagreement(
        code: TimelineOrdinaryHistoryCompositionDisagreementCode,
        path: str,
        detail: str,
    ) -> TimelineOrdinaryHistoryCompositionDisagreement:
        return TimelineOrdinaryHistoryCompositionDisagreement(
            code=code,
            path=path,
            detail=detail[:400],
            composition_root=composition.composition_root,
            composition=composition,
            supplied_expected_population=expected_population,
        )

    if expected_population is not None and type(
        expected_population
    ) is not TimelineOrdinaryHistoryCompositionExpectedPopulation:
        raise TypeError("ordinary composition receiver requires an exact retained expectation")
    expected = (
        composition.expected_population
        if expected_population is None
        else expected_population
    )
    if composition.expected_population != expected:
        return disagreement(
            TimelineOrdinaryHistoryCompositionDisagreementCode.POPULATION,
            "expected_population",
            "returned composition differs from the separately retained expectation",
        )
    if composition.ordinary_intervals != expected.ordinary_intervals:
        return disagreement(
            TimelineOrdinaryHistoryCompositionDisagreementCode.ORDINARY_INTERVAL,
            "ordinary_intervals",
            "ordinary bridge population differs from the independently retained intervals",
        )
    if original_custody is not None:
        if type(original_custody) is not TimelineOrdinaryHistoryOriginalCustody:
            raise TypeError("ordinary composition requires exact original custody")
        custody_mismatch = _ordinary_history_original_custody_mismatch(
            composition, expected, original_custody
        )
        if custody_mismatch is not None:
            return disagreement(
                TimelineOrdinaryHistoryCompositionDisagreementCode.ORIGINAL_CUSTODY,
                custody_mismatch[0],
                custody_mismatch[1],
            )
    receiving_input = composition.parent_receiving_input
    if receiving_input is not None:
        receiving_selected = tuple(
            slot.source_work_id
            for slot in receiving_input.expected_population.source_slots
        )
        if expected.selected_source_work_ids != receiving_selected:
            return disagreement(
                TimelineOrdinaryHistoryCompositionDisagreementCode.POPULATION,
                "selected_source_work_ids",
                "selected source denominator differs from frozen receiving custody",
            )
    if receiving_input is not None:
        try:
            reconstructed_subjects = (
                _reconstruct_ordinary_history_selected_subjects_from_receiving(
                    receiving_input
                )
            )
            reconstructed_retained = (
                _reconstruct_ordinary_history_expected_retained_accounts_from_receiving(
                    receiving_input,
                    selected_source_subject_roots=reconstructed_subjects,
                )
            )
        except (TypeError, ValueError) as error:
            return disagreement(
                TimelineOrdinaryHistoryCompositionDisagreementCode.POPULATION,
                "parent_receiving_input",
                str(error)[:400],
            )
        if expected.selected_source_subject_roots != reconstructed_subjects:
            return disagreement(
                TimelineOrdinaryHistoryCompositionDisagreementCode.POPULATION,
                "selected_source_subject_roots",
                "selected source subjects differ from receiving custody reconstruction",
            )
        if expected.retained_accounts != reconstructed_retained:
            return disagreement(
                TimelineOrdinaryHistoryCompositionDisagreementCode.ACCOUNT,
                "retained_accounts",
                "retained account subrelation differs from receiving custody reconstruction",
            )
    if len(composition.retained_source_accounts) != len(expected.retained_accounts):
        return disagreement(
            TimelineOrdinaryHistoryCompositionDisagreementCode.ACCOUNT,
            "retained_source_accounts",
            "returned retained account count differs from expectation",
        )
    influence_count = 0
    unresolved_influence_only = 0
    for index, (retained, expected_row) in enumerate(
        zip(
            composition.retained_source_accounts,
            expected.retained_accounts,
            strict=True,
        )
    ):
        path = f"retained_source_accounts[{index}]"
        if retained.source_work_id != expected_row.source_work_id:
            return disagreement(
                TimelineOrdinaryHistoryCompositionDisagreementCode.ACCOUNT,
                path,
                "retained account order or source identity differs from expectation",
            )
        if (
            retained.source_subject_root != expected_row.source_subject_root
            or retained.account.history_input_account_root
            != expected_row.history_input_account_root
        ):
            return disagreement(
                TimelineOrdinaryHistoryCompositionDisagreementCode.ACCOUNT,
                path,
                "retained account subject or root differs from expectation",
            )
        core1 = check_timeline_complete_history_input_account(retained.account)
        if type(core1) is not TimelineCompleteHistoryInputAgreement:
            return disagreement(
                TimelineOrdinaryHistoryCompositionDisagreementCode.ACCOUNT,
                f"{path}.account",
                "retained account does not independently satisfy CORE-1 closure",
            )
        if retained.account.influence_account.influence_account_root != expected_row.influence_account_root:
            return disagreement(
                TimelineOrdinaryHistoryCompositionDisagreementCode.INFLUENCE,
                f"{path}.account.influence_account_root",
                "influence account root differs from expectation",
            )
        if retained.account.influence_count != expected_row.influence_count:
            return disagreement(
                TimelineOrdinaryHistoryCompositionDisagreementCode.INFLUENCE,
                f"{path}.account.influence_count",
                "influence count differs from expectation",
            )
        influence_count += retained.account.influence_count
        parent_terminal = None
        if composition.parent_receiving_input is not None:
            for terminal in composition.parent_receiving_input.source_terminals:
                if terminal.source_work_id == retained.source_work_id:
                    parent_terminal = terminal
                    break
        if (
            parent_terminal is not None
            and _parent_influence_only_source_negative_is_proven(
                parent_terminal,
                parent_id=expected.affected_work_id,
            )
        ):
            unresolved_influence_only += 1
    if unresolved_influence_only > 1:
        return disagreement(
            TimelineOrdinaryHistoryCompositionDisagreementCode.UNRESOLVED,
            "influence_only_unresolved_source",
            "ordinary composition admits at most one influence-only unresolved source",
        )
    if expected.influence_only_unresolved_source_subject_root is not None:
        if unresolved_influence_only != 1:
            return disagreement(
                TimelineOrdinaryHistoryCompositionDisagreementCode.UNRESOLVED,
                "influence_only_unresolved_source_subject_root",
                "expected influence-only unresolved source is not proved in returned terminals",
            )
    elif unresolved_influence_only:
        return disagreement(
            TimelineOrdinaryHistoryCompositionDisagreementCode.UNRESOLVED,
            "influence_only_unresolved_source",
            "unexpected influence-only unresolved source without expectation",
        )
    if (
        actual_operations is not None
        or actual_temporal_events is not None
        or actual_migration_events is not None
    ):
        operations = actual_operations if actual_operations is not None else ()
        temporal_events = (
            actual_temporal_events if actual_temporal_events is not None else ()
        )
        migration_events = (
            actual_migration_events if actual_migration_events is not None else ()
        )
        prepared_relation = None
        if receiving_input is not None:
            prepared_relation = receiving_input.prepared_input_relation
        try:
            reconstructed_assignments = (
                _reconstruct_ordinary_history_interval_occurrence_assignments(
                    selected_source_work_ids=expected.selected_source_work_ids,
                    operations=operations,
                    temporal_events=temporal_events,
                    migration_events=migration_events,
                    prepared_input_relation=prepared_relation,
                )
            )
        except (TypeError, ValueError) as error:
            return disagreement(
                TimelineOrdinaryHistoryCompositionDisagreementCode.ORDINARY_INTERVAL,
                "ordinary_intervals",
                str(error)[:400],
            )
        if len(reconstructed_assignments) != len(composition.ordinary_intervals):
            return disagreement(
                TimelineOrdinaryHistoryCompositionDisagreementCode.ORDINARY_INTERVAL,
                "ordinary_intervals",
                "reconstructed interval count differs from the retained population",
            )
        for index, interval in enumerate(composition.ordinary_intervals):
            (
                operation_occurrence_roots,
                temporal_event_occurrence_roots,
                migration_event_occurrence_roots,
            ) = reconstructed_assignments[index]
            path = f"ordinary_intervals[{index}]"
            if interval.operation_occurrence_roots != operation_occurrence_roots:
                return disagreement(
                    TimelineOrdinaryHistoryCompositionDisagreementCode.ORDINARY_INTERVAL,
                    f"{path}.operation_occurrence_roots",
                    "operation occurrence population differs from actual compiler input",
                )
            if interval.temporal_event_occurrence_roots != temporal_event_occurrence_roots:
                return disagreement(
                    TimelineOrdinaryHistoryCompositionDisagreementCode.ORDINARY_INTERVAL,
                    f"{path}.temporal_event_occurrence_roots",
                    "temporal event occurrence population differs from actual compiler input",
                )
            if interval.migration_event_occurrence_roots != migration_event_occurrence_roots:
                return disagreement(
                    TimelineOrdinaryHistoryCompositionDisagreementCode.ORDINARY_INTERVAL,
                    f"{path}.migration_event_occurrence_roots",
                    "migration occurrence population differs from actual compiler input",
                )
    return TimelineOrdinaryHistoryCompositionAgreement(
        composition_root=composition.composition_root,
        retained_source_count=len(expected.selected_source_work_ids),
        retained_account_count=len(composition.retained_source_accounts),
        influence_count=influence_count,
    )


def timeline_ordinary_history_composition_output_projection(
    composition: TimelineOrdinaryHistoryComposition,
    *,
    expected_population: TimelineOrdinaryHistoryCompositionExpectedPopulation,
    original_custody: TimelineOrdinaryHistoryOriginalCustody,
) -> dict[str, JsonValue]:
    """Capture multi-source ordinary history before Core writes.

    The returned candidate is projected beside its separately frozen
    ``original_custody`` section; the candidate is joined to that custody
    before it is projected.
    """

    if type(composition) is not TimelineOrdinaryHistoryComposition:
        raise TypeError("ordinary composition output projection requires an exact composition")
    if type(expected_population) is not TimelineOrdinaryHistoryCompositionExpectedPopulation:
        raise TypeError("ordinary composition output projection requires exact expectations")
    if type(original_custody) is not TimelineOrdinaryHistoryOriginalCustody:
        raise TypeError("ordinary composition output projection requires exact original custody")
    if composition.expected_population != expected_population:
        raise ValueError("ordinary composition does not join the separately retained expectation")
    checked = check_timeline_ordinary_history_composition(
        composition,
        expected_population=expected_population,
        original_custody=original_custody,
    )
    if type(checked) is not TimelineOrdinaryHistoryCompositionAgreement:
        raise ValueError(
            "ordinary composition output projection requires an independently checked composition: "
            f"{checked.path}: {checked.detail}"
        )
    account_rows: list[JsonValue] = []
    for retained in composition.retained_source_accounts:
        account = retained.account
        history_input = contribution_checked_transition_history_input_projection(
            account,
            _schema="timeline.checked_transition_history_input.frozen.v4",
        )
        account_rows.append(
            {
                "schema": "timeline.ordinary_history_composition_output_account.v1",
                "source_work_id": retained.source_work_id,
                "source_subject_root": retained.source_subject_root,
                "history_input_account_root": account.history_input_account_root,
                "influence_account_root": account.influence_account.influence_account_root,
                "influence_count": account.influence_count,
                "history_input": history_input,
            }
        )
    interval_rows: list[JsonValue] = []
    for interval in composition.ordinary_intervals:
        interval_rows.append(
            {
                "schema": "timeline.ordinary_history_composition_output_interval.v1",
                "before_source_subject_root": interval.before_source_subject_root,
                "after_source_subject_root": interval.after_source_subject_root,
                "before_state_root": interval.before_state_root,
                "after_state_root": interval.after_state_root,
                "before_revision": interval.before_revision,
                "after_revision": interval.after_revision,
                "operation_occurrence_roots": list(interval.operation_occurrence_roots),
                "temporal_event_occurrence_roots": list(
                    interval.temporal_event_occurrence_roots
                ),
                "migration_event_occurrence_roots": list(
                    interval.migration_event_occurrence_roots
                ),
                "interval_root": interval.interval_root,
            }
        )
    return {
        "schema": "timeline.ordinary_history_composition_output.v1",
        "composition_root": composition.composition_root,
        "expected_population_root": expected_population.expected_population_root,
        "affected_work_id": expected_population.affected_work_id,
        "source_run_root": expected_population.source_run_root,
        "compiler_input_account_root": expected_population.compiler_input_account_root,
        "selected_source_subject_root": expected_population.selected_source_subject_root,
        "selected_source_work_ids": list(expected_population.selected_source_work_ids),
        "selected_source_subject_roots": list(
            expected_population.selected_source_subject_roots
        ),
        "base_value_root": expected_population.base_value_root,
        "base_snapshot_root": expected_population.base_snapshot_root,
        "base_revision": expected_population.base_revision,
        "final_snapshot_root": expected_population.final_snapshot_root,
        "final_revision": expected_population.final_revision,
        "retained_source_accounts": account_rows,
        "ordinary_intervals": interval_rows,
        "influence_only_unresolved_source_subject_root": (
            expected_population.influence_only_unresolved_source_subject_root
        ),
        "original_custody": timeline_ordinary_history_original_custody_projection(
            original_custody
        ),
    }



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


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineSourceCompilationOrdinaryHandoffJoinAgreement:
    """Neutral row/join-input agreement; it proves no ordinary execution."""

    provenance_roots_root: str
    matched_handoff_refs: tuple[str, ...]
    check_root: str = field(init=False)

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue, str], str] = _require_sha256_root,
        _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
    ) -> None:
        _require_root(self.provenance_roots_root, "ordinary join provenance root")
        if type(self.matched_handoff_refs) is not tuple:
            raise TypeError("ordinary join matched_handoff_refs must be an exact tuple")
        for ref in self.matched_handoff_refs:
            _require_root(ref, "ordinary join matched handoff ref")
        if len(self.matched_handoff_refs) != len(set(self.matched_handoff_refs)):
            raise ValueError("ordinary join handoff refs must be unique")
        object.__setattr__(
            self,
            "check_root",
            _identity_hash(
                {
                    "schema": "timeline.source_compilation_ordinary_handoff_join_check.internal.v1",
                    "provenance_roots_root": self.provenance_roots_root,
                    "matched_handoff_refs": list(self.matched_handoff_refs),
                }
            ),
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


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _TimelineSourceCompilationProvenanceCheck:
    roots_root: str
    represented_unit_weight: int
    retained_source_negative_count: int
    checked_member_ref_count: int
    ordinary_handoff_row_count: int


def _check_source_compilation_provenance_or_raise(
    provenance: TimelineSourceCompilationProvenanceRoots,
    *,
    path: str,
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
) -> _TimelineSourceCompilationProvenanceCheck:
    """Independently preflight, recount and rehash the closed neutral grammar."""
    code = TimelineCompleteHistoryInputDisagreementCode

    def checked_root(value: JsonValue, field_path: str) -> str:
        try:
            return _require_sha256_root(value, field_path)
        except (TypeError, ValueError) as error:
            raise _check_failure(code.ROOT, field_path, str(error)) from error

    def checked_count(value: JsonValue, field_path: str) -> int:
        try:
            return _require_non_negative_int(value, field_path)
        except (TypeError, ValueError) as error:
            raise _check_failure(code.COUNT, field_path, str(error)) from error

    if type(provenance) is not TimelineSourceCompilationProvenanceRoots:
        raise _check_failure(code.SPECIES, path, "provenance is not exactly typed")
    for name, value in (
        ("affecting_work_id", provenance.affecting_work_id),
        ("affected_work_id", provenance.affected_work_id),
    ):
        try:
            _require_text(value, f"{path}.{name}")
        except (TypeError, ValueError) as error:
            raise _check_failure(code.ANCHOR, f"{path}.{name}", str(error)) from error
    if provenance.affecting_work_id == provenance.affected_work_id:
        raise _check_failure(code.ANCHOR, path, "work ids must differ")
    for name, value in (
        ("acquired_revision_root", provenance.acquired_revision_root),
        ("denominator_account_root", provenance.denominator_account_root),
        ("receiving_relation_root", provenance.receiving_relation_root),
        ("eligibility_account_root", provenance.eligibility_account_root),
        ("roots_root", provenance.roots_root),
    ):
        checked_root(value, f"{path}.{name}")
    for name, value in (
        ("represented_unit_weight", provenance.represented_unit_weight),
        ("retained_source_negative_count", provenance.retained_source_negative_count),
        ("checked_member_ref_count", provenance.checked_member_ref_count),
        ("ordinary_handoff_row_count", provenance.ordinary_handoff_row_count),
    ):
        checked_count(value, f"{path}.{name}")
    if type(provenance.unit_rows) is not tuple:
        raise _check_failure(code.SPECIES, f"{path}.unit_rows", "not an exact tuple")
    for name, overflow in (
        ("expression_overflow", provenance.expression_overflow),
        ("residual_overflow", provenance.residual_overflow),
    ):
        overflow_path = f"{path}.{name}"
        if type(overflow) is not TimelineSourceCompilationCountedOverflow:
            raise _check_failure(code.SPECIES, overflow_path, "not exactly typed")
        omitted = checked_count(overflow.omitted_count, f"{overflow_path}.omitted_count")
        checked_root(overflow.overflow_aggregate_root, f"{overflow_path}.overflow_aggregate_root")
        if omitted == 0:
            if overflow.original_overflow_root is not None or overflow.omitted_digest is not None:
                raise _check_failure(code.COUNT, overflow_path, "zero omitted count requires absent original root and digest")
        else:
            if overflow.original_overflow_root is None or overflow.omitted_digest is None:
                raise _check_failure(code.COUNT, overflow_path, "nonzero omitted count requires original root and digest")
            checked_root(overflow.original_overflow_root, f"{overflow_path}.original_overflow_root")
            checked_root(overflow.omitted_digest, f"{overflow_path}.omitted_digest")
    action_overflow = provenance.action_overflow
    if type(action_overflow) is not TimelineSourceCompilationActionOverflowMetadata:
        raise _check_failure(code.SPECIES, f"{path}.action_overflow", "not exactly typed")
    if action_overflow.action_overflow_root is not None:
        checked_root(action_overflow.action_overflow_root, f"{path}.action_overflow.action_overflow_root")
    checked_root(action_overflow.action_overflow_metadata_root, f"{path}.action_overflow.action_overflow_metadata_root")

    eligibility_roots: set[str] = set()
    negative_roots: set[str] = set()
    member_refs: set[str] = set()
    member_terminal_roots: set[str] = set()
    handoff_refs: set[str] = set()
    # Complete the shape pass before hashing any nested row or disposition.
    for row_index, row in enumerate(provenance.unit_rows):
        row_path = f"{path}.unit_rows[{row_index}]"
        if type(row) is not TimelineSourceCompilationUnitRow:
            raise _check_failure(code.SPECIES, row_path, "row is not exactly typed")
        checked_root(row.source_unit_root, f"{row_path}.source_unit_root")
        checked_root(row.eligibility_terminal_root, f"{row_path}.eligibility_terminal_root")
        checked_root(row.row_root, f"{row_path}.row_root")
        if checked_count(row.represented_unit_count, f"{row_path}.represented_unit_count") < 1:
            raise _check_failure(code.COUNT, f"{row_path}.represented_unit_count", "represented unit weight must be positive")
        if row.eligibility_terminal_root in eligibility_roots:
            raise _check_failure(code.IDENTITY, row_path, "eligibility roots must be unique")
        eligibility_roots.add(row.eligibility_terminal_root)
        disposition = row.disposition
        if type(disposition) is TimelineSourceCompilationSourceNegativeArm:
            checked_root(disposition.history_terminal_root, f"{row_path}.disposition.history_terminal_root")
            checked_root(disposition.upstream_negative_root, f"{row_path}.disposition.upstream_negative_root")
            if disposition.history_terminal_root in negative_roots:
                raise _check_failure(code.IDENTITY, row_path, "source-negative history terminal roots must be unique")
            negative_roots.add(disposition.history_terminal_root)
        elif type(disposition) is TimelineSourceCompilationCheckedMemberArm:
            if type(disposition.member_crosswalk) is not tuple or not disposition.member_crosswalk:
                raise _check_failure(code.SPECIES, f"{row_path}.disposition.member_crosswalk", "must be a non-empty exact tuple")
            for entry_index, entry in enumerate(disposition.member_crosswalk):
                entry_path = f"{row_path}.disposition.member_crosswalk[{entry_index}]"
                if type(entry) is not TimelineSourceCompilationCheckedMemberRef:
                    raise _check_failure(code.SPECIES, entry_path, "entry is not exactly typed")
                checked_root(entry.member_ref, f"{entry_path}.member_ref")
                checked_root(entry.history_terminal_root, f"{entry_path}.history_terminal_root")
                if type(entry.member_outcome) is not TimelineSourceCompilationCheckedMemberOutcome or entry.member_outcome not in (
                    TimelineSourceCompilationCheckedMemberOutcome.COMMITTED,
                    TimelineSourceCompilationCheckedMemberOutcome.BENIGN_NO_WRITE,
                    TimelineSourceCompilationCheckedMemberOutcome.REQUIRED_EFFECT_UNRESOLVED,
                ):
                    raise _check_failure(code.SPECIES, f"{entry_path}.member_outcome", "outcome is outside the closed enum")
                if entry.member_ref in member_refs or entry.history_terminal_root in member_terminal_roots:
                    raise _check_failure(code.IDENTITY, entry_path, "checked-member refs and terminal roots must be globally unique")
                member_refs.add(entry.member_ref)
                member_terminal_roots.add(entry.history_terminal_root)
        elif type(disposition) is TimelineSourceCompilationOrdinaryHandoffArm:
            checked_root(disposition.checked_partition_handoff_ref, f"{row_path}.disposition.checked_partition_handoff_ref")
            population_root = disposition.ordinary_operation_population_root
            zero_receipt_root = disposition.ordinary_zero_output_receipt_root
            if (population_root is None) == (zero_receipt_root is None):
                raise _check_failure(code.SPECIES, f"{row_path}.disposition", "requires exactly one population root or zero-output receipt root")
            if population_root is not None:
                checked_root(population_root, f"{row_path}.disposition.ordinary_operation_population_root")
            if zero_receipt_root is not None:
                checked_root(zero_receipt_root, f"{row_path}.disposition.ordinary_zero_output_receipt_root")
            if disposition.checked_partition_handoff_ref in handoff_refs:
                raise _check_failure(code.IDENTITY, f"{path}.unit_rows", "ordinary row handoff refs must be unique")
            handoff_refs.add(disposition.checked_partition_handoff_ref)
        else:
            raise _check_failure(code.SPECIES, f"{row_path}.disposition", "disposition is outside the closed union")

    expression_root = _identity_hash({
        "schema": _TIMELINE_SOURCE_COMPILATION_COUNTED_OVERFLOW_SCHEMA,
        "original_overflow_root": provenance.expression_overflow.original_overflow_root,
        "omitted_count": provenance.expression_overflow.omitted_count,
        "omitted_digest": provenance.expression_overflow.omitted_digest,
    })
    residual_root = _identity_hash({
        "schema": _TIMELINE_SOURCE_COMPILATION_COUNTED_OVERFLOW_SCHEMA,
        "original_overflow_root": provenance.residual_overflow.original_overflow_root,
        "omitted_count": provenance.residual_overflow.omitted_count,
        "omitted_digest": provenance.residual_overflow.omitted_digest,
    })
    action_root = _identity_hash({
        "schema": _TIMELINE_SOURCE_COMPILATION_ACTION_OVERFLOW_SCHEMA,
        "action_overflow_root": action_overflow.action_overflow_root,
        "denominator_weight": 0,
    })
    if expression_root != provenance.expression_overflow.overflow_aggregate_root:
        raise _check_failure(code.ROOT, f"{path}.expression_overflow.overflow_aggregate_root", "does not recompute")
    if residual_root != provenance.residual_overflow.overflow_aggregate_root:
        raise _check_failure(code.ROOT, f"{path}.residual_overflow.overflow_aggregate_root", "does not recompute")
    if action_root != action_overflow.action_overflow_metadata_root:
        raise _check_failure(code.ROOT, f"{path}.action_overflow.action_overflow_metadata_root", "does not recompute")
    rows_wire: list[dict[str, WireValue]] = []
    represented_weight = 0
    for row_index, row in enumerate(provenance.unit_rows):
        row_path = f"{path}.unit_rows[{row_index}]"
        represented_weight += row.represented_unit_count
        disposition_wire = _source_compilation_disposition_wire(row.disposition)
        expected_row_root = _identity_hash({
            "schema": _TIMELINE_SOURCE_COMPILATION_UNIT_ROW_SCHEMA,
            "source_unit_root": row.source_unit_root,
            "eligibility_terminal_root": row.eligibility_terminal_root,
            "represented_unit_count": row.represented_unit_count,
            "disposition": disposition_wire,
        })
        if expected_row_root != row.row_root:
            raise _check_failure(code.ROOT, f"{row_path}.row_root", "does not recompute")
        rows_wire.append({
            "source_unit_root": row.source_unit_root,
            "eligibility_terminal_root": row.eligibility_terminal_root,
            "represented_unit_count": row.represented_unit_count,
            "disposition": disposition_wire,
            "row_root": expected_row_root,
        })
    if represented_weight != provenance.represented_unit_weight:
        raise _check_failure(code.COUNT, f"{path}.represented_unit_weight", "does not recount")
    if len(negative_roots) != provenance.retained_source_negative_count:
        raise _check_failure(code.COUNT, f"{path}.retained_source_negative_count", "does not recount")
    if len(member_refs) != provenance.checked_member_ref_count:
        raise _check_failure(code.COUNT, f"{path}.checked_member_ref_count", "does not recount")
    if len(handoff_refs) != provenance.ordinary_handoff_row_count:
        raise _check_failure(code.COUNT, f"{path}.ordinary_handoff_row_count", "does not recount")
    expected_root = _identity_hash({
        "schema": _TIMELINE_SOURCE_COMPILATION_PROVENANCE_ROOTS_SCHEMA,
        "affecting_work_id": provenance.affecting_work_id,
        "affected_work_id": provenance.affected_work_id,
        "acquired_revision_root": provenance.acquired_revision_root,
        "denominator_account_root": provenance.denominator_account_root,
        "receiving_relation_root": provenance.receiving_relation_root,
        "eligibility_account_root": provenance.eligibility_account_root,
        "unit_rows": rows_wire,
        "expression_overflow_root": expression_root,
        "residual_overflow_root": residual_root,
        "action_overflow_metadata_root": action_root,
        "represented_unit_weight": represented_weight,
        "retained_source_negative_count": len(negative_roots),
        "checked_member_ref_count": len(member_refs),
        "ordinary_handoff_row_count": len(handoff_refs),
    })
    if expected_root != provenance.roots_root:
        raise _check_failure(code.ROOT, f"{path}.roots_root", "does not recompute")
    return _TimelineSourceCompilationProvenanceCheck(
        roots_root=expected_root,
        represented_unit_weight=represented_weight,
        retained_source_negative_count=len(negative_roots),
        checked_member_ref_count=len(member_refs),
        ordinary_handoff_row_count=len(handoff_refs),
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
    supported_schemas = {
        TIMELINE_CHECKED_TRANSITION_HISTORY_INPUT_ACCOUNT_SCHEMA,
        _TIMELINE_CHECKED_TRANSITION_HISTORY_INPUT_ACCOUNT_SCHEMA_V2,
    }
    source_compilation_check: _TimelineSourceCompilationProvenanceCheck | None = None
    if account.schema not in supported_schemas:
        raise _check_failure(code.SPECIES, "account.schema", "schema is not supported")
    if account.source_account_roots is not None:
        _check_source_roots(account.source_account_roots)
    elif account.schema == TIMELINE_CHECKED_TRANSITION_HISTORY_INPUT_ACCOUNT_SCHEMA:
        raise _check_failure(
            code.SPECIES,
            "account.source_account_roots",
            "v1 accounts require checked-stage source roots",
        )
    if account.source_compilation_provenance is not None:
        if type(account.source_compilation_provenance) is not (
            TimelineSourceCompilationProvenanceRoots
        ):
            raise _check_failure(
                code.SPECIES,
                "account.source_compilation_provenance",
                "provenance is not exactly typed",
            )
        if (
            account.schema
            != _TIMELINE_CHECKED_TRANSITION_HISTORY_INPUT_ACCOUNT_SCHEMA_V2
        ):
            raise _check_failure(
                code.SPECIES,
                "account.schema",
                "source-compilation provenance requires schema v2",
            )
        source_compilation_check = _check_source_compilation_provenance_or_raise(
            account.source_compilation_provenance,
            path="account.source_compilation_provenance",
            _identity_hash=_identity_hash,
        )
    elif (
        account.schema
        == _TIMELINE_CHECKED_TRANSITION_HISTORY_INPUT_ACCOUNT_SCHEMA_V2
    ):
        raise _check_failure(
            code.SPECIES,
            "account.source_compilation_provenance",
            "v2 accounts require source-compilation provenance",
        )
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
    has_source_compilation_unresolved = False
    has_checked_stage_terminal = False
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
            if kind is TimelineHistoryInputSourceTerminalKind.SOURCE_COMPILATION_UNIT_UNRESOLVED:
                has_source_compilation_unresolved = True
            else:
                has_checked_stage_terminal = True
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
    if has_source_compilation_unresolved and (
        account.schema != _TIMELINE_CHECKED_TRANSITION_HISTORY_INPUT_ACCOUNT_SCHEMA_V2
        or source_compilation_check is None
    ):
        raise _check_failure(
            code.SPECIES,
            "account.source_compilation_provenance",
            "SOURCE_COMPILATION_UNIT_UNRESOLVED requires v2 compilation provenance",
        )
    if has_checked_stage_terminal and account.source_account_roots is None:
        raise _check_failure(
            code.SPECIES,
            "account.source_account_roots",
            "checked-stage terminals require checked-stage source roots",
        )
    if (
        source_compilation_check is not None
        and not has_source_compilation_unresolved
        and account.source_account_roots is None
    ):
        raise _check_failure(
            code.SPECIES,
            "account.source_account_roots",
            "compilation provenance without unresolved terminals requires checked-stage roots",
        )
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
    expected_roots_root = None
    if roots is not None:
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
                code.ROOT,
                "account.source_account_roots.roots_root",
                "does not recompute",
            )
        if counts["committed"] and roots.checked_transition_root is None:
            raise _check_failure(
                code.RELATION,
                "account.source_account_roots.checked_transition_root",
                "a committed terminal requires a checked transition root",
            )
    compilation_roots = account.source_compilation_provenance
    expected_compilation_roots_root = None
    if compilation_roots is not None:
        if (
            compilation_roots.affecting_work_id != account.affecting_work_id
            or compilation_roots.affected_work_id != account.affected_work_id
        ):
            raise _check_failure(
                code.ANCHOR,
                "account.source_compilation_provenance",
                "provenance work pair does not anchor the account",
            )
        if source_compilation_check is None:
            raise _check_failure(
                code.SPECIES,
                "account.source_compilation_provenance",
                "provenance grammar was not checked",
            )
        every_terminals = (
            *account.member_terminals,
            *account.account_residual_terminals,
        )
        terminals_by_root = {
            terminal.terminal_root: terminal for terminal in every_terminals
        }
        if any(
            type(terminal) is TimelineProvedExclusionInput
            for terminal in account.member_terminals
        ):
            raise _check_failure(
                code.SPECIES,
                "account.member_terminals",
                "source-compilation checked-member crosswalk has no proved-exclusion outcome",
            )
        checked_member_types = {
            TimelineCommittedVersionInput,
            TimelineBenignNoWriteInput,
            TimelineRequiredEffectUnresolvedInput,
        }
        checked_member_terminals_by_root = {
            terminal.terminal_root: terminal
            for terminal in account.member_terminals
            if type(terminal) in checked_member_types
            and not (
                type(terminal) is TimelineRequiredEffectUnresolvedInput
                and terminal.source_terminal_kind
                is TimelineHistoryInputSourceTerminalKind.SOURCE_COMPILATION_UNIT_UNRESOLVED
            )
        }
        expected_checked_member_bindings = {
            (terminal.input_unit_ref, terminal.terminal_root)
            for terminal in checked_member_terminals_by_root.values()
        }
        checked_member_bindings: list[tuple[str, str]] = []
        seen_checked_member_refs: set[str] = set()
        seen_checked_member_terminal_roots: set[str] = set()
        compilation_unresolved = tuple(
            terminal
            for terminal in every_terminals
            if type(terminal) is TimelineRequiredEffectUnresolvedInput
            and terminal.source_terminal_kind
            is TimelineHistoryInputSourceTerminalKind.SOURCE_COMPILATION_UNIT_UNRESOLVED
        )
        source_negative_history_roots: list[str] = []
        for row_index, row in enumerate(compilation_roots.unit_rows):
            row_path = f"account.source_compilation_provenance.unit_rows[{row_index}]"
            disposition = row.disposition
            if type(disposition) is TimelineSourceCompilationSourceNegativeArm:
                source_negative_history_roots.append(disposition.history_terminal_root)
                terminal = terminals_by_root.get(disposition.history_terminal_root)
                if terminal is None:
                    raise _check_failure(
                        code.RELATION,
                        f"{row_path}.disposition.history_terminal_root",
                        "source-negative row does not join a history terminal",
                    )
                if type(terminal) is not TimelineRequiredEffectUnresolvedInput:
                    raise _check_failure(
                        code.SPECIES,
                        f"{row_path}.disposition.history_terminal_root",
                        "source-negative join is not an unresolved required-effect terminal",
                    )
                if (
                    terminal.source_terminal_kind
                    is not TimelineHistoryInputSourceTerminalKind.SOURCE_COMPILATION_UNIT_UNRESOLVED
                ):
                    raise _check_failure(
                        code.RELATION,
                        f"{row_path}.disposition.history_terminal_root",
                        "source-negative join is not SOURCE_COMPILATION_UNIT_UNRESOLVED",
                    )
                if terminal.input_unit_ref != row.source_unit_root:
                    raise _check_failure(
                        code.RELATION,
                        f"{row_path}.source_unit_root",
                        "does not equal the joined terminal input_unit_ref",
                    )
                if terminal.input_owner_ref != compilation_roots.eligibility_account_root:
                    raise _check_failure(
                        code.RELATION,
                        f"{row_path}",
                        "joined terminal input_owner_ref is not the eligibility account",
                    )
                if (
                    terminal.upstream_unresolved_root
                    != disposition.upstream_negative_root
                ):
                    raise _check_failure(
                        code.RELATION,
                        f"{row_path}.disposition.upstream_negative_root",
                        "does not equal the joined terminal upstream_unresolved_root",
                    )
                if (
                    terminal.compiled_occurrence_root is not None
                    or terminal.plan_member_ref is not None
                    or terminal.checked_transition_outcome_root is not None
                ):
                    raise _check_failure(
                        code.RELATION,
                        f"{row_path}",
                        "source-compilation unresolved keeps absent stage identities",
                    )
                if type(terminal.scope) is not UnknownInfluenceScope:
                    raise _check_failure(
                        code.ACTIVATION,
                        f"{row_path}",
                        "source-compilation unresolved scope must remain unknown",
                    )
                if type(terminal.activation) is not UnknownEffectiveInstant:
                    raise _check_failure(
                        code.ACTIVATION,
                        f"{row_path}",
                        "source-compilation unresolved activation must remain unknown",
                    )
            elif type(disposition) is TimelineSourceCompilationCheckedMemberArm:
                for entry_index, entry in enumerate(disposition.member_crosswalk):
                    entry_path = (
                        f"{row_path}.disposition.member_crosswalk[{entry_index}]"
                    )
                    terminal = checked_member_terminals_by_root.get(
                        entry.history_terminal_root
                    )
                    if terminal is None:
                        raise _check_failure(
                            code.RELATION,
                            f"{entry_path}.history_terminal_root",
                            "checked-member entry does not join a history terminal",
                        )
                    if entry.member_ref != terminal.input_unit_ref:
                        raise _check_failure(
                            code.RELATION,
                            f"{entry_path}.member_ref",
                            "does not equal the joined terminal input_unit_ref",
                        )
                    if (
                        entry.member_ref in seen_checked_member_refs
                        or entry.history_terminal_root in seen_checked_member_terminal_roots
                    ):
                        raise _check_failure(
                            code.IDENTITY,
                            entry_path,
                            "checked-member crosswalk ref and terminal roots must be globally unique",
                        )
                    seen_checked_member_refs.add(entry.member_ref)
                    seen_checked_member_terminal_roots.add(entry.history_terminal_root)
                    checked_member_bindings.append(
                        (entry.member_ref, entry.history_terminal_root)
                    )
                    if (
                        entry.member_outcome
                        is TimelineSourceCompilationCheckedMemberOutcome.COMMITTED
                    ):
                        if type(terminal) is not TimelineCommittedVersionInput:
                            raise _check_failure(
                                code.SPECIES,
                                entry_path,
                                "committed member outcome requires a committed terminal",
                            )
                        # The member coordinate and original terminal root both
                        # join; contribution occurrence derives from that terminal.
                        if not terminal.contribution_occurrence_root:
                            raise _check_failure(
                                code.RELATION,
                                entry_path,
                                "committed member lacks a derivable contribution occurrence",
                            )
                    elif (
                        entry.member_outcome
                        is TimelineSourceCompilationCheckedMemberOutcome.BENIGN_NO_WRITE
                    ):
                        if type(terminal) is not TimelineBenignNoWriteInput:
                            raise _check_failure(
                                code.SPECIES,
                                entry_path,
                                "benign member outcome requires a benign terminal",
                            )
                    elif (
                        entry.member_outcome
                        is TimelineSourceCompilationCheckedMemberOutcome.REQUIRED_EFFECT_UNRESOLVED
                    ):
                        if type(terminal) is not TimelineRequiredEffectUnresolvedInput:
                            raise _check_failure(
                                code.SPECIES,
                                entry_path,
                                "unresolved member outcome requires an unresolved terminal",
                            )
                        if (
                            terminal.source_terminal_kind
                            is TimelineHistoryInputSourceTerminalKind.SOURCE_COMPILATION_UNIT_UNRESOLVED
                        ):
                            raise _check_failure(
                                code.RELATION,
                                entry_path,
                                "checked-member unresolved cannot be source-compilation unresolved",
                            )
                    else:
                        raise _check_failure(
                            code.SPECIES,
                            f"{entry_path}.member_outcome",
                            "member outcome is outside the closed set",
                        )
            elif type(disposition) is TimelineSourceCompilationOrdinaryHandoffArm:
                # Arm presence is not applied-state success. Full ordinary
                # population membership join requires
                # TimelineSourceCompilationOrdinaryHandoffJoinInput.
                continue
            else:
                raise _check_failure(
                    code.SPECIES,
                    f"{row_path}.disposition",
                    "disposition is outside the closed source-compilation arms",
                )
        if (
            len(checked_member_bindings) != len(expected_checked_member_bindings)
            or set(checked_member_bindings) != expected_checked_member_bindings
        ):
            raise _check_failure(
                code.RELATION,
                "account.source_compilation_provenance.unit_rows",
                "checked-member crosswalk is not a bijection over checked member terminals",
            )
        compilation_unresolved_roots = [
            terminal.terminal_root for terminal in compilation_unresolved
        ]
        if sorted(source_negative_history_roots) != sorted(compilation_unresolved_roots):
            raise _check_failure(
                code.RELATION,
                "account.source_compilation_provenance.unit_rows",
                "source-negative rows are not bijective with SOURCE_COMPILATION_UNIT_UNRESOLVED terminals",
            )
        if source_compilation_check.retained_source_negative_count != len(compilation_unresolved):
            raise _check_failure(
                code.COUNT,
                "account.source_compilation_provenance.retained_source_negative_count",
                "does not equal retained source-compilation unresolved terminals",
            )
        expected_compilation_roots_root = source_compilation_check.roots_root
    expected_account_payload: dict[str, WireValue] = {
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
    }
    if expected_roots_root is not None:
        expected_account_payload["source_account_roots_root"] = expected_roots_root
    if expected_compilation_roots_root is not None:
        expected_account_payload[
            "source_compilation_provenance_root"
        ] = expected_compilation_roots_root
    expected_account_root = _identity_hash(expected_account_payload)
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




def check_timeline_source_compilation_ordinary_handoff_join(
    provenance: TimelineSourceCompilationProvenanceRoots,
    join_inputs: tuple[TimelineSourceCompilationOrdinaryHandoffJoinInput, ...],
) -> TimelineSourceCompilationOrdinaryHandoffJoinAgreement | TimelineCompleteHistoryInputDisagreement:
    """Phase-local ordinary-handoff population join (not applied-state success).

    Complete-account checking admits ordinary arms without this input. This
    checker reconstructs ordinary-handoff rows against exact join witnesses and
    refuses to invent parent ordinary operation membership.
    """

    code = TimelineCompleteHistoryInputDisagreementCode
    try:
        checked_provenance = _check_source_compilation_provenance_or_raise(
            provenance, path="provenance"
        )
        if type(join_inputs) is not tuple:
            raise _check_failure(
                code.SPECIES,
                "join_inputs",
                "join_inputs is not an exact tuple",
            )
        ordinary_arms: dict[str, TimelineSourceCompilationOrdinaryHandoffArm] = {}
        for row in provenance.unit_rows:
            disposition = row.disposition
            if type(disposition) is TimelineSourceCompilationOrdinaryHandoffArm:
                ordinary_arms[disposition.checked_partition_handoff_ref] = disposition
        if len(join_inputs) != checked_provenance.ordinary_handoff_row_count:
            raise _check_failure(
                code.COUNT,
                "join_inputs",
                "join input count does not equal ordinary-handoff row count",
            )
        seen_handoffs: set[str] = set()
        for join_index, join in enumerate(join_inputs):
            path = f"join_inputs[{join_index}]"
            if type(join) is not TimelineSourceCompilationOrdinaryHandoffJoinInput:
                raise _check_failure(
                    code.SPECIES,
                    path,
                    "join input is not exactly typed",
                )
            try:
                _require_sha256_root(
                    join.checked_partition_handoff_ref,
                    f"{path}.checked_partition_handoff_ref",
                )
                if type(join.ordinary_operation_refs) is not tuple:
                    raise TypeError("ordinary_operation_refs must be an exact tuple")
                for ref_index, operation_ref in enumerate(join.ordinary_operation_refs):
                    _require_sha256_root(
                        operation_ref, f"{path}.ordinary_operation_refs[{ref_index}]"
                    )
                if join.ordinary_operation_population_root is not None:
                    _require_sha256_root(
                        join.ordinary_operation_population_root,
                        f"{path}.ordinary_operation_population_root",
                    )
                if join.ordinary_zero_output_receipt_root is not None:
                    _require_sha256_root(
                        join.ordinary_zero_output_receipt_root,
                        f"{path}.ordinary_zero_output_receipt_root",
                    )
            except (TypeError, ValueError) as error:
                raise _check_failure(code.SPECIES, path, str(error)) from error
            if len(set(join.ordinary_operation_refs)) != len(join.ordinary_operation_refs):
                raise _check_failure(
                    code.IDENTITY, f"{path}.ordinary_operation_refs", "duplicate operation refs"
                )
            if (join.ordinary_operation_population_root is None) == (
                join.ordinary_zero_output_receipt_root is None
            ):
                raise _check_failure(
                    code.SPECIES, path, "requires exactly one population or zero-output root"
                )
            if (
                join.ordinary_zero_output_receipt_root is not None
                and join.ordinary_operation_refs
            ):
                raise _check_failure(
                    code.COUNT,
                    f"{path}.ordinary_operation_refs",
                    "zero-output receipt requires an empty operation population",
                )
            if join.checked_partition_handoff_ref in seen_handoffs:
                raise _check_failure(
                    code.IDENTITY,
                    f"{path}.checked_partition_handoff_ref",
                    "duplicate handoff ref among join inputs",
                )
            seen_handoffs.add(join.checked_partition_handoff_ref)
            matched = ordinary_arms.get(join.checked_partition_handoff_ref)
            if matched is None:
                raise _check_failure(
                    code.RELATION,
                    path,
                    "join input does not match an ordinary-handoff row",
                )
            disposition = matched
            if (
                disposition.ordinary_operation_population_root
                != join.ordinary_operation_population_root
                or disposition.ordinary_zero_output_receipt_root
                != join.ordinary_zero_output_receipt_root
            ):
                raise _check_failure(
                    code.RELATION,
                    path,
                    "join input population/receipt roots do not match the ordinary arm",
                )
            if join.ordinary_operation_population_root is not None:
                expected_population_root = timeline_identity_hash(
                    {
                        "schema": (
                            "timeline.source_compilation_ordinary_operation_population"
                            ".internal.v2"
                        ),
                        "checked_partition_handoff_ref": (
                            join.checked_partition_handoff_ref
                        ),
                        "ordinary_operation_refs": list(join.ordinary_operation_refs),
                    }
                )
                if expected_population_root != join.ordinary_operation_population_root:
                    raise _check_failure(
                        code.ROOT,
                        f"{path}.ordinary_operation_population_root",
                        "does not recompute from ordinary_operation_refs",
                    )
    except _TimelineHistoryInputCheckFailure as failure:
        return TimelineCompleteHistoryInputDisagreement(
            code=failure.code,
            path=failure.path,
            detail=str(failure)[:400] or type(failure).__name__,
        )
    except (TypeError, ValueError) as error:
        return TimelineCompleteHistoryInputDisagreement(
            code=TimelineCompleteHistoryInputDisagreementCode.RELATION,
            path="join_inputs",
            detail=str(error)[:400] or type(error).__name__,
        )
    return TimelineSourceCompilationOrdinaryHandoffJoinAgreement(
        provenance_roots_root=checked_provenance.roots_root,
        matched_handoff_refs=tuple(sorted(seen_handoffs)),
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
    compilation = account.source_compilation_provenance
    projection: dict[str, WireValue] = {
        "schema": _schema,
        "history_input_account_root": account.history_input_account_root,
        "profile_id": account.profile_id,
        "affecting_work_id": account.affecting_work_id,
        "affected_work_id": account.affected_work_id,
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
    if roots is not None:
        projection["source_account_roots"] = {
            "checked_input_account_root": roots.checked_input_account_root,
            "checked_closure_root": roots.checked_closure_root,
            "checked_plan_account_root": roots.checked_plan_account_root,
            "plan_value_root": roots.plan_value_root,
            "checked_transition_root": roots.checked_transition_root,
            "checked_disposition_root": roots.checked_disposition_root,
        }
    if compilation is not None:
        projection["source_compilation_provenance"] = {
            "affecting_work_id": compilation.affecting_work_id,
            "affected_work_id": compilation.affected_work_id,
            "acquired_revision_root": compilation.acquired_revision_root,
            "denominator_account_root": compilation.denominator_account_root,
            "receiving_relation_root": compilation.receiving_relation_root,
            "eligibility_account_root": compilation.eligibility_account_root,
            "unit_rows": [
                {
                    "source_unit_root": row.source_unit_root,
                    "eligibility_terminal_root": row.eligibility_terminal_root,
                    "represented_unit_count": row.represented_unit_count,
                    "disposition": _source_compilation_disposition_wire(
                        row.disposition
                    ),
                    "row_root": row.row_root,
                }
                for row in compilation.unit_rows
            ],
            "expression_overflow": {
                "original_overflow_root": (
                    compilation.expression_overflow.original_overflow_root
                ),
                "omitted_count": compilation.expression_overflow.omitted_count,
                "omitted_digest": compilation.expression_overflow.omitted_digest,
                "overflow_aggregate_root": (
                    compilation.expression_overflow.overflow_aggregate_root
                ),
            },
            "residual_overflow": {
                "original_overflow_root": (
                    compilation.residual_overflow.original_overflow_root
                ),
                "omitted_count": compilation.residual_overflow.omitted_count,
                "omitted_digest": compilation.residual_overflow.omitted_digest,
                "overflow_aggregate_root": (
                    compilation.residual_overflow.overflow_aggregate_root
                ),
            },
            "action_overflow": {
                "action_overflow_root": (
                    compilation.action_overflow.action_overflow_root
                ),
                "action_overflow_metadata_root": (
                    compilation.action_overflow.action_overflow_metadata_root
                ),
                "denominator_weight": 0,
            },
            "represented_unit_weight": compilation.represented_unit_weight,
            "retained_source_negative_count": (
                compilation.retained_source_negative_count
            ),
            "checked_member_ref_count": compilation.checked_member_ref_count,
            "ordinary_handoff_row_count": compilation.ordinary_handoff_row_count,
            "roots_root": compilation.roots_root,
        }
    return projection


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
