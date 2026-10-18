"""Core ordinary-history composition: checker, frozen v12 profile, adversarial pins."""

import copy
import dataclasses
import json
from collections.abc import Callable
from typing import Any

import pytest

from lawvm.core.ir import LegalAddress
from lawvm.core.provenance import MigrationEvent
from lawvm.core.timeline import compile_timelines_ex, materialize_compiled_pit_ex
from lawvm.core.timeline_identity import timeline_identity_hash
from lawvm.core.timeline_occurrence import (
    TIMELINE_OUTPUT_ACCOUNT_ORDINARY_HISTORY_COMPOSITION_ROOT_PROFILE,
    TIMELINE_OUTPUT_ACCOUNT_ORDINARY_HISTORY_COMPOSITION_ROOT_SCHEMA,
    TimelineFrozenOutputProduct,
    _timeline_output_account_ordinary_history_composition_root,
)
from lawvm.core.timeline_output_verification import (
    TimelineOrdinaryHistoryOutputBindingAgreement,
    TimelineOrdinaryHistoryOutputBindingDisagreement,
    TimelineOutputVerificationAgreement,
    TimelineOutputVerificationDisagreement,
    bind_ordinary_history_composition_to_frozen_output,
    verify_timeline_frozen_output,
)
from lawvm.core.timeline_results import (
    TimelineCheckedTransitionHistoryInputAccount,
    TimelineHistoryCompositionOrdinaryInterval,
    TimelineOrdinaryHistoryComposition,
    TimelineOrdinaryHistoryCompositionAgreement,
    TimelineOrdinaryHistoryCompositionDisagreement,
    TimelineOrdinaryHistoryCompositionExpectedPopulation,
    TimelineOrdinaryHistoryCompositionExpectedRetainedAccount,
    TimelineOrdinaryHistoryCompositionRetainedSourceAccount,
    TimelineOrdinaryHistoryOriginalCustody,
    TimelineOrdinaryHistoryOriginalFinalizationCustody,
    TimelineOrdinaryHistoryOriginalSourceCustody,
    TimelineRequiredEffectInfluenceAccount,
    check_timeline_ordinary_history_composition,
    timeline_ordinary_history_composition_output_projection,
    timeline_ordinary_history_original_custody_projection,
    _timeline_ordinary_history_source_run_root,
    _timeline_ordinary_history_source_subject_root,
)
from lawvm.substrate.canonical_json import canonical_json_bytes
from tests.test_compile_timelines_ex_checked_history import (
    _frozen_product,
    _product_with_zero_wave_influence_profile,
    _statute,
)
import lawvm.core.timeline_results as timeline_results_module
from tests.test_timeline_history_input_account import (
    _AFFECTED,
    _K,
    _PROFILE,
    _compilation_roots,
    _unresolved,
)


def _subject_root(work_id: str) -> str:
    return timeline_identity_hash(
        {
            "schema": "timeline.test_ordinary_source_subject.v1",
            "source_work_id": work_id,
        }
    )


def _interval(
    *,
    before: str | None,
    after: str | None,
    base_snapshot: str,
) -> TimelineHistoryCompositionOrdinaryInterval:
    preimage: dict[str, object] = {
        "schema": "timeline.history_composition_ordinary_interval.v1",
        "before_source_subject_root": before,
        "after_source_subject_root": after,
        "before_state_root": base_snapshot,
        "after_state_root": base_snapshot,
        "before_revision": 0,
        "after_revision": 0,
        "operation_occurrence_roots": [],
        "temporal_event_occurrence_roots": [],
        "migration_event_occurrence_roots": [],
    }
    _ = preimage  # interval_root computed by carrier
    return TimelineHistoryCompositionOrdinaryInterval(
        before_source_subject_root=before,
        after_source_subject_root=after,
        before_state_root=base_snapshot,
        after_state_root=base_snapshot,
        before_revision=0,
        after_revision=0,
        operation_occurrence_roots=(),
        temporal_event_occurrence_roots=(),
        migration_event_occurrence_roots=(),
    )


def _source_account(
    work_id: str,
    *,
    unresolved_count: int = 1,
    tag_suffix: str = "",
) -> TimelineCheckedTransitionHistoryInputAccount:
    terminals = tuple(
        _unresolved(
            _K.SOURCE_COMPILATION_UNIT_UNRESOLVED,
            tag=f"{work_id}-{index}{tag_suffix}",
            overrides={"affecting_work_id": work_id, "affected_work_id": _AFFECTED},
        )
        for index in range(unresolved_count)
    )
    return TimelineCheckedTransitionHistoryInputAccount.from_terminals(
        profile_id=_PROFILE,
        affecting_work_id=work_id,
        affected_work_id=_AFFECTED,
        member_terminals=terminals,
        account_residual_terminals=(),
        source_account_roots=None,
        source_compilation_provenance=_compilation_roots(
            terminal=terminals[0],
            affecting_work_id=work_id,
            affected_work_id=_AFFECTED,
        ),
        schema=timeline_results_module._TIMELINE_CHECKED_TRANSITION_HISTORY_INPUT_ACCOUNT_SCHEMA_V2,
    )


def _compiler_footing() -> tuple[str, str, str]:
    baseline = compile_timelines_ex(_statute(statute_id=_AFFECTED), [])
    input_account = baseline.input_account
    assert input_account is not None
    base_snapshot = input_account.base_root
    return input_account.account_root, input_account.base_root, base_snapshot


def _custody_for(
    expected: TimelineOrdinaryHistoryCompositionExpectedPopulation,
    accounts_by_work: dict[str, TimelineCheckedTransitionHistoryInputAccount],
) -> TimelineOrdinaryHistoryOriginalCustody:
    """Original custody frozen from original footing, never from a candidate."""

    intervals = expected.ordinary_intervals
    slots = []
    for position, work_id in enumerate(expected.selected_source_work_ids):
        subject = expected.selected_source_subject_roots[position]
        slots.append(
            TimelineOrdinaryHistoryOriginalSourceCustody(
                source_work_id=work_id,
                source_parent_id=_AFFECTED,
                effective_date="2020-01-01",
                edge_kind="amends",
                checked_source_formula_requested=False,
                terminal_kind="ordinary",
                source_formula_request_present=False,
                input_state_root=intervals[position].before_state_root,
                input_revision=intervals[position].before_revision,
                returned_state_root=intervals[position].after_state_root,
                returned_revision=intervals[position].after_revision,
                process_before_apply_revision=None,
                process_attempted_revision=None,
                process_returned_revision=None,
                rollback_present=False,
                forwarded_operation_count=0,
                forwarded_temporal_event_count=0,
                forwarded_migration_event_count=0,
                influence_only_unresolved_proven=(
                    subject == expected.influence_only_unresolved_source_subject_root
                ),
                history_account=accounts_by_work.get(work_id),
                terminal_root=timeline_identity_hash(
                    {"schema": "timeline.test_receiving_terminal.v1", "work_id": work_id}
                ),
            )
        )
    return TimelineOrdinaryHistoryOriginalCustody(
        affected_work_id=expected.affected_work_id,
        initial_state_root=expected.base_snapshot_root,
        initial_revision=expected.base_revision,
        process_pre_state_root=expected.base_snapshot_root,
        process_pre_revision=expected.base_revision,
        source_slots=tuple(slots),
        finalization=TimelineOrdinaryHistoryOriginalFinalizationCustody(
            before_state_root=expected.final_snapshot_root,
            before_revision=expected.final_revision,
            returned_state_root=expected.final_snapshot_root,
            returned_revision=expected.final_revision,
            installed_state_root=expected.final_snapshot_root,
            installed_revision=expected.final_revision,
            raw_parent_return_root=expected.final_snapshot_root,
            raw_parent_return_revision=expected.final_revision,
            replay_mode="ordinary",
            normalize_replay_text=False,
            invocation_count=1,
            finalization_root=timeline_identity_hash(
                {"schema": "timeline.test_receiving_finalization.v1"}
            ),
        ),
        population_root=timeline_identity_hash(
            {"schema": "timeline.test_receiving_population.v1"}
        ),
        prepared_input_root=None,
    )


def _assemble_population(
    selected: tuple[str, ...],
    accounts_by_work: dict[str, TimelineCheckedTransitionHistoryInputAccount],
    *,
    compiler_root: str,
    base_value_root: str,
    base_snapshot: str,
    influence_only_work: str | None = None,
    state_roots: tuple[str, ...] | None = None,
) -> tuple[
    TimelineOrdinaryHistoryComposition,
    TimelineOrdinaryHistoryCompositionExpectedPopulation,
]:
    """Regenerate a whole candidate (subjects, run root, intervals, rows, roots)."""

    subjects = tuple(
        _timeline_ordinary_history_source_subject_root(
            source_work_id=work_id,
            affected_work_id=_AFFECTED,
        )
        for work_id in selected
    )
    source_run_root = _timeline_ordinary_history_source_run_root(
        selected_source_work_ids=selected,
        selected_source_subject_roots=subjects,
    )
    retained = tuple(
        TimelineOrdinaryHistoryCompositionRetainedSourceAccount(
            source_work_id=work_id,
            source_subject_root=subjects[index],
            account=accounts_by_work[work_id],
        )
        for index, work_id in enumerate(selected)
        if work_id in accounts_by_work
    )
    if state_roots is None:
        state_roots = (base_snapshot,) * (len(selected) + 2)
    intervals = tuple(
        TimelineHistoryCompositionOrdinaryInterval(
            before_source_subject_root=subjects[index - 1] if index > 0 else None,
            after_source_subject_root=subjects[index] if index < len(subjects) else None,
            before_state_root=state_roots[index],
            after_state_root=state_roots[index + 1],
            before_revision=0,
            after_revision=0,
            operation_occurrence_roots=(),
            temporal_event_occurrence_roots=(
                ()
                if state_roots[index] == state_roots[index + 1]
                else (
                    timeline_identity_hash(
                        {"schema": "timeline.test_state_change_probe.v1", "index": index}
                    ),
                )
            ),
            migration_event_occurrence_roots=(),
        )
        for index in range(len(subjects) + 1)
    )
    expected_accounts = tuple(
        TimelineOrdinaryHistoryCompositionExpectedRetainedAccount(
            source_work_id=row.source_work_id,
            source_subject_root=row.source_subject_root,
            history_input_account_root=row.account.history_input_account_root,
            influence_account_root=row.account.influence_account.influence_account_root,
            influence_count=row.account.influence_count,
        )
        for row in retained
    )
    expected = TimelineOrdinaryHistoryCompositionExpectedPopulation(
        affected_work_id=_AFFECTED,
        selected_source_work_ids=selected,
        selected_source_subject_roots=subjects,
        source_run_root=source_run_root,
        compiler_input_account_root=compiler_root,
        base_value_root=base_value_root,
        base_snapshot_root=state_roots[0],
        base_revision=0,
        final_snapshot_root=state_roots[-1],
        final_revision=0,
        ordinary_intervals=intervals,
        retained_accounts=expected_accounts,
        influence_only_unresolved_source_subject_root=(
            None
            if influence_only_work is None
            else subjects[selected.index(influence_only_work)]
        ),
    )
    composition = TimelineOrdinaryHistoryComposition(
        expected_population=expected,
        ordinary_intervals=intervals,
        retained_source_accounts=retained,
    )
    return composition, expected


def _build_two_source_fixture(
    *,
    with_unresolved_companion: bool = False,
    compiler_root: str | None = None,
    base_value_root: str | None = None,
    base_snapshot: str | None = None,
) -> tuple[
    TimelineOrdinaryHistoryComposition,
    TimelineOrdinaryHistoryCompositionExpectedPopulation,
]:
    if compiler_root is None or base_value_root is None or base_snapshot is None:
        compiler_root, base_value_root, base_snapshot = _compiler_footing()
    work_a = "2020/100"
    work_b = "2021/200"
    work_c = "2025/827" if with_unresolved_companion else "2022/300"
    selected = (work_a, work_b, work_c)
    return _assemble_population(
        selected,
        {work_id: _source_account(work_id) for work_id in selected},
        compiler_root=compiler_root,
        base_value_root=base_value_root,
        base_snapshot=base_snapshot,
        influence_only_work=work_c if with_unresolved_companion else None,
    )


def _fixture_custody(
    composition: TimelineOrdinaryHistoryComposition,
    expected: TimelineOrdinaryHistoryCompositionExpectedPopulation,
) -> TimelineOrdinaryHistoryOriginalCustody:
    return _custody_for(
        expected,
        {row.source_work_id: row.account for row in composition.retained_source_accounts},
    )


def _product_with_ordinary_profile(
    product: TimelineFrozenOutputProduct,
    projection: dict[str, object],
) -> TimelineFrozenOutputProduct:
    account_preimage = json.loads(product.output_account.canonical_preimage)
    assert type(account_preimage) is dict
    for key in (
        "checked_transition_history_composition",
        "checked_history_composition_expectation_root",
        "checked_transition_history_input",
    ):
        account_preimage.pop(key, None)
    account_preimage["schema"] = TIMELINE_OUTPUT_ACCOUNT_ORDINARY_HISTORY_COMPOSITION_ROOT_SCHEMA
    account_preimage["profile"] = (
        TIMELINE_OUTPUT_ACCOUNT_ORDINARY_HISTORY_COMPOSITION_ROOT_PROFILE
    )
    account_preimage["ordinary_history_composition"] = projection
    account_preimage["ordinary_history_composition_expectation_root"] = (
        timeline_identity_hash(projection)
    )
    account_preimage_bytes = canonical_json_bytes(account_preimage)
    projection_bytes = canonical_json_bytes(projection)
    output_account = dataclasses.replace(
        product.output_account,
        canonical_preimage=account_preimage_bytes,
        checked_history_composition_expectation=None,
        ordinary_history_composition_expectation=projection_bytes,
    )
    output_account_entry = dataclasses.replace(
        product.root_inventory.output_account,
        schema=TIMELINE_OUTPUT_ACCOUNT_ORDINARY_HISTORY_COMPOSITION_ROOT_SCHEMA,
        profile=TIMELINE_OUTPUT_ACCOUNT_ORDINARY_HISTORY_COMPOSITION_ROOT_PROFILE,
        canonical_preimage=account_preimage_bytes,
        baseline_root=_timeline_output_account_ordinary_history_composition_root(
            account_preimage_bytes
        ),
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


def test_ordinary_history_composition_checker_agrees_on_three_source_fixture() -> None:
    composition, expected = _build_two_source_fixture(with_unresolved_companion=False)
    result = check_timeline_ordinary_history_composition(
        composition,
        expected_population=expected,
    )
    assert type(result) is TimelineOrdinaryHistoryCompositionAgreement
    assert result.retained_source_count == 3
    assert result.retained_account_count == 3
    assert result.influence_count == 3


def test_ordinary_history_zero_unresolved_control_still_multi_account() -> None:
    composition, expected = _build_two_source_fixture(with_unresolved_companion=False)
    result = check_timeline_ordinary_history_composition(
        composition,
        expected_population=expected,
    )
    assert type(result) is TimelineOrdinaryHistoryCompositionAgreement
    assert result.retained_account_count == 3


def test_ordinary_history_omit_account_refuses_with_distinct_path() -> None:
    composition, expected = _build_two_source_fixture()
    omitted_account = dataclasses.replace(
        expected.retained_accounts[2],
        history_input_account_root="sha256:" + ("00" * 32),
    )
    bad_expected = dataclasses.replace(
        expected,
        retained_accounts=(
            expected.retained_accounts[0],
            expected.retained_accounts[1],
            omitted_account,
        ),
    )
    result = check_timeline_ordinary_history_composition(
        composition,
        expected_population=bad_expected,
    )
    assert type(result) is TimelineOrdinaryHistoryCompositionDisagreement
    assert result.path == "expected_population"


def test_ordinary_history_sparse_selected_denominator_allows_missing_accounts() -> None:
    base_snapshot = "sha256:" + ("aa" * 32)
    compiler_root = "sha256:" + ("cc" * 32)
    base_value_root = "sha256:" + ("dd" * 32)
    selected = tuple(f"202{i}/10" for i in range(5))
    subjects = tuple(
        _timeline_ordinary_history_source_subject_root(
            source_work_id=work_id,
            affected_work_id=_AFFECTED,
        )
        for index, work_id in enumerate(selected)
    )
    source_run_root = _timeline_ordinary_history_source_run_root(
        selected_source_work_ids=selected,
        selected_source_subject_roots=subjects,
    )
    retained_rows = []
    for index in (0, 2):
        work_id = selected[index]
        account = _source_account(work_id)
        retained_rows.append(
            TimelineOrdinaryHistoryCompositionRetainedSourceAccount(
                source_work_id=work_id,
                source_subject_root=subjects[index],
                account=account,
            )
        )
    retained = tuple(retained_rows)
    intervals = tuple(
        _interval(
            before=subjects[index - 1] if index > 0 else None,
            after=subjects[index] if index < len(subjects) else None,
            base_snapshot=base_snapshot,
        )
        for index in range(len(subjects) + 1)
    )
    expected_accounts = tuple(
        TimelineOrdinaryHistoryCompositionExpectedRetainedAccount(
            source_work_id=row.source_work_id,
            source_subject_root=row.source_subject_root,
            history_input_account_root=row.account.history_input_account_root,
            influence_account_root=row.account.influence_account.influence_account_root,
            influence_count=row.account.influence_count,
        )
        for row in retained
    )
    expected = TimelineOrdinaryHistoryCompositionExpectedPopulation(
        affected_work_id=_AFFECTED,
        selected_source_work_ids=selected,
        selected_source_subject_roots=subjects,
        source_run_root=source_run_root,
        compiler_input_account_root=compiler_root,
        base_value_root=base_value_root,
        base_snapshot_root=base_snapshot,
        base_revision=0,
        final_snapshot_root=base_snapshot,
        final_revision=0,
        ordinary_intervals=intervals,
        retained_accounts=expected_accounts,
    )
    composition = TimelineOrdinaryHistoryComposition(
        expected_population=expected,
        ordinary_intervals=intervals,
        retained_source_accounts=retained,
    )
    result = check_timeline_ordinary_history_composition(
        composition,
        expected_population=expected,
    )
    assert type(result) is TimelineOrdinaryHistoryCompositionAgreement
    assert result.retained_source_count == 5
    assert result.retained_account_count == 2


def test_ordinary_composition_constructor_refuses_reordered_retained_accounts() -> None:
    composition, expected = _build_two_source_fixture()
    with pytest.raises(ValueError, match="order differs"):
        TimelineOrdinaryHistoryComposition(
            expected_population=expected,
            ordinary_intervals=expected.ordinary_intervals,
            retained_source_accounts=(
                composition.retained_source_accounts[1],
                composition.retained_source_accounts[0],
                composition.retained_source_accounts[2],
            ),
        )


def test_ordinary_history_duplicate_account_root_refuses() -> None:
    composition, expected = _build_two_source_fixture()
    dup_root = composition.retained_source_accounts[0].account.history_input_account_root
    bad_expected_account = dataclasses.replace(
        expected.retained_accounts[2],
        history_input_account_root=dup_root,
    )
    bad_expected = dataclasses.replace(
        expected,
        retained_accounts=(
            expected.retained_accounts[0],
            expected.retained_accounts[1],
            bad_expected_account,
        ),
    )
    result = check_timeline_ordinary_history_composition(
        composition,
        expected_population=bad_expected,
    )
    assert type(result) is TimelineOrdinaryHistoryCompositionDisagreement


def test_compile_timelines_ex_ordinary_composition_end_to_end() -> None:
    compiler_root, base_value_root, base_snapshot = _compiler_footing()
    composition, expected = _build_two_source_fixture(
        compiler_root=compiler_root,
        base_value_root=base_value_root,
        base_snapshot=base_snapshot,
    )
    compiled = compile_timelines_ex(
        _statute(statute_id=_AFFECTED),
        [],
        ordinary_history_composition=composition,
        ordinary_history_composition_expected_population=expected,
        ordinary_history_original_custody=_fixture_custody(composition, expected),
    )
    assert compiled.ordinary_history_composition is composition
    assert compiled.frozen_output_product is not None
    assert type(compiled.output_verification_agreement) is TimelineOutputVerificationAgreement
    assert compiled.required_effect_influence_account is not None
    assert compiled.required_effect_influence_account.influence_count == 3
    assert compiled.parent_composition_output_binding_agreement is None


def test_materialize_compiled_pit_ex_rechecks_ordinary_influence() -> None:
    compiler_root, base_value_root, base_snapshot = _compiler_footing()
    composition, expected = _build_two_source_fixture(
        compiler_root=compiler_root,
        base_value_root=base_value_root,
        base_snapshot=base_snapshot,
    )
    compiled = compile_timelines_ex(
        _statute(statute_id=_AFFECTED),
        [],
        ordinary_history_composition=composition,
        ordinary_history_composition_expected_population=expected,
        ordinary_history_original_custody=_fixture_custody(composition, expected),
    )
    result = materialize_compiled_pit_ex(
        compiled,
        "2020-01-01",
        base=_statute(statute_id=_AFFECTED),
    )
    assert result.statute.statute_id == _AFFECTED


def test_materialize_compiled_pit_ex_refuses_truncated_ordinary_influence() -> None:
    compiler_root, base_value_root, base_snapshot = _compiler_footing()
    composition, expected = _build_two_source_fixture(
        compiler_root=compiler_root,
        base_value_root=base_value_root,
        base_snapshot=base_snapshot,
    )
    compiled = compile_timelines_ex(
        _statute(statute_id=_AFFECTED),
        [],
        ordinary_history_composition=composition,
        ordinary_history_composition_expected_population=expected,
        ordinary_history_original_custody=_fixture_custody(composition, expected),
    )
    assert compiled.required_effect_influence_account is not None
    influence_account = compiled.required_effect_influence_account
    assert influence_account is not None
    truncated = dataclasses.replace(
        compiled,
        required_effect_influence_account=TimelineRequiredEffectInfluenceAccount(
            affected_work_id=influence_account.affected_work_id,
            influences=influence_account.influences[:1],
        ),
    )
    with pytest.raises(ValueError, match="TIMELINE_ORDINARY_HISTORY_INFLUENCE_REFUSED"):
        materialize_compiled_pit_ex(
            truncated,
            "2020-01-01",
            base=_statute(statute_id=_AFFECTED),
        )


def test_ordinary_v12_profile_verifies_and_binds() -> None:
    composition, expected = _build_two_source_fixture()
    projection = timeline_ordinary_history_composition_output_projection(
        composition,
        expected_population=expected,
        original_custody=_fixture_custody(composition, expected),
    )
    compiled = compile_timelines_ex(_statute(statute_id=_AFFECTED), [])
    product = _frozen_product(compiled)
    ordinary_product = _product_with_ordinary_profile(product, projection)
    verify = verify_timeline_frozen_output(ordinary_product)
    assert type(verify) is TimelineOutputVerificationAgreement
    bind = bind_ordinary_history_composition_to_frozen_output(
        composition_expectation=canonical_json_bytes(projection),
        expected_composition_root=composition.composition_root,
        expected_original_custody_root=_fixture_custody(composition, expected).custody_root,
        product=ordinary_product,
        output_verification=verify,
    )
    assert type(bind) is TimelineOrdinaryHistoryOutputBindingAgreement


def test_ordinary_history_sparse_21_7_selected_denominator() -> None:
    """Sol exact-count probe: 21 selected sources, seven retained accounts."""
    base_snapshot = "sha256:" + ("aa" * 32)
    compiler_root = "sha256:" + ("cc" * 32)
    base_value_root = "sha256:" + ("dd" * 32)
    selected = tuple(f"202{i}/10" for i in range(21))
    subjects = tuple(
        _timeline_ordinary_history_source_subject_root(
            source_work_id=work_id,
            affected_work_id=_AFFECTED,
        )
        for index, work_id in enumerate(selected)
    )
    source_run_root = _timeline_ordinary_history_source_run_root(
        selected_source_work_ids=selected,
        selected_source_subject_roots=subjects,
    )
    retained_indices = (0, 3, 5, 8, 12, 15, 20)
    retained_rows = []
    for index in retained_indices:
        work_id = selected[index]
        account = _source_account(work_id)
        retained_rows.append(
            TimelineOrdinaryHistoryCompositionRetainedSourceAccount(
                source_work_id=work_id,
                source_subject_root=subjects[index],
                account=account,
            )
        )
    retained = tuple(retained_rows)
    intervals = tuple(
        _interval(
            before=subjects[index - 1] if index > 0 else None,
            after=subjects[index] if index < len(subjects) else None,
            base_snapshot=base_snapshot,
        )
        for index in range(len(subjects) + 1)
    )
    expected_accounts = tuple(
        TimelineOrdinaryHistoryCompositionExpectedRetainedAccount(
            source_work_id=row.source_work_id,
            source_subject_root=row.source_subject_root,
            history_input_account_root=row.account.history_input_account_root,
            influence_account_root=row.account.influence_account.influence_account_root,
            influence_count=row.account.influence_count,
        )
        for row in retained
    )
    expected = TimelineOrdinaryHistoryCompositionExpectedPopulation(
        affected_work_id=_AFFECTED,
        selected_source_work_ids=selected,
        selected_source_subject_roots=subjects,
        source_run_root=source_run_root,
        compiler_input_account_root=compiler_root,
        base_value_root=base_value_root,
        base_snapshot_root=base_snapshot,
        base_revision=0,
        final_snapshot_root=base_snapshot,
        final_revision=0,
        ordinary_intervals=intervals,
        retained_accounts=expected_accounts,
    )
    composition = TimelineOrdinaryHistoryComposition(
        expected_population=expected,
        ordinary_intervals=intervals,
        retained_source_accounts=retained,
    )
    result = check_timeline_ordinary_history_composition(
        composition,
        expected_population=expected,
    )
    assert type(result) is TimelineOrdinaryHistoryCompositionAgreement
    assert result.retained_source_count == 21
    assert result.retained_account_count == 7


def test_compile_timelines_ex_refuses_omitted_actual_operation_occurrences() -> None:
    compiler_root, base_value_root, base_snapshot = _compiler_footing()
    composition, expected = _build_two_source_fixture(
        compiler_root=compiler_root,
        base_value_root=base_value_root,
        base_snapshot=base_snapshot,
    )
    from lawvm.core.ir import IRNode, LegalAddress, LegalOperation, OperationSource
    from lawvm.core.semantic_types import IRNodeKind, StructuralAction

    work_a = expected.selected_source_work_ids[0]
    address = LegalAddress(path=(("section", "1"),))
    payload = IRNode(kind=IRNodeKind.SECTION, label="1", text="probe")
    source = OperationSource(statute_id=work_a, enacted="2020-01-01", effective="2020-01-01")
    ops = (
        LegalOperation(
            op_id="operation:probe-0",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=address,
            payload=payload,
            source=source,
        ),
        LegalOperation(
            op_id="operation:probe-1",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=address,
            payload=payload,
            source=source,
        ),
    )
    with pytest.raises(ValueError, match="operation_occurrence_roots"):
        compile_timelines_ex(
            _statute(statute_id=_AFFECTED),
            list(ops),
            ordinary_history_composition=composition,
            ordinary_history_composition_expected_population=expected,
            ordinary_history_original_custody=_fixture_custody(composition, expected),
        )


def test_compile_timelines_ex_refuses_reordered_actual_operation_occurrences() -> None:
    compiler_root, base_value_root, base_snapshot = _compiler_footing()
    composition, expected = _build_two_source_fixture(
        compiler_root=compiler_root,
        base_value_root=base_value_root,
        base_snapshot=base_snapshot,
    )
    from lawvm.core.ir import IRNode, LegalAddress, LegalOperation, OperationSource
    from lawvm.core.operation_calculus import project_operation_identity_population
    from lawvm.core.semantic_types import IRNodeKind, StructuralAction

    work_a = expected.selected_source_work_ids[0]
    address = LegalAddress(path=(("section", "1"),))
    payload = IRNode(kind=IRNodeKind.SECTION, label="1", text="probe")
    source = OperationSource(statute_id=work_a, enacted="2020-01-01", effective="2020-01-01")
    payload_b = IRNode(kind=IRNodeKind.SECTION, label="1", text="probe-b")
    ops = (
        LegalOperation(
            op_id="operation:probe-0",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=address,
            payload=payload,
            source=source,
        ),
        LegalOperation(
            op_id="operation:probe-1",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=address,
            payload=payload_b,
            source=source,
        ),
    )
    identity_rows = project_operation_identity_population(ops).rows
    roots = tuple(
        row.producer_identity.producer_occurrence_root for row in identity_rows
    )
    interval_0 = composition.ordinary_intervals[0]
    bad_interval_0 = dataclasses.replace(
        interval_0,
        operation_occurrence_roots=(roots[1], roots[0]),
    )
    bad_intervals = (
        bad_interval_0,
        composition.ordinary_intervals[1],
        composition.ordinary_intervals[2],
        composition.ordinary_intervals[3],
    )
    bad_expected = dataclasses.replace(expected, ordinary_intervals=bad_intervals)
    bad_composition = TimelineOrdinaryHistoryComposition(
        expected_population=bad_expected,
        ordinary_intervals=bad_intervals,
        retained_source_accounts=composition.retained_source_accounts,
    )
    with pytest.raises(ValueError, match="operation_occurrence_roots"):
        compile_timelines_ex(
            _statute(statute_id=_AFFECTED),
            list(ops),
            ordinary_history_composition=bad_composition,
            ordinary_history_composition_expected_population=bad_expected,
            ordinary_history_original_custody=_fixture_custody(composition, expected),
        )


def test_materialize_compiled_pit_ex_refuses_absent_ordinary_influence() -> None:
    compiler_root, base_value_root, base_snapshot = _compiler_footing()
    composition, expected = _build_two_source_fixture(
        compiler_root=compiler_root,
        base_value_root=base_value_root,
        base_snapshot=base_snapshot,
    )
    compiled = compile_timelines_ex(
        _statute(statute_id=_AFFECTED),
        [],
        ordinary_history_composition=composition,
        ordinary_history_composition_expected_population=expected,
        ordinary_history_original_custody=_fixture_custody(composition, expected),
    )
    absent = dataclasses.replace(compiled, required_effect_influence_account=None)
    with pytest.raises(ValueError, match="TIMELINE_ORDINARY_HISTORY_INFLUENCE_REFUSED"):
        materialize_compiled_pit_ex(
            absent,
            "2020-01-01",
            base=_statute(statute_id=_AFFECTED),
        )


def _verify_ordinary_v12_projection(
    projection: dict[str, object],
) -> TimelineOutputVerificationAgreement | TimelineOutputVerificationDisagreement:
    compiled = compile_timelines_ex(_statute(statute_id=_AFFECTED), [])
    product = _frozen_product(compiled)
    ordinary_product = _product_with_ordinary_profile(product, projection)
    return verify_timeline_frozen_output(ordinary_product)


def test_ordinary_v12_honest_projection_agrees() -> None:
    composition, expected = _build_two_source_fixture()
    projection = timeline_ordinary_history_composition_output_projection(
        composition,
        expected_population=expected,
        original_custody=_fixture_custody(composition, expected),
    )
    verify = _verify_ordinary_v12_projection(projection)
    assert type(verify) is TimelineOutputVerificationAgreement


def test_ordinary_v12_refuses_reordered_retained_accounts() -> None:
    composition, expected = _build_two_source_fixture()
    projection = timeline_ordinary_history_composition_output_projection(
        composition,
        expected_population=expected,
        original_custody=_fixture_custody(composition, expected),
    )
    accounts = list(projection["retained_source_accounts"])
    projection["retained_source_accounts"] = [accounts[1], accounts[0], accounts[2]]
    verify = _verify_ordinary_v12_projection(projection)
    assert type(verify) is TimelineOutputVerificationDisagreement


def test_ordinary_v12_refuses_exchanged_source_rows() -> None:
    composition, expected = _build_two_source_fixture()
    projection = timeline_ordinary_history_composition_output_projection(
        composition,
        expected_population=expected,
        original_custody=_fixture_custody(composition, expected),
    )
    row_a = copy.deepcopy(projection["retained_source_accounts"][0])
    row_b = copy.deepcopy(projection["retained_source_accounts"][1])
    row_a["source_work_id"] = row_b["source_work_id"]
    row_b["source_work_id"] = composition.retained_source_accounts[0].source_work_id
    projection["retained_source_accounts"][0] = row_a
    projection["retained_source_accounts"][1] = row_b
    verify = _verify_ordinary_v12_projection(projection)
    assert type(verify) is TimelineOutputVerificationDisagreement


def test_ordinary_v12_refuses_rerooted_history_input_account() -> None:
    composition, expected = _build_two_source_fixture()
    projection = timeline_ordinary_history_composition_output_projection(
        composition,
        expected_population=expected,
        original_custody=_fixture_custody(composition, expected),
    )
    row = copy.deepcopy(projection["retained_source_accounts"][0])
    row["history_input_account_root"] = "sha256:" + ("11" * 32)
    projection["retained_source_accounts"][0] = row
    verify = _verify_ordinary_v12_projection(projection)
    assert type(verify) is TimelineOutputVerificationDisagreement


def test_ordinary_v12_refuses_changed_selected_work_ids() -> None:
    composition, expected = _build_two_source_fixture()
    projection = timeline_ordinary_history_composition_output_projection(
        composition,
        expected_population=expected,
        original_custody=_fixture_custody(composition, expected),
    )
    work_ids = list(projection["selected_source_work_ids"])
    work_ids[0] = "2099/999"
    projection["selected_source_work_ids"] = work_ids
    verify = _verify_ordinary_v12_projection(projection)
    assert type(verify) is TimelineOutputVerificationDisagreement


def test_ordinary_v12_refuses_reordered_selected_work_ids() -> None:
    composition, expected = _build_two_source_fixture()
    projection = timeline_ordinary_history_composition_output_projection(
        composition,
        expected_population=expected,
        original_custody=_fixture_custody(composition, expected),
    )
    work_ids = list(projection["selected_source_work_ids"])
    work_ids[0], work_ids[1] = work_ids[1], work_ids[0]
    projection["selected_source_work_ids"] = work_ids
    verify = _verify_ordinary_v12_projection(projection)
    assert type(verify) is TimelineOutputVerificationDisagreement


def _composition_with_migration_intervals(
    migrations: tuple[MigrationEvent, ...],
) -> tuple[
    TimelineOrdinaryHistoryComposition,
    TimelineOrdinaryHistoryCompositionExpectedPopulation,
]:
    from lawvm.core.timeline_results import (
        _reconstruct_ordinary_history_interval_occurrence_assignments,
    )

    compiler_root, base_value_root, base_snapshot = _compiler_footing()
    composition, expected = _build_two_source_fixture(
        compiler_root=compiler_root,
        base_value_root=base_value_root,
        base_snapshot=base_snapshot,
    )
    assignments = _reconstruct_ordinary_history_interval_occurrence_assignments(
        selected_source_work_ids=expected.selected_source_work_ids,
        operations=(),
        temporal_events=(),
        migration_events=migrations,
    )
    interval_rows = []
    for interval, (ops, events, migration_roots) in zip(
        composition.ordinary_intervals,
        assignments,
        strict=True,
    ):
        interval_rows.append(
            dataclasses.replace(
                interval,
                operation_occurrence_roots=ops,
                temporal_event_occurrence_roots=events,
                migration_event_occurrence_roots=migration_roots,
            )
        )
    intervals = tuple(interval_rows)
    expected = dataclasses.replace(expected, ordinary_intervals=intervals)
    composition = TimelineOrdinaryHistoryComposition(
        expected_population=expected,
        ordinary_intervals=intervals,
        retained_source_accounts=composition.retained_source_accounts,
    )
    return composition, expected


_SPARSE_BASE = "sha256:" + ("aa" * 32)
_SPARSE_COMPILER = "sha256:" + ("cc" * 32)
_SPARSE_VALUE = "sha256:" + ("dd" * 32)
_SPARSE_SELECTED = tuple(f"202{i}/10" for i in range(5))


def _sparse_candidate(
    *,
    selected: tuple[str, ...] = _SPARSE_SELECTED,
    accounts: dict[str, TimelineCheckedTransitionHistoryInputAccount] | None = None,
    state_roots: tuple[str, ...] | None = None,
) -> tuple[
    TimelineOrdinaryHistoryComposition,
    TimelineOrdinaryHistoryCompositionExpectedPopulation,
    TimelineOrdinaryHistoryOriginalCustody,
]:
    """Five selected sources, accounts on two; every candidate root regenerated."""

    if accounts is None:
        accounts = {
            _SPARSE_SELECTED[0]: _source_account(_SPARSE_SELECTED[0]),
            _SPARSE_SELECTED[2]: _source_account(_SPARSE_SELECTED[2]),
        }
    composition, expected = _assemble_population(
        selected,
        accounts,
        compiler_root=_SPARSE_COMPILER,
        base_value_root=_SPARSE_VALUE,
        base_snapshot=_SPARSE_BASE,
        state_roots=state_roots,
    )
    return composition, expected, _custody_for(expected, accounts)


def _coherent_projection_with_original_custody_fixed(
    composition: TimelineOrdinaryHistoryComposition,
    expected: TimelineOrdinaryHistoryCompositionExpectedPopulation,
    candidate_custody: TimelineOrdinaryHistoryOriginalCustody,
    original_custody: TimelineOrdinaryHistoryOriginalCustody,
) -> dict[str, object]:
    """Fully regenerated candidate; only the frozen original custody is kept."""

    projection = timeline_ordinary_history_composition_output_projection(
        composition,
        expected_population=expected,
        original_custody=candidate_custody,
    )
    projection["original_custody"] = timeline_ordinary_history_original_custody_projection(
        original_custody
    )
    return projection


def _verify_detail(
    verify: TimelineOutputVerificationAgreement | TimelineOutputVerificationDisagreement,
) -> str:
    assert type(verify) is TimelineOutputVerificationDisagreement
    return f"{verify.path}: {verify.detail}"


def test_ordinary_v12_refuses_coherent_accountless_source_substitution() -> None:
    """HIGH-2: rebuild every candidate root; the original custody stays fixed."""

    honest, honest_expected, original = _sparse_candidate()
    honest_projection = timeline_ordinary_history_composition_output_projection(
        honest,
        expected_population=honest_expected,
        original_custody=original,
    )
    assert type(_verify_ordinary_v12_projection(honest_projection)) is (
        TimelineOutputVerificationAgreement
    )
    substituted_selected = list(_SPARSE_SELECTED)
    substituted_selected[3] = "2099/999"  # an accountless slot
    forged, forged_expected, forged_custody = _sparse_candidate(
        selected=tuple(substituted_selected)
    )
    # Fully coherent: new subject, run root, intervals, population, composition.
    assert forged_expected.source_run_root != honest_expected.source_run_root
    assert forged.composition_root != honest.composition_root
    own_projection = timeline_ordinary_history_composition_output_projection(
        forged,
        expected_population=forged_expected,
        original_custody=forged_custody,
    )
    assert type(_verify_ordinary_v12_projection(own_projection)) is (
        TimelineOutputVerificationAgreement
    )
    fixed = _coherent_projection_with_original_custody_fixed(
        forged, forged_expected, forged_custody, original
    )
    verify = _verify_ordinary_v12_projection(fixed)
    assert "frozen original custody" in _verify_detail(verify)
    checked = check_timeline_ordinary_history_composition(
        forged,
        expected_population=forged_expected,
        original_custody=original,
    )
    assert type(checked) is TimelineOrdinaryHistoryCompositionDisagreement
    assert checked.code.value == "original_custody"


def test_ordinary_v12_refuses_coherent_influence_terminal_substitution() -> None:
    """HIGH-2: substitute a valid terminal, regenerate every root, keep original."""

    honest, honest_expected, original = _sparse_candidate()
    replaced_work = _SPARSE_SELECTED[0]
    substitute = _source_account(replaced_work, tag_suffix="-substituted")
    honest_account = honest.retained_source_accounts[0].account
    assert (
        substitute.influence_account.influence_account_root
        != honest_account.influence_account.influence_account_root
    )
    assert substitute.history_input_account_root != honest_account.history_input_account_root
    forged, forged_expected, forged_custody = _sparse_candidate(
        accounts={
            replaced_work: substitute,
            _SPARSE_SELECTED[2]: _source_account(_SPARSE_SELECTED[2]),
        }
    )
    own_projection = timeline_ordinary_history_composition_output_projection(
        forged,
        expected_population=forged_expected,
        original_custody=forged_custody,
    )
    assert type(_verify_ordinary_v12_projection(own_projection)) is (
        TimelineOutputVerificationAgreement
    )
    fixed = _coherent_projection_with_original_custody_fixed(
        forged, forged_expected, forged_custody, original
    )
    verify = _verify_ordinary_v12_projection(fixed)
    detail = _verify_detail(verify)
    # The candidate's substituted roots are checked against the original
    # custody's own terminal bodies, so they fail before any later join.
    assert "does not reconstruct from unresolved terminals" in detail or (
        "frozen original custody" in detail
    )
    checked = check_timeline_ordinary_history_composition(
        forged,
        expected_population=forged_expected,
        original_custody=original,
    )
    assert type(checked) is TimelineOrdinaryHistoryCompositionDisagreement
    assert checked.code.value == "original_custody"
    assert "terminal bodies" in checked.detail or "roots" in checked.detail


def test_ordinary_v12_refuses_coherent_dropped_positive_account() -> None:
    """A regenerated candidate that forgets one retained account still disagrees."""

    three = {
        work_id: _source_account(work_id)
        for work_id in (_SPARSE_SELECTED[0], _SPARSE_SELECTED[2], _SPARSE_SELECTED[4])
    }
    _honest, _expected, original = _sparse_candidate(accounts=three)
    two = {
        work_id: _source_account(work_id)
        for work_id in (_SPARSE_SELECTED[0], _SPARSE_SELECTED[2])
    }
    forged, forged_expected, forged_custody = _sparse_candidate(accounts=two)
    assert len(forged.retained_source_accounts) == 2
    fixed = _coherent_projection_with_original_custody_fixed(
        forged, forged_expected, forged_custody, original
    )
    assert "frozen original custody" in _verify_detail(
        _verify_ordinary_v12_projection(fixed)
    )


def test_ordinary_v12_refuses_coherent_process_state_chain_substitution() -> None:
    honest, honest_expected, original = _sparse_candidate()
    forged_states = list((_SPARSE_BASE,) * (len(_SPARSE_SELECTED) + 2))
    forged_states[3] = "sha256:" + ("ee" * 32)  # a returned parent state
    forged_states[4] = "sha256:" + ("ee" * 32)
    forged, forged_expected, forged_custody = _sparse_candidate(
        state_roots=tuple(forged_states)
    )
    assert forged.composition_root != honest.composition_root
    assert honest_expected.base_snapshot_root == forged_expected.base_snapshot_root
    fixed = _coherent_projection_with_original_custody_fixed(
        forged, forged_expected, forged_custody, original
    )
    verify = _verify_ordinary_v12_projection(fixed)
    assert "frozen original process custody" in _verify_detail(verify) or (
        "frozen original custody" in _verify_detail(verify)
    )
    checked = check_timeline_ordinary_history_composition(
        forged,
        expected_population=forged_expected,
        original_custody=original,
    )
    assert type(checked) is TimelineOrdinaryHistoryCompositionDisagreement
    assert checked.code.value == "original_custody"


def test_ordinary_v12_refuses_coherent_footing_substitution() -> None:
    honest, honest_expected, original = _sparse_candidate()
    forged_states = list((_SPARSE_BASE,) * (len(_SPARSE_SELECTED) + 2))
    forged_states[0] = "sha256:" + ("ee" * 32)
    forged_states[1] = "sha256:" + ("ee" * 32)
    forged, forged_expected, forged_custody = _sparse_candidate(
        state_roots=tuple(forged_states)
    )
    fixed = _coherent_projection_with_original_custody_fixed(
        forged, forged_expected, forged_custody, original
    )
    assert "frozen original custody" in _verify_detail(
        _verify_ordinary_v12_projection(fixed)
    )


def test_ordinary_v12_original_custody_tamper_without_terminal_bodies_refuses() -> None:
    composition, expected = _build_two_source_fixture()
    custody = _fixture_custody(composition, expected)
    projection = timeline_ordinary_history_composition_output_projection(
        composition,
        expected_population=expected,
        original_custody=custody,
    )
    tampered = copy.deepcopy(projection)
    slot = tampered["original_custody"]["source_slots"][0]
    slot["history_account"]["history_input"]["unresolved_terminals"] = []
    assert "original_custody.source_slots[0]" in _verify_detail(
        _verify_ordinary_v12_projection(tampered)
    )


def test_ordinary_v12_binding_anchors_original_custody_outside_the_product() -> None:
    """Verifier is product-only; the compiler-retained custody root is the anchor."""

    honest, honest_expected, original = _sparse_candidate()
    forged, forged_expected, forged_custody = _sparse_candidate(
        accounts={
            _SPARSE_SELECTED[0]: _source_account(_SPARSE_SELECTED[0], tag_suffix="-x"),
            _SPARSE_SELECTED[2]: _source_account(_SPARSE_SELECTED[2]),
        }
    )
    forged_projection = timeline_ordinary_history_composition_output_projection(
        forged,
        expected_population=forged_expected,
        original_custody=forged_custody,
    )
    compiled = compile_timelines_ex(_statute(statute_id=_AFFECTED), [])
    forged_product = _product_with_ordinary_profile(
        _frozen_product(compiled), forged_projection
    )
    verify = verify_timeline_frozen_output(forged_product)
    assert type(verify) is TimelineOutputVerificationAgreement  # self-consistent product
    honest_projection = timeline_ordinary_history_composition_output_projection(
        honest,
        expected_population=honest_expected,
        original_custody=original,
    )
    refused = bind_ordinary_history_composition_to_frozen_output(
        composition_expectation=canonical_json_bytes(forged_projection),
        expected_composition_root=forged.composition_root,
        expected_original_custody_root=original.custody_root,
        product=forged_product,
        output_verification=verify,
    )
    assert type(refused) is TimelineOrdinaryHistoryOutputBindingDisagreement
    assert refused.path == "original_custody"
    honest_product = _product_with_ordinary_profile(
        _frozen_product(compiled), honest_projection
    )
    honest_verify = verify_timeline_frozen_output(honest_product)
    assert type(honest_verify) is TimelineOutputVerificationAgreement
    accepted = bind_ordinary_history_composition_to_frozen_output(
        composition_expectation=canonical_json_bytes(honest_projection),
        expected_composition_root=honest.composition_root,
        expected_original_custody_root=original.custody_root,
        product=honest_product,
        output_verification=honest_verify,
    )
    assert type(accepted) is TimelineOrdinaryHistoryOutputBindingAgreement


def test_compile_timelines_ex_requires_and_enforces_original_custody() -> None:
    compiler_root, base_value_root, base_snapshot = _compiler_footing()
    composition, expected = _build_two_source_fixture(
        compiler_root=compiler_root,
        base_value_root=base_value_root,
        base_snapshot=base_snapshot,
    )
    with pytest.raises(ValueError, match="original selected-source and process custody"):
        compile_timelines_ex(
            _statute(statute_id=_AFFECTED),
            [],
            ordinary_history_composition=composition,
            ordinary_history_composition_expected_population=expected,
        )
    work_a, work_b, work_c = expected.selected_source_work_ids
    forged, forged_expected = _assemble_population(
        (work_a, work_b, "2099/999"),
        {
            work_a: _source_account(work_a),
            work_b: _source_account(work_b),
            "2099/999": _source_account("2099/999"),
        },
        compiler_root=compiler_root,
        base_value_root=base_value_root,
        base_snapshot=base_snapshot,
    )
    with pytest.raises(ValueError, match="original_custody"):
        compile_timelines_ex(
            _statute(statute_id=_AFFECTED),
            [],
            ordinary_history_composition=forged,
            ordinary_history_composition_expected_population=forged_expected,
            ordinary_history_original_custody=_fixture_custody(composition, expected),
        )


def test_ordinary_source_subject_is_the_work_pair_not_its_position() -> None:
    first = _timeline_ordinary_history_source_subject_root(
        source_work_id="2020/100", affected_work_id=_AFFECTED
    )
    assert first == _timeline_ordinary_history_source_subject_root(
        source_work_id="2020/100", affected_work_id=_AFFECTED
    )
    composition, expected = _build_two_source_fixture()
    custody = _fixture_custody(composition, expected)
    reordered = dataclasses.replace(
        custody,
        source_slots=(custody.source_slots[1], custody.source_slots[0], custody.source_slots[2]),
    )
    assert set(reordered.selected_source_subject_roots) == set(
        custody.selected_source_subject_roots
    )
    assert reordered.source_run_root != custody.source_run_root


def test_ordinary_v12_body_less_influence_edit_still_refuses() -> None:
    composition, expected = _build_two_source_fixture()
    projection = timeline_ordinary_history_composition_output_projection(
        composition,
        expected_population=expected,
        original_custody=_fixture_custody(composition, expected),
    )
    donor = _source_account("2099/888")
    row = copy.deepcopy(projection["retained_source_accounts"][0])
    history = copy.deepcopy(row["history_input"])
    history["influence_account_root"] = donor.influence_account.influence_account_root
    row["history_input"] = history
    row["influence_account_root"] = donor.influence_account.influence_account_root
    projection["retained_source_accounts"][0] = row
    verify = _verify_ordinary_v12_projection(projection)
    assert type(verify) is TimelineOutputVerificationDisagreement


def test_ordinary_v12_refuses_carried_migrations_without_declared_producers() -> None:
    """Ordinary v12 is refusal-only: nonempty declared migration producers are forbidden."""
    migration_a = MigrationEvent(
        event_id="mig:2020/100:section:1→section:2",
        kind="renumber",
        from_address=LegalAddress(path=(("section", "1"),)),
        to_address=LegalAddress(path=(("section", "2"),)),
        effective="2020-01-01",
        source_statute="2020/100",
    )
    composition, expected = _composition_with_migration_intervals((migration_a,))
    projection = timeline_ordinary_history_composition_output_projection(
        composition,
        expected_population=expected,
        original_custody=_fixture_custody(composition, expected),
    )
    verify = _verify_ordinary_v12_projection(projection)
    assert type(verify) is TimelineOutputVerificationDisagreement


def test_ordinary_profile_rejects_checked_v11_mislabel() -> None:
    composition, expected = _build_two_source_fixture()
    projection = timeline_ordinary_history_composition_output_projection(
        composition,
        expected_population=expected,
        original_custody=_fixture_custody(composition, expected),
    )
    compiled = compile_timelines_ex(_statute(statute_id=_AFFECTED), [])
    product = _frozen_product(compiled)
    mislabeled = _product_with_zero_wave_influence_profile(product, projection)
    verify = verify_timeline_frozen_output(mislabeled)
    assert type(verify).__name__ == "TimelineOutputVerificationDisagreement"


def _custody_section(projection: dict[str, object]) -> dict[str, Any]:
    custody: Any = projection["original_custody"]
    assert type(custody) is dict
    return custody


def _projection_with_custody_edit(
    projection: dict[str, object],
    edit: Callable[[dict[str, Any]], None],
) -> dict[str, object]:
    """Edit the frozen custody section and coherently re-root only that section."""

    edited = copy.deepcopy(projection)
    custody = _custody_section(edited)
    edit(custody)
    custody["custody_root"] = timeline_identity_hash(
        {key: value for key, value in custody.items() if key != "custody_root"}
    )
    return edited


def _honest_sparse_projection() -> dict[str, object]:
    composition, expected, custody = _sparse_candidate()
    return timeline_ordinary_history_composition_output_projection(
        composition,
        expected_population=expected,
        original_custody=custody,
    )


def _first_account_row(custody: dict[str, Any]) -> dict[str, Any]:
    for slot in custody["source_slots"]:
        if slot["history_account"] is not None:
            return slot["history_account"]
    raise AssertionError("fixture custody retains no account")


def test_ordinary_v12_custody_carries_complete_unresolved_bodies() -> None:
    """Each positive account's custody row reconstructs every carried body."""

    projection = _honest_sparse_projection()
    assert type(_verify_ordinary_v12_projection(projection)) is (
        TimelineOutputVerificationAgreement
    )
    custody = _custody_section(projection)
    rows = [
        slot["history_account"]
        for slot in custody["source_slots"]
        if slot["history_account"] is not None
    ]
    assert rows
    for row in rows:
        assert len(row["unresolved_terminals"]) == row["influence_count"] >= 1
        # The generic frozen v4 history input carries no terminal bodies.
        assert "unresolved_terminals" not in row["history_input"]


@pytest.mark.parametrize("tamper", ("drop_all", "forge_body", "duplicate_body"))
def test_ordinary_v12_custody_refuses_tampered_unresolved_bodies(tamper: str) -> None:
    def edit(custody: dict[str, Any]) -> None:
        row = _first_account_row(custody)
        bodies = row["unresolved_terminals"]
        if tamper == "drop_all":
            row["unresolved_terminals"] = []
        elif tamper == "forge_body":
            bodies[0] = {**bodies[0], "reason_codes": ["forged_reason"]}
        else:
            row["unresolved_terminals"] = [*bodies, copy.deepcopy(bodies[0])]

    verify = _verify_ordinary_v12_projection(
        _projection_with_custody_edit(_honest_sparse_projection(), edit)
    )
    assert type(verify) is TimelineOutputVerificationDisagreement


def test_ordinary_v12_custody_refuses_bodies_for_zero_unresolved_population() -> None:
    projection = _honest_sparse_projection()
    custody = _custody_section(projection)
    donor = _first_account_row(custody)
    body = copy.deepcopy(donor["unresolved_terminals"][0])
    accountless = next(
        index
        for index, slot in enumerate(custody["source_slots"])
        if slot["history_account"] is None
    )

    def zero_row(bodies: list[object]) -> Callable[[dict[str, Any]], None]:
        def edit(edited: dict[str, Any]) -> None:
            row = copy.deepcopy(donor)
            row["influence_count"] = 0
            row["history_input"] = None
            row["unresolved_terminals"] = bodies
            edited["source_slots"][accountless]["history_account"] = row

        return edit

    control = _verify_ordinary_v12_projection(
        _projection_with_custody_edit(projection, zero_row([]))
    )
    assert type(control) is TimelineOutputVerificationAgreement
    refused = _verify_ordinary_v12_projection(
        _projection_with_custody_edit(projection, zero_row([body]))
    )
    assert "carries no terminal bodies" in _verify_detail(refused)


def test_ordinary_v12_embedded_history_refuses_generic_v4_unresolved_payload() -> None:
    """The generic v4 history grammar admits no unresolved-terminal payload."""

    projection = copy.deepcopy(_honest_sparse_projection())
    rows: Any = projection["retained_source_accounts"]
    history = rows[0]["history_input"]
    custody = _custody_section(projection)
    history["unresolved_terminals"] = _first_account_row(custody)["unresolved_terminals"]
    verify = _verify_ordinary_v12_projection(projection)
    assert "unsupported fields" in _verify_detail(verify)


def test_ordinary_v12_custody_refuses_forged_receiving_input_root() -> None:
    def edit(custody: dict[str, Any]) -> None:
        custody["receiving_input_root"] = timeline_identity_hash({"forged": True})

    verify = _verify_ordinary_v12_projection(
        _projection_with_custody_edit(_honest_sparse_projection(), edit)
    )
    assert "receiving input root does not reconstruct" in _verify_detail(verify)


@pytest.mark.parametrize(
    "component",
    ("terminal_root", "finalization_root", "population_root", "prepared_input_root"),
)
def test_ordinary_v12_custody_root_commits_each_receiving_component(
    component: str,
) -> None:
    """Mutating a component commits to a different custody and input root."""

    _composition, expected, custody = _sparse_candidate()
    swapped = timeline_identity_hash({"swapped": component})
    if component == "terminal_root":
        slots = (
            dataclasses.replace(custody.source_slots[0], terminal_root=swapped),
            *custody.source_slots[1:],
        )
        mutated = dataclasses.replace(custody, source_slots=slots)
    elif component == "finalization_root":
        mutated = dataclasses.replace(
            custody,
            finalization=dataclasses.replace(
                custody.finalization, finalization_root=swapped
            ),
        )
    else:
        mutated = dataclasses.replace(custody, **{component: swapped})
    assert mutated.receiving_input_root != custody.receiving_input_root
    assert mutated.custody_root != custody.custody_root
