from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

from farchive import Farchive

from lawvm.poland.acquisition import PLAcquisitionItem
from lawvm.poland.checkpoint_acquisition import (
    PLCheckpointAcquisitionDisposition,
    execute_poland_checkpoint_acquisition,
    persist_poland_checkpoint_acquisition_report,
    plan_poland_checkpoint_acquisition,
)
from lawvm.poland.checkpoints import (
    PLCheckpointDisposition,
    PLConsolidatedCheckpointCandidate,
)
from lawvm.poland.source_accounts import PLSourceAccountResidual
from lawvm.poland.source_manifestations import PLObservationStatus, PLResponseObservation


_FIXTURE = Path("tests/fixtures/poland/eli_detail_2020_1280.json")
_NOTICE = "DU/2020/1280"
_TARGET = "DU/2017/1591"
_DETAIL = f"https://api.sejm.gov.pl/eli/acts/{_NOTICE}"


class _Archive:
    def __init__(self, payloads: dict[str, bytes]) -> None:
        self.payloads = dict(payloads)
        self.metadata: dict[str, dict[str, str]] = {}

    def has(self, locator: str) -> bool:
        return locator in self.payloads

    def get(self, locator: str) -> bytes | None:
        return self.payloads.get(locator)

    def store(
        self,
        locator: str,
        data: bytes,
        *,
        storage_class: str | None = None,
        metadata: dict[str, str] | None = None,
    ) -> str:
        del storage_class
        self.payloads[locator] = data
        self.metadata[locator] = dict(metadata or {})
        return locator


class _Fetcher:
    def __init__(self, *, fail_first: bool = False) -> None:
        self.fail_first = fail_first

    def fetch_requests(self, requests):
        items: list[PLAcquisitionItem] = []
        for index, request in enumerate(requests):
            if self.fail_first and index == 0:
                observation = PLResponseObservation.failed(
                    request,
                    observed_at="2026-08-12T00:00:00Z",
                    status=PLObservationStatus.NOT_FOUND,
                    http_status=404,
                    reason="fixture upstream absence",
                )
                residual = PLSourceAccountResidual(
                    residual_id=f"{request.request_id}:404",
                    code="POLAND.ACQUISITION.NOT_FOUND",
                    request_id=request.request_id,
                    locator=request.locator,
                    reason="fixture upstream absence",
                )
                items.append(PLAcquisitionItem(observation, None, residual))
                continue
            body = f"fixture:{request.request_id}".encode()
            items.append(
                PLAcquisitionItem(
                    PLResponseObservation.fetched(
                        request,
                        body,
                        observed_at="2026-08-12T00:00:00Z",
                    ),
                    body,
                    None,
                )
            )
        return tuple(items)


def _candidate() -> PLConsolidatedCheckpointCandidate:
    return PLConsolidatedCheckpointCandidate(
        notice_publication_id=_NOTICE,
        target_publication_id=_TARGET,
        notice_publication_date="2020-02-01",
        legal_as_of="2020-01-31",
        notice_metadata_locator=_DETAIL,
        notice_html_locator=f"https://eli.gov.pl/eli/{_NOTICE}/tj/pol/html",
        notice_pdf_locator=f"https://eli.gov.pl/eli/{_NOTICE}/tj/pol/pdf",
        target_present=True,
        disposition=PLCheckpointDisposition.CANDIDATE_PENDING_PREAMBLE,
        rule_id="test",
    )


def _metadata_payload() -> bytes:
    payload = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    payload["texts"] = [
        {"fileName": "D20201280L.pdf", "type": "T"},
        {"fileName": "D20201280Lj.pdf", "type": "U"},
    ]
    return json.dumps(payload).encode()


def test_checkpoint_planner_owns_missing_and_present_lanes() -> None:
    candidate = _candidate()
    api_html = f"{_DETAIL}/text.html"
    archive = _Archive({_DETAIL: _metadata_payload(), api_html: b"already archived"})

    plan = plan_poland_checkpoint_acquisition(archive, [candidate])

    assert plan.candidate_count == 1
    assert any(request.locator == api_html for request in plan.already_present)
    assert any(request.text_type_code == "T" for request in plan.requests)
    assert any(request.text_type_code == "U" for request in plan.requests)
    assert plan.to_jsonable()["replay_authorized"] is False


def test_checkpoint_planner_preserves_ineligible_candidate_as_residual() -> None:
    candidate = _candidate()
    candidate = replace(
        candidate,
        disposition=PLCheckpointDisposition.MISSING_LEGAL_STATUS_DATE,
        legal_as_of="",
    )
    plan = plan_poland_checkpoint_acquisition(
        _Archive({_DETAIL: _metadata_payload()}),
        [candidate],
    )

    assert not plan.requests
    assert any(
        residual.rule_id == "POLAND.CHECKPOINT.CANDIDATE_NOT_ACQUISITION_ELIGIBLE"
        for residual in plan.residuals
    )


def test_checkpoint_executor_conserves_deferred_and_failed_requests() -> None:
    plan = plan_poland_checkpoint_acquisition(
        _Archive({_DETAIL: _metadata_payload()}),
        [_candidate()],
    )
    report = execute_poland_checkpoint_acquisition(
        plan,
        fetcher=_Fetcher(fail_first=True),
        max_requests=2,
    )

    assert report.disposition is PLCheckpointAcquisitionDisposition.PARTIAL
    assert len(report.attempted_request_ids) == 2
    assert report.deferred_request_ids
    assert report.failed_request_ids == (report.attempted_request_ids[0],)
    assert set(report.attempted_request_ids).isdisjoint(report.deferred_request_ids)
    assert "POLAND.CHECKPOINT.REQUEST_BUDGET" in {
        residual.rule_id for residual in report.residuals
    }
    assert report.to_jsonable()["replay_authorized"] is False


def test_checkpoint_report_persists_content_addressed_evidence(tmp_path: Path) -> None:
    plan = plan_poland_checkpoint_acquisition(
        _Archive({_DETAIL: _metadata_payload()}),
        [_candidate()],
    )
    report = execute_poland_checkpoint_acquisition(
        plan,
        fetcher=_Fetcher(),
        max_requests=1,
    )
    archive_path = tmp_path / "checkpoint-report.farchive"
    with Farchive(archive_path) as archive:
        locator = persist_poland_checkpoint_acquisition_report(
            report,
            archive,
            account_id="bounded-checkpoint",
        )
    assert locator.startswith("pl://checkpoint-acquisition/bounded-checkpoint/")
    with Farchive(archive_path, readonly=True) as archive:
        payload = archive.get(locator)
    assert payload is not None
    assert json.loads(payload)["replay_authorized"] is False
