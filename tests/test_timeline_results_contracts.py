from __future__ import annotations

from dataclasses import FrozenInstanceError
from typing import Any, cast

import pytest

from lawvm.core.ir import IRNode, IRStatute, LegalAddress, ProvisionTimeline
from lawvm.core.provenance import MigrationEvent
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.timeline import materialize_pit_ex
from lawvm.core.timeline_results import (
    MATERIALIZATION_MISSING_COVERAGE_RESIDUAL_REASON,
    MaterializationLineageDecision,
    MaterializationLineagePlan,
    MaterializationCoverage,
    MaterializationResult,
    TombstoneRecord,
    TimelineCompilationInputAccount,
    TimelineCompilationResult,
    TimelineIssue,
    TimelineIssueFindingDetail,
)


def _address() -> LegalAddress:
    return LegalAddress(path=(("section", "1"),))


def _statute() -> IRStatute:
    return IRStatute(
        statute_id="test/results",
        title="Results",
        body=IRNode(kind=IRNodeKind.BODY),
    )


def test_timeline_issue_rejects_unknown_kind() -> None:
    with pytest.raises(ValueError, match="kind"):
        TimelineIssue(kind=cast(Any, "python_order_won"), message="unowned selection")


def test_timeline_issue_is_a_non_positional_frozen_carrier() -> None:
    """Timeline diagnostics must not grow ambient dict/tuple semantics."""
    assert "__dict__" not in TimelineIssue.__slots__
    assert not hasattr(TimelineIssue, "__match_args__")

    issue = TimelineIssue(kind="missing_replace_target", message="target missing")
    with pytest.raises((AttributeError, FrozenInstanceError)):
        cast(Any, issue).message = "mutated"
    with pytest.raises(TypeError, match="positional argument"):
        cast(Any, TimelineIssue)("missing_replace_target", "target missing")


def test_timeline_issue_finding_detail_projects_the_owned_issue_wire() -> None:
    issue = TimelineIssue(
        kind="missing_replace_target",
        message="target missing",
        source_statute="2024/1",
        witness_event_ids=("event-1",),
    )
    detail = TimelineIssueFindingDetail(issue=issue)

    assert "__dict__" not in TimelineIssueFindingDetail.__slots__
    assert detail._to_jsonable() == issue.to_jsonable_dict()
    with pytest.raises(TypeError, match="must be TimelineIssue"):
        TimelineIssueFindingDetail(issue=cast(Any, object()))


@pytest.mark.parametrize(
    "carrier",
    (
        MaterializationLineagePlan,
        MaterializationLineageDecision,
        MaterializationCoverage,
        TombstoneRecord,
        MaterializationResult,
        TimelineCompilationInputAccount,
        TimelineCompilationResult,
    ),
)
def test_timeline_result_carriers_are_slotted_keyword_only_and_non_positional(
    carrier: type[object],
) -> None:
    assert "__dict__" not in cast(Any, carrier).__slots__
    assert not hasattr(carrier, "__match_args__")
    with pytest.raises(TypeError, match="positional argument"):
        cast(Any, carrier)("positional")


def test_timeline_issue_normalizes_witness_iterables() -> None:
    issue = TimelineIssue(
        kind="missing_replace_target",
        message="target missing",
        witness_event_ids=cast(Any, ["evt-2", "evt-1"]),
        witness_source_statutes=cast(Any, ["2024/2", "2024/1", "2024/1"]),
        witness_execution_dates=cast(Any, ["2024-02-01", "2024-01-01", "2024-01-01"]),
    )

    assert issue.witness_event_ids == ("evt-1", "evt-2")
    assert issue.witness_source_statutes == ("2024/1", "2024/2")
    assert issue.witness_execution_dates == ("2024-01-01", "2024-02-01")


@pytest.mark.parametrize(
    "field_name",
    ("witness_event_ids", "witness_source_statutes", "witness_execution_dates"),
)
def test_timeline_issue_rejects_scalar_witness_strings(field_name: str) -> None:
    with pytest.raises(TypeError, match="iterable of strings"):
        TimelineIssue(
            kind="missing_replace_target",
            message="target missing",
            **cast(Any, {field_name: "evt-1"}),
        )


def test_materialization_coverage_normalizes_required_dimensions() -> None:
    certificate = MaterializationCoverage(
        as_of="2024-01-01",
        query_type="governing",
        required_dimensions=cast(Any, ["territory"]),
    )

    assert certificate.required_dimensions == ("territory",)


def test_materialization_coverage_rejects_scalar_string_dimensions() -> None:
    with pytest.raises(TypeError, match="required_dimensions must be an iterable of strings, not a string"):
        MaterializationCoverage(
            as_of="2024-01-01",
            query_type="governing",
            required_dimensions=cast(Any, "territory"),
        )


def test_materialization_coverage_rejects_duplicate_dimensions() -> None:
    with pytest.raises(ValueError, match="required_dimensions must have unique dimensions"):
        MaterializationCoverage(
            as_of="2024-01-01",
            query_type="governing",
            required_dimensions=("territory", "territory"),
        )


@pytest.mark.parametrize(
    ("as_of", "query_type", "match"),
    [
        ("not-a-date", "governing", "as_of must be an exact YYYY-MM-DD date"),
        ("2024-02-30", "governing", "as_of must be a real calendar date"),
        ("2024-01-01", "unknown", "query_type is not supported"),
    ],
)
def test_materialization_coverage_rejects_invalid_query_rail(
    as_of: str,
    query_type: str,
    match: str,
) -> None:
    with pytest.raises(ValueError, match=match):
        MaterializationCoverage(as_of=as_of, query_type=cast(Any, query_type))


def test_materialization_coverage_accepts_base_sentinel_query_date() -> None:
    certificate = MaterializationCoverage(as_of="0000-00-00", query_type="governing")

    assert certificate.as_of == "0000-00-00"


def test_materialization_result_rejects_scalar_string_dimensions() -> None:
    with pytest.raises(TypeError, match="required_dimensions must be an iterable of strings, not a string"):
        MaterializationResult(
            materialization_status="degraded_missing_scope",
            statute=_statute(),
            required_dimensions=cast(Any, "territory"),
        )


def test_materialization_result_rejects_duplicate_dimensions() -> None:
    with pytest.raises(ValueError, match="required_dimensions must have unique dimensions"):
        MaterializationResult(
            materialization_status="degraded_missing_scope",
            statute=_statute(),
            required_dimensions=("territory", "territory"),
        )


def test_materialization_result_rejects_duplicate_ambiguous_addresses() -> None:
    address = _address()
    with pytest.raises(ValueError, match="ambiguous_addresses must have unique addresses"):
        MaterializationResult(
            materialization_status="degraded_missing_scope",
            statute=_statute(),
            required_dimensions=("territory",),
            ambiguous_addresses=(address, address),
        )


def test_materialization_result_rejects_materialized_with_blocking_issue() -> None:
    issue = TimelineIssue(kind="missing_replace_target", message="target missing")

    with pytest.raises(ValueError, match="blocking issues"):
        MaterializationResult(materialization_status="materialized", statute=_statute(), issues=(issue,))


def test_materialization_result_rejects_missing_scope_without_dimensions() -> None:
    with pytest.raises(ValueError, match="required_dimensions"):
        MaterializationResult(materialization_status="degraded_missing_scope", statute=_statute())


def _tombstone() -> TombstoneRecord:
    return TombstoneRecord(
        address=_address(),
        kind=IRNodeKind.SECTION.value,
        label="1",
        source_statute="2024/1",
    )


def test_tombstone_record_rejects_unknown_kind() -> None:
    with pytest.raises(ValueError, match="unsupported TombstoneRecord.kind"):
        TombstoneRecord(
            address=_address(),
            kind="not-an-ir-node-kind",
            label="1",
            source_statute="2024/1",
        )


def test_tombstone_record_requires_kind_and_label_to_match_address_leaf() -> None:
    with pytest.raises(ValueError, match="kind/label.*address leaf"):
        TombstoneRecord(
            address=_address(),
            kind=IRNodeKind.SUBSECTION.value,
            label="1",
            source_statute="2024/1",
        )


def test_materialization_result_rejects_duplicate_tombstone_addresses() -> None:
    tombstone = _tombstone()
    with pytest.raises(ValueError, match="tombstones must have unique addresses"):
        MaterializationResult(
            materialization_status="materialized",
            statute=_statute(),
            tombstones=(tombstone, tombstone),
        )


@pytest.mark.parametrize(
    ("as_of", "query_type", "match"),
    [
        ("not-a-date", "governing", "as_of must be an exact YYYY-MM-DD date"),
        ("2024-01-01", "unknown", "query_type must be one of"),
    ],
)
def test_empty_materialization_validates_query_boundary(
    as_of: str,
    query_type: str,
    match: str,
) -> None:
    """An empty timeline still emits a governed PIT certificate."""
    with pytest.raises(ValueError, match=match):
        materialize_pit_ex({}, as_of, query_type=cast(Any, query_type))


def test_materialization_result_rejects_certificate_count_drift() -> None:
    certificate = MaterializationCoverage(
        as_of="2024-01-01",
        query_type="governing",
        ambiguous_address_count=2,
        required_dimensions=("territory",),
    )

    with pytest.raises(ValueError, match="ambiguous_address_count"):
        MaterializationResult(
            materialization_status="degraded_missing_scope",
            statute=_statute(),
            required_dimensions=("territory",),
            ambiguous_addresses=(_address(),),
            certificate=certificate,
        )


def test_materialization_wire_artifact_preserves_tombstones() -> None:
    tombstone = TombstoneRecord(
        address=_address(),
        kind=IRNodeKind.SECTION.value,
        label="1",
        source_statute="2024/1",
        effective="2024-02-01",
        enacted="2024-01-01",
        variant_kind="temporary",
        op_id="op:repeal:1",
        disposition="temporary_expiry",
    )

    artifact = MaterializationResult(
        materialization_status="materialized",
        statute=_statute(),
        tombstones=(tombstone,),
    ).to_wire_artifact()

    payload = cast(dict[str, Any], artifact.payload)
    assert payload["tombstones"] == (tombstone.to_jsonable_dict(),)
    wire = artifact.to_jsonable_dict()
    wire_payload = cast(dict[str, Any], wire["payload"])
    assert wire_payload["tombstones"] == [
        {
            "address": [{"kind": "section", "label": "1"}],
            "kind": "section",
            "label": "1",
            "source_statute": "2024/1",
            "effective": "2024-02-01",
            "enacted": "2024-01-01",
            "variant_kind": "temporary",
            "op_id": "op:repeal:1",
            "disposition": "temporary_expiry",
        }
    ]


def test_materialization_wire_artifact_marks_missing_scope_as_partial() -> None:
    artifact = MaterializationResult(
        materialization_status="degraded_missing_scope",
        statute=_statute(),
        required_dimensions=("territory",),
        certificate=MaterializationCoverage(
            as_of="2024-01-01",
            query_type="governing",
            required_dimensions=("territory",),
        ),
    ).to_wire_artifact()

    assert artifact.processing_status.kind == "partial"
    assert artifact.processing_status.blockers == (
        "materialization_degraded_missing_scope",
    )


def test_materialization_wire_artifact_marks_missing_certificate_as_partial() -> None:
    artifact = MaterializationResult(
        materialization_status="materialized",
        statute=_statute(),
    ).to_wire_artifact()

    assert artifact.processing_status.kind == "partial"
    assert artifact.processing_status.blockers == (
        MATERIALIZATION_MISSING_COVERAGE_RESIDUAL_REASON,
    )


def test_timeline_compilation_result_freezes_timeline_mapping() -> None:
    address = _address()
    timelines = {address: ProvisionTimeline(address=address)}
    result = TimelineCompilationResult(timelines=timelines)

    timelines[LegalAddress(path=(("section", "2"),))] = ProvisionTimeline(
        address=LegalAddress(path=(("section", "2"),))
    )

    assert tuple(result.timelines) == (address,)
    with pytest.raises(TypeError):
        cast(Any, result.timelines)[LegalAddress(path=(("section", "3"),))] = ProvisionTimeline(
            address=LegalAddress(path=(("section", "3"),))
        )


def test_timeline_compilation_result_rejects_mismatched_mapping_key() -> None:
    with pytest.raises(ValueError, match="mapping key"):
        TimelineCompilationResult(
            timelines={
                _address(): ProvisionTimeline(address=LegalAddress(path=(("section", "2"),)))
            }
        )


def test_materialization_lineage_plan_normalizes_migration_events() -> None:
    source = _address()
    destination = LegalAddress(path=(("section", "2"),))
    event = MigrationEvent(
        event_id="mig:test:1",
        kind="move",
        from_address=source,
        to_address=destination,
        effective="2024-01-01",
    )

    plan = MaterializationLineagePlan(
        mode="raw_with_migrations",
        migration_events=cast(Any, [event]),
    )

    assert plan.migration_events == (event,)


def test_materialization_lineage_plan_rejects_invalid_mode() -> None:
    with pytest.raises(ValueError, match="mode"):
        MaterializationLineagePlan(mode=cast(Any, "raw_last_write_wins"))


def test_materialization_lineage_decision_freezes_timeline_mapping() -> None:
    address = _address()
    timelines = {address: ProvisionTimeline(address=address)}

    decision = MaterializationLineageDecision(
        timelines=timelines,
        timeline_source="raw",
        lineage_plan=MaterializationLineagePlan(mode="raw_with_migrations"),
    )

    timelines[LegalAddress(path=(("section", "2"),))] = ProvisionTimeline(
        address=LegalAddress(path=(("section", "2"),))
    )

    assert tuple(decision.timelines) == (address,)
    with pytest.raises(TypeError):
        cast(Any, decision.timelines)[LegalAddress(path=(("section", "3"),))] = ProvisionTimeline(
            address=LegalAddress(path=(("section", "3"),))
        )


def test_materialization_lineage_decision_rejects_invalid_source() -> None:
    with pytest.raises(ValueError, match="timeline_source"):
        MaterializationLineageDecision(
            timelines={_address(): ProvisionTimeline(address=_address())},
            timeline_source=cast(Any, "python_order"),
            lineage_plan=MaterializationLineagePlan(mode="raw_with_migrations"),
        )
