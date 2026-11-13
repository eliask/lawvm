"""Structural division references remain typed through Japan replay."""

from lawvm.core.ir import IRNode, IRStatute, LegalAddress
from lawvm.core.semantic_types import IRNodeKind
from lawvm.japan.amendment_parser import (
    JAPAN_PAYLOAD_LEADING_REFERENCE_RULE_ID,
    parse_japanese_amendments,
)
from lawvm.japan.amendment_ast import (
    JPInsertedProvisionPayload,
    JPSupplementaryRootCompoundPayload,
)
from lawvm.japan.commencement import assess_revision_commencement
from lawvm.japan.house_text import parse_house_manifestation
from lawvm.japan.lowering import lower_japanese_clause
from lawvm.japan.target_resolution import JPQuoteResolution
from lawvm.japan.models import JPRevisionRecord
from lawvm.japan.replay import (
    _materialize_japanese_operation,
    replay_japanese_operation,
    replay_japanese_operation_group,
)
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


def _statute() -> IRStatute:
    section = IRNode(kind=IRNodeKind.SECTION, label="1", text="本文")
    division = IRNode(
        kind=IRNodeKind.DIVISION,
        label="1",
        children=(section,),
    )
    chapter = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="1",
        children=(division,),
    )
    return IRStatute(
        statute_id="401AC0000000001",
        title="試験法",
        body=IRNode(kind=IRNodeKind.BODY, children=(chapter,)),
    )


def test_division_reference_is_not_collapsed_to_an_article() -> None:
    manifestation = parse_house_manifestation(
        "<html><body><p>第一節を削る。</p></body></html>".encode(),
        locator="jp://test/division.html",
        artifact_id="division",
    )
    parsed = parse_japanese_amendments(manifestation)
    clause = parsed.value.clauses[0]

    assert not parsed.residuals
    assert clause.target_path[0].level == "division"

    statute = _statute()
    resolution = resolve_japanese_structural_target(statute, clause)
    assert resolution.value.status == "resolved"
    assert resolution.value.target_address is not None
    assert resolution.value.target_address.path[-1] == ("division", "1")

    lowered = lower_japanese_clause(
        manifestation,
        clause,
        resolution.value,
        assess_revision_commencement(_revision()).value,
        target_statute_id=statute.statute_id,
        amending_statute_id="506AC0000000003",
    )
    assert lowered.value.operation is not None
    replay = replay_japanese_operation(statute, lowered.value.operation, authorize=True)
    assert replay.applied
    assert replay.after.body.children[0].children == ()


def test_subdivision_and_item_reference_levels_remain_distinct() -> None:
    manifestation = parse_house_manifestation(
        (
            "<html><body><p>第一款を削る。</p>"
            "<p>第一目を削る。</p></body></html>"
        ).encode(),
        locator="jp://test/subdivision.html",
        artifact_id="subdivision",
    )
    parsed = parse_japanese_amendments(manifestation)
    assert [clause.target_path[0].level for clause in parsed.value.clauses] == [
        "subdivision",
        "subdivision_item",
    ]


def test_structural_family_arity_failures_remain_named_residuals() -> None:
    cases = (
        (
            "第一条を移す。",
            "japan_amendment_move_destination_reference_unresolved",
        ),
        (
            "第一条とする。",
            "japan_amendment_renumber_arity_unresolved",
        ),
        (
            "第一条から第三条までとする。",
            "japan_amendment_range_bounds_unresolved",
        ),
    )
    for index, (text, kind) in enumerate(cases):
        manifestation = parse_house_manifestation(
            f"<html><body><p>{text}</p></body></html>".encode(),
            locator=f"jp://test/structural-arity-{index}.html",
            artifact_id=f"structural-arity-{index}",
        )
        parsed = parse_japanese_amendments(manifestation)
        assert not parsed.value.clauses
        residual = next(item for item in parsed.residuals if item.kind == kind)
        assert residual.blocking


def test_ordinary_to_suru_prose_is_not_a_structural_candidate() -> None:
    manifestation = parse_house_manifestation(
        (
            "<html><body><p>一　現に子会社としている第一項第十一号に掲げる会社を"
            "外国特定金融関連業務会社としようとする場合</p>"
            "<p>第一項の規定にかかわらず、十年を経過する日までの間、"
            "会社を子会社とすることができる。</p></body></html>"
        ).encode(),
        locator="jp://test/ordinary-to-suru-prose.html",
        artifact_id="ordinary-to-suru-prose",
    )

    parsed = parse_japanese_amendments(manifestation)

    assert not parsed.value.clauses
    assert not parsed.residuals


def test_structural_target_work_crossing_units_remains_named_residual() -> None:
    manifestation = parse_house_manifestation(
        (
            "<html><body><p>（明治三十八年法律</p>"
            "<p>第五十二号の一部改正）</p>"
            "<p>第五条を削る。</p></body></html>"
        ).encode(),
        locator="jp://test/structural-work-crossing.html",
        artifact_id="structural-work-crossing",
    )

    parsed = parse_japanese_amendments(manifestation)

    assert not parsed.value.clauses
    residual = next(
        item
        for item in parsed.residuals
        if item.kind == "japan_amendment_target_work_span_unresolved"
    )
    assert residual.blocking
    assert "第五条を削る" in residual.text


def test_compound_target_work_binds_nearest_typed_amendment_block() -> None:
    manifestation = parse_house_manifestation(
        (
            "<html><body>"
            "<p>第六条　協同組合による金融事業に関する法律（昭和二十四年法律第百八十三号）"
            "の一部を次のように改正する。</p>"
            "<p>附則を附則第一項とし、同項に見出しとして「（施行期日）」を付し、"
            "附則に次の一項を加える。</p>"
            "<p>（信用協同組合による特例）</p>"
            "<p>２　この法律は、公布の日から施行する。</p>"
            "</body></html>"
        ).encode(),
        locator="jp://test/compound-target-work-block.html",
        artifact_id="compound-target-work-block",
    )

    parsed = parse_japanese_amendments(manifestation)

    assert not parsed.residuals
    clause = next(
        item
        for item in parsed.value.clauses
        if item.family == "supplementary_root_compound"
    )
    assert clause.target_work is not None
    assert clause.target_work.law_number == "昭和二十四年法律第百八十三号"
    assert clause.target_work.rule_id == "japan.amendment.target_work.source_block.v1"
    assert clause.target_work.span.unit_id != clause.source_unit_id


def test_target_work_block_binds_parenthesized_taisho_instrument() -> None:
    manifestation = parse_house_manifestation(
        (
            "<html><body>"
            "<p>第一条　爆発物取締罰則（明治十七年太政官布告第三十二号）"
            "の一部を次のように改正する。</p>"
            "<p>第一条中「旧文言」を「新文言」に改める。</p>"
            "</body></html>"
        ).encode(),
        locator="jp://test/parenthesized-taisho-block.html",
        artifact_id="parenthesized-taisho-block",
    )

    parsed = parse_japanese_amendments(manifestation)

    clause = next(item for item in parsed.value.clauses if item.family == "exact_quote")
    assert clause.target_work is not None
    assert clause.target_work.law_number == "明治十七年太政官布告第三十二号"
    assert clause.target_work.rule_id == "japan.amendment.target_work.source_block.v1"


def test_nearby_plain_law_citation_does_not_bind_as_target_work() -> None:
    manifestation = parse_house_manifestation(
        (
            "<html><body>"
            "<p>昭和二十四年法律第百八十三号に関する参考説明。</p>"
            "<p>附則を附則第一項とし、同項に見出しとして「（施行期日）」を付し、"
            "附則に次の一項を加える。</p>"
            "<p>（信用協同組合による特例）</p>"
            "<p>２　この法律は、公布の日から施行する。</p>"
            "</body></html>"
        ).encode(),
        locator="jp://test/compound-target-work-citation.html",
        artifact_id="compound-target-work-citation",
    )

    parsed = parse_japanese_amendments(manifestation)

    assert not parsed.residuals
    clause = next(
        item
        for item in parsed.value.clauses
        if item.family == "supplementary_root_compound"
    )
    assert clause.target_work is None


def test_single_payload_marker_owns_nested_article_suffix_and_citations() -> None:
    manifestation = parse_house_manifestation(
        (
            "<html><body>"
            "<p>第十一条の六十六の次に次の一条を加える。</p>"
            "<p>第十一条の六十六の二　本文（第六十三条の九関係）。</p>"
            "</body></html>"
        ).encode(),
        locator="jp://test/nested-payload-marker.html",
        artifact_id="nested-payload-marker",
    )

    parsed = parse_japanese_amendments(manifestation)

    assert not parsed.residuals
    clause = parsed.value.clauses[0]
    assert isinstance(clause.payload, JPInsertedProvisionPayload)
    assert clause.payload.label == "11_66_2"
    assert clause.payload_rule_id == JAPAN_PAYLOAD_LEADING_REFERENCE_RULE_ID
    assert "第六十三条の九" in clause.payload.text


def test_bare_compound_payload_marker_is_one_typed_item() -> None:
    manifestation = parse_house_manifestation(
        (
            "<html><body>"
            "<p>第百九十四条の七第二項第二号の二の次に次の一号を加える。</p>"
            "<p>二の三　本文。</p>"
            "</body></html>"
        ).encode(),
        locator="jp://test/compound-bare-payload-marker.html",
        artifact_id="compound-bare-payload-marker",
    )

    parsed = parse_japanese_amendments(manifestation)

    assert not parsed.residuals
    clause = parsed.value.clauses[0]
    assert isinstance(clause.payload, JPInsertedProvisionPayload)
    assert clause.payload.label == "2_3"


def test_multi_provision_insert_quantity_remains_compound_residual() -> None:
    manifestation = parse_house_manifestation(
        (
            "<html><body>"
            "<p>第十六条の二に次の四項を加える。</p>"
            "<p>十三　第一項の規定により必要な事項。</p>"
            "</body></html>"
        ).encode(),
        locator="jp://test/multi-payload-quantity.html",
        artifact_id="multi-payload-quantity",
    )

    parsed = parse_japanese_amendments(manifestation)

    assert not parsed.value.clauses
    residual = next(
        item
        for item in parsed.residuals
        if item.kind == "japan_amendment_payload_compound_unresolved"
    )
    assert residual.blocking


def test_multi_provision_insert_without_next_marker_remains_compound_residual() -> None:
    manifestation = parse_house_manifestation(
        (
            "<html><body>"
            "<p>第十六条の二に四項を加える。</p>"
            "<p>十三　第一項の規定により必要な事項。</p>"
            "</body></html>"
        ).encode(),
        locator="jp://test/multi-payload-quantity-without-next.html",
        artifact_id="multi-payload-quantity-without-next",
    )

    parsed = parse_japanese_amendments(manifestation)

    assert not parsed.value.clauses
    assert any(
        item.kind == "japan_amendment_payload_compound_unresolved"
        and item.blocking
        for item in parsed.residuals
    )


def test_supplementary_root_compound_keeps_all_three_effect_spans() -> None:
    manifestation = parse_house_manifestation(
        (
            "<html><body>"
            "<p>附則を附則第一項とし、同項に見出しとして「（施行期日）」を付し、"
            "附則に次の一項を加える。</p>"
            "<p>（信用協同組合による特例）</p>"
            "<p>２　この法律は、公布の日から施行する。</p>"
            "</body></html>"
        ).encode(),
        locator="jp://test/supplementary-root-compound.html",
        artifact_id="supplementary-root-compound",
    )

    parsed = parse_japanese_amendments(manifestation)

    assert not parsed.residuals
    clause = parsed.value.clauses[0]
    assert clause.family == "supplementary_root_compound"
    assert clause.action == "supplementary_root_compound"
    assert isinstance(clause.payload, JPSupplementaryRootCompoundPayload)
    payload = clause.payload
    assert payload.root_reference.root == "supplements"
    assert payload.root_reference.label == "1"
    assert payload.inline_heading_text == "（施行期日）"
    assert payload.inserted_heading_text == "（信用協同組合による特例）"
    assert payload.inserted_payload.label == "2"
    assert payload.inserted_payload.kind == "subsection"
    assert "公布の日から施行する" in payload.inserted_payload.text
    assert payload.inline_heading_span.unit_id == clause.source_unit_id
    assert payload.inserted_heading_span.unit_id != clause.source_unit_id
    assert payload.inserted_payload.span.unit_id != clause.source_unit_id


def test_supplementary_root_compound_missing_numbered_payload_stays_residual() -> None:
    manifestation = parse_house_manifestation(
        (
            "<html><body>"
            "<p>附則を附則第一項とし、同項に見出しとして「（施行期日）」を付し、"
            "附則に次の一項を加える。</p>"
            "<p>（信用協同組合による特例）</p>"
            "</body></html>"
        ).encode(),
        locator="jp://test/supplementary-root-compound-missing.html",
        artifact_id="supplementary-root-compound-missing",
    )

    parsed = parse_japanese_amendments(manifestation)

    assert not parsed.value.clauses
    residual = next(
        item
        for item in parsed.residuals
        if item.kind == "japan_amendment_supplementary_root_payload_unresolved"
    )
    assert residual.blocking


def test_plain_supplementary_insert_does_not_gain_compound_root_authority() -> None:
    manifestation = parse_house_manifestation(
        (
            "<html><body>"
            "<p>附則に次の一項を加える。</p>"
            "<p>（施行期日）</p>"
            "<p>２　この法律は、公布の日から施行する。</p>"
            "</body></html>"
        ).encode(),
        locator="jp://test/supplementary-root-compound-negative.html",
        artifact_id="supplementary-root-compound-negative",
    )

    parsed = parse_japanese_amendments(manifestation)

    assert not parsed.value.clauses
    assert all(
        item.kind != "japan_amendment_supplementary_root_compound_unresolved"
        for item in parsed.residuals
    )


def test_supplementary_root_compound_lowering_stays_blocked_at_one_op_waist() -> None:
    manifestation = parse_house_manifestation(
        (
            "<html><body>"
            "<p>附則を附則第一項とし、同項に見出しとして「（施行期日）」を付し、"
            "附則に次の一項を加える。</p>"
            "<p>（信用協同組合による特例）</p>"
            "<p>２　この法律は、公布の日から施行する。</p>"
            "</body></html>"
        ).encode(),
        locator="jp://test/supplementary-root-compound-lowering.html",
        artifact_id="supplementary-root-compound-lowering",
    )
    parsed = parse_japanese_amendments(manifestation)
    clause = parsed.value.clauses[0]
    resolution = JPQuoteResolution(
        clause_id=clause.clause_id,
        status="resolved",
        target_address=LegalAddress(
            path=(("subsection", "1"),),
            root="supplements",
        ),
        text_path=(("subsection", "1"),),
        old_text="",
        occurrence_count=0,
        candidates=(),
    )
    lowered = lower_japanese_clause(
        manifestation,
        clause,
        resolution,
        assess_revision_commencement(_revision()).value,
        target_statute_id="401AC0000000001",
        amending_statute_id="506AC0000000003",
    )

    assert lowered.value.operation is None
    assert any(
        item.kind == "japan_lowering_supplementary_root_compound_group_unresolved"
        and item.blocking
        for item in lowered.residuals
    )


def test_supplementary_root_compound_resolves_current_root_without_landing() -> None:
    manifestation = parse_house_manifestation(
        (
            "<html><body>"
            "<p>附則を附則第一項とし、同項に見出しとして「（施行期日）」を付し、"
            "附則に次の一項を加える。</p>"
            "<p>（信用協同組合による特例）</p>"
            "<p>２　この法律は、公布の日から施行する。</p>"
            "</body></html>"
        ).encode(),
        locator="jp://test/supplementary-root-compound-replay.html",
        artifact_id="supplementary-root-compound-replay",
    )
    clause = parse_japanese_amendments(manifestation).value.clauses[0]
    paragraph = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="1",
        children=(IRNode(kind=IRNodeKind.NUM, text=""),),
    )
    current = IRNode(
        kind=IRNodeKind.APPENDIX,
        children=(paragraph,),
        attrs={"jp_source_attributes": ()},
    )
    historical = IRNode(
        kind=IRNodeKind.APPENDIX,
        children=(IRNode(kind=IRNodeKind.SUBSECTION, label="1"),),
        attrs={"jp_source_attributes": (("AmendLawNum", "昭和四二年法律第一号"),)},
    )
    statute = IRStatute(
        statute_id="401AC0000000001",
        title="試験法",
        body=IRNode(kind=IRNodeKind.BODY),
        supplements=(current, historical),
    )
    resolution = resolve_japanese_structural_target(statute, clause)
    assert resolution.value.status == "resolved"
    assert not resolution.residuals
    assert resolution.value.compound_target is not None
    lowered = lower_japanese_clause(
        manifestation,
        clause,
        resolution.value,
        assess_revision_commencement(_revision()).value,
        target_statute_id=statute.statute_id,
        amending_statute_id="506AC0000000003",
    )
    assert [item.kind for item in lowered.residuals] == [
        "japan_lowering_temporal_not_admitted"
    ]
    assert lowered.value.operation is None
    group = lowered.value.operation_group
    assert group is not None
    candidate = statute
    for member in sorted(
        group.members,
        key=lambda item: item.ordinal if item.ordinal is not None else -1,
    ):
        step = _materialize_japanese_operation(candidate, member.operation)
        assert step.applied
        candidate = step.new_state
    updated = candidate.supplements[0]
    assert updated.children[0].children[0].text == "１"
    assert updated.children[0].children[0].kind is IRNodeKind.NUM
    assert updated.children[0].children[1].kind is IRNodeKind.HEADING
    assert updated.children[0].children[1].text == "（施行期日）"
    assert updated.children[1].label == "2"
    assert updated.children[1].text.startswith("２　")
    assert candidate.supplements[1] is historical
    replay = replay_japanese_operation_group(statute, group)
    assert not replay.committed
    assert replay.after is statute
    assert any(
        item.kind == "japan_replay_operation_group_member_not_landed"
        for item in replay.residuals
    )
