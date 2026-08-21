"""Temporal-shape guard at the shared ``ProvisionVersion`` carrier waist."""

import pytest
from typing import cast

from lawvm.core.ir import (
    PROVISION_TIMELINE_CARRIER_RULE_ID,
    PROVISION_TIMELINE_CHRONOLOGICAL_SUCCESSOR_RULE_ID,
    PROVISION_VERSION_DATE_RULE_ID,
    IRNode,
    LegalAddress,
    ProvisionTimeline,
    ProvisionVersion,
    reseal_provision_timeline_chronological_order,
)
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.timeline_selection import select_active_version_ex

def _section() -> IRNode:
    return IRNode(kind=IRNodeKind.SECTION, label="1", text="text")


@pytest.mark.parametrize(
    ("field", "value"),
    (
        ("effective", "2026-2-1"),
        ("effective", "2026-02-30"),
        ("effective", "not-a-date"),
        ("enacted", "2026/01/01"),
        ("expires", "2026-13-01"),
        ("expires", "0000-00-00"),
    ),
)
def test_provision_version_rejects_malformed_temporal_carriers(
    field: str,
    value: str,
) -> None:
    with pytest.raises(ValueError, match=PROVISION_VERSION_DATE_RULE_ID):
        if field == "effective":
            ProvisionVersion(effective=value, content=_section())
        elif field == "enacted":
            ProvisionVersion(effective="2025-01-01", enacted=value, content=_section())
        else:
            ProvisionVersion(effective="2025-01-01", expires=value, content=_section())


def test_provision_version_rejects_non_string_temporal_carrier() -> None:
    with pytest.raises(TypeError, match=PROVISION_VERSION_DATE_RULE_ID):
        ProvisionVersion(effective=cast(str, 20260101), content=_section())


def test_base_sentinel_is_preserved_only_for_precommencement_fields() -> None:
    address = LegalAddress(path=(("section", "1"),))
    version = ProvisionVersion(
        effective="0000-00-00",
        enacted="0000-00-00",
        content=_section(),
    )

    result = select_active_version_ex(
        ProvisionTimeline(address=address, versions=(version,)),
        "0000-00-00",
    )

    assert result.selection_status == "selected"
    assert result.version is version


def test_optional_enacted_and_expiry_dates_may_remain_unknown() -> None:
    version = ProvisionVersion(
        effective="2025-01-01",
        enacted="",
        expires="",
        content=_section(),
    )

    assert version.enacted == ""
    assert version.expires == ""


@pytest.mark.parametrize(
    "address",
    (cast(LegalAddress, "section:1"), cast(LegalAddress, None)),
)
def test_provision_timeline_rejects_non_address_carriers(address: LegalAddress) -> None:
    with pytest.raises(TypeError, match=PROVISION_TIMELINE_CARRIER_RULE_ID):
        ProvisionTimeline(address=address)


@pytest.mark.parametrize(
    "version",
    (cast(ProvisionVersion, "not-a-version"), cast(ProvisionVersion, None)),
)
def test_provision_timeline_rejects_non_version_members(version: ProvisionVersion) -> None:
    address = LegalAddress(path=(("section", "1"),))
    with pytest.raises(TypeError, match=PROVISION_TIMELINE_CARRIER_RULE_ID):
        ProvisionTimeline(address=address, versions=(version,))


def test_provision_timeline_rejects_missing_versions_collection() -> None:
    address = LegalAddress(path=(("section", "1"),))
    with pytest.raises(TypeError, match=PROVISION_TIMELINE_CARRIER_RULE_ID):
        ProvisionTimeline(
            address=address,
            versions=cast(tuple[ProvisionVersion, ...], None),
        )


def test_invalid_version_cannot_reach_selector_as_absent_state() -> None:
    """The production selector sees only a validated temporal carrier."""
    address = LegalAddress(path=(("section", "1"),))
    with pytest.raises(ValueError, match=PROVISION_VERSION_DATE_RULE_ID):
        ProvisionVersion(effective="2026-2-1", content=_section())

    valid = ProvisionVersion(effective="2026-02-01", content=_section())
    result = select_active_version_ex(
        ProvisionTimeline(address=address, versions=(valid,)),
        "2026-03-01",
    )
    assert result.selection_status == "selected"


def test_reseal_provision_timeline_chronological_order_preserves_address_and_order() -> None:
    """Packet B (`A-34` scope 6; PY-124 §D): named chronological successor owner.

    The owner preserves the exact subject address, sorts by
    ``(effective, enacted)`` -- reproducing the incumbent behaviour exactly
    -- and constructs one fresh ``ProvisionTimeline`` through the exact
    two-field constructor, never a caller-visible raw
    ``dataclasses.replace``.
    """
    address = LegalAddress(path=(("section", "1"),))
    later = ProvisionVersion(effective="2020-01-01", enacted="2020-01-01", content=_section())
    earlier = ProvisionVersion(effective="2019-01-01", enacted="2019-01-01", content=_section())
    tied_a = ProvisionVersion(effective="2019-06-01", enacted="2019-05-01", content=_section())
    tied_b = ProvisionVersion(effective="2019-06-01", enacted="2019-05-02", content=_section())
    timeline = ProvisionTimeline(address=address, versions=(later, earlier, tied_b, tied_a))

    resealed = reseal_provision_timeline_chronological_order(timeline)

    assert resealed.address is address
    assert resealed.versions == (earlier, tied_a, tied_b, later)
    # Idempotent: resealing an already-ordered timeline is a no-op on content.
    assert reseal_provision_timeline_chronological_order(resealed).versions == resealed.versions


def test_reseal_provision_timeline_chronological_order_rejects_non_timeline() -> None:
    with pytest.raises(TypeError, match=PROVISION_TIMELINE_CHRONOLOGICAL_SUCCESSOR_RULE_ID):
        reseal_provision_timeline_chronological_order(cast(ProvisionTimeline, "not-a-timeline"))
