"""Typed Japanese appendix/table targets remain scoped and conservative."""

from __future__ import annotations

from lawvm.core.ir import IRNode, IRStatute
from lawvm.core.semantic_types import IRNodeKind
from lawvm.japan.amendment_parser import parse_japanese_amendments
from lawvm.japan.commencement import assess_revision_commencement
from lawvm.japan.house_text import parse_house_manifestation
from lawvm.japan.lowering import lower_japanese_clause
from lawvm.japan.models import JPRevisionRecord
from lawvm.japan.replay import replay_japanese_operation
from lawvm.japan.target_resolution import resolve_japanese_structural_target


def _revision() -> JPRevisionRecord:
    return JPRevisionRecord.from_payload(
        {
            "law_revision_id": "401AC0000000001_20240101_506AC0000000003",
            "law_type": "Act",
            "law_title": "試験法",
            "amendment_law_id": "506AC0000000003",
            "amendment_law_num": "令和六年法律第一号",
            "amendment_law_title": "試験法の一部を改正する法律",
            "amendment_enforcement_date": "2024-01-01",
        },
        endpoint="test",
    )


def _statute(*, supplements: bool = False) -> IRStatute:
    table = IRNode(kind=IRNodeKind.TABLE, label="1", text="別表本文")
    body = IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="本文"), table),
    )
    supplement_nodes = ()
    if supplements:
        supplement_nodes = (
            IRNode(
                kind=IRNodeKind.APPENDIX,
                label="1",
                children=(IRNode(kind=IRNodeKind.TABLE, label="1", text="附表本文"),),
            ),
        )
    return IRStatute(
        statute_id="401AC0000000001",
        title="試験法",
        body=body,
        supplements=supplement_nodes,
    )


def test_numbered_appendix_table_reference_is_typed_and_replayed() -> None:
    manifestation = parse_house_manifestation(
        "<html><body><p>別表第一を削る。</p></body></html>".encode(),
        locator="jp://test/appendix-table.html",
        artifact_id="appendix-table",
    )
    parsed = parse_japanese_amendments(manifestation)
    assert not parsed.residuals
    clause = parsed.value.clauses[0]
    assert clause.target_path[0].level == "appendix_table"
    assert clause.target_path[0].label == "1"

    statute = _statute()
    resolution = resolve_japanese_structural_target(statute, clause)
    assert resolution.value.status == "resolved"
    assert resolution.value.target_address is not None
    assert resolution.value.target_address.path[-1] == ("table", "1")

    lowered = lower_japanese_clause(
        manifestation,
        clause,
        resolution.value,
        assess_revision_commencement(_revision()).value,
        target_statute_id=statute.statute_id,
        amending_statute_id="506AC0000000003",
    )
    assert lowered.value.operation is not None
    replay = replay_japanese_operation(statute, lowered.value.operation)
    assert replay.applied
    assert all(node.kind is not IRNodeKind.TABLE for node in replay.after.body.children)
    assert replay.after.body.children[0].text == "本文"


def test_appendix_parenthetical_scope_is_not_a_second_path_component() -> None:
    manifestation = parse_house_manifestation(
        "<html><body><p>別表第一（第九条関係）を削る。</p></body></html>".encode(),
        locator="jp://test/appendix-caption.html",
        artifact_id="appendix-caption",
    )
    parsed = parse_japanese_amendments(manifestation)
    assert not parsed.residuals
    assert [ref.level for ref in parsed.value.clauses[0].target_path] == [
        "appendix_table"
    ]


def test_numbered_appendix_structured_replace_uses_table_payload_kind() -> None:
    manifestation = parse_house_manifestation(
        (
            "<html><body><p>別表第一を次のように改める。</p>"
            "<p>別表第一　新しい表。</p></body></html>"
        ).encode(),
        locator="jp://test/appendix-table-replace.html",
        artifact_id="appendix-table-replace",
    )
    parsed = parse_japanese_amendments(manifestation)
    assert not parsed.residuals
    clause = parsed.value.clauses[0]
    assert clause.family == "structured_replace"
    statute = _statute()
    resolution = resolve_japanese_structural_target(statute, clause)
    lowered = lower_japanese_clause(
        manifestation,
        clause,
        resolution.value,
        assess_revision_commencement(_revision()).value,
        target_statute_id=statute.statute_id,
        amending_statute_id="506AC0000000003",
    )
    assert lowered.value.operation is not None
    assert lowered.value.operation.payload is not None
    assert lowered.value.operation.payload.kind is IRNodeKind.TABLE
    replay = replay_japanese_operation(statute, lowered.value.operation)
    assert replay.applied
    replacement = next(
        node for node in replay.after.body.children if node.kind is IRNodeKind.TABLE
    )
    assert replacement.text == "別表第一　新しい表。"


def test_supplementary_appendix_table_carries_the_supplements_root() -> None:
    manifestation = parse_house_manifestation(
        "<html><body><p>附則別表第一を削る。</p></body></html>".encode(),
        locator="jp://test/supplement-appendix-table.html",
        artifact_id="supplement-appendix-table",
    )
    clause = parse_japanese_amendments(manifestation).value.clauses[0]
    assert clause.target_path[0].root == "supplements"
    resolution = resolve_japanese_structural_target(_statute(supplements=True), clause)
    assert resolution.value.status == "resolved"
    assert resolution.value.target_address is not None
    assert resolution.value.target_address.root == "supplements"


def test_unnumbered_appendix_reference_remains_a_blocking_parser_residual() -> None:
    manifestation = parse_house_manifestation(
        "<html><body><p>別表を削る。</p></body></html>".encode(),
        locator="jp://test/appendix-unresolved.html",
        artifact_id="appendix-unresolved",
    )
    parsed = parse_japanese_amendments(manifestation)
    assert not parsed.value.clauses
    assert any(
        item.kind == "japan_amendment_target_reference_unresolved"
        and item.blocking
        for item in parsed.residuals
    )


def test_compound_appendix_payload_does_not_choose_the_first_reference() -> None:
    manifestation = parse_house_manifestation(
        (
            "<html><body><p>別表第一を次のように改める。</p>"
            "<p>別表第一及び別表第二　混在した表。</p></body></html>"
        ).encode(),
        locator="jp://test/compound-appendix-payload.html",
        artifact_id="compound-appendix-payload",
    )

    parsed = parse_japanese_amendments(manifestation)

    assert not parsed.value.clauses
    assert len(parsed.residuals) == 1
    residual = next(
        item
        for item in parsed.residuals
        if item.kind == "japan_amendment_payload_compound_unresolved"
    )
    assert residual.blocking
    assert "別表第一を次のように改める" in residual.text


def test_compound_structural_targets_do_not_become_a_nested_path() -> None:
    manifestation = parse_house_manifestation(
        "<html><body><p>第一条及び第二条を削る。</p></body></html>".encode(),
        locator="jp://test/compound-targets.html",
        artifact_id="compound-targets",
    )

    parsed = parse_japanese_amendments(manifestation)

    assert not parsed.value.clauses
    assert len(parsed.residuals) == 1
    residual = next(
        item
        for item in parsed.residuals
        if item.kind == "japan_amendment_target_compound_unresolved"
    )
    assert residual.blocking
    assert "第一条及び第二条を削る" in residual.text


def test_incompatible_action_markers_remain_a_typed_family_residual() -> None:
    manifestation = parse_house_manifestation(
        "<html><body><p>第一条を削るとともに、第二条を次のように改める。</p></body></html>".encode(),
        locator="jp://test/ambiguous-family.html",
        artifact_id="ambiguous-family",
    )

    parsed = parse_japanese_amendments(manifestation)

    assert not parsed.value.clauses
    residual = next(
        item
        for item in parsed.residuals
        if item.kind == "japan_amendment_family_ambiguous"
    )
    assert residual.blocking
    assert "第一条を削る" in residual.text


def test_following_amendment_header_is_not_smuggled_as_structured_payload() -> None:
    manifestation = parse_house_manifestation(
        (
            "<html><body><p>第一条を次のように改める。</p>"
            "<p>第二条を削る。</p></body></html>"
        ).encode(),
        locator="jp://test/following-header-payload.html",
        artifact_id="following-header-payload",
    )

    parsed = parse_japanese_amendments(manifestation)

    assert [clause.family for clause in parsed.value.clauses] == ["repeal"]
    residual = next(
        item
        for item in parsed.residuals
        if item.kind == "japan_amendment_payload_following_header_unresolved"
    )
    assert residual.blocking
    assert "第一条を次のように改める" in residual.text


def test_exact_quote_with_another_action_marker_remains_a_family_residual() -> None:
    manifestation = parse_house_manifestation(
        (
            "<html><body><p>第一条中「旧文言」を「新文言」に改めるとともに、"
            "第二条を削る。</p></body></html>"
        ).encode(),
        locator="jp://test/exact-quote-compound-family.html",
        artifact_id="exact-quote-compound-family",
    )

    parsed = parse_japanese_amendments(manifestation)

    assert not parsed.value.clauses
    assert len(parsed.residuals) == 1
    residual = next(
        item
        for item in parsed.residuals
        if item.kind == "japan_amendment_family_ambiguous"
    )
    assert residual.blocking
    assert "第二条を削る" in residual.text


def test_action_word_inside_exact_quote_does_not_trigger_family_conflict() -> None:
    manifestation = parse_house_manifestation(
        "<html><body><p>第一条中「削る」を「残す」に改める。</p></body></html>".encode(),
        locator="jp://test/exact-quote-action-word.html",
        artifact_id="exact-quote-action-word",
    )

    parsed = parse_japanese_amendments(manifestation)

    assert len(parsed.value.clauses) == 1
    assert parsed.value.clauses[0].family == "exact_quote"
    assert not parsed.residuals
