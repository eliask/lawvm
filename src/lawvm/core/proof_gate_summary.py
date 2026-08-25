"""Shared proof-gate summary contract.

The summary is accounting over already-visible proof surfaces. It does not
authorize replay and it does not prove that a frontier has been closed.
"""

from collections import Counter
from lawvm.substrate.canonical_json import JsonValue
from collections.abc import Sequence, Iterable
from dataclasses import dataclass, field
from collections.abc import Mapping

from lawvm.contracts import WireValue
from lawvm.core.frozen_values import FrozenDict, freeze_mapping
from lawvm.core.projection_rows import require_mapping_rows, require_string_tuple
from lawvm.core.temporal_resolution import (
    TEMPORAL_FUTURE_EFFECTIVE_DATE,
    TEMPORAL_UNKNOWN_EFFECTIVE_DATE,
    TEMPORAL_UNRESOLVED_CONTINGENT,
)

_UNRESOLVED_TEMPORAL_STATUSES = frozenset(
    {
        TEMPORAL_FUTURE_EFFECTIVE_DATE,
        TEMPORAL_UNKNOWN_EFFECTIVE_DATE,
        TEMPORAL_UNRESOLVED_CONTINGENT,
    }
)
_BLOCKED_RECOVERY_AUTHORIZATION_STATUSES = frozenset(
    {
        "strict_recovery_blocked",
    }
)
PROOF_GATE_SUMMARY_COUNT_MAPPING_RULE_ID = "proof_gate_summary.count_mapping"
PROOF_GATE_SUMMARY_STRING_TUPLE_RULE_ID = "proof_gate_summary.string_tuple"


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ProofGateSummary:
    """Aggregate open proof/frontier signals without promoting them."""

    schema: str
    scope: str
    closed: bool
    open_gate_signal_count: int
    ownership_failed_gate_count: int
    ownership_failed_gate_counts: Mapping[str, int] = field(default_factory=FrozenDict)
    unowned_counts: Mapping[str, int] = field(default_factory=FrozenDict)
    frontier_work_item_count: int = 0
    manual_claim_frontier_count: int = 0
    coverage_frontier_count: int = 0
    other_frontier_count: int = 0
    frontier_owner_phase_counts: Mapping[str, int] = field(default_factory=FrozenDict)
    frontier_status_counts: Mapping[str, int] = field(default_factory=FrozenDict)
    required_claim_kind_counts: Mapping[str, int] = field(default_factory=FrozenDict)
    manual_frontier_required_claim_kind_counts: Mapping[str, int] = field(
        default_factory=FrozenDict
    )
    manual_frontier_status_counts: Mapping[str, int] = field(default_factory=FrozenDict)
    coverage_frontier_required_claim_kind_counts: Mapping[str, int] = field(
        default_factory=FrozenDict
    )
    coverage_frontier_status_counts: Mapping[str, int] = field(default_factory=FrozenDict)
    other_frontier_required_claim_kind_counts: Mapping[str, int] = field(
        default_factory=FrozenDict
    )
    other_frontier_status_counts: Mapping[str, int] = field(default_factory=FrozenDict)
    frontier_claim_closure_status_counts: Mapping[str, int] = field(default_factory=FrozenDict)
    frontier_claim_closure_phase_gate_required_count: int = 0
    frontier_claim_closure_phase_gate_authorized_count: int = 0
    frontier_claim_closure_effect_execution_authorization_count: int = 0
    incomplete_candidate_set_count: int = 0
    candidate_set_completeness_counts: Mapping[str, int] = field(default_factory=FrozenDict)
    source_completeness_counts: Mapping[str, int] = field(default_factory=FrozenDict)
    source_completeness_missing_count: int = 0
    source_unit_coverage_status_counts: Mapping[str, int] = field(default_factory=FrozenDict)
    source_unit_unresolved_count: int = 0
    potential_operation_classification_counts: Mapping[str, int] = field(
        default_factory=FrozenDict
    )
    potential_operation_unresolved_count: int = 0
    regex_recognition_coverage_status_counts: Mapping[str, int] = field(
        default_factory=FrozenDict
    )
    regex_recognition_unclassified_gap_count: int = 0
    temporal_resolution_status_counts: Mapping[str, int] = field(default_factory=FrozenDict)
    temporal_resolution_unresolved_count: int = 0
    source_pathology_authorization_status_counts: Mapping[str, int] = field(
        default_factory=FrozenDict
    )
    source_pathology_authorization_blocked_count: int = 0
    failed_operation_authorization_status_counts: Mapping[str, int] = field(
        default_factory=FrozenDict
    )
    failed_operation_authorization_blocked_count: int = 0
    candidate_set_authorization_status_counts: Mapping[str, int] = field(
        default_factory=FrozenDict
    )
    candidate_set_authorization_blocked_count: int = 0
    recovery_authorization_status_counts: Mapping[str, int] = field(default_factory=FrozenDict)
    recovery_authorization_blocked_count: int = 0
    safe_default: str = "treat_open_proof_gates_as_non_executable_frontier_accounting"
    does_not_claim: tuple[str, ...] = (
        "proof_closure",
        "source_unit_enumeration_closure",
        "source_chain_completeness",
        "operation_cue_exhaustiveness",
        "source_unit_unresolved_closure",
        "potential_operation_unresolved_closure",
        "regex_recognition_gap_closure",
        "temporal_resolution_closure",
        "source_pathology_authorization_closure",
        "failed_operation_authorization_closure",
        "candidate_set_authorization_closure",
        "recovery_authorization_closure",
        "frontier_claim_closure",
        "replay_authorization",
    )

    def __post_init__(self) -> None:
        object.__setattr__(self, "schema", _required_string("schema", self.schema))
        object.__setattr__(self, "scope", _required_string("scope", self.scope))
        if not isinstance(self.closed, bool):
            raise ValueError("ProofGateSummary.closed must be boolean")
        for field_name, value in (
            ("open_gate_signal_count", self.open_gate_signal_count),
            ("ownership_failed_gate_count", self.ownership_failed_gate_count),
            ("frontier_work_item_count", self.frontier_work_item_count),
            ("manual_claim_frontier_count", self.manual_claim_frontier_count),
            ("coverage_frontier_count", self.coverage_frontier_count),
            ("other_frontier_count", self.other_frontier_count),
            (
                "frontier_claim_closure_phase_gate_required_count",
                self.frontier_claim_closure_phase_gate_required_count,
            ),
            (
                "frontier_claim_closure_phase_gate_authorized_count",
                self.frontier_claim_closure_phase_gate_authorized_count,
            ),
            (
                "frontier_claim_closure_effect_execution_authorization_count",
                self.frontier_claim_closure_effect_execution_authorization_count,
            ),
            ("incomplete_candidate_set_count", self.incomplete_candidate_set_count),
            ("source_completeness_missing_count", self.source_completeness_missing_count),
            ("source_unit_unresolved_count", self.source_unit_unresolved_count),
            (
                "potential_operation_unresolved_count",
                self.potential_operation_unresolved_count,
            ),
            (
                "regex_recognition_unclassified_gap_count",
                self.regex_recognition_unclassified_gap_count,
            ),
            (
                "temporal_resolution_unresolved_count",
                self.temporal_resolution_unresolved_count,
            ),
            (
                "source_pathology_authorization_blocked_count",
                self.source_pathology_authorization_blocked_count,
            ),
            (
                "failed_operation_authorization_blocked_count",
                self.failed_operation_authorization_blocked_count,
            ),
            (
                "candidate_set_authorization_blocked_count",
                self.candidate_set_authorization_blocked_count,
            ),
            (
                "recovery_authorization_blocked_count",
                self.recovery_authorization_blocked_count,
            ),
        ):
            _require_nonnegative_int(field_name, value)
        def _freeze_count_field(value: Mapping[str, int]) -> FrozenDict:
            return freeze_mapping(_count_mapping(value, strict_keys=True))

        object.__setattr__(
            self,
            "ownership_failed_gate_counts",
            _freeze_count_field(self.ownership_failed_gate_counts),
        )
        object.__setattr__(
            self,
            "unowned_counts",
            _freeze_count_field(self.unowned_counts),
        )
        object.__setattr__(
            self,
            "frontier_owner_phase_counts",
            _freeze_count_field(self.frontier_owner_phase_counts),
        )
        object.__setattr__(
            self,
            "frontier_status_counts",
            _freeze_count_field(self.frontier_status_counts),
        )
        object.__setattr__(
            self,
            "required_claim_kind_counts",
            _freeze_count_field(self.required_claim_kind_counts),
        )
        object.__setattr__(
            self,
            "manual_frontier_required_claim_kind_counts",
            _freeze_count_field(self.manual_frontier_required_claim_kind_counts),
        )
        object.__setattr__(
            self,
            "manual_frontier_status_counts",
            _freeze_count_field(self.manual_frontier_status_counts),
        )
        object.__setattr__(
            self,
            "coverage_frontier_required_claim_kind_counts",
            _freeze_count_field(self.coverage_frontier_required_claim_kind_counts),
        )
        object.__setattr__(
            self,
            "coverage_frontier_status_counts",
            _freeze_count_field(self.coverage_frontier_status_counts),
        )
        object.__setattr__(
            self,
            "other_frontier_required_claim_kind_counts",
            _freeze_count_field(self.other_frontier_required_claim_kind_counts),
        )
        object.__setattr__(
            self,
            "other_frontier_status_counts",
            _freeze_count_field(self.other_frontier_status_counts),
        )
        object.__setattr__(
            self,
            "frontier_claim_closure_status_counts",
            _freeze_count_field(self.frontier_claim_closure_status_counts),
        )
        object.__setattr__(
            self,
            "candidate_set_completeness_counts",
            _freeze_count_field(self.candidate_set_completeness_counts),
        )
        object.__setattr__(
            self,
            "source_completeness_counts",
            _freeze_count_field(self.source_completeness_counts),
        )
        object.__setattr__(
            self,
            "source_unit_coverage_status_counts",
            _freeze_count_field(self.source_unit_coverage_status_counts),
        )
        object.__setattr__(
            self,
            "potential_operation_classification_counts",
            _freeze_count_field(self.potential_operation_classification_counts),
        )
        object.__setattr__(
            self,
            "regex_recognition_coverage_status_counts",
            _freeze_count_field(self.regex_recognition_coverage_status_counts),
        )
        object.__setattr__(
            self,
            "temporal_resolution_status_counts",
            _freeze_count_field(self.temporal_resolution_status_counts),
        )
        object.__setattr__(
            self,
            "source_pathology_authorization_status_counts",
            _freeze_count_field(self.source_pathology_authorization_status_counts),
        )
        object.__setattr__(
            self,
            "failed_operation_authorization_status_counts",
            _freeze_count_field(self.failed_operation_authorization_status_counts),
        )
        object.__setattr__(
            self,
            "candidate_set_authorization_status_counts",
            _freeze_count_field(self.candidate_set_authorization_status_counts),
        )
        object.__setattr__(
            self,
            "recovery_authorization_status_counts",
            _freeze_count_field(self.recovery_authorization_status_counts),
        )
        object.__setattr__(self, "safe_default", _required_string("safe_default", self.safe_default))
        object.__setattr__(
            self,
            "does_not_claim",
            _string_tuple("does_not_claim", self.does_not_claim),
        )
        if "replay_authorization" not in self.does_not_claim:
            raise ValueError("ProofGateSummary.does_not_claim must include replay_authorization")

    def to_dict(self) -> dict[str, WireValue]:
        return {
            "schema": self.schema,
            "scope": self.scope,
            "closed": self.closed,
            "open_gate_signal_count": self.open_gate_signal_count,
            "ownership_failed_gate_count": self.ownership_failed_gate_count,
            "ownership_failed_gate_counts": dict(self.ownership_failed_gate_counts),
            "unowned_counts": dict(self.unowned_counts),
            "frontier_work_item_count": self.frontier_work_item_count,
            "manual_claim_frontier_count": self.manual_claim_frontier_count,
            "coverage_frontier_count": self.coverage_frontier_count,
            "other_frontier_count": self.other_frontier_count,
            "frontier_owner_phase_counts": dict(self.frontier_owner_phase_counts),
            "frontier_status_counts": dict(self.frontier_status_counts),
            "required_claim_kind_counts": dict(self.required_claim_kind_counts),
            "manual_frontier_required_claim_kind_counts": dict(
                self.manual_frontier_required_claim_kind_counts
            ),
            "manual_frontier_status_counts": dict(self.manual_frontier_status_counts),
            "coverage_frontier_required_claim_kind_counts": dict(
                self.coverage_frontier_required_claim_kind_counts
            ),
            "coverage_frontier_status_counts": dict(self.coverage_frontier_status_counts),
            "other_frontier_required_claim_kind_counts": dict(
                self.other_frontier_required_claim_kind_counts
            ),
            "other_frontier_status_counts": dict(self.other_frontier_status_counts),
            "frontier_claim_closure_status_counts": dict(
                self.frontier_claim_closure_status_counts
            ),
            "frontier_claim_closure_phase_gate_required_count": (
                self.frontier_claim_closure_phase_gate_required_count
            ),
            "frontier_claim_closure_phase_gate_authorized_count": (
                self.frontier_claim_closure_phase_gate_authorized_count
            ),
            "frontier_claim_closure_effect_execution_authorization_count": (
                self.frontier_claim_closure_effect_execution_authorization_count
            ),
            "incomplete_candidate_set_count": self.incomplete_candidate_set_count,
            "candidate_set_completeness_counts": dict(self.candidate_set_completeness_counts),
            "source_completeness_counts": dict(self.source_completeness_counts),
            "source_completeness_missing_count": self.source_completeness_missing_count,
            "source_unit_coverage_status_counts": dict(self.source_unit_coverage_status_counts),
            "source_unit_unresolved_count": self.source_unit_unresolved_count,
            "potential_operation_classification_counts": dict(
                self.potential_operation_classification_counts
            ),
            "potential_operation_unresolved_count": (
                self.potential_operation_unresolved_count
            ),
            "regex_recognition_coverage_status_counts": dict(
                self.regex_recognition_coverage_status_counts
            ),
            "regex_recognition_unclassified_gap_count": (
                self.regex_recognition_unclassified_gap_count
            ),
            "temporal_resolution_status_counts": dict(
                self.temporal_resolution_status_counts
            ),
            "temporal_resolution_unresolved_count": (
                self.temporal_resolution_unresolved_count
            ),
            "source_pathology_authorization_status_counts": dict(
                self.source_pathology_authorization_status_counts
            ),
            "source_pathology_authorization_blocked_count": (
                self.source_pathology_authorization_blocked_count
            ),
            "failed_operation_authorization_status_counts": dict(
                self.failed_operation_authorization_status_counts
            ),
            "failed_operation_authorization_blocked_count": (
                self.failed_operation_authorization_blocked_count
            ),
            "candidate_set_authorization_status_counts": dict(
                self.candidate_set_authorization_status_counts
            ),
            "candidate_set_authorization_blocked_count": (
                self.candidate_set_authorization_blocked_count
            ),
            "recovery_authorization_status_counts": dict(
                self.recovery_authorization_status_counts
            ),
            "recovery_authorization_blocked_count": (
                self.recovery_authorization_blocked_count
            ),
            "safe_default": self.safe_default,
            "does_not_claim": list(self.does_not_claim),
            }


def proof_gate_summary_from_surfaces(
    *,
    schema: str,
    scope: str,
    closed: bool,
    failed_gates: Sequence[str] | None,
    unowned_counts: Mapping[str, int] | None = None,
    manual_or_other_frontier_work_items: JsonValue | Sequence[Mapping[str, JsonValue]] | Mapping[str, JsonValue] = (),
    coverage_frontier_work_items: JsonValue | Sequence[Mapping[str, JsonValue]] | Mapping[str, JsonValue] = (),
    frontier_claim_closure_rows: JsonValue | Sequence[Mapping[str, JsonValue]] | Mapping[str, JsonValue] = (),
    candidate_set_coverages: JsonValue | Sequence[Mapping[str, JsonValue]] | Mapping[str, JsonValue] = (),
    evidence_summary: Mapping[str, JsonValue] | None = None,
    manual_claim_kind_prefixes: tuple[str, ...] = (),
    safe_default: str = "treat_open_proof_gates_as_non_executable_frontier_accounting",
    does_not_claim: tuple[str, ...] = (
        "proof_closure",
        "source_unit_enumeration_closure",
        "source_chain_completeness",
        "operation_cue_exhaustiveness",
        "source_unit_unresolved_closure",
        "potential_operation_unresolved_closure",
        "regex_recognition_gap_closure",
        "temporal_resolution_closure",
        "source_pathology_authorization_closure",
        "failed_operation_authorization_closure",
        "candidate_set_authorization_closure",
        "recovery_authorization_closure",
        "frontier_claim_closure",
        "replay_authorization",
    ),
) -> ProofGateSummary:
    """Build passive proof-gate accounting from shared report rows."""

    failed_gate_rows = _failed_gate_sequence(failed_gates)
    unowned = _nonzero_count_mapping(
        unowned_counts if unowned_counts is not None else {},
        strict_keys=True,
    )
    coverage_frontiers = _mapping_rows(
        coverage_frontier_work_items,
        field_name="coverage_frontier_work_items",
    )
    non_coverage_frontiers = _mapping_rows(
        manual_or_other_frontier_work_items,
        field_name="manual_or_other_frontier_work_items",
    )
    manual_claim_frontiers = tuple(
        row
        for row in non_coverage_frontiers
        if _matches_prefix(row.get("required_claim_kind"), manual_claim_kind_prefixes)
    )
    manual_ids = {id(row) for row in manual_claim_frontiers}
    other_frontiers = tuple(
        row for row in non_coverage_frontiers if id(row) not in manual_ids
    )
    all_frontiers = (*manual_claim_frontiers, *other_frontiers, *coverage_frontiers)
    closure_rows = _mapping_rows(
        frontier_claim_closure_rows,
        field_name="frontier_claim_closure_rows",
    )
    closure_phase_gate_required_count = sum(
        1 for row in closure_rows if bool(row.get("phase_gate_required"))
    )
    closure_phase_gate_authorized_count = sum(
        1 for row in closure_rows if bool(row.get("phase_gate_authorized"))
    )
    closure_effect_execution_authorization_count = sum(
        1 for row in closure_rows if bool(row.get("effect_execution_authorization"))
    )
    candidate_sets = _mapping_rows(
        candidate_set_coverages,
        field_name="candidate_set_coverages",
    )
    incomplete_candidate_sets = tuple(
        row
        for row in candidate_sets
        if str(row.get("completeness_status") or "") != "complete"
    )
    evidence = dict(evidence_summary or {})
    source_completeness_counts = _summary_count_mapping(
        evidence,
        "source_completeness",
    )
    source_completeness_missing_count = (
        (source_completeness_counts.get("missing_sources") or 0)
        + (source_completeness_counts.get("missing_dates") or 0)
    )
    source_unit_counts = _summary_count_mapping(
        evidence,
        "source_unit_coverage_status_counts",
    )
    source_unit_unresolved_count = (
        (source_unit_counts.get("unclassified") or 0)
        + (source_unit_counts.get("blocked") or 0)
    )
    potential_operation_counts = _summary_count_mapping(
        evidence,
        "potential_operation_classification_counts",
    )
    potential_operation_unresolved_count = (
        (potential_operation_counts.get("unclassified") or 0)
        + (potential_operation_counts.get("blocked") or 0)
    )
    regex_unclassified_gap_count = _summary_count(
        evidence,
        "regex_recognition_unclassified_gap_count",
    )
    temporal_resolution_counts = _summary_count_mapping(
        evidence,
        "temporal_resolution_status_counts",
    )
    temporal_resolution_unresolved_count = sum(
        (temporal_resolution_counts.get(status) or 0)
        for status in _UNRESOLVED_TEMPORAL_STATUSES
    )
    source_pathology_authorization_counts = _summary_count_mapping(
        evidence,
        "source_pathology_execution_authorization_status_counts",
    )
    source_pathology_authorization_blocked_count = _summary_optional_count(
        evidence,
        "source_pathology_execution_authorization_strict_blocked_count",
        default=0,
    )
    failed_operation_authorization_counts = _summary_count_mapping(
        evidence,
        "failed_operation_execution_authorization_status_counts",
    )
    failed_operation_authorization_blocked_count = _summary_optional_count(
        evidence,
        "failed_operation_execution_authorization_strict_blocked_count",
        default=0,
    )
    candidate_set_authorization_counts = _summary_count_mapping(
        evidence,
        "strict_report_candidate_set_execution_authorization_status_counts",
    )
    candidate_set_authorization_blocked_count = _summary_optional_count(
        evidence,
        "strict_report_candidate_set_execution_authorization_strict_blocked_count",
        default=0,
    )
    recovery_authorization_counts = _summary_count_mapping(
        evidence,
        "recovery_execution_authorization_status_counts",
    )
    recovery_authorization_blocked_count = _summary_optional_count(
        evidence,
        "recovery_execution_authorization_strict_blocked_count",
        default=sum(
            (recovery_authorization_counts.get(status) or 0)
            for status in _BLOCKED_RECOVERY_AUTHORIZATION_STATUSES
        ),
    )
    open_gate_signal_count = (
        len(failed_gate_rows)
        + sum(unowned.values())
        + len(all_frontiers)
        + closure_phase_gate_required_count
        + len(incomplete_candidate_sets)
        + source_completeness_missing_count
        + source_unit_unresolved_count
        + potential_operation_unresolved_count
        + regex_unclassified_gap_count
        + temporal_resolution_unresolved_count
        + source_pathology_authorization_blocked_count
        + failed_operation_authorization_blocked_count
        + candidate_set_authorization_blocked_count
        + recovery_authorization_blocked_count
    )
    return ProofGateSummary(
        schema=schema,
        scope=scope,
        closed=closed,
        open_gate_signal_count=open_gate_signal_count,
        ownership_failed_gate_count=len(failed_gate_rows),
        ownership_failed_gate_counts=_count_values(failed_gate_rows),
        unowned_counts=unowned,
        frontier_work_item_count=len(all_frontiers),
        manual_claim_frontier_count=len(manual_claim_frontiers),
        coverage_frontier_count=len(coverage_frontiers),
        other_frontier_count=len(other_frontiers),
        frontier_owner_phase_counts=_count_values(row.get("owner_phase") for row in all_frontiers),
        frontier_status_counts=_count_values(row.get("frontier_status") for row in all_frontiers),
        required_claim_kind_counts=_count_values(row.get("required_claim_kind") for row in all_frontiers),
        manual_frontier_required_claim_kind_counts=_count_values(
            row.get("required_claim_kind") for row in manual_claim_frontiers
        ),
        manual_frontier_status_counts=_count_values(
            row.get("frontier_status") for row in manual_claim_frontiers
        ),
        coverage_frontier_required_claim_kind_counts=_count_values(
            row.get("required_claim_kind") for row in coverage_frontiers
        ),
        coverage_frontier_status_counts=_count_values(
            row.get("frontier_status") for row in coverage_frontiers
        ),
        other_frontier_required_claim_kind_counts=_count_values(
            row.get("required_claim_kind") for row in other_frontiers
        ),
        other_frontier_status_counts=_count_values(
            row.get("frontier_status") for row in other_frontiers
        ),
        frontier_claim_closure_status_counts=_count_values(
            row.get("closure_status") for row in closure_rows
        ),
        frontier_claim_closure_phase_gate_required_count=(
            closure_phase_gate_required_count
        ),
        frontier_claim_closure_phase_gate_authorized_count=(
            closure_phase_gate_authorized_count
        ),
        frontier_claim_closure_effect_execution_authorization_count=(
            closure_effect_execution_authorization_count
        ),
        incomplete_candidate_set_count=len(incomplete_candidate_sets),
        candidate_set_completeness_counts=_count_values(
            row.get("completeness_status") for row in candidate_sets
        ),
        source_completeness_counts=source_completeness_counts,
        source_completeness_missing_count=source_completeness_missing_count,
        source_unit_coverage_status_counts=source_unit_counts,
        source_unit_unresolved_count=source_unit_unresolved_count,
        potential_operation_classification_counts=potential_operation_counts,
        potential_operation_unresolved_count=potential_operation_unresolved_count,
        regex_recognition_coverage_status_counts=dict(
            evidence.get("regex_recognition_coverage_status_counts") or {}
        ),
        regex_recognition_unclassified_gap_count=regex_unclassified_gap_count,
        temporal_resolution_status_counts=temporal_resolution_counts,
        temporal_resolution_unresolved_count=temporal_resolution_unresolved_count,
        source_pathology_authorization_status_counts=source_pathology_authorization_counts,
        source_pathology_authorization_blocked_count=source_pathology_authorization_blocked_count,
        failed_operation_authorization_status_counts=failed_operation_authorization_counts,
        failed_operation_authorization_blocked_count=failed_operation_authorization_blocked_count,
        candidate_set_authorization_status_counts=candidate_set_authorization_counts,
        candidate_set_authorization_blocked_count=candidate_set_authorization_blocked_count,
        recovery_authorization_status_counts=recovery_authorization_counts,
        recovery_authorization_blocked_count=recovery_authorization_blocked_count,
        safe_default=safe_default,
        does_not_claim=does_not_claim,
    )


def _required_string(field_name: str, value: JsonValue | None) -> str:
    if not isinstance(value, str):
        raise TypeError(f"ProofGateSummary.{field_name} must be a string")
    text = value.strip()
    if not text:
        raise ValueError(f"ProofGateSummary.{field_name} is required")
    return text


def _string_tuple(field_name: str, values: JsonValue | None) -> tuple[str, ...]:
    return require_string_tuple(
        values,
        subject=f"ProofGateSummary.{field_name}",
        rule_id=PROOF_GATE_SUMMARY_STRING_TUPLE_RULE_ID,
    )


def _require_nonnegative_int(field_name: str, value: JsonValue | None) -> None:
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise ValueError(f"ProofGateSummary.{field_name} must be a non-negative integer")


def _summary_count(evidence: Mapping[str, JsonValue], field_name: str) -> int:
    if field_name not in evidence:
        return 0
    value = evidence[field_name]
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise ValueError(f"ProofGateSummary.{field_name} must be a non-negative integer")
    return value


def _summary_optional_count(
    evidence: Mapping[str, JsonValue],
    field_name: str,
    *,
    default: int,
) -> int:
    if field_name not in evidence:
        return default
    return _summary_count(evidence, field_name)


def _summary_count_mapping(evidence: Mapping[str, JsonValue], field_name: str) -> dict[str, int]:
    value = evidence.get(field_name)
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise ValueError(f"ProofGateSummary.{field_name} must be a mapping")
    try:
        return _count_mapping(value, strict_keys=True)
    except ValueError as exc:
        raise ValueError(f"ProofGateSummary.{field_name}: {exc}") from exc


def _count_mapping(
    value: Mapping[str, JsonValue],
    *,
    strict_keys: bool = False,
) -> dict[str, int]:
    if not isinstance(value, Mapping):
        raise ValueError("ProofGateSummary count fields must be mappings")
    return _nonzero_count_mapping(value, strict_keys=strict_keys)


def _nonzero_count_mapping(
    value: Mapping[str, JsonValue],
    *,
    strict_keys: bool = False,
) -> dict[str, int]:
    counts: dict[str, int] = {}
    for key, count in value.items():
        if strict_keys and not isinstance(key, str):
            raise TypeError(
                "ProofGateSummary count keys must be strings; "
                f"rule_id={PROOF_GATE_SUMMARY_COUNT_MAPPING_RULE_ID}"
            )
        key_text = key if isinstance(key, str) else str(key)
        if not key_text:
            raise ValueError(
                "ProofGateSummary count keys must be non-empty strings; "
                f"rule_id={PROOF_GATE_SUMMARY_COUNT_MAPPING_RULE_ID}"
            )
        if not isinstance(count, int) or isinstance(count, bool):
            raise ValueError(
                "ProofGateSummary count values must be non-negative integers; "
                f"rule_id={PROOF_GATE_SUMMARY_COUNT_MAPPING_RULE_ID}"
            )
        if count < 0:
            raise ValueError(
                "ProofGateSummary count values must be non-negative integers; "
                f"rule_id={PROOF_GATE_SUMMARY_COUNT_MAPPING_RULE_ID}"
            )
        if count:
            counts[key_text] = count
    return counts


def _count_values(values: Iterable[JsonValue]) -> dict[str, int]:
    counts: Counter[str] = Counter()
    for value in values:
        text = str(value or "")
        if text:
            counts[text] += 1
    return dict(sorted(counts.items()))


def _mapping_rows(value: JsonValue | Sequence[Mapping[str, JsonValue]] | Mapping[str, JsonValue] | None, *, field_name: str) -> tuple[dict[str, JsonValue], ...]:
    """Normalize one projection row collection without dropping input."""

    rows_value = value
    return tuple(
        dict(row)
        for row in require_mapping_rows(
            rows_value,
            owner="ProofGateSummary",
            field_name=field_name,
            allow_single_mapping=True,
        )
    )


def _failed_gate_sequence(value: JsonValue | None) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, (str, bytes)) or not isinstance(value, (list, tuple)):
        raise TypeError(
            "ProofGateSummary.failed_gates must be a list/tuple of strings"
        )
    normalized: list[str] = []
    for index, gate in enumerate(value):
        if not isinstance(gate, str):
            raise TypeError(
                f"ProofGateSummary.failed_gates[{index}] must be a string"
            )
        text = gate.strip()
        if not text:
            raise ValueError(
                f"ProofGateSummary.failed_gates[{index}] must be non-empty"
            )
        normalized.append(text)
    return tuple(normalized)


def _matches_prefix(value: JsonValue | None, prefixes: tuple[str, ...]) -> bool:
    text = str(value or "")
    return bool(text) and any(text.startswith(prefix) for prefix in prefixes)
