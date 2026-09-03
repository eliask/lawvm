"""Focused Finland compiled exact-section Replace tests."""

import copy
import dataclasses
import inspect
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from lawvm.core.canonical_intent import IntentKind, NodeTarget
from lawvm.core.expression_account import LanguageTag
from lawvm.core.ir import IRNode, LegalAddress
from lawvm.core.semantic_types import IRNodeKind
from lawvm.finland import amendment_member_effect as member_effect_owner
from lawvm.finland.amendment_member_effect import (
    FinlandAmendmentMemberDisposition,
    FinlandAmendmentMemberEffectPopulation,
    FinlandMemberEffectCompileInputs,
    FinlandMemberPayloadLookupAccount,
    FinlandMemberPayloadLookupFailure,
    FinlandMemberPayloadLookupPhase,
    FinlandMemberPayloadLookupTerminal,
    build_finland_amendment_member_effect_population,
    build_finland_member_payload_lookup_account,
)
from lawvm.finland.amendment_member_effect_check import (
    check_finland_amendment_member_effect_population,
)
from lawvm.finland.corpus import get_corpus
from lawvm.finland.helpers import _fi_label_postprocessor
from lawvm.finland.johtolause import parse_clause
from lawvm.finland.metadata import (
    get_johtolause_from_tree,
    get_johtolause_source_selection,
)
from lawvm.finland.process_acquisition import FiSourceWitnessProjection
from lawvm.finland.process_pipeline import process_muutoslaki
from lawvm.finland.process_request import ProcessAmendmentRequest
from lawvm.finland.process_result_builder import ProcessAmendmentSinks
from lawvm.finland.source_coordinate_provenance import (
    build_finland_source_coordinate_provenance,
)
from lawvm.finland.source_formula_carriage import (
    FinlandSourceFormulaOccurrenceRequest,
)
from lawvm.finland.source_revision_physical_occurrence import (
    FinlandPhysicalOccurrenceDisposition,
    build_finland_source_formula_occurrence_terminal_account,
)
from lawvm.finland.statute import ReplayState, StatuteContext
from lawvm.finland.compiled_exact_section_replace import (
    CompiledExactSectionReplace,
    ConservedUpstreamResidual,
    ConservedUpstreamResidualKind,
    ExpectedTopologyConsequence,
    FinlandCompiledApplicabilityStatus,
    FinlandCompiledContextualBindingNeed,
    FinlandCompiledExactSectionReplaceAccount,
    FinlandCompiledExactSectionReplaceConstruction,
    FinlandCompiledExactSectionReplaceOccurrence,
    FinlandCompiledExactSectionReplaceSource,
    FinlandCompiledExactSectionReplaceSourceClaims,
    FinlandCompiledLineageStatus,
    FinlandCompiledMemberSourceRelation,
    FinlandCompiledOccurrenceCoverage,
    FinlandCompiledOccurrenceIntrinsicCollision,
    FinlandCompiledSourceTemporalStatus,
    NonPositiveMember,
    _compile_positive_terminal,
    _success_pairs,
    adapt_finland_amendment_member_effect_population,
)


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


def _real_components():
    """Return the checked source components used by the existing FI route."""

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping real FI path")
    import lxml.etree as etree

    corpus = get_corpus()
    parent_xml = corpus.read_source("2023/127")
    amendment_xml = corpus.read_source("2026/87")
    assert parent_xml is not None
    assert amendment_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    formula_rows = []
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
            source_formula_occurrence_results_out=formula_rows,
            source_witness_projections_out=projections,
        ),
    )
    assert len(formula_rows) == 1
    assert formula_rows[0].account.disposition is FinlandPhysicalOccurrenceDisposition.VERIFIED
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
    from lawvm.finland.source_model import AmendmentSourceModel

    source_model = AmendmentSourceModel.from_tree(
        tree,
        source_ref="2026/87",
        source_bytes=amendment_xml,
        payload_tree=etree.fromstring(amendment_xml),
        payload_source_bytes=amendment_xml,
        payload_language=LanguageTag(value="sv"),
    )
    account = formula_rows[0].account
    lookup_account = build_finland_member_payload_lookup_account(
        member_effect_inputs=FinlandMemberEffectCompileInputs(
            request=_request(),
            formula_account=account,
            source_expression_population=parsed.source_expression_population,
            coordinate_observation=coordinate,
        ),
        source_model=source_model,
    )
    population = build_finland_amendment_member_effect_population(
        request=_request(),
        formula_account=account,
        source_expression_population=parsed.source_expression_population,
        coordinate_observation=coordinate,
        payload_lookup_account=lookup_account,
    )
    check_finland_amendment_member_effect_population(population)
    return account, parsed.source_expression_population, coordinate, lookup_account, population


@pytest.fixture(scope="module")
def real_population() -> FinlandAmendmentMemberEffectPopulation:
    """Use the existing process sink for the primary 2026/87 witness."""

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping real FI path")
    corpus = get_corpus()
    parent_xml = corpus.read_source("2023/127")
    amendment_xml = corpus.read_source("2026/87")
    assert parent_xml is not None
    assert amendment_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    formula_rows = []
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
    assert len(formula_rows) == 1
    assert len(populations) == 1
    population = populations[0]
    check_finland_amendment_member_effect_population(population)
    return population


def _all_unavailable_population() -> FinlandAmendmentMemberEffectPopulation:
    request = _request()
    formula_account = build_finland_source_formula_occurrence_terminal_account(
        disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_WITHHELD,
        detail="synthetic formula account is unavailable",
    )
    population = build_finland_amendment_member_effect_population(
        request=request,
        formula_account=formula_account,
        source_expression_population=None,
        coordinate_observation=None,
    )
    check_finland_amendment_member_effect_population(population)
    return population


def _binding_failure_attempt(attempt):
    return dataclasses.replace(
        attempt,
        payload_binding_observation=None,
        detached_payload=None,
        payload_value_root=None,
        failure=FinlandMemberPayloadLookupFailure(
            phase=FinlandMemberPayloadLookupPhase.BINDING,
            exception_type="SyntheticBindingFailure",
            detail="synthetic binding refusal remains a typed residual",
        ),
        terminal=FinlandMemberPayloadLookupTerminal.BINDING_FAILURE,
    )


def _excess_attempt(attempt, *, order: int):
    assert attempt.member_reference is not None
    return dataclasses.replace(
        attempt,
        source_order=order,
        member_reference=dataclasses.replace(attempt.member_reference, source_order=order),
        terminal=FinlandMemberPayloadLookupTerminal.EXCESS,
        detached_payload=None,
        payload_value_root=None,
        failure=FinlandMemberPayloadLookupFailure(
            phase=FinlandMemberPayloadLookupPhase.PAYLOAD_LOOKUP,
            exception_type="SyntheticExcessLookup",
            detail="synthetic excess lookup remains an account residual",
        ),
    )


def test_primary_process_sink_adapts_every_member_to_one_terminal(
    real_population: FinlandAmendmentMemberEffectPopulation,
) -> None:
    account = adapt_finland_amendment_member_effect_population(
        checked_population=real_population,
    )
    assert tuple(member.label for member in real_population.members) == ("3", "4")
    assert len(account.member_terminals) == len(real_population.members) == 2
    assert all(type(terminal) is CompiledExactSectionReplace for terminal in account.member_terminals)
    assert account.upstream_residuals == ()
    assert account.coverage == FinlandCompiledOccurrenceCoverage(
        input_member_total=2,
        member_terminal_total=2,
        positive_terminal_total=2,
        non_positive_terminal_total=0,
        upstream_residual_input_total=0,
        upstream_residual_terminal_total=0,
        output_terminal_total=2,
    )
    first_terminal = account.member_terminals[0]
    assert type(first_terminal) is CompiledExactSectionReplace
    occurrence = first_terminal.occurrence
    roots = {
        occurrence.occurrence_id,
        occurrence.construction.replace_action_root,
        account.successful_population_root,
        account.account_root,
    }
    assert len(roots) == 4
    assert all(root.startswith("sha256:") for root in roots)


def test_primary_source_member_payload_action_and_claim_joins_are_exact(
    real_population: FinlandAmendmentMemberEffectPopulation,
) -> None:
    account = adapt_finland_amendment_member_effect_population(
        checked_population=real_population,
    )
    for terminal, member, attempt in zip(
        account.member_terminals,
        real_population.members,
        real_population.payload_lookup_account.attempts,
        strict=True,
    ):
        assert type(terminal) is CompiledExactSectionReplace
        occurrence = terminal.occurrence
        construction = occurrence.construction
        source = occurrence.source
        assert terminal.source_relation.member_effect is member
        assert terminal.source_relation.lookup_attempt is attempt
        assert source.request is real_population.request
        assert source.formula_account is real_population.formula_account
        assert source.member is member.member_reference
        assert source.coordinate is member.coordinate_member
        assert source.payload_binding_observation is member.payload_binding_observation
        assert construction.affected_work_id == real_population.request.affected_work_id
        assert construction.payload is member.payload
        assert construction.payload_value_root == member.payload_value_root
        assert construction.replace_value is member.replace_intent
        assert construction.replace_value.kind is IntentKind.REPLACE
        assert type(construction.replace_value.target) is NodeTarget
        assert construction.replace_value.target.address == LegalAddress(
            path=(("section", member.label),)
        )
        assert construction.replace_action_root == member.replace_action_root
        assert source.payload_binding_observation.binding.legal_target == (
            construction.replace_value.target.address
        )
        assert occurrence.source_claims == FinlandCompiledExactSectionReplaceSourceClaims(
            temporal=FinlandCompiledSourceTemporalStatus.NOT_COMPUTED,
            applicability=FinlandCompiledApplicabilityStatus.NOT_COMPUTED,
            lineage=FinlandCompiledLineageStatus.NOT_ASSERTED,
            contextual_binding_need=FinlandCompiledContextualBindingNeed.NOT_REQUIRED,
            expected_topology=ExpectedTopologyConsequence.TOPOLOGY_PRESERVED,
        )
        assert occurrence.source_claims.expected_topology is ExpectedTopologyConsequence.TOPOLOGY_PRESERVED
        assert real_population.authorizes_mutation is False
        assert not hasattr(occurrence, "authorizes_mutation")


def test_all_unavailable_population_is_total_non_positive_account() -> None:
    account = adapt_finland_amendment_member_effect_population(
        checked_population=_all_unavailable_population(),
    )
    assert len(account.member_terminals) == 2
    assert all(type(terminal) is NonPositiveMember for terminal in account.member_terminals)
    dispositions: list[FinlandAmendmentMemberDisposition] = []
    for terminal in account.member_terminals:
        assert type(terminal) is NonPositiveMember
        dispositions.append(terminal.disposition)
    assert dispositions == [
        FinlandAmendmentMemberDisposition.UNAVAILABLE,
        FinlandAmendmentMemberDisposition.UNAVAILABLE,
    ]
    assert account.coverage.positive_terminal_total == 0
    assert account.coverage.non_positive_terminal_total == 2
    assert account.coverage.output_terminal_total == 2
    assert account.successful_population_root.startswith("sha256:")
    assert all(
        not hasattr(terminal, "occurrence")
        for terminal in account.member_terminals
        if type(terminal) is NonPositiveMember
    )


def test_mixed_positive_and_binding_failure_conserves_both_member_terminals() -> None:
    formula_account, source_population, coordinate, lookup_account, _population = _real_components()
    mixed_lookup = FinlandMemberPayloadLookupAccount(
        expected_count=2,
        supplied_count=2,
        missing_count=0,
        attempts=(lookup_account.attempts[0], _binding_failure_attempt(lookup_account.attempts[1])),
    )
    mixed = build_finland_amendment_member_effect_population(
        request=_request(),
        formula_account=formula_account,
        source_expression_population=source_population,
        coordinate_observation=coordinate,
        payload_lookup_account=mixed_lookup,
    )
    check_finland_amendment_member_effect_population(mixed)
    account = adapt_finland_amendment_member_effect_population(checked_population=mixed)
    assert [type(terminal) for terminal in account.member_terminals] == [
        CompiledExactSectionReplace,
        NonPositiveMember,
    ]
    positive_terminal, non_positive_terminal = account.member_terminals
    assert type(positive_terminal) is CompiledExactSectionReplace
    assert type(non_positive_terminal) is NonPositiveMember
    assert (
        non_positive_terminal.disposition
        is FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_BINDING_UNAVAILABLE
    )
    assert account.coverage.positive_terminal_total == 1
    assert account.coverage.non_positive_terminal_total == 1
    assert account.coverage.output_terminal_total == 2
    assert positive_terminal.occurrence is not None


def test_excess_lookup_attempt_is_one_account_residual_and_no_occurrence() -> None:
    formula_account, source_population, coordinate, lookup_account, _population = _real_components()
    excess = _excess_attempt(lookup_account.attempts[0], order=2)
    lookup_with_excess = FinlandMemberPayloadLookupAccount(
        expected_count=2,
        supplied_count=3,
        missing_count=0,
        attempts=(*lookup_account.attempts, excess),
    )
    population = build_finland_amendment_member_effect_population(
        request=_request(),
        formula_account=formula_account,
        source_expression_population=source_population,
        coordinate_observation=coordinate,
        payload_lookup_account=lookup_with_excess,
    )
    check_finland_amendment_member_effect_population(population)
    account = adapt_finland_amendment_member_effect_population(checked_population=population)
    assert all(type(terminal) is NonPositiveMember for terminal in account.member_terminals)
    for terminal in account.member_terminals:
        assert type(terminal) is NonPositiveMember
        assert (
            terminal.disposition
            is FinlandAmendmentMemberDisposition.CONTRADICTION
        )
    assert len(account.upstream_residuals) == 1
    residual = account.upstream_residuals[0]
    assert type(residual) is ConservedUpstreamResidual
    assert residual.residual_kind is ConservedUpstreamResidualKind.EXCESS_LOOKUP_ATTEMPT
    assert residual.excess_lookup_attempt is excess
    assert residual.invalid_input_commitment is None
    assert account.coverage.upstream_residual_input_total == 1
    assert account.coverage.upstream_residual_terminal_total == 1
    assert account.coverage.output_terminal_total == 3


def test_attrs_are_part_of_payload_value_commitment(
    real_population: FinlandAmendmentMemberEffectPopulation,
) -> None:
    member = real_population.members[0]
    assert member.payload is not None
    assert member.payload_value_root == member_effect_owner._payload_value_root(member.payload)
    altered_payload = dataclasses.replace(
        member.payload,
        attrs={**dict(member.payload.attrs), "w2a_test_attribute": "retained"},
    )
    assert altered_payload.to_jsonable_dict()["attrs"]["w2a_test_attribute"] == "retained"
    assert member_effect_owner._payload_value_root(altered_payload) != member.payload_value_root


def test_reordered_terminals_have_the_same_canonical_account_roots(
    real_population: FinlandAmendmentMemberEffectPopulation,
) -> None:
    baseline = adapt_finland_amendment_member_effect_population(
        checked_population=real_population,
    )
    reordered = dataclasses.replace(
        baseline,
        member_terminals=tuple(reversed(baseline.member_terminals)),
    )
    assert reordered.successful_population_root == baseline.successful_population_root
    assert reordered.account_root == baseline.account_root


def test_account_and_carrier_roots_are_stable_across_hash_seeds() -> None:
    code = """
from lawvm.finland.compiled_exact_section_replace import adapt_finland_amendment_member_effect_population
from lawvm.finland.amendment_member_effect import build_finland_amendment_member_effect_population
from lawvm.finland.source_formula_carriage import FinlandSourceFormulaOccurrenceRequest
from lawvm.finland.source_revision_physical_occurrence import FinlandPhysicalOccurrenceDisposition, build_finland_source_formula_occurrence_terminal_account
request = FinlandSourceFormulaOccurrenceRequest.exact_2026_87_to_2023_127()
population = build_finland_amendment_member_effect_population(
    request=request,
    formula_account=build_finland_source_formula_occurrence_terminal_account(
        disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_WITHHELD,
        detail='hash-seed fixture',
    ),
    source_expression_population=None,
    coordinate_observation=None,
)
account = adapt_finland_amendment_member_effect_population(checked_population=population)
print(account.successful_population_root)
print(account.account_root)
"""
    outputs = []
    for seed in ("1", "2", "random"):
        environment = dict(os.environ)
        environment["PYTHONHASHSEED"] = seed
        completed = subprocess.run(
            [sys.executable, "-c", code],
            cwd=Path(__file__).resolve().parents[1],
            env=environment,
            check=True,
            capture_output=True,
            text=True,
        )
        outputs.append(completed.stdout.splitlines())
    assert outputs[0] == outputs[1] == outputs[2]


def test_family_generic_request_does_not_key_eligibility_to_primary_ids() -> None:
    request = FinlandSourceFormulaOccurrenceRequest.exact_whole_section_replace(
        affecting_work_id="2026/100",
        affected_work_id="2024/716",
        labels=("1",),
    )
    assert request.affecting_work_id == "2026/100"
    assert request.affected_work_id == "2024/716"
    assert request.source_expression_request.expected_labels == ("1",)
    assert request.profile.construction_family == _request().profile.construction_family


def test_equal_action_distinct_source_members_have_distinct_occurrence_ids(
    real_population: FinlandAmendmentMemberEffectPopulation,
) -> None:
    """W2A-OPEN-EQUAL-ACTION-SOURCE-MEMBERS witness."""

    baseline = adapt_finland_amendment_member_effect_population(
        checked_population=real_population,
    ).member_terminals[0]
    assert type(baseline) is CompiledExactSectionReplace
    source = baseline.occurrence.source
    from lawvm.finland.johtolause.source_expression_population import (
        SourceExpressionScope,
        SourceExpressionScopeKind,
    )

    distinct_member = dataclasses.replace(
        source.member,
        chapter_scope=SourceExpressionScope(
            SourceExpressionScopeKind.EXPLICIT,
            "synthetic-distinct-source-scope",
        ),
    )
    distinct_query = dataclasses.replace(
        source.payload_binding_observation.lookup.query,
        chapter="synthetic-distinct-source-scope",
    )
    distinct_lookup = dataclasses.replace(
        source.payload_binding_observation.lookup,
        query=distinct_query,
    )
    distinct_observation = dataclasses.replace(
        source.payload_binding_observation,
        lookup=distinct_lookup,
    )
    distinct_source = dataclasses.replace(
        source,
        member=distinct_member,
        payload_binding_observation=distinct_observation,
    )
    distinct_occurrence = dataclasses.replace(
        baseline.occurrence,
        source=distinct_source,
        construction=dataclasses.replace(baseline.occurrence.construction),
    )
    assert distinct_member != source.member
    assert distinct_occurrence.construction.replace_value == baseline.occurrence.construction.replace_value
    assert distinct_occurrence.construction.replace_action_root == baseline.occurrence.construction.replace_action_root
    assert distinct_occurrence.occurrence_id != baseline.occurrence.occurrence_id
    assert distinct_occurrence.occurrence_id.startswith("sha256:")


def test_duplicate_intrinsic_occurrence_id_is_a_collision_not_an_ordinal_repair(
    real_population: FinlandAmendmentMemberEffectPopulation,
) -> None:
    positive = adapt_finland_amendment_member_effect_population(
        checked_population=real_population,
    ).member_terminals[0]
    assert type(positive) is CompiledExactSectionReplace
    duplicate = dataclasses.replace(positive)
    with pytest.raises(FinlandCompiledOccurrenceIntrinsicCollision, match="ordinal"):
        _success_pairs((positive, duplicate))


def test_constructor_rejects_target_payload_and_work_join_violations(
    real_population: FinlandAmendmentMemberEffectPopulation,
) -> None:
    positive = adapt_finland_amendment_member_effect_population(
        checked_population=real_population,
    ).member_terminals[0]
    assert type(positive) is CompiledExactSectionReplace
    construction = positive.occurrence.construction
    with pytest.raises(TypeError, match="NodeTarget"):
        dataclasses.replace(construction, target=object())
    with pytest.raises(ValueError, match="section node"):
        dataclasses.replace(
            construction,
            target=NodeTarget(LegalAddress(path=(("subsection", "3"),))),
        )
    body = IRNode(kind=IRNodeKind.BODY, label="3", text="not a section")
    with pytest.raises(ValueError, match="payload must be a section"):
        dataclasses.replace(
            construction,
            payload=body,
            payload_value_root=member_effect_owner._payload_value_root(body),
        )
    other_payload = real_population.members[1].payload
    assert other_payload is not None
    with pytest.raises(ValueError, match="labels differ"):
        dataclasses.replace(
            construction,
            payload=other_payload,
            payload_value_root=member_effect_owner._payload_value_root(other_payload),
        )
    with pytest.raises(ValueError, match="affected work"):
        dataclasses.replace(
            positive.occurrence,
            construction=dataclasses.replace(
                construction,
                affected_work_id="fi:unrelated-work",
            ),
        )


def test_constructor_rejects_stale_roots_and_forged_action_join(
    real_population: FinlandAmendmentMemberEffectPopulation,
) -> None:
    positive = adapt_finland_amendment_member_effect_population(
        checked_population=real_population,
    ).member_terminals[0]
    assert type(positive) is CompiledExactSectionReplace
    construction = positive.occurrence.construction
    zero_root = "sha256:" + "0" * 64
    with pytest.raises(ValueError, match="payload value root is stale"):
        dataclasses.replace(construction, payload_value_root=zero_root)
    with pytest.raises(ValueError, match="action root is stale"):
        dataclasses.replace(construction, replace_action_root=zero_root)
    forged = dataclasses.replace(
        construction.replace_value,
        target=NodeTarget(LegalAddress(path=(("section", "4"),))),
    )
    with pytest.raises(ValueError, match="forged Replace join"):
        dataclasses.replace(construction, replace_value=forged)


def test_constructor_rejects_mixed_positive_non_positive_fields(
    real_population: FinlandAmendmentMemberEffectPopulation,
) -> None:
    positive = adapt_finland_amendment_member_effect_population(
        checked_population=real_population,
    ).member_terminals[0]
    assert type(positive) is CompiledExactSectionReplace
    with pytest.raises(ValueError, match="accepted disposition"):
        NonPositiveMember(
            source_relation=positive.source_relation,
            disposition=FinlandAmendmentMemberDisposition.ACCEPTED,
        )
    unavailable = _all_unavailable_population()
    relation = FinlandCompiledMemberSourceRelation(
        source_order=0,
        member_effect=unavailable.members[0],
        lookup_attempt=unavailable.payload_lookup_account.attempts[0],
        invalid_input_commitments=(),
    )
    with pytest.raises(ValueError, match="positive terminal requires an accepted"):
        CompiledExactSectionReplace(
            source_relation=relation,
            occurrence=positive.occurrence,
        )


def test_source_constructor_rejects_member_shape_and_unbounded_dynamic_values(
    real_population: FinlandAmendmentMemberEffectPopulation,
) -> None:
    positive = adapt_finland_amendment_member_effect_population(
        checked_population=real_population,
    ).member_terminals[0]
    assert type(positive) is CompiledExactSectionReplace
    source = positive.occurrence.source
    with pytest.raises(TypeError, match="source member must be exactly typed"):
        dataclasses.replace(source, member=object())
    with pytest.raises(TypeError, match="payload binding must be exactly typed"):
        dataclasses.replace(source, payload_binding_observation=object())
    coverage = positive.occurrence.construction
    account = adapt_finland_amendment_member_effect_population(
        checked_population=real_population,
    )
    with pytest.raises(TypeError, match="terminals must be a tuple"):
        FinlandCompiledExactSectionReplaceAccount(
            source_population=real_population,
            member_terminals=list(account.member_terminals),  # ty: ignore[invalid-argument-type]
            upstream_residuals=account.upstream_residuals,
            coverage=account.coverage,
        )
    with pytest.raises(ValueError, match="terminals exceed the bound"):
        FinlandCompiledExactSectionReplaceAccount(
            source_population=real_population,
            member_terminals=(positive,) * 65,
            upstream_residuals=account.upstream_residuals,
            coverage=account.coverage,
        )
    carriers = (
        FinlandCompiledExactSectionReplaceSource,
        FinlandCompiledExactSectionReplaceConstruction,
        FinlandCompiledExactSectionReplaceSourceClaims,
        FinlandCompiledExactSectionReplaceOccurrence,
        FinlandCompiledMemberSourceRelation,
        CompiledExactSectionReplace,
        NonPositiveMember,
        ConservedUpstreamResidual,
        FinlandCompiledOccurrenceCoverage,
        FinlandCompiledExactSectionReplaceAccount,
    )
    assert all("__dict__" not in cls.__slots__ for cls in carriers)
    assert coverage is positive.occurrence.construction


@pytest.mark.parametrize(
    ("case_name", "disposition"),
    (
        ("insert", FinlandAmendmentMemberDisposition.UNSUPPORTED),
        ("repeal", FinlandAmendmentMemberDisposition.UNSUPPORTED),
        ("text_patch", FinlandAmendmentMemberDisposition.UNSUPPORTED),
        ("move", FinlandAmendmentMemberDisposition.UNSUPPORTED),
        ("descendant", FinlandAmendmentMemberDisposition.REJECTED),
        ("facet", FinlandAmendmentMemberDisposition.REJECTED),
        ("ambiguous_scope", FinlandAmendmentMemberDisposition.AMBIGUOUS),
        ("unavailable", FinlandAmendmentMemberDisposition.UNAVAILABLE),
        ("unaccounted", FinlandAmendmentMemberDisposition.UNACCOUNTED),
        ("contradiction", FinlandAmendmentMemberDisposition.CONTRADICTION),
        (
            "source_account_integrity",
            FinlandAmendmentMemberDisposition.SOURCE_ACCOUNT_INTEGRITY,
        ),
        (
            "binding_unavailable",
            FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_BINDING_UNAVAILABLE,
        ),
        (
            "payload_value_unavailable",
            FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_VALUE_UNAVAILABLE,
        ),
    ),
)
def test_nearby_action_scope_and_residual_cases_are_typed_non_positive(
    case_name: str,
    disposition: FinlandAmendmentMemberDisposition,
) -> None:
    population = _all_unavailable_population()
    member = dataclasses.replace(
        population.members[0],
        disposition=disposition,
        detail=f"nearby {case_name} case remains outside positive compilation",
    )
    relation = FinlandCompiledMemberSourceRelation(
        source_order=0,
        member_effect=member,
        lookup_attempt=population.payload_lookup_account.attempts[0],
        invalid_input_commitments=(),
    )
    terminal = NonPositiveMember(source_relation=relation, disposition=disposition)
    assert terminal.disposition is disposition
    assert not hasattr(terminal, "occurrence")


def test_uncomputed_payload_value_is_a_typed_non_positive_terminal(
    real_population: FinlandAmendmentMemberEffectPopulation,
) -> None:
    accepted = real_population.members[0]
    member = dataclasses.replace(
        accepted,
        payload=None,
        payload_value_root=None,
        replace_intent=None,
        disposition=(
            FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_VALUE_NOT_COMPUTED
        ),
        detail="payload value is deliberately not computed",
        idempotence_proposition=None,
    )
    relation = FinlandCompiledMemberSourceRelation(
        source_order=0,
        member_effect=member,
        lookup_attempt=real_population.payload_lookup_account.attempts[0],
        invalid_input_commitments=(),
    )
    terminal = NonPositiveMember(
        source_relation=relation,
        disposition=member.disposition,
    )
    assert (
        terminal.disposition
        is FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_VALUE_NOT_COMPUTED
    )
    assert not hasattr(terminal, "occurrence")


def test_descendant_or_facet_source_member_is_not_a_positive_occurrence(
    real_population: FinlandAmendmentMemberEffectPopulation,
) -> None:
    positive = adapt_finland_amendment_member_effect_population(
        checked_population=real_population,
    ).member_terminals[0]
    assert type(positive) is CompiledExactSectionReplace
    source = positive.occurrence.source
    from lawvm.finland.johtolause.source_expression_population import (
        SourceExpressionSubReference,
    )

    descendant = dataclasses.replace(
        source.member,
        subreferences=(SourceExpressionSubReference(item="1"),),
    )
    with pytest.raises(ValueError, match="cannot have subreferences"):
        dataclasses.replace(source, member=descendant)


def test_no_plan_state_admission_outcome_authorization_or_public_codec_fields() -> None:
    forbidden = {
        "plan",
        "state",
        "admission",
        "outcome",
        "authorization",
        "permit",
        "mutation_authority",
        "serving",
        "timeline",
        "pit",
    }
    carriers = (
        FinlandCompiledExactSectionReplaceSource,
        FinlandCompiledExactSectionReplaceConstruction,
        FinlandCompiledExactSectionReplaceSourceClaims,
        FinlandCompiledExactSectionReplaceOccurrence,
        FinlandCompiledMemberSourceRelation,
        CompiledExactSectionReplace,
        NonPositiveMember,
        ConservedUpstreamResidual,
        FinlandCompiledOccurrenceCoverage,
        FinlandCompiledExactSectionReplaceAccount,
    )
    assert all(field.name not in forbidden for cls in carriers for field in dataclasses.fields(cls))
    assert not any(
        any(token in name.lower() for token in ("serialize", "codec", "to_json", "to_dict"))
        for name in dir(FinlandCompiledExactSectionReplaceAccount)
        if not name.startswith("_")
    )


def test_positive_adapter_is_source_waist_only_and_has_no_semantic_reach_back() -> None:
    compilation_source = "\n".join(
        (
            inspect.getsource(_compile_positive_terminal),
            inspect.getsource(adapt_finland_amendment_member_effect_population),
        )
    )
    for forbidden in (
        "LegalOperation",
        "ResolvedOp",
        "parse_clause",
        "target_resolver",
        "current_state",
        "direct_transition",
        "compile_timelines",
        "materialize_pit",
        "oracle",
    ):
        assert forbidden not in compilation_source
    assert "source_model" not in compilation_source
    assert "json.dumps" not in compilation_source
    assert "sqlite3" not in compilation_source


def test_member_and_account_authorization_properties_are_non_authorizing(
    real_population: FinlandAmendmentMemberEffectPopulation,
) -> None:
    account = adapt_finland_amendment_member_effect_population(
        checked_population=real_population,
    )
    assert real_population.authorizes_mutation is False
    for member in real_population.members:
        assert member.authorizes_mutation is False
    assert not hasattr(account, "authorizes_mutation")
