"""Tests for the bounded Finland member-effect population."""

from __future__ import annotations

import copy
import inspect
import os
from pathlib import Path

import pytest

from lawvm.finland.amendment_member_effect import (
    FinlandAmendmentMemberDisposition,
    FinlandAmendmentMemberEffectPopulation,
    build_finland_amendment_member_effect_population,
)
from lawvm.finland.amendment_member_effect_check import (
    check_finland_amendment_member_effect_population,
)
from lawvm.finland.corpus import get_corpus
from lawvm.finland.helpers import _fi_label_postprocessor
from lawvm.finland.johtolause import parse_clause
from lawvm.finland.metadata import get_johtolause_source_selection
from lawvm.finland.process_pipeline import process_muutoslaki
from lawvm.finland.process_request import ProcessAmendmentRequest
from lawvm.finland.process_result_builder import ProcessAmendmentSinks
from lawvm.finland.source_coordinate_provenance import (
    build_finland_source_coordinate_provenance,
)
from lawvm.finland.source_formula_carriage import (
    FinlandSourceFormulaOccurrenceRequest,
    FinlandSourceFormulaOccurrenceResult,
)
from lawvm.finland.source_revision_physical_occurrence import (
    FinlandPhysicalOccurrenceDisposition,
    build_finland_source_formula_occurrence_terminal_account,
)
from lawvm.finland.statute import ReplayState, StatuteContext


def _farchive_available() -> bool:
    configured = os.environ.get("LAWVM_FARCHIVE_DB")
    if configured:
        return Path(configured).exists()
    configured_root = os.environ.get("LAWVM_CANONICAL_DATA_ROOT")
    if configured_root:
        return Path(configured_root, "data/finlex.farchive").exists()
    return Path("data/finlex.farchive").exists()


def _request() -> FinlandSourceFormulaOccurrenceRequest:
    return FinlandSourceFormulaOccurrenceRequest.exact_2026_87_to_2023_127()


def _verified_formula_inputs():
    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping real FI member-effect path")
    from lawvm.finland.metadata import get_johtolause_from_tree
    from lawvm.finland.process_acquisition import FiSourceWitnessProjection
    import lxml.etree as etree

    corpus = get_corpus()
    parent_xml = corpus.read_source("2023/127")
    amendment_xml = corpus.read_source("2026/87")
    assert parent_xml is not None
    assert amendment_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    rows: list[FinlandSourceFormulaOccurrenceResult] = []
    projections: list[FiSourceWitnessProjection] = []
    process_muutoslaki(
        ProcessAmendmentRequest(
            amendment_id="2026/87",
            state=ReplayState(ir=copy.deepcopy(context.base_ir)),
            ctx=context,
            replay_mode="legal_pit",
            parent_id="2023/127",
            corpus=corpus,
            source_formula_occurrence_request=_request(),
        ),
        ProcessAmendmentSinks(
            source_formula_occurrence_results_out=rows,
            source_witness_projections_out=projections,
        ),
    )
    assert len(rows) == 1
    account = rows[0].account
    assert account.disposition is FinlandPhysicalOccurrenceDisposition.VERIFIED
    assert projections and projections[0].record is not None
    tree = etree.fromstring(amendment_xml)
    parsed = parse_clause(
        get_johtolause_from_tree(tree),
        statute_id="2026/87",
        source_expression_request=_request().source_expression_request,
    )
    assert parsed.source_expression_population is not None
    assert parsed.parser_evidence is not None
    coordinate = build_finland_source_coordinate_provenance(
        raw_bytes=amendment_xml,
        statute_id="2026/87",
        source_witness=projections[0].record,
        selection=get_johtolause_source_selection(amendment_xml),
        parser_evidence=parsed.parser_evidence,
        source_expression_population=parsed.source_expression_population,
    )
    return account, parsed.source_expression_population, coordinate


def test_checker_module_does_not_import_the_builder() -> None:
    source = inspect.getsource(check_finland_amendment_member_effect_population)
    assert "build_finland_amendment_member_effect_population" not in source
    import lawvm.finland.amendment_member_effect_check as checker

    assert not hasattr(checker, "build_finland_amendment_member_effect_population")


def test_unverified_formula_makes_both_members_unavailable() -> None:
    request = _request()
    account = build_finland_source_formula_occurrence_terminal_account(
        disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_WITHHELD,
        detail="upstream formula withheld",
    )
    population = build_finland_amendment_member_effect_population(
        request=request,
        formula_account=account,
        source_expression_population=None,
        coordinate_observation=None,
    )
    assert type(population) is FinlandAmendmentMemberEffectPopulation
    assert population.coverage_total == 2
    assert population.coverage_owned == 0
    assert population.coverage_residual == 2
    assert [member.label for member in population.members] == ["3", "4"]
    assert all(
        member.disposition is FinlandAmendmentMemberDisposition.UNAVAILABLE
        for member in population.members
    )
    assert population.members[0].member_identity != population.members[1].member_identity
    check_finland_amendment_member_effect_population(population)


def test_real_payload_ir_correspondence_accepts_both_members() -> None:
    account, a1, coordinate = _verified_formula_inputs()
    from lawvm.finland.source_model import AmendmentSourceModel
    import lxml.etree as etree

    corpus = get_corpus()
    amendment_xml = corpus.read_source("2026/87")
    assert amendment_xml is not None
    source_model = AmendmentSourceModel.from_tree(
        etree.fromstring(amendment_xml),
        source_ref="2026/87",
        source_bytes=amendment_xml,
    )
    payload_nodes = {}
    for label in ("3", "4"):
        lookup = source_model.lookup_payload_ir("section", label)
        assert lookup.lookup_status == "unique"
        assert lookup.payload_ir is not None
        payload_nodes[label] = lookup.payload_ir
    population = build_finland_amendment_member_effect_population(
        request=_request(),
        formula_account=account,
        source_expression_population=a1,
        coordinate_observation=coordinate,
        payload_nodes=payload_nodes,
        source_bytes=amendment_xml,
    )
    assert population.coverage_total == 2
    assert population.coverage_owned == 2
    assert population.coverage_residual == 0
    assert all(
        member.disposition is FinlandAmendmentMemberDisposition.ACCEPTED
        for member in population.members
    )
    assert all(member.action is not None for member in population.members)
    assert all(member.correspondence is not None for member in population.members)
    assert population.members[0].member_identity != population.members[1].member_identity
    check_finland_amendment_member_effect_population(population)


def test_real_verified_formula_seeds_two_correspondence_residuals() -> None:
    account, a1, coordinate = _verified_formula_inputs()
    population = build_finland_amendment_member_effect_population(
        request=_request(),
        formula_account=account,
        source_expression_population=a1,
        coordinate_observation=coordinate,
    )
    assert population.coverage_total == 2
    assert population.coverage_owned == 0
    assert population.coverage_residual == 2
    assert [member.label for member in population.members] == ["3", "4"]
    assert all(
        member.disposition
        is FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_IR_CORRESPONDENCE_UNAVAILABLE
        for member in population.members
    )
    assert population.members[0].member_identity != population.members[1].member_identity
    assert population.members[0].source_byte_span != population.members[1].source_byte_span
    assert population.authorizes_mutation is False
    check_finland_amendment_member_effect_population(population)


def test_process_path_lowering_seam_emits_accepted_member_effects() -> None:
    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping real FI member-effect path")
    corpus = get_corpus()
    parent_xml = corpus.read_source("2023/127")
    assert parent_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    formula_rows: list[FinlandSourceFormulaOccurrenceResult] = []
    populations: list[FinlandAmendmentMemberEffectPopulation] = []
    admissions = []
    apply_accounts = []
    process_muutoslaki(
        ProcessAmendmentRequest(
            amendment_id="2026/87",
            state=ReplayState(ir=copy.deepcopy(context.base_ir)),
            ctx=context,
            replay_mode="legal_pit",
            parent_id="2023/127",
            corpus=corpus,
            source_formula_occurrence_request=_request(),
        ),
        ProcessAmendmentSinks(
            source_formula_occurrence_results_out=formula_rows,
            member_effect_populations_out=populations,
            member_admission_accounts_out=admissions,
            member_apply_accounts_out=apply_accounts,
        ),
    )
    assert formula_rows
    assert formula_rows[0].account.disposition is FinlandPhysicalOccurrenceDisposition.VERIFIED
    assert populations
    population = populations[0]
    assert population.coverage_owned == 2
    assert all(
        member.disposition is FinlandAmendmentMemberDisposition.ACCEPTED
        for member in population.members
    )
    check_finland_amendment_member_effect_population(population)
    assert admissions
    admission = admissions[0]
    assert admission.coverage_admitted == 2
    assert admission.coverage_residual == 0
    assert admission.authorizes_mutation is False
    assert [row.label for row in admission.rows] == ["3", "4"]
    assert all(
        row.disposition.value == "admitted" for row in admission.rows
    )
    assert apply_accounts
    apply_account = apply_accounts[0]
    assert apply_account.coverage_applied == 2
    assert apply_account.coverage_residual == 0
    assert apply_account.authorizes_mutation is False
    assert apply_account.wrote_serving_state is False
    assert [row.label for row in apply_account.rows] == ["3", "4"]
    assert all(row.consumed_action_kind == "replace" for row in apply_account.rows)
    assert apply_account.rows[0].consumed_target_path == (("section", "3"),)
    assert apply_account.rows[1].consumed_target_path == (("section", "4"),)


def test_checker_rejects_tampered_population_root() -> None:
    request = _request()
    account = build_finland_source_formula_occurrence_terminal_account(
        disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_REVISION_UNAVAILABLE,
        detail="formula unavailable",
    )
    population = build_finland_amendment_member_effect_population(
        request=request,
        formula_account=account,
        source_expression_population=None,
        coordinate_observation=None,
    )
    object.__setattr__(
        population,
        "population_root",
        "sha256:" + ("ab" * 32),
    )
    with pytest.raises(ValueError, match="population root"):
        check_finland_amendment_member_effect_population(population)
