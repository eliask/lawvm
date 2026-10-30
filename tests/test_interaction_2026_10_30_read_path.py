"""Read-path address resolution from the 2026-10-30 interaction review.

Several live suffixes of a tombstoned bare section are ambiguous. They must
not select the exact tombstone and must not select an arbitrary live
candidate. A unique live suffix still rewrites; an empty live set does not.
"""

from lawvm.core.ir import IRNode, LegalAddress, ProvisionTimeline, ProvisionVersion
from lawvm.core.semantic_types import IRNodeKind
from lawvm.provision_state_response import (
    build_provision_state_response,
    resolve_address_for_query,
)


def _section(label: str, text: str) -> IRNode:
    return IRNode(kind=IRNodeKind.SECTION, label=label, text=text)


def _timeline(address: LegalAddress, content: IRNode | None) -> ProvisionTimeline:
    return ProvisionTimeline(
        address=address,
        versions=(
            ProvisionVersion(
                effective="2026-01-01",
                enacted="2025-12-01",
                content=content,
            ),
        ),
    )


def _resolve(timelines: dict[LegalAddress, ProvisionTimeline], provision: str):
    return resolve_address_for_query(
        timelines,
        provision,
        as_of="2026-06-11",
        query_type="in_force",
        territory=None,
    )


def test_many_live_suffixes_are_ambiguous_and_do_not_select_the_tombstone() -> None:
    exact = LegalAddress(path=(("section", "1"),))
    later = LegalAddress(path=(("chapter", "2"), ("section", "1")))
    earlier = LegalAddress(path=(("chapter", "1"), ("section", "1")))
    # Insertion order is the opposite of address order. The candidate tuple
    # must still be sorted, not whichever live timeline the map yields first.
    timelines = {
        exact: _timeline(exact, None),
        later: _timeline(later, _section("1", "Later live section.")),
        earlier: _timeline(earlier, _section("1", "Earlier live section.")),
    }

    resolution = _resolve(timelines, "section:1")

    assert resolution.resolution_status == "ambiguous_address"
    assert resolution.address is None
    assert resolution.timeline is None
    assert resolution.mode == ""
    assert tuple(str(candidate) for candidate in resolution.candidates) == (
        "chapter:1/section:1",
        "chapter:2/section:1",
    )

    payload = build_provision_state_response(
        timelines=timelines,
        statute_id="2000/1",
        jurisdiction="fi",
        provision="section:1",
        as_of="2026-06-11",
        query_type="in_force",
    )
    assert payload["provision_status"] == "ambiguous_address"
    assert payload["resolved_address"] is None
    assert "text" not in payload
    assert [candidate["text"] for candidate in payload["address_candidates"]] == [
        "chapter:1/section:1",
        "chapter:2/section:1",
    ]


def test_unique_live_suffix_still_replaces_exact_tombstone() -> None:
    exact = LegalAddress(path=(("section", "125"),))
    qualified = LegalAddress(path=(("part", "6"), ("chapter", "1"), ("section", "125")))
    timelines = {
        exact: _timeline(exact, None),
        qualified: _timeline(qualified, _section("125", "Live qualified section.")),
    }

    resolution = _resolve(timelines, "section:125")

    assert resolution.resolution_status == "resolved"
    assert resolution.address == qualified
    assert resolution.mode == "unique_live_suffix_over_exact_tombstone"
    assert resolution.timeline is timelines[qualified]


def test_empty_live_suffix_set_keeps_exact_tombstone() -> None:
    exact = LegalAddress(path=(("section", "9"),))
    dead = LegalAddress(path=(("chapter", "3"), ("section", "9")))
    timelines = {
        exact: _timeline(exact, None),
        dead: _timeline(dead, None),
    }

    resolution = _resolve(timelines, "section:9")

    assert resolution.resolution_status == "resolved"
    assert resolution.address == exact
    assert resolution.mode == "exact"
    assert resolution.timeline is timelines[exact]


def test_live_exact_section_is_not_rewritten_when_longer_addresses_are_live() -> None:
    exact = LegalAddress(path=(("section", "1"),))
    other = LegalAddress(path=(("chapter", "1"), ("section", "1")))
    timelines = {
        exact: _timeline(exact, _section("1", "Bare live section.")),
        other: _timeline(other, _section("1", "Qualified live section.")),
    }

    resolution = _resolve(timelines, "section:1")

    assert resolution.resolution_status == "resolved"
    assert resolution.address == exact
    assert resolution.mode == "exact"
    assert resolution.candidates == ()
