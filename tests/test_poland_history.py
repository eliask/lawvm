from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest
from farchive import Farchive

from lawvm.poland.acquisition import PLAcquisitionItem
from lawvm.poland.eli_api import PLApiResourceKind
from lawvm.poland.history import (
    PLHistoryClosureDisposition,
    PLHistoryClosureExecutionDisposition,
    build_poland_history_closure,
    execute_poland_history_closure,
    execute_poland_history_closure_farchive,
    persist_poland_history_closure_report,
)
from lawvm.poland.source_manifestations import PLResponseObservation
from lawvm.poland.sources import parse_poland_act_metadata_bytes


_FIXTURE = Path("tests/fixtures/poland/eli_detail_2020_1280.json")


def _metadata(*, target_id: str, category: str = "Akty zmienione"):
    payload = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    payload["references"] = {category: [{"id": target_id, "art": "art. 1"}]}
    return parse_poland_act_metadata_bytes(json.dumps(payload).encode("utf-8"))


def test_history_closure_plans_one_phase_requests_for_missing_target() -> None:
    report = build_poland_history_closure(
        [_metadata(target_id="DU/2000/718")],
        relation_categories=("Akty zmienione",),
    )

    assert len(report.rows) == 1
    row = report.rows[0]
    assert row.disposition is PLHistoryClosureDisposition.MISSING_REQUEST_PLANNED
    assert len(report.requests) == 6
    assert {request.publication.canonical for request in report.requests if request.publication} == {
        "DU/2000/718"
    }
    assert report.to_jsonable()["replay_authorized"] is False


def test_history_closure_deduplicates_requests_across_relation_edges() -> None:
    first = _metadata(target_id="DU/2000/718", category="Akty zmienione")
    second = _metadata(target_id="DU/2000/718", category="Podstawa prawna")

    report = build_poland_history_closure([first, second])

    assert len(report.rows) == 2
    assert len(report.requests) == 6
    assert report.rows[0].request_ids == report.rows[1].request_ids


def test_history_closure_keeps_non_publication_targets_as_residuals() -> None:
    report = build_poland_history_closure(
        [_metadata(target_id="CELEX:32016L0680")],
        relation_categories=("Akty zmienione",),
    )

    assert report.rows[0].disposition is PLHistoryClosureDisposition.INVALID_TARGET
    assert report.requests == ()
    assert report.residuals[0].rule_id == "POLAND.HISTORY.INVALID_TARGET_ID"


class _HistoryFetcher:
    def __init__(
        self,
        detail_payload: bytes | None,
        *,
        include_unplanned_result: bool = False,
    ) -> None:
        self.detail_payload = detail_payload
        self.include_unplanned_result = include_unplanned_result
        self.calls: list[tuple[str, ...]] = []

    def fetch_requests(self, requests):
        request_rows = tuple(requests)
        self.calls.append(tuple(request.request_id for request in request_rows))
        items: list[PLAcquisitionItem] = []
        for request in request_rows:
            payload = (
                self.detail_payload
                if request.kind is PLApiResourceKind.ACT_DETAIL
                else b"auxiliary source-stack bytes"
            )
            if payload is None:
                continue
            observation = PLResponseObservation.fetched(
                request,
                payload,
                observed_at="2026-08-12T00:00:00Z",
            )
            items.append(PLAcquisitionItem(observation, payload, None))
        if self.include_unplanned_result and request_rows:
            extra_request = replace(
                request_rows[0],
                request_id="history:unplanned-result",
                locator="https://api.sejm.gov.pl/eli/acts/DU/2000/999999",
            )
            extra_payload = b"unplanned source-stack bytes"
            observation = PLResponseObservation.fetched(
                extra_request,
                extra_payload,
                observed_at="2026-08-12T00:00:00Z",
            )
            items.append(PLAcquisitionItem(observation, extra_payload, None))
        return tuple(items)


def _target_detail_payload() -> bytes:
    payload = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    payload.update(
        {
            "publisher": "DU",
            "year": 2000,
            "pos": 718,
            "ELI": "DU/2000/718",
            "address": "DU/2000/718",
            "references": {},
        }
    )
    return json.dumps(payload).encode("utf-8")


def test_history_closure_execution_discovers_next_detail_and_closes_source_chain() -> None:
    source = _metadata(target_id="DU/2000/718")
    fetcher = _HistoryFetcher(_target_detail_payload())

    report = execute_poland_history_closure(
        [source],
        fetcher=fetcher,
        relation_categories=("Akty zmienione",),
        max_rounds=2,
    )

    assert report.disposition is PLHistoryClosureExecutionDisposition.COMPLETE
    assert report.discovered_publication_ids == ("DU/2000/718",)
    assert report.fetched_request_count == 9
    assert len(report.rounds) == 2
    assert len(report.rounds[1].request_ids) == 3
    assert any(
        request_id.endswith(":text_file:H:text.html")
        for request_id in report.rounds[1].request_ids
    )
    assert report.final_plan.requests == ()
    assert report.remaining_requests == ()
    assert report.residuals == ()
    assert report.to_jsonable()["replay_authorized"] is False


def test_history_closure_execution_accounts_for_unfetched_supplemental_resources() -> None:
    source = _metadata(target_id="DU/2000/718")
    fetcher = _HistoryFetcher(_target_detail_payload())

    report = execute_poland_history_closure(
        [source],
        fetcher=fetcher,
        relation_categories=("Akty zmienione",),
        max_rounds=1,
    )

    assert report.disposition is PLHistoryClosureExecutionDisposition.PARTIAL
    assert any(
        request.request_id.endswith(":text_file:H:text.html")
        for request in report.remaining_requests
    )
    assert "POLAND.HISTORY.MAX_ROUNDS" in {row.rule_id for row in report.residuals}


def test_history_closure_execution_keeps_malformed_detail_as_residual() -> None:
    source = _metadata(target_id="DU/2000/718")
    fetcher = _HistoryFetcher(b"{}")

    report = execute_poland_history_closure(
        [source],
        fetcher=fetcher,
        relation_categories=("Akty zmienione",),
        max_rounds=2,
    )

    assert report.disposition is PLHistoryClosureExecutionDisposition.PARTIAL
    assert report.final_plan.requests
    assert report.residuals
    assert report.residuals[0].rule_id.startswith("POLAND.METADATA_")


def test_history_closure_execution_accounts_for_missing_fetch_results() -> None:
    source = _metadata(target_id="DU/2000/718")
    fetcher = _HistoryFetcher(None)

    report = execute_poland_history_closure(
        [source],
        fetcher=fetcher,
        relation_categories=("Akty zmienione",),
        max_rounds=1,
    )

    assert report.disposition is PLHistoryClosureExecutionDisposition.PARTIAL
    assert report.final_plan.requests
    assert report.fetched_request_count == 5
    assert "POLAND.HISTORY.FETCH_RESULT_MISSING" in {
        row.rule_id for row in report.residuals
    }
    assert "POLAND.HISTORY.MAX_ROUNDS" in {row.rule_id for row in report.residuals}


def test_history_closure_execution_rejects_unplanned_fetch_result() -> None:
    source = _metadata(target_id="DU/2000/718")
    fetcher = _HistoryFetcher(
        _target_detail_payload(),
        include_unplanned_result=True,
    )

    report = execute_poland_history_closure(
        [source],
        fetcher=fetcher,
        relation_categories=("Akty zmienione",),
        max_rounds=2,
    )

    assert report.disposition is PLHistoryClosureExecutionDisposition.PARTIAL
    assert "POLAND.HISTORY.FETCH_UNPLANNED_RESULT" in {
        row.rule_id for row in report.residuals
    }


def test_history_closure_execution_rejects_unvalidated_known_publication() -> None:
    source = _metadata(target_id="DU/2000/718")

    with pytest.raises(ValueError, match="invalid Polish publication reference"):
        execute_poland_history_closure(
            [source],
            known_publications=("not-a-publication",),
            fetcher=_HistoryFetcher(None),
            relation_categories=("Akty zmienione",),
            max_rounds=1,
        )


def test_history_closure_request_budget_defers_without_dropping_requests() -> None:
    source = _metadata(target_id="DU/2000/718")
    report = execute_poland_history_closure(
        [source],
        fetcher=_HistoryFetcher(_target_detail_payload()),
        relation_categories=("Akty zmienione",),
        max_rounds=2,
        max_requests_per_round=1,
    )

    assert report.max_requests_per_round == 1
    assert all(len(round_row.request_ids) == 1 for round_row in report.rounds)
    assert any(round_row.deferred_request_ids for round_row in report.rounds)
    assert report.remaining_requests
    assert "POLAND.HISTORY.REQUEST_BUDGET" in {
        residual.rule_id for residual in report.residuals
    }
    assert report.to_jsonable()["max_requests_per_round"] == 1


def test_history_closure_farchive_loader_preserves_archive_parse_residuals(
    tmp_path: Path,
) -> None:
    archive_path = tmp_path / "history.farchive"
    source_locator = "https://api.sejm.gov.pl/eli/acts/DU/2020/1280"
    with Farchive(archive_path) as archive:
        archive.store(source_locator, _FIXTURE.read_bytes(), metadata={"replay_authorized": "false"})
        archive.store(
            "https://api.sejm.gov.pl/eli/acts/DU/2020/1281",
            b"{}",
            metadata={"replay_authorized": "false"},
        )

    report = execute_poland_history_closure_farchive(
        archive_path,
        fetcher=_HistoryFetcher(None),
        relation_categories=("Akty zmienione",),
        max_rounds=1,
        max_requests_per_round=1,
    )

    assert any(
        residual.rule_id.startswith("POLAND.METADATA_")
        for residual in report.residuals
    )
    assert report.final_plan.residuals == report.residuals[:1]
    assert report.to_jsonable()["replay_authorized"] is False


def test_history_closure_report_persists_as_content_addressed_evidence(
    tmp_path: Path,
) -> None:
    report = execute_poland_history_closure(
        [_metadata(target_id="DU/2000/718")],
        fetcher=_HistoryFetcher(None),
        relation_categories=("Akty zmienione",),
        max_rounds=1,
        max_requests_per_round=1,
    )
    archive_path = tmp_path / "history-report.farchive"
    with Farchive(archive_path) as archive:
        locator = persist_poland_history_closure_report(
            report,
            archive,
            account_id="bounded-run",
        )

    assert locator.startswith("pl://history-closure/bounded-run/")
    with Farchive(archive_path, readonly=True) as archive:
        payload = archive.get(locator)
    assert payload is not None
    assert json.loads(payload)["replay_authorized"] is False
