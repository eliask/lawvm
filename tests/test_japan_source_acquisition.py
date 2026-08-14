"""Synthetic source-waist and resume tests for the Japan frontend."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor as RealThreadPoolExecutor
import json
import threading
import time
from typing import Callable

import pytest

import lawvm.japan.acquisition as acquisition

from lawvm.japan.models import (
    JPRevisionId,
    JapanApiPayloadError,
    JapanRevisionIdError,
    catalog_page_locator,
    law_history_locator,
    parse_law_history,
    parse_law_page,
    revision_xml_locator,
    JPLawIdentity,
    JPRevisionRecord,
)
from lawvm.japan.acquisition import (
    JapanAcquisitionOptions,
    JapanAcquisitionReport,
    _acquire_histories,
    _acquire_revision_xml,
    _fetch_history,
)
from lawvm.japan.egov_api import JapanHttpResponse
from lawvm.japan.census import build_japan_source_census


def test_revision_id_preserves_effective_date_and_baseline() -> None:
    baseline = JPRevisionId.parse("105DF0000000337_18721109_000000000000000")
    assert baseline.law_id == "105DF0000000337"
    assert baseline.effective_date.isoformat() == "1872-11-09"
    assert baseline.is_baseline
    assert revision_xml_locator(baseline).endswith(
        "/105DF0000000337_18721109_000000000000000.xml"
    )


def test_revision_id_rejects_invalid_shape() -> None:
    with pytest.raises(JapanRevisionIdError):
        JPRevisionId.parse("not-a-revision")


def test_catalog_and_history_become_typed_carriers() -> None:
    catalog = {
        "total_count": 1,
        "count": 1,
        "next_offset": None,
        "laws": [
            {
                "law_info": {
                    "law_id": "503AC0000000036",
                    "law_num": "令和三年法律第三十六号",
                    "law_type": "Act",
                    "promulgation_date": "2021-05-19",
                },
                "current_revision_info": {
                    "law_revision_id": "503AC0000000036_20240607_506AC0000000046",
                    "law_title": "デジタル庁設置法",
                },
            }
        ],
    }
    page = parse_law_page(
        json.dumps(catalog, ensure_ascii=False).encode(),
        endpoint="https://example.invalid/laws",
        offset=0,
        limit=100,
    )
    assert page.total_count == 1
    assert page.laws[0].law_id == "503AC0000000036"

    history = {
        "law_info": {
            "law_id": "503AC0000000036",
            "law_num": "令和三年法律第三十六号",
            "law_type": "Act",
            "promulgation_date": "2021-05-19",
        },
        "revisions": [
            {
                "law_revision_id": "503AC0000000036_20240607_506AC0000000046",
                "law_type": "Act",
                "law_title": "デジタル庁設置法",
                "amendment_law_id": "506AC0000000046",
                "amendment_enforcement_date": "2024-06-07",
                "mission": "New",
            }
        ],
    }
    parsed = parse_law_history(
        json.dumps(history, ensure_ascii=False).encode(),
        endpoint="https://example.invalid/law_revisions/503AC0000000036",
    )
    assert parsed.revisions[0].revision_id.amendment_law_id == "506AC0000000046"
    assert law_history_locator(parsed.law.law_id) == (
        "jp://law/503AC0000000036/history.json"
    )
    assert catalog_page_locator(0, 100) == "jp://api/laws?offset=0&limit=100"


def test_malformed_api_payload_retains_an_excerpt() -> None:
    with pytest.raises(JapanApiPayloadError) as caught:
        parse_law_history(
            b'{"law_info": {"law_id": "x", "law_num": "x", "law_type": "Act"}, "revisions": "bad"}',
            endpoint="https://example.invalid/law_revisions/x",
        )
    assert "revisions must be an array" in str(caught.value)
    assert caught.value.payload_excerpt


def test_history_fallback_records_law_id_and_encoded_law_number_rungs() -> None:
    catalogued = {
        "law_info": {
            "law_id": "503AC0000000036",
            "law_num": "令和三年法律第三十六号",
            "law_type": "Act",
            "promulgation_date": "2021-05-19",
        },
        "revisions": [
            {
                "law_revision_id": "503AC0000000036_20240607_506AC0000000046",
                "law_type": "Act",
                "law_title": "試験法",
                "amendment_law_id": "506AC0000000046",
            }
        ],
    }
    raw = json.dumps(catalogued, ensure_ascii=False).encode()

    class FakeClient:
        base_url = "https://example.invalid/api/2"

        def fetch_history_response(self, identifier: str) -> JapanHttpResponse:
            if identifier == "503AC0000000036":
                body = b'{"code":"404003","message":"missing"}'
                return JapanHttpResponse(
                    url=f"{self.base_url}/law_revisions/{identifier}",
                    status_code=400,
                    content_type="application/json",
                    body=body,
                    body_digest="digest-400",
                    body_preview=body.decode(),
                )
            return JapanHttpResponse(
                url=f"{self.base_url}/law_revisions/{identifier}",
                status_code=200,
                content_type="application/json",
                body=raw,
                body_digest="digest-200",
                body_preview=raw[:400].decode(),
            )

    law = parse_law_page(
        json.dumps(
            {
                "total_count": 1,
                "next_offset": None,
                "laws": [
                    {
                        "law_info": catalogued["law_info"],
                        "current_revision_info": {
                            "law_revision_id": "503AC0000000036_20240607_506AC0000000046",
                            "law_title": "試験法",
                        },
                    }
                ],
            },
            ensure_ascii=False,
        ).encode(),
        endpoint="https://example.invalid/laws",
        offset=0,
        limit=100,
    ).laws[0]
    result = _fetch_history(FakeClient(), law)
    assert result.failure is None
    assert result.selected_attempt == 2
    assert [attempt.identifier_form for attempt in result.attempts] == [
        "law_id",
        "encoded_law_num",
    ]
    assert result.history is not None


def test_revision_acquisition_releases_completed_futures_with_bounded_window(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Archive:
        def __init__(self) -> None:
            self.items: dict[str, bytes] = {}

        def get(self, locator: str) -> bytes | None:
            return self.items.get(locator)

        def locators(self, pattern: str = "%") -> list[str]:
            if pattern == "jp://law/%/revision/%.xml":
                return [key for key in self.items if key.endswith(".xml")]
            return list(self.items)

        def store(
            self,
            locator: str,
            data: bytes,
            *,
            storage_class: str | None = None,
            metadata: dict[str, object] | None = None,
        ) -> str:
            self.items[locator] = data
            return "sha256:test"

    class Client:
        base_url = "https://example.invalid/api/2"

        def fetch_revision_xml_response(
            self, revision_id: JPRevisionId
        ) -> JapanHttpResponse:
            time.sleep(0.005)
            body = f"<Law id='{revision_id.raw}'/>".encode()
            return JapanHttpResponse(
                url=f"{self.base_url}/law_file/xml/{revision_id.raw}",
                status_code=200,
                content_type="application/xml",
                body=body,
                body_digest="digest",
                body_preview=body.decode(),
            )

    class TrackingPool(RealThreadPoolExecutor):
        last: "TrackingPool | None" = None

        def __init__(self, *, max_workers: int) -> None:
            super().__init__(max_workers=max_workers)
            self._tracking_lock = threading.Lock()
            self.submitted = 0
            self.completed = 0
            self.peak_outstanding = 0
            TrackingPool.last = self

        def submit(
            self,
            fn: Callable[..., object],
            /,
            *args: object,
            **kwargs: object,
        ):  # type: ignore[no-untyped-def]
            with self._tracking_lock:
                self.submitted += 1
                outstanding = self.submitted - self.completed
                self.peak_outstanding = max(self.peak_outstanding, outstanding)
            future = super().submit(fn, *args, **kwargs)

            def mark_completed(_future: object) -> None:
                with self._tracking_lock:
                    self.completed += 1

            future.add_done_callback(mark_completed)
            return future

    monkeypatch.setattr(acquisition, "ThreadPoolExecutor", TrackingPool)
    revisions = tuple(
        JPRevisionRecord.from_payload(
            {
                "law_revision_id": (
                    f"401AC0000000001_2024{index:02d}01_506AC{index:010d}"
                ),
                "law_type": "Act",
                "law_title": "試験法",
                "amendment_law_id": f"506AC{index:010d}",
            },
            endpoint="https://example.invalid/revision",
        )
        for index in range(1, 13)
    )
    report = JapanAcquisitionReport(
        run_id="bounded-revision-test",
        destination="memory",
        started_at="now",
    )

    _acquire_revision_xml(
        Archive(),
        Client(),
        list(revisions),
        JapanAcquisitionOptions(workers=2, min_interval_seconds=0, progress_every=100),
        report,
        "jp://acquisition/run/bounded-revision-test.json",
    )

    assert report.revisions_fetched == len(revisions)
    assert TrackingPool.last is not None
    assert TrackingPool.last.peak_outstanding <= 8


def test_revision_only_retry_reuses_cached_histories_as_worklist_context() -> None:
    class Archive:
        def __init__(self) -> None:
            self.items: dict[str, bytes] = {}

        def get(self, locator: str) -> bytes | None:
            return self.items.get(locator)

        def locators(self, pattern: str = "%") -> list[str]:
            return list(self.items)

        def store(
            self,
            locator: str,
            data: bytes,
            *,
            storage_class: str | None = None,
            metadata: dict[str, object] | None = None,
        ) -> str:
            self.items[locator] = data
            return "sha256:test"

    law_id = "401AC0000000001"
    revision_id = f"{law_id}_20240101_506AC0000000001"
    history_locator = law_history_locator(law_id)
    revision_locator = revision_xml_locator(JPRevisionId.parse(revision_id))
    archive = Archive()
    archive.items[history_locator] = json.dumps(
        {
            "law_info": {
                "law_id": law_id,
                "law_num": "令和六年法律第一号",
                "law_type": "Act",
            },
            "revisions": [
                {
                    "law_revision_id": revision_id,
                    "law_type": "Act",
                    "law_title": "試験法",
                    "amendment_law_id": "506AC0000000001",
                }
            ],
        },
        ensure_ascii=False,
    ).encode()
    archive.items["jp://acquisition/retry_queue.json"] = json.dumps(
        {
            "run_id": "source-run",
            "manifest_locator": "jp://acquisition/run/source-run/manifest.json",
            "manifest_digest": "digest",
            "manifest_schema_version": "japan_acquisition_manifest.v1",
            "items": [
                {
                    "phase": "revision_xml",
                    "locator": revision_locator,
                    "rule_id": "japan_revision_xml_fetch_failed",
                    "disposition": "transport_retryable",
                }
            ],
            "count": 1,
        }
    ).encode()
    law = JPLawIdentity(
        law_id=law_id,
        law_num="令和六年法律第一号",
        law_type="Act",
        promulgation_date=None,
        title="試験法",
        current_revision_id=revision_id,
    )
    report = JapanAcquisitionReport(
        run_id="revision-only-retry",
        destination="memory",
        started_at="now",
        retry_only=True,
    )

    class Client:
        base_url = "https://example.invalid/api/2"

        def fetch_history_response(self, identifier: str) -> JapanHttpResponse:
            raise AssertionError(f"revision-only retry must not fetch history: {identifier}")

    histories = _acquire_histories(
        archive,
        Client(),
        [law],
        JapanAcquisitionOptions(workers=1, min_interval_seconds=0, retry_only=True),
        report,
        "jp://acquisition/run/revision-only-retry.json",
    )

    assert [history.law.law_id for history in histories] == [law_id]
    assert report.histories_cached == 1
    assert report.failures == []


def test_unexpected_history_worker_failure_is_a_retryable_owned_receipt() -> None:
    class Archive:
        def __init__(self) -> None:
            self.items: dict[str, bytes] = {}

        def get(self, locator: str) -> bytes | None:
            return self.items.get(locator)

        def locators(self, pattern: str = "%") -> list[str]:
            return list(self.items)

        def store(
            self,
            locator: str,
            data: bytes,
            *,
            storage_class: str | None = None,
            metadata: dict[str, object] | None = None,
        ) -> str:
            self.items[locator] = data
            return "sha256:test"

    class CrashingClient:
        base_url = "https://example.invalid/api/2"

        def fetch_history_response(self, identifier: str) -> JapanHttpResponse:
            raise RuntimeError(f"synthetic worker crash for {identifier}")

    law = JPLawIdentity(
        law_id="401AC0000000001",
        law_num="令和六年法律第一号",
        law_type="Act",
        promulgation_date=None,
        title="試験法",
        current_revision_id="",
    )
    archive = Archive()
    report = JapanAcquisitionReport(
        run_id="worker-history",
        destination="test",
        started_at="now",
    )

    histories = _acquire_histories(
        archive,
        CrashingClient(),
        [law],
        JapanAcquisitionOptions(
            workers=1,
            min_interval_seconds=0,
            progress_every=100,
            history_circuit_breaker=64,
        ),
        report,
        "jp://acquisition/run/worker-history.json",
    )

    assert histories == []
    assert len(report.failures) == 1
    failure = report.failures[0]
    assert failure.rule_id == "japan_history_worker_failed"
    assert failure.disposition == "transport_retryable"
    assert "RuntimeError" in failure.detail
    attempts = json.loads(
        archive.items[
            "jp://acquisition/run/worker-history/history/"
            "401AC0000000001/attempts.json"
        ]
    )
    assert attempts["attempts"][0]["disposition"] == "worker_failed"


def test_unexpected_revision_worker_failure_is_a_retryable_owned_receipt() -> None:
    class Archive:
        def __init__(self) -> None:
            self.items: dict[str, bytes] = {}

        def get(self, locator: str) -> bytes | None:
            return self.items.get(locator)

        def locators(self, pattern: str = "%") -> list[str]:
            return [
                locator
                for locator in self.items
                if locator.endswith(".xml")
            ]

        def store(
            self,
            locator: str,
            data: bytes,
            *,
            storage_class: str | None = None,
            metadata: dict[str, object] | None = None,
        ) -> str:
            self.items[locator] = data
            return "sha256:test"

    class CrashingClient:
        base_url = "https://example.invalid/api/2"

        def fetch_revision_xml_response(
            self, revision_id: JPRevisionId
        ) -> JapanHttpResponse:
            raise RuntimeError(f"synthetic worker crash for {revision_id.raw}")

    revision = JPRevisionRecord.from_payload(
        {
            "law_revision_id": "401AC0000000001_20240101_506AC0000000001",
            "law_type": "Act",
            "law_title": "試験法",
            "amendment_law_id": "506AC0000000001",
        },
        endpoint="https://example.invalid/revision",
    )
    archive = Archive()
    report = JapanAcquisitionReport(
        run_id="worker-revision",
        destination="test",
        started_at="now",
    )

    _acquire_revision_xml(
        archive,
        CrashingClient(),
        [revision],
        JapanAcquisitionOptions(
            workers=1,
            min_interval_seconds=0,
            progress_every=100,
        ),
        report,
        "jp://acquisition/run/worker-revision.json",
    )

    assert report.revisions_fetched == 0
    assert len(report.failures) == 1
    failure = report.failures[0]
    assert failure.rule_id == "japan_revision_xml_worker_failed"
    assert failure.disposition == "transport_retryable"
    assert "RuntimeError" in failure.detail
    assert failure.locator == revision_xml_locator(revision.revision_id)


def test_history_circuit_breaker_receipts_unsubmitted_laws() -> None:
    class Archive:
        def __init__(self) -> None:
            self.items: dict[str, bytes] = {}

        def get(self, locator: str) -> bytes | None:
            return self.items.get(locator)

        def locators(self, pattern: str = "%") -> list[str]:
            return list(self.items)

        def store(
            self,
            locator: str,
            data: bytes,
            *,
            storage_class: str | None = None,
            metadata: dict[str, object] | None = None,
        ) -> str:
            self.items[locator] = data
            return "sha256:test"

    class FailingClient:
        base_url = "https://example.invalid/api/2"

        def fetch_history_response(self, identifier: str) -> JapanHttpResponse:
            body = b'{"code":"404003","message":"missing"}'
            return JapanHttpResponse(
                url=f"{self.base_url}/law_revisions/{identifier}",
                status_code=400,
                content_type="application/json",
                body=body,
                body_digest="same",
                body_preview=body.decode(),
            )

    laws = [
        JPLawIdentity(
            law_id=f"401AC00000000{index}",
            law_num=f"令和六年法律第{index}号",
            law_type="Act",
            promulgation_date=None,
            title="試験法",
            current_revision_id="",
        )
        for index in range(1, 7)
    ]
    archive = Archive()
    report = JapanAcquisitionReport(
        run_id="test-run",
        destination="test",
        started_at="now",
    )
    histories = _acquire_histories(
        archive,
        FailingClient(),
        laws,
        JapanAcquisitionOptions(
            workers=1,
            min_interval_seconds=0,
            progress_every=100,
            history_circuit_breaker=1,
        ),
        report,
        "jp://acquisition/run/test-run.json",
    )
    assert histories == []
    assert report.history_circuit_breaker_triggers == 1
    assert report.history_circuit_breaker_pending == 2
    assert report.history_requested == 6
    assert sum(
        b"japan_history_circuit_breaker_pending" in value
        for key, value in archive.items.items()
        if "/failure/" in key
    ) == 2


def test_source_census_marks_missing_amending_work_without_promoting_checkpoint() -> None:
    history = {
        "law_info": {
            "law_id": "401AC0000000001",
            "law_num": "令和六年法律第一号",
            "law_type": "Act",
        },
        "revisions": [
            {
                "law_revision_id": "401AC0000000001_20240101_000000000000002",
                "law_type": "Act",
                "law_title": "試験法",
                "amendment_law_id": "000000000000002",
            }
        ],
    }

    class Archive:
        def __init__(self) -> None:
            self.items = {
                "jp://law/401AC0000000001/history.json": json.dumps(history).encode(),
                "jp://law/401AC0000000001/revision/401AC0000000001_20240101_000000000000002.xml": b"<Law/>",
            }

        def get(self, locator: str) -> bytes | None:
            return self.items.get(locator)

        def locators(self, pattern: str = "%") -> list[str]:
            if pattern == "jp://law/%/history.json":
                return [key for key in self.items if key.endswith("/history.json")]
            if pattern == "jp://law/%/revision/%.xml":
                return [key for key in self.items if "/revision/" in key]
            return list(self.items)

    summary = build_japan_source_census(Archive())
    assert summary.outcome_counts == {"source_missing_after_egov_history": 1}
    assert summary.projection_role == "legacy_acquisition_projection"
    assert summary.as_dict()["replay_authorized"] is False
    assert summary.as_dict()["scope_cap_receipt"] == "not_capped"
    row = summary.transitions[0]
    assert row.initial_state_kind == "not_initial"
    assert row.source_disposition == "observed_checkpoint_only"
    assert row.as_dict()["replay_authorized"] is False


def test_source_census_promotes_exact_house_text_as_a_source_lane() -> None:
    history = {
        "law_info": {
            "law_id": "401AC0000000001",
            "law_num": "令和六年法律第一号",
            "law_type": "Act",
        },
        "revisions": [
            {
                "law_revision_id": "401AC0000000001_20240101_000000000000002",
                "law_type": "Act",
                "law_title": "試験法",
                "amendment_law_id": "000000000000002",
                "amendment_law_num": "令和六年法律第一号",
            }
        ],
    }
    record_locator = "jp://source/house/act/test/record.json"
    text_locator = "jp://source/house/act/test/text.html"

    class Archive:
        def __init__(self) -> None:
            self.items = {
                "jp://law/401AC0000000001/history.json": json.dumps(
                    history, ensure_ascii=False
                ).encode(),
                record_locator: json.dumps(
                    {"law_number": "令和六年法律第一号", "text_locator": text_locator},
                    ensure_ascii=False,
                ).encode(),
                text_locator: b"<html>enacted Act</html>",
            }

        def get(self, locator: str) -> bytes | None:
            return self.items.get(locator)

        def locators(self, pattern: str = "%") -> list[str]:
            if pattern == "jp://law/%/history.json":
                return [key for key in self.items if key.endswith("/history.json")]
            if pattern == "jp://law/%/revision/%.xml":
                return []
            if pattern == "jp://source/house/act/%/record.json":
                return [record_locator]
            return list(self.items)

    summary = build_japan_source_census(Archive())
    assert summary.outcome_counts == {"source_exact_house_enacted": 1}
    row = summary.transitions[0]
    assert row.house_enacted_text_available
    assert row.source_disposition == "house_enacted_act_text"


def test_source_census_scope_cap_retains_omitted_row_receipt() -> None:
    history = {
        "law_info": {
            "law_id": "401AC0000000001",
            "law_num": "令和六年法律第一号",
            "law_type": "Act",
        },
        "revisions": [
            {
                "law_revision_id": (
                    "401AC0000000001_20240101_000000000000001"
                ),
                "law_type": "Act",
                "law_title": "試験法",
                "amendment_law_id": "000000000000001",
            },
            {
                "law_revision_id": (
                    "401AC0000000001_20240201_000000000000002"
                ),
                "law_type": "Act",
                "law_title": "試験法",
                "amendment_law_id": "000000000000002",
            },
        ],
    }

    class Archive:
        def get(self, locator: str) -> bytes | None:
            if locator.endswith("/history.json"):
                return json.dumps(history).encode()
            return None

        def locators(self, pattern: str = "%") -> list[str]:
            if pattern == "jp://law/%/history.json":
                return ["jp://law/401AC0000000001/history.json"]
            return []

    summary = build_japan_source_census(Archive(), max_rows=1)
    assert len(summary.transitions) == 1
    assert summary.total_transition_count == 2
    assert summary.omitted_transition_count == 1
    assert summary.as_dict()["scope_cap_receipt"] == "retained_prefix_with_omitted_rows"
