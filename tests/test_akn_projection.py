"""End-to-end AKN source and point-in-time projection tests."""

from pathlib import Path
from typing import Any, Callable, cast

import httpx
import lxml.etree as etree
import pytest

from lawvm.api.app import create_app
from lawvm.api.profiles import adapter_for
from lawvm.api.sdk import RemoteService
from lawvm.api.service import LocalService, LocalServiceConfig, SourceDocumentReader
from lawvm.core.akn_projection import (
    AKN_CANONICAL_PROFILE,
    AKN_CANONICAL_PROFILE_URI,
    AKN_DISPLAY_FI_PROFILE,
    AKN_DISPLAY_FI_PROFILE_URI,
    AKN_DISPLAY_SV_PROFILE,
    AKN_DISPLAY_SV_PROFILE_URI,
    AKN_NS,
    AKN_SOURCE_PROFILE,
    LAWVM_AKN_NS,
    AknDocumentMetadata,
    AknLifecycleEvent,
    AknProjectionDiagnostic,
    AknProjectionResult,
    project_akn_statute,
)
from lawvm.core.ir import IRNode, IRStatute, LegalAddress, ProvisionTimeline, ProvisionVersion
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.xml_parse import parse_corpus_xml
from tests.api_support import make_transition_dir, serve_app

def _akn_find(root: etree._Element, xpath: str) -> etree._Element:
    found = root.find(xpath)
    assert found is not None
    return found

def _body(text: str, *, eid: str = "sec_1") -> IRNode:
    return IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.SECTION,
                label="1",
                attrs={"eId": eid},
                children=(
                    IRNode(kind=IRNodeKind.HEADING, text="Soveltamisala"),
                    IRNode(
                        kind=IRNodeKind.SUBSECTION,
                        label="1",
                        attrs={"eId": f"{eid}__subsec_1"},
                        children=(
                            IRNode(
                                kind=IRNodeKind.CONTENT,
                                children=(IRNode(kind=IRNodeKind.P, text=text),),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )


def test_akn_projection_account_carriers_use_non_positional_semantic_waist() -> None:
    """Projection/evidence carriers cannot silently acquire positional slots."""
    assert not hasattr(AknProjectionDiagnostic, "__match_args__")
    assert not hasattr(AknProjectionResult, "__match_args__")
    diagnostic_ctor = cast(Callable[..., object], AknProjectionDiagnostic)
    result_ctor = cast(Callable[..., object], AknProjectionResult)
    with pytest.raises(TypeError):
        diagnostic_ctor("AKN.TEST", "meta", "detail")
    with pytest.raises(TypeError):
        result_ctor(
            b"<xml />",
            AKN_CANONICAL_PROFILE,
            AKN_CANONICAL_PROFILE_URI,
            "source",
            "9/2023",
            "fi",
            None,
            "complete",
            (),
            "digest",
        )


def test_core_source_and_pit_projection_have_distinct_akn_versions() -> None:
    source = project_akn_statute(
        IRStatute(statute_id="9/2023", title="Test law", body=_body("old")),
        metadata=AknDocumentMetadata(date_issued="2023-01-01", date_published="2023-01-02"),
        kind="source",
    )
    pit = project_akn_statute(
        IRStatute(statute_id="9/2023", title="Test law", body=_body("new")),
        metadata=AknDocumentMetadata(date_issued="2023-01-01", date_published="2023-01-02"),
        kind="pit",
        as_of="2024-01-01",
        lifecycle=(AknLifecycleEvent(date="2023-01-01", source_id="9/2023", event_type="generation"),),
    )

    source_root = etree.fromstring(source.xml)
    pit_root = etree.fromstring(pit.xml)
    assert source_root.tag == f"{{{AKN_NS}}}akomaNtoso"
    assert pit_root.tag == f"{{{AKN_NS}}}akomaNtoso"
    assert _akn_find(source_root, ".//{%s}act" % AKN_NS).get("contains") == "originalVersion"
    assert _akn_find(pit_root, ".//{%s}act" % AKN_NS).get("contains") == "singleVersion"
    assert _akn_find(pit_root, ".//{%s}projection" % LAWVM_AKN_NS).get("kind") == "pit"
    assert _akn_find(pit_root, ".//{%s}projection/{%s}queryType" % (LAWVM_AKN_NS, LAWVM_AKN_NS)).text == "governing"
    assert (_akn_find(pit_root, ".//{%s}lifecycle/{%s}eventRef" % (AKN_NS, AKN_NS)).get("source") or "").startswith(
        "#source_9_2023_"
    )
    assert _akn_find(pit_root, ".//{%s}docTitle" % AKN_NS).text == "Test law"
    assert "new" in "".join(map(str, pit_root.itertext()))
    assert source.content_sha256 != pit.content_sha256
    assert source.status == "complete"
    assert pit.status == "complete"


def test_generated_number_is_projection_only_and_language_aware() -> None:
    body = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="3",
                attrs={"eId": "ch_3"},
                children=(IRNode(kind=IRNodeKind.SECTION, label="1", attrs={"eId": "sec_1"}),),
            ),
        ),
    )
    statute = IRStatute(statute_id="9/2023", title="Test law", body=body)

    fi = project_akn_statute(
        statute,
        metadata=AknDocumentMetadata(language="fi"),
        profile=AKN_DISPLAY_FI_PROFILE,
        profile_uri=AKN_DISPLAY_FI_PROFILE_URI,
    )
    sv = project_akn_statute(
        statute,
        metadata=AknDocumentMetadata(language="sv"),
        profile=AKN_DISPLAY_SV_PROFILE,
        profile_uri=AKN_DISPLAY_SV_PROFILE_URI,
    )

    fi_root = etree.fromstring(fi.xml)
    sv_root = etree.fromstring(sv.xml)
    assert _akn_find(fi_root, ".//{%s}chapter/{%s}num" % (AKN_NS, AKN_NS)).text == "3 luku"
    assert _akn_find(sv_root, ".//{%s}chapter/{%s}num" % (AKN_NS, AKN_NS)).text == "3 kap."
    assert not any(d.code == "AKN.NUM_GENERATED_FROM_LABEL" for d in fi.diagnostics)
    assert not any(d.code == "AKN.NUM_GENERATED_FROM_LABEL" for d in sv.diagnostics)
    assert not any(child.kind is IRNodeKind.NUM for child in body.children[0].children)


def test_unknown_generated_number_style_does_not_guess_a_language_suffix() -> None:
    result = project_akn_statute(
        IRStatute(
            statute_id="9/2023",
            title="Test law",
            body=IRNode(
                kind=IRNodeKind.BODY,
                children=(IRNode(kind=IRNodeKind.CHAPTER, label="3"),),
            ),
        ),
        metadata=AknDocumentMetadata(language="und"),
        profile=AKN_DISPLAY_FI_PROFILE,
        profile_uri=AKN_DISPLAY_FI_PROFILE_URI,
    )
    root = etree.fromstring(result.xml)
    assert _akn_find(root, ".//{%s}chapter/{%s}num" % (AKN_NS, AKN_NS)).text == "3"
    assert any(d.code == "AKN.NUM_STYLE_UNMAPPED" for d in result.diagnostics)


def test_explicit_canonical_profile_uses_bare_machine_numbering() -> None:
    result = project_akn_statute(
        IRStatute(
            statute_id="9/2023",
            title="Test law",
            body=IRNode(
                kind=IRNodeKind.BODY,
                children=(IRNode(kind=IRNodeKind.CHAPTER, label="3"),),
            ),
        ),
        metadata=AknDocumentMetadata(language="fi"),
        profile=AKN_CANONICAL_PROFILE,
        profile_uri=AKN_CANONICAL_PROFILE_URI,
    )
    root = etree.fromstring(result.xml)
    assert _akn_find(root, ".//{%s}chapter/{%s}num" % (AKN_NS, AKN_NS)).text == "3"
    assert not any(d.code == "AKN.NUM_STYLE_UNMAPPED" for d in result.diagnostics)


def test_lawvm_source_profile_cannot_be_used_for_pit_state() -> None:
    with pytest.raises(ValueError, match="source-expression profile"):
        project_akn_statute(
            IRStatute(
                statute_id="9/2023",
                title="Test law",
                body=IRNode(
                    kind=IRNodeKind.BODY,
                    children=(IRNode(kind=IRNodeKind.CHAPTER, label="3"),),
                ),
            ),
            kind="pit",
            as_of="2024-01-01",
            profile=AKN_SOURCE_PROFILE,
        )


def test_canonical_projection_replaces_source_num_and_eid_realizations() -> None:
    result = project_akn_statute(
        IRStatute(
            statute_id="9/2023",
            title="Test law",
            body=IRNode(
                kind=IRNodeKind.BODY,
                children=(
                    IRNode(
                        kind=IRNodeKind.CHAPTER,
                        label="3",
                        attrs={"eId": "publisher_chapter_name"},
                        children=(
                            IRNode(kind=IRNodeKind.NUM, text="THREE LUKU."),
                            IRNode(
                                kind=IRNodeKind.SECTION,
                                label="1",
                                attrs={"eId": "publisher_section_name"},
                                children=(IRNode(kind=IRNodeKind.NUM, text="1 §"),),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        metadata=AknDocumentMetadata(language="fi"),
    )
    root = etree.fromstring(result.xml)
    chapter = _akn_find(root, ".//{%s}chapter" % AKN_NS)
    section = _akn_find(root, ".//{%s}section" % AKN_NS)
    assert chapter.get("eId") == "chapter_3"
    assert section.get("eId") == "chapter_3__section_1"
    chapter_num = chapter.find(f"{{{AKN_NS}}}num")
    section_num = section.find(f"{{{AKN_NS}}}num")
    assert chapter_num is not None
    assert section_num is not None
    assert chapter_num.text == "3"
    assert section_num.text == "1"
    assert "THREE LUKU." not in result.xml.decode()
    assert "publisher_" not in result.xml.decode()


def test_missing_required_canonical_label_blocks_projection() -> None:
    result = project_akn_statute(
        IRStatute(
            statute_id="9/2023",
            title="Test law",
            body=IRNode(
                kind=IRNodeKind.BODY,
                children=(IRNode(kind=IRNodeKind.SECTION, text="unowned"),),
            ),
        ),
        metadata=AknDocumentMetadata(language="fi"),
    )
    assert result.status == "qualified"
    assert any(d.code == "AKN.MISSING_CANONICAL_LABEL" and d.blocking for d in result.diagnostics)


def test_unknown_ir_kind_is_retained_as_a_qualified_projection_residual() -> None:
    result = project_akn_statute(
        IRStatute(
            statute_id="9/2023",
            title="Test law",
            body=IRNode(
                kind=IRNodeKind.BODY,
                children=(IRNode(kind=cast(Any, "future-kind"), text="keep me"),),
            ),
        )
    )
    root = etree.fromstring(result.xml)
    assert result.status == "qualified"
    assert any(d.code == "AKN.UNKNOWN_IR_KIND" and d.blocking for d in result.diagnostics)
    assert _akn_find(root, ".//{%s}hcontainer" % AKN_NS).get("name") == "lawvm-future_kind"
    assert "keep me" in "".join(map(str, root.itertext()))


def test_all_diagnostic_mode_emits_structured_findings_and_xml_comments() -> None:
    result = project_akn_statute(
        IRStatute(
            statute_id="9/2023",
            title="Test law",
            body=IRNode(
                kind=IRNodeKind.BODY,
                children=(IRNode(kind=cast(Any, "future-kind"), text="keep me"),),
            ),
        ),
        diagnostic_mode="all",
    )
    root = etree.fromstring(result.xml)
    projection = _akn_find(root, ".//{%s}projection" % LAWVM_AKN_NS)
    comments = cast(list[etree._Element], root.xpath("//comment()"))
    assert result.diagnostic_mode == "all"
    assert projection.get("diagnostics") == "all"
    assert len(comments) == result.diagnostic_count()
    assert all("lawvm diagnostic" in (comment.text or "") for comment in comments)
    diagnostic_nodes = projection.findall(f"{{{LAWVM_AKN_NS}}}diagnostic")
    assert len(diagnostic_nodes) == result.diagnostic_count()
    assert {node.get("severity") for node in diagnostic_nodes} == {"warning", "error"}
    assert all("--" not in (comment.text or "") for comment in comments)


def test_unmapped_ir_attributes_are_accounted_for_in_projection_diagnostics() -> None:
    result = project_akn_statute(
        IRStatute(
            statute_id="9/2023",
            title="Test law",
            body=IRNode(
                kind=IRNodeKind.BODY,
                children=(
                    IRNode(
                        kind=IRNodeKind.SECTION,
                        label="1",
                        attrs={"lawvm_replay_marker": "1", "future_attr": "x"},
                    ),
                ),
            ),
        )
    )
    assert any(d.code == "AKN.IR_ATTRIBUTE_WITNESS_ONLY" and not d.blocking for d in result.diagnostics)
    assert any(d.code == "AKN.UNMAPPED_IR_ATTRIBUTE" and d.blocking for d in result.diagnostics)
    assert result.status == "qualified"


def test_duplicate_eids_are_repaired_until_the_projected_ids_are_unique() -> None:
    duplicate = IRNode(kind=IRNodeKind.SECTION, label="1", attrs={"eId": "sec_1"})
    result = project_akn_statute(
        IRStatute(
            statute_id="9/2023",
            title="Test law",
            body=IRNode(kind=IRNodeKind.BODY, children=(duplicate, duplicate, duplicate)),
        )
    )
    root = etree.fromstring(result.xml)
    eids = [node.get("eId") for node in root.findall(f".//{{{AKN_NS}}}section")]
    assert len(eids) == len(set(eids)) == 3
    assert eids == ["section_1", "section_1__2", "section_1__3"]
    assert sum(d.code == "AKN.DUPLICATE_EID_REPAIRED" for d in result.diagnostics) == 2


def _synthetic_source_reader() -> SourceDocumentReader:
    xml = (
        '<?xml version="1.0"?>'
        '<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
        "<act><meta><identification><FRBRWork>"
        '<FRBRdate date="2023-01-05" name="dateIssued"/>'
        '<FRBRdate date="2023-01-12" name="datePublished"/>'
        "</FRBRWork></identification></meta>"
        '<body><section eId="sec_1"><num>1 §</num><heading>Soveltamisala</heading>'
        '<subsection eId="sec_1__subsec_1"><num>1</num><content><p>Source text</p></content>'
        "</subsection></section></body></act></akomaNtoso>"
    ).encode()

    def read(locator: str) -> bytes | None:
        return xml if locator.endswith("/fin/main.xml") else None

    return SourceDocumentReader(adapter_for("fi"), locator_reader=read, archive_locators=lambda _prefix: [])


def test_local_service_source_akn_projection_uses_parsed_source_ir(tmp_path: Path) -> None:
    service = LocalService(
        LocalServiceConfig(transition_dir=make_transition_dir(tmp_path)),
        source_reader=_synthetic_source_reader(),
    )
    result = service.akn_document("9/2023", jurisdiction="fi", language="fi")
    root = etree.fromstring(result.xml)
    assert result.kind == "source"
    assert _akn_find(root, ".//{%s}section" % AKN_NS).get("eId") == "section_1"
    assert "Source text" in "".join(map(str, root.itertext()))
    assert _akn_find(root, ".//{%s}projection" % LAWVM_AKN_NS).get("kind") == "source"


def test_local_service_source_xml_returns_lawvm_source_projection(tmp_path: Path) -> None:
    service = LocalService(
        LocalServiceConfig(transition_dir=make_transition_dir(tmp_path)),
        source_reader=_synthetic_source_reader(),
    )
    source = service.source_xml("9/2023", jurisdiction="fi", language="fi")
    assert source.startswith(b"<?xml")
    assert b'eId="section_1"' in source
    assert b"<num>1 \xc2\xa7</num>" in source
    assert b'eId="sec_1"' not in source


def test_api_source_xml_parse_preserves_unresolved_entities() -> None:
    payload = (
        b'<!DOCTYPE law [<!ENTITY marker "should-not-expand">]>'
        b'<akomaNtoso><body><section eId="s1"><num>1</num>'
        b'<content>&marker;</content></section></body></akomaNtoso>'
    )
    root = parse_corpus_xml(payload)
    content = root.find(".//{*}content")
    assert content is not None
    assert content.text is None
    assert len(content) == 1
    parsed = adapter_for("fi").parse_document(payload, "fi")
    assert parsed.children[0].children[-1].text == "&marker;"


def test_local_service_raw_source_xml_is_explicitly_source_evidence(tmp_path: Path) -> None:
    service = LocalService(
        LocalServiceConfig(transition_dir=make_transition_dir(tmp_path)),
        source_reader=_synthetic_source_reader(),
    )
    source = service.raw_source_xml("9/2023", jurisdiction="fi", language="fi")
    assert source.startswith(b"<?xml")
    assert b'<section eId="sec_1">' in source
    assert b"<num>1 \xc2\xa7</num>" in source


def test_local_service_source_akn_is_lawvm_source_projection(tmp_path: Path) -> None:
    service = LocalService(
        LocalServiceConfig(transition_dir=make_transition_dir(tmp_path)),
        source_reader=_synthetic_source_reader(),
    )
    result = service.source_akn("9/2023", jurisdiction="fi", language="fi")
    root = etree.fromstring(result.xml)
    assert result.profile == "lawvm.source"
    assert result.profile_uri.endswith("/lawvm.source")
    assert _akn_find(root, ".//{%s}section" % AKN_NS).get("eId") == "section_1"
    assert _akn_find(root, ".//{%s}section/{%s}num" % (AKN_NS, AKN_NS)).text == "1 §"


def test_local_service_pit_akn_projection_materializes_runtime(monkeypatch, tmp_path: Path) -> None:
    address = LegalAddress(path=(("section", "1"),))
    base = IRStatute(statute_id="2023/9", title="Test law", body=_body("old"))
    replacement = _body("new").children[0]
    timeline = ProvisionTimeline(
        address=address,
        versions=(
            ProvisionVersion(effective="2023-01-01", content=base.body.children[0]),
            ProvisionVersion(effective="2024-01-01", content=replacement),
        ),
    )

    class Runtime:
        pass

    runtime: Any = Runtime()
    runtime.timelines = {address: timeline}
    runtime.migration_events = ()
    runtime.base = base
    runtime.absence_admission_context = None
    monkeypatch.setattr("lawvm.provision_state.compile_provision_state_runtime", lambda *, statute_id: runtime)
    service = LocalService(
        LocalServiceConfig(transition_dir=make_transition_dir(tmp_path)),
        source_reader=_synthetic_source_reader(),
    )
    result = service.akn_document("9/2023", jurisdiction="fi", language="fi", as_of="2024-01-01")
    root = etree.fromstring(result.xml)
    assert result.kind == "pit"
    assert result.as_of == "2024-01-01"
    assert _akn_find(root, ".//{%s}act" % AKN_NS).get("contains") == "singleVersion"
    assert _akn_find(root, ".//{%s}statuteId" % LAWVM_AKN_NS).text == "9/2023"
    assert "new" in "".join(map(str, root.itertext()))
    assert result.status == "qualified"
    assert any(d.code == "AKN.LIFECYCLE_UNSOURCED_VERSION" for d in result.diagnostics)
    assert (
        _akn_find(root, ".//{%s}diagnostic[@code='AKN.LIFECYCLE_UNSOURCED_VERSION']" % LAWVM_AKN_NS).get("blocking")
        == "true"
    )


def test_http_content_negotiation_serves_source_and_pit_akn(monkeypatch, tmp_path: Path) -> None:
    address = LegalAddress(path=(("section", "1"),))
    base = IRStatute(statute_id="2023/9", title="Test law", body=_body("old"))
    replacement = _body("new").children[0]
    timeline = ProvisionTimeline(
        address=address,
        versions=(
            ProvisionVersion(effective="2023-01-01", content=base.body.children[0]),
            ProvisionVersion(effective="2024-01-01", content=replacement),
        ),
    )

    class Runtime:
        pass

    runtime: Any = Runtime()
    runtime.timelines = {address: timeline}
    runtime.migration_events = ()
    runtime.base = base
    runtime.absence_admission_context = None
    monkeypatch.setattr("lawvm.provision_state.compile_provision_state_runtime", lambda *, statute_id: runtime)
    service = LocalService(
        LocalServiceConfig(transition_dir=make_transition_dir(tmp_path)),
        source_reader=_synthetic_source_reader(),
    )
    with serve_app(create_app(service)) as base_url, httpx.Client(base_url=base_url, timeout=30.0) as client:
        source = client.get(
            "/v1/works/9-2023/document",
            params={"jurisdiction": "fi", "language": "fi"},
            headers={"Accept": "application/akn+xml"},
        )
        assert source.status_code == 200
        assert source.headers["content-type"].startswith("application/xml")
        assert source.headers["x-lawvm-projection-kind"] == "source"
        assert _akn_find(etree.fromstring(source.content), ".//{%s}act" % AKN_NS).get("contains") == "originalVersion"

        source_bytes = client.get(
            "/v1/works/9-2023/document",
            params={"jurisdiction": "fi", "language": "fi", "format": "source"},
            headers={"Accept": "application/vnd.lawvm.source+xml"},
        )
        assert source_bytes.status_code == 200
        assert source_bytes.headers["content-type"].startswith("application/vnd.lawvm.source+xml")
        assert source_bytes.headers["x-lawvm-representation"] == "lawvm.source"
        assert source_bytes.headers["x-lawvm-projection-profile"] == "lawvm.source"
        assert source_bytes.content.startswith(b"<?xml")
        assert b"publisher" not in source_bytes.content

        diagnostic_source_bytes = client.get(
            "/v1/works/9-2023/document",
            params={"jurisdiction": "fi", "language": "fi", "format": "source", "diagnostics": "all"},
            headers={"Accept": "application/vnd.lawvm.source+xml"},
        )
        assert diagnostic_source_bytes.status_code == 200
        assert diagnostic_source_bytes.headers["x-lawvm-representation"] == "lawvm.source"
        assert diagnostic_source_bytes.headers["x-lawvm-projection-diagnostics-mode"] == "all"
        assert diagnostic_source_bytes.content.count(b"<!-- lawvm diagnostic") == int(
            diagnostic_source_bytes.headers["x-lawvm-projection-diagnostics"]
        )

        pit_source = client.get(
            "/v1/works/9-2023/document",
            params={"jurisdiction": "fi", "language": "fi", "format": "source", "as_of": "2024-01-01"},
            headers={"Accept": "application/vnd.lawvm.source+xml"},
        )
        assert pit_source.status_code == 422

        source_query_type = client.get(
            "/v1/works/9-2023/document",
            params={"jurisdiction": "fi", "language": "fi", "format": "source", "query_type": "in_force"},
            headers={"Accept": "application/vnd.lawvm.source+xml"},
        )
        assert source_query_type.status_code == 422

        source_territory = client.get(
            "/v1/works/9-2023/document",
            params={"jurisdiction": "fi", "language": "fi", "format": "source", "territory": "Åland"},
            headers={"Accept": "application/vnd.lawvm.source+xml"},
        )
        assert source_territory.status_code == 422

        conflicting_source_negotiation = client.get(
            "/v1/works/9-2023/document",
            params={"jurisdiction": "fi", "language": "fi", "format": "json"},
            headers={"Accept": "application/vnd.lawvm.source+xml"},
        )
        assert conflicting_source_negotiation.status_code == 422

        diagnostic_source = client.get(
            "/v1/works/9-2023/document",
            params={"jurisdiction": "fi", "language": "fi", "diagnostics": "all"},
        )
        assert diagnostic_source.status_code == 200
        assert diagnostic_source.headers["content-type"].startswith("application/xml")
        assert diagnostic_source.headers["x-lawvm-projection-diagnostics-mode"] == "all"
        assert diagnostic_source.content.count(b"<!-- lawvm diagnostic") == int(
            diagnostic_source.headers["x-lawvm-projection-diagnostics"]
        )

        pit = client.get(
            "/v1/works/9-2023/document",
            params={"jurisdiction": "fi", "language": "fi", "as_of": "2024-01-01"},
            headers={"Accept": "application/akn+xml"},
        )
        assert pit.status_code == 200
        assert pit.headers["x-lawvm-projection-kind"] == "pit"
        assert _akn_find(etree.fromstring(pit.content), ".//{%s}act" % AKN_NS).get("contains") == "singleVersion"

        remote = RemoteService(base_url)
        try:
            remote_pit = remote.akn_document(
                "9/2023",
                jurisdiction="fi",
                language="fi",
                as_of="2024-01-01",
            )
            assert remote_pit.kind == "pit"
            assert remote_pit.status == "qualified"
            assert remote_pit.diagnostics
            assert remote_pit.content_sha256 == pit.headers["etag"].strip('"')
            remote_pit_diagnostic = remote.akn_document(
                "9/2023",
                jurisdiction="fi",
                language="fi",
                as_of="2024-01-01",
                diagnostic_mode="all",
            )
            assert remote_pit_diagnostic.diagnostic_mode == "all"
            assert remote_pit_diagnostic.content_sha256 != remote_pit.content_sha256
            remote_source = remote.source_akn(
                "9/2023",
                jurisdiction="fi",
                language="fi",
            )
            assert remote_source.kind == "source"
            assert remote_source.profile == AKN_SOURCE_PROFILE
            assert remote_source.profile_uri.endswith("/lawvm.source")
            assert remote_source.xml == source_bytes.content
            assert remote.source_xml("9/2023", jurisdiction="fi", language="fi") == source_bytes.content
        finally:
            remote._http.close()
