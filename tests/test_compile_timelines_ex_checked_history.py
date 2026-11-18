"""Private compile/PIT custody: Core-neutral account into compile and PIT-1.

PRIMARY BOUNDARY. Default compile stays empty. A CORE-1-agreed checked
history input declares contribution producers, lands through accepted W1,
and carries required-effect influence for PIT-1. Active influence degrades
PIT without changing selected history. Wrappers that own compile and PIT
preserve that account through ``materialize_compiled_pit_ex``. Not serving,
not maintained-route activation.
"""
from tests.test_parent_process_terminal_edits import (
    make_parent_process_terminal,
    replace_parent_process_terminal,
)


import dataclasses
import json
from hashlib import sha256
from typing import Any, Callable, cast

import pytest

import lawvm.core.timeline as timeline_module
import lawvm.core.timeline_occurrence as timeline_occurrence
import lawvm.core.timeline_results as timeline_results_module
import lawvm.finland.checked_transition_history_ingress_check as parent_ingress_check
import lawvm.finland.replay_products as parent_replay_products
from lawvm.core.compile_facade import CompileDossier, CompilerService
from lawvm.core.compile_result import CanonicalBundle
from lawvm.core.ir import IRNode, IRNodeKind, IRStatute, LegalOperation
from lawvm.core.timeline import (
    TimelineCheckedHistoryCompositionRefusal,
    TimelineCheckedHistoryOutputBindingRefusal,
    TimelineOutputVerificationRefusal,
    compile_timelines,
    compile_timelines_ex,
    materialize_compiled_pit_ex,
    materialize_pit_ex,
)
from lawvm.core.timeline_identity import timeline_identity_hash
from lawvm.core.timeline_occurrence import (
    TIMELINE_CHECKED_HISTORY_ZERO_WAVE_RETAINED_INFLUENCE_SCHEMA,
    TIMELINE_OUTPUT_ACCOUNT_COMPOSITION_ROOT_PROFILE,
    TIMELINE_OUTPUT_ACCOUNT_COMPOSITION_ROOT_SCHEMA,
    TIMELINE_OUTPUT_ACCOUNT_SINGLE_WAVE_COMPOSITION_ROOT_PROFILE,
    TIMELINE_OUTPUT_ACCOUNT_SINGLE_WAVE_COMPOSITION_ROOT_SCHEMA,
    TIMELINE_OUTPUT_ACCOUNT_ZERO_WAVE_INFLUENCE_COMPOSITION_ROOT_PROFILE,
    TIMELINE_OUTPUT_ACCOUNT_ZERO_WAVE_INFLUENCE_COMPOSITION_ROOT_SCHEMA,
    TimelineFrozenOutputProduct,
    TimelineMapWorkspace,
    TimelineMapWorkspaceFinishBundle,
    TimelineOutputRootInventory,
    _freeze_timeline_output_product,
    _timeline_output_account_zero_wave_influence_composition_root,
)
from lawvm.core.timeline_output_verification import (
    TimelineCheckedHistoryOutputBindingAgreement,
    TimelineCheckedHistoryOutputBindingDisagreement,
    TimelineCheckedHistoryOutputBindingDisagreementCode,
    TimelineOutputVerificationAgreement,
    TimelineOutputVerificationDisagreement,
    TimelineOutputVerificationDisagreementCode,
    bind_checked_history_input_to_frozen_output,
    verify_timeline_frozen_output,
)
from lawvm.core.timeline_results import (
    CarriedSectionHeadingCorrespondence,
    ExactSectionPayloadCorrespondence,
    ExactInfluenceScope,
    KnownEffectiveInstant,
    TimelineCheckedTransitionHistoryInputAccount,
    TimelineHistoryInputSourceTerminalKind,
    TimelineHistoryInputTerminal,
    TimelineCompilationResult,
    TimelineCompleteHistoryInputAccount,
    TimelineCheckedHistoryComposition,
    TimelineCheckedHistoryCompositionExpectedPopulation,
    TimelineCheckedHistorySiblingSourceNegative,
    TimelineHistoryCompositionExpectedWave,
    TimelineHistoryCompositionWaveEvidence,
    TimelineParentCompositionDisagreement,
    TimelineParentCompositionProcessTerminal,
    TimelineParentCompositionReceivingInput,
    TimelineParentCompositionSourceSlot,
    TimelineParentMemberEmissionRelation,
    TimelineParentCompositionRefusalCode,
    TimelineRequiredEffectUnresolvedInput,
    UnknownEffectiveInstant,
    UnknownInfluenceScope,
    derive_timeline_required_effect_influence,
)
import lawvm.core.timeline_results as _timeline_results_for_schema
from lawvm.finland.helpers import fi_label_norm
from tests.test_timeline_history_input_account import (
    _AFFECTED,
    _AFFECTING,
    _PROFILE,
    _account,
    _benign,
    _compilation_roots,
    _positive_account,
    _roots,
    _tampered,
    _unresolved,
    _zero_output_account,
)
from tests.test_timeline_output_verification import _mutated_account_product
from tests.test_fi_checked_transition_history_ingress_check import (
    _ObservedParentCoreReceivingCall,
    _ParentReceivingPositiveWitness,
    _SingleWaveCompositionFixture,
    _TwoWaveCompositionFixture,
    _build_parent_mixed_five_positive_witness,
    _build_parent_positive_two_wave_witness,
    _compile_composition_fixture,
    _compile_single_wave_composition,
    _frozen_product_with_composition_projection,
    _relation_with_invalid_carried_heading_claim,
    single_wave_composition,
    two_wave_composition,
)
from lawvm.substrate.canonical_json import JsonValue, canonical_json_bytes


@pytest.fixture(scope="session")
def parent_mixed_five_positive_witness() -> _ParentReceivingPositiveWitness:
    return _build_parent_mixed_five_positive_witness()


def _statute(*, statute_id: str = "test/compile-checked-history") -> IRStatute:
    return IRStatute(
        statute_id=statute_id,
        title="Checked history compile",
        body=IRNode(kind=IRNodeKind.BODY),
    )


def _freeze_from_test_kwargs(**kwargs: Any) -> TimelineFrozenOutputProduct:
    freeze_any = cast(
        Callable[..., TimelineFrozenOutputProduct],
        _freeze_timeline_output_product,
    )
    return freeze_any(**kwargs)


def _complete_history(
    result: TimelineCompilationResult,
) -> TimelineCompleteHistoryInputAccount:
    history = result.complete_history_input_account
    assert history is not None
    return history


def _frozen_product(result: TimelineCompilationResult) -> TimelineFrozenOutputProduct:
    product = result.frozen_output_product
    assert product is not None
    return product


def test_default_compile_still_uses_empty_contribution_policy() -> None:
    result = compile_timelines_ex(_statute(), [])
    history = _complete_history(result)
    input_account = result.input_account
    assert input_account is not None
    assert (
        history.contribution_policy.policy_id
        == TimelineCompleteHistoryInputAccount.from_legacy(
            input_account,
            ordered_temporal_event_root=history.ordered_temporal_event_root,
        ).contribution_policy.policy_id
    )
    assert history.contribution_count == 0
    assert result.required_effect_influence_account is None
    assert type(result.output_verification_agreement) is TimelineOutputVerificationAgreement
    assert type(
        result.checked_history_output_binding_agreement
    ) is TimelineCheckedHistoryOutputBindingAgreement
    assert result.checked_history_output_binding_agreement.expected_history_input_account_root is None
    assert "checked_history_output_binding_agreement" not in result.to_wire_artifact().payload


@pytest.mark.skip(
    reason=(
        "mixed-five member-emission positive is BANKed; the helper returns "
        "the two-wave restoration stub, not nonempty mixed-five operations"
    )
)
def test_mixed_parent_member_emission_hostile_claim_refuses_at_both_core_entries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Both compile entries reject an invalid carried-heading proof before writes."""

    witness: _ParentReceivingPositiveWitness = (
        _build_parent_mixed_five_positive_witness()
    )
    assert witness.replay_returned
    assert len(witness.core_agreements) == 2
    assert witness.compilation_result.parent_composition_output_binding_agreement is (
        witness.output_binding
    )
    assert witness.returned_products is witness.products[-1]
    original_call = witness.core_receiver_originals[0]
    original_input = original_call.receiving_input
    original_composition = original_call.actual_checked_history_composition
    expected_population = original_call.actual_checked_history_expected_population
    assert original_composition is not None
    assert expected_population is not None
    assert original_composition.parent_receiving_input is original_input
    assert original_composition.expected_population is expected_population
    assert original_call.actual_operations is not None
    assert original_call.actual_temporal_events is not None
    assert original_call.actual_migration_events is not None
    assert original_call.actual_authority_context is not None
    assert original_call.actual_authorizations is not None
    assert original_call.actual_base_date is not None
    assert original_call.actual_base_enacted_date is not None
    assert original_call.actual_temporal_events

    def reject_rebound_root_owner(*_args: object, **_kwargs: object) -> str:
        raise AssertionError("parent receiving path read a rebound root owner")

    with monkeypatch.context() as root_owner_rebinding:
        root_owner_rebinding.setattr(
            timeline_results_module.TimelineCompilationInputAccount,
            "account_root",
            property(reject_rebound_root_owner),
        )
        root_owner_rebinding.setattr(
            timeline_occurrence,
            "timeline_temporal_event_occurrence_root",
            reject_rebound_root_owner,
        )
        root_owner_rebinding.setattr(
            timeline_results_module,
            "timeline_temporal_event_occurrence_root",
            reject_rebound_root_owner,
        )
        retained_receiver = (
            timeline_results_module.check_timeline_parent_composition_receiving(
                original_call.receiving_input,
                actual_base=original_call.actual_base,
                actual_input_account=original_call.actual_input_account,
                actual_operations=original_call.actual_operations,
                actual_temporal_events=original_call.actual_temporal_events,
                actual_migration_events=original_call.actual_migration_events,
                actual_authority_context=original_call.actual_authority_context,
                actual_authorizations=original_call.actual_authorizations,
                actual_base_date=original_call.actual_base_date,
                actual_base_enacted_date=original_call.actual_base_enacted_date,
                actual_label_normalization_policy_id=(
                    original_call.actual_label_normalization_policy_id
                ),
                actual_checked_history_composition=original_composition,
                actual_checked_history_expected_population=expected_population,
            )
        )
        assert (
            type(retained_receiver)
            is timeline_results_module.TimelineParentCompositionAgreement
        )
        assert len(retained_receiver.temporal_event_occurrence_refs) == len(
            original_call.actual_temporal_events
        )

    output_binding = witness.output_binding
    finish_bundle = output_binding.finish_bundle
    assert witness.compilation_result.finish_bundle is finish_bundle

    def reject_rebound_finish_checker(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("parent output binding read a rebound finish checker")

    def bind_retained_output():
        return (
            timeline_results_module.bind_timeline_parent_composition_to_frozen_output(
                parent_agreement=output_binding.parent_agreement,
                input_account=output_binding.input_account,
                finished_product=output_binding.finished_product,
                submitted_product=output_binding.bound_product,
                output_verification=output_binding.output_verification,
                output_composition=output_binding.output_composition,
                finish_bundle=finish_bundle,
                returned_timelines=output_binding.returned_timelines,
            )
        )

    with monkeypatch.context() as finish_checker_rebinding:
        finish_checker_rebinding.setattr(
            timeline_occurrence,
            "_require_timeline_finish_bundle_frozen_consistency",
            reject_rebound_finish_checker,
        )
        finish_checker_rebinding.setattr(
            TimelineMapWorkspaceFinishBundle,
            "require_frozen_consistency",
            reject_rebound_finish_checker,
        )
        assert (
            type(dataclasses.replace(witness.compilation_result))
            is TimelineCompilationResult
        )
        assert (
            type(dataclasses.replace(output_binding))
            is timeline_results_module.TimelineParentCompositionOutputBindingAgreement
        )
        rebound_positive_binding = bind_retained_output()
        assert (
            type(rebound_positive_binding)
            is timeline_results_module.TimelineParentCompositionOutputBindingAgreement
        )
        assert rebound_positive_binding.finish_bundle is finish_bundle

        original_timelines = finish_bundle.timelines
        object.__setattr__(finish_bundle, "timelines", {})
        try:
            malformed_bundle_result = bind_retained_output()
        finally:
            object.__setattr__(finish_bundle, "timelines", original_timelines)
        assert (
            type(malformed_bundle_result)
            is timeline_results_module.TimelineParentCompositionOutputBindingDisagreement
        )
        assert (
            malformed_bundle_result.code
            is timeline_results_module.TimelineParentOutputBindingDisagreementCode.SERVING_OUTPUT
        )

    input_source_ids = tuple(
        slot.source_work_id
        for slot in original_input.expected_population.source_slots
    )
    finland_source_ids = tuple(
        slot.source_work_id
        for slot in witness.finland_agreement.expected_population.source_slots
    )
    assert input_source_ids == witness.selected_source_ids
    assert finland_source_ids == witness.selected_source_ids
    assert input_source_ids == finland_source_ids

    terminal_rows = list(original_input.source_terminals)
    selected_relation: tuple[int, int] | None = None
    for terminal_index, terminal in enumerate(terminal_rows):
        execution = terminal.execution_evidence
        if execution is None:
            continue
        for relation_index, relation in enumerate(execution.member_emission_relations):
            if type(relation.payload_correspondence) in {
                CarriedSectionHeadingCorrespondence,
                ExactSectionPayloadCorrespondence,
            }:
                selected_relation = (terminal_index, relation_index)
                break
        if selected_relation is not None:
            break
    assert selected_relation is not None
    terminal_index, relation_index = selected_relation
    terminal = terminal_rows[terminal_index]
    execution = terminal.execution_evidence
    assert execution is not None
    relations = list(execution.member_emission_relations)
    original_relation = relations[relation_index]
    assert type(original_relation.payload_correspondence) in {
        CarriedSectionHeadingCorrespondence,
        ExactSectionPayloadCorrespondence,
    }
    assert type(original_relation) is TimelineParentMemberEmissionRelation
    relations[relation_index] = _relation_with_invalid_carried_heading_claim(
        original_relation
    )
    terminal_rows[terminal_index] = replace_parent_process_terminal(
        terminal,
        execution_evidence=dataclasses.replace(
            execution,
            member_emission_relations=tuple(relations),
        ),
    )
    hostile_input = dataclasses.replace(
        original_input,
        source_terminals=tuple(terminal_rows),
    )
    assert hostile_input.expected_population is original_input.expected_population
    assert hostile_input.finalization is original_input.finalization
    assert hostile_input.prepared_input_relation is original_input.prepared_input_relation
    assert len(hostile_input.source_terminals) == len(original_input.source_terminals)
    hostile_composition = dataclasses.replace(
        original_composition,
        parent_receiving_input=hostile_input,
    )

    class TimelineWriterMustNotRun:
        def __init__(self, *_args: object, **_kwargs: object) -> None:
            raise AssertionError("invalid member-emission proof reached timeline writes")

    monkeypatch.setattr(timeline_module, "TimelineMapWorkspace", TimelineWriterMustNotRun)

    for compile_entry in (compile_timelines_ex, compile_timelines):
        with pytest.raises(TimelineCheckedHistoryCompositionRefusal) as result:
            compile_entry(
                original_call.actual_base,
                list(original_call.actual_operations),
                base_date=original_call.actual_base_date,
                base_enacted_date=original_call.actual_base_enacted_date,
                label_norm=fi_label_norm,
                temporal_events=original_call.actual_temporal_events,
                authority_context=original_call.actual_authority_context,
                authorizations=original_call.actual_authorizations,
                migration_events=original_call.actual_migration_events,
                label_normalization_policy_id=(
                    original_call.actual_label_normalization_policy_id
                ),
                parent_composition_receiving_input=hostile_input,
                checked_history_composition=hostile_composition,
                checked_history_composition_expected_population=expected_population,
            )
        disagreement = result.value.evidence.disagreement
        assert type(disagreement) is TimelineParentCompositionDisagreement
        assert disagreement.code is TimelineParentCompositionRefusalCode.PROCESS_JOIN
        assert result.value.evidence.parent_receiving_input is hostile_input
        assert any(
            finding.code is TimelineParentCompositionRefusalCode.PROCESS_JOIN
            and finding.path.endswith(".payload_correspondence")
            for finding in disagreement.findings
        )


@pytest.mark.skip(
    reason=(
        "mixed-five member-emission positive is BANKed; the helper returns "
        "the two-wave restoration stub"
    )
)
def test_actual_parent_receiving_drop_refuses_at_both_core_compile_entries(
    parent_mixed_five_positive_witness: _ParentReceivingPositiveWitness,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Core preserves source cardinality, ordinary proof, and occurrence joins."""

    receiving_input = parent_mixed_five_positive_witness.core_inputs[0]
    core_call = parent_mixed_five_positive_witness.core_receiver_originals[0]
    dropped_input = dataclasses.replace(receiving_input, source_terminals=())
    positive_witness = _build_parent_positive_two_wave_witness()
    positive_call = positive_witness.core_receiver_originals[0]
    positive_input = positive_call.receiving_input
    positive_composition = positive_call.actual_checked_history_composition
    positive_expected_population = (
        positive_call.actual_checked_history_expected_population
    )
    assert positive_composition is not None
    assert positive_expected_population is not None

    def compile_parent_refusal(
        compile_entry: Callable[..., object],
        call: _ObservedParentCoreReceivingCall,
        *,
        parent_input: TimelineParentCompositionReceivingInput,
        operations: tuple[LegalOperation, ...] | None = None,
        composition: TimelineCheckedHistoryComposition | None = None,
        expected_population: TimelineCheckedHistoryCompositionExpectedPopulation | None = None,
    ) -> TimelineCheckedHistoryCompositionRefusal:
        operation_population = call.actual_operations if operations is None else operations
        assert operation_population is not None
        assert call.actual_temporal_events is not None
        assert call.actual_migration_events is not None
        assert call.actual_authority_context is not None
        assert call.actual_authorizations is not None
        assert call.actual_base_date is not None
        assert call.actual_base_enacted_date is not None
        with pytest.raises(TimelineCheckedHistoryCompositionRefusal) as result:
            compile_entry(
                call.actual_base,
                list(operation_population),
                base_date=call.actual_base_date,
                base_enacted_date=call.actual_base_enacted_date,
                label_norm=fi_label_norm,
                temporal_events=call.actual_temporal_events,
                authority_context=call.actual_authority_context,
                authorizations=call.actual_authorizations,
                migration_events=call.actual_migration_events,
                label_normalization_policy_id=(
                    call.actual_label_normalization_policy_id
                ),
                parent_composition_receiving_input=parent_input,
                checked_history_composition=composition,
                checked_history_composition_expected_population=(
                    expected_population
                ),
            )
        return result.value

    def producer_must_not_run(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("Core declared producers before source-cardinality refusal")

    class TimelineWriterMustNotRun:
        def __init__(self, *_args: object, **_kwargs: object) -> None:
            raise AssertionError("Core reached timeline writes before source-cardinality refusal")

    monkeypatch.setattr(
        timeline_module,
        "derive_committed_contribution_version_producers",
        producer_must_not_run,
    )
    monkeypatch.setattr(timeline_module, "TimelineMapWorkspace", TimelineWriterMustNotRun)

    for compile_entry in (compile_timelines_ex, compile_timelines):
        dropped_refusal = compile_parent_refusal(
            compile_entry,
            core_call,
            parent_input=dropped_input,
        )
        assert (
            dropped_refusal.evidence.disagreement.code
            is TimelineParentCompositionRefusalCode.SOURCE_POPULATION_CARDINALITY
        )
        assert dropped_refusal.evidence.parent_receiving_input is dropped_input
        assert dropped_refusal.evidence.composition is None
        assert dropped_refusal.evidence.expected_population is None

    missing_relation_input = dataclasses.replace(
        positive_input,
        prepared_input_relation=None,
    )
    for compile_entry in (compile_timelines_ex, compile_timelines):
        missing_relation_refusal = compile_parent_refusal(
            compile_entry,
            positive_call,
            parent_input=missing_relation_input,
        )
        missing_relation_disagreement = (
            missing_relation_refusal.evidence.disagreement
        )
        assert type(missing_relation_disagreement) is TimelineParentCompositionDisagreement
        assert any(
            finding.code
            is TimelineParentCompositionRefusalCode.ORDINARY_PROOF_ABSENT
            and finding.path == "ordinary_refinement"
            for finding in missing_relation_disagreement.findings
        )

    context_copy = dataclasses.replace(positive_input)
    assert context_copy is not positive_input
    context_bound_composition = dataclasses.replace(
        positive_composition,
        parent_receiving_input=context_copy,
    )
    assert positive_call.actual_operations is not None
    assert positive_call.actual_temporal_events is not None
    assert positive_call.actual_migration_events is not None
    assert positive_call.actual_authority_context is not None
    assert positive_call.actual_authorizations is not None
    assert positive_call.actual_base_date is not None
    assert positive_call.actual_base_enacted_date is not None
    assert context_bound_composition.composition_root == (
        positive_composition.composition_root
    )
    context_disagreement = timeline_module.check_timeline_parent_composition_receiving(
        positive_input,
        actual_base=positive_call.actual_base,
        actual_input_account=positive_call.actual_input_account,
        actual_operations=positive_call.actual_operations,
        actual_temporal_events=positive_call.actual_temporal_events,
        actual_migration_events=positive_call.actual_migration_events,
        actual_authority_context=positive_call.actual_authority_context,
        actual_authorizations=positive_call.actual_authorizations,
        actual_base_date=positive_call.actual_base_date,
        actual_base_enacted_date=positive_call.actual_base_enacted_date,
        actual_label_normalization_policy_id=(
            positive_call.actual_label_normalization_policy_id
        ),
        actual_checked_history_composition=context_bound_composition,
        actual_checked_history_expected_population=positive_expected_population,
    )
    assert type(context_disagreement) is TimelineParentCompositionDisagreement
    assert context_disagreement.code is (
        TimelineParentCompositionRefusalCode.CHECKED_COMPOSITION
    )
    assert context_disagreement.path == (
        "checked_history_composition.parent_receiving_input"
    )

    positive_population = positive_input.expected_population
    assert positive_population.initial_state.to_ir_node() != (
        positive_input.finalization.before_state.to_ir_node()
    )
    substituted_finalization = dataclasses.replace(
        positive_input.finalization,
        returned_state=positive_population.initial_state,
    )
    substituted_input = dataclasses.replace(
        positive_input,
        finalization=substituted_finalization,
    )
    substituted_composition = dataclasses.replace(
        positive_composition,
        parent_receiving_input=substituted_input,
    )
    for compile_entry in (compile_timelines_ex, compile_timelines):
        finalization_refusal = compile_parent_refusal(
            compile_entry,
            positive_call,
            parent_input=substituted_input,
            composition=substituted_composition,
            expected_population=positive_expected_population,
        )
        finalization_disagreement = finalization_refusal.evidence.disagreement
        assert type(finalization_disagreement) is TimelineParentCompositionDisagreement
        assert any(
            finding.code
            is TimelineParentCompositionRefusalCode.FINALIZATION_BODY_LOSS
            and finding.path == "finalization.returned_state"
            for finding in finalization_disagreement.findings
        )
        assert not any(
            finding.code
            is TimelineParentCompositionRefusalCode.ORDINARY_PROOF_ABSENT
            for finding in finalization_disagreement.findings
        )

    actual_operations = core_call.actual_operations
    actual_composition = core_call.actual_checked_history_composition
    actual_expected_population = (
        core_call.actual_checked_history_expected_population
    )
    assert actual_operations
    assert actual_composition is not None
    assert actual_expected_population is not None
    duplicated_operations = (*actual_operations, actual_operations[0])
    for compile_entry in (compile_timelines_ex, compile_timelines):
        duplicate_refusal = compile_parent_refusal(
            compile_entry,
            core_call,
            parent_input=receiving_input,
            operations=duplicated_operations,
            composition=actual_composition,
            expected_population=actual_expected_population,
        )
        duplicate_disagreement = duplicate_refusal.evidence.disagreement
        assert type(duplicate_disagreement) is TimelineParentCompositionDisagreement
        assert duplicate_refusal.evidence.parent_receiving_input is receiving_input
        assert duplicate_refusal.evidence.compile_footing.operations == (
            duplicated_operations
        )
        assert any(
            finding.code
            is TimelineParentCompositionRefusalCode.CHECKED_COMPOSITION
            and finding.path.startswith(
                "checked_history_composition.ordinary_intervals["
            )
            and finding.path.endswith(".operation_occurrence_roots")
            for finding in duplicate_disagreement.findings
        )


@pytest.mark.skip(
    reason=(
        "mixed-five member-emission positive is BANKed; the restoration stub "
        "has no temporal occurrences"
    )
)
def test_parent_temporal_occurrence_duplicate_refuses_at_both_core_compile_entries(
    parent_mixed_five_positive_witness: _ParentReceivingPositiveWitness,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Both Core entries reach the ordered temporal occurrence guard from a positive subject."""

    witness = parent_mixed_five_positive_witness
    agreement = witness.finland_agreement
    candidate = agreement.candidate
    relation = agreement.prepared_input_relation
    assert relation.temporal_event_occurrences
    original_call = witness.core_receiver_originals[0]
    original_composition = original_call.actual_checked_history_composition
    assert original_composition is not None
    unique_event_roots = tuple(
        timeline_occurrence.timeline_temporal_event_occurrence_root(event)
        for event in relation.prepared_temporal_events
    )
    assert len(unique_event_roots) == len(set(unique_event_roots))
    assert tuple(
        root
        for interval in original_composition.ordinary_intervals
        for root in interval.temporal_event_occurrence_roots
    ) == unique_event_roots
    source_terminal_index = next(
        index
        for index, terminal in enumerate(candidate.source_terminals)
        if terminal.temporal_events
    )
    terminal = candidate.source_terminals[source_terminal_index]
    repeated_event = terminal.temporal_events[-1]
    equal_repeated_event = dataclasses.replace(repeated_event)
    assert repeated_event == equal_repeated_event
    assert repeated_event is not equal_repeated_event
    repeated_terminal = dataclasses.replace(
        terminal,
        temporal_events=(
            *terminal.temporal_events,
            repeated_event,
            equal_repeated_event,
        ),
    )
    repeated_candidate = dataclasses.replace(
        candidate,
        source_terminals=tuple(
            repeated_terminal if index == source_terminal_index else source_terminal
            for index, source_terminal in enumerate(candidate.source_terminals)
        ),
    )
    repeated_source_events = tuple(
        event
        for source_terminal in repeated_candidate.source_terminals
        for event in source_terminal.temporal_events
    )
    repeated_relation = parent_replay_products._build_parent_compiler_input_relation(
        candidate=repeated_candidate,
        source_operations=relation.source_operations,
        operations_before_preparation=relation.operations_before_preparation,
        prepared_operations=relation.prepared_operations,
        temporal_events_before_preparation=repeated_source_events,
        prepared_temporal_events=repeated_source_events,
        migrations_before_preparation=relation.migrations_before_preparation,
        prepared_migrations=relation.prepared_migrations,
        base_state=relation.base_state,
        base_date=relation.base_date,
        base_enacted_date=relation.base_enacted_date,
    )
    fi_result = parent_ingress_check.check_finland_parent_composition_receiving(
        expected_population=agreement.expected_population,
        candidate=repeated_candidate,
        prepared_input_relation=repeated_relation,
    )
    assert type(fi_result) is parent_ingress_check.FinlandParentCompositionReceivingAgreement
    assert fi_result.expected_population is agreement.expected_population
    assert fi_result.candidate is repeated_candidate
    assert fi_result.prepared_input_relation is repeated_relation
    receiving_input = parent_ingress_check.adapt_finland_parent_receiving_to_core_input(
        fi_result
    ).receiving_input

    actual_operations = original_call.actual_operations
    actual_temporal_events = original_call.actual_temporal_events
    actual_migration_events = original_call.actual_migration_events
    actual_authority_context = original_call.actual_authority_context
    actual_authorizations = original_call.actual_authorizations
    actual_base_date = original_call.actual_base_date
    actual_base_enacted_date = original_call.actual_base_enacted_date
    assert actual_operations is not None
    assert actual_temporal_events == relation.prepared_temporal_events
    assert actual_migration_events is not None
    assert actual_authority_context is not None
    assert actual_authorizations is not None
    assert actual_base_date is not None
    assert actual_base_enacted_date is not None
    expected_population = original_call.actual_checked_history_expected_population
    assert expected_population is not None
    composition = dataclasses.replace(
        original_composition,
        parent_receiving_input=receiving_input,
    )
    assert composition.expected_population is expected_population

    workspace_attempts: list[bool] = []

    def workspace_must_not_run(*_args: object, **_kwargs: object) -> object:
        workspace_attempts.append(True)
        raise AssertionError("temporal occurrence refusal reached the timeline workspace")

    monkeypatch.setattr(timeline_module, "TimelineMapWorkspace", workspace_must_not_run)
    for compile_entry in (compile_timelines_ex, compile_timelines):
        with pytest.raises(TimelineCheckedHistoryCompositionRefusal) as caught:
            compile_entry(
                original_call.actual_base,
                list(actual_operations),
                base_date=actual_base_date,
                base_enacted_date=actual_base_enacted_date,
                label_norm=fi_label_norm,
                temporal_events=repeated_relation.prepared_temporal_events,
                authority_context=actual_authority_context,
                authorizations=actual_authorizations,
                migration_events=actual_migration_events,
                label_normalization_policy_id=(
                    original_call.actual_label_normalization_policy_id
                ),
                parent_composition_receiving_input=receiving_input,
                checked_history_composition=composition,
                checked_history_composition_expected_population=expected_population,
            )
        evidence = caught.value.evidence
        disagreement = evidence.disagreement
        assert type(disagreement) is TimelineParentCompositionDisagreement
        assert evidence.parent_receiving_input is receiving_input
        assert disagreement.parent_receiving_input is receiving_input
        assert evidence.composition is None
        assert evidence.expected_population is None
        assert tuple(
            slot.source_work_id
            for slot in evidence.parent_receiving_input.expected_population.source_slots
        ) == tuple(
            terminal.source_work_id for terminal in receiving_input.source_terminals
        )
        assert evidence.compile_footing.operations == actual_operations
        assert evidence.compile_footing.temporal_events == repeated_source_events
        assert any(
            finding.code is TimelineParentCompositionRefusalCode.CHECKED_COMPOSITION
            and finding.path.startswith("checked_history_composition.ordinary_intervals[")
            and finding.path.endswith(".temporal_event_occurrence_roots")
            for finding in disagreement.findings
        ), tuple((finding.path, finding.detail) for finding in disagreement.findings)
        assert any(
            finding.code is TimelineParentCompositionRefusalCode.PROCESS_JOIN
            for finding in disagreement.findings
        )
    assert workspace_attempts == []


def test_core1_disagreement_refuses_before_contribution_producers() -> None:
    with pytest.raises(TypeError, match="exact TimelineCheckedTransitionHistoryInputAccount"):
        compile_timelines_ex(
            _statute(),
            [],
            checked_transition_history_input=object(),  # ty: ignore[invalid-argument-type]
        )
    account = _tampered(_positive_account(), "committed_version_terminal_count", 99)
    with pytest.raises(ValueError, match="CORE-1 agreement before contribution producers"):
        compile_timelines_ex(
            _statute(statute_id=_AFFECTED),
            [],
            checked_transition_history_input=account,
        )


def test_core1_account_lands_through_accepted_w1() -> None:
    account = _positive_account()
    result = compile_timelines_ex(
        _statute(statute_id=_AFFECTED),
        [],
        checked_transition_history_input=account,
    )
    history = _complete_history(result)
    assert history.contribution_count == 1
    assert history.contribution_occurrence_roots == account.contribution_occurrence_roots
    assert type(result.output_verification_agreement) is TimelineOutputVerificationAgreement
    assert result.required_effect_influence_account is account.influence_account


def test_checked_committed_history_refuses_a_nonempty_executable_operation_population() -> None:
    from lawvm.core.ir import LegalAddress
    from lawvm.core.provenance import OperationSource
    from lawvm.core.semantic_types import StructuralAction

    account = _positive_account()
    executable = LegalOperation(
        op_id="checked-history-executable-op",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "1"),)),
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new"),
        source=OperationSource(statute_id="test/checked-history-source"),
    )
    with pytest.raises(
        ValueError,
        match="committed terminals refuses a nonempty executable operation population",
    ):
        compile_timelines_ex(
            _statute(statute_id=_AFFECTED),
            [executable],
            checked_transition_history_input=account,
        )

    # An authority-excluded proposal never becomes executable, so it does not
    # trip the guard.
    compile_timelines_ex(
        _statute(statute_id=_AFFECTED),
        [_authority_excluded_operation()],
        checked_transition_history_input=account,
    )


@pytest.mark.parametrize(
    ("terminal", "expected_species", "expected_influence_count"),
    [
        (_benign, "benign", 0),
        (_unresolved, "unresolved", 1),
    ],
)
def test_zero_only_checked_history_is_bound_and_product_self_consistent(
    terminal: Callable[[], TimelineHistoryInputTerminal],
    expected_species: str,
    expected_influence_count: int,
) -> None:
    """Compile binds explicit history while the standalone checker checks the product."""

    checked_input = _account((terminal(),), ())
    compiled = compile_timelines_ex(
        _statute(statute_id=_AFFECTED),
        [],
        checked_transition_history_input=checked_input,
    )
    product = _frozen_product(compiled)
    frozen = json.loads(product.output_account.canonical_preimage)

    assert frozen["profile"] == (
        "timeline.output_account.complete_declared_output_account.checked_history_zero_only.v8"
    )
    assert frozen["coverage"]["declared_partition_counts"][
        "committed_contribution"
    ] == 0
    assert "checked_history_input_expectation_root" in frozen
    history = frozen["checked_transition_history_input"]
    assert history["schema"] == "timeline.checked_transition_history_input.frozen.v5"
    assert len(history["zero_output_terminals"]) == 1
    receipts = frozen["checked_history_zero_output_receipts"]
    assert receipts["schema"] == (
        "timeline.checked_history_input_zero_output_receipts.internal.v1"
    )
    assert len(receipts["terminals"]) == 1
    assert len(receipts["receipts"]) == 1
    assert receipts["receipts"][0]["species"] == expected_species
    assert receipts["influence_count"] == expected_influence_count
    product_projection = product.output_account.checked_history_input_expectation
    assert type(product_projection) is bytes
    assert json.loads(product_projection) == history
    assert compiled.required_effect_influence_account is not None
    assert compiled.required_effect_influence_account.influence_count == expected_influence_count
    assert type(compiled.output_verification_agreement) is TimelineOutputVerificationAgreement
    binding = compiled.checked_history_output_binding_agreement
    assert type(binding) is TimelineCheckedHistoryOutputBindingAgreement
    assert binding.expected_history_input_account_root == checked_input.history_input_account_root


@pytest.mark.parametrize(
    "terminal",
    (_benign, _unresolved),
    ids=("benign", "unresolved"),
)
def test_zero_only_schema_dependencies_are_captured_through_compile(
    monkeypatch: pytest.MonkeyPatch,
    terminal: Callable[[], TimelineHistoryInputTerminal],
) -> None:
    """The production compile retains captured singular zero-only schemas."""

    checked_input = _account((terminal(),), ())
    original_result = compile_timelines_ex(
        _statute(statute_id=_AFFECTED),
        [],
        checked_transition_history_input=checked_input,
    )
    original_product = _frozen_product(original_result)
    original_output_account = original_product.output_account
    original_output_preimage = original_output_account.canonical_preimage
    original_history_expectation = (
        original_output_account.checked_history_input_expectation
    )
    assert type(original_history_expectation) is bytes
    original_account_preimage = cast(
        dict[str, object],
        json.loads(original_output_preimage),
    )
    original_history = cast(
        dict[str, object],
        original_account_preimage["checked_transition_history_input"],
    )
    original_receipts = cast(
        dict[str, object],
        original_account_preimage["checked_history_zero_output_receipts"],
    )
    assert original_history["schema"] == (
        "timeline.checked_transition_history_input.frozen.v5"
    )
    assert original_receipts["schema"] == (
        "timeline.checked_history_input_zero_output_receipts.internal.v1"
    )
    assert original_account_preimage["checked_history_input_expectation_root"]
    assert (
        type(original_result.output_verification_agreement)
        is TimelineOutputVerificationAgreement
    )
    assert type(
        original_result.checked_history_output_binding_agreement
    ) is TimelineCheckedHistoryOutputBindingAgreement
    assert (
        type(verify_timeline_frozen_output(original_product))
        is TimelineOutputVerificationAgreement
    )
    assert (
        original_result.required_effect_influence_account
        is checked_input.influence_account
    )

    monkeypatch.setattr(
        timeline_results_module,
        "TIMELINE_CHECKED_TRANSITION_HISTORY_INPUT_ZERO_ONLY_FROZEN_SCHEMA",
        "timeline.checked_transition_history_input.rebound.invalid",
    )
    monkeypatch.setattr(
        timeline_occurrence,
        "TIMELINE_CHECKED_TRANSITION_HISTORY_INPUT_ZERO_ONLY_FROZEN_SCHEMA",
        "timeline.checked_transition_history_input.occurrence_rebound.invalid",
    )
    monkeypatch.setattr(
        timeline_results_module,
        "TIMELINE_CHECKED_HISTORY_ZERO_OUTPUT_RECEIPTS_SCHEMA",
        "timeline.checked_history_input_zero_output_receipts.rebound.invalid",
    )
    monkeypatch.setattr(
        timeline_occurrence,
        "TIMELINE_CHECKED_HISTORY_ZERO_OUTPUT_RECEIPTS_SCHEMA",
        "timeline.checked_history_input_zero_output_receipts.occurrence_rebound.invalid",
    )

    rebound_result = compile_timelines_ex(
        _statute(statute_id=_AFFECTED),
        [],
        checked_transition_history_input=checked_input,
    )
    rebound_product = _frozen_product(rebound_result)
    assert rebound_product.root_inventory == original_product.root_inventory
    assert rebound_product.output_account == original_output_account
    assert rebound_product.output_account.canonical_preimage == original_output_preimage
    assert (
        rebound_product.output_account.checked_history_input_expectation
        == original_history_expectation
    )
    assert (
        type(rebound_result.output_verification_agreement)
        is TimelineOutputVerificationAgreement
    )
    assert type(
        verify_timeline_frozen_output(rebound_product)
    ) is TimelineOutputVerificationAgreement
    assert (
        rebound_result.checked_history_output_binding_agreement
        == original_result.checked_history_output_binding_agreement
    )
    assert (
        rebound_result.required_effect_influence_account
        is checked_input.influence_account
    )


def test_results_first_fresh_interpreter_compiles_zero_only_history() -> None:
    """Results-first import can compile and independently verify zero-only output."""

    import subprocess
    import sys
    from pathlib import Path

    child = """
import lawvm.core.timeline_results as results_first
assert (
    results_first.TIMELINE_CHECKED_TRANSITION_HISTORY_INPUT_ZERO_ONLY_FROZEN_SCHEMA
    == "timeline.checked_transition_history_input.frozen.v5"
)
assert (
    results_first.TIMELINE_CHECKED_HISTORY_ZERO_OUTPUT_RECEIPTS_SCHEMA
    == "timeline.checked_history_input_zero_output_receipts.internal.v1"
)
from lawvm.core.ir import IRNode, IRNodeKind, IRStatute
from lawvm.core.timeline import compile_timelines_ex
from lawvm.core.timeline_occurrence import TimelineFrozenOutputProduct
from lawvm.core.timeline_output_verification import (
    TimelineCheckedHistoryOutputBindingAgreement,
    TimelineOutputVerificationAgreement,
    verify_timeline_frozen_output,
)
from tests.test_timeline_history_input_account import _AFFECTED, _account, _benign

base = IRStatute(
    statute_id=_AFFECTED,
    title="Results-first import regression",
    body=IRNode(kind=IRNodeKind.BODY),
)
checked_input = _account((_benign(),), ())
result = compile_timelines_ex(
    base,
    [],
    checked_transition_history_input=checked_input,
)
product = result.frozen_output_product
assert type(product) is TimelineFrozenOutputProduct
assert (
    type(result.output_verification_agreement)
    is TimelineOutputVerificationAgreement
)
assert (
    type(result.checked_history_output_binding_agreement)
    is TimelineCheckedHistoryOutputBindingAgreement
)
assert (
    type(verify_timeline_frozen_output(product))
    is TimelineOutputVerificationAgreement
)
assert (
    product.output_account.checked_history_input_expectation is not None
)
assert (
    result.required_effect_influence_account is checked_input.influence_account
)
    """
    subprocess.run(
        [sys.executable, "-c", child],
        cwd=Path(__file__).resolve().parents[1],
        check=True,
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_explicit_empty_checked_history_stays_distinct_from_absence() -> None:
    checked_input = _account((), ())
    compiled = compile_timelines_ex(
        _statute(statute_id=_AFFECTED),
        [],
        checked_transition_history_input=checked_input,
    )
    product = _frozen_product(compiled)
    frozen = json.loads(product.output_account.canonical_preimage)

    assert frozen["profile"] == (
        "timeline.output_account.complete_declared_output_account.checked_history_zero_only.v8"
    )
    assert frozen["checked_transition_history_input"]["zero_output_terminals"] == []
    binding = compiled.checked_history_output_binding_agreement
    assert type(binding) is TimelineCheckedHistoryOutputBindingAgreement
    assert binding.expected_history_input_account_root == checked_input.history_input_account_root


@pytest.mark.parametrize("terminal", (_benign, _unresolved))
def test_compile_refuses_finish_freezer_erasure_of_checked_history(monkeypatch, terminal) -> None:
    """The compile return path binds checked input to the finished product."""

    original_finish = TimelineMapWorkspace.finish

    def omit_history_before_freeze(**kwargs: Any) -> TimelineFrozenOutputProduct:
        kwargs["contribution_history_input_projection"] = None
        kwargs["contribution_zero_output_receipts"] = ()
        return _freeze_from_test_kwargs(**kwargs)

    def finish_with_erasing_freezer(self, *args: Any, **kwargs: Any):
        return original_finish(
            self,
            *args,
            _freeze_product=omit_history_before_freeze,
            **kwargs,
        )

    monkeypatch.setattr(
        TimelineMapWorkspace,
        "finish",
        finish_with_erasing_freezer,
    )
    with pytest.raises(TimelineCheckedHistoryOutputBindingRefusal):
        compile_timelines_ex(
            _statute(statute_id=_AFFECTED),
            [],
            checked_transition_history_input=_account((terminal(),), ()),
        )


def test_compile_refuses_coherent_zero_only_history_substitution_at_finish(monkeypatch) -> None:
    """A coherent producer-owned v8 product cannot replace checked input."""

    benign_product = _frozen_product(
        compile_timelines_ex(
            _statute(statute_id=_AFFECTED),
            [],
            checked_transition_history_input=_account((_benign(),), ()),
        )
    )
    assert type(verify_timeline_frozen_output(benign_product)) is TimelineOutputVerificationAgreement
    original_finish = TimelineMapWorkspace.finish

    def use_benign_product(**_kwargs):
        return benign_product

    def finish_with_coherent_substitution(self, *args, **kwargs):
        return original_finish(
            self,
            *args,
            _freeze_product=use_benign_product,
            **kwargs,
        )

    monkeypatch.setattr(
        TimelineMapWorkspace,
        "finish",
        finish_with_coherent_substitution,
    )
    with pytest.raises(TimelineCheckedHistoryOutputBindingRefusal):
        compile_timelines_ex(
            _statute(statute_id=_AFFECTED),
            [],
            checked_transition_history_input=_account((_unresolved(),), ()),
        )


def test_compile_refuses_coherent_composition_substitution_at_finish(
    request: pytest.FixtureRequest,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The real finish path cannot replace retained input with another verified product."""

    fixture = cast(
        _TwoWaveCompositionFixture,
        request.getfixturevalue(two_wave_composition.__name__),
    )
    original_compiled = _compile_composition_fixture(
        fixture,
        fixture.composition,
        fixture.expected_population,
    )
    original_product = _frozen_product(original_compiled)
    assert type(original_compiled.output_verification_agreement) is TimelineOutputVerificationAgreement
    assert type(
        original_compiled.checked_history_output_binding_agreement
    ) is TimelineCheckedHistoryOutputBindingAgreement

    alternate_population = dataclasses.replace(
        fixture.expected_population,
        source_run_root="sha256:" + sha256(b"alternate composition source run").hexdigest(),
    )
    assert alternate_population.source_run_root != fixture.expected_population.source_run_root
    alternate_composition = dataclasses.replace(
        fixture.composition,
        expected_population=alternate_population,
    )
    alternate_compiled = _compile_composition_fixture(
        fixture,
        alternate_composition,
        alternate_population,
    )
    alternate_product = _frozen_product(alternate_compiled)
    alternate_verification = alternate_compiled.output_verification_agreement
    assert type(alternate_verification) is TimelineOutputVerificationAgreement
    assert type(verify_timeline_frozen_output(alternate_product)) is TimelineOutputVerificationAgreement
    assert (
        alternate_product.output_account.checked_history_composition_expectation
        != original_product.output_account.checked_history_composition_expectation
    )

    original_finish = TimelineMapWorkspace.finish
    prewrite_projection_bytes: list[bytes] = []
    prewrite_expectation_bytes: list[bytes] = []
    prewrite_composition_roots: list[str] = []

    def substitute_verified_product(**freeze_kwargs: Any) -> TimelineFrozenOutputProduct:
        projection = freeze_kwargs["contribution_history_composition_projection"]
        expectation = freeze_kwargs["contribution_history_composition_expectation"]
        assert type(projection) is dict
        assert type(expectation) is bytes
        projection_object = cast(dict[str, object], projection)
        projection_bytes = canonical_json_bytes(cast(JsonValue, projection))
        assert projection_bytes == expectation
        composition_root = projection_object.get("composition_root")
        assert type(composition_root) is str
        prewrite_projection_bytes.append(projection_bytes)
        prewrite_expectation_bytes.append(expectation)
        prewrite_composition_roots.append(composition_root)
        return alternate_product

    def finish_with_coherent_substitution(
        self: TimelineMapWorkspace,
    ) -> TimelineMapWorkspaceFinishBundle:
        return original_finish(
            self,
            _freeze_product=substitute_verified_product,
        )

    monkeypatch.setattr(
        TimelineMapWorkspace,
        "finish",
        finish_with_coherent_substitution,
    )
    with pytest.raises(TimelineCheckedHistoryOutputBindingRefusal) as refusal:
        _compile_composition_fixture(
            fixture,
            fixture.composition,
            fixture.expected_population,
        )

    assert len(prewrite_projection_bytes) == 1
    assert len(prewrite_expectation_bytes) == 1
    assert len(prewrite_composition_roots) == 1
    assert prewrite_projection_bytes[0] == prewrite_expectation_bytes[0]
    assert prewrite_composition_roots[0] == fixture.composition.composition_root
    assert prewrite_projection_bytes[0] == original_product.output_account.checked_history_composition_expectation
    assert (
        prewrite_expectation_bytes[0]
        != alternate_product.output_account.checked_history_composition_expectation
    )
    assert refusal.value.disagreement.code is (
        TimelineCheckedHistoryOutputBindingDisagreementCode.INPUT_OUTPUT_MISMATCH
    )
    assert refusal.value.disagreement.path == (
        "output_account.checked_history_composition_expectation"
    )
    assert refusal.value.disagreement.detail == (
        "finished product does not retain the exact prewrite composition bytes"
    )


def test_compile_return_verifier_refuses_singleton_under_multiwave_profile(
    request: pytest.FixtureRequest,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The real Core compile path rejects a one-wave product labeled as v9."""

    fixture = cast(
        _SingleWaveCompositionFixture,
        request.getfixturevalue(single_wave_composition.__name__),
    )
    original_result = _compile_single_wave_composition(fixture)
    product = original_result.frozen_output_product
    assert product is not None
    projection_bytes = product.output_account.checked_history_composition_expectation
    assert type(projection_bytes) is bytes
    projection = json.loads(projection_bytes)
    assert type(projection) is dict
    legacy_product = _frozen_product_with_composition_projection(
        product,
        projection,
        account_profile="multi_wave_v9",
    )

    original_finish = TimelineMapWorkspace.finish

    def finish_with_legacy_profile(
        workspace: TimelineMapWorkspace,
    ) -> TimelineMapWorkspaceFinishBundle:
        return original_finish(
            workspace,
            _freeze_product=lambda **_kwargs: legacy_product,
        )

    monkeypatch.setattr(
        TimelineMapWorkspace,
        "finish",
        finish_with_legacy_profile,
    )
    with pytest.raises(TimelineOutputVerificationRefusal) as refusal:
        _compile_single_wave_composition(fixture)

    assert refusal.value.disagreement.code is (
        TimelineOutputVerificationDisagreementCode.OUTPUT_KEY
    )
    assert refusal.value.disagreement.path == (
        "account.checked_transition_history_composition.waves"
    )
    assert "at least two waves" in refusal.value.disagreement.detail


def test_checked_composition_freezer_and_validators_capture_root_owners(
    request: pytest.FixtureRequest,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Real composition output keeps its roots and PIT under global rebinding."""

    fixture = cast(
        _TwoWaveCompositionFixture,
        request.getfixturevalue(two_wave_composition.__name__),
    )
    original_result = _compile_composition_fixture(
        fixture,
        fixture.composition,
        fixture.expected_population,
    )
    original_product = _frozen_product(original_result)
    assert (
        type(original_result.output_verification_agreement)
        is TimelineOutputVerificationAgreement
    )
    assert type(
        original_result.checked_history_output_binding_agreement
    ) is TimelineCheckedHistoryOutputBindingAgreement
    original_output_entry = original_product.root_inventory.output_account
    original_pit_date = fixture.expected_population.waves[1].effective_date
    assert type(original_pit_date) is str
    original_pit = materialize_compiled_pit_ex(
        original_result,
        original_pit_date,
        base=fixture.base,
    )
    singleton_fixture = cast(
        _SingleWaveCompositionFixture,
        request.getfixturevalue(single_wave_composition.__name__),
    )
    singleton_original = _compile_single_wave_composition(singleton_fixture)
    singleton_original_product = _frozen_product(singleton_original)
    singleton_original_output_entry = (
        singleton_original_product.root_inventory.output_account
    )
    assert singleton_original_output_entry.schema == (
        timeline_occurrence.TIMELINE_OUTPUT_ACCOUNT_SINGLE_WAVE_COMPOSITION_ROOT_SCHEMA
    )
    assert singleton_original_output_entry.profile == (
        timeline_occurrence.TIMELINE_OUTPUT_ACCOUNT_SINGLE_WAVE_COMPOSITION_ROOT_PROFILE
    )
    singleton_pit_date = singleton_fixture.expected_population.waves[0].effective_date
    assert type(singleton_pit_date) is str
    singleton_original_pit = materialize_compiled_pit_ex(
        singleton_original,
        singleton_pit_date,
        base=singleton_fixture.base,
        label_norm=fi_label_norm,
    )

    expected_profile_values = {
        "TIMELINE_OUTPUT_ACCOUNT_ZERO_ONLY_HISTORY_ROOT_SCHEMA": (
            timeline_occurrence.TIMELINE_OUTPUT_ACCOUNT_ZERO_ONLY_HISTORY_ROOT_SCHEMA
        ),
        "TIMELINE_OUTPUT_ACCOUNT_ZERO_ONLY_HISTORY_ROOT_PROFILE": (
            timeline_occurrence.TIMELINE_OUTPUT_ACCOUNT_ZERO_ONLY_HISTORY_ROOT_PROFILE
        ),
        "TIMELINE_OUTPUT_ACCOUNT_COMPOSITION_ROOT_SCHEMA": (
            timeline_occurrence.TIMELINE_OUTPUT_ACCOUNT_COMPOSITION_ROOT_SCHEMA
        ),
        "TIMELINE_OUTPUT_ACCOUNT_COMPOSITION_ROOT_PROFILE": (
            timeline_occurrence.TIMELINE_OUTPUT_ACCOUNT_COMPOSITION_ROOT_PROFILE
        ),
        "TIMELINE_OUTPUT_ACCOUNT_SINGLE_WAVE_COMPOSITION_ROOT_SCHEMA": (
            timeline_occurrence.TIMELINE_OUTPUT_ACCOUNT_SINGLE_WAVE_COMPOSITION_ROOT_SCHEMA
        ),
        "TIMELINE_OUTPUT_ACCOUNT_SINGLE_WAVE_COMPOSITION_ROOT_PROFILE": (
            timeline_occurrence.TIMELINE_OUTPUT_ACCOUNT_SINGLE_WAVE_COMPOSITION_ROOT_PROFILE
        ),
    }

    def rebound_account_root(_preimage: bytes) -> str:
        raise AssertionError("frozen account owner performed an ambient root lookup")

    monkeypatch.setattr(
        timeline_occurrence,
        "_timeline_output_account_zero_only_history_root",
        rebound_account_root,
    )
    monkeypatch.setattr(
        timeline_occurrence,
        "_timeline_output_account_composition_root",
        rebound_account_root,
    )
    monkeypatch.setattr(
        timeline_occurrence,
        "_timeline_output_account_single_wave_composition_root",
        rebound_account_root,
    )
    for name in expected_profile_values:
        monkeypatch.setattr(
            timeline_occurrence,
            name,
            "timeline.output_account.rebound.invalid",
        )

    rebound_result = _compile_composition_fixture(
        fixture,
        fixture.composition,
        fixture.expected_population,
    )
    rebound_product = _frozen_product(rebound_result)
    rebound_output_entry = rebound_product.root_inventory.output_account
    assert rebound_product.root_inventory == original_product.root_inventory
    assert rebound_product.output_account == original_product.output_account
    assert rebound_output_entry.schema == expected_profile_values[
        "TIMELINE_OUTPUT_ACCOUNT_COMPOSITION_ROOT_SCHEMA"
    ]
    assert rebound_output_entry.profile == expected_profile_values[
        "TIMELINE_OUTPUT_ACCOUNT_COMPOSITION_ROOT_PROFILE"
    ]
    assert rebound_product.root_inventory.value_map.canonical_preimage == (
        original_product.root_inventory.value_map.canonical_preimage
    )
    assert rebound_product.root_inventory.occurrence_mapping.canonical_preimage == (
        original_product.root_inventory.occurrence_mapping.canonical_preimage
    )
    assert rebound_output_entry.canonical_preimage == (
        original_output_entry.canonical_preimage
    )
    assert rebound_output_entry.baseline_root == original_output_entry.baseline_root
    assert (
        type(rebound_result.output_verification_agreement)
        is TimelineOutputVerificationAgreement
    )
    assert type(
        verify_timeline_frozen_output(rebound_product)
    ) is TimelineOutputVerificationAgreement
    assert (
        rebound_result.checked_history_output_binding_agreement
        == original_result.checked_history_output_binding_agreement
    )

    rebound_pit = materialize_compiled_pit_ex(
        rebound_result,
        original_pit_date,
        base=fixture.base,
    )
    assert (
        rebound_pit.materialization_status,
        rebound_pit.statute,
        rebound_pit.issues,
    ) == (
        original_pit.materialization_status,
        original_pit.statute,
        original_pit.issues,
    )

    singleton_rebound = _compile_single_wave_composition(singleton_fixture)
    singleton_rebound_product = _frozen_product(singleton_rebound)
    singleton_rebound_output_entry = (
        singleton_rebound_product.root_inventory.output_account
    )
    assert singleton_rebound_product.root_inventory == (
        singleton_original_product.root_inventory
    )
    assert singleton_rebound_product.output_account == (
        singleton_original_product.output_account
    )
    assert singleton_rebound_output_entry.schema == expected_profile_values[
        "TIMELINE_OUTPUT_ACCOUNT_SINGLE_WAVE_COMPOSITION_ROOT_SCHEMA"
    ]
    assert singleton_rebound_output_entry.profile == expected_profile_values[
        "TIMELINE_OUTPUT_ACCOUNT_SINGLE_WAVE_COMPOSITION_ROOT_PROFILE"
    ]
    assert singleton_rebound_output_entry.canonical_preimage == (
        singleton_original_output_entry.canonical_preimage
    )
    assert singleton_rebound_output_entry.baseline_root == (
        singleton_original_output_entry.baseline_root
    )
    assert (
        type(singleton_rebound.output_verification_agreement)
        is TimelineOutputVerificationAgreement
    )
    assert type(
        verify_timeline_frozen_output(singleton_rebound_product)
    ) is TimelineOutputVerificationAgreement
    assert (
        singleton_rebound.checked_history_output_binding_agreement
        == singleton_original.checked_history_output_binding_agreement
    )
    singleton_rebound_pit = materialize_compiled_pit_ex(
        singleton_rebound,
        singleton_pit_date,
        base=singleton_fixture.base,
        label_norm=fi_label_norm,
    )
    assert (
        singleton_rebound_pit.materialization_status,
        singleton_rebound_pit.statute,
        singleton_rebound_pit.issues,
    ) == (
        singleton_original_pit.materialization_status,
        singleton_original_pit.statute,
        singleton_original_pit.issues,
    )


@pytest.mark.parametrize("mutation", ("drop", "reroot", "swap"))
def test_zero_only_frozen_verifier_checks_product_self_consistency(mutation: str) -> None:
    """The standalone verifier checks one product's internal history relations."""

    checked_input = _account((_benign(),), ())
    compiled = compile_timelines_ex(
        _statute(statute_id=_AFFECTED),
        [],
        checked_transition_history_input=checked_input,
    )
    product = _frozen_product(compiled)
    assert type(verify_timeline_frozen_output(product)) is TimelineOutputVerificationAgreement
    unresolved_compiled = compile_timelines_ex(
        _statute(statute_id=_AFFECTED),
        [],
        checked_transition_history_input=_account((_unresolved(),), ()),
    )
    unresolved_product_projection = _frozen_product(
        unresolved_compiled
    ).output_account.checked_history_input_expectation
    assert type(unresolved_product_projection) is bytes
    unresolved_history = cast(dict[str, object], json.loads(unresolved_product_projection))
    replacement_terminals = cast(
        list[object], unresolved_history["zero_output_terminals"]
    )
    replacement_terminal = cast(dict[str, object], replacement_terminals[0])

    def mutate(account: dict[str, object]) -> None:
        if mutation == "drop":
            account.pop("checked_history_zero_output_receipts")
            account.pop("checked_transition_history_input")
        elif mutation == "reroot":
            history = cast(
                dict[str, object], account["checked_transition_history_input"]
            )
            terminals = cast(list[object], history["zero_output_terminals"])
            terminal = cast(dict[str, object], terminals[0])
            terminal["input_unit_ref"] = "sha256:" + ("00" * 32)
        elif mutation == "swap":
            history = cast(
                dict[str, object], account["checked_transition_history_input"]
            )
            terminals = cast(list[object], history["zero_output_terminals"])
            terminals[0] = replacement_terminal
        else:
            raise AssertionError(f"unknown mutation {mutation!r}")

    forged = _mutated_account_product(product, mutate=mutate)
    verification = verify_timeline_frozen_output(forged)
    assert type(verification) is TimelineOutputVerificationDisagreement
    assert verification.code in {
        TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
        TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH,
    }


def test_default_positive_and_mixed_frozen_roots_remain_unchanged() -> None:
    """The additive zero-only profile leaves all historical W1 roots intact."""

    base = _statute(statute_id=_AFFECTED)
    cases = (
        (
            "default-empty",
            None,
            "7580e8f0a8dc422cee2db12f33873e4fa14923cd2be35644d59fc79ae1c6242b",
            "sha256:6e46721e9eb4dee8ffa3ddb5590338052ce9078115df48a952b3fdcb75e7c267",
            "sha256:81171148e0cdf4420344dd53dfd8b972eaaf174a0d9c63337e1b5c1443637b65",
            "sha256:7580e8f0a8dc422cee2db12f33873e4fa14923cd2be35644d59fc79ae1c6242b",
        ),
        (
            "positive",
            _positive_account(),
            "c8c28dc2ded0a11f069f2739d13d266f4e78ae595e176aa9e3925fc4ee28cc81",
            "sha256:00ed3aa443c9ff9ba169a68d3ec57c090184deb5e86eb027ce20bde554c72627",
            "sha256:382110bcfab5712ab15302d1ca06f44ad136b0c7b6acc30246729a7d54ba0d12",
            "sha256:c8c28dc2ded0a11f069f2739d13d266f4e78ae595e176aa9e3925fc4ee28cc81",
        ),
        (
            "mixed",
            _zero_output_account(),
            "15f8526f7e93ad86cb781a3fb995f36aa523f831d1b932e2ea482994b9f546ab",
            "sha256:00ed3aa443c9ff9ba169a68d3ec57c090184deb5e86eb027ce20bde554c72627",
            "sha256:382110bcfab5712ab15302d1ca06f44ad136b0c7b6acc30246729a7d54ba0d12",
            "sha256:15f8526f7e93ad86cb781a3fb995f36aa523f831d1b932e2ea482994b9f546ab",
        ),
    )
    for _label, checked_input, expected_bytes, value_root, occurrence_root, account_root in cases:
        compiled = compile_timelines_ex(
            base,
            [],
            checked_transition_history_input=checked_input,
        )
        product = _frozen_product(compiled)
        assert sha256(product.output_account.canonical_preimage).hexdigest() == expected_bytes
        assert product.root_inventory.value_map.baseline_root == value_root
        assert product.root_inventory.occurrence_mapping.baseline_root == occurrence_root
        assert product.root_inventory.output_account.baseline_root == account_root
        assert product.root_inventory.output_account.profile == (
            "timeline.output_account.complete_declared_output_account.v7"
        )
        if checked_input is not None:
            frozen_history = json.loads(
                product.output_account.canonical_preimage
            )["checked_transition_history_input"]
            committed = frozen_history["committed_terminals"][0]
            assert committed["expires"] == ""
            assert committed["variant_kind"] == "permanent"
        binding = compiled.checked_history_output_binding_agreement
        assert type(binding) is TimelineCheckedHistoryOutputBindingAgreement
        assert binding.expected_history_input_account_root == (
            None if checked_input is None else checked_input.history_input_account_root
        )


def test_default_pit_without_influence_stays_materialized() -> None:
    compiled = compile_timelines_ex(_statute(), [])
    pit = materialize_pit_ex(
        compiled.timelines,
        "2026-01-26",
        base=_statute(),
        version_index_account=compiled.version_index_account,
    )
    assert pit.materialization_status == "materialized"
    assert all(issue.kind != "required_effect_influence_active" for issue in pit.issues)


def test_empty_influence_pit1_stays_materialized() -> None:
    account = _positive_account()
    compiled = compile_timelines_ex(
        _statute(statute_id=_AFFECTED),
        [],
        checked_transition_history_input=account,
    )
    assert compiled.required_effect_influence_account is not None
    assert compiled.required_effect_influence_account.influence_count == 0
    pit = materialize_pit_ex(
        compiled.timelines,
        "2026-01-26",
        base=_statute(statute_id=_AFFECTED),
        version_index_account=compiled.version_index_account,
        required_effect_influence_account=compiled.required_effect_influence_account,
    )
    assert pit.materialization_status == "materialized"
    assert all(issue.kind != "required_effect_influence_active" for issue in pit.issues)


def test_active_influence_degrades_pit_without_changing_history() -> None:
    account = _zero_output_account()
    compiled = compile_timelines_ex(
        _statute(statute_id=_AFFECTED),
        [],
        checked_transition_history_input=account,
    )
    assert compiled.required_effect_influence_account is not None
    assert compiled.required_effect_influence_account.influence_count > 0
    clean = materialize_pit_ex(
        compiled.timelines,
        "2026-01-26",
        base=_statute(statute_id=_AFFECTED),
        version_index_account=compiled.version_index_account,
    )
    degraded = materialize_pit_ex(
        compiled.timelines,
        "2026-01-26",
        base=_statute(statute_id=_AFFECTED),
        version_index_account=compiled.version_index_account,
        required_effect_influence_account=compiled.required_effect_influence_account,
    )
    assert clean.materialization_status == "materialized"
    assert degraded.materialization_status == "degraded_timeline_issues"
    assert any(issue.kind == "required_effect_influence_active" for issue in degraded.issues)
    assert clean.statute.body == degraded.statute.body


def test_influence_work_mismatch_refuses() -> None:
    account = _positive_account()
    compiled = compile_timelines_ex(
        _statute(statute_id=_AFFECTED),
        [],
        checked_transition_history_input=account,
    )
    with pytest.raises(ValueError, match="different affected works"):
        materialize_pit_ex(
            compiled.timelines,
            "2026-01-26",
            base=_statute(statute_id="2000/1"),
            version_index_account=compiled.version_index_account,
            required_effect_influence_account=compiled.required_effect_influence_account,
        )


def test_mismatched_work_compile_refuses_before_landing() -> None:
    with pytest.raises(ValueError, match="different affected works"):
        compile_timelines_ex(
            _statute(),
            [],
            checked_transition_history_input=_positive_account(),
        )


def test_influence_only_account_reaches_pit1_without_committed_landing() -> None:
    account = _account((_unresolved(),), ())
    compiled = compile_timelines_ex(
        _statute(statute_id=_AFFECTED),
        [],
        checked_transition_history_input=account,
    )
    history = _complete_history(compiled)
    influence = compiled.required_effect_influence_account
    assert history.contribution_count == 0
    assert influence is account.influence_account
    assert influence is not None
    assert influence.influence_count > 0
    pit = materialize_compiled_pit_ex(
        compiled,
        "2026-01-26",
        base=_statute(statute_id=_AFFECTED),
    )
    assert pit.materialization_status == "degraded_timeline_issues"
    assert any(issue.kind == "required_effect_influence_active" for issue in pit.issues)


def test_compiled_pit_join_refuses_mismatched_base() -> None:
    compiled = compile_timelines_ex(_statute(), [])
    with pytest.raises(ValueError, match="different works"):
        materialize_compiled_pit_ex(
            compiled,
            "2026-01-26",
            base=_statute(statute_id=_AFFECTED),
        )


def test_compiled_pit_join_refuses_non_result() -> None:
    with pytest.raises(TypeError, match="exact TimelineCompilationResult"):
        materialize_compiled_pit_ex(
            object(),  # ty: ignore[invalid-argument-type]
            "2026-01-26",
            base=_statute(),
        )


def test_compiled_pit_join_preserves_default_empty_influence() -> None:
    compiled = compile_timelines_ex(_statute(), [])
    pit = materialize_compiled_pit_ex(
        compiled,
        "2026-01-26",
        base=_statute(),
    )
    assert pit.materialization_status == "materialized"
    assert all(issue.kind != "required_effect_influence_active" for issue in pit.issues)


def test_compiled_pit_join_classifies_active_influence() -> None:
    account = _zero_output_account()
    compiled = compile_timelines_ex(
        _statute(statute_id=_AFFECTED),
        [],
        checked_transition_history_input=account,
    )
    pit = materialize_compiled_pit_ex(
        compiled,
        "2026-01-26",
        base=_statute(statute_id=_AFFECTED),
    )
    assert pit.materialization_status == "degraded_timeline_issues"
    assert any(issue.kind == "required_effect_influence_active" for issue in pit.issues)


def test_compiler_service_default_pit_stays_materialized() -> None:
    service = CompilerService(
        dossier=CompileDossier(
            bundle=CanonicalBundle(),
            finding_ledger=(),
            replay_mode="official_consolidation",
        )
    )
    pit = service.materialize_pit_ex(_statute(), "2026-01-26")
    assert pit.materialization_status == "materialized"
    assert all(issue.kind != "required_effect_influence_active" for issue in pit.issues)


def test_compiler_service_preserves_compile_produced_influence() -> None:
    account = _zero_output_account()
    service = CompilerService(
        dossier=CompileDossier(
            bundle=CanonicalBundle(),
            finding_ledger=(),
            replay_mode="official_consolidation",
        )
    )
    pit = service.materialize_pit_ex(
        _statute(statute_id=_AFFECTED),
        "2026-01-26",
        checked_transition_history_input=account,
    )
    assert pit.materialization_status == "degraded_timeline_issues"
    assert any(issue.kind == "required_effect_influence_active" for issue in pit.issues)


def _scope_wire(scope: ExactInfluenceScope | UnknownInfluenceScope) -> dict[str, JsonValue]:
    if type(scope) is ExactInfluenceScope:
        return {
            "kind": "exact",
            "write_region": [[kind, label] for kind, label in scope.write_region],
            "dependency_paths": list(scope.dependency_paths),
        }
    return {"kind": "unknown", "write_region": None, "dependency_paths": None}


def _activation_wire(
    activation: KnownEffectiveInstant | UnknownEffectiveInstant,
) -> dict[str, JsonValue]:
    if type(activation) is KnownEffectiveInstant:
        return {"kind": "known", "value": activation.value}
    return {"kind": "unknown", "value": None}


def _retained_unresolved_terminal_body(
    terminal: TimelineRequiredEffectUnresolvedInput,
) -> dict[str, JsonValue]:
    """Project one unresolved terminal into the v11 retained-influence body."""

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
        "scope": _scope_wire(terminal.scope),
        "activation": _activation_wire(terminal.activation),
        "reason_codes": list(terminal.reason_codes),
    }


def _retained_unresolved_influence_object(
    *,
    terminals: tuple[TimelineRequiredEffectUnresolvedInput, ...],
    source_history_input_account_root: str,
    influence_account_root: str | None = None,
    influence_count: int | None = None,
    profile_id: str = _PROFILE,
    affecting_work_id: str = _AFFECTING,
    source_account_roots_root: str | None = None,
    source_compilation_provenance_root: str | None = None,
) -> dict[str, JsonValue]:
    """Build reconstructible retained influence from exact unresolved terminals."""

    ordered = tuple(sorted(terminals, key=lambda item: item.terminal_root))
    influences = tuple(
        derive_timeline_required_effect_influence(terminal) for terminal in ordered
    )
    expected_root = timeline_identity_hash(
        {
            "schema": "timeline.required_effect_influence_account.internal.v1",
            "affected_work_id": ordered[0].affected_work_id,
            "influence_count": len(influences),
            "influence_roots": [item.influence_root for item in influences],
        }
    )
    if source_account_roots_root is None and source_compilation_provenance_root is None:
        source_account_roots_root = _roots().roots_root
    return {
        "schema": TIMELINE_CHECKED_HISTORY_ZERO_WAVE_RETAINED_INFLUENCE_SCHEMA,
        "influence_account_root": (
            expected_root if influence_account_root is None else influence_account_root
        ),
        "influence_count": (
            len(influences) if influence_count is None else influence_count
        ),
        "unresolved_terminals": [
            _retained_unresolved_terminal_body(terminal) for terminal in ordered
        ],
        "source_history_input_account_root": source_history_input_account_root,
        "profile_id": profile_id,
        "affecting_work_id": affecting_work_id,
        "source_account_roots_root": source_account_roots_root,
        "source_compilation_provenance_root": source_compilation_provenance_root,
    }


def _synthetic_zero_wave_influence_projection(
    *,
    terminals: tuple[TimelineRequiredEffectUnresolvedInput, ...],
    source_history_input_account_root: str,
    affected_work_id: str = _AFFECTED,
    retained_influence: dict[str, JsonValue] | None = None,
) -> dict[str, JsonValue]:
    """Build a self-rooted zero-wave composition projection with retained influence."""

    if not terminals and retained_influence is None:
        raise ValueError("zero-wave synthetic projection requires unresolved terminals")
    retained = retained_influence
    if retained is None:
        retained = _retained_unresolved_influence_object(
            terminals=terminals,
            source_history_input_account_root=source_history_input_account_root,
        )
    influence_account_root = retained["influence_account_root"]
    assert type(influence_account_root) is str
    base_snapshot_root = "sha256:" + ("11" * 32)
    source_run_root = "sha256:" + ("22" * 32)
    compiler_input_account_root = "sha256:" + ("33" * 32)
    base_value_root = "sha256:" + ("44" * 32)
    interval_preimage: dict[str, JsonValue] = {
        "schema": "timeline.history_composition_ordinary_interval.v1",
        "before_source_subject_root": None,
        "after_source_subject_root": None,
        "before_state_root": base_snapshot_root,
        "after_state_root": base_snapshot_root,
        "before_revision": 0,
        "after_revision": 0,
        "operation_occurrence_roots": [],
        "temporal_event_occurrence_roots": [],
        "migration_event_occurrence_roots": [],
    }
    interval_root = timeline_identity_hash(interval_preimage)
    selected_source_subject_root = timeline_identity_hash(
        {
            "schema": "timeline.history_composition_selected_source_population.v1",
            "affected_work_id": affected_work_id,
            "source_run_root": source_run_root,
            "source_subject_roots": [],
        }
    )
    expected_population_root = timeline_identity_hash(
        {
            "schema": "timeline.checked_history_composition_expected_population.v1",
            "affected_work_id": affected_work_id,
            "source_run_root": source_run_root,
            "compiler_input_account_root": compiler_input_account_root,
            "base_value_root": base_value_root,
            "base_snapshot_root": base_snapshot_root,
            "base_revision": 0,
            "final_snapshot_root": base_snapshot_root,
            "final_revision": 0,
            "selected_source_subject_root": selected_source_subject_root,
            "source_subject_roots": [],
            "ordinary_interval_roots": [interval_root],
            "influence_account_root": influence_account_root,
        }
    )
    composition_root = timeline_identity_hash(
        {
            "schema": "timeline.checked_history_composition.internal.v1",
            "expected_population_root": expected_population_root,
            "wave_execution_roots": [],
            "ordinary_interval_roots": [interval_root],
            "influence_account_root": influence_account_root,
        }
    )
    return {
        "schema": "timeline.checked_history_composition_output.v1",
        "composition_root": composition_root,
        "expected_population_root": expected_population_root,
        "affected_work_id": affected_work_id,
        "source_run_root": source_run_root,
        "compiler_input_account_root": compiler_input_account_root,
        "selected_source_subject_root": selected_source_subject_root,
        "base_value_root": base_value_root,
        "base_snapshot_root": base_snapshot_root,
        "base_revision": 0,
        "final_snapshot_root": base_snapshot_root,
        "final_revision": 0,
        "waves": [],
        "ordinary_intervals": [
            {
                "schema": "timeline.checked_history_composition_output_interval.v1",
                "before_source_subject_root": None,
                "after_source_subject_root": None,
                "before_state_root": base_snapshot_root,
                "after_state_root": base_snapshot_root,
                "before_revision": 0,
                "after_revision": 0,
                "operation_occurrence_roots": [],
                "temporal_event_occurrence_roots": [],
                "migration_event_occurrence_roots": [],
                "interval_root": interval_root,
            }
        ],
        "retained_unresolved_influence": retained,
    }


def _product_with_zero_wave_influence_profile(
    product: TimelineFrozenOutputProduct,
    projection: dict[str, JsonValue],
    *,
    account_schema: str = (
        TIMELINE_OUTPUT_ACCOUNT_ZERO_WAVE_INFLUENCE_COMPOSITION_ROOT_SCHEMA
    ),
    account_profile: str = (
        TIMELINE_OUTPUT_ACCOUNT_ZERO_WAVE_INFLUENCE_COMPOSITION_ROOT_PROFILE
    ),
    account_root_fn: Callable[[bytes], str] = (
        _timeline_output_account_zero_wave_influence_composition_root
    ),
) -> TimelineFrozenOutputProduct:
    """Relabel a zero-committed product as the zero-wave influence composition profile."""

    account_preimage = json.loads(product.output_account.canonical_preimage)
    assert type(account_preimage) is dict
    for key in (
        "checked_transition_history_input",
        "checked_history_zero_output_receipts",
        "checked_history_input_expectation_root",
        "contribution_zero_output_receipts",
        "contribution_version_index",
    ):
        account_preimage.pop(key, None)
    account_preimage["schema"] = account_schema
    account_preimage["profile"] = account_profile
    account_preimage["checked_transition_history_composition"] = projection
    account_preimage["checked_history_composition_expectation_root"] = (
        timeline_identity_hash(projection)
    )
    account_preimage_bytes = canonical_json_bytes(account_preimage)
    projection_bytes = canonical_json_bytes(projection)
    output_account = dataclasses.replace(
        product.output_account,
        canonical_preimage=account_preimage_bytes,
        checked_history_input_expectation=None,
        checked_history_composition_expectation=projection_bytes,
    )
    original_entry = product.root_inventory.output_account
    output_account_entry = dataclasses.replace(
        original_entry,
        schema=account_schema,
        profile=account_profile,
        canonical_preimage=account_preimage_bytes,
        baseline_root=account_root_fn(account_preimage_bytes),
    )
    root_inventory = dataclasses.replace(
        product.root_inventory,
        output_account=output_account_entry,
    )
    return dataclasses.replace(
        product,
        output_account=output_account,
        root_inventory=root_inventory,
    )


def _zero_wave_fixture() -> tuple[
    TimelineFrozenOutputProduct,
    dict[str, JsonValue],
    TimelineRequiredEffectUnresolvedInput,
    str,
]:
    terminal = _unresolved()
    checked_input = _account((terminal,), ())
    assert checked_input.source_account_roots is not None
    compiled = compile_timelines_ex(
        _statute(statute_id=_AFFECTED),
        [],
        checked_transition_history_input=checked_input,
    )
    product = _frozen_product(compiled)
    influence = compiled.required_effect_influence_account
    assert influence is not None and influence.influence_count > 0
    assert influence.influence_account_root == checked_input.influence_account.influence_account_root
    projection = _synthetic_zero_wave_influence_projection(
        terminals=(terminal,),
        source_history_input_account_root=checked_input.history_input_account_root,
        retained_influence=_retained_unresolved_influence_object(
            terminals=(terminal,),
            source_history_input_account_root=checked_input.history_input_account_root,
            profile_id=checked_input.profile_id,
            affecting_work_id=checked_input.affecting_work_id,
            source_account_roots_root=checked_input.source_account_roots.roots_root,
            source_compilation_provenance_root=None,
        ),
    )
    return product, projection, terminal, checked_input.history_input_account_root


def test_zero_wave_influence_output_account_root_and_inventory_round_trip() -> None:
    """The v11 paired schema/profile recomputes and inventory-accepts exactly."""

    product, projection, _terminal, _source_root = _zero_wave_fixture()
    zero_wave_product = _product_with_zero_wave_influence_profile(product, projection)
    entry = zero_wave_product.root_inventory.output_account
    assert entry.schema == (
        TIMELINE_OUTPUT_ACCOUNT_ZERO_WAVE_INFLUENCE_COMPOSITION_ROOT_SCHEMA
    )
    assert entry.profile == (
        TIMELINE_OUTPUT_ACCOUNT_ZERO_WAVE_INFLUENCE_COMPOSITION_ROOT_PROFILE
    )
    assert (
        _timeline_output_account_zero_wave_influence_composition_root(
            entry.canonical_preimage
        )
        == entry.baseline_root
    )
    TimelineOutputRootInventory(
        value_map=zero_wave_product.root_inventory.value_map,
        occurrence_mapping=zero_wave_product.root_inventory.occurrence_mapping,
        output_account=entry,
    )
    zero_verify = verify_timeline_frozen_output(zero_wave_product)
    assert type(zero_verify) is TimelineOutputVerificationAgreement
    binding = bind_checked_history_input_to_frozen_output(
        expectation=None,
        composition_expectation=canonical_json_bytes(projection),
        expected_composition_root=str(projection["composition_root"]),
        product=zero_wave_product,
        output_verification=zero_verify,
    )
    assert type(binding) is TimelineCheckedHistoryOutputBindingAgreement


def test_zero_wave_influence_profile_refuses_v8_v9_v10_mislabel() -> None:
    """Older composition/zero-only labels cannot carry the zero-wave grammar."""

    product, projection, _terminal, _source_root = _zero_wave_fixture()
    # Older composition profiles do not admit the v11 influence field; strip it
    # so the refuse lands on wave cardinality rather than closed-field mismatch.
    legacy_projection = dict(projection)
    del legacy_projection["retained_unresolved_influence"]

    multiwave_mislabeled = _product_with_zero_wave_influence_profile(
        product,
        legacy_projection,
        account_schema=TIMELINE_OUTPUT_ACCOUNT_COMPOSITION_ROOT_SCHEMA,
        account_profile=TIMELINE_OUTPUT_ACCOUNT_COMPOSITION_ROOT_PROFILE,
        account_root_fn=timeline_occurrence._timeline_output_account_composition_root,
    )
    multiwave_refusal = verify_timeline_frozen_output(multiwave_mislabeled)
    assert type(multiwave_refusal) is TimelineOutputVerificationDisagreement
    assert multiwave_refusal.code is (
        TimelineOutputVerificationDisagreementCode.OUTPUT_KEY
    )
    assert "at least two waves" in multiwave_refusal.detail

    singleton_mislabeled = _product_with_zero_wave_influence_profile(
        product,
        legacy_projection,
        account_schema=TIMELINE_OUTPUT_ACCOUNT_SINGLE_WAVE_COMPOSITION_ROOT_SCHEMA,
        account_profile=TIMELINE_OUTPUT_ACCOUNT_SINGLE_WAVE_COMPOSITION_ROOT_PROFILE,
        account_root_fn=(
            timeline_occurrence._timeline_output_account_single_wave_composition_root
        ),
    )
    singleton_refusal = verify_timeline_frozen_output(singleton_mislabeled)
    assert type(singleton_refusal) is TimelineOutputVerificationDisagreement
    assert singleton_refusal.code is (
        TimelineOutputVerificationDisagreementCode.OUTPUT_KEY
    )
    assert "exactly one wave" in singleton_refusal.detail

    new_grammar_under_v9 = _product_with_zero_wave_influence_profile(
        product,
        projection,
        account_schema=TIMELINE_OUTPUT_ACCOUNT_COMPOSITION_ROOT_SCHEMA,
        account_profile=TIMELINE_OUTPUT_ACCOUNT_COMPOSITION_ROOT_PROFILE,
        account_root_fn=timeline_occurrence._timeline_output_account_composition_root,
    )
    new_grammar_refusal = verify_timeline_frozen_output(new_grammar_under_v9)
    assert type(new_grammar_refusal) is TimelineOutputVerificationDisagreement
    assert "mapping fields" in new_grammar_refusal.detail

    valid_zero_wave = _product_with_zero_wave_influence_profile(product, projection)
    with pytest.raises(ValueError, match="schema/profile identity"):
        TimelineOutputRootInventory(
            value_map=valid_zero_wave.root_inventory.value_map,
            occurrence_mapping=valid_zero_wave.root_inventory.occurrence_mapping,
            output_account=dataclasses.replace(
                valid_zero_wave.root_inventory.output_account,
                profile=TIMELINE_OUTPUT_ACCOUNT_COMPOSITION_ROOT_PROFILE,
            ),
        )


def test_zero_wave_influence_profile_refuses_nonzero_wave_cardinality(
    request: pytest.FixtureRequest,
) -> None:
    """The v11 profile cannot be used to launder a successful checked wave."""

    fixture = cast(
        _SingleWaveCompositionFixture,
        request.getfixturevalue(single_wave_composition.__name__),
    )
    product = _compile_single_wave_composition(fixture).frozen_output_product
    assert product is not None
    projection_bytes = product.output_account.checked_history_composition_expectation
    assert type(projection_bytes) is bytes
    projection = json.loads(projection_bytes)
    assert type(projection) is dict
    terminal = _unresolved()
    checked_input = _account((terminal,), ())
    projection["retained_unresolved_influence"] = (
        _retained_unresolved_influence_object(
            terminals=(terminal,),
            source_history_input_account_root=checked_input.history_input_account_root,
        )
    )
    mislabeled = _frozen_product_with_composition_projection(
        product,
        projection,
        account_profile="single_wave_v10",
    )
    account_preimage = json.loads(mislabeled.output_account.canonical_preimage)
    assert type(account_preimage) is dict
    account_preimage["schema"] = (
        TIMELINE_OUTPUT_ACCOUNT_ZERO_WAVE_INFLUENCE_COMPOSITION_ROOT_SCHEMA
    )
    account_preimage["profile"] = (
        TIMELINE_OUTPUT_ACCOUNT_ZERO_WAVE_INFLUENCE_COMPOSITION_ROOT_PROFILE
    )
    account_preimage["checked_transition_history_composition"] = projection
    account_preimage["checked_history_composition_expectation_root"] = (
        timeline_identity_hash(projection)
    )
    account_bytes = canonical_json_bytes(account_preimage)
    projection_bytes = canonical_json_bytes(projection)
    output_account = dataclasses.replace(
        mislabeled.output_account,
        canonical_preimage=account_bytes,
        checked_history_composition_expectation=projection_bytes,
    )
    entry = dataclasses.replace(
        mislabeled.root_inventory.output_account,
        schema=TIMELINE_OUTPUT_ACCOUNT_ZERO_WAVE_INFLUENCE_COMPOSITION_ROOT_SCHEMA,
        profile=TIMELINE_OUTPUT_ACCOUNT_ZERO_WAVE_INFLUENCE_COMPOSITION_ROOT_PROFILE,
        canonical_preimage=account_bytes,
        baseline_root=_timeline_output_account_zero_wave_influence_composition_root(
            account_bytes
        ),
    )
    forged = dataclasses.replace(
        mislabeled,
        output_account=output_account,
        root_inventory=dataclasses.replace(
            mislabeled.root_inventory,
            output_account=entry,
        ),
    )
    refusal = verify_timeline_frozen_output(forged)
    assert type(refusal) is TimelineOutputVerificationDisagreement
    assert refusal.code is TimelineOutputVerificationDisagreementCode.OUTPUT_KEY
    assert "zero waves" in refusal.detail


def test_zero_wave_influence_profile_refuses_missing_retained_influence() -> None:
    """The v11 grammar cannot omit retained unresolved influence."""

    product, projection, _terminal, _source_root = _zero_wave_fixture()
    del projection["retained_unresolved_influence"]
    broken = _product_with_zero_wave_influence_profile(product, projection)
    refusal = verify_timeline_frozen_output(broken)
    assert type(refusal) is TimelineOutputVerificationDisagreement
    assert refusal.code is TimelineOutputVerificationDisagreementCode.OUTPUT_KEY
    assert refusal.path == "account.checked_transition_history_composition"
    assert "mapping fields" in refusal.detail


def test_zero_wave_influence_refuses_root_count_only_and_wrong_claims() -> None:
    """Opaque root/count assertions and coherent custody forgeries disagree."""

    product, honest_projection, terminal, source_root = _zero_wave_fixture()
    forged_root = "sha256:" + ("ab" * 32)

    # Sol falsifier: empty-contribution / no checked-history unresolved body,
    # labeled v11 with unrelated root/count=999.
    empty_compiled = compile_timelines_ex(_statute(statute_id=_AFFECTED), [])
    empty_product = _frozen_product(empty_compiled)
    assert empty_compiled.required_effect_influence_account is None
    root_count_only = {
        "schema": TIMELINE_CHECKED_HISTORY_ZERO_WAVE_RETAINED_INFLUENCE_SCHEMA,
        "influence_account_root": forged_root,
        "influence_count": 999,
    }
    forged_projection = _synthetic_zero_wave_influence_projection(
        terminals=(terminal,),
        source_history_input_account_root=source_root,
        retained_influence=root_count_only,
    )
    forged_product = _product_with_zero_wave_influence_profile(
        empty_product, forged_projection
    )
    forged_verify = verify_timeline_frozen_output(forged_product)
    assert type(forged_verify) is TimelineOutputVerificationDisagreement
    assert "mapping fields" in forged_verify.detail or "unresolved" in forged_verify.detail

    # Wrong root with honest bodies.
    wrong_root = _product_with_zero_wave_influence_profile(
        product,
        _synthetic_zero_wave_influence_projection(
            terminals=(terminal,),
            source_history_input_account_root=source_root,
            retained_influence=_retained_unresolved_influence_object(
                terminals=(terminal,),
                source_history_input_account_root=source_root,
                influence_account_root=forged_root,
            ),
        ),
    )
    wrong_root_verify = verify_timeline_frozen_output(wrong_root)
    assert type(wrong_root_verify) is TimelineOutputVerificationDisagreement
    assert wrong_root_verify.path.endswith("influence_account_root")

    # Wrong count with honest bodies.
    wrong_count = _product_with_zero_wave_influence_profile(
        product,
        _synthetic_zero_wave_influence_projection(
            terminals=(terminal,),
            source_history_input_account_root=source_root,
            retained_influence=_retained_unresolved_influence_object(
                terminals=(terminal,),
                source_history_input_account_root=source_root,
                influence_count=999,
            ),
        ),
    )
    wrong_count_verify = verify_timeline_frozen_output(wrong_count)
    assert type(wrong_count_verify) is TimelineOutputVerificationDisagreement
    assert wrong_count_verify.path.endswith("influence_count")

    # Omission of the unresolved population under fixed custody.
    omitted = dict(honest_projection["retained_unresolved_influence"])
    assert type(omitted) is dict
    omitted["unresolved_terminals"] = []
    omitted["influence_count"] = 1
    omitted_product = _product_with_zero_wave_influence_profile(
        product,
        _synthetic_zero_wave_influence_projection(
            terminals=(terminal,),
            source_history_input_account_root=source_root,
            retained_influence=omitted,
        ),
    )
    omitted_verify = verify_timeline_frozen_output(omitted_product)
    assert type(omitted_verify) is TimelineOutputVerificationDisagreement
    assert "unresolved" in omitted_verify.detail

    # Duplication of the same unresolved terminal under fixed custody.
    duplicated = _retained_unresolved_influence_object(
        terminals=(terminal,),
        source_history_input_account_root=source_root,
    )
    body = duplicated["unresolved_terminals"][0]
    duplicated["unresolved_terminals"] = [body, body]
    duplicated["influence_count"] = 2
    duplicated_product = _product_with_zero_wave_influence_profile(
        product,
        _synthetic_zero_wave_influence_projection(
            terminals=(terminal,),
            source_history_input_account_root=source_root,
            retained_influence=duplicated,
        ),
    )
    duplicated_verify = verify_timeline_frozen_output(duplicated_product)
    assert type(duplicated_verify) is TimelineOutputVerificationDisagreement
    # Same body twice shares both the terminal root and the input-unit key;
    # input-unit uniqueness refuses before root uniqueness.
    assert (
        "duplicate input unit" in duplicated_verify.detail
        or "unique" in duplicated_verify.detail
    )

    # Honest control still verifies and binds.
    honest_product = _product_with_zero_wave_influence_profile(product, honest_projection)
    honest_verify = verify_timeline_frozen_output(honest_product)
    assert type(honest_verify) is TimelineOutputVerificationAgreement
    honest_binding = bind_checked_history_input_to_frozen_output(
        expectation=None,
        composition_expectation=canonical_json_bytes(honest_projection),
        expected_composition_root=str(honest_projection["composition_root"]),
        product=honest_product,
        output_verification=honest_verify,
    )
    assert type(honest_binding) is TimelineCheckedHistoryOutputBindingAgreement


def test_zero_wave_binding_named_disagreement_for_malformed_retained_influence() -> None:
    """Binding refuses incomplete retained-influence mappings without KeyError."""

    product, projection, _terminal, _source_root = _zero_wave_fixture()
    honest_product = _product_with_zero_wave_influence_profile(product, projection)
    honest_verify = verify_timeline_frozen_output(honest_product)
    assert type(honest_verify) is TimelineOutputVerificationAgreement

    malformed = dict(projection)
    retained = dict(projection["retained_unresolved_influence"])
    del retained["influence_count"]
    malformed["retained_unresolved_influence"] = retained
    malformed_bytes = canonical_json_bytes(malformed)
    binding = bind_checked_history_input_to_frozen_output(
        expectation=None,
        composition_expectation=malformed_bytes,
        expected_composition_root=str(projection["composition_root"]),
        product=honest_product,
        output_verification=honest_verify,
    )
    assert type(binding) is TimelineCheckedHistoryOutputBindingDisagreement
    assert binding.code is (
        TimelineCheckedHistoryOutputBindingDisagreementCode.INPUT_OUTPUT_MISMATCH
    )
    assert "retained_unresolved_influence" in binding.path

    for missing_field in (
        "influence_account_root",
        "schema",
        "unresolved_terminals",
        "source_history_input_account_root",
        "profile_id",
        "affecting_work_id",
        "source_account_roots_root",
        "source_compilation_provenance_root",
    ):
        broken = dict(projection["retained_unresolved_influence"])
        del broken[missing_field]
        broken_projection = dict(projection)
        broken_projection["retained_unresolved_influence"] = broken
        result = bind_checked_history_input_to_frozen_output(
            expectation=None,
            composition_expectation=canonical_json_bytes(broken_projection),
            expected_composition_root=str(projection["composition_root"]),
            product=honest_product,
            output_verification=honest_verify,
        )
        assert type(result) is TimelineCheckedHistoryOutputBindingDisagreement
        assert "retained_unresolved_influence" in result.path

    boolean_count = dict(projection["retained_unresolved_influence"])
    boolean_count["influence_count"] = True
    boolean_projection = dict(projection)
    boolean_projection["retained_unresolved_influence"] = boolean_count
    boolean_binding = bind_checked_history_input_to_frozen_output(
        expectation=None,
        composition_expectation=canonical_json_bytes(boolean_projection),
        expected_composition_root=str(projection["composition_root"]),
        product=honest_product,
        output_verification=honest_verify,
    )
    assert type(boolean_binding) is TimelineCheckedHistoryOutputBindingDisagreement
    assert boolean_binding.path.endswith("influence_count")


def test_zero_wave_freezer_selects_v11_and_binds() -> None:
    """Real freezer selects v11 from zero waves + reconstructible retained influence."""

    terminal = _unresolved()
    checked_input = _account((terminal,), ())
    assert checked_input.source_account_roots is not None
    projection = _synthetic_zero_wave_influence_projection(
        terminals=(terminal,),
        source_history_input_account_root=checked_input.history_input_account_root,
        retained_influence=_retained_unresolved_influence_object(
            terminals=(terminal,),
            source_history_input_account_root=checked_input.history_input_account_root,
            profile_id=checked_input.profile_id,
            affecting_work_id=checked_input.affecting_work_id,
            source_account_roots_root=checked_input.source_account_roots.roots_root,
            source_compilation_provenance_root=None,
        ),
    )
    projection_bytes = canonical_json_bytes(projection)
    captured: dict[str, Any] = {}

    original_freeze = _freeze_timeline_output_product

    def capture_freeze(**kwargs: Any) -> TimelineFrozenOutputProduct:
        captured.update(kwargs)
        return original_freeze(**kwargs)

    original_finish = TimelineMapWorkspace.finish

    def finish_with_capture(self: TimelineMapWorkspace, *args: Any, **kwargs: Any):
        return original_finish(
            self,
            *args,
            _freeze_product=capture_freeze,
            **kwargs,
        )

    # Harvest ordinary freeze kwargs from an empty compile (no composition).
    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(TimelineMapWorkspace, "finish", finish_with_capture)
    try:
        compile_timelines_ex(_statute(statute_id=_AFFECTED), [])
    finally:
        monkeypatch.undo()
    assert captured
    freeze_kwargs: dict[str, Any] = dict(captured)
    freeze_kwargs["contribution_history_input_projection"] = None
    freeze_kwargs["contribution_zero_output_receipts"] = ()
    freeze_kwargs["contribution_history_composition_projection"] = projection
    freeze_kwargs["contribution_history_composition_expectation"] = projection_bytes

    product = _freeze_from_test_kwargs(**freeze_kwargs)
    entry = product.root_inventory.output_account
    assert entry.schema == (
        TIMELINE_OUTPUT_ACCOUNT_ZERO_WAVE_INFLUENCE_COMPOSITION_ROOT_SCHEMA
    )
    assert entry.profile == (
        TIMELINE_OUTPUT_ACCOUNT_ZERO_WAVE_INFLUENCE_COMPOSITION_ROOT_PROFILE
    )
    account = json.loads(entry.canonical_preimage)
    assert account["checked_transition_history_composition"]["waves"] == []
    assert len(account["checked_transition_history_composition"]["ordinary_intervals"]) == 1
    retained = account["checked_transition_history_composition"][
        "retained_unresolved_influence"
    ]
    assert retained == projection["retained_unresolved_influence"]
    verification = verify_timeline_frozen_output(product)
    assert type(verification) is TimelineOutputVerificationAgreement
    binding = bind_checked_history_input_to_frozen_output(
        expectation=None,
        composition_expectation=projection_bytes,
        expected_composition_root=str(projection["composition_root"]),
        product=product,
        output_verification=verification,
    )
    assert type(binding) is TimelineCheckedHistoryOutputBindingAgreement

    # Absent / nonpositive influence through the producer boundary.
    with pytest.raises(ValueError, match="retained unresolved influence"):
        _freeze_from_test_kwargs(
            **{
                **freeze_kwargs,
                "contribution_history_composition_projection": {
                    **projection,
                    "retained_unresolved_influence": None,
                },
            }
        )
    with pytest.raises(ValueError, match="positive retained influence count"):
        broken_retained = dict(projection["retained_unresolved_influence"])
        broken_retained["influence_count"] = 0
        _freeze_from_test_kwargs(
            **{
                **freeze_kwargs,
                "contribution_history_composition_projection": {
                    **projection,
                    "retained_unresolved_influence": broken_retained,
                },
                "contribution_history_composition_expectation": canonical_json_bytes(
                    {
                        **projection,
                        "retained_unresolved_influence": broken_retained,
                    }
                ),
            }
        )


def test_zero_wave_influence_refuses_source_history_custody_mismatch() -> None:
    """Retained terminals must reconstruct the claimed source-history account."""

    product, honest_projection, terminal, source_root = _zero_wave_fixture()
    second = _unresolved(tag="second")
    two_account = _account((terminal, second), ())
    one_account = _account((terminal,), ())
    assert two_account.source_account_roots is not None
    assert one_account.source_account_roots is not None
    assert two_account.history_input_account_root != one_account.history_input_account_root

    # Unrelated source-history root under otherwise honest retained bodies.
    substituted = _product_with_zero_wave_influence_profile(
        product,
        _synthetic_zero_wave_influence_projection(
            terminals=(terminal,),
            source_history_input_account_root="sha256:" + ("ab" * 32),
            retained_influence=_retained_unresolved_influence_object(
                terminals=(terminal,),
                source_history_input_account_root="sha256:" + ("ab" * 32),
                profile_id=one_account.profile_id,
                affecting_work_id=one_account.affecting_work_id,
                source_account_roots_root=one_account.source_account_roots.roots_root,
                source_compilation_provenance_root=None,
            ),
        ),
    )
    substituted_verify = verify_timeline_frozen_output(substituted)
    assert type(substituted_verify) is TimelineOutputVerificationDisagreement
    assert substituted_verify.path.endswith("source_history_input_account_root")

    # Two-terminal source account claimed while retaining one terminal.
    two_claimed_one_retained = _synthetic_zero_wave_influence_projection(
        terminals=(terminal,),
        source_history_input_account_root=two_account.history_input_account_root,
        retained_influence=_retained_unresolved_influence_object(
            terminals=(terminal,),
            source_history_input_account_root=two_account.history_input_account_root,
            profile_id=two_account.profile_id,
            affecting_work_id=two_account.affecting_work_id,
            source_account_roots_root=two_account.source_account_roots.roots_root,
            source_compilation_provenance_root=None,
        ),
    )
    two_one_product = _product_with_zero_wave_influence_profile(
        product, two_claimed_one_retained
    )
    two_one_verify = verify_timeline_frozen_output(two_one_product)
    assert type(two_one_verify) is TimelineOutputVerificationDisagreement
    assert two_one_verify.path.endswith("source_history_input_account_root")

    # One-terminal source account claimed while retaining two distinct terminals.
    two_retained = _synthetic_zero_wave_influence_projection(
        terminals=(terminal, second),
        source_history_input_account_root=one_account.history_input_account_root,
        retained_influence=_retained_unresolved_influence_object(
            terminals=(terminal, second),
            source_history_input_account_root=one_account.history_input_account_root,
            profile_id=one_account.profile_id,
            affecting_work_id=one_account.affecting_work_id,
            source_account_roots_root=one_account.source_account_roots.roots_root,
            source_compilation_provenance_root=None,
        ),
    )
    two_retained_product = _product_with_zero_wave_influence_profile(
        product, two_retained
    )
    two_retained_verify = verify_timeline_frozen_output(two_retained_product)
    assert type(two_retained_verify) is TimelineOutputVerificationDisagreement
    assert two_retained_verify.path.endswith("source_history_input_account_root")

    # Honest two-terminal control still verifies and binds.
    honest_two = _synthetic_zero_wave_influence_projection(
        terminals=(terminal, second),
        source_history_input_account_root=two_account.history_input_account_root,
        retained_influence=_retained_unresolved_influence_object(
            terminals=(terminal, second),
            source_history_input_account_root=two_account.history_input_account_root,
            profile_id=two_account.profile_id,
            affecting_work_id=two_account.affecting_work_id,
            source_account_roots_root=two_account.source_account_roots.roots_root,
            source_compilation_provenance_root=None,
        ),
    )
    honest_two_product = _product_with_zero_wave_influence_profile(product, honest_two)
    honest_two_verify = verify_timeline_frozen_output(honest_two_product)
    assert type(honest_two_verify) is TimelineOutputVerificationAgreement
    honest_two_binding = bind_checked_history_input_to_frozen_output(
        expectation=None,
        composition_expectation=canonical_json_bytes(honest_two),
        expected_composition_root=str(honest_two["composition_root"]),
        product=honest_two_product,
        output_verification=honest_two_verify,
    )
    assert type(honest_two_binding) is TimelineCheckedHistoryOutputBindingAgreement
    assert type(
        verify_timeline_frozen_output(
            _product_with_zero_wave_influence_profile(product, honest_projection)
        )
    ) is TimelineOutputVerificationAgreement
    assert source_root == one_account.history_input_account_root


def test_zero_wave_influence_refuses_forbidden_terminal_grammar() -> None:
    """Receiving grammar enforces canonical unresolved kind constraints."""

    product, _honest, terminal, _source_root = _zero_wave_fixture()
    checked_input = _account((terminal,), ())
    assert checked_input.source_account_roots is not None
    custody = {
        "profile_id": checked_input.profile_id,
        "affecting_work_id": checked_input.affecting_work_id,
        "source_account_roots_root": checked_input.source_account_roots.roots_root,
        "source_compilation_provenance_root": None,
    }

    def refuse(body: dict[str, JsonValue], *, path_suffix: str, detail_part: str) -> None:
        retained = _retained_unresolved_influence_object(
            terminals=(terminal,),
            source_history_input_account_root=checked_input.history_input_account_root,
            **cast(Any, custody),
        )
        retained["unresolved_terminals"] = [body]
        # Recompute influence from the forged body so refusal is grammar, not
        # an accidental root mismatch against an unrelated preimage.
        forged_terminal_root = timeline_identity_hash(
            {
                "schema": "timeline.history_input_terminal.internal.v1",
                "species": "required_effect_unresolved",
                "profile_id": body["profile_id"],
                "source_terminal_kind": body["source_terminal_kind"],
                "input_unit_ref": body["input_unit_ref"],
                "input_owner_ref": body["input_owner_ref"],
                "source_member_order": body["source_member_order"],
                "affected_work_id": body["affected_work_id"],
                "affecting_work_id": body["affecting_work_id"],
                "compiled_occurrence_root": body["compiled_occurrence_root"],
                "plan_member_ref": body["plan_member_ref"],
                "checked_transition_outcome_root": body[
                    "checked_transition_outcome_root"
                ],
                "outer_result_reason": body["outer_result_reason"],
                "upstream_unresolved_root": body["upstream_unresolved_root"],
                "scope": body["scope"],
                "activation": body["activation"],
                "reason_codes": body["reason_codes"],
            }
        )
        influence_root = timeline_identity_hash(
            {
                "schema": "timeline.required_effect_influence.internal.v1",
                "history_input_terminal_root": forged_terminal_root,
                "source_terminal_kind": body["source_terminal_kind"],
                "affected_work_id": body["affected_work_id"],
                "affecting_work_id": body["affecting_work_id"],
                "compiled_occurrence_root": body["compiled_occurrence_root"],
                "plan_member_ref": body["plan_member_ref"],
                "checked_transition_outcome_root": body[
                    "checked_transition_outcome_root"
                ],
                "upstream_unresolved_root": body["upstream_unresolved_root"],
                "scope": body["scope"],
                "activation": body["activation"],
                "reason_codes": body["reason_codes"],
                "discharge": "undischarged",
            }
        )
        retained["influence_account_root"] = timeline_identity_hash(
            {
                "schema": "timeline.required_effect_influence_account.internal.v1",
                "affected_work_id": body["affected_work_id"],
                "influence_count": 1,
                "influence_roots": [influence_root],
            }
        )
        retained["influence_count"] = 1
        # Source-history root is left as the honest one-terminal root so the
        # grammar refusal fires before or instead of a custody mismatch when
        # the forged body still happens to reconstruct the same account shape.
        projection = _synthetic_zero_wave_influence_projection(
            terminals=(terminal,),
            source_history_input_account_root=checked_input.history_input_account_root,
            retained_influence=retained,
        )
        forged_product = _product_with_zero_wave_influence_profile(product, projection)
        refusal = verify_timeline_frozen_output(forged_product)
        assert type(refusal) is TimelineOutputVerificationDisagreement
        assert refusal.path.endswith(path_suffix) or path_suffix in refusal.path
        assert detail_part in refusal.detail

    honest_body = _retained_unresolved_terminal_body(terminal)

    unknown_kind = dict(honest_body)
    unknown_kind["source_terminal_kind"] = "not_a_terminal_kind"
    refuse(unknown_kind, path_suffix="source_terminal_kind", detail_part="closed vocabulary")

    missing_plan = dict(honest_body)
    missing_plan["plan_member_ref"] = None
    refuse(missing_plan, path_suffix="plan_member_ref", detail_part="required")

    bad_scope_activation = dict(honest_body)
    bad_scope_activation["scope"] = {
        "kind": "unknown",
        "write_region": None,
        "dependency_paths": None,
    }
    bad_scope_activation["activation"] = {"kind": "unknown", "value": None}
    refuse(bad_scope_activation, path_suffix="scope.kind", detail_part="scope exactness")

    bad_dependencies = dict(honest_body)
    bad_dependencies["scope"] = {
        "kind": "exact",
        "write_region": [["section", "9"]],
        "dependency_paths": [123, {"bad": "path"}],
    }
    refuse(
        bad_dependencies,
        path_suffix="dependency_paths[0]",
        detail_part="exact string",
    )

    bad_date = dict(honest_body)
    bad_date["activation"] = {"kind": "known", "value": "definitely-not-a-date"}
    refuse(bad_date, path_suffix="activation.value", detail_part="YYYY-MM-DD")

    # Honest neighboring control remains green.
    honest_product = _product_with_zero_wave_influence_profile(
        product,
        _synthetic_zero_wave_influence_projection(
            terminals=(terminal,),
            source_history_input_account_root=checked_input.history_input_account_root,
            retained_influence=_retained_unresolved_influence_object(
                terminals=(terminal,),
                source_history_input_account_root=checked_input.history_input_account_root,
                **cast(Any, custody),
            ),
        ),
    )
    assert type(verify_timeline_frozen_output(honest_product)) is (
        TimelineOutputVerificationAgreement
    )


@pytest.mark.parametrize(
    "kind",
    (
        TimelineHistoryInputSourceTerminalKind.REPLACE_ATTEMPT_REJECTED,
        TimelineHistoryInputSourceTerminalKind.REPLACE_ATTEMPT_WITHHELD,
        TimelineHistoryInputSourceTerminalKind.REPLACE_ATTEMPT_UNAVAILABLE,
        TimelineHistoryInputSourceTerminalKind.REPLACE_ATTEMPT_CONTRADICTED,
        TimelineHistoryInputSourceTerminalKind.UNAVAILABLE_FIXED_DATE_FACT,
        TimelineHistoryInputSourceTerminalKind.CONTRADICTED_FIXED_DATE_FACT,
        TimelineHistoryInputSourceTerminalKind.INVALID_BOUNDARY_INPUT,
        TimelineHistoryInputSourceTerminalKind.W2B_INCLUDED_OCCURRENCE_WITHOUT_PRODUCED_PLAN,
        TimelineHistoryInputSourceTerminalKind.W2A_NON_POSITIVE_MEMBER,
        TimelineHistoryInputSourceTerminalKind.UNREADABLE_NON_POSITIVE_MEMBER_SLOT,
        TimelineHistoryInputSourceTerminalKind.W2A_UPSTREAM_RESIDUAL,
        TimelineHistoryInputSourceTerminalKind.UNREADABLE_UPSTREAM_RESIDUAL_SLOT,
        TimelineHistoryInputSourceTerminalKind.W2B_ACCOUNT_ONLY_CLOSURE_RESIDUAL,
        TimelineHistoryInputSourceTerminalKind.W2C_ACCOUNT_ONLY_TRANSITION_RESIDUAL,
    ),
)
def test_zero_wave_influence_accepts_canonical_unresolved_kinds(
    kind: TimelineHistoryInputSourceTerminalKind,
) -> None:
    """All checked-stage unresolved kinds reconstruct under the receiving grammar."""

    residual_kinds = {
        TimelineHistoryInputSourceTerminalKind.W2A_UPSTREAM_RESIDUAL,
        TimelineHistoryInputSourceTerminalKind.UNREADABLE_UPSTREAM_RESIDUAL_SLOT,
        TimelineHistoryInputSourceTerminalKind.W2B_ACCOUNT_ONLY_CLOSURE_RESIDUAL,
        TimelineHistoryInputSourceTerminalKind.W2C_ACCOUNT_ONLY_TRANSITION_RESIDUAL,
    }
    terminal = _unresolved(kind, tag=kind.value)
    if kind in residual_kinds:
        checked_input = _account((), (terminal,))
    else:
        checked_input = _account((terminal,), ())
    assert checked_input.source_account_roots is not None
    empty_compiled = compile_timelines_ex(_statute(statute_id=_AFFECTED), [])
    product = _frozen_product(empty_compiled)
    projection = _synthetic_zero_wave_influence_projection(
        terminals=(terminal,),
        source_history_input_account_root=checked_input.history_input_account_root,
        retained_influence=_retained_unresolved_influence_object(
            terminals=(terminal,),
            source_history_input_account_root=checked_input.history_input_account_root,
            profile_id=checked_input.profile_id,
            affecting_work_id=checked_input.affecting_work_id,
            source_account_roots_root=checked_input.source_account_roots.roots_root,
            source_compilation_provenance_root=None,
        ),
    )
    zero_wave_product = _product_with_zero_wave_influence_profile(product, projection)
    verification = verify_timeline_frozen_output(zero_wave_product)
    assert type(verification) is TimelineOutputVerificationAgreement
    binding = bind_checked_history_input_to_frozen_output(
        expectation=None,
        composition_expectation=canonical_json_bytes(projection),
        expected_composition_root=str(projection["composition_root"]),
        product=zero_wave_product,
        output_verification=verification,
    )
    assert type(binding) is TimelineCheckedHistoryOutputBindingAgreement


def test_zero_wave_influence_accepts_source_compilation_unresolved_kind() -> None:
    """Source-compilation unresolved terminals reconstruct with provenance custody."""

    kind = TimelineHistoryInputSourceTerminalKind.SOURCE_COMPILATION_UNIT_UNRESOLVED
    terminal = _unresolved(kind, tag="sourcecomp")
    provenance = _compilation_roots(terminal=terminal)
    checked_input = TimelineCheckedTransitionHistoryInputAccount.from_terminals(
        profile_id=_PROFILE,
        affecting_work_id=_AFFECTING,
        affected_work_id=_AFFECTED,
        member_terminals=(terminal,),
        account_residual_terminals=(),
        source_account_roots=None,
        source_compilation_provenance=provenance,
        schema=(
            _timeline_results_for_schema._TIMELINE_CHECKED_TRANSITION_HISTORY_INPUT_ACCOUNT_SCHEMA_V2
        ),
    )
    empty_compiled = compile_timelines_ex(_statute(statute_id=_AFFECTED), [])
    product = _frozen_product(empty_compiled)
    projection = _synthetic_zero_wave_influence_projection(
        terminals=(terminal,),
        source_history_input_account_root=checked_input.history_input_account_root,
        retained_influence=_retained_unresolved_influence_object(
            terminals=(terminal,),
            source_history_input_account_root=checked_input.history_input_account_root,
            profile_id=checked_input.profile_id,
            affecting_work_id=checked_input.affecting_work_id,
            source_account_roots_root=None,
            source_compilation_provenance_root=provenance.roots_root,
        ),
    )
    zero_wave_product = _product_with_zero_wave_influence_profile(product, projection)
    verification = verify_timeline_frozen_output(zero_wave_product)
    assert type(verification) is TimelineOutputVerificationAgreement
    binding = bind_checked_history_input_to_frozen_output(
        expectation=None,
        composition_expectation=canonical_json_bytes(projection),
        expected_composition_root=str(projection["composition_root"]),
        product=zero_wave_product,
        output_verification=verification,
    )
    assert type(binding) is TimelineCheckedHistoryOutputBindingAgreement


def test_typed_zero_wave_composition_compiles_freezes_and_verifies_v11() -> None:
    """Typed zero-wave composition reaches compile→freeze→verify under v11."""

    from lawvm.core.timeline_results import (
        TimelineHistoryCompositionOrdinaryInterval,
        timeline_checked_history_composition_output_projection,
    )

    kind = TimelineHistoryInputSourceTerminalKind.SOURCE_COMPILATION_UNIT_UNRESOLVED
    terminal = _unresolved(kind, tag="typedzw")
    provenance = _compilation_roots(terminal=terminal)
    retained = TimelineCheckedTransitionHistoryInputAccount.from_terminals(
        profile_id=_PROFILE,
        affecting_work_id=_AFFECTING,
        affected_work_id=_AFFECTED,
        member_terminals=(terminal,),
        account_residual_terminals=(),
        source_account_roots=None,
        source_compilation_provenance=provenance,
        schema=(
            _timeline_results_for_schema._TIMELINE_CHECKED_TRANSITION_HISTORY_INPUT_ACCOUNT_SCHEMA_V2
        ),
    )
    from lawvm.core.branch_authority import DEFAULT_ENACTED_CONTEXT

    base = _statute(statute_id=_AFFECTED)
    legacy = timeline_module._build_timeline_compilation_input_account(
        base,
        (),
        base_date="",
        base_enacted_date="",
        label_norm=None,
        label_normalization_policy_id=None,
        temporal_events=(),
        authority_context=DEFAULT_ENACTED_CONTEXT,
        authorizations=(),
        migration_events=(),
    )
    base_snapshot = legacy.base_root
    sole_interval = TimelineHistoryCompositionOrdinaryInterval(
        before_source_subject_root=None,
        after_source_subject_root=None,
        before_state_root=base_snapshot,
        after_state_root=base_snapshot,
        before_revision=0,
        after_revision=0,
        operation_occurrence_roots=(),
        temporal_event_occurrence_roots=(),
        migration_event_occurrence_roots=(),
    )
    source_run_root = timeline_identity_hash(
        {
            "schema": "timeline.checked_history_composition_source_run.v1",
            "selected_source_work_ids": [],
            "source_subject_roots": [],
        }
    )
    expected = TimelineCheckedHistoryCompositionExpectedPopulation(
        affected_work_id=_AFFECTED,
        source_run_root=source_run_root,
        compiler_input_account_root=legacy.account_root,
        base_value_root=legacy.base_root,
        base_snapshot_root=base_snapshot,
        base_revision=0,
        final_snapshot_root=base_snapshot,
        final_revision=0,
        waves=(),
        ordinary_intervals=(sole_interval,),
        retained_unresolved_influence_account=retained,
    )
    composition = TimelineCheckedHistoryComposition(
        expected_population=expected,
        waves=(),
        ordinary_intervals=(sole_interval,),
        retained_unresolved_influence_account=retained,
    )
    projection = timeline_checked_history_composition_output_projection(
        composition,
        expected_population=expected,
    )
    assert projection["waves"] == []
    assert "retained_unresolved_influence" in projection
    compiled = compile_timelines_ex(
        base,
        [],
        checked_history_composition=composition,
        checked_history_composition_expected_population=expected,
    )
    assert compiled.required_effect_influence_account is not None
    assert (
        compiled.required_effect_influence_account.influence_count
        == retained.influence_count
    )
    from lawvm.core.timeline_results import VerifiedTimelineCompilation

    verified = compiled.verified_compilation
    assert type(compiled) is TimelineCompilationResult
    assert type(verified) is VerifiedTimelineCompilation
    assert type(verified.history_binding) is TimelineCheckedHistoryOutputBindingAgreement
    assert compiled.finish_bundle is not None
    assert verified.timelines is compiled.finish_bundle.timelines
    assert verified.frozen_output_product is compiled.frozen_output_product
    assert (
        verified.required_effect_influence_account
        is compiled.required_effect_influence_account
    )
    assert compiled.frozen_output_product is not None
    product = compiled.frozen_output_product
    assert (
        product.root_inventory.output_account.schema
        == TIMELINE_OUTPUT_ACCOUNT_ZERO_WAVE_INFLUENCE_COMPOSITION_ROOT_SCHEMA
    )
    assert (
        product.root_inventory.output_account.profile
        == TIMELINE_OUTPUT_ACCOUNT_ZERO_WAVE_INFLUENCE_COMPOSITION_ROOT_PROFILE
    )
    verification = verify_timeline_frozen_output(product)
    assert type(verification) is TimelineOutputVerificationAgreement


def test_zero_wave_plural_retained_influence_reaches_v14_freeze_and_verify() -> None:
    """Two influence-only source accounts compose without inventing a wave."""

    from lawvm.core.branch_authority import DEFAULT_ENACTED_CONTEXT
    from lawvm.core.timeline_results import (
        TimelineCheckedHistoryZeroWaveRetainedInfluenceAccount,
        TimelineHistoryCompositionOrdinaryInterval,
        timeline_checked_history_composition_output_projection,
    )

    kind = TimelineHistoryInputSourceTerminalKind.SOURCE_COMPILATION_UNIT_UNRESOLVED
    affecting_a = _AFFECTING
    affecting_b = _AFFECTING + "-b"
    terminal_a = _unresolved(kind, tag="typedzw-pop-a")
    terminal_b = _unresolved(
        kind,
        tag="typedzw-pop-b",
        overrides={"affecting_work_id": affecting_b},
    )
    account_a = TimelineCheckedTransitionHistoryInputAccount.from_terminals(
        profile_id=_PROFILE,
        affecting_work_id=affecting_a,
        affected_work_id=_AFFECTED,
        member_terminals=(terminal_a,),
        account_residual_terminals=(),
        source_account_roots=None,
        source_compilation_provenance=_compilation_roots(terminal=terminal_a),
        schema=(
            _timeline_results_for_schema._TIMELINE_CHECKED_TRANSITION_HISTORY_INPUT_ACCOUNT_SCHEMA_V2
        ),
    )
    account_b = TimelineCheckedTransitionHistoryInputAccount.from_terminals(
        profile_id=_PROFILE,
        affecting_work_id=affecting_b,
        affected_work_id=_AFFECTED,
        member_terminals=(terminal_b,),
        account_residual_terminals=(),
        source_account_roots=None,
        source_compilation_provenance=_compilation_roots(
            terminal=terminal_b,
            affecting_work_id=affecting_b,
        ),
        schema=(
            _timeline_results_for_schema._TIMELINE_CHECKED_TRANSITION_HISTORY_INPUT_ACCOUNT_SCHEMA_V2
        ),
    )
    rows = (
        TimelineCheckedHistoryZeroWaveRetainedInfluenceAccount(
            source_work_id=affecting_a,
            source_slot_order=0,
            account=account_a,
        ),
        TimelineCheckedHistoryZeroWaveRetainedInfluenceAccount(
            source_work_id=affecting_b,
            source_slot_order=1,
            account=account_b,
        ),
    )
    base = _statute(statute_id=_AFFECTED)
    legacy = timeline_module._build_timeline_compilation_input_account(
        base,
        (),
        base_date="",
        base_enacted_date="",
        label_norm=None,
        label_normalization_policy_id=None,
        temporal_events=(),
        authority_context=DEFAULT_ENACTED_CONTEXT,
        authorizations=(),
        migration_events=(),
    )
    base_snapshot = legacy.base_root
    sole_interval = TimelineHistoryCompositionOrdinaryInterval(
        before_source_subject_root=None,
        after_source_subject_root=None,
        before_state_root=base_snapshot,
        after_state_root=base_snapshot,
        before_revision=0,
        after_revision=0,
        operation_occurrence_roots=(),
        temporal_event_occurrence_roots=(),
        migration_event_occurrence_roots=(),
    )
    source_run_root = timeline_identity_hash(
        {
            "schema": "timeline.checked_history_composition_source_run.v1",
            "selected_source_work_ids": [],
            "source_subject_roots": [],
        }
    )
    expected = TimelineCheckedHistoryCompositionExpectedPopulation(
        affected_work_id=_AFFECTED,
        source_run_root=source_run_root,
        compiler_input_account_root=legacy.account_root,
        base_value_root=legacy.base_root,
        base_snapshot_root=base_snapshot,
        base_revision=0,
        final_snapshot_root=base_snapshot,
        final_revision=0,
        waves=(),
        ordinary_intervals=(sole_interval,),
        retained_unresolved_influence_accounts=rows,
    )
    composition = TimelineCheckedHistoryComposition(
        expected_population=expected,
        waves=(),
        ordinary_intervals=(sole_interval,),
        retained_unresolved_influence_accounts=rows,
    )
    projection = timeline_checked_history_composition_output_projection(
        composition,
        expected_population=expected,
    )
    assert projection["schema"] == "timeline.checked_history_composition_output.v2"
    assert projection["waves"] == []
    population = projection["retained_unresolved_influences"]
    assert type(population) is dict
    assert len(population["rows"]) == 2
    compiled = compile_timelines_ex(
        base,
        [],
        checked_history_composition=composition,
        checked_history_composition_expected_population=expected,
    )
    assert compiled.required_effect_influence_account is not None
    assert compiled.required_effect_influence_account.influence_count == 2
    assert compiled.frozen_output_product is not None
    product = compiled.frozen_output_product
    assert (
        product.root_inventory.output_account.schema
        == timeline_occurrence.TIMELINE_OUTPUT_ACCOUNT_ZERO_WAVE_INFLUENCE_POPULATION_ROOT_SCHEMA
    )
    assert (
        product.root_inventory.output_account.profile
        == timeline_occurrence.TIMELINE_OUTPUT_ACCOUNT_ZERO_WAVE_INFLUENCE_POPULATION_ROOT_PROFILE
    )
    verification = verify_timeline_frozen_output(product)
    assert type(verification) is TimelineOutputVerificationAgreement


def test_zero_wave_plural_retained_influence_refuses_reversed_slot_order() -> None:
    from lawvm.core.timeline_results import (
        TimelineCheckedHistoryZeroWaveRetainedInfluenceAccount,
        _validate_zero_wave_retained_influence_population,
    )

    kind = TimelineHistoryInputSourceTerminalKind.SOURCE_COMPILATION_UNIT_UNRESOLVED
    affecting_a = _AFFECTING
    affecting_b = _AFFECTING + "-b"
    terminal_a = _unresolved(kind, tag="typedzw-order-a")
    terminal_b = _unresolved(
        kind,
        tag="typedzw-order-b",
        overrides={"affecting_work_id": affecting_b},
    )
    account_a = TimelineCheckedTransitionHistoryInputAccount.from_terminals(
        profile_id=_PROFILE,
        affecting_work_id=affecting_a,
        affected_work_id=_AFFECTED,
        member_terminals=(terminal_a,),
        account_residual_terminals=(),
        source_account_roots=None,
        source_compilation_provenance=_compilation_roots(terminal=terminal_a),
        schema=(
            _timeline_results_for_schema._TIMELINE_CHECKED_TRANSITION_HISTORY_INPUT_ACCOUNT_SCHEMA_V2
        ),
    )
    account_b = TimelineCheckedTransitionHistoryInputAccount.from_terminals(
        profile_id=_PROFILE,
        affecting_work_id=affecting_b,
        affected_work_id=_AFFECTED,
        member_terminals=(terminal_b,),
        account_residual_terminals=(),
        source_account_roots=None,
        source_compilation_provenance=_compilation_roots(
            terminal=terminal_b,
            affecting_work_id=affecting_b,
        ),
        schema=(
            _timeline_results_for_schema._TIMELINE_CHECKED_TRANSITION_HISTORY_INPUT_ACCOUNT_SCHEMA_V2
        ),
    )
    with pytest.raises(ValueError, match="slot order"):
        _validate_zero_wave_retained_influence_population(
            (
                TimelineCheckedHistoryZeroWaveRetainedInfluenceAccount(
                    source_work_id=affecting_a,
                    source_slot_order=1,
                    account=account_a,
                ),
                TimelineCheckedHistoryZeroWaveRetainedInfluenceAccount(
                    source_work_id=affecting_b,
                    source_slot_order=0,
                    account=account_b,
                ),
            ),
            affected_work_id=_AFFECTED,
        )


def test_zero_wave_locally_unchanged_interval_disagrees_when_revision_leaves_base_final_pair() -> None:
    """A zero-wave interval equal to its expectation still must join base and final."""

    from lawvm.core.branch_authority import DEFAULT_ENACTED_CONTEXT
    from lawvm.core.timeline_results import (
        TimelineCheckedHistoryCompositionAgreement,
        TimelineCheckedHistoryCompositionDisagreement,
        TimelineCheckedHistoryCompositionDisagreementCode,
        TimelineHistoryCompositionOrdinaryInterval,
        check_timeline_checked_history_composition,
    )

    kind = TimelineHistoryInputSourceTerminalKind.SOURCE_COMPILATION_UNIT_UNRESOLVED
    terminal = _unresolved(kind, tag="typedzw-endpoint")
    provenance = _compilation_roots(terminal=terminal)
    retained = TimelineCheckedTransitionHistoryInputAccount.from_terminals(
        profile_id=_PROFILE,
        affecting_work_id=_AFFECTING,
        affected_work_id=_AFFECTED,
        member_terminals=(terminal,),
        account_residual_terminals=(),
        source_account_roots=None,
        source_compilation_provenance=provenance,
        schema=(
            _timeline_results_for_schema._TIMELINE_CHECKED_TRANSITION_HISTORY_INPUT_ACCOUNT_SCHEMA_V2
        ),
    )
    base = _statute(statute_id=_AFFECTED)
    legacy = timeline_module._build_timeline_compilation_input_account(
        base,
        (),
        base_date="",
        base_enacted_date="",
        label_norm=None,
        label_normalization_policy_id=None,
        temporal_events=(),
        authority_context=DEFAULT_ENACTED_CONTEXT,
        authorizations=(),
        migration_events=(),
    )
    base_snapshot = legacy.base_root
    source_run_root = timeline_identity_hash(
        {
            "schema": "timeline.checked_history_composition_source_run.v1",
            "selected_source_work_ids": [],
            "source_subject_roots": [],
        }
    )

    def population(
        interval: TimelineHistoryCompositionOrdinaryInterval,
    ) -> tuple[
        TimelineCheckedHistoryComposition,
        TimelineCheckedHistoryCompositionExpectedPopulation,
    ]:
        expected = TimelineCheckedHistoryCompositionExpectedPopulation(
            affected_work_id=_AFFECTED,
            source_run_root=source_run_root,
            compiler_input_account_root=legacy.account_root,
            base_value_root=legacy.base_root,
            base_snapshot_root=base_snapshot,
            base_revision=0,
            final_snapshot_root=base_snapshot,
            final_revision=0,
            waves=(),
            ordinary_intervals=(interval,),
            retained_unresolved_influence_account=retained,
        )
        composition = TimelineCheckedHistoryComposition(
            expected_population=expected,
            waves=(),
            ordinary_intervals=(interval,),
            retained_unresolved_influence_account=retained,
        )
        return composition, expected

    honest_interval = TimelineHistoryCompositionOrdinaryInterval(
        before_source_subject_root=None,
        after_source_subject_root=None,
        before_state_root=base_snapshot,
        after_state_root=base_snapshot,
        before_revision=0,
        after_revision=0,
        operation_occurrence_roots=(),
        temporal_event_occurrence_roots=(),
        migration_event_occurrence_roots=(),
    )
    honest_composition, honest_expected = population(honest_interval)
    honest = check_timeline_checked_history_composition(
        honest_composition,
        expected_population=honest_expected,
    )
    assert type(honest) is TimelineCheckedHistoryCompositionAgreement

    shifted_interval = TimelineHistoryCompositionOrdinaryInterval(
        before_source_subject_root=None,
        after_source_subject_root=None,
        before_state_root=base_snapshot,
        after_state_root=base_snapshot,
        before_revision=1,
        after_revision=1,
        operation_occurrence_roots=(),
        temporal_event_occurrence_roots=(),
        migration_event_occurrence_roots=(),
    )
    shifted_composition, shifted_expected = population(shifted_interval)
    assert shifted_composition.ordinary_intervals == shifted_expected.ordinary_intervals
    assert shifted_interval.before_state_root == shifted_expected.base_snapshot_root
    assert shifted_interval.after_state_root == shifted_expected.final_snapshot_root
    assert shifted_interval.before_revision != shifted_expected.base_revision
    refused = check_timeline_checked_history_composition(
        shifted_composition,
        expected_population=shifted_expected,
    )
    assert type(refused) is TimelineCheckedHistoryCompositionDisagreement
    assert refused.code is TimelineCheckedHistoryCompositionDisagreementCode.ORDINARY_INTERVAL
    assert refused.path == "ordinary_intervals[0]"


def _forged_unresolved_only_source_history_root(
    terminals: tuple[TimelineRequiredEffectUnresolvedInput, ...],
    *,
    source_account_roots_root: str,
    profile_id: str = _PROFILE,
    affecting_work_id: str = _AFFECTING,
    affected_work_id: str = _AFFECTED,
) -> str:
    """Reconstruct the source-history root a broken reader would accept.

    Used only to build the duplicate-input-unit adversarial projection with
    coherent influence and account hashes — the same shape sol exercised.
    """

    residual_kinds = {
        "w2a_upstream_residual",
        "unreadable_upstream_residual_slot",
        "w2b_account_only_closure_residual",
        "w2c_account_only_transition_residual",
    }

    def encoding_key(
        terminal: TimelineRequiredEffectUnresolvedInput,
    ) -> tuple[int, int, str, str]:
        order = terminal.source_member_order
        return (
            1 if order is None else 0,
            0 if order is None else order,
            terminal.source_terminal_kind.value,
            terminal.terminal_root,
        )

    influence_ordered = tuple(sorted(terminals, key=lambda item: item.terminal_root))
    influences = tuple(
        derive_timeline_required_effect_influence(terminal)
        for terminal in influence_ordered
    )
    influence_account_root = timeline_identity_hash(
        {
            "schema": "timeline.required_effect_influence_account.internal.v1",
            "affected_work_id": affected_work_id,
            "influence_count": len(influences),
            "influence_roots": [item.influence_root for item in influences],
        }
    )
    encoding_ordered = tuple(sorted(terminals, key=encoding_key))
    member_roots = [
        terminal.terminal_root
        for terminal in encoding_ordered
        if terminal.source_terminal_kind.value not in residual_kinds
    ]
    residual_roots = [
        terminal.terminal_root
        for terminal in encoding_ordered
        if terminal.source_terminal_kind.value in residual_kinds
    ]

    def population_root(stage: str, roots: list[str]) -> str:
        return timeline_identity_hash(
            {
                "schema": "timeline.history_input_terminal_population.internal.v1",
                "stage": stage,
                "count": len(roots),
                "terminal_roots": roots,
            }
        )

    return timeline_identity_hash(
        {
            "schema": "timeline.checked_transition_history_input_account.internal.v1",
            "profile_id": profile_id,
            "affecting_work_id": affecting_work_id,
            "affected_work_id": affected_work_id,
            "member_terminal_count": len(member_roots),
            "account_residual_terminal_count": len(residual_roots),
            "committed_version_terminal_count": 0,
            "benign_no_write_terminal_count": 0,
            "proved_exclusion_terminal_count": 0,
            "unresolved_required_effect_terminal_count": len(terminals),
            "invalid_or_unreadable_terminal_count": 0,
            "member_terminal_population_root": population_root("member", member_roots),
            "account_residual_terminal_population_root": population_root(
                "account_residual", residual_roots
            ),
            "contribution_occurrence_roots": [],
            "influence_account_root": influence_account_root,
            "source_account_roots_root": source_account_roots_root,
        }
    )


def _freeze_zero_wave_composition_projection(
    projection: dict[str, JsonValue],
) -> TimelineFrozenOutputProduct:
    """Drive the real freezer selection path for one zero-wave projection."""

    projection_bytes = canonical_json_bytes(projection)
    captured: dict[str, Any] = {}
    original_freeze = _freeze_timeline_output_product

    def capture_freeze(**kwargs: Any) -> TimelineFrozenOutputProduct:
        captured.update(kwargs)
        return original_freeze(**kwargs)

    original_finish = TimelineMapWorkspace.finish

    def finish_with_capture(
        self: TimelineMapWorkspace, *args: Any, **kwargs: Any
    ):
        return original_finish(
            self,
            *args,
            _freeze_product=capture_freeze,
            **kwargs,
        )

    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(TimelineMapWorkspace, "finish", finish_with_capture)
    try:
        compile_timelines_ex(_statute(statute_id=_AFFECTED), [])
    finally:
        monkeypatch.undo()
    assert captured
    freeze_kwargs: dict[str, Any] = dict(captured)
    freeze_kwargs["contribution_history_input_projection"] = None
    freeze_kwargs["contribution_zero_output_receipts"] = ()
    freeze_kwargs["contribution_history_composition_projection"] = projection
    freeze_kwargs["contribution_history_composition_expectation"] = projection_bytes
    return _freeze_from_test_kwargs(**freeze_kwargs)


def test_zero_wave_influence_refuses_duplicate_input_unit_terminals() -> None:
    """Distinct roots for one input unit must disagree before account reconstruction.

    Canonical TimelineCheckedTransitionHistoryInputAccount rejects the same
    population. A coherently hashed retained-influence forgery must not verify
    or bind through the real freezer.
    """

    terminal = _unresolved()
    assert (
        terminal.source_terminal_kind
        is TimelineHistoryInputSourceTerminalKind.REPLACE_ATTEMPT_REJECTED
    )
    same_unit_other_reason = dataclasses.replace(
        terminal,
        reason_codes=(terminal.reason_codes[0], "extra_witness_reason"),
    )
    assert same_unit_other_reason.terminal_root != terminal.terminal_root
    assert same_unit_other_reason.input_unit_ref == terminal.input_unit_ref
    assert same_unit_other_reason.input_owner_ref == terminal.input_owner_ref
    assert (
        same_unit_other_reason.source_terminal_kind == terminal.source_terminal_kind
    )
    with pytest.raises(ValueError, match="duplicate input unit"):
        _account((terminal, same_unit_other_reason), ())

    source_roots = _roots()
    forged_source_root = _forged_unresolved_only_source_history_root(
        (terminal, same_unit_other_reason),
        source_account_roots_root=source_roots.roots_root,
    )
    forged_projection = _synthetic_zero_wave_influence_projection(
        terminals=(terminal, same_unit_other_reason),
        source_history_input_account_root=forged_source_root,
        retained_influence=_retained_unresolved_influence_object(
            terminals=(terminal, same_unit_other_reason),
            source_history_input_account_root=forged_source_root,
            profile_id=_PROFILE,
            affecting_work_id=_AFFECTING,
            source_account_roots_root=source_roots.roots_root,
            source_compilation_provenance_root=None,
        ),
    )
    forged_product = _freeze_zero_wave_composition_projection(forged_projection)
    forged_verify = verify_timeline_frozen_output(forged_product)
    assert type(forged_verify) is TimelineOutputVerificationDisagreement
    assert "unresolved_terminals" in forged_verify.path
    assert "duplicate input unit" in forged_verify.detail
    # Binding requires a verification agreement; disagreement cannot green-wash.
    with pytest.raises(TypeError, match="product verification agreement"):
        bind_checked_history_input_to_frozen_output(
            expectation=None,
            composition_expectation=canonical_json_bytes(forged_projection),
            expected_composition_root=str(forged_projection["composition_root"]),
            product=forged_product,
            output_verification=cast(
                TimelineOutputVerificationAgreement, forged_verify
            ),
        )

    # Distinct-unit positive control still verifies and binds through freezer.
    second = _unresolved(tag="second")
    distinct_account = _account((terminal, second), ())
    assert distinct_account.source_account_roots is not None
    honest_projection = _synthetic_zero_wave_influence_projection(
        terminals=(terminal, second),
        source_history_input_account_root=distinct_account.history_input_account_root,
        retained_influence=_retained_unresolved_influence_object(
            terminals=(terminal, second),
            source_history_input_account_root=(
                distinct_account.history_input_account_root
            ),
            profile_id=distinct_account.profile_id,
            affecting_work_id=distinct_account.affecting_work_id,
            source_account_roots_root=distinct_account.source_account_roots.roots_root,
            source_compilation_provenance_root=None,
        ),
    )
    honest_product = _freeze_zero_wave_composition_projection(honest_projection)
    honest_verify = verify_timeline_frozen_output(honest_product)
    assert type(honest_verify) is TimelineOutputVerificationAgreement
    honest_binding = bind_checked_history_input_to_frozen_output(
        expectation=None,
        composition_expectation=canonical_json_bytes(honest_projection),
        expected_composition_root=str(honest_projection["composition_root"]),
        product=honest_product,
        output_verification=honest_verify,
    )
    assert type(honest_binding) is TimelineCheckedHistoryOutputBindingAgreement


def test_zero_wave_influence_accepts_nonblank_dependency_text_with_whitespace() -> None:
    """Receiving grammar matches ExactInfluenceScope nonblank dependency text."""

    dependency = " upstream dependency "
    terminal = _unresolved(
        overrides={
            "scope": ExactInfluenceScope(
                write_region=(("section", "9"),),
                dependency_paths=(dependency,),
            )
        }
    )
    checked_input = _account((terminal,), ())
    assert checked_input.source_account_roots is not None
    body = _retained_unresolved_terminal_body(terminal)
    assert body["scope"]["dependency_paths"] == [dependency]
    projection = _synthetic_zero_wave_influence_projection(
        terminals=(terminal,),
        source_history_input_account_root=checked_input.history_input_account_root,
        retained_influence=_retained_unresolved_influence_object(
            terminals=(terminal,),
            source_history_input_account_root=checked_input.history_input_account_root,
            profile_id=checked_input.profile_id,
            affecting_work_id=checked_input.affecting_work_id,
            source_account_roots_root=checked_input.source_account_roots.roots_root,
            source_compilation_provenance_root=None,
        ),
    )
    product = _freeze_zero_wave_composition_projection(projection)
    verification = verify_timeline_frozen_output(product)
    assert type(verification) is TimelineOutputVerificationAgreement
    binding = bind_checked_history_input_to_frozen_output(
        expectation=None,
        composition_expectation=canonical_json_bytes(projection),
        expected_composition_root=str(projection["composition_root"]),
        product=product,
        output_verification=verification,
    )
    assert type(binding) is TimelineCheckedHistoryOutputBindingAgreement

    # Blank-only dependency still refuses (owner ExactInfluenceScope contract).
    blank_body = dict(body)
    blank_body["scope"] = {
        "kind": "exact",
        "write_region": [["section", "9"]],
        "dependency_paths": ["   "],
    }
    blank_terminal_root = timeline_identity_hash(
        {
            "schema": "timeline.history_input_terminal.internal.v1",
            "species": "required_effect_unresolved",
            "profile_id": blank_body["profile_id"],
            "source_terminal_kind": blank_body["source_terminal_kind"],
            "input_unit_ref": blank_body["input_unit_ref"],
            "input_owner_ref": blank_body["input_owner_ref"],
            "source_member_order": blank_body["source_member_order"],
            "affected_work_id": blank_body["affected_work_id"],
            "affecting_work_id": blank_body["affecting_work_id"],
            "compiled_occurrence_root": blank_body["compiled_occurrence_root"],
            "plan_member_ref": blank_body["plan_member_ref"],
            "checked_transition_outcome_root": blank_body[
                "checked_transition_outcome_root"
            ],
            "outer_result_reason": blank_body["outer_result_reason"],
            "upstream_unresolved_root": blank_body["upstream_unresolved_root"],
            "scope": blank_body["scope"],
            "activation": blank_body["activation"],
            "reason_codes": blank_body["reason_codes"],
        }
    )
    blank_influence_root = timeline_identity_hash(
        {
            "schema": "timeline.required_effect_influence.internal.v1",
            "history_input_terminal_root": blank_terminal_root,
            "source_terminal_kind": blank_body["source_terminal_kind"],
            "affected_work_id": blank_body["affected_work_id"],
            "affecting_work_id": blank_body["affecting_work_id"],
            "compiled_occurrence_root": blank_body["compiled_occurrence_root"],
            "plan_member_ref": blank_body["plan_member_ref"],
            "checked_transition_outcome_root": blank_body[
                "checked_transition_outcome_root"
            ],
            "upstream_unresolved_root": blank_body["upstream_unresolved_root"],
            "scope": blank_body["scope"],
            "activation": blank_body["activation"],
            "reason_codes": blank_body["reason_codes"],
            "discharge": "undischarged",
        }
    )
    blank_retained = _retained_unresolved_influence_object(
        terminals=(terminal,),
        source_history_input_account_root=checked_input.history_input_account_root,
        profile_id=checked_input.profile_id,
        affecting_work_id=checked_input.affecting_work_id,
        source_account_roots_root=checked_input.source_account_roots.roots_root,
        source_compilation_provenance_root=None,
    )
    blank_retained["unresolved_terminals"] = [blank_body]
    blank_retained["influence_count"] = 1
    blank_retained["influence_account_root"] = timeline_identity_hash(
        {
            "schema": "timeline.required_effect_influence_account.internal.v1",
            "affected_work_id": blank_body["affected_work_id"],
            "influence_count": 1,
            "influence_roots": [blank_influence_root],
        }
    )
    blank_projection = _synthetic_zero_wave_influence_projection(
        terminals=(terminal,),
        source_history_input_account_root=checked_input.history_input_account_root,
        retained_influence=blank_retained,
    )
    blank_product = _product_with_zero_wave_influence_profile(product, blank_projection)
    blank_verify = verify_timeline_frozen_output(blank_product)
    assert type(blank_verify) is TimelineOutputVerificationDisagreement
    assert "dependency_paths[0]" in blank_verify.path
    assert "non-blank" in blank_verify.detail


_COMPOSITION_OUTPUT_FIELDS = frozenset(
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


def _source_compilation_negative_account(
    *,
    tag: str,
    affecting_work_id: str,
    affected_work_id: str,
) -> TimelineCheckedTransitionHistoryInputAccount:
    unresolved = _unresolved(
        TimelineHistoryInputSourceTerminalKind.SOURCE_COMPILATION_UNIT_UNRESOLVED,
        tag=tag,
        overrides={
            "affected_work_id": affected_work_id,
            "affecting_work_id": affecting_work_id,
        },
    )
    return TimelineCheckedTransitionHistoryInputAccount.from_terminals(
        profile_id=unresolved.profile_id,
        affecting_work_id=affecting_work_id,
        affected_work_id=affected_work_id,
        member_terminals=(unresolved,),
        account_residual_terminals=(),
        source_account_roots=None,
        source_compilation_provenance=_compilation_roots(
            terminal=unresolved,
            affecting_work_id=affecting_work_id,
            affected_work_id=affected_work_id,
        ),
        schema=(
            _timeline_results_for_schema._TIMELINE_CHECKED_TRANSITION_HISTORY_INPUT_ACCOUNT_SCHEMA_V2
        ),
    )


def _unchanged_checked_wave(
    *,
    tag: str,
    affecting_work_id: str,
    effective_date: str,
    state_root: str,
) -> tuple[
    TimelineHistoryCompositionExpectedWave,
    TimelineHistoryCompositionWaveEvidence,
]:
    from lawvm.core.timeline_results import (
        TimelineCompositionConsumerDisposition,
        TimelineCompositionMemberDisposition,
        TimelineHistoryCompositionExpectedWave,
        TimelineHistoryCompositionMemberEvidence,
        TimelineHistoryCompositionWaveEvidence,
    )

    terminal = _unresolved(
        TimelineHistoryInputSourceTerminalKind.W2A_NON_POSITIVE_MEMBER,
        tag=tag,
        overrides={
            "affecting_work_id": affecting_work_id,
            "affected_work_id": _AFFECTED,
        },
    )
    account = TimelineCheckedTransitionHistoryInputAccount.from_terminals(
        profile_id=terminal.profile_id,
        affecting_work_id=affecting_work_id,
        affected_work_id=_AFFECTED,
        member_terminals=(terminal,),
        account_residual_terminals=(),
        source_account_roots=_roots(),
    )
    source_roots = account.source_account_roots
    assert source_roots is not None and source_roots.checked_disposition_root is not None
    expected_wave = TimelineHistoryCompositionExpectedWave(
        affecting_work_id=affecting_work_id,
        affected_work_id=_AFFECTED,
        checked_input_account_root=source_roots.checked_input_account_root,
        checked_closure_root=source_roots.checked_closure_root,
        checked_plan_account_root=source_roots.checked_plan_account_root,
        plan_value_root=source_roots.plan_value_root,
        effective_date=effective_date,
        source_member_refs=(terminal.input_unit_ref,),
        unpositioned_source_member_refs=(),
        account_residual_refs=(),
        plan_member_refs=(),
        plan_member_source_refs=(),
    )
    member = TimelineHistoryCompositionMemberEvidence(
        source_terminal_kind=terminal.source_terminal_kind,
        input_unit_ref=terminal.input_unit_ref,
        input_owner_ref=terminal.input_owner_ref,
        source_member_order=terminal.source_member_order,
        terminal_root=terminal.terminal_root,
        plan_member_ref=None,
        checked_transition_outcome_root=None,
        disposition=TimelineCompositionMemberDisposition.NOT_ATTEMPTED,
        sequence_index=None,
        private_before_state_root=None,
        private_after_state_root=None,
        private_pre_attempt_revision=None,
    )
    wave = TimelineHistoryCompositionWaveEvidence(
        source_subject_root=expected_wave.source_subject_root,
        account=account,
        process_pre_state_root=state_root,
        process_pre_revision=0,
        process_post_state_root=state_root,
        process_post_revision=0,
        consumer_disposition=TimelineCompositionConsumerDisposition.INSTALLED_UNCHANGED,
        consumer_result_root=source_roots.checked_disposition_root,
        members=(member,),
    )
    return expected_wave, wave


def _compile_checked_waves(
    waves: tuple[
        tuple[
            TimelineHistoryCompositionExpectedWave,
            TimelineHistoryCompositionWaveEvidence,
        ],
        ...,
    ],
    *,
    sibling: TimelineCheckedHistorySiblingSourceNegative | None = None,
) -> tuple[
    TimelineCompilationResult,
    TimelineCheckedHistoryComposition,
    dict[str, JsonValue],
]:
    from lawvm.core.branch_authority import DEFAULT_ENACTED_CONTEXT
    from lawvm.core.timeline import _build_timeline_compilation_input_account
    from lawvm.core.timeline_results import (
        TimelineCheckedHistoryCompositionRunInput,
        TimelineHistoryCompositionOrdinaryInterval,
    )

    expected_waves = tuple(expected for expected, _wave in waves)
    evidence = tuple(wave for _expected, wave in waves)
    state_root = evidence[0].process_pre_state_root
    run = TimelineCheckedHistoryCompositionRunInput(
        selected_source_work_ids=tuple(
            expected.affecting_work_id for expected in expected_waves
        ),
        expected_waves=expected_waves,
        waves=evidence,
        initial_state_root=state_root,
        initial_revision=0,
        final_state_root=state_root,
        final_revision=0,
    )
    intervals: list[TimelineHistoryCompositionOrdinaryInterval] = []
    subjects = tuple(wave.source_subject_root for _expected, wave in waves)
    for index, subject in enumerate(subjects):
        intervals.append(
            TimelineHistoryCompositionOrdinaryInterval(
                before_source_subject_root=None if index == 0 else subjects[index - 1],
                after_source_subject_root=subject,
                before_state_root=state_root,
                after_state_root=state_root,
                before_revision=0,
                after_revision=0,
                operation_occurrence_roots=(),
                temporal_event_occurrence_roots=(),
                migration_event_occurrence_roots=(),
            )
        )
    intervals.append(
        TimelineHistoryCompositionOrdinaryInterval(
            before_source_subject_root=subjects[-1],
            after_source_subject_root=None,
            before_state_root=state_root,
            after_state_root=state_root,
            before_revision=0,
            after_revision=0,
            operation_occurrence_roots=(),
            temporal_event_occurrence_roots=(),
            migration_event_occurrence_roots=(),
        )
    )
    base = _statute(statute_id=_AFFECTED)
    compiler = _build_timeline_compilation_input_account(
        base,
        (),
        base_date="",
        base_enacted_date="",
        label_norm=None,
        label_normalization_policy_id=None,
        temporal_events=(),
        authority_context=DEFAULT_ENACTED_CONTEXT,
        authorizations=(),
        migration_events=(),
    )
    expected = TimelineCheckedHistoryCompositionExpectedPopulation(
        affected_work_id=_AFFECTED,
        source_run_root=run.source_run_root,
        compiler_input_account_root=compiler.account_root,
        base_value_root=compiler.base_root,
        base_snapshot_root=state_root,
        base_revision=0,
        final_snapshot_root=state_root,
        final_revision=0,
        waves=expected_waves,
        ordinary_intervals=tuple(intervals),
        sibling_source_negative=sibling,
    )
    composition = TimelineCheckedHistoryComposition(
        expected_population=expected,
        waves=evidence,
        ordinary_intervals=tuple(intervals),
        sibling_source_negative=sibling,
    )
    compiled = compile_timelines_ex(
        base,
        [],
        checked_history_composition=composition,
        checked_history_composition_expected_population=expected,
    )
    product = compiled.frozen_output_product
    assert product is not None
    raw = product.output_account.checked_history_composition_expectation
    assert type(raw) is bytes
    projection = json.loads(raw)
    assert type(projection) is dict
    return compiled, composition, projection


def _authority_excluded_operation() -> LegalOperation:
    """One proposal-lane operation. Default enacted compile excludes it."""

    from lawvm.core.ir import LegalAddress
    from lawvm.core.provenance import OperationSource
    from lawvm.core.semantic_types import StructuralAction

    return LegalOperation(
        op_id="hc4-excluded-proposal",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "1"),)),
        payload=IRNode(kind=IRNodeKind.SECTION, label="1"),
        source=OperationSource(
            statute_id="test/hc4-proposal-source",
            authority_layer="proposal",
            legal_status="unknown",
            branch_id="hc4-proposal",
        ),
    )


def _operation_occurrence_root(operation: LegalOperation) -> str:
    from lawvm.core.ir import build_legal_operation_without_scope_confidence
    from lawvm.core.operation_calculus import project_operation_identity_population

    core = build_legal_operation_without_scope_confidence(operation)
    rows = project_operation_identity_population((core,)).rows
    assert len(rows) == 1
    return rows[0].producer_identity.producer_occurrence_root


def _zero_wave_with_operation_roots(
    *,
    tag: str,
    operations: tuple[LegalOperation, ...],
    operation_occurrence_roots: tuple[str, ...],
) -> tuple[
    IRStatute,
    TimelineCheckedHistoryComposition,
    TimelineCheckedHistoryCompositionExpectedPopulation,
]:
    from lawvm.core.branch_authority import DEFAULT_ENACTED_CONTEXT
    from lawvm.core.timeline_results import TimelineHistoryCompositionOrdinaryInterval

    kind = TimelineHistoryInputSourceTerminalKind.SOURCE_COMPILATION_UNIT_UNRESOLVED
    terminal = _unresolved(kind, tag=tag)
    provenance = _compilation_roots(terminal=terminal)
    retained = TimelineCheckedTransitionHistoryInputAccount.from_terminals(
        profile_id=_PROFILE,
        affecting_work_id=_AFFECTING,
        affected_work_id=_AFFECTED,
        member_terminals=(terminal,),
        account_residual_terminals=(),
        source_account_roots=None,
        source_compilation_provenance=provenance,
        schema=(
            _timeline_results_for_schema._TIMELINE_CHECKED_TRANSITION_HISTORY_INPUT_ACCOUNT_SCHEMA_V2
        ),
    )
    base = _statute(statute_id=_AFFECTED)
    legacy = timeline_module._build_timeline_compilation_input_account(
        base,
        operations,
        base_date="",
        base_enacted_date="",
        label_norm=None,
        label_normalization_policy_id=None,
        temporal_events=(),
        authority_context=DEFAULT_ENACTED_CONTEXT,
        authorizations=(),
        migration_events=(),
    )
    base_snapshot = legacy.base_root
    sole_interval = TimelineHistoryCompositionOrdinaryInterval(
        before_source_subject_root=None,
        after_source_subject_root=None,
        before_state_root=base_snapshot,
        after_state_root=base_snapshot,
        before_revision=0,
        after_revision=0,
        operation_occurrence_roots=operation_occurrence_roots,
        temporal_event_occurrence_roots=(),
        migration_event_occurrence_roots=(),
    )
    source_run_root = timeline_identity_hash(
        {
            "schema": "timeline.checked_history_composition_source_run.v1",
            "selected_source_work_ids": [],
            "source_subject_roots": [],
        }
    )
    expected = TimelineCheckedHistoryCompositionExpectedPopulation(
        affected_work_id=_AFFECTED,
        source_run_root=source_run_root,
        compiler_input_account_root=legacy.account_root,
        base_value_root=legacy.base_root,
        base_snapshot_root=base_snapshot,
        base_revision=0,
        final_snapshot_root=base_snapshot,
        final_revision=0,
        waves=(),
        ordinary_intervals=(sole_interval,),
        retained_unresolved_influence_account=retained,
    )
    composition = TimelineCheckedHistoryComposition(
        expected_population=expected,
        waves=(),
        ordinary_intervals=(sole_interval,),
        retained_unresolved_influence_account=retained,
    )
    return base, composition, expected


def _forbid_frozen_verifier(monkeypatch: pytest.MonkeyPatch) -> None:
    def verifier_must_not_run(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("frozen verifier must not run on a refused occurrence join")

    monkeypatch.setattr(
        timeline_module,
        "verify_timeline_frozen_output",
        verifier_must_not_run,
    )


def test_phantom_operation_occurrence_root_refuses_compiler_input(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An interval root absent from the empty operation tuple never freezes."""

    from lawvm.core.timeline_results import (
        TimelineCheckedHistoryCompositionDisagreement,
        TimelineCheckedHistoryCompositionDisagreementCode,
    )

    _forbid_frozen_verifier(monkeypatch)
    phantom = "sha256:" + ("cd" * 32)
    base, composition, expected = _zero_wave_with_operation_roots(
        tag="hc4-phantom",
        operations=(),
        operation_occurrence_roots=(phantom,),
    )
    with pytest.raises(TimelineCheckedHistoryCompositionRefusal) as caught:
        compile_timelines_ex(
            base,
            [],
            checked_history_composition=composition,
            checked_history_composition_expected_population=expected,
        )
    disagreement = caught.value.evidence.disagreement
    assert type(disagreement) is TimelineCheckedHistoryCompositionDisagreement
    assert disagreement.code is (
        TimelineCheckedHistoryCompositionDisagreementCode.COMPILER_INPUT
    )
    assert disagreement.path == "ordinary_intervals.operation_occurrence_roots"
    assert "do not join the original compiler tuple" in disagreement.detail


def test_omitted_operation_occurrence_root_refuses_compiler_input(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A real pre-filter operation missing from every interval never freezes."""

    from lawvm.core.timeline_results import (
        TimelineCheckedHistoryCompositionDisagreement,
        TimelineCheckedHistoryCompositionDisagreementCode,
    )

    _forbid_frozen_verifier(monkeypatch)
    operation = _authority_excluded_operation()
    assert _operation_occurrence_root(operation)
    base, composition, expected = _zero_wave_with_operation_roots(
        tag="hc4-omitted",
        operations=(operation,),
        operation_occurrence_roots=(),
    )
    assert composition.ordinary_intervals[0].operation_occurrence_roots == ()
    with pytest.raises(TimelineCheckedHistoryCompositionRefusal) as caught:
        compile_timelines_ex(
            base,
            [operation],
            checked_history_composition=composition,
            checked_history_composition_expected_population=expected,
        )
    disagreement = caught.value.evidence.disagreement
    assert type(disagreement) is TimelineCheckedHistoryCompositionDisagreement
    assert disagreement.code is (
        TimelineCheckedHistoryCompositionDisagreementCode.COMPILER_INPUT
    )
    assert disagreement.path == "ordinary_intervals.operation_occurrence_roots"
    assert "do not join the original compiler tuple" in disagreement.detail


def test_duplicate_operation_occurrence_root_across_intervals_refuses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One root placed on two v10 ordinary intervals is not a compiler-tuple miss."""

    from lawvm.core.branch_authority import DEFAULT_ENACTED_CONTEXT
    from lawvm.core.timeline_results import (
        TimelineCheckedHistoryCompositionDisagreement,
        TimelineCheckedHistoryCompositionDisagreementCode,
        TimelineCheckedHistoryCompositionRunInput,
        TimelineHistoryCompositionOrdinaryInterval,
    )

    _forbid_frozen_verifier(monkeypatch)
    operation = _authority_excluded_operation()
    root = _operation_occurrence_root(operation)
    state_root = "sha256:" + ("ab" * 32)
    expected_wave, wave = _unchanged_checked_wave(
        tag="hc4-duplicate",
        affecting_work_id=_AFFECTING,
        effective_date="2026-01-26",
        state_root=state_root,
    )
    run = TimelineCheckedHistoryCompositionRunInput(
        selected_source_work_ids=(expected_wave.affecting_work_id,),
        expected_waves=(expected_wave,),
        waves=(wave,),
        initial_state_root=state_root,
        initial_revision=0,
        final_state_root=state_root,
        final_revision=0,
    )
    intervals = tuple(
        TimelineHistoryCompositionOrdinaryInterval(
            before_source_subject_root=before,
            after_source_subject_root=after,
            before_state_root=state_root,
            after_state_root=state_root,
            before_revision=0,
            after_revision=0,
            operation_occurrence_roots=(root,),
            temporal_event_occurrence_roots=(),
            migration_event_occurrence_roots=(),
        )
        for before, after in (
            (None, wave.source_subject_root),
            (wave.source_subject_root, None),
        )
    )
    assert intervals[0].operation_occurrence_roots == intervals[1].operation_occurrence_roots
    base = _statute(statute_id=_AFFECTED)
    compiler = timeline_module._build_timeline_compilation_input_account(
        base,
        (operation,),
        base_date="",
        base_enacted_date="",
        label_norm=None,
        label_normalization_policy_id=None,
        temporal_events=(),
        authority_context=DEFAULT_ENACTED_CONTEXT,
        authorizations=(),
        migration_events=(),
    )
    expected = TimelineCheckedHistoryCompositionExpectedPopulation(
        affected_work_id=_AFFECTED,
        source_run_root=run.source_run_root,
        compiler_input_account_root=compiler.account_root,
        base_value_root=compiler.base_root,
        base_snapshot_root=state_root,
        base_revision=0,
        final_snapshot_root=state_root,
        final_revision=0,
        waves=(expected_wave,),
        ordinary_intervals=intervals,
    )
    composition = TimelineCheckedHistoryComposition(
        expected_population=expected,
        waves=(wave,),
        ordinary_intervals=intervals,
    )
    with pytest.raises(TimelineCheckedHistoryCompositionRefusal) as caught:
        compile_timelines_ex(
            base,
            [operation],
            checked_history_composition=composition,
            checked_history_composition_expected_population=expected,
        )
    disagreement = caught.value.evidence.disagreement
    assert type(disagreement) is TimelineCheckedHistoryCompositionDisagreement
    assert disagreement.code is (
        TimelineCheckedHistoryCompositionDisagreementCode.ORDINARY_INTERVAL
    )
    assert disagreement.path == "ordinary_intervals.operation_occurrence_roots"


def test_authority_excluded_operation_occurrence_root_still_compiles() -> None:
    """An excluded proposal operation remains an original interval occurrence."""

    operation = _authority_excluded_operation()
    root = _operation_occurrence_root(operation)
    base, composition, expected = _zero_wave_with_operation_roots(
        tag="hc4-excluded",
        operations=(operation,),
        operation_occurrence_roots=(root,),
    )
    compiled = compile_timelines_ex(
        base,
        [operation],
        checked_history_composition=composition,
        checked_history_composition_expected_population=expected,
    )
    assert type(compiled) is TimelineCompilationResult
    assert composition.ordinary_intervals[0].operation_occurrence_roots == (root,)
    assert any(issue.kind == "excluded_authority_context" for issue in compiled.issues)
    assert type(compiled.output_verification_agreement) is TimelineOutputVerificationAgreement
    product = compiled.frozen_output_product
    assert product is not None
    verification = verify_timeline_frozen_output(product)
    assert type(verification) is TimelineOutputVerificationAgreement


def _parent_receiving_input(
    *,
    slots: tuple[TimelineParentCompositionSourceSlot, ...],
    terminals: tuple[TimelineParentCompositionProcessTerminal, ...],
) -> TimelineParentCompositionReceivingInput:
    from lawvm.core.timeline_results import (
        TimelineParentCompositionSourcePopulation,
        TimelineParentFinalizationCustody,
    )
    from tests.test_timeline_history_input_account import _section, _snapshot

    body = _snapshot(_section("1"))
    population = TimelineParentCompositionSourcePopulation(
        parent_id=_AFFECTED,
        replay_mode="legal_pit",
        cutoff_date="",
        synthesize_repeal_placeholders=False,
        replace_same_numbered_section_insert=False,
        replace_same_numbered_container_insert=False,
        normalize_replay_text=False,
        allows_context_dependent_anchor_resolution=False,
        source_slots=slots,
        selection_residuals=(),
        initial_state=body,
        initial_revision=0,
    )
    finalization = TimelineParentFinalizationCustody(
        before_state=body,
        before_revision=0,
        returned_state=body,
        returned_revision=1,
        installed_state=body,
        installed_revision=1,
        raw_parent_return=body,
        raw_parent_return_revision=1,
        replay_mode="legal_pit",
        normalize_replay_text=False,
        invocation_count=1,
        operations_before=(),
        operations_after=(),
        temporal_events_before=(),
        temporal_events_after=(),
        migration_events_before=(),
        migration_events_after=(),
        write_receipts_before=(),
        write_receipts_after=(),
    )
    base = IRStatute(
        statute_id=_AFFECTED,
        title="",
        body=body.to_ir_node(),
    )
    return TimelineParentCompositionReceivingInput(
        expected_population=population,
        base=base,
        source_terminals=terminals,
        pre_process_state=body,
        pre_process_revision=0,
        finalization=finalization,
    )


def test_single_wave_sibling_source_negative_reaches_v13_consumers() -> None:
    """One checked wave beside one source-compilation negative freezes as v13.

    Omission, a duplicated account, a swapped slot, and a foreign work stay
    on the sibling refusal. All-positive v9/v10 output and the zero-wave v11
    field stay on their existing field sets.
    """

    from lawvm.core.timeline_occurrence import (
        TIMELINE_OUTPUT_ACCOUNT_SINGLE_WAVE_SIBLING_SOURCE_NEGATIVE_ROOT_PROFILE,
        TIMELINE_OUTPUT_ACCOUNT_SINGLE_WAVE_SIBLING_SOURCE_NEGATIVE_ROOT_SCHEMA,
    )
    from lawvm.core.timeline_results import (
        TimelineCheckedHistorySiblingSourceNegative,
        TimelineParentCheckedProcessTerminal,
        TimelineParentCompositionSourceSlot,
        TimelineParentUnresolvedProcessTerminal,
    )
    from lawvm.finland.replay_products import (
        _ParentSiblingSourceNegativeBesideWavesRefusal,
        _build_parent_checked_history_composition,
    )

    assert TIMELINE_OUTPUT_ACCOUNT_COMPOSITION_ROOT_SCHEMA == (
        "timeline.output_account_root.internal.v9"
    )
    assert TIMELINE_OUTPUT_ACCOUNT_COMPOSITION_ROOT_PROFILE == (
        "timeline.output_account.complete_declared_output_account."
        "checked_history_composition.v9"
    )
    assert TIMELINE_OUTPUT_ACCOUNT_SINGLE_WAVE_COMPOSITION_ROOT_SCHEMA == (
        "timeline.output_account_root.internal.v10"
    )
    assert TIMELINE_OUTPUT_ACCOUNT_SINGLE_WAVE_COMPOSITION_ROOT_PROFILE == (
        "timeline.output_account.complete_declared_output_account."
        "checked_history_composition.v10"
    )
    assert TIMELINE_OUTPUT_ACCOUNT_ZERO_WAVE_INFLUENCE_COMPOSITION_ROOT_SCHEMA == (
        "timeline.output_account_root.internal.v11"
    )
    assert TIMELINE_OUTPUT_ACCOUNT_ZERO_WAVE_INFLUENCE_COMPOSITION_ROOT_PROFILE == (
        "timeline.output_account.complete_declared_output_account."
        "checked_history_zero_wave_influence.v11"
    )

    state_root = "sha256:" + ("ab" * 32)
    first = _unchanged_checked_wave(
        tag="wave-v13",
        affecting_work_id=_AFFECTING,
        effective_date="2026-01-26",
        state_root=state_root,
    )
    second = _unchanged_checked_wave(
        tag="wave-v9",
        affecting_work_id=f"{_AFFECTING}/later",
        effective_date="2026-02-02",
        state_root=state_root,
    )
    positive_compiled, _positive_composition, positive_projection = (
        _compile_checked_waves((first,))
    )
    positive_product = positive_compiled.frozen_output_product
    assert positive_product is not None
    assert positive_product.root_inventory.output_account.schema == (
        TIMELINE_OUTPUT_ACCOUNT_SINGLE_WAVE_COMPOSITION_ROOT_SCHEMA
    )
    assert positive_product.root_inventory.output_account.profile == (
        TIMELINE_OUTPUT_ACCOUNT_SINGLE_WAVE_COMPOSITION_ROOT_PROFILE
    )
    assert set(positive_projection) == _COMPOSITION_OUTPUT_FIELDS
    assert "sibling_source_negative" not in positive_projection
    assert "retained_unresolved_influence" not in positive_projection

    multi_compiled, _multi_composition, multi_projection = _compile_checked_waves(
        (first, second)
    )
    multi_product = multi_compiled.frozen_output_product
    assert multi_product is not None
    assert multi_product.root_inventory.output_account.schema == (
        TIMELINE_OUTPUT_ACCOUNT_COMPOSITION_ROOT_SCHEMA
    )
    assert multi_product.root_inventory.output_account.profile == (
        TIMELINE_OUTPUT_ACCOUNT_COMPOSITION_ROOT_PROFILE
    )
    assert set(multi_projection) == _COMPOSITION_OUTPUT_FIELDS
    assert "sibling_source_negative" not in multi_projection

    _zero_product, zero_projection, _terminal, _source_root = _zero_wave_fixture()
    assert set(zero_projection) == _COMPOSITION_OUTPUT_FIELDS | {
        "retained_unresolved_influence"
    }
    assert "sibling_source_negative" not in zero_projection

    sibling_work = f"{_AFFECTING}/sibling-source-negative"
    sibling_account = _source_compilation_negative_account(
        tag="sibling-v13",
        affecting_work_id=sibling_work,
        affected_work_id=_AFFECTED,
    )
    assert sibling_account.committed_version_terminal_count == 0
    assert sibling_account.source_account_roots is None
    assert sibling_account.source_compilation_provenance is not None
    sibling = TimelineCheckedHistorySiblingSourceNegative(
        source_work_id=sibling_work,
        source_slot_order=1,
        account=sibling_account,
    )
    compiled, composition, projection = _compile_checked_waves(
        (first,),
        sibling=sibling,
    )
    assert composition.sibling_source_negative is sibling
    influence = compiled.required_effect_influence_account
    assert influence is not None
    assert influence.influence_count == (
        first[1].account.influence_count + sibling_account.influence_count
    )
    product = compiled.frozen_output_product
    assert product is not None
    assert product.root_inventory.output_account.schema == (
        TIMELINE_OUTPUT_ACCOUNT_SINGLE_WAVE_SIBLING_SOURCE_NEGATIVE_ROOT_SCHEMA
    )
    assert product.root_inventory.output_account.profile == (
        TIMELINE_OUTPUT_ACCOUNT_SINGLE_WAVE_SIBLING_SOURCE_NEGATIVE_ROOT_PROFILE
    )
    assert set(projection) == _COMPOSITION_OUTPUT_FIELDS | {"sibling_source_negative"}
    sibling_wire = projection["sibling_source_negative"]
    assert type(sibling_wire) is dict
    assert sibling_wire["source_work_id"] == sibling_work
    assert sibling_wire["source_slot_order"] == 1
    retained_wire = sibling_wire["retained_unresolved_influence"]
    assert type(retained_wire) is dict
    assert retained_wire["influence_account_root"] == (
        sibling_account.influence_account.influence_account_root
    )
    assert retained_wire["source_account_roots_root"] is None
    assert retained_wire["influence_count"] == sibling_account.influence_count
    assert "retained_unresolved_influence" not in projection
    verification = verify_timeline_frozen_output(product)
    assert type(verification) is TimelineOutputVerificationAgreement
    raw = product.output_account.checked_history_composition_expectation
    assert type(raw) is bytes
    binding = bind_checked_history_input_to_frozen_output(
        expectation=None,
        composition_expectation=raw,
        expected_composition_root=str(projection["composition_root"]),
        product=product,
        output_verification=verification,
    )
    assert type(binding) is TimelineCheckedHistoryOutputBindingAgreement
    materialize_compiled_pit_ex(compiled, "2026-01-26", base=_statute(statute_id=_AFFECTED))

    def slot(work_id: str, order_index: int) -> TimelineParentCompositionSourceSlot:
        return TimelineParentCompositionSourceSlot(
            source_work_id=work_id,
            order_index=order_index,
            source_parent_id=_AFFECTED,
            effective_date="2026-01-26",
            edge_kind="amendment",
            checked_source_formula_requested=False,
        )

    def checked_terminal() -> TimelineParentCompositionProcessTerminal:
        return make_parent_process_terminal(
            source_work_id=_AFFECTING,
            order_index=0,
            terminal_kind=TimelineParentCheckedProcessTerminal,
            source_formula_request_present=False,
            input_state=_parent_body(),
            input_revision=0,
            returned_state=_parent_body(),
            returned_revision=0,
            process_evidence_present=False,
            process_initial_state=None,
            process_before_apply_state=None,
            process_before_apply_revision=None,
            process_attempted_state=None,
            process_attempted_revision=None,
            process_returned_state=None,
            process_returned_revision=None,
            expected_source_wave=first[0],
            checked_wave_evidence=first[1],
            operations=(),
            write_receipts=(),
            temporal_events=(),
            migration_events=(),
            rollback_present=False,
        )

    def unresolved_terminal(
        *,
        work_id: str,
        order_index: int,
        account: TimelineCheckedTransitionHistoryInputAccount | None,
    ) -> TimelineParentCompositionProcessTerminal:
        body = _parent_body()
        return make_parent_process_terminal(
            source_work_id=work_id,
            order_index=order_index,
            terminal_kind=TimelineParentUnresolvedProcessTerminal,
            source_formula_request_present=False,
            input_state=body,
            input_revision=0,
            returned_state=body,
            returned_revision=0,
            process_evidence_present=False,
            process_initial_state=None,
            process_before_apply_state=None,
            process_before_apply_revision=None,
            process_attempted_state=None,
            process_attempted_revision=None,
            process_returned_state=None,
            process_returned_revision=None,
            expected_source_wave=None,
            checked_wave_evidence=None,
            operations=(),
            write_receipts=(),
            temporal_events=(),
            migration_events=(),
            rollback_present=False,
            source_compilation_history_account=account,
        )

    def assert_sibling_refusal(
        parent_input: TimelineParentCompositionReceivingInput,
    ) -> None:
        with pytest.raises(
            _ParentSiblingSourceNegativeBesideWavesRefusal,
            match="sibling source-compilation influence beside checked waves",
        ):
            _build_parent_checked_history_composition(
                parent_input=parent_input,
                base=_statute(statute_id=_AFFECTED),
                operations=(),
                temporal_events=(),
                migrations=(),
                base_enacted_date="",
            )

    assert_sibling_refusal(
        _parent_receiving_input(
            slots=(slot(_AFFECTING, 0), slot(sibling_work, 1)),
            terminals=(
                checked_terminal(),
                unresolved_terminal(
                    work_id=sibling_work,
                    order_index=1,
                    account=None,
                ),
            ),
        )
    )
    second_work = f"{sibling_work}-2"
    second_account = _source_compilation_negative_account(
        tag="sibling-v13-dup",
        affecting_work_id=second_work,
        affected_work_id=_AFFECTED,
    )
    assert_sibling_refusal(
        _parent_receiving_input(
            slots=(
                slot(_AFFECTING, 0),
                slot(sibling_work, 1),
                slot(second_work, 2),
            ),
            terminals=(
                checked_terminal(),
                unresolved_terminal(
                    work_id=sibling_work,
                    order_index=1,
                    account=sibling_account,
                ),
                unresolved_terminal(
                    work_id=second_work,
                    order_index=2,
                    account=second_account,
                ),
            ),
        )
    )
    assert_sibling_refusal(
        _parent_receiving_input(
            slots=(slot(_AFFECTING, 0), slot(sibling_work, 1)),
            terminals=(
                checked_terminal(),
                unresolved_terminal(
                    work_id=sibling_work,
                    order_index=0,
                    account=sibling_account,
                ),
            ),
        )
    )
    foreign_account = _source_compilation_negative_account(
        tag="sibling-v13-foreign",
        affecting_work_id=sibling_work,
        affected_work_id="foreign-work",
    )
    assert_sibling_refusal(
        _parent_receiving_input(
            slots=(slot(_AFFECTING, 0), slot(sibling_work, 1)),
            terminals=(
                checked_terminal(),
                unresolved_terminal(
                    work_id=sibling_work,
                    order_index=1,
                    account=foreign_account,
                ),
            ),
        )
    )


def _parent_body():
    from tests.test_timeline_history_input_account import _section, _snapshot

    return _snapshot(_section("1"))
