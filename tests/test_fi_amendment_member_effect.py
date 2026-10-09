"""Tests for the bounded Finland member-effect population."""

import ast
import copy
import dataclasses
import inspect
import os
import sqlite3
from pathlib import Path

import pytest

from lawvm.finland.amendment_member_effect import (
    FinlandAmendmentMemberDisposition,
    FinlandAmendmentMemberEffectPopulation,
    FinlandMemberEffectCompileInputs,
    FinlandMemberInvalidInputKind,
    FinlandMemberPayloadLookupAccount,
    FinlandMemberPayloadLookupAttempt,
    FinlandMemberPayloadLookupFailure,
    FinlandMemberPayloadLookupPhase,
    FinlandMemberPayloadLookupTerminal,
    build_finland_member_payload_lookup_account,
    build_finland_amendment_member_effect_population,
    observe_finland_member_effect_population,
    prove_finland_member_payload_binding,
    _member_effect_compile_inputs_from_checked_subject,
    member_effect_compile_inputs_from_formula_products,
)
from lawvm.core.expression_account import (
    ExpressionAddressRef,
    LanguageTag,
    LegalExpressionRef,
    LegalWorkRef,
)
from lawvm.core.elaboration_context import TargetContext
from lawvm.core.ir import IRNode, LegalAddress, LegalOperation
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.finland.compile_group_lowering import LowerGroupRequest, LowerGroupSinks, lower_group
from lawvm.finland.elaborated_group import ElaboratedGroup
from lawvm.finland.ops import AmendmentOp, OpType
from lawvm.finland.amendment_member_effect_check import (
    check_finland_amendment_member_effect_population,
)
from lawvm.finland.corpus import get_corpus
from lawvm.finland.helpers import _fi_label_postprocessor
from lawvm.finland.johtolause import parse_clause
from lawvm.finland.johtolause.source_expression_population import (
    SourceExpressionPopulationRequest,
)
from lawvm.finland.metadata import get_johtolause_source_selection
from lawvm.finland.process_pipeline import process_muutoslaki
from lawvm.finland.process_request import ProcessAmendmentRequest
from lawvm.finland.process_result_builder import ProcessAmendmentSinks
from lawvm.finland.source_coordinate_provenance import (
    FinlandSourceCoordinateCoverage,
    FinlandSourceCoordinateObservation,
    FinlandSourceCoordinateStatus,
    FinlandSourceCoordinateTerminal,
    FinlandSourceCoordinateTerminalCode,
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
from lawvm.substrate.roots import leaf_hash

def _farchive_available() -> bool:
    configured = os.environ.get("LAWVM_FARCHIVE_DB")
    candidate = (
        Path(configured)
        if configured
        else Path(os.environ.get("LAWVM_CANONICAL_DATA_ROOT", ""), "data/finlex.farchive")
        if os.environ.get("LAWVM_CANONICAL_DATA_ROOT")
        else Path("data/finlex.farchive")
    )
    if not candidate.is_file() or candidate.stat().st_size < 128:
        return False
    try:
        with sqlite3.connect(f"file:{candidate}?mode=ro", uri=True) as connection:
            connection.execute("select name from sqlite_master limit 1").fetchone()
    except sqlite3.Error:
        return False
    return True


def _request() -> FinlandSourceFormulaOccurrenceRequest:
    return FinlandSourceFormulaOccurrenceRequest.exact_2026_87_to_2023_127()


def _lookup_account(source_model, account, population):
    return build_finland_member_payload_lookup_account(
        member_effect_inputs=FinlandMemberEffectCompileInputs(
            request=_request(),
            formula_account=account,
            source_expression_population=population,
            coordinate_observation=None,
        ),
        source_model=source_model,
    )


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
    tree = ast.parse(inspect.getsource(checker))
    assert not any(
        alias.name == "source_expression_member_root"
        for node in ast.walk(tree)
        if isinstance(node, (ast.Import, ast.ImportFrom))
        for alias in node.names
    )
    assert not any(
        node.module == "lawvm.finland.source_model"
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
    )


def test_exact_member_payload_path_has_no_superseded_raw_bridge() -> None:
    """Keep the old label/map and raw-source bridge dead in the real route."""
    root = Path(__file__).resolve().parents[1]
    paths = (
        root / "src/lawvm/finland/amendment_member_effect.py",
        root / "src/lawvm/finland/compile_group.py",
        root / "src/lawvm/finland/compile_group_lowering.py",
    )
    forbidden_names = {
        "payload_nodes",
        "member_effect_payload_nodes",
        "member_effect_source_bytes",
        "source_bytes",
        "extract_xml_physical_spans",
    }
    for path in paths:
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(path))
        assert not any(
            isinstance(node, ast.Name) and node.id in forbidden_names
            for node in ast.walk(tree)
        ), path
        assert not any(
            isinstance(node, ast.arg) and node.arg in forbidden_names
            for node in ast.walk(tree)
        ), path
        assert not any(
            isinstance(node, ast.keyword) and node.arg in forbidden_names
            for node in ast.walk(tree)
        ), path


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


@pytest.mark.parametrize(
    ("lookup_status", "body_lookup_status", "expected_disposition"),
    (
        (
            "missing",
            "missing",
            FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_BINDING_UNAVAILABLE,
        ),
        ("ambiguous", "ambiguous", FinlandAmendmentMemberDisposition.AMBIGUOUS),
    ),
)
def test_typed_payload_lookup_residuals_preserve_missing_or_ambiguous_status(
    lookup_status: str,
    body_lookup_status: str,
    expected_disposition: FinlandAmendmentMemberDisposition,
) -> None:
    from typing import Literal, cast

    request = _request()
    parsed = parse_clause(
        "muutetaan asetuksen (127/2023) 3 ja 4 § seuraavasti:",
        statute_id=request.affecting_work_id,
        source_expression_request=request.source_expression_request,
    )
    population = parsed.source_expression_population
    assert population is not None
    member = population.expressions[0].members[0]
    from lawvm.finland.source_model import SourceBodyUnitQuery, SourcePayloadLookupResult
    from lawvm.finland.payload_realization_binding import (
        PayloadRealizationBinding,
        PayloadRealizationBindingStatus,
        PayloadRealizationRelation,
    )

    target = LegalAddress(path=(("section", member.label),))
    binding = PayloadRealizationBinding(
        effect_occurrence_id="synthetic:member",
        legal_target=target,
        payload_expression_ref=ExpressionAddressRef(
            expression=LegalExpressionRef(
                work=LegalWorkRef(
                    jurisdiction="fi",
                    work_kind="act",
                    local_id="2026/87",
                    canonical_id="fi:act:2026/87",
                ),
                language=LanguageTag(value="sv"),
            ),
            address=target,
        ),
        payload_source_address=target,
        payload_source_unit_id="missing",
        relation=PayloadRealizationRelation.AMBIGUOUS,
        binding_status=PayloadRealizationBindingStatus.MISSING,
    )

    status = cast(Literal["unique", "missing", "ambiguous"], lookup_status)
    body_status = cast(Literal["unique", "missing", "ambiguous"], body_lookup_status)
    lookup = SourcePayloadLookupResult(
        lookup_status=status,
        query=SourceBodyUnitQuery(unit_kind="section", label=member.label),
        body_lookup_status=body_status,
        body_candidates=(),
        payload_basis="none",
        payload_ir=None,
        cross_heading_ir=None,
        payload_binding=binding,
    )
    binding_result = prove_finland_member_payload_binding(
        request=request,
        formula_account=build_finland_source_formula_occurrence_terminal_account(
            disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_WITHHELD,
            detail="formula withheld for payload lookup residual test",
        ),
        member_reference=member,
        binding=binding,
        payload_lookup=lookup,
    )
    assert binding_result.observation is None
    assert binding_result.disposition is expected_disposition
    assert lookup_status in binding_result.detail


def test_proved_payload_binding_success_returns_observation_with_none_disposition() -> None:
    assert "payload-binding-proof" == "payload-binding-proof"
    account, source_population, _coordinate = _verified_formula_inputs()
    from lawvm.finland.source_model import AmendmentSourceModel
    import lxml.etree as etree

    amendment_xml = get_corpus().read_source("2026/87")
    assert amendment_xml is not None
    source_model = AmendmentSourceModel.from_tree(
        etree.fromstring(amendment_xml),
        source_ref="2026/87",
        source_bytes=amendment_xml,
        payload_tree=etree.fromstring(amendment_xml),
        payload_source_bytes=amendment_xml,
        payload_language=LanguageTag(value="sv"),
    )
    member = source_population.expressions[0].members[0]
    binding = source_model.payload_realization_binding(
        "section",
        member.label,
        target_chapter=member.chapter_scope.value,
        target_part=member.part_scope.value,
    )
    lookup = source_model.lookup_payload_ir_for_binding(binding)
    binding_result = prove_finland_member_payload_binding(
        request=_request(),
        formula_account=account,
        member_reference=member,
        binding=binding,
        payload_lookup=lookup,
        payload_expression_digest=binding.payload_subtree_digest,
        native_source_digest=source_model.source_digest,
    )
    assert binding_result.observation is not None
    assert binding_result.disposition is None
    assert binding_result.disposition is not FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_VALUE_NOT_COMPUTED
    assert "payload binding proved" in binding_result.detail
    assert "not computed" not in binding_result.detail


def test_unverified_formula_does_not_mask_stale_source_expression_account() -> None:
    request = _request()
    parsed = parse_clause(
        "muutetaan asetuksen (127/2023) 3 ja 4 § seuraavasti:",
        statute_id=request.affecting_work_id,
        source_expression_request=request.source_expression_request,
    )
    source_population = parsed.source_expression_population
    assert source_population is not None
    object.__setattr__(source_population, "observation_root", "sha256:" + "0" * 64)
    account = build_finland_source_formula_occurrence_terminal_account(
        disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_WITHHELD,
        detail="upstream formula withheld",
    )

    population = build_finland_amendment_member_effect_population(
        request=request,
        formula_account=account,
        source_expression_population=source_population,
        coordinate_observation=None,
    )

    assert all(
        member.disposition is FinlandAmendmentMemberDisposition.SOURCE_ACCOUNT_INTEGRITY
        for member in population.members
    )
    assert all("source-expression account validation failed" in member.detail for member in population.members)
    assert len(population.invalid_input_commitments) == 1
    commitment = population.invalid_input_commitments[0]
    assert commitment.failure_code.value == "source_expression_population_invalid"
    assert commitment.supplied_root == "sha256:" + "0" * 64
    assert commitment.recomputed_root != commitment.supplied_root
    check_finland_amendment_member_effect_population(population)


def test_stale_formula_account_root_is_a_source_account_integrity_terminal() -> None:
    request = _request()
    parsed = parse_clause(
        "muutetaan asetuksen (127/2023) 3 ja 4 § seuraavasti:",
        statute_id=request.affecting_work_id,
        source_expression_request=request.source_expression_request,
    )
    source_population = parsed.source_expression_population
    assert source_population is not None
    account = build_finland_source_formula_occurrence_terminal_account(
        disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_WITHHELD,
        detail="upstream formula withheld",
    )
    object.__setattr__(account, "evidence_root", "sha256:" + "0" * 64)

    population = build_finland_amendment_member_effect_population(
        request=request,
        formula_account=account,
        source_expression_population=source_population,
        coordinate_observation=None,
    )

    assert all(
        member.disposition is FinlandAmendmentMemberDisposition.SOURCE_ACCOUNT_INTEGRITY
        for member in population.members
    )
    assert all("formula account validation failed" in member.detail for member in population.members)
    assert population.formula_account is None
    assert len(population.invalid_input_commitments) == 1
    commitment = population.invalid_input_commitments[0]
    assert commitment.failure_code.value == "formula_account_invalid"
    assert commitment.supplied_root == "sha256:" + "0" * 64
    assert commitment.recomputed_root != commitment.supplied_root
    assert all(member.member_reference is not None for member in population.members)
    check_finland_amendment_member_effect_population(population)


def test_withheld_coordinate_is_preserved_when_formula_account_is_unverified() -> None:
    request = _request()
    parsed = parse_clause(
        "muutetaan asetuksen (127/2023) 3 ja 4 § seuraavasti:",
        statute_id=request.affecting_work_id,
        source_expression_request=request.source_expression_request,
    )
    source_population = parsed.source_expression_population
    assert source_population is not None
    coordinate = FinlandSourceCoordinateObservation(
        observation_status=FinlandSourceCoordinateStatus.WITHHELD,
        provenance=None,
        terminals=(
            FinlandSourceCoordinateTerminal(
                code=FinlandSourceCoordinateTerminalCode.PARSER_EVIDENCE_MISSING,
                detail="coordinate evidence withheld for test",
            ),
        ),
        coverage=FinlandSourceCoordinateCoverage(1, 0, 1),
    )
    account = build_finland_source_formula_occurrence_terminal_account(
        disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_WITHHELD,
        detail="upstream formula withheld",
    )

    population = build_finland_amendment_member_effect_population(
        request=request,
        formula_account=account,
        source_expression_population=source_population,
        coordinate_observation=coordinate,
    )

    assert all(
        member.disposition is FinlandAmendmentMemberDisposition.SOURCE_ACCOUNT_INTEGRITY
        for member in population.members
    )
    assert all("coordinate observation is not verified" in member.detail for member in population.members)
    check_finland_amendment_member_effect_population(population)


def test_source_expression_request_mismatch_is_not_expected_label_substitution() -> None:
    request = _request()
    mismatched_request = SourceExpressionPopulationRequest.exact_whole_section_replace(
        statute_id=request.affecting_work_id,
        labels=("4", "3"),
    )
    parsed = parse_clause(
        "muutetaan asetuksen (127/2023) 4 ja 3 § seuraavasti:",
        statute_id=request.affecting_work_id,
        source_expression_request=mismatched_request,
    )
    source_population = parsed.source_expression_population
    assert source_population is not None
    account = build_finland_source_formula_occurrence_terminal_account(
        disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_WITHHELD,
        detail="upstream formula withheld",
    )

    population = build_finland_amendment_member_effect_population(
        request=request,
        formula_account=account,
        source_expression_population=source_population,
        coordinate_observation=None,
    )

    assert [member.label for member in population.members] == ["3", "4"]
    assert all(
        member.disposition is FinlandAmendmentMemberDisposition.SOURCE_ACCOUNT_INTEGRITY
        for member in population.members
    )
    assert all(member.member_reference is None for member in population.members)
    check_finland_amendment_member_effect_population(population)


@pytest.mark.parametrize(
    "tamper",
    ("witness_rule", "scope", "subreferences", "order", "action", "request"),
)
def test_hostile_source_expression_facts_remain_source_account_residuals(
    tamper: str,
) -> None:
    request = _request()
    parsed = parse_clause(
        "muutetaan asetuksen (127/2023) 3 ja 4 § seuraavasti:",
        statute_id=request.affecting_work_id,
        source_expression_request=request.source_expression_request,
    )
    source_population = parsed.source_expression_population
    assert source_population is not None
    record = source_population.observed_expressions[0]
    if tamper == "witness_rule":
        object.__setattr__(record, "witness_rule_id", "fi.hostile.witness_rule")
    elif tamper == "scope":
        object.__setattr__(record.members[0], "chapter_scope", object())
    elif tamper == "subreferences":
        object.__setattr__(record.members[0], "subreferences", object())
    elif tamper == "order":
        object.__setattr__(record.members[0], "source_order", 99)
    elif tamper == "action":
        from lawvm.finland.source_verb import SourceVerb

        object.__setattr__(record, "action", SourceVerb.KUMOTA)
    else:
        object.__setattr__(
            source_population,
            "request",
            SourceExpressionPopulationRequest.exact_whole_section_replace(
                statute_id=request.affecting_work_id,
                labels=("4", "3"),
            ),
        )
    account = build_finland_source_formula_occurrence_terminal_account(
        disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_WITHHELD,
        detail="upstream formula withheld",
    )

    population = build_finland_amendment_member_effect_population(
        request=request,
        formula_account=account,
        source_expression_population=source_population,
        coordinate_observation=None,
    )

    assert all(
        member.disposition is FinlandAmendmentMemberDisposition.SOURCE_ACCOUNT_INTEGRITY
        for member in population.members
    )
    assert all("source-expression account validation failed" in member.detail for member in population.members)
    check_finland_amendment_member_effect_population(population)


@pytest.mark.parametrize(
    "tamper",
    ("witness_rule", "scope", "action", "order"),
)
def test_observation_residual_cannot_suppress_generic_resolved_op(
    tamper: str,
) -> None:
    """An untrusted observation cannot remove the incumbent operation."""
    request = _request()
    parsed = parse_clause(
        "muutetaan asetuksen (127/2023) 3 ja 4 § seuraavasti:",
        statute_id=request.affecting_work_id,
        source_expression_request=request.source_expression_request,
    )
    source_population = parsed.source_expression_population
    assert source_population is not None
    record = source_population.observed_expressions[0]
    if tamper == "witness_rule":
        object.__setattr__(record, "witness_rule_id", "fi.test.rerooted.witness_rule")
    elif tamper == "scope":
        object.__setattr__(record.members[0], "chapter_scope", object())
    elif tamper == "action":
        from lawvm.finland.source_verb import SourceVerb

        object.__setattr__(record, "action", SourceVerb.KUMOTA)
    else:
        object.__setattr__(record.members[0], "source_order", 99)

    formula_account = build_finland_source_formula_occurrence_terminal_account(
        disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_WITHHELD,
        detail="upstream formula withheld for lowering guard",
    )
    population = build_finland_amendment_member_effect_population(
        request=request,
        formula_account=formula_account,
        source_expression_population=source_population,
        coordinate_observation=None,
    )
    tree = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(kind=IRNodeKind.SECTION, label="3", text="old 3"),
            IRNode(kind=IRNodeKind.SECTION, label="4", text="old 4"),
        ),
    )
    payload = IRNode(kind=IRNodeKind.SECTION, label="3", text="new 3")
    op = AmendmentOp(
        op_id="fi.test.member.guard.3",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="3",
        source_statute=request.affecting_work_id,
        lo=LegalOperation(
            op_id="fi.test.member.guard.3",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "3"),)),
            payload=payload,
        ),
    )
    result = lower_group(
        LowerGroupRequest(
            target_ctx=TargetContext(
                target_unit_kind="section",
                target_norm="3",
                target_chapter=None,
                node_path=(("section", "3"),),
                parent_path=None,
                live_node=tree.children[0],
                parent_node=tree,
                sibling_labels=("4",),
                subsection_slots=(),
            ),
            elaborated=ElaboratedGroup(
                muutos_ir=payload,
                cross_ir=None,
                group_ops=(op,),
                remapped_target_norm="3",
                slot_assignment=None,
                source_pathologies=(),
            ),
            master=ReplayState(ir=tree),
        ),
        LowerGroupSinks(),
    )
    assert len(result.output) == 1
    assert result.output[0].resolved_action_type == "REPLACE"
    assert population.coverage_owned == 0


def test_witness_rule_changes_source_expression_and_member_roots() -> None:
    request = _request()
    parsed = parse_clause(
        "muutetaan asetuksen (127/2023) 3 ja 4 § seuraavasti:",
        statute_id=request.affecting_work_id,
        source_expression_request=request.source_expression_request,
    )
    source_population = parsed.source_expression_population
    assert source_population is not None
    account = build_finland_source_formula_occurrence_terminal_account(
        disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_WITHHELD,
        detail="upstream formula withheld",
    )
    baseline = build_finland_amendment_member_effect_population(
        request=request,
        formula_account=account,
        source_expression_population=source_population,
        coordinate_observation=None,
    )
    object.__setattr__(
        source_population.observed_expressions[0],
        "witness_rule_id",
        "fi.hostile.witness_rule",
    )
    object.__setattr__(
        source_population,
        "observation_root",
        source_population.recompute_observation_root(),
    )
    rerooted = build_finland_amendment_member_effect_population(
        request=request,
        formula_account=account,
        source_expression_population=source_population,
        coordinate_observation=None,
    )

    assert (
        rerooted.source_expression_observation_root
        != baseline.source_expression_observation_root
    )
    assert [member.member_identity for member in rerooted.members] != [
        member.member_identity for member in baseline.members
    ]
    assert all(
        member.disposition is FinlandAmendmentMemberDisposition.UNAVAILABLE
        for member in rerooted.members
    )
    check_finland_amendment_member_effect_population(rerooted)


def test_stale_coordinate_observation_root_is_source_account_integrity() -> None:
    request = _request()
    parsed = parse_clause(
        "muutetaan asetuksen (127/2023) 3 ja 4 § seuraavasti:",
        statute_id=request.affecting_work_id,
        source_expression_request=request.source_expression_request,
    )
    source_population = parsed.source_expression_population
    assert source_population is not None
    coordinate = FinlandSourceCoordinateObservation(
        observation_status=FinlandSourceCoordinateStatus.WITHHELD,
        provenance=None,
        terminals=(
            FinlandSourceCoordinateTerminal(
                code=FinlandSourceCoordinateTerminalCode.PARSER_EVIDENCE_MISSING,
                detail="coordinate evidence withheld for test",
            ),
        ),
        coverage=FinlandSourceCoordinateCoverage(1, 0, 1),
    )
    object.__setattr__(coordinate, "evidence_root", "sha256:" + "0" * 64)
    account = build_finland_source_formula_occurrence_terminal_account(
        disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_WITHHELD,
        detail="upstream formula withheld",
    )

    population = build_finland_amendment_member_effect_population(
        request=request,
        formula_account=account,
        source_expression_population=source_population,
        coordinate_observation=coordinate,
    )

    assert all(
        member.disposition is FinlandAmendmentMemberDisposition.SOURCE_ACCOUNT_INTEGRITY
        for member in population.members
    )
    assert all("coordinate observation root is stale or tampered" in member.detail for member in population.members)
    check_finland_amendment_member_effect_population(population)


def test_real_payload_action_closure_owns_both_members() -> None:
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
        payload_tree=etree.fromstring(amendment_xml),
        payload_source_bytes=amendment_xml,
        payload_language=LanguageTag(value="sv"),
    )
    population = build_finland_amendment_member_effect_population(
        request=_request(),
        formula_account=account,
        source_expression_population=a1,
        coordinate_observation=coordinate,
        payload_lookup_account=_lookup_account(source_model, account, a1),
    )
    assert population.coverage_total == 2
    assert population.coverage_owned == 2
    assert population.coverage_residual == 0
    assert all(
        member.disposition is FinlandAmendmentMemberDisposition.ACCEPTED
        for member in population.members
    )
    assert population.source_expression_observation_root is not None
    assert population.coordinate_observation_root is not None
    assert [
        (member.member_reference.label, member.member_reference.source_order)
        for member in population.members
        if member.member_reference is not None
    ] == [("3", 0), ("4", 1)]
    assert all(
        member.source_expression_member_root is not None
        and member.coordinate_member_root is not None
        for member in population.members
    )
    assert all(
        member.payload_binding_observation is not None
        and member.payload is not None
        and member.replace_intent is not None
        and member.replace_intent.payload is member.payload
        and member.authorizes_mutation is False
        for member in population.members
    )
    assert population.members[0].member_identity != population.members[1].member_identity
    check_finland_amendment_member_effect_population(population)


def test_lookup_account_has_detached_typed_attempts_without_pair_injection_api() -> None:
    account, source_population, coordinate = _verified_formula_inputs()
    from lawvm.finland.source_model import AmendmentSourceModel
    import lxml.etree as etree

    amendment_xml = get_corpus().read_source("2026/87")
    assert amendment_xml is not None
    source_model = AmendmentSourceModel.from_tree(
        etree.fromstring(amendment_xml),
        source_ref="2026/87",
        source_bytes=amendment_xml,
        payload_tree=etree.fromstring(amendment_xml),
        payload_source_bytes=amendment_xml,
        payload_language=LanguageTag(value="sv"),
    )
    import lawvm.finland.amendment_member_effect as member_effect

    lookup_account = _lookup_account(source_model, account, source_population)
    assert not hasattr(member_effect, "ordered_member_payload_lookups")
    assert not hasattr(member_effect, "FinlandMemberPayloadLookupInput")
    assert len(lookup_account.attempts) == 2
    assert all(
        attempt.payload_binding_observation is not None
        and attempt.payload_binding_observation.binding is not None
        and attempt.payload_binding_observation.lookup is not None
        for attempt in lookup_account.attempts
    )


@pytest.mark.parametrize("failure_phase", ("binding", "lookup"))
def test_hostile_binding_observer_keeps_one_typed_row_per_member(
    monkeypatch: pytest.MonkeyPatch,
    failure_phase: str,
) -> None:
    account, source_population, coordinate = _verified_formula_inputs()
    from lawvm.finland.source_model import AmendmentSourceModel
    import lxml.etree as etree

    amendment_xml = get_corpus().read_source("2026/87")
    assert amendment_xml is not None
    source_model = AmendmentSourceModel.from_tree(
        etree.fromstring(amendment_xml),
        source_ref="2026/87",
        source_bytes=amendment_xml,
        payload_tree=etree.fromstring(amendment_xml),
        payload_source_bytes=amendment_xml,
        payload_language=LanguageTag(value="sv"),
    )
    original_binding = AmendmentSourceModel.payload_realization_binding
    original_lookup = AmendmentSourceModel.lookup_payload_ir_for_binding

    def hostile_binding(self, *args, **kwargs):
        if failure_phase == "binding" and args[1] == "3":
            raise RuntimeError("synthetic binding failure")
        return original_binding(self, *args, **kwargs)

    def hostile_lookup(self, binding):
        if (
            failure_phase == "lookup"
            and binding.legal_target.path[-1][1] == "4"
        ):
            raise RuntimeError("synthetic payload lookup failure")
        return original_lookup(self, binding)

    monkeypatch.setattr(AmendmentSourceModel, "payload_realization_binding", hostile_binding)
    monkeypatch.setattr(AmendmentSourceModel, "lookup_payload_ir_for_binding", hostile_lookup)
    lookup_account = build_finland_member_payload_lookup_account(
        member_effect_inputs=FinlandMemberEffectCompileInputs(
            request=_request(),
            formula_account=account,
            source_expression_population=source_population,
            coordinate_observation=coordinate,
        ),
        source_model=source_model,
    )
    failed_index = 0 if failure_phase == "binding" else 1
    assert lookup_account.attempts[failed_index].failure is not None
    failure = lookup_account.attempts[failed_index].failure
    assert failure is not None
    expected_phase = "binding" if failure_phase == "binding" else "payload_lookup"
    assert failure.phase.value == expected_phase
    assert failure.exception_type.endswith(
        ".RuntimeError"
    )
    assert lookup_account.attempts[1 - failed_index].failure is None
    population = build_finland_amendment_member_effect_population(
        request=_request(),
        formula_account=account,
        source_expression_population=source_population,
        coordinate_observation=coordinate,
        payload_lookup_account=lookup_account,
    )
    assert population.members[failed_index].disposition is FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_BINDING_UNAVAILABLE
    assert population.members[1 - failed_index].disposition is FinlandAmendmentMemberDisposition.ACCEPTED
    assert population.payload_lookup_account.missing_count == 0
    check_finland_amendment_member_effect_population(population)


def test_excess_lookup_row_is_counted_and_not_collapsed() -> None:
    account, source_population, coordinate = _verified_formula_inputs()
    from lawvm.finland.source_model import AmendmentSourceModel
    import lxml.etree as etree

    amendment_xml = get_corpus().read_source("2026/87")
    assert amendment_xml is not None
    source_model = AmendmentSourceModel.from_tree(
        etree.fromstring(amendment_xml),
        source_ref="2026/87",
        source_bytes=amendment_xml,
        payload_tree=etree.fromstring(amendment_xml),
        payload_source_bytes=amendment_xml,
        payload_language=LanguageTag(value="sv"),
    )
    lookup_account = _lookup_account(source_model, account, source_population)
    with pytest.raises(ValueError, match="attempt order"):
        dataclasses.replace(
            lookup_account,
            attempts=(lookup_account.attempts[1], lookup_account.attempts[0]),
        )


def test_observer_builder_failure_is_typed_without_unsafe_exception_stringification(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    account, source_population, coordinate = _verified_formula_inputs()
    from lawvm.finland.source_model import AmendmentSourceModel
    import lawvm.finland.amendment_member_effect as member_effect
    import lxml.etree as etree

    class HostileError(Exception):
        def __str__(self) -> str:
            raise AssertionError("hostile exception stringification")

    amendment_xml = get_corpus().read_source("2026/87")
    assert amendment_xml is not None
    source_model = AmendmentSourceModel.from_tree(
        etree.fromstring(amendment_xml),
        source_ref="2026/87",
        source_bytes=amendment_xml,
        payload_tree=etree.fromstring(amendment_xml),
        payload_source_bytes=amendment_xml,
        payload_language=LanguageTag(value="sv"),
    )

    def hostile_builder(**_kwargs):
        raise HostileError()

    monkeypatch.setattr(
        member_effect,
        "build_finland_amendment_member_effect_population",
        hostile_builder,
    )
    population = observe_finland_member_effect_population(
        member_effect_inputs=FinlandMemberEffectCompileInputs(
            request=_request(),
            formula_account=account,
            source_expression_population=source_population,
            coordinate_observation=coordinate,
        ),
        source_model=source_model,
    )
    assert type(population) is FinlandAmendmentMemberEffectPopulation
    assert all(
        member.disposition
        is FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_BINDING_UNAVAILABLE
        for member in population.members
    )
    assert all(
        attempt.failure is not None
        and attempt.failure.detail == "member-effect observer failed"
        for attempt in population.payload_lookup_account.attempts
    )
    check_finland_amendment_member_effect_population(population)


def test_observer_does_not_swallow_base_exception(monkeypatch: pytest.MonkeyPatch) -> None:
    account, source_population, coordinate = _verified_formula_inputs()
    from lawvm.finland.source_model import AmendmentSourceModel
    import lawvm.finland.amendment_member_effect as member_effect
    import lxml.etree as etree

    amendment_xml = get_corpus().read_source("2026/87")
    assert amendment_xml is not None
    source_model = AmendmentSourceModel.from_tree(
        etree.fromstring(amendment_xml),
        source_ref="2026/87",
        source_bytes=amendment_xml,
        payload_tree=etree.fromstring(amendment_xml),
        payload_source_bytes=amendment_xml,
        payload_language=LanguageTag(value="sv"),
    )

    def base_exception(**_kwargs):
        raise KeyboardInterrupt("stop")

    monkeypatch.setattr(
        member_effect,
        "build_finland_amendment_member_effect_population",
        base_exception,
    )
    with pytest.raises(KeyboardInterrupt, match="stop"):
        observe_finland_member_effect_population(
            member_effect_inputs=FinlandMemberEffectCompileInputs(
                request=_request(),
                formula_account=account,
                source_expression_population=source_population,
                coordinate_observation=coordinate,
            ),
            source_model=source_model,
        )


def test_checker_rejects_stale_binding_observation_root() -> None:
    account, source_population, coordinate = _verified_formula_inputs()
    from lawvm.finland.source_model import AmendmentSourceModel
    import lxml.etree as etree

    corpus = get_corpus()
    amendment_xml = corpus.read_source("2026/87")
    assert amendment_xml is not None
    source_model = AmendmentSourceModel.from_tree(
        etree.fromstring(amendment_xml),
        source_ref="2026/87",
        source_bytes=amendment_xml,
        payload_tree=etree.fromstring(amendment_xml),
        payload_source_bytes=amendment_xml,
        payload_language=LanguageTag(value="sv"),
    )
    population = build_finland_amendment_member_effect_population(
        request=_request(),
        formula_account=account,
        source_expression_population=source_population,
        coordinate_observation=coordinate,
        payload_lookup_account=_lookup_account(source_model, account, source_population),
    )
    observation = population.members[0].payload_binding_observation
    assert observation is not None
    assert not hasattr(observation.lookup, "payload_ir")
    assert not hasattr(observation.lookup, "body_candidates")
    object.__setattr__(observation, "observation_root", "sha256:" + "0" * 64)
    with pytest.raises(ValueError, match="observation root"):
        check_finland_amendment_member_effect_population(population)


def test_checker_rejects_cross_member_observation_and_no_duplicate_attempt_fields() -> None:
    account, source_population, coordinate = _verified_formula_inputs()
    from lawvm.finland.source_model import AmendmentSourceModel
    import lxml.etree as etree

    amendment_xml = get_corpus().read_source("2026/87")
    assert amendment_xml is not None
    source_model = AmendmentSourceModel.from_tree(
        etree.fromstring(amendment_xml),
        source_ref="2026/87",
        source_bytes=amendment_xml,
        payload_tree=etree.fromstring(amendment_xml),
        payload_source_bytes=amendment_xml,
        payload_language=LanguageTag(value="sv"),
    )
    population = build_finland_amendment_member_effect_population(
        request=_request(),
        formula_account=account,
        source_expression_population=source_population,
        coordinate_observation=coordinate,
        payload_lookup_account=_lookup_account(source_model, account, source_population),
    )
    assert not hasattr(population.payload_lookup_account.attempts[0], "binding")
    assert not hasattr(population.payload_lookup_account.attempts[0], "lookup")
    object.__setattr__(
        population.members[0],
        "payload_binding_observation",
        population.members[1].payload_binding_observation,
    )
    with pytest.raises(ValueError, match="does not join its lookup attempt"):
        check_finland_amendment_member_effect_population(population)


def test_missing_attempt_cannot_retain_binding_observation() -> None:
    account, source_population, coordinate = _verified_formula_inputs()
    from lawvm.finland.source_model import AmendmentSourceModel
    import lxml.etree as etree

    amendment_xml = get_corpus().read_source("2026/87")
    assert amendment_xml is not None
    source_model = AmendmentSourceModel.from_tree(
        etree.fromstring(amendment_xml),
        source_ref="2026/87",
        source_bytes=amendment_xml,
        payload_tree=etree.fromstring(amendment_xml),
        payload_source_bytes=amendment_xml,
        payload_language=LanguageTag(value="sv"),
    )
    lookup_account = _lookup_account(source_model, account, source_population)
    with pytest.raises(ValueError, match="missing attempt"):
        dataclasses.replace(
            lookup_account.attempts[0],
            terminal=FinlandMemberPayloadLookupTerminal.MISSING,
        )


def test_failure_root_is_derived_and_tamper_is_rejected() -> None:
    account = build_finland_source_formula_occurrence_terminal_account(
        disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_WITHHELD,
        detail="formula unavailable",
    )
    population = build_finland_amendment_member_effect_population(
        request=_request(),
        formula_account=account,
        source_expression_population=None,
        coordinate_observation=None,
    )
    failure = population.payload_lookup_account.attempts[0].failure
    assert failure is not None
    original_root = failure.failure_root
    object.__setattr__(failure, "detail", "forged failure detail")
    assert failure.failure_root != original_root
    with pytest.raises(ValueError, match="attempt root"):
        check_finland_amendment_member_effect_population(population)


def test_real_verified_formula_seeds_two_binding_residuals() -> None:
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
        is FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_BINDING_UNAVAILABLE
        for member in population.members
    )
    assert population.members[0].member_identity != population.members[1].member_identity
    assert population.members[0].source_byte_span != population.members[1].source_byte_span
    assert population.authorizes_mutation is False
    check_finland_amendment_member_effect_population(population)


@pytest.mark.parametrize("tamper_nested", (False, True))
def test_public_member_builder_withholds_tampered_source_expression_population(
    tamper_nested: bool,
) -> None:
    account, source_population, coordinate = _verified_formula_inputs()
    if tamper_nested:
        object.__setattr__(
            source_population.observed_expressions[0],
            "chapter_scope",
            object(),
        )
    else:
        object.__setattr__(source_population, "observation_root", "sha256:" + "0" * 64)

    population = build_finland_amendment_member_effect_population(
        request=_request(),
        formula_account=account,
        source_expression_population=source_population,
        coordinate_observation=coordinate,
    )

    assert population.coverage_owned == 0
    assert population.coverage_residual == 2
    assert all(
        member.disposition is FinlandAmendmentMemberDisposition.SOURCE_ACCOUNT_INTEGRITY
        for member in population.members
    )
    check_finland_amendment_member_effect_population(population)


def test_process_path_emits_one_ordered_member_effect_population() -> None:
    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping real FI member-effect path")
    corpus = get_corpus()
    parent_xml = corpus.read_source("2023/127")
    assert parent_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    formula_rows: list[FinlandSourceFormulaOccurrenceResult] = []
    populations: list[FinlandAmendmentMemberEffectPopulation] = []
    operations: list[LegalOperation] = []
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
            lo_ops_out=operations,
        ),
    )
    # Selected-family source-formula route omits ResolvedOp / lo_ops after
    # deletion CLEAR; member-effect populations remain the owned product.
    assert operations == []
    assert formula_rows
    assert formula_rows[0].account.disposition is FinlandPhysicalOccurrenceDisposition.VERIFIED
    assert len(populations) == 1
    population = populations[0]
    assert tuple(member.label for member in population.members) == ("3", "4")
    assert population.coverage_owned == 2
    assert population.coverage_residual == 0
    assert all(
        member.disposition is FinlandAmendmentMemberDisposition.ACCEPTED
        for member in population.members
    )
    assert population.source_expression_observation_root is not None
    assert population.coordinate_observation_root is not None
    assert all(
        member.source_expression_member_root is not None
        and member.coordinate_member_root is not None
        and member.payload_binding_observation is not None
        and member.payload is not None
        and member.replace_intent is not None
        and member.authorizes_mutation is False
        for member in population.members
    )
    assert population.authorizes_mutation is False
    check_finland_amendment_member_effect_population(population)
    # Pin the real process-path population root for this attrs-inclusive Replace closure.
    assert population.population_root == (
        "sha256:c8e44cc867cd297b8129536ceafadd828e5cd12df60e30e511703c7de1aacbcd"
    )


def test_real_lowering_mixed_source_expression_root_withholds_member_observation() -> None:
    """A rerooted source expression cannot join the original coordinate row."""
    account, source_population, coordinate = _verified_formula_inputs()
    from lawvm.finland.source_model import AmendmentSourceModel
    import lxml.etree as etree

    corpus = get_corpus()
    amendment_xml = corpus.read_source("2026/87")
    assert amendment_xml is not None
    source_model = AmendmentSourceModel.from_tree(
        etree.fromstring(amendment_xml),
        source_ref="2026/87",
        source_bytes=amendment_xml,
        payload_tree=etree.fromstring(amendment_xml),
        payload_source_bytes=amendment_xml,
        payload_language=LanguageTag(value="sv"),
    )

    record = source_population.observed_expressions[0]
    object.__setattr__(record, "witness_rule_id", "fi.test.rerooted.witness_rule")
    object.__setattr__(
        source_population,
        "observation_root",
        source_population.recompute_observation_root(),
    )
    mixed = build_finland_amendment_member_effect_population(
        request=_request(),
        formula_account=account,
        source_expression_population=source_population,
        coordinate_observation=coordinate,
        payload_lookup_account=_lookup_account(source_model, account, source_population),
    )
    assert mixed.coverage_owned == 0
    assert all(
        member.disposition
        is FinlandAmendmentMemberDisposition.SOURCE_ACCOUNT_INTEGRITY
        for member in mixed.members
    )
    check_finland_amendment_member_effect_population(mixed)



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


def _missing_failure() -> FinlandMemberPayloadLookupFailure:
    return FinlandMemberPayloadLookupFailure(
        phase=FinlandMemberPayloadLookupPhase.MISSING,
        exception_type="MissingSourceMember",
        detail="expected source-expression member is unavailable",
    )


def _excess_failure() -> FinlandMemberPayloadLookupFailure:
    return FinlandMemberPayloadLookupFailure(
        phase=FinlandMemberPayloadLookupPhase.PAYLOAD_LOOKUP,
        exception_type="ExcessSourceMember",
        detail="source member exceeds the fixed formula denominator",
    )


def _real_binding_bundle():
    account, source_population, coordinate = _verified_formula_inputs()
    from lawvm.finland.source_model import AmendmentSourceModel
    import lxml.etree as etree

    amendment_xml = get_corpus().read_source("2026/87")
    assert amendment_xml is not None
    source_model = AmendmentSourceModel.from_tree(
        etree.fromstring(amendment_xml),
        source_ref="2026/87",
        source_bytes=amendment_xml,
        payload_tree=etree.fromstring(amendment_xml),
        payload_source_bytes=amendment_xml,
        payload_language=LanguageTag(value="sv"),
    )
    lookup_account = _lookup_account(source_model, account, source_population)
    return account, source_population, coordinate, lookup_account


def _excess_attempt_from(attempt: FinlandMemberPayloadLookupAttempt, *, order: int):
    assert attempt.member_reference is not None
    return dataclasses.replace(
        attempt,
        source_order=order,
        member_reference=dataclasses.replace(attempt.member_reference, source_order=order),
        terminal=FinlandMemberPayloadLookupTerminal.EXCESS,
        detached_payload=None,
        payload_value_root=None,
        failure=_excess_failure(),
    )


def _lookup_account_with_attempts(
    *,
    supplied_count: int,
    missing_count: int,
    attempts: tuple[FinlandMemberPayloadLookupAttempt, ...],
) -> FinlandMemberPayloadLookupAccount:
    return FinlandMemberPayloadLookupAccount(
        expected_count=2,
        supplied_count=supplied_count,
        missing_count=missing_count,
        attempts=attempts,
    )


def _missing_attempt(*, order: int, label: str) -> FinlandMemberPayloadLookupAttempt:
    return FinlandMemberPayloadLookupAttempt(
        source_order=order,
        member_label=label,
        chapter_scope=None,
        part_scope=None,
        member_reference=None,
        payload_binding_observation=None,
        detached_payload=None,
        payload_value_root=None,
        failure=_missing_failure(),
        terminal=FinlandMemberPayloadLookupTerminal.MISSING,
    )


def _attempt_root(attempt: FinlandMemberPayloadLookupAttempt) -> str:
    from lawvm.finland.johtolause.source_expression_population import (
        source_expression_member_root,
    )

    return leaf_hash(
        "fi.amendment_member_payload_lookup_attempt.v3",
        {
            "source_order": attempt.source_order,
            "member_label": attempt.member_label,
            "chapter_scope": attempt.chapter_scope,
            "part_scope": attempt.part_scope,
            "member_root": (
                None
                if attempt.member_reference is None
                else source_expression_member_root(attempt.member_reference)
            ),
            "payload_binding_observation_root": (
                None
                if attempt.payload_binding_observation is None
                else attempt.payload_binding_observation.observation_root
            ),
            "payload_value_root": attempt.payload_value_root,
            "failure_root": None if attempt.failure is None else attempt.failure.failure_root,
            "terminal": attempt.terminal.value,
        },
    )


def _account_root(account: FinlandMemberPayloadLookupAccount) -> str:
    return leaf_hash(
        "fi.amendment_member_payload_lookup_account.v2",
        {
            "expected_count": account.expected_count,
            "supplied_count": account.supplied_count,
            "missing_count": account.missing_count,
            "attempts": [
                {
                    "source_order": attempt.source_order,
                    "member_label": attempt.member_label,
                    "attempt_root": attempt.attempt_root,
                    "terminal": attempt.terminal.value,
                }
                for attempt in account.attempts
            ],
        },
    )


def _population_root(population: FinlandAmendmentMemberEffectPopulation) -> str:
    return leaf_hash(
        "fi.amendment_member_effect_population.v3",
        {
            "formula_account_evidence_root": (
                None
                if population.formula_account is None
                else population.formula_account.evidence_root
            ),
            "source_expression_observation_root": population.source_expression_observation_root,
            "coordinate_observation_root": population.coordinate_observation_root,
            "request_expected_action": (
                population.request.source_expression_request.expected_action.value
            ),
            "request_expected_labels": list(
                population.request.source_expression_request.expected_labels
            ),
            "member_effect_roots": [member.effect_root for member in population.members],
            "coverage_total": population.coverage_total,
            "coverage_owned": population.coverage_owned,
            "coverage_residual": population.coverage_residual,
            "invalid_input_commitment_roots": [
                commitment.commitment_root
                for commitment in population.invalid_input_commitments
            ],
            "payload_lookup_account_root": population.payload_lookup_account.account_root,
        },
    )


def _install_forged_attempt_observation(
    population: FinlandAmendmentMemberEffectPopulation,
    *,
    attempt_index: int,
    observation,
) -> None:
    attempt = population.payload_lookup_account.attempts[attempt_index]
    object.__setattr__(attempt, "payload_binding_observation", observation)
    object.__setattr__(attempt, "attempt_root", _attempt_root(attempt))
    object.__setattr__(
        population.payload_lookup_account,
        "account_root",
        _account_root(population.payload_lookup_account),
    )
    object.__setattr__(population, "population_root", _population_root(population))


def _producer_shaped_three_row_excess_population():
    account, source_population, coordinate, lookup_account = _real_binding_bundle()
    excess = _excess_attempt_from(lookup_account.attempts[0], order=2)
    three_row = _lookup_account_with_attempts(
        supplied_count=3,
        missing_count=0,
        attempts=(*lookup_account.attempts, excess),
    )
    return build_finland_amendment_member_effect_population(
        request=_request(),
        formula_account=account,
        source_expression_population=source_population,
        coordinate_observation=coordinate,
        payload_lookup_account=three_row,
    )


def test_producer_shaped_three_row_excess_retains_observed_attempts() -> None:
    population = _producer_shaped_three_row_excess_population()
    assert [attempt.terminal for attempt in population.payload_lookup_account.attempts] == [
        FinlandMemberPayloadLookupTerminal.OBSERVED,
        FinlandMemberPayloadLookupTerminal.OBSERVED,
        FinlandMemberPayloadLookupTerminal.EXCESS,
    ]
    assert all(
        attempt.payload_binding_observation is not None
        for attempt in population.payload_lookup_account.attempts
    )
    assert all(
        member.disposition is FinlandAmendmentMemberDisposition.CONTRADICTION
        and member.payload_binding_observation is None
        for member in population.members
    )
    assert population.payload_lookup_account.supplied_count == 3
    assert population.payload_lookup_account.missing_count == 0
    check_finland_amendment_member_effect_population(population)


def test_producer_shaped_excess_roots_distinguish_count_order_and_content() -> None:
    account, source_population, coordinate, lookup_account = _real_binding_bundle()
    excess_section_3 = _excess_attempt_from(lookup_account.attempts[0], order=2)
    excess_section_4 = _excess_attempt_from(lookup_account.attempts[1], order=2)
    three_from_3 = _lookup_account_with_attempts(
        supplied_count=3,
        missing_count=0,
        attempts=(*lookup_account.attempts, excess_section_3),
    )
    three_from_4 = _lookup_account_with_attempts(
        supplied_count=3,
        missing_count=0,
        attempts=(*lookup_account.attempts, excess_section_4),
    )
    four_row = _lookup_account_with_attempts(
        supplied_count=4,
        missing_count=0,
        attempts=(
            *lookup_account.attempts,
            excess_section_3,
            _excess_attempt_from(lookup_account.attempts[1], order=3),
        ),
    )
    four_reordered = _lookup_account_with_attempts(
        supplied_count=4,
        missing_count=0,
        attempts=(
            *lookup_account.attempts,
            _excess_attempt_from(lookup_account.attempts[1], order=2),
            _excess_attempt_from(lookup_account.attempts[0], order=3),
        ),
    )
    duplicate_excess = _lookup_account_with_attempts(
        supplied_count=4,
        missing_count=0,
        attempts=(
            *lookup_account.attempts,
            excess_section_3,
            _excess_attempt_from(lookup_account.attempts[0], order=3),
        ),
    )
    assert three_from_3.account_root != three_from_4.account_root
    assert three_from_3.account_root != four_row.account_root
    assert four_row.account_root != four_reordered.account_root
    assert four_row.account_root != duplicate_excess.account_root
    assert four_reordered.account_root != duplicate_excess.account_root
    for candidate in (three_from_3, three_from_4, four_row, four_reordered, duplicate_excess):
        population = build_finland_amendment_member_effect_population(
            request=_request(),
            formula_account=account,
            source_expression_population=source_population,
            coordinate_observation=coordinate,
            payload_lookup_account=candidate,
        )
        check_finland_amendment_member_effect_population(population)


def test_producer_shaped_excess_neighbours_stay_rejectable() -> None:
    _account, _source_population, _coordinate, lookup_account = _real_binding_bundle()
    with pytest.raises(ValueError, match="attempt order"):
        _lookup_account_with_attempts(
            supplied_count=3,
            missing_count=0,
            attempts=(
                lookup_account.attempts[0],
                _excess_attempt_from(lookup_account.attempts[0], order=2),
                dataclasses.replace(lookup_account.attempts[1], source_order=1),
            ),
        )
    with pytest.raises(ValueError, match="positional role|detached payload|excess attempt"):
        dataclasses.replace(
            lookup_account.attempts[0],
            terminal=FinlandMemberPayloadLookupTerminal.EXCESS,
            failure=_excess_failure(),
        )
    with pytest.raises(ValueError, match="zero missing count"):
        _lookup_account_with_attempts(
            supplied_count=3,
            missing_count=1,
            attempts=(
                lookup_account.attempts[0],
                _missing_attempt(order=1, label="4"),
                _excess_attempt_from(lookup_account.attempts[0], order=2),
            ),
        )
    population = build_finland_amendment_member_effect_population(
        request=_request(),
        formula_account=_account,
        source_expression_population=_source_population,
        coordinate_observation=_coordinate,
        payload_lookup_account=lookup_account,
    )
    object.__setattr__(population.members[0], "payload_binding_observation", None)
    object.__setattr__(population.members[0], "payload", None)
    object.__setattr__(population.members[0], "payload_value_root", None)
    object.__setattr__(population.members[0], "replace_intent", None)
    object.__setattr__(population.members[0], "replace_action_root", None)
    object.__setattr__(
        population.members[0],
        "disposition",
        FinlandAmendmentMemberDisposition.CONTRADICTION,
    )
    with pytest.raises(ValueError, match="unobserved member has an observed lookup attempt"):
        check_finland_amendment_member_effect_population(population)


def test_checker_rejects_forged_retained_observation_under_excess() -> None:
    population = _producer_shaped_three_row_excess_population()
    check_finland_amendment_member_effect_population(population)
    retained = population.payload_lookup_account.attempts[0].payload_binding_observation
    assert retained is not None
    forged = dataclasses.replace(
        retained,
        formula_source_revision_id="sha256:" + "11" * 32,
    )
    _install_forged_attempt_observation(population, attempt_index=0, observation=forged)
    with pytest.raises(
        ValueError,
        match="does not join formula account|does not join its member",
    ):
        check_finland_amendment_member_effect_population(population)

    population = _producer_shaped_three_row_excess_population()
    retained = population.payload_lookup_account.attempts[0].payload_binding_observation
    assert retained is not None
    forged = dataclasses.replace(retained)
    object.__setattr__(forged, "observation_root", "sha256:" + "0" * 64)
    _install_forged_attempt_observation(population, attempt_index=0, observation=forged)
    with pytest.raises(ValueError, match="observation root"):
        check_finland_amendment_member_effect_population(population)


def test_checker_rejects_forged_excess_row_observation() -> None:
    population = _producer_shaped_three_row_excess_population()
    excess = population.payload_lookup_account.attempts[2]
    assert excess.terminal is FinlandMemberPayloadLookupTerminal.EXCESS
    retained = excess.payload_binding_observation
    assert retained is not None
    forged = dataclasses.replace(
        retained,
        formula_source_revision_id="sha256:" + "33" * 32,
    )
    _install_forged_attempt_observation(population, attempt_index=2, observation=forged)
    with pytest.raises(
        ValueError,
        match="does not join formula account|does not join its member",
    ):
        check_finland_amendment_member_effect_population(population)

    population = _producer_shaped_three_row_excess_population()
    retained = population.payload_lookup_account.attempts[2].payload_binding_observation
    assert retained is not None
    forged = dataclasses.replace(retained)
    object.__setattr__(forged, "observation_root", "sha256:" + "0" * 64)
    _install_forged_attempt_observation(population, attempt_index=2, observation=forged)
    with pytest.raises(ValueError, match="observation root"):
        check_finland_amendment_member_effect_population(population)


def test_checker_rejects_forged_member_carried_observation_revision() -> None:
    account, source_population, coordinate, lookup_account = _real_binding_bundle()
    population = build_finland_amendment_member_effect_population(
        request=_request(),
        formula_account=account,
        source_expression_population=source_population,
        coordinate_observation=coordinate,
        payload_lookup_account=lookup_account,
    )
    observation = population.members[0].payload_binding_observation
    assert observation is not None
    forged = dataclasses.replace(
        observation,
        formula_source_revision_id="sha256:" + "55" * 32,
    )
    object.__setattr__(population.members[0], "payload_binding_observation", forged)
    object.__setattr__(
        population.payload_lookup_account.attempts[0],
        "payload_binding_observation",
        forged,
    )
    object.__setattr__(
        population.payload_lookup_account.attempts[0],
        "attempt_root",
        _attempt_root(population.payload_lookup_account.attempts[0]),
    )
    object.__setattr__(
        population.payload_lookup_account,
        "account_root",
        _account_root(population.payload_lookup_account),
    )
    object.__setattr__(
        population.members[0],
        "effect_root",
        leaf_hash(
            "fi.amendment_member_effect.v3",
            {
                "label": population.members[0].label,
                "member_identity": population.members[0].member_identity,
                "source_byte_span": list(population.members[0].source_byte_span)
                if population.members[0].source_byte_span is not None
                else None,
                "quote_hash": population.members[0].quote_hash,
                "source_expression_observation_root": (
                    population.members[0].source_expression_observation_root
                ),
                "source_expression_member_root": (
                    population.members[0].source_expression_member_root
                ),
                "coordinate_observation_root": (
                    population.members[0].coordinate_observation_root
                ),
                "coordinate_member_root": population.members[0].coordinate_member_root,
                "payload_binding_observation_root": forged.observation_root,
                "payload_value_root": population.members[0].payload_value_root,
                "replace_action_root": population.members[0].replace_action_root,
                "disposition": population.members[0].disposition.value,
                "detail": population.members[0].detail,
            },
        ),
    )
    object.__setattr__(population, "population_root", _population_root(population))
    with pytest.raises(
        ValueError,
        match="does not join formula account|does not join its member",
    ):
        check_finland_amendment_member_effect_population(population)


def test_malformed_formula_revision_does_not_inhabit_valid_account_slot() -> None:
    account, source_population, coordinate = _verified_formula_inputs()
    occurrence = account.occurrence
    assert occurrence is not None
    object.__setattr__(occurrence, "source_revision_id", 42)
    object.__setattr__(
        occurrence,
        "physical_occurrence_id",
        occurrence.recompute_physical_occurrence_id(),
    )
    object.__setattr__(account, "evidence_root", account.recompute_evidence_root())
    population = build_finland_amendment_member_effect_population(
        request=_request(),
        formula_account=account,
        source_expression_population=source_population,
        coordinate_observation=coordinate,
    )
    assert all(
        member.disposition is FinlandAmendmentMemberDisposition.SOURCE_ACCOUNT_INTEGRITY
        for member in population.members
    )
    assert population.formula_account is None
    assert len(population.invalid_input_commitments) == 1
    commitment = population.invalid_input_commitments[0]
    assert commitment.input_kind is FinlandMemberInvalidInputKind.FORMULA_ACCOUNT
    assert commitment.failure_code.value == "formula_account_invalid"
    check_finland_amendment_member_effect_population(population)


def test_checker_rejects_malformed_formula_account_left_in_valid_slot() -> None:
    account, source_population, coordinate, lookup_account = _real_binding_bundle()
    population = build_finland_amendment_member_effect_population(
        request=_request(),
        formula_account=account,
        source_expression_population=source_population,
        coordinate_observation=coordinate,
        payload_lookup_account=lookup_account,
    )
    assert population.formula_account is not None
    occurrence = population.formula_account.occurrence
    assert occurrence is not None
    object.__setattr__(occurrence, "source_revision_id", 42)
    object.__setattr__(
        occurrence,
        "physical_occurrence_id",
        occurrence.recompute_physical_occurrence_id(),
    )
    object.__setattr__(
        population.formula_account,
        "evidence_root",
        population.formula_account.recompute_evidence_root(),
    )
    with pytest.raises(ValueError, match="source_revision_id"):
        check_finland_amendment_member_effect_population(population)


def test_missing_attempt_rejects_positive_member_zero_count_and_wrong_role() -> None:
    parsed = parse_clause(
        "muutetaan asetuksen (127/2023) 3 ja 4 § seuraavasti:",
        statute_id=_request().affecting_work_id,
        source_expression_request=_request().source_expression_request,
    )
    source_population = parsed.source_expression_population
    assert source_population is not None
    member = source_population.expressions[0].members[0]
    with pytest.raises(ValueError, match="produced member reference"):
        FinlandMemberPayloadLookupAttempt(
            source_order=0,
            member_label=member.label,
            chapter_scope=member.chapter_scope.value,
            part_scope=member.part_scope.value,
            member_reference=member,
            payload_binding_observation=None,
            detached_payload=None,
            payload_value_root=None,
            failure=_missing_failure(),
            terminal=FinlandMemberPayloadLookupTerminal.MISSING,
        )
    missing_first = _missing_attempt(order=0, label="3")
    missing_second = _missing_attempt(order=1, label="4")
    valid_missing = _lookup_account_with_attempts(
        supplied_count=0,
        missing_count=2,
        attempts=(missing_first, missing_second),
    )
    assert valid_missing.missing_count == 2
    with pytest.raises(ValueError, match="exactly one missing unit|missing rows"):
        _lookup_account_with_attempts(
            supplied_count=0,
            missing_count=0,
            attempts=(missing_first, missing_second),
        )
    with pytest.raises(ValueError, match="missing rows"):
        _lookup_account_with_attempts(
            supplied_count=0,
            missing_count=1,
            attempts=(missing_first, missing_second),
        )
    with pytest.raises(ValueError, match="positional role|lookup account|attempt order|excess"):
        _lookup_account_with_attempts(
            supplied_count=1,
            missing_count=0,
            attempts=(
                FinlandMemberPayloadLookupAttempt(
                    source_order=2,
                    member_label="excess",
                    chapter_scope=None,
                    part_scope=None,
                    member_reference=None,
                    payload_binding_observation=None,
                    detached_payload=None,
                    payload_value_root=None,
                    failure=_missing_failure(),
                    terminal=FinlandMemberPayloadLookupTerminal.MISSING,
                ),
            ),
        )


def test_missing_attempt_rejects_positive_binding_or_digest_evidence() -> None:
    _account, _source_population, _coordinate, lookup_account = _real_binding_bundle()
    observed = lookup_account.attempts[0]
    with pytest.raises(ValueError, match="binding evidence"):
        dataclasses.replace(
            observed,
            terminal=FinlandMemberPayloadLookupTerminal.MISSING,
            member_reference=None,
            chapter_scope=None,
            part_scope=None,
            failure=_missing_failure(),
        )
    with pytest.raises(ValueError, match="missing attempt"):
        dataclasses.replace(
            lookup_account.attempts[0],
            terminal=FinlandMemberPayloadLookupTerminal.MISSING,
            failure=_missing_failure(),
            payload_binding_observation=None,
        )


def test_checker_rejects_forged_missing_variant_fields() -> None:
    parsed = parse_clause(
        "muutetaan asetuksen (127/2023) 3 ja 4 § seuraavasti:",
        statute_id=_request().affecting_work_id,
        source_expression_request=_request().source_expression_request,
    )
    source_population = parsed.source_expression_population
    assert source_population is not None
    member = source_population.expressions[0].members[0]
    request = _request()
    account = build_finland_source_formula_occurrence_terminal_account(
        disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_WITHHELD,
        detail="formula withheld for missing-variant checker",
    )
    population = build_finland_amendment_member_effect_population(
        request=request,
        formula_account=account,
        source_expression_population=None,
        coordinate_observation=None,
    )
    attempt = population.payload_lookup_account.attempts[0]
    object.__setattr__(attempt, "terminal", FinlandMemberPayloadLookupTerminal.MISSING)
    object.__setattr__(attempt, "member_reference", member)
    object.__setattr__(attempt, "payload_binding_observation", None)
    object.__setattr__(attempt, "failure", _missing_failure())
    object.__setattr__(attempt, "attempt_root", _attempt_root(attempt))
    object.__setattr__(
        population.payload_lookup_account,
        "account_root",
        _account_root(population.payload_lookup_account),
    )
    with pytest.raises(ValueError, match="produced member reference"):
        check_finland_amendment_member_effect_population(population)

    population = build_finland_amendment_member_effect_population(
        request=request,
        formula_account=account,
        source_expression_population=None,
        coordinate_observation=None,
    )
    attempt = population.payload_lookup_account.attempts[0]
    object.__setattr__(attempt, "terminal", FinlandMemberPayloadLookupTerminal.MISSING)
    object.__setattr__(attempt, "member_reference", None)
    object.__setattr__(attempt, "chapter_scope", None)
    object.__setattr__(attempt, "part_scope", None)
    object.__setattr__(attempt, "failure", _missing_failure())
    object.__setattr__(attempt, "attempt_root", _attempt_root(attempt))
    object.__setattr__(population.payload_lookup_account, "missing_count", 0)
    object.__setattr__(population.payload_lookup_account, "supplied_count", 2)
    object.__setattr__(
        population.payload_lookup_account,
        "account_root",
        _account_root(population.payload_lookup_account),
    )
    with pytest.raises(ValueError, match="exactly one missing unit|missing rows"):
        check_finland_amendment_member_effect_population(population)


def test_checker_rejects_forged_missing_binding_evidence_and_wrong_role() -> None:
    account, source_population, coordinate, lookup_account = _real_binding_bundle()
    population = build_finland_amendment_member_effect_population(
        request=_request(),
        formula_account=account,
        source_expression_population=source_population,
        coordinate_observation=coordinate,
        payload_lookup_account=lookup_account,
    )
    attempt = population.payload_lookup_account.attempts[0]
    object.__setattr__(attempt, "terminal", FinlandMemberPayloadLookupTerminal.MISSING)
    object.__setattr__(attempt, "member_reference", None)
    object.__setattr__(attempt, "chapter_scope", None)
    object.__setattr__(attempt, "part_scope", None)
    object.__setattr__(attempt, "failure", _missing_failure())
    object.__setattr__(attempt, "attempt_root", _attempt_root(attempt))
    object.__setattr__(
        population.payload_lookup_account,
        "account_root",
        _account_root(population.payload_lookup_account),
    )
    with pytest.raises(ValueError, match="binding evidence"):
        check_finland_amendment_member_effect_population(population)

    population = build_finland_amendment_member_effect_population(
        request=_request(),
        formula_account=account,
        source_expression_population=source_population,
        coordinate_observation=coordinate,
        payload_lookup_account=lookup_account,
    )
    object.__setattr__(
        population.payload_lookup_account.attempts[0],
        "terminal",
        FinlandMemberPayloadLookupTerminal.EXCESS,
    )
    object.__setattr__(
        population.payload_lookup_account.attempts[0],
        "failure",
        _excess_failure(),
    )
    object.__setattr__(
        population.payload_lookup_account.attempts[0],
        "attempt_root",
        _attempt_root(population.payload_lookup_account.attempts[0]),
    )
    object.__setattr__(
        population.payload_lookup_account,
        "account_root",
        _account_root(population.payload_lookup_account),
    )
    with pytest.raises(ValueError, match="positional role"):
        check_finland_amendment_member_effect_population(population)


def test_attrs_only_payload_change_flips_payload_and_effect_roots() -> None:
    account, source_population, coordinate, lookup_account = _real_binding_bundle()
    population = build_finland_amendment_member_effect_population(
        request=_request(),
        formula_account=account,
        source_expression_population=source_population,
        coordinate_observation=coordinate,
        payload_lookup_account=lookup_account,
    )
    member = population.members[0]
    assert member.payload is not None
    before_payload_root = member.payload_value_root
    before_effect_root = member.effect_root
    from lawvm.core.frozen_values import FrozenDict
    from lawvm.finland import amendment_member_effect as owner

    object.__setattr__(
        member.payload,
        "attrs",
        FrozenDict({**dict(member.payload.attrs), "hostile_attr": "1"}),
    )
    flipped = owner._payload_value_root(member.payload)
    assert flipped != before_payload_root
    object.__setattr__(member, "payload_value_root", flipped)
    assert member.replace_intent is not None
    object.__setattr__(
        member,
        "replace_action_root",
        owner._replace_action_root(
            intent=member.replace_intent,
            payload_value_root=flipped,
        ),
    )
    # Effect root still commits the pre-tamper recipe fields until rewritten.
    assert member.effect_root == before_effect_root
    with pytest.raises(ValueError, match="payload value root|effect root|Replace"):
        check_finland_amendment_member_effect_population(population)


def test_mutating_live_lookup_ir_after_detach_does_not_change_retained_payload() -> None:
    account, source_population, coordinate = _verified_formula_inputs()
    from lawvm.finland.source_model import AmendmentSourceModel
    import lxml.etree as etree
    from lawvm.core.frozen_values import FrozenDict

    amendment_xml = get_corpus().read_source("2026/87")
    assert amendment_xml is not None
    source_model = AmendmentSourceModel.from_tree(
        etree.fromstring(amendment_xml),
        source_ref="2026/87",
        source_bytes=amendment_xml,
        payload_tree=etree.fromstring(amendment_xml),
        payload_source_bytes=amendment_xml,
        payload_language=LanguageTag(value="sv"),
    )
    member = source_population.expressions[0].members[0]
    binding = source_model.payload_realization_binding(
        "section",
        member.label,
        target_chapter=member.chapter_scope.value,
        target_part=member.part_scope.value,
    )
    lookup = source_model.lookup_payload_ir_for_binding(binding)
    assert lookup.payload_ir is not None
    live = lookup.payload_ir
    from lawvm.finland.amendment_member_effect import _detach_attrs_inclusive_payload

    detached, root, _detail = _detach_attrs_inclusive_payload(live)
    assert detached is not None and root is not None
    assert detached is not live
    object.__setattr__(live, "text", live.text + " hostile-live-mutation")
    object.__setattr__(
        live,
        "attrs",
        FrozenDict({**dict(live.attrs), "hostile_live": "1"}),
    )
    from lawvm.finland.amendment_member_effect import _payload_value_root

    assert _payload_value_root(detached) == root
    assert detached.text != live.text


def test_contract_and_target_tamper_are_rejected_by_checker() -> None:
    account, source_population, coordinate, lookup_account = _real_binding_bundle()
    population = build_finland_amendment_member_effect_population(
        request=_request(),
        formula_account=account,
        source_expression_population=source_population,
        coordinate_observation=coordinate,
        payload_lookup_account=lookup_account,
    )
    member = population.members[0]
    assert member.replace_intent is not None
    from lawvm.core.canonical_intent import CoverageMode, ExecutionContract
    from lawvm.core.occupancy import OccupancyPolicy

    hostile = dataclasses.replace(
        member.replace_intent,
        contract=ExecutionContract(
            occupancy=OccupancyPolicy.fresh_insert(),
            coverage=CoverageMode.EXACT,
        ),
    )
    object.__setattr__(member, "replace_intent", hostile)
    with pytest.raises(ValueError, match="Replace contract|accepted Replace"):
        check_finland_amendment_member_effect_population(population)


def test_checker_module_does_not_import_population_builder() -> None:
    import ast
    from pathlib import Path

    source = Path("src/lawvm/finland/amendment_member_effect_check.py").read_text()
    tree = ast.parse(source)
    imported_names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "lawvm.finland.amendment_member_effect":
            for alias in node.names:
                imported_names.add(alias.name)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            assert node.func.id not in {
                "build_finland_amendment_member_effect_population",
                "build_finland_member_payload_lookup_account",
                "observe_finland_member_effect_population",
            }
    assert "build_finland_amendment_member_effect_population" not in imported_names
    assert "build_finland_member_payload_lookup_account" not in imported_names


def test_process_path_payload_action_closure_survives_pythonoptimize() -> None:
    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping real FI member-effect path")
    corpus = get_corpus()
    parent_xml = corpus.read_source("2023/127")
    assert parent_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    formula_rows: list[FinlandSourceFormulaOccurrenceResult] = []
    populations: list[FinlandAmendmentMemberEffectPopulation] = []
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
        ),
    )
    assert len(populations) == 1
    population = populations[0]
    assert population.coverage_owned == 2
    assert population.payload_lookup_account.expected_count == 2
    assert all(
        member.disposition is FinlandAmendmentMemberDisposition.ACCEPTED
        for member in population.members
    )
    check_finland_amendment_member_effect_population(population)


def test_checker_rejects_forged_expected_count_not_joining_request() -> None:
    """Hostile wrong cardinality: attempt arithmetic can look local-exact while
    expected_count no longer joins the typed request labels."""

    account, source_population, coordinate, lookup_account = _real_binding_bundle()
    population = build_finland_amendment_member_effect_population(
        request=_request(),
        formula_account=account,
        source_expression_population=source_population,
        coordinate_observation=coordinate,
        payload_lookup_account=lookup_account,
    )
    assert population.payload_lookup_account.expected_count == 2
    check_finland_amendment_member_effect_population(population)
    # Keep attempt length locally exact under forged expected_count=1:
    # supplied=2 → excess_count=1 → attempts must be 1+1=2.
    object.__setattr__(population.payload_lookup_account, "expected_count", 1)
    object.__setattr__(
        population.payload_lookup_account,
        "account_root",
        _account_root(population.payload_lookup_account),
    )
    object.__setattr__(population, "population_root", _population_root(population))
    with pytest.raises(ValueError, match="payload lookup account count is not exact"):
        check_finland_amendment_member_effect_population(population)


def test_checker_does_not_hardcode_two_member_cardinality() -> None:
    source = inspect.getsource(check_finland_amendment_member_effect_population)
    assert "expected_count != 2" not in source
    assert "coverage_total != 2" not in source
    assert "two seeded members" not in source


def test_checked_subject_member_inputs_match_explicit_request_consumer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from lawvm.finland.source_revision_physical_occurrence import (
        FinlandPhysicalOccurrenceDisposition,
    )
    from tests.test_fi_parser_denominator_eligibility import (
        capture_checked_subject_products,
    )

    capture = capture_checked_subject_products(
        monkeypatch, "2026/87", "2023/127", ("3", "4")
    )
    from lawvm.finland.metadata import FinlandOperativeClauseSelection

    selection = capture.acquisition.operative_clause_selection
    assert type(selection) is FinlandOperativeClauseSelection
    assert capture.parse_count == 1
    member_inputs = _member_effect_compile_inputs_from_checked_subject(
        amendment_id=capture.amendment_id,
        parent_id=capture.parent_id,
        acquisition=capture.acquisition,
        parse_result=capture.parse_result,
        receiving_agreement=capture.receiving_agreement,
        eligibility_agreement=capture.eligibility_agreement,
        selected_terminal=capture.selected_terminal,
    )
    assert type(member_inputs) is FinlandMemberEffectCompileInputs
    assert member_inputs.formula_account.disposition is (
        FinlandPhysicalOccurrenceDisposition.VERIFIED
    )
    explicit_request = FinlandSourceFormulaOccurrenceRequest.exact_whole_section_replace(
        affecting_work_id="2026/87",
        affected_work_id="2023/127",
        labels=("3", "4"),
    )
    from lawvm.finland.source_formula_carriage import (
        build_finland_source_formula_occurrence_result,
    )

    explicit_formula = build_finland_source_formula_occurrence_result(
        request=explicit_request,
        amendment_id="2026/87",
        parent_id="2023/127",
        raw_bytes=capture.acquisition.source_model.source_bytes,
        source_witness=capture.acquisition.source_witness_projection.record,
        selection=selection,
        parser_evidence=capture.parse_result.parser_evidence,
        source_expression_population=(
            capture.parse_result.source_expression_population
        ),
    )
    explicit_member = member_effect_compile_inputs_from_formula_products(
        request=explicit_request,
        formula_account=explicit_formula.account,
        source_expression_population=(
            capture.parse_result.source_expression_population
        ),
        raw_bytes=capture.acquisition.source_model.source_bytes,
        source_witness=capture.acquisition.source_witness_projection.record,
        selection=selection,
        parser_evidence=capture.parse_result.parser_evidence,
    )
    assert member_inputs.request == explicit_member.request
    assert member_inputs.formula_account.evidence_root == (
        explicit_member.formula_account.evidence_root
    )
    population = observe_finland_member_effect_population(
        member_effect_inputs=member_inputs,
        source_model=capture.acquisition.source_model,
    )
    explicit_population = observe_finland_member_effect_population(
        member_effect_inputs=explicit_member,
        source_model=capture.acquisition.source_model,
    )
    check_finland_amendment_member_effect_population(population)
    check_finland_amendment_member_effect_population(explicit_population)
    assert population.population_root == explicit_population.population_root
    assert population.coverage_owned == 2
    assert capture.parse_count == 1


def test_checked_subject_member_preserves_negative_formula_account(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from lawvm.finland.source_revision_physical_occurrence import (
        FinlandPhysicalOccurrenceDisposition,
    )
    from tests.test_fi_parser_denominator_eligibility import (
        capture_checked_subject_products,
    )

    capture = capture_checked_subject_products(
        monkeypatch, "2026/100", "2024/716", ("1",)
    )
    parse_without_population = dataclasses.replace(
        capture.parse_result,
        source_expression_population=None,
    )
    member_inputs = _member_effect_compile_inputs_from_checked_subject(
        amendment_id=capture.amendment_id,
        parent_id=capture.parent_id,
        acquisition=capture.acquisition,
        parse_result=parse_without_population,
        receiving_agreement=capture.receiving_agreement,
        eligibility_agreement=capture.eligibility_agreement,
        selected_terminal=capture.selected_terminal,
    )
    assert member_inputs.formula_account.disposition is (
        FinlandPhysicalOccurrenceDisposition.SOURCE_FORMULA_PROFILE_MISMATCH
    )
    population = observe_finland_member_effect_population(
        member_effect_inputs=member_inputs,
        source_model=capture.acquisition.source_model,
    )
    check_finland_amendment_member_effect_population(population)
    assert population.coverage_owned == 0
