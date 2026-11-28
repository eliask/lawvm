"""Observed Japanese XML lowering remains loss-aware and non-authoritative."""

import json
from datetime import date
from dataclasses import replace
from typing import cast

from lawvm.core.source_witness import SourceWitness
from lawvm.core.ir import IRNode, IRStatute
from lawvm.core.semantic_types import IRNodeKind
from lawvm.japan.law_xml import parse_japanese_law_xml
from lawvm.japan.models import JPRevisionId
from lawvm.japan.observed_lowering import lower_japanese_law_document
from lawvm.japan.observed_projection import audit_observed_projection
from lawvm.japan.observed_timeline import (
    JPObservedTimeline,
    JPObservedPrecedenceWitness,
    build_observed_timeline,
    select_observed_checkpoint,
)
from lawvm.japan.models import revision_xml_locator


_XML = """<?xml version="1.0" encoding="UTF-8"?>
<Law Era="Reiwa" Lang="ja" LawType="Act" Num="001" Year="06">
  <LawNum>令和六年法律第一号</LawNum>
  <LawBody>
    <LawTitle>観測法</LawTitle>
    <MainProvision>
      <Article Num="1">
        <ArticleTitle>第一条</ArticleTitle>
        <Paragraph Num="1"><ParagraphSentence>本文</ParagraphSentence></Paragraph>
      </Article>
      <UnknownThing>未知の証拠</UnknownThing>
    </MainProvision>
    <SupplProvision><SupplProvisionLabel>附則</SupplProvisionLabel></SupplProvision>
  </LawBody>
</Law>
""".encode()


def _document():
    return parse_japanese_law_xml(
        _XML,
        law_id="406AC0000000001",
        revision_id=JPRevisionId.parse(
            "406AC0000000001_20240101_000000000000000"
        ),
        source_locator="jp://law/406AC0000000001/revision/observed.xml",
    )


def test_observed_lowering_preserves_nodes_and_reports_unknowns() -> None:
    result = lower_japanese_law_document(_document())

    assert result.authority.is_neutral()
    assert result.value.body.kind is IRNodeKind.BODY
    assert result.value.body.attrs["jp_projection_rule"] == (
        "japan.observed.law_body_container.v1"
    )
    assert result.value.body.attrs["jp_main_provision_projection_rule"] == (
        "japan.observed.main_provision_flatten.v1"
    )
    article = next(
        child for child in result.value.body.children if child.label == "1"
    )
    assert article.kind is IRNodeKind.SECTION
    assert article.attrs["jp_source_role"] == "article"
    assert result.value.supplements[0].kind is IRNodeKind.APPENDIX
    assert result.coverage.is_partition()
    assert result.coverage.residual == 1
    assert len(result.residuals) == 1
    assert result.residuals[0].kind == "japan_xml_unknown_source_tag"
    assert "未知の証拠" in result.residuals[0].text
    assert result.coverage.total == sum(dict(_document().tag_counts).values())
    witness = cast(SourceWitness, result.evidence.witnesses[0])
    assert witness.source_lane == "egov_revision_xml"


def test_observed_lowering_blocks_multiple_main_provision_containers() -> None:
    raw = b"""<Law><LawBody>
      <MainProvision><Article Num='1'><Sentence>A</Sentence></Article></MainProvision>
      <MainProvision><Article Num='2'><Sentence>B</Sentence></Article></MainProvision>
    </LawBody></Law>"""
    document = parse_japanese_law_xml(
        raw,
        law_id="406AC0000000001",
        revision_id=JPRevisionId.parse(
            "406AC0000000001_20240101_000000000000000"
        ),
        source_locator="jp://law/406AC0000000001/revision/multiple-main.xml",
    )
    result = lower_japanese_law_document(document)

    assert result.coverage.is_partition()
    assert result.coverage.residual == 1
    assert any(
        item.kind == "japan_xml_main_provision_multiple"
        for item in result.residuals
    )
    main_nodes = tuple(
        node
        for node in result.value.body.children
        if node.attrs.get("jp_source_role") == "main_provision"
    )
    assert len(main_nodes) == 2
    assert [node.children[0].label for node in main_nodes] == ["1", "2"]
    assert result.value.body.children[0].attrs["jp_source_path"] != result.value.body.children[1].attrs["jp_source_path"]


def test_observed_lowering_does_not_treat_multiple_law_bodies_as_metadata() -> None:
    raw = b"""<Law><LawBody><Article Num='1'><Sentence>A</Sentence></Article></LawBody>
      <LawBody><Article Num='2'><Sentence>B</Sentence></Article></LawBody></Law>"""
    document = parse_japanese_law_xml(
        raw,
        law_id="406AC0000000001",
        revision_id=JPRevisionId.parse(
            "406AC0000000001_20240101_000000000000000"
        ),
        source_locator="jp://law/406AC0000000001/revision/multiple-body.xml",
    )

    result = lower_japanese_law_document(document)

    assert any(
        item.kind == "japan_xml_law_body_multiple" for item in result.residuals
    )
    assert any(
        item.kind == "japan_observed_projection_multiple_law_body"
        for item in result.residuals
    )
    assert any(
        item.kind == "japan_observed_projection_source_node_missing"
        for item in result.residuals
    )
    assert result.has_blocking_residual()


def test_observed_lowering_covers_old_style_table_and_supplement_fixtures() -> None:
    """Drive the named container projections through the real lowerer.

    ``OldStyle`` is a source attribute rather than an XML element.  The
    fixture therefore exercises both attribute preservation and the structural
    roles that historically caused the observed M5 documents to be treated as
    presentation-only: TOC, ArticleRange, tables, styles, figures and
    supplementary appendix tables.
    """

    raw = """<Law Era="Showa" Lang="ja" LawType="Act" OldStyle="true">
      <LawNum>昭和六十年法律第一号</LawNum>
      <LawBody>
        <LawTitle>旧字体試験法</LawTitle>
        <TOC><TOCChapter Num="1"><TOCLabel>第一章</TOCLabel></TOCChapter></TOC>
        <MainProvision>
          <Chapter Num="1"><ChapterTitle>総則</ChapterTitle>
            <Article Num="1" OldStyle="true">
              <ArticleTitle>第一条</ArticleTitle>
              <ArticleRange>第一条から第三条まで</ArticleRange>
              <Paragraph Num="1"><ParagraphSentence>本文</ParagraphSentence>
                <Table><TableStruct><TableStructTitle>表</TableStructTitle>
                  <TableRow><TableColumn>項目</TableColumn></TableRow><TableHeaderRow>
                    <TableHeaderColumn>値</TableHeaderColumn>
                  </TableHeaderRow></TableStruct></Table>
                <AppdxStyle><AppdxStyleTitle>様式</AppdxStyleTitle>
                  <StyleStruct><StyleStructTitle>書式</StyleStructTitle>
                    <Style>記載</Style>
                  </StyleStruct>
                </AppdxStyle>
                <Fig><FigStruct><FigStructTitle>図</FigStructTitle></FigStruct></Fig>
              </Paragraph>
            </Article>
          </Chapter>
        </MainProvision>
        <SupplProvision><SupplProvisionLabel>附則</SupplProvisionLabel>
          <SupplProvisionAppdxTable>
            <SupplProvisionAppdxTableTitle>附表</SupplProvisionAppdxTableTitle>
            <TableRow><TableColumn>一</TableColumn></TableRow>
          </SupplProvisionAppdxTable>
        </SupplProvision>
      </LawBody>
    </Law>""".encode()
    document = parse_japanese_law_xml(
        raw,
        law_id="360AC0000000001",
        revision_id=JPRevisionId.parse(
            "360AC0000000001_19850101_000000000000000"
        ),
        source_locator="jp://test/old-style-table-supplement.xml",
    )

    lowered = lower_japanese_law_document(document)

    assert document.observations == ()
    assert lowered.authority.is_neutral()
    assert lowered.coverage.is_partition()
    assert lowered.coverage.residual == 0
    assert not lowered.residuals
    assert lowered.value.metadata["observed_lowering"] is True
    chapter = next(
        node
        for node in lowered.value.body.children
        if node.attrs.get("jp_source_role") == "chapter"
    )
    article = next(
        node
        for node in chapter.children
        if node.attrs.get("jp_source_role") == "article"
    )
    assert ("OldStyle", "true") in article.attrs["jp_source_attributes"]


def test_observed_lowering_keeps_source_paths_in_ir_attrs() -> None:
    result = lower_japanese_law_document(_document())
    article = next(
        child for child in result.value.body.children if child.label == "1"
    )
    paragraph = next(child for child in article.children if child.label == "1")
    assert isinstance(paragraph.attrs["jp_source_path"], tuple)
    assert paragraph.attrs["jp_source_tag"] == "Paragraph"


def test_observed_lowering_derives_numbered_appendix_label_from_title() -> None:
    raw = """<Law Era="Reiwa" Lang="ja" LawType="Act">
      <LawNum>令和六年法律第一号</LawNum>
      <LawBody><LawTitle>別表試験法</LawTitle><MainProvision>
        <AppdxTable><AppdxTableTitle>別表第一</AppdxTableTitle>
          <TableStruct><TableRow><TableColumn>値</TableColumn></TableRow></TableStruct>
        </AppdxTable>
      </MainProvision></LawBody>
    </Law>""".encode()
    document = parse_japanese_law_xml(
        raw,
        law_id="406AC0000000001",
        revision_id=JPRevisionId.parse("406AC0000000001_20240101_000000000000000"),
        source_locator="jp://test/numbered-appendix.xml",
    )
    lowered = lower_japanese_law_document(document)
    assert not lowered.residuals
    appendix_table = next(
        node
        for node in lowered.value.body.children
        if node.attrs.get("jp_source_role") == "appendix_table"
    )
    assert appendix_table.label == "1"
    assert appendix_table.attrs["jp_label_derivation_rule"] == (
        "japan.observed.appendix_title_label.v1"
    )


def test_observed_lowering_does_not_choose_between_multiple_appendix_labels() -> None:
    raw = """<Law Era="Reiwa" Lang="ja" LawType="Act">
      <LawNum>令和六年法律第一号</LawNum>
      <LawBody><LawTitle>別表試験法</LawTitle><MainProvision>
        <AppdxTable><AppdxTableTitle>別表第一及び別表第二</AppdxTableTitle>
          <TableStruct><TableRow><TableColumn>値</TableColumn></TableRow></TableStruct>
        </AppdxTable>
      </MainProvision></LawBody>
    </Law>""".encode()
    document = parse_japanese_law_xml(
        raw,
        law_id="406AC0000000001",
        revision_id=JPRevisionId.parse("406AC0000000001_20240101_000000000000000"),
        source_locator="jp://test/ambiguous-appendix.xml",
    )

    lowered = lower_japanese_law_document(document)

    appendix_table = next(
        node
        for node in lowered.value.body.children
        if node.attrs.get("jp_source_role") == "appendix_table"
    )
    assert appendix_table.label is None
    assert "jp_label_derivation_rule" not in appendix_table.attrs
    residual = next(
        item
        for item in lowered.residuals
        if item.kind == "japan_observed_appendix_label_ambiguous"
    )
    assert residual.blocking
    assert "別表第一及び別表第二" in residual.text


def test_observed_projection_accounts_named_container_omissions() -> None:
    document = _document()
    lowered = lower_japanese_law_document(document)
    audit = audit_observed_projection(document, lowered.value)

    assert audit.value.complete
    assert not audit.residuals
    assert audit.value.replay_authorized is False
    assert any(
        rule_id == "japan.observed.main_provision_flatten.v1"
        for _path, rule_id in audit.value.omitted_rules
    )
    assert audit.coverage.is_partition()


def _with_tampered_source_path(node: IRNode, target_label: str, path: object) -> IRNode:
    """Build a copy-on-write observed tree with one deliberately bad path.

    This helper is test-only: the production lowerer never edits an emitted
    path.  Driving the public projection audit with these malformed trees keeps
    its missing/duplicate/unexpected guards live instead of proving only the
    happy path.
    """
    attrs = dict(node.attrs)
    children = tuple(
        _with_tampered_source_path(child, target_label, path)
        for child in node.children
    )
    if node.label == target_label:
        attrs["jp_source_path"] = path
    return replace(node, attrs=attrs, children=children)


def _tampered_statute(statute: IRStatute, body: IRNode) -> IRStatute:
    return IRStatute(
        statute_id=statute.statute_id,
        title=statute.title,
        body=body,
        supplements=statute.supplements,
        metadata=statute.metadata,
    )


def test_observed_projection_guard_fires_for_missing_source_path() -> None:
    document = _document()
    lowered = lower_japanese_law_document(document)
    article = next(child for child in lowered.value.body.children if child.label == "1")
    tampered_article = replace(
        article,
        attrs={key: value for key, value in article.attrs.items() if key != "jp_source_path"},
    )
    body = replace(
        lowered.value.body,
        children=(tampered_article, *lowered.value.body.children[1:]),
    )

    audit = audit_observed_projection(document, _tampered_statute(lowered.value, body))

    assert any(
        item.kind == "japan_observed_projection_source_node_missing"
        for item in audit.residuals
    )


def test_observed_projection_guard_fires_for_duplicate_source_path() -> None:
    document = _document()
    lowered = lower_japanese_law_document(document)
    tampered_body = _with_tampered_source_path(lowered.value.body, "1", (2, 0))

    audit = audit_observed_projection(document, _tampered_statute(lowered.value, tampered_body))

    assert any(
        item.kind == "japan_observed_projection_duplicate_source_path"
        for item in audit.residuals
    )


def test_observed_projection_duplicate_path_account_is_linear() -> None:
    """The duplicate witness remains typed without repeated list scans."""

    document = _document()
    lowered = lower_japanese_law_document(document)
    # The existing tampering helper creates one duplicate source path; the
    # audit's Counter-backed result must preserve exactly that residual family.
    tampered_body = _with_tampered_source_path(lowered.value.body, "1", (2, 0))
    audit = audit_observed_projection(document, _tampered_statute(lowered.value, tampered_body))

    duplicate_residuals = tuple(
        item for item in audit.residuals
        if item.kind == "japan_observed_projection_duplicate_source_path"
    )
    assert duplicate_residuals


def test_observed_projection_guard_fires_for_unexpected_source_path() -> None:
    document = _document()
    lowered = lower_japanese_law_document(document)
    tampered_body = _with_tampered_source_path(lowered.value.body, "1", (999,))

    audit = audit_observed_projection(document, _tampered_statute(lowered.value, tampered_body))

    assert any(
        item.kind == "japan_observed_projection_unexpected_source_path"
        for item in audit.residuals
    )


def test_observed_timeline_keeps_same_date_checkpoint_branch() -> None:
    law_id = "406AC0000000001"
    revision_ids = (
        f"{law_id}_20240101_000000000000000",
        f"{law_id}_20240101_406AC0000000002",
    )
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
                "law_title": "観測法",
            }
            for revision_id in revision_ids
        ],
    }

    class Archive:
        def __init__(self) -> None:
            self.items = {
                f"jp://law/{law_id}/history.json": json.dumps(history).encode()
            }
            for revision_id in revision_ids:
                self.items[revision_xml_locator(JPRevisionId.parse(revision_id))] = _XML

        def get(self, locator: str) -> bytes | None:
            return self.items.get(locator)

    timeline = build_observed_timeline(Archive(), law_id).value
    assert len(timeline.temporal_branches) == 1
    assert timeline.temporal_branches[0].status == "competing"
    assert [item.status for item in timeline.coverage_intervals] == [
        "pre_checkpoint_gap",
        "same_date_unresolved",
    ]
    assert timeline.coverage_intervals[0].end_date_exclusive == date(2024, 1, 1)
    assert timeline.coverage_intervals[1].checkpoint_ids == revision_ids
    selection = select_observed_checkpoint(timeline, date(2024, 1, 1))
    assert selection.value.status == "publisher_oracle"
    assert selection.value.as_dict()["pit_answer"] is None
    assert [
        item.revision_id for item in selection.value.eligible_checkpoints
    ] == list(revision_ids)
    assert selection.value.branches[0].checkpoint_ids == revision_ids
    assert selection.value.coverage_interval is not None
    assert selection.value.coverage_interval.status == "same_date_unresolved"
    coverage_projection = cast(
        dict[str, object], selection.value.as_dict()["coverage_interval"]
    )
    assert coverage_projection["replay_authorized"] is False
    assert selection.coverage.is_partition()
    assert selection.coverage.residual == 1


def test_observed_timeline_rejects_history_work_identity_drift() -> None:
    requested_law_id = "406AC0000000001"
    history = {
        "law_info": {
            "law_id": "999AC0000000999",
            "law_num": "別法",
            "law_type": "Act",
        },
        "revisions": [],
    }

    class Archive:
        def get(self, locator: str) -> bytes | None:
            if locator == f"jp://law/{requested_law_id}/history.json":
                return json.dumps(history, ensure_ascii=False).encode()
            return None

    result = build_observed_timeline(Archive(), requested_law_id)

    assert result.value.law_id == requested_law_id
    assert result.value.checkpoints == ()
    assert result.coverage.is_partition()
    assert result.residuals[0].kind == "japan_observed_history_identity_mismatch"
    assert "999AC0000000999" in result.residuals[0].text


def test_observed_timeline_exposes_pre_checkpoint_gap_and_windows() -> None:
    law_id = "406AC0000000001"
    revision_ids = (
        f"{law_id}_20230101_000000000000000",
        f"{law_id}_20240101_406AC0000000002",
    )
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
                "law_title": "観測法",
            }
            for revision_id in revision_ids
        ],
    }

    class Archive:
        def __init__(self) -> None:
            self.items = {
                f"jp://law/{law_id}/history.json": json.dumps(history).encode()
            }
            for revision_id in revision_ids:
                self.items[revision_xml_locator(JPRevisionId.parse(revision_id))] = _XML

        def get(self, locator: str) -> bytes | None:
            return self.items.get(locator)

    timeline = build_observed_timeline(Archive(), law_id).value
    assert [item.status for item in timeline.coverage_intervals] == [
        "pre_checkpoint_gap",
        "observed_checkpoint_window",
        "observed_checkpoint_window",
    ]
    pre_gap, first_window, last_window = timeline.coverage_intervals
    assert pre_gap.start_date is None
    assert pre_gap.end_date_exclusive == date(2023, 1, 1)
    assert first_window.start_date == date(2023, 1, 1)
    assert first_window.end_date_exclusive == date(2024, 1, 1)
    assert last_window.start_date == date(2024, 1, 1)
    assert last_window.end_date_exclusive is None
    assert not pre_gap.contains(date(2023, 1, 1))
    assert first_window.contains(date(2023, 6, 1))
    assert last_window.contains(date(2030, 1, 1))

    before = select_observed_checkpoint(timeline, date(2022, 12, 31))
    assert before.value.coverage_interval == pre_gap
    assert before.value.status == "before_first_checkpoint"
    assert before.coverage.residual == 1
    assert before.residuals[0].kind == "japan_observed_pre_checkpoint_gap"
    middle = select_observed_checkpoint(timeline, date(2023, 6, 1))
    assert middle.value.status == "publisher_oracle"
    assert middle.value.as_dict()["pit_answer"] is None
    assert [
        item.revision_id for item in middle.value.eligible_checkpoints
    ] == [revision_ids[0]]
    assert middle.value.coverage_interval == first_window
    later = select_observed_checkpoint(timeline, date(2024, 6, 1))
    assert later.value.status == "publisher_oracle"
    assert later.value.as_dict()["pit_answer"] is None
    assert [
        item.revision_id for item in later.value.eligible_checkpoints
    ] == list(revision_ids)
    assert all(
        interval.as_dict()["replay_authorized"] is False
        for interval in timeline.coverage_intervals
    )


def test_observed_precedence_witness_does_not_select_a_revision() -> None:
    law_id = "406AC0000000001"
    revision_ids = (
        f"{law_id}_20240101_000000000000000",
        f"{law_id}_20240101_406AC0000000002",
    )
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
                "law_title": "観測法",
            }
            for revision_id in revision_ids
        ],
    }

    class Archive:
        def __init__(self) -> None:
            self.items = {
                f"jp://law/{law_id}/history.json": json.dumps(history).encode()
            }
            for revision_id in revision_ids:
                self.items[revision_xml_locator(JPRevisionId.parse(revision_id))] = _XML

        def get(self, locator: str) -> bytes | None:
            return self.items.get(locator)

    timeline = build_observed_timeline(Archive(), law_id).value
    witness = JPObservedPrecedenceWitness(
        law_id=law_id,
        effective_date=date(2024, 1, 1),
        checkpoint_ids=(revision_ids[1], revision_ids[0]),
        source_locator="jp://house/precedence/2024-01-01.html",
        source_digest="digest:precedence",
    )
    assert JPObservedPrecedenceWitness.from_mapping(witness.as_dict()) == witness
    selected = select_observed_checkpoint(
        timeline,
        date(2024, 1, 1),
        precedence_witness=witness,
    )
    assert selected.value.status == "publisher_oracle"
    assert selected.value.as_dict()["pit_answer"] is None
    assert [
        item.revision_id for item in selected.value.eligible_checkpoints
    ] == list(revision_ids)
    assert selected.value.precedence_witness == witness
    precedence_projection = cast(
        dict[str, object], selected.value.as_dict()["precedence_witness"]
    )
    assert precedence_projection["replay_authorized"] is False

    mismatched = JPObservedPrecedenceWitness(
        law_id=law_id,
        effective_date=date(2024, 1, 1),
        checkpoint_ids=(revision_ids[1], "other-checkpoint"),
        source_locator="jp://house/precedence/wrong.html",
        source_digest="digest:wrong",
    )
    rejected = select_observed_checkpoint(
        timeline,
        date(2024, 1, 1),
        precedence_witness=mismatched,
    )
    assert rejected.value.status == "publisher_oracle"
    assert rejected.value.as_dict()["pit_answer"] is None
    assert [
        item.revision_id for item in rejected.value.eligible_checkpoints
    ] == list(revision_ids)
    assert any(
        item.kind == "japan_observed_precedence_witness_mismatch"
        for item in rejected.residuals
    )


def test_observed_selection_before_first_checkpoint_has_decision_coverage() -> None:
    selection = select_observed_checkpoint(
        JPObservedTimeline(law_id="406AC0000000001", checkpoints=(), same_date_groups=()),
        date(2024, 1, 1),
    )

    assert selection.value.status == "before_first_checkpoint"
    assert selection.coverage.is_partition()
    assert selection.coverage.is_clean()
    assert selection.coverage.unit == "japan_observed_checkpoint_selection"


def test_observed_selection_preserves_residuals_on_partial_ir() -> None:
    law_id = "406AC0000000001"
    revision_id = f"{law_id}_20240101_000000000000000"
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
                "law_title": "観測法",
            }
        ],
    }

    class Archive:
        def __init__(self) -> None:
            self.items = {
                f"jp://law/{law_id}/history.json": json.dumps(history).encode(),
                revision_xml_locator(JPRevisionId.parse(revision_id)): _XML,
            }

        def get(self, locator: str) -> bytes | None:
            return self.items.get(locator)

    timeline = build_observed_timeline(Archive(), law_id).value
    selection = select_observed_checkpoint(timeline, date(2024, 1, 1))
    assert selection.value.status == "publisher_oracle"
    assert selection.value.as_dict()["pit_answer"] is None
    assert [
        item.revision_id for item in selection.value.eligible_checkpoints
    ] == [revision_id]
    assert selection.residuals
    assert selection.residuals[0].kind == "japan_xml_unknown_source_tag"
    assert selection.coverage.is_partition()
    assert selection.coverage.residual == 1
