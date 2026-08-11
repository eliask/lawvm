from __future__ import annotations

from pathlib import Path

from scripts.inventory_uk_legal_addresses import (
    DEFAULT_CATALOG,
    UKLegalAddressSite,
    _read_catalog,
    inventory_violations,
    inventory_paths,
)


def test_inventory_catches_new_dynamic_constructor() -> None:
    baseline = UKLegalAddressSite(
        site_id="stable",
        path="src/lawvm/uk_legislation/example.py",
        line=1,
        column=0,
        owner="uk_legislation",
        function="f",
        path_shape="literal_sequence",
        root_shape="literal_string",
        ordinal_shape="omitted",
        classification="typed_coordinate_replacement",
        review_reason="reviewed",
    )
    current = UKLegalAddressSite(
        site_id="new",
        path="src/lawvm/uk_legislation/new.py",
        line=2,
        column=0,
        owner="uk_legislation",
        function="f",
        path_shape="dynamic_name",
        root_shape="omitted",
        ordinal_shape="omitted",
        classification="intentional_dynamic_source_witness",
        review_reason="dynamic",
    )

    violations = inventory_violations((baseline, current), (baseline,))

    assert len(violations) == 1
    assert "requires review" in violations[0]


def test_inventory_rejects_derived_address_that_drops_sparse_ordinals() -> None:
    baseline = UKLegalAddressSite(
        site_id="stable",
        path="src/lawvm/uk_legislation/example.py",
        line=1,
        column=0,
        owner="uk_legislation",
        function="f",
        path_shape="derived_path_attribute",
        root_shape="derived_root_attribute",
        ordinal_shape="call",
        classification="typed_coordinate_replacement",
        review_reason="reviewed",
    )
    current = UKLegalAddressSite(
        site_id="new",
        path="src/lawvm/uk_legislation/new.py",
        line=2,
        column=0,
        owner="uk_legislation",
        function="f",
        path_shape="derived_path_attribute",
        root_shape="derived_root_attribute",
        ordinal_shape="omitted",
        classification="forbidden_derived_rebuild",
        review_reason="drops ordinals",
    )

    violations = inventory_violations((baseline, current), (baseline,))

    assert len(violations) == 1
    assert "new forbidden derived rebuild" in violations[0]


def test_inventory_rejects_address_replacement_that_clears_root() -> None:
    baseline = UKLegalAddressSite(
        site_id="stable-replacement",
        path="src/lawvm/uk_legislation/example.py",
        line=1,
        column=0,
        owner="uk_legislation",
        function="f",
        path_shape="derived_path_attribute",
        root_shape="preserved_by_replacement",
        ordinal_shape="preserved_by_replacement",
        classification="typed_coordinate_replacement",
        review_reason="reviewed",
        site_kind="address_replacement",
    )
    current = UKLegalAddressSite(
        site_id="new-replacement",
        path="src/lawvm/uk_legislation/new.py",
        line=2,
        column=0,
        owner="uk_legislation",
        function="f",
        path_shape="derived_path_attribute",
        root_shape="literal_none",
        ordinal_shape="preserved_by_replacement",
        classification="forbidden_derived_rebuild",
        review_reason="clears root",
        site_kind="address_replacement",
    )

    violations = inventory_violations((baseline, current), (baseline,))

    assert len(violations) == 1
    assert "new forbidden derived rebuild" in violations[0]


def test_inventory_catches_a_removed_reviewed_site() -> None:
    baseline = UKLegalAddressSite(
        site_id="removed",
        path="src/lawvm/uk_legislation/example.py",
        line=9,
        column=0,
        owner="uk_legislation",
        function="f",
        path_shape="literal_sequence",
        root_shape="literal_string",
        ordinal_shape="omitted",
        classification="typed_coordinate_replacement",
        review_reason="reviewed",
    )

    violations = inventory_violations((), (baseline,))

    assert len(violations) == 1
    assert "disappeared and requires review" in violations[0]


def test_inventory_has_no_path_only_rebuilds_in_current_uk_sources() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    sites = inventory_paths(
        (
            repo_root / "src/lawvm/uk_legislation",
            repo_root / "src/lawvm/tools",
        ),
        repo_root=repo_root,
    )

    assert not any(site.classification == "forbidden_derived_rebuild" for site in sites)
    assert any(site.site_kind == "address_replacement" for site in sites)
    assert any(site.site_kind == "projection" for site in sites)
    assert any(
        "identity-token projection" in site.review_reason
        for site in sites
        if site.site_kind == "projection"
    )
    assert len({site.site_id for site in sites}) == len(sites)


def test_inventory_catalog_is_a_ci_ratchet() -> None:
    """New or reclassified UK address constructors must be reviewed explicitly."""

    repo_root = Path(__file__).resolve().parents[1]
    sites = inventory_paths(
        (
            repo_root / "src/lawvm/uk_legislation",
            repo_root / "src/lawvm/tools",
        ),
        repo_root=repo_root,
    )
    baseline = _read_catalog(repo_root / DEFAULT_CATALOG)

    assert inventory_violations(sites, baseline) == ()


def test_inventory_site_ids_survive_unrelated_constructor_insertion(tmp_path: Path) -> None:
    """The audit ratchet must not use a file-global source ordinal as identity."""

    source_root = tmp_path / "src" / "lawvm" / "uk_legislation"
    source_root.mkdir(parents=True)
    source_path = source_root / "example.py"
    source_path.write_text(
        "from lawvm.core.ir import LegalAddress\n\n"
        "def targets():\n"
        "    first = LegalAddress(path=((\"section\", \"1\"),), root=\"body\")\n"
        "    second = LegalAddress(path=((\"section\", \"1\"),), root=\"body\")\n",
        encoding="utf-8",
    )
    before = inventory_paths((tmp_path / "src" / "lawvm" / "uk_legislation",), repo_root=tmp_path)
    before_ids = {site.site_id for site in before if site.site_kind == "constructor"}

    source_path.write_text(
        "from lawvm.core.ir import LegalAddress\n\n"
        "def targets():\n"
        "    inserted = LegalAddress(path=((\"subsection\", \"1\"),), root=\"body\")\n"
        "    first = LegalAddress(path=((\"section\", \"1\"),), root=\"body\")\n"
        "    second = LegalAddress(path=((\"section\", \"1\"),), root=\"body\")\n",
        encoding="utf-8",
    )
    after = inventory_paths((tmp_path / "src" / "lawvm" / "uk_legislation",), repo_root=tmp_path)
    after_ids = {site.site_id for site in after if site.site_kind == "constructor"}

    assert before_ids <= after_ids
