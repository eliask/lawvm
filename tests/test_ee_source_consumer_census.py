"""Full-path liveness tests for the Estonia source-consumer census."""

from __future__ import annotations

from pathlib import Path

from lawvm.estonia.source_consumer_census import (
    EESourceConsumerCensusDisposition,
    EESourceConsumerFallbackDisposition,
    EESourceConsumerPlane,
    build_ee_source_consumer_census,
)


def test_source_consumer_current_tree_retains_the_estonia_falsifier() -> None:
    report = build_ee_source_consumer_census(Path(__file__).resolve().parents[1])

    assert report.disposition is EESourceConsumerCensusDisposition.NO_QUALIFYING_CONSUMER
    assert report.fallback_disposition is EESourceConsumerFallbackDisposition.NOT_QUALIFIED
    assert report.finding_code == "ee_source_consumer_no_qualifying_consumer"
    assert report.replay_authorized is False
    assert report.authorizes_mutation is False
    assert report.qualifying_estonia_consumer_ids == ()
    assert report.qualifying_norway_consumer_ids == ()
    assert report.census_id.startswith("sha256:")


def test_source_consumer_inspected_symbols_are_live_but_not_exact_consumers() -> None:
    report = build_ee_source_consumer_census(Path(__file__).resolve().parents[1])
    by_id = {fact.consumer_id: fact for fact in (*report.estonia_facts, *report.norway_facts)}

    grounding = by_id["ee.authority_grounding.projection"]
    assert grounding.production_reference_count > 0
    assert grounding.plane is EESourceConsumerPlane.PROJECTION
    assert grounding.exact_source_subject is False
    assert grounding.mutation_consumer is False

    ee_resolver = by_id["ee.grafter.execution_authorization_observe"]
    no_resolver = by_id["no.grafter.execution_authorization_observe"]
    for resolver in (ee_resolver, no_resolver):
        assert resolver.maintained_consumer is True
        assert resolver.production_reference_count > 1
        assert resolver.exact_source_subject is False
        assert resolver.account_head_bound is False
        assert resolver.mutation_consumer is False
        assert resolver.control_flow_consumer is False


def test_source_consumer_census_keeps_state_and_control_flow_baseline_explicit() -> None:
    report = build_ee_source_consumer_census(Path(__file__).resolve().parents[1])
    routes = {fact.route for fact in report.control_flow_facts}

    assert routes == {
        "ee_apply_profile.authorization_resolver",
        "ee_authority_grounding.load_ee_authority_grounding",
        "no_apply_profile.authorization_resolver",
    }
    assert all(fact.state_effect != "legal_state_mutation" for fact in report.control_flow_facts)
    assert all(
        fact.control_flow_effect
        in {"does_not_select_or_reject_operations", "does_not_enter_replay"}
        for fact in report.control_flow_facts
    )
