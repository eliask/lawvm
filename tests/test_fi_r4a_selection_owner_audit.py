"""Guard the real R4a/R4b finite-selection owner-fit boundaries."""

from dataclasses import replace

from lawvm.core.timeline_results import (
    MaterializationLineageDecision,
    MaterializationLineagePlan,
)
from lawvm.core.timeline_selection import select_active_version_ex
import lawvm.finland.replay_products as replay_products_module
from lawvm.finland.source_history_qualification import (
    FiReplaySourceHistoryQualificationStatus,
)
from tests.corpus_pin_helpers import replay_xml_for_test


def test_fi_r4a_real_four_cells_are_observed_but_population_is_unqualified() -> None:
    replay = replay_xml_for_test("2023/127", mode="legal_pit", quiet=True)
    target_paths = (
        (('section', '3'),),
        (('section', '4'),),
    )
    target_timelines = tuple(
        timeline
        for address, timeline in replay.timelines.items()
        if address.path in target_paths
    )
    assert len(target_timelines) == 2
    assert all(len(timeline.versions) == 2 for timeline in target_timelines)

    observed_cells = []
    for timeline in target_timelines:
        for as_of in ("2026-01-25", "2026-01-26"):
            result = select_active_version_ex(
                timeline,
                as_of,
                query_type="governing",
            )
            assert result.selection_status == "selected"
            assert result.certificate is not None
            assert result.certificate.selected_rail == "background"
            observed_cells.append(
                (
                    timeline.address,
                    as_of,
                    result.certificate.candidate_count,
                    result.version.content_hash if result.version else None,
                )
            )

    assert len(observed_cells) == 4
    assert sorted(cell[2] for cell in observed_cells) == [1, 1, 2, 2]
    assert any(finding.kind == "TIME.TYPED_EFFECTIVE_DATE_AUTHORITY" for finding in replay.findings)
    assert any(finding.kind == "TIME.TYPED_COMMENCEMENT_EVENT_PROMOTED" for finding in replay.findings)
    assert replay.source_history_qualification.status is (
        FiReplaySourceHistoryQualificationStatus.NOT_COMPUTED
    )
    assert replay.identity_ledger.events == ()


def test_fi_fs1a_rekeyed_only_projection_uses_exact_pit_input() -> None:
    replay = replay_xml_for_test(
        "2009/953",
        mode="legal_pit",
        quiet=True,
        build_full_products=True,
    )
    projection = replay.products.materialized_timeline_population
    assert projection is not None
    assert projection.available
    assert projection.pit_input_source == "rekeyed"
    assert projection.pit_input_adjustment == "none"
    assert projection.lineage_mode == "rekeyed_only"
    assert {
        item.address: item.timeline for item in projection.timelines
    } == dict(replay.products.timelines)


def test_fi_fs1a_raw_lineage_projection_uses_exact_pit_input(monkeypatch) -> None:
    original = replay_products_module._select_pit_lineage_inputs
    captured: list[MaterializationLineageDecision] = []

    def force_raw_lineage(
        raw_timelines,
        rekeyed_timelines,
        migration_events,
        *,
        as_of,
        **kwargs,
    ) -> MaterializationLineageDecision:
        original_decision = original(
            raw_timelines,
            rekeyed_timelines,
            migration_events,
            as_of=as_of,
            **kwargs,
        )
        decision = replace(
            original_decision,
            timelines=raw_timelines,
            timeline_source="raw",
            lineage_plan=MaterializationLineagePlan(
                mode="raw_with_migrations",
                migration_events=tuple(migration_events),
            ),
            reason="destination_occupancy_collision",
        )
        captured.append(decision)
        return decision

    monkeypatch.setattr(
        replay_products_module,
        "_select_pit_lineage_inputs",
        force_raw_lineage,
    )
    replay = replay_xml_for_test(
        "2009/953",
        mode="legal_pit",
        quiet=True,
        build_full_products=True,
    )

    projection = replay.products.materialized_timeline_population
    assert projection is not None
    assert captured
    assert projection.available
    assert projection.pit_input_source == "raw"
    assert projection.lineage_mode == "raw_with_migrations"
    assert {
        item.address: item.timeline for item in projection.timelines
    } == dict(captured[0].timelines)


def test_fi_fs1a_official_consolidation_projection_uses_exact_pit_input() -> None:
    replay = replay_xml_for_test(
        "2002/1126",
        mode="official_consolidation",
        quiet=True,
        build_full_products=True,
    )
    projection = replay.products.materialized_timeline_population
    assert projection is not None
    assert projection.available
    assert projection.pit_input_source == "rekeyed"
    assert projection.pit_input_adjustment == "oracle_reflected_section_versions"

    section_2 = next(
        item
        for item in projection.timelines
        if item.address.path == (("section", "2"),)
    )
    published_section_2 = replay.products.timelines[section_2.address]
    reflected_version = next(
        version
        for version in section_2.timeline.versions
        if version.source is not None and version.source.statute_id == "2004/466"
    )
    published_version = next(
        version
        for version in published_section_2.versions
        if version.source is not None and version.source.statute_id == "2004/466"
    )
    assert reflected_version.expires == ""
    assert published_version.expires == "2006-01-01"
