"""Second real eligible exact whole-section REPLACE shape (archive-backed).

Shape distinction vs primary ``2026/87`` → ``2023/127`` (sections 3 then 4,
sequential two-member): census Rank-2 ``2026/100`` → ``2024/716`` is a
**single-member** exact section:1 replacement (cardinality 1, no sequential
continuity pressure). IDs are regression coordinates only — eligibility and
routing remain family-generic. Observation ≠ authority; no history/PIT claim.
"""

import ast
import copy
import sqlite3
from pathlib import Path

import pytest

from lawvm.corpus_store import resolve_farchive_path
from lawvm.finland.amendment_member_effect import FinlandAmendmentMemberEffectPopulation
from lawvm.finland.amendment_member_effect_check import (
    check_finland_amendment_member_effect_population,
)
from lawvm.finland.corpus import get_corpus
from lawvm.finland.helpers import _fi_label_postprocessor
from lawvm.finland.process_pipeline import process_muutoslaki
from lawvm.finland.strict_profile import default_finland_strict_profile
from lawvm.finland.process_request import ProcessAmendmentRequest
from lawvm.finland.process_result_builder import ProcessAmendmentSinks
from lawvm.finland.source_formula_carriage import (
    FinlandSourceFormulaOccurrenceRequest,
    FinlandSourceFormulaOccurrenceResult,
)
from lawvm.finland.source_revision_physical_occurrence import (
    FinlandPhysicalOccurrenceDisposition,
)
from lawvm.finland.statute import ReplayState, StatuteContext
from lawvm.finland.structural_replace_transition import (
    FinlandStructuralReplaceTransitionPopulation,
    TransitionApplied,
)
from lawvm.finland.structural_replace_transition_check import (
    check_finland_structural_replace_transition_population,
)
from lawvm.finland.structural_replace_transition_consumer import (
    FinlandStructuralReplaceConsumerAccount,
    ReplaceSuccessorInput,
)

# Regression coordinates only — never used as production dispatch keys.
_SECOND_AFFECTING = "2026/100"
_SECOND_AFFECTED = "2024/716"
_SECOND_LABELS = ("1",)
_PRIMARY_AFFECTING = "2026/87"
_PRIMARY_AFFECTED = "2023/127"
_PRIMARY_LABELS = ("3", "4")

def _farchive_available() -> bool:
    candidate = resolve_farchive_path("finlex.farchive")[0]
    if not candidate.is_file() or candidate.stat().st_size < 128:
        return False
    try:
        with sqlite3.connect(f"file:{candidate}?mode=ro", uri=True) as connection:
            connection.execute("select name from sqlite_master limit 1").fetchone()
    except sqlite3.Error:
        return False
    return True



def _second_request() -> FinlandSourceFormulaOccurrenceRequest:
    return FinlandSourceFormulaOccurrenceRequest.exact_whole_section_replace(
        affecting_work_id=_SECOND_AFFECTING,
        affected_work_id=_SECOND_AFFECTED,
        labels=_SECOND_LABELS,
    )


def _second_bundle():
    """Real maintained selected-family bundle for the advertised route."""

    from lawvm.finland.compiler_source_selection.construct_process_handoff import (
        construct_selected_compiler_source_process_handoff,
    )
    from lawvm.finland.corpus import get_corpus_store

    bundle = construct_selected_compiler_source_process_handoff(
        get_corpus_store(),
        amendment_id=_SECOND_AFFECTING,
        parent_id=_SECOND_AFFECTED,
    )
    assert bundle is not None
    return bundle


def _run_second_shape() -> tuple[
    FinlandSourceFormulaOccurrenceResult,
    FinlandAmendmentMemberEffectPopulation,
    FinlandStructuralReplaceTransitionPopulation,
    FinlandStructuralReplaceConsumerAccount,
]:
    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping real FI path")
    corpus = get_corpus()
    parent_xml = corpus.read_source(_SECOND_AFFECTED)
    assert parent_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    formula_rows: list[FinlandSourceFormulaOccurrenceResult] = []
    member_pops: list[FinlandAmendmentMemberEffectPopulation] = []
    sealed_pops: list[FinlandStructuralReplaceTransitionPopulation] = []
    consumers: list[FinlandStructuralReplaceConsumerAccount] = []
    process_muutoslaki(
        ProcessAmendmentRequest(
            amendment_id=_SECOND_AFFECTING,
            state=ReplayState(ir=copy.deepcopy(context.base_ir)),
            ctx=context,
            replay_mode="legal_pit",
            parent_id=_SECOND_AFFECTED,
            corpus=corpus,
            source_formula_occurrence_request=_second_request(),
            compiler_source_handoff=_second_bundle(),
            strict_profile=default_finland_strict_profile(),
        ),
        ProcessAmendmentSinks(
            source_formula_occurrence_results_out=formula_rows,
            member_effect_populations_out=member_pops,
            structural_replace_transition_populations_out=sealed_pops,
            structural_replace_consumer_accounts_out=consumers,
        ),
    )
    assert len(formula_rows) == 1
    assert len(member_pops) == 1
    assert len(sealed_pops) == 1
    assert len(consumers) == 1
    return formula_rows[0], member_pops[0], sealed_pops[0], consumers[0]


def test_second_shape_is_cardinality_distinct_from_primary() -> None:
    """Load-bearing distinction: single-member vs primary two-member sequential."""

    primary = FinlandSourceFormulaOccurrenceRequest.exact_2026_87_to_2023_127()
    second = _second_request()
    assert primary.source_expression_request.expected_labels == _PRIMARY_LABELS
    assert len(primary.source_expression_request.expected_labels) == 2
    assert second.source_expression_request.expected_labels == _SECOND_LABELS
    assert len(second.source_expression_request.expected_labels) == 1
    assert primary.affecting_work_id != second.affecting_work_id
    assert primary.affected_work_id != second.affected_work_id


def test_second_shape_family_generic_request_has_no_id_dispatch_keys() -> None:
    """Eligibility is typed MUUTTAA + labels; factories do not embed ID branches."""

    module_path = Path("src/lawvm/finland/source_formula_carriage.py")
    tree = ast.parse(module_path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == (
            "validate_finland_source_formula_occurrence_request"
        ):
            body_src = ast.get_source_segment(module_path.read_text(encoding="utf-8"), node)
            assert body_src is not None
            assert _PRIMARY_AFFECTING not in body_src
            assert _SECOND_AFFECTING not in body_src
            assert '("3", "4")' not in body_src
            assert '("1",)' not in body_src
            break
    else:
        pytest.fail("validate_finland_source_formula_occurrence_request not found")

    coord_path = Path("src/lawvm/finland/source_coordinate_provenance.py")
    coord_src = coord_path.read_text(encoding="utf-8")
    # Former primary-only gates must not remain as eligibility dispatch.
    assert 'expected_labels == ("3", "4")' not in coord_src
    assert 'expected_categories = (\n        "NUM",\n        "CONJ",\n        "NUM",' not in coord_src


def test_second_shape_production_path_seals_and_consumes() -> None:
    _formula, members, sealed, consumer = _run_second_shape()
    assert _formula.account.disposition is FinlandPhysicalOccurrenceDisposition.VERIFIED
    assert members.coverage_total == 1
    assert members.coverage_owned == 1
    assert members.payload_lookup_account.expected_count == 1
    assert tuple(m.label for m in members.members) == _SECOND_LABELS
    assert all(m.disposition.value == "accepted" for m in members.members)
    check_finland_amendment_member_effect_population(members)

    check_finland_structural_replace_transition_population(sealed)
    assert sealed.coverage_total == 1
    assert sealed.coverage_residual == 0
    assert len(sealed.computations) == 1
    assert type(sealed.computations[0].result) is TransitionApplied

    assert len(consumer.dispositions) == 1
    assert type(consumer.dispositions[0]) is ReplaceSuccessorInput
    assert consumer.authorizes_mutation is False


def test_second_shape_member_effect_checker_accepts_single_member() -> None:
    """Independent checker must ACCEPT Rank-2 cardinality-1 populations."""

    _formula, members, _sealed, _consumer = _run_second_shape()
    assert members.coverage_total == 1
    assert members.payload_lookup_account.expected_count == 1
    check_finland_amendment_member_effect_population(members)


def test_second_shape_predecessor_reconstruction_guard_absent() -> None:
    """Eligibility-owned exclusion deleted the post-compile reconstruction reject."""

    import lawvm.finland.structural_replace_transition_consumer as consumer_mod

    assert not hasattr(
        consumer_mod, "reject_selected_family_resolved_op_reconstruction"
    )
    assert not hasattr(
        consumer_mod, "resolved_op_covered_by_structural_replace_consumer"
    )


def test_second_shape_compiled_path_omits_covered_resolvedop() -> None:
    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping real FI path")
    corpus = get_corpus()
    parent_xml = corpus.read_source(_SECOND_AFFECTED)
    assert parent_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    consumers: list[FinlandStructuralReplaceConsumerAccount] = []
    compiled: list = []
    formula_rows: list[FinlandSourceFormulaOccurrenceResult] = []
    process_muutoslaki(
        ProcessAmendmentRequest(
            amendment_id=_SECOND_AFFECTING,
            state=ReplayState(ir=copy.deepcopy(context.base_ir)),
            ctx=context,
            replay_mode="legal_pit",
            parent_id=_SECOND_AFFECTED,
            corpus=corpus,
            source_formula_occurrence_request=_second_request(),
            compiler_source_handoff=_second_bundle(),
            strict_profile=default_finland_strict_profile(),
        ),
        ProcessAmendmentSinks(
            source_formula_occurrence_results_out=formula_rows,
            structural_replace_consumer_accounts_out=consumers,
            compiled_ops_out=compiled,
        ),
    )
    assert len(consumers) == 1
    assert consumers[0].dispositions
    assert not any(
        isinstance(row, dict)
        and row.get("target_unit_kind") == "section"
        and row.get("target_norm") == "1"
        for row in compiled
    )


def test_hostile_id_keyed_request_mismatch_does_not_select_family() -> None:
    """Primary-keyed request cannot select or block Rank-2 eligibility routing.

    Eligibility owns family selection. A mismatched caller request must remain
    non-authorizing: it does not match_route for the Rank-2 IDs, and it must
    not change the Rank-2 consumer outcome versus a request-absent call.
    """

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping real FI path")
    corpus = get_corpus()
    parent_xml = corpus.read_source(_SECOND_AFFECTED)
    assert parent_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    mismatched = FinlandSourceFormulaOccurrenceRequest.exact_2026_87_to_2023_127()
    assert not mismatched.matches_route(
        amendment_id=_SECOND_AFFECTING,
        parent_id=_SECOND_AFFECTED,
    )

    def _run(
        *, request: FinlandSourceFormulaOccurrenceRequest | None
    ) -> tuple[tuple[tuple[str, str], ...], ...]:
        consumers: list[FinlandStructuralReplaceConsumerAccount] = []
        formula_rows: list[FinlandSourceFormulaOccurrenceResult] = []
        process_muutoslaki(
            ProcessAmendmentRequest(
                amendment_id=_SECOND_AFFECTING,
                state=ReplayState(ir=copy.deepcopy(context.base_ir)),
                ctx=context,
                replay_mode="legal_pit",
                parent_id=_SECOND_AFFECTED,
                corpus=corpus,
                source_formula_occurrence_request=request,
                compiler_source_handoff=_second_bundle(),
                strict_profile=default_finland_strict_profile(),
            ),
            ProcessAmendmentSinks(
                source_formula_occurrence_results_out=(
                    formula_rows if request is not None else None
                ),
                structural_replace_consumer_accounts_out=consumers,
            ),
        )
        assert len(consumers) == 1
        return tuple(sorted(consumers[0].covered_target_paths))

    without_request = _run(request=None)
    with_mismatch = _run(request=mismatched)
    assert without_request == with_mismatch
    assert without_request == ((("section", "1"),),)


def test_hostile_duplicate_label_request_rejected() -> None:
    with pytest.raises(ValueError, match="identity-distinct"):
        FinlandSourceFormulaOccurrenceRequest.exact_whole_section_replace(
            affecting_work_id=_SECOND_AFFECTING,
            affected_work_id=_SECOND_AFFECTED,
            labels=("1", "1"),
        )


def test_second_shape_roots_stable_under_hashseed_and_optimize() -> None:
    """Normal production path roots; hashseed/optimize exercised by CI wrappers."""

    _formula, members, sealed, consumer = _run_second_shape()
    member_root = members.population_root
    sealed_root = sealed.population_root
    consumer_root = consumer.account_root
    assert member_root.startswith("sha256:")
    assert sealed_root.startswith("sha256:")
    assert consumer_root.startswith("sha256:")
    # Re-run must reproduce roots (same process; CI also runs OPTIMIZE=1 / hashseed).
    _f2, members2, sealed2, consumer2 = _run_second_shape()
    assert members2.population_root == member_root
    assert sealed2.population_root == sealed_root
    assert consumer2.account_root == consumer_root
