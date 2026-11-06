import hashlib
import json
from dataclasses import replace
from types import FunctionType
from typing import Any

import pytest

from lawvm.core.ir import (
    IRNode,
    IRStatute,
    LegalAddress,
    LegalOperation,
    ProvisionVersion,
    ProvisionWriteOrigin,
    ScopePredicate,
)
from lawvm.core.ir_helpers import irnode_content_hash
from lawvm.core.insert_order import InsertOrder
from lawvm.core.operation_calculus import project_operation_identity
from lawvm.core.parse_witness import ParseWitness
from lawvm.core.provenance import OperationSource, SourceAnchor
from lawvm.core.range_migration import RangeMigrationSpec, RangeMigrationStep
from lawvm.core.semantic_types import FacetKind, IRNodeKind, StructuralAction
from lawvm.core.timeline import (
    TimelineOutputVerificationRefusal,
    compile_timelines_ex,
)
from lawvm.core.timeline_identity import timeline_identity_hash
from lawvm.core.timeline_occurrence import (
    OperationVersionProducer,
    TimelineDeclaredProducerPopulation,
    TimelineFrozenOutputAccount,
    TimelineFrozenOutputProduct,
    TimelineInputOccurrenceRef,
    TimelineInputPopulationKind,
    TimelineMapWorkspace,
    TimelineOutputRootInventory,
    TimelineOutputRootInventoryEntry,
    TimelineProducerIdentityCollisionError,
)
from lawvm.core.timeline_output_verification import (
    TIMELINE_FROZEN_OUTPUT_VERIFIER_BOUNDARY,
    TIMELINE_FROZEN_OUTPUT_VERIFIER_ID,
    TimelineOutputVerificationAgreement,
    TimelineOutputVerificationDisagreement,
    TimelineOutputVerificationDisagreementCode,
    verify_timeline_frozen_output,
)
from lawvm.substrate.canonical_json import CanonicalJsonError
from lawvm.finland.apply_loop_state import (
    FinlandTimelineHistoryEffectFact,
    FinlandTimelineHistoryCoalescenceSubject,
    FinlandTimelineHistoryRecognizerCoalescenceAccount,
    _timeline_history_emission,
    coalesce_final_timeline_history_candidates,
)
from tests.test_timeline_frozen_output_product import (
    _finish_with_accepted_standalone_event,
    _finish_with_selected_standalone_event,
)


_ROOT_A = "sha256:" + ("ab" * 32)
_ROOT_B = "sha256:" + ("cd" * 32)
_ROOT_C = "sha256:" + ("ef" * 32)
_PRODUCER_MUTANT_ROOT = _ROOT_C


def _canonical_bytes(value: Any) -> bytes:
    encoded = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return "".join(
        f"\\u{ord(character):04x}" if 0x80 <= ord(character) <= 0xFFFF else character for character in encoded
    ).encode("utf-8")


def _root(value: Any) -> str:
    return "sha256:" + hashlib.sha256(_canonical_bytes(value)).hexdigest()


def _version(
    text: str = "verified",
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


def _version_with_replay_origin() -> ProvisionVersion:
    address = LegalAddress(path=(("section", "1"),))
    source = OperationSource(
        statute_id="fixture/replay-origin",
        enacted="1990-01-01",
        effective="1990-01-01",
    )
    operation = LegalOperation(
        op_id="operation:replay-origin",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=address,
        payload=IRNode(
            kind=IRNodeKind.SECTION,
            label="1",
            text="replay-origin payload",
        ),
        source=source,
    )
    origin = ProvisionWriteOrigin.from_operation(
        operation,
        address,
        resolved_effective="1990-01-01",
    )
    return replace(_version(), replay_origin=origin)


def _operation_producer(root: str, *, coordinate: int = 0) -> OperationVersionProducer:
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


def _finish_one(
    version: ProvisionVersion | None = None,
    *,
    address: LegalAddress | None = None,
) -> TimelineFrozenOutputProduct:
    producer = _operation_producer(_ROOT_A)
    workspace = TimelineMapWorkspace(input_account_root=_ROOT_A)
    workspace.declare_producer_population(
        TimelineDeclaredProducerPopulation(
            base=(),
            operation=(producer,),
            temporal_event=(),
            migration=(),
            committed_contribution=(),
        )
    )
    workspace.land_operation_primary(
        address=(LegalAddress(path=(("section", "1"),)) if address is None else address),
        version=_version() if version is None else version,
        occurrence_coordinate=0,
        candidate_occurrence_root=_ROOT_A,
        operation_occurrence_root=_ROOT_A,
        execution_terminal_receipt_root=_ROOT_A,
    )
    return workspace.finish().frozen_product


def _finish_with_selected_applicability(
    applicability: tuple[ScopePredicate, ...],
    *,
    event_applicability: tuple[ScopePredicate, ...] = (),
) -> TimelineFrozenOutputProduct:
    """Build a selected-operation product with the supplied scope rows."""

    from lawvm.core.branch_authority import branch_context_from_source
    from lawvm.core.temporal import TemporalEvent, TemporalEventBindingMode, TemporalScope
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
    source = OperationSource(
        statute_id="test/amendment",
        enacted="2000-01-01",
        effective="2000-01-01",
        source_anchor=SourceAnchor(
            source_artifact_id="artifact:test/amendment",
            byte_offset=7,
            byte_len=11,
            quote_hash=_ROOT_B,
        ),
    )
    operation = LegalOperation(
        op_id="operation:source",
        action=StructuralAction.REPLACE,
        target=address,
        sequence=0,
        payload=IRNode(
            kind=IRNodeKind.SECTION,
            label="1",
            text="selected operation",
            attrs={"non_canonical": b"payload"},
        ),
        source=source,
        group_id="group:standalone",
        applicability=applicability,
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
            predicates=event_applicability,
        ),
    )
    input_population = _selected_applicability_input_population(event, operation)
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
    operation_occurrence_root = identity_row.producer_identity.producer_occurrence_root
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
        input_account_root=input_root,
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
    return workspace.finish().frozen_product


def _selected_applicability_input_population(
    event: Any,
    operation: LegalOperation,
) -> Any:
    return _applicability_input_population(event, (operation,))


def _applicability_input_population(
    event: Any,
    operations: tuple[LegalOperation, ...],
) -> Any:
    """Create the real standalone input population for applicability tests."""

    from lawvm.core.temporal import TemporalEvent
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
    from lawvm.core.operation_calculus import project_operation_identity_population

    if type(event) is not TemporalEvent:
        raise TypeError("selected applicability fixture requires an exact event")
    operation_tuple = tuple(operations)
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
        operation_count=len(operation_tuple),
        temporal_event_count=1,
        migration_event_count=0,
        authorization_count=0,
    )
    complete_account = TimelineCompleteHistoryInputAccount.from_legacy(
        legacy_account,
        ordered_temporal_event_root=_ordered_temporal_event_root_from_tuple(events),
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
                list(operation_tuple),
                event_occurrence_coordinate=0,
            ),
        ),
        temporal_event_population=event_population,
        complete_history_input_account=complete_account,
    )
    return StandaloneEventPlanningInputPopulation(
        base_statute_id="test/statute",
        operations=operation_tuple,
        operation_identity_population=project_operation_identity_population(operation_tuple),
        temporal_event_population=event_population,
        authority_selection_population=authority_population,
    )


def _finish_with_candidate_applicability(
    applicability: tuple[ScopePredicate, ...],
) -> TimelineFrozenOutputProduct:
    """Finish a real operationless conflict carrying candidate-state copies."""

    from lawvm.core.branch_authority import branch_context_from_source
    from lawvm.core.temporal import TemporalEvent, TemporalScope
    from lawvm.core.timeline_occurrence import (
        STANDALONE_EVENT_PLANNING_POLICY_ID,
        BaseVersionProducer,
        StandaloneEventOperationlessWriterSubject,
        TemporalEventVersionProducer,
        TimelineMapWorkspace,
        timeline_temporal_event_occurrence_root,
    )
    from lawvm.core.timeline_temporal_events import plan_standalone_temporal_event

    address = LegalAddress(path=(("section", "1"),))
    source = OperationSource(
        statute_id="test/candidate-source",
        enacted="1990-01-01",
        effective="1990-01-01",
    )
    operation_a = LegalOperation(
        op_id="operation:candidate-a",
        action=StructuralAction.REPLACE,
        target=address,
        sequence=0,
        payload=IRNode(
            kind=IRNodeKind.SECTION,
            label="1",
            text="candidate operation a",
        ),
        source=source,
        group_id="group:not-this-event",
        applicability=applicability,
    )
    operation_b = LegalOperation(
        op_id="operation:candidate-b",
        action=StructuralAction.REPLACE,
        target=address,
        sequence=1,
        payload=IRNode(
            kind=IRNodeKind.SECTION,
            label="1",
            text="candidate operation b",
        ),
        source=source,
        group_id="group:not-this-event",
        applicability=applicability,
    )
    event = TemporalEvent(
        event_id="event:candidate-applicability",
        kind="expire",
        effective="2000-01-01",
        expires="2000-01-01",
        scope=TemporalScope(
            target_statute="test/statute",
            exact_addresses=(address,),
        ),
        source=source,
    )
    input_population = _applicability_input_population(
        event,
        (operation_a, operation_b),
    )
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
    operation_producers: list[OperationVersionProducer] = []
    for coordinate, identity_row in enumerate(input_population.operation_identity_population.rows):
        operation_occurrence_root = identity_row.producer_identity.producer_occurrence_root
        operation_producers.append(
            OperationVersionProducer(
                input_occurrence_ref=TimelineInputOccurrenceRef(
                    input_account_root=input_root,
                    population_kind=TimelineInputPopulationKind.OPERATION_ROW,
                    occurrence_coordinate=coordinate,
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
        input_account_root=input_root,
    )
    workspace.declare_producer_population(
        TimelineDeclaredProducerPopulation(
            base=(base_producer,),
            operation=tuple(operation_producers),
            temporal_event=(event_producer,),
            migration=(),
            committed_contribution=(),
        )
    )
    base_version = replace(
        _version("candidate base", effective="1990-01-01"),
        source=source,
        operation_sequence=0,
        applicability=applicability,
    )
    operation_version = replace(
        _version("candidate operation", effective="1990-01-01"),
        source=source,
        operation_sequence=0,
        applicability=applicability,
    )
    workspace.seed_base_structural_version(
        address=address,
        version=base_version,
        producer=base_producer,
    )
    workspace.land_operation_primary(
        address=address,
        version=operation_version,
        occurrence_coordinate=0,
        candidate_occurrence_root=operation_producers[0].candidate_occurrence_root,
        operation_occurrence_root=operation_producers[0].operation_occurrence_root,
        execution_terminal_receipt_root=(operation_producers[0].execution_terminal_receipt_root),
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
    outcome = plan_standalone_temporal_event(request)
    workspace.apply_standalone_event_plan(outcome)
    return workspace.finish().frozen_product


def _raw_carrier(carrier_type: type[Any], **fields: Any) -> Any:
    carrier = object.__new__(carrier_type)
    for name, value in fields.items():
        object.__setattr__(carrier, name, value)
    return carrier


def _mutated_account_product(
    product: TimelineFrozenOutputProduct,
    *,
    mutate: Any,
) -> TimelineFrozenOutputProduct:
    account_primitive = json.loads(product.output_account.canonical_preimage)
    assert type(account_primitive) is dict
    mutate(account_primitive)
    section_names = (
        "declared_population",
        "production_joins",
        "produced_outputs",
        "transformations",
        "writer_coordinate_receipts",
        "reconciliation_receipts",
        "standalone_planning_inputs",
        "standalone_event_terminals",
        "residual_commitments",
        "coverage",
    )
    account_preimage = _canonical_bytes(account_primitive)
    section_fields = {name: _canonical_bytes(account_primitive[name]) for name in section_names}
    forged_account = _raw_carrier(
        TimelineFrozenOutputAccount,
        **section_fields,
        canonical_preimage=account_preimage,
        checked_history_input_expectation=(
            product.output_account.checked_history_input_expectation
        ),
        checked_history_composition_expectation=(
            product.output_account.checked_history_composition_expectation
        ),
        ordinary_history_composition_expectation=(
            product.output_account.ordinary_history_composition_expectation
        ),
    )
    old_inventory = product.root_inventory
    old_account_entry = old_inventory.output_account
    forged_account_entry = _raw_carrier(
        TimelineOutputRootInventoryEntry,
        domain=old_account_entry.domain,
        schema=old_account_entry.schema,
        profile=old_account_entry.profile,
        canonical_preimage=account_preimage,
        baseline_root=_root(account_primitive),
    )
    forged_inventory = _raw_carrier(
        TimelineOutputRootInventory,
        value_map=old_inventory.value_map,
        occurrence_mapping=old_inventory.occurrence_mapping,
        output_account=forged_account_entry,
    )
    return _raw_carrier(
        TimelineFrozenOutputProduct,
        serving_value_map_projection=product.serving_value_map_projection,
        placement_relation_projection=product.placement_relation_projection,
        output_account=forged_account,
        root_inventory=forged_inventory,
    )


def _mutated_output_address_product(
    product: TimelineFrozenOutputProduct,
    *,
    mutate: Any,
) -> TimelineFrozenOutputProduct:
    """Rehash every retained address copy for a one-output product."""

    serving = json.loads(product.serving_value_map_projection)
    value_preimage = json.loads(product.root_inventory.value_map.canonical_preimage)
    occurrence_preimage = json.loads(product.root_inventory.occurrence_mapping.canonical_preimage)
    account = json.loads(product.output_account.canonical_preimage)
    address_copies = (
        serving["timelines"][0]["address"],
        value_preimage["timelines"][0]["address"],
        occurrence_preimage["placements"][0]["address"],
        account["produced_outputs"]["rows"][0]["address"],
        account["reconciliation_receipts"]["receipts"][0]["address"],
    )
    for address in address_copies:
        mutate(address)

    row = account["produced_outputs"]["rows"][0]
    producer_member = next(
        member
        for member in account["declared_population"]["partitions"]["operation"]
        if member["producer_root"] == row["producer_root"]
    )
    row["output_subject"]["identity_root"] = _root(
        {
            "schema": "timeline.produced_version_output_subject.internal.v3",
            "output_role": row["output_role"],
            "address": row["address"],
            "intrinsic_facts": {
                "operation_occurrence_root": producer_member["operation_occurrence_root"],
                "execution_terminal_receipt_root": producer_member["execution_terminal_receipt_root"],
                "candidate_occurrence_root": producer_member["candidate_occurrence_root"],
            },
        }
    )
    final_commitment = row["final_version_commitment"]
    output_id = _root(
        {
            "schema": "timeline.output_key.internal.v2",
            "producer_root": row["producer_root"],
            "output_role": row["output_role"],
            "output_subject_identity_root": row["output_subject"]["identity_root"],
            "address": row["address"],
            "final_version_root": final_commitment,
        }
    )
    row["output_occurrence_id"] = output_id
    row_identity = _root(
        {
            "schema": "timeline.produced_version_row_identity.internal.v4",
            "output_key_root": output_id,
        }
    )
    row["row_identity"] = row_identity
    row["row_root"] = _root(
        {
            "schema": "timeline.produced_version_row.internal.v4",
            "row_identity": row_identity,
            "output_key_root": output_id,
            "producer": {
                "kind": "operation",
                "operation_occurrence_root": producer_member["operation_occurrence_root"],
                "execution_terminal_receipt_root": producer_member["execution_terminal_receipt_root"],
                "candidate_occurrence_root": producer_member["candidate_occurrence_root"],
            },
            "output_role": row["output_role"],
            "output_subject_identity_root": row["output_subject"]["identity_root"],
            "address": row["address"],
            "initial_version_root": row["initial_version_commitment"],
            "final_version": row["final_version"],
            "enrichment_chain_root": row["enrichment_chain_root"],
        }
    )
    account["produced_outputs"]["population_root"] = _root(
        {
            "schema": "timeline.produced_version_population.internal.v3",
            "row_roots": [row["row_root"]],
        }
    )
    account["produced_outputs"]["output_occurrence_terminals"][0]["output_occurrence_id"] = output_id

    (join,) = account["production_joins"]["joins"]
    join["produced_rows"] = [{"row_identity": row_identity, "row_root": row["row_root"]}]
    _recompute_production_join_roots(account)

    placement = occurrence_preimage["placements"][0]
    placement["output_occurrence_id"] = output_id
    occurrence_root = _root(occurrence_preimage)
    account["value_map_root"] = _root(value_preimage)
    account["occurrence_mapping_root"] = occurrence_root

    receipt = account["reconciliation_receipts"]["receipts"][0]
    receipt["output_occurrence_id"] = output_id
    receipt["produced_row_identity"] = row_identity
    receipt["produced_row_root"] = row["row_root"]
    receipt["map_occurrence_root"] = _root(
        {
            "schema": "timeline.final_output_occurrence.internal.v2",
            "address": placement["address"],
            "output_key_root": output_id,
            "final_version_root": final_commitment,
        }
    )
    _recompute_reconciliation_roots(account)

    section_names = (
        "declared_population",
        "production_joins",
        "produced_outputs",
        "transformations",
        "writer_coordinate_receipts",
        "reconciliation_receipts",
        "standalone_planning_inputs",
        "standalone_event_terminals",
        "residual_commitments",
        "coverage",
    )
    account_preimage = _canonical_bytes(account)
    value_bytes = _canonical_bytes(value_preimage)
    occurrence_bytes = _canonical_bytes(occurrence_preimage)
    forged_account = _raw_carrier(
        TimelineFrozenOutputAccount,
        **{name: _canonical_bytes(account[name]) for name in section_names},
        canonical_preimage=account_preimage,
        checked_history_input_expectation=(
            product.output_account.checked_history_input_expectation
        ),
        checked_history_composition_expectation=(
            product.output_account.checked_history_composition_expectation
        ),
        ordinary_history_composition_expectation=(
            product.output_account.ordinary_history_composition_expectation
        ),
    )
    old_inventory = product.root_inventory
    forged_inventory = _raw_carrier(
        TimelineOutputRootInventory,
        value_map=_raw_carrier(
            TimelineOutputRootInventoryEntry,
            domain=old_inventory.value_map.domain,
            schema=old_inventory.value_map.schema,
            profile=old_inventory.value_map.profile,
            canonical_preimage=value_bytes,
            baseline_root=_root(value_preimage),
        ),
        occurrence_mapping=_raw_carrier(
            TimelineOutputRootInventoryEntry,
            domain=old_inventory.occurrence_mapping.domain,
            schema=old_inventory.occurrence_mapping.schema,
            profile=old_inventory.occurrence_mapping.profile,
            canonical_preimage=occurrence_bytes,
            baseline_root=occurrence_root,
        ),
        output_account=_raw_carrier(
            TimelineOutputRootInventoryEntry,
            domain=old_inventory.output_account.domain,
            schema=old_inventory.output_account.schema,
            profile=old_inventory.output_account.profile,
            canonical_preimage=account_preimage,
            baseline_root=_root(account),
        ),
    )
    return _raw_carrier(
        TimelineFrozenOutputProduct,
        serving_value_map_projection=_canonical_bytes(serving),
        placement_relation_projection=occurrence_bytes,
        output_account=forged_account,
        root_inventory=forged_inventory,
    )


def _product_with_account_baseline(
    product: TimelineFrozenOutputProduct,
    baseline_root: str,
) -> TimelineFrozenOutputProduct:
    inventory = product.root_inventory
    account_entry = inventory.output_account
    forged_account_entry = _raw_carrier(
        TimelineOutputRootInventoryEntry,
        domain=account_entry.domain,
        schema=account_entry.schema,
        profile=account_entry.profile,
        canonical_preimage=account_entry.canonical_preimage,
        baseline_root=baseline_root,
    )
    forged_inventory = _raw_carrier(
        TimelineOutputRootInventory,
        value_map=inventory.value_map,
        occurrence_mapping=inventory.occurrence_mapping,
        output_account=forged_account_entry,
    )
    return _raw_carrier(
        TimelineFrozenOutputProduct,
        serving_value_map_projection=product.serving_value_map_projection,
        placement_relation_projection=product.placement_relation_projection,
        output_account=product.output_account,
        root_inventory=forged_inventory,
    )


def _product_with_value_preimage(
    product: TimelineFrozenOutputProduct,
    *,
    preimage: bytes,
    baseline_root: str,
) -> TimelineFrozenOutputProduct:
    inventory = product.root_inventory
    value_entry = inventory.value_map
    forged_value_entry = _raw_carrier(
        TimelineOutputRootInventoryEntry,
        domain=value_entry.domain,
        schema=value_entry.schema,
        profile=value_entry.profile,
        canonical_preimage=preimage,
        baseline_root=baseline_root,
    )
    forged_inventory = _raw_carrier(
        TimelineOutputRootInventory,
        value_map=forged_value_entry,
        occurrence_mapping=inventory.occurrence_mapping,
        output_account=inventory.output_account,
    )
    return _raw_carrier(
        TimelineFrozenOutputProduct,
        serving_value_map_projection=product.serving_value_map_projection,
        placement_relation_projection=product.placement_relation_projection,
        output_account=product.output_account,
        root_inventory=forged_inventory,
    )


def _product_with_serving_preimage(
    product: TimelineFrozenOutputProduct,
    *,
    preimage: bytes,
) -> TimelineFrozenOutputProduct:
    return _raw_carrier(
        TimelineFrozenOutputProduct,
        serving_value_map_projection=preimage,
        placement_relation_projection=product.placement_relation_projection,
        output_account=product.output_account,
        root_inventory=product.root_inventory,
    )


def _mutated_final_version_product(
    product: TimelineFrozenOutputProduct,
    *,
    mutate: Any,
) -> TimelineFrozenOutputProduct:
    """Recompute every one-output commitment after a final-version mutation."""

    serving = json.loads(product.serving_value_map_projection)
    final_version = serving["timelines"][0]["versions"][0]
    mutate(final_version)
    final_commitment = _root(final_version)

    account = json.loads(product.output_account.canonical_preimage)
    produced = account["produced_outputs"]
    row = produced["rows"][0]
    row["final_version"] = json.loads(_canonical_bytes(final_version))
    row["initial_version_commitment"] = final_commitment
    row["final_version_commitment"] = final_commitment
    output_id = _root(
        {
            "schema": "timeline.output_key.internal.v2",
            "producer_root": row["producer_root"],
            "output_role": row["output_role"],
            "output_subject_identity_root": row["output_subject"]["identity_root"],
            "address": row["address"],
            "final_version_root": final_commitment,
        }
    )
    row["output_occurrence_id"] = output_id
    row_identity = _root(
        {
            "schema": "timeline.produced_version_row_identity.internal.v4",
            "output_key_root": output_id,
        }
    )
    row["row_identity"] = row_identity
    producer_member = next(
        member
        for member in account["declared_population"]["partitions"]["operation"]
        if member["producer_root"] == row["producer_root"]
    )
    producer_body = {
        "kind": "operation",
        "operation_occurrence_root": producer_member["operation_occurrence_root"],
        "execution_terminal_receipt_root": producer_member["execution_terminal_receipt_root"],
        "candidate_occurrence_root": producer_member["candidate_occurrence_root"],
    }
    row_root = _root(
        {
            "schema": "timeline.produced_version_row.internal.v4",
            "row_identity": row_identity,
            "output_key_root": output_id,
            "producer": producer_body,
            "output_role": row["output_role"],
            "output_subject_identity_root": row["output_subject"]["identity_root"],
            "address": row["address"],
            "initial_version_root": final_commitment,
            "final_version": final_version,
            "enrichment_chain_root": None,
        }
    )
    row["row_root"] = row_root
    produced["population_root"] = _root(
        {
            "schema": "timeline.produced_version_population.internal.v3",
            "row_roots": [row_root],
        }
    )
    terminal = produced["output_occurrence_terminals"][0]
    terminal["output_occurrence_id"] = output_id
    terminal["version_commitment"] = final_commitment

    join = next(item for item in account["production_joins"]["joins"] if item["producer_root"] == row["producer_root"])
    join["produced_rows"] = [{"row_identity": row_identity, "row_root": row_root}]
    _recompute_production_join_roots(account)

    value_preimage = json.loads(product.root_inventory.value_map.canonical_preimage)
    value_preimage["timelines"][0]["final_version_commitments"] = [final_commitment]
    value_root = _root(value_preimage)
    occurrence_preimage = json.loads(product.root_inventory.occurrence_mapping.canonical_preimage)
    placement = occurrence_preimage["placements"][0]
    placement["output_occurrence_id"] = output_id
    placement["final_version_commitment"] = final_commitment
    occurrence_root = _root(occurrence_preimage)
    account["value_map_root"] = value_root
    account["occurrence_mapping_root"] = occurrence_root

    receipt = account["reconciliation_receipts"]["receipts"][0]
    receipt["output_occurrence_id"] = output_id
    receipt["final_version_commitment"] = final_commitment
    receipt["produced_row_identity"] = row_identity
    receipt["produced_row_root"] = row_root
    receipt["map_occurrence_root"] = _root(
        {
            "schema": "timeline.final_output_occurrence.internal.v2",
            "address": placement["address"],
            "output_key_root": output_id,
            "final_version_root": final_commitment,
        }
    )
    _recompute_reconciliation_roots(account)

    section_names = (
        "declared_population",
        "production_joins",
        "produced_outputs",
        "transformations",
        "writer_coordinate_receipts",
        "reconciliation_receipts",
        "standalone_planning_inputs",
        "standalone_event_terminals",
        "residual_commitments",
        "coverage",
    )
    account_preimage = _canonical_bytes(account)
    forged_account = _raw_carrier(
        TimelineFrozenOutputAccount,
        **{name: _canonical_bytes(account[name]) for name in section_names},
        canonical_preimage=account_preimage,
        checked_history_input_expectation=(
            product.output_account.checked_history_input_expectation
        ),
        checked_history_composition_expectation=(
            product.output_account.checked_history_composition_expectation
        ),
        ordinary_history_composition_expectation=(
            product.output_account.ordinary_history_composition_expectation
        ),
    )
    old_inventory = product.root_inventory
    value_bytes = _canonical_bytes(value_preimage)
    occurrence_bytes = _canonical_bytes(occurrence_preimage)
    forged_inventory = _raw_carrier(
        TimelineOutputRootInventory,
        value_map=_raw_carrier(
            TimelineOutputRootInventoryEntry,
            domain=old_inventory.value_map.domain,
            schema=old_inventory.value_map.schema,
            profile=old_inventory.value_map.profile,
            canonical_preimage=value_bytes,
            baseline_root=value_root,
        ),
        occurrence_mapping=_raw_carrier(
            TimelineOutputRootInventoryEntry,
            domain=old_inventory.occurrence_mapping.domain,
            schema=old_inventory.occurrence_mapping.schema,
            profile=old_inventory.occurrence_mapping.profile,
            canonical_preimage=occurrence_bytes,
            baseline_root=occurrence_root,
        ),
        output_account=_raw_carrier(
            TimelineOutputRootInventoryEntry,
            domain=old_inventory.output_account.domain,
            schema=old_inventory.output_account.schema,
            profile=old_inventory.output_account.profile,
            canonical_preimage=account_preimage,
            baseline_root=_root(account),
        ),
    )
    return _raw_carrier(
        TimelineFrozenOutputProduct,
        serving_value_map_projection=_canonical_bytes(serving),
        placement_relation_projection=occurrence_bytes,
        output_account=forged_account,
        root_inventory=forged_inventory,
    )


def _mutated_final_version_account_product(
    product: TimelineFrozenOutputProduct,
    *,
    mutate: Any,
) -> TimelineFrozenOutputProduct:
    """Rehash the complete output account while retaining serving copies."""

    fully_mutated = _mutated_final_version_product(product, mutate=mutate)
    account = json.loads(fully_mutated.output_account.canonical_preimage)
    account["value_map_root"] = product.root_inventory.value_map.baseline_root
    account["occurrence_mapping_root"] = product.root_inventory.occurrence_mapping.baseline_root
    section_names = (
        "declared_population",
        "production_joins",
        "produced_outputs",
        "transformations",
        "writer_coordinate_receipts",
        "reconciliation_receipts",
        "standalone_planning_inputs",
        "standalone_event_terminals",
        "residual_commitments",
        "coverage",
    )
    account_preimage = _canonical_bytes(account)
    forged_account = _raw_carrier(
        TimelineFrozenOutputAccount,
        **{name: _canonical_bytes(account[name]) for name in section_names},
        canonical_preimage=account_preimage,
        checked_history_input_expectation=(
            product.output_account.checked_history_input_expectation
        ),
        checked_history_composition_expectation=(
            product.output_account.checked_history_composition_expectation
        ),
        ordinary_history_composition_expectation=(
            product.output_account.ordinary_history_composition_expectation
        ),
    )
    old_inventory = product.root_inventory
    forged_inventory = _raw_carrier(
        TimelineOutputRootInventory,
        value_map=old_inventory.value_map,
        occurrence_mapping=old_inventory.occurrence_mapping,
        output_account=_raw_carrier(
            TimelineOutputRootInventoryEntry,
            domain=old_inventory.output_account.domain,
            schema=old_inventory.output_account.schema,
            profile=old_inventory.output_account.profile,
            canonical_preimage=account_preimage,
            baseline_root=_root(account),
        ),
    )
    return _raw_carrier(
        TimelineFrozenOutputProduct,
        serving_value_map_projection=product.serving_value_map_projection,
        placement_relation_projection=product.placement_relation_projection,
        output_account=forged_account,
        root_inventory=forged_inventory,
    )


def _recompute_production_join_roots(account: dict[str, Any]) -> None:
    join_roots: list[str] = []
    for join in account["production_joins"]["joins"]:
        produced_pairs = join["produced_rows"]
        join["join_root"] = _root(
            {
                "schema": "timeline.version_production_join.internal.v3",
                "producer_root": join["producer_root"],
                "input_occurrence_root": join["input_occurrence_root"],
                "terminal_receipt_root": join["terminal_receipt_root"],
                "produced_row_identities": [pair["row_identity"] for pair in produced_pairs],
                "produced_row_roots": [pair["row_root"] for pair in produced_pairs],
                "enrichment_join_roots": join["enrichment_join_roots"],
            }
        )
        join_roots.append(join["join_root"])
    account["production_joins"]["population_root"] = _root(
        {
            "schema": "timeline.version_production_join.internal.v3.population",
            "join_roots": sorted(join_roots),
        }
    )


def _recompute_reconciliation_roots(account: dict[str, Any]) -> None:
    receipt_roots: list[str] = []
    for receipt in account["reconciliation_receipts"]["receipts"]:
        receipt["receipt_root"] = _root(
            {
                "schema": "timeline.version_reconciliation_receipt.internal.v3",
                "map_occurrence_root": receipt["map_occurrence_root"],
                "produced_row_identity": receipt["produced_row_identity"],
                "produced_row_root": receipt["produced_row_root"],
            }
        )
        receipt_roots.append(receipt["receipt_root"])
    account["reconciliation_receipts"]["population_root"] = _root(
        {
            "schema": "timeline.version_reconciliation_receipt.internal.v3.population",
            "receipt_roots": sorted(receipt_roots),
        }
    )


def _add_enrichment_edge(
    account: dict[str, Any],
    *,
    cycle: bool,
) -> None:
    first_edge = account["production_joins"]["enrichment_joins"][0]
    added = {
        "temporal_event_producer_root": first_edge["temporal_event_producer_root"],
        "creator_producer_root": first_edge["creator_producer_root"],
        "address": first_edge["address"],
        "before_version_root": (first_edge["after_version_root"] if cycle else _ROOT_A),
        "after_version_root": (first_edge["before_version_root"] if cycle else _ROOT_B),
        "changed_fields": first_edge["changed_fields"],
    }
    added["enrichment_join_root"] = _root(
        {
            "schema": "timeline.version_enrichment_join.internal.v3",
            **added,
        }
    )
    enrichment_rows = account["production_joins"]["enrichment_joins"]
    enrichment_rows.append(added)
    enrichment_rows.sort(key=_canonical_bytes)
    enrichment_roots = [row["enrichment_join_root"] for row in enrichment_rows]
    account["production_joins"]["enrichment_population_root"] = _root(
        {
            "schema": "timeline.version_enrichment_join.internal.v3.population",
            "join_roots": sorted(enrichment_roots),
        }
    )
    event_join = next(
        join
        for join in account["production_joins"]["joins"]
        if join["producer_root"] == added["temporal_event_producer_root"]
    )
    event_join["enrichment_join_roots"].append(added["enrichment_join_root"])
    event_join["enrichment_join_roots"].sort()
    event_join["enrichment_count"] += 1
    _recompute_production_join_roots(account)


def _finish_chronological_reseal() -> TimelineFrozenOutputProduct:
    first = _operation_producer(_ROOT_A, coordinate=0)
    second = _operation_producer(_ROOT_B, coordinate=1)
    workspace = TimelineMapWorkspace(input_account_root=_ROOT_A)
    workspace.declare_producer_population(
        TimelineDeclaredProducerPopulation(
            base=(),
            operation=(first, second),
            temporal_event=(),
            migration=(),
            committed_contribution=(),
        )
    )
    address = LegalAddress(path=(("section", "1"),))
    for producer, version in (
        (first, _version("later", effective="2000-01-01")),
        (second, _version("earlier", effective="1990-01-01")),
    ):
        workspace.land_operation_primary(
            address=address,
            version=version,
            occurrence_coordinate=(producer.input_occurrence_ref.occurrence_coordinate),
            candidate_occurrence_root=producer.candidate_occurrence_root,
            operation_occurrence_root=producer.operation_occurrence_root,
            execution_terminal_receipt_root=(producer.execution_terminal_receipt_root),
        )
    workspace.reseal_all_chronological_orders()
    return workspace.finish().frozen_product


def _malformed_semantic_detail_finding() -> dict[str, Any]:
    return {
        "kind": "temporal_event_not_matched",
        "address": None,
        "source_statute": "",
        "witness_event_ids": [],
        "witness_source_statutes": [],
        "witness_execution_dates": [],
        "semantic_detail": {},
    }


def _assert_disagreement(
    result: TimelineOutputVerificationAgreement | TimelineOutputVerificationDisagreement,
    *codes: TimelineOutputVerificationDisagreementCode,
) -> TimelineOutputVerificationDisagreement:
    assert type(result) is TimelineOutputVerificationDisagreement
    assert result.code in codes
    return result


def _rehash_standalone_planning_input_references(
    account: dict[str, Any],
) -> None:
    relation = account["standalone_planning_inputs"]
    replacements: dict[str, str] = {}
    for planning_input in relation["planning_inputs"]:
        old_root = planning_input["planning_input_root"]
        body = {name: value for name, value in planning_input.items() if name != "planning_input_root"}
        new_root = _root(body)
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
    relation["population_root"] = _root(
        {
            "schema": ("timeline.standalone_event.planning_input.internal.v2.population"),
            "planning_input_roots": sorted(replacements.values()),
        }
    )


def _rehash_selected_operation_identity_references(
    account: dict[str, Any],
) -> None:
    relation = account["standalone_planning_inputs"]
    (planning_input,) = relation["planning_inputs"]
    selected = planning_input["authority_binding"]["selected_operation"]
    identity = selected["operation_identity"]
    closed_preimage = identity["occurrence_preimage"]
    producer_preimage = {
        name: value
        for name, value in closed_preimage.items()
        if name != "variant" and not (name in {"effect_body", "derivation"} and value is None)
    }
    declared_identity = {
        "identity_schema": identity["identity_schema"],
        "effect_id": closed_preimage["effect_id"],
        "occurrence_id": identity["occurrence_id"],
        "occurrence_preimage": producer_preimage,
        "residual_codes": identity["residual_codes"],
    }
    old_operation_root = selected["operation_occurrence_root"]
    operation_root = _root(
        {
            "schema": "timeline.operation_occurrence.internal.v2",
            "identity": declared_identity,
        }
    )
    operation_rows = account["declared_population"]["partitions"]["operation"]
    (operation_producer,) = operation_rows
    old_producer_root = operation_producer["producer_root"]
    candidate_root = _root(
        {
            "schema": "timeline.operation_candidate_occurrence.internal.v2",
            "operation_occurrence_root": operation_root,
        }
    )
    terminal_root = _root(
        {
            "schema": "timeline.operation_terminal.internal.v2",
            "operation_occurrence_root": operation_root,
        }
    )
    producer_root = _root(
        {
            "schema": "timeline.operation_version_producer.internal.v3",
            "operation_occurrence_root": operation_root,
            "execution_terminal_receipt_root": terminal_root,
            "candidate_occurrence_root": candidate_root,
        }
    )
    replacements = {
        old_operation_root: operation_root,
        old_producer_root: producer_root,
        operation_producer["candidate_occurrence_root"]: candidate_root,
        operation_producer["execution_terminal_receipt_root"]: terminal_root,
    }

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
    declared = account["declared_population"]
    declared["population_root"] = _root(
        {
            "schema": "timeline.declared_producer_population.internal.v3",
            "base": sorted(row["producer_root"] for row in declared["partitions"]["base"]),
            "operation": [producer_root],
            "temporal_event": sorted(row["producer_root"] for row in declared["partitions"]["temporal_event"]),
            "migration": [],
            "committed_contribution": [],
        }
    )
    production = account["production_joins"]
    operation_join = next(join for join in production["joins"] if join["producer_root"] == producer_root)
    operation_join["join_root"] = _root(
        {
            "schema": "timeline.version_production_join.internal.v3",
            "producer_root": producer_root,
            "input_occurrence_root": operation_root,
            "terminal_receipt_root": terminal_root,
            "produced_row_identities": [],
            "produced_row_roots": [],
            "enrichment_join_roots": [],
        }
    )
    production["joins"].sort(key=_canonical_bytes)
    production["population_root"] = _root(
        {
            "schema": "timeline.version_production_join.internal.v3.population",
            "join_roots": sorted(join["join_root"] for join in production["joins"]),
        }
    )
    _rehash_standalone_planning_input_references(account)


class _ReadCountingProxy:
    def __init__(
        self,
        source: Any,
        *,
        prefix: str,
        reads: dict[str, int],
        children: dict[str, Any] | None = None,
    ) -> None:
        object.__setattr__(self, "_proxy_source", source)
        object.__setattr__(self, "_proxy_prefix", prefix)
        object.__setattr__(self, "_proxy_reads", reads)
        object.__setattr__(self, "_proxy_children", {} if children is None else children)

    def __getattribute__(self, name: str) -> Any:
        if name.startswith("_proxy_"):
            return object.__getattribute__(self, name)
        prefix = object.__getattribute__(self, "_proxy_prefix")
        reads = object.__getattribute__(self, "_proxy_reads")
        path = f"{prefix}.{name}"
        reads[path] = reads.get(path, 0) + 1
        children = object.__getattribute__(self, "_proxy_children")
        if name in children:
            return children[name]
        source = object.__getattribute__(self, "_proxy_source")
        return getattr(source, name)


def _counting_product_source(
    product: TimelineFrozenOutputProduct,
) -> tuple[Any, dict[str, int]]:
    reads: dict[str, int] = {}
    inventory = product.root_inventory

    def entry_proxy(name: str, entry: TimelineOutputRootInventoryEntry) -> Any:
        domain = _ReadCountingProxy(
            entry.domain,
            prefix=f"inventory.{name}.domain",
            reads=reads,
        )
        return _ReadCountingProxy(
            entry,
            prefix=f"inventory.{name}",
            reads=reads,
            children={"domain": domain},
        )

    value_entry = entry_proxy("value_map", inventory.value_map)
    occurrence_entry = entry_proxy(
        "occurrence_mapping",
        inventory.occurrence_mapping,
    )
    account_entry = entry_proxy("output_account", inventory.output_account)
    inventory_proxy = _ReadCountingProxy(
        inventory,
        prefix="inventory",
        reads=reads,
        children={
            "value_map": value_entry,
            "occurrence_mapping": occurrence_entry,
            "output_account": account_entry,
        },
    )
    account_proxy = _ReadCountingProxy(
        product.output_account,
        prefix="account",
        reads=reads,
    )
    product_proxy = _ReadCountingProxy(
        product,
        prefix="product",
        reads=reads,
        children={
            "output_account": account_proxy,
            "root_inventory": inventory_proxy,
        },
    )
    return product_proxy, reads


def test_independent_verifier_accepts_frozen_product_and_agrees_with_all_roots() -> None:
    product = _finish_one()

    result = verify_timeline_frozen_output(product)

    assert type(result) is TimelineOutputVerificationAgreement
    assert result.verifier_id == TIMELINE_FROZEN_OUTPUT_VERIFIER_ID
    assert result.boundary == TIMELINE_FROZEN_OUTPUT_VERIFIER_BOUNDARY
    assert result.value_map_root == product.root_inventory.value_map.baseline_root
    assert result.occurrence_mapping_root == product.root_inventory.occurrence_mapping.baseline_root
    assert result.output_account_root == product.root_inventory.output_account.baseline_root
    assert result.declared_partition_counts == (0, 1, 0, 0, 0)
    assert result.producer_terminal_count == 1
    assert result.zero_output_producer_terminal_count == 0
    assert result.produced_occurrence_count == 1
    assert result.final_placement_count == 1


def test_extraction_reads_each_byte_and_inventory_identity_exactly_once() -> None:
    product = _finish_one()
    source, reads = _counting_product_source(product)

    result = verify_timeline_frozen_output(source)

    assert type(result) is TimelineOutputVerificationAgreement
    assert set(reads) == {
        "product.serving_value_map_projection",
        "product.placement_relation_projection",
        "product.output_account",
        "product.root_inventory",
        "account.declared_population",
        "account.production_joins",
        "account.produced_outputs",
        "account.transformations",
        "account.writer_coordinate_receipts",
        "account.reconciliation_receipts",
        "account.standalone_planning_inputs",
        "account.standalone_event_terminals",
        "account.residual_commitments",
        "account.coverage",
        "account.canonical_preimage",
        "account.checked_history_input_expectation",
        "account.checked_history_composition_expectation",
        "account.ordinary_history_composition_expectation",
        "inventory.value_map",
        "inventory.occurrence_mapping",
        "inventory.output_account",
        "inventory.value_map.domain",
        "inventory.value_map.domain.value",
        "inventory.value_map.schema",
        "inventory.value_map.profile",
        "inventory.value_map.canonical_preimage",
        "inventory.value_map.baseline_root",
        "inventory.occurrence_mapping.domain",
        "inventory.occurrence_mapping.domain.value",
        "inventory.occurrence_mapping.schema",
        "inventory.occurrence_mapping.profile",
        "inventory.occurrence_mapping.canonical_preimage",
        "inventory.occurrence_mapping.baseline_root",
        "inventory.output_account.domain",
        "inventory.output_account.domain.value",
        "inventory.output_account.schema",
        "inventory.output_account.profile",
        "inventory.output_account.canonical_preimage",
        "inventory.output_account.baseline_root",
    }
    assert set(reads.values()) == {1}


def test_replaced_producer_special_method_cannot_influence_extracted_bytes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    product = _finish_one()
    calls = 0

    def replacement(
        self: TimelineFrozenOutputProduct,
        _require_product: Any = None,
    ) -> None:
        nonlocal calls
        calls += 1
        del self, _require_product

    monkeypatch.setattr(TimelineFrozenOutputProduct, "__post_init__", replacement)

    result = verify_timeline_frozen_output(product)

    assert type(result) is TimelineOutputVerificationAgreement
    assert calls == 0
    assert result.output_account_root == product.root_inventory.output_account.baseline_root


def test_replaced_whole_carrier_class_binding_cannot_influence_extracted_bytes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.core.timeline_occurrence as occurrence_module

    product = _finish_one()

    class ReplacementProduct:
        pass

    monkeypatch.setattr(
        occurrence_module,
        "TimelineFrozenOutputProduct",
        ReplacementProduct,
    )

    result = verify_timeline_frozen_output(product)

    assert type(result) is TimelineOutputVerificationAgreement
    assert result.output_account_root == product.root_inventory.output_account.baseline_root


def test_replaced_generated_field_descriptor_influences_one_checked_byte_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    product = _finish_one()
    reads = 0

    def replaced_declared_population(_account: TimelineFrozenOutputAccount) -> bytes:
        nonlocal reads
        reads += 1
        return b"[]"

    monkeypatch.setattr(
        TimelineFrozenOutputAccount,
        "declared_population",
        property(replaced_declared_population),
    )

    _assert_disagreement(
        verify_timeline_frozen_output(product),
        TimelineOutputVerificationDisagreementCode.FROZEN_SECTION,
    )
    assert reads == 1


def test_live_constructor_bypass_does_not_supply_malformed_input_proof() -> None:
    product = _finish_one()
    post_init = TimelineFrozenOutputProduct.__post_init__
    assert type(post_init) is FunctionType
    original_defaults = post_init.__defaults__
    try:
        post_init.__defaults__ = (lambda _product: None,)
        malformed = TimelineFrozenOutputProduct(
            serving_value_map_projection=b"not canonical JSON",
            placement_relation_projection=product.placement_relation_projection,
            output_account=product.output_account,
            root_inventory=product.root_inventory,
        )
    finally:
        post_init.__defaults__ = original_defaults

    _assert_disagreement(
        verify_timeline_frozen_output(malformed),
        TimelineOutputVerificationDisagreementCode.CANONICAL_ENCODING,
    )


def test_substituted_explicit_private_capture_cannot_make_primitives_agree() -> None:
    product = _finish_one()
    malformed = _raw_carrier(
        TimelineFrozenOutputProduct,
        serving_value_map_projection=b"{}",
        placement_relation_projection=product.placement_relation_projection,
        output_account=product.output_account,
        root_inventory=product.root_inventory,
    )
    malformed.__post_init__(_require_product=lambda _product: None)

    _assert_disagreement(
        verify_timeline_frozen_output(malformed),
        TimelineOutputVerificationDisagreementCode.SCHEMA_PROFILE,
        TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES,
        TimelineOutputVerificationDisagreementCode.PLACEMENT,
    )


@pytest.mark.parametrize(
    ("mutant", "expected", "expected_path_suffix"),
    (
        (
            "output_subject",
            TimelineOutputVerificationDisagreementCode.OUTPUT_SUBJECT,
            ".output_subject.identity_root",
        ),
        (
            "producer_formula",
            TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
            ".producer_root",
        ),
        (
            "residual_tree",
            TimelineOutputVerificationDisagreementCode.RESIDUAL_ACCOUNTING,
            ".findings",
        ),
        (
            "coverage_cache",
            TimelineOutputVerificationDisagreementCode.COVERAGE,
            ".produced_ledger_row_count",
        ),
    ),
)
def test_deeper_root_deciding_primitive_mutants_are_detected(
    mutant: str,
    expected: TimelineOutputVerificationDisagreementCode,
    expected_path_suffix: str,
) -> None:
    product = _finish_one()

    def mutate(account: dict[str, Any]) -> None:
        if mutant == "output_subject":
            (row,) = account["produced_outputs"]["rows"]
            row["output_subject"]["identity_root"] = _ROOT_C
        elif mutant == "producer_formula":
            (producer,) = account["declared_population"]["partitions"]["operation"]
            producer["candidate_occurrence_root"] = _ROOT_C
        elif mutant == "residual_tree":
            account["residual_commitments"]["findings"] = [
                {
                    "kind": "synthetic",
                    "address": None,
                    "source_statute": None,
                    "witness_event_ids": [],
                    "witness_source_statutes": [],
                    "witness_execution_dates": [],
                    "semantic_detail": {},
                }
            ]
        else:
            account["coverage"]["produced_ledger_row_count"] = 0

    forged = _mutated_account_product(product, mutate=mutate)

    disagreement = _assert_disagreement(
        verify_timeline_frozen_output(forged),
        expected,
    )
    assert disagreement.path.endswith(expected_path_suffix)


def test_accepted_standalone_terminal_reconstructs_closed_grammars() -> None:
    product = _finish_with_accepted_standalone_event((0, 1)).frozen_product

    result = verify_timeline_frozen_output(product)

    assert type(result) is TimelineOutputVerificationAgreement
    assert result.produced_occurrence_count == 2
    assert result.transformation_count == 2


def test_operationless_authority_copy_attack_is_a_planning_input_disagreement() -> None:
    product = _finish_with_accepted_standalone_event((0, 1)).frozen_product

    def mutate(account: dict[str, Any]) -> None:
        planning_input = account["standalone_planning_inputs"]["planning_inputs"][0]
        event_source = account["standalone_planning_inputs"]["temporal_event_population"]["events"][0]["event"][
            "source"
        ]
        divergent_source = dict(event_source)
        divergent_source["statute_id"] = "test/divergent-authority"
        planning_input["authority_binding"]["authority_source"] = divergent_source
        planning_input["authority_binding"]["branch_context"] = {
            "authority_layer": divergent_source["authority_layer"],
            "legal_status": divergent_source["legal_status"],
            "branch_id": divergent_source["branch_id"],
            "scenario_id": divergent_source["scenario_id"],
        }
        _rehash_standalone_planning_input_references(account)

    disagreement = _assert_disagreement(
        verify_timeline_frozen_output(_mutated_account_product(product, mutate=mutate)),
        TimelineOutputVerificationDisagreementCode.PLANNING_INPUT,
    )
    assert disagreement.path.endswith(".authority_binding")


def test_unconstructible_event_source_branch_is_a_planning_input_disagreement() -> None:
    product = _finish_with_accepted_standalone_event((0, 1)).frozen_product

    def mutate(account: dict[str, Any]) -> None:
        source = account["standalone_planning_inputs"]["temporal_event_population"]["events"][0]["event"]["source"]
        source["authority_layer"] = "draft"
        source["branch_id"] = ""

    disagreement = _assert_disagreement(
        verify_timeline_frozen_output(_mutated_account_product(product, mutate=mutate)),
        TimelineOutputVerificationDisagreementCode.PLANNING_INPUT,
    )
    assert disagreement.path.endswith(".event.source.branch_id")


def test_unrelated_temporal_population_root_is_a_planning_input_disagreement() -> None:
    product = _finish_with_accepted_standalone_event((0, 1)).frozen_product

    def mutate(account: dict[str, Any]) -> None:
        planning_input = account["standalone_planning_inputs"]["planning_inputs"][0]
        planning_input["temporal_event_population_root"] = _ROOT_C
        _rehash_standalone_planning_input_references(account)

    disagreement = _assert_disagreement(
        verify_timeline_frozen_output(_mutated_account_product(product, mutate=mutate)),
        TimelineOutputVerificationDisagreementCode.PLANNING_INPUT,
    )
    assert disagreement.path.endswith(".temporal_event_population_root")


def test_selected_operation_resolved_identity_is_derived_and_accepted() -> None:
    product = _finish_with_selected_standalone_event(effective="2000-01-01").frozen_product
    account = json.loads(product.output_account.canonical_preimage)
    identity = account["standalone_planning_inputs"]["planning_inputs"][0]["authority_binding"]["selected_operation"][
        "operation_identity"
    ]

    result = verify_timeline_frozen_output(product)

    assert type(result) is TimelineOutputVerificationAgreement
    assert identity["occurrence_preimage"]["variant"] == "resolved"
    assert identity["occurrence_id"].startswith("sha256:")
    assert identity["residual_codes"] == []


def test_selected_operation_applicability_accepts_open_authority_dimension() -> None:
    predicate = ScopePredicate(
        dimension="authority",
        includes=frozenset({"pilot"}),
    )
    product = _finish_with_selected_applicability((predicate,))
    account = json.loads(product.output_account.canonical_preimage)
    effect_body = account["standalone_planning_inputs"]["planning_inputs"][0]["authority_binding"][
        "selected_operation"
    ]["operation_identity"]["occurrence_preimage"]["effect_body"]

    assert effect_body["applicability"] == [{"dimension": "authority", "includes": ["pilot"]}]
    assert type(verify_timeline_frozen_output(product)) is (TimelineOutputVerificationAgreement)


def test_selected_operation_empty_include_atom_is_rejected_after_complete_rehash() -> None:
    product = _finish_with_selected_applicability(
        (
            ScopePredicate(
                "authority",
                frozenset({"pilot"}),
            ),
        )
    )

    def mutate(account: dict[str, Any]) -> None:
        effect_body = account["standalone_planning_inputs"]["planning_inputs"][0]["authority_binding"][
            "selected_operation"
        ]["operation_identity"]["occurrence_preimage"]["effect_body"]
        effect_body["applicability"][0]["includes"] = [""]
        _rehash_selected_operation_identity_references(account)

    disagreement = _assert_disagreement(
        verify_timeline_frozen_output(_mutated_account_product(product, mutate=mutate)),
        TimelineOutputVerificationDisagreementCode.PLANNING_INPUT,
    )
    assert disagreement.path == (
        "account.standalone_planning_inputs.planning_inputs[0]."
        "authority_binding.selected_operation.operation_identity."
        "occurrence_preimage.effect_body.applicability[0].includes[0]"
    )


def test_intrinsic_final_version_empty_include_atom_is_rejected_after_complete_rehash() -> None:
    predicate = ScopePredicate(
        dimension="authority",
        includes=frozenset({"pilot"}),
    )
    product = _finish_one(version=replace(_version(), applicability=(predicate,)))

    forged = _mutated_final_version_product(
        product,
        mutate=lambda version: version["applicability"][0][1].__setitem__(0, ""),
    )
    disagreement = _assert_disagreement(
        verify_timeline_frozen_output(forged),
        TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES,
    )
    assert disagreement.path == ("serving_value_map_projection.timelines[0].versions[0].applicability[0].includes[0]")


def test_temporal_event_scope_applicability_accepts_open_authority_dimension() -> None:
    product = _finish_with_selected_applicability(
        (),
        event_applicability=(ScopePredicate("authority", frozenset({"z", "é"})),),
    )
    account = json.loads(product.output_account.canonical_preimage)
    event = account["standalone_planning_inputs"]["temporal_event_population"]["events"][0]["event"]

    assert event["scope"]["predicates"] == [{"dimension": "authority", "includes": ["z", "é"]}]
    assert type(verify_timeline_frozen_output(product)) is (TimelineOutputVerificationAgreement)


def test_empty_temporal_event_scope_dimension_is_rejected_after_account_rehash() -> None:
    product = _finish_with_selected_applicability(
        (),
        event_applicability=(ScopePredicate("authority", frozenset({"pilot"})),),
    )

    def mutate(account: dict[str, Any]) -> None:
        event = account["standalone_planning_inputs"]["temporal_event_population"]["events"][0]["event"]
        event["scope"]["predicates"][0]["dimension"] = ""

    disagreement = _assert_disagreement(
        verify_timeline_frozen_output(_mutated_account_product(product, mutate=mutate)),
        TimelineOutputVerificationDisagreementCode.PLANNING_INPUT,
    )
    assert disagreement.path.endswith("event.scope.predicates[0].dimension")


def test_intrinsic_final_version_applicability_accepts_open_authority_dimension() -> None:
    predicate = ScopePredicate(
        dimension="authority",
        includes=frozenset({"pilot"}),
    )
    product = _finish_one(replace(_version(), applicability=(predicate,)))
    serving = json.loads(product.serving_value_map_projection)

    assert serving["timelines"][0]["versions"][0]["applicability"] == [["authority", ["pilot"]]]
    assert type(verify_timeline_frozen_output(product)) is (TimelineOutputVerificationAgreement)


def test_selected_operation_applicability_uses_unicode_tuple_order() -> None:
    product = _finish_with_selected_applicability(
        (
            ScopePredicate("territory", frozenset({"é"})),
            ScopePredicate("territory", frozenset({"z"})),
        )
    )
    account = json.loads(product.output_account.canonical_preimage)
    effect_body = account["standalone_planning_inputs"]["planning_inputs"][0]["authority_binding"][
        "selected_operation"
    ]["operation_identity"]["occurrence_preimage"]["effect_body"]

    assert effect_body["applicability"] == [
        {"dimension": "territory", "includes": ["z"]},
        {"dimension": "territory", "includes": ["é"]},
    ]
    assert type(verify_timeline_frozen_output(product)) is (TimelineOutputVerificationAgreement)


def test_selected_operation_applicability_retains_equal_rows() -> None:
    predicate = ScopePredicate(
        dimension="authority",
        includes=frozenset({"pilot"}),
    )
    product = _finish_with_selected_applicability((predicate, predicate))
    account = json.loads(product.output_account.canonical_preimage)
    effect_body = account["standalone_planning_inputs"]["planning_inputs"][0]["authority_binding"][
        "selected_operation"
    ]["operation_identity"]["occurrence_preimage"]["effect_body"]

    assert effect_body["applicability"] == [
        {"dimension": "authority", "includes": ["pilot"]},
        {"dimension": "authority", "includes": ["pilot"]},
    ]
    assert type(verify_timeline_frozen_output(product)) is (TimelineOutputVerificationAgreement)


def test_candidate_state_applicability_retains_equal_rows() -> None:
    predicate = ScopePredicate(
        dimension="authority",
        includes=frozenset({"pilot"}),
    )
    product = _finish_with_candidate_applicability((predicate, predicate))

    account = json.loads(product.output_account.canonical_preimage)
    findings = account["residual_commitments"]["findings"]
    candidate_states = findings[0]["semantic_detail"]["candidate_states"]
    assert candidate_states
    assert all(
        state["applicability"]
        == [
            ["authority", ["pilot"]],
            ["authority", ["pilot"]],
        ]
        for state in candidate_states
    )
    assert type(verify_timeline_frozen_output(product)) is (TimelineOutputVerificationAgreement)


def test_intrinsic_final_version_applicability_retains_producer_order() -> None:
    predicates = (
        ScopePredicate("territory", frozenset({"é"})),
        ScopePredicate("territory", frozenset({"z"})),
    )
    product = _finish_one(replace(_version(), applicability=predicates))
    serving = json.loads(product.serving_value_map_projection)

    assert serving["timelines"][0]["versions"][0]["applicability"] == [
        ["territory", ["é"]],
        ["territory", ["z"]],
    ]
    assert type(verify_timeline_frozen_output(product)) is (TimelineOutputVerificationAgreement)


def test_reversed_selected_operation_applicability_is_rejected_after_complete_rehash() -> None:
    product = _finish_with_selected_applicability(
        (
            ScopePredicate("territory", frozenset({"é"})),
            ScopePredicate("territory", frozenset({"z"})),
        )
    )

    def mutate(account: dict[str, Any]) -> None:
        effect_body = account["standalone_planning_inputs"]["planning_inputs"][0]["authority_binding"][
            "selected_operation"
        ]["operation_identity"]["occurrence_preimage"]["effect_body"]
        effect_body["applicability"].reverse()
        _rehash_selected_operation_identity_references(account)

    disagreement = _assert_disagreement(
        verify_timeline_frozen_output(_mutated_account_product(product, mutate=mutate)),
        TimelineOutputVerificationDisagreementCode.CANONICAL_ENCODING,
    )
    assert disagreement.path.endswith(".operation_identity.occurrence_preimage.effect_body.applicability")


@pytest.mark.parametrize(
    "includes",
    (["b", "a"], ["a", "a"]),
    ids=("unsorted", "non-unique"),
)
def test_selected_operation_applicability_includes_are_rejected_after_complete_rehash(
    includes: list[str],
) -> None:
    product = _finish_with_selected_applicability(
        (
            ScopePredicate(
                "authority",
                frozenset({"a", "b"}),
            ),
        )
    )

    def mutate(account: dict[str, Any]) -> None:
        effect_body = account["standalone_planning_inputs"]["planning_inputs"][0]["authority_binding"][
            "selected_operation"
        ]["operation_identity"]["occurrence_preimage"]["effect_body"]
        effect_body["applicability"][0]["includes"] = includes
        _rehash_selected_operation_identity_references(account)

    disagreement = _assert_disagreement(
        verify_timeline_frozen_output(_mutated_account_product(product, mutate=mutate)),
        TimelineOutputVerificationDisagreementCode.PLANNING_INPUT,
    )
    assert disagreement.path.endswith(".operation_identity.occurrence_preimage.effect_body.applicability[0].includes")


def test_empty_selected_operation_applicability_dimension_is_rejected_after_complete_rehash() -> None:
    product = _finish_with_selected_applicability(
        (
            ScopePredicate(
                "authority",
                frozenset({"pilot"}),
            ),
        )
    )

    def mutate(account: dict[str, Any]) -> None:
        effect_body = account["standalone_planning_inputs"]["planning_inputs"][0]["authority_binding"][
            "selected_operation"
        ]["operation_identity"]["occurrence_preimage"]["effect_body"]
        effect_body["applicability"][0]["dimension"] = ""
        _rehash_selected_operation_identity_references(account)

    disagreement = _assert_disagreement(
        verify_timeline_frozen_output(_mutated_account_product(product, mutate=mutate)),
        TimelineOutputVerificationDisagreementCode.PLANNING_INPUT,
    )
    assert disagreement.path.endswith(".operation_identity.occurrence_preimage.effect_body.applicability[0].dimension")


def test_reordered_final_version_applicability_is_rejected_against_serving_copy() -> None:
    product = _finish_one(
        replace(
            _version(),
            applicability=(
                ScopePredicate("territory", frozenset({"é"})),
                ScopePredicate("territory", frozenset({"z"})),
            ),
        )
    )

    forged = _mutated_final_version_account_product(
        product,
        mutate=lambda version: version["applicability"].reverse(),
    )
    disagreement = _assert_disagreement(
        verify_timeline_frozen_output(forged),
        TimelineOutputVerificationDisagreementCode.TERMINAL_DISPOSITION,
    )
    assert disagreement.path.endswith("produced_outputs.output_occurrence_terminals")


@pytest.mark.parametrize(
    ("fixture_kwargs", "expected_codes"),
    [
        (
            {"effective": "2000-01-01", "statute_id": ""},
            ["occurrence_source_unit_missing"],
        ),
        (
            {"effective": ""},
            ["occurrence_effect_moment_missing"],
        ),
        (
            {"effective": "2000-01-01", "with_source_anchor": False},
            ["occurrence_source_anchor_missing"],
        ),
        (
            {"effective": "2000-01-01", "unresolved_effect": True},
            ["occurrence_effect_id_missing"],
        ),
    ],
)
def test_selected_operation_unresolved_identity_derives_every_intrinsic_blocker(
    fixture_kwargs: dict[str, Any],
    expected_codes: list[str],
) -> None:
    product = _finish_with_selected_standalone_event(**fixture_kwargs).frozen_product
    account = json.loads(product.output_account.canonical_preimage)
    identity = account["standalone_planning_inputs"]["planning_inputs"][0]["authority_binding"]["selected_operation"][
        "operation_identity"
    ]

    result = verify_timeline_frozen_output(product)

    assert type(result) is TimelineOutputVerificationAgreement
    assert identity["occurrence_preimage"]["variant"] == "unresolved"
    assert identity["occurrence_id"] is None
    assert identity["residual_codes"] == expected_codes
    assert (identity["occurrence_preimage"]["effect_body"] is not None) == (
        expected_codes == ["occurrence_effect_id_missing"]
    )


@pytest.mark.parametrize(
    "insert_order",
    tuple(InsertOrder),
    ids=lambda value: value.value,
)
def test_producer_built_unresolved_insert_orders_are_accepted(
    insert_order: InsertOrder,
) -> None:
    address = LegalAddress(path=(("section", "1"),))
    product = _finish_with_selected_standalone_event(
        effective="2000-01-01",
        action=StructuralAction.INSERT,
        insert_order=insert_order,
        operation_anchor=address,
        unresolved_effect=True,
    ).frozen_product
    account = json.loads(product.output_account.canonical_preimage)
    identity = account["standalone_planning_inputs"]["planning_inputs"][0]["authority_binding"]["selected_operation"][
        "operation_identity"
    ]
    effect_body = identity["occurrence_preimage"]["effect_body"]

    assert identity["occurrence_preimage"]["variant"] == "unresolved"
    assert effect_body["action"] == StructuralAction.INSERT.value
    assert effect_body["insert_order"] == insert_order.value
    assert type(verify_timeline_frozen_output(product)) is (TimelineOutputVerificationAgreement)


def test_producer_built_unresolved_renumber_range_migration_is_accepted() -> None:
    target = LegalAddress(path=(("section", "1"),))
    destination = LegalAddress(path=(("section", "2"),))
    range_migration = RangeMigrationSpec(
        steps=(
            RangeMigrationStep(
                source=target,
                destination=destination,
            ),
        )
    )
    product = _finish_with_selected_standalone_event(
        effective="2000-01-01",
        action=StructuralAction.RENUMBER,
        destination=destination,
        range_migration=range_migration,
        unresolved_effect=True,
    ).frozen_product
    account = json.loads(product.output_account.canonical_preimage)
    identity = account["standalone_planning_inputs"]["planning_inputs"][0]["authority_binding"]["selected_operation"][
        "operation_identity"
    ]
    effect_body = identity["occurrence_preimage"]["effect_body"]

    assert identity["occurrence_preimage"]["variant"] == "unresolved"
    assert effect_body["action"] == StructuralAction.RENUMBER.value
    assert effect_body["destination"] is not None
    assert effect_body["range_migration_digest"].startswith("sha256:")
    assert type(verify_timeline_frozen_output(product)) is (TimelineOutputVerificationAgreement)


def test_pass5_replace_effect_body_riders_are_rejected_after_complete_rehash() -> None:
    product = _finish_with_selected_standalone_event(
        effective="2000-01-01",
        unresolved_effect=True,
    ).frozen_product

    def mutate(account: dict[str, Any]) -> None:
        identity = account["standalone_planning_inputs"]["planning_inputs"][0]["authority_binding"][
            "selected_operation"
        ]["operation_identity"]
        effect_body = identity["occurrence_preimage"]["effect_body"]
        effect_body["insert_order"] = "before"
        effect_body["range_migration_digest"] = _ROOT_A
        _rehash_selected_operation_identity_references(account)

    disagreement = _assert_disagreement(
        verify_timeline_frozen_output(_mutated_account_product(product, mutate=mutate)),
        TimelineOutputVerificationDisagreementCode.PLANNING_INPUT,
    )
    assert disagreement.path.endswith(".operation_identity.occurrence_preimage.effect_body.insert_order")


def test_cross_action_effect_body_rider_is_rejected_after_complete_rehash() -> None:
    product = _finish_with_selected_standalone_event(
        effective="2000-01-01",
        unresolved_effect=True,
    ).frozen_product

    def mutate(account: dict[str, Any]) -> None:
        identity = account["standalone_planning_inputs"]["planning_inputs"][0]["authority_binding"][
            "selected_operation"
        ]["operation_identity"]
        identity["occurrence_preimage"]["effect_body"]["insert_order"] = InsertOrder.BEFORE_ANCHOR.value
        _rehash_selected_operation_identity_references(account)

    disagreement = _assert_disagreement(
        verify_timeline_frozen_output(_mutated_account_product(product, mutate=mutate)),
        TimelineOutputVerificationDisagreementCode.PLANNING_INPUT,
    )
    assert disagreement.path.endswith(".operation_identity.occurrence_preimage.effect_body.insert_order")


def test_mutually_inconsistent_renumber_riders_are_rejected_after_complete_rehash() -> None:
    product = _finish_with_selected_standalone_event(
        effective="2000-01-01",
        unresolved_effect=True,
    ).frozen_product

    def mutate(account: dict[str, Any]) -> None:
        identity = account["standalone_planning_inputs"]["planning_inputs"][0]["authority_binding"][
            "selected_operation"
        ]["operation_identity"]
        effect_body = identity["occurrence_preimage"]["effect_body"]
        effect_body["action"] = StructuralAction.RENUMBER.value
        target = effect_body["target"]
        destination = dict(target)
        destination["path"] = [["section", "2"]]
        effect_body["destination"] = destination
        effect_body["range_migration_digest"] = _ROOT_A
        effect_body["text_split_digest"] = _ROOT_B
        _rehash_selected_operation_identity_references(account)

    disagreement = _assert_disagreement(
        verify_timeline_frozen_output(_mutated_account_product(product, mutate=mutate)),
        TimelineOutputVerificationDisagreementCode.PLANNING_INPUT,
    )
    assert disagreement.path.endswith(".operation_identity.occurrence_preimage.effect_body.range_migration_digest")


def test_pass5_present_predecessor_with_blank_identifiers_and_zero_span_is_rejected_after_complete_rehash() -> None:
    product = _finish_with_selected_standalone_event(
        effective="",
    ).frozen_product

    def mutate(account: dict[str, Any]) -> None:
        identity = account["standalone_planning_inputs"]["planning_inputs"][0]["authority_binding"][
            "selected_operation"
        ]["operation_identity"]
        event_scope = account["standalone_planning_inputs"]["temporal_event_population"]["events"][0]["event"]["scope"]
        identity["occurrence_preimage"]["predecessor"] = {
            "source_statute_id": "",
            "target": event_scope["exact_addresses"][0],
            "rule_id": "",
            "source_span": [1, 1],
        }
        _rehash_selected_operation_identity_references(account)

    disagreement = _assert_disagreement(
        verify_timeline_frozen_output(_mutated_account_product(product, mutate=mutate)),
        TimelineOutputVerificationDisagreementCode.PLANNING_INPUT,
    )
    assert disagreement.path.endswith(".operation_identity.occurrence_preimage.predecessor.source_statute_id")


@pytest.mark.parametrize(
    ("source_statute_id", "rule_id", "source_span", "path_suffix"),
    (
        (
            " test/amendment",
            "test.predecessor",
            [0, 1],
            ".predecessor.source_statute_id",
        ),
        (
            "test/amendment ",
            "test.predecessor",
            [0, 1],
            ".predecessor.source_statute_id",
        ),
        (
            "test/amendment",
            " test.predecessor",
            [0, 1],
            ".predecessor.rule_id",
        ),
        (
            "test/amendment",
            "test.predecessor ",
            [0, 1],
            ".predecessor.rule_id",
        ),
        (
            "test/amendment",
            "test.predecessor",
            [-1, 0],
            ".predecessor.source_span[0]",
        ),
        (
            "test/amendment",
            "test.predecessor",
            [1, 1],
            ".predecessor.source_span",
        ),
        (
            "test/amendment",
            "test.predecessor",
            [2, 1],
            ".predecessor.source_span",
        ),
    ),
    ids=(
        "source-leading-space",
        "source-trailing-space",
        "rule-leading-space",
        "rule-trailing-space",
        "negative-start-span",
        "zero-length-span",
        "reversed-span",
    ),
)
def test_predecessor_constraints_reject_whitespace_identifiers_and_invalid_spans(
    source_statute_id: str,
    rule_id: str,
    source_span: list[int],
    path_suffix: str,
) -> None:
    product = _finish_with_selected_standalone_event(
        effective="",
    ).frozen_product

    def mutate(account: dict[str, Any]) -> None:
        identity = account["standalone_planning_inputs"]["planning_inputs"][0]["authority_binding"][
            "selected_operation"
        ]["operation_identity"]
        event_scope = account["standalone_planning_inputs"]["temporal_event_population"]["events"][0]["event"]["scope"]
        identity["occurrence_preimage"]["predecessor"] = {
            "source_statute_id": source_statute_id,
            "target": event_scope["exact_addresses"][0],
            "rule_id": rule_id,
            "source_span": source_span,
        }
        _rehash_selected_operation_identity_references(account)

    disagreement = _assert_disagreement(
        verify_timeline_frozen_output(_mutated_account_product(product, mutate=mutate)),
        TimelineOutputVerificationDisagreementCode.PLANNING_INPUT,
    )
    assert disagreement.path.endswith(f".operation_identity.occurrence_preimage{path_suffix}")


def test_malformed_predecessor_value_is_rejected_after_complete_rehash() -> None:
    product = _finish_with_selected_standalone_event(effective="").frozen_product

    def mutate(account: dict[str, Any]) -> None:
        identity = account["standalone_planning_inputs"]["planning_inputs"][0]["authority_binding"][
            "selected_operation"
        ]["operation_identity"]
        identity["occurrence_preimage"]["predecessor"] = "not-a-predecessor"
        _rehash_selected_operation_identity_references(account)

    disagreement = _assert_disagreement(
        verify_timeline_frozen_output(_mutated_account_product(product, mutate=mutate)),
        TimelineOutputVerificationDisagreementCode.PLANNING_INPUT,
    )
    assert disagreement.path.endswith(".operation_identity.occurrence_preimage.predecessor")


def test_pass4_unresolved_nonnull_occurrence_result_is_a_planning_disagreement() -> None:
    product = _finish_with_selected_standalone_event(effective="").frozen_product

    def mutate(account: dict[str, Any]) -> None:
        identity = account["standalone_planning_inputs"]["planning_inputs"][0]["authority_binding"][
            "selected_operation"
        ]["operation_identity"]
        assert identity["residual_codes"] == ["occurrence_effect_moment_missing"]
        identity["occurrence_id"] = _ROOT_C
        _rehash_selected_operation_identity_references(account)

    disagreement = _assert_disagreement(
        verify_timeline_frozen_output(_mutated_account_product(product, mutate=mutate)),
        TimelineOutputVerificationDisagreementCode.PLANNING_INPUT,
    )
    assert disagreement.path.endswith(".operation_identity.occurrence_id")


def test_resolved_wrong_occurrence_result_is_a_planning_disagreement() -> None:
    product = _finish_with_selected_standalone_event(effective="2000-01-01").frozen_product

    def mutate(account: dict[str, Any]) -> None:
        identity = account["standalone_planning_inputs"]["planning_inputs"][0]["authority_binding"][
            "selected_operation"
        ]["operation_identity"]
        assert identity["occurrence_preimage"]["variant"] == "resolved"
        identity["occurrence_id"] = _ROOT_C
        _rehash_selected_operation_identity_references(account)

    disagreement = _assert_disagreement(
        verify_timeline_frozen_output(_mutated_account_product(product, mutate=mutate)),
        TimelineOutputVerificationDisagreementCode.PLANNING_INPUT,
    )
    assert disagreement.path.endswith(".operation_identity.occurrence_id")


@pytest.mark.parametrize(
    "residual_codes",
    [
        [],
        [
            "occurrence_effect_moment_missing",
            "occurrence_source_anchor_missing",
        ],
    ],
)
def test_unresolved_residual_population_must_equal_derived_blockers(
    residual_codes: list[str],
) -> None:
    product = _finish_with_selected_standalone_event(effective="").frozen_product

    def mutate(account: dict[str, Any]) -> None:
        identity = account["standalone_planning_inputs"]["planning_inputs"][0]["authority_binding"][
            "selected_operation"
        ]["operation_identity"]
        identity["residual_codes"] = residual_codes
        _rehash_selected_operation_identity_references(account)

    disagreement = _assert_disagreement(
        verify_timeline_frozen_output(_mutated_account_product(product, mutate=mutate)),
        TimelineOutputVerificationDisagreementCode.PLANNING_INPUT,
    )
    assert disagreement.path.endswith(".operation_identity.residual_codes")


def test_occurrence_preimage_extra_member_is_a_planning_disagreement() -> None:
    product = _finish_with_selected_standalone_event(effective="").frozen_product

    def mutate(account: dict[str, Any]) -> None:
        preimage = account["standalone_planning_inputs"]["planning_inputs"][0]["authority_binding"][
            "selected_operation"
        ]["operation_identity"]["occurrence_preimage"]
        preimage["unowned_member"] = "synthetic"
        _rehash_selected_operation_identity_references(account)

    disagreement = _assert_disagreement(
        verify_timeline_frozen_output(_mutated_account_product(product, mutate=mutate)),
        TimelineOutputVerificationDisagreementCode.PLANNING_INPUT,
    )
    assert disagreement.path.endswith(".operation_identity.occurrence_preimage")


@pytest.mark.parametrize("member", ["predecessor", "derivation"])
def test_occurrence_optional_mapping_extra_member_is_a_planning_disagreement(
    member: str,
) -> None:
    product = _finish_with_selected_standalone_event(effective="").frozen_product

    def mutate(account: dict[str, Any]) -> None:
        preimage = account["standalone_planning_inputs"]["planning_inputs"][0]["authority_binding"][
            "selected_operation"
        ]["operation_identity"]["occurrence_preimage"]
        if member == "predecessor":
            event_scope = account["standalone_planning_inputs"]["temporal_event_population"]["events"][0]["event"][
                "scope"
            ]
            preimage[member] = {
                "source_statute_id": "test/amendment",
                "target": event_scope["exact_addresses"][0],
                "rule_id": "test.predecessor",
                "source_span": [0, 1],
                "unowned_member": "synthetic",
            }
        else:
            preimage[member] = {
                "relation_kind": "derived_from_admitted_parent_occurrence",
                "parent_admitted_occurrence_root": _ROOT_A,
                "unowned_member": "synthetic",
            }
        _rehash_selected_operation_identity_references(account)

    disagreement = _assert_disagreement(
        verify_timeline_frozen_output(_mutated_account_product(product, mutate=mutate)),
        TimelineOutputVerificationDisagreementCode.PLANNING_INPUT,
    )
    assert disagreement.path.endswith(f".operation_identity.occurrence_preimage.{member}")


def test_occurrence_derivation_must_rejoin_a_declared_parent() -> None:
    product = _finish_with_selected_standalone_event(effective="").frozen_product

    def mutate(account: dict[str, Any]) -> None:
        preimage = account["standalone_planning_inputs"]["planning_inputs"][0]["authority_binding"][
            "selected_operation"
        ]["operation_identity"]["occurrence_preimage"]
        preimage["derivation"] = {
            "relation_kind": "derived_from_admitted_parent_occurrence",
            "parent_admitted_occurrence_root": _ROOT_C,
        }
        _rehash_selected_operation_identity_references(account)

    disagreement = _assert_disagreement(
        verify_timeline_frozen_output(_mutated_account_product(product, mutate=mutate)),
        TimelineOutputVerificationDisagreementCode.PLANNING_INPUT,
    )
    assert disagreement.path.endswith(".operation_identity.occurrence_preimage.derivation")


def test_scalar_string_admission_is_shared_by_producer_and_verifier() -> None:
    surrogate_version = replace(
        _version(),
        source=OperationSource(statute_id="\ud83d\ude00"),
    )
    with pytest.raises(CanonicalJsonError, match="surrogate code point"):
        _finish_one(surrogate_version)

    astral_version = replace(
        _version(),
        source=OperationSource(statute_id="😀"),
    )
    product = _finish_one(astral_version)
    assert type(verify_timeline_frozen_output(product)) is (TimelineOutputVerificationAgreement)
    legacy_escaped = product.serving_value_map_projection.replace(
        "😀".encode(),
        b"\\ud83d\\ude00",
    )
    assert legacy_escaped != product.serving_value_map_projection
    disagreement = _assert_disagreement(
        verify_timeline_frozen_output(_product_with_serving_preimage(product, preimage=legacy_escaped)),
        TimelineOutputVerificationDisagreementCode.CANONICAL_ENCODING,
    )
    assert disagreement.path == "serving_value_map_projection"


@pytest.mark.parametrize(
    "mutate",
    [
        lambda version: version.__setitem__("variant_kind", "outside-variant"),
        lambda version: version.__setitem__("snapshot_ownership", "outside-ownership"),
        lambda version: version["replay_origin"].__setitem__("action", "outside-action"),
    ],
    ids=("variant-kind", "snapshot-ownership", "replay-action"),
)
def test_final_version_closed_vocabularies_reject_hash_consistent_outside_values(
    mutate: Any,
) -> None:
    forged = _mutated_final_version_product(_finish_one(), mutate=mutate)

    _assert_disagreement(
        verify_timeline_frozen_output(forged),
        TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
    )


@pytest.mark.parametrize("field", ["authority_layer", "legal_status"])
def test_final_version_source_vocabularies_are_closed(field: str) -> None:
    product = _finish_one(
        replace(
            _version(),
            source=OperationSource(statute_id="fixture/source"),
        )
    )
    forged = _mutated_final_version_product(
        product,
        mutate=lambda version: version["source"].__setitem__(field, "outside-source-value"),
    )

    _assert_disagreement(
        verify_timeline_frozen_output(forged),
        TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
    )


def test_address_facet_discriminator_is_closed() -> None:
    product = _finish_one()
    serving = json.loads(product.serving_value_map_projection)
    serving["timelines"][0]["address"]["special"] = "outside-facet"

    _assert_disagreement(
        verify_timeline_frozen_output(
            _product_with_serving_preimage(
                product,
                preimage=_canonical_bytes(serving),
            )
        ),
        TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES,
    )


def test_producer_built_empty_facet_address_is_accepted() -> None:
    address = LegalAddress(
        path=(("section", "1"),),
        special=FacetKind.NONE,
    )
    product = _finish_one(address=address)
    serving = json.loads(product.serving_value_map_projection)

    assert serving["timelines"][0]["address"]["special"] == ""
    assert type(verify_timeline_frozen_output(product)) is (TimelineOutputVerificationAgreement)


@pytest.mark.parametrize(
    ("mutant", "path_suffix"),
    (
        ("empty-root", ".root"),
        ("empty-path-kind", ".path[0].kind"),
        ("zero-ordinal-value", ".ordinals[0].ordinal"),
        ("out-of-range-ordinal-index", ".ordinals[0]"),
        ("repeated-ordinal-index", ".ordinals[1]"),
    ),
    ids=(
        "empty-root",
        "empty-path-kind",
        "zero-ordinal-value",
        "out-of-range-ordinal-index",
        "repeated-ordinal-index",
    ),
)
def test_address_constraints_reject_complete_account_rehash(
    mutant: str,
    path_suffix: str,
) -> None:
    product = _finish_one()

    def mutate(address: dict[str, Any]) -> None:
        if mutant == "empty-root":
            address["root"] = ""
        elif mutant == "empty-path-kind":
            address["path"][0][0] = ""
        elif mutant == "zero-ordinal-value":
            address["ordinals"] = [[0, 0]]
        elif mutant == "out-of-range-ordinal-index":
            address["ordinals"] = [[1, 1]]
        else:
            address["ordinals"] = [[0, 1], [0, 2]]

    disagreement = _assert_disagreement(
        verify_timeline_frozen_output(_mutated_output_address_product(product, mutate=mutate)),
        TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES,
    )
    assert disagreement.path == ("root_inventory.value_map.canonical_preimage.timelines[0].address" + path_suffix)


def test_structural_identity_token_is_recomputed_after_complete_rehash() -> None:
    product = _finish_one(version=_version_with_replay_origin())

    forged = _mutated_final_version_product(
        product,
        mutate=lambda version: version["replay_origin"]["original_target"].__setitem__(
            "identity_token", "not-the-address"
        ),
    )
    disagreement = _assert_disagreement(
        verify_timeline_frozen_output(forged),
        TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES,
    )
    assert disagreement.path == (
        "serving_value_map_projection.timelines[0].versions[0].replay_origin.original_target.identity_token"
    )


def test_chronological_subject_must_rejoin_declared_population() -> None:
    product = _finish_chronological_reseal()

    def mutate(account: dict[str, Any]) -> None:
        account["transformations"]["transformations"][0]["writer_subject"] = {}
        account["writer_coordinate_receipts"]["receipts"][0]["transformation"]["writer_subject"] = {}

    _assert_disagreement(
        verify_timeline_frozen_output(_mutated_account_product(product, mutate=mutate)),
        TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
    )


def test_enrichment_creator_must_rejoin_owner_and_edge() -> None:
    product = _finish_with_accepted_standalone_event((0, 1)).frozen_product

    def mutate(account: dict[str, Any]) -> None:
        selected = account["transformations"]["transformations"][0]
        successor_id = selected["successor_output_occurrence_id"]
        selected["creator_producer_root"] = _ROOT_C
        for receipt in account["writer_coordinate_receipts"]["receipts"]:
            transformation = receipt["transformation"]
            if transformation["successor_output_occurrence_id"] == successor_id:
                transformation["creator_producer_root"] = _ROOT_C
        for terminal in account["standalone_event_terminals"]["terminals"]:
            for receipt in terminal["transformation_receipts"]:
                transformation = receipt["transformation"]
                if transformation["successor_output_occurrence_id"] == successor_id:
                    transformation["creator_producer_root"] = _ROOT_C
        account["transformations"]["transformations"].sort(key=_canonical_bytes)
        account["writer_coordinate_receipts"]["receipts"].sort(key=_canonical_bytes)

    _assert_disagreement(
        verify_timeline_frozen_output(_mutated_account_product(product, mutate=mutate)),
        TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
    )


def test_standalone_address_outcomes_are_consumed_by_exact_address() -> None:
    product = _finish_with_accepted_standalone_event((0, 1)).frozen_product

    def mutate(account: dict[str, Any]) -> None:
        outcomes = account["standalone_event_terminals"]["terminals"][0]["planning_outcome"]["address_outcomes"]
        outcomes[0]["write_count"] = 2
        outcomes[1] = {
            "variant": "StandaloneEventAddressNoWrite",
            "address": outcomes[1]["address"],
            "reason": "no_state_change",
        }

    _assert_disagreement(
        verify_timeline_frozen_output(_mutated_account_product(product, mutate=mutate)),
        TimelineOutputVerificationDisagreementCode.RESIDUAL_ACCOUNTING,
    )


def test_terminal_writer_receipt_address_copy_uses_canonical_recognizer() -> None:
    product = _finish_with_accepted_standalone_event((0, 1)).frozen_product

    def mutate(account: dict[str, Any]) -> None:
        address = account["standalone_event_terminals"]["terminals"][0]["transformation_receipts"][0]["transformation"][
            "address"
        ]
        address["root"] = ""

    disagreement = _assert_disagreement(
        verify_timeline_frozen_output(_mutated_account_product(product, mutate=mutate)),
        TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES,
    )
    assert disagreement.path == (
        "account.standalone_event_terminals.terminals[0].transformation_receipts[0].transformation.address.root"
    )


def test_standalone_write_role_rejoins_snapshot_and_produced_occurrence() -> None:
    product = _finish_with_accepted_standalone_event((0, 1)).frozen_product

    def mutate(account: dict[str, Any]) -> None:
        write = account["standalone_event_terminals"]["terminals"][0]["planning_outcome"]["writes"][0]
        write["output_role"] = (
            "operation_primary" if write["output_role"] != "operation_primary" else "base_structural_seed"
        )

    _assert_disagreement(
        verify_timeline_frozen_output(_mutated_account_product(product, mutate=mutate)),
        TimelineOutputVerificationDisagreementCode.RESIDUAL_ACCOUNTING,
    )


def test_forged_produced_row_root_is_rejected_after_downstream_propagation() -> None:
    product = _finish_one()

    def mutate(account: dict[str, Any]) -> None:
        (row,) = account["produced_outputs"]["rows"]
        row["row_root"] = _ROOT_C
        account["produced_outputs"]["population_root"] = _root(
            {
                "schema": "timeline.produced_version_population.internal.v3",
                "row_roots": [_ROOT_C],
            }
        )
        (join,) = account["production_joins"]["joins"]
        join["produced_rows"][0]["row_root"] = _ROOT_C
        _recompute_production_join_roots(account)
        (receipt,) = account["reconciliation_receipts"]["receipts"]
        receipt["produced_row_root"] = _ROOT_C
        _recompute_reconciliation_roots(account)

    disagreement = _assert_disagreement(
        verify_timeline_frozen_output(_mutated_account_product(product, mutate=mutate)),
        TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
    )
    assert disagreement.path.endswith(".row_root")


def test_one_produced_row_cannot_be_reused_by_two_placements() -> None:
    product = _finish_with_accepted_standalone_event((0, 1)).frozen_product

    def mutate(account: dict[str, Any]) -> None:
        first, second = account["reconciliation_receipts"]["receipts"]
        second["produced_row_identity"] = first["produced_row_identity"]
        second["produced_row_root"] = first["produced_row_root"]
        _recompute_reconciliation_roots(account)

    _assert_disagreement(
        verify_timeline_frozen_output(_mutated_account_product(product, mutate=mutate)),
        TimelineOutputVerificationDisagreementCode.RECONCILIATION,
    )


@pytest.mark.parametrize("cycle", (True, False), ids=("reverse_cycle", "skipped_link"))
def test_enrichment_edges_must_form_complete_single_use_chains(cycle: bool) -> None:
    product = _finish_with_accepted_standalone_event((0, 1)).frozen_product

    def mutate(account: dict[str, Any]) -> None:
        _add_enrichment_edge(account, cycle=cycle)

    _assert_disagreement(
        verify_timeline_frozen_output(_mutated_account_product(product, mutate=mutate)),
        TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
    )


def test_reversed_chronological_after_pairs_are_rejected_as_a_sequence() -> None:
    product = _finish_chronological_reseal()

    def mutate(account: dict[str, Any]) -> None:
        (transformation,) = account["transformations"]["transformations"]
        (writer_receipt,) = account["writer_coordinate_receipts"]["receipts"]
        for row in (transformation, writer_receipt["transformation"]):
            row["after_output_occurrence_ids"].reverse()
            row["after_version_commitments"].reverse()

    _assert_disagreement(
        verify_timeline_frozen_output(_mutated_account_product(product, mutate=mutate)),
        TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
    )


def test_empty_request_and_semantic_detail_are_typed_disagreements() -> None:
    product = _finish_with_accepted_standalone_event((0, 1)).frozen_product

    def mutate(account: dict[str, Any]) -> None:
        (terminal,) = account["standalone_event_terminals"]["terminals"]
        finding = _malformed_semantic_detail_finding()
        terminal["planning_outcome"]["request"] = {}
        terminal["planning_outcome"]["diagnostics"] = [finding]
        account["residual_commitments"]["findings"] = [finding]
        account["coverage"]["residual_finding_count"] = 1

    _assert_disagreement(
        verify_timeline_frozen_output(_mutated_account_product(product, mutate=mutate)),
        TimelineOutputVerificationDisagreementCode.RESIDUAL_ACCOUNTING,
    )


def test_live_residual_constructor_replacement_cannot_validate_empty_detail(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.core.timeline_results as results_module

    product = _finish_with_accepted_standalone_event((0, 1)).frozen_product

    class ReplacementIssue:
        pass

    monkeypatch.setattr(results_module, "TimelineIssue", ReplacementIssue)

    def mutate(account: dict[str, Any]) -> None:
        (terminal,) = account["standalone_event_terminals"]["terminals"]
        finding = _malformed_semantic_detail_finding()
        terminal["planning_outcome"]["diagnostics"] = [finding]
        account["residual_commitments"]["findings"] = [finding]
        account["coverage"]["residual_finding_count"] = 1

    disagreement = _assert_disagreement(
        verify_timeline_frozen_output(_mutated_account_product(product, mutate=mutate)),
        TimelineOutputVerificationDisagreementCode.RESIDUAL_ACCOUNTING,
    )
    assert disagreement.path.endswith(".semantic_detail")


def test_empty_value_mapping_is_a_typed_disagreement() -> None:
    product = _finish_one()
    empty_preimage = _canonical_bytes({})

    _assert_disagreement(
        verify_timeline_frozen_output(
            _product_with_value_preimage(
                product,
                preimage=empty_preimage,
                baseline_root=_root({}),
            )
        ),
        TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES,
    )


def test_oversized_json_integer_is_a_typed_disagreement() -> None:
    product = _finish_one()
    oversized = b'{"schema":' + (b"9" * 5000) + b"}"

    _assert_disagreement(
        verify_timeline_frozen_output(
            _product_with_value_preimage(
                product,
                preimage=oversized,
                baseline_root=_ROOT_C,
            )
        ),
        TimelineOutputVerificationDisagreementCode.CANONICAL_ENCODING,
    )


def test_producer_function_code_mutation_does_not_mutate_verifier_copy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.core.timeline_occurrence as occurrence_module

    product = _finish_one()
    producer_function = occurrence_module._timeline_output_account_root
    original_code = producer_function.__code__
    monkeypatch.setattr(
        occurrence_module,
        "_PRODUCER_MUTANT_ROOT",
        _ROOT_C,
        raising=False,
    )

    def replacement(_preimage: bytes) -> str:
        return _PRODUCER_MUTANT_ROOT

    monkeypatch.setattr(producer_function, "__code__", replacement.__code__)

    assert producer_function(product.output_account.canonical_preimage) == _ROOT_C
    forged = _product_with_account_baseline(
        product,
        producer_function(product.output_account.canonical_preimage),
    )
    _assert_disagreement(
        verify_timeline_frozen_output(forged),
        TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH,
    )
    monkeypatch.setattr(producer_function, "__code__", original_code)


def test_producer_function_default_mutation_is_a_typed_disagreement(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.core.timeline_occurrence as occurrence_module

    product = _finish_one()
    producer_function = occurrence_module._timeline_output_account_root
    original_defaults = producer_function.__defaults__

    def replacement_root(**_arguments: Any) -> str:
        return _ROOT_C

    monkeypatch.setattr(
        producer_function,
        "__defaults__",
        (
            replacement_root,
            "timeline.output_account_root.internal.v7",
            "timeline.output_account.complete_declared_output_account.v7",
        ),
    )

    producer_root = producer_function(product.output_account.canonical_preimage)
    assert producer_root == _ROOT_C
    _assert_disagreement(
        verify_timeline_frozen_output(_product_with_account_baseline(product, producer_root)),
        TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH,
    )
    monkeypatch.setattr(producer_function, "__defaults__", original_defaults)


def test_producer_function_keyword_default_mutation_is_a_typed_disagreement(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.core.timeline_occurrence as occurrence_module

    product = _finish_one()
    transitive_root = occurrence_module._timeline_root_from_canonical_preimage
    original_keyword_defaults = transitive_root.__kwdefaults__

    def replacement_hash(_primitive: Any) -> str:
        return _ROOT_C

    assert original_keyword_defaults is not None
    mutated_keyword_defaults = dict(original_keyword_defaults)
    mutated_keyword_defaults["_identity_hash"] = replacement_hash
    monkeypatch.setattr(
        transitive_root,
        "__kwdefaults__",
        mutated_keyword_defaults,
    )

    producer_root = occurrence_module._timeline_output_account_root(product.output_account.canonical_preimage)
    assert producer_root == _ROOT_C
    _assert_disagreement(
        verify_timeline_frozen_output(_product_with_account_baseline(product, producer_root)),
        TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH,
    )
    monkeypatch.setattr(
        transitive_root,
        "__kwdefaults__",
        original_keyword_defaults,
    )


def test_producer_mutable_closure_cache_mutation_is_a_typed_disagreement(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.core.timeline_occurrence as occurrence_module

    product = _finish_one()
    transitive_root = occurrence_module._timeline_root_from_canonical_preimage
    original_keyword_defaults = transitive_root.__kwdefaults__
    closure_cache = {"root": _ROOT_C}

    def cached_hash(_primitive: Any) -> str:
        return closure_cache["root"]

    assert cached_hash.__closure__ is not None
    assert original_keyword_defaults is not None
    mutated_keyword_defaults = dict(original_keyword_defaults)
    mutated_keyword_defaults["_identity_hash"] = cached_hash
    monkeypatch.setattr(
        transitive_root,
        "__kwdefaults__",
        mutated_keyword_defaults,
    )
    producer_root = occurrence_module._timeline_output_account_root(product.output_account.canonical_preimage)
    closure_cache["root"] = _ROOT_B
    assert occurrence_module._timeline_output_account_root(product.output_account.canonical_preimage) == _ROOT_B

    _assert_disagreement(
        verify_timeline_frozen_output(_product_with_account_baseline(product, producer_root)),
        TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH,
    )
    monkeypatch.setattr(
        transitive_root,
        "__kwdefaults__",
        original_keyword_defaults,
    )


def _history_operation(
    *,
    op_id: str,
    sequence: int,
    target: LegalAddress,
    rule_id: str,
    amendment_id: str = "2005/937",
    source_anchor: SourceAnchor | None = None,
) -> LegalOperation:
    return LegalOperation(
        op_id=op_id,
        sequence=sequence,
        action=StructuralAction.REPEAL,
        target=target,
        source=OperationSource(
            statute_id=amendment_id,
            enacted="2005-10-01",
            effective="2005-11-01",
            raw_text="one exact repeated-looking repeal clause",
            source_anchor=source_anchor,
        ),
        provenance_tags=(f"recognizer:{rule_id}",),
        group_id="synthetic-history-effect",
        witness_rule_id=rule_id,
        parse_witness=ParseWitness(
            rule_id=rule_id,
            source_span=(sequence, sequence + 1),
        ),
        raw_text=f"surface witness for {rule_id}",
        snapshot_ownership="unresolved",
    )


def _history_base(*labels: str) -> IRStatute:
    return IRStatute(
        statute_id="1982/710",
        title="History liveness",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="3",
                    children=tuple(IRNode(kind=IRNodeKind.SECTION, label=label, text="old") for label in labels),
                ),
            ),
        ),
    )


def test_nearest_valid_repeated_looking_population_compiles() -> None:
    targets = (
        LegalAddress(path=(("chapter", "3"), ("section", "27a"))),
        LegalAddress(path=(("chapter", "3"), ("section", "27b"))),
    )
    operations = tuple(
        _history_operation(
            op_id=f"distinct-{index}",
            sequence=17 + index,
            target=target,
            rule_id="fi.repeal_vts_voimaantulo",
        )
        for index, target in enumerate(targets)
    )

    compiled = compile_timelines_ex(_history_base("27a", "27b"), list(operations))

    assert all(target in compiled.timelines for target in targets)
    assert type(compiled.output_verification_agreement) is (
        TimelineOutputVerificationAgreement
    )


def test_checker_accepts_canonical_empty_tombstone_content_root() -> None:
    product = _finish_one(
        ProvisionVersion(
            effective="2005-11-01",
            enacted="2005-10-01",
            content=None,
            content_hash="",
        )
    )
    serving = json.loads(product.serving_value_map_projection)

    assert serving["timelines"][0]["versions"][0]["content_root"] == ""
    assert serving["timelines"][0]["versions"][0]["content"] is None
    assert type(verify_timeline_frozen_output(product)) is (
        TimelineOutputVerificationAgreement
    )


def test_checker_refuses_root_coherent_zero_content_root() -> None:
    """Detached content must reconstruct content_root; format-valid zeros do not."""

    product = _finish_one()
    forged = _mutated_final_version_product(
        product,
        mutate=lambda version: version.__setitem__("content_root", "0" * 64),
    )
    disagreement = _assert_disagreement(
        verify_timeline_frozen_output(forged),
        TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH,
    )
    assert disagreement.path.endswith(".content_root")


def test_checker_agrees_when_detached_content_matches_content_root() -> None:
    product = _finish_one()
    replacement_text = "matching-content"
    replacement_digest = hashlib.sha256(
        replacement_text.encode("utf-8")
    ).hexdigest()

    def mutate(version: dict[str, Any]) -> None:
        version["content"] = {
            "kind": "section",
            "label": "1",
            "text": replacement_text,
            "attrs": {},
            "children": [],
        }
        version["content_root"] = replacement_digest

    forged = _mutated_final_version_product(product, mutate=mutate)
    assert type(verify_timeline_frozen_output(forged)) is (
        TimelineOutputVerificationAgreement
    )


def test_checker_refuses_detached_content_that_does_not_match_content_root() -> None:
    product = _finish_one()

    def mutate(version: dict[str, Any]) -> None:
        content = version["content"]
        assert type(content) is dict
        content["text"] = "mutated-without-digest"

    forged = _mutated_final_version_product(product, mutate=mutate)
    disagreement = _assert_disagreement(
        verify_timeline_frozen_output(forged),
        TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH,
    )
    assert disagreement.path.endswith(".content_root")


def test_checker_refuses_intrinsic_version_without_detached_content() -> None:
    product = _finish_one()
    forged = _mutated_final_version_product(
        product,
        mutate=lambda version: version.__delitem__("content"),
    )
    disagreement = _assert_disagreement(
        verify_timeline_frozen_output(forged),
        TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES,
    )
    assert disagreement.path.endswith("timelines[0].versions[0]")


def test_one_occurrence_pair_coalesces_and_unproven_occurrence_pair_collides() -> None:
    target = LegalAddress(path=(("chapter", "3"), ("section", "27a")))
    quoted = b"one exact repeated-looking repeal clause"
    anchor = SourceAnchor(
        source_artifact_id="2005/937",
        byte_offset=64,
        byte_len=len(quoted),
        quote_hash="sha256:" + hashlib.sha256(quoted).hexdigest(),
    )
    retained = _history_operation(
        op_id="retained-vts",
        sequence=17,
        target=target,
        rule_id="fi.repeal_vts_voimaantulo",
        source_anchor=anchor,
    )
    duplicate = _history_operation(
        op_id="coalesced-uncovered",
        sequence=91,
        target=target,
        rule_id="fi.recovery.uncovered_kumotaan",
        source_anchor=anchor,
    )
    unanchored_retained = _history_operation(
        op_id="retained-vts",
        sequence=17,
        target=target,
        rule_id="fi.repeal_vts_voimaantulo",
    )
    unanchored_duplicate = _history_operation(
        op_id="coalesced-uncovered",
        sequence=91,
        target=target,
        rule_id="fi.recovery.uncovered_kumotaan",
    )

    admitted = coalesce_final_timeline_history_candidates(
        (duplicate, retained),
        parent_statute_id="1963/473",
        amendment_id="2005/937",
    )
    refused = coalesce_final_timeline_history_candidates(
        (unanchored_retained, unanchored_duplicate),
        parent_statute_id="1982/710",
        amendment_id="2005/937",
    )

    assert admitted.candidates == (retained,)
    assert len(admitted.recognizer_accounts) == 1
    compile_timelines_ex(_history_base("27a"), list(admitted.candidates))
    assert refused.candidates == (unanchored_retained, unanchored_duplicate)
    with pytest.raises(TimelineProducerIdentityCollisionError):
        compile_timelines_ex(_history_base("27a"), list(refused.candidates))


def test_position_only_disambiguation_mutant_is_rejected() -> None:
    target = LegalAddress(path=(("chapter", "3"), ("section", "27a")))
    first = _history_operation(
        op_id="position-first",
        sequence=1,
        target=target,
        rule_id="fi.repeal_vts_voimaantulo",
    )
    second = _history_operation(
        op_id="position-second",
        sequence=900,
        target=target,
        rule_id="fi.repeal_vts_voimaantulo",
    )
    assert project_operation_identity(first).effect_id == project_operation_identity(second).effect_id

    with pytest.raises(TimelineProducerIdentityCollisionError):
        compile_timelines_ex(_history_base("27a"), [first, second])


def test_coalescence_account_rejects_a_dropped_input() -> None:
    target = LegalAddress(path=(("chapter", "3"), ("section", "27a")))
    retained = _history_operation(
        op_id="conservation-retained",
        sequence=17,
        target=target,
        rule_id="fi.repeal_vts_voimaantulo",
    )
    duplicate = _history_operation(
        op_id="conservation-duplicate",
        sequence=91,
        target=target,
        rule_id="fi.recovery.uncovered_kumotaan",
    )
    retained_emission = _timeline_history_emission(retained)
    duplicate_emission = _timeline_history_emission(duplicate)
    assert retained_emission is not None and duplicate_emission is not None
    subject = FinlandTimelineHistoryCoalescenceSubject(
        parent_statute_id="1982/710",
        amendment_id="2005/937",
        action=StructuralAction.REPEAL,
        target=target,
        retained_recognizer_rule_id="fi.repeal_vts_voimaantulo",
        coalesced_recognizer_rule_id="fi.recovery.uncovered_kumotaan",
    )
    fact = FinlandTimelineHistoryEffectFact(
        effect_id=retained_emission.effect_id,
        action=StructuralAction.REPEAL,
        target=target,
        retained_snapshot_ownership="unresolved",
    )

    with pytest.raises(
        TypeError,
        match="must conserve exactly one coalesced emission",
    ):
        FinlandTimelineHistoryRecognizerCoalescenceAccount(
            subject=subject,
            fact=fact,
            retained_emission=retained_emission,
            coalesced_emissions=(),
        )


def test_checker_public_boundary_has_no_callback_or_repair_parameters() -> None:
    import ast
    import inspect
    from pathlib import Path
    import lawvm.core.timeline_output_verification as verifier_module

    signature = inspect.signature(verify_timeline_frozen_output)
    module_path = inspect.getsourcefile(verifier_module)
    assert module_path is not None
    tree = ast.parse(Path(module_path).read_text(encoding="utf-8"))
    imported_modules = {
        node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.module is not None
    }

    assert tuple(signature.parameters) == ("product",)
    assert signature.return_annotation is not inspect.Signature.empty
    assert "lawvm.core.timeline_occurrence" not in imported_modules


def test_raw_compile_serves_only_a_positively_verified_frozen_product() -> None:
    compiled = compile_timelines_ex(_history_base("27a"), [])
    product = compiled.frozen_output_product
    agreement = compiled.output_verification_agreement

    assert type(product) is TimelineFrozenOutputProduct
    assert type(agreement) is TimelineOutputVerificationAgreement
    assert agreement.value_map_root == product.root_inventory.value_map.baseline_root
    assert agreement.occurrence_mapping_root == product.root_inventory.occurrence_mapping.baseline_root
    assert agreement.output_account_root == product.root_inventory.output_account.baseline_root


def test_raw_compile_refuses_to_serve_a_checker_disagreement(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.core.timeline as timeline_module

    disagreement = TimelineOutputVerificationDisagreement(
        code=TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH,
        path="root_inventory.output_account",
        detail="production-path disagreement witness",
    )
    monkeypatch.setattr(
        timeline_module,
        "verify_timeline_frozen_output",
        lambda _product: disagreement,
    )

    with pytest.raises(TimelineOutputVerificationRefusal) as exc_info:
        compile_timelines_ex(_history_base("27a"), [])

    assert exc_info.value.disagreement is disagreement
