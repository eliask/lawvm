"""Core ordinary-history composition: checker, frozen v12 profile, adversarial pins."""

import copy
import dataclasses
import json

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
    TimelineRequiredEffectInfluenceAccount,
    check_timeline_ordinary_history_composition,
    timeline_ordinary_history_composition_output_projection,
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
) -> TimelineCheckedTransitionHistoryInputAccount:
    terminals = tuple(
        _unresolved(
            _K.SOURCE_COMPILATION_UNIT_UNRESOLVED,
            tag=f"{work_id}-{index}",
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
    subjects = tuple(
        _timeline_ordinary_history_source_subject_root(
            source_work_id=work_id,
            affected_work_id=_AFFECTED,
            order_index=index,
        )
        for index, work_id in enumerate(selected)
    )
    source_run_root = _timeline_ordinary_history_source_run_root(
        selected_source_work_ids=selected,
        selected_source_subject_roots=subjects,
    )
    account_a = _source_account(work_a)
    account_b = _source_account(work_b)
    account_c = _source_account(work_c)
    retained = (
        TimelineOrdinaryHistoryCompositionRetainedSourceAccount(
            source_work_id=work_a,
            source_subject_root=subjects[0],
            account=account_a,
        ),
        TimelineOrdinaryHistoryCompositionRetainedSourceAccount(
            source_work_id=work_b,
            source_subject_root=subjects[1],
            account=account_b,
        ),
        TimelineOrdinaryHistoryCompositionRetainedSourceAccount(
            source_work_id=work_c,
            source_subject_root=subjects[2],
            account=account_c,
        ),
    )
    intervals = (
        _interval(before=None, after=subjects[0], base_snapshot=base_snapshot),
        _interval(before=subjects[0], after=subjects[1], base_snapshot=base_snapshot),
        _interval(before=subjects[1], after=subjects[2], base_snapshot=base_snapshot),
        _interval(before=subjects[2], after=None, base_snapshot=base_snapshot),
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
        influence_only_unresolved_source_subject_root=(
            subjects[2] if with_unresolved_companion else None
        ),
    )
    composition = TimelineOrdinaryHistoryComposition(
        expected_population=expected,
        ordinary_intervals=intervals,
        retained_source_accounts=retained,
    )
    return composition, expected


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
            order_index=index,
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
    )
    compiled = compile_timelines_ex(_statute(statute_id=_AFFECTED), [])
    product = _frozen_product(compiled)
    ordinary_product = _product_with_ordinary_profile(product, projection)
    verify = verify_timeline_frozen_output(ordinary_product)
    assert type(verify) is TimelineOutputVerificationAgreement
    bind = bind_ordinary_history_composition_to_frozen_output(
        composition_expectation=canonical_json_bytes(projection),
        expected_composition_root=composition.composition_root,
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
            order_index=index,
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
    )
    verify = _verify_ordinary_v12_projection(projection)
    assert type(verify) is TimelineOutputVerificationAgreement


def test_ordinary_v12_refuses_reordered_retained_accounts() -> None:
    composition, expected = _build_two_source_fixture()
    projection = timeline_ordinary_history_composition_output_projection(
        composition,
        expected_population=expected,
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


def test_ordinary_v12_refuses_stale_source_run_root_after_coherent_reroot() -> None:
    """Coherent candidate regen must not keep an opaque stale source_run_root."""
    base_snapshot = "sha256:" + ("aa" * 32)
    compiler_root = "sha256:" + ("cc" * 32)
    base_value_root = "sha256:" + ("dd" * 32)
    selected = tuple(f"202{i}/10" for i in range(5))
    subjects = tuple(
        _timeline_ordinary_history_source_subject_root(
            source_work_id=work_id,
            affected_work_id=_AFFECTED,
            order_index=index,
        )
        for index, work_id in enumerate(selected)
    )
    honest_source_run_root = _timeline_ordinary_history_source_run_root(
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
    intervals = (
        _interval(before=None, after=subjects[0], base_snapshot=base_snapshot),
        _interval(before=subjects[0], after=subjects[1], base_snapshot=base_snapshot),
        _interval(before=subjects[1], after=subjects[2], base_snapshot=base_snapshot),
        _interval(before=subjects[2], after=subjects[3], base_snapshot=base_snapshot),
        _interval(before=subjects[3], after=subjects[4], base_snapshot=base_snapshot),
        _interval(before=subjects[4], after=None, base_snapshot=base_snapshot),
    )
    expected_accounts = tuple(
        TimelineOrdinaryHistoryCompositionExpectedRetainedAccount(
            source_work_id=row.source_work_id,
            source_subject_root=row.source_subject_root,
            history_input_account_root=row.account.history_input_account_root,
            influence_account_root=row.account.influence_account.influence_account_root,
            influence_count=row.account.influence_count,
        )
        for row in retained_rows
    )
    expected = TimelineOrdinaryHistoryCompositionExpectedPopulation(
        affected_work_id=_AFFECTED,
        selected_source_work_ids=selected,
        selected_source_subject_roots=subjects,
        source_run_root=honest_source_run_root,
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
        retained_source_accounts=tuple(retained_rows),
    )
    projection = timeline_ordinary_history_composition_output_projection(
        composition,
        expected_population=expected,
    )
    changed_selected = list(selected)
    changed_selected[3] = "2099/999"
    changed_subjects = list(subjects)
    changed_subjects[3] = _timeline_ordinary_history_source_subject_root(
        source_work_id=changed_selected[3],
        affected_work_id=_AFFECTED,
        order_index=3,
    )
    projection["selected_source_work_ids"] = changed_selected
    projection["selected_source_subject_roots"] = changed_subjects
    projection["source_run_root"] = honest_source_run_root
    verify = _verify_ordinary_v12_projection(projection)
    assert type(verify) is TimelineOutputVerificationDisagreement


def test_ordinary_v12_refuses_substituted_influence_without_terminal_bodies() -> None:
    composition, expected = _build_two_source_fixture()
    projection = timeline_ordinary_history_composition_output_projection(
        composition,
        expected_population=expected,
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
    )
    verify = _verify_ordinary_v12_projection(projection)
    assert type(verify) is TimelineOutputVerificationDisagreement


def test_ordinary_profile_rejects_checked_v11_mislabel() -> None:
    composition, expected = _build_two_source_fixture()
    projection = timeline_ordinary_history_composition_output_projection(
        composition,
        expected_population=expected,
    )
    compiled = compile_timelines_ex(_statute(statute_id=_AFFECTED), [])
    product = _frozen_product(compiled)
    mislabeled = _product_with_zero_wave_influence_profile(product, projection)
    verify = verify_timeline_frozen_output(mislabeled)
    assert type(verify).__name__ == "TimelineOutputVerificationDisagreement"
