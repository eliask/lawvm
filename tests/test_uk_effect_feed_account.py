from dataclasses import replace
import hashlib
from typing import Any, cast

import pytest

from lawvm.uk_legislation.effect_feed_account import (
    UK_EFFECT_ACCOUNT_OCCURRENCE_ID_MISSING_RULE_ID,
    UK_EFFECT_ACCOUNT_SUPERSESSION_INVALID_RULE_ID,
    UK_EFFECT_FEED_DUPLICATE_ID_CONFLICT_RULE_ID,
    UKEffectFeedConvergenceStatus,
    UKConvergentEffectFeedResult,
    UKEffectOccurrenceVersionStatus,
    UKEffectPageResponse,
    UKEffectPageWitness,
    UKEffectSupersessionWitness,
    acquire_convergent_effect_feed,
    build_effect_feed_account,
)
from lawvm.uk_legislation.effects import load_effects_for_statute_from_archive
from lawvm.uk_legislation.effects import UKEffectDuplicateIdGroup, UKEffectFeedCapture

def _feed(
    *,
    total_pages: str,
    effect_id: str,
    extra_effect_id: str = "",
    comments: str = "",
) -> bytes:
    comment_attr = f' Comments="{comments}"' if comments else ""
    extra = (
        f"<entry><ukm:Effect EffectId=\"{extra_effect_id}\" Type=\"inserted\" Applied=\"true\"/></entry>"
        if extra_effect_id
        else ""
    )
    return (
        '<feed xmlns="http://www.w3.org/2005/Atom" '
        + 'xmlns:leg="http://www.legislation.gov.uk/namespaces/legislation" '
        + 'xmlns:ukm="http://www.legislation.gov.uk/namespaces/metadata">'
        + f"<leg:totalPages>{total_pages}</leg:totalPages>"
        + f"<entry><ukm:Effect EffectId=\"{effect_id}\" Type=\"inserted\" Applied=\"true\"{comment_attr}/></entry>"
        + extra
        + "</feed>"
    ).encode()


def test_effect_page_response_rejects_untyped_body() -> None:
    with pytest.raises(TypeError, match="body must be bytes"):
        UKEffectPageResponse(locator="https://example.test/data.feed", body=cast(Any, "xml"))


def test_effect_page_witness_requires_a_body_digest() -> None:
    with pytest.raises(ValueError, match="body_sha256 must be lowercase SHA-256"):
        UKEffectPageWitness(
            locator="https://example.test/data.feed",
            page=1,
            body_sha256="not-a-digest",
            body_length=0,
            payload_valid=False,
        )


def test_effect_account_head_rejects_a_malformed_account_root() -> None:
    account = build_effect_feed_account(
        "ukpga/2020/17",
        (("https://example.test/data.feed", _feed(total_pages="1", effect_id="one")),),
    )
    with pytest.raises(ValueError, match="account_root must be lowercase SHA-256"):
        replace(account, account_root="not-a-root")


def test_effect_generation_certificate_rejects_untyped_payload_flag() -> None:
    account = build_effect_feed_account(
        "ukpga/2020/17",
        (("https://example.test/data.feed", _feed(total_pages="1", effect_id="one")),),
    )
    with pytest.raises(TypeError, match="payload flag must be bool"):
        replace(account.generation, page_one_payload_valid=cast(Any, "true"))


def test_effect_generation_certificate_rejects_invalid_page_witness() -> None:
    account = build_effect_feed_account(
        "ukpga/2020/17",
        (("https://example.test/data.feed", _feed(total_pages="1", effect_id="one")),),
    )
    with pytest.raises(ValueError, match="must contain positive pages"):
        replace(account.generation, observed_pages=(0,))


@pytest.mark.parametrize(
    ("changes", "error", "detail"),
    [
        ({"capture": {}}, TypeError, "capture must be a UKEffectFeedCapture"),
        ({"declared_result_count": True}, ValueError, "result count must be non-negative"),
        (
            {"capture": UKEffectFeedCapture(()), "capture_errors": ["missing"]},
            TypeError, "capture_errors must be a tuple",
        ),
        (
            {"capture": UKEffectFeedCapture(()), "capture_errors": (" ",)},
            ValueError, "capture_errors must contain text",
        ),
        ({"declared_result_count": 1}, ValueError, "requires a capture for capture evidence"),
        ({"capture": UKEffectFeedCapture(())}, ValueError, "requires an error for an empty capture"),
    ],
)
def test_effect_generation_certificate_validates_capture_evidence(changes, error, detail) -> None:
    account = build_effect_feed_account(
        "ukpga/2020/17",
        (("https://example.test/data.feed", _feed(total_pages="1", effect_id="one")),),
    )
    with pytest.raises(error, match=detail):
        replace(account.generation, **changes)


@pytest.mark.parametrize("pages", [[], ({},)])
def test_effect_feed_capture_requires_typed_immutable_page_revisions(pages) -> None:
    with pytest.raises(TypeError, match="requires a tuple of page revisions"):
        UKEffectFeedCapture(pages=pages)


def test_effect_feed_account_rejects_rows_outside_declared_capture() -> None:
    with pytest.raises(ValueError, match="rows must match the declared capture locators"):
        build_effect_feed_account(
            "ukpga/2020/17",
            (("https://example.test/data.feed", _feed(total_pages="1", effect_id="one")),),
            capture=UKEffectFeedCapture(()),
        )


def test_convergent_result_rejects_untyped_attempts_and_findings() -> None:
    account = build_effect_feed_account(
        "ukpga/2020/17",
        (("https://example.test/data.feed", _feed(total_pages="1", effect_id="one")),),
    )
    with pytest.raises(TypeError, match="attempts must be an integer"):
        UKConvergentEffectFeedResult(account=account, attempts=cast(Any, "1"))
    with pytest.raises(TypeError, match="finding_rule_ids must be a tuple"):
        UKConvergentEffectFeedResult(
            account=account,
            attempts=1,
            finding_rule_ids=cast(Any, ["finding"]),
        )


def test_duplicate_effect_group_rejects_unowned_row_shape() -> None:
    with pytest.raises(ValueError, match="at least two row indexes"):
        UKEffectDuplicateIdGroup(effect_id="same", row_indexes=(1,), variant_count=1)
    with pytest.raises(ValueError, match="sorted and unique"):
        UKEffectDuplicateIdGroup(
            effect_id="same",
            row_indexes=(1, 0),
            variant_count=1,
        )


class _ArchiveRows:
    def __init__(self, locators: tuple[str, ...]) -> None:
        self._locators = locators

    def execute(self, _query: str, _params: tuple[str, ...]):
        return _ArchiveCursor([(locator,) for locator in self._locators])


class _ArchiveCursor:
    def __init__(self, rows: list[tuple[str]]) -> None:
        self._rows = rows

    def fetchall(self) -> list[tuple[str]]:
        return list(self._rows)


class _Archive:
    def __init__(self, rows: tuple[tuple[str, bytes | None], ...]) -> None:
        self._bodies = dict(rows)
        self._conn = _ArchiveRows(tuple(locator for locator, _ in rows))

    def get(self, locator: str) -> bytes | None:
        return self._bodies.get(locator)


def test_account_head_is_stable_under_input_fetch_order() -> None:
    page_one = "https://example.test/data.feed"
    page_two = "https://example.test/data.feed?page=2"
    rows = (
        (page_one, _feed(total_pages="2", effect_id="one")),
        (page_two, _feed(total_pages="2", effect_id="two")),
    )

    first = build_effect_feed_account("ukpga/2020/17", rows)
    second = build_effect_feed_account("ukpga/2020/17", tuple(reversed(rows)))

    assert first.complete is True
    assert first.account_root == second.account_root
    assert [occurrence.effect_id for occurrence in first.occurrences] == ["one", "two"]
    assert [
        version.status for version in first.occurrence_versions
    ] == [
        UKEffectOccurrenceVersionStatus.SINGLE_SOURCE,
        UKEffectOccurrenceVersionStatus.SINGLE_SOURCE,
    ]
    assert first.occurrence_versions[0].record_digest == first.record_digests[0]
    assert first.to_dict()["occurrence_count"] == 2


def test_account_head_preserves_partial_generation_as_blocking() -> None:
    page_one = "https://example.test/data.feed"
    page_two = "https://example.test/data.feed?page=2"
    account = build_effect_feed_account(
        "ukpga/2020/17",
        ((page_one, _feed(total_pages="2", effect_id="one")), (page_two, None)),
    )

    assert account.complete is False
    assert account.page_witnesses[1].payload_valid is False
    assert account.generation.missing_payload_pages == (2,)


def test_account_occurrences_keep_duplicate_effect_rows_before_dedup() -> None:
    page_one = "https://example.test/data.feed"
    duplicate = _feed(total_pages="1", effect_id="same", extra_effect_id="same")
    account = build_effect_feed_account(
        "ukpga/2020/17",
        ((page_one, duplicate),),
    )

    # The account's occurrence plane is independent of the canonical record
    # list and retains both source rows even when deduplication leaves one
    # canonical record.
    assert len(account.occurrences) == 2
    assert len(account.records) == 1
    assert all(
        version.status is UKEffectOccurrenceVersionStatus.IDENTICAL
        for version in account.occurrence_versions
    )


def test_conflicting_duplicate_versions_remain_blocked_and_witnessed() -> None:
    page_one = "https://example.test/data.feed"
    account = build_effect_feed_account(
        "ukpga/2020/17",
        ((page_one, _feed(total_pages="1", effect_id="same", extra_effect_id="same", comments="first")),),
    )

    assert account.complete is False
    assert all(
        version.status is UKEffectOccurrenceVersionStatus.CONFLICT_BLOCKED
        for version in account.occurrence_versions
    )
    assert all(version.record_digest for version in account.occurrence_versions)
    assert len(
        {version.record_digest for version in account.occurrence_versions}
    ) == 2


def test_source_supersession_witness_selects_exact_conflict_survivor() -> None:
    page_one = "https://example.test/data.feed"
    body = _feed(
        total_pages="1",
        effect_id="same",
        extra_effect_id="same",
        comments="first",
    )
    witness = UKEffectSupersessionWitness(
        effect_id="same",
        row_indexes=(0, 1),
        superseded_row_index=1,
        surviving_row_index=0,
        source_locator=page_one,
        source_body_sha256=hashlib.sha256(body).hexdigest(),
        chronology_locator="https://example.test/effects-history/same-2020",
        chronology_sha256="d" * 64,
        reason="The retained source-history row identifies the first variant as current.",
    )

    account = build_effect_feed_account(
        "ukpga/2020/17",
        ((page_one, body),),
        supersession_witnesses=(witness,),
    )

    assert account.complete is True
    assert UK_EFFECT_FEED_DUPLICATE_ID_CONFLICT_RULE_ID in account.parse_rejection_rules
    assert [record.comments for record in account.records] == ["first"]
    assert all(
        version.status is UKEffectOccurrenceVersionStatus.SUPERSEDED_WITH_WITNESS
        for version in account.occurrence_versions
    )
    assert account.occurrence_versions[0].record_digest == account.record_digests[0]
    assert account.occurrence_versions[1].record_digest != account.record_digests[0]
    serialized = account.to_dict()["supersession_witnesses"]
    assert isinstance(serialized, list)
    first_serialized = cast(dict[str, object], serialized[0])
    assert first_serialized.get("relation") == "source_update"


def test_invalid_source_supersession_witness_stays_blocking() -> None:
    page_one = "https://example.test/data.feed"
    body = _feed(
        total_pages="1",
        effect_id="same",
        extra_effect_id="same",
        comments="first",
    )
    witness = UKEffectSupersessionWitness(
        effect_id="same",
        row_indexes=(0, 1),
        superseded_row_index=1,
        surviving_row_index=0,
        source_locator=page_one,
        source_body_sha256="e" * 64,
        chronology_locator="https://example.test/effects-history/same-2020",
        chronology_sha256="d" * 64,
        reason="This digest intentionally does not match the retained feed page.",
    )

    account = build_effect_feed_account(
        "ukpga/2020/17",
        ((page_one, body),),
        supersession_witnesses=(witness,),
    )

    assert account.complete is False
    assert UK_EFFECT_ACCOUNT_SUPERSESSION_INVALID_RULE_ID in (
        account.parse_rejection_rules
    )
    assert all(
        version.status is UKEffectOccurrenceVersionStatus.CONFLICT_BLOCKED
        for version in account.occurrence_versions
    )
    assert account.records == ()


def test_missing_occurrence_identity_is_an_unresolved_version_row() -> None:
    page_one = "https://example.test/data.feed"
    account = build_effect_feed_account(
        "ukpga/2020/17",
        ((page_one, _feed(total_pages="1", effect_id="")),),
    )

    assert account.complete is False
    assert account.occurrence_versions[0].status is UKEffectOccurrenceVersionStatus.UNRESOLVED


def test_account_root_covers_all_source_bearing_effect_fields() -> None:
    page_one = "https://example.test/data.feed"
    first = build_effect_feed_account(
        "ukpga/2020/17",
        ((page_one, _feed(total_pages="1", effect_id="same", comments="first")),),
    )
    second = build_effect_feed_account(
        "ukpga/2020/17",
        ((page_one, _feed(total_pages="1", effect_id="same", comments="second")),),
    )

    assert first.records[0].comments == "first"
    assert second.records[0].comments == "second"
    assert first.account_root != second.account_root


def test_account_head_rejects_post_publication_record_mutation() -> None:
    page_one = "https://example.test/data.feed"
    account = build_effect_feed_account(
        "ukpga/2020/17",
        ((page_one, _feed(total_pages="1", effect_id="same", comments="before")),),
    )

    assert account.integrity_valid is True
    assert account.complete is True
    account.records[0].comments = "after"

    assert account.integrity_valid is False
    assert account.complete is False
    assert account.to_dict()["integrity_valid"] is False


def test_account_blocks_occurrence_without_canonical_effect_id() -> None:
    page_one = "https://example.test/data.feed"
    account = build_effect_feed_account(
        "ukpga/2020/17",
        ((page_one, _feed(total_pages="1", effect_id="")),),
    )

    assert len(account.occurrences) == 1
    assert account.occurrences[0].effect_id == ""
    assert account.complete is False
    assert UK_EFFECT_ACCOUNT_OCCURRENCE_ID_MISSING_RULE_ID in (
        account.parse_rejection_rules
    )


def test_live_acquisition_requires_page_one_convergence() -> None:
    page_one = "https://example.test/data.feed?results-count=50&sort=modified"
    page_two = page_one + "&page=2"
    bodies = {
        page_one: _feed(total_pages="2", effect_id="one"),
        page_two: _feed(total_pages="2", effect_id="two"),
    }

    def fetch(locator: str) -> UKEffectPageResponse:
        return UKEffectPageResponse(locator=locator, body=bodies[locator])

    result = acquire_convergent_effect_feed(
        "ukpga/2020/17", fetch, base_url=page_one
    )

    assert result.account.complete is True
    assert result.account.convergence_status is UKEffectFeedConvergenceStatus.STABLE
    assert result.attempts == 1
    assert result.finding_rule_ids == ()
    # The account keeps page-one's before/after digests plus one digest for the
    # refetched numbered page, so a stable head cannot hide a body-page change.
    assert len(result.account.convergence_witnesses) == 3


def test_live_acquisition_with_changing_head_is_blocking() -> None:
    page_one = "https://example.test/data.feed?results-count=50&sort=modified"
    page_two = page_one + "&page=2"
    page_one_bodies = iter(
        (
            _feed(total_pages="2", effect_id="one"),
            _feed(total_pages="2", effect_id="changed"),
            _feed(total_pages="2", effect_id="changed-again"),
            _feed(total_pages="2", effect_id="changed-final"),
        )
    )
    page_two_body = _feed(total_pages="2", effect_id="two")

    def fetch(locator: str) -> UKEffectPageResponse:
        body = next(page_one_bodies) if locator == page_one else page_two_body
        return UKEffectPageResponse(locator=locator, body=body)

    result = acquire_convergent_effect_feed(
        "ukpga/2020/17", fetch, max_attempts=2, base_url=page_one
    )

    assert result.account.complete is False
    assert result.account.convergence_status is UKEffectFeedConvergenceStatus.UNSTABLE
    assert result.finding_rule_ids == ("uk_effect_feed_generation_unstable_rejected",)
    assert result.attempts == 2


def test_live_acquisition_rejects_body_page_change_with_stable_head() -> None:
    page_one = "https://example.test/data.feed?results-count=50&sort=modified"
    page_two = page_one + "&page=2"
    page_two_bodies = iter(
        (
            _feed(total_pages="2", effect_id="two"),
            _feed(total_pages="2", effect_id="changed"),
        )
    )
    head = _feed(total_pages="2", effect_id="one")

    def fetch(locator: str) -> UKEffectPageResponse:
        if locator == page_one:
            return UKEffectPageResponse(locator=locator, body=head)
        return UKEffectPageResponse(locator=locator, body=next(page_two_bodies))

    result = acquire_convergent_effect_feed(
        "ukpga/2020/17", fetch, max_attempts=1, base_url=page_one
    )

    assert result.account.complete is False
    assert result.account.convergence_status is UKEffectFeedConvergenceStatus.UNSTABLE
    assert result.finding_rule_ids == ("uk_effect_feed_generation_unstable_rejected",)


def test_archive_loader_can_publish_the_same_generation_account() -> None:
    page_one = "https://example.test/data.feed"
    archive = _Archive(((page_one, _feed(total_pages="1", effect_id="one")),))
    accounts = []
    rejections = []

    records = load_effects_for_statute_from_archive(
        "ukpga/2020/17",
        archive,
        parse_rejections_out=rejections,
        account_out=accounts,
    )

    assert [record.effect_id for record in records] == ["one"]
    assert len(accounts) == 1
    assert accounts[0].complete is True
    assert accounts[0].account_root


def test_archive_loader_publishes_partial_account_before_blocking_generation() -> None:
    page_one = "https://example.test/data.feed"
    page_two = "https://example.test/data.feed?page=2"
    archive = _Archive(
        (
            (page_one, _feed(total_pages="2", effect_id="one")),
            (page_two, None),
        )
    )
    accounts = []

    records = load_effects_for_statute_from_archive(
        "ukpga/2020/17",
        archive,
        account_out=accounts,
    )

    assert records == []
    assert len(accounts) == 1
    assert accounts[0].complete is False
    assert accounts[0].generation.missing_payload_pages == (2,)
