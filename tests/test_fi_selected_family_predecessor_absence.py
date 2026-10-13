"""Exact absence of selected-family ResolvedOp omit/reject predecessors.

After eligibility→partition typed unit-to-lowered-operation exclusion owns
selected-family removal, request-derived omit labels, the mint skip helper, and
the post-compile reconstruction reject must be gone. This module pins that
absence and request/sink neutrality for the family; it does not claim CLEAR,
release, or corpus-wide coverage.
"""

from __future__ import annotations

import ast
import copy
import inspect
import os
from pathlib import Path

import pytest

from lawvm.finland.corpus import get_corpus
from lawvm.finland.helpers import _fi_label_postprocessor
from lawvm.finland.process_pipeline import process_muutoslaki
from lawvm.finland.process_request import ProcessAmendmentRequest
from lawvm.finland.process_result_builder import ProcessAmendmentSinks
from lawvm.finland.source_formula_carriage import (
    FinlandSourceFormulaOccurrenceRequest,
)
from lawvm.finland.statute import ReplayState, StatuteContext
from lawvm.finland.structural_replace_transition_consumer import (
    FinlandStructuralReplaceConsumerAccount,
)

_REPO = Path(__file__).resolve().parents[1]
_AFFECTING = "2026/87"
_AFFECTED = "2023/127"
_LABELS = ("3", "4")

_PREDECESSOR_TOKENS = (
    "selected_family_resolved_op_omit_labels",
    "_omit_selected_family_resolved_op_mint",
    "reject_selected_family_resolved_op_reconstruction",
    "FI_SELECTED_FAMILY_RESOLVEDOP_OMIT_LABELS",
    "FI_SELECTED_FAMILY_RESOLVEDOP_RECONSTRUCTION",
)

_PRODUCTION_PATHS = (
    "src/lawvm/finland/compile_amendment.py",
    "src/lawvm/finland/compile_group.py",
    "src/lawvm/finland/compile_group_boundary.py",
    "src/lawvm/finland/compile_group_lowering.py",
    "src/lawvm/finland/process_pipeline.py",
    "src/lawvm/finland/structural_replace_transition_consumer.py",
)


def _farchive_available() -> bool:
    configured = os.environ.get("LAWVM_FARCHIVE_DB")
    if configured:
        return Path(configured).is_file()
    return (_REPO / "data" / "finlex.farchive").is_file()


def test_selected_family_omit_and_reject_predecessors_absent_from_production() -> None:
    """Three named predecessors and their diagnostic codes must be deleted."""

    for relative in _PRODUCTION_PATHS:
        source = (_REPO / relative).read_text(encoding="utf-8")
        for token in _PREDECESSOR_TOKENS:
            assert token not in source, f"{token} still present in {relative}"

    import lawvm.finland.compile_group_lowering as lowering
    import lawvm.finland.structural_replace_transition_consumer as consumer

    assert not hasattr(lowering, "_omit_selected_family_resolved_op_mint")
    assert not hasattr(consumer, "reject_selected_family_resolved_op_reconstruction")
    assert not hasattr(consumer, "resolved_op_covered_by_structural_replace_consumer")

    request_params = inspect.signature(lowering.LowerGroupRequest).parameters
    assert "selected_family_resolved_op_omit_labels" not in request_params

    from lawvm.finland.compile_group_boundary import CompileGroupRequest

    group_params = inspect.signature(CompileGroupRequest).parameters
    assert "selected_family_resolved_op_omit_labels" not in group_params


def test_process_pipeline_has_no_reject_call_site() -> None:
    """AST census: process must not call the deleted reconstruction reject."""

    path = _REPO / "src/lawvm/finland/process_pipeline.py"
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    call_names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name):
                call_names.add(func.id)
            elif isinstance(func, ast.Attribute):
                call_names.add(func.attr)
    assert "reject_selected_family_resolved_op_reconstruction" not in call_names


def test_request_presence_is_neutral_for_selected_family_exclusion() -> None:
    """Caller source-formula request must not change selected exclusion outcomes."""

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping live request neutrality")

    corpus = get_corpus()
    parent_xml = corpus.read_source(_AFFECTED)
    assert parent_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)

    def _run(*, with_request: bool) -> tuple[tuple[str, ...], int, int]:
        consumers: list[FinlandStructuralReplaceConsumerAccount] = []
        compiled: list = []
        formula_rows: list = []
        request = (
            FinlandSourceFormulaOccurrenceRequest.exact_whole_section_replace(
                affecting_work_id=_AFFECTING,
                affected_work_id=_AFFECTED,
                labels=_LABELS,
            )
            if with_request
            else None
        )
        process_muutoslaki(
            ProcessAmendmentRequest(
                amendment_id=_AFFECTING,
                state=ReplayState(ir=copy.deepcopy(context.base_ir)),
                ctx=context,
                replay_mode="legal_pit",
                parent_id=_AFFECTED,
                corpus=corpus,
                source_formula_occurrence_request=request,
            ),
            ProcessAmendmentSinks(
                source_formula_occurrence_results_out=formula_rows,
                structural_replace_consumer_accounts_out=consumers,
                compiled_ops_out=compiled,
            ),
        )
        assert len(consumers) == 1
        covered = tuple(
            sorted(
                "/".join(f"{kind}:{label}" for kind, label in path)
                for path in consumers[0].covered_target_paths
            )
        )
        selected_compiled = sum(
            1
            for row in compiled
            if isinstance(row, dict)
            and row.get("target_unit_kind") == "section"
            and row.get("target_norm") in _LABELS
        )
        return covered, selected_compiled, len(consumers[0].dispositions)

    without_request = _run(with_request=False)
    with_request = _run(with_request=True)
    assert without_request == with_request
    covered, selected_compiled, disposition_count = without_request
    assert covered
    assert selected_compiled == 0
    assert disposition_count == len(_LABELS)


def test_equal_label_omit_control_cannot_select_exclusion() -> None:
    """Label-set omit plumbing is gone; lower_group cannot drop by equal label."""

    lowering_source = (
        _REPO / "src/lawvm/finland/compile_group_lowering.py"
    ).read_text(encoding="utf-8")
    assert "omit_labels" not in lowering_source
    assert "selected_family_resolved_op_omit_labels" not in lowering_source
    assert "_omit_selected_family_resolved_op_mint" not in lowering_source
    amendment_source = (
        _REPO / "src/lawvm/finland/compile_amendment.py"
    ).read_text(encoding="utf-8")
    assert "selected_family_resolved_op_omit_labels" not in amendment_source
    assert "FI_SELECTED_FAMILY_RESOLVEDOP_OMIT_LABELS" not in amendment_source
