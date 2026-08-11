"""Regressions proving Finland timeline ownership before materialization."""

from __future__ import annotations

from lawvm.core.invariant_profiles import core_replay_strict_profile
from lawvm.core.ir import LegalAddress
from lawvm.core.ir_helpers import irnode_to_text
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.timeline_invariants import check_all_timeline_invariants_typed
from lawvm.core.timeline import provision_lineage
from lawvm.core.timeline_selection import select_active_version
from tests.corpus_pin_helpers import replay_xml_for_test


def test_1993_1054_preserves_both_lineage_histories_across_occupied_destination() -> None:
    master = replay_xml_for_test("1993/1054", mode="legal_pit", quiet=True)
    products = master.products
    assert products.timelines is not None
    assert products.materialization_spec is not None

    source_address = LegalAddress(
        path=(
            ("part", "6"),
            ("chapter", "24"),
            ("section", "3"),
            ("subsection", "3"),
        )
    )
    destination_address = LegalAddress(
        path=(
            ("part", "6"),
            ("chapter", "24"),
            ("section", "3"),
            ("subsection", "4"),
        )
    )
    source_timeline = products.timelines[source_address]
    destination_timeline = products.timelines[destination_address]

    # Migration must not erase the source lineage's pre-effective history.
    source_before_move = select_active_version(source_timeline, "2011-02-28")
    assert source_before_move is not None
    assert source_before_move.content is not None
    assert "Kirkonkirjoihin sisältyvien väestötietojen oikaisusta" in irnode_to_text(
        source_before_move.content
    )

    # The occupied destination keeps its native history before E.
    destination_before_move = select_active_version(
        destination_timeline,
        "2011-02-28",
    )
    assert destination_before_move is not None
    assert destination_before_move.content is not None
    assert "Vain valmistelua tai täytäntöönpanoa" in irnode_to_text(
        destination_before_move.content
    )

    # At E, the source address carries both the migration tombstone and a
    # separately authored native rebirth.  Neither entire historical bucket is
    # rekeyed or silently discarded.
    source_after_move = select_active_version(source_timeline, "2011-03-01")
    assert source_after_move is not None
    assert source_after_move.content is not None
    assert "Edellä 1 momentissa tarkoitettuun päätökseen" in irnode_to_text(
        source_after_move.content
    )
    source_effective_versions = [
        version
        for version in source_timeline.versions
        if version.effective == "2011-03-01"
    ]
    assert any(version.content is None for version in source_effective_versions)
    assert any(version.content is not None for version in source_effective_versions)
    destination_after_move = select_active_version(
        destination_timeline,
        "2011-03-01",
    )
    assert destination_after_move is not None
    assert destination_after_move.content is not None
    assert "Kirkonkirjoihin sisältyvien väestötietojen oikaisusta" in irnode_to_text(
        destination_after_move.content
    )
    lineage = provision_lineage(
        products.timelines,
        source_address,
        migration_events=products.migration_events,
        as_of_date="2011-03-01",
    )
    lineage_text = " ".join(
        irnode_to_text(version.content)
        for version in lineage
        if version.content is not None
    )
    assert "Kirkonkirjoihin sisältyvien väestötietojen oikaisusta" in lineage_text
    assert "Vain valmistelua tai täytäntöönpanoa" not in lineage_text
    assert any(version.content is None for version in lineage)

    violations = check_all_timeline_invariants_typed(
        products.materialized_state.ir,
        products.timelines,
        str(products.materialization_spec.as_of),
        families=core_replay_strict_profile("corpus_pin").timeline_invariants,
    )
    overlap = [v for v in violations if v.kind == "overlapping_permanent"]
    assert overlap == []


def test_2000_256_2024_273_item_repeals_survive_materialization() -> None:
    # Pin the PIT before 2026/668's later replacement of item 4.  This
    # regression witnesses the 2024/273 repeal wave and must not accidentally
    # assert against a newer legal version as the embedded corpus advances.
    master = replay_xml_for_test(
        "2000/256",
        mode="legal_pit",
        as_of="2026-01-01",
        quiet=True,
    )
    section = next(
        child
        for chapter in master.materialized_state.ir.children
        if chapter.kind is IRNodeKind.CHAPTER and chapter.label == "2"
        for child in chapter.children
        if child.kind is IRNodeKind.SECTION and child.label == "5"
    )
    text = " ".join(irnode_to_text(section).split())

    assert "4) hallintojohtajalla ja viestintäjohtajalla ylempi korkeakoulututkinto" in text
    assert "7 a) asiantuntijalla korkeakoulututkinto" in text
    assert "10) tiedottajalla" not in text
    assert "16) kirjastoamanuenssilla" not in text
    assert "17) kielenkääntäjällä korkeakoulututkinto tai muu soveltuva tutkinto" in text
    assert "perehtyneisyys viran tehtäväalaan" in text


def test_1940_378_1994_318_restructure_relabel_preserves_moved_voimaantulo_section() -> None:
    master = replay_xml_for_test("1940/378", mode="legal_pit", quiet=True)
    section = next(
        child
        for chapter in master.materialized_state.ir.children
        if chapter.kind is IRNodeKind.CHAPTER and chapter.label == "7"
        for child in chapter.children
        if child.kind is IRNodeKind.SECTION and child.label == "61"
    )
    text = " ".join(irnode_to_text(section).split())

    assert "Tämä laki tulee voimaan 1 päivänä elokuuta 1940" in text
    assert "Tätä lakia sovelletaan niihinkin tapauksiin" in text
    assert "Jos perintö tai lahjaveroasia" in text
    authority_findings = [
        finding
        for finding in master.findings
        if finding.kind == "APPLY.CONTAINER_CHILD_SNAPSHOT_OWNED_BY_RENUMBER"
        and finding.source_statute == "1994/318"
        and finding.detail.get("target") == "chapter:7/section:61"
    ]
    assert authority_findings == []
