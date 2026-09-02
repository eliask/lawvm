import json
import os
import subprocess
import sys
import textwrap
from dataclasses import fields, is_dataclass, replace
from typing import Any, Literal

import pytest

from lawvm.substrate.canonical_json import canonical_json_bytes
from lawvm.core.ir import (
    IRNode,
    LegalAddress,
    LegalOperation,
    ProvisionVersion,
    ProvisionWriteOrigin,
    ScopePredicate,
)
from lawvm.core.ir_helpers import irnode_content_hash
from lawvm.core.insert_order import InsertOrder
from lawvm.core.provenance import ExpiryOverride, OperationSource, SourceAnchor
from lawvm.core.range_migration import RangeMigrationSpec
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.timeline_occurrence import (
    TIMELINE_OCCURRENCE_MAPPING_ROOT_PROFILE,
    TIMELINE_OCCURRENCE_MAPPING_ROOT_SCHEMA,
    TIMELINE_OUTPUT_ACCOUNT_ROOT_PROFILE,
    TIMELINE_OUTPUT_ACCOUNT_ROOT_SCHEMA,
    TIMELINE_VALUE_MAP_ROOT_PROFILE,
    TIMELINE_VALUE_MAP_ROOT_SCHEMA,
    OperationVersionProducer,
    TimelineFrozenOutputAccount,
    TimelineDeclaredProducerPopulation,
    TimelineFrozenOutputProduct,
    TimelineInputOccurrenceRef,
    TimelineInputPopulationKind,
    TimelineMapWorkspace,
    TimelineMapWorkspaceFinishBundle,
    StandaloneEventPlanningInputPopulation,
    TimelineOutputRootDomain,
    TimelineOutputRootInventory,
    TimelineOutputRootInventoryEntry,
    TimelineVersionEnrichmentJoin,
    _provision_version_root,
    _require_timeline_frozen_output_product,
    _require_timeline_output_root_inventory,
    _timeline_serving_value_map_primitive,
    _timeline_diagnostic_primitive,
    _timeline_occurrence_mapping_root,
    _timeline_output_account_root,
    _timeline_standalone_application_primitive,
    _timeline_value_map_root,
    _timeline_writer_receipt_primitive,
)
from lawvm.core.temporal import TemporalEvent, TemporalScope
from lawvm.core.timeline_results import (
    TimelineIssue,
    TimelineIssueCandidateSelectionSemanticDetail,
    TimelineIssueEventFact,
    TimelineIssueEventSemanticDetail,
    TimelineIssueExpectedObservedFact,
    TimelineIssueExpectedObservedSemanticDetail,
    TimelineIssueSelectionConflictKind,
    build_timeline_issue_candidate_state_commitment,
)
from lawvm.core.timeline_identity import timeline_identity_hash
from lawvm.core.timeline_selection import (
    VersionSelectionCandidateState,
    VersionSelectionConflict,
    VersionSelectionResult,
)
from lawvm.core.timeline_temporal_events import (
    _standalone_selection_conflict_diagnostics,
)


_ROOT_A = "sha256:" + ("ab" * 32)
_ROOT_B = "sha256:" + ("cd" * 32)
_ROOT_C = "sha256:" + ("ef" * 32)


def _version(
    text: str = "frozen",
    *,
    effective: str = "1990-01-01",
) -> ProvisionVersion:
    content = IRNode(kind=IRNodeKind.SECTION, label="1", text=text)
    return ProvisionVersion(
        effective=effective,
        enacted="1990-01-01",
        content=content,
        content_hash=irnode_content_hash(content),
    )


def _operation_producer(
    root: str,
    *,
    coordinate: int = 0,
) -> OperationVersionProducer:
    return OperationVersionProducer(
        input_occurrence_ref=TimelineInputOccurrenceRef(
            input_account_root=_ROOT_A,
            population_kind=TimelineInputPopulationKind.OPERATION_ROW,
            occurrence_coordinate=coordinate,
        ),
        operation_occurrence_root=root,
        execution_terminal_receipt_root=root,
        candidate_occurrence_root=root,
    )


def _population(
    *producers: OperationVersionProducer,
) -> TimelineDeclaredProducerPopulation:
    return TimelineDeclaredProducerPopulation(
        base=(),
        operation=producers,
        temporal_event=(),
        migration=(),
        committed_contribution=(),
    )


def _finish_one(
    *,
    producer_root: str = _ROOT_A,
    role: Literal["primary", "payload"] = "primary",
    address_label: str = "1",
    text: str = "frozen",
    version: ProvisionVersion | None = None,
) -> tuple[TimelineMapWorkspaceFinishBundle, ProvisionVersion]:
    producer = _operation_producer(producer_root)
    source_version = _version(text) if version is None else version
    workspace = TimelineMapWorkspace(legacy_input_account_root=_ROOT_A)
    workspace.declare_producer_population(_population(producer))
    landing = (
        workspace.land_operation_primary
        if role == "primary"
        else workspace.land_payload_descendant
    )
    landing(
        address=LegalAddress(path=(("section", address_label),)),
        version=source_version,
        occurrence_coordinate=0,
        candidate_occurrence_root=producer_root,
        operation_occurrence_root=producer_root,
        execution_terminal_receipt_root=producer_root,
    )
    return workspace.finish(), source_version


def _standalone_input_population(
    event: TemporalEvent,
    operations: tuple[LegalOperation, ...] = (),
) -> StandaloneEventPlanningInputPopulation:
    from lawvm.core.operation_calculus import (
        project_operation_identity_population,
    )
    from lawvm.core.timeline import _temporal_event_authority_binding
    from lawvm.core.timeline_occurrence import (
        StandaloneEventAuthoritySelectionPopulation,
        StandaloneEventPlanningInputPopulation,
        TimelineHistoryEventOccurrencePopulation,
        _ordered_temporal_event_root_from_tuple,
        _temporal_event_root_from_ordered_events,
    )
    from lawvm.core.timeline_results import (
        TimelineCompilationInputAccount,
        TimelineCompleteHistoryInputAccount,
    )
    if type(event) is not TemporalEvent:
        raise TypeError("standalone input fixture requires an exact event")
    events = (event,)
    legacy_account = TimelineCompilationInputAccount(
        base_statute_id="test/statute",
        base_date="",
        base_enacted_date="",
        base_root=_ROOT_A,
        operation_root=_ROOT_A,
        temporal_event_root=_temporal_event_root_from_ordered_events(events),
        migration_event_root=_ROOT_A,
        authorization_root=_ROOT_A,
        authority_context_root=_ROOT_A,
        label_normalization_root=_ROOT_A,
        operation_count=len(operations),
        temporal_event_count=1,
        migration_event_count=0,
        authorization_count=0,
    )
    complete_account = TimelineCompleteHistoryInputAccount.from_legacy(
        legacy_account,
        ordered_temporal_event_root=(
            _ordered_temporal_event_root_from_tuple(events)
        ),
    )
    event_population = TimelineHistoryEventOccurrencePopulation.build(
        events=events,
        complete_history_input_root=complete_account.account_root,
        input_account_root=legacy_account.account_root,
    )
    authority_population = StandaloneEventAuthoritySelectionPopulation(
        selections=(
            _temporal_event_authority_binding(
                event,
                list(operations),
                event_occurrence_coordinate=0,
            ),
        ),
        temporal_event_population=event_population,
        complete_history_input_account=complete_account,
    )
    return StandaloneEventPlanningInputPopulation(
        base_statute_id="test/statute",
        operations=operations,
        operation_identity_population=project_operation_identity_population(
            operations
        ),
        temporal_event_population=event_population,
        authority_selection_population=authority_population,
    )


def _finish_with_accepted_standalone_event(
    insertion_order: tuple[int, int],
) -> TimelineMapWorkspaceFinishBundle:
    from lawvm.core.branch_authority import branch_context_from_source
    from lawvm.core.provenance import OperationSource
    from lawvm.core.temporal import TemporalEvent, TemporalScope
    from lawvm.core.timeline_occurrence import (
        STANDALONE_EVENT_PLANNING_POLICY_ID,
        BaseVersionProducer,
        StandaloneEventOperationlessWriterSubject,
        StandaloneEventPlanApplied,
        StandaloneEventWriteBatch,
        TemporalEventVersionProducer,
        timeline_temporal_event_occurrence_root,
    )
    from lawvm.core.timeline_temporal_events import (
        plan_standalone_temporal_event,
    )

    addresses = (
        LegalAddress(path=(("section", "1"),)),
        LegalAddress(path=(("section", "2"),)),
    )
    source = OperationSource(
        statute_id="test/event-source",
        enacted="2000-01-01",
    )
    event = TemporalEvent(
        event_id="event:accepted-order-witness",
        kind="expire",
        effective="2000-01-01",
        expires="2000-01-01",
        scope=TemporalScope(target_statute="test/statute"),
        source=source,
    )
    input_population = _standalone_input_population(event)
    input_root = input_population.temporal_event_population.input_account_root
    base_producers = tuple(
        BaseVersionProducer(
            input_occurrence_ref=TimelineInputOccurrenceRef(
                input_account_root=_ROOT_A,
                population_kind=TimelineInputPopulationKind.OPERATION_ROW,
                occurrence_coordinate=coordinate,
            ),
            base_occurrence_root=root,
            terminal_receipt_root=root,
            seed_kind="structural",
        )
        for coordinate, root in enumerate((_ROOT_A, _ROOT_B))
    )
    event_producer = TemporalEventVersionProducer(
        event_occurrence_ref=TimelineInputOccurrenceRef(
            input_account_root=input_root,
            population_kind=TimelineInputPopulationKind.TEMPORAL_EVENT,
            occurrence_coordinate=0,
        ),
        event_occurrence_root=timeline_temporal_event_occurrence_root(event),
    )
    workspace = TimelineMapWorkspace(
        base_statute_id="test/statute",
        legacy_input_account_root=input_root,
    )
    workspace.declare_producer_population(
        TimelineDeclaredProducerPopulation(
            base=base_producers,
            operation=(),
            temporal_event=(event_producer,),
            migration=(),
            committed_contribution=(),
        )
    )
    versions = (_version("first"), _version("second"))
    for coordinate in insertion_order:
        workspace.seed_base_structural_version(
            address=addresses[coordinate],
            version=versions[coordinate],
            producer=base_producers[coordinate],
        )
    subject = StandaloneEventOperationlessWriterSubject(
        event=event,
        event_producer=event_producer,
        target_statute="test/statute",
        authority_source=source,
        branch_context=branch_context_from_source(source),
        planning_policy_id=STANDALONE_EVENT_PLANNING_POLICY_ID,
    )
    workspace.bind_standalone_event_input_population(
        input_population,
        planner=plan_standalone_temporal_event,
    )
    request = workspace.build_standalone_event_planning_request(subject)
    assert tuple(snapshot.address for snapshot in request.timeline_snapshots) == (
        addresses
    )
    outcome = plan_standalone_temporal_event(request)
    assert type(outcome) is StandaloneEventWriteBatch
    application = workspace.apply_standalone_event_plan(outcome)
    assert type(application) is StandaloneEventPlanApplied
    return workspace.finish()


def _finish_with_selected_standalone_event(
    *,
    effective: str,
    statute_id: str = "test/amendment",
    with_source_anchor: bool = True,
    unresolved_effect: bool = False,
    action: StructuralAction = StructuralAction.REPLACE,
    insert_order: InsertOrder | None = None,
    operation_anchor: LegalAddress | None = None,
    destination: LegalAddress | None = None,
    range_migration: RangeMigrationSpec | None = None,
) -> TimelineMapWorkspaceFinishBundle:
    from lawvm.core.branch_authority import branch_context_from_source
    from lawvm.core.temporal import (
        TemporalEventBindingMode,
    )
    from lawvm.core.timeline_occurrence import (
        STANDALONE_EVENT_PLANNING_POLICY_ID,
        BaseVersionProducer,
        StandaloneEventPlanApplied,
        StandaloneEventSelectedOperationWriterSubject,
        StandaloneEventWriteBatch,
        TemporalEventVersionProducer,
        timeline_temporal_event_occurrence_root,
    )
    from lawvm.core.timeline_temporal_events import (
        plan_standalone_temporal_event,
    )

    address = LegalAddress(path=(("section", "1"),))
    source_anchor = (
        SourceAnchor(
            source_artifact_id="artifact:test/amendment",
            byte_offset=7,
            byte_len=11,
            quote_hash=_ROOT_B,
        )
        if with_source_anchor
        else None
    )
    source = OperationSource(
        statute_id=statute_id,
        enacted="2000-01-01",
        effective=effective,
        source_anchor=source_anchor,
    )
    malformed_attrs: Any = {"non_canonical": b"payload"}
    operation = LegalOperation(
        op_id="operation:source",
        action=action,
        target=address,
        sequence=0,
        payload=(
            IRNode(
                kind=IRNodeKind.SECTION,
                label="1",
                text="unresolved effect",
                attrs=malformed_attrs,
            )
            if unresolved_effect
            else None
        ),
        anchor=operation_anchor,
        destination=destination,
        source=source,
        group_id="group:standalone",
        insert_order=insert_order,
        range_migration=range_migration,
    )
    event = TemporalEvent(
        event_id="event:operation-provenance",
        kind="expire",
        group_id="group:standalone",
        binding_mode=TemporalEventBindingMode.SCOPE_STANDALONE,
        effective="2000-01-01",
        expires="2000-01-01",
        scope=TemporalScope(
            target_statute="test/statute",
            exact_addresses=(address,),
        ),
    )
    input_population = _standalone_input_population(event, (operation,))
    input_root = input_population.temporal_event_population.input_account_root
    base_producer = BaseVersionProducer(
        input_occurrence_ref=TimelineInputOccurrenceRef(
            input_account_root=_ROOT_A,
            population_kind=TimelineInputPopulationKind.OPERATION_ROW,
            occurrence_coordinate=0,
        ),
        base_occurrence_root=_ROOT_A,
        terminal_receipt_root=_ROOT_A,
        seed_kind="structural",
    )
    identity_row = input_population.operation_identity_population.rows[0]
    operation_occurrence_root = (
        identity_row.producer_identity.producer_occurrence_root
    )
    operation_producer = OperationVersionProducer(
        input_occurrence_ref=TimelineInputOccurrenceRef(
            input_account_root=input_root,
            population_kind=TimelineInputPopulationKind.OPERATION_ROW,
            occurrence_coordinate=0,
        ),
        operation_occurrence_root=operation_occurrence_root,
        candidate_occurrence_root=timeline_identity_hash(
            {
                "schema": "timeline.operation_candidate_occurrence.internal.v2",
                "operation_occurrence_root": operation_occurrence_root,
            }
        ),
        execution_terminal_receipt_root=timeline_identity_hash(
            {
                "schema": "timeline.operation_terminal.internal.v2",
                "operation_occurrence_root": operation_occurrence_root,
            }
        ),
    )
    event_producer = TemporalEventVersionProducer(
        event_occurrence_ref=TimelineInputOccurrenceRef(
            input_account_root=input_root,
            population_kind=TimelineInputPopulationKind.TEMPORAL_EVENT,
            occurrence_coordinate=0,
        ),
        event_occurrence_root=timeline_temporal_event_occurrence_root(event),
    )
    workspace = TimelineMapWorkspace(
        base_statute_id="test/statute",
        legacy_input_account_root=input_root,
    )
    workspace.declare_producer_population(
        TimelineDeclaredProducerPopulation(
            base=(base_producer,),
            operation=(operation_producer,),
            temporal_event=(event_producer,),
            migration=(),
            committed_contribution=(),
        )
    )
    workspace.seed_base_structural_version(
        address=address,
        version=_version("selected"),
        producer=base_producer,
    )
    subject = StandaloneEventSelectedOperationWriterSubject(
        event=event,
        event_producer=event_producer,
        target_statute="test/statute",
        authority_source=source,
        branch_context=branch_context_from_source(source),
        planning_policy_id=STANDALONE_EVENT_PLANNING_POLICY_ID,
        selected_operation=operation,
        selected_operation_producer=operation_producer,
    )
    workspace.bind_standalone_event_input_population(
        input_population,
        planner=plan_standalone_temporal_event,
    )
    request = workspace.build_standalone_event_planning_request(subject)
    outcome = plan_standalone_temporal_event(request)
    assert type(outcome) is StandaloneEventWriteBatch
    application = workspace.apply_standalone_event_plan(outcome)
    assert type(application) is StandaloneEventPlanApplied
    return workspace.finish()


def _roots(
    bundle: TimelineMapWorkspaceFinishBundle,
) -> tuple[str, str, str]:
    inventory = bundle.frozen_product.root_inventory
    return (
        inventory.value_map.baseline_root,
        inventory.occurrence_mapping.baseline_root,
        inventory.output_account.baseline_root,
    )


def _decoded(value: bytes) -> dict[str, Any]:
    decoded = json.loads(value)
    assert type(decoded) is dict
    return decoded


def _rollback_output_account_v7_to_v6(account: dict[str, Any]) -> None:
    """Reconstruct the exact v6 open identity-result grammar from v7."""

    relation = account["standalone_planning_inputs"]
    relation["schema"] = (
        "timeline.frozen_standalone_planning_input_population.internal.v1"
    )
    replacements: dict[str, str] = {}
    for planning_input in relation["planning_inputs"]:
        old_root = planning_input["planning_input_root"]
        planning_input["schema"] = (
            "timeline.standalone_event.planning_input.internal.v1"
        )
        authority = planning_input["authority_binding"]
        if authority["variant"] == "selected_operation":
            identity = authority["selected_operation"]["operation_identity"]
            closed_preimage = identity["occurrence_preimage"]
            producer_preimage = {
                name: closed_preimage[name]
                for name in (
                    "effect_id",
                    "source_unit_id",
                    "source_artifact_id",
                    "source_span",
                    "source_quote_hash",
                    "effective",
                    "atomic_group_id",
                    "predecessor",
                )
            }
            if closed_preimage["effect_body"] is not None:
                producer_preimage["effect_body"] = closed_preimage[
                    "effect_body"
                ]
            if closed_preimage["derivation"] is not None:
                producer_preimage["derivation"] = closed_preimage[
                    "derivation"
                ]
            authority["selected_operation"]["operation_identity"] = {
                "identity_schema": identity["identity_schema"],
                "effect_id": closed_preimage["effect_id"],
                "occurrence_id": identity["occurrence_id"],
                "occurrence_preimage": producer_preimage,
                "residual_codes": identity["residual_codes"],
            }
        body = {
            name: value
            for name, value in planning_input.items()
            if name != "planning_input_root"
        }
        new_root = timeline_identity_hash(body)
        planning_input["planning_input_root"] = new_root
        replacements[old_root] = new_root

    def replace_references(value: Any) -> Any:
        if type(value) is dict:
            for name, item in value.items():
                value[name] = replace_references(item)
            return value
        if type(value) is list:
            for index, item in enumerate(value):
                value[index] = replace_references(item)
            return value
        if type(value) is str and value in replacements:
            return replacements[value]
        return value

    replace_references(account)
    relation["population_root"] = timeline_identity_hash(
        {
            "schema": (
                "timeline.standalone_event.planning_input.internal.v1.population"
            ),
            "planning_input_roots": sorted(
                planning_input["planning_input_root"]
                for planning_input in relation["planning_inputs"]
            ),
        }
    )
    account["schema"] = "timeline.output_account_root.internal.v6"
    account["profile"] = (
        "timeline.output_account.complete_declared_output_account.v6"
    )


def _rollback_output_account_v6_to_v5(account: dict[str, Any]) -> None:
    """Reconstruct the exact v5 copied-subject grammar from its v6 owner."""

    planning_relation = account.pop("standalone_planning_inputs")
    event_population = planning_relation["temporal_event_population"]
    events_by_coordinate = (
        {
            event["input_occurrence"]["occurrence_coordinate"]: event
            for event in event_population["events"]
        }
        if event_population is not None
        else {}
    )
    subjects_by_root: dict[str, dict[str, Any]] = {}
    for planning_input in planning_relation["planning_inputs"]:
        event = events_by_coordinate[
            planning_input["event_occurrence_coordinate"]
        ]["event"]
        authority_binding = planning_input["authority_binding"]
        if authority_binding["variant"] == "operationless":
            authority_source = event["source"]
            selected_operation: dict[str, Any] | None = None
            variant = "StandaloneEventOperationlessWriterSubject"
        else:
            selected = authority_binding["selected_operation"]
            authority_source = selected["source"]
            selected_operation = {
                "op_id": selected["op_id"],
                "producer_root": selected["producer_root"],
            }
            variant = "StandaloneEventSelectedOperationWriterSubject"
        branch_context = (
            {
                "authority_layer": authority_source["authority_layer"],
                "legal_status": authority_source["legal_status"],
                "branch_id": authority_source["branch_id"],
                "scenario_id": authority_source["scenario_id"],
            }
            if authority_source is not None
            else {
                "authority_layer": "unbound",
                "legal_status": "unknown",
                "branch_id": "",
                "scenario_id": "",
            }
        )
        subject = {
            "variant": variant,
            "event": event,
            "event_producer_root": planning_input["event_producer_root"],
            "target_statute": planning_input["target_statute"],
            "authority_source": authority_source,
            "branch_context": branch_context,
            "planning_policy_id": planning_input["planning_policy_id"],
        }
        if selected_operation is not None:
            subject["selected_operation"] = selected_operation
        subjects_by_root[planning_input["planning_input_root"]] = subject

    def restore_transformation(transformation: dict[str, Any]) -> None:
        writer_subject = transformation["writer_subject"]
        if writer_subject["variant"] == "standalone_planning_input_reference":
            transformation["writer_subject"] = subjects_by_root[
                writer_subject["planning_input_root"]
            ]

    for transformation in account["transformations"]["transformations"]:
        restore_transformation(transformation)
    for receipt in account["writer_coordinate_receipts"]["receipts"]:
        restore_transformation(receipt["transformation"])
    for terminal in account["standalone_event_terminals"]["terminals"]:
        outcome = terminal["planning_outcome"]
        request = outcome["request"]
        planning_input_root = request.pop("planning_input_root")
        planning_input = next(
            row
            for row in planning_relation["planning_inputs"]
            if row["planning_input_root"] == planning_input_root
        )
        subject = subjects_by_root[planning_input_root]
        request["subject"] = subject
        request["base_statute_id"] = planning_input["base_statute_id"]
        request["temporal_event_population_root"] = planning_input[
            "temporal_event_population_root"
        ]
        for write in outcome.get("writes", []):
            assert write.pop("planning_input_root") == planning_input_root
            write["event_subject"] = subject
            write["event_producer_root"] = planning_input[
                "event_producer_root"
            ]
        for receipt in terminal["transformation_receipts"]:
            restore_transformation(receipt["transformation"])

    account["schema"] = "timeline.output_account_root.internal.v5"
    account["profile"] = (
        "timeline.output_account.complete_declared_output_account.v5"
    )
    account["transformations"]["schema"] = (
        "timeline.frozen_transformation_population.internal.v1"
    )
    account["writer_coordinate_receipts"]["schema"] = (
        "timeline.frozen_writer_coordinate_receipt_population.internal.v2"
    )
    account["standalone_event_terminals"]["schema"] = (
        "timeline.frozen_standalone_event_terminal_population.internal.v4"
    )


def test_frozen_root_inventory_has_exact_profiles_and_baseline_pins() -> None:
    bundle, _version_carrier = _finish_one()
    product = bundle.frozen_product
    inventory = product.root_inventory

    assert type(product) is TimelineFrozenOutputProduct
    assert type(inventory) is TimelineOutputRootInventory
    assert (
        inventory.value_map.domain,
        inventory.value_map.schema,
        inventory.value_map.profile,
    ) == (
        TimelineOutputRootDomain.VALUE_MAP,
        TIMELINE_VALUE_MAP_ROOT_SCHEMA,
        TIMELINE_VALUE_MAP_ROOT_PROFILE,
    )
    assert (
        inventory.occurrence_mapping.domain,
        inventory.occurrence_mapping.schema,
        inventory.occurrence_mapping.profile,
    ) == (
        TimelineOutputRootDomain.OCCURRENCE_MAPPING,
        TIMELINE_OCCURRENCE_MAPPING_ROOT_SCHEMA,
        TIMELINE_OCCURRENCE_MAPPING_ROOT_PROFILE,
    )
    assert (
        inventory.output_account.domain,
        inventory.output_account.schema,
        inventory.output_account.profile,
    ) == (
        TimelineOutputRootDomain.OUTPUT_ACCOUNT,
        TIMELINE_OUTPUT_ACCOUNT_ROOT_SCHEMA,
        TIMELINE_OUTPUT_ACCOUNT_ROOT_PROFILE,
    )
    _require_timeline_output_root_inventory(inventory)
    assert _timeline_value_map_root(
        inventory.value_map.canonical_preimage
    ) == inventory.value_map.baseline_root
    assert _timeline_occurrence_mapping_root(
        inventory.occurrence_mapping.canonical_preimage
    ) == inventory.occurrence_mapping.baseline_root
    assert _timeline_output_account_root(
        inventory.output_account.canonical_preimage
    ) == inventory.output_account.baseline_root
    account = _decoded(inventory.output_account.canonical_preimage)
    assert account["value_map_root"] == inventory.value_map.baseline_root
    assert (
        account["occurrence_mapping_root"]
        == inventory.occurrence_mapping.baseline_root
    )

    assert _roots(bundle) == (
        "sha256:eb303221782f60a290fa5b94e8e6d14c483e21d0f7c1cebc0f5107374d9a3c0e",
        "sha256:52668d0a0ccec3a170dc359f39310c9dec64c8f7aecf130b5ebe4ccb2eb34099",
        "sha256:a0b649cecd529363a8f0cc77a510d4a559ab87b05e8853e8b612be1669a95ec4",
    )


def test_output_account_v7_has_exact_v6_v5_v4_and_v3_rollback_witness() -> None:
    bundle, _ = _finish_one()
    account = _decoded(bundle.frozen_product.output_account.canonical_preimage)
    _rollback_output_account_v7_to_v6(account)
    assert _timeline_output_account_root(
        canonical_json_bytes(account),
        _schema="timeline.output_account_root.internal.v6",
        _profile=(
            "timeline.output_account.complete_declared_output_account.v6"
        ),
    ) == (
        "sha256:a406bdfecd5ff722e5fe72d7196e7f2d18ea43487aaf5f8e8bac74dc4e5fec92"
    )
    _rollback_output_account_v6_to_v5(account)
    assert _timeline_output_account_root(
        canonical_json_bytes(account),
        _schema="timeline.output_account_root.internal.v5",
        _profile=(
            "timeline.output_account.complete_declared_output_account.v5"
        ),
    ) == (
        "sha256:d1ec41416aaf1bd01b4a186cf615d72fb8241bac0ee77e13c615e32b4513afc3"
    )
    account["schema"] = "timeline.output_account_root.internal.v4"
    account["profile"] = (
        "timeline.output_account.complete_declared_output_account.v4"
    )
    assert _timeline_output_account_root(
        canonical_json_bytes(account),
        _schema="timeline.output_account_root.internal.v4",
        _profile=(
            "timeline.output_account.complete_declared_output_account.v4"
        ),
    ) == (
        "sha256:e739e70c3d5c037e147e3ea23dae6dbc7113ac9307da3339805260802425496b"
    )
    account["schema"] = "timeline.output_account_root.internal.v3"
    account["profile"] = (
        "timeline.output_account.complete_declared_output_account.v3"
    )
    account["produced_outputs"]["schema"] = (
        "timeline.frozen_produced_output_ledger.internal.v1"
    )
    for row in account["produced_outputs"]["rows"]:
        del row["final_version"]
    account["standalone_event_terminals"]["schema"] = (
        "timeline.frozen_standalone_event_terminal_population.internal.v3"
    )
    assert _timeline_output_account_root(
        canonical_json_bytes(account),
        _schema="timeline.output_account_root.internal.v3",
        _profile=(
            "timeline.output_account.complete_declared_output_account.v3"
        ),
    ) == (
        "sha256:b12293dbce00b962b77e1c2041bc34ec5d0678ba22179981219491a6d295f4b4"
    )


def test_output_account_v7_standalone_owner_has_exact_v6_v5_v4_v3_rollback_witness(
) -> None:
    bundle = _finish_with_accepted_standalone_event((0, 1))
    account = _decoded(bundle.frozen_product.output_account.canonical_preimage)
    assert bundle.frozen_product.root_inventory.output_account.baseline_root == (
        "sha256:db358590193094bb6ffc2bb879896a0bb1ab029b15bcc649ed29dee12f2fb60c"
    )
    _rollback_output_account_v7_to_v6(account)
    assert _timeline_output_account_root(
        canonical_json_bytes(account),
        _schema="timeline.output_account_root.internal.v6",
        _profile=(
            "timeline.output_account.complete_declared_output_account.v6"
        ),
    ) == (
        "sha256:3eed0b2b4588f3cc8617ac3e39ab203b55a4aa674b8511e14b769b6d3f5c0bb1"
    )
    _rollback_output_account_v6_to_v5(account)
    assert _timeline_output_account_root(
        canonical_json_bytes(account),
        _schema="timeline.output_account_root.internal.v5",
        _profile=(
            "timeline.output_account.complete_declared_output_account.v5"
        ),
    ) == (
        "sha256:212dd91894950fcceb1d43d4961a3f30932ac294bc49a3abcc65d5b2b189ae6d"
    )
    account["schema"] = "timeline.output_account_root.internal.v4"
    account["profile"] = (
        "timeline.output_account.complete_declared_output_account.v4"
    )
    assert _timeline_output_account_root(
        canonical_json_bytes(account),
        _schema="timeline.output_account_root.internal.v4",
        _profile=(
            "timeline.output_account.complete_declared_output_account.v4"
        ),
    ) == (
        "sha256:7128628e1fbd1edf84eb63ee6ea66c64294ded8661da78eba00ef7f4da3d768a"
    )
    account["schema"] = "timeline.output_account_root.internal.v3"
    account["profile"] = (
        "timeline.output_account.complete_declared_output_account.v3"
    )
    account["produced_outputs"]["schema"] = (
        "timeline.frozen_produced_output_ledger.internal.v1"
    )
    for row in account["produced_outputs"]["rows"]:
        del row["final_version"]
    account["standalone_event_terminals"]["schema"] = (
        "timeline.frozen_standalone_event_terminal_population.internal.v3"
    )
    for terminal in account["standalone_event_terminals"]["terminals"]:
        for write in terminal["planning_outcome"].get("writes", []):
            del write["event_subject"]
    assert _timeline_output_account_root(
        canonical_json_bytes(account),
        _schema="timeline.output_account_root.internal.v3",
        _profile=(
            "timeline.output_account.complete_declared_output_account.v3"
        ),
    ) == (
        "sha256:a9cc1a4d62546670edc92210313c8a0765fe79fc66b41bbe5ee3a5e175a73bb2"
    )


def test_output_account_v7_selected_identity_has_exact_rollback_chain() -> None:
    bundle = _finish_with_selected_standalone_event(effective="")
    account = _decoded(bundle.frozen_product.output_account.canonical_preimage)
    assert bundle.frozen_product.root_inventory.output_account.baseline_root == (
        "sha256:6d9929d209347e871e73585db02f6f76d3315a7514b8e1488aba0138fa1278f6"
    )
    _rollback_output_account_v7_to_v6(account)
    assert _timeline_output_account_root(
        canonical_json_bytes(account),
        _schema="timeline.output_account_root.internal.v6",
        _profile=(
            "timeline.output_account.complete_declared_output_account.v6"
        ),
    ) == (
        "sha256:1d7c4bb4a0088ebb213ec2145e6787e631a69bab16ceeb5be1734f8cff6ac5cc"
    )
    _rollback_output_account_v6_to_v5(account)
    assert _timeline_output_account_root(
        canonical_json_bytes(account),
        _schema="timeline.output_account_root.internal.v5",
        _profile=(
            "timeline.output_account.complete_declared_output_account.v5"
        ),
    ) == (
        "sha256:89358d1079582c251de155a1919c03ec8392cfd6f82e0ebd407b719fe058e3a9"
    )
    account["schema"] = "timeline.output_account_root.internal.v4"
    account["profile"] = (
        "timeline.output_account.complete_declared_output_account.v4"
    )
    assert _timeline_output_account_root(
        canonical_json_bytes(account),
        _schema="timeline.output_account_root.internal.v4",
        _profile=(
            "timeline.output_account.complete_declared_output_account.v4"
        ),
    ) == (
        "sha256:5b1d3defedbd750337799b100817245911488f1f9e63b6e115c20816d45952b4"
    )
    account["schema"] = "timeline.output_account_root.internal.v3"
    account["profile"] = (
        "timeline.output_account.complete_declared_output_account.v3"
    )
    account["produced_outputs"]["schema"] = (
        "timeline.frozen_produced_output_ledger.internal.v1"
    )
    for row in account["produced_outputs"]["rows"]:
        del row["final_version"]
    account["standalone_event_terminals"]["schema"] = (
        "timeline.frozen_standalone_event_terminal_population.internal.v3"
    )
    for terminal in account["standalone_event_terminals"]["terminals"]:
        for write in terminal["planning_outcome"].get("writes", []):
            del write["event_subject"]
    assert _timeline_output_account_root(
        canonical_json_bytes(account),
        _schema="timeline.output_account_root.internal.v3",
        _profile=(
            "timeline.output_account.complete_declared_output_account.v3"
        ),
    ) == (
        "sha256:2327bb9af691628b4173c8f2bd216940085e7fee2afbf3a7e801293feda24090"
    )


def test_output_account_v3_schema_advance_is_exact() -> None:
    bundle, _ = _finish_one()
    account = _decoded(
        bundle.frozen_product.output_account.canonical_preimage
    )
    _rollback_output_account_v7_to_v6(account)
    _rollback_output_account_v6_to_v5(account)
    account["schema"] = "timeline.output_account_root.internal.v2"
    account["profile"] = (
        "timeline.output_account.complete_declared_output_account.v2"
    )
    account["writer_coordinate_receipts"]["schema"] = (
        "timeline.frozen_writer_coordinate_receipt_population.internal.v1"
    )
    account["produced_outputs"]["schema"] = (
        "timeline.frozen_produced_output_ledger.internal.v1"
    )
    for row in account["produced_outputs"]["rows"]:
        del row["final_version"]
    account["standalone_event_terminals"]["schema"] = (
        "timeline.frozen_standalone_event_terminal_population.internal.v2"
    )
    account["residual_commitments"]["schema"] = (
        "timeline.frozen_output_residual_population.internal.v2"
    )
    assert _timeline_output_account_root(
        canonical_json_bytes(account),
        _schema="timeline.output_account_root.internal.v2",
        _profile=(
            "timeline.output_account.complete_declared_output_account.v2"
        ),
    ) == (
        "sha256:b92cacc5c6f612c829eacaa0ad5fbf46611b8b834714389a9da2c05bc39e482a"
    )


def test_enrichment_changed_field_relation_requires_canonical_order() -> None:
    before = _version()
    after = replace(
        before,
        expires="2099-12-31",
        variant_kind="temporary",
    )
    with pytest.raises(
        ValueError,
        match="canonical enrichment-field order",
    ):
        TimelineVersionEnrichmentJoin(
            temporal_event_producer_root=_ROOT_A,
            creator_producer_root=_ROOT_B,
            address=LegalAddress(path=(("section", "1"),)),
            before_version=before,
            after_version=after,
            before_version_root=_provision_version_root(before),
            after_version_root=_provision_version_root(after),
            changed_fields=("variant_kind", "expires"),
            enrichment_join_root=_ROOT_C,
        )


def test_frozen_product_is_detached_bijective_and_accounts_zero_terminals() -> None:
    landed = _operation_producer(_ROOT_A, coordinate=0)
    zero = _operation_producer(_ROOT_B, coordinate=1)
    version = _version()
    workspace = TimelineMapWorkspace(legacy_input_account_root=_ROOT_A)
    workspace.declare_producer_population(_population(landed, zero))
    workspace.land_operation_primary(
        address=LegalAddress(path=(("section", "1"),)),
        version=version,
        occurrence_coordinate=0,
        candidate_occurrence_root=_ROOT_A,
        operation_occurrence_root=_ROOT_A,
        execution_terminal_receipt_root=_ROOT_A,
    )
    bundle = workspace.finish()
    product = bundle.frozen_product

    visited: set[int] = set()

    def require_detached(value: object) -> None:
        if id(value) in visited:
            return
        visited.add(id(value))
        assert value is not workspace
        assert not isinstance(
            value,
            (TimelineMapWorkspace, LegalAddress, ProvisionVersion),
        )
        if is_dataclass(value) and not isinstance(value, type):
            for carrier_field in fields(value):
                require_detached(getattr(value, carrier_field.name))
        elif type(value) is tuple:
            for member in value:
                require_detached(member)

    require_detached(product)
    assert all(
        type(section) is bytes
        for section in (
            product.serving_value_map_projection,
            product.placement_relation_projection,
            product.output_account.declared_population,
            product.output_account.production_joins,
            product.output_account.produced_outputs,
            product.output_account.transformations,
            product.output_account.writer_coordinate_receipts,
            product.output_account.reconciliation_receipts,
            product.output_account.standalone_planning_inputs,
            product.output_account.standalone_event_terminals,
            product.output_account.residual_commitments,
            product.output_account.coverage,
            product.output_account.canonical_preimage,
        )
    )

    serving = _decoded(product.serving_value_map_projection)
    placement = _decoded(product.placement_relation_projection)
    declared = _decoded(product.output_account.declared_population)
    production_joins = _decoded(product.output_account.production_joins)
    outputs = _decoded(product.output_account.produced_outputs)
    coverage = _decoded(product.output_account.coverage)
    serving_count = sum(
        len(timeline["versions"])
        for timeline in serving["timelines"]
    )
    placements = placement["placements"]
    final_terminal_ids = {
        row["output_occurrence_id"]
        for row in outputs["output_occurrence_terminals"]
        if row["terminal_disposition"]["kind"] == "final_map_member"
    }
    assert serving_count == len(placements) == 1
    serving_row = serving["timelines"][0]
    placement_row = placements[0]
    assert serving_row["address"] == placement_row["address"]
    assert timeline_identity_hash(serving_row["versions"][0]) == (
        placement_row["final_version_commitment"]
    )
    assert final_terminal_ids == {
        row["output_occurrence_id"] for row in placements
    }
    assert set(declared["partitions"]) == {
        "base",
        "operation",
        "temporal_event",
        "migration",
        "committed_contribution",
    }
    assert sorted(
        join["output_count"] for join in production_joins["joins"]
    ) == [0, 1]
    assert {
        join["producer_root"] for join in production_joins["joins"]
    } == {landed.producer_root, zero.producer_root}
    assert coverage["declared_writable_producer_count"] == 2
    assert coverage["producer_terminal_count"] == 2
    assert coverage["zero_output_producer_terminal_count"] == 1
    assert coverage["nonzero_output_producer_terminal_count"] == 1


def test_post_finish_carrier_mutation_is_isolated_and_inventory_drift_rejects(
) -> None:
    bundle, version = _finish_one()
    product = bundle.frozen_product
    (served_timeline,) = bundle.timelines.values()
    (served_version,) = served_timeline.versions
    assert served_version is not version
    frozen_snapshot = (
        product.serving_value_map_projection,
        product.placement_relation_projection,
        product.output_account.canonical_preimage,
        _roots(bundle),
    )

    object.__setattr__(version, "effective", "2099-01-01")
    object.__setattr__(version, "enacted", "2098-01-01")
    object.__setattr__(
        bundle.produced_version_population.rows[0],
        "row_root",
        _ROOT_C,
    )
    assert (served_version.effective, served_version.enacted) == (
        "1990-01-01",
        "1990-01-01",
    )
    assert (
        product.serving_value_map_projection,
        product.placement_relation_projection,
        product.output_account.canonical_preimage,
        _roots(bundle),
    ) == frozen_snapshot
    assert canonical_json_bytes(
        _timeline_serving_value_map_primitive(bundle.timelines)
    ) == product.serving_value_map_projection
    _require_timeline_frozen_output_product(product)
    _require_timeline_output_root_inventory(product.root_inventory)

    object.__setattr__(
        product.root_inventory.value_map,
        "baseline_root",
        _ROOT_C,
    )
    with pytest.raises(ValueError, match="baseline does not recompute"):
        _require_timeline_output_root_inventory(product.root_inventory)


def test_frozen_serving_graph_detaches_nested_carriers_and_revalidates_drift(
) -> None:
    address = LegalAddress(path=(("section", "1"),))
    source = OperationSource(
        statute_id="fixture/deep-source",
        title="Deep source",
        enacted="1989-01-01",
        effective="1990-01-01",
        expiry_chain=(
            ExpiryOverride(
                source_statute_id="fixture/extension",
                new_expires="2030-01-01",
                section_labels=frozenset({"1"}),
            ),
        ),
        source_anchor=SourceAnchor(
            source_artifact_id="artifact:deep-source",
            byte_offset=4,
            byte_len=8,
            quote_hash=_ROOT_A,
        ),
    )
    operation_payload = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        attrs={"nested": {"values": ["payload"]}},
        children=(
            IRNode(kind=IRNodeKind.CONTENT, text="sealed payload child"),
        ),
    )
    operation = LegalOperation(
        op_id="fixture:deep-operation",
        sequence=7,
        action=StructuralAction.REPLACE,
        target=address,
        payload=operation_payload,
        source=source,
        applicability=(
            ScopePredicate(
                dimension="territory",
                includes=frozenset({"FI"}),
            ),
        ),
    )
    origin = ProvisionWriteOrigin._from_compilation(
        operation,
        address,
        resolved_effective="1990-01-01",
        compile_context_root=_ROOT_A,
        accepted_operation_root=_ROOT_B,
    )
    content = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        attrs={"nested": {"values": ["served"]}},
        children=(IRNode(kind=IRNodeKind.CONTENT, text="original child"),),
    )
    version = ProvisionVersion(
        effective="1990-01-01",
        enacted="1989-01-01",
        content=content,
        source=source,
        operation_sequence=7,
        applicability=operation.applicability,
        content_hash=irnode_content_hash(content),
        replay_origin=origin,
    )
    first = _operation_producer(_ROOT_A, coordinate=0)
    second = _operation_producer(_ROOT_B, coordinate=1)
    workspace = TimelineMapWorkspace(legacy_input_account_root=_ROOT_A)
    workspace.declare_producer_population(_population(first, second))
    for producer in (first, second):
        workspace.land_operation_primary(
            address=address,
            version=version,
            occurrence_coordinate=(
                producer.input_occurrence_ref.occurrence_coordinate
            ),
            candidate_occurrence_root=producer.candidate_occurrence_root,
            operation_occurrence_root=producer.operation_occurrence_root,
            execution_terminal_receipt_root=(
                producer.execution_terminal_receipt_root
            ),
        )
    bundle = workspace.finish()
    product = bundle.frozen_product
    served_timeline = bundle.timelines[next(iter(bundle.timelines))]
    served_first, served_second = served_timeline.versions
    assert served_first is served_second
    assert served_first is not version
    assert served_first.content is not version.content
    assert served_first.content is not None
    assert version.content is not None
    assert served_first.content.children[0] is not version.content.children[0]
    assert served_first.content.attrs is not version.content.attrs
    assert served_first.content.attrs["nested"] is not version.content.attrs[
        "nested"
    ]
    assert served_first.source is not source
    assert served_first.source is not None
    assert served_first.source.expiry_chain[0] is not source.expiry_chain[0]
    assert served_first.source.source_anchor is not source.source_anchor
    assert served_first.applicability[0] is not version.applicability[0]
    assert served_first.replay_origin is not origin
    assert served_first.replay_origin is not None
    assert served_first.replay_origin.original_target is not origin.original_target
    source_seal = origin._seal
    served_seal = served_first.replay_origin._seal
    assert source_seal is not None
    assert served_seal is not None
    assert served_seal is not source_seal
    assert served_seal.operation is not source_seal.operation
    assert served_seal.operation.payload is not source_seal.operation.payload
    assert served_seal.operation.source is not source_seal.operation.source
    assert (
        served_seal.operation.applicability[0]
        is not source_seal.operation.applicability[0]
    )

    frozen_snapshot = (
        product.serving_value_map_projection,
        product.placement_relation_projection,
        product.output_account.declared_population,
        product.output_account.production_joins,
        product.output_account.produced_outputs,
        product.output_account.transformations,
        product.output_account.writer_coordinate_receipts,
        product.output_account.reconciliation_receipts,
        product.output_account.standalone_planning_inputs,
        product.output_account.standalone_event_terminals,
        product.output_account.residual_commitments,
        product.output_account.coverage,
        product.output_account.canonical_preimage,
        _roots(bundle),
    )
    object.__setattr__(version.content.children[0], "text", "source drift")
    assert served_first.content.children[0].text == "original child"
    assert canonical_json_bytes(
        _timeline_serving_value_map_primitive(bundle.timelines)
    ) == product.serving_value_map_projection
    bundle.require_frozen_consistency()
    assert (
        product.serving_value_map_projection,
        product.placement_relation_projection,
        product.output_account.declared_population,
        product.output_account.production_joins,
        product.output_account.produced_outputs,
        product.output_account.transformations,
        product.output_account.writer_coordinate_receipts,
        product.output_account.reconciliation_receipts,
        product.output_account.standalone_planning_inputs,
        product.output_account.standalone_event_terminals,
        product.output_account.residual_commitments,
        product.output_account.coverage,
        product.output_account.canonical_preimage,
        _roots(bundle),
    ) == frozen_snapshot

    object.__setattr__(served_first.content.children[0], "text", "served drift")
    assert (
        product.serving_value_map_projection,
        product.placement_relation_projection,
        product.output_account.declared_population,
        product.output_account.production_joins,
        product.output_account.produced_outputs,
        product.output_account.transformations,
        product.output_account.writer_coordinate_receipts,
        product.output_account.reconciliation_receipts,
        product.output_account.standalone_planning_inputs,
        product.output_account.standalone_event_terminals,
        product.output_account.residual_commitments,
        product.output_account.coverage,
        product.output_account.canonical_preimage,
        _roots(bundle),
    ) == frozen_snapshot
    with pytest.raises(
        ValueError,
        match="serving map must equal the frozen serving primitive",
    ):
        bundle.require_frozen_consistency()


def test_root_domain_perturbation_matrix() -> None:
    baseline, _ = _finish_one()
    exact_value, _ = _finish_one(text="changed value")
    producer, _ = _finish_one(producer_root=_ROOT_B)
    role, _ = _finish_one(role="payload")
    address, _ = _finish_one(address_label="2")

    baseline_roots = _roots(baseline)
    assert tuple(
        left != right
        for left, right in zip(
            baseline_roots,
            _roots(exact_value),
            strict=True,
        )
    ) == (True, True, True)
    assert tuple(
        left != right
        for left, right in zip(
            baseline_roots,
            _roots(producer),
            strict=True,
        )
    ) == (False, True, True)
    assert tuple(
        left != right
        for left, right in zip(
            baseline_roots,
            _roots(role),
            strict=True,
        )
    ) == (False, True, True)
    assert tuple(
        left != right
        for left, right in zip(
            baseline_roots,
            _roots(address),
            strict=True,
        )
    ) == (True, True, True)

    occurrence_preimage = _decoded(
        baseline.frozen_product.root_inventory.occurrence_mapping.canonical_preimage
    )
    occurrence_preimage["placements"][0]["output_occurrence_id"] = _ROOT_C
    subject_occurrence_root = _timeline_occurrence_mapping_root(
        canonical_json_bytes(occurrence_preimage)
    )
    subject_account = _decoded(
        baseline.frozen_product.output_account.canonical_preimage
    )
    subject_account["produced_outputs"]["rows"][0]["output_subject"][
        "identity_root"
    ] = _ROOT_C
    subject_account["produced_outputs"]["rows"][0][
        "output_occurrence_id"
    ] = _ROOT_C
    subject_account["produced_outputs"]["output_occurrence_terminals"][0][
        "output_occurrence_id"
    ] = _ROOT_C
    subject_account["occurrence_mapping_root"] = subject_occurrence_root
    subject_account_root = _timeline_output_account_root(
        canonical_json_bytes(subject_account)
    )
    assert baseline_roots[0] == _roots(baseline)[0]
    assert subject_occurrence_root != baseline_roots[1]
    assert subject_account_root != baseline_roots[2]

    first = _operation_producer(_ROOT_A, coordinate=0)
    second = _operation_producer(_ROOT_B, coordinate=1)
    chronology_workspace = TimelineMapWorkspace(
        legacy_input_account_root=_ROOT_A
    )
    chronology_workspace.declare_producer_population(_population(first, second))
    chronology_address = LegalAddress(path=(("section", "1"),))
    for producer_row, value in (
        (first, _version("first", effective="2000-01-01")),
        (second, _version("second", effective="1990-01-01")),
    ):
        chronology_workspace.land_operation_primary(
            address=chronology_address,
            version=value,
            occurrence_coordinate=(
                producer_row.input_occurrence_ref.occurrence_coordinate
            ),
            candidate_occurrence_root=producer_row.candidate_occurrence_root,
            operation_occurrence_root=producer_row.operation_occurrence_root,
            execution_terminal_receipt_root=(
                producer_row.execution_terminal_receipt_root
            ),
        )
    chronology_workspace.reseal_all_chronological_orders()
    chronology = chronology_workspace.finish()
    chronology_inventory = chronology.frozen_product.root_inventory
    transformations = _decoded(
        chronology.frozen_product.output_account.transformations
    )
    writer_receipts = _decoded(
        chronology.frozen_product.output_account.writer_coordinate_receipts
    )
    assert [
        row["variant"] for row in transformations["transformations"]
    ] == ["chronological_resealing"]
    assert len(writer_receipts["receipts"]) == 1
    assert len(writer_receipts["receipts"][0]["coordinate_receipts"]) == 2
    value_preimage = _decoded(chronology_inventory.value_map.canonical_preimage)
    value_preimage["timelines"][0]["final_version_commitments"].reverse()
    changed_value_root = _timeline_value_map_root(
        canonical_json_bytes(value_preimage)
    )
    placement_preimage = _decoded(
        chronology_inventory.occurrence_mapping.canonical_preimage
    )
    placement_rows = placement_preimage["placements"]
    placement_rows[0]["output_occurrence_id"], placement_rows[1][
        "output_occurrence_id"
    ] = (
        placement_rows[1]["output_occurrence_id"],
        placement_rows[0]["output_occurrence_id"],
    )
    placement_rows[0]["final_version_commitment"], placement_rows[1][
        "final_version_commitment"
    ] = (
        placement_rows[1]["final_version_commitment"],
        placement_rows[0]["final_version_commitment"],
    )
    changed_occurrence_root = _timeline_occurrence_mapping_root(
        canonical_json_bytes(placement_preimage)
    )
    changed_account = _decoded(
        chronology_inventory.output_account.canonical_preimage
    )
    changed_account["value_map_root"] = changed_value_root
    changed_account["occurrence_mapping_root"] = changed_occurrence_root
    changed_account_root = _timeline_output_account_root(
        canonical_json_bytes(changed_account)
    )
    assert {
        row["output_occurrence_id"]
        for row in placement_preimage["placements"]
    } == {
        row["output_occurrence_id"]
        for row in _decoded(
            chronology_inventory.occurrence_mapping.canonical_preimage
        )["placements"]
    }
    assert tuple(
        changed != original
        for changed, original in zip(
            (
                changed_value_root,
                changed_occurrence_root,
                changed_account_root,
            ),
            _roots(chronology),
            strict=True,
        )
    ) == (True, True, True)


def test_diagnostic_wording_and_workspace_handle_are_root_inert() -> None:
    first, _ = _finish_one()
    allocation_noise = tuple(object() for _index in range(257))
    allocation_shifted, _ = _finish_one()
    assert allocation_noise
    assert _roots(first) == _roots(allocation_shifted)

    producer = _operation_producer(_ROOT_A)
    version = _version()
    shifted_workspace = TimelineMapWorkspace(legacy_input_account_root=_ROOT_A)
    shifted_workspace.declare_producer_population(_population(producer))
    shifted_workspace._state.next_handle = 41
    shifted_workspace.land_operation_primary(
        address=LegalAddress(path=(("section", "1"),)),
        version=version,
        occurrence_coordinate=0,
        candidate_occurrence_root=_ROOT_A,
        operation_occurrence_root=_ROOT_A,
        execution_terminal_receipt_root=_ROOT_A,
    )
    shifted = shifted_workspace.finish()
    assert _roots(first) == _roots(shifted)

    terse = TimelineIssue(
        kind="temporal_event_not_matched",
        message="terse",
        address=None,
        source_statute="fixture",
        semantic_detail=TimelineIssueEventSemanticDetail(
            event_id="event:wording-inert",
            fact=TimelineIssueEventFact.NO_MATCHING_ADDRESS,
        ),
    )
    verbose = TimelineIssue(
        kind="temporal_event_not_matched",
        message="different presentation wording",
        address=None,
        source_statute="fixture",
        semantic_detail=TimelineIssueEventSemanticDetail(
            event_id="event:wording-inert",
            fact=TimelineIssueEventFact.NO_MATCHING_ADDRESS,
        ),
    )
    assert _timeline_diagnostic_primitive(terse) == (
        _timeline_diagnostic_primitive(verbose)
    )
    terse_account = _decoded(first.frozen_product.output_account.canonical_preimage)
    verbose_account = _decoded(first.frozen_product.output_account.canonical_preimage)
    terse_account["residual_commitments"]["findings"] = [
        _timeline_diagnostic_primitive(terse)
    ]
    verbose_account["residual_commitments"]["findings"] = [
        _timeline_diagnostic_primitive(verbose)
    ]
    terse_domains = (
        _roots(first)[0],
        _roots(first)[1],
        _timeline_output_account_root(canonical_json_bytes(terse_account)),
    )
    verbose_domains = (
        _roots(first)[0],
        _roots(first)[1],
        _timeline_output_account_root(canonical_json_bytes(verbose_account)),
    )
    assert terse_domains == verbose_domains


def test_typed_residual_details_commit_counts_subjects_and_comparisons() -> None:
    baseline, _ = _finish_one()

    def account_root(issue: TimelineIssue) -> str:
        account = _decoded(
            baseline.frozen_product.output_account.canonical_preimage
        )
        account["residual_commitments"]["findings"] = [
            _timeline_diagnostic_primitive(issue)
        ]
        return _timeline_output_account_root(canonical_json_bytes(account))

    def candidate_state(
        content_commitment: str,
        operation_sequence: int,
    ):
        return build_timeline_issue_candidate_state_commitment(
            VersionSelectionCandidateState(
                source=OperationSource(statute_id="fixture/source"),
                operation_sequence=operation_sequence,
                content_hash=content_commitment,
                expires="",
                applicability=(),
            ),
            effective="2000-01-01",
            enacted="1999-01-01",
            variant_kind="permanent",
        )

    candidate_two = TimelineIssue(
        kind="equal_rank_same_source_selection_conflict",
        message="two candidates",
        source_statute="fixture/source",
        semantic_detail=TimelineIssueCandidateSelectionSemanticDetail(
            event_id="event:candidate-population",
            conflict_kind=(
                TimelineIssueSelectionConflictKind.SAME_SOURCE_EQUAL_RANK
            ),
            candidate_count=2,
            source_statutes=("fixture/source",),
            operation_sequences=(1, 2),
            effective="2000-01-01",
            enacted="1999-01-01",
            variant_kind="permanent",
            candidate_states=tuple(
                sorted(
                    (
                        candidate_state("first", 1),
                        candidate_state("second", 2),
                    ),
                    key=lambda state: state.state_commitment,
                )
            ),
        ),
    )
    candidate_three = replace(
        candidate_two,
        message="three candidates described differently",
        semantic_detail=TimelineIssueCandidateSelectionSemanticDetail(
            event_id="event:candidate-population",
            conflict_kind=(
                TimelineIssueSelectionConflictKind.SAME_SOURCE_EQUAL_RANK
            ),
            candidate_count=3,
            source_statutes=("fixture/source",),
            operation_sequences=(1, 2, 3),
            effective="2000-01-01",
            enacted="1999-01-01",
            variant_kind="permanent",
            candidate_states=tuple(
                sorted(
                    (
                        candidate_state("first", 1),
                        candidate_state("second", 2),
                        candidate_state("third", 3),
                    ),
                    key=lambda state: state.state_commitment,
                )
            ),
        ),
    )
    assert account_root(candidate_two) != account_root(candidate_three)

    subject_a = TimelineIssue(
        kind="temporal_event_not_matched",
        message="subject a",
        semantic_detail=TimelineIssueEventSemanticDetail(
            event_id="event:subject-a",
            fact=TimelineIssueEventFact.NO_ACTIVE_CONTENT,
        ),
    )
    subject_b = replace(
        subject_a,
        message="subject b",
        semantic_detail=TimelineIssueEventSemanticDetail(
            event_id="event:subject-b",
            fact=TimelineIssueEventFact.NO_ACTIVE_CONTENT,
        ),
    )
    assert account_root(subject_a) != account_root(subject_b)

    comparison_a = TimelineIssue(
        kind="temporal_event_not_matched",
        message="comparison a",
        semantic_detail=TimelineIssueExpectedObservedSemanticDetail(
            event_id="event:comparison",
            fact=TimelineIssueExpectedObservedFact.EVENT_OCCURRENCE,
            expected=_ROOT_A,
            observed=_ROOT_B,
        ),
    )
    comparison_b = replace(
        comparison_a,
        message="comparison b",
        semantic_detail=TimelineIssueExpectedObservedSemanticDetail(
            event_id="event:comparison",
            fact=TimelineIssueExpectedObservedFact.SNAPSHOT_COMMITMENT,
            expected=_ROOT_A,
            observed=_ROOT_C,
        ),
    )
    assert account_root(comparison_a) != account_root(comparison_b)

    with pytest.raises(
        ValueError,
        match="committed timeline diagnostics require typed semantic detail",
    ):
        _timeline_diagnostic_primitive(
            TimelineIssue(
                kind="temporal_event_not_matched",
                message="missing semantic detail",
            )
        )


def test_candidate_state_pairing_changes_account_root_but_wording_does_not(
) -> None:
    baseline, _ = _finish_one()
    address = LegalAddress(path=(("section", "1"),))
    source = OperationSource(statute_id="fixture/candidate-source")
    event = TemporalEvent(
        event_id="event:candidate-pairing",
        kind="expire",
        effective="2000-01-01",
        expires="2000-01-01",
        scope=TemporalScope(target_statute="fixture/statute"),
        source=source,
    )

    def issue_for(
        pairs: tuple[tuple[str, int], ...],
    ) -> tuple[TimelineIssue, VersionSelectionConflict]:
        states = tuple(
            VersionSelectionCandidateState(
                source=source,
                operation_sequence=operation_sequence,
                content_hash=irnode_content_hash(
                    IRNode(kind=IRNodeKind.SECTION, text=content)
                ),
                expires="",
                applicability=(),
            )
            for content, operation_sequence in pairs
        )
        conflict = VersionSelectionConflict(
            address=address,
            conflict_kind="same_source_equal_rank",
            effective="2000-01-01",
            enacted="1999-01-01",
            variant_kind="permanent",
            candidate_states=states,
        )
        selection = VersionSelectionResult(
            selection_status="ambiguous_equal_rank",
            precedence_conflicts=(conflict,),
        )
        (issue,) = _standalone_selection_conflict_diagnostics(
            selection,
            event=event,
            address=address,
        )
        return issue, conflict

    issue_a, conflict_a = issue_for((("alpha", 1), ("beta", 2)))
    issue_b, conflict_b = issue_for((("alpha", 2), ("beta", 1)))
    assert conflict_a.source_statutes == conflict_b.source_statutes
    assert conflict_a.operation_sequences == conflict_b.operation_sequences
    assert conflict_a.content_hashes == conflict_b.content_hashes
    assert conflict_a.candidate_states != conflict_b.candidate_states
    assert _timeline_diagnostic_primitive(issue_a) != (
        _timeline_diagnostic_primitive(issue_b)
    )

    def account_root(issue: TimelineIssue) -> str:
        account = _decoded(
            baseline.frozen_product.output_account.canonical_preimage
        )
        account["residual_commitments"]["findings"] = [
            _timeline_diagnostic_primitive(issue)
        ]
        return _timeline_output_account_root(canonical_json_bytes(account))

    assert account_root(issue_a) != account_root(issue_b)
    assert account_root(issue_a) == account_root(
        replace(issue_a, message="synonym-only presentation wording")
    )


def test_frozen_roots_are_hash_seed_stable() -> None:
    program = textwrap.dedent(
        """
        import json
        from lawvm.core.ir import IRNode, LegalAddress, ProvisionVersion
        from lawvm.core.ir_helpers import irnode_content_hash
        from lawvm.core.semantic_types import IRNodeKind
        from lawvm.core.timeline_occurrence import (
            OperationVersionProducer,
            TimelineDeclaredProducerPopulation,
            TimelineInputOccurrenceRef,
            TimelineInputPopulationKind,
            TimelineMapWorkspace,
        )

        root_a = "sha256:" + ("ab" * 32)
        root_b = "sha256:" + ("cd" * 32)
        roots = {root_a, root_b}
        producers = {}
        for root in roots:
            coordinate = 0 if root == root_a else 1
            producers[root] = OperationVersionProducer(
                input_occurrence_ref=TimelineInputOccurrenceRef(
                    input_account_root=root_a,
                    population_kind=TimelineInputPopulationKind.OPERATION_ROW,
                    occurrence_coordinate=coordinate,
                ),
                operation_occurrence_root=root,
                execution_terminal_receipt_root=root,
                candidate_occurrence_root=root,
            )
        population = TimelineDeclaredProducerPopulation(
            base=(),
            operation=tuple(producers[root] for root in roots),
            temporal_event=(),
            migration=(),
            committed_contribution=(),
        )
        content = IRNode(kind=IRNodeKind.SECTION, label="1", text="seed")
        version = ProvisionVersion(
            effective="1990-01-01",
            enacted="1990-01-01",
            content=content,
            content_hash=irnode_content_hash(content),
        )
        workspace = TimelineMapWorkspace(legacy_input_account_root=root_a)
        workspace.declare_producer_population(population)
        for root in roots:
            coordinate = 0 if root == root_a else 1
            workspace.land_operation_primary(
                address=LegalAddress(
                    path=(("section", "1" if root == root_a else "2"),)
                ),
                version=version,
                occurrence_coordinate=coordinate,
                candidate_occurrence_root=root,
                operation_occurrence_root=root,
                execution_terminal_receipt_root=root,
            )
        inventory = workspace.finish().frozen_product.root_inventory
        print(json.dumps([
            inventory.value_map.baseline_root,
            inventory.occurrence_mapping.baseline_root,
            inventory.output_account.baseline_root,
        ]))
        """
    )

    def run(seed: str) -> str:
        environment = dict(os.environ)
        environment["PYTHONHASHSEED"] = seed
        completed = subprocess.run(
            [sys.executable, "-c", program],
            check=True,
            capture_output=True,
            text=True,
            env=environment,
        )
        return completed.stdout.strip()

    assert run("1") == run("999")


def test_standalone_terminal_roots_are_address_order_and_hash_seed_stable(
) -> None:
    forward = _finish_with_accepted_standalone_event((0, 1))
    reverse = _finish_with_accepted_standalone_event((1, 0))
    assert _roots(forward) == _roots(reverse)
    assert forward.timelines == reverse.timelines
    assert (
        forward.standalone_event_applications
        == reverse.standalone_event_applications
    )
    assert (
        forward.frozen_product.serving_value_map_projection
        == reverse.frozen_product.serving_value_map_projection
    )
    assert (
        forward.frozen_product.output_account.standalone_event_terminals
        == reverse.frozen_product.output_account.standalone_event_terminals
    )
    assert tuple(
        application.planning_outcome.request.subject.event.event_id
        for application in forward.standalone_event_applications
    ) == ("event:accepted-order-witness",)
    assert tuple(
        application.planning_outcome.request.subject.event.event_id
        for application in reverse.standalone_event_applications
    ) == ("event:accepted-order-witness",)

    test_path = str(__file__)
    program = textwrap.dedent(
        f"""
        import json
        import runpy
        import sys

        namespace = runpy.run_path({test_path!r})
        finish = namespace["_finish_with_accepted_standalone_event"]
        order = (0, 1) if sys.argv[1] == "forward" else (1, 0)
        bundle = finish(order)
        inventory = bundle.frozen_product.root_inventory
        print(json.dumps({{
            "roots": [
                inventory.value_map.baseline_root,
                inventory.occurrence_mapping.baseline_root,
                inventory.output_account.baseline_root,
            ],
            "serving": json.loads(
                bundle.frozen_product.serving_value_map_projection
            ),
            "event_ids": [
                application.planning_outcome.request.subject.event.event_id
                for application in bundle.standalone_event_applications
            ],
        }}, sort_keys=True))
        """
    )

    def run(seed: str, order: str) -> str:
        environment = dict(os.environ)
        environment["PYTHONHASHSEED"] = seed
        completed = subprocess.run(
            [sys.executable, "-c", program, order],
            check=True,
            capture_output=True,
            text=True,
            env=environment,
        )
        return completed.stdout.strip()

    matrix = {
        run(seed, order)
        for seed in ("1", "77", "999")
        for order in ("forward", "reverse")
    }
    assert len(matrix) == 1


def test_coordinate_receipt_population_is_canonical_but_writes_remain_ordered(
) -> None:
    from lawvm.core.timeline_occurrence import StandaloneEventWriteBatch

    bundle = _finish_with_accepted_standalone_event((0, 1))
    (application,) = bundle.standalone_event_applications
    frozen_account = _decoded(
        bundle.frozen_product.output_account.canonical_preimage
    )
    standalone_planning_input_roots = {
        row["event_producer_root"]: row["planning_input_root"]
        for row in frozen_account["standalone_planning_inputs"][
            "planning_inputs"
        ]
    }
    outcome = application.planning_outcome
    assert type(outcome) is StandaloneEventWriteBatch
    target_receipt = next(
        receipt
        for receipt in application.transformation_receipts
        if len(receipt.coordinate_receipts) == 2
    )
    assert any(
        receipt is target_receipt
        for receipt in bundle.transformation_receipts
    )
    reversed_receipt = replace(
        target_receipt,
        coordinate_receipts=tuple(reversed(target_receipt.coordinate_receipts)),
    )
    assert _timeline_writer_receipt_primitive(
        reversed_receipt,
        standalone_planning_input_roots=standalone_planning_input_roots,
    ) == (
        _timeline_writer_receipt_primitive(
            target_receipt,
            standalone_planning_input_roots=standalone_planning_input_roots,
        )
    )

    reversed_application = replace(
        application,
        transformation_receipts=tuple(
            reversed_receipt if receipt is target_receipt else receipt
            for receipt in application.transformation_receipts
        ),
    )
    assert _timeline_standalone_application_primitive(
        reversed_application,
        standalone_planning_input_roots=standalone_planning_input_roots,
    ) == _timeline_standalone_application_primitive(
        application,
        standalone_planning_input_roots=standalone_planning_input_roots,
    )

    reversed_bundle_receipts = tuple(
        reversed_receipt if receipt is target_receipt else receipt
        for receipt in bundle.transformation_receipts
    )
    account = frozen_account
    reversed_account = _decoded(
        bundle.frozen_product.output_account.canonical_preimage
    )
    reversed_account["writer_coordinate_receipts"]["receipts"] = sorted(
        (
            _timeline_writer_receipt_primitive(
                receipt,
                standalone_planning_input_roots=(
                    standalone_planning_input_roots
                ),
            )
            for receipt in reversed_bundle_receipts
        ),
        key=canonical_json_bytes,
    )
    reversed_account["standalone_event_terminals"]["terminals"] = [
        _timeline_standalone_application_primitive(
            reversed_application,
            standalone_planning_input_roots=standalone_planning_input_roots,
        )
    ]
    assert _timeline_output_account_root(canonical_json_bytes(account)) == (
        _timeline_output_account_root(canonical_json_bytes(reversed_account))
    )

    reordered_outcome = replace(
        outcome,
        writes=tuple(reversed(outcome.writes)),
    )
    reordered_application = replace(
        application,
        planning_outcome=reordered_outcome,
        transformation_receipts=tuple(
            reversed(application.transformation_receipts)
        ),
    )
    assert _timeline_standalone_application_primitive(
        reordered_application,
        standalone_planning_input_roots=standalone_planning_input_roots,
    ) != _timeline_standalone_application_primitive(
        application,
        standalone_planning_input_roots=standalone_planning_input_roots,
    )


def test_inventory_entry_rejects_noncanonical_preimage_under_old_root() -> None:
    bundle, _ = _finish_one()
    entry = bundle.frozen_product.root_inventory.value_map
    malformed = TimelineOutputRootInventoryEntry(
        domain=entry.domain,
        schema=entry.schema,
        profile=entry.profile,
        canonical_preimage=entry.canonical_preimage + b" ",
        baseline_root=entry.baseline_root,
    )
    with pytest.raises(ValueError, match="canonical JSON bytes"):
        TimelineOutputRootInventory(
            value_map=malformed,
            occurrence_mapping=(
                bundle.frozen_product.root_inventory.occurrence_mapping
            ),
            output_account=bundle.frozen_product.root_inventory.output_account,
        )


def test_product_joins_own_serving_primitive_at_construction_and_revalidation(
) -> None:
    bundle, _ = _finish_one()
    product = bundle.frozen_product
    serving = _decoded(product.serving_value_map_projection)

    empty_serving = canonical_json_bytes(
        {
            "schema": serving["schema"],
            "timelines": [],
        }
    )
    with pytest.raises(
        ValueError,
        match="serving values do not join the value-map commitment preimage",
    ):
        TimelineFrozenOutputProduct(
            serving_value_map_projection=empty_serving,
            placement_relation_projection=(
                product.placement_relation_projection
            ),
            output_account=product.output_account,
            root_inventory=product.root_inventory,
        )

    changed_serving = _decoded(product.serving_value_map_projection)
    changed_serving["timelines"][0]["versions"][0]["effective"] = (
        "1991-01-01"
    )
    changed_serving_bytes = canonical_json_bytes(changed_serving)
    with pytest.raises(
        ValueError,
        match="serving values do not join the value-map commitment preimage",
    ):
        TimelineFrozenOutputProduct(
            serving_value_map_projection=changed_serving_bytes,
            placement_relation_projection=(
                product.placement_relation_projection
            ),
            output_account=product.output_account,
            root_inventory=product.root_inventory,
        )

    postconstruction_bundle, _ = _finish_one()
    postconstruction_product = postconstruction_bundle.frozen_product
    object.__setattr__(
        postconstruction_product,
        "serving_value_map_projection",
        changed_serving_bytes,
    )
    with pytest.raises(
        ValueError,
        match="serving values do not join the value-map commitment preimage",
    ):
        _require_timeline_frozen_output_product(postconstruction_product)


def test_frozen_account_section_mismatch_is_rejected() -> None:
    bundle, _ = _finish_one()
    product = bundle.frozen_product
    mismatched_account = replace(
        product.output_account,
        coverage=canonical_json_bytes({"schema": "different.internal.v1"}),
    )
    assert type(mismatched_account) is TimelineFrozenOutputAccount
    with pytest.raises(
        ValueError,
        match="frozen account section does not match its root preimage",
    ):
        TimelineFrozenOutputProduct(
            serving_value_map_projection=product.serving_value_map_projection,
            placement_relation_projection=product.placement_relation_projection,
            output_account=mismatched_account,
            root_inventory=product.root_inventory,
        )
