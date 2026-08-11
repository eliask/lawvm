"""Synthetic and seam tests for the UK explicit whole-law expiry owner."""

from __future__ import annotations

import pytest

from lawvm.core.ir import IRNode, LegalAddress, ProvisionTimeline, ProvisionVersion
from lawvm.core.ir_helpers import irnode_content_hash
from lawvm.core.provenance import OperationSource
from lawvm.core.semantic_types import IRNodeKind
from lawvm.tools.provision_state import build_provision_state_response
from lawvm.uk_legislation.fixed_term_expiry import (
    UK_FIXED_TERM_EXPIRY_AMBIGUOUS,
    UK_FIXED_TERM_EXPIRY_BARE_DATE_UNSUPPORTED,
    UK_FIXED_TERM_EXPIRY_DURATION_UNSUPPORTED,
    UK_FIXED_TERM_EXPIRY_EVENT_UNSUPPORTED,
    UK_FIXED_TERM_EXPIRY_RULE_ID,
    UK_FIXED_TERM_EXPIRY_SCOPED_UNSUPPORTED,
    UK_FIXED_TERM_EXPIRY_UNPARSEABLE,
    extract_fixed_term_bounds,
    governing_bound,
    governing_unparseable,
)


_ADDRESS = LegalAddress(path=(("section", "7"),))


def _version(
    text: str,
    *,
    effective: str = "2020-01-01",
    enacted: str = "2019-12-01",
    source_statute: str = "uk/1",
) -> ProvisionVersion:
    node = IRNode(kind=IRNodeKind.SECTION, label="7", text=text)
    return ProvisionVersion(
        effective=effective,
        enacted=enacted,
        content=node,
        source=OperationSource(
            statute_id=source_statute,
            enacted=enacted,
            effective=effective,
            raw_text=text,
        ),
        content_hash=irnode_content_hash(node),
    )


def _timelines(*versions: ProvisionVersion) -> dict[LegalAddress, ProvisionTimeline]:
    return {_ADDRESS: ProvisionTimeline(address=_ADDRESS, versions=list(versions))}


def test_explicit_whole_law_date_emits_inclusive_bound_and_witness() -> None:
    extraction = extract_fixed_term_bounds(
        statute_id="uk/1",
        timelines=_timelines(
            _version("This Act shall remain in force until 31 December 2025.")
        ),
    )

    assert extraction.has_candidate is True
    assert extraction.diagnostics == ()
    assert len(extraction.bounds) == 1
    bound = extraction.bounds[0]
    assert bound.valid_until == "2025-12-31"
    assert bound.expires_on == "2026-01-01"
    assert bound.scope == "whole_statute"
    assert bound.source_provision == _ADDRESS
    assert bound.source_version_id == "uk/1"
    assert bound.rule_id == UK_FIXED_TERM_EXPIRY_RULE_ID
    assert "31 December 2025" in bound.source_text


@pytest.mark.parametrize(
    ("text", "code"),
    (
        (
            "This Act shall remain in force for 2 years.",
            UK_FIXED_TERM_EXPIRY_DURATION_UNSUPPORTED,
        ),
        (
            "This Act shall cease to have effect at the end of an order made by the Secretary of State.",
            UK_FIXED_TERM_EXPIRY_EVENT_UNSUPPORTED,
        ),
        (
            "This Act expires on 31 December 2025.",
            UK_FIXED_TERM_EXPIRY_BARE_DATE_UNSUPPORTED,
        ),
        (
            "This Act shall remain in force until 31 February 2025.",
            UK_FIXED_TERM_EXPIRY_UNPARSEABLE,
        ),
        (
            "This section shall remain in force until 31 December 2025.",
            UK_FIXED_TERM_EXPIRY_SCOPED_UNSUPPORTED,
        ),
    ),
)
def test_unsupported_or_invalid_forms_remain_typed_residuals(
    text: str, code: str
) -> None:
    extraction = extract_fixed_term_bounds(
        statute_id="uk/1", timelines=_timelines(_version(text))
    )

    assert extraction.bounds == ()
    assert extraction.has_candidate == (code != UK_FIXED_TERM_EXPIRY_SCOPED_UNSUPPORTED)
    assert [diagnostic.code for diagnostic in extraction.diagnostics] == [code]
    assert extraction.diagnostics[0].clause_text == text


def test_conflicting_same_effective_bounds_block_governing_query() -> None:
    first = _version(
        "This Act shall remain in force until 31 December 2025.",
        source_statute="uk/1",
    )
    second = _version(
        "This Act shall remain in force until 31 December 2026.",
        source_statute="uk/2",
    )
    extraction = extract_fixed_term_bounds(
        statute_id="uk/1", timelines=_timelines(first, second)
    )

    assert {bound.valid_until for bound in extraction.bounds} == {
        "2025-12-31",
        "2026-12-31",
    }
    assert any(
        diagnostic.code == UK_FIXED_TERM_EXPIRY_AMBIGUOUS
        for diagnostic in extraction.diagnostics
    )
    # The seam checks ``has_ambiguity`` before consulting the unparseable lane;
    # this diagnostic is therefore intentionally asserted directly here.


def test_later_explicit_bound_supersedes_earlier_bound() -> None:
    extraction = extract_fixed_term_bounds(
        statute_id="uk/1",
        timelines=_timelines(
            _version(
                "This Act shall remain in force until 31 December 2025.",
                effective="2020-01-01",
            ),
            _version(
                "This Act shall remain in force until 31 December 2030.",
                effective="2026-01-01",
                source_statute="uk/2",
            ),
        ),
    )

    bound = governing_bound(extraction, as_of="2027-01-01", query_type="governing")
    assert bound is not None
    assert bound.valid_until == "2030-12-31"
    assert governing_unparseable(
        extraction, as_of="2027-01-01", query_type="governing"
    ) is None


def test_uk_overlay_projects_expiry_only_on_exclusive_cutoff() -> None:
    timelines = _timelines(
        _version("This Act shall remain in force until 31 December 2025.")
    )
    live = build_provision_state_response(
        timelines=timelines,
        statute_id="uk/1",
        jurisdiction="uk",
        provision="section:7",
        as_of="2025-12-31",
    )
    expired = build_provision_state_response(
        timelines=timelines,
        statute_id="uk/1",
        jurisdiction="uk",
        provision="section:7",
        as_of="2026-01-01",
    )

    assert live["provision_status"] == "selected"
    assert "expiry" not in live
    assert expired["provision_status"] == "expired"
    assert expired["text"]["available"] is False
    assert expired["valid_until"] == "2025-12-31"
    assert expired["expires"] == "2026-01-01"
    assert expired["expiry"]["kind"] == "fixed_term_statute"
    assert expired["expiry"]["rule_id"] == UK_FIXED_TERM_EXPIRY_RULE_ID


def test_non_uk_lane_does_not_adopt_english_uk_expiry_heuristic() -> None:
    payload = build_provision_state_response(
        timelines=_timelines(
            _version("This Act shall remain in force until 31 December 2025.")
        ),
        statute_id="fi/1",
        jurisdiction="fi",
        provision="section:7",
        as_of="2026-01-01",
    )

    assert payload["provision_status"] == "selected"
    assert "expiry" not in payload


def test_uk_unparseable_bound_blocks_live_answer_with_clause_diagnostic() -> None:
    payload = build_provision_state_response(
        timelines=_timelines(
            _version("This Act shall remain in force until 31 February 2025.")
        ),
        statute_id="uk/1",
        jurisdiction="uk",
        provision="section:7",
        as_of="2026-01-01",
    )

    assert payload["provision_status"] == "expiry_unverified"
    assert payload["text"]["available"] is False
    assert payload["expiry"] == {
        "kind": "fixed_term_statute_unverified",
        "scope": "whole_statute",
        "source_statute": "uk/1",
        "diagnostic": UK_FIXED_TERM_EXPIRY_UNPARSEABLE,
        "blocking": True,
    }
