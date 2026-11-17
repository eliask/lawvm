"""Independent verification of detached timeline-output products.

The verifier reads only the finished product's immutable primitive bytes and
root inventory.  It does not call the workspace, planner, executor,
finalization, producer constructors, producer equality, or producer semantic
projectors.  Its JSON codec and SHA-256 calculation are separate stdlib
bindings in this module so mutation of a function object captured by the
producer cannot mutate the verifier's implementation.

The verifier reports agreement or one typed disagreement.  It has no mutable
product reference after boundary extraction and cannot repair a product,
select an event, authorize execution, or mutate a serving map.
Its checked-history result proves product self-consistency only. The compiler
separately binds the finished product to its pre-finish CORE-1 input facts.
"""

from dataclasses import dataclass, field as dataclass_field
import datetime as _checker_datetime
from enum import StrEnum
from hashlib import sha256 as _checker_sha256
import json as _checker_json
from typing import TYPE_CHECKING, Mapping, Never, Protocol, Sequence, TypeIs, cast, final

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

    from lawvm.core.timeline_results import (
        GenesisInitialHistory,
        TimelineBaseSeedAccount,
    )


TIMELINE_FROZEN_OUTPUT_VERIFIER_ID = "core.timeline.frozen_output_primitive_verifier.v10"
TIMELINE_FROZEN_OUTPUT_VERIFIER_BOUNDARY = "frozen_product.canonical_primitives_and_root_inventory.v10"

_VALUE_MAP_SCHEMA = "timeline.value_map_root.internal.v1"
_VALUE_MAP_PROFILE = "timeline.value_map.canonical_address_final_version_commitments.v1"
_OCCURRENCE_MAPPING_SCHEMA = "timeline.occurrence_mapping_root.internal.v1"
_OCCURRENCE_MAPPING_PROFILE = "timeline.occurrence_mapping.coordinate_output_commitment.v1"
_OUTPUT_ACCOUNT_SCHEMA = "timeline.output_account_root.internal.v7"
_OUTPUT_ACCOUNT_PROFILE = "timeline.output_account.complete_declared_output_account.v7"
_ZERO_ONLY_HISTORY_OUTPUT_ACCOUNT_SCHEMA = "timeline.output_account_root.internal.v8"
_ZERO_ONLY_HISTORY_OUTPUT_ACCOUNT_PROFILE = (
    "timeline.output_account.complete_declared_output_account.checked_history_zero_only.v8"
)
_COMPOSITION_HISTORY_OUTPUT_ACCOUNT_SCHEMA = "timeline.output_account_root.internal.v9"
_COMPOSITION_HISTORY_OUTPUT_ACCOUNT_PROFILE = (
    "timeline.output_account.complete_declared_output_account.checked_history_composition.v9"
)
_SINGLE_WAVE_COMPOSITION_HISTORY_OUTPUT_ACCOUNT_SCHEMA = (
    "timeline.output_account_root.internal.v10"
)
_SINGLE_WAVE_COMPOSITION_HISTORY_OUTPUT_ACCOUNT_PROFILE = (
    "timeline.output_account.complete_declared_output_account.checked_history_composition.v10"
)
_ZERO_WAVE_INFLUENCE_COMPOSITION_HISTORY_OUTPUT_ACCOUNT_SCHEMA = (
    "timeline.output_account_root.internal.v11"
)
_ZERO_WAVE_INFLUENCE_COMPOSITION_HISTORY_OUTPUT_ACCOUNT_PROFILE = (
    "timeline.output_account.complete_declared_output_account."
    "checked_history_zero_wave_influence.v11"
)
_ORDINARY_HISTORY_COMPOSITION_HISTORY_OUTPUT_ACCOUNT_SCHEMA = (
    "timeline.output_account_root.internal.v12"
)
_ORDINARY_HISTORY_COMPOSITION_HISTORY_OUTPUT_ACCOUNT_PROFILE = (
    "timeline.output_account.complete_declared_output_account."
    "ordinary_history_composition.v1"
)
_SINGLE_WAVE_SIBLING_SOURCE_NEGATIVE_OUTPUT_ACCOUNT_SCHEMA = (
    "timeline.output_account_root.internal.v13"
)
_SINGLE_WAVE_SIBLING_SOURCE_NEGATIVE_OUTPUT_ACCOUNT_PROFILE = (
    "timeline.output_account.complete_declared_output_account."
    "checked_history_single_wave_sibling_source_negative.v13"
)
_ZERO_WAVE_INFLUENCE_POPULATION_OUTPUT_ACCOUNT_SCHEMA = (
    "timeline.output_account_root.internal.v14"
)
_ZERO_WAVE_INFLUENCE_POPULATION_OUTPUT_ACCOUNT_PROFILE = (
    "timeline.output_account.complete_declared_output_account."
    "checked_history_zero_wave_influence_population.v14"
)
_SINGLE_WAVE_SIBLING_SOURCE_NEGATIVE_SCHEMA = (
    "timeline.checked_history_single_wave_sibling_source_negative.internal.v1"
)
_SINGLE_WAVE_SIBLING_SOURCE_NEGATIVE_FIELDS = frozenset(
    {
        "schema",
        "source_work_id",
        "source_slot_order",
        "retained_unresolved_influence",
    }
)
_ZERO_WAVE_RETAINED_INFLUENCE_SCHEMA = (
    "timeline.checked_history_zero_wave_retained_influence.internal.v1"
)
_ZERO_WAVE_RETAINED_INFLUENCE_ACCOUNT_SCHEMA = (
    "timeline.checked_history_zero_wave_retained_influence_account.internal.v1"
)
_ZERO_WAVE_RETAINED_INFLUENCE_POPULATION_SCHEMA = (
    "timeline.checked_history_zero_wave_retained_influence_population.internal.v1"
)
_ZERO_WAVE_RETAINED_INFLUENCE_ACCOUNT_FIELDS = frozenset(
    {
        "schema",
        "source_work_id",
        "source_slot_order",
        "account_row_root",
        "retained_unresolved_influence",
    }
)
_ZERO_WAVE_RETAINED_INFLUENCE_POPULATION_FIELDS = frozenset(
    {
        "schema",
        "population_root",
        "union_influence_account_root",
        "rows",
    }
)
_ZERO_WAVE_RETAINED_INFLUENCE_FIELDS = frozenset(
    {
        "schema",
        "influence_account_root",
        "influence_count",
        "unresolved_terminals",
        "source_history_input_account_root",
        "profile_id",
        "affecting_work_id",
        "source_account_roots_root",
        "source_compilation_provenance_root",
    }
)
_ZERO_WAVE_UNRESOLVED_TERMINAL_FIELDS = frozenset(
    {
        "profile_id",
        "source_terminal_kind",
        "input_unit_ref",
        "input_owner_ref",
        "source_member_order",
        "affected_work_id",
        "affecting_work_id",
        "compiled_occurrence_root",
        "plan_member_ref",
        "checked_transition_outcome_root",
        "outer_result_reason",
        "upstream_unresolved_root",
        "scope",
        "activation",
        "reason_codes",
    }
)
_ZERO_WAVE_SCOPE_FIELDS = frozenset(
    {"kind", "write_region", "dependency_paths"}
)
_ZERO_WAVE_ACTIVATION_FIELDS = frozenset({"kind", "value"})
_REQUIRED_EFFECT_INFLUENCE_SCHEMA = (
    "timeline.required_effect_influence.internal.v1"
)
_INFLUENCE_DISCHARGE_UNDISCHARGED = "undischarged"
_SERVING_SCHEMA = "timeline.frozen_serving_value_map.internal.v1"
_DECLARED_SCHEMA = "timeline.frozen_declared_producer_population.internal.v1"
_PRODUCED_SCHEMA = "timeline.frozen_produced_output_ledger.internal.v2"
_TRANSFORMATION_SCHEMA = "timeline.frozen_transformation_population.internal.v2"
_WRITER_RECEIPT_SCHEMA = "timeline.frozen_writer_coordinate_receipt_population.internal.v3"
_RECONCILIATION_SCHEMA = "timeline.frozen_reconciliation_receipt_population.internal.v1"
_STANDALONE_PLANNING_INPUT_SCHEMA = "timeline.frozen_standalone_planning_input_population.internal.v2"
_STANDALONE_PLANNING_INPUT_ROW_SCHEMA = "timeline.standalone_event.planning_input.internal.v2"
_STANDALONE_TERMINAL_SCHEMA = "timeline.frozen_standalone_event_terminal_population.internal.v5"
_RESIDUAL_SCHEMA = "timeline.frozen_output_residual_population.internal.v3"
_COVERAGE_SCHEMA = "timeline.frozen_output_account_coverage.internal.v1"
_INTRINSIC_VERSION_SCHEMA = "timeline.intrinsic_final_version.internal.v2"

_BASE_PRODUCER_SCHEMA = "timeline.base_version_producer.internal.v3"
_OPERATION_PRODUCER_SCHEMA = "timeline.operation_version_producer.internal.v3"
_EVENT_PRODUCER_SCHEMA = "timeline.temporal_event_version_producer.internal.v3"
_MIGRATION_PRODUCER_SCHEMA = "timeline.migration_version_producer.internal.v1"
_CONTRIBUTION_PRODUCER_SCHEMA = "timeline.committed_contribution_version_producer.internal.v1"
_CONTRIBUTION_WRITE_ORIGIN_CODEC = "lawvm.timeline.committed_contribution_write_origin.internal.v1"
_CONTRIBUTION_REPLAY_ORIGIN_FIELDS = frozenset(
    {
        "kind",
        "codec",
        "compiled_occurrence_root",
        "plan_value_root",
        "plan_member_ref",
        "checked_transition_outcome_root",
        "affecting_work_id",
        "affected_work_id",
        "resolved_target_path",
        "transition_instant",
        "state_revision",
        "contribution_producer_root",
        "origin_root",
    }
)
_OPERATION_REPLAY_ORIGIN_FIELDS = frozenset(
    {
        "action",
        "original_target",
        "landed_target",
        "declared_destination",
        "resolved_effective",
    }
)
_DECLARED_POPULATION_ROOT_SCHEMA = "timeline.declared_producer_population.internal.v3"
_OUTPUT_SUBJECT_SCHEMA = "timeline.produced_version_output_subject.internal.v3"
_OUTPUT_KEY_SCHEMA = "timeline.output_key.internal.v2"
_ROW_IDENTITY_SCHEMA = "timeline.produced_version_row_identity.internal.v4"
_ROW_SCHEMA = "timeline.produced_version_row.internal.v4"
_PRODUCED_POPULATION_SCHEMA = "timeline.produced_version_population.internal.v3"
_PRODUCTION_JOIN_SCHEMA = "timeline.version_production_join.internal.v3"
_ENRICHMENT_JOIN_SCHEMA = "timeline.version_enrichment_join.internal.v3"
_FINAL_MAP_OCCURRENCE_SCHEMA = "timeline.final_output_occurrence.internal.v2"
_RECONCILIATION_RECEIPT_SCHEMA = "timeline.version_reconciliation_receipt.internal.v3"
_TEMPORAL_EVENT_OCCURRENCE_SCHEMA = "timeline.temporal_event_occurrence.internal.v2"
_ORDERED_TEMPORAL_EVENT_SCHEMA = "lawvm.timeline_input.temporal_events.ordered.v1"
_OPERATION_OCCURRENCE_SCHEMA = "timeline.operation_occurrence.internal.v2"
_OPERATION_IDENTITY_SCHEMA = "lawvm.operation_identity.observation.v1"
_CANDIDATE_STATE_SCHEMA = "timeline.issue_candidate_state.internal.v1"
_STANDALONE_PLANNING_POLICY = "timeline.standalone_event.immutable_write_plan.v1"

_PARTITIONS = (
    "base",
    "operation",
    "temporal_event",
    "migration",
    "committed_contribution",
)
_WRITABLE_PARTITIONS = ("base", "operation", "temporal_event", "committed_contribution")
_CONTRIBUTION_INTRINSIC_VARIANT_KIND = "permanent"
_CONTRIBUTION_TEMPORARY_VARIANT_KIND = "temporary"
_CONTRIBUTION_INTRINSIC_SNAPSHOT_OWNERSHIP = "complete_subtree"
_ROOT_HEX = frozenset("0123456789abcdef")
_VERSION_VARIANT_KINDS = frozenset({"permanent", "temporary"})
_SNAPSHOT_OWNERSHIP_VALUES = frozenset(
    {
        "complete_subtree",
        "sparse_overlay",
        "node_only",
        "tombstone",
        "unresolved",
    }
)
_REPLAY_ACTIONS = frozenset(
    {
        "replace",
        "repeal",
        "insert",
        "renumber",
        "move",
        "heading_replace",
        "meta",
        "text_patch",
    }
)
_AUTHORITY_LAYERS = frozenset({"enacted", "proposal", "draft", "consultation", "editorial", "oracle", "unbound"})
_LEGAL_STATUSES = frozenset(
    {
        "commenced",
        "uncommenced",
        "pending_condition",
        "withdrawn",
        "failed",
        "superseded",
        "unknown",
    }
)
_ADDRESS_SPECIALS = frozenset(
    {
        "",
        "body",
        "heading",
        "intro",
        "table",
        "table_header",
        "table_body",
        "repeal_notice",
        "editorial_notice",
        "footnote",
        "whole_act",
    }
)
_STANDALONE_REASONS = frozenset(
    {
        "no_state_change",
        "no_supported_applicability",
        "already_active",
        "selection_conflict",
        "empty_same_day_interval",
        "no_matching_address",
        "missing_execution_date",
        "no_active_content",
        "no_prior_substantive_content",
    }
)
_CONTRADICTION_KINDS = frozenset(
    {
        "event_occurrence",
        "binding_mode",
        "target_statute",
        "authority_source",
        "selected_operation",
        "branch_context",
        "policy",
        "snapshot_commitment",
    }
)
_EXPECTED_OBSERVED_FACTS = _CONTRADICTION_KINDS
_EVENT_FACT_KIND = {
    "no_matching_address": "temporal_event_not_matched",
    "missing_execution_date": "missing_operation_date",
    "unsupported_applicability_dimension": "unsupported_applicability_dimension",
    "no_active_content": "temporal_event_not_matched",
    "empty_same_day_interval": "empty_same_day_interval",
    "no_prior_substantive_content": "temporal_event_not_matched",
}

type Primitive = None | bool | int | str | Sequence[Primitive] | Mapping[str, Primitive]


class _TimelineOutputRootDomainPrimitiveSource(Protocol):
    @property
    def value(self) -> str: ...


class TimelineOutputRootInventoryEntryPrimitiveSource(Protocol):
    @property
    def domain(self) -> _TimelineOutputRootDomainPrimitiveSource: ...

    @property
    def schema(self) -> str: ...

    @property
    def profile(self) -> str: ...

    @property
    def canonical_preimage(self) -> bytes: ...

    @property
    def baseline_root(self) -> str: ...


class TimelineOutputRootInventoryPrimitiveSource(Protocol):
    @property
    def value_map(self) -> TimelineOutputRootInventoryEntryPrimitiveSource: ...

    @property
    def occurrence_mapping(
        self,
    ) -> TimelineOutputRootInventoryEntryPrimitiveSource: ...

    @property
    def output_account(self) -> TimelineOutputRootInventoryEntryPrimitiveSource: ...


class TimelineFrozenOutputAccountPrimitiveSource(Protocol):
    @property
    def declared_population(self) -> bytes: ...

    @property
    def production_joins(self) -> bytes: ...

    @property
    def produced_outputs(self) -> bytes: ...

    @property
    def transformations(self) -> bytes: ...

    @property
    def writer_coordinate_receipts(self) -> bytes: ...

    @property
    def reconciliation_receipts(self) -> bytes: ...

    @property
    def standalone_planning_inputs(self) -> bytes: ...

    @property
    def standalone_event_terminals(self) -> bytes: ...

    @property
    def residual_commitments(self) -> bytes: ...

    @property
    def coverage(self) -> bytes: ...

    @property
    def canonical_preimage(self) -> bytes: ...

    @property
    def checked_history_input_expectation(self) -> bytes | None: ...

    @property
    def checked_history_composition_expectation(self) -> bytes | None: ...

    @property
    def ordinary_history_composition_expectation(self) -> bytes | None: ...


class TimelineFrozenOutputProductPrimitiveSource(Protocol):
    @property
    def serving_value_map_projection(self) -> bytes: ...

    @property
    def placement_relation_projection(self) -> bytes: ...

    @property
    def output_account(self) -> TimelineFrozenOutputAccountPrimitiveSource: ...

    @property
    def root_inventory(self) -> TimelineOutputRootInventoryPrimitiveSource: ...


def _is_exact_list(value: Primitive) -> TypeIs[list[Primitive]]:
    return type(value) is list


def _is_exact_mapping(value: Primitive) -> TypeIs[dict[str, Primitive]]:
    return type(value) is dict


class TimelineOutputVerificationDisagreementCode(StrEnum):
    """Closed failure families emitted by independent output verification."""

    PRIMITIVE_SPECIES = "primitive_species"
    CANONICAL_ENCODING = "canonical_encoding"
    SCHEMA_PROFILE = "schema_profile"
    ROOT_MISMATCH = "root_mismatch"
    FROZEN_SECTION = "frozen_section"
    DECLARED_POPULATION = "declared_population"
    PRODUCER_TERMINAL = "producer_terminal"
    OUTPUT_SUBJECT = "output_subject"
    OUTPUT_KEY = "output_key"
    PRODUCTION_JOIN = "production_join"
    TRANSFORMATION = "transformation"
    TERMINAL_DISPOSITION = "terminal_disposition"
    PLACEMENT = "placement"
    RECONCILIATION = "reconciliation"
    PLANNING_INPUT = "planning_input"
    RESIDUAL_ACCOUNTING = "residual_accounting"
    COVERAGE = "coverage"


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineOutputVerificationDisagreement:
    """One typed reason a frozen product did not independently reconstruct."""

    code: TimelineOutputVerificationDisagreementCode
    path: str
    detail: str
    verifier_id: str = TIMELINE_FROZEN_OUTPUT_VERIFIER_ID


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineOutputVerificationAgreement:
    """Independently reconstructed roots and complete-account cardinalities."""

    verifier_id: str
    boundary: str
    value_map_root: str
    occurrence_mapping_root: str
    output_account_root: str
    declared_partition_counts: tuple[int, int, int, int, int]
    producer_terminal_count: int
    zero_output_producer_terminal_count: int
    produced_occurrence_count: int
    final_placement_count: int
    transformation_count: int
    residual_finding_count: int


type TimelineOutputVerificationResult = TimelineOutputVerificationAgreement | TimelineOutputVerificationDisagreement


def _require_binding_root(value: str, path: str) -> None:
    if (
        type(value) is not str
        or len(value) != 71
        or not value.startswith("sha256:")
        or any(character not in _ROOT_HEX for character in value[7:])
    ):
        raise ValueError(f"{path} must be a sha256 root")


class TimelineCheckedHistoryOutputBindingDisagreementCode(StrEnum):
    """Closed failures for the compiler's input-to-product history relation."""

    INPUT_OUTPUT_MISMATCH = "input_output_mismatch"
    OUTPUT_VERIFICATION_JOIN = "output_verification_join"


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineCheckedHistoryInputOutputExpectation:
    """CORE-1 checked history facts retained by the compiler before finishing."""

    history_input_account_root: str
    profile_id: str
    affecting_work_id: str
    affected_work_id: str
    member_terminal_roots: tuple[str, ...]
    account_residual_terminal_roots: tuple[str, ...]
    contribution_occurrence_roots: tuple[str, ...]
    influence_account_root: str
    history_input_terminal_count: int
    committed_version_terminal_count: int
    benign_no_write_terminal_count: int
    proved_exclusion_terminal_count: int
    unresolved_required_effect_terminal_count: int
    invalid_or_unreadable_terminal_count: int
    influence_count: int
    checked_input_account_root: str
    checked_closure_root: str
    checked_plan_account_root: str
    plan_value_root: str | None
    checked_transition_root: str | None
    checked_disposition_root: str | None

    def __post_init__(self) -> None:
        for name, value in (
            ("history_input_account_root", self.history_input_account_root),
            ("influence_account_root", self.influence_account_root),
            ("checked_input_account_root", self.checked_input_account_root),
            ("checked_closure_root", self.checked_closure_root),
            ("checked_plan_account_root", self.checked_plan_account_root),
        ):
            _require_binding_root(value, f"expectation.{name}")
        for name, value in (
            ("plan_value_root", self.plan_value_root),
            ("checked_transition_root", self.checked_transition_root),
            ("checked_disposition_root", self.checked_disposition_root),
        ):
            if value is not None:
                _require_binding_root(value, f"expectation.{name}")
        for name, value in (
            ("profile_id", self.profile_id),
            ("affecting_work_id", self.affecting_work_id),
            ("affected_work_id", self.affected_work_id),
        ):
            if type(value) is not str or not value:
                raise TypeError(f"history binding expectation {name} must be non-empty text")
        for name, roots in (
            ("member_terminal_roots", self.member_terminal_roots),
            ("account_residual_terminal_roots", self.account_residual_terminal_roots),
            ("contribution_occurrence_roots", self.contribution_occurrence_roots),
        ):
            if type(roots) is not tuple:
                raise TypeError(f"history binding expectation {name} must be an exact tuple")
            for index, root in enumerate(roots):
                _require_binding_root(root, f"expectation.{name}[{index}]")
            if len(roots) != len(set(roots)):
                raise ValueError(f"history binding expectation {name} must be unique")
        for name, count in (
            ("history_input_terminal_count", self.history_input_terminal_count),
            ("committed_version_terminal_count", self.committed_version_terminal_count),
            ("benign_no_write_terminal_count", self.benign_no_write_terminal_count),
            ("proved_exclusion_terminal_count", self.proved_exclusion_terminal_count),
            (
                "unresolved_required_effect_terminal_count",
                self.unresolved_required_effect_terminal_count,
            ),
            ("invalid_or_unreadable_terminal_count", self.invalid_or_unreadable_terminal_count),
            ("influence_count", self.influence_count),
        ):
            if type(count) is not int or count < 0:
                raise TypeError(f"history binding expectation {name} must be a non-negative int")
        if self.history_input_terminal_count != (
            len(self.member_terminal_roots) + len(self.account_residual_terminal_roots)
        ):
            raise ValueError("history binding expectation terminal populations do not join")
        if self.history_input_terminal_count != sum(
            (
                self.committed_version_terminal_count,
                self.benign_no_write_terminal_count,
                self.proved_exclusion_terminal_count,
                self.unresolved_required_effect_terminal_count,
                self.invalid_or_unreadable_terminal_count,
            )
        ):
            raise ValueError("history binding expectation species counts do not join")
        if self.committed_version_terminal_count != len(self.contribution_occurrence_roots):
            raise ValueError("history binding expectation committed population does not join")
        if self.influence_count != self.unresolved_required_effect_terminal_count:
            raise ValueError("history binding expectation influence count does not join")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineCheckedHistoryOutputBindingDisagreement:
    """One mismatch between CORE-1 input facts and a verified finished product."""

    code: TimelineCheckedHistoryOutputBindingDisagreementCode
    path: str
    detail: str


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineCheckedHistoryOutputBindingAgreement:
    """Compiler-owned relation between checked input (or its absence) and output."""

    expected_history_input_account_root: str | None
    output_account_root: str
    expected_history_composition_root: str | None = None
    binding_root: str = dataclass_field(init=False)

    def __post_init__(self) -> None:
        if self.expected_history_input_account_root is not None:
            _require_binding_root(
                self.expected_history_input_account_root,
                "agreement.expected_history_input_account_root",
            )
        _require_binding_root(self.output_account_root, "agreement.output_account_root")
        if self.expected_history_composition_root is not None:
            _require_binding_root(
                self.expected_history_composition_root,
                "agreement.expected_history_composition_root",
            )
            if self.expected_history_input_account_root is not None:
                raise ValueError("output binding cannot join both history profiles")
        binding_preimage: dict[str, Primitive] = {
            "schema": "timeline.checked_history_input_output_binding.internal.v1",
            "expected_history_input_account_root": self.expected_history_input_account_root,
            "output_account_root": self.output_account_root,
        }
        if self.expected_history_composition_root is not None:
            binding_preimage = {
                "schema": "timeline.checked_history_composition_output_binding.internal.v1",
                "expected_history_composition_root": self.expected_history_composition_root,
                "output_account_root": self.output_account_root,
            }
        object.__setattr__(self, "binding_root", _identity_hash(binding_preimage))


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineGenesisHistoryOutputBindingAgreement:
    """Compiler-owned relation between a genesis initial history and its output."""

    expected_genesis_input_root: str
    base_seed_account_root: str
    output_account_root: str
    binding_root: str = dataclass_field(init=False)

    def __post_init__(self) -> None:
        _require_binding_root(
            self.expected_genesis_input_root,
            "agreement.expected_genesis_input_root",
        )
        _require_binding_root(
            self.base_seed_account_root,
            "agreement.base_seed_account_root",
        )
        _require_binding_root(self.output_account_root, "agreement.output_account_root")
        object.__setattr__(
            self,
            "binding_root",
            _identity_hash(
                {
                    "schema": "timeline.genesis_initial_history_output_binding.internal.v1",
                    "expected_genesis_input_root": self.expected_genesis_input_root,
                    "base_seed_account_root": self.base_seed_account_root,
                    "output_account_root": self.output_account_root,
                }
            ),
        )


class TimelineOrdinaryHistoryOutputBindingDisagreementCode(StrEnum):
    """Closed failures for ordinary composition input-to-product binding."""

    INPUT_OUTPUT_MISMATCH = "input_output_mismatch"
    OUTPUT_VERIFICATION_JOIN = "output_verification_join"


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineOrdinaryHistoryOutputBindingDisagreement:
    """One mismatch between ordinary composition facts and a verified product."""

    code: TimelineOrdinaryHistoryOutputBindingDisagreementCode
    path: str
    detail: str


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineOrdinaryHistoryOutputBindingAgreement:
    """Compiler-owned relation between ordinary composition and output."""

    expected_history_composition_root: str
    output_account_root: str
    binding_root: str = dataclass_field(init=False)

    def __post_init__(self) -> None:
        _require_binding_root(
            self.expected_history_composition_root,
            'agreement.expected_history_composition_root',
        )
        _require_binding_root(self.output_account_root, 'agreement.output_account_root')
        object.__setattr__(
            self,
            'binding_root',
            _identity_hash(
                {
                    'schema': 'timeline.ordinary_history_composition_output_binding.internal.v1',
                    'expected_history_composition_root': self.expected_history_composition_root,
                    'output_account_root': self.output_account_root,
                }
            ),
        )


type TimelineCheckedHistoryOutputBindingResult = (
    TimelineCheckedHistoryOutputBindingAgreement
    | TimelineCheckedHistoryOutputBindingDisagreement
)


@final
class _VerificationFailure(ValueError):
    def __init__(
        self,
        *,
        code: TimelineOutputVerificationDisagreementCode,
        path: str,
        detail: str,
    ) -> None:
        self.code = code
        self.path = path
        self.detail = detail
        super().__init__(f"{code.value}:{path}:{detail}")


@final
class _VerifierInvariantError(RuntimeError):
    """Raised when a checked verifier fact violates its internal shape."""


def _fail(
    code: TimelineOutputVerificationDisagreementCode,
    path: str,
    detail: str,
) -> Never:
    raise _VerificationFailure(code=code, path=path, detail=detail)


def _reject_float(_value: str) -> Never:
    _fail(
        TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES,
        "canonical_json",
        "floating-point values are not canonical primitives",
    )


def _reject_constant(_value: str) -> Never:
    _fail(
        TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES,
        "canonical_json",
        "non-finite numeric constants are not canonical primitives",
    )


def _pairs_to_mapping(
    pairs: list[tuple[str, Primitive]],
) -> dict[str, Primitive]:
    result: dict[str, Primitive] = {}
    for key, value in pairs:
        if type(key) is not str:
            _fail(
                TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES,
                "canonical_json.<key>",
                "mapping keys must be exact strings",
            )
        if key in result:
            _fail(
                TimelineOutputVerificationDisagreementCode.CANONICAL_ENCODING,
                f"canonical_json.{key}",
                "duplicate mapping key",
            )
        result[key] = value
    return result


def _require_scalar_string(value: str, *, path: str) -> None:
    if value.isascii():
        return
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as exc:
        # Only surrogate code points are unencodable; ``start`` is the first.
        code_point = ord(value[exc.start])
        _fail(
            TimelineOutputVerificationDisagreementCode.CANONICAL_ENCODING,
            f"{path}[{exc.start}]",
            f"Unicode surrogate code point U+{code_point:04X} is forbidden",
        )


class _BmpEscapeTable(dict[int, str]):
    """Lazy ``str.translate`` table: U+0080-U+FFFF become ``\\uXXXX``.

    ASCII and astral code points map to themselves. BMP entries are filled on
    first use, so the table never exceeds the BMP size; astral code points are
    answered without being stored.
    """

    def __init__(self) -> None:
        super().__init__((code_point, chr(code_point)) for code_point in range(0x80))

    def __missing__(self, code_point: int) -> str:
        if code_point > 0xFFFF:
            return chr(code_point)
        replacement = f"\\u{code_point:04x}"
        self[code_point] = replacement
        return replacement


_BMP_ESCAPE_TABLE = _BmpEscapeTable()


def _escape_non_ascii_bmp(value: str) -> str:
    if value.isascii():
        return value
    return value.translate(_BMP_ESCAPE_TABLE)


def _primitive_path(base: str, segments: Sequence[int | str | None], segment: int | str | None) -> str:
    """Render a lazily tracked primitive path: ``[i]`` for lists, ``.key`` for mappings."""

    parts = [base]
    for part in (*segments, segment):
        if part is None:
            continue
        parts.append(f"[{part}]" if type(part) is int else f".{part}")
    return "".join(parts)


# Species are compared by type identity.  Set membership on type objects would
# use ``__eq__``/``__hash__``, which a metaclass can forge, so member kinds are
# collected as ``id(type(member))`` integers and compared with integer sets.
_STR_KIND = id(str)
_LIST_KIND = id(list)
_DICT_KIND = id(dict)
_PRIMITIVE_KINDS = frozenset({_STR_KIND, _LIST_KIND, _DICT_KIND, id(int), id(bool), id(type(None))})


def _member_kinds(members: Iterable[Primitive]) -> set[int]:
    return set(map(id, map(type, members)))


def _scalar_strings_accepted(strings: Iterable[Primitive]) -> bool:
    """True when no member holds a surrogate (one C-speed pass).

    Callers pass only exact ``str`` members, checked by type beforehand.
    """

    joined = "".join(strings)  # ty: ignore[no-matching-overload]
    if joined.isascii():
        return True
    try:
        joined.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _clean_container_children(
    container: list[Primitive] | dict[str, Primitive],
) -> list[tuple[int | str, Primitive]] | None:
    """Return a clean container's list/dict children in traversal order.

    "Clean" means every key and scalar member is an accepted exact primitive,
    so nothing at this level can fail.  ``None`` sends the container to the
    ordered member-by-member walk, which reports the first failure.
    """

    if isinstance(container, dict):
        if not _member_kinds(container) <= {_STR_KIND} or not _scalar_strings_accepted(container):
            return None
        members: Iterable[Primitive] = container.values()
    else:
        members = container
    kinds = _member_kinds(members)
    if not kinds <= _PRIMITIVE_KINDS:
        return None
    if _STR_KIND in kinds and not _scalar_strings_accepted(
        members if len(kinds) == 1 else (member for member in members if type(member) is str)
    ):
        return None
    if _LIST_KIND not in kinds and _DICT_KIND not in kinds:
        return []
    if isinstance(container, dict):
        return [(key, member) for key, member in reversed(container.items()) if type(member) is list or type(member) is dict]
    return [(index, member) for index, member in enumerate(container) if type(member) is list or type(member) is dict]


def _require_exact_primitive(value: Primitive, *, path: str) -> None:
    # Depth-first, lists in order and mappings in reverse insertion order, so
    # the first failure reported is the same one a stack of (value, path) pairs
    # would report. Paths are rendered only when a failure is raised.  Clean
    # containers are accepted by C-speed passes and only their list/dict
    # children are walked.
    segments: list[int | str | None] = []
    stack: list[Iterator[tuple[int | str | None, Primitive]]] = [iter(((None, value),))]
    while stack:
        for segment, candidate in stack[-1]:
            candidate_type = type(candidate)
            if isinstance(candidate, str):
                if candidate_type is not str:
                    _fail(
                        TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES,
                        _primitive_path(path, segments, segment),
                        "string primitives must use the exact builtin species",
                    )
                if not candidate.isascii():
                    _require_scalar_string(candidate, path=_primitive_path(path, segments, segment))
                continue
            if candidate is None or candidate_type is int or candidate_type is bool:
                continue
            if _is_exact_list(candidate):
                children = _clean_container_children(candidate)
                segments.append(segment)
                stack.append(iter(children) if children is not None else enumerate(candidate))
                break
            if _is_exact_mapping(candidate):
                children = _clean_container_children(candidate)
                if children is None:
                    for key in candidate:
                        if type(key) is not str:
                            _fail(
                                TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES,
                                f"{_primitive_path(path, segments, segment)}.<key>",
                                "mapping keys must be exact strings",
                            )
                        if not key.isascii():
                            _require_scalar_string(key, path=f"{_primitive_path(path, segments, segment)}.<key>")
                segments.append(segment)
                stack.append(iter(children) if children is not None else reversed(candidate.items()))
                break
            _fail(
                TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES,
                _primitive_path(path, segments, segment),
                "value is not an exact immutable JSON primitive species",
            )
        else:
            stack.pop()
            if segments:
                segments.pop()


def _encode_checked_primitive(value: Primitive) -> bytes:
    """Canonical bytes of a value already accepted by ``_require_exact_primitive``."""

    try:
        # The C encoder's ASCII mode writes every BMP code point U+0080-U+FFFF as
        # lowercase ``\uXXXX``, the canonical form.  It differs from canonical
        # bytes only for DEL (U+007F, escaped here, literal canonically) and for
        # astral code points (surrogate-pair escapes here, literal canonically);
        # any output that might contain either takes the literal route below.
        encoded = _checker_json.dumps(
            value,
            ensure_ascii=True,
            sort_keys=True,
            separators=(",", ":"),
        )
        if "\\ud" in encoded or "\\u007f" in encoded:
            encoded = _escape_non_ascii_bmp(
                _checker_json.dumps(
                    value,
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                )
            )
    except (RecursionError, ValueError) as exc:
        _fail(
            TimelineOutputVerificationDisagreementCode.CANONICAL_ENCODING,
            "canonical_json",
            f"canonical encoding failed: {type(exc).__name__}",
        )
    return encoded.encode("utf-8")


def _canonical_bytes(value: Primitive) -> bytes:
    _require_exact_primitive(value, path="canonical_json")
    return _encode_checked_primitive(value)


def _identity_hash(value: Primitive) -> str:
    return "sha256:" + _checker_sha256(_canonical_bytes(value)).hexdigest()


def _decoded_preimage_root(preimage: bytes) -> str:
    """Root of bytes that ``_decode`` accepted as the canonical encoding.

    ``_decode`` refuses any preimage other than ``_canonical_bytes`` of its
    decoded value, so this equals ``_identity_hash`` of that value.
    """

    return "sha256:" + _checker_sha256(preimage).hexdigest()


def _operation_identity_domain_root(domain: str, body: Primitive) -> str:
    """Recompute one operation-identity domain without producer imports."""

    envelope: Primitive = {
        "schema": _OPERATION_IDENTITY_SCHEMA,
        "domain": domain,
        "body": body,
    }
    digest = _checker_sha256()
    digest.update(b"lawvm:operation_identity:\x00")
    digest.update(_canonical_bytes(envelope))
    return "sha256:" + digest.hexdigest()


def _decode(preimage: bytes, *, path: str) -> Primitive:
    if type(preimage) is not bytes:
        _fail(
            TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES,
            path,
            "canonical preimage must be exact bytes",
        )
    try:
        text = preimage.decode("utf-8")
    except UnicodeDecodeError as exc:
        _fail(
            TimelineOutputVerificationDisagreementCode.CANONICAL_ENCODING,
            path,
            f"preimage is not UTF-8: {exc}",
        )
    try:
        decoded: Primitive = _checker_json.loads(
            text,
            object_pairs_hook=_pairs_to_mapping,
            parse_float=_reject_float,
            parse_constant=_reject_constant,
        )
    except _VerificationFailure:
        raise
    except _checker_json.JSONDecodeError as exc:
        _fail(
            TimelineOutputVerificationDisagreementCode.CANONICAL_ENCODING,
            path,
            f"preimage is not JSON: {exc.msg}",
        )
    except (RecursionError, ValueError) as exc:
        _fail(
            TimelineOutputVerificationDisagreementCode.CANONICAL_ENCODING,
            path,
            f"JSON primitive decoding failed: {type(exc).__name__}",
        )
    _require_exact_primitive(decoded, path=path)
    if _encode_checked_primitive(decoded) != preimage:
        _fail(
            TimelineOutputVerificationDisagreementCode.CANONICAL_ENCODING,
            path,
            "preimage is not the canonical byte encoding",
        )
    return decoded


def _mapping(
    value: Primitive,
    *,
    path: str,
    fields: frozenset[str] | None = None,
    code: TimelineOutputVerificationDisagreementCode = (TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES),
) -> dict[str, Primitive]:
    if not _is_exact_mapping(value):
        _fail(code, path, "value must be an exact mapping")
    result = value
    if fields is not None and frozenset(result) != fields:
        _fail(code, path, "mapping fields do not match the closed schema")
    return result


def _list(
    value: Primitive,
    *,
    path: str,
    code: TimelineOutputVerificationDisagreementCode = (TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES),
) -> list[Primitive]:
    if not _is_exact_list(value):
        _fail(code, path, "value must be an exact list")
    result = value
    return result


def _text(
    value: Primitive,
    *,
    path: str,
    code: TimelineOutputVerificationDisagreementCode = (TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES),
) -> str:
    if type(value) is not str:
        _fail(code, path, "value must be an exact string")
    result: str = value
    return result


def _closed_text(
    value: Primitive,
    *,
    allowed: frozenset[str],
    path: str,
    code: TimelineOutputVerificationDisagreementCode,
) -> str:
    result = _text(value, path=path, code=code)
    if result not in allowed:
        _fail(code, path, "value is outside its closed vocabulary")
    return result


def _integer(
    value: Primitive,
    *,
    path: str,
    minimum: int = 0,
    code: TimelineOutputVerificationDisagreementCode = (TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES),
) -> int:
    if type(value) is not int or value < minimum:
        _fail(code, path, f"value must be an exact integer >= {minimum}")
    result: int = value
    return result


def _optional_integer(
    value: Primitive,
    *,
    path: str,
    minimum: int = 0,
    code: TimelineOutputVerificationDisagreementCode = (TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES),
) -> int | None:
    if value is None:
        return None
    return _integer(value, path=path, minimum=minimum, code=code)


def _root(
    value: Primitive,
    *,
    path: str,
    code: TimelineOutputVerificationDisagreementCode = (TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH),
) -> str:
    root = _text(value, path=path, code=code)
    if len(root) != 71 or not root.startswith("sha256:") or any(character not in _ROOT_HEX for character in root[7:]):
        _fail(code, path, "value must be one lowercase sha256 root")
    return root


def _optional_root(
    value: Primitive,
    *,
    path: str,
    code: TimelineOutputVerificationDisagreementCode = (TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH),
) -> str | None:
    if value is None:
        return None
    return _root(value, path=path, code=code)


def _content_digest(value: Primitive, *, path: str) -> str:
    digest = _text(value, path=path)
    if digest and (len(digest) != 64 or any(character not in _ROOT_HEX for character in digest)):
        _fail(
            TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH,
            path,
            "content root must be empty or one lowercase SHA-256 digest",
        )
    return digest


_IR_CONTENT_FIELDS = frozenset({"kind", "label", "text", "attrs", "children"})
_IR_STATE_SNAPSHOT_SCHEMA = "lawvm.ir_state_snapshot.v1"
_IR_STATE_SNAPSHOT_DOMAIN = "promotion_ir_state_snapshot.v1"


def _ir_content_node(value: Primitive, *, path: str) -> dict[str, Primitive]:
    """Admit one detached IR JSON node without importing IRNode."""

    row = _mapping(value, path=path, fields=_IR_CONTENT_FIELDS)
    kind = _text(row["kind"], path=f"{path}.kind")
    if not kind:
        _fail(
            TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES,
            f"{path}.kind",
            "detached content kind must be non-empty",
        )
    if row["label"] is not None:
        _text(row["label"], path=f"{path}.label")
    _text(row["text"], path=f"{path}.text")
    attrs = row["attrs"]
    if not _is_exact_mapping(attrs):
        _fail(
            TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES,
            f"{path}.attrs",
            "detached content attrs must be an exact mapping",
        )
    _require_exact_primitive(attrs, path=f"{path}.attrs")
    _list(row["children"], path=f"{path}.children")
    return row


def _detached_content_text(value: Primitive, *, path: str) -> str:
    """Reconstruct the producer text walk from detached IR JSON."""

    node = _ir_content_node(value, path=path)
    children = _list(node["children"], path=f"{path}.children")
    text = _text(node["text"], path=f"{path}.text")
    if not children:
        return text
    parts: list[str] = []
    stack: list[tuple[dict[str, Primitive], str]] = [(node, path)]
    while stack:
        current, current_path = stack.pop()
        current_text = _text(current["text"], path=f"{current_path}.text")
        if current_text:
            parts.append(current_text)
        current_children = _list(
            current["children"],
            path=f"{current_path}.children",
        )
        nested: list[tuple[dict[str, Primitive], str]] = []
        for index, child_value in enumerate(current_children):
            child_path = f"{current_path}.children[{index}]"
            nested.append((_ir_content_node(child_value, path=child_path), child_path))
        stack.extend(reversed(nested))
    return " ".join(parts)


def _content_digest_from_detached(value: Primitive, *, path: str) -> str:
    if value is None:
        return ""
    text = _detached_content_text(value, path=path)
    return _checker_sha256(text.encode("utf-8")).hexdigest()


def _detached_ir_tree(value: Primitive, *, path: str) -> dict[str, Primitive]:
    """Admit one closed IR JSON tree without importing IRNode."""

    node = _ir_content_node(value, path=path)
    rebuilt: dict[str, Primitive] = {
        "kind": node["kind"],
        "label": node["label"],
        "text": node["text"],
        "attrs": node["attrs"],
        "children": [],
    }
    stack: list[tuple[dict[str, Primitive], dict[str, Primitive], str]] = [(node, rebuilt, path)]
    while stack:
        source, target, current_path = stack.pop()
        children = _list(source["children"], path=f"{current_path}.children")
        rebuilt_children: list[Primitive] = []
        nested: list[tuple[dict[str, Primitive], dict[str, Primitive], str]] = []
        for index, child_value in enumerate(children):
            child_path = f"{current_path}.children[{index}]"
            child = _ir_content_node(child_value, path=child_path)
            rebuilt_child: dict[str, Primitive] = {
                "kind": child["kind"],
                "label": child["label"],
                "text": child["text"],
                "attrs": child["attrs"],
                "children": [],
            }
            rebuilt_children.append(rebuilt_child)
            nested.append((child, rebuilt_child, child_path))
        target["children"] = rebuilt_children
        stack.extend(reversed(nested))
    return rebuilt


def _snapshot_root_from_detached(value: Primitive, *, path: str) -> str:
    """Reconstruct the attrs-inclusive snapshot root from frozen IR JSON."""

    tree = _detached_ir_tree(value, path=path)
    digest = _checker_sha256()
    digest.update(b"lawvm:" + _IR_STATE_SNAPSHOT_DOMAIN.encode("utf-8") + b"\x00")
    digest.update(
        _canonical_bytes(
            {
                "schema": _IR_STATE_SNAPSHOT_SCHEMA,
                "surface": "irnode_root",
                "attrs": "included_complete",
                "child_order": "document_order",
                "canonical_json_profile": "lawvm.canonical_json.v1",
                "tree": tree,
            }
        )
    )
    return "sha256:" + digest.hexdigest()


def _same_primitive(observed: Primitive, expected: Primitive) -> bool:
    """Compare two decoded primitives by exact species at every node.

    Python ``==`` merges scalar species (``True == 1``, ``False == 0``), also
    inside lists and mappings, so it can accept a committed value of the wrong
    species.  Every checker comparison whose operands may carry an unvalidated
    integer or boolean leaf goes through this compare.  Comparisons left on
    ``==`` have an exact-species validator on both operands, or exact strings
    or ``None`` at every leaf of one operand, which no other species equals.
    """

    pending: list[tuple[Primitive, Primitive]] = [(observed, expected)]
    while pending:
        left, right = pending.pop()
        if type(left) is not type(right):
            return False
        if _is_exact_list(left):
            right_list = cast(list[Primitive], right)
            if len(left) != len(right_list):
                return False
            pending.extend(zip(left, right_list, strict=True))
        elif _is_exact_mapping(left):
            right_mapping = cast(dict[str, Primitive], right)
            if (
                any(type(key) is not str for key in left)
                or any(type(key) is not str for key in right_mapping)
                or left.keys() != right_mapping.keys()
            ):
                return False
            pending.extend((left[key], right_mapping[key]) for key in left)
        elif left != right:
            return False
    return True


def _require_sorted(rows: list[Primitive], *, path: str) -> None:
    if not _same_primitive(rows, sorted(rows, key=_canonical_bytes)):
        _fail(
            TimelineOutputVerificationDisagreementCode.CANONICAL_ENCODING,
            path,
            "relation rows must use canonical byte order",
        )


def _applicability_row(
    dimension_value: Primitive,
    includes_value: Primitive,
    *,
    path: str,
    dimension_code: TimelineOutputVerificationDisagreementCode,
    species_code: TimelineOutputVerificationDisagreementCode,
    canonical_code: TimelineOutputVerificationDisagreementCode,
) -> tuple[str, tuple[str, ...]]:
    """Validate one applicability row without importing producer grammar."""

    dimension = _text(
        dimension_value,
        path=f"{path}.dimension",
        code=dimension_code,
    )
    if not dimension:
        _fail(
            dimension_code,
            f"{path}.dimension",
            "applicability dimension must be non-empty",
        )
    includes = _list(
        includes_value,
        path=f"{path}.includes",
        code=species_code,
    )
    include_values = tuple(
        _text(
            include,
            path=f"{path}.includes[{index}]",
            code=species_code,
        )
        for index, include in enumerate(includes)
    )
    for index, include in enumerate(include_values):
        if not include:
            _fail(
                species_code,
                f"{path}.includes[{index}]",
                "applicability include atoms must be nonempty",
            )
    if include_values != tuple(sorted(set(include_values))):
        _fail(
            canonical_code,
            f"{path}.includes",
            "applicability includes must be sorted and unique",
        )
    return dimension, include_values


def _require_sorted_applicability_population(
    rows: list[tuple[str, tuple[str, ...]]],
    *,
    path: str,
    code: TimelineOutputVerificationDisagreementCode,
) -> None:
    """Require native Python tuple order while retaining equal rows."""

    if tuple(rows) != tuple(sorted(rows)):
        _fail(
            code,
            path,
            "applicability rows must use Python string/tuple order",
        )


def _validate_frozen_address(
    value: Primitive,
    *,
    path: str,
) -> dict[str, Primitive]:
    """Recognize the complete canonical ``LegalAddress`` wire algebra."""

    row = _mapping(
        value,
        path=path,
        fields=frozenset({"path", "special", "ordinals", "root"}),
    )
    address_path = _list(row["path"], path=f"{path}.path")
    for index, part_value in enumerate(address_path):
        part = _list(part_value, path=f"{path}.path[{index}]")
        if len(part) != 2:
            _fail(
                TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES,
                f"{path}.path[{index}]",
                "address path item must be an exact pair",
            )
        kind_value, label_value = part
        kind = _text(kind_value, path=f"{path}.path[{index}].kind")
        if not kind:
            _fail(
                TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES,
                f"{path}.path[{index}].kind",
                "address path kind must be nonempty",
            )
        _text(label_value, path=f"{path}.path[{index}].label")
    special = row["special"]
    if special is not None:
        _closed_text(
            special,
            allowed=_ADDRESS_SPECIALS,
            path=f"{path}.special",
            code=TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES,
        )
    ordinals = _list(row["ordinals"], path=f"{path}.ordinals")
    seen_indices: set[int] = set()
    for index, ordinal_value in enumerate(ordinals):
        ordinal = _list(ordinal_value, path=f"{path}.ordinals[{index}]")
        if len(ordinal) != 2:
            _fail(
                TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES,
                f"{path}.ordinals[{index}]",
                "ordinal must be an exact pair",
            )
        path_index_value, ordinal_number_value = ordinal
        path_index = _integer(
            path_index_value,
            path=f"{path}.ordinals[{index}].path_index",
        )
        _integer(
            ordinal_number_value,
            path=f"{path}.ordinals[{index}].ordinal",
            minimum=1,
        )
        if path_index >= len(address_path) or path_index in seen_indices:
            _fail(
                TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES,
                f"{path}.ordinals[{index}]",
                "address ordinal index must be unique and within path bounds",
            )
        seen_indices.add(path_index)
    root_value = row["root"]
    if root_value is not None:
        root = _text(root_value, path=f"{path}.root")
        if not root:
            _fail(
                TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES,
                f"{path}.root",
                "address root must be nonempty when present",
            )
    return row


def _compute_canonical_address_identity_token(
    address: dict[str, Primitive],
) -> str:
    """Recompute the producer's fixed structural-address token formula."""

    address_path = address["path"]
    special = address["special"]
    ordinals = address["ordinals"]
    root = address["root"]
    if not _is_exact_list(address_path) or not _is_exact_list(ordinals):
        raise _VerifierInvariantError("canonical address lost validated list species")
    rendered_parts: list[str] = []
    for part in address_path:
        if not _is_exact_list(part):
            raise _VerifierInvariantError("canonical address path part lost list species")
        kind, label = part
        if type(kind) is not str or type(label) is not str:
            raise _VerifierInvariantError("canonical address path part lost string species")
        rendered_parts.append(f"{kind}:{label}")
    rendered = "/".join(rendered_parts)
    if special is not None:
        if type(special) is not str:
            raise _VerifierInvariantError("canonical address facet lost string species")
        rendered += f"/{special}"
    if root is not None:
        if type(root) is not str:
            raise _VerifierInvariantError("canonical address root lost string species")
        rendered = f"@{root} {rendered}"
    if not ordinals:
        return rendered
    ordinal_parts: list[str] = []
    for ordinal in ordinals:
        if not _is_exact_list(ordinal):
            raise _VerifierInvariantError("canonical address ordinal lost list species")
        index, number = ordinal
        if type(index) is not int or type(number) is not int:
            raise _VerifierInvariantError("canonical address ordinal lost integer species")
        ordinal_parts.append(f"{index}={number}")
    return f"{rendered}[ordinals:{','.join(ordinal_parts)}]"


def _structural_address(value: Primitive, *, path: str) -> None:
    row = _mapping(
        value,
        path=path,
        fields=frozenset({"path", "special", "ordinals", "root", "identity_token"}),
    )
    address_projection: Primitive = {
        "path": row["path"],
        "special": row["special"],
        "ordinals": row["ordinals"],
        "root": row["root"],
    }
    address = _validate_frozen_address(address_projection, path=path)
    identity_token = _text(row["identity_token"], path=f"{path}.identity_token")
    if identity_token != _compute_canonical_address_identity_token(address):
        _fail(
            TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES,
            f"{path}.identity_token",
            "address identity token does not recompute from its structural fields",
        )


def _validate_contribution_intrinsic_version_invariants(
    *,
    row: dict[str, Primitive],
    path: str,
    transition_instant: str,
    resolved_target_path: list[Primitive],
    applicability: list[Primitive],
    address: dict[str, Primitive] | None,
) -> None:
    """§5.2 / §7.3 contribution candidate semantics beyond closed replay-origin grammar."""

    if row["enacted"] != "":
        _fail(
            TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
            f"{path}.enacted",
            "committed-contribution version requires empty enactment",
        )
    expires = _text(
        row["expires"],
        path=f"{path}.expires",
        code=TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
    )
    variant_kind = _closed_text(
        row["variant_kind"],
        allowed=_VERSION_VARIANT_KINDS,
        path=f"{path}.variant_kind",
        code=TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
    )
    if (expires == "") != (variant_kind == _CONTRIBUTION_INTRINSIC_VARIANT_KIND):
        _fail(
            TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
            f"{path}.variant_kind",
            "committed-contribution expiry and variant_kind must agree",
        )
    if row["source"] is not None:
        _fail(
            TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
            f"{path}.source",
            "committed-contribution version requires absent source",
        )
    if row["snapshot_ownership"] != _CONTRIBUTION_INTRINSIC_SNAPSHOT_OWNERSHIP:
        _fail(
            TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
            f"{path}.snapshot_ownership",
            "committed-contribution version requires complete_subtree ownership",
        )
    if applicability:
        _fail(
            TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
            f"{path}.applicability",
            "committed-contribution version requires empty applicability",
        )
    if row["effective"] != transition_instant:
        _fail(
            TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
            f"{path}.effective",
            "committed-contribution effective must equal origin transition_instant",
        )
    if address is not None and address["path"] != resolved_target_path:
        _fail(
            TimelineOutputVerificationDisagreementCode.PLACEMENT,
            f"{path}.replay_origin.resolved_target_path",
            "committed-contribution origin target must match the landed address",
        )


def _intrinsic_version(
    value: Primitive,
    *,
    path: str,
    address: dict[str, Primitive] | None = None,
    require_contribution_origin: bool = False,
) -> dict[str, Primitive]:
    row = _mapping(
        value,
        path=path,
        fields=frozenset(
            {
                "schema",
                "effective",
                "enacted",
                "expires",
                "variant_kind",
                "applicability",
                "content_root",
                "content",
                "source",
                "snapshot_ownership",
                "replay_origin",
            }
        ),
    )
    if row["schema"] != _INTRINSIC_VERSION_SCHEMA:
        _fail(
            TimelineOutputVerificationDisagreementCode.SCHEMA_PROFILE,
            f"{path}.schema",
            "intrinsic version schema is incorrect",
        )
    for name in ("effective", "enacted", "expires"):
        _text(row[name], path=f"{path}.{name}")
    _closed_text(
        row["variant_kind"],
        allowed=_VERSION_VARIANT_KINDS,
        path=f"{path}.variant_kind",
        code=TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
    )
    _closed_text(
        row["snapshot_ownership"],
        allowed=_SNAPSHOT_OWNERSHIP_VALUES,
        path=f"{path}.snapshot_ownership",
        code=TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
    )
    content_root = _content_digest(row["content_root"], path=f"{path}.content_root")
    reconstructed_content_root = _content_digest_from_detached(
        row["content"],
        path=f"{path}.content",
    )
    if content_root != reconstructed_content_root:
        _fail(
            TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH,
            f"{path}.content_root",
            "content root does not reconstruct from detached content",
        )
    applicability = _list(row["applicability"], path=f"{path}.applicability")
    for index, predicate_value in enumerate(applicability):
        predicate = _list(
            predicate_value,
            path=f"{path}.applicability[{index}]",
        )
        if len(predicate) != 2:
            _fail(
                TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES,
                f"{path}.applicability[{index}]",
                "applicability row must be an exact pair",
            )
        dimension_value, includes_value = predicate
        _applicability_row(
            dimension_value,
            includes_value,
            path=f"{path}.applicability[{index}]",
            dimension_code=TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
            species_code=(TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES),
            canonical_code=(TimelineOutputVerificationDisagreementCode.CANONICAL_ENCODING),
        )
    source = row["source"]
    if source is not None:
        source_row = _mapping(
            source,
            path=f"{path}.source",
            fields=frozenset(
                {
                    "statute_id",
                    "effective",
                    "source_anchor",
                    "authority_layer",
                    "legal_status",
                    "branch_id",
                    "scenario_id",
                }
            ),
        )
        for name in ("statute_id", "effective", "branch_id", "scenario_id"):
            _text(source_row[name], path=f"{path}.source.{name}")
        _closed_text(
            source_row["authority_layer"],
            allowed=_AUTHORITY_LAYERS,
            path=f"{path}.source.authority_layer",
            code=TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
        )
        _closed_text(
            source_row["legal_status"],
            allowed=_LEGAL_STATUSES,
            path=f"{path}.source.legal_status",
            code=TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
        )
        anchor_value = source_row["source_anchor"]
        if anchor_value is not None:
            anchor = _mapping(
                anchor_value,
                path=f"{path}.source.source_anchor",
                fields=frozenset({"source_artifact_id", "byte_offset", "byte_len", "quote_hash"}),
            )
            _text(
                anchor["source_artifact_id"],
                path=f"{path}.source.source_anchor.source_artifact_id",
            )
            _integer(
                anchor["byte_offset"],
                path=f"{path}.source.source_anchor.byte_offset",
            )
            _integer(
                anchor["byte_len"],
                path=f"{path}.source.source_anchor.byte_len",
                minimum=1,
            )
            _root(
                anchor["quote_hash"],
                path=f"{path}.source.source_anchor.quote_hash",
                code=TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES,
            )
    replay_value = row["replay_origin"]
    if not _is_exact_mapping(replay_value):
        _fail(
            TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES,
            f"{path}.replay_origin",
            "value must be an exact mapping",
        )
    replay_keys = frozenset(replay_value)
    has_kind = "kind" in replay_keys
    has_action = "action" in replay_keys
    if has_kind and has_action:
        _fail(
            TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES,
            f"{path}.replay_origin",
            "replay_origin mixes contribution kind with operation fields",
        )
    if has_kind:
        kind_value = replay_value["kind"]
        if kind_value != "committed_contribution":
            _fail(
                TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
                f"{path}.replay_origin.kind",
                "replay_origin kind is not a closed admitted origin species",
            )
        replay = _mapping(
            replay_value,
            path=f"{path}.replay_origin",
            fields=_CONTRIBUTION_REPLAY_ORIGIN_FIELDS,
        )
        codec = _text(
            replay["codec"],
            path=f"{path}.replay_origin.codec",
        )
        if codec != _CONTRIBUTION_WRITE_ORIGIN_CODEC:
            _fail(
                TimelineOutputVerificationDisagreementCode.SCHEMA_PROFILE,
                f"{path}.replay_origin.codec",
                "committed-contribution write-origin codec is incorrect",
            )
        compiled_occurrence_root = _root(
            replay["compiled_occurrence_root"],
            path=f"{path}.replay_origin.compiled_occurrence_root",
            code=TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES,
        )
        plan_value_root = _root(
            replay["plan_value_root"],
            path=f"{path}.replay_origin.plan_value_root",
            code=TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES,
        )
        plan_member_ref = _text(
            replay["plan_member_ref"],
            path=f"{path}.replay_origin.plan_member_ref",
        )
        checked_transition_outcome_root = _root(
            replay["checked_transition_outcome_root"],
            path=f"{path}.replay_origin.checked_transition_outcome_root",
            code=TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES,
        )
        affecting_work_id = _text(
            replay["affecting_work_id"],
            path=f"{path}.replay_origin.affecting_work_id",
        )
        affected_work_id = _text(
            replay["affected_work_id"],
            path=f"{path}.replay_origin.affected_work_id",
        )
        path_rows = _list(
            replay["resolved_target_path"],
            path=f"{path}.replay_origin.resolved_target_path",
        )
        if not path_rows:
            _fail(
                TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES,
                f"{path}.replay_origin.resolved_target_path",
                "resolved_target_path must be a non-empty exact path",
            )
        resolved_target_path: list[Primitive] = []
        for index, step_value in enumerate(path_rows):
            step = _list(
                step_value,
                path=f"{path}.replay_origin.resolved_target_path[{index}]",
            )
            if len(step) != 2:
                _fail(
                    TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES,
                    f"{path}.replay_origin.resolved_target_path[{index}]",
                    "resolved_target_path step must be an exact (kind, label) pair",
                )
            step_kind = _text(
                step[0],
                path=f"{path}.replay_origin.resolved_target_path[{index}][0]",
            )
            step_label = _text(
                step[1],
                path=f"{path}.replay_origin.resolved_target_path[{index}][1]",
            )
            resolved_target_path.append([step_kind, step_label])
        transition_instant = _text(
            replay["transition_instant"],
            path=f"{path}.replay_origin.transition_instant",
        )
        state_revision = _integer(
            replay["state_revision"],
            path=f"{path}.replay_origin.state_revision",
        )
        contribution_producer_root = _root(
            replay["contribution_producer_root"],
            path=f"{path}.replay_origin.contribution_producer_root",
            code=TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES,
        )
        origin_root = _root(
            replay["origin_root"],
            path=f"{path}.replay_origin.origin_root",
            code=TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES,
        )
        expected_origin_root = _identity_hash(
            {
                "codec": _CONTRIBUTION_WRITE_ORIGIN_CODEC,
                "kind": "committed_contribution",
                "compiled_occurrence_root": compiled_occurrence_root,
                "plan_value_root": plan_value_root,
                "plan_member_ref": plan_member_ref,
                "checked_transition_outcome_root": (checked_transition_outcome_root),
                "affecting_work_id": affecting_work_id,
                "affected_work_id": affected_work_id,
                "resolved_target_path": resolved_target_path,
                "transition_instant": transition_instant,
                "state_revision": state_revision,
                "contribution_producer_root": contribution_producer_root,
            }
        )
        if origin_root != expected_origin_root:
            _fail(
                TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
                f"{path}.replay_origin.origin_root",
                "committed-contribution origin_root does not independently recompute",
            )
        _validate_contribution_intrinsic_version_invariants(
            row=row,
            path=path,
            transition_instant=transition_instant,
            resolved_target_path=resolved_target_path,
            applicability=applicability,
            address=address,
        )
        return row
    if require_contribution_origin:
        _fail(
            TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
            f"{path}.replay_origin",
            "committed-contribution version requires tagged replay origin",
        )
    replay = _mapping(
        replay_value,
        path=f"{path}.replay_origin",
        fields=_OPERATION_REPLAY_ORIGIN_FIELDS,
    )
    action = replay["action"]
    if action is not None:
        _closed_text(
            action,
            allowed=_REPLAY_ACTIONS,
            path=f"{path}.replay_origin.action",
            code=TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
        )
    if replay["resolved_effective"] is not None:
        _text(
            replay["resolved_effective"],
            path=f"{path}.replay_origin.resolved_effective",
        )
    for name in ("original_target", "landed_target", "declared_destination"):
        if replay[name] is not None:
            _structural_address(
                replay[name],
                path=f"{path}.replay_origin.{name}",
            )
    return row


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _ProducerFact:
    variant: str
    producer_root: str
    input_occurrence_root: str | None
    terminal_receipt_root: str | None
    occurrence_coordinate: int | None
    seed_kind: str | None
    primary_fact_root: str
    secondary_fact_root: str | None
    tertiary_fact_root: str | None


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _DeclaredPopulationFact:
    producers: tuple[_ProducerFact, ...]
    partition_counts: tuple[int, int, int, int, int]
    population_root: str


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _ProducedFact:
    producer_root: str
    output_role: str
    output_subject_root: str
    output_occurrence_id: str
    address_preimage: bytes
    initial_version_commitment: str
    final_version_commitment: str
    enrichment_chain_root: str | None
    row_identity: str
    row_root: str


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _PlacementFact:
    address_preimage: bytes
    coordinate: int
    output_occurrence_id: str
    final_version_commitment: str


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _EnrichmentFact:
    enrichment_join_root: str
    temporal_event_producer_root: str
    creator_producer_root: str
    address_preimage: bytes
    before_version_root: str
    after_version_root: str


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _CoordinateFact:
    address_preimage: bytes
    output_occurrence_id: str
    version_commitment: str
    before_coordinate: int | None
    after_coordinate: int | None


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _SnapshotOutputFact:
    output_occurrence_id: str
    version_commitment: str
    output_role: str


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _TransformationFact:
    variant: str
    planning_input_root: str | None
    address_preimage: bytes
    predecessor_output_occurrence_id: str | None
    predecessor_version_commitment: str | None
    successor_output_occurrence_id: str | None
    successor_version_commitment: str | None
    creator_producer_root: str | None
    temporal_event_producer_root: str | None
    additional_outputs: tuple[_SnapshotOutputFact, ...]
    before_sequence: tuple[tuple[str, str], ...]
    after_sequence: tuple[tuple[str, str], ...]


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _WriterReceiptFact:
    transformation: _TransformationFact
    primitive_preimage: bytes
    coordinate_receipts: tuple[_CoordinateFact, ...]


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _SnapshotFact:
    address_preimage: bytes
    outputs: tuple[_SnapshotOutputFact, ...]


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _TemporalOperationSelectorFact:
    source_statute: str
    operation_id: str
    supersedes_group_id: str


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _TemporalEventFact:
    event_id: str
    target_statute: str
    occurrence_root: str
    projection_preimage: bytes
    source_preimage: bytes | None
    binding_mode: str
    group_id: str | None
    selector: _TemporalOperationSelectorFact | None


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _SourceFact:
    statute_id: str
    effective: str
    source_artifact_id: str
    source_span: tuple[int, int] | None
    source_quote_hash: str
    authority_layer: str
    legal_status: str
    branch_id: str
    scenario_id: str
    primitive_preimage: bytes


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _DerivedSelectedOperationIdentity:
    effect_id: str
    occurrence_id: str | None
    producer_occurrence_preimage: bytes
    residual_codes: tuple[str, ...]
    source_unit_id: str
    source_artifact_id: str
    source_span: tuple[int, int] | None
    source_quote_hash: str
    effective: str
    atomic_group_id: str
    derivation_parent_root: str | None
    effect_body: bytes | None


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _StandalonePlanningInputFact:
    planning_input_root: str
    event_id: str
    event_producer_root: str
    event_occurrence_coordinate: int
    target_statute: str
    temporal_event_population_root: str
    variant: str


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _StandaloneRequestFact:
    planning_input_root: str
    event_id: str
    event_producer_root: str
    target_statute: str
    snapshots: tuple[_SnapshotFact, ...]


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _AddressOutcomeFact:
    variant: str
    address_preimage: bytes
    write_count: int | None
    reason: str | None


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _StandaloneWriteFact:
    variant: str
    address_preimage: bytes
    planning_input_root: str
    output_role: str
    successor_version_commitment: str
    predecessor_output_occurrence_id: str | None
    predecessor_version_commitment: str | None


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _CandidateStateFact:
    source_statute: str
    operation_sequence: int
    effective: str
    enacted: str
    variant_kind: str
    state_commitment: str


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _ProductionJoinVerification:
    producer_terminal_count: int
    zero_output_producer_terminal_count: int
    enrichments: tuple[_EnrichmentFact, ...]


def _input_occurrence(
    value: Primitive,
    *,
    path: str,
    expected_kind: str,
    code: TimelineOutputVerificationDisagreementCode = (TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION),
) -> tuple[str, int]:
    row = _mapping(
        value,
        path=path,
        fields=frozenset(
            {
                "input_account_root",
                "population_kind",
                "occurrence_coordinate",
                "replay_authorized",
            }
        ),
        code=code,
    )
    input_root = _root(
        row["input_account_root"],
        path=f"{path}.input_account_root",
        code=code,
    )
    if row["population_kind"] != expected_kind:
        _fail(
            code,
            f"{path}.population_kind",
            "input occurrence population kind is incorrect",
        )
    coordinate = _integer(
        row["occurrence_coordinate"],
        path=f"{path}.occurrence_coordinate",
        code=code,
    )
    if type(row["replay_authorized"]) is not bool or row["replay_authorized"]:
        _fail(
            code,
            f"{path}.replay_authorized",
            "input occurrence replay authorization must be exact false",
        )
    return input_root, coordinate


def _producer_fact(
    value: Primitive,
    *,
    partition: str,
    path: str,
) -> _ProducerFact:
    row = _mapping(
        value,
        path=path,
        code=TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
    )
    if "variant" not in row or row["variant"] != partition:
        _fail(
            TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
            f"{path}.variant",
            "producer variant does not match its declared partition",
        )
    producer_root = _root(
        row["producer_root"] if "producer_root" in row else None,
        path=f"{path}.producer_root",
        code=TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
    )
    input_root: str | None = None
    coordinate: int | None = None
    terminal_root: str | None = None
    seed_kind: str | None = None
    secondary: str | None = None
    tertiary: str | None = None
    if partition == "base":
        expected_fields = frozenset(
            {
                "variant",
                "producer_root",
                "input_occurrence",
                "base_occurrence_root",
                "terminal_receipt_root",
                "seed_kind",
            }
        )
        if frozenset(row) != expected_fields:
            _fail(
                TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
                path,
                "base producer fields are not exact",
            )
        input_root, coordinate = _input_occurrence(
            row["input_occurrence"],
            path=f"{path}.input_occurrence",
            expected_kind="operation_row",
        )
        primary = _root(
            row["base_occurrence_root"],
            path=f"{path}.base_occurrence_root",
            code=TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
        )
        terminal_root = _root(
            row["terminal_receipt_root"],
            path=f"{path}.terminal_receipt_root",
            code=TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
        )
        seed_kind = _text(
            row["seed_kind"],
            path=f"{path}.seed_kind",
            code=TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
        )
        if seed_kind not in {"structural", "title_or_facet"}:
            _fail(
                TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
                f"{path}.seed_kind",
                "base producer seed kind is not closed",
            )
        expected_root = _identity_hash(
            {
                "schema": _BASE_PRODUCER_SCHEMA,
                "base_occurrence_root": primary,
                "terminal_receipt_root": terminal_root,
                "seed_kind": seed_kind,
            }
        )
    elif partition == "operation":
        expected_fields = frozenset(
            {
                "variant",
                "producer_root",
                "input_occurrence",
                "operation_occurrence_root",
                "execution_terminal_receipt_root",
                "candidate_occurrence_root",
            }
        )
        if frozenset(row) != expected_fields:
            _fail(
                TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
                path,
                "operation producer fields are not exact",
            )
        input_root, coordinate = _input_occurrence(
            row["input_occurrence"],
            path=f"{path}.input_occurrence",
            expected_kind="operation_row",
        )
        primary = _root(
            row["operation_occurrence_root"],
            path=f"{path}.operation_occurrence_root",
            code=TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
        )
        terminal_root = _root(
            row["execution_terminal_receipt_root"],
            path=f"{path}.execution_terminal_receipt_root",
            code=TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
        )
        secondary = _root(
            row["candidate_occurrence_root"],
            path=f"{path}.candidate_occurrence_root",
            code=TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
        )
        expected_root = _identity_hash(
            {
                "schema": _OPERATION_PRODUCER_SCHEMA,
                "operation_occurrence_root": primary,
                "execution_terminal_receipt_root": terminal_root,
                "candidate_occurrence_root": secondary,
            }
        )
    elif partition == "temporal_event":
        expected_fields = frozenset(
            {
                "variant",
                "producer_root",
                "input_occurrence",
                "event_occurrence_root",
            }
        )
        if frozenset(row) != expected_fields:
            _fail(
                TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
                path,
                "temporal-event producer fields are not exact",
            )
        input_root, coordinate = _input_occurrence(
            row["input_occurrence"],
            path=f"{path}.input_occurrence",
            expected_kind="temporal_event",
        )
        primary = _root(
            row["event_occurrence_root"],
            path=f"{path}.event_occurrence_root",
            code=TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
        )
        terminal_root = primary
        expected_root = _identity_hash({"schema": _EVENT_PRODUCER_SCHEMA, "event_occurrence_root": primary})
    elif partition == "migration":
        expected_fields = frozenset({"variant", "producer_root", "migration_occurrence_root"})
        if frozenset(row) != expected_fields:
            _fail(
                TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
                path,
                "migration producer fields are not exact",
            )
        primary = _root(
            row["migration_occurrence_root"],
            path=f"{path}.migration_occurrence_root",
            code=TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
        )
        expected_root = _identity_hash(
            {
                "schema": _MIGRATION_PRODUCER_SCHEMA,
                "migration_occurrence_root": primary,
            }
        )
    else:
        expected_fields = frozenset({"variant", "producer_root", "contribution_occurrence_root"})
        if frozenset(row) != expected_fields:
            _fail(
                TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
                path,
                "committed-contribution producer fields are not exact",
            )
        primary = _root(
            row["contribution_occurrence_root"],
            path=f"{path}.contribution_occurrence_root",
            code=TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
        )
        terminal_root = primary
        expected_root = _identity_hash(
            {
                "schema": _CONTRIBUTION_PRODUCER_SCHEMA,
                "contribution_occurrence_root": primary,
            }
        )
    if producer_root != expected_root:
        _fail(
            TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
            f"{path}.producer_root",
            "producer root does not independently recompute",
        )
    return _ProducerFact(
        variant=partition,
        producer_root=producer_root,
        input_occurrence_root=input_root,
        terminal_receipt_root=terminal_root,
        occurrence_coordinate=coordinate,
        seed_kind=seed_kind,
        primary_fact_root=primary,
        secondary_fact_root=secondary,
        tertiary_fact_root=tertiary,
    )


def _declared_population(
    value: Primitive,
) -> _DeclaredPopulationFact:
    row = _mapping(
        value,
        path="account.declared_population",
        fields=frozenset({"schema", "population_root", "partitions"}),
        code=TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
    )
    if row["schema"] != _DECLARED_SCHEMA:
        _fail(
            TimelineOutputVerificationDisagreementCode.SCHEMA_PROFILE,
            "account.declared_population.schema",
            "declared-population schema is incorrect",
        )
    partitions = _mapping(
        row["partitions"],
        path="account.declared_population.partitions",
        fields=frozenset(_PARTITIONS),
        code=TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
    )
    facts: list[_ProducerFact] = []
    counts: list[int] = []
    roots_by_partition: dict[str, list[str]] = {}
    operation_coordinates: set[int] = set()
    event_refs: set[bytes] = set()
    for partition in _PARTITIONS:
        members = _list(
            partitions[partition],
            path=f"account.declared_population.partitions.{partition}",
            code=TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
        )
        _require_sorted(
            members,
            path=f"account.declared_population.partitions.{partition}",
        )
        if partition == "migration" and members:
            _fail(
                TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
                f"account.declared_population.partitions.{partition}",
                "ordinary v12 profile is refusal-only for declared migration producers",
            )
        partition_roots: list[str] = []
        for index, member in enumerate(members):
            fact = _producer_fact(
                member,
                partition=partition,
                path=(f"account.declared_population.partitions.{partition}[{index}]"),
            )
            facts.append(fact)
            partition_roots.append(fact.producer_root)
            if partition == "operation":
                coordinate = fact.occurrence_coordinate
                if coordinate is None:
                    raise _VerifierInvariantError("operation producer fact lacks its checked occurrence coordinate")
                if coordinate in operation_coordinates:
                    _fail(
                        TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
                        "account.declared_population.partitions.operation",
                        "operation occurrence coordinates must be unique",
                    )
                operation_coordinates.add(coordinate)
            if partition == "temporal_event":
                member_key = _canonical_bytes(member)
                if member_key in event_refs:
                    _fail(
                        TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
                        "account.declared_population.partitions.temporal_event",
                        "temporal-event occurrence refs must be unique",
                    )
                event_refs.add(member_key)
        roots_by_partition[partition] = partition_roots
        counts.append(len(members))
    all_roots = [fact.producer_root for fact in facts]
    if len(all_roots) != len(set(all_roots)):
        _fail(
            TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
            "account.declared_population.partitions",
            "producer roots must be globally unique",
        )
    expected_population_root = _identity_hash(
        {
            "schema": _DECLARED_POPULATION_ROOT_SCHEMA,
            "base": sorted(roots_by_partition["base"]),
            "operation": sorted(roots_by_partition["operation"]),
            "temporal_event": sorted(roots_by_partition["temporal_event"]),
            "migration": sorted(roots_by_partition["migration"]),
            "committed_contribution": sorted(roots_by_partition["committed_contribution"]),
        }
    )
    if row["population_root"] != expected_population_root:
        _fail(
            TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
            "account.declared_population.population_root",
            "declared population root does not independently recompute",
        )
    base_count, operation_count, event_count, migration_count, contribution_count = counts
    population_root = _root(
        row["population_root"],
        path="account.declared_population.population_root",
        code=TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
    )
    return _DeclaredPopulationFact(
        producers=tuple(facts),
        partition_counts=(
            base_count,
            operation_count,
            event_count,
            migration_count,
            contribution_count,
        ),
        population_root=population_root,
    )


_ROLE_SUBJECT_VARIANT = {
    "base_structural_seed": "TimelineBaseStructuralSeedOutputSubject",
    "base_title_or_facet_seed": "TimelineBaseTitleOrFacetSeedOutputSubject",
    "operation_primary": "TimelineOperationPrimaryOutputSubject",
    "payload_descendant": "TimelinePayloadDescendantOutputSubject",
    "renumber_source": "TimelineRenumberSourceOutputSubject",
    "renumber_destination": "TimelineRenumberDestinationOutputSubject",
    "ancestor_derived_descendant": ("TimelineAncestorDerivedDescendantOutputSubject"),
    "temporal_event_output": "TimelineTemporalEventOutputSubject",
    "committed_contribution_primary": ("TimelineCommittedContributionPrimaryOutputSubject"),
}


def _subject_intrinsic_facts(
    producer: _ProducerFact,
    *,
    output_role: str,
    path: str,
    candidate_version_root: str | None = None,
) -> dict[str, Primitive]:
    if output_role == "base_structural_seed":
        if producer.variant != "base" or producer.seed_kind != "structural":
            _fail(
                TimelineOutputVerificationDisagreementCode.OUTPUT_SUBJECT,
                path,
                "base structural role does not match its producer",
            )
        return {
            "base_occurrence_root": producer.primary_fact_root,
            "terminal_receipt_root": producer.terminal_receipt_root,
            "seed_kind": "structural",
        }
    if output_role == "base_title_or_facet_seed":
        if producer.variant != "base" or producer.seed_kind != "title_or_facet":
            _fail(
                TimelineOutputVerificationDisagreementCode.OUTPUT_SUBJECT,
                path,
                "base title/facet role does not match its producer",
            )
        return {
            "base_occurrence_root": producer.primary_fact_root,
            "terminal_receipt_root": producer.terminal_receipt_root,
            "seed_kind": "title_or_facet",
        }
    if output_role == "temporal_event_output":
        if producer.variant != "temporal_event":
            _fail(
                TimelineOutputVerificationDisagreementCode.OUTPUT_SUBJECT,
                path,
                "temporal-event role does not match its producer",
            )
        return {"event_occurrence_root": producer.primary_fact_root}
    if output_role == "committed_contribution_primary":
        if producer.variant != "committed_contribution":
            _fail(
                TimelineOutputVerificationDisagreementCode.OUTPUT_SUBJECT,
                path,
                "committed-contribution role does not match its producer",
            )
        if candidate_version_root is None:
            _fail(
                TimelineOutputVerificationDisagreementCode.OUTPUT_SUBJECT,
                path,
                "committed-contribution role requires candidate_version_root",
            )
        return {
            "contribution_occurrence_root": producer.primary_fact_root,
            "candidate_version_root": candidate_version_root,
        }
    if producer.variant != "operation":
        _fail(
            TimelineOutputVerificationDisagreementCode.OUTPUT_SUBJECT,
            path,
            "operation role does not match its producer",
        )
    return {
        "operation_occurrence_root": producer.primary_fact_root,
        "execution_terminal_receipt_root": producer.terminal_receipt_root,
        "candidate_occurrence_root": producer.secondary_fact_root,
    }


def _producer_canonical_body(
    producer: _ProducerFact,
) -> dict[str, Primitive]:
    if producer.variant == "base":
        return {
            "kind": "base",
            "base_occurrence_root": producer.primary_fact_root,
            "terminal_receipt_root": producer.terminal_receipt_root,
            "seed_kind": producer.seed_kind,
        }
    if producer.variant == "operation":
        return {
            "kind": "operation",
            "operation_occurrence_root": producer.primary_fact_root,
            "execution_terminal_receipt_root": producer.terminal_receipt_root,
            "candidate_occurrence_root": producer.secondary_fact_root,
        }
    if producer.variant == "temporal_event":
        return {
            "kind": "temporal_event",
            "event_occurrence_root": producer.primary_fact_root,
        }
    if producer.variant == "committed_contribution":
        return {
            "kind": "committed_contribution",
            "contribution_occurrence_root": producer.primary_fact_root,
        }
    _fail(
        TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
        "account.produced_outputs.rows.producer_root",
        "produced row must name a writable producer",
    )


def _produced_outputs(
    value: Primitive,
    *,
    producers: tuple[_ProducerFact, ...],
) -> tuple[tuple[_ProducedFact, ...], list[Primitive]]:
    row = _mapping(
        value,
        path="account.produced_outputs",
        fields=frozenset({"schema", "population_root", "rows", "output_occurrence_terminals"}),
        code=TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
    )
    if row["schema"] != _PRODUCED_SCHEMA:
        _fail(
            TimelineOutputVerificationDisagreementCode.SCHEMA_PROFILE,
            "account.produced_outputs.schema",
            "produced-output schema is incorrect",
        )
    rows = _list(
        row["rows"],
        path="account.produced_outputs.rows",
        code=TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
    )
    _require_sorted(rows, path="account.produced_outputs.rows")
    producer_by_root = {producer.producer_root: producer for producer in producers}
    facts: list[_ProducedFact] = []
    occurrence_ids: set[str] = set()
    row_identities: set[str] = set()
    row_roots: list[str] = []
    for index, row_value in enumerate(rows):
        path = f"account.produced_outputs.rows[{index}]"
        produced = _mapping(
            row_value,
            path=path,
            fields=frozenset(
                {
                    "row_identity",
                    "row_root",
                    "producer_root",
                    "output_role",
                    "output_subject",
                    "output_occurrence_id",
                    "address",
                    "initial_version_commitment",
                    "final_version",
                    "final_version_commitment",
                    "enrichment_chain_root",
                }
            ),
            code=TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
        )
        producer_root = _root(
            produced["producer_root"],
            path=f"{path}.producer_root",
            code=TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
        )
        if producer_root not in producer_by_root:
            _fail(
                TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
                f"{path}.producer_root",
                "produced row names an undeclared producer",
            )
        producer = producer_by_root[producer_root]
        output_role = _text(
            produced["output_role"],
            path=f"{path}.output_role",
            code=TimelineOutputVerificationDisagreementCode.OUTPUT_SUBJECT,
        )
        if output_role not in _ROLE_SUBJECT_VARIANT:
            _fail(
                TimelineOutputVerificationDisagreementCode.OUTPUT_SUBJECT,
                f"{path}.output_role",
                "output role is not in the closed role family",
            )
        address = _validate_frozen_address(produced["address"], path=f"{path}.address")
        subject = _mapping(
            produced["output_subject"],
            path=f"{path}.output_subject",
            fields=frozenset({"variant", "identity_root"}),
            code=TimelineOutputVerificationDisagreementCode.OUTPUT_SUBJECT,
        )
        if subject["variant"] != _ROLE_SUBJECT_VARIANT[output_role]:
            _fail(
                TimelineOutputVerificationDisagreementCode.OUTPUT_SUBJECT,
                f"{path}.output_subject.variant",
                "output-subject variant does not match the output role",
            )
        initial_commitment = _root(
            produced["initial_version_commitment"],
            path=f"{path}.initial_version_commitment",
            code=TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
        )
        final_commitment = _root(
            produced["final_version_commitment"],
            path=f"{path}.final_version_commitment",
            code=TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
        )
        candidate_version_root: str | None = None
        if output_role == "committed_contribution_primary":
            candidate_version_root = final_commitment
        intrinsic_facts = _subject_intrinsic_facts(
            producer,
            output_role=output_role,
            path=f"{path}.output_subject",
            candidate_version_root=candidate_version_root,
        )
        if (
            output_role == "committed_contribution_primary"
            and intrinsic_facts["candidate_version_root"] != final_commitment
        ):
            _fail(
                TimelineOutputVerificationDisagreementCode.OUTPUT_SUBJECT,
                f"{path}.output_subject",
                "committed-contribution candidate_version_root does not match final_version_commitment",
            )
        expected_subject_root = _identity_hash(
            {
                "schema": _OUTPUT_SUBJECT_SCHEMA,
                "output_role": output_role,
                "address": address,
                "intrinsic_facts": intrinsic_facts,
            }
        )
        subject_root = _root(
            subject["identity_root"],
            path=f"{path}.output_subject.identity_root",
            code=TimelineOutputVerificationDisagreementCode.OUTPUT_SUBJECT,
        )
        if subject_root != expected_subject_root:
            _fail(
                TimelineOutputVerificationDisagreementCode.OUTPUT_SUBJECT,
                f"{path}.output_subject.identity_root",
                "output-subject root does not independently recompute",
            )
        final_version = _intrinsic_version(
            produced["final_version"],
            path=f"{path}.final_version",
            address=address,
            require_contribution_origin=(output_role == "committed_contribution_primary"),
        )
        if _identity_hash(final_version) != final_commitment:
            _fail(
                TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
                f"{path}.final_version_commitment",
                "final version commitment does not reconstruct from its preimage",
            )
        enrichment_root = _optional_root(
            produced["enrichment_chain_root"],
            path=f"{path}.enrichment_chain_root",
            code=TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
        )
        if enrichment_root is None and initial_commitment != final_commitment:
            _fail(
                TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
                f"{path}.final_version_commitment",
                "unenriched row changed its final version commitment",
            )
        expected_output_id = _identity_hash(
            {
                "schema": _OUTPUT_KEY_SCHEMA,
                "producer_root": producer_root,
                "output_role": output_role,
                "output_subject_identity_root": subject_root,
                "address": address,
                "final_version_root": final_commitment,
            }
        )
        output_id = _root(
            produced["output_occurrence_id"],
            path=f"{path}.output_occurrence_id",
            code=TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
        )
        if output_id != expected_output_id:
            _fail(
                TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
                f"{path}.output_occurrence_id",
                "output key does not independently recompute",
            )
        expected_row_identity = _identity_hash({"schema": _ROW_IDENTITY_SCHEMA, "output_key_root": output_id})
        row_identity = _root(
            produced["row_identity"],
            path=f"{path}.row_identity",
            code=TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
        )
        row_root = _root(
            produced["row_root"],
            path=f"{path}.row_root",
            code=TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
        )
        if row_identity != expected_row_identity:
            _fail(
                TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
                f"{path}.row_identity",
                "produced row identity does not independently recompute",
            )
        expected_row_root = _identity_hash(
            {
                "schema": _ROW_SCHEMA,
                "row_identity": row_identity,
                "output_key_root": output_id,
                "producer": _producer_canonical_body(producer),
                "output_role": output_role,
                "output_subject_identity_root": subject_root,
                "address": address,
                "initial_version_root": initial_commitment,
                "final_version": final_version,
                "enrichment_chain_root": enrichment_root,
            }
        )
        if row_root != expected_row_root:
            _fail(
                TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
                f"{path}.row_root",
                "produced row root does not independently recompute",
            )
        if output_id in occurrence_ids or row_identity in row_identities:
            _fail(
                TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
                path,
                "produced occurrence and row identities must be unique",
            )
        occurrence_ids.add(output_id)
        row_identities.add(row_identity)
        row_roots.append(row_root)
        facts.append(
            _ProducedFact(
                producer_root=producer_root,
                output_role=output_role,
                output_subject_root=subject_root,
                output_occurrence_id=output_id,
                address_preimage=_canonical_bytes(address),
                initial_version_commitment=initial_commitment,
                final_version_commitment=final_commitment,
                enrichment_chain_root=enrichment_root,
                row_identity=row_identity,
                row_root=row_root,
            )
        )
    expected_population_root = _identity_hash({"schema": _PRODUCED_POPULATION_SCHEMA, "row_roots": sorted(row_roots)})
    if row["population_root"] != expected_population_root:
        _fail(
            TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
            "account.produced_outputs.population_root",
            "produced population root does not independently recompute",
        )
    terminals = _list(
        row["output_occurrence_terminals"],
        path="account.produced_outputs.output_occurrence_terminals",
        code=TimelineOutputVerificationDisagreementCode.TERMINAL_DISPOSITION,
    )
    return tuple(facts), terminals


def _validate_enrichment_chains(
    *,
    produced: tuple[_ProducedFact, ...],
    enrichments: tuple[_EnrichmentFact, ...],
) -> None:
    enrichments_by_root = {enrichment.enrichment_join_root: enrichment for enrichment in enrichments}
    enrichments_by_owner: dict[tuple[str, bytes], list[_EnrichmentFact]] = {}
    for enrichment in enrichments:
        owner = (
            enrichment.creator_producer_root,
            enrichment.address_preimage,
        )
        if owner not in enrichments_by_owner:
            enrichments_by_owner[owner] = []
        enrichments_by_owner[owner].append(enrichment)
    produced_by_owner: dict[tuple[str, bytes], list[_ProducedFact]] = {}
    for produced_row in produced:
        owner = (produced_row.producer_root, produced_row.address_preimage)
        if owner not in produced_by_owner:
            produced_by_owner[owner] = []
        produced_by_owner[owner].append(produced_row)
    for owner in enrichments_by_owner:
        owner_rows = produced_by_owner[owner] if owner in produced_by_owner else []
        if len(owner_rows) != 1:
            _fail(
                TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
                "account.production_joins.enrichment_joins",
                "each enrichment owner/address must join one produced row",
            )

    consumed_roots: set[str] = set()
    terminal_roots: set[str] = set()
    for produced_row in produced:
        owner = (produced_row.producer_root, produced_row.address_preimage)
        owner_edges = enrichments_by_owner[owner] if owner in enrichments_by_owner else []
        terminal_root = produced_row.enrichment_chain_root
        if not owner_edges:
            if terminal_root is not None:
                _fail(
                    TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
                    "account.produced_outputs.rows.enrichment_chain_root",
                    "produced row names an absent enrichment chain",
                )
            continue
        if terminal_root is None:
            _fail(
                TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
                "account.produced_outputs.rows.enrichment_chain_root",
                "produced row omits its retained enrichment chain",
            )
        if terminal_root in terminal_roots:
            _fail(
                TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
                "account.produced_outputs.rows.enrichment_chain_root",
                "produced rows must not share a terminal enrichment edge",
            )
        terminal_roots.add(terminal_root)
        current_root = terminal_root
        expected_after = produced_row.final_version_commitment
        while True:
            if current_root in consumed_roots:
                _fail(
                    TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
                    "account.production_joins.enrichment_joins",
                    "enrichment chains contain a cycle or shared edge",
                )
            if current_root not in enrichments_by_root:
                _fail(
                    TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
                    "account.produced_outputs.rows.enrichment_chain_root",
                    "terminal enrichment edge is absent",
                )
            current = enrichments_by_root[current_root]
            if (
                current.creator_producer_root != produced_row.producer_root
                or current.address_preimage != produced_row.address_preimage
                or current.after_version_root != expected_after
            ):
                _fail(
                    TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
                    "account.production_joins.enrichment_joins",
                    "enrichment edge does not join its creator, address, or successor",
                )
            consumed_roots.add(current_root)
            predecessors = [
                candidate for candidate in owner_edges if candidate.after_version_root == current.before_version_root
            ]
            if len(predecessors) > 1:
                _fail(
                    TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
                    "account.production_joins.enrichment_joins",
                    "enrichment edge has ambiguous predecessors",
                )
            if not predecessors:
                if current.before_version_root != produced_row.initial_version_commitment:
                    _fail(
                        TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
                        "account.production_joins.enrichment_joins",
                        "enrichment chain skips the produced row initial commitment",
                    )
                break
            predecessor = predecessors[0]
            if predecessor.enrichment_join_root in consumed_roots:
                _fail(
                    TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
                    "account.production_joins.enrichment_joins",
                    "enrichment chains contain a cycle or shared edge",
                )
            current_root = predecessor.enrichment_join_root
            expected_after = current.before_version_root
    if len(consumed_roots) != len(enrichments):
        _fail(
            TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
            "account.production_joins.enrichment_joins",
            "every enrichment edge must belong to exactly one complete chain",
        )


def _production_joins(
    value: Primitive,
    *,
    producers: tuple[_ProducerFact, ...],
    produced: tuple[_ProducedFact, ...],
) -> _ProductionJoinVerification:
    row = _mapping(
        value,
        path="account.production_joins",
        fields=frozenset(
            {
                "schema",
                "population_root",
                "joins",
                "enrichment_population_root",
                "enrichment_joins",
            }
        ),
        code=TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
    )
    if row["schema"] != _PRODUCTION_JOIN_SCHEMA + ".frozen_account.v1":
        _fail(
            TimelineOutputVerificationDisagreementCode.SCHEMA_PROFILE,
            "account.production_joins.schema",
            "production-join account schema is incorrect",
        )
    joins = _list(
        row["joins"],
        path="account.production_joins.joins",
        code=TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
    )
    enrichment_rows = _list(
        row["enrichment_joins"],
        path="account.production_joins.enrichment_joins",
        code=TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
    )
    _require_sorted(joins, path="account.production_joins.joins")
    _require_sorted(enrichment_rows, path="account.production_joins.enrichment_joins")
    writable = {producer.producer_root: producer for producer in producers if producer.variant in _WRITABLE_PARTITIONS}
    produced_by_producer: dict[str, list[tuple[str, str]]] = {producer_root: [] for producer_root in writable}
    for produced_row in produced:
        if produced_row.producer_root not in produced_by_producer:
            _fail(
                TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
                "account.produced_outputs.rows",
                "produced row has no writable producer terminal",
            )
        produced_by_producer[produced_row.producer_root].append((produced_row.row_identity, produced_row.row_root))
    enrichment_roots: list[str] = []
    enrichment_by_event: dict[str, list[str]] = {}
    enrichment_facts: list[_EnrichmentFact] = []
    for index, enrichment_value in enumerate(enrichment_rows):
        path = f"account.production_joins.enrichment_joins[{index}]"
        enrichment = _mapping(
            enrichment_value,
            path=path,
            fields=frozenset(
                {
                    "temporal_event_producer_root",
                    "creator_producer_root",
                    "address",
                    "before_version_root",
                    "after_version_root",
                    "changed_fields",
                    "enrichment_join_root",
                }
            ),
            code=TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
        )
        event_root = _root(
            enrichment["temporal_event_producer_root"],
            path=f"{path}.temporal_event_producer_root",
            code=TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
        )
        creator_root = _root(
            enrichment["creator_producer_root"],
            path=f"{path}.creator_producer_root",
            code=TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
        )
        before_root = _root(
            enrichment["before_version_root"],
            path=f"{path}.before_version_root",
            code=TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
        )
        after_root = _root(
            enrichment["after_version_root"],
            path=f"{path}.after_version_root",
            code=TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
        )
        if before_root == after_root:
            _fail(
                TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
                path,
                "enrichment edge must change the version commitment",
            )
        if (
            event_root not in writable
            or writable[event_root].variant != "temporal_event"
            or creator_root not in writable
        ):
            _fail(
                TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
                path,
                "enrichment producers are not exact declared writable members",
            )
        address = _validate_frozen_address(enrichment["address"], path=f"{path}.address")
        address_preimage = _canonical_bytes(address)
        changed = _list(
            enrichment["changed_fields"],
            path=f"{path}.changed_fields",
            code=TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
        )
        changed_text = tuple(
            _text(
                item,
                path=f"{path}.changed_fields[{changed_index}]",
                code=TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
            )
            for changed_index, item in enumerate(changed)
        )
        expected_changed = tuple(name for name in ("expires", "variant_kind") if name in changed_text)
        if not changed_text or changed_text != expected_changed:
            _fail(
                TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
                f"{path}.changed_fields",
                "enrichment fields must be a nonempty canonical subset",
            )
        expected_join_root = _identity_hash(
            {
                "schema": _ENRICHMENT_JOIN_SCHEMA,
                "temporal_event_producer_root": event_root,
                "creator_producer_root": creator_root,
                "address": address,
                "before_version_root": before_root,
                "after_version_root": after_root,
                "changed_fields": list(changed_text),
            }
        )
        join_root = _root(
            enrichment["enrichment_join_root"],
            path=f"{path}.enrichment_join_root",
            code=TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
        )
        if join_root != expected_join_root or join_root in enrichment_roots:
            _fail(
                TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
                f"{path}.enrichment_join_root",
                "enrichment join root is duplicate or does not recompute",
            )
        enrichment_roots.append(join_root)
        enrichment_facts.append(
            _EnrichmentFact(
                enrichment_join_root=join_root,
                temporal_event_producer_root=event_root,
                creator_producer_root=creator_root,
                address_preimage=address_preimage,
                before_version_root=before_root,
                after_version_root=after_root,
            )
        )
        if event_root not in enrichment_by_event:
            enrichment_by_event[event_root] = []
        enrichment_by_event[event_root].append(join_root)
    expected_enrichment_population = _identity_hash(
        {
            "schema": _ENRICHMENT_JOIN_SCHEMA + ".population",
            "join_roots": sorted(enrichment_roots),
        }
    )
    if row["enrichment_population_root"] != expected_enrichment_population:
        _fail(
            TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
            "account.production_joins.enrichment_population_root",
            "enrichment population root does not independently recompute",
        )
    seen_producers: set[str] = set()
    join_roots: list[str] = []
    zero_count = 0
    for index, join_value in enumerate(joins):
        path = f"account.production_joins.joins[{index}]"
        join = _mapping(
            join_value,
            path=path,
            fields=frozenset(
                {
                    "producer_root",
                    "input_occurrence_root",
                    "terminal_receipt_root",
                    "produced_rows",
                    "enrichment_join_roots",
                    "output_count",
                    "enrichment_count",
                    "join_root",
                }
            ),
            code=TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
        )
        producer_root = _root(
            join["producer_root"],
            path=f"{path}.producer_root",
            code=TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
        )
        if producer_root not in writable or producer_root in seen_producers:
            _fail(
                TimelineOutputVerificationDisagreementCode.PRODUCER_TERMINAL,
                f"{path}.producer_root",
                "producer terminal is undeclared or duplicated",
            )
        seen_producers.add(producer_root)
        producer = writable[producer_root]
        if (
            join["input_occurrence_root"] != producer.primary_fact_root
            or join["terminal_receipt_root"] != producer.terminal_receipt_root
        ):
            _fail(
                TimelineOutputVerificationDisagreementCode.PRODUCER_TERMINAL,
                path,
                "terminal input or receipt root does not match its producer",
            )
        produced_rows = _list(
            join["produced_rows"],
            path=f"{path}.produced_rows",
            code=TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
        )
        observed_pairs: list[tuple[str, str]] = []
        for pair_index, pair_value in enumerate(produced_rows):
            pair = _mapping(
                pair_value,
                path=f"{path}.produced_rows[{pair_index}]",
                fields=frozenset({"row_identity", "row_root"}),
                code=TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
            )
            identity = _root(
                pair["row_identity"],
                path=f"{path}.produced_rows[{pair_index}].row_identity",
                code=TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
            )
            root = _root(
                pair["row_root"],
                path=f"{path}.produced_rows[{pair_index}].row_root",
                code=TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
            )
            observed_pairs.append((identity, root))
        expected_pairs = sorted(produced_by_producer[producer_root])
        if observed_pairs != expected_pairs:
            _fail(
                TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
                f"{path}.produced_rows",
                "producer terminal does not conserve its produced rows",
            )
        output_count = _integer(
            join["output_count"],
            path=f"{path}.output_count",
            code=TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
        )
        if output_count != len(observed_pairs):
            _fail(
                TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
                f"{path}.output_count",
                "producer output count does not match produced rows",
            )
        if output_count == 0:
            zero_count += 1
        join_enrichment_values = _list(
            join["enrichment_join_roots"],
            path=f"{path}.enrichment_join_roots",
            code=TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
        )
        join_enrichment = [
            _text(
                item,
                path=f"{path}.enrichment_join_roots[{root_index}]",
                code=TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
            )
            for root_index, item in enumerate(join_enrichment_values)
        ]
        expected_join_enrichment = sorted(
            enrichment_by_event[producer_root] if producer_root in enrichment_by_event else []
        )
        if join_enrichment != expected_join_enrichment:
            _fail(
                TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
                f"{path}.enrichment_join_roots",
                "event producer terminal does not conserve enrichment joins",
            )
        enrichment_count = _integer(
            join["enrichment_count"],
            path=f"{path}.enrichment_count",
            code=TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
        )
        if enrichment_count != len(join_enrichment):
            _fail(
                TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
                f"{path}.enrichment_count",
                "producer enrichment count does not match enrichment roots",
            )
        expected_join_root = _identity_hash(
            {
                "schema": _PRODUCTION_JOIN_SCHEMA,
                "producer_root": producer_root,
                "input_occurrence_root": producer.primary_fact_root,
                "terminal_receipt_root": producer.terminal_receipt_root,
                "produced_row_identities": [identity for identity, _ in observed_pairs],
                "produced_row_roots": [root for _, root in observed_pairs],
                "enrichment_join_roots": join_enrichment,
            }
        )
        join_root = _root(
            join["join_root"],
            path=f"{path}.join_root",
            code=TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
        )
        if join_root != expected_join_root:
            _fail(
                TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
                f"{path}.join_root",
                "production join root does not independently recompute",
            )
        join_roots.append(join_root)
    if seen_producers != set(writable):
        _fail(
            TimelineOutputVerificationDisagreementCode.PRODUCER_TERMINAL,
            "account.production_joins.joins",
            "every declared writable producer must have exactly one terminal",
        )
    expected_join_population = _identity_hash(
        {
            "schema": _PRODUCTION_JOIN_SCHEMA + ".population",
            "join_roots": sorted(join_roots),
        }
    )
    if row["population_root"] != expected_join_population:
        _fail(
            TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
            "account.production_joins.population_root",
            "production-join population root does not independently recompute",
        )
    _validate_enrichment_chains(
        produced=produced,
        enrichments=tuple(enrichment_facts),
    )
    return _ProductionJoinVerification(
        producer_terminal_count=len(joins),
        zero_output_producer_terminal_count=zero_count,
        enrichments=tuple(enrichment_facts),
    )


def _transformation_fact(
    value: Primitive,
    *,
    path: str,
    producers: tuple[_ProducerFact, ...],
    planning_inputs: tuple[_StandalonePlanningInputFact, ...],
    declared_population_root: str,
    produced: tuple[_ProducedFact, ...],
    enrichments: tuple[_EnrichmentFact, ...],
) -> _TransformationFact:
    row = _mapping(
        value,
        path=path,
        code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
    )
    if "variant" not in row or "address" not in row or "writer_subject" not in row:
        _fail(
            TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
            path,
            "transformation lacks its closed common fields",
        )
    variant = _text(
        row["variant"],
        path=f"{path}.variant",
        code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
    )
    address = _validate_frozen_address(row["address"], path=f"{path}.address")
    writer_subject = _mapping(
        row["writer_subject"],
        path=f"{path}.writer_subject",
        code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
    )
    predecessor_id: str | None = None
    predecessor_commitment: str | None = None
    successor_id: str | None = None
    successor_commitment: str | None = None
    creator_producer_root: str | None = None
    temporal_event_producer_root: str | None = None
    planning_input_root: str | None = None
    additional: list[_SnapshotOutputFact] = []
    before_sequence: tuple[tuple[str, str], ...] = ()
    after_sequence: tuple[tuple[str, str], ...] = ()
    producer_by_root = {producer.producer_root: producer for producer in producers}
    if variant == "chronological_resealing":
        subject = _mapping(
            writer_subject,
            path=f"{path}.writer_subject",
            fields=frozenset({"variant", "declared_producer_population_root"}),
            code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
        )
        if (
            subject["variant"] != "chronological_reseal"
            or subject["declared_producer_population_root"] != declared_population_root
        ):
            _fail(
                TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
                f"{path}.writer_subject",
                "chronological subject does not rejoin the declared producer population",
            )
    elif variant == "successor_enrichment":
        if "variant" not in writer_subject:
            _fail(
                TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
                f"{path}.writer_subject",
                "enrichment writer subject omits its variant",
            )
        subject_variant = _text(
            writer_subject["variant"],
            path=f"{path}.writer_subject.variant",
            code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
        )
        if subject_variant == "non_standalone_enrichment":
            subject = _mapping(
                writer_subject,
                path=f"{path}.writer_subject",
                fields=frozenset(
                    {
                        "variant",
                        "temporal_event_producer_root",
                        "creator_producer_root",
                    }
                ),
                code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
            )
            temporal_event_producer_root = _root(
                subject["temporal_event_producer_root"],
                path=f"{path}.writer_subject.temporal_event_producer_root",
                code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
            )
            creator_producer_root = _root(
                subject["creator_producer_root"],
                path=f"{path}.writer_subject.creator_producer_root",
                code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
            )
        else:
            planning_input = _validate_standalone_planning_input_reference(
                writer_subject,
                path=f"{path}.writer_subject",
                planning_inputs=planning_inputs,
                code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
            )
            planning_input_root = planning_input.planning_input_root
            temporal_event_producer_root = planning_input.event_producer_root
        if (
            temporal_event_producer_root not in producer_by_root
            or producer_by_root[temporal_event_producer_root].variant != "temporal_event"
        ):
            _fail(
                TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
                f"{path}.writer_subject.temporal_event_producer_root",
                "enrichment subject event producer is not declared",
            )
    elif variant in {"origin_installation", "successor_replacement"}:
        planning_input = _validate_standalone_planning_input_reference(
            writer_subject,
            path=f"{path}.writer_subject",
            planning_inputs=planning_inputs,
            code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
        )
        planning_input_root = planning_input.planning_input_root
        temporal_event_producer_root = planning_input.event_producer_root
    if variant == "origin_installation":
        expected = frozenset(
            {
                "variant",
                "writer_subject",
                "preimage",
                "address",
                "successor_output_occurrence_id",
                "successor_version_commitment",
            }
        )
        if frozenset(row) != expected:
            _fail(
                TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
                path,
                "origin-installation fields are not exact",
            )
        preimage = _mapping(
            row["preimage"],
            path=f"{path}.preimage",
            fields=frozenset({"address", "outputs"}),
            code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
        )
        if _canonical_bytes(
            _validate_frozen_address(preimage["address"], path=f"{path}.preimage.address")
        ) != _canonical_bytes(address):
            _fail(
                TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
                f"{path}.preimage.address",
                "origin preimage address does not match transformation address",
            )
        outputs = _list(
            preimage["outputs"],
            path=f"{path}.preimage.outputs",
            code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
        )
        for index, output_value in enumerate(outputs):
            output = _mapping(
                output_value,
                path=f"{path}.preimage.outputs[{index}]",
                fields=frozenset({"output_occurrence_id", "version_commitment", "output_role"}),
                code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
            )
            output_id = _root(
                output["output_occurrence_id"],
                path=f"{path}.preimage.outputs[{index}].output_occurrence_id",
                code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
            )
            commitment = _root(
                output["version_commitment"],
                path=f"{path}.preimage.outputs[{index}].version_commitment",
                code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
            )
            role = _closed_text(
                output["output_role"],
                allowed=frozenset(_ROLE_SUBJECT_VARIANT),
                path=f"{path}.preimage.outputs[{index}].output_role",
                code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
            )
            additional.append(
                _SnapshotOutputFact(
                    output_occurrence_id=output_id,
                    version_commitment=commitment,
                    output_role=role,
                )
            )
        successor_id = _root(
            row["successor_output_occurrence_id"],
            path=f"{path}.successor_output_occurrence_id",
            code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
        )
        successor_commitment = _root(
            row["successor_version_commitment"],
            path=f"{path}.successor_version_commitment",
            code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
        )
    elif variant in {"successor_replacement", "successor_enrichment"}:
        common = {
            "variant",
            "writer_subject",
            "address",
            "predecessor_output_occurrence_id",
            "predecessor_version_commitment",
            "successor_output_occurrence_id",
            "successor_version_commitment",
        }
        if variant == "successor_enrichment":
            common.update({"creator_producer_root", "changed_fields"})
        if frozenset(row) != frozenset(common):
            _fail(
                TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
                path,
                "successor transformation fields are not exact",
            )
        predecessor_id = _root(
            row["predecessor_output_occurrence_id"],
            path=f"{path}.predecessor_output_occurrence_id",
            code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
        )
        predecessor_commitment = _root(
            row["predecessor_version_commitment"],
            path=f"{path}.predecessor_version_commitment",
            code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
        )
        successor_id = _root(
            row["successor_output_occurrence_id"],
            path=f"{path}.successor_output_occurrence_id",
            code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
        )
        successor_commitment = _root(
            row["successor_version_commitment"],
            path=f"{path}.successor_version_commitment",
            code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
        )
        if predecessor_id == successor_id:
            _fail(
                TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
                path,
                "successor transformation must change output occurrence identity",
            )
        if variant == "successor_enrichment":
            transformation_creator_root = _root(
                row["creator_producer_root"],
                path=f"{path}.creator_producer_root",
                code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
            )
            if creator_producer_root is not None and transformation_creator_root != creator_producer_root:
                _fail(
                    TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
                    f"{path}.creator_producer_root",
                    "transformation creator differs from its writer subject",
                )
            creator_producer_root = transformation_creator_root
            changed = _list(
                row["changed_fields"],
                path=f"{path}.changed_fields",
                code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
            )
            changed_names = tuple(
                _text(
                    item,
                    path=f"{path}.changed_fields[{index}]",
                    code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
                )
                for index, item in enumerate(changed)
            )
            expected_changed = tuple(name for name in ("expires", "variant_kind") if name in changed_names)
            if not changed_names or changed_names != expected_changed:
                _fail(
                    TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
                    f"{path}.changed_fields",
                    "successor enrichment fields are not canonical",
                )
    elif variant == "chronological_resealing":
        expected = frozenset(
            {
                "variant",
                "writer_subject",
                "address",
                "before_output_occurrence_ids",
                "before_version_commitments",
                "after_output_occurrence_ids",
                "after_version_commitments",
            }
        )
        if frozenset(row) != expected:
            _fail(
                TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
                path,
                "chronological resealing fields are not exact",
            )
        sequence_by_side: dict[str, tuple[tuple[str, str], ...]] = {}
        for side in ("before", "after"):
            ids = _list(
                row[f"{side}_output_occurrence_ids"],
                path=f"{path}.{side}_output_occurrence_ids",
                code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
            )
            commitments = _list(
                row[f"{side}_version_commitments"],
                path=f"{path}.{side}_version_commitments",
                code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
            )
            if len(ids) != len(commitments):
                _fail(
                    TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
                    path,
                    "chronological resealing ids and commitments must align",
                )
            side_pairs: list[tuple[str, str]] = []
            for index, (id_value, commitment_value) in enumerate(zip(ids, commitments, strict=True)):
                output_id = _root(
                    id_value,
                    path=f"{path}.{side}_output_occurrence_ids[{index}]",
                    code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
                )
                commitment = _root(
                    commitment_value,
                    path=f"{path}.{side}_version_commitments[{index}]",
                    code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
                )
                side_pairs.append((output_id, commitment))
            sequence_by_side[side] = tuple(side_pairs)
        before_sequence = sequence_by_side["before"]
        after_sequence = sequence_by_side["after"]
        if (
            not before_sequence
            or len({output_id for output_id, _ in before_sequence}) != len(before_sequence)
            or set(before_sequence) != set(after_sequence)
            or before_sequence == after_sequence
        ):
            _fail(
                TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
                path,
                "chronological resealing must conserve and reorder one sequence",
            )
    else:
        _fail(
            TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
            f"{path}.variant",
            "transformation variant is not closed",
        )
    if variant == "successor_enrichment":
        successor_rows = tuple(
            produced_row
            for produced_row in produced
            if produced_row.output_occurrence_id == successor_id
            and produced_row.address_preimage == _canonical_bytes(address)
            and produced_row.final_version_commitment == successor_commitment
        )
        if len(successor_rows) != 1 or successor_rows[0].producer_root != creator_producer_root:
            _fail(
                TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
                path,
                "enrichment successor does not rejoin its produced creator output",
            )
        matching_edges = tuple(
            edge
            for edge in enrichments
            if edge.temporal_event_producer_root == temporal_event_producer_root
            and edge.creator_producer_root == creator_producer_root
            and edge.address_preimage == _canonical_bytes(address)
            and edge.before_version_root == predecessor_commitment
            and edge.after_version_root == successor_commitment
        )
        if len(matching_edges) != 1:
            _fail(
                TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
                path,
                "enrichment transformation does not rejoin one enrichment edge",
            )
    return _TransformationFact(
        variant=variant,
        planning_input_root=planning_input_root,
        address_preimage=_canonical_bytes(address),
        predecessor_output_occurrence_id=predecessor_id,
        predecessor_version_commitment=predecessor_commitment,
        successor_output_occurrence_id=successor_id,
        successor_version_commitment=successor_commitment,
        creator_producer_root=creator_producer_root,
        temporal_event_producer_root=temporal_event_producer_root,
        additional_outputs=tuple(additional),
        before_sequence=before_sequence,
        after_sequence=after_sequence,
    )


def _validate_writer_coordinate_receipts(
    transformation: _TransformationFact,
    coordinates: tuple[_CoordinateFact, ...],
    *,
    path: str,
) -> None:
    if transformation.variant == "origin_installation":
        if len(coordinates) != 1:
            _fail(
                TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
                path,
                "origin installation requires one coordinate receipt",
            )
        coordinate = coordinates[0]
        if (
            coordinate.address_preimage != transformation.address_preimage
            or coordinate.output_occurrence_id != transformation.successor_output_occurrence_id
            or coordinate.version_commitment != transformation.successor_version_commitment
            or coordinate.before_coordinate is not None
            # Exact species: both operands are _integer-validated or checker-computed ints.
            or coordinate.after_coordinate != len(transformation.additional_outputs)
        ):
            _fail(
                TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
                path,
                "origin coordinate receipt does not rejoin its successor endpoint",
            )
        return
    if transformation.variant in {
        "successor_replacement",
        "successor_enrichment",
    }:
        if len(coordinates) != 2:
            _fail(
                TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
                path,
                "successor transformation requires two coordinate receipts",
            )
        predecessor_rows = tuple(
            coordinate
            for coordinate in coordinates
            if coordinate.output_occurrence_id == transformation.predecessor_output_occurrence_id
        )
        successor_rows = tuple(
            coordinate
            for coordinate in coordinates
            if coordinate.output_occurrence_id == transformation.successor_output_occurrence_id
        )
        if len(predecessor_rows) != 1 or len(successor_rows) != 1:
            _fail(
                TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
                path,
                "coordinate receipts must name both transformation endpoints",
            )
        predecessor = predecessor_rows[0]
        successor = successor_rows[0]
        if (
            predecessor.address_preimage != transformation.address_preimage
            or predecessor.version_commitment != transformation.predecessor_version_commitment
            or predecessor.before_coordinate is None
            or predecessor.after_coordinate is not None
            or successor.address_preimage != transformation.address_preimage
            or successor.version_commitment != transformation.successor_version_commitment
            or successor.before_coordinate is not None
            or successor.after_coordinate is None
            # Exact species: both operands are _integer-validated or checker-computed ints.
            or predecessor.before_coordinate != successor.after_coordinate
        ):
            _fail(
                TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
                path,
                "coordinate receipts do not rejoin replacement endpoints",
            )
        return
    expected = {
        _CoordinateFact(
            address_preimage=transformation.address_preimage,
            output_occurrence_id=output_id,
            version_commitment=commitment,
            before_coordinate=before_coordinate,
            after_coordinate=next_index,
        )
        for before_coordinate, (output_id, commitment) in enumerate(transformation.before_sequence)
        for next_index, after_pair in enumerate(transformation.after_sequence)
        if after_pair == (output_id, commitment)
    }
    observed = {
        coordinate for coordinate in coordinates if coordinate.address_preimage == transformation.address_preimage
    }
    if len(coordinates) != len(expected) or observed != expected:
        _fail(
            TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
            path,
            "resealing receipts do not rejoin the complete before/after sequence",
        )


def _transformations_and_receipts(
    transformations_value: Primitive,
    writer_receipts_value: Primitive,
    *,
    placements: tuple[_PlacementFact, ...],
    producers: tuple[_ProducerFact, ...],
    planning_inputs: tuple[_StandalonePlanningInputFact, ...],
    declared_population_root: str,
    produced: tuple[_ProducedFact, ...],
    enrichments: tuple[_EnrichmentFact, ...],
) -> tuple[tuple[_TransformationFact, ...], tuple[_WriterReceiptFact, ...]]:
    transformations = _mapping(
        transformations_value,
        path="account.transformations",
        fields=frozenset({"schema", "transformations"}),
        code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
    )
    if transformations["schema"] != _TRANSFORMATION_SCHEMA:
        _fail(
            TimelineOutputVerificationDisagreementCode.SCHEMA_PROFILE,
            "account.transformations.schema",
            "transformation schema is incorrect",
        )
    rows = _list(
        transformations["transformations"],
        path="account.transformations.transformations",
        code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
    )
    _require_sorted(rows, path="account.transformations.transformations")
    facts = tuple(
        _transformation_fact(
            value,
            path=f"account.transformations.transformations[{index}]",
            producers=producers,
            planning_inputs=planning_inputs,
            declared_population_root=declared_population_root,
            produced=produced,
            enrichments=enrichments,
        )
        for index, value in enumerate(rows)
    )
    writer = _mapping(
        writer_receipts_value,
        path="account.writer_coordinate_receipts",
        fields=frozenset({"schema", "receipts"}),
        code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
    )
    if writer["schema"] != _WRITER_RECEIPT_SCHEMA:
        _fail(
            TimelineOutputVerificationDisagreementCode.SCHEMA_PROFILE,
            "account.writer_coordinate_receipts.schema",
            "writer-receipt schema is incorrect",
        )
    receipts = _list(
        writer["receipts"],
        path="account.writer_coordinate_receipts.receipts",
        code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
    )
    _require_sorted(receipts, path="account.writer_coordinate_receipts.receipts")
    receipt_transformations: list[Primitive] = []
    receipt_rows: list[_WriterReceiptFact] = []
    for index, receipt_value in enumerate(receipts):
        path = f"account.writer_coordinate_receipts.receipts[{index}]"
        receipt = _mapping(
            receipt_value,
            path=path,
            fields=frozenset({"transformation", "coordinate_receipts"}),
            code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
        )
        transformation_fact = _transformation_fact(
            receipt["transformation"],
            path=f"{path}.transformation",
            producers=producers,
            planning_inputs=planning_inputs,
            declared_population_root=declared_population_root,
            produced=produced,
            enrichments=enrichments,
        )
        receipt_transformations.append(receipt["transformation"])
        coordinates = _list(
            receipt["coordinate_receipts"],
            path=f"{path}.coordinate_receipts",
            code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
        )
        _require_sorted(coordinates, path=f"{path}.coordinate_receipts")
        coordinate_facts: list[_CoordinateFact] = []
        for coordinate_index, coordinate_value in enumerate(coordinates):
            coordinate_path = f"{path}.coordinate_receipts[{coordinate_index}]"
            coordinate = _mapping(
                coordinate_value,
                path=coordinate_path,
                fields=frozenset(
                    {
                        "address",
                        "output_occurrence_id",
                        "version_commitment",
                        "before_coordinate",
                        "after_coordinate",
                    }
                ),
                code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
            )
            coordinate_address = _validate_frozen_address(
                coordinate["address"],
                path=f"{coordinate_path}.address",
            )
            coordinate_output_id = _root(
                coordinate["output_occurrence_id"],
                path=f"{coordinate_path}.output_occurrence_id",
                code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
            )
            coordinate_commitment = _root(
                coordinate["version_commitment"],
                path=f"{coordinate_path}.version_commitment",
                code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
            )
            before = _optional_integer(
                coordinate["before_coordinate"],
                path=f"{coordinate_path}.before_coordinate",
                code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
            )
            after = _optional_integer(
                coordinate["after_coordinate"],
                path=f"{coordinate_path}.after_coordinate",
                code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
            )
            if before is None and after is None:
                _fail(
                    TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
                    coordinate_path,
                    "coordinate receipt must name a before or after coordinate",
                )
            coordinate_facts.append(
                _CoordinateFact(
                    address_preimage=_canonical_bytes(coordinate_address),
                    output_occurrence_id=coordinate_output_id,
                    version_commitment=coordinate_commitment,
                    before_coordinate=before,
                    after_coordinate=after,
                )
            )
        coordinate_tuple = tuple(coordinate_facts)
        _validate_writer_coordinate_receipts(
            transformation_fact,
            coordinate_tuple,
            path=f"{path}.coordinate_receipts",
        )
        receipt_rows.append(
            _WriterReceiptFact(
                transformation=transformation_fact,
                primitive_preimage=_canonical_bytes(receipt),
                coordinate_receipts=coordinate_tuple,
            )
        )
    if not _same_primitive(sorted(receipt_transformations, key=_canonical_bytes), rows):
        _fail(
            TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
            "account.writer_coordinate_receipts.receipts",
            "writer receipts and transformation population must be bijective",
        )
    placements_by_address: dict[bytes, list[_PlacementFact]] = {}
    placement_by_id = {placement.output_occurrence_id: placement for placement in placements}
    for placement in placements:
        if placement.address_preimage not in placements_by_address:
            placements_by_address[placement.address_preimage] = []
        placements_by_address[placement.address_preimage].append(placement)
    reseals_by_address: dict[bytes, list[_TransformationFact]] = {}
    for fact in facts:
        if fact.variant != "chronological_resealing":
            continue
        if fact.address_preimage not in reseals_by_address:
            reseals_by_address[fact.address_preimage] = []
        reseals_by_address[fact.address_preimage].append(fact)
    for address_preimage, reseals in reseals_by_address.items():
        address_placements = (
            placements_by_address[address_preimage] if address_preimage in placements_by_address else []
        )
        serving_sequence = tuple(
            (
                placement.output_occurrence_id,
                placement.final_version_commitment,
            )
            for placement in sorted(
                address_placements,
                key=lambda placement: placement.coordinate,
            )
        )
        if sum(reseal.after_sequence == serving_sequence for reseal in reseals) != 1:
            _fail(
                TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
                "account.transformations.transformations",
                "exactly one terminal reseal sequence must join serving placements",
            )
    for receipt in receipt_rows:
        if receipt.transformation.address_preimage in reseals_by_address:
            continue
        for coordinate in receipt.coordinate_receipts:
            if coordinate.after_coordinate is None:
                continue
            if coordinate.output_occurrence_id not in placement_by_id:
                continue
            placement = placement_by_id[coordinate.output_occurrence_id]
            if (
                coordinate.address_preimage != placement.address_preimage
                # Exact species: both operands are _integer-validated or checker-computed ints.
                or coordinate.after_coordinate != placement.coordinate
                or coordinate.version_commitment != placement.final_version_commitment
            ):
                _fail(
                    TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
                    "account.writer_coordinate_receipts.receipts",
                    "terminal writer coordinate does not join its serving placement",
                )
    return facts, tuple(receipt_rows)


def _serving_and_placements(
    serving_value: Primitive,
    value_preimage: Primitive,
    occurrence_preimage: Primitive,
) -> tuple[tuple[_PlacementFact, ...], list[Primitive]]:
    serving = _mapping(
        serving_value,
        path="serving_value_map_projection",
        fields=frozenset({"schema", "timelines"}),
        code=TimelineOutputVerificationDisagreementCode.PLACEMENT,
    )
    if serving["schema"] != _SERVING_SCHEMA:
        _fail(
            TimelineOutputVerificationDisagreementCode.SCHEMA_PROFILE,
            "serving_value_map_projection.schema",
            "serving projection schema is incorrect",
        )
    value_root = _mapping(
        value_preimage,
        path="root_inventory.value_map.canonical_preimage",
        fields=frozenset({"schema", "profile", "timelines"}),
        code=TimelineOutputVerificationDisagreementCode.PLACEMENT,
    )
    occurrence_root = _mapping(
        occurrence_preimage,
        path="root_inventory.occurrence_mapping.canonical_preimage",
        fields=frozenset({"schema", "profile", "placements"}),
        code=TimelineOutputVerificationDisagreementCode.PLACEMENT,
    )
    serving_rows = _list(
        serving["timelines"],
        path="serving_value_map_projection.timelines",
        code=TimelineOutputVerificationDisagreementCode.PLACEMENT,
    )
    value_rows = _list(
        value_root["timelines"],
        path="root_inventory.value_map.canonical_preimage.timelines",
        code=TimelineOutputVerificationDisagreementCode.PLACEMENT,
    )
    for index, value_row in enumerate(value_rows):
        value_path = f"root_inventory.value_map.canonical_preimage.timelines[{index}]"
        value_timeline = _mapping(
            value_row,
            path=value_path,
            fields=frozenset({"address", "final_version_commitments"}),
            code=TimelineOutputVerificationDisagreementCode.PLACEMENT,
        )
        _validate_frozen_address(value_timeline["address"], path=f"{value_path}.address")
    placement_rows = _list(
        occurrence_root["placements"],
        path="root_inventory.occurrence_mapping.canonical_preimage.placements",
        code=TimelineOutputVerificationDisagreementCode.PLACEMENT,
    )
    expected_values: list[Primitive] = []
    expected_placement_join: list[Primitive] = []
    address_keys: list[bytes] = []
    for timeline_index, timeline_value in enumerate(serving_rows):
        path = f"serving_value_map_projection.timelines[{timeline_index}]"
        timeline = _mapping(
            timeline_value,
            path=path,
            fields=frozenset({"address", "versions"}),
            code=TimelineOutputVerificationDisagreementCode.PLACEMENT,
        )
        address = _validate_frozen_address(timeline["address"], path=f"{path}.address")
        address_key = _canonical_bytes(address)
        if address_key in address_keys:
            _fail(
                TimelineOutputVerificationDisagreementCode.PLACEMENT,
                f"{path}.address",
                "serving addresses must be unique",
            )
        address_keys.append(address_key)
        versions = _list(
            timeline["versions"],
            path=f"{path}.versions",
            code=TimelineOutputVerificationDisagreementCode.PLACEMENT,
        )
        commitments: list[str] = []
        for coordinate, version_value in enumerate(versions):
            version = _intrinsic_version(
                version_value,
                path=f"{path}.versions[{coordinate}]",
                address=address,
            )
            commitment = _identity_hash(version)
            commitments.append(commitment)
            expected_placement_join.append(
                {
                    "address": address,
                    "coordinate": coordinate,
                    "final_version_commitment": commitment,
                }
            )
        expected_values.append({"address": address, "final_version_commitments": commitments})
    if address_keys != sorted(address_keys):
        _fail(
            TimelineOutputVerificationDisagreementCode.PLACEMENT,
            "serving_value_map_projection.timelines",
            "serving timelines must use canonical address order",
        )
    if not _same_primitive(value_rows, expected_values):
        _fail(
            TimelineOutputVerificationDisagreementCode.PLACEMENT,
            "root_inventory.value_map.canonical_preimage.timelines",
            "value-map commitments do not reconstruct from serving versions",
        )
    placements: list[_PlacementFact] = []
    observed_join: list[Primitive] = []
    output_ids: set[str] = set()
    for index, placement_value in enumerate(placement_rows):
        path = f"root_inventory.occurrence_mapping.canonical_preimage.placements[{index}]"
        placement = _mapping(
            placement_value,
            path=path,
            fields=frozenset(
                {
                    "address",
                    "coordinate",
                    "output_occurrence_id",
                    "final_version_commitment",
                }
            ),
            code=TimelineOutputVerificationDisagreementCode.PLACEMENT,
        )
        address = _validate_frozen_address(placement["address"], path=f"{path}.address")
        coordinate = _integer(
            placement["coordinate"],
            path=f"{path}.coordinate",
            code=TimelineOutputVerificationDisagreementCode.PLACEMENT,
        )
        output_id = _root(
            placement["output_occurrence_id"],
            path=f"{path}.output_occurrence_id",
            code=TimelineOutputVerificationDisagreementCode.PLACEMENT,
        )
        commitment = _root(
            placement["final_version_commitment"],
            path=f"{path}.final_version_commitment",
            code=TimelineOutputVerificationDisagreementCode.PLACEMENT,
        )
        if output_id in output_ids:
            _fail(
                TimelineOutputVerificationDisagreementCode.PLACEMENT,
                f"{path}.output_occurrence_id",
                "final placement output occurrence IDs must be unique",
            )
        output_ids.add(output_id)
        observed_join.append(
            {
                "address": address,
                "coordinate": coordinate,
                "final_version_commitment": commitment,
            }
        )
        placements.append(
            _PlacementFact(
                address_preimage=_canonical_bytes(address),
                coordinate=coordinate,
                output_occurrence_id=output_id,
                final_version_commitment=commitment,
            )
        )
    if not _same_primitive(observed_join, expected_placement_join):
        _fail(
            TimelineOutputVerificationDisagreementCode.PLACEMENT,
            "root_inventory.occurrence_mapping.canonical_preimage.placements",
            "placement relation is not bijective with serving coordinates",
        )
    return tuple(placements), placement_rows


def _terminal_dispositions(
    terminal_values: list[Primitive],
    *,
    produced: tuple[_ProducedFact, ...],
    placements: tuple[_PlacementFact, ...],
    transformations: tuple[_TransformationFact, ...],
) -> None:
    commitments: dict[str, str] = {}
    successors: dict[str, str] = {}

    def record(output_id: str, commitment: str, *, path: str) -> None:
        if output_id in commitments and commitments[output_id] != commitment:
            _fail(
                TimelineOutputVerificationDisagreementCode.TERMINAL_DISPOSITION,
                path,
                "one output occurrence carries conflicting commitments",
            )
        commitments[output_id] = commitment

    for fact in produced:
        record(
            fact.output_occurrence_id,
            fact.final_version_commitment,
            path="account.produced_outputs.rows",
        )
    for placement in placements:
        record(
            placement.output_occurrence_id,
            placement.final_version_commitment,
            path="root_inventory.occurrence_mapping.canonical_preimage.placements",
        )
    for fact in transformations:
        predecessor_id = fact.predecessor_output_occurrence_id
        predecessor_commitment = fact.predecessor_version_commitment
        if (predecessor_id is None) != (predecessor_commitment is None):
            raise _VerifierInvariantError("transformation predecessor identity and commitment must be paired")
        if predecessor_id is not None and predecessor_commitment is not None:
            record(
                predecessor_id,
                predecessor_commitment,
                path="account.transformations",
            )
        successor_id = fact.successor_output_occurrence_id
        successor_commitment = fact.successor_version_commitment
        if (successor_id is None) != (successor_commitment is None):
            raise _VerifierInvariantError("transformation successor identity and commitment must be paired")
        if successor_id is not None and successor_commitment is not None:
            record(
                successor_id,
                successor_commitment,
                path="account.transformations",
            )
        for output in fact.additional_outputs:
            record(
                output.output_occurrence_id,
                output.version_commitment,
                path="account.transformations",
            )
        if predecessor_id is not None and successor_id is not None:
            if predecessor_id in successors and successors[predecessor_id] != successor_id:
                _fail(
                    TimelineOutputVerificationDisagreementCode.TERMINAL_DISPOSITION,
                    "account.transformations",
                    "one output occurrence has conflicting successors",
                )
            successors[predecessor_id] = successor_id
    final_ids = {placement.output_occurrence_id for placement in placements}
    expected: list[Primitive] = []
    for output_id in sorted(commitments):
        if output_id in final_ids:
            disposition: Primitive = {"kind": "final_map_member"}
        elif output_id in successors:
            disposition = {
                "kind": "superseded_by",
                "successor_output_occurrence_id": successors[output_id],
            }
        else:
            _fail(
                TimelineOutputVerificationDisagreementCode.TERMINAL_DISPOSITION,
                "account.produced_outputs.output_occurrence_terminals",
                "non-final output occurrence lacks an exact successor terminal",
            )
        expected.append(
            {
                "output_occurrence_id": output_id,
                "version_commitment": commitments[output_id],
                "terminal_disposition": disposition,
            }
        )
    if not _same_primitive(terminal_values, expected):
        _fail(
            TimelineOutputVerificationDisagreementCode.TERMINAL_DISPOSITION,
            "account.produced_outputs.output_occurrence_terminals",
            "terminal dispositions do not independently reconstruct",
        )


def _reconciliation(
    value: Primitive,
    *,
    placements: tuple[_PlacementFact, ...],
    produced: tuple[_ProducedFact, ...],
) -> int:
    row = _mapping(
        value,
        path="account.reconciliation_receipts",
        fields=frozenset({"schema", "population_root", "receipts"}),
        code=TimelineOutputVerificationDisagreementCode.RECONCILIATION,
    )
    if row["schema"] != _RECONCILIATION_SCHEMA:
        _fail(
            TimelineOutputVerificationDisagreementCode.SCHEMA_PROFILE,
            "account.reconciliation_receipts.schema",
            "reconciliation schema is incorrect",
        )
    receipts = _list(
        row["receipts"],
        path="account.reconciliation_receipts.receipts",
        code=TimelineOutputVerificationDisagreementCode.RECONCILIATION,
    )
    _require_sorted(receipts, path="account.reconciliation_receipts.receipts")
    placement_by_id = {placement.output_occurrence_id: placement for placement in placements}
    produced_by_output = {produced_row.output_occurrence_id: produced_row for produced_row in produced}
    seen_ids: set[str] = set()
    consumed_row_identities: set[str] = set()
    receipt_roots: list[str] = []
    for index, receipt_value in enumerate(receipts):
        path = f"account.reconciliation_receipts.receipts[{index}]"
        receipt = _mapping(
            receipt_value,
            path=path,
            fields=frozenset(
                {
                    "address",
                    "output_occurrence_id",
                    "final_version_commitment",
                    "map_occurrence_root",
                    "produced_row_identity",
                    "produced_row_root",
                    "receipt_root",
                }
            ),
            code=TimelineOutputVerificationDisagreementCode.RECONCILIATION,
        )
        address = _validate_frozen_address(receipt["address"], path=f"{path}.address")
        output_id = _root(
            receipt["output_occurrence_id"],
            path=f"{path}.output_occurrence_id",
            code=TimelineOutputVerificationDisagreementCode.RECONCILIATION,
        )
        commitment = _root(
            receipt["final_version_commitment"],
            path=f"{path}.final_version_commitment",
            code=TimelineOutputVerificationDisagreementCode.RECONCILIATION,
        )
        row_identity = _root(
            receipt["produced_row_identity"],
            path=f"{path}.produced_row_identity",
            code=TimelineOutputVerificationDisagreementCode.RECONCILIATION,
        )
        produced_root = _root(
            receipt["produced_row_root"],
            path=f"{path}.produced_row_root",
            code=TimelineOutputVerificationDisagreementCode.RECONCILIATION,
        )
        if output_id not in placement_by_id or output_id in seen_ids:
            _fail(
                TimelineOutputVerificationDisagreementCode.RECONCILIATION,
                f"{path}.output_occurrence_id",
                "reconciliation output is absent from or duplicated in placements",
            )
        placement = placement_by_id[output_id]
        if output_id not in produced_by_output:
            _fail(
                TimelineOutputVerificationDisagreementCode.RECONCILIATION,
                f"{path}.output_occurrence_id",
                "reconciliation output has no produced row",
            )
        produced_row = produced_by_output[output_id]
        if (
            _canonical_bytes(address) != placement.address_preimage
            or commitment != placement.final_version_commitment
            or _canonical_bytes(address) != produced_row.address_preimage
            or commitment != produced_row.final_version_commitment
            or row_identity != produced_row.row_identity
            or produced_root != produced_row.row_root
            or row_identity in consumed_row_identities
        ):
            _fail(
                TimelineOutputVerificationDisagreementCode.RECONCILIATION,
                path,
                "reconciliation receipt does not join map and produced row",
            )
        expected_map_root = _identity_hash(
            {
                "schema": _FINAL_MAP_OCCURRENCE_SCHEMA,
                "address": address,
                "output_key_root": output_id,
                "final_version_root": commitment,
            }
        )
        if receipt["map_occurrence_root"] != expected_map_root:
            _fail(
                TimelineOutputVerificationDisagreementCode.RECONCILIATION,
                f"{path}.map_occurrence_root",
                "final map occurrence root does not independently recompute",
            )
        expected_receipt_root = _identity_hash(
            {
                "schema": _RECONCILIATION_RECEIPT_SCHEMA,
                "map_occurrence_root": expected_map_root,
                "produced_row_identity": row_identity,
                "produced_row_root": produced_root,
            }
        )
        receipt_root = _root(
            receipt["receipt_root"],
            path=f"{path}.receipt_root",
            code=TimelineOutputVerificationDisagreementCode.RECONCILIATION,
        )
        if receipt_root != expected_receipt_root:
            _fail(
                TimelineOutputVerificationDisagreementCode.RECONCILIATION,
                f"{path}.receipt_root",
                "reconciliation receipt root does not independently recompute",
            )
        receipt_roots.append(receipt_root)
        seen_ids.add(output_id)
        consumed_row_identities.add(row_identity)
    if (
        seen_ids != set(placement_by_id)
        or seen_ids != set(produced_by_output)
        or consumed_row_identities != {produced_row.row_identity for produced_row in produced}
    ):
        _fail(
            TimelineOutputVerificationDisagreementCode.RECONCILIATION,
            "account.reconciliation_receipts.receipts",
            "produced rows, reconciliation receipts, and placements must be bijective",
        )
    expected_population_root = _identity_hash(
        {
            "schema": _RECONCILIATION_RECEIPT_SCHEMA + ".population",
            "receipt_roots": sorted(receipt_roots),
        }
    )
    if row["population_root"] != expected_population_root:
        _fail(
            TimelineOutputVerificationDisagreementCode.RECONCILIATION,
            "account.reconciliation_receipts.population_root",
            "reconciliation population root does not independently recompute",
        )
    return len(receipts)


def _optional_text_value(
    value: Primitive,
    *,
    path: str,
    code: TimelineOutputVerificationDisagreementCode,
) -> str | None:
    if value is None:
        return None
    return _text(value, path=path, code=code)


def _closed_text_list(
    value: Primitive,
    *,
    path: str,
    code: TimelineOutputVerificationDisagreementCode,
    unique: bool = False,
) -> tuple[str, ...]:
    values = _list(value, path=path, code=code)
    result = tuple(_text(item, path=f"{path}[{index}]", code=code) for index, item in enumerate(values))
    if result != tuple(sorted(result)) or (unique and len(result) != len(set(result))):
        _fail(code, path, "string population is not canonical")
    return result


def _validate_source_projection(
    value: Primitive,
    *,
    path: str,
    code: TimelineOutputVerificationDisagreementCode = (TimelineOutputVerificationDisagreementCode.RESIDUAL_ACCOUNTING),
) -> _SourceFact:
    source = _mapping(
        value,
        path=path,
        fields=frozenset(
            {
                "statute_id",
                "title",
                "enacted",
                "effective",
                "expires",
                "expires_original",
                "expiry_chain",
                "raw_text",
                "source_anchor",
                "corrected_by",
                "commencement_source",
                "commencement_title",
                "authority_layer",
                "legal_status",
                "branch_id",
                "scenario_id",
                "expected_apply_count",
            }
        ),
        code=code,
    )
    text_values: dict[str, str] = {}
    for name in (
        "statute_id",
        "title",
        "enacted",
        "effective",
        "expires",
        "expires_original",
        "raw_text",
        "corrected_by",
        "commencement_source",
        "commencement_title",
        "branch_id",
        "scenario_id",
    ):
        text_values[name] = _text(
            source[name],
            path=f"{path}.{name}",
            code=code,
        )
    authority_layer = _closed_text(
        source["authority_layer"],
        allowed=_AUTHORITY_LAYERS,
        path=f"{path}.authority_layer",
        code=code,
    )
    legal_status = _closed_text(
        source["legal_status"],
        allowed=_LEGAL_STATUSES,
        path=f"{path}.legal_status",
        code=code,
    )
    _integer(
        source["expected_apply_count"],
        path=f"{path}.expected_apply_count",
        minimum=1,
        code=code,
    )
    expiry_chain = _list(source["expiry_chain"], path=f"{path}.expiry_chain", code=code)
    for index, override_value in enumerate(expiry_chain):
        override_path = f"{path}.expiry_chain[{index}]"
        override = _mapping(
            override_value,
            path=override_path,
            fields=frozenset(
                {
                    "source_statute_id",
                    "source_title",
                    "enacted",
                    "effective",
                    "new_expires",
                    "section_labels",
                }
            ),
            code=code,
        )
        for name in (
            "source_statute_id",
            "source_title",
            "enacted",
            "effective",
            "new_expires",
        ):
            _text(override[name], path=f"{override_path}.{name}", code=code)
        _closed_text_list(
            override["section_labels"],
            path=f"{override_path}.section_labels",
            code=code,
            unique=True,
        )
    source_artifact_id = ""
    source_span: tuple[int, int] | None = None
    source_quote_hash = ""
    anchor_value = source["source_anchor"]
    if anchor_value is not None:
        anchor = _mapping(
            anchor_value,
            path=f"{path}.source_anchor",
            fields=frozenset(
                {
                    "source_artifact_id",
                    "span_unit",
                    "byte_offset",
                    "byte_len",
                    "quote_hash",
                }
            ),
            code=code,
        )
        artifact_id = _text(
            anchor["source_artifact_id"],
            path=f"{path}.source_anchor.source_artifact_id",
            code=code,
        )
        if not artifact_id:
            _fail(code, f"{path}.source_anchor.source_artifact_id", "value is empty")
        if anchor["span_unit"] != "byte":
            _fail(
                code,
                f"{path}.source_anchor.span_unit",
                "source-anchor span unit is not byte",
            )
        byte_offset = _integer(
            anchor["byte_offset"],
            path=f"{path}.source_anchor.byte_offset",
            code=code,
        )
        byte_len = _integer(
            anchor["byte_len"],
            path=f"{path}.source_anchor.byte_len",
            minimum=1,
            code=code,
        )
        quote_hash = _root(
            anchor["quote_hash"],
            path=f"{path}.source_anchor.quote_hash",
            code=code,
        )
        source_artifact_id = artifact_id
        source_span = (byte_offset, byte_offset + byte_len)
        source_quote_hash = quote_hash
    branch_id = text_values["branch_id"]
    scenario_id = text_values["scenario_id"]
    if authority_layer in {"proposal", "draft", "consultation"} and not branch_id:
        _fail(code, f"{path}.branch_id", "non-enacted authority requires a branch id")
    if scenario_id and not branch_id:
        _fail(code, f"{path}.scenario_id", "scenario id requires a branch id")
    return _SourceFact(
        statute_id=text_values["statute_id"],
        effective=text_values["effective"],
        source_artifact_id=source_artifact_id,
        source_span=source_span,
        source_quote_hash=source_quote_hash,
        authority_layer=authority_layer,
        legal_status=legal_status,
        branch_id=branch_id,
        scenario_id=scenario_id,
        primitive_preimage=_canonical_bytes(source),
    )


def _validate_temporal_event_projection(
    value: Primitive,
    *,
    path: str,
    code: TimelineOutputVerificationDisagreementCode = (TimelineOutputVerificationDisagreementCode.RESIDUAL_ACCOUNTING),
) -> _TemporalEventFact:
    event = _mapping(
        value,
        path=path,
        fields=frozenset(
            {
                "event_id",
                "kind",
                "effective",
                "expires",
                "group_id",
                "derived_from_effect_intent",
                "binding_mode",
                "activation_rule",
                "target_operation",
                "scope",
                "source",
            }
        ),
        code=code,
    )
    event_id = _text(event["event_id"], path=f"{path}.event_id", code=code)
    kind = _text(event["kind"], path=f"{path}.kind", code=code)
    if not event_id or kind not in {
        "commence",
        "expire",
        "suspend",
        "revive",
        "set_applicability",
    }:
        _fail(code, path, "temporal event identity or kind is not closed")
    _text(event["effective"], path=f"{path}.effective", code=code)
    _text(event["expires"], path=f"{path}.expires", code=code)
    group_id = _optional_text_value(event["group_id"], path=f"{path}.group_id", code=code)
    _optional_text_value(
        event["derived_from_effect_intent"],
        path=f"{path}.derived_from_effect_intent",
        code=code,
    )
    binding_mode = _text(
        event["binding_mode"],
        path=f"{path}.binding_mode",
        code=code,
    )
    if binding_mode not in {"exact_operation", "operation_group", "scope_standalone"}:
        _fail(code, f"{path}.binding_mode", "temporal binding mode is not closed")
    activation_value = event["activation_rule"]
    if activation_value is not None:
        activation = _mapping(
            activation_value,
            path=f"{path}.activation_rule",
            fields=frozenset({"kind", "effective_date", "condition_ref", "raw_text"}),
            code=code,
        )
        activation_kind = _text(
            activation["kind"],
            path=f"{path}.activation_rule.kind",
            code=code,
        )
        if activation_kind not in {
            "immediate",
            "fixed_date",
            "pending_decree",
            "pending_condition",
        }:
            _fail(code, f"{path}.activation_rule.kind", "activation kind is not closed")
        for name in ("effective_date", "condition_ref", "raw_text"):
            _text(activation[name], path=f"{path}.activation_rule.{name}", code=code)
    selector_value = event["target_operation"]
    selector_fact: _TemporalOperationSelectorFact | None = None
    if selector_value is not None:
        selector = _mapping(
            selector_value,
            path=f"{path}.target_operation",
            fields=frozenset({"source_statute", "operation_id", "supersedes_group_id"}),
            code=code,
        )
        selector_fact = _TemporalOperationSelectorFact(
            source_statute=_text(
                selector["source_statute"],
                path=f"{path}.target_operation.source_statute",
                code=code,
            ),
            operation_id=_text(
                selector["operation_id"],
                path=f"{path}.target_operation.operation_id",
                code=code,
            ),
            supersedes_group_id=_text(
                selector["supersedes_group_id"],
                path=f"{path}.target_operation.supersedes_group_id",
                code=code,
            ),
        )
    if (
        (binding_mode == "exact_operation") != (selector_value is not None)
        or (binding_mode == "operation_group" and not group_id)
        or (binding_mode == "scope_standalone" and selector_value is not None)
    ):
        _fail(code, path, "temporal binding facts are internally inconsistent")
    scope = _mapping(
        event["scope"],
        path=f"{path}.scope",
        fields=frozenset(
            {
                "target_statute",
                "exact_addresses",
                "address_prefixes",
                "predicates",
                "include_future_descendants",
            }
        ),
        code=code,
    )
    target_statute = _text(
        scope["target_statute"],
        path=f"{path}.scope.target_statute",
        code=code,
    )
    for name in ("exact_addresses", "address_prefixes"):
        addresses = _list(scope[name], path=f"{path}.scope.{name}", code=code)
        for index, address in enumerate(addresses):
            _validate_frozen_address(address, path=f"{path}.scope.{name}[{index}]")
    predicates = _list(scope["predicates"], path=f"{path}.scope.predicates", code=code)
    for index, predicate_value in enumerate(predicates):
        predicate_path = f"{path}.scope.predicates[{index}]"
        predicate = _mapping(
            predicate_value,
            path=predicate_path,
            fields=frozenset({"dimension", "includes"}),
            code=code,
        )
        _applicability_row(
            predicate["dimension"],
            predicate["includes"],
            path=predicate_path,
            dimension_code=code,
            species_code=code,
            canonical_code=code,
        )
    if type(scope["include_future_descendants"]) is not bool:
        _fail(code, f"{path}.scope.include_future_descendants", "value must be exact bool")
    source_preimage: bytes | None = None
    if event["source"] is not None:
        source_preimage = _validate_source_projection(
            event["source"],
            path=f"{path}.source",
            code=code,
        ).primitive_preimage
    intrinsic_event: dict[str, Primitive] = {}
    for name, item in event.items():
        if name != "event_id":
            intrinsic_event[name] = item
    return _TemporalEventFact(
        event_id=event_id,
        target_statute=target_statute,
        occurrence_root=_identity_hash(
            {
                "schema": _TEMPORAL_EVENT_OCCURRENCE_SCHEMA,
                "event": intrinsic_event,
            }
        ),
        projection_preimage=_canonical_bytes(event),
        source_preimage=source_preimage,
        binding_mode=binding_mode,
        group_id=group_id,
        selector=selector_fact,
    )


def _validate_operation_occurrence_predecessor(
    value: Primitive,
    *,
    path: str,
    code: TimelineOutputVerificationDisagreementCode,
) -> dict[str, Primitive] | None:
    if value is None:
        return None
    predecessor = _mapping(
        value,
        path=path,
        fields=frozenset({"source_statute_id", "target", "rule_id", "source_span"}),
        code=code,
    )
    source_statute_id = _text(
        predecessor["source_statute_id"],
        path=f"{path}.source_statute_id",
        code=code,
    )
    if not source_statute_id.strip() or source_statute_id != source_statute_id.strip():
        _fail(
            code,
            f"{path}.source_statute_id",
            "predecessor source statute id must be canonical nonblank text",
        )
    _validate_frozen_address(predecessor["target"], path=f"{path}.target")
    rule_id = _text(predecessor["rule_id"], path=f"{path}.rule_id", code=code)
    if not rule_id.strip() or rule_id != rule_id.strip():
        _fail(
            code,
            f"{path}.rule_id",
            "predecessor rule id must be canonical nonblank text",
        )
    span = _list(predecessor["source_span"], path=f"{path}.source_span", code=code)
    if len(span) != 2:
        _fail(
            code,
            f"{path}.source_span",
            "predecessor source span must be a pair",
        )
    start = _integer(span[0], path=f"{path}.source_span[0]", code=code)
    end = _integer(span[1], path=f"{path}.source_span[1]", code=code)
    if start < 0 or end <= start:
        _fail(
            code,
            f"{path}.source_span",
            "predecessor source span must be nonnegative, nonempty, and half-open",
        )
    return predecessor


def _validate_operation_occurrence_derivation(
    value: Primitive,
    *,
    path: str,
    code: TimelineOutputVerificationDisagreementCode,
) -> dict[str, Primitive] | None:
    if value is None:
        return None
    derivation = _mapping(
        value,
        path=path,
        fields=frozenset({"relation_kind", "parent_admitted_occurrence_root"}),
        code=code,
    )
    if derivation["relation_kind"] != "derived_from_admitted_parent_occurrence":
        _fail(
            code,
            f"{path}.relation_kind",
            "occurrence derivation kind is not closed",
        )
    _root(
        derivation["parent_admitted_occurrence_root"],
        path=f"{path}.parent_admitted_occurrence_root",
        code=code,
    )
    return derivation


def _validate_unresolved_operation_effect_body(
    value: Primitive,
    *,
    path: str,
    code: TimelineOutputVerificationDisagreementCode,
) -> dict[str, Primitive]:
    body = _mapping(value, path=path, code=code)
    required_fields = frozenset(
        {
            "action",
            "target",
            "payload_digest",
            "anchor",
            "destination",
            "move_destination",
            "applicability",
            "effective",
            "enacted",
            "expires",
            "expires_original",
            "commencement_source",
            "authority_layer",
            "legal_status",
            "branch_id",
            "scenario_id",
            "text_patch_digest",
            "text_split_digest",
            "parameter_update_digest",
        }
    )
    optional_fields = frozenset({"insert_order", "range_migration_digest"})
    if not required_fields.issubset(body) or not frozenset(body).issubset(required_fields | optional_fields):
        _fail(code, path, "unresolved effect body fields are not exact")
    action = _closed_text(
        body["action"],
        allowed=_REPLAY_ACTIONS,
        path=f"{path}.action",
        code=code,
    )
    _validate_frozen_address(body["target"], path=f"{path}.target")
    for name in ("anchor", "destination", "move_destination"):
        address = body[name]
        if address is not None:
            _validate_frozen_address(address, path=f"{path}.{name}")
    for name in (
        "payload_digest",
        "effective",
        "enacted",
        "expires",
        "expires_original",
        "commencement_source",
        "authority_layer",
        "legal_status",
        "branch_id",
        "scenario_id",
        "text_patch_digest",
        "text_split_digest",
        "parameter_update_digest",
    ):
        _text(body[name], path=f"{path}.{name}", code=code)
    _closed_text(
        body["authority_layer"],
        allowed=_AUTHORITY_LAYERS,
        path=f"{path}.authority_layer",
        code=code,
    )
    _closed_text(
        body["legal_status"],
        allowed=_LEGAL_STATUSES,
        path=f"{path}.legal_status",
        code=code,
    )
    for name in (
        "payload_digest",
        "text_patch_digest",
        "text_split_digest",
        "parameter_update_digest",
    ):
        digest = body[name]
        if digest:
            _root(digest, path=f"{path}.{name}", code=code)
    for name in optional_fields:
        if name in body and not _text(body[name], path=f"{path}.{name}", code=code):
            _fail(
                code,
                f"{path}.{name}",
                "optional effect field must be non-empty",
            )
    insert_order_present = "insert_order" in body
    if insert_order_present and body["insert_order"] not in {
        "sorted_family",
        "before_anchor",
        "after_anchor",
    }:
        _fail(code, f"{path}.insert_order", "insert order is not closed")
    range_migration_present = "range_migration_digest" in body
    if range_migration_present:
        _root(
            body["range_migration_digest"],
            path=f"{path}.range_migration_digest",
            code=code,
        )
    anchor_present = body["anchor"] is not None
    destination_present = body["destination"] is not None
    text_patch_present = body["text_patch_digest"] != ""
    text_split_present = body["text_split_digest"] != ""
    if action != "insert":
        if anchor_present:
            _fail(code, f"{path}.anchor", "anchor is outside its action variant")
        if insert_order_present:
            _fail(
                code,
                f"{path}.insert_order",
                "insertion order is outside its action variant",
            )
    if action not in {"renumber", "move"} and destination_present:
        _fail(
            code,
            f"{path}.destination",
            "destination is outside its action variant",
        )
    if action == "move" and not destination_present:
        _fail(
            code,
            f"{path}.destination",
            "move action variant requires a destination",
        )
    if action != "renumber" and text_split_present:
        _fail(
            code,
            f"{path}.text_split_digest",
            "text split is outside its action variant",
        )
    if action not in {"replace", "text_patch"} and text_patch_present:
        _fail(
            code,
            f"{path}.text_patch_digest",
            "text patch is outside its action variant",
        )
    if action != "renumber" and range_migration_present:
        _fail(
            code,
            f"{path}.range_migration_digest",
            "range migration is outside its action variant",
        )
    if range_migration_present and not destination_present:
        _fail(
            code,
            f"{path}.destination",
            "range migration action variant requires a destination",
        )
    if range_migration_present and text_split_present:
        _fail(
            code,
            f"{path}.range_migration_digest",
            "range migration and text split variants are mutually exclusive",
        )
    applicability = _list(body["applicability"], path=f"{path}.applicability", code=code)
    applicability_rows: list[tuple[str, tuple[str, ...]]] = []
    for index, predicate_value in enumerate(applicability):
        predicate_path = f"{path}.applicability[{index}]"
        predicate = _mapping(
            predicate_value,
            path=predicate_path,
            fields=frozenset({"dimension", "includes"}),
            code=code,
        )
        applicability_rows.append(
            _applicability_row(
                predicate["dimension"],
                predicate["includes"],
                path=predicate_path,
                dimension_code=code,
                species_code=code,
                canonical_code=code,
            )
        )
    _require_sorted_applicability_population(
        applicability_rows,
        path=f"{path}.applicability",
        code=TimelineOutputVerificationDisagreementCode.CANONICAL_ENCODING,
    )
    return body


def _validate_selected_operation_identity(
    value: Primitive,
    *,
    path: str,
    code: TimelineOutputVerificationDisagreementCode,
) -> _DerivedSelectedOperationIdentity:
    identity = _mapping(
        value,
        path=path,
        fields=frozenset(
            {
                "identity_schema",
                "occurrence_preimage",
                "occurrence_id",
                "residual_codes",
            }
        ),
        code=code,
    )
    if identity["identity_schema"] != _OPERATION_IDENTITY_SCHEMA:
        _fail(
            code,
            f"{path}.identity_schema",
            "operation identity schema is incorrect",
        )
    preimage_path = f"{path}.occurrence_preimage"
    preimage = _mapping(
        identity["occurrence_preimage"],
        path=preimage_path,
        fields=frozenset(
            {
                "variant",
                "effect_id",
                "source_unit_id",
                "source_artifact_id",
                "source_span",
                "source_quote_hash",
                "effective",
                "atomic_group_id",
                "predecessor",
                "derivation",
                "effect_body",
            }
        ),
        code=code,
    )
    variant = _closed_text(
        preimage["variant"],
        allowed=frozenset({"resolved", "unresolved"}),
        path=f"{preimage_path}.variant",
        code=code,
    )
    effect_id = _text(preimage["effect_id"], path=f"{preimage_path}.effect_id", code=code)
    if effect_id:
        _root(effect_id, path=f"{preimage_path}.effect_id", code=code)
    source_unit_id = _text(
        preimage["source_unit_id"],
        path=f"{preimage_path}.source_unit_id",
        code=code,
    )
    source_artifact_id = _text(
        preimage["source_artifact_id"],
        path=f"{preimage_path}.source_artifact_id",
        code=code,
    )
    source_quote_hash = _text(
        preimage["source_quote_hash"],
        path=f"{preimage_path}.source_quote_hash",
        code=code,
    )
    effective = _text(
        preimage["effective"],
        path=f"{preimage_path}.effective",
        code=code,
    )
    atomic_group_id = _text(
        preimage["atomic_group_id"],
        path=f"{preimage_path}.atomic_group_id",
        code=code,
    )
    source_span_value = preimage["source_span"]
    source_span: tuple[int, int] | None = None
    if source_span_value is not None:
        span = _list(
            source_span_value,
            path=f"{preimage_path}.source_span",
            code=code,
        )
        if len(span) != 2:
            _fail(
                code,
                f"{preimage_path}.source_span",
                "operation source span must contain two coordinates",
            )
        source_span = (
            _integer(span[0], path=f"{preimage_path}.source_span[0]", code=code),
            _integer(span[1], path=f"{preimage_path}.source_span[1]", code=code),
        )
    predecessor = _validate_operation_occurrence_predecessor(
        preimage["predecessor"],
        path=f"{preimage_path}.predecessor",
        code=code,
    )
    derivation = _validate_operation_occurrence_derivation(
        preimage["derivation"],
        path=f"{preimage_path}.derivation",
        code=code,
    )
    derivation_parent_root = (
        None
        if derivation is None
        else _text(
            derivation["parent_admitted_occurrence_root"],
            path=f"{preimage_path}.derivation.parent_admitted_occurrence_root",
            code=code,
        )
    )
    effect_body_value = preimage["effect_body"]
    effect_body: dict[str, Primitive] | None = None
    if effect_body_value is not None:
        effect_body = _validate_unresolved_operation_effect_body(
            effect_body_value,
            path=f"{preimage_path}.effect_body",
            code=code,
        )
    if (not effect_id) != (effect_body is not None):
        _fail(
            code,
            f"{preimage_path}.effect_body",
            "effect body must occur exactly when the effect id is missing",
        )

    producer_preimage: dict[str, Primitive] = {
        "effect_id": effect_id,
        "source_unit_id": source_unit_id,
        "source_artifact_id": source_artifact_id,
        "source_span": source_span_value,
        "source_quote_hash": source_quote_hash,
        "effective": effective,
        "atomic_group_id": atomic_group_id,
        "predecessor": predecessor,
    }
    if effect_body is not None:
        producer_preimage["effect_body"] = effect_body
    if derivation is not None:
        producer_preimage["derivation"] = derivation

    residual_codes: list[str] = []
    if not effect_id:
        residual_codes.append("occurrence_effect_id_missing")
    if not source_unit_id.strip():
        residual_codes.append("occurrence_source_unit_missing")
    if not effective.strip():
        residual_codes.append("occurrence_effect_moment_missing")
    if source_span is None:
        residual_codes.append("occurrence_source_anchor_missing")
    derived_residual_codes = tuple(sorted(residual_codes))
    derived_variant = "resolved" if not derived_residual_codes else "unresolved"
    if variant != derived_variant:
        _fail(
            code,
            f"{preimage_path}.variant",
            "occurrence preimage variant disagrees with its blockers",
        )
    derived_occurrence_id = (
        _operation_identity_domain_root("occurrence", producer_preimage) if variant == "resolved" else None
    )
    declared_occurrence_id = _optional_root(identity["occurrence_id"], path=f"{path}.occurrence_id", code=code)
    if declared_occurrence_id != derived_occurrence_id:
        _fail(
            code,
            f"{path}.occurrence_id",
            "occurrence id does not derive from the closed preimage variant",
        )
    declared_residual_codes = _closed_text_list(
        identity["residual_codes"],
        path=f"{path}.residual_codes",
        code=code,
        unique=True,
    )
    if declared_residual_codes != derived_residual_codes:
        _fail(
            code,
            f"{path}.residual_codes",
            "intrinsic occurrence blockers do not derive from the closed preimage variant",
        )
    return _DerivedSelectedOperationIdentity(
        effect_id=effect_id,
        occurrence_id=derived_occurrence_id,
        producer_occurrence_preimage=_canonical_bytes(producer_preimage),
        residual_codes=derived_residual_codes,
        source_unit_id=source_unit_id,
        source_artifact_id=source_artifact_id,
        source_span=source_span,
        source_quote_hash=source_quote_hash,
        effective=effective,
        atomic_group_id=atomic_group_id,
        derivation_parent_root=derivation_parent_root,
        effect_body=(_canonical_bytes(effect_body) if effect_body is not None else None),
    )


def _validate_standalone_planning_inputs(
    value: Primitive,
    *,
    producers: tuple[_ProducerFact, ...],
) -> tuple[_StandalonePlanningInputFact, ...]:
    code = TimelineOutputVerificationDisagreementCode.PLANNING_INPUT
    relation = _mapping(
        value,
        path="account.standalone_planning_inputs",
        fields=frozenset(
            {
                "schema",
                "temporal_event_population",
                "planning_inputs",
                "population_root",
            }
        ),
        code=code,
    )
    if relation["schema"] != _STANDALONE_PLANNING_INPUT_SCHEMA:
        _fail(
            TimelineOutputVerificationDisagreementCode.SCHEMA_PROFILE,
            "account.standalone_planning_inputs.schema",
            "standalone planning-input schema is incorrect",
        )
    planning_values = _list(
        relation["planning_inputs"],
        path="account.standalone_planning_inputs.planning_inputs",
        code=code,
    )
    _require_sorted(
        planning_values,
        path="account.standalone_planning_inputs.planning_inputs",
    )
    expected_empty_root = _identity_hash(
        {
            "schema": _STANDALONE_PLANNING_INPUT_ROW_SCHEMA + ".population",
            "planning_input_roots": [],
        }
    )
    if not planning_values:
        if relation["temporal_event_population"] is not None:
            _fail(
                code,
                "account.standalone_planning_inputs.temporal_event_population",
                "empty planning relation must not claim an event population",
            )
        if relation["population_root"] != expected_empty_root:
            _fail(
                code,
                "account.standalone_planning_inputs.population_root",
                "empty planning-input population root does not reconstruct",
            )
        return ()

    temporal_population = _mapping(
        relation["temporal_event_population"],
        path="account.standalone_planning_inputs.temporal_event_population",
        fields=frozenset({"population_root", "events"}),
        code=code,
    )
    temporal_population_root = _root(
        temporal_population["population_root"],
        path=("account.standalone_planning_inputs.temporal_event_population.population_root"),
        code=code,
    )
    event_values = _list(
        temporal_population["events"],
        path="account.standalone_planning_inputs.temporal_event_population.events",
        code=code,
    )
    producer_by_root = {producer.producer_root: producer for producer in producers}
    event_facts: list[_TemporalEventFact] = []
    event_producer_roots: list[str] = []
    event_input_root: str | None = None
    for coordinate, event_value in enumerate(event_values):
        event_path = f"account.standalone_planning_inputs.temporal_event_population.events[{coordinate}]"
        event_row = _mapping(
            event_value,
            path=event_path,
            fields=frozenset(
                {
                    "input_occurrence",
                    "event_producer_root",
                    "event_occurrence_root",
                    "event",
                }
            ),
            code=code,
        )
        input_root, observed_coordinate = _input_occurrence(
            event_row["input_occurrence"],
            path=f"{event_path}.input_occurrence",
            expected_kind="temporal_event",
            code=code,
        )
        # Exact species: both operands are _integer-validated or checker-computed ints.
        if observed_coordinate != coordinate:
            _fail(code, f"{event_path}.input_occurrence", "ordered event occurrence coordinate is not exact")
        if event_input_root is None:
            event_input_root = input_root
        elif event_input_root != input_root:
            _fail(
                code,
                f"{event_path}.input_occurrence.input_account_root",
                "ordered events do not share one input account",
            )
        event_producer_root = _root(
            event_row["event_producer_root"],
            path=f"{event_path}.event_producer_root",
            code=code,
        )
        event_occurrence_root = _root(
            event_row["event_occurrence_root"],
            path=f"{event_path}.event_occurrence_root",
            code=code,
        )
        if event_producer_root not in producer_by_root:
            _fail(code, f"{event_path}.event_producer_root", "ordered event producer is not declared")
        producer = producer_by_root[event_producer_root]
        if (
            producer.variant != "temporal_event"
            or producer.input_occurrence_root != input_root
            # Exact species: both operands are _integer-validated or checker-computed ints.
            or producer.occurrence_coordinate != coordinate
            or producer.primary_fact_root != event_occurrence_root
        ):
            _fail(code, event_path, "ordered event does not rejoin its declared occurrence")
        event_fact = _validate_temporal_event_projection(
            event_row["event"],
            path=f"{event_path}.event",
            code=code,
        )
        if event_fact.occurrence_root != event_occurrence_root:
            _fail(code, f"{event_path}.event", "event occurrence root does not reconstruct from the full projection")
        event_facts.append(event_fact)
        event_producer_roots.append(event_producer_root)
    declared_event_producers = tuple(producer for producer in producers if producer.variant == "temporal_event")
    if len(event_producer_roots) != len(set(event_producer_roots)) or set(event_producer_roots) != {
        producer.producer_root for producer in declared_event_producers
    }:
        _fail(
            code,
            "account.standalone_planning_inputs.temporal_event_population.events",
            "ordered events and declared event producers are not bijective",
        )
    expected_temporal_root = _identity_hash(
        {
            "schema": _ORDERED_TEMPORAL_EVENT_SCHEMA,
            "rows": [
                _decode(
                    event_fact.projection_preimage,
                    path=("account.standalone_planning_inputs.temporal_event_population.event_projection"),
                )
                for event_fact in event_facts
            ],
        }
    )
    if temporal_population_root != expected_temporal_root:
        _fail(
            code,
            "account.standalone_planning_inputs.temporal_event_population.population_root",
            "ordered temporal-event population root does not reconstruct",
        )

    planning_facts: list[_StandalonePlanningInputFact] = []
    planning_roots: list[str] = []
    for index, planning_value in enumerate(planning_values):
        path = f"account.standalone_planning_inputs.planning_inputs[{index}]"
        planning = _mapping(
            planning_value,
            path=path,
            fields=frozenset(
                {
                    "planning_input_root",
                    "schema",
                    "event_occurrence_coordinate",
                    "event_producer_root",
                    "event_occurrence_root",
                    "temporal_event_population_root",
                    "base_statute_id",
                    "target_statute",
                    "planning_policy_id",
                    "authority_binding",
                }
            ),
            code=code,
        )
        if planning["schema"] != _STANDALONE_PLANNING_INPUT_ROW_SCHEMA:
            _fail(
                TimelineOutputVerificationDisagreementCode.SCHEMA_PROFILE,
                f"{path}.schema",
                "standalone planning-input row schema is incorrect",
            )
        planning_input_root = _root(
            planning["planning_input_root"],
            path=f"{path}.planning_input_root",
            code=code,
        )
        event_coordinate = _integer(
            planning["event_occurrence_coordinate"],
            path=f"{path}.event_occurrence_coordinate",
            code=code,
        )
        if event_coordinate >= len(event_facts):
            _fail(code, f"{path}.event_occurrence_coordinate", "planning input names an absent event coordinate")
        event_fact = event_facts[event_coordinate]
        event_producer_root = _root(
            planning["event_producer_root"],
            path=f"{path}.event_producer_root",
            code=code,
        )
        if event_producer_root != event_producer_roots[event_coordinate]:
            _fail(code, f"{path}.event_producer_root", "planning input does not rejoin its ordered event")
        event_occurrence_root = _root(
            planning["event_occurrence_root"],
            path=f"{path}.event_occurrence_root",
            code=code,
        )
        if event_occurrence_root != event_fact.occurrence_root:
            _fail(code, f"{path}.event_occurrence_root", "planning event occurrence root is not exact")
        request_population_root = _root(
            planning["temporal_event_population_root"],
            path=f"{path}.temporal_event_population_root",
            code=code,
        )
        if request_population_root != temporal_population_root:
            _fail(
                code,
                f"{path}.temporal_event_population_root",
                "request event population root differs from the reconstructed population",
            )
        base_statute_id = _text(
            planning["base_statute_id"],
            path=f"{path}.base_statute_id",
            code=code,
        )
        target_statute = _text(
            planning["target_statute"],
            path=f"{path}.target_statute",
            code=code,
        )
        if not base_statute_id or target_statute != base_statute_id or event_fact.target_statute != target_statute:
            _fail(code, path, "planning target is not the exact input and event statute")
        if planning["planning_policy_id"] != _STANDALONE_PLANNING_POLICY:
            _fail(code, f"{path}.planning_policy_id", "standalone planning policy is incorrect")
        if event_fact.binding_mode != "scope_standalone":
            _fail(code, path, "planning input event is not scope-standalone")
        authority = _mapping(
            planning["authority_binding"],
            path=f"{path}.authority_binding",
            code=code,
        )
        if "variant" not in authority:
            _fail(code, f"{path}.authority_binding", "authority binding omits its variant")
        authority_variant = _text(
            authority["variant"],
            path=f"{path}.authority_binding.variant",
            code=code,
        )
        if authority_variant == "operationless":
            if frozenset(authority) != frozenset({"variant"}):
                _fail(code, f"{path}.authority_binding", "operationless authority carries copied fields")
        elif authority_variant == "selected_operation":
            if frozenset(authority) != frozenset({"variant", "selected_operation"}):
                _fail(code, f"{path}.authority_binding", "selected-operation authority fields are not exact")
            if event_fact.source_preimage is not None:
                _fail(code, f"{path}.authority_binding", "selected-operation event must not carry its own source")
            selected_path = f"{path}.authority_binding.selected_operation"
            selected = _mapping(
                authority["selected_operation"],
                path=selected_path,
                fields=frozenset(
                    {
                        "input_occurrence",
                        "producer_root",
                        "operation_occurrence_root",
                        "operation_identity",
                        "op_id",
                        "group_id",
                        "source",
                        "selector_or_group",
                        "branch_context",
                    }
                ),
                code=code,
            )
            operation_input_root, operation_coordinate = _input_occurrence(
                selected["input_occurrence"],
                path=f"{selected_path}.input_occurrence",
                expected_kind="operation_row",
                code=code,
            )
            if event_input_root is None or operation_input_root != event_input_root:
                _fail(
                    code,
                    f"{selected_path}.input_occurrence.input_account_root",
                    "selected operation and event do not share the input account",
                )
            operation_producer_root = _root(
                selected["producer_root"],
                path=f"{selected_path}.producer_root",
                code=code,
            )
            operation_occurrence_root = _root(
                selected["operation_occurrence_root"],
                path=f"{selected_path}.operation_occurrence_root",
                code=code,
            )
            derived_identity = _validate_selected_operation_identity(
                selected["operation_identity"],
                path=f"{selected_path}.operation_identity",
                code=code,
            )
            reconstructed_identity: dict[str, Primitive] = {
                "identity_schema": _OPERATION_IDENTITY_SCHEMA,
                "effect_id": derived_identity.effect_id,
                "occurrence_id": derived_identity.occurrence_id,
                "occurrence_preimage": _decode(
                    derived_identity.producer_occurrence_preimage,
                    path=(f"{selected_path}.operation_identity.derived_occurrence_preimage"),
                ),
                "residual_codes": list(derived_identity.residual_codes),
            }
            expected_operation_root = _identity_hash(
                {
                    "schema": _OPERATION_OCCURRENCE_SCHEMA,
                    "identity": reconstructed_identity,
                }
            )
            if operation_occurrence_root != expected_operation_root:
                _fail(
                    code,
                    f"{selected_path}.operation_identity",
                    "operation identity does not reconstruct its declared occurrence",
                )
            if operation_producer_root not in producer_by_root:
                _fail(code, f"{selected_path}.producer_root", "selected operation producer is not declared")
            operation_producer = producer_by_root[operation_producer_root]
            if (
                operation_producer.variant != "operation"
                or operation_producer.input_occurrence_root != operation_input_root
                # Exact species: both operands are _integer-validated or checker-computed ints.
                or operation_producer.occurrence_coordinate != operation_coordinate
                or operation_producer.primary_fact_root != operation_occurrence_root
            ):
                _fail(code, selected_path, "selected operation does not rejoin its declared occurrence")
            derivation_parent_root = derived_identity.derivation_parent_root
            if derivation_parent_root is not None:
                matching_derivation_parents = tuple(
                    producer
                    for producer in producers
                    if producer.variant == "operation"
                    and producer.primary_fact_root == derivation_parent_root
                    and producer.producer_root != operation_producer_root
                )
                if len(matching_derivation_parents) != 1:
                    _fail(
                        code,
                        (f"{selected_path}.operation_identity.occurrence_preimage.derivation"),
                        "occurrence derivation does not rejoin one declared parent",
                    )
            operation_id = _text(selected["op_id"], path=f"{selected_path}.op_id", code=code)
            if not operation_id:
                _fail(code, f"{selected_path}.op_id", "selected operation id is empty")
            operation_group_id = _optional_text_value(
                selected["group_id"],
                path=f"{selected_path}.group_id",
                code=code,
            )
            source_fact = _validate_source_projection(
                selected["source"],
                path=f"{selected_path}.source",
                code=code,
            )
            effect_body = derived_identity.effect_body
            if effect_body is not None:
                decoded_effect_body = _mapping(
                    _decode(
                        effect_body,
                        path=(f"{selected_path}.operation_identity.derived_effect_body"),
                    ),
                    path=(f"{selected_path}.operation_identity.derived_effect_body"),
                    code=code,
                )
                source_projection = _mapping(
                    selected["source"],
                    path=f"{selected_path}.source",
                    code=code,
                )
                for source_name in (
                    "effective",
                    "enacted",
                    "expires",
                    "expires_original",
                    "commencement_source",
                    "authority_layer",
                    "legal_status",
                    "branch_id",
                    "scenario_id",
                ):
                    if not _same_primitive(decoded_effect_body[source_name], source_projection[source_name]):
                        _fail(
                            code,
                            (f"{selected_path}.operation_identity.occurrence_preimage.effect_body.{source_name}"),
                            "unresolved effect source fact does not rejoin the selected source",
                        )
            if (
                derived_identity.source_unit_id != source_fact.statute_id
                or derived_identity.source_artifact_id != source_fact.source_artifact_id
                or derived_identity.source_span != source_fact.source_span
                or derived_identity.source_quote_hash != source_fact.source_quote_hash
                or derived_identity.effective != source_fact.effective
                or derived_identity.atomic_group_id != (operation_group_id or "")
            ):
                _fail(
                    code,
                    selected_path,
                    "selected operation source does not match its identity derivations",
                )
            branch = _mapping(
                selected["branch_context"],
                path=f"{selected_path}.branch_context",
                fields=frozenset({"authority_layer", "legal_status", "branch_id", "scenario_id"}),
                code=code,
            )
            expected_branch: dict[str, Primitive] = {
                "authority_layer": source_fact.authority_layer,
                "legal_status": source_fact.legal_status,
                "branch_id": source_fact.branch_id,
                "scenario_id": source_fact.scenario_id,
            }
            if not _same_primitive(branch, expected_branch):
                _fail(code, f"{selected_path}.branch_context", "branch context is not exactly source-derived")
            correspondence = _mapping(
                selected["selector_or_group"],
                path=f"{selected_path}.selector_or_group",
                code=code,
            )
            if event_fact.selector is not None:
                selector = event_fact.selector
                expected_correspondence: dict[str, Primitive] = {
                    "variant": "selector",
                    "source_statute": selector.source_statute,
                    "operation_id": selector.operation_id,
                    "supersedes_group_id": selector.supersedes_group_id,
                }
                if (
                    not _same_primitive(correspondence, expected_correspondence)
                    or operation_id != selector.operation_id
                    or source_fact.statute_id != selector.source_statute
                ):
                    _fail(
                        code,
                        f"{selected_path}.selector_or_group",
                        "selected operation does not correspond to the exact event selector",
                    )
            else:
                expected_correspondence = {
                    "variant": "group",
                    "group_id": event_fact.group_id,
                }
                if (
                    not event_fact.group_id
                    or not _same_primitive(correspondence, expected_correspondence)
                    or operation_group_id != event_fact.group_id
                ):
                    _fail(
                        code,
                        f"{selected_path}.selector_or_group",
                        "selected operation does not correspond to the exact event group",
                    )
        else:
            _fail(code, f"{path}.authority_binding.variant", "authority binding variant is not closed")
        body: dict[str, Primitive] = {name: item for name, item in planning.items() if name != "planning_input_root"}
        if planning_input_root != _identity_hash(body):
            _fail(code, f"{path}.planning_input_root", "planning-input root does not independently reconstruct")
        planning_roots.append(planning_input_root)
        planning_facts.append(
            _StandalonePlanningInputFact(
                planning_input_root=planning_input_root,
                event_id=event_fact.event_id,
                event_producer_root=event_producer_root,
                event_occurrence_coordinate=event_coordinate,
                target_statute=target_statute,
                temporal_event_population_root=temporal_population_root,
                variant=authority_variant,
            )
        )
    if len(planning_roots) != len(set(planning_roots)) or len(
        {fact.event_producer_root for fact in planning_facts}
    ) != len(planning_facts):
        _fail(
            code,
            "account.standalone_planning_inputs.planning_inputs",
            "planning inputs must be unique by root and event producer",
        )
    expected_population_root = _identity_hash(
        {
            "schema": _STANDALONE_PLANNING_INPUT_ROW_SCHEMA + ".population",
            "planning_input_roots": sorted(planning_roots),
        }
    )
    if relation["population_root"] != expected_population_root:
        _fail(
            code,
            "account.standalone_planning_inputs.population_root",
            "planning-input population root does not reconstruct",
        )
    return tuple(planning_facts)


def _validate_standalone_planning_input_reference(
    value: Primitive,
    *,
    path: str,
    planning_inputs: tuple[_StandalonePlanningInputFact, ...],
    code: TimelineOutputVerificationDisagreementCode,
) -> _StandalonePlanningInputFact:
    reference = _mapping(
        value,
        path=path,
        fields=frozenset({"variant", "planning_input_root"}),
        code=code,
    )
    if reference["variant"] != "standalone_planning_input_reference":
        _fail(code, f"{path}.variant", "standalone planning-input reference is not closed")
    planning_input_root = _root(
        reference["planning_input_root"],
        path=f"{path}.planning_input_root",
        code=code,
    )
    matches = tuple(
        planning_input
        for planning_input in planning_inputs
        if planning_input.planning_input_root == planning_input_root
    )
    if len(matches) != 1:
        _fail(code, f"{path}.planning_input_root", "reference does not rejoin one canonical planning input")
    (match,) = matches
    return match


def _validate_standalone_request(
    value: Primitive,
    *,
    path: str,
    planning_inputs: tuple[_StandalonePlanningInputFact, ...],
) -> _StandaloneRequestFact:
    code = TimelineOutputVerificationDisagreementCode.RESIDUAL_ACCOUNTING
    request = _mapping(
        value,
        path=path,
        fields=frozenset({"planning_input_root", "timeline_snapshots"}),
        code=code,
    )
    planning_input_root = _root(
        request["planning_input_root"],
        path=f"{path}.planning_input_root",
        code=code,
    )
    matching_inputs = tuple(
        planning_input
        for planning_input in planning_inputs
        if planning_input.planning_input_root == planning_input_root
    )
    if len(matching_inputs) != 1:
        _fail(code, f"{path}.planning_input_root", "request does not rejoin one canonical planning input")
    planning_input = matching_inputs[0]
    snapshots_value = _list(
        request["timeline_snapshots"],
        path=f"{path}.timeline_snapshots",
        code=code,
    )
    snapshot_facts: list[_SnapshotFact] = []
    address_keys: list[bytes] = []
    output_ids: set[str] = set()
    for index, snapshot_value in enumerate(snapshots_value):
        snapshot_path = f"{path}.timeline_snapshots[{index}]"
        snapshot = _mapping(
            snapshot_value,
            path=snapshot_path,
            fields=frozenset({"address", "outputs"}),
            code=code,
        )
        address = _validate_frozen_address(snapshot["address"], path=f"{snapshot_path}.address")
        address_preimage = _canonical_bytes(address)
        if address_preimage in address_keys:
            _fail(code, f"{snapshot_path}.address", "snapshot addresses must be unique")
        address_keys.append(address_preimage)
        outputs = _list(snapshot["outputs"], path=f"{snapshot_path}.outputs", code=code)
        output_pairs: list[_SnapshotOutputFact] = []
        for output_index, output_value in enumerate(outputs):
            output_path = f"{snapshot_path}.outputs[{output_index}]"
            output = _mapping(
                output_value,
                path=output_path,
                fields=frozenset({"output_occurrence_id", "version_commitment", "output_role"}),
                code=code,
            )
            output_id = _root(output["output_occurrence_id"], path=f"{output_path}.output_occurrence_id", code=code)
            commitment = _root(output["version_commitment"], path=f"{output_path}.version_commitment", code=code)
            role = _closed_text(
                output["output_role"],
                allowed=frozenset(_ROLE_SUBJECT_VARIANT),
                path=f"{output_path}.output_role",
                code=code,
            )
            if output_id in output_ids:
                _fail(code, output_path, "snapshot output identity or role is invalid")
            output_ids.add(output_id)
            output_pairs.append(
                _SnapshotOutputFact(
                    output_occurrence_id=output_id,
                    version_commitment=commitment,
                    output_role=role,
                )
            )
        snapshot_facts.append(
            _SnapshotFact(
                address_preimage=address_preimage,
                outputs=tuple(output_pairs),
            )
        )
    if address_keys != sorted(address_keys):
        _fail(code, f"{path}.timeline_snapshots", "snapshots are not in address order")
    return _StandaloneRequestFact(
        planning_input_root=planning_input_root,
        event_id=planning_input.event_id,
        event_producer_root=planning_input.event_producer_root,
        target_statute=planning_input.target_statute,
        snapshots=tuple(snapshot_facts),
    )


def _validate_address_outcomes(
    value: Primitive,
    *,
    path: str,
    outcome_variant: str,
) -> tuple[_AddressOutcomeFact, ...]:
    code = TimelineOutputVerificationDisagreementCode.RESIDUAL_ACCOUNTING
    values = _list(value, path=path, code=code)
    facts: list[_AddressOutcomeFact] = []
    address_keys: list[bytes] = []
    allowed = {
        "StandaloneEventAddressWrites",
        "StandaloneEventAddressNoWrite",
        "StandaloneEventAddressWithheld",
        "StandaloneEventAddressUnavailable",
    }
    if outcome_variant != "StandaloneEventWriteBatch":
        allowed.remove("StandaloneEventAddressWrites")
    for index, outcome_value in enumerate(values):
        outcome_path = f"{path}[{index}]"
        outcome = _mapping(outcome_value, path=outcome_path, code=code)
        if "variant" not in outcome or "address" not in outcome:
            _fail(code, outcome_path, "address outcome omits common fields")
        variant = _text(outcome["variant"], path=f"{outcome_path}.variant", code=code)
        if variant not in allowed:
            _fail(code, f"{outcome_path}.variant", "address outcome variant is not admitted")
        expected_fields = (
            frozenset({"variant", "address", "write_count"})
            if variant == "StandaloneEventAddressWrites"
            else frozenset({"variant", "address", "reason"})
        )
        if frozenset(outcome) != expected_fields:
            _fail(code, outcome_path, "address outcome fields are not exact")
        address = _validate_frozen_address(outcome["address"], path=f"{outcome_path}.address")
        address_preimage = _canonical_bytes(address)
        if address_preimage in address_keys:
            _fail(code, f"{outcome_path}.address", "address outcomes must be unique")
        address_keys.append(address_preimage)
        write_count: int | None = None
        reason: str | None = None
        if variant == "StandaloneEventAddressWrites":
            write_count = _integer(
                outcome["write_count"],
                path=f"{outcome_path}.write_count",
                minimum=1,
                code=code,
            )
        else:
            reason = _text(outcome["reason"], path=f"{outcome_path}.reason", code=code)
            if reason not in _STANDALONE_REASONS:
                _fail(code, f"{outcome_path}.reason", "planning reason is not closed")
        facts.append(
            _AddressOutcomeFact(
                variant=variant,
                address_preimage=address_preimage,
                write_count=write_count,
                reason=reason,
            )
        )
    if address_keys != sorted(address_keys):
        _fail(code, path, "address outcomes are not in canonical address order")
    if outcome_variant == "StandaloneEventWithheld" and not any(
        fact.variant == "StandaloneEventAddressWithheld" for fact in facts
    ):
        _fail(code, path, "withheld terminal requires a withheld address outcome")
    return tuple(facts)


def _validate_standalone_writes(
    value: Primitive,
    *,
    path: str,
    request: _StandaloneRequestFact,
    address_outcomes: tuple[_AddressOutcomeFact, ...],
) -> tuple[_StandaloneWriteFact, ...]:
    code = TimelineOutputVerificationDisagreementCode.RESIDUAL_ACCOUNTING
    values = _list(value, path=path, code=code)
    if not values:
        _fail(code, path, "write batch must contain at least one write")
    snapshots_by_address = {snapshot.address_preimage: snapshot for snapshot in request.snapshots}
    facts: list[_StandaloneWriteFact] = []
    for index, write_value in enumerate(values):
        write_path = f"{path}[{index}]"
        write = _mapping(write_value, path=write_path, code=code)
        if "variant" not in write:
            _fail(code, write_path, "standalone write omits its variant")
        variant = _text(write["variant"], path=f"{write_path}.variant", code=code)
        common = {
            "variant",
            "address",
            "output_role",
            "successor_version_commitment",
            "planning_input_root",
        }
        if variant == "StandaloneEventReplaceVersion":
            common.update(
                {
                    "expected_predecessor_output_id",
                    "expected_predecessor_version_commitment",
                }
            )
        elif variant != "StandaloneEventAppendVersion":
            _fail(code, f"{write_path}.variant", "standalone write variant is not closed")
        if frozenset(write) != frozenset(common):
            _fail(code, write_path, "standalone write fields are not exact")
        planning_input_root = _root(
            write["planning_input_root"],
            path=f"{write_path}.planning_input_root",
            code=code,
        )
        if planning_input_root != request.planning_input_root:
            _fail(code, f"{write_path}.planning_input_root", "write planning input differs from request")
        address = _validate_frozen_address(write["address"], path=f"{write_path}.address")
        address_preimage = _canonical_bytes(address)
        if address_preimage not in snapshots_by_address:
            _fail(code, f"{write_path}.address", "write address is absent from request snapshots")
        role = _text(write["output_role"], path=f"{write_path}.output_role", code=code)
        if role not in _ROLE_SUBJECT_VARIANT or (
            variant == "StandaloneEventAppendVersion" and role != "temporal_event_output"
        ):
            _fail(code, f"{write_path}.output_role", "write output role is not admitted")
        successor_commitment = _root(
            write["successor_version_commitment"],
            path=f"{write_path}.successor_version_commitment",
            code=code,
        )
        predecessor_id: str | None = None
        predecessor_commitment: str | None = None
        if variant == "StandaloneEventReplaceVersion":
            predecessor_id = _root(
                write["expected_predecessor_output_id"],
                path=f"{write_path}.expected_predecessor_output_id",
                code=code,
            )
            predecessor_commitment = _root(
                write["expected_predecessor_version_commitment"],
                path=f"{write_path}.expected_predecessor_version_commitment",
                code=code,
            )
            matching_predecessors = tuple(
                output
                for output in snapshots_by_address[address_preimage].outputs
                if output.output_occurrence_id == predecessor_id
                and output.version_commitment == predecessor_commitment
                and output.output_role == role
            )
            if len(matching_predecessors) != 1 or predecessor_commitment == successor_commitment:
                _fail(code, write_path, "replacement does not rejoin its request predecessor")
        facts.append(
            _StandaloneWriteFact(
                variant=variant,
                address_preimage=address_preimage,
                planning_input_root=planning_input_root,
                output_role=role,
                successor_version_commitment=successor_commitment,
                predecessor_output_occurrence_id=predecessor_id,
                predecessor_version_commitment=predecessor_commitment,
            )
        )
    writes_by_address: dict[bytes, int] = {}
    for fact in facts:
        if fact.address_preimage not in writes_by_address:
            writes_by_address[fact.address_preimage] = 0
        writes_by_address[fact.address_preimage] += 1
    outcome_addresses = {outcome.address_preimage for outcome in address_outcomes}
    for outcome in address_outcomes:
        observed_count = (
            writes_by_address[outcome.address_preimage] if outcome.address_preimage in writes_by_address else 0
        )
        expected_count = outcome.write_count or 0
        # Exact species: both operands are _integer-validated or checker-computed ints.
        if observed_count != expected_count:
            _fail(
                code,
                path,
                "address outcome does not account for that exact address's writes",
            )
    if set(writes_by_address) != {
        outcome.address_preimage for outcome in address_outcomes if outcome.write_count is not None
    } or not set(writes_by_address).issubset(outcome_addresses):
        _fail(code, path, "writes and writing address outcomes are not bijective")
    return tuple(facts)


def _validate_candidate_state(value: Primitive, *, path: str) -> _CandidateStateFact:
    code = TimelineOutputVerificationDisagreementCode.RESIDUAL_ACCOUNTING
    state = _mapping(
        value,
        path=path,
        fields=frozenset(
            {
                "source_statute",
                "source_commitment",
                "content_commitment",
                "operation_sequence",
                "expires",
                "applicability",
                "replay_origin_commitment",
                "effective",
                "enacted",
                "variant_kind",
                "state_commitment",
            }
        ),
        code=code,
    )
    source_statute = _text(state["source_statute"], path=f"{path}.source_statute", code=code)
    source_root = _root(state["source_commitment"], path=f"{path}.source_commitment", code=code)
    content = _text(state["content_commitment"], path=f"{path}.content_commitment", code=code)
    sequence = _integer(
        state["operation_sequence"],
        path=f"{path}.operation_sequence",
        minimum=0,
        code=code,
    )
    expires = _text(state["expires"], path=f"{path}.expires", code=code)
    replay_root = _root(state["replay_origin_commitment"], path=f"{path}.replay_origin_commitment", code=code)
    effective = _text(state["effective"], path=f"{path}.effective", code=code)
    enacted = _text(state["enacted"], path=f"{path}.enacted", code=code)
    variant_kind = _closed_text(
        state["variant_kind"],
        allowed=_VERSION_VARIANT_KINDS,
        path=f"{path}.variant_kind",
        code=code,
    )
    if not content or not effective or not variant_kind:
        _fail(code, path, "candidate state required text is empty")
    applicability_values = _list(state["applicability"], path=f"{path}.applicability", code=code)
    applicability: list[Primitive] = []
    applicability_rows: list[tuple[str, tuple[str, ...]]] = []
    for index, row_value in enumerate(applicability_values):
        row_path = f"{path}.applicability[{index}]"
        row = _list(row_value, path=row_path, code=code)
        if len(row) != 2:
            _fail(code, row_path, "candidate applicability must be an exact pair")
        dimension, includes = _applicability_row(
            row[0],
            row[1],
            path=row_path,
            dimension_code=code,
            species_code=code,
            canonical_code=code,
        )
        applicability_rows.append((dimension, includes))
        applicability.append([dimension, list(includes)])
    _require_sorted_applicability_population(
        applicability_rows,
        path=f"{path}.applicability",
        code=code,
    )
    expected_root = _identity_hash(
        {
            "schema": _CANDIDATE_STATE_SCHEMA,
            "source_statute": source_statute,
            "source_commitment": source_root,
            "content_commitment": content,
            "operation_sequence": sequence,
            "expires": expires,
            "applicability": applicability,
            "replay_origin_commitment": replay_root,
            "effective": effective,
            "enacted": enacted,
            "variant_kind": variant_kind,
        }
    )
    state_root = _root(state["state_commitment"], path=f"{path}.state_commitment", code=code)
    if state_root != expected_root:
        _fail(code, f"{path}.state_commitment", "candidate state root does not recompute")
    return _CandidateStateFact(
        source_statute=source_statute,
        operation_sequence=sequence,
        effective=effective,
        enacted=enacted,
        variant_kind=variant_kind,
        state_commitment=state_root,
    )


def _validate_semantic_detail(
    value: Primitive,
    *,
    path: str,
    finding_kind: str,
) -> str:
    code = TimelineOutputVerificationDisagreementCode.RESIDUAL_ACCOUNTING
    detail = _mapping(value, path=path, code=code)
    if "variant" not in detail:
        _fail(code, path, "semantic detail omits its variant")
    variant = _text(detail["variant"], path=f"{path}.variant", code=code)
    if variant == "event_fact":
        if frozenset(detail) != frozenset({"variant", "event_id", "fact", "values"}):
            _fail(code, path, "event semantic-detail fields are not exact")
        event_id = _text(detail["event_id"], path=f"{path}.event_id", code=code)
        fact = _text(detail["fact"], path=f"{path}.fact", code=code)
        if not event_id or fact not in _EVENT_FACT_KIND or _EVENT_FACT_KIND[fact] != finding_kind:
            _fail(code, path, "event semantic detail does not correspond to finding kind")
        _closed_text_list(detail["values"], path=f"{path}.values", code=code)
        return event_id
    if variant == "expected_observed":
        if frozenset(detail) != frozenset({"variant", "event_id", "fact", "expected", "observed"}):
            _fail(code, path, "expected/observed detail fields are not exact")
        event_id = _text(detail["event_id"], path=f"{path}.event_id", code=code)
        fact = _text(detail["fact"], path=f"{path}.fact", code=code)
        _text(detail["expected"], path=f"{path}.expected", code=code)
        _text(detail["observed"], path=f"{path}.observed", code=code)
        if not event_id or fact not in _EXPECTED_OBSERVED_FACTS or finding_kind != "temporal_event_not_matched":
            _fail(code, path, "expected/observed detail does not correspond to finding kind")
        return event_id
    if variant != "candidate_selection_conflict":
        _fail(code, f"{path}.variant", "semantic-detail variant is not closed")
    if frozenset(detail) != frozenset(
        {
            "variant",
            "event_id",
            "conflict_kind",
            "candidate_count",
            "source_statutes",
            "operation_sequences",
            "effective",
            "enacted",
            "variant_kind",
            "candidate_states",
        }
    ):
        _fail(code, path, "candidate-selection detail fields are not exact")
    event_id = _text(detail["event_id"], path=f"{path}.event_id", code=code)
    conflict = _text(detail["conflict_kind"], path=f"{path}.conflict_kind", code=code)
    expected_kind = (
        "equal_rank_same_source_selection_conflict"
        if conflict == "same_source_equal_rank"
        else "cross_source_same_moment_selection_conflict"
        if conflict == "cross_source_same_moment"
        else ""
    )
    count = _integer(detail["candidate_count"], path=f"{path}.candidate_count", minimum=2, code=code)
    sources = _closed_text_list(detail["source_statutes"], path=f"{path}.source_statutes", code=code, unique=True)
    if not sources or any(not source for source in sources):
        _fail(code, f"{path}.source_statutes", "candidate source population is empty")
    sequence_values = _list(detail["operation_sequences"], path=f"{path}.operation_sequences", code=code)
    sequences = tuple(
        _integer(item, path=f"{path}.operation_sequences[{index}]", code=code)
        for index, item in enumerate(sequence_values)
    )
    # Exact species: both operands are _integer-validated or checker-computed ints.
    if sequences != tuple(sorted(set(sequences))):
        _fail(code, f"{path}.operation_sequences", "candidate sequences are not canonical")
    effective = _text(detail["effective"], path=f"{path}.effective", code=code)
    enacted = _text(detail["enacted"], path=f"{path}.enacted", code=code)
    variant_kind = _closed_text(
        detail["variant_kind"],
        allowed=_VERSION_VARIANT_KINDS,
        path=f"{path}.variant_kind",
        code=code,
    )
    state_values = _list(detail["candidate_states"], path=f"{path}.candidate_states", code=code)
    states = tuple(
        _validate_candidate_state(state, path=f"{path}.candidate_states[{index}]")
        for index, state in enumerate(state_values)
    )
    state_roots = tuple(state.state_commitment for state in states)
    if (
        not event_id
        or not variant_kind
        or expected_kind != finding_kind
        or len(states) != count
        or len(state_roots) != len(set(state_roots))
        or state_roots != tuple(sorted(state_roots))
        or sources != tuple(sorted({state.source_statute for state in states}))
        # Exact species: both operands are _integer-validated or checker-computed ints.
        or sequences != tuple(sorted({state.operation_sequence for state in states}))
        or any(
            state.effective != effective or state.enacted != enacted or state.variant_kind != variant_kind
            for state in states
        )
    ):
        _fail(code, path, "candidate-selection detail does not conserve its closed state population")
    return event_id


def _validate_residual_finding(value: Primitive, *, path: str) -> str:
    code = TimelineOutputVerificationDisagreementCode.RESIDUAL_ACCOUNTING
    finding = _mapping(
        value,
        path=path,
        fields=frozenset(
            {
                "kind",
                "address",
                "source_statute",
                "witness_event_ids",
                "witness_source_statutes",
                "witness_execution_dates",
                "semantic_detail",
            }
        ),
        code=code,
    )
    kind = _text(finding["kind"], path=f"{path}.kind", code=code)
    if finding["address"] is not None:
        _validate_frozen_address(finding["address"], path=f"{path}.address")
    _text(finding["source_statute"], path=f"{path}.source_statute", code=code)
    for field, unique in (
        ("witness_event_ids", False),
        ("witness_source_statutes", True),
        ("witness_execution_dates", True),
    ):
        _closed_text_list(
            finding[field],
            path=f"{path}.{field}",
            code=code,
            unique=unique,
        )
    return _validate_semantic_detail(
        finding["semantic_detail"],
        path=f"{path}.semantic_detail",
        finding_kind=kind,
    )


def _validate_writer_receipt_address_copies(
    value: Primitive,
    *,
    path: str,
) -> None:
    """Route a retained terminal receipt copy through the address recognizer."""

    code = TimelineOutputVerificationDisagreementCode.RESIDUAL_ACCOUNTING
    receipt = _mapping(
        value,
        path=path,
        fields=frozenset({"transformation", "coordinate_receipts"}),
        code=code,
    )
    transformation_path = f"{path}.transformation"
    transformation = _mapping(
        receipt["transformation"],
        path=transformation_path,
        code=code,
    )
    if "variant" not in transformation or "address" not in transformation:
        _fail(
            code,
            transformation_path,
            "retained transformation copy omits its address discriminator",
        )
    variant = _text(
        transformation["variant"],
        path=f"{transformation_path}.variant",
        code=code,
    )
    _validate_frozen_address(
        transformation["address"],
        path=f"{transformation_path}.address",
    )
    if variant == "origin_installation":
        if "preimage" not in transformation:
            _fail(
                code,
                transformation_path,
                "retained origin-installation copy omits its preimage",
            )
        preimage = _mapping(
            transformation["preimage"],
            path=f"{transformation_path}.preimage",
            fields=frozenset({"address", "outputs"}),
            code=code,
        )
        _validate_frozen_address(
            preimage["address"],
            path=f"{transformation_path}.preimage.address",
        )
    coordinates = _list(
        receipt["coordinate_receipts"],
        path=f"{path}.coordinate_receipts",
        code=code,
    )
    for index, coordinate_value in enumerate(coordinates):
        coordinate_path = f"{path}.coordinate_receipts[{index}]"
        coordinate = _mapping(
            coordinate_value,
            path=coordinate_path,
            fields=frozenset(
                {
                    "address",
                    "output_occurrence_id",
                    "version_commitment",
                    "before_coordinate",
                    "after_coordinate",
                }
            ),
            code=code,
        )
        _validate_frozen_address(
            coordinate["address"],
            path=f"{coordinate_path}.address",
        )


def _standalone_and_residuals(
    terminals_value: Primitive,
    residuals_value: Primitive,
    *,
    writer_receipts: tuple[_WriterReceiptFact, ...],
    planning_inputs: tuple[_StandalonePlanningInputFact, ...],
    produced: tuple[_ProducedFact, ...],
) -> tuple[int, int]:
    code = TimelineOutputVerificationDisagreementCode.RESIDUAL_ACCOUNTING
    terminals_row = _mapping(
        terminals_value,
        path="account.standalone_event_terminals",
        fields=frozenset({"schema", "terminals"}),
        code=code,
    )
    if terminals_row["schema"] != _STANDALONE_TERMINAL_SCHEMA:
        _fail(
            TimelineOutputVerificationDisagreementCode.SCHEMA_PROFILE,
            "account.standalone_event_terminals.schema",
            "standalone terminal schema is incorrect",
        )
    terminals = _list(
        terminals_row["terminals"],
        path="account.standalone_event_terminals.terminals",
        code=code,
    )
    _require_sorted(terminals, path="account.standalone_event_terminals.terminals")
    writer_population = {receipt.primitive_preimage: receipt for receipt in writer_receipts}
    if len(writer_population) != len(writer_receipts):
        _fail(
            code,
            "account.writer_coordinate_receipts.receipts",
            "writer receipt population contains duplicate preimages",
        )
    diagnostics: list[Primitive] = []
    consumed_writer_receipts: set[bytes] = set()
    consumed_planning_inputs: set[str] = set()
    closed_outcomes = {
        "StandaloneEventWriteBatch",
        "StandaloneEventNoWrite",
        "StandaloneEventWithheld",
        "StandaloneEventUnavailable",
        "StandaloneEventContradicted",
    }
    for index, terminal_value in enumerate(terminals):
        path = f"account.standalone_event_terminals.terminals[{index}]"
        terminal = _mapping(
            terminal_value,
            path=path,
            fields=frozenset({"planning_outcome", "transformation_receipts"}),
            code=code,
        )
        outcome = _mapping(
            terminal["planning_outcome"],
            path=f"{path}.planning_outcome",
            code=code,
        )
        if "variant" not in outcome:
            _fail(
                code,
                f"{path}.planning_outcome.variant",
                "standalone terminal omits its variant",
            )
        variant = _text(
            outcome["variant"],
            path=f"{path}.planning_outcome.variant",
            code=code,
        )
        if variant not in closed_outcomes:
            _fail(
                code,
                f"{path}.planning_outcome.variant",
                "standalone terminal variant is not closed",
            )
        common_fields = {"variant", "request", "diagnostics", "address_outcomes"}
        if variant == "StandaloneEventWriteBatch":
            common_fields.update({"writes", "atomicity"})
        elif variant == "StandaloneEventContradicted":
            common_fields.add("contradiction")
        else:
            common_fields.add("reason")
        if frozenset(outcome) != frozenset(common_fields):
            _fail(code, f"{path}.planning_outcome", "outcome fields are not exact")
        request = _validate_standalone_request(
            outcome["request"],
            path=f"{path}.planning_outcome.request",
            planning_inputs=planning_inputs,
        )
        if request.planning_input_root in consumed_planning_inputs:
            _fail(
                code,
                f"{path}.planning_outcome.request.planning_input_root",
                "standalone terminals reuse one planning input",
            )
        consumed_planning_inputs.add(request.planning_input_root)
        address_outcomes = _validate_address_outcomes(
            outcome["address_outcomes"],
            path=f"{path}.planning_outcome.address_outcomes",
            outcome_variant=variant,
        )
        snapshot_addresses = {snapshot.address_preimage for snapshot in request.snapshots}
        if any(address_outcome.address_preimage not in snapshot_addresses for address_outcome in address_outcomes):
            _fail(
                code,
                f"{path}.planning_outcome.address_outcomes",
                "address outcome is absent from the request snapshot population",
            )
        outcome_diagnostics = _list(
            outcome["diagnostics"],
            path=f"{path}.planning_outcome.diagnostics",
            code=code,
        )
        _require_sorted(
            outcome_diagnostics,
            path=f"{path}.planning_outcome.diagnostics",
        )
        for diagnostic_index, diagnostic in enumerate(outcome_diagnostics):
            diagnostic_event_id = _validate_residual_finding(
                diagnostic,
                path=(f"{path}.planning_outcome.diagnostics[{diagnostic_index}]"),
            )
            if diagnostic_event_id != request.event_id:
                _fail(
                    code,
                    f"{path}.planning_outcome.diagnostics[{diagnostic_index}]",
                    "terminal diagnostic names a different event subject",
                )
        diagnostics.extend(outcome_diagnostics)
        nested = _list(
            terminal["transformation_receipts"],
            path=f"{path}.transformation_receipts",
            code=code,
        )
        nested_facts: list[_WriterReceiptFact] = []
        for receipt_index, receipt in enumerate(nested):
            receipt_path = f"{path}.transformation_receipts[{receipt_index}]"
            _validate_writer_receipt_address_copies(
                receipt,
                path=receipt_path,
            )
            receipt_preimage = _canonical_bytes(receipt)
            if receipt_preimage not in writer_population:
                _fail(
                    code,
                    receipt_path,
                    "standalone terminal names an unknown writer receipt",
                )
            if receipt_preimage in consumed_writer_receipts:
                _fail(
                    code,
                    receipt_path,
                    "standalone terminals reuse one writer receipt",
                )
            consumed_writer_receipts.add(receipt_preimage)
            nested_facts.append(writer_population[receipt_preimage])
        if variant == "StandaloneEventWriteBatch":
            atomicity = _text(
                outcome["atomicity"],
                path=f"{path}.planning_outcome.atomicity",
                code=code,
            )
            if atomicity != "all_writes":
                _fail(code, f"{path}.planning_outcome.atomicity", "batch atomicity is not closed")
            writes = _validate_standalone_writes(
                outcome["writes"],
                path=f"{path}.planning_outcome.writes",
                request=request,
                address_outcomes=address_outcomes,
            )
            if len(writes) != len(nested_facts):
                _fail(
                    code,
                    f"{path}.transformation_receipts",
                    "writer receipts do not account for every standalone write",
                )
            snapshot_by_address = {snapshot.address_preimage: snapshot for snapshot in request.snapshots}
            for write_index, (write, receipt) in enumerate(zip(writes, nested_facts, strict=True)):
                transformation = receipt.transformation
                write_path = f"{path}.planning_outcome.writes[{write_index}]"
                transformation_variant_matches = (
                    transformation.variant == "origin_installation"
                    if write.variant == "StandaloneEventAppendVersion"
                    else transformation.variant in {"successor_replacement", "successor_enrichment"}
                )
                if (
                    not transformation_variant_matches
                    or transformation.planning_input_root != request.planning_input_root
                    or transformation.address_preimage != write.address_preimage
                    or transformation.successor_version_commitment != write.successor_version_commitment
                    or transformation.predecessor_output_occurrence_id != write.predecessor_output_occurrence_id
                    or transformation.predecessor_version_commitment != write.predecessor_version_commitment
                ):
                    _fail(
                        code,
                        write_path,
                        "write does not rejoin its exact transformation endpoints",
                    )
                successor_rows = tuple(
                    produced_row
                    for produced_row in produced
                    if produced_row.output_occurrence_id == transformation.successor_output_occurrence_id
                    and produced_row.address_preimage == write.address_preimage
                    and produced_row.final_version_commitment == write.successor_version_commitment
                )
                if len(successor_rows) != 1 or successor_rows[0].output_role != write.output_role:
                    _fail(
                        code,
                        write_path,
                        "write role does not rejoin its produced successor occurrence",
                    )
                if (
                    write.variant == "StandaloneEventAppendVersion"
                    and transformation.additional_outputs != snapshot_by_address[write.address_preimage].outputs
                ):
                    _fail(
                        code,
                        write_path,
                        "append transformation preimage differs from request snapshot",
                    )
        else:
            if nested_facts:
                _fail(
                    code,
                    f"{path}.transformation_receipts",
                    "non-write terminal must not retain writer receipts",
                )
            if variant == "StandaloneEventContradicted":
                if address_outcomes:
                    _fail(
                        code,
                        f"{path}.planning_outcome.address_outcomes",
                        "contradicted outcome must not retain address outcomes",
                    )
                contradiction = _mapping(
                    outcome["contradiction"],
                    path=f"{path}.planning_outcome.contradiction",
                    fields=frozenset({"kind", "expected", "observed"}),
                    code=code,
                )
                contradiction_kind = _text(
                    contradiction["kind"],
                    path=f"{path}.planning_outcome.contradiction.kind",
                    code=code,
                )
                _text(
                    contradiction["expected"],
                    path=f"{path}.planning_outcome.contradiction.expected",
                    code=code,
                )
                _text(
                    contradiction["observed"],
                    path=f"{path}.planning_outcome.contradiction.observed",
                    code=code,
                )
                if contradiction_kind not in _CONTRADICTION_KINDS:
                    _fail(
                        code,
                        f"{path}.planning_outcome.contradiction.kind",
                        "contradiction kind is not closed",
                    )
            else:
                reason = _text(
                    outcome["reason"],
                    path=f"{path}.planning_outcome.reason",
                    code=code,
                )
                if reason not in _STANDALONE_REASONS:
                    _fail(
                        code,
                        f"{path}.planning_outcome.reason",
                        "terminal reason is not closed",
                    )
    if consumed_planning_inputs != {planning_input.planning_input_root for planning_input in planning_inputs}:
        _fail(
            code,
            "account.standalone_planning_inputs.planning_inputs",
            "standalone terminals and canonical planning inputs are not bijective",
        )
    residuals = _mapping(
        residuals_value,
        path="account.residual_commitments",
        fields=frozenset({"schema", "findings"}),
        code=code,
    )
    if residuals["schema"] != _RESIDUAL_SCHEMA:
        _fail(
            TimelineOutputVerificationDisagreementCode.SCHEMA_PROFILE,
            "account.residual_commitments.schema",
            "residual schema is incorrect",
        )
    findings = _list(
        residuals["findings"],
        path="account.residual_commitments.findings",
        code=code,
    )
    _require_sorted(findings, path="account.residual_commitments.findings")
    expected_findings = sorted(diagnostics, key=_canonical_bytes)
    if not _same_primitive(findings, expected_findings):
        _fail(
            TimelineOutputVerificationDisagreementCode.RESIDUAL_ACCOUNTING,
            "account.residual_commitments.findings",
            "residual findings do not conserve terminal diagnostics",
        )
    for index, finding_value in enumerate(findings):
        _validate_residual_finding(
            finding_value,
            path=f"account.residual_commitments.findings[{index}]",
        )
    return len(terminals), len(findings)


def _coverage(
    value: Primitive,
    *,
    partition_counts: tuple[int, int, int, int, int],
    producer_terminal_count: int,
    zero_terminal_count: int,
    produced_count: int,
    placement_count: int,
    output_terminal_count: int,
    transformation_count: int,
    writer_receipt_count: int,
    reconciliation_count: int,
    standalone_count: int,
    residual_count: int,
) -> None:
    row = _mapping(
        value,
        path="account.coverage",
        fields=frozenset(
            {
                "schema",
                "declared_partition_counts",
                "declared_writable_producer_count",
                "producer_terminal_count",
                "zero_output_producer_terminal_count",
                "nonzero_output_producer_terminal_count",
                "produced_ledger_row_count",
                "final_map_occurrence_count",
                "output_occurrence_terminal_count",
                "transformation_count",
                "writer_receipt_count",
                "reconciliation_receipt_count",
                "standalone_event_terminal_count",
                "residual_finding_count",
            }
        ),
        code=TimelineOutputVerificationDisagreementCode.COVERAGE,
    )
    if row["schema"] != _COVERAGE_SCHEMA:
        _fail(
            TimelineOutputVerificationDisagreementCode.SCHEMA_PROFILE,
            "account.coverage.schema",
            "coverage schema is incorrect",
        )
    partition_row = _mapping(
        row["declared_partition_counts"],
        path="account.coverage.declared_partition_counts",
        fields=frozenset(_PARTITIONS),
        code=TimelineOutputVerificationDisagreementCode.COVERAGE,
    )
    (
        base_partition_count,
        operation_partition_count,
        temporal_event_partition_count,
        migration_partition_count,
        committed_contribution_partition_count,
    ) = partition_counts
    expected_partition: dict[str, Primitive] = {
        "base": base_partition_count,
        "operation": operation_partition_count,
        "temporal_event": temporal_event_partition_count,
        "migration": migration_partition_count,
        "committed_contribution": committed_contribution_partition_count,
    }
    if not _same_primitive(partition_row, expected_partition):
        _fail(
            TimelineOutputVerificationDisagreementCode.COVERAGE,
            "account.coverage.declared_partition_counts",
            "declared partition counts do not reconstruct",
        )
    writable_count = sum(
        count
        for partition, count in zip(_PARTITIONS, partition_counts, strict=True)
        if partition in _WRITABLE_PARTITIONS
    )
    expected_counts = {
        "declared_writable_producer_count": writable_count,
        "producer_terminal_count": producer_terminal_count,
        "zero_output_producer_terminal_count": zero_terminal_count,
        "nonzero_output_producer_terminal_count": (producer_terminal_count - zero_terminal_count),
        "produced_ledger_row_count": produced_count,
        "final_map_occurrence_count": placement_count,
        "output_occurrence_terminal_count": output_terminal_count,
        "transformation_count": transformation_count,
        "writer_receipt_count": writer_receipt_count,
        "reconciliation_receipt_count": reconciliation_count,
        "standalone_event_terminal_count": standalone_count,
        "residual_finding_count": residual_count,
    }
    for name, expected in expected_counts.items():
        observed = _integer(
            row[name],
            path=f"account.coverage.{name}",
            code=TimelineOutputVerificationDisagreementCode.COVERAGE,
        )
        if observed != expected:
            _fail(
                TimelineOutputVerificationDisagreementCode.COVERAGE,
                f"account.coverage.{name}",
                "coverage count does not independently reconstruct",
            )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _ExtractedProduct:
    serving_value_map_projection: bytes
    placement_relation_projection: bytes
    declared_population: bytes
    production_joins: bytes
    produced_outputs: bytes
    transformations: bytes
    writer_coordinate_receipts: bytes
    reconciliation_receipts: bytes
    standalone_planning_inputs: bytes
    standalone_event_terminals: bytes
    residual_commitments: bytes
    coverage: bytes
    account_preimage: bytes
    checked_history_input_expectation: bytes | None
    checked_history_composition_expectation: bytes | None
    ordinary_history_composition_expectation: bytes | None
    value_domain: str
    value_schema: str
    value_profile: str
    value_preimage: bytes
    value_root: str
    occurrence_domain: str
    occurrence_schema: str
    occurrence_profile: str
    occurrence_preimage: bytes
    occurrence_root: str
    account_domain: str
    account_schema: str
    account_profile: str
    inventory_account_preimage: bytes
    account_root: str


def _extract_product(
    product: TimelineFrozenOutputProductPrimitiveSource,
) -> _ExtractedProduct:
    serving_value_map_projection = product.serving_value_map_projection
    placement_relation_projection = product.placement_relation_projection
    account = product.output_account
    inventory = product.root_inventory

    declared_population = account.declared_population
    production_joins = account.production_joins
    produced_outputs = account.produced_outputs
    transformations = account.transformations
    writer_coordinate_receipts = account.writer_coordinate_receipts
    reconciliation_receipts = account.reconciliation_receipts
    standalone_planning_inputs = account.standalone_planning_inputs
    standalone_event_terminals = account.standalone_event_terminals
    residual_commitments = account.residual_commitments
    coverage = account.coverage
    account_preimage = account.canonical_preimage
    checked_history_input_expectation = account.checked_history_input_expectation
    checked_history_composition_expectation = (
        account.checked_history_composition_expectation
    )
    ordinary_history_composition_expectation = (
        account.ordinary_history_composition_expectation
    )

    value_entry = inventory.value_map
    occurrence_entry = inventory.occurrence_mapping
    account_entry = inventory.output_account

    value_domain = value_entry.domain.value
    value_schema = value_entry.schema
    value_profile = value_entry.profile
    value_preimage = value_entry.canonical_preimage
    value_root = value_entry.baseline_root
    occurrence_domain = occurrence_entry.domain.value
    occurrence_schema = occurrence_entry.schema
    occurrence_profile = occurrence_entry.profile
    occurrence_preimage = occurrence_entry.canonical_preimage
    occurrence_root = occurrence_entry.baseline_root
    account_domain = account_entry.domain.value
    account_schema = account_entry.schema
    account_profile = account_entry.profile
    inventory_account_preimage = account_entry.canonical_preimage
    account_root = account_entry.baseline_root

    for path, value in (
        ("product.serving_value_map_projection", serving_value_map_projection),
        ("product.placement_relation_projection", placement_relation_projection),
        ("account.declared_population", declared_population),
        ("account.production_joins", production_joins),
        ("account.produced_outputs", produced_outputs),
        ("account.transformations", transformations),
        ("account.writer_coordinate_receipts", writer_coordinate_receipts),
        ("account.reconciliation_receipts", reconciliation_receipts),
        ("account.standalone_planning_inputs", standalone_planning_inputs),
        ("account.standalone_event_terminals", standalone_event_terminals),
        ("account.residual_commitments", residual_commitments),
        ("account.coverage", coverage),
        ("account.canonical_preimage", account_preimage),
        ("inventory.value_map.canonical_preimage", value_preimage),
        (
            "inventory.occurrence_mapping.canonical_preimage",
            occurrence_preimage,
        ),
        (
            "inventory.output_account.canonical_preimage",
            inventory_account_preimage,
        ),
    ):
        if type(value) is not bytes:
            _fail(
                TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES,
                path,
                "frozen primitive must be exact bytes",
            )
    if checked_history_input_expectation is not None and type(
        checked_history_input_expectation
    ) is not bytes:
        _fail(
            TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES,
            "account.checked_history_input_expectation",
            "retained checked-history input must be exact bytes or None",
        )
    if checked_history_composition_expectation is not None and type(
        checked_history_composition_expectation
    ) is not bytes:
        _fail(
            TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES,
            "account.checked_history_composition_expectation",
            "retained checked-history composition must be exact bytes or None",
        )
    if ordinary_history_composition_expectation is not None and type(
        ordinary_history_composition_expectation
    ) is not bytes:
        _fail(
            TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES,
            "account.ordinary_history_composition_expectation",
            "retained ordinary-history composition must be exact bytes or None",
        )
    for path, value in (
        ("inventory.value_map.domain", value_domain),
        ("inventory.value_map.schema", value_schema),
        ("inventory.value_map.profile", value_profile),
        ("inventory.occurrence_mapping.domain", occurrence_domain),
        ("inventory.occurrence_mapping.schema", occurrence_schema),
        ("inventory.occurrence_mapping.profile", occurrence_profile),
        ("inventory.output_account.domain", account_domain),
        ("inventory.output_account.schema", account_schema),
        ("inventory.output_account.profile", account_profile),
        ("inventory.value_map.baseline_root", value_root),
        (
            "inventory.occurrence_mapping.baseline_root",
            occurrence_root,
        ),
        ("inventory.output_account.baseline_root", account_root),
    ):
        if type(value) is not str:
            _fail(
                TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES,
                path,
                "inventory identity must be an exact string",
            )
    return _ExtractedProduct(
        serving_value_map_projection=serving_value_map_projection,
        placement_relation_projection=placement_relation_projection,
        declared_population=declared_population,
        production_joins=production_joins,
        produced_outputs=produced_outputs,
        transformations=transformations,
        writer_coordinate_receipts=writer_coordinate_receipts,
        reconciliation_receipts=reconciliation_receipts,
        standalone_planning_inputs=standalone_planning_inputs,
        standalone_event_terminals=standalone_event_terminals,
        residual_commitments=residual_commitments,
        coverage=coverage,
        account_preimage=account_preimage,
        checked_history_input_expectation=checked_history_input_expectation,
        checked_history_composition_expectation=(
            checked_history_composition_expectation
        ),
        ordinary_history_composition_expectation=(
            ordinary_history_composition_expectation
        ),
        value_domain=value_domain,
        value_schema=value_schema,
        value_profile=value_profile,
        value_preimage=value_preimage,
        value_root=value_root,
        occurrence_domain=occurrence_domain,
        occurrence_schema=occurrence_schema,
        occurrence_profile=occurrence_profile,
        occurrence_preimage=occurrence_preimage,
        occurrence_root=occurrence_root,
        account_domain=account_domain,
        account_schema=account_schema,
        account_profile=account_profile,
        inventory_account_preimage=inventory_account_preimage,
        account_root=account_root,
    )


def _contribution_version_index_relations(
    account: dict[str, Primitive],
    *,
    producers: tuple[_ProducerFact, ...],
    produced: tuple[_ProducedFact, ...],
    placements: tuple[_PlacementFact, ...],
    produced_outputs: Primitive,
) -> None:
    """Reconstruct W1-3 contribution index joins from frozen produced/placement facts."""

    code = TimelineOutputVerificationDisagreementCode.OUTPUT_KEY
    path = "account.contribution_version_index"
    contribution_producers = {
        producer.producer_root: producer for producer in producers if producer.variant == "committed_contribution"
    }
    has_index = "contribution_version_index" in account
    if bool(contribution_producers) != has_index:
        _fail(
            code,
            path,
            "contribution partition requires exactly its frozen version index",
        )
    if not contribution_producers:
        return
    relation = _mapping(
        account["contribution_version_index"],
        path=path,
        fields=frozenset({"schema", "index_items"}),
        code=code,
    )
    if relation["schema"] != "timeline.contribution_version_index.internal.v1":
        _fail(code, path, "contribution version-index schema is incorrect")
    ledger = _mapping(
        produced_outputs,
        path="account.produced_outputs",
        fields=frozenset({"schema", "population_root", "rows", "output_occurrence_terminals"}),
        code=code,
    )
    version_by_output: dict[str, dict[str, Primitive]] = {}
    for raw in _list(ledger["rows"], path="account.produced_outputs.rows", code=code):
        if not _is_exact_mapping(raw):
            _fail(code, path, "produced row must be an object")
        output_role = _text(raw["output_role"], path=path, code=code)
        if output_role != "committed_contribution_primary":
            continue
        output_id = _text(raw["output_occurrence_id"], path=path, code=code)
        version_by_output[output_id] = _intrinsic_version(
            raw["final_version"],
            path=path,
            require_contribution_origin=True,
        )
    expected_index: list[Primitive] = []
    for coordinate, fact in enumerate(sorted(produced, key=lambda item: item.row_root)):
        if fact.producer_root not in contribution_producers:
            continue
        if fact.output_role != "committed_contribution_primary":
            _fail(
                code,
                path,
                "contribution producer must land only committed_contribution_primary",
            )
        matching = [
            placement for placement in placements if placement.output_occurrence_id == fact.output_occurrence_id
        ]
        if (
            len(matching) != 1
            or matching[0].address_preimage != fact.address_preimage
            or matching[0].final_version_commitment != fact.final_version_commitment
        ):
            _fail(code, path, "contribution index requires one exact final placement")
        if fact.output_occurrence_id not in version_by_output:
            _fail(code, path, "contribution index lacks its produced final version")
        version = version_by_output[fact.output_occurrence_id]
        origin = version["replay_origin"]
        if not _is_exact_mapping(origin):
            _fail(code, path, "contribution index requires a contribution origin")
        origin = _mapping(origin, path=path, code=code)
        if origin.get("kind") != "committed_contribution":
            _fail(code, path, "contribution index origin kind is incorrect")
        if origin["contribution_producer_root"] != fact.producer_root:
            _fail(code, path, "contribution index origin producer does not match")
        address = _decode(fact.address_preimage, path=path)
        address = _mapping(address, path=path, code=code)
        if address["path"] != origin["resolved_target_path"]:
            _fail(code, path, "contribution index address must match origin target")
        item: dict[str, Primitive] = {
            "schema": "timeline.committed_contribution_version_index_item.internal.v1",
            "origin_root": origin["origin_root"],
            "producer_root": fact.producer_root,
            "output_key_root": fact.output_occurrence_id,
            "address_path": address["path"],
            "population_coordinate": coordinate,
            "version_root": fact.final_version_commitment,
            "snapshot_ownership": "complete_subtree",
            "placement_row_root": fact.row_root,
        }
        item["item_root"] = _identity_hash(item)
        expected_index.append(item)
    if len(expected_index) != len(contribution_producers):
        _fail(
            code,
            path,
            "contribution producers and index items are not bijective",
        )
    if _canonical_bytes(relation["index_items"]) != _canonical_bytes(expected_index):
        _fail(
            code,
            path,
            "contribution index joins do not independently reconstruct",
        )


_CONTRIBUTION_ZERO_OUTPUT_SPECIES = frozenset({"benign", "exclusion", "unresolved"})
_CONTRIBUTION_ZERO_OUTPUT_RECEIPT_SCHEMA = "timeline.committed_contribution_zero_output_receipt.internal.v1"
_CONTRIBUTION_ZERO_OUTPUT_RECEIPTS_SCHEMA = "timeline.contribution_zero_output_receipts.internal.v1"
_CHECKED_TRANSITION_HISTORY_INPUT_FROZEN_SCHEMA = "timeline.checked_transition_history_input.frozen.v4"
_CHECKED_TRANSITION_HISTORY_INPUT_ZERO_ONLY_FROZEN_SCHEMA = "timeline.checked_transition_history_input.frozen.v5"
_CHECKED_HISTORY_ZERO_OUTPUT_RECEIPTS_SCHEMA = "timeline.checked_history_input_zero_output_receipts.internal.v1"
_CONTRIBUTION_OCCURRENCE_SCHEMA = "timeline.contribution_occurrence.internal.v1"
_CONTRIBUTION_CANDIDATE_VERSION_SCHEMA = "timeline.committed_contribution_candidate_version.internal.v1"
_CONTRIBUTION_CANDIDATE_FACTS_SCHEMA = "timeline.contribution_candidate_facts.internal.v1"
_HISTORY_INPUT_ACCOUNT_SCHEMA = "timeline.checked_transition_history_input_account.internal.v1"
_HISTORY_INPUT_ACCOUNT_SCHEMA_V2 = (
    "timeline.checked_transition_history_input_account.internal.v2"
)
_HISTORY_INPUT_TERMINAL_SCHEMA = "timeline.history_input_terminal.internal.v1"
_HISTORY_INPUT_POPULATION_SCHEMA = "timeline.history_input_terminal_population.internal.v1"
_SOURCE_ACCOUNT_ROOTS_SCHEMA = "timeline.checked_transition_source_account_roots.internal.v1"
_INFLUENCE_ACCOUNT_SCHEMA = "timeline.required_effect_influence_account.internal.v1"
_ZERO_WAVE_FIELD_REQUIRED = "required"
_ZERO_WAVE_FIELD_OPTIONAL = "optional"
_ZERO_WAVE_FIELD_ABSENT = "absent"
_ZERO_WAVE_SCOPE_EXACT = "exact"
_ZERO_WAVE_SCOPE_UNKNOWN = "unknown"
_ZERO_WAVE_ACTIVATION_KNOWN = "known"
_ZERO_WAVE_ACTIVATION_UNKNOWN = "unknown"
_SOURCE_COMPILATION_UNRESOLVED_KIND = "source_compilation_unit_unresolved"
_ZERO_WAVE_ACCOUNT_RESIDUAL_KINDS = frozenset(
    {
        "w2a_upstream_residual",
        "unreadable_upstream_residual_slot",
        "w2b_account_only_closure_residual",
        "w2c_account_only_transition_residual",
    }
)
# Mirrored from timeline_results._TIMELINE_UNRESOLVED_KIND_CONSTRAINT_SHAPES —
# independent reconstruction; the verifier does not import the producer module.
_ZERO_WAVE_UNRESOLVED_KIND_CONSTRAINTS: dict[str, dict[str, str]] = {
    **{
        kind: {
            "input_owner_ref": _ZERO_WAVE_FIELD_REQUIRED,
            "source_member_order": _ZERO_WAVE_FIELD_REQUIRED,
            "affecting_work_id": _ZERO_WAVE_FIELD_REQUIRED,
            "compiled_occurrence_root": _ZERO_WAVE_FIELD_REQUIRED,
            "plan_member_ref": _ZERO_WAVE_FIELD_REQUIRED,
            "checked_transition_outcome_root": _ZERO_WAVE_FIELD_REQUIRED,
            "outer_result_reason": _ZERO_WAVE_FIELD_ABSENT,
            "scope": _ZERO_WAVE_SCOPE_EXACT,
            "activation": _ZERO_WAVE_ACTIVATION_KNOWN,
        }
        for kind in (
            "replace_attempt_rejected",
            "replace_attempt_withheld",
            "replace_attempt_unavailable",
            "replace_attempt_contradicted",
        )
    },
    **{
        kind: {
            "input_owner_ref": _ZERO_WAVE_FIELD_REQUIRED,
            "source_member_order": _ZERO_WAVE_FIELD_REQUIRED,
            "affecting_work_id": _ZERO_WAVE_FIELD_REQUIRED,
            "compiled_occurrence_root": _ZERO_WAVE_FIELD_REQUIRED,
            "plan_member_ref": _ZERO_WAVE_FIELD_ABSENT,
            "checked_transition_outcome_root": _ZERO_WAVE_FIELD_ABSENT,
            "outer_result_reason": _ZERO_WAVE_FIELD_ABSENT,
            "scope": _ZERO_WAVE_SCOPE_EXACT,
            "activation": _ZERO_WAVE_ACTIVATION_UNKNOWN,
        }
        for kind in (
            "unavailable_fixed_date_fact",
            "contradicted_fixed_date_fact",
            "invalid_boundary_input",
        )
    },
    "w2b_included_occurrence_without_produced_plan": {
        "input_owner_ref": _ZERO_WAVE_FIELD_REQUIRED,
        "source_member_order": _ZERO_WAVE_FIELD_REQUIRED,
        "affecting_work_id": _ZERO_WAVE_FIELD_REQUIRED,
        "compiled_occurrence_root": _ZERO_WAVE_FIELD_REQUIRED,
        "plan_member_ref": _ZERO_WAVE_FIELD_ABSENT,
        "checked_transition_outcome_root": _ZERO_WAVE_FIELD_ABSENT,
        "outer_result_reason": _ZERO_WAVE_FIELD_REQUIRED,
        "scope": _ZERO_WAVE_SCOPE_EXACT,
        "activation": _ZERO_WAVE_ACTIVATION_UNKNOWN,
    },
    "w2a_non_positive_member": {
        "input_owner_ref": _ZERO_WAVE_FIELD_REQUIRED,
        "source_member_order": _ZERO_WAVE_FIELD_REQUIRED,
        "affecting_work_id": _ZERO_WAVE_FIELD_OPTIONAL,
        "compiled_occurrence_root": _ZERO_WAVE_FIELD_ABSENT,
        "plan_member_ref": _ZERO_WAVE_FIELD_ABSENT,
        "checked_transition_outcome_root": _ZERO_WAVE_FIELD_ABSENT,
        "outer_result_reason": _ZERO_WAVE_FIELD_ABSENT,
        "scope": _ZERO_WAVE_SCOPE_UNKNOWN,
        "activation": _ZERO_WAVE_ACTIVATION_UNKNOWN,
    },
    _SOURCE_COMPILATION_UNRESOLVED_KIND: {
        "input_owner_ref": _ZERO_WAVE_FIELD_REQUIRED,
        "source_member_order": _ZERO_WAVE_FIELD_OPTIONAL,
        "affecting_work_id": _ZERO_WAVE_FIELD_REQUIRED,
        "compiled_occurrence_root": _ZERO_WAVE_FIELD_ABSENT,
        "plan_member_ref": _ZERO_WAVE_FIELD_ABSENT,
        "checked_transition_outcome_root": _ZERO_WAVE_FIELD_ABSENT,
        "outer_result_reason": _ZERO_WAVE_FIELD_REQUIRED,
        "scope": _ZERO_WAVE_SCOPE_UNKNOWN,
        "activation": _ZERO_WAVE_ACTIVATION_UNKNOWN,
    },
    **{
        kind: {
            "input_owner_ref": _ZERO_WAVE_FIELD_ABSENT,
            "source_member_order": _ZERO_WAVE_FIELD_ABSENT,
            "affecting_work_id": _ZERO_WAVE_FIELD_OPTIONAL,
            "compiled_occurrence_root": _ZERO_WAVE_FIELD_ABSENT,
            "plan_member_ref": _ZERO_WAVE_FIELD_ABSENT,
            "checked_transition_outcome_root": _ZERO_WAVE_FIELD_ABSENT,
            "outer_result_reason": _ZERO_WAVE_FIELD_ABSENT,
            "scope": _ZERO_WAVE_SCOPE_UNKNOWN,
            "activation": _ZERO_WAVE_ACTIVATION_UNKNOWN,
        }
        for kind in (
            "unreadable_non_positive_member_slot",
            "w2a_upstream_residual",
            "unreadable_upstream_residual_slot",
            "w2b_account_only_closure_residual",
            "w2c_account_only_transition_residual",
        )
    },
}
_ZERO_WAVE_UNRESOLVED_KINDS = frozenset(_ZERO_WAVE_UNRESOLVED_KIND_CONSTRAINTS)
_CONTRIBUTION_SOURCE_REPRESENTATION = "absent_operation_source"
_COMMITTED_CONTRIBUTION_SOURCE_KINDS = frozenset({"replace_successor_input"})
_HISTORY_INPUT_RESIDUAL_KINDS = frozenset(
    {
        "w2a_upstream_residual",
        "unreadable_upstream_residual_slot",
        "w2b_account_only_closure_residual",
        "w2c_account_only_transition_residual",
    }
)
_COMMITTED_TERMINAL_FROZEN_FIELDS = frozenset(
    {
        "contribution_occurrence_root",
        "profile_id",
        "source_terminal_kind",
        "input_unit_ref",
        "input_owner_ref",
        "compiled_occurrence_root",
        "plan_value_root",
        "plan_member_ref",
        "checked_transition_outcome_root",
        "transition_check_root",
        "disposition_root",
        "affecting_work_id",
        "affected_work_id",
        "resolved_target_path",
        "transition_instant",
        "state_revision",
        "source_member_order",
        "expires",
        "variant_kind",
        "landed_section",
        "landed_section_root",
        "checked_postcondition_root",
        "returned_afterstate_root",
        "candidate_version_root",
    }
)
_HISTORY_INPUT_FROZEN_FIELDS = frozenset(
    {
        "schema",
        "history_input_account_root",
        "profile_id",
        "affecting_work_id",
        "affected_work_id",
        "source_account_roots",
        "influence_account_root",
        "member_terminal_roots",
        "account_residual_terminal_roots",
        "contribution_occurrence_roots",
        "committed_terminals",
        "benign_terminals",
        "exclusion_terminals",
        "zero_output_terminals",
    }
)
_ORDINARY_EMBEDDED_HISTORY_INPUT_FROZEN_FIELDS = _HISTORY_INPUT_FROZEN_FIELDS | {
    "source_compilation_provenance",
}
_ORDINARY_EMBEDDED_HISTORY_OPTIONAL_FIELDS = frozenset(
    {"source_account_roots", "source_compilation_provenance"}
)
_SOURCE_COMPILATION_PROVENANCE_FROZEN_SCHEMA = (
    "timeline.source_compilation_provenance_roots.internal.v2"
)


def _ordinary_embedded_history_mapping(
    value: Primitive,
    *,
    path: str,
    code: TimelineOutputVerificationDisagreementCode,
) -> dict[str, Primitive]:
    if not _is_exact_mapping(value):
        _fail(code, path, "embedded retained-account history must be an object")
    keys = frozenset(value.keys())
    if not keys.issubset(_ORDINARY_EMBEDDED_HISTORY_INPUT_FROZEN_FIELDS):
        _fail(code, path, "embedded retained-account history carries unsupported fields")
    required = _HISTORY_INPUT_FROZEN_FIELDS - _ORDINARY_EMBEDDED_HISTORY_OPTIONAL_FIELDS
    if not required.issubset(keys):
        _fail(code, path, "embedded retained-account history is missing required fields")
    if "source_account_roots" not in keys and "source_compilation_provenance" not in keys:
        _fail(
            code,
            path,
            "embedded retained-account history requires source-account or compilation provenance custody",
        )
    return _mapping(value, path=path, fields=keys, code=code)


def _reconstruct_frozen_source_compilation_provenance_root(
    provenance: dict[str, Primitive],
    *,
    path: str,
    code: TimelineOutputVerificationDisagreementCode,
) -> str:
    affecting_work_id = _history_input_anchor_text(
        provenance["affecting_work_id"],
        path=f"{path}.affecting_work_id",
        code=code,
    )
    affected_work_id = _history_input_anchor_text(
        provenance["affected_work_id"],
        path=f"{path}.affected_work_id",
        code=code,
    )
    unit_rows = _list(provenance["unit_rows"], path=f"{path}.unit_rows", code=code)
    represented_unit_weight = 0
    retained_source_negative_count = 0
    checked_member_ref_count = 0
    ordinary_handoff_row_count = 0
    wire_rows: list[Primitive] = []
    for index, row_value in enumerate(unit_rows):
        row_path = f"{path}.unit_rows[{index}]"
        row = _mapping(
            row_value,
            path=row_path,
            fields=frozenset(
                {
                    "source_unit_root",
                    "eligibility_terminal_root",
                    "represented_unit_count",
                    "disposition",
                    "row_root",
                }
            ),
            code=code,
        )
        represented = _integer(
            row["represented_unit_count"],
            path=f"{row_path}.represented_unit_count",
            code=code,
        )
        represented_unit_weight += represented
        disposition_wire = row["disposition"]
        if not _is_exact_mapping(disposition_wire):
            _fail(code, f"{row_path}.disposition", "unit disposition must be an object")
        arm = _text(
            disposition_wire["arm"],
            path=f"{row_path}.disposition.arm",
            code=code,
        )
        if arm == "source_negative":
            retained_source_negative_count += 1
        elif arm == "checked_member":
            checked_member_ref_count += 1
        elif arm == "ordinary_handoff":
            ordinary_handoff_row_count += 1
        else:
            _fail(code, f"{row_path}.disposition.arm", "unit disposition arm is unsupported")
        wire_rows.append(
            {
                "source_unit_root": _root(
                    row["source_unit_root"], path=f"{row_path}.source_unit_root", code=code
                ),
                "eligibility_terminal_root": _root(
                    row["eligibility_terminal_root"],
                    path=f"{row_path}.eligibility_terminal_root",
                    code=code,
                ),
                "represented_unit_count": represented,
                "disposition": disposition_wire,
                "row_root": _root(row["row_root"], path=f"{row_path}.row_root", code=code),
            }
        )
    expression_overflow = _mapping(
        provenance["expression_overflow"],
        path=f"{path}.expression_overflow",
        fields=frozenset(
            {
                "original_overflow_root",
                "omitted_count",
                "omitted_digest",
                "overflow_aggregate_root",
            }
        ),
        code=code,
    )
    residual_overflow = _mapping(
        provenance["residual_overflow"],
        path=f"{path}.residual_overflow",
        fields=frozenset(
            {
                "original_overflow_root",
                "omitted_count",
                "omitted_digest",
                "overflow_aggregate_root",
            }
        ),
        code=code,
    )
    action_overflow = _mapping(
        provenance["action_overflow"],
        path=f"{path}.action_overflow",
        fields=frozenset(
            {
                "action_overflow_root",
                "action_overflow_metadata_root",
                "denominator_weight",
            }
        ),
        code=code,
    )
    return _identity_hash(
        {
            "schema": _SOURCE_COMPILATION_PROVENANCE_FROZEN_SCHEMA,
            "affecting_work_id": affecting_work_id,
            "affected_work_id": affected_work_id,
            "acquired_revision_root": _root(
                provenance["acquired_revision_root"],
                path=f"{path}.acquired_revision_root",
                code=code,
            ),
            "denominator_account_root": _root(
                provenance["denominator_account_root"],
                path=f"{path}.denominator_account_root",
                code=code,
            ),
            "receiving_relation_root": _root(
                provenance["receiving_relation_root"],
                path=f"{path}.receiving_relation_root",
                code=code,
            ),
            "eligibility_account_root": _root(
                provenance["eligibility_account_root"],
                path=f"{path}.eligibility_account_root",
                code=code,
            ),
            "unit_rows": wire_rows,
            "expression_overflow_root": _root(
                expression_overflow["overflow_aggregate_root"],
                path=f"{path}.expression_overflow.overflow_aggregate_root",
                code=code,
            ),
            "residual_overflow_root": _root(
                residual_overflow["overflow_aggregate_root"],
                path=f"{path}.residual_overflow.overflow_aggregate_root",
                code=code,
            ),
            "action_overflow_metadata_root": _root(
                action_overflow["action_overflow_metadata_root"],
                path=f"{path}.action_overflow.action_overflow_metadata_root",
                code=code,
            ),
            "represented_unit_weight": represented_unit_weight,
            "retained_source_negative_count": retained_source_negative_count,
            "checked_member_ref_count": checked_member_ref_count,
            "ordinary_handoff_row_count": ordinary_handoff_row_count,
        }
    )


_BENIGN_TERMINAL_FROZEN_FIELDS = frozenset(
    {
        "profile_id",
        "source_terminal_kind",
        "input_unit_ref",
        "input_owner_ref",
        "compiled_occurrence_root",
        "plan_value_root",
        "plan_member_ref",
        "checked_transition_outcome_root",
        "transition_check_root",
        "disposition_root",
        "idempotence_account_root",
        "affecting_work_id",
        "affected_work_id",
        "resolved_target_path",
        "transition_instant",
        "state_revision",
        "source_member_order",
    }
)
_EXCLUSION_TERMINAL_FROZEN_FIELDS = frozenset(
    {
        "profile_id",
        "source_terminal_kind",
        "input_unit_ref",
        "input_owner_ref",
        "compiled_occurrence_root",
        "exclusion_relation_root",
        "affecting_work_id",
        "affected_work_id",
        "source_member_order",
    }
)
_SOURCE_ACCOUNT_ROOTS_FIELDS = frozenset(
    {
        "checked_input_account_root",
        "checked_closure_root",
        "checked_plan_account_root",
        "plan_value_root",
        "checked_transition_root",
        "checked_disposition_root",
    }
)
# Closed kind→species partition mirrored from timeline_results (independent
# reconstruction; the verifier does not import the producer module).
_CONTRIBUTION_ZERO_OUTPUT_BENIGN_KINDS = frozenset({"replace_benign_head_preserved"})
_CONTRIBUTION_ZERO_OUTPUT_EXCLUSION_KINDS = frozenset({"excluded_history_domain", "excluded_applicability"})
_CONTRIBUTION_ZERO_OUTPUT_UNRESOLVED_KINDS = frozenset(
    {
        "replace_attempt_rejected",
        "replace_attempt_withheld",
        "replace_attempt_unavailable",
        "replace_attempt_contradicted",
        "unavailable_fixed_date_fact",
        "contradicted_fixed_date_fact",
        "invalid_boundary_input",
        "w2a_non_positive_member",
        "unreadable_non_positive_member_slot",
        "w2a_upstream_residual",
        "unreadable_upstream_residual_slot",
        "w2b_account_only_closure_residual",
        "w2c_account_only_transition_residual",
        "w2b_included_occurrence_without_produced_plan",
        _SOURCE_COMPILATION_UNRESOLVED_KIND,
    }
)


def _reconstruct_frozen_target_path(
    value: Primitive,
    *,
    path: str,
    code: TimelineOutputVerificationDisagreementCode,
) -> list[Primitive]:
    """Admit one frozen canonical path without importing LegalAddress."""

    path_rows = _list(value, path=path, code=code)
    if not path_rows:
        _fail(code, path, "resolved_target_path must be a non-empty exact path")
    resolved: list[Primitive] = []
    for index, step_value in enumerate(path_rows):
        step_path = f"{path}[{index}]"
        step = _list(step_value, path=step_path, code=code)
        if len(step) != 2:
            _fail(
                code,
                step_path,
                "resolved_target_path step must be an exact (kind, label) pair",
            )
        resolved.append(
            [
                _text(step[0], path=f"{step_path}[0]", code=code),
                _text(step[1], path=f"{step_path}[1]", code=code),
            ]
        )
    return resolved


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _CommittedContributionCandidate:
    occurrence_root: str
    producer_root: str
    expected_version: Mapping[str, Primitive]
    terminal_root: str


def _reconstruct_committed_contribution_candidate(
    terminal: dict[str, Primitive],
    *,
    path: str,
    code: TimelineOutputVerificationDisagreementCode,
) -> _CommittedContributionCandidate:
    """Reconstruct CORE-2/3/4 and the committed terminal root from one listing."""

    profile_id = _text(terminal["profile_id"], path=f"{path}.profile_id", code=code)
    source_terminal_kind = _closed_text(
        terminal["source_terminal_kind"],
        allowed=_COMMITTED_CONTRIBUTION_SOURCE_KINDS,
        path=f"{path}.source_terminal_kind",
        code=code,
    )
    input_unit_ref = _root(
        terminal["input_unit_ref"],
        path=f"{path}.input_unit_ref",
        code=code,
    )
    input_owner_ref = _root(
        terminal["input_owner_ref"],
        path=f"{path}.input_owner_ref",
        code=code,
    )
    compiled_occurrence_root = _root(
        terminal["compiled_occurrence_root"],
        path=f"{path}.compiled_occurrence_root",
        code=code,
    )
    plan_value_root = _root(
        terminal["plan_value_root"],
        path=f"{path}.plan_value_root",
        code=code,
    )
    plan_member_ref = _root(
        terminal["plan_member_ref"],
        path=f"{path}.plan_member_ref",
        code=code,
    )
    checked_transition_outcome_root = _root(
        terminal["checked_transition_outcome_root"],
        path=f"{path}.checked_transition_outcome_root",
        code=code,
    )
    transition_check_root = _root(
        terminal["transition_check_root"],
        path=f"{path}.transition_check_root",
        code=code,
    )
    disposition_root = _root(
        terminal["disposition_root"],
        path=f"{path}.disposition_root",
        code=code,
    )
    affecting_work_id = _text(
        terminal["affecting_work_id"],
        path=f"{path}.affecting_work_id",
        code=code,
    )
    affected_work_id = _text(
        terminal["affected_work_id"],
        path=f"{path}.affected_work_id",
        code=code,
    )
    resolved_target_path = _reconstruct_frozen_target_path(
        terminal["resolved_target_path"],
        path=f"{path}.resolved_target_path",
        code=code,
    )
    transition_instant = _text(
        terminal["transition_instant"],
        path=f"{path}.transition_instant",
        code=code,
    )
    state_revision = _integer(
        terminal["state_revision"],
        path=f"{path}.state_revision",
        code=code,
    )
    source_member_order = _integer(
        terminal["source_member_order"],
        path=f"{path}.source_member_order",
        code=code,
    )
    expires = _text(terminal["expires"], path=f"{path}.expires", code=code)
    variant_kind = _closed_text(
        terminal["variant_kind"],
        allowed=_VERSION_VARIANT_KINDS,
        path=f"{path}.variant_kind",
        code=code,
    )
    if (expires == "") != (variant_kind == _CONTRIBUTION_INTRINSIC_VARIANT_KIND):
        _fail(
            code,
            f"{path}.variant_kind",
            "committed-terminal expiry and variant_kind must agree",
        )
    landed_section = terminal["landed_section"]
    content_root = _content_digest_from_detached(
        landed_section,
        path=f"{path}.landed_section",
    )
    reconstructed_landed_section_root = _snapshot_root_from_detached(
        landed_section,
        path=f"{path}.landed_section",
    )
    landed_section_root = _root(
        terminal["landed_section_root"],
        path=f"{path}.landed_section_root",
        code=code,
    )
    if landed_section_root != reconstructed_landed_section_root:
        _fail(
            TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH,
            f"{path}.landed_section_root",
            "landed section root does not reconstruct from detached IR JSON",
        )
    checked_postcondition_root = _root(
        terminal["checked_postcondition_root"],
        path=f"{path}.checked_postcondition_root",
        code=code,
    )
    returned_afterstate_root = _root(
        terminal["returned_afterstate_root"],
        path=f"{path}.returned_afterstate_root",
        code=code,
    )
    if checked_postcondition_root != returned_afterstate_root:
        _fail(
            code,
            f"{path}.checked_postcondition_root",
            "checked postcondition must equal the returned afterstate root",
        )
    expected_occurrence_root = _identity_hash(
        {
            "schema": _CONTRIBUTION_OCCURRENCE_SCHEMA,
            "profile_id": profile_id,
            "source_terminal_kind": source_terminal_kind,
            "compiled_occurrence_root": compiled_occurrence_root,
            "plan_value_root": plan_value_root,
            "plan_member_ref": plan_member_ref,
            "checked_transition_outcome_root": checked_transition_outcome_root,
            "affecting_work_id": affecting_work_id,
            "affected_work_id": affected_work_id,
            "resolved_target_path": resolved_target_path,
            "transition_instant": transition_instant,
            "state_revision": state_revision,
            "source_member_order": source_member_order,
        }
    )
    carried_occurrence_root = _root(
        terminal["contribution_occurrence_root"],
        path=f"{path}.contribution_occurrence_root",
        code=code,
    )
    if carried_occurrence_root != expected_occurrence_root:
        _fail(
            code,
            f"{path}.contribution_occurrence_root",
            "committed-terminal occurrence root does not independently recompute",
        )
    producer_root = _identity_hash(
        {
            "schema": _CONTRIBUTION_PRODUCER_SCHEMA,
            "contribution_occurrence_root": expected_occurrence_root,
        }
    )
    origin_preimage: dict[str, Primitive] = {
        "codec": _CONTRIBUTION_WRITE_ORIGIN_CODEC,
        "kind": "committed_contribution",
        "compiled_occurrence_root": compiled_occurrence_root,
        "plan_value_root": plan_value_root,
        "plan_member_ref": plan_member_ref,
        "checked_transition_outcome_root": checked_transition_outcome_root,
        "affecting_work_id": affecting_work_id,
        "affected_work_id": affected_work_id,
        "resolved_target_path": resolved_target_path,
        "transition_instant": transition_instant,
        "state_revision": state_revision,
        "contribution_producer_root": producer_root,
    }
    origin_root = _identity_hash(origin_preimage)
    expected_origin: dict[str, Primitive] = {
        "kind": "committed_contribution",
        "codec": _CONTRIBUTION_WRITE_ORIGIN_CODEC,
        "compiled_occurrence_root": compiled_occurrence_root,
        "plan_value_root": plan_value_root,
        "plan_member_ref": plan_member_ref,
        "checked_transition_outcome_root": checked_transition_outcome_root,
        "affecting_work_id": affecting_work_id,
        "affected_work_id": affected_work_id,
        "resolved_target_path": resolved_target_path,
        "transition_instant": transition_instant,
        "state_revision": state_revision,
        "contribution_producer_root": producer_root,
        "origin_root": origin_root,
    }
    expected_candidate_version_root = _identity_hash(
        {
            "schema": _CONTRIBUTION_CANDIDATE_VERSION_SCHEMA,
            "effective": transition_instant,
            "enacted": "",
            "expires": expires,
            "variant_kind": variant_kind,
            "content_hash": content_root,
            "operation_sequence": source_member_order,
            "applicability_count": 0,
            "source": None,
            "snapshot_ownership": _CONTRIBUTION_INTRINSIC_SNAPSHOT_OWNERSHIP,
            "replay_origin_root": origin_root,
        }
    )
    carried_candidate_version_root = _root(
        terminal["candidate_version_root"],
        path=f"{path}.candidate_version_root",
        code=code,
    )
    if carried_candidate_version_root != expected_candidate_version_root:
        _fail(
            code,
            f"{path}.candidate_version_root",
            "committed-terminal candidate root does not independently recompute",
        )
    expected_version: dict[str, Primitive] = {
        "schema": _INTRINSIC_VERSION_SCHEMA,
        "effective": transition_instant,
        "enacted": "",
        "expires": expires,
        "variant_kind": variant_kind,
        "applicability": [],
        "content_root": content_root,
        "content": landed_section,
        "source": None,
        "snapshot_ownership": _CONTRIBUTION_INTRINSIC_SNAPSHOT_OWNERSHIP,
        "replay_origin": expected_origin,
    }
    candidate_facts_root = _identity_hash(
        {
            "schema": _CONTRIBUTION_CANDIDATE_FACTS_SCHEMA,
            "effective": transition_instant,
            "enacted": "",
            "expires": expires,
            "variant_kind": variant_kind,
            "source_representation": _CONTRIBUTION_SOURCE_REPRESENTATION,
            "operation_sequence": source_member_order,
            "applicability_count": 0,
            "content_hash": content_root,
            "snapshot_ownership": _CONTRIBUTION_INTRINSIC_SNAPSHOT_OWNERSHIP,
        }
    )
    terminal_root = _identity_hash(
        {
            "schema": _HISTORY_INPUT_TERMINAL_SCHEMA,
            "species": "committed_version",
            "profile_id": profile_id,
            "source_terminal_kind": source_terminal_kind,
            "input_unit_ref": input_unit_ref,
            "input_owner_ref": input_owner_ref,
            "contribution_occurrence_root": expected_occurrence_root,
            "transition_check_root": transition_check_root,
            "disposition_root": disposition_root,
            "landed_section_root": landed_section_root,
            "checked_postcondition_root": checked_postcondition_root,
            "returned_afterstate_root": returned_afterstate_root,
            "candidate_facts_root": candidate_facts_root,
        }
    )
    return _CommittedContributionCandidate(
        occurrence_root=expected_occurrence_root,
        producer_root=producer_root,
        expected_version=expected_version,
        terminal_root=terminal_root,
    )


def _reconstruct_benign_no_write_terminal_root(
    terminal: dict[str, Primitive],
    *,
    path: str,
    code: TimelineOutputVerificationDisagreementCode,
) -> str:
    """Reconstruct one benign zero-output terminal root from frozen CORE-1 fields."""

    profile_id = _text(terminal["profile_id"], path=f"{path}.profile_id", code=code)
    source_terminal_kind = _closed_text(
        terminal["source_terminal_kind"],
        allowed=_CONTRIBUTION_ZERO_OUTPUT_BENIGN_KINDS,
        path=f"{path}.source_terminal_kind",
        code=code,
    )
    input_unit_ref = _root(
        terminal["input_unit_ref"],
        path=f"{path}.input_unit_ref",
        code=code,
    )
    input_owner_ref = _root(
        terminal["input_owner_ref"],
        path=f"{path}.input_owner_ref",
        code=code,
    )
    compiled_occurrence_root = _root(
        terminal["compiled_occurrence_root"],
        path=f"{path}.compiled_occurrence_root",
        code=code,
    )
    plan_value_root = _root(
        terminal["plan_value_root"],
        path=f"{path}.plan_value_root",
        code=code,
    )
    plan_member_ref = _root(
        terminal["plan_member_ref"],
        path=f"{path}.plan_member_ref",
        code=code,
    )
    checked_transition_outcome_root = _root(
        terminal["checked_transition_outcome_root"],
        path=f"{path}.checked_transition_outcome_root",
        code=code,
    )
    transition_check_root = _root(
        terminal["transition_check_root"],
        path=f"{path}.transition_check_root",
        code=code,
    )
    disposition_root = _root(
        terminal["disposition_root"],
        path=f"{path}.disposition_root",
        code=code,
    )
    idempotence_account_root = _root(
        terminal["idempotence_account_root"],
        path=f"{path}.idempotence_account_root",
        code=code,
    )
    affecting_work_id = _text(
        terminal["affecting_work_id"],
        path=f"{path}.affecting_work_id",
        code=code,
    )
    affected_work_id = _text(
        terminal["affected_work_id"],
        path=f"{path}.affected_work_id",
        code=code,
    )
    resolved_target_path = _reconstruct_frozen_target_path(
        terminal["resolved_target_path"],
        path=f"{path}.resolved_target_path",
        code=code,
    )
    transition_instant = _text(
        terminal["transition_instant"],
        path=f"{path}.transition_instant",
        code=code,
    )
    state_revision = _integer(
        terminal["state_revision"],
        path=f"{path}.state_revision",
        code=code,
    )
    source_member_order = _integer(
        terminal["source_member_order"],
        path=f"{path}.source_member_order",
        code=code,
    )
    return _identity_hash(
        {
            "schema": _HISTORY_INPUT_TERMINAL_SCHEMA,
            "species": "benign_no_write",
            "profile_id": profile_id,
            "source_terminal_kind": source_terminal_kind,
            "input_unit_ref": input_unit_ref,
            "input_owner_ref": input_owner_ref,
            "compiled_occurrence_root": compiled_occurrence_root,
            "plan_value_root": plan_value_root,
            "plan_member_ref": plan_member_ref,
            "checked_transition_outcome_root": checked_transition_outcome_root,
            "transition_check_root": transition_check_root,
            "disposition_root": disposition_root,
            "idempotence_account_root": idempotence_account_root,
            "affecting_work_id": affecting_work_id,
            "affected_work_id": affected_work_id,
            "resolved_target_path": resolved_target_path,
            "transition_instant": transition_instant,
            "state_revision": state_revision,
            "source_member_order": source_member_order,
        }
    )


def _reconstruct_proved_exclusion_terminal_root(
    terminal: dict[str, Primitive],
    *,
    path: str,
    code: TimelineOutputVerificationDisagreementCode,
) -> str:
    """Reconstruct one exclusion zero-output terminal root from frozen CORE-1 fields."""

    profile_id = _text(terminal["profile_id"], path=f"{path}.profile_id", code=code)
    source_terminal_kind = _closed_text(
        terminal["source_terminal_kind"],
        allowed=_CONTRIBUTION_ZERO_OUTPUT_EXCLUSION_KINDS,
        path=f"{path}.source_terminal_kind",
        code=code,
    )
    input_unit_ref = _root(
        terminal["input_unit_ref"],
        path=f"{path}.input_unit_ref",
        code=code,
    )
    input_owner_ref = _root(
        terminal["input_owner_ref"],
        path=f"{path}.input_owner_ref",
        code=code,
    )
    compiled_occurrence_root = _root(
        terminal["compiled_occurrence_root"],
        path=f"{path}.compiled_occurrence_root",
        code=code,
    )
    exclusion_relation_root = _root(
        terminal["exclusion_relation_root"],
        path=f"{path}.exclusion_relation_root",
        code=code,
    )
    affecting_work_id = _text(
        terminal["affecting_work_id"],
        path=f"{path}.affecting_work_id",
        code=code,
    )
    affected_work_id = _text(
        terminal["affected_work_id"],
        path=f"{path}.affected_work_id",
        code=code,
    )
    source_member_order = _integer(
        terminal["source_member_order"],
        path=f"{path}.source_member_order",
        code=code,
    )
    return _identity_hash(
        {
            "schema": _HISTORY_INPUT_TERMINAL_SCHEMA,
            "species": "proved_exclusion",
            "profile_id": profile_id,
            "source_terminal_kind": source_terminal_kind,
            "input_unit_ref": input_unit_ref,
            "input_owner_ref": input_owner_ref,
            "compiled_occurrence_root": compiled_occurrence_root,
            "exclusion_relation_root": exclusion_relation_root,
            "affecting_work_id": affecting_work_id,
            "affected_work_id": affected_work_id,
            "source_member_order": source_member_order,
        }
    )


def _history_input_anchor_text(
    value: Primitive,
    *,
    path: str,
    code: TimelineOutputVerificationDisagreementCode,
) -> str:
    text = _text(value, path=path, code=code)
    if not text or text != text.strip():
        _fail(code, path, "history-input account anchor must be non-blank canonical text")
    return text


def _history_input_population_root(*, stage: str, terminal_roots: list[str]) -> str:
    return _identity_hash(
        {
            "schema": _HISTORY_INPUT_POPULATION_SCHEMA,
            "stage": stage,
            "count": len(terminal_roots),
            "terminal_roots": terminal_roots,
        }
    )


def _unique_root_list(
    value: Primitive,
    *,
    path: str,
    code: TimelineOutputVerificationDisagreementCode,
) -> list[str]:
    rows = _list(value, path=path, code=code)
    roots: list[str] = []
    seen: set[str] = set()
    for index, item in enumerate(rows):
        root = _root(item, path=f"{path}[{index}]", code=code)
        if root in seen:
            _fail(code, path, "history-input terminal roots must be unique")
        seen.add(root)
        roots.append(root)
    return roots


def _contribution_zero_output_species_for_kind(
    kind: str,
    *,
    path: str,
    code: TimelineOutputVerificationDisagreementCode,
) -> str:
    """Reconstruct W1-4 species from the closed source-terminal kind partition."""

    if kind in _CONTRIBUTION_ZERO_OUTPUT_BENIGN_KINDS:
        return "benign"
    if kind in _CONTRIBUTION_ZERO_OUTPUT_EXCLUSION_KINDS:
        return "exclusion"
    if kind in _CONTRIBUTION_ZERO_OUTPUT_UNRESOLVED_KINDS:
        return "unresolved"
    _fail(
        code,
        path,
        "source terminal kind admits no contribution zero-output species",
    )


def _zero_wave_iso_date(
    value: Primitive,
    *,
    path: str,
    code: TimelineOutputVerificationDisagreementCode,
) -> str:
    """Admit one exact YYYY-MM-DD activation date."""

    text = _text(value, path=path, code=code)
    if len(text) != 10:
        _fail(code, path, "known activation value must be an exact YYYY-MM-DD date")
    try:
        parsed = _checker_datetime.date.fromisoformat(text)
    except ValueError:
        _fail(code, path, "known activation value must be an exact YYYY-MM-DD date")
    if parsed.isoformat() != text:
        _fail(code, path, "known activation value must be an exact YYYY-MM-DD date")
    return text


def _zero_wave_canonical_text(
    value: Primitive,
    *,
    path: str,
    code: TimelineOutputVerificationDisagreementCode,
) -> str:
    """Admit non-blank strip-stable text used by unresolved terminal bodies."""

    text = _text(value, path=path, code=code)
    if not text or text != text.strip():
        _fail(code, path, "value must be non-blank canonical text")
    return text


def _zero_wave_nonblank_text(
    value: Primitive,
    *,
    path: str,
    code: TimelineOutputVerificationDisagreementCode,
) -> str:
    """Admit non-blank text without strip-stability, matching ExactInfluenceScope."""

    text = _text(value, path=path, code=code)
    if not text.strip():
        _fail(code, path, "value must be non-blank text")
    return text


def _zero_wave_field_presence(
    value: Primitive,
    *,
    presence: str,
    path: str,
    code: TimelineOutputVerificationDisagreementCode,
) -> None:
    if presence == _ZERO_WAVE_FIELD_REQUIRED and value is None:
        _fail(code, path, "field is required for the source terminal kind")
    if presence == _ZERO_WAVE_FIELD_ABSENT and value is not None:
        _fail(code, path, "field must be absent for the source terminal kind")


def _zero_wave_scope_wire(
    value: Primitive,
    *,
    path: str,
    expected_kind: str,
    code: TimelineOutputVerificationDisagreementCode,
) -> dict[str, Primitive]:
    """Reconstruct the closed influence-scope wire used by terminal roots."""

    scope = _mapping(value, path=path, fields=_ZERO_WAVE_SCOPE_FIELDS, code=code)
    kind = _closed_text(
        scope["kind"],
        allowed=frozenset({_ZERO_WAVE_SCOPE_EXACT, _ZERO_WAVE_SCOPE_UNKNOWN}),
        path=f"{path}.kind",
        code=code,
    )
    if kind != expected_kind:
        _fail(
            code,
            f"{path}.kind",
            "scope exactness does not follow the source terminal kind",
        )
    if kind == _ZERO_WAVE_SCOPE_EXACT:
        write_region_rows = _list(
            scope["write_region"], path=f"{path}.write_region", code=code
        )
        if not write_region_rows:
            _fail(code, f"{path}.write_region", "exact scope requires a non-empty write region")
        write_region: list[Primitive] = []
        for index, raw_pair in enumerate(write_region_rows):
            pair_path = f"{path}.write_region[{index}]"
            pair = _list(raw_pair, path=pair_path, code=code)
            if len(pair) != 2:
                _fail(code, pair_path, "write-region pair must have kind and label")
            region_kind = _zero_wave_canonical_text(
                pair[0], path=f"{pair_path}[0]", code=code
            )
            region_label = _text(pair[1], path=f"{pair_path}[1]", code=code)
            if region_label != region_label.strip():
                _fail(code, f"{pair_path}[1]", "write-region label must be canonical text")
            write_region.append([region_kind, region_label])
        dependency_rows = _list(
            scope["dependency_paths"], path=f"{path}.dependency_paths", code=code
        )
        dependency_paths: list[str] = []
        for index, raw_dependency in enumerate(dependency_rows):
            # ExactInfluenceScope admits nonblank opaque coordinates without
            # strip-stability; preserve that owner contract (do not trim).
            dependency_paths.append(
                _zero_wave_nonblank_text(
                    raw_dependency,
                    path=f"{path}.dependency_paths[{index}]",
                    code=code,
                )
            )
        return {
            "kind": _ZERO_WAVE_SCOPE_EXACT,
            "write_region": write_region,
            "dependency_paths": dependency_paths,
        }
    if scope["write_region"] is not None or scope["dependency_paths"] is not None:
        _fail(
            code,
            path,
            "unknown scope must carry null write_region and dependency_paths",
        )
    return {
        "kind": _ZERO_WAVE_SCOPE_UNKNOWN,
        "write_region": None,
        "dependency_paths": None,
    }


def _zero_wave_activation_wire(
    value: Primitive,
    *,
    path: str,
    expected_kind: str,
    code: TimelineOutputVerificationDisagreementCode,
) -> dict[str, Primitive]:
    """Reconstruct the closed activation wire used by terminal roots."""

    activation = _mapping(
        value, path=path, fields=_ZERO_WAVE_ACTIVATION_FIELDS, code=code
    )
    kind = _closed_text(
        activation["kind"],
        allowed=frozenset(
            {_ZERO_WAVE_ACTIVATION_KNOWN, _ZERO_WAVE_ACTIVATION_UNKNOWN}
        ),
        path=f"{path}.kind",
        code=code,
    )
    if kind != expected_kind:
        _fail(
            code,
            f"{path}.kind",
            "activation knowledge does not follow the source terminal kind",
        )
    if kind == _ZERO_WAVE_ACTIVATION_KNOWN:
        return {
            "kind": _ZERO_WAVE_ACTIVATION_KNOWN,
            "value": _zero_wave_iso_date(
                activation["value"], path=f"{path}.value", code=code
            ),
        }
    if activation["value"] is not None:
        _fail(code, f"{path}.value", "unknown activation value must be null")
    return {"kind": _ZERO_WAVE_ACTIVATION_UNKNOWN, "value": None}


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _DerivedUnresolvedTerminalRow:
    terminal_root: str
    influence_root: str
    source_terminal_kind: str
    unknown_order: int
    order_value: int


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _ReconstructedInfluenceAccount:
    influence_account_root: str
    terminal_roots: tuple[str, ...]
    derived_rows: tuple[_DerivedUnresolvedTerminalRow, ...]


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _ReconstructedHistoryInputCarriers:
    history_input_account_root: str
    influence_account_root: str
    influence_count: int


def _reconstruct_influence_account_root_from_unresolved_terminal_rows(
    terminal_rows: Sequence[Primitive],
    *,
    path: str,
    affected_work_id: str,
    account_profile_id: str,
    account_affecting_work_id: str,
    carried_influence_account_root: str,
    carried_influence_count: int | None,
    code: TimelineOutputVerificationDisagreementCode,
) -> _ReconstructedInfluenceAccount:
    """Reconstruct influence custody from frozen unresolved-terminal bodies."""

    if not terminal_rows:
        _fail(
            code,
            f"{path}.unresolved_terminals",
            "nonempty unresolved influence requires reconstructible terminal bodies",
        )
    derived_rows: list[_DerivedUnresolvedTerminalRow] = []
    seen_terminal_roots: set[str] = set()
    seen_input_unit_keys: set[tuple[str, str, str | None]] = set()
    for index, raw_terminal in enumerate(terminal_rows):
        terminal_path = f"{path}.unresolved_terminals[{index}]"
        terminal = _mapping(
            raw_terminal,
            path=terminal_path,
            fields=_ZERO_WAVE_UNRESOLVED_TERMINAL_FIELDS,
            code=code,
        )
        profile_id = _history_input_anchor_text(
            terminal["profile_id"], path=f"{terminal_path}.profile_id", code=code
        )
        if profile_id != account_profile_id:
            _fail(
                code,
                f"{terminal_path}.profile_id",
                "retained unresolved terminal profile does not anchor the source account",
            )
        source_terminal_kind = _closed_text(
            terminal["source_terminal_kind"],
            allowed=_ZERO_WAVE_UNRESOLVED_KINDS,
            path=f"{terminal_path}.source_terminal_kind",
            code=code,
        )
        constraints = _ZERO_WAVE_UNRESOLVED_KIND_CONSTRAINTS[source_terminal_kind]
        input_unit_ref = _root(
            terminal["input_unit_ref"],
            path=f"{terminal_path}.input_unit_ref",
            code=code,
        )
        _zero_wave_field_presence(
            terminal["input_owner_ref"],
            presence=constraints["input_owner_ref"],
            path=f"{terminal_path}.input_owner_ref",
            code=code,
        )
        input_owner_ref = _optional_root(
            terminal["input_owner_ref"],
            path=f"{terminal_path}.input_owner_ref",
            code=code,
        )
        input_unit_key = (source_terminal_kind, input_unit_ref, input_owner_ref)
        if input_unit_key in seen_input_unit_keys:
            _fail(
                code,
                terminal_path,
                "retained unresolved terminals contain a duplicate input unit",
            )
        seen_input_unit_keys.add(input_unit_key)
        _zero_wave_field_presence(
            terminal["source_member_order"],
            presence=constraints["source_member_order"],
            path=f"{terminal_path}.source_member_order",
            code=code,
        )
        source_member_order = _optional_integer(
            terminal["source_member_order"],
            path=f"{terminal_path}.source_member_order",
            code=code,
        )
        terminal_affected_work_id = _history_input_anchor_text(
            terminal["affected_work_id"],
            path=f"{terminal_path}.affected_work_id",
            code=code,
        )
        if terminal_affected_work_id != affected_work_id:
            _fail(
                code,
                f"{terminal_path}.affected_work_id",
                "retained unresolved terminal does not anchor the composition affected work",
            )
        _zero_wave_field_presence(
            terminal["affecting_work_id"],
            presence=constraints["affecting_work_id"],
            path=f"{terminal_path}.affecting_work_id",
            code=code,
        )
        affecting_work_id_value = terminal["affecting_work_id"]
        affecting_work_id = (
            None
            if affecting_work_id_value is None
            else _history_input_anchor_text(
                affecting_work_id_value,
                path=f"{terminal_path}.affecting_work_id",
                code=code,
            )
        )
        if (
            affecting_work_id is not None
            and affecting_work_id != account_affecting_work_id
        ):
            _fail(
                code,
                f"{terminal_path}.affecting_work_id",
                "retained unresolved terminal does not anchor the source affecting work",
            )
        _zero_wave_field_presence(
            terminal["compiled_occurrence_root"],
            presence=constraints["compiled_occurrence_root"],
            path=f"{terminal_path}.compiled_occurrence_root",
            code=code,
        )
        compiled_occurrence_root = _optional_root(
            terminal["compiled_occurrence_root"],
            path=f"{terminal_path}.compiled_occurrence_root",
            code=code,
        )
        _zero_wave_field_presence(
            terminal["plan_member_ref"],
            presence=constraints["plan_member_ref"],
            path=f"{terminal_path}.plan_member_ref",
            code=code,
        )
        plan_member_ref = _optional_root(
            terminal["plan_member_ref"],
            path=f"{terminal_path}.plan_member_ref",
            code=code,
        )
        _zero_wave_field_presence(
            terminal["checked_transition_outcome_root"],
            presence=constraints["checked_transition_outcome_root"],
            path=f"{terminal_path}.checked_transition_outcome_root",
            code=code,
        )
        checked_transition_outcome_root = _optional_root(
            terminal["checked_transition_outcome_root"],
            path=f"{terminal_path}.checked_transition_outcome_root",
            code=code,
        )
        _zero_wave_field_presence(
            terminal["outer_result_reason"],
            presence=constraints["outer_result_reason"],
            path=f"{terminal_path}.outer_result_reason",
            code=code,
        )
        outer_result_reason_value = terminal["outer_result_reason"]
        outer_result_reason = (
            None
            if outer_result_reason_value is None
            else _zero_wave_canonical_text(
                outer_result_reason_value,
                path=f"{terminal_path}.outer_result_reason",
                code=code,
            )
        )
        upstream_unresolved_root = _root(
            terminal["upstream_unresolved_root"],
            path=f"{terminal_path}.upstream_unresolved_root",
            code=code,
        )
        scope_wire = _zero_wave_scope_wire(
            terminal["scope"],
            path=f"{terminal_path}.scope",
            expected_kind=constraints["scope"],
            code=code,
        )
        activation_wire = _zero_wave_activation_wire(
            terminal["activation"],
            path=f"{terminal_path}.activation",
            expected_kind=constraints["activation"],
            code=code,
        )
        reason_code_rows = _list(
            terminal["reason_codes"],
            path=f"{terminal_path}.reason_codes",
            code=code,
        )
        if not reason_code_rows:
            _fail(
                code,
                f"{terminal_path}.reason_codes",
                "retained unresolved terminal requires non-empty reason codes",
            )
        reason_codes = [
            _zero_wave_canonical_text(
                reason,
                path=f"{terminal_path}.reason_codes[{reason_index}]",
                code=code,
            )
            for reason_index, reason in enumerate(reason_code_rows)
        ]
        terminal_root = _identity_hash(
            {
                "schema": _HISTORY_INPUT_TERMINAL_SCHEMA,
                "species": "required_effect_unresolved",
                "profile_id": profile_id,
                "source_terminal_kind": source_terminal_kind,
                "input_unit_ref": input_unit_ref,
                "input_owner_ref": input_owner_ref,
                "source_member_order": source_member_order,
                "affected_work_id": terminal_affected_work_id,
                "affecting_work_id": affecting_work_id,
                "compiled_occurrence_root": compiled_occurrence_root,
                "plan_member_ref": plan_member_ref,
                "checked_transition_outcome_root": checked_transition_outcome_root,
                "outer_result_reason": outer_result_reason,
                "upstream_unresolved_root": upstream_unresolved_root,
                "scope": scope_wire,
                "activation": activation_wire,
                "reason_codes": reason_codes,
            }
        )
        if terminal_root in seen_terminal_roots:
            _fail(
                code,
                terminal_path,
                "retained unresolved terminal roots must be unique",
            )
        seen_terminal_roots.add(terminal_root)
        influence_root = _identity_hash(
            {
                "schema": _REQUIRED_EFFECT_INFLUENCE_SCHEMA,
                "history_input_terminal_root": terminal_root,
                "source_terminal_kind": source_terminal_kind,
                "affected_work_id": terminal_affected_work_id,
                "affecting_work_id": affecting_work_id,
                "compiled_occurrence_root": compiled_occurrence_root,
                "plan_member_ref": plan_member_ref,
                "checked_transition_outcome_root": checked_transition_outcome_root,
                "upstream_unresolved_root": upstream_unresolved_root,
                "scope": scope_wire,
                "activation": activation_wire,
                "reason_codes": reason_codes,
                "discharge": _INFLUENCE_DISCHARGE_UNDISCHARGED,
            }
        )
        unknown_order = 1 if source_member_order is None else 0
        order_value = 0 if source_member_order is None else source_member_order
        derived_rows.append(
            _DerivedUnresolvedTerminalRow(
                terminal_root=terminal_root,
                influence_root=influence_root,
                source_terminal_kind=source_terminal_kind,
                unknown_order=unknown_order,
                order_value=order_value,
            )
        )
    influence_ordered_rows = sorted(derived_rows, key=lambda row: row.terminal_root)
    if [row.terminal_root for row in derived_rows] != [
        row.terminal_root for row in influence_ordered_rows
    ]:
        _fail(
            code,
            f"{path}.unresolved_terminals",
            "retained unresolved terminals must be in ascending terminal-root order",
        )
    if carried_influence_count is not None and len(influence_ordered_rows) != (
        carried_influence_count
    ):
        _fail(
            code,
            f"{path}.influence_count",
            "retained influence count does not equal the reconstructed unresolved population",
        )
    expected_influence_account_root = _identity_hash(
        {
            "schema": _INFLUENCE_ACCOUNT_SCHEMA,
            "affected_work_id": affected_work_id,
            "influence_count": len(influence_ordered_rows),
            "influence_roots": [row.influence_root for row in influence_ordered_rows],
        }
    )
    if carried_influence_account_root != expected_influence_account_root:
        _fail(
            TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH,
            f"{path}.influence_account_root",
            "retained influence account root does not reconstruct from unresolved terminals",
        )
    return _ReconstructedInfluenceAccount(
        influence_account_root=expected_influence_account_root,
        terminal_roots=tuple(row.terminal_root for row in influence_ordered_rows),
        derived_rows=tuple(derived_rows),
    )


def _reconstruct_zero_wave_retained_influence_detail(
    retained_influence_value: Primitive,
    *,
    path: str,
    affected_work_id: str,
    code: TimelineOutputVerificationDisagreementCode,
) -> _ReconstructedInfluenceAccount:
    """Reconstruct retained unresolved influence from terminal bodies.

    Mirrors ``derive_timeline_required_effect_influence`` over the retained
    unresolved-terminal population and reconstructs the claimed source-history
    account root from the same population plus retained account anchors.
    Root/count-only assertions and terminals outside the canonical unresolved
    grammar are refused.
    """

    retained_influence = _mapping(
        retained_influence_value,
        path=path,
        fields=_ZERO_WAVE_RETAINED_INFLUENCE_FIELDS,
        code=code,
    )
    if retained_influence["schema"] != _ZERO_WAVE_RETAINED_INFLUENCE_SCHEMA:
        _fail(
            TimelineOutputVerificationDisagreementCode.SCHEMA_PROFILE,
            f"{path}.schema",
            "zero-wave retained-influence schema is unsupported",
        )
    carried_influence_account_root = _root(
        retained_influence["influence_account_root"],
        path=f"{path}.influence_account_root",
        code=code,
    )
    carried_influence_count = _integer(
        retained_influence["influence_count"],
        path=f"{path}.influence_count",
        minimum=1,
        code=code,
    )
    carried_source_history_root = _root(
        retained_influence["source_history_input_account_root"],
        path=f"{path}.source_history_input_account_root",
        code=code,
    )
    account_profile_id = _history_input_anchor_text(
        retained_influence["profile_id"],
        path=f"{path}.profile_id",
        code=code,
    )
    account_affecting_work_id = _history_input_anchor_text(
        retained_influence["affecting_work_id"],
        path=f"{path}.affecting_work_id",
        code=code,
    )
    source_account_roots_root = _optional_root(
        retained_influence["source_account_roots_root"],
        path=f"{path}.source_account_roots_root",
        code=code,
    )
    source_compilation_provenance_root = _optional_root(
        retained_influence["source_compilation_provenance_root"],
        path=f"{path}.source_compilation_provenance_root",
        code=code,
    )
    terminal_rows = _list(
        retained_influence["unresolved_terminals"],
        path=f"{path}.unresolved_terminals",
        code=code,
    )
    if not terminal_rows:
        _fail(
            code,
            f"{path}.unresolved_terminals",
            "zero-wave retained influence requires reconstructible unresolved terminals",
        )
    has_checked_stage = False
    has_compilation_stage = False
    for index, raw_terminal in enumerate(terminal_rows):
        terminal_path = f"{path}.unresolved_terminals[{index}]"
        terminal = _mapping(
            raw_terminal,
            path=terminal_path,
            fields=_ZERO_WAVE_UNRESOLVED_TERMINAL_FIELDS,
            code=code,
        )
        source_terminal_kind = _closed_text(
            terminal["source_terminal_kind"],
            allowed=_ZERO_WAVE_UNRESOLVED_KINDS,
            path=f"{terminal_path}.source_terminal_kind",
            code=code,
        )
        if source_terminal_kind == _SOURCE_COMPILATION_UNRESOLVED_KIND:
            has_compilation_stage = True
        else:
            has_checked_stage = True
    reconstructed_influence = (
        _reconstruct_influence_account_root_from_unresolved_terminal_rows(
            terminal_rows,
            path=path,
            affected_work_id=affected_work_id,
            account_profile_id=account_profile_id,
            account_affecting_work_id=account_affecting_work_id,
            carried_influence_account_root=carried_influence_account_root,
            carried_influence_count=carried_influence_count,
            code=code,
        )
    )
    expected_influence_account_root = reconstructed_influence.influence_account_root
    influence_terminal_roots = reconstructed_influence.terminal_roots
    if has_compilation_stage and source_compilation_provenance_root is None:
        _fail(
            code,
            f"{path}.source_compilation_provenance_root",
            "source-compilation unresolved terminals require retained provenance custody",
        )
    if has_checked_stage and source_account_roots_root is None:
        _fail(
            code,
            f"{path}.source_account_roots_root",
            "checked-stage unresolved terminals require retained source-account roots",
        )
    if (
        source_compilation_provenance_root is not None
        and not has_compilation_stage
        and source_account_roots_root is None
    ):
        _fail(
            code,
            f"{path}.source_compilation_provenance_root",
            "source-compilation provenance without matching unresolved terminals is refused",
        )
    if not has_checked_stage and not has_compilation_stage:
        _fail(
            code,
            f"{path}.unresolved_terminals",
            "zero-wave retained influence requires reconstructible unresolved terminals",
        )
    encoding_ordered_rows = sorted(
        reconstructed_influence.derived_rows,
        key=lambda row: (
            row.unknown_order,
            row.order_value,
            row.source_terminal_kind,
            row.terminal_root,
        ),
    )
    member_terminal_roots = [
        row.terminal_root
        for row in encoding_ordered_rows
        if row.source_terminal_kind not in _ZERO_WAVE_ACCOUNT_RESIDUAL_KINDS
    ]
    residual_terminal_roots = [
        row.terminal_root
        for row in encoding_ordered_rows
        if row.source_terminal_kind in _ZERO_WAVE_ACCOUNT_RESIDUAL_KINDS
    ]
    account_schema = (
        _HISTORY_INPUT_ACCOUNT_SCHEMA_V2
        if source_compilation_provenance_root is not None
        else _HISTORY_INPUT_ACCOUNT_SCHEMA
    )
    source_account_payload: dict[str, Primitive] = {
        "schema": account_schema,
        "profile_id": account_profile_id,
        "affecting_work_id": account_affecting_work_id,
        "affected_work_id": affected_work_id,
        "member_terminal_count": len(member_terminal_roots),
        "account_residual_terminal_count": len(residual_terminal_roots),
        "committed_version_terminal_count": 0,
        "benign_no_write_terminal_count": 0,
        "proved_exclusion_terminal_count": 0,
        "unresolved_required_effect_terminal_count": len(influence_terminal_roots),
        "invalid_or_unreadable_terminal_count": 0,
        "member_terminal_population_root": _history_input_population_root(
            stage="member",
            terminal_roots=member_terminal_roots,
        ),
        "account_residual_terminal_population_root": _history_input_population_root(
            stage="account_residual",
            terminal_roots=residual_terminal_roots,
        ),
        "contribution_occurrence_roots": [],
        "influence_account_root": expected_influence_account_root,
    }
    if source_account_roots_root is not None:
        source_account_payload["source_account_roots_root"] = source_account_roots_root
    if source_compilation_provenance_root is not None:
        source_account_payload["source_compilation_provenance_root"] = (
            source_compilation_provenance_root
        )
    expected_source_history_root = _identity_hash(source_account_payload)
    if carried_source_history_root != expected_source_history_root:
        _fail(
            TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH,
            f"{path}.source_history_input_account_root",
            "source-history account root does not reconstruct from retained unresolved terminals",
        )
    return reconstructed_influence


def _reconstruct_zero_wave_retained_unresolved_influence(
    retained_influence_value: Primitive,
    *,
    path: str,
    affected_work_id: str,
    code: TimelineOutputVerificationDisagreementCode,
) -> str:
    return _reconstruct_zero_wave_retained_influence_detail(
        retained_influence_value,
        path=path,
        affected_work_id=affected_work_id,
        code=code,
    ).influence_account_root


def _reconstruct_zero_wave_retained_influence_population(
    population_value: Primitive,
    *,
    path: str,
    affected_work_id: str,
    code: TimelineOutputVerificationDisagreementCode,
) -> tuple[str, str]:
    population = _mapping(
        population_value,
        path=path,
        fields=_ZERO_WAVE_RETAINED_INFLUENCE_POPULATION_FIELDS,
        code=code,
    )
    if population["schema"] != _ZERO_WAVE_RETAINED_INFLUENCE_POPULATION_SCHEMA:
        _fail(
            TimelineOutputVerificationDisagreementCode.SCHEMA_PROFILE,
            f"{path}.schema",
            "zero-wave retained-influence population schema is unsupported",
        )
    carried_population_root = _root(
        population["population_root"],
        path=f"{path}.population_root",
        code=code,
    )
    carried_union_root = _root(
        population["union_influence_account_root"],
        path=f"{path}.union_influence_account_root",
        code=code,
    )
    rows = _list(population["rows"], path=f"{path}.rows", code=code)
    if len(rows) < 2:
        _fail(
            code,
            f"{path}.rows",
            "zero-wave retained-influence population requires at least two rows",
        )
    row_roots: list[str] = []
    union_rows: list[tuple[str, str]] = []
    for index, raw_row in enumerate(rows):
        row_path = f"{path}.rows[{index}]"
        row = _mapping(
            raw_row,
            path=row_path,
            fields=_ZERO_WAVE_RETAINED_INFLUENCE_ACCOUNT_FIELDS,
            code=code,
        )
        if row["schema"] != _ZERO_WAVE_RETAINED_INFLUENCE_ACCOUNT_SCHEMA:
            _fail(
                TimelineOutputVerificationDisagreementCode.SCHEMA_PROFILE,
                f"{row_path}.schema",
                "zero-wave retained-influence account schema is unsupported",
            )
        source_work_id = _history_input_anchor_text(
            row["source_work_id"],
            path=f"{row_path}.source_work_id",
            code=code,
        )
        source_slot_order = _integer(
            row["source_slot_order"],
            path=f"{row_path}.source_slot_order",
            minimum=0,
            code=code,
        )
        nested = _mapping(
            row["retained_unresolved_influence"],
            path=f"{row_path}.retained_unresolved_influence",
            fields=_ZERO_WAVE_RETAINED_INFLUENCE_FIELDS,
            code=code,
        )
        nested_affecting_work_id = _history_input_anchor_text(
            nested["affecting_work_id"],
            path=f"{row_path}.retained_unresolved_influence.affecting_work_id",
            code=code,
        )
        if nested_affecting_work_id != source_work_id:
            _fail(
                code,
                f"{row_path}.retained_unresolved_influence.affecting_work_id",
                "retained influence row affecting work differs from its source slot",
            )
        detail = _reconstruct_zero_wave_retained_influence_detail(
            nested,
            path=f"{row_path}.retained_unresolved_influence",
            affected_work_id=affected_work_id,
            code=code,
        )
        nested_count = _integer(
            nested["influence_count"],
            path=f"{row_path}.retained_unresolved_influence.influence_count",
            minimum=1,
            code=code,
        )
        source_history_root = _root(
            nested["source_history_input_account_root"],
            path=(
                f"{row_path}.retained_unresolved_influence."
                "source_history_input_account_root"
            ),
            code=code,
        )
        expected_row_root = _identity_hash(
            {
                "schema": _ZERO_WAVE_RETAINED_INFLUENCE_ACCOUNT_SCHEMA,
                "source_work_id": source_work_id,
                "source_slot_order": source_slot_order,
                "history_input_account_root": source_history_root,
                "influence_account_root": detail.influence_account_root,
                "influence_count": nested_count,
            }
        )
        supplied_row_root = _root(
            row["account_row_root"],
            path=f"{row_path}.account_row_root",
            code=code,
        )
        if supplied_row_root != expected_row_root:
            _fail(
                TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH,
                f"{row_path}.account_row_root",
                "retained influence row root does not reconstruct",
            )
        row_roots.append(expected_row_root)
        union_rows.extend(
            (derived.terminal_root, derived.influence_root)
            for derived in detail.derived_rows
        )
    expected_population_root = _identity_hash(
        {
            "schema": _ZERO_WAVE_RETAINED_INFLUENCE_POPULATION_SCHEMA,
            "account_row_roots": row_roots,
        }
    )
    if carried_population_root != expected_population_root:
        _fail(
            TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH,
            f"{path}.population_root",
            "retained influence population root does not reconstruct",
        )
    ordered_union = sorted(union_rows, key=lambda item: item[0])
    terminal_roots = [terminal_root for terminal_root, _ in ordered_union]
    if len(terminal_roots) != len(set(terminal_roots)):
        _fail(
            code,
            f"{path}.rows",
            "retained influence population contains duplicate terminal roots",
        )
    expected_union_root = _identity_hash(
        {
            "schema": _INFLUENCE_ACCOUNT_SCHEMA,
            "affected_work_id": affected_work_id,
            "influence_count": len(ordered_union),
            "influence_roots": [
                influence_root for _, influence_root in ordered_union
            ],
        }
    )
    if carried_union_root != expected_union_root:
        _fail(
            TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH,
            f"{path}.union_influence_account_root",
            "retained influence population union root does not reconstruct",
        )
    return expected_population_root, expected_union_root


_ORDINARY_HISTORY_PROCESS_SOURCE_SUBJECT_SCHEMA = (
    "timeline.ordinary_history_composition_process_source_subject.v2"
)
_ORDINARY_HISTORY_EXPECTED_POPULATION_SCHEMA = (
    "timeline.ordinary_history_composition_expected_population.v1"
)
_ORDINARY_HISTORY_COMPOSITION_INTERNAL_SCHEMA = (
    "timeline.ordinary_history_composition.internal.v1"
)
_ORDINARY_HISTORY_SOURCE_RUN_SCHEMA = (
    "timeline.ordinary_history_composition_source_run.v1"
)


def _ordinary_history_process_source_subject_root(
    *,
    source_work_id: str,
    affected_work_id: str,
) -> str:
    """Source subject is the work pair; sequence order is evidence elsewhere."""

    return _identity_hash(
        {
            "schema": _ORDINARY_HISTORY_PROCESS_SOURCE_SUBJECT_SCHEMA,
            "source_work_id": source_work_id,
            "affected_work_id": affected_work_id,
        }
    )


def _reconstruct_ordinary_history_source_run_root(
    *,
    selected_source_work_ids: list[str],
    source_subject_roots: list[str],
) -> str:
    return _identity_hash(
        {
            "schema": _ORDINARY_HISTORY_SOURCE_RUN_SCHEMA,
            "selected_source_work_ids": selected_source_work_ids,
            "source_subject_roots": source_subject_roots,
        }
    )


def _zero_output_receipt_relation_from_frozen_history(
    history: dict[str, Primitive],
    *,
    history_path: str,
    code: TimelineOutputVerificationDisagreementCode,
) -> dict[str, Primitive]:
    """Rebuild the W1-4 receipt relation carried inside frozen history-input."""

    account_terminals = _list(
        history["zero_output_terminals"],
        path=f"{history_path}.zero_output_terminals",
        code=code,
    )
    expected_receipts: list[dict[str, Primitive]] = []
    expected_terminals: list[dict[str, Primitive]] = []
    seen_roots: set[str] = set()
    influence_total = 0
    for index, terminal_value in enumerate(account_terminals):
        terminal_path = f"{history_path}.zero_output_terminals[{index}]"
        terminal = _mapping(
            terminal_value,
            path=terminal_path,
            fields=frozenset({"terminal_root", "source_terminal_kind", "species"}),
            code=code,
        )
        terminal_root = _root(
            terminal["terminal_root"],
            path=f"{terminal_path}.terminal_root",
            code=code,
        )
        if terminal_root in seen_roots:
            _fail(code, terminal_path, "zero-output terminal roots must be unique")
        seen_roots.add(terminal_root)
        kind = _text(
            terminal["source_terminal_kind"],
            path=f"{terminal_path}.source_terminal_kind",
            code=code,
        )
        species = _text(
            terminal["species"],
            path=f"{terminal_path}.species",
            code=code,
        )
        if species not in _CONTRIBUTION_ZERO_OUTPUT_SPECIES:
            _fail(code, f"{terminal_path}.species", "zero-output species is closed")
        if species != _contribution_zero_output_species_for_kind(
            kind,
            path=f"{terminal_path}.source_terminal_kind",
            code=code,
        ):
            _fail(
                code,
                f"{terminal_path}.species",
                "zero-output species does not follow the source terminal kind",
            )
        influence_count = 1 if species == "unresolved" else 0
        influence_total += influence_count
        expected_terminal: dict[str, Primitive] = {
            "terminal_root": terminal_root,
            "source_terminal_kind": kind,
            "species": species,
        }
        expected_terminals.append(expected_terminal)
        expected_receipt: dict[str, Primitive] = {
            "schema": _CONTRIBUTION_ZERO_OUTPUT_RECEIPT_SCHEMA,
            "terminal_root": terminal_root,
            "source_terminal_kind": kind,
            "species": species,
            "influence_count": influence_count,
        }
        expected_receipt["receipt_root"] = _identity_hash(expected_receipt)
        expected_receipts.append(expected_receipt)
    ordered_pairs = sorted(
        zip(expected_terminals, expected_receipts, strict=True),
        key=lambda pair: str(pair[0]["terminal_root"]),
    )
    ordered_terminals = [pair[0] for pair in ordered_pairs]
    ordered_receipts = [pair[1] for pair in ordered_pairs]
    if _canonical_bytes(account_terminals) != _canonical_bytes(ordered_terminals):
        _fail(
            code,
            f"{history_path}.zero_output_terminals",
            "contribution history-input zero-output terminals are not canonically ordered",
        )
    return {
        "schema": _CONTRIBUTION_ZERO_OUTPUT_RECEIPTS_SCHEMA,
        "terminals": ordered_terminals,
        "receipts": ordered_receipts,
        "influence_count": influence_total,
    }


def _reconstruct_embedded_v4_history_input_carriers(
    history: dict[str, Primitive],
    *,
    history_path: str,
    producers: tuple[_ProducerFact, ...],
    produced_outputs: Primitive,
    unresolved_terminal_bodies: Sequence[Primitive] | None,
    code: TimelineOutputVerificationDisagreementCode,
) -> _ReconstructedHistoryInputCarriers:
    """Recompute history-input and influence roots from embedded frozen history.

    The generic frozen history grammar carries no unresolved terminal bodies;
    the ordinary original-custody grammar supplies them separately and this
    function reconstructs each one when the unresolved population is positive
    and rejects any when it is zero.
    """

    if history["schema"] != _CHECKED_TRANSITION_HISTORY_INPUT_FROZEN_SCHEMA:
        _fail(
            code,
            f"{history_path}.schema",
            "embedded retained-account history schema is unsupported",
        )
    profile_id = _history_input_anchor_text(
        history["profile_id"],
        path=f"{history_path}.profile_id",
        code=code,
    )
    affecting_work_id = _history_input_anchor_text(
        history["affecting_work_id"],
        path=f"{history_path}.affecting_work_id",
        code=code,
    )
    affected_work_id = _history_input_anchor_text(
        history["affected_work_id"],
        path=f"{history_path}.affected_work_id",
        code=code,
    )
    source_account_roots_root: str | None = None
    source_compilation_provenance_root: str | None = None
    if "source_account_roots" in history:
        source_roots = _mapping(
            history["source_account_roots"],
            path=f"{history_path}.source_account_roots",
            fields=_SOURCE_ACCOUNT_ROOTS_FIELDS,
            code=code,
        )
        checked_input_account_root = _root(
            source_roots["checked_input_account_root"],
            path=f"{history_path}.source_account_roots.checked_input_account_root",
            code=code,
        )
        checked_closure_root = _root(
            source_roots["checked_closure_root"],
            path=f"{history_path}.source_account_roots.checked_closure_root",
            code=code,
        )
        checked_plan_account_root = _root(
            source_roots["checked_plan_account_root"],
            path=f"{history_path}.source_account_roots.checked_plan_account_root",
            code=code,
        )
        plan_value_root = _optional_root(
            source_roots["plan_value_root"],
            path=f"{history_path}.source_account_roots.plan_value_root",
            code=code,
        )
        checked_transition_root = _optional_root(
            source_roots["checked_transition_root"],
            path=f"{history_path}.source_account_roots.checked_transition_root",
            code=code,
        )
        checked_disposition_root = _optional_root(
            source_roots["checked_disposition_root"],
            path=f"{history_path}.source_account_roots.checked_disposition_root",
            code=code,
        )
        source_account_roots_root = _identity_hash(
            {
                "schema": _SOURCE_ACCOUNT_ROOTS_SCHEMA,
                "checked_input_account_root": checked_input_account_root,
                "checked_closure_root": checked_closure_root,
                "checked_plan_account_root": checked_plan_account_root,
                "plan_value_root": plan_value_root,
                "checked_transition_root": checked_transition_root,
                "checked_disposition_root": checked_disposition_root,
            }
        )
    if "source_compilation_provenance" in history:
        provenance_value = history["source_compilation_provenance"]
        if not _is_exact_mapping(provenance_value):
            _fail(
                code,
                f"{history_path}.source_compilation_provenance",
                "embedded compilation provenance must be an object",
            )
        source_compilation_provenance_root = (
            _reconstruct_frozen_source_compilation_provenance_root(
                provenance_value,
                path=f"{history_path}.source_compilation_provenance",
                code=code,
            )
        )
    carried_influence_account_root = _root(
        history["influence_account_root"],
        path=f"{history_path}.influence_account_root",
        code=code,
    )
    member_terminal_roots = _unique_root_list(
        history["member_terminal_roots"],
        path=f"{history_path}.member_terminal_roots",
        code=code,
    )
    residual_terminal_roots = _unique_root_list(
        history["account_residual_terminal_roots"],
        path=f"{history_path}.account_residual_terminal_roots",
        code=code,
    )
    if len(member_terminal_roots) + len(residual_terminal_roots) != len(
        set(member_terminal_roots) | set(residual_terminal_roots)
    ):
        _fail(
            code,
            f"{history_path}.member_terminal_roots",
            "member and residual terminal roots must be disjoint",
        )
    contribution_producers = {
        producer.producer_root: producer
        for producer in producers
        if producer.variant == "committed_contribution"
    }
    occurrence_roots = [
        _root(
            item,
            path=f"{history_path}.contribution_occurrence_roots[{index}]",
            code=code,
        )
        for index, item in enumerate(
            _list(
                history["contribution_occurrence_roots"],
                path=f"{history_path}.contribution_occurrence_roots",
                code=code,
            )
        )
    ]
    producer_roots = sorted(
        producer.primary_fact_root for producer in contribution_producers.values()
    )
    if sorted(occurrence_roots) != producer_roots or len(occurrence_roots) != len(
        set(occurrence_roots)
    ):
        _fail(
            code,
            f"{history_path}.contribution_occurrence_roots",
            "embedded history contribution occurrences do not join declared producers",
        )
    committed_terminals = _list(
        history["committed_terminals"],
        path=f"{history_path}.committed_terminals",
        code=code,
    )
    if len(committed_terminals) != len(occurrence_roots):
        _fail(
            code,
            f"{history_path}.committed_terminals",
            "committed terminals do not join contribution occurrence roots",
        )
    reconstructed_committed_roots: list[str] = []
    if committed_terminals:
        ledger = _mapping(
            produced_outputs,
            path="account.produced_outputs",
            fields=frozenset({"schema", "population_root", "rows", "output_occurrence_terminals"}),
            code=code,
        )
        version_by_producer: dict[str, dict[str, Primitive]] = {}
        for index, raw in enumerate(
            _list(ledger["rows"], path="account.produced_outputs.rows", code=code)
        ):
            if not _is_exact_mapping(raw):
                _fail(code, f"{history_path}.committed_terminals", "produced row must be an object")
            output_role = _text(
                raw["output_role"],
                path=f"account.produced_outputs.rows[{index}].output_role",
                code=code,
            )
            if output_role != "committed_contribution_primary":
                continue
            producer_root = _root(
                raw["producer_root"],
                path=f"account.produced_outputs.rows[{index}].producer_root",
                code=code,
            )
            if producer_root in version_by_producer:
                _fail(
                    code,
                    f"account.produced_outputs.rows[{index}].producer_root",
                    "committed-contribution producer landed more than one primary version",
                )
            version_by_producer[producer_root] = _intrinsic_version(
                raw["final_version"],
                path=f"account.produced_outputs.rows[{index}].final_version",
                require_contribution_origin=True,
            )
        committed_path = f"{history_path}.committed_terminals"
        for index, terminal_value in enumerate(committed_terminals):
            terminal_path = f"{committed_path}[{index}]"
            terminal = _mapping(
                terminal_value,
                path=terminal_path,
                fields=_COMMITTED_TERMINAL_FROZEN_FIELDS,
                code=code,
            )
            candidate = _reconstruct_committed_contribution_candidate(
                terminal,
                path=terminal_path,
                code=code,
            )
            producer_root = candidate.producer_root
            if producer_root not in version_by_producer:
                _fail(
                    code,
                    f"{terminal_path}.contribution_occurrence_root",
                    "committed terminal does not join a produced primary version",
                )
            reconstructed_committed_roots.append(candidate.terminal_root)
    zero_output_relation = _zero_output_receipt_relation_from_frozen_history(
        history,
        history_path=history_path,
        code=code,
    )
    influence_total = _integer(
        zero_output_relation["influence_count"],
        path=f"{history_path}.zero_output_terminals",
        code=code,
    )
    zero_output_species = tuple(
        _text(
            _mapping(terminal, path=f"{history_path}.zero_output_terminals", code=code)["species"],
            path=f"{history_path}.zero_output_terminals.species",
            code=code,
        )
        for terminal in _list(
            zero_output_relation["terminals"],
            path=f"{history_path}.zero_output_terminals",
            code=code,
        )
    )
    benign_count = zero_output_species.count("benign")
    exclusion_count = zero_output_species.count("exclusion")
    unresolved_count = zero_output_species.count("unresolved")
    if unresolved_count == 0:
        if unresolved_terminal_bodies:
            _fail(
                code,
                f"{history_path}.unresolved_terminals",
                "terminal bodies are carried for a zero unresolved population",
            )
        expected_influence_account_root = _identity_hash(
            {
                "schema": _INFLUENCE_ACCOUNT_SCHEMA,
                "affected_work_id": affected_work_id,
                "influence_count": 0,
                "influence_roots": [],
            }
        )
        if carried_influence_account_root != expected_influence_account_root:
            _fail(
                code,
                f"{history_path}.influence_account_root",
                "empty influence account root does not independently recompute",
            )
        influence_account_root = expected_influence_account_root
    else:
        unresolved_path = f"{history_path}.unresolved_terminals"
        if unresolved_terminal_bodies is None:
            _fail(
                code,
                unresolved_path,
                "embedded history with unresolved influence requires ordinary original-custody terminal bodies",
            )
        terminal_rows = unresolved_terminal_bodies
        reconstructed_unresolved = (
            _reconstruct_influence_account_root_from_unresolved_terminal_rows(
                terminal_rows,
                path=history_path,
                affected_work_id=affected_work_id,
                account_profile_id=profile_id,
                account_affecting_work_id=affecting_work_id,
                carried_influence_account_root=carried_influence_account_root,
                carried_influence_count=unresolved_count,
                code=code,
            )
        )
        influence_account_root = reconstructed_unresolved.influence_account_root
        reconstructed_unresolved_roots = reconstructed_unresolved.terminal_roots
        zero_output_rows = _list(
            history["zero_output_terminals"],
            path=f"{history_path}.zero_output_terminals",
            code=code,
        )
        stub_unresolved_roots: list[str] = []
        for stub_index, terminal_value in enumerate(zero_output_rows):
            stub_path = f"{history_path}.zero_output_terminals[{stub_index}]"
            terminal = _mapping(
                terminal_value,
                path=stub_path,
                fields=frozenset(
                    {"terminal_root", "source_terminal_kind", "species"}
                ),
                code=code,
            )
            if _text(terminal["species"], path=f"{stub_path}.species", code=code) != (
                "unresolved"
            ):
                continue
            stub_unresolved_roots.append(
                _root(terminal["terminal_root"], path=f"{stub_path}.terminal_root", code=code)
            )
        if tuple(stub_unresolved_roots) != reconstructed_unresolved_roots:
            _fail(
                code,
                f"{history_path}.zero_output_terminals",
                "zero-output unresolved stubs do not join reconstructed terminal bodies",
            )
    account_schema = (
        _HISTORY_INPUT_ACCOUNT_SCHEMA_V2
        if source_compilation_provenance_root is not None
        else _HISTORY_INPUT_ACCOUNT_SCHEMA
    )
    account_preimage: dict[str, Primitive] = {
        "schema": account_schema,
        "profile_id": profile_id,
        "affecting_work_id": affecting_work_id,
        "affected_work_id": affected_work_id,
        "member_terminal_count": len(member_terminal_roots),
        "account_residual_terminal_count": len(residual_terminal_roots),
        "committed_version_terminal_count": len(reconstructed_committed_roots),
        "benign_no_write_terminal_count": benign_count,
        "proved_exclusion_terminal_count": exclusion_count,
        "unresolved_required_effect_terminal_count": unresolved_count,
        "invalid_or_unreadable_terminal_count": 0,
        "member_terminal_population_root": _history_input_population_root(
            stage="member",
            terminal_roots=member_terminal_roots,
        ),
        "account_residual_terminal_population_root": _history_input_population_root(
            stage="account_residual",
            terminal_roots=residual_terminal_roots,
        ),
        "contribution_occurrence_roots": occurrence_roots,
        "influence_account_root": influence_account_root,
    }
    if source_account_roots_root is not None:
        account_preimage["source_account_roots_root"] = source_account_roots_root
    if source_compilation_provenance_root is not None:
        account_preimage["source_compilation_provenance_root"] = (
            source_compilation_provenance_root
        )
    expected_account_root = _identity_hash(account_preimage)
    carried_account_root = _root(
        history["history_input_account_root"],
        path=f"{history_path}.history_input_account_root",
        code=code,
    )
    if expected_account_root != carried_account_root:
        _fail(
            code,
            f"{history_path}.history_input_account_root",
            "embedded history-input account root does not independently recompute",
        )
    return _ReconstructedHistoryInputCarriers(
        history_input_account_root=carried_account_root,
        influence_account_root=influence_account_root,
        influence_count=influence_total,
    )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _OrdinaryCandidateRetainedRow:
    position: int
    source_work_id: str
    source_subject_root: str
    history_input_account_root: str
    influence_account_root: str
    influence_count: int
    history_input: Mapping[str, Primitive]


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _OrdinaryOriginalRetainedAccount:
    position: int
    source_work_id: str
    history_input_account_root: str
    influence_account_root: str
    influence_count: int
    history_input: Mapping[str, Primitive]
    unresolved_terminals: tuple[Primitive, ...]


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _OrdinaryOriginalCustody:
    affected_work_id: str
    initial_state_root: str
    initial_revision: int
    final_state_root: str
    final_revision: int
    selected_source_work_ids: tuple[str, ...]
    selected_source_subject_roots: tuple[str, ...]
    source_run_root: str
    influence_only_subject: str | None
    returned_states: tuple[str, ...]
    returned_revisions: tuple[int, ...]
    retained: tuple[_OrdinaryOriginalRetainedAccount, ...]


_ORDINARY_ORIGINAL_CUSTODY_SCHEMA = "timeline.ordinary_history_original_custody.v2"
_ORDINARY_ORIGINAL_SLOT_SCHEMA = "timeline.ordinary_history_original_source_slot.v2"
_ORDINARY_ORIGINAL_FINALIZATION_SCHEMA = "timeline.ordinary_history_original_finalization.v2"
_ORDINARY_ORIGINAL_HISTORY_ACCOUNT_SCHEMA = (
    "timeline.ordinary_history_original_history_account.v2"
)
_ORDINARY_RECEIVING_INPUT_SCHEMA = "timeline.ordinary_history_receiving_input.v1"
_ORDINARY_ORIGINAL_CUSTODY_FIELDS = frozenset(
    {
        "schema",
        "affected_work_id",
        "initial_state_root",
        "initial_revision",
        "process_pre_state_root",
        "process_pre_revision",
        "population_root",
        "source_slots",
        "prepared_input_root",
        "finalization",
        "receiving_input_root",
    }
)
_ORDINARY_ORIGINAL_SLOT_FIELDS = frozenset(
    {
        "schema",
        "source_work_id",
        "source_parent_id",
        "effective_date",
        "edge_kind",
        "checked_source_formula_requested",
        "terminal_kind",
        "source_formula_request_present",
        "input_state_root",
        "input_revision",
        "returned_state_root",
        "returned_revision",
        "process_before_apply_revision",
        "process_attempted_revision",
        "process_returned_revision",
        "rollback_present",
        "forwarded_operation_count",
        "forwarded_temporal_event_count",
        "forwarded_migration_event_count",
        "influence_only_unresolved_proven",
        "history_account",
        "terminal_root",
    }
)
_ORDINARY_ORIGINAL_FINALIZATION_FIELDS = frozenset(
    {
        "schema",
        "before_state_root",
        "before_revision",
        "returned_state_root",
        "returned_revision",
        "installed_state_root",
        "installed_revision",
        "raw_parent_return_root",
        "raw_parent_return_revision",
        "replay_mode",
        "normalize_replay_text",
        "invocation_count",
        "finalization_root",
    }
)
_ORDINARY_ORIGINAL_HISTORY_ACCOUNT_FIELDS = frozenset(
    {
        "schema",
        "history_input_account_root",
        "influence_account_root",
        "influence_count",
        "history_input",
        "unresolved_terminals",
    }
)


def _ordinary_original_bool(
    value: Primitive,
    *,
    path: str,
    code: TimelineOutputVerificationDisagreementCode,
) -> bool:
    if type(value) is not bool:
        _fail(code, path, "value must be an exact boolean")
    result: bool = value
    return result


def _ordinary_original_optional_integer(
    value: Primitive,
    *,
    path: str,
    code: TimelineOutputVerificationDisagreementCode,
) -> int | None:
    if value is None:
        return None
    return _integer(value, path=path, code=code)


def _reconstruct_ordinary_history_original_custody(
    value: Primitive,
    *,
    path: str,
    producers: tuple[_ProducerFact, ...],
    produced_outputs: Primitive | None,
    code: TimelineOutputVerificationDisagreementCode,
) -> _OrdinaryOriginalCustody:
    """Recompute the separately frozen original custody from its own bytes.

    Nothing here reads the returned candidate; the candidate is joined to the
    result by ``_join_ordinary_candidate_to_original_custody``.
    """

    if produced_outputs is None:
        _fail(code, "account.produced_outputs", "original custody requires produced outputs")
    custody = _mapping(
        value,
        path=path,
        fields=_ORDINARY_ORIGINAL_CUSTODY_FIELDS | {"custody_root"},
        code=code,
    )
    if custody["schema"] != _ORDINARY_ORIGINAL_CUSTODY_SCHEMA:
        _fail(code, f"{path}.schema", "original custody schema is unsupported")
    affected_work_id = _text(
        custody["affected_work_id"], path=f"{path}.affected_work_id", code=code
    )
    initial_state_root = _root(
        custody["initial_state_root"], path=f"{path}.initial_state_root", code=code
    )
    initial_revision = _integer(
        custody["initial_revision"], path=f"{path}.initial_revision", code=code
    )
    pre_process_state_root = _root(
        custody["process_pre_state_root"], path=f"{path}.process_pre_state_root", code=code
    )
    pre_process_revision = _integer(
        custody["process_pre_revision"], path=f"{path}.process_pre_revision", code=code
    )
    population_root = _root(
        custody["population_root"], path=f"{path}.population_root", code=code
    )
    prepared_input_root = _optional_root(
        custody["prepared_input_root"], path=f"{path}.prepared_input_root", code=code
    )
    terminal_roots: list[str] = []
    slot_rows = _list(custody["source_slots"], path=f"{path}.source_slots", code=code)
    if len(slot_rows) < 2:
        _fail(code, f"{path}.source_slots", "original custody requires at least two source slots")
    work_ids: list[str] = []
    returned_states: list[str] = []
    returned_revisions: list[int] = []
    influence_only_positions: list[int] = []
    retained: list[_OrdinaryOriginalRetainedAccount] = []
    for position, slot_value in enumerate(slot_rows):
        slot_path = f"{path}.source_slots[{position}]"
        slot = _mapping(
            slot_value, path=slot_path, fields=_ORDINARY_ORIGINAL_SLOT_FIELDS, code=code
        )
        if slot["schema"] != _ORDINARY_ORIGINAL_SLOT_SCHEMA:
            _fail(code, f"{slot_path}.schema", "original custody slot schema is unsupported")
        work_id = _text(slot["source_work_id"], path=f"{slot_path}.source_work_id", code=code)
        work_ids.append(work_id)
        for name in ("source_parent_id", "effective_date", "edge_kind", "terminal_kind"):
            _text(slot[name], path=f"{slot_path}.{name}", code=code)
        for name in (
            "checked_source_formula_requested",
            "source_formula_request_present",
            "rollback_present",
        ):
            _ordinary_original_bool(slot[name], path=f"{slot_path}.{name}", code=code)
        terminal_roots.append(
            _root(slot["terminal_root"], path=f"{slot_path}.terminal_root", code=code)
        )
        _root(slot["input_state_root"], path=f"{slot_path}.input_state_root", code=code)
        _integer(slot["input_revision"], path=f"{slot_path}.input_revision", code=code)
        returned_state = _optional_root(
            slot["returned_state_root"], path=f"{slot_path}.returned_state_root", code=code
        )
        returned_revision = _ordinary_original_optional_integer(
            slot["returned_revision"], path=f"{slot_path}.returned_revision", code=code
        )
        if returned_state is None or returned_revision is None:
            _fail(
                code,
                slot_path,
                "original custody slot lacks a returned state for its selected source",
            )
        returned_states.append(returned_state)
        returned_revisions.append(returned_revision)
        for name in (
            "process_before_apply_revision",
            "process_attempted_revision",
            "process_returned_revision",
        ):
            _ordinary_original_optional_integer(
                slot[name], path=f"{slot_path}.{name}", code=code
            )
        for name in (
            "forwarded_operation_count",
            "forwarded_temporal_event_count",
            "forwarded_migration_event_count",
        ):
            _integer(slot[name], path=f"{slot_path}.{name}", code=code)
        if _ordinary_original_bool(
            slot["influence_only_unresolved_proven"],
            path=f"{slot_path}.influence_only_unresolved_proven",
            code=code,
        ):
            influence_only_positions.append(position)
        if slot["history_account"] is None:
            continue
        account_path = f"{slot_path}.history_account"
        account = _mapping(
            slot["history_account"],
            path=account_path,
            fields=_ORDINARY_ORIGINAL_HISTORY_ACCOUNT_FIELDS,
            code=code,
        )
        if account["schema"] != _ORDINARY_ORIGINAL_HISTORY_ACCOUNT_SCHEMA:
            _fail(code, f"{account_path}.schema", "original custody account schema is unsupported")
        account_root = _root(
            account["history_input_account_root"],
            path=f"{account_path}.history_input_account_root",
            code=code,
        )
        influence_root = _root(
            account["influence_account_root"],
            path=f"{account_path}.influence_account_root",
            code=code,
        )
        influence_count = _integer(
            account["influence_count"], path=f"{account_path}.influence_count", code=code
        )
        unresolved_bodies = _list(
            account["unresolved_terminals"],
            path=f"{account_path}.unresolved_terminals",
            code=code,
        )
        if influence_count < 1:
            if account["history_input"] is not None or unresolved_bodies:
                _fail(
                    code,
                    f"{account_path}.history_input",
                    "original custody account without influence carries no terminal bodies",
                )
            continue
        history_path = f"{account_path}.history_input"
        history = _ordinary_embedded_history_mapping(
            account["history_input"], path=history_path, code=code
        )
        if (
            _text(history["affecting_work_id"], path=f"{history_path}.affecting_work_id", code=code)
            != work_id
            or _text(history["affected_work_id"], path=f"{history_path}.affected_work_id", code=code)
            != affected_work_id
        ):
            _fail(code, history_path, "original custody account does not join its source slot")
        reconstructed_carriers = (
            _reconstruct_embedded_v4_history_input_carriers(
                history,
                history_path=history_path,
                producers=producers,
                produced_outputs=produced_outputs,
                unresolved_terminal_bodies=unresolved_bodies,
                code=code,
            )
        )
        if (
            reconstructed_carriers.history_input_account_root != account_root
            or reconstructed_carriers.influence_account_root != influence_root
            # Exact species: both operands are _integer-validated or checker-computed ints.
            or reconstructed_carriers.influence_count != influence_count
        ):
            _fail(
                TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH,
                account_path,
                "original custody account roots do not reconstruct from its terminal bodies",
            )
        retained.append(
            _OrdinaryOriginalRetainedAccount(
                position=position,
                source_work_id=work_id,
                history_input_account_root=account_root,
                influence_account_root=influence_root,
                influence_count=influence_count,
                history_input=history,
                unresolved_terminals=tuple(unresolved_bodies),
            )
        )
    if len(work_ids) != len(set(work_ids)):
        _fail(code, f"{path}.source_slots", "original custody source works must be unique")
    if len(influence_only_positions) > 1:
        _fail(code, f"{path}.source_slots", "original custody admits one influence-only source")
    finalization = _mapping(
        custody["finalization"],
        path=f"{path}.finalization",
        fields=_ORDINARY_ORIGINAL_FINALIZATION_FIELDS,
        code=code,
    )
    if finalization["schema"] != _ORDINARY_ORIGINAL_FINALIZATION_SCHEMA:
        _fail(code, f"{path}.finalization.schema", "original finalization schema is unsupported")
    for name in (
        "before_state_root",
        "returned_state_root",
        "installed_state_root",
        "raw_parent_return_root",
    ):
        _root(finalization[name], path=f"{path}.finalization.{name}", code=code)
    for name in (
        "before_revision",
        "returned_revision",
        "installed_revision",
        "raw_parent_return_revision",
        "invocation_count",
    ):
        _integer(finalization[name], path=f"{path}.finalization.{name}", code=code)
    finalization_root = _root(
        finalization["finalization_root"],
        path=f"{path}.finalization.finalization_root",
        code=code,
    )
    _text(finalization["replay_mode"], path=f"{path}.finalization.replay_mode", code=code)
    _ordinary_original_bool(
        finalization["normalize_replay_text"],
        path=f"{path}.finalization.normalize_replay_text",
        code=code,
    )
    if _root(
        custody["receiving_input_root"], path=f"{path}.receiving_input_root", code=code
    ) != _identity_hash(
        {
            "schema": _ORDINARY_RECEIVING_INPUT_SCHEMA,
            "population_root": population_root,
            "pre_process_state_root": pre_process_state_root,
            "pre_process_revision": pre_process_revision,
            "terminal_roots": list(terminal_roots),
            "prepared_input_root": prepared_input_root,
            "finalization_root": finalization_root,
        }
    ):
        _fail(
            TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH,
            f"{path}.receiving_input_root",
            "receiving input root does not reconstruct from its component roots",
        )
    preimage = {key: item for key, item in custody.items() if key != "custody_root"}
    if _root(custody["custody_root"], path=f"{path}.custody_root", code=code) != _identity_hash(
        preimage
    ):
        _fail(
            TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH,
            f"{path}.custody_root",
            "original custody root does not reconstruct",
        )
    subject_roots = tuple(
        _ordinary_history_process_source_subject_root(
            source_work_id=work_id, affected_work_id=affected_work_id
        )
        for work_id in work_ids
    )
    return _OrdinaryOriginalCustody(
        affected_work_id=affected_work_id,
        initial_state_root=initial_state_root,
        initial_revision=initial_revision,
        final_state_root=_root(
            finalization["before_state_root"],
            path=f"{path}.finalization.before_state_root",
            code=code,
        ),
        final_revision=_integer(
            finalization["before_revision"],
            path=f"{path}.finalization.before_revision",
            code=code,
        ),
        selected_source_work_ids=tuple(work_ids),
        selected_source_subject_roots=subject_roots,
        source_run_root=_reconstruct_ordinary_history_source_run_root(
            selected_source_work_ids=list(work_ids),
            source_subject_roots=list(subject_roots),
        ),
        influence_only_subject=(
            subject_roots[influence_only_positions[0]] if influence_only_positions else None
        ),
        returned_states=tuple(returned_states),
        returned_revisions=tuple(returned_revisions),
        retained=tuple(retained),
    )


def _join_ordinary_candidate_to_original_custody(
    *,
    path: str,
    custody: _OrdinaryOriginalCustody,
    affected_work_id: str,
    selected_work_ids: list[str],
    subject_roots: list[str],
    source_run_root: str,
    base_snapshot_root: str,
    base_revision: int,
    final_snapshot_root: str,
    final_revision: int,
    influence_only_subject: str | None,
    chain: tuple[tuple[str, str, int, int], ...],
    retained: tuple[_OrdinaryCandidateRetainedRow, ...],
    code: TimelineOutputVerificationDisagreementCode,
) -> None:
    """Every candidate claim must equal the frozen original custody."""

    if affected_work_id != custody.affected_work_id:
        _fail(code, f"{path}.affected_work_id", "affected parent differs from frozen original custody")
    if tuple(selected_work_ids) != custody.selected_source_work_ids:
        _fail(
            code,
            f"{path}.selected_source_work_ids",
            "selected source population differs from frozen original custody",
        )
    if tuple(subject_roots) != custody.selected_source_subject_roots:
        _fail(
            code,
            f"{path}.selected_source_subject_roots",
            "selected source subjects differ from frozen original custody",
        )
    if source_run_root != custody.source_run_root:
        _fail(code, f"{path}.source_run_root", "source run root differs from frozen original custody")
    if base_snapshot_root != custody.initial_state_root or base_revision != custody.initial_revision:
        _fail(code, f"{path}.base_snapshot_root", "base footing differs from frozen original custody")
    if final_snapshot_root != custody.final_state_root or final_revision != custody.final_revision:
        _fail(
            code,
            f"{path}.final_snapshot_root",
            "final footing differs from frozen original custody",
        )
    if influence_only_subject != custody.influence_only_subject:
        _fail(
            code,
            f"{path}.influence_only_unresolved_source_subject_root",
            "influence-only unresolved source differs from frozen original custody",
        )
    state_chain = (custody.initial_state_root, *custody.returned_states, custody.final_state_root)
    revision_chain = (
        custody.initial_revision,
        *custody.returned_revisions,
        custody.final_revision,
    )
    if len(chain) != len(state_chain) - 1:
        _fail(
            code,
            f"{path}.ordinary_intervals",
            "ordinary interval count differs from frozen original process custody",
        )
    for index, (before_state, after_state, before_revision, after_revision) in enumerate(chain):
        if (
            before_state != state_chain[index]
            or after_state != state_chain[index + 1]
            # Exact species: both operands are _integer-validated or checker-computed ints.
            or before_revision != revision_chain[index]
            or after_revision != revision_chain[index + 1]
        ):
            _fail(
                code,
                f"{path}.ordinary_intervals[{index}]",
                "ordinary interval state chain differs from frozen original process custody",
            )
    if len(retained) != len(custody.retained):
        _fail(
            code,
            f"{path}.retained_source_accounts",
            "retained account population differs from frozen original custody",
        )
    for index, (row, original) in enumerate(zip(retained, custody.retained, strict=True)):
        row_path = f"{path}.retained_source_accounts[{index}]"
        if (
            row.position != original.position
            or row.source_work_id != original.source_work_id
            or row.source_subject_root != custody.selected_source_subject_roots[original.position]
        ):
            _fail(code, row_path, "retained account source differs from frozen original custody")
        if (
            row.history_input_account_root != original.history_input_account_root
            or row.influence_account_root != original.influence_account_root
            # Exact species: both operands are _integer-validated or checker-computed ints.
            or row.influence_count != original.influence_count
        ):
            _fail(code, row_path, "retained account roots differ from frozen original custody")
        if not _same_primitive(row.history_input, original.history_input):
            _fail(
                code,
                f"{row_path}.history_input",
                "retained influence terminal bodies differ from frozen original custody",
            )


def _ordinary_history_composition_relations(
    account: dict[str, Primitive],
    *,
    expected_projection: bytes | None,
    producers: tuple[_ProducerFact, ...] = (),
    produced_outputs: Primitive | None = None,
) -> None:
    """Independently reconstruct the frozen multi-source ordinary relation."""

    code = TimelineOutputVerificationDisagreementCode.OUTPUT_KEY
    path = "account.ordinary_history_composition"
    if expected_projection is None:
        _fail(
            code,
            "account.ordinary_history_composition_expectation",
            "ordinary composition output requires retained prewrite canonical bytes",
        )
    account_schema = _text(account.get("schema"), path="account.schema", code=code)
    account_profile = _text(account.get("profile"), path="account.profile", code=code)
    if (
        account_schema != _ORDINARY_HISTORY_COMPOSITION_HISTORY_OUTPUT_ACCOUNT_SCHEMA
        or account_profile != _ORDINARY_HISTORY_COMPOSITION_HISTORY_OUTPUT_ACCOUNT_PROFILE
    ):
        _fail(
            TimelineOutputVerificationDisagreementCode.SCHEMA_PROFILE,
            "root_inventory.output_account",
            "ordinary composition relations require the ordinary-history profile",
        )
    composition_fields = frozenset(
        {
            "schema",
            "composition_root",
            "expected_population_root",
            "affected_work_id",
            "source_run_root",
            "compiler_input_account_root",
            "selected_source_subject_root",
            "selected_source_work_ids",
            "selected_source_subject_roots",
            "base_value_root",
            "base_snapshot_root",
            "base_revision",
            "final_snapshot_root",
            "final_revision",
            "retained_source_accounts",
            "ordinary_intervals",
            "influence_only_unresolved_source_subject_root",
            "original_custody",
        }
    )
    expected_value = _decode(
        expected_projection,
        path="account.ordinary_history_composition_expectation",
    )
    expected = _mapping(
        expected_value,
        path=path,
        fields=composition_fields,
        code=code,
    )
    if expected["schema"] != "timeline.ordinary_history_composition_output.v1":
        _fail(code, f"{path}.schema", "ordinary composition output schema is unsupported")
    if not _same_primitive(account.get("ordinary_history_composition"), expected):
        _fail(
            code,
            path,
            "finished ordinary composition differs from its retained prewrite projection",
        )
    if account.get("ordinary_history_composition_expectation_root") != _identity_hash(
        expected
    ):
        _fail(
            TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH,
            "account.ordinary_history_composition_expectation_root",
            "ordinary composition expectation root does not reconstruct",
        )
    if produced_outputs is None:
        _fail(
            code,
            "account.produced_outputs",
            "ordinary composition relations require produced outputs for embedded history reconstruction",
        )
    affected_work_id = _text(
        expected["affected_work_id"], path=f"{path}.affected_work_id", code=code
    )
    original_custody = _reconstruct_ordinary_history_original_custody(
        expected["original_custody"],
        path=f"{path}.original_custody",
        producers=producers,
        produced_outputs=produced_outputs,
        code=code,
    )
    compiler_input_root = _root(
        expected["compiler_input_account_root"],
        path=f"{path}.compiler_input_account_root",
        code=code,
    )
    base_value_root = _root(
        expected["base_value_root"], path=f"{path}.base_value_root", code=code
    )
    base_snapshot_root = _root(
        expected["base_snapshot_root"], path=f"{path}.base_snapshot_root", code=code
    )
    base_revision = _integer(
        expected["base_revision"], path=f"{path}.base_revision", code=code
    )
    final_snapshot_root = _root(
        expected["final_snapshot_root"], path=f"{path}.final_snapshot_root", code=code
    )
    final_revision = _integer(
        expected["final_revision"], path=f"{path}.final_revision", code=code
    )
    selected_work_ids = _list(
        expected["selected_source_work_ids"],
        path=f"{path}.selected_source_work_ids",
        code=code,
    )
    selected_subject_roots = _list(
        expected["selected_source_subject_roots"],
        path=f"{path}.selected_source_subject_roots",
        code=code,
    )
    if len(selected_work_ids) != len(selected_subject_roots) or len(
        selected_work_ids
    ) < 2:
        _fail(
            code,
            f"{path}.selected_source_work_ids",
            "ordinary composition requires at least two selected sources",
        )
    if len(selected_work_ids) != len(set(selected_work_ids)):
        _fail(
            code,
            f"{path}.selected_source_work_ids",
            "selected source work ids must be unique",
        )
    reconstructed_subject_roots: list[str] = []
    for index, work_id in enumerate(selected_work_ids):
        work_id_text = _text(
            work_id,
            path=f"{path}.selected_source_work_ids[{index}]",
            code=code,
        )
        reconstructed = _ordinary_history_process_source_subject_root(
            source_work_id=work_id_text,
            affected_work_id=affected_work_id,
        )
        carried_subject = _root(
            selected_subject_roots[index],
            path=f"{path}.selected_source_subject_roots[{index}]",
            code=code,
        )
        if carried_subject != reconstructed:
            _fail(
                TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH,
                f"{path}.selected_source_subject_roots[{index}]",
                "selected source subject does not reconstruct from frozen process custody",
            )
        reconstructed_subject_roots.append(reconstructed)
    selected_work_id_texts = [
        _text(work_id, path=f"{path}.selected_source_work_ids[{index}]", code=code)
        for index, work_id in enumerate(selected_work_ids)
    ]
    source_run_root = _reconstruct_ordinary_history_source_run_root(
        selected_source_work_ids=selected_work_id_texts,
        source_subject_roots=reconstructed_subject_roots,
    )
    if _root(expected["source_run_root"], path=f"{path}.source_run_root", code=code) != (
        source_run_root
    ):
        _fail(
            TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH,
            f"{path}.source_run_root",
            "source run root does not reconstruct from selected source custody",
        )
    reconstructed_selected_root = _identity_hash(
        {
            "schema": "timeline.history_composition_selected_source_population.v1",
            "affected_work_id": affected_work_id,
            "source_run_root": source_run_root,
            "source_subject_roots": reconstructed_subject_roots,
        }
    )
    if expected["selected_source_subject_root"] != reconstructed_selected_root:
        _fail(
            TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH,
            f"{path}.selected_source_subject_root",
            "selected source population root does not reconstruct",
        )
    account_rows = _list(
        expected["retained_source_accounts"],
        path=f"{path}.retained_source_accounts",
        code=code,
    )
    if len(account_rows) < 2:
        _fail(
            code,
            f"{path}.retained_source_accounts",
            "ordinary composition requires at least two retained source accounts",
        )
    seen_roots: set[str] = set()
    influence_total = 0
    retained_account_roots: list[str] = []
    account_fields = frozenset(
        {
            "schema",
            "source_work_id",
            "source_subject_root",
            "history_input_account_root",
            "influence_account_root",
            "influence_count",
            "history_input",
        }
    )
    selected_index = {
        _text(work_id, path=f"{path}.selected_source_work_ids[{index}]", code=code): index
        for index, work_id in enumerate(selected_work_ids)
    }
    previous_selected_index = -1
    candidate_retained: list[_OrdinaryCandidateRetainedRow] = []
    custody_retained_by_position = {
        retained_account.position: retained_account
        for retained_account in original_custody.retained
    }
    for index, row_value in enumerate(account_rows):
        row_path = f"{path}.retained_source_accounts[{index}]"
        row = _mapping(row_value, path=row_path, fields=account_fields, code=code)
        if row["schema"] != "timeline.ordinary_history_composition_output_account.v1":
            _fail(code, f"{row_path}.schema", "retained account row schema is unsupported")
        source_work_id = _text(row["source_work_id"], path=f"{row_path}.source_work_id", code=code)
        source_index = selected_index.get(source_work_id)
        if source_index is None:
            _fail(
                code,
                f"{row_path}.source_work_id",
                "retained account names a source outside the selected population",
            )
        if source_index <= previous_selected_index:
            _fail(
                code,
                row_path,
                "retained accounts must preserve selected-source order",
            )
        previous_selected_index = source_index
        expected_subject = reconstructed_subject_roots[source_index]
        if _root(row["source_subject_root"], path=f"{row_path}.source_subject_root", code=code) != expected_subject:
            _fail(
                code,
                f"{row_path}.source_subject_root",
                "retained account source subject does not join the selected population",
            )
        history_path = f"{row_path}.history_input"
        history = _ordinary_embedded_history_mapping(
            row["history_input"],
            path=history_path,
            code=code,
        )
        if _text(history["affecting_work_id"], path=f"{history_path}.affecting_work_id", code=code) != source_work_id:
            _fail(
                code,
                f"{history_path}.affecting_work_id",
                "embedded history affecting work does not join the retained source row",
            )
        if _text(history["affected_work_id"], path=f"{history_path}.affected_work_id", code=code) != affected_work_id:
            _fail(
                code,
                f"{history_path}.affected_work_id",
                "embedded history affected work does not join the composition parent",
            )
        custody_account = custody_retained_by_position.get(source_index)
        reconstructed_carriers = (
            _reconstruct_embedded_v4_history_input_carriers(
                history,
                history_path=history_path,
                producers=producers,
                produced_outputs=produced_outputs,
                unresolved_terminal_bodies=(
                    None if custody_account is None else custody_account.unresolved_terminals
                ),
                code=code,
            )
        )
        row_account_root = _root(
            row["history_input_account_root"],
            path=f"{row_path}.history_input_account_root",
            code=code,
        )
        if row_account_root != reconstructed_carriers.history_input_account_root:
            _fail(
                TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH,
                f"{row_path}.history_input_account_root",
                "retained history-input account root does not reconstruct from embedded history",
            )
        row_influence_root = _root(
            row["influence_account_root"],
            path=f"{row_path}.influence_account_root",
            code=code,
        )
        if row_influence_root != reconstructed_carriers.influence_account_root:
            _fail(
                TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH,
                f"{row_path}.influence_account_root",
                "retained influence account root does not reconstruct from embedded history",
            )
        influence_count = _integer(
            row["influence_count"], path=f"{row_path}.influence_count", code=code
        )
        # Exact species: both operands are _integer-validated or checker-computed ints.
        if influence_count != reconstructed_carriers.influence_count:
            _fail(
                code,
                f"{row_path}.influence_count",
                "retained influence count does not reconstruct from embedded history",
            )
        if influence_count < 1:
            _fail(code, f"{row_path}.influence_count", "retained account requires positive influence")
        if row_account_root in seen_roots:
            _fail(code, f"{row_path}.history_input_account_root", "duplicate retained account root")
        seen_roots.add(row_account_root)
        candidate_retained.append(
            _OrdinaryCandidateRetainedRow(
                position=source_index,
                source_work_id=source_work_id,
                source_subject_root=expected_subject,
                history_input_account_root=row_account_root,
                influence_account_root=row_influence_root,
                influence_count=influence_count,
                history_input=history,
            )
        )
        influence_total += influence_count
        retained_account_roots.append(row_account_root)
    interval_rows = _list(
        expected["ordinary_intervals"],
        path=f"{path}.ordinary_intervals",
        code=code,
    )
    if len(interval_rows) != len(selected_work_ids) + 1:
        _fail(
            code,
            f"{path}.ordinary_intervals",
            "ordinary composition requires prefix, between, and suffix intervals",
        )
    interval_fields = frozenset(
        {
            "schema",
            "before_source_subject_root",
            "after_source_subject_root",
            "before_state_root",
            "after_state_root",
            "before_revision",
            "after_revision",
            "operation_occurrence_roots",
            "temporal_event_occurrence_roots",
            "migration_event_occurrence_roots",
            "interval_root",
        }
    )
    base_snapshot_root = _root(
        expected["base_snapshot_root"], path=f"{path}.base_snapshot_root", code=code
    )
    base_revision = _integer(
        expected["base_revision"], path=f"{path}.base_revision", code=code
    )
    final_snapshot_root = _root(
        expected["final_snapshot_root"], path=f"{path}.final_snapshot_root", code=code
    )
    final_revision = _integer(
        expected["final_revision"], path=f"{path}.final_revision", code=code
    )
    previous_source: str | None = None
    previous_state = base_snapshot_root
    previous_revision = base_revision
    carried_operation_roots: list[str] = []
    carried_event_roots: list[str] = []
    carried_migration_roots: list[str] = []
    interval_roots: list[str] = []
    candidate_chain: list[tuple[str, str, int, int]] = []
    for interval_index, raw_interval in enumerate(interval_rows):
        interval_path = f"{path}.ordinary_intervals[{interval_index}]"
        interval = _mapping(
            raw_interval, path=interval_path, fields=interval_fields, code=code
        )
        if interval["schema"] != "timeline.ordinary_history_composition_output_interval.v1":
            _fail(code, f"{interval_path}.schema", "ordinary interval schema is unsupported")
        before_source = _optional_root(
            interval["before_source_subject_root"],
            path=f"{interval_path}.before_source_subject_root",
            code=code,
        )
        after_source = _optional_root(
            interval["after_source_subject_root"],
            path=f"{interval_path}.after_source_subject_root",
            code=code,
        )
        before_state = _root(
            interval["before_state_root"], path=f"{interval_path}.before_state_root", code=code
        )
        after_state = _root(
            interval["after_state_root"], path=f"{interval_path}.after_state_root", code=code
        )
        before_revision = _integer(
            interval["before_revision"], path=f"{interval_path}.before_revision", code=code
        )
        after_revision = _integer(
            interval["after_revision"], path=f"{interval_path}.after_revision", code=code
        )
        occurrence_sets: dict[str, tuple[str, ...]] = {}
        for population_name in (
            "operation_occurrence_roots",
            "temporal_event_occurrence_roots",
            "migration_event_occurrence_roots",
        ):
            values = _list(
                interval[population_name],
                path=f"{interval_path}.{population_name}",
                code=code,
            )
            roots = tuple(
                _root(
                    value,
                    path=f"{interval_path}.{population_name}[{index}]",
                    code=code,
                )
                for index, value in enumerate(values)
            )
            if len(roots) != len(set(roots)):
                _fail(
                    code,
                    f"{interval_path}.{population_name}",
                    "ordinary interval occurrences must be unique",
                )
            occurrence_sets[population_name] = roots
            if population_name == "operation_occurrence_roots":
                carried_operation_roots.extend(roots)
            elif population_name == "temporal_event_occurrence_roots":
                carried_event_roots.extend(roots)
            else:
                carried_migration_roots.extend(roots)
        if (
            not occurrence_sets["operation_occurrence_roots"]
            and not occurrence_sets["temporal_event_occurrence_roots"]
            and not occurrence_sets["migration_event_occurrence_roots"]
            # Exact species: both operands are _integer-validated or checker-computed ints.
            and (before_state != after_state or before_revision != after_revision)
        ):
            _fail(code, interval_path, "ordinary state change lacks an input occurrence")
        interval_preimage: Primitive = {
            "schema": "timeline.history_composition_ordinary_interval.v1",
            "before_source_subject_root": before_source,
            "after_source_subject_root": after_source,
            "before_state_root": before_state,
            "after_state_root": after_state,
            "before_revision": before_revision,
            "after_revision": after_revision,
            "operation_occurrence_roots": list(occurrence_sets["operation_occurrence_roots"]),
            "temporal_event_occurrence_roots": list(
                occurrence_sets["temporal_event_occurrence_roots"]
            ),
            "migration_event_occurrence_roots": list(
                occurrence_sets["migration_event_occurrence_roots"]
            ),
        }
        interval_root = _root(
            interval["interval_root"], path=f"{interval_path}.interval_root", code=code
        )
        if interval_root != _identity_hash(interval_preimage):
            _fail(
                TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH,
                f"{interval_path}.interval_root",
                "ordinary interval root does not reconstruct",
            )
        interval_roots.append(interval_root)
        expected_before = (
            reconstructed_subject_roots[interval_index - 1] if interval_index > 0 else None
        )
        expected_after = (
            reconstructed_subject_roots[interval_index]
            if interval_index < len(reconstructed_subject_roots)
            else None
        )
        if before_source != expected_before or after_source != expected_after:
            _fail(
                code,
                interval_path,
                "ordinary interval source endpoints do not join the selected population",
            )
        if interval_index < len(reconstructed_subject_roots):
            if (
                before_source != previous_source
                or after_source != reconstructed_subject_roots[interval_index]
                or before_state != previous_state
                # Exact species: both operands are _integer-validated or checker-computed ints.
                or before_revision != previous_revision
            ):
                _fail(
                    code,
                    interval_path,
                    "ordinary interval does not join adjacent source process checkpoints",
                )
            previous_source = reconstructed_subject_roots[interval_index]
        else:
            if (
                before_source != previous_source
                or after_source is not None
                or before_state != previous_state
                or after_state != final_snapshot_root
                # Exact species: both operands are _integer-validated or checker-computed ints.
                or before_revision != previous_revision
                or after_revision != final_revision
            ):
                _fail(code, interval_path, "ordinary suffix does not join the final snapshot")
        previous_state = after_state
        previous_revision = after_revision
        candidate_chain.append((before_state, after_state, before_revision, after_revision))
    influence_only_subject = _optional_root(
        expected["influence_only_unresolved_source_subject_root"],
        path=f"{path}.influence_only_unresolved_source_subject_root",
        code=code,
    )
    _join_ordinary_candidate_to_original_custody(
        path=path,
        custody=original_custody,
        affected_work_id=affected_work_id,
        selected_work_ids=selected_work_id_texts,
        subject_roots=reconstructed_subject_roots,
        source_run_root=source_run_root,
        base_snapshot_root=base_snapshot_root,
        base_revision=base_revision,
        final_snapshot_root=final_snapshot_root,
        final_revision=final_revision,
        influence_only_subject=influence_only_subject,
        chain=tuple(candidate_chain),
        retained=tuple(candidate_retained),
        code=code,
    )
    expected_population_preimage: dict[str, Primitive] = {
        "schema": _ORDINARY_HISTORY_EXPECTED_POPULATION_SCHEMA,
        "affected_work_id": affected_work_id,
        "source_run_root": source_run_root,
        "compiler_input_account_root": compiler_input_root,
        "base_value_root": base_value_root,
        "base_snapshot_root": base_snapshot_root,
        "base_revision": base_revision,
        "final_snapshot_root": final_snapshot_root,
        "final_revision": final_revision,
        "selected_source_subject_root": reconstructed_selected_root,
        "selected_source_work_ids": [
            _text(work_id, path=f"{path}.selected_source_work_ids[{index}]", code=code)
            for index, work_id in enumerate(selected_work_ids)
        ],
        "selected_source_subject_roots": reconstructed_subject_roots,
        "ordinary_interval_roots": interval_roots,
        "retained_account_roots": retained_account_roots,
        "influence_only_unresolved_source_subject_root": influence_only_subject,
    }
    expected_population_root = _identity_hash(expected_population_preimage)
    if expected["expected_population_root"] != expected_population_root:
        _fail(
            TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH,
            f"{path}.expected_population_root",
            "ordinary expected population root does not reconstruct",
        )
    composition_preimage: dict[str, Primitive] = {
        "schema": _ORDINARY_HISTORY_COMPOSITION_INTERNAL_SCHEMA,
        "expected_population_root": expected_population_root,
        "ordinary_interval_roots": interval_roots,
        "retained_account_roots": retained_account_roots,
    }
    if expected["composition_root"] != _identity_hash(composition_preimage):
        _fail(
            TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH,
            f"{path}.composition_root",
            "ordinary composition root does not reconstruct",
        )
    if producers:
        declared_operation_roots = tuple(
            producer.primary_fact_root
            for producer in sorted(
                (row for row in producers if row.variant == "operation"),
                key=lambda row: row.occurrence_coordinate or -1,
            )
        )
        if tuple(carried_operation_roots) != declared_operation_roots:
            _fail(
                code,
                f"{path}.ordinary_intervals",
                "operation occurrence roots do not reconstruct from declared compiler input",
            )
        declared_event_roots = tuple(
            producer.primary_fact_root
            for producer in sorted(
                (row for row in producers if row.variant == "temporal_event"),
                key=lambda row: row.occurrence_coordinate or -1,
            )
        )
        if tuple(carried_event_roots) != declared_event_roots:
            _fail(
                code,
                f"{path}.ordinary_intervals",
                "temporal event occurrence roots do not reconstruct from declared compiler input",
            )
        declared_migration_roots = tuple(
            producer.primary_fact_root
            for producer in sorted(
                (row for row in producers if row.variant == "migration"),
                key=lambda row: row.occurrence_coordinate or -1,
            )
        )
        if tuple(carried_migration_roots) != declared_migration_roots:
            _fail(
                code,
                f"{path}.ordinary_intervals",
                "migration occurrence roots do not reconstruct from declared compiler input",
            )


class _CompositionProjectionDisagreement(Exception):
    def __init__(self, path: str, detail: str) -> None:
        self.path = path
        self.detail = detail
        super().__init__(detail)


def _zero_wave_composition_output_profile(
    expected_projection: dict[str, Primitive],
) -> tuple[str, str]:
    if "sibling_source_negative" in expected_projection:
        raise _CompositionProjectionDisagreement(
            "expected.checked_history_composition.sibling_source_negative",
            "zero-wave composition refuses a sibling source-negative beside empty waves",
        )
    population_value = expected_projection.get("retained_unresolved_influences")
    if _is_exact_mapping(population_value):
        population = population_value
        path = "expected.checked_history_composition.retained_unresolved_influences"
        if frozenset(population) != _ZERO_WAVE_RETAINED_INFLUENCE_POPULATION_FIELDS:
            raise _CompositionProjectionDisagreement(
                path,
                "retained influence population fields do not match the closed schema",
            )
        if population.get("schema") != _ZERO_WAVE_RETAINED_INFLUENCE_POPULATION_SCHEMA:
            raise _CompositionProjectionDisagreement(
                f"{path}.schema",
                "zero-wave retained-influence population schema is unsupported",
            )
        if type(population.get("population_root")) is not str:
            raise _CompositionProjectionDisagreement(
                f"{path}.population_root",
                "zero-wave retained-influence population requires its root",
            )
        if type(population.get("union_influence_account_root")) is not str:
            raise _CompositionProjectionDisagreement(
                f"{path}.union_influence_account_root",
                "zero-wave retained-influence population requires its union root",
            )
        population_view: Mapping[str, Primitive] = population
        rows = population_view.get("rows")
        if not _is_exact_list(rows) or len(rows) < 2:
            raise _CompositionProjectionDisagreement(
                f"{path}.rows",
                "zero-wave retained-influence population requires at least two rows",
            )
        slot_orders: list[int] = []
        source_works: list[str] = []
        for index, raw_row in enumerate(rows):
            row_path = f"{path}.rows[{index}]"
            if not _is_exact_mapping(raw_row):
                raise _CompositionProjectionDisagreement(
                    row_path,
                    "retained influence row must be an exact object",
                )
            row = raw_row
            if (
                frozenset(row)
                != _ZERO_WAVE_RETAINED_INFLUENCE_ACCOUNT_FIELDS
            ):
                raise _CompositionProjectionDisagreement(
                    row_path,
                    "retained influence row fields do not match the closed schema",
                )
            if row.get("schema") != _ZERO_WAVE_RETAINED_INFLUENCE_ACCOUNT_SCHEMA:
                raise _CompositionProjectionDisagreement(
                    f"{row_path}.schema",
                    "retained influence row schema is unsupported",
                )
            source_work_id = row.get("source_work_id")
            if type(source_work_id) is not str or not source_work_id:
                raise _CompositionProjectionDisagreement(
                    f"{row_path}.source_work_id",
                    "retained influence row requires its source work",
                )
            slot_order = row.get("source_slot_order")
            if type(slot_order) is not int or slot_order < 0:
                raise _CompositionProjectionDisagreement(
                    f"{row_path}.source_slot_order",
                    "retained influence row requires a non-negative slot order",
                )
            if type(row.get("account_row_root")) is not str:
                raise _CompositionProjectionDisagreement(
                    f"{row_path}.account_row_root",
                    "retained influence row requires its account root",
                )
            nested_value = row.get("retained_unresolved_influence")
            if not _is_exact_mapping(nested_value):
                raise _CompositionProjectionDisagreement(
                    f"{row_path}.retained_unresolved_influence",
                    "retained influence row lacks its closed influence object",
                )
            nested = nested_value
            if frozenset(nested) != _ZERO_WAVE_RETAINED_INFLUENCE_FIELDS:
                raise _CompositionProjectionDisagreement(
                    f"{row_path}.retained_unresolved_influence",
                    "retained influence row lacks its closed influence object",
                )
            if nested.get("schema") != _ZERO_WAVE_RETAINED_INFLUENCE_SCHEMA:
                raise _CompositionProjectionDisagreement(
                    f"{row_path}.retained_unresolved_influence.schema",
                    "retained influence row schema is unsupported",
                )
            count = nested.get("influence_count")
            terminals = nested.get("unresolved_terminals")
            if (
                type(count) is not int
                or count < 1
                or type(terminals) is not list
                or len(terminals) != count
            ):
                raise _CompositionProjectionDisagreement(
                    f"{row_path}.retained_unresolved_influence.influence_count",
                    "retained influence row count does not match its terminals",
                )
            if type(nested.get("influence_account_root")) is not str:
                raise _CompositionProjectionDisagreement(
                    f"{row_path}.retained_unresolved_influence.influence_account_root",
                    "retained influence row requires an influence account root",
                )
            if type(nested.get("source_history_input_account_root")) is not str:
                raise _CompositionProjectionDisagreement(
                    f"{row_path}.retained_unresolved_influence.source_history_input_account_root",
                    "retained influence row requires source-history custody",
                )
            if type(nested.get("profile_id")) is not str:
                raise _CompositionProjectionDisagreement(
                    f"{row_path}.retained_unresolved_influence.profile_id",
                    "retained influence row requires its profile",
                )
            affecting = nested.get("affecting_work_id")
            if affecting != source_work_id:
                raise _CompositionProjectionDisagreement(
                    f"{row_path}.retained_unresolved_influence.affecting_work_id",
                    "retained influence row affecting work differs from its source slot",
                )
            source_account_roots_root = nested.get("source_account_roots_root")
            provenance_root = nested.get("source_compilation_provenance_root")
            if (
                source_account_roots_root is None
                and provenance_root is None
            ):
                raise _CompositionProjectionDisagreement(
                    f"{row_path}.retained_unresolved_influence",
                    "retained influence row requires source custody",
                )
            slot_orders.append(slot_order)
            source_works.append(source_work_id)
        if (
            slot_orders != sorted(slot_orders)
            or len(slot_orders) != len(set(slot_orders))
            or len(source_works) != len(set(source_works))
        ):
            raise _CompositionProjectionDisagreement(
                f"{path}.rows",
                "retained influence row order or source identity is not unique",
            )
        return (
            _ZERO_WAVE_INFLUENCE_POPULATION_OUTPUT_ACCOUNT_SCHEMA,
            _ZERO_WAVE_INFLUENCE_POPULATION_OUTPUT_ACCOUNT_PROFILE,
        )
    path = "expected.checked_history_composition.retained_unresolved_influence"
    retained_influence = expected_projection.get("retained_unresolved_influence")
    if not _is_exact_mapping(retained_influence):
        raise _CompositionProjectionDisagreement(
            path,
            "zero-wave composition requires retained unresolved influence",
        )
    if frozenset(retained_influence) != _ZERO_WAVE_RETAINED_INFLUENCE_FIELDS:
        raise _CompositionProjectionDisagreement(
            path,
            "retained unresolved influence mapping fields do not match the closed schema",
        )
    if retained_influence.get("schema") != _ZERO_WAVE_RETAINED_INFLUENCE_SCHEMA:
        raise _CompositionProjectionDisagreement(
            f"{path}.schema",
            "zero-wave retained-influence schema is unsupported",
        )
    count = retained_influence.get("influence_count")
    terminals = retained_influence.get("unresolved_terminals")
    if (
        type(count) is not int
        or count < 1
        or type(terminals) is not list
        or len(terminals) != count
    ):
        raise _CompositionProjectionDisagreement(
            f"{path}.influence_count",
            "zero-wave composition requires positive reconstructible influence",
        )
    for field_name in (
        "influence_account_root",
        "source_history_input_account_root",
        "profile_id",
        "affecting_work_id",
    ):
        if type(retained_influence.get(field_name)) is not str:
            raise _CompositionProjectionDisagreement(
                f"{path}.{field_name}",
                "zero-wave composition requires retained account custody",
            )
    if (
        retained_influence.get("source_account_roots_root") is None
        and retained_influence.get("source_compilation_provenance_root") is None
    ):
        raise _CompositionProjectionDisagreement(
            path,
            "zero-wave composition requires source-account or compilation provenance custody",
        )
    return (
        _ZERO_WAVE_INFLUENCE_COMPOSITION_HISTORY_OUTPUT_ACCOUNT_SCHEMA,
        _ZERO_WAVE_INFLUENCE_COMPOSITION_HISTORY_OUTPUT_ACCOUNT_PROFILE,
    )


def _composition_history_relations(
    account: dict[str, Primitive],
    *,
    producers: tuple[_ProducerFact, ...],
    produced_outputs: Primitive,
    expected_projection: bytes | None,
) -> None:
    """Independently reconstruct the frozen per-wave output relation."""

    code = TimelineOutputVerificationDisagreementCode.OUTPUT_KEY
    path = "account.checked_transition_history_composition"
    if expected_projection is None:
        _fail(
            code,
            "account.checked_history_composition_expectation",
            "composition output requires retained prewrite canonical bytes",
        )
    account_schema = _text(
        account.get("schema"), path="account.schema", code=code
    )
    account_profile = _text(
        account.get("profile"), path="account.profile", code=code
    )
    zero_wave_influence_profile = (
        account_schema == _ZERO_WAVE_INFLUENCE_COMPOSITION_HISTORY_OUTPUT_ACCOUNT_SCHEMA
        and account_profile
        == _ZERO_WAVE_INFLUENCE_COMPOSITION_HISTORY_OUTPUT_ACCOUNT_PROFILE
    )
    zero_wave_influence_population_profile = (
        account_schema
        == _ZERO_WAVE_INFLUENCE_POPULATION_OUTPUT_ACCOUNT_SCHEMA
        and account_profile
        == _ZERO_WAVE_INFLUENCE_POPULATION_OUTPUT_ACCOUNT_PROFILE
    )
    single_wave_sibling_profile = (
        account_schema == _SINGLE_WAVE_SIBLING_SOURCE_NEGATIVE_OUTPUT_ACCOUNT_SCHEMA
        and account_profile
        == _SINGLE_WAVE_SIBLING_SOURCE_NEGATIVE_OUTPUT_ACCOUNT_PROFILE
    )
    composition_fields = frozenset(
        {
            "schema",
            "composition_root",
            "expected_population_root",
            "affected_work_id",
            "source_run_root",
            "compiler_input_account_root",
            "selected_source_subject_root",
            "base_value_root",
            "base_snapshot_root",
            "base_revision",
            "final_snapshot_root",
            "final_revision",
            "waves",
            "ordinary_intervals",
        }
    )
    if zero_wave_influence_profile:
        composition_fields = composition_fields | {
            "retained_unresolved_influence"
        }
    elif zero_wave_influence_population_profile:
        composition_fields = composition_fields | {
            "retained_unresolved_influences"
        }
    elif single_wave_sibling_profile:
        composition_fields = composition_fields | {"sibling_source_negative"}
    expected_value = _decode(
        expected_projection,
        path="account.checked_history_composition_expectation",
    )
    expected = _mapping(
        expected_value,
        path=path,
        fields=composition_fields,
        code=code,
    )
    expected_output_schema = (
        "timeline.checked_history_composition_output.v2"
        if zero_wave_influence_population_profile
        else "timeline.checked_history_composition_output.v1"
    )
    if expected["schema"] != expected_output_schema:
        _fail(code, f"{path}.schema", "composition output schema is unsupported")
    if not _same_primitive(account.get("checked_transition_history_composition"), expected):
        _fail(
            code,
            path,
            "finished composition differs from its retained prewrite projection",
        )
    expected_root = _root(
        expected["composition_root"], path=f"{path}.composition_root", code=code
    )
    if account.get("checked_history_composition_expectation_root") != _identity_hash(
        expected
    ):
        _fail(
            TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH,
            "account.checked_history_composition_expectation_root",
            "composition expectation root does not reconstruct",
        )
    population_root = _root(
        expected["expected_population_root"],
        path=f"{path}.expected_population_root",
        code=code,
    )
    affected_work_id = _text(
        expected["affected_work_id"], path=f"{path}.affected_work_id", code=code
    )
    source_run_root = _root(
        expected["source_run_root"], path=f"{path}.source_run_root", code=code
    )
    compiler_input_root = _root(
        expected["compiler_input_account_root"],
        path=f"{path}.compiler_input_account_root",
        code=code,
    )
    base_value_root = _root(
        expected["base_value_root"], path=f"{path}.base_value_root", code=code
    )
    base_snapshot_root = _root(
        expected["base_snapshot_root"],
        path=f"{path}.base_snapshot_root",
        code=code,
    )
    base_revision = _integer(
        expected["base_revision"], path=f"{path}.base_revision", code=code
    )
    final_snapshot_root = _root(
        expected["final_snapshot_root"],
        path=f"{path}.final_snapshot_root",
        code=code,
    )
    final_revision = _integer(
        expected["final_revision"], path=f"{path}.final_revision", code=code
    )
    wave_rows = _list(expected["waves"], path=f"{path}.waves", code=code)
    interval_rows = _list(
        expected["ordinary_intervals"],
        path=f"{path}.ordinary_intervals",
        code=code,
    )
    reconstructed_influence_account_root: str | None = None
    reconstructed_retained_influence_population_root: str | None = None
    sibling_source_work_id: str | None = None
    sibling_source_slot_order: int | None = None
    sibling_history_root: str | None = None
    if (
        account_schema == _COMPOSITION_HISTORY_OUTPUT_ACCOUNT_SCHEMA
        and account_profile == _COMPOSITION_HISTORY_OUTPUT_ACCOUNT_PROFILE
    ):
        valid_cardinality = (
            len(wave_rows) >= 2 and len(interval_rows) == len(wave_rows) + 1
        )
        cardinality_detail = (
            "composition requires at least two waves and prefix/between/suffix intervals"
        )
    elif (
        account_schema == _SINGLE_WAVE_COMPOSITION_HISTORY_OUTPUT_ACCOUNT_SCHEMA
        and account_profile == _SINGLE_WAVE_COMPOSITION_HISTORY_OUTPUT_ACCOUNT_PROFILE
    ):
        valid_cardinality = (
            len(wave_rows) == 1 and len(interval_rows) == len(wave_rows) + 1
        )
        cardinality_detail = (
            "single-wave composition requires exactly one wave and prefix/suffix intervals"
        )
    elif zero_wave_influence_profile:
        reconstructed_influence_account_root = (
            _reconstruct_zero_wave_retained_unresolved_influence(
                expected["retained_unresolved_influence"],
                path=f"{path}.retained_unresolved_influence",
                affected_work_id=affected_work_id,
                code=code,
            )
        )
        valid_cardinality = len(wave_rows) == 0 and len(interval_rows) == 1
        cardinality_detail = (
            "zero-wave influence composition requires zero waves, one ordinary "
            "interval, and reconstructible retained unresolved influence"
        )
    elif zero_wave_influence_population_profile:
        (
            reconstructed_retained_influence_population_root,
            reconstructed_influence_account_root,
        ) = _reconstruct_zero_wave_retained_influence_population(
            expected["retained_unresolved_influences"],
            path=f"{path}.retained_unresolved_influences",
            affected_work_id=affected_work_id,
            code=code,
        )
        valid_cardinality = len(wave_rows) == 0 and len(interval_rows) == 1
        cardinality_detail = (
            "zero-wave influence population requires zero waves, one ordinary "
            "interval, and reconstructible per-source retained influence"
        )
    elif single_wave_sibling_profile:
        sibling_path = f"{path}.sibling_source_negative"
        sibling = _mapping(
            expected["sibling_source_negative"],
            path=sibling_path,
            fields=_SINGLE_WAVE_SIBLING_SOURCE_NEGATIVE_FIELDS,
            code=code,
        )
        if sibling["schema"] != _SINGLE_WAVE_SIBLING_SOURCE_NEGATIVE_SCHEMA:
            _fail(
                TimelineOutputVerificationDisagreementCode.SCHEMA_PROFILE,
                f"{sibling_path}.schema",
                "single-wave sibling source-negative schema is unsupported",
            )
        sibling_source_work_id = _text(
            sibling["source_work_id"],
            path=f"{sibling_path}.source_work_id",
            code=code,
        )
        if not sibling_source_work_id:
            _fail(
                code,
                f"{sibling_path}.source_work_id",
                "single-wave sibling source-negative requires its source work",
            )
        sibling_source_slot_order = _integer(
            sibling["source_slot_order"],
            path=f"{sibling_path}.source_slot_order",
            minimum=0,
            code=code,
        )
        nested_influence = _mapping(
            sibling["retained_unresolved_influence"],
            path=f"{sibling_path}.retained_unresolved_influence",
            fields=_ZERO_WAVE_RETAINED_INFLUENCE_FIELDS,
            code=code,
        )
        if nested_influence["source_account_roots_root"] is not None:
            _fail(
                code,
                f"{sibling_path}.retained_unresolved_influence.source_account_roots_root",
                "sibling source-negative refuses checked-stage source account roots",
            )
        if nested_influence["source_compilation_provenance_root"] is None:
            _fail(
                code,
                f"{sibling_path}.retained_unresolved_influence.source_compilation_provenance_root",
                "sibling source-negative requires compilation provenance custody",
            )
        if nested_influence["affecting_work_id"] != sibling_source_work_id:
            _fail(
                code,
                f"{sibling_path}.retained_unresolved_influence.affecting_work_id",
                "sibling source-negative affecting work differs from its source slot",
            )
        reconstructed_influence_account_root = (
            _reconstruct_zero_wave_retained_unresolved_influence(
                sibling["retained_unresolved_influence"],
                path=f"{sibling_path}.retained_unresolved_influence",
                affected_work_id=affected_work_id,
                code=code,
            )
        )
        sibling_history_root = _root(
            nested_influence["source_history_input_account_root"],
            path=(
                f"{sibling_path}.retained_unresolved_influence."
                "source_history_input_account_root"
            ),
            code=code,
        )
        valid_cardinality = len(wave_rows) == 1 and len(interval_rows) == 2
        cardinality_detail = (
            "single-wave sibling source-negative composition requires exactly one "
            "wave and prefix/suffix intervals"
        )
    else:
        _fail(
            TimelineOutputVerificationDisagreementCode.SCHEMA_PROFILE,
            "root_inventory.output_account",
            "composition relations require a supported checked-history profile",
        )
    if not valid_cardinality:
        _fail(
            code,
            f"{path}.waves",
            cardinality_detail,
        )

    wave_fields = frozenset(
        {
            "schema",
            "source_subject_root",
            "execution_evidence_root",
            "sequence_evidence_root",
            "process_pre_state_root",
            "process_pre_revision",
            "process_post_state_root",
            "process_post_revision",
            "consumer_disposition",
            "consumer_result_root",
            "history_input_account_root",
            "history_input",
            "zero_output_receipts",
            "members",
        }
    )
    member_fields = frozenset(
        {
            "source_terminal_kind",
            "input_unit_ref",
            "input_owner_ref",
            "source_member_order",
            "terminal_root",
            "plan_member_ref",
            "checked_transition_outcome_root",
            "disposition",
            "sequence_index",
            "private_before_state_root",
            "private_after_state_root",
            "private_pre_attempt_revision",
            "evidence_root",
        }
    )
    wave_subjects: list[str] = []
    wave_execution_roots: list[str] = []
    contribution_occurrence_roots: set[str] = set()
    checked_history_roots: set[str] = set()
    blocked_private_positive_seen = False
    for wave_index, raw_wave in enumerate(wave_rows):
        wave_path = f"{path}.waves[{wave_index}]"
        wave = _mapping(raw_wave, path=wave_path, fields=wave_fields, code=code)
        if wave["schema"] != "timeline.checked_history_composition_output_wave.v1":
            _fail(code, f"{wave_path}.schema", "composition wave schema is unsupported")
        source_subject_root = _root(
            wave["source_subject_root"],
            path=f"{wave_path}.source_subject_root",
            code=code,
        )
        execution_root = _root(
            wave["execution_evidence_root"],
            path=f"{wave_path}.execution_evidence_root",
            code=code,
        )
        sequence_root = _root(
            wave["sequence_evidence_root"],
            path=f"{wave_path}.sequence_evidence_root",
            code=code,
        )
        pre_root = _root(
            wave["process_pre_state_root"],
            path=f"{wave_path}.process_pre_state_root",
            code=code,
        )
        pre_revision = _integer(
            wave["process_pre_revision"],
            path=f"{wave_path}.process_pre_revision",
            code=code,
        )
        post_root = _root(
            wave["process_post_state_root"],
            path=f"{wave_path}.process_post_state_root",
            code=code,
        )
        post_revision = _integer(
            wave["process_post_revision"],
            path=f"{wave_path}.process_post_revision",
            code=code,
        )
        consumer = _closed_text(
            wave["consumer_disposition"],
            allowed=frozenset({"installed_changed", "installed_unchanged", "blocked"}),
            path=f"{wave_path}.consumer_disposition",
            code=code,
        )
        consumer_result_root = _root(
            wave["consumer_result_root"],
            path=f"{wave_path}.consumer_result_root",
            code=code,
        )
        if consumer == "installed_changed":
            if post_root == pre_root or post_revision != pre_revision + 1:
                _fail(code, wave_path, "changed consumer checkpoint is inconsistent")
        elif post_root != pre_root or post_revision != pre_revision:
            _fail(code, wave_path, "non-installing consumer checkpoint is inconsistent")
        history_root = _root(
            wave["history_input_account_root"],
            path=f"{wave_path}.history_input_account_root",
            code=code,
        )
        history_value = wave["history_input"]
        history = _mapping(
            history_value,
            path=f"{wave_path}.history_input",
            fields=_HISTORY_INPUT_FROZEN_FIELDS,
            code=code,
        )
        if (
            history["schema"] != _CHECKED_TRANSITION_HISTORY_INPUT_FROZEN_SCHEMA
            or history["history_input_account_root"] != history_root
            or _text(history["affected_work_id"], path=f"{wave_path}.history_input.affected_work_id", code=code)
            != affected_work_id
        ):
            _fail(code, f"{wave_path}.history_input", "wave history anchor is inconsistent")
        source_roots = _mapping(
            history["source_account_roots"],
            path=f"{wave_path}.history_input.source_account_roots",
            fields=frozenset(
                {
                    "checked_input_account_root",
                    "checked_closure_root",
                    "checked_plan_account_root",
                    "plan_value_root",
                    "checked_transition_root",
                    "checked_disposition_root",
                }
            ),
            code=code,
        )
        checked_disposition_root = _optional_root(
            source_roots["checked_disposition_root"],
            path=f"{wave_path}.history_input.source_account_roots.checked_disposition_root",
            code=code,
        )
        if checked_disposition_root is None:
            _fail(
                TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
                f"{wave_path}.consumer_result_root",
                "mandatory wave consumer claim lacks a retained checked disposition account",
            )
        if consumer_result_root != checked_disposition_root:
            _fail(
                TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
                f"{wave_path}.consumer_result_root",
                "consumer result differs from the nested checked source-account disposition",
            )
        if history_root in checked_history_roots:
            _fail(code, f"{wave_path}.history_input_account_root", "wave history accounts must be unique")
        checked_history_roots.add(history_root)
        occurrence_values = _list(
            history["contribution_occurrence_roots"],
            path=f"{wave_path}.history_input.contribution_occurrence_roots",
            code=code,
        )
        wave_occurrence_roots = tuple(
            _root(value, path=f"{wave_path}.history_input.contribution_occurrence_roots[{index}]", code=code)
            for index, value in enumerate(occurrence_values)
        )
        if len(wave_occurrence_roots) != len(set(wave_occurrence_roots)) or contribution_occurrence_roots.intersection(wave_occurrence_roots):
            _fail(code, f"{wave_path}.history_input.contribution_occurrence_roots", "wave contribution occurrences must be unique across the composition")
        contribution_occurrence_roots.update(wave_occurrence_roots)

        members = _list(wave["members"], path=f"{wave_path}.members", code=code)
        evidence_roots: list[str] = []
        sequence_rows: list[tuple[int, dict[str, Primitive]]] = []
        member_rows: list[dict[str, Primitive]] = []
        for member_index, raw_member in enumerate(members):
            member_path = f"{wave_path}.members[{member_index}]"
            member = _mapping(raw_member, path=member_path, fields=member_fields, code=code)
            member_rows.append(member)
            source_terminal_kind = _text(member["source_terminal_kind"], path=f"{member_path}.source_terminal_kind", code=code)
            input_unit_ref = _root(member["input_unit_ref"], path=f"{member_path}.input_unit_ref", code=code)
            input_owner_ref = _optional_root(member["input_owner_ref"], path=f"{member_path}.input_owner_ref", code=code)
            source_member_order = _optional_integer(member["source_member_order"], path=f"{member_path}.source_member_order", code=code)
            terminal_root = _root(member["terminal_root"], path=f"{member_path}.terminal_root", code=code)
            plan_member_ref = _optional_root(member["plan_member_ref"], path=f"{member_path}.plan_member_ref", code=code)
            outcome_root = _optional_root(member["checked_transition_outcome_root"], path=f"{member_path}.checked_transition_outcome_root", code=code)
            disposition = _closed_text(member["disposition"], allowed=frozenset({"applied", "benign", "negative", "not_attempted"}), path=f"{member_path}.disposition", code=code)
            sequence_index = _optional_integer(member["sequence_index"], path=f"{member_path}.sequence_index", code=code)
            before_root = _optional_root(member["private_before_state_root"], path=f"{member_path}.private_before_state_root", code=code)
            after_root = _optional_root(member["private_after_state_root"], path=f"{member_path}.private_after_state_root", code=code)
            private_revision = _optional_integer(member["private_pre_attempt_revision"], path=f"{member_path}.private_pre_attempt_revision", code=code)
            if disposition == "not_attempted":
                if any(value is not None for value in (plan_member_ref, outcome_root, sequence_index, before_root, after_root, private_revision)):
                    _fail(code, member_path, "unattempted member must preserve explicit evidence absence")
            elif any(value is None for value in (plan_member_ref, outcome_root, sequence_index, before_root, after_root, private_revision)):
                _fail(code, member_path, "attempted member lacks its private sequence evidence")
            preimage: Primitive = {
                "schema": "timeline.history_composition_member_evidence.v1",
                "source_terminal_kind": source_terminal_kind,
                "input_unit_ref": input_unit_ref,
                "input_owner_ref": input_owner_ref,
                "source_member_order": source_member_order,
                "terminal_root": terminal_root,
                "plan_member_ref": plan_member_ref,
                "checked_transition_outcome_root": outcome_root,
                "disposition": disposition,
                "sequence_index": sequence_index,
                "private_before_state_root": before_root,
                "private_after_state_root": after_root,
                "private_pre_attempt_revision": private_revision,
            }
            evidence_root = _root(member["evidence_root"], path=f"{member_path}.evidence_root", code=code)
            if evidence_root != _identity_hash(preimage):
                _fail(TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH, f"{member_path}.evidence_root", "member evidence root does not reconstruct")
            evidence_roots.append(evidence_root)
            if sequence_index is not None:
                sequence_rows.append((sequence_index, member))
        expected_sequence_root = _identity_hash(
            {
                "schema": "timeline.history_composition_private_sequence.v1",
                "members": evidence_roots,
            }
        )
        if sequence_root != expected_sequence_root:
            _fail(TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH, f"{wave_path}.sequence_evidence_root", "private sequence root does not reconstruct")
        sequence_rows.sort(key=lambda item: item[0])
        if tuple(index for index, _member in sequence_rows) != tuple(range(len(sequence_rows))):
            _fail(code, f"{wave_path}.members", "private sequence indexes must be contiguous")
        private_before = pre_root
        applied_before = 0
        for seq_index, member in sequence_rows:
            member_path = f"{wave_path}.members.sequence[{seq_index}]"
            if member["private_before_state_root"] != private_before or not _same_primitive(
                member["private_pre_attempt_revision"], pre_revision + applied_before
            ):
                _fail(code, member_path, "private row does not join the preceding process/sequence checkpoint")
            if member["disposition"] == "applied":
                if member["private_before_state_root"] == member["private_after_state_root"]:
                    _fail(code, member_path, "applied private row must change its whole state")
                private_before = _text(member["private_after_state_root"], path=f"{member_path}.private_after_state_root", code=code)
                applied_before += 1
            elif member["private_before_state_root"] != member["private_after_state_root"]:
                _fail(code, member_path, "non-applied private row must preserve its whole state")
        if consumer == "installed_changed" and (private_before != post_root or applied_before == 0):
            _fail(code, wave_path, "installed consumer does not equal its private sequence result")
        if consumer == "installed_unchanged" and private_before != pre_root:
            _fail(code, wave_path, "unchanged consumer does not preserve its complete private fold")
        wave_execution_preimage: Primitive = {
            "schema": "timeline.history_composition_execution_evidence.v1",
            "source_subject_root": source_subject_root,
            "history_input_account_root": history_root,
            "sequence_evidence_root": sequence_root,
            "process_pre_state_root": pre_root,
            "process_pre_revision": pre_revision,
            "process_post_state_root": post_root,
            "process_post_revision": post_revision,
            "consumer_disposition": consumer,
            "consumer_result_root": consumer_result_root,
        }
        if execution_root != _identity_hash(wave_execution_preimage):
            _fail(TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH, f"{wave_path}.execution_evidence_root", "wave execution root does not reconstruct")
        wave_subjects.append(source_subject_root)
        wave_execution_roots.append(execution_root)

        wave_producers = tuple(
            producer
            for producer in producers
            if producer.variant == "committed_contribution"
            and producer.primary_fact_root in wave_occurrence_roots
        )
        ledger = _mapping(
            produced_outputs,
            path="account.produced_outputs",
            fields=frozenset({"schema", "population_root", "rows", "output_occurrence_terminals"}),
            code=code,
        )
        ledger_rows = _list(ledger["rows"], path="account.produced_outputs.rows", code=code)
        wave_producer_roots = {producer.producer_root for producer in wave_producers}
        wave_rows_for_ledger: list[Primitive] = []
        for row_index, raw_row in enumerate(ledger_rows):
            if not _is_exact_mapping(raw_row):
                _fail(code, f"account.produced_outputs.rows[{row_index}]", "produced row must be an object")
            if raw_row.get("output_role") == "committed_contribution_primary" and raw_row.get("producer_root") in wave_producer_roots:
                wave_rows_for_ledger.append(raw_row)
        wave_ledger: Primitive = {
            "schema": ledger["schema"],
            "population_root": ledger["population_root"],
            "rows": wave_rows_for_ledger,
            "output_occurrence_terminals": ledger["output_occurrence_terminals"],
        }
        receipt_account: dict[str, Primitive] = {
            "profile": _OUTPUT_ACCOUNT_PROFILE,
            "checked_transition_history_input": history,
            "contribution_zero_output_receipts": wave["zero_output_receipts"],
        }
        _contribution_zero_output_receipt_relations(
            receipt_account,
            producers=wave_producers,
            produced_outputs=wave_ledger,
            checked_history_input_expectation=None,
            composition_wave=True,
        )

        member_terminal_roots = _unique_root_list(
            history["member_terminal_roots"],
            path=f"{wave_path}.history_input.member_terminal_roots",
            code=code,
        )
        residual_terminal_roots = _unique_root_list(
            history["account_residual_terminal_roots"],
            path=f"{wave_path}.history_input.account_residual_terminal_roots",
            code=code,
        )
        expected_member_roots = (*member_terminal_roots, *residual_terminal_roots)
        observed_member_roots = tuple(
            _root(
                member["terminal_root"],
                path=f"{wave_path}.members[{index}].terminal_root",
                code=code,
            )
            for index, member in enumerate(member_rows)
        )
        if observed_member_roots != expected_member_roots:
            _fail(
                TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
                f"{wave_path}.members",
                "sequence rows do not preserve the nested member and residual terminal population",
            )

        committed_by_root: dict[str, dict[str, Primitive]] = {}
        for terminal_index, raw_terminal in enumerate(
            _list(
                history["committed_terminals"],
                path=f"{wave_path}.history_input.committed_terminals",
                code=code,
            )
        ):
            terminal_path = (
                f"{wave_path}.history_input.committed_terminals[{terminal_index}]"
            )
            terminal = _mapping(
                raw_terminal,
                path=terminal_path,
                fields=_COMMITTED_TERMINAL_FROZEN_FIELDS,
                code=code,
            )
            reconstructed = _reconstruct_committed_contribution_candidate(
                terminal,
                path=terminal_path,
                code=code,
            )
            if reconstructed.terminal_root in committed_by_root:
                _fail(code, terminal_path, "committed terminal root is duplicated")
            committed_by_root[reconstructed.terminal_root] = terminal

        benign_by_root: dict[str, dict[str, Primitive]] = {}
        for terminal_index, raw_terminal in enumerate(
            _list(
                history["benign_terminals"],
                path=f"{wave_path}.history_input.benign_terminals",
                code=code,
            )
        ):
            terminal_path = (
                f"{wave_path}.history_input.benign_terminals[{terminal_index}]"
            )
            terminal = _mapping(
                raw_terminal,
                path=terminal_path,
                fields=_BENIGN_TERMINAL_FROZEN_FIELDS,
                code=code,
            )
            terminal_root = _reconstruct_benign_no_write_terminal_root(
                terminal,
                path=terminal_path,
                code=code,
            )
            if terminal_root in benign_by_root:
                _fail(code, terminal_path, "benign terminal root is duplicated")
            benign_by_root[terminal_root] = terminal

        zero_output_by_root: dict[str, dict[str, Primitive]] = {}
        for terminal_index, raw_terminal in enumerate(
            _list(
                history["zero_output_terminals"],
                path=f"{wave_path}.history_input.zero_output_terminals",
                code=code,
            )
        ):
            terminal_path = (
                f"{wave_path}.history_input.zero_output_terminals[{terminal_index}]"
            )
            terminal = _mapping(
                raw_terminal,
                path=terminal_path,
                fields=frozenset({"terminal_root", "source_terminal_kind", "species"}),
                code=code,
            )
            terminal_root = _root(
                terminal["terminal_root"],
                path=f"{terminal_path}.terminal_root",
                code=code,
            )
            if terminal_root in zero_output_by_root:
                _fail(code, terminal_path, "zero-output terminal root is duplicated")
            zero_output_by_root[terminal_root] = terminal

        current_blocked_positive = False
        for member_index, member in enumerate(member_rows):
            member_path = f"{wave_path}.members[{member_index}]"
            terminal_root = _root(
                member["terminal_root"],
                path=f"{member_path}.terminal_root",
                code=code,
            )
            committed = committed_by_root.get(terminal_root)
            benign = benign_by_root.get(terminal_root)
            zero_output = zero_output_by_root.get(terminal_root)
            if committed is not None:
                terminal_path = f"{wave_path}.history_input.committed_terminals"
                if (
                    not _same_primitive(member["source_terminal_kind"], committed["source_terminal_kind"])
                    or not _same_primitive(member["input_unit_ref"], committed["input_unit_ref"])
                    or not _same_primitive(member["input_owner_ref"], committed["input_owner_ref"])
                    or not _same_primitive(member["source_member_order"], committed["source_member_order"])
                    or not _same_primitive(member["plan_member_ref"], committed["plan_member_ref"])
                    or not _same_primitive(
                        member["checked_transition_outcome_root"], committed["checked_transition_outcome_root"]
                    )
                    or member["disposition"] != "applied"
                    or not _same_primitive(member["private_pre_attempt_revision"], committed["state_revision"])
                    or not _same_primitive(member["private_after_state_root"], committed["returned_afterstate_root"])
                ):
                    _fail(
                        TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
                        member_path,
                        f"sequence member facts do not join the nested committed terminal at {terminal_path}",
                    )
                if member["disposition"] == "applied":
                    if blocked_private_positive_seen:
                        _fail(
                            TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
                            member_path,
                            "later positive follows private positive history from a blocked wave whose process state was not installed, and no retained typed prestate sufficiency relation supports that sequence",
                        )
                    if consumer == "blocked":
                        current_blocked_positive = True
            elif benign is not None:
                terminal_path = f"{wave_path}.history_input.benign_terminals"
                if (
                    not _same_primitive(member["source_terminal_kind"], benign["source_terminal_kind"])
                    or not _same_primitive(member["input_unit_ref"], benign["input_unit_ref"])
                    or not _same_primitive(member["input_owner_ref"], benign["input_owner_ref"])
                    or not _same_primitive(member["source_member_order"], benign["source_member_order"])
                    or not _same_primitive(member["plan_member_ref"], benign["plan_member_ref"])
                    or not _same_primitive(
                        member["checked_transition_outcome_root"], benign["checked_transition_outcome_root"]
                    )
                    or member["disposition"] != "benign"
                    or not _same_primitive(member["private_pre_attempt_revision"], benign["state_revision"])
                    or not _same_primitive(member["private_before_state_root"], member["private_after_state_root"])
                ):
                    _fail(
                        TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
                        member_path,
                        f"sequence member facts do not join the nested benign terminal at {terminal_path}",
                    )
            elif zero_output is not None:
                species = _text(
                    zero_output["species"],
                    path=f"{member_path}.zero_output_species",
                    code=code,
                )
                if (
                    not _same_primitive(member["source_terminal_kind"], zero_output["source_terminal_kind"])
                    or member["disposition"]
                    not in ({"negative", "not_attempted"} if species == "unresolved" else {"not_attempted"})
                ):
                    _fail(
                        TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
                        member_path,
                        "sequence member facts do not join the nested zero-output terminal",
                    )
            else:
                _fail(
                    TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
                    member_path,
                    "sequence member root has no nested terminal species",
                )
        if current_blocked_positive:
            blocked_private_positive_seen = True
    global_contribution_producers = {
        producer.primary_fact_root
        for producer in producers
        if producer.variant == "committed_contribution"
    }
    if contribution_occurrence_roots != global_contribution_producers:
        _fail(code, f"{path}.waves", "per-wave terminals do not conserve the declared contribution population")
    if len(wave_subjects) != len(set(wave_subjects)):
        _fail(code, f"{path}.waves", "composition source subjects must be unique")

    interval_fields = frozenset(
        {
            "schema",
            "before_source_subject_root",
            "after_source_subject_root",
            "before_state_root",
            "after_state_root",
            "before_revision",
            "after_revision",
            "operation_occurrence_roots",
            "temporal_event_occurrence_roots",
            "migration_event_occurrence_roots",
            "interval_root",
        }
    )
    interval_roots: list[str] = []
    previous_source: str | None = None
    previous_state = base_snapshot_root
    previous_revision = base_revision
    for interval_index, raw_interval in enumerate(interval_rows):
        interval_path = f"{path}.ordinary_intervals[{interval_index}]"
        interval = _mapping(raw_interval, path=interval_path, fields=interval_fields, code=code)
        if interval["schema"] != "timeline.checked_history_composition_output_interval.v1":
            _fail(code, f"{interval_path}.schema", "ordinary interval schema is unsupported")
        before_source = _optional_root(interval["before_source_subject_root"], path=f"{interval_path}.before_source_subject_root", code=code)
        after_source = _optional_root(interval["after_source_subject_root"], path=f"{interval_path}.after_source_subject_root", code=code)
        before_state = _root(interval["before_state_root"], path=f"{interval_path}.before_state_root", code=code)
        after_state = _root(interval["after_state_root"], path=f"{interval_path}.after_state_root", code=code)
        before_revision = _integer(interval["before_revision"], path=f"{interval_path}.before_revision", code=code)
        after_revision = _integer(interval["after_revision"], path=f"{interval_path}.after_revision", code=code)
        occurrence_sets: dict[str, list[Primitive]] = {}
        for population_name in ("operation_occurrence_roots", "temporal_event_occurrence_roots", "migration_event_occurrence_roots"):
            values = _list(interval[population_name], path=f"{interval_path}.{population_name}", code=code)
            roots = tuple(_root(value, path=f"{interval_path}.{population_name}[{index}]", code=code) for index, value in enumerate(values))
            if len(roots) != len(set(roots)):
                _fail(code, f"{interval_path}.{population_name}", "ordinary interval occurrences must be unique")
            occurrence_sets[population_name] = list(roots)
        if (
            not occurrence_sets["operation_occurrence_roots"]
            and not occurrence_sets["temporal_event_occurrence_roots"]
            and not occurrence_sets["migration_event_occurrence_roots"]
            # Exact species: both operands are _integer-validated or checker-computed ints.
            and (before_state != after_state or before_revision != after_revision)
        ):
            _fail(code, interval_path, "ordinary state change lacks an input occurrence")
        interval_preimage: Primitive = {
            "schema": "timeline.history_composition_ordinary_interval.v1",
            "before_source_subject_root": before_source,
            "after_source_subject_root": after_source,
            "before_state_root": before_state,
            "after_state_root": after_state,
            "before_revision": before_revision,
            "after_revision": after_revision,
            "operation_occurrence_roots": occurrence_sets["operation_occurrence_roots"],
            "temporal_event_occurrence_roots": occurrence_sets["temporal_event_occurrence_roots"],
            "migration_event_occurrence_roots": occurrence_sets["migration_event_occurrence_roots"],
        }
        interval_root = _root(interval["interval_root"], path=f"{interval_path}.interval_root", code=code)
        if interval_root != _identity_hash(interval_preimage):
            _fail(TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH, f"{interval_path}.interval_root", "ordinary interval root does not reconstruct")
        if interval_index < len(wave_rows):
            wave = _mapping(wave_rows[interval_index], path=f"{path}.waves[{interval_index}]", fields=wave_fields, code=code)
            wave_pre = _root(wave["process_pre_state_root"], path=f"{path}.waves[{interval_index}].process_pre_state_root", code=code)
            wave_pre_revision = _integer(wave["process_pre_revision"], path=f"{path}.waves[{interval_index}].process_pre_revision", code=code)
            subject = _root(wave["source_subject_root"], path=f"{path}.waves[{interval_index}].source_subject_root", code=code)
            if (
                before_source != previous_source
                or after_source != subject
                or before_state != previous_state
                or after_state != wave_pre
                # Exact species: both operands are _integer-validated or checker-computed ints.
                or before_revision != previous_revision
                or after_revision != wave_pre_revision
            ):
                _fail(code, interval_path, "ordinary interval does not join the adjacent process checkpoints")
            previous_source = subject
            previous_state = _root(wave["process_post_state_root"], path=f"{path}.waves[{interval_index}].process_post_state_root", code=code)
            previous_revision = _integer(wave["process_post_revision"], path=f"{path}.waves[{interval_index}].process_post_revision", code=code)
        else:
            if (
                before_source != previous_source
                or after_source is not None
                or before_state != previous_state
                or after_state != final_snapshot_root
                # Exact species: both operands are _integer-validated or checker-computed ints.
                or before_revision != previous_revision
                or after_revision != final_revision
            ):
                _fail(code, interval_path, "ordinary suffix does not join the retained final snapshot")
        interval_roots.append(interval_root)

    if (
        sibling_history_root is not None
        and sibling_history_root in checked_history_roots
    ):
        _fail(
            code,
            f"{path}.sibling_source_negative.retained_unresolved_influence.source_history_input_account_root",
            "sibling source-negative duplicates a checked wave history account",
        )
    selected_subject_root = _identity_hash(
        {
            "schema": "timeline.history_composition_selected_source_population.v1",
            "affected_work_id": affected_work_id,
            "source_run_root": source_run_root,
            "source_subject_roots": wave_subjects,
        }
    )
    if expected["selected_source_subject_root"] != selected_subject_root:
        _fail(TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH, f"{path}.selected_source_subject_root", "selected source population root does not reconstruct")
    expected_population_preimage: dict[str, Primitive] = {
        "schema": "timeline.checked_history_composition_expected_population.v1",
        "affected_work_id": affected_work_id,
        "source_run_root": source_run_root,
        "compiler_input_account_root": compiler_input_root,
        "base_value_root": base_value_root,
        "base_snapshot_root": base_snapshot_root,
        "base_revision": base_revision,
        "final_snapshot_root": final_snapshot_root,
        "final_revision": final_revision,
        "selected_source_subject_root": selected_subject_root,
        "source_subject_roots": wave_subjects,
        "ordinary_interval_roots": interval_roots,
    }
    composition_preimage: dict[str, Primitive] = {
        "schema": "timeline.checked_history_composition.internal.v1",
        "expected_population_root": population_root,
        "wave_execution_roots": wave_execution_roots,
        "ordinary_interval_roots": interval_roots,
    }
    if zero_wave_influence_profile:
        if reconstructed_influence_account_root is None:
            raise RuntimeError("zero-wave composition lost its reconstructed influence root")
        expected_population_preimage["influence_account_root"] = (
            reconstructed_influence_account_root
        )
        composition_preimage["influence_account_root"] = (
            reconstructed_influence_account_root
        )
    if zero_wave_influence_population_profile:
        if (
            reconstructed_influence_account_root is None
            or reconstructed_retained_influence_population_root is None
        ):
            raise RuntimeError(
                "zero-wave influence population lost its reconstructed roots"
            )
        for preimage in (expected_population_preimage, composition_preimage):
            preimage["schema"] = (
                "timeline.checked_history_composition_expected_population.v2"
                if preimage is expected_population_preimage
                else "timeline.checked_history_composition.internal.v2"
            )
            preimage["retained_influence_population_root"] = (
                reconstructed_retained_influence_population_root
            )
            preimage["union_influence_account_root"] = (
                reconstructed_influence_account_root
            )
    if single_wave_sibling_profile:
        if (
            reconstructed_influence_account_root is None
            or sibling_source_work_id is None
            or sibling_source_slot_order is None
            or sibling_history_root is None
        ):
            raise RuntimeError(
                "single-wave sibling source-negative composition lost its reconstructed influence"
            )
        for preimage in (expected_population_preimage, composition_preimage):
            preimage["sibling_source_work_id"] = sibling_source_work_id
            preimage["sibling_source_slot_order"] = sibling_source_slot_order
            preimage["sibling_influence_account_root"] = (
                reconstructed_influence_account_root
            )
            preimage["sibling_history_input_account_root"] = sibling_history_root
    if population_root != _identity_hash(expected_population_preimage):
        _fail(TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH, f"{path}.expected_population_root", "retained population root does not reconstruct")
    if expected_root != _identity_hash(composition_preimage):
        _fail(TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH, f"{path}.composition_root", "composition root does not reconstruct")


def _contribution_zero_output_receipt_relations(
    account: dict[str, Primitive],
    *,
    producers: tuple[_ProducerFact, ...],
    produced_outputs: Primitive,
    checked_history_input_expectation: bytes | None,
    composition_wave: bool = False,
) -> None:
    """Reconstruct W1-4 receipts, CORE-4 candidates, and the CORE-1 account root."""

    code = TimelineOutputVerificationDisagreementCode.OUTPUT_KEY
    path = "account.contribution_zero_output_receipts"
    history_path = "account.checked_transition_history_input"
    zero_only_path = "account.checked_history_zero_output_receipts"
    contribution_producers = {
        producer.producer_root: producer for producer in producers if producer.variant == "committed_contribution"
    }
    has_section = "contribution_zero_output_receipts" in account
    has_zero_only_section = "checked_history_zero_output_receipts" in account
    has_history = "checked_transition_history_input" in account
    account_profile = _text(
        account["profile"],
        path="account.profile",
        code=TimelineOutputVerificationDisagreementCode.SCHEMA_PROFILE,
    )
    zero_only_profile = account_profile == _ZERO_ONLY_HISTORY_OUTPUT_ACCOUNT_PROFILE
    if composition_wave:
        if (
            not has_history
            or not has_section
            or has_zero_only_section
            or checked_history_input_expectation is not None
        ):
            _fail(
                code,
                path,
                "composition wave requires its own nested history projection and receipt relation",
            )
        relation_key = "contribution_zero_output_receipts"
        relation_path = path
        expected_history_schema = _CHECKED_TRANSITION_HISTORY_INPUT_FROZEN_SCHEMA
        expected_receipts_schema = _CONTRIBUTION_ZERO_OUTPUT_RECEIPTS_SCHEMA
    elif zero_only_profile:
        if contribution_producers:
            _fail(
                code,
                zero_only_path,
                "zero-only checked-history profile refuses committed-contribution producers",
            )
        if (
            has_section
            or not has_zero_only_section
            or not has_history
            or checked_history_input_expectation is None
            or "checked_history_input_expectation_root" not in account
        ):
            _fail(
                code,
                zero_only_path,
                "zero-only checked-history profile requires its product-carried projection, history, and zero-output receipts",
            )
        expected_history = _mapping(
            _decode(
                checked_history_input_expectation,
                path="account.checked_history_input_expectation",
            ),
            path="account.checked_history_input_expectation",
            fields=_HISTORY_INPUT_FROZEN_FIELDS,
            code=code,
        )
        if expected_history["schema"] != _CHECKED_TRANSITION_HISTORY_INPUT_ZERO_ONLY_FROZEN_SCHEMA:
            _fail(
                code,
                "account.checked_history_input_expectation.schema",
                "product-carried zero-only history projection schema is incorrect",
            )
        expected_history_root = _root(
            account["checked_history_input_expectation_root"],
            path="account.checked_history_input_expectation_root",
            code=code,
        )
        if expected_history_root != _identity_hash(expected_history):
            _fail(
                TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH,
                "account.checked_history_input_expectation_root",
                "product-carried history projection root does not reconstruct",
            )
        if _canonical_bytes(account["checked_transition_history_input"]) != _canonical_bytes(
            expected_history
        ):
            _fail(
                TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH,
                history_path,
                "frozen zero-only history differs from its product-carried projection",
            )
        relation_key = "checked_history_zero_output_receipts"
        relation_path = zero_only_path
        expected_history_schema = _CHECKED_TRANSITION_HISTORY_INPUT_ZERO_ONLY_FROZEN_SCHEMA
        expected_receipts_schema = _CHECKED_HISTORY_ZERO_OUTPUT_RECEIPTS_SCHEMA
    elif account_profile == _OUTPUT_ACCOUNT_PROFILE:
        if (
            checked_history_input_expectation is not None
            or "checked_history_input_expectation_root" in account
            or has_zero_only_section
        ):
            _fail(
                code,
                path,
                "product-carried zero-only history projection requires its additive account profile",
            )
        if bool(contribution_producers) != has_section or bool(contribution_producers) != has_history:
            _fail(
                code,
                path,
                "contribution partition requires exactly its frozen history-input account and zero-output receipts",
            )
        if not contribution_producers:
            return
        relation_key = "contribution_zero_output_receipts"
        relation_path = path
        expected_history_schema = _CHECKED_TRANSITION_HISTORY_INPUT_FROZEN_SCHEMA
        expected_receipts_schema = _CONTRIBUTION_ZERO_OUTPUT_RECEIPTS_SCHEMA
    else:
        _fail(
            TimelineOutputVerificationDisagreementCode.SCHEMA_PROFILE,
            "account.profile",
            "checked-history receipt relation received an unsupported output-account profile",
        )
    path = relation_path
    history = _mapping(
        account["checked_transition_history_input"],
        path=history_path,
        fields=_HISTORY_INPUT_FROZEN_FIELDS,
        code=code,
    )
    if history["schema"] != expected_history_schema:
        _fail(
            code,
            history_path,
            "checked history-input projection schema is incorrect",
        )
    profile_id = _history_input_anchor_text(
        history["profile_id"],
        path=f"{history_path}.profile_id",
        code=code,
    )
    affecting_work_id = _history_input_anchor_text(
        history["affecting_work_id"],
        path=f"{history_path}.affecting_work_id",
        code=code,
    )
    affected_work_id = _history_input_anchor_text(
        history["affected_work_id"],
        path=f"{history_path}.affected_work_id",
        code=code,
    )
    source_roots = _mapping(
        history["source_account_roots"],
        path=f"{history_path}.source_account_roots",
        fields=_SOURCE_ACCOUNT_ROOTS_FIELDS,
        code=code,
    )
    checked_input_account_root = _root(
        source_roots["checked_input_account_root"],
        path=f"{history_path}.source_account_roots.checked_input_account_root",
        code=code,
    )
    checked_closure_root = _root(
        source_roots["checked_closure_root"],
        path=f"{history_path}.source_account_roots.checked_closure_root",
        code=code,
    )
    checked_plan_account_root = _root(
        source_roots["checked_plan_account_root"],
        path=f"{history_path}.source_account_roots.checked_plan_account_root",
        code=code,
    )
    plan_value_root = _optional_root(
        source_roots["plan_value_root"],
        path=f"{history_path}.source_account_roots.plan_value_root",
        code=code,
    )
    checked_transition_root = _optional_root(
        source_roots["checked_transition_root"],
        path=f"{history_path}.source_account_roots.checked_transition_root",
        code=code,
    )
    checked_disposition_root = _optional_root(
        source_roots["checked_disposition_root"],
        path=f"{history_path}.source_account_roots.checked_disposition_root",
        code=code,
    )
    if (checked_transition_root is None) != (checked_disposition_root is None):
        _fail(
            code,
            f"{history_path}.source_account_roots",
            "transition and disposition roots must be present together",
        )
    if checked_transition_root is not None and plan_value_root is None:
        _fail(
            code,
            f"{history_path}.source_account_roots.plan_value_root",
            "a transition root requires a produced plan value",
        )
    source_account_roots_root = _identity_hash(
        {
            "schema": _SOURCE_ACCOUNT_ROOTS_SCHEMA,
            "checked_input_account_root": checked_input_account_root,
            "checked_closure_root": checked_closure_root,
            "checked_plan_account_root": checked_plan_account_root,
            "plan_value_root": plan_value_root,
            "checked_transition_root": checked_transition_root,
            "checked_disposition_root": checked_disposition_root,
        }
    )
    carried_influence_account_root = _root(
        history["influence_account_root"],
        path=f"{history_path}.influence_account_root",
        code=code,
    )
    member_terminal_roots = _unique_root_list(
        history["member_terminal_roots"],
        path=f"{history_path}.member_terminal_roots",
        code=code,
    )
    residual_terminal_roots = _unique_root_list(
        history["account_residual_terminal_roots"],
        path=f"{history_path}.account_residual_terminal_roots",
        code=code,
    )
    staged_terminal_roots = member_terminal_roots + residual_terminal_roots
    if len(staged_terminal_roots) != len(set(staged_terminal_roots)):
        _fail(
            code,
            f"{history_path}.member_terminal_roots",
            "member and residual terminal roots must be disjoint",
        )
    carried_account_root = _root(
        history["history_input_account_root"],
        path=f"{history_path}.history_input_account_root",
        code=code,
    )
    occurrence_roots = [
        _root(
            item,
            path=f"{history_path}.contribution_occurrence_roots[{index}]",
            code=code,
        )
        for index, item in enumerate(
            _list(
                history["contribution_occurrence_roots"],
                path=f"{history_path}.contribution_occurrence_roots",
                code=code,
            )
        )
    ]
    producer_roots = sorted(producer.primary_fact_root for producer in contribution_producers.values())
    if sorted(occurrence_roots) != producer_roots or len(occurrence_roots) != len(set(occurrence_roots)):
        _fail(
            code,
            f"{history_path}.contribution_occurrence_roots",
            "history-input contribution occurrence roots do not join declared producers",
        )
    committed_path = f"{history_path}.committed_terminals"
    committed_terminals = _list(
        history["committed_terminals"],
        path=committed_path,
        code=code,
    )
    if len(committed_terminals) != len(occurrence_roots):
        _fail(
            code,
            committed_path,
            "committed terminals do not join contribution occurrence roots",
        )
    ledger = _mapping(
        produced_outputs,
        path="account.produced_outputs",
        fields=frozenset({"schema", "population_root", "rows", "output_occurrence_terminals"}),
        code=code,
    )
    version_by_producer: dict[str, dict[str, Primitive]] = {}
    for index, raw in enumerate(_list(ledger["rows"], path="account.produced_outputs.rows", code=code)):
        if not _is_exact_mapping(raw):
            _fail(code, committed_path, "produced row must be an object")
        output_role = _text(
            raw["output_role"],
            path=f"account.produced_outputs.rows[{index}].output_role",
            code=code,
        )
        if output_role != "committed_contribution_primary":
            continue
        producer_root = _root(
            raw["producer_root"],
            path=f"account.produced_outputs.rows[{index}].producer_root",
            code=code,
        )
        if producer_root in version_by_producer:
            _fail(
                code,
                f"account.produced_outputs.rows[{index}].producer_root",
                "committed-contribution producer landed more than one primary version",
            )
        version_by_producer[producer_root] = _intrinsic_version(
            raw["final_version"],
            path=f"account.produced_outputs.rows[{index}].final_version",
            require_contribution_origin=True,
        )
    if committed_terminals and checked_transition_root is None:
        _fail(
            code,
            f"{history_path}.source_account_roots.checked_transition_root",
            "a committed terminal requires a checked transition root",
        )
    joined_producer_roots: set[str] = set()
    reconstructed_committed_roots: list[str] = []
    for index, terminal_value in enumerate(committed_terminals):
        terminal_path = f"{committed_path}[{index}]"
        terminal = _mapping(
            terminal_value,
            path=terminal_path,
            fields=_COMMITTED_TERMINAL_FROZEN_FIELDS,
            code=code,
        )
        candidate = _reconstruct_committed_contribution_candidate(
            terminal,
            path=terminal_path,
            code=code,
        )
        occurrence_root = candidate.occurrence_root
        producer_root = candidate.producer_root
        expected_version = candidate.expected_version
        terminal_root = candidate.terminal_root
        terminal_profile_id = _text(
            terminal["profile_id"],
            path=f"{terminal_path}.profile_id",
            code=code,
        )
        if terminal_profile_id != profile_id:
            _fail(
                code,
                f"{terminal_path}.profile_id",
                "committed terminal profile does not anchor the history-input account",
            )
        if (
            _text(
                terminal["affecting_work_id"],
                path=f"{terminal_path}.affecting_work_id",
                code=code,
            )
            != affecting_work_id
        ):
            _fail(
                code,
                f"{terminal_path}.affecting_work_id",
                "committed terminal affecting work does not anchor the history-input account",
            )
        if (
            _text(
                terminal["affected_work_id"],
                path=f"{terminal_path}.affected_work_id",
                code=code,
            )
            != affected_work_id
        ):
            _fail(
                code,
                f"{terminal_path}.affected_work_id",
                "committed terminal affected work does not anchor the history-input account",
            )
        if occurrence_root != occurrence_roots[index]:
            _fail(
                code,
                f"{terminal_path}.contribution_occurrence_root",
                "committed terminal does not join contribution_occurrence_roots",
            )
        producer = contribution_producers.get(producer_root)
        if producer is None or producer.primary_fact_root != occurrence_root:
            _fail(
                code,
                terminal_path,
                "committed terminal does not join its declared producer",
            )
        if producer_root not in version_by_producer:
            _fail(
                code,
                terminal_path,
                "committed terminal has no produced contribution version",
            )
        produced_version = version_by_producer[producer_root]
        if _canonical_bytes(produced_version) != _canonical_bytes(expected_version):
            _fail(
                code,
                "account.produced_outputs.rows.final_version",
                "committed-contribution version does not reconstruct from the frozen committed terminal",
            )
        if terminal_root in reconstructed_committed_roots:
            _fail(
                code,
                terminal_path,
                "committed terminal roots must be unique",
            )
        reconstructed_committed_roots.append(terminal_root)
        joined_producer_roots.add(producer_root)
    if joined_producer_roots != set(contribution_producers):
        _fail(
            code,
            committed_path,
            "committed terminals and declared contribution producers are not bijective",
        )
    if set(version_by_producer) != joined_producer_roots:
        _fail(
            code,
            committed_path,
            "produced contribution versions and committed terminals are not bijective",
        )
    reconstructed_benign_roots: dict[str, str] = {}
    benign_path = f"{history_path}.benign_terminals"
    for index, terminal_value in enumerate(_list(history["benign_terminals"], path=benign_path, code=code)):
        terminal_path = f"{benign_path}[{index}]"
        terminal = _mapping(
            terminal_value,
            path=terminal_path,
            fields=_BENIGN_TERMINAL_FROZEN_FIELDS,
            code=code,
        )
        terminal_root = _reconstruct_benign_no_write_terminal_root(
            terminal,
            path=terminal_path,
            code=code,
        )
        if (
            _text(
                terminal["profile_id"],
                path=f"{terminal_path}.profile_id",
                code=code,
            )
            != profile_id
        ):
            _fail(
                code,
                f"{terminal_path}.profile_id",
                "benign terminal profile does not anchor the history-input account",
            )
        if (
            _text(
                terminal["affecting_work_id"],
                path=f"{terminal_path}.affecting_work_id",
                code=code,
            )
            != affecting_work_id
        ):
            _fail(
                code,
                f"{terminal_path}.affecting_work_id",
                "benign terminal affecting work does not anchor the history-input account",
            )
        if (
            _text(
                terminal["affected_work_id"],
                path=f"{terminal_path}.affected_work_id",
                code=code,
            )
            != affected_work_id
        ):
            _fail(
                code,
                f"{terminal_path}.affected_work_id",
                "benign terminal affected work does not anchor the history-input account",
            )
        if terminal_root in reconstructed_benign_roots:
            _fail(
                code,
                terminal_path,
                "benign terminal roots must be unique",
            )
        reconstructed_benign_roots[terminal_root] = _closed_text(
            terminal["source_terminal_kind"],
            allowed=_CONTRIBUTION_ZERO_OUTPUT_BENIGN_KINDS,
            path=f"{terminal_path}.source_terminal_kind",
            code=code,
        )
    reconstructed_exclusion_roots: dict[str, str] = {}
    exclusion_path = f"{history_path}.exclusion_terminals"
    for index, terminal_value in enumerate(_list(history["exclusion_terminals"], path=exclusion_path, code=code)):
        terminal_path = f"{exclusion_path}[{index}]"
        terminal = _mapping(
            terminal_value,
            path=terminal_path,
            fields=_EXCLUSION_TERMINAL_FROZEN_FIELDS,
            code=code,
        )
        terminal_root = _reconstruct_proved_exclusion_terminal_root(
            terminal,
            path=terminal_path,
            code=code,
        )
        if (
            _text(
                terminal["profile_id"],
                path=f"{terminal_path}.profile_id",
                code=code,
            )
            != profile_id
        ):
            _fail(
                code,
                f"{terminal_path}.profile_id",
                "exclusion terminal profile does not anchor the history-input account",
            )
        if (
            _text(
                terminal["affecting_work_id"],
                path=f"{terminal_path}.affecting_work_id",
                code=code,
            )
            != affecting_work_id
        ):
            _fail(
                code,
                f"{terminal_path}.affecting_work_id",
                "exclusion terminal affecting work does not anchor the history-input account",
            )
        if (
            _text(
                terminal["affected_work_id"],
                path=f"{terminal_path}.affected_work_id",
                code=code,
            )
            != affected_work_id
        ):
            _fail(
                code,
                f"{terminal_path}.affected_work_id",
                "exclusion terminal affected work does not anchor the history-input account",
            )
        if terminal_root in reconstructed_exclusion_roots:
            _fail(
                code,
                terminal_path,
                "exclusion terminal roots must be unique",
            )
        reconstructed_exclusion_roots[terminal_root] = _closed_text(
            terminal["source_terminal_kind"],
            allowed=_CONTRIBUTION_ZERO_OUTPUT_EXCLUSION_KINDS,
            path=f"{terminal_path}.source_terminal_kind",
            code=code,
        )
    if set(reconstructed_benign_roots) & set(reconstructed_exclusion_roots):
        _fail(
            TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH,
            benign_path,
            "benign and exclusion terminal roots must be disjoint",
        )
    relation = _mapping(
        account[relation_key],
        path=relation_path,
        fields=frozenset({"schema", "terminals", "receipts", "influence_count"}),
        code=code,
    )
    if relation["schema"] != expected_receipts_schema:
        _fail(code, relation_path, "checked-history zero-output receipt schema is incorrect")
    account_terminals = _list(
        history["zero_output_terminals"],
        path=f"{history_path}.zero_output_terminals",
        code=code,
    )
    terminals = _list(relation["terminals"], path=f"{path}.terminals", code=code)
    receipts = _list(relation["receipts"], path=f"{path}.receipts", code=code)
    if len(account_terminals) != len(receipts) or len(terminals) != len(receipts):
        _fail(
            code,
            relation_path,
            "contribution zero-output terminals and receipts are not bijective",
        )
    expected_receipts: list[dict[str, Primitive]] = []
    expected_terminals: list[dict[str, Primitive]] = []
    seen_roots: set[str] = set()
    influence_total = 0
    benign_count = 0
    exclusion_count = 0
    unresolved_count = 0
    zero_output_member_roots: set[str] = set()
    zero_output_residual_roots: set[str] = set()
    for index, terminal_value in enumerate(account_terminals):
        terminal_path = f"{history_path}.zero_output_terminals[{index}]"
        terminal = _mapping(
            terminal_value,
            path=terminal_path,
            fields=frozenset({"terminal_root", "source_terminal_kind", "species"}),
            code=code,
        )
        terminal_root = _root(
            terminal["terminal_root"],
            path=f"{terminal_path}.terminal_root",
            code=code,
        )
        if terminal_root in seen_roots:
            _fail(code, terminal_path, "zero-output terminal roots must be unique")
        seen_roots.add(terminal_root)
        kind = _text(
            terminal["source_terminal_kind"],
            path=f"{terminal_path}.source_terminal_kind",
            code=code,
        )
        carried_species = _text(
            terminal["species"],
            path=f"{terminal_path}.species",
            code=code,
        )
        if carried_species not in _CONTRIBUTION_ZERO_OUTPUT_SPECIES:
            _fail(code, f"{terminal_path}.species", "zero-output species is closed")
        species = _contribution_zero_output_species_for_kind(
            kind,
            path=f"{terminal_path}.source_terminal_kind",
            code=code,
        )
        if carried_species != species:
            _fail(
                code,
                f"{terminal_path}.species",
                "zero-output species does not join source_terminal_kind",
            )
        if species == "benign":
            reconstructed_kind = reconstructed_benign_roots.get(terminal_root)
            if reconstructed_kind is None:
                _fail(
                    TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH,
                    f"{terminal_path}.terminal_root",
                    "benign terminal root does not reconstruct from frozen CORE-1 fields",
                )
            if reconstructed_kind != kind:
                _fail(
                    TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH,
                    f"{terminal_path}.source_terminal_kind",
                    "benign stub kind does not join reconstructed CORE-1 terminal",
                )
            del reconstructed_benign_roots[terminal_root]
            benign_count += 1
        elif species == "exclusion":
            reconstructed_kind = reconstructed_exclusion_roots.get(terminal_root)
            if reconstructed_kind is None:
                _fail(
                    TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH,
                    f"{terminal_path}.terminal_root",
                    "exclusion terminal root does not reconstruct from frozen CORE-1 fields",
                )
            if reconstructed_kind != kind:
                _fail(
                    TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH,
                    f"{terminal_path}.source_terminal_kind",
                    "exclusion stub kind does not join reconstructed CORE-1 terminal",
                )
            del reconstructed_exclusion_roots[terminal_root]
            exclusion_count += 1
        else:
            unresolved_count += 1
        if kind in _HISTORY_INPUT_RESIDUAL_KINDS:
            if terminal_root not in residual_terminal_roots:
                _fail(
                    code,
                    terminal_path,
                    "residual zero-output terminal is not in account_residual_terminal_roots",
                )
            zero_output_residual_roots.add(terminal_root)
        else:
            if terminal_root not in member_terminal_roots:
                _fail(
                    code,
                    terminal_path,
                    "member zero-output terminal is not in member_terminal_roots",
                )
            zero_output_member_roots.add(terminal_root)
        influence_count = 1 if species == "unresolved" else 0
        influence_total += influence_count
        expected_terminal: dict[str, Primitive] = {
            "terminal_root": terminal_root,
            "source_terminal_kind": kind,
            "species": species,
        }
        expected_terminals.append(expected_terminal)
        expected_receipt: dict[str, Primitive] = {
            "schema": _CONTRIBUTION_ZERO_OUTPUT_RECEIPT_SCHEMA,
            "terminal_root": terminal_root,
            "source_terminal_kind": kind,
            "species": species,
            "influence_count": influence_count,
        }
        expected_receipt["receipt_root"] = _identity_hash(expected_receipt)
        expected_receipts.append(expected_receipt)
    ordered_pairs = sorted(
        zip(expected_terminals, expected_receipts, strict=True),
        key=lambda pair: str(pair[0]["terminal_root"]),
    )
    ordered_terminals = [pair[0] for pair in ordered_pairs]
    ordered_receipts = [pair[1] for pair in ordered_pairs]
    if reconstructed_benign_roots:
        _fail(
            TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH,
            f"{history_path}.benign_terminals",
            "benign terminals do not join zero-output stubs",
        )
    if reconstructed_exclusion_roots:
        _fail(
            TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH,
            f"{history_path}.exclusion_terminals",
            "exclusion terminals do not join zero-output stubs",
        )
    if _canonical_bytes(account_terminals) != _canonical_bytes(ordered_terminals):
        _fail(
            code,
            f"{history_path}.zero_output_terminals",
            "contribution history-input zero-output terminals are not canonically ordered",
        )
    if _canonical_bytes(terminals) != _canonical_bytes(ordered_terminals):
        _fail(
            code,
            f"{relation_path}.terminals",
            "contribution zero-output terminals do not join the history-input account",
        )
    if _canonical_bytes(receipts) != _canonical_bytes(ordered_receipts):
        _fail(
            code,
            f"{relation_path}.receipts",
            "contribution zero-output receipts do not independently reconstruct",
        )
    declared_influence = relation["influence_count"]
    if type(declared_influence) is not int or declared_influence != influence_total:
        _fail(
            code,
            f"{relation_path}.influence_count",
            "contribution zero-output influence count does not reconstruct",
        )
    reconstructed_committed_set = set(reconstructed_committed_roots)
    if reconstructed_committed_set & seen_roots:
        _fail(
            code,
            committed_path,
            "committed terminal roots collide with zero-output terminal roots",
        )
    if not reconstructed_committed_set.issubset(set(member_terminal_roots)):
        _fail(
            code,
            committed_path,
            "reconstructed committed terminal roots do not join member_terminal_roots",
        )
    expected_member_roots = reconstructed_committed_set | zero_output_member_roots
    expected_residual_roots = zero_output_residual_roots
    if set(member_terminal_roots) != expected_member_roots:
        _fail(
            code,
            f"{history_path}.member_terminal_roots",
            "member terminal roots do not join reconstructed committed and zero-output terminals",
        )
    if set(residual_terminal_roots) != expected_residual_roots:
        _fail(
            code,
            f"{history_path}.account_residual_terminal_roots",
            "residual terminal roots do not join reconstructed zero-output terminals",
        )
    if unresolved_count == 0:
        expected_influence_account_root = _identity_hash(
            {
                "schema": _INFLUENCE_ACCOUNT_SCHEMA,
                "affected_work_id": affected_work_id,
                "influence_count": 0,
                "influence_roots": [],
            }
        )
        if carried_influence_account_root != expected_influence_account_root:
            _fail(
                code,
                f"{history_path}.influence_account_root",
                "empty influence account root does not independently recompute",
            )
        influence_account_root = expected_influence_account_root
    else:
        influence_account_root = carried_influence_account_root
    expected_account_root = _identity_hash(
        {
            "schema": _HISTORY_INPUT_ACCOUNT_SCHEMA,
            "profile_id": profile_id,
            "affecting_work_id": affecting_work_id,
            "affected_work_id": affected_work_id,
            "member_terminal_count": len(member_terminal_roots),
            "account_residual_terminal_count": len(residual_terminal_roots),
            "committed_version_terminal_count": len(reconstructed_committed_roots),
            "benign_no_write_terminal_count": benign_count,
            "proved_exclusion_terminal_count": exclusion_count,
            "unresolved_required_effect_terminal_count": unresolved_count,
            "invalid_or_unreadable_terminal_count": 0,
            "member_terminal_population_root": _history_input_population_root(
                stage="member",
                terminal_roots=member_terminal_roots,
            ),
            "account_residual_terminal_population_root": _history_input_population_root(
                stage="account_residual",
                terminal_roots=residual_terminal_roots,
            ),
            "contribution_occurrence_roots": occurrence_roots,
            "influence_account_root": influence_account_root,
            "source_account_roots_root": source_account_roots_root,
        }
    )
    if expected_account_root != carried_account_root:
        _fail(
            code,
            f"{history_path}.history_input_account_root",
            "history-input account root does not independently recompute from the frozen listing",
        )


def _verify(product: _ExtractedProduct) -> TimelineOutputVerificationAgreement:
    expected_inventory = (
        (
            product.value_domain,
            product.value_schema,
            product.value_profile,
            "value_map",
            _VALUE_MAP_SCHEMA,
            _VALUE_MAP_PROFILE,
        ),
        (
            product.occurrence_domain,
            product.occurrence_schema,
            product.occurrence_profile,
            "occurrence_mapping",
            _OCCURRENCE_MAPPING_SCHEMA,
            _OCCURRENCE_MAPPING_PROFILE,
        ),
    )
    for domain, schema, profile, expected_domain, expected_schema, expected_profile in expected_inventory:
        if domain != expected_domain or schema != expected_schema or profile != expected_profile:
            _fail(
                TimelineOutputVerificationDisagreementCode.SCHEMA_PROFILE,
                f"root_inventory.{expected_domain}",
                "root inventory domain, schema, or profile is incorrect",
            )
    if product.account_domain != "output_account" or (
        product.account_schema,
        product.account_profile,
        ) not in {
        (_OUTPUT_ACCOUNT_SCHEMA, _OUTPUT_ACCOUNT_PROFILE),
        (
            _ZERO_ONLY_HISTORY_OUTPUT_ACCOUNT_SCHEMA,
            _ZERO_ONLY_HISTORY_OUTPUT_ACCOUNT_PROFILE,
        ),
        (
            _COMPOSITION_HISTORY_OUTPUT_ACCOUNT_SCHEMA,
            _COMPOSITION_HISTORY_OUTPUT_ACCOUNT_PROFILE,
        ),
        (
            _SINGLE_WAVE_COMPOSITION_HISTORY_OUTPUT_ACCOUNT_SCHEMA,
            _SINGLE_WAVE_COMPOSITION_HISTORY_OUTPUT_ACCOUNT_PROFILE,
        ),
        (
            _ZERO_WAVE_INFLUENCE_COMPOSITION_HISTORY_OUTPUT_ACCOUNT_SCHEMA,
            _ZERO_WAVE_INFLUENCE_COMPOSITION_HISTORY_OUTPUT_ACCOUNT_PROFILE,
        ),
        (
            _ZERO_WAVE_INFLUENCE_POPULATION_OUTPUT_ACCOUNT_SCHEMA,
            _ZERO_WAVE_INFLUENCE_POPULATION_OUTPUT_ACCOUNT_PROFILE,
        ),
        (
            _ORDINARY_HISTORY_COMPOSITION_HISTORY_OUTPUT_ACCOUNT_SCHEMA,
            _ORDINARY_HISTORY_COMPOSITION_HISTORY_OUTPUT_ACCOUNT_PROFILE,
        ),
        (
            _SINGLE_WAVE_SIBLING_SOURCE_NEGATIVE_OUTPUT_ACCOUNT_SCHEMA,
            _SINGLE_WAVE_SIBLING_SOURCE_NEGATIVE_OUTPUT_ACCOUNT_PROFILE,
        ),
    }:
        _fail(
            TimelineOutputVerificationDisagreementCode.SCHEMA_PROFILE,
            "root_inventory.output_account",
            "root inventory domain, schema, or profile is incorrect",
        )
    serving = _decode(
        product.serving_value_map_projection,
        path="serving_value_map_projection",
    )
    value_preimage = _decode(product.value_preimage, path="root_inventory.value_map")
    occurrence_preimage = _decode(
        product.occurrence_preimage,
        path="root_inventory.occurrence_mapping",
    )
    account_preimage = _decode(
        product.inventory_account_preimage,
        path="root_inventory.output_account",
    )
    if product.placement_relation_projection != product.occurrence_preimage:
        _fail(
            TimelineOutputVerificationDisagreementCode.FROZEN_SECTION,
            "placement_relation_projection",
            "placement projection is not the occurrence root preimage",
        )
    if product.account_preimage != product.inventory_account_preimage:
        _fail(
            TimelineOutputVerificationDisagreementCode.FROZEN_SECTION,
            "output_account.canonical_preimage",
            "account section and root-inventory preimage differ",
        )
    value_mapping = _mapping(
        value_preimage,
        path="root_inventory.value_map",
        fields=frozenset({"schema", "profile", "timelines"}),
    )
    occurrence_mapping = _mapping(
        occurrence_preimage,
        path="root_inventory.occurrence_mapping",
        fields=frozenset({"schema", "profile", "placements"}),
    )
    account_mapping = _mapping(
        account_preimage,
        path="root_inventory.output_account",
        fields=frozenset(
            {
                "schema",
                "profile",
                "value_map_root",
                "occurrence_mapping_root",
                "declared_population",
                "production_joins",
                "produced_outputs",
                "transformations",
                "writer_coordinate_receipts",
                "reconciliation_receipts",
                "standalone_planning_inputs",
                "standalone_event_terminals",
                "residual_commitments",
                "coverage",
            }
        )
        | (
            frozenset({"contribution_version_index"})
            if type(account_preimage) is dict and "contribution_version_index" in account_preimage
            else frozenset()
        )
        | (
            frozenset({"contribution_zero_output_receipts"})
            if type(account_preimage) is dict and "contribution_zero_output_receipts" in account_preimage
            else frozenset()
        )
        | (
            frozenset({"checked_transition_history_input"})
            if type(account_preimage) is dict and "checked_transition_history_input" in account_preimage
            else frozenset()
        )
        | (
            frozenset({"checked_history_zero_output_receipts"})
            if type(account_preimage) is dict and "checked_history_zero_output_receipts" in account_preimage
            else frozenset()
        )
        | (
            frozenset({"checked_history_input_expectation_root"})
            if type(account_preimage) is dict and "checked_history_input_expectation_root" in account_preimage
            else frozenset()
        )
        | (
            frozenset(
                {
                    "checked_transition_history_composition",
                    "checked_history_composition_expectation_root",
                }
            )
            if type(account_preimage) is dict
            and "checked_transition_history_composition" in account_preimage
            else frozenset()
        )
        | (
            frozenset(
                {
                    "ordinary_history_composition",
                    "ordinary_history_composition_expectation_root",
                }
            )
            if type(account_preimage) is dict
            and "ordinary_history_composition" in account_preimage
            else frozenset()
        ),
    )
    if (
        value_mapping["schema"] != _VALUE_MAP_SCHEMA
        or value_mapping["profile"] != _VALUE_MAP_PROFILE
        or occurrence_mapping["schema"] != _OCCURRENCE_MAPPING_SCHEMA
        or occurrence_mapping["profile"] != _OCCURRENCE_MAPPING_PROFILE
        or account_mapping["schema"] != product.account_schema
        or account_mapping["profile"] != product.account_profile
    ):
        _fail(
            TimelineOutputVerificationDisagreementCode.SCHEMA_PROFILE,
            "root_inventory",
            "root preimage schema/profile identity is incorrect",
        )
    if (product.account_schema, product.account_profile) not in {
        (_OUTPUT_ACCOUNT_SCHEMA, _OUTPUT_ACCOUNT_PROFILE),
        (
            _ZERO_ONLY_HISTORY_OUTPUT_ACCOUNT_SCHEMA,
            _ZERO_ONLY_HISTORY_OUTPUT_ACCOUNT_PROFILE,
        ),
        (
            _COMPOSITION_HISTORY_OUTPUT_ACCOUNT_SCHEMA,
            _COMPOSITION_HISTORY_OUTPUT_ACCOUNT_PROFILE,
        ),
        (
            _SINGLE_WAVE_COMPOSITION_HISTORY_OUTPUT_ACCOUNT_SCHEMA,
            _SINGLE_WAVE_COMPOSITION_HISTORY_OUTPUT_ACCOUNT_PROFILE,
        ),
        (
            _ZERO_WAVE_INFLUENCE_COMPOSITION_HISTORY_OUTPUT_ACCOUNT_SCHEMA,
            _ZERO_WAVE_INFLUENCE_COMPOSITION_HISTORY_OUTPUT_ACCOUNT_PROFILE,
        ),
        (
            _ZERO_WAVE_INFLUENCE_POPULATION_OUTPUT_ACCOUNT_SCHEMA,
            _ZERO_WAVE_INFLUENCE_POPULATION_OUTPUT_ACCOUNT_PROFILE,
        ),
        (
            _ORDINARY_HISTORY_COMPOSITION_HISTORY_OUTPUT_ACCOUNT_SCHEMA,
            _ORDINARY_HISTORY_COMPOSITION_HISTORY_OUTPUT_ACCOUNT_PROFILE,
        ),
        (
            _SINGLE_WAVE_SIBLING_SOURCE_NEGATIVE_OUTPUT_ACCOUNT_SCHEMA,
            _SINGLE_WAVE_SIBLING_SOURCE_NEGATIVE_OUTPUT_ACCOUNT_PROFILE,
        ),
    }:
        _fail(
            TimelineOutputVerificationDisagreementCode.SCHEMA_PROFILE,
            "root_inventory.output_account",
            "output account schema/profile is unsupported",
        )
    expected_value_root = _decoded_preimage_root(product.value_preimage)
    expected_occurrence_root = _decoded_preimage_root(product.occurrence_preimage)
    if product.value_root != expected_value_root:
        _fail(
            TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH,
            "root_inventory.value_map.baseline_root",
            "value-map root does not independently recompute",
        )
    if product.occurrence_root != expected_occurrence_root:
        _fail(
            TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH,
            "root_inventory.occurrence_mapping.baseline_root",
            "occurrence-mapping root does not independently recompute",
        )
    if (
        account_mapping["value_map_root"] != expected_value_root
        or account_mapping["occurrence_mapping_root"] != expected_occurrence_root
    ):
        _fail(
            TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH,
            "root_inventory.output_account",
            "output account does not commit the preceding two roots",
        )
    section_bytes = (
        ("declared_population", product.declared_population),
        ("production_joins", product.production_joins),
        ("produced_outputs", product.produced_outputs),
        ("transformations", product.transformations),
        ("writer_coordinate_receipts", product.writer_coordinate_receipts),
        ("reconciliation_receipts", product.reconciliation_receipts),
        ("standalone_planning_inputs", product.standalone_planning_inputs),
        ("standalone_event_terminals", product.standalone_event_terminals),
        ("residual_commitments", product.residual_commitments),
        ("coverage", product.coverage),
    )
    decoded_sections: dict[str, Primitive] = {}
    for name, preimage in section_bytes:
        # The decoded account already holds each section as an exact
        # primitive; equal bytes make the section its canonical encoding.
        if type(preimage) is not bytes:
            _fail(
                TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES,
                f"output_account.{name}",
                "canonical preimage must be exact bytes",
            )
        section = account_mapping[name]
        if preimage != _canonical_bytes(section):
            _fail(
                TimelineOutputVerificationDisagreementCode.FROZEN_SECTION,
                f"output_account.{name}",
                "frozen section differs from the account preimage",
            )
        decoded_sections[name] = section
    placements, _placement_values = _serving_and_placements(
        serving,
        value_preimage,
        occurrence_preimage,
    )
    declared = _declared_population(decoded_sections["declared_population"])
    producers = declared.producers
    partition_counts = declared.partition_counts
    produced, terminal_values = _produced_outputs(
        decoded_sections["produced_outputs"],
        producers=producers,
    )
    _contribution_version_index_relations(
        account_mapping,
        producers=producers,
        produced=produced,
        placements=placements,
        produced_outputs=decoded_sections["produced_outputs"],
    )
    if product.account_schema == _ORDINARY_HISTORY_COMPOSITION_HISTORY_OUTPUT_ACCOUNT_SCHEMA:
        _ordinary_history_composition_relations(
            account_mapping,
            expected_projection=product.ordinary_history_composition_expectation,
            producers=producers,
            produced_outputs=decoded_sections["produced_outputs"],
        )
    elif product.account_schema in {
        _COMPOSITION_HISTORY_OUTPUT_ACCOUNT_SCHEMA,
        _SINGLE_WAVE_COMPOSITION_HISTORY_OUTPUT_ACCOUNT_SCHEMA,
        _ZERO_WAVE_INFLUENCE_COMPOSITION_HISTORY_OUTPUT_ACCOUNT_SCHEMA,
        _ZERO_WAVE_INFLUENCE_POPULATION_OUTPUT_ACCOUNT_SCHEMA,
        _SINGLE_WAVE_SIBLING_SOURCE_NEGATIVE_OUTPUT_ACCOUNT_SCHEMA,
    }:
        _composition_history_relations(
            account_mapping,
            producers=producers,
            produced_outputs=decoded_sections["produced_outputs"],
            expected_projection=product.checked_history_composition_expectation,
        )
    else:
        if product.checked_history_composition_expectation is not None:
            _fail(
                TimelineOutputVerificationDisagreementCode.SCHEMA_PROFILE,
                "account.checked_history_composition_expectation",
                "non-composition profile cannot retain a composition projection",
            )
        _contribution_zero_output_receipt_relations(
            account_mapping,
            producers=producers,
            produced_outputs=decoded_sections["produced_outputs"],
            checked_history_input_expectation=(
                product.checked_history_input_expectation
            ),
        )
    production_join_verification = _production_joins(
        decoded_sections["production_joins"],
        producers=producers,
        produced=produced,
    )
    producer_terminal_count = production_join_verification.producer_terminal_count
    zero_terminal_count = production_join_verification.zero_output_producer_terminal_count
    planning_inputs = _validate_standalone_planning_inputs(
        decoded_sections["standalone_planning_inputs"],
        producers=producers,
    )
    transformations, writer_receipts = _transformations_and_receipts(
        decoded_sections["transformations"],
        decoded_sections["writer_coordinate_receipts"],
        placements=placements,
        producers=producers,
        planning_inputs=planning_inputs,
        declared_population_root=declared.population_root,
        produced=produced,
        enrichments=production_join_verification.enrichments,
    )
    _terminal_dispositions(
        terminal_values,
        produced=produced,
        placements=placements,
        transformations=transformations,
    )
    reconciliation_count = _reconciliation(
        decoded_sections["reconciliation_receipts"],
        placements=placements,
        produced=produced,
    )
    standalone_count, residual_count = _standalone_and_residuals(
        decoded_sections["standalone_event_terminals"],
        decoded_sections["residual_commitments"],
        writer_receipts=writer_receipts,
        planning_inputs=planning_inputs,
        produced=produced,
    )
    _coverage(
        decoded_sections["coverage"],
        partition_counts=partition_counts,
        producer_terminal_count=producer_terminal_count,
        zero_terminal_count=zero_terminal_count,
        produced_count=len(produced),
        placement_count=len(placements),
        output_terminal_count=len(terminal_values),
        transformation_count=len(transformations),
        writer_receipt_count=len(writer_receipts),
        reconciliation_count=reconciliation_count,
        standalone_count=standalone_count,
        residual_count=residual_count,
    )
    expected_account_root = _decoded_preimage_root(
        product.inventory_account_preimage
    )
    if product.account_root != expected_account_root:
        _fail(
            TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH,
            "root_inventory.output_account.baseline_root",
            "output-account root does not independently recompute",
        )
    return TimelineOutputVerificationAgreement(
        verifier_id=TIMELINE_FROZEN_OUTPUT_VERIFIER_ID,
        boundary=TIMELINE_FROZEN_OUTPUT_VERIFIER_BOUNDARY,
        value_map_root=expected_value_root,
        occurrence_mapping_root=expected_occurrence_root,
        output_account_root=expected_account_root,
        declared_partition_counts=partition_counts,
        producer_terminal_count=producer_terminal_count,
        zero_output_producer_terminal_count=zero_terminal_count,
        produced_occurrence_count=len(produced),
        final_placement_count=len(placements),
        transformation_count=len(transformations),
        residual_finding_count=residual_count,
    )


def bind_ordinary_history_composition_to_frozen_output(
    *,
    composition_expectation: bytes,
    expected_composition_root: str,
    expected_original_custody_root: str,
    product: TimelineFrozenOutputProductPrimitiveSource,
    output_verification: TimelineOutputVerificationAgreement,
) -> (
    TimelineOrdinaryHistoryOutputBindingAgreement
    | TimelineOrdinaryHistoryOutputBindingDisagreement
):
    """Bind one verified ordinary composition to the finished product."""

    def disagree(
        path: str,
        detail: str,
        code: TimelineOrdinaryHistoryOutputBindingDisagreementCode = (
            TimelineOrdinaryHistoryOutputBindingDisagreementCode.INPUT_OUTPUT_MISMATCH
        ),
    ) -> TimelineOrdinaryHistoryOutputBindingDisagreement:
        return TimelineOrdinaryHistoryOutputBindingDisagreement(
            code=code,
            path=path,
            detail=detail,
        )

    if type(composition_expectation) is not bytes:
        raise TypeError('ordinary composition binding requires exact bytes')
    if type(expected_composition_root) is not str:
        raise TypeError('ordinary composition binding requires exact composition root')
    _require_binding_root(expected_composition_root, 'expected_composition_root')
    if type(expected_original_custody_root) is not str:
        raise TypeError('ordinary composition binding requires exact original custody root')
    _require_binding_root(expected_original_custody_root, 'expected_original_custody_root')
    if type(output_verification) is not TimelineOutputVerificationAgreement:
        raise TypeError('ordinary composition binding requires exact verification agreement')
    try:
        extracted = _extract_product(product)
    except _VerificationFailure as failure:
        return disagree(failure.path, failure.detail)
    if output_verification.output_account_root != extracted.account_root:
        return disagree(
            'output_verification.output_account_root',
            'product-only verification agreement does not join the proposed product',
            TimelineOrdinaryHistoryOutputBindingDisagreementCode.OUTPUT_VERIFICATION_JOIN,
        )
    if extracted.account_schema != _ORDINARY_HISTORY_COMPOSITION_HISTORY_OUTPUT_ACCOUNT_SCHEMA:
        return disagree(
            'root_inventory.output_account',
            'ordinary composition binding requires the ordinary-history profile',
        )
    try:
        expected_projection = _decode(composition_expectation, path='composition_expectation')
    except _VerificationFailure as failure:
        return disagree(failure.path, failure.detail)
    if not _is_exact_mapping(expected_projection):
        return disagree(
            'composition_expectation',
            'ordinary composition expectation must decode to an exact object',
        )
    if expected_projection.get('composition_root') != expected_composition_root:
        return disagree(
            'composition_root',
            'ordinary composition root differs from compiler input',
        )
    carried_custody = expected_projection.get('original_custody')
    if (
        not _is_exact_mapping(carried_custody)
        or carried_custody.get('custody_root') != expected_original_custody_root
    ):
        return disagree(
            'original_custody',
            'ordinary composition original custody differs from the compiler-retained custody root',
        )
    retained = extracted.ordinary_history_composition_expectation
    if type(retained) is not bytes or retained != composition_expectation:
        return disagree(
            'output_account.ordinary_history_composition_expectation',
            'finished product does not retain exact ordinary composition bytes',
        )
    return TimelineOrdinaryHistoryOutputBindingAgreement(
        expected_history_composition_root=expected_composition_root,
        output_account_root=extracted.account_root,
    )


def bind_checked_history_input_to_frozen_output(
    *,
    expectation: TimelineCheckedHistoryInputOutputExpectation | None,
    composition_expectation: bytes | None = None,
    expected_composition_root: str | None = None,
    product: TimelineFrozenOutputProductPrimitiveSource,
    output_verification: TimelineOutputVerificationAgreement,
) -> TimelineCheckedHistoryOutputBindingResult:
    """Bind CORE-1 facts to the finished product after product-only checking.

    ``expectation`` must be retained from the exact input account before the
    workspace starts. ``None`` is the explicit no-input case. The product's
    own expected-history bytes are intentionally not used as input evidence;
    they only help the standalone verifier check internal consistency.
    """

    def disagree(
        path: str,
        detail: str,
        code: TimelineCheckedHistoryOutputBindingDisagreementCode = (
            TimelineCheckedHistoryOutputBindingDisagreementCode.INPUT_OUTPUT_MISMATCH
        ),
    ) -> TimelineCheckedHistoryOutputBindingDisagreement:
        return TimelineCheckedHistoryOutputBindingDisagreement(
            code=code,
            path=path,
            detail=detail,
        )

    if expectation is not None and type(expectation) is not TimelineCheckedHistoryInputOutputExpectation:
        raise TypeError("history binding requires the exact compiler expectation or None")
    if composition_expectation is not None and type(composition_expectation) is not bytes:
        raise TypeError("composition binding requires exact retained canonical bytes or None")
    if expected_composition_root is not None:
        _require_binding_root(
            expected_composition_root,
            "expected checked-history composition root",
        )
    if (composition_expectation is None) != (expected_composition_root is None):
        raise ValueError("composition binding requires both retained bytes and root")
    if expectation is not None and composition_expectation is not None:
        raise ValueError("output binding cannot combine single-wave and composition inputs")
    if type(output_verification) is not TimelineOutputVerificationAgreement:
        raise TypeError("history binding requires the exact product verification agreement")
    try:
        extracted = _extract_product(product)
        account_primitive = _decode(
            extracted.account_preimage,
            path="output_account.canonical_preimage",
        )
    except _VerificationFailure as failure:
        return disagree(failure.path, failure.detail)
    if output_verification.output_account_root != extracted.account_root:
        return disagree(
            "output_verification.output_account_root",
            "product-only verification agreement does not join the proposed product",
            TimelineCheckedHistoryOutputBindingDisagreementCode.OUTPUT_VERIFICATION_JOIN,
        )
    if not _is_exact_mapping(account_primitive):
        return disagree(
            "output_account.canonical_preimage",
            "finished output account must be an exact object",
        )
    account = account_primitive
    if composition_expectation is not None:
        if expected_composition_root is None:
            raise RuntimeError("validated composition binding lost its expected root")
        try:
            expected_projection = _decode(
                composition_expectation,
                path="expected.checked_history_composition",
            )
        except _VerificationFailure as failure:
            return disagree(failure.path, failure.detail)
        if not _is_exact_mapping(expected_projection):
            return disagree(
                "expected.checked_history_composition",
                "retained composition projection must be an exact object",
            )
        expected_wave_rows = expected_projection.get("waves")
        if type(expected_wave_rows) is not list:
            return disagree(
                "expected.checked_history_composition.waves",
                "retained composition projection requires an exact wave list",
            )
        if not expected_wave_rows:
            if "sibling_source_negative" in expected_projection:
                return disagree(
                    "expected.checked_history_composition.sibling_source_negative",
                    "zero-wave composition refuses a sibling source-negative beside empty waves",
                )
            try:
                (
                    expected_account_schema,
                    expected_account_profile,
                ) = _zero_wave_composition_output_profile(expected_projection)
            except _CompositionProjectionDisagreement as exc:
                return disagree(exc.path, exc.detail)
        elif len(expected_wave_rows) == 1:
            sibling_value = expected_projection.get("sibling_source_negative")
            if sibling_value is None:
                expected_account_schema = (
                    _SINGLE_WAVE_COMPOSITION_HISTORY_OUTPUT_ACCOUNT_SCHEMA
                )
                expected_account_profile = (
                    _SINGLE_WAVE_COMPOSITION_HISTORY_OUTPUT_ACCOUNT_PROFILE
                )
            else:
                sibling_path = (
                    "expected.checked_history_composition.sibling_source_negative"
                )
                if not _is_exact_mapping(sibling_value):
                    return disagree(
                        sibling_path,
                        "single-wave sibling source-negative must be an exact object",
                    )
                if frozenset(sibling_value) != _SINGLE_WAVE_SIBLING_SOURCE_NEGATIVE_FIELDS:
                    return disagree(
                        sibling_path,
                        "sibling source-negative mapping fields do not match the closed schema",
                    )
                if (
                    sibling_value.get("schema")
                    != _SINGLE_WAVE_SIBLING_SOURCE_NEGATIVE_SCHEMA
                ):
                    return disagree(
                        f"{sibling_path}.schema",
                        "single-wave sibling source-negative schema is unsupported",
                    )
                source_work_id = sibling_value.get("source_work_id")
                source_slot_order = sibling_value.get("source_slot_order")
                if type(source_work_id) is not str or not source_work_id:
                    return disagree(
                        f"{sibling_path}.source_work_id",
                        "single-wave sibling source-negative requires its source work",
                    )
                if type(source_slot_order) is not int or source_slot_order < 0:
                    return disagree(
                        f"{sibling_path}.source_slot_order",
                        "single-wave sibling source-negative requires its source slot order",
                    )
                nested_influence = sibling_value.get("retained_unresolved_influence")
                nested_path = f"{sibling_path}.retained_unresolved_influence"
                if not _is_exact_mapping(nested_influence):
                    return disagree(
                        nested_path,
                        "sibling source-negative requires retained unresolved influence",
                    )
                if frozenset(nested_influence) != _ZERO_WAVE_RETAINED_INFLUENCE_FIELDS:
                    return disagree(
                        nested_path,
                        "retained unresolved influence mapping fields do not match the closed schema",
                    )
                if nested_influence.get("schema") != _ZERO_WAVE_RETAINED_INFLUENCE_SCHEMA:
                    return disagree(
                        f"{nested_path}.schema",
                        "sibling retained-influence schema is unsupported",
                    )
                if nested_influence.get("source_account_roots_root") is not None:
                    return disagree(
                        f"{nested_path}.source_account_roots_root",
                        "sibling source-negative refuses checked-stage source account roots",
                    )
                if type(nested_influence.get("source_compilation_provenance_root")) is not str:
                    return disagree(
                        f"{nested_path}.source_compilation_provenance_root",
                        "sibling source-negative requires compilation provenance custody",
                    )
                if nested_influence.get("affecting_work_id") != source_work_id:
                    return disagree(
                        f"{nested_path}.affecting_work_id",
                        "sibling source-negative affecting work differs from its source slot",
                    )
                influence_count = nested_influence.get("influence_count")
                unresolved_terminals = nested_influence.get("unresolved_terminals")
                if (
                    type(influence_count) is not int
                    or influence_count < 1
                    or type(unresolved_terminals) is not list
                    or len(unresolved_terminals) != influence_count
                ):
                    return disagree(
                        f"{nested_path}.influence_count",
                        "sibling source-negative requires positive retained unresolved influence",
                    )
                expected_account_schema = (
                    _SINGLE_WAVE_SIBLING_SOURCE_NEGATIVE_OUTPUT_ACCOUNT_SCHEMA
                )
                expected_account_profile = (
                    _SINGLE_WAVE_SIBLING_SOURCE_NEGATIVE_OUTPUT_ACCOUNT_PROFILE
                )
        else:
            if "sibling_source_negative" in expected_projection:
                return disagree(
                    "expected.checked_history_composition.sibling_source_negative",
                    "multi-wave composition refuses a sibling source-negative profile",
                )
            expected_account_schema = _COMPOSITION_HISTORY_OUTPUT_ACCOUNT_SCHEMA
            expected_account_profile = _COMPOSITION_HISTORY_OUTPUT_ACCOUNT_PROFILE
        if (
            extracted.account_schema != expected_account_schema
            or extracted.account_profile != expected_account_profile
        ):
            return disagree(
                "root_inventory.output_account",
                "finished output account profile does not represent the checked composition cardinality",
            )
        retained_bytes = product.output_account.checked_history_composition_expectation
        if type(retained_bytes) is not bytes or retained_bytes != composition_expectation:
            return disagree(
                "output_account.checked_history_composition_expectation",
                "finished product does not retain the exact prewrite composition bytes",
            )
        if not _same_primitive(account.get("checked_transition_history_composition"), expected_projection):
            return disagree(
                "output_account.checked_transition_history_composition",
                "finished composition differs from the independently retained prewrite input",
            )
        if account.get("checked_history_composition_expectation_root") != _identity_hash(
            expected_projection
        ):
            return disagree(
                "output_account.checked_history_composition_expectation_root",
                "finished composition root does not bind the retained prewrite input",
            )
        if expected_projection.get("composition_root") != expected_composition_root:
            return disagree(
                "expected.checked_history_composition.composition_root",
                "retained composition root differs from the compiler's typed input",
            )
        if any(
            field_name in account
            for field_name in (
                "checked_transition_history_input",
                "checked_history_zero_output_receipts",
                "checked_history_input_expectation_root",
                "contribution_zero_output_receipts",
            )
        ):
            return disagree(
                "output_account",
                "composition profile cannot flatten wave accounts into a single history section",
            )
        return TimelineCheckedHistoryOutputBindingAgreement(
            expected_history_input_account_root=None,
            output_account_root=extracted.account_root,
            expected_history_composition_root=expected_composition_root,
        )
    if expected_composition_root is not None:
        raise RuntimeError("composition binding root is present without retained bytes")
    if expectation is None:
        if (
            extracted.account_schema != _OUTPUT_ACCOUNT_SCHEMA
            or extracted.account_profile != _OUTPUT_ACCOUNT_PROFILE
        ):
            return disagree(
                "root_inventory.output_account",
                "absent checked-history input requires the historical v7 output profile",
            )
        for field_name in (
            "checked_transition_history_input",
            "checked_history_zero_output_receipts",
            "checked_history_input_expectation_root",
            "contribution_zero_output_receipts",
            "checked_transition_history_composition",
            "checked_history_composition_expectation_root",
        ):
            if field_name in account:
                return disagree(
                    f"output_account.{field_name}",
                    "absent checked-history input cannot have a history projection",
                )
        return TimelineCheckedHistoryOutputBindingAgreement(
            expected_history_input_account_root=None,
            output_account_root=extracted.account_root,
        )

    zero_only = expectation.committed_version_terminal_count == 0
    expected_account_schema = (
        _ZERO_ONLY_HISTORY_OUTPUT_ACCOUNT_SCHEMA if zero_only else _OUTPUT_ACCOUNT_SCHEMA
    )
    expected_account_profile = (
        _ZERO_ONLY_HISTORY_OUTPUT_ACCOUNT_PROFILE if zero_only else _OUTPUT_ACCOUNT_PROFILE
    )
    if (
        extracted.account_schema != expected_account_schema
        or extracted.account_profile != expected_account_profile
    ):
        return disagree(
            "root_inventory.output_account",
            "finished output account profile does not represent the checked input state",
        )
    if "checked_transition_history_input" not in account:
        return disagree(
            "output_account.checked_transition_history_input",
            "CORE-1 checked history input was omitted from the finished product",
        )
    history_value = account["checked_transition_history_input"]
    if not _is_exact_mapping(history_value):
        return disagree(
            "output_account.checked_transition_history_input",
            "finished history projection must be an exact object",
        )
    history = history_value
    expected_history_schema = (
        _CHECKED_TRANSITION_HISTORY_INPUT_ZERO_ONLY_FROZEN_SCHEMA
        if zero_only
        else _CHECKED_TRANSITION_HISTORY_INPUT_FROZEN_SCHEMA
    )
    expected_source_roots: dict[str, Primitive] = {
        "checked_input_account_root": expectation.checked_input_account_root,
        "checked_closure_root": expectation.checked_closure_root,
        "checked_plan_account_root": expectation.checked_plan_account_root,
        "plan_value_root": expectation.plan_value_root,
        "checked_transition_root": expectation.checked_transition_root,
        "checked_disposition_root": expectation.checked_disposition_root,
    }
    expected_fields: dict[str, Primitive] = {
        "schema": expected_history_schema,
        "history_input_account_root": expectation.history_input_account_root,
        "profile_id": expectation.profile_id,
        "affecting_work_id": expectation.affecting_work_id,
        "affected_work_id": expectation.affected_work_id,
        "source_account_roots": expected_source_roots,
        "influence_account_root": expectation.influence_account_root,
        "member_terminal_roots": list(expectation.member_terminal_roots),
        "account_residual_terminal_roots": list(
            expectation.account_residual_terminal_roots
        ),
        "contribution_occurrence_roots": list(
            expectation.contribution_occurrence_roots
        ),
    }
    for field_name, expected_value in expected_fields.items():
        if field_name not in history or not _same_primitive(history[field_name], expected_value):
            return disagree(
                f"output_account.checked_transition_history_input.{field_name}",
                "finished history projection differs from the CORE-1 checked input",
            )
    population_fields = (
        "committed_terminals",
        "benign_terminals",
        "exclusion_terminals",
        "zero_output_terminals",
    )
    for field_name in population_fields:
        if field_name not in history:
            return disagree(
                f"output_account.checked_transition_history_input.{field_name}",
                "finished history population is missing",
            )
    committed_terminals = history["committed_terminals"]
    benign_terminals = history["benign_terminals"]
    exclusion_terminals = history["exclusion_terminals"]
    zero_output_terminals = history["zero_output_terminals"]
    if (
        type(committed_terminals) is not list
        or type(benign_terminals) is not list
        or type(exclusion_terminals) is not list
        or type(zero_output_terminals) is not list
    ):
        return disagree(
            "output_account.checked_transition_history_input",
            "finished history populations must be exact lists",
        )
    if (
        len(committed_terminals) != expectation.committed_version_terminal_count
        or len(benign_terminals) != expectation.benign_no_write_terminal_count
        or len(exclusion_terminals) != expectation.proved_exclusion_terminal_count
        or len(zero_output_terminals)
        != (
            expectation.benign_no_write_terminal_count
            + expectation.proved_exclusion_terminal_count
            + expectation.unresolved_required_effect_terminal_count
        )
        or expectation.invalid_or_unreadable_terminal_count != 0
    ):
        return disagree(
            "output_account.checked_transition_history_input",
            "finished history population cardinalities differ from CORE-1 input",
        )
    receipt_key = (
        "checked_history_zero_output_receipts"
        if zero_only
        else "contribution_zero_output_receipts"
    )
    if receipt_key not in account:
        return disagree(
            f"output_account.{receipt_key}",
            "finished product lacks its checked-history zero-output relation",
        )
    relation_value = account[receipt_key]
    if not _is_exact_mapping(relation_value):
        return disagree(
            f"output_account.{receipt_key}",
            "finished checked-history zero-output relation must be an exact object",
        )
    relation = relation_value
    if "influence_count" not in relation or not _same_primitive(relation["influence_count"], expectation.influence_count):
        return disagree(
            f"output_account.{receipt_key}.influence_count",
            "finished influence count differs from CORE-1 input",
        )
    return TimelineCheckedHistoryOutputBindingAgreement(
        expected_history_input_account_root=expectation.history_input_account_root,
        output_account_root=extracted.account_root,
    )


def bind_genesis_initial_history_to_frozen_output(
    *,
    genesis_input: "GenesisInitialHistory",  # pep649-forward-ref: runtime import cycle with timeline_results
    base_seed_account: "TimelineBaseSeedAccount",  # pep649-forward-ref: runtime import cycle with timeline_results
    product: TimelineFrozenOutputProductPrimitiveSource,
    output_verification: TimelineOutputVerificationAgreement,
) -> (
    TimelineGenesisHistoryOutputBindingAgreement
    | TimelineCheckedHistoryOutputBindingDisagreement
):
    """Bind one checked genesis input and its actual base seed to the output."""

    from lawvm.core.timeline_results import (
        GenesisInitialHistory,
        TimelineBaseSeedAccount,
    )

    if type(genesis_input) is not GenesisInitialHistory:
        raise TypeError("genesis output binder requires its exact input carrier")
    if type(base_seed_account) is not TimelineBaseSeedAccount:
        raise TypeError("genesis output binder requires the actual base-seed account")
    checked = bind_checked_history_input_to_frozen_output(
        expectation=None,
        composition_expectation=None,
        expected_composition_root=None,
        product=product,
        output_verification=output_verification,
    )
    if type(checked) is TimelineCheckedHistoryOutputBindingDisagreement:
        return checked
    if type(checked) is not TimelineCheckedHistoryOutputBindingAgreement:
        raise TypeError("empty-route binder returned an unknown carrier")
    if base_seed_account.base_statute_id != genesis_input.base_statute_id:
        return TimelineCheckedHistoryOutputBindingDisagreement(
            code=TimelineCheckedHistoryOutputBindingDisagreementCode.INPUT_OUTPUT_MISMATCH,
            path="base_seed_account.base_statute_id",
            detail="base seed names a different statute than the genesis input",
        )
    if base_seed_account.effective_seed_date != genesis_input.wave_instant:
        return TimelineCheckedHistoryOutputBindingDisagreement(
            code=TimelineCheckedHistoryOutputBindingDisagreementCode.INPUT_OUTPUT_MISMATCH,
            path="base_seed_account.effective_seed_date",
            detail="base seed date differs from the genesis wave instant",
        )
    if not base_seed_account.complete:
        return TimelineCheckedHistoryOutputBindingDisagreement(
            code=TimelineCheckedHistoryOutputBindingDisagreementCode.INPUT_OUTPUT_MISMATCH,
            path="base_seed_account.seed_status",
            detail="genesis initial history requires one complete base seed",
        )
    if (
        base_seed_account.seeded_address_root
        != genesis_input.base_seed_address_root
        or base_seed_account.seeded_address_count
        != genesis_input.base_seed_address_count
        or base_seed_account.seeded_occurrence_roots
        != genesis_input.base_seed_occurrence_roots
    ):
        return TimelineCheckedHistoryOutputBindingDisagreement(
            code=TimelineCheckedHistoryOutputBindingDisagreementCode.INPUT_OUTPUT_MISMATCH,
            path="base_seed_account.seeded_population",
            detail="base seed population differs from the checked genesis crosswalk",
        )
    return TimelineGenesisHistoryOutputBindingAgreement(
        expected_genesis_input_root=genesis_input.history_input_root,
        base_seed_account_root=base_seed_account.account_root,
        output_account_root=checked.output_account_root,
    )


def verify_timeline_frozen_output(
    product: TimelineFrozenOutputProductPrimitiveSource,
) -> TimelineOutputVerificationResult:
    """Independently verify one frozen product without producer callbacks.

    The single-argument boundary deliberately exposes no private callback,
    codec, or hash override.  Extraction reads each canonical-byte field and
    scalar inventory identity once, then discards all carrier references.  The
    only caught failure is the verifier's own named disagreement signal;
    unexpected implementation errors remain loud.
    """

    try:
        extracted = _extract_product(product)
        return _verify(extracted)
    except _VerificationFailure as failure:
        return TimelineOutputVerificationDisagreement(
            code=failure.code,
            path=failure.path,
            detail=failure.detail,
        )
