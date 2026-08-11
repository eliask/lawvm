from __future__ import annotations

from lawvm.uk_legislation.effect_feed_account import build_effect_feed_account


def _feed(*, total_pages: str, effect_id: str, extra_effect_id: str = "") -> bytes:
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
        + f"<entry><ukm:Effect EffectId=\"{effect_id}\" Type=\"inserted\" Applied=\"true\"/></entry>"
        + extra
        + "</feed>"
    ).encode()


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
