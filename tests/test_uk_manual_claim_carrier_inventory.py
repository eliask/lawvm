"""Ratchet the UK manual-claim authority inventory.

The inventory is intentionally narrower than a runtime claim registry: it
audits authored primary dataclasses and records which fields are evidence,
effect-building input, ordering input, or a typed replay target.  This keeps a
new claim carrier from becoming an invisible replay escape hatch.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from lawvm.uk_legislation.manual_claim_store import _KIND_TO_BUCKET
from scripts.inventory_uk_manual_claim_carriers import (
    DEFAULT_CATALOG,
    UKManualClaimCarrierSite,
    _AUTHORITY_KINDS,
    _TARGET_BOUNDARIES,
    _read_catalog,
    inventory_paths,
    inventory_violations,
)


_REPO_ROOT = Path(__file__).resolve().parents[1]
_CLAIM_ROOT = _REPO_ROOT / "src" / "lawvm" / "uk_legislation"


def _current_sites() -> tuple[UKManualClaimCarrierSite, ...]:
    return inventory_paths((_CLAIM_ROOT,), repo_root=_REPO_ROOT)


def test_every_primary_claim_carrier_has_a_reviewed_authority_boundary() -> None:
    sites = _current_sites()

    assert len(sites) == 15
    assert len({site.site_id for site in sites}) == len(sites)
    assert all(site.authority_kind in _AUTHORITY_KINDS for site in sites)
    assert all(site.target_boundary in _TARGET_BOUNDARIES for site in sites)
    assert all(site.review_reason.strip() for site in sites)
    assert all(
        set(site.target_fields).issubset(site.fields)
        for site in sites
    )


def test_manual_store_claim_kinds_are_in_the_inventory() -> None:
    sites = _current_sites()
    claim_kinds = {
        claim_kind
        for site in sites
        for claim_kind in site.claim_kinds
    }

    assert set(_KIND_TO_BUCKET).issubset(claim_kinds)


def test_checked_catalog_is_a_clean_inventory_ratchet() -> None:
    sites = _current_sites()
    baseline = _read_catalog(_REPO_ROOT / DEFAULT_CATALOG)

    assert inventory_violations(sites, baseline) == ()


def test_new_claim_carrier_requires_explicit_review() -> None:
    sites = _current_sites()
    new_site = UKManualClaimCarrierSite(
        site_id="src/lawvm/uk_legislation/new_claim.py::NewClaim",
        path="src/lawvm/uk_legislation/new_claim.py",
        class_name="NewClaim",
        fields=("claim_id", "target"),
        claim_kinds=("new_claim",),
        authority_kind="unclassified",
        target_boundary="none",
        target_fields=("target",),
        review_reason="new primary claim carrier requires an explicit authority review",
    )

    violations = inventory_violations((*sites, new_site), sites)

    assert any("new claim carrier requires review" in item for item in violations)


def test_claim_carrier_metadata_changes_fail_the_ratchet() -> None:
    sites = _current_sites()
    changed = replace(sites[0], authority_kind="proof_only")

    violations = inventory_violations((changed, *sites[1:]), sites)

    assert any("authority changed" in item for item in violations)


def test_disappearing_target_field_fails_the_ratchet() -> None:
    sites = _current_sites()
    target_site = sites[0]
    missing_field = target_site.target_fields[0]
    changed = replace(
        target_site,
        fields=tuple(field for field in target_site.fields if field != missing_field),
    )

    violations = inventory_violations((changed, *sites[1:]), sites)

    assert any("target fields disappeared" in item for item in violations)
