"""Typed lower/replay family-account regressions for the Japan frontend."""

from __future__ import annotations

from lawvm.core.ir import IRNode, IRStatute
from lawvm.core.semantic_types import IRNodeKind
from lawvm.japan.amendment_parser import parse_japanese_amendments
from lawvm.japan.commencement import assess_revision_commencement
from lawvm.japan.execution_qualification import (
    build_japan_execution_qualification_matrix,
    observe_japan_clause_execution,
)
from lawvm.japan.house_text import parse_house_manifestation
from lawvm.japan.lowering import lower_exact_quote_clause
from lawvm.japan.models import JPRevisionId, JPRevisionRecord
from lawvm.japan.replay import replay_japanese_operation
from lawvm.japan.target_resolution import resolve_japanese_quote_target


def _statute() -> IRStatute:
    sentence = IRNode(kind=IRNodeKind.SENTENCE, label="1", text="旧文言を含む文。")
    content = IRNode(
        kind=IRNodeKind.CONTENT,
        text="旧文言を含む文。",
        children=(sentence,),
    )
    item = IRNode(kind=IRNodeKind.ITEM, label="5", children=(content,))
    paragraph = IRNode(kind=IRNodeKind.SUBSECTION, label="1", children=(item,))
    article = IRNode(kind=IRNodeKind.SECTION, label="5", children=(paragraph,))
    chapter = IRNode(kind=IRNodeKind.CHAPTER, label="1", children=(article,))
    return IRStatute(
        statute_id="401AC0000000001",
        title="試験法",
        body=IRNode(kind=IRNodeKind.BODY, children=(chapter,)),
    )


def _revision() -> JPRevisionRecord:
    return JPRevisionRecord(
        revision_id=JPRevisionId.parse("401AC0000000001_20240101_501AC0000000001"),
        law_type="Act",
        title="試験法",
        updated=None,
        amendment_promulgate_date="2023-12-01",
        amendment_enforcement_date="2024-01-01",
        amendment_enforcement_comment=None,
        amendment_scheduled_enforcement_date=None,
        amendment_law_id="501AC0000000001",
        amendment_law_num="令和五年法律第一号",
        amendment_law_title="改正法",
        amendment_type="3",
        mission="New",
        repeal_status=None,
        repeal_date=None,
        remain_in_force=True,
        current_revision_status=None,
    )


def test_execution_matrix_conserves_unattempted_parser_clauses() -> None:
    raw = (
        "<html><body>"
        "<p>第五条第五号中「旧文言」を「新文言」に改める。</p>"
        "<p>第七条を削る。</p>"
        "</body></html>"
    ).encode()
    manifestation = parse_house_manifestation(
        raw, locator="jp://test/execution-matrix.html", artifact_id="execution-matrix"
    )
    parsed = parse_japanese_amendments(manifestation)
    statute = _statute()
    clause = parsed.value.clauses[0]
    resolution = resolve_japanese_quote_target(statute, clause)
    lowered = lower_exact_quote_clause(
        manifestation,
        clause,
        resolution.value,
        assess_revision_commencement(_revision()).value,
        target_statute_id=statute.statute_id,
        amending_statute_id=_revision().amendment_law_id or "",
    )
    assert lowered.value.operation is not None
    replay = replay_japanese_operation(statute, lowered.value.operation)
    observation = observe_japan_clause_execution(clause, lowered, replay)
    matrix = build_japan_execution_qualification_matrix(parsed.value, (observation,))

    exact_quote = next(row for row in matrix.rows if row.family == "exact_quote")
    repeal = next(row for row in matrix.rows if row.family == "repeal")
    assert exact_quote.attempted_count == 1
    assert exact_quote.unattempted_count == 0
    assert exact_quote.replay_applied_count == 1
    assert exact_quote.status == "partial"  # lowering retains the coordinate residual
    assert repeal.status == "not_attempted"
    assert matrix.attempted_candidates == 1
    assert matrix.unattempted_candidates == 1
    assert matrix.replay_authorized is False
    projection = matrix.as_dict()
    assert projection["schema_version"] == "lawvm.japan.execution_qualification.v1"
    assert projection["replay_authorized"] is False


def test_execution_matrix_rejects_observation_for_unknown_clause() -> None:
    raw = "<html><body><p>第五条第五号中「旧文言」を「新文言」に改める。</p></body></html>".encode()
    manifestation = parse_house_manifestation(
        raw, locator="jp://test/execution-unknown.html", artifact_id="execution-unknown"
    )
    parsed = parse_japanese_amendments(manifestation)
    from lawvm.japan.execution_qualification import JPFamilyExecutionObservation

    observation = JPFamilyExecutionObservation(
        clause_id="jp-clause:not-present",
        family="exact_quote",
        lowering_status="blocked",
        replay_status="not_attempted",
        lowering_residual_kinds=("japan_test_residual",),
    )
    try:
        build_japan_execution_qualification_matrix(parsed.value, (observation,))
    except ValueError as exc:
        assert "unknown parser clause" in str(exc)
    else:
        raise AssertionError("unknown clause observation must remain rejected")
