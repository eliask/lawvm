"""Read-only acquisition report/manifest/retry conservation tests."""

from __future__ import annotations

import fnmatch
import json
from argparse import Namespace

import pytest

from lawvm.japan import cli as japan_cli
from lawvm.japan.acquisition import (
    JapanAcquisitionManifest,
    JapanAcquisitionOptions,
    JapanAcquisitionReport,
    _store_manifest,
    _store_report,
    acquisition_manifest_locator,
)
from lawvm.japan.acquisition_audit import audit_japan_acquisition_run
from lawvm.japan.models import JPFetchFailure, content_digest


class Archive:
    def __init__(self) -> None:
        self.items: dict[str, bytes] = {}

    def get(self, locator: str) -> bytes | None:
        return self.items.get(locator)

    def locators(self, pattern: str = "%") -> list[str]:
        return sorted(
            locator
            for locator in self.items
            if fnmatch.fnmatchcase(locator, pattern.replace("%", "*"))
        )

    def store(
        self,
        locator: str,
        data: bytes,
        *,
        storage_class: str | None = None,
        metadata: dict[str, object] | None = None,
    ) -> str:
        self.items[locator] = data
        return content_digest(data)

    def close(self) -> None:
        return None


def _manifest(archive: Archive, run_id: str) -> str:
    manifest = JapanAcquisitionManifest.from_options(
        run_id=run_id,
        destination="data/japan.farchive",
        started_at="2026-08-12T00:00:00+00:00",
        api_base_url="https://example.invalid/api/2",
        options=JapanAcquisitionOptions(min_interval_seconds=0.0),
    )
    return _store_manifest(archive, manifest)


def test_acquisition_audit_accepts_conserved_complete_run() -> None:
    archive = Archive()
    run_id = "20260812T000000000000Z"
    manifest_digest = _manifest(archive, run_id)
    report = JapanAcquisitionReport(
        run_id=run_id,
        destination="data/japan.farchive",
        started_at="2026-08-12T00:00:00+00:00",
        ended_at="2026-08-12T00:01:00+00:00",
        catalog_laws=1,
        catalog_expected_laws=1,
        catalog_terminal_status="complete",
        manifest_locator=acquisition_manifest_locator(run_id),
        manifest_digest=manifest_digest,
        phase_terminal_counts={"catalog": {"fetched": 1}},
    )
    _store_report(archive, f"jp://acquisition/run/{run_id}.json", report)

    audit = audit_japan_acquisition_run(archive)

    assert audit.clean
    assert audit.report_status == "complete"
    assert audit.manifest_status == "valid"
    assert audit.retry_queue_status == "valid"
    assert audit.failure_locator_count == 0


def test_acquisition_audit_marks_retry_only_scope_without_full_request_mismatch() -> None:
    archive = Archive()
    run_id = "20260812T000000000005Z"
    manifest_digest = _manifest(archive, run_id)
    report = JapanAcquisitionReport(
        run_id=run_id,
        destination="data/japan.farchive",
        started_at="2026-08-12T00:00:00+00:00",
        ended_at="2026-08-12T00:01:00+00:00",
        retry_only=True,
        catalog_laws=1,
        catalog_expected_laws=1,
        catalog_terminal_status="complete",
        manifest_locator=acquisition_manifest_locator(run_id),
        manifest_digest=manifest_digest,
        history_requested=1,
        revision_requested=2,
        phase_terminal_counts={"catalog": {"fetched": 1}, "history": {"cached": 1}},
    )
    _store_report(archive, f"jp://acquisition/run/{run_id}.json", report)

    audit = audit_japan_acquisition_run(archive, run_id)

    assert audit.clean
    assert audit.retry_only
    assert audit.as_dict()["retry_only"] is True


def test_acquisition_audit_never_calls_an_active_run_clean() -> None:
    archive = Archive()
    run_id = "20260812T000000000003Z"
    manifest_digest = _manifest(archive, run_id)
    report = JapanAcquisitionReport(
        run_id=run_id,
        destination="data/japan.farchive",
        started_at="2026-08-12T00:00:00+00:00",
        ended_at=None,
        catalog_laws=0,
        catalog_terminal_status="running",
        manifest_locator=acquisition_manifest_locator(run_id),
        manifest_digest=manifest_digest,
        phase_terminal_counts={"catalog": {"fetched": 0}},
    )
    _store_report(archive, f"jp://acquisition/run/{run_id}.json", report)

    audit = audit_japan_acquisition_run(archive, run_id)

    assert not audit.clean
    assert "japan_acquisition_run_still_active" in {
        finding.rule_id for finding in audit.findings
    }


def test_acquisition_audit_cli_blocks_an_active_run(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    archive = Archive()
    run_id = "20260812T000000000004Z"
    manifest_digest = _manifest(archive, run_id)
    report = JapanAcquisitionReport(
        run_id=run_id,
        destination="data/japan.farchive",
        started_at="2026-08-12T00:00:00+00:00",
        ended_at=None,
        catalog_laws=0,
        catalog_terminal_status="running",
        manifest_locator=acquisition_manifest_locator(run_id),
        manifest_digest=manifest_digest,
        phase_terminal_counts={"catalog": {"fetched": 0}},
    )
    _store_report(archive, f"jp://acquisition/run/{run_id}.json", report)
    monkeypatch.setattr(
        japan_cli, "open_japan_farchive", lambda *_args, **_kwargs: archive
    )

    with pytest.raises(SystemExit, match="1"):
        japan_cli.main(
            Namespace(
                japan_command="acquisition-audit",
                dest=None,
                run_id=run_id,
            )
        )

    payload = json.loads(capsys.readouterr().out)
    assert payload["clean"] is False
    assert any(
        item["rule_id"] == "japan_acquisition_run_still_active"
        for item in payload["findings"]
    )


def test_acquisition_audit_conserves_failure_receipt_phase_and_retry_set() -> None:
    archive = Archive()
    run_id = "20260812T000000000002Z"
    manifest_digest = _manifest(archive, run_id)
    failure = JPFetchFailure(
        phase="history",
        url="https://example.invalid/history",
        locator="jp://law/x/history.json",
        rule_id="test_retryable",
        reason="test",
        detail="test",
        disposition="transport_retryable",
    )
    report = JapanAcquisitionReport(
        run_id=run_id,
        destination="data/japan.farchive",
        started_at="now",
        ended_at="later",
        catalog_terminal_status="scope_capped",
        manifest_locator=acquisition_manifest_locator(run_id),
        manifest_digest=manifest_digest,
        phase_terminal_counts={"history": {"transport_retryable": 1}},
        history_requested=1,
        failure_disposition_counts={"transport_retryable": 1},
        retry_queue_count=1,
        failures=[failure],
    )
    _store_report(archive, f"jp://acquisition/run/{run_id}.json", report)
    archive.items[f"jp://acquisition/run/{run_id}/failure/00000001.json"] = json.dumps(
        failure.as_dict(), ensure_ascii=False, sort_keys=True, indent=2
    ).encode()

    audit = audit_japan_acquisition_run(archive, run_id)

    assert audit.clean
    assert audit.failure_locator_count == 1
    assert audit.retry_item_count == 1


def test_acquisition_audit_retains_failure_and_queue_drift() -> None:
    archive = Archive()
    run_id = "20260812T000000000001Z"
    manifest_digest = _manifest(archive, run_id)
    report = JapanAcquisitionReport(
        run_id=run_id,
        destination="data/japan.farchive",
        started_at="now",
        ended_at="later",
        catalog_terminal_status="scope_capped",
        manifest_locator=acquisition_manifest_locator(run_id),
        manifest_digest=manifest_digest,
        phase_terminal_counts={"history": {"transport_retryable": 1}},
        retry_queue_count=1,
        failures=[
            JPFetchFailure(
                phase="history",
                url="https://example.invalid/history",
                locator="jp://law/x/history.json",
                rule_id="test_failure",
                reason="test",
                detail="test",
                disposition="transport_retryable",
            )
        ],
    )
    _store_report(archive, f"jp://acquisition/run/{run_id}.json", report)
    archive.items[
        f"jp://acquisition/run/{run_id}/failure/00000001.json"
    ] = b"{}"
    queue_locator = f"jp://acquisition/run/{run_id}/retry_queue.json"
    queue = json.loads(archive.items[queue_locator])
    queue["count"] = 0
    archive.items[queue_locator] = json.dumps(queue).encode()
    archive.items[
        f"jp://acquisition/run/{run_id}/failure/00000002.json"
    ] = b"{}"

    audit = audit_japan_acquisition_run(archive, run_id)
    rule_ids = {finding.rule_id for finding in audit.findings}

    assert not audit.clean
    assert "japan_acquisition_failure_count_mismatch" in rule_ids
    assert "japan_acquisition_retry_queue_count_mismatch" in rule_ids
