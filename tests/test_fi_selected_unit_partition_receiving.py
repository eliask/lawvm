"""Selected unit partition at the real FI parent receiving boundary.

A maintained selected-family invocation poisons predecessor normalization, so
its parser/operation partition is the selected whole-section Replace unit:
``FinlandSelectedUnitPartitionAgreement`` over the operands the producer
supplied to the unit compiler. The parent receiver reads the obligation from
the maintained registry for the frozen slot, rechecks the retained operands
through the owning checker, and joins them to the actual invocation subject
and to the checked history.

The protected transparent-family guard stays active: every capture asserts
the real replay still refuses at that guard. The capture wraps the product
assembly call only to keep the typed population and candidate the producer
handed to it; the guard runs unmodified. Each receiver call below is the
unstubbed production checker. No serving result is asserted.
"""

import dataclasses
from collections.abc import Iterator

import pytest

from lawvm.core.compile_result import StrictProfile
from lawvm.corpus_store import resolve_farchive_path
from lawvm.finland import replay_entrypoint as replay_entrypoint_module
from lawvm.finland.amendment_source_unit.selected_unit_partition import (
    FinlandSelectedUnitPartitionAgreement,
    FinlandSelectedUnitPartitionDisagreement,
    check_finland_selected_unit_partition,
)
from lawvm.finland.amendment_source_unit.unit_closed_evidence import (
    FinlandAmendmentUnitClosedEvidence,
)
from lawvm.finland.checked_transition_history_ingress import (
    FinlandParentCompositionReceivingCandidate,
    FinlandParentReceivingFindingCode,
    FinlandParentSourcePopulation,
    FinlandParentSourceProcessTerminal,
    FinlandParentSourceTerminalKind,
)
from lawvm.finland.checked_transition_history_ingress_check import (
    FinlandParentCompositionReceivingDisagreement,
    check_finland_parent_composition_receiving,
)
from lawvm.finland.consolidated_artifacts import ConsolidatedArtifactSelector
from lawvm.finland.amendment_source_unit.selected_unit_partition import (
    FinlandSourcePartitionResult,
)
from lawvm.finland.compiler_source_selection.selected_compilation_account import (
    SelectedCompilerSourceCompilationAccount,
)
from lawvm.finland.process_result_builder import FinlandProcessPhaseResult
from lawvm.finland.replay_product_assembly import ReplayProductAssemblyRequest
from lawvm.finland.replay_entrypoint import replay_xml
from lawvm.finland.replay_request import ReplayXmlRequest
from lawvm.finland.strict_profile import FINLAND_INGESTION_V1
from lawvm.finland.transparent_direct_section_family_assembly import (
    TransparentDirectSectionFamilyAssemblyRefusal,
)

_PAIRS = (("2023/127", "20260087"), ("2024/716", "20260100"))

_Capture = tuple[FinlandParentSourcePopulation, FinlandParentCompositionReceivingCandidate]


def _capture_with_guard_on(
    parent_id: str,
    oracle_tag: str,
    *,
    strict_profile: StrictProfile | None = FINLAND_INGESTION_V1,
) -> _Capture:
    """Run the real replay; keep the producer's population and candidate.

    The wrapped assembly call is the real one, so the protected guard runs
    and must refuse. Nothing downstream of the guard is reached.
    """

    if not resolve_farchive_path("finlex.farchive")[0].is_file():
        pytest.skip("data/finlex.farchive not present; corpus capture skipped")
    captured: list[object] = []
    real_assemble = replay_entrypoint_module.assemble_replay_products

    def observing_assemble(request: ReplayProductAssemblyRequest) -> object:
        captured.append(request.signals.parent_source_population)
        captured.append(request.signals.parent_receiving_candidate)
        return real_assemble(request)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(
            replay_entrypoint_module, "assemble_replay_products", observing_assemble
        )
        with pytest.raises(TransparentDirectSectionFamilyAssemblyRefusal):
            replay_xml(
                request=ReplayXmlRequest(
                    parent_id=parent_id,
                    mode="official_consolidation",
                    corpus=None,
                    quiet=True,
                    strict_profile=strict_profile,
                    oracle_selector=(
                        ConsolidatedArtifactSelector.exact_embedded_version(oracle_tag)
                    ),
                )
            )
    population, candidate = captured
    assert type(population) is FinlandParentSourcePopulation
    assert type(candidate) is FinlandParentCompositionReceivingCandidate
    return population, candidate


@pytest.fixture(scope="module")
def captures() -> Iterator[dict[str, _Capture]]:
    yield {parent: _capture_with_guard_on(parent, tag) for parent, tag in _PAIRS}


def _receive(
    population: FinlandParentSourcePopulation,
    candidate: FinlandParentCompositionReceivingCandidate,
) -> tuple[tuple[FinlandParentReceivingFindingCode, str], ...]:
    result = check_finland_parent_composition_receiving(
        expected_population=population,
        candidate=candidate,
    )
    # No prepared compiler-input relation is supplied here, so the overall
    # result is a refusal; the selected terminal's own findings are the subject.
    assert type(result) is FinlandParentCompositionReceivingDisagreement
    return tuple(
        (finding.code, finding.path)
        for finding in result.findings
        if finding.path.startswith("source_terminals[0]")
    )


def _rebuild_original(
    original: FinlandProcessPhaseResult,
    *,
    partition_rows: tuple[FinlandSourcePartitionResult, ...] | None = None,
    selected_accounts: tuple[SelectedCompilerSourceCompilationAccount, ...] | None = None,
) -> FinlandProcessPhaseResult:
    return FinlandProcessPhaseResult(
        output=original.output,
        findings=original.finding_ledger,
        temporal_events=original.temporal_events,
        migration_events=original.migration_events,
        source_effects=original.source_effects,
        effect_relations=original.effect_relations,
        effect_lifecycle_events=original.effect_lifecycle_events,
        expected_source_waves=original.expected_source_waves,
        checked_transition_history_evidence=original.checked_transition_history_evidence,
        composition_process_evidence=original.composition_process_evidence,
        source_formula_construction_accounts=original.source_formula_construction_accounts,
        selected_compiler_source_compilation_accounts=(
            original.selected_compiler_source_compilation_accounts
            if selected_accounts is None
            else selected_accounts
        ),
        parser_operation_partition_results=(
            original.parser_operation_partition_results
            if partition_rows is None
            else partition_rows
        ),
        original_operation_capture_refusal_accounts=original.original_operation_capture_refusal_accounts,
        parent_source_slots=original.parent_source_slots,
        source_compilation_history_accounts=original.source_compilation_history_accounts,
        amendment_vertical_shadow_observations=original.amendment_vertical_shadow_observations,
    )


def _with_terminal(
    candidate: FinlandParentCompositionReceivingCandidate,
    terminal: FinlandParentSourceProcessTerminal,
) -> FinlandParentCompositionReceivingCandidate:
    return dataclasses.replace(candidate, source_terminals=(terminal,))


def _with_partition_rows(
    candidate: FinlandParentCompositionReceivingCandidate,
    rows: tuple[FinlandSourcePartitionResult, ...],
) -> FinlandParentCompositionReceivingCandidate:
    terminal = candidate.source_terminals[0]
    original = terminal.original_process_result
    assert original is not None
    rebuilt = _rebuild_original(original, partition_rows=rows)
    return _with_terminal(
        candidate,
        dataclasses.replace(
            terminal,
            parser_operation_partition_results=rows,
            original_process_result=rebuilt,
        ),
    )


def _selected_unit_codes(
    findings: tuple[tuple[FinlandParentReceivingFindingCode, str], ...],
) -> set[FinlandParentReceivingFindingCode]:
    return {code for code, _path in findings}


@pytest.mark.parametrize(("parent_id", "_tag"), _PAIRS)
def test_selected_terminal_resolves_at_receiver_while_guard_refuses(
    captures: dict[str, _Capture], parent_id: str, _tag: str
) -> None:
    """Both maintained pairs: checked selected terminal, no terminal finding."""

    population, candidate = captures[parent_id]
    assert len(candidate.source_terminals) == 1
    terminal = candidate.source_terminals[0]
    assert terminal.terminal_kind is FinlandParentSourceTerminalKind.CHECKED
    (row,) = terminal.parser_operation_partition_results
    assert type(row) is FinlandSelectedUnitPartitionAgreement
    invocation = terminal.invocation_subject
    assert invocation is not None
    assert invocation.source_slot is population.source_slots[0]
    assert row.inputs.handoff_bundle is invocation.compiler_source_handoff
    checked = terminal.checked_wave_evidence
    assert checked is not None
    assert checked.ingress.checked_handoff.account is row.unit_value.compiled_product
    assert _receive(population, candidate) == ()


def test_pairs_are_materially_different_selected_units(
    captures: dict[str, _Capture],
) -> None:
    """2026/100 is a different profile, parent and member population."""

    rows = []
    for parent_id, _tag in _PAIRS:
        row = captures[parent_id][1].source_terminals[0].parser_operation_partition_results[0]
        assert type(row) is FinlandSelectedUnitPartitionAgreement
        rows.append(row)
    first, second = rows
    assert first.inputs.plan_account.subject.profile_id != (
        second.inputs.plan_account.subject.profile_id
    )
    assert first.unit_value.member_population.population_root != (
        second.unit_value.member_population.population_root
    )


def test_missing_partition_member_refused(captures: dict[str, _Capture]) -> None:
    population, candidate = captures["2023/127"]
    codes = _selected_unit_codes(_receive(population, _with_partition_rows(candidate, ())))
    assert FinlandParentReceivingFindingCode.SELECTED_UNIT_PARTITION in codes


def test_duplicate_partition_member_refused(captures: dict[str, _Capture]) -> None:
    population, candidate = captures["2023/127"]
    (row,) = candidate.source_terminals[0].parser_operation_partition_results
    codes = _selected_unit_codes(
        _receive(population, _with_partition_rows(candidate, (row, row)))
    )
    assert FinlandParentReceivingFindingCode.SELECTED_UNIT_PARTITION in codes


def test_substituted_partition_from_other_real_run_refused(
    captures: dict[str, _Capture],
) -> None:
    """A genuine, self-consistent Agreement from 2026/100 cannot stand for 2026/87."""

    population, candidate = captures["2023/127"]
    foreign = captures["2024/716"][1].source_terminals[0].parser_operation_partition_results
    assert type(foreign[0]) is FinlandSelectedUnitPartitionAgreement
    assert type(check_finland_selected_unit_partition(foreign[0].inputs)) is (
        FinlandSelectedUnitPartitionAgreement
    )
    findings = _receive(population, _with_partition_rows(candidate, foreign))
    paths = {
        path
        for code, path in findings
        if code is FinlandParentReceivingFindingCode.SELECTED_UNIT_PARTITION
    }
    assert "source_terminals[0].parser_operation_partition_results[0].inputs" in paths
    assert (
        "source_terminals[0].parser_operation_partition_results[0].inputs.handoff_bundle"
        in paths
    )


def test_equal_content_handoff_copy_is_not_the_invocation_handoff(
    captures: dict[str, _Capture],
) -> None:
    population, candidate = captures["2023/127"]
    (row,) = candidate.source_terminals[0].parser_operation_partition_results
    assert type(row) is FinlandSelectedUnitPartitionAgreement
    copied_inputs = dataclasses.replace(
        row.inputs, handoff_bundle=dataclasses.replace(row.inputs.handoff_bundle)
    )
    substituted = dataclasses.replace(row, inputs=copied_inputs)
    findings = _receive(population, _with_partition_rows(candidate, (substituted,)))
    assert (
        FinlandParentReceivingFindingCode.SELECTED_UNIT_PARTITION,
        "source_terminals[0].parser_operation_partition_results[0].inputs.handoff_bundle",
    ) in findings


def test_claimed_agreement_with_contradicting_operands_is_rechecked(
    captures: dict[str, _Capture],
) -> None:
    """A caller-built Agreement whose formula evidence is gone does not recheck."""

    population, candidate = captures["2023/127"]
    (row,) = candidate.source_terminals[0].parser_operation_partition_results
    assert type(row) is FinlandSelectedUnitPartitionAgreement
    closed = row.inputs.closed_evidence
    stripped = dataclasses.replace(
        row,
        inputs=dataclasses.replace(
            row.inputs,
            closed_evidence=FinlandAmendmentUnitClosedEvidence(
                receiving_agreement=closed.receiving_agreement,
                eligibility_agreement=closed.eligibility_agreement,
                formula_account=None,
            ),
        ),
    )
    assert type(check_finland_selected_unit_partition(stripped.inputs)) is (
        FinlandSelectedUnitPartitionDisagreement
    )
    findings = _receive(population, _with_partition_rows(candidate, (stripped,)))
    assert (
        FinlandParentReceivingFindingCode.SELECTED_UNIT_PARTITION,
        "source_terminals[0].parser_operation_partition_results[0]",
    ) in findings


def test_removed_invocation_subject_refused(captures: dict[str, _Capture]) -> None:
    population, candidate = captures["2023/127"]
    terminal = dataclasses.replace(candidate.source_terminals[0], invocation_subject=None)
    findings = _receive(population, _with_terminal(candidate, terminal))
    assert (
        FinlandParentReceivingFindingCode.INVOCATION_SUBJECT,
        "source_terminals[0].invocation_subject",
    ) in findings
    assert FinlandParentReceivingFindingCode.SELECTED_UNIT_PARTITION in (
        _selected_unit_codes(findings)
    )


def test_invocation_without_handoff_refused(captures: dict[str, _Capture]) -> None:
    population, candidate = captures["2023/127"]
    terminal = candidate.source_terminals[0]
    assert terminal.invocation_subject is not None
    terminal = dataclasses.replace(
        terminal,
        invocation_subject=dataclasses.replace(
            terminal.invocation_subject, compiler_source_handoff=None
        ),
    )
    findings = _receive(population, _with_terminal(candidate, terminal))
    assert (
        FinlandParentReceivingFindingCode.INVOCATION_SUBJECT,
        "source_terminals[0].invocation_subject.compiler_source_handoff",
    ) in findings


def test_removed_checked_history_refused(captures: dict[str, _Capture]) -> None:
    population, candidate = captures["2023/127"]
    terminal = dataclasses.replace(
        candidate.source_terminals[0],
        checked_wave_evidence=None,
        expected_source_wave=None,
    )
    findings = _receive(population, _with_terminal(candidate, terminal))
    assert (
        FinlandParentReceivingFindingCode.SELECTED_UNIT_PARTITION,
        "source_terminals[0].checked_wave_evidence",
    ) in findings


def test_removed_selected_compilation_account_refused(
    captures: dict[str, _Capture],
) -> None:
    population, candidate = captures["2023/127"]
    terminal = candidate.source_terminals[0]
    original = terminal.original_process_result
    assert original is not None
    terminal = dataclasses.replace(
        terminal,
        original_process_result=_rebuild_original(
            original, selected_accounts=()
        ),
    )
    findings = _receive(population, _with_terminal(candidate, terminal))
    assert (
        FinlandParentReceivingFindingCode.SELECTED_UNIT_PARTITION,
        "source_terminals[0].selected_compiler_source_compilation_accounts",
    ) in findings


def test_downgraded_kind_with_selected_partition_refused(
    captures: dict[str, _Capture],
) -> None:
    population, candidate = captures["2023/127"]
    terminal = dataclasses.replace(
        candidate.source_terminals[0],
        terminal_kind=FinlandParentSourceTerminalKind.ORDINARY,
        checked_wave_evidence=None,
        expected_source_wave=None,
    )
    findings = _receive(population, _with_terminal(candidate, terminal))
    assert (
        FinlandParentReceivingFindingCode.SELECTED_UNIT_PARTITION,
        "source_terminals[0].terminal_kind",
    ) in findings


def test_withheld_selected_compilation_stays_unresolved_without_partition() -> None:
    """No strict profile: selected compilation is withheld, no unit partition exists.

    The terminal stays an ordinary UNRESOLVED disposition; nothing in the
    receiver turns the missing partition into checked participation.
    """

    population, candidate = _capture_with_guard_on(
        "2023/127", "20260087", strict_profile=None
    )
    terminal = candidate.source_terminals[0]
    assert terminal.terminal_kind is FinlandParentSourceTerminalKind.UNRESOLVED
    assert not any(
        type(row) is FinlandSelectedUnitPartitionAgreement
        for row in terminal.parser_operation_partition_results
    )
    assert terminal.checked_wave_evidence is None
    codes = _selected_unit_codes(_receive(population, candidate))
    assert FinlandParentReceivingFindingCode.SOURCE_TERMINAL_UNRESOLVED in codes
