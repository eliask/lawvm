import json
import os
import subprocess
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from lawvm.corpus_store import resolve_farchive_path
from lawvm.core.source_lane import SourceLaneAttempt, SourceLaneSelectionEvidence
from lawvm.korea.acquisition import (
    ALL_KOREAN_LANES,
    KOREAN_LANE_SPECS,
    KoreanHttpResponse,
    KoreanSourceLane,
    KoreanSyncOptions,
    _extract_references,
    _locator,
    _source_lane_evidence,
    sync_korea_corpus,
)


_KOREA_ARCHIVE = resolve_farchive_path("korea.farchive", explicit_env="LAWVM_KOREA_FARCHIVE_DB")[0]

@dataclass
class _MemoryArchive:
    values: dict[str, bytes]
    metadata: dict[str, dict[str, object]]

    def __init__(self) -> None:
        self.values = {}
        self.metadata = {}

    def get(self, locator: str, *, at: datetime | None = None) -> bytes | None:
        del at
        return self.values.get(locator)

    def store(
        self,
        locator: str,
        data: bytes,
        *,
        observed_at: datetime | None = None,
        storage_class: str | None = None,
        series_key: str | None = None,
        metadata: dict[str, object] | None = None,
    ) -> str:
        del observed_at, storage_class, series_key
        self.values[locator] = data
        self.metadata[locator] = dict(metadata or {})
        return f"sha256:{len(data)}"


class _FakeTransport:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.form_calls: list[tuple[str, tuple[tuple[str, str], ...]]] = []

    def get(self, url: str, *, timeout_seconds: float) -> KoreanHttpResponse:
        del timeout_seconds
        self.calls.append(url)
        if "original.example" in url:
            return KoreanHttpResponse(200, b"%PDF-1.7\n", {"Content-Type": "application/pdf"}, "application/pdf")
        if "detail.example" in url or "lawService.do" in url:
            return KoreanHttpResponse(
                200,
                b"<law><ID>0001</ID><article id='1'>test</article></law>",
                {"Content-Type": "application/xml"},
                "application/xml",
            )
        return KoreanHttpResponse(
            200,
            json.dumps(
                {
                    "items": [
                        {
                            "ID": "0001",
                            "법령상세링크": "https://www.law.go.kr/DRF/lawService.do?MST=0001",
                            "originalDocumentLink": "https://original.example/unit/0001.pdf",
                        }
                    ]
                }
            ).encode("utf-8"),
            {"Content-Type": "application/json"},
            "application/json",
        )

    def post_form(
        self,
        url: str,
        fields: tuple[tuple[str, str], ...] | list[tuple[str, str]],
        *,
        timeout_seconds: float,
    ) -> KoreanHttpResponse:
        del timeout_seconds
        frozen_fields = tuple(fields)
        self.form_calls.append((url, frozen_fields))
        return KoreanHttpResponse(
            200,
            b"<items><law><ID>0001</ID></law></items>",
            {"Content-Type": "application/xml"},
            "application/xml",
        )


class _FakeTransportWithoutPost:
    def get(self, url: str, *, timeout_seconds: float) -> KoreanHttpResponse:
        del url, timeout_seconds
        return KoreanHttpResponse(200, b"{}", {"Content-Type": "application/json"}, "application/json")


def _all_lane_options() -> KoreanSyncOptions:
    return KoreanSyncOptions(
        db_path=_KOREA_ARCHIVE,
        lanes=ALL_KOREAN_LANES,
        max_pages=1,
        max_items=1,
        delay_seconds=0,
        credentials={
            "LAWVM_KR_LAW_CENTER_OC": "test-oc",
            "LAWVM_KR_DATA_GO_LAW_SERVICE_KEY": "test-data-go-law-key",
            "LAWVM_KR_GAZETTE_SERVICE_KEY": "test-service-key",
            "LAWVM_KR_ASSEMBLY_SERVICE_KEY": "test-assembly-key",
            "LAWVM_KR_GOVERNMENT_DRAFT_OC": "test-government-draft-oc",
        },
        endpoint_overrides={
            KoreanSourceLane.NATIONAL_ASSEMBLY.value: "https://assembly.example/list",
            KoreanSourceLane.GOVERNMENT_DRAFT.value: "https://draft.example/list",
            KoreanSourceLane.ELIS_LOCAL.value: "https://elis.example/list",
        },
        lane_parameters={
            KoreanSourceLane.LAW_CENTER_CHANGE_HISTORY.value: (("regDt", "20250101"),),
            KoreanSourceLane.LAW_CENTER_ARTICLE_HISTORY.value: (("regDt", "20250101"),),
            KoreanSourceLane.NATIONAL_ASSEMBLY.value: (("ERACO", "제22대"),),
            KoreanSourceLane.DATA_GO_LAW_LIST.value: (("query", "외무공무원법"),),
        },
        run_id="kr-test-all",
    )


def test_all_registered_lanes_have_a_tiny_validated_path() -> None:
    archive = _MemoryArchive()
    transport = _FakeTransport()

    stats = sync_korea_corpus(archive, options=_all_lane_options(), transport=transport)

    assert not stats.blocking
    assert set(stats.lane_results) == {lane.value for lane in ALL_KOREAN_LANES}
    assert stats.stored >= len(ALL_KOREAN_LANES)
    assert stats.body_requests > 0
    assert all("test-oc" not in row.url for row in stats.receipts)
    assert all("test-service-key" not in row.url for row in stats.receipts)
    assert all("test-data-go-law-key" not in row.url for row in stats.receipts)
    assert all("test-government-draft-oc" not in row.url for row in stats.receipts)
    assert any(
        "/DRF/lawService.do" in url and "target=law" in url and "type=XML" in url
        for url in transport.calls
    )
    assert any(
        metadata.get("fetched_at")
        and metadata.get("raw_sha256")
        and metadata.get("response_headers")
        and metadata.get("request_params")
        for metadata in archive.metadata.values()
    )
    assert any(
        metadata.get("provider_ids") == ("0001",)
        and metadata.get("provider_reference_count") == 1
        for metadata in archive.metadata.values()
    )
    assert any(
        "/body/" in locator
        and metadata.get("provider_ids") == ("0001",)
        and metadata.get("provider_reference_count") == 1
        for locator, metadata in archive.metadata.items()
    )
    manifest = archive.values["kr://runs/kr-test-all/manifest.json"]
    assert b"test-oc" not in manifest
    assert b"test-service-key" not in manifest
    assert b"test-data-go-law-key" not in manifest
    assert b"test-government-draft-oc" not in manifest


def test_government_draft_uses_documented_default_endpoint_and_pagination() -> None:
    archive = _MemoryArchive()
    transport = _FakeTransport()
    stats = sync_korea_corpus(
        archive,
        options=KoreanSyncOptions(
            db_path=_KOREA_ARCHIVE,
            lanes=(KoreanSourceLane.GOVERNMENT_DRAFT,),
            max_pages=1,
            max_items=1,
            delay_seconds=0,
            credentials={"LAWVM_KR_GOVERNMENT_DRAFT_OC": "test-government-draft-oc"},
            run_id="kr-test-government-draft-default",
        ),
        transport=transport,
    )

    assert not stats.blocking
    assert transport.calls[0].startswith("https://opinion.lawmaking.go.kr/rest/ogLmPp.xml?")
    assert "pageIndex=1" in transport.calls[0]
    assert "pageSize=100" in transport.calls[0]
    assert "OC=test-government-draft-oc" in transport.calls[0]
    assert all("test-government-draft-oc" not in row.url for row in stats.receipts)


def test_national_assembly_uses_published_allbill_endpoint_and_session_scope() -> None:
    archive = _MemoryArchive()
    transport = _FakeTransport()
    stats = sync_korea_corpus(
        archive,
        options=KoreanSyncOptions(
            db_path=_KOREA_ARCHIVE,
            lanes=(KoreanSourceLane.NATIONAL_ASSEMBLY,),
            max_pages=1,
            max_items=1,
            delay_seconds=0,
            credentials={"LAWVM_KR_ASSEMBLY_SERVICE_KEY": "test-assembly-key"},
            lane_parameters={
                KoreanSourceLane.NATIONAL_ASSEMBLY.value: (("ERACO", "제22대"),),
            },
            run_id="kr-test-assembly-allbill",
        ),
        transport=transport,
    )

    assert not stats.blocking
    assert transport.calls[0].startswith(
        "https://open.assembly.go.kr/portal/openapi/ALLBILLV2?"
    )
    assert "Type=XML" in transport.calls[0]
    assert "ERACO=%EC%A0%9C22%EB%8C%80" in transport.calls[0]
    assert "pIndex=1" in transport.calls[0]
    assert "pSize=100" in transport.calls[0]
    assert "KEY=test-assembly-key" in transport.calls[0]
    assert all("test-assembly-key" not in row.url for row in stats.receipts)


def test_national_assembly_provider_error_is_blocking_and_archived() -> None:
    archive = _MemoryArchive()

    class _UnauthorizedAssembly:
        def get(self, url: str, *, timeout_seconds: float) -> KoreanHttpResponse:
            del url, timeout_seconds
            return KoreanHttpResponse(
                200,
                b"<ALLBILLV2><head><RESULT><CODE>ERROR-290</CODE>"
                b"<MESSAGE>invalid key</MESSAGE></RESULT></head></ALLBILLV2>",
                {"Content-Type": "application/xml; charset=UTF-8"},
                "application/xml",
            )

    stats = sync_korea_corpus(
        archive,
        options=KoreanSyncOptions(
            db_path=_KOREA_ARCHIVE,
            lanes=(KoreanSourceLane.NATIONAL_ASSEMBLY,),
            max_pages=1,
            delay_seconds=0,
            credentials={"LAWVM_KR_ASSEMBLY_SERVICE_KEY": "test-assembly-key"},
            lane_parameters={
                KoreanSourceLane.NATIONAL_ASSEMBLY.value: (("ERACO", "제22대"),),
            },
            run_id="kr-test-assembly-provider-error",
        ),
        transport=_UnauthorizedAssembly(),
    )

    assert stats.blocking
    diagnostic = next(
        row for row in stats.diagnostics if row.rule_id == "kr_acquisition_provider_response_error"
    )
    assert diagnostic.metadata["provider_error_code"] == "ERROR-290"
    assert any("/error/200" in locator for locator in archive.values.keys())


def test_data_go_law_list_follows_exact_upstream_detail_link_without_oc_substitution() -> None:
    archive = _MemoryArchive()

    class _DataGo:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def get(self, url: str, *, timeout_seconds: float) -> KoreanHttpResponse:
            del timeout_seconds
            self.calls.append(url)
            if "lawSearchList.do" in url:
                body = (
                    "<?xml version='1.0' encoding='UTF-8'?>"
                    "<response><resultCode>00</resultCode><law>"
                    "<법령일련번호>288687</법령일련번호>"
                    "<법령ID>010101</법령ID>"
                    "<법령상세링크>/DRF/lawService.do?OC=upstream-oc&amp;target=law&amp;MST=288687&amp;type=XML</법령상세링크>"
                    "</law></response>"
                ).encode()
                return KoreanHttpResponse(200, body, {"Content-Type": "application/xml"}, "application/xml")
            return KoreanHttpResponse(
                200,
                "<law><MST>288687</MST><조문>captured</조문></law>".encode(),
                {"Content-Type": "application/xml"},
                "application/xml",
            )

    transport = _DataGo()
    stats = sync_korea_corpus(
        archive,
        options=KoreanSyncOptions(
            db_path=_KOREA_ARCHIVE,
            lanes=(KoreanSourceLane.DATA_GO_LAW_LIST,),
            max_pages=1,
            max_items=1,
            delay_seconds=0,
            credentials={"LAWVM_KR_DATA_GO_LAW_SERVICE_KEY": "test-data-go-law-key"},
            lane_parameters={
                KoreanSourceLane.DATA_GO_LAW_LIST.value: (("query", "외무공무원법"),),
            },
            run_id="kr-test-data-go-exact-detail",
        ),
        transport=transport,
    )

    assert not stats.blocking
    assert transport.calls[0].startswith("https://apis.data.go.kr/1170000/law/lawSearchList.do?")
    assert "serviceKey=test-data-go-law-key" in transport.calls[0]
    assert "query=%EC%99%B8%EB%AC%B4%EA%B3%B5%EB%AC%B4%EC%9B%90%EB%B2%95" in transport.calls[0]
    assert transport.calls[1] == (
        "https://www.law.go.kr/DRF/lawService.do?OC=upstream-oc&target=law&MST=288687&type=XML"
    )
    assert all("test-data-go-law-key" not in row.url for row in stats.receipts)
    assert all("upstream-oc" not in json.dumps(metadata, ensure_ascii=False) for metadata in archive.metadata.values())
    assert any(
        metadata.get("detail_link_exact") is True
        and metadata.get("upstream_detail_link") == "https://www.law.go.kr/DRF/lawService.do?target=law&MST=288687&type=XML"
        for locator, metadata in archive.metadata.items()
        if "/body/" in locator
    )


def test_data_go_law_list_requires_explicit_query_and_service_key() -> None:
    archive = _MemoryArchive()
    stats = sync_korea_corpus(
        archive,
        options=KoreanSyncOptions(
            db_path=_KOREA_ARCHIVE,
            lanes=(KoreanSourceLane.DATA_GO_LAW_LIST,),
            max_pages=1,
            delay_seconds=0,
            run_id="kr-test-data-go-missing-config",
        ),
        transport=_FakeTransport(),
    )

    assert stats.blocking
    assert {row.status for row in stats.receipts} == {"credential_missing"}
    assert any(row.rule_id == "kr_acquisition_credential_missing" for row in stats.diagnostics)


def test_government_provider_error_envelope_is_blocking_even_with_http_200() -> None:
    archive = _MemoryArchive()

    class _UnauthorizedGovernment:
        def get(self, url: str, *, timeout_seconds: float) -> KoreanHttpResponse:
            del url, timeout_seconds
            return KoreanHttpResponse(
                200,
                b"<result>\n  <retMsg>401</retMsg>\n</result>",
                {"Content-Type": "application/xml; charset=UTF-8"},
                "application/xml",
            )

    stats = sync_korea_corpus(
        archive,
        options=KoreanSyncOptions(
            db_path=_KOREA_ARCHIVE,
            lanes=(KoreanSourceLane.GOVERNMENT_DRAFT,),
            max_pages=1,
            delay_seconds=0,
            credentials={"LAWVM_KR_GOVERNMENT_DRAFT_OC": "test-government-draft-oc"},
            run_id="kr-test-government-provider-error",
        ),
        transport=_UnauthorizedGovernment(),
    )

    assert stats.blocking
    diagnostic = next(
        row for row in stats.diagnostics if row.rule_id == "kr_acquisition_provider_response_error"
    )
    assert diagnostic.status_code == 200
    assert diagnostic.metadata["provider_error_code"] == "401"
    assert "retMsg" in str(diagnostic.metadata["response_snippet"])


def test_http_success_provider_error_does_not_poison_resumable_locator() -> None:
    """A transient 200 error page must be retried on the next acquisition run."""

    archive = _MemoryArchive()

    class _RecoveringGovernment:
        calls = 0

        def get(self, url: str, *, timeout_seconds: float) -> KoreanHttpResponse:
            del url, timeout_seconds
            self.calls += 1
            if self.calls == 1:
                return KoreanHttpResponse(
                    200,
                    b"<result><retMsg>401</retMsg></result>",
                    {"Content-Type": "application/xml"},
                    "application/xml",
                )
            return KoreanHttpResponse(
                200,
                b'{"items":[{"ID":"0001"}]}',
                {"Content-Type": "application/json"},
                "application/json",
            )

    transport = _RecoveringGovernment()
    options = KoreanSyncOptions(
        db_path=_KOREA_ARCHIVE,
        lanes=(KoreanSourceLane.GOVERNMENT_DRAFT,),
        max_pages=1,
        include_bodies=False,
        delay_seconds=0,
        credentials={"LAWVM_KR_GOVERNMENT_DRAFT_OC": "test-government-draft-oc"},
        run_id="kr-test-provider-error-recovery-1",
    )

    first = sync_korea_corpus(archive, options=options, transport=transport)
    assert first.blocking
    assert first.requests == 1
    assert any("/error/200" in locator for locator in archive.values if "/list/" in locator)
    assert not any(
        "/list/" in locator and "/error/" not in locator for locator in archive.values
    )

    second = sync_korea_corpus(
        archive,
        options=KoreanSyncOptions(
            db_path=options.db_path,
            lanes=options.lanes,
            max_pages=1,
            include_bodies=False,
            delay_seconds=0,
            credentials=options.credentials,
            run_id="kr-test-provider-error-recovery-2",
        ),
        transport=transport,
    )
    assert not second.blocking
    assert second.requests == 1
    assert second.cached == 0
    assert transport.calls == 2
    assert any(
        "/list/" in locator and "/error/" not in locator for locator in archive.values
    )


def test_data_go_provider_error_envelope_is_blocking_even_with_http_200() -> None:
    archive = _MemoryArchive()

    class _GazetteProviderError:
        def get(self, url: str, *, timeout_seconds: float) -> KoreanHttpResponse:
            del url, timeout_seconds
            return KoreanHttpResponse(
                200,
                (
                    b"<OpenAPI_ServiceResponse><cmmMsgHeader>"
                    b"<returnReasonCode>30</returnReasonCode>"
                    b"</cmmMsgHeader></OpenAPI_ServiceResponse>"
                ),
                {"Content-Type": "application/xml"},
                "application/xml",
            )

    stats = sync_korea_corpus(
        archive,
        options=KoreanSyncOptions(
            db_path=_KOREA_ARCHIVE,
            lanes=(KoreanSourceLane.GAZETTE,),
            max_pages=1,
            delay_seconds=0,
            credentials={"LAWVM_KR_GAZETTE_SERVICE_KEY": "test-service-key"},
            run_id="kr-test-gazette-provider-error",
        ),
        transport=_GazetteProviderError(),
    )

    assert stats.blocking
    diagnostic = next(
        row for row in stats.diagnostics if row.rule_id == "kr_acquisition_provider_response_error"
    )
    assert diagnostic.metadata["provider_error_code"] == "30"


def test_law_center_provider_error_envelope_is_blocking_even_with_http_200() -> None:
    archive = _MemoryArchive()

    class _UnauthorizedLawCenter:
        def get(self, url: str, *, timeout_seconds: float) -> KoreanHttpResponse:
            del url, timeout_seconds
            return KoreanHttpResponse(
                200,
                (
                    b"<OpenAPI_ServiceResponse><cmmMsgHeader>"
                    b"<returnReasonCode>30</returnReasonCode>"
                    b"<returnAuthMsg>INVALID OC</returnAuthMsg>"
                    b"</cmmMsgHeader></OpenAPI_ServiceResponse>"
                ),
                {"Content-Type": "application/xml"},
                "application/xml",
            )

    stats = sync_korea_corpus(
        archive,
        options=KoreanSyncOptions(
            db_path=_KOREA_ARCHIVE,
            lanes=(KoreanSourceLane.LAW_CENTER_LAW,),
            max_pages=1,
            delay_seconds=0,
            credentials={"LAWVM_KR_LAW_CENTER_OC": "test-oc"},
            run_id="kr-test-law-center-provider-error",
        ),
        transport=_UnauthorizedLawCenter(),
    )

    assert stats.blocking
    diagnostic = next(
        row for row in stats.diagnostics if row.rule_id == "kr_acquisition_provider_response_error"
    )
    assert diagnostic.status_code == 200
    assert diagnostic.metadata["provider_error_code"] == "30"
    assert "returnAuthMsg" in str(diagnostic.metadata["response_snippet"])


def test_non_html_lane_html_fallback_is_a_blocking_content_residual() -> None:
    archive = _MemoryArchive()

    class _HtmlFallback:
        def get(self, url: str, *, timeout_seconds: float) -> KoreanHttpResponse:
            del url, timeout_seconds
            return KoreanHttpResponse(
                200,
                b"<!doctype html><html><body>provider fallback</body></html>",
                {"Content-Type": "text/html"},
                "text/html",
            )

    stats = sync_korea_corpus(
        archive,
        options=KoreanSyncOptions(
            db_path=_KOREA_ARCHIVE,
            lanes=(KoreanSourceLane.LAW_CENTER_HISTORY,),
            max_pages=1,
            delay_seconds=0,
            credentials={"LAWVM_KR_LAW_CENTER_OC": "test-oc"},
            run_id="kr-test-html-fallback",
        ),
        transport=_HtmlFallback(),
    )

    assert stats.blocking
    diagnostic = next(
        row for row in stats.diagnostics if row.rule_id == "kr_acquisition_provider_response_error"
    )
    assert diagnostic.metadata["provider_error_code"] == "unexpected_html_response"
    assert "provider fallback" in str(diagnostic.metadata["response_snippet"])


def test_stale_canonical_provider_error_is_migrated_and_refetched() -> None:
    archive = _MemoryArchive()
    request_url = (
        "https://www.law.go.kr/DRF/lawSearch.do?target=lsHistory&type=JSON&"
        "page=1&display=100"
    )
    canonical_locator = _locator(KoreanSourceLane.LAW_CENTER_HISTORY, "list", request_url)
    archive.values[canonical_locator] = (
        b"<!doctype html><html><body>legacy provider fallback</body></html>"
    )

    class _RecoveredLawCenter:
        def __init__(self) -> None:
            self.calls = 0

        def get(self, url: str, *, timeout_seconds: float) -> KoreanHttpResponse:
            del url, timeout_seconds
            self.calls += 1
            return KoreanHttpResponse(
                200,
                b'{"items": []}',
                {"Content-Type": "application/json"},
                "application/json",
            )

    transport = _RecoveredLawCenter()
    stats = sync_korea_corpus(
        archive,
        options=KoreanSyncOptions(
            db_path=_KOREA_ARCHIVE,
            lanes=(KoreanSourceLane.LAW_CENTER_HISTORY,),
            max_pages=1,
            delay_seconds=0,
            credentials={"LAWVM_KR_LAW_CENTER_OC": "test-oc"},
            run_id="kr-test-stale-canonical-error",
        ),
        transport=transport,
    )

    assert not stats.blocking
    assert stats.cached == 0
    assert stats.requests == 1
    assert transport.calls == 1
    assert any(row.status == "cached_provider_error_revalidate" for row in stats.receipts)
    assert any(row.rule_id == "kr_acquisition_cached_provider_error_revalidate" for row in stats.diagnostics)
    assert archive.values[canonical_locator] == b'{"items": []}'
    assert archive.values[f"{canonical_locator}/error/200"].startswith(b"<!doctype html>")
    assert archive.metadata[f"{canonical_locator}/error/200"]["legacy_cached_error"] is True


def test_provider_declared_html_body_is_not_rejected_as_list_fallback() -> None:
    archive = _MemoryArchive()

    class _HtmlArticleHistory:
        def get(self, url: str, *, timeout_seconds: float) -> KoreanHttpResponse:
            del timeout_seconds
            if "lawService.do" in url:
                return KoreanHttpResponse(
                    200,
                    b"<!doctype html><html><body>article body</body></html>",
                    {"Content-Type": "text/html"},
                    "text/html",
                )
            return KoreanHttpResponse(
                200,
                json.dumps(
                    {
                        "items": [
                            {
                                "조문변경이력상세링크": (
                                    "https://www.law.go.kr/DRF/lawService.do?target=eflaw&"
                                    "MST=270399&JO=001103&type=HTML"
                                )
                            }
                        ]
                    },
                    ensure_ascii=False,
                ).encode(),
                {"Content-Type": "application/json"},
                "application/json",
            )

    stats = sync_korea_corpus(
        archive,
        options=KoreanSyncOptions(
            db_path=_KOREA_ARCHIVE,
            lanes=(KoreanSourceLane.LAW_CENTER_ARTICLE_HISTORY,),
            max_pages=1,
            max_items=1,
            delay_seconds=0,
            credentials={"LAWVM_KR_LAW_CENTER_OC": "test-oc"},
            lane_parameters={
                KoreanSourceLane.LAW_CENTER_ARTICLE_HISTORY.value: (("regDt", "20250101"),),
            },
            run_id="kr-test-provider-html-body",
        ),
        transport=_HtmlArticleHistory(),
    )

    assert not stats.blocking
    assert stats.body_requests == 1
    assert any(value.startswith(b"<!doctype html>") for value in archive.values.values())


def test_law_center_effective_and_admin_history_surfaces_use_documented_targets() -> None:
    for lane, expected_target in (
        (KoreanSourceLane.LAW_CENTER_EFFECTIVE, "eflaw"),
        (KoreanSourceLane.LAW_CENTER_ADMIN_RULE_HISTORY, "admrul"),
        (KoreanSourceLane.LAW_CENTER_SYSTEM_DIAGRAM, "lsStmd"),
        (KoreanSourceLane.LAW_CENTER_DELEGATED_LAW, "law"),
        (KoreanSourceLane.LAW_CENTER_LOCAL_LINK, "drlaw"),
        (KoreanSourceLane.LAW_CENTER_FULL_LIST, "full-list"),
    ):
        archive = _MemoryArchive()
        transport = _FakeTransport()
        stats = sync_korea_corpus(
            archive,
            options=KoreanSyncOptions(
                db_path=_KOREA_ARCHIVE,
                lanes=(lane,),
                max_pages=1,
                max_items=1,
                delay_seconds=0,
                credentials={"LAWVM_KR_LAW_CENTER_OC": "test-oc"},
                run_id=f"kr-test-{lane.value}",
            ),
            transport=transport,
        )

        assert not stats.blocking
        if lane is KoreanSourceLane.LAW_CENTER_FULL_LIST:
            assert expected_target == "full-list"
            assert transport.form_calls[0][0] == KOREAN_LANE_SPECS[lane].list_url
            assert dict(transport.form_calls[0][1])["lsDownP"] == "02"
            assert dict(archive.metadata[next(key for key in archive.metadata if "/full_list/" in key)])[
                "download_format"
            ] == "02"
        else:
            assert f"target={expected_target}" in transport.calls[0]
        if lane is KoreanSourceLane.LAW_CENTER_ADMIN_RULE_HISTORY:
            assert "nw=2" in transport.calls[0]
        if lane is KoreanSourceLane.LAW_CENTER_LOCAL_LINK:
            assert "type=HTML" in transport.calls[0]
        if lane is KoreanSourceLane.LAW_CENTER_DELEGATED_LAW:
            assert any("target=lsDelegated" in url for url in transport.calls[1:])


def test_full_list_search_override_mirrors_provider_controls() -> None:
    from lawvm.korea.acquisition import _full_list_form_fields

    fields = dict(
        _full_list_form_fields(
            KoreanSyncOptions(
                db_path=_KOREA_ARCHIVE,
                lanes=(KoreanSourceLane.LAW_CENTER_FULL_LIST,),
                lane_parameters={
                    KoreanSourceLane.LAW_CENTER_FULL_LIST.value: (
                        ("srcWord", "민법"),
                        ("lsDownP", "03"),
                    ),
                },
            ),
            KOREAN_LANE_SPECS[KoreanSourceLane.LAW_CENTER_FULL_LIST],
        )
    )

    assert fields["srcWord"] == "민법"
    assert fields["srcTargetP"] == "01"
    assert fields["srcTargetA"] == "01"
    assert fields["srcWordA"] == "민법"
    assert fields["lsDown"] == "03"


def test_full_list_requires_post_form_transport() -> None:
    archive = _MemoryArchive()
    stats = sync_korea_corpus(
        archive,
        options=KoreanSyncOptions(
            db_path=_KOREA_ARCHIVE,
            lanes=(KoreanSourceLane.LAW_CENTER_FULL_LIST,),
            delay_seconds=0,
            run_id="kr-test-full-list-no-post",
        ),
        transport=_FakeTransportWithoutPost(),
    )

    assert stats.blocking
    assert any(row.rule_id == "kr_acquisition_full_list_transport_unavailable" for row in stats.diagnostics)


def test_full_list_http_success_error_page_is_blocking() -> None:
    archive = _MemoryArchive()

    class _FullListError:
        def get(self, url: str, *, timeout_seconds: float) -> KoreanHttpResponse:
            del url, timeout_seconds
            return KoreanHttpResponse(500, b"", {}, "")

        def post_form(
            self,
            url: str,
            fields: tuple[tuple[str, str], ...] | list[tuple[str, str]],
            *,
            timeout_seconds: float,
        ) -> KoreanHttpResponse:
            del url, fields, timeout_seconds
            return KoreanHttpResponse(
                200,
                "<html><title>국가법령정보센터 | 오류페이지</title>페이지를 찾을수 없습니다.</html>".encode(),
                {"Content-Type": "text/html"},
                "text/html",
            )

    stats = sync_korea_corpus(
        archive,
        options=KoreanSyncOptions(
            db_path=_KOREA_ARCHIVE,
            lanes=(KoreanSourceLane.LAW_CENTER_FULL_LIST,),
            delay_seconds=0,
            run_id="kr-test-full-list-error-page",
        ),
        transport=_FullListError(),
    )

    assert stats.blocking
    diagnostic = next(row for row in stats.diagnostics if row.rule_id == "kr_acquisition_provider_response_error")
    assert diagnostic.metadata["provider_error_code"] == "full_list_error_page"
    assert "오류페이지" in str(diagnostic.metadata["response_snippet"])
    full_list_metadata = next(value for key, value in archive.metadata.items() if "/full_list/" in key)
    assert full_list_metadata["provider_reference_count"] == 0
    assert full_list_metadata["provider_ids"] == ()


def test_cross_lane_law_center_detail_targets_are_not_rewritten() -> None:
    from lawvm.korea.acquisition import KoreanReference, _body_url

    reference = KoreanReference(
        identifier="123",
        identifier_key="MST",
        detail_url=(
            "https://www.law.go.kr/DRF/lawService.do?target=admrul&"
            "MST=123&type=HTML"
        ),
    )
    url = _body_url(
        KOREAN_LANE_SPECS[KoreanSourceLane.LAW_CENTER_LAW],
        reference,
        credential="test-oc",
    )
    assert "target=admrul" in url
    assert "target=law" not in url

    delegated_url = _body_url(
        KOREAN_LANE_SPECS[KoreanSourceLane.LAW_CENTER_DELEGATED_LAW],
        KoreanReference(
            identifier="123",
            identifier_key="MST",
            detail_url="https://www.law.go.kr/DRF/lawService.do?target=law&MST=123&type=HTML",
        ),
        credential="test-oc",
    )
    assert "target=lsDelegated" in delegated_url


def test_body_annex_links_are_archived_as_separate_raw_source_units() -> None:
    archive = _MemoryArchive()

    class _BodyWithAnnex:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def get(self, url: str, *, timeout_seconds: float) -> KoreanHttpResponse:
            del timeout_seconds
            self.calls.append(url)
            if "annex.example" in url:
                return KoreanHttpResponse(
                    200,
                    b"%PDF-annex",
                    {"Content-Type": "application/pdf"},
                    "application/pdf",
                )
            if "lawService.do" in url:
                return KoreanHttpResponse(
                    200,
                    (
                        "<law><별표서식파일링크>"
                        "https://annex.example/forms/one.pdf"
                        "</별표서식파일링크><첨부파일>display-name.hwp</첨부파일></law>"
                    ).encode(),
                    {"Content-Type": "application/xml"},
                    "application/xml",
                )
            return KoreanHttpResponse(
                200,
                json.dumps(
                    {
                        "items": [
                            {
                                "ID": "0001",
                                "법령상세링크": "https://www.law.go.kr/DRF/lawService.do?MST=0001",
                            }
                        ]
                    }
                ).encode(),
                {"Content-Type": "application/json"},
                "application/json",
            )

    transport = _BodyWithAnnex()
    stats = sync_korea_corpus(
        archive,
        options=KoreanSyncOptions(
            db_path=_KOREA_ARCHIVE,
            lanes=(KoreanSourceLane.LAW_CENTER_LAW,),
            max_pages=1,
            max_items=1,
            delay_seconds=0,
            credentials={"LAWVM_KR_LAW_CENTER_OC": "test-oc"},
            run_id="kr-test-body-annex",
        ),
        transport=transport,
    )

    assert not stats.blocking
    assert stats.attachment_requests == 1
    attachment_locators = [locator for locator in archive.values if "/attachment/" in locator]
    assert len(attachment_locators) == 1
    assert archive.values[attachment_locators[0]] == b"%PDF-annex"
    assert any("annex.example/forms/one.pdf" in url for url in transport.calls)


def test_elis_uses_documented_html_catalogue_and_pagination() -> None:
    archive = _MemoryArchive()
    transport = _FakeTransport()
    stats = sync_korea_corpus(
        archive,
        options=KoreanSyncOptions(
            db_path=_KOREA_ARCHIVE,
            lanes=(KoreanSourceLane.ELIS_LOCAL,),
            max_pages=1,
            max_items=1,
            delay_seconds=0,
            run_id="kr-test-elis-default",
        ),
        transport=transport,
    )

    assert not stats.blocking
    assert transport.calls[0].startswith("https://www.elis.go.kr/allalr/allAlrList?")
    assert "curPage=1" in transport.calls[0]
    assert "pageSize=100" in transport.calls[0]


def test_second_run_is_resumable_without_network_calls() -> None:
    archive = _MemoryArchive()
    first_transport = _FakeTransport()
    options = _all_lane_options()
    first = sync_korea_corpus(archive, options=options, transport=first_transport)
    assert first.stored > 0

    class _NoNetwork(_FakeTransport):
        def get(self, url: str, *, timeout_seconds: float) -> KoreanHttpResponse:
            raise AssertionError(f"cache miss unexpectedly fetched {url}")

    second = sync_korea_corpus(archive, options=options, transport=_NoNetwork())
    assert second.cached >= len(ALL_KOREAN_LANES)
    assert second.requests == 0


def test_missing_credentials_and_unconfigured_scopes_are_typed_blockers() -> None:
    archive = _MemoryArchive()
    credential_stats = sync_korea_corpus(
        archive,
        options=KoreanSyncOptions(
            db_path=_KOREA_ARCHIVE,
            lanes=(KoreanSourceLane.LAW_CENTER_LAW,),
            max_pages=1,
            delay_seconds=0,
            run_id="kr-test-gaps",
        ),
        transport=_FakeTransport(),
    )

    scope_stats = sync_korea_corpus(
        archive,
        options=KoreanSyncOptions(
            db_path=_KOREA_ARCHIVE,
            lanes=(KoreanSourceLane.NATIONAL_ASSEMBLY,),
            max_pages=1,
            delay_seconds=0,
            credentials={"LAWVM_KR_ASSEMBLY_SERVICE_KEY": "test-assembly-key"},
            run_id="kr-test-scope-gaps",
        ),
        transport=_FakeTransport(),
    )

    assert credential_stats.blocking
    assert scope_stats.blocking
    rules = {diagnostic.rule_id for diagnostic in credential_stats.diagnostics}
    assert "kr_acquisition_credential_missing" in rules
    assert scope_stats.diagnostics[0].rule_id == "kr_acquisition_scope_unconfigured"
    statuses = {receipt.status for receipt in credential_stats.receipts + scope_stats.receipts}
    assert {"credential_missing", "scope_unconfigured"} <= statuses


def test_date_scoped_lanes_require_explicit_scope() -> None:
    archive = _MemoryArchive()
    stats = sync_korea_corpus(
        archive,
        options=KoreanSyncOptions(
            db_path=_KOREA_ARCHIVE,
            lanes=(KoreanSourceLane.LAW_CENTER_CHANGE_HISTORY,),
            max_pages=1,
            delay_seconds=0,
            credentials={"LAWVM_KR_LAW_CENTER_OC": "test-oc"},
            run_id="kr-test-scope-gap",
        ),
        transport=_FakeTransport(),
    )

    assert stats.blocking
    assert stats.receipts[0].status == "scope_unconfigured"
    assert stats.diagnostics[0].rule_id == "kr_acquisition_scope_unconfigured"

    article_gap = sync_korea_corpus(
        archive,
        options=KoreanSyncOptions(
            db_path=_KOREA_ARCHIVE,
            lanes=(KoreanSourceLane.LAW_CENTER_ARTICLE_HISTORY,),
            max_pages=1,
            delay_seconds=0,
            credentials={"LAWVM_KR_LAW_CENTER_OC": "test-oc"},
            run_id="kr-test-article-scope-gap",
        ),
        transport=_FakeTransport(),
    )
    assert article_gap.blocking
    assert article_gap.receipts[0].status == "scope_unconfigured"

    scoped = sync_korea_corpus(
        archive,
        options=KoreanSyncOptions(
            db_path=_KOREA_ARCHIVE,
            lanes=(KoreanSourceLane.LAW_CENTER_CHANGE_HISTORY,),
            max_pages=1,
            max_items=1,
            delay_seconds=0,
            credentials={"LAWVM_KR_LAW_CENTER_OC": "test-oc"},
            lane_parameters={"law_center_change_history": (("regDt", "20250101"),)},
            run_id="kr-test-scope-ok",
        ),
        transport=_FakeTransport(),
    )
    assert not scoped.blocking

    article_scoped = sync_korea_corpus(
        archive,
        options=KoreanSyncOptions(
            db_path=_KOREA_ARCHIVE,
            lanes=(KoreanSourceLane.LAW_CENTER_ARTICLE_HISTORY,),
            max_pages=1,
            max_items=1,
            delay_seconds=0,
            credentials={"LAWVM_KR_LAW_CENTER_OC": "test-oc"},
            lane_parameters={
                "law_center_article_history": (("ID", "001971"), ("JO", "000500")),
            },
            run_id="kr-test-article-scope-by-id",
        ),
        transport=_FakeTransport(),
    )
    assert not article_scoped.blocking


def test_reference_extraction_preserves_provider_identity_and_html_detail_links() -> None:
    spec = KOREAN_LANE_SPECS[KoreanSourceLane.LAW_CENTER_LAW]
    xml = (
        "<LawSearch><result><law id='1'><법령ID>009682</법령ID>"
        "<법령상세링크>/DRF/lawService.do?MST=261457</법령상세링크>"
        "</law></result></LawSearch>"
    ).encode()
    refs = _extract_references(xml, content_type="application/xml", spec=spec, base_url="https://www.law.go.kr")
    assert len(refs) == 1
    assert refs[0].identifier == "009682"
    assert "MST=261457" in refs[0].detail_url

    html = (
        b"<!doctype html><html><body><a href='/DRF/lawService.do?MST=261457&type=HTML'>"
        b"detail</a></body></html>"
    )
    html_refs = _extract_references(
        html,
        content_type="text/html",
        spec=spec,
        base_url="https://www.law.go.kr/DRF/lawSearch.do",
    )
    assert len(html_refs) == 1
    assert html_refs[0].identifier == "261457"

    article_xml = (
        "<LawSearch><law><법령ID>001971</법령ID>"
        "<조문변경이력상세링크>/DRF/lawService.do?target=lsJoHstInf&amp;ID=001971&amp;JO=000500"
        "</조문변경이력상세링크></law></LawSearch>"
    ).encode()
    article_refs = _extract_references(
        article_xml,
        content_type="application/xml",
        spec=KOREAN_LANE_SPECS[KoreanSourceLane.LAW_CENTER_ARTICLE_HISTORY],
        base_url="https://www.law.go.kr",
    )
    assert len(article_refs) == 1
    assert "target=lsJoHstInf" in article_refs[0].detail_url

    article_json = json.dumps(
        {
            "law": {
                "id": "1",
                "조문정보": {
                    "jo": {
                        "조문변경이력상세링크": "/DRF/lawService.do?target=lsJoHstInf&ID=000183&JO=001103",
                        "조문링크": "/DRF/lawService.do?target=eflaw&MST=270399&JO=001103",
                    }
                },
                "법령정보": {"법령ID": "000183"},
            }
        },
        ensure_ascii=False,
    ).encode()
    article_json_refs = _extract_references(
        article_json,
        content_type="application/json",
        spec=KOREAN_LANE_SPECS[KoreanSourceLane.LAW_CENTER_ARTICLE_HISTORY],
        base_url="https://www.law.go.kr",
    )
    assert len(article_json_refs) == 1
    assert article_json_refs[0].identifier == ""
    assert "target=lsJoHstInf" in article_json_refs[0].detail_url

    elis_html = (
        b"<html><body><a href='javascript:void(0)' "
        b"onclick=\"fnSrchDtls('11410102202059','038'); return false;\">"
        b"local law</a></body></html>"
    )
    elis_refs = _extract_references(
        elis_html,
        content_type="text/html",
        spec=KOREAN_LANE_SPECS[KoreanSourceLane.ELIS_LOCAL],
        base_url="https://www.elis.go.kr/allalr/allAlrList",
    )
    assert len(elis_refs) == 1
    assert elis_refs[0].identifier == "11410102202059"
    assert "selectAlrBdtOne" in elis_refs[0].detail_url
    assert "histNo=038" in elis_refs[0].detail_url

    gazette_json = json.dumps(
        {"ApiTotalService": {"row": [{"cntntSeqNo": "19480001", "pdfFilePath": "/gazette/19480001.pdf"}]}},
        ensure_ascii=False,
    ).encode()
    gazette_refs = _extract_references(
        gazette_json,
        content_type="application/json",
        spec=KOREAN_LANE_SPECS[KoreanSourceLane.GAZETTE],
        base_url="https://apis.data.go.kr/1741000/ApiTotalService",
    )
    assert len(gazette_refs) == 1
    assert gazette_refs[0].identifier == "19480001"
    assert gazette_refs[0].detail_url.endswith("/gazette/19480001.pdf")


def test_source_lane_evidence_stays_typed_until_json_projection() -> None:
    spec = KOREAN_LANE_SPECS[KoreanSourceLane.GAZETTE]
    attempts = (
        SourceLaneAttempt(
            lane=spec.lane.value,
            locator="kr://gazette/list",
            lane_attempt_status="http_error",
            detail={"url": "https://gwanbo.go.kr/example"},
        ),
    )
    evidence = _source_lane_evidence(
        spec=spec,
        locator="kr://gazette/list",
        reason="HTTP status 403",
        attempts=attempts,
        blocking=True,
    )
    assert type(evidence) is SourceLaneSelectionEvidence
    detail = evidence.to_diagnostic_detail()
    assert detail["family"] == "source_lane_selection"
    assert detail["selected_source_lane"] == f"no_source_lane_selected_{spec.lane.value}"
    assert detail["selected_source_locator"] == ""
    assert detail["source_lane_attempts"][0]["lane"] == spec.lane.value


def test_http_failure_is_retained_as_receipt_and_diagnostic() -> None:
    archive = _MemoryArchive()

    class _Forbidden:
        def get(self, url: str, *, timeout_seconds: float) -> KoreanHttpResponse:
            del url, timeout_seconds
            return KoreanHttpResponse(403, b"forbidden", {}, "text/plain")

    stats = sync_korea_corpus(
        archive,
        options=KoreanSyncOptions(
            db_path=_KOREA_ARCHIVE,
            lanes=(KoreanSourceLane.GAZETTE,),
            max_pages=1,
            delay_seconds=0,
            credentials={"LAWVM_KR_GAZETTE_SERVICE_KEY": "secret"},
            run_id="kr-test-http",
        ),
        transport=_Forbidden(),
    )

    assert stats.blocking
    assert stats.receipts[0].status == "http_error"
    assert stats.receipts[0].status_code == 403
    assert stats.diagnostics[0].rule_id == "kr_acquisition_http_error"
    typed_selection = stats.diagnostics[0].source_lane_selection
    assert type(typed_selection) is SourceLaneSelectionEvidence
    projected = typed_selection.to_diagnostic_detail()
    assert projected["family"] == "source_lane_selection"
    assert projected["selected_source_lane"] == (
        f"no_source_lane_selected_{KoreanSourceLane.GAZETTE.value}"
    )
    assert projected["selected_source_locator"] == ""
    assert projected["source_lane_attempts"][0]["lane"] == KoreanSourceLane.GAZETTE.value
    assert projected["source_lane_attempts"][0]["lane_attempt_status"] == "http_error"
    assert stats.diagnostics[0].to_jsonable()["source_lane_selection"] == dict(projected)
    assert "secret" not in stats.receipts[0].url
    raw_error_locators = [locator for locator in archive.values if "/error/403" in locator]
    assert len(raw_error_locators) == 1
    assert archive.values[raw_error_locators[0]] == b"forbidden"
    assert archive.metadata[raw_error_locators[0]]["raw_response_locator"] == raw_error_locators[0]

    class _ForbiddenCounter:
        def __init__(self) -> None:
            self.calls = 0

        def get(self, url: str, *, timeout_seconds: float) -> KoreanHttpResponse:
            del url, timeout_seconds
            self.calls += 1
            return KoreanHttpResponse(403, b"forbidden-again", {}, "text/plain")

    retry_transport = _ForbiddenCounter()
    second = sync_korea_corpus(
        archive,
        options=KoreanSyncOptions(
            db_path=_KOREA_ARCHIVE,
            lanes=(KoreanSourceLane.GAZETTE,),
            max_pages=1,
            delay_seconds=0,
            retry_attempts=0,
            credentials={"LAWVM_KR_GAZETTE_SERVICE_KEY": "secret"},
            run_id="kr-test-http-retry-after-error-cache",
        ),
        transport=retry_transport,
    )
    assert second.blocking
    assert second.cached == 0
    assert retry_transport.calls == 1


def test_transient_http_retry_is_accounted_as_network_requests() -> None:
    archive = _MemoryArchive()

    class _Flaky:
        def __init__(self) -> None:
            self.calls = 0

        def get(self, url: str, *, timeout_seconds: float) -> KoreanHttpResponse:
            del url, timeout_seconds
            self.calls += 1
            if self.calls == 1:
                return KoreanHttpResponse(503, b"busy", {"Retry-After": "0"}, "text/plain")
            return KoreanHttpResponse(200, b'{"items": []}', {"Content-Type": "application/json"}, "application/json")

    transport = _Flaky()
    stats = sync_korea_corpus(
        archive,
        options=KoreanSyncOptions(
            db_path=_KOREA_ARCHIVE,
            lanes=(KoreanSourceLane.GAZETTE,),
            max_pages=1,
            delay_seconds=0,
            retry_attempts=1,
            credentials={"LAWVM_KR_GAZETTE_SERVICE_KEY": "secret"},
            run_id="kr-test-retry",
        ),
        transport=transport,
    )

    assert transport.calls == 2
    assert stats.requests == 2
    assert not stats.blocking
    assert stats.receipts[0].status == "stored"
    assert stats.retries == 1


def test_retry_timer_fields_are_honored_without_sleeping_on_fallback() -> None:
    archive = _MemoryArchive()

    class _TimerFlaky:
        def __init__(self) -> None:
            self.calls = 0

        def get(self, url: str, *, timeout_seconds: float) -> KoreanHttpResponse:
            del url, timeout_seconds
            self.calls += 1
            if self.calls == 1:
                return KoreanHttpResponse(
                    429,
                    b'{"retry_in_ms":0}',
                    {"Content-Type": "application/json"},
                    "application/json",
                )
            return KoreanHttpResponse(200, b'{"items": []}', {"Content-Type": "application/json"}, "application/json")

    transport = _TimerFlaky()
    stats = sync_korea_corpus(
        archive,
        options=KoreanSyncOptions(
            db_path=_KOREA_ARCHIVE,
            lanes=(KoreanSourceLane.GAZETTE,),
            max_pages=1,
            delay_seconds=0,
            retry_attempts=1,
            max_retry_sleep_seconds=1,
            credentials={"LAWVM_KR_GAZETTE_SERVICE_KEY": "secret"},
            run_id="kr-test-retry-timer",
        ),
        transport=transport,
    )

    assert transport.calls == 2
    assert stats.requests == 2
    assert stats.retries == 1
    assert not stats.blocking


def test_repeated_list_page_is_a_blocking_pagination_residual() -> None:
    archive = _MemoryArchive()

    class _RepeatingPages(_FakeTransport):
        pass

    transport = _RepeatingPages()
    stats = sync_korea_corpus(
        archive,
        options=KoreanSyncOptions(
            db_path=_KOREA_ARCHIVE,
            lanes=(KoreanSourceLane.GAZETTE,),
            max_pages=3,
            delay_seconds=0,
            retry_attempts=0,
            credentials={"LAWVM_KR_GAZETTE_SERVICE_KEY": "secret"},
            run_id="kr-test-pagination-stalled",
        ),
        transport=transport,
    )

    assert stats.blocking
    assert stats.stopped_reason == "pagination_stalled"
    diagnostic = next(
        row for row in stats.diagnostics if row.rule_id == "kr_acquisition_pagination_stalled"
    )
    assert diagnostic.metadata["page"] == 2
    assert transport.calls.count(transport.calls[0]) == 1


def test_credential_echo_is_recorded_without_leaking_secret_in_diagnostics() -> None:
    archive = _MemoryArchive()

    class _Echo:
        def get(self, url: str, *, timeout_seconds: float) -> KoreanHttpResponse:
            del url, timeout_seconds
            return KoreanHttpResponse(
                200,
                b'{"items": [], "providerEcho": "secret"}',
                {
                    "Content-Type": "application/json",
                    "Location": "https://provider.example/result?serviceKey=secret",
                },
                "application/json",
            )

    stats = sync_korea_corpus(
        archive,
        options=KoreanSyncOptions(
            db_path=_KOREA_ARCHIVE,
            lanes=(KoreanSourceLane.GAZETTE,),
            max_pages=1,
            delay_seconds=0,
            credentials={"LAWVM_KR_GAZETTE_SERVICE_KEY": "secret"},
            run_id="kr-test-credential-echo",
        ),
        transport=_Echo(),
    )

    assert not stats.blocking
    assert any(d.rule_id == "kr_acquisition_credential_echoed_in_response" for d in stats.diagnostics)
    assert all("secret" not in json.dumps(d.to_jsonable(), ensure_ascii=False) for d in stats.diagnostics)
    assert all("secret" not in json.dumps(metadata, ensure_ascii=False) for metadata in archive.metadata.values())
    assert any(b"secret" in value for value in archive.values.values())


def test_full_launcher_refuses_to_run_without_systemd_memory_cgroup(tmp_path: Path) -> None:
    """The production launcher must never fall back to an ungated process."""

    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    fake_systemd_run = fake_bin / "systemd-run"
    fake_systemd_run.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    fake_systemd_run.chmod(0o755)

    environment = os.environ.copy()
    environment.update(
        {
            "LAWVM_KR_LAW_CENTER_OC": "approved-test-oc",
            "LAWVM_KR_GAZETTE_SERVICE_KEY": "approved-test-gazette-key",
            "LAWVM_KR_ASSEMBLY_SERVICE_KEY": "approved-test-assembly-key",
            "LAWVM_KR_ASSEMBLY_ERACO": "제22대",
            "LAWVM_KR_ASSEMBLY_LIST_URL": "https://assembly.example/list",
            "LAWVM_KR_GOVERNMENT_DRAFT_OC": "approved-test-government-draft-oc",
            "LAWVM_KR_LAW_CENTER_CHANGE_REG_DT": "20250101",
            "LAWVM_KR_LAW_CENTER_ARTICLE_REG_DT": "20250101",
            "LAWVM_KR_UV_BIN": "/bin/true",
            "LAWVM_KR_DB": str(tmp_path / "korea.farchive"),
            "LAWVM_KR_LOG_DIR": str(tmp_path / "logs"),
            "PATH": f"{fake_bin}:{environment.get('PATH', '')}",
        }
    )
    script = Path(__file__).parents[1] / "scripts" / "launch_korea_acquisitions.sh"
    result = subprocess.run(
        ["bash", str(script)],
        cwd=script.parents[1],
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 2
    assert "kr_acquisition_launch_blocked_systemd_user_bus_unavailable" in result.stderr
    assert "kr_acquisition_lane_omitted: data_go_law_list reason=credential_or_query_unavailable" in result.stderr


def test_full_launcher_defaults_to_repository_relative_archive_seam(tmp_path: Path) -> None:
    """The default service command must route through ``data/korea.farchive``.

    The checked-in symlink owns the large-volume placement.  A launcher must
    not resolve that link and persist the backing mount in its service command;
    an explicit ``LAWVM_KR_DB`` remains the only Korea archive override;
    the generic ``LAWVM_CANONICAL_DATA_ROOT`` must not reroute this lane.
    """

    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    calls = tmp_path / "systemd-run.calls"
    fake_systemd_run = fake_bin / "systemd-run"
    fake_systemd_run.write_text(
        f"#!/bin/sh\nprintf '%s\\n' \"$*\" >> {calls!s}\n",
        encoding="utf-8",
    )
    fake_systemd_run.chmod(0o755)

    environment = os.environ.copy()
    environment.update(
        {
            "LAWVM_KR_LANES": "elis_local",
            "LAWVM_KR_UV_BIN": "/bin/true",
            "LAWVM_KR_LOG_DIR": str(tmp_path / "logs"),
            "LAWVM_KR_SYSTEMD_UNIT": "kr-relative-seam-test",
            "LAWVM_KR_RUN_ID": "kr-relative-seam-test",
            "LAWVM_CANONICAL_DATA_ROOT": str(tmp_path / "generic-canonical-decoy"),
            "PATH": f"{fake_bin}:{environment.get('PATH', '')}",
        }
    )
    environment.pop("LAWVM_KR_DB", None)
    script = Path(__file__).parents[1] / "scripts" / "launch_korea_acquisitions.sh"
    result = subprocess.run(
        ["bash", str(script)],
        cwd=script.parents[1],
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0
    assert "kr_acquisition_db=./data/korea.farchive" in result.stdout
    deadline = time.monotonic() + 2.0
    calls_text = ""
    while time.monotonic() < deadline:
        calls_text = calls.read_text(encoding="utf-8")
        if "./data/korea.farchive" in calls_text:
            break
        time.sleep(0.01)
    assert "./data/korea.farchive" in calls_text
    assert "/mnt/" not in calls_text
    assert "@cow_datasets" not in calls_text


def test_full_launcher_explicit_lane_does_not_widen_to_data_go(tmp_path: Path) -> None:
    """An explicit public lane selection must remain an exact lane set."""

    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    calls = tmp_path / "systemd-run.calls"
    fake_systemd_run = fake_bin / "systemd-run"
    fake_systemd_run.write_text(
        f"#!/bin/sh\nprintf '%s\\n' \"$*\" >> {calls!s}\n",
        encoding="utf-8",
    )
    fake_systemd_run.chmod(0o755)

    environment = os.environ.copy()
    environment.update(
        {
            "LAWVM_KR_LANES": "elis_local",
            "LAWVM_KR_DATA_GO_LAW_SERVICE_KEY": "present-but-not-selected",
            "LAWVM_KR_DATA_GO_LAW_QUERY": "민법",
            "LAWVM_KR_UV_BIN": "/bin/true",
            "LAWVM_KR_DB": str(tmp_path / "korea.farchive"),
            "LAWVM_KR_LOG_DIR": str(tmp_path / "logs"),
            "LAWVM_KR_SYSTEMD_UNIT": "kr-explicit-lane-test",
            "LAWVM_KR_RUN_ID": "kr-explicit-lane-test",
            "PATH": f"{fake_bin}:{environment.get('PATH', '')}",
        }
    )
    script = Path(__file__).parents[1] / "scripts" / "launch_korea_acquisitions.sh"
    result = subprocess.run(
        ["bash", str(script)],
        cwd=script.parents[1],
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0
    deadline = time.monotonic() + 2.0
    calls_text = ""
    while time.monotonic() < deadline:
        calls_text = calls.read_text(encoding="utf-8")
        if "--unit=kr-explicit-lane-test" in calls_text:
            break
        time.sleep(0.01)
    assert "--lane elis_local" in calls_text
    assert "--lane data_go_law_list" not in calls_text
    assert "kr_acquisition_lane_omitted" not in result.stderr


def test_full_launcher_refuses_to_run_without_explicit_history_scope(tmp_path: Path) -> None:
    environment = os.environ.copy()
    environment.update(
        {
            "LAWVM_KR_LAW_CENTER_OC": "approved-test-oc",
            "LAWVM_KR_GAZETTE_SERVICE_KEY": "approved-test-gazette-key",
            "LAWVM_KR_ASSEMBLY_SERVICE_KEY": "approved-test-assembly-key",
            "LAWVM_KR_ASSEMBLY_ERACO": "제22대",
            "LAWVM_KR_ASSEMBLY_LIST_URL": "https://assembly.example/list",
            "LAWVM_KR_GOVERNMENT_DRAFT_OC": "approved-test-government-draft-oc",
            "LAWVM_KR_UV_BIN": "/bin/true",
            "LAWVM_KR_DB": str(tmp_path / "korea.farchive"),
            "LAWVM_KR_LOG_DIR": str(tmp_path / "logs"),
        }
    )
    environment.pop("LAWVM_KR_LAUNCH_ALLOW_PARTIAL", None)
    environment.pop("LAWVM_KR_LAW_CENTER_CHANGE_REG_DT", None)
    environment.pop("LAWVM_KR_LAW_CENTER_ARTICLE_REG_DT", None)
    environment.pop("LAWVM_KR_LAW_CENTER_ARTICLE_FROM_REG_DT", None)
    environment.pop("LAWVM_KR_LAW_CENTER_ARTICLE_TO_REG_DT", None)
    environment.pop("LAWVM_KR_LAW_CENTER_ARTICLE_ID", None)
    environment.pop("LAWVM_KR_LAW_CENTER_ARTICLE_JO", None)
    script = Path(__file__).parents[1] / "scripts" / "launch_korea_acquisitions.sh"
    result = subprocess.run(
        ["bash", str(script)],
        cwd=script.parents[1],
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 2
    assert "kr_acquisition_launch_blocked_missing_scope" in result.stderr


def test_full_launcher_reports_credentials_and_scopes_together(tmp_path: Path) -> None:
    """A blocked full run must expose every missing preflight input at once."""

    environment = os.environ.copy()
    environment.update(
        {
            "LAWVM_KR_UV_BIN": "/bin/true",
            "LAWVM_KR_DB": str(tmp_path / "korea.farchive"),
            "LAWVM_KR_LOG_DIR": str(tmp_path / "logs"),
        }
    )
    environment.pop("LAWVM_KR_LAUNCH_ALLOW_PARTIAL", None)
    for name in (
        "LAWVM_KR_LAW_CENTER_OC",
        "LAWVM_KR_GAZETTE_SERVICE_KEY",
        "LAWVM_KR_ASSEMBLY_SERVICE_KEY",
        "LAWVM_KR_ASSEMBLY_ERACO",
        "LAWVM_KR_ASSEMBLY_LIST_URL",
        "LAWVM_KR_GOVERNMENT_DRAFT_OC",
        "LAWVM_KR_LAW_CENTER_CHANGE_REG_DT",
        "LAWVM_KR_LAW_CENTER_ARTICLE_REG_DT",
        "LAWVM_KR_LAW_CENTER_ARTICLE_FROM_REG_DT",
        "LAWVM_KR_LAW_CENTER_ARTICLE_TO_REG_DT",
        "LAWVM_KR_LAW_CENTER_ARTICLE_ID",
        "LAWVM_KR_LAW_CENTER_ARTICLE_JO",
    ):
        environment.pop(name, None)

    script = Path(__file__).parents[1] / "scripts" / "launch_korea_acquisitions.sh"
    result = subprocess.run(
        ["bash", str(script)],
        cwd=script.parents[1],
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 2
    assert "kr_acquisition_launch_blocked_missing_configuration" in result.stderr
    assert "LAWVM_KR_LAW_CENTER_OC" in result.stderr
    assert "LAWVM_KR_LAW_CENTER_CHANGE_REG_DT" in result.stderr
    assert "kr_acquisition_launch_blocked_missing_scope" in result.stderr
