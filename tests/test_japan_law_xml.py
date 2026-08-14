"""Japanese Law XML source parser witnesses and negative guards."""

from __future__ import annotations

import json
from argparse import Namespace

import pytest

from lawvm.tools.cli import _build_parser

from lawvm.japan import cli as japan_cli
from lawvm.japan.attachment_census import (
    JPAttachmentRoleCensus,
    build_japan_attachment_role_census,
)
from lawvm.japan.law_xml import (
    JP_XML_SCHEMA_TAGS,
    JapanXmlParseError,
    parse_japanese_law_xml,
)
from lawvm.japan.amendment_xml import (
    JPXmlAmendmentCandidate,
    parse_japanese_xml_amendments,
)
from lawvm.japan.models import JPRevisionId
from lawvm.japan.xml_role_census import build_japan_xml_role_census


_LAW_XML = """<?xml version="1.0" encoding="UTF-8"?>
<Law Era="Reiwa" Lang="ja" LawType="Act" Num="001" Year="06" PromulgateMonth="1" PromulgateDay="1">
  <LawNum>令和六年法律第一号</LawNum>
  <LawBody>
    <LawTitle>試験法</LawTitle>
    <MainProvision>
      <Article Num="1"><ArticleTitle>第一条</ArticleTitle><Paragraph Num="1"><Sentence Num="1">甲&amp;乙</Sentence></Paragraph></Article>
    </MainProvision>
    <SupplProvision AmendLawNum="令和六年法律第二号"><Article Num="1"><Sentence>附則</Sentence></Article></SupplProvision>
    <UnknownThing>保存すべき未知要素</UnknownThing>
  </LawBody>
</Law>
""".encode("utf-8")


def test_japanese_xml_preserves_structure_text_and_unknowns() -> None:
    revision = JPRevisionId.parse("401AC0000000001_20240101_000000000000000")
    document = parse_japanese_law_xml(
        _LAW_XML,
        law_id="401AC0000000001",
        revision_id=revision,
        source_locator="jp://law/401AC0000000001/revision/x.xml",
    )
    assert document.law_num == "令和六年法律第一号"
    assert document.title == "試験法"
    assert document.main_provision is not None
    article = document.main_provision.descendants("article")[0]
    assert article.label == "1"
    assert "甲&乙" in article.surface_text
    assert document.supplements[0].attributes_dict()["AmendLawNum"] == "令和六年法律第二号"
    assert any(obs.source_tag == "UnknownThing" for obs in document.observations)


def test_japanese_xml_rejects_wrong_root_with_excerpt() -> None:
    revision = JPRevisionId.parse("401AC0000000001_20240101_000000000000000")
    with pytest.raises(JapanXmlParseError) as caught:
        parse_japanese_law_xml(
            b"<NotLaw><x>bad</x></NotLaw>",
            law_id="401AC0000000001",
            revision_id=revision,
            source_locator="jp://bad.xml",
        )
    assert "expected 'Law'" in str(caught.value)
    assert caught.value.xml_excerpt


def test_xml_amendment_candidate_cannot_claim_replay_authority() -> None:
    with pytest.raises(ValueError, match="cannot authorize replay"):
        JPXmlAmendmentCandidate(
            candidate_id="candidate",
            source_locator="jp://source.xml",
            source_revision_id="401AC0000000001_20240101_000000000000000",
            source_law_id="401AC0000000001",
            source_path=(),
            source_tag="AmendProvision",
            source_role="amend_provision",
            target_work_text="試験法",
            payload_text="改正",
            sentence_count=1,
            action_family="structured_replace",
            replay_authorized=True,
        )


def test_attachment_role_census_cannot_claim_replay_authority() -> None:
    with pytest.raises(ValueError, match="cannot authorize replay"):
        JPAttachmentRoleCensus(
            scanned_member_count=0,
            role_counts=(),
            unresolved_members=(),
            scope_limit=None,
            omitted_member_count=0,
            residuals=(),
            replay_authorized=True,
        )


def test_observed_schema_roles_cover_table_and_old_style_structures() -> None:
    raw = """<Law><LawBody><MainProvision>
      <Article Num=\"1\"><SectionTitle>見出し</SectionTitle>
      <List><ListSentence>列挙</ListSentence></List>
      <Table><TableStructTitle>表</TableStructTitle><TableRow><Column>値</Column></TableRow></Table>
      <AppdxStyle><AppdxStyleTitle>様式</AppdxStyleTitle><StyleStruct><Style>書式</Style></StyleStruct></AppdxStyle>
      </Article></MainProvision></LawBody></Law>""".encode("utf-8")
    revision = JPRevisionId.parse("401AC0000000001_20240101_000000000000000")
    document = parse_japanese_law_xml(
        raw,
        law_id="401AC0000000001",
        revision_id=revision,
        source_locator="jp://schema-fixture.xml",
    )
    assert not document.observations
    assert {name for name, _count in document.tag_counts} >= {
        "List",
        "TableStructTitle",
        "AppdxStyleTitle",
    }


def test_role_map_is_complete_against_published_schema_inventory() -> None:
    import lawvm.japan.law_xml as law_xml

    assert len(JP_XML_SCHEMA_TAGS) == 134
    assert JP_XML_SCHEMA_TAGS <= set(law_xml._KNOWN_ROLES)
    document = parse_japanese_law_xml(
        b"<Law><LawBody><MainProvision><Article Num='1'>"
        b"<Paragraph Num='1'><Class><ClassTitle>C</ClassTitle>"
        b"<ClassSentence>S</ClassSentence></Class><Line>L</Line>"
        b"<StyleStruct><StyleStructTitle>T</StyleStructTitle></StyleStruct>"
        b"<SupplNote>N</SupplNote><TOCArticle Num='1'/></Paragraph>"
        b"</Article></MainProvision></LawBody></Law>",
        law_id="401AC0000000001",
        revision_id=JPRevisionId.parse("401AC0000000001_20240101_000000000000000"),
        source_locator="jp://schema-complete.xml",
    )
    assert document.schema_role_matrix.schema_unmapped_tags == ()
    assert document.schema_role_matrix.complete


def test_xml_amendment_containers_are_typed_observations_not_replay_authority() -> None:
    raw = """<Law><LawBody><MainProvision>
      <AmendProvision AmendLawNum='令和六年法律第二号'>
        <AmendProvisionSentence>第五条を改める。</AmendProvisionSentence>
      </AmendProvision>
      <NewProvision><Article Num='9'><Sentence>新設</Sentence></Article></NewProvision>
    </MainProvision></LawBody></Law>""".encode("utf-8")
    document = parse_japanese_law_xml(
        raw,
        law_id="401AC0000000001",
        revision_id=JPRevisionId.parse(
            "401AC0000000001_20240101_000000000000000"
        ),
        source_locator="jp://xml/amendments.xml",
    )
    result = parse_japanese_xml_amendments(document)

    assert not result.residuals
    assert result.coverage.is_partition()
    assert result.value.replay_authorized is False
    assert [candidate.action_family for candidate in result.value.candidates] == [
        "xml_amend_provision",
        "xml_new_provision",
    ]
    assert result.value.candidates[0].target_work_text == "令和六年法律第二号"
    assert all(not candidate.replay_authorized for candidate in result.value.candidates)
    assert result.evidence.witnesses


def test_xml_amendment_missing_payload_is_a_blocking_residual() -> None:
    document = parse_japanese_law_xml(
        b"<Law><LawBody><MainProvision><AmendProvision/></MainProvision></LawBody></Law>",
        law_id="401AC0000000001",
        revision_id=JPRevisionId.parse(
            "401AC0000000001_20240101_000000000000000"
        ),
        source_locator="jp://xml/amendment-missing.xml",
    )
    result = parse_japanese_xml_amendments(document)

    assert len(result.value.candidates) == 1
    assert result.coverage.residual == 1
    assert result.has_blocking_residual
    assert result.residuals[0].kind == "japan_xml_amendment_payload_missing"


def test_xml_role_census_accounts_scope_and_observed_tags() -> None:
    class Archive:
        def __init__(self) -> None:
            self.payloads = {
                "jp://law/401AC0000000001/revision/401AC0000000001_20240101_000000000000000.xml": _LAW_XML,
            }

        def locators(self, pattern: str = "%") -> list[str]:
            del pattern
            return list(self.payloads)

        def get(self, locator: str) -> bytes | None:
            return self.payloads.get(locator)

    census = build_japan_xml_role_census(Archive(), max_documents=1)
    assert census.scanned_document_count == 1
    assert census.parsed_document_count == 1
    assert census.omitted_document_count == 0
    assert "Article" in dict(census.tag_counts)
    assert census.schema_unmapped_tags == ()
    assert any(
        residual.kind == "japan_xml_census_unknown_tag"
        and residual.text == "UnknownThing"
        for residual in census.residuals
    )
    assert not census.complete


def test_xml_role_census_rejects_locator_revision_identity_drift() -> None:
    revision_id = "401AC0000000001_20240101_000000000000000"
    mismatched_locator = (
        "jp://law/999AC0000000999/revision/" + revision_id + ".xml"
    )

    class Archive:
        def locators(self, pattern: str = "%") -> list[str]:
            del pattern
            return [mismatched_locator]

        def get(self, locator: str) -> bytes | None:
            assert locator == mismatched_locator
            return _LAW_XML

    census = build_japan_xml_role_census(Archive())

    assert census.parsed_document_count == 0
    assert census.parse_failure_count == 0
    assert census.identity_mismatch_count == 1
    assert not census.complete
    residual = next(
        item
        for item in census.residuals
        if item.kind == "japan_xml_census_locator_identity_mismatch"
    )
    assert revision_id in residual.text
    assert "999AC0000000999" in residual.text


def test_xml_role_census_retains_multiple_law_body_as_blocking_residual() -> None:
    locator = (
        "jp://law/401AC0000000001/revision/"
        "401AC0000000001_20240101_000000000000000.xml"
    )
    expected_locator = locator
    raw = b"<Law><LawBody/><LawBody/></Law>"

    class Archive:
        def locators(self, pattern: str = "%") -> list[str]:
            del pattern
            return [locator]

        def get(self, locator: str) -> bytes | None:
            return raw if locator == expected_locator else None

    census = build_japan_xml_role_census(Archive())

    assert census.parsed_document_count == 1
    assert census.multiple_law_body_count == 1
    assert not census.complete
    assert any(
        item.kind == "japan_xml_census_multiple_law_body"
        for item in census.residuals
    )


def test_attachment_role_census_keeps_pdf_and_image_source_roles_separate() -> None:
    class Archive:
        def get(self, locator: str) -> bytes | None:
            del locator
            return None

        def locators(self, pattern: str = "%") -> list[str]:
            del pattern
            return [
                "jp://law/401AC0000000001/revision/r/attachment/%E6%A7%98%E5%BC%8F.pdf",
                "jp://law/401AC0000000001/revision/r/attachment/figure-1.jpg",
                "jp://law/401AC0000000001/revision/r/attachment/unknown.bin",
            ]

    census = build_japan_attachment_role_census(Archive())
    assert census.scanned_member_count == 3
    assert dict(census.role_counts)["form_pdf"] == 1
    assert dict(census.role_counts)["figure_image"] == 1
    assert census.unresolved_members
    assert any(
        residual.kind == "japan_attachment_source_missing"
        for residual in census.residuals
    )
    assert not census.replay_authorized
    assert not census.complete


def test_attachment_role_census_does_not_choose_between_conflicting_name_markers() -> None:
    locator = (
        "jp://law/401AC0000000001/revision/r/attachment/"
        "%E8%A1%A8%E6%A7%98%E5%BC%8F.pdf"
    )
    expected_locator = locator

    class Archive:
        def get(self, locator: str) -> bytes | None:
            assert locator == expected_locator
            return b"pdf-bytes"

        def locators(self, pattern: str = "%") -> list[str]:
            del pattern
            return [locator]

    census = build_japan_attachment_role_census(Archive())

    assert dict(census.role_counts)["ambiguous"] == 1
    assert census.unresolved_members == (locator,)
    assert census.residuals[0].kind == "japan_attachment_role_ambiguous"
    assert census.residuals[0].blocking
    assert not census.complete


def test_role_census_cli_parser_exposes_strict_gate() -> None:
    parser = _build_parser()

    xml_args = parser.parse_args(["japan", "xml-role-census", "--strict"])
    attachment_args = parser.parse_args(
        ["japan", "attachment-role-census", "--strict"]
    )

    assert xml_args.strict is True
    assert attachment_args.strict is True


def test_xml_role_census_cli_strict_gate_is_live_on_incomplete_projection(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    locator = (
        "jp://law/401AC0000000001/revision/"
        "401AC0000000001_20240101_000000000000000.xml"
    )
    expected_locator = locator

    class Archive:
        def get(self, locator: str) -> bytes | None:
            return _LAW_XML if locator == expected_locator else None

        def locators(self, pattern: str = "%") -> list[str]:
            del pattern
            return [locator]

        def close(self) -> None:
            return None

    monkeypatch.setattr(
        japan_cli, "open_japan_farchive", lambda *_args, **_kwargs: Archive()
    )

    output = tmp_path / "xml-census.json"
    with pytest.raises(SystemExit, match="1"):
        japan_cli.main(
            Namespace(
                japan_command="xml-role-census",
                dest=None,
                max_documents=None,
                strict=True,
                out=str(output),
            )
        )

    payload = json.loads(capsys.readouterr().out)
    assert payload["strict_profile"] == "japan.strict.v1"
    assert payload["strict_blocked"] is True
    assert payload["complete"] is False
    assert any(
        item["kind"] == "japan_xml_census_unknown_tag"
        for item in payload["residuals"]
    )
    saved = json.loads(output.read_bytes())
    assert saved["strict_profile"] == "japan.strict.v1"
    assert saved["strict_blocked"] is True


def test_attachment_role_census_cli_strict_gate_is_live_on_incomplete_projection(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    locator = "jp://law/401AC0000000001/revision/r/attachment/unknown.bin"
    expected_locator = locator

    class Archive:
        def get(self, locator: str) -> bytes | None:
            return b"bytes" if locator == expected_locator else None

        def locators(self, pattern: str = "%") -> list[str]:
            del pattern
            return [locator]

        def close(self) -> None:
            return None

    monkeypatch.setattr(
        japan_cli, "open_japan_farchive", lambda *_args, **_kwargs: Archive()
    )

    output = tmp_path / "attachment-census.json"
    with pytest.raises(SystemExit, match="1"):
        japan_cli.main(
            Namespace(
                japan_command="attachment-role-census",
                dest=None,
                max_members=None,
                strict=True,
                out=str(output),
            )
        )

    payload = json.loads(capsys.readouterr().out)
    assert payload["strict_profile"] == "japan.strict.v1"
    assert payload["strict_blocked"] is True
    assert payload["complete"] is False
    assert payload["unresolved_members"] == [locator]
    saved = json.loads(output.read_bytes())
    assert saved["strict_profile"] == "japan.strict.v1"
    assert saved["strict_blocked"] is True
