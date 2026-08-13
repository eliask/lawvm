from __future__ import annotations

import pytest
from pathlib import Path

from lawvm.us_federal.bench import BenchWindow, WindowStatus, evaluate_window
from lawvm.us_federal.dry_run import build_us_dry_run_partial_from_archive
from lawvm.us_federal.source_account import (
    SOURCE_ACCOUNT_BLOCKED_RULE_ID,
    SOURCE_ACCOUNT_PARTIAL_RULE_ID,
    SOURCE_MANIFESTATION_RELATIONSHIP_RULE_ID,
    SOURCE_MANIFESTATION_RELATIONSHIP_TARGET_RULE_ID,
    USOfficialManifestationLadder,
    USSourceRequest,
    USSourceRole,
    USSourceStatus,
    USSourceWindowStatus,
    build_source_account,
    relationship_finding,
    relationship_target_finding,
)
from lawvm.us_federal.sources import plaw_locator


_FIXTURES = Path(__file__).parent / "fixtures" / "us_federal"
_BEFORE = (_FIXTURES / "usc-dryrun-before.htm").read_bytes()
_AFTER = (_FIXTURES / "usc-dryrun-after.htm").read_bytes()


class _Archive:
    def __init__(self, blobs: dict[str, bytes]) -> None:
        self.blobs = blobs

    def get(self, locator: str) -> bytes | None:
        return self.blobs.get(locator)

    def locators(self, pattern: str = "%") -> list[str]:
        return list(self.blobs)


def test_source_account_conserves_available_and_missing_requests() -> None:
    requests = (
        USSourceRequest("before", "us://usc/2020/title10.htm", USSourceRole.USC_BEFORE),
        USSourceRequest("after", "us://usc/2021/title10.htm", USSourceRole.USC_AFTER),
        USSourceRequest("pl-1", "us://plaw/117/publ1.xml", USSourceRole.PUBLIC_LAW_USLM),
        USSourceRequest(
            "slip-1",
            "us://slip/117-1.html",
            USSourceRole.SLIP_LAW_HTML,
            required=False,
            relation_to="pl-1",
        ),
    )
    account, available = build_source_account(
        requests,
        {
            "us://usc/2020/title10.htm": b"before",
            "us://usc/2021/title10.htm": b"after",
            "us://plaw/117/publ1.xml": b"plaw",
        }.get,
    )
    assert account.status is USSourceWindowStatus.PARTIAL
    assert account.requested_count == 4
    assert account.available_count == 3
    assert account.unavailable_count == 1
    assert account.required_unavailable_count == 0
    assert set(available) == {"before", "after", "pl-1"}
    assert account.manifestations[-1].status is USSourceStatus.UNAVAILABLE
    assert SOURCE_ACCOUNT_PARTIAL_RULE_ID in account.findings


def test_required_missing_source_blocks_without_substitution() -> None:
    request = USSourceRequest("before", "us://usc/missing", USSourceRole.USC_BEFORE)
    account, available = build_source_account((request,), lambda _locator: None)
    assert account.status is USSourceWindowStatus.BLOCKED
    assert account.required_unavailable_count == 1
    assert not available
    assert SOURCE_ACCOUNT_BLOCKED_RULE_ID in account.findings
    row = account.manifestations[0]
    assert row.finding_rule_id
    assert row.digest == ""


def test_secondary_manifestation_without_relationship_stays_residual() -> None:
    request = USSourceRequest("slip", "us://slip/1", USSourceRole.SLIP_LAW_HTML)
    assert relationship_finding(request) == SOURCE_MANIFESTATION_RELATIONSHIP_RULE_ID
    related = USSourceRequest(
        "slip", "us://slip/1", USSourceRole.SLIP_LAW_HTML, relation_to="pl-1"
    )
    assert relationship_finding(related) is None


def test_relationship_target_must_name_a_requested_source() -> None:
    request = USSourceRequest(
        "slip",
        "us://slip/1",
        USSourceRole.SLIP_LAW_HTML,
        relation_to="missing-primary",
    )
    assert relationship_target_finding(request, {"slip"}) == (
        SOURCE_MANIFESTATION_RELATIONSHIP_TARGET_RULE_ID
    )
    account, _ = build_source_account((request,), lambda _locator: b"slip")
    manifestation = account.manifestations[0]
    assert manifestation.relationship_rule_id == SOURCE_MANIFESTATION_RELATIONSHIP_TARGET_RULE_ID
    assert "missing-primary" in manifestation.relationship_message
    assert any(
        finding.startswith(SOURCE_MANIFESTATION_RELATIONSHIP_TARGET_RULE_ID + ":")
        for finding in account.findings
    )


def test_source_account_carries_relationship_finding_on_manifestation_and_account() -> None:
    request = USSourceRequest("slip", "us://slip/1", USSourceRole.SLIP_LAW_HTML)
    account, _ = build_source_account((request,), lambda _locator: b"slip")
    manifestation = account.manifestations[0]
    assert manifestation.relationship_rule_id == SOURCE_MANIFESTATION_RELATIONSHIP_RULE_ID
    assert manifestation.relationship_message
    assert any(
        finding.startswith(SOURCE_MANIFESTATION_RELATIONSHIP_RULE_ID + ":")
        for finding in account.findings
    )
    payload = manifestation.to_jsonable()
    assert payload["relationship_rule_id"] == SOURCE_MANIFESTATION_RELATIONSHIP_RULE_ID


def test_available_manifestation_digest_is_exact_and_empty_bytes_fail() -> None:
    request = USSourceRequest("x", "us://x", USSourceRole.PUBLIC_LAW_USLM)
    account, _ = build_source_account((request,), lambda _locator: b"x")
    assert account.manifestations[0].digest.startswith("sha256:")
    with pytest.raises(ValueError, match="empty bytes"):
        build_source_account((request,), lambda _locator: b"")


def test_partial_window_runs_available_sources_and_keeps_missing_law_accounted() -> None:
    archive = _Archive(
        {
            "us://usc/2023/title99.htm": _BEFORE,
            "us://usc/2024/title99.htm": _AFTER,
        }
    )
    window = BenchWindow(
        title=99,
        before_year=2023,
        after_year=2024,
        include=True,
        window_law_count=1,
        prior_edition_years=(),
        note="partial fixture",
    )
    result = evaluate_window(archive, window, allow_partial_sources=True)
    assert result.window_status is WindowStatus.PARTIAL
    assert result.report is not None
    assert result.source_account is not None
    assert result.source_account.requested_count == 3
    assert result.source_account.unavailable_count == 1
    missing = next(
        row
        for row in result.source_account.manifestations
        if row.request.locator == plaw_locator(99, 2)
    )
    assert missing.status is USSourceStatus.UNAVAILABLE


def test_partial_assembly_accounts_explicit_official_manifestation_ladder() -> None:
    archive = _Archive(
        {
            "us://usc/2023/title99.htm": _BEFORE,
            "us://usc/2024/title99.htm": _AFTER,
            "us://slip/99-2.html": b"official slip manifestation",
        }
    )
    assembly = build_us_dry_run_partial_from_archive(
        archive,
        title=99,
        before_year=2023,
        after_year=2024,
        plaw_locators={"PL 99-2": "us://plaw/99/publ2.xml"},
        additional_manifestations=(
            USSourceRequest(
                source_id="slip:PL 99-2",
                locator="us://slip/99-2.html",
                role=USSourceRole.SLIP_LAW_HTML,
                required=False,
                relation_to="plaw:PL 99-2",
            ),
        ),
    )
    assert assembly.report is not None
    assert assembly.source_account.status is USSourceWindowStatus.PARTIAL
    slip = next(
        row
        for row in assembly.source_account.manifestations
        if row.request.source_id == "slip:PL 99-2"
    )
    assert slip.status is USSourceStatus.AVAILABLE
    assert slip.request.relation_to == "plaw:PL 99-2"
    assert slip.digest.startswith("sha256:")


def test_official_manifestation_ladder_keeps_alternates_optional_and_related() -> None:
    ladder = USOfficialManifestationLadder(
        primary=USSourceRequest(
            source_id="plaw:PL 99-2",
            locator="us://plaw/99/publ2.xml",
            role=USSourceRole.PUBLIC_LAW_USLM,
            required=False,
        ),
        alternates=(
            USSourceRequest(
                source_id="slip:PL 99-2",
                locator="us://slip/99-2.html",
                role=USSourceRole.SLIP_LAW_HTML,
                required=False,
                relation_to="plaw:PL 99-2",
            ),
        ),
    )
    assert tuple(row.source_id for row in ladder.requests) == (
        "plaw:PL 99-2",
        "slip:PL 99-2",
    )
    assert ladder.to_jsonable()["truth_claim"] == (
        "official_manifestation_relationship_not_semantic_equivalence"
    )
    with pytest.raises(ValueError, match="must relate to the primary source"):
        USOfficialManifestationLadder(
            primary=ladder.primary,
            alternates=(
                USSourceRequest(
                    source_id="bad-slip",
                    locator="us://slip/bad",
                    role=USSourceRole.SLIP_LAW_HTML,
                    required=False,
                ),
            ),
        )
