"""Guard the real R4a/R4b finite-selection owner-fit boundaries."""

from dataclasses import replace

from lawvm.core.ir import LegalAddress
from lawvm.core.timeline_results import (
    MaterializationLineageDecision,
    MaterializationLineagePlan,
)
from lawvm.core.timeline_selection import select_active_version_ex
import lawvm.finland.replay_products as replay_products_module
from lawvm.substrate.timeline_selection_account import (
    TimelineSelectionAccountStatus,
    TimelineSelectionCellStatus,
    TimelineSelectionResidualCode,
)
from lawvm.finland.selection_dossier import (
    FI_R4B_SELECTION_ADDRESSES,
    FI_R4B_SELECTION_DATES,
    build_fi_2026_87_relative_selection_account,
)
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


def _r4b_real_replay():
    return replay_xml_for_test(
        "2023/127",
        mode="legal_pit",
        quiet=True,
        build_full_products=True,
    )


def test_fi_r4b_production_sink_is_live_and_neutral() -> None:
    accounts = []
    with_sink = replay_xml_for_test(
        "2023/127",
        mode="legal_pit",
        quiet=True,
        build_full_products=True,
        fi_r4b_selection_accounts_out=accounts,
    )
    without_sink = _r4b_real_replay()

    assert len(accounts) == 1
    account = accounts[0]
    assert account.qualified
    assert account.authorizes_mutation is False
    assert account.replay_authorized is False
    assert with_sink.state.ir == without_sink.state.ir
    assert with_sink.write_receipts == without_sink.write_receipts
    assert with_sink.findings == without_sink.findings
    assert with_sink.temporal_events == without_sink.temporal_events
    assert with_sink.migration_events == without_sink.migration_events


def _r4b_cell_map(account):
    return {(cell.address.path, cell.as_of): cell for cell in account.cells}


def test_fi_r4b_real_account_is_qualified_relative_to_two_target_timelines() -> None:
    replay = _r4b_real_replay()
    projection = replay.products.materialized_timeline_population
    assert projection is not None
    assert projection.pit_input_source == "rekeyed"
    assert projection.pit_input_adjustment == "none"
    account = build_fi_2026_87_relative_selection_account(replay)

    assert account.status is TimelineSelectionAccountStatus.QUALIFIED
    assert account.qualified
    assert len(account.population.timelines) > len(FI_R4B_SELECTION_ADDRESSES)
    assert set(FI_R4B_SELECTION_ADDRESSES).issubset(
        {item.address for item in account.population.timelines}
    )
    assert account.profile.population_scope == "complete"
    assert len(account.cells) == 4
    assert all(cell.status is TimelineSelectionCellStatus.SELECTED for cell in account.cells)
    assert account.authorizes_mutation is False
    assert account.replay_authorized is False
    assert account.source_currentness_not_computed is True
    assert account.portable_version_identity_not_computed is True
    assert {
        finding.code for finding in account.findings
    } >= {
        "source_currentness_not_computed",
        "portable_version_identity_not_computed",
        "fi_r4b.population_scope_precommitted",
    }

    cells = _r4b_cell_map(account)
    for address in FI_R4B_SELECTION_ADDRESSES:
        timeline = replay.timelines[address]
        for as_of in FI_R4B_SELECTION_DATES:
            core_result = select_active_version_ex(
                timeline,
                as_of,
                query_type="governing",
            )
            cell = cells[(address.path, as_of)]
            assert core_result.selection_status == "selected"
            assert core_result.version is not None
            assert cell.selected_candidate_id is not None
            assert cell.selected_state_root is not None
            assert any(
                row.candidate.content_root == core_result.version.content_hash
                for row in cell.candidates
                if row.candidate.candidate_id == cell.selected_candidate_id
            )


def test_fi_r4b_rejects_pit_input_source_provenance_mismatch() -> None:
    replay = _r4b_real_replay()
    projection = replay.products.materialized_timeline_population
    assert projection is not None
    tampered = replace(projection, pit_input_source="raw")
    replay_with_tampered_projection = replace(
        replay,
        products=replace(
            replay.products,
            materialized_timeline_population=tampered,
        ),
    )

    account = build_fi_2026_87_relative_selection_account(
        replay_with_tampered_projection
    )

    assert not account.qualified
    assert any(
        residual.code is TimelineSelectionResidualCode.MISSING_TIMELINE
        for residual in account.residuals
    )
    assert any(
        finding.code == "fi_r4b.materializer_population_unavailable"
        and "provenance" in finding.detail
        for finding in account.findings
    )


def test_fi_r4b_rejects_pit_input_adjustment_provenance_mismatch() -> None:
    replay = _r4b_real_replay()
    projection = replay.products.materialized_timeline_population
    assert projection is not None
    tampered = replace(
        projection,
        pit_input_adjustment="oracle_reflected_section_versions",
    )
    replay_with_tampered_projection = replace(
        replay,
        products=replace(
            replay.products,
            materialized_timeline_population=tampered,
        ),
    )

    account = build_fi_2026_87_relative_selection_account(
        replay_with_tampered_projection
    )

    assert not account.qualified
    assert any(
        finding.code == "fi_r4b.materializer_population_unavailable"
        and "adjustment" in finding.detail
        for finding in account.findings
    )


def test_fi_r4b_rejects_detached_materialization_spec_provenance() -> None:
    replay = _r4b_real_replay()
    projection = replay.products.materialized_timeline_population
    assert projection is not None
    materialization_spec = replay.products.materialization_spec
    assert materialization_spec is not None
    detached_spec = replace(
        materialization_spec,
        lineage_reason="native_rebirth_after_renumber",
    )
    replay_with_detached_spec = replace(
        replay,
        products=replace(
            replay.products,
            materialization_spec=detached_spec,
        ),
    )

    account = build_fi_2026_87_relative_selection_account(replay_with_detached_spec)

    assert not account.qualified
    assert any(
        finding.code == "fi_r4b.materializer_population_unavailable"
        and "materialization specification" in finding.detail
        for finding in account.findings
    )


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


def test_fi_r4b_replay_timeline_mapping_order_is_not_selection_identity() -> None:
    replay = _r4b_real_replay()
    baseline = build_fi_2026_87_relative_selection_account(replay)
    projection = replay.products.materialized_timeline_population
    assert projection is not None
    reversed_projection = replace(
        projection,
        timelines=tuple(reversed(projection.timelines)),
    )
    permuted = replace(
        replay,
        products=replace(
            replay.products,
            materialized_timeline_population=reversed_projection,
        ),
    )

    account = build_fi_2026_87_relative_selection_account(permuted)
    assert account.qualified
    assert account.account_root == baseline.account_root
    assert account.population.population_root == baseline.population.population_root


def test_fi_r4b_foreign_replay_id_is_blocked_and_not_relabeled() -> None:
    replay = _r4b_real_replay()
    foreign = replace(replay, ctx=replace(replay.ctx, id="2022/1"))

    account = build_fi_2026_87_relative_selection_account(foreign)

    assert not account.qualified
    assert account.population.work_id == "2022/1"
    assert any(
        residual.code is TimelineSelectionResidualCode.POPULATION_ROOT_MISMATCH
        for residual in account.residuals
    )


def test_fi_r4b_missing_target_timeline_is_a_typed_population_residual() -> None:
    replay = _r4b_real_replay()
    projection = replay.products.materialized_timeline_population
    assert projection is not None
    missing = tuple(
        item
        for item in projection.timelines
        if item.address != LegalAddress(path=(("section", "4"),))
    )
    replay_without_section_4 = replace(
        replay,
        products=replace(
            replay.products,
            materialized_timeline_population=replace(
                projection,
                timelines=missing,
            ),
        ),
    )

    account = build_fi_2026_87_relative_selection_account(replay_without_section_4)

    assert not account.qualified
    assert any(
        residual.code is TimelineSelectionResidualCode.MISSING_TIMELINE
        for residual in account.residuals
    )
    assert account.cells
    assert any(
        cell.status is TimelineSelectionCellStatus.BLOCKED for cell in account.cells
    )


def test_fi_r4b_temporal_owner_tamper_blocks_without_selection_authority() -> None:
    replay = _r4b_real_replay()
    tampered_events = tuple(
        replace(event, effective="2026-01-27") for event in replay.temporal_events
    )
    tampered = replace(
        replay,
        products=replace(replay.products, temporal_events=tampered_events),
    )

    account = build_fi_2026_87_relative_selection_account(tampered)

    assert not account.qualified
    assert account.replay_authorized is False
    assert any(
        residual.code is TimelineSelectionResidualCode.BOUNDARY_NOT_QUALIFIED
        for residual in account.residuals
    )
    assert any(
        finding.code == "fi_r4b.temporal_boundary_owner_not_qualified"
        for finding in account.findings
    )


def test_fi_r4b_missing_temporal_event_is_not_a_positive_selection_claim() -> None:
    replay = _r4b_real_replay()
    missing_event = replace(
        replay,
        products=replace(replay.products, temporal_events=()),
    )

    account = build_fi_2026_87_relative_selection_account(missing_event)

    assert account.status is TimelineSelectionAccountStatus.BLOCKED
    assert not account.qualified
    assert any(
        residual.code is TimelineSelectionResidualCode.BOUNDARY_NOT_QUALIFIED
        for residual in account.residuals
    )


def test_fi_r4b_reduced_products_emit_typed_unavailable_population() -> None:
    accounts = []
    replay = replay_xml_for_test(
        "2023/127",
        mode="legal_pit",
        quiet=True,
        build_full_products=False,
        fi_r4b_selection_accounts_out=accounts,
    )

    projection = replay.products.materialized_timeline_population
    assert projection is not None
    assert projection.available is False
    assert projection.timelines == ()
    assert projection.unavailable_reason
    assert projection.pit_input_source == "unavailable"
    assert projection.pit_input_adjustment == "none"
    assert len(accounts) == 1
    account = accounts[0]
    assert account.status is TimelineSelectionAccountStatus.BLOCKED
    assert not account.qualified
    assert any(
        finding.code == "fi_r4b.materializer_population_unavailable"
        for finding in account.findings
    )
