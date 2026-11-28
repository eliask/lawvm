"""Synthetic and archived-witness tests for the Japan exact-quote vertical."""

from dataclasses import replace
from datetime import date
import json
from pathlib import Path
import time
from typing import Literal, cast
from argparse import Namespace

import pytest

from lawvm.core.insert_order import InsertOrder
from lawvm.core.ir import (
    IRNode,
    IRStatute,
    LegalAddress,
    LegalOperation,
    TextPatchSpec,
    TextSelector,
)
from lawvm.core.apply_seam import ApplySeamRecoveryRaised
from lawvm.core.semantic_types import IRNodeKind, StructuralAction, TextPatchKindEnum
from lawvm.core.stage_result import Residual
from lawvm.japan.amendment_ast import (
    JPAmendingProvisionReference,
    JPInsertedProvisionPayload,
    parse_exact_quote_replacements,
)
from lawvm.japan.amendment_parser import (
    build_japanese_parser_lifecycle_report,
    build_japanese_parser_parity_report,
    parse_japanese_amendments,
)
from lawvm.japan.commencement import (
    JAPAN_COMMENCEMENT_ARTICLE_RANGE_RULE_ID,
    JAPAN_COMMENCEMENT_MULTI_ARTICLE_SCOPE_RULE_ID,
    JAPAN_HOUSE_COMMENCEMENT_WITNESS_RULE_ID,
    JPAppointingInstrumentWitness,
    JPCommencementBranchWitness,
    JPDependentCommencementWitness,
    assess_revision_commencement,
    parse_house_commencement,
    admit_appointed_commencement,
    admit_commencement_branch,
    admit_house_commencement_branch,
    admit_dependent_commencement,
    admit_external_evidence_appointed_branch,
    promote_japan_external_source_evidence_to_appointed_witness,
)
from lawvm.japan import cli as japan_cli
from lawvm.japan.checkpoint import compare_japanese_checkpoint
from lawvm.japan.dossier import build_quote_dossier
from lawvm.japan.house_text import parse_house_manifestation
from lawvm.japan.lowering import lower_exact_quote_clause, lower_japanese_clause
from lawvm.japan.models import JPRevisionId, JPRevisionRecord
from lawvm.japan.replay import (
    JPReplayAdmission,
    _materialize_japanese_operation,
    replay_japanese_operation,
)
from lawvm.japan.supplementary import parse_house_supplementary_effects
from lawvm.japan.source_bundle import JPSourceSearchAttempt, JPSourceSearchLedger
from lawvm.japan.external_sources import (
    read_japan_external_source_evidence_record,
    read_japan_external_source_page_set,
)
from lawvm.japan.sources import open_japan_farchive, resolve_japan_farchive_path
from lawvm.japan.temporal_scope import (
    JPTemporalScopeDecision,
    assess_japan_temporal_scope,
)
from lawvm.japan.temporal_crosswalk import admit_japan_act70_dependency
from lawvm.japan.target_resolution import (
    resolve_japanese_quote_target,
    resolve_japanese_structural_target,
)


_JAPAN_ARCHIVE = resolve_japan_farchive_path()[0]

def _synthetic_statute(sentence_text: str = "旧文言を含む文。") -> IRStatute:
    sentence = IRNode(
        kind=IRNodeKind.SENTENCE,
        label="1",
        text=sentence_text,
    )
    content = IRNode(
        kind=IRNodeKind.CONTENT,
        text=sentence_text,
        children=(sentence,),
    )
    item = IRNode(
        kind=IRNodeKind.ITEM,
        label="5",
        children=(content,),
    )
    paragraph = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="1",
        children=(item,),
    )
    article = IRNode(
        kind=IRNodeKind.SECTION,
        label="5",
        children=(paragraph,),
    )
    chapter = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="1",
        children=(article,),
    )
    return IRStatute(
        statute_id="401AC0000000001",
        title="試験法",
        body=IRNode(kind=IRNodeKind.BODY, children=(chapter,)),
    )


def _synthetic_nested_quote_statute() -> IRStatute:
    paragraphs = []
    for label, sentence_text in (
        ("1", "第一旧文言を含む文。"),
        ("2", "第二旧文言を含む文。"),
    ):
        sentence = IRNode(
            kind=IRNodeKind.SENTENCE,
            label="1",
            text=sentence_text,
        )
        content = IRNode(
            kind=IRNodeKind.CONTENT,
            text=sentence_text,
            children=(sentence,),
        )
        paragraphs.append(
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label=label,
                children=(content,),
            )
        )
    article = IRNode(
        kind=IRNodeKind.SECTION,
        label="5",
        children=tuple(paragraphs),
    )
    chapter = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="1",
        children=(article,),
    )
    return IRStatute(
        statute_id="401AC0000000001",
        title="入れ子引用試験法",
        body=IRNode(kind=IRNodeKind.BODY, children=(chapter,)),
    )


def _synthetic_table_of_contents_statute(
    entry_text: str = "（第三条―第五条）旧文言",
) -> IRStatute:
    entry = IRNode(
        kind=IRNodeKind.HCONTAINER,
        text=entry_text,
    )
    toc = IRNode(
        kind=IRNodeKind.HCONTAINER,
        children=(
            IRNode(kind=IRNodeKind.HEADING, text="目次"),
            entry,
        ),
    )
    return IRStatute(
        statute_id="401AC0000000002",
        title="目次試験法",
        body=IRNode(kind=IRNodeKind.BODY, children=(toc,)),
    )


def _synthetic_duplicate_section_backtracking_statute() -> IRStatute:
    """Duplicate section labels where only the later branch owns the target."""

    ordinary_section = IRNode(
        kind=IRNodeKind.SECTION,
        label="2",
        children=(IRNode(kind=IRNodeKind.SUBSECTION, label="1"),),
    )
    target_content = IRNode(
        kind=IRNodeKind.CONTENT,
        text="旧文言",
        children=(IRNode(kind=IRNodeKind.SENTENCE, label="1", text="旧文言"),),
    )
    target_section = IRNode(
        kind=IRNodeKind.SECTION,
        label="6_3",
        children=(
            IRNode(kind=IRNodeKind.SUBSECTION, label="3", children=(target_content,)),
        ),
    )
    section_container = IRNode(
        kind=IRNodeKind.SECTION,
        label="2",
        children=(target_section,),
    )
    chapter = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="1",
        children=(ordinary_section, section_container),
    )
    return IRStatute(
        statute_id="401AC0000000001",
        title="重複条番号試験法",
        body=IRNode(kind=IRNodeKind.BODY, children=(chapter,)),
    )


def _synthetic_conjunction_statute() -> IRStatute:
    articles = []
    for label in ("5", "6"):
        sentence = IRNode(
            kind=IRNodeKind.SENTENCE,
            label="1",
            text="共通旧文言を含む文。",
        )
        content = IRNode(
            kind=IRNodeKind.CONTENT,
            text="共通旧文言を含む文。",
            children=(sentence,),
        )
        articles.append(
            IRNode(
                kind=IRNodeKind.SECTION,
                label=label,
                children=(
                    IRNode(
                        kind=IRNodeKind.SUBSECTION,
                        label="1",
                        children=(content,),
                    ),
                ),
            )
        )
    return IRStatute(
        statute_id="401AC0000000001",
        title="結合引用試験法",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.CHAPTER, label="1", children=tuple(articles)),),
        ),
    )


def _synthetic_appendix_conjunction_statute() -> IRStatute:
    tables = tuple(
        IRNode(
            kind=IRNodeKind.TABLE,
            label=label,
            text="別表本文中の共通旧文言。",
            children=(
                IRNode(
                    kind=IRNodeKind.SENTENCE,
                    label="1",
                    text="別表本文中の共通旧文言。",
                ),
            ),
        )
        for label in ("2", "4")
    )
    return IRStatute(
        statute_id="401AC0000000001",
        title="別表結合引用試験法",
        body=IRNode(kind=IRNodeKind.BODY, children=tables),
    )


def _synthetic_revision() -> JPRevisionRecord:
    revision_id = JPRevisionId.parse(
        "401AC0000000001_20240101_501AC0000000001"
    )
    return JPRevisionRecord(
        revision_id=revision_id,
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


def _synthetic_range_statute() -> IRStatute:
    articles = []
    for label in ("3", "4", "5"):
        sentence = IRNode(
            kind=IRNodeKind.SENTENCE,
            label="1",
            text="旧文言を含む文。",
        )
        content = IRNode(
            kind=IRNodeKind.CONTENT,
            text="旧文言を含む文。",
            children=(sentence,),
        )
        paragraph = IRNode(
            kind=IRNodeKind.SUBSECTION,
            label="1",
            children=(content,),
        )
        articles.append(
            IRNode(
                kind=IRNodeKind.SECTION,
                label=label,
                children=(paragraph,),
            )
        )
    return IRStatute(
        statute_id="401AC0000000001",
        title="範囲試験法",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="1",
                    children=tuple(articles),
                ),
            ),
        ),
    )


def test_exact_quote_parser_preserves_sibling_pairs_in_one_sentence() -> None:
    manifestation = parse_house_manifestation(
        (
            "<html><body><p>第二条中「旧A」を「新A」に、「旧B」を「新B」に"
            "改める。</p></body></html>"
        ).encode(),
        locator="jp://test/multi-quote.html",
        artifact_id="multi-quote",
    )

    parsed = parse_japanese_amendments(manifestation)
    assert [item.old_text.text for item in parsed.value.clauses] == ["旧A", "旧B"]
    assert [item.new_text.text for item in parsed.value.clauses] == ["新A", "新B"]
    assert parsed.value.clauses[0].source_span == parsed.value.clauses[1].source_span
    assert parsed.value.clauses[0].clause_id != parsed.value.clauses[1].clause_id


def test_exact_quote_local_context_does_not_inherit_a_prior_sentence_target() -> None:
    manifestation = parse_house_manifestation(
        (
            "<html><body><p>"
            "第六条中「旧X」を「新X」に改める。"
            "第七条第一項中第四号を削り、第五号を第四号とし、"
            "同条第二項中「旧A」を「新A」に改める。"
            "</p></body></html>"
        ).encode(),
        locator="jp://test/local-context.html",
        artifact_id="local-context",
    )

    parsed = parse_japanese_amendments(manifestation)
    assert [item.old_text.text for item in parsed.value.clauses] == ["旧X", "旧A"]
    assert [
        [(reference.level, reference.label) for reference in item.target_path]
        for item in parsed.value.clauses
    ] == [
        [("article", "6")],
        [("article", "7"), ("paragraph", "2")],
    ]
    assert parsed.residuals == ()


def test_exact_quote_pair_does_not_cross_sentence_boundary() -> None:
    manifestation = parse_house_manifestation(
        (
            "<html><body><p>"
            "第二条中「削除対象」を削る。"
            "第三条中「旧B」を「新B」に改める。"
            "</p></body></html>"
        ).encode(),
        locator="jp://test/quote-pair-boundary.html",
        artifact_id="quote-pair-boundary",
    )

    parsed = parse_japanese_amendments(manifestation)
    quote_pairs = [
        (item.old_text.text, item.new_text.text)
        for item in parsed.value.clauses
        if item.family == "exact_quote"
    ]
    assert quote_pairs == [("旧B", "新B")]
    assert parsed.residuals == ()


def test_nested_quote_path_is_not_misclassified_by_prior_punctuation() -> None:
    manifestation = parse_house_manifestation(
        (
            "<html><body><p>"
            "第五条第一項中「第一旧文言」を「第一新文言」に改め、"
            "同条第二項中「第二旧文言」を「第二新文言」に改める。"
            "</p></body></html>"
        ).encode(),
        locator="jp://test/nested-target.html",
        artifact_id="nested-target",
    )

    parsed = parse_japanese_amendments(manifestation)
    assert len(parsed.value.clauses) == 2
    clause = parsed.value.clauses[1]
    assert [
        (reference.level, reference.label) for reference in clause.target_path
    ] == [("article", "5"), ("paragraph", "2")]
    resolution = resolve_japanese_quote_target(
        _synthetic_nested_quote_statute(), clause
    )
    assert resolution.value.status == "resolved"
    assert resolution.value.scope_rule_id == "japan.quote_target.direct.v1"
    assert not any(
        item.kind == "japan_quote_target_conjunction_shape_unresolved"
        for item in resolution.residuals
    )


def test_same_paragraph_item_continuation_drops_prior_item_from_typed_path() -> None:
    """``同項`` inherits the paragraph, not the preceding item sibling."""

    manifestation = parse_house_manifestation(
        (
            "<html><body><p>"
            "第五条第一項第一号中「旧A」を「新A」に改め、"
            "同項第二号中「旧B」を「新B」に改める。"
            "</p></body></html>"
        ).encode(),
        locator="jp://test/same-paragraph-item-continuation.html",
        artifact_id="same-paragraph-item-continuation",
    )

    parsed = parse_japanese_amendments(manifestation)
    assert [
        [(reference.level, reference.label) for reference in clause.target_path]
        for clause in parsed.value.clauses
    ] == [
        [("article", "5"), ("paragraph", "1"), ("item", "1")],
        [("article", "5"), ("paragraph", "1"), ("item", "2")],
    ]
    assert parsed.residuals == ()


def test_replay_backtracks_duplicate_label_path_without_hijacking_sibling() -> None:
    """The backtracked candidate edits one duplicate and does not land.

    The stamp is present. The boundary account still sees the chapter as
    outside the declared target, so phase-local block returns the input.
    """

    statute = _synthetic_duplicate_section_backtracking_statute()
    operation = LegalOperation(
        op_id="jp-test:duplicate-section-backtrack",
        sequence=0,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(
            path=(
                ("chapter", "1"),
                ("section", "2"),
                ("section", "6_3"),
                ("subsection", "3"),
                ("content", ""),
            )
        ),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="旧文言", occurrence=1),
            replacement="新文言",
        ),
    )

    candidate = _materialize_japanese_operation(statute, operation)
    assert candidate.applied
    first, second = candidate.new_state.body.children[0].children
    assert first.children[0].text == ""
    assert second.children[0].children[0].children[0].text == "新文言"

    replay = replay_japanese_operation(statute, operation, authorize=True)

    assert not replay.applied
    assert replay.after is statute
    assert replay.invariant_account is not None
    assert replay.invariant_account.authorization_assessment_status == (
        "positive_assessment"
    )
    assert replay.invariant_account.mutation_boundary_status == "violated"
    assert "phase_local_admission_required" in (
        replay.invariant_account.invariant_rejection_codes
    )


def test_conjunction_can_join_nested_and_sibling_typed_paths() -> None:
    manifestation = parse_house_manifestation(
        (
            "<html><body><p>"
            "第五条第一項及び第六条中「共通旧文言」を「共通新文言」に改める。"
            "</p></body></html>"
        ).encode(),
        locator="jp://test/nested-conjunction.html",
        artifact_id="nested-conjunction",
    )

    clause = parse_japanese_amendments(manifestation).value.clauses[0]
    assert [
        (reference.level, reference.label) for reference in clause.target_path
    ] == [
        ("article", "5"),
        ("paragraph", "1"),
        ("article", "6"),
    ]
    resolution = resolve_japanese_quote_target(
        _synthetic_conjunction_statute(), clause
    )
    assert resolution.value.status == "resolved_group"
    assert resolution.value.scope_rule_id == "japan.quote_target.conjunction_expansion.v1"
    assert len(
        [candidate for candidate in resolution.value.candidates if candidate.text_path]
    ) == 2


def test_appendix_conjunction_resolves_same_level_typed_tables() -> None:
    manifestation = parse_house_manifestation(
        (
            "<html><body><p>別表第二及び別表第四中「共通旧文言」を"
            "「共通新文言」に改める。</p></body></html>"
        ).encode(),
        locator="jp://test/appendix-conjunction.html",
        artifact_id="appendix-conjunction",
    )

    clause = parse_japanese_amendments(manifestation).value.clauses[0]
    assert [
        (reference.level, reference.label) for reference in clause.target_path
    ] == [("appendix_table", "2"), ("appendix_table", "4")]
    resolution = resolve_japanese_quote_target(
        _synthetic_appendix_conjunction_statute(), clause
    )

    assert resolution.value.status == "resolved_group"
    assert resolution.value.scope_rule_id == "japan.quote_target.conjunction_expansion.v1"
    assert resolution.value.occurrence_count == 2
    assert len(
        [candidate for candidate in resolution.value.candidates if candidate.text_path]
    ) == 2
    assert not any(
        item.kind == "japan_quote_target_conjunction_shape_unresolved"
        for item in resolution.residuals
    )


def test_mixed_article_appendix_conjunction_stays_unresolved() -> None:
    manifestation = parse_house_manifestation(
        (
            "<html><body><p>第五条及び別表第二中「共通旧文言」を"
            "「共通新文言」に改める。</p></body></html>"
        ).encode(),
        locator="jp://test/mixed-article-appendix-conjunction.html",
        artifact_id="mixed-article-appendix-conjunction",
    )
    clause = parse_japanese_amendments(manifestation).value.clauses[0]
    mixed = replace(
        _synthetic_appendix_conjunction_statute(),
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="5",
                    text="共通旧文言",
                ),
                *_synthetic_appendix_conjunction_statute().body.children,
            ),
        ),
    )
    resolution = resolve_japanese_quote_target(mixed, clause)

    # Mixed structural levels remain a typed residual; adding a terminal
    # appendix rank must not silently turn them into an independently scoped
    # target set.
    assert resolution.value.status != "resolved_group"
    assert any(
        item.kind
        in {
            "japan_quote_target_precondition_missing",
            "japan_quote_target_conjunction_shape_unresolved",
        }
        for item in resolution.residuals
    )


def test_exact_quote_range_resolution_lowers_to_atomic_target_group() -> None:
    manifestation = parse_house_manifestation(
        (
            "<html><body><p>第三条から第五条までの規定中「旧文言」を"
            "「新文言」に改める。</p></body></html>"
        ).encode(),
        locator="jp://test/range-quote.html",
        artifact_id="range-quote",
    )
    clause = parse_japanese_amendments(manifestation).value.clauses[0]
    resolution = resolve_japanese_quote_target(_synthetic_range_statute(), clause)

    assert resolution.value.status == "resolved_group"
    assert resolution.value.scope_rule_id == "japan.quote_target.range_expansion.v1"
    assert len(
        [candidate for candidate in resolution.value.candidates if candidate.text_path]
    ) == 3

    lowered = lower_exact_quote_clause(
        manifestation,
        clause,
        resolution.value,
        assess_revision_commencement(_synthetic_revision()).value,
        target_statute_id="401AC0000000001",
        amending_statute_id="501AC0000000001",
    )
    assert lowered.value.operation_group is not None
    assert len(lowered.value.operation_group.members) == 3


def test_exact_quote_dash_range_resolution_uses_typed_connector() -> None:
    manifestation = parse_house_manifestation(
        (
            "<html><body><p>第三条－第五条中「旧文言」を"
            "「新文言」に改める。</p></body></html>"
        ).encode(),
        locator="jp://test/dash-range-quote.html",
        artifact_id="dash-range-quote",
    )
    clause = parse_japanese_amendments(manifestation).value.clauses[0]
    resolution = resolve_japanese_quote_target(_synthetic_range_statute(), clause)

    assert resolution.value.status == "resolved_group"
    assert resolution.value.scope_rule_id == "japan.quote_target.range_expansion.v1"
    assert len(
        [candidate for candidate in resolution.value.candidates if candidate.text_path]
    ) == 3
    assert not any(
        item.kind == "japan_quote_target_range_shape_unresolved"
        for item in resolution.residuals
    )


def test_table_of_contents_quote_resolves_typed_contents_container() -> None:
    manifestation = parse_house_manifestation(
        (
            "<html><body><p>目次中「（第三条－第五条）旧文言」を"
            "「（第三条－第五条）新文言」に改める。</p></body></html>"
        ).encode(),
        locator="jp://test/table-of-contents-quote.html",
        artifact_id="table-of-contents-quote",
    )
    clause = parse_japanese_amendments(manifestation).value.clauses[0]
    resolution = resolve_japanese_quote_target(
        _synthetic_table_of_contents_statute(), clause
    )

    assert resolution.value.status == "resolved"
    assert resolution.value.scope_rule_id == (
        "japan.quote_target.table_of_contents.v1"
    )
    assert resolution.value.text_path == (
        ("hcontainer", ""),
        ("hcontainer", ""),
    )
    assert resolution.value.match_rule_id == "japan.quote_target.dash_surface.v1"
    assert not resolution.residuals


def test_table_of_contents_target_boundary_drops_amending_article_context() -> None:
    manifestation = parse_house_manifestation(
        (
            "<html><body><p>三　第一条（建築物の題名の改正規定、"
            "同法の目次の改正規定（「（第三条－第五条）旧文言」を"
            "「（第三条－第五条）新文言」に改める部分に限る。）</p>"
            "</body></html>"
        ).encode(),
        locator="jp://test/table-of-contents-boundary.html",
        artifact_id="table-of-contents-boundary",
    )
    parsed = parse_japanese_amendments(manifestation)
    assert not parsed.residuals
    clause = parsed.value.clauses[0]
    assert [(reference.level, reference.label) for reference in clause.target_path] == [
        ("table_of_contents", "contents")
    ]
    assert clause.target_path[0].normalization_rule_id == (
        "japan.amendment.table_of_contents_target_boundary.v1"
    )
    resolution = resolve_japanese_quote_target(
        _synthetic_table_of_contents_statute(), clause
    )
    assert resolution.value.status == "resolved"
    assert resolution.value.scope_rule_id == "japan.quote_target.table_of_contents.v1"
    assert not resolution.residuals


def test_table_of_contents_conjunction_with_article_stays_mixed() -> None:
    manifestation = parse_house_manifestation(
        (
            "<html><body><p>第一条及び目次中「旧文言」を"
            "「新文言」に改める。</p></body></html>"
        ).encode(),
        locator="jp://test/table-of-contents-boundary-negative.html",
        artifact_id="table-of-contents-boundary-negative",
    )
    clause = parse_japanese_amendments(manifestation).value.clauses[0]
    assert [(reference.level, reference.label) for reference in clause.target_path] == [
        ("article", "1"),
        ("table_of_contents", "contents"),
    ]
    resolution = resolve_japanese_quote_target(
        _synthetic_table_of_contents_statute(), clause
    )
    assert resolution.value.status != "resolved"
    assert any(
        item.kind == "japan_quote_target_conjunction_shape_unresolved"
        for item in resolution.residuals
    )


@pytest.mark.skipif(
    not _JAPAN_ARCHIVE.exists(),
    reason="archived Japan farchive is not present in this checkout",
)
def test_archived_table_of_contents_target_boundary_witness() -> None:
    house_locator = (
        "jp://source/house/act/208%3A%E4%BB%A4%E5%92%8C%E5%9B%9B%E5%B9%B4%E6%B3%95%E5%BE%8B"
        "%E7%AC%AC%E5%85%AD%E5%8D%81%E4%B9%9D%E5%8F%B7%3Ahttps%3A%2F%2Fwww.shugiin.go.jp"
        "%2Finternet%2Fitdb_housei.nsf%2Fhtml%2Fhousei%2F20820220617069.htm/text.html"
    )
    archive = open_japan_farchive(readonly=True)
    try:
        _manifestation, parsed = japan_cli._read_house_manifestation(
            archive, house_locator
        )
    finally:
        archive.close()
    clause = next(
        item
        for item in parsed.value.clauses
        if item.clause_id == "jpclause:cb20940164344024854e5523"
    )
    assert [(reference.level, reference.label) for reference in clause.target_path] == [
        ("table_of_contents", "contents")
    ]


def test_table_of_contents_dash_surface_does_not_bridge_prose_range() -> None:
    manifestation = parse_house_manifestation(
        (
            "<html><body><p>目次中「（第三条－第五条）旧文言」を"
            "「（第三条－第五条）新文言」に改める。</p></body></html>"
        ).encode(),
        locator="jp://test/table-of-contents-range-negative.html",
        artifact_id="table-of-contents-range-negative",
    )
    clause = parse_japanese_amendments(manifestation).value.clauses[0]
    resolution = resolve_japanese_quote_target(
        _synthetic_table_of_contents_statute("（第三条から第五条）旧文言"),
        clause,
    )

    assert resolution.value.status == "not_found"
    assert resolution.value.match_rule_id is None
    assert any(
        item.kind == "japan_quote_target_precondition_missing"
        for item in resolution.residuals
    )


@pytest.mark.skipif(
    not _JAPAN_ARCHIVE.exists(),
    reason="archived Japan farchive is not present in this checkout",
)
def test_archived_table_of_contents_quote_resolves_dash_surface() -> None:
    """The archived e-Gov dash variant remains one typed TOC target."""

    house_locator = (
        "jp://source/house/act/193%3A%E5%B9%B3%E6%88%90%E4%BA%8C%E5%8D%81%E4%B9%9D%E5%B9%B4%E6%B3%95%E5%BE%8B"
        "%E7%AC%AC%E4%BA%94%E5%8D%81%E4%BA%8C%E5%8F%B7%3Ahttps%3A%2F%2Fwww.shugiin.go.jp"
        "%2Finternet%2Fitdb_housei.nsf%2Fhtml%2Fhousei%2F19320170602052.htm/text.html"
    )
    archive = open_japan_farchive(readonly=True)
    try:
        _manifestation, parsed = japan_cli._read_house_manifestation(
            archive, house_locator
        )
        clause = next(
            item
            for item in parsed.value.clauses
            if item.clause_id == "jpclause:c3b700871dd786c5eff94092"
        )
        _record, statute, _document = japan_cli._read_revision_and_statute(
            archive, "322AC0000000164_20170922_429AC0000000071"
        )
        resolution = resolve_japanese_quote_target(statute, clause)
    finally:
        archive.close()

    assert resolution.value.status == "resolved"
    assert resolution.value.scope_rule_id == (
        "japan.quote_target.table_of_contents.v1"
    )
    assert resolution.value.match_rule_id == "japan.quote_target.dash_surface.v1"
    assert resolution.value.text_path is not None
    assert not resolution.residuals


def test_source_search_ledger_exposes_undeclared_attempts_without_closing_profile() -> None:
    ledger = JPSourceSearchLedger(
        attempts=(
            JPSourceSearchAttempt(
                lane="house",
                query="law-number",
                disposition="candidate_found",
            ),
            JPSourceSearchAttempt(
                lane="gazette",
                query="law-number",
                disposition="not_queried",
            ),
        ),
        declared_lanes=("house",),
        terminal_disposition="source_search_preview",
    )
    assert ledger.complete is False
    assert ledger.undeclared_lanes == ("gazette",)
    assert ledger.unqueried_lanes == ()
    assert ledger.unresolved_lanes == ("house",)
    projection = ledger.as_dict()
    assert projection["closure_status"] == "incomplete"
    assert projection["undeclared_lanes"] == ["gazette"]
    assert projection["unresolved_lanes"] == ["house"]


@pytest.mark.parametrize(
    "pending_disposition", ["candidate_found", "transport_failed", "malformed_response"]
)
def test_source_search_ledger_keeps_pending_lane_open_until_adjudicated(
    pending_disposition: Literal[
        "candidate_found", "transport_failed", "malformed_response"
    ],
) -> None:
    ledger = JPSourceSearchLedger(
        attempts=(
            JPSourceSearchAttempt(
                lane="house",
                query="act",
                disposition="not_queried",
            ),
            JPSourceSearchAttempt(
                lane="house",
                query="act-retry",
                disposition=pending_disposition,
            ),
        ),
        declared_lanes=("house",),
    )

    assert ledger.unqueried_lanes == ()
    assert ledger.unresolved_lanes == ("house",)
    assert not ledger.complete

    admitted = JPSourceSearchLedger(
        attempts=(
            *ledger.attempts,
            JPSourceSearchAttempt(
                lane="house",
                query="act-admission",
                disposition="admitted",
            ),
        ),
        declared_lanes=("house",),
    )
    assert admitted.unresolved_lanes == ()
    assert admitted.complete


def test_source_search_accounted_label_rejects_pending_candidate() -> None:
    with pytest.raises(ValueError, match="source_search_lanes_accounted"):
        JPSourceSearchLedger(
            attempts=(
                JPSourceSearchAttempt(
                    lane="house",
                    query="act",
                    disposition="candidate_found",
                ),
            ),
            declared_lanes=("house",),
            terminal_disposition="source_search_lanes_accounted",
        )


def test_exact_quote_lowering_and_core_receipt() -> None:
    raw = (
        "<html><body><p>（試験法（明治三十八年法律第五十二号）の一部改正）</p>"
        "<p>第五条第五号中「旧文言」を「新文言」に改める。</p></body></html>"
    ).encode()
    manifestation = parse_house_manifestation(
        raw, locator="jp://test/house.html", artifact_id="test-amender"
    )
    assert manifestation.partition_account.complete
    assert manifestation.partition_account.owned_visible_chars == len(
        manifestation.decoded_text
    )
    byte_span = manifestation.byte_span(
        manifestation.decoded_text.index("第五条"),
        manifestation.decoded_text.index("第五条") + len("第五条"),
    )
    assert byte_span is not None
    assert "第五条".encode() in raw[byte_span[0] : byte_span[1]]
    parsed = parse_exact_quote_replacements(manifestation)
    clause = parsed.value.clauses[0]
    assert clause.target_path[0].label == "5"
    statute = _synthetic_statute()
    resolution = resolve_japanese_quote_target(statute, clause)
    assert resolution.value.status == "resolved"
    temporal = assess_revision_commencement(_synthetic_revision()).value
    lowered = lower_exact_quote_clause(
        manifestation,
        clause,
        resolution.value,
        temporal,
        target_statute_id=statute.statute_id,
        amending_statute_id="501AC0000000001",
    )
    assert lowered.value.operation is not None
    assert any(item.kind == "japan_lowering_temporal_not_admitted" for item in lowered.residuals)
    unstamped = replay_japanese_operation(statute, lowered.value.operation)
    assert not unstamped.applied
    assert unstamped.after is statute
    assert unstamped.invariant_account is not None
    assert unstamped.invariant_account.phase_local_admission_mode == "block"
    assert "phase_local_admission_required" in (
        unstamped.invariant_account.invariant_rejection_codes
    )
    assert any(
        item.kind == "japan_replay_write_not_landed" for item in unstamped.residuals
    )
    replay = replay_japanese_operation(statute, lowered.value.operation, authorize=True)
    assert replay.applied
    assert replay.receipt is not None
    assert replay.invariant_account is not None
    assert replay.invariant_account.landed_write
    assert replay.invariant_account.mutation_boundary_proof is not None
    assert replay.transition_account is not None
    assert replay.transition_account.account_root
    assert replay.observed_audit is not None
    assert replay.observed_audit.audit_status == "clean"
    content = replay.after.body.children[0].children[0].children[0].children[0].children[0]
    assert "新文言" in content.text
    assert "新文言" in content.children[0].text
    strict_replay = replay_japanese_operation(
        statute,
        lowered.value.operation,
        authorize=True,
        strict=True,
    )
    assert strict_replay.applied
    assert strict_replay.receipt is not None
    assert strict_replay.admission is not None
    assert strict_replay.admission.compatibility_alias

    compatibility = JPReplayAdmission.from_operation(
        lowered.value.operation, compatibility_alias=True
    )
    typed_admission = replace(
        compatibility,
        compatibility_alias=False,
        rule_id="japan.test.source_temporal_chain.v1",
        temporal_branch_id="jp-branch:test",
        proof_ids=("source-anchor:test", "temporal-assessment:test"),
    )
    admitted = replay_japanese_operation(
        statute,
        lowered.value.operation,
        admission=typed_admission,
        strict=True,
    )
    assert admitted.applied
    assert admitted.admission == typed_admission
    assert admitted.operation.execution_authorization is not None
    assert (
        admitted.operation.execution_authorization.authorization_rule_id
        == typed_admission.rule_id
    )

    mismatched = replace(typed_admission, operation_id="jp-op:not-this-operation")
    rejected = replay_japanese_operation(
        statute,
        lowered.value.operation,
        admission=mismatched,
        strict=True,
    )
    assert not rejected.applied
    assert any(
        item.kind == "japan_replay_admission_subject_mismatch"
        for item in rejected.residuals
    )


def test_house_source_unit_identity_survives_unrelated_html_layout() -> None:
    first = parse_house_manifestation(
        "<html><body><p>第五条第五号中「旧文言」を「新文言」に改める。</p></body></html>".encode(),
        locator="jp://test/layout.html",
        artifact_id="layout",
    )
    second = parse_house_manifestation(
        "<html><body><div><span>第五条第五号中「旧文言」を「新文言」に改める。</span></div></body></html>".encode(),
        locator="jp://test/layout.html",
        artifact_id="layout",
    )
    assert [unit.unit_id for unit in first.source_units] == [
        unit.unit_id for unit in second.source_units
    ]
    assert first.partition_account.complete
    assert second.partition_account.complete


def test_house_byte_map_skips_control_blocks_and_expands_entities() -> None:
    raw = (
        "<html><head><title>hidden</title><script>第五条</script></head>"
        "<body><!-- ignored > 第五条 --><p>第五条第五号中「旧&amp;文言」を「新文言」に改める。</p>"
        "</body></html>"
    ).encode()
    manifestation = parse_house_manifestation(
        raw, locator="jp://test/entities.html", artifact_id="entities"
    )
    assert manifestation.byte_char_map.exact
    account = manifestation.partition_account
    assert account.complete
    assert account.ignored_control_chars > 0
    assert account.ignored_markup_chars > 0
    assert account.ignored_entity_chars == len("amp;")
    assert "hidden" not in manifestation.decoded_text
    assert "第五条第五号中「旧&文言」を「新文言」に改める。" in manifestation.decoded_text
    start = manifestation.decoded_text.index("旧&文言")
    span = manifestation.byte_span(start, start + len("旧&文言"))
    assert span is not None
    assert "旧&amp;文言".encode() in raw[span[0] : span[1]]
    clause = parse_exact_quote_replacements(manifestation).value.clauses[0]
    resolution = resolve_japanese_quote_target(
        _synthetic_statute("旧&文言を含む文。"), clause
    )
    lowered = lower_exact_quote_clause(
        manifestation,
        clause,
        resolution.value,
        assess_revision_commencement(_synthetic_revision()).value,
        target_statute_id="jp:target",
        amending_statute_id="jp:amender",
    )
    assert lowered.value.source_anchor is not None
    assert not any(
        residual.kind.startswith("japan_source_anchor_")
        for residual in lowered.residuals
    )


def test_house_span_ledger_is_contiguous_and_accounts_ignored_source() -> None:
    raw = (
        "<html><head><script>hidden</script></head>"
        "<body><!-- marker --><p>第五条第五号中「旧&amp;文言」を「新文言」に改める。</p>"
        "</body></html>"
    ).encode()
    manifestation = parse_house_manifestation(
        raw, locator="jp://test/span-ledger.html", artifact_id="span-ledger"
    )

    ledger = manifestation.span_ledger
    assert ledger.complete
    assert ledger.intervals[0].char_start == 0
    assert ledger.intervals[-1].char_end == len(raw.decode("utf-8"))
    assert all(
        left.char_end == right.char_start
        for left, right in zip(ledger.intervals, ledger.intervals[1:], strict=False)
    )
    assert ledger.category_counts["visible"] == len(manifestation.decoded_text)
    assert ledger.category_counts["entity"] == len("amp;")
    assert {item.category for item in ledger.intervals} >= {
        "visible",
        "markup",
        "control",
        "entity",
    }
    projection = ledger.as_dict()
    assert projection["complete"] is True
    assert projection["interval_count"] == len(ledger.intervals)


def test_house_byte_map_failure_remains_a_blocking_typed_residual() -> None:
    manifestation = parse_house_manifestation(
        b"<html><body><p>" + "第五条".encode() + b"\xff</p></body></html>",
        locator="jp://test/invalid-encoding.html",
        artifact_id="invalid-encoding",
    )
    assert not manifestation.byte_char_map.exact
    assert any(
        residual.kind == "japan_house_byte_map_unresolved"
        and residual.blocking
        for residual in manifestation.residuals
    )


def test_house_byte_map_respects_declared_cp932_source() -> None:
    raw = (
        '<meta http-equiv="Content-Type" content="text/html; charset=Shift_JIS">'
        "<p>第五条第五号中「旧文言」を「新文言」に改める。</p>"
    ).encode("cp932")
    manifestation = parse_house_manifestation(
        raw, locator="jp://test/cp932.html", artifact_id="cp932"
    )
    assert manifestation.encoding == "cp932"
    assert manifestation.byte_char_map.exact
    start = manifestation.decoded_text.index("第五条")
    span = manifestation.byte_span(start, start + len("第五条"))
    assert span is not None
    assert "第五条".encode("cp932") in raw[span[0] : span[1]]


def test_house_byte_map_adversarial_tagged_input_stays_linear_enough() -> None:
    raw = (
        "<html><body>"
        + "<p>第五条第五号中「旧文言」を「新文言」に改める。</p>" * 2_000
        + "</body></html>"
    ).encode("utf-8")
    started = time.perf_counter()
    manifestation = parse_house_manifestation(
        raw, locator="jp://test/perf.html", artifact_id="perf"
    )
    elapsed = time.perf_counter() - started
    assert manifestation.byte_char_map.exact
    assert len(manifestation.source_units) == 2_000
    assert elapsed < 2.0


def test_japanese_parser_candidate_overlap_index_stays_bounded() -> None:
    raw = (
        "<html><body>"
        + "<p>第五条第五号中「旧文言」を「新文言」に改める。</p>" * 2_000
        + "</body></html>"
    ).encode("utf-8")
    manifestation = parse_house_manifestation(
        raw, locator="jp://test/parser-perf.html", artifact_id="parser-perf"
    )
    started = time.perf_counter()
    parsed = parse_japanese_amendments(manifestation)
    elapsed = time.perf_counter() - started
    assert len(parsed.value.clauses) == 2_000
    assert not parsed.residuals
    assert elapsed < 1.5


def test_contextual_target_work_span_is_rebound_to_its_own_source_unit() -> None:
    raw = (
        "<html><body>"
        "<p>（明治三十八年法律第五十二号の一部改正）</p>"
        "<p>第五条第五号中「旧文言」を「新文言」に改める。</p>"
        "</body></html>"
    ).encode()
    manifestation = parse_house_manifestation(
        raw, locator="jp://test/contextual-work.html", artifact_id="contextual-work"
    )

    clause = parse_exact_quote_replacements(manifestation).value.clauses[0]

    assert clause.target_work is not None
    owner = manifestation.unit_for_span(
        clause.target_work.span.char_start, clause.target_work.span.char_end
    )
    assert owner is not None
    assert clause.target_work.span.unit_id == owner.unit_id
    assert owner.unit_id != clause.source_unit_id


def test_target_work_cross_artifact_binding_is_explicit_and_blocking() -> None:
    raw = (
        "<html><body>"
        "<p>（明治三十八年法律第五十二号の一部改正）</p>"
        "<p>第五条第五号中「旧文言」を「新文言」に改める。</p>"
        "</body></html>"
    ).encode()
    manifestation = parse_house_manifestation(
        raw, locator="jp://test/work-binding.html", artifact_id="work-binding"
    )
    clause = parse_exact_quote_replacements(manifestation).value.clauses[0]
    statute = _synthetic_statute()

    matching = resolve_japanese_quote_target(
        statute,
        clause,
        expected_target_law_number="明治三十八年法律第五十二号",
    )
    assert matching.value.status == "resolved"
    assert not matching.residuals

    mismatching = resolve_japanese_quote_target(
        statute,
        clause,
        expected_target_law_number="明治三十八年法律第五十三号",
    )
    assert mismatching.value.status == "resolved"
    assert any(
        item.kind == "japan_target_work_identity_mismatch"
        for item in mismatching.residuals
    )
    assert mismatching.has_blocking_residual()


def test_duplicate_quote_occurrence_is_blocking() -> None:
    raw = (
        "<html><body><p>第五条第五号中「旧文言」を「新文言」に改める。</p></body></html>"
    ).encode()
    manifestation = parse_house_manifestation(
        raw, locator="jp://test/house.html", artifact_id="duplicate"
    )
    clause = parse_exact_quote_replacements(manifestation).value.clauses[0]
    duplicated = _synthetic_statute("旧文言旧文言")
    resolution = resolve_japanese_quote_target(duplicated, clause)
    assert resolution.value.status == "ambiguous"
    assert resolution.has_blocking_residual()


def test_parenthetical_ruby_surface_is_typed_and_lowered_to_xml_surface() -> None:
    raw = (
        "<html><body><p>第五条第五号中「按(あん)分する」を"
        "「按分する」に改める。</p></body></html>"
    ).encode()
    manifestation = parse_house_manifestation(
        raw, locator="jp://test/ruby-surface.html", artifact_id="ruby-surface"
    )
    clause = parse_exact_quote_replacements(manifestation).value.clauses[0]
    resolution = resolve_japanese_quote_target(
        _synthetic_statute("按あん分する"), clause
    )

    assert resolution.value.status == "resolved"
    assert resolution.value.matched_text == "按あん分する"
    assert (
        resolution.value.match_rule_id
        == "japan.quote_target.ruby_parenthetical_surface.v1"
    )
    lowered = lower_exact_quote_clause(
        manifestation,
        clause,
        resolution.value,
        assess_revision_commencement(_synthetic_revision()).value,
        target_statute_id="401AC0000000001",
        amending_statute_id="501AC0000000001",
    )
    assert lowered.value.operation is not None
    assert lowered.value.operation.text_patch is not None
    assert lowered.value.operation.text_patch.selector.match_text == "按あん分する"
    assert (
        "japan.quote_target.ruby_parenthetical_surface.v1"
        in lowered.value.operation.provenance_tags
    )


def test_parenthetical_ruby_surface_does_not_strip_non_kana_parentheticals() -> None:
    raw = (
        "<html><body><p>第五条第五号中「規則(注記)文」を"
        "「新文」に改める。</p></body></html>"
    ).encode()
    manifestation = parse_house_manifestation(
        raw, locator="jp://test/non-ruby-parentheses.html", artifact_id="non-ruby"
    )
    clause = parse_exact_quote_replacements(manifestation).value.clauses[0]
    resolution = resolve_japanese_quote_target(
        _synthetic_statute("規則文"), clause
    )

    assert resolution.value.status == "not_found"
    assert any(
        item.kind == "japan_quote_target_precondition_missing"
        for item in resolution.residuals
    )


def test_dossier_projects_core_receipt_and_independent_audit() -> None:
    raw = (
        "<html><body><p>第五条第五号中「旧文言」を「新文言」に改める。</p>"
        "</body></html>"
    ).encode()
    manifestation = parse_house_manifestation(
        raw, locator="jp://test/dossier.html", artifact_id="dossier"
    )
    clause = parse_exact_quote_replacements(manifestation).value.clauses[0]
    statute = _synthetic_statute()
    resolution = resolve_japanese_quote_target(statute, clause)
    temporal = assess_revision_commencement(_synthetic_revision()).value
    lowered = lower_exact_quote_clause(
        manifestation,
        clause,
        resolution.value,
        temporal,
        target_statute_id=statute.statute_id,
        amending_statute_id="501AC0000000001",
    )
    assert lowered.value.operation is not None
    replay = replay_japanese_operation(statute, lowered.value.operation, authorize=True)
    dossier = build_quote_dossier(
        edge_id="jp-edge:test-dossier",
        manifestation=manifestation,
        clause=clause,
        resolution=resolution.value,
        temporal=temporal,
        lowered=lowered.value,
        replay=replay,
        parse_residual_kinds=tuple(item.kind for item in lowered.residuals),
    ).as_dict()
    replay_projection = dossier["replay"]
    assert isinstance(replay_projection, dict)
    replay_projection = cast(dict[str, object], replay_projection)
    invariant = replay_projection["invariant_account"]
    transition = replay_projection["transition_account"]
    audit = replay_projection["observed_write_audit"]
    assert isinstance(invariant, dict)
    assert isinstance(transition, dict)
    assert isinstance(audit, dict)
    invariant = cast(dict[str, object], invariant)
    transition = cast(dict[str, object], transition)
    audit = cast(dict[str, object], audit)
    assert invariant["mutation_boundary_proof_present"] is True
    assert transition["replay_authorized"] is False
    assert audit["audit_status"] == "clean"
    assert dossier["source_replay_valid"] is False
    assert dossier["checkpoint_agreement"] is None
    source_bundle = cast(dict[str, object], dossier["source_bundle"])
    source_manifestation = cast(
        list[dict[str, object]], source_bundle["manifestations"]
    )[0]
    assert source_manifestation["span_ledger_complete"] is True
    span_interval_count = source_manifestation["span_interval_count"]
    assert isinstance(span_interval_count, int)
    assert span_interval_count > 0
    assert cast(dict[str, object], source_manifestation["span_ledger"])[
        "complete"
    ] is True
    leaf = cast(dict[str, object], dossier["certificate_leaf"])
    assert str(leaf["certificate_id"]).startswith("jp-cert:")
    assert leaf["source_locator"] == "jp://test/dossier.html"
    assert leaf["portable_execution_authorization"] is False


def test_dossier_source_replay_predicate_requires_declared_source_profile() -> None:
    raw = (
        "<html><body>"
        "<p>第五条第五号中「旧文言」を「新文言」に改める。</p>"
        "<p>この法律は、令和六年一月一日から施行する。</p>"
        "</body></html>"
    ).encode()
    manifestation = parse_house_manifestation(
        raw, locator="jp://test/valid-dossier.html", artifact_id="valid-dossier"
    )
    parsed = parse_japanese_amendments(manifestation)
    clause = parsed.value.clauses[0]
    statute = _synthetic_statute()
    resolution = resolve_japanese_quote_target(statute, clause)
    temporal_candidate = assess_revision_commencement(
        _synthetic_revision(), parse_house_commencement(manifestation).value
    )
    temporal_result = admit_commencement_branch(
        temporal_candidate.value,
        JPCommencementBranchWitness(
            witness_id="gazette:valid-dossier",
            source_locator="jp://gazette/valid-dossier",
            source_digest="sha256:valid-dossier",
            effective_date=date(2024, 1, 1),
        ),
        branch_id=temporal_candidate.value.branches[0].branch_id,
    )
    assert not temporal_result.residuals
    temporal = temporal_result.value
    lowered = lower_exact_quote_clause(
        manifestation,
        clause,
        resolution.value,
        temporal,
        target_statute_id=statute.statute_id,
        amending_statute_id="501AC0000000001",
    )
    assert lowered.value.operation is not None
    compatibility = JPReplayAdmission.from_operation(
        lowered.value.operation, compatibility_alias=True
    )
    admission = replace(
        compatibility,
        compatibility_alias=False,
        rule_id="japan.test.source_profile.v1",
        temporal_branch_id=temporal.branches[0].branch_id,
        proof_ids=("jp-source:test", "jp-temporal:test"),
    )
    replay = replay_japanese_operation(
        statute, lowered.value.operation, admission=admission, strict=True
    )
    temporal_scope = JPTemporalScopeDecision(
        revision_id=temporal.revision_id,
        clause_id=clause.clause_id,
        amending_root="body",
        amending_article_label="1",
        status="selected_admitted",
        selected_branch_ids=(temporal.branches[0].branch_id,),
    )
    lanes = ("gazette", "ndl", "archives", "issuing_authority")
    dossier = build_quote_dossier(
        edge_id="jp-edge:valid-dossier",
        manifestation=manifestation,
        clause=clause,
        resolution=resolution.value,
        temporal=temporal,
        lowered=lowered.value,
        replay=replay,
        temporal_scope=temporal_scope,
        temporal_residual_kinds=("japan_commencement_multiple_facts_unresolved",),
        declared_source_lanes=lanes,
        source_search_attempts=tuple(
            JPSourceSearchAttempt(
                lane=lane,
                query="not applicable for experimental House profile",
                disposition="not_applicable",
            )
            for lane in lanes
        ),
    )
    assert dossier.source_bundle.search.complete
    assert dossier.source_replay_valid
    assert dossier.checkpoint_agreement is None
    assert dossier.as_dict()["source_replay_valid"] is True
    assert "japan_commencement_multiple_facts_unresolved" in dossier.residual_kinds
    assert "japan_commencement_multiple_facts_unresolved" not in dossier.local_residual_kinds


def test_canonical_amendment_parser_types_structural_families() -> None:
    raw = (
        "<html><body>"
        "<p>第五条を削る。</p>"
        "<p>第六条の次に次の一条を加える。</p>"
        "<p>第六条の二　新しい本文。</p>"
        "<p>第七条を次のように改める。</p>"
        "<p>第七条　置換本文。</p>"
        "<p>第八条を第九条とする。</p>"
        "</body></html>"
    ).encode()
    manifestation = parse_house_manifestation(
        raw, locator="jp://test/structural.html", artifact_id="structural"
    )
    result = parse_japanese_amendments(manifestation)
    assert [clause.family for clause in result.value.clauses] == [
        "repeal",
        "insert",
        "structured_replace",
        "renumber",
    ]
    assert result.value.family_counts == (
        ("insert", 1),
        ("renumber", 1),
        ("repeal", 1),
        ("structured_replace", 1),
    )
    assert not result.residuals


def test_exact_quote_compatibility_surface_has_observation_only_parity() -> None:
    raw = (
        "<html><body><p>第五条第五号中「旧文言」を「新文言」に改める。</p>"
        "</body></html>"
    ).encode()
    manifestation = parse_house_manifestation(
        raw, locator="jp://test/parity.html", artifact_id="parity"
    )
    report = build_japanese_parser_parity_report(manifestation)
    assert report.parity_holds
    assert report.canonical_clause_signatures == report.compatibility_clause_signatures


def test_parser_lifecycle_keeps_compatibility_alias_non_authorizing_until_gates_close() -> None:
    raw = (
        "<html><body><p>第五条第五号中「旧文言」を「新文言」に改める。</p>"
        "</body></html>"
    ).encode()
    manifestation = parse_house_manifestation(
        raw, locator="jp://test/parser-lifecycle.html", artifact_id="parser-lifecycle"
    )
    parity = build_japanese_parser_parity_report(manifestation)
    lifecycle = build_japanese_parser_lifecycle_report(parity)

    assert lifecycle.compatibility_delegates
    assert not lifecycle.compatibility_replay_authorized
    assert lifecycle.parity_holds is True
    assert not lifecycle.deletion_ready
    assert {
        "corpus_parity_unproven",
        "source_span_coverage_unproven",
        "downstream_integration_unproven",
    } <= set(lifecycle.deletion_blockers)
    projection = lifecycle.as_dict()
    assert projection["replay_authorized"] is False


def test_japan_parser_is_total_for_empty_house_manifestation() -> None:
    manifestation = parse_house_manifestation(
        b"<html><head><title>metadata only</title></head><body></body></html>",
        locator="jp://test/empty.html",
        artifact_id="empty",
    )

    result = parse_japanese_amendments(manifestation)

    assert result.value.clauses == ()
    assert result.residuals == ()
    assert result.coverage.is_partition()


def test_chapter_target_repeal_uses_typed_structural_level() -> None:
    manifestation = parse_house_manifestation(
        "<html><body><p>第一章を削る。</p></body></html>".encode(),
        locator="jp://test/chapter-repeal.html",
        artifact_id="chapter-repeal",
    )
    clause = parse_japanese_amendments(manifestation).value.clauses[0]
    assert clause.target_path[0].level == "chapter"
    statute = _synthetic_statute()
    resolution = resolve_japanese_structural_target(statute, clause)
    lowered = lower_japanese_clause(
        manifestation,
        clause,
        resolution.value,
        assess_revision_commencement(_synthetic_revision()).value,
        target_statute_id=statute.statute_id,
        amending_statute_id="501AC0000000001",
    )
    assert lowered.value.operation is not None
    replay = replay_japanese_operation(statute, lowered.value.operation, authorize=True)
    assert replay.applied
    assert not replay.after.body.children


def test_structural_repeal_and_insert_replay_use_scoped_core_operations() -> None:
    raw = (
        "<html><body><p>第五条を削る。</p>"
        "<p>第五条の次に次の一条を加える。</p>"
        "<p>第五条の二　新しい本文。</p></body></html>"
    ).encode()
    manifestation = parse_house_manifestation(
        raw, locator="jp://test/structural-replay.html", artifact_id="structural-replay"
    )
    parsed = parse_japanese_amendments(manifestation)
    repeal, insertion = parsed.value.clauses
    temporal = assess_revision_commencement(_synthetic_revision()).value
    repeal_resolution = resolve_japanese_structural_target(_synthetic_statute(), repeal)
    lowered_repeal = lower_japanese_clause(
        manifestation,
        repeal,
        repeal_resolution.value,
        temporal,
        target_statute_id="401AC0000000001",
        amending_statute_id="501AC0000000001",
    )
    assert lowered_repeal.value.operation is not None
    after_repeal = replay_japanese_operation(
        _synthetic_statute(), lowered_repeal.value.operation,
        authorize=True,
    )
    assert after_repeal.applied
    assert all(child.label != "5" for child in after_repeal.after.body.children[0].children)

    insertion_resolution = resolve_japanese_structural_target(_synthetic_statute(), insertion)
    lowered_insert = lower_japanese_clause(
        manifestation,
        insertion,
        insertion_resolution.value,
        temporal,
        target_statute_id="401AC0000000001",
        amending_statute_id="501AC0000000001",
    )
    assert lowered_insert.value.operation is not None
    assert lowered_insert.value.operation.insert_order is InsertOrder.AFTER_ANCHOR
    after_insert = replay_japanese_operation(
        _synthetic_statute(), lowered_insert.value.operation,
        authorize=True,
    )
    assert after_insert.applied
    assert any(child.label == "5_2" for child in after_insert.after.body.children[0].children)


def test_before_anchor_insert_carries_typed_order() -> None:
    raw = (
        "<html><body><p>第五条の前に次の一条を加える。</p>"
        "<p>第五条の二　新しい本文。</p></body></html>"
    ).encode()
    manifestation = parse_house_manifestation(
        raw, locator="jp://test/structural-before.html", artifact_id="structural-before"
    )
    insertion = parse_japanese_amendments(manifestation).value.clauses[0]
    assert insertion.anchor_relation == "before"
    resolution = resolve_japanese_structural_target(_synthetic_statute(), insertion)
    lowered = lower_japanese_clause(
        manifestation,
        insertion,
        resolution.value,
        assess_revision_commencement(_synthetic_revision()).value,
        target_statute_id="401AC0000000001",
        amending_statute_id="501AC0000000001",
    )
    assert lowered.value.operation is not None
    assert lowered.value.operation.insert_order is InsertOrder.BEFORE_ANCHOR
    assert not any(
        item.kind == "japan_lowering_insert_order_unresolved"
        for item in lowered.residuals
    )


def test_insert_without_anchor_relation_is_a_typed_parser_residual() -> None:
    manifestation = parse_house_manifestation(
        "<html><body><p>第五条に一条を加える。</p>"
        "<p>第五条の二　新しい本文。</p></body></html>".encode(),
        locator="jp://test/structural-missing-relation.html",
        artifact_id="structural-missing-relation",
    )

    parsed = parse_japanese_amendments(manifestation)

    assert not parsed.value.clauses
    assert any(
        residual.kind == "japan_amendment_insert_relation_unresolved"
        and residual.blocking
        for residual in parsed.residuals
    )
    assert parsed.coverage.is_partition()


def test_same_level_next_article_insert_uses_after_anchor_relation() -> None:
    manifestation = parse_house_manifestation(
        "<html><body><p>第五条に次の一条を加える。</p>"
        "<p>第五条の二　新しい本文。</p></body></html>".encode(),
        locator="jp://test/structural-same-level-next.html",
        artifact_id="structural-same-level-next",
    )

    parsed = parse_japanese_amendments(manifestation)

    assert not parsed.residuals
    assert parsed.value.clauses[0].anchor_relation == "after"
    assert parsed.value.clauses[0].anchor_relation_rule_id == (
        "japan.amendment.insert.relation.v1"
    )


def test_child_insert_uses_sorted_family_parent_placement() -> None:
    raw = (
        "<html><body><p>第五条第一項に次の一号を加える。</p>"
        "<p>第六号　新しい項目。</p></body></html>"
    ).encode()
    manifestation = parse_house_manifestation(
        raw,
        locator="jp://test/structural-child-sorted.html",
        artifact_id="structural-child-sorted",
    )
    clause = parse_japanese_amendments(manifestation).value.clauses[0]
    assert clause.anchor_relation == "sorted_family"
    assert clause.anchor_relation_rule_id == "japan.amendment.insert.relation.v1"
    statute = _synthetic_statute()
    resolution = resolve_japanese_structural_target(statute, clause)
    lowered = lower_japanese_clause(
        manifestation,
        clause,
        resolution.value,
        assess_revision_commencement(_synthetic_revision()).value,
        target_statute_id=statute.statute_id,
        amending_statute_id="501AC0000000001",
    )
    assert lowered.value.operation is not None
    assert lowered.value.operation.insert_order is InsertOrder.SORTED_FAMILY
    assert lowered.value.operation.anchor is None
    replay = replay_japanese_operation(statute, lowered.value.operation, authorize=True)
    assert replay.applied
    subsection = replay.after.body.children[0].children[0].children[0]
    assert [child.label for child in subsection.children] == ["5", "6"]


def test_child_insert_bare_number_payload_skips_empty_house_separator() -> None:
    raw = (
        "<html><body><p>第五条第一項に次の一号を加える。</p>"
        "<p>\n\u3000\u3000</p>"
        "<p>二十一　新しい項目。</p></body></html>"
    ).encode()
    manifestation = parse_house_manifestation(
        raw,
        locator="jp://test/structural-child-bare.html",
        artifact_id="structural-child-bare",
    )

    parsed = parse_japanese_amendments(manifestation)

    assert not parsed.residuals
    clause = parsed.value.clauses[0]
    assert clause.anchor_relation == "sorted_family"
    assert clause.anchor_relation_rule_id == "japan.amendment.insert.relation.v1"
    assert isinstance(clause.payload, JPInsertedProvisionPayload)
    assert clause.payload.label == "21"
    assert clause.payload.span.unit_id != clause.source_unit_id


def test_child_paragraph_insert_bare_number_uses_canonical_paragraph_level() -> None:
    raw = (
        "<html><body><p>第五条に次の一項を加える。</p>"
        "<p>二　新しい項。</p></body></html>"
    ).encode()
    manifestation = parse_house_manifestation(
        raw,
        locator="jp://test/structural-paragraph-bare.html",
        artifact_id="structural-paragraph-bare",
    )

    parsed = parse_japanese_amendments(manifestation)

    assert not parsed.residuals
    clause = parsed.value.clauses[0]
    assert clause.anchor_relation == "sorted_family"
    assert isinstance(clause.payload, JPInsertedProvisionPayload)
    assert clause.payload.kind == "subsection"
    assert clause.payload.label == "2"


def test_renumber_lowering_emits_explicit_migration_event() -> None:
    raw = "<html><body><p>第八条を第九条とする。</p></body></html>".encode()
    manifestation = parse_house_manifestation(
        raw, locator="jp://test/renumber.html", artifact_id="renumber"
    )
    clause = parse_japanese_amendments(manifestation).value.clauses[0]
    statute = _synthetic_statute()
    old_article = statute.body.children[0].children[0]
    chapter = replace(
        statute.body.children[0], children=(replace(old_article, label="8"),)
    )
    statute = replace(statute, body=replace(statute.body, children=(chapter,)))
    resolution = resolve_japanese_structural_target(statute, clause)
    lowered = lower_japanese_clause(
        manifestation,
        clause,
        resolution.value,
        assess_revision_commencement(_synthetic_revision()).value,
        target_statute_id=statute.statute_id,
        amending_statute_id="501AC0000000001",
    )
    assert lowered.value.operation is not None
    assert [event.kind for event in lowered.value.migration_events] == ["renumber"]
    assert lowered.value.migration_events[0].from_address.path[-1] == ("section", "8")
    assert lowered.value.migration_events[0].to_address.path[-1] == ("section", "9")


def test_move_parser_lowering_and_replay_reparents_one_typed_subtree() -> None:
    raw = "<html><body><p>第五条を第二章に移す。</p></body></html>".encode()
    manifestation = parse_house_manifestation(
        raw, locator="jp://test/move.html", artifact_id="move"
    )
    parsed = parse_japanese_amendments(manifestation)
    assert not parsed.residuals
    clause = parsed.value.clauses[0]
    assert clause.family == "move"
    assert clause.target_path[0].level == "article"

    statute = _synthetic_statute()
    destination_chapter = IRNode(kind=IRNodeKind.CHAPTER, label="2")
    statute = replace(
        statute,
        body=replace(
            statute.body,
            children=statute.body.children + (destination_chapter,),
        ),
    )
    resolution = resolve_japanese_structural_target(statute, clause)
    assert resolution.value.status == "resolved"
    assert resolution.value.destination_address is not None
    assert resolution.value.destination_address.path == (("chapter", "2"),)
    lowered = lower_japanese_clause(
        manifestation,
        clause,
        resolution.value,
        assess_revision_commencement(_synthetic_revision()).value,
        target_statute_id=statute.statute_id,
        amending_statute_id="501AC0000000001",
    )
    assert lowered.value.operation is not None
    assert lowered.value.operation.action is StructuralAction.MOVE
    assert lowered.value.operation.destination is not None
    assert lowered.value.operation.destination.path == (("chapter", "2"),)
    assert [event.kind for event in lowered.value.migration_events] == ["move"]

    replay = replay_japanese_operation(statute, lowered.value.operation, authorize=True)
    assert replay.applied
    assert all(child.label != "5" for child in replay.after.body.children[0].children)
    moved_chapter = replay.after.body.children[1]
    assert [child.label for child in moved_chapter.children] == ["5"]
    assert not replay.after.body.children[0].children


def test_move_rejects_an_occupied_destination_without_deleting_source() -> None:
    statute = _synthetic_statute()
    source = statute.body.children[0].children[0]
    second_article = replace(source, label="5")
    destination_chapter = replace(
        statute.body.children[0], label="2", children=(second_article,)
    )
    statute = replace(
        statute,
        body=replace(statute.body, children=(statute.body.children[0], destination_chapter)),
    )
    operation = LegalOperation(
        op_id="jp-test:move-occupied",
        sequence=0,
        action=StructuralAction.MOVE,
        target=LegalAddress(path=(("chapter", "1"), ("section", "5"))),
        destination=LegalAddress(path=(("chapter", "2"),)),
    )
    replay = replay_japanese_operation(statute, operation, authorize=True)
    assert not replay.applied
    assert replay.invariant_account is not None
    assert replay.invariant_account.recovery_reason_code == (
        "japan_replay_move_destination_occupied"
    )
    with pytest.raises(ApplySeamRecoveryRaised):
        replay_japanese_operation(statute, operation, strict=True, authorize=True)
    assert statute.body.children[0].children[0].label == "5"


def test_range_shift_is_typed_and_blocked_when_source_expansion_proof_is_missing() -> None:
    manifestation = parse_house_manifestation(
        "<html><body><p>第八条から第十条までを第九条から第十一条までとする。</p>"
        "</body></html>".encode(),
        locator="jp://test/range-shift.html",
        artifact_id="range-shift",
    )
    parsed = parse_japanese_amendments(manifestation)
    assert not parsed.residuals
    clause = parsed.value.clauses[0]
    assert clause.family == "range_shift"
    assert clause.action == "range_shift"
    statute = _synthetic_statute()
    article = statute.body.children[0].children[0]
    statute = replace(
        statute,
        body=replace(
            statute.body,
            children=(
                replace(statute.body.children[0], children=(replace(article, label="8"),)),
            ),
        ),
    )
    resolution = resolve_japanese_structural_target(statute, clause)
    lowered = lower_japanese_clause(
        manifestation,
        clause,
        resolution.value,
        assess_revision_commencement(_synthetic_revision()).value,
        target_statute_id=statute.statute_id,
        amending_statute_id="501AC0000000001",
    )
    assert lowered.value.operation is None
    assert any(
        item.kind == "japan_range_expansion_snapshot_missing"
        for item in lowered.residuals
    )


def test_source_commencement_parser_distinguishes_fixed_elapsed_and_appointed() -> None:
    raw = (
        "<html><body><p>この法律は、公布の日から、これを施行する。</p>"
        "<p>この法律は、令和六年四月一日から施行する。</p>"
        "<p>この法律は、公布の日から起算して二十日を経過した日から施行する。</p>"
        "<p>この法律は、政令で定める日から施行する。</p></body></html>"
    ).encode()
    manifestation = parse_house_manifestation(
        raw, locator="jp://test/commencement.html", artifact_id="commencement"
    )
    parsed = parse_house_commencement(manifestation)
    assert [fact.kind for fact in parsed.value.facts] == [
        "promulgation_day",
        "fixed_date",
        "elapsed_time",
        "appointed_date",
    ]
    assert parsed.value.facts[1].effective_date is not None
    assert parsed.value.facts[1].effective_date.isoformat() == "2024-04-01"
    assert parsed.value.facts[2].duration_value == 20
    assessed = assess_revision_commencement(_synthetic_revision(), parsed.value)
    assert not assessed.value.admitted_for_replay
    assert assessed.value.rule.kind == "multiple_source_facts"
    assert any(
        item.kind == "japan_commencement_multiple_facts_unresolved"
        for item in assessed.residuals
    )
    single = replace(parsed.value, facts=(parsed.value.facts[0],))
    candidate = assess_revision_commencement(_synthetic_revision(), single)
    assert not candidate.value.admitted_for_replay
    assert any(
        item.kind == "japan_commencement_branch_witness_missing"
        for item in candidate.residuals
    )
    witness = admit_commencement_branch(
        candidate.value,
        JPCommencementBranchWitness(
            witness_id="gazette:promulgation",
            source_locator="jp://gazette/promulgation",
            source_digest="sha256:promulgation",
            effective_date=date(2023, 12, 1),
        ),
        branch_id=candidate.value.branches[0].branch_id,
    )
    assert not witness.residuals
    assert witness.value.admitted_for_replay
    assert witness.value.rule.kind == "promulgation_day"


def test_temporal_scope_selects_default_and_blocks_partial_exception() -> None:
    """Typed article scope joins a clause without granting replay authority."""

    clause_manifestation = parse_house_manifestation(
        (
            "<html><body>"
            "<p>第一条　試験法（令和五年法律第一号）の一部を次のように改正する。</p>"
            "<p>第一条中「旧文言」を「新文言」に改める。</p>"
            "</body></html>"
        ).encode(),
        locator="jp://test/temporal-scope-clause.html",
        artifact_id="temporal-scope-clause",
    )
    amendment = parse_japanese_amendments(clause_manifestation)
    assert not amendment.residuals
    clause = amendment.value.clauses[0]
    assert clause.amending_provision is not None
    assert clause.amending_provision.label == "1"

    commencement_manifestation = parse_house_manifestation(
        (
            "<html><body>"
            "<p>この法律は、公布の日から起算して六月を超えない範囲内において"
            "政令で定める日から施行する。ただし、次の各号に掲げる規定の施行期日"
            "については、次の各号に定めるところによる。</p>"
            "<p>一　第一条中試験法第一条の改正規定　公布の日から起算して二月を"
            "超えない範囲内において政令で定める日</p>"
            "</body></html>"
        ).encode(),
        locator="jp://test/temporal-scope-commencement.html",
        artifact_id="temporal-scope-commencement",
    )
    source = parse_house_commencement(commencement_manifestation)
    assert not source.residuals
    assessment = assess_revision_commencement(_synthetic_revision(), source.value)
    assert len(assessment.value.branches) == 2

    partial = assess_japan_temporal_scope(assessment.value, clause)
    assert partial.value is not None
    assert partial.value.status == "selected_witness_pending"
    assert partial.value.selected_branch_ids == (
        assessment.value.branches[1].branch_id,
    )
    assert partial.residuals[0].kind == "japan_temporal_scope_branch_witness_pending"
    assert partial.value.replay_authorized is False

    disjoint_context = JPAmendingProvisionReference(
        level="article",
        label="2",
        text="第二条",
        span=clause.amending_provision.span,
        root="body",
    )
    disjoint_clause = replace(clause, amending_provision=disjoint_context)
    default = assess_japan_temporal_scope(assessment.value, disjoint_clause)
    assert default.value is not None
    assert default.value.status == "selected_witness_pending"
    assert default.value.selected_branch_ids == (
        assessment.value.branches[0].branch_id,
    )
    assert default.value.excluded_branch_ids == (
        assessment.value.branches[1].branch_id,
    )
    assert default.residuals[0].kind == "japan_temporal_scope_branch_witness_pending"


def _commencement_for_exception(item_body: str, *, artifact_id: str):
    raw = (
        "<html><body>"
        "<p>この法律は、令和六年四月一日から施行する。ただし、次の各号に掲げる規定は、"
        "当該各号に定める日から施行する。</p>"
        f"<p>一　{item_body}</p>"
        "</body></html>"
    ).encode()
    manifestation = parse_house_manifestation(
        raw,
        locator=f"jp://test/{artifact_id}.html",
        artifact_id=artifact_id,
    )
    parsed = parse_house_commencement(manifestation)
    assessment = assess_revision_commencement(_synthetic_revision(), parsed.value)
    return parsed, assessment


def _scope_for_article(clause, article_label: str):
    assert clause.amending_provision is not None
    return replace(
        clause,
        amending_provision=JPAmendingProvisionReference(
            level="article",
            label=article_label,
            text=f"第{article_label}条",
            span=clause.amending_provision.span,
            root="body",
        ),
    )


def test_commencement_article_range_keeps_interior_pending_with_the_exception() -> None:
    """第二条から第四条まで covers 2, 3, and 4; an outside article takes the general date."""

    clause_manifestation = parse_house_manifestation(
        (
            "<html><body>"
            "<p>第一条　試験法（令和五年法律第一号）の一部を次のように改正する。</p>"
            "<p>第一条中「旧文言」を「新文言」に改める。</p>"
            "</body></html>"
        ).encode(),
        locator="jp://test/article-range-clause.html",
        artifact_id="article-range-clause",
    )
    amendment = parse_japanese_amendments(clause_manifestation)
    assert not amendment.residuals
    clause = amendment.value.clauses[0]

    parsed, assessment = _commencement_for_exception(
        "第二条から第四条までの規定　政令で定める日",
        artifact_id="article-range-commencement",
    )
    assert not parsed.residuals
    assert len(assessment.value.branches) == 2
    general = assessment.value.branches[0]
    exception = assessment.value.branches[1]
    assert general.source_fact.kind == "fixed_date"
    assert general.effective_date == date(2024, 4, 1)
    assert exception.source_fact.kind == "appointed_date"
    assert exception.effective_date is None
    assert exception.source_fact.scope is not None
    assert [
        reference.article_label for reference in exception.source_fact.scope.references
    ] == ["2", "3", "4"]
    assert {
        reference.rule_id for reference in exception.source_fact.scope.references
    } == {JAPAN_COMMENCEMENT_ARTICLE_RANGE_RULE_ID}
    assert exception.source_fact.scope.complete is False

    for article_label in ("2", "3", "4"):
        decision = assess_japan_temporal_scope(
            assessment.value,
            _scope_for_article(clause, article_label),
        )
        assert decision.value is not None
        assert decision.value.status == "selected_witness_pending"
        assert decision.value.selected_branch_ids == (exception.branch_id,)
        assert general.branch_id not in decision.value.selected_branch_ids
        assert decision.value.replay_authorized is False

    outside = assess_japan_temporal_scope(
        assessment.value,
        _scope_for_article(clause, "5"),
    )
    assert outside.value is not None
    assert outside.value.status == "selected_witness_pending"
    assert outside.value.selected_branch_ids == (general.branch_id,)
    assert outside.value.excluded_branch_ids == (exception.branch_id,)


def test_explicit_commencement_article_list_stays_pending_with_the_exception() -> None:
    """An explicit 2, 3, and 4 list has the same pending exception as the range."""

    clause_manifestation = parse_house_manifestation(
        (
            "<html><body>"
            "<p>第一条　試験法（令和五年法律第一号）の一部を次のように改正する。</p>"
            "<p>第一条中「旧文言」を「新文言」に改める。</p>"
            "</body></html>"
        ).encode(),
        locator="jp://test/article-list-clause.html",
        artifact_id="article-list-clause",
    )
    amendment = parse_japanese_amendments(clause_manifestation)
    assert not amendment.residuals
    clause = amendment.value.clauses[0]

    parsed, assessment = _commencement_for_exception(
        "第二条、第三条及び第四条の規定　政令で定める日",
        artifact_id="article-list-commencement",
    )
    assert not parsed.residuals
    general = assessment.value.branches[0]
    exception = assessment.value.branches[1]
    assert exception.source_fact.scope is not None
    assert [
        reference.article_label for reference in exception.source_fact.scope.references
    ] == ["2", "3", "4"]

    for article_label in ("2", "3", "4"):
        decision = assess_japan_temporal_scope(
            assessment.value,
            _scope_for_article(clause, article_label),
        )
        assert decision.value is not None
        assert decision.value.status == "selected_witness_pending"
        assert decision.value.selected_branch_ids == (exception.branch_id,)
        assert general.branch_id not in decision.value.selected_branch_ids

    outside = assess_japan_temporal_scope(
        assessment.value,
        _scope_for_article(clause, "1"),
    )
    assert outside.value is not None
    assert outside.value.selected_branch_ids == (general.branch_id,)
    assert outside.value.excluded_branch_ids == (exception.branch_id,)


def test_incomplete_commencement_article_range_stays_unresolved() -> None:
    """A broken range is not a closed inventory and does not take the general date."""

    clause_manifestation = parse_house_manifestation(
        (
            "<html><body>"
            "<p>第一条　試験法（令和五年法律第一号）の一部を次のように改正する。</p>"
            "<p>第一条中「旧文言」を「新文言」に改める。</p>"
            "</body></html>"
        ).encode(),
        locator="jp://test/article-range-incomplete-clause.html",
        artifact_id="article-range-incomplete-clause",
    )
    amendment = parse_japanese_amendments(clause_manifestation)
    assert not amendment.residuals
    clause = amendment.value.clauses[0]

    incomplete_bodies = (
        "第二条から第四条の規定　政令で定める日",
        "第四条から第二条までの規定　政令で定める日",
        "第二条の二から第四条までの規定　政令で定める日",
    )
    for index, item_body in enumerate(incomplete_bodies):
        parsed, assessment = _commencement_for_exception(
            item_body,
            artifact_id=f"article-range-incomplete-{index}",
        )
        assert not parsed.residuals
        general = assessment.value.branches[0]
        exception = assessment.value.branches[1]
        assert exception.source_fact.scope is not None
        assert exception.source_fact.scope.complete is False
        assert [
            (reference.article_label, reference.precision, reference.rule_id)
            for reference in exception.source_fact.scope.references
        ] == [
            ("unresolved", "unresolved", JAPAN_COMMENCEMENT_ARTICLE_RANGE_RULE_ID),
        ]
        for article_label in ("1", "2", "3", "4", "5"):
            decision = assess_japan_temporal_scope(
                assessment.value,
                _scope_for_article(clause, article_label),
            )
            assert decision.value is not None
            assert decision.value.status == "scope_unresolved"
            assert decision.value.selected_branch_ids == ()
            assert exception.branch_id in decision.value.unresolved_branch_ids
            assert general.branch_id not in decision.value.selected_branch_ids


def test_amending_provision_context_walks_over_article_shaped_amendment_clauses() -> None:
    """The nearest article-shaped unit may be a clause, not a new header."""

    manifestation = parse_house_manifestation(
        (
            "<html><body>"
            "<p>第五条　試験法（令和五年法律第一号）の一部を次のように改正する。</p>"
            "<p>第九条中「旧見出し」を「新見出し」に改める。</p>"
            "<p>第九条の二中「旧本文」を「新本文」に改める。</p>"
            "</body></html>"
        ).encode(),
        locator="jp://test/amending-context-clause-walk.html",
        artifact_id="amending-context-clause-walk",
    )

    parsed = parse_japanese_amendments(manifestation)

    assert not parsed.residuals
    assert len(parsed.value.clauses) == 2
    assert [
        clause.amending_provision.label if clause.amending_provision else None
        for clause in parsed.value.clauses
    ] == ["5", "5"]


def test_amending_provision_context_stops_at_non_amendment_article_boundary() -> None:
    """A later clause cannot inherit an earlier unrelated amendment header."""

    manifestation = parse_house_manifestation(
        (
            "<html><body>"
            "<p>第五条　試験法（令和五年法律第一号）の一部を次のように改正する。</p>"
            "<p>第五条中「旧一」を「新一」に改める。</p>"
            "<p>第六条　この法律は、公布の日から施行する。</p>"
            "<p>第六条中「旧二」を「新二」に改める。</p>"
            "</body></html>"
        ).encode(),
        locator="jp://test/amending-context-boundary.html",
        artifact_id="amending-context-boundary",
    )

    parsed = parse_japanese_amendments(manifestation)

    clauses = parsed.value.clauses
    assert len(clauses) == 2
    assert clauses[0].amending_provision is not None
    assert clauses[0].amending_provision.label == "5"
    assert clauses[1].amending_provision is None


def test_house_commencement_span_witness_promotes_exact_fixed_branch() -> None:
    raw = (
        "<html><body><p>この法律は、令和六年四月一日から施行する。</p>"
        "</body></html>"
    ).encode()
    manifestation = parse_house_manifestation(
        raw,
        locator="jp://test/house-commencement-witness.html",
        artifact_id="house-commencement-witness",
    )
    parsed = parse_house_commencement(manifestation)
    assessed = assess_revision_commencement(_synthetic_revision(), parsed.value)
    assert not assessed.value.admitted_for_replay

    admitted = admit_house_commencement_branch(
        assessed.value,
        manifestation,
        branch_id=assessed.value.branches[0].branch_id,
    )

    assert not admitted.residuals
    assert admitted.value.admitted_for_replay
    branch = admitted.value.branches[0]
    assert branch.witness_source_locator == manifestation.locator
    assert branch.witness_source_digest == manifestation.digest
    assert branch.dependency.startswith(
        f"{JAPAN_HOUSE_COMMENCEMENT_WITNESS_RULE_ID}:"
    )

    # Guard liveness: the production temporal seam invokes the same admission
    # boundary, rather than relying on this helper only as an isolated unit.
    _source, production = japan_cli._parse_japanese_temporal(
        manifestation, _synthetic_revision()
    )
    assert production.value.admitted_for_replay
    assert not production.residuals


def test_house_commencement_span_witness_rejects_decoded_span_drift() -> None:
    raw = (
        "<html><body><p>この法律は、令和六年四月一日から施行する。</p>"
        "</body></html>"
    ).encode()
    manifestation = parse_house_manifestation(
        raw,
        locator="jp://test/house-commencement-drift.html",
        artifact_id="house-commencement-drift",
    )
    parsed = parse_house_commencement(manifestation)
    assessed = assess_revision_commencement(_synthetic_revision(), parsed.value)
    tampered = replace(
        manifestation,
        decoded_text=manifestation.decoded_text.replace("令和六", "令和五", 1),
    )

    rejected = admit_house_commencement_branch(
        assessed.value,
        tampered,
        branch_id=assessed.value.branches[0].branch_id,
    )

    assert not rejected.value.admitted_for_replay
    assert rejected.residuals[0].kind == (
        "japan_commencement_house_span_text_mismatch"
    )


def test_scoped_temporal_cli_seam_promotes_generic_house_branch() -> None:
    """A selected non-Act-46 branch uses the same typed House witness seam."""

    clause_manifestation = parse_house_manifestation(
        (
            "<html><body>"
            "<p>第一条　試験法（令和五年法律第一号）の一部を次のように改正する。</p>"
            "<p>第一条中「旧文言」を「新文言」に改める。</p>"
            "</body></html>"
        ).encode(),
        locator="jp://test/scoped-generic-clause.html",
        artifact_id="scoped-generic-clause",
    )
    clause = parse_japanese_amendments(clause_manifestation).value.clauses[0]
    commencement_manifestation = parse_house_manifestation(
        (
            "<html><body><p>この法律は、令和六年四月一日から施行する。</p>"
            "</body></html>"
        ).encode(),
        locator="jp://test/scoped-generic-commencement.html",
        artifact_id="scoped-generic-commencement",
    )
    source = parse_house_commencement(commencement_manifestation)
    assessment = assess_revision_commencement(_synthetic_revision(), source.value)
    scope = assess_japan_temporal_scope(assessment.value, clause)
    assert scope.value is not None
    assert scope.value.status == "selected_witness_pending"

    class _Archive:
        def get(self, locator: str) -> bytes | None:
            return None

        def locators(self, pattern: str = "%") -> list[str]:
            return []

    admitted = japan_cli._admit_act_46_scoped_temporal_branch_record(
        _Archive(),
        commencement_manifestation,
        clause,
        assessment.value,
        scope.value,
        (),
    )

    assert admitted.value is not None
    assert admitted.value.act70 is None
    assert admitted.value.assessment.applicable_branch_ids == (
        assessment.value.branches[0].branch_id,
    )
    assert not admitted.residuals


def test_appointed_commencement_requires_and_records_source_witness() -> None:
    raw = "<html><body><p>この法律は、政令で定める日から施行する。</p></body></html>".encode()
    manifestation = parse_house_manifestation(
        raw, locator="jp://test/appointed.html", artifact_id="appointed"
    )
    parsed = parse_house_commencement(manifestation)
    assessed = assess_revision_commencement(_synthetic_revision(), parsed.value)
    assert assessed.value.branch_selection == "single"
    branch = assessed.value.branches[0]
    assert branch.status == "pending"
    witness = JPAppointingInstrumentWitness(
        instrument_id="cabinet-order:2024-01-15",
        source_locator="jp://gazette/cabinet-order/2024-01-15",
        source_digest="sha256:appointed-witness",
        appointed_by="政令",
        effective_date=date(2024, 1, 15),
    )
    admitted = admit_appointed_commencement(
        assessed.value, witness, branch_id=branch.branch_id
    )
    assert not admitted.residuals
    assert admitted.value.admitted_for_replay
    assert admitted.value.branch_selection == "admitted_source_witness"
    assert admitted.value.branches[0].status == "admitted"
    assert admitted.value.branches[0].dependency == witness.instrument_id
    assert admitted.value.branches[0].witness_source_locator == witness.source_locator
    assert admitted.value.branches[0].witness_source_digest == witness.source_digest
    temporal_projection = admitted.value.as_dict()
    facts_projection = cast(
        list[dict[str, object]], temporal_projection["source_facts"]
    )
    branch_projection = cast(
        list[dict[str, object]], temporal_projection["branches"]
    )[0]
    assert facts_projection
    assert branch_projection["witness_source_digest"] == witness.source_digest


def test_appointed_witness_does_not_authorize_while_competing_branch_is_pending() -> None:
    raw = (
        "<html><body>"
        "<p>この法律は、政令で定める日から施行する。</p>"
        "<p>この法律は、令和六年四月一日から施行する。</p>"
        "</body></html>"
    ).encode()
    manifestation = parse_house_manifestation(
        raw, locator="jp://test/appointed-competing.html", artifact_id="appointed-competing"
    )
    parsed = parse_house_commencement(manifestation)
    assessed = assess_revision_commencement(_synthetic_revision(), parsed.value)
    branch = next(
        item for item in assessed.value.branches if item.source_fact.kind == "appointed_date"
    )
    witness = JPAppointingInstrumentWitness(
        instrument_id="cabinet-order:2024-01-15",
        source_locator="jp://gazette/cabinet-order/2024-01-15",
        source_digest="sha256:appointed-competing",
        appointed_by="政令",
        effective_date=date(2024, 1, 15),
    )
    admitted = admit_appointed_commencement(
        assessed.value, witness, branch_id=branch.branch_id
    )
    assert not admitted.value.admitted_for_replay
    assert admitted.value.coordinate_only
    assert admitted.value.branch_selection == "admitted_branch_pending_competitors"
    assert any(
        item.kind == "japan_temporal_competing_branches_unresolved"
        for item in admitted.residuals
    )


def test_source_commencement_parser_accounts_numbered_staged_exceptions() -> None:
    raw = (
        "<html><body>"
        "<p>この法律は、公布の日から起算して六月を超えない範囲内において政令で定める日から施行する。"
        "ただし、次の各号に掲げる規定は、当該各号に定める日から施行する。</p>"
        "<p>一　第一条の規定　公布の日から起算して二月を超えない範囲内において政令で定める日</p>"
        "<p>二　第二条の規定　公布の日から起算して一年を超えない範囲内において政令で定める日</p>"
        "<p>三　第三条の規定　会社法（令和元年法律第七十号）の施行の日</p>"
        "<p>第二条　経過措置</p>"
        "</body></html>"
    ).encode()
    manifestation = parse_house_manifestation(
        raw, locator="jp://test/staged-numbered.html", artifact_id="staged-numbered"
    )

    parsed = parse_house_commencement(manifestation)

    assert [fact.kind for fact in parsed.value.facts] == [
        "appointed_date",
        "appointed_date",
        "appointed_date",
        "dependent_date",
    ]
    assert parsed.value.facts[1].source_text.startswith("一　")
    assert parsed.value.facts[1].source_span.unit_id != parsed.value.facts[0].source_span.unit_id
    assert parsed.value.facts[3].dependency_hint == "令和元年法律第七十号"
    assert parsed.value.facts[1].scope is not None
    assert [
        reference.article_label
        for reference in parsed.value.facts[1].scope.references
    ] == ["1"]
    assert parsed.value.facts[2].scope is not None
    assert [
        reference.article_label
        for reference in parsed.value.facts[2].scope.references
    ] == ["2"]
    assert parsed.value.facts[3].scope is not None
    assert [
        reference.article_label
        for reference in parsed.value.facts[3].scope.references
    ] == ["3"]
    assert not parsed.residuals


def test_source_commencement_parser_types_nested_partial_article_inventory() -> None:
    raw = (
        "<html><body>"
        "<p>この法律は、政令で定める日から施行する。"
        "ただし、次の各号に掲げる規定は、当該各号に定める日から施行する。</p>"
        "<p>三　第一条のうち、労働金庫法の目次の改正規定、"
        "同法第四十一条の二第三項の改正規定、"
        "同法第四章第七節中第五十四条の次に五条を加える改正規定、"
        "同法第六十九条第二項第六号の次に一号を加える改正規定及び"
        "同法第百一条第一項第十二号の次に一号を加える改正規定　"
        "会社法（令和元年法律第七十号）の施行の日</p>"
        "</body></html>"
    ).encode()
    manifestation = parse_house_manifestation(
        raw, locator="jp://test/nested-partial-scope.html", artifact_id="nested-partial-scope"
    )

    parsed = parse_house_commencement(manifestation)

    assert not parsed.residuals
    fact = parsed.value.facts[1]
    assert fact.scope is not None
    assert fact.scope.complete is True
    assert len(fact.scope.nested_references) == 5
    assert [
        (item.kind, item.relation, item.quantity)
        for item in fact.scope.nested_references
    ] == [
        ("table_of_contents", "amendment", None),
        ("provision", "amendment", None),
        ("provision", "insert_after", 5),
        ("provision", "insert_after", 1),
        ("provision", "insert_after", 1),
    ]
    assert [
        [(reference.level, reference.label) for reference in item.path]
        for item in fact.scope.nested_references[1:]
    ] == [
        [("article", "41_2"), ("paragraph", "3")],
        [("chapter", "4"), ("division", "7"), ("article", "54")],
        [("article", "69"), ("paragraph", "2"), ("item", "6")],
        [("article", "101"), ("paragraph", "1"), ("item", "12")],
    ]


def test_source_commencement_parser_keeps_malformed_nested_inventory_incomplete() -> None:
    raw = (
        "<html><body>"
        "<p>この法律は、政令で定める日から施行する。"
        "ただし、次の各号に掲げる規定は、当該各号に定める日から施行する。</p>"
        "<p>三　第一条のうち、同法第四十一条の二第三項の改正規定及び"
        "同法第四章第七節中第五十四条の次に複数条を加える改正規定　"
        "会社法（令和元年法律第七十号）の施行の日</p>"
        "</body></html>"
    ).encode()
    manifestation = parse_house_manifestation(
        raw, locator="jp://test/nested-partial-scope-invalid.html", artifact_id="nested-partial-scope-invalid"
    )

    parsed = parse_house_commencement(manifestation)

    assert not parsed.residuals
    fact = parsed.value.facts[1]
    assert fact.scope is not None
    assert fact.scope.complete is False
    assert fact.scope.nested_references == ()


def test_source_commencement_parser_types_multi_article_partial_inventory() -> None:
    raw = (
        "<html><body>"
        "<p>この法律は、公布の日から起算して一年を超えない範囲内において"
        "政令で定める日から施行する。ただし、次の各号に掲げる規定は、"
        "当該各号に定める日から施行する。</p>"
        "<p>二　第一条中銀行法第五十二条の二の五の改正規定及び"
        "同法第五十二条の四十五の二の改正規定、第三条中金融商品取引法"
        "第三十七条の六（見出しを含む。）の改正規定、第七条中信用金庫法"
        "第八十九条の二の改正規定、第八条中長期信用銀行法第十七条の二の"
        "改正規定並びに第十二条中保険業法第四条第三項の改正規定、同法"
        "第三百条の二の改正規定及び同法第三百九条の改正規定　"
        "公布の日から起算して一年を超えない範囲内において政令で定める日</p>"
        "</body></html>"
    ).encode()
    manifestation = parse_house_manifestation(
        raw,
        locator="jp://test/multi-article-partial-scope.html",
        artifact_id="multi-article-partial-scope",
    )

    parsed = parse_house_commencement(manifestation)

    assert not parsed.residuals
    fact = parsed.value.facts[1]
    assert fact.scope is not None
    assert fact.scope.complete is True
    assert [
        (
            item.amending_article_label,
            item.relation,
            [(reference.level, reference.label) for reference in item.path],
            item.rule_id,
        )
        for item in fact.scope.nested_references
    ] == [
        ("1", "amendment", [("article", "52_2_5")], JAPAN_COMMENCEMENT_MULTI_ARTICLE_SCOPE_RULE_ID),
        ("1", "amendment", [("article", "52_45_2")], JAPAN_COMMENCEMENT_MULTI_ARTICLE_SCOPE_RULE_ID),
        ("3", "amendment", [("article", "37_6")], JAPAN_COMMENCEMENT_MULTI_ARTICLE_SCOPE_RULE_ID),
        ("7", "amendment", [("article", "89_2")], JAPAN_COMMENCEMENT_MULTI_ARTICLE_SCOPE_RULE_ID),
        ("8", "amendment", [("article", "17_2")], JAPAN_COMMENCEMENT_MULTI_ARTICLE_SCOPE_RULE_ID),
        (
            "12",
            "amendment",
            [("article", "4"), ("paragraph", "3")],
            JAPAN_COMMENCEMENT_MULTI_ARTICLE_SCOPE_RULE_ID,
        ),
        ("12", "amendment", [("article", "300_2")], JAPAN_COMMENCEMENT_MULTI_ARTICLE_SCOPE_RULE_ID),
        ("12", "amendment", [("article", "309")], JAPAN_COMMENCEMENT_MULTI_ARTICLE_SCOPE_RULE_ID),
    ]


def test_source_commencement_parser_keeps_multi_article_inventory_incomplete_on_bad_tail() -> None:
    raw = (
        "<html><body>"
        "<p>この法律は、政令で定める日から施行する。ただし、次の各号に"
        "掲げる規定は、当該各号に定める日から施行する。</p>"
        "<p>二　第一条中銀行法第五十二条の二の五の改正規定及び"
        "第三条中金融商品取引法第三十七条の六の改正規定及び"
        "不明な構成　公布の日から起算して一年を"
        "超えない範囲内において政令で定める日</p>"
        "</body></html>"
    ).encode()
    manifestation = parse_house_manifestation(
        raw,
        locator="jp://test/multi-article-partial-scope-invalid.html",
        artifact_id="multi-article-partial-scope-invalid",
    )

    parsed = parse_house_commencement(manifestation)

    assert not parsed.residuals
    fact = parsed.value.facts[1]
    assert fact.scope is not None
    assert fact.scope.complete is False
    assert fact.scope.nested_references == ()


def test_japanese_parser_splits_typed_quote_then_insert_compound() -> None:
    manifestation = parse_house_manifestation(
        (
            "<html><body>"
            "<p>第一条第一項第三号中「旧文言」を「新文言」に改め、"
            "同項第十二号の次に次の一号を加える。</p>"
            "<p>十二の二　追加文言</p>"
            "</body></html>"
        ).encode(),
        locator="jp://test/quote-then-insert-compound.html",
        artifact_id="quote-then-insert-compound",
    )

    parsed = parse_japanese_amendments(manifestation)

    assert not any(
        item.kind == "japan_amendment_compound_deferred" for item in parsed.residuals
    )
    assert [item.family for item in parsed.value.clauses] == [
        "exact_quote",
        "insert",
    ]
    quote, inserted = parsed.value.clauses
    assert [(item.level, item.label) for item in quote.target_path] == [
        ("article", "1"),
        ("paragraph", "1"),
        ("item", "3"),
    ]
    assert [(item.level, item.label) for item in inserted.target_path] == [
        ("article", "1"),
        ("paragraph", "1"),
        ("item", "12"),
    ]
    assert isinstance(inserted.payload, JPInsertedProvisionPayload)
    assert inserted.payload.label == "12_2"
    assert inserted.payload_rule_id.endswith(
        "japan.amendment.compound.same_parent_context.v1"
    )


def test_m5_house_commencement_keeps_blank_publisher_units_between_items() -> None:
    """The real Act 46 House page separates numbered exceptions with blanks."""
    raw = (
        '<html><head><meta charset="Shift_JIS"></head><body>'
        "<p>第一条　この法律は、公布の日から起算して六月を超えない範囲内において"
        "政令で定める日から施行する。ただし、次の各号に掲げる規定は、"
        "当該各号に定める日から施行する。</p>"
        "<p>\n\n\n</p>"
        "<p>\n　 一　第十五条及び第十六条の規定　公布の日から起算して二月を超えない"
        "範囲内において政令で定める日</p>"
        "<p>\n\n\n</p>"
        "<p>\n　 二　第一条の規定　公布の日から起算して一年を超えない範囲内において"
        "政令で定める日</p>"
        "<p>\n\n\n</p>"
        "<p>\n　 三　第九条の規定　会社法（令和元年法律第七十号）附則第一条"
        "ただし書に規定する規定の施行の日</p>"
        "<p>\n\n\n</p>"
        "<p>\n　（銀行法の一部改正に伴う経過措置）</p>"
        "</body></html>"
    ).encode("cp932")
    manifestation = parse_house_manifestation(
        raw, locator="jp://test/m5-blank-numbered.html", artifact_id="m5-blank-numbered"
    )

    parsed = parse_house_commencement(manifestation)

    assert [fact.kind for fact in parsed.value.facts] == [
        "appointed_date",
        "appointed_date",
        "appointed_date",
        "dependent_date",
    ]
    assert parsed.value.facts[1].normalization_rule_id == (
        "japan.commencement.numbered_item.leading_whitespace.v1"
    )
    assert parsed.value.facts[2].normalization_rule_id == (
        "japan.commencement.numbered_item.leading_whitespace.v1+"
        "japan.commencement.numbered_item.blank_separator.v1"
    )
    assert parsed.value.facts[3].dependency_hint == "令和元年法律第七十号"
    assert not parsed.residuals


def test_source_commencement_parser_does_not_hide_missing_numbered_exceptions() -> None:
    raw = (
        "<html><body><p>この法律は、政令で定める日から施行する。"
        "ただし、次の各号に掲げる規定は、当該各号に定める日から施行する。</p>"
        "<p>第二条　経過措置</p></body></html>"
    ).encode()
    manifestation = parse_house_manifestation(
        raw, locator="jp://test/staged-numbered-missing.html", artifact_id="staged-numbered-missing"
    )

    parsed = parse_house_commencement(manifestation)

    assert [fact.kind for fact in parsed.value.facts] == ["appointed_date"]
    assert any(
        residual.kind == "japan_commencement_numbered_items_missing"
        and residual.blocking
        for residual in parsed.residuals
    )


def test_source_commencement_parser_splits_numbered_items_in_one_source_unit() -> None:
    raw = (
        "<html><body>この法律は、政令で定める日から施行する。"
        "ただし、次の各号に掲げる規定は、当該各号に定める日から施行する。"
        "一　第一条の規定　政令で定める日"
        "二　第二条の規定　会社法（令和元年法律第七十号）の施行の日"
        "</body></html>"
    ).encode()
    manifestation = parse_house_manifestation(
        raw, locator="jp://test/staged-inline.html", artifact_id="staged-inline"
    )

    parsed = parse_house_commencement(manifestation)

    assert [fact.kind for fact in parsed.value.facts] == [
        "appointed_date",
        "appointed_date",
        "dependent_date",
    ]
    assert parsed.value.facts[1].source_span.char_end <= parsed.value.facts[2].source_span.char_start
    assert not parsed.residuals


def test_dependent_commencement_requires_exact_dependency_witness() -> None:
    raw = (
        "<html><body><p>この法律は、令和五年法律第一号の施行の日から施行する。</p>"
        "</body></html>"
    ).encode()
    manifestation = parse_house_manifestation(
        raw, locator="jp://test/dependent.html", artifact_id="dependent"
    )
    parsed = parse_house_commencement(manifestation)
    assert not parsed.residuals
    assert parsed.value.facts[0].kind == "dependent_date"
    assert parsed.value.facts[0].dependency_hint == "令和五年法律第一号"
    assessed = assess_revision_commencement(_synthetic_revision(), parsed.value)
    branch = assessed.value.branches[0]
    witness = JPDependentCommencementWitness(
        dependency_id="令和五年法律第一号",
        source_locator="jp://gazette/revisions/501AC0000000001",
        source_digest="sha256:dependent-witness",
        effective_date=date(2024, 4, 1),
    )
    admitted = admit_dependent_commencement(
        assessed.value, witness, branch_id=branch.branch_id
    )
    assert not admitted.residuals
    assert admitted.value.admitted_for_replay
    assert admitted.value.rule.kind == "dependent_date"
    assert admitted.value.branches[0].dependency == witness.dependency_id
    assert admitted.value.branches[0].witness_source_locator == witness.source_locator


def test_dependent_commencement_without_dependency_identity_stays_residual() -> None:
    raw = (
        "<html><body><p>この法律は、他の法律の施行の日から施行する。</p>"
        "</body></html>"
    ).encode()
    manifestation = parse_house_manifestation(
        raw, locator="jp://test/dependent-missing.html", artifact_id="dependent-missing"
    )
    parsed = parse_house_commencement(manifestation)
    assert not parsed.residuals
    assessed = assess_revision_commencement(_synthetic_revision(), parsed.value)
    branch = assessed.value.branches[0]
    witness = JPDependentCommencementWitness(
        dependency_id="令和五年法律第一号",
        source_locator="jp://gazette/revisions/501AC0000000001",
        source_digest="sha256:dependent-mismatch",
        effective_date=date(2024, 4, 1),
    )
    admitted = admit_dependent_commencement(
        assessed.value, witness, branch_id=branch.branch_id
    )
    assert any(
        item.kind == "japan_temporal_dependency_identity_missing"
        for item in admitted.residuals
    )
    assert not admitted.value.admitted_for_replay


def test_staged_commencement_branches_require_all_witnesses_before_admission() -> None:
    raw = (
        "<html><body>"
        "<p>この法律は、令和六年四月一日から施行する。</p>"
        "<p>この法律は、公布の日から二十日を経過した日から施行する。</p>"
        "</body></html>"
    ).encode()
    manifestation = parse_house_manifestation(
        raw, locator="jp://test/staged.html", artifact_id="staged"
    )
    parsed = parse_house_commencement(manifestation)
    assessed = assess_revision_commencement(_synthetic_revision(), parsed.value)
    fixed = next(
        item for item in assessed.value.branches if item.source_fact.kind == "fixed_date"
    )
    elapsed = next(
        item for item in assessed.value.branches if item.source_fact.kind == "elapsed_time"
    )
    first = admit_commencement_branch(
        assessed.value,
        JPCommencementBranchWitness(
            witness_id="gazette:fixed",
            source_locator="jp://gazette/fixed",
            source_digest="sha256:fixed",
            effective_date=date(2024, 4, 1),
        ),
        branch_id=fixed.branch_id,
    )
    assert not first.value.admitted_for_replay
    assert any(
        item.kind == "japan_temporal_competing_branches_unresolved"
        for item in first.residuals
    )
    second = admit_commencement_branch(
        first.value,
        JPCommencementBranchWitness(
            witness_id="gazette:elapsed",
            source_locator="jp://gazette/elapsed",
            source_digest="sha256:elapsed",
            effective_date=date(2023, 12, 21),
        ),
        branch_id=elapsed.branch_id,
    )
    assert not second.residuals
    assert second.value.admitted_for_replay
    assert all(item.status == "admitted" for item in second.value.branches)
    assert {item.kind for item in second.value.branches} == {
        "fixed_date",
        "elapsed_time",
    }


def test_temporal_branch_identity_is_not_source_order_position() -> None:
    raw = (
        "<html><body>"
        "<p>この法律は、政令で定める日から施行する。</p>"
        "<p>この法律は、令和六年四月一日から施行する。</p>"
        "</body></html>"
    ).encode()
    manifestation = parse_house_manifestation(
        raw, locator="jp://test/branch-identity.html", artifact_id="branch-identity"
    )
    parsed = parse_house_commencement(manifestation)
    assessed = assess_revision_commencement(_synthetic_revision(), parsed.value)
    reordered = replace(parsed.value, facts=tuple(reversed(parsed.value.facts)))
    reordered_assessment = assess_revision_commencement(
        _synthetic_revision(), reordered
    )
    assert {
        branch.source_fact.source_text for branch in assessed.value.branches
    } == {branch.source_fact.source_text for branch in reordered_assessment.value.branches}
    assert {
        branch.branch_id for branch in assessed.value.branches
    } == {branch.branch_id for branch in reordered_assessment.value.branches}


def test_parse_amendment_cli_projects_parser_lifecycle_report(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    raw = (
        "<html><body><p>第五条第五号中「旧文言」を「新文言」に改める。</p>"
        "</body></html>"
    ).encode()
    manifestation = parse_house_manifestation(
        raw, locator="jp://test/parser-lifecycle-cli.html", artifact_id="parser-lifecycle-cli"
    )
    parsed = parse_japanese_amendments(manifestation)

    class _Archive:
        def close(self) -> None:
            return None

    monkeypatch.setattr(japan_cli, "_open_archive_for_cli", lambda _path: _Archive())
    monkeypatch.setattr(
        japan_cli,
        "_read_house_manifestation",
        lambda _archive, _locator: (manifestation, parsed),
    )

    result = japan_cli.parse_amendment_japan(None, manifestation.locator, "")

    lifecycle = cast(dict[str, object], result["parser_lifecycle"])
    assert lifecycle["compatibility_delegates"] is True
    assert lifecycle["compatibility_replay_authorized"] is False
    assert lifecycle["deletion_ready"] is False
    family_qualification = cast(dict[str, object], result["family_qualification"])
    assert family_qualification["schema_version"] == (
        "lawvm.japan.family_qualification.v1"
    )
    assert family_qualification["replay_authorized"] is False

    unresolved = japan_cli.parse_amendment_japan(
        None, manifestation.locator, "不存在の旧文言"
    )
    assert unresolved["selection_candidate_count"] == 0
    residuals = cast(list[object], unresolved["residuals"])
    assert "japan_clause_selection_unresolved" in residuals


def test_pit_cli_returns_eligible_checkpoints_without_a_selected_revision(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    law_id = "406AC0000000001"
    revision_ids = (
        f"{law_id}_20240101_000000000000000",
        f"{law_id}_20240101_406AC0000000002",
    )
    raw_xml = """<Law><LawBody><LawTitle>CLI PIT</LawTitle><MainProvision>
<Article Num='1'><ArticleTitle>第一条</ArticleTitle>
<Paragraph Num='1'><ParagraphSentence>本文</ParagraphSentence></Paragraph>
</Article></MainProvision></LawBody></Law>""".encode()
    history = {
        "law_info": {
            "law_id": law_id,
            "law_num": "令和六年法律第一号",
            "law_type": "Act",
        },
        "revisions": [
            {
                "law_revision_id": revision_id,
                "law_type": "Act",
                "law_title": "CLI PIT",
            }
            for revision_id in revision_ids
        ],
    }

    from lawvm.japan.models import revision_xml_locator

    class _Archive:
        def __init__(self) -> None:
            self.items = {
                f"jp://law/{law_id}/history.json": json.dumps(history).encode()
            }
            for revision_id in revision_ids:
                self.items[revision_xml_locator(JPRevisionId.parse(revision_id))] = raw_xml

        def get(self, locator: str) -> bytes | None:
            return self.items.get(locator)

        def close(self) -> None:
            return None

    witness_path = tmp_path / "precedence.json"
    witness_path.write_text(
        json.dumps(
            {
                "law_id": law_id,
                "effective_date": "2024-01-01",
                "checkpoint_ids": [revision_ids[1], revision_ids[0]],
                "source_locator": "jp://house/precedence/cli.html",
                "source_digest": "digest:cli-precedence",
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(japan_cli, "_open_archive_for_cli", lambda _path: _Archive())

    result = japan_cli.pit_japan(
        None,
        law_id,
        date(2024, 1, 1),
        precedence_witness_path=witness_path,
    )
    selection = cast(dict[str, object], result["selection"])
    assert selection["status"] == "publisher_oracle"
    assert selection["pit_answer"] is None
    assert "revision_id" not in selection
    eligible = cast(list[dict[str, object]], selection["eligible_checkpoints"])
    assert [item["revision_id"] for item in eligible] == list(revision_ids)
    witness_projection = cast(dict[str, object], selection["precedence_witness"])
    assert witness_projection["replay_authorized"] is False


def test_cli_strict_replay_keeps_unrelated_parser_residual_blocking(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The production replay command must not hide a residual on another unit."""
    raw = (
        "<html><body>"
        "<p>第五条第五号中「旧文言」を「新文言」に改める。</p>"
        "<p>この法律は、令和六年一月一日から施行する。</p>"
        "</body></html>"
    ).encode()
    manifestation = parse_house_manifestation(
        raw, locator="jp://test/strict-cli.html", artifact_id="strict-cli"
    )
    parsed = parse_japanese_amendments(manifestation)
    unrelated = Residual(
        kind="japan_unrelated_source_unit_residual",
        reason="synthetic guard-liveness witness",
        scope="strict-cli",
        source_unit_id="strict-cli:other-unit",
        text="unrelated residual",
        blocking=True,
    )
    parsed_with_residual = replace(parsed, residuals=(unrelated,))
    source_temporal = parse_house_commencement(manifestation)
    temporal = assess_revision_commencement(
        _synthetic_revision(), source_temporal.value
    )

    class _Archive:
        def close(self) -> None:
            return None

    monkeypatch.setattr(japan_cli, "_open_archive_for_cli", lambda _path: _Archive())
    monkeypatch.setattr(
        japan_cli,
        "_read_house_manifestation",
        lambda _archive, _locator: (manifestation, parsed_with_residual),
    )
    monkeypatch.setattr(
        japan_cli,
        "_select_clause",
        lambda value, _old_text: value.value.clauses[0],
    )
    monkeypatch.setattr(
        japan_cli,
        "_read_revision_and_statute",
        lambda _archive, _revision_raw: (_synthetic_revision(), _synthetic_statute(), None),
    )
    monkeypatch.setattr(
        japan_cli,
        "_parse_japanese_temporal",
        lambda _manifestation, _record: (source_temporal, temporal),
    )

    result = japan_cli.replay_japan(
        None,
        manifestation.locator,
        _synthetic_revision().revision_id.raw,
        "旧文言",
        authorize=True,
        strict=True,
    )
    assert result["applied"] is False
    assert result["strict_blocked"] is True
    execution = cast(dict[str, object], result["execution_qualification"])
    assert execution["schema_version"] == (
        "lawvm.japan.execution_qualification.v1"
    )
    assert execution["replay_authorized"] is False
    residuals = cast(list[object], result["residuals"])
    assert "japan_unrelated_source_unit_residual" in residuals


def test_cli_strict_profile_blocks_source_projection_residual(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The frontend-wide strict profile must be live on a source command."""
    monkeypatch.setattr(
        japan_cli,
        "source_inspect_japan",
        lambda *_args: {"residuals": ["japan_source_residual"]},
    )

    with pytest.raises(SystemExit, match="1"):
        japan_cli.main(
            Namespace(
                japan_command="source-inspect",
                dest=None,
                house_locator="jp://test/source.html",
                old_text=None,
                strict=True,
            )
        )

    projected = json.loads(capsys.readouterr().out)
    assert projected["strict_profile"] == "japan.strict.v1"
    assert projected["strict_blocked"] is True


def test_japan_profile_wraps_dossier_and_writes_non_authorizing_pstats(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls: list[tuple[Path | None, str, str, str]] = []

    def fake_dossier(
        db_path: Path | None,
        house_locator: str,
        revision_raw: str,
        old_text: str,
    ) -> dict[str, object]:
        calls.append((db_path, house_locator, revision_raw, old_text))
        return {
            "edge_id": "jp-edge:test-profile",
            "terminal_status": "coordinate_only_candidate",
            "residuals": ["japan_commencement_source_proof_missing"],
        }

    monkeypatch.setattr(japan_cli, "dossier_japan", fake_dossier)
    output_path = tmp_path / "japan-profile.pstats"
    payload = japan_cli.profile_japan_dossier(
        tmp_path / "readonly.farchive",
        "jp://source/house/test",
        "401AC0000000001_20240101_501AC0000000001",
        "旧文言",
        output_path=output_path,
        top=0,
    )

    assert output_path.exists()
    assert output_path.stat().st_size > 0
    assert calls == [
        (
            tmp_path / "readonly.farchive",
            "jp://source/house/test",
            "401AC0000000001_20240101_501AC0000000001",
            "旧文言",
        )
    ]
    profile = cast(dict[str, object], payload["profile"])
    assert profile["replay_authorized"] is False
    assert payload["terminal_status"] == "coordinate_only_candidate"


def test_dossier_cli_writes_reprojectable_certificate_export(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    output = tmp_path / "dossier.json"
    payload = {
        "edge_id": "jp-edge:export",
        "certificate_leaf": {
            "certificate_id": "jp-cert:export",
            "portable_execution_authorization": False,
        },
    }
    monkeypatch.setattr(japan_cli, "dossier_japan", lambda *_args: payload)

    japan_cli.main(
        Namespace(
            japan_command="dossier",
            dest=None,
            house_locator="jp://test/export.html",
            revision_id="401AC0000000001_20240101_000000000000000",
            old_text=None,
            out=str(output),
        )
    )

    assert json.loads(output.read_text(encoding="utf-8")) == payload
    assert json.loads(capsys.readouterr().out) == payload


def test_supplementary_parser_keeps_savings_and_projection_non_authorizing() -> None:
    raw = (
        "<html><body><p>附則</p>"
        "<p>（施行期日）</p>"
        "<p>この法律は、令和六年四月一日から施行する。</p>"
        "<p>この法律の施行前にした行為については、なお従前の例による。</p>"
        "<p>未分類の附則文。</p></body></html>"
    ).encode()
    manifestation = parse_house_manifestation(
        raw, locator="jp://test/supplementary.html", artifact_id="supplementary"
    )
    parsed = parse_house_supplementary_effects(manifestation)
    assert [effect.kind for effect in parsed.value.effects] == [
        "commencement",
        "savings",
        "autonomous_rule",
    ]
    savings = parsed.value.effects[1]
    assert savings.savings_rule is not None
    assert savings.savings_rule.applicability == "continued_or_saved_applicability"
    assert savings.normalization_rule_id == (
        "japan.supplementary.sentence_boundary.nested_punctuation.v1"
    )
    assert all(not effect.replay_authorized for effect in parsed.value.effects)
    assert not parsed.residuals


def test_supplementary_sentence_scanner_keeps_nested_full_stops_in_one_effect() -> None:
    raw = (
        "<html><body><p>附則</p>"
        "<p>第一条 この法律は、公布の日から施行する（ただし、附則第二条に定める場合を除く。）。</p>"
        "<p>第二条 この法律の施行前にした行為については、なお従前の例による。</p>"
        "</body></html>"
    ).encode()
    manifestation = parse_house_manifestation(
        raw, locator="jp://test/supplementary-nested-stop.html", artifact_id="nested-stop"
    )

    parsed = parse_house_supplementary_effects(manifestation)

    assert len(parsed.value.effects) == 2
    assert parsed.value.effects[0].source_text.count("ただし") == 1
    assert all(not effect.source_text.startswith("）。") for effect in parsed.value.effects)
    assert all(
        effect.normalization_rule_id
        == "japan.supplementary.sentence_boundary.nested_punctuation.v1"
        for effect in parsed.value.effects
    )
    assert not parsed.residuals


def test_supplementary_commencement_exception_has_named_classification() -> None:
    raw = (
        "<html><body><p>附則</p>"
        "<p>ただし、次の各号に掲げる規定は、当該各号に定める日から施行する。</p>"
        "<p>一　第一条の規定　公布の日から起算して二月を超えない範囲内において政令で定める日</p>"
        "</body></html>"
    ).encode()
    manifestation = parse_house_manifestation(
        raw, locator="jp://test/supplementary-commencement-exception.html", artifact_id="commencement-exception"
    )

    parsed = parse_house_supplementary_effects(manifestation)

    assert [effect.kind for effect in parsed.value.effects] == [
        "commencement",
        "commencement",
    ]
    assert parsed.value.effects[1].classification_rule_id == (
        "japan.supplementary.classification.commencement_exception.v1"
    )
    assert not parsed.residuals


def test_supplementary_cross_work_heading_is_observation_only() -> None:
    raw = (
        "<html><body><p>附則</p>"
        "<p>第二十四条　担保付社債信託法（明治三十八年法律第五十二号）の一部を次のように改正する。</p>"
        "</body></html>"
    ).encode()
    manifestation = parse_house_manifestation(
        raw, locator="jp://test/supplementary-cross-work-heading.html", artifact_id="cross-work-heading"
    )

    parsed = parse_house_supplementary_effects(manifestation)

    assert parsed.value.effects[0].kind == "cross_work_amendment"
    assert parsed.value.effects[0].classification_rule_id == (
        "japan.supplementary.classification.cross_work_heading.v1"
    )
    assert parsed.value.effects[0].replay_authorized is False
    assert not parsed.residuals


def test_supplementary_transition_review_and_title_families_are_typed_only() -> None:
    raw = (
        "<html><body><p>附則</p>"
        "<p>この場合において、旧銀行法第十六条の二第三項ただし書に規定する事由の生じた日は、"
        "新銀行法第十六条の二第十二項ただし書に規定する事由の生じた日とみなす。</p>"
        "<p>政府は、この法律の施行後五年を目途として、改正後の規定について検討を加え、"
        "必要があると認めるときは所要の措置を講ずるものとする。</p>"
        "<p>（国際連合安全保障理事会決議を踏まえ我が国が実施する国際テロリスト財産凍結特別措置法の一部改正）</p>"
        "</body></html>"
    ).encode()
    manifestation = parse_house_manifestation(
        raw,
        locator="jp://test/supplementary-typed-families.html",
        artifact_id="typed-families",
    )

    parsed = parse_house_supplementary_effects(manifestation)

    assert [effect.kind for effect in parsed.value.effects] == [
        "transitional_effect",
        "review_obligation",
        "cross_work_amendment",
    ]
    assert [effect.classification_rule_id for effect in parsed.value.effects] == [
        "japan.supplementary.classification.transition_deeming.v1",
        "japan.supplementary.classification.review_obligation.v1",
        "japan.supplementary.classification.cross_work_title.v1",
    ]
    assert all(not effect.replay_authorized for effect in parsed.value.effects)
    assert not parsed.residuals


def test_supplementary_transition_classifier_does_not_promote_bare_deeming() -> None:
    raw = (
        "<html><body><p>附則</p>"
        "<p>この申請は、別の申請とみなす。</p>"
        "</body></html>"
    ).encode()
    manifestation = parse_house_manifestation(
        raw,
        locator="jp://test/supplementary-bare-deeming.html",
        artifact_id="bare-deeming",
    )

    parsed = parse_house_supplementary_effects(manifestation)

    assert parsed.value.effects[0].kind == "unresolved"
    assert parsed.residuals[0].kind == "japan_supplementary_effect_unresolved"


def test_supplementary_numbered_payload_continuation_keeps_parent_relation() -> None:
    raw = (
        "<html><body><p>附則</p>"
        "<p>第三十七条　犯罪による収益の移転防止に関する法律の第二条第二項の次に"
        "次の一号を加える。</p>"
        "<p>　　二十四　金融商品取引法第六十三条の九第四項に規定する海外投資家等特例業務届出者"
        "</p></body></html>"
    ).encode()
    manifestation = parse_house_manifestation(
        raw,
        locator="jp://test/supplementary-numbered-continuation.html",
        artifact_id="numbered-continuation",
    )

    parsed = parse_house_supplementary_effects(manifestation)

    assert [effect.kind for effect in parsed.value.effects] == [
        "cross_work_amendment",
        "structural_continuation",
    ]
    continuation = parsed.value.effects[1]
    assert continuation.continuation_of_effect_id == parsed.value.effects[0].effect_id
    assert continuation.classification_rule_id == (
        "japan.supplementary.classification.numbered_payload_continuation.v1"
    )
    assert all(not effect.replay_authorized for effect in parsed.value.effects)
    assert not parsed.residuals


def test_supplementary_numbered_item_without_parent_stays_unresolved() -> None:
    raw = (
        "<html><body><p>附則</p>"
        "<p>　　二十四　金融商品取引法第六十三条の九第四項に規定する海外投資家等特例業務届出者"
        "</p></body></html>"
    ).encode()
    manifestation = parse_house_manifestation(
        raw,
        locator="jp://test/supplementary-numbered-orphan.html",
        artifact_id="numbered-orphan",
    )

    parsed = parse_house_supplementary_effects(manifestation)

    assert parsed.value.effects[0].kind == "unresolved"
    assert parsed.residuals[0].kind == "japan_supplementary_effect_unresolved"


def test_supplementary_heading_does_not_start_at_amendment_citation() -> None:
    raw = (
        "<html><body>"
        "<p>附則に次の一項を加える。</p>"
        "<p>　附　則</p>"
        "<p>（施行期日）</p>"
        "<p>この法律は、公布の日から施行する。</p>"
        "</body></html>"
    ).encode()
    manifestation = parse_house_manifestation(
        raw, locator="jp://test/supplementary-boundary.html", artifact_id="boundary"
    )

    parsed = parse_house_supplementary_effects(manifestation)

    assert [effect.kind for effect in parsed.value.effects] == ["commencement"]
    assert parsed.value.effects[0].source_text.strip() == "この法律は、公布の日から施行する。"
    assert all("附則に次の一項を加える" not in effect.source_text for effect in parsed.value.effects)


def test_checkpoint_comparison_can_scope_body_without_hiding_supplements() -> None:
    replayed = _synthetic_statute()
    observed = replace(
        replayed,
        supplements=(IRNode(kind=IRNodeKind.APPENDIX, label="1"),),
    )
    comparison = compare_japanese_checkpoint(
        replayed,
        observed,
        target_path=(("chapter", "1"), ("section", "5"), ("subsection", "1"), ("item", "5"), ("content", "")),
    )
    assert comparison.body_equal
    assert not comparison.supplements_equal
    assert comparison.classification == "projection_profile_mismatch"
    assert comparison.comparison_scope.endswith("content:")


def test_checkpoint_comparison_owns_expected_revision_coordinate_metadata() -> None:
    replayed = _synthetic_statute()
    observed = replace(
        replayed,
        metadata={
            **replayed.metadata,
            "effective_date": "2025-06-01",
            "revision_id": "post",
            "source_locator": "jp://post.xml",
            "source_sha256": "sha256:post",
        },
    )
    replayed = replace(
        replayed,
        metadata={
            **replayed.metadata,
            "effective_date": "2022-06-17",
            "revision_id": "pre",
            "source_locator": "jp://pre.xml",
            "source_sha256": "sha256:pre",
        },
    )

    comparison = compare_japanese_checkpoint(replayed, observed)

    assert comparison.exact
    assert comparison.metadata_equal
    assert comparison.classification == "coordinate_metadata_projection"
    assert comparison.ignored_coordinate_metadata_keys == (
        "effective_date",
        "revision_id",
        "source_locator",
        "source_sha256",
    )


@pytest.mark.skipif(
    not _JAPAN_ARCHIVE.exists(),
    reason="archived Japan farchive is not present in this checkout",
)
def test_m5_archived_house_clause_resolves_exactly() -> None:
    from lawvm.japan.house import _decode_html
    from lawvm.japan.law_xml import parse_japanese_law_xml
    from lawvm.japan.models import revision_xml_locator
    from lawvm.japan.observed_lowering import lower_japanese_law_document

    archive = open_japan_farchive(readonly=True)
    try:
        needle = "「同条第六項第六号」を「同条第六項第十一号」に改める。"
        locator = next(
            item
            for item in archive.locators("jp://source/house/act/%/text.html")
            if needle in _decode_html(archive.get(item) or b"")
        )
        manifestation = parse_house_manifestation(
            archive.get(locator) or b"",
            locator=locator,
            artifact_id="m5-house",
        )
        clause = next(
            item
            for item in parse_exact_quote_replacements(manifestation).value.clauses
            if item.old_text.text == "同条第六項第六号"
        )
        assert clause.target_work is not None
        target_work_owner = manifestation.unit_for_span(
            clause.target_work.span.char_start, clause.target_work.span.char_end
        )
        assert target_work_owner is not None
        assert clause.target_work.span.unit_id == target_work_owner.unit_id
        revision_id = JPRevisionId.parse(
            "138AC0000000052_20210301_501AC0000000071"
        )
        xml_locator = revision_xml_locator(revision_id)
        document = parse_japanese_law_xml(
            archive.get(xml_locator) or b"",
            law_id=revision_id.law_id,
            revision_id=revision_id,
            source_locator=xml_locator,
        )
        statute = lower_japanese_law_document(document).value
        resolution = resolve_japanese_quote_target(statute, clause)
        assert resolution.value.status == "resolved"
        assert resolution.value.occurrence_count == 1
    finally:
        archive.close()


@pytest.mark.skipif(
    not _JAPAN_ARCHIVE.exists(),
    reason="archived Japan farchive is not present in this checkout",
)
def test_archived_appendix_conjunction_quote_resolves_each_typed_table() -> None:
    """The House appendix conjunction is a real same-level target set."""

    from lawvm.japan.law_xml import parse_japanese_law_xml
    from lawvm.japan.models import revision_xml_locator
    from lawvm.japan.observed_lowering import lower_japanese_law_document

    house_locator = (
        "jp://source/house/act/211%3A%E4%BB%A4%E5%92%8C%E4%BA%94%E5%B9%B4%E6%B3%95%E5%BE%8B%E7%AC%AC%E5%8D%81%E4%B9%9D%E5%8F%B7%3A"
        "https%3A%2F%2Fwww.shugiin.go.jp%2Finternet%2Fitdb_housei.nsf%2Fhtml%2Fhousei%2F21120230508019.htm/text.html"
    )
    revision = JPRevisionId.parse("342AC0000000081_20240301_503AC0000000066")
    archive = open_japan_farchive(readonly=True)
    try:
        manifestation, parsed = japan_cli._read_house_manifestation(
            archive, house_locator
        )
        clause = next(
            item
            for item in parsed.value.clauses
            if item.clause_id == "jpclause:145014f8df17b67f7902b437"
        )
        xml_locator = revision_xml_locator(revision)
        document = parse_japanese_law_xml(
            archive.get(xml_locator) or b"",
            law_id=revision.law_id,
            revision_id=revision,
            source_locator=xml_locator,
        )
        statute = lower_japanese_law_document(document).value
        resolution = resolve_japanese_quote_target(statute, clause)
    finally:
        archive.close()

    assert [
        (reference.level, reference.label) for reference in clause.target_path
    ] == [("appendix_table", "2"), ("appendix_table", "4")]
    assert resolution.value.status == "resolved_group"
    assert resolution.value.scope_rule_id == "japan.quote_target.conjunction_expansion.v1"
    assert resolution.value.occurrence_count == 2
    assert len(
        [candidate for candidate in resolution.value.candidates if candidate.text_path]
    ) == 2
    assert not any(
        item.kind == "japan_quote_target_conjunction_shape_unresolved"
        for item in resolution.residuals
    )


@pytest.mark.skipif(
    not _JAPAN_ARCHIVE.exists(),
    reason="archived Japan farchive is not present in this checkout",
)
def test_m5_archived_supplementary_heading_is_not_an_amendment_citation() -> None:
    from lawvm.japan.house import _decode_html

    archive = open_japan_farchive(readonly=True)
    try:
        amendment_marker = "附則第二十一条第一項中「（平成十年法律第百四十三号）」を削る。"
        locator = next(
            item
            for item in archive.locators("jp://source/house/act/%/text.html")
            if amendment_marker in _decode_html(archive.get(item) or b"")
        )
        manifestation = parse_house_manifestation(
            archive.get(locator) or b"",
            locator=locator,
            artifact_id="m5-supplementary-boundary",
        )

        parsed = parse_house_supplementary_effects(manifestation)

        assert parsed.value.effects
        assert parsed.value.effects[0].source_text.strip().startswith("第一条")
        assert all(amendment_marker not in effect.source_text for effect in parsed.value.effects)
    finally:
        archive.close()


@pytest.mark.skipif(
    not _JAPAN_ARCHIVE.exists(),
    reason="archived Japan farchive is not present in this checkout",
)
def test_archived_duplicate_section_target_backtracks_without_case_error() -> None:
    """The corpus witness must not choose the first duplicate section branch.

    The source path contains two ``section:2`` nodes; the amended
    ``section:6_3`` exists only below the later branch.  The dossier must
    still return a typed result instead of leaking the old path-resolution
    ``KeyError``.  The replay is unstamped, so it must not land.
    """

    payload = japan_cli.dossier_japan(
        _JAPAN_ARCHIVE,
        "jp://source/house/act/201%3A%E4%BB%A4%E5%92%8C%E4%BA%8C%E5%B9%B4%E6%B3%95%E5%BE%8B%E7%AC%AC%E5%9B%9B%E5%8D%81%E4%B8%80%E5%8F%B7%3Ahttps%3A%2F%2Fwww.shugiin.go.jp%2Finternet%2Fitdb_housei.nsf%2Fhtml%2Fhousei%2F20120200610041.htm/text.html",
        "322AC0000000164_20200610_502AC0000000041",
        "その者",
        clause_ids=("jpclause:cbd2f659b03afbbc550d5257",),
    )

    replay = payload["replay"]
    assert isinstance(replay, dict)
    replay = cast(dict[str, object], replay)
    assert replay["applied"] is False
    assert payload["checkpoint_agreement"] is None
    assert "japan_replay_corpus_case_error" not in cast(
        list[str], payload["residual_kinds"]
    )


@pytest.mark.skipif(
    not _JAPAN_ARCHIVE.exists(),
    reason="archived Japan farchive is not present in this checkout",
)
def test_m5_act46_dossier_reads_archived_gazette_evidence_without_authorizing_replay() -> None:
    """The production dossier must consume the verified Act 46 source witness.

    The Gazette evidence resolves only the general Cabinet Order branch.  The
    House source still carries four competing commencement branches, so this
    regression deliberately asserts that the evidence appears while replay
    remains blocked rather than treating the witness as a temporal permit.
    """

    house_locator = (
        "jp://source/house/act/204%3A%E4%BB%A4%E5%92%8C%E4%B8%89%E5%B9%B4%E6%B3%95%E5%BE%8B"
        "%E7%AC%AC%E5%9B%9B%E5%8D%81%E5%85%AD%E5%8F%B7%3Ahttps%3A%2F%2Fwww.shugiin.go.jp"
        "%2Finternet%2Fitdb_housei.nsf%2Fhtml%2Fhousei%2F20420210526046.htm/text.html"
    )

    payload = japan_cli.dossier_japan(
        _JAPAN_ARCHIVE,
        house_locator,
        "138AC0000000052_20210301_501AC0000000071",
        "同条第六項第六号",
        clause_ids=("jpclause:6d16dd5dc7593b537fb86f75",),
    )

    evidence = payload["external_source_evidence"]
    assert isinstance(evidence, dict)
    evidence = cast(dict[str, object], evidence)
    assert evidence["subject_id"] == "503AC0000000046"
    assert evidence["instrument_id"] == "503CO0000000308"
    assert evidence["effective_date"] == "2021-11-22"
    assert evidence["replay_authorized"] is False

    source_archive = open_japan_farchive(readonly=True)
    try:
        evidence_readback = read_japan_external_source_evidence_record(
            source_archive,
            "jp://source/gazette/20211110/g00254/evidence/503AC0000000046.json",
            expected_subject_id="503AC0000000046",
        )
        assert evidence_readback.value is not None
        page_set_readback = read_japan_external_source_page_set(
            source_archive,
            evidence_readback.value.page_set_receipt_locator,
            expected_subject_id="503AC0000000046",
        )
        assert page_set_readback.value is not None
        promoted = promote_japan_external_source_evidence_to_appointed_witness(
            page_set_readback.value,
            evidence_readback.value,
            expected_subject_id="503AC0000000046",
            expected_instrument_id="503CO0000000308",
        )
        real_manifestation, _parsed = japan_cli._read_house_manifestation(
            source_archive, house_locator
        )
        real_record, _statute, _document = japan_cli._read_revision_and_statute(
            source_archive,
            "138AC0000000052_20210301_501AC0000000071",
        )
        real_source = parse_house_commencement(real_manifestation)
        real_assessment = assess_revision_commencement(real_record, real_source.value)
        real_branch_admission = admit_external_evidence_appointed_branch(
            real_assessment.value,
            page_set_readback.value,
            evidence_readback.value,
            branch_id=real_assessment.value.branches[0].branch_id,
            expected_subject_id="503AC0000000046",
            expected_instrument_id="503CO0000000308",
        )
    finally:
        source_archive.close()
    assert promoted.value is not None
    assert promoted.coverage.is_clean()
    assert promoted.value.effective_date == date(2021, 11, 22)
    instrument_binding = cast(dict[str, object], evidence["instrument_binding"])
    assert promoted.value.source_digest == instrument_binding["page_digest"]
    assert real_branch_admission.value.branches[0].status == "admitted"
    assert real_branch_admission.value.admitted_for_replay is False
    assert any(
        item.kind == "japan_temporal_competing_branches_unresolved"
        for item in real_branch_admission.residuals
    )
    evidence_records = payload["external_source_evidence_records"]
    assert isinstance(evidence_records, list)
    evidence_records = cast(list[dict[str, object]], evidence_records)
    assert {
        item["instrument_id"] for item in evidence_records
    } >= {
        "503CO0000000308",
        "503CO0000000200",
        "504CO0000000174",
    }
    branch1 = next(
        item for item in evidence_records if item["instrument_id"] == "503CO0000000200"
    )
    assert branch1["effective_date"] == "2021-07-21"
    assert branch1["instrument_line_numbers"] == [34, 36]
    branch2 = next(
        item for item in evidence_records if item["instrument_id"] == "504CO0000000174"
    )
    assert branch2["effective_date"] == "2022-05-09"
    assert branch2["instrument_line_numbers"] == [15, 18]

    temporal = payload["temporal"]
    assert isinstance(temporal, dict)
    temporal = cast(dict[str, object], temporal)
    clause_projection = payload["clause"]
    assert isinstance(clause_projection, dict)
    clause_projection = cast(dict[str, object], clause_projection)
    amending_provision = clause_projection["amending_provision"]
    assert isinstance(amending_provision, dict)
    amending_provision = cast(dict[str, object], amending_provision)
    assert amending_provision["label"] == "24"
    assert amending_provision["root"] == "supplements"
    assert temporal["kind"] == "multiple_source_facts"
    assert temporal["admitted_for_replay"] is False
    assert temporal["branch_selection"] == "multiple_unresolved"
    assert "japan_commencement_multiple_facts_unresolved" in cast(
        list[str], payload["residual_kinds"]
    )
    source_facts = temporal["source_facts"]
    assert isinstance(source_facts, list)
    source_facts = cast(list[dict[str, object]], source_facts)
    numbered_scopes = [cast(dict[str, object], item["scope"]) for item in source_facts[1:]]
    assert [
        ref["article_label"]
        for ref in cast(list[dict[str, object]], numbered_scopes[0]["references"])
    ] == ["15", "16", "23"]
    first_references = cast(list[dict[str, object]], numbered_scopes[0]["references"])
    assert first_references[2]["root"] == "supplements"
    assert [
        ref["article_label"]
        for ref in cast(list[dict[str, object]], numbered_scopes[1]["references"])
    ] == ["1", "3", "7", "8", "12"]
    second_references = cast(list[dict[str, object]], numbered_scopes[1]["references"])
    assert second_references[0]["precision"] == "partial_article"
    third_references = cast(list[dict[str, object]], numbered_scopes[2]["references"])
    assert third_references[0]["article_label"] == "9"
    temporal_scope = payload["temporal_scope"]
    assert isinstance(temporal_scope, dict)
    temporal_scope = cast(dict[str, object], temporal_scope)
    assert temporal_scope["amending_article_label"] == "24"
    assert temporal_scope["amending_root"] == "supplements"
    assert temporal_scope["status"] == "selected_admitted"
    assert len(cast(list[str], temporal_scope["selected_branch_ids"])) == 1
    assert len(cast(list[str], temporal_scope["excluded_branch_ids"])) == 3
    assert temporal["admitted_for_replay"] is False
    assert temporal["operation_admitted_for_replay"] is True
    assert len(cast(list[str], temporal["applicable_branch_ids"])) == 1
    lowered = payload["lowered"]
    assert isinstance(lowered, dict)
    lowered = cast(dict[str, object], lowered)
    operation = lowered["operation"]
    assert isinstance(operation, dict)
    operation = cast(dict[str, object], operation)
    operation_source = cast(dict[str, object], operation["source"])
    assert operation_source["effective"] == "2021-11-22"
    temporal_event = cast(dict[str, object], lowered["temporal_event"])
    assert temporal_event["effective"] == "2021-11-22"


@pytest.mark.skipif(
    not _JAPAN_ARCHIVE.exists(),
    reason="archived Japan farchive is not present in this checkout",
)
def test_m5_act46_operation_local_temporal_carrier_reaches_lower_and_replay_lanes() -> None:
    """Lowering and replay consume the same exact Act 46 branch admission."""

    house_locator = (
        "jp://source/house/act/204%3A%E4%BB%A4%E5%92%8C%E4%B8%89%E5%B9%B4%E6%B3%95%E5%BE%8B"
        "%E7%AC%AC%E5%9B%9B%E5%8D%81%E5%85%AD%E5%8F%B7%3Ahttps%3A%2F%2Fwww.shugiin.go.jp"
        "%2Finternet%2Fitdb_housei.nsf%2Fhtml%2Fhousei%2F20420210526046.htm/text.html"
    )
    revision_id = "138AC0000000052_20210301_501AC0000000071"

    lowered = japan_cli.lower_japan(
        _JAPAN_ARCHIVE,
        house_locator,
        revision_id,
        "同条第六項第六号",
    )
    temporal = lowered["temporal"]
    assert isinstance(temporal, dict)
    temporal = cast(dict[str, object], temporal)
    assert temporal["operation_admitted_for_replay"] is True
    assert len(cast(list[str], temporal["applicable_branch_ids"])) == 1
    operation = lowered["operation"]
    assert isinstance(operation, dict)
    operation = cast(dict[str, object], operation)
    assert operation["effective"] == "2021-11-22"

    replayed = japan_cli.replay_japan(
        _JAPAN_ARCHIVE,
        house_locator,
        revision_id,
        "同条第六項第六号",
        authorize=True,
        strict=False,
    )
    assert replayed["applied"] is True
    assert replayed["temporal_operation_admitted_for_replay"] is True
    assert replayed["operation_effective"] == "2021-11-22"
    assert "japan_commencement_multiple_facts_unresolved" in cast(
        list[str], replayed["lowering_residuals"]
    )


@pytest.mark.skipif(
    not _JAPAN_ARCHIVE.exists(),
    reason="archived Japan farchive is not present in this checkout",
)
def test_act46_dependent_gazette_receipt_readback_is_typed_and_non_authorizing() -> None:
    """The dependent Act-70 Gazette witness stays source/evidence-only."""

    locator = "jp://source/gazette/20201120/g00242/evidence/501AC0000000070.json"
    archive = open_japan_farchive(readonly=True)
    try:
        result = read_japan_external_source_evidence_record(
            archive,
            locator,
            expected_subject_id="501AC0000000070",
        )
    finally:
        archive.close()

    assert result.value is not None
    assert not result.residuals
    record = result.value
    assert record.instrument_id == "502CO0000000325"
    assert record.effective_date == date(2021, 3, 1)
    assert record.subject_line_number == 33
    assert record.instrument_line_number == 39
    witness = JPDependentCommencementWitness(
        dependency_id="令和元年法律第七十号",
        source_locator=record.instrument_binding.locator,
        source_digest=record.instrument_binding.page_digest,
        effective_date=record.effective_date,
    )
    assert witness.effective_date == date(2021, 3, 1)


@pytest.mark.skipif(
    not _JAPAN_ARCHIVE.exists(),
    reason="archived Japan farchive is not present in this checkout",
)
def test_act46_item3_crosswalk_requires_nested_scope_but_joins_when_scope_is_exact() -> None:
    """Act-70 identity/date joins only after Article 9's nested scope is typed."""

    house_locator = (
        "jp://source/house/act/204%3A%E4%BB%A4%E5%92%8C%E4%B8%89%E5%B9%B4%E6%B3%95%E5%BE%8B"
        "%E7%AC%AC%E5%9B%9B%E5%8D%81%E5%85%AD%E5%8F%B7%3Ahttps%3A%2F%2Fwww.shugiin.go.jp"
        "%2Finternet%2Fitdb_housei.nsf%2Fhtml%2Fhousei%2F20420210526046.htm/text.html"
    )
    revision_id = "328AC0100000227_20210301_501AC0000000071"
    clause_id = "jpclause:8fa1f5634a0cc62677733507"
    cited_revision_id = "417AC0000000086_20210301_501AC0000000070"

    archive = open_japan_farchive(readonly=True)
    try:
        manifestation, parsed = japan_cli._read_house_manifestation(
            archive, house_locator
        )
        clause = next(item for item in parsed.value.clauses if item.clause_id == clause_id)
        record, _statute, _document = japan_cli._read_revision_and_statute(
            archive, revision_id
        )
        source = parse_house_commencement(manifestation)
        assessment = assess_revision_commencement(record, source.value)
        item3_fact = next(
            fact
            for fact in assessment.value.source_facts
            if fact.scope is not None and fact.scope.item_label == "三"
        )
        assert item3_fact.scope is not None
        assert item3_fact.scope.complete is True
        assert [
            (item.kind, item.relation, item.quantity)
            for item in item3_fact.scope.nested_references
        ] == [
            ("table_of_contents", "amendment", None),
            ("provision", "amendment", None),
            ("provision", "insert_after", 5),
            ("provision", "insert_after", 1),
            ("provision", "insert_after", 1),
        ]
        dependent_branch_id = next(
            item.branch_id
            for item in assessment.value.branches
            if item.source_fact.kind == "dependent_date"
        )
        scope = assess_japan_temporal_scope(assessment.value, clause)
        assert scope.value is not None
        assert scope.value.status == "selected_witness_pending"
        assert scope.residuals[0].kind == (
            "japan_temporal_scope_branch_witness_pending"
        )
        article101_clause = next(
            item
            for item in parsed.value.clauses
            if "第十二号の次に次の一号" in item.surface_text
        )
        article101_scope = assess_japan_temporal_scope(
            assessment.value, article101_clause
        )
        assert article101_scope.value is not None
        assert article101_scope.value.status == "selected_witness_pending"
        assert article101_scope.value.selected_branch_ids == (dependent_branch_id,)

        evidence = japan_cli._read_act_70_dependency_sources(archive)
        cited = japan_cli._read_exact_japan_revision_record(
            archive, cited_revision_id
        )
        assert evidence.value is not None
        assert cited.value is not None
        assert scope.value.amending_article_label == "9"
        exact_scope = JPTemporalScopeDecision(
            revision_id=scope.value.revision_id,
            clause_id=scope.value.clause_id,
            amending_root=scope.value.amending_root,
            amending_article_label=scope.value.amending_article_label,
            status="selected_witness_pending",
            selected_branch_ids=(dependent_branch_id,),
            excluded_branch_ids=tuple(
                item.branch_id
                for item in assessment.value.branches
                if item.branch_id != dependent_branch_id
            ),
        )
        admitted = admit_japan_act70_dependency(
            assessment.value,
            exact_scope,
            evidence.value[0],
            evidence.value[1],
            cited.value,
        )
    finally:
        archive.close()

    assert admitted.value is not None
    assert admitted.value.crosswalk.status == "consistent"
    assert admitted.value.join.status == "joined"
    assert admitted.value.join.dependency_selected_as_of == date(2021, 3, 1)
    assert admitted.value.dependent_assessment.applicable_branch_ids == (
        dependent_branch_id,
    )
    assert admitted.value.replay_authorized is False


@pytest.mark.skipif(
    not _JAPAN_ARCHIVE.exists(),
    reason="archived Japan farchive is not present in this checkout",
)
def test_act46_item2_multi_article_scope_selects_only_exact_provision() -> None:
    """Act-46 item 2 keeps unrelated Article 1 clauses on the default branch."""

    archive = open_japan_farchive(readonly=True)
    try:
        manifestation, parsed = japan_cli._read_house_manifestation(
            archive, japan_cli._ACT_46_HOUSE_SOURCE_LOCATOR
        )
        record, _statute, _document = japan_cli._read_revision_and_statute(
            archive, "328AC0100000227_20210301_501AC0000000071"
        )
        source = parse_house_commencement(manifestation)
        assessment = assess_revision_commencement(record, source.value)
        item2_fact = next(
            fact
            for fact in assessment.value.source_facts
            if fact.scope is not None and fact.scope.item_label == "二"
        )
        assert item2_fact.scope is not None
        assert item2_fact.scope.complete is True
        assert len(item2_fact.scope.nested_references) == 8

        exact_clause = next(
            item
            for item in parsed.value.clauses
            if item.clause_id == "jpclause:81508deb76ea6e7d724a39b4"
        )
        exact_scope = assess_japan_temporal_scope(assessment.value, exact_clause)
        assert exact_scope.value is not None
        assert exact_scope.value.status == "selected_witness_pending"
        selected_exact = next(
            branch
            for branch in assessment.value.branches
            if branch.branch_id == exact_scope.value.selected_branch_ids[0]
        )
        assert selected_exact.source_fact.scope is not None
        assert selected_exact.source_fact.scope.item_label == "二"
        assert not any(
            item.kind == "japan_temporal_scope_partial_branch_unresolved"
            for item in exact_scope.residuals
        )

        unrelated_clause = next(
            item
            for item in parsed.value.clauses
            if item.clause_id == "jpclause:698e7083d9c86d64c00f02c6"
        )
        unrelated_scope = assess_japan_temporal_scope(
            assessment.value, unrelated_clause
        )
        assert unrelated_scope.value is not None
        assert unrelated_scope.value.status == "selected_witness_pending"
        selected_unrelated = next(
            branch
            for branch in assessment.value.branches
            if branch.branch_id == unrelated_scope.value.selected_branch_ids[0]
        )
        assert selected_unrelated.source_fact.scope is None
    finally:
        archive.close()


@pytest.mark.skipif(
    not _JAPAN_ARCHIVE.exists(),
    reason="archived Japan farchive is not present in this checkout",
)
def test_act46_item3_dossier_projects_typed_act70_crosswalk_and_join() -> None:
    """The CLI dossier preserves the Act-70 evidence join it consumes."""

    house_locator = (
        "jp://source/house/act/204%3A%E4%BB%A4%E5%92%8C%E4%B8%89%E5%B9%B4%E6%B3%95%E5%BE%8B"
        "%E7%AC%AC%E5%9B%9B%E5%8D%81%E5%85%AD%E5%8F%B7%3Ahttps%3A%2F%2Fwww.shugiin.go.jp"
        "%2Finternet%2Fitdb_housei.nsf%2Fhtml%2Fhousei%2F20420210526046.htm/text.html"
    )
    payload = japan_cli.dossier_japan(
        _JAPAN_ARCHIVE,
        house_locator,
        "328AC0100000227_20210301_501AC0000000071",
        "",
        clause_ids=("jpclause:8fa1f5634a0cc62677733507",),
    )

    admission = payload["act70_temporal_admission"]
    assert isinstance(admission, dict)
    admission = cast(dict[str, object], admission)
    assert admission["rule_id"] == "japan.act46.act70.subject_crosswalk.v1"
    assert admission["replay_authorized"] is False
    crosswalk = admission["crosswalk"]
    assert isinstance(crosswalk, dict)
    assert cast(dict[str, object], crosswalk)["status"] == "consistent"
    join = admission["join"]
    assert isinstance(join, dict)
    assert cast(dict[str, object], join)["status"] == "joined"
    temporal_scope = payload["temporal_scope"]
    assert isinstance(temporal_scope, dict)
    assert cast(dict[str, object], temporal_scope)["status"] == "selected_admitted"


def test_japanese_insert_before_anchor_uses_typed_order() -> None:
    statute = _synthetic_statute()
    anchor = LegalAddress(
        path=(
            (IRNodeKind.CHAPTER.value, "1"),
            (IRNodeKind.SECTION.value, "5"),
            (IRNodeKind.SUBSECTION.value, "1"),
            (IRNodeKind.ITEM.value, "5"),
        )
    )
    operation = LegalOperation(
        op_id="jp-test:insert-before",
        sequence=0,
        action=StructuralAction.INSERT,
        target=LegalAddress(
            path=(
                (IRNodeKind.CHAPTER.value, "1"),
                (IRNodeKind.SECTION.value, "5"),
                (IRNodeKind.SUBSECTION.value, "1"),
                (IRNodeKind.ITEM.value, "4"),
            )
        ),
        anchor=anchor,
        insert_order=InsertOrder.BEFORE_ANCHOR,
        payload=IRNode(kind=IRNodeKind.ITEM, label="4", text="新しい項"),
    )
    replay = replay_japanese_operation(statute, operation, authorize=True)
    assert replay.applied
    items = replay.after.body.children[0].children[0].children[0].children
    assert [item.label for item in items] == ["4", "5"]
    assert items[0].text == "新しい項"


def test_japanese_insert_without_typed_order_is_blocked() -> None:
    statute = _synthetic_statute()
    anchor = LegalAddress(
        path=(
            (IRNodeKind.CHAPTER.value, "1"),
            (IRNodeKind.SECTION.value, "5"),
            (IRNodeKind.SUBSECTION.value, "1"),
            (IRNodeKind.ITEM.value, "5"),
        )
    )
    operation = LegalOperation(
        op_id="jp-test:insert-missing-order",
        sequence=0,
        action=StructuralAction.INSERT,
        target=LegalAddress(
            path=(
                (IRNodeKind.CHAPTER.value, "1"),
                (IRNodeKind.SECTION.value, "5"),
                (IRNodeKind.SUBSECTION.value, "1"),
                (IRNodeKind.ITEM.value, "4"),
            )
        ),
        anchor=anchor,
        payload=IRNode(kind=IRNodeKind.ITEM, label="4", text="新しい項"),
    )
    replay = replay_japanese_operation(statute, operation, authorize=True)
    assert not replay.applied
    assert replay.invariant_account is not None
    assert replay.invariant_account.recovery_reason_code == (
        "japan_replay_insert_order_missing"
    )
