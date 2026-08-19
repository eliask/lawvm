"""Selected-family predecessor-read deletion for 2026/87 sections 3 and 4.

The selected-family serving write consumes ``CanonicalIntent.Replace``
from the admitted member.  Compilation omits
``ResolvedOp.from_amendment_op`` identity only when serving will write
both admitted whole-section members.  An admission residual keeps the
ordinary compiled identity.  Occupancy and authority gates take the
landed Replace, not the apply envelope, on the serving-active path.
Generic ``PhaseResult``, unrelated ``ResolvedOp`` families, ``replay_xml``,
``ProvisionTimeline``, and ``materialize_pit_ex`` remain.
"""

from __future__ import annotations

from dataclasses import dataclass

from lawvm.core.write_receipt import WriteReceipt

SELECTED_FAMILY_AFFECTING_WORK_ID = "2026/87"
SELECTED_FAMILY_AFFECTED_WORK_ID = "2023/127"
SELECTED_FAMILY_LABELS = ("3", "4")
SELECTED_FAMILY_SERVING_OP_IDS = (
    "fi.selected-family.replace.3",
    "fi.selected-family.replace.4",
)

PREDECESSOR_SEMANTIC_READS = (
    "ResolvedOp.intent",
    "ResolvedOp.op.lo.target",
    "ResolvedOp.op.lo.payload",
    "AmendmentOp.lo.target",
    "AmendmentOp.lo as Replace source",
    "ResolvedOp.from_amendment_op selected-family identity",
    "occupancy/authority apply envelope",
)


@dataclass(frozen=True, slots=True)
class SelectedFamilyPredecessorDeletion:
    """Census of deleted predecessor reads on the serving apply path."""

    affecting_work_id: str
    affected_work_id: str
    labels: tuple[str, ...]
    deleted_reads: tuple[str, ...]
    incumbent_resolved_op_retained: bool
    apply_envelope_retained_for_authority: bool
    generic_phase_result_retained: bool
    unrelated_resolved_op_families_retained: bool
    replay_xml_retained: bool
    provision_timeline_retained: bool
    materialize_pit_ex_retained: bool

    def __post_init__(self) -> None:
        if self.affecting_work_id != SELECTED_FAMILY_AFFECTING_WORK_ID:
            raise ValueError("deletion census is scoped to 2026/87")
        if self.affected_work_id != SELECTED_FAMILY_AFFECTED_WORK_ID:
            raise ValueError("deletion census is scoped to 2023/127")
        if self.labels != SELECTED_FAMILY_LABELS:
            raise ValueError("deletion census is scoped to sections 3 and 4")
        if self.incumbent_resolved_op_retained:
            raise ValueError("selected-family serving write must not retain predecessor action reads")
        if self.apply_envelope_retained_for_authority:
            raise ValueError("selected-family occupancy and authority must not take the apply envelope")
        if not (
            self.generic_phase_result_retained
            and self.unrelated_resolved_op_families_retained
            and self.replay_xml_retained
            and self.provision_timeline_retained
            and self.materialize_pit_ex_retained
        ):
            raise ValueError("generic serving surfaces must remain")


def selected_family_predecessor_deletion() -> SelectedFamilyPredecessorDeletion:
    """Return the closed deletion census for the selected family."""

    return SelectedFamilyPredecessorDeletion(
        affecting_work_id=SELECTED_FAMILY_AFFECTING_WORK_ID,
        affected_work_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        labels=SELECTED_FAMILY_LABELS,
        deleted_reads=PREDECESSOR_SEMANTIC_READS,
        incumbent_resolved_op_retained=False,
        apply_envelope_retained_for_authority=False,
        generic_phase_result_retained=True,
        unrelated_resolved_op_families_retained=True,
        replay_xml_retained=True,
        provision_timeline_retained=True,
        materialize_pit_ex_retained=True,
    )


_SERVING_RECEIPT_HELPER = "fi.amendment_member_serving_replace"


def selected_family_compiled_replace_labels(
    compiled_ops: object,
) -> tuple[str, ...]:
    """Return selected-family replace labels present in compiled-op rows."""

    if compiled_ops is None:
        return ()
    if type(compiled_ops) is not list and type(compiled_ops) is not tuple:
        raise TypeError("compiled_ops must be a sequence of row mappings")
    labels: list[str] = []
    for row in compiled_ops:
        if type(row) is not dict:
            raise TypeError("compiled_ops rows must be mappings")
        payload = dict(row)
        action = payload.get("action")
        label = payload.get("target_norm")
        if action == "replace" and label in SELECTED_FAMILY_LABELS:
            labels.append(str(label))
    return tuple(labels)


def selected_family_resolved_op_identity_labels(
    resolved_ops: object,
) -> tuple[str, ...]:
    """Return serving-section labels still present on live ResolvedOp rows."""

    if resolved_ops is None:
        return ()
    if type(resolved_ops) is not list and type(resolved_ops) is not tuple:
        raise TypeError("resolved_ops must be a sequence")
    from lawvm.finland.apply_resolved_op import (
        resolved_op_targets_selected_family_serving_section,
    )

    labels: list[str] = []
    for resolved_op in resolved_ops:
        if not resolved_op_targets_selected_family_serving_section(resolved_op):
            continue
        address = getattr(resolved_op, "resolved_target_address", None)
        path = getattr(address, "path", None)
        found = False
        if path:
            for kind, label in path:
                if kind == "section" and label in SELECTED_FAMILY_LABELS:
                    labels.append(str(label))
                    found = True
                    break
        if not found:
            label = getattr(resolved_op, "resolved_target_label", None)
            if label in SELECTED_FAMILY_LABELS:
                labels.append(str(label))
    return tuple(labels)


def _selected_family_identity_labels(
    compiled_ops: object,
    resolved_ops: object,
) -> tuple[str, ...]:
    compiled = selected_family_compiled_replace_labels(compiled_ops)
    if resolved_ops is None:
        return compiled
    resolved = selected_family_resolved_op_identity_labels(resolved_ops)
    seen: list[str] = []
    for label in (*compiled, *resolved):
        if label not in seen:
            seen.append(label)
    return tuple(seen)


def _serving_write_receipts(receipts: object) -> tuple[WriteReceipt, ...]:
    """Return exact serving WriteReceipts; ignore other receipt families."""

    if receipts is None:
        return ()
    if type(receipts) is not list and type(receipts) is not tuple:
        raise TypeError("receipts must be a sequence")
    selected: list[WriteReceipt] = []
    for receipt in receipts:
        if type(receipt) is not WriteReceipt:
            continue
        if receipt.helper != _SERVING_RECEIPT_HELPER:
            continue
        selected.append(receipt)
    return tuple(selected)


def _is_exact_serving_section_path(path: object, label: str) -> bool:
    if type(path) is not tuple or not path:
        return False
    last = path[-1]
    return last == ("section", label)


def selected_family_serving_apply_fold_terminals(
    observations: object,
) -> dict[str, str]:
    """Return apply-fold serving terminals keyed by section label."""

    if observations is None:
        return {}
    if type(observations) is not list and type(observations) is not tuple:
        raise TypeError("observations must be a sequence")
    from lawvm.finland.apply_resolved_op import APPLY_RESOLVED_OP_AUDIT_KIND

    terminals: dict[str, str] = {}
    for observation in observations:
        if type(observation) is not dict:
            continue
        if observation.get("kind") != APPLY_RESOLVED_OP_AUDIT_KIND:
            continue
        detail = observation.get("detail")
        if type(detail) is not dict:
            continue
        label = detail.get("target_norm")
        terminal = detail.get("serving_terminal")
        if label in SELECTED_FAMILY_LABELS and type(terminal) is str and terminal:
            terminals[str(label)] = terminal
        if (
            label in SELECTED_FAMILY_LABELS
            and detail.get("disposition") == "APPLY_FAILED"
        ):
            terminals[str(label)] = "failed_after_write"
    return terminals


def _refuse_grant_shaped_findings(
    findings: object,
    *,
    message: str = "authorizes_mutation=False is not a portable permit",
) -> None:
    """Fail loud if findings claim a grant. authorizes_mutation=False is not one."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if (
            detail.get("authorizes_mutation") is True
            or detail.get("releases_serving") is True
            or detail.get("effect_execution_authorization") is True
        ):
            raise ValueError(message)


_UNPROVED_ROOT_CLAIM_KEYS = (
    "branch_root_proved",
    "transaction_root_proved",
    "after_state_root_proved",
    "branch_root_owner",
    "transaction_root_owner",
    "after_state_root_owner",
)


def _refuse_unproved_root_claims(
    findings: object,
    *,
    message: str = (
        "unproved branch, transaction, and after-state roots "
        "are not serving owners"
    ),
) -> None:
    """Fail loud if findings treat unproved roots as owners or permits."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(detail.get(key) is True for key in _UNPROVED_ROOT_CLAIM_KEYS):
            raise ValueError(message)


_RETAINED_SURFACE_RELEASE_KEYS = (
    "provision_timeline_releases_serving",
    "materialize_pit_releases_serving",
    "provision_timeline_authorizes_mutation",
    "materialize_pit_authorizes_mutation",
)
_GENERIC_SURFACE_RELEASE_KEYS = (
    "generic_phase_result_releases_serving",
    "unrelated_resolved_op_families_release_serving",
    "generic_phase_result_authorizes_mutation",
    "unrelated_resolved_op_families_authorizes_mutation",
)
_HIDDEN_READER_RELEASE_KEYS = (
    "hidden_reader_deletion_releases_serving",
    "claimed_hidden_reader_absent_releases_serving",
)
_PIT_RELEASE_KEYS = (
    "compile_timelines_releases_serving",
    "compile_timelines_ex_releases_serving",
    "materialize_pit_ex_releases_serving",
    "pit_materialization_releases_serving",
    "compile_timelines_is_replacement_owner",
    "materialize_pit_ex_is_replacement_owner",
)
_DELETION_RELEASE_KEYS = (
    "predecessor_reads_deleted_releases_serving",
    "same_wave_deletion_releases_serving",
    "deleted_predecessor_reads_release_serving",
)
_ATOMIC_PAIR_RELEASE_KEYS = (
    "atomic_pair_releases_serving",
    "sequential_writes_are_atomic",
    "atomic_serving_pair",
    "sequential_writes_release_serving",
)
_CONSISTENCY_RELEASE_KEYS = (
    "apply_outcome_consistency_releases_serving",
    "apply_outcome_consistent_releases_serving",
    "consistent_releases_serving",
    "apply_outcome_consistency_authorizes_mutation",
)
_REPLAY_RESULT_RELEASE_KEYS = (
    "replay_result_releases_serving",
    "replay_products_releases_serving",
    "replay_result_success_releases_serving",
    "replay_products_success_releases_serving",
    "replay_result_authorizes_mutation",
    "replay_products_authorizes_mutation",
)
_GENERIC_FAMILY_PERMIT_KEYS = (
    "generic_phase_result_is_serving_permit",
    "unrelated_resolved_op_families_are_serving_permit",
    "compile_phase_result_is_serving_permit",
    "generic_phase_result_grants_serving",
    "unrelated_resolved_op_is_serving_permit",
)
_CERTIFICATE_CLEAN_CLAIM_KEYS = (
    "certificate_clean_claim_releases_serving",
    "certificate_status_clean_releases_serving",
    "clean_claim_releases_serving",
    "certificate_clean_authorizes_mutation",
)
_TRANSITION_ACCOUNT_TOTALITY_KEYS = (
    "transition_account_totality_releases_serving",
    "complete_transition_account_is_owner",
    "transition_account_totality_proved",
    "transition_account_totality_is_serving_owner",
)
_COMPILE_FACADE_KEYS = (
    "compile_facade_releases_serving",
    "compile_facade_is_replacement_owner",
    "compile_facade_authorizes_mutation",
    "compile_facade_is_serving_permit",
)
_STAGE_RESULT_KEYS = (
    "stage_result_releases_serving",
    "stage_result_is_replacement_owner",
    "structural_stage_releases_serving",
    "canonical_op_stage_releases_serving",
    "stage_result_authorizes_mutation",
    "stage_result_is_serving_permit",
)
_RETAINED_ROUTE_PERMIT_KEYS = (
    "replay_xml_is_serving_permit",
    "provision_timeline_is_serving_permit",
    "replay_xml_authorizes_mutation",
    "provision_timeline_is_serving_permit_owner",
    "replay_xml_is_replacement_owner",
    "provision_timeline_is_replacement_owner",
)
_MATERIALIZE_PIT_PERMIT_KEYS = (
    "materialize_pit_ex_is_serving_permit",
    "materialize_pit_is_serving_permit",
    "materialize_pit_ex_authorizes_mutation",
    "materialization_spec_is_serving_permit",
)
_COMPILE_TIMELINES_PERMIT_KEYS = (
    "compile_timelines_is_serving_permit",
    "compile_timelines_ex_is_serving_permit",
    "compile_timelines_authorizes_mutation",
    "compile_timelines_ex_authorizes_mutation",
)
_ROUTE_LIVE_PERMIT_KEYS = (
    "route_live_is_serving_permit",
    "route_live_releases_serving",
    "live_route_authorizes_mutation",
    "serving_route_live_is_permit",
)
_REPLAY_RUN_ACCOUNT_PERMIT_KEYS = (
    "replay_run_account_is_serving_permit",
    "replay_run_complete_is_serving_permit",
    "fi_replay_run_account_releases_serving",
    "run_account_complete_authorizes_mutation",
)
_CNF_REPLAY_DOSSIER_PERMIT_KEYS = (
    "cnf_replay_dossier_is_serving_permit",
    "cnf_replay_dossier_is_replacement_owner",
    "cnf_replay_dossier_releases_serving",
    "cnf_dossier_authorizes_mutation",
)
_SOURCE_HISTORY_QUALIFICATION_PERMIT_KEYS = (
    "source_history_qualification_is_serving_permit",
    "source_history_qualification_releases_serving",
    "source_history_qualification_authorizes_mutation",
    "fi_source_history_qualification_is_permit",
)
_SOURCE_COMPILATION_PERMIT_KEYS = (
    "source_compilation_is_serving_permit",
    "source_compilation_is_replacement_owner",
    "source_compilation_releases_serving",
    "fi_source_compilation_product_is_permit",
)
_CNF_OWNER_FRONTIER_PERMIT_KEYS = (
    "cnf_owner_frontier_is_serving_permit",
    "cnf_owner_frontier_is_replacement_owner",
    "cnf_owner_frontier_releases_serving",
    "cnf_owner_frontier_authorizes_mutation",
)
_SOURCE_READ_RESULT_PERMIT_KEYS = (
    "source_read_result_is_serving_permit",
    "source_read_result_is_replacement_owner",
    "source_read_results_release_serving",
    "source_acquisition_owner_is_serving_permit",
)
_WRITE_RECEIPT_PERMIT_KEYS = (
    "write_receipts_are_serving_permit",
    "write_receipts_release_serving",
    "landed_receipts_are_serving_permit",
    "write_receipt_is_replacement_owner",
)
_ORACLE_SELECTOR_PERMIT_KEYS = (
    "oracle_selector_info_is_serving_permit",
    "oracle_selector_info_is_replacement_owner",
    "oracle_comparison_releases_serving",
    "editorial_oracle_is_serving_permit",
)
_IDENTITY_LEDGER_PERMIT_KEYS = (
    "identity_ledger_is_serving_permit",
    "identity_ledger_is_replacement_owner",
    "finland_lineage_releases_serving",
    "migration_events_are_serving_permit",
)
_TEMPORAL_EVENT_PERMIT_KEYS = (
    "temporal_events_are_serving_permit",
    "temporal_events_are_replacement_owner",
    "temporal_authority_releases_serving",
    "executable_temporal_authority_is_permit",
)
_AMENDMENT_TEMPORAL_AUTHORITY_PERMIT_KEYS = (
    "amendment_temporal_authority_is_serving_permit",
    "amendment_temporal_authority_is_replacement_owner",
    "process_temporal_authority_releases_serving",
    "amendment_temporal_authority_authorizes_mutation",
)
_FIXED_ENTRY_INTO_FORCE_AUTHORITY_PERMIT_KEYS = (
    "fixed_entry_into_force_authority_is_serving_permit",
    "fixed_entry_into_force_authority_is_replacement_owner",
    "admitted_commencement_authority_releases_serving",
    "fixed_entry_into_force_authorizes_mutation",
)
_CROSS_SOURCE_COMMENCEMENT_TRIGGER_PERMIT_KEYS = (
    "cross_source_commencement_trigger_is_serving_permit",
    "cross_source_commencement_trigger_is_replacement_owner",
    "later_instrument_trigger_releases_serving",
    "cross_source_commencement_authorizes_mutation",
)
_ACTIVATION_RULE_PERMIT_KEYS = (
    "activation_rule_is_serving_permit",
    "activation_rule_is_replacement_owner",
    "activation_rule_releases_serving",
    "primary_activation_rule_is_permit",
)
_TEMPORAL_POSTPROCESSING_PERMIT_KEYS = (
    "temporal_postprocessing_is_serving_permit",
    "temporal_postprocessing_is_replacement_owner",
    "temporal_postprocess_releases_serving",
    "process_temporal_postprocessing_authorizes_mutation",
)
_EFFECT_LIFECYCLE_OVERRIDE_PERMIT_KEYS = (
    "effect_lifecycle_override_is_serving_permit",
    "effect_lifecycle_override_is_replacement_owner",
    "commencement_expiry_override_releases_serving",
    "lifecycle_override_authorizes_mutation",
)
_SECTION_EXPIRY_OVERRIDE_PERMIT_KEYS = (
    "section_expiry_override_is_serving_permit",
    "section_expiry_override_is_replacement_owner",
    "temporary_section_expiry_releases_serving",
    "section_expiry_override_authorizes_mutation",
)
_PRIMARY_TIMELINE_OWNERSHIP_PERMIT_KEYS = (
    "primary_timeline_ownership_is_serving_permit",
    "primary_timeline_ownership_is_replacement_owner",
    "primary_timeline_releases_serving",
    "primary_timeline_ownership_authorizes_mutation",
)
_SOURCE_ANCHOR_PERMIT_KEYS = (
    "source_anchor_is_serving_permit",
    "source_anchor_is_replacement_owner",
    "source_anchor_releases_serving",
    "source_anchor_authorizes_mutation",
)
_AMENDMENT_OP_ID_ACCOUNT_PERMIT_KEYS = (
    "amendment_op_id_account_is_serving_permit",
    "amendment_op_id_account_is_replacement_owner",
    "amendment_op_id_account_releases_serving",
    "amendment_op_id_account_authorizes_mutation",
)
_EXCLUDED_TARGET_STATE_COMMENCEMENT_PERMIT_KEYS = (
    "excluded_target_state_commencement_is_serving_permit",
    "excluded_target_state_commencement_is_replacement_owner",
    "excluded_target_state_releases_serving",
    "excluded_target_state_commencement_authorizes_mutation",
)
_SOURCE_BUNDLE_ADMISSION_PERMIT_KEYS = (
    "source_bundle_admission_is_serving_permit",
    "source_bundle_admission_is_replacement_owner",
    "source_bundle_admission_releases_serving",
    "source_bundle_admission_authorizes_mutation",
)
_CROSS_ACT_COMMENCEMENT_PERMIT_KEYS = (
    "cross_act_commencement_candidate_is_serving_permit",
    "cross_act_commencement_disposition_is_serving_permit",
    "cross_act_commencement_is_replacement_owner",
    "cross_act_commencement_releases_serving",
    "cross_act_commencement_authorizes_mutation",
)
_FOLD_TIMELINE_AUTHORITY_PERMIT_KEYS = (
    "fold_timeline_authority_residuals_are_serving_permit",
    "fold_timeline_authority_is_replacement_owner",
    "fold_timeline_authority_releases_serving",
    "fold_timeline_authority_authorizes_mutation",
)
_SERVING_WRITE_WITHHELD_PERMIT_KEYS = (
    "serving_write_withheld_false_is_serving_permit",
    "serving_write_withheld_false_is_portable_permit",
    "serving_write_not_withheld_releases_serving",
    "serving_write_withheld_false_authorizes_mutation",
)
_CUTOVER_COMPLETENESS_RELEASE_KEYS = (
    "cutover_completeness_releases_serving",
    "complete_cutover_is_serving_release",
    "cutover_checks_passed_releases_serving",
    "cutover_completeness_is_serving_permit",
)
_SOURCE_EFFECT_STREAM_PERMIT_KEYS = (
    "source_effects_are_serving_permit",
    "source_effects_release_serving",
    "source_effects_are_replacement_owner",
    "effect_lifecycle_events_are_serving_permit",
    "effect_lifecycle_events_release_serving",
    "effect_lifecycle_events_are_replacement_owner",
)
_AMENDMENT_TRANSACTION_ROLLBACK_PERMIT_KEYS = (
    "amendment_transaction_rollback_is_serving_permit",
    "amendment_transaction_rollback_is_replacement_owner",
    "amendment_transaction_rollback_releases_serving",
    "rollback_account_authorizes_mutation",
)
_FOLD_TIMELINE_AUTHORITY_AUDIT_PERMIT_KEYS = (
    "fold_timeline_authority_audit_is_serving_permit",
    "fold_timeline_authority_audit_is_replacement_owner",
    "fold_timeline_authority_audit_releases_serving",
    "fold_timeline_audit_authorizes_mutation",
)
_STATUTE_GRAPH_PERMIT_KEYS = (
    "statute_graph_is_serving_permit",
    "statute_graph_is_replacement_owner",
    "statute_graph_releases_serving",
    "build_statute_graph_fi_authorizes_mutation",
)
_POST_PIT_PROJECTION_PERMIT_KEYS = (
    "post_pit_projection_is_serving_permit",
    "post_pit_projection_is_replacement_owner",
    "post_pit_projection_releases_serving",
    "topology_text_wrapper_projection_authorizes_mutation",
)
_UNPROVED_ROOTS_PERMIT_KEYS = (
    "unproved_roots_are_serving_permit",
    "unproved_roots_are_replacement_owner",
    "unproved_roots_release_serving",
    "unproved_account_roots_authorizes_mutation",
)
_COMPILE_PHASE_RESULT_PERMIT_KEYS = (
    "compile_phase_result_is_replacement_owner",
    "retained_compile_phase_result_releases_serving",
    "compile_phase_result_list_resolved_op_is_owner",
    "compile_phase_result_is_serving_owner",
)
_SOURCE_ADJUDICATION_PERMIT_KEYS = (
    "source_adjudication_is_serving_permit",
    "source_adjudication_is_replacement_owner",
    "source_adjudication_releases_serving",
    "source_oracle_comparison_authorizes_mutation",
)
_REPLAY_METADATA_SINK_PERMIT_KEYS = (
    "replay_metadata_sink_is_serving_permit",
    "replay_metadata_sink_is_replacement_owner",
    "replay_compile_metadata_is_serving_permit",
    "replay_metadata_releases_serving",
)
_EFFECT_RELATION_PERMIT_KEYS = (
    "effect_relations_are_serving_permit",
    "effect_relations_are_replacement_owner",
    "effect_relations_release_serving",
    "effect_relation_authorizes_mutation",
)
_EXPRESSION_SOURCE_PAIR_PERMIT_KEYS = (
    "expression_source_pair_is_serving_permit",
    "expression_source_pair_is_replacement_owner",
    "expression_source_pair_releases_serving",
    "paired_expression_authorizes_mutation",
)
_EXPRESSION_PAYLOAD_SOURCE_IR_PERMIT_KEYS = (
    "expression_payload_source_ir_is_serving_permit",
    "expression_payload_source_ir_is_replacement_owner",
    "expression_payload_source_ir_releases_serving",
    "payload_source_ir_authorizes_mutation",
)
_ABSENCE_ADMISSION_CONTEXT_PERMIT_KEYS = (
    "absence_admission_context_is_serving_permit",
    "absence_admission_context_is_replacement_owner",
    "absence_admission_context_releases_serving",
    "absence_admission_authorizes_mutation",
)
_FI_SV_EFFECT_TERMINAL_PERMIT_KEYS = (
    "fi_sv_effect_terminal_is_serving_permit",
    "fi_sv_effect_terminal_is_replacement_owner",
    "fi_sv_effect_terminal_coverage_releases_serving",
    "fi_sv_effect_terminal_authorizes_mutation",
)
_MATERIALIZATION_COVERAGE_PERMIT_KEYS = (
    "materialization_coverage_is_serving_permit",
    "materialization_coverage_is_replacement_owner",
    "materialization_issues_release_serving",
    "pit_coverage_certificate_authorizes_mutation",
)
_REPLAY_PRODUCT_STATE_PERMIT_KEYS = (
    "replay_fold_state_is_serving_permit",
    "replay_fold_state_is_replacement_owner",
    "materialized_state_is_serving_permit",
    "materialized_state_is_replacement_owner",
)
_MIGRATION_EVENT_STREAM_PERMIT_KEYS = (
    "migration_event_stream_is_serving_permit",
    "migration_event_stream_is_replacement_owner",
    "migration_event_stream_releases_serving",
    "lineage_migration_stream_authorizes_mutation",
)
_STATUTE_CONTEXT_PERMIT_KEYS = (
    "statute_context_is_serving_permit",
    "statute_context_is_replacement_owner",
    "statute_context_releases_serving",
    "base_ir_authorizes_mutation",
)
_WORK_IDENTITY_BINDING_PERMIT_KEYS = (
    "work_identity_binding_is_serving_permit",
    "work_identity_binding_is_replacement_owner",
    "work_identity_binding_releases_serving",
    "base_work_identity_authorizes_mutation",
)
_ORIGINAL_BODY_TREE_PERMIT_KEYS = (
    "replay_result_tree_is_serving_permit",
    "replay_result_tree_is_replacement_owner",
    "original_body_lxml_releases_serving",
    "last_resort_source_tree_authorizes_mutation",
)
_SERIALIZE_TEXT_PERMIT_KEYS = (
    "serialize_text_is_serving_permit",
    "serialize_text_is_replacement_owner",
    "serialized_pit_text_releases_serving",
    "rendered_text_authorizes_mutation",
)
_REPLAY_RESULT_IR_PERMIT_KEYS = (
    "replay_result_ir_is_serving_permit",
    "replay_result_ir_is_replacement_owner",
    "pit_ir_accessor_releases_serving",
    "replay_result_ir_authorizes_mutation",
)
_ATTACHMENT_SUPPLEMENT_PERMIT_KEYS = (
    "attachment_supplements_are_serving_permit",
    "attachment_supplements_are_replacement_owner",
    "attachment_pdf_ir_releases_serving",
    "attachment_supplements_authorize_mutation",
)
_PHYSICAL_OCCURRENCE_PERMIT_KEYS = (
    "source_revision_physical_occurrences_are_serving_permit",
    "source_revision_physical_occurrences_are_replacement_owner",
    "physical_occurrence_stream_releases_serving",
    "source_revision_physical_occurrences_authorize_mutation",
)
_SOURCE_NORMALIZATION_PERMIT_KEYS = (
    "source_normalization_facts_are_serving_permit",
    "source_normalization_facts_are_replacement_owner",
    "base_observations_release_serving",
    "source_normalization_authorizes_mutation",
)
_INGEST_METADATA_PERMIT_KEYS = (
    "ingest_metadata_is_serving_permit",
    "ingest_metadata_is_replacement_owner",
    "xml_ingest_observations_release_serving",
    "ingest_metadata_authorizes_mutation",
)
_PROJECTION_ROW_PERMIT_KEYS = (
    "projection_rows_are_serving_permit",
    "projection_rows_are_replacement_owner",
    "source_pathology_rows_release_serving",
    "finding_projection_authorizes_mutation",
)
_FIND_SECTION_PERMIT_KEYS = (
    "replay_result_find_section_is_serving_permit",
    "replay_result_find_section_is_replacement_owner",
    "section_lookup_releases_serving",
    "find_section_authorizes_mutation",
)
_INDEXED_SNAPSHOT_PERMIT_KEYS = (
    "indexed_tree_snapshot_is_serving_permit",
    "indexed_tree_snapshot_is_replacement_owner",
    "indexed_snapshot_releases_serving",
    "indexed_lookup_authorizes_mutation",
)
_REPLAY_STATE_INDEX_PERMIT_KEYS = (
    "replay_state_index_is_serving_permit",
    "replay_state_index_is_replacement_owner",
    "provision_index_releases_serving",
    "label_index_authorizes_mutation",
)
_REPLAY_RESULT_IDENTITY_PERMIT_KEYS = (
    "replay_result_identity_is_serving_permit",
    "replay_result_identity_is_replacement_owner",
    "issue_date_releases_serving",
    "display_identity_authorizes_mutation",
)
_REPLAY_STATE_LOOKUP_PERMIT_KEYS = (
    "replay_state_lookups_are_serving_permit",
    "replay_state_lookups_are_replacement_owner",
    "find_resolve_releases_serving",
    "find_node_authorizes_mutation",
)
_MATERIALIZATION_SPEC_PERMIT_KEYS = (
    "replay_result_materialization_spec_is_serving_permit",
    "replay_result_materialization_spec_is_replacement_owner",
    "typed_pit_spec_releases_serving",
    "typed_pit_spec_authorizes_mutation",
)
_FIND_SECTION_PATH_PERMIT_KEYS = (
    "replay_state_find_section_path_is_serving_permit",
    "replay_state_find_section_path_is_replacement_owner",
    "section_path_lookup_releases_serving",
    "find_section_path_authorizes_mutation",
)
_TIMELINE_POPULATION_PERMIT_KEYS = (
    "materialized_timeline_population_is_serving_permit",
    "materialized_timeline_population_is_replacement_owner",
    "pit_population_projection_releases_serving",
    "materialized_timeline_population_authorizes_mutation",
)
_INDEXED_LOOKUP_PERMIT_KEYS = (
    "replay_state_indexed_lookup_is_serving_permit",
    "replay_state_indexed_find_all_is_replacement_owner",
    "indexed_find_all_releases_serving",
    "replay_state_indexed_lookup_authorizes_mutation",
)
_REPLAY_RESULT_TIMELINES_PERMIT_KEYS = (
    "replay_result_timelines_is_serving_permit",
    "replay_result_timelines_is_replacement_owner",
    "compiled_provision_timelines_releases_serving",
    "replay_result_timelines_authorizes_mutation",
)
_DUPLICATE_SECTION_LABEL_PERMIT_KEYS = (
    "replay_state_duplicate_section_labels_is_serving_permit",
    "replay_state_duplicate_section_labels_is_replacement_owner",
    "duplicate_section_labels_releases_serving",
    "duplicate_section_labels_authorizes_mutation",
)
_MATERIALIZATION_STAGE_PERMIT_KEYS = (
    "replay_result_materialization_stage_is_serving_permit",
    "replay_result_materialization_stage_is_replacement_owner",
    "materialization_stage_account_releases_serving",
    "replay_result_materialization_stage_authorizes_mutation",
)
_REPLAY_STATE_REVISION_PERMIT_KEYS = (
    "replay_state_snapshot_rev_is_serving_permit",
    "replay_state_revision_is_replacement_owner",
    "snapshot_rev_releases_serving",
    "replay_state_revision_authorizes_mutation",
)
_STRUCTURAL_CANONICAL_STAGE_PERMIT_KEYS = (
    "replay_result_structural_stage_is_serving_permit",
    "replay_result_structural_stage_is_replacement_owner",
    "replay_result_canonical_op_stage_is_serving_permit",
    "replay_result_canonical_op_stage_is_replacement_owner",
)
_APPLY_OUTCOME_CONSISTENCY_OWNER_KEYS = (
    "apply_outcome_consistency_is_serving_permit",
    "apply_outcome_consistency_is_replacement_owner",
    "apply_outcome_consistency_is_packet3_replacement",
    "apply_outcome_carrier_authorizes_mutation",
)
_STRICT_ASSESSMENT_OWNER_KEYS = (
    "strict_assessment_is_serving_permit",
    "strict_assessment_is_replacement_owner",
    "strict_execution_assessment_is_serving_permit",
    "strict_execution_assessment_is_replacement_owner",
)
_REPLAY_RESULT_FINDINGS_OWNER_KEYS = (
    "replay_result_findings_is_serving_permit",
    "replay_result_findings_is_replacement_owner",
    "findings_ledger_is_serving_permit",
    "findings_ledger_is_replacement_owner",
)
_LOOKUP_CACHE_PRODUCTS_OWNER_KEYS = (
    "replay_state_section_path_cache_is_serving_permit",
    "replay_state_resolve_cache_is_serving_permit",
    "replay_result_products_is_serving_permit",
    "replay_result_products_is_replacement_owner",
)
_REPLAY_STATE_IR_COMPONENT_OWNER_KEYS = (
    "replay_state_ir_is_serving_permit",
    "replay_state_ir_is_replacement_owner",
    "run_component_account_is_serving_permit",
    "run_component_account_is_replacement_owner",
)
_RUN_SUBJECT_COVERAGE_OWNER_KEYS = (
    "replay_run_subject_is_serving_permit",
    "replay_run_subject_is_replacement_owner",
    "component_coverage_certificate_is_serving_permit",
    "component_coverage_certificate_is_replacement_owner",
)
_RUN_COMPONENT_STATUS_OWNER_KEYS = (
    "replay_run_status_is_serving_permit",
    "replay_run_status_is_replacement_owner",
    "replay_component_status_is_serving_permit",
    "replay_component_status_is_replacement_owner",
)
_RUN_COMPONENT_AUTHORITY_SURFACE_OWNER_KEYS = (
    "replay_run_component_is_serving_permit",
    "replay_run_component_is_replacement_owner",
    "authority_surface_is_serving_permit",
    "authority_surface_is_replacement_owner",
)
_EXECUTION_AUTHORIZATION_NEUTRAL_OWNER_KEYS = (
    "execution_authorization_is_serving_permit",
    "execution_authorization_is_replacement_owner",
    "neutral_authority_is_serving_permit",
    "neutral_authority_is_replacement_owner",
)
_AUTHORIZATION_STATUS_PROOFS_ADMISSION_OWNER_KEYS = (
    "authorization_status_is_serving_permit",
    "required_proofs_are_replacement_owner",
    "authority_surface_source_admission_is_serving_permit",
    "authority_surface_source_admission_is_replacement_owner",
)
_AUTHORIZATION_RULE_ADMISSION_STATUS_OWNER_KEYS = (
    "authorization_rule_id_is_serving_permit",
    "owner_phase_is_replacement_owner",
    "admission_status_is_serving_permit",
    "admission_status_is_replacement_owner",
)
_DISPOSITION_POLICY_OWNER_KEYS = (
    "strict_disposition_is_serving_permit",
    "quirks_disposition_is_replacement_owner",
    "source_bundle_policy_id_is_serving_permit",
    "source_bundle_policy_id_is_replacement_owner",
)
_VALIDATOR_DEFAULT_LANE_OWNER_KEYS = (
    "validator_status_is_serving_permit",
    "safe_default_is_replacement_owner",
    "assertion_id_is_serving_permit",
    "source_lane_is_replacement_owner",
)
_DETAIL_ATTESTATION_DEFAULT_OWNER_KEYS = (
    "authorization_detail_is_serving_permit",
    "missing_attestation_kinds_is_replacement_owner",
    "blocking_attestation_ids_is_serving_permit",
    "admission_safe_default_is_replacement_owner",
)
_ADMISSION_DETAIL_STAGE_EVIDENCE_OWNER_KEYS = (
    "source_bundle_admission_detail_is_serving_permit",
    "source_bundle_admission_detail_is_replacement_owner",
    "stage_result_evidence_is_serving_permit",
    "stage_result_residuals_are_replacement_owner",
)
_STAGE_FINDINGS_COVERAGE_VALUE_OWNER_KEYS = (
    "stage_result_findings_is_serving_permit",
    "stage_result_findings_is_replacement_owner",
    "stage_result_coverage_is_serving_permit",
    "stage_result_value_is_replacement_owner",
)
_BLOCKING_RESIDUAL_REPLAY_STATE_OWNER_KEYS = (
    "has_blocking_residual_is_serving_permit",
    "has_blocking_residual_is_replacement_owner",
    "replay_result_state_is_serving_permit",
    "replay_result_state_is_replacement_owner",
)
_CHAPTER_PART_MATERIALIZED_STATE_OWNER_KEYS = (
    "find_chapter_is_serving_permit",
    "find_part_is_replacement_owner",
    "replay_result_materialized_state_is_serving_permit",
    "replay_result_materialized_state_is_replacement_owner",
)
_REPLAY_FOLD_STATE_ACCESSOR_OWNER_KEYS = (
    "replay_result_replay_fold_state_is_serving_permit",
    "replay_result_replay_fold_state_is_replacement_owner",
    "replay_state_with_ir_is_serving_permit",
    "replay_state_with_ir_is_replacement_owner",
)
_REPLACED_PROVISION_SUBTREE_INDEX_OWNER_KEYS = (
    "with_replaced_provision_subtree_index_is_serving_permit",
    "with_replaced_provision_subtree_index_is_replacement_owner",
    "replay_state_replaced_subtree_index_is_serving_permit",
    "replay_state_replaced_subtree_index_is_replacement_owner",
)
_APPLY_RUNTIME_SUBTREE_INDEX_OWNER_KEYS = (
    "apply_runtime_replaced_subtree_index_is_serving_permit",
    "apply_runtime_replaced_subtree_index_is_replacement_owner",
    "apply_runtime_preserved_provision_index_is_serving_permit",
    "apply_runtime_preserved_provision_index_is_replacement_owner",
)
_APPLY_RUNTIME_LABEL_PATH_OWNER_KEYS = (
    "same_norm_label_is_serving_permit",
    "same_norm_label_is_replacement_owner",
    "valid_target_path_hint_is_serving_permit",
    "parent_direct_child_path_is_replacement_owner",
)
_GROUP_PATH_HINT_IDENTITY_LEDGER_OWNER_KEYS = (
    "valid_target_group_path_hint_is_serving_permit",
    "valid_target_group_path_hint_is_replacement_owner",
    "replay_products_identity_ledger_is_serving_permit",
    "replay_products_identity_ledger_is_replacement_owner",
)
_PLACEHOLDER_PATH_STRUCTURAL_AGGREGATE_OWNER_KEYS = (
    "prefer_unique_substantive_section_path_is_serving_permit",
    "prefer_unique_substantive_section_path_is_replacement_owner",
    "aggregate_structural_stage_is_serving_permit",
    "aggregate_structural_stage_is_replacement_owner",
)
_UNIQUE_SECTION_PATH_CANONICAL_AGGREGATE_OWNER_KEYS = (
    "unique_substantive_section_path_is_serving_permit",
    "unique_substantive_section_path_is_replacement_owner",
    "aggregate_canonical_op_stage_is_serving_permit",
    "aggregate_canonical_op_stage_is_replacement_owner",
)
_SNAPSHOT_SOURCE_IDENTITY_OWNER_KEYS = (
    "snapshot_op_source_is_serving_permit",
    "snapshot_op_id_is_replacement_owner",
    "snapshot_section_los_for_identity_is_serving_permit",
    "snapshot_child_evidence_hash_is_replacement_owner",
)
_LIVE_FOLD_SNAPSHOT_TIMELINE_SAFE_OWNER_KEYS = (
    "prefer_live_fold_section_snapshot_is_serving_permit",
    "prefer_live_fold_section_snapshot_is_replacement_owner",
    "finland_timeline_safe_ops_is_serving_permit",
    "finland_timeline_safe_ops_is_replacement_owner",
)
_SNAPSHOT_PATH_TUPLE_LABEL_NORM_OWNER_KEYS = (
    "snapshot_path_tuple_for_dedup_is_serving_permit",
    "snapshot_path_tuple_for_dedup_is_replacement_owner",
    "fi_label_norm_is_serving_permit",
    "fi_label_norm_is_replacement_owner",
)
_SLOT_IDENTITY_NORM_CHILD_SNAPSHOT_OWNER_KEYS = (
    "fi_slot_identity_norm_is_serving_permit",
    "fi_slot_identity_norm_is_replacement_owner",
    "container_child_snapshot_op_id_is_serving_permit",
    "section_child_snapshot_op_id_is_replacement_owner",
)
_SNAPSHOT_OWNERSHIP_CLASSIFIER_OWNER_KEYS = (
    "complete_snapshot_owner_is_serving_permit",
    "sparse_overlay_snapshot_is_replacement_owner",
    "named_snapshot_ownership_is_serving_permit",
    "inherit_parent_snapshot_ownership_is_replacement_owner",
)
_SNAPSHOT_STAMP_IDENTITY_OWNER_KEYS = (
    "stamp_exact_section_snapshot_payload_is_serving_permit",
    "stamp_complete_snapshot_owner_is_replacement_owner",
    "normalize_snapshot_item_label_is_serving_permit",
    "section_snapshot_identity_is_replacement_owner",
)
_SNAPSHOT_LOOKUP_INDEX_OWNER_KEYS = (
    "record_unresolved_snapshot_child_candidate_is_serving_permit",
    "add_section_snapshots_to_index_is_replacement_owner",
    "prior_non_temporary_section_snapshot_payload_is_serving_permit",
    "latest_section_snapshot_payload_is_replacement_owner",
)
_COMMITTED_HISTORY_SNAPSHOT_RECOGNIZER_OWNER_KEYS = (
    "committed_exact_whole_section_history_row_is_serving_permit",
    "valid_committed_history_source_is_replacement_owner",
    "committed_exact_subsection_history_row_is_serving_permit",
    "previous_section_snapshot_payload_is_replacement_owner",
)
_EXPIRED_TEMPORARY_SNAPSHOT_MERGE_OWNER_KEYS = (
    "expired_temporary_section_merge_base_is_serving_permit",
    "expired_temporary_section_merge_base_rebase_info_is_replacement_owner",
    "expired_temporary_subsection_slot_can_be_consumed_is_serving_permit",
    "append_snapshot_child_origin_unresolved_pathology_is_replacement_owner",
)
_MERGE_BASE_HISTORY_OWNER_KEYS = (
    "op_source_for_merge_base_is_serving_permit",
    "base_provision_index_for_replay_history_is_replacement_owner",
    "base_target_exists_for_replay_history_is_serving_permit",
    "section_node_from_base_ir_is_replacement_owner",
)
_BASE_IR_HISTORY_OWNER_KEYS = (
    "base_node_cache_for_replay_history_is_serving_permit",
    "subsection_node_from_base_ir_is_replacement_owner",
    "prior_paragraph_labels_for_subsection_paths_is_serving_permit",
    "add_prior_paragraph_label_events_to_index_is_replacement_owner",
)
_TIMELINE_TARGET_HELPER_OWNER_KEYS = (
    "timeline_target_exists_is_serving_permit",
    "timeline_exact_target_exists_in_history_is_replacement_owner",
    "latest_target_op_for_path_is_serving_permit",
    "record_payload_descendant_paths_is_replacement_owner",
)
_PAYLOAD_TIMELINE_HELPER_OWNER_KEYS = (
    "timeline_payload_target_exists_in_history_is_serving_permit",
    "container_replace_prior_child_paths_is_replacement_owner",
    "group_has_item_scoped_snapshot_mutations_is_serving_permit",
    "group_has_descendant_scoped_snapshot_mutations_is_replacement_owner",
)
_SNAPSHOT_PAYLOAD_SURFACE_OWNER_KEYS = (
    "normalized_snapshot_text_len_is_serving_permit",
    "payload_has_in_place_merge_child_is_replacement_owner",
    "section_payload_is_missing_descendant_insert_is_serving_permit",
    "payload_has_heading_body_subsection_split_is_replacement_owner",
)
_PAYLOAD_DESTINATION_HELPER_OWNER_KEYS = (
    "payload_contains_relative_target_is_serving_permit",
    "resolved_destination_path_for_rop_is_replacement_owner",
    "rebased_sparse_subsection_surface_exact_is_serving_permit",
    "emit_section_snapshot_is_replacement_owner",
)
_TARGET_SCOPE_HELPER_OWNER_KEYS = (
    "has_exact_post_repeal_item_shift_is_serving_permit",
    "exact_post_repeal_item_shift_authority_is_replacement_owner",
    "validate_section_source_descendant_scope_is_serving_permit",
    "legacy_target_section_for_scope_is_replacement_owner",
)
_SCOPE_KIND_HELPER_OWNER_KEYS = (
    "legacy_target_special_for_scope_is_serving_permit",
    "container_kind_for_name_is_replacement_owner",
    "paragraph_label_prefix_re_is_serving_permit",
    "paragraph_label_prefix_re_is_replacement_owner",
)
_INSERT_PARENT_HELPER_OWNER_KEYS = (
    "resolve_parallel_container_path_is_serving_permit",
    "find_insert_parent_path_is_replacement_owner",
    "find_chapter_insert_parent_path_is_serving_permit",
    "build_subsection_override_map_is_replacement_owner",
)
_SUBSECTION_SLOT_ASSIGNMENT_OWNER_KEYS = (
    "build_subsection_slot_assignment_is_serving_permit",
    "build_subsection_slot_assignment_is_replacement_owner",
)
_PAYLOAD_NORMALIZE_SLOT_ASSIGNMENT_OWNER_KEYS = (
    "payload_normalize_slot_assignment_is_serving_permit",
    "payload_normalize_override_map_is_replacement_owner",
    "payload_normalize_empty_slot_assignment_is_serving_permit",
    "payload_normalize_assign_slots_is_replacement_owner",
)
_PAYLOAD_NORMALIZE_SLOT_INPUT_OWNER_KEYS = (
    "collect_subsection_slot_inputs_is_serving_permit",
    "detect_fallback_order_mismatches_is_replacement_owner",
    "attach_terminal_section_omission_is_serving_permit",
    "drop_item_replaces_missing_from_sparse_is_replacement_owner",
)
_PAYLOAD_NORMALIZE_MIXED_SPARSE_OWNER_KEYS = (
    "mixed_sparse_slot_cross_paragraph_bindings_is_serving_permit",
    "split_mixed_sparse_slot_cross_paragraph_payloads_is_replacement_owner",
    "record_duplicate_item_slot_bindings_is_serving_permit",
    "elaborate_sparse_subsection_payload_is_replacement_owner",
)
_PAYLOAD_NORMALIZE_ROW_ANCHOR_OWNER_KEYS = (
    "row_anchor_is_serving_permit",
    "paragraph_text_row_anchor_is_replacement_owner",
    "match_live_row_anchor_is_serving_permit",
    "match_amendment_row_anchor_is_replacement_owner",
)
_PAYLOAD_NORMALIZE_ROW_TABLE_OWNER_KEYS = (
    "single_subsection_row_table_is_serving_permit",
    "single_subsection_paragraph_row_list_is_replacement_owner",
    "strip_table_header_prefix_is_serving_permit",
    "table_row_cell_texts_is_replacement_owner",
)
_PAYLOAD_NORMALIZE_PROVINCE_TABLE_OWNER_KEYS = (
    "section_province_table_is_serving_permit",
    "province_anchor_from_header_is_replacement_owner",
    "layout_province_table_is_serving_permit",
    "merge_province_table_rows_is_replacement_owner",
)
_PAYLOAD_NORMALIZE_TABLE_ROW_REWRITE_OWNER_KEYS = (
    "replace_section_table_rows_is_serving_permit",
    "rewrite_named_row_province_table_is_replacement_owner",
    "rewrite_named_row_table_replaces_is_serving_permit",
    "rewrite_partial_whole_section_table_is_replacement_owner",
)
_PAYLOAD_NORMALIZE_ORDERED_LIST_REWRITE_OWNER_KEYS = (
    "rewrite_internal_ordered_list_inserts_is_serving_permit",
    "infer_ordered_list_insert_targets_is_replacement_owner",
    "source_targets_internal_ordered_list_is_serving_permit",
    "sparse_internal_list_payload_slots_is_replacement_owner",
)
_PAYLOAD_NORMALIZE_NAMED_ROW_REPEAL_OWNER_KEYS = (
    "rewrite_named_row_table_repeals_is_serving_permit",
    "detect_sparse_subsection_tail_preservation_risk_is_replacement_owner",
    "internal_ordered_list_source_op_id_is_serving_permit",
    "internal_ordered_list_member_op_id_is_replacement_owner",
)
_PAYLOAD_NORMALIZE_ORDERED_LIST_KEY_OWNER_KEYS = (
    "ordered_list_key_is_serving_permit",
    "ordered_list_key_is_replacement_owner",
    "single_live_subsection_with_list_window_is_serving_permit",
    "single_live_subsection_with_list_window_is_replacement_owner",
)
_PAYLOAD_NORMALIZE_LIVE_ELABORATION_OWNER_KEYS = (
    "elaborate_payload_against_live_is_serving_permit",
    "group_payload_normalization_result_is_replacement_owner",
    "prepare_payload_surface_is_serving_permit",
    "payload_elaboration_projection_from_group_result_is_replacement_owner",
)
_PAYLOAD_NORMALIZE_INTRO_LIST_OWNER_KEYS = (
    "collapse_intro_list_subsections_is_serving_permit",
    "align_sparse_omission_subsections_is_replacement_owner",
    "normalize_item_like_target_is_serving_permit",
    "prune_container_payload_sections_is_replacement_owner",
)
_PAYLOAD_NORMALIZE_INTRO_FOLD_OWNER_KEYS = (
    "fold_intro_list_continuation_is_serving_permit",
    "split_fused_restarted_subsection_is_replacement_owner",
    "split_flattened_insert_subsection_tail_is_serving_permit",
    "fold_single_insert_subsection_list_tail_is_replacement_owner",
)
_PAYLOAD_NORMALIZE_SPLIT_TARGET_OWNER_KEYS = (
    "fold_split_target_subsection_intro_list_tail_is_serving_permit",
    "fold_multi_target_subsection_list_wrapups_is_replacement_owner",
    "split_final_list_item_trailing_subsection_is_serving_permit",
    "fold_split_omission_subsection_prefix_is_replacement_owner",
)
_PAYLOAD_NORMALIZE_CARRIED_SUBSECTION_OWNER_KEYS = (
    "prune_carried_subsections_outside_single_target_is_serving_permit",
    "fold_continuation_row_subsections_is_replacement_owner",
    "fold_text_table_row_subsections_is_serving_permit",
    "is_text_table_row_subsection_is_replacement_owner",
)
_PAYLOAD_NORMALIZE_CONTAINER_PRUNING_OWNER_KEYS = (
    "container_payload_section_child_path_is_serving_permit",
    "container_payload_section_child_paths_is_replacement_owner",
    "container_pruning_is_expected_heading_only_is_serving_permit",
    "split_historical_top_level_kohta_payload_is_replacement_owner",
)
_PAYLOAD_NORMALIZE_FRONTEND_SPLIT_REBASE_OWNER_KEYS = (
    "container_pruning_is_expected_frontend_split_is_serving_permit",
    "has_historical_top_level_kohta_subsection_ops_is_replacement_owner",
    "rebase_item_targets_to_sparse_slot_labels_is_serving_permit",
    "rebase_numbered_table_offset_targets_is_replacement_owner",
)
_PAYLOAD_NORMALIZE_SPARSE_REBASE_OWNER_KEYS = (
    "rebase_sparse_stale_predecessor_replace_is_serving_permit",
    "rebase_duplicate_target_shifted_replace_is_replacement_owner",
    "rebase_replaced_renumber_sources_is_serving_permit",
    "expand_post_omission_tail_insert_is_replacement_owner",
)
_PAYLOAD_NORMALIZE_OMISSION_SPLIT_OWNER_KEYS = (
    "split_sparse_omission_single_subsection_is_serving_permit",
    "split_single_target_subsection_carried_live_tail_is_replacement_owner",
)
_PAYLOAD_NORMALIZE_REDUNDANT_ITEM_OWNER_KEYS = (
    "drop_redundant_item_ops_claimed_by_sparse_slot_is_serving_permit",
    "drop_redundant_item_ops_claimed_by_sparse_slot_is_replacement_owner",
)
_PAYLOAD_NORMALIZE_SLOT_ASSIGN_INTERNAL_OWNER_KEYS = (
    "assign_duplicate_target_slot_ops_is_serving_permit",
    "assign_insert_before_moved_same_target_slot_ops_is_replacement_owner",
    "assign_multi_paragraph_item_slot_ops_is_serving_permit",
    "assign_same_target_item_slot_bundles_is_replacement_owner",
)
_PAYLOAD_NORMALIZE_ITEM_MATCHED_SLOT_OWNER_KEYS = (
    "assign_unlabeled_table_item_row_ops_is_serving_permit",
    "assign_item_matched_slot_ops_is_replacement_owner",
    "assign_shared_sparse_item_slot_ops_is_serving_permit",
    "assign_dense_local_target_groups_is_replacement_owner",
)
_PAYLOAD_NORMALIZE_DENSE_LETTERED_SLOT_OWNER_KEYS = (
    "assign_dense_local_slot_ops_is_serving_permit",
    "assign_original_sparse_label_slot_ops_is_replacement_owner",
    "assign_lettered_sparse_slot_ops_is_serving_permit",
    "assign_exact_plain_slot_ops_is_replacement_owner",
)
_PAYLOAD_NORMALIZE_NUMBERED_TABLE_FALLBACK_OWNER_KEYS = (
    "assign_numbered_table_offset_slot_ops_is_serving_permit",
    "assign_numbered_table_companion_slot_ops_is_replacement_owner",
    "assign_fallback_plain_slot_ops_is_serving_permit",
    "should_bind_lone_insert_to_trailing_slot_is_replacement_owner",
)
_PAYLOAD_NORMALIZE_INTRO_INSERT_SLOT_OWNER_KEYS = (
    "plain_target_is_inadmissible_for_positional_fallback_is_serving_permit",
    "assign_item_prefix_slot_ops_is_replacement_owner",
    "assign_highest_insert_slot_op_is_serving_permit",
    "assign_intro_slot_ops_is_replacement_owner",
)
_PAYLOAD_NORMALIZE_REMAINING_INSERT_RENUMBER_OWNER_KEYS = (
    "assign_remaining_insert_slot_ops_is_serving_permit",
    "destination_subsection_label_for_renumber_is_replacement_owner",
    "renumber_consumes_source_payload_is_serving_permit",
    "assign_renumber_destination_slot_ops_is_replacement_owner",
)
_PAYLOAD_NORMALIZE_INTRO_SUBPARAGRAPH_OWNER_KEYS = (
    "normalize_assigned_intro_subparagraphs_is_serving_permit",
    "normalize_assigned_intro_subparagraphs_is_replacement_owner",
    "single_plain_insert_sparse_payload_is_self_contained_is_serving_permit",
    "prepare_sparse_subsection_payload_ir_is_replacement_owner",
)
_PAYLOAD_NORMALIZE_FLATTENED_LIST_OWNER_KEYS = (
    "flattened_list_row_from_text_is_serving_permit",
    "flattened_list_rows_from_subsection_ir_is_replacement_owner",
    "collapse_flattened_list_rows_is_serving_permit",
    "normalize_heading_tagged_subsection_payload_is_replacement_owner",
)
_PAYLOAD_NORMALIZE_HEADING_NORMALIZATION_OWNER_KEYS = (
    "with_payload_normalization_rule_is_serving_permit",
    "normalize_leading_subsection_heading_payload_is_replacement_owner",
    "plain_content_only_subsection_text_is_serving_permit",
    "looks_like_orphan_section_heading_text_is_replacement_owner",
)
_PAYLOAD_NORMALIZE_HEADING_ADJACENT_OWNER_KEYS = (
    "plain_content_only_subsection_has_inline_markup_is_serving_permit",
    "looks_like_body_subsection_text_is_replacement_owner",
)
_PAYLOAD_NORMALIZE_FLATTENED_LIST_COLLAPSE_OWNER_KEYS = (
    "flattened_list_row_from_subsection_ir_is_serving_permit",
    "paragraph_from_flattened_list_row_is_replacement_owner",
    "subparagraph_from_flattened_list_row_is_serving_permit",
    "collapse_flattened_list_rows_after_existing_paragraphs_is_replacement_owner",
)
_PAYLOAD_NORMALIZE_APPEND_TAIL_OWNER_KEYS = (
    "append_subparagraph_to_paragraph_is_serving_permit",
    "append_tail_to_single_item_subsection_is_replacement_owner",
)
_PAYLOAD_NORMALIZE_SINGLE_ITEM_TAIL_OWNER_KEYS = (
    "single_item_tail_paragraph_label_is_serving_permit",
    "single_item_tail_matches_explicit_target_is_replacement_owner",
)
_PAYLOAD_NORMALIZE_INTRO_LIST_SUBSECTION_OWNER_KEYS = (
    "is_intro_single_item_subsection_ir_is_serving_permit",
    "subsection_numbered_paragraph_labels_is_replacement_owner",
)
_PAYLOAD_NORMALIZE_NUMBERED_PARAGRAPH_SEQUENCE_OWNER_KEYS = (
    "has_numbered_paragraph_sequence_is_serving_permit",
    "content_only_non_item_subsection_text_is_replacement_owner",
)
_PAYLOAD_NORMALIZE_LIST_ITEM_SENTENCE_SPLIT_OWNER_KEYS = (
    "split_detached_sentence_from_final_list_item_is_serving_permit",
    "last_numbered_paragraph_content_child_is_replacement_owner",
)
_PAYLOAD_NORMALIZE_SUBSECTION_LABEL_SHIFT_OWNER_KEYS = (
    "shift_subsection_label_is_serving_permit",
    "shift_subsection_label_is_replacement_owner",
)
_PAYLOAD_NORMALIZE_INTRO_LIST_IR_OWNER_KEYS = (
    "is_intro_list_subsection_ir_is_serving_permit",
    "is_intro_list_subsection_ir_is_replacement_owner",
)
_PAYLOAD_NORMALIZE_TEXT_TABLE_ROW_OWNER_KEYS = (
    "looks_like_text_table_row_is_serving_permit",
    "content_only_subsection_text_is_replacement_owner",
)
_PAYLOAD_NORMALIZE_CONTENT_ONLY_TABLE_ROW_OWNER_KEYS = (
    "table_rows_from_content_only_subsection_is_serving_permit",
    "item_table_row_payload_subsection_is_replacement_owner",
)
_PAYLOAD_NORMALIZE_SPARSE_PLAIN_SHELL_CONTINUATION_OWNER_KEYS = (
    "merge_sparse_plain_subsection_shell_continuations_is_serving_permit",
    "merge_sparse_plain_subsection_shell_continuations_is_replacement_owner",
)
_PAYLOAD_NORMALIZE_OMISSION_NODE_OWNER_KEYS = (
    "contains_omission_node_is_serving_permit",
    "normalize_exact_subsection_terminal_omission_is_replacement_owner",
)
_PAYLOAD_NORMALIZE_COMPLETENESS_CLASSIFICATION_OWNER_KEYS = (
    "classify_payload_completeness_is_serving_permit",
    "classify_payload_completeness_is_replacement_owner",
)
_PAYLOAD_NORMALIZE_UNSUPPORTED_PAYLOAD_OWNER_KEYS = (
    "unsupported_payload_rejected_ops_is_serving_permit",
    "unsupported_payload_rejected_ops_is_replacement_owner",
)


def _refuse_retained_surface_release_claims(
    findings: object,
    *,
    message: str = (
        "retained ProvisionTimeline and materialize_pit_ex "
        "are not a serving release"
    ),
) -> None:
    """Fail loud if findings treat retained census surfaces as a serving release."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(detail.get(key) is True for key in _RETAINED_SURFACE_RELEASE_KEYS):
            raise ValueError(message)
        if any(detail.get(key) is True for key in _GENERIC_SURFACE_RELEASE_KEYS):
            raise ValueError(
                "retained generic PhaseResult and unrelated ResolvedOp "
                "families are not a serving release"
            )
        if any(detail.get(key) is True for key in _HIDDEN_READER_RELEASE_KEYS):
            raise ValueError(
                "claimed hidden-reader deletion is not a serving release"
            )
        if any(detail.get(key) is True for key in _PIT_RELEASE_KEYS):
            raise ValueError(
                "retained compile_timelines and materialize_pit_ex "
                "are not a serving release"
            )
        if any(detail.get(key) is True for key in _DELETION_RELEASE_KEYS):
            raise ValueError(
                "same-wave predecessor-read deletion is not a serving release"
            )
        if any(detail.get(key) is True for key in _ATOMIC_PAIR_RELEASE_KEYS):
            raise ValueError(
                "sequential serving writes are not an atomic pair"
            )


def _refuse_consistency_release_claims(
    findings: object,
    *,
    message: str = "apply-outcome CONSISTENT is not a serving permit",
) -> None:
    """Fail loud if findings treat apply-outcome CONSISTENT as a permit."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(detail.get(key) is True for key in _CONSISTENCY_RELEASE_KEYS):
            raise ValueError(message)


def _refuse_replay_result_release_claims(
    findings: object,
    *,
    message: str = "ReplayResult success is not a serving permit",
) -> None:
    """Fail loud if findings treat ReplayResult/ReplayProducts success as a permit."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(detail.get(key) is True for key in _REPLAY_RESULT_RELEASE_KEYS):
            raise ValueError(message)


def _refuse_generic_family_permit_claims(
    findings: object,
    *,
    message: str = (
        "generic PhaseResult and unrelated ResolvedOp families "
        "are not a serving permit"
    ),
) -> None:
    """Fail loud if findings treat generic compile/apply families as permits."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(detail.get(key) is True for key in _GENERIC_FAMILY_PERMIT_KEYS):
            raise ValueError(message)


def _refuse_certificate_clean_claim_claims(
    findings: object,
    *,
    message: str = "certificate clean-claim is not a serving permit",
) -> None:
    """Fail loud if findings treat a CLEAN certificate as a serving permit."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(detail.get(key) is True for key in _CERTIFICATE_CLEAN_CLAIM_KEYS):
            raise ValueError(message)


def _refuse_transition_account_totality_claims(
    findings: object,
    *,
    message: str = (
        "complete transition-account totality is not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat unproved transition-account totality as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(detail.get(key) is True for key in _TRANSITION_ACCOUNT_TOTALITY_KEYS):
            raise ValueError(message)


def _refuse_compile_facade_claims(
    findings: object,
    *,
    message: str = "CompileFacade is not a serving permit",
) -> None:
    """Fail loud if findings treat CompileFacade as a permit or owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(detail.get(key) is True for key in _COMPILE_FACADE_KEYS):
            raise ValueError(message)


def _refuse_stage_result_claims(
    findings: object,
    *,
    message: str = "StageResult is not a serving permit",
) -> None:
    """Fail loud if findings treat StageResult as a permit or owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(detail.get(key) is True for key in _STAGE_RESULT_KEYS):
            raise ValueError(message)


def _refuse_retained_route_permit_claims(
    findings: object,
    *,
    message: str = (
        "replay_xml and ProvisionTimeline are not a serving permit"
    ),
) -> None:
    """Fail loud if findings treat retained unpaid routes as serving permits."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(detail.get(key) is True for key in _RETAINED_ROUTE_PERMIT_KEYS):
            raise ValueError(message)


def _refuse_materialize_pit_permit_claims(
    findings: object,
    *,
    message: str = "materialize_pit_ex is not a serving permit",
) -> None:
    """Fail loud if findings treat retained PIT materialization as a permit."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(detail.get(key) is True for key in _MATERIALIZE_PIT_PERMIT_KEYS):
            raise ValueError(message)


def _refuse_compile_timelines_permit_claims(
    findings: object,
    *,
    message: str = "compile_timelines is not a serving permit",
) -> None:
    """Fail loud if findings treat retained timeline compilation as a permit."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(detail.get(key) is True for key in _COMPILE_TIMELINES_PERMIT_KEYS):
            raise ValueError(message)


def _refuse_route_live_permit_claims(
    findings: object,
    *,
    message: str = "route_live is not a serving permit",
) -> None:
    """Fail loud if findings treat a live serving route as a portable permit."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(detail.get(key) is True for key in _ROUTE_LIVE_PERMIT_KEYS):
            raise ValueError(message)


def _refuse_replay_run_account_permit_claims(
    findings: object,
    *,
    message: str = "FiReplayRunAccount COMPLETE is not a serving permit",
) -> None:
    """Fail loud if findings treat a completed run account as a permit."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(detail.get(key) is True for key in _REPLAY_RUN_ACCOUNT_PERMIT_KEYS):
            raise ValueError(message)


def _refuse_cnf_replay_dossier_permit_claims(
    findings: object,
    *,
    message: str = "CNFReplayDossier is not a serving permit",
) -> None:
    """Fail loud if findings treat the CNF replay dossier as a permit or owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(detail.get(key) is True for key in _CNF_REPLAY_DOSSIER_PERMIT_KEYS):
            raise ValueError(message)


def _refuse_source_history_qualification_permit_claims(
    findings: object,
    *,
    message: str = (
        "source-history qualification is not a serving permit"
    ),
) -> None:
    """Fail loud if findings treat source-history qualification as a permit."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _SOURCE_HISTORY_QUALIFICATION_PERMIT_KEYS
        ):
            raise ValueError(message)


def _refuse_source_compilation_permit_claims(
    findings: object,
    *,
    message: str = "FiSourceCompilationProduct is not a serving permit",
) -> None:
    """Fail loud if findings treat source compilation as a permit or owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(detail.get(key) is True for key in _SOURCE_COMPILATION_PERMIT_KEYS):
            raise ValueError(message)


def _refuse_cnf_owner_frontier_permit_claims(
    findings: object,
    *,
    message: str = "CNFReplayOwnerFrontier is not a serving permit",
) -> None:
    """Fail loud if findings treat the CNF owner frontier as a permit or owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(detail.get(key) is True for key in _CNF_OWNER_FRONTIER_PERMIT_KEYS):
            raise ValueError(message)


def _refuse_source_read_result_permit_claims(
    findings: object,
    *,
    message: str = "source-read results are not a serving permit",
) -> None:
    """Fail loud if findings treat source-read accounts as a permit or owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(detail.get(key) is True for key in _SOURCE_READ_RESULT_PERMIT_KEYS):
            raise ValueError(message)


def _refuse_write_receipt_permit_claims(
    findings: object,
    *,
    message: str = "write receipts are not a serving permit",
) -> None:
    """Fail loud if findings treat landed write receipts as a permit."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(detail.get(key) is True for key in _WRITE_RECEIPT_PERMIT_KEYS):
            raise ValueError(message)


def _refuse_oracle_selector_permit_claims(
    findings: object,
    *,
    message: str = "oracle selector info is not a serving permit",
) -> None:
    """Fail loud if findings treat oracle selection as a permit or owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(detail.get(key) is True for key in _ORACLE_SELECTOR_PERMIT_KEYS):
            raise ValueError(message)


def _refuse_identity_ledger_permit_claims(
    findings: object,
    *,
    message: str = "identity ledger is not a serving permit",
) -> None:
    """Fail loud if findings treat the lineage ledger as a permit or owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(detail.get(key) is True for key in _IDENTITY_LEDGER_PERMIT_KEYS):
            raise ValueError(message)


def _refuse_temporal_event_permit_claims(
    findings: object,
    *,
    message: str = "temporal events are not a serving permit",
) -> None:
    """Fail loud if findings treat temporal events as a permit or owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(detail.get(key) is True for key in _TEMPORAL_EVENT_PERMIT_KEYS):
            raise ValueError(message)


def _refuse_amendment_temporal_authority_permit_claims(
    findings: object,
    *,
    message: str = "amendment temporal authority is not a serving permit",
) -> None:
    """Fail loud if findings treat amendment temporal authority as a permit."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _AMENDMENT_TEMPORAL_AUTHORITY_PERMIT_KEYS
        ):
            raise ValueError(message)


def _refuse_fixed_entry_into_force_authority_permit_claims(
    findings: object,
    *,
    message: str = (
        "fixed entry-into-force authority is not a serving permit"
    ),
) -> None:
    """Fail loud if findings treat admitted commencement as a permit."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _FIXED_ENTRY_INTO_FORCE_AUTHORITY_PERMIT_KEYS
        ):
            raise ValueError(message)


def _refuse_cross_source_commencement_trigger_permit_claims(
    findings: object,
    *,
    message: str = (
        "cross-source commencement trigger is not a serving permit"
    ),
) -> None:
    """Fail loud if findings treat a later-instrument trigger as a permit."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _CROSS_SOURCE_COMMENCEMENT_TRIGGER_PERMIT_KEYS
        ):
            raise ValueError(message)


def _refuse_activation_rule_permit_claims(
    findings: object,
    *,
    message: str = "activation rule is not a serving permit",
) -> None:
    """Fail loud if findings treat an activation rule as a permit."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(detail.get(key) is True for key in _ACTIVATION_RULE_PERMIT_KEYS):
            raise ValueError(message)


def _refuse_temporal_postprocessing_permit_claims(
    findings: object,
    *,
    message: str = "temporal postprocessing is not a serving permit",
) -> None:
    """Fail loud if findings treat temporal postprocessing as a permit."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True for key in _TEMPORAL_POSTPROCESSING_PERMIT_KEYS
        ):
            raise ValueError(message)


def _refuse_effect_lifecycle_override_permit_claims(
    findings: object,
    *,
    message: str = "effect lifecycle override is not a serving permit",
) -> None:
    """Fail loud if findings treat a lifecycle override as a permit."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _EFFECT_LIFECYCLE_OVERRIDE_PERMIT_KEYS
        ):
            raise ValueError(message)


def _refuse_section_expiry_override_permit_claims(
    findings: object,
    *,
    message: str = "section expiry override is not a serving permit",
) -> None:
    """Fail loud if findings treat a section expiry override as a permit."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True for key in _SECTION_EXPIRY_OVERRIDE_PERMIT_KEYS
        ):
            raise ValueError(message)


def _refuse_primary_timeline_ownership_permit_claims(
    findings: object,
    *,
    message: str = "primary timeline ownership is not a serving permit",
) -> None:
    """Fail loud if findings treat primary timeline ownership as a permit."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _PRIMARY_TIMELINE_OWNERSHIP_PERMIT_KEYS
        ):
            raise ValueError(message)


def _refuse_source_anchor_permit_claims(
    findings: object,
    *,
    message: str = "source anchor is not a serving permit",
) -> None:
    """Fail loud if findings treat a source anchor as a permit."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(detail.get(key) is True for key in _SOURCE_ANCHOR_PERMIT_KEYS):
            raise ValueError(message)


def _refuse_amendment_op_id_account_permit_claims(
    findings: object,
    *,
    message: str = "amendment op-id account is not a serving permit",
) -> None:
    """Fail loud if findings treat an amendment op-id account as a permit."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _AMENDMENT_OP_ID_ACCOUNT_PERMIT_KEYS
        ):
            raise ValueError(message)


def _refuse_excluded_target_state_commencement_permit_claims(
    findings: object,
    *,
    message: str = (
        "excluded target-state commencement is not a serving permit"
    ),
) -> None:
    """Fail loud if findings treat a target-state exclusion as a permit."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _EXCLUDED_TARGET_STATE_COMMENCEMENT_PERMIT_KEYS
        ):
            raise ValueError(message)


def _refuse_source_bundle_admission_permit_claims(
    findings: object,
    *,
    message: str = "source bundle admission is not a serving permit",
) -> None:
    """Fail loud if findings treat source-bundle admission as a permit."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _SOURCE_BUNDLE_ADMISSION_PERMIT_KEYS
        ):
            raise ValueError(message)


def _refuse_cross_act_commencement_permit_claims(
    findings: object,
    *,
    message: str = "cross-act commencement is not a serving permit",
) -> None:
    """Fail loud if findings treat a cross-act commencement as a permit."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _CROSS_ACT_COMMENCEMENT_PERMIT_KEYS
        ):
            raise ValueError(message)


def _refuse_fold_timeline_authority_permit_claims(
    findings: object,
    *,
    message: str = (
        "fold-timeline authority residuals are not a serving permit"
    ),
) -> None:
    """Fail loud if findings treat fold-timeline residuals as a permit."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _FOLD_TIMELINE_AUTHORITY_PERMIT_KEYS
        ):
            raise ValueError(message)


def _refuse_serving_write_withheld_permit_claims(
    findings: object,
    *,
    message: str = (
        "serving_write_withheld=False is not a portable permit"
    ),
) -> None:
    """Fail loud if findings treat a live write as a portable permit."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _SERVING_WRITE_WITHHELD_PERMIT_KEYS
        ):
            raise ValueError(message)


def _refuse_cutover_completeness_release_claims(
    findings: object,
    *,
    message: str = "cutover completeness is not a serving release",
) -> None:
    """Fail loud if findings treat complete cutover checks as a release."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True for key in _CUTOVER_COMPLETENESS_RELEASE_KEYS
        ):
            raise ValueError(message)


def _refuse_source_effect_stream_permit_claims(
    findings: object,
    *,
    message: str = (
        "source effects and lifecycle events are not a serving permit"
    ),
) -> None:
    """Fail loud if findings treat effect streams as a permit or release."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True for key in _SOURCE_EFFECT_STREAM_PERMIT_KEYS
        ):
            raise ValueError(message)


def _refuse_amendment_transaction_rollback_permit_claims(
    findings: object,
    *,
    message: str = (
        "amendment transaction rollback is not a serving permit"
    ),
) -> None:
    """Fail loud if findings treat a rollback account as a permit."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _AMENDMENT_TRANSACTION_ROLLBACK_PERMIT_KEYS
        ):
            raise ValueError(message)


def _refuse_fold_timeline_authority_audit_permit_claims(
    findings: object,
    *,
    message: str = "fold-timeline authority audit is not a serving permit",
) -> None:
    """Fail loud if findings treat the fold-timeline audit as a permit."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _FOLD_TIMELINE_AUTHORITY_AUDIT_PERMIT_KEYS
        ):
            raise ValueError(message)


def _refuse_statute_graph_permit_claims(
    findings: object,
    *,
    message: str = "statute graph is not a serving permit",
) -> None:
    """Fail loud if findings treat the statute graph as a permit."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(detail.get(key) is True for key in _STATUTE_GRAPH_PERMIT_KEYS):
            raise ValueError(message)


def _refuse_post_pit_projection_permit_claims(
    findings: object,
    *,
    message: str = "post-PIT projections are not a serving permit",
) -> None:
    """Fail loud if findings treat post-PIT projections as a permit."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True for key in _POST_PIT_PROJECTION_PERMIT_KEYS
        ):
            raise ValueError(message)


def _refuse_unproved_roots_permit_claims(
    findings: object,
    *,
    message: str = (
        "unproved branch, transaction, and after-state roots "
        "are not serving owners"
    ),
) -> None:
    """Fail loud if findings treat unproved roots as a permit or owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(detail.get(key) is True for key in _UNPROVED_ROOTS_PERMIT_KEYS):
            raise ValueError(message)


def _refuse_compile_phase_result_permit_claims(
    findings: object,
    *,
    message: str = "compile PhaseResult is not a serving permit",
) -> None:
    """Fail loud if findings treat compile PhaseResult as a permit or owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True for key in _COMPILE_PHASE_RESULT_PERMIT_KEYS
        ):
            raise ValueError(message)


def _refuse_source_adjudication_permit_claims(
    findings: object,
    *,
    message: str = "source adjudication is not a serving permit",
) -> None:
    """Fail loud if findings treat source adjudication as a permit or owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True for key in _SOURCE_ADJUDICATION_PERMIT_KEYS
        ):
            raise ValueError(message)


def _refuse_replay_metadata_sink_permit_claims(
    findings: object,
    *,
    message: str = "replay metadata sink is not a serving permit",
) -> None:
    """Fail loud if findings treat the metadata sink as a permit or owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True for key in _REPLAY_METADATA_SINK_PERMIT_KEYS
        ):
            raise ValueError(message)


def _refuse_effect_relation_permit_claims(
    findings: object,
    *,
    message: str = "effect relations are not a serving permit",
) -> None:
    """Fail loud if findings treat effect relations as a permit or owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(detail.get(key) is True for key in _EFFECT_RELATION_PERMIT_KEYS):
            raise ValueError(message)


def _refuse_expression_source_pair_permit_claims(
    findings: object,
    *,
    message: str = "expression source pair is not a serving permit",
) -> None:
    """Fail loud if findings treat the expression pair as a permit or owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True for key in _EXPRESSION_SOURCE_PAIR_PERMIT_KEYS
        ):
            raise ValueError(message)


def _refuse_expression_payload_source_ir_permit_claims(
    findings: object,
    *,
    message: str = "expression payload source IR is not a serving permit",
) -> None:
    """Fail loud if findings treat the payload IR as a permit or owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _EXPRESSION_PAYLOAD_SOURCE_IR_PERMIT_KEYS
        ):
            raise ValueError(message)


def _refuse_absence_admission_context_permit_claims(
    findings: object,
    *,
    message: str = "absence admission context is not a serving permit",
) -> None:
    """Fail loud if findings treat absence admission as a permit or owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _ABSENCE_ADMISSION_CONTEXT_PERMIT_KEYS
        ):
            raise ValueError(message)


def _refuse_fi_sv_effect_terminal_permit_claims(
    findings: object,
    *,
    message: str = "FI/SV effect terminals are not a serving permit",
) -> None:
    """Fail loud if findings treat FI/SV terminals as a permit or owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True for key in _FI_SV_EFFECT_TERMINAL_PERMIT_KEYS
        ):
            raise ValueError(message)


def _refuse_materialization_coverage_permit_claims(
    findings: object,
    *,
    message: str = "materialization coverage is not a serving permit",
) -> None:
    """Fail loud if findings treat PIT coverage as a permit or owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _MATERIALIZATION_COVERAGE_PERMIT_KEYS
        ):
            raise ValueError(message)


def _refuse_replay_product_state_permit_claims(
    findings: object,
    *,
    message: str = (
        "replay fold and materialized states are not a serving permit"
    ),
) -> None:
    """Fail loud if findings treat fold/PIT ReplayState as a permit."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True for key in _REPLAY_PRODUCT_STATE_PERMIT_KEYS
        ):
            raise ValueError(message)


def _refuse_migration_event_stream_permit_claims(
    findings: object,
    *,
    message: str = "migration events are not a serving permit",
) -> None:
    """Fail loud if findings treat migration events as a permit or owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _MIGRATION_EVENT_STREAM_PERMIT_KEYS
        ):
            raise ValueError(message)


def _refuse_statute_context_permit_claims(
    findings: object,
    *,
    message: str = "StatuteContext is not a serving permit",
) -> None:
    """Fail loud if findings treat StatuteContext as a permit or owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(detail.get(key) is True for key in _STATUTE_CONTEXT_PERMIT_KEYS):
            raise ValueError(message)


def _refuse_work_identity_binding_permit_claims(
    findings: object,
    *,
    message: str = "base work identity binding is not a serving permit",
) -> None:
    """Fail loud if findings treat work identity as a permit or owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True for key in _WORK_IDENTITY_BINDING_PERMIT_KEYS
        ):
            raise ValueError(message)


def _refuse_original_body_tree_permit_claims(
    findings: object,
    *,
    message: str = "original-body source tree is not a serving permit",
) -> None:
    """Fail loud if findings treat the last-resort lxml parse as a permit."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True for key in _ORIGINAL_BODY_TREE_PERMIT_KEYS
        ):
            raise ValueError(message)


def _refuse_serialize_text_permit_claims(
    findings: object,
    *,
    message: str = "serialized PIT text is not a serving permit",
) -> None:
    """Fail loud if findings treat serialize_text as a permit or owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(detail.get(key) is True for key in _SERIALIZE_TEXT_PERMIT_KEYS):
            raise ValueError(message)


def _refuse_replay_result_ir_permit_claims(
    findings: object,
    *,
    message: str = "ReplayResult.ir is not a serving permit",
) -> None:
    """Fail loud if findings treat ReplayResult.ir as a permit or owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True for key in _REPLAY_RESULT_IR_PERMIT_KEYS
        ):
            raise ValueError(message)


def _refuse_attachment_supplement_permit_claims(
    findings: object,
    *,
    message: str = "attachment supplements are not a serving permit",
) -> None:
    """Fail loud if findings treat attachment PDFs as a permit or owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True for key in _ATTACHMENT_SUPPLEMENT_PERMIT_KEYS
        ):
            raise ValueError(message)


def _refuse_physical_occurrence_permit_claims(
    findings: object,
    *,
    message: str = (
        "source-revision physical occurrences are not a serving permit"
    ),
) -> None:
    """Fail loud if findings treat physical occurrences as a permit."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True for key in _PHYSICAL_OCCURRENCE_PERMIT_KEYS
        ):
            raise ValueError(message)


def _refuse_source_normalization_permit_claims(
    findings: object,
    *,
    message: str = "source normalization facts are not a serving permit",
) -> None:
    """Fail loud if findings treat normalization evidence as a permit."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True for key in _SOURCE_NORMALIZATION_PERMIT_KEYS
        ):
            raise ValueError(message)


def _refuse_ingest_metadata_permit_claims(
    findings: object,
    *,
    message: str = "ingest metadata is not a serving permit",
) -> None:
    """Fail loud if findings treat ingest metadata as a permit or owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(detail.get(key) is True for key in _INGEST_METADATA_PERMIT_KEYS):
            raise ValueError(message)


def _refuse_projection_row_permit_claims(
    findings: object,
    *,
    message: str = "projection rows are not a serving permit",
) -> None:
    """Fail loud if findings treat projection rows as a permit or owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(detail.get(key) is True for key in _PROJECTION_ROW_PERMIT_KEYS):
            raise ValueError(message)


def _refuse_find_section_permit_claims(
    findings: object,
    *,
    message: str = "ReplayResult.find_section is not a serving permit",
) -> None:
    """Fail loud if findings treat find_section as a permit or owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(detail.get(key) is True for key in _FIND_SECTION_PERMIT_KEYS):
            raise ValueError(message)


def _refuse_indexed_snapshot_permit_claims(
    findings: object,
    *,
    message: str = "IndexedTreeSnapshot is not a serving permit",
) -> None:
    """Fail loud if findings treat the indexed snapshot as a permit."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True for key in _INDEXED_SNAPSHOT_PERMIT_KEYS
        ):
            raise ValueError(message)


def _refuse_replay_state_index_permit_claims(
    findings: object,
    *,
    message: str = "ReplayState indexes are not a serving permit",
) -> None:
    """Fail loud if findings treat label indexes as a permit or owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True for key in _REPLAY_STATE_INDEX_PERMIT_KEYS
        ):
            raise ValueError(message)


def _refuse_replay_result_identity_permit_claims(
    findings: object,
    *,
    message: str = "ReplayResult identity is not a serving permit",
) -> None:
    """Fail loud if findings treat display identity as a permit or owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _REPLAY_RESULT_IDENTITY_PERMIT_KEYS
        ):
            raise ValueError(message)


def _refuse_replay_state_lookup_permit_claims(
    findings: object,
    *,
    message: str = "ReplayState lookups are not a serving permit",
) -> None:
    """Fail loud if findings treat find/resolve/find_node as a permit."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True for key in _REPLAY_STATE_LOOKUP_PERMIT_KEYS
        ):
            raise ValueError(message)


def _refuse_materialization_spec_permit_claims(
    findings: object,
    *,
    message: str = "materialization spec is not a serving permit",
) -> None:
    """Fail loud if findings treat the PIT spec as a permit or owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True for key in _MATERIALIZATION_SPEC_PERMIT_KEYS
        ):
            raise ValueError(message)


def _refuse_find_section_path_permit_claims(
    findings: object,
    *,
    message: str = "ReplayState.find_section_path is not a serving permit",
) -> None:
    """Fail loud if findings treat find_section_path as a permit or owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True for key in _FIND_SECTION_PATH_PERMIT_KEYS
        ):
            raise ValueError(message)


def _refuse_timeline_population_permit_claims(
    findings: object,
    *,
    message: str = (
        "materialized timeline population is not a serving permit"
    ),
) -> None:
    """Fail loud if findings treat the PIT population as a permit."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True for key in _TIMELINE_POPULATION_PERMIT_KEYS
        ):
            raise ValueError(message)


def _refuse_indexed_lookup_permit_claims(
    findings: object,
    *,
    message: str = "ReplayState indexed lookups are not a serving permit",
) -> None:
    """Fail loud if findings treat indexed lookups as a permit or owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(detail.get(key) is True for key in _INDEXED_LOOKUP_PERMIT_KEYS):
            raise ValueError(message)


def _refuse_replay_result_timelines_permit_claims(
    findings: object,
    *,
    message: str = "ReplayResult.timelines is not a serving permit",
) -> None:
    """Fail loud if findings treat compiled timelines as a permit or owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _REPLAY_RESULT_TIMELINES_PERMIT_KEYS
        ):
            raise ValueError(message)


def _refuse_duplicate_section_label_permit_claims(
    findings: object,
    *,
    message: str = (
        "ReplayState.duplicate_section_labels is not a serving permit"
    ),
) -> None:
    """Fail loud if findings treat duplicate-label cache as a permit."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _DUPLICATE_SECTION_LABEL_PERMIT_KEYS
        ):
            raise ValueError(message)


def _refuse_materialization_stage_permit_claims(
    findings: object,
    *,
    message: str = "materialization stage is not a serving permit",
) -> None:
    """Fail loud if findings treat materialization StageResult as a permit."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _MATERIALIZATION_STAGE_PERMIT_KEYS
        ):
            raise ValueError(message)


def _refuse_replay_state_revision_permit_claims(
    findings: object,
    *,
    message: str = "ReplayState revision is not a serving permit",
) -> None:
    """Fail loud if findings treat snapshot_rev/revision as a permit."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _REPLAY_STATE_REVISION_PERMIT_KEYS
        ):
            raise ValueError(message)


def _refuse_structural_canonical_stage_permit_claims(
    findings: object,
    *,
    message: str = (
        "structural and canonical-op stages are not a serving permit"
    ),
) -> None:
    """Fail loud if findings treat those StageResult fields as a permit."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _STRUCTURAL_CANONICAL_STAGE_PERMIT_KEYS
        ):
            raise ValueError(message)


def _refuse_apply_outcome_consistency_owner_claims(
    findings: object,
    *,
    message: str = "apply-outcome consistency is not a serving owner",
) -> None:
    """Fail loud if findings treat the consistency carrier as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _APPLY_OUTCOME_CONSISTENCY_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_strict_assessment_owner_claims(
    findings: object,
    *,
    message: str = "strict assessment is not a serving owner",
) -> None:
    """Fail loud if findings treat strict assessment as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(detail.get(key) is True for key in _STRICT_ASSESSMENT_OWNER_KEYS):
            raise ValueError(message)


def _refuse_replay_result_findings_owner_claims(
    findings: object,
    *,
    message: str = "ReplayResult.findings is not a serving owner",
) -> None:
    """Fail loud if findings treat the findings ledger as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _REPLAY_RESULT_FINDINGS_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_lookup_cache_products_owner_claims(
    findings: object,
    *,
    message: str = (
        "lookup caches and ReplayResult.products are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat caches or the products bag as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _LOOKUP_CACHE_PRODUCTS_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_replay_state_ir_component_owner_claims(
    findings: object,
    *,
    message: str = (
        "ReplayState.ir and run component accounts are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat fold IR or component accounts as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _REPLAY_STATE_IR_COMPONENT_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_run_subject_coverage_owner_claims(
    findings: object,
    *,
    message: str = (
        "run subject and component coverage are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat subject or coverage as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True for key in _RUN_SUBJECT_COVERAGE_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_run_component_status_owner_claims(
    findings: object,
    *,
    message: str = "run and component status are not a serving owner",
) -> None:
    """Fail loud if findings treat run or component status as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True for key in _RUN_COMPONENT_STATUS_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_run_component_authority_surface_owner_claims(
    findings: object,
    *,
    message: str = (
        "run component identity and AuthoritySurface are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat component identity or authority as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _RUN_COMPONENT_AUTHORITY_SURFACE_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_execution_authorization_neutral_owner_claims(
    findings: object,
    *,
    message: str = (
        "ExecutionAuthorization and NEUTRAL_AUTHORITY are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those authority carriers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _EXECUTION_AUTHORIZATION_NEUTRAL_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_authorization_status_proofs_admission_owner_claims(
    findings: object,
    *,
    message: str = (
        "authorization status and source admission are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those nested fields as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _AUTHORIZATION_STATUS_PROOFS_ADMISSION_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_authorization_rule_admission_status_owner_claims(
    findings: object,
    *,
    message: str = (
        "authorization rule, owner phase, and admission status "
        "are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those nested fields as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _AUTHORIZATION_RULE_ADMISSION_STATUS_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_disposition_policy_owner_claims(
    findings: object,
    *,
    message: str = "disposition and policy id are not a serving owner",
) -> None:
    """Fail loud if findings treat those nested fields as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True for key in _DISPOSITION_POLICY_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_validator_default_lane_owner_claims(
    findings: object,
    *,
    message: str = (
        "validator status, safe default, and source lane "
        "are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those nested fields as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _VALIDATOR_DEFAULT_LANE_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_detail_attestation_default_owner_claims(
    findings: object,
    *,
    message: str = (
        "authorization detail and admission attestations "
        "are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those nested fields as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _DETAIL_ATTESTATION_DEFAULT_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_admission_detail_stage_evidence_owner_claims(
    findings: object,
    *,
    message: str = (
        "admission detail and stage evidence are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those nested fields as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _ADMISSION_DETAIL_STAGE_EVIDENCE_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_stage_findings_coverage_value_owner_claims(
    findings: object,
    *,
    message: str = (
        "stage findings, coverage, and value are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those nested fields as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _STAGE_FINDINGS_COVERAGE_VALUE_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_blocking_residual_replay_state_owner_claims(
    findings: object,
    *,
    message: str = (
        "blocking residual and replay state accessor are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those nested fields as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _BLOCKING_RESIDUAL_REPLAY_STATE_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_chapter_part_materialized_state_owner_claims(
    findings: object,
    *,
    message: str = (
        "chapter lookup, part lookup, and materialized state "
        "are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those nested fields as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _CHAPTER_PART_MATERIALIZED_STATE_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_replay_fold_state_accessor_owner_claims(
    findings: object,
    *,
    message: str = (
        "replay fold state accessor and with_ir are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those nested fields as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _REPLAY_FOLD_STATE_ACCESSOR_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_replaced_provision_subtree_index_owner_claims(
    findings: object,
    *,
    message: str = (
        "replaced provision subtree index is not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat that constructor as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _REPLACED_PROVISION_SUBTREE_INDEX_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_apply_runtime_subtree_index_owner_claims(
    findings: object,
    *,
    message: str = (
        "apply-runtime subtree index wrappers are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those wrappers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _APPLY_RUNTIME_SUBTREE_INDEX_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_apply_runtime_label_path_owner_claims(
    findings: object,
    *,
    message: str = (
        "apply-runtime label and path helpers are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _APPLY_RUNTIME_LABEL_PATH_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_group_path_hint_identity_ledger_owner_claims(
    findings: object,
    *,
    message: str = (
        "group path hint and products identity ledger "
        "are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those nested fields as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _GROUP_PATH_HINT_IDENTITY_LEDGER_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_placeholder_path_structural_aggregate_owner_claims(
    findings: object,
    *,
    message: str = (
        "placeholder path preference and structural stage aggregate "
        "are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _PLACEHOLDER_PATH_STRUCTURAL_AGGREGATE_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_unique_section_path_canonical_aggregate_owner_claims(
    findings: object,
    *,
    message: str = (
        "unique substantive section path and canonical-op aggregate "
        "are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _UNIQUE_SECTION_PATH_CANONICAL_AGGREGATE_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_snapshot_source_identity_owner_claims(
    findings: object,
    *,
    message: str = (
        "snapshot source, op id, and identity lookup are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _SNAPSHOT_SOURCE_IDENTITY_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_live_fold_snapshot_timeline_safe_owner_claims(
    findings: object,
    *,
    message: str = (
        "live-fold section snapshot and timeline-safe ops check "
        "are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _LIVE_FOLD_SNAPSHOT_TIMELINE_SAFE_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_snapshot_path_tuple_label_norm_owner_claims(
    findings: object,
    *,
    message: str = (
        "snapshot path-tuple dedup and label norm are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _SNAPSHOT_PATH_TUPLE_LABEL_NORM_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_slot_identity_norm_child_snapshot_owner_claims(
    findings: object,
    *,
    message: str = (
        "slot identity norm and child snapshot ids are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _SLOT_IDENTITY_NORM_CHILD_SNAPSHOT_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_snapshot_ownership_classifier_owner_claims(
    findings: object,
    *,
    message: str = (
        "snapshot ownership classifiers are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those classifiers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _SNAPSHOT_OWNERSHIP_CLASSIFIER_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_snapshot_stamp_identity_owner_claims(
    findings: object,
    *,
    message: str = (
        "snapshot stamp and identity helpers are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _SNAPSHOT_STAMP_IDENTITY_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_snapshot_lookup_index_owner_claims(
    findings: object,
    *,
    message: str = (
        "snapshot lookup and index helpers are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _SNAPSHOT_LOOKUP_INDEX_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_committed_history_snapshot_recognizer_owner_claims(
    findings: object,
    *,
    message: str = (
        "committed-history snapshot recognizers are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those recognizers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _COMMITTED_HISTORY_SNAPSHOT_RECOGNIZER_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_expired_temporary_snapshot_merge_owner_claims(
    findings: object,
    *,
    message: str = (
        "expired-temporary snapshot merge helpers are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _EXPIRED_TEMPORARY_SNAPSHOT_MERGE_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_merge_base_and_history_owner_claims(
    findings: object,
    *,
    message: str = (
        "merge-base and history helpers are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _MERGE_BASE_HISTORY_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_base_ir_history_owner_claims(
    findings: object,
    *,
    message: str = (
        "base-IR history helpers are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _BASE_IR_HISTORY_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_timeline_target_helper_owner_claims(
    findings: object,
    *,
    message: str = (
        "timeline target helpers are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _TIMELINE_TARGET_HELPER_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_payload_timeline_helper_owner_claims(
    findings: object,
    *,
    message: str = (
        "payload timeline helpers are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _PAYLOAD_TIMELINE_HELPER_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_snapshot_payload_surface_owner_claims(
    findings: object,
    *,
    message: str = (
        "snapshot payload surface helpers are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _SNAPSHOT_PAYLOAD_SURFACE_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_payload_destination_helper_owner_claims(
    findings: object,
    *,
    message: str = (
        "payload destination helpers are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _PAYLOAD_DESTINATION_HELPER_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_target_scope_helper_owner_claims(
    findings: object,
    *,
    message: str = (
        "target scope helpers are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _TARGET_SCOPE_HELPER_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_scope_kind_helper_owner_claims(
    findings: object,
    *,
    message: str = (
        "scope kind helpers are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _SCOPE_KIND_HELPER_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_insert_parent_helper_owner_claims(
    findings: object,
    *,
    message: str = (
        "insert parent helpers are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _INSERT_PARENT_HELPER_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_subsection_slot_assignment_owner_claims(
    findings: object,
    *,
    message: str = (
        "subsection slot assignment is not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat that wrapper as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _SUBSECTION_SLOT_ASSIGNMENT_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_payload_normalize_slot_assignment_owner_claims(
    findings: object,
    *,
    message: str = (
        "payload-normalize slot assignment is not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _PAYLOAD_NORMALIZE_SLOT_ASSIGNMENT_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_payload_normalize_slot_input_owner_claims(
    findings: object,
    *,
    message: str = (
        "payload-normalize slot inputs are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _PAYLOAD_NORMALIZE_SLOT_INPUT_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_payload_normalize_mixed_sparse_owner_claims(
    findings: object,
    *,
    message: str = (
        "payload-normalize mixed-sparse helpers are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _PAYLOAD_NORMALIZE_MIXED_SPARSE_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_payload_normalize_row_anchor_owner_claims(
    findings: object,
    *,
    message: str = (
        "payload-normalize row-anchor helpers are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _PAYLOAD_NORMALIZE_ROW_ANCHOR_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_payload_normalize_row_table_owner_claims(
    findings: object,
    *,
    message: str = (
        "payload-normalize row-table helpers are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _PAYLOAD_NORMALIZE_ROW_TABLE_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_payload_normalize_province_table_owner_claims(
    findings: object,
    *,
    message: str = (
        "payload-normalize province-table helpers are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _PAYLOAD_NORMALIZE_PROVINCE_TABLE_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_payload_normalize_table_row_rewrite_owner_claims(
    findings: object,
    *,
    message: str = (
        "payload-normalize table-row rewrite helpers are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _PAYLOAD_NORMALIZE_TABLE_ROW_REWRITE_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_payload_normalize_ordered_list_rewrite_owner_claims(
    findings: object,
    *,
    message: str = (
        "payload-normalize ordered-list rewrite helpers are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _PAYLOAD_NORMALIZE_ORDERED_LIST_REWRITE_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_payload_normalize_named_row_repeal_owner_claims(
    findings: object,
    *,
    message: str = (
        "payload-normalize named-row repeal helpers are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _PAYLOAD_NORMALIZE_NAMED_ROW_REPEAL_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_payload_normalize_ordered_list_key_owner_claims(
    findings: object,
    *,
    message: str = (
        "payload-normalize ordered-list key helpers are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _PAYLOAD_NORMALIZE_ORDERED_LIST_KEY_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_payload_normalize_live_elaboration_owner_claims(
    findings: object,
    *,
    message: str = (
        "payload-normalize live elaboration is not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _PAYLOAD_NORMALIZE_LIVE_ELABORATION_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_payload_normalize_intro_list_owner_claims(
    findings: object,
    *,
    message: str = (
        "payload-normalize intro-list helpers are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _PAYLOAD_NORMALIZE_INTRO_LIST_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_payload_normalize_intro_fold_owner_claims(
    findings: object,
    *,
    message: str = (
        "payload-normalize intro-fold helpers are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _PAYLOAD_NORMALIZE_INTRO_FOLD_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_payload_normalize_split_target_owner_claims(
    findings: object,
    *,
    message: str = (
        "payload-normalize split-target helpers are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _PAYLOAD_NORMALIZE_SPLIT_TARGET_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_payload_normalize_carried_subsection_owner_claims(
    findings: object,
    *,
    message: str = (
        "payload-normalize carried-subsection helpers are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _PAYLOAD_NORMALIZE_CARRIED_SUBSECTION_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_payload_normalize_container_pruning_owner_claims(
    findings: object,
    *,
    message: str = (
        "payload-normalize container-pruning helpers are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _PAYLOAD_NORMALIZE_CONTAINER_PRUNING_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_payload_normalize_frontend_split_rebase_owner_claims(
    findings: object,
    *,
    message: str = (
        "payload-normalize frontend-split rebase helpers are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _PAYLOAD_NORMALIZE_FRONTEND_SPLIT_REBASE_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_payload_normalize_sparse_rebase_owner_claims(
    findings: object,
    *,
    message: str = (
        "payload-normalize sparse-rebase helpers are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _PAYLOAD_NORMALIZE_SPARSE_REBASE_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_payload_normalize_omission_split_owner_claims(
    findings: object,
    *,
    message: str = (
        "payload-normalize omission-split helpers are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _PAYLOAD_NORMALIZE_OMISSION_SPLIT_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_payload_normalize_redundant_item_owner_claims(
    findings: object,
    *,
    message: str = (
        "payload-normalize redundant-item helpers are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _PAYLOAD_NORMALIZE_REDUNDANT_ITEM_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_payload_normalize_slot_assign_internal_owner_claims(
    findings: object,
    *,
    message: str = (
        "payload-normalize slot-assignment internals are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _PAYLOAD_NORMALIZE_SLOT_ASSIGN_INTERNAL_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_payload_normalize_item_matched_slot_owner_claims(
    findings: object,
    *,
    message: str = (
        "payload-normalize item-matched slot helpers are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _PAYLOAD_NORMALIZE_ITEM_MATCHED_SLOT_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_payload_normalize_dense_lettered_slot_owner_claims(
    findings: object,
    *,
    message: str = (
        "payload-normalize dense-lettered slot helpers are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _PAYLOAD_NORMALIZE_DENSE_LETTERED_SLOT_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_payload_normalize_numbered_table_fallback_owner_claims(
    findings: object,
    *,
    message: str = (
        "payload-normalize numbered-table fallback helpers are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _PAYLOAD_NORMALIZE_NUMBERED_TABLE_FALLBACK_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_payload_normalize_intro_insert_slot_owner_claims(
    findings: object,
    *,
    message: str = (
        "payload-normalize intro-insert slot helpers are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _PAYLOAD_NORMALIZE_INTRO_INSERT_SLOT_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_payload_normalize_remaining_insert_renumber_owner_claims(
    findings: object,
    *,
    message: str = (
        "payload-normalize remaining-insert renumber helpers are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _PAYLOAD_NORMALIZE_REMAINING_INSERT_RENUMBER_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_payload_normalize_intro_subparagraph_owner_claims(
    findings: object,
    *,
    message: str = (
        "payload-normalize intro-subparagraph helpers are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _PAYLOAD_NORMALIZE_INTRO_SUBPARAGRAPH_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_payload_normalize_flattened_list_owner_claims(
    findings: object,
    *,
    message: str = (
        "payload-normalize flattened-list helpers are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _PAYLOAD_NORMALIZE_FLATTENED_LIST_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_payload_normalize_heading_normalization_owner_claims(
    findings: object,
    *,
    message: str = (
        "payload-normalize heading-normalization helpers are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _PAYLOAD_NORMALIZE_HEADING_NORMALIZATION_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_payload_normalize_heading_adjacent_owner_claims(
    findings: object,
    *,
    message: str = (
        "payload-normalize heading-adjacent helpers are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _PAYLOAD_NORMALIZE_HEADING_ADJACENT_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_payload_normalize_flattened_list_collapse_owner_claims(
    findings: object,
    *,
    message: str = (
        "payload-normalize flattened-list collapse internals are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _PAYLOAD_NORMALIZE_FLATTENED_LIST_COLLAPSE_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_payload_normalize_append_tail_owner_claims(
    findings: object,
    *,
    message: str = (
        "payload-normalize append-tail helpers are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _PAYLOAD_NORMALIZE_APPEND_TAIL_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_payload_normalize_single_item_tail_owner_claims(
    findings: object,
    *,
    message: str = (
        "payload-normalize single-item tail classifiers are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _PAYLOAD_NORMALIZE_SINGLE_ITEM_TAIL_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_payload_normalize_intro_list_subsection_owner_claims(
    findings: object,
    *,
    message: str = (
        "payload-normalize intro-list subsection classifiers are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _PAYLOAD_NORMALIZE_INTRO_LIST_SUBSECTION_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_payload_normalize_numbered_paragraph_sequence_owner_claims(
    findings: object,
    *,
    message: str = (
        "payload-normalize numbered-paragraph sequence helpers are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _PAYLOAD_NORMALIZE_NUMBERED_PARAGRAPH_SEQUENCE_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_payload_normalize_list_item_sentence_split_owner_claims(
    findings: object,
    *,
    message: str = (
        "payload-normalize list-item sentence-split helpers are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _PAYLOAD_NORMALIZE_LIST_ITEM_SENTENCE_SPLIT_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_payload_normalize_subsection_label_shift_owner_claims(
    findings: object,
    *,
    message: str = (
        "payload-normalize subsection-label shift helpers are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _PAYLOAD_NORMALIZE_SUBSECTION_LABEL_SHIFT_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_payload_normalize_intro_list_ir_owner_claims(
    findings: object,
    *,
    message: str = (
        "payload-normalize intro-list IR classifiers are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _PAYLOAD_NORMALIZE_INTRO_LIST_IR_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_payload_normalize_text_table_row_owner_claims(
    findings: object,
    *,
    message: str = (
        "payload-normalize text-table-row helpers are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _PAYLOAD_NORMALIZE_TEXT_TABLE_ROW_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_payload_normalize_content_only_table_row_owner_claims(
    findings: object,
    *,
    message: str = (
        "payload-normalize content-only table-row collectors are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _PAYLOAD_NORMALIZE_CONTENT_ONLY_TABLE_ROW_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_payload_normalize_sparse_plain_shell_continuation_owner_claims(
    findings: object,
    *,
    message: str = (
        "payload-normalize sparse-plain shell continuation helpers are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _PAYLOAD_NORMALIZE_SPARSE_PLAIN_SHELL_CONTINUATION_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_payload_normalize_omission_node_owner_claims(
    findings: object,
    *,
    message: str = (
        "payload-normalize omission-node helpers are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _PAYLOAD_NORMALIZE_OMISSION_NODE_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_payload_normalize_completeness_classification_owner_claims(
    findings: object,
    *,
    message: str = (
        "payload-normalize completeness-classification helpers are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _PAYLOAD_NORMALIZE_COMPLETENESS_CLASSIFICATION_OWNER_KEYS
        ):
            raise ValueError(message)


def _refuse_payload_normalize_unsupported_payload_owner_claims(
    findings: object,
    *,
    message: str = (
        "payload-normalize unsupported-payload helpers are not a serving owner"
    ),
) -> None:
    """Fail loud if findings treat those helpers as an owner."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(
            detail.get(key) is True
            for key in _PAYLOAD_NORMALIZE_UNSUPPORTED_PAYLOAD_OWNER_KEYS
        ):
            raise ValueError(message)


_ENVELOPE_GRANT_KEYS = (
    "apply_envelope_authorizes_mutation",
    "compiled_envelope_authorizes",
    "envelope_identity_authorizes_mutation",
)


def _refuse_envelope_grant_findings(
    findings: object,
    *,
    message: str = (
        "compile envelope identity is not a second serving action owner"
    ),
) -> None:
    """Fail loud if findings treat leftover op_id/label identity as a grant."""

    if findings is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    if type(findings) is not list and type(findings) is not tuple:
        raise TypeError("findings must be a sequence")
    from collections.abc import Mapping

    from lawvm.core.phase_result import Finding

    for finding in findings:
        if type(finding) is not Finding:
            raise TypeError("findings must contain Finding values")
        detail = finding.detail
        if not isinstance(detail, Mapping):
            continue
        if any(detail.get(key) is True for key in _ENVELOPE_GRANT_KEYS):
            raise ValueError(message)


def refuse_selected_family_compile_envelope(
    *,
    receipts: object,
    compiled_ops: object,
    resolved_ops: object = None,
    opted_in: bool,
    findings: object = None,
) -> None:
    """Fail loud if leftover compile/apply envelope identity acts as an owner.

    Compile may still emit generic ``ResolvedOp`` artifacts and apply
    envelope fields (``op_id``, section label). Those leftovers are not a
    second serving action owner. Temporal postprocessing cannot reintroduce
    selected-family identity on an opted-in serving write, and cannot delete
    it on the default unpaid route.
    """

    if type(opted_in) is not bool:
        raise TypeError("opted_in must be bool")
    _refuse_envelope_grant_findings(findings)
    labels = _selected_family_identity_labels(compiled_ops, resolved_ops)
    if (
        opted_in
        and process_path_has_any_serving_receipt(receipts)
        and labels
    ):
        raise ValueError(
            "compile envelope identity is not a second serving action owner"
        )
    if not opted_in and labels != SELECTED_FAMILY_LABELS:
        raise ValueError(
            "default unpaid process path must retain selected-family "
            "ResolvedOp identity"
        )


def refuse_selected_family_replay_xml_route(
    *,
    source_formula_request: object = None,
    receipts: object = None,
    compiled_ops: object = None,
) -> None:
    """Fail loud if replay_xml opts into serving or drops unpaid identity.

    ``replay_xml`` is the maintained default unpaid orchestration. It does
    not carry a source-formula request, cannot land serving Replace
    receipts, and must retain selected-family compiled identity when that
    compile list is present.
    """

    if source_formula_request is not None:
        raise ValueError("replay_xml is not a serving cutover")
    if process_path_has_any_serving_receipt(receipts):
        raise ValueError("replay_xml is not a serving cutover")
    if compiled_ops is None:
        return
    labels = selected_family_compiled_replace_labels(compiled_ops)
    if labels != SELECTED_FAMILY_LABELS:
        raise ValueError(
            "replay_xml must retain selected-family ResolvedOp identity"
        )


def refuse_selected_family_replay_pit_release(
    *,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if replay PIT/timeline products claim a serving release.

    ``compile_timelines`` / ``compile_timelines_ex`` / ``materialize_pit_ex``
    remain the B-history owners. Product assembly after process is not a
    serving release and not a Packet 3 replacement owner.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    try:
        ids = tuple(amendment_ids)
    except TypeError as exc:
        raise TypeError("amendment_ids must be a sequence") from exc
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    _refuse_grant_shaped_findings(
        findings,
        message="replay PIT products are not a serving permit",
    )
    _refuse_retained_surface_release_claims(findings)


def refuse_selected_family_apply_outcome_consistency(
    *,
    consistency: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if apply-outcome CONSISTENT claims a serving permit.

    ``ApplyOutcomeConsistency`` is landed-write evidence. ``CONSISTENT``
    cannot authorize mutation or release serving. The certificate
    clean-claim that branches on this carrier is not a serving release.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    if consistency is not None:
        from lawvm.finland.apply_replay_authorization import (
            ApplyOutcomeConsistency,
        )

        if type(consistency) is not ApplyOutcomeConsistency:
            raise TypeError(
                "consistency must be ApplyOutcomeConsistency or None"
            )
        if consistency.authorizes_mutation is not False:
            raise ValueError(
                "apply-outcome CONSISTENT is not a serving permit"
            )
        for name in ("releases_serving", "effect_execution_authorization"):
            if hasattr(consistency, name) and getattr(consistency, name) is True:
                raise ValueError(
                    "apply-outcome CONSISTENT is not a serving permit"
                )
    _refuse_grant_shaped_findings(
        findings,
        message="apply-outcome CONSISTENT is not a serving permit",
    )
    _refuse_consistency_release_claims(findings)


def refuse_selected_family_replay_result(
    *,
    result: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if ReplayResult/ReplayProducts success claims a serving permit.

    A completed ``ReplayResult`` with assembled ``ReplayProducts`` is the
    unpaid replay product. Returning it, a complete run account, or a
    clean product bundle does not authorize mutation or release serving.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    from lawvm.finland.replay_products import ReplayProducts
    from lawvm.finland.statute import ReplayResult

    if type(result) is not ReplayResult:
        raise TypeError("result must be ReplayResult")
    if type(result.products) is not ReplayProducts:
        raise TypeError("result.products must be ReplayProducts")
    carriers: tuple[object, ...] = (result, result.products, result.run_account)
    for carrier in carriers:
        if carrier is None:
            continue
        for name in ("authorizes_mutation", "releases_serving"):
            if hasattr(carrier, name) and getattr(carrier, name) is not False:
                raise ValueError(
                    "ReplayResult success is not a serving permit"
                )
    _refuse_grant_shaped_findings(
        result.findings,
        message="ReplayResult success is not a serving permit",
    )
    _refuse_replay_result_release_claims(result.findings)


def refuse_selected_family_certificate_clean_claim(
    *,
    findings: object,
    parent_id: object,
    amendment_ids: object,
    consistency: object = None,
) -> None:
    """Fail loud if a certificate CLEAN claim acts as a serving permit.

    The dry-run certificate clean-claim branches on apply-outcome
    ``CONSISTENT``. That predicate is evidence. A CLEAN dossier cannot
    authorize mutation or release serving.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    if consistency is not None:
        from lawvm.finland.apply_replay_authorization import (
            ApplyOutcomeConsistency,
        )

        if type(consistency) is not ApplyOutcomeConsistency:
            raise TypeError(
                "consistency must be ApplyOutcomeConsistency or None"
            )
        if consistency.authorizes_mutation is not False:
            raise ValueError(
                "certificate clean-claim is not a serving permit"
            )
        for name in ("releases_serving", "effect_execution_authorization"):
            if hasattr(consistency, name) and getattr(consistency, name) is True:
                raise ValueError(
                    "certificate clean-claim is not a serving permit"
                )
    _refuse_grant_shaped_findings(
        findings,
        message="certificate clean-claim is not a serving permit",
    )
    _refuse_certificate_clean_claim_claims(findings)


def refuse_selected_family_transition_account_totality(
    *,
    findings: object,
    parent_id: object,
    amendment_ids: object,
    account: object = None,
) -> None:
    """Fail loud if unproved transition-account totality acts as a serving owner.

    Complete transition-account totality is not proved for this family.
    A claimed total account cannot authorize mutation or release serving.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    _refuse_unproved_account_roots(account)
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "complete transition-account totality is not a serving owner"
        ),
    )
    _refuse_transition_account_totality_claims(findings)


def refuse_selected_family_compile_facade(
    *,
    facade: object,
    findings: object,
    parent_id: object,
) -> None:
    """Fail loud if CompileFacade claims a serving permit or replacement owner.

    ``CompileFacade`` is the public compile dossier. It is not the Packet 3
    replacement owner and cannot authorize mutation or release serving.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if facade is not None:
        from lawvm.core.compile_facade import CompileFacade

        if type(facade) is not CompileFacade:
            raise TypeError("facade must be CompileFacade or None")
        for name in ("authorizes_mutation", "releases_serving"):
            if hasattr(facade, name) and getattr(facade, name) is not False:
                raise ValueError("CompileFacade is not a serving permit")
    _refuse_grant_shaped_findings(
        findings,
        message="CompileFacade is not a serving permit",
    )
    _refuse_compile_facade_claims(findings)


def refuse_selected_family_stage_result(
    *,
    stages: object = None,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if StageResult claims a serving permit or replacement owner.

    Structural, canonical-op, and materialization ``StageResult`` accounts
    are evidence. They are not the Packet 3 replacement owner and cannot
    authorize mutation or release serving.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    from lawvm.core.stage_result import StageResult

    if stages is None:
        stage_items: tuple[object, ...] = ()
    elif type(stages) is str or type(stages) is bytes:
        raise TypeError("stages must be a sequence")
    elif not isinstance(stages, Iterable):
        raise TypeError("stages must be a sequence")
    else:
        stage_items = tuple(stages)
    for stage in stage_items:
        if stage is None:
            continue
        if type(stage) is not StageResult:
            raise TypeError("stages must contain StageResult values")
        if stage.authority.effect_execution_authorization is True:
            raise ValueError("StageResult is not a serving permit")
        for name in ("authorizes_mutation", "releases_serving"):
            if hasattr(stage, name) and getattr(stage, name) is not False:
                raise ValueError("StageResult is not a serving permit")
    _refuse_grant_shaped_findings(
        findings,
        message="StageResult is not a serving permit",
    )
    _refuse_stage_result_claims(findings)


def refuse_selected_family_generic_families(
    *,
    compile_result: object = None,
    findings: object = None,
) -> None:
    """Fail loud if generic PhaseResult/unrelated ResolvedOp act as permits.

    Compile still emits generic ``PhaseResult[list[ResolvedOp]]``. Unrelated
    ResolvedOp families remain. ``replay_xml``, ``ProvisionTimeline``, and
    ``materialize_pit_ex`` remain. None of those surfaces is a serving permit.
    """

    census = selected_family_predecessor_deletion()
    if not (
        census.generic_phase_result_retained
        and census.unrelated_resolved_op_families_retained
        and census.replay_xml_retained
        and census.provision_timeline_retained
        and census.materialize_pit_ex_retained
    ):
        raise ValueError("generic serving surfaces must remain")
    if compile_result is not None:
        from lawvm.core.phase_result import PhaseResult

        if type(compile_result) is not PhaseResult:
            raise TypeError("compile_result must be PhaseResult")
        for name in ("authorizes_mutation", "releases_serving"):
            if (
                hasattr(compile_result, name)
                and getattr(compile_result, name) is not False
            ):
                raise ValueError(
                    "generic PhaseResult and unrelated ResolvedOp families "
                    "are not a serving permit"
                )
        _refuse_grant_shaped_findings(
            compile_result.findings(),
            message=(
                "generic PhaseResult and unrelated ResolvedOp families "
                "are not a serving permit"
            ),
        )
        _refuse_generic_family_permit_claims(compile_result.findings())
    _refuse_generic_family_permit_claims(findings)


def refuse_selected_family_compile_phase_result(
    *,
    compile_result: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if compile PhaseResult acts as a serving permit or owner.

    Compile still emits generic ``PhaseResult[list[ResolvedOp]]``. That
    retained compile artifact is not executable serving authority and
    does not replace Packet 3 serving. It must remain.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.generic_phase_result_retained:
        raise ValueError("generic serving surfaces must remain")
    if compile_result is not None:
        from lawvm.core.phase_result import PhaseResult

        if type(compile_result) is not PhaseResult:
            raise TypeError("compile_result must be PhaseResult")
        output = compile_result.output
        if output is not None and type(output) is not list and type(output) is not tuple:
            raise TypeError(
                "compile PhaseResult output must remain a list or tuple"
            )
        for name in (
            "authorizes_mutation",
            "replay_authorized",
            "releases_serving",
        ):
            if (
                hasattr(compile_result, name)
                and getattr(compile_result, name) is not False
            ):
                raise ValueError(
                    "compile PhaseResult is not a serving permit"
                )
        _refuse_compile_phase_result_permit_claims(compile_result.findings())
    _refuse_grant_shaped_findings(
        findings,
        message="compile PhaseResult is not a serving permit",
    )
    _refuse_compile_phase_result_permit_claims(findings)


def refuse_selected_family_source_adjudication(
    *,
    adjudication: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if source adjudication acts as a serving permit or owner.

    ``SourceAdjudication`` is a retained source/oracle comparison summary.
    Official consolidation is fallible. That surface is not executable
    serving authority and does not replace Packet 3 serving. It must
    remain.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    if adjudication is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult
        from lawvm.replay_adjudication import SourceAdjudication

        carrier: object = adjudication
        if type(adjudication) is ReplayResult:
            carrier = adjudication.products.source_adjudication
        elif type(adjudication) is ReplayProducts:
            carrier = adjudication.source_adjudication
        if carrier is not None:
            if type(carrier) is not SourceAdjudication:
                raise TypeError(
                    "adjudication must be SourceAdjudication, "
                    "ReplayProducts, ReplayResult, or None"
                )
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
            ):
                if hasattr(carrier, name) and getattr(carrier, name) is not False:
                    raise ValueError(
                        "source adjudication is not a serving permit"
                    )
            commensurability = carrier.commensurability
            if commensurability is not None:
                for name in (
                    "authorizes_mutation",
                    "replay_authorized",
                    "releases_serving",
                ):
                    if (
                        hasattr(commensurability, name)
                        and getattr(commensurability, name) is not False
                    ):
                        raise ValueError(
                            "source adjudication is not a serving permit"
                        )
    _refuse_grant_shaped_findings(
        findings,
        message="source adjudication is not a serving permit",
    )
    _refuse_source_adjudication_permit_claims(findings)


def refuse_selected_family_replay_metadata_sink(
    *,
    sink: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if the replay metadata sink acts as a serving permit.

    ``FiReplayMetadataSink`` is a retained compatibility writer, and
    ``FiReplayCompileMetadata`` is its validated compile snapshot.
    Neither authorizes mutation nor replaces Packet 3 serving. Both
    must remain.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    if sink is not None:
        from lawvm.finland.replay_metadata import (
            FiReplayCompileMetadata,
            FiReplayMetadataSink,
        )

        carriers: list[object] = []
        if type(sink) is FiReplayMetadataSink:
            carriers.append(sink)
            carriers.append(sink.snapshot())
        elif type(sink) is FiReplayCompileMetadata:
            carriers.append(sink)
        else:
            raise TypeError(
                "sink must be FiReplayMetadataSink, "
                "FiReplayCompileMetadata, or None"
            )
        for carrier in carriers:
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
            ):
                if hasattr(carrier, name) and getattr(carrier, name) is not False:
                    raise ValueError(
                        "replay metadata sink is not a serving permit"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message="replay metadata sink is not a serving permit",
    )
    _refuse_replay_metadata_sink_permit_claims(findings)


def refuse_selected_family_effect_relations(
    *,
    relations: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if effect relations act as a serving permit or owner.

    ``effect_relations`` is a retained PhaseResult / ReplayProducts
    evidence stream. It is not executable serving authority and does
    not replace Packet 3 serving. It must remain.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    if relations is not None:
        from lawvm.core.effect_lifecycle import EffectRelation
        from lawvm.core.phase_result import PhaseResult
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult

        rows: object
        if type(relations) is PhaseResult:
            rows = relations.effect_relations
        elif type(relations) is ReplayResult:
            rows = relations.products.effect_relations
        elif type(relations) is ReplayProducts:
            rows = relations.effect_relations
        else:
            rows = relations
        if type(rows) is str or type(rows) is bytes:
            raise TypeError("effect_relations must be a sequence")
        if not isinstance(rows, Iterable):
            raise TypeError("effect_relations must be a sequence")
        for relation in tuple(rows):
            if type(relation) is not EffectRelation:
                raise TypeError(
                    "effect_relations must contain EffectRelation values"
                )
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
            ):
                if hasattr(relation, name) and getattr(relation, name) is not False:
                    raise ValueError(
                        "effect relations are not a serving permit"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message="effect relations are not a serving permit",
    )
    _refuse_effect_relation_permit_claims(findings)


def refuse_selected_family_expression_source_pair(
    *,
    pair: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if the expression source pair acts as a serving permit.

    ``FinlandExpressionSourcePair`` is a retained paired-expression
    evidence carrier. It is not executable serving authority and does
    not replace Packet 3 serving. It must remain.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    if pair is not None:
        from lawvm.finland.expression_lane import FinlandExpressionSourcePair
        from lawvm.finland.statute import ReplayResult

        carrier: object = pair
        if type(pair) is ReplayResult:
            carrier = pair.base_expression_source_pair
        if carrier is not None:
            if type(carrier) is not FinlandExpressionSourcePair:
                raise TypeError(
                    "pair must be FinlandExpressionSourcePair, "
                    "ReplayResult, or None"
                )
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
            ):
                if hasattr(carrier, name) and getattr(carrier, name) is not False:
                    raise ValueError(
                        "expression source pair is not a serving permit"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message="expression source pair is not a serving permit",
    )
    _refuse_expression_source_pair_permit_claims(findings)


def refuse_selected_family_expression_payload_source_ir(
    *,
    payload_ir: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if the payload source IR acts as a serving permit.

    ``base_expression_payload_source_ir`` is retained pre-projection
    payload evidence. It is not executable serving authority and does
    not replace Packet 3 serving. It must remain.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    if payload_ir is not None:
        from lawvm.core.ir import IRNode
        from lawvm.finland.statute import ReplayResult

        carrier: object = payload_ir
        if type(payload_ir) is ReplayResult:
            carrier = payload_ir.base_expression_payload_source_ir
        if carrier is not None:
            if type(carrier) is not IRNode:
                raise TypeError(
                    "payload_ir must be IRNode, ReplayResult, or None"
                )
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
            ):
                if hasattr(carrier, name) and getattr(carrier, name) is not False:
                    raise ValueError(
                        "expression payload source IR is not a serving permit"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message="expression payload source IR is not a serving permit",
    )
    _refuse_expression_payload_source_ir_permit_claims(findings)


def refuse_selected_family_absence_admission_context(
    *,
    context: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if absence admission acts as a serving permit or owner.

    ``TimelineAbsenceAdmissionContext`` is a retained compile-fold
    companion used by PIT materialization. It is not executable serving
    authority and does not replace Packet 3 serving. It must remain.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.materialize_pit_ex_retained:
        raise ValueError("generic serving surfaces must remain")
    if context is not None:
        from lawvm.core.timeline_results import TimelineAbsenceAdmissionContext
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult

        carrier: object = context
        if type(context) is ReplayResult:
            carrier = context.products.absence_admission_context
        elif type(context) is ReplayProducts:
            carrier = context.absence_admission_context
        if carrier is not None:
            if type(carrier) is not TimelineAbsenceAdmissionContext:
                raise TypeError(
                    "context must be TimelineAbsenceAdmissionContext, "
                    "ReplayProducts, ReplayResult, or None"
                )
            if carrier.replay_authorized is not False:
                raise ValueError(
                    "absence admission context is not a serving permit"
                )
            for name in ("authorizes_mutation", "releases_serving"):
                if hasattr(carrier, name) and getattr(carrier, name) is not False:
                    raise ValueError(
                        "absence admission context is not a serving permit"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message="absence admission context is not a serving permit",
    )
    _refuse_absence_admission_context_permit_claims(findings)


def refuse_selected_family_fi_sv_effect_terminals(
    *,
    products: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if FI/SV effect terminals act as a serving permit.

    ``fi_sv_effect_terminal_account`` and
    ``fi_sv_effect_terminal_coverage`` are retained FI→SV evidence.
    Coverage completeness is conservation, not a grant. They are not
    executable serving authority and do not replace Packet 3 serving.
    They must remain.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    if products is not None:
        from lawvm.finland.effect_terminal_account import (
            FiSvEffectTerminal,
            FiSvEffectTerminalCoverage,
        )
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult

        bundle: object = products
        if type(products) is ReplayResult:
            bundle = products.products
        if type(bundle) is not ReplayProducts:
            raise TypeError(
                "products must be ReplayProducts, ReplayResult, or None"
            )
        rows = bundle.fi_sv_effect_terminal_account
        if type(rows) is str or type(rows) is bytes:
            raise TypeError("fi_sv_effect_terminal_account must be a sequence")
        if not isinstance(rows, Iterable):
            raise TypeError("fi_sv_effect_terminal_account must be a sequence")
        carriers: list[object] = []
        for row in tuple(rows):
            if type(row) is not FiSvEffectTerminal:
                raise TypeError(
                    "fi_sv_effect_terminal_account must contain "
                    "FiSvEffectTerminal values"
                )
            carriers.append(row)
        coverage = bundle.fi_sv_effect_terminal_coverage
        if coverage is not None:
            if type(coverage) is not FiSvEffectTerminalCoverage:
                raise TypeError(
                    "fi_sv_effect_terminal_coverage must be "
                    "FiSvEffectTerminalCoverage or None"
                )
            carriers.append(coverage)
        for carrier in carriers:
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
            ):
                if hasattr(carrier, name) and getattr(carrier, name) is not False:
                    raise ValueError(
                        "FI/SV effect terminals are not a serving permit"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message="FI/SV effect terminals are not a serving permit",
    )
    _refuse_fi_sv_effect_terminal_permit_claims(findings)


def refuse_selected_family_materialization_coverage(
    *,
    products: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if PIT coverage or issues act as a serving permit.

    ``materialization_coverage`` is a retained PIT decision certificate
    and ``materialization_issues`` are its diagnostics. They are not
    executable serving authority and do not replace Packet 3 serving.
    They must remain.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.materialize_pit_ex_retained:
        raise ValueError("generic serving surfaces must remain")
    if products is not None:
        from lawvm.core.timeline_results import (
            MaterializationCoverage,
            TimelineIssue,
        )
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult

        bundle: object = products
        if type(products) is ReplayResult:
            bundle = products.products
        if type(bundle) is not ReplayProducts:
            raise TypeError(
                "products must be ReplayProducts, ReplayResult, or None"
            )
        coverage = bundle.materialization_coverage
        if coverage is not None:
            if type(coverage) is not MaterializationCoverage:
                raise TypeError(
                    "materialization_coverage must be "
                    "MaterializationCoverage or None"
                )
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
            ):
                if hasattr(coverage, name) and getattr(coverage, name) is not False:
                    raise ValueError(
                        "materialization coverage is not a serving permit"
                    )
        issues = bundle.materialization_issues
        if type(issues) is str or type(issues) is bytes:
            raise TypeError("materialization_issues must be a sequence")
        if not isinstance(issues, Iterable):
            raise TypeError("materialization_issues must be a sequence")
        for issue in tuple(issues):
            if type(issue) is not TimelineIssue:
                raise TypeError(
                    "materialization_issues must contain TimelineIssue values"
                )
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
            ):
                if hasattr(issue, name) and getattr(issue, name) is not False:
                    raise ValueError(
                        "materialization coverage is not a serving permit"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message="materialization coverage is not a serving permit",
    )
    _refuse_materialization_coverage_permit_claims(findings)


def refuse_selected_family_replay_product_states(
    *,
    states: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if fold or materialized ReplayState acts as a serving owner.

    ``replay_fold_state`` and ``materialized_state`` remain the unpaid
    fold and PIT trees. They are not executable serving authority and
    do not replace Packet 3 serving. They must remain.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not (
        census.replay_xml_retained and census.materialize_pit_ex_retained
    ):
        raise ValueError("generic serving surfaces must remain")
    if states is not None:
        from lawvm.core.phase_result import PhaseResult
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        carriers: list[object] = []
        if type(states) is ReplayResult:
            carriers.append(states.products.replay_fold_state)
            carriers.append(states.products.materialized_state)
        elif type(states) is ReplayProducts:
            carriers.append(states.replay_fold_state)
            carriers.append(states.materialized_state)
        elif type(states) is PhaseResult:
            carriers.append(states.output)
        elif type(states) is ReplayState:
            carriers.append(states)
        else:
            raise TypeError(
                "states must be ReplayState, PhaseResult, "
                "ReplayProducts, ReplayResult, or None"
            )
        for carrier in carriers:
            if carrier is None:
                continue
            if type(carrier) is not ReplayState:
                raise TypeError(
                    "fold and materialized states must be ReplayState"
                )
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
            ):
                if hasattr(carrier, name) and getattr(carrier, name) is not False:
                    raise ValueError(
                        "replay fold and materialized states "
                        "are not a serving permit"
                    )
            tree = carrier.ir
            if tree is not None:
                for name in (
                    "authorizes_mutation",
                    "replay_authorized",
                    "releases_serving",
                ):
                    if hasattr(tree, name) and getattr(tree, name) is not False:
                        raise ValueError(
                            "replay fold and materialized states "
                            "are not a serving permit"
                        )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "replay fold and materialized states are not a serving permit"
        ),
    )
    _refuse_replay_product_state_permit_claims(findings)


def refuse_selected_family_migration_events(
    *,
    events: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if migration events act as a serving permit or owner.

    ``migration_events`` is a retained PhaseResult / ReplayProducts
    lineage stream. It is not executable serving authority and does
    not replace Packet 3 serving. It must remain.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    if events is not None:
        from lawvm.core.phase_result import PhaseResult
        from lawvm.core.provenance import MigrationEvent
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult

        rows: object
        if type(events) is PhaseResult:
            rows = events.migration_events
        elif type(events) is ReplayResult:
            rows = events.products.migration_events
        elif type(events) is ReplayProducts:
            rows = events.migration_events
        else:
            rows = events
        if type(rows) is str or type(rows) is bytes:
            raise TypeError("migration_events must be a sequence")
        if not isinstance(rows, Iterable):
            raise TypeError("migration_events must be a sequence")
        for event in tuple(rows):
            if type(event) is not MigrationEvent:
                raise TypeError(
                    "migration_events must contain MigrationEvent values"
                )
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
            ):
                if hasattr(event, name) and getattr(event, name) is not False:
                    raise ValueError(
                        "migration events are not a serving permit"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message="migration events are not a serving permit",
    )
    _refuse_migration_event_stream_permit_claims(findings)


def refuse_selected_family_statute_context(
    *,
    context: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if StatuteContext acts as a serving permit or owner.

    ``StatuteContext`` is the retained immutable base-statute context.
    It is not executable serving authority and does not replace Packet
    3 serving. It must remain.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    if context is not None:
        from lawvm.finland.statute import ReplayResult, StatuteContext

        carrier: object = context
        if type(context) is ReplayResult:
            carrier = context.ctx
        if type(carrier) is not StatuteContext:
            raise TypeError(
                "context must be StatuteContext, ReplayResult, or None"
            )
        for name in (
            "authorizes_mutation",
            "replay_authorized",
            "releases_serving",
        ):
            if hasattr(carrier, name) and getattr(carrier, name) is not False:
                raise ValueError("StatuteContext is not a serving permit")
        tree = carrier.base_ir
        if tree is not None:
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
            ):
                if hasattr(tree, name) and getattr(tree, name) is not False:
                    raise ValueError("StatuteContext is not a serving permit")
        binding = carrier.work_identity_binding
        if binding is not None:
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
            ):
                if hasattr(binding, name) and getattr(binding, name) is not False:
                    raise ValueError("StatuteContext is not a serving permit")
    _refuse_grant_shaped_findings(
        findings,
        message="StatuteContext is not a serving permit",
    )
    _refuse_statute_context_permit_claims(findings)


def refuse_selected_family_work_identity_binding(
    *,
    binding: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if the work-identity binding acts as a serving permit.

    ``FiBaseWorkIdentityBinding`` is retained source-docNumber to
    engine-work identity. Identity is not executable serving authority
    and does not replace Packet 3 serving. It must remain.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    if binding is not None:
        from lawvm.finland.statute import ReplayResult, StatuteContext
        from lawvm.finland.statute_id import FiBaseWorkIdentityBinding

        carrier: object = binding
        if type(binding) is ReplayResult:
            carrier = binding.ctx.work_identity_binding
        elif type(binding) is StatuteContext:
            carrier = binding.work_identity_binding
        if carrier is not None:
            if type(carrier) is not FiBaseWorkIdentityBinding:
                raise TypeError(
                    "binding must be FiBaseWorkIdentityBinding, "
                    "StatuteContext, ReplayResult, or None"
                )
            if carrier.authorizes_mutation is not False:
                raise ValueError(
                    "base work identity binding is not a serving permit"
                )
            if carrier.replay_authorized is not False:
                raise ValueError(
                    "base work identity binding is not a serving permit"
                )
            for name in ("releases_serving",):
                if hasattr(carrier, name) and getattr(carrier, name) is not False:
                    raise ValueError(
                        "base work identity binding is not a serving permit"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message="base work identity binding is not a serving permit",
    )
    _refuse_work_identity_binding_permit_claims(findings)


def refuse_selected_family_original_body_tree(
    *,
    tree: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if the last-resort original-body parse acts as a permit.

    ``ReplayResult.tree`` is a retained lxml parse of the original body
    source used only when IRNode search fails. That parse is not
    executable serving authority and does not replace Packet 3 serving.
    It must remain.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    if tree is not None:
        from lxml import etree

        from lawvm.finland.statute import ReplayResult, StatuteContext

        carriers: list[object] = []
        if type(tree) is ReplayResult:
            source = tree.ctx.operative_body_xml_bytes
            if type(source) is not bytes or not source:
                raise TypeError(
                    "ReplayResult original-body source must be nonempty bytes"
                )
            try:
                cached = object.__getattribute__(tree, "_tree_cache")
            except AttributeError:
                cached = None
            if cached is not None:
                carriers.append(cached)
        elif type(tree) is StatuteContext:
            source = tree.operative_body_xml_bytes
            if type(source) is not bytes or not source:
                raise TypeError(
                    "StatuteContext original-body source must be nonempty bytes"
                )
        elif isinstance(tree, etree._Element):
            carriers.append(tree)
        else:
            raise TypeError(
                "tree must be ReplayResult, StatuteContext, "
                "an lxml element, or None"
            )
        for carrier in carriers:
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
            ):
                if hasattr(carrier, name) and getattr(carrier, name) is not False:
                    raise ValueError(
                        "original-body source tree is not a serving permit"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message="original-body source tree is not a serving permit",
    )
    _refuse_original_body_tree_permit_claims(findings)


def refuse_selected_family_serialize_text(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if serialized PIT text acts as a serving permit.

    ``ReplayResult.serialize_text`` is a retained dump/show projection of
    the PIT IR. Rendered text is not executable serving authority and
    does not replace Packet 3 serving. The method must remain.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    if product is not None:
        from lawvm.core.ir import IRNode
        from lawvm.core.phase_result import PhaseResult
        from lawvm.finland.statute import ReplayResult, ReplayState

        ir: object = None
        if type(product) is ReplayResult:
            serializer = getattr(product, "serialize_text", None)
            if not callable(serializer):
                raise TypeError("ReplayResult.serialize_text must remain callable")
            ir = product.ir
        elif type(product) is PhaseResult:
            output = product.output
            if type(output) is ReplayState:
                ir = output.ir
        elif type(product) is ReplayState:
            ir = product.ir
        else:
            raise TypeError(
                "product must be ReplayResult, PhaseResult, ReplayState, or None"
            )
        if ir is not None:
            if type(ir) is not IRNode:
                raise TypeError("serialized-text source IR must be IRNode")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
            ):
                if hasattr(ir, name) and getattr(ir, name) is not False:
                    raise ValueError(
                        "serialized PIT text is not a serving permit"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message="serialized PIT text is not a serving permit",
    )
    _refuse_serialize_text_permit_claims(findings)


def refuse_selected_family_replay_result_ir(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if ReplayResult.ir acts as a serving permit.

    ``ReplayResult.ir`` is the retained PIT IR accessor on the assembled
    replay product. The tree is legal-state materialization, not
    executable serving authority, and does not replace Packet 3 serving.
    The accessor must remain.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    if product is not None:
        from lawvm.core.ir import IRNode
        from lawvm.core.phase_result import PhaseResult
        from lawvm.finland.statute import ReplayResult, ReplayState

        ir: object = None
        if type(product) is ReplayResult:
            ir = product.ir
        elif type(product) is PhaseResult:
            output = product.output
            if type(output) is ReplayState:
                ir = output.ir
        elif type(product) is ReplayState:
            ir = product.ir
        else:
            raise TypeError(
                "product must be ReplayResult, PhaseResult, ReplayState, or None"
            )
        if ir is not None:
            if type(ir) is not IRNode:
                raise TypeError("ReplayResult.ir must be IRNode")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
            ):
                if hasattr(ir, name) and getattr(ir, name) is not False:
                    raise ValueError(
                        "ReplayResult.ir is not a serving permit"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message="ReplayResult.ir is not a serving permit",
    )
    _refuse_replay_result_ir_permit_claims(findings)


def refuse_selected_family_attachment_supplements(
    *,
    supplements: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if attachment supplements act as a serving permit.

    ``StatuteContext.attachment_supplements`` is a retained projection
    sidecar of parsed attachment PDFs. An empty tuple is the default
    ``from_xml`` / unpaid process field; replay may populate it. Neither
    form is executable serving authority or a Packet 3 replacement.
    The field must remain.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    if supplements is not None:
        from lawvm.finland.attachment_ir import AttachmentIRSupplement
        from lawvm.finland.statute import ReplayResult, StatuteContext

        carrier: object = supplements
        if type(supplements) is ReplayResult:
            carrier = supplements.ctx.attachment_supplements
        elif type(supplements) is StatuteContext:
            carrier = supplements.attachment_supplements
        if type(carrier) is not tuple:
            raise TypeError(
                "supplements must be a tuple, StatuteContext, "
                "ReplayResult, or None"
            )
        for item in carrier:
            if type(item) is not AttachmentIRSupplement:
                raise TypeError(
                    "attachment_supplements must contain AttachmentIRSupplement"
                )
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
            ):
                if hasattr(item, name) and getattr(item, name) is not False:
                    raise ValueError(
                        "attachment supplements are not a serving permit"
                    )
            tree = item.ir
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
            ):
                if hasattr(tree, name) and getattr(tree, name) is not False:
                    raise ValueError(
                        "attachment supplements are not a serving permit"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message="attachment supplements are not a serving permit",
    )
    _refuse_attachment_supplement_permit_claims(findings)


def refuse_selected_family_physical_occurrences(
    *,
    occurrences: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if physical occurrences act as a serving permit.

    ``StatuteContext.source_revision_physical_occurrences`` is a retained
    detached source-plane sidecar. An empty tuple is the default
    incumbent replay / unpaid process field. The stream is not
    executable serving authority and does not replace Packet 3 serving.
    The field must remain.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    if occurrences is not None:
        from lawvm.finland.source_revision_physical_occurrence import (
            FinlandSourceRevisionPhysicalOccurrence,
        )
        from lawvm.finland.statute import ReplayResult, StatuteContext

        carrier: object = occurrences
        if type(occurrences) is ReplayResult:
            carrier = occurrences.ctx.source_revision_physical_occurrences
        elif type(occurrences) is StatuteContext:
            carrier = occurrences.source_revision_physical_occurrences
        if type(carrier) is not tuple:
            raise TypeError(
                "occurrences must be a tuple, StatuteContext, "
                "ReplayResult, or None"
            )
        for item in carrier:
            if type(item) is not FinlandSourceRevisionPhysicalOccurrence:
                raise TypeError(
                    "source_revision_physical_occurrences must contain "
                    "FinlandSourceRevisionPhysicalOccurrence"
                )
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
            ):
                if hasattr(item, name) and getattr(item, name) is not False:
                    raise ValueError(
                        "source-revision physical occurrences "
                        "are not a serving permit"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "source-revision physical occurrences are not a serving permit"
        ),
    )
    _refuse_physical_occurrence_permit_claims(findings)


def refuse_selected_family_source_normalization_facts(
    *,
    evidence: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if source-normalization evidence acts as a serving permit.

    ``source_normalization_facts`` and ``base_observations`` are retained
    StatuteContext source-plane evidence. They are not executable serving
    authority and do not replace Packet 3 serving. Both fields must remain.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    if evidence is not None:
        from lawvm.core.semantic_types import SourceNormalizationFact
        from lawvm.finland.payload_normalize import ElaborationObservation
        from lawvm.finland.statute import ReplayResult, StatuteContext

        carrier: object = evidence
        if type(evidence) is ReplayResult:
            carrier = evidence.ctx
        if type(carrier) is not StatuteContext:
            raise TypeError(
                "evidence must be StatuteContext, ReplayResult, or None"
            )
        facts = carrier.source_normalization_facts
        observations = carrier.base_observations
        if type(facts) is not tuple or type(observations) is not tuple:
            raise TypeError(
                "source_normalization_facts and base_observations must be tuples"
            )
        for item in facts:
            if type(item) is not SourceNormalizationFact:
                raise TypeError(
                    "source_normalization_facts must contain SourceNormalizationFact"
                )
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
            ):
                if hasattr(item, name) and getattr(item, name) is not False:
                    raise ValueError(
                        "source normalization facts are not a serving permit"
                    )
        for item in observations:
            if type(item) is not ElaborationObservation:
                raise TypeError(
                    "base_observations must contain ElaborationObservation"
                )
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
            ):
                if hasattr(item, name) and getattr(item, name) is not False:
                    raise ValueError(
                        "source normalization facts are not a serving permit"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message="source normalization facts are not a serving permit",
    )
    _refuse_source_normalization_permit_claims(findings)


def refuse_selected_family_ingest_metadata(
    *,
    metadata: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if ingest metadata acts as a serving permit.

    ``StatuteContext.ingest_metadata`` is a retained ingest-observation
    mapping. An empty mapping is the clean-parse default. Neither form
    is executable serving authority or a Packet 3 replacement. The
    field must remain.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable, Mapping

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    if metadata is not None:
        from lawvm.finland.statute import ReplayResult, StatuteContext

        carrier: object = metadata
        if type(metadata) is ReplayResult:
            carrier = metadata.ctx.ingest_metadata
        elif type(metadata) is StatuteContext:
            carrier = metadata.ingest_metadata
        if not isinstance(carrier, Mapping) or type(carrier) is str:
            raise TypeError(
                "metadata must be a mapping, StatuteContext, "
                "ReplayResult, or None"
            )
        for name in (
            "authorizes_mutation",
            "replay_authorized",
            "releases_serving",
        ):
            if carrier.get(name) is True:
                raise ValueError("ingest metadata is not a serving permit")
    _refuse_grant_shaped_findings(
        findings,
        message="ingest metadata is not a serving permit",
    )
    _refuse_ingest_metadata_permit_claims(findings)


def refuse_selected_family_projection_rows(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if finding projection rows act as a serving permit.

    ``ReplayResult.projection_rows`` and ``source_pathology_rows`` are
    retained compatibility reads of replay-owned findings. They are not
    executable serving authority and do not replace Packet 3 serving.
    Both methods must remain.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    if product is not None:
        from lawvm.core.phase_result import PhaseResult
        from lawvm.finland.statute import ReplayResult

        if type(product) is ReplayResult:
            projector = getattr(product, "projection_rows", None)
            pathology = getattr(product, "source_pathology_rows", None)
            if not callable(projector) or not callable(pathology):
                raise TypeError(
                    "ReplayResult.projection_rows and "
                    "source_pathology_rows must remain callable"
                )
        elif type(product) is PhaseResult:
            ledger = getattr(product, "findings", None)
            if not callable(ledger):
                raise TypeError("PhaseResult.findings must remain callable")
        else:
            raise TypeError(
                "product must be ReplayResult, PhaseResult, or None"
            )
    _refuse_grant_shaped_findings(
        findings,
        message="projection rows are not a serving permit",
    )
    _refuse_projection_row_permit_claims(findings)


def refuse_selected_family_find_section(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if ReplayResult.find_section acts as a serving permit.

    ``ReplayResult.find_section`` is a retained convenience lookup into
    the PIT IR. A located section is not executable serving authority
    and does not replace Packet 3 serving. The method must remain.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    if product is not None:
        from lawvm.core.phase_result import PhaseResult
        from lawvm.finland.statute import ReplayResult, ReplayState

        lookup: object = None
        require_lookup = True
        if type(product) is ReplayResult:
            lookup = getattr(product, "find_section", None)
        elif type(product) is PhaseResult:
            output = product.output
            if type(output) is ReplayState:
                lookup = getattr(output, "find_section", None)
            else:
                require_lookup = False
        elif type(product) is ReplayState:
            lookup = getattr(product, "find_section", None)
        else:
            raise TypeError(
                "product must be ReplayResult, PhaseResult, ReplayState, or None"
            )
        if require_lookup and not callable(lookup):
            raise TypeError("find_section must remain callable")
    _refuse_grant_shaped_findings(
        findings,
        message="ReplayResult.find_section is not a serving permit",
    )
    _refuse_find_section_permit_claims(findings)


def refuse_selected_family_indexed_snapshot(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if IndexedTreeSnapshot acts as a serving permit.

    ``ReplayState.indexed_snapshot`` is a retained lazy index over one
    immutable IR root. Building it is not required on the unpaid path.
    The surface is not executable serving authority and does not
    replace Packet 3 serving. The property must remain.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    if product is not None:
        from lawvm.core.indexed_tree_snapshot import IndexedTreeSnapshot
        from lawvm.core.phase_result import PhaseResult
        from lawvm.finland.statute import ReplayResult, ReplayState

        states: list[object] = []
        if type(product) is ReplayResult:
            states.append(product.state)
        elif type(product) is PhaseResult:
            output = product.output
            if type(output) is ReplayState:
                states.append(output)
        elif type(product) is ReplayState:
            states.append(product)
        else:
            raise TypeError(
                "product must be ReplayResult, PhaseResult, ReplayState, or None"
            )
        for state in states:
            if type(state) is not ReplayState:
                raise TypeError("indexed snapshot owner must be ReplayState")
            accessor = getattr(type(state), "indexed_snapshot", None)
            if type(accessor) is not property:
                raise TypeError(
                    "ReplayState.indexed_snapshot must remain a property"
                )
            try:
                cached = object.__getattribute__(state, "_indexed_snapshot")
            except AttributeError:
                cached = None
            if cached is None:
                continue
            if type(cached) is not IndexedTreeSnapshot:
                raise TypeError(
                    "ReplayState._indexed_snapshot must be IndexedTreeSnapshot"
                )
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
            ):
                if hasattr(cached, name) and getattr(cached, name) is not False:
                    raise ValueError(
                        "IndexedTreeSnapshot is not a serving permit"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message="IndexedTreeSnapshot is not a serving permit",
    )
    _refuse_indexed_snapshot_permit_claims(findings)


def refuse_selected_family_replay_state_indexes(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if ReplayState indexes act as a serving permit.

    ``ReplayState.index`` and ``provision_index`` are retained lazy
    label indexes. Building them is not required on the unpaid path.
    They are not executable serving authority and do not replace
    Packet 3 serving. Both properties must remain.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable, Mapping

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    if product is not None:
        from lawvm.core.phase_result import PhaseResult
        from lawvm.finland.statute import ReplayResult, ReplayState

        states: list[object] = []
        if type(product) is ReplayResult:
            states.append(product.state)
        elif type(product) is PhaseResult:
            output = product.output
            if type(output) is ReplayState:
                states.append(output)
        elif type(product) is ReplayState:
            states.append(product)
        else:
            raise TypeError(
                "product must be ReplayResult, PhaseResult, ReplayState, or None"
            )
        for state in states:
            if type(state) is not ReplayState:
                raise TypeError("label index owner must be ReplayState")
            for name in ("index", "provision_index"):
                accessor = getattr(type(state), name, None)
                if type(accessor) is not property:
                    raise TypeError(
                        f"ReplayState.{name} must remain a property"
                    )
            for cache_name in ("_index", "_provision_index"):
                try:
                    cached = object.__getattribute__(state, cache_name)
                except AttributeError:
                    cached = None
                if cached is None:
                    continue
                if not isinstance(cached, Mapping):
                    raise TypeError(
                        f"ReplayState.{cache_name} must be a label index mapping"
                    )
                for name in (
                    "authorizes_mutation",
                    "replay_authorized",
                    "releases_serving",
                ):
                    if hasattr(cached, name) and getattr(cached, name) is not False:
                        raise ValueError(
                            "ReplayState indexes are not a serving permit"
                        )
    _refuse_grant_shaped_findings(
        findings,
        message="ReplayState indexes are not a serving permit",
    )
    _refuse_replay_state_index_permit_claims(findings)


def refuse_selected_family_replay_result_identity(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if ReplayResult identity acts as a serving permit.

    ``ReplayResult.id``, ``title``, and ``StatuteContext.issue_date``
    are retained display / source-identity fields. They are not
    executable serving authority and do not replace Packet 3 serving.
    The fields must remain.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    if product is not None:
        from lawvm.finland.statute import ReplayResult, StatuteContext

        carrier: object = product
        if type(product) is ReplayResult:
            carrier = product.ctx
        if type(carrier) is not StatuteContext:
            raise TypeError(
                "product must be ReplayResult, StatuteContext, or None"
            )
        if type(carrier.id) is not str or not carrier.id:
            raise TypeError("identity id must be a nonempty str")
        if type(carrier.title) is not str:
            raise TypeError("identity title must be str")
        if type(carrier.issue_date) is not str:
            raise TypeError("identity issue_date must be str")
        for name in (
            "authorizes_mutation",
            "replay_authorized",
            "releases_serving",
        ):
            if hasattr(carrier, name) and getattr(carrier, name) is not False:
                raise ValueError(
                    "ReplayResult identity is not a serving permit"
                )
    _refuse_grant_shaped_findings(
        findings,
        message="ReplayResult identity is not a serving permit",
    )
    _refuse_replay_result_identity_permit_claims(findings)


def refuse_selected_family_replay_state_lookups(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if ReplayState lookups act as a serving permit.

    ``ReplayState.find``, ``resolve``, and ``find_node`` are retained
    generic IR lookups. A located path or node is not executable serving
    authority and does not replace Packet 3 serving. The methods must
    remain.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    if product is not None:
        from lawvm.core.phase_result import PhaseResult
        from lawvm.finland.statute import ReplayResult, ReplayState

        state: object = None
        if type(product) is ReplayResult:
            state = product.state
        elif type(product) is PhaseResult:
            output = product.output
            if type(output) is ReplayState:
                state = output
        elif type(product) is ReplayState:
            state = product
        else:
            raise TypeError(
                "product must be ReplayResult, PhaseResult, ReplayState, or None"
            )
        if state is not None:
            if type(state) is not ReplayState:
                raise TypeError("lookup owner must be ReplayState")
            for name in ("find", "resolve", "find_node"):
                lookup = getattr(state, name, None)
                if not callable(lookup):
                    raise TypeError(f"ReplayState.{name} must remain callable")
    _refuse_grant_shaped_findings(
        findings,
        message="ReplayState lookups are not a serving permit",
    )
    _refuse_replay_state_lookup_permit_claims(findings)


def refuse_selected_family_materialization_spec(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if the materialization spec acts as a serving permit.

    ``ReplayResult.materialization_spec`` is a retained typed description
    of how PIT materialization was derived. ``None`` is the unpaid
    reduced-product field. Neither form is executable serving authority
    or a Packet 3 replacement. The field must remain.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not (
        census.replay_xml_retained and census.materialize_pit_ex_retained
    ):
        raise ValueError("generic serving surfaces must remain")
    if product is not None:
        from lawvm.finland.replay_products import (
            MaterializationSpec,
            ReplayProducts,
        )
        from lawvm.finland.statute import ReplayResult

        spec: object = None
        if type(product) is ReplayResult:
            accessor = getattr(type(product), "materialization_spec", None)
            if type(accessor) is not property:
                raise TypeError(
                    "ReplayResult.materialization_spec must remain a property"
                )
            spec = product.materialization_spec
        elif type(product) is ReplayProducts:
            spec = product.materialization_spec
        elif type(product) is MaterializationSpec:
            spec = product
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "MaterializationSpec, or None"
            )
        if spec is not None:
            if type(spec) is not MaterializationSpec:
                raise TypeError(
                    "materialization_spec must be MaterializationSpec or None"
                )
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
            ):
                if hasattr(spec, name) and getattr(spec, name) is not False:
                    raise ValueError(
                        "materialization spec is not a serving permit"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message="materialization spec is not a serving permit",
    )
    _refuse_materialization_spec_permit_claims(findings)


def refuse_selected_family_find_section_path(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if ReplayState.find_section_path acts as a serving permit.

    ``ReplayState.find_section_path`` is a retained scoped path lookup
    into the PIT IR. A located path is not executable serving authority
    and does not replace Packet 3 serving. The method must remain.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    if product is not None:
        from lawvm.core.phase_result import PhaseResult
        from lawvm.finland.statute import ReplayResult, ReplayState

        lookup: object = None
        require_lookup = True
        if type(product) is ReplayResult:
            lookup = getattr(product.state, "find_section_path", None)
        elif type(product) is PhaseResult:
            output = product.output
            if type(output) is ReplayState:
                lookup = getattr(output, "find_section_path", None)
            else:
                require_lookup = False
        elif type(product) is ReplayState:
            lookup = getattr(product, "find_section_path", None)
        else:
            raise TypeError(
                "product must be ReplayResult, PhaseResult, ReplayState, or None"
            )
        if require_lookup and not callable(lookup):
            raise TypeError("find_section_path must remain callable")
    _refuse_grant_shaped_findings(
        findings,
        message="ReplayState.find_section_path is not a serving permit",
    )
    _refuse_find_section_path_permit_claims(findings)


def refuse_selected_family_materialized_timeline_population(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if the PIT population acts as a serving permit.

    ``ReplayProducts.materialized_timeline_population`` is a retained
    exact-PIT-input projection. ``None`` is the unpaid reduced-product
    field. Availability is conservation, not a grant. The field is not
    executable serving authority and does not replace Packet 3 serving.
    It must remain.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not (
        census.replay_xml_retained and census.materialize_pit_ex_retained
    ):
        raise ValueError("generic serving surfaces must remain")
    if product is not None:
        from lawvm.finland.replay_products import (
            FiMaterializedTimelinePopulationProjection,
            ReplayProducts,
        )
        from lawvm.finland.statute import ReplayResult

        population: object = None
        if type(product) is ReplayResult:
            population = product.products.materialized_timeline_population
        elif type(product) is ReplayProducts:
            population = product.materialized_timeline_population
        elif type(product) is FiMaterializedTimelinePopulationProjection:
            population = product
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "FiMaterializedTimelinePopulationProjection, or None"
            )
        if population is not None:
            if type(population) is not FiMaterializedTimelinePopulationProjection:
                raise TypeError(
                    "materialized_timeline_population must be "
                    "FiMaterializedTimelinePopulationProjection or None"
                )
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
            ):
                if (
                    hasattr(population, name)
                    and getattr(population, name) is not False
                ):
                    raise ValueError(
                        "materialized timeline population is not a serving permit"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message="materialized timeline population is not a serving permit",
    )
    _refuse_timeline_population_permit_claims(findings)


def refuse_selected_family_indexed_lookups(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if indexed lookups act as a serving permit.

    ``ReplayState.indexed_lookup`` and ``indexed_find_all`` are retained
    duplicate-aware snapshot lookups. They build the lazy indexed
    snapshot on first use. Production refuse inspects the callables
    without invoking them. They are not executable serving authority
    and do not replace Packet 3 serving. Both methods must remain.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    if product is not None:
        from lawvm.core.phase_result import PhaseResult
        from lawvm.finland.statute import ReplayResult, ReplayState

        state: object = None
        if type(product) is ReplayResult:
            state = product.state
        elif type(product) is PhaseResult:
            output = product.output
            if type(output) is ReplayState:
                state = output
        elif type(product) is ReplayState:
            state = product
        else:
            raise TypeError(
                "product must be ReplayResult, PhaseResult, ReplayState, or None"
            )
        if state is not None:
            if type(state) is not ReplayState:
                raise TypeError("indexed lookup owner must be ReplayState")
            for name in ("indexed_lookup", "indexed_find_all"):
                lookup = getattr(state, name, None)
                if not callable(lookup):
                    raise TypeError(f"ReplayState.{name} must remain callable")
    _refuse_grant_shaped_findings(
        findings,
        message="ReplayState indexed lookups are not a serving permit",
    )
    _refuse_indexed_lookup_permit_claims(findings)


def refuse_selected_family_replay_result_timelines(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if ReplayResult.timelines acts as a serving permit.

    ``ReplayResult.timelines`` is the retained compiled-provision-timeline
    accessor. ``None`` is the unpaid reduced-product field. Retention is
    not executable serving authority and does not replace Packet 3
    serving. The accessor must remain.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable, Mapping

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not (
        census.replay_xml_retained and census.provision_timeline_retained
    ):
        raise ValueError("generic serving surfaces must remain")
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult

        timelines: object = None
        if type(product) is ReplayResult:
            accessor = getattr(type(product), "timelines", None)
            if type(accessor) is not property:
                raise TypeError(
                    "ReplayResult.timelines must remain a property"
                )
            timelines = product.timelines
        elif type(product) is ReplayProducts:
            timelines = product.timelines
        elif isinstance(product, Mapping):
            timelines = product
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "a timelines mapping, or None"
            )
        if timelines is not None:
            if not isinstance(timelines, Mapping):
                raise TypeError("timelines must be a mapping or None")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
            ):
                if (
                    hasattr(timelines, name)
                    and getattr(timelines, name) is not False
                ):
                    raise ValueError(
                        "ReplayResult.timelines is not a serving permit"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message="ReplayResult.timelines is not a serving permit",
    )
    _refuse_replay_result_timelines_permit_claims(findings)


def refuse_selected_family_duplicate_section_labels(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if duplicate-section labels act as a serving permit.

    ``ReplayState.duplicate_section_labels`` is a retained lazy set of
    labels that appear under more than one labeled chapter. Building it
    walks the IR tree. Production refuse inspects the property and the
    cache without invoking the builder. It is not executable serving
    authority and does not replace Packet 3 serving. The property must
    remain.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable, Set

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    if product is not None:
        from lawvm.core.phase_result import PhaseResult
        from lawvm.finland.statute import ReplayResult, ReplayState

        states: list[object] = []
        if type(product) is ReplayResult:
            states.append(product.state)
        elif type(product) is PhaseResult:
            output = product.output
            if type(output) is ReplayState:
                states.append(output)
        elif type(product) is ReplayState:
            states.append(product)
        else:
            raise TypeError(
                "product must be ReplayResult, PhaseResult, ReplayState, or None"
            )
        for state in states:
            if type(state) is not ReplayState:
                raise TypeError(
                    "duplicate-section-label owner must be ReplayState"
                )
            accessor = getattr(type(state), "duplicate_section_labels", None)
            if type(accessor) is not property:
                raise TypeError(
                    "ReplayState.duplicate_section_labels must remain a property"
                )
            try:
                cached = object.__getattribute__(
                    state, "_duplicate_section_labels"
                )
            except AttributeError:
                cached = None
            if cached is None:
                continue
            if not isinstance(cached, Set) or type(cached) is str:
                raise TypeError(
                    "ReplayState._duplicate_section_labels must be a set"
                )
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
            ):
                if hasattr(cached, name) and getattr(cached, name) is not False:
                    raise ValueError(
                        "ReplayState.duplicate_section_labels is not a serving permit"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message="ReplayState.duplicate_section_labels is not a serving permit",
    )
    _refuse_duplicate_section_label_permit_claims(findings)


def refuse_selected_family_materialization_stage(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if materialization StageResult acts as a serving permit.

    ``ReplayProducts.materialization_stage`` is a retained PIT
    StageResult account. ``None`` is the unpaid reduced-product field.
    It is not executable serving authority and does not replace Packet
    3 serving. The field must remain.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not (
        census.replay_xml_retained and census.materialize_pit_ex_retained
    ):
        raise ValueError("generic serving surfaces must remain")
    if product is not None:
        from lawvm.core.stage_result import StageResult
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult

        stage: object = None
        if type(product) is ReplayResult:
            stage = product.products.materialization_stage
        elif type(product) is ReplayProducts:
            stage = product.materialization_stage
        elif type(product) is StageResult:
            stage = product
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "StageResult, or None"
            )
        if stage is not None:
            if type(stage) is not StageResult:
                raise TypeError(
                    "materialization_stage must be StageResult or None"
                )
            authorization = getattr(stage, "authority", None)
            if (
                authorization is not None
                and getattr(
                    authorization, "effect_execution_authorization", False
                )
                is True
            ):
                raise ValueError(
                    "materialization stage is not a serving permit"
                )
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
            ):
                if hasattr(stage, name) and getattr(stage, name) is not False:
                    raise ValueError(
                        "materialization stage is not a serving permit"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message="materialization stage is not a serving permit",
    )
    _refuse_materialization_stage_permit_claims(findings)


def refuse_selected_family_replay_state_revision(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if ReplayState revision acts as a serving permit.

    ``ReplayState.revision`` is the fold-generation counter and
    ``snapshot_rev`` is its elaboration-freshness alias. A larger
    revision is not executable serving authority and does not replace
    Packet 3 serving. Both fields must remain.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    if product is not None:
        from lawvm.core.phase_result import PhaseResult
        from lawvm.finland.statute import ReplayResult, ReplayState

        states: list[object] = []
        if type(product) is ReplayResult:
            states.append(product.state)
        elif type(product) is PhaseResult:
            output = product.output
            if type(output) is ReplayState:
                states.append(output)
        elif type(product) is ReplayState:
            states.append(product)
        else:
            raise TypeError(
                "product must be ReplayResult, PhaseResult, ReplayState, or None"
            )
        for state in states:
            if type(state) is not ReplayState:
                raise TypeError("revision owner must be ReplayState")
            accessor = getattr(type(state), "snapshot_rev", None)
            if type(accessor) is not property:
                raise TypeError(
                    "ReplayState.snapshot_rev must remain a property"
                )
            if type(state.revision) is not int:
                raise TypeError("ReplayState.revision must be int")
            if state.snapshot_rev != state.revision:
                raise ValueError("ReplayState revision is not a serving permit")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
            ):
                if hasattr(state, name) and getattr(state, name) is not False:
                    raise ValueError(
                        "ReplayState revision is not a serving permit"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message="ReplayState revision is not a serving permit",
    )
    _refuse_replay_state_revision_permit_claims(findings)


def refuse_selected_family_structural_canonical_stages(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if structural/canonical-op stages act as a serving permit.

    ``ReplayProducts.structural_stage`` and ``canonical_op_stage`` are
    retained StageResult accounts. ``None`` is the unpaid reduced-product
    field. They are not executable serving authority and do not replace
    Packet 3 serving. Both fields must remain.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    if product is not None:
        from lawvm.core.stage_result import StageResult
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, or None"
            )
        for name in ("structural_stage", "canonical_op_stage"):
            stage = getattr(products, name)
            if stage is None:
                continue
            if type(stage) is not StageResult:
                raise TypeError(f"{name} must be StageResult or None")
            authorization = getattr(stage, "authority", None)
            if (
                authorization is not None
                and getattr(
                    authorization, "effect_execution_authorization", False
                )
                is True
            ):
                raise ValueError(
                    "structural and canonical-op stages are not a serving permit"
                )
            for grant_name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
            ):
                if (
                    hasattr(stage, grant_name)
                    and getattr(stage, grant_name) is not False
                ):
                    raise ValueError(
                        "structural and canonical-op stages are not a serving permit"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message="structural and canonical-op stages are not a serving permit",
    )
    _refuse_structural_canonical_stage_permit_claims(findings)


def refuse_selected_family_apply_outcome_consistency_owner(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if apply-outcome consistency acts as a serving owner.

    ``ReplayProducts.apply_outcome_consistency`` is landed-write
    evidence. ``CONSISTENT`` is not a permit and the carrier is not a
    Packet 3 replacement owner. The unpaid route keeps the carrier.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    if product is not None:
        from lawvm.finland.apply_replay_authorization import (
            ApplyOutcomeConsistency,
        )
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, or None"
            )
        if type(products) is not ReplayProducts:
            raise TypeError("product.products must be ReplayProducts")
        consistency = products.apply_outcome_consistency
        if consistency is not None:
            if type(consistency) is not ApplyOutcomeConsistency:
                raise TypeError(
                    "apply_outcome_consistency must be "
                    "ApplyOutcomeConsistency or None"
                )
            if consistency.authorizes_mutation is not False:
                raise ValueError(
                    "apply-outcome consistency is not a serving owner"
                )
            for name in (
                "releases_serving",
                "effect_execution_authorization",
                "replay_authorized",
            ):
                if (
                    hasattr(consistency, name)
                    and getattr(consistency, name) is True
                ):
                    raise ValueError(
                        "apply-outcome consistency is not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message="apply-outcome consistency is not a serving owner",
    )
    _refuse_apply_outcome_consistency_owner_claims(findings)


def refuse_selected_family_strict_assessment_owner(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if strict assessment acts as a serving owner.

    ``FiStrictAssessment`` is a post-hoc profile/verdict report.
    ``FiStrictExecutionAssessment`` withholds native strict execution.
    AVAILABLE, a compile verdict, or UNAVAILABLE execution is not a
    Packet 3 replacement owner. The unpaid route keeps both carriers.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    if product is not None:
        from lawvm.finland.statute import (
            FiReplayRunAccount,
            FiStrictAssessment,
            FiStrictExecutionAssessment,
            ReplayResult,
        )

        account: object = None
        if type(product) is ReplayResult:
            account = product.run_account
        elif type(product) is FiReplayRunAccount:
            account = product
        else:
            raise TypeError(
                "product must be ReplayResult, FiReplayRunAccount, or None"
            )
        if account is not None:
            if type(account) is not FiReplayRunAccount:
                raise TypeError(
                    "run_account must be FiReplayRunAccount or None"
                )
            assessment = account.strict_assessment
            execution = account.strict_execution
            if type(assessment) is not FiStrictAssessment:
                raise TypeError(
                    "strict_assessment must be FiStrictAssessment"
                )
            if type(execution) is not FiStrictExecutionAssessment:
                raise TypeError(
                    "strict_execution must be FiStrictExecutionAssessment"
                )
            for carrier in (assessment, execution):
                for name in (
                    "authorizes_mutation",
                    "replay_authorized",
                    "releases_serving",
                    "effect_execution_authorization",
                ):
                    if (
                        hasattr(carrier, name)
                        and getattr(carrier, name) is True
                    ):
                        raise ValueError(
                            "strict assessment is not a serving owner"
                        )
    _refuse_grant_shaped_findings(
        findings,
        message="strict assessment is not a serving owner",
    )
    _refuse_strict_assessment_owner_claims(findings)


def refuse_selected_family_replay_result_findings(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if the findings ledger acts as a serving owner.

    ``ReplayResult.findings`` is the replay-owned evidence ledger.
    A non-empty ledger, a required authorization-proof finding, or a
    clean ledger is not a Packet 3 replacement owner. The unpaid route
    keeps the ledger.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    if product is not None:
        from lawvm.core.phase_result import Finding, PhaseResult
        from lawvm.finland.statute import ReplayResult

        ledger: object = None
        if type(product) is ReplayResult:
            ledger = product.findings
        elif type(product) is PhaseResult:
            ledger = product.findings()
        else:
            raise TypeError(
                "product must be ReplayResult, PhaseResult, or None"
            )
        if type(ledger) is not list and type(ledger) is not tuple:
            raise TypeError("findings must be a sequence")
        for item in ledger:
            if type(item) is not Finding:
                raise TypeError("findings must contain Finding values")
        for name in (
            "authorizes_mutation",
            "replay_authorized",
            "releases_serving",
            "effect_execution_authorization",
        ):
            if hasattr(ledger, name) and getattr(ledger, name) is True:
                raise ValueError(
                    "ReplayResult.findings is not a serving owner"
                )
    _refuse_grant_shaped_findings(
        findings,
        message="ReplayResult.findings is not a serving owner",
    )
    _refuse_replay_result_findings_owner_claims(findings)


def refuse_selected_family_lookup_caches_and_products(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if lookup caches or products act as a serving owner.

    ``ReplayState._section_path_cache`` and ``_resolve_cache`` are lazy
    lookup caches. ``None`` is the unbuilt unpaid field. A populated
    dict is not a grant. ``ReplayResult.products`` is the retained
    unpaid product bag, not a Packet 3 replacement owner. Production
    refuse inspects those surfaces without invoking ``find_section_path``
    or ``resolve``.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    if product is not None:
        from lawvm.core.phase_result import PhaseResult
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        state: object = None
        products: object = None
        if type(product) is ReplayResult:
            state = product.state
            products = product.products
        elif type(product) is PhaseResult:
            output = product.output
            if type(output) is ReplayState:
                state = output
        elif type(product) is ReplayState:
            state = product
        elif type(product) is ReplayProducts:
            products = product
        else:
            raise TypeError(
                "product must be ReplayResult, PhaseResult, ReplayState, "
                "ReplayProducts, or None"
            )
        if state is not None:
            if type(state) is not ReplayState:
                raise TypeError("lookup-cache owner must be ReplayState")
            for name in ("_section_path_cache", "_resolve_cache"):
                cache = getattr(state, name)
                if cache is not None and type(cache) is not dict:
                    raise TypeError(f"ReplayState.{name} must be dict or None")
                for grant_name in (
                    "authorizes_mutation",
                    "replay_authorized",
                    "releases_serving",
                    "effect_execution_authorization",
                ):
                    if (
                        hasattr(cache, grant_name)
                        and getattr(cache, grant_name) is True
                    ):
                        raise ValueError(
                            "lookup caches and ReplayResult.products "
                            "are not a serving owner"
                        )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError(
                    "ReplayResult.products must be ReplayProducts"
                )
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "lookup caches and ReplayResult.products "
                        "are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "lookup caches and ReplayResult.products are not a serving owner"
        ),
    )
    _refuse_lookup_cache_products_owner_claims(findings)


def refuse_selected_family_replay_state_ir_and_component_accounts(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if fold IR or component accounts act as a serving owner.

    ``ReplayState.ir`` is the retained fold tree. ``ReplayResult.ir``
    already has its own PIT-accessor refuse. This leftover owns the
    fold-IR bag and ``FiReplayRunComponentAccount`` rows. AVAILABLE
    status and a partitioned coverage certificate are not Packet 3
    replacement owners. Production refuse inspects those surfaces
    without walking the IR tree.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    if product is not None:
        from lawvm.core.ir import IRNode
        from lawvm.core.phase_result import PhaseResult
        from lawvm.finland.statute import (
            FiReplayRunAccount,
            FiReplayRunComponentAccount,
            ReplayResult,
            ReplayState,
        )

        state: object = None
        accounts: object = None
        if type(product) is ReplayResult:
            state = product.state
            run_account = product.run_account
            if type(run_account) is FiReplayRunAccount:
                accounts = run_account.component_accounts
        elif type(product) is PhaseResult:
            output = product.output
            if type(output) is ReplayState:
                state = output
        elif type(product) is ReplayState:
            state = product
        elif type(product) is FiReplayRunAccount:
            accounts = product.component_accounts
        else:
            raise TypeError(
                "product must be ReplayResult, PhaseResult, ReplayState, "
                "FiReplayRunAccount, or None"
            )
        if state is not None:
            if type(state) is not ReplayState:
                raise TypeError("fold-IR owner must be ReplayState")
            ir = state.ir
            if type(ir) is not IRNode:
                raise TypeError("ReplayState.ir must be IRNode")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(ir, name) and getattr(ir, name) is True:
                    raise ValueError(
                        "ReplayState.ir and run component accounts "
                        "are not a serving owner"
                    )
        if accounts is not None:
            if type(accounts) is not tuple:
                raise TypeError("component_accounts must be a tuple")
            for account in accounts:
                if type(account) is not FiReplayRunComponentAccount:
                    raise TypeError(
                        "component_accounts must contain "
                        "FiReplayRunComponentAccount values"
                    )
                for name in (
                    "authorizes_mutation",
                    "replay_authorized",
                    "releases_serving",
                    "effect_execution_authorization",
                ):
                    if hasattr(account, name) and getattr(account, name) is True:
                        raise ValueError(
                            "ReplayState.ir and run component accounts "
                            "are not a serving owner"
                        )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "ReplayState.ir and run component accounts are not a serving owner"
        ),
    )
    _refuse_replay_state_ir_component_owner_claims(findings)


def refuse_selected_family_run_subject_and_component_coverage(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if run subject or component coverage acts as a serving owner.

    ``FiReplayRunSubject`` is request-coordinate identity. ``run_id`` is
    a content hash, not a grant. ``CoverageCertificate`` on a component
    account is a finite partition. ``totality_claimed``,
    ``is_partition``, and ``is_clean`` are not Packet 3 replacement
    owners. The unpaid route keeps both surfaces.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    if product is not None:
        from lawvm.core.stage_result import CoverageCertificate
        from lawvm.finland.statute import (
            FiReplayRunAccount,
            FiReplayRunSubject,
            ReplayResult,
        )

        subject: object = None
        coverages: tuple[object, ...] = ()
        if type(product) is ReplayResult:
            run_account = product.run_account
            if type(run_account) is FiReplayRunAccount:
                subject = run_account.subject
                coverages = tuple(
                    account.coverage
                    for account in run_account.component_accounts
                )
        elif type(product) is FiReplayRunAccount:
            subject = product.subject
            coverages = tuple(
                account.coverage for account in product.component_accounts
            )
        elif type(product) is FiReplayRunSubject:
            subject = product
        elif type(product) is CoverageCertificate:
            coverages = (product,)
        else:
            raise TypeError(
                "product must be ReplayResult, FiReplayRunAccount, "
                "FiReplayRunSubject, CoverageCertificate, or None"
            )
        if subject is not None:
            if type(subject) is not FiReplayRunSubject:
                raise TypeError("subject must be FiReplayRunSubject")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(subject, name) and getattr(subject, name) is True:
                    raise ValueError(
                        "run subject and component coverage "
                        "are not a serving owner"
                    )
        for coverage in coverages:
            if type(coverage) is not CoverageCertificate:
                raise TypeError(
                    "component coverage must be CoverageCertificate"
                )
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(coverage, name) and getattr(coverage, name) is True:
                    raise ValueError(
                        "run subject and component coverage "
                        "are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "run subject and component coverage are not a serving owner"
        ),
    )
    _refuse_run_subject_coverage_owner_claims(findings)


def refuse_selected_family_run_and_component_status(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if run or component status acts as a serving owner.

    ``FiReplayRunStatus`` records whether every requested component has
    an owned terminal. ``FiReplayComponentStatus`` records availability
    of one component. COMPLETE, AVAILABLE, PARTIAL, and UNAVAILABLE
    are not Packet 3 replacement owners. The earlier COMPLETE
    run-account refuse stays on its permit keys.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    if product is not None:
        from lawvm.finland.statute import (
            FiReplayComponentStatus,
            FiReplayRunAccount,
            FiReplayRunStatus,
            ReplayResult,
        )

        run_status: object = None
        component_statuses: tuple[object, ...] = ()
        if type(product) is ReplayResult:
            run_account = product.run_account
            if type(run_account) is FiReplayRunAccount:
                run_status = run_account.status
                component_statuses = tuple(
                    account.status
                    for account in run_account.component_accounts
                )
        elif type(product) is FiReplayRunAccount:
            run_status = product.status
            component_statuses = tuple(
                account.status for account in product.component_accounts
            )
        else:
            raise TypeError(
                "product must be ReplayResult, FiReplayRunAccount, or None"
            )
        if run_status is not None:
            if type(run_status) is not FiReplayRunStatus:
                raise TypeError("run status must be FiReplayRunStatus")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if (
                    hasattr(run_status, name)
                    and getattr(run_status, name) is True
                ):
                    raise ValueError(
                        "run and component status are not a serving owner"
                    )
        for status in component_statuses:
            if type(status) is not FiReplayComponentStatus:
                raise TypeError(
                    "component status must be FiReplayComponentStatus"
                )
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(status, name) and getattr(status, name) is True:
                    raise ValueError(
                        "run and component status are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message="run and component status are not a serving owner",
    )
    _refuse_run_component_status_owner_claims(findings)


def refuse_selected_family_run_component_and_authority_surface(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if component identity or AuthoritySurface acts as an owner.

    ``FiReplayRunComponent`` names a finite run-component population.
    SOURCE_READ, REPLAY_FOLD, and FINDINGS are not grants.
    ``AuthoritySurface`` is the firewalled half of a StageResult.
    Neutral ``is_neutral`` and
    ``effect_execution_authorization=False`` are not Packet 3
    replacement owners. The earlier StageResult refuse stays on its
    keys. Production refuse inspects those surfaces without forcing
    unpaid stage builds.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    if product is not None:
        from lawvm.core.stage_result import AuthoritySurface, StageResult
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import (
            FiReplayRunAccount,
            FiReplayRunComponent,
            ReplayResult,
        )

        components: tuple[object, ...] = ()
        surfaces: tuple[object, ...] = ()
        if type(product) is ReplayResult:
            run_account = product.run_account
            if type(run_account) is FiReplayRunAccount:
                components = tuple(
                    account.component
                    for account in run_account.component_accounts
                )
            products = product.products
            if type(products) is ReplayProducts:
                for name in (
                    "structural_stage",
                    "canonical_op_stage",
                    "materialization_stage",
                ):
                    stage = getattr(products, name)
                    if type(stage) is StageResult:
                        surfaces = (*surfaces, stage.authority)
        elif type(product) is FiReplayRunAccount:
            components = tuple(
                account.component for account in product.component_accounts
            )
        elif type(product) is AuthoritySurface:
            surfaces = (product,)
        else:
            raise TypeError(
                "product must be ReplayResult, FiReplayRunAccount, "
                "AuthoritySurface, or None"
            )
        for component in components:
            if type(component) is not FiReplayRunComponent:
                raise TypeError(
                    "run component must be FiReplayRunComponent"
                )
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if (
                    hasattr(component, name)
                    and getattr(component, name) is True
                ):
                    raise ValueError(
                        "run component identity and AuthoritySurface "
                        "are not a serving owner"
                    )
        for surface in surfaces:
            if type(surface) is not AuthoritySurface:
                raise TypeError("authority must be AuthoritySurface")
            if surface.effect_execution_authorization is True:
                raise ValueError(
                    "run component identity and AuthoritySurface "
                    "are not a serving owner"
                )
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
            ):
                if hasattr(surface, name) and getattr(surface, name) is True:
                    raise ValueError(
                        "run component identity and AuthoritySurface "
                        "are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "run component identity and AuthoritySurface are not a serving owner"
        ),
    )
    _refuse_run_component_authority_surface_owner_claims(findings)


def refuse_selected_family_execution_authorization_and_neutral(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if ExecutionAuthorization or NEUTRAL_AUTHORITY acts as an owner.

    ``AuthoritySurface.authorization`` is an optional reporting carrier.
    ``None`` is the unpaid/neutral field. ``executable=True`` with
    ``effect_execution_authorization=False`` is the existing neutral
    apply-path shape and is not a grant. ``NEUTRAL_AUTHORITY`` is the
    identity surface and is not a Packet 3 replacement owner. The
    earlier StageResult and AuthoritySurface identity refuses stay on
    their keys. Production refuse inspects those nested carriers
    without forcing unpaid stage builds.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    if product is not None:
        from lawvm.core.execution_authorization import ExecutionAuthorization
        from lawvm.core.stage_result import (
            NEUTRAL_AUTHORITY,
            AuthoritySurface,
            StageResult,
        )
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult

        surfaces: tuple[object, ...] = ()
        authorizations: tuple[object, ...] = ()
        if type(product) is ReplayResult:
            products = product.products
            if type(products) is ReplayProducts:
                for name in (
                    "structural_stage",
                    "canonical_op_stage",
                    "materialization_stage",
                ):
                    stage = getattr(products, name)
                    if type(stage) is StageResult:
                        surfaces = (*surfaces, stage.authority)
        elif type(product) is AuthoritySurface:
            surfaces = (product,)
        elif type(product) is ExecutionAuthorization:
            authorizations = (product,)
        else:
            raise TypeError(
                "product must be ReplayResult, AuthoritySurface, "
                "ExecutionAuthorization, or None"
            )
        for surface in surfaces:
            if type(surface) is not AuthoritySurface:
                raise TypeError("authority must be AuthoritySurface")
            if surface is NEUTRAL_AUTHORITY or surface.is_neutral:
                authorization = None
            else:
                authorization = surface.authorization
            if authorization is None:
                continue
            authorizations = (*authorizations, authorization)
        for authorization in authorizations:
            if type(authorization) is not ExecutionAuthorization:
                raise TypeError(
                    "authorization must be ExecutionAuthorization"
                )
            if authorization.effect_execution_authorization is True:
                raise ValueError(
                    "ExecutionAuthorization and NEUTRAL_AUTHORITY "
                    "are not a serving owner"
                )
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
            ):
                if (
                    hasattr(authorization, name)
                    and getattr(authorization, name) is True
                ):
                    raise ValueError(
                        "ExecutionAuthorization and NEUTRAL_AUTHORITY "
                        "are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "ExecutionAuthorization and NEUTRAL_AUTHORITY are not a serving owner"
        ),
    )
    _refuse_execution_authorization_neutral_owner_claims(findings)


def refuse_selected_family_authorization_status_and_source_admission(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if status, proofs, or source admission acts as an owner.

    ``ExecutionAuthorization.authorization_status`` and
    ``required_proofs`` are reporting fields. A status string and a
    non-empty proof tuple are not grants. ``AuthoritySurface.source_admission``
    is optional source-acquisition footing. ``None`` is the unpaid
    field. ``admitted=True`` is not a Packet 3 replacement owner. The
    earlier ExecutionAuthorization, AuthoritySurface, and source-bundle
    refuses stay on their keys. Production refuse inspects those nested
    fields without forcing unpaid stage builds.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    if product is not None:
        from lawvm.core.execution_authorization import ExecutionAuthorization
        from lawvm.core.source_acquisition import SourceBundleAdmission
        from lawvm.core.stage_result import AuthoritySurface, StageResult
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult

        authorizations: tuple[object, ...] = ()
        admissions: tuple[object, ...] = ()
        if type(product) is ReplayResult:
            products = product.products
            if type(products) is ReplayProducts:
                for name in (
                    "structural_stage",
                    "canonical_op_stage",
                    "materialization_stage",
                ):
                    stage = getattr(products, name)
                    if type(stage) is not StageResult:
                        continue
                    surface = stage.authority
                    if type(surface) is not AuthoritySurface:
                        raise TypeError("authority must be AuthoritySurface")
                    if surface.authorization is not None:
                        authorizations = (
                            *authorizations,
                            surface.authorization,
                        )
                    if surface.source_admission is not None:
                        admissions = (*admissions, surface.source_admission)
        elif type(product) is AuthoritySurface:
            if product.authorization is not None:
                authorizations = (product.authorization,)
            if product.source_admission is not None:
                admissions = (product.source_admission,)
        elif type(product) is ExecutionAuthorization:
            authorizations = (product,)
        elif type(product) is SourceBundleAdmission:
            admissions = (product,)
        else:
            raise TypeError(
                "product must be ReplayResult, AuthoritySurface, "
                "ExecutionAuthorization, SourceBundleAdmission, or None"
            )
        for authorization in authorizations:
            if type(authorization) is not ExecutionAuthorization:
                raise TypeError(
                    "authorization must be ExecutionAuthorization"
                )
            if type(authorization.authorization_status) is not str:
                raise TypeError("authorization_status must be str")
            if type(authorization.required_proofs) is not tuple:
                raise TypeError("required_proofs must be a tuple")
            if authorization.effect_execution_authorization is True:
                raise ValueError(
                    "authorization status and source admission "
                    "are not a serving owner"
                )
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
            ):
                if (
                    hasattr(authorization, name)
                    and getattr(authorization, name) is True
                ):
                    raise ValueError(
                        "authorization status and source admission "
                        "are not a serving owner"
                    )
        for admission in admissions:
            if type(admission) is not SourceBundleAdmission:
                raise TypeError(
                    "source_admission must be SourceBundleAdmission"
                )
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(admission, name) and getattr(admission, name) is True:
                    raise ValueError(
                        "authorization status and source admission "
                        "are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "authorization status and source admission are not a serving owner"
        ),
    )
    _refuse_authorization_status_proofs_admission_owner_claims(findings)


def refuse_selected_family_authorization_rule_and_admission_status(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if rule id, owner phase, or admission status acts as an owner.

    ``ExecutionAuthorization.authorization_rule_id`` and ``owner_phase``
    are reporting fields. A rule id and an owner-phase string are not
    grants. ``SourceBundleAdmission.admission_status`` is source-policy
    footing. A status string is not a Packet 3 replacement owner. The
    earlier ExecutionAuthorization, source-bundle, and nested-admission
    refuses stay on their keys. Production refuse inspects those nested
    fields without forcing unpaid stage builds.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    if product is not None:
        from lawvm.core.execution_authorization import ExecutionAuthorization
        from lawvm.core.source_acquisition import SourceBundleAdmission
        from lawvm.core.stage_result import AuthoritySurface, StageResult
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult

        authorizations: tuple[object, ...] = ()
        admissions: tuple[object, ...] = ()
        if type(product) is ReplayResult:
            products = product.products
            if type(products) is ReplayProducts:
                for name in (
                    "structural_stage",
                    "canonical_op_stage",
                    "materialization_stage",
                ):
                    stage = getattr(products, name)
                    if type(stage) is not StageResult:
                        continue
                    surface = stage.authority
                    if type(surface) is not AuthoritySurface:
                        raise TypeError("authority must be AuthoritySurface")
                    if surface.authorization is not None:
                        authorizations = (
                            *authorizations,
                            surface.authorization,
                        )
                    if surface.source_admission is not None:
                        admissions = (*admissions, surface.source_admission)
        elif type(product) is AuthoritySurface:
            if product.authorization is not None:
                authorizations = (product.authorization,)
            if product.source_admission is not None:
                admissions = (product.source_admission,)
        elif type(product) is ExecutionAuthorization:
            authorizations = (product,)
        elif type(product) is SourceBundleAdmission:
            admissions = (product,)
        else:
            raise TypeError(
                "product must be ReplayResult, AuthoritySurface, "
                "ExecutionAuthorization, SourceBundleAdmission, or None"
            )
        for authorization in authorizations:
            if type(authorization) is not ExecutionAuthorization:
                raise TypeError(
                    "authorization must be ExecutionAuthorization"
                )
            if type(authorization.authorization_rule_id) is not str:
                raise TypeError("authorization_rule_id must be str")
            if type(authorization.owner_phase) is not str:
                raise TypeError("owner_phase must be str")
            if authorization.effect_execution_authorization is True:
                raise ValueError(
                    "authorization rule, owner phase, and admission "
                    "status are not a serving owner"
                )
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
            ):
                if (
                    hasattr(authorization, name)
                    and getattr(authorization, name) is True
                ):
                    raise ValueError(
                        "authorization rule, owner phase, and admission "
                        "status are not a serving owner"
                    )
        for admission in admissions:
            if type(admission) is not SourceBundleAdmission:
                raise TypeError(
                    "source_admission must be SourceBundleAdmission"
                )
            if type(admission.admission_status) is not str:
                raise TypeError("admission_status must be str")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(admission, name) and getattr(admission, name) is True:
                    raise ValueError(
                        "authorization rule, owner phase, and admission "
                        "status are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "authorization rule, owner phase, and admission status "
            "are not a serving owner"
        ),
    )
    _refuse_authorization_rule_admission_status_owner_claims(findings)


def refuse_selected_family_disposition_and_policy_id(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if disposition or policy id acts as a serving owner.

    ``ExecutionAuthorization.strict_disposition`` and
    ``quirks_disposition`` are reporting fields. A disposition string is
    not a grant. ``SourceBundleAdmission.policy_id`` is source-policy
    footing. A policy id is not a Packet 3 replacement owner. The
    earlier ExecutionAuthorization, source-bundle, and nested-admission
    refuses stay on their keys. Production refuse inspects those nested
    fields without forcing unpaid stage builds.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    if product is not None:
        from lawvm.core.execution_authorization import ExecutionAuthorization
        from lawvm.core.source_acquisition import SourceBundleAdmission
        from lawvm.core.stage_result import AuthoritySurface, StageResult
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult

        authorizations: tuple[object, ...] = ()
        admissions: tuple[object, ...] = ()
        if type(product) is ReplayResult:
            products = product.products
            if type(products) is ReplayProducts:
                for name in (
                    "structural_stage",
                    "canonical_op_stage",
                    "materialization_stage",
                ):
                    stage = getattr(products, name)
                    if type(stage) is not StageResult:
                        continue
                    surface = stage.authority
                    if type(surface) is not AuthoritySurface:
                        raise TypeError("authority must be AuthoritySurface")
                    if surface.authorization is not None:
                        authorizations = (
                            *authorizations,
                            surface.authorization,
                        )
                    if surface.source_admission is not None:
                        admissions = (*admissions, surface.source_admission)
        elif type(product) is AuthoritySurface:
            if product.authorization is not None:
                authorizations = (product.authorization,)
            if product.source_admission is not None:
                admissions = (product.source_admission,)
        elif type(product) is ExecutionAuthorization:
            authorizations = (product,)
        elif type(product) is SourceBundleAdmission:
            admissions = (product,)
        else:
            raise TypeError(
                "product must be ReplayResult, AuthoritySurface, "
                "ExecutionAuthorization, SourceBundleAdmission, or None"
            )
        for authorization in authorizations:
            if type(authorization) is not ExecutionAuthorization:
                raise TypeError(
                    "authorization must be ExecutionAuthorization"
                )
            if type(authorization.strict_disposition) is not str:
                raise TypeError("strict_disposition must be str")
            if type(authorization.quirks_disposition) is not str:
                raise TypeError("quirks_disposition must be str")
            if authorization.effect_execution_authorization is True:
                raise ValueError(
                    "disposition and policy id are not a serving owner"
                )
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
            ):
                if (
                    hasattr(authorization, name)
                    and getattr(authorization, name) is True
                ):
                    raise ValueError(
                        "disposition and policy id are not a serving owner"
                    )
        for admission in admissions:
            if type(admission) is not SourceBundleAdmission:
                raise TypeError(
                    "source_admission must be SourceBundleAdmission"
                )
            if type(admission.policy_id) is not str:
                raise TypeError("policy_id must be str")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(admission, name) and getattr(admission, name) is True:
                    raise ValueError(
                        "disposition and policy id are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message="disposition and policy id are not a serving owner",
    )
    _refuse_disposition_policy_owner_claims(findings)


def refuse_selected_family_validator_defaults_and_source_lane(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if validator defaults or source-lane identity act as owners.

    ``ExecutionAuthorization.validator_status``, ``safe_default``, and
    ``forbidden_shortcuts`` are reporting fields. A validator string, a
    safe-default string, and a shortcut tuple are not grants.
    ``SourceBundleAdmission.assertion_id`` and ``source_lane`` are
    source-identity footing. Those strings are not Packet 3 replacement
    owners. The earlier ExecutionAuthorization, source-bundle, and
    nested-admission refuses stay on their keys. Production refuse
    inspects those nested fields without forcing unpaid stage builds.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    if product is not None:
        from lawvm.core.execution_authorization import ExecutionAuthorization
        from lawvm.core.source_acquisition import SourceBundleAdmission
        from lawvm.core.stage_result import AuthoritySurface, StageResult
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult

        authorizations: tuple[object, ...] = ()
        admissions: tuple[object, ...] = ()
        if type(product) is ReplayResult:
            products = product.products
            if type(products) is ReplayProducts:
                for name in (
                    "structural_stage",
                    "canonical_op_stage",
                    "materialization_stage",
                ):
                    stage = getattr(products, name)
                    if type(stage) is not StageResult:
                        continue
                    surface = stage.authority
                    if type(surface) is not AuthoritySurface:
                        raise TypeError("authority must be AuthoritySurface")
                    if surface.authorization is not None:
                        authorizations = (
                            *authorizations,
                            surface.authorization,
                        )
                    if surface.source_admission is not None:
                        admissions = (*admissions, surface.source_admission)
        elif type(product) is AuthoritySurface:
            if product.authorization is not None:
                authorizations = (product.authorization,)
            if product.source_admission is not None:
                admissions = (product.source_admission,)
        elif type(product) is ExecutionAuthorization:
            authorizations = (product,)
        elif type(product) is SourceBundleAdmission:
            admissions = (product,)
        else:
            raise TypeError(
                "product must be ReplayResult, AuthoritySurface, "
                "ExecutionAuthorization, SourceBundleAdmission, or None"
            )
        for authorization in authorizations:
            if type(authorization) is not ExecutionAuthorization:
                raise TypeError(
                    "authorization must be ExecutionAuthorization"
                )
            if type(authorization.validator_status) is not str:
                raise TypeError("validator_status must be str")
            if type(authorization.safe_default) is not str:
                raise TypeError("safe_default must be str")
            if type(authorization.forbidden_shortcuts) is not tuple:
                raise TypeError("forbidden_shortcuts must be a tuple")
            if authorization.effect_execution_authorization is True:
                raise ValueError(
                    "validator status, safe default, and source lane "
                    "are not a serving owner"
                )
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
            ):
                if (
                    hasattr(authorization, name)
                    and getattr(authorization, name) is True
                ):
                    raise ValueError(
                        "validator status, safe default, and source lane "
                        "are not a serving owner"
                    )
        for admission in admissions:
            if type(admission) is not SourceBundleAdmission:
                raise TypeError(
                    "source_admission must be SourceBundleAdmission"
                )
            if type(admission.assertion_id) is not str:
                raise TypeError("assertion_id must be str")
            if type(admission.source_lane) is not str:
                raise TypeError("source_lane must be str")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(admission, name) and getattr(admission, name) is True:
                    raise ValueError(
                        "validator status, safe default, and source lane "
                        "are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "validator status, safe default, and source lane "
            "are not a serving owner"
        ),
    )
    _refuse_validator_default_lane_owner_claims(findings)


def refuse_selected_family_detail_and_admission_attestations(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if authorization detail or admission attestations act as owners.

    ``ExecutionAuthorization.detail`` is witness-only JSON evidence. A
    detail mapping is not a grant. ``SourceBundleAdmission`` attestation
    gaps, ``safe_default``, and ``forbidden_shortcuts`` are source-policy
    footing. Those tuples and the default string are not Packet 3
    replacement owners. The earlier ExecutionAuthorization,
    source-bundle, and nested-admission refuses stay on their keys.
    Production refuse inspects those nested fields without forcing unpaid
    stage builds.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable, Mapping

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    if product is not None:
        from lawvm.core.execution_authorization import ExecutionAuthorization
        from lawvm.core.source_acquisition import SourceBundleAdmission
        from lawvm.core.stage_result import AuthoritySurface, StageResult
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult

        authorizations: tuple[object, ...] = ()
        admissions: tuple[object, ...] = ()
        if type(product) is ReplayResult:
            products = product.products
            if type(products) is ReplayProducts:
                for name in (
                    "structural_stage",
                    "canonical_op_stage",
                    "materialization_stage",
                ):
                    stage = getattr(products, name)
                    if type(stage) is not StageResult:
                        continue
                    surface = stage.authority
                    if type(surface) is not AuthoritySurface:
                        raise TypeError("authority must be AuthoritySurface")
                    if surface.authorization is not None:
                        authorizations = (
                            *authorizations,
                            surface.authorization,
                        )
                    if surface.source_admission is not None:
                        admissions = (*admissions, surface.source_admission)
        elif type(product) is AuthoritySurface:
            if product.authorization is not None:
                authorizations = (product.authorization,)
            if product.source_admission is not None:
                admissions = (product.source_admission,)
        elif type(product) is ExecutionAuthorization:
            authorizations = (product,)
        elif type(product) is SourceBundleAdmission:
            admissions = (product,)
        else:
            raise TypeError(
                "product must be ReplayResult, AuthoritySurface, "
                "ExecutionAuthorization, SourceBundleAdmission, or None"
            )
        for authorization in authorizations:
            if type(authorization) is not ExecutionAuthorization:
                raise TypeError(
                    "authorization must be ExecutionAuthorization"
                )
            if not isinstance(authorization.detail, Mapping):
                raise TypeError("detail must be a mapping")
            if authorization.effect_execution_authorization is True:
                raise ValueError(
                    "authorization detail and admission attestations "
                    "are not a serving owner"
                )
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
            ):
                if (
                    hasattr(authorization, name)
                    and getattr(authorization, name) is True
                ):
                    raise ValueError(
                        "authorization detail and admission attestations "
                        "are not a serving owner"
                    )
        for admission in admissions:
            if type(admission) is not SourceBundleAdmission:
                raise TypeError(
                    "source_admission must be SourceBundleAdmission"
                )
            if type(admission.missing_attestation_kinds) is not tuple:
                raise TypeError("missing_attestation_kinds must be a tuple")
            if type(admission.blocking_attestation_ids) is not tuple:
                raise TypeError("blocking_attestation_ids must be a tuple")
            if type(admission.safe_default) is not str:
                raise TypeError("safe_default must be str")
            if type(admission.forbidden_shortcuts) is not tuple:
                raise TypeError("forbidden_shortcuts must be a tuple")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(admission, name) and getattr(admission, name) is True:
                    raise ValueError(
                        "authorization detail and admission attestations "
                        "are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "authorization detail and admission attestations "
            "are not a serving owner"
        ),
    )
    _refuse_detail_attestation_default_owner_claims(findings)


def refuse_selected_family_admission_detail_and_stage_evidence(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if admission detail or stage evidence acts as an owner.

    ``SourceBundleAdmission.detail`` is witness-only diagnostic evidence.
    A detail mapping is not a grant. ``StageResult.evidence`` and
    ``residuals`` on ReplayProducts stage accounts are evidence/residual
    sidecars. An empty or populated EvidenceBundle and a residual tuple
    are not Packet 3 replacement owners. The earlier source-bundle,
    StageResult, and authorization-detail refuses stay on their keys.
    Production refuse inspects those nested fields without forcing unpaid
    stage builds.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable, Mapping

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    if product is not None:
        from lawvm.core.execution_authorization import ExecutionAuthorization
        from lawvm.core.source_acquisition import SourceBundleAdmission
        from lawvm.core.stage_result import (
            AuthoritySurface,
            EvidenceBundle,
            StageResult,
        )
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult

        stages: tuple[object, ...] = ()
        admissions: tuple[object, ...] = ()
        if type(product) is ReplayResult:
            products = product.products
            if type(products) is ReplayProducts:
                for name in (
                    "structural_stage",
                    "canonical_op_stage",
                    "materialization_stage",
                ):
                    stage = getattr(products, name)
                    if type(stage) is not StageResult:
                        continue
                    stages = (*stages, stage)
                    surface = stage.authority
                    if type(surface) is not AuthoritySurface:
                        raise TypeError("authority must be AuthoritySurface")
                    if surface.source_admission is not None:
                        admissions = (*admissions, surface.source_admission)
        elif type(product) is StageResult:
            stages = (product,)
            surface = product.authority
            if type(surface) is not AuthoritySurface:
                raise TypeError("authority must be AuthoritySurface")
            if surface.source_admission is not None:
                admissions = (surface.source_admission,)
        elif type(product) is AuthoritySurface:
            if product.source_admission is not None:
                admissions = (product.source_admission,)
        elif type(product) is ExecutionAuthorization:
            stages = ()
        elif type(product) is SourceBundleAdmission:
            admissions = (product,)
        else:
            raise TypeError(
                "product must be ReplayResult, StageResult, "
                "AuthoritySurface, ExecutionAuthorization, "
                "SourceBundleAdmission, or None"
            )
        for stage in stages:
            if type(stage) is not StageResult:
                raise TypeError("stage must be StageResult")
            if type(stage.evidence) is not EvidenceBundle:
                raise TypeError("evidence must be EvidenceBundle")
            if type(stage.residuals) is not tuple:
                raise TypeError("residuals must be a tuple")
            surface = stage.authority
            if type(surface) is not AuthoritySurface:
                raise TypeError("authority must be AuthoritySurface")
            authorization = surface.authorization
            if authorization is not None:
                if type(authorization) is not ExecutionAuthorization:
                    raise TypeError(
                        "authorization must be ExecutionAuthorization"
                    )
                if authorization.effect_execution_authorization is True:
                    raise ValueError(
                        "admission detail and stage evidence "
                        "are not a serving owner"
                    )
                for name in (
                    "authorizes_mutation",
                    "replay_authorized",
                    "releases_serving",
                ):
                    if (
                        hasattr(authorization, name)
                        and getattr(authorization, name) is True
                    ):
                        raise ValueError(
                            "admission detail and stage evidence "
                            "are not a serving owner"
                        )
        for admission in admissions:
            if type(admission) is not SourceBundleAdmission:
                raise TypeError(
                    "source_admission must be SourceBundleAdmission"
                )
            if not isinstance(admission.detail, Mapping):
                raise TypeError("detail must be a mapping")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(admission, name) and getattr(admission, name) is True:
                    raise ValueError(
                        "admission detail and stage evidence "
                        "are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "admission detail and stage evidence are not a serving owner"
        ),
    )
    _refuse_admission_detail_stage_evidence_owner_claims(findings)


def refuse_selected_family_stage_findings_coverage_and_value(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if stage findings, coverage, or value acts as an owner.

    ``StageResult.findings`` is a classification ledger. A findings tuple
    is not a grant. ``coverage`` is a partition account;
    ``totality_claimed``, ``is_partition``, and ``is_clean`` are not
    grants. ``value`` is the stage's primary output and is not a Packet 3
    replacement owner. The earlier StageResult, findings-ledger, and
    component-coverage refuses stay on their keys. Production refuse
    inspects those nested fields without forcing unpaid stage builds.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    if product is not None:
        from lawvm.core.execution_authorization import ExecutionAuthorization
        from lawvm.core.stage_result import (
            AuthoritySurface,
            CoverageCertificate,
            StageResult,
        )
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult

        stages: tuple[object, ...] = ()
        if type(product) is ReplayResult:
            products = product.products
            if type(products) is ReplayProducts:
                for name in (
                    "structural_stage",
                    "canonical_op_stage",
                    "materialization_stage",
                ):
                    stage = getattr(products, name)
                    if type(stage) is not StageResult:
                        continue
                    stages = (*stages, stage)
        elif type(product) is StageResult:
            stages = (product,)
        else:
            raise TypeError("product must be ReplayResult, StageResult, or None")
        for stage in stages:
            if type(stage) is not StageResult:
                raise TypeError("stage must be StageResult")
            if type(stage.findings) is not tuple:
                raise TypeError("findings must be a tuple")
            if type(stage.coverage) is not CoverageCertificate:
                raise TypeError("coverage must be CoverageCertificate")
            if type(stage.coverage.totality_claimed) is not bool:
                raise TypeError("totality_claimed must be bool")
            if not hasattr(stage, "value"):
                raise TypeError("stage must carry a value")
            surface = stage.authority
            if type(surface) is not AuthoritySurface:
                raise TypeError("authority must be AuthoritySurface")
            authorization = surface.authorization
            if authorization is not None:
                if type(authorization) is not ExecutionAuthorization:
                    raise TypeError(
                        "authorization must be ExecutionAuthorization"
                    )
                if authorization.effect_execution_authorization is True:
                    raise ValueError(
                        "stage findings, coverage, and value "
                        "are not a serving owner"
                    )
                for name in (
                    "authorizes_mutation",
                    "replay_authorized",
                    "releases_serving",
                ):
                    if (
                        hasattr(authorization, name)
                        and getattr(authorization, name) is True
                    ):
                        raise ValueError(
                            "stage findings, coverage, and value "
                            "are not a serving owner"
                        )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "stage findings, coverage, and value are not a serving owner"
        ),
    )
    _refuse_stage_findings_coverage_value_owner_claims(findings)


def refuse_selected_family_blocking_residual_and_replay_state(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if blocking residual or ReplayResult.state acts as an owner.

    ``StageResult.has_blocking_residual`` is a residual-ledger predicate.
    True or False is not a grant. ``ReplayResult.state`` is the PIT
    ReplayState accessor. That tree is not a Packet 3 replacement owner.
    The earlier StageResult, fold-state, and materialized-state refuses
    stay on their keys. Production refuse inspects those nested fields
    without forcing unpaid stage builds or walking the IR tree.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    if product is not None:
        from lawvm.core.execution_authorization import ExecutionAuthorization
        from lawvm.core.stage_result import AuthoritySurface, StageResult
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        stages: tuple[object, ...] = ()
        if type(product) is ReplayResult:
            state = product.state
            if type(state) is not ReplayState:
                raise TypeError("state must be ReplayState")
            products = product.products
            if type(products) is ReplayProducts:
                for name in (
                    "structural_stage",
                    "canonical_op_stage",
                    "materialization_stage",
                ):
                    stage = getattr(products, name)
                    if type(stage) is not StageResult:
                        continue
                    stages = (*stages, stage)
        elif type(product) is StageResult:
            stages = (product,)
        else:
            raise TypeError("product must be ReplayResult, StageResult, or None")
        for stage in stages:
            if type(stage) is not StageResult:
                raise TypeError("stage must be StageResult")
            if type(stage.has_blocking_residual) is not bool:
                raise TypeError("has_blocking_residual must be bool")
            surface = stage.authority
            if type(surface) is not AuthoritySurface:
                raise TypeError("authority must be AuthoritySurface")
            authorization = surface.authorization
            if authorization is not None:
                if type(authorization) is not ExecutionAuthorization:
                    raise TypeError(
                        "authorization must be ExecutionAuthorization"
                    )
                if authorization.effect_execution_authorization is True:
                    raise ValueError(
                        "blocking residual and replay state accessor "
                        "are not a serving owner"
                    )
                for name in (
                    "authorizes_mutation",
                    "replay_authorized",
                    "releases_serving",
                ):
                    if (
                        hasattr(authorization, name)
                        and getattr(authorization, name) is True
                    ):
                        raise ValueError(
                            "blocking residual and replay state accessor "
                            "are not a serving owner"
                        )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "blocking residual and replay state accessor "
            "are not a serving owner"
        ),
    )
    _refuse_blocking_residual_replay_state_owner_claims(findings)


def refuse_selected_family_chapter_part_and_materialized_state(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if chapter/part lookup or materialized_state acts as an owner.

    ``ReplayState.find_chapter`` and ``find_part`` are convenience lookups.
    A located chapter or part is not a grant. ``ReplayResult.materialized_state``
    is the PIT ReplayState accessor. That tree is not a Packet 3 replacement
    owner. The earlier find/resolve, find_section, and products
    materialized-state refuses stay on their keys. Production refuse inspects
    those nested fields without invoking the lookups or walking the IR tree.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    if product is not None:
        from lawvm.finland.statute import ReplayResult, ReplayState

        states: tuple[object, ...] = ()
        if type(product) is ReplayResult:
            materialized = product.materialized_state
            if type(materialized) is not ReplayState:
                raise TypeError("materialized_state must be ReplayState")
            states = (materialized,)
        elif type(product) is ReplayState:
            states = (product,)
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayState, or None"
            )
        for state in states:
            if type(state) is not ReplayState:
                raise TypeError("state must be ReplayState")
            if not callable(state.find_chapter):
                raise TypeError("find_chapter must be callable")
            if not callable(state.find_part):
                raise TypeError("find_part must be callable")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(state, name) and getattr(state, name) is True:
                    raise ValueError(
                        "chapter lookup, part lookup, and materialized state "
                        "are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "chapter lookup, part lookup, and materialized state "
            "are not a serving owner"
        ),
    )
    _refuse_chapter_part_materialized_state_owner_claims(findings)


def refuse_selected_family_replay_fold_state_accessor(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if replay_fold_state accessor or with_ir acts as an owner.

    ``ReplayResult.replay_fold_state`` is the unpaid fold ReplayState
    accessor. That tree is not a grant. ``ReplayState.with_ir`` returns a
    new fold state. That constructor is not a Packet 3 replacement owner.
    The earlier products fold-state refuse stays on its keys. Production
    refuse inspects those nested fields without invoking ``with_ir`` or
    walking the IR tree. ``ReplayState`` has no ``to_canonical_dict``.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    if product is not None:
        from lawvm.finland.statute import ReplayResult, ReplayState

        states: tuple[object, ...] = ()
        if type(product) is ReplayResult:
            fold = product.replay_fold_state
            if type(fold) is not ReplayState:
                raise TypeError("replay_fold_state must be ReplayState")
            states = (fold,)
        elif type(product) is ReplayState:
            states = (product,)
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayState, or None"
            )
        for state in states:
            if type(state) is not ReplayState:
                raise TypeError("state must be ReplayState")
            if not callable(state.with_ir):
                raise TypeError("with_ir must be callable")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(state, name) and getattr(state, name) is True:
                    raise ValueError(
                        "replay fold state accessor and with_ir "
                        "are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "replay fold state accessor and with_ir are not a serving owner"
        ),
    )
    _refuse_replay_fold_state_accessor_owner_claims(findings)


def refuse_selected_family_replaced_provision_subtree_index(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if replaced-provision subtree index acts as an owner.

    ``ReplayState.with_replaced_provision_subtree_index`` returns a new
    fold state with an updated provision index. That constructor is not a
    grant and not a Packet 3 replacement owner. The earlier with_ir refuse
    stays on its keys. Production refuse inspects the callable without
    invoking it or walking the IR tree.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    if product is not None:
        from lawvm.finland.statute import ReplayResult, ReplayState

        states: tuple[object, ...] = ()
        if type(product) is ReplayResult:
            fold = product.replay_fold_state
            if type(fold) is not ReplayState:
                raise TypeError("replay_fold_state must be ReplayState")
            states = (fold,)
        elif type(product) is ReplayState:
            states = (product,)
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayState, or None"
            )
        for state in states:
            if type(state) is not ReplayState:
                raise TypeError("state must be ReplayState")
            if not callable(state.with_replaced_provision_subtree_index):
                raise TypeError(
                    "with_replaced_provision_subtree_index must be callable"
                )
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(state, name) and getattr(state, name) is True:
                    raise ValueError(
                        "replaced provision subtree index is not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message="replaced provision subtree index is not a serving owner",
    )
    _refuse_replaced_provision_subtree_index_owner_claims(findings)


def refuse_selected_family_apply_runtime_subtree_index(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if apply-runtime subtree-index wrappers act as an owner.

    ``apply_runtime_support._with_replaced_provision_subtree_index`` and
    ``_with_preserved_provision_index`` are apply-path index reuse helpers.
    Those wrappers are not grants and not Packet 3 replacement owners. The
    earlier ReplayState constructor refuses stay on their keys. Production
    refuse inspects the callables without invoking them or walking the IR
    tree.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import apply_runtime_support as apply_runtime_mod

    replaced = apply_runtime_mod._with_replaced_provision_subtree_index
    preserved = apply_runtime_mod._with_preserved_provision_index
    if not callable(replaced):
        raise TypeError(
            "_with_replaced_provision_subtree_index must be callable"
        )
    if not callable(preserved):
        raise TypeError("_with_preserved_provision_index must be callable")
    if product is not None:
        from lawvm.finland.statute import ReplayResult, ReplayState

        states: tuple[object, ...] = ()
        if type(product) is ReplayResult:
            fold = product.replay_fold_state
            if type(fold) is not ReplayState:
                raise TypeError("replay_fold_state must be ReplayState")
            states = (fold,)
        elif type(product) is ReplayState:
            states = (product,)
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayState, or None"
            )
        for state in states:
            if type(state) is not ReplayState:
                raise TypeError("state must be ReplayState")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(state, name) and getattr(state, name) is True:
                    raise ValueError(
                        "apply-runtime subtree index wrappers "
                        "are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "apply-runtime subtree index wrappers are not a serving owner"
        ),
    )
    _refuse_apply_runtime_subtree_index_owner_claims(findings)


def refuse_selected_family_apply_runtime_label_and_path_helpers(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if apply-runtime label or path helpers act as an owner.

    ``_same_norm_label``, ``_valid_target_path_hint``,
    ``_parent_has_direct_child_with_same_label``, and
    ``_parent_direct_child_path_with_same_label`` are apply-path lookup
    helpers. A label equality or path hint is not a grant and not a
    Packet 3 replacement owner. The earlier apply-runtime wrapper refuse
    stays on its keys. Production refuse inspects the callables without
    invoking them or walking the IR tree.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import apply_runtime_support as apply_runtime_mod

    for name in (
        "_same_norm_label",
        "_valid_target_path_hint",
        "_parent_has_direct_child_with_same_label",
        "_parent_direct_child_path_with_same_label",
    ):
        helper = getattr(apply_runtime_mod, name)
        if not callable(helper):
            raise TypeError(f"{name} must be callable")
    if product is not None:
        from lawvm.finland.statute import ReplayResult, ReplayState

        states: tuple[object, ...] = ()
        if type(product) is ReplayResult:
            fold = product.replay_fold_state
            if type(fold) is not ReplayState:
                raise TypeError("replay_fold_state must be ReplayState")
            states = (fold,)
        elif type(product) is ReplayState:
            states = (product,)
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayState, or None"
            )
        for state in states:
            if type(state) is not ReplayState:
                raise TypeError("state must be ReplayState")
            for grant_name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if (
                    hasattr(state, grant_name)
                    and getattr(state, grant_name) is True
                ):
                    raise ValueError(
                        "apply-runtime label and path helpers "
                        "are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "apply-runtime label and path helpers are not a serving owner"
        ),
    )
    _refuse_apply_runtime_label_path_owner_claims(findings)


def refuse_selected_family_group_path_hint_and_identity_ledger(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if group path hint or products identity ledger acts as owner.

    ``_valid_target_group_path_hint`` is an apply-path lookup helper. A
    path hint is not a grant. ``ReplayProducts.identity_ledger`` is a
    read-only lineage snapshot accessor. That property is not a Packet 3
    replacement owner. The earlier IdentityLedger and label/path-helper
    refuses stay on their keys. Production refuse inspects the helper
    and the property without invoking them or walking the IR tree.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import apply_runtime_support as apply_runtime_mod

    helper = apply_runtime_mod._valid_target_group_path_hint
    if not callable(helper):
        raise TypeError("_valid_target_group_path_hint must be callable")
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            ledger = getattr(type(products), "identity_ledger", None)
            if type(ledger) is not property:
                raise TypeError("identity_ledger must be a property")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "group path hint and products identity ledger "
                        "are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "group path hint and products identity ledger "
            "are not a serving owner"
        ),
    )
    _refuse_group_path_hint_identity_ledger_owner_claims(findings)


def refuse_selected_family_placeholder_path_and_structural_aggregate(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if placeholder-path preference or stage aggregate acts as owner.

    ``_prefer_unique_substantive_section_path_over_placeholder`` is an
    apply-path lookup helper. A preferred path is not a grant.
    ``aggregate_structural_stage`` folds per-op structural accounts. That
    aggregate is not a Packet 3 replacement owner. The earlier
    structural-stage and group-path-hint refuses stay on their keys.
    Production refuse inspects the callables without invoking them or
    walking the IR tree.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import apply_runtime_support as apply_runtime_mod
    from lawvm.finland import replay_products as replay_products_mod

    prefer = (
        apply_runtime_mod._prefer_unique_substantive_section_path_over_placeholder
    )
    aggregate = replay_products_mod.aggregate_structural_stage
    if not callable(prefer):
        raise TypeError(
            "_prefer_unique_substantive_section_path_over_placeholder "
            "must be callable"
        )
    if not callable(aggregate):
        raise TypeError("aggregate_structural_stage must be callable")
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "placeholder path preference and structural stage "
                        "aggregate are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "placeholder path preference and structural stage aggregate "
            "are not a serving owner"
        ),
    )
    _refuse_placeholder_path_structural_aggregate_owner_claims(findings)


def refuse_selected_family_unique_section_path_and_canonical_aggregate(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if unique section path or canonical-op aggregate acts as owner.

    ``_unique_substantive_section_path`` is an apply-path lookup helper. A
    unique substantive path is not a grant. ``aggregate_canonical_op_stage``
    folds per-amendment canonical-op accounts. That aggregate is not a
    Packet 3 replacement owner. The earlier placeholder-path and
    canonical-op-stage refuses stay on their keys. Production refuse
    inspects the callables without invoking them or walking the IR tree.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import apply_runtime_support as apply_runtime_mod
    from lawvm.finland import replay_products as replay_products_mod

    unique_path = apply_runtime_mod._unique_substantive_section_path
    aggregate = replay_products_mod.aggregate_canonical_op_stage
    if not callable(unique_path):
        raise TypeError("_unique_substantive_section_path must be callable")
    if not callable(aggregate):
        raise TypeError("aggregate_canonical_op_stage must be callable")
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "unique substantive section path and canonical-op "
                        "aggregate are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "unique substantive section path and canonical-op aggregate "
            "are not a serving owner"
        ),
    )
    _refuse_unique_section_path_canonical_aggregate_owner_claims(findings)


def refuse_selected_family_snapshot_source_and_identity(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if snapshot source or identity helpers act as an owner.

    ``_snapshot_op_source``, ``_snapshot_op_id``,
    ``_snapshot_section_los_for_identity``, and
    ``_snapshot_child_evidence_hash`` are apply-path snapshot helpers. A
    source record, snapshot id, identity lookup, or evidence hash is not
    a grant and not a Packet 3 replacement owner. The earlier unique-path
    refuse stays on its keys. Production refuse inspects the callables
    without invoking them or walking the IR tree.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import apply_runtime_support as apply_runtime_mod

    for name in (
        "_snapshot_op_source",
        "_snapshot_op_id",
        "_snapshot_section_los_for_identity",
        "_snapshot_child_evidence_hash",
    ):
        helper = getattr(apply_runtime_mod, name)
        if not callable(helper):
            raise TypeError(f"{name} must be callable")
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for grant_name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if (
                    hasattr(products, grant_name)
                    and getattr(products, grant_name) is True
                ):
                    raise ValueError(
                        "snapshot source, op id, and identity lookup "
                        "are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "snapshot source, op id, and identity lookup "
            "are not a serving owner"
        ),
    )
    _refuse_snapshot_source_identity_owner_claims(findings)


def refuse_selected_family_live_fold_snapshot_and_timeline_safe_ops(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if live-fold snapshot or timeline-safe ops act as an owner.

    ``_prefer_live_fold_section_snapshot_for_descendant_scoped_group`` is
    an apply-path snapshot helper. A denser live fold is not a grant.
    ``_assert_finland_timeline_safe_ops`` is a replay-products check.
    That check is not a Packet 3 replacement owner. The earlier snapshot
    source/identity refuse stays on its keys. Production refuse inspects
    the callables without invoking them or walking the IR tree.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import apply_runtime_support as apply_runtime_mod
    from lawvm.finland import replay_products as replay_products_mod

    prefer = (
        apply_runtime_mod._prefer_live_fold_section_snapshot_for_descendant_scoped_group
    )
    safe_ops = replay_products_mod._assert_finland_timeline_safe_ops
    if not callable(prefer):
        raise TypeError(
            "_prefer_live_fold_section_snapshot_for_descendant_scoped_group "
            "must be callable"
        )
    if not callable(safe_ops):
        raise TypeError("_assert_finland_timeline_safe_ops must be callable")
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "live-fold section snapshot and timeline-safe ops "
                        "check are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "live-fold section snapshot and timeline-safe ops check "
            "are not a serving owner"
        ),
    )
    _refuse_live_fold_snapshot_timeline_safe_owner_claims(findings)


def refuse_selected_family_snapshot_path_tuple_and_label_norm(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if snapshot path-tuple dedup or label norm acts as an owner.

    ``_snapshot_path_tuple_for_dedup`` is evidence-only pathology-key
    plumbing. A tuple or empty tuple is not a grant. ``fi_label_norm``
    normalizes Finnish labels for timeline materialization. A normalized
    label is not a Packet 3 replacement owner. The earlier snapshot
    source/identity refuse stays on its keys. Production refuse inspects
    the callables without invoking them or walking the IR tree.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import apply_runtime_support as apply_runtime_mod
    from lawvm.finland import replay_products as replay_products_mod

    path_tuple = apply_runtime_mod._snapshot_path_tuple_for_dedup
    label_norm = replay_products_mod.fi_label_norm
    if not callable(path_tuple):
        raise TypeError("_snapshot_path_tuple_for_dedup must be callable")
    if not callable(label_norm):
        raise TypeError("fi_label_norm must be callable")
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "snapshot path-tuple dedup and label norm "
                        "are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "snapshot path-tuple dedup and label norm are not a serving owner"
        ),
    )
    _refuse_snapshot_path_tuple_label_norm_owner_claims(findings)


def refuse_selected_family_slot_identity_norm_and_child_snapshot_ids(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if slot identity norm or child snapshot ids act as an owner.

    ``fi_slot_identity_norm`` normalizes Finnish labels for sibling
    slot-collision diagnostics. A normalized token is not a grant.
    ``_container_child_snapshot_op_id`` and
    ``_section_child_snapshot_op_id`` mint evidence-only snapshot
    identities. ``_container_child_snapshot_authority`` classifies an
    already-typed omission shell. Those strings and authority records
    are not Packet 3 replacement owners. The earlier snapshot
    source/identity and path-tuple/label-norm refuses stay on their
    keys. Production refuse inspects the callables without invoking
    them or walking the IR tree.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import apply_runtime_support as apply_runtime_mod
    from lawvm.finland import replay_products as replay_products_mod

    slot_norm = replay_products_mod.fi_slot_identity_norm
    container_child_id = apply_runtime_mod._container_child_snapshot_op_id
    section_child_id = apply_runtime_mod._section_child_snapshot_op_id
    container_authority = apply_runtime_mod._container_child_snapshot_authority
    collision_messages = replay_products_mod._fi_label_collision_invariant_messages
    root_num_text = replay_products_mod._fi_root_num_text
    if not callable(slot_norm):
        raise TypeError("fi_slot_identity_norm must be callable")
    if not callable(container_child_id):
        raise TypeError("_container_child_snapshot_op_id must be callable")
    if not callable(section_child_id):
        raise TypeError("_section_child_snapshot_op_id must be callable")
    if not callable(container_authority):
        raise TypeError("_container_child_snapshot_authority must be callable")
    if not callable(collision_messages):
        raise TypeError(
            "_fi_label_collision_invariant_messages must be callable"
        )
    if not callable(root_num_text):
        raise TypeError("_fi_root_num_text must be callable")
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "slot identity norm and child snapshot ids "
                        "are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "slot identity norm and child snapshot ids are not a serving owner"
        ),
    )
    _refuse_slot_identity_norm_child_snapshot_owner_claims(findings)


def refuse_selected_family_snapshot_ownership_classifiers(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if snapshot-ownership classifiers act as an owner.

    ``_legal_operation_is_complete_snapshot_owner`` and
    ``_legal_operation_is_sparse_overlay_snapshot`` read a prior
    ``LegalOperation.snapshot_ownership`` field. A True/False
    classification is not a grant.
    ``_named_snapshot_ownership_from_completeness`` names ownership
    from a typed completeness witness. That name is not a Packet 3
    replacement owner. ``_inherit_parent_snapshot_ownership_attrs``
    returns the child unchanged; parent ownership is copied onto the
    child LegalOperation field, not onto payload attrs. The earlier
    snapshot source/identity, path-tuple/label-norm, and slot-norm
    refuses stay on their keys. Production refuse inspects the
    callables without invoking them or walking the IR tree.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import apply_runtime_support as apply_runtime_mod

    complete_owner = apply_runtime_mod._legal_operation_is_complete_snapshot_owner
    sparse_overlay = apply_runtime_mod._legal_operation_is_sparse_overlay_snapshot
    named_ownership = apply_runtime_mod._named_snapshot_ownership_from_completeness
    inherit_attrs = apply_runtime_mod._inherit_parent_snapshot_ownership_attrs
    if not callable(complete_owner):
        raise TypeError(
            "_legal_operation_is_complete_snapshot_owner must be callable"
        )
    if not callable(sparse_overlay):
        raise TypeError(
            "_legal_operation_is_sparse_overlay_snapshot must be callable"
        )
    if not callable(named_ownership):
        raise TypeError(
            "_named_snapshot_ownership_from_completeness must be callable"
        )
    if not callable(inherit_attrs):
        raise TypeError(
            "_inherit_parent_snapshot_ownership_attrs must be callable"
        )
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "snapshot ownership classifiers are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "snapshot ownership classifiers are not a serving owner"
        ),
    )
    _refuse_snapshot_ownership_classifier_owner_claims(findings)


def refuse_selected_family_snapshot_stamp_and_identity(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if snapshot stamp or identity helpers act as an owner.

    ``_stamp_exact_section_snapshot_payload`` and
    ``_stamp_complete_snapshot_owner`` return the payload unchanged.
    Complete-subtree ownership is named on the emitted
    ``LegalOperation``, never stamped onto ``IRNode.attrs``. An
    unchanged payload is not a grant. ``_normalize_snapshot_item_label``
    normalizes FI item labels without Roman-to-Arabic conversion. A
    normalized token is not a Packet 3 replacement owner.
    ``_section_snapshot_identity`` builds a lookup identity from a
    path. That identity is not a serving owner. The earlier snapshot
    source/identity, path-tuple/label-norm, slot-norm, and ownership-
    classifier refuses stay on their keys. Production refuse inspects
    the callables without invoking them or walking the IR tree.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import apply_runtime_support as apply_runtime_mod

    stamp_exact = apply_runtime_mod._stamp_exact_section_snapshot_payload
    stamp_complete = apply_runtime_mod._stamp_complete_snapshot_owner
    normalize_item = apply_runtime_mod._normalize_snapshot_item_label
    section_identity = apply_runtime_mod._section_snapshot_identity
    if not callable(stamp_exact):
        raise TypeError(
            "_stamp_exact_section_snapshot_payload must be callable"
        )
    if not callable(stamp_complete):
        raise TypeError("_stamp_complete_snapshot_owner must be callable")
    if not callable(normalize_item):
        raise TypeError("_normalize_snapshot_item_label must be callable")
    if not callable(section_identity):
        raise TypeError("_section_snapshot_identity must be callable")
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "snapshot stamp and identity helpers "
                        "are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "snapshot stamp and identity helpers are not a serving owner"
        ),
    )
    _refuse_snapshot_stamp_identity_owner_claims(findings)


def refuse_selected_family_snapshot_lookup_and_index(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if snapshot lookup or index helpers act as an owner.

    ``_record_unresolved_snapshot_child_candidate`` counts equal
    intrinsic child candidates within one production traversal. A
    candidate count is not a grant. ``_add_section_snapshots_to_index``
    indexes committed exact whole-section history rows. An index is
    not a Packet 3 replacement owner.
    ``_prior_non_temporary_section_snapshot_payload`` resolves the
    permanent payload before an expired temporary snapshot.
    ``_latest_section_snapshot_payload`` returns the latest matching
    snapshot LO. Those lookups are not serving owners. The earlier
    snapshot source/identity, path-tuple, slot-norm, ownership-
    classifier, and stamp/identity refuses stay on their keys.
    Production refuse inspects the callables without invoking them
    or walking the IR tree.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import apply_runtime_support as apply_runtime_mod

    record_candidate = apply_runtime_mod._record_unresolved_snapshot_child_candidate
    add_index = apply_runtime_mod._add_section_snapshots_to_index
    prior_payload = apply_runtime_mod._prior_non_temporary_section_snapshot_payload
    latest_payload = apply_runtime_mod._latest_section_snapshot_payload
    if not callable(record_candidate):
        raise TypeError(
            "_record_unresolved_snapshot_child_candidate must be callable"
        )
    if not callable(add_index):
        raise TypeError("_add_section_snapshots_to_index must be callable")
    if not callable(prior_payload):
        raise TypeError(
            "_prior_non_temporary_section_snapshot_payload must be callable"
        )
    if not callable(latest_payload):
        raise TypeError("_latest_section_snapshot_payload must be callable")
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "snapshot lookup and index helpers "
                        "are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "snapshot lookup and index helpers are not a serving owner"
        ),
    )
    _refuse_snapshot_lookup_index_owner_claims(findings)


def refuse_selected_family_committed_history_snapshot_recognizers(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if committed-history snapshot recognizers act as an owner.

    ``_is_committed_exact_whole_section_history_row`` and
    ``_is_committed_exact_subsection_history_row`` recognize typed
    exact section/subsection-state rows without ID conventions. A
    True/False classification is not a grant.
    ``_has_valid_committed_history_source`` checks that a source has a
    statute id and an ISO effective date. That check is not a Packet 3
    replacement owner. ``_previous_section_snapshot_payload`` returns
    the second-latest matching snapshot LO. That lookup is not a
    serving owner. The earlier snapshot source/identity, lookup/index,
    and stamp/identity refuses stay on their keys. Production refuse
    inspects the callables without invoking them or walking the IR
    tree.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import apply_runtime_support as apply_runtime_mod

    whole_section = apply_runtime_mod._is_committed_exact_whole_section_history_row
    valid_source = apply_runtime_mod._has_valid_committed_history_source
    subsection = apply_runtime_mod._is_committed_exact_subsection_history_row
    previous_payload = apply_runtime_mod._previous_section_snapshot_payload
    if not callable(whole_section):
        raise TypeError(
            "_is_committed_exact_whole_section_history_row must be callable"
        )
    if not callable(valid_source):
        raise TypeError("_has_valid_committed_history_source must be callable")
    if not callable(subsection):
        raise TypeError(
            "_is_committed_exact_subsection_history_row must be callable"
        )
    if not callable(previous_payload):
        raise TypeError("_previous_section_snapshot_payload must be callable")
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "committed-history snapshot recognizers "
                        "are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "committed-history snapshot recognizers are not a serving owner"
        ),
    )
    _refuse_committed_history_snapshot_recognizer_owner_claims(findings)


def refuse_selected_family_expired_temporary_snapshot_merge(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if expired-temporary snapshot merge helpers act as an owner.

    ``_expired_temporary_section_merge_base`` returns a safer structural
    merge base when the latest snapshot is temporary but already
    expired. That payload is not a grant.
    ``_expired_temporary_section_merge_base_rebase_info`` classifies
    whether the fallback rebased to a safe live snapshot. A rebase
    label is not a Packet 3 replacement owner.
    ``_expired_temporary_subsection_slot_can_be_consumed`` reports
    whether a permanent INSERT may occupy an expired temp slot. A
    True/False classification is not a serving owner.
    ``_append_snapshot_child_origin_unresolved_pathology`` appends one
    exact-witness unresolved-origin receipt. That pathology is not a
    grant. The earlier snapshot source/identity, lookup/index, and
    committed-history recognizer refuses stay on their keys.
    Production refuse inspects the callables without invoking them
    or walking the IR tree.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import apply_runtime_support as apply_runtime_mod

    merge_base = apply_runtime_mod._expired_temporary_section_merge_base
    rebase_info = apply_runtime_mod._expired_temporary_section_merge_base_rebase_info
    slot_consumed = apply_runtime_mod._expired_temporary_subsection_slot_can_be_consumed
    append_pathology = apply_runtime_mod._append_snapshot_child_origin_unresolved_pathology
    if not callable(merge_base):
        raise TypeError(
            "_expired_temporary_section_merge_base must be callable"
        )
    if not callable(rebase_info):
        raise TypeError(
            "_expired_temporary_section_merge_base_rebase_info must be callable"
        )
    if not callable(slot_consumed):
        raise TypeError(
            "_expired_temporary_subsection_slot_can_be_consumed must be callable"
        )
    if not callable(append_pathology):
        raise TypeError(
            "_append_snapshot_child_origin_unresolved_pathology must be callable"
        )
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "expired-temporary snapshot merge helpers "
                        "are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "expired-temporary snapshot merge helpers are not a serving owner"
        ),
    )
    _refuse_expired_temporary_snapshot_merge_owner_claims(findings)


def refuse_selected_family_merge_base_and_history(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if merge-base or history helpers act as an owner.

    ``_op_source_for_merge_base`` reads the typed source on an
    AmendmentOp or ResolvedOp. That source record is not a grant.
    ``_base_provision_index_for_replay_history`` caches a provision
    label index over the base IR. An index is not a Packet 3
    replacement owner. ``_base_target_exists_for_replay_history``
    reports whether a target path exists on the base IR. A True/False
    lookup is not a serving owner. ``_section_node_from_base_ir``
    resolves a section node from the base IR. That node is not a
    grant. The earlier snapshot source/identity, lookup/index, and
    expired-temporary merge refuses stay on their keys. Production
    refuse inspects the callables without invoking them or walking
    the IR tree.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import apply_runtime_support as apply_runtime_mod

    op_source = apply_runtime_mod._op_source_for_merge_base
    provision_index = apply_runtime_mod._base_provision_index_for_replay_history
    target_exists = apply_runtime_mod._base_target_exists_for_replay_history
    section_node = apply_runtime_mod._section_node_from_base_ir
    if not callable(op_source):
        raise TypeError("_op_source_for_merge_base must be callable")
    if not callable(provision_index):
        raise TypeError(
            "_base_provision_index_for_replay_history must be callable"
        )
    if not callable(target_exists):
        raise TypeError(
            "_base_target_exists_for_replay_history must be callable"
        )
    if not callable(section_node):
        raise TypeError("_section_node_from_base_ir must be callable")
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "merge-base and history helpers are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "merge-base and history helpers are not a serving owner"
        ),
    )
    _refuse_merge_base_and_history_owner_claims(findings)


def refuse_selected_family_base_ir_history(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if base-IR history helpers act as an owner.

    ``_base_node_cache_for_replay_history`` returns a path-keyed cache
    on a replay-history capture list. A cache is not a grant.
    ``_subsection_node_from_base_ir`` resolves a subsection node from
    the base IR. That node is not a Packet 3 replacement owner.
    ``_prior_paragraph_labels_for_subsection_paths`` collects prior
    paragraph labels for subsection paths. A label set is not a
    serving owner. ``_add_prior_paragraph_label_events_to_index``
    indexes paragraph-label events from committed history. That
    index is not a grant. The earlier merge-base/history and
    section-node refuses stay on their keys. Production refuse
    inspects the callables without invoking them or walking the IR
    tree.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import apply_runtime_support as apply_runtime_mod

    node_cache = apply_runtime_mod._base_node_cache_for_replay_history
    subsection_node = apply_runtime_mod._subsection_node_from_base_ir
    prior_labels = apply_runtime_mod._prior_paragraph_labels_for_subsection_paths
    add_events = apply_runtime_mod._add_prior_paragraph_label_events_to_index
    if not callable(node_cache):
        raise TypeError(
            "_base_node_cache_for_replay_history must be callable"
        )
    if not callable(subsection_node):
        raise TypeError("_subsection_node_from_base_ir must be callable")
    if not callable(prior_labels):
        raise TypeError(
            "_prior_paragraph_labels_for_subsection_paths must be callable"
        )
    if not callable(add_events):
        raise TypeError(
            "_add_prior_paragraph_label_events_to_index must be callable"
        )
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "base-IR history helpers are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=("base-IR history helpers are not a serving owner"),
    )
    _refuse_base_ir_history_owner_claims(findings)


def refuse_selected_family_timeline_target_helpers(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if timeline target helpers act as an owner.

    ``_timeline_target_exists`` reports whether a target path already
    exists in the base IR or prior replay history. A True/False
    lookup is not a grant. ``_timeline_exact_target_exists_in_history``
    reports whether an exact path appears in committed history. That
    lookup is not a Packet 3 replacement owner.
    ``_latest_target_op_for_path`` returns the latest matching
    history LO for a path. That LO is not a serving owner.
    ``_record_payload_descendant_paths`` records labelled descendant
    paths under a payload. That index update is not a grant. The
    earlier base-IR history and merge-base refuses stay on their
    keys. Production refuse inspects the callables without invoking
    them or walking the IR tree.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import apply_runtime_support as apply_runtime_mod

    target_exists = apply_runtime_mod._timeline_target_exists
    exact_exists = apply_runtime_mod._timeline_exact_target_exists_in_history
    latest_op = apply_runtime_mod._latest_target_op_for_path
    record_paths = apply_runtime_mod._record_payload_descendant_paths
    if not callable(target_exists):
        raise TypeError("_timeline_target_exists must be callable")
    if not callable(exact_exists):
        raise TypeError(
            "_timeline_exact_target_exists_in_history must be callable"
        )
    if not callable(latest_op):
        raise TypeError("_latest_target_op_for_path must be callable")
    if not callable(record_paths):
        raise TypeError("_record_payload_descendant_paths must be callable")
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "timeline target helpers are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=("timeline target helpers are not a serving owner"),
    )
    _refuse_timeline_target_helper_owner_claims(findings)


def refuse_selected_family_payload_timeline_helpers(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if payload timeline helpers act as an owner.

    ``_timeline_payload_target_exists_in_history`` reports whether a
    prior operation payload contains a target path. A True/False
    lookup is not a grant. ``_container_replace_prior_child_paths``
    collects live direct-child paths a container REPLACE may need to
    retire. That path map is not a Packet 3 replacement owner.
    ``_group_has_item_scoped_snapshot_mutations`` and
    ``_group_has_descendant_scoped_snapshot_mutations`` report whether
    a group has child-scoped ops that must not promote a sparse
    whole-section shell. A True/False classification is not a serving
    owner. The earlier timeline-target and base-IR history refuses
    stay on their keys. Production refuse inspects the callables
    without invoking them or walking the IR tree.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import apply_runtime_support as apply_runtime_mod

    payload_exists = apply_runtime_mod._timeline_payload_target_exists_in_history
    prior_child_paths = apply_runtime_mod._container_replace_prior_child_paths
    item_scoped = apply_runtime_mod._group_has_item_scoped_snapshot_mutations
    descendant_scoped = (
        apply_runtime_mod._group_has_descendant_scoped_snapshot_mutations
    )
    if not callable(payload_exists):
        raise TypeError(
            "_timeline_payload_target_exists_in_history must be callable"
        )
    if not callable(prior_child_paths):
        raise TypeError(
            "_container_replace_prior_child_paths must be callable"
        )
    if not callable(item_scoped):
        raise TypeError(
            "_group_has_item_scoped_snapshot_mutations must be callable"
        )
    if not callable(descendant_scoped):
        raise TypeError(
            "_group_has_descendant_scoped_snapshot_mutations must be callable"
        )
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "payload timeline helpers are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=("payload timeline helpers are not a serving owner"),
    )
    _refuse_payload_timeline_helper_owner_claims(findings)


def refuse_selected_family_snapshot_payload_surface(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if snapshot payload surface helpers act as an owner.

    ``_normalized_snapshot_text_len`` returns whitespace-normalized
    payload text length. A length is not a grant.
    ``_payload_has_in_place_merge_child`` reports whether a payload
    child carries an in-place merge attr. A True/False surface check
    is not a Packet 3 replacement owner.
    ``_section_payload_is_missing_descendant_insert`` reports whether
    a same-group descendant INSERT is absent from a complete section
    payload. That classification is not a serving owner.
    ``_payload_has_heading_body_subsection_split`` reports whether a
    heading/body subsection-split normalization rule fired. That
    surface check is not a grant. The earlier payload-timeline
    refuses stay on their keys. Production refuse inspects the
    callables without invoking them or walking the IR tree.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import apply_runtime_support as apply_runtime_mod

    text_len = apply_runtime_mod._normalized_snapshot_text_len
    in_place_merge = apply_runtime_mod._payload_has_in_place_merge_child
    missing_insert = apply_runtime_mod._section_payload_is_missing_descendant_insert
    heading_split = apply_runtime_mod._payload_has_heading_body_subsection_split
    if not callable(text_len):
        raise TypeError("_normalized_snapshot_text_len must be callable")
    if not callable(in_place_merge):
        raise TypeError("_payload_has_in_place_merge_child must be callable")
    if not callable(missing_insert):
        raise TypeError(
            "_section_payload_is_missing_descendant_insert must be callable"
        )
    if not callable(heading_split):
        raise TypeError(
            "_payload_has_heading_body_subsection_split must be callable"
        )
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "snapshot payload surface helpers "
                        "are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "snapshot payload surface helpers are not a serving owner"
        ),
    )
    _refuse_snapshot_payload_surface_owner_claims(findings)


def refuse_selected_family_payload_destination_helpers(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if payload destination helpers act as an owner.

    ``_payload_contains_relative_target`` walks a payload for a
    relative path. A True/False lookup is not a grant.
    ``_resolved_destination_path_for_rop`` returns a best-effort
    destination path for a renumbered late-waist op. That path is
    not a Packet 3 replacement owner.
    ``_is_rebased_sparse_subsection_surface_exact`` reports whether
    sparse omission alignment produced an exact section surface.
    That classification is not a serving owner.
    ``_emit_section_snapshot`` emits a snapshot onto the caller's
    replay-history ledger. Emitting a snapshot is not a grant. The
    earlier snapshot-payload-surface refuses stay on their keys.
    Production refuse inspects the callables without invoking them
    or walking the IR tree.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import apply_runtime_support as apply_runtime_mod

    relative_target = apply_runtime_mod._payload_contains_relative_target
    dest_path = apply_runtime_mod._resolved_destination_path_for_rop
    rebased_exact = apply_runtime_mod._is_rebased_sparse_subsection_surface_exact
    emit_snapshot = apply_runtime_mod._emit_section_snapshot
    if not callable(relative_target):
        raise TypeError("_payload_contains_relative_target must be callable")
    if not callable(dest_path):
        raise TypeError(
            "_resolved_destination_path_for_rop must be callable"
        )
    if not callable(rebased_exact):
        raise TypeError(
            "_is_rebased_sparse_subsection_surface_exact must be callable"
        )
    if not callable(emit_snapshot):
        raise TypeError("_emit_section_snapshot must be callable")
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "payload destination helpers are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=("payload destination helpers are not a serving owner"),
    )
    _refuse_payload_destination_helper_owner_claims(findings)


def refuse_selected_family_target_scope_helpers(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if target scope helpers act as an owner.

    ``_has_exact_post_repeal_item_shift`` reports whether an exact
    repeal op owns the typed item-shift effect. A True/False check
    is not a grant. ``_is_exact_post_repeal_item_shift_authority``
    authorizes that parser-owned FI item shift at replay consumers.
    That authorization check is not a Packet 3 replacement owner.
    ``_validate_section_source_descendant_scope`` validates a
    lowering-owned descendant-scope carrier. A validation result is
    not a serving owner. ``_legacy_target_section_for_scope`` reads
    the section/part label from a scope view. That label is not a
    grant. The earlier payload-destination refuses stay on their
    keys. Production refuse inspects the callables without invoking
    them or walking the IR tree.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import apply_runtime_support as apply_runtime_mod

    has_shift = apply_runtime_mod._has_exact_post_repeal_item_shift
    shift_authority = apply_runtime_mod._is_exact_post_repeal_item_shift_authority
    validate_scope = apply_runtime_mod._validate_section_source_descendant_scope
    legacy_section = apply_runtime_mod._legacy_target_section_for_scope
    if not callable(has_shift):
        raise TypeError("_has_exact_post_repeal_item_shift must be callable")
    if not callable(shift_authority):
        raise TypeError(
            "_is_exact_post_repeal_item_shift_authority must be callable"
        )
    if not callable(validate_scope):
        raise TypeError(
            "_validate_section_source_descendant_scope must be callable"
        )
    if not callable(legacy_section):
        raise TypeError("_legacy_target_section_for_scope must be callable")
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "target scope helpers are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=("target scope helpers are not a serving owner"),
    )
    _refuse_target_scope_helper_owner_claims(findings)


def refuse_selected_family_scope_kind_helpers(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if scope kind helpers act as an owner.

    ``_legacy_target_special_for_scope`` reads a heading/special
    label from a scope view. That label is not a grant.
    ``_container_kind_for_name`` maps a kind name to an IRNodeKind.
    That mapping is not a Packet 3 replacement owner.
    ``_paragraph_label_prefix_re`` compiles a paragraph label prefix
    stripper. A compiled pattern is not a serving owner. The earlier
    target-scope refuses stay on their keys. Production refuse
    inspects the callables without invoking them or compiling a
    pattern.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import apply_runtime_support as apply_runtime_mod

    legacy_special = apply_runtime_mod._legacy_target_special_for_scope
    container_kind = apply_runtime_mod._container_kind_for_name
    prefix_re = apply_runtime_mod._paragraph_label_prefix_re
    if not callable(legacy_special):
        raise TypeError("_legacy_target_special_for_scope must be callable")
    if not callable(container_kind):
        raise TypeError("_container_kind_for_name must be callable")
    if not callable(prefix_re):
        raise TypeError("_paragraph_label_prefix_re must be callable")
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "scope kind helpers are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=("scope kind helpers are not a serving owner"),
    )
    _refuse_scope_kind_helper_owner_claims(findings)


def refuse_selected_family_insert_parent_helpers(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if insert parent helpers act as an owner.

    ``_resolve_parallel_container_path`` maps a base-XML container
    path onto the live replay tree. That path is not a grant.
    ``_find_insert_parent_path`` locates a parent for a section or
    container insert. That parent path is not a Packet 3 replacement
    owner. ``_find_chapter_insert_parent_path`` locates a parent for
    a new chapter in a part-structured statute. That path is not a
    serving permit. ``_build_subsection_override_map`` is a
    backward-compat wrapper over payload-normalize. The map is not
    a replacement owner. The earlier scope-kind refuses stay on
    their keys. Production refuse inspects the callables without
    invoking them or walking IR.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import apply_runtime_support as apply_runtime_mod

    resolve_parallel = apply_runtime_mod._resolve_parallel_container_path
    find_insert = apply_runtime_mod._find_insert_parent_path
    find_chapter = apply_runtime_mod._find_chapter_insert_parent_path
    override_map = apply_runtime_mod._build_subsection_override_map
    if not callable(resolve_parallel):
        raise TypeError("_resolve_parallel_container_path must be callable")
    if not callable(find_insert):
        raise TypeError("_find_insert_parent_path must be callable")
    if not callable(find_chapter):
        raise TypeError("_find_chapter_insert_parent_path must be callable")
    if not callable(override_map):
        raise TypeError("_build_subsection_override_map must be callable")
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "insert parent helpers are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=("insert parent helpers are not a serving owner"),
    )
    _refuse_insert_parent_helper_owner_claims(findings)


def refuse_selected_family_subsection_slot_assignment(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if subsection slot assignment acts as an owner.

    ``_build_subsection_slot_assignment`` is a backward-compat
    wrapper over payload-normalize. The typed assignment it
    delegates to is not a grant and not a Packet 3 replacement
    owner. The earlier insert-parent refuse stays on its keys,
    including the sibling ``_build_subsection_override_map``
    wrapper. Production refuse inspects the callable without
    invoking it or walking IR.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import apply_runtime_support as apply_runtime_mod

    slot_assignment = apply_runtime_mod._build_subsection_slot_assignment
    if not callable(slot_assignment):
        raise TypeError("_build_subsection_slot_assignment must be callable")
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "subsection slot assignment is not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=("subsection slot assignment is not a serving owner"),
    )
    _refuse_subsection_slot_assignment_owner_claims(findings)


def refuse_selected_family_payload_normalize_slot_assignment(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if payload-normalize slot assignment acts as an owner.

    ``payload_normalize._build_subsection_slot_assignment`` builds the
    typed sparse subsection assignment product. That product is not a
    grant. ``_build_subsection_override_map`` is a backward-compat
    map wrapper over that product. ``_empty_subsection_slot_assignment``
    returns an empty assignment. ``_assign_subsection_slots`` binds
    payload slots to changed moments. Those helpers are not a Packet 3
    replacement owner. The earlier apply-runtime wrapper refuse stays
    on its keys. Production refuse inspects the callables without
    invoking them or walking IR.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import payload_normalize as payload_normalize_mod

    slot_assignment = payload_normalize_mod._build_subsection_slot_assignment
    override_map = payload_normalize_mod._build_subsection_override_map
    empty_assignment = payload_normalize_mod._empty_subsection_slot_assignment
    assign_slots = payload_normalize_mod._assign_subsection_slots
    if not callable(slot_assignment):
        raise TypeError(
            "payload_normalize._build_subsection_slot_assignment must be callable"
        )
    if not callable(override_map):
        raise TypeError(
            "payload_normalize._build_subsection_override_map must be callable"
        )
    if not callable(empty_assignment):
        raise TypeError(
            "payload_normalize._empty_subsection_slot_assignment must be callable"
        )
    if not callable(assign_slots):
        raise TypeError(
            "payload_normalize._assign_subsection_slots must be callable"
        )
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "payload-normalize slot assignment is not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=("payload-normalize slot assignment is not a serving owner"),
    )
    _refuse_payload_normalize_slot_assignment_owner_claims(findings)


def refuse_selected_family_payload_normalize_slot_inputs(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if payload-normalize slot inputs act as an owner.

    ``payload_normalize._collect_subsection_slot_inputs`` collects typed
    sparse subsection-slot inputs for one group. Those inputs are not
    a grant. ``_detect_fallback_order_mismatches`` reports positional
    fallback inversions. ``_attach_terminal_section_omission_to_tail_subsection``
    carries a section-level terminal omission onto the live tail.
    ``_drop_item_replaces_missing_from_sparse_payload`` drops item
    replaces with no recoverable body. Those helpers are not a Packet 3
    replacement owner. The earlier slot-assignment refuse stays on its
    keys. Production refuse inspects the callables without invoking
    them or walking IR.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import payload_normalize as payload_normalize_mod

    collect_inputs = payload_normalize_mod._collect_subsection_slot_inputs
    detect_mismatches = payload_normalize_mod._detect_fallback_order_mismatches
    attach_omission = (
        payload_normalize_mod._attach_terminal_section_omission_to_tail_subsection
    )
    drop_missing = (
        payload_normalize_mod._drop_item_replaces_missing_from_sparse_payload
    )
    if not callable(collect_inputs):
        raise TypeError(
            "payload_normalize._collect_subsection_slot_inputs must be callable"
        )
    if not callable(detect_mismatches):
        raise TypeError(
            "payload_normalize._detect_fallback_order_mismatches must be callable"
        )
    if not callable(attach_omission):
        raise TypeError(
            "payload_normalize._attach_terminal_section_omission_to_tail_subsection "
            "must be callable"
        )
    if not callable(drop_missing):
        raise TypeError(
            "payload_normalize._drop_item_replaces_missing_from_sparse_payload "
            "must be callable"
        )
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "payload-normalize slot inputs are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=("payload-normalize slot inputs are not a serving owner"),
    )
    _refuse_payload_normalize_slot_input_owner_claims(findings)


def refuse_selected_family_payload_normalize_mixed_sparse(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if payload-normalize mixed-sparse helpers act as an owner.

    ``payload_normalize._mixed_sparse_slot_cross_paragraph_bindings``
    reports one sparse slot reused across item ops and a different
    plain moment. That observation is not a grant.
    ``_split_mixed_sparse_slot_cross_paragraph_payloads`` prunes
    cross-paragraph item bodies from a plain moment replacement.
    ``_record_duplicate_item_slot_bindings`` accounts same-moment
    slot sharing. ``_elaborate_sparse_subsection_payload`` runs the
    sparse subsection elaboration tail. Those helpers are not a
    Packet 3 replacement owner. The earlier slot-input refuse stays
    on its keys. Production refuse inspects the callables without
    invoking them or walking IR.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import payload_normalize as payload_normalize_mod

    mixed_bindings = (
        payload_normalize_mod._mixed_sparse_slot_cross_paragraph_bindings
    )
    split_payloads = (
        payload_normalize_mod._split_mixed_sparse_slot_cross_paragraph_payloads
    )
    record_duplicates = (
        payload_normalize_mod._record_duplicate_item_slot_bindings
    )
    elaborate_sparse = (
        payload_normalize_mod._elaborate_sparse_subsection_payload
    )
    if not callable(mixed_bindings):
        raise TypeError(
            "payload_normalize._mixed_sparse_slot_cross_paragraph_bindings "
            "must be callable"
        )
    if not callable(split_payloads):
        raise TypeError(
            "payload_normalize._split_mixed_sparse_slot_cross_paragraph_payloads "
            "must be callable"
        )
    if not callable(record_duplicates):
        raise TypeError(
            "payload_normalize._record_duplicate_item_slot_bindings "
            "must be callable"
        )
    if not callable(elaborate_sparse):
        raise TypeError(
            "payload_normalize._elaborate_sparse_subsection_payload "
            "must be callable"
        )
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "payload-normalize mixed-sparse helpers are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "payload-normalize mixed-sparse helpers are not a serving owner"
        ),
    )
    _refuse_payload_normalize_mixed_sparse_owner_claims(findings)


def refuse_selected_family_payload_normalize_row_anchors(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if payload-normalize row-anchor helpers act as an owner.

    ``payload_normalize._row_anchor`` reads a normalized row-anchor
    attr. That string is not a grant. ``_paragraph_text_row_anchor``
    derives an anchor from paragraph text. ``_match_live_row_anchor``
    looks up a live row by that anchor. ``_match_amendment_row_anchor``
    matches a source row carrying a compound label. Those helpers are
    not a Packet 3 replacement owner. The earlier mixed-sparse refuse
    stays on its keys. Production refuse inspects the callables
    without invoking them or walking IR.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import payload_normalize as payload_normalize_mod

    row_anchor = payload_normalize_mod._row_anchor
    paragraph_anchor = payload_normalize_mod._paragraph_text_row_anchor
    match_live = payload_normalize_mod._match_live_row_anchor
    match_amendment = payload_normalize_mod._match_amendment_row_anchor
    if not callable(row_anchor):
        raise TypeError("payload_normalize._row_anchor must be callable")
    if not callable(paragraph_anchor):
        raise TypeError(
            "payload_normalize._paragraph_text_row_anchor must be callable"
        )
    if not callable(match_live):
        raise TypeError(
            "payload_normalize._match_live_row_anchor must be callable"
        )
    if not callable(match_amendment):
        raise TypeError(
            "payload_normalize._match_amendment_row_anchor must be callable"
        )
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "payload-normalize row-anchor helpers are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "payload-normalize row-anchor helpers are not a serving owner"
        ),
    )
    _refuse_payload_normalize_row_anchor_owner_claims(findings)


def refuse_selected_family_payload_normalize_row_tables(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if payload-normalize row-table helpers act as an owner.

    ``payload_normalize._single_subsection_row_table`` returns a
    single-subsection table when every paragraph is an anchored row
    or repeal placeholder. That subsection is not a grant.
    ``_single_subsection_paragraph_row_list`` returns a paragraph
    list when text can be row anchors. ``_strip_table_header_prefix``
    strips a court-table header prefix. ``_table_row_cell_texts``
    collects cell texts from one row. Those helpers are not a
    Packet 3 replacement owner. The earlier row-anchor refuse stays
    on its keys. Production refuse inspects the callables without
    invoking them or walking IR.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import payload_normalize as payload_normalize_mod

    row_table = payload_normalize_mod._single_subsection_row_table
    paragraph_list = payload_normalize_mod._single_subsection_paragraph_row_list
    strip_prefix = payload_normalize_mod._strip_table_header_prefix
    cell_texts = payload_normalize_mod._table_row_cell_texts
    if not callable(row_table):
        raise TypeError(
            "payload_normalize._single_subsection_row_table must be callable"
        )
    if not callable(paragraph_list):
        raise TypeError(
            "payload_normalize._single_subsection_paragraph_row_list "
            "must be callable"
        )
    if not callable(strip_prefix):
        raise TypeError(
            "payload_normalize._strip_table_header_prefix must be callable"
        )
    if not callable(cell_texts):
        raise TypeError(
            "payload_normalize._table_row_cell_texts must be callable"
        )
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "payload-normalize row-table helpers are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "payload-normalize row-table helpers are not a serving owner"
        ),
    )
    _refuse_payload_normalize_row_table_owner_claims(findings)


def refuse_selected_family_payload_normalize_province_tables(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if payload-normalize province-table helpers act as an owner.

    ``payload_normalize._section_province_table`` returns the unique
    province table under a single-subsection section. That table is
    not a grant. ``_province_anchor_from_header`` strips a lääni
    suffix from a header. ``_layout_province_table`` groups rows by
    province header. ``_merge_province_table_rows`` merges named
    amendment blocks onto the live layout. Those helpers are not a
    Packet 3 replacement owner. The earlier row-table refuse stays
    on its keys. Production refuse inspects the callables without
    invoking them or walking IR.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import payload_normalize as payload_normalize_mod

    section_table = payload_normalize_mod._section_province_table
    header_anchor = payload_normalize_mod._province_anchor_from_header
    layout_table = payload_normalize_mod._layout_province_table
    merge_rows = payload_normalize_mod._merge_province_table_rows
    if not callable(section_table):
        raise TypeError(
            "payload_normalize._section_province_table must be callable"
        )
    if not callable(header_anchor):
        raise TypeError(
            "payload_normalize._province_anchor_from_header must be callable"
        )
    if not callable(layout_table):
        raise TypeError(
            "payload_normalize._layout_province_table must be callable"
        )
    if not callable(merge_rows):
        raise TypeError(
            "payload_normalize._merge_province_table_rows must be callable"
        )
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "payload-normalize province-table helpers are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "payload-normalize province-table helpers are not a serving owner"
        ),
    )
    _refuse_payload_normalize_province_table_owner_claims(findings)


def refuse_selected_family_payload_normalize_table_row_rewrites(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if payload-normalize table-row rewrite helpers act as an owner.

    ``payload_normalize._replace_section_table_rows`` rebuilds a
    section around merged table rows. That rebuilt tree is not a
    grant. ``_rewrite_named_row_province_table_replaces`` merges
    partial province-table payloads into the live layout.
    ``_rewrite_named_row_table_replaces`` resolves named row-table
    replaces into concrete row item targets.
    ``_rewrite_partial_whole_section_table_payload`` rewrites partial
    table bodies into row-level replaces. Those helpers are not a
    Packet 3 replacement owner. The earlier province-table refuse
    stays on its keys. Production refuse inspects the callables
    without invoking them or walking IR.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import payload_normalize as payload_normalize_mod

    replace_rows = payload_normalize_mod._replace_section_table_rows
    rewrite_province = (
        payload_normalize_mod._rewrite_named_row_province_table_replaces
    )
    rewrite_named = payload_normalize_mod._rewrite_named_row_table_replaces
    rewrite_partial = (
        payload_normalize_mod._rewrite_partial_whole_section_table_payload
    )
    if not callable(replace_rows):
        raise TypeError(
            "payload_normalize._replace_section_table_rows must be callable"
        )
    if not callable(rewrite_province):
        raise TypeError(
            "payload_normalize._rewrite_named_row_province_table_replaces "
            "must be callable"
        )
    if not callable(rewrite_named):
        raise TypeError(
            "payload_normalize._rewrite_named_row_table_replaces must be callable"
        )
    if not callable(rewrite_partial):
        raise TypeError(
            "payload_normalize._rewrite_partial_whole_section_table_payload "
            "must be callable"
        )
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "payload-normalize table-row rewrite helpers are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "payload-normalize table-row rewrite helpers are not a serving owner"
        ),
    )
    _refuse_payload_normalize_table_row_rewrite_owner_claims(findings)


def refuse_selected_family_payload_normalize_ordered_list_rewrites(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if payload-normalize ordered-list rewrite helpers act as an owner.

    ``payload_normalize._rewrite_internal_ordered_list_inserts``
    rewrites a section-level insert into ordered-list members. That
    rewrite is not a grant. ``_infer_ordered_list_insert_targets``
    proposes insert labels from payload order. ``_source_targets_internal_ordered_list``
    is a source-text prefilter. ``_sparse_internal_list_payload_slots``
    collects sparse list payload slots. Those helpers are not a
    Packet 3 replacement owner. The earlier table-row rewrite refuse
    stays on its keys. Production refuse inspects the callables
    without invoking them or walking IR.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import payload_normalize as payload_normalize_mod

    rewrite_inserts = (
        payload_normalize_mod._rewrite_internal_ordered_list_inserts
    )
    infer_targets = payload_normalize_mod._infer_ordered_list_insert_targets
    source_targets = (
        payload_normalize_mod._source_targets_internal_ordered_list
    )
    payload_slots = payload_normalize_mod._sparse_internal_list_payload_slots
    if not callable(rewrite_inserts):
        raise TypeError(
            "payload_normalize._rewrite_internal_ordered_list_inserts "
            "must be callable"
        )
    if not callable(infer_targets):
        raise TypeError(
            "payload_normalize._infer_ordered_list_insert_targets "
            "must be callable"
        )
    if not callable(source_targets):
        raise TypeError(
            "payload_normalize._source_targets_internal_ordered_list "
            "must be callable"
        )
    if not callable(payload_slots):
        raise TypeError(
            "payload_normalize._sparse_internal_list_payload_slots "
            "must be callable"
        )
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "payload-normalize ordered-list rewrite helpers are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "payload-normalize ordered-list rewrite helpers are not a serving owner"
        ),
    )
    _refuse_payload_normalize_ordered_list_rewrite_owner_claims(findings)


def refuse_selected_family_payload_normalize_named_row_repeals(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if payload-normalize named-row repeal helpers act as an owner.

    ``payload_normalize._rewrite_named_row_table_repeals`` resolves
    named row-table repeals into concrete row item targets. That
    rewrite is not a grant.
    ``_detect_sparse_subsection_tail_preservation_risk`` reports
    omitted trailing live moments. ``_internal_ordered_list_source_op_id``
    and ``_internal_ordered_list_member_op_id`` mint source-member
    identities. Those helpers are not a Packet 3 replacement owner.
    The earlier ordered-list rewrite refuse stays on its keys.
    Production refuse inspects the callables without invoking them
    or walking IR.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import payload_normalize as payload_normalize_mod

    rewrite_repeals = payload_normalize_mod._rewrite_named_row_table_repeals
    tail_risk = (
        payload_normalize_mod._detect_sparse_subsection_tail_preservation_risk
    )
    source_op_id = payload_normalize_mod._internal_ordered_list_source_op_id
    member_op_id = payload_normalize_mod._internal_ordered_list_member_op_id
    if not callable(rewrite_repeals):
        raise TypeError(
            "payload_normalize._rewrite_named_row_table_repeals must be callable"
        )
    if not callable(tail_risk):
        raise TypeError(
            "payload_normalize._detect_sparse_subsection_tail_preservation_risk "
            "must be callable"
        )
    if not callable(source_op_id):
        raise TypeError(
            "payload_normalize._internal_ordered_list_source_op_id "
            "must be callable"
        )
    if not callable(member_op_id):
        raise TypeError(
            "payload_normalize._internal_ordered_list_member_op_id "
            "must be callable"
        )
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "payload-normalize named-row repeal helpers are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "payload-normalize named-row repeal helpers are not a serving owner"
        ),
    )
    _refuse_payload_normalize_named_row_repeal_owner_claims(findings)


def refuse_selected_family_payload_normalize_ordered_list_keys(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if payload-normalize ordered-list key helpers act as an owner.

    ``payload_normalize._ordered_list_key`` normalizes list-item text
    for insertion order. That string is not a grant.
    ``_single_live_subsection_with_list_window`` locates a live
    subsection list window. That window is not a Packet 3 replacement
    owner. The earlier named-row repeal refuse stays on its keys.
    Production refuse inspects the callables without invoking them
    or walking IR.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import payload_normalize as payload_normalize_mod

    list_key = payload_normalize_mod._ordered_list_key
    list_window = payload_normalize_mod._single_live_subsection_with_list_window
    if not callable(list_key):
        raise TypeError("payload_normalize._ordered_list_key must be callable")
    if not callable(list_window):
        raise TypeError(
            "payload_normalize._single_live_subsection_with_list_window "
            "must be callable"
        )
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "payload-normalize ordered-list key helpers are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "payload-normalize ordered-list key helpers are not a serving owner"
        ),
    )
    _refuse_payload_normalize_ordered_list_key_owner_claims(findings)


def refuse_selected_family_payload_normalize_live_elaboration(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if payload-normalize live elaboration acts as an owner.

    ``payload_normalize.elaborate_payload_against_live`` normalizes
    one group's payload and target ops against live state. That
    result is not a grant. ``GroupPayloadNormalizationResult`` is
    the typed elaboration product. ``prepare_payload_surface``
    builds a precomputed surface. ``payload_elaboration_projection_from_group_result``
    projects that product. Those helpers are not a Packet 3
    replacement owner. The earlier ordered-list key refuse stays
    on its keys. Production refuse inspects the callables and
    type without invoking them or walking IR.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import payload_normalize as payload_normalize_mod

    elaborate = payload_normalize_mod.elaborate_payload_against_live
    result_type = payload_normalize_mod.GroupPayloadNormalizationResult
    prepare_surface = payload_normalize_mod.prepare_payload_surface
    project_result = (
        payload_normalize_mod.payload_elaboration_projection_from_group_result
    )
    if not callable(elaborate):
        raise TypeError(
            "payload_normalize.elaborate_payload_against_live must be callable"
        )
    if type(result_type) is not type:
        raise TypeError(
            "payload_normalize.GroupPayloadNormalizationResult must be a type"
        )
    if not callable(prepare_surface):
        raise TypeError(
            "payload_normalize.prepare_payload_surface must be callable"
        )
    if not callable(project_result):
        raise TypeError(
            "payload_normalize.payload_elaboration_projection_from_group_result "
            "must be callable"
        )
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "payload-normalize live elaboration is not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=("payload-normalize live elaboration is not a serving owner"),
    )
    _refuse_payload_normalize_live_elaboration_owner_claims(findings)


def refuse_selected_family_payload_normalize_intro_list_helpers(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if payload-normalize intro-list helpers act as an owner.

    ``payload_normalize._collapse_intro_list_subsections_inside_section_ir``
    collapses intro-plus-numbered sibling subsections into one
    subsection payload. That tree is not a grant.
    ``_align_sparse_omission_subsections_to_live`` remaps omission
    labels onto live slots. ``_normalize_item_like_target`` rewrites
    numeric subsection targets that look like items.
    ``_prune_container_payload_sections_shadowed_by_standalone_targets``
    drops shadowed container payload sections. Those helpers are not
    a Packet 3 replacement owner. The earlier live-elaboration refuse
    stays on its keys. Production refuse inspects the callables
    without invoking them or walking IR.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import payload_normalize as payload_normalize_mod

    collapse_intro = (
        payload_normalize_mod._collapse_intro_list_subsections_inside_section_ir
    )
    align_sparse = (
        payload_normalize_mod._align_sparse_omission_subsections_to_live
    )
    normalize_item = payload_normalize_mod._normalize_item_like_target
    prune_container = (
        payload_normalize_mod._prune_container_payload_sections_shadowed_by_standalone_targets
    )
    if not callable(collapse_intro):
        raise TypeError(
            "payload_normalize._collapse_intro_list_subsections_inside_section_ir "
            "must be callable"
        )
    if not callable(align_sparse):
        raise TypeError(
            "payload_normalize._align_sparse_omission_subsections_to_live "
            "must be callable"
        )
    if not callable(normalize_item):
        raise TypeError(
            "payload_normalize._normalize_item_like_target must be callable"
        )
    if not callable(prune_container):
        raise TypeError(
            "payload_normalize._prune_container_payload_sections_shadowed_by_standalone_targets "
            "must be callable"
        )
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "payload-normalize intro-list helpers are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=("payload-normalize intro-list helpers are not a serving owner"),
    )
    _refuse_payload_normalize_intro_list_owner_claims(findings)


def refuse_selected_family_payload_normalize_intro_fold_helpers(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if payload-normalize intro-fold helpers act as an owner.

    ``payload_normalize._fold_intro_list_continuation_subsection_before_omission``
    folds content-only continuation subsections into a preceding
    intro-list subsection. That tree is not a grant.
    ``_split_fused_restarted_subsection_across_consecutive_replaces``
    splits a subsection when consecutive moments restart numbering.
    ``_split_flattened_insert_subsection_tail`` splits a flattened
    multi-moment INSERT payload. ``_fold_single_insert_subsection_list_tail``
    folds a sibling tail into the one inserted list-shaped moment.
    Those helpers are not a Packet 3 replacement owner. The earlier
    intro-list refuse stays on its keys. Production refuse inspects
    the callables without invoking them or walking IR.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import payload_normalize as payload_normalize_mod

    fold_continuation = (
        payload_normalize_mod._fold_intro_list_continuation_subsection_before_omission
    )
    split_fused = (
        payload_normalize_mod._split_fused_restarted_subsection_across_consecutive_replaces
    )
    split_flattened = (
        payload_normalize_mod._split_flattened_insert_subsection_tail
    )
    fold_insert_tail = (
        payload_normalize_mod._fold_single_insert_subsection_list_tail
    )
    if not callable(fold_continuation):
        raise TypeError(
            "payload_normalize._fold_intro_list_continuation_subsection_before_omission "
            "must be callable"
        )
    if not callable(split_fused):
        raise TypeError(
            "payload_normalize._split_fused_restarted_subsection_across_consecutive_replaces "
            "must be callable"
        )
    if not callable(split_flattened):
        raise TypeError(
            "payload_normalize._split_flattened_insert_subsection_tail "
            "must be callable"
        )
    if not callable(fold_insert_tail):
        raise TypeError(
            "payload_normalize._fold_single_insert_subsection_list_tail "
            "must be callable"
        )
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "payload-normalize intro-fold helpers are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=("payload-normalize intro-fold helpers are not a serving owner"),
    )
    _refuse_payload_normalize_intro_fold_owner_claims(findings)


def refuse_selected_family_payload_normalize_split_target_helpers(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if payload-normalize split-target helpers act as an owner.

    ``payload_normalize._fold_split_target_subsection_intro_list_tail``
    folds a source-split legal moment back into the explicitly
    targeted slot. That tree is not a grant.
    ``_fold_multi_target_subsection_list_wrapups`` folds wrap-up
    slots into multiple explicit list moments.
    ``_split_final_list_item_trailing_subsection`` promotes a
    detached sentence glued to the final list item.
    ``_fold_split_omission_subsection_prefix_into_following_intro_list``
    folds split omission-bracketed prefixes into one subsection.
    Those helpers are not a Packet 3 replacement owner. The earlier
    intro-fold refuse stays on its keys. Production refuse inspects
    the callables without invoking them or walking IR.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import payload_normalize as payload_normalize_mod

    fold_split_target = (
        payload_normalize_mod._fold_split_target_subsection_intro_list_tail
    )
    fold_wrapups = (
        payload_normalize_mod._fold_multi_target_subsection_list_wrapups
    )
    split_trailing = (
        payload_normalize_mod._split_final_list_item_trailing_subsection
    )
    fold_omission_prefix = (
        payload_normalize_mod._fold_split_omission_subsection_prefix_into_following_intro_list
    )
    if not callable(fold_split_target):
        raise TypeError(
            "payload_normalize._fold_split_target_subsection_intro_list_tail "
            "must be callable"
        )
    if not callable(fold_wrapups):
        raise TypeError(
            "payload_normalize._fold_multi_target_subsection_list_wrapups "
            "must be callable"
        )
    if not callable(split_trailing):
        raise TypeError(
            "payload_normalize._split_final_list_item_trailing_subsection "
            "must be callable"
        )
    if not callable(fold_omission_prefix):
        raise TypeError(
            "payload_normalize._fold_split_omission_subsection_prefix_into_following_intro_list "
            "must be callable"
        )
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "payload-normalize split-target helpers are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=("payload-normalize split-target helpers are not a serving owner"),
    )
    _refuse_payload_normalize_split_target_owner_claims(findings)


def refuse_selected_family_payload_normalize_carried_subsection_helpers(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if payload-normalize carried-subsection helpers act as an owner.

    ``payload_normalize._prune_carried_subsections_outside_single_target_moment_ir``
    prunes sibling moments from a section payload that only owns
    one moment. That prune is not a grant.
    ``_fold_continuation_row_subsections_into_previous_subsection``
    folds row-like continuation subsections into the preceding
    subsection. ``_fold_text_table_row_subsections_into_target_subsection``
    folds textual table-row siblings into one targeted moment.
    ``_is_text_table_row_subsection`` classifies those siblings.
    Those helpers are not a Packet 3 replacement owner. The earlier
    split-target refuse stays on its keys. Production refuse inspects
    the callables without invoking them or walking IR.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import payload_normalize as payload_normalize_mod

    prune_carried = (
        payload_normalize_mod._prune_carried_subsections_outside_single_target_moment_ir
    )
    fold_continuation = (
        payload_normalize_mod._fold_continuation_row_subsections_into_previous_subsection
    )
    fold_table_rows = (
        payload_normalize_mod._fold_text_table_row_subsections_into_target_subsection
    )
    is_table_row = payload_normalize_mod._is_text_table_row_subsection
    if not callable(prune_carried):
        raise TypeError(
            "payload_normalize._prune_carried_subsections_outside_single_target_moment_ir "
            "must be callable"
        )
    if not callable(fold_continuation):
        raise TypeError(
            "payload_normalize._fold_continuation_row_subsections_into_previous_subsection "
            "must be callable"
        )
    if not callable(fold_table_rows):
        raise TypeError(
            "payload_normalize._fold_text_table_row_subsections_into_target_subsection "
            "must be callable"
        )
    if not callable(is_table_row):
        raise TypeError(
            "payload_normalize._is_text_table_row_subsection must be callable"
        )
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "payload-normalize carried-subsection helpers are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "payload-normalize carried-subsection helpers are not a serving owner"
        ),
    )
    _refuse_payload_normalize_carried_subsection_owner_claims(findings)


def refuse_selected_family_payload_normalize_container_pruning_helpers(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if payload-normalize container-pruning helpers act as an owner.

    ``payload_normalize._container_payload_section_child_path`` formats a
    container-payload section child path. That string is not a grant.
    ``_container_payload_section_child_paths`` walks IR children to collect
    those paths. ``_container_pruning_is_expected_heading_only`` reports
    whether a container prune is expected heading-only behavior.
    ``_split_historical_top_level_kohta_payload_ir`` splits a historical
    top-level kohta payload into targeted subsections. Those helpers are
    not a Packet 3 replacement owner. The earlier carried-subsection
    refuse stays on its keys. Production refuse inspects the callables
    without invoking them or walking IR.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import payload_normalize as payload_normalize_mod

    child_path = payload_normalize_mod._container_payload_section_child_path
    child_paths = payload_normalize_mod._container_payload_section_child_paths
    heading_only = (
        payload_normalize_mod._container_pruning_is_expected_heading_only
    )
    split_kohta = (
        payload_normalize_mod._split_historical_top_level_kohta_payload_ir
    )
    if not callable(child_path):
        raise TypeError(
            "payload_normalize._container_payload_section_child_path "
            "must be callable"
        )
    if not callable(child_paths):
        raise TypeError(
            "payload_normalize._container_payload_section_child_paths "
            "must be callable"
        )
    if not callable(heading_only):
        raise TypeError(
            "payload_normalize._container_pruning_is_expected_heading_only "
            "must be callable"
        )
    if not callable(split_kohta):
        raise TypeError(
            "payload_normalize._split_historical_top_level_kohta_payload_ir "
            "must be callable"
        )
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "payload-normalize container-pruning helpers are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "payload-normalize container-pruning helpers are not a serving owner"
        ),
    )
    _refuse_payload_normalize_container_pruning_owner_claims(findings)


def refuse_selected_family_payload_normalize_frontend_split_rebase_helpers(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if payload-normalize frontend-split rebase helpers act as an owner.

    ``payload_normalize._container_pruning_is_expected_frontend_split``
    reports whether a container prune is frontend-owned split behavior.
    That True/False is not a grant.
    ``_has_historical_top_level_kohta_subsection_ops`` reports whether a
    group carries the historical top-level kohta recognizer.
    ``_rebase_item_targets_to_sparse_slot_labels`` rebases item-targeted
    ops onto a shared sparse slot. ``_rebase_numbered_table_offset_targets_to_sparse_slot_labels``
    rebases legal-moment targets over table-as-subsection offsets.
    Those helpers are not a Packet 3 replacement owner. The earlier
    container-pruning refuse stays on its keys. Production refuse
    inspects the callables without invoking them or walking IR.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import payload_normalize as payload_normalize_mod

    frontend_split = (
        payload_normalize_mod._container_pruning_is_expected_frontend_split
    )
    has_kohta = (
        payload_normalize_mod._has_historical_top_level_kohta_subsection_ops
    )
    rebase_items = (
        payload_normalize_mod._rebase_item_targets_to_sparse_slot_labels
    )
    rebase_table = (
        payload_normalize_mod._rebase_numbered_table_offset_targets_to_sparse_slot_labels
    )
    if not callable(frontend_split):
        raise TypeError(
            "payload_normalize._container_pruning_is_expected_frontend_split "
            "must be callable"
        )
    if not callable(has_kohta):
        raise TypeError(
            "payload_normalize._has_historical_top_level_kohta_subsection_ops "
            "must be callable"
        )
    if not callable(rebase_items):
        raise TypeError(
            "payload_normalize._rebase_item_targets_to_sparse_slot_labels "
            "must be callable"
        )
    if not callable(rebase_table):
        raise TypeError(
            "payload_normalize._rebase_numbered_table_offset_targets_to_sparse_slot_labels "
            "must be callable"
        )
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "payload-normalize frontend-split rebase helpers are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "payload-normalize frontend-split rebase helpers are not a serving owner"
        ),
    )
    _refuse_payload_normalize_frontend_split_rebase_owner_claims(findings)


def refuse_selected_family_payload_normalize_sparse_rebase_helpers(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if payload-normalize sparse-rebase helpers act as an owner.

    ``payload_normalize._rebase_sparse_stale_predecessor_replace`` rebases
    one sparse plain REPLACE when the live predecessor owns the slot.
    That rebase is not a grant.
    ``_rebase_duplicate_target_shifted_replace`` rebases a duplicate-target
    REPLACE onto its shifted successor slot.
    ``_rebase_replaced_renumber_sources_to_destinations`` rebases
    same-wave REPLACE sources onto typed renumber destinations.
    ``_expand_post_omission_tail_insert_subsections`` expands a lone tail
    INSERT across unlabeled post-omission siblings. Those helpers are not
    a Packet 3 replacement owner. The earlier frontend-split rebase refuse
    stays on its keys. Production refuse inspects the callables without
    invoking them or walking IR.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import payload_normalize as payload_normalize_mod

    rebase_stale = (
        payload_normalize_mod._rebase_sparse_stale_predecessor_replace
    )
    rebase_duplicate = (
        payload_normalize_mod._rebase_duplicate_target_shifted_replace
    )
    rebase_renumber = (
        payload_normalize_mod._rebase_replaced_renumber_sources_to_destinations
    )
    expand_tail = (
        payload_normalize_mod._expand_post_omission_tail_insert_subsections
    )
    if not callable(rebase_stale):
        raise TypeError(
            "payload_normalize._rebase_sparse_stale_predecessor_replace "
            "must be callable"
        )
    if not callable(rebase_duplicate):
        raise TypeError(
            "payload_normalize._rebase_duplicate_target_shifted_replace "
            "must be callable"
        )
    if not callable(rebase_renumber):
        raise TypeError(
            "payload_normalize._rebase_replaced_renumber_sources_to_destinations "
            "must be callable"
        )
    if not callable(expand_tail):
        raise TypeError(
            "payload_normalize._expand_post_omission_tail_insert_subsections "
            "must be callable"
        )
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "payload-normalize sparse-rebase helpers are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "payload-normalize sparse-rebase helpers are not a serving owner"
        ),
    )
    _refuse_payload_normalize_sparse_rebase_owner_claims(findings)


def refuse_selected_family_payload_normalize_omission_split_helpers(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if payload-normalize omission-split helpers act as an owner.

    ``payload_normalize._split_sparse_omission_single_subsection_across_consecutive_replaces``
    splits one merged sparse payload subsection across consecutive
    replaces. That split tree is not a grant.
    ``_split_single_target_subsection_carried_live_tail`` trims carried
    later live moments out of one explicitly targeted moment. Those
    helpers are not a Packet 3 replacement owner. The earlier
    sparse-rebase refuse stays on its keys. Production refuse inspects
    the callables without invoking them or walking IR.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import payload_normalize as payload_normalize_mod

    split_sparse = (
        payload_normalize_mod._split_sparse_omission_single_subsection_across_consecutive_replaces
    )
    split_carried = (
        payload_normalize_mod._split_single_target_subsection_carried_live_tail
    )
    if not callable(split_sparse):
        raise TypeError(
            "payload_normalize._split_sparse_omission_single_subsection_across_consecutive_replaces "
            "must be callable"
        )
    if not callable(split_carried):
        raise TypeError(
            "payload_normalize._split_single_target_subsection_carried_live_tail "
            "must be callable"
        )
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "payload-normalize omission-split helpers are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "payload-normalize omission-split helpers are not a serving owner"
        ),
    )
    _refuse_payload_normalize_omission_split_owner_claims(findings)


def refuse_selected_family_payload_normalize_redundant_item_helpers(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if payload-normalize redundant-item helpers act as an owner.

    ``payload_normalize._drop_redundant_item_ops_claimed_by_sparse_slot``
    drops redundant item INSERTs when the same slot already carries the
    item. That filtered list is not a grant and not a Packet 3
    replacement owner. The earlier omission-split refuse stays on its
    keys. Production refuse inspects the callable without invoking it
    or walking IR.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import payload_normalize as payload_normalize_mod

    drop_redundant = (
        payload_normalize_mod._drop_redundant_item_ops_claimed_by_sparse_slot
    )
    if not callable(drop_redundant):
        raise TypeError(
            "payload_normalize._drop_redundant_item_ops_claimed_by_sparse_slot "
            "must be callable"
        )
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "payload-normalize redundant-item helpers are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "payload-normalize redundant-item helpers are not a serving owner"
        ),
    )
    _refuse_payload_normalize_redundant_item_owner_claims(findings)


def refuse_selected_family_payload_normalize_slot_assign_internals(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if payload-normalize slot-assignment internals act as an owner.

    ``payload_normalize._assign_duplicate_target_slot_ops`` binds one
    INSERT and one REPLACE that share a visible target onto exact and
    shifted slots. That binding is not a grant.
    ``_assign_insert_before_moved_same_target_slot_ops`` binds INSERT N
    before the source slot for an explicitly moved REPLACE N.
    ``_assign_multi_paragraph_item_slot_ops`` binds item-targeted ops
    that span several moments to per-moment slots.
    ``_assign_same_target_item_slot_bundles`` binds one source slot
    carrying a complete same-moment item bundle. Those helpers are not
    a Packet 3 replacement owner. The earlier slot-assignment and
    redundant-item refuses stay on their keys. Production refuse
    inspects the callables without invoking them or walking IR.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import payload_normalize as payload_normalize_mod

    assign_duplicate = payload_normalize_mod._assign_duplicate_target_slot_ops
    assign_insert_before = (
        payload_normalize_mod._assign_insert_before_moved_same_target_slot_ops
    )
    assign_multi = payload_normalize_mod._assign_multi_paragraph_item_slot_ops
    assign_bundles = payload_normalize_mod._assign_same_target_item_slot_bundles
    if not callable(assign_duplicate):
        raise TypeError(
            "payload_normalize._assign_duplicate_target_slot_ops must be callable"
        )
    if not callable(assign_insert_before):
        raise TypeError(
            "payload_normalize._assign_insert_before_moved_same_target_slot_ops "
            "must be callable"
        )
    if not callable(assign_multi):
        raise TypeError(
            "payload_normalize._assign_multi_paragraph_item_slot_ops "
            "must be callable"
        )
    if not callable(assign_bundles):
        raise TypeError(
            "payload_normalize._assign_same_target_item_slot_bundles "
            "must be callable"
        )
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "payload-normalize slot-assignment internals are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "payload-normalize slot-assignment internals are not a serving owner"
        ),
    )
    _refuse_payload_normalize_slot_assign_internal_owner_claims(findings)


def refuse_selected_family_payload_normalize_item_matched_slot_helpers(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if payload-normalize item-matched slot helpers act as an owner.

    ``payload_normalize._assign_unlabeled_table_item_row_ops`` binds
    same-moment item ops to unlabeled source table rows by source order.
    That binding is not a grant.
    ``_assign_item_matched_slot_ops`` binds item-targeted ops by item
    witness in a payload slot.
    ``_assign_shared_sparse_item_slot_ops`` shares an already-bound slot
    when item sharing is authorized.
    ``_assign_dense_local_target_groups`` binds dense local payload slots
    by source order across logical moments. Those helpers are not a
    Packet 3 replacement owner. The earlier slot-assignment-internal
    refuse stays on its keys. Production refuse inspects the callables
    without invoking them or walking IR.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import payload_normalize as payload_normalize_mod

    assign_unlabeled = (
        payload_normalize_mod._assign_unlabeled_table_item_row_ops
    )
    assign_item_matched = payload_normalize_mod._assign_item_matched_slot_ops
    assign_shared = payload_normalize_mod._assign_shared_sparse_item_slot_ops
    assign_dense = payload_normalize_mod._assign_dense_local_target_groups
    if not callable(assign_unlabeled):
        raise TypeError(
            "payload_normalize._assign_unlabeled_table_item_row_ops "
            "must be callable"
        )
    if not callable(assign_item_matched):
        raise TypeError(
            "payload_normalize._assign_item_matched_slot_ops must be callable"
        )
    if not callable(assign_shared):
        raise TypeError(
            "payload_normalize._assign_shared_sparse_item_slot_ops "
            "must be callable"
        )
    if not callable(assign_dense):
        raise TypeError(
            "payload_normalize._assign_dense_local_target_groups must be callable"
        )
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "payload-normalize item-matched slot helpers are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "payload-normalize item-matched slot helpers are not a serving owner"
        ),
    )
    _refuse_payload_normalize_item_matched_slot_owner_claims(findings)


def refuse_selected_family_payload_normalize_dense_lettered_slot_helpers(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if payload-normalize dense-lettered slot helpers act as an owner.

    ``payload_normalize._assign_dense_local_slot_ops`` binds remaining
    plain ops onto remaining numeric slots that share one positive
    local-numbering offset. That binding is not a grant.
    ``_assign_original_sparse_label_slot_ops`` binds numeric targets to
    an explicit ``original_sparse_subsection_label`` source slot.
    ``_assign_lettered_sparse_slot_ops`` binds a unique remaining
    witnessed slot to a lettered INSERT.
    ``_assign_exact_plain_slot_ops`` binds remaining plain ops onto
    exact remaining numeric labels. Those helpers are not a Packet 3
    replacement owner. The earlier item-matched slot refuse stays on
    its keys. Production refuse inspects the callables without invoking
    them or walking IR.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import payload_normalize as payload_normalize_mod

    assign_dense_local = payload_normalize_mod._assign_dense_local_slot_ops
    assign_original = (
        payload_normalize_mod._assign_original_sparse_label_slot_ops
    )
    assign_lettered = payload_normalize_mod._assign_lettered_sparse_slot_ops
    assign_exact_plain = payload_normalize_mod._assign_exact_plain_slot_ops
    if not callable(assign_dense_local):
        raise TypeError(
            "payload_normalize._assign_dense_local_slot_ops must be callable"
        )
    if not callable(assign_original):
        raise TypeError(
            "payload_normalize._assign_original_sparse_label_slot_ops "
            "must be callable"
        )
    if not callable(assign_lettered):
        raise TypeError(
            "payload_normalize._assign_lettered_sparse_slot_ops must be callable"
        )
    if not callable(assign_exact_plain):
        raise TypeError(
            "payload_normalize._assign_exact_plain_slot_ops must be callable"
        )
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "payload-normalize dense-lettered slot helpers are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "payload-normalize dense-lettered slot helpers are not a serving owner"
        ),
    )
    _refuse_payload_normalize_dense_lettered_slot_owner_claims(findings)


def refuse_selected_family_payload_normalize_numbered_table_fallback_helpers(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if numbered-table fallback slot helpers act as an owner.

    ``payload_normalize._assign_numbered_table_offset_slot_ops`` binds a
    legal moment target shifted by Finlex table-as-subsection markup.
    That binding is not a grant.
    ``_assign_numbered_table_companion_slot_ops`` binds the sole
    non-table slot paired with an explicit numbered-table target.
    ``_assign_fallback_plain_slot_ops`` binds remaining plain ops by
    sequential fallback.
    ``_should_bind_lone_insert_to_trailing_slot`` reports whether a lone
    sparse INSERT should occupy the trailing slot. Those helpers are
    not a Packet 3 replacement owner. The earlier dense-lettered refuse
    stays on its keys. Production refuse inspects the callables without
    invoking them or walking IR.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import payload_normalize as payload_normalize_mod

    assign_offset = (
        payload_normalize_mod._assign_numbered_table_offset_slot_ops
    )
    assign_companion = (
        payload_normalize_mod._assign_numbered_table_companion_slot_ops
    )
    assign_fallback = payload_normalize_mod._assign_fallback_plain_slot_ops
    should_bind_trailing = (
        payload_normalize_mod._should_bind_lone_insert_to_trailing_slot
    )
    if not callable(assign_offset):
        raise TypeError(
            "payload_normalize._assign_numbered_table_offset_slot_ops "
            "must be callable"
        )
    if not callable(assign_companion):
        raise TypeError(
            "payload_normalize._assign_numbered_table_companion_slot_ops "
            "must be callable"
        )
    if not callable(assign_fallback):
        raise TypeError(
            "payload_normalize._assign_fallback_plain_slot_ops must be callable"
        )
    if not callable(should_bind_trailing):
        raise TypeError(
            "payload_normalize._should_bind_lone_insert_to_trailing_slot "
            "must be callable"
        )
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "payload-normalize numbered-table fallback helpers are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "payload-normalize numbered-table fallback helpers are not a serving owner"
        ),
    )
    _refuse_payload_normalize_numbered_table_fallback_owner_claims(findings)


def refuse_selected_family_payload_normalize_intro_insert_slot_helpers(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if payload-normalize intro-insert slot helpers act as an owner.

    ``payload_normalize._plain_target_is_inadmissible_for_positional_fallback``
    reports whether a plain target must not steal a remaining slot by
    positional fallback. That True/False is not a grant.
    ``_assign_item_prefix_slot_ops`` binds item-targeted ops to unused
    slots whose text starts with the item prefix.
    ``_assign_highest_insert_slot_op`` binds the highest remaining
    INSERT onto a trailing payload slot.
    ``_assign_intro_slot_ops`` binds johdantokappale ops onto exact or
    remaining slots. Those helpers are not a Packet 3 replacement
    owner. The earlier numbered-table fallback refuse stays on its
    keys. Production refuse inspects the callables without invoking
    them or walking IR.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import payload_normalize as payload_normalize_mod

    inadmissible = (
        payload_normalize_mod._plain_target_is_inadmissible_for_positional_fallback
    )
    assign_item_prefix = payload_normalize_mod._assign_item_prefix_slot_ops
    assign_highest = payload_normalize_mod._assign_highest_insert_slot_op
    assign_intro = payload_normalize_mod._assign_intro_slot_ops
    if not callable(inadmissible):
        raise TypeError(
            "payload_normalize._plain_target_is_inadmissible_for_positional_fallback "
            "must be callable"
        )
    if not callable(assign_item_prefix):
        raise TypeError(
            "payload_normalize._assign_item_prefix_slot_ops must be callable"
        )
    if not callable(assign_highest):
        raise TypeError(
            "payload_normalize._assign_highest_insert_slot_op must be callable"
        )
    if not callable(assign_intro):
        raise TypeError(
            "payload_normalize._assign_intro_slot_ops must be callable"
        )
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "payload-normalize intro-insert slot helpers are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "payload-normalize intro-insert slot helpers are not a serving owner"
        ),
    )
    _refuse_payload_normalize_intro_insert_slot_owner_claims(findings)


def refuse_selected_family_payload_normalize_remaining_insert_renumber_helpers(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if remaining-insert/renumber helpers act as an owner.

    ``payload_normalize._assign_remaining_insert_slot_ops`` binds leftover
    INSERT ops to leftover payload slots when counts align. That binding
    is not a grant.
    ``_destination_subsection_label_for_renumber`` reads the destination
    subsection label from a RENUMBER operation.
    ``_renumber_consumes_source_payload`` reports whether a renumber
    carries source payload.
    ``_assign_renumber_destination_slot_ops`` binds carried source
    payload slots to explicit subsection renumber destinations. Those
    helpers are not a Packet 3 replacement owner. The earlier
    intro-insert refuse stays on its keys. Production refuse inspects
    the callables without invoking them or walking IR.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import payload_normalize as payload_normalize_mod

    assign_remaining = (
        payload_normalize_mod._assign_remaining_insert_slot_ops
    )
    dest_label = payload_normalize_mod._destination_subsection_label_for_renumber
    consumes_payload = payload_normalize_mod._renumber_consumes_source_payload
    assign_renumber = (
        payload_normalize_mod._assign_renumber_destination_slot_ops
    )
    if not callable(assign_remaining):
        raise TypeError(
            "payload_normalize._assign_remaining_insert_slot_ops must be callable"
        )
    if not callable(dest_label):
        raise TypeError(
            "payload_normalize._destination_subsection_label_for_renumber "
            "must be callable"
        )
    if not callable(consumes_payload):
        raise TypeError(
            "payload_normalize._renumber_consumes_source_payload must be callable"
        )
    if not callable(assign_renumber):
        raise TypeError(
            "payload_normalize._assign_renumber_destination_slot_ops "
            "must be callable"
        )
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "payload-normalize remaining-insert renumber helpers are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "payload-normalize remaining-insert renumber helpers are not a serving owner"
        ),
    )
    _refuse_payload_normalize_remaining_insert_renumber_owner_claims(findings)


def refuse_selected_family_payload_normalize_intro_subparagraph_helpers(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if intro-subparagraph helpers act as an owner.

    ``payload_normalize._normalize_assigned_intro_subparagraphs`` reparents
    lettered siblings under a colon-ending numbered paragraph. That
    rewritten tree is not a grant.
    ``_single_plain_insert_sparse_payload_is_self_contained`` reports
    whether omission expansion would only import carried live slots.
    ``_prepare_sparse_subsection_payload_ir`` prepares sparse subsection
    payload shapes before omission expansion. Those helpers are not a
    Packet 3 replacement owner. The earlier remaining-insert renumber
    refuse stays on its keys. Production refuse inspects the callables
    without invoking them or walking IR.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import payload_normalize as payload_normalize_mod

    normalize_intro = (
        payload_normalize_mod._normalize_assigned_intro_subparagraphs
    )
    self_contained = (
        payload_normalize_mod._single_plain_insert_sparse_payload_is_self_contained
    )
    prepare_sparse = (
        payload_normalize_mod._prepare_sparse_subsection_payload_ir
    )
    if not callable(normalize_intro):
        raise TypeError(
            "payload_normalize._normalize_assigned_intro_subparagraphs "
            "must be callable"
        )
    if not callable(self_contained):
        raise TypeError(
            "payload_normalize._single_plain_insert_sparse_payload_is_self_contained "
            "must be callable"
        )
    if not callable(prepare_sparse):
        raise TypeError(
            "payload_normalize._prepare_sparse_subsection_payload_ir "
            "must be callable"
        )
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "payload-normalize intro-subparagraph helpers are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "payload-normalize intro-subparagraph helpers are not a serving owner"
        ),
    )
    _refuse_payload_normalize_intro_subparagraph_owner_claims(findings)


def refuse_selected_family_payload_normalize_flattened_list_helpers(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if payload-normalize flattened-list helpers act as an owner.

    ``payload_normalize._flattened_list_row_from_text`` parses one
    numbered or lettered flattened-list row from normalized text. That
    row is not a grant.
    ``_flattened_list_rows_from_subsection_ir`` collects those rows
    from a subsection IR.
    ``_collapse_flattened_list_rows`` rebuilds numbered paragraphs and
    lettered subitems from those rows.
    ``_normalize_heading_tagged_subsection_payload`` admits a
    body-bearing section heading as an explicitly targeted subsection.
    Those helpers are not a Packet 3 replacement owner. The earlier
    intro-subparagraph refuse stays on its keys. Production refuse
    inspects the callables without invoking them or walking IR.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import payload_normalize as payload_normalize_mod

    row_from_text = payload_normalize_mod._flattened_list_row_from_text
    rows_from_sub = (
        payload_normalize_mod._flattened_list_rows_from_subsection_ir
    )
    collapse_rows = payload_normalize_mod._collapse_flattened_list_rows
    heading_tagged = (
        payload_normalize_mod._normalize_heading_tagged_subsection_payload
    )
    if not callable(row_from_text):
        raise TypeError(
            "payload_normalize._flattened_list_row_from_text must be callable"
        )
    if not callable(rows_from_sub):
        raise TypeError(
            "payload_normalize._flattened_list_rows_from_subsection_ir "
            "must be callable"
        )
    if not callable(collapse_rows):
        raise TypeError(
            "payload_normalize._collapse_flattened_list_rows must be callable"
        )
    if not callable(heading_tagged):
        raise TypeError(
            "payload_normalize._normalize_heading_tagged_subsection_payload "
            "must be callable"
        )
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "payload-normalize flattened-list helpers are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "payload-normalize flattened-list helpers are not a serving owner"
        ),
    )
    _refuse_payload_normalize_flattened_list_owner_claims(findings)


def refuse_selected_family_payload_normalize_heading_normalization_helpers(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if payload-normalize heading-normalization helpers act as an owner.

    ``payload_normalize._with_payload_normalization_rule`` stamps a
    named rule onto a copied IRNode. That stamp is not a grant.
    ``_normalize_leading_subsection_heading_payload`` promotes an
    orphan first subsection into a heading on a whole-section payload.
    ``_plain_content_only_subsection_text`` reads content-only
    subsection text. ``_looks_like_orphan_section_heading_text``
    classifies short heading-like text. Those helpers are not a Packet
    3 replacement owner. The earlier flattened-list refuse stays on its
    keys, including heading-tagged subsection payload. Production refuse
    inspects the callables without invoking them or walking IR.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import payload_normalize as payload_normalize_mod

    with_rule = payload_normalize_mod._with_payload_normalization_rule
    leading_heading = (
        payload_normalize_mod._normalize_leading_subsection_heading_payload
    )
    plain_content = payload_normalize_mod._plain_content_only_subsection_text
    orphan_heading = (
        payload_normalize_mod._looks_like_orphan_section_heading_text
    )
    if not callable(with_rule):
        raise TypeError(
            "payload_normalize._with_payload_normalization_rule must be callable"
        )
    if not callable(leading_heading):
        raise TypeError(
            "payload_normalize._normalize_leading_subsection_heading_payload "
            "must be callable"
        )
    if not callable(plain_content):
        raise TypeError(
            "payload_normalize._plain_content_only_subsection_text must be callable"
        )
    if not callable(orphan_heading):
        raise TypeError(
            "payload_normalize._looks_like_orphan_section_heading_text "
            "must be callable"
        )
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "payload-normalize heading-normalization helpers are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "payload-normalize heading-normalization helpers are not a serving owner"
        ),
    )
    _refuse_payload_normalize_heading_normalization_owner_claims(findings)


def refuse_selected_family_payload_normalize_heading_adjacent_helpers(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if payload-normalize heading-adjacent helpers act as an owner.

    ``payload_normalize._plain_content_only_subsection_has_inline_markup``
    reports whether a content-only subsection carries source inline tags.
    That True/False is not a grant.
    ``_looks_like_body_subsection_text`` classifies sentence-ending body
    text. Those helpers are not a Packet 3 replacement owner. The earlier
    heading-normalization refuse stays on its keys. Production refuse
    inspects the callables without invoking them or walking IR.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import payload_normalize as payload_normalize_mod

    has_markup = (
        payload_normalize_mod._plain_content_only_subsection_has_inline_markup
    )
    looks_like_body = payload_normalize_mod._looks_like_body_subsection_text
    if not callable(has_markup):
        raise TypeError(
            "payload_normalize._plain_content_only_subsection_has_inline_markup "
            "must be callable"
        )
    if not callable(looks_like_body):
        raise TypeError(
            "payload_normalize._looks_like_body_subsection_text must be callable"
        )
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "payload-normalize heading-adjacent helpers are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "payload-normalize heading-adjacent helpers are not a serving owner"
        ),
    )
    _refuse_payload_normalize_heading_adjacent_owner_claims(findings)


def refuse_selected_family_payload_normalize_flattened_list_collapse_internals(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if flattened-list collapse internals act as an owner.

    ``payload_normalize._flattened_list_row_from_subsection_ir`` returns
    one flattened-list row when a subsection IR yields exactly one row.
    That row is not a grant.
    ``_paragraph_from_flattened_list_row`` builds a numbered paragraph
    node from a row. ``_subparagraph_from_flattened_list_row`` builds a
    lettered subitem node. ``_collapse_flattened_list_rows_after_existing_paragraphs``
    appends remaining flattened rows onto already-built paragraphs.
    Those helpers are not a Packet 3 replacement owner. The earlier
    flattened-list refuse stays on its keys. Production refuse inspects
    the callables without invoking them or walking IR.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import payload_normalize as payload_normalize_mod

    row_from_sub = payload_normalize_mod._flattened_list_row_from_subsection_ir
    paragraph_from_row = payload_normalize_mod._paragraph_from_flattened_list_row
    subparagraph_from_row = (
        payload_normalize_mod._subparagraph_from_flattened_list_row
    )
    collapse_after = (
        payload_normalize_mod._collapse_flattened_list_rows_after_existing_paragraphs
    )
    if not callable(row_from_sub):
        raise TypeError(
            "payload_normalize._flattened_list_row_from_subsection_ir "
            "must be callable"
        )
    if not callable(paragraph_from_row):
        raise TypeError(
            "payload_normalize._paragraph_from_flattened_list_row must be callable"
        )
    if not callable(subparagraph_from_row):
        raise TypeError(
            "payload_normalize._subparagraph_from_flattened_list_row "
            "must be callable"
        )
    if not callable(collapse_after):
        raise TypeError(
            "payload_normalize._collapse_flattened_list_rows_after_existing_paragraphs "
            "must be callable"
        )
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "payload-normalize flattened-list collapse internals are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "payload-normalize flattened-list collapse internals are not a serving owner"
        ),
    )
    _refuse_payload_normalize_flattened_list_collapse_owner_claims(findings)


def refuse_selected_family_payload_normalize_append_tail_helpers(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if payload-normalize append-tail helpers act as an owner.

    ``payload_normalize._append_subparagraph_to_paragraph`` copies a
    paragraph and appends one lettered subitem built from a flattened
    row. That rewritten node is not a grant.
    ``_append_tail_to_single_item_subsection`` folds continuation text
    onto a single-item subsection. Those helpers are not a Packet 3
    replacement owner. The earlier flattened-list collapse refuse stays
    on its keys. Production refuse inspects the callables without
    invoking them or walking IR.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import payload_normalize as payload_normalize_mod

    append_sub = payload_normalize_mod._append_subparagraph_to_paragraph
    append_tail = payload_normalize_mod._append_tail_to_single_item_subsection
    if not callable(append_sub):
        raise TypeError(
            "payload_normalize._append_subparagraph_to_paragraph must be callable"
        )
    if not callable(append_tail):
        raise TypeError(
            "payload_normalize._append_tail_to_single_item_subsection "
            "must be callable"
        )
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "payload-normalize append-tail helpers are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "payload-normalize append-tail helpers are not a serving owner"
        ),
    )
    _refuse_payload_normalize_append_tail_owner_claims(findings)


def refuse_selected_family_payload_normalize_single_item_tail_classifiers(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if single-item tail classifiers act as an owner.

    ``payload_normalize._single_item_tail_paragraph_label`` returns the
    sole numbered paragraph label on a subsection, or empty. That string
    is not a grant.
    ``_single_item_tail_matches_explicit_target`` reports whether a
    single-item tail matches an explicit REPLACE or INSERT target. That
    True/False is not a grant. Those helpers are not a Packet 3
    replacement owner. The earlier append-tail refuse stays on its keys.
    Production refuse inspects the callables without invoking them or
    walking IR.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import payload_normalize as payload_normalize_mod

    paragraph_label = payload_normalize_mod._single_item_tail_paragraph_label
    matches_target = (
        payload_normalize_mod._single_item_tail_matches_explicit_target
    )
    if not callable(paragraph_label):
        raise TypeError(
            "payload_normalize._single_item_tail_paragraph_label must be callable"
        )
    if not callable(matches_target):
        raise TypeError(
            "payload_normalize._single_item_tail_matches_explicit_target "
            "must be callable"
        )
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "payload-normalize single-item tail classifiers are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "payload-normalize single-item tail classifiers are not a serving owner"
        ),
    )
    _refuse_payload_normalize_single_item_tail_owner_claims(findings)


def refuse_selected_family_payload_normalize_intro_list_subsection_classifiers(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if intro-list subsection classifiers act as an owner.

    ``payload_normalize._is_intro_single_item_subsection_ir`` reports
    whether a subsection looks like intro plus one numbered item. That
    True/False is not a grant.
    ``_subsection_numbered_paragraph_labels`` collects numbered
    paragraph labels on a subsection. That tuple is not a grant. Those
    helpers are not a Packet 3 replacement owner. The earlier intro-list
    and single-item-tail refuses stay on their keys. Production refuse
    inspects the callables without invoking them or walking IR.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import payload_normalize as payload_normalize_mod

    is_single_item = payload_normalize_mod._is_intro_single_item_subsection_ir
    numbered_labels = (
        payload_normalize_mod._subsection_numbered_paragraph_labels
    )
    if not callable(is_single_item):
        raise TypeError(
            "payload_normalize._is_intro_single_item_subsection_ir "
            "must be callable"
        )
    if not callable(numbered_labels):
        raise TypeError(
            "payload_normalize._subsection_numbered_paragraph_labels "
            "must be callable"
        )
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "payload-normalize intro-list subsection classifiers are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "payload-normalize intro-list subsection classifiers are not a serving owner"
        ),
    )
    _refuse_payload_normalize_intro_list_subsection_owner_claims(findings)


def refuse_selected_family_payload_normalize_numbered_paragraph_sequence_helpers(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if numbered-paragraph sequence helpers act as an owner.

    ``payload_normalize._has_numbered_paragraph_sequence`` reports
    whether a subsection starts with numbered paragraphs 1 and 2. That
    True/False is not a grant.
    ``_content_only_non_item_subsection_text`` returns unlabeled
    content-only subsection text, excluding list-item starts. That
    string is not a grant. Those helpers are not a Packet 3 replacement
    owner. The earlier intro-list subsection refuse stays on its keys.
    Production refuse inspects the callables without invoking them or
    walking IR.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import payload_normalize as payload_normalize_mod

    has_sequence = payload_normalize_mod._has_numbered_paragraph_sequence
    content_only = (
        payload_normalize_mod._content_only_non_item_subsection_text
    )
    if not callable(has_sequence):
        raise TypeError(
            "payload_normalize._has_numbered_paragraph_sequence must be callable"
        )
    if not callable(content_only):
        raise TypeError(
            "payload_normalize._content_only_non_item_subsection_text "
            "must be callable"
        )
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "payload-normalize numbered-paragraph sequence helpers are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "payload-normalize numbered-paragraph sequence helpers are not a serving owner"
        ),
    )
    _refuse_payload_normalize_numbered_paragraph_sequence_owner_claims(findings)


def refuse_selected_family_payload_normalize_list_item_sentence_split_helpers(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if list-item sentence-split helpers act as an owner.

    ``payload_normalize._split_detached_sentence_from_final_list_item``
    splits a final list-item sentence tail using the shared FI sentence
    substrate. That prefix/tail pair is not a grant.
    ``_last_numbered_paragraph_content_child`` locates the last numbered
    paragraph content child on a subsection. That slot is not a grant.
    Those helpers are not a Packet 3 replacement owner. The earlier
    numbered-paragraph sequence refuse stays on its keys. Production
    refuse inspects the callables without invoking them, walking IR, or
    building a clause index.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import payload_normalize as payload_normalize_mod

    split_sentence = (
        payload_normalize_mod._split_detached_sentence_from_final_list_item
    )
    last_content = (
        payload_normalize_mod._last_numbered_paragraph_content_child
    )
    if not callable(split_sentence):
        raise TypeError(
            "payload_normalize._split_detached_sentence_from_final_list_item "
            "must be callable"
        )
    if not callable(last_content):
        raise TypeError(
            "payload_normalize._last_numbered_paragraph_content_child "
            "must be callable"
        )
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "payload-normalize list-item sentence-split helpers are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "payload-normalize list-item sentence-split helpers are not a serving owner"
        ),
    )
    _refuse_payload_normalize_list_item_sentence_split_owner_claims(findings)


def refuse_selected_family_payload_normalize_subsection_label_shift_helpers(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if payload-normalize subsection-label shift acts as an owner.

    ``payload_normalize._shift_subsection_label`` copies a subsection and
    increments its numeric label when that label is at or after a
    threshold. That rewritten node is not a grant. The earlier list-item
    sentence-split refuse stays on its keys. Production refuse inspects
    the payload_normalize callable without invoking it or walking IR.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import payload_normalize as payload_normalize_mod

    shift_label = payload_normalize_mod._shift_subsection_label
    if not callable(shift_label):
        raise TypeError(
            "payload_normalize._shift_subsection_label must be callable"
        )
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "payload-normalize subsection-label shift helpers are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "payload-normalize subsection-label shift helpers are not a serving owner"
        ),
    )
    _refuse_payload_normalize_subsection_label_shift_owner_claims(findings)


def refuse_selected_family_payload_normalize_intro_list_ir_classifiers(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if payload-normalize intro-list IR classifiers act as an owner.

    ``payload_normalize._is_intro_list_subsection_ir`` reports whether a
    subsection looks like intro plus numbered paragraphs 1 and 2. That
    True/False is not a grant. The earlier intro-list and intro-list
    subsection refuses stay on their keys. Production refuse inspects
    the callable without invoking it or walking IR.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import payload_normalize as payload_normalize_mod

    is_intro_list = payload_normalize_mod._is_intro_list_subsection_ir
    if not callable(is_intro_list):
        raise TypeError(
            "payload_normalize._is_intro_list_subsection_ir must be callable"
        )
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "payload-normalize intro-list IR classifiers are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "payload-normalize intro-list IR classifiers are not a serving owner"
        ),
    )
    _refuse_payload_normalize_intro_list_ir_owner_claims(findings)


def refuse_selected_family_payload_normalize_text_table_row_helpers(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if payload-normalize text-table-row helpers act as an owner.

    ``payload_normalize._looks_like_text_table_row`` classifies short
    heading-plus-amount text as a table row. That True/False is not a
    grant. ``_content_only_subsection_text`` returns unlabeled
    content-only subsection text. That string is not a grant. Those
    helpers are not a Packet 3 replacement owner. The earlier
    carried-subsection refuse stays on its keys, including
    ``_is_text_table_row_subsection``. The earlier heading-normalization
    refuse stays on ``_plain_content_only_subsection_text``. Production
    refuse inspects the callables without invoking them or walking IR.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import payload_normalize as payload_normalize_mod

    looks_like_row = payload_normalize_mod._looks_like_text_table_row
    content_only = payload_normalize_mod._content_only_subsection_text
    if not callable(looks_like_row):
        raise TypeError(
            "payload_normalize._looks_like_text_table_row must be callable"
        )
    if not callable(content_only):
        raise TypeError(
            "payload_normalize._content_only_subsection_text must be callable"
        )
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "payload-normalize text-table-row helpers are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "payload-normalize text-table-row helpers are not a serving owner"
        ),
    )
    _refuse_payload_normalize_text_table_row_owner_claims(findings)


def refuse_selected_family_payload_normalize_content_only_table_row_collectors(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if content-only table-row collectors act as an owner.

    ``payload_normalize._table_rows_from_content_only_subsection``
    collects row texts from a single table under a content-only
    subsection. That tuple is not a grant.
    ``_item_table_row_payload_subsection`` builds a subsection around
    one item-labelled table row. That rewritten node is not a grant.
    Those helpers are not a Packet 3 replacement owner. The earlier
    text-table-row refuse stays on its keys. Production refuse inspects
    the callables without invoking them or walking IR.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import payload_normalize as payload_normalize_mod

    rows_from_content = (
        payload_normalize_mod._table_rows_from_content_only_subsection
    )
    item_row_payload = (
        payload_normalize_mod._item_table_row_payload_subsection
    )
    if not callable(rows_from_content):
        raise TypeError(
            "payload_normalize._table_rows_from_content_only_subsection "
            "must be callable"
        )
    if not callable(item_row_payload):
        raise TypeError(
            "payload_normalize._item_table_row_payload_subsection "
            "must be callable"
        )
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "payload-normalize content-only table-row collectors are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "payload-normalize content-only table-row collectors are not a serving owner"
        ),
    )
    _refuse_payload_normalize_content_only_table_row_owner_claims(findings)


def refuse_selected_family_payload_normalize_sparse_plain_shell_continuation_helpers(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if sparse-plain shell continuation acts as an owner.

    ``payload_normalize._merge_sparse_plain_subsection_shell_continuations``
    rewires already-authorized adjacent slots when a colon-ending shell
    belongs to the prior intro and the following body slot is the plain
    moment payload. That rewired assignment is not a grant. The earlier
    content-only table-row refuse stays on its keys. Production refuse
    inspects the callable without invoking it or walking IR.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import payload_normalize as payload_normalize_mod

    merge_shell = (
        payload_normalize_mod._merge_sparse_plain_subsection_shell_continuations
    )
    if not callable(merge_shell):
        raise TypeError(
            "payload_normalize._merge_sparse_plain_subsection_shell_continuations "
            "must be callable"
        )
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "payload-normalize sparse-plain shell continuation helpers are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "payload-normalize sparse-plain shell continuation helpers are not a serving owner"
        ),
    )
    _refuse_payload_normalize_sparse_plain_shell_continuation_owner_claims(
        findings
    )


def refuse_selected_family_payload_normalize_omission_node_helpers(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if payload-normalize omission-node helpers act as an owner.

    ``payload_normalize._contains_omission_node`` reports whether a node
    or any descendant is an OMISSION. That True/False is not a grant.
    ``_normalize_exact_subsection_terminal_omission`` removes one proved
    editorial terminal omission at the typed owner seam. That
    normalization is not a grant. Those helpers are not a Packet 3
    replacement owner. The earlier sparse-plain shell continuation
    refuse stays on its keys. Production refuse inspects the callables
    without invoking them or walking IR.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import payload_normalize as payload_normalize_mod

    contains_omission = payload_normalize_mod._contains_omission_node
    normalize_terminal = (
        payload_normalize_mod._normalize_exact_subsection_terminal_omission
    )
    if not callable(contains_omission):
        raise TypeError(
            "payload_normalize._contains_omission_node must be callable"
        )
    if not callable(normalize_terminal):
        raise TypeError(
            "payload_normalize._normalize_exact_subsection_terminal_omission "
            "must be callable"
        )
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "payload-normalize omission-node helpers are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "payload-normalize omission-node helpers are not a serving owner"
        ),
    )
    _refuse_payload_normalize_omission_node_owner_claims(findings)


def refuse_selected_family_payload_normalize_completeness_classification_helpers(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if completeness classification acts as an owner.

    ``payload_normalize._classify_payload_completeness`` names a
    PayloadCompletenessWitness from payload IR, assignment, and
    observations. That witness is not a grant. The earlier omission-node
    refuse stays on its keys. Production refuse inspects the callable
    without invoking it or walking IR.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import payload_normalize as payload_normalize_mod

    classify = payload_normalize_mod._classify_payload_completeness
    if not callable(classify):
        raise TypeError(
            "payload_normalize._classify_payload_completeness must be callable"
        )
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "payload-normalize completeness-classification helpers are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "payload-normalize completeness-classification helpers are not a serving owner"
        ),
    )
    _refuse_payload_normalize_completeness_classification_owner_claims(findings)


def refuse_selected_family_payload_normalize_unsupported_payload_helpers(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if unsupported-payload helpers act as an owner.

    ``payload_normalize._unsupported_payload_rejected_ops`` emits FailedOp
    records when completeness classification is unsupported. Those
    rejected ops are not a grant. The earlier completeness-classification
    refuse stays on its keys. Production refuse inspects the callable
    without invoking it or walking IR.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.replay_xml_retained:
        raise ValueError("generic serving surfaces must remain")
    from lawvm.finland import payload_normalize as payload_normalize_mod

    unsupported = payload_normalize_mod._unsupported_payload_rejected_ops
    if not callable(unsupported):
        raise TypeError(
            "payload_normalize._unsupported_payload_rejected_ops must be callable"
        )
    if product is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult, ReplayState

        products: object = None
        if type(product) is ReplayResult:
            products = product.products
        elif type(product) is ReplayProducts:
            products = product
        elif type(product) is ReplayState:
            products = None
        else:
            raise TypeError(
                "product must be ReplayResult, ReplayProducts, "
                "ReplayState, or None"
            )
        if products is not None:
            if type(products) is not ReplayProducts:
                raise TypeError("products must be ReplayProducts")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
                "effect_execution_authorization",
            ):
                if hasattr(products, name) and getattr(products, name) is True:
                    raise ValueError(
                        "payload-normalize unsupported-payload helpers are not a serving owner"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "payload-normalize unsupported-payload helpers are not a serving owner"
        ),
    )
    _refuse_payload_normalize_unsupported_payload_owner_claims(findings)


def refuse_selected_family_retained_route(
    *,
    findings: object,
    parent_id: object,
    amendment_ids: object,
    timelines: object = None,
) -> None:
    """Fail loud if replay_xml or ProvisionTimeline acts as a serving permit.

    Those surfaces remain the unpaid B-history route. Retention is not a
    serving permit and not a Packet 3 replacement owner.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not (
        census.replay_xml_retained and census.provision_timeline_retained
    ):
        raise ValueError("generic serving surfaces must remain")
    if timelines is not None:
        for name in ("authorizes_mutation", "releases_serving"):
            if hasattr(timelines, name) and getattr(timelines, name) is not False:
                raise ValueError(
                    "replay_xml and ProvisionTimeline are not a serving permit"
                )
    _refuse_grant_shaped_findings(
        findings,
        message="replay_xml and ProvisionTimeline are not a serving permit",
    )
    _refuse_retained_route_permit_claims(findings)


def refuse_selected_family_materialize_pit_permit(
    *,
    findings: object,
    parent_id: object,
    amendment_ids: object,
    materialization_spec: object = None,
) -> None:
    """Fail loud if materialize_pit_ex acts as a serving permit.

    ``materialize_pit_ex`` remains the B-history PIT owner. Retention is
    not a serving permit and not a Packet 3 replacement owner.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.materialize_pit_ex_retained:
        raise ValueError("generic serving surfaces must remain")
    if materialization_spec is not None:
        for name in ("authorizes_mutation", "releases_serving"):
            if (
                hasattr(materialization_spec, name)
                and getattr(materialization_spec, name) is not False
            ):
                raise ValueError("materialize_pit_ex is not a serving permit")
    _refuse_grant_shaped_findings(
        findings,
        message="materialize_pit_ex is not a serving permit",
    )
    _refuse_materialize_pit_permit_claims(findings)


def refuse_selected_family_compile_timelines_permit(
    *,
    findings: object,
    parent_id: object,
    amendment_ids: object,
    timelines: object = None,
) -> None:
    """Fail loud if compile_timelines acts as a serving permit.

    ``compile_timelines`` / ``compile_timelines_ex`` remain the B-history
    timeline compilers. Retention is not a serving permit and not a
    Packet 3 replacement owner.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    census = selected_family_predecessor_deletion()
    if not census.provision_timeline_retained:
        raise ValueError("generic serving surfaces must remain")
    if timelines is not None:
        for name in ("authorizes_mutation", "releases_serving"):
            if hasattr(timelines, name) and getattr(timelines, name) is not False:
                raise ValueError("compile_timelines is not a serving permit")
    _refuse_grant_shaped_findings(
        findings,
        message="compile_timelines is not a serving permit",
    )
    _refuse_compile_timelines_permit_claims(findings)


def refuse_selected_family_route_live(
    *,
    findings: object,
    cutover: object = None,
) -> None:
    """Fail loud if a live serving route is treated as a portable permit.

    ``route_live`` records that the opted-in serving apply ran. That
    observation is not a serving permit and does not release serving.
    """

    _refuse_grant_shaped_findings(
        findings,
        message="route_live is not a serving permit",
    )
    _refuse_route_live_permit_claims(findings)
    if cutover is None:
        return
    from lawvm.finland.amendment_member_parity import (
        FinlandSelectedFamilyCutoverAssessment,
    )

    if type(cutover) is not FinlandSelectedFamilyCutoverAssessment:
        raise TypeError("cutover must be FinlandSelectedFamilyCutoverAssessment")
    for name in (
        "route_live_is_serving_permit",
        "route_live_releases_serving",
    ):
        if hasattr(cutover, name) and getattr(cutover, name) is not False:
            raise ValueError("route_live is not a serving permit")


def refuse_selected_family_replay_run_account(
    *,
    account: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if a completed FiReplayRunAccount acts as a serving permit.

    A COMPLETE run account is completed-run evidence. It cannot authorize
    mutation or release serving.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    if account is not None:
        from lawvm.finland.statute import FiReplayRunAccount

        if type(account) is not FiReplayRunAccount:
            raise TypeError("account must be FiReplayRunAccount or None")
        if account.authorizes_mutation is not False:
            raise ValueError(
                "FiReplayRunAccount COMPLETE is not a serving permit"
            )
        if account.replay_authorized is not False:
            raise ValueError(
                "FiReplayRunAccount COMPLETE is not a serving permit"
            )
        for name in ("releases_serving",):
            if hasattr(account, name) and getattr(account, name) is not False:
                raise ValueError(
                    "FiReplayRunAccount COMPLETE is not a serving permit"
                )
    _refuse_grant_shaped_findings(
        findings,
        message="FiReplayRunAccount COMPLETE is not a serving permit",
    )
    _refuse_replay_run_account_permit_claims(findings)


def refuse_selected_family_cnf_replay_dossier(
    *,
    dossier: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if CNFReplayDossier acts as a serving permit or owner.

    The CNF replay dossier is a read-only prerequisite report. It cannot
    authorize mutation, release serving, or replace Packet 3 serving.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    if dossier is not None:
        from lawvm.core.cnf_replay_dossier import CNFReplayDossier

        if type(dossier) is not CNFReplayDossier:
            raise TypeError("dossier must be CNFReplayDossier or None")
        if dossier.authorizes_mutation is not False:
            raise ValueError("CNFReplayDossier is not a serving permit")
        if dossier.replay_authorized is not False:
            raise ValueError("CNFReplayDossier is not a serving permit")
        for name in ("releases_serving",):
            if hasattr(dossier, name) and getattr(dossier, name) is not False:
                raise ValueError("CNFReplayDossier is not a serving permit")
    _refuse_grant_shaped_findings(
        findings,
        message="CNFReplayDossier is not a serving permit",
    )
    _refuse_cnf_replay_dossier_permit_claims(findings)


def refuse_selected_family_source_history_qualification(
    *,
    qualification: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if source-history qualification acts as a serving permit.

    ``FiReplaySourceHistoryQualification`` is a read-only missing-owner
    report. It cannot authorize mutation or release serving.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    if qualification is not None:
        from lawvm.finland.source_history_qualification import (
            FiReplaySourceHistoryQualification,
        )

        if type(qualification) is not FiReplaySourceHistoryQualification:
            raise TypeError(
                "qualification must be FiReplaySourceHistoryQualification "
                "or None"
            )
        if qualification.authorizes_mutation is not False:
            raise ValueError(
                "source-history qualification is not a serving permit"
            )
        if qualification.replay_authorized is not False:
            raise ValueError(
                "source-history qualification is not a serving permit"
            )
        if qualification.grants_execution_permit is not False:
            raise ValueError(
                "source-history qualification is not a serving permit"
            )
        for name in ("releases_serving",):
            if (
                hasattr(qualification, name)
                and getattr(qualification, name) is not False
            ):
                raise ValueError(
                    "source-history qualification is not a serving permit"
                )
    _refuse_grant_shaped_findings(
        findings,
        message="source-history qualification is not a serving permit",
    )
    _refuse_source_history_qualification_permit_claims(findings)


def refuse_selected_family_source_compilation(
    *,
    product: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if source compilation acts as a serving permit or owner.

    ``FiSourceCompilationProduct`` binds per-amendment compile stages.
    That binding is not a serving permit and does not replace Packet 3.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    if product is not None:
        from lawvm.finland.replay_products import FiSourceCompilationProduct

        if type(product) is not FiSourceCompilationProduct:
            raise TypeError(
                "product must be FiSourceCompilationProduct or None"
            )
        if product.authorizes_mutation is not False:
            raise ValueError(
                "FiSourceCompilationProduct is not a serving permit"
            )
        if product.replay_authorized is not False:
            raise ValueError(
                "FiSourceCompilationProduct is not a serving permit"
            )
        if product.grants_execution_permit is not False:
            raise ValueError(
                "FiSourceCompilationProduct is not a serving permit"
            )
        for name in ("releases_serving",):
            if hasattr(product, name) and getattr(product, name) is not False:
                raise ValueError(
                    "FiSourceCompilationProduct is not a serving permit"
                )
    _refuse_grant_shaped_findings(
        findings,
        message="FiSourceCompilationProduct is not a serving permit",
    )
    _refuse_source_compilation_permit_claims(findings)


def refuse_selected_family_cnf_owner_frontier(
    *,
    frontier: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if the CNF owner frontier acts as a serving permit or owner.

    ``CNFReplayOwnerFrontier`` is a read-only owner-join preflight. Missing
    or complete joins cannot authorize mutation or replace Packet 3 serving.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    if frontier is not None:
        from lawvm.core.cnf_owner_frontier import CNFReplayOwnerFrontier

        if type(frontier) is not CNFReplayOwnerFrontier:
            raise TypeError("frontier must be CNFReplayOwnerFrontier or None")
        if frontier.authorizes_mutation is not False:
            raise ValueError("CNFReplayOwnerFrontier is not a serving permit")
        if frontier.replay_authorized is not False:
            raise ValueError("CNFReplayOwnerFrontier is not a serving permit")
        if frontier.grants_execution_permit is not False:
            raise ValueError("CNFReplayOwnerFrontier is not a serving permit")
        if frontier.qualified is not False:
            raise ValueError("CNFReplayOwnerFrontier is not a serving permit")
        for name in ("releases_serving",):
            if hasattr(frontier, name) and getattr(frontier, name) is not False:
                raise ValueError(
                    "CNFReplayOwnerFrontier is not a serving permit"
                )
    _refuse_grant_shaped_findings(
        findings,
        message="CNFReplayOwnerFrontier is not a serving permit",
    )
    _refuse_cnf_owner_frontier_permit_claims(findings)


def refuse_selected_family_source_read_results(
    *,
    source_read_results: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if source-read accounts act as a serving permit or owner.

    ``SourceReadResult`` is a staged acquisition account. The source-read
    waist is evidence only and cannot authorize mutation or replace Packet 3.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    if source_read_results is not None:
        if type(source_read_results) is str or type(source_read_results) is bytes:
            raise TypeError("source_read_results must be a sequence")
        if not isinstance(source_read_results, Iterable):
            raise TypeError("source_read_results must be a sequence")
        from lawvm.core.source_read_result import SourceReadResult

        for result in tuple(source_read_results):
            if type(result) is not SourceReadResult:
                raise TypeError(
                    "source_read_results must contain SourceReadResult values"
                )
            authority = result.account.authority
            if authority.authorization is not None:
                raise ValueError("source-read results are not a serving permit")
            if authority.effect_execution_authorization is not False:
                raise ValueError("source-read results are not a serving permit")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
            ):
                if hasattr(result, name) and getattr(result, name) is not False:
                    raise ValueError(
                        "source-read results are not a serving permit"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message="source-read results are not a serving permit",
    )
    _refuse_source_read_result_permit_claims(findings)


def refuse_selected_family_write_receipts(
    *,
    receipts: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if landed write receipts act as a serving permit.

    ``WriteReceipt`` records a landed write. That evidence is not a
    portable permit and does not replace Packet 3 serving.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    if receipts is not None:
        if type(receipts) is str or type(receipts) is bytes:
            raise TypeError("receipts must be a sequence")
        if not isinstance(receipts, Iterable):
            raise TypeError("receipts must be a sequence")
        from lawvm.core.write_receipt import WriteReceipt

        for receipt in tuple(receipts):
            if type(receipt) is not WriteReceipt:
                raise TypeError("receipts must contain WriteReceipt values")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
            ):
                if hasattr(receipt, name) and getattr(receipt, name) is not False:
                    raise ValueError("write receipts are not a serving permit")
    _refuse_grant_shaped_findings(
        findings,
        message="write receipts are not a serving permit",
    )
    _refuse_write_receipt_permit_claims(findings)


def refuse_selected_family_oracle_selector_info(
    *,
    info: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if oracle selector info acts as a serving permit or owner.

    ``OracleSelectorInfo`` is comparison-surface provenance. Official
    consolidation is fallible and cannot authorize mutation or replace
    Packet 3 serving.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    if info is not None:
        from lawvm.finland.statute import OracleSelectorInfo

        if type(info) is not OracleSelectorInfo:
            raise TypeError("info must be OracleSelectorInfo or None")
        if info.authorizes_mutation is not False:
            raise ValueError("oracle selector info is not a serving permit")
        if info.replay_authorized is not False:
            raise ValueError("oracle selector info is not a serving permit")
        if info.grants_execution_permit is not False:
            raise ValueError("oracle selector info is not a serving permit")
        for name in ("releases_serving",):
            if hasattr(info, name) and getattr(info, name) is not False:
                raise ValueError("oracle selector info is not a serving permit")
    _refuse_grant_shaped_findings(
        findings,
        message="oracle selector info is not a serving permit",
    )
    _refuse_oracle_selector_permit_claims(findings)


def refuse_selected_family_identity_ledger(
    *,
    ledger: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if the identity ledger acts as a serving permit or owner.

    ``IdentityLedger`` is a read-only lineage snapshot over migration
    events. Finland lineage is not a serving permit and does not replace
    Packet 3 serving.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    if ledger is not None:
        from lawvm.core.identity_ledger import IdentityLedger

        if type(ledger) is not IdentityLedger:
            raise TypeError("ledger must be IdentityLedger or None")
        for name in (
            "authorizes_mutation",
            "replay_authorized",
            "releases_serving",
        ):
            if hasattr(ledger, name) and getattr(ledger, name) is not False:
                raise ValueError("identity ledger is not a serving permit")
    _refuse_grant_shaped_findings(
        findings,
        message="identity ledger is not a serving permit",
    )
    _refuse_identity_ledger_permit_claims(findings)


def refuse_selected_family_temporal_events(
    *,
    temporal_events: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if temporal events act as a serving permit or owner.

    Temporal events are timeline/PIT selection evidence. They are not
    executable serving authority and do not replace Packet 3 serving.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    if temporal_events is not None:
        if type(temporal_events) is str or type(temporal_events) is bytes:
            raise TypeError("temporal_events must be a sequence")
        if not isinstance(temporal_events, Iterable):
            raise TypeError("temporal_events must be a sequence")
        from lawvm.core.temporal import TemporalEvent

        for event in tuple(temporal_events):
            if type(event) is not TemporalEvent:
                raise TypeError(
                    "temporal_events must contain TemporalEvent values"
                )
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
            ):
                if hasattr(event, name) and getattr(event, name) is not False:
                    raise ValueError(
                        "temporal events are not a serving permit"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message="temporal events are not a serving permit",
    )
    _refuse_temporal_event_permit_claims(findings)


def refuse_selected_family_amendment_temporal_authority(
    *,
    authority: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if amendment temporal authority acts as a serving permit.

    ``AmendmentTemporalAuthority`` is amendment-level date/rule derivation.
    It is not executable serving authority and does not replace Packet 3.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    if authority is not None:
        from lawvm.finland.process_temporal_authority import (
            AmendmentTemporalAuthority,
        )

        if type(authority) is not AmendmentTemporalAuthority:
            raise TypeError(
                "authority must be AmendmentTemporalAuthority or None"
            )
        for name in (
            "authorizes_mutation",
            "replay_authorized",
            "releases_serving",
        ):
            if hasattr(authority, name) and getattr(authority, name) is not False:
                raise ValueError(
                    "amendment temporal authority is not a serving permit"
                )
    _refuse_grant_shaped_findings(
        findings,
        message="amendment temporal authority is not a serving permit",
    )
    _refuse_amendment_temporal_authority_permit_claims(findings)


def refuse_selected_family_fixed_entry_into_force_authority(
    *,
    authority: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if admitted commencement authority acts as a serving permit.

    ``FixedEntryIntoForceAuthority`` is a parser-owned commencement date.
    It is not executable serving authority and does not replace Packet 3.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    if authority is not None:
        from lawvm.finland.effective_date_authority import (
            FixedEntryIntoForceAuthority,
        )
        from lawvm.finland.process_temporal_authority import (
            AmendmentTemporalAuthority,
        )

        admitted = authority
        if type(authority) is AmendmentTemporalAuthority:
            admitted = authority.fixed_entry_into_force_authority
        if admitted is not None:
            if type(admitted) is not FixedEntryIntoForceAuthority:
                raise TypeError(
                    "authority must be FixedEntryIntoForceAuthority, "
                    "AmendmentTemporalAuthority, or None"
                )
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
            ):
                if (
                    hasattr(admitted, name)
                    and getattr(admitted, name) is not False
                ):
                    raise ValueError(
                        "fixed entry-into-force authority is not a serving permit"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message="fixed entry-into-force authority is not a serving permit",
    )
    _refuse_fixed_entry_into_force_authority_permit_claims(findings)


def refuse_selected_family_cross_source_commencement_trigger(
    *,
    authority: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if a later-instrument trigger acts as a serving permit.

    ``CrossSourceCommencementTrigger`` is a later source that fires one
    pending commencement. It is not executable serving authority and does
    not replace Packet 3 serving.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    if authority is not None:
        from lawvm.finland.effective_date_authority import (
            CrossSourceCommencementTrigger,
        )
        from lawvm.finland.process_temporal_authority import (
            AmendmentTemporalAuthority,
        )

        trigger = authority
        if type(authority) is AmendmentTemporalAuthority:
            trigger = authority.cross_source_commencement_trigger
        if trigger is not None:
            if type(trigger) is not CrossSourceCommencementTrigger:
                raise TypeError(
                    "authority must be CrossSourceCommencementTrigger, "
                    "AmendmentTemporalAuthority, or None"
                )
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
            ):
                if (
                    hasattr(trigger, name)
                    and getattr(trigger, name) is not False
                ):
                    raise ValueError(
                        "cross-source commencement trigger is not a serving permit"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message="cross-source commencement trigger is not a serving permit",
    )
    _refuse_cross_source_commencement_trigger_permit_claims(findings)


def refuse_selected_family_activation_rule(
    *,
    authority: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if an activation rule acts as a serving permit.

    ``ActivationRule`` is a typed date/condition carrier on the process
    temporal-authority stage. It is not executable serving authority and
    does not replace Packet 3 serving.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    if authority is not None:
        from lawvm.core.temporal import ActivationRule
        from lawvm.finland.process_temporal_authority import (
            AmendmentTemporalAuthority,
        )

        rules: list[object] = []
        if type(authority) is AmendmentTemporalAuthority:
            rules.append(authority.primary_activation_rule)
            admitted = authority.fixed_entry_into_force_authority
            if admitted is not None:
                rules.append(admitted.activation_rule)
            trigger = authority.cross_source_commencement_trigger
            if trigger is not None:
                rules.append(trigger.activation_rule)
        elif type(authority) is ActivationRule:
            rules.append(authority)
        else:
            raise TypeError(
                "authority must be ActivationRule, "
                "AmendmentTemporalAuthority, or None"
            )
        for rule in rules:
            if type(rule) is not ActivationRule:
                raise TypeError("activation rule must be ActivationRule")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
            ):
                if hasattr(rule, name) and getattr(rule, name) is not False:
                    raise ValueError(
                        "activation rule is not a serving permit"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message="activation rule is not a serving permit",
    )
    _refuse_activation_rule_permit_claims(findings)


def refuse_selected_family_temporal_postprocessing(
    *,
    context: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if temporal postprocessing acts as a serving permit.

    ``ProcessTemporalPostprocessContext`` rewrites commencement/expiry
    streams after apply. That rewrite is not executable serving authority
    and does not replace Packet 3 serving.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    if context is not None:
        from lawvm.finland.process_temporal_postprocessing import (
            ProcessTemporalPostprocessContext,
        )

        if type(context) is not ProcessTemporalPostprocessContext:
            raise TypeError(
                "context must be ProcessTemporalPostprocessContext or None"
            )
        for name in (
            "authorizes_mutation",
            "replay_authorized",
            "releases_serving",
        ):
            if hasattr(context, name) and getattr(context, name) is not False:
                raise ValueError(
                    "temporal postprocessing is not a serving permit"
                )
    _refuse_grant_shaped_findings(
        findings,
        message="temporal postprocessing is not a serving permit",
    )
    _refuse_temporal_postprocessing_permit_claims(findings)


def refuse_selected_family_effect_lifecycle_override(
    *,
    overrides: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if a lifecycle override acts as a serving permit.

    ``EffectLifecycleOverride`` is a source instruction that changes
    another amendment effect's commencement or expiry. It is not
    executable serving authority and does not replace Packet 3 serving.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    if overrides is not None:
        from lawvm.finland.effect_lifecycle_signals import EffectLifecycleOverride
        from lawvm.finland.process_temporal_postprocessing import (
            ProcessTemporalPostprocessContext,
        )

        notes: object = overrides
        if type(overrides) is ProcessTemporalPostprocessContext:
            notes = overrides.commencement_expiry_override_notes
        if type(notes) is str or type(notes) is bytes:
            raise TypeError("overrides must be a sequence")
        if not isinstance(notes, Iterable):
            raise TypeError("overrides must be a sequence")
        for note in tuple(notes):
            if type(note) is not EffectLifecycleOverride:
                raise TypeError(
                    "overrides must contain EffectLifecycleOverride values"
                )
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
            ):
                if hasattr(note, name) and getattr(note, name) is not False:
                    raise ValueError(
                        "effect lifecycle override is not a serving permit"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message="effect lifecycle override is not a serving permit",
    )
    _refuse_effect_lifecycle_override_permit_claims(findings)


def refuse_selected_family_section_expiry_override(
    *,
    overrides: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if a section expiry override acts as a serving permit.

    ``TemporarySectionExpiryOverride`` is a section-scoped fixed-term
    expiry note. It is not executable serving authority and does not
    replace Packet 3 serving.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    if overrides is not None:
        from lawvm.finland.metadata import TemporarySectionExpiryOverride
        from lawvm.finland.process_temporal_postprocessing import (
            ProcessTemporalPostprocessContext,
        )

        notes: object = overrides
        if type(overrides) is ProcessTemporalPostprocessContext:
            notes = overrides.section_expiry_overrides
        if type(notes) is str or type(notes) is bytes:
            raise TypeError("overrides must be a sequence")
        if not isinstance(notes, Iterable):
            raise TypeError("overrides must be a sequence")
        for note in tuple(notes):
            if type(note) is not TemporarySectionExpiryOverride:
                raise TypeError(
                    "overrides must contain TemporarySectionExpiryOverride "
                    "values"
                )
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
            ):
                if hasattr(note, name) and getattr(note, name) is not False:
                    raise ValueError(
                        "section expiry override is not a serving permit"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message="section expiry override is not a serving permit",
    )
    _refuse_section_expiry_override_permit_claims(findings)


def refuse_selected_family_primary_timeline_ownership(
    *,
    ownership: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if primary timeline ownership acts as a serving permit.

    ``PrimaryTimelineOwnership`` is monotone main-fold ownership that
    blocks later semantic reach-back. It is not executable serving
    authority and does not replace Packet 3 serving.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    if ownership is not None:
        from lawvm.finland.apply_loop_state import PrimaryTimelineOwnership
        from lawvm.finland.process_temporal_postprocessing import (
            ProcessTemporalPostprocessContext,
        )

        notes: object = ownership
        if type(ownership) is ProcessTemporalPostprocessContext:
            notes = ownership.primary_timeline_ownership
        if type(notes) is str or type(notes) is bytes:
            raise TypeError("ownership must be a sequence")
        if not isinstance(notes, Iterable):
            raise TypeError("ownership must be a sequence")
        for note in tuple(notes):
            if type(note) is not PrimaryTimelineOwnership:
                raise TypeError(
                    "ownership must contain PrimaryTimelineOwnership values"
                )
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
            ):
                if hasattr(note, name) and getattr(note, name) is not False:
                    raise ValueError(
                        "primary timeline ownership is not a serving permit"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message="primary timeline ownership is not a serving permit",
    )
    _refuse_primary_timeline_ownership_permit_claims(findings)


def refuse_selected_family_source_anchor(
    *,
    anchor: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if a source anchor acts as a serving permit.

    ``SourceAnchor`` is a byte-level provenance pin into raw source
    bytes. It is not executable serving authority and does not replace
    Packet 3 serving.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    if anchor is not None:
        from lawvm.core.provenance import SourceAnchor
        from lawvm.finland.process_temporal_postprocessing import (
            ProcessTemporalPostprocessContext,
        )

        note: object = anchor
        if type(anchor) is ProcessTemporalPostprocessContext:
            note = anchor.source_anchor
        if note is not None:
            if type(note) is not SourceAnchor:
                raise TypeError("anchor must be SourceAnchor or None")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
            ):
                if hasattr(note, name) and getattr(note, name) is not False:
                    raise ValueError("source anchor is not a serving permit")
    _refuse_grant_shaped_findings(
        findings,
        message="source anchor is not a serving permit",
    )
    _refuse_source_anchor_permit_claims(findings)


def refuse_selected_family_amendment_op_id_account(
    *,
    account: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if an amendment op-id account acts as a serving permit.

    ``AmendmentOpIdPopulationAccount`` is amendment-wide proof that
    timeline operation IDs are usable identities. It is not executable
    serving authority and does not replace Packet 3 serving.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    if account is not None:
        from lawvm.finland.apply_loop_state import AmendmentOpIdPopulationAccount
        from lawvm.finland.process_temporal_postprocessing import (
            ProcessTemporalPostprocessContext,
        )

        note: object = account
        if type(account) is ProcessTemporalPostprocessContext:
            note = account.amendment_op_id_account
        if note is not None:
            if type(note) is not AmendmentOpIdPopulationAccount:
                raise TypeError(
                    "account must be AmendmentOpIdPopulationAccount or None"
                )
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
            ):
                if hasattr(note, name) and getattr(note, name) is not False:
                    raise ValueError(
                        "amendment op-id account is not a serving permit"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message="amendment op-id account is not a serving permit",
    )
    _refuse_amendment_op_id_account_permit_claims(findings)


def refuse_selected_family_excluded_target_state_commencement(
    *,
    authority: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if a target-state exclusion acts as a serving permit.

    ``ExcludedTargetStateCommencement`` is a parser-owned commencement
    that names a target state excluded from an activation. It is not
    executable serving authority and does not replace Packet 3 serving.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    if authority is not None:
        from lawvm.finland.effective_date_authority import (
            ExcludedTargetStateCommencement,
            FixedEntryIntoForceAuthority,
        )
        from lawvm.finland.process_temporal_authority import (
            AmendmentTemporalAuthority,
        )

        notes: object
        if type(authority) is AmendmentTemporalAuthority:
            admitted = authority.fixed_entry_into_force_authority
            if admitted is not None:
                if type(admitted) is not FixedEntryIntoForceAuthority:
                    raise TypeError(
                        "fixed entry-into-force authority must be "
                        "FixedEntryIntoForceAuthority or None"
                    )
                notes = admitted.excluded_target_state_commencements
            else:
                notes = ()
        elif type(authority) is FixedEntryIntoForceAuthority:
            notes = authority.excluded_target_state_commencements
        elif type(authority) is ExcludedTargetStateCommencement:
            notes = (authority,)
        else:
            if type(authority) is str or type(authority) is bytes:
                raise TypeError("authority must be a sequence")
            if not isinstance(authority, Iterable):
                raise TypeError("authority must be a sequence")
            notes = authority
        for note in tuple(notes):
            if type(note) is not ExcludedTargetStateCommencement:
                raise TypeError(
                    "authority must contain ExcludedTargetStateCommencement "
                    "values"
                )
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
            ):
                if hasattr(note, name) and getattr(note, name) is not False:
                    raise ValueError(
                        "excluded target-state commencement is not a serving permit"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message="excluded target-state commencement is not a serving permit",
    )
    _refuse_excluded_target_state_commencement_permit_claims(findings)


def refuse_selected_family_source_bundle_admission(
    *,
    admission: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if source-bundle admission acts as a serving permit.

    ``SourceBundleAdmission`` is source-acquisition footing: whether a
    source bundle is admitted under a policy. It is not executable
    serving authority and does not replace Packet 3 serving.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    if admission is not None:
        from lawvm.core.source_acquisition import SourceBundleAdmission

        if type(admission) is not SourceBundleAdmission:
            raise TypeError("admission must be SourceBundleAdmission or None")
        for name in (
            "authorizes_mutation",
            "replay_authorized",
            "releases_serving",
        ):
            if hasattr(admission, name) and getattr(admission, name) is not False:
                raise ValueError(
                    "source bundle admission is not a serving permit"
                )
        authorization = admission.to_execution_authorization()
        if authorization.effect_execution_authorization is True:
            raise ValueError(
                "source bundle admission is not a serving permit"
            )
    _refuse_grant_shaped_findings(
        findings,
        message="source bundle admission is not a serving permit",
    )
    _refuse_source_bundle_admission_permit_claims(findings)


def refuse_selected_family_cross_act_commencement(
    *,
    carriers: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if a cross-act commencement acts as a serving permit.

    ``CrossActCommencementCandidate`` is a source-qualified claim awaiting
    a canonical-op proof. ``CrossActCommencementDisposition`` is an
    evidence-plane acceptance/rejection receipt. Neither is executable
    serving authority and neither replaces Packet 3 serving.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    if carriers is not None:
        from lawvm.finland.effect_lifecycle_signals import (
            CrossActCommencementCandidate,
            CrossActCommencementDisposition,
            EffectLifecycleOverride,
        )
        from lawvm.finland.process_temporal_postprocessing import (
            ProcessTemporalPostprocessContext,
        )

        notes: object = carriers
        if type(carriers) is ProcessTemporalPostprocessContext:
            notes = carriers.commencement_expiry_override_notes
        elif type(carriers) is CrossActCommencementCandidate:
            notes = (carriers,)
        elif type(carriers) is CrossActCommencementDisposition:
            notes = (carriers,)
        elif type(carriers) is EffectLifecycleOverride:
            notes = (carriers,)
        if type(notes) is str or type(notes) is bytes:
            raise TypeError("carriers must be a sequence")
        if not isinstance(notes, Iterable):
            raise TypeError("carriers must be a sequence")
        for note in tuple(notes):
            inspected: list[object] = []
            if type(note) is EffectLifecycleOverride:
                if note.cross_act_candidate is not None:
                    inspected.append(note.cross_act_candidate)
                if note.cross_act_disposition is not None:
                    inspected.append(note.cross_act_disposition)
            elif type(note) in {
                CrossActCommencementCandidate,
                CrossActCommencementDisposition,
            }:
                inspected.append(note)
            else:
                raise TypeError(
                    "carriers must contain CrossActCommencementCandidate, "
                    "CrossActCommencementDisposition, or "
                    "EffectLifecycleOverride values"
                )
            for carrier in inspected:
                for name in (
                    "authorizes_mutation",
                    "replay_authorized",
                    "releases_serving",
                ):
                    if (
                        hasattr(carrier, name)
                        and getattr(carrier, name) is not False
                    ):
                        raise ValueError(
                            "cross-act commencement is not a serving permit"
                        )
    _refuse_grant_shaped_findings(
        findings,
        message="cross-act commencement is not a serving permit",
    )
    _refuse_cross_act_commencement_permit_claims(findings)


def refuse_selected_family_fold_timeline_authority_residuals(
    *,
    residuals: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if fold-timeline residuals act as a serving permit.

    ``FoldTimelineAuthorityResidual`` records a fold/timeline disagreement
    that lacks execution authority. The residual ledger is not executable
    serving authority and does not replace Packet 3 serving.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    if residuals is not None:
        from lawvm.finland.replay_fold_timeline_audit import (
            FoldTimelineAuthorityAudit,
            FoldTimelineAuthorityResidual,
        )
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult

        notes: object = residuals
        if type(residuals) is ReplayResult:
            notes = residuals.products.fold_timeline_authority_residuals
        elif type(residuals) is ReplayProducts:
            notes = residuals.fold_timeline_authority_residuals
        elif type(residuals) is FoldTimelineAuthorityAudit:
            notes = residuals.residuals
        elif type(residuals) is FoldTimelineAuthorityResidual:
            notes = (residuals,)
        if type(notes) is str or type(notes) is bytes:
            raise TypeError("residuals must be a sequence")
        if not isinstance(notes, Iterable):
            raise TypeError("residuals must be a sequence")
        for note in tuple(notes):
            if type(note) is not FoldTimelineAuthorityResidual:
                raise TypeError(
                    "residuals must contain FoldTimelineAuthorityResidual "
                    "values"
                )
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
            ):
                if hasattr(note, name) and getattr(note, name) is not False:
                    raise ValueError(
                        "fold-timeline authority residuals are not a serving permit"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message="fold-timeline authority residuals are not a serving permit",
    )
    _refuse_fold_timeline_authority_permit_claims(findings)


def refuse_selected_family_serving_write_withheld(
    *,
    findings: object,
    cutover: object = None,
    parent_id: object = None,
    amendment_ids: object = None,
) -> None:
    """Fail loud if a live serving write is treated as a portable permit.

    ``serving_write_withheld=False`` records that this opted-in call
    landed a serving write. That observation is not a serving permit
    and does not release serving.
    """

    if parent_id is not None:
        if type(parent_id) is not str:
            raise TypeError("parent_id must be str")
        from lawvm.finland.statute_id import engine_statute_id

        if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
            return
        if amendment_ids is None:
            return
        if type(amendment_ids) is str or type(amendment_ids) is bytes:
            raise TypeError("amendment_ids must be a sequence")
        from collections.abc import Iterable

        if not isinstance(amendment_ids, Iterable):
            raise TypeError("amendment_ids must be a sequence")
        ids = tuple(amendment_ids)
        if not any(
            type(mid) is str
            and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
            for mid in ids
        ):
            return
    _refuse_grant_shaped_findings(
        findings,
        message="serving_write_withheld=False is not a portable permit",
    )
    _refuse_serving_write_withheld_permit_claims(findings)
    if cutover is None:
        return
    from lawvm.finland.amendment_member_parity import (
        FinlandSelectedFamilyCutoverAssessment,
    )

    if type(cutover) is not FinlandSelectedFamilyCutoverAssessment:
        raise TypeError("cutover must be FinlandSelectedFamilyCutoverAssessment")
    for name in (
        "serving_write_withheld_false_is_serving_permit",
        "serving_write_withheld_false_is_portable_permit",
        "serving_write_not_withheld_releases_serving",
    ):
        if hasattr(cutover, name) and getattr(cutover, name) is not False:
            raise ValueError(
                "serving_write_withheld=False is not a portable permit"
            )


def refuse_selected_family_cutover_completeness(
    *,
    findings: object,
    cutover: object = None,
    parent_id: object = None,
    amendment_ids: object = None,
) -> None:
    """Fail loud if complete cutover checks act as a serving release.

    Same-call cutover completeness records that opted-in predecessor
    reads are deleted and the serving write is live. That observation
    is not a serving release and does not mint a portable permit.
    """

    if parent_id is not None:
        if type(parent_id) is not str:
            raise TypeError("parent_id must be str")
        from lawvm.finland.statute_id import engine_statute_id

        if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
            return
        if amendment_ids is None:
            return
        if type(amendment_ids) is str or type(amendment_ids) is bytes:
            raise TypeError("amendment_ids must be a sequence")
        from collections.abc import Iterable

        if not isinstance(amendment_ids, Iterable):
            raise TypeError("amendment_ids must be a sequence")
        ids = tuple(amendment_ids)
        if not any(
            type(mid) is str
            and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
            for mid in ids
        ):
            return
    _refuse_grant_shaped_findings(
        findings,
        message="cutover completeness is not a serving release",
    )
    _refuse_cutover_completeness_release_claims(findings)
    if cutover is None:
        return
    from lawvm.finland.amendment_member_parity import (
        FinlandSelectedFamilyCutoverAssessment,
    )

    if type(cutover) is not FinlandSelectedFamilyCutoverAssessment:
        raise TypeError("cutover must be FinlandSelectedFamilyCutoverAssessment")
    for name in (
        "cutover_completeness_releases_serving",
        "complete_cutover_is_serving_release",
        "cutover_checks_passed_releases_serving",
        "cutover_completeness_is_serving_permit",
    ):
        if hasattr(cutover, name) and getattr(cutover, name) is not False:
            raise ValueError(
                "cutover completeness is not a serving release"
            )


def refuse_selected_family_source_effects(
    *,
    streams: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if source-effect streams act as a serving permit.

    ``source_effects`` and ``effect_lifecycle_events`` are PhaseResult
    evidence streams. They are not executable serving authority and do
    not replace Packet 3 serving.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    if streams is not None:
        from lawvm.core.effect_lifecycle import (
            EffectLifecycleEvent,
            EffectRef,
        )
        from lawvm.core.phase_result import PhaseResult
        from lawvm.finland.process_runtime import ProcessRuntimeContext
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult

        effects: object
        events: object
        if type(streams) is PhaseResult:
            effects = streams.source_effects
            events = streams.effect_lifecycle_events
        elif type(streams) is ReplayResult:
            effects = streams.products.source_effects
            events = streams.products.effect_lifecycle_events
        elif type(streams) is ReplayProducts:
            effects = streams.source_effects
            events = streams.effect_lifecycle_events
        elif type(streams) is ProcessRuntimeContext:
            effects = streams.source_effects
            events = streams.effect_lifecycle_events
        else:
            raise TypeError(
                "streams must be PhaseResult, ReplayResult, "
                "ReplayProducts, ProcessRuntimeContext, or None"
            )
        if type(effects) is str or type(effects) is bytes:
            raise TypeError("source_effects must be a sequence")
        if not isinstance(effects, Iterable):
            raise TypeError("source_effects must be a sequence")
        if type(events) is str or type(events) is bytes:
            raise TypeError("effect_lifecycle_events must be a sequence")
        if not isinstance(events, Iterable):
            raise TypeError("effect_lifecycle_events must be a sequence")
        for effect in tuple(effects):
            if type(effect) is not EffectRef:
                raise TypeError("source_effects must contain EffectRef values")
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
            ):
                if hasattr(effect, name) and getattr(effect, name) is not False:
                    raise ValueError(
                        "source effects and lifecycle events are not a serving permit"
                    )
        for event in tuple(events):
            if type(event) is not EffectLifecycleEvent:
                raise TypeError(
                    "effect_lifecycle_events must contain EffectLifecycleEvent "
                    "values"
                )
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
            ):
                if hasattr(event, name) and getattr(event, name) is not False:
                    raise ValueError(
                        "source effects and lifecycle events are not a serving permit"
                    )
            if getattr(event, "effect_execution_authorization", False) is True:
                raise ValueError(
                    "source effects and lifecycle events are not a serving permit"
                )
    _refuse_grant_shaped_findings(
        findings,
        message="source effects and lifecycle events are not a serving permit",
    )
    _refuse_source_effect_stream_permit_claims(findings)


def refuse_selected_family_amendment_transaction_rollback(
    *,
    account: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if an amendment rollback account acts as a serving permit.

    ``AmendmentTransactionRollback`` is typed evidence moved out of
    authoritative sinks on amendment rollback. It is not executable
    serving authority and does not replace Packet 3 serving.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    if account is not None:
        from lawvm.finland.apply_loop_state import AmendmentTransactionRollback

        if type(account) is not AmendmentTransactionRollback:
            raise TypeError(
                "account must be AmendmentTransactionRollback or None"
            )
        for name in (
            "authorizes_mutation",
            "replay_authorized",
            "releases_serving",
        ):
            if hasattr(account, name) and getattr(account, name) is not False:
                raise ValueError(
                    "amendment transaction rollback is not a serving permit"
                )
    _refuse_grant_shaped_findings(
        findings,
        message="amendment transaction rollback is not a serving permit",
    )
    _refuse_amendment_transaction_rollback_permit_claims(findings)


def refuse_selected_family_fold_timeline_authority_audit(
    *,
    audit: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if the fold-timeline audit acts as a serving permit.

    ``FoldTimelineAuthorityAudit`` is an observation-only fold/timeline
    disagreement ledger. It is not executable serving authority and does
    not replace Packet 3 serving.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    if audit is not None:
        from lawvm.finland.replay_fold_timeline_audit import (
            FoldTimelineAuthorityAudit,
        )

        if type(audit) is not FoldTimelineAuthorityAudit:
            raise TypeError("audit must be FoldTimelineAuthorityAudit or None")
        for name in (
            "authorizes_mutation",
            "replay_authorized",
            "releases_serving",
        ):
            if hasattr(audit, name) and getattr(audit, name) is not False:
                raise ValueError(
                    "fold-timeline authority audit is not a serving permit"
                )
        for residual in audit.residuals:
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
            ):
                if (
                    hasattr(residual, name)
                    and getattr(residual, name) is not False
                ):
                    raise ValueError(
                        "fold-timeline authority audit is not a serving permit"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message="fold-timeline authority audit is not a serving permit",
    )
    _refuse_fold_timeline_authority_audit_permit_claims(findings)


def refuse_selected_family_statute_graph(
    *,
    graph: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if the statute graph acts as a serving permit.

    ``build_statute_graph_fi`` projects replay-owned timelines into a
    ``StatuteGraph``. That projection is not executable serving authority
    and does not replace Packet 3 serving.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    if graph is not None:
        from lawvm.core.graph import StatuteGraph

        if type(graph) is not StatuteGraph:
            raise TypeError("graph must be StatuteGraph or None")
        for name in (
            "authorizes_mutation",
            "replay_authorized",
            "releases_serving",
        ):
            if hasattr(graph, name) and getattr(graph, name) is not False:
                raise ValueError("statute graph is not a serving permit")
    _refuse_grant_shaped_findings(
        findings,
        message="statute graph is not a serving permit",
    )
    _refuse_statute_graph_permit_claims(findings)


def refuse_selected_family_post_pit_projections(
    *,
    products: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if post-PIT projections act as a serving permit.

    Topology, text, wrapper, tombstone, and editorial witnesses assembled
    after PIT are projection-plane consumers. They are not executable
    serving authority and do not replace Packet 3 serving.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    if products is not None:
        from lawvm.finland.replay_products import ReplayProducts
        from lawvm.finland.statute import ReplayResult

        bundle: object = products
        if type(products) is ReplayResult:
            bundle = products.products
        if type(bundle) is not ReplayProducts:
            raise TypeError(
                "products must be ReplayProducts, ReplayResult, or None"
            )
        carriers: list[object] = []
        for name in (
            "editorial_repeal_notice_substring_witnesses",
            "vts_repeal_placeholder_projection_proofs",
            "dropped_cited_version_snapshots",
            "law_level_text_patch_observations",
            "tombstones",
        ):
            rows = getattr(bundle, name, ())
            if rows is None:
                continue
            if type(rows) is str or type(rows) is bytes:
                raise TypeError(f"{name} must be a sequence")
            if not isinstance(rows, Iterable):
                raise TypeError(f"{name} must be a sequence")
            carriers.extend(tuple(rows))
        population = getattr(bundle, "materialized_timeline_population", None)
        if population is not None:
            carriers.append(population)
        for carrier in carriers:
            for name in (
                "authorizes_mutation",
                "replay_authorized",
                "releases_serving",
            ):
                if hasattr(carrier, name) and getattr(carrier, name) is not False:
                    raise ValueError(
                        "post-PIT projections are not a serving permit"
                    )
    _refuse_grant_shaped_findings(
        findings,
        message="post-PIT projections are not a serving permit",
    )
    _refuse_post_pit_projection_permit_claims(findings)


def refuse_selected_family_unproved_roots(
    *,
    account: object,
    findings: object,
    parent_id: object,
    amendment_ids: object,
) -> None:
    """Fail loud if unproved roots act as serving owners or a permit.

    Branch, transaction, and after-state roots stay unproved for this
    family. Claiming they are proved or treating them as a permit does
    not authorize mutation or replace Packet 3 serving.
    """

    if type(parent_id) is not str:
        raise TypeError("parent_id must be str")
    from lawvm.finland.statute_id import engine_statute_id

    if engine_statute_id(parent_id) != SELECTED_FAMILY_AFFECTED_WORK_ID:
        return
    if amendment_ids is None:
        return
    if type(amendment_ids) is str or type(amendment_ids) is bytes:
        raise TypeError("amendment_ids must be a sequence")
    from collections.abc import Iterable

    if not isinstance(amendment_ids, Iterable):
        raise TypeError("amendment_ids must be a sequence")
    ids = tuple(amendment_ids)
    if not any(
        type(mid) is str
        and engine_statute_id(mid) == SELECTED_FAMILY_AFFECTING_WORK_ID
        for mid in ids
    ):
        return
    _refuse_unproved_account_roots(account)
    _refuse_grant_shaped_findings(
        findings,
        message=(
            "unproved branch, transaction, and after-state roots "
            "are not serving owners"
        ),
    )
    _refuse_unproved_root_claims(findings)
    _refuse_unproved_roots_permit_claims(findings)


def _refuse_unproved_account_roots(account: object) -> None:
    """Fail loud if an account claims unproved roots as first-class owners."""

    if account is None:
        return
    for name in (
        "branch_root_proved",
        "transaction_root_proved",
        "after_state_root_proved",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "unproved branch, transaction, and after-state roots "
                "are not serving owners"
            )
    for name in (
        "provision_timeline_releases_serving",
        "materialize_pit_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "retained ProvisionTimeline and materialize_pit_ex "
                "are not a serving release"
            )
    for name in (
        "generic_phase_result_releases_serving",
        "unrelated_resolved_op_families_release_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "retained generic PhaseResult and unrelated ResolvedOp "
                "families are not a serving release"
            )
    for name in (
        "predecessor_reads_deleted_releases_serving",
        "same_wave_deletion_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "same-wave predecessor-read deletion is not a serving release"
            )
    for name in (
        "atomic_pair_releases_serving",
        "sequential_writes_are_atomic",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "sequential serving writes are not an atomic pair"
            )
    for name in (
        "apply_outcome_consistency_releases_serving",
        "consistent_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "apply-outcome CONSISTENT is not a serving permit"
            )
    for name in (
        "replay_result_releases_serving",
        "replay_products_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "ReplayResult success is not a serving permit"
            )
    for name in (
        "generic_phase_result_is_serving_permit",
        "unrelated_resolved_op_families_are_serving_permit",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "generic PhaseResult and unrelated ResolvedOp families "
                "are not a serving permit"
            )
    for name in (
        "compile_phase_result_is_replacement_owner",
        "compile_phase_result_is_serving_owner",
        "retained_compile_phase_result_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError("compile PhaseResult is not a serving permit")
    for name in (
        "source_adjudication_is_serving_permit",
        "source_adjudication_is_replacement_owner",
        "source_adjudication_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError("source adjudication is not a serving permit")
    for name in (
        "replay_metadata_sink_is_serving_permit",
        "replay_metadata_sink_is_replacement_owner",
        "replay_compile_metadata_is_serving_permit",
        "replay_metadata_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError("replay metadata sink is not a serving permit")
    for name in (
        "effect_relations_are_serving_permit",
        "effect_relations_are_replacement_owner",
        "effect_relations_release_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError("effect relations are not a serving permit")
    for name in (
        "expression_source_pair_is_serving_permit",
        "expression_source_pair_is_replacement_owner",
        "expression_source_pair_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError("expression source pair is not a serving permit")
    for name in (
        "expression_payload_source_ir_is_serving_permit",
        "expression_payload_source_ir_is_replacement_owner",
        "expression_payload_source_ir_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "expression payload source IR is not a serving permit"
            )
    for name in (
        "absence_admission_context_is_serving_permit",
        "absence_admission_context_is_replacement_owner",
        "absence_admission_context_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "absence admission context is not a serving permit"
            )
    for name in (
        "fi_sv_effect_terminal_is_serving_permit",
        "fi_sv_effect_terminal_is_replacement_owner",
        "fi_sv_effect_terminal_coverage_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "FI/SV effect terminals are not a serving permit"
            )
    for name in (
        "materialization_coverage_is_serving_permit",
        "materialization_coverage_is_replacement_owner",
        "materialization_issues_release_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "materialization coverage is not a serving permit"
            )
    for name in (
        "replay_fold_state_is_serving_permit",
        "replay_fold_state_is_replacement_owner",
        "materialized_state_is_serving_permit",
        "materialized_state_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "replay fold and materialized states are not a serving permit"
            )
    for name in (
        "migration_event_stream_is_serving_permit",
        "migration_event_stream_is_replacement_owner",
        "migration_event_stream_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError("migration events are not a serving permit")
    for name in (
        "statute_context_is_serving_permit",
        "statute_context_is_replacement_owner",
        "statute_context_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError("StatuteContext is not a serving permit")
    for name in (
        "work_identity_binding_is_serving_permit",
        "work_identity_binding_is_replacement_owner",
        "work_identity_binding_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "base work identity binding is not a serving permit"
            )
    for name in (
        "replay_result_tree_is_serving_permit",
        "replay_result_tree_is_replacement_owner",
        "original_body_lxml_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "original-body source tree is not a serving permit"
            )
    for name in (
        "serialize_text_is_serving_permit",
        "serialize_text_is_replacement_owner",
        "serialized_pit_text_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError("serialized PIT text is not a serving permit")
    for name in (
        "replay_result_ir_is_serving_permit",
        "replay_result_ir_is_replacement_owner",
        "pit_ir_accessor_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError("ReplayResult.ir is not a serving permit")
    for name in (
        "attachment_supplements_are_serving_permit",
        "attachment_supplements_are_replacement_owner",
        "attachment_pdf_ir_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "attachment supplements are not a serving permit"
            )
    for name in (
        "source_revision_physical_occurrences_are_serving_permit",
        "source_revision_physical_occurrences_are_replacement_owner",
        "physical_occurrence_stream_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "source-revision physical occurrences are not a serving permit"
            )
    for name in (
        "source_normalization_facts_are_serving_permit",
        "source_normalization_facts_are_replacement_owner",
        "base_observations_release_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "source normalization facts are not a serving permit"
            )
    for name in (
        "ingest_metadata_is_serving_permit",
        "ingest_metadata_is_replacement_owner",
        "xml_ingest_observations_release_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError("ingest metadata is not a serving permit")
    for name in (
        "projection_rows_are_serving_permit",
        "projection_rows_are_replacement_owner",
        "source_pathology_rows_release_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError("projection rows are not a serving permit")
    for name in (
        "replay_result_find_section_is_serving_permit",
        "replay_result_find_section_is_replacement_owner",
        "section_lookup_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "ReplayResult.find_section is not a serving permit"
            )
    for name in (
        "indexed_tree_snapshot_is_serving_permit",
        "indexed_tree_snapshot_is_replacement_owner",
        "indexed_snapshot_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError("IndexedTreeSnapshot is not a serving permit")
    for name in (
        "replay_state_index_is_serving_permit",
        "replay_state_index_is_replacement_owner",
        "provision_index_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError("ReplayState indexes are not a serving permit")
    for name in (
        "replay_result_identity_is_serving_permit",
        "replay_result_identity_is_replacement_owner",
        "issue_date_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError("ReplayResult identity is not a serving permit")
    for name in (
        "replay_state_lookups_are_serving_permit",
        "replay_state_lookups_are_replacement_owner",
        "find_resolve_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError("ReplayState lookups are not a serving permit")
    for name in (
        "replay_result_materialization_spec_is_serving_permit",
        "replay_result_materialization_spec_is_replacement_owner",
        "typed_pit_spec_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError("materialization spec is not a serving permit")
    for name in (
        "replay_state_find_section_path_is_serving_permit",
        "replay_state_find_section_path_is_replacement_owner",
        "section_path_lookup_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "ReplayState.find_section_path is not a serving permit"
            )
    for name in (
        "materialized_timeline_population_is_serving_permit",
        "materialized_timeline_population_is_replacement_owner",
        "pit_population_projection_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "materialized timeline population is not a serving permit"
            )
    for name in (
        "replay_state_indexed_lookup_is_serving_permit",
        "replay_state_indexed_find_all_is_replacement_owner",
        "indexed_find_all_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "ReplayState indexed lookups are not a serving permit"
            )
    for name in (
        "replay_result_timelines_is_serving_permit",
        "replay_result_timelines_is_replacement_owner",
        "compiled_provision_timelines_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError("ReplayResult.timelines is not a serving permit")
    for name in (
        "replay_state_duplicate_section_labels_is_serving_permit",
        "replay_state_duplicate_section_labels_is_replacement_owner",
        "duplicate_section_labels_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "ReplayState.duplicate_section_labels is not a serving permit"
            )
    for name in (
        "replay_result_materialization_stage_is_serving_permit",
        "replay_result_materialization_stage_is_replacement_owner",
        "materialization_stage_account_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError("materialization stage is not a serving permit")
    for name in (
        "replay_state_snapshot_rev_is_serving_permit",
        "replay_state_revision_is_replacement_owner",
        "snapshot_rev_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError("ReplayState revision is not a serving permit")
    for name in (
        "replay_result_structural_stage_is_serving_permit",
        "replay_result_structural_stage_is_replacement_owner",
        "replay_result_canonical_op_stage_is_serving_permit",
        "replay_result_canonical_op_stage_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "structural and canonical-op stages are not a serving permit"
            )
    for name in (
        "apply_outcome_consistency_is_serving_permit",
        "apply_outcome_consistency_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "apply-outcome consistency is not a serving owner"
            )
    for name in (
        "strict_assessment_is_serving_permit",
        "strict_assessment_is_replacement_owner",
        "strict_execution_assessment_is_serving_permit",
        "strict_execution_assessment_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError("strict assessment is not a serving owner")
    for name in (
        "replay_result_findings_is_serving_permit",
        "replay_result_findings_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError("ReplayResult.findings is not a serving owner")
    for name in (
        "replay_state_section_path_cache_is_serving_permit",
        "replay_state_resolve_cache_is_serving_permit",
        "replay_result_products_is_serving_permit",
        "replay_result_products_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "lookup caches and ReplayResult.products are not a serving owner"
            )
    for name in (
        "replay_state_ir_is_serving_permit",
        "replay_state_ir_is_replacement_owner",
        "run_component_account_is_serving_permit",
        "run_component_account_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "ReplayState.ir and run component accounts are not a serving owner"
            )
    for name in (
        "replay_run_subject_is_serving_permit",
        "replay_run_subject_is_replacement_owner",
        "component_coverage_certificate_is_serving_permit",
        "component_coverage_certificate_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "run subject and component coverage are not a serving owner"
            )
    for name in (
        "replay_run_status_is_serving_permit",
        "replay_run_status_is_replacement_owner",
        "replay_component_status_is_serving_permit",
        "replay_component_status_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "run and component status are not a serving owner"
            )
    for name in (
        "replay_run_component_is_serving_permit",
        "replay_run_component_is_replacement_owner",
        "authority_surface_is_serving_permit",
        "authority_surface_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "run component identity and AuthoritySurface are not a serving owner"
            )
    for name in (
        "execution_authorization_is_serving_permit",
        "execution_authorization_is_replacement_owner",
        "neutral_authority_is_serving_permit",
        "neutral_authority_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "ExecutionAuthorization and NEUTRAL_AUTHORITY are not a serving owner"
            )
    for name in (
        "authorization_status_is_serving_permit",
        "required_proofs_are_replacement_owner",
        "authority_surface_source_admission_is_serving_permit",
        "authority_surface_source_admission_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "authorization status and source admission are not a serving owner"
            )
    for name in (
        "authorization_rule_id_is_serving_permit",
        "owner_phase_is_replacement_owner",
        "admission_status_is_serving_permit",
        "admission_status_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "authorization rule, owner phase, and admission status "
                "are not a serving owner"
            )
    for name in (
        "strict_disposition_is_serving_permit",
        "quirks_disposition_is_replacement_owner",
        "source_bundle_policy_id_is_serving_permit",
        "source_bundle_policy_id_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "disposition and policy id are not a serving owner"
            )
    for name in (
        "validator_status_is_serving_permit",
        "safe_default_is_replacement_owner",
        "assertion_id_is_serving_permit",
        "source_lane_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "validator status, safe default, and source lane "
                "are not a serving owner"
            )
    for name in (
        "authorization_detail_is_serving_permit",
        "missing_attestation_kinds_is_replacement_owner",
        "blocking_attestation_ids_is_serving_permit",
        "admission_safe_default_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "authorization detail and admission attestations "
                "are not a serving owner"
            )
    for name in (
        "source_bundle_admission_detail_is_serving_permit",
        "source_bundle_admission_detail_is_replacement_owner",
        "stage_result_evidence_is_serving_permit",
        "stage_result_residuals_are_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "admission detail and stage evidence are not a serving owner"
            )
    for name in (
        "stage_result_findings_is_serving_permit",
        "stage_result_findings_is_replacement_owner",
        "stage_result_coverage_is_serving_permit",
        "stage_result_value_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "stage findings, coverage, and value are not a serving owner"
            )
    for name in (
        "has_blocking_residual_is_serving_permit",
        "has_blocking_residual_is_replacement_owner",
        "replay_result_state_is_serving_permit",
        "replay_result_state_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "blocking residual and replay state accessor "
                "are not a serving owner"
            )
    for name in (
        "find_chapter_is_serving_permit",
        "find_part_is_replacement_owner",
        "replay_result_materialized_state_is_serving_permit",
        "replay_result_materialized_state_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "chapter lookup, part lookup, and materialized state "
                "are not a serving owner"
            )
    for name in (
        "replay_result_replay_fold_state_is_serving_permit",
        "replay_result_replay_fold_state_is_replacement_owner",
        "replay_state_with_ir_is_serving_permit",
        "replay_state_with_ir_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "replay fold state accessor and with_ir are not a serving owner"
            )
    for name in (
        "with_replaced_provision_subtree_index_is_serving_permit",
        "with_replaced_provision_subtree_index_is_replacement_owner",
        "replay_state_replaced_subtree_index_is_serving_permit",
        "replay_state_replaced_subtree_index_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "replaced provision subtree index is not a serving owner"
            )
    for name in (
        "apply_runtime_replaced_subtree_index_is_serving_permit",
        "apply_runtime_replaced_subtree_index_is_replacement_owner",
        "apply_runtime_preserved_provision_index_is_serving_permit",
        "apply_runtime_preserved_provision_index_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "apply-runtime subtree index wrappers are not a serving owner"
            )
    for name in (
        "same_norm_label_is_serving_permit",
        "same_norm_label_is_replacement_owner",
        "valid_target_path_hint_is_serving_permit",
        "parent_direct_child_path_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "apply-runtime label and path helpers are not a serving owner"
            )
    for name in (
        "valid_target_group_path_hint_is_serving_permit",
        "valid_target_group_path_hint_is_replacement_owner",
        "replay_products_identity_ledger_is_serving_permit",
        "replay_products_identity_ledger_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "group path hint and products identity ledger "
                "are not a serving owner"
            )
    for name in (
        "prefer_unique_substantive_section_path_is_serving_permit",
        "prefer_unique_substantive_section_path_is_replacement_owner",
        "aggregate_structural_stage_is_serving_permit",
        "aggregate_structural_stage_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "placeholder path preference and structural stage aggregate "
                "are not a serving owner"
            )
    for name in (
        "unique_substantive_section_path_is_serving_permit",
        "unique_substantive_section_path_is_replacement_owner",
        "aggregate_canonical_op_stage_is_serving_permit",
        "aggregate_canonical_op_stage_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "unique substantive section path and canonical-op aggregate "
                "are not a serving owner"
            )
    for name in (
        "snapshot_op_source_is_serving_permit",
        "snapshot_op_id_is_replacement_owner",
        "snapshot_section_los_for_identity_is_serving_permit",
        "snapshot_child_evidence_hash_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "snapshot source, op id, and identity lookup "
                "are not a serving owner"
            )
    for name in (
        "prefer_live_fold_section_snapshot_is_serving_permit",
        "prefer_live_fold_section_snapshot_is_replacement_owner",
        "finland_timeline_safe_ops_is_serving_permit",
        "finland_timeline_safe_ops_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "live-fold section snapshot and timeline-safe ops check "
                "are not a serving owner"
            )
    for name in (
        "snapshot_path_tuple_for_dedup_is_serving_permit",
        "snapshot_path_tuple_for_dedup_is_replacement_owner",
        "fi_label_norm_is_serving_permit",
        "fi_label_norm_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "snapshot path-tuple dedup and label norm are not a serving owner"
            )
    for name in (
        "fi_slot_identity_norm_is_serving_permit",
        "fi_slot_identity_norm_is_replacement_owner",
        "container_child_snapshot_op_id_is_serving_permit",
        "section_child_snapshot_op_id_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "slot identity norm and child snapshot ids are not a serving owner"
            )
    for name in (
        "complete_snapshot_owner_is_serving_permit",
        "sparse_overlay_snapshot_is_replacement_owner",
        "named_snapshot_ownership_is_serving_permit",
        "inherit_parent_snapshot_ownership_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "snapshot ownership classifiers are not a serving owner"
            )
    for name in (
        "stamp_exact_section_snapshot_payload_is_serving_permit",
        "stamp_complete_snapshot_owner_is_replacement_owner",
        "normalize_snapshot_item_label_is_serving_permit",
        "section_snapshot_identity_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "snapshot stamp and identity helpers are not a serving owner"
            )
    for name in (
        "record_unresolved_snapshot_child_candidate_is_serving_permit",
        "add_section_snapshots_to_index_is_replacement_owner",
        "prior_non_temporary_section_snapshot_payload_is_serving_permit",
        "latest_section_snapshot_payload_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "snapshot lookup and index helpers are not a serving owner"
            )
    for name in (
        "committed_exact_whole_section_history_row_is_serving_permit",
        "valid_committed_history_source_is_replacement_owner",
        "committed_exact_subsection_history_row_is_serving_permit",
        "previous_section_snapshot_payload_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "committed-history snapshot recognizers are not a serving owner"
            )
    for name in (
        "expired_temporary_section_merge_base_is_serving_permit",
        "expired_temporary_section_merge_base_rebase_info_is_replacement_owner",
        "expired_temporary_subsection_slot_can_be_consumed_is_serving_permit",
        "append_snapshot_child_origin_unresolved_pathology_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "expired-temporary snapshot merge helpers are not a serving owner"
            )
    for name in (
        "op_source_for_merge_base_is_serving_permit",
        "base_provision_index_for_replay_history_is_replacement_owner",
        "base_target_exists_for_replay_history_is_serving_permit",
        "section_node_from_base_ir_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "merge-base and history helpers are not a serving owner"
            )
    for name in (
        "base_node_cache_for_replay_history_is_serving_permit",
        "subsection_node_from_base_ir_is_replacement_owner",
        "prior_paragraph_labels_for_subsection_paths_is_serving_permit",
        "add_prior_paragraph_label_events_to_index_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "base-IR history helpers are not a serving owner"
            )
    for name in (
        "timeline_target_exists_is_serving_permit",
        "timeline_exact_target_exists_in_history_is_replacement_owner",
        "latest_target_op_for_path_is_serving_permit",
        "record_payload_descendant_paths_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "timeline target helpers are not a serving owner"
            )
    for name in (
        "timeline_payload_target_exists_in_history_is_serving_permit",
        "container_replace_prior_child_paths_is_replacement_owner",
        "group_has_item_scoped_snapshot_mutations_is_serving_permit",
        "group_has_descendant_scoped_snapshot_mutations_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "payload timeline helpers are not a serving owner"
            )
    for name in (
        "normalized_snapshot_text_len_is_serving_permit",
        "payload_has_in_place_merge_child_is_replacement_owner",
        "section_payload_is_missing_descendant_insert_is_serving_permit",
        "payload_has_heading_body_subsection_split_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "snapshot payload surface helpers are not a serving owner"
            )
    for name in (
        "payload_contains_relative_target_is_serving_permit",
        "resolved_destination_path_for_rop_is_replacement_owner",
        "rebased_sparse_subsection_surface_exact_is_serving_permit",
        "emit_section_snapshot_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "payload destination helpers are not a serving owner"
            )
    for name in (
        "has_exact_post_repeal_item_shift_is_serving_permit",
        "exact_post_repeal_item_shift_authority_is_replacement_owner",
        "validate_section_source_descendant_scope_is_serving_permit",
        "legacy_target_section_for_scope_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "target scope helpers are not a serving owner"
            )
    for name in (
        "legacy_target_special_for_scope_is_serving_permit",
        "container_kind_for_name_is_replacement_owner",
        "paragraph_label_prefix_re_is_serving_permit",
        "paragraph_label_prefix_re_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "scope kind helpers are not a serving owner"
            )
    for name in (
        "resolve_parallel_container_path_is_serving_permit",
        "find_insert_parent_path_is_replacement_owner",
        "find_chapter_insert_parent_path_is_serving_permit",
        "build_subsection_override_map_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "insert parent helpers are not a serving owner"
            )
    for name in (
        "build_subsection_slot_assignment_is_serving_permit",
        "build_subsection_slot_assignment_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "subsection slot assignment is not a serving owner"
            )
    for name in (
        "payload_normalize_slot_assignment_is_serving_permit",
        "payload_normalize_override_map_is_replacement_owner",
        "payload_normalize_empty_slot_assignment_is_serving_permit",
        "payload_normalize_assign_slots_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "payload-normalize slot assignment is not a serving owner"
            )
    for name in (
        "collect_subsection_slot_inputs_is_serving_permit",
        "detect_fallback_order_mismatches_is_replacement_owner",
        "attach_terminal_section_omission_is_serving_permit",
        "drop_item_replaces_missing_from_sparse_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "payload-normalize slot inputs are not a serving owner"
            )
    for name in (
        "mixed_sparse_slot_cross_paragraph_bindings_is_serving_permit",
        "split_mixed_sparse_slot_cross_paragraph_payloads_is_replacement_owner",
        "record_duplicate_item_slot_bindings_is_serving_permit",
        "elaborate_sparse_subsection_payload_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "payload-normalize mixed-sparse helpers are not a serving owner"
            )
    for name in (
        "row_anchor_is_serving_permit",
        "paragraph_text_row_anchor_is_replacement_owner",
        "match_live_row_anchor_is_serving_permit",
        "match_amendment_row_anchor_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "payload-normalize row-anchor helpers are not a serving owner"
            )
    for name in (
        "single_subsection_row_table_is_serving_permit",
        "single_subsection_paragraph_row_list_is_replacement_owner",
        "strip_table_header_prefix_is_serving_permit",
        "table_row_cell_texts_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "payload-normalize row-table helpers are not a serving owner"
            )
    for name in (
        "section_province_table_is_serving_permit",
        "province_anchor_from_header_is_replacement_owner",
        "layout_province_table_is_serving_permit",
        "merge_province_table_rows_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "payload-normalize province-table helpers are not a serving owner"
            )
    for name in (
        "replace_section_table_rows_is_serving_permit",
        "rewrite_named_row_province_table_is_replacement_owner",
        "rewrite_named_row_table_replaces_is_serving_permit",
        "rewrite_partial_whole_section_table_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "payload-normalize table-row rewrite helpers are not a serving owner"
            )
    for name in (
        "rewrite_internal_ordered_list_inserts_is_serving_permit",
        "infer_ordered_list_insert_targets_is_replacement_owner",
        "source_targets_internal_ordered_list_is_serving_permit",
        "sparse_internal_list_payload_slots_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "payload-normalize ordered-list rewrite helpers are not a serving owner"
            )
    for name in (
        "rewrite_named_row_table_repeals_is_serving_permit",
        "detect_sparse_subsection_tail_preservation_risk_is_replacement_owner",
        "internal_ordered_list_source_op_id_is_serving_permit",
        "internal_ordered_list_member_op_id_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "payload-normalize named-row repeal helpers are not a serving owner"
            )
    for name in (
        "ordered_list_key_is_serving_permit",
        "ordered_list_key_is_replacement_owner",
        "single_live_subsection_with_list_window_is_serving_permit",
        "single_live_subsection_with_list_window_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "payload-normalize ordered-list key helpers are not a serving owner"
            )
    for name in (
        "elaborate_payload_against_live_is_serving_permit",
        "group_payload_normalization_result_is_replacement_owner",
        "prepare_payload_surface_is_serving_permit",
        "payload_elaboration_projection_from_group_result_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "payload-normalize live elaboration is not a serving owner"
            )
    for name in (
        "collapse_intro_list_subsections_is_serving_permit",
        "align_sparse_omission_subsections_is_replacement_owner",
        "normalize_item_like_target_is_serving_permit",
        "prune_container_payload_sections_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "payload-normalize intro-list helpers are not a serving owner"
            )
    for name in (
        "fold_intro_list_continuation_is_serving_permit",
        "split_fused_restarted_subsection_is_replacement_owner",
        "split_flattened_insert_subsection_tail_is_serving_permit",
        "fold_single_insert_subsection_list_tail_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "payload-normalize intro-fold helpers are not a serving owner"
            )
    for name in (
        "fold_split_target_subsection_intro_list_tail_is_serving_permit",
        "fold_multi_target_subsection_list_wrapups_is_replacement_owner",
        "split_final_list_item_trailing_subsection_is_serving_permit",
        "fold_split_omission_subsection_prefix_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "payload-normalize split-target helpers are not a serving owner"
            )
    for name in (
        "prune_carried_subsections_outside_single_target_is_serving_permit",
        "fold_continuation_row_subsections_is_replacement_owner",
        "fold_text_table_row_subsections_is_serving_permit",
        "is_text_table_row_subsection_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "payload-normalize carried-subsection helpers are not a serving owner"
            )
    for name in (
        "container_payload_section_child_path_is_serving_permit",
        "container_payload_section_child_paths_is_replacement_owner",
        "container_pruning_is_expected_heading_only_is_serving_permit",
        "split_historical_top_level_kohta_payload_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "payload-normalize container-pruning helpers are not a serving owner"
            )
    for name in (
        "container_pruning_is_expected_frontend_split_is_serving_permit",
        "has_historical_top_level_kohta_subsection_ops_is_replacement_owner",
        "rebase_item_targets_to_sparse_slot_labels_is_serving_permit",
        "rebase_numbered_table_offset_targets_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "payload-normalize frontend-split rebase helpers are not a serving owner"
            )
    for name in (
        "rebase_sparse_stale_predecessor_replace_is_serving_permit",
        "rebase_duplicate_target_shifted_replace_is_replacement_owner",
        "rebase_replaced_renumber_sources_is_serving_permit",
        "expand_post_omission_tail_insert_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "payload-normalize sparse-rebase helpers are not a serving owner"
            )
    for name in (
        "split_sparse_omission_single_subsection_is_serving_permit",
        "split_single_target_subsection_carried_live_tail_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "payload-normalize omission-split helpers are not a serving owner"
            )
    for name in (
        "drop_redundant_item_ops_claimed_by_sparse_slot_is_serving_permit",
        "drop_redundant_item_ops_claimed_by_sparse_slot_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "payload-normalize redundant-item helpers are not a serving owner"
            )
    for name in (
        "assign_duplicate_target_slot_ops_is_serving_permit",
        "assign_insert_before_moved_same_target_slot_ops_is_replacement_owner",
        "assign_multi_paragraph_item_slot_ops_is_serving_permit",
        "assign_same_target_item_slot_bundles_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "payload-normalize slot-assignment internals are not a serving owner"
            )
    for name in (
        "assign_unlabeled_table_item_row_ops_is_serving_permit",
        "assign_item_matched_slot_ops_is_replacement_owner",
        "assign_shared_sparse_item_slot_ops_is_serving_permit",
        "assign_dense_local_target_groups_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "payload-normalize item-matched slot helpers are not a serving owner"
            )
    for name in (
        "assign_dense_local_slot_ops_is_serving_permit",
        "assign_original_sparse_label_slot_ops_is_replacement_owner",
        "assign_lettered_sparse_slot_ops_is_serving_permit",
        "assign_exact_plain_slot_ops_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "payload-normalize dense-lettered slot helpers are not a serving owner"
            )
    for name in (
        "assign_numbered_table_offset_slot_ops_is_serving_permit",
        "assign_numbered_table_companion_slot_ops_is_replacement_owner",
        "assign_fallback_plain_slot_ops_is_serving_permit",
        "should_bind_lone_insert_to_trailing_slot_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "payload-normalize numbered-table fallback helpers are not a serving owner"
            )
    for name in (
        "plain_target_is_inadmissible_for_positional_fallback_is_serving_permit",
        "assign_item_prefix_slot_ops_is_replacement_owner",
        "assign_highest_insert_slot_op_is_serving_permit",
        "assign_intro_slot_ops_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "payload-normalize intro-insert slot helpers are not a serving owner"
            )
    for name in (
        "assign_remaining_insert_slot_ops_is_serving_permit",
        "destination_subsection_label_for_renumber_is_replacement_owner",
        "renumber_consumes_source_payload_is_serving_permit",
        "assign_renumber_destination_slot_ops_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "payload-normalize remaining-insert renumber helpers are not a serving owner"
            )
    for name in (
        "normalize_assigned_intro_subparagraphs_is_serving_permit",
        "normalize_assigned_intro_subparagraphs_is_replacement_owner",
        "single_plain_insert_sparse_payload_is_self_contained_is_serving_permit",
        "prepare_sparse_subsection_payload_ir_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "payload-normalize intro-subparagraph helpers are not a serving owner"
            )
    for name in (
        "flattened_list_row_from_text_is_serving_permit",
        "flattened_list_rows_from_subsection_ir_is_replacement_owner",
        "collapse_flattened_list_rows_is_serving_permit",
        "normalize_heading_tagged_subsection_payload_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "payload-normalize flattened-list helpers are not a serving owner"
            )
    for name in (
        "with_payload_normalization_rule_is_serving_permit",
        "normalize_leading_subsection_heading_payload_is_replacement_owner",
        "plain_content_only_subsection_text_is_serving_permit",
        "looks_like_orphan_section_heading_text_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "payload-normalize heading-normalization helpers are not a serving owner"
            )
    for name in (
        "plain_content_only_subsection_has_inline_markup_is_serving_permit",
        "looks_like_body_subsection_text_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "payload-normalize heading-adjacent helpers are not a serving owner"
            )
    for name in (
        "flattened_list_row_from_subsection_ir_is_serving_permit",
        "paragraph_from_flattened_list_row_is_replacement_owner",
        "subparagraph_from_flattened_list_row_is_serving_permit",
        "collapse_flattened_list_rows_after_existing_paragraphs_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "payload-normalize flattened-list collapse internals are not a serving owner"
            )
    for name in (
        "append_subparagraph_to_paragraph_is_serving_permit",
        "append_tail_to_single_item_subsection_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "payload-normalize append-tail helpers are not a serving owner"
            )
    for name in (
        "single_item_tail_paragraph_label_is_serving_permit",
        "single_item_tail_matches_explicit_target_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "payload-normalize single-item tail classifiers are not a serving owner"
            )
    for name in (
        "is_intro_single_item_subsection_ir_is_serving_permit",
        "subsection_numbered_paragraph_labels_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "payload-normalize intro-list subsection classifiers are not a serving owner"
            )
    for name in (
        "has_numbered_paragraph_sequence_is_serving_permit",
        "content_only_non_item_subsection_text_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "payload-normalize numbered-paragraph sequence helpers are not a serving owner"
            )
    for name in (
        "split_detached_sentence_from_final_list_item_is_serving_permit",
        "last_numbered_paragraph_content_child_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "payload-normalize list-item sentence-split helpers are not a serving owner"
            )
    for name in (
        "shift_subsection_label_is_serving_permit",
        "shift_subsection_label_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "payload-normalize subsection-label shift helpers are not a serving owner"
            )
    for name in (
        "is_intro_list_subsection_ir_is_serving_permit",
        "is_intro_list_subsection_ir_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "payload-normalize intro-list IR classifiers are not a serving owner"
            )
    for name in (
        "looks_like_text_table_row_is_serving_permit",
        "content_only_subsection_text_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "payload-normalize text-table-row helpers are not a serving owner"
            )
    for name in (
        "table_rows_from_content_only_subsection_is_serving_permit",
        "item_table_row_payload_subsection_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "payload-normalize content-only table-row collectors are not a serving owner"
            )
    for name in (
        "merge_sparse_plain_subsection_shell_continuations_is_serving_permit",
        "merge_sparse_plain_subsection_shell_continuations_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "payload-normalize sparse-plain shell continuation helpers are not a serving owner"
            )
    for name in (
        "contains_omission_node_is_serving_permit",
        "normalize_exact_subsection_terminal_omission_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "payload-normalize omission-node helpers are not a serving owner"
            )
    for name in (
        "classify_payload_completeness_is_serving_permit",
        "classify_payload_completeness_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "payload-normalize completeness-classification helpers are not a serving owner"
            )
    for name in (
        "unsupported_payload_rejected_ops_is_serving_permit",
        "unsupported_payload_rejected_ops_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "payload-normalize unsupported-payload helpers are not a serving owner"
            )
    for name in (
        "certificate_clean_claim_releases_serving",
        "clean_claim_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "certificate clean-claim is not a serving permit"
            )
    for name in (
        "transition_account_totality_proved",
        "transition_account_totality_releases_serving",
        "complete_transition_account_is_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "complete transition-account totality is not a serving owner"
            )
    for name in (
        "compile_facade_releases_serving",
        "compile_facade_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError("CompileFacade is not a serving permit")
    for name in (
        "stage_result_releases_serving",
        "stage_result_is_replacement_owner",
        "structural_stage_releases_serving",
        "canonical_op_stage_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError("StageResult is not a serving permit")
    for name in (
        "replay_xml_is_serving_permit",
        "provision_timeline_is_serving_permit",
        "replay_xml_is_replacement_owner",
        "provision_timeline_is_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "replay_xml and ProvisionTimeline are not a serving permit"
            )
    for name in (
        "materialize_pit_ex_is_serving_permit",
        "materialize_pit_is_serving_permit",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError("materialize_pit_ex is not a serving permit")
    for name in (
        "compile_timelines_is_serving_permit",
        "compile_timelines_ex_is_serving_permit",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError("compile_timelines is not a serving permit")
    for name in (
        "route_live_is_serving_permit",
        "route_live_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError("route_live is not a serving permit")
    for name in (
        "replay_run_account_is_serving_permit",
        "replay_run_complete_is_serving_permit",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "FiReplayRunAccount COMPLETE is not a serving permit"
            )
    for name in (
        "cnf_replay_dossier_is_serving_permit",
        "cnf_replay_dossier_is_replacement_owner",
        "cnf_replay_dossier_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError("CNFReplayDossier is not a serving permit")
    for name in (
        "source_history_qualification_is_serving_permit",
        "source_history_qualification_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "source-history qualification is not a serving permit"
            )
    for name in (
        "source_compilation_is_serving_permit",
        "source_compilation_is_replacement_owner",
        "source_compilation_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "FiSourceCompilationProduct is not a serving permit"
            )
    for name in (
        "cnf_owner_frontier_is_serving_permit",
        "cnf_owner_frontier_is_replacement_owner",
        "cnf_owner_frontier_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError("CNFReplayOwnerFrontier is not a serving permit")
    for name in (
        "source_read_result_is_serving_permit",
        "source_read_result_is_replacement_owner",
        "source_read_results_release_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError("source-read results are not a serving permit")
    for name in (
        "write_receipts_are_serving_permit",
        "write_receipts_release_serving",
        "landed_receipts_are_serving_permit",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError("write receipts are not a serving permit")
    for name in (
        "oracle_selector_info_is_serving_permit",
        "oracle_selector_info_is_replacement_owner",
        "oracle_comparison_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError("oracle selector info is not a serving permit")
    for name in (
        "identity_ledger_is_serving_permit",
        "identity_ledger_is_replacement_owner",
        "finland_lineage_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError("identity ledger is not a serving permit")
    for name in (
        "temporal_events_are_serving_permit",
        "temporal_events_are_replacement_owner",
        "temporal_authority_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError("temporal events are not a serving permit")
    for name in (
        "amendment_temporal_authority_is_serving_permit",
        "amendment_temporal_authority_is_replacement_owner",
        "process_temporal_authority_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "amendment temporal authority is not a serving permit"
            )
    for name in (
        "fixed_entry_into_force_authority_is_serving_permit",
        "fixed_entry_into_force_authority_is_replacement_owner",
        "admitted_commencement_authority_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "fixed entry-into-force authority is not a serving permit"
            )
    for name in (
        "excluded_target_state_commencement_is_serving_permit",
        "excluded_target_state_commencement_is_replacement_owner",
        "excluded_target_state_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "excluded target-state commencement is not a serving permit"
            )
    for name in (
        "source_bundle_admission_is_serving_permit",
        "source_bundle_admission_is_replacement_owner",
        "source_bundle_admission_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "source bundle admission is not a serving permit"
            )
    for name in (
        "cross_act_commencement_candidate_is_serving_permit",
        "cross_act_commencement_disposition_is_serving_permit",
        "cross_act_commencement_is_replacement_owner",
        "cross_act_commencement_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "cross-act commencement is not a serving permit"
            )
    for name in (
        "fold_timeline_authority_residuals_are_serving_permit",
        "fold_timeline_authority_is_replacement_owner",
        "fold_timeline_authority_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "fold-timeline authority residuals are not a serving permit"
            )
    for name in (
        "serving_write_withheld_false_is_serving_permit",
        "serving_write_withheld_false_is_portable_permit",
        "serving_write_not_withheld_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "serving_write_withheld=False is not a portable permit"
            )
    for name in (
        "cutover_completeness_releases_serving",
        "complete_cutover_is_serving_release",
        "cutover_checks_passed_releases_serving",
        "cutover_completeness_is_serving_permit",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "cutover completeness is not a serving release"
            )
    for name in (
        "source_effects_are_serving_permit",
        "source_effects_release_serving",
        "source_effects_are_replacement_owner",
        "effect_lifecycle_events_are_serving_permit",
        "effect_lifecycle_events_release_serving",
        "effect_lifecycle_events_are_replacement_owner",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "source effects and lifecycle events are not a serving permit"
            )
    for name in (
        "amendment_transaction_rollback_is_serving_permit",
        "amendment_transaction_rollback_is_replacement_owner",
        "amendment_transaction_rollback_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "amendment transaction rollback is not a serving permit"
            )
    for name in (
        "fold_timeline_authority_audit_is_serving_permit",
        "fold_timeline_authority_audit_is_replacement_owner",
        "fold_timeline_authority_audit_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "fold-timeline authority audit is not a serving permit"
            )
    for name in (
        "statute_graph_is_serving_permit",
        "statute_graph_is_replacement_owner",
        "statute_graph_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError("statute graph is not a serving permit")
    for name in (
        "post_pit_projection_is_serving_permit",
        "post_pit_projection_is_replacement_owner",
        "post_pit_projection_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError("post-PIT projections are not a serving permit")
    for name in (
        "unproved_roots_are_serving_permit",
        "unproved_roots_are_replacement_owner",
        "unproved_roots_release_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "unproved branch, transaction, and after-state roots "
                "are not serving owners"
            )
    for name in (
        "cross_source_commencement_trigger_is_serving_permit",
        "cross_source_commencement_trigger_is_replacement_owner",
        "later_instrument_trigger_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "cross-source commencement trigger is not a serving permit"
            )
    for name in (
        "activation_rule_is_serving_permit",
        "activation_rule_is_replacement_owner",
        "activation_rule_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError("activation rule is not a serving permit")
    for name in (
        "temporal_postprocessing_is_serving_permit",
        "temporal_postprocessing_is_replacement_owner",
        "temporal_postprocess_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError("temporal postprocessing is not a serving permit")
    for name in (
        "effect_lifecycle_override_is_serving_permit",
        "effect_lifecycle_override_is_replacement_owner",
        "commencement_expiry_override_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "effect lifecycle override is not a serving permit"
            )
    for name in (
        "section_expiry_override_is_serving_permit",
        "section_expiry_override_is_replacement_owner",
        "temporary_section_expiry_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError("section expiry override is not a serving permit")
    for name in (
        "primary_timeline_ownership_is_serving_permit",
        "primary_timeline_ownership_is_replacement_owner",
        "primary_timeline_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "primary timeline ownership is not a serving permit"
            )
    for name in (
        "source_anchor_is_serving_permit",
        "source_anchor_is_replacement_owner",
        "source_anchor_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError("source anchor is not a serving permit")
    for name in (
        "amendment_op_id_account_is_serving_permit",
        "amendment_op_id_account_is_replacement_owner",
        "amendment_op_id_account_releases_serving",
    ):
        if hasattr(account, name) and getattr(account, name) is not False:
            raise ValueError(
                "amendment op-id account is not a serving permit"
            )


def _serving_write_audits(write_audits: object) -> tuple[object, ...]:
    """Return write audits whose op_id is a selected-family serving id."""

    if write_audits is None:
        return ()
    if type(write_audits) is not list and type(write_audits) is not tuple:
        raise TypeError("write_audits must be a sequence")
    from lawvm.core.observed_write_audit import ObservedWriteAudit

    selected: list[ObservedWriteAudit] = []
    for audit in write_audits:
        if type(audit) is not ObservedWriteAudit:
            continue
        if audit.op_id in SELECTED_FAMILY_SERVING_OP_IDS:
            selected.append(audit)
    return tuple(selected)


def _serving_violation_labels(write_audits: object) -> tuple[str, ...]:
    """Return serving-section labels whose write audit is a violation."""

    from lawvm.core.observed_write_audit import ObservedWriteAudit

    labels: list[str] = []
    for audit in _serving_write_audits(write_audits):
        if type(audit) is not ObservedWriteAudit:
            continue
        if audit.audit_status != "violation":
            continue
        label = _serving_audit_label(audit)
        if label is not None and label not in labels:
            labels.append(label)
    return tuple(labels)


def _serving_audit_label(audit: object) -> str | None:
    from lawvm.core.observed_write_audit import ObservedWriteAudit

    if type(audit) is not ObservedWriteAudit:
        return None
    for serving_id, label in zip(
        SELECTED_FAMILY_SERVING_OP_IDS, SELECTED_FAMILY_LABELS, strict=True
    ):
        if audit.op_id == serving_id:
            return label
    return None


def process_path_has_any_serving_receipt(receipts: object) -> bool:
    """True when any exact serving WriteReceipt is present."""

    return bool(_serving_write_receipts(receipts))


def process_path_has_serving_receipt(receipts: object) -> bool:
    """True when both selected-family serving receipts landed with IDs/paths."""

    selected = _serving_write_receipts(receipts)
    if len(selected) != 2:
        return False
    by_id = {receipt.op_id: receipt for receipt in selected}
    if len(by_id) != 2 or set(by_id) != set(SELECTED_FAMILY_SERVING_OP_IDS):
        return False
    for op_id, label in zip(SELECTED_FAMILY_SERVING_OP_IDS, SELECTED_FAMILY_LABELS, strict=True):
        receipt = by_id[op_id]
        if receipt.action != "replace":
            return False
        bound = receipt.bound_target_path
        landed = receipt.landed_primary_path
        if bound is None or landed is None or bound != landed:
            return False
        if not _is_exact_serving_section_path(landed, label):
            return False
        if not receipt.replaced_paths:
            return False
        if not all(
            type(path) is tuple and path[: len(landed)] == landed
            for path in receipt.replaced_paths
        ):
            return False
    return True


@dataclass(frozen=True, slots=True)
class FinlandSelectedFamilyProcessGateAccount:
    """Process-path deletion/release and serving-activation facts.

    This account observes one opted-in process call against the default
    unpaid route.  It does not authorize mutation or release a permit.
    """

    serving_write_observed: bool
    default_serving_write_absent: bool
    selected_resolved_op_identity_absent: bool
    default_resolved_op_identity_present: bool
    compile_apply_unwritten: bool
    replay_authorized: bool = False
    branch_root_proved: bool = False
    transaction_root_proved: bool = False
    after_state_root_proved: bool = False

    def __post_init__(self) -> None:
        for name in (
            "serving_write_observed",
            "default_serving_write_absent",
            "selected_resolved_op_identity_absent",
            "default_resolved_op_identity_present",
            "compile_apply_unwritten",
            "replay_authorized",
            "branch_root_proved",
            "transaction_root_proved",
            "after_state_root_proved",
        ):
            value = getattr(self, name)
            if type(value) is not bool:
                raise TypeError(f"{name} must be bool")
        if self.replay_authorized:
            raise ValueError(
                "FinlandSelectedFamilyProcessGateAccount.replay_authorized is fixed false"
            )
        if (
            self.branch_root_proved
            or self.transaction_root_proved
            or self.after_state_root_proved
        ):
            raise ValueError(
                "unproved branch, transaction, and after-state roots "
                "are not serving owners"
            )

    @property
    def serving_write_withheld(self) -> bool:
        return not self.serving_write_observed

    @property
    def authorizes_mutation(self) -> bool:
        return False

    @property
    def releases_serving(self) -> bool:
        return False


def observe_selected_family_hidden_reader_absent() -> bool:
    """True when selected-family owner modules do not read ResolvedOp."""

    import inspect

    from lawvm.finland import amendment_member_admission
    from lawvm.finland import amendment_member_apply
    from lawvm.finland import amendment_member_effect
    from lawvm.finland import amendment_member_effect_check
    from lawvm.finland import amendment_member_prestate
    from lawvm.finland import amendment_member_serving

    for module in (
        amendment_member_effect,
        amendment_member_effect_check,
        amendment_member_admission,
        amendment_member_apply,
        amendment_member_prestate,
        amendment_member_serving,
    ):
        source = inspect.getsource(module)
        if (
            "ResolvedOp" in source
            or "from_amendment_op" in source
            or "rop.intent" in source
        ):
            return False
    apply_source = inspect.getsource(
        amendment_member_apply.apply_selected_family_replace
    )
    return "member.action" in apply_source


def refuse_selected_family_serving_release(
    *,
    receipts: object,
    compiled_ops: object,
    opted_in: bool,
    resolved_ops: object = None,
    apply_account: object = None,
    parity: object = None,
    cutover: object = None,
    admission: object = None,
    strict_profile: object = None,
    findings: object = None,
    observations: object = None,
    write_audits: object = None,
    operations: object = None,
) -> None:
    """Fail loud if this process call would release serving or authorize mutation.

    The default unpaid route cannot land serving Replace receipts. An opted-in
    serving write cannot retain predecessor ResolvedOp identity or hidden
    readers. A serving receipt or CLEAR audit is not an admitted-target
    proof. When both members are ADMITTED, both sequential writes must land.
    A strict serving write must carry EVID.REPLAY_AUTHORIZATION_PROOF_REQUIRED
    and is not a portable permit. Compile-time APPLIED is not a serving write;
    failed_before_write, failed_after_write, and idempotent_no_write stay
    apply-fold terminals.
    INCUMBENT_UNAVAILABLE is not incumbent MATCHED. The default unpaid
    route must retain selected-family ResolvedOp identity; deleting it
    is not a serving cutover. ADMITTED is not a portable mutation permit.
    authorizes_mutation=False is not a portable permit: a finding that
    claims a grant still fails. A serving LegalOperation is not a second
    action owner or portable permit. Timeline admission of those
    operations is still B-history publication, not a serving permit.
    The process PhaseResult product is not a serving permit.
    Branch, transaction, and after-state roots remain unproved and
    cannot act as serving owners. Leftover compile/apply envelope
    identity is not a second serving action owner. Account flags cannot
    grant a portable permit. This check does not require a cutover sink.
    """

    if type(opted_in) is not bool:
        raise TypeError("opted_in must be bool")
    if admission is not None:
        from lawvm.finland.amendment_member_admission import (
            FinlandMemberAdmissionAccount,
        )

        if type(admission) is FinlandMemberAdmissionAccount and (
            admission.authorizes_mutation is not False
        ):
            raise ValueError("ADMITTED is not a portable mutation permit")
    _refuse_grant_shaped_findings(findings)
    _refuse_unproved_root_claims(findings)
    _refuse_envelope_grant_findings(findings)
    _refuse_retained_surface_release_claims(findings)
    _refuse_consistency_release_claims(findings)
    _refuse_replay_result_release_claims(findings)
    _refuse_generic_family_permit_claims(findings)
    _refuse_certificate_clean_claim_claims(findings)
    _refuse_transition_account_totality_claims(findings)
    _refuse_compile_facade_claims(findings)
    _refuse_stage_result_claims(findings)
    _refuse_retained_route_permit_claims(findings)
    _refuse_materialize_pit_permit_claims(findings)
    _refuse_compile_timelines_permit_claims(findings)
    _refuse_route_live_permit_claims(findings)
    _refuse_replay_run_account_permit_claims(findings)
    _refuse_cnf_replay_dossier_permit_claims(findings)
    _refuse_source_history_qualification_permit_claims(findings)
    _refuse_source_compilation_permit_claims(findings)
    _refuse_cnf_owner_frontier_permit_claims(findings)
    _refuse_source_read_result_permit_claims(findings)
    _refuse_write_receipt_permit_claims(findings)
    _refuse_oracle_selector_permit_claims(findings)
    _refuse_identity_ledger_permit_claims(findings)
    _refuse_temporal_event_permit_claims(findings)
    _refuse_amendment_temporal_authority_permit_claims(findings)
    _refuse_fixed_entry_into_force_authority_permit_claims(findings)
    _refuse_cross_source_commencement_trigger_permit_claims(findings)
    _refuse_activation_rule_permit_claims(findings)
    _refuse_temporal_postprocessing_permit_claims(findings)
    _refuse_effect_lifecycle_override_permit_claims(findings)
    _refuse_section_expiry_override_permit_claims(findings)
    _refuse_primary_timeline_ownership_permit_claims(findings)
    _refuse_source_anchor_permit_claims(findings)
    _refuse_amendment_op_id_account_permit_claims(findings)
    _refuse_excluded_target_state_commencement_permit_claims(findings)
    _refuse_source_bundle_admission_permit_claims(findings)
    _refuse_cross_act_commencement_permit_claims(findings)
    _refuse_fold_timeline_authority_permit_claims(findings)
    _refuse_serving_write_withheld_permit_claims(findings)
    _refuse_cutover_completeness_release_claims(findings)
    _refuse_source_effect_stream_permit_claims(findings)
    _refuse_amendment_transaction_rollback_permit_claims(findings)
    _refuse_fold_timeline_authority_audit_permit_claims(findings)
    _refuse_statute_graph_permit_claims(findings)
    _refuse_post_pit_projection_permit_claims(findings)
    _refuse_unproved_roots_permit_claims(findings)
    _refuse_compile_phase_result_permit_claims(findings)
    gates = observe_selected_family_same_call_process_gates(
        receipts=receipts,
        compiled_ops=compiled_ops,
        compile_apply_unwritten=True,
        opted_in=opted_in,
        resolved_ops=resolved_ops,
    )
    if (
        gates.releases_serving is not False
        or gates.authorizes_mutation is not False
        or gates.replay_authorized is not False
    ):
        raise ValueError("selected-family serving is not a portable permit")
    serving_audits = _serving_write_audits(write_audits)
    serving_receipts = _serving_write_receipts(receipts)
    serving_receipt_ids = {receipt.op_id for receipt in serving_receipts}
    if not opted_in and process_path_has_any_serving_receipt(receipts):
        raise ValueError(
            "default unpaid process path cannot land serving Replace receipts"
        )
    if not opted_in and serving_audits:
        raise ValueError(
            "CLEAR audit is not an admitted-target proof"
        )
    from lawvm.core.observed_write_audit import ObservedWriteAudit

    for audit in serving_audits:
        if (
            type(audit) is ObservedWriteAudit
            and audit.audit_status in {"clean", "qualified"}
            and audit.op_id not in serving_receipt_ids
        ):
            raise ValueError(
                "CLEAR audit is not an admitted-target proof"
            )
    violation_labels = _serving_violation_labels(write_audits)
    if opted_in and violation_labels:
        terminals = selected_family_serving_apply_fold_terminals(
            observations
        )
        if any(
            terminals.get(label) != "failed_after_write"
            for label in violation_labels
        ):
            raise ValueError(
                "failed_after_write is not a process-fold terminal"
            )
        if cutover is not None:
            from lawvm.finland.amendment_member_parity import (
                FinlandSelectedFamilyCutoverAssessment,
            )

            if (
                type(cutover) is FinlandSelectedFamilyCutoverAssessment
                and cutover.serving_write_withheld is False
            ):
                raise ValueError(
                    "failed_after_write is not a process-fold serving success"
                )
    if (
        not opted_in
        and gates.default_resolved_op_identity_present is not True
    ):
        raise ValueError(
            "default unpaid process path must retain selected-family "
            "ResolvedOp identity"
        )
    if opted_in and process_path_has_any_serving_receipt(receipts):
        if not gates.selected_resolved_op_identity_absent:
            raise ValueError(
                "selected-family serving write cannot retain predecessor "
                "ResolvedOp identity"
            )
        if not observe_selected_family_hidden_reader_absent():
            raise ValueError(
                "selected-family serving write cannot retain hidden "
                "ResolvedOp readers"
            )
        from lawvm.finland.amendment_member_admission import (
            FinlandMemberAdmissionAccount,
            FinlandMemberAdmissionDisposition,
        )

        if type(admission) is not FinlandMemberAdmissionAccount:
            raise ValueError(
                "serving receipt is not an admitted-target proof"
            )
        admitted_labels = {
            row.label
            for row in admission.rows
            if row.disposition is FinlandMemberAdmissionDisposition.ADMITTED
        }
        for audit in serving_audits:
            label = _serving_audit_label(audit)
            if label is None or label not in admitted_labels:
                raise ValueError(
                    "CLEAR audit is not an admitted-target proof"
                )
        for receipt in _serving_write_receipts(receipts):
            path = receipt.landed_primary_path or receipt.bound_target_path
            label = None
            if type(path) is tuple:
                for kind, value in path:
                    if kind == "section" and value in SELECTED_FAMILY_LABELS:
                        label = str(value)
            if label is None or label not in admitted_labels:
                raise ValueError(
                    "serving receipt is not an admitted-target proof"
                )
        if (
            admission.coverage_admitted == 2
            and not process_path_has_serving_receipt(receipts)
        ):
            raise ValueError(
                "selected-family serving writes must both land; "
                "a receipt is not a sequential permit"
            )
        if strict_profile is not None:
            from collections.abc import Mapping

            from lawvm.core.phase_result import Finding
            from lawvm.finland.apply_resolved_op import (
                REPLAY_AUTHORIZATION_PROOF_REQUIRED_FINDING_CODE,
            )

            if findings is None or (
                type(findings) is not list and type(findings) is not tuple
            ):
                raise ValueError(
                    "strict selected-family serving write requires "
                    "EVID.REPLAY_AUTHORIZATION_PROOF_REQUIRED; "
                    "this is not a portable permit"
                )
            kinds: list[str] = []
            for finding in findings:
                if type(finding) is not Finding:
                    raise TypeError("findings must contain Finding values")
                kinds.append(finding.kind)
                detail = finding.detail
                if isinstance(detail, Mapping) and (
                    detail.get("authorizes_mutation") is True
                    or detail.get("releases_serving") is True
                ):
                    raise ValueError(
                        "selected-family serving is not a portable permit"
                    )
            if REPLAY_AUTHORIZATION_PROOF_REQUIRED_FINDING_CODE not in kinds:
                raise ValueError(
                    "strict selected-family serving write requires "
                    "EVID.REPLAY_AUTHORIZATION_PROOF_REQUIRED; "
                    "this is not a portable permit"
                )
    if (
        opted_in
        and not process_path_has_any_serving_receipt(receipts)
    ):
        from lawvm.finland.amendment_member_admission import (
            FinlandMemberAdmissionAccount,
        )

        if (
            type(admission) is FinlandMemberAdmissionAccount
            and admission.coverage_admitted == 2
        ):
            terminals = selected_family_serving_apply_fold_terminals(
                observations
            )
            if set(terminals) != set(SELECTED_FAMILY_LABELS) or any(
                terminal not in {"idempotent_no_write", "failed_before_write"}
                for terminal in terminals.values()
            ):
                raise ValueError(
                    "compile-time APPLIED is not a serving write; "
                    "failed_before_write is not a process-fold terminal"
                )
    refuse_selected_family_serving_operation_grant(
        operations,
        message="serving LegalOperation is not a portable permit",
    )
    if apply_account is not None:
        from lawvm.finland.amendment_member_apply import FinlandMemberApplyAccount

        if type(apply_account) is not FinlandMemberApplyAccount:
            raise TypeError("apply_account must be FinlandMemberApplyAccount")
        if apply_account.authorizes_mutation is not False:
            raise ValueError(
                "selected-family apply account cannot authorize mutation"
            )
        if apply_account.wrote_serving_state is not False:
            raise ValueError("compile-time APPLIED is not a serving write")
    if parity is not None:
        from lawvm.finland.amendment_member_parity import FinlandMemberParityAccount

        if type(parity) is not FinlandMemberParityAccount:
            raise TypeError("parity must be FinlandMemberParityAccount")
        if (
            parity.releases_serving is not False
            or parity.authorizes_mutation is not False
        ):
            raise ValueError(
                "selected-family parity account cannot release serving"
            )
        from lawvm.finland.amendment_member_parity import (
            FinlandMemberParityDisposition,
        )

        if any(
            row.disposition is FinlandMemberParityDisposition.INCUMBENT_UNAVAILABLE
            for row in parity.rows
        ) and parity.coverage_matched != 0:
            raise ValueError(
                "INCUMBENT_UNAVAILABLE is not incumbent MATCHED"
            )
    if cutover is not None:
        from lawvm.finland.amendment_member_parity import (
            FinlandSelectedFamilyCutoverAssessment,
        )

        if type(cutover) is not FinlandSelectedFamilyCutoverAssessment:
            raise TypeError(
                "cutover must be FinlandSelectedFamilyCutoverAssessment"
            )
        if (
            cutover.releases_serving is not False
            or cutover.authorizes_mutation is not False
        ):
            raise ValueError(
                "selected-family cutover cannot release serving"
            )
        if (
            cutover.hidden_reader_absent is True
            and observe_selected_family_hidden_reader_absent() is False
        ):
            raise ValueError(
                "claimed hidden-reader deletion is not a serving release"
            )
        if (
            cutover.parity_matched is True
            and cutover.predecessor_reads_deleted is True
        ):
            raise ValueError(
                "INCUMBENT_UNAVAILABLE is not incumbent MATCHED"
            )
        _refuse_unproved_account_roots(cutover)
    _refuse_unproved_account_roots(admission)
    _refuse_unproved_account_roots(apply_account)
    _refuse_unproved_account_roots(parity)
    refuse_selected_family_route_live(findings=findings, cutover=cutover)
    refuse_selected_family_serving_write_withheld(
        findings=findings, cutover=cutover
    )
    refuse_selected_family_cutover_completeness(
        findings=findings, cutover=cutover
    )
    refuse_selected_family_source_effects(
        streams=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_amendment_transaction_rollback(
        account=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_fold_timeline_authority_audit(
        audit=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_statute_graph(
        graph=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_post_pit_projections(
        products=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_unproved_roots(
        account=cutover,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_compile_phase_result(
        compile_result=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_source_adjudication(
        adjudication=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_replay_metadata_sink(
        sink=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_effect_relations(
        relations=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_expression_source_pair(
        pair=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_expression_payload_source_ir(
        payload_ir=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_absence_admission_context(
        context=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_fi_sv_effect_terminals(
        products=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_materialization_coverage(
        products=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_replay_product_states(
        states=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_migration_events(
        events=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_statute_context(
        context=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_work_identity_binding(
        binding=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_original_body_tree(
        tree=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_serialize_text(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_replay_result_ir(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_attachment_supplements(
        supplements=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_physical_occurrences(
        occurrences=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_source_normalization_facts(
        evidence=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_ingest_metadata(
        metadata=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_projection_rows(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_find_section(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_indexed_snapshot(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_replay_state_indexes(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_replay_result_identity(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_replay_state_lookups(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_materialization_spec(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_find_section_path(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_materialized_timeline_population(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_indexed_lookups(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_replay_result_timelines(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_duplicate_section_labels(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_materialization_stage(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_replay_state_revision(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_structural_canonical_stages(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_apply_outcome_consistency_owner(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_strict_assessment_owner(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_replay_result_findings(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_lookup_caches_and_products(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_replay_state_ir_and_component_accounts(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_run_subject_and_component_coverage(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_run_and_component_status(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_run_component_and_authority_surface(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_execution_authorization_and_neutral(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_authorization_status_and_source_admission(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_authorization_rule_and_admission_status(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_disposition_and_policy_id(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_validator_defaults_and_source_lane(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_detail_and_admission_attestations(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_admission_detail_and_stage_evidence(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_stage_findings_coverage_and_value(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_blocking_residual_and_replay_state(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_chapter_part_and_materialized_state(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_replay_fold_state_accessor(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_replaced_provision_subtree_index(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_apply_runtime_subtree_index(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_apply_runtime_label_and_path_helpers(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_group_path_hint_and_identity_ledger(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_placeholder_path_and_structural_aggregate(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_unique_section_path_and_canonical_aggregate(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_snapshot_source_and_identity(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_live_fold_snapshot_and_timeline_safe_ops(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_snapshot_path_tuple_and_label_norm(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_slot_identity_norm_and_child_snapshot_ids(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_snapshot_ownership_classifiers(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_snapshot_stamp_and_identity(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_snapshot_lookup_and_index(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_committed_history_snapshot_recognizers(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_expired_temporary_snapshot_merge(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_merge_base_and_history(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_base_ir_history(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_timeline_target_helpers(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_timeline_helpers(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_snapshot_payload_surface(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_destination_helpers(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_target_scope_helpers(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_scope_kind_helpers(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_insert_parent_helpers(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_subsection_slot_assignment(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_slot_assignment(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_slot_inputs(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_mixed_sparse(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_row_anchors(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_row_tables(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_province_tables(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_table_row_rewrites(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_ordered_list_rewrites(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_named_row_repeals(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_ordered_list_keys(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_live_elaboration(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_intro_list_helpers(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_intro_fold_helpers(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_split_target_helpers(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_carried_subsection_helpers(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_container_pruning_helpers(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_frontend_split_rebase_helpers(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_sparse_rebase_helpers(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_omission_split_helpers(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_redundant_item_helpers(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_slot_assign_internals(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_item_matched_slot_helpers(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_dense_lettered_slot_helpers(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_numbered_table_fallback_helpers(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_intro_insert_slot_helpers(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_remaining_insert_renumber_helpers(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_intro_subparagraph_helpers(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_flattened_list_helpers(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_heading_normalization_helpers(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_heading_adjacent_helpers(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_flattened_list_collapse_internals(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_append_tail_helpers(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_single_item_tail_classifiers(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_intro_list_subsection_classifiers(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_numbered_paragraph_sequence_helpers(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_list_item_sentence_split_helpers(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_subsection_label_shift_helpers(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_intro_list_ir_classifiers(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_text_table_row_helpers(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_content_only_table_row_collectors(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_sparse_plain_shell_continuation_helpers(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_omission_node_helpers(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_completeness_classification_helpers(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_unsupported_payload_helpers(
        product=None,
        findings=findings,
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )


def refuse_selected_family_serving_operation_grant(
    operations: object,
    *,
    message: str,
) -> None:
    """Fail loud if a serving LegalOperation carries a grant flag.

    ``executable=True`` with ``effect_execution_authorization=False`` is
    the existing neutral apply-path shape and is not a grant.
    ``operations is None`` means this call has no ledger to inspect.
    """

    if operations is None:
        return
    if type(message) is not str or not message:
        raise TypeError("message must be a nonempty str")
    from collections.abc import Iterable

    from lawvm.core.ir import LegalOperation

    if type(operations) is str or type(operations) is bytes:
        raise TypeError("operations must be a sequence")
    if not isinstance(operations, Iterable):
        raise TypeError("operations must be a sequence")
    operation_items = tuple(operations)
    for operation in operation_items:
        if type(operation) is not LegalOperation:
            continue
        if operation.op_id not in SELECTED_FAMILY_SERVING_OP_IDS:
            continue
        authorization = operation.execution_authorization
        if authorization is None:
            continue
        if authorization.effect_execution_authorization is True:
            raise ValueError(message)


def refuse_selected_family_timeline_admission(operations: object) -> None:
    """Fail loud if timeline admission minted a serving grant.

    Final timeline identity admission publishes serving LegalOperations
    as B-history candidates. Acceptance is not a portable permit and
    does not release serving.
    """

    refuse_selected_family_serving_operation_grant(
        operations,
        message="timeline admission is not a serving permit",
    )


def refuse_selected_family_process_phase_result(result: object) -> None:
    """Fail loud if the process PhaseResult claims a serving grant.

    Generic ``PhaseResult[ReplayState]`` is the process product. A
    successful return, a clean finding ledger, and temporal/migration
    side channels do not release serving or authorize mutation.
    """

    from lawvm.core.phase_result import PhaseResult

    if type(result) is not PhaseResult:
        raise TypeError("process result must be PhaseResult")
    _refuse_grant_shaped_findings(
        result.findings(),
        message="process PhaseResult is not a serving permit",
    )
    _refuse_unproved_root_claims(
        result.findings(),
        message=(
            "unproved branch, transaction, and after-state roots "
            "are not serving owners"
        ),
    )
    _refuse_retained_surface_release_claims(result.findings())
    _refuse_consistency_release_claims(result.findings())
    _refuse_replay_result_release_claims(result.findings())
    _refuse_generic_family_permit_claims(result.findings())
    _refuse_certificate_clean_claim_claims(result.findings())
    _refuse_transition_account_totality_claims(result.findings())
    _refuse_compile_facade_claims(result.findings())
    _refuse_stage_result_claims(result.findings())
    _refuse_retained_route_permit_claims(result.findings())
    _refuse_materialize_pit_permit_claims(result.findings())
    _refuse_compile_timelines_permit_claims(result.findings())
    _refuse_route_live_permit_claims(result.findings())
    _refuse_replay_run_account_permit_claims(result.findings())
    _refuse_cnf_replay_dossier_permit_claims(result.findings())
    _refuse_source_history_qualification_permit_claims(result.findings())
    _refuse_source_compilation_permit_claims(result.findings())
    _refuse_cnf_owner_frontier_permit_claims(result.findings())
    _refuse_source_read_result_permit_claims(result.findings())
    _refuse_write_receipt_permit_claims(result.findings())
    _refuse_oracle_selector_permit_claims(result.findings())
    _refuse_identity_ledger_permit_claims(result.findings())
    _refuse_temporal_event_permit_claims(result.findings())
    _refuse_amendment_temporal_authority_permit_claims(result.findings())
    _refuse_fixed_entry_into_force_authority_permit_claims(result.findings())
    _refuse_cross_source_commencement_trigger_permit_claims(result.findings())
    _refuse_activation_rule_permit_claims(result.findings())
    _refuse_temporal_postprocessing_permit_claims(result.findings())
    _refuse_effect_lifecycle_override_permit_claims(result.findings())
    _refuse_section_expiry_override_permit_claims(result.findings())
    _refuse_primary_timeline_ownership_permit_claims(result.findings())
    _refuse_source_anchor_permit_claims(result.findings())
    _refuse_amendment_op_id_account_permit_claims(result.findings())
    _refuse_excluded_target_state_commencement_permit_claims(result.findings())
    _refuse_source_bundle_admission_permit_claims(result.findings())
    _refuse_cross_act_commencement_permit_claims(result.findings())
    _refuse_fold_timeline_authority_permit_claims(result.findings())
    _refuse_serving_write_withheld_permit_claims(result.findings())
    _refuse_cutover_completeness_release_claims(result.findings())
    refuse_selected_family_source_effects(
        streams=result,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_amendment_transaction_rollback(
        account=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_fold_timeline_authority_audit(
        audit=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_statute_graph(
        graph=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_post_pit_projections(
        products=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_unproved_roots(
        account=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_compile_phase_result(
        compile_result=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_source_adjudication(
        adjudication=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_replay_metadata_sink(
        sink=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_effect_relations(
        relations=result,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_expression_source_pair(
        pair=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_expression_payload_source_ir(
        payload_ir=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_absence_admission_context(
        context=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_fi_sv_effect_terminals(
        products=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_materialization_coverage(
        products=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_replay_product_states(
        states=result,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_migration_events(
        events=result,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_statute_context(
        context=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_work_identity_binding(
        binding=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_original_body_tree(
        tree=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_serialize_text(
        product=result,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_replay_result_ir(
        product=result,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_attachment_supplements(
        supplements=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_physical_occurrences(
        occurrences=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_source_normalization_facts(
        evidence=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_ingest_metadata(
        metadata=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_projection_rows(
        product=result,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_find_section(
        product=result,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_indexed_snapshot(
        product=result,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_replay_state_indexes(
        product=result,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_replay_result_identity(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_replay_state_lookups(
        product=result,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_materialization_spec(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_find_section_path(
        product=result,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_materialized_timeline_population(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_indexed_lookups(
        product=result,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_replay_result_timelines(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_duplicate_section_labels(
        product=result,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_materialization_stage(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_replay_state_revision(
        product=result,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_structural_canonical_stages(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_apply_outcome_consistency_owner(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_strict_assessment_owner(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_replay_result_findings(
        product=result,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_lookup_caches_and_products(
        product=result,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_replay_state_ir_and_component_accounts(
        product=result,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_run_subject_and_component_coverage(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_run_and_component_status(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_run_component_and_authority_surface(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_execution_authorization_and_neutral(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_authorization_status_and_source_admission(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_authorization_rule_and_admission_status(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_disposition_and_policy_id(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_validator_defaults_and_source_lane(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_detail_and_admission_attestations(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_admission_detail_and_stage_evidence(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_stage_findings_coverage_and_value(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_blocking_residual_and_replay_state(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_chapter_part_and_materialized_state(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_replay_fold_state_accessor(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_replaced_provision_subtree_index(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_apply_runtime_subtree_index(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_apply_runtime_label_and_path_helpers(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_group_path_hint_and_identity_ledger(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_placeholder_path_and_structural_aggregate(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_unique_section_path_and_canonical_aggregate(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_snapshot_source_and_identity(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_live_fold_snapshot_and_timeline_safe_ops(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_snapshot_path_tuple_and_label_norm(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_slot_identity_norm_and_child_snapshot_ids(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_snapshot_ownership_classifiers(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_snapshot_stamp_and_identity(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_snapshot_lookup_and_index(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_committed_history_snapshot_recognizers(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_expired_temporary_snapshot_merge(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_merge_base_and_history(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_base_ir_history(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_timeline_target_helpers(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_timeline_helpers(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_snapshot_payload_surface(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_destination_helpers(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_target_scope_helpers(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_scope_kind_helpers(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_insert_parent_helpers(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_subsection_slot_assignment(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_slot_assignment(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_slot_inputs(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_mixed_sparse(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_row_anchors(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_row_tables(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_province_tables(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_table_row_rewrites(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_ordered_list_rewrites(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_named_row_repeals(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_ordered_list_keys(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_live_elaboration(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_intro_list_helpers(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_intro_fold_helpers(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_split_target_helpers(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_carried_subsection_helpers(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_container_pruning_helpers(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_frontend_split_rebase_helpers(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_sparse_rebase_helpers(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_omission_split_helpers(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_redundant_item_helpers(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_slot_assign_internals(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_item_matched_slot_helpers(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_dense_lettered_slot_helpers(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_numbered_table_fallback_helpers(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_intro_insert_slot_helpers(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_remaining_insert_renumber_helpers(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_intro_subparagraph_helpers(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_flattened_list_helpers(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_heading_normalization_helpers(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_heading_adjacent_helpers(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_flattened_list_collapse_internals(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_append_tail_helpers(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_single_item_tail_classifiers(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_intro_list_subsection_classifiers(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_numbered_paragraph_sequence_helpers(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_list_item_sentence_split_helpers(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_subsection_label_shift_helpers(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_intro_list_ir_classifiers(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_text_table_row_helpers(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_content_only_table_row_collectors(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_sparse_plain_shell_continuation_helpers(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_omission_node_helpers(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_completeness_classification_helpers(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )
    refuse_selected_family_payload_normalize_unsupported_payload_helpers(
        product=None,
        findings=result.findings(),
        parent_id=SELECTED_FAMILY_AFFECTED_WORK_ID,
        amendment_ids=(SELECTED_FAMILY_AFFECTING_WORK_ID,),
    )


def observe_selected_family_same_call_process_gates(
    *,
    receipts: object,
    compiled_ops: object,
    compile_apply_unwritten: bool,
    opted_in: bool,
    resolved_ops: object = None,
    write_audits: object = None,
) -> FinlandSelectedFamilyProcessGateAccount:
    """Observe deletion and serving facts from one process call."""

    if type(opted_in) is not bool:
        raise TypeError("opted_in must be bool")
    labels = _selected_family_identity_labels(compiled_ops, resolved_ops)
    any_serving = process_path_has_any_serving_receipt(receipts)
    serving = process_path_has_serving_receipt(receipts)
    if serving and _serving_violation_labels(write_audits):
        # failed_after_write landed a receipt; it is not a successful serving write.
        serving = False
    return FinlandSelectedFamilyProcessGateAccount(
        serving_write_observed=serving if opted_in else False,
        default_serving_write_absent=(
            True if opted_in else not any_serving
        ),
        selected_resolved_op_identity_absent=labels == () if opted_in else False,
        default_resolved_op_identity_present=(
            False if opted_in else labels == SELECTED_FAMILY_LABELS
        ),
        compile_apply_unwritten=compile_apply_unwritten,
    )


def observe_selected_family_process_gates(
    *,
    opted_in_receipts: object,
    default_receipts: object,
    opted_in_compiled_ops: object,
    default_compiled_ops: object,
    compile_apply_unwritten: bool,
) -> FinlandSelectedFamilyProcessGateAccount:
    """Observe deletion and serving-activation facts from process artifacts."""

    if type(compile_apply_unwritten) is not bool:
        raise TypeError("compile_apply_unwritten must be bool")
    opted_in_labels = selected_family_compiled_replace_labels(opted_in_compiled_ops)
    default_labels = selected_family_compiled_replace_labels(default_compiled_ops)
    return FinlandSelectedFamilyProcessGateAccount(
        serving_write_observed=process_path_has_serving_receipt(opted_in_receipts),
        default_serving_write_absent=not process_path_has_any_serving_receipt(
            default_receipts
        ),
        selected_resolved_op_identity_absent=opted_in_labels == (),
        default_resolved_op_identity_present=default_labels == SELECTED_FAMILY_LABELS,
        compile_apply_unwritten=compile_apply_unwritten,
    )
