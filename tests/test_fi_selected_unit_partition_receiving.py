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
from collections.abc import Callable, Iterator
from typing import NoReturn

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
    FinlandParentCompositionReceivingAgreement,
    FinlandParentCompositionReceivingDisagreement,
    adapt_finland_parent_receiving_to_core_input,
    check_finland_parent_composition_receiving,
    check_finland_parent_neutral_original_copy,
)
from lawvm.finland.consolidated_artifacts import ConsolidatedArtifactSelector
from lawvm.finland.amendment_source_unit.selected_unit_partition import (
    FinlandSourcePartitionResult,
)
from lawvm.finland.compiler_source_selection.selected_compilation_account import (
    SelectedCompilerSourceCompilationAccount,
    build_selected_compilation_account_consumed,
    recompute_occurrence_population_root,
)
from lawvm.core.branch_authority import BranchContext
from lawvm.core.timeline_results import TimelineParentCompilerInputRelation
from lawvm.finland import checked_transition_history_ingress as ingress_module
from lawvm.finland.amendment_source_unit import (
    build_checked_handoff_from_unit as checked_handoff_module,
)
from lawvm.finland.amendment_source_unit import (
    selected_unit_partition as selected_unit_partition_module,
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


@pytest.mark.parametrize(
    "kind",
    (FinlandParentSourceTerminalKind.ORDINARY, FinlandParentSourceTerminalKind.UNRESOLVED),
)
def test_downgraded_kind_with_selected_partition_refused(
    captures: dict[str, _Capture], kind: FinlandParentSourceTerminalKind
) -> None:
    """The registry fixes the obligation; no non-checked disposition waives it."""

    population, candidate = captures["2023/127"]
    terminal = dataclasses.replace(
        candidate.source_terminals[0],
        terminal_kind=kind,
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


_FAKE_IDS = ("sha256:" + "0" * 64, "sha256:" + "1" * 64)


@pytest.mark.parametrize("forge_roots", (True, False), ids=("full_forgery", "population_only"))
def test_forged_self_consistent_consumed_account_refused(
    captures: dict[str, _Capture], forge_roots: bool
) -> None:
    """A self-consistent CONSUMED account must be the population the unit consumed.

    The account's own roots recompute and the read root is the real one; the
    occurrence population (and, in the full forgery, the input root and policy
    fingerprint) is fabricated.
    """

    population, candidate = captures["2023/127"]
    terminal = candidate.source_terminals[0]
    original = terminal.original_process_result
    assert original is not None
    (genuine,) = original.selected_compiler_source_compilation_accounts
    assert genuine.read_account_root is not None
    assert genuine.input_root is not None
    assert genuine.effective_policy_fingerprint is not None
    owner_root = "forged-owner"
    forged = build_selected_compilation_account_consumed(
        selected_amendment_id=genuine.selected_amendment_id,
        parent_id=genuine.parent_id,
        input_root="sha256:" + "f" * 64 if forge_roots else genuine.input_root,
        read_account_root=genuine.read_account_root,
        effective_policy_fingerprint=(
            {"forged": True} if forge_roots else genuine.effective_policy_fingerprint
        ),
        occurrence_population_root=recompute_occurrence_population_root(
            _FAKE_IDS, owner_commitment_root=owner_root
        ),
        occurrence_owner_commitment_root=owner_root,
        occurrence_ids=_FAKE_IDS,
    )
    terminal = dataclasses.replace(
        terminal,
        original_process_result=_rebuild_original(original, selected_accounts=(forged,)),
    )
    findings = _receive(population, _with_terminal(candidate, terminal))
    account_path = "source_terminals[0].selected_compiler_source_compilation_accounts[0]"
    unit_code = FinlandParentReceivingFindingCode.SELECTED_UNIT_PARTITION
    assert (unit_code, account_path + ".occurrence_population_root") in findings
    assert ((unit_code, account_path) in findings) is forge_roots


def _neutral_copy_findings(
    population: FinlandParentSourcePopulation,
    candidate: FinlandParentCompositionReceivingCandidate,
) -> tuple[str, ...]:
    """Run the real neutral-copy check under a caller-built receiver Agreement."""

    badge = FinlandParentCompositionReceivingAgreement(
        expected_population=population,
        candidate=candidate,
        prepared_input_relation=TimelineParentCompilerInputRelation(
            source_operations=(),
            operations_before_preparation=(),
            prepared_operations=(),
            operation_occurrences=(),
            temporal_events_before_preparation=(),
            prepared_temporal_events=(),
            temporal_event_occurrences=(),
            migrations_before_preparation=(),
            prepared_migrations=(),
            migration_occurrences=(),
            base_state=candidate.source_terminals[0].input_state,
            base_date="2023-01-01",
            base_enacted_date="2023-01-01",
            authority_context=BranchContext(),
            authorizations=(),
            label_normalization_policy_id=None,
        ),
    )
    projection = adapt_finland_parent_receiving_to_core_input(badge)
    findings = check_finland_parent_neutral_original_copy(
        expected_population=population,
        candidate=candidate,
        receiver_result=badge,
        prepared_input_relation=badge.prepared_input_relation,
        proposed_input=projection.receiving_input,
        emission_bindings=projection.emission_bindings,
        source_bindings=projection.source_bindings,
    )
    return tuple(
        finding.detail
        for finding in findings
        if finding.path == "neutral_original_copy.source_bindings[0]"
    )


def test_neutral_copy_rechecks_selected_partition_under_built_agreement(
    captures: dict[str, _Capture],
) -> None:
    """A caller-built receiver Agreement does not stand for the selected recheck."""

    population, candidate = captures["2023/127"]
    (row,) = candidate.source_terminals[0].parser_operation_partition_results
    assert type(row) is FinlandSelectedUnitPartitionAgreement
    assert _neutral_copy_findings(population, candidate) == ()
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
    assert _neutral_copy_findings(
        population, _with_partition_rows(candidate, (stripped,))
    ) == ("retained selected unit partition no longer rechecks",)


def _observing[**P, R](function: Callable[P, R], out: list[R]) -> Callable[P, R]:
    def observed(*args: P.args, **kwargs: P.kwargs) -> R:
        result = function(*args, **kwargs)
        out.append(result)
        return result

    return observed


def test_failed_selected_attempt_keeps_its_partition_on_exception_terminal() -> None:
    """A raise after the selected partition is computed keeps it on the terminal."""

    if not resolve_farchive_path("finlex.farchive")[0].is_file():
        pytest.skip("data/finlex.farchive not present; corpus capture skipped")
    computed: list[selected_unit_partition_module.FinlandSelectedUnitPartitionResult] = []
    terminals: list[FinlandParentSourceProcessTerminal] = []

    def failing_handoff(**_kwargs: object) -> NoReturn:
        raise RuntimeError("injected failure after the selected partition was computed")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(
            selected_unit_partition_module,
            "check_finland_selected_unit_partition",
            _observing(
                selected_unit_partition_module.check_finland_selected_unit_partition,
                computed,
            ),
        )
        patch.setattr(
            checked_handoff_module,
            "build_finland_checked_compiled_exact_section_replace_from_unit_value",
            failing_handoff,
        )
        patch.setattr(
            ingress_module,
            "FinlandParentSourceProcessTerminal",
            _observing(ingress_module.FinlandParentSourceProcessTerminal, terminals),
        )
        with pytest.raises(RuntimeError, match="injected failure"):
            replay_xml(
                request=ReplayXmlRequest(
                    parent_id="2023/127",
                    mode="official_consolidation",
                    corpus=None,
                    quiet=True,
                    strict_profile=FINLAND_INGESTION_V1,
                    oracle_selector=(
                        ConsolidatedArtifactSelector.exact_embedded_version("20260087")
                    ),
                )
            )
    (selected,) = computed
    assert type(selected) is FinlandSelectedUnitPartitionAgreement
    (terminal,) = terminals
    assert terminal.terminal_kind is FinlandParentSourceTerminalKind.UNRESOLVED
    assert len(terminal.parser_operation_partition_results) == 1
    assert terminal.parser_operation_partition_results[0] is selected
