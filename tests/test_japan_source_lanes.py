"""Synthetic tests for Japan bulk, attachment, and House acquisition lanes."""

from __future__ import annotations

from io import BytesIO
import json
from contextlib import contextmanager
from pathlib import Path
import zipfile

import pytest

from lawvm.japan import attachments as attachment_lane
from lawvm.japan import bulk as bulk_lane
from lawvm.japan import house as house_lane
from lawvm.japan.attachments import (
    JapanAttachmentReferenceError,
    JapanAttachmentOptions,
    acquire_japan_attachments,
    _store_members,
    attachment_member_locator,
    expected_attachment_members,
)
from lawvm.japan.attachments import _is_no_attachment_error
from lawvm.japan.bulk import (
    bulk_manifest_locator,
    bulk_member_locator,
    ingest_japan_bulk_xml,
)
from lawvm.japan.house import parse_house_session_menu, parse_house_session_page
from lawvm.japan.house import JapanHouseOptions, acquire_japan_house
from lawvm.japan.models import JPRevisionId, JapanNetworkError, revision_xml_locator
from lawvm.japan.egov_api import JapanHttpResponse
from lawvm.japan.sources import (
    JapanArchiveStateUnknown,
    JapanArchiveWriterBusy,
    JapanArchiveWriterLease,
    open_japan_farchive,
    _latest_acquisition_report_status,
    _latest_writer_report_status,
)


class _Archive:
    def __init__(self) -> None:
        self.items: dict[str, bytes] = {}
        self.metadata: dict[str, dict[str, object]] = {}

    def get(self, locator: str) -> bytes | None:
        return self.items.get(locator)

    def store(
        self,
        locator: str,
        data: bytes,
        *,
        storage_class: str | None = None,
        metadata: dict[str, object] | None = None,
    ) -> str:
        self.items[locator] = data
        self.metadata[locator] = dict(metadata or {})
        return "sha256:test"

    def locators(self, pattern: str = "%") -> list[str]:
        return sorted(self.items)

    def close(self) -> None:
        return None


def _zip_bytes(entries: dict[str, bytes]) -> bytes:
    output = BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        for name, data in entries.items():
            archive.writestr(name, data)
    return output.getvalue()


def test_japan_writer_lease_rejects_a_competing_writer_and_releases(tmp_path: Path) -> None:
    archive_path = tmp_path / "japan.farchive"
    first = JapanArchiveWriterLease(archive_path)
    first.__enter__()
    try:
        with pytest.raises(JapanArchiveWriterBusy, match="writer lease"):
            with JapanArchiveWriterLease(archive_path):
                raise AssertionError("a competing writer must not enter")
    finally:
        first.__exit__(None, None, None)

    with JapanArchiveWriterLease(archive_path):
        pass


def test_japan_writer_lease_composes_with_farchive_store(tmp_path: Path) -> None:
    """The coordination lease must not self-deadlock farchive's write lock."""

    archive_path = tmp_path / "japan.farchive"
    with JapanArchiveWriterLease(archive_path):
        archive = open_japan_farchive(
            archive_path,
            readonly=False,
            allow_create=True,
        )
        try:
            archive.store(
                "jp://test/writer-lease-composition",
                b"writer lease composition",
                storage_class="json",
            )
        finally:
            archive.close()


def test_japan_readers_can_open_beside_the_active_writer(tmp_path: Path) -> None:
    """The writer lease excludes writers, not farchive read-only handles."""

    archive_path = tmp_path / "japan.farchive"
    with JapanArchiveWriterLease(archive_path):
        writer = open_japan_farchive(
            archive_path,
            readonly=False,
            allow_create=True,
        )
        try:
            writer.store(
                "jp://test/concurrent-reader",
                b"reader-visible while writer is open",
                storage_class="json",
            )
            readers = tuple(
                open_japan_farchive(archive_path, readonly=True) for _ in range(3)
            )
            try:
                assert all(
                    reader.get("jp://test/concurrent-reader")
                    == b"reader-visible while writer is open"
                    for reader in readers
                )
            finally:
                for reader in readers:
                    reader.close()
        finally:
            writer.close()


def test_japan_reader_can_open_beside_active_report(
    tmp_path: Path,
) -> None:
    report_locator = "jp://acquisition/run/20260812T000000Z.json"
    archive = open_japan_farchive(
        tmp_path / "japan.farchive", readonly=False, allow_create=True
    )
    try:
        archive.store(
            report_locator,
            json.dumps({"run_id": "20260812T000000Z", "ended_at": None}).encode(),
            storage_class="json",
        )
    finally:
        archive.close()

    ro_archive = open_japan_farchive(
        tmp_path / "japan.farchive", readonly=True, allow_active_report=True
    )
    try:
        assert _latest_acquisition_report_status(ro_archive) == (report_locator, "active")
    finally:
        ro_archive.close()
    concurrent_reader = open_japan_farchive(
        tmp_path / "japan.farchive", readonly=True
    )
    try:
        assert _latest_acquisition_report_status(concurrent_reader) == (
            report_locator,
            "active",
        )
    finally:
        concurrent_reader.close()


def test_japan_reader_state_guard_checks_auxiliary_writer_reports() -> None:
    archive = _Archive()
    locator = "jp://acquisition/attachment/run/20260812T000000Z.json"
    archive.items[locator] = json.dumps(
        {"run_id": "20260812T000000Z", "ended_at": None}
    ).encode()

    assert _latest_writer_report_status(archive) == (locator, "active")


def test_japan_reader_guard_does_not_let_newer_terminal_run_mask_active_run() -> None:
    archive = _Archive()
    archive.items["jp://acquisition/attachment/run/20260812T000000Z.json"] = json.dumps(
        {"run_id": "20260812T000000Z", "ended_at": None}
    ).encode()
    archive.items["jp://acquisition/attachment/run/20260812T010000Z.json"] = json.dumps(
        {"run_id": "20260812T010000Z", "ended_at": "2026-08-12T01:01:00+00:00"}
    ).encode()

    assert _latest_writer_report_status(archive) == (
        "jp://acquisition/attachment/run/20260812T000000Z.json",
        "active",
    )


def test_japan_reader_guard_rejects_non_timestamp_terminal_marker() -> None:
    archive = _Archive()
    archive.items["jp://acquisition/run/20260812T000000Z.json"] = json.dumps(
        {"run_id": "20260812T000000Z", "ended_at": "finished"}
    ).encode()

    with pytest.raises(JapanArchiveStateUnknown, match="ISO-8601"):
        _latest_writer_report_status(archive)


def test_japan_reader_state_guard_checks_bulk_progress_manifest() -> None:
    archive = _Archive()
    locator = bulk_manifest_locator("abc123")
    archive.items[locator] = json.dumps(
        {"zip_sha256": "abc123", "ended_at": None}
    ).encode()

    assert _latest_writer_report_status(archive) == (locator, "active")


def test_bulk_ingest_preserves_members_and_manifest(tmp_path: Path) -> None:
    revision = "503AC0000000036_20240607_506AC0000000046"
    zip_path = tmp_path / "all_xml.zip"
    zip_path.write_bytes(
        _zip_bytes(
            {
                f"{revision}.xml": b"<Law><LawBody/></Law>",
                "README.txt": b"not a legal XML member",
            }
        )
    )
    archive = _Archive()
    report = ingest_japan_bulk_xml(archive, zip_path, progress_every=10)

    assert report.member_count == 2
    assert report.xml_member_count == 1
    assert report.stored_member_count == 1
    assert report.canonical_linked_count == 1
    assert report.canonical_conflict_count == 0
    assert report.ignored_member_count == 1
    assert report.failure_count == 0
    assert any(locator.endswith("/manifest.json") for locator in archive.items)
    assert any(
        archive.metadata[locator].get("law_revision_id") == revision
        for locator in archive.metadata
    )
    assert bulk_manifest_locator(report.zip_sha256) in archive.items
    assert bulk_member_locator(report.zip_sha256, f"{revision}.xml") in archive.items
    assert revision_xml_locator(JPRevisionId.parse(revision)) in archive.items


def test_bulk_member_loop_failure_is_terminally_receipted(
    monkeypatch, tmp_path: Path
) -> None:
    zip_path = tmp_path / "broken.zip"
    zip_path.write_bytes(b"not actually opened")

    class BrokenZip:
        def __init__(self, _path: Path) -> None:
            pass

        def infolist(self) -> list[object]:
            raise RuntimeError("synthetic member-loop failure")

        def close(self) -> None:
            pass

    monkeypatch.setattr(bulk_lane.zipfile, "ZipFile", BrokenZip)
    archive = _Archive()
    with pytest.raises(RuntimeError, match="synthetic member-loop failure"):
        ingest_japan_bulk_xml(archive, zip_path)

    manifests = [
        locator
        for locator in archive.items
        if locator.startswith("jp://source/egov/bulk/")
        and locator.endswith("/manifest.json")
    ]
    assert manifests
    payload = json.loads(archive.items[manifests[0]])
    assert payload["ended_at"]
    assert payload["failures"][0]["rule_id"] == "japan_bulk_unhandled_exception"


def test_attachment_members_remain_separate_source_objects() -> None:
    revision = JPRevisionId.parse("503AC0000000036_20240607_506AC0000000046")
    archive = _Archive()
    raw = _zip_bytes({"./pict/form.pdf": b"%PDF-test", "./pict/figure.jpg": b"jpg"})
    names = _store_members(archive, revision, raw, "https://example.invalid/attachment")

    assert names == ["./pict/form.pdf", "./pict/figure.jpg"]
    assert attachment_member_locator(revision, "./pict/form.pdf") in archive.items
    assert archive.metadata[attachment_member_locator(revision, "./pict/form.pdf")][
        "source_role"
    ] == "egov_attachment_source"


def test_attachment_404003_is_a_typed_no_attachment_response() -> None:
    error = JapanNetworkError(
        url="https://example.invalid/attachment/x",
        reason="HTTP status 400",
        status_code=400,
        content_type="application/json",
        body_preview='{"code":"404003","message":"no attachment"}',
    )
    assert _is_no_attachment_error(error)


def test_attachment_acquisition_persists_response_and_retry_accounting(monkeypatch, tmp_path: Path) -> None:
    revision = "401AC0000000001_20240110_000000000000000"
    history = {
        "law_info": {
            "law_id": "401AC0000000001",
            "law_num": "令和六年法律第一号",
            "law_type": "Act",
        },
        "revisions": [
            {
                "law_revision_id": revision,
                "law_type": "Act",
                "law_title": "試験法",
                "amendment_law_id": "000000000000000",
            }
        ],
    }
    archive = _Archive()
    archive.items["jp://law/401AC0000000001/history.json"] = json.dumps(
        history, ensure_ascii=False
    ).encode()
    archive.items[revision_xml_locator(JPRevisionId.parse(revision))] = b"<Law/>"

    class FakeClient:
        base_url = "https://example.invalid/api/2"

        def __init__(self, **_kwargs: object) -> None:
            pass

        def fetch_revision_attachments_response(
            self, revision_id: JPRevisionId
        ) -> JapanHttpResponse:
            body = b'{"code":"404003","message":"no attachment"}'
            return JapanHttpResponse(
                url=f"{self.base_url}/law_file/attachment/{revision_id.raw}",
                status_code=400,
                content_type="application/json",
                body=body,
                body_digest="sha256:404003",
                body_preview=body.decode(),
            )

    monkeypatch.setattr(attachment_lane, "JapanApiClient", FakeClient)
    monkeypatch.setattr(
        attachment_lane,
        "open_japan_farchive",
        lambda *args, **kwargs: archive,
    )
    report = acquire_japan_attachments(
        JapanAttachmentOptions(db_path=tmp_path / "japan.farchive", min_interval_seconds=0)
    )
    assert report.no_attachment == 1
    assert report.failures[0].disposition == "publisher_not_found"
    assert report.phase_terminal_counts["publisher_not_found"] == 1
    assert any("response/" in locator for locator in archive.items)


def test_attachment_setup_failure_is_terminally_receipted(
    monkeypatch, tmp_path: Path
) -> None:
    archive = _Archive()

    def broken_candidates(*_args: object, **_kwargs: object) -> list[JPRevisionId]:
        raise RuntimeError("synthetic attachment setup failure")

    monkeypatch.setattr(attachment_lane, "_revision_candidates", broken_candidates)
    monkeypatch.setattr(
        attachment_lane, "open_japan_farchive", lambda *args, **kwargs: archive
    )
    with pytest.raises(RuntimeError, match="synthetic attachment setup failure"):
        acquire_japan_attachments(
            JapanAttachmentOptions(
                db_path=tmp_path / "japan.farchive", min_interval_seconds=0
            )
        )

    reports = [
        json.loads(data)
        for locator, data in archive.items.items()
        if locator.startswith("jp://acquisition/attachment/run/")
        and locator.endswith(".json")
        and "/failure/" not in locator
        and not locator.endswith("retry_queue.json")
    ]
    assert reports and reports[-1]["ended_at"]
    assert reports[-1]["failures"][0]["rule_id"] == "japan_attachment_unhandled_exception"


def test_house_setup_failure_is_terminally_receipted(
    monkeypatch, tmp_path: Path
) -> None:
    archive = _Archive()

    @contextmanager
    def fake_writer(_destination: Path):
        yield archive

    monkeypatch.setattr(house_lane, "open_japan_farchive_writer", fake_writer)
    monkeypatch.setattr(
        house_lane,
        "_egov_amending_law_numbers",
        lambda _archive: (_ for _ in ()).throw(
            RuntimeError("synthetic House setup failure")
        ),
    )
    with pytest.raises(RuntimeError, match="synthetic House setup failure"):
        acquire_japan_house(
            JapanHouseOptions(db_path=tmp_path / "japan.farchive", from_egov_history=True)
        )

    payload = json.loads(
        archive.items["jp://acquisition/japan-house-latest.json"]
    )
    assert payload["ended_at"]
    assert payload["failures"][0]["rule_id"] == "japan_house_unhandled_exception"


def test_attachment_zip_path_traversal_is_rejected() -> None:
    revision = JPRevisionId.parse("503AC0000000036_20240607_506AC0000000046")
    archive = _Archive()
    raw = _zip_bytes({"../escape.pdf": b"bad"})
    with pytest.raises(RuntimeError, match="path_traversal"):
        _store_members(archive, revision, raw, "https://example.invalid/attachment")


def test_attachment_expectations_are_observational_and_role_typed() -> None:
    expectations = expected_attachment_members(
        b'<Law><Table src="pict/table.pdf"/><Fig href="pict/figure.jpg"/></Law>'
    )
    assert [(item.name, item.role) for item in expectations] == [
        ("pict/figure.jpg", "figure"),
        ("pict/table.pdf", "table"),
    ]


def test_attachment_expectation_parse_failure_is_typed() -> None:
    with pytest.raises(JapanAttachmentReferenceError, match="REFERENCE_UNRESOLVED"):
        expected_attachment_members(b"<Law>")


def test_house_parsers_retain_session_and_enacted_text_identity() -> None:
    menu = """
      <a href="kaiji213_l.htm">第213回国会（常会）</a>
      <a href="kaiji1_l.htm">第1回国会（特別会）</a>
    """.encode()
    sessions = parse_house_session_menu(menu)
    assert [session.session_number for session in sessions] == [213, 1]

    page = """
      <table><tr><th>公布年月日</th><th>番号</th><th>法律名</th><th>本文</th></tr>
      <tr><td>令和6年6月7日</td><td>46</td>
      <td>令和六年法律第四十六号情報通信技術の活用による法律</td>
      <td><a href="housei/21320240607046.htm">本文</a></td></tr></table>
    """.encode()
    acts = parse_house_session_page(page, session_number=213)
    assert len(acts) == 1
    assert acts[0].law_number == "令和六年法律第四十六号"
    assert acts[0].text_url.endswith("housei/21320240607046.htm")


def test_house_parser_handles_declared_shift_jis_and_split_act_number() -> None:
    page = """
      <meta http-equiv="Content-Type" content="text/html; charset=Shift_JIS">
      <table><tr><td>令和 6年 6月 7日</td><td>46</td>
      <td>情報通信技術の活用による法律</td>
      <td><a href="21320240607046.htm">本文</a></td></tr></table>
    """.encode("cp932")

    acts = parse_house_session_page(
        page,
        session_number=213,
        base_url="https://www.shugiin.go.jp/internet/itdb_housei.nsf/html/housei/kaiji213_l.htm",
    )

    assert acts[0].law_number == "令和六年法律第四十六号"
    assert acts[0].text_url.endswith("/housei/21320240607046.htm")
