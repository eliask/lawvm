"""Cutover parity of admitted member Replace bodies against incumbent ResolvedOp.

This checker compares an already-closed selected-family population, admission
account, and apply account to the incumbent compiled operations from the same
process run.  It does not reconstruct Replace from ResolvedOp, does not write
serving legal state, and cannot release serving activation.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

from lawvm.core.canonical_intent import IntentKind, NodeTarget, Replace
from lawvm.core.ir import IRNode
from lawvm.core.ir_helpers import structural_subtree_hash
from lawvm.finland.amendment_member_admission import (
    FinlandMemberAdmissionAccount,
    FinlandMemberAdmissionDisposition,
)
from lawvm.finland.amendment_member_apply import (
    FinlandMemberApplyAccount,
    FinlandMemberApplyDisposition,
)
from lawvm.finland.amendment_member_effect import (
    SEEDED_MEMBER_LABELS,
    FinlandAmendmentMemberDisposition,
    FinlandAmendmentMemberEffect,
    FinlandAmendmentMemberEffectPopulation,
)
from lawvm.finland.amendment_member_effect_check import (
    check_finland_amendment_member_effect_population,
)
from lawvm.finland.ops import ResolvedOp
from lawvm.finland.selected_family_predecessor_deletion import (
    FinlandSelectedFamilyProcessGateAccount,
    observe_selected_family_hidden_reader_absent,
    observe_selected_family_same_call_process_gates,
    selected_family_predecessor_deletion,
)
from lawvm.substrate.roots import leaf_hash

_PARITY_DOMAIN = "fi.amendment_member_parity.v1"


class FinlandMemberParityDisposition(StrEnum):
    """One parity terminal for one seeded member."""

    MATCHED = "matched"
    DIVERGED = "diverged"
    INCUMBENT_UNAVAILABLE = "incumbent_unavailable"
    MEMBER_UNAVAILABLE = "member_unavailable"
    BINDING_REJECTED = "binding_rejected"


@dataclass(frozen=True, slots=True)
class FinlandIncumbentReplaceObservation:
    """Detached incumbent observation used only for selected-family parity."""

    label: str
    action_kind: str
    target_leaf: tuple[str, str]
    payload_hash: str | None
    source_order: int

    def __post_init__(self) -> None:
        if self.label not in SEEDED_MEMBER_LABELS:
            raise ValueError("incumbent observation label is outside the seeded universe")
        if type(self.action_kind) is not str or not self.action_kind:
            raise ValueError("incumbent action kind must be non-empty text")
        if type(self.source_order) is not int or self.source_order < 0:
            raise ValueError("incumbent source order must be a non-negative int")


@dataclass(frozen=True, slots=True)
class FinlandMemberParityRow:
    """Parity outcome for one seeded member against one incumbent observation."""

    label: str
    disposition: FinlandMemberParityDisposition
    detail: str
    value_matched: bool
    account_matched: bool
    root_matched: bool
    order_matched: bool
    terminal_matched: bool

    def __post_init__(self) -> None:
        if self.label not in SEEDED_MEMBER_LABELS:
            raise ValueError("parity row label is outside the seeded universe")
        if type(self.detail) is not str or not self.detail.strip() or len(self.detail) > 400:
            raise ValueError("parity detail must be non-empty text of at most 400 characters")


@dataclass(frozen=True, slots=True)
class FinlandMemberParityAccount:
    """Total selected-family parity account. Never releases serving."""

    population_root: str
    admission_root: str
    apply_root: str
    rows: tuple[FinlandMemberParityRow, ...]
    coverage_total: int
    coverage_matched: int
    coverage_residual: int
    account_root: str = field(init=False)
    authorizes_mutation: bool = field(init=False, default=False)
    releases_serving: bool = field(init=False, default=False)

    def __post_init__(self) -> None:
        if type(self.rows) is not tuple or len(self.rows) != 2:
            raise ValueError("parity must account for exactly two members")
        if tuple(row.label for row in self.rows) != SEEDED_MEMBER_LABELS:
            raise ValueError("parity rows must follow seeded source order")
        if self.coverage_total != 2:
            raise ValueError("parity coverage total must be 2")
        matched = sum(
            1
            for row in self.rows
            if row.disposition is FinlandMemberParityDisposition.MATCHED
        )
        if matched != self.coverage_matched:
            raise ValueError("matched coverage must match MATCHED rows")
        if self.coverage_matched + self.coverage_residual != 2:
            raise ValueError("parity coverage must partition the two members")
        object.__setattr__(self, "authorizes_mutation", False)
        object.__setattr__(self, "releases_serving", False)
        object.__setattr__(
            self,
            "account_root",
            leaf_hash(
                _PARITY_DOMAIN,
                {
                    "population_root": self.population_root,
                    "admission_root": self.admission_root,
                    "apply_root": self.apply_root,
                    "rows": [
                        {
                            "label": row.label,
                            "disposition": row.disposition.value,
                            "detail": row.detail,
                            "value_matched": row.value_matched,
                            "account_matched": row.account_matched,
                            "root_matched": row.root_matched,
                            "order_matched": row.order_matched,
                            "terminal_matched": row.terminal_matched,
                        }
                        for row in self.rows
                    ],
                    "coverage_total": self.coverage_total,
                    "coverage_matched": self.coverage_matched,
                    "coverage_residual": self.coverage_residual,
                    "releases_serving": False,
                },
            ),
        )


@dataclass(frozen=True, slots=True)
class FinlandSelectedFamilyCutoverAssessment:
    """Named cutover checks. Live serving write is not a portable permit."""

    parity_matched: bool
    route_live: bool
    default_unpaid: bool
    serving_write_withheld: bool
    incumbent_resolved_op_retained: bool
    hidden_reader_absent: bool
    detail: str
    releases_serving: bool = field(init=False, default=False)
    authorizes_mutation: bool = field(init=False, default=False)
    branch_root_proved: bool = field(init=False, default=False)
    transaction_root_proved: bool = field(init=False, default=False)
    after_state_root_proved: bool = field(init=False, default=False)
    provision_timeline_releases_serving: bool = field(init=False, default=False)
    materialize_pit_releases_serving: bool = field(init=False, default=False)
    generic_phase_result_releases_serving: bool = field(init=False, default=False)
    unrelated_resolved_op_families_release_serving: bool = field(
        init=False, default=False
    )
    predecessor_reads_deleted_releases_serving: bool = field(
        init=False, default=False
    )
    sequential_writes_are_atomic: bool = field(init=False, default=False)
    atomic_pair_releases_serving: bool = field(init=False, default=False)
    apply_outcome_consistency_releases_serving: bool = field(
        init=False, default=False
    )
    consistent_releases_serving: bool = field(init=False, default=False)
    replay_result_releases_serving: bool = field(init=False, default=False)
    replay_products_releases_serving: bool = field(init=False, default=False)
    generic_phase_result_is_serving_permit: bool = field(
        init=False, default=False
    )
    unrelated_resolved_op_families_are_serving_permit: bool = field(
        init=False, default=False
    )
    certificate_clean_claim_releases_serving: bool = field(
        init=False, default=False
    )
    transition_account_totality_proved: bool = field(init=False, default=False)
    transition_account_totality_releases_serving: bool = field(
        init=False, default=False
    )
    compile_facade_releases_serving: bool = field(init=False, default=False)
    compile_facade_is_replacement_owner: bool = field(init=False, default=False)
    stage_result_releases_serving: bool = field(init=False, default=False)
    stage_result_is_replacement_owner: bool = field(init=False, default=False)
    replay_xml_is_serving_permit: bool = field(init=False, default=False)
    provision_timeline_is_serving_permit: bool = field(
        init=False, default=False
    )
    materialize_pit_ex_is_serving_permit: bool = field(
        init=False, default=False
    )
    compile_timelines_is_serving_permit: bool = field(
        init=False, default=False
    )
    compile_timelines_ex_is_serving_permit: bool = field(
        init=False, default=False
    )
    route_live_is_serving_permit: bool = field(init=False, default=False)
    route_live_releases_serving: bool = field(init=False, default=False)
    replay_run_account_is_serving_permit: bool = field(
        init=False, default=False
    )
    replay_run_complete_is_serving_permit: bool = field(
        init=False, default=False
    )
    cnf_replay_dossier_is_serving_permit: bool = field(
        init=False, default=False
    )
    cnf_replay_dossier_is_replacement_owner: bool = field(
        init=False, default=False
    )
    source_history_qualification_is_serving_permit: bool = field(
        init=False, default=False
    )
    source_history_qualification_releases_serving: bool = field(
        init=False, default=False
    )
    source_compilation_is_serving_permit: bool = field(
        init=False, default=False
    )
    source_compilation_is_replacement_owner: bool = field(
        init=False, default=False
    )
    cnf_owner_frontier_is_serving_permit: bool = field(
        init=False, default=False
    )
    cnf_owner_frontier_is_replacement_owner: bool = field(
        init=False, default=False
    )
    source_read_result_is_serving_permit: bool = field(
        init=False, default=False
    )
    source_read_result_is_replacement_owner: bool = field(
        init=False, default=False
    )
    write_receipts_are_serving_permit: bool = field(
        init=False, default=False
    )
    write_receipts_release_serving: bool = field(init=False, default=False)
    oracle_selector_info_is_serving_permit: bool = field(
        init=False, default=False
    )
    oracle_selector_info_is_replacement_owner: bool = field(
        init=False, default=False
    )
    identity_ledger_is_serving_permit: bool = field(
        init=False, default=False
    )
    identity_ledger_is_replacement_owner: bool = field(
        init=False, default=False
    )
    temporal_events_are_serving_permit: bool = field(
        init=False, default=False
    )
    temporal_events_are_replacement_owner: bool = field(
        init=False, default=False
    )
    amendment_temporal_authority_is_serving_permit: bool = field(
        init=False, default=False
    )
    amendment_temporal_authority_is_replacement_owner: bool = field(
        init=False, default=False
    )
    fixed_entry_into_force_authority_is_serving_permit: bool = field(
        init=False, default=False
    )
    fixed_entry_into_force_authority_is_replacement_owner: bool = field(
        init=False, default=False
    )
    cross_source_commencement_trigger_is_serving_permit: bool = field(
        init=False, default=False
    )
    cross_source_commencement_trigger_is_replacement_owner: bool = field(
        init=False, default=False
    )
    activation_rule_is_serving_permit: bool = field(
        init=False, default=False
    )
    activation_rule_is_replacement_owner: bool = field(
        init=False, default=False
    )
    temporal_postprocessing_is_serving_permit: bool = field(
        init=False, default=False
    )
    temporal_postprocessing_is_replacement_owner: bool = field(
        init=False, default=False
    )
    effect_lifecycle_override_is_serving_permit: bool = field(
        init=False, default=False
    )
    effect_lifecycle_override_is_replacement_owner: bool = field(
        init=False, default=False
    )
    section_expiry_override_is_serving_permit: bool = field(
        init=False, default=False
    )
    section_expiry_override_is_replacement_owner: bool = field(
        init=False, default=False
    )
    primary_timeline_ownership_is_serving_permit: bool = field(
        init=False, default=False
    )
    primary_timeline_ownership_is_replacement_owner: bool = field(
        init=False, default=False
    )
    source_anchor_is_serving_permit: bool = field(init=False, default=False)
    source_anchor_is_replacement_owner: bool = field(
        init=False, default=False
    )
    amendment_op_id_account_is_serving_permit: bool = field(
        init=False, default=False
    )
    amendment_op_id_account_is_replacement_owner: bool = field(
        init=False, default=False
    )
    excluded_target_state_commencement_is_serving_permit: bool = field(
        init=False, default=False
    )
    excluded_target_state_commencement_is_replacement_owner: bool = field(
        init=False, default=False
    )
    source_bundle_admission_is_serving_permit: bool = field(
        init=False, default=False
    )
    source_bundle_admission_is_replacement_owner: bool = field(
        init=False, default=False
    )
    cross_act_commencement_candidate_is_serving_permit: bool = field(
        init=False, default=False
    )
    cross_act_commencement_disposition_is_serving_permit: bool = field(
        init=False, default=False
    )
    cross_act_commencement_is_replacement_owner: bool = field(
        init=False, default=False
    )
    fold_timeline_authority_residuals_are_serving_permit: bool = field(
        init=False, default=False
    )
    fold_timeline_authority_is_replacement_owner: bool = field(
        init=False, default=False
    )
    serving_write_withheld_false_is_serving_permit: bool = field(
        init=False, default=False
    )
    serving_write_withheld_false_is_portable_permit: bool = field(
        init=False, default=False
    )
    cutover_completeness_releases_serving: bool = field(
        init=False, default=False
    )
    cutover_completeness_is_serving_permit: bool = field(
        init=False, default=False
    )
    source_effects_are_serving_permit: bool = field(
        init=False, default=False
    )
    source_effects_are_replacement_owner: bool = field(
        init=False, default=False
    )
    effect_lifecycle_events_are_serving_permit: bool = field(
        init=False, default=False
    )
    effect_lifecycle_events_are_replacement_owner: bool = field(
        init=False, default=False
    )
    amendment_transaction_rollback_is_serving_permit: bool = field(
        init=False, default=False
    )
    amendment_transaction_rollback_is_replacement_owner: bool = field(
        init=False, default=False
    )
    fold_timeline_authority_audit_is_serving_permit: bool = field(
        init=False, default=False
    )
    fold_timeline_authority_audit_is_replacement_owner: bool = field(
        init=False, default=False
    )
    statute_graph_is_serving_permit: bool = field(init=False, default=False)
    statute_graph_is_replacement_owner: bool = field(
        init=False, default=False
    )
    post_pit_projection_is_serving_permit: bool = field(
        init=False, default=False
    )
    post_pit_projection_is_replacement_owner: bool = field(
        init=False, default=False
    )
    unproved_roots_are_serving_permit: bool = field(
        init=False, default=False
    )
    unproved_roots_are_replacement_owner: bool = field(
        init=False, default=False
    )
    compile_phase_result_is_replacement_owner: bool = field(
        init=False, default=False
    )
    compile_phase_result_is_serving_owner: bool = field(
        init=False, default=False
    )
    source_adjudication_is_serving_permit: bool = field(
        init=False, default=False
    )
    source_adjudication_is_replacement_owner: bool = field(
        init=False, default=False
    )
    replay_metadata_sink_is_serving_permit: bool = field(
        init=False, default=False
    )
    replay_metadata_sink_is_replacement_owner: bool = field(
        init=False, default=False
    )
    effect_relations_are_serving_permit: bool = field(
        init=False, default=False
    )
    effect_relations_are_replacement_owner: bool = field(
        init=False, default=False
    )
    expression_source_pair_is_serving_permit: bool = field(
        init=False, default=False
    )
    expression_source_pair_is_replacement_owner: bool = field(
        init=False, default=False
    )
    expression_payload_source_ir_is_serving_permit: bool = field(
        init=False, default=False
    )
    expression_payload_source_ir_is_replacement_owner: bool = field(
        init=False, default=False
    )
    absence_admission_context_is_serving_permit: bool = field(
        init=False, default=False
    )
    absence_admission_context_is_replacement_owner: bool = field(
        init=False, default=False
    )
    fi_sv_effect_terminal_is_serving_permit: bool = field(
        init=False, default=False
    )
    fi_sv_effect_terminal_is_replacement_owner: bool = field(
        init=False, default=False
    )
    materialization_coverage_is_serving_permit: bool = field(
        init=False, default=False
    )
    materialization_coverage_is_replacement_owner: bool = field(
        init=False, default=False
    )
    replay_fold_state_is_serving_permit: bool = field(
        init=False, default=False
    )
    replay_fold_state_is_replacement_owner: bool = field(
        init=False, default=False
    )
    materialized_state_is_serving_permit: bool = field(
        init=False, default=False
    )
    materialized_state_is_replacement_owner: bool = field(
        init=False, default=False
    )
    migration_event_stream_is_serving_permit: bool = field(
        init=False, default=False
    )
    migration_event_stream_is_replacement_owner: bool = field(
        init=False, default=False
    )
    statute_context_is_serving_permit: bool = field(
        init=False, default=False
    )
    statute_context_is_replacement_owner: bool = field(
        init=False, default=False
    )
    work_identity_binding_is_serving_permit: bool = field(
        init=False, default=False
    )
    work_identity_binding_is_replacement_owner: bool = field(
        init=False, default=False
    )
    replay_result_tree_is_serving_permit: bool = field(
        init=False, default=False
    )
    replay_result_tree_is_replacement_owner: bool = field(
        init=False, default=False
    )
    serialize_text_is_serving_permit: bool = field(
        init=False, default=False
    )
    serialize_text_is_replacement_owner: bool = field(
        init=False, default=False
    )
    replay_result_ir_is_serving_permit: bool = field(
        init=False, default=False
    )
    replay_result_ir_is_replacement_owner: bool = field(
        init=False, default=False
    )
    attachment_supplements_are_serving_permit: bool = field(
        init=False, default=False
    )
    attachment_supplements_are_replacement_owner: bool = field(
        init=False, default=False
    )
    source_revision_physical_occurrences_are_serving_permit: bool = field(
        init=False, default=False
    )
    source_revision_physical_occurrences_are_replacement_owner: bool = field(
        init=False, default=False
    )
    source_normalization_facts_are_serving_permit: bool = field(
        init=False, default=False
    )
    source_normalization_facts_are_replacement_owner: bool = field(
        init=False, default=False
    )
    ingest_metadata_is_serving_permit: bool = field(
        init=False, default=False
    )
    ingest_metadata_is_replacement_owner: bool = field(
        init=False, default=False
    )
    projection_rows_are_serving_permit: bool = field(
        init=False, default=False
    )
    projection_rows_are_replacement_owner: bool = field(
        init=False, default=False
    )
    replay_result_find_section_is_serving_permit: bool = field(
        init=False, default=False
    )
    replay_result_find_section_is_replacement_owner: bool = field(
        init=False, default=False
    )
    indexed_tree_snapshot_is_serving_permit: bool = field(
        init=False, default=False
    )
    indexed_tree_snapshot_is_replacement_owner: bool = field(
        init=False, default=False
    )
    replay_state_index_is_serving_permit: bool = field(
        init=False, default=False
    )
    replay_state_index_is_replacement_owner: bool = field(
        init=False, default=False
    )
    replay_result_identity_is_serving_permit: bool = field(
        init=False, default=False
    )
    replay_result_identity_is_replacement_owner: bool = field(
        init=False, default=False
    )
    replay_state_lookups_are_serving_permit: bool = field(
        init=False, default=False
    )
    replay_state_lookups_are_replacement_owner: bool = field(
        init=False, default=False
    )
    replay_result_materialization_spec_is_serving_permit: bool = field(
        init=False, default=False
    )
    replay_result_materialization_spec_is_replacement_owner: bool = field(
        init=False, default=False
    )
    replay_state_find_section_path_is_serving_permit: bool = field(
        init=False, default=False
    )
    replay_state_find_section_path_is_replacement_owner: bool = field(
        init=False, default=False
    )
    materialized_timeline_population_is_serving_permit: bool = field(
        init=False, default=False
    )
    materialized_timeline_population_is_replacement_owner: bool = field(
        init=False, default=False
    )
    replay_state_indexed_lookup_is_serving_permit: bool = field(
        init=False, default=False
    )
    replay_state_indexed_find_all_is_replacement_owner: bool = field(
        init=False, default=False
    )
    replay_result_timelines_is_serving_permit: bool = field(
        init=False, default=False
    )
    replay_result_timelines_is_replacement_owner: bool = field(
        init=False, default=False
    )
    replay_state_duplicate_section_labels_is_serving_permit: bool = field(
        init=False, default=False
    )
    replay_state_duplicate_section_labels_is_replacement_owner: bool = field(
        init=False, default=False
    )
    replay_result_materialization_stage_is_serving_permit: bool = field(
        init=False, default=False
    )
    replay_result_materialization_stage_is_replacement_owner: bool = field(
        init=False, default=False
    )
    replay_state_snapshot_rev_is_serving_permit: bool = field(
        init=False, default=False
    )
    replay_state_revision_is_replacement_owner: bool = field(
        init=False, default=False
    )
    replay_result_structural_stage_is_serving_permit: bool = field(
        init=False, default=False
    )
    replay_result_structural_stage_is_replacement_owner: bool = field(
        init=False, default=False
    )
    replay_result_canonical_op_stage_is_serving_permit: bool = field(
        init=False, default=False
    )
    replay_result_canonical_op_stage_is_replacement_owner: bool = field(
        init=False, default=False
    )
    apply_outcome_consistency_is_serving_permit: bool = field(
        init=False, default=False
    )
    apply_outcome_consistency_is_replacement_owner: bool = field(
        init=False, default=False
    )
    strict_assessment_is_serving_permit: bool = field(
        init=False, default=False
    )
    strict_assessment_is_replacement_owner: bool = field(
        init=False, default=False
    )
    strict_execution_assessment_is_serving_permit: bool = field(
        init=False, default=False
    )
    strict_execution_assessment_is_replacement_owner: bool = field(
        init=False, default=False
    )
    replay_result_findings_is_serving_permit: bool = field(
        init=False, default=False
    )
    replay_result_findings_is_replacement_owner: bool = field(
        init=False, default=False
    )
    replay_state_section_path_cache_is_serving_permit: bool = field(
        init=False, default=False
    )
    replay_state_resolve_cache_is_serving_permit: bool = field(
        init=False, default=False
    )
    replay_result_products_is_serving_permit: bool = field(
        init=False, default=False
    )
    replay_result_products_is_replacement_owner: bool = field(
        init=False, default=False
    )
    replay_state_ir_is_serving_permit: bool = field(init=False, default=False)
    replay_state_ir_is_replacement_owner: bool = field(
        init=False, default=False
    )
    run_component_account_is_serving_permit: bool = field(
        init=False, default=False
    )
    run_component_account_is_replacement_owner: bool = field(
        init=False, default=False
    )
    replay_run_subject_is_serving_permit: bool = field(
        init=False, default=False
    )
    replay_run_subject_is_replacement_owner: bool = field(
        init=False, default=False
    )
    component_coverage_certificate_is_serving_permit: bool = field(
        init=False, default=False
    )
    component_coverage_certificate_is_replacement_owner: bool = field(
        init=False, default=False
    )
    replay_run_status_is_serving_permit: bool = field(
        init=False, default=False
    )
    replay_run_status_is_replacement_owner: bool = field(
        init=False, default=False
    )
    replay_component_status_is_serving_permit: bool = field(
        init=False, default=False
    )
    replay_component_status_is_replacement_owner: bool = field(
        init=False, default=False
    )
    replay_run_component_is_serving_permit: bool = field(
        init=False, default=False
    )
    replay_run_component_is_replacement_owner: bool = field(
        init=False, default=False
    )
    authority_surface_is_serving_permit: bool = field(
        init=False, default=False
    )
    authority_surface_is_replacement_owner: bool = field(
        init=False, default=False
    )
    execution_authorization_is_serving_permit: bool = field(
        init=False, default=False
    )
    execution_authorization_is_replacement_owner: bool = field(
        init=False, default=False
    )
    neutral_authority_is_serving_permit: bool = field(
        init=False, default=False
    )
    neutral_authority_is_replacement_owner: bool = field(
        init=False, default=False
    )
    authorization_status_is_serving_permit: bool = field(
        init=False, default=False
    )
    required_proofs_are_replacement_owner: bool = field(
        init=False, default=False
    )
    authority_surface_source_admission_is_serving_permit: bool = field(
        init=False, default=False
    )
    authority_surface_source_admission_is_replacement_owner: bool = field(
        init=False, default=False
    )
    authorization_rule_id_is_serving_permit: bool = field(
        init=False, default=False
    )
    owner_phase_is_replacement_owner: bool = field(
        init=False, default=False
    )
    admission_status_is_serving_permit: bool = field(
        init=False, default=False
    )
    admission_status_is_replacement_owner: bool = field(
        init=False, default=False
    )
    strict_disposition_is_serving_permit: bool = field(
        init=False, default=False
    )
    quirks_disposition_is_replacement_owner: bool = field(
        init=False, default=False
    )
    source_bundle_policy_id_is_serving_permit: bool = field(
        init=False, default=False
    )
    source_bundle_policy_id_is_replacement_owner: bool = field(
        init=False, default=False
    )
    validator_status_is_serving_permit: bool = field(
        init=False, default=False
    )
    safe_default_is_replacement_owner: bool = field(
        init=False, default=False
    )
    assertion_id_is_serving_permit: bool = field(
        init=False, default=False
    )
    source_lane_is_replacement_owner: bool = field(
        init=False, default=False
    )
    authorization_detail_is_serving_permit: bool = field(
        init=False, default=False
    )
    missing_attestation_kinds_is_replacement_owner: bool = field(
        init=False, default=False
    )
    blocking_attestation_ids_is_serving_permit: bool = field(
        init=False, default=False
    )
    admission_safe_default_is_replacement_owner: bool = field(
        init=False, default=False
    )
    source_bundle_admission_detail_is_serving_permit: bool = field(
        init=False, default=False
    )
    source_bundle_admission_detail_is_replacement_owner: bool = field(
        init=False, default=False
    )
    stage_result_evidence_is_serving_permit: bool = field(
        init=False, default=False
    )
    stage_result_residuals_are_replacement_owner: bool = field(
        init=False, default=False
    )
    stage_result_findings_is_serving_permit: bool = field(
        init=False, default=False
    )
    stage_result_findings_is_replacement_owner: bool = field(
        init=False, default=False
    )
    stage_result_coverage_is_serving_permit: bool = field(
        init=False, default=False
    )
    stage_result_value_is_replacement_owner: bool = field(
        init=False, default=False
    )
    has_blocking_residual_is_serving_permit: bool = field(
        init=False, default=False
    )
    has_blocking_residual_is_replacement_owner: bool = field(
        init=False, default=False
    )
    replay_result_state_is_serving_permit: bool = field(
        init=False, default=False
    )
    replay_result_state_is_replacement_owner: bool = field(
        init=False, default=False
    )
    find_chapter_is_serving_permit: bool = field(
        init=False, default=False
    )
    find_part_is_replacement_owner: bool = field(
        init=False, default=False
    )
    replay_result_materialized_state_is_serving_permit: bool = field(
        init=False, default=False
    )
    replay_result_materialized_state_is_replacement_owner: bool = field(
        init=False, default=False
    )
    replay_result_replay_fold_state_is_serving_permit: bool = field(
        init=False, default=False
    )
    replay_result_replay_fold_state_is_replacement_owner: bool = field(
        init=False, default=False
    )
    replay_state_with_ir_is_serving_permit: bool = field(
        init=False, default=False
    )
    replay_state_with_ir_is_replacement_owner: bool = field(
        init=False, default=False
    )
    with_replaced_provision_subtree_index_is_serving_permit: bool = field(
        init=False, default=False
    )
    with_replaced_provision_subtree_index_is_replacement_owner: bool = field(
        init=False, default=False
    )
    replay_state_replaced_subtree_index_is_serving_permit: bool = field(
        init=False, default=False
    )
    replay_state_replaced_subtree_index_is_replacement_owner: bool = field(
        init=False, default=False
    )
    apply_runtime_replaced_subtree_index_is_serving_permit: bool = field(
        init=False, default=False
    )
    apply_runtime_replaced_subtree_index_is_replacement_owner: bool = field(
        init=False, default=False
    )
    apply_runtime_preserved_provision_index_is_serving_permit: bool = field(
        init=False, default=False
    )
    apply_runtime_preserved_provision_index_is_replacement_owner: bool = field(
        init=False, default=False
    )
    same_norm_label_is_serving_permit: bool = field(
        init=False, default=False
    )
    same_norm_label_is_replacement_owner: bool = field(
        init=False, default=False
    )
    valid_target_path_hint_is_serving_permit: bool = field(
        init=False, default=False
    )
    parent_direct_child_path_is_replacement_owner: bool = field(
        init=False, default=False
    )
    valid_target_group_path_hint_is_serving_permit: bool = field(
        init=False, default=False
    )
    valid_target_group_path_hint_is_replacement_owner: bool = field(
        init=False, default=False
    )
    replay_products_identity_ledger_is_serving_permit: bool = field(
        init=False, default=False
    )
    replay_products_identity_ledger_is_replacement_owner: bool = field(
        init=False, default=False
    )
    prefer_unique_substantive_section_path_is_serving_permit: bool = field(
        init=False, default=False
    )
    prefer_unique_substantive_section_path_is_replacement_owner: bool = field(
        init=False, default=False
    )
    aggregate_structural_stage_is_serving_permit: bool = field(
        init=False, default=False
    )
    aggregate_structural_stage_is_replacement_owner: bool = field(
        init=False, default=False
    )
    unique_substantive_section_path_is_serving_permit: bool = field(
        init=False, default=False
    )
    unique_substantive_section_path_is_replacement_owner: bool = field(
        init=False, default=False
    )
    aggregate_canonical_op_stage_is_serving_permit: bool = field(
        init=False, default=False
    )
    aggregate_canonical_op_stage_is_replacement_owner: bool = field(
        init=False, default=False
    )
    snapshot_op_source_is_serving_permit: bool = field(
        init=False, default=False
    )
    snapshot_op_id_is_replacement_owner: bool = field(
        init=False, default=False
    )
    snapshot_section_los_for_identity_is_serving_permit: bool = field(
        init=False, default=False
    )
    snapshot_child_evidence_hash_is_replacement_owner: bool = field(
        init=False, default=False
    )
    prefer_live_fold_section_snapshot_is_serving_permit: bool = field(
        init=False, default=False
    )
    prefer_live_fold_section_snapshot_is_replacement_owner: bool = field(
        init=False, default=False
    )
    finland_timeline_safe_ops_is_serving_permit: bool = field(
        init=False, default=False
    )
    finland_timeline_safe_ops_is_replacement_owner: bool = field(
        init=False, default=False
    )
    snapshot_path_tuple_for_dedup_is_serving_permit: bool = field(
        init=False, default=False
    )
    snapshot_path_tuple_for_dedup_is_replacement_owner: bool = field(
        init=False, default=False
    )
    fi_label_norm_is_serving_permit: bool = field(
        init=False, default=False
    )
    fi_label_norm_is_replacement_owner: bool = field(
        init=False, default=False
    )
    fi_slot_identity_norm_is_serving_permit: bool = field(
        init=False, default=False
    )
    fi_slot_identity_norm_is_replacement_owner: bool = field(
        init=False, default=False
    )
    container_child_snapshot_op_id_is_serving_permit: bool = field(
        init=False, default=False
    )
    section_child_snapshot_op_id_is_replacement_owner: bool = field(
        init=False, default=False
    )
    complete_snapshot_owner_is_serving_permit: bool = field(
        init=False, default=False
    )
    sparse_overlay_snapshot_is_replacement_owner: bool = field(
        init=False, default=False
    )
    named_snapshot_ownership_is_serving_permit: bool = field(
        init=False, default=False
    )
    inherit_parent_snapshot_ownership_is_replacement_owner: bool = field(
        init=False, default=False
    )
    stamp_exact_section_snapshot_payload_is_serving_permit: bool = field(
        init=False, default=False
    )
    stamp_complete_snapshot_owner_is_replacement_owner: bool = field(
        init=False, default=False
    )
    normalize_snapshot_item_label_is_serving_permit: bool = field(
        init=False, default=False
    )
    section_snapshot_identity_is_replacement_owner: bool = field(
        init=False, default=False
    )
    record_unresolved_snapshot_child_candidate_is_serving_permit: bool = field(
        init=False, default=False
    )
    add_section_snapshots_to_index_is_replacement_owner: bool = field(
        init=False, default=False
    )
    prior_non_temporary_section_snapshot_payload_is_serving_permit: bool = field(
        init=False, default=False
    )
    latest_section_snapshot_payload_is_replacement_owner: bool = field(
        init=False, default=False
    )
    committed_exact_whole_section_history_row_is_serving_permit: bool = field(
        init=False, default=False
    )
    valid_committed_history_source_is_replacement_owner: bool = field(
        init=False, default=False
    )
    committed_exact_subsection_history_row_is_serving_permit: bool = field(
        init=False, default=False
    )
    previous_section_snapshot_payload_is_replacement_owner: bool = field(
        init=False, default=False
    )
    expired_temporary_section_merge_base_is_serving_permit: bool = field(
        init=False, default=False
    )
    expired_temporary_section_merge_base_rebase_info_is_replacement_owner: bool = field(
        init=False, default=False
    )
    expired_temporary_subsection_slot_can_be_consumed_is_serving_permit: bool = field(
        init=False, default=False
    )
    append_snapshot_child_origin_unresolved_pathology_is_replacement_owner: bool = field(
        init=False, default=False
    )
    op_source_for_merge_base_is_serving_permit: bool = field(
        init=False, default=False
    )
    base_provision_index_for_replay_history_is_replacement_owner: bool = field(
        init=False, default=False
    )
    base_target_exists_for_replay_history_is_serving_permit: bool = field(
        init=False, default=False
    )
    section_node_from_base_ir_is_replacement_owner: bool = field(
        init=False, default=False
    )
    base_node_cache_for_replay_history_is_serving_permit: bool = field(
        init=False, default=False
    )
    subsection_node_from_base_ir_is_replacement_owner: bool = field(
        init=False, default=False
    )
    prior_paragraph_labels_for_subsection_paths_is_serving_permit: bool = field(
        init=False, default=False
    )
    add_prior_paragraph_label_events_to_index_is_replacement_owner: bool = field(
        init=False, default=False
    )
    timeline_target_exists_is_serving_permit: bool = field(
        init=False, default=False
    )
    timeline_exact_target_exists_in_history_is_replacement_owner: bool = field(
        init=False, default=False
    )
    latest_target_op_for_path_is_serving_permit: bool = field(
        init=False, default=False
    )
    record_payload_descendant_paths_is_replacement_owner: bool = field(
        init=False, default=False
    )
    timeline_payload_target_exists_in_history_is_serving_permit: bool = field(
        init=False, default=False
    )
    container_replace_prior_child_paths_is_replacement_owner: bool = field(
        init=False, default=False
    )
    group_has_item_scoped_snapshot_mutations_is_serving_permit: bool = field(
        init=False, default=False
    )
    group_has_descendant_scoped_snapshot_mutations_is_replacement_owner: bool = field(
        init=False, default=False
    )
    normalized_snapshot_text_len_is_serving_permit: bool = field(
        init=False, default=False
    )
    payload_has_in_place_merge_child_is_replacement_owner: bool = field(
        init=False, default=False
    )
    section_payload_is_missing_descendant_insert_is_serving_permit: bool = field(
        init=False, default=False
    )
    payload_has_heading_body_subsection_split_is_replacement_owner: bool = field(
        init=False, default=False
    )
    payload_contains_relative_target_is_serving_permit: bool = field(
        init=False, default=False
    )
    resolved_destination_path_for_rop_is_replacement_owner: bool = field(
        init=False, default=False
    )
    rebased_sparse_subsection_surface_exact_is_serving_permit: bool = field(
        init=False, default=False
    )
    emit_section_snapshot_is_replacement_owner: bool = field(
        init=False, default=False
    )
    has_exact_post_repeal_item_shift_is_serving_permit: bool = field(
        init=False, default=False
    )
    exact_post_repeal_item_shift_authority_is_replacement_owner: bool = field(
        init=False, default=False
    )
    validate_section_source_descendant_scope_is_serving_permit: bool = field(
        init=False, default=False
    )
    legacy_target_section_for_scope_is_replacement_owner: bool = field(
        init=False, default=False
    )
    legacy_target_special_for_scope_is_serving_permit: bool = field(
        init=False, default=False
    )
    container_kind_for_name_is_replacement_owner: bool = field(
        init=False, default=False
    )
    paragraph_label_prefix_re_is_serving_permit: bool = field(
        init=False, default=False
    )
    paragraph_label_prefix_re_is_replacement_owner: bool = field(
        init=False, default=False
    )
    resolve_parallel_container_path_is_serving_permit: bool = field(
        init=False, default=False
    )
    find_insert_parent_path_is_replacement_owner: bool = field(
        init=False, default=False
    )
    find_chapter_insert_parent_path_is_serving_permit: bool = field(
        init=False, default=False
    )
    build_subsection_override_map_is_replacement_owner: bool = field(
        init=False, default=False
    )
    build_subsection_slot_assignment_is_serving_permit: bool = field(
        init=False, default=False
    )
    build_subsection_slot_assignment_is_replacement_owner: bool = field(
        init=False, default=False
    )
    payload_normalize_slot_assignment_is_serving_permit: bool = field(
        init=False, default=False
    )
    payload_normalize_override_map_is_replacement_owner: bool = field(
        init=False, default=False
    )
    payload_normalize_empty_slot_assignment_is_serving_permit: bool = field(
        init=False, default=False
    )
    payload_normalize_assign_slots_is_replacement_owner: bool = field(
        init=False, default=False
    )
    collect_subsection_slot_inputs_is_serving_permit: bool = field(
        init=False, default=False
    )
    detect_fallback_order_mismatches_is_replacement_owner: bool = field(
        init=False, default=False
    )
    attach_terminal_section_omission_is_serving_permit: bool = field(
        init=False, default=False
    )
    drop_item_replaces_missing_from_sparse_is_replacement_owner: bool = field(
        init=False, default=False
    )
    mixed_sparse_slot_cross_paragraph_bindings_is_serving_permit: bool = field(
        init=False, default=False
    )
    split_mixed_sparse_slot_cross_paragraph_payloads_is_replacement_owner: bool = field(
        init=False, default=False
    )
    record_duplicate_item_slot_bindings_is_serving_permit: bool = field(
        init=False, default=False
    )
    elaborate_sparse_subsection_payload_is_replacement_owner: bool = field(
        init=False, default=False
    )
    row_anchor_is_serving_permit: bool = field(init=False, default=False)
    paragraph_text_row_anchor_is_replacement_owner: bool = field(
        init=False, default=False
    )
    match_live_row_anchor_is_serving_permit: bool = field(
        init=False, default=False
    )
    match_amendment_row_anchor_is_replacement_owner: bool = field(
        init=False, default=False
    )
    single_subsection_row_table_is_serving_permit: bool = field(
        init=False, default=False
    )
    single_subsection_paragraph_row_list_is_replacement_owner: bool = field(
        init=False, default=False
    )
    strip_table_header_prefix_is_serving_permit: bool = field(
        init=False, default=False
    )
    table_row_cell_texts_is_replacement_owner: bool = field(
        init=False, default=False
    )
    section_province_table_is_serving_permit: bool = field(
        init=False, default=False
    )
    province_anchor_from_header_is_replacement_owner: bool = field(
        init=False, default=False
    )
    layout_province_table_is_serving_permit: bool = field(
        init=False, default=False
    )
    merge_province_table_rows_is_replacement_owner: bool = field(
        init=False, default=False
    )
    replace_section_table_rows_is_serving_permit: bool = field(
        init=False, default=False
    )
    rewrite_named_row_province_table_is_replacement_owner: bool = field(
        init=False, default=False
    )
    rewrite_named_row_table_replaces_is_serving_permit: bool = field(
        init=False, default=False
    )
    rewrite_partial_whole_section_table_is_replacement_owner: bool = field(
        init=False, default=False
    )
    rewrite_internal_ordered_list_inserts_is_serving_permit: bool = field(
        init=False, default=False
    )
    infer_ordered_list_insert_targets_is_replacement_owner: bool = field(
        init=False, default=False
    )
    source_targets_internal_ordered_list_is_serving_permit: bool = field(
        init=False, default=False
    )
    sparse_internal_list_payload_slots_is_replacement_owner: bool = field(
        init=False, default=False
    )
    rewrite_named_row_table_repeals_is_serving_permit: bool = field(
        init=False, default=False
    )
    detect_sparse_subsection_tail_preservation_risk_is_replacement_owner: bool = field(
        init=False, default=False
    )
    internal_ordered_list_source_op_id_is_serving_permit: bool = field(
        init=False, default=False
    )
    internal_ordered_list_member_op_id_is_replacement_owner: bool = field(
        init=False, default=False
    )
    ordered_list_key_is_serving_permit: bool = field(init=False, default=False)
    ordered_list_key_is_replacement_owner: bool = field(
        init=False, default=False
    )
    single_live_subsection_with_list_window_is_serving_permit: bool = field(
        init=False, default=False
    )
    single_live_subsection_with_list_window_is_replacement_owner: bool = field(
        init=False, default=False
    )
    elaborate_payload_against_live_is_serving_permit: bool = field(
        init=False, default=False
    )
    group_payload_normalization_result_is_replacement_owner: bool = field(
        init=False, default=False
    )
    prepare_payload_surface_is_serving_permit: bool = field(
        init=False, default=False
    )
    payload_elaboration_projection_from_group_result_is_replacement_owner: bool = field(
        init=False, default=False
    )
    collapse_intro_list_subsections_is_serving_permit: bool = field(
        init=False, default=False
    )
    align_sparse_omission_subsections_is_replacement_owner: bool = field(
        init=False, default=False
    )
    normalize_item_like_target_is_serving_permit: bool = field(
        init=False, default=False
    )
    prune_container_payload_sections_is_replacement_owner: bool = field(
        init=False, default=False
    )
    fold_intro_list_continuation_is_serving_permit: bool = field(
        init=False, default=False
    )
    split_fused_restarted_subsection_is_replacement_owner: bool = field(
        init=False, default=False
    )
    split_flattened_insert_subsection_tail_is_serving_permit: bool = field(
        init=False, default=False
    )
    fold_single_insert_subsection_list_tail_is_replacement_owner: bool = field(
        init=False, default=False
    )
    fold_split_target_subsection_intro_list_tail_is_serving_permit: bool = field(
        init=False, default=False
    )
    fold_multi_target_subsection_list_wrapups_is_replacement_owner: bool = field(
        init=False, default=False
    )
    split_final_list_item_trailing_subsection_is_serving_permit: bool = field(
        init=False, default=False
    )
    fold_split_omission_subsection_prefix_is_replacement_owner: bool = field(
        init=False, default=False
    )
    prune_carried_subsections_outside_single_target_is_serving_permit: bool = field(
        init=False, default=False
    )
    fold_continuation_row_subsections_is_replacement_owner: bool = field(
        init=False, default=False
    )
    fold_text_table_row_subsections_is_serving_permit: bool = field(
        init=False, default=False
    )
    is_text_table_row_subsection_is_replacement_owner: bool = field(
        init=False, default=False
    )
    container_payload_section_child_path_is_serving_permit: bool = field(
        init=False, default=False
    )
    container_payload_section_child_paths_is_replacement_owner: bool = field(
        init=False, default=False
    )
    container_pruning_is_expected_heading_only_is_serving_permit: bool = field(
        init=False, default=False
    )
    split_historical_top_level_kohta_payload_is_replacement_owner: bool = field(
        init=False, default=False
    )
    container_pruning_is_expected_frontend_split_is_serving_permit: bool = field(
        init=False, default=False
    )
    has_historical_top_level_kohta_subsection_ops_is_replacement_owner: bool = field(
        init=False, default=False
    )
    rebase_item_targets_to_sparse_slot_labels_is_serving_permit: bool = field(
        init=False, default=False
    )
    rebase_numbered_table_offset_targets_is_replacement_owner: bool = field(
        init=False, default=False
    )
    rebase_sparse_stale_predecessor_replace_is_serving_permit: bool = field(
        init=False, default=False
    )
    rebase_duplicate_target_shifted_replace_is_replacement_owner: bool = field(
        init=False, default=False
    )
    rebase_replaced_renumber_sources_is_serving_permit: bool = field(
        init=False, default=False
    )
    expand_post_omission_tail_insert_is_replacement_owner: bool = field(
        init=False, default=False
    )
    split_sparse_omission_single_subsection_is_serving_permit: bool = field(
        init=False, default=False
    )
    split_single_target_subsection_carried_live_tail_is_replacement_owner: bool = field(
        init=False, default=False
    )
    drop_redundant_item_ops_claimed_by_sparse_slot_is_serving_permit: bool = field(
        init=False, default=False
    )
    drop_redundant_item_ops_claimed_by_sparse_slot_is_replacement_owner: bool = field(
        init=False, default=False
    )
    assign_duplicate_target_slot_ops_is_serving_permit: bool = field(
        init=False, default=False
    )
    assign_insert_before_moved_same_target_slot_ops_is_replacement_owner: bool = field(
        init=False, default=False
    )
    assign_multi_paragraph_item_slot_ops_is_serving_permit: bool = field(
        init=False, default=False
    )
    assign_same_target_item_slot_bundles_is_replacement_owner: bool = field(
        init=False, default=False
    )
    assign_unlabeled_table_item_row_ops_is_serving_permit: bool = field(
        init=False, default=False
    )
    assign_item_matched_slot_ops_is_replacement_owner: bool = field(
        init=False, default=False
    )
    assign_shared_sparse_item_slot_ops_is_serving_permit: bool = field(
        init=False, default=False
    )
    assign_dense_local_target_groups_is_replacement_owner: bool = field(
        init=False, default=False
    )
    assign_dense_local_slot_ops_is_serving_permit: bool = field(
        init=False, default=False
    )
    assign_original_sparse_label_slot_ops_is_replacement_owner: bool = field(
        init=False, default=False
    )
    assign_lettered_sparse_slot_ops_is_serving_permit: bool = field(
        init=False, default=False
    )
    assign_exact_plain_slot_ops_is_replacement_owner: bool = field(
        init=False, default=False
    )
    assign_numbered_table_offset_slot_ops_is_serving_permit: bool = field(
        init=False, default=False
    )
    assign_numbered_table_companion_slot_ops_is_replacement_owner: bool = field(
        init=False, default=False
    )
    assign_fallback_plain_slot_ops_is_serving_permit: bool = field(
        init=False, default=False
    )
    should_bind_lone_insert_to_trailing_slot_is_replacement_owner: bool = field(
        init=False, default=False
    )
    plain_target_is_inadmissible_for_positional_fallback_is_serving_permit: bool = field(
        init=False, default=False
    )
    assign_item_prefix_slot_ops_is_replacement_owner: bool = field(
        init=False, default=False
    )
    assign_highest_insert_slot_op_is_serving_permit: bool = field(
        init=False, default=False
    )
    assign_intro_slot_ops_is_replacement_owner: bool = field(
        init=False, default=False
    )
    assign_remaining_insert_slot_ops_is_serving_permit: bool = field(
        init=False, default=False
    )
    destination_subsection_label_for_renumber_is_replacement_owner: bool = field(
        init=False, default=False
    )
    renumber_consumes_source_payload_is_serving_permit: bool = field(
        init=False, default=False
    )
    assign_renumber_destination_slot_ops_is_replacement_owner: bool = field(
        init=False, default=False
    )
    normalize_assigned_intro_subparagraphs_is_serving_permit: bool = field(
        init=False, default=False
    )
    normalize_assigned_intro_subparagraphs_is_replacement_owner: bool = field(
        init=False, default=False
    )
    single_plain_insert_sparse_payload_is_self_contained_is_serving_permit: bool = field(
        init=False, default=False
    )
    prepare_sparse_subsection_payload_ir_is_replacement_owner: bool = field(
        init=False, default=False
    )
    flattened_list_row_from_text_is_serving_permit: bool = field(
        init=False, default=False
    )
    flattened_list_rows_from_subsection_ir_is_replacement_owner: bool = field(
        init=False, default=False
    )
    collapse_flattened_list_rows_is_serving_permit: bool = field(
        init=False, default=False
    )
    normalize_heading_tagged_subsection_payload_is_replacement_owner: bool = field(
        init=False, default=False
    )
    with_payload_normalization_rule_is_serving_permit: bool = field(
        init=False, default=False
    )
    normalize_leading_subsection_heading_payload_is_replacement_owner: bool = field(
        init=False, default=False
    )
    plain_content_only_subsection_text_is_serving_permit: bool = field(
        init=False, default=False
    )
    looks_like_orphan_section_heading_text_is_replacement_owner: bool = field(
        init=False, default=False
    )
    plain_content_only_subsection_has_inline_markup_is_serving_permit: bool = field(
        init=False, default=False
    )
    looks_like_body_subsection_text_is_replacement_owner: bool = field(
        init=False, default=False
    )
    flattened_list_row_from_subsection_ir_is_serving_permit: bool = field(
        init=False, default=False
    )
    paragraph_from_flattened_list_row_is_replacement_owner: bool = field(
        init=False, default=False
    )
    subparagraph_from_flattened_list_row_is_serving_permit: bool = field(
        init=False, default=False
    )
    collapse_flattened_list_rows_after_existing_paragraphs_is_replacement_owner: bool = field(
        init=False, default=False
    )
    append_subparagraph_to_paragraph_is_serving_permit: bool = field(
        init=False, default=False
    )
    append_tail_to_single_item_subsection_is_replacement_owner: bool = field(
        init=False, default=False
    )
    single_item_tail_paragraph_label_is_serving_permit: bool = field(
        init=False, default=False
    )
    single_item_tail_matches_explicit_target_is_replacement_owner: bool = field(
        init=False, default=False
    )
    is_intro_single_item_subsection_ir_is_serving_permit: bool = field(
        init=False, default=False
    )
    subsection_numbered_paragraph_labels_is_replacement_owner: bool = field(
        init=False, default=False
    )
    has_numbered_paragraph_sequence_is_serving_permit: bool = field(
        init=False, default=False
    )
    content_only_non_item_subsection_text_is_replacement_owner: bool = field(
        init=False, default=False
    )
    split_detached_sentence_from_final_list_item_is_serving_permit: bool = field(
        init=False, default=False
    )
    last_numbered_paragraph_content_child_is_replacement_owner: bool = field(
        init=False, default=False
    )
    shift_subsection_label_is_serving_permit: bool = field(
        init=False, default=False
    )
    shift_subsection_label_is_replacement_owner: bool = field(
        init=False, default=False
    )
    is_intro_list_subsection_ir_is_serving_permit: bool = field(
        init=False, default=False
    )
    is_intro_list_subsection_ir_is_replacement_owner: bool = field(
        init=False, default=False
    )
    looks_like_text_table_row_is_serving_permit: bool = field(
        init=False, default=False
    )
    content_only_subsection_text_is_replacement_owner: bool = field(
        init=False, default=False
    )
    table_rows_from_content_only_subsection_is_serving_permit: bool = field(
        init=False, default=False
    )
    item_table_row_payload_subsection_is_replacement_owner: bool = field(
        init=False, default=False
    )
    merge_sparse_plain_subsection_shell_continuations_is_serving_permit: bool = field(
        init=False, default=False
    )
    merge_sparse_plain_subsection_shell_continuations_is_replacement_owner: bool = field(
        init=False, default=False
    )
    contains_omission_node_is_serving_permit: bool = field(
        init=False, default=False
    )
    normalize_exact_subsection_terminal_omission_is_replacement_owner: bool = field(
        init=False, default=False
    )
    classify_payload_completeness_is_serving_permit: bool = field(
        init=False, default=False
    )
    classify_payload_completeness_is_replacement_owner: bool = field(
        init=False, default=False
    )
    unsupported_payload_rejected_ops_is_serving_permit: bool = field(
        init=False, default=False
    )
    unsupported_payload_rejected_ops_is_replacement_owner: bool = field(
        init=False, default=False
    )

    def __post_init__(self) -> None:
        if type(self.detail) is not str or not self.detail.strip() or len(self.detail) > 400:
            raise ValueError("cutover detail must be non-empty text of at most 400 characters")
        object.__setattr__(self, "releases_serving", False)
        object.__setattr__(self, "authorizes_mutation", False)
        object.__setattr__(self, "branch_root_proved", False)
        object.__setattr__(self, "transaction_root_proved", False)
        object.__setattr__(self, "after_state_root_proved", False)
        object.__setattr__(self, "provision_timeline_releases_serving", False)
        object.__setattr__(self, "materialize_pit_releases_serving", False)
        object.__setattr__(self, "generic_phase_result_releases_serving", False)
        object.__setattr__(
            self, "unrelated_resolved_op_families_release_serving", False
        )
        object.__setattr__(
            self, "predecessor_reads_deleted_releases_serving", False
        )
        object.__setattr__(self, "sequential_writes_are_atomic", False)
        object.__setattr__(self, "atomic_pair_releases_serving", False)
        object.__setattr__(
            self, "apply_outcome_consistency_releases_serving", False
        )
        object.__setattr__(self, "consistent_releases_serving", False)
        object.__setattr__(self, "replay_result_releases_serving", False)
        object.__setattr__(self, "replay_products_releases_serving", False)
        object.__setattr__(self, "generic_phase_result_is_serving_permit", False)
        object.__setattr__(
            self, "unrelated_resolved_op_families_are_serving_permit", False
        )
        object.__setattr__(
            self, "certificate_clean_claim_releases_serving", False
        )
        object.__setattr__(self, "transition_account_totality_proved", False)
        object.__setattr__(
            self, "transition_account_totality_releases_serving", False
        )
        object.__setattr__(self, "compile_facade_releases_serving", False)
        object.__setattr__(self, "compile_facade_is_replacement_owner", False)
        object.__setattr__(self, "stage_result_releases_serving", False)
        object.__setattr__(self, "stage_result_is_replacement_owner", False)
        object.__setattr__(self, "replay_xml_is_serving_permit", False)
        object.__setattr__(self, "provision_timeline_is_serving_permit", False)
        object.__setattr__(self, "materialize_pit_ex_is_serving_permit", False)
        object.__setattr__(self, "compile_timelines_is_serving_permit", False)
        object.__setattr__(self, "compile_timelines_ex_is_serving_permit", False)
        object.__setattr__(self, "route_live_is_serving_permit", False)
        object.__setattr__(self, "route_live_releases_serving", False)
        object.__setattr__(self, "replay_run_account_is_serving_permit", False)
        object.__setattr__(self, "replay_run_complete_is_serving_permit", False)
        object.__setattr__(self, "cnf_replay_dossier_is_serving_permit", False)
        object.__setattr__(
            self, "cnf_replay_dossier_is_replacement_owner", False
        )
        object.__setattr__(
            self, "source_history_qualification_is_serving_permit", False
        )
        object.__setattr__(
            self, "source_history_qualification_releases_serving", False
        )
        object.__setattr__(self, "source_compilation_is_serving_permit", False)
        object.__setattr__(
            self, "source_compilation_is_replacement_owner", False
        )
        object.__setattr__(self, "cnf_owner_frontier_is_serving_permit", False)
        object.__setattr__(
            self, "cnf_owner_frontier_is_replacement_owner", False
        )
        object.__setattr__(self, "source_read_result_is_serving_permit", False)
        object.__setattr__(
            self, "source_read_result_is_replacement_owner", False
        )
        object.__setattr__(self, "write_receipts_are_serving_permit", False)
        object.__setattr__(self, "write_receipts_release_serving", False)
        object.__setattr__(self, "oracle_selector_info_is_serving_permit", False)
        object.__setattr__(
            self, "oracle_selector_info_is_replacement_owner", False
        )
        object.__setattr__(self, "identity_ledger_is_serving_permit", False)
        object.__setattr__(
            self, "identity_ledger_is_replacement_owner", False
        )
        object.__setattr__(self, "temporal_events_are_serving_permit", False)
        object.__setattr__(
            self, "temporal_events_are_replacement_owner", False
        )
        object.__setattr__(
            self, "amendment_temporal_authority_is_serving_permit", False
        )
        object.__setattr__(
            self, "amendment_temporal_authority_is_replacement_owner", False
        )
        object.__setattr__(
            self, "fixed_entry_into_force_authority_is_serving_permit", False
        )
        object.__setattr__(
            self,
            "fixed_entry_into_force_authority_is_replacement_owner",
            False,
        )
        object.__setattr__(
            self,
            "cross_source_commencement_trigger_is_serving_permit",
            False,
        )
        object.__setattr__(
            self,
            "cross_source_commencement_trigger_is_replacement_owner",
            False,
        )
        object.__setattr__(self, "activation_rule_is_serving_permit", False)
        object.__setattr__(
            self, "activation_rule_is_replacement_owner", False
        )
        object.__setattr__(
            self, "temporal_postprocessing_is_serving_permit", False
        )
        object.__setattr__(
            self, "temporal_postprocessing_is_replacement_owner", False
        )
        object.__setattr__(
            self, "effect_lifecycle_override_is_serving_permit", False
        )
        object.__setattr__(
            self, "effect_lifecycle_override_is_replacement_owner", False
        )
        object.__setattr__(
            self, "section_expiry_override_is_serving_permit", False
        )
        object.__setattr__(
            self, "section_expiry_override_is_replacement_owner", False
        )
        object.__setattr__(
            self, "primary_timeline_ownership_is_serving_permit", False
        )
        object.__setattr__(
            self, "primary_timeline_ownership_is_replacement_owner", False
        )
        object.__setattr__(self, "source_anchor_is_serving_permit", False)
        object.__setattr__(self, "source_anchor_is_replacement_owner", False)
        object.__setattr__(
            self, "amendment_op_id_account_is_serving_permit", False
        )
        object.__setattr__(
            self, "amendment_op_id_account_is_replacement_owner", False
        )
        object.__setattr__(
            self,
            "excluded_target_state_commencement_is_serving_permit",
            False,
        )
        object.__setattr__(
            self,
            "excluded_target_state_commencement_is_replacement_owner",
            False,
        )
        object.__setattr__(
            self, "source_bundle_admission_is_serving_permit", False
        )
        object.__setattr__(
            self, "source_bundle_admission_is_replacement_owner", False
        )
        object.__setattr__(
            self,
            "cross_act_commencement_candidate_is_serving_permit",
            False,
        )
        object.__setattr__(
            self,
            "cross_act_commencement_disposition_is_serving_permit",
            False,
        )
        object.__setattr__(
            self, "cross_act_commencement_is_replacement_owner", False
        )
        object.__setattr__(
            self,
            "fold_timeline_authority_residuals_are_serving_permit",
            False,
        )
        object.__setattr__(
            self, "fold_timeline_authority_is_replacement_owner", False
        )
        object.__setattr__(
            self, "serving_write_withheld_false_is_serving_permit", False
        )
        object.__setattr__(
            self, "serving_write_withheld_false_is_portable_permit", False
        )
        object.__setattr__(
            self, "cutover_completeness_releases_serving", False
        )
        object.__setattr__(
            self, "cutover_completeness_is_serving_permit", False
        )
        object.__setattr__(self, "source_effects_are_serving_permit", False)
        object.__setattr__(
            self, "source_effects_are_replacement_owner", False
        )
        object.__setattr__(
            self, "effect_lifecycle_events_are_serving_permit", False
        )
        object.__setattr__(
            self, "effect_lifecycle_events_are_replacement_owner", False
        )
        object.__setattr__(
            self, "amendment_transaction_rollback_is_serving_permit", False
        )
        object.__setattr__(
            self,
            "amendment_transaction_rollback_is_replacement_owner",
            False,
        )
        object.__setattr__(
            self, "fold_timeline_authority_audit_is_serving_permit", False
        )
        object.__setattr__(
            self,
            "fold_timeline_authority_audit_is_replacement_owner",
            False,
        )
        object.__setattr__(self, "statute_graph_is_serving_permit", False)
        object.__setattr__(self, "statute_graph_is_replacement_owner", False)
        object.__setattr__(self, "post_pit_projection_is_serving_permit", False)
        object.__setattr__(
            self, "post_pit_projection_is_replacement_owner", False
        )
        object.__setattr__(self, "unproved_roots_are_serving_permit", False)
        object.__setattr__(
            self, "unproved_roots_are_replacement_owner", False
        )
        object.__setattr__(
            self, "compile_phase_result_is_replacement_owner", False
        )
        object.__setattr__(
            self, "compile_phase_result_is_serving_owner", False
        )
        object.__setattr__(
            self, "source_adjudication_is_serving_permit", False
        )
        object.__setattr__(
            self, "source_adjudication_is_replacement_owner", False
        )
        object.__setattr__(
            self, "replay_metadata_sink_is_serving_permit", False
        )
        object.__setattr__(
            self, "replay_metadata_sink_is_replacement_owner", False
        )
        object.__setattr__(self, "effect_relations_are_serving_permit", False)
        object.__setattr__(
            self, "effect_relations_are_replacement_owner", False
        )
        object.__setattr__(
            self, "expression_source_pair_is_serving_permit", False
        )
        object.__setattr__(
            self, "expression_source_pair_is_replacement_owner", False
        )
        object.__setattr__(
            self, "expression_payload_source_ir_is_serving_permit", False
        )
        object.__setattr__(
            self, "expression_payload_source_ir_is_replacement_owner", False
        )
        object.__setattr__(
            self, "absence_admission_context_is_serving_permit", False
        )
        object.__setattr__(
            self, "absence_admission_context_is_replacement_owner", False
        )
        object.__setattr__(
            self, "fi_sv_effect_terminal_is_serving_permit", False
        )
        object.__setattr__(
            self, "fi_sv_effect_terminal_is_replacement_owner", False
        )
        object.__setattr__(
            self, "materialization_coverage_is_serving_permit", False
        )
        object.__setattr__(
            self, "materialization_coverage_is_replacement_owner", False
        )
        object.__setattr__(self, "replay_fold_state_is_serving_permit", False)
        object.__setattr__(
            self, "replay_fold_state_is_replacement_owner", False
        )
        object.__setattr__(self, "materialized_state_is_serving_permit", False)
        object.__setattr__(
            self, "materialized_state_is_replacement_owner", False
        )
        object.__setattr__(
            self, "migration_event_stream_is_serving_permit", False
        )
        object.__setattr__(
            self, "migration_event_stream_is_replacement_owner", False
        )
        object.__setattr__(self, "statute_context_is_serving_permit", False)
        object.__setattr__(
            self, "statute_context_is_replacement_owner", False
        )
        object.__setattr__(
            self, "work_identity_binding_is_serving_permit", False
        )
        object.__setattr__(
            self, "work_identity_binding_is_replacement_owner", False
        )
        object.__setattr__(
            self, "replay_result_tree_is_serving_permit", False
        )
        object.__setattr__(
            self, "replay_result_tree_is_replacement_owner", False
        )
        object.__setattr__(self, "serialize_text_is_serving_permit", False)
        object.__setattr__(
            self, "serialize_text_is_replacement_owner", False
        )
        object.__setattr__(
            self, "replay_result_ir_is_serving_permit", False
        )
        object.__setattr__(
            self, "replay_result_ir_is_replacement_owner", False
        )
        object.__setattr__(
            self, "attachment_supplements_are_serving_permit", False
        )
        object.__setattr__(
            self, "attachment_supplements_are_replacement_owner", False
        )
        object.__setattr__(
            self,
            "source_revision_physical_occurrences_are_serving_permit",
            False,
        )
        object.__setattr__(
            self,
            "source_revision_physical_occurrences_are_replacement_owner",
            False,
        )
        object.__setattr__(
            self, "source_normalization_facts_are_serving_permit", False
        )
        object.__setattr__(
            self, "source_normalization_facts_are_replacement_owner", False
        )
        object.__setattr__(self, "ingest_metadata_is_serving_permit", False)
        object.__setattr__(
            self, "ingest_metadata_is_replacement_owner", False
        )
        object.__setattr__(
            self, "projection_rows_are_serving_permit", False
        )
        object.__setattr__(
            self, "projection_rows_are_replacement_owner", False
        )
        object.__setattr__(
            self, "replay_result_find_section_is_serving_permit", False
        )
        object.__setattr__(
            self, "replay_result_find_section_is_replacement_owner", False
        )
        object.__setattr__(
            self, "indexed_tree_snapshot_is_serving_permit", False
        )
        object.__setattr__(
            self, "indexed_tree_snapshot_is_replacement_owner", False
        )
        object.__setattr__(
            self, "replay_state_index_is_serving_permit", False
        )
        object.__setattr__(
            self, "replay_state_index_is_replacement_owner", False
        )
        object.__setattr__(
            self, "replay_result_identity_is_serving_permit", False
        )
        object.__setattr__(
            self, "replay_result_identity_is_replacement_owner", False
        )
        object.__setattr__(
            self, "replay_state_lookups_are_serving_permit", False
        )
        object.__setattr__(
            self, "replay_state_lookups_are_replacement_owner", False
        )
        object.__setattr__(
            self, "replay_result_materialization_spec_is_serving_permit", False
        )
        object.__setattr__(
            self,
            "replay_result_materialization_spec_is_replacement_owner",
            False,
        )
        object.__setattr__(
            self, "replay_state_find_section_path_is_serving_permit", False
        )
        object.__setattr__(
            self, "replay_state_find_section_path_is_replacement_owner", False
        )
        object.__setattr__(
            self, "materialized_timeline_population_is_serving_permit", False
        )
        object.__setattr__(
            self,
            "materialized_timeline_population_is_replacement_owner",
            False,
        )
        object.__setattr__(
            self, "replay_state_indexed_lookup_is_serving_permit", False
        )
        object.__setattr__(
            self, "replay_state_indexed_find_all_is_replacement_owner", False
        )
        object.__setattr__(
            self, "replay_result_timelines_is_serving_permit", False
        )
        object.__setattr__(
            self, "replay_result_timelines_is_replacement_owner", False
        )
        object.__setattr__(
            self,
            "replay_state_duplicate_section_labels_is_serving_permit",
            False,
        )
        object.__setattr__(
            self,
            "replay_state_duplicate_section_labels_is_replacement_owner",
            False,
        )
        object.__setattr__(
            self, "replay_result_materialization_stage_is_serving_permit", False
        )
        object.__setattr__(
            self,
            "replay_result_materialization_stage_is_replacement_owner",
            False,
        )
        object.__setattr__(
            self, "replay_state_snapshot_rev_is_serving_permit", False
        )
        object.__setattr__(
            self, "replay_state_revision_is_replacement_owner", False
        )
        object.__setattr__(
            self, "replay_result_structural_stage_is_serving_permit", False
        )
        object.__setattr__(
            self, "replay_result_structural_stage_is_replacement_owner", False
        )
        object.__setattr__(
            self, "replay_result_canonical_op_stage_is_serving_permit", False
        )
        object.__setattr__(
            self, "replay_result_canonical_op_stage_is_replacement_owner", False
        )
        object.__setattr__(
            self, "apply_outcome_consistency_is_serving_permit", False
        )
        object.__setattr__(
            self, "apply_outcome_consistency_is_replacement_owner", False
        )
        object.__setattr__(self, "strict_assessment_is_serving_permit", False)
        object.__setattr__(
            self, "strict_assessment_is_replacement_owner", False
        )
        object.__setattr__(
            self, "strict_execution_assessment_is_serving_permit", False
        )
        object.__setattr__(
            self, "strict_execution_assessment_is_replacement_owner", False
        )
        object.__setattr__(
            self, "replay_result_findings_is_serving_permit", False
        )
        object.__setattr__(
            self, "replay_result_findings_is_replacement_owner", False
        )
        object.__setattr__(
            self, "replay_state_section_path_cache_is_serving_permit", False
        )
        object.__setattr__(
            self, "replay_state_resolve_cache_is_serving_permit", False
        )
        object.__setattr__(
            self, "replay_result_products_is_serving_permit", False
        )
        object.__setattr__(
            self, "replay_result_products_is_replacement_owner", False
        )
        object.__setattr__(self, "replay_state_ir_is_serving_permit", False)
        object.__setattr__(self, "replay_state_ir_is_replacement_owner", False)
        object.__setattr__(
            self, "run_component_account_is_serving_permit", False
        )
        object.__setattr__(
            self, "run_component_account_is_replacement_owner", False
        )
        object.__setattr__(self, "replay_run_subject_is_serving_permit", False)
        object.__setattr__(
            self, "replay_run_subject_is_replacement_owner", False
        )
        object.__setattr__(
            self, "component_coverage_certificate_is_serving_permit", False
        )
        object.__setattr__(
            self, "component_coverage_certificate_is_replacement_owner", False
        )
        object.__setattr__(self, "replay_run_status_is_serving_permit", False)
        object.__setattr__(
            self, "replay_run_status_is_replacement_owner", False
        )
        object.__setattr__(
            self, "replay_component_status_is_serving_permit", False
        )
        object.__setattr__(
            self, "replay_component_status_is_replacement_owner", False
        )
        object.__setattr__(
            self, "replay_run_component_is_serving_permit", False
        )
        object.__setattr__(
            self, "replay_run_component_is_replacement_owner", False
        )
        object.__setattr__(self, "authority_surface_is_serving_permit", False)
        object.__setattr__(
            self, "authority_surface_is_replacement_owner", False
        )
        object.__setattr__(
            self, "execution_authorization_is_serving_permit", False
        )
        object.__setattr__(
            self, "execution_authorization_is_replacement_owner", False
        )
        object.__setattr__(self, "neutral_authority_is_serving_permit", False)
        object.__setattr__(
            self, "neutral_authority_is_replacement_owner", False
        )
        object.__setattr__(
            self, "authorization_status_is_serving_permit", False
        )
        object.__setattr__(
            self, "required_proofs_are_replacement_owner", False
        )
        object.__setattr__(
            self, "authority_surface_source_admission_is_serving_permit", False
        )
        object.__setattr__(
            self,
            "authority_surface_source_admission_is_replacement_owner",
            False,
        )
        object.__setattr__(
            self, "authorization_rule_id_is_serving_permit", False
        )
        object.__setattr__(self, "owner_phase_is_replacement_owner", False)
        object.__setattr__(self, "admission_status_is_serving_permit", False)
        object.__setattr__(
            self, "admission_status_is_replacement_owner", False
        )
        object.__setattr__(self, "strict_disposition_is_serving_permit", False)
        object.__setattr__(
            self, "quirks_disposition_is_replacement_owner", False
        )
        object.__setattr__(
            self, "source_bundle_policy_id_is_serving_permit", False
        )
        object.__setattr__(
            self, "source_bundle_policy_id_is_replacement_owner", False
        )
        object.__setattr__(self, "validator_status_is_serving_permit", False)
        object.__setattr__(self, "safe_default_is_replacement_owner", False)
        object.__setattr__(self, "assertion_id_is_serving_permit", False)
        object.__setattr__(self, "source_lane_is_replacement_owner", False)
        object.__setattr__(
            self, "authorization_detail_is_serving_permit", False
        )
        object.__setattr__(
            self, "missing_attestation_kinds_is_replacement_owner", False
        )
        object.__setattr__(
            self, "blocking_attestation_ids_is_serving_permit", False
        )
        object.__setattr__(
            self, "admission_safe_default_is_replacement_owner", False
        )
        object.__setattr__(
            self, "source_bundle_admission_detail_is_serving_permit", False
        )
        object.__setattr__(
            self, "source_bundle_admission_detail_is_replacement_owner", False
        )
        object.__setattr__(
            self, "stage_result_evidence_is_serving_permit", False
        )
        object.__setattr__(
            self, "stage_result_residuals_are_replacement_owner", False
        )
        object.__setattr__(
            self, "stage_result_findings_is_serving_permit", False
        )
        object.__setattr__(
            self, "stage_result_findings_is_replacement_owner", False
        )
        object.__setattr__(
            self, "stage_result_coverage_is_serving_permit", False
        )
        object.__setattr__(
            self, "stage_result_value_is_replacement_owner", False
        )
        object.__setattr__(
            self, "has_blocking_residual_is_serving_permit", False
        )
        object.__setattr__(
            self, "has_blocking_residual_is_replacement_owner", False
        )
        object.__setattr__(self, "replay_result_state_is_serving_permit", False)
        object.__setattr__(
            self, "replay_result_state_is_replacement_owner", False
        )
        object.__setattr__(self, "find_chapter_is_serving_permit", False)
        object.__setattr__(self, "find_part_is_replacement_owner", False)
        object.__setattr__(
            self, "replay_result_materialized_state_is_serving_permit", False
        )
        object.__setattr__(
            self, "replay_result_materialized_state_is_replacement_owner", False
        )
        object.__setattr__(
            self, "replay_result_replay_fold_state_is_serving_permit", False
        )
        object.__setattr__(
            self, "replay_result_replay_fold_state_is_replacement_owner", False
        )
        object.__setattr__(self, "replay_state_with_ir_is_serving_permit", False)
        object.__setattr__(
            self, "replay_state_with_ir_is_replacement_owner", False
        )
        object.__setattr__(
            self,
            "with_replaced_provision_subtree_index_is_serving_permit",
            False,
        )
        object.__setattr__(
            self,
            "with_replaced_provision_subtree_index_is_replacement_owner",
            False,
        )
        object.__setattr__(
            self, "replay_state_replaced_subtree_index_is_serving_permit", False
        )
        object.__setattr__(
            self,
            "replay_state_replaced_subtree_index_is_replacement_owner",
            False,
        )
        object.__setattr__(
            self,
            "apply_runtime_replaced_subtree_index_is_serving_permit",
            False,
        )
        object.__setattr__(
            self,
            "apply_runtime_replaced_subtree_index_is_replacement_owner",
            False,
        )
        object.__setattr__(
            self,
            "apply_runtime_preserved_provision_index_is_serving_permit",
            False,
        )
        object.__setattr__(
            self,
            "apply_runtime_preserved_provision_index_is_replacement_owner",
            False,
        )
        object.__setattr__(self, "same_norm_label_is_serving_permit", False)
        object.__setattr__(self, "same_norm_label_is_replacement_owner", False)
        object.__setattr__(
            self, "valid_target_path_hint_is_serving_permit", False
        )
        object.__setattr__(
            self, "parent_direct_child_path_is_replacement_owner", False
        )
        object.__setattr__(
            self, "valid_target_group_path_hint_is_serving_permit", False
        )
        object.__setattr__(
            self, "valid_target_group_path_hint_is_replacement_owner", False
        )
        object.__setattr__(
            self, "replay_products_identity_ledger_is_serving_permit", False
        )
        object.__setattr__(
            self, "replay_products_identity_ledger_is_replacement_owner", False
        )
        object.__setattr__(
            self,
            "prefer_unique_substantive_section_path_is_serving_permit",
            False,
        )
        object.__setattr__(
            self,
            "prefer_unique_substantive_section_path_is_replacement_owner",
            False,
        )
        object.__setattr__(
            self, "aggregate_structural_stage_is_serving_permit", False
        )
        object.__setattr__(
            self, "aggregate_structural_stage_is_replacement_owner", False
        )
        object.__setattr__(
            self, "unique_substantive_section_path_is_serving_permit", False
        )
        object.__setattr__(
            self, "unique_substantive_section_path_is_replacement_owner", False
        )
        object.__setattr__(
            self, "aggregate_canonical_op_stage_is_serving_permit", False
        )
        object.__setattr__(
            self, "aggregate_canonical_op_stage_is_replacement_owner", False
        )
        object.__setattr__(self, "snapshot_op_source_is_serving_permit", False)
        object.__setattr__(self, "snapshot_op_id_is_replacement_owner", False)
        object.__setattr__(
            self, "snapshot_section_los_for_identity_is_serving_permit", False
        )
        object.__setattr__(
            self, "snapshot_child_evidence_hash_is_replacement_owner", False
        )
        object.__setattr__(
            self, "prefer_live_fold_section_snapshot_is_serving_permit", False
        )
        object.__setattr__(
            self, "prefer_live_fold_section_snapshot_is_replacement_owner", False
        )
        object.__setattr__(
            self, "finland_timeline_safe_ops_is_serving_permit", False
        )
        object.__setattr__(
            self, "finland_timeline_safe_ops_is_replacement_owner", False
        )
        object.__setattr__(
            self, "snapshot_path_tuple_for_dedup_is_serving_permit", False
        )
        object.__setattr__(
            self, "snapshot_path_tuple_for_dedup_is_replacement_owner", False
        )
        object.__setattr__(self, "fi_label_norm_is_serving_permit", False)
        object.__setattr__(self, "fi_label_norm_is_replacement_owner", False)
        object.__setattr__(
            self, "fi_slot_identity_norm_is_serving_permit", False
        )
        object.__setattr__(
            self, "fi_slot_identity_norm_is_replacement_owner", False
        )
        object.__setattr__(
            self, "container_child_snapshot_op_id_is_serving_permit", False
        )
        object.__setattr__(
            self, "section_child_snapshot_op_id_is_replacement_owner", False
        )
        object.__setattr__(
            self, "complete_snapshot_owner_is_serving_permit", False
        )
        object.__setattr__(
            self, "sparse_overlay_snapshot_is_replacement_owner", False
        )
        object.__setattr__(
            self, "named_snapshot_ownership_is_serving_permit", False
        )
        object.__setattr__(
            self, "inherit_parent_snapshot_ownership_is_replacement_owner", False
        )
        object.__setattr__(
            self, "stamp_exact_section_snapshot_payload_is_serving_permit", False
        )
        object.__setattr__(
            self, "stamp_complete_snapshot_owner_is_replacement_owner", False
        )
        object.__setattr__(
            self, "normalize_snapshot_item_label_is_serving_permit", False
        )
        object.__setattr__(
            self, "section_snapshot_identity_is_replacement_owner", False
        )
        object.__setattr__(
            self,
            "record_unresolved_snapshot_child_candidate_is_serving_permit",
            False,
        )
        object.__setattr__(
            self, "add_section_snapshots_to_index_is_replacement_owner", False
        )
        object.__setattr__(
            self,
            "prior_non_temporary_section_snapshot_payload_is_serving_permit",
            False,
        )
        object.__setattr__(
            self, "latest_section_snapshot_payload_is_replacement_owner", False
        )
        object.__setattr__(
            self,
            "committed_exact_whole_section_history_row_is_serving_permit",
            False,
        )
        object.__setattr__(
            self, "valid_committed_history_source_is_replacement_owner", False
        )
        object.__setattr__(
            self,
            "committed_exact_subsection_history_row_is_serving_permit",
            False,
        )
        object.__setattr__(
            self, "previous_section_snapshot_payload_is_replacement_owner", False
        )
        object.__setattr__(
            self, "expired_temporary_section_merge_base_is_serving_permit", False
        )
        object.__setattr__(
            self,
            "expired_temporary_section_merge_base_rebase_info_is_replacement_owner",
            False,
        )
        object.__setattr__(
            self,
            "expired_temporary_subsection_slot_can_be_consumed_is_serving_permit",
            False,
        )
        object.__setattr__(
            self,
            "append_snapshot_child_origin_unresolved_pathology_is_replacement_owner",
            False,
        )
        object.__setattr__(
            self, "op_source_for_merge_base_is_serving_permit", False
        )
        object.__setattr__(
            self,
            "base_provision_index_for_replay_history_is_replacement_owner",
            False,
        )
        object.__setattr__(
            self, "base_target_exists_for_replay_history_is_serving_permit", False
        )
        object.__setattr__(
            self, "section_node_from_base_ir_is_replacement_owner", False
        )
        object.__setattr__(
            self, "base_node_cache_for_replay_history_is_serving_permit", False
        )
        object.__setattr__(
            self, "subsection_node_from_base_ir_is_replacement_owner", False
        )
        object.__setattr__(
            self,
            "prior_paragraph_labels_for_subsection_paths_is_serving_permit",
            False,
        )
        object.__setattr__(
            self,
            "add_prior_paragraph_label_events_to_index_is_replacement_owner",
            False,
        )
        object.__setattr__(
            self, "timeline_target_exists_is_serving_permit", False
        )
        object.__setattr__(
            self,
            "timeline_exact_target_exists_in_history_is_replacement_owner",
            False,
        )
        object.__setattr__(
            self, "latest_target_op_for_path_is_serving_permit", False
        )
        object.__setattr__(
            self, "record_payload_descendant_paths_is_replacement_owner", False
        )
        object.__setattr__(
            self,
            "timeline_payload_target_exists_in_history_is_serving_permit",
            False,
        )
        object.__setattr__(
            self, "container_replace_prior_child_paths_is_replacement_owner", False
        )
        object.__setattr__(
            self, "group_has_item_scoped_snapshot_mutations_is_serving_permit", False
        )
        object.__setattr__(
            self,
            "group_has_descendant_scoped_snapshot_mutations_is_replacement_owner",
            False,
        )
        object.__setattr__(
            self, "normalized_snapshot_text_len_is_serving_permit", False
        )
        object.__setattr__(
            self, "payload_has_in_place_merge_child_is_replacement_owner", False
        )
        object.__setattr__(
            self,
            "section_payload_is_missing_descendant_insert_is_serving_permit",
            False,
        )
        object.__setattr__(
            self,
            "payload_has_heading_body_subsection_split_is_replacement_owner",
            False,
        )
        object.__setattr__(
            self, "payload_contains_relative_target_is_serving_permit", False
        )
        object.__setattr__(
            self, "resolved_destination_path_for_rop_is_replacement_owner", False
        )
        object.__setattr__(
            self,
            "rebased_sparse_subsection_surface_exact_is_serving_permit",
            False,
        )
        object.__setattr__(
            self, "emit_section_snapshot_is_replacement_owner", False
        )
        object.__setattr__(
            self, "has_exact_post_repeal_item_shift_is_serving_permit", False
        )
        object.__setattr__(
            self,
            "exact_post_repeal_item_shift_authority_is_replacement_owner",
            False,
        )
        object.__setattr__(
            self,
            "validate_section_source_descendant_scope_is_serving_permit",
            False,
        )
        object.__setattr__(
            self, "legacy_target_section_for_scope_is_replacement_owner", False
        )
        object.__setattr__(
            self, "legacy_target_special_for_scope_is_serving_permit", False
        )
        object.__setattr__(
            self, "container_kind_for_name_is_replacement_owner", False
        )
        object.__setattr__(
            self, "paragraph_label_prefix_re_is_serving_permit", False
        )
        object.__setattr__(
            self, "paragraph_label_prefix_re_is_replacement_owner", False
        )
        object.__setattr__(
            self, "resolve_parallel_container_path_is_serving_permit", False
        )
        object.__setattr__(
            self, "find_insert_parent_path_is_replacement_owner", False
        )
        object.__setattr__(
            self, "find_chapter_insert_parent_path_is_serving_permit", False
        )
        object.__setattr__(
            self, "build_subsection_override_map_is_replacement_owner", False
        )
        object.__setattr__(
            self, "build_subsection_slot_assignment_is_serving_permit", False
        )
        object.__setattr__(
            self, "build_subsection_slot_assignment_is_replacement_owner", False
        )
        object.__setattr__(
            self, "payload_normalize_slot_assignment_is_serving_permit", False
        )
        object.__setattr__(
            self, "payload_normalize_override_map_is_replacement_owner", False
        )
        object.__setattr__(
            self, "payload_normalize_empty_slot_assignment_is_serving_permit", False
        )
        object.__setattr__(
            self, "payload_normalize_assign_slots_is_replacement_owner", False
        )
        object.__setattr__(
            self, "collect_subsection_slot_inputs_is_serving_permit", False
        )
        object.__setattr__(
            self, "detect_fallback_order_mismatches_is_replacement_owner", False
        )
        object.__setattr__(
            self, "attach_terminal_section_omission_is_serving_permit", False
        )
        object.__setattr__(
            self, "drop_item_replaces_missing_from_sparse_is_replacement_owner", False
        )
        object.__setattr__(
            self,
            "mixed_sparse_slot_cross_paragraph_bindings_is_serving_permit",
            False,
        )
        object.__setattr__(
            self,
            "split_mixed_sparse_slot_cross_paragraph_payloads_is_replacement_owner",
            False,
        )
        object.__setattr__(
            self, "record_duplicate_item_slot_bindings_is_serving_permit", False
        )
        object.__setattr__(
            self, "elaborate_sparse_subsection_payload_is_replacement_owner", False
        )
        object.__setattr__(self, "row_anchor_is_serving_permit", False)
        object.__setattr__(
            self, "paragraph_text_row_anchor_is_replacement_owner", False
        )
        object.__setattr__(
            self, "match_live_row_anchor_is_serving_permit", False
        )
        object.__setattr__(
            self, "match_amendment_row_anchor_is_replacement_owner", False
        )
        object.__setattr__(
            self, "single_subsection_row_table_is_serving_permit", False
        )
        object.__setattr__(
            self, "single_subsection_paragraph_row_list_is_replacement_owner", False
        )
        object.__setattr__(
            self, "strip_table_header_prefix_is_serving_permit", False
        )
        object.__setattr__(
            self, "table_row_cell_texts_is_replacement_owner", False
        )
        object.__setattr__(
            self, "section_province_table_is_serving_permit", False
        )
        object.__setattr__(
            self, "province_anchor_from_header_is_replacement_owner", False
        )
        object.__setattr__(
            self, "layout_province_table_is_serving_permit", False
        )
        object.__setattr__(
            self, "merge_province_table_rows_is_replacement_owner", False
        )
        object.__setattr__(
            self, "replace_section_table_rows_is_serving_permit", False
        )
        object.__setattr__(
            self, "rewrite_named_row_province_table_is_replacement_owner", False
        )
        object.__setattr__(
            self, "rewrite_named_row_table_replaces_is_serving_permit", False
        )
        object.__setattr__(
            self, "rewrite_partial_whole_section_table_is_replacement_owner", False
        )
        object.__setattr__(
            self, "rewrite_internal_ordered_list_inserts_is_serving_permit", False
        )
        object.__setattr__(
            self, "infer_ordered_list_insert_targets_is_replacement_owner", False
        )
        object.__setattr__(
            self, "source_targets_internal_ordered_list_is_serving_permit", False
        )
        object.__setattr__(
            self, "sparse_internal_list_payload_slots_is_replacement_owner", False
        )
        object.__setattr__(
            self, "rewrite_named_row_table_repeals_is_serving_permit", False
        )
        object.__setattr__(
            self,
            "detect_sparse_subsection_tail_preservation_risk_is_replacement_owner",
            False,
        )
        object.__setattr__(
            self, "internal_ordered_list_source_op_id_is_serving_permit", False
        )
        object.__setattr__(
            self, "internal_ordered_list_member_op_id_is_replacement_owner", False
        )
        object.__setattr__(self, "ordered_list_key_is_serving_permit", False)
        object.__setattr__(
            self, "ordered_list_key_is_replacement_owner", False
        )
        object.__setattr__(
            self, "single_live_subsection_with_list_window_is_serving_permit", False
        )
        object.__setattr__(
            self,
            "single_live_subsection_with_list_window_is_replacement_owner",
            False,
        )
        object.__setattr__(
            self, "elaborate_payload_against_live_is_serving_permit", False
        )
        object.__setattr__(
            self, "group_payload_normalization_result_is_replacement_owner", False
        )
        object.__setattr__(
            self, "prepare_payload_surface_is_serving_permit", False
        )
        object.__setattr__(
            self,
            "payload_elaboration_projection_from_group_result_is_replacement_owner",
            False,
        )
        object.__setattr__(
            self, "collapse_intro_list_subsections_is_serving_permit", False
        )
        object.__setattr__(
            self, "align_sparse_omission_subsections_is_replacement_owner", False
        )
        object.__setattr__(
            self, "normalize_item_like_target_is_serving_permit", False
        )
        object.__setattr__(
            self, "prune_container_payload_sections_is_replacement_owner", False
        )
        object.__setattr__(
            self, "fold_intro_list_continuation_is_serving_permit", False
        )
        object.__setattr__(
            self, "split_fused_restarted_subsection_is_replacement_owner", False
        )
        object.__setattr__(
            self, "split_flattened_insert_subsection_tail_is_serving_permit", False
        )
        object.__setattr__(
            self, "fold_single_insert_subsection_list_tail_is_replacement_owner", False
        )
        object.__setattr__(
            self,
            "fold_split_target_subsection_intro_list_tail_is_serving_permit",
            False,
        )
        object.__setattr__(
            self, "fold_multi_target_subsection_list_wrapups_is_replacement_owner", False
        )
        object.__setattr__(
            self, "split_final_list_item_trailing_subsection_is_serving_permit", False
        )
        object.__setattr__(
            self, "fold_split_omission_subsection_prefix_is_replacement_owner", False
        )
        object.__setattr__(
            self,
            "prune_carried_subsections_outside_single_target_is_serving_permit",
            False,
        )
        object.__setattr__(
            self, "fold_continuation_row_subsections_is_replacement_owner", False
        )
        object.__setattr__(
            self, "fold_text_table_row_subsections_is_serving_permit", False
        )
        object.__setattr__(
            self, "is_text_table_row_subsection_is_replacement_owner", False
        )
        object.__setattr__(
            self, "container_payload_section_child_path_is_serving_permit", False
        )
        object.__setattr__(
            self,
            "container_payload_section_child_paths_is_replacement_owner",
            False,
        )
        object.__setattr__(
            self,
            "container_pruning_is_expected_heading_only_is_serving_permit",
            False,
        )
        object.__setattr__(
            self,
            "split_historical_top_level_kohta_payload_is_replacement_owner",
            False,
        )
        object.__setattr__(
            self,
            "container_pruning_is_expected_frontend_split_is_serving_permit",
            False,
        )
        object.__setattr__(
            self,
            "has_historical_top_level_kohta_subsection_ops_is_replacement_owner",
            False,
        )
        object.__setattr__(
            self,
            "rebase_item_targets_to_sparse_slot_labels_is_serving_permit",
            False,
        )
        object.__setattr__(
            self,
            "rebase_numbered_table_offset_targets_is_replacement_owner",
            False,
        )
        object.__setattr__(
            self,
            "rebase_sparse_stale_predecessor_replace_is_serving_permit",
            False,
        )
        object.__setattr__(
            self,
            "rebase_duplicate_target_shifted_replace_is_replacement_owner",
            False,
        )
        object.__setattr__(
            self, "rebase_replaced_renumber_sources_is_serving_permit", False
        )
        object.__setattr__(
            self, "expand_post_omission_tail_insert_is_replacement_owner", False
        )
        object.__setattr__(
            self,
            "split_sparse_omission_single_subsection_is_serving_permit",
            False,
        )
        object.__setattr__(
            self,
            "split_single_target_subsection_carried_live_tail_is_replacement_owner",
            False,
        )
        object.__setattr__(
            self,
            "drop_redundant_item_ops_claimed_by_sparse_slot_is_serving_permit",
            False,
        )
        object.__setattr__(
            self,
            "drop_redundant_item_ops_claimed_by_sparse_slot_is_replacement_owner",
            False,
        )
        object.__setattr__(
            self, "assign_duplicate_target_slot_ops_is_serving_permit", False
        )
        object.__setattr__(
            self,
            "assign_insert_before_moved_same_target_slot_ops_is_replacement_owner",
            False,
        )
        object.__setattr__(
            self, "assign_multi_paragraph_item_slot_ops_is_serving_permit", False
        )
        object.__setattr__(
            self,
            "assign_same_target_item_slot_bundles_is_replacement_owner",
            False,
        )
        object.__setattr__(
            self, "assign_unlabeled_table_item_row_ops_is_serving_permit", False
        )
        object.__setattr__(
            self, "assign_item_matched_slot_ops_is_replacement_owner", False
        )
        object.__setattr__(
            self, "assign_shared_sparse_item_slot_ops_is_serving_permit", False
        )
        object.__setattr__(
            self, "assign_dense_local_target_groups_is_replacement_owner", False
        )
        object.__setattr__(
            self, "assign_dense_local_slot_ops_is_serving_permit", False
        )
        object.__setattr__(
            self,
            "assign_original_sparse_label_slot_ops_is_replacement_owner",
            False,
        )
        object.__setattr__(
            self, "assign_lettered_sparse_slot_ops_is_serving_permit", False
        )
        object.__setattr__(
            self, "assign_exact_plain_slot_ops_is_replacement_owner", False
        )
        object.__setattr__(
            self,
            "assign_numbered_table_offset_slot_ops_is_serving_permit",
            False,
        )
        object.__setattr__(
            self,
            "assign_numbered_table_companion_slot_ops_is_replacement_owner",
            False,
        )
        object.__setattr__(
            self, "assign_fallback_plain_slot_ops_is_serving_permit", False
        )
        object.__setattr__(
            self,
            "should_bind_lone_insert_to_trailing_slot_is_replacement_owner",
            False,
        )
        object.__setattr__(
            self,
            "plain_target_is_inadmissible_for_positional_fallback_is_serving_permit",
            False,
        )
        object.__setattr__(
            self, "assign_item_prefix_slot_ops_is_replacement_owner", False
        )
        object.__setattr__(
            self, "assign_highest_insert_slot_op_is_serving_permit", False
        )
        object.__setattr__(
            self, "assign_intro_slot_ops_is_replacement_owner", False
        )
        object.__setattr__(
            self, "assign_remaining_insert_slot_ops_is_serving_permit", False
        )
        object.__setattr__(
            self,
            "destination_subsection_label_for_renumber_is_replacement_owner",
            False,
        )
        object.__setattr__(
            self, "renumber_consumes_source_payload_is_serving_permit", False
        )
        object.__setattr__(
            self,
            "assign_renumber_destination_slot_ops_is_replacement_owner",
            False,
        )
        object.__setattr__(
            self,
            "normalize_assigned_intro_subparagraphs_is_serving_permit",
            False,
        )
        object.__setattr__(
            self,
            "normalize_assigned_intro_subparagraphs_is_replacement_owner",
            False,
        )
        object.__setattr__(
            self,
            "single_plain_insert_sparse_payload_is_self_contained_is_serving_permit",
            False,
        )
        object.__setattr__(
            self,
            "prepare_sparse_subsection_payload_ir_is_replacement_owner",
            False,
        )
        object.__setattr__(
            self, "flattened_list_row_from_text_is_serving_permit", False
        )
        object.__setattr__(
            self,
            "flattened_list_rows_from_subsection_ir_is_replacement_owner",
            False,
        )
        object.__setattr__(
            self, "collapse_flattened_list_rows_is_serving_permit", False
        )
        object.__setattr__(
            self,
            "normalize_heading_tagged_subsection_payload_is_replacement_owner",
            False,
        )
        object.__setattr__(
            self, "with_payload_normalization_rule_is_serving_permit", False
        )
        object.__setattr__(
            self,
            "normalize_leading_subsection_heading_payload_is_replacement_owner",
            False,
        )
        object.__setattr__(
            self, "plain_content_only_subsection_text_is_serving_permit", False
        )
        object.__setattr__(
            self,
            "looks_like_orphan_section_heading_text_is_replacement_owner",
            False,
        )
        object.__setattr__(
            self,
            "plain_content_only_subsection_has_inline_markup_is_serving_permit",
            False,
        )
        object.__setattr__(
            self, "looks_like_body_subsection_text_is_replacement_owner", False
        )
        object.__setattr__(
            self, "flattened_list_row_from_subsection_ir_is_serving_permit", False
        )
        object.__setattr__(
            self, "paragraph_from_flattened_list_row_is_replacement_owner", False
        )
        object.__setattr__(
            self, "subparagraph_from_flattened_list_row_is_serving_permit", False
        )
        object.__setattr__(
            self,
            "collapse_flattened_list_rows_after_existing_paragraphs_is_replacement_owner",
            False,
        )
        object.__setattr__(
            self, "append_subparagraph_to_paragraph_is_serving_permit", False
        )
        object.__setattr__(
            self,
            "append_tail_to_single_item_subsection_is_replacement_owner",
            False,
        )
        object.__setattr__(
            self, "single_item_tail_paragraph_label_is_serving_permit", False
        )
        object.__setattr__(
            self,
            "single_item_tail_matches_explicit_target_is_replacement_owner",
            False,
        )
        object.__setattr__(
            self, "is_intro_single_item_subsection_ir_is_serving_permit", False
        )
        object.__setattr__(
            self,
            "subsection_numbered_paragraph_labels_is_replacement_owner",
            False,
        )
        object.__setattr__(
            self, "has_numbered_paragraph_sequence_is_serving_permit", False
        )
        object.__setattr__(
            self,
            "content_only_non_item_subsection_text_is_replacement_owner",
            False,
        )
        object.__setattr__(
            self,
            "split_detached_sentence_from_final_list_item_is_serving_permit",
            False,
        )
        object.__setattr__(
            self,
            "last_numbered_paragraph_content_child_is_replacement_owner",
            False,
        )
        object.__setattr__(
            self, "shift_subsection_label_is_serving_permit", False
        )
        object.__setattr__(
            self, "shift_subsection_label_is_replacement_owner", False
        )
        object.__setattr__(
            self, "is_intro_list_subsection_ir_is_serving_permit", False
        )
        object.__setattr__(
            self, "is_intro_list_subsection_ir_is_replacement_owner", False
        )
        object.__setattr__(
            self, "looks_like_text_table_row_is_serving_permit", False
        )
        object.__setattr__(
            self, "content_only_subsection_text_is_replacement_owner", False
        )
        object.__setattr__(
            self,
            "table_rows_from_content_only_subsection_is_serving_permit",
            False,
        )
        object.__setattr__(
            self, "item_table_row_payload_subsection_is_replacement_owner", False
        )
        object.__setattr__(
            self,
            "merge_sparse_plain_subsection_shell_continuations_is_serving_permit",
            False,
        )
        object.__setattr__(
            self,
            "merge_sparse_plain_subsection_shell_continuations_is_replacement_owner",
            False,
        )
        object.__setattr__(
            self, "contains_omission_node_is_serving_permit", False
        )
        object.__setattr__(
            self,
            "normalize_exact_subsection_terminal_omission_is_replacement_owner",
            False,
        )
        object.__setattr__(
            self, "classify_payload_completeness_is_serving_permit", False
        )
        object.__setattr__(
            self, "classify_payload_completeness_is_replacement_owner", False
        )
        object.__setattr__(
            self, "unsupported_payload_rejected_ops_is_serving_permit", False
        )
        object.__setattr__(
            self, "unsupported_payload_rejected_ops_is_replacement_owner", False
        )

    @property
    def predecessor_reads_deleted(self) -> bool:
        return not self.incumbent_resolved_op_retained


def _hash_digest(value: str) -> str:
    if value.startswith("sha256:"):
        return value
    return f"sha256:{value}"


def _payload_hash(node: object) -> str | None:
    if type(node) is not IRNode:
        return None
    digest = structural_subtree_hash(node)
    if type(digest) is not str or not digest:
        return None
    return _hash_digest(digest)


def observe_incumbent_selected_family_replaces(
    resolved_ops: tuple[ResolvedOp, ...] | list[ResolvedOp],
) -> tuple[FinlandIncumbentReplaceObservation, ...]:
    """Project incumbent section Replace rows for the seeded labels only."""

    if type(resolved_ops) not in {tuple, list}:
        raise TypeError("incumbent operations must be a sequence of ResolvedOp")
    observations: list[FinlandIncumbentReplaceObservation] = []
    for rop in resolved_ops:
        if type(rop) is not ResolvedOp:
            raise TypeError("incumbent operations must contain exact ResolvedOp values")
        if rop.target_unit_kind != "section" or not rop.is_replace_action:
            continue
        label = rop.resolved_target_label
        if label not in SEEDED_MEMBER_LABELS:
            continue
        address = rop.resolved_target_address
        leaf = ("section", label)
        if address is not None and address.leaf_kind() == "section" and address.leaf_label():
            leaf = ("section", address.leaf_label())
        observations.append(
            FinlandIncumbentReplaceObservation(
                label=label,
                action_kind="replace",
                target_leaf=leaf,
                payload_hash=_payload_hash(rop.muutos_ir),
                source_order=len(observations),
            )
        )
    return tuple(observations)


def _member_payload_hash(member: FinlandAmendmentMemberEffect) -> str | None:
    if member.correspondence is not None:
        return member.correspondence.semantic_ir_hash
    action = member.action
    if type(action) is Replace:
        return _payload_hash(action.payload)
    return None


def _row_for_member(
    *,
    member: FinlandAmendmentMemberEffect,
    member_index: int,
    admission: FinlandMemberAdmissionAccount,
    apply_account: FinlandMemberApplyAccount,
    incumbents: dict[str, FinlandIncumbentReplaceObservation],
) -> FinlandMemberParityRow:
    admission_row = next((row for row in admission.rows if row.label == member.label), None)
    apply_row = next((row for row in apply_account.rows if row.label == member.label), None)
    incumbent = incumbents.get(member.label)
    if (
        member.disposition is not FinlandAmendmentMemberDisposition.ACCEPTED
        or type(member.action) is not Replace
        or member.action.kind is not IntentKind.REPLACE
        or type(member.action.target) is not NodeTarget
    ):
        return FinlandMemberParityRow(
            label=member.label,
            disposition=FinlandMemberParityDisposition.MEMBER_UNAVAILABLE,
            detail="member is not an accepted CanonicalIntent.Replace",
            value_matched=False,
            account_matched=False,
            root_matched=False,
            order_matched=False,
            terminal_matched=False,
        )
    if incumbent is None:
        return FinlandMemberParityRow(
            label=member.label,
            disposition=FinlandMemberParityDisposition.INCUMBENT_UNAVAILABLE,
            detail="incumbent compiled Replace is unavailable for this member",
            value_matched=False,
            account_matched=False,
            root_matched=False,
            order_matched=False,
            terminal_matched=False,
        )
    if admission_row is None or apply_row is None:
        return FinlandMemberParityRow(
            label=member.label,
            disposition=FinlandMemberParityDisposition.BINDING_REJECTED,
            detail="admission or apply account is not bound to this member",
            value_matched=False,
            account_matched=False,
            root_matched=False,
            order_matched=False,
            terminal_matched=False,
        )
    member_hash = _member_payload_hash(member)
    declared_leaf = (
        member.action.target.address.leaf_kind(),
        member.action.target.address.leaf_label(),
    )
    value_matched = (
        incumbent.action_kind == "replace"
        and declared_leaf == incumbent.target_leaf
        and member_hash is not None
        and member_hash == incumbent.payload_hash
    )
    account_matched = (
        admission_row.disposition is FinlandMemberAdmissionDisposition.ADMITTED
        and apply_row.disposition is FinlandMemberApplyDisposition.APPLIED
        and admission_row.member_identity == member.member_identity
    )
    root_matched = (
        member.correspondence is not None
        and member.correspondence.semantic_ir_hash == incumbent.payload_hash
        and member.effect_root.startswith("sha256:")
        and admission.account_root.startswith("sha256:")
        and apply_account.account_root.startswith("sha256:")
    )
    order_matched = incumbent.source_order == member_index
    terminal_matched = (
        apply_row.disposition is FinlandMemberApplyDisposition.APPLIED
        and apply_row.consumed_action_kind == "replace"
        and apply_account.wrote_serving_state is False
    )
    if (
        value_matched
        and account_matched
        and root_matched
        and order_matched
        and terminal_matched
    ):
        return FinlandMemberParityRow(
            label=member.label,
            disposition=FinlandMemberParityDisposition.MATCHED,
            detail="admitted Replace matches incumbent compiled Replace on value, account, root, order, and terminal",
            value_matched=True,
            account_matched=True,
            root_matched=True,
            order_matched=True,
            terminal_matched=True,
        )
    missing = [
        name
        for name, ok in (
            ("value", value_matched),
            ("account", account_matched),
            ("root", root_matched),
            ("order", order_matched),
            ("terminal", terminal_matched),
        )
        if not ok
    ]
    return FinlandMemberParityRow(
        label=member.label,
        disposition=FinlandMemberParityDisposition.DIVERGED,
        detail=("selected-family Replace diverges from incumbent on " + ", ".join(missing))[:400],
        value_matched=value_matched,
        account_matched=account_matched,
        root_matched=root_matched,
        order_matched=order_matched,
        terminal_matched=terminal_matched,
    )


def check_selected_family_incumbent_parity(
    *,
    population: FinlandAmendmentMemberEffectPopulation,
    admission: FinlandMemberAdmissionAccount,
    apply_account: FinlandMemberApplyAccount,
    incumbent_ops: tuple[ResolvedOp, ...] | list[ResolvedOp],
) -> FinlandMemberParityAccount:
    """Compare the closed selected family to incumbent compiled Replace rows."""

    check_finland_amendment_member_effect_population(population)
    if admission.population_root != population.population_root:
        raise ValueError("admission is not bound to this member-effect population")
    if apply_account.population_root != population.population_root:
        raise ValueError("apply account is not bound to this member-effect population")
    if apply_account.admission_root != admission.account_root:
        raise ValueError("apply account is not bound to this admission account")
    observations = observe_incumbent_selected_family_replaces(incumbent_ops)
    seen: dict[str, FinlandIncumbentReplaceObservation] = {}
    duplicate = False
    for item in observations:
        if item.label in seen:
            duplicate = True
        else:
            seen[item.label] = item
    rows: list[FinlandMemberParityRow] = []
    for index, member in enumerate(population.members):
        if duplicate and member.label in seen:
            rows.append(
                FinlandMemberParityRow(
                    label=member.label,
                    disposition=FinlandMemberParityDisposition.DIVERGED,
                    detail="incumbent compiled Replace is not unique for this member",
                    value_matched=False,
                    account_matched=False,
                    root_matched=False,
                    order_matched=False,
                    terminal_matched=False,
                )
            )
            continue
        rows.append(
            _row_for_member(
                member=member,
                member_index=index,
                admission=admission,
                apply_account=apply_account,
                incumbents=seen,
            )
        )
    matched = sum(
        1 for row in rows if row.disposition is FinlandMemberParityDisposition.MATCHED
    )
    return FinlandMemberParityAccount(
        population_root=population.population_root,
        admission_root=admission.account_root,
        apply_root=apply_account.account_root,
        rows=tuple(rows),
        coverage_total=2,
        coverage_matched=matched,
        coverage_residual=2 - matched,
    )


def assess_selected_family_cutover(
    *,
    parity: FinlandMemberParityAccount,
    route_live: bool,
    default_unpaid: bool,
    apply_account: FinlandMemberApplyAccount,
    process_gates: FinlandSelectedFamilyProcessGateAccount,
    hidden_reader_absent: bool | None = None,
) -> FinlandSelectedFamilyCutoverAssessment:
    """Record cutover checks from process-path deletion and serving facts."""

    if type(process_gates) is not FinlandSelectedFamilyProcessGateAccount:
        raise TypeError("process_gates must be FinlandSelectedFamilyProcessGateAccount")
    observed_hidden_reader_absent = observe_selected_family_hidden_reader_absent()
    if hidden_reader_absent is not None:
        if type(hidden_reader_absent) is not bool:
            raise TypeError("hidden_reader_absent must be bool or None")
        if (
            hidden_reader_absent is True
            and observed_hidden_reader_absent is False
        ):
            raise ValueError(
                "claimed hidden-reader deletion is not a serving release"
            )
    hidden_reader_absent = observed_hidden_reader_absent
    deletion = selected_family_predecessor_deletion()
    compile_apply_unwritten = (
        apply_account.wrote_serving_state is False
        and process_gates.compile_apply_unwritten
    )
    parity_matched = parity.coverage_matched == 2
    incumbent_resolved_op_retained = (
        not process_gates.selected_resolved_op_identity_absent
    )
    serving_reads_deleted = process_gates.selected_resolved_op_identity_absent
    # Same-call opted-in facts only. Default unpaid identity/withholding is
    # a different process_muutoslaki route and cannot be required here.
    if (
        route_live
        and default_unpaid is False
        and serving_reads_deleted
        and hidden_reader_absent
        and process_gates.serving_write_observed
        and compile_apply_unwritten
        and deletion.generic_phase_result_retained
        and deletion.unrelated_resolved_op_families_retained
        and deletion.replay_xml_retained
        and deletion.provision_timeline_retained
        and deletion.materialize_pit_ex_retained
        and process_gates.releases_serving is False
        and process_gates.authorizes_mutation is False
    ):
        detail = (
            "opted-in predecessor ResolvedOp reads deleted; serving write live; "
            "this is not a portable permit"
        )
    else:
        detail = (
            "selected-family cutover checks are incomplete; serving Replace "
            "write is not released as a portable permit"
        )
    return FinlandSelectedFamilyCutoverAssessment(
        parity_matched=parity_matched,
        route_live=route_live,
        default_unpaid=default_unpaid,
        serving_write_withheld=process_gates.serving_write_withheld,
        incumbent_resolved_op_retained=incumbent_resolved_op_retained,
        hidden_reader_absent=hidden_reader_absent,
        detail=detail,
    )


def assess_selected_family_cutover_from_process_call(
    *,
    receipts: object,
    compiled_ops: object,
    apply_account: FinlandMemberApplyAccount | None,
    parity: FinlandMemberParityAccount | None,
    route_live: bool,
    default_unpaid: bool,
    resolved_ops: object = None,
    write_audits: object = None,
) -> FinlandSelectedFamilyCutoverAssessment | None:
    """Assess cutover from one process call's landed artifacts."""

    if apply_account is None or parity is None:
        if route_live:
            return None
        from lawvm.finland.selected_family_predecessor_deletion import (
            _selected_family_identity_labels,
        )

        gates = observe_selected_family_same_call_process_gates(
            receipts=receipts,
            compiled_ops=compiled_ops,
            compile_apply_unwritten=True,
            opted_in=False,
            resolved_ops=resolved_ops,
            write_audits=write_audits,
        )
        return FinlandSelectedFamilyCutoverAssessment(
            parity_matched=False,
            route_live=False,
            default_unpaid=default_unpaid,
            serving_write_withheld=gates.serving_write_withheld,
            incumbent_resolved_op_retained=bool(
                _selected_family_identity_labels(compiled_ops, resolved_ops)
            ),
            hidden_reader_absent=observe_selected_family_hidden_reader_absent(),
            detail=(
                "default unpaid process path withholds serving Replace write; "
                "this is not a portable permit"
            ),
        )
    return assess_selected_family_cutover(
        parity=parity,
        route_live=route_live,
        default_unpaid=default_unpaid,
        apply_account=apply_account,
        process_gates=observe_selected_family_same_call_process_gates(
            receipts=receipts,
            compiled_ops=compiled_ops,
            compile_apply_unwritten=apply_account.wrote_serving_state is False,
            opted_in=route_live,
            resolved_ops=resolved_ops,
            write_audits=write_audits,
        ),
    )
