"""Occurrence-coordinate identity for timeline input populations."""

import copy
import json
import os
import pickle
from collections.abc import Callable, Mapping
from dataclasses import replace
from typing import Literal, Any, Never, cast

import pytest

from lawvm.core.ir import LegalAddress, ProvisionTimeline, ProvisionVersion
from lawvm.core.timeline_occurrence import (
    TimelineSnapshotOwnership,
    classify_timeline_snapshot_ownership,
    name_timeline_snapshot_ownership,
    TimelineBindingSeedInput,
    TimelineBindingWorkAccount,
    TimelineBindingWorkDisposition,
    TimelineBindingWorkItem,
    TimelineInputOccurrenceRef,
    TimelineInputPopulationKind,
    TimelineBoundVersionSeedAccount,
    TimelineTargetBindingAccount,
    TimelineTargetBindingDisposition,
    TimelineTargetBindingMethod,
    TimelineVersionDescendantPolicy,
    TimelineVersionExecutionAccount,
    TimelineVersionExecutionDisposition,
    TimelineVersionIndexAccount,
    TimelineVersionIndexDisposition,
    TimelineVersionSeedDisposition,
    TimelineHistoryCandidateOccurrence,
    TimelineHistoryOccurrenceReceipt,
    TimelineHistoryOriginKind,
    TimelineCompleteVersionIndexAccount,
    TimelineVersionIndexFinalization,
    assemble_timeline_version_execution_account,
    assemble_timeline_version_index,
    assign_timeline_input_occurrence_refs,
    bind_timeline_binding_work_account,
    bind_timeline_input_occurrence,
    bind_timeline_named_source_target,
    consume_timeline_binding_seed_input,
    execute_timeline_bound_version_seed,
    _timeline_complete_version_index_account_root,
    seed_timeline_target_binding_account,
    unique_timeline_input_occurrence_ref,
)
from lawvm.core.timeline_plan import (
    TimelineHistoryOrderPolicy,
    TimelinePlanOperationIdentity,
)
from lawvm.core.timeline_results import (
    TimelineContributionPolicy,
)
from lawvm.core.timeline_selection import TimelinePitPhaseOrderEvaluation
from lawvm.core.timeline import TimelineCompilePhaseOrderEvaluation

_ROOT_A = "sha256:" + ("ab" * 32)
_ROOT_B = "sha256:" + ("cd" * 32)


def _complete_index_root(
    account: TimelineCompleteVersionIndexAccount,
    _resolve_root: Callable[[TimelineCompleteVersionIndexAccount], str] = (
        _timeline_complete_version_index_account_root
    ),
) -> str:
    return _resolve_root(account)


def _require_produced_version_ledger(compiled: object):
    from lawvm.core.timeline_occurrence import TimelineProducedVersionLedger

    ledger = getattr(compiled, "produced_version_ledger", None)
    if type(ledger) is not TimelineProducedVersionLedger:
        raise AssertionError("compile result must carry a produced-version ledger")
    return ledger


def _synthetic_produced_ledger_for_map(
    timelines: Mapping[LegalAddress, ProvisionTimeline],
):
    from dataclasses import replace as dc_replace

    from lawvm.core.timeline_occurrence import (
        BaseVersionProducer,
        TimelineProducedVersionJoinPopulations,
        TimelineProducedVersionOutputRole,
        TimelineProducedVersionPopulation,
        TimelineProducedVersionRow,
        TimelineVersionProductionJoin,
        _MapVersionSlot,
        _build_reconciliation_receipts,
        _closed_output_subject_for_producer,
        _compute_output_key,
        _compute_row_identity,
        _compute_row_root,
        _production_join_root,
    )
    from lawvm.substrate.canonical_json import semantic_hash

    rows: list[TimelineProducedVersionRow] = []
    slots: dict[LegalAddress, list[_MapVersionSlot]] = {}
    handle = 0
    for address, timeline in timelines.items():
        address_slots: list[_MapVersionSlot] = []
        for version in timeline.versions:
            root = semantic_hash(
                {
                    "synthetic": True,
                    "address": str(address),
                    "sequence": handle,
                }
            )
            producer = BaseVersionProducer(
                input_occurrence_ref=TimelineInputOccurrenceRef(
                    input_account_root=root,
                    population_kind=TimelineInputPopulationKind.OPERATION_ROW,
                    occurrence_coordinate=handle,
                ),
                base_occurrence_root=root,
                terminal_receipt_root=root,
                seed_kind=(
                    "title_or_facet"
                    if address.special is not None
                    else "structural"
                ),
            )
            output_role = (
                TimelineProducedVersionOutputRole.BASE_TITLE_OR_FACET_SEED
                if address.special is not None
                else TimelineProducedVersionOutputRole.BASE_STRUCTURAL_SEED
            )
            subject = _closed_output_subject_for_producer(
                output_role=output_role,
                address=address,
                producer=producer,
            )
            output_key = _compute_output_key(
                producer=producer,
                output_role=output_role,
                output_subject=subject,
                address=address,
                final_version=version,
            )
            row_identity = _compute_row_identity(output_key=output_key)
            rows.append(
                TimelineProducedVersionRow(
                    producer=producer,
                    output_role=output_role,
                    output_subject=subject,
                    output_key=output_key,
                    address=address,
                    initial_version=version,
                    final_version=version,
                    row_identity=row_identity,
                    row_root=_compute_row_root(
                        row_identity=row_identity,
                        output_key=output_key,
                        producer=producer,
                        output_role=output_role,
                        output_subject=subject,
                        address=address,
                        initial_version=version,
                        final_version=version,
                        enrichment_chain_root=None,
                    ),
                    population_coordinate=len(rows),
                )
            )
            address_slots.append(
                _MapVersionSlot(
                    handle=handle,
                    output_key=output_key,
                    version=version,
                )
            )
            handle += 1
        slots[address] = address_slots
    canonical_rows = tuple(
        dc_replace(row, population_coordinate=coordinate)
        for coordinate, row in enumerate(
            sorted(rows, key=lambda candidate: candidate.row_root)
        )
    )
    population = TimelineProducedVersionPopulation(
        rows=canonical_rows,
        row_count=len(canonical_rows),
        population_root=semantic_hash(
            {
                "schema": "timeline.produced_version_population.internal.v3",
                "row_roots": [row.row_root for row in canonical_rows],
            }
        ),
    )
    production_join_rows: list[TimelineVersionProductionJoin] = []
    for row in canonical_rows:
        producer = row.producer
        if type(producer) is not BaseVersionProducer:
            raise AssertionError("synthetic map rows must use base producers")
        production_join_rows.append(
            TimelineVersionProductionJoin(
                producer=producer,
                input_occurrence_root=producer.base_occurrence_root,
                terminal_receipt_root=producer.terminal_receipt_root,
                produced_row_identities=(row.row_identity,),
                produced_row_roots=(row.row_root,),
                enrichment_join_roots=(),
                output_count=1,
                enrichment_count=0,
                join_root=_production_join_root(
                    producer_root=producer.producer_root,
                    input_occurrence_root=producer.base_occurrence_root,
                    terminal_receipt_root=producer.terminal_receipt_root,
                    produced_row_identities=(row.row_identity,),
                    produced_row_roots=(row.row_root,),
                    enrichment_join_roots=(),
                ),
            )
        )
    production_joins = tuple(
        sorted(production_join_rows, key=lambda join: join.join_root)
    )
    reconciliation = _build_reconciliation_receipts(slots, population)
    joins = TimelineProducedVersionJoinPopulations(
        production_joins=production_joins,
        production_join_population_root=semantic_hash(
            {
                "schema": "timeline.version_production_join.internal.v3.population",
                "join_roots": [join.join_root for join in production_joins],
            }
        ),
        enrichment_joins=(),
        enrichment_join_population_root=semantic_hash(
            {
                "schema": "timeline.version_enrichment_join.internal.v3.population",
                "join_roots": [],
            }
        ),
        reconciliation_receipts=reconciliation,
        reconciliation_receipt_population_root=semantic_hash(
            {
                "schema": "timeline.version_reconciliation_receipt.internal.v3.population",
                "receipt_roots": [
                    receipt.receipt_root for receipt in reconciliation
                ],
            }
        ),
    )
    return population, joins


def _require_join_populations(compiled: object):
    join_populations = getattr(compiled, "join_populations", None)
    if join_populations is not None:
        return join_populations
    raise AssertionError("compile result must carry join populations")


def _base_population_for_finalization(
    account: TimelineCompleteVersionIndexAccount,
):
    from lawvm.core.timeline_occurrence import (
        TimelineHistoryBaseOccurrencePopulation,
    )

    return TimelineHistoryBaseOccurrencePopulation.build(
        occurrence_roots=tuple(
            receipt.occurrence_root for receipt in account.base_receipts
        ),
        complete_history_input_root=account.complete_history_input_root,
        input_account_root=account.legacy_index_account.input_account_root,
    )


def _retained_enrichment_finalization(
    *,
    address: LegalAddress | None = None,
) -> TimelineVersionIndexFinalization:
    from lawvm.core.ir import IRNode, IRStatute
    from lawvm.core.provenance import OperationSource
    from lawvm.core.semantic_types import IRNodeKind
    from lawvm.core.temporal import TemporalEvent, TemporalScope
    from lawvm.core.timeline import compile_timelines_ex

    retained_address = address or LegalAddress(path=(("section", "1"),))
    section_label = retained_address.path[0][1]
    base = IRStatute(
        statute_id="test/retained-enrichment-finalization",
        title="Retained enrichment finalization",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label=section_label,
                    text="retained",
                ),
            ),
        ),
    )
    event = TemporalEvent(
        event_id="retained-enrichment-expiry",
        kind="expire",
        expires="2000-01-01",
        source=OperationSource(
            statute_id="test/retained-enrichment-source",
            expires="2000-01-01",
        ),
        scope=TemporalScope(
            target_statute=base.statute_id,
            exact_addresses=(retained_address,),
        ),
    )
    compiled = compile_timelines_ex(
        base,
        [],
        base_date="1990-01-01",
        temporal_events=(event,),
        include_plan=True,
    )
    assert compiled.complete_version_index_account is not None
    assert compiled.version_index_account is not None
    complete = compiled.complete_version_index_account
    return TimelineVersionIndexFinalization(
        timelines=compiled.timelines,
        legacy_index_account=compiled.version_index_account,
        complete_index_account=complete,
        produced_version_ledger=_require_produced_version_ledger(compiled),
        join_populations=_require_join_populations(compiled),
        base_population=_base_population_for_finalization(complete),
    )


def _rebuild_single_retained_enrichment_finalization(
    finalization: TimelineVersionIndexFinalization,
    *,
    enrichment_address: LegalAddress,
) -> TimelineVersionIndexFinalization:
    """Rebuild every retained account after changing one edge address."""

    from lawvm.core.timeline_identity import timeline_identity_hash
    from lawvm.core.timeline_occurrence import (
        TimelineProducedVersionLedger,
        TimelineVersionEnrichmentJoin,
        TimelineVersionProductionJoin,
        TimelineVersionReconciliationReceipt,
        _ENRICHMENT_JOIN_SCHEMA,
        _PRODUCED_VERSION_POPULATION_SCHEMA,
        _PRODUCTION_JOIN_SCHEMA,
        _RECONCILIATION_RECEIPT_SCHEMA,
        _closed_address_projection_value,
        _compute_row_root,
        _production_join_root,
    )

    (retained_enrichment,) = finalization.join_populations.enrichment_joins
    retained_row = next(
        row
        for row in finalization.produced_version_ledger.rows
        if row.enrichment_chain_root
        == retained_enrichment.enrichment_join_root
    )
    enrichment_root = timeline_identity_hash(
        {
            "schema": _ENRICHMENT_JOIN_SCHEMA,
            "temporal_event_producer_root": (
                retained_enrichment.temporal_event_producer_root
            ),
            "creator_producer_root": retained_enrichment.creator_producer_root,
            "address": _closed_address_projection_value(enrichment_address),
            "before_version_root": retained_enrichment.before_version_root,
            "after_version_root": retained_enrichment.after_version_root,
            "changed_fields": list(retained_enrichment.changed_fields),
        }
    )
    changed_enrichment = TimelineVersionEnrichmentJoin(
        temporal_event_producer_root=(
            retained_enrichment.temporal_event_producer_root
        ),
        creator_producer_root=retained_enrichment.creator_producer_root,
        address=enrichment_address,
        before_version=retained_enrichment.before_version,
        after_version=retained_enrichment.after_version,
        before_version_root=retained_enrichment.before_version_root,
        after_version_root=retained_enrichment.after_version_root,
        changed_fields=retained_enrichment.changed_fields,
        enrichment_join_root=enrichment_root,
    )
    changed_row = replace(
        retained_row,
        enrichment_chain_root=enrichment_root,
        row_root=_compute_row_root(
            row_identity=retained_row.row_identity,
            output_key=retained_row.output_key,
            producer=retained_row.producer,
            output_role=retained_row.output_role,
            output_subject=retained_row.output_subject,
            address=retained_row.address,
            initial_version=retained_row.initial_version,
            final_version=retained_row.final_version,
            enrichment_chain_root=enrichment_root,
        ),
    )
    unsorted_rows = tuple(
        changed_row if row is retained_row else row
        for row in finalization.produced_version_ledger.rows
    )
    rows = tuple(
        replace(row, population_coordinate=coordinate)
        for coordinate, row in enumerate(
            sorted(unsorted_rows, key=lambda row: row.row_root)
        )
    )
    ledger = TimelineProducedVersionLedger(
        rows=rows,
        row_count=len(rows),
        population_root=timeline_identity_hash(
            {
                "schema": _PRODUCED_VERSION_POPULATION_SCHEMA,
                "row_roots": [row.row_root for row in rows],
            }
        ),
    )

    production_joins: list[TimelineVersionProductionJoin] = []
    for production_join in finalization.join_populations.production_joins:
        row_roots = tuple(
            changed_row.row_root
            if identity == retained_row.row_identity
            else root
            for identity, root in zip(
                production_join.produced_row_identities,
                production_join.produced_row_roots,
                strict=True,
            )
        )
        enrichment_roots = tuple(
            enrichment_root
            if root == retained_enrichment.enrichment_join_root
            else root
            for root in production_join.enrichment_join_roots
        )
        production_joins.append(
            TimelineVersionProductionJoin(
                producer=production_join.producer,
                input_occurrence_root=production_join.input_occurrence_root,
                terminal_receipt_root=production_join.terminal_receipt_root,
                produced_row_identities=(
                    production_join.produced_row_identities
                ),
                produced_row_roots=row_roots,
                enrichment_join_roots=enrichment_roots,
                output_count=production_join.output_count,
                enrichment_count=production_join.enrichment_count,
                join_root=_production_join_root(
                    producer_root=production_join.producer.producer_root,
                    input_occurrence_root=(
                        production_join.input_occurrence_root
                    ),
                    terminal_receipt_root=(
                        production_join.terminal_receipt_root
                    ),
                    produced_row_identities=(
                        production_join.produced_row_identities
                    ),
                    produced_row_roots=row_roots,
                    enrichment_join_roots=enrichment_roots,
                ),
            )
        )
    canonical_production_joins = tuple(
        sorted(production_joins, key=lambda join: join.join_root)
    )
    production_root = timeline_identity_hash(
        {
            "schema": _PRODUCTION_JOIN_SCHEMA + ".population",
            "join_roots": [
                join.join_root for join in canonical_production_joins
            ],
        }
    )

    reconciliation_receipts: list[TimelineVersionReconciliationReceipt] = []
    for receipt in finalization.join_populations.reconciliation_receipts:
        produced_row_root = (
            changed_row.row_root
            if receipt.produced_row_identity == retained_row.row_identity
            else receipt.produced_row_root
        )
        reconciliation_receipts.append(
            TimelineVersionReconciliationReceipt(
                map_occurrence=receipt.map_occurrence,
                produced_row_identity=receipt.produced_row_identity,
                produced_row_root=produced_row_root,
                receipt_root=timeline_identity_hash(
                    {
                        "schema": _RECONCILIATION_RECEIPT_SCHEMA,
                        "map_occurrence_root": (
                            receipt.map_occurrence.occurrence_root
                        ),
                        "produced_row_identity": (
                            receipt.produced_row_identity
                        ),
                        "produced_row_root": produced_row_root,
                    }
                ),
            )
        )
    canonical_receipts = tuple(
        sorted(reconciliation_receipts, key=lambda receipt: receipt.receipt_root)
    )
    reconciliation_root = timeline_identity_hash(
        {
            "schema": _RECONCILIATION_RECEIPT_SCHEMA + ".population",
            "receipt_roots": [
                receipt.receipt_root for receipt in canonical_receipts
            ],
        }
    )
    join_populations = replace(
        finalization.join_populations,
        production_joins=canonical_production_joins,
        production_join_population_root=production_root,
        enrichment_joins=(changed_enrichment,),
        enrichment_join_population_root=timeline_identity_hash(
            {
                "schema": _ENRICHMENT_JOIN_SCHEMA + ".population",
                "join_roots": [enrichment_root],
            }
        ),
        reconciliation_receipts=canonical_receipts,
        reconciliation_receipt_population_root=reconciliation_root,
    )
    complete_account = replace(
        finalization.complete_index_account,
        produced_version_population_root=ledger.population_root,
        production_join_population_root=production_root,
        enrichment_join_population_root=(
            join_populations.enrichment_join_population_root
        ),
        reconciliation_receipt_population_root=reconciliation_root,
    )
    return replace(
        finalization,
        complete_index_account=complete_account,
        produced_version_ledger=ledger,
        join_populations=join_populations,
    )


_TIMELINE_CARRIER_FORBIDDEN_AUTHORITY_MEMBERS = frozenset(
    {
        "admits_nonempty_contribution",
        "authorizes_operation_execution",
        "replay_authorized",
        "authorizes_mutation",
        "indexes_versions",
        "certified",
        "selected",
        "execute",
        "apply",
        "bind",
        "resolve",
        "mutate",
        "to_wire",
    }
)


def _assert_timeline_carrier_has_no_authority_surface(carrier: object) -> None:
    """Timeline carriers expose no permission or capability surface."""

    for name in _TIMELINE_CARRIER_FORBIDDEN_AUTHORITY_MEMBERS:
        assert not hasattr(carrier, name), name


def _timeline_carrier_samples() -> tuple[object, ...]:
    """Build samples for each newly introduced timeline carrier."""

    from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation
    from lawvm.core.provenance import OperationSource
    from lawvm.core.semantic_types import IRNodeKind, StructuralAction
    from lawvm.core.timeline import compile_timelines_ex

    address = LegalAddress(path=(("section", "1"),))
    base = IRStatute(
        statute_id="test/timeline-authority-gate",
        title="Timeline authority-surface gate",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),),
        ),
    )
    operation = LegalOperation(
        op_id="authority-gate-op",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=address,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new"),
        source=OperationSource(statute_id="2024/authority-gate", effective="2024-01-01"),
        group_id="g:authority-gate",
    )
    compiled = compile_timelines_ex(base, [operation], include_plan=False)
    assert compiled.produced_version_ledger is not None
    assert compiled.complete_history_input_account is not None
    assert compiled.complete_version_index_account is not None
    assert compiled.version_index_account is not None
    complete = compiled.complete_version_index_account
    candidate = TimelineHistoryCandidateOccurrence(
        population_kind=(
            complete.operation_receipts[0].population_kind
            if complete.operation_receipts
            else TimelineHistoryOriginKind.EXECUTED_OPERATION
        ),
        subject={
            "path": [["section", "1"]],
            "ordinals": [],
            "root": None,
            "special": None,
            "identity_token": "section:1",
        },
        source_instrument_id="2024/authority-gate",
        source_anchor=None,
        effective="2024-01-01",
        enacted="2024-01-01",
        expires=None,
        variant_kind="permanent",
        applicability=(),
        content_hash="sha256:" + ("11" * 32),
        snapshot_ownership=None,
        replay_origin_op_id="authority-gate-op",
        replay_origin_action="replace",
        replay_origin_original_target=None,
        replay_origin_landed_target=None,
        replay_origin_declared_destination=None,
        replay_origin_resolved_effective="2024-01-01",
        producer_identity=TimelinePlanOperationIdentity(
            effect_id="effect-authority-gate",
            occurrence_id="occ-authority-gate",
            identity_status="resolved",
        ),
    )
    receipt = (
        complete.operation_receipts[0]
        if complete.operation_receipts
        else TimelineHistoryOccurrenceReceipt(
            population_kind=candidate.population_kind,
            disposition=TimelineVersionIndexDisposition.INDEXED,
            sequence=0,
            occurrence_root=candidate.occurrence_root(),
        )
    )
    finalization = TimelineVersionIndexFinalization(
        timelines=compiled.timelines,
        legacy_index_account=compiled.version_index_account,
        complete_index_account=complete,
        produced_version_ledger=_require_produced_version_ledger(compiled),
        join_populations=_require_join_populations(compiled),
        base_population=_base_population_for_finalization(complete),
    )
    return (
        TimelineHistoryOrderPolicy(),
        TimelineContributionPolicy(),
        TimelinePitPhaseOrderEvaluation(
            policy_id=TimelineHistoryOrderPolicy().policy_id,
            candidate_count=0,
            conflicts=(),
        ),
        TimelineCompilePhaseOrderEvaluation(
            policy_id=TimelineHistoryOrderPolicy().policy_id,
            cited_count=1,
            competing_writer_count=0,
        ),
        receipt,
        candidate,
        compiled.complete_history_input_account,
        complete,
        finalization,
    )


def test_identity_carriers_refuse_account_and_enrichment_text_subtypes() -> None:
    from lawvm.core.timeline_occurrence import (
        TimelineVersionEnrichmentJoin,
        _enrichment_changed_fields,
        _provision_version_root,
    )

    class ComparisonEqualText(str):
        def __new__(cls, value: str, registered: str):
            instance = super().__new__(cls, value)
            cast(Any, instance).registered = registered
            return instance

        def __eq__(self, other: object) -> bool:
            return other == cast(Any, self).registered

        def __hash__(self) -> int:
            return hash(cast(Any, self).registered)

    samples = _timeline_carrier_samples()
    complete_account = cast(TimelineCompleteVersionIndexAccount, samples[-2])
    finalization = cast(TimelineVersionIndexFinalization, samples[-1])
    before_version = finalization.produced_version_ledger.rows[0].final_version
    after_version = replace(
        before_version,
        expires="2099-12-31",
        variant_kind="temporary",
    )
    with pytest.raises(TypeError, match="schema must be an exact str"):
        replace(
            complete_account,
            schema=ComparisonEqualText(
                "alternate-complete-account-schema",
                complete_account.schema,
            ),
        )

    with pytest.raises(TypeError, match="changed_fields.*exact strings"):
        TimelineVersionEnrichmentJoin(
            temporal_event_producer_root=_ROOT_A,
            creator_producer_root=_ROOT_B,
            address=LegalAddress(path=(("section", "1"),)),
            before_version=before_version,
            after_version=after_version,
            before_version_root=_ROOT_A,
            after_version_root=_ROOT_B,
            changed_fields=(
                ComparisonEqualText("alternate-field", "expires"),
            ),
            enrichment_join_root=_ROOT_A,
        )

    after_root = _provision_version_root(after_version)
    assert _provision_version_root(before_version) != _ROOT_A
    with pytest.raises(
        ValueError,
        match="before_version_root does not recompute",
    ):
        TimelineVersionEnrichmentJoin(
            temporal_event_producer_root=_ROOT_A,
            creator_producer_root=_ROOT_B,
            address=LegalAddress(path=(("section", "1"),)),
            before_version=before_version,
            after_version=after_version,
            before_version_root=_ROOT_A,
            after_version_root=after_root,
            changed_fields=_enrichment_changed_fields(
                before_version,
                after_version,
            ),
            enrichment_join_root=_ROOT_A,
        )


def test_history_candidate_refuses_bool_and_int_text_species(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.core.timeline_occurrence as occurrence_module

    candidate = cast(
        TimelineHistoryCandidateOccurrence,
        _timeline_carrier_samples()[5],
    )
    for invalid in (1, True):
        with pytest.raises(TypeError, match="source_instrument_id.*exact str"):
            replace(
                candidate,
                source_instrument_id=cast(Any, invalid),
            )

    with pytest.raises(TypeError, match="subject.ordinals.*exact ints"):
        replace(
            candidate,
            subject={
                "path": [["section", "1"]],
                "ordinals": [[0, True]],
                "root": None,
                "special": None,
                "identity_token": "section:1[ordinals:0=1]",
            },
        )
    with pytest.raises(TypeError, match="source_anchor.byte_offset.*exact int"):
        replace(
            candidate,
            source_anchor={
                "source_artifact_id": "artifact",
                "span_unit": "byte",
                "byte_offset": True,
                "byte_len": 1,
                "quote_hash": _ROOT_A,
            },
        )
    with pytest.raises(TypeError, match="applicability includes.*exact strings"):
        replace(
            candidate,
            applicability=cast(Any, (("territory", (True,)),)),
        )

    monkeypatch.setattr(
        occurrence_module,
        "_require_exact_history_candidate_field_species",
        lambda **_fields: None,
    )
    with pytest.raises(TypeError, match="source_instrument_id.*exact str"):
        replace(
            candidate,
            source_instrument_id=cast(Any, True),
        )


def test_identity_peer_carriers_require_exact_scalar_species() -> None:
    from lawvm.core.timeline_occurrence import (
        OperationVersionProducer,
        TimelineHistoryEmptyDeclaredPopulation,
    )

    occurrence_ref = TimelineInputOccurrenceRef(
        input_account_root=_ROOT_A,
        population_kind=TimelineInputPopulationKind.OPERATION_ROW,
        occurrence_coordinate=0,
    )
    with pytest.raises(TypeError, match="exact sha256"):
        OperationVersionProducer(
            input_occurrence_ref=occurrence_ref,
            operation_occurrence_root=_ROOT_A,
            execution_terminal_receipt_root=_ROOT_A,
            candidate_occurrence_root=cast(Any, True),
        )
    with pytest.raises(TypeError, match="exact TimelineHistoryOriginKind"):
        TimelineHistoryEmptyDeclaredPopulation(
            kind=cast(Any, "migration_produced"),
        )


def test_finalization_rejoins_base_receipts_and_production_rows() -> None:
    from lawvm.core.timeline_identity import timeline_identity_hash
    from lawvm.core.timeline_occurrence import (
        BaseVersionProducer,
        TemporalEventVersionProducer,
        TimelineVersionEnrichmentJoin,
        TimelineVersionProductionJoin,
        _ENRICHMENT_JOIN_SCHEMA,
        _closed_address_projection_value,
        _enrichment_changed_fields,
        _history_receipt_population_root,
        _production_join_root,
        _provision_version_root,
    )

    finalization = cast(
        TimelineVersionIndexFinalization,
        _timeline_carrier_samples()[-1],
    )
    complete_account = finalization.complete_index_account
    assert complete_account.base_receipts
    replaced_base_receipts = (
        replace(
            complete_account.base_receipts[0],
            occurrence_root=_ROOT_B,
        ),
        *complete_account.base_receipts[1:],
    )
    forged_base_account = replace(
        complete_account,
        base_receipts=replaced_base_receipts,
        base_receipt_population_root=_history_receipt_population_root(
            replaced_base_receipts,
            population_kind=TimelineHistoryOriginKind.BASE_VERSION,
        ),
    )
    with pytest.raises(ValueError, match="base receipt roots.*supplied base"):
        replace(
            finalization,
            complete_index_account=forged_base_account,
        )

    production_join = next(
        join
        for join in finalization.join_populations.production_joins
        if join.output_count == 1
    )
    with pytest.raises(TypeError, match="exact sha256"):
        TimelineVersionProductionJoin(
            producer=production_join.producer,
            input_occurrence_root=production_join.input_occurrence_root,
            terminal_receipt_root=production_join.terminal_receipt_root,
            produced_row_identities=("plain-row-identity",),
            produced_row_roots=("plain-row-root",),
            enrichment_join_roots=production_join.enrichment_join_roots,
            output_count=True,
            enrichment_count=production_join.enrichment_count,
            join_root=_ROOT_A,
        )
    with pytest.raises(TypeError, match="output_count.*exact int"):
        replace(production_join, output_count=True)

    foreign_metadata_join = TimelineVersionProductionJoin(
        producer=production_join.producer,
        input_occurrence_root=_ROOT_A,
        terminal_receipt_root=_ROOT_B,
        produced_row_identities=production_join.produced_row_identities,
        produced_row_roots=production_join.produced_row_roots,
        enrichment_join_roots=production_join.enrichment_join_roots,
        output_count=production_join.output_count,
        enrichment_count=production_join.enrichment_count,
        join_root=_production_join_root(
            producer_root=production_join.producer.producer_root,
            input_occurrence_root=_ROOT_A,
            terminal_receipt_root=_ROOT_B,
            produced_row_identities=production_join.produced_row_identities,
            produced_row_roots=production_join.produced_row_roots,
            enrichment_join_roots=production_join.enrichment_join_roots,
        ),
    )
    foreign_metadata_joins = tuple(
        sorted(
            (
                foreign_metadata_join if join is production_join else join
                for join in finalization.join_populations.production_joins
            ),
            key=lambda join: join.join_root,
        )
    )
    foreign_metadata_population_root = timeline_identity_hash(
        {
            "schema": "timeline.version_production_join.internal.v3.population",
            "join_roots": [join.join_root for join in foreign_metadata_joins],
        }
    )
    foreign_metadata_populations = replace(
        finalization.join_populations,
        production_joins=foreign_metadata_joins,
        production_join_population_root=foreign_metadata_population_root,
    )
    foreign_metadata_account = replace(
        complete_account,
        production_join_population_root=foreign_metadata_population_root,
    )
    with pytest.raises(
        ValueError,
        match="(input_occurrence_root|terminal_receipt_root).*retained producer",
    ):
        replace(
            finalization,
            complete_index_account=foreign_metadata_account,
            join_populations=foreign_metadata_populations,
        )

    forged_join = TimelineVersionProductionJoin(
        producer=production_join.producer,
        input_occurrence_root=production_join.input_occurrence_root,
        terminal_receipt_root=production_join.terminal_receipt_root,
        produced_row_identities=(_ROOT_A,),
        produced_row_roots=(_ROOT_B,),
        enrichment_join_roots=production_join.enrichment_join_roots,
        output_count=1,
        enrichment_count=production_join.enrichment_count,
        join_root=_production_join_root(
            producer_root=production_join.producer.producer_root,
            input_occurrence_root=production_join.input_occurrence_root,
            terminal_receipt_root=production_join.terminal_receipt_root,
            produced_row_identities=(_ROOT_A,),
            produced_row_roots=(_ROOT_B,),
            enrichment_join_roots=production_join.enrichment_join_roots,
        ),
    )
    forged_production_joins = tuple(
        sorted(
            (
                forged_join if join is production_join else join
                for join in finalization.join_populations.production_joins
            ),
            key=lambda join: join.join_root,
        )
    )
    forged_production_root = timeline_identity_hash(
        {
            "schema": "timeline.version_production_join.internal.v3.population",
            "join_roots": [join.join_root for join in forged_production_joins],
        }
    )
    forged_join_populations = replace(
        finalization.join_populations,
        production_joins=forged_production_joins,
        production_join_population_root=forged_production_root,
    )
    forged_join_account = replace(
        complete_account,
        production_join_population_root=forged_production_root,
    )
    with pytest.raises(
        ValueError,
        match="production join row identities and roots.*actual produced-version",
    ):
        replace(
            finalization,
            complete_index_account=forged_join_account,
            join_populations=forged_join_populations,
        )

    base_join = next(
        join
        for join in finalization.join_populations.production_joins
        if type(join.producer) is BaseVersionProducer
    )
    event_producer = TemporalEventVersionProducer(
        event_occurrence_ref=TimelineInputOccurrenceRef(
            input_account_root=(
                complete_account.legacy_index_account.input_account_root
            ),
            population_kind=TimelineInputPopulationKind.TEMPORAL_EVENT,
            occurrence_coordinate=0,
        ),
        event_occurrence_root=_ROOT_A,
    )
    unrelated_address = LegalAddress(path=(("section", "999"),))
    unrelated_before_version = (
        finalization.produced_version_ledger.rows[0].final_version
    )
    unrelated_after_version = replace(
        unrelated_before_version,
        expires="2099-12-31",
        variant_kind="temporary",
    )
    unrelated_changed_fields = _enrichment_changed_fields(
        unrelated_before_version,
        unrelated_after_version,
    )
    unrelated_before_root = _provision_version_root(
        unrelated_before_version
    )
    unrelated_after_root = _provision_version_root(unrelated_after_version)
    unrelated_enrichment_root = timeline_identity_hash(
        {
            "schema": _ENRICHMENT_JOIN_SCHEMA,
            "temporal_event_producer_root": event_producer.producer_root,
            "creator_producer_root": base_join.producer.producer_root,
            "address": _closed_address_projection_value(unrelated_address),
            "before_version_root": unrelated_before_root,
            "after_version_root": unrelated_after_root,
            "changed_fields": list(unrelated_changed_fields),
        }
    )
    unrelated_enrichment = TimelineVersionEnrichmentJoin(
        temporal_event_producer_root=event_producer.producer_root,
        creator_producer_root=base_join.producer.producer_root,
        address=unrelated_address,
        before_version=unrelated_before_version,
        after_version=unrelated_after_version,
        before_version_root=unrelated_before_root,
        after_version_root=unrelated_after_root,
        changed_fields=unrelated_changed_fields,
        enrichment_join_root=unrelated_enrichment_root,
    )
    event_join = TimelineVersionProductionJoin(
        producer=event_producer,
        input_occurrence_root=event_producer.event_occurrence_root,
        terminal_receipt_root=event_producer.event_occurrence_root,
        produced_row_identities=(),
        produced_row_roots=(),
        enrichment_join_roots=(unrelated_enrichment_root,),
        output_count=0,
        enrichment_count=1,
        join_root=_production_join_root(
            producer_root=event_producer.producer_root,
            input_occurrence_root=event_producer.event_occurrence_root,
            terminal_receipt_root=event_producer.event_occurrence_root,
            produced_row_identities=(),
            produced_row_roots=(),
            enrichment_join_roots=(unrelated_enrichment_root,),
        ),
    )
    unrelated_production_joins = tuple(
        sorted(
            (*finalization.join_populations.production_joins, event_join),
            key=lambda join: join.join_root,
        )
    )
    unrelated_production_root = timeline_identity_hash(
        {
            "schema": "timeline.version_production_join.internal.v3.population",
            "join_roots": [join.join_root for join in unrelated_production_joins],
        }
    )
    unrelated_enrichment_population_root = timeline_identity_hash(
        {
            "schema": _ENRICHMENT_JOIN_SCHEMA + ".population",
            "join_roots": [unrelated_enrichment_root],
        }
    )
    unrelated_join_populations = replace(
        finalization.join_populations,
        production_joins=unrelated_production_joins,
        production_join_population_root=unrelated_production_root,
        enrichment_joins=(unrelated_enrichment,),
        enrichment_join_population_root=(
            unrelated_enrichment_population_root
        ),
    )
    unrelated_complete_account = replace(
        complete_account,
        production_join_population_root=unrelated_production_root,
        enrichment_join_population_root=unrelated_enrichment_population_root,
    )
    with pytest.raises(
        ValueError,
        match="enrichment transition must join a produced row",
    ):
        replace(
            finalization,
            complete_index_account=unrelated_complete_account,
            join_populations=unrelated_join_populations,
        )

    base_row = next(
        row
        for row in finalization.produced_version_ledger.rows
        if row.producer.producer_root == base_join.producer.producer_root
    )
    misallocated_before = base_row.final_version
    misallocated_after = replace(
        misallocated_before,
        expires="2098-12-31",
        variant_kind="temporary",
    )
    misallocated_changed_fields = _enrichment_changed_fields(
        misallocated_before,
        misallocated_after,
    )
    misallocated_before_root = _provision_version_root(
        misallocated_before
    )
    misallocated_after_root = _provision_version_root(misallocated_after)
    misallocated_enrichment_root = timeline_identity_hash(
        {
            "schema": _ENRICHMENT_JOIN_SCHEMA,
            "temporal_event_producer_root": event_producer.producer_root,
            "creator_producer_root": base_join.producer.producer_root,
            "address": _closed_address_projection_value(base_row.address),
            "before_version_root": misallocated_before_root,
            "after_version_root": misallocated_after_root,
            "changed_fields": list(misallocated_changed_fields),
        }
    )
    misallocated_enrichment = TimelineVersionEnrichmentJoin(
        temporal_event_producer_root=event_producer.producer_root,
        creator_producer_root=base_join.producer.producer_root,
        address=base_row.address,
        before_version=misallocated_before,
        after_version=misallocated_after,
        before_version_root=misallocated_before_root,
        after_version_root=misallocated_after_root,
        changed_fields=misallocated_changed_fields,
        enrichment_join_root=misallocated_enrichment_root,
    )
    charged_base_join = TimelineVersionProductionJoin(
        producer=base_join.producer,
        input_occurrence_root=base_join.input_occurrence_root,
        terminal_receipt_root=base_join.terminal_receipt_root,
        produced_row_identities=base_join.produced_row_identities,
        produced_row_roots=base_join.produced_row_roots,
        enrichment_join_roots=(misallocated_enrichment_root,),
        output_count=base_join.output_count,
        enrichment_count=1,
        join_root=_production_join_root(
            producer_root=base_join.producer.producer_root,
            input_occurrence_root=base_join.input_occurrence_root,
            terminal_receipt_root=base_join.terminal_receipt_root,
            produced_row_identities=base_join.produced_row_identities,
            produced_row_roots=base_join.produced_row_roots,
            enrichment_join_roots=(misallocated_enrichment_root,),
        ),
    )
    uncharged_event_join = TimelineVersionProductionJoin(
        producer=event_producer,
        input_occurrence_root=event_producer.event_occurrence_root,
        terminal_receipt_root=event_producer.event_occurrence_root,
        produced_row_identities=(),
        produced_row_roots=(),
        enrichment_join_roots=(),
        output_count=0,
        enrichment_count=0,
        join_root=_production_join_root(
            producer_root=event_producer.producer_root,
            input_occurrence_root=event_producer.event_occurrence_root,
            terminal_receipt_root=event_producer.event_occurrence_root,
            produced_row_identities=(),
            produced_row_roots=(),
            enrichment_join_roots=(),
        ),
    )
    misallocated_production_joins = tuple(
        sorted(
            (
                *(
                    charged_base_join if join is base_join else join
                    for join in finalization.join_populations.production_joins
                ),
                uncharged_event_join,
            ),
            key=lambda join: join.join_root,
        )
    )
    misallocated_production_root = timeline_identity_hash(
        {
            "schema": "timeline.version_production_join.internal.v3.population",
            "join_roots": [
                join.join_root for join in misallocated_production_joins
            ],
        }
    )
    misallocated_enrichment_population_root = timeline_identity_hash(
        {
            "schema": _ENRICHMENT_JOIN_SCHEMA + ".population",
            "join_roots": [misallocated_enrichment_root],
        }
    )
    misallocated_populations = replace(
        finalization.join_populations,
        production_joins=misallocated_production_joins,
        production_join_population_root=misallocated_production_root,
        enrichment_joins=(misallocated_enrichment,),
        enrichment_join_population_root=(
            misallocated_enrichment_population_root
        ),
    )
    misallocated_account = replace(
        complete_account,
        production_join_population_root=misallocated_production_root,
        enrichment_join_population_root=(
            misallocated_enrichment_population_root
        ),
    )
    with pytest.raises(
        ValueError,
        match="charged to its exact temporal-event production join",
    ):
        replace(
            finalization,
            complete_index_account=misallocated_account,
            join_populations=misallocated_populations,
        )


def test_finalization_rejoins_enrichment_to_retained_version_transition() -> None:
    finalization = _retained_enrichment_finalization()
    (retained_enrichment,) = finalization.join_populations.enrichment_joins
    shifted_enrichment = replace(
        retained_enrichment,
        before_version=replace(
            retained_enrichment.before_version,
            operation_sequence=(
                retained_enrichment.before_version.operation_sequence + 10
            ),
        ),
        after_version=replace(
            retained_enrichment.after_version,
            operation_sequence=(
                retained_enrichment.after_version.operation_sequence + 10
            ),
        ),
    )
    shifted_joins = replace(
        finalization.join_populations,
        enrichment_joins=(shifted_enrichment,),
    )
    with pytest.raises(
        ValueError,
        match="enrichment transition after version must join",
    ):
        replace(finalization, join_populations=shifted_joins)


def test_produced_row_root_commits_retained_initial_version() -> None:
    from lawvm.core.timeline_occurrence import _provision_version_root

    finalization = _retained_enrichment_finalization()
    enriched_row = next(
        row
        for row in finalization.produced_version_ledger.rows
        if row.enrichment_chain_root is not None
    )
    altered_initial = replace(
        enriched_row.initial_version,
        expires="1999-01-01",
        variant_kind="temporary",
    )
    assert _provision_version_root(altered_initial) != _provision_version_root(
        enriched_row.initial_version
    )
    with pytest.raises(ValueError, match="row_root does not recompute"):
        replace(enriched_row, initial_version=altered_initial)


def test_retained_enrichment_refuses_display_token_address_collision() -> None:
    from lawvm.core.timeline_addresses import legal_address_identity_token
    from lawvm.core.timeline_occurrence import _closed_address_projection_value
    from lawvm.substrate.canonical_json import canonical_json_bytes

    retained_address = LegalAddress(path=(("section", "1/item:2"),))
    colliding_address = LegalAddress(
        path=(("section", "1"), ("item", "2")),
    )
    assert (
        legal_address_identity_token(retained_address)
        == legal_address_identity_token(colliding_address)
    )
    assert canonical_json_bytes(
        _closed_address_projection_value(retained_address)
    ) != canonical_json_bytes(
        _closed_address_projection_value(colliding_address)
    )
    finalization = _retained_enrichment_finalization(
        address=retained_address,
    )
    with pytest.raises(
        ValueError,
        match="enrichment transition must join a produced row",
    ):
        _rebuild_single_retained_enrichment_finalization(
            finalization,
            enrichment_address=colliding_address,
        )


def test_finalization_refuses_mapping_key_timeline_address_split() -> None:
    from lawvm.core.timeline_occurrence import (
        _finalized_map_root,
        _validate_reconciliation_receipts_against_timelines,
    )

    finalization = _retained_enrichment_finalization()
    mapping_key = LegalAddress(path=(("section", "1"),))
    retained = finalization.timelines[mapping_key]
    mismatched_timelines = dict(finalization.timelines)
    mismatched_timelines[mapping_key] = ProvisionTimeline(
        address=LegalAddress(path=(("section", "999"),)),
        versions=retained.versions,
    )

    with pytest.raises(
        ValueError,
        match="mapping key must equal ProvisionTimeline.address.*canonical",
    ):
        _finalized_map_root(mismatched_timelines)
    with pytest.raises(
        ValueError,
        match="mapping key must equal ProvisionTimeline.address.*canonical",
    ):
        _validate_reconciliation_receipts_against_timelines(
            mismatched_timelines,
            finalization.produced_version_ledger,
            finalization.join_populations.reconciliation_receipts,
        )
    with pytest.raises(
        ValueError,
        match="mapping key must equal ProvisionTimeline.address.*canonical",
    ):
        replace(finalization, timelines=mismatched_timelines)


def test_finalization_refuses_projection_incongruent_retained_copies() -> None:
    from lawvm.core.timeline_occurrence import (
        _enrichment_provision_version_projection,
        _provision_version_root,
    )
    from lawvm.substrate.canonical_json import canonical_json_bytes

    finalization = _retained_enrichment_finalization()
    (retained_enrichment,) = finalization.join_populations.enrichment_joins
    retained_row = next(
        row
        for row in finalization.produced_version_ledger.rows
        if row.enrichment_chain_root
        == retained_enrichment.enrichment_join_root
    )
    shifted_initial = replace(
        retained_row.initial_version,
        operation_sequence=retained_row.initial_version.operation_sequence + 100,
    )
    shifted_final = replace(
        retained_row.final_version,
        operation_sequence=retained_row.final_version.operation_sequence + 100,
    )
    assert _provision_version_root(shifted_final) == _provision_version_root(
        retained_row.final_version
    )
    assert canonical_json_bytes(
        _enrichment_provision_version_projection(shifted_final)
    ) != canonical_json_bytes(
        _enrichment_provision_version_projection(retained_row.final_version)
    )
    shifted_row = replace(
        retained_row,
        initial_version=shifted_initial,
        final_version=shifted_final,
    )
    shifted_ledger = replace(
        finalization.produced_version_ledger,
        rows=tuple(
            shifted_row if row is retained_row else row
            for row in finalization.produced_version_ledger.rows
        ),
    )
    shifted_enrichment = replace(
        retained_enrichment,
        before_version=shifted_initial,
        after_version=shifted_final,
    )
    shifted_joins = replace(
        finalization.join_populations,
        enrichment_joins=(shifted_enrichment,),
    )
    with pytest.raises(
        ValueError,
        match="exact canonical address/version multiplicity differs",
    ):
        replace(
            finalization,
            produced_version_ledger=shifted_ledger,
            join_populations=shifted_joins,
        )


def test_enrichment_derivation_chain_uses_definition_time_captures(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.core.timeline_occurrence as occurrence_module

    def replacement(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("replacement must not be traversed")

    monkeypatch.setattr(
        occurrence_module,
        "_enrichment_provision_version_projection",
        replacement,
    )
    monkeypatch.setattr(
        occurrence_module,
        "_enrichment_changed_fields",
        replacement,
    )
    finalization = _retained_enrichment_finalization()
    assert finalization.join_populations.enrichment_joins


def test_equal_but_distinct_rows_keep_distinct_coordinates() -> None:
    left = {"label": "3"}
    right = {"label": "3"}
    assert left == right
    assert left is not right
    population = (left, right)
    first = bind_timeline_input_occurrence(
        input_account_root=_ROOT_A,
        population_kind=TimelineInputPopulationKind.OPERATION_ROW,
        population=population,
        occurrence_coordinate=0,
        occurrence=left,
    )
    second = bind_timeline_input_occurrence(
        input_account_root=_ROOT_A,
        population_kind=TimelineInputPopulationKind.OPERATION_ROW,
        population=population,
        occurrence_coordinate=1,
        occurrence=right,
    )
    assert first != second
    assert first.occurrence_coordinate == 0
    assert second.occurrence_coordinate == 1


def test_repeated_same_object_rows_keep_distinct_coordinates() -> None:
    row = {"label": "3"}
    population = (row, row)
    refs = assign_timeline_input_occurrence_refs(
        input_account_root=_ROOT_A,
        population_kind=TimelineInputPopulationKind.OPERATION_ROW,
        population=population,
        occurrences=population,
    )
    assert refs[0].occurrence_coordinate == 0
    assert refs[1].occurrence_coordinate == 1
    assert refs[0] != refs[1]


def test_deep_copy_is_not_the_original_occurrence() -> None:
    row = {"label": "3"}
    copied = copy.deepcopy(row)
    population = (row,)
    with pytest.raises(ValueError, match="does not identify"):
        bind_timeline_input_occurrence(
            input_account_root=_ROOT_A,
            population_kind=TimelineInputPopulationKind.OPERATION_ROW,
            population=population,
            occurrence_coordinate=0,
            occurrence=copied,
        )


def test_duplicate_events_and_wrong_root_or_coordinate_fail_loud() -> None:
    event = {"kind": "commence"}
    other = {"kind": "commence"}
    population = (event, other)
    bound = bind_timeline_input_occurrence(
        input_account_root=_ROOT_A,
        population_kind=TimelineInputPopulationKind.TEMPORAL_EVENT,
        population=population,
        occurrence_coordinate=0,
        occurrence=event,
    )
    assert bound.input_account_root == _ROOT_A
    with pytest.raises(ValueError, match="outside the input population"):
        bind_timeline_input_occurrence(
            input_account_root=_ROOT_A,
            population_kind=TimelineInputPopulationKind.TEMPORAL_EVENT,
            population=population,
            occurrence_coordinate=2,
            occurrence=event,
        )
    with pytest.raises(ValueError, match="does not identify"):
        bind_timeline_input_occurrence(
            input_account_root=_ROOT_A,
            population_kind=TimelineInputPopulationKind.TEMPORAL_EVENT,
            population=population,
            occurrence_coordinate=1,
            occurrence=event,
        )
    other_root = TimelineInputOccurrenceRef(
        input_account_root=_ROOT_B,
        population_kind=TimelineInputPopulationKind.TEMPORAL_EVENT,
        occurrence_coordinate=0,
    )
    assert bound != other_root


def test_hash_seed_stable_and_wire_has_no_object_id() -> None:
    row = object()
    ref = bind_timeline_input_occurrence(
        input_account_root=_ROOT_A,
        population_kind=TimelineInputPopulationKind.MIGRATION_EVENT,
        population=(row,),
        occurrence_coordinate=0,
        occurrence=row,
    )
    wire = ref.to_wire()
    assert wire == {
        "input_account_root": _ROOT_A,
        "population_kind": "migration_event",
        "occurrence_coordinate": 0,
        "replay_authorized": False,
    }
    assert str(id(row)) not in str(wire)
    assert os.environ.get("PYTHONHASHSEED") is None or ref.to_wire() == wire
    assert ref.authorizes_mutation is False
    assert ref.replay_authorized is False
    with pytest.raises(ValueError, match="fixed false"):
        TimelineInputOccurrenceRef(
            input_account_root=_ROOT_A,
            population_kind=TimelineInputPopulationKind.OPERATION_ROW,
            occurrence_coordinate=0,
            replay_authorized=True,
        )


def test_binding_seed_input_does_not_bind_or_seed() -> None:
    from lawvm.core.timeline_plan import TimelineCompilationPlan

    plan = TimelineCompilationPlan(
        input_account_root=_ROOT_A,
        observation_status="complete",
        declared_population_status="complete",
        identity_capture_status="complete",
        execution_observation_status="not_observed",
        operations=(),
        events=(),
        migrations=(),
        selected_operation_order=(),
        standalone_event_ids=(),
        dependencies=(),
    )
    seed_input = TimelineBindingSeedInput(
        prewrite_plan=plan,
        input_account_root=_ROOT_A,
        accepted_operation_refs=(),
        withheld_operation_refs=(),
        excluded_operation_refs=(),
        executable_event_refs=(),
        excluded_event_refs=(),
    )
    assert seed_input.authorizes_mutation is False
    assert seed_input.binds_targets is False
    assert seed_input.seeds_versions is False
    with pytest.raises(ValueError, match="fixed false"):
        TimelineBindingSeedInput(
            prewrite_plan=plan,
            input_account_root=_ROOT_A,
            accepted_operation_refs=(),
            withheld_operation_refs=(),
            excluded_operation_refs=(),
            executable_event_refs=(),
            excluded_event_refs=(),
            replay_authorized=True,
        )
    work_account = consume_timeline_binding_seed_input(seed_input)
    assert type(work_account) is TimelineBindingWorkAccount
    assert work_account.authorizes_mutation is False
    assert work_account.binds_targets is False
    assert work_account.seeds_versions is False
    assert work_account.operation_items == ()
    assert work_account.event_items == ()
    binding_account = bind_timeline_binding_work_account(
        work_account,
        owned_addresses={},
    )
    assert type(binding_account) is TimelineTargetBindingAccount
    assert binding_account.binds_targets is True
    assert binding_account.seeds_versions is False
    assert binding_account.authorizes_mutation is False
    assert binding_account.operation_bindings == ()
    assert binding_account.event_bindings == ()
    seed_account = seed_timeline_target_binding_account(
        binding_account,
        versions_by_address={},
    )
    assert type(seed_account) is TimelineBoundVersionSeedAccount
    assert seed_account.seeds_versions is True
    assert seed_account.binds_targets is False
    assert seed_account.authorizes_mutation is False
    assert seed_account.operation_seeds == ()
    assert seed_account.event_seeds == ()


def test_unique_occurrence_lookup_rejects_repeats_and_copies() -> None:
    row = {"label": "3"}
    other = {"label": "3"}
    unique = unique_timeline_input_occurrence_ref(
        input_account_root=_ROOT_A,
        population_kind=TimelineInputPopulationKind.OPERATION_ROW,
        population=(row, other),
        occurrence=row,
    )
    assert unique.occurrence_coordinate == 0
    with pytest.raises(ValueError, match="unique exact member"):
        unique_timeline_input_occurrence_ref(
            input_account_root=_ROOT_A,
            population_kind=TimelineInputPopulationKind.OPERATION_ROW,
            population=(row, row),
            occurrence=row,
        )
    with pytest.raises(ValueError, match="unique exact member"):
        unique_timeline_input_occurrence_ref(
            input_account_root=_ROOT_A,
            population_kind=TimelineInputPopulationKind.OPERATION_ROW,
            population=(row,),
            occurrence=copy.deepcopy(row),
        )


def test_compile_timelines_keeps_distinct_occurrence_indexes_and_event_membership() -> None:
    from lawvm.core.branch_authority import DRAFT_AUTHORITY
    from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation
    from lawvm.core.provenance import OperationSource
    from lawvm.core.semantic_types import IRNodeKind, StructuralAction
    from lawvm.core.temporal import TemporalEvent, TemporalScope
    from lawvm.core.timeline import compile_timelines_ex
    import inspect
    import lawvm.core.timeline as timeline_mod

    source = inspect.getsource(timeline_mod.compile_timelines)
    assert "row_occurrence_index_by_id" not in source
    assert "executable_event_ids" not in source
    assert "id(event)" not in source
    assert "id(row)" not in source

    first_address = LegalAddress(path=(("section", "1"),))
    second_address = LegalAddress(path=(("section", "2"),))
    base = IRStatute(
        statute_id="test/t1-occurrence-compile",
        title="T1 occurrence compile",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(kind=IRNodeKind.SECTION, label="1", text="old-1"),
                IRNode(kind=IRNodeKind.SECTION, label="2", text="old-2"),
            ),
        ),
    )
    first_op = LegalOperation(
        op_id="t1-op-1",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=first_address,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new-1"),
        source=OperationSource(statute_id="2024/t1", effective="2024-01-01"),
        group_id="t1-group",
    )
    second_op = LegalOperation(
        op_id="t1-op-2",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=second_address,
        payload=IRNode(kind=IRNodeKind.SECTION, label="2", text="new-2"),
        source=OperationSource(statute_id="2024/t1", effective="2024-01-01"),
        group_id="t1-group",
    )
    enacted_event = TemporalEvent(
        event_id="t1-event-enacted",
        kind="commence",
        scope=TemporalScope(
            target_statute=base.statute_id,
            exact_addresses=(first_address, second_address),
        ),
        effective="2024-01-01",
        group_id="t1-group",
        source=OperationSource(statute_id="2024/t1", effective="2024-01-01"),
    )
    draft_event = TemporalEvent(
        event_id="t1-event-draft",
        kind="commence",
        scope=TemporalScope(
            target_statute=base.statute_id,
            exact_addresses=(second_address,),
        ),
        effective="2024-01-01",
        source=OperationSource(
            statute_id="2024/t1-draft",
            effective="2024-01-01",
            authority_layer=DRAFT_AUTHORITY,
            branch_id="draft-t1",
        ),
    )
    result = compile_timelines_ex(
        base,
        [first_op, second_op],
        temporal_events=(enacted_event, draft_event),
        include_plan=True,
    )
    assert result.timeline_plan is not None
    operations = {item.reference.operation_id: item for item in result.timeline_plan.operations}
    assert operations["t1-op-1"].reference.occurrence_index == 0
    assert operations["t1-op-2"].reference.occurrence_index == 1
    events = {item.event_id: item for item in result.timeline_plan.events}
    assert events["t1-event-enacted"].excluded_authority_context is False
    assert events["t1-event-draft"].excluded_authority_context is True
    binding_seed_inputs: list[TimelineBindingSeedInput] = []
    binding_work_accounts: list[TimelineBindingWorkAccount] = []
    target_binding_accounts: list[TimelineTargetBindingAccount] = []
    version_seed_accounts: list[TimelineBoundVersionSeedAccount] = []
    version_execution_accounts: list[TimelineVersionExecutionAccount] = []
    version_index_accounts: list[TimelineVersionIndexAccount] = []
    compile_timelines_ex(
        base,
        [first_op, second_op],
        temporal_events=(enacted_event, draft_event),
        binding_seed_input_out=binding_seed_inputs,
        binding_work_account_out=binding_work_accounts,
        target_binding_account_out=target_binding_accounts,
        version_seed_account_out=version_seed_accounts,
        version_execution_account_out=version_execution_accounts,
        version_index_account_out=version_index_accounts,
    )
    assert len(binding_seed_inputs) == 1
    seed_input = binding_seed_inputs[0]
    assert seed_input.binds_targets is False
    assert seed_input.seeds_versions is False
    assert tuple(ref.occurrence_coordinate for ref in seed_input.accepted_operation_refs) == (0, 1)
    assert seed_input.excluded_operation_refs == ()
    assert tuple(ref.occurrence_coordinate for ref in seed_input.executable_event_refs) == (0,)
    assert tuple(ref.occurrence_coordinate for ref in seed_input.excluded_event_refs) == (1,)
    assert len(binding_work_accounts) == 1
    work_account = binding_work_accounts[0]
    assert work_account.binds_targets is False
    assert work_account.seeds_versions is False
    assert work_account.authorizes_mutation is False
    assert [item.disposition for item in work_account.operation_items] == [
        TimelineBindingWorkDisposition.REQUIRES_BINDING,
        TimelineBindingWorkDisposition.REQUIRES_BINDING,
    ]
    assert [item.named_source_target for item in work_account.operation_items] == [first_address, second_address]
    assert [item.disposition for item in work_account.event_items] == [
        TimelineBindingWorkDisposition.REQUIRES_BINDING,
        TimelineBindingWorkDisposition.EXCLUDED,
    ]
    assert len(target_binding_accounts) == 1
    target_account = target_binding_accounts[0]
    assert target_account.binds_targets is True
    assert target_account.seeds_versions is False
    assert target_account.authorizes_mutation is False
    assert [
        item.disposition for item in target_account.operation_bindings
    ] == [
        TimelineTargetBindingDisposition.BOUND,
        TimelineTargetBindingDisposition.BOUND,
    ]
    assert [
        None if item.named_binding is None else item.named_binding.bound_target
        for item in target_account.operation_bindings
    ] == [first_address, second_address]
    assert [
        item.disposition for item in target_account.event_bindings
    ] == [
        TimelineTargetBindingDisposition.NOT_REQUIRED,
        TimelineTargetBindingDisposition.EXCLUDED,
    ]
    assert len(version_seed_accounts) == 1
    seed_account = version_seed_accounts[0]
    assert seed_account.seeds_versions is True
    assert seed_account.binds_targets is False
    assert seed_account.authorizes_mutation is False
    assert [
        item.disposition for item in seed_account.operation_seeds
    ] == [
        TimelineVersionSeedDisposition.SEEDED,
        TimelineVersionSeedDisposition.SEEDED,
    ]
    assert [item.address for item in seed_account.operation_seeds] == [
        first_address,
        second_address,
    ]
    assert seed_account.operation_seeds[0].version is not None
    assert seed_account.operation_seeds[0].version.content is not None
    assert seed_account.operation_seeds[0].version.content.text == "old-1"
    assert seed_account.operation_seeds[1].version is not None
    assert seed_account.operation_seeds[1].version.content is not None
    assert seed_account.operation_seeds[1].version.content.text == "old-2"
    assert [
        item.disposition for item in seed_account.event_seeds
    ] == [
        TimelineVersionSeedDisposition.NOT_REQUIRED,
        TimelineVersionSeedDisposition.SKIPPED_EXCLUDED,
    ]
    assert len(version_execution_accounts) == 1
    execution_account = version_execution_accounts[0]
    assert type(execution_account) is TimelineVersionExecutionAccount
    assert execution_account.executes_versions is True
    assert execution_account.authorizes_mutation is False
    assert execution_account.binds_targets is False
    assert execution_account.seeds_versions is False
    assert [
        item.disposition for item in execution_account.operation_executions
    ] == [
        TimelineVersionExecutionDisposition.EXECUTED,
        TimelineVersionExecutionDisposition.EXECUTED,
    ]
    assert [item.write_address for item in execution_account.operation_executions] == [
        first_address,
        second_address,
    ]
    first_delta = execution_account.operation_executions[0].deltas[0].version
    second_delta = execution_account.operation_executions[1].deltas[0].version
    assert first_delta.content is not None
    assert first_delta.content.text == "new-1"
    assert second_delta.content is not None
    assert second_delta.content.text == "new-2"
    assert seed_account.operation_seeds[0].version is not None
    assert seed_account.operation_seeds[0].version.content is not None
    assert seed_account.operation_seeds[0].version.content.text == "old-1"
    assert [
        item.disposition for item in execution_account.event_executions
    ] == [
        TimelineVersionExecutionDisposition.SKIPPED_NOT_REQUIRED,
        TimelineVersionExecutionDisposition.SKIPPED_EXCLUDED,
    ]
    assert len(version_index_accounts) == 1
    index_account = version_index_accounts[0]
    assert type(index_account) is TimelineVersionIndexAccount
    assert index_account.indexes_versions is True
    assert index_account.executes_versions is False
    assert index_account.authorizes_mutation is False
    assert index_account.binds_targets is False
    assert index_account.seeds_versions is False
    assert [
        item.disposition for item in index_account.operation_items
    ] == [
        TimelineVersionIndexDisposition.INDEXED,
        TimelineVersionIndexDisposition.INDEXED,
    ]
    assert [item.address for item in index_account.operation_items] == [
        first_address,
        second_address,
    ]
    assert index_account.operation_items[0].version is first_delta
    assert index_account.operation_items[1].version is second_delta
    assert [
        item.disposition for item in index_account.event_items
    ] == [
        TimelineVersionIndexDisposition.SKIPPED_NOT_REQUIRED,
        TimelineVersionIndexDisposition.SKIPPED_EXCLUDED,
    ]
    assert tuple(item.occurrence_index for item in result.timeline_plan.selected_operation_order) == tuple(
        ref.occurrence_coordinate for ref in seed_input.accepted_operation_refs
    )
    first_content = result.timelines[first_address].versions[-1].content
    second_content = result.timelines[second_address].versions[-1].content
    assert first_content is not None
    assert first_content.text == "new-1"
    assert second_content is not None
    assert second_content.text == "new-2"


def test_compile_timelines_records_write_family_payload_failure_on_executor() -> None:
    from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation
    from lawvm.core.provenance import OperationSource
    from lawvm.core.semantic_types import IRNodeKind, StructuralAction
    from lawvm.core.temporal import ActivationRule, TemporalEvent, TemporalScope
    from lawvm.core.timeline import compile_timelines_ex

    address = LegalAddress(path=(("section", "1"),))
    base = IRStatute(
        statute_id="test/t-version-exec-missing",
        title="Version execution missing payload",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),),
        ),
    )
    operation = LegalOperation(
        op_id="missing-payload-op",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=address,
        payload=None,
        source=OperationSource(statute_id="2024/missing", effective="2024-01-01"),
        group_id="missing-group",
    )
    event = TemporalEvent(
        event_id="missing-event",
        kind="commence",
        scope=TemporalScope(target_statute=base.statute_id, exact_addresses=(address,)),
        effective="2024-01-01",
        group_id="missing-group",
        source=OperationSource(statute_id="2024/missing", effective="2024-01-01"),
        activation_rule=ActivationRule(
            kind="fixed_date",
            effective_date="2024-01-01",
        ),
    )
    version_execution_accounts: list[TimelineVersionExecutionAccount] = []
    version_index_accounts: list[TimelineVersionIndexAccount] = []
    compiled = compile_timelines_ex(
        base,
        [operation],
        temporal_events=(event,),
        version_execution_account_out=version_execution_accounts,
        version_index_account_out=version_index_accounts,
    )
    assert len(version_execution_accounts) == 1
    execution = version_execution_accounts[0].operation_executions[0]
    assert execution.disposition is TimelineVersionExecutionDisposition.FAILED_MISSING_PAYLOAD
    assert execution.authorizes_mutation is False
    assert execution.deltas == ()
    assert any(issue.kind == "missing_replace_payload" for issue in compiled.issues)
    assert len(version_index_accounts) == 1
    assert (
        version_index_accounts[0].operation_items[0].disposition
        is TimelineVersionIndexDisposition.SKIPPED_FAILED
    )
    assert version_index_accounts[0].authorizes_mutation is False
    latest = compiled.timelines[address].versions[-1].content
    assert latest is not None
    assert latest.text == "old"


def test_complete_version_index_conserves_base_operation_and_event_receipts() -> None:
    """Complete version-index finalization has one owner.

    The canonical complete index conserves the base-seed population
    (declared, not fabricated), conserves the exact legacy operation/event
    items 1:1, binds the complete-history-input root, and proves
    migration/contribution receipts empty by construction.
    """
    from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation
    from lawvm.core.provenance import OperationSource
    from lawvm.core.semantic_types import IRNodeKind, StructuralAction
    from lawvm.core.temporal import TemporalEvent, TemporalScope
    from lawvm.core.timeline import compile_timelines_ex
    from lawvm.core.timeline_occurrence import (
        TimelineHistoryOriginKind,
    )

    first_address = LegalAddress(path=(("section", "1"),))
    second_address = LegalAddress(path=(("section", "2"),))
    base = IRStatute(
        statute_id="test/t-complete-index",
        title="Complete version index",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(kind=IRNodeKind.SECTION, label="1", text="old-1"),
                IRNode(kind=IRNodeKind.SECTION, label="2", text="old-2"),
            ),
        ),
    )
    operation = LegalOperation(
        op_id="ci-op-1",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=first_address,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new-1"),
        source=OperationSource(statute_id="2024/ci", effective="2024-01-01"),
        group_id="ci-group",
    )
    event = TemporalEvent(
        event_id="ci-event",
        kind="commence",
        scope=TemporalScope(target_statute=base.statute_id, exact_addresses=(second_address,)),
        effective="2024-01-01",
        group_id="ci-group",
    )
    version_index_accounts: list[TimelineVersionIndexAccount] = []
    complete_version_index_accounts: list[TimelineCompleteVersionIndexAccount] = []
    compiled = compile_timelines_ex(
        base,
        [operation],
        temporal_events=(event,),
        include_plan=True,
        version_index_account_out=version_index_accounts,
        complete_version_index_account_out=complete_version_index_accounts,
    )
    assert compiled.base_seed_account is not None
    assert compiled.base_seed_account.seeded_address_count == 2
    assert len(compiled.base_seed_account.seeded_occurrence_roots) == 2
    assert len(complete_version_index_accounts) == 1
    complete_account = complete_version_index_accounts[0]
    legacy_account = version_index_accounts[0]
    assert compiled.complete_history_input_account is not None

    assert complete_account.legacy_index_account is legacy_account
    assert (
        complete_account.complete_history_input_root
        == compiled.complete_history_input_account.account_root
    )
    assert len(complete_account.base_receipts) == 2
    assert all(
        receipt.population_kind is TimelineHistoryOriginKind.BASE_VERSION
        for receipt in complete_account.base_receipts
    )
    assert [receipt.sequence for receipt in complete_account.base_receipts] == [0, 1]
    assert len(complete_account.operation_receipts) == len(legacy_account.operation_items)
    assert len(complete_account.event_receipts) == len(legacy_account.event_items)
    assert complete_account.migration_receipts == ()
    assert complete_account.contribution_receipts == ()
    assert _complete_index_root(complete_account).startswith("sha256:")
    assert _complete_index_root(complete_account) != legacy_account.input_account_root
    assert (
        _complete_index_root(complete_account)
        != compiled.complete_history_input_account.account_root
    )
    # The carrier has no permission-shaped surface and no public schema or
    # ``to_wire`` projection.
    _assert_timeline_carrier_has_no_authority_surface(complete_account)
    assert not complete_account.schema.startswith("lawvm.")


def test_complete_version_index_rejects_nonempty_migration_or_contribution_receipts() -> None:
    """The current policy rejects nonempty migration/contribution populations."""
    from lawvm.core.ir import IRNode, IRStatute
    from lawvm.core.semantic_types import IRNodeKind
    from lawvm.core.timeline import compile_timelines_ex
    from lawvm.core.timeline_occurrence import (
        TimelineCompleteVersionIndexAccount,
        TimelineHistoryOccurrenceReceipt,
        TimelineHistoryOriginKind,
        TimelineVersionIndexDisposition,
        _finalized_map_root,
    )

    base = IRStatute(
        statute_id="test/t-complete-index-empty",
        title="Empty complete index",
        body=IRNode(kind=IRNodeKind.BODY),
    )
    version_index_accounts: list[TimelineVersionIndexAccount] = []
    compiled = compile_timelines_ex(base, [], version_index_account_out=version_index_accounts)
    legacy_account = version_index_accounts[0]
    assert legacy_account.operation_items == ()
    assert legacy_account.event_items == ()
    assert compiled.complete_history_input_account is not None
    complete_root = compiled.complete_history_input_account.account_root
    finalized_map_root = _finalized_map_root(compiled.timelines)

    stray_receipt = TimelineHistoryOccurrenceReceipt(
        population_kind=TimelineHistoryOriginKind.MIGRATION_PRODUCED,
        disposition=TimelineVersionIndexDisposition.INDEXED,
        sequence=0,
        occurrence_root=_ROOT_B,
    )
    with pytest.raises(ValueError, match="declared but proved empty by the current policy"):
        TimelineCompleteVersionIndexAccount(
            legacy_index_account=legacy_account,
            complete_history_input_root=complete_root,
            finalized_map_root=finalized_map_root,
            migration_receipts=(stray_receipt,),
        )
    contribution_receipt = TimelineHistoryOccurrenceReceipt(
        population_kind=TimelineHistoryOriginKind.COMMITTED_CONTRIBUTION,
        disposition=TimelineVersionIndexDisposition.INDEXED,
        sequence=0,
        occurrence_root=_ROOT_B,
    )
    with pytest.raises(ValueError, match="declared but must be empty under the current policy"):
        TimelineCompleteVersionIndexAccount(
            legacy_index_account=legacy_account,
            complete_history_input_root=complete_root,
            finalized_map_root=finalized_map_root,
            contribution_receipts=(contribution_receipt,),
        )


def test_occurrence_root_distinguishes_cross_source_equal_content_rows() -> None:
    """Cross-source equal-content occurrences never collide.

    Two operations from distinct source instruments that land equal
    effective/enacted/content at the same address must still receive
    distinct occurrence roots (source/instrument identity is part of the
    root), even though they remain live PIT conflicts.
    """
    from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation
    from lawvm.core.provenance import OperationSource
    from lawvm.core.semantic_types import IRNodeKind, StructuralAction
    from lawvm.core.temporal import TemporalEvent, TemporalScope
    from lawvm.core.timeline import compile_timelines_ex

    address = LegalAddress(path=(("section", "1"),))
    base = IRStatute(
        statute_id="test/cross-source-equal-content",
        title="Cross-source equal content",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),),
        ),
    )
    operations = [
        LegalOperation(
            op_id="left-op",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=address,
            payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="equal content"),
            source=OperationSource(statute_id="2023/10", effective="2024-01-01"),
            group_id="g:left",
        ),
        LegalOperation(
            op_id="right-op",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=address,
            payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="equal content"),
            source=OperationSource(statute_id="2023/11", effective="2024-01-01"),
            group_id="g:right",
        ),
    ]
    events = tuple(
        TemporalEvent(
            event_id=f"{op.group_id}:commence",
            kind="commence",
            group_id=op.group_id,
            effective="2024-01-01",
            scope=TemporalScope(target_statute=base.statute_id),
            source=op.source,
        )
        for op in operations
    )
    complete_accounts: list[TimelineCompleteVersionIndexAccount] = []
    compiled = compile_timelines_ex(
        base,
        operations,
        temporal_events=events,
        complete_version_index_account_out=complete_accounts,
    )
    complete_account = complete_accounts[0]
    assert len(complete_account.operation_receipts) == 2
    roots = {receipt.occurrence_root for receipt in complete_account.operation_receipts}
    assert len(roots) == 2, "cross-source equal-content rows collided on one root"
    # Cross-source equal-content rows remain live PIT conflicts.
    from lawvm.core.timeline_selection import select_active_version_ex

    selection = select_active_version_ex(compiled.timelines[address], "2024-06-01")
    assert selection.selection_status == "ambiguous_equal_rank"
    assert any(
        conflict.conflict_kind == "cross_source_same_moment"
        for conflict in selection.precedence_conflicts
    )


def test_occurrence_root_distinguishes_skipped_unbound_cross_source_rows() -> None:
    """Skipped rows retain distinct intrinsic identity.

    Two operations with distinct source instruments and distinct missing
    subjects that both land as ``skipped_unbound`` must receive distinct
    occurrence roots — identity remains available off the indexed path.
    """
    from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation
    from lawvm.core.provenance import OperationSource
    from lawvm.core.semantic_types import IRNodeKind, StructuralAction
    from lawvm.core.timeline import compile_timelines_ex
    from lawvm.core.timeline_occurrence import (
        TimelineVersionIndexDisposition,
    )

    missing_left = LegalAddress(path=(("section", "99"),))
    missing_right = LegalAddress(path=(("section", "98"),))
    base = IRStatute(
        statute_id="test/skipped-unbound-identity",
        title="Skipped unbound identity",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="only-one"),),
        ),
    )
    operations = [
        LegalOperation(
            op_id="skip-left",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=missing_left,
            payload=IRNode(kind=IRNodeKind.SECTION, label="99", text="left"),
            source=OperationSource(statute_id="2023/90", effective="2024-01-01"),
            group_id="g:skip-left",
        ),
        LegalOperation(
            op_id="skip-right",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=missing_right,
            payload=IRNode(kind=IRNodeKind.SECTION, label="98", text="right"),
            source=OperationSource(statute_id="2023/91", effective="2024-01-01"),
            group_id="g:skip-right",
        ),
    ]
    complete_accounts: list[TimelineCompleteVersionIndexAccount] = []
    compile_timelines_ex(
        base,
        operations,
        complete_version_index_account_out=complete_accounts,
    )
    complete_account = complete_accounts[0]
    skipped = [
        (item, receipt)
        for item, receipt in zip(
            complete_account.legacy_index_account.operation_items,
            complete_account.operation_receipts,
            strict=True,
        )
        if item.disposition is TimelineVersionIndexDisposition.SKIPPED_UNBOUND
    ]
    assert len(skipped) >= 2
    roots = {receipt.occurrence_root for _item, receipt in skipped}
    assert len(roots) == len(skipped), (
        "skipped_unbound rows with distinct source/subject collided on one root"
    )


def test_complete_version_index_is_live_with_include_plan_false_and_no_sink() -> None:
    """Complete-index production remains live without optional observers.

    ``include_plan=False`` and omitting every observation sink must still
    attach the always-live complete version-index owner on the result.
    """
    from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation
    from lawvm.core.provenance import OperationSource
    from lawvm.core.semantic_types import IRNodeKind, StructuralAction
    from lawvm.core.timeline import compile_timelines_ex

    address = LegalAddress(path=(("section", "1"),))
    base = IRStatute(
        statute_id="test/complete-index-no-sink",
        title="Complete index no sink",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),),
        ),
    )
    operation = LegalOperation(
        op_id="no-sink-op",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=address,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new"),
        source=OperationSource(statute_id="2024/no-sink", effective="2024-01-01"),
        group_id="g:no-sink",
    )
    compiled = compile_timelines_ex(base, [operation], include_plan=False)
    assert compiled.complete_version_index_account is not None
    assert compiled.complete_history_input_account is not None
    assert (
        compiled.complete_version_index_account.complete_history_input_root
        == compiled.complete_history_input_account.account_root
    )
    _assert_timeline_carrier_has_no_authority_surface(
        compiled.complete_version_index_account
    )
    _assert_timeline_carrier_has_no_authority_surface(
        compiled.complete_history_input_account
    )


@pytest.mark.parametrize(
    "carrier_index",
    range(9),
    ids=[
        "order_policy",
        "contribution_policy",
        "pit_phase_evaluation",
        "compile_phase_evaluation",
        "occurrence_receipt",
        "candidate_occurrence",
        "complete_history_input_account",
        "complete_version_index_account",
        "version_index_finalization",
    ],
)
def test_timeline_carriers_have_no_forbidden_authority_members(
    carrier_index: int,
) -> None:
    """Exhaustive forbidden-member gate over every new timeline carrier."""

    carriers = _timeline_carrier_samples()
    assert len(carriers) == 9
    _assert_timeline_carrier_has_no_authority_surface(carriers[carrier_index])
    assert "authorizes_operation_execution" in _TIMELINE_CARRIER_FORBIDDEN_AUTHORITY_MEMBERS


def _project_timeline_regression_surfaces(compiled, pit):
    from lawvm.core.ir_helpers import irnode_content_hash

    def timeline_projection(timelines):
        rows = []
        for addr in sorted(timelines, key=lambda a: str(a)):
            tl = timelines[addr]
            rows.append(
                {
                    "address": {
                        "path": [[k, l] for k, l in addr.path],
                        "ordinals": [list(p) for p in addr.ordinals],
                        "root": addr.root,
                        "special": addr.special.value if addr.special else None,
                    },
                    "versions": [
                        {
                            "effective": v.effective,
                            "enacted": v.enacted,
                            "expires": v.expires,
                            "content_hash": v.content_hash,
                            "variant_kind": v.variant_kind,
                            "operation_sequence": v.operation_sequence,
                            "source_statute_id": (
                                None if v.source is None else v.source.statute_id
                            ),
                        }
                        for v in tl.versions
                    ],
                }
            )
        return rows

    import json

    from lawvm.substrate.canonical_json import canonical_json_bytes

    vi = compiled.version_index_account
    body = {
        "fixture_provenance": {
            "accounting": "timelines_issues_accounts_wire_artifact_pit",
            "kind": "current_regression_witness",
            "source": "compile_timelines_ex+materialize_pit_ex",
            "surface": "timeline_projection",
        },
        "timelines": timeline_projection(compiled.timelines),
        "issues": [
            {"kind": i.kind, "blocking": i.blocking, "message": i.message}
            for i in compiled.issues
        ],
        "legacy_input_root": (
            compiled.input_account.account_root if compiled.input_account else None
        ),
        "legacy_input_wire": (
            compiled.input_account.to_wire() if compiled.input_account else None
        ),
        "legacy_index_projection": {
            "input_account_root": None if vi is None else vi.input_account_root,
            "operation_item_count": 0 if vi is None else len(vi.operation_items),
            "event_item_count": 0 if vi is None else len(vi.event_items),
            "operation_dispositions": (
                []
                if vi is None
                else [item.disposition.value for item in vi.operation_items]
            ),
            "event_dispositions": (
                []
                if vi is None
                else [item.disposition.value for item in vi.event_items]
            ),
        },
        "wire_artifact_payload": compiled.to_wire_artifact().payload,
        "pit": {
            "body_hash": (
                None
                if pit.statute is None
                else irnode_content_hash(pit.statute.body)
            ),
            "issues": [
                {"kind": i.kind, "blocking": i.blocking, "message": i.message}
                for i in pit.issues
            ],
            "pit_body_text": (
                None
                if pit.statute is None
                else [
                    {"label": child.label, "text": child.text}
                    for child in pit.statute.body.children
                ]
            ),
        },
    }
    # Canonical JSON round-trip collapses tuple/list empty containers so the
    # The live projection compares exactly to the current regression witness.
    return json.loads(canonical_json_bytes(body).decode("utf-8"))


def test_timeline_projection_regression_witness() -> None:
    """Current regression witness for the timeline projection surfaces."""
    import json
    from pathlib import Path

    from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation
    from lawvm.core.provenance import OperationSource
    from lawvm.core.semantic_types import IRNodeKind, StructuralAction
    from lawvm.core.temporal import TemporalEvent, TemporalScope
    from lawvm.core.timeline import compile_timelines_ex, materialize_pit_ex
    from lawvm.substrate.canonical_json import canonical_json_bytes

    fixture_path = (
        Path(__file__).resolve().parent
        / "data"
        / "timeline_projection_regression_current.json"
    )
    frozen = json.loads(fixture_path.read_text(encoding="utf-8"))
    assert frozen["fixture_provenance"]["kind"] == "current_regression_witness"

    address = LegalAddress(path=(("section", "1"),))
    base = IRStatute(
        statute_id="test/timeline-projection-regression",
        title="Timeline projection regression witness",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),),
        ),
    )
    operation = LegalOperation(
        op_id="timeline-projection-op",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=address,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new"),
        source=OperationSource(
            statute_id="2024/timeline-projection", effective="2024-01-01"
        ),
        group_id="g:timeline-projection",
    )
    events = (
        TemporalEvent(
            event_id="g:timeline-projection:commence",
            kind="commence",
            group_id="g:timeline-projection",
            effective="2024-01-01",
            scope=TemporalScope(target_statute=base.statute_id),
            source=operation.source,
        ),
    )
    compiled = compile_timelines_ex(
        base, [operation], temporal_events=events, include_plan=True
    )
    pit = materialize_pit_ex(compiled.timelines, "2024-06-01", base=base)
    observed = _project_timeline_regression_surfaces(compiled, pit)
    assert canonical_json_bytes(observed) == canonical_json_bytes(frozen)
    for key in (
        "timelines",
        "issues",
        "legacy_input_root",
        "legacy_input_wire",
        "legacy_index_projection",
        "wire_artifact_payload",
        "pit",
    ):
        assert observed[key] == frozen[key], key


def test_finalize_rejects_missing_or_mismatched_complete_history_input_account() -> None:
    """Finalization binds the typed account and rejects missing or mismatched roots."""
    from typing import cast

    from lawvm.core.ir import IRNode, IRStatute
    from lawvm.core.semantic_types import IRNodeKind
    from lawvm.core.timeline import compile_timelines, compile_timelines_ex
    from lawvm.core.timeline_occurrence import (
        TimelineHistoryBaseOccurrencePopulation,
        TimelineHistoryEmptyDeclaredPopulation,
        TimelineHistoryEventOccurrencePopulation,
        TimelineHistoryOriginKind,
        finalize_timeline_version_index,
    )
    from lawvm.core.timeline_results import TimelineCompleteHistoryInputAccount

    base = IRStatute(
        statute_id="test/finalize-missing-root",
        title="Finalize missing root",
        body=IRNode(kind=IRNodeKind.BODY),
    )
    execution_accounts: list = []
    compiled = compile_timelines_ex(
        base, [], version_execution_account_out=execution_accounts
    )
    assert compiled.complete_history_input_account is not None
    account = compiled.complete_history_input_account
    empty_migration = TimelineHistoryEmptyDeclaredPopulation(
        kind=TimelineHistoryOriginKind.MIGRATION_PRODUCED
    )
    empty_contribution = TimelineHistoryEmptyDeclaredPopulation(
        kind=TimelineHistoryOriginKind.COMMITTED_CONTRIBUTION
    )
    empty_events = TimelineHistoryEventOccurrencePopulation.build(
        events=(),
        complete_history_input_root=account.account_root,
        input_account_root=account.legacy_input_account.account_root,
    )
    empty_base = TimelineHistoryBaseOccurrencePopulation.build(
        occurrence_roots=(),
        complete_history_input_root=account.account_root,
        input_account_root=account.legacy_input_account.account_root,
    )
    with pytest.raises(TypeError, match="TimelineCompleteHistoryInputAccount"):
        finalize_timeline_version_index(
            timelines=compiled.timelines,
            execution_account=execution_accounts[0],
            complete_history_input_account=cast(
                TimelineCompleteHistoryInputAccount,
                "sha256:" + ("aa" * 32),
            ),
            base_population=empty_base,
            event_population=empty_events,
            migration_population=empty_migration,
            contribution_population=empty_contribution,
            produced_version_ledger=_require_produced_version_ledger(compiled),
            join_populations=_require_join_populations(compiled),
        )
    other = compile_timelines_ex(
        IRStatute(
            statute_id="test/finalize-other-root",
            title="Other",
            body=IRNode(kind=IRNodeKind.BODY),
        ),
        [],
    )
    assert other.complete_history_input_account is not None
    with pytest.raises(ValueError, match="legacy root does not join"):
        finalize_timeline_version_index(
            timelines=compiled.timelines,
            execution_account=execution_accounts[0],
            complete_history_input_account=other.complete_history_input_account,
            base_population=empty_base,
            event_population=empty_events,
            migration_population=empty_migration,
            contribution_population=empty_contribution,
            produced_version_ledger=_require_produced_version_ledger(compiled),
            join_populations=_require_join_populations(compiled),
        )
    # Production path: syntactically valid but mismatched root is rejected.
    wrong_root = "sha256:" + ("ab" * 32)
    assert wrong_root != account.account_root
    with pytest.raises(ValueError, match="does not match the typed"):
        compile_timelines(
            base,
            [],
            complete_history_input_root=wrong_root,
        )
    # Exact typed account still finalizes.
    finalization = finalize_timeline_version_index(
        timelines=compiled.timelines,
        execution_account=execution_accounts[0],
        complete_history_input_account=account,
        base_population=empty_base,
        event_population=empty_events,
        migration_population=empty_migration,
        contribution_population=empty_contribution,
        produced_version_ledger=_require_produced_version_ledger(compiled),
        join_populations=_require_join_populations(compiled),
    )
    assert (
        finalization.complete_index_account.complete_history_input_root
        == account.account_root
    )


def test_compile_rejects_foreign_typed_complete_history_input_account() -> None:
    """A foreign typed account is rejected even without raw roots."""
    from lawvm.core.ir import IRNode, IRStatute
    from lawvm.core.semantic_types import IRNodeKind
    from lawvm.core.timeline import compile_timelines, compile_timelines_ex

    base_a = IRStatute(
        statute_id="test/foreign-account-a",
        title="A",
        body=IRNode(kind=IRNodeKind.BODY),
    )
    base_b = IRStatute(
        statute_id="test/foreign-account-b",
        title="B",
        body=IRNode(kind=IRNodeKind.BODY),
    )
    foreign = compile_timelines_ex(base_b, []).complete_history_input_account
    assert foreign is not None
    with pytest.raises(ValueError, match="does not match the rebuilt"):
        compile_timelines(
            base_a,
            [],
            complete_history_input_account=foreign,
        )


def test_finalize_rejects_empty_or_wrong_base_and_event_populations() -> None:
    """Empty or wrong base/event populations are rejected at finalization."""
    from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation
    from lawvm.core.provenance import OperationSource
    from lawvm.core.semantic_types import IRNodeKind, StructuralAction
    from lawvm.core.temporal import TemporalEvent, TemporalScope
    from lawvm.core.timeline import (
        compile_timelines_ex,
        _timeline_base_seed_occurrence_roots,
    )
    from lawvm.core.timeline_occurrence import (
        TimelineHistoryBaseOccurrencePopulation,
        TimelineHistoryEmptyDeclaredPopulation,
        TimelineHistoryEventOccurrencePopulation,
        TimelineHistoryOriginKind,
        finalize_timeline_version_index,
    )

    address = LegalAddress(path=(("section", "1"),))
    base = IRStatute(
        statute_id="test/pop-join",
        title="Pop join",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),),
        ),
    )
    operation = LegalOperation(
        op_id="pop-op",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=address,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new"),
        source=OperationSource(statute_id="2024/pop", effective="2024-01-01"),
        group_id="g:pop",
    )
    event = TemporalEvent(
        event_id="g:pop:commence",
        kind="commence",
        group_id="g:pop",
        effective="2024-01-01",
        scope=TemporalScope(target_statute=base.statute_id),
        source=operation.source,
    )
    execution_accounts: list = []
    compiled = compile_timelines_ex(
        base,
        [operation],
        temporal_events=(event,),
        version_execution_account_out=execution_accounts,
    )
    account = compiled.complete_history_input_account
    assert account is not None
    empty_migration = TimelineHistoryEmptyDeclaredPopulation(
        kind=TimelineHistoryOriginKind.MIGRATION_PRODUCED
    )
    empty_contribution = TimelineHistoryEmptyDeclaredPopulation(
        kind=TimelineHistoryOriginKind.COMMITTED_CONTRIBUTION
    )
    good_base = TimelineHistoryBaseOccurrencePopulation.build(
        occurrence_roots=_timeline_base_seed_occurrence_roots(
            base, label_norm=None
        ),
        complete_history_input_root=account.account_root,
        input_account_root=account.legacy_input_account.account_root,
    )
    good_events = TimelineHistoryEventOccurrencePopulation.build(
        events=(event,),
        complete_history_input_root=account.account_root,
        input_account_root=account.legacy_input_account.account_root,
    )
    with pytest.raises(ValueError, match="base population occurrence roots"):
        finalize_timeline_version_index(
            timelines=compiled.timelines,
            execution_account=execution_accounts[0],
            complete_history_input_account=account,
            base_population=TimelineHistoryBaseOccurrencePopulation.build(
                occurrence_roots=(),
                complete_history_input_root=account.account_root,
                input_account_root=account.legacy_input_account.account_root,
            ),
            event_population=good_events,
            migration_population=empty_migration,
            contribution_population=empty_contribution,
            produced_version_ledger=_require_produced_version_ledger(compiled),
            join_populations=_require_join_populations(compiled),
        )
    with pytest.raises(ValueError, match="event population row_count"):
        finalize_timeline_version_index(
            timelines=compiled.timelines,
            execution_account=execution_accounts[0],
            complete_history_input_account=account,
            base_population=good_base,
            event_population=TimelineHistoryEventOccurrencePopulation.build(
                events=(),
                complete_history_input_root=account.account_root,
                input_account_root=account.legacy_input_account.account_root,
            ),
            migration_population=empty_migration,
            contribution_population=empty_contribution,
            produced_version_ledger=_require_produced_version_ledger(compiled),
            join_populations=_require_join_populations(compiled),
        )
    # Direct construction with a mismatched timeline map is rejected.
    good = finalize_timeline_version_index(
        timelines=compiled.timelines,
        execution_account=execution_accounts[0],
        complete_history_input_account=account,
        base_population=good_base,
        event_population=good_events,
        migration_population=empty_migration,
        contribution_population=empty_contribution,
        produced_version_ledger=_require_produced_version_ledger(compiled),
        join_populations=_require_join_populations(compiled),
    )
    from lawvm.core.timeline_occurrence import TimelineVersionIndexFinalization

    with pytest.raises(ValueError, match="timelines map is missing"):
        TimelineVersionIndexFinalization(
            timelines={},
            legacy_index_account=good.legacy_index_account,
            complete_index_account=good.complete_index_account,
            produced_version_ledger=_require_produced_version_ledger(good),
            join_populations=_require_join_populations(good),
            base_population=good.base_population,
        )



def test_event_index_join_rejects_foreign_reordered_base() -> None:
    """Foreign same-count events and reordered bases use event-index joins."""
    from lawvm.core.branch_authority import BranchContext
    from lawvm.core.ir import (
        IRNode,
        IRStatute,
        LegalAddress,
        LegalOperation,
        ProvisionTimeline,
        ProvisionVersion,
    )
    from lawvm.core.ir_helpers import irnode_content_hash
    from lawvm.core.provenance import OperationSource
    from lawvm.core.semantic_types import IRNodeKind, StructuralAction
    from lawvm.core.temporal import TemporalEvent, TemporalScope
    from lawvm.core.timeline import (
        _timeline_base_seed_occurrence_roots,
        compile_timelines_ex,
    )
    from lawvm.core.timeline_occurrence import (
        TimelineBindingSeedInput,
        TimelineCompleteVersionIndexAccount,
        TimelineHistoryBaseOccurrencePopulation,
        TimelineHistoryEmptyDeclaredPopulation,
        TimelineHistoryEventOccurrencePopulation,
        TimelineHistoryOccurrenceReceipt,
        TimelineHistoryOriginKind,
        TimelineInputOccurrenceRef,
        TimelineInputPopulationKind,
        TimelineSnapshotOwnership,
        TimelineVersionDelta,
        TimelineVersionExecution,
        TimelineVersionExecutionAccount,
        TimelineVersionExecutionDisposition,
        TimelineVersionIndexAccount,
        TimelineVersionIndexDisposition,
        TimelineVersionIndexFinalization,
        TimelineVersionIndexItem,
        _finalized_map_root,
        bind_timeline_binding_work_account,
        consume_timeline_binding_seed_input,
        finalize_timeline_version_index,
        seed_timeline_target_binding_account,
    )
    from lawvm.core.timeline_plan import TimelineCompilationPlan, TimelinePlanEvent

    address = LegalAddress(path=(("section", "1"),))
    second = LegalAddress(path=(("section", "2"),))
    base = IRStatute(
        statute_id="test/event-index-joins",
        title="Event-index joins",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(kind=IRNodeKind.SECTION, label="1", text="a"),
                IRNode(kind=IRNodeKind.SECTION, label="2", text="b"),
            ),
        ),
    )
    operation = LegalOperation(
        op_id="event-index-join-op",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=address,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new"),
        source=OperationSource(statute_id="2024/event-index", effective="2024-01-01"),
        group_id="g:event-index",
    )
    event = TemporalEvent(
        event_id="g:event-index:commence",
        kind="commence",
        group_id="g:event-index",
        effective="2024-01-01",
        scope=TemporalScope(target_statute=base.statute_id),
        source=operation.source,
    )
    foreign_event = TemporalEvent(
        event_id="foreign:commence",
        kind="commence",
        group_id="foreign",
        effective="2024-01-01",
        scope=TemporalScope(target_statute=base.statute_id),
        source=OperationSource(statute_id="2024/foreign", effective="2024-01-01"),
    )
    execution_accounts: list = []
    compiled = compile_timelines_ex(
        base,
        [operation],
        temporal_events=(event,),
        version_execution_account_out=execution_accounts,
    )
    account = compiled.complete_history_input_account
    assert account is not None
    empty_migration = TimelineHistoryEmptyDeclaredPopulation(
        kind=TimelineHistoryOriginKind.MIGRATION_PRODUCED
    )
    empty_contribution = TimelineHistoryEmptyDeclaredPopulation(
        kind=TimelineHistoryOriginKind.COMMITTED_CONTRIBUTION
    )
    good_base = TimelineHistoryBaseOccurrencePopulation.build(
        occurrence_roots=_timeline_base_seed_occurrence_roots(
            base, label_norm=None
        ),
        complete_history_input_root=account.account_root,
        input_account_root=account.legacy_input_account.account_root,
    )
    good_events = TimelineHistoryEventOccurrencePopulation.build(
        events=(event,),
        complete_history_input_root=account.account_root,
        input_account_root=account.legacy_input_account.account_root,
    )
    foreign_events = TimelineHistoryEventOccurrencePopulation.build(
        events=(foreign_event,),
        complete_history_input_root=account.account_root,
        input_account_root=account.legacy_input_account.account_root,
    )
    with pytest.raises(ValueError, match="exact ordered event tuple"):
        finalize_timeline_version_index(
            timelines=compiled.timelines,
            execution_account=execution_accounts[0],
            complete_history_input_account=account,
            base_population=good_base,
            event_population=foreign_events,
            migration_population=empty_migration,
            contribution_population=empty_contribution,
            produced_version_ledger=_require_produced_version_ledger(compiled),
            join_populations=_require_join_populations(compiled),
        )
    assert len(good_base.occurrence_roots) >= 2
    reordered_base = TimelineHistoryBaseOccurrencePopulation.build(
        occurrence_roots=tuple(reversed(good_base.occurrence_roots)),
        complete_history_input_root=account.account_root,
        input_account_root=account.legacy_input_account.account_root,
    )
    with pytest.raises(ValueError, match="exact order"):
        finalize_timeline_version_index(
            timelines=compiled.timelines,
            execution_account=execution_accounts[0],
            complete_history_input_account=account,
            base_population=reordered_base,
            event_population=good_events,
            migration_population=empty_migration,
            contribution_population=empty_contribution,
            produced_version_ledger=_require_produced_version_ledger(compiled),
            join_populations=_require_join_populations(compiled),
        )

    # Indexed event-item map joins: missing / mutated / wrong-with-extra address.
    root = "sha256:" + ("71" * 32)
    content = IRNode(kind=IRNodeKind.SECTION, label="1", text="indexed-event")
    version = ProvisionVersion(
        effective="2024-01-01",
        enacted="2024-01-01",
        content=content,
        content_hash=irnode_content_hash(content),
        snapshot_ownership=TimelineSnapshotOwnership.NODE_ONLY.value,
    )
    plan_event = TimelinePlanEvent(
        event_id="indexed-event",
        kind="commence",
        effective="2024-01-01",
        expires="",
        source_statute="2024/indexed-event",
        binding_mode="standalone",
        selected=True,
        standalone=True,
        excluded_authority_context=False,
        occurrence_coordinate=0,
        authority_context=BranchContext(),
    )
    plan = TimelineCompilationPlan(
        input_account_root=root,
        observation_status="complete",
        declared_population_status="complete",
        identity_capture_status="complete",
        execution_observation_status="not_observed",
        operations=(),
        events=(plan_event,),
        migrations=(),
        selected_operation_order=(),
        standalone_event_ids=("indexed-event",),
        dependencies=(),
    )
    event_ref = TimelineInputOccurrenceRef(
        input_account_root=root,
        population_kind=TimelineInputPopulationKind.TEMPORAL_EVENT,
        occurrence_coordinate=0,
    )
    work = consume_timeline_binding_seed_input(
        TimelineBindingSeedInput(
            prewrite_plan=plan,
            input_account_root=root,
            accepted_operation_refs=(),
            withheld_operation_refs=(),
            excluded_operation_refs=(),
            executable_event_refs=(event_ref,),
            excluded_event_refs=(),
        )
    )
    seeded = seed_timeline_target_binding_account(
        bind_timeline_binding_work_account(work, owned_addresses={}),
        versions_by_address={},
    )
    execution = TimelineVersionExecution(
        seed=seeded.event_seeds[0],
        disposition=TimelineVersionExecutionDisposition.EXECUTED,
        write_address=address,
        deltas=(TimelineVersionDelta(address=address, version=version),),
    )
    index_account = TimelineVersionIndexAccount(
        execution_account=TimelineVersionExecutionAccount(
            seed_account=seeded,
            input_account_root=root,
            operation_executions=(),
            event_executions=(execution,),
        ),
        input_account_root=root,
        operation_items=(),
        event_items=(
            TimelineVersionIndexItem(
                execution=execution,
                disposition=TimelineVersionIndexDisposition.INDEXED,
                address=address,
                version=version,
                snapshot_ownership=TimelineSnapshotOwnership.NODE_ONLY,
            ),
        ),
    )
    receipt = TimelineHistoryOccurrenceReceipt(
        population_kind=TimelineHistoryOriginKind.TEMPORAL_EVENT,
        disposition=TimelineVersionIndexDisposition.INDEXED,
        sequence=0,
        occurrence_root=root,
    )
    joined = {address: ProvisionTimeline(address=address, versions=(version,))}
    complete = TimelineCompleteVersionIndexAccount(
        legacy_index_account=index_account,
        complete_history_input_root=root,
        finalized_map_root=_finalized_map_root(joined),
        base_receipts=(),
        operation_receipts=(),
        event_receipts=(receipt,),
        migration_receipts=(),
        contribution_receipts=(),
    )
    joined_ledger, joined_joins = _synthetic_produced_ledger_for_map(joined)
    TimelineVersionIndexFinalization(
        timelines=joined,
        legacy_index_account=index_account,
        complete_index_account=complete,
        produced_version_ledger=joined_ledger,
        join_populations=joined_joins,
        base_population=_base_population_for_finalization(complete),
    )
    with pytest.raises(ValueError, match="missing an indexed event address"):
        TimelineVersionIndexFinalization(
            timelines={},
            legacy_index_account=index_account,
            complete_index_account=complete,
            produced_version_ledger=joined_ledger,
            join_populations=joined_joins,
            base_population=_base_population_for_finalization(complete),
        )
    with pytest.raises(
        ValueError,
        match="(does not join an indexed event version|content_hash does not match)",
    ):
        TimelineVersionIndexFinalization(
            timelines={address: ProvisionTimeline(address=address, versions=())},
            legacy_index_account=index_account,
            complete_index_account=complete,
            produced_version_ledger=joined_ledger,
            join_populations=joined_joins,
            base_population=_base_population_for_finalization(complete),
        )
    mutated = ProvisionVersion(
        effective="1999-01-01",
        enacted="1999-01-01",
        content=content,
        content_hash=irnode_content_hash(content),
    )
    with pytest.raises(
        ValueError,
        match="(does not join an indexed event version|content_hash does not match)",
    ):
        TimelineVersionIndexFinalization(
            timelines={
                address: ProvisionTimeline(address=address, versions=(mutated,)),
                second: ProvisionTimeline(address=second, versions=(version,)),
            },
            legacy_index_account=index_account,
            complete_index_account=complete,
            produced_version_ledger=joined_ledger,
            join_populations=joined_joins,
            base_population=_base_population_for_finalization(complete),
        )

    # Pure-extra-map case: every required indexed entry is correct, but
    # the map also carries one additional address/version owned by no base,
    # operation, event, migration, or contribution receipt. Reverse coverage
    # must reject even though the forward per-item joins above all pass.
    extra_content = IRNode(kind=IRNodeKind.SECTION, label="9", text="unreceipted-extra")
    extra_version = ProvisionVersion(
        effective="2024-09-01",
        enacted="2024-09-01",
        content=extra_content,
        content_hash=irnode_content_hash(extra_content),
        operation_sequence=99,
    )
    pure_extra_timelines = {
        address: ProvisionTimeline(address=address, versions=(version,)),
        second: ProvisionTimeline(address=second, versions=(extra_version,)),
    }
    complete_with_extra = TimelineCompleteVersionIndexAccount(
        legacy_index_account=index_account,
        complete_history_input_root=root,
        finalized_map_root=_finalized_map_root(pure_extra_timelines),
        base_receipts=(),
        operation_receipts=(),
        event_receipts=(receipt,),
        migration_receipts=(),
        contribution_receipts=(),
    )
    with pytest.raises(
        ValueError,
        match="(final-map occurrence does not biject|produced rows and map occurrences are not bijective|content_hash does not match|does not join an indexed)",
    ):
        TimelineVersionIndexFinalization(
            timelines=pure_extra_timelines,
            legacy_index_account=index_account,
            complete_index_account=complete_with_extra,
            produced_version_ledger=_synthetic_produced_ledger_for_map(
                {address: ProvisionTimeline(address=address, versions=(version,))}
            )[0],
            join_populations=_synthetic_produced_ledger_for_map(
                {address: ProvisionTimeline(address=address, versions=(version,))}
            )[1],
            base_population=_base_population_for_finalization(
                complete_with_extra
            ),
        )


def test_event_population_rejects_reordered_distinct_events() -> None:
    """Reversing two distinct events must reject and leave the
    sealed complete-index root unchanged.

    A regression found that the purported ordered-event helper delegated to a sorted,
    order-independent root, so a fresh ``(A,B) -> (B,A)`` probe was
    accepted with an unchanged complete-index root. The domain-separated
    ordered root closes this: swapping two distinct events changes
    ``ordered_temporal_event_root`` even though the sorted legacy root
    (and hence the row *set*) is identical.
    """
    from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation
    from lawvm.core.provenance import OperationSource
    from lawvm.core.semantic_types import IRNodeKind, StructuralAction
    from lawvm.core.temporal import TemporalEvent, TemporalScope
    from lawvm.core.timeline import (
        _timeline_base_seed_occurrence_roots,
        compile_timelines_ex,
    )
    from lawvm.core.timeline_occurrence import (
        TimelineHistoryBaseOccurrencePopulation,
        TimelineHistoryEmptyDeclaredPopulation,
        TimelineHistoryEventOccurrencePopulation,
        TimelineHistoryOriginKind,
        finalize_timeline_version_index,
    )

    first_address = LegalAddress(path=(("section", "1"),))
    second_address = LegalAddress(path=(("section", "2"),))
    base = IRStatute(
        statute_id="test/event-order-reorder",
        title="Event-order reorder",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(kind=IRNodeKind.SECTION, label="1", text="a"),
                IRNode(kind=IRNodeKind.SECTION, label="2", text="b"),
            ),
        ),
    )
    operation_a = LegalOperation(
        op_id="event-order-op-a",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=first_address,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new-a"),
        source=OperationSource(statute_id="2024/event-order-a", effective="2024-01-01"),
        group_id="g:event-order-a",
    )
    operation_b = LegalOperation(
        op_id="event-order-op-b",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=second_address,
        payload=IRNode(kind=IRNodeKind.SECTION, label="2", text="new-b"),
        source=OperationSource(statute_id="2024/event-order-b", effective="2024-02-01"),
        group_id="g:event-order-b",
    )
    event_a = TemporalEvent(
        event_id="g:event-order-a:commence",
        kind="commence",
        group_id="g:event-order-a",
        effective="2024-01-01",
        scope=TemporalScope(target_statute=base.statute_id),
        source=operation_a.source,
    )
    event_b = TemporalEvent(
        event_id="g:event-order-b:commence",
        kind="commence",
        group_id="g:event-order-b",
        effective="2024-02-01",
        scope=TemporalScope(target_statute=base.statute_id),
        source=operation_b.source,
    )
    execution_accounts: list = []
    compiled = compile_timelines_ex(
        base,
        [operation_a, operation_b],
        temporal_events=(event_a, event_b),
        version_execution_account_out=execution_accounts,
    )
    account = compiled.complete_history_input_account
    assert account is not None
    assert compiled.complete_version_index_account is not None
    sealed_root = _complete_index_root(compiled.complete_version_index_account)

    empty_migration = TimelineHistoryEmptyDeclaredPopulation(
        kind=TimelineHistoryOriginKind.MIGRATION_PRODUCED
    )
    empty_contribution = TimelineHistoryEmptyDeclaredPopulation(
        kind=TimelineHistoryOriginKind.COMMITTED_CONTRIBUTION
    )
    good_base = TimelineHistoryBaseOccurrencePopulation.build(
        occurrence_roots=_timeline_base_seed_occurrence_roots(base, label_norm=None),
        complete_history_input_root=account.account_root,
        input_account_root=account.legacy_input_account.account_root,
    )
    reordered_events = TimelineHistoryEventOccurrencePopulation.build(
        events=(event_b, event_a),
        complete_history_input_root=account.account_root,
        input_account_root=account.legacy_input_account.account_root,
    )
    with pytest.raises(ValueError, match="ordered_temporal_event_root"):
        finalize_timeline_version_index(
            timelines=compiled.timelines,
            execution_account=execution_accounts[0],
            complete_history_input_account=account,
            base_population=good_base,
            event_population=reordered_events,
            migration_population=empty_migration,
            contribution_population=empty_contribution,
            produced_version_ledger=_require_produced_version_ledger(compiled),
            join_populations=_require_join_populations(compiled),
        )
    assert (
        _complete_index_root(compiled.complete_version_index_account) == sealed_root
    )


def test_plan_event_join_rejects_coordinate_drift() -> None:
    """A plan event that drifts from its coordinate's canonical event
    must reject at finalization, with the prior sealed root unchanged.

    A regression found that production dropped the exact event occurrence coordinate
    when constructing ``TimelinePlanEvent``, so finalization selected a
    plan row by ``event_id`` alone and incorporated it without comparing
    its kind, effective date, or source to the canonical event at that
    coordinate. A fresh full-finalizer probe that changed a plan event's
    kind/effective/source while keeping its id and complete-history-input
    account was accepted with only a different complete-index root minted.
    The plan row now carries its own occurrence coordinate and the
    finalizer validates the found row's full canonical projection against
    ``event_population.events[coordinate]`` before either may contribute
    to a receipt.
    """
    from dataclasses import replace as dc_replace

    from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation
    from lawvm.core.provenance import OperationSource
    from lawvm.core.semantic_types import IRNodeKind, StructuralAction
    from lawvm.core.temporal import TemporalEvent, TemporalScope
    from lawvm.core.timeline import (
        _timeline_base_seed_occurrence_roots,
        compile_timelines_ex,
    )
    from lawvm.core.timeline_occurrence import (
        TimelineHistoryBaseOccurrencePopulation,
        TimelineHistoryEmptyDeclaredPopulation,
        TimelineHistoryEventOccurrencePopulation,
        TimelineHistoryOriginKind,
        finalize_timeline_version_index,
    )

    address = LegalAddress(path=(("section", "1"),))
    base = IRStatute(
        statute_id="test/event-join-drift",
        title="Event-join drift",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),),
        ),
    )
    operation = LegalOperation(
        op_id="event-join-op",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=address,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new"),
        source=OperationSource(statute_id="2024/event-join", effective="2024-01-01"),
        group_id="g:event-join",
    )
    event = TemporalEvent(
        event_id="g:event-join:commence",
        kind="commence",
        group_id="g:event-join",
        effective="2024-01-01",
        scope=TemporalScope(target_statute=base.statute_id),
        source=operation.source,
    )
    execution_accounts: list = []
    compiled = compile_timelines_ex(
        base,
        [operation],
        temporal_events=(event,),
        version_execution_account_out=execution_accounts,
        include_plan=True,
    )
    account = compiled.complete_history_input_account
    assert account is not None
    assert compiled.complete_version_index_account is not None
    sealed_root = _complete_index_root(compiled.complete_version_index_account)

    empty_migration = TimelineHistoryEmptyDeclaredPopulation(
        kind=TimelineHistoryOriginKind.MIGRATION_PRODUCED
    )
    empty_contribution = TimelineHistoryEmptyDeclaredPopulation(
        kind=TimelineHistoryOriginKind.COMMITTED_CONTRIBUTION
    )
    good_base = TimelineHistoryBaseOccurrencePopulation.build(
        occurrence_roots=_timeline_base_seed_occurrence_roots(base, label_norm=None),
        complete_history_input_root=account.account_root,
        input_account_root=account.legacy_input_account.account_root,
    )
    good_events = TimelineHistoryEventOccurrencePopulation.build(
        events=(event,),
        complete_history_input_root=account.account_root,
        input_account_root=account.legacy_input_account.account_root,
    )

    real_execution_account = execution_accounts[0]
    real_seed_account = real_execution_account.seed_account
    real_binding_account = real_seed_account.binding_account
    real_work_account = real_binding_account.work_account
    real_seed_input = real_work_account.seed_input
    real_plan = real_seed_input.prewrite_plan
    assert len(real_plan.events) == 1
    drifted_events = tuple(
        dc_replace(
            plan_event,
            kind="expire",
            effective="1999-01-01",
            source_statute="2099/forged",
        )
        for plan_event in real_plan.events
    )
    drifted_plan = dc_replace(real_plan, events=drifted_events)
    drifted_seed_input = dc_replace(real_seed_input, prewrite_plan=drifted_plan)
    drifted_work_account = dc_replace(real_work_account, seed_input=drifted_seed_input)
    drifted_binding_account = dc_replace(
        real_binding_account, work_account=drifted_work_account
    )
    drifted_seed_account = dc_replace(
        real_seed_account, binding_account=drifted_binding_account
    )
    drifted_execution_account = dc_replace(
        real_execution_account, seed_account=drifted_seed_account
    )

    with pytest.raises(ValueError, match="does not join the exact canonical event"):
        finalize_timeline_version_index(
            timelines=compiled.timelines,
            execution_account=drifted_execution_account,
            complete_history_input_account=account,
            base_population=good_base,
            event_population=good_events,
            migration_population=empty_migration,
            contribution_population=empty_contribution,
            produced_version_ledger=_require_produced_version_ledger(compiled),
            join_populations=_require_join_populations(compiled),
        )
    assert (
        _complete_index_root(compiled.complete_version_index_account) == sealed_root
    )


def test_plan_event_population_rejects_reordered_rows() -> None:
    """Swapping two plan event rows' occurrence coordinates must
    reject at finalization, with the prior sealed root unchanged.

    Distinct from the single-row fact-drift probe above: here every plan
    row's own fields stay internally consistent with *some* real event, but
    the ``occurrence_coordinate`` assignment is swapped between two rows, so
    the row found at coordinate 0 actually reports on the event that
    belongs at coordinate 1. Coordinate-wise projection equality against
    ``event_population.events[coordinate]`` catches this even though an
    ``event_id``-keyed search across the whole plan would not.
    """
    from dataclasses import replace as dc_replace

    from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation
    from lawvm.core.provenance import OperationSource
    from lawvm.core.semantic_types import IRNodeKind, StructuralAction
    from lawvm.core.temporal import TemporalEvent, TemporalScope
    from lawvm.core.timeline import (
        _timeline_base_seed_occurrence_roots,
        compile_timelines_ex,
    )
    from lawvm.core.timeline_occurrence import (
        TimelineHistoryBaseOccurrencePopulation,
        TimelineHistoryEmptyDeclaredPopulation,
        TimelineHistoryEventOccurrencePopulation,
        TimelineHistoryOriginKind,
        finalize_timeline_version_index,
    )

    first_address = LegalAddress(path=(("section", "1"),))
    second_address = LegalAddress(path=(("section", "2"),))
    base = IRStatute(
        statute_id="test/event-join-reorder",
        title="Event-join reorder",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(kind=IRNodeKind.SECTION, label="1", text="a"),
                IRNode(kind=IRNodeKind.SECTION, label="2", text="b"),
            ),
        ),
    )
    operation_a = LegalOperation(
        op_id="event-join-op-a",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=first_address,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new-a"),
        source=OperationSource(statute_id="2024/event-join-a", effective="2024-01-01"),
        group_id="g:event-join-a",
    )
    operation_b = LegalOperation(
        op_id="event-join-op-b",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=second_address,
        payload=IRNode(kind=IRNodeKind.SECTION, label="2", text="new-b"),
        source=OperationSource(statute_id="2024/event-join-b", effective="2024-02-01"),
        group_id="g:event-join-b",
    )
    event_a = TemporalEvent(
        event_id="g:event-join-a:commence",
        kind="commence",
        group_id="g:event-join-a",
        effective="2024-01-01",
        scope=TemporalScope(target_statute=base.statute_id),
        source=operation_a.source,
    )
    event_b = TemporalEvent(
        event_id="g:event-join-b:commence",
        kind="commence",
        group_id="g:event-join-b",
        effective="2024-02-01",
        scope=TemporalScope(target_statute=base.statute_id),
        source=operation_b.source,
    )
    execution_accounts: list = []
    compiled = compile_timelines_ex(
        base,
        [operation_a, operation_b],
        temporal_events=(event_a, event_b),
        version_execution_account_out=execution_accounts,
        include_plan=True,
    )
    account = compiled.complete_history_input_account
    assert account is not None
    assert compiled.complete_version_index_account is not None
    sealed_root = _complete_index_root(compiled.complete_version_index_account)

    empty_migration = TimelineHistoryEmptyDeclaredPopulation(
        kind=TimelineHistoryOriginKind.MIGRATION_PRODUCED
    )
    empty_contribution = TimelineHistoryEmptyDeclaredPopulation(
        kind=TimelineHistoryOriginKind.COMMITTED_CONTRIBUTION
    )
    good_base = TimelineHistoryBaseOccurrencePopulation.build(
        occurrence_roots=_timeline_base_seed_occurrence_roots(base, label_norm=None),
        complete_history_input_root=account.account_root,
        input_account_root=account.legacy_input_account.account_root,
    )
    good_events = TimelineHistoryEventOccurrencePopulation.build(
        events=(event_a, event_b),
        complete_history_input_root=account.account_root,
        input_account_root=account.legacy_input_account.account_root,
    )

    real_execution_account = execution_accounts[0]
    real_seed_account = real_execution_account.seed_account
    real_binding_account = real_seed_account.binding_account
    real_work_account = real_binding_account.work_account
    real_seed_input = real_work_account.seed_input
    real_plan = real_seed_input.prewrite_plan
    assert len(real_plan.events) == 2
    by_coordinate = {
        plan_event.occurrence_coordinate: plan_event for plan_event in real_plan.events
    }
    assert set(by_coordinate) == {0, 1}
    reordered_events = tuple(
        sorted(
            (
                dc_replace(by_coordinate[0], occurrence_coordinate=1),
                dc_replace(by_coordinate[1], occurrence_coordinate=0),
            ),
            key=lambda plan_event: plan_event.occurrence_coordinate,
        )
    )
    reordered_plan = dc_replace(real_plan, events=reordered_events)
    reordered_seed_input = dc_replace(real_seed_input, prewrite_plan=reordered_plan)
    reordered_work_account = dc_replace(real_work_account, seed_input=reordered_seed_input)
    reordered_binding_account = dc_replace(
        real_binding_account, work_account=reordered_work_account
    )
    reordered_seed_account = dc_replace(
        real_seed_account, binding_account=reordered_binding_account
    )
    reordered_execution_account = dc_replace(
        real_execution_account, seed_account=reordered_seed_account
    )

    with pytest.raises(ValueError, match="does not join the exact canonical event"):
        finalize_timeline_version_index(
            timelines=compiled.timelines,
            execution_account=reordered_execution_account,
            complete_history_input_account=account,
            base_population=good_base,
            event_population=good_events,
            migration_population=empty_migration,
            contribution_population=empty_contribution,
            produced_version_ledger=_require_produced_version_ledger(compiled),
            join_populations=_require_join_populations(compiled),
        )
    assert (
        _complete_index_root(compiled.complete_version_index_account) == sealed_root
    )


def test_indexed_join_rejects_altered_non_enrichment_field() -> None:
    """Altering non-enrichment fields must fail the forward join.

    ``expires``/``variant_kind`` drift with preserved write identity is
    permitted for post-execution temporal enrichment. This case
    alters ``effective`` so both the full projection and the write-identity
    join reject the forged map row.
    """

    from lawvm.core.branch_authority import BranchContext
    from lawvm.core.ir import IRNode, LegalAddress, ProvisionTimeline, ProvisionVersion
    from lawvm.core.ir_helpers import irnode_content_hash
    from lawvm.core.semantic_types import IRNodeKind
    from lawvm.core.timeline_occurrence import (
        TimelineVersionDelta,
        TimelineVersionExecution,
        TimelineVersionIndexItem,
        _finalized_map_root,
    )
    from lawvm.core.timeline_plan import TimelineCompilationPlan, TimelinePlanEvent

    address = LegalAddress(path=(("section", "1"),))
    second = LegalAddress(path=(("section", "2"),))
    root = "sha256:" + ("81" * 32)
    content = IRNode(kind=IRNodeKind.SECTION, label="1", text="indexed-event")
    version = ProvisionVersion(
        effective="2024-01-01",
        enacted="2024-01-01",
        content=content,
        content_hash=irnode_content_hash(content),
        snapshot_ownership=TimelineSnapshotOwnership.NODE_ONLY.value,
    )
    plan_event = TimelinePlanEvent(
        event_id="indexed-event",
        kind="commence",
        effective="2024-01-01",
        expires="",
        source_statute="2024/indexed-event",
        binding_mode="standalone",
        selected=True,
        standalone=True,
        excluded_authority_context=False,
        occurrence_coordinate=0,
        authority_context=BranchContext(),
    )
    plan = TimelineCompilationPlan(
        input_account_root=root,
        observation_status="complete",
        declared_population_status="complete",
        identity_capture_status="complete",
        execution_observation_status="not_observed",
        operations=(),
        events=(plan_event,),
        migrations=(),
        selected_operation_order=(),
        standalone_event_ids=("indexed-event",),
        dependencies=(),
    )
    event_ref = TimelineInputOccurrenceRef(
        input_account_root=root,
        population_kind=TimelineInputPopulationKind.TEMPORAL_EVENT,
        occurrence_coordinate=0,
    )
    work = consume_timeline_binding_seed_input(
        TimelineBindingSeedInput(
            prewrite_plan=plan,
            input_account_root=root,
            accepted_operation_refs=(),
            withheld_operation_refs=(),
            excluded_operation_refs=(),
            executable_event_refs=(event_ref,),
            excluded_event_refs=(),
        )
    )
    seeded = seed_timeline_target_binding_account(
        bind_timeline_binding_work_account(work, owned_addresses={}),
        versions_by_address={},
    )
    execution = TimelineVersionExecution(
        seed=seeded.event_seeds[0],
        disposition=TimelineVersionExecutionDisposition.EXECUTED,
        write_address=address,
        deltas=(TimelineVersionDelta(address=address, version=version),),
    )
    index_account = TimelineVersionIndexAccount(
        execution_account=TimelineVersionExecutionAccount(
            seed_account=seeded,
            input_account_root=root,
            operation_executions=(),
            event_executions=(execution,),
        ),
        input_account_root=root,
        operation_items=(),
        event_items=(
            TimelineVersionIndexItem(
                execution=execution,
                disposition=TimelineVersionIndexDisposition.INDEXED,
                address=address,
                version=version,
                snapshot_ownership=TimelineSnapshotOwnership.NODE_ONLY,
            ),
        ),
    )
    receipt = TimelineHistoryOccurrenceReceipt(
        population_kind=TimelineHistoryOriginKind.TEMPORAL_EVENT,
        disposition=TimelineVersionIndexDisposition.INDEXED,
        sequence=0,
        occurrence_root=root,
    )
    # `effective` differs from the indexed item's version -- the map must reject.
    altered_effective_version = ProvisionVersion(
        effective="2025-01-01",
        enacted="2024-01-01",
        expires="",
        content=content,
        content_hash=irnode_content_hash(content),
        snapshot_ownership=TimelineSnapshotOwnership.NODE_ONLY.value,
    )
    altered_timelines = {
        address: ProvisionTimeline(address=address, versions=(altered_effective_version,)),
        second: ProvisionTimeline(address=second, versions=(version,)),
    }
    complete_with_alteration = TimelineCompleteVersionIndexAccount(
        legacy_index_account=index_account,
        complete_history_input_root=root,
        finalized_map_root=_finalized_map_root(altered_timelines),
        base_receipts=(),
        operation_receipts=(),
        event_receipts=(receipt,),
        migration_receipts=(),
        contribution_receipts=(),
    )
    with pytest.raises(
        ValueError,
        match="(does not join an indexed event version|content_hash does not match)",
    ):
        TimelineVersionIndexFinalization(
            timelines=altered_timelines,
            legacy_index_account=index_account,
            complete_index_account=complete_with_alteration,
            produced_version_ledger=_synthetic_produced_ledger_for_map(altered_timelines)[0],
            join_populations=_synthetic_produced_ledger_for_map(altered_timelines)[1],
            base_population=_base_population_for_finalization(
                complete_with_alteration
            ),
        )


def test_duplicate_version_rejects_receipt_surplus() -> None:
    """An identical duplicate occurrence consumes a receipt unit that
    does not exist and must be rejected.

    A regression found the reverse-coverage check used a bare ``set`` of
    receipted (address, version) keys, so a second, wholly identical
    ``ProvisionVersion`` at the same address was silently treated as owned
    by the same single receipt as the first. The multiplicity-preserving
    ``Counter`` ledger closes this: each receipted occurrence may own
    exactly one map row, so a genuine duplicate is an unowned extra.
    """

    from lawvm.core.branch_authority import BranchContext
    from lawvm.core.ir import IRNode, LegalAddress, ProvisionTimeline, ProvisionVersion
    from lawvm.core.ir_helpers import irnode_content_hash
    from lawvm.core.semantic_types import IRNodeKind
    from lawvm.core.timeline_occurrence import (
        TimelineVersionDelta,
        TimelineVersionExecution,
        TimelineVersionIndexItem,
        _finalized_map_root,
    )
    from lawvm.core.timeline_plan import TimelineCompilationPlan, TimelinePlanEvent

    address = LegalAddress(path=(("section", "1"),))
    root = "sha256:" + ("91" * 32)
    content = IRNode(kind=IRNodeKind.SECTION, label="1", text="indexed-event")
    version = ProvisionVersion(
        effective="2024-01-01",
        enacted="2024-01-01",
        content=content,
        content_hash=irnode_content_hash(content),
        # non-zero operation_sequence: a real INDEXED event/operation version
        # is never mistaken for a base seed (`operation_sequence == 0 and
        # replay_origin is None`), which would otherwise mint it a second,
        # spurious receipt and mask the duplicate this test targets.
        operation_sequence=1,
        snapshot_ownership=TimelineSnapshotOwnership.NODE_ONLY.value,
    )
    plan_event = TimelinePlanEvent(
        event_id="indexed-event",
        kind="commence",
        effective="2024-01-01",
        expires="",
        source_statute="2024/indexed-event",
        binding_mode="standalone",
        selected=True,
        standalone=True,
        excluded_authority_context=False,
        occurrence_coordinate=0,
        authority_context=BranchContext(),
    )
    plan = TimelineCompilationPlan(
        input_account_root=root,
        observation_status="complete",
        declared_population_status="complete",
        identity_capture_status="complete",
        execution_observation_status="not_observed",
        operations=(),
        events=(plan_event,),
        migrations=(),
        selected_operation_order=(),
        standalone_event_ids=("indexed-event",),
        dependencies=(),
    )
    event_ref = TimelineInputOccurrenceRef(
        input_account_root=root,
        population_kind=TimelineInputPopulationKind.TEMPORAL_EVENT,
        occurrence_coordinate=0,
    )
    work = consume_timeline_binding_seed_input(
        TimelineBindingSeedInput(
            prewrite_plan=plan,
            input_account_root=root,
            accepted_operation_refs=(),
            withheld_operation_refs=(),
            excluded_operation_refs=(),
            executable_event_refs=(event_ref,),
            excluded_event_refs=(),
        )
    )
    seeded = seed_timeline_target_binding_account(
        bind_timeline_binding_work_account(work, owned_addresses={}),
        versions_by_address={},
    )
    execution = TimelineVersionExecution(
        seed=seeded.event_seeds[0],
        disposition=TimelineVersionExecutionDisposition.EXECUTED,
        write_address=address,
        deltas=(TimelineVersionDelta(address=address, version=version),),
    )
    index_account = TimelineVersionIndexAccount(
        execution_account=TimelineVersionExecutionAccount(
            seed_account=seeded,
            input_account_root=root,
            operation_executions=(),
            event_executions=(execution,),
        ),
        input_account_root=root,
        operation_items=(),
        event_items=(
            TimelineVersionIndexItem(
                execution=execution,
                disposition=TimelineVersionIndexDisposition.INDEXED,
                address=address,
                version=version,
                snapshot_ownership=TimelineSnapshotOwnership.NODE_ONLY,
            ),
        ),
    )
    receipt = TimelineHistoryOccurrenceReceipt(
        population_kind=TimelineHistoryOriginKind.TEMPORAL_EVENT,
        disposition=TimelineVersionIndexDisposition.INDEXED,
        sequence=0,
        occurrence_root=root,
    )
    duplicated_timelines = {
        address: ProvisionTimeline(address=address, versions=(version, version)),
    }
    complete_with_duplicate = TimelineCompleteVersionIndexAccount(
        legacy_index_account=index_account,
        complete_history_input_root=root,
        finalized_map_root=_finalized_map_root(duplicated_timelines),
        base_receipts=(),
        operation_receipts=(),
        event_receipts=(receipt,),
        migration_receipts=(),
        contribution_receipts=(),
    )
    with pytest.raises(
        ValueError,
        match="(final-map occurrence does not biject|produced rows and map occurrences are not bijective|content_hash does not match|does not join an indexed)",
    ):
        TimelineVersionIndexFinalization(
            timelines=duplicated_timelines,
            legacy_index_account=index_account,
            complete_index_account=complete_with_duplicate,
            produced_version_ledger=_synthetic_produced_ledger_for_map(
                {address: ProvisionTimeline(address=address, versions=(version,))}
            )[0],
            join_populations=_synthetic_produced_ledger_for_map(
                {address: ProvisionTimeline(address=address, versions=(version,))}
            )[1],
            base_population=_base_population_for_finalization(
                complete_with_duplicate
            ),
        )


def test_renumber_replay_origin_rejects_unrelated_extra_address() -> None:
    """A real accepted RENUMBER's replay-origin copied onto an
    unrelated extra address must reject, even though the op_id is legitimate.

    A regression found the reverse-coverage check accepted any version whose
    ``replay_origin.op_id`` was merely truthy -- a bare bypass that let a
    forged origin naming a real op_id "corroborate" an arbitrary extra map
    row. The typed ledger now requires a sealed RENUMBER-family origin's
    ``landed_target`` to equal the address that carries it (rejecting a
    forgery at any *other* address), and an unsealed row is accepted only
    as a structural descendant of an already-proven sealed primary.
    """

    from lawvm.core.ir import (
        IRNode,
        IRStatute,
        LegalAddress,
        LegalOperation,
        ProvisionTimeline,
        ProvisionVersion,
    )
    from lawvm.core.ir_helpers import irnode_content_hash
    from lawvm.core.provenance import OperationSource
    from lawvm.core.semantic_types import IRNodeKind, StructuralAction
    from lawvm.core.temporal import TemporalEvent, TemporalScope
    from lawvm.core.timeline import compile_timelines_ex
    from lawvm.core.timeline_occurrence import (
        TimelineCompleteVersionIndexAccount,
        TimelineVersionIndexFinalization,
        _finalized_map_root,
    )

    address = LegalAddress(path=(("section", "1"),))
    destination = LegalAddress(path=(("section", "2"),))
    forged_address = LegalAddress(path=(("section", "99"),))
    base = IRStatute(
        statute_id="test/renumber-forge",
        title="Renumber forge",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),),
        ),
    )
    operation = LegalOperation(
        op_id="renumber-forge-op",
        sequence=0,
        action=StructuralAction.RENUMBER,
        target=address,
        payload=None,
        destination=destination,
        source=OperationSource(statute_id="2024/renumber-forge", effective="2024-01-01"),
        group_id="g:renumber-forge",
    )
    event = TemporalEvent(
        event_id="g:renumber-forge:commence",
        kind="commence",
        group_id="g:renumber-forge",
        effective="2024-01-01",
        scope=TemporalScope(target_statute=base.statute_id),
        source=operation.source,
    )
    compiled = compile_timelines_ex(
        base, [operation], temporal_events=(event,), include_plan=True
    )
    assert compiled.complete_version_index_account is not None

    real_destination_timeline = compiled.timelines[destination]
    real_version = real_destination_timeline.versions[-1]
    real_origin = real_version.replay_origin
    assert real_origin is not None
    assert real_origin.op_id == "renumber-forge-op"
    assert real_origin.action is StructuralAction.RENUMBER
    assert real_origin.landed_target == destination

    # Copy the real sealed origin verbatim onto an unrelated extra address --
    # its ``landed_target`` still names ``destination``, not the address
    # carrying it, so it cannot corroborate the forged row.
    forged_content = IRNode(kind=IRNodeKind.SECTION, label="99", text="forged")
    forged_version = ProvisionVersion(
        effective=real_version.effective,
        enacted=real_version.enacted,
        content=forged_content,
        content_hash=irnode_content_hash(forged_content),
        replay_origin=real_origin,
    )
    forged_timelines = dict(compiled.timelines)
    forged_timelines[forged_address] = ProvisionTimeline(
        address=forged_address, versions=(forged_version,)
    )

    legacy_index_account = compiled.complete_version_index_account.legacy_index_account
    forged_complete = TimelineCompleteVersionIndexAccount(
        legacy_index_account=legacy_index_account,
        complete_history_input_root=(
            compiled.complete_version_index_account.complete_history_input_root
        ),
        finalized_map_root=_finalized_map_root(forged_timelines),
        base_receipts=compiled.complete_version_index_account.base_receipts,
        operation_receipts=compiled.complete_version_index_account.operation_receipts,
        event_receipts=compiled.complete_version_index_account.event_receipts,
        migration_receipts=(),
        contribution_receipts=(),
    )
    with pytest.raises(
        ValueError,
        match="(final-map occurrence does not biject|produced rows and map occurrences are not bijective|content_hash does not match|does not join an indexed)",
    ):
        TimelineVersionIndexFinalization(
            timelines=forged_timelines,
            legacy_index_account=legacy_index_account,
            complete_index_account=forged_complete,
            produced_version_ledger=_require_produced_version_ledger(compiled),
            join_populations=_require_join_populations(compiled),
            base_population=_base_population_for_finalization(forged_complete),
        )


def test_renumber_family_accepts_primary_and_descendant_writes() -> None:
    """Positive witness: a genuine RENUMBER, including a descendant
    payload carried under the renumbered destination, finalizes cleanly.

    This is the required positive counterpart to the forgery-rejection
    tests above: the same typed sealed-origin/descendant-prefix ledger that
    rejects a forged extra address must not reject a real production
    renumber that legitimately writes a primary destination plus its
    carried descendant subtree.
    """

    from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation
    from lawvm.core.provenance import OperationSource
    from lawvm.core.semantic_types import IRNodeKind, StructuralAction
    from lawvm.core.temporal import TemporalEvent, TemporalScope
    from lawvm.core.timeline import compile_timelines_ex

    address = LegalAddress(path=(("section", "1"),))
    destination = LegalAddress(path=(("section", "2"),))
    base = IRStatute(
        statute_id="test/renumber-positive",
        title="Renumber positive",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="1",
                    text="old",
                    children=(
                        IRNode(kind=IRNodeKind.SUBSECTION, label="(1)", text="child"),
                    ),
                ),
            ),
        ),
    )
    operation = LegalOperation(
        op_id="renumber-positive-op",
        sequence=0,
        action=StructuralAction.RENUMBER,
        target=address,
        payload=None,
        destination=destination,
        source=OperationSource(
            statute_id="2024/renumber-positive", effective="2024-01-01"
        ),
        group_id="g:renumber-positive",
    )
    event = TemporalEvent(
            event_id="g:renumber-positive:commence",
        kind="commence",
            group_id="g:renumber-positive",
        effective="2024-01-01",
        scope=TemporalScope(target_statute=base.statute_id),
        source=operation.source,
    )
    compiled = compile_timelines_ex(
        base, [operation], temporal_events=(event,), include_plan=True
    )
    assert compiled.complete_version_index_account is not None
    assert destination in compiled.timelines
    destination_version = compiled.timelines[destination].versions[-1]
    assert destination_version.replay_origin is not None
    assert destination_version.replay_origin.action is StructuralAction.RENUMBER
    assert destination_version.replay_origin.landed_target == destination


def test_occurrence_root_distinguishes_same_source_distinct_origin_rows() -> None:
    """Same-source rows with distinct operation identity do not collide.

    Two operations sharing one source statute/effective/enacted but with
    distinct ``op_id``/replay-origin identity must receive distinct
    occurrence roots.
    """
    from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation
    from lawvm.core.provenance import OperationSource
    from lawvm.core.semantic_types import IRNodeKind, StructuralAction
    from lawvm.core.temporal import TemporalEvent, TemporalScope
    from lawvm.core.timeline import compile_timelines_ex

    first_address = LegalAddress(path=(("section", "1"),))
    second_address = LegalAddress(path=(("section", "2"),))
    base = IRStatute(
        statute_id="test/same-source-distinct-origin",
        title="Same source distinct origin",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(kind=IRNodeKind.SECTION, label="1", text="old-1"),
                IRNode(kind=IRNodeKind.SECTION, label="2", text="old-2"),
            ),
        ),
    )
    shared_source = OperationSource(statute_id="2024/same", effective="2024-01-01")
    operations = [
        LegalOperation(
            op_id="origin-a",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=first_address,
            payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new-1"),
            source=shared_source,
            group_id="g:same-source",
        ),
        LegalOperation(
            op_id="origin-b",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=second_address,
            payload=IRNode(kind=IRNodeKind.SECTION, label="2", text="new-2"),
            source=shared_source,
            group_id="g:same-source",
        ),
    ]
    events = (
        TemporalEvent(
            event_id="g:same-source:commence",
            kind="commence",
            group_id="g:same-source",
            effective="2024-01-01",
            scope=TemporalScope(target_statute=base.statute_id),
            source=shared_source,
        ),
    )
    complete_accounts: list[TimelineCompleteVersionIndexAccount] = []
    compile_timelines_ex(
        base,
        operations,
        temporal_events=events,
        complete_version_index_account_out=complete_accounts,
    )
    complete_account = complete_accounts[0]
    assert len(complete_account.operation_receipts) == 2
    roots = {receipt.occurrence_root for receipt in complete_account.operation_receipts}
    assert len(roots) == 2, "same-source distinct-origin rows collided on one root"


def test_occurrence_root_refuses_an_indistinguishable_repeated_input() -> None:
    """An exact repeated operation collides instead of gaining position identity."""
    from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation
    from lawvm.core.provenance import OperationSource
    from lawvm.core.semantic_types import IRNodeKind, StructuralAction
    from lawvm.core.temporal import TemporalEvent, TemporalScope
    from lawvm.core.timeline import compile_timelines_ex
    from lawvm.core.timeline_occurrence import (
        TimelineProducerIdentityCollisionError,
    )

    address = LegalAddress(path=(("section", "1"),))
    base = IRStatute(
        statute_id="test/exact-repeat",
        title="Exact repeat",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),),
        ),
    )
    operation = LegalOperation(
        op_id="repeated-op",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=address,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new"),
        source=OperationSource(statute_id="2024/repeat", effective="2024-01-01"),
        group_id="g:repeat",
    )
    events = (
        TemporalEvent(
            event_id="g:repeat:commence",
            kind="commence",
            group_id="g:repeat",
            effective="2024-01-01",
            scope=TemporalScope(target_statute=base.statute_id),
            source=operation.source,
        ),
    )
    with pytest.raises(
        TimelineProducerIdentityCollisionError,
        match="duplicate producer root",
    ):
        compile_timelines_ex(
            base,
            [operation, operation],
            temporal_events=events,
        )


def test_occurrence_root_reordering_input_list_carries_no_legal_precedence() -> None:
    """Reordering changes accounting, not legal precedence.

    Swapping the *input list* order of two non-conflicting operations
    (distinct addresses) changes receipt accounting order while preserving
    each op's occurrence root keyed by intrinsic identity, and leaves
    materialized legal content unchanged. List position grants no legal
    precedence and is not smuggled into occurrence identity.
    """
    from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation
    from lawvm.core.provenance import OperationSource
    from lawvm.core.semantic_types import IRNodeKind, StructuralAction
    from lawvm.core.temporal import TemporalEvent, TemporalScope
    from lawvm.core.timeline import compile_timelines_ex

    first_address = LegalAddress(path=(("section", "1"),))
    second_address = LegalAddress(path=(("section", "2"),))
    base = IRStatute(
        statute_id="test/reorder-accounting",
        title="Reorder accounting",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(kind=IRNodeKind.SECTION, label="1", text="old-1"),
                IRNode(kind=IRNodeKind.SECTION, label="2", text="old-2"),
            ),
        ),
    )
    op_first = LegalOperation(
        op_id="reorder-first",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=first_address,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new-1"),
        source=OperationSource(statute_id="2024/reorder", effective="2024-01-01"),
        group_id="g:reorder-first",
    )
    op_second = LegalOperation(
        op_id="reorder-second",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=second_address,
        payload=IRNode(kind=IRNodeKind.SECTION, label="2", text="new-2"),
        source=OperationSource(statute_id="2024/reorder", effective="2024-01-01"),
        group_id="g:reorder-second",
    )
    events = tuple(
        TemporalEvent(
            event_id=f"{op.group_id}:commence",
            kind="commence",
            group_id=op.group_id,
            effective="2024-01-01",
            scope=TemporalScope(target_statute=base.statute_id),
            source=op.source,
        )
        for op in (op_first, op_second)
    )
    forward_accounts: list[TimelineCompleteVersionIndexAccount] = []
    forward = compile_timelines_ex(
        base,
        [op_first, op_second],
        temporal_events=events,
        complete_version_index_account_out=forward_accounts,
    )
    reversed_accounts: list[TimelineCompleteVersionIndexAccount] = []
    reversed_result = compile_timelines_ex(
        base,
        [op_second, op_first],
        temporal_events=events,
        complete_version_index_account_out=reversed_accounts,
    )

    forward_account = forward_accounts[0]
    reversed_account = reversed_accounts[0]
    forward_roots_by_sequence = tuple(
        receipt.occurrence_root for receipt in forward_account.operation_receipts
    )
    reversed_roots_by_sequence = tuple(
        receipt.occurrence_root for receipt in reversed_account.operation_receipts
    )
    # Declared population accounting follows the incumbent temporal/seed order,
    # not raw Python list position. List reorder therefore must not invent a
    # different legal outcome or a different identity multiset.
    assert set(forward_roots_by_sequence) == set(reversed_roots_by_sequence)
    assert len(forward_roots_by_sequence) == len(reversed_roots_by_sequence) == 2
    # Intrinsic occurrence identity (by landed subject) is unchanged; receipt
    # sequence remains accounting-only and grants no legal precedence.
    forward_by_subject = {
        item.address: receipt.occurrence_root
        for item, receipt in zip(
            forward_account.legacy_index_account.operation_items,
            forward_account.operation_receipts,
            strict=True,
        )
        if item.address is not None
    }
    reversed_by_subject = {
        item.address: receipt.occurrence_root
        for item, receipt in zip(
            reversed_account.legacy_index_account.operation_items,
            reversed_account.operation_receipts,
            strict=True,
        )
        if item.address is not None
    }
    assert forward_by_subject == reversed_by_subject
    assert [receipt.sequence for receipt in forward_account.operation_receipts] == [
        0,
        1,
    ]
    assert [receipt.sequence for receipt in reversed_account.operation_receipts] == [
        0,
        1,
    ]
    for address, expected_text in (
        (first_address, "new-1"),
        (second_address, "new-2"),
    ):
        forward_content = forward.timelines[address].versions[-1].content
        reversed_content = reversed_result.timelines[address].versions[-1].content
        assert forward_content is not None and reversed_content is not None
        assert forward_content.text == expected_text
        assert reversed_content.text == expected_text


def test_occurrence_root_excludes_operation_sequence_from_identity() -> None:
    """Operation sequence is accounting, never occurrence identity.

    Two indexed rows that differ only in ``operation_sequence`` while sharing
    every owned identity fact must share one occurrence root.
    """
    from lawvm.core.ir import (
        IRNode,
        LegalAddress,
        ProvisionVersion,
        ProvisionWriteOrigin,
    )
    from lawvm.core.provenance import OperationSource
    from lawvm.core.semantic_types import IRNodeKind, StructuralAction
    from lawvm.core.timeline_occurrence import (
        TimelineBindingWorkDisposition,
        TimelineBindingWorkItem,
        TimelineBoundVersionSeed,
        TimelineHistoryOriginKind,
        TimelineInputOccurrenceRef,
        TimelineInputPopulationKind,
        TimelineNamedTargetBinding,
        TimelineSnapshotOwnership,
        TimelineTargetBindingDisposition,
        TimelineTargetBindingMethod,
        TimelineVersionDelta,
        TimelineVersionExecution,
        TimelineVersionExecutionDisposition,
        TimelineVersionIndexDisposition,
        TimelineVersionIndexItem,
        TimelineVersionSeedDisposition,
        TimelineWorkTargetBinding,
        project_timeline_history_candidate_occurrence,
    )

    address = LegalAddress(path=(("section", "1"),))
    source = OperationSource(statute_id="2024/seq")
    origin = ProvisionWriteOrigin(
        op_id="shared-op",
        action=StructuralAction.REPLACE,
        original_target=address,
        landed_target=address,
        resolved_effective="2024-01-01",
    )
    binding = TimelineWorkTargetBinding(
        work_item=TimelineBindingWorkItem(
            occurrence_ref=TimelineInputOccurrenceRef(
                input_account_root=_ROOT_A,
                population_kind=TimelineInputPopulationKind.OPERATION_ROW,
                occurrence_coordinate=0,
            ),
            disposition=TimelineBindingWorkDisposition.REQUIRES_BINDING,
            named_source_target=address,
        ),
        disposition=TimelineTargetBindingDisposition.BOUND,
        named_binding=TimelineNamedTargetBinding(
            named_source_target=address,
            bound_target=address,
            method=TimelineTargetBindingMethod.EXACT,
        ),
    )

    def _index_item(sequence: int) -> TimelineVersionIndexItem:
        version = ProvisionVersion(
            effective="2024-01-01",
            enacted="2024-01-01",
            content=IRNode(kind=IRNodeKind.SECTION, label="1", text="same"),
            source=source,
            operation_sequence=sequence,
            replay_origin=origin,
            snapshot_ownership=TimelineSnapshotOwnership.NODE_ONLY.value,
        )
        seed = TimelineBoundVersionSeed(
            binding=binding,
            disposition=TimelineVersionSeedDisposition.SEEDED,
            address=address,
            version=version,
        )
        execution = TimelineVersionExecution(
            seed=seed,
            disposition=TimelineVersionExecutionDisposition.EXECUTED,
            write_address=address,
            deltas=(TimelineVersionDelta(address=address, version=version),),
        )
        return TimelineVersionIndexItem(
            execution=execution,
            disposition=TimelineVersionIndexDisposition.INDEXED,
            address=address,
            version=version,
            snapshot_ownership=TimelineSnapshotOwnership.NODE_ONLY,
        )

    left = project_timeline_history_candidate_occurrence(
        _index_item(0),
        population_kind=TimelineHistoryOriginKind.EXECUTED_OPERATION,
    )
    right = project_timeline_history_candidate_occurrence(
        _index_item(99),
        population_kind=TimelineHistoryOriginKind.EXECUTED_OPERATION,
    )
    assert left.occurrence_root() == right.occurrence_root()


def test_candidate_occurrence_root_is_disposition_invariant() -> None:
    """Terminal disposition is receipt accounting, not candidate identity."""
    from lawvm.core.timeline_occurrence import (
        TimelineHistoryCandidateOccurrence,
        TimelineHistoryOriginKind,
        TimelineHistoryOccurrenceReceipt,
        TimelineVersionIndexDisposition,
    )

    subject = {
        "path": [["section", "1"]],
        "ordinals": [],
        "root": None,
        "special": None,
        "identity_token": "section:1",
    }
    candidate = TimelineHistoryCandidateOccurrence(
        population_kind=TimelineHistoryOriginKind.EXECUTED_OPERATION,
        subject=subject,
        source_instrument_id="2024/disp",
        source_anchor=None,
        effective="2024-01-01",
        enacted="2024-01-01",
        expires=None,
        variant_kind="permanent",
        applicability=(),
        content_hash="sha256:" + ("22" * 32),
        snapshot_ownership=None,
        replay_origin_op_id="disp-op",
        replay_origin_action="replace",
        replay_origin_original_target=subject,
        replay_origin_landed_target=subject,
        replay_origin_declared_destination=None,
        replay_origin_resolved_effective="2024-01-01",
        producer_identity=TimelinePlanOperationIdentity(
            effect_id="effect-disp",
            occurrence_id="occ-disp",
            identity_status="resolved",
        ),
    )
    assert not hasattr(candidate, "disposition")
    indexed_receipt = TimelineHistoryOccurrenceReceipt(
        population_kind=TimelineHistoryOriginKind.EXECUTED_OPERATION,
        disposition=TimelineVersionIndexDisposition.INDEXED,
        sequence=0,
        occurrence_root=candidate.occurrence_root(),
    )
    skipped_receipt = TimelineHistoryOccurrenceReceipt(
        population_kind=TimelineHistoryOriginKind.EXECUTED_OPERATION,
        disposition=TimelineVersionIndexDisposition.SKIPPED_UNBOUND,
        sequence=1,
        occurrence_root=candidate.occurrence_root(),
    )
    assert indexed_receipt.disposition != skipped_receipt.disposition
    assert indexed_receipt.occurrence_root == skipped_receipt.occurrence_root


def test_candidate_occurrence_root_distinguishes_ordinal_addresses() -> None:
    """Lossless address projection retains ordinal identity."""
    from lawvm.core.ir import IRNode, LegalAddress, ProvisionVersion, ProvisionWriteOrigin
    from lawvm.core.provenance import OperationSource
    from lawvm.core.semantic_types import IRNodeKind, StructuralAction
    from lawvm.core.timeline_occurrence import (
        TimelineBindingWorkDisposition,
        TimelineBindingWorkItem,
        TimelineBoundVersionSeed,
        TimelineHistoryOriginKind,
        TimelineInputOccurrenceRef,
        TimelineInputPopulationKind,
        TimelineNamedTargetBinding,
        TimelineSnapshotOwnership,
        TimelineTargetBindingDisposition,
        TimelineTargetBindingMethod,
        TimelineVersionDelta,
        TimelineVersionExecution,
        TimelineVersionExecutionDisposition,
        TimelineVersionIndexDisposition,
        TimelineVersionIndexItem,
        TimelineVersionSeedDisposition,
        TimelineWorkTargetBinding,
        project_timeline_history_candidate_occurrence,
    )

    def _item(address: LegalAddress) -> TimelineVersionIndexItem:
        source = OperationSource(statute_id="2024/ordinal")
        origin = ProvisionWriteOrigin(
            op_id="ordinal-op",
            action=StructuralAction.REPLACE,
            original_target=address,
            landed_target=address,
            resolved_effective="2024-01-01",
        )
        binding = TimelineWorkTargetBinding(
            work_item=TimelineBindingWorkItem(
                occurrence_ref=TimelineInputOccurrenceRef(
                    input_account_root=_ROOT_A,
                    population_kind=TimelineInputPopulationKind.OPERATION_ROW,
                    occurrence_coordinate=0,
                ),
                disposition=TimelineBindingWorkDisposition.REQUIRES_BINDING,
                named_source_target=address,
            ),
            disposition=TimelineTargetBindingDisposition.BOUND,
            named_binding=TimelineNamedTargetBinding(
                named_source_target=address,
                bound_target=address,
                method=TimelineTargetBindingMethod.EXACT,
            ),
        )
        version = ProvisionVersion(
            effective="2024-01-01",
            enacted="2024-01-01",
            content=IRNode(kind=IRNodeKind.SECTION, label="1", text="same"),
            source=source,
            operation_sequence=0,
            replay_origin=origin,
            snapshot_ownership=TimelineSnapshotOwnership.NODE_ONLY.value,
        )
        seed = TimelineBoundVersionSeed(
            binding=binding,
            disposition=TimelineVersionSeedDisposition.SEEDED,
            address=address,
            version=version,
        )
        execution = TimelineVersionExecution(
            seed=seed,
            disposition=TimelineVersionExecutionDisposition.EXECUTED,
            write_address=address,
            deltas=(TimelineVersionDelta(address=address, version=version),),
        )
        return TimelineVersionIndexItem(
            execution=execution,
            disposition=TimelineVersionIndexDisposition.INDEXED,
            address=address,
            version=version,
            snapshot_ownership=TimelineSnapshotOwnership.NODE_ONLY,
        )

    first = LegalAddress(path=(("section", "1"),), ordinals=((0, 1),))
    second = LegalAddress(path=(("section", "1"),), ordinals=((0, 2),))
    assert str(first) == str(second)
    left = project_timeline_history_candidate_occurrence(
        _item(first), population_kind=TimelineHistoryOriginKind.EXECUTED_OPERATION
    )
    right = project_timeline_history_candidate_occurrence(
        _item(second), population_kind=TimelineHistoryOriginKind.EXECUTED_OPERATION
    )
    assert left.subject != right.subject
    assert left.occurrence_root() != right.occurrence_root()


def test_candidate_occurrence_root_retains_producer_occurrence_and_source_anchor() -> None:
    """Producer occurrence_id and source_anchor participate in identity."""
    from lawvm.core.ir import LegalAddress
    from lawvm.core.provenance import SourceAnchor
    from lawvm.core.timeline_occurrence import TimelineHistoryCandidateOccurrence
    from lawvm.core.timeline_occurrence import TimelineHistoryOriginKind
    from lawvm.core.timeline_plan import (
        TimelinePlanOperation,
        TimelinePlanOperationIdentity,
        TimelinePlanOperationRef,
    )
    from lawvm.core.timeline_occurrence import (
        TimelineBindingWorkDisposition,
        TimelineBindingWorkItem,
        TimelineBoundVersionSeed,
        TimelineInputOccurrenceRef,
        TimelineInputPopulationKind,
        TimelineNamedTargetBinding,
        TimelineTargetBindingDisposition,
        TimelineTargetBindingMethod,
        TimelineVersionExecution,
        TimelineVersionExecutionDisposition,
        TimelineVersionIndexDisposition,
        TimelineVersionIndexItem,
        TimelineVersionSeedDisposition,
        TimelineWorkTargetBinding,
        project_timeline_history_candidate_occurrence,
    )

    address = LegalAddress(path=(("section", "1"),))
    binding = TimelineWorkTargetBinding(
        work_item=TimelineBindingWorkItem(
            occurrence_ref=TimelineInputOccurrenceRef(
                input_account_root=_ROOT_A,
                population_kind=TimelineInputPopulationKind.OPERATION_ROW,
                occurrence_coordinate=0,
            ),
            disposition=TimelineBindingWorkDisposition.REQUIRES_BINDING,
            named_source_target=address,
        ),
        disposition=TimelineTargetBindingDisposition.BOUND,
        named_binding=TimelineNamedTargetBinding(
            named_source_target=address,
            bound_target=address,
            method=TimelineTargetBindingMethod.EXACT,
        ),
    )
    seed = TimelineBoundVersionSeed(
        binding=binding,
        disposition=TimelineVersionSeedDisposition.SKIPPED_UNAVAILABLE,
        address=None,
        version=None,
    )
    execution = TimelineVersionExecution(
        seed=seed,
        disposition=TimelineVersionExecutionDisposition.SKIPPED_UNAVAILABLE,
        write_address=None,
        deltas=(),
    )
    item = TimelineVersionIndexItem(
        execution=execution,
        disposition=TimelineVersionIndexDisposition.SKIPPED_UNAVAILABLE,
        address=None,
        version=None,
        snapshot_ownership=None,
    )

    def _plan(occurrence_id: str) -> TimelinePlanOperation:
        return TimelinePlanOperation(
            reference=TimelinePlanOperationRef(
                source_statute="2024/producer",
                operation_id="producer-op",
                sequence=0,
                target=address,
                occurrence_index=0,
                identity=TimelinePlanOperationIdentity(
                    effect_id="effect-1",
                    occurrence_id=occurrence_id,
                    identity_status="resolved",
                ),
            ),
            action="replace",
            effective="2024-01-01",
            disposition="planned",
        )

    left = project_timeline_history_candidate_occurrence(
        item,
        population_kind=TimelineHistoryOriginKind.EXECUTED_OPERATION,
        plan_operation=_plan("occ-a"),
    )
    right = project_timeline_history_candidate_occurrence(
        item,
        population_kind=TimelineHistoryOriginKind.EXECUTED_OPERATION,
        plan_operation=_plan("occ-b"),
    )
    assert left.producer_occurrence_id == "occ-a"
    assert right.producer_occurrence_id == "occ-b"
    assert left.occurrence_root() != right.occurrence_root()

    anchored_left = TimelineHistoryCandidateOccurrence(
        population_kind=TimelineHistoryOriginKind.EXECUTED_OPERATION,
        subject=left.subject,
        source_instrument_id="2024/producer",
        source_anchor=SourceAnchor(
            source_artifact_id="artifact-a",
            byte_offset=0,
            byte_len=4,
            quote_hash="sha256:" + ("aa" * 32),
        ).as_jsonable(),
        effective="2024-01-01",
        enacted=None,
        expires=None,
        variant_kind=None,
        applicability=(),
        content_hash=None,
        snapshot_ownership=None,
        replay_origin_op_id="producer-op",
        replay_origin_action="replace",
        replay_origin_original_target=left.subject,
        replay_origin_landed_target=left.subject,
        replay_origin_declared_destination=None,
        replay_origin_resolved_effective="2024-01-01",
        producer_identity=TimelinePlanOperationIdentity(
            effect_id="effect-1",
            occurrence_id="occ-a",
            identity_status="resolved",
        ),
    )
    anchored_right = TimelineHistoryCandidateOccurrence(
        population_kind=TimelineHistoryOriginKind.EXECUTED_OPERATION,
        subject=left.subject,
        source_instrument_id="2024/producer",
        source_anchor=SourceAnchor(
            source_artifact_id="artifact-b",
            byte_offset=0,
            byte_len=4,
            quote_hash="sha256:" + ("bb" * 32),
        ).as_jsonable(),
        effective="2024-01-01",
        enacted=None,
        expires=None,
        variant_kind=None,
        applicability=(),
        content_hash=None,
        snapshot_ownership=None,
        replay_origin_op_id="producer-op",
        replay_origin_action="replace",
        replay_origin_original_target=left.subject,
        replay_origin_landed_target=left.subject,
        replay_origin_declared_destination=None,
        replay_origin_resolved_effective="2024-01-01",
        producer_identity=TimelinePlanOperationIdentity(
            effect_id="effect-1",
            occurrence_id="occ-a",
            identity_status="resolved",
        ),
    )
    assert anchored_left.occurrence_root() != anchored_right.occurrence_root()


def test_plan_unavailable_production_path_retains_producer_occurrence_identity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Plan-observer failure retains owned occurrence_id on receipt roots."""
    import lawvm.core.timeline as timeline_module
    from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation
    from lawvm.core.provenance import OperationSource, SourceAnchor
    from lawvm.core.semantic_types import IRNodeKind, StructuralAction
    from lawvm.core.temporal import TemporalEvent, TemporalScope
    from lawvm.core.timeline import compile_timelines_ex

    address = LegalAddress(path=(("section", "1"),))
    base = IRStatute(
        statute_id="test/plan-unavailable-retain-identity",
        title="Plan unavailable retain identity",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),),
        ),
    )
    operation = LegalOperation(
        op_id="retain-identity-op",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=address,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new"),
        source=OperationSource(
            statute_id="2024/retain",
            effective="2024-01-01",
            source_anchor=SourceAnchor(
                source_artifact_id="artifact-retain",
                byte_offset=0,
                byte_len=4,
                quote_hash="sha256:" + ("11" * 32),
            ),
        ),
        group_id="g:retain",
    )
    events = (
        TemporalEvent(
            event_id="g:retain:commence",
            kind="commence",
            group_id="g:retain",
            effective="2024-01-01",
            scope=TemporalScope(target_statute=base.statute_id),
            source=operation.source,
        ),
    )
    ordinary_accounts: list = []
    ordinary = compile_timelines_ex(
        base,
        [operation],
        temporal_events=events,
        include_plan=True,
        complete_version_index_account_out=ordinary_accounts,
    )
    assert ordinary.timeline_plan is not None
    assert ordinary.timeline_plan.operations
    owned_identity = ordinary.timeline_plan.operations[0].reference.identity
    assert owned_identity.identity_status == "resolved"
    assert owned_identity.occurrence_id
    ordinary_root = ordinary_accounts[0].operation_receipts[0].occurrence_root

    real_plan_type = timeline_module.TimelineCompilationPlan

    def fail_plan_construction(**kwargs: Any) -> Any:
        if kwargs.get("operations"):
            raise ValueError("synthetic observer plan failure")
        return real_plan_type(**kwargs)

    monkeypatch.setattr(
        timeline_module,
        "TimelineCompilationPlan",
        fail_plan_construction,
    )
    failed_accounts: list = []
    failed = compile_timelines_ex(
        base,
        [operation],
        temporal_events=events,
        include_plan=True,
        complete_version_index_account_out=failed_accounts,
    )
    assert failed.timeline_plan is not None
    assert failed.timeline_plan.observation_status == "unavailable"
    assert failed.timeline_plan.operations
    retained = failed.timeline_plan.operations[0].reference.identity
    assert retained.occurrence_id == owned_identity.occurrence_id
    assert retained.identity_status == owned_identity.identity_status
    assert retained.residual_codes == owned_identity.residual_codes
    assert failed_accounts[0].operation_receipts[0].occurrence_root == ordinary_root


@pytest.mark.parametrize(
    "disposition_name",
    [
        "SKIPPED_WITHHELD",
        "SKIPPED_EXCLUDED",
        "SKIPPED_UNAVAILABLE",
        "SKIPPED_FAILED",
        "SKIPPED_UNBOUND",
        "SKIPPED_NOT_REQUIRED",
        "SKIPPED_PREWRITE",
    ],
)
def test_producer_identity_join_is_total_for_every_disposition(
    disposition_name: str,
) -> None:
    """Every disposition commits a total producer-identity join."""
    from lawvm.core.ir import LegalAddress
    from lawvm.core.timeline_occurrence import (
        TimelineBindingWorkDisposition,
        TimelineBindingWorkItem,
        TimelineBoundVersionSeed,
        TimelineHistoryOriginKind,
        TimelineInputOccurrenceRef,
        TimelineInputPopulationKind,
        TimelineNamedTargetBinding,
        TimelineTargetBindingDisposition,
        TimelineTargetBindingMethod,
        TimelineVersionExecution,
        TimelineVersionExecutionDisposition,
        TimelineVersionIndexDisposition,
        TimelineVersionIndexItem,
        TimelineVersionSeedDisposition,
        TimelineWorkTargetBinding,
        join_timeline_history_producer_identity,
        project_timeline_history_candidate_occurrence,
    )
    from lawvm.core.timeline_plan import (
        TimelineCompilationPlan,
        TimelinePlanOperation,
        TimelinePlanOperationIdentity,
        TimelinePlanOperationRef,
    )

    disposition = TimelineVersionIndexDisposition[disposition_name]
    address = LegalAddress(path=(("section", "1"),))
    identity = TimelinePlanOperationIdentity(
        effect_id="effect-total",
        occurrence_id="occ-total",
        identity_status="resolved",
    )
    plan_operation = TimelinePlanOperation(
        reference=TimelinePlanOperationRef(
            source_statute="2024/total",
            operation_id="total-op",
            sequence=0,
            target=address,
            occurrence_index=0,
            identity=identity,
        ),
        action="replace",
        effective="2024-01-01",
        disposition="planned",
    )
    plan = TimelineCompilationPlan(
        input_account_root=_ROOT_A,
        observation_status="complete",
        declared_population_status="complete",
        identity_capture_status="complete",
        execution_observation_status="not_observed",
        operations=(plan_operation,),
        events=(),
        migrations=(),
        selected_operation_order=(),
        standalone_event_ids=(),
        dependencies=(),
    )
    binding = TimelineWorkTargetBinding(
        work_item=TimelineBindingWorkItem(
            occurrence_ref=TimelineInputOccurrenceRef(
                input_account_root=_ROOT_A,
                population_kind=TimelineInputPopulationKind.OPERATION_ROW,
                occurrence_coordinate=0,
            ),
            disposition=TimelineBindingWorkDisposition.REQUIRES_BINDING,
            named_source_target=address,
        ),
        disposition=TimelineTargetBindingDisposition.BOUND,
        named_binding=TimelineNamedTargetBinding(
            named_source_target=address,
            bound_target=address,
            method=TimelineTargetBindingMethod.EXACT,
        ),
    )
    seed = TimelineBoundVersionSeed(
        binding=binding,
        disposition=TimelineVersionSeedDisposition.SKIPPED_UNAVAILABLE,
        address=None,
        version=None,
    )
    execution = TimelineVersionExecution(
        seed=seed,
        disposition=TimelineVersionExecutionDisposition.SKIPPED_UNAVAILABLE,
        write_address=None,
        deltas=(),
    )
    item = TimelineVersionIndexItem(
        execution=execution,
        disposition=disposition,
        address=None,
        version=None,
        snapshot_ownership=None,
    )
    joined = join_timeline_history_producer_identity(
        occurrence_coordinate=0,
        plan=plan,
        plan_operations={0: plan_operation},
    )
    assert joined.occurrence_id == "occ-total"
    assert joined.identity_status == "resolved"
    candidate = project_timeline_history_candidate_occurrence(
        item,
        population_kind=TimelineHistoryOriginKind.EXECUTED_OPERATION,
        plan_operation=plan_operation,
        producer_identity=joined,
    )
    assert candidate.producer_identity is not None
    assert candidate.producer_occurrence_id == "occ-total"
    assert candidate.producer_identity.identity_status == "resolved"


def test_producer_identity_join_is_total_for_indexed_disposition() -> None:
    """Indexed disposition also commits the total producer-identity join."""
    from lawvm.core.ir import IRNode, LegalAddress, ProvisionVersion
    from lawvm.core.provenance import OperationSource
    from lawvm.core.semantic_types import IRNodeKind
    from lawvm.core.timeline_occurrence import (
        TimelineBindingWorkDisposition,
        TimelineBindingWorkItem,
        TimelineBoundVersionSeed,
        TimelineHistoryOriginKind,
        TimelineInputOccurrenceRef,
        TimelineInputPopulationKind,
        TimelineNamedTargetBinding,
        TimelineSnapshotOwnership,
        TimelineTargetBindingDisposition,
        TimelineTargetBindingMethod,
        TimelineVersionExecution,
        TimelineVersionExecutionDisposition,
        TimelineVersionIndexDisposition,
        TimelineVersionIndexItem,
        TimelineVersionSeedDisposition,
        TimelineWorkTargetBinding,
        join_timeline_history_producer_identity,
        project_timeline_history_candidate_occurrence,
    )
    from lawvm.core.timeline_plan import (
        TimelineCompilationPlan,
        TimelinePlanOperation,
        TimelinePlanOperationIdentity,
        TimelinePlanOperationRef,
    )

    address = LegalAddress(path=(("section", "1"),))
    identity = TimelinePlanOperationIdentity(
        effect_id="effect-indexed",
        occurrence_id="occ-indexed",
        identity_status="resolved",
    )
    plan_operation = TimelinePlanOperation(
        reference=TimelinePlanOperationRef(
            source_statute="2024/indexed",
            operation_id="indexed-op",
            sequence=0,
            target=address,
            occurrence_index=0,
            identity=identity,
        ),
        action="replace",
        effective="2024-01-01",
        disposition="planned",
    )
    plan = TimelineCompilationPlan(
        input_account_root=_ROOT_A,
        observation_status="complete",
        declared_population_status="complete",
        identity_capture_status="complete",
        execution_observation_status="not_observed",
        operations=(plan_operation,),
        events=(),
        migrations=(),
        selected_operation_order=(),
        standalone_event_ids=(),
        dependencies=(),
    )
    version = ProvisionVersion(
        effective="2024-01-01",
        enacted="2024-01-01",
        content=IRNode(kind=IRNodeKind.SECTION, label="1", text="new"),
        source=OperationSource(statute_id="2024/indexed", effective="2024-01-01"),
        operation_sequence=0,
    )
    binding = TimelineWorkTargetBinding(
        work_item=TimelineBindingWorkItem(
            occurrence_ref=TimelineInputOccurrenceRef(
                input_account_root=_ROOT_A,
                population_kind=TimelineInputPopulationKind.OPERATION_ROW,
                occurrence_coordinate=0,
            ),
            disposition=TimelineBindingWorkDisposition.REQUIRES_BINDING,
            named_source_target=address,
        ),
        disposition=TimelineTargetBindingDisposition.BOUND,
        named_binding=TimelineNamedTargetBinding(
            named_source_target=address,
            bound_target=address,
            method=TimelineTargetBindingMethod.EXACT,
        ),
    )
    seed = TimelineBoundVersionSeed(
        binding=binding,
        disposition=TimelineVersionSeedDisposition.SEEDED,
        address=address,
        version=version,
    )
    from lawvm.core.timeline_occurrence import TimelineVersionDelta

    execution = TimelineVersionExecution(
        seed=seed,
        disposition=TimelineVersionExecutionDisposition.EXECUTED,
        write_address=address,
        deltas=(TimelineVersionDelta(address=address, version=version),),
    )
    item = TimelineVersionIndexItem(
        execution=execution,
        disposition=TimelineVersionIndexDisposition.INDEXED,
        address=address,
        version=version,
        snapshot_ownership=TimelineSnapshotOwnership.NODE_ONLY,
    )
    joined = join_timeline_history_producer_identity(
        occurrence_coordinate=0,
        plan=plan,
        plan_operations={0: plan_operation},
    )
    candidate = project_timeline_history_candidate_occurrence(
        item,
        population_kind=TimelineHistoryOriginKind.EXECUTED_OPERATION,
        plan_operation=plan_operation,
        producer_identity=joined,
    )
    assert candidate.producer_occurrence_id == "occ-indexed"


def test_occurrence_root_schema_bumped_with_no_consumer_disposition() -> None:
    """Occurrence-root schema bumps remain internal without a crosswalk."""
    from lawvm.core import timeline_occurrence as occurrence_module

    assert (
        occurrence_module._TIMELINE_HISTORY_OCCURRENCE_ROOT_SCHEMA
        == "timeline.history_occurrence.candidate.internal.v4"
    )
    assert (
        occurrence_module._TIMELINE_HISTORY_OCCURRENCE_ROOT_SCHEMA_PREVIOUS
        == "timeline.history_occurrence.candidate.internal.v3"
    )
    assert (
        occurrence_module._TIMELINE_HISTORY_OCCURRENCE_ROOT_NO_CONSUMER_NO_PERSISTENCE
        is True
    )


def _empty_plan(*, observation_status: Literal["complete", "unavailable"] = "complete"):
    from lawvm.core.timeline_plan import TimelineCompilationPlan

    unavailable = observation_status == "unavailable"
    return TimelineCompilationPlan(
        input_account_root=_ROOT_A,
        observation_status=observation_status,
        declared_population_status="complete",
        identity_capture_status="unavailable" if unavailable else "complete",
        execution_observation_status="not_observed",
        operations=(),
        events=(),
        migrations=(),
        selected_operation_order=(),
        standalone_event_ids=(),
        dependencies=(),
    )


def _operation_ref(coordinate: int = 0) -> TimelineInputOccurrenceRef:
    return TimelineInputOccurrenceRef(
        input_account_root=_ROOT_A,
        population_kind=TimelineInputPopulationKind.OPERATION_ROW,
        occurrence_coordinate=coordinate,
    )


def _event_ref(coordinate: int = 0) -> TimelineInputOccurrenceRef:
    return TimelineInputOccurrenceRef(
        input_account_root=_ROOT_A,
        population_kind=TimelineInputPopulationKind.TEMPORAL_EVENT,
        occurrence_coordinate=coordinate,
    )


def test_binding_seed_rejects_overlapping_and_wrong_kind_partitions() -> None:
    plan = _empty_plan()
    accepted = _operation_ref(0)
    with pytest.raises(ValueError, match="disjoint"):
        TimelineBindingSeedInput(
            prewrite_plan=plan,
            input_account_root=_ROOT_A,
            accepted_operation_refs=(accepted,),
            withheld_operation_refs=(accepted,),
            excluded_operation_refs=(),
            executable_event_refs=(),
            excluded_event_refs=(),
        )
    with pytest.raises(ValueError, match="operation_row"):
        TimelineBindingSeedInput(
            prewrite_plan=plan,
            input_account_root=_ROOT_A,
            accepted_operation_refs=(_event_ref(0),),
            withheld_operation_refs=(),
            excluded_operation_refs=(),
            executable_event_refs=(),
            excluded_event_refs=(),
        )


def test_binding_work_names_planned_source_target_without_live_binding() -> None:
    from lawvm.core.ir import LegalAddress
    from lawvm.core.timeline_plan import (
        TimelineCompilationPlan,
        TimelinePlanOperation,
        TimelinePlanOperationRef,
    )

    named_target = LegalAddress(path=(("section", "99"),))
    reference = TimelinePlanOperationRef(
        source_statute="2026/87",
        operation_id="op-99",
        sequence=0,
        target=named_target,
        occurrence_index=0,
    )
    plan = TimelineCompilationPlan(
        input_account_root=_ROOT_A,
        observation_status="complete",
        declared_population_status="complete",
        identity_capture_status="complete",
        execution_observation_status="not_observed",
        operations=(
            TimelinePlanOperation(
                reference=reference,
                action="replace",
                effective="2026-01-01",
                disposition="planned",
            ),
        ),
        events=(),
        migrations=(),
        selected_operation_order=(reference,),
        standalone_event_ids=(),
        dependencies=(),
    )
    seed_input = TimelineBindingSeedInput(
        prewrite_plan=plan,
        input_account_root=_ROOT_A,
        accepted_operation_refs=(_operation_ref(0),),
        withheld_operation_refs=(),
        excluded_operation_refs=(),
        executable_event_refs=(),
        excluded_event_refs=(),
    )
    account = consume_timeline_binding_seed_input(seed_input)
    assert len(account.operation_items) == 1
    item = account.operation_items[0]
    assert type(item) is TimelineBindingWorkItem
    assert item.disposition is TimelineBindingWorkDisposition.REQUIRES_BINDING
    assert item.named_source_target == named_target
    assert item.binds_targets is False
    assert item.seeds_versions is False
    assert item.authorizes_mutation is False
    assert account.binds_targets is False
    assert account.seeds_versions is False
    assert account.authorizes_mutation is False
    owned = {named_target: object()}
    missing = LegalAddress(path=(("section", "100"),))
    exact = bind_timeline_named_source_target(
        named_target,
        owned_addresses=cast(Any, owned),
    )
    assert exact.method is TimelineTargetBindingMethod.EXACT
    assert exact.bound_target == named_target
    assert exact.binds_targets is True
    assert exact.seeds_versions is False
    assert exact.authorizes_mutation is False
    unbound = bind_timeline_named_source_target(
        missing,
        owned_addresses=cast(Any, owned),
    )
    assert unbound.method is TimelineTargetBindingMethod.NONE
    assert unbound.bound_target is None
    live = bind_timeline_binding_work_account(
        account,
        owned_addresses=cast(Any, owned),
    )
    assert live.binds_targets is True
    assert live.seeds_versions is False
    assert live.authorizes_mutation is False
    assert live.operation_bindings[0].disposition is TimelineTargetBindingDisposition.BOUND
    assert live.operation_bindings[0].named_binding is not None
    assert live.operation_bindings[0].named_binding.bound_target == named_target
    missing_live = bind_timeline_binding_work_account(
        account,
        owned_addresses={},
    )
    assert missing_live.operation_bindings[0].disposition is TimelineTargetBindingDisposition.UNBOUND
    from lawvm.core.ir import ProvisionVersion

    seed_version = ProvisionVersion(
        effective="2000-01-01",
        enacted="2000-01-01",
        content=None,
    )
    seeded = seed_timeline_target_binding_account(
        live,
        versions_by_address=cast(Any, {named_target: (seed_version,)}),
    )
    assert seeded.seeds_versions is True
    assert seeded.authorizes_mutation is False
    assert seeded.operation_seeds[0].disposition is TimelineVersionSeedDisposition.SEEDED
    assert seeded.operation_seeds[0].address == named_target
    assert seeded.operation_seeds[0].version is seed_version
    skipped = seed_timeline_target_binding_account(
        missing_live,
        versions_by_address={},
    )
    assert skipped.operation_seeds[0].disposition is TimelineVersionSeedDisposition.SKIPPED_UNBOUND
    assert skipped.operation_seeds[0].version is None
    with pytest.raises(ValueError, match="no seeded timeline"):
        seed_timeline_target_binding_account(
            live,
            versions_by_address={},
        )
    from lawvm.core.ir import IRNode, LegalOperation
    from lawvm.core.provenance import OperationSource
    from lawvm.core.semantic_types import IRNodeKind, StructuralAction

    replace_op = LegalOperation(
        op_id="seed-exec-replace",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=named_target,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new"),
        source=OperationSource(statute_id="2024/exec", effective="2024-01-01"),
    )
    executed = execute_timeline_bound_version_seed(
        seeded.operation_seeds[0],
        replace_op,
        write_address=named_target,
        effective="2024-01-01",
        enacted="2024-01-01",
        temporal_expires="",
        temporal_applicability=(),
        operation_applicability=(),
        replay_origin=None,
    )
    assert executed.disposition is TimelineVersionExecutionDisposition.EXECUTED
    assert executed.executes_versions is True
    assert executed.authorizes_mutation is False
    assert executed.descendant_policy is TimelineVersionDescendantPolicy.ALL
    assert executed.deltas[0].version.content is not None
    assert executed.deltas[0].version.content.text == "new"
    assert seeded.operation_seeds[0].version is seed_version
    missing_payload = LegalOperation(
        op_id="seed-exec-missing",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=named_target,
        payload=None,
        source=OperationSource(statute_id="2024/exec", effective="2024-01-01"),
    )
    failed = execute_timeline_bound_version_seed(
        seeded.operation_seeds[0],
        missing_payload,
        write_address=named_target,
        effective="2024-01-01",
        enacted="2024-01-01",
        temporal_expires="",
        temporal_applicability=(),
        operation_applicability=(),
        replay_origin=None,
    )
    assert failed.disposition is TimelineVersionExecutionDisposition.FAILED_MISSING_PAYLOAD
    assert failed.executes_versions is False
    assert failed.authorizes_mutation is False
    assert failed.deltas == ()
    assert failed.issues[0].kind == "missing_replace_payload"
    renumber_op = LegalOperation(
        op_id="seed-exec-renumber",
        sequence=2,
        action=StructuralAction.RENUMBER,
        target=named_target,
        destination=LegalAddress(path=(("section", "2"),)),
        source=OperationSource(statute_id="2024/exec", effective="2024-01-01"),
    )
    skipped_renumber = execute_timeline_bound_version_seed(
        seeded.operation_seeds[0],
        renumber_op,
        write_address=named_target,
        effective="2024-01-01",
        enacted="2024-01-01",
        temporal_expires="",
        temporal_applicability=(),
        operation_applicability=(),
        replay_origin=None,
    )
    assert skipped_renumber.disposition is TimelineVersionExecutionDisposition.SKIPPED_RENUMBER_FAMILY
    assert skipped_renumber.executes_versions is False
    assert skipped_renumber.authorizes_mutation is False
    assembled = assemble_timeline_version_execution_account(
        seeded,
        operation_executions=(executed,),
    )
    assert assembled.executes_versions is True
    assert assembled.authorizes_mutation is False
    assert assembled.operation_executions[0] is executed
    indexed = assemble_timeline_version_index(
        assembled,
        versions_by_address=cast(Any, {
            named_target: (seed_version, executed.deltas[0].version),
        }),
    )
    assert indexed.indexes_versions is True
    assert indexed.executes_versions is False
    assert indexed.authorizes_mutation is False
    assert indexed.operation_items[0].disposition is TimelineVersionIndexDisposition.INDEXED
    assert indexed.operation_items[0].version is executed.deltas[0].version
    assert (
        indexed.operation_items[0].snapshot_ownership
        is TimelineSnapshotOwnership.NODE_ONLY
    )
    assert indexed.names_snapshot_ownership is True
    with pytest.raises(ValueError, match="not present at the write address"):
        assemble_timeline_version_index(
            assembled,
            versions_by_address=cast(Any, {named_target: (seed_version,)}),
        )
    other_target = LegalAddress(path=(("section", "9"),))
    with pytest.raises(ValueError, match="seeded bound address"):
        execute_timeline_bound_version_seed(
            seeded.operation_seeds[0],
            replace_op,
            write_address=other_target,
            effective="2024-01-01",
            enacted="2024-01-01",
            temporal_expires="",
            temporal_applicability=(),
            operation_applicability=(),
            replay_origin=None,
        )


def test_materialize_pit_ex_consumes_indexed_snapshot_ownership() -> None:
    from dataclasses import replace as dc_replace

    from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation
    from lawvm.core.provenance import OperationSource
    from lawvm.core.semantic_types import IRNodeKind, StructuralAction
    from lawvm.core.temporal import ActivationRule, TemporalEvent, TemporalScope
    from lawvm.core.timeline import compile_timelines_ex, materialize_pit_ex

    parent = LegalAddress(path=(("section", "1"),))
    child = LegalAddress(path=(("section", "1"), ("subsection", "1")))
    base = IRStatute(
        statute_id="test/snapshot-ownership-pit",
        title="Indexed snapshot ownership",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="1",
                    children=(
                        IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="stale child"),
                    ),
                ),
            ),
        ),
    )
    complete_payload = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="snapshot child"),),
    )
    compiled = compile_timelines_ex(
        base,
        [
            LegalOperation(
                op_id="own-replace",
                sequence=0,
                action=StructuralAction.REPLACE,
                target=parent,
                payload=complete_payload,
                source=OperationSource(statute_id="2024/own", effective="2024-01-01"),
                group_id="own-group",
                snapshot_ownership="complete_subtree",
            )
        ],
        base_date="2000-01-01",
        temporal_events=(
            TemporalEvent(
                event_id="own-commence",
                kind="commence",
                scope=TemporalScope(target_statute=base.statute_id, exact_addresses=(parent,)),
                effective="2024-01-01",
                group_id="own-group",
                source=OperationSource(statute_id="2024/own", effective="2024-01-01"),
                activation_rule=ActivationRule(
                    kind="fixed_date",
                    effective_date="2024-01-01",
                ),
            ),
        ),
    )
    assert compiled.version_index_account is not None
    indexed = [
        item
        for item in compiled.version_index_account.operation_items
        if item.address == parent
        and item.snapshot_ownership is TimelineSnapshotOwnership.COMPLETE_SUBTREE
        and item.disposition.name != "SKIPPED_PREWRITE"
    ]
    assert indexed
    stripped_timelines = {
        address: dc_replace(
            timeline,
            versions=tuple(
                dc_replace(
                    version,
                    content=(
                        None
                        if version.content is None
                        else dc_replace(version.content, attrs={})
                    ),
                )
                for version in timeline.versions
            ),
        )
        for address, timeline in compiled.timelines.items()
    }
    result = materialize_pit_ex(
        stripped_timelines,
        "2024-06-01",
        base=base,
        version_index_account=compiled.version_index_account,
    )
    section = result.statute.body.children[0]
    assert section.kind is IRNodeKind.SECTION
    subsections = [node for node in section.children if node.kind is IRNodeKind.SUBSECTION]
    assert [(node.label, node.text) for node in subsections] == [("1", "snapshot child")]
    import inspect

    from lawvm.core import timeline as timeline_mod
    from lawvm.core import timeline_materialization as materialization

    source = inspect.getsource(materialization)
    pit_source = inspect.getsource(materialize_pit_ex)
    compile_source = inspect.getsource(timeline_mod)
    classify_source = inspect.getsource(classify_timeline_snapshot_ownership)
    name_source = inspect.getsource(name_timeline_snapshot_ownership)
    for blob in (source, pit_source, compile_source, classify_source, name_source):
        assert "lawvm_payload_completeness_kind" not in blob
        assert "lawvm_materialization_policy" not in blob
        assert "lawvm_tail_policy" not in blob


def test_indexed_versions_name_snapshot_ownership() -> None:
    from lawvm.core.ir import IRNode, ProvisionVersion
    from lawvm.core.semantic_types import IRNodeKind

    node_only = ProvisionVersion(
        effective="2024-01-01",
        enacted="2024-01-01",
        content=IRNode(kind=IRNodeKind.SECTION, label="1", text="plain"),
        snapshot_ownership="node_only",
    )
    complete = ProvisionVersion(
        effective="2024-01-01",
        enacted="2024-01-01",
        content=IRNode(kind=IRNodeKind.SECTION, label="1", text="complete"),
        snapshot_ownership="complete_subtree",
    )
    sparse = ProvisionVersion(
        effective="2024-01-01",
        enacted="2024-01-01",
        content=IRNode(kind=IRNodeKind.SECTION, label="1", text="sparse"),
        snapshot_ownership="sparse_overlay",
    )
    tombstone = ProvisionVersion(
        effective="2024-01-01",
        enacted="2024-01-01",
        content=None,
    )
    repeal = ProvisionVersion(
        effective="2024-01-01",
        enacted="2024-01-01",
        content=IRNode(
            kind=IRNodeKind.SECTION,
            label="1",
            text="",
            attrs={"lawvm_repeal_placeholder": "1"},
        ),
    )
    assert classify_timeline_snapshot_ownership(node_only) is TimelineSnapshotOwnership.NODE_ONLY
    assert (
        classify_timeline_snapshot_ownership(complete)
        is TimelineSnapshotOwnership.COMPLETE_SUBTREE
    )
    assert classify_timeline_snapshot_ownership(sparse) is TimelineSnapshotOwnership.SPARSE_OVERLAY
    assert classify_timeline_snapshot_ownership(tombstone) is TimelineSnapshotOwnership.TOMBSTONE
    assert classify_timeline_snapshot_ownership(repeal) is TimelineSnapshotOwnership.TOMBSTONE


def test_binding_work_records_unavailable_plan_without_naming_a_target() -> None:
    seed_input = TimelineBindingSeedInput(
        prewrite_plan=_empty_plan(observation_status="unavailable"),
        input_account_root=_ROOT_A,
        accepted_operation_refs=(_operation_ref(0),),
        withheld_operation_refs=(_operation_ref(1),),
        excluded_operation_refs=(_operation_ref(2),),
        executable_event_refs=(_event_ref(0),),
        excluded_event_refs=(_event_ref(1),),
    )
    account = consume_timeline_binding_seed_input(seed_input)
    assert [item.disposition for item in account.operation_items] == [
        TimelineBindingWorkDisposition.PLAN_UNAVAILABLE,
        TimelineBindingWorkDisposition.WITHHELD,
        TimelineBindingWorkDisposition.EXCLUDED,
    ]
    assert all(item.named_source_target is None for item in account.operation_items)
    assert [item.disposition for item in account.event_items] == [
        TimelineBindingWorkDisposition.PLAN_UNAVAILABLE,
        TimelineBindingWorkDisposition.EXCLUDED,
    ]
    live = bind_timeline_binding_work_account(account, owned_addresses={})
    assert [item.disposition for item in live.operation_bindings] == [
        TimelineTargetBindingDisposition.PLAN_UNAVAILABLE,
        TimelineTargetBindingDisposition.WITHHELD,
        TimelineTargetBindingDisposition.EXCLUDED,
    ]
    assert all(item.named_binding is None for item in live.operation_bindings)


def test_binding_work_rejects_plan_seed_disagreement() -> None:
    from lawvm.core.ir import LegalAddress
    from lawvm.core.timeline_plan import (
        TimelineCompilationPlan,
        TimelinePlanOperation,
        TimelinePlanOperationRef,
    )

    reference = TimelinePlanOperationRef(
        source_statute="2026/87",
        operation_id="op-1",
        sequence=0,
        target=LegalAddress(path=(("section", "1"),)),
        occurrence_index=0,
    )
    plan = TimelineCompilationPlan(
        input_account_root=_ROOT_A,
        observation_status="complete",
        declared_population_status="complete",
        identity_capture_status="complete",
        execution_observation_status="not_observed",
        operations=(
            TimelinePlanOperation(
                reference=reference,
                action="replace",
                effective="2026-01-01",
                disposition="withheld",
            ),
        ),
        events=(),
        migrations=(),
        selected_operation_order=(),
        standalone_event_ids=(),
        dependencies=(),
    )
    seed_input = TimelineBindingSeedInput(
        prewrite_plan=plan,
        input_account_root=_ROOT_A,
        accepted_operation_refs=(_operation_ref(0),),
        withheld_operation_refs=(),
        excluded_operation_refs=(),
        executable_event_refs=(),
        excluded_event_refs=(),
    )
    with pytest.raises(ValueError, match="does not match the seed partition"):
        consume_timeline_binding_seed_input(seed_input)


def _assert_receipt_commits_full_plan_identity(compiled, *, item_index: int = 0) -> None:
    """Assert one operation receipt root commits the full plan identity carrier."""
    from lawvm.core.timeline_occurrence import (
        TimelineHistoryOriginKind,
        join_timeline_history_producer_identity,
        project_timeline_history_candidate_occurrence,
    )

    assert compiled.complete_version_index_account is not None
    assert compiled.timeline_plan is not None
    account = compiled.complete_version_index_account
    item = account.legacy_index_account.operation_items[item_index]
    receipt = account.operation_receipts[item_index]
    plan = compiled.timeline_plan
    plan_operations = {
        operation.reference.occurrence_index: operation
        for operation in plan.operations
    }
    coordinate = (
        item.execution.seed.binding.work_item.occurrence_ref.occurrence_coordinate
    )
    joined = join_timeline_history_producer_identity(
        occurrence_coordinate=coordinate,
        plan=plan,
        plan_operations=plan_operations,
    )
    plan_operation = plan_operations.get(coordinate)
    assert plan_operation is not None
    assert joined == plan_operation.reference.identity
    expected_root = project_timeline_history_candidate_occurrence(
        item,
        population_kind=TimelineHistoryOriginKind.EXECUTED_OPERATION,
        plan_operation=plan_operation,
        producer_identity=joined,
    ).occurrence_root()
    assert receipt.occurrence_root == expected_root
    # Full identity carrier, not a nullable occurrence_id alone.
    assert joined.identity_status in {
        "resolved",
        "partial",
        "unresolved",
        "unavailable",
    }
    assert type(joined.residual_codes) is tuple


def _assert_event_receipt_commits_plan_event(compiled, *, item_index: int = 0) -> None:
    """Assert one event receipt root commits the exact plan-event proposition."""
    from lawvm.core.timeline_occurrence import (
        TimelineHistoryOriginKind,
        project_timeline_history_candidate_occurrence,
    )

    assert compiled.complete_version_index_account is not None
    assert compiled.timeline_plan is not None
    account = compiled.complete_version_index_account
    item = account.legacy_index_account.event_items[item_index]
    receipt = account.event_receipts[item_index]
    plan = compiled.timeline_plan
    matched = None
    for plan_event in plan.events:
        candidate = project_timeline_history_candidate_occurrence(
            item,
            population_kind=TimelineHistoryOriginKind.TEMPORAL_EVENT,
            plan_event=plan_event,
        )
        if candidate.occurrence_root() == receipt.occurrence_root:
            matched = plan_event
            break
    assert matched is not None
    assert matched.event_id
    assert receipt.occurrence_root == project_timeline_history_candidate_occurrence(
        item,
        population_kind=TimelineHistoryOriginKind.TEMPORAL_EVENT,
        plan_event=matched,
    ).occurrence_root()


@pytest.mark.parametrize(
    ("label", "builder"),
    [
        ("INDEXED", "indexed"),
        ("SKIPPED_FAILED", "failed"),
        ("SKIPPED_UNBOUND", "unbound"),
        ("SKIPPED_EXCLUDED", "excluded"),
        ("SKIPPED_WITHHELD", "withheld"),
        ("SKIPPED_UNAVAILABLE", "unavailable"),
        ("SKIPPED_PREWRITE", "prewrite"),
        ("SKIPPED_RENUMBER_FAMILY", "renumber_family"),
    ],
)
def test_production_dispositions_commit_full_producer_identity(
    label: str,
    builder: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Compile-to-finalize commits full identity per operation disposition."""
    import lawvm.core.timeline as timeline_module
    from lawvm.core.branch_authority import DRAFT_AUTHORITY
    from lawvm.core.ir import (
        IRNode,
        IRStatute,
        LegalAddress,
        LegalOperation,
        TargetVersionDependency,
    )
    from lawvm.core.provenance import OperationSource
    from lawvm.core.semantic_types import IRNodeKind, StructuralAction
    from lawvm.core.temporal import TemporalEvent, TemporalScope
    from lawvm.core.timeline import compile_timelines_ex
    from lawvm.core.timeline_occurrence import TimelineVersionIndexDisposition

    address = LegalAddress(path=(("section", "1"),))
    second = LegalAddress(path=(("section", "2"),))
    base = IRStatute(
        statute_id=f"test/operation-disposition-{builder}",
        title="Operation disposition",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(kind=IRNodeKind.SECTION, label="1", text="old-1"),
                IRNode(kind=IRNodeKind.SECTION, label="2", text="old-2"),
            ),
        ),
    )
    disposition = TimelineVersionIndexDisposition[label]
    if builder == "indexed":
        operation = LegalOperation(
            op_id="indexed-op",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=address,
            payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new"),
            source=OperationSource(statute_id="2024/indexed", effective="2024-01-01"),
            group_id="g:indexed",
        )
        events = (
            TemporalEvent(
                event_id="g:indexed:commence",
                kind="commence",
                group_id="g:indexed",
                effective="2024-01-01",
                scope=TemporalScope(target_statute=base.statute_id),
                source=operation.source,
            ),
        )
        compiled = compile_timelines_ex(
            base, [operation], temporal_events=events, include_plan=True
        )
        item_index = 0
    elif builder == "failed":
        operation = LegalOperation(
            op_id="failed-op",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=address,
            payload=None,
            source=OperationSource(statute_id="2024/failed", effective="2024-01-01"),
            group_id="g:failed",
        )
        events = (
            TemporalEvent(
                event_id="g:failed:commence",
                kind="commence",
                group_id="g:failed",
                effective="2024-01-01",
                scope=TemporalScope(target_statute=base.statute_id),
                source=operation.source,
            ),
        )
        compiled = compile_timelines_ex(
            base, [operation], temporal_events=events, include_plan=True
        )
        item_index = 0
    elif builder == "unbound":
        operation = LegalOperation(
            op_id="unbound-op",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "99"),)),
            payload=IRNode(kind=IRNodeKind.SECTION, label="99", text="x"),
            source=OperationSource(statute_id="2024/unbound", effective="2024-01-01"),
            group_id="g:unbound",
        )
        compiled = compile_timelines_ex(base, [operation], include_plan=True)
        item_index = 0
    elif builder == "excluded":
        operation = LegalOperation(
            op_id="excluded-op",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=address,
            payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new"),
            source=OperationSource(
                statute_id="2024/excluded",
                effective="2024-01-01",
                authority_layer=DRAFT_AUTHORITY,
                branch_id="draft",
            ),
            group_id="g:excluded",
        )
        compiled = compile_timelines_ex(base, [operation], include_plan=True)
        item_index = 0
    elif builder == "withheld":
        dep_a = TargetVersionDependency(
            source_statute_id="2024/b",
            target=second,
            rule_id="test.target_version",
            source_span=(0, 1),
        )
        dep_b = TargetVersionDependency(
            source_statute_id="2024/a",
            target=address,
            rule_id="test.target_version",
            source_span=(0, 1),
        )
        ops = [
            LegalOperation(
                op_id="a",
                sequence=0,
                action=StructuralAction.REPLACE,
                target=address,
                payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="n1"),
                source=OperationSource(statute_id="2024/a", effective="2024-01-01"),
                group_id="g:a",
                target_version_dependency=dep_a,
            ),
            LegalOperation(
                op_id="b",
                sequence=1,
                action=StructuralAction.REPLACE,
                target=second,
                payload=IRNode(kind=IRNodeKind.SECTION, label="2", text="n2"),
                source=OperationSource(statute_id="2024/b", effective="2024-01-01"),
                group_id="g:b",
                target_version_dependency=dep_b,
            ),
        ]
        compiled = compile_timelines_ex(base, ops, include_plan=True)
        item_index = 0
    elif builder == "unavailable":
        operation = LegalOperation(
            op_id="unavailable-op",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=address,
            payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new"),
            source=OperationSource(
                statute_id="2024/unavailable", effective="2024-01-01"
            ),
            group_id="g:unavailable",
        )
        real_plan = timeline_module.TimelineCompilationPlan

        def fail_plan(**kwargs):
            if kwargs.get("operations"):
                raise ValueError("synthetic plan observer failure")
            return real_plan(**kwargs)

        monkeypatch.setattr(timeline_module, "TimelineCompilationPlan", fail_plan)
        compiled = compile_timelines_ex(base, [operation], include_plan=True)
        item_index = 0
    elif builder == "prewrite":
        operation = LegalOperation(
            op_id="renumber-op",
            sequence=0,
            action=StructuralAction.RENUMBER,
            target=address,
            payload=None,
            destination=second,
            source=OperationSource(statute_id="2024/renumber", effective="2024-01-01"),
            group_id="g:renumber",
        )
        compiled = compile_timelines_ex(base, [operation], include_plan=True)
        item_index = 0
    elif builder == "renumber_family":
        operation = LegalOperation(
            op_id="renumber-family-op",
            sequence=0,
            action=StructuralAction.RENUMBER,
            target=address,
            payload=None,
            destination=second,
            source=OperationSource(
                statute_id="2024/renumber-family", effective="2024-01-01"
            ),
            group_id="g:renumber-family",
        )
        events = (
            TemporalEvent(
                event_id="g:renumber-family:commence",
                kind="commence",
                group_id="g:renumber-family",
                effective="2024-01-01",
                scope=TemporalScope(target_statute=base.statute_id),
                source=operation.source,
            ),
        )
        compiled = compile_timelines_ex(
            base, [operation], temporal_events=events, include_plan=True
        )
        item_index = 0
    else:
        raise AssertionError(builder)

    account = compiled.complete_version_index_account
    assert account is not None
    assert (
        account.legacy_index_account.operation_items[item_index].disposition
        is disposition
    )
    _assert_receipt_commits_full_plan_identity(compiled, item_index=item_index)


def test_event_only_skipped_not_required_commits_plan_event_receipt() -> None:
    """Event-only SKIPPED_NOT_REQUIRED commits an exact plan-event receipt."""
    from pathlib import Path

    from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation
    from lawvm.core.provenance import OperationSource
    from lawvm.core.semantic_types import IRNodeKind, StructuralAction
    from lawvm.core.temporal import TemporalEvent, TemporalScope
    from lawvm.core.timeline import compile_timelines_ex
    from lawvm.core.timeline_occurrence import (
        TimelineTargetBindingDisposition,
        TimelineVersionIndexDisposition,
        bind_timeline_binding_work_account,
    )

    address = LegalAddress(path=(("section", "1"),))
    base = IRStatute(
        statute_id="test/event-not-required",
        title="Event not required",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),),
        ),
    )
    operation = LegalOperation(
        op_id="indexed-for-event",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=address,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new"),
        source=OperationSource(statute_id="2024/nr", effective="2024-01-01"),
        group_id="g:nr",
    )
    events = (
        TemporalEvent(
            event_id="g:nr:commence",
            kind="commence",
            group_id="g:nr",
            effective="2024-01-01",
            scope=TemporalScope(target_statute=base.statute_id),
            source=operation.source,
        ),
    )
    compiled = compile_timelines_ex(
        base, [operation], temporal_events=events, include_plan=True
    )
    account = compiled.complete_version_index_account
    assert account is not None
    event_indexes = [
        index
        for index, item in enumerate(account.legacy_index_account.event_items)
        if item.disposition is TimelineVersionIndexDisposition.SKIPPED_NOT_REQUIRED
    ]
    assert event_indexes
    _assert_event_receipt_commits_plan_event(compiled, item_index=event_indexes[0])

    # Typed production-unreachability: operation bindings never emit NOT_REQUIRED.
    assert TimelineTargetBindingDisposition.NOT_REQUIRED.value == "not_required"
    source = Path(
        bind_timeline_binding_work_account.__code__.co_filename
    ).read_text(encoding="utf-8")
    # `_operation_binding` maps only WITHHELD/EXCLUDED/PLAN_UNAVAILABLE;
    # NOT_REQUIRED is assigned solely inside `_event_binding`.
    assert "def _operation_binding" in source
    assert "def _event_binding" in source
    op_fn = source.split("def _operation_binding", 1)[1].split(
        "def _event_binding", 1
    )[0]
    assert "NOT_REQUIRED" not in op_fn
    event_fn = source.split("def _event_binding", 1)[1].split(
        "return TimelineTargetBindingAccount", 1
    )[0]
    assert "NOT_REQUIRED" in event_fn


def test_absent_occurrence_id_partial_verdict_is_shared_with_plan() -> None:
    """The population owner and plan retain the same partial identity verdict."""
    from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation
    from lawvm.core.provenance import OperationSource
    from lawvm.core.semantic_types import IRNodeKind, StructuralAction
    from lawvm.core.temporal import TemporalEvent, TemporalScope
    from lawvm.core.timeline import compile_timelines_ex

    address = LegalAddress(path=(("section", "1"),))
    base = IRStatute(
        statute_id="test/absent-occurrence",
        title="Absent occurrence",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),),
        ),
    )

    def _compile(operation: LegalOperation):
        events = (
            TemporalEvent(
                event_id=f"{operation.group_id}:commence",
                kind="commence",
                group_id=operation.group_id or "g",
                effective="2024-01-01",
                scope=TemporalScope(target_statute=base.statute_id),
                source=operation.source,
            ),
        )
        return compile_timelines_ex(
            base, [operation], temporal_events=events, include_plan=True
        )

    # partial: effect_id present, occurrence_id absent, residual codes present
    partial_op = LegalOperation(
        op_id="partial-op",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=address,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="partial"),
        source=OperationSource(statute_id="2024/partial", effective="2024-01-01"),
        group_id="g:partial",
    )
    partial = _compile(partial_op)
    assert partial.timeline_plan is not None
    partial_identity = partial.timeline_plan.operations[0].reference.identity
    assert partial_identity.identity_status == "partial"
    assert partial_identity.occurrence_id is None
    assert partial_identity.effect_id
    assert partial_identity.residual_codes
    _assert_receipt_commits_full_plan_identity(partial)


def test_plan_construction_rejects_out_of_population_event_coordinate() -> None:
    """A plan's sole event row must own coordinate 0, not an
    arbitrary unique value.

    A regression found the prior check tested only coordinate *uniqueness*
    (``len(coordinates) != len(set(coordinates))``), so a plan declaring
    exactly one event could carry coordinate 99 -- unique, but outside the
    dense 0..len(events)-1 range the plan itself declares. Every event row
    must own exactly one coordinate in that exact range.
    """

    from lawvm.core.branch_authority import BranchContext
    from lawvm.core.timeline_plan import TimelineCompilationPlan, TimelinePlanEvent

    root = "sha256:" + ("d1" * 32)
    out_of_range_event = TimelinePlanEvent(
        event_id="e",
        kind="commence",
        effective="2024-01-01",
        expires="",
        source_statute="2024/e",
        binding_mode="standalone",
        selected=True,
        standalone=True,
        excluded_authority_context=False,
        occurrence_coordinate=99,
        authority_context=BranchContext(),
    )
    with pytest.raises(ValueError, match="form the exact dense population range"):
        TimelineCompilationPlan(
            input_account_root=root,
            observation_status="complete",
            declared_population_status="complete",
            identity_capture_status="complete",
            execution_observation_status="not_observed",
            operations=(),
            events=(out_of_range_event,),
            migrations=(),
            selected_operation_order=(),
            standalone_event_ids=("e",),
            dependencies=(),
        )


def _canonical_event_and_plan_event(
    *, occurrence_coordinate: int, standalone: bool = True
) -> tuple[Any, Any]:
    """Build a matching (canonical TemporalEvent, TimelinePlanEvent) pair."""

    from lawvm.core.branch_authority import branch_context_from_source
    from lawvm.core.provenance import OperationSource
    from lawvm.core.temporal import TemporalEvent, TemporalScope
    from lawvm.core.timeline_plan import TimelinePlanEvent

    source = OperationSource(statute_id="2024/plan-event", effective="2024-01-01")
    event = TemporalEvent(
        event_id="plan-event",
        kind="commence",
        group_id="g:plan-event",
        effective="2024-01-01",
        scope=TemporalScope(target_statute="test/plan-event"),
        source=source,
    )
    # `event.group_id` is non-empty, so `TemporalEvent.__post_init__`
    # canonicalizes the absent `binding_mode` to `OPERATION_GROUP`
    # ("operation_group") -- match that exactly so the pre-existing
    # The canonical-event join (checked before this helper's own plan-status
    # plan-status facts) does not spuriously fail first.
    assert event.binding_mode is not None
    plan_event = TimelinePlanEvent(
        event_id=event.event_id,
        kind=event.kind,
        effective=event.effective,
        expires="",
        source_statute=source.statute_id,
        binding_mode=event.binding_mode.value,
        selected=True,
        standalone=standalone,
        excluded_authority_context=False,
        occurrence_coordinate=occurrence_coordinate,
        authority_context=branch_context_from_source(source),
    )
    return event, plan_event


def test_finalizer_rejects_plan_missing_requested_event_coordinate() -> None:
    """A plan that omits a coordinate execution actually
    requests must be rejected outright, never treated as an absent (``None``)
    row admissible into a receipt.

    A regression found that when execution requests coordinate 1 but the
    complete plan carries only coordinate 0, ``_plan_event_by_coordinate``
    returned ``None`` rather than rejecting, and that ``None`` was then
    admitted into receipt construction by its caller.
    """

    from lawvm.core.timeline_occurrence import (
        TimelineBindingWorkDisposition,
        TimelineBindingWorkItem,
        TimelineHistoryEventOccurrencePopulation,
        _plan_event_by_coordinate,
    )
    from lawvm.core.timeline_plan import TimelineCompilationPlan

    root = "sha256:" + ("d2" * 32)
    event0, plan_event0 = _canonical_event_and_plan_event(occurrence_coordinate=0)
    event1, plan_event1 = _canonical_event_and_plan_event(occurrence_coordinate=1)
    # Execution's own typed event population declares two occurrences...
    population = TimelineHistoryEventOccurrencePopulation.build(
        events=(event0, event1),
        complete_history_input_root=root,
        input_account_root=root,
    )
    # ...but the freshly-read plan only ever carried the first (a plan
    # swapped in after binding, or one that never observed the second).
    plan = TimelineCompilationPlan(
        input_account_root=root,
        observation_status="complete",
        declared_population_status="complete",
        identity_capture_status="complete",
        execution_observation_status="not_observed",
        operations=(),
        events=(plan_event0,),
        migrations=(),
        selected_operation_order=(),
        standalone_event_ids=("plan-event",),
        dependencies=(),
    )
    event_ref = TimelineInputOccurrenceRef(
        input_account_root=root,
        population_kind=TimelineInputPopulationKind.TEMPORAL_EVENT,
        occurrence_coordinate=1,
    )
    work_item = TimelineBindingWorkItem(
        occurrence_ref=event_ref,
        disposition=TimelineBindingWorkDisposition.REQUIRES_BINDING,
        matched_plan_event=plan_event1,
    )
    with pytest.raises(
        ValueError,
        match="does not carry the requested event occurrence coordinate",
    ):
        _plan_event_by_coordinate(
            plan,
            occurrence_coordinate=1,
            event_population=population,
            work_item=work_item,
        )


def test_finalizer_rejects_drifted_plan_status_facts() -> None:
    """A plan-status fact (``selected``/``standalone``/
    ``excluded_authority_context``/``authority_context``) that drifts
    between binding time and finalization must be rejected, not only
    ``event_id``/``kind``/``effective``/``expires``/``source_statute``/
    ``binding_mode``.

    A regression found the claimed "full equality" join stopped at
    ``binding_mode`` and never compared the plan's selection/exclusion/
    authority facts at all. ``matched_plan_event`` freezes what binding
    actually saw; a freshly re-read plan event that differs from that
    witness in ``standalone`` alone -- while every field the old join
    checked still matches -- must still be rejected.
    """

    from lawvm.core.timeline_occurrence import (
        TimelineBindingWorkDisposition,
        TimelineBindingWorkItem,
        TimelineHistoryEventOccurrencePopulation,
        _plan_event_by_coordinate,
    )
    from lawvm.core.timeline_plan import TimelineCompilationPlan

    root = "sha256:" + ("d3" * 32)
    event0, plan_event_at_binding = _canonical_event_and_plan_event(
        occurrence_coordinate=0, standalone=True
    )
    _, drifted_plan_event = _canonical_event_and_plan_event(
        occurrence_coordinate=0, standalone=False
    )
    population = TimelineHistoryEventOccurrencePopulation.build(
        events=(event0,),
        complete_history_input_root=root,
        input_account_root=root,
    )
    # The freshly-read plan at finalization time carries the drifted row --
    # every field the old join checked (event_id/kind/effective/expires/
    # source_statute/binding_mode/authority_context) still matches the
    # canonical event, so only the new full-equality-against-the-witness
    # check can catch the `standalone` drift.
    plan = TimelineCompilationPlan(
        input_account_root=root,
        observation_status="complete",
        declared_population_status="complete",
        identity_capture_status="complete",
        execution_observation_status="not_observed",
        operations=(),
        events=(drifted_plan_event,),
        migrations=(),
        selected_operation_order=(),
        standalone_event_ids=(),
        dependencies=(),
    )
    event_ref = TimelineInputOccurrenceRef(
        input_account_root=root,
        population_kind=TimelineInputPopulationKind.TEMPORAL_EVENT,
        occurrence_coordinate=0,
    )
    work_item = TimelineBindingWorkItem(
        occurrence_ref=event_ref,
        disposition=TimelineBindingWorkDisposition.REQUIRES_BINDING,
        matched_plan_event=plan_event_at_binding,
    )
    with pytest.raises(
        ValueError,
        match="does not join the exact plan-status facts",
    ):
        _plan_event_by_coordinate(
            plan,
            occurrence_coordinate=0,
            event_population=population,
            work_item=work_item,
        )


def test_rejects_altered_content_with_stale_retained_hash() -> None:
    """Altered ``content`` with a retained (now-stale)
    ``content_hash`` must still move the finalized-map root and be rejected.

    A regression found ``_full_provision_version_projection`` committed the
    caller-carried ``content_hash`` verbatim, and ``ProvisionVersion``
    never proves that field matches ``content`` -- so a version whose
    content was altered while its old hash was retained left
    ``_finalized_map_root`` unchanged. The hash committed here is now
    always recomputed from ``version.content``.
    """

    from lawvm.core.branch_authority import BranchContext
    from lawvm.core.ir import IRNode, LegalAddress, ProvisionTimeline, ProvisionVersion
    from lawvm.core.ir_helpers import irnode_content_hash
    from lawvm.core.semantic_types import IRNodeKind
    from lawvm.core.timeline_occurrence import (
        TimelineVersionDelta,
        TimelineVersionExecution,
        TimelineVersionIndexItem,
        _finalized_map_root,
    )
    from lawvm.core.timeline_plan import TimelineCompilationPlan, TimelinePlanEvent

    address = LegalAddress(path=(("section", "1"),))
    root = "sha256:" + ("d4" * 32)
    content = IRNode(kind=IRNodeKind.SECTION, label="1", text="indexed-event")
    version = ProvisionVersion(
        effective="2024-01-01",
        enacted="2024-01-01",
        content=content,
        content_hash=irnode_content_hash(content),
        snapshot_ownership=TimelineSnapshotOwnership.NODE_ONLY.value,
    )
    plan_event = TimelinePlanEvent(
        event_id="indexed-event",
        kind="commence",
        effective="2024-01-01",
        expires="",
        source_statute="2024/indexed-event",
        binding_mode="standalone",
        selected=True,
        standalone=True,
        excluded_authority_context=False,
        occurrence_coordinate=0,
        authority_context=BranchContext(),
    )
    plan = TimelineCompilationPlan(
        input_account_root=root,
        observation_status="complete",
        declared_population_status="complete",
        identity_capture_status="complete",
        execution_observation_status="not_observed",
        operations=(),
        events=(plan_event,),
        migrations=(),
        selected_operation_order=(),
        standalone_event_ids=("indexed-event",),
        dependencies=(),
    )
    event_ref = TimelineInputOccurrenceRef(
        input_account_root=root,
        population_kind=TimelineInputPopulationKind.TEMPORAL_EVENT,
        occurrence_coordinate=0,
    )
    work = consume_timeline_binding_seed_input(
        TimelineBindingSeedInput(
            prewrite_plan=plan,
            input_account_root=root,
            accepted_operation_refs=(),
            withheld_operation_refs=(),
            excluded_operation_refs=(),
            executable_event_refs=(event_ref,),
            excluded_event_refs=(),
        )
    )
    seeded = seed_timeline_target_binding_account(
        bind_timeline_binding_work_account(work, owned_addresses={}),
        versions_by_address={},
    )
    execution = TimelineVersionExecution(
        seed=seeded.event_seeds[0],
        disposition=TimelineVersionExecutionDisposition.EXECUTED,
        write_address=address,
        deltas=(TimelineVersionDelta(address=address, version=version),),
    )
    index_account = TimelineVersionIndexAccount(
        execution_account=TimelineVersionExecutionAccount(
            seed_account=seeded,
            input_account_root=root,
            operation_executions=(),
            event_executions=(execution,),
        ),
        input_account_root=root,
        operation_items=(),
        event_items=(
            TimelineVersionIndexItem(
                execution=execution,
                disposition=TimelineVersionIndexDisposition.INDEXED,
                address=address,
                version=version,
                snapshot_ownership=TimelineSnapshotOwnership.NODE_ONLY,
            ),
        ),
    )
    receipt = TimelineHistoryOccurrenceReceipt(
        population_kind=TimelineHistoryOriginKind.TEMPORAL_EVENT,
        disposition=TimelineVersionIndexDisposition.INDEXED,
        sequence=0,
        occurrence_root=root,
    )
    altered_content = IRNode(kind=IRNodeKind.SECTION, label="1", text="ALTERED")
    stale_hash_version = ProvisionVersion(
        effective="2024-01-01",
        enacted="2024-01-01",
        content=altered_content,
        # Stale: the hash of the *original* content, not `altered_content`.
        content_hash=irnode_content_hash(content),
        snapshot_ownership=TimelineSnapshotOwnership.NODE_ONLY.value,
    )
    altered_timelines = {
        address: ProvisionTimeline(address=address, versions=(stale_hash_version,)),
    }
    complete_with_alteration = TimelineCompleteVersionIndexAccount(
        legacy_index_account=index_account,
        complete_history_input_root=root,
        finalized_map_root=_finalized_map_root(altered_timelines),
        base_receipts=(),
        operation_receipts=(),
        event_receipts=(receipt,),
        migration_receipts=(),
        contribution_receipts=(),
    )
    with pytest.raises(
        ValueError,
        match="(does not join an indexed event version|content_hash does not match)",
    ):
        TimelineVersionIndexFinalization(
            timelines=altered_timelines,
            legacy_index_account=index_account,
            complete_index_account=complete_with_alteration,
            produced_version_ledger=_synthetic_produced_ledger_for_map(altered_timelines)[0],
            join_populations=_synthetic_produced_ledger_for_map(altered_timelines)[1],
            base_population=_base_population_for_finalization(
                complete_with_alteration
            ),
        )


def _source_identity_projection_fixture():
    from lawvm.core.ir import IRNode, ProvisionVersion
    from lawvm.core.ir_helpers import irnode_content_hash
    from lawvm.core.provenance import ExpiryOverride, OperationSource, SourceAnchor
    from lawvm.core.semantic_types import IRNodeKind

    anchor = SourceAnchor(
        source_artifact_id="artifact:2024/1",
        byte_offset=10,
        byte_len=20,
        quote_hash="sha256:" + ("1a" * 32),
    )
    source = OperationSource(
        statute_id="2024/1",
        title="Source title",
        enacted="2023-12-20",
        effective="2024-01-01",
        expires="2026-01-01",
        expires_original="2025-01-01",
        expiry_chain=(
            ExpiryOverride(
                source_statute_id="2025/2",
                source_title="Extension title",
                enacted="2025-01-02",
                effective="2025-02-01",
                new_expires="2026-01-01",
                section_labels=frozenset({"1"}),
            ),
        ),
        raw_text="source wording",
        source_anchor=anchor,
        corrected_by="corr/2024/1",
        commencement_source="si/2024/1",
        commencement_title="Commencement title",
        authority_layer="enacted",
        legal_status="commenced",
        branch_id="branch-a",
        scenario_id="scenario-a",
        expected_apply_count=1,
    )
    content = IRNode(kind=IRNodeKind.SECTION, label="1", text="legal value")
    version = ProvisionVersion(
        effective="2024-01-01",
        enacted="2023-12-20",
        expires="2026-01-01",
        content=content,
        content_hash=irnode_content_hash(content),
        source=source,
        snapshot_ownership=TimelineSnapshotOwnership.NODE_ONLY.value,
    )
    return source, version


def test_full_version_projection_captures_complete_derivation_helpers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.core.timeline_occurrence as occurrence_module

    from lawvm.core.ir import ProvisionWriteOrigin, ScopePredicate
    from lawvm.core.semantic_types import StructuralAction
    from lawvm.core.timeline_occurrence import _full_provision_version_projection

    _source, version = _source_identity_projection_fixture()
    address = LegalAddress(path=(("section", "1"),))
    projected_version = replace(
        version,
        applicability=(
            ScopePredicate(
                dimension="territory",
                includes=frozenset({"FI"}),
            ),
        ),
        replay_origin=ProvisionWriteOrigin(
            op_id="captured-full-projection",
            action=StructuralAction.REPLACE,
            original_target=address,
            landed_target=address,
            resolved_effective="2024-01-01",
        ),
    )
    baseline = _full_provision_version_projection(projected_version)

    def replacement(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("replacement helper must not be traversed")

    for helper_name in (
        "_applicability_projection",
        "_replay_origin_projection",
        "irnode_content_hash",
        "_timeline_input_source_projection",
    ):
        monkeypatch.setattr(occurrence_module, helper_name, replacement)

    assert _full_provision_version_projection(projected_version) == baseline


@pytest.mark.parametrize(
    "field_name",
    (
        "title",
        "enacted",
        "expires",
        "expires_original",
        "expiry_chain",
        "raw_text",
        "corrected_by",
        "commencement_source",
        "commencement_title",
        "expected_apply_count",
    ),
)
def test_source_account_fields_do_not_remint_final_version_identity(
    field_name: str,
) -> None:
    from lawvm.core.provenance import ExpiryOverride
    from lawvm.core.timeline_occurrence import (
        _full_provision_version_projection,
        _provision_version_root,
    )

    source, version = _source_identity_projection_fixture()
    replacements: dict[str, object] = {
        "title": "Altered title",
        "enacted": "2023-12-21",
        "expires": "2027-01-01",
        "expires_original": "2025-02-01",
        "expiry_chain": (
            ExpiryOverride(source_statute_id="2025/3", new_expires="2027-01-01"),
        ),
        "raw_text": "altered source wording",
        "corrected_by": "corr/2024/2",
        "commencement_source": "si/2024/2",
        "commencement_title": "Altered commencement title",
        "expected_apply_count": 2,
    }
    altered_version = replace(
        version,
        source=replace(source, **{field_name: replacements[field_name]}),
    )

    assert _provision_version_root(altered_version) == _provision_version_root(version)
    assert _full_provision_version_projection(
        altered_version
    ) != _full_provision_version_projection(version)


@pytest.mark.parametrize(
    "field_name",
    (
        "statute_id",
        "effective",
        "source_artifact_id",
        "byte_offset",
        "byte_len",
        "quote_hash",
        "authority_layer",
        "legal_status",
        "branch_id",
        "scenario_id",
    ),
)
def test_closed_source_occurrence_fields_move_final_version_identity(
    field_name: str,
) -> None:
    from lawvm.core.timeline_occurrence import _provision_version_root

    source, version = _source_identity_projection_fixture()
    anchor = source.source_anchor
    assert anchor is not None
    if field_name in {"source_artifact_id", "byte_offset", "byte_len", "quote_hash"}:
        anchor_replacements: dict[str, object] = {
            "source_artifact_id": "artifact:2024/2",
            "byte_offset": 11,
            "byte_len": 21,
            "quote_hash": "sha256:" + ("2b" * 32),
        }
        altered_source = replace(
            source,
            source_anchor=replace(
                anchor,
                **{field_name: anchor_replacements[field_name]},
            ),
        )
    else:
        source_replacements: dict[str, object] = {
            "statute_id": "2024/2",
            "effective": "2024-01-02",
            "authority_layer": "proposal",
            "legal_status": "uncommenced",
            "branch_id": "branch-b",
            "scenario_id": "scenario-b",
        }
        altered_source = replace(
            source,
            **{field_name: source_replacements[field_name]},
        )
    assert _provision_version_root(
        replace(version, source=altered_source)
    ) != _provision_version_root(version)


def _compile_replace_with_descendant():
    """Compile a REPLACE that lands a real child descendant row."""

    from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation
    from lawvm.core.provenance import OperationSource
    from lawvm.core.semantic_types import IRNodeKind, StructuralAction
    from lawvm.core.temporal import TemporalEvent, TemporalScope
    from lawvm.core.timeline import compile_timelines_ex

    address = LegalAddress(path=(("section", "1"),))
    descendant_address = LegalAddress(
        path=(("section", "1"), ("subsection", "a"))
    )
    base = IRStatute(
        statute_id="test/replace-descendant",
        title="Replace descendant",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),),
        ),
    )
    payload = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(IRNode(kind=IRNodeKind.SUBSECTION, label="a", text="child"),),
    )
    operation = LegalOperation(
        op_id="replace-descendant-op",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=address,
        payload=payload,
        source=OperationSource(statute_id="2024/replace-descendant", effective="2024-01-01"),
        group_id="g:replace-descendant",
    )
    event = TemporalEvent(
        event_id="g:replace-descendant:commence",
        kind="commence",
        group_id="g:replace-descendant",
        effective="2024-01-01",
        scope=TemporalScope(target_statute=base.statute_id),
        source=operation.source,
    )
    compiled = compile_timelines_ex(
        base, [operation], temporal_events=(event,), include_plan=True
    )
    return compiled, descendant_address


def test_finalization_rejects_forged_descendant_with_arbitrary_fields() -> None:
    """An unsealed descendant write copying a real op_id must be rejected when
    its content, source, effective date, or operation_sequence do not match
    the receipted primary's own payload.
    """

    from lawvm.core.ir import IRNode, ProvisionTimeline, ProvisionVersion
    from lawvm.core.ir_helpers import irnode_content_hash
    from lawvm.core.provenance import OperationSource
    from lawvm.core.semantic_types import IRNodeKind
    from lawvm.core.timeline_occurrence import (
        TimelineCompleteVersionIndexAccount,
        TimelineVersionIndexFinalization,
        _finalized_map_root,
    )

    compiled, descendant_address = _compile_replace_with_descendant()
    assert compiled.complete_version_index_account is not None
    real_descendant_timeline = compiled.timelines[descendant_address]
    real_descendant_version = real_descendant_timeline.versions[-1]
    real_origin = real_descendant_version.replay_origin
    assert real_origin is not None
    assert real_origin._seal is None  # descendant writes are never sealed
    assert real_origin.op_id == "replace-descendant-op"
    assert real_origin.landed_target == descendant_address

    forged_content = IRNode(kind=IRNodeKind.SECTION, label="a", text="forged")
    forged_version = ProvisionVersion(
        effective="1999-01-01",
        enacted="1999-01-01",
        content=forged_content,
        content_hash=irnode_content_hash(forged_content),
        operation_sequence=999,
        source=OperationSource(statute_id="2099/forged", effective="1999-01-01"),
        replay_origin=real_origin,
    )
    forged_timelines = dict(compiled.timelines)
    forged_timelines[descendant_address] = ProvisionTimeline(
        address=descendant_address,
        versions=(real_descendant_version, forged_version),
    )

    legacy_index_account = compiled.complete_version_index_account.legacy_index_account
    forged_complete = TimelineCompleteVersionIndexAccount(
        legacy_index_account=legacy_index_account,
        complete_history_input_root=(
            compiled.complete_version_index_account.complete_history_input_root
        ),
        finalized_map_root=_finalized_map_root(forged_timelines),
        base_receipts=compiled.complete_version_index_account.base_receipts,
        operation_receipts=compiled.complete_version_index_account.operation_receipts,
        event_receipts=compiled.complete_version_index_account.event_receipts,
        migration_receipts=(),
        contribution_receipts=(),
    )
    with pytest.raises(
        ValueError,
        match="(final-map occurrence does not biject|produced rows and map occurrences are not bijective|content_hash does not match|does not join an indexed)",
    ):
        TimelineVersionIndexFinalization(
            timelines=forged_timelines,
            legacy_index_account=legacy_index_account,
            complete_index_account=forged_complete,
            produced_version_ledger=_require_produced_version_ledger(compiled),
            join_populations=_require_join_populations(compiled),
            base_population=_base_population_for_finalization(forged_complete),
        )


def test_rejects_duplicate_genuine_unsealed_descendant() -> None:
    """A second byte-identical unsealed descendant row must not bypass the ledger."""

    from lawvm.core.ir import ProvisionTimeline
    from lawvm.core.timeline_occurrence import (
        TimelineCompleteVersionIndexAccount,
        TimelineVersionIndexFinalization,
        _finalized_map_root,
    )

    compiled, descendant_address = _compile_replace_with_descendant()
    assert compiled.produced_version_ledger is not None
    real_version = compiled.timelines[descendant_address].versions[-1]
    duplicated_timelines = dict(compiled.timelines)
    duplicated_timelines[descendant_address] = ProvisionTimeline(
        address=descendant_address,
        versions=(real_version, real_version),
    )
    legacy_index_account = compiled.complete_version_index_account.legacy_index_account
    duplicated_complete = TimelineCompleteVersionIndexAccount(
        legacy_index_account=legacy_index_account,
        complete_history_input_root=(
            compiled.complete_version_index_account.complete_history_input_root
        ),
        finalized_map_root=_finalized_map_root(duplicated_timelines),
        base_receipts=compiled.complete_version_index_account.base_receipts,
        operation_receipts=compiled.complete_version_index_account.operation_receipts,
        event_receipts=compiled.complete_version_index_account.event_receipts,
        migration_receipts=(),
        contribution_receipts=(),
    )
    with pytest.raises(
        ValueError,
        match="(final-map occurrence does not biject|produced rows and map occurrences are not bijective|content_hash does not match|does not join an indexed)",
    ):
        TimelineVersionIndexFinalization(
            timelines=duplicated_timelines,
            legacy_index_account=legacy_index_account,
            complete_index_account=duplicated_complete,
            produced_version_ledger=_require_produced_version_ledger(compiled),
            join_populations=_require_join_populations(compiled),
            base_population=_base_population_for_finalization(
                duplicated_complete
            ),
        )


def test_rejects_forged_descendant_with_altered_snapshot_ownership() -> None:
    """Altered descendant snapshot ownership must move the finalized-map join."""

    from dataclasses import replace as dc_replace

    from lawvm.core.ir import ProvisionTimeline
    from lawvm.core.timeline_occurrence import (
        TimelineCompleteVersionIndexAccount,
        TimelineVersionIndexFinalization,
        _finalized_map_root,
    )

    compiled, descendant_address = _compile_replace_with_descendant()
    real_version = compiled.timelines[descendant_address].versions[-1]
    forged_version = dc_replace(real_version, snapshot_ownership="tombstone")
    forged_timelines = dict(compiled.timelines)
    forged_timelines[descendant_address] = ProvisionTimeline(
        address=descendant_address,
        versions=(forged_version,),
    )
    legacy_index_account = compiled.complete_version_index_account.legacy_index_account
    forged_complete = TimelineCompleteVersionIndexAccount(
        legacy_index_account=legacy_index_account,
        complete_history_input_root=(
            compiled.complete_version_index_account.complete_history_input_root
        ),
        finalized_map_root=_finalized_map_root(forged_timelines),
        base_receipts=compiled.complete_version_index_account.base_receipts,
        operation_receipts=compiled.complete_version_index_account.operation_receipts,
        event_receipts=compiled.complete_version_index_account.event_receipts,
        migration_receipts=(),
        contribution_receipts=(),
    )
    with pytest.raises(
        ValueError,
        match="(final-map occurrence does not biject|produced rows and map occurrences are not bijective|content_hash does not match|does not join an indexed)",
    ):
        TimelineVersionIndexFinalization(
            timelines=forged_timelines,
            legacy_index_account=legacy_index_account,
            complete_index_account=forged_complete,
            produced_version_ledger=_require_produced_version_ledger(compiled),
            join_populations=_require_join_populations(compiled),
            base_population=_base_population_for_finalization(forged_complete),
        )


def test_rejects_forged_descendant_with_altered_semantic_replay_origin() -> None:
    """A descendant with an altered semantic origin action must be rejected."""

    from dataclasses import replace as dc_replace

    from lawvm.core.ir import ProvisionTimeline
    from lawvm.core.semantic_types import StructuralAction
    from lawvm.core.timeline_occurrence import (
        TimelineCompleteVersionIndexAccount,
        TimelineVersionIndexFinalization,
        _finalized_map_root,
    )

    compiled, descendant_address = _compile_replace_with_descendant()
    real_version = compiled.timelines[descendant_address].versions[-1]
    assert real_version.replay_origin is not None
    forged_origin = dc_replace(
        real_version.replay_origin,
        action=StructuralAction.REPEAL,
    )
    forged_version = dc_replace(real_version, replay_origin=forged_origin)
    forged_timelines = dict(compiled.timelines)
    forged_timelines[descendant_address] = ProvisionTimeline(
        address=descendant_address,
        versions=(forged_version,),
    )

    legacy_index_account = compiled.complete_version_index_account.legacy_index_account
    forged_complete = TimelineCompleteVersionIndexAccount(
        legacy_index_account=legacy_index_account,
        complete_history_input_root=(
            compiled.complete_version_index_account.complete_history_input_root
        ),
        finalized_map_root=_finalized_map_root(forged_timelines),
        base_receipts=compiled.complete_version_index_account.base_receipts,
        operation_receipts=compiled.complete_version_index_account.operation_receipts,
        event_receipts=compiled.complete_version_index_account.event_receipts,
        migration_receipts=(),
        contribution_receipts=(),
    )
    with pytest.raises(
        ValueError,
        match="(final-map occurrence does not biject|produced rows and map occurrences are not bijective|content_hash does not match|does not join an indexed)",
    ):
        TimelineVersionIndexFinalization(
            timelines=forged_timelines,
            legacy_index_account=legacy_index_account,
            complete_index_account=forged_complete,
            produced_version_ledger=_require_produced_version_ledger(compiled),
            join_populations=_require_join_populations(compiled),
            base_population=_base_population_for_finalization(forged_complete),
        )


def test_preserves_genuine_descendant_acceptance() -> None:
    """Negative companion to the forged-descendant regression: the real,
    compile-owned descendant row for the same REPLACE must still be
    accepted unmodified (the validation must not have overtightened the genuine
    lane it hardens)."""

    from lawvm.core.timeline_occurrence import (
        TimelineCompleteVersionIndexAccount,
        TimelineVersionIndexFinalization,
        _finalized_map_root,
    )

    compiled, descendant_address = _compile_replace_with_descendant()
    assert compiled.complete_version_index_account is not None
    assert descendant_address in compiled.timelines

    legacy_index_account = compiled.complete_version_index_account.legacy_index_account
    genuine_complete = TimelineCompleteVersionIndexAccount(
        legacy_index_account=legacy_index_account,
        complete_history_input_root=(
            compiled.complete_version_index_account.complete_history_input_root
        ),
        finalized_map_root=_finalized_map_root(compiled.timelines),
        base_receipts=compiled.complete_version_index_account.base_receipts,
        operation_receipts=compiled.complete_version_index_account.operation_receipts,
        event_receipts=compiled.complete_version_index_account.event_receipts,
        migration_receipts=(),
        contribution_receipts=(),
    )
    TimelineVersionIndexFinalization(
        timelines=compiled.timelines,
        legacy_index_account=legacy_index_account,
        complete_index_account=genuine_complete,
        produced_version_ledger=_require_produced_version_ledger(compiled),
        join_populations=_require_join_populations(compiled),
        base_population=_base_population_for_finalization(genuine_complete),
    )


def test_finalization_rejects_duplicate_renumber_primary() -> None:
    """A byte-identical duplicate of a legitimate sealed RENUMBER primary
    landed write at the same address must be rejected.
    """

    from lawvm.core.ir import (
        IRNode,
        IRStatute,
        LegalAddress,
        LegalOperation,
        ProvisionTimeline,
    )
    from lawvm.core.provenance import OperationSource
    from lawvm.core.semantic_types import IRNodeKind, StructuralAction
    from lawvm.core.temporal import TemporalEvent, TemporalScope
    from lawvm.core.timeline import compile_timelines_ex
    from lawvm.core.timeline_occurrence import (
        TimelineCompleteVersionIndexAccount,
        TimelineVersionIndexFinalization,
        _finalized_map_root,
    )

    address = LegalAddress(path=(("section", "1"),))
    destination = LegalAddress(path=(("section", "2"),))
    base = IRStatute(
        statute_id="test/renumber-duplicate",
        title="Renumber duplicate",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),),
        ),
    )
    operation = LegalOperation(
        op_id="renumber-duplicate-op",
        sequence=0,
        action=StructuralAction.RENUMBER,
        target=address,
        payload=None,
        destination=destination,
        source=OperationSource(statute_id="2024/renumber-duplicate", effective="2024-01-01"),
        group_id="g:renumber-duplicate",
    )
    event = TemporalEvent(
        event_id="g:renumber-duplicate:commence",
        kind="commence",
        group_id="g:renumber-duplicate",
        effective="2024-01-01",
        scope=TemporalScope(target_statute=base.statute_id),
        source=operation.source,
    )
    compiled = compile_timelines_ex(
        base, [operation], temporal_events=(event,), include_plan=True
    )
    assert compiled.complete_version_index_account is not None
    real_destination_timeline = compiled.timelines[destination]
    real_version = real_destination_timeline.versions[-1]
    assert real_version.replay_origin is not None
    assert real_version.replay_origin._seal is not None

    duplicated_timelines = dict(compiled.timelines)
    duplicated_timelines[destination] = ProvisionTimeline(
        address=destination,
        versions=(real_version, real_version),
    )

    legacy_index_account = compiled.complete_version_index_account.legacy_index_account
    duplicated_complete = TimelineCompleteVersionIndexAccount(
        legacy_index_account=legacy_index_account,
        complete_history_input_root=(
            compiled.complete_version_index_account.complete_history_input_root
        ),
        finalized_map_root=_finalized_map_root(duplicated_timelines),
        base_receipts=compiled.complete_version_index_account.base_receipts,
        operation_receipts=compiled.complete_version_index_account.operation_receipts,
        event_receipts=compiled.complete_version_index_account.event_receipts,
        migration_receipts=(),
        contribution_receipts=(),
    )
    with pytest.raises(
        ValueError,
        match="(final-map occurrence does not biject|produced rows and map occurrences are not bijective|content_hash does not match|does not join an indexed)",
    ):
        TimelineVersionIndexFinalization(
            timelines=duplicated_timelines,
            legacy_index_account=legacy_index_account,
            complete_index_account=duplicated_complete,
            produced_version_ledger=_require_produced_version_ledger(compiled),
            join_populations=_require_join_populations(compiled),
            base_population=_base_population_for_finalization(
                duplicated_complete
            ),
        )


def test_finalization_rejects_altered_content_derived_row() -> None:
    """A sibling row claiming to be a typed exact-descendant relabel must
    match the actual relabel projection exactly.
    """

    from lawvm.core.ir import (
        IRNode,
        IRStatute,
        LegalAddress,
        LegalOperation,
        ProvisionTimeline,
        ProvisionVersion,
    )
    from lawvm.core.ir_helpers import irnode_content_hash
    from lawvm.core.provenance import OperationSource
    from lawvm.core.semantic_types import IRNodeKind, StructuralAction
    from lawvm.core.temporal import TemporalEvent, TemporalScope
    from lawvm.core.timeline import compile_timelines_ex
    from lawvm.core.timeline_addresses import _retarget_root_node
    from lawvm.core.timeline_occurrence import (
        TimelineCompleteVersionIndexAccount,
        TimelineVersionIndexFinalization,
        _finalized_map_root,
    )

    address = LegalAddress(path=(("section", "1"),))
    destination = LegalAddress(path=(("section", "2"),))
    sibling = LegalAddress(path=(("section", "3"),))
    base = IRStatute(
        statute_id="test/derived-row",
        title="Derived row",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),),
        ),
    )
    operation = LegalOperation(
        op_id="derived-renumber-op",
        sequence=0,
        action=StructuralAction.RENUMBER,
        target=address,
        payload=None,
        destination=destination,
        source=OperationSource(statute_id="2024/derived-row", effective="2024-01-01"),
        group_id="g:derived-row",
    )
    event = TemporalEvent(
        event_id="g:derived-row:commence",
        kind="commence",
        group_id="g:derived-row",
        effective="2024-01-01",
        scope=TemporalScope(target_statute=base.statute_id),
        source=operation.source,
    )
    compiled = compile_timelines_ex(
        base, [operation], temporal_events=(event,), include_plan=True
    )
    assert compiled.complete_version_index_account is not None
    real_destination_timeline = compiled.timelines[destination]
    real_version = real_destination_timeline.versions[-1]
    real_origin = real_version.replay_origin
    assert real_origin is not None and real_origin._seal is not None
    real_content = real_version.content
    assert real_content is not None

    # The *genuine* relabel projection onto the sibling address -- what a
    # real exact-descendant relabel would produce.
    genuine_relabel = _retarget_root_node(real_content, sibling)
    # An altered node that is NOT that genuine relabel, but whose own
    # (self-consistent) content_hash matches the altered content itself --
    # a forger who recomputes the hash locally rather than reusing the
    # stale value the prior code trusted.
    altered_content = IRNode(kind=IRNodeKind.SECTION, label="3", text="altered-derived")
    assert irnode_content_hash(altered_content) != irnode_content_hash(genuine_relabel)
    altered_version = ProvisionVersion(
        effective=real_version.effective,
        enacted=real_version.enacted,
        content=altered_content,
        content_hash=irnode_content_hash(altered_content),
        replay_origin=real_origin,
    )
    forged_timelines = dict(compiled.timelines)
    forged_timelines[sibling] = ProvisionTimeline(
        address=sibling, versions=(altered_version,)
    )

    legacy_index_account = compiled.complete_version_index_account.legacy_index_account
    forged_complete = TimelineCompleteVersionIndexAccount(
        legacy_index_account=legacy_index_account,
        complete_history_input_root=(
            compiled.complete_version_index_account.complete_history_input_root
        ),
        finalized_map_root=_finalized_map_root(forged_timelines),
        base_receipts=compiled.complete_version_index_account.base_receipts,
        operation_receipts=compiled.complete_version_index_account.operation_receipts,
        event_receipts=compiled.complete_version_index_account.event_receipts,
        migration_receipts=(),
        contribution_receipts=(),
    )
    with pytest.raises(
        ValueError,
        match="(final-map occurrence does not biject|produced rows and map occurrences are not bijective|content_hash does not match|does not join an indexed)",
    ):
        TimelineVersionIndexFinalization(
            timelines=forged_timelines,
            legacy_index_account=legacy_index_account,
            complete_index_account=forged_complete,
            produced_version_ledger=_require_produced_version_ledger(compiled),
            join_populations=_require_join_populations(compiled),
            base_population=_base_population_for_finalization(forged_complete),
        )


class TestDeclaredProducerPopulation:
    """The five-partition producer denominator is fixed before any write."""

    @staticmethod
    def _version():
        from lawvm.core.ir import IRNode, IRNodeKind, ProvisionVersion
        from lawvm.core.ir_helpers import irnode_content_hash

        node = IRNode(kind=IRNodeKind.SECTION, label="1", text="declared")
        return ProvisionVersion(
            effective="1990-01-01",
            enacted="1990-01-01",
            content=node,
            content_hash=irnode_content_hash(node),
        )

    @staticmethod
    def _base_producer(
        root: str,
        *,
        coordinate: int = 0,
        seed_kind: Literal["structural", "title_or_facet"] = "structural",
    ):
        from lawvm.core.timeline_occurrence import BaseVersionProducer

        return BaseVersionProducer(
            input_occurrence_ref=TimelineInputOccurrenceRef(
                input_account_root=root,
                population_kind=TimelineInputPopulationKind.OPERATION_ROW,
                occurrence_coordinate=coordinate,
            ),
            base_occurrence_root=root,
            terminal_receipt_root=root,
            seed_kind=seed_kind,
        )

    @staticmethod
    def _operation_producer(
        root: str,
        *,
        input_root: str | None = None,
        coordinate: int = 0,
    ):
        from lawvm.core.timeline_occurrence import OperationVersionProducer

        return OperationVersionProducer(
            input_occurrence_ref=TimelineInputOccurrenceRef(
                input_account_root=root if input_root is None else input_root,
                population_kind=TimelineInputPopulationKind.OPERATION_ROW,
                occurrence_coordinate=coordinate,
            ),
            operation_occurrence_root=root,
            execution_terminal_receipt_root=root,
            candidate_occurrence_root=root,
        )

    @staticmethod
    def _temporal_producer(
        event_root: str,
        *,
        input_root: str = _ROOT_A,
        coordinate: int = 0,
    ):
        from lawvm.core.timeline_occurrence import TemporalEventVersionProducer

        return TemporalEventVersionProducer(
            event_occurrence_ref=TimelineInputOccurrenceRef(
                input_account_root=input_root,
                population_kind=TimelineInputPopulationKind.TEMPORAL_EVENT,
                occurrence_coordinate=coordinate,
            ),
            event_occurrence_root=event_root,
        )

    @staticmethod
    def _population(**overrides):
        from lawvm.core.timeline_occurrence import TimelineDeclaredProducerPopulation

        fields = {
            "base": (),
            "operation": (),
            "temporal_event": (),
            "migration": (),
            "committed_contribution": (),
        }
        fields.update(overrides)
        return TimelineDeclaredProducerPopulation(**fields)

    @staticmethod
    def _standalone_inputs(
        *,
        events,
        operations=(),
        base_statute_id: str = "test/statute",
        input_root: str = _ROOT_A,
    ):
        from lawvm.core.ir import build_legal_operation_without_scope_confidence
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

        operation_tuple = tuple(operations)
        event_tuple = tuple(events)
        legacy_account = TimelineCompilationInputAccount(
            base_statute_id=base_statute_id,
            base_date="",
            base_enacted_date="",
            base_root=input_root,
            operation_root=input_root,
            temporal_event_root=_temporal_event_root_from_ordered_events(
                event_tuple
            ),
            migration_event_root=input_root,
            authorization_root=input_root,
            authority_context_root=input_root,
            label_normalization_root=input_root,
            operation_count=len(operation_tuple),
            temporal_event_count=len(event_tuple),
            migration_event_count=0,
            authorization_count=0,
        )
        complete_account = TimelineCompleteHistoryInputAccount.from_legacy(
            legacy_account,
            ordered_temporal_event_root=(
                _ordered_temporal_event_root_from_tuple(event_tuple)
            ),
        )
        event_population = TimelineHistoryEventOccurrencePopulation.build(
            events=event_tuple,
            complete_history_input_root=complete_account.account_root,
            input_account_root=legacy_account.account_root,
        )
        authority_population = StandaloneEventAuthoritySelectionPopulation(
            selections=tuple(
                _temporal_event_authority_binding(
                    event,
                    list(operation_tuple),
                    event_occurrence_coordinate=event_coordinate,
                )
                for event_coordinate, event in enumerate(event_tuple)
            ),
            temporal_event_population=event_population,
            complete_history_input_account=complete_account,
        )
        return StandaloneEventPlanningInputPopulation(
            base_statute_id=base_statute_id,
            operations=operation_tuple,
            operation_identity_population=project_operation_identity_population(
                tuple(
                    build_legal_operation_without_scope_confidence(operation)
                    for operation in operation_tuple
                )
            ),
            temporal_event_population=event_population,
            authority_selection_population=authority_population,
        )

    @staticmethod
    def _standalone_operation_producer(input_population, *, coordinate: int = 0):
        from lawvm.core.timeline_identity import timeline_identity_hash
        from lawvm.core.timeline_occurrence import (
            OperationVersionProducer,
            TimelineInputOccurrenceRef,
            TimelineInputPopulationKind,
        )

        operation_root = (
            input_population.operation_identity_population.rows[
                coordinate
            ].producer_identity.producer_occurrence_root
        )
        return OperationVersionProducer(
            input_occurrence_ref=TimelineInputOccurrenceRef(
                input_account_root=(
                    input_population.temporal_event_population.input_account_root
                ),
                population_kind=TimelineInputPopulationKind.OPERATION_ROW,
                occurrence_coordinate=coordinate,
            ),
            operation_occurrence_root=operation_root,
            candidate_occurrence_root=timeline_identity_hash(
                {
                    "schema": "timeline.operation_candidate_occurrence.internal.v2",
                    "operation_occurrence_root": operation_root,
                }
            ),
            execution_terminal_receipt_root=timeline_identity_hash(
                {
                    "schema": "timeline.operation_terminal.internal.v2",
                    "operation_occurrence_root": operation_root,
                }
            ),
        )

    @classmethod
    def _standalone_operationless_plan(
        cls,
        *,
        event: Any,
        seeded_versions: tuple[tuple[LegalAddress, ProvisionVersion], ...],
        subject_target: str = "test/statute",
        base_statute_id: str = "test/statute",
        input_events: tuple[Any, ...] | None = None,
        event_coordinate: int = 0,
    ) -> tuple[Any, Any]:
        from lawvm.core.branch_authority import branch_context_from_source
        from lawvm.core.timeline_occurrence import (
            STANDALONE_EVENT_PLANNING_POLICY_ID,
            StandaloneEventOperationlessWriterSubject,
            TimelineMapWorkspace,
            timeline_temporal_event_occurrence_root,
        )
        from lawvm.core.timeline_temporal_events import (
            plan_standalone_temporal_event,
        )

        if event.source is None:
            raise AssertionError("operationless test event requires an exact source")
        if len(seeded_versions) > 2:
            raise AssertionError("test fixture supports at most two seeded addresses")
        roots = (_ROOT_A, _ROOT_B)
        base_producers = tuple(
            cls._base_producer(roots[coordinate], coordinate=coordinate)
            for coordinate, _seed in enumerate(seeded_versions)
        )
        input_population = cls._standalone_inputs(
            events=(event,) if input_events is None else input_events,
            base_statute_id=base_statute_id,
        )
        population_input_root = (
            input_population.temporal_event_population.input_account_root
        )
        event_producer = cls._temporal_producer(
            timeline_temporal_event_occurrence_root(event),
            input_root=population_input_root,
            coordinate=event_coordinate,
        )
        workspace = TimelineMapWorkspace(
            base_statute_id=base_statute_id,
            legacy_input_account_root=population_input_root,
        )
        workspace.declare_producer_population(
            cls._population(
                base=base_producers,
                temporal_event=(event_producer,),
            )
        )
        for (address, version), producer in zip(
            seeded_versions,
            base_producers,
            strict=True,
        ):
            workspace.seed_base_structural_version(
                address=address,
                version=version,
                producer=producer,
            )
        subject = StandaloneEventOperationlessWriterSubject(
            event=event,
            event_producer=event_producer,
            target_statute=subject_target,
            authority_source=event.source,
            branch_context=branch_context_from_source(event.source),
            planning_policy_id=STANDALONE_EVENT_PLANNING_POLICY_ID,
        )
        workspace.bind_standalone_event_input_population(
            input_population,
            planner=plan_standalone_temporal_event,
        )
        request = workspace.build_standalone_event_planning_request(subject)
        return workspace, plan_standalone_temporal_event(request)

    @staticmethod
    def _standalone_workspace_state(workspace: Any) -> dict[str, object]:
        private = workspace
        state = private._state

        def draft_state(draft: Any) -> tuple[object, ...]:
            return (
                id(draft),
                draft.producer,
                draft.output_role,
                draft.output_subject,
                draft.output_key,
                draft.address,
                draft.initial_version,
                draft.final_version,
                draft.enrichment_chain_root,
                draft.row_identity,
                draft.occurrence_handle,
            )

        return {
            "owner_id": id(state.owner),
            "state_id": id(state),
            "timelines_id": id(state.timelines),
            "timelines": dict(state.timelines),
            "timeline_value_ids": {
                address: id(timeline)
                for address, timeline in state.timelines.items()
            },
            "slots_id": id(state.slots),
            "slots": {
                address: (
                    id(slots),
                    tuple((id(slot), slot) for slot in slots),
                )
                for address, slots in state.slots.items()
            },
            "row_drafts_id": id(state.row_drafts),
            "row_drafts": tuple(
                draft_state(draft) for draft in state.row_drafts
            ),
            "production_joins_id": id(state.production_joins),
            "production_joins": tuple(
                (id(join), join) for join in state.production_joins
            ),
            "enrichment_joins_id": id(state.enrichment_joins),
            "enrichment_joins": tuple(
                (id(join), join) for join in state.enrichment_joins
            ),
            "draft_index_id": id(state.draft_by_output_key_root),
            "draft_index": {
                key_root: draft_state(draft)
                for key_root, draft in state.draft_by_output_key_root.items()
            },
            "next_handle": state.next_handle,
            "handle_index_id": id(state.handle_by_version_id),
            "handle_index": dict(state.handle_by_version_id),
            "declared_producers_id": id(state.declared_producers),
            "declared_producers": state.declared_producers,
            "standalone_binding_id": id(
                state.standalone_event_input_binding
            ),
            "standalone_binding": state.standalone_event_input_binding,
            "join_index_id": id(state.join_index_by_producer_root),
            "join_index": dict(state.join_index_by_producer_root),
            "application_ledger_id": id(state.standalone_event_applications),
            "application_ledger": tuple(
                (id(application), application)
                for application in state.standalone_event_applications
            ),
            "receipt_ledger_id": id(state.transformation_receipts),
            "receipt_ledger": tuple(
                (id(receipt), receipt)
                for receipt in state.transformation_receipts
            ),
            "finished": private._finished,
        }

    @classmethod
    def _assert_standalone_plan_refused_without_state_change(
        cls,
        *,
        workspace: Any,
        outcome: Any,
        expected_kind: Any,
    ) -> Any:
        from lawvm.core.timeline_occurrence import (
            StandaloneEventPlanApplicationContradicted,
        )

        before = cls._standalone_workspace_state(workspace)
        application = workspace.apply_standalone_event_plan(outcome)
        assert type(application) is StandaloneEventPlanApplicationContradicted
        assert application.contradiction.kind is expected_kind
        assert cls._standalone_workspace_state(workspace) == before
        return application

    def test_write_without_declaration_is_refused(self) -> None:
        from lawvm.core.timeline_occurrence import TimelineMapWorkspace

        workspace = TimelineMapWorkspace()
        with pytest.raises(ValueError, match="requires a declared producer population"):
            workspace.seed_base_structural_version(
                address=LegalAddress(path=(("section", "1"),)),
                version=self._version(),
                producer=self._base_producer(_ROOT_A),
            )

    def test_declaration_is_one_shot(self) -> None:
        from lawvm.core.timeline_occurrence import TimelineMapWorkspace

        workspace = TimelineMapWorkspace()
        workspace.declare_producer_population(self._population())
        with pytest.raises(ValueError, match="already declared"):
            workspace.declare_producer_population(self._population())

    def test_declaration_after_map_mutation_is_refused(self) -> None:
        from lawvm.core.timeline_occurrence import TimelineMapWorkspace

        workspace = TimelineMapWorkspace()
        workspace.install_empty_timeline(LegalAddress(path=(("section", "1"),)))
        with pytest.raises(ValueError, match="before any timeline write"):
            workspace.declare_producer_population(self._population())

    def test_undeclared_producer_is_refused(self) -> None:
        from lawvm.core.timeline_occurrence import TimelineMapWorkspace

        workspace = TimelineMapWorkspace()
        workspace.declare_producer_population(
            self._population(base=(self._base_producer(_ROOT_A),))
        )
        with pytest.raises(
            ValueError, match="not in the declared producer population"
        ):
            workspace.seed_base_structural_version(
                address=LegalAddress(path=(("section", "1"),)),
                version=self._version(),
                producer=self._base_producer(_ROOT_B),
            )

    def test_migration_partition_must_be_empty(self) -> None:
        from lawvm.core.timeline_occurrence import MigrationVersionProducer

        with pytest.raises(ValueError, match="must be exactly empty"):
            self._population(
                migration=(
                    MigrationVersionProducer(migration_occurrence_root=_ROOT_A),
                )
            )

    def test_contribution_partition_must_be_empty(self) -> None:
        from lawvm.core.timeline_occurrence import (
            CommittedContributionVersionProducer,
        )

        with pytest.raises(ValueError, match="must be exactly empty"):
            self._population(
                committed_contribution=(
                    CommittedContributionVersionProducer(
                        contribution_occurrence_root=_ROOT_A
                    ),
                )
            )

    def test_partition_member_types_are_exact(self) -> None:
        with pytest.raises(TypeError, match="base partition must contain only"):
            self._population(
                base=(
                    self._base_producer(_ROOT_A),
                    object(),
                )
            )

    def test_duplicate_producer_roots_are_refused(self) -> None:
        producer = self._base_producer(_ROOT_A)
        with pytest.raises(ValueError, match="duplicate producer root"):
            self._population(base=(producer, producer))

    def test_duplicate_operation_coordinates_are_refused(self) -> None:
        with pytest.raises(
            ValueError, match="duplicate operation occurrence coordinate"
        ):
            self._population(
                operation=(
                    self._operation_producer(_ROOT_A),
                    self._operation_producer(_ROOT_B),
                )
            )

    def test_duplicate_temporal_event_refs_are_refused(self) -> None:
        with pytest.raises(ValueError, match="duplicate temporal-event occurrence ref"):
            self._population(
                temporal_event=(
                    self._temporal_producer(_ROOT_A),
                    self._temporal_producer(_ROOT_B),
                )
            )

    def test_base_second_seed_refusal_preserves_workspace_state(self) -> None:
        from lawvm.core.timeline_occurrence import TimelineMapWorkspace

        producer = self._base_producer(_ROOT_A)
        first_address = LegalAddress(path=(("section", "1"),))
        workspace = TimelineMapWorkspace()
        workspace.declare_producer_population(self._population(base=(producer,)))
        workspace.seed_base_structural_version(
            address=first_address,
            version=self._version(),
            producer=producer,
        )
        before_refusal = workspace.read_timelines()
        with pytest.raises(ValueError, match="exactly one timeline version"):
            workspace.seed_base_structural_version(
                address=LegalAddress(path=(("section", "2"),)),
                version=self._version(),
                producer=producer,
            )
        assert workspace.read_timelines() == before_refusal
        bundle = workspace.finish()
        assert tuple(bundle.timelines) == (first_address,)
        assert bundle.produced_version_population.row_count == 1
        assert len(bundle.join_populations.reconciliation_receipts) == 1
        assert len(bundle.join_populations.production_joins) == 1
        assert bundle.join_populations.production_joins[0].output_count == 1

        mismatched_timelines = dict(bundle.timelines)
        mismatched_timelines[first_address] = ProvisionTimeline(
            address=LegalAddress(path=(("section", "999"),)),
            versions=bundle.timelines[first_address].versions,
        )
        with pytest.raises(
            ValueError,
            match="mapping key must equal ProvisionTimeline.address.*canonical",
        ):
            replace(bundle, timelines=mismatched_timelines)

    def test_workspace_finish_refuses_mapping_key_timeline_address_split(
        self,
    ) -> None:
        from lawvm.core.timeline_occurrence import TimelineMapWorkspace

        producer = self._base_producer(_ROOT_A)
        address = LegalAddress(path=(("section", "1"),))
        workspace = TimelineMapWorkspace()
        workspace.declare_producer_population(self._population(base=(producer,)))
        workspace.seed_base_structural_version(
            address=address,
            version=self._version(),
            producer=producer,
        )
        cast(Any, workspace)._state.timelines[address] = ProvisionTimeline(
            address=LegalAddress(path=(("section", "999"),)),
            versions=workspace.read_timelines()[address].versions,
        )

        with pytest.raises(
            ValueError,
            match="mapping key must equal ProvisionTimeline.address.*canonical",
        ):
            workspace.finish()

    def test_operation_producer_root_mismatch_is_refused_before_write(
        self,
    ) -> None:
        from lawvm.core.timeline_occurrence import TimelineMapWorkspace

        base_producer = self._base_producer(_ROOT_A)
        operation_producer = self._operation_producer(
            _ROOT_B,
            input_root=_ROOT_A,
        )
        base_address = LegalAddress(path=(("section", "1"),))
        workspace = TimelineMapWorkspace(legacy_input_account_root=_ROOT_A)
        workspace.declare_producer_population(
            self._population(
                base=(base_producer,),
                operation=(operation_producer,),
            )
        )
        workspace.seed_base_structural_version(
            address=base_address,
            version=self._version(),
            producer=base_producer,
        )
        before_refusal = workspace.read_timelines()
        with pytest.raises(
            ValueError, match="not in the declared producer population"
        ):
            workspace.land_operation_primary(
                address=LegalAddress(path=(("section", "2"),)),
                version=self._version(),
                occurrence_coordinate=0,
                candidate_occurrence_root=_ROOT_A,
                operation_occurrence_root=_ROOT_B,
                execution_terminal_receipt_root=_ROOT_B,
            )
        assert workspace.read_timelines() == before_refusal
        bundle = workspace.finish()
        assert tuple(bundle.timelines) == (base_address,)
        assert bundle.produced_version_population.row_count == 1
        assert len(bundle.join_populations.reconciliation_receipts) == 1
        by_root = {
            join.producer.producer_root: join
            for join in bundle.join_populations.production_joins
        }
        assert by_root[base_producer.producer_root].output_count == 1
        assert by_root[operation_producer.producer_root].output_count == 0

    def test_temporal_outputs_and_enrichment_charge_exact_producer_joins(
        self,
    ) -> None:
        from dataclasses import replace as dc_replace

        from lawvm.core.timeline_occurrence import (
            TimelineEnrichmentWriterSubject,
            TimelineMapWorkspace,
            TimelineSuccessorEnrichmentTransformation,
            _provision_version_root,
        )

        base_producer = self._base_producer(_ROOT_A)
        event_a = self._temporal_producer(_ROOT_A, coordinate=0)
        event_b = self._temporal_producer(_ROOT_B, coordinate=1)
        base_address = LegalAddress(path=(("section", "1"),))
        base_version = self._version()
        workspace = TimelineMapWorkspace()
        workspace.declare_producer_population(
            self._population(
                base=(base_producer,),
                temporal_event=(event_a, event_b),
            )
        )
        workspace.seed_base_structural_version(
            address=base_address,
            version=base_version,
            producer=base_producer,
        )
        workspace.land_temporal_event_output(
            address=LegalAddress(path=(("section", "2"),)),
            version=self._version(),
            event_occurrence_ref=event_a.event_occurrence_ref,
            event_occurrence_root=event_a.event_occurrence_root,
        )
        workspace.land_temporal_event_output(
            address=LegalAddress(path=(("section", "3"),)),
            version=self._version(),
            event_occurrence_ref=event_b.event_occurrence_ref,
            event_occurrence_root=event_b.event_occurrence_root,
        )
        workspace.enrich_landed_version(
            address=base_address,
            occurrence_handle=0,
            before_version=base_version,
            after_version=dc_replace(base_version, expires="2000-01-01"),
            temporal_event_producer=event_b,
            creator_producer_root=base_producer.producer_root,
        )

        bundle = workspace.finish()
        joins = bundle.join_populations.production_joins
        by_root = {join.producer.producer_root: join for join in joins}
        assert by_root[event_a.producer_root].output_count == 1
        assert by_root[event_a.producer_root].enrichment_count == 0
        assert by_root[event_b.producer_root].output_count == 1
        assert by_root[event_b.producer_root].enrichment_count == 1
        assert len(bundle.transformation_receipts) == 1
        transformation_receipt = bundle.transformation_receipts[0]
        transformation = transformation_receipt.transformation
        assert type(transformation) is TimelineSuccessorEnrichmentTransformation
        assert type(transformation.writer_subject) is TimelineEnrichmentWriterSubject
        assert transformation.writer_subject.temporal_event_producer == event_b
        assert transformation.creator_producer_root == base_producer.producer_root
        assert transformation.predecessor_version_commitment == (
            _provision_version_root(base_version)
        )
        assert transformation.successor_version_commitment == (
            _provision_version_root(dc_replace(base_version, expires="2000-01-01"))
        )
        assert transformation.changed_fields == ("expires",)
        assert tuple(
            (receipt.before_coordinate, receipt.after_coordinate)
            for receipt in transformation_receipt.coordinate_receipts
        ) == ((0, None), (None, 0))
        for producer_root, join in by_root.items():
            actual_rows = tuple(
                sorted(
                    (
                        (row.row_identity, row.row_root)
                        for row in bundle.produced_version_population.rows
                        if row.producer.producer_root == producer_root
                    ),
                    key=lambda pair: pair[0],
                )
            )
            assert tuple(
                zip(
                    join.produced_row_identities,
                    join.produced_row_roots,
                    strict=True,
                )
            ) == actual_rows

    def test_enrichment_refuses_applicability_change_after_projector_replacement(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        import lawvm.core.timeline_occurrence as occurrence_module

        from lawvm.core.ir import ScopePredicate
        from lawvm.core.timeline_occurrence import TimelineMapWorkspace

        base_producer = self._base_producer(_ROOT_A)
        temporal_producer = self._temporal_producer(_ROOT_B)
        address = LegalAddress(path=(("section", "1"),))
        base_version = self._version()
        after_version = replace(
            base_version,
            expires="2000-01-01",
            variant_kind="temporary",
            applicability=(
                ScopePredicate(
                    dimension="territory",
                    includes=frozenset({"FI"}),
                ),
            ),
        )
        workspace = TimelineMapWorkspace()
        workspace.declare_producer_population(
            self._population(
                base=(base_producer,),
                temporal_event=(temporal_producer,),
            )
        )
        workspace.seed_base_structural_version(
            address=address,
            version=base_version,
            producer=base_producer,
        )
        before_refusal = workspace.read_timelines()
        monkeypatch.setattr(
            occurrence_module,
            "_applicability_projection",
            lambda _predicates: (),
        )

        with pytest.raises(
            ValueError,
            match="outside expires/variant_kind",
        ):
            workspace.enrich_landed_version(
                address=address,
                occurrence_handle=0,
                before_version=base_version,
                after_version=after_version,
                temporal_event_producer=temporal_producer,
                creator_producer_root=base_producer.producer_root,
            )

        assert workspace.read_timelines() == before_refusal
        bundle = workspace.finish()
        assert bundle.join_populations.enrichment_joins == ()
        assert bundle.timelines[address].versions == (base_version,)

    def test_standalone_ref_root_mismatch_is_refused_before_map_mutation(
        self,
    ) -> None:
        from lawvm.core.branch_authority import branch_context_from_source
        from lawvm.core.ir import OperationSource
        from lawvm.core.temporal import TemporalEvent, TemporalScope
        from lawvm.core.timeline_occurrence import (
            STANDALONE_EVENT_PLANNING_POLICY_ID,
            StandaloneEventOperationlessWriterSubject,
            StandaloneEventPlanApplicationContradicted,
            StandaloneEventPlanPreflightContradictionKind,
            TimelineMapWorkspace,
            timeline_temporal_event_occurrence_root,
        )
        from lawvm.core.timeline_temporal_events import (
            plan_standalone_temporal_event,
        )

        base_producer = self._base_producer(_ROOT_A)
        address = LegalAddress(path=(("section", "1"),))
        source = OperationSource(statute_id="test/amendment", enacted="2000-01-01")
        event = TemporalEvent(
            event_id="mismatched-root",
            kind="expire",
            effective="2000-01-01",
            expires="2000-01-01",
            scope=TemporalScope(
                target_statute="test/statute",
                exact_addresses=(address,),
            ),
            source=source,
        )
        event_root = timeline_temporal_event_occurrence_root(event)
        input_population = self._standalone_inputs(events=(event, event))
        population_input_root = (
            input_population.temporal_event_population.input_account_root
        )
        temporal_producer = self._temporal_producer(
            event_root,
            input_root=population_input_root,
        )
        mismatched_ref_producer = self._temporal_producer(
            event_root,
            input_root=population_input_root,
            coordinate=1,
        )
        workspace = TimelineMapWorkspace(
            base_statute_id="test/statute",
            legacy_input_account_root=population_input_root,
        )
        workspace.declare_producer_population(
            self._population(
                base=(base_producer,),
                temporal_event=(temporal_producer,),
            )
        )
        workspace.seed_base_structural_version(
            address=address,
            version=self._version(),
            producer=base_producer,
        )
        subject = StandaloneEventOperationlessWriterSubject(
            event=event,
            event_producer=mismatched_ref_producer,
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
        before_refusal = workspace.read_timelines()
        application = workspace.apply_standalone_event_plan(outcome)

        assert type(application) is StandaloneEventPlanApplicationContradicted
        assert (
            application.contradiction.kind
            is StandaloneEventPlanPreflightContradictionKind.PRODUCER_POPULATION
        )
        assert workspace.read_timelines() == before_refusal
        bundle = workspace.finish()
        assert bundle.timelines[address].versions[0].expires == ""
        assert bundle.standalone_event_applications == ()
        assert bundle.transformation_receipts == ()
        assert bundle.produced_version_population.rows[0].final_version.expires == ""
        by_root = {
            join.producer.producer_root: join
            for join in bundle.join_populations.production_joins
        }
        assert by_root[temporal_producer.producer_root].output_count == 0
        assert by_root[temporal_producer.producer_root].enrichment_count == 0

    @pytest.mark.parametrize(
        ("event_kind", "expected_transformation"),
        (
            ("set_applicability", "origin"),
            ("expire", "enrichment"),
            ("suspend", "enrichment"),
            ("commence", "origin"),
            ("revive", "origin"),
        ),
    )
    def test_standalone_event_plan_preserves_each_incumbent_map_transition(
        self,
        event_kind: str,
        expected_transformation: str,
    ) -> None:
        from lawvm.core.branch_authority import branch_context_from_source
        from lawvm.core.ir import OperationSource, ScopePredicate
        from lawvm.core.temporal import TemporalEvent, TemporalScope
        from lawvm.core.timeline_occurrence import (
            STANDALONE_EVENT_PLANNING_POLICY_ID,
            StandaloneEventOperationlessWriterSubject,
            StandaloneEventPlanApplied,
            StandaloneEventWriteBatch,
            TimelineMapWorkspace,
            TimelineOriginInstallationTransformation,
            TimelineSuccessorEnrichmentTransformation,
            _enrichment_provision_version_projection,
            timeline_temporal_event_occurrence_root,
        )
        from lawvm.core.timeline_temporal_events import (
            plan_standalone_temporal_event,
        )
        from lawvm.substrate.canonical_json import canonical_json_bytes

        address = LegalAddress(path=(("section", "1"),))
        base_producer = self._base_producer(_ROOT_A)
        initial = self._version()
        if event_kind in {"commence", "revive"}:
            initial = replace(initial, expires="1995-01-01")
        source = OperationSource(
            statute_id="test/amendment",
            enacted="2000-01-01",
        )
        predicates = (
            (
                ScopePredicate(
                    dimension="territory",
                    includes=frozenset({"FI"}),
                ),
            )
            if event_kind == "set_applicability"
            else ()
        )
        event = TemporalEvent(
            event_id=f"event:{event_kind}",
            kind=cast(Any, event_kind),
            effective="2000-01-01",
            expires="2000-01-01",
            scope=TemporalScope(
                target_statute="test/statute",
                exact_addresses=(address,),
                predicates=predicates,
            ),
            source=source,
        )
        input_population = self._standalone_inputs(events=(event,))
        population_input_root = (
            input_population.temporal_event_population.input_account_root
        )
        temporal_producer = self._temporal_producer(
            timeline_temporal_event_occurrence_root(event),
            input_root=population_input_root,
        )
        workspace = TimelineMapWorkspace(
            base_statute_id="test/statute",
            legacy_input_account_root=population_input_root,
        )
        workspace.declare_producer_population(
            self._population(
                base=(base_producer,),
                temporal_event=(temporal_producer,),
            )
        )
        workspace.seed_base_structural_version(
            address=address,
            version=initial,
            producer=base_producer,
        )
        subject = StandaloneEventOperationlessWriterSubject(
            event=event,
            event_producer=temporal_producer,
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
        application = workspace.apply_standalone_event_plan(outcome)

        assert type(outcome) is StandaloneEventWriteBatch
        assert len(outcome.writes) == 1
        assert type(application) is StandaloneEventPlanApplied
        assert len(application.transformation_receipts) == 1
        receipt = application.transformation_receipts[0]
        assert receipt.transformation.writer_subject == subject
        assert len(receipt.coordinate_receipts) == (
            2 if expected_transformation == "enrichment" else 1
        )
        bundle = workspace.finish()
        assert bundle.standalone_event_applications == (application,)
        assert bundle.transformation_receipts == (receipt,)
        versions = bundle.timelines[address].versions
        if event_kind in {"expire", "suspend"}:
            expected_versions = (
                replace(
                    initial,
                    expires="2000-01-01",
                    variant_kind="temporary",
                ),
            )
        elif event_kind == "set_applicability":
            expected_versions = (
                initial,
                ProvisionVersion(
                    effective="2000-01-01",
                    enacted=initial.enacted,
                    expires=initial.expires,
                    variant_kind=initial.variant_kind,
                    content=initial.content,
                    source=source,
                    applicability=predicates,
                    content_hash=initial.content_hash,
                ),
            )
        else:
            expected_versions = (
                initial,
                ProvisionVersion(
                    effective="2000-01-01",
                    enacted=source.enacted,
                    content=initial.content,
                    source=source,
                    applicability=initial.applicability,
                    content_hash=initial.content_hash,
                ),
            )
        assert canonical_json_bytes(
            [
                _enrichment_provision_version_projection(version)
                for version in versions
            ]
        ) == canonical_json_bytes(
            [
                _enrichment_provision_version_projection(version)
                for version in expected_versions
            ]
        )
        if expected_transformation == "enrichment":
            assert type(receipt.transformation) is (
                TimelineSuccessorEnrichmentTransformation
            )
            assert len(versions) == 1
            assert versions[0].effective == initial.effective
            assert versions[0].expires == "2000-01-01"
            assert versions[0].variant_kind == "temporary"
            assert versions[0].content == initial.content
            assert versions[0].content is not initial.content
            predecessor_coordinate, successor_coordinate = (
                receipt.coordinate_receipts
            )
            transformation = receipt.transformation
            assert predecessor_coordinate.output_occurrence_id == (
                transformation.predecessor_output_occurrence_id
            )
            assert predecessor_coordinate.before_coordinate == 0
            assert predecessor_coordinate.after_coordinate is None
            assert successor_coordinate.output_occurrence_id == (
                transformation.successor_output_occurrence_id
            )
            assert successor_coordinate.before_coordinate is None
            assert successor_coordinate.after_coordinate == 0
            assert len(bundle.join_populations.enrichment_joins) == 1
        else:
            assert type(receipt.transformation) is (
                TimelineOriginInstallationTransformation
            )
            assert len(versions) == 2
            successor = versions[1]
            assert successor.effective == "2000-01-01"
            assert successor.content == initial.content
            assert successor.content is not initial.content
            assert successor.source == source
            coordinate = receipt.coordinate_receipts[0]
            assert coordinate.before_coordinate is None
            assert coordinate.after_coordinate == 1
            if event_kind == "set_applicability":
                assert successor.applicability == predicates
            else:
                assert successor.enacted == "2000-01-01"
            assert bundle.join_populations.enrichment_joins == ()

    def test_standalone_event_multiwrite_noncanonical_predecessor_is_atomic(
        self,
    ) -> None:
        from lawvm.core.branch_authority import branch_context_from_source
        from lawvm.core.ir import OperationSource
        from lawvm.core.temporal import TemporalEvent, TemporalScope
        from lawvm.core.timeline_occurrence import (
            STANDALONE_EVENT_PLANNING_POLICY_ID,
            StandaloneEventOperationlessWriterSubject,
            StandaloneEventPlanApplicationContradicted,
            StandaloneEventPlanPreflightContradictionKind,
            StandaloneEventReplaceVersion,
            StandaloneEventWriteBatch,
            TimelineMapWorkspace,
            timeline_temporal_event_occurrence_root,
        )
        from lawvm.core.timeline_temporal_events import (
            plan_standalone_temporal_event,
        )

        first_address = LegalAddress(path=(("section", "1"),))
        second_address = LegalAddress(path=(("section", "2"),))
        first_producer = self._base_producer(_ROOT_A)
        second_producer = self._base_producer(_ROOT_B, coordinate=1)
        source = OperationSource(
            statute_id="test/amendment",
            enacted="2000-01-01",
        )
        event = TemporalEvent(
            event_id="event:atomic-expiry",
            kind="expire",
            effective="2000-01-01",
            expires="2000-01-01",
            scope=TemporalScope(
                target_statute="test/statute",
                exact_addresses=(first_address, second_address),
            ),
            source=source,
        )
        input_population = self._standalone_inputs(events=(event,))
        population_input_root = (
            input_population.temporal_event_population.input_account_root
        )
        temporal_producer = self._temporal_producer(
            timeline_temporal_event_occurrence_root(event),
            input_root=population_input_root,
        )
        workspace = TimelineMapWorkspace(
            base_statute_id="test/statute",
            legacy_input_account_root=population_input_root,
        )
        workspace.declare_producer_population(
            self._population(
                base=(first_producer, second_producer),
                temporal_event=(temporal_producer,),
            )
        )
        workspace.seed_base_structural_version(
            address=first_address,
            version=self._version(),
            producer=first_producer,
        )
        workspace.seed_base_structural_version(
            address=second_address,
            version=self._version(),
            producer=second_producer,
        )
        subject = StandaloneEventOperationlessWriterSubject(
            event=event,
            event_producer=temporal_producer,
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
        assert type(outcome) is StandaloneEventWriteBatch
        assert len(outcome.writes) == 2
        first_write, second_write = outcome.writes
        assert type(first_write) is StandaloneEventReplaceVersion
        assert type(second_write) is StandaloneEventReplaceVersion
        contradicted_batch = replace(
            outcome,
            writes=(
                first_write,
                replace(
                    second_write,
                    expected_predecessor_version_commitment=_ROOT_B,
                ),
            ),
        )
        before_state = (
            workspace.read_timelines(),
            {
                address: tuple(slots)
                for address, slots in cast(Any, workspace)._state.slots.items()
            },
            tuple(cast(Any, workspace)._state.row_drafts),
            tuple(cast(Any, workspace)._state.production_joins),
            tuple(cast(Any, workspace)._state.enrichment_joins),
            tuple(cast(Any, workspace)._state.standalone_event_applications),
            tuple(cast(Any, workspace)._state.transformation_receipts),
        )
        issue_product: list[object] = []

        application = workspace.apply_standalone_event_plan(
            contradicted_batch
        )

        assert type(application) is StandaloneEventPlanApplicationContradicted
        assert (
            application.contradiction.kind
            is StandaloneEventPlanPreflightContradictionKind.PLANNER_OUTCOME
        )
        assert issue_product == []
        after_state = (
            workspace.read_timelines(),
            {
                address: tuple(slots)
                for address, slots in cast(Any, workspace)._state.slots.items()
            },
            tuple(cast(Any, workspace)._state.row_drafts),
            tuple(cast(Any, workspace)._state.production_joins),
            tuple(cast(Any, workspace)._state.enrichment_joins),
            tuple(cast(Any, workspace)._state.standalone_event_applications),
            tuple(cast(Any, workspace)._state.transformation_receipts),
        )
        assert after_state == before_state
        bundle = workspace.finish()
        assert bundle.join_populations.enrichment_joins == ()
        assert bundle.standalone_event_applications == ()
        assert bundle.transformation_receipts == ()
        assert all(
            version.expires == ""
            for timeline in bundle.timelines.values()
            for version in timeline.versions
        )

    def test_standalone_event_refuses_redirected_expiry_write(self) -> None:
        from lawvm.core.ir import OperationSource
        from lawvm.core.temporal import TemporalEvent, TemporalScope
        from lawvm.core.timeline_occurrence import (
            StandaloneEventPlanPreflightContradictionKind,
            StandaloneEventReplaceVersion,
            StandaloneEventWriteBatch,
            _provision_version_root,
        )

        first_address = LegalAddress(path=(("section", "1"),))
        second_address = LegalAddress(path=(("section", "2"),))
        first_version = self._version()
        second_version = replace(
            self._version(),
            effective="1991-01-01",
            enacted="1991-01-01",
        )
        source = OperationSource(
            statute_id="test/amendment",
            enacted="2000-01-01",
        )
        event = TemporalEvent(
            event_id="event:redirected-expiry",
            kind="expire",
            effective="2000-01-01",
            expires="2000-01-01",
            scope=TemporalScope(
                target_statute="test/statute",
                exact_addresses=(first_address,),
            ),
            source=source,
        )
        workspace, outcome = self._standalone_operationless_plan(
            event=event,
            seeded_versions=(
                (first_address, first_version),
                (second_address, second_version),
            ),
        )
        assert type(outcome) is StandaloneEventWriteBatch
        (canonical_write,) = outcome.writes
        assert type(canonical_write) is StandaloneEventReplaceVersion
        second_slot = workspace._state.slots[second_address][0]
        redirected_write = replace(
            canonical_write,
            address=second_address,
            expected_predecessor_output_id=second_slot.output_key.key_root,
            expected_predecessor_version_commitment=(
                _provision_version_root(second_version)
            ),
            output_role=second_slot.output_key.output_role,
            successor_version=replace(
                second_version,
                expires="2000-01-01",
                variant_kind="temporary",
            ),
        )
        redirected_outcome = replace(outcome, writes=(redirected_write,))

        self._assert_standalone_plan_refused_without_state_change(
            workspace=workspace,
            outcome=redirected_outcome,
            expected_kind=(
                StandaloneEventPlanPreflightContradictionKind.PLANNER_OUTCOME
            ),
        )

    def test_standalone_event_publishes_only_canonical_successor_provenance(
        self,
    ) -> None:
        from lawvm.core.ir import (
            LegalOperation,
            OperationSource,
            ProvisionWriteOrigin,
            StructuralAction,
        )
        from lawvm.core.temporal import TemporalEvent, TemporalScope
        from lawvm.core.timeline_occurrence import (
            StandaloneEventPlanApplied,
            StandaloneEventReplaceVersion,
            StandaloneEventWriteBatch,
            TimelineSuccessorEnrichmentTransformation,
        )

        address = LegalAddress(path=(("section", "1"),))
        source = OperationSource(
            statute_id="test/canonical-successor-amendment",
            enacted="1990-01-01",
        )
        operation = LegalOperation(
            op_id="operation:canonical-successor",
            sequence=0,
            action=StructuralAction.REPLACE,
            target=address,
            source=source,
        )
        canonical_compile_root = "sha256:" + ("11" * 32)
        canonical_operation_root = "sha256:" + ("22" * 32)
        substituted_compile_root = "sha256:" + ("33" * 32)
        substituted_operation_root = "sha256:" + ("44" * 32)
        canonical_origin = ProvisionWriteOrigin._from_compilation(
            operation,
            address,
            compile_context_root=canonical_compile_root,
            accepted_operation_root=canonical_operation_root,
        )
        substituted_origin = ProvisionWriteOrigin._from_compilation(
            operation,
            address,
            compile_context_root=substituted_compile_root,
            accepted_operation_root=substituted_operation_root,
        )
        assert canonical_origin == substituted_origin
        initial = replace(
            self._version(),
            source=source,
            replay_origin=canonical_origin,
        )
        event = TemporalEvent(
            event_id="event:canonical-successor-provenance",
            kind="expire",
            effective="2000-01-01",
            expires="2000-01-01",
            scope=TemporalScope(
                target_statute="test/statute",
                exact_addresses=(address,),
            ),
            source=source,
        )
        workspace, canonical_proposal = self._standalone_operationless_plan(
            event=event,
            seeded_versions=((address, initial),),
        )
        assert type(canonical_proposal) is StandaloneEventWriteBatch
        (canonical_write,) = canonical_proposal.writes
        assert type(canonical_write) is StandaloneEventReplaceVersion
        substituted_successor = replace(
            canonical_write.successor_version,
            replay_origin=substituted_origin,
        )
        substituted_proposal = replace(
            canonical_proposal,
            writes=(
                replace(
                    canonical_write,
                    successor_version=substituted_successor,
                ),
            ),
        )
        assert substituted_proposal == canonical_proposal

        application = workspace.apply_standalone_event_plan(
            substituted_proposal
        )

        assert type(application) is StandaloneEventPlanApplied
        assert application.planning_outcome is not substituted_proposal
        assert type(application.planning_outcome) is StandaloneEventWriteBatch
        (published_write,) = application.planning_outcome.writes
        published_origin = published_write.successor_version.replay_origin
        assert published_origin is not None
        assert published_origin.compile_context_root == canonical_compile_root
        assert published_origin.accepted_operation_root == (
            canonical_operation_root
        )
        (receipt,) = application.transformation_receipts
        transformation = receipt.transformation
        assert type(transformation) is TimelineSuccessorEnrichmentTransformation
        transformation_origin = transformation.successor_version.replay_origin
        assert transformation_origin is not None
        assert transformation_origin.compile_context_root == (
            canonical_compile_root
        )
        timeline = workspace.get_timeline(address)
        assert timeline is not None
        (published_version,) = timeline.versions
        workspace_origin = published_version.replay_origin
        assert workspace_origin is not None
        assert workspace_origin.compile_context_root == canonical_compile_root
        assert workspace_origin.accepted_operation_root == (
            canonical_operation_root
        )

    def test_standalone_event_refuses_duplicated_append_with_altered_date(
        self,
    ) -> None:
        from lawvm.core.ir import OperationSource, ScopePredicate
        from lawvm.core.temporal import TemporalEvent, TemporalScope
        from lawvm.core.timeline_occurrence import (
            StandaloneEventAddressWrites,
            StandaloneEventAppendVersion,
            StandaloneEventPlanPreflightContradictionKind,
            StandaloneEventWriteBatch,
        )

        address = LegalAddress(path=(("section", "1"),))
        source = OperationSource(
            statute_id="test/amendment",
            enacted="2000-01-01",
        )
        event = TemporalEvent(
            event_id="event:duplicated-append",
            kind="set_applicability",
            effective="2000-01-01",
            scope=TemporalScope(
                target_statute="test/statute",
                exact_addresses=(address,),
                predicates=(
                    ScopePredicate(
                        dimension="territory",
                        includes=frozenset({"FI"}),
                    ),
                ),
            ),
            source=source,
        )
        workspace, outcome = self._standalone_operationless_plan(
            event=event,
            seeded_versions=((address, self._version()),),
        )
        assert type(outcome) is StandaloneEventWriteBatch
        (canonical_write,) = outcome.writes
        (address_outcome,) = outcome.address_outcomes
        assert type(canonical_write) is StandaloneEventAppendVersion
        assert type(address_outcome) is StandaloneEventAddressWrites
        duplicated_outcome = replace(
            outcome,
            writes=(
                canonical_write,
                replace(
                    canonical_write,
                    successor_version=replace(
                        canonical_write.successor_version,
                        effective="2001-01-01",
                    ),
                ),
            ),
            address_outcomes=(replace(address_outcome, write_count=2),),
        )

        self._assert_standalone_plan_refused_without_state_change(
            workspace=workspace,
            outcome=duplicated_outcome,
            expected_kind=(
                StandaloneEventPlanPreflightContradictionKind.PLANNER_OUTCOME
            ),
        )

    def test_standalone_event_refuses_terminal_with_stripped_diagnostic(
        self,
    ) -> None:
        from lawvm.core.ir import OperationSource
        from lawvm.core.temporal import TemporalEvent, TemporalScope
        from lawvm.core.timeline_occurrence import (
            StandaloneEventPlanPreflightContradictionKind,
            StandaloneEventUnavailable,
        )

        live_address = LegalAddress(path=(("section", "1"),))
        absent_address = LegalAddress(path=(("section", "2"),))
        source = OperationSource(
            statute_id="test/amendment",
            enacted="2000-01-01",
        )
        event = TemporalEvent(
            event_id="event:stripped-diagnostic",
            kind="expire",
            effective="2000-01-01",
            expires="2000-01-01",
            scope=TemporalScope(
                target_statute="test/statute",
                exact_addresses=(absent_address,),
            ),
            source=source,
        )
        workspace, outcome = self._standalone_operationless_plan(
            event=event,
            seeded_versions=((live_address, self._version()),),
        )
        assert type(outcome) is StandaloneEventUnavailable
        assert tuple(issue.kind for issue in outcome.diagnostics) == (
            "temporal_event_not_matched",
        )
        stripped_outcome = replace(outcome, diagnostics=())

        self._assert_standalone_plan_refused_without_state_change(
            workspace=workspace,
            outcome=stripped_outcome,
            expected_kind=(
                StandaloneEventPlanPreflightContradictionKind.PLANNER_OUTCOME
            ),
        )

    def test_standalone_event_records_one_terminal_per_event_occurrence(
        self,
    ) -> None:
        from lawvm.core.ir import OperationSource
        from lawvm.core.temporal import TemporalEvent, TemporalScope
        from lawvm.core.timeline_occurrence import (
            StandaloneEventPlanApplicationContradicted,
            StandaloneEventPlanApplied,
            StandaloneEventPlanPreflightContradictionKind,
            StandaloneEventUnavailable,
        )

        live_address = LegalAddress(path=(("section", "1"),))
        absent_address = LegalAddress(path=(("section", "2"),))
        source = OperationSource(
            statute_id="test/amendment",
            enacted="2000-01-01",
        )
        event = TemporalEvent(
            event_id="event:one-terminal",
            kind="expire",
            effective="2000-01-01",
            expires="2000-01-01",
            scope=TemporalScope(
                target_statute="test/statute",
                exact_addresses=(absent_address,),
            ),
            source=source,
        )
        workspace, outcome = self._standalone_operationless_plan(
            event=event,
            seeded_versions=((live_address, self._version()),),
        )
        assert type(outcome) is StandaloneEventUnavailable

        first_application = workspace.apply_standalone_event_plan(outcome)
        second_application = workspace.apply_standalone_event_plan(outcome)

        assert type(first_application) is StandaloneEventPlanApplied
        assert type(second_application) is StandaloneEventPlanApplicationContradicted
        assert (
            second_application.contradiction.kind
            is StandaloneEventPlanPreflightContradictionKind.EVENT_ALREADY_APPLIED
        )
        bundle = workspace.finish()
        assert bundle.standalone_event_applications == (first_application,)
        assert bundle.transformation_receipts == ()

    def test_standalone_event_refuses_omitted_multi_address_write(self) -> None:
        from lawvm.core.ir import OperationSource
        from lawvm.core.temporal import TemporalEvent, TemporalScope
        from lawvm.core.timeline_occurrence import (
            StandaloneEventPlanPreflightContradictionKind,
            StandaloneEventWriteBatch,
        )

        first_address = LegalAddress(path=(("section", "1"),))
        second_address = LegalAddress(path=(("section", "2"),))
        source = OperationSource(
            statute_id="test/amendment",
            enacted="2000-01-01",
        )
        event = TemporalEvent(
            event_id="event:omitted-address",
            kind="expire",
            effective="2000-01-01",
            expires="2000-01-01",
            scope=TemporalScope(
                target_statute="test/statute",
                exact_addresses=(first_address, second_address),
            ),
            source=source,
        )
        workspace, outcome = self._standalone_operationless_plan(
            event=event,
            seeded_versions=(
                (first_address, self._version()),
                (second_address, self._version()),
            ),
        )
        assert type(outcome) is StandaloneEventWriteBatch
        assert len(outcome.writes) == 2
        omitted_outcome = replace(
            outcome,
            writes=(outcome.writes[0],),
            address_outcomes=(outcome.address_outcomes[0],),
        )

        self._assert_standalone_plan_refused_without_state_change(
            workspace=workspace,
            outcome=omitted_outcome,
            expected_kind=(
                StandaloneEventPlanPreflightContradictionKind.PLANNER_OUTCOME
            ),
        )

    def test_standalone_event_refuses_two_writes_for_one_predecessor(self) -> None:
        from lawvm.core.ir import OperationSource
        from lawvm.core.temporal import TemporalEvent, TemporalScope
        from lawvm.core.timeline_occurrence import (
            StandaloneEventAddressWrites,
            StandaloneEventPlanPreflightContradictionKind,
            StandaloneEventWriteBatch,
        )

        address = LegalAddress(path=(("section", "1"),))
        source = OperationSource(
            statute_id="test/amendment",
            enacted="2000-01-01",
        )
        event = TemporalEvent(
            event_id="event:duplicate-predecessor",
            kind="expire",
            effective="2000-01-01",
            expires="2000-01-01",
            scope=TemporalScope(
                target_statute="test/statute",
                exact_addresses=(address,),
            ),
            source=source,
        )
        workspace, outcome = self._standalone_operationless_plan(
            event=event,
            seeded_versions=((address, self._version()),),
        )
        assert type(outcome) is StandaloneEventWriteBatch
        (write,) = outcome.writes
        (address_outcome,) = outcome.address_outcomes
        assert type(address_outcome) is StandaloneEventAddressWrites
        duplicate_outcome = replace(
            outcome,
            writes=(write, write),
            address_outcomes=(replace(address_outcome, write_count=2),),
        )

        self._assert_standalone_plan_refused_without_state_change(
            workspace=workspace,
            outcome=duplicate_outcome,
            expected_kind=(
                StandaloneEventPlanPreflightContradictionKind.PLANNER_OUTCOME
            ),
        )

    @pytest.mark.parametrize(
        "failure_point",
        ("changed_fields", "row_account"),
    )
    def test_standalone_event_staging_failure_preserves_exact_workspace_state(
        self,
        failure_point: str,
    ) -> None:
        from lawvm.core.ir import OperationSource
        from lawvm.core.temporal import TemporalEvent, TemporalScope
        from lawvm.core.timeline_occurrence import (
            StandaloneEventWriteBatch,
        )

        address = LegalAddress(path=(("section", "1"),))
        source = OperationSource(
            statute_id="test/amendment",
            enacted="2000-01-01",
        )
        event = TemporalEvent(
            event_id=f"event:publication:{failure_point}",
            kind="expire",
            effective="2000-01-01",
            expires="2000-01-01",
            scope=TemporalScope(
                target_statute="test/statute",
                exact_addresses=(address,),
            ),
            source=source,
        )
        workspace, outcome = self._standalone_operationless_plan(
            event=event,
            seeded_versions=((address, self._version()),),
        )
        assert type(outcome) is StandaloneEventWriteBatch
        before = self._standalone_workspace_state(workspace)

        def fail_changed_fields(
            _before: ProvisionVersion,
            _after: ProvisionVersion,
        ) -> tuple[str, ...]:
            raise RuntimeError("changed-fields staging failure")

        def fail_row_account(**_values: object) -> str:
            raise RuntimeError("row-account staging failure")

        with pytest.raises(RuntimeError, match="staging failure"):
            if failure_point == "changed_fields":
                workspace.apply_standalone_event_plan(
                    outcome,
                    _derive_changed_fields=fail_changed_fields,
                )
            else:
                workspace.apply_standalone_event_plan(
                    outcome,
                    _row_root=fail_row_account,
                )

        assert self._standalone_workspace_state(workspace) == before
        timeline = workspace.get_timeline(address)
        assert timeline is not None
        assert timeline.versions[0].expires == ""

    def test_standalone_event_ordinary_expiry_receipt_records_replacement_coordinates(
        self,
    ) -> None:
        from lawvm.core.ir import OperationSource
        from lawvm.core.temporal import TemporalEvent, TemporalScope
        from lawvm.core.timeline_occurrence import (
            StandaloneEventPlanApplied,
            StandaloneEventWriteBatch,
            TimelineSuccessorEnrichmentTransformation,
        )

        address = LegalAddress(path=(("section", "1"),))
        source = OperationSource(
            statute_id="test/amendment",
            enacted="2000-01-01",
        )
        event = TemporalEvent(
            event_id="event:ordinary-expiry-receipt",
            kind="expire",
            effective="2000-01-01",
            expires="2000-01-01",
            scope=TemporalScope(
                target_statute="test/statute",
                exact_addresses=(address,),
            ),
            source=source,
        )
        workspace, outcome = self._standalone_operationless_plan(
            event=event,
            seeded_versions=((address, self._version()),),
        )
        assert type(outcome) is StandaloneEventWriteBatch

        application = workspace.apply_standalone_event_plan(outcome)

        assert type(application) is StandaloneEventPlanApplied
        (receipt,) = application.transformation_receipts
        transformation = receipt.transformation
        assert type(transformation) is TimelineSuccessorEnrichmentTransformation
        assert (
            transformation.predecessor_output_occurrence_id
            != transformation.successor_output_occurrence_id
        )
        predecessor_receipt, successor_receipt = receipt.coordinate_receipts
        assert predecessor_receipt.output_occurrence_id == (
            transformation.predecessor_output_occurrence_id
        )
        assert predecessor_receipt.version_commitment == (
            transformation.predecessor_version_commitment
        )
        assert predecessor_receipt.before_coordinate == 0
        assert predecessor_receipt.after_coordinate is None
        assert successor_receipt.output_occurrence_id == (
            transformation.successor_output_occurrence_id
        )
        assert successor_receipt.version_commitment == (
            transformation.successor_version_commitment
        )
        assert successor_receipt.before_coordinate is None
        assert successor_receipt.after_coordinate == 0
        with pytest.raises(
            ValueError,
            match="requires predecessor and successor coordinate receipts",
        ):
            replace(receipt, coordinate_receipts=(successor_receipt,))

    def test_standalone_event_selector_failure_has_no_workspace_or_issue_effect(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        import lawvm.core.timeline_temporal_events as event_module
        from lawvm.core.branch_authority import branch_context_from_source
        from lawvm.core.ir import OperationSource
        from lawvm.core.temporal import TemporalEvent, TemporalScope
        from lawvm.core.timeline_occurrence import (
            STANDALONE_EVENT_PLANNING_POLICY_ID,
            StandaloneEventOperationlessWriterSubject,
            TimelineMapWorkspace,
            timeline_temporal_event_occurrence_root,
        )

        address = LegalAddress(path=(("section", "1"),))
        source = OperationSource(
            statute_id="test/amendment",
            enacted="2000-01-01",
        )
        event = TemporalEvent(
            event_id="event:selector-failure",
            kind="expire",
            expires="2000-01-01",
            scope=TemporalScope(
                target_statute="test/statute",
                exact_addresses=(address,),
            ),
            source=source,
        )
        base_producer = self._base_producer(_ROOT_A)
        input_population = self._standalone_inputs(events=(event,))
        population_input_root = (
            input_population.temporal_event_population.input_account_root
        )
        event_producer = self._temporal_producer(
            timeline_temporal_event_occurrence_root(event),
            input_root=population_input_root,
        )
        workspace = TimelineMapWorkspace(
            base_statute_id="test/statute",
            legacy_input_account_root=population_input_root,
        )
        workspace.declare_producer_population(
            self._population(
                base=(base_producer,),
                temporal_event=(event_producer,),
            )
        )
        workspace.seed_base_structural_version(
            address=address,
            version=self._version(),
            producer=base_producer,
        )
        workspace.bind_standalone_event_input_population(
            input_population,
            planner=event_module.plan_standalone_temporal_event,
        )
        request = workspace.build_standalone_event_planning_request(
            StandaloneEventOperationlessWriterSubject(
                event=event,
                event_producer=event_producer,
                target_statute="test/statute",
                authority_source=source,
                branch_context=branch_context_from_source(source),
                planning_policy_id=STANDALONE_EVENT_PLANNING_POLICY_ID,
            )
        )
        before = (
            workspace.read_timelines(),
            tuple(cast(Any, workspace)._state.row_drafts),
            tuple(cast(Any, workspace)._state.production_joins),
            tuple(cast(Any, workspace)._state.enrichment_joins),
            tuple(cast(Any, workspace)._state.standalone_event_applications),
            tuple(cast(Any, workspace)._state.transformation_receipts),
        )
        issue_product: list[object] = []

        def fail_selector(*_args: object, **_kwargs: object) -> Never:
            raise RuntimeError("selector failure witness")

        monkeypatch.setattr(
            event_module,
            "_latest_eligible_standalone_version",
            fail_selector,
        )
        with pytest.raises(RuntimeError, match="selector failure witness"):
            event_module.plan_standalone_temporal_event(request)

        after = (
            workspace.read_timelines(),
            tuple(cast(Any, workspace)._state.row_drafts),
            tuple(cast(Any, workspace)._state.production_joins),
            tuple(cast(Any, workspace)._state.enrichment_joins),
            tuple(cast(Any, workspace)._state.standalone_event_applications),
            tuple(cast(Any, workspace)._state.transformation_receipts),
        )
        assert after == before
        assert issue_product == []

    def test_standalone_event_refuses_nonselected_same_group_operation_subject(
        self,
    ) -> None:
        from lawvm.core.branch_authority import branch_context_from_source
        from lawvm.core.ir import LegalOperation, OperationSource, StructuralAction
        from lawvm.core.temporal import (
            TemporalEvent,
            TemporalEventBindingMode,
            TemporalScope,
        )
        from lawvm.core.timeline_occurrence import (
            STANDALONE_EVENT_PLANNING_POLICY_ID,
            StandaloneEventPlanPreflightContradictionKind,
            StandaloneEventSelectedOperationWriterSubject,
            StandaloneEventWriteBatch,
            TimelineMapWorkspace,
            timeline_temporal_event_occurrence_root,
        )
        from lawvm.core.timeline_temporal_events import (
            plan_standalone_temporal_event,
        )

        address = LegalAddress(path=(("section", "1"),))
        source = OperationSource(
            statute_id="test/amendment",
            enacted="2000-01-01",
        )
        operation_a = LegalOperation(
            op_id="operation:a",
            action=StructuralAction.REPLACE,
            target=address,
            sequence=0,
            source=source,
            group_id="group:standalone",
        )
        operation_b = replace(
            operation_a,
            op_id="operation:b",
            sequence=1,
        )
        event = TemporalEvent(
            event_id="event:producer-for-other-operation",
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
        input_population = self._standalone_inputs(
            events=(event,),
            operations=(operation_a, operation_b),
        )
        operation_b_producer = self._standalone_operation_producer(
            input_population,
            coordinate=1,
        )
        population_input_root = (
            input_population.temporal_event_population.input_account_root
        )
        event_producer = self._temporal_producer(
            timeline_temporal_event_occurrence_root(event),
            input_root=population_input_root,
        )
        base_producer = self._base_producer(_ROOT_A)
        workspace = TimelineMapWorkspace(
            base_statute_id="test/statute",
            legacy_input_account_root=population_input_root,
        )
        workspace.declare_producer_population(
            self._population(
                base=(base_producer,),
                operation=(operation_b_producer,),
                temporal_event=(event_producer,),
            )
        )
        workspace.seed_base_structural_version(
            address=address,
            version=self._version(),
            producer=base_producer,
        )
        subject = StandaloneEventSelectedOperationWriterSubject(
            event=event,
            event_producer=event_producer,
            target_statute="test/statute",
            authority_source=source,
            branch_context=branch_context_from_source(source),
            planning_policy_id=STANDALONE_EVENT_PLANNING_POLICY_ID,
            selected_operation=operation_b,
            selected_operation_producer=operation_b_producer,
        )
        workspace.bind_standalone_event_input_population(
            input_population,
            planner=plan_standalone_temporal_event,
        )
        request = workspace.build_standalone_event_planning_request(subject)
        outcome = plan_standalone_temporal_event(request)
        assert type(outcome) is StandaloneEventWriteBatch

        self._assert_standalone_plan_refused_without_state_change(
            workspace=workspace,
            outcome=outcome,
            expected_kind=(
                StandaloneEventPlanPreflightContradictionKind.AUTHORITY_SELECTION
            ),
        )

    def test_standalone_event_refuses_false_operationless_authority_subject(
        self,
    ) -> None:
        from lawvm.core.branch_authority import DEFAULT_ENACTED_CONTEXT
        from lawvm.core.ir import LegalOperation, OperationSource, StructuralAction
        from lawvm.core.temporal import (
            TemporalEvent,
            TemporalEventBindingMode,
            TemporalScope,
        )
        from lawvm.core.timeline_occurrence import (
            STANDALONE_EVENT_PLANNING_POLICY_ID,
            StandaloneEventContradicted,
            StandaloneEventOperationlessWriterSubject,
            StandaloneEventPlanPreflightContradictionKind,
            TimelineMapWorkspace,
            timeline_temporal_event_occurrence_root,
        )
        from lawvm.core.timeline_temporal_events import (
            plan_standalone_temporal_event,
        )

        address = LegalAddress(path=(("section", "1"),))
        source = OperationSource(
            statute_id="test/amendment",
            enacted="2000-01-01",
        )
        operation = LegalOperation(
            op_id="operation:selected",
            action=StructuralAction.REPLACE,
            target=address,
            sequence=0,
            source=source,
            group_id="group:standalone",
        )
        event = TemporalEvent(
            event_id="event:false-operationless",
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
        input_population = self._standalone_inputs(
            events=(event,),
            operations=(operation,),
        )
        population_input_root = (
            input_population.temporal_event_population.input_account_root
        )
        operation_producer = self._standalone_operation_producer(
            input_population
        )
        event_producer = self._temporal_producer(
            timeline_temporal_event_occurrence_root(event),
            input_root=population_input_root,
        )
        base_producer = self._base_producer(_ROOT_A)
        workspace = TimelineMapWorkspace(
            base_statute_id="test/statute",
            legacy_input_account_root=population_input_root,
        )
        workspace.declare_producer_population(
            self._population(
                base=(base_producer,),
                operation=(operation_producer,),
                temporal_event=(event_producer,),
            )
        )
        workspace.seed_base_structural_version(
            address=address,
            version=self._version(),
            producer=base_producer,
        )
        subject = StandaloneEventOperationlessWriterSubject(
            event=event,
            event_producer=event_producer,
            target_statute="test/statute",
            authority_source=None,
            branch_context=DEFAULT_ENACTED_CONTEXT,
            planning_policy_id=STANDALONE_EVENT_PLANNING_POLICY_ID,
        )
        workspace.bind_standalone_event_input_population(
            input_population,
            planner=plan_standalone_temporal_event,
        )
        request = workspace.build_standalone_event_planning_request(subject)
        outcome = plan_standalone_temporal_event(request)
        assert type(outcome) is StandaloneEventContradicted

        self._assert_standalone_plan_refused_without_state_change(
            workspace=workspace,
            outcome=outcome,
            expected_kind=(
                StandaloneEventPlanPreflightContradictionKind.AUTHORITY_SELECTION
            ),
        )

    def test_standalone_event_binding_refuses_event_id_sibling_population(
        self,
    ) -> None:
        from lawvm.core.ir import OperationSource
        from lawvm.core.temporal import TemporalEvent, TemporalScope
        from lawvm.core.timeline_occurrence import (
            TimelineMapWorkspace,
            timeline_temporal_event_occurrence_root,
        )
        from lawvm.core.timeline_temporal_events import (
            plan_standalone_temporal_event,
        )

        address = LegalAddress(path=(("section", "1"),))
        source = OperationSource(
            statute_id="test/amendment",
            enacted="2000-01-01",
        )
        event_a = TemporalEvent(
            event_id="event:bound-population-a",
            kind="expire",
            effective="2000-01-01",
            expires="2000-01-01",
            scope=TemporalScope(
                target_statute="test/statute",
                exact_addresses=(address,),
            ),
            source=source,
        )
        event_b = replace(event_a, event_id="event:bound-population-b")
        assert timeline_temporal_event_occurrence_root(event_a) == (
            timeline_temporal_event_occurrence_root(event_b)
        )
        input_population_a = self._standalone_inputs(events=(event_a,))
        input_population_b = self._standalone_inputs(events=(event_b,))
        event_population_a = input_population_a.temporal_event_population
        event_population_b = input_population_b.temporal_event_population
        assert event_population_a.population_root != (
            event_population_b.population_root
        )
        assert event_population_a.input_account_root != (
            event_population_b.input_account_root
        )
        event_producer = self._temporal_producer(
            timeline_temporal_event_occurrence_root(event_a),
            input_root=event_population_a.input_account_root,
        )
        workspace = TimelineMapWorkspace(
            base_statute_id="test/statute",
            legacy_input_account_root=event_population_a.input_account_root,
        )
        workspace.declare_producer_population(
            self._population(temporal_event=(event_producer,))
        )

        with pytest.raises(
            ValueError,
            match="does not match the workspace input account",
        ):
            workspace.bind_standalone_event_input_population(
                input_population_b,
                planner=plan_standalone_temporal_event,
            )

        workspace.bind_standalone_event_input_population(
            input_population_a,
            planner=plan_standalone_temporal_event,
        )

    def test_standalone_event_refuses_event_with_other_row_coordinate(self) -> None:
        from lawvm.core.ir import OperationSource
        from lawvm.core.temporal import TemporalEvent, TemporalScope
        from lawvm.core.timeline_occurrence import (
            StandaloneEventPlanPreflightContradictionKind,
            StandaloneEventWriteBatch,
            timeline_temporal_event_occurrence_root,
        )

        address = LegalAddress(path=(("section", "1"),))
        source = OperationSource(
            statute_id="test/amendment",
            enacted="2000-01-01",
        )
        event_a = TemporalEvent(
            event_id="event:coordinate-a",
            kind="expire",
            effective="2000-01-01",
            expires="2000-01-01",
            scope=TemporalScope(
                target_statute="test/statute",
                exact_addresses=(address,),
            ),
            source=source,
        )
        event_b = replace(event_a, event_id="event:coordinate-b")
        assert timeline_temporal_event_occurrence_root(event_a) == (
            timeline_temporal_event_occurrence_root(event_b)
        )
        workspace, outcome = self._standalone_operationless_plan(
            event=event_a,
            seeded_versions=((address, self._version()),),
            input_events=(event_a, event_b),
            event_coordinate=1,
        )
        assert type(outcome) is StandaloneEventWriteBatch

        self._assert_standalone_plan_refused_without_state_change(
            workspace=workspace,
            outcome=outcome,
            expected_kind=(
                StandaloneEventPlanPreflightContradictionKind.EVENT_OCCURRENCE
            ),
        )

    def test_standalone_event_blank_target_binds_workspace_base_statute(
        self,
    ) -> None:
        from lawvm.core.ir import OperationSource
        from lawvm.core.temporal import TemporalEvent, TemporalScope
        from lawvm.core.timeline_occurrence import (
            StandaloneEventPlanPreflightContradictionKind,
            StandaloneEventWriteBatch,
        )

        address = LegalAddress(path=(("section", "1"),))
        source = OperationSource(
            statute_id="test/amendment",
            enacted="2000-01-01",
        )
        event = TemporalEvent(
            event_id="event:blank-target-context",
            kind="expire",
            effective="2000-01-01",
            expires="2000-01-01",
            scope=TemporalScope(
                target_statute="",
                exact_addresses=(address,),
            ),
            source=source,
        )
        workspace, outcome = self._standalone_operationless_plan(
            event=event,
            seeded_versions=((address, self._version()),),
            subject_target="different/statute",
        )
        assert type(outcome) is StandaloneEventWriteBatch

        self._assert_standalone_plan_refused_without_state_change(
            workspace=workspace,
            outcome=outcome,
            expected_kind=(
                StandaloneEventPlanPreflightContradictionKind.TARGET_STATUTE
            ),
        )

    def test_standalone_event_selected_operation_provenance_is_exact(
        self,
    ) -> None:
        from lawvm.core.branch_authority import branch_context_from_source
        from lawvm.core.ir import LegalOperation, OperationSource, StructuralAction
        from lawvm.core.provenance import SourceAnchor
        from lawvm.core.temporal import (
            TemporalEvent,
            TemporalEventBindingMode,
            TemporalScope,
        )
        from lawvm.core.timeline_occurrence import (
            STANDALONE_EVENT_PLANNING_POLICY_ID,
            StandaloneEventContradicted,
            StandaloneEventPlanApplied,
            StandaloneEventPlanningContradictionKind,
            StandaloneEventSelectedOperationWriterSubject,
            StandaloneEventWriteBatch,
            TimelineMapWorkspace,
            timeline_temporal_event_occurrence_root,
        )
        from lawvm.core.timeline_temporal_events import (
            plan_standalone_temporal_event,
        )

        address = LegalAddress(path=(("section", "1"),))
        source = OperationSource(
            statute_id="test/amendment",
            enacted="2000-01-01",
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
            source=source,
            group_id="group:standalone",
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
        base_producer = self._base_producer(_ROOT_A)
        input_population = self._standalone_inputs(
            events=(event,),
            operations=(operation,),
        )
        operation_producer = self._standalone_operation_producer(
            input_population
        )
        population_input_root = (
            input_population.temporal_event_population.input_account_root
        )
        event_producer = self._temporal_producer(
            timeline_temporal_event_occurrence_root(event),
            input_root=population_input_root,
        )
        workspace = TimelineMapWorkspace(
            base_statute_id="test/statute",
            legacy_input_account_root=population_input_root,
        )
        workspace.declare_producer_population(
            self._population(
                base=(base_producer,),
                operation=(operation_producer,),
                temporal_event=(event_producer,),
            )
        )
        workspace.seed_base_structural_version(
            address=address,
            version=self._version(),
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
        assert application.planning_outcome.request.subject == subject

        mismatched_subject = replace(
            subject,
            selected_operation=replace(operation, group_id="group:other"),
        )
        mismatched_request = replace(request, subject=mismatched_subject)
        contradicted = plan_standalone_temporal_event(mismatched_request)
        assert type(contradicted) is StandaloneEventContradicted
        assert (
            contradicted.contradiction.kind
            is StandaloneEventPlanningContradictionKind.SELECTED_OPERATION
        )
        from lawvm.core.timeline_output_verification import (
            TimelineOutputVerificationAgreement,
            verify_timeline_frozen_output,
        )

        frozen_product = workspace.finish().frozen_product
        verification = verify_timeline_frozen_output(frozen_product)
        assert type(verification) is TimelineOutputVerificationAgreement
        account = json.loads(frozen_product.output_account.canonical_preimage)
        (planning_input,) = account["standalone_planning_inputs"][
            "planning_inputs"
        ]
        selected = planning_input["authority_binding"][
            "selected_operation"
        ]
        assert selected["input_occurrence"]["occurrence_coordinate"] == 0
        assert selected["op_id"] == operation.op_id
        assert selected["source"]["statute_id"] == source.statute_id
        assert selected["selector_or_group"] == {
            "variant": "group",
            "group_id": operation.group_id,
        }
        assert selected["branch_context"] == {
            "authority_layer": source.authority_layer,
            "legal_status": source.legal_status,
            "branch_id": source.branch_id,
            "scenario_id": source.scenario_id,
        }
        identity = selected["operation_identity"]
        assert frozenset(identity) == frozenset(
            {
                "identity_schema",
                "occurrence_preimage",
                "occurrence_id",
                "residual_codes",
            }
        )
        assert identity["occurrence_id"] is None
        assert identity["residual_codes"] == [
            "occurrence_effect_moment_missing"
        ]
        occurrence_preimage = identity["occurrence_preimage"]
        assert occurrence_preimage["variant"] == "unresolved"
        assert occurrence_preimage["effect_body"] is None
        assert occurrence_preimage["predecessor"] is None
        assert occurrence_preimage["derivation"] is None

    def test_legacy_standalone_event_route_is_explicitly_unavailable(
        self,
    ) -> None:
        from lawvm.core.temporal import TemporalEvent, TemporalScope
        from lawvm.core.timeline_occurrence import (
            StandaloneEventOccurrenceUnavailable,
            TimelineMapWorkspace,
        )

        workspace = TimelineMapWorkspace()
        workspace.declare_producer_population(self._population())
        before = workspace.read_timelines()
        result = workspace.apply_legacy_temporal_event_without_produced_rows(
            TemporalEvent(
                event_id="event:no-occurrence",
                kind="expire",
                effective="2000-01-01",
                scope=TemporalScope(target_statute="test/statute"),
            )
        )

        assert type(result) is StandaloneEventOccurrenceUnavailable
        assert tuple(issue.kind for issue in result.diagnostics) == (
            "temporal_event_not_matched",
        )
        assert workspace.read_timelines() == before
        bundle = workspace.finish()
        assert bundle.standalone_event_applications == ()
        assert bundle.transformation_receipts == ()

    def test_standalone_event_planning_outcome_grammar_is_closed(self) -> None:
        from lawvm.core.branch_authority import branch_context_from_source
        from lawvm.core.ir import IRNode, IRNodeKind, OperationSource
        from lawvm.core.ir_helpers import irnode_content_hash
        from lawvm.core.temporal import TemporalEvent, TemporalScope
        from lawvm.core.timeline_occurrence import (
            STANDALONE_EVENT_PLANNING_POLICY_ID,
            StandaloneEventContradicted,
            StandaloneEventCurrentOutput,
            StandaloneEventNoWrite,
            StandaloneEventOperationlessWriterSubject,
            StandaloneEventPlanningRequest,
            StandaloneEventTimelineSnapshot,
            StandaloneEventUnavailable,
            StandaloneEventWithheld,
            StandaloneEventWriteBatch,
            TimelineProducedVersionOutputRole,
            _provision_version_root,
            timeline_temporal_event_occurrence_root,
        )
        from lawvm.core.timeline_temporal_events import (
            plan_standalone_temporal_event,
        )

        address = LegalAddress(path=(("section", "1"),))
        other_address = LegalAddress(path=(("section", "2"),))
        source = OperationSource(
            statute_id="test/amendment",
            enacted="2000-01-01",
        )
        first = replace(self._version(), source=source)
        alternate_content = IRNode(
            kind=IRNodeKind.SECTION,
            label="1",
            text="alternate",
        )
        second = replace(
            first,
            content=alternate_content,
            content_hash=irnode_content_hash(alternate_content),
        )

        def request_for(
            event: TemporalEvent,
            *,
            versions: tuple[ProvisionVersion, ...] = (first,),
            subject_target: str = "test/statute",
        ) -> StandaloneEventPlanningRequest:
            producer = self._temporal_producer(
                timeline_temporal_event_occurrence_root(event)
            )
            output_ids = (_ROOT_A, _ROOT_B)
            return StandaloneEventPlanningRequest(
                subject=StandaloneEventOperationlessWriterSubject(
                    event=event,
                    event_producer=producer,
                    target_statute=subject_target,
                    authority_source=source,
                    branch_context=branch_context_from_source(source),
                    planning_policy_id=STANDALONE_EVENT_PLANNING_POLICY_ID,
                ),
                input_population=self._standalone_inputs(events=(event,)),
                timeline_snapshots=(
                    StandaloneEventTimelineSnapshot(
                        address=address,
                        outputs=tuple(
                            StandaloneEventCurrentOutput(
                                output_occurrence_id=output_ids[coordinate],
                                version_commitment=_provision_version_root(version),
                                output_role=(
                                    TimelineProducedVersionOutputRole.BASE_STRUCTURAL_SEED
                                ),
                                version=version,
                            )
                            for coordinate, version in enumerate(versions)
                        ),
                    ),
                ),
            )

        write_event = TemporalEvent(
            event_id="event:write",
            kind="expire",
            effective="2000-01-01",
            expires="2000-01-01",
            scope=TemporalScope(
                target_statute="test/statute",
                exact_addresses=(address,),
            ),
            source=source,
        )
        no_write_event = replace(
            write_event,
            event_id="event:no-write",
            kind="commence",
        )
        unavailable_event = replace(
            write_event,
            event_id="event:unavailable",
            scope=TemporalScope(
                target_statute="test/statute",
                exact_addresses=(other_address,),
            ),
        )
        conflict_event = replace(
            write_event,
            event_id="event:withheld",
        )
        contradicted_event = replace(
            write_event,
            event_id="event:contradicted",
        )

        outcomes = (
            plan_standalone_temporal_event(request_for(write_event)),
            plan_standalone_temporal_event(request_for(no_write_event)),
            plan_standalone_temporal_event(request_for(unavailable_event)),
            plan_standalone_temporal_event(
                request_for(conflict_event, versions=(first, second))
            ),
            plan_standalone_temporal_event(
                request_for(
                    contradicted_event,
                    subject_target="test/other-statute",
                )
            ),
        )

        assert tuple(type(outcome) for outcome in outcomes) == (
            StandaloneEventWriteBatch,
            StandaloneEventNoWrite,
            StandaloneEventUnavailable,
            StandaloneEventWithheld,
            StandaloneEventContradicted,
        )

    def test_standalone_event_plan_carriers_are_frozen_slotted_and_kw_only(
        self,
    ) -> None:
        import inspect

        from lawvm.core.timeline_occurrence import (
            StandaloneEventAddressNoWrite,
            StandaloneEventAddressUnavailable,
            StandaloneEventAddressWithheld,
            StandaloneEventAddressWrites,
            StandaloneEventAppendVersion,
            StandaloneEventContradicted,
            StandaloneEventCurrentOutput,
            StandaloneEventNoWrite,
            StandaloneEventOccurrenceUnavailable,
            StandaloneEventOperationlessWriterSubject,
            StandaloneEventPlanApplicationContradicted,
            StandaloneEventPlanApplied,
            StandaloneEventPlanPreflightContradiction,
            StandaloneEventPlanningContradiction,
            StandaloneEventPlanningInputPopulation,
            StandaloneEventPlanningRequest,
            StandaloneEventReplaceVersion,
            StandaloneEventSelectedOperationWriterSubject,
            StandaloneEventTimelineSnapshot,
            StandaloneEventUnavailable,
            StandaloneEventWithheld,
            StandaloneEventWriteBatch,
            TimelineChronologicalResealingTransformation,
            TimelineChronologicalResealWriterSubject,
            TimelineEnrichmentWriterSubject,
            TimelineMapCoordinateReceipt,
            TimelineOriginInstallationTransformation,
            TimelineSuccessorEnrichmentTransformation,
            TimelineSuccessorReplacementTransformation,
            TimelineTransformationWriterReceipt,
        )

        carriers = (
            StandaloneEventOperationlessWriterSubject,
            StandaloneEventSelectedOperationWriterSubject,
            StandaloneEventCurrentOutput,
            StandaloneEventTimelineSnapshot,
            StandaloneEventPlanningInputPopulation,
            StandaloneEventPlanningRequest,
            StandaloneEventAddressWrites,
            StandaloneEventAddressNoWrite,
            StandaloneEventAddressWithheld,
            StandaloneEventAddressUnavailable,
            StandaloneEventAppendVersion,
            StandaloneEventReplaceVersion,
            StandaloneEventPlanningContradiction,
            StandaloneEventWriteBatch,
            StandaloneEventNoWrite,
            StandaloneEventWithheld,
            StandaloneEventUnavailable,
            StandaloneEventContradicted,
            StandaloneEventOccurrenceUnavailable,
            TimelineChronologicalResealWriterSubject,
            TimelineEnrichmentWriterSubject,
            TimelineOriginInstallationTransformation,
            TimelineSuccessorReplacementTransformation,
            TimelineSuccessorEnrichmentTransformation,
            TimelineChronologicalResealingTransformation,
            TimelineMapCoordinateReceipt,
            TimelineTransformationWriterReceipt,
            StandaloneEventPlanApplied,
            StandaloneEventPlanPreflightContradiction,
            StandaloneEventPlanApplicationContradicted,
        )
        for carrier in carriers:
            assert carrier.__dataclass_params__.frozen is True
            assert "__dict__" not in carrier.__slots__
            assert not hasattr(carrier, "__match_args__")
            assert all(
                parameter.kind is inspect.Parameter.KEYWORD_ONLY
                for parameter in inspect.signature(carrier).parameters.values()
            )

    def test_successor_replacement_transformation_binds_exact_preimage(
        self,
    ) -> None:
        from lawvm.core.branch_authority import branch_context_from_source
        from lawvm.core.ir import OperationSource
        from lawvm.core.temporal import TemporalEvent, TemporalScope
        from lawvm.core.timeline_occurrence import (
            STANDALONE_EVENT_PLANNING_POLICY_ID,
            StandaloneEventOperationlessWriterSubject,
            TimelineSuccessorReplacementTransformation,
            _provision_version_root,
            timeline_temporal_event_occurrence_root,
        )

        address = LegalAddress(path=(("section", "1"),))
        source = OperationSource(
            statute_id="test/amendment",
            enacted="2000-01-01",
        )
        event = TemporalEvent(
            event_id="event:replacement-carrier",
            kind="commence",
            effective="2000-01-01",
            scope=TemporalScope(
                target_statute="test/statute",
                exact_addresses=(address,),
            ),
            source=source,
        )
        event_producer = self._temporal_producer(
            timeline_temporal_event_occurrence_root(event)
        )
        subject = StandaloneEventOperationlessWriterSubject(
            event=event,
            event_producer=event_producer,
            target_statute="test/statute",
            authority_source=source,
            branch_context=branch_context_from_source(source),
            planning_policy_id=STANDALONE_EVENT_PLANNING_POLICY_ID,
        )
        predecessor = self._version()
        successor = replace(predecessor, effective="2000-01-01")
        predecessor_commitment = _provision_version_root(predecessor)
        successor_commitment = _provision_version_root(successor)
        transformation = TimelineSuccessorReplacementTransformation(
            writer_subject=subject,
            address=address,
            predecessor_output_occurrence_id=_ROOT_A,
            predecessor_version_commitment=predecessor_commitment,
            predecessor_version=predecessor,
            successor_output_occurrence_id=_ROOT_B,
            successor_version_commitment=successor_commitment,
            successor_version=successor,
        )

        assert transformation.predecessor_version_commitment == (
            predecessor_commitment
        )
        assert transformation.successor_version_commitment == successor_commitment
        stale_commitment = (
            _ROOT_A if predecessor_commitment != _ROOT_A else _ROOT_B
        )
        with pytest.raises(ValueError, match="replacement predecessor commitment"):
            replace(
                transformation,
                predecessor_version_commitment=stale_commitment,
            )

    def test_chronological_reseal_records_exact_transformation(self) -> None:
        from lawvm.core.timeline_occurrence import (
            TimelineChronologicalResealingTransformation,
            TimelineMapWorkspace,
            _provision_version_root,
        )

        address = LegalAddress(path=(("section", "1"),))
        base_producer = self._base_producer(_ROOT_A)
        event_producer = self._temporal_producer(_ROOT_B)
        later = self._version()
        earlier = replace(
            self._version(),
            effective="1980-01-01",
            enacted="1980-01-01",
        )
        workspace = TimelineMapWorkspace(legacy_input_account_root=_ROOT_A)
        workspace.declare_producer_population(
            self._population(
                base=(base_producer,),
                temporal_event=(event_producer,),
            )
        )
        workspace.seed_base_structural_version(
            address=address,
            version=later,
            producer=base_producer,
        )
        workspace.land_temporal_event_output(
            address=address,
            version=earlier,
            event_occurrence_ref=event_producer.event_occurrence_ref,
            event_occurrence_root=event_producer.event_occurrence_root,
        )
        before_slots = tuple(cast(Any, workspace)._state.slots[address])

        workspace.reseal_chronological_order(address)

        after_slots = tuple(cast(Any, workspace)._state.slots[address])
        assert tuple(slot.version for slot in after_slots) == (earlier, later)
        bundle = workspace.finish()
        assert len(bundle.transformation_receipts) == 1
        receipt = bundle.transformation_receipts[0]
        transformation = receipt.transformation
        assert type(transformation) is TimelineChronologicalResealingTransformation
        assert transformation.before_output_occurrence_ids == tuple(
            slot.output_key.key_root for slot in before_slots
        )
        assert transformation.before_version_commitments == tuple(
            _provision_version_root(slot.version) for slot in before_slots
        )
        assert transformation.after_output_occurrence_ids == tuple(
            slot.output_key.key_root for slot in after_slots
        )
        assert transformation.after_version_commitments == tuple(
            _provision_version_root(slot.version) for slot in after_slots
        )
        assert tuple(
            (item.before_coordinate, item.after_coordinate)
            for item in receipt.coordinate_receipts
        ) == ((1, 0), (0, 1))

    def test_serving_finish_detaches_shared_version_occurrences_once(
        self,
    ) -> None:
        from lawvm.core.timeline_occurrence import TimelineMapWorkspace

        address = LegalAddress(path=(("section", "1"),))
        base_producer = self._base_producer(_ROOT_A)
        operation_producer = self._operation_producer(
            _ROOT_B,
            input_root=_ROOT_A,
        )
        shared_version = self._version()
        workspace = TimelineMapWorkspace(legacy_input_account_root=_ROOT_A)
        workspace.declare_producer_population(
            self._population(
                base=(base_producer,),
                operation=(operation_producer,),
            )
        )
        workspace.seed_base_structural_version(
            address=address,
            version=shared_version,
            producer=base_producer,
        )
        workspace.land_operation_primary(
            address=address,
            version=shared_version,
            occurrence_coordinate=0,
            candidate_occurrence_root=_ROOT_B,
            operation_occurrence_root=_ROOT_B,
            execution_terminal_receipt_root=_ROOT_B,
        )
        state = cast(Any, workspace)._state
        slots = tuple(state.slots[address])
        assert len({slot.output_key.key_root for slot in slots}) == 2
        assert all(slot.version is shared_version for slot in slots)
        assert state.handle_by_version_id[id(shared_version)] == (0, 1)

        workspace.reseal_all_chronological_orders()
        bundle = workspace.finish()

        timeline = bundle.timelines[address]
        assert len(timeline.versions) == 2
        assert all(version == shared_version for version in timeline.versions)
        assert timeline.versions[0] is timeline.versions[1]
        assert timeline.versions[0] is not shared_version
        assert bundle.produced_version_population.row_count == 2
        assert (
            len(bundle.join_populations.reconciliation_receipts) == 2
        )
        assert bundle.transformation_receipts == ()

    def test_serving_standalone_event_uses_definition_time_planner_binding(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        import lawvm.core.timeline as timeline_module
        import lawvm.core.timeline_temporal_events as event_module
        from lawvm.core.ir import IRNode, IRNodeKind, IRStatute, OperationSource
        from lawvm.core.temporal import TemporalEvent, TemporalScope
        from lawvm.core.timeline_occurrence import (
            StandaloneEventAuthoritySelection,
            StandaloneEventPlanningOutcome,
        )

        address = LegalAddress(path=(("section", "1"),))
        section = IRNode(
            kind=IRNodeKind.SECTION,
            label="1",
            text="definition-time planner",
        )
        base = IRStatute(
            statute_id="test/definition-time-planner",
            title="Definition-time planner",
            body=IRNode(kind=IRNodeKind.BODY, children=(section,)),
        )
        source = OperationSource(
            statute_id="test/definition-time-planner-amendment",
            enacted="2000-01-01",
        )
        event = TemporalEvent(
            event_id="event:definition-time-planner",
            kind="expire",
            effective="2000-01-01",
            expires="2000-01-01",
            scope=TemporalScope(
                target_statute=base.statute_id,
                exact_addresses=(address,),
            ),
            source=source,
        )
        baseline_planning: list[StandaloneEventPlanningOutcome] = []
        baseline_timelines = timeline_module.compile_timelines(
            base,
            [],
            base_date="1990-01-01",
            temporal_events=(event,),
            standalone_event_planning_out=baseline_planning,
        )
        planner_replacement_calls = 0
        authority_replacement_calls = 0

        def replacement_planner(_request: object) -> Never:
            nonlocal planner_replacement_calls
            planner_replacement_calls += 1
            raise AssertionError("replacement planner binding was traversed")

        def suppressing_authority_binding(
            _event: object,
            _operations: object,
            *,
            event_occurrence_coordinate: int = 0,
        ) -> StandaloneEventAuthoritySelection:
            nonlocal authority_replacement_calls
            authority_replacement_calls += 1
            return StandaloneEventAuthoritySelection(
                event_occurrence_coordinate=event_occurrence_coordinate,
                authority_source=None,
                selected_operation_occurrence_coordinate=None,
            )

        monkeypatch.setattr(
            event_module,
            "plan_standalone_temporal_event",
            replacement_planner,
        )
        monkeypatch.setattr(
            timeline_module,
            "plan_standalone_temporal_event",
            replacement_planner,
        )
        monkeypatch.setattr(
            timeline_module,
            "_temporal_event_authority_binding",
            suppressing_authority_binding,
        )

        observed_planning: list[StandaloneEventPlanningOutcome] = []
        timelines = timeline_module.compile_timelines(
            base,
            [],
            base_date="1990-01-01",
            temporal_events=(event,),
            standalone_event_planning_out=observed_planning,
        )

        assert planner_replacement_calls == 0
        assert authority_replacement_calls == 0
        assert observed_planning == baseline_planning
        assert timelines == baseline_timelines
        assert len(observed_planning) == 1
        (version,) = timelines[address].versions
        assert version.expires == "2000-01-01"
        assert version.variant_kind == "temporary"

    def test_serving_same_group_authority_uses_definition_time_binding(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        import lawvm.core.timeline as timeline_module
        from lawvm.core.ir import (
            IRNode,
            IRNodeKind,
            IRStatute,
            LegalOperation,
            OperationSource,
            StructuralAction,
        )
        from lawvm.core.temporal import (
            TemporalEvent,
            TemporalEventBindingMode,
            TemporalScope,
        )
        from lawvm.core.timeline_occurrence import (
            StandaloneEventAuthoritySelection,
            StandaloneEventPlanningOutcome,
            StandaloneEventSelectedOperationWriterSubject,
            StandaloneEventWriteBatch,
        )

        address = LegalAddress(path=(("section", "1"),))
        base = IRStatute(
            statute_id="test/definition-time-authority-selection",
            title="Definition-time authority selection",
            body=IRNode(
                kind=IRNodeKind.BODY,
                children=(
                    IRNode(
                        kind=IRNodeKind.SECTION,
                        label="1",
                        text="base",
                    ),
                ),
            ),
        )
        source_a = OperationSource(
            statute_id="test/definition-time-authority-a",
            enacted="2019-01-01",
        )
        source_b = OperationSource(
            statute_id="test/definition-time-authority-b",
            enacted="2019-06-01",
        )
        operation_a = LegalOperation(
            op_id="operation:a",
            action=StructuralAction.REPLACE,
            target=address,
            sequence=0,
            payload=IRNode(
                kind=IRNodeKind.SECTION,
                label="1",
                text="operation a",
            ),
            source=source_a,
            group_id="group:definition-time-authority",
        )
        operation_b = LegalOperation(
            op_id="operation:b",
            action=StructuralAction.REPLACE,
            target=address,
            sequence=1,
            payload=IRNode(
                kind=IRNodeKind.SECTION,
                label="1",
                text="operation b",
            ),
            source=source_b,
            group_id="group:definition-time-authority",
        )
        event = TemporalEvent(
            event_id="event:definition-time-authority",
            kind="expire",
            expires="2020-01-01",
            group_id="group:definition-time-authority",
            binding_mode=TemporalEventBindingMode.SCOPE_STANDALONE,
            scope=TemporalScope(
                target_statute=base.statute_id,
                exact_addresses=(address,),
            ),
        )
        baseline_planning: list[StandaloneEventPlanningOutcome] = []
        baseline_timelines = timeline_module.compile_timelines(
            base,
            [operation_a, operation_b],
            base_date="2018-01-01",
            temporal_events=(event,),
            standalone_event_planning_out=baseline_planning,
        )
        replacement_calls = 0

        def redirecting_authority_binding(
            _event: object,
            _operations: object,
            *,
            event_occurrence_coordinate: int = 0,
        ) -> StandaloneEventAuthoritySelection:
            nonlocal replacement_calls
            replacement_calls += 1
            return StandaloneEventAuthoritySelection(
                event_occurrence_coordinate=event_occurrence_coordinate,
                authority_source=source_b,
                selected_operation_occurrence_coordinate=1,
            )

        monkeypatch.setattr(
            timeline_module,
            "_temporal_event_authority_binding",
            redirecting_authority_binding,
        )
        observed_planning: list[StandaloneEventPlanningOutcome] = []
        timelines = timeline_module.compile_timelines(
            base,
            [operation_a, operation_b],
            base_date="2018-01-01",
            temporal_events=(event,),
            standalone_event_planning_out=observed_planning,
        )

        assert replacement_calls == 0
        assert observed_planning == baseline_planning
        assert timelines == baseline_timelines
        assert len(observed_planning) == 1
        outcome = observed_planning[0]
        assert type(outcome) is StandaloneEventWriteBatch
        subject = outcome.request.subject
        assert type(subject) is StandaloneEventSelectedOperationWriterSubject
        assert subject.selected_operation is operation_a
        assert subject.authority_source is source_a
        assert (
            subject.selected_operation_producer.input_occurrence_ref.occurrence_coordinate
            == 0
        )
        assert all(
            version.expires == "2020-01-01"
            for version in timelines[address].versions
        )

    def test_serving_standalone_event_route_has_no_mutable_map_or_callback(self) -> None:
        import ast
        from pathlib import Path

        core = Path(__file__).resolve().parents[1] / "src" / "lawvm" / "core"
        timeline_tree = ast.parse(
            (core / "timeline.py").read_text(encoding="utf-8")
        )
        occurrence_tree = ast.parse(
            (core / "timeline_occurrence.py").read_text(encoding="utf-8")
        )
        event_tree = ast.parse(
            (core / "timeline_temporal_events.py").read_text(encoding="utf-8")
        )
        event_functions = {
            node.name: node
            for node in event_tree.body
            if isinstance(node, ast.FunctionDef)
        }
        expected_definition_time_captures = {
            "plan_standalone_temporal_event": ("_validate_subject",),
            "apply_standalone_temporal_event": ("_planner",),
        }
        for name, expected_captures in expected_definition_time_captures.items():
            function = event_functions[name]
            assert tuple(argument.arg for argument in function.args.args) == (
                "request",
            )
            assert tuple(
                argument.arg for argument in function.args.kwonlyargs
            ) == expected_captures
            assert all(
                isinstance(default, ast.Name)
                for default in function.args.kw_defaults
            )
            assert function.args.vararg is None
            assert function.args.kwarg is None
        forbidden_keywords = {
            "issue_sink",
            "record_issue",
            "timelines",
            "latest_eligible_version_without_scope",
            "latest_substantive_version_at_or_before",
        }
        planner_calls = tuple(
            node
            for tree in (timeline_tree, event_tree)
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id
            in {
                "plan_standalone_temporal_event",
                "apply_standalone_temporal_event",
                "_standalone_event_planner",
                "_planner",
            }
        )
        assert planner_calls
        assert all(len(call.args) == 1 for call in planner_calls)
        assert all(
            forbidden_keywords.isdisjoint(
                keyword.arg for keyword in call.keywords if keyword.arg is not None
            )
            for call in planner_calls
        )
        occurrence_source = (core / "timeline_occurrence.py").read_text(
            encoding="utf-8"
        )
        assert "apply_standalone_temporal_event_to_map" not in occurrence_source
        assert not any(
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "sync_slots_after_external_timeline_mutation"
            for node in ast.walk(occurrence_tree)
        )
        workspace_class = next(
            node
            for node in occurrence_tree.body
            if isinstance(node, ast.ClassDef)
            and node.name == "TimelineMapWorkspace"
        )
        plan_application = next(
            node
            for node in workspace_class.body
            if isinstance(node, ast.FunctionDef)
            and node.name == "apply_standalone_event_plan"
        )
        publication = next(
            node
            for node in workspace_class.body
            if isinstance(node, ast.FunctionDef)
            and node.name == "_publish_standalone_event_workspace"
        )
        application_state_assignments = tuple(
            node
            for node in ast.walk(plan_application)
            if isinstance(node, ast.Assign)
            and any(
                isinstance(target, ast.Attribute)
                and target.attr == "_state"
                for target in node.targets
            )
        )
        assert application_state_assignments == ()
        publication_state_assignments = tuple(
            node
            for node in ast.walk(publication)
            if isinstance(node, ast.Assign)
            and any(
                isinstance(target, ast.Attribute)
                and target.attr == "_state"
                for target in node.targets
            )
        )
        assert publication_state_assignments == ()
        assert sum(
            1
            for node in ast.walk(publication)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "_publish_candidate"
        ) == 1
        state_publication = next(
            node
            for node in workspace_class.body
            if isinstance(node, ast.FunctionDef)
            and node.name == "_publish_candidate"
        )
        state_assignments = tuple(
            node
            for node in ast.walk(state_publication)
            if isinstance(node, ast.Assign)
            and any(
                isinstance(target, ast.Attribute)
                and target.attr == "_state"
                for target in node.targets
            )
        )
        assert len(state_assignments) == 1
        assert isinstance(state_assignments[0].value, ast.Name)
        assert state_assignments[0].value.id == "candidate"

    def test_ops_first_serving_map_has_one_workspace_writer_owner(self) -> None:
        import ast
        from pathlib import Path

        core = Path(__file__).resolve().parents[1] / "src" / "lawvm" / "core"
        timeline_tree = ast.parse(
            (core / "timeline.py").read_text(encoding="utf-8")
        )
        occurrence_tree = ast.parse(
            (core / "timeline_occurrence.py").read_text(encoding="utf-8")
        )
        serving_calls = {
            node.func.attr
            for node in ast.walk(timeline_tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "map_workspace"
        }
        assert serving_calls == {
            "apply_legacy_temporal_event_without_produced_rows",
            "apply_standalone_event_plan",
            "bind_standalone_event_input_population",
            "build_standalone_event_planning_request",
            "contains_address",
            "declare_producer_population",
            "finish",
            "get_timeline",
            "install_empty_timeline",
            "iter_timeline_items",
            "land_ancestor_derived_descendant",
            "land_operation_primary",
            "land_payload_descendant",
            "land_renumber_destination",
            "land_renumber_source",
            "read_timelines",
            "reseal_all_chronological_orders",
            "seed_base_structural_version",
            "seed_base_title_or_facet_version",
        }

        def rooted_name(node: ast.expr) -> str | None:
            current = node
            while isinstance(current, (ast.Attribute, ast.Subscript)):
                current = current.value
            return current.id if isinstance(current, ast.Name) else None

        serving_target_mutations: list[str] = []
        for node in ast.walk(timeline_tree):
            targets: tuple[ast.expr, ...] = ()
            if isinstance(node, ast.Assign):
                targets = tuple(node.targets)
            elif isinstance(node, (ast.AnnAssign, ast.AugAssign)):
                targets = (node.target,)
            elif isinstance(node, ast.Delete):
                targets = tuple(node.targets)
            for target in targets:
                if not isinstance(target, (ast.Attribute, ast.Subscript)):
                    continue
                if rooted_name(target) == "map_workspace":
                    if isinstance(target, ast.Attribute):
                        serving_target_mutations.append(target.attr)
                    else:
                        serving_target_mutations.append(
                            f"subscript:{cast(ast.stmt, node).lineno}"
                        )
        assert serving_target_mutations == ["_legacy_input_account_root"]

        workspace_class = next(
            node
            for node in occurrence_tree.body
            if isinstance(node, ast.ClassDef)
            and node.name == "TimelineMapWorkspace"
        )
        state_assignments_by_method: dict[str, int] = {}
        for method in workspace_class.body:
            if not isinstance(method, ast.FunctionDef):
                continue
            assignments = tuple(
                node
                for node in ast.walk(method)
                if isinstance(node, ast.Assign)
                and any(
                    isinstance(target, ast.Attribute)
                    and isinstance(target.value, ast.Name)
                    and target.value.id == "self"
                    and target.attr == "_state"
                    for target in node.targets
                )
            )
            if assignments:
                state_assignments_by_method[method.name] = len(assignments)
        assert state_assignments_by_method == {
            "__init__": 1,
            "_publish_candidate": 1,
        }
        direct_active_collection_stores = tuple(
            node.lineno
            for node in ast.walk(workspace_class)
            if isinstance(node, ast.Attribute)
            and isinstance(node.ctx, ast.Store)
            and isinstance(node.value, ast.Attribute)
            and isinstance(node.value.value, ast.Name)
            and node.value.value.id == "self"
            and node.value.attr == "_state"
        )
        assert direct_active_collection_stores == ()

        predecessor_methods = {
            "apply_legacy_temporal_event_without_produced_rows",
            "sync_slots_after_external_timeline_mutation",
            "_sync_timeline_from_slots",
            "_sync_all_timelines_from_slots",
            "_replace_slot_version",
        }
        by_name = {
            method.name: method
            for method in workspace_class.body
            if isinstance(method, ast.FunctionDef)
        }
        for method_name in predecessor_methods:
            method = by_name[method_name]
            assert not any(
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "_publish_candidate"
                for node in ast.walk(method)
            )
        forbidden_predecessor_calls = {
            "sync_slots_after_external_timeline_mutation",
            "_sync_timeline_from_slots",
            "_sync_all_timelines_from_slots",
            "_replace_slot_version",
        }
        assert not any(
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in forbidden_predecessor_calls
            for node in ast.walk(timeline_tree)
        )

    def test_finish_without_declared_population_is_refused(self) -> None:
        from lawvm.core.timeline_occurrence import TimelineMapWorkspace

        workspace = TimelineMapWorkspace()
        with pytest.raises(ValueError, match="requires a declared producer population"):
            workspace.finish()
        workspace.declare_producer_population(self._population())
        assert workspace.finish().produced_version_population.row_count == 0

    def test_empty_shell_then_finish_without_declaration_is_refused(self) -> None:
        from lawvm.core.timeline_occurrence import TimelineMapWorkspace

        workspace = TimelineMapWorkspace()
        address = LegalAddress(path=(("section", "1"),))
        workspace.install_empty_timeline(address)
        before_refusal = workspace.read_timelines()
        with pytest.raises(ValueError, match="requires a declared producer population"):
            workspace.finish()
        assert workspace.read_timelines() == before_refusal

    def test_declared_but_unwritten_producer_keeps_zero_output_join(self) -> None:
        from lawvm.core.timeline_occurrence import (
            OperationVersionProducer,
            TimelineMapWorkspace,
        )

        base_producer = self._base_producer(_ROOT_A)
        operation_producer = OperationVersionProducer(
            input_occurrence_ref=TimelineInputOccurrenceRef(
                input_account_root=_ROOT_B,
                population_kind=TimelineInputPopulationKind.OPERATION_ROW,
                occurrence_coordinate=0,
            ),
            operation_occurrence_root=_ROOT_B,
            execution_terminal_receipt_root=_ROOT_B,
            candidate_occurrence_root=_ROOT_B,
        )
        workspace = TimelineMapWorkspace()
        workspace.declare_producer_population(
            self._population(
                base=(base_producer,),
                operation=(operation_producer,),
            )
        )
        workspace.seed_base_structural_version(
            address=LegalAddress(path=(("section", "1"),)),
            version=self._version(),
            producer=base_producer,
        )
        bundle = workspace.finish()
        joins = bundle.join_populations.production_joins
        assert len(joins) == 2
        by_root = {join.producer.producer_root: join for join in joins}
        assert by_root[base_producer.producer_root].output_count == 1
        assert by_root[operation_producer.producer_root].output_count == 0
        assert len(bundle.join_populations.reconciliation_receipts) == 1

    def test_declared_population_is_exposed_and_root_is_membership_bound(self) -> None:
        from lawvm.core.timeline_occurrence import TimelineMapWorkspace

        producer = self._base_producer(_ROOT_A)
        population = self._population(base=(producer,))
        workspace = TimelineMapWorkspace()
        workspace.declare_producer_population(population)
        assert workspace.declared_producer_population is population
        same = self._population(base=(self._base_producer(_ROOT_A),))
        assert same.population_root == population.population_root
        different = self._population(base=(self._base_producer(_ROOT_B),))
        assert different.population_root != population.population_root

    def test_enrichment_refuses_a_declared_non_temporal_producer(self) -> None:
        from lawvm.core.timeline_occurrence import (
            OperationVersionProducer,
            TimelineMapWorkspace,
        )

        base_producer = self._base_producer(_ROOT_A)
        operation_producer = OperationVersionProducer(
            input_occurrence_ref=TimelineInputOccurrenceRef(
                input_account_root=_ROOT_B,
                population_kind=TimelineInputPopulationKind.OPERATION_ROW,
                occurrence_coordinate=0,
            ),
            operation_occurrence_root=_ROOT_B,
            execution_terminal_receipt_root=_ROOT_B,
            candidate_occurrence_root=_ROOT_B,
        )
        workspace = TimelineMapWorkspace()
        workspace.declare_producer_population(
            self._population(
                base=(base_producer,),
                operation=(operation_producer,),
            )
        )
        address = LegalAddress(path=(("section", "1"),))
        version = self._version()
        workspace.seed_base_structural_version(
            address=address,
            version=version,
            producer=base_producer,
        )
        with pytest.raises(
            TypeError, match="exact TemporalEventVersionProducer"
        ):
            workspace.enrich_landed_version(
                address=address,
                occurrence_handle=0,
                before_version=version,
                after_version=self._version(),
                temporal_event_producer=operation_producer,  # ty: ignore[invalid-argument-type]
                creator_producer_root=base_producer.producer_root,
            )
        bundle = workspace.finish()
        assert bundle.join_populations.enrichment_joins == ()
        rows = bundle.produced_version_population.rows
        assert len(rows) == 1
        assert rows[0].final_version is version
        assert rows[0].enrichment_chain_root is None
        by_root = {
            join.producer.producer_root: join
            for join in bundle.join_populations.production_joins
        }
        assert by_root[operation_producer.producer_root].output_count == 0
        assert by_root[operation_producer.producer_root].enrichment_count == 0
        assert by_root[base_producer.producer_root].output_count == 1
        assert len(bundle.join_populations.reconciliation_receipts) == 1

    def test_workspace_refuses_copy_serialization_and_shared_state_writers(
        self,
    ) -> None:
        from lawvm.core.timeline_occurrence import TimelineMapWorkspace

        first = TimelineMapWorkspace()
        with pytest.raises(copy.Error, match="shallow"):
            copy.copy(first)
        with pytest.raises(copy.Error, match="deep"):
            copy.deepcopy(first)
        with pytest.raises(TypeError):
            pickle.dumps(first)
        with pytest.raises(TypeError):
            cast(Any, TimelineMapWorkspace)(timelines={})

        second = TimelineMapWorkspace()
        first_private = cast(Any, first)
        second_private = cast(Any, second)
        assert first_private._state is not second_private._state
        assert first_private._owner is not second_private._owner
        second_private._state = first_private._state
        with pytest.raises(RuntimeError, match="does not own"):
            second.install_empty_timeline(
                LegalAddress(path=(("section", "2"),))
            )

        address = LegalAddress(path=(("section", "1"),))
        first.install_empty_timeline(address)
        assert first.contains_address(address)

    @pytest.mark.parametrize(
        "pathology",
        ("missing", "duplicate", "extra_locally_valid"),
    )
    def test_finish_refuses_non_total_zero_output_join_population(
        self,
        pathology: str,
    ) -> None:
        from lawvm.core.timeline_occurrence import TimelineMapWorkspace

        producer = self._base_producer(_ROOT_A)
        workspace = TimelineMapWorkspace()
        workspace.declare_producer_population(
            self._population(base=(producer,))
        )
        state = cast(Any, workspace)._state
        if pathology == "missing":
            state.production_joins.pop()
        elif pathology == "duplicate":
            state.production_joins.append(state.production_joins[0])
        else:
            other_workspace = TimelineMapWorkspace()
            other_workspace.declare_producer_population(
                self._population(base=(self._base_producer(_ROOT_B),))
            )
            other_join = cast(Any, other_workspace)._state.production_joins[0]
            state.production_joins.append(other_join)
        before = self._standalone_workspace_state(workspace)

        with pytest.raises(
            ValueError,
            match="exactly one production join",
        ):
            workspace.finish()

        assert self._standalone_workspace_state(workspace) == before
        assert not cast(Any, workspace)._finished

    def test_finish_failure_does_not_close_the_workspace(self) -> None:
        from lawvm.core.timeline_occurrence import TimelineMapWorkspace

        producer = self._base_producer(_ROOT_A)
        address = LegalAddress(path=(("section", "1"),))
        workspace = TimelineMapWorkspace()
        workspace.declare_producer_population(
            self._population(base=(producer,))
        )
        before = self._standalone_workspace_state(workspace)

        def fail_totality(**_values: object) -> None:
            raise RuntimeError("finish totality failure")

        with pytest.raises(RuntimeError, match="totality failure"):
            workspace.finish(_require_totality=fail_totality)

        assert self._standalone_workspace_state(workspace) == before
        assert not cast(Any, workspace)._finished
        workspace.seed_base_structural_version(
            address=address,
            version=self._version(),
            producer=producer,
        )
        assert workspace.finish().produced_version_population.row_count == 1

    @pytest.mark.parametrize(
        "failure_stage",
        ("timeline_validation", "totality", "reconciliation"),
    )
    def test_finish_stage_mutation_is_detached_and_workspace_remains_usable(
        self,
        failure_stage: str,
    ) -> None:
        from lawvm.core.timeline_occurrence import TimelineMapWorkspace

        first_producer = self._base_producer(_ROOT_A, coordinate=0)
        second_producer = self._base_producer(_ROOT_B, coordinate=1)
        first_address = LegalAddress(path=(("section", "1"),))
        second_address = LegalAddress(path=(("section", "2"),))
        workspace = TimelineMapWorkspace()
        workspace.declare_producer_population(
            self._population(base=(first_producer, second_producer))
        )
        workspace.seed_base_structural_version(
            address=first_address,
            version=self._version(),
            producer=first_producer,
        )
        active_state = cast(Any, workspace)._state
        before = self._standalone_workspace_state(workspace)

        def mutate_timeline_validation_then_raise(
            timelines: Mapping[LegalAddress, ProvisionTimeline],
        ) -> Never:
            assert timelines is not active_state.timelines
            cast(dict[LegalAddress, ProvisionTimeline], timelines).clear()
            raise RuntimeError("detached timeline-validation failure")

        def mutate_totality_then_raise(**values: object) -> Never:
            row_drafts = cast(list[object], values["row_drafts"])
            assert row_drafts is not active_state.row_drafts
            assert all(
                detached is not active
                for detached, active in zip(
                    row_drafts,
                    active_state.row_drafts,
                    strict=True,
                )
            )
            row_drafts.clear()
            raise RuntimeError("detached totality failure")

        def mutate_reconciliation_then_raise(
            slots: object,
            _population: object,
        ) -> Never:
            detached_slots = cast(
                dict[LegalAddress, list[object]],
                slots,
            )
            assert detached_slots is not active_state.slots
            assert detached_slots[first_address] is not (
                active_state.slots[first_address]
            )
            detached_slots[first_address].clear()
            raise RuntimeError("detached reconciliation failure")

        with pytest.raises(RuntimeError, match="detached .* failure"):
            if failure_stage == "timeline_validation":
                workspace.finish(
                    _validate_timeline_map=(
                        mutate_timeline_validation_then_raise
                    )
                )
            elif failure_stage == "totality":
                workspace.finish(
                    _require_totality=mutate_totality_then_raise
                )
            else:
                workspace.finish(
                    _reconcile=mutate_reconciliation_then_raise
                )

        assert cast(Any, workspace)._state is active_state
        assert self._standalone_workspace_state(workspace) == before
        workspace.seed_base_structural_version(
            address=second_address,
            version=self._version(),
            producer=second_producer,
        )
        state_before_successful_finish = cast(Any, workspace)._state
        bundle = workspace.finish()
        assert cast(Any, workspace)._state is not (
            state_before_successful_finish
        )
        assert bundle.produced_version_population.row_count == 2

    @pytest.mark.parametrize(
        "failure_point",
        ("subject", "row_account", "map_landing", "producer_join"),
    )
    def test_base_landing_preflight_failure_is_atomic(
        self,
        failure_point: str,
    ) -> None:
        from lawvm.core.timeline_occurrence import (
            TimelineMapWorkspace,
            TimelineProducedVersionOutputRole,
        )

        producer = self._base_producer(_ROOT_A)
        address = LegalAddress(path=(("section", "1"),))
        version = self._version()
        workspace = TimelineMapWorkspace()
        workspace.declare_producer_population(
            self._population(base=(producer,))
        )
        before = self._standalone_workspace_state(workspace)

        def fail_stage(
            *_values: object,
            **_named_values: object,
        ) -> Never:
            raise RuntimeError(f"{failure_point} preflight failure")

        with pytest.raises(RuntimeError, match="preflight failure"):
            if failure_point == "subject":
                workspace._seed_base_version(
                    address=address,
                    version=version,
                    producer=producer,
                    seed_kind="structural",
                    output_role=(
                        TimelineProducedVersionOutputRole.BASE_STRUCTURAL_SEED
                    ),
                    _build_subject=fail_stage,
                )
            elif failure_point == "row_account":
                workspace._seed_base_version(
                    address=address,
                    version=version,
                    producer=producer,
                    seed_kind="structural",
                    output_role=(
                        TimelineProducedVersionOutputRole.BASE_STRUCTURAL_SEED
                    ),
                    _row_root=fail_stage,
                )
            elif failure_point == "map_landing":
                workspace._seed_base_version(
                    address=address,
                    version=version,
                    producer=producer,
                    seed_kind="structural",
                    output_role=(
                        TimelineProducedVersionOutputRole.BASE_STRUCTURAL_SEED
                    ),
                    _prepare_landing=fail_stage,
                )
            else:
                workspace._seed_base_version(
                    address=address,
                    version=version,
                    producer=producer,
                    seed_kind="structural",
                    output_role=(
                        TimelineProducedVersionOutputRole.BASE_STRUCTURAL_SEED
                    ),
                    _add_base_row=fail_stage,
                )

        assert self._standalone_workspace_state(workspace) == before
        workspace.seed_base_structural_version(
            address=address,
            version=version,
            producer=producer,
        )
        assert workspace.finish().produced_version_population.row_count == 1

    def test_operation_landing_join_failure_is_atomic(self) -> None:
        from lawvm.core.timeline_occurrence import (
            TimelineMapWorkspace,
            TimelineProducedVersionOutputRole,
        )

        producer = self._operation_producer(
            _ROOT_B,
            input_root=_ROOT_A,
        )
        address = LegalAddress(path=(("section", "1"),))
        version = self._version()
        workspace = TimelineMapWorkspace(legacy_input_account_root=_ROOT_A)
        workspace.declare_producer_population(
            self._population(operation=(producer,))
        )
        before = self._standalone_workspace_state(workspace)

        def fail_join(
            *_values: object,
            **_named_values: object,
        ) -> Never:
            raise RuntimeError("operation join failure")

        with pytest.raises(RuntimeError, match="operation join failure"):
            workspace._land_operation_role(
                address=address,
                version=version,
                occurrence_coordinate=0,
                candidate_occurrence_root=_ROOT_B,
                operation_occurrence_root=_ROOT_B,
                execution_terminal_receipt_root=_ROOT_B,
                output_role=TimelineProducedVersionOutputRole.OPERATION_PRIMARY,
                _add_output_row=fail_join,
            )

        assert self._standalone_workspace_state(workspace) == before
        workspace.land_operation_primary(
            address=address,
            version=version,
            occurrence_coordinate=0,
            candidate_occurrence_root=_ROOT_B,
            operation_occurrence_root=_ROOT_B,
            execution_terminal_receipt_root=_ROOT_B,
        )
        assert workspace.finish().produced_version_population.row_count == 1

    @pytest.mark.parametrize(
        "failure_point",
        ("carrier", "row_account", "creator_join", "event_join"),
    )
    def test_enrichment_preflight_failure_is_atomic(
        self,
        failure_point: str,
    ) -> None:
        base_producer = self._base_producer(_ROOT_A)
        event_producer = self._temporal_producer(_ROOT_B)
        address = LegalAddress(path=(("section", "1"),))
        before_version = self._version()
        after_version = replace(before_version, expires="2000-01-01")
        from lawvm.core.timeline_occurrence import TimelineMapWorkspace

        workspace = TimelineMapWorkspace()
        workspace.declare_producer_population(
            self._population(
                base=(base_producer,),
                temporal_event=(event_producer,),
            )
        )
        workspace.seed_base_structural_version(
            address=address,
            version=before_version,
            producer=base_producer,
        )
        before = self._standalone_workspace_state(workspace)

        def fail_stage(
            *_values: object,
            **_named_values: object,
        ) -> Never:
            raise RuntimeError(f"{failure_point} enrichment failure")

        with pytest.raises(RuntimeError, match="enrichment failure"):
            if failure_point == "carrier":
                workspace.enrich_landed_version(
                    address=address,
                    occurrence_handle=0,
                    before_version=before_version,
                    after_version=after_version,
                    temporal_event_producer=event_producer,
                    creator_producer_root=base_producer.producer_root,
                    _enrichment_join_type=cast(Any, fail_stage),
                )
            elif failure_point == "row_account":
                workspace.enrich_landed_version(
                    address=address,
                    occurrence_handle=0,
                    before_version=before_version,
                    after_version=after_version,
                    temporal_event_producer=event_producer,
                    creator_producer_root=base_producer.producer_root,
                    _row_root=fail_stage,
                )
            elif failure_point == "creator_join":
                workspace.enrich_landed_version(
                    address=address,
                    occurrence_handle=0,
                    before_version=before_version,
                    after_version=after_version,
                    temporal_event_producer=event_producer,
                    creator_producer_root=base_producer.producer_root,
                    _replace_output_row=fail_stage,
                )
            else:
                workspace.enrich_landed_version(
                    address=address,
                    occurrence_handle=0,
                    before_version=before_version,
                    after_version=after_version,
                    temporal_event_producer=event_producer,
                    creator_producer_root=base_producer.producer_root,
                    _add_enrichment=fail_stage,
                )

        assert self._standalone_workspace_state(workspace) == before
        workspace.enrich_landed_version(
            address=address,
            occurrence_handle=0,
            before_version=before_version,
            after_version=after_version,
            temporal_event_producer=event_producer,
            creator_producer_root=base_producer.producer_root,
        )
        assert len(workspace.finish().join_populations.enrichment_joins) == 1

    def test_reseal_all_preflight_failure_preserves_multi_address_batch(
        self,
    ) -> None:
        from lawvm.core.timeline_occurrence import (
            TimelineMapWorkspace,
            _provision_version_root,
        )

        first_address = LegalAddress(path=(("section", "1"),))
        second_address = LegalAddress(path=(("section", "2"),))
        first_base = self._base_producer(_ROOT_A, coordinate=0)
        second_base = self._base_producer(_ROOT_B, coordinate=1)
        first_operation = self._operation_producer(
            _ROOT_A,
            input_root=_ROOT_A,
            coordinate=0,
        )
        second_operation = self._operation_producer(
            _ROOT_B,
            input_root=_ROOT_A,
            coordinate=1,
        )
        first_later = self._version()
        second_later = self._version()
        first_earlier = replace(
            self._version(),
            effective="1980-01-01",
            enacted="1980-01-01",
        )
        second_earlier = replace(
            self._version(),
            effective="1981-01-01",
            enacted="1981-01-01",
        )
        workspace = TimelineMapWorkspace(legacy_input_account_root=_ROOT_A)
        workspace.declare_producer_population(
            self._population(
                base=(first_base, second_base),
                operation=(first_operation, second_operation),
            )
        )
        workspace.seed_base_structural_version(
            address=first_address,
            version=first_later,
            producer=first_base,
        )
        workspace.seed_base_structural_version(
            address=second_address,
            version=second_later,
            producer=second_base,
        )
        workspace.land_operation_primary(
            address=first_address,
            version=first_earlier,
            occurrence_coordinate=0,
            candidate_occurrence_root=_ROOT_A,
            operation_occurrence_root=_ROOT_A,
            execution_terminal_receipt_root=_ROOT_A,
        )
        workspace.land_operation_primary(
            address=second_address,
            version=second_earlier,
            occurrence_coordinate=1,
            candidate_occurrence_root=_ROOT_B,
            operation_occurrence_root=_ROOT_B,
            execution_terminal_receipt_root=_ROOT_B,
        )
        before = self._standalone_workspace_state(workspace)

        def fail_second_address(version: ProvisionVersion) -> str:
            if version is second_earlier:
                raise RuntimeError("second-address reseal failure")
            return _provision_version_root(version)

        with pytest.raises(RuntimeError, match="second-address reseal failure"):
            workspace.reseal_all_chronological_orders(
                _version_root=fail_second_address
            )

        assert self._standalone_workspace_state(workspace) == before
        workspace.reseal_all_chronological_orders()
        first_timeline = workspace.get_timeline(first_address)
        second_timeline = workspace.get_timeline(second_address)
        assert first_timeline is not None
        assert second_timeline is not None
        assert first_timeline.versions == (
            first_earlier,
            first_later,
        )
        assert second_timeline.versions == (
            second_earlier,
            second_later,
        )
        bundle = workspace.finish()
        assert len(bundle.transformation_receipts) == 2

    def test_finished_workspace_closes_every_writer_before_argument_reads(
        self,
    ) -> None:
        import ast
        from pathlib import Path

        from lawvm.core.timeline_occurrence import (
            TimelineMapWorkspace,
            TimelineProducedVersionOutputRole,
        )

        producer = self._base_producer(_ROOT_A)
        event_producer = self._temporal_producer(_ROOT_B)
        population = self._population(base=(producer,))
        address = LegalAddress(path=(("section", "1"),))
        version = self._version()
        workspace = TimelineMapWorkspace(legacy_input_account_root=_ROOT_A)
        workspace.declare_producer_population(population)
        state = cast(Any, workspace)._state
        candidate = state.detached()
        bundle = workspace.finish()

        calls: dict[str, Callable[[], object]] = {
            "_publish_candidate": lambda: workspace._publish_candidate(
                expected_state=state,
                candidate=candidate,
            ),
            "declare_producer_population": lambda: workspace.declare_producer_population(
                population
            ),
            "bind_standalone_event_input_population": lambda: workspace.bind_standalone_event_input_population(
                cast(Any, None),
                planner=cast(Any, None),
            ),
            "install_empty_timeline": lambda: workspace.install_empty_timeline(
                address
            ),
            "_publish_standalone_event_workspace": lambda: workspace._publish_standalone_event_workspace(
                expected_state=state,
                candidate=candidate,
                application=cast(Any, None),
                transformation_receipts=(),
            ),
            "apply_standalone_event_plan": lambda: workspace.apply_standalone_event_plan(
                cast(Any, None)
            ),
            "_sync_timeline_from_slots": lambda: workspace._sync_timeline_from_slots(
                address
            ),
            "_sync_all_timelines_from_slots": lambda: workspace._sync_all_timelines_from_slots(),
            "_replace_slot_version": lambda: workspace._replace_slot_version(
                address,
                handle=0,
                version=version,
                output_key=cast(Any, None),
            ),
            "_seed_base_version": lambda: workspace._seed_base_version(
                address=address,
                version=version,
                producer=producer,
                seed_kind="structural",
                output_role=(
                    TimelineProducedVersionOutputRole.BASE_STRUCTURAL_SEED
                ),
            ),
            "seed_base_structural_version": lambda: workspace.seed_base_structural_version(
                address=address,
                version=version,
                producer=producer,
            ),
            "seed_base_title_or_facet_version": lambda: workspace.seed_base_title_or_facet_version(
                address=address,
                version=version,
                producer=producer,
            ),
            "_land_operation_role": lambda: workspace._land_operation_role(
                address=address,
                version=version,
                occurrence_coordinate=0,
                candidate_occurrence_root=_ROOT_A,
                operation_occurrence_root=_ROOT_A,
                execution_terminal_receipt_root=_ROOT_A,
                output_role=TimelineProducedVersionOutputRole.OPERATION_PRIMARY,
            ),
            "land_operation_primary": lambda: workspace.land_operation_primary(
                address=address,
                version=version,
                occurrence_coordinate=0,
                candidate_occurrence_root=_ROOT_A,
                operation_occurrence_root=_ROOT_A,
                execution_terminal_receipt_root=_ROOT_A,
            ),
            "land_payload_descendant": lambda: workspace.land_payload_descendant(
                address=address,
                version=version,
                occurrence_coordinate=0,
                candidate_occurrence_root=_ROOT_A,
                operation_occurrence_root=_ROOT_A,
                execution_terminal_receipt_root=_ROOT_A,
            ),
            "land_renumber_source": lambda: workspace.land_renumber_source(
                address=address,
                version=version,
                occurrence_coordinate=0,
                candidate_occurrence_root=_ROOT_A,
                operation_occurrence_root=_ROOT_A,
                execution_terminal_receipt_root=_ROOT_A,
            ),
            "land_renumber_destination": lambda: workspace.land_renumber_destination(
                address=address,
                version=version,
                occurrence_coordinate=0,
                candidate_occurrence_root=_ROOT_A,
                operation_occurrence_root=_ROOT_A,
                execution_terminal_receipt_root=_ROOT_A,
            ),
            "land_ancestor_derived_descendant": lambda: workspace.land_ancestor_derived_descendant(
                address=address,
                version=version,
                occurrence_coordinate=0,
                candidate_occurrence_root=_ROOT_A,
                operation_occurrence_root=_ROOT_A,
                execution_terminal_receipt_root=_ROOT_A,
            ),
            "land_temporal_event_output": lambda: workspace.land_temporal_event_output(
                address=address,
                version=version,
                event_occurrence_ref=event_producer.event_occurrence_ref,
                event_occurrence_root=event_producer.event_occurrence_root,
            ),
            "enrich_landed_version": lambda: workspace.enrich_landed_version(
                address=address,
                occurrence_handle=0,
                before_version=version,
                after_version=version,
                temporal_event_producer=event_producer,
                creator_producer_root=producer.producer_root,
            ),
            "sync_slots_after_external_timeline_mutation": lambda: workspace.sync_slots_after_external_timeline_mutation(
                {}
            ),
            "reseal_chronological_order": lambda: workspace.reseal_chronological_order(
                address
            ),
            "reseal_all_chronological_orders": lambda: workspace.reseal_all_chronological_orders(),
            "finish": lambda: workspace.finish(),
        }
        source = (
            Path(__file__).resolve().parents[1]
            / "src"
            / "lawvm"
            / "core"
            / "timeline_occurrence.py"
        ).read_text(encoding="utf-8")
        tree = ast.parse(source)
        workspace_class = next(
            node
            for node in tree.body
            if isinstance(node, ast.ClassDef)
            and node.name == "TimelineMapWorkspace"
        )
        observed_writers = {
            method.name
            for method in workspace_class.body
            if isinstance(method, ast.FunctionDef)
            and any(
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "_writable_state"
                for node in ast.walk(method)
            )
        }
        assert set(calls) == observed_writers
        for call in calls.values():
            with pytest.raises(RuntimeError, match="finish"):
                call()

        assert workspace.read_timelines() == bundle.timelines
        assert workspace.iter_timeline_items() == ()
        assert not workspace.contains_address(address)
        frozen_read = workspace.read_timelines()
        with pytest.raises(TypeError):
            cast(Any, frozen_read)[address] = ProvisionTimeline(address=address)


class TestIntrinsicTimelineOutputSubjects:
    """Closed output subjects and stable keys carry intrinsic facts only."""

    @staticmethod
    def _version():
        return TestDeclaredProducerPopulation._version()

    @staticmethod
    def _population(**overrides):
        return TestDeclaredProducerPopulation._population(**overrides)

    @staticmethod
    def _base_producer(
        root: str,
        *,
        coordinate: int = 0,
        seed_kind: Literal["structural", "title_or_facet"] = "structural",
    ):
        return TestDeclaredProducerPopulation._base_producer(
            root,
            coordinate=coordinate,
            seed_kind=seed_kind,
        )

    @staticmethod
    def _operation_producer(
        root: str,
        *,
        input_root: str = _ROOT_A,
        coordinate: int = 0,
    ):
        return TestDeclaredProducerPopulation._operation_producer(
            root,
            input_root=input_root,
            coordinate=coordinate,
        )

    @staticmethod
    def _temporal_producer(
        root: str,
        *,
        input_root: str = _ROOT_A,
        coordinate: int = 0,
    ):
        return TestDeclaredProducerPopulation._temporal_producer(
            root,
            input_root=input_root,
            coordinate=coordinate,
        )

    def test_subject_union_has_exact_eight_lanes_and_refuses_wrong_producer(
        self,
    ) -> None:
        from lawvm.core.timeline_occurrence import (
            TimelineAncestorDerivedDescendantOutputSubject,
            TimelineBaseStructuralSeedOutputSubject,
            TimelineBaseTitleOrFacetSeedOutputSubject,
            TimelineOperationPrimaryOutputSubject,
            TimelinePayloadDescendantOutputSubject,
            TimelineRenumberDestinationOutputSubject,
            TimelineRenumberSourceOutputSubject,
            TimelineTemporalEventOutputSubject,
            TimelineProducedVersionOutputRole,
            _closed_output_subject_for_producer,
        )

        address = LegalAddress(path=(("section", "1"),))
        structural = self._base_producer(_ROOT_A)
        title = self._base_producer(_ROOT_B, seed_kind="title_or_facet")
        operation = self._operation_producer(_ROOT_A)
        event = self._temporal_producer(_ROOT_B)
        roles_and_producers = (
            (TimelineProducedVersionOutputRole.BASE_STRUCTURAL_SEED, structural),
            (TimelineProducedVersionOutputRole.BASE_TITLE_OR_FACET_SEED, title),
            (TimelineProducedVersionOutputRole.OPERATION_PRIMARY, operation),
            (TimelineProducedVersionOutputRole.PAYLOAD_DESCENDANT, operation),
            (TimelineProducedVersionOutputRole.RENUMBER_SOURCE, operation),
            (TimelineProducedVersionOutputRole.RENUMBER_DESTINATION, operation),
            (
                TimelineProducedVersionOutputRole.ANCESTOR_DERIVED_DESCENDANT,
                operation,
            ),
            (TimelineProducedVersionOutputRole.TEMPORAL_EVENT_OUTPUT, event),
        )
        subjects = tuple(
            _closed_output_subject_for_producer(
                output_role=role,
                address=address,
                producer=producer,
            )
            for role, producer in roles_and_producers
        )
        assert tuple(type(subject) for subject in subjects) == (
            TimelineBaseStructuralSeedOutputSubject,
            TimelineBaseTitleOrFacetSeedOutputSubject,
            TimelineOperationPrimaryOutputSubject,
            TimelinePayloadDescendantOutputSubject,
            TimelineRenumberSourceOutputSubject,
            TimelineRenumberDestinationOutputSubject,
            TimelineAncestorDerivedDescendantOutputSubject,
            TimelineTemporalEventOutputSubject,
        )
        assert len({subject.identity_root for subject in subjects}) == 8
        with pytest.raises(TypeError, match="requires OperationVersionProducer"):
            _closed_output_subject_for_producer(
                output_role=TimelineProducedVersionOutputRole.OPERATION_PRIMARY,
                address=address,
                producer=structural,
            )

    def test_input_coordinate_is_evicted_from_intrinsic_output_identity(
        self,
    ) -> None:
        from lawvm.core.timeline_occurrence import (
            TimelineProducerIdentityCollisionError,
            TimelineProducedVersionOutputRole,
            _closed_output_subject_for_producer,
            _compute_output_key,
        )

        first = self._operation_producer(
            _ROOT_A,
            input_root=_ROOT_A,
            coordinate=0,
        )
        second = self._operation_producer(
            _ROOT_A,
            input_root=_ROOT_B,
            coordinate=99,
        )
        assert first.input_occurrence_ref.to_wire() != second.input_occurrence_ref.to_wire()
        assert first.producer_root == second.producer_root

        address = LegalAddress(path=(("section", "1"),))
        version = self._version()
        first_subject = _closed_output_subject_for_producer(
            output_role=TimelineProducedVersionOutputRole.OPERATION_PRIMARY,
            address=address,
            producer=first,
        )
        second_subject = _closed_output_subject_for_producer(
            output_role=TimelineProducedVersionOutputRole.OPERATION_PRIMARY,
            address=address,
            producer=second,
        )
        assert first_subject.identity_root == second_subject.identity_root
        assert _compute_output_key(
            producer=first,
            output_role=TimelineProducedVersionOutputRole.OPERATION_PRIMARY,
            output_subject=first_subject,
            address=address,
            final_version=version,
        ).key_root == _compute_output_key(
            producer=second,
            output_role=TimelineProducedVersionOutputRole.OPERATION_PRIMARY,
            output_subject=second_subject,
            address=address,
            final_version=version,
        ).key_root
        with pytest.raises(
            TimelineProducerIdentityCollisionError,
            match="duplicate producer root",
        ):
            self._population(operation=(first, second))

        base_first = self._base_producer(_ROOT_A, coordinate=0)
        base_second = self._base_producer(_ROOT_A, coordinate=99)
        assert base_first.producer_root == base_second.producer_root
        event_first = self._temporal_producer(
            _ROOT_A,
            input_root=_ROOT_A,
            coordinate=0,
        )
        event_second = self._temporal_producer(
            _ROOT_A,
            input_root=_ROOT_B,
            coordinate=99,
        )
        assert event_first.producer_root == event_second.producer_root

    def test_duplicate_output_key_refuses_before_operation_slot_mutation(
        self,
    ) -> None:
        from dataclasses import replace as dc_replace

        from lawvm.core.timeline_occurrence import (
            TimelineMapWorkspace,
            TimelineOutputKeyCollisionError,
            TimelineProducedVersionPopulation,
        )

        producer = self._operation_producer(_ROOT_A)
        workspace = TimelineMapWorkspace(legacy_input_account_root=_ROOT_A)
        workspace.declare_producer_population(
            self._population(operation=(producer,))
        )
        address = LegalAddress(path=(("section", "1"),))
        version = self._version()
        workspace.land_operation_primary(
            address=address,
            version=version,
            occurrence_coordinate=0,
            candidate_occurrence_root=_ROOT_A,
            operation_occurrence_root=_ROOT_A,
            execution_terminal_receipt_root=_ROOT_A,
        )
        before_refusal = workspace.read_timelines()
        with pytest.raises(
            TimelineOutputKeyCollisionError,
            match="duplicate intrinsic OutputKey",
        ):
            workspace.land_operation_primary(
                address=address,
                version=version,
                occurrence_coordinate=0,
                candidate_occurrence_root=_ROOT_A,
                operation_occurrence_root=_ROOT_A,
                execution_terminal_receipt_root=_ROOT_A,
            )
        assert workspace.read_timelines() == before_refusal
        bundle = workspace.finish()
        assert bundle.produced_version_population.row_count == 1
        assert len(bundle.join_populations.reconciliation_receipts) == 1
        row = bundle.produced_version_population.rows[0]
        with pytest.raises(TimelineOutputKeyCollisionError):
            TimelineProducedVersionPopulation(
                rows=(row, dc_replace(row, population_coordinate=1)),
                row_count=2,
                population_root=_ROOT_A,
            )

    def test_same_value_and_address_remain_distinct_for_distinct_producers(
        self,
    ) -> None:
        from lawvm.core.timeline_occurrence import TimelineMapWorkspace

        first = self._operation_producer(_ROOT_A, coordinate=0)
        second = self._operation_producer(_ROOT_B, coordinate=1)
        workspace = TimelineMapWorkspace(legacy_input_account_root=_ROOT_A)
        workspace.declare_producer_population(
            self._population(operation=(first, second))
        )
        address = LegalAddress(path=(("section", "1"),))
        version = self._version()
        for coordinate, root in ((0, _ROOT_A), (1, _ROOT_B)):
            workspace.land_operation_primary(
                address=address,
                version=version,
                occurrence_coordinate=coordinate,
                candidate_occurrence_root=root,
                operation_occurrence_root=root,
                execution_terminal_receipt_root=root,
            )
        bundle = workspace.finish()
        assert bundle.timelines[address].versions == (version, version)
        rows = bundle.produced_version_population.rows
        assert len({row.output_key.key_root for row in rows}) == 2
        assert len(bundle.join_populations.reconciliation_receipts) == 2

    def test_malformed_base_refuses_before_slot_or_map_mutation(self) -> None:
        from dataclasses import replace as dc_replace

        from lawvm.core.timeline_occurrence import TimelineMapWorkspace

        producer = self._base_producer(_ROOT_A)
        workspace = TimelineMapWorkspace()
        workspace.declare_producer_population(self._population(base=(producer,)))
        malformed = dc_replace(self._version(), content_hash=_ROOT_B)
        with pytest.raises(ValueError, match="content_hash does not match"):
            workspace.seed_base_structural_version(
                address=LegalAddress(path=(("section", "1"),)),
                version=malformed,
                producer=producer,
            )
        assert dict(workspace.read_timelines()) == {}
        bundle = workspace.finish()
        assert bundle.produced_version_population.row_count == 0
        assert bundle.join_populations.production_joins[0].output_count == 0

    def test_base_producer_refuses_projection_incongruent_lane_string(self) -> None:
        from lawvm.core.timeline_occurrence import BaseVersionProducer

        class ComparisonEqualLane(str):
            def __eq__(self, other: object) -> bool:
                return other == "structural"

            __hash__ = str.__hash__

        lane = ComparisonEqualLane("alternate")
        assert lane == "structural"
        with pytest.raises(TypeError, match="seed_kind must be an exact str"):
            BaseVersionProducer(
                input_occurrence_ref=TimelineInputOccurrenceRef(
                    input_account_root=_ROOT_A,
                    population_kind=TimelineInputPopulationKind.OPERATION_ROW,
                    occurrence_coordinate=0,
                ),
                base_occurrence_root=_ROOT_A,
                terminal_receipt_root=_ROOT_A,
                seed_kind=cast(Any, lane),
            )

    def test_enrichment_admission_compares_complete_canonical_content(self) -> None:
        from dataclasses import replace as dc_replace

        from lawvm.core.ir import IRNode, IRNodeKind, ProvisionVersion
        from lawvm.core.ir_helpers import irnode_content_hash
        from lawvm.core.timeline_occurrence import (
            TimelineMapWorkspace,
            _enrichment_changed_fields,
        )

        def version_with_flag(flag: bool | int) -> ProvisionVersion:
            content = IRNode(
                kind=IRNodeKind.SECTION,
                label="1",
                text="same text",
                attrs={"flag": flag},
            )
            return ProvisionVersion(
                effective="1990-01-01",
                enacted="1990-01-01",
                content=content,
                content_hash=irnode_content_hash(content),
            )

        stored = version_with_flag(True)
        supplied_before = version_with_flag(1)
        supplied_after = dc_replace(supplied_before, expires="2000-01-01")
        assert stored == supplied_before

        base = self._base_producer(_ROOT_A)
        event = self._temporal_producer(_ROOT_B)
        address = LegalAddress(path=(("section", "1"),))
        workspace = TimelineMapWorkspace()
        workspace.declare_producer_population(
            self._population(base=(base,), temporal_event=(event,))
        )
        workspace.seed_base_structural_version(
            address=address,
            version=stored,
            producer=base,
        )
        with pytest.raises(
            ValueError,
            match="exact current slot version under canonical projection",
        ):
            workspace.enrich_landed_version(
                address=address,
                occurrence_handle=0,
                before_version=supplied_before,
                after_version=supplied_after,
                temporal_event_producer=event,
                creator_producer_root=base.producer_root,
            )
        with pytest.raises(
            ValueError,
            match="outside expires/variant_kind",
        ):
            _enrichment_changed_fields(stored, supplied_after)

        bundle = workspace.finish()
        retained = bundle.timelines[address].versions[0]
        assert retained.content is not None
        assert retained.content.attrs["flag"] is True
        assert bundle.join_populations.enrichment_joins == ()

    def test_version_index_join_uses_derived_roots_without_generated_equality(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        from dataclasses import replace as dc_replace

        from lawvm.core.ir import IRNode, IRNodeKind, ProvisionVersion
        from lawvm.core.ir_helpers import irnode_content_hash
        from lawvm.core.timeline_occurrence import (
            _indexed_version_joins_enrichment_chain,
        )

        indexed = self._version()
        same_root = dc_replace(indexed)
        different_content = IRNode(
            kind=IRNodeKind.SECTION,
            label="1",
            text="different",
        )
        different_root = dc_replace(
            indexed,
            content=different_content,
            content_hash=irnode_content_hash(different_content),
        )

        def replacement_equality(
            _left: ProvisionVersion,
            _right: object,
        ) -> bool:
            raise AssertionError("ProvisionVersion.__eq__ must not be traversed")

        monkeypatch.setattr(ProvisionVersion, "__eq__", replacement_equality)
        assert _indexed_version_joins_enrichment_chain(
            indexed,
            (same_root,),
            (),
        )
        assert not _indexed_version_joins_enrichment_chain(
            different_root,
            (same_root,),
            (),
        )

    def test_enrichment_refuses_wrong_creator_and_stale_current_preimage(
        self,
    ) -> None:
        from dataclasses import replace as dc_replace

        from lawvm.core.timeline_occurrence import TimelineMapWorkspace

        base = self._base_producer(_ROOT_A)
        event = self._temporal_producer(_ROOT_B)
        address = LegalAddress(path=(("section", "1"),))
        version = self._version()
        after = dc_replace(version, expires="2000-01-01")
        workspace = TimelineMapWorkspace()
        workspace.declare_producer_population(
            self._population(base=(base,), temporal_event=(event,))
        )
        workspace.seed_base_structural_version(
            address=address,
            version=version,
            producer=base,
        )
        unchanged = workspace.read_timelines()
        with pytest.raises(ValueError, match="creator root"):
            workspace.enrich_landed_version(
                address=address,
                occurrence_handle=0,
                before_version=version,
                after_version=after,
                temporal_event_producer=event,
                creator_producer_root=_ROOT_B,
            )
        assert workspace.read_timelines() == unchanged
        with pytest.raises(ValueError, match="address does not match"):
            workspace.enrich_landed_version(
                address=LegalAddress(path=(("section", "2"),)),
                occurrence_handle=0,
                before_version=version,
                after_version=after,
                temporal_event_producer=event,
                creator_producer_root=base.producer_root,
            )
        assert workspace.read_timelines() == unchanged
        stale = dc_replace(version, effective="1991-01-01")
        with pytest.raises(ValueError, match="exact current slot version"):
            workspace.enrich_landed_version(
                address=address,
                occurrence_handle=0,
                before_version=stale,
                after_version=dc_replace(stale, expires="2000-01-01"),
                temporal_event_producer=event,
                creator_producer_root=base.producer_root,
            )
        assert workspace.read_timelines() == unchanged
        bundle = workspace.finish()
        assert bundle.join_populations.enrichment_joins == ()
        assert bundle.produced_version_population.rows[0].final_version == version

    def test_retained_output_carriers_have_no_handle_field(self) -> None:
        from dataclasses import fields, is_dataclass

        from lawvm.core.timeline_occurrence import TimelineMapWorkspace

        producer = self._base_producer(_ROOT_A)
        workspace = TimelineMapWorkspace()
        workspace.declare_producer_population(self._population(base=(producer,)))
        workspace.seed_base_structural_version(
            address=LegalAddress(path=(("section", "1"),)),
            version=self._version(),
            producer=producer,
        )
        bundle = workspace.finish()

        def _assert_no_handle_field(value) -> None:
            if is_dataclass(value) and not isinstance(value, type):
                for carrier_field in fields(value):
                    assert "handle" not in carrier_field.name
                    _assert_no_handle_field(getattr(value, carrier_field.name))
            elif isinstance(value, tuple):
                for member in value:
                    _assert_no_handle_field(member)
            elif isinstance(value, Mapping):
                for key, member in value.items():
                    _assert_no_handle_field(key)
                    _assert_no_handle_field(member)

        _assert_no_handle_field(bundle)

    def test_private_handle_start_does_not_move_any_output_account_root(self) -> None:
        from lawvm.core.timeline_occurrence import TimelineMapWorkspace

        producer = self._base_producer(_ROOT_A)
        population = self._population(base=(producer,))
        address = LegalAddress(path=(("section", "1"),))
        version = self._version()

        def _finish_with_handle_start(handle_start: int):
            workspace = TimelineMapWorkspace()
            workspace.declare_producer_population(population)
            workspace._state.next_handle = handle_start
            workspace.seed_base_structural_version(
                address=address,
                version=version,
                producer=producer,
            )
            return workspace.finish()

        first = _finish_with_handle_start(0)
        shifted = _finish_with_handle_start(41)
        assert first.timelines == shifted.timelines
        assert (
            first.produced_version_population.population_root
            == shifted.produced_version_population.population_root
        )
        assert (
            first.join_populations.production_join_population_root
            == shifted.join_populations.production_join_population_root
        )
        assert (
            first.join_populations.reconciliation_receipt_population_root
            == shifted.join_populations.reconciliation_receipt_population_root
        )
        first_receipt = first.join_populations.reconciliation_receipts[0]
        shifted_receipt = shifted.join_populations.reconciliation_receipts[0]
        assert first_receipt.map_occurrence == shifted_receipt.map_occurrence
        assert first_receipt.receipt_root == shifted_receipt.receipt_root

    def test_final_version_identity_excludes_legacy_operation_enumeration(
        self,
    ) -> None:
        from dataclasses import replace as dc_replace

        from lawvm.core.ir import ProvisionWriteOrigin
        from lawvm.core.semantic_types import StructuralAction
        from lawvm.core.timeline_occurrence import (
            TimelineMapWorkspace,
            _finalized_map_root,
        )

        producer = self._operation_producer(_ROOT_A)
        population = self._population(operation=(producer,))
        address = LegalAddress(path=(("section", "1"),))
        version = self._version()

        def _finish(*, sequence: int, op_id: str):
            enumerated_version = dc_replace(
                version,
                operation_sequence=sequence,
                replay_origin=ProvisionWriteOrigin(
                    op_id=op_id,
                    action=StructuralAction.REPLACE,
                    original_target=address,
                    landed_target=address,
                    resolved_effective=version.effective,
                ),
            )
            workspace = TimelineMapWorkspace(legacy_input_account_root=_ROOT_A)
            workspace.declare_producer_population(population)
            workspace.land_operation_primary(
                address=address,
                version=enumerated_version,
                occurrence_coordinate=0,
                candidate_occurrence_root=_ROOT_A,
                operation_occurrence_root=_ROOT_A,
                execution_terminal_receipt_root=_ROOT_A,
            )
            return workspace.finish()

        first = _finish(sequence=1, op_id="batch:1")
        renumbered = _finish(sequence=99, op_id="batch:99")
        (first_row,) = first.produced_version_population.rows
        (renumbered_row,) = renumbered.produced_version_population.rows
        (first_receipt,) = first.join_populations.reconciliation_receipts
        (renumbered_receipt,) = (
            renumbered.join_populations.reconciliation_receipts
        )
        (first_version,) = first.timelines[address].versions
        (renumbered_version,) = renumbered.timelines[address].versions

        assert first_version.operation_sequence == 1
        assert renumbered_version.operation_sequence == 99
        assert first_version.replay_origin is not None
        assert renumbered_version.replay_origin is not None
        assert first_version.replay_origin.op_id == "batch:1"
        assert renumbered_version.replay_origin.op_id == "batch:99"
        assert first_row.output_key == renumbered_row.output_key
        assert first_row.row_identity == renumbered_row.row_identity
        assert first_row.row_root == renumbered_row.row_root
        assert (
            first.produced_version_population.population_root
            == renumbered.produced_version_population.population_root
        )
        assert first.join_populations == renumbered.join_populations
        assert first_receipt == renumbered_receipt
        assert _finalized_map_root(first.timelines) == _finalized_map_root(
            renumbered.timelines
        )

    def test_output_account_roots_do_not_commit_workspace_allocation_order(
        self,
    ) -> None:
        from lawvm.core.timeline_occurrence import TimelineMapWorkspace

        first_producer = self._operation_producer(_ROOT_A, coordinate=0)
        second_producer = self._operation_producer(_ROOT_B, coordinate=1)
        population = self._population(
            operation=(first_producer, second_producer)
        )
        first_address = LegalAddress(path=(("section", "1"),))
        second_address = LegalAddress(path=(("section", "2"),))
        version = self._version()
        landings = {
            0: (first_address, _ROOT_A),
            1: (second_address, _ROOT_B),
        }

        def _finish(order: tuple[int, int]):
            workspace = TimelineMapWorkspace(legacy_input_account_root=_ROOT_A)
            workspace.declare_producer_population(population)
            for coordinate in order:
                address, root = landings[coordinate]
                workspace.land_operation_primary(
                    address=address,
                    version=version,
                    occurrence_coordinate=coordinate,
                    candidate_occurrence_root=root,
                    operation_occurrence_root=root,
                    execution_terminal_receipt_root=root,
                )
            return workspace.finish()

        forward = _finish((0, 1))
        reverse = _finish((1, 0))
        assert forward == reverse
        assert tuple(
            row.row_root for row in forward.produced_version_population.rows
        ) == tuple(
            sorted(
                row.row_root
                for row in forward.produced_version_population.rows
            )
        )
        assert tuple(
            row.population_coordinate
            for row in forward.produced_version_population.rows
        ) == tuple(range(forward.produced_version_population.row_count))
        assert tuple(
            join.join_root for join in forward.join_populations.production_joins
        ) == tuple(
            sorted(
                join.join_root
                for join in forward.join_populations.production_joins
            )
        )
        assert tuple(
            receipt.receipt_root
            for receipt in forward.join_populations.reconciliation_receipts
        ) == tuple(
            sorted(
                receipt.receipt_root
                for receipt in forward.join_populations.reconciliation_receipts
            )
        )

    def test_rebound_subject_constructor_is_not_traversed(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        import lawvm.core.timeline_occurrence as occurrence_module
        from lawvm.core.timeline_occurrence import (
            BaseVersionProducer,
            OperationVersionProducer,
            TemporalEventVersionProducer,
            TimelineMapWorkspace,
            TimelineOperationPrimaryOutputSubject,
            TimelineProducedVersionOutputRole,
            TimelineProducedVersionOutputSubject,
        )

        producer = self._operation_producer(_ROOT_A)
        address = LegalAddress(path=(("section", "1"),))
        constructor_calls = 0

        def _rebound_constructor(
            *,
            output_role: TimelineProducedVersionOutputRole,
            address: LegalAddress,
            producer: BaseVersionProducer
            | OperationVersionProducer
            | TemporalEventVersionProducer,
        ) -> TimelineProducedVersionOutputSubject:
            nonlocal constructor_calls
            constructor_calls += 1
            del output_role
            if type(producer) is not OperationVersionProducer:
                raise AssertionError("test requires an operation producer")
            return TimelineOperationPrimaryOutputSubject(
                address=address,
                operation_occurrence_root=producer.operation_occurrence_root,
                execution_terminal_receipt_root=(
                    producer.execution_terminal_receipt_root
                ),
                candidate_occurrence_root=producer.candidate_occurrence_root,
            )

        monkeypatch.setattr(
            occurrence_module,
            "_closed_output_subject_for_producer",
            _rebound_constructor,
        )
        workspace = TimelineMapWorkspace(legacy_input_account_root=_ROOT_A)
        workspace.declare_producer_population(
            self._population(operation=(producer,))
        )
        workspace.land_payload_descendant(
            address=address,
            version=self._version(),
            occurrence_coordinate=0,
            candidate_occurrence_root=_ROOT_A,
            operation_occurrence_root=_ROOT_A,
            execution_terminal_receipt_root=_ROOT_A,
        )
        assert constructor_calls == 0
        assert address in workspace.read_timelines()
        bundle = workspace.finish()
        assert bundle.produced_version_population.row_count == 1

    def test_rebound_validator_helper_and_constructor_are_not_traversed(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        import lawvm.core.timeline_occurrence as occurrence_module
        from lawvm.core.timeline_occurrence import (
            BaseVersionProducer,
            OperationVersionProducer,
            TemporalEventVersionProducer,
            TimelineMapWorkspace,
            TimelineOperationPrimaryOutputSubject,
            TimelineProducedVersionOutputRole,
            TimelineProducedVersionOutputSubject,
        )

        producer = self._operation_producer(_ROOT_A)
        address = LegalAddress(path=(("section", "1"),))
        constructor_calls = 0
        validator_calls = 0

        def _rebound_constructor(
            *,
            output_role: TimelineProducedVersionOutputRole,
            address: LegalAddress,
            producer: BaseVersionProducer
            | OperationVersionProducer
            | TemporalEventVersionProducer,
        ) -> TimelineProducedVersionOutputSubject:
            nonlocal constructor_calls
            constructor_calls += 1
            del output_role
            if type(producer) is not OperationVersionProducer:
                raise AssertionError("test requires an operation producer")
            return TimelineOperationPrimaryOutputSubject(
                address=address,
                operation_occurrence_root=producer.operation_occurrence_root,
                execution_terminal_receipt_root=(
                    producer.execution_terminal_receipt_root
                ),
                candidate_occurrence_root=producer.candidate_occurrence_root,
            )

        def _rebound_validation_helper(**_kwargs: Any) -> None:
            nonlocal validator_calls
            validator_calls += 1
            return None

        monkeypatch.setattr(
            occurrence_module,
            "_closed_output_subject_for_producer",
            _rebound_constructor,
        )
        monkeypatch.setattr(
            occurrence_module,
            "_validate_output_subject_for_producer_with_types",
            _rebound_validation_helper,
        )
        workspace = TimelineMapWorkspace(legacy_input_account_root=_ROOT_A)
        workspace.declare_producer_population(
            self._population(operation=(producer,))
        )
        workspace.land_payload_descendant(
            address=address,
            version=self._version(),
            occurrence_coordinate=0,
            candidate_occurrence_root=_ROOT_A,
            operation_occurrence_root=_ROOT_A,
            execution_terminal_receipt_root=_ROOT_A,
        )
        assert constructor_calls == 0
        assert validator_calls == 0
        assert address in workspace.read_timelines()
        bundle = workspace.finish()
        assert bundle.produced_version_population.row_count == 1

    def test_rebound_outer_validator_and_constructor_are_not_traversed(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        import lawvm.core.timeline_occurrence as occurrence_module
        from lawvm.core.timeline_occurrence import (
            BaseVersionProducer,
            OperationVersionProducer,
            TemporalEventVersionProducer,
            TimelineMapWorkspace,
            TimelineOperationPrimaryOutputSubject,
            TimelineProducedVersionOutputRole,
            TimelineProducedVersionOutputSubject,
        )

        producer = self._operation_producer(_ROOT_A)
        address = LegalAddress(path=(("section", "1"),))
        constructor_calls = 0
        validator_calls = 0

        def _rebound_constructor(
            *,
            output_role: TimelineProducedVersionOutputRole,
            address: LegalAddress,
            producer: BaseVersionProducer
            | OperationVersionProducer
            | TemporalEventVersionProducer,
        ) -> TimelineProducedVersionOutputSubject:
            nonlocal constructor_calls
            constructor_calls += 1
            del output_role
            if type(producer) is not OperationVersionProducer:
                raise AssertionError("test requires an operation producer")
            return TimelineOperationPrimaryOutputSubject(
                address=address,
                operation_occurrence_root=producer.operation_occurrence_root,
                execution_terminal_receipt_root=(
                    producer.execution_terminal_receipt_root
                ),
                candidate_occurrence_root=producer.candidate_occurrence_root,
            )

        def _rebound_outer_validator(**_kwargs: Any) -> None:
            nonlocal validator_calls
            validator_calls += 1
            return None

        monkeypatch.setattr(
            occurrence_module,
            "_closed_output_subject_for_producer",
            _rebound_constructor,
        )
        monkeypatch.setattr(
            occurrence_module,
            "_validate_output_subject_for_producer",
            _rebound_outer_validator,
        )
        workspace = TimelineMapWorkspace(legacy_input_account_root=_ROOT_A)
        workspace.declare_producer_population(
            self._population(operation=(producer,))
        )
        workspace.land_payload_descendant(
            address=address,
            version=self._version(),
            occurrence_coordinate=0,
            candidate_occurrence_root=_ROOT_A,
            operation_occurrence_root=_ROOT_A,
            execution_terminal_receipt_root=_ROOT_A,
        )
        assert constructor_calls == 0
        assert validator_calls == 0
        assert address in workspace.read_timelines()
        bundle = workspace.finish()
        assert bundle.produced_version_population.row_count == 1

    def test_output_identity_refuses_bool_ordinal_address_witness(self) -> None:
        from lawvm.core.timeline_occurrence import (
            TimelineProducedVersionOutputRole,
            TimelineProducedVersionRow,
            _closed_output_subject_for_producer,
            _compute_output_key,
            _compute_row_identity,
            _compute_row_root,
            _validate_output_key_against_row_fields,
        )

        integer_address = LegalAddress(
            path=(("section", "1"),),
            ordinals=((0, 1),),
        )
        bool_address = LegalAddress(
            path=(("section", "1"),),
            ordinals=((0, True),),
        )
        producer = self._base_producer(_ROOT_A)
        version = self._version()
        role = TimelineProducedVersionOutputRole.BASE_STRUCTURAL_SEED
        subject = _closed_output_subject_for_producer(
            output_role=role,
            address=integer_address,
            producer=producer,
        )
        output_key = _compute_output_key(
            producer=producer,
            output_role=role,
            output_subject=subject,
            address=integer_address,
            final_version=version,
        )
        row_identity = _compute_row_identity(output_key=output_key)

        with pytest.raises(TypeError, match="ordinal must be an exact int"):
            _validate_output_key_against_row_fields(
                output_key=output_key,
                producer=producer,
                output_role=role,
                output_subject=subject,
                address=bool_address,
                final_version=version,
            )
        with pytest.raises(TypeError, match="ordinal must be an exact int"):
            _compute_row_root(
                row_identity=row_identity,
                output_key=output_key,
                producer=producer,
                output_role=role,
                output_subject=subject,
                address=bool_address,
                initial_version=version,
                final_version=version,
                enrichment_chain_root=None,
            )
        with pytest.raises(TypeError, match="ordinal must be an exact int"):
            TimelineProducedVersionRow(
                producer=producer,
                output_role=role,
                output_subject=subject,
                output_key=output_key,
                address=bool_address,
                initial_version=version,
                final_version=version,
                row_identity=row_identity,
                row_root=_ROOT_A,
                population_coordinate=0,
            )

    def test_final_version_identity_refuses_nested_scalar_species(self) -> None:
        from lawvm.core.ir import (
            OperationSource,
            ProvisionWriteOrigin,
            ScopePredicate,
        )
        from lawvm.core.semantic_types import StructuralAction
        from lawvm.core.timeline_occurrence import _provision_version_root

        class TextSubtype(str):
            pass

        bool_address = LegalAddress(
            path=(("section", "1"),),
            ordinals=((0, True),),
        )
        bool_origin = ProvisionWriteOrigin(
            op_id="origin:boolean-ordinal",
            action=StructuralAction.REPLACE,
            original_target=bool_address,
            landed_target=bool_address,
        )
        with pytest.raises(TypeError, match="ordinal must be an exact int"):
            _provision_version_root(
                replace(self._version(), replay_origin=bool_origin)
            )

        with pytest.raises(TypeError, match="OperationSource.statute_id"):
            _provision_version_root(
                replace(
                    self._version(),
                    source=OperationSource(
                        statute_id=TextSubtype("test/source-subtype")
                    ),
                )
            )
        with pytest.raises(TypeError, match="applicability dimension"):
            _provision_version_root(
                replace(
                    self._version(),
                    applicability=(
                        ScopePredicate(
                            dimension=TextSubtype("territory"),
                            includes=frozenset({"FI"}),
                        ),
                    ),
                )
            )
        with pytest.raises(TypeError, match="variant_kind must be an exact str"):
            _provision_version_root(
                replace(
                    self._version(),
                    variant_kind=cast(Any, TextSubtype("permanent")),
                )
            )
        with pytest.raises(
            TypeError,
            match="snapshot_ownership must be an exact str",
        ):
            _provision_version_root(
                replace(
                    self._version(),
                    snapshot_ownership=TextSubtype("unresolved"),
                )
            )

    def test_final_version_identity_uses_captured_replay_address_projector(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        import lawvm.core.timeline_occurrence as occurrence_module
        from lawvm.core.ir import ProvisionWriteOrigin
        from lawvm.core.semantic_types import StructuralAction
        from lawvm.core.timeline_addresses import legal_address_identity_token
        from lawvm.core.timeline_occurrence import _provision_version_root

        address = LegalAddress(
            path=(("section", "1"),),
            ordinals=((0, 2),),
        )
        origin = ProvisionWriteOrigin(
            op_id="origin:captured-address-projector",
            action=StructuralAction.REPLACE,
            original_target=address,
            landed_target=address,
        )
        version = replace(self._version(), replay_origin=origin)
        baseline = _provision_version_root(version)
        baseline_token = legal_address_identity_token(address)

        monkeypatch.setattr(
            LegalAddress,
            "__str__",
            lambda _address: "replacement-address-rendering",
        )
        assert legal_address_identity_token(address) == baseline_token
        assert _provision_version_root(version) == baseline

        def replacement_projection(_address: LegalAddress | None):
            raise AssertionError(
                "replacement address projection must not be traversed"
            )

        monkeypatch.setattr(
            occurrence_module,
            "_address_structural_identity",
            replacement_projection,
        )
        assert _provision_version_root(version) == baseline

    def test_output_identity_uses_captured_address_projector(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        import lawvm.core.ir_helpers as ir_helpers_module
        import lawvm.core.promotion_chain_carriers.execution_subject as subject_module
        from lawvm.core.ir import IRNode
        from lawvm.core.timeline_occurrence import (
            TimelineProducedVersionOutputRole,
            TimelineProducedVersionRow,
            _closed_output_subject_for_producer,
            _compute_output_key,
            _compute_row_identity,
            _compute_row_root,
        )

        producer = self._base_producer(_ROOT_A)
        address = LegalAddress(path=(("section", "1"),))
        version = self._version()
        role = TimelineProducedVersionOutputRole.BASE_STRUCTURAL_SEED

        def build_row() -> TimelineProducedVersionRow:
            subject = _closed_output_subject_for_producer(
                output_role=role,
                address=address,
                producer=producer,
            )
            output_key = _compute_output_key(
                producer=producer,
                output_role=role,
                output_subject=subject,
                address=address,
                final_version=version,
            )
            row_identity = _compute_row_identity(output_key=output_key)
            return TimelineProducedVersionRow(
                producer=producer,
                output_role=role,
                output_subject=subject,
                output_key=output_key,
                address=address,
                initial_version=version,
                final_version=version,
                row_identity=row_identity,
                row_root=_compute_row_root(
                    row_identity=row_identity,
                    output_key=output_key,
                    producer=producer,
                    output_role=role,
                    output_subject=subject,
                    address=address,
                    initial_version=version,
                    final_version=version,
                    enrichment_chain_root=None,
                ),
                population_coordinate=0,
            )

        baseline = build_row()

        def replacement_address_projection(_address: LegalAddress | None) -> None:
            raise AssertionError("the replacement projector must not be traversed")

        def replacement_irnode_to_text(_node: IRNode) -> str:
            raise AssertionError("the replacement text helper must not be traversed")

        monkeypatch.setattr(
            subject_module,
            "closed_address_projection",
            replacement_address_projection,
        )
        monkeypatch.setattr(
            ir_helpers_module,
            "irnode_to_text",
            replacement_irnode_to_text,
        )
        recomputed = build_row()
        assert recomputed.output_subject.identity_root == (
            baseline.output_subject.identity_root
        )
        assert recomputed.output_key.key_root == baseline.output_key.key_root
        assert recomputed.row_identity == baseline.row_identity
        assert recomputed.row_root == baseline.row_root

    def test_foreign_root_output_key_wrapper_is_closed_and_cross_checked(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        import lawvm.core.timeline_occurrence as occurrence_module
        from lawvm.core.timeline_occurrence import (
            OutputKey,
            TimelineMapWorkspace,
            TimelineProducedVersionOutputRole,
            _TimelineProducedRowDraft,
            _compute_output_key,
        )

        producer = self._operation_producer(_ROOT_A)
        address = LegalAddress(path=(("section", "1"),))
        version = self._version()

        def foreign_root_key(**kwargs: Any) -> OutputKey:
            return replace(
                _compute_output_key(**kwargs),
                producer_root=_ROOT_B,
            )

        def delegating_draft(**kwargs: Any) -> _TimelineProducedRowDraft:
            return _TimelineProducedRowDraft(
                **kwargs,
                _compute_key=occurrence_module._compute_output_key,
            )

        monkeypatch.setattr(
            occurrence_module,
            "_compute_output_key",
            foreign_root_key,
        )
        monkeypatch.setattr(
            occurrence_module,
            "_TimelineProducedRowDraft",
            delegating_draft,
        )
        poisoned_workspace = TimelineMapWorkspace(
            legacy_input_account_root=_ROOT_A
        )
        poisoned_workspace.declare_producer_population(
            self._population(operation=(producer,))
        )
        with pytest.raises(
            ValueError,
            match="producer_root does not match row producer",
        ):
            poisoned_workspace.land_payload_descendant(
                address=address,
                version=version,
                occurrence_coordinate=0,
                candidate_occurrence_root=_ROOT_A,
                operation_occurrence_root=_ROOT_A,
                execution_terminal_receipt_root=_ROOT_A,
            )
        assert poisoned_workspace.read_timelines() == {}
        assert (
            poisoned_workspace.finish().produced_version_population.row_count
            == 0
        )

        # Restoring only the captured draft class leaves the module-global
        # key wrapper rebound.  Definition-time capture keeps the ordinary
        # land-to-finish path on the original computation.
        monkeypatch.setattr(
            occurrence_module,
            "_TimelineProducedRowDraft",
            _TimelineProducedRowDraft,
        )
        workspace = TimelineMapWorkspace(legacy_input_account_root=_ROOT_A)
        workspace.declare_producer_population(
            self._population(operation=(producer,))
        )
        workspace.land_payload_descendant(
            address=address,
            version=version,
            occurrence_coordinate=0,
            candidate_occurrence_root=_ROOT_A,
            operation_occurrence_root=_ROOT_A,
            execution_terminal_receipt_root=_ROOT_A,
        )
        bundle = workspace.finish()
        row, = bundle.produced_version_population.rows
        assert row.output_key.producer_root == row.producer.producer_root
        assert row.output_key.output_role is row.output_role
        assert row.output_key.output_subject_identity_root == (
            row.output_subject.identity_root
        )
        assert row.output_key.address == row.address

        mismatched_keys = (
            replace(row.output_key, producer_root=_ROOT_B),
            replace(
                row.output_key,
                output_role=TimelineProducedVersionOutputRole.RENUMBER_SOURCE,
            ),
            replace(row.output_key, output_subject_identity_root=_ROOT_B),
            replace(
                row.output_key,
                address=LegalAddress(path=(("section", "2"),)),
            ),
            replace(row.output_key, final_version_root=_ROOT_B),
        )
        for mismatched_key in mismatched_keys:
            with pytest.raises(ValueError, match="output_key .* does not match"):
                replace(row, output_key=mismatched_key)

    def test_workspace_runtime_seal_blocks_install_slot_override_witness(
        self,
    ) -> None:
        from lawvm.core.timeline_occurrence import TimelineMapWorkspace

        def _raising_install_slot(*_args: object, **_kwargs: object) -> None:
            raise AssertionError("an override must never reach a landing")

        with pytest.raises(TypeError, match="runtime-sealed"):
            type(
                "StatefulTimelineMapWorkspace",
                (cast(Any, TimelineMapWorkspace),),
                {"_install_slot": _raising_install_slot},
            )
        assert getattr(TimelineMapWorkspace, "__final__", False) is True
        assert not hasattr(TimelineMapWorkspace, "_install_slot")

    def test_rebinding_role_class_cannot_widen_subject_admission(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        import lawvm.core.timeline_occurrence as occurrence_module
        from lawvm.core.timeline_occurrence import (
            TimelineMapWorkspace,
            TimelineOperationPrimaryOutputSubject,
        )

        producer = self._operation_producer(_ROOT_A)
        monkeypatch.setattr(
            occurrence_module,
            "TimelinePayloadDescendantOutputSubject",
            TimelineOperationPrimaryOutputSubject,
        )
        workspace = TimelineMapWorkspace(legacy_input_account_root=_ROOT_A)
        workspace.declare_producer_population(
            self._population(operation=(producer,))
        )
        with pytest.raises(TypeError, match="exact type does not match"):
            workspace.land_payload_descendant(
                address=LegalAddress(path=(("section", "1"),)),
                version=self._version(),
                occurrence_coordinate=0,
                candidate_occurrence_root=_ROOT_A,
                operation_occurrence_root=_ROOT_A,
                execution_terminal_receipt_root=_ROOT_A,
            )
        assert workspace.read_timelines() == {}

    def test_receipt_and_complete_account_roots_recompute_intrinsically(
        self,
    ) -> None:
        from lawvm.core.timeline_occurrence import (
            FinalOutputOccurrence,
            TIMELINE_COMPLETE_VERSION_INDEX_SCHEMA_V2,
            TimelineFinalVersionIdentityResidualCode,
            TimelineVersionIndexFinalization,
            _compute_output_key,
            _provision_version_root,
        )
        from lawvm.core.ir import IRNode, IRNodeKind, ProvisionVersion
        from lawvm.core.ir_helpers import irnode_content_hash
        from lawvm.substrate.canonical_json import semantic_hash

        *_, finalization = _timeline_carrier_samples()
        assert type(finalization) is TimelineVersionIndexFinalization
        ledger = finalization.produced_version_ledger
        joins = finalization.join_populations
        rows_by_identity = {row.row_identity: row for row in ledger.rows}
        for receipt in joins.reconciliation_receipts:
            row = rows_by_identity[receipt.produced_row_identity]
            recomputed_key = _compute_output_key(
                producer=row.producer,
                output_role=row.output_role,
                output_subject=row.output_subject,
                address=row.address,
                final_version=row.final_version,
            )
            assert recomputed_key == row.output_key
            occurrence = FinalOutputOccurrence(
                address=row.address,
                output_key=recomputed_key,
                final_version_root=recomputed_key.final_version_root,
            )
            assert occurrence.occurrence_root == receipt.map_occurrence.occurrence_root
            assert receipt.receipt_root == semantic_hash(
                {
                    "schema": "timeline.version_reconciliation_receipt.internal.v3",
                    "map_occurrence_root": occurrence.occurrence_root,
                    "produced_row_identity": row.row_identity,
                    "produced_row_root": row.row_root,
                }
            )
        assert joins.reconciliation_receipt_population_root == semantic_hash(
            {
                "schema": (
                    "timeline.version_reconciliation_receipt.internal.v3.population"
                ),
                "receipt_roots": sorted(
                    receipt.receipt_root
                    for receipt in joins.reconciliation_receipts
                ),
            }
        )

        account = finalization.complete_index_account
        assert account.schema == TIMELINE_COMPLETE_VERSION_INDEX_SCHEMA_V2
        account_body = {
            "schema": account.schema,
            "complete_history_input_root": account.complete_history_input_root,
            "legacy_input_account_root": (
                account.legacy_index_account.input_account_root
            ),
            "finalized_map_root": account.finalized_map_root,
            "base_receipts": [r._canonical_body() for r in account.base_receipts],
            "operation_receipts": [
                r._canonical_body() for r in account.operation_receipts
            ],
            "event_receipts": [r._canonical_body() for r in account.event_receipts],
            "migration_receipts": [
                r._canonical_body() for r in account.migration_receipts
            ],
            "contribution_receipts": [
                r._canonical_body() for r in account.contribution_receipts
            ],
            "legacy_index_projection_root": account.legacy_index_projection_root,
            "produced_version_population_root": (
                account.produced_version_population_root
            ),
            "production_join_population_root": (
                account.production_join_population_root
            ),
            "enrichment_join_population_root": (
                account.enrichment_join_population_root
            ),
            "reconciliation_receipt_population_root": (
                account.reconciliation_receipt_population_root
            ),
            "base_receipt_population_root": account.base_receipt_population_root,
            "operation_receipt_population_root": (
                account.operation_receipt_population_root
            ),
            "event_receipt_population_root": account.event_receipt_population_root,
            "migration_receipt_population_root": (
                account.migration_receipt_population_root
            ),
            "contribution_receipt_population_root": (
                account.contribution_receipt_population_root
            ),
        }
        assert account.reconciliation_receipt_population_root == (
            joins.reconciliation_receipt_population_root
        )
        assert _complete_index_root(account) == semantic_hash(account_body)
        residual, = account.final_version_identity_residuals
        assert (
            residual.code
            is TimelineFinalVersionIdentityResidualCode.TEXT_ONLY_CONTENT_ROOT
        )
        assert residual.program_owner == "legal_state_value_program.incumbent_roots"
        assert residual.projection_field == "content_root"
        assert residual.omitted_dimensions == ("attrs", "structure")
        with pytest.raises(
            ValueError,
            match="must retain the incumbent final-version content-root residual",
        ):
            replace(account, final_version_identity_residuals=())

        boolean_content = IRNode(
            kind=IRNodeKind.SECTION,
            label="1",
            text="same text",
            attrs={"flag": True},
        )
        integer_content = IRNode(
            kind=IRNodeKind.SECTION,
            label="1",
            text="same text",
            attrs={"flag": 1},
        )
        boolean_version = ProvisionVersion(
            effective="1990-01-01",
            content=boolean_content,
            content_hash=irnode_content_hash(boolean_content),
        )
        integer_version = ProvisionVersion(
            effective="1990-01-01",
            content=integer_content,
            content_hash=irnode_content_hash(integer_content),
        )
        assert _provision_version_root(boolean_version) == _provision_version_root(
            integer_version
        )


def test_base_seed_projection_replacement_is_not_traversed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.core.timeline as timeline_module
    import lawvm.core.timeline_occurrence as occurrence_module
    from lawvm.core.ir import IRNode, IRStatute
    from lawvm.core.semantic_types import IRNodeKind
    from lawvm.core.timeline import compile_timelines_ex
    from lawvm.substrate.canonical_json import JsonValue

    base = IRStatute(
        statute_id="test/captured-base-seed-projection",
        title="Captured base seed projection",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(kind=IRNodeKind.SECTION, label="1", text="retained"),
            ),
        ),
    )
    baseline = compile_timelines_ex(base, [])
    assert baseline.complete_version_index_account is not None
    original = occurrence_module._timeline_base_seed_identity_projection
    replacement_calls = 0

    def changed_address_role(
        address: LegalAddress,
        *,
        content_root: str,
        facet: str | None = None,
    ) -> JsonValue:
        nonlocal replacement_calls
        replacement_calls += 1
        projection = original(
            address,
            content_root=content_root,
            facet=facet,
        )
        assert isinstance(projection, dict)
        return {**projection, "address_role": "replacement-address-role"}

    monkeypatch.setattr(
        occurrence_module,
        "_timeline_base_seed_identity_projection",
        changed_address_role,
    )
    monkeypatch.setattr(
        timeline_module,
        "_timeline_base_seed_identity_projection",
        changed_address_role,
    )
    compiled = compile_timelines_ex(base, [])
    assert compiled.complete_version_index_account is not None
    assert replacement_calls == 0
    assert (
        compiled.complete_version_index_account.base_receipts
        == baseline.complete_version_index_account.base_receipts
    )
    assert compiled.timelines == baseline.timelines


def test_temporal_event_projection_replacement_is_not_traversed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.core.timeline as timeline_module
    import lawvm.core.timeline_occurrence as occurrence_module
    from lawvm.core.ir import IRNode, IRStatute
    from lawvm.core.provenance import OperationSource
    from lawvm.core.semantic_types import IRNodeKind
    from lawvm.core.temporal import TemporalEvent, TemporalScope
    from lawvm.core.timeline import compile_timelines_ex
    from lawvm.substrate.canonical_json import JsonValue

    address = LegalAddress(path=(("section", "1"),))
    base = IRStatute(
        statute_id="test/captured-temporal-event-projection",
        title="Captured temporal event projection",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(kind=IRNodeKind.SECTION, label="1", text="retained"),
            ),
        ),
    )
    event = TemporalEvent(
        event_id="captured-temporal-event",
        kind="expire",
        expires="2000-01-01",
        source=OperationSource(
            statute_id="test/captured-temporal-event-source",
            expires="2000-01-01",
        ),
        scope=TemporalScope(
            target_statute=base.statute_id,
            exact_addresses=(address,),
        ),
    )
    baseline = compile_timelines_ex(
        base,
        [],
        base_date="1990-01-01",
        temporal_events=(event,),
    )
    assert baseline.input_account is not None
    assert baseline.complete_history_input_account is not None
    original = occurrence_module._timeline_input_temporal_event_projection
    replacement_calls = 0

    def changed_kind(value: TemporalEvent) -> JsonValue:
        nonlocal replacement_calls
        replacement_calls += 1
        projection = original(value)
        assert isinstance(projection, dict)
        return {**projection, "kind": "replacement-kind"}

    monkeypatch.setattr(
        occurrence_module,
        "_timeline_input_temporal_event_projection",
        changed_kind,
    )
    monkeypatch.setattr(
        timeline_module,
        "_timeline_input_temporal_event_projection",
        changed_kind,
    )
    compiled = compile_timelines_ex(
        base,
        [],
        base_date="1990-01-01",
        temporal_events=(event,),
    )
    assert compiled.input_account is not None
    assert compiled.complete_history_input_account is not None
    assert replacement_calls == 0
    assert (
        compiled.input_account.temporal_event_root
        == baseline.input_account.temporal_event_root
    )
    assert (
        compiled.complete_history_input_account.ordered_temporal_event_root
        == baseline.complete_history_input_account.ordered_temporal_event_root
    )
    assert compiled.timelines == baseline.timelines


def test_candidate_address_projection_replacement_is_not_traversed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.core.timeline_occurrence as occurrence_module
    from lawvm.core.ir import IRNode, IRStatute, LegalOperation
    from lawvm.core.provenance import OperationSource
    from lawvm.core.semantic_types import IRNodeKind, StructuralAction
    from lawvm.core.timeline import compile_timelines_ex

    address = LegalAddress(path=(("section", "1"),))
    base = IRStatute(
        statute_id="test/captured-candidate-address",
        title="Captured candidate address",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),),
        ),
    )
    operation = LegalOperation(
        op_id="captured-candidate-address-op",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=address,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new"),
        source=OperationSource(
            statute_id="2024/captured-candidate-address",
            effective="2024-01-01",
        ),
    )
    baseline = compile_timelines_ex(base, [operation])
    assert baseline.complete_version_index_account is not None
    original = occurrence_module._address_structural_identity
    replacement_calls = 0

    def section_999_projection(value: LegalAddress | None):
        nonlocal replacement_calls
        replacement_calls += 1
        projection = original(value)
        if projection is None:
            return None
        return {
            **projection,
            "path": [["section", "999"]],
            "identity_token": "section:999",
        }

    monkeypatch.setattr(
        occurrence_module,
        "_address_structural_identity",
        section_999_projection,
    )
    compiled = compile_timelines_ex(base, [operation])
    assert compiled.complete_version_index_account is not None
    assert replacement_calls == 0
    assert (
        compiled.complete_version_index_account.operation_receipts
        == baseline.complete_version_index_account.operation_receipts
    )
    assert compiled.timelines == baseline.timelines


def test_finalized_map_projection_replacement_is_not_traversed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.core.timeline_occurrence as occurrence_module
    from lawvm.substrate.canonical_json import JsonValue

    baseline = _retained_enrichment_finalization()
    original = occurrence_module._intrinsic_final_version_projection
    replacement_calls = 0

    def changed_effective(version: ProvisionVersion) -> JsonValue:
        nonlocal replacement_calls
        replacement_calls += 1
        projection = original(version)
        assert isinstance(projection, dict)
        return {**projection, "effective": "9999-12-31"}

    monkeypatch.setattr(
        occurrence_module,
        "_intrinsic_final_version_projection",
        changed_effective,
    )
    finalization = _retained_enrichment_finalization()
    assert replacement_calls == 0
    assert (
        finalization.complete_index_account.finalized_map_root
        == baseline.complete_index_account.finalized_map_root
    )
    assert finalization.timelines == baseline.timelines


def test_enrichment_version_root_replacement_is_not_traversed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.core.timeline_occurrence as occurrence_module

    baseline = _retained_enrichment_finalization()
    original = occurrence_module._provision_version_root
    replacement_calls = 0

    def changed_root(version: ProvisionVersion) -> str:
        nonlocal replacement_calls
        replacement_calls += 1
        root = original(version)
        return root[:-1] + ("0" if root[-1] != "0" else "1")

    monkeypatch.setattr(
        occurrence_module,
        "_provision_version_root",
        changed_root,
    )
    finalization = _retained_enrichment_finalization()
    assert replacement_calls == 0
    assert finalization.join_populations == baseline.join_populations
    assert finalization.produced_version_ledger == baseline.produced_version_ledger
    assert finalization.timelines == baseline.timelines


def test_receipt_population_root_replacement_is_not_traversed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.core.timeline_occurrence as occurrence_module

    baseline = _retained_enrichment_finalization()
    original = cast(
        Callable[..., str],
        occurrence_module._history_receipt_population_root,
    )
    replacement_calls = 0

    def changed_root(*args: object, **kwargs: object) -> str:
        nonlocal replacement_calls
        replacement_calls += 1
        root = original(*args, **kwargs)
        return root[:-1] + ("0" if root[-1] != "0" else "1")

    monkeypatch.setattr(
        occurrence_module,
        "_history_receipt_population_root",
        changed_root,
    )
    finalization = _retained_enrichment_finalization()
    assert replacement_calls == 0
    assert (
        _complete_index_root(finalization.complete_index_account)
        == _complete_index_root(baseline.complete_index_account)
    )
    assert finalization.timelines == baseline.timelines


def test_production_join_root_replacement_is_not_traversed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.core.timeline_occurrence as occurrence_module

    baseline = _retained_enrichment_finalization()
    original = cast(
        Callable[..., str],
        occurrence_module._production_join_root,
    )
    replacement_calls = 0

    def changed_root(*args: object, **kwargs: object) -> str:
        nonlocal replacement_calls
        replacement_calls += 1
        root = original(*args, **kwargs)
        return root[:-1] + ("0" if root[-1] != "0" else "1")

    monkeypatch.setattr(
        occurrence_module,
        "_production_join_root",
        changed_root,
    )
    finalization = _retained_enrichment_finalization()
    assert replacement_calls == 0
    assert finalization.join_populations == baseline.join_populations
    assert (
        _complete_index_root(finalization.complete_index_account)
        == _complete_index_root(baseline.complete_index_account)
    )
    assert finalization.timelines == baseline.timelines


def test_history_candidate_identity_hash_replacement_is_not_traversed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.core.timeline_occurrence as occurrence_module
    from lawvm.core.ir import IRNode, IRStatute, LegalOperation
    from lawvm.core.provenance import OperationSource
    from lawvm.core.semantic_types import IRNodeKind, StructuralAction
    from lawvm.core.timeline import compile_timelines_ex
    from lawvm.substrate.canonical_json import JsonValue

    address = LegalAddress(path=(("section", "1"),))
    base = IRStatute(
        statute_id="test/captured-history-candidate-hash",
        title="Captured history candidate hash",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),),
        ),
    )
    operation = LegalOperation(
        op_id="captured-history-candidate-hash-op",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=address,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new"),
        source=OperationSource(
            statute_id="2024/captured-history-candidate-hash",
            effective="2024-01-01",
        ),
    )
    baseline = compile_timelines_ex(base, [operation])
    assert baseline.complete_version_index_account is not None
    original = cast(
        Callable[[JsonValue], str],
        occurrence_module.timeline_identity_hash,
    )
    replacement_calls = 0

    def changed_history_candidate_root(value: JsonValue) -> str:
        nonlocal replacement_calls
        if (
            type(value) is dict
            and value.get("schema")
            == occurrence_module._TIMELINE_HISTORY_OCCURRENCE_ROOT_SCHEMA
        ):
            replacement_calls += 1
            root = original(value)
            return root[:-1] + ("0" if root[-1] != "0" else "1")
        return original(value)

    monkeypatch.setattr(
        occurrence_module,
        "timeline_identity_hash",
        changed_history_candidate_root,
    )
    compiled = compile_timelines_ex(base, [operation])
    assert compiled.complete_version_index_account is not None
    assert replacement_calls == 0
    assert (
        compiled.complete_version_index_account.operation_receipts
        == baseline.complete_version_index_account.operation_receipts
    )
    assert (
        _complete_index_root(compiled.complete_version_index_account)
        == _complete_index_root(baseline.complete_version_index_account)
    )
    assert compiled.timelines == baseline.timelines


def _ordinary_member_capture_subject():
    from lawvm.core.ir import IRNode, IRStatute, LegalOperation
    from lawvm.core.provenance import OperationSource
    from lawvm.core.semantic_types import IRNodeKind, StructuralAction

    address = LegalAddress(path=(("section", "1"),))
    base = IRStatute(
        statute_id="test/ordinary-member-capture",
        title="Ordinary member capture",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),),
        ),
    )
    operation = LegalOperation(
        op_id="ordinary-member-capture-op",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=address,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new"),
        source=OperationSource(
            statute_id="2024/ordinary-member-capture",
            effective="2024-01-01",
        ),
    )
    return base, operation


def test_history_candidate_occurrence_root_descriptor_is_not_traversed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from lawvm.core.timeline import compile_timelines_ex

    base, operation = _ordinary_member_capture_subject()
    baseline = compile_timelines_ex(base, [operation])
    assert baseline.complete_version_index_account is not None
    original = TimelineHistoryCandidateOccurrence.occurrence_root
    replacement_calls = 0

    def changed_root(candidate: TimelineHistoryCandidateOccurrence) -> str:
        nonlocal replacement_calls
        replacement_calls += 1
        root = original(candidate)
        return root[:-1] + ("0" if root[-1] != "0" else "1")

    monkeypatch.setattr(
        TimelineHistoryCandidateOccurrence,
        "occurrence_root",
        changed_root,
    )
    compiled = compile_timelines_ex(base, [operation])
    assert compiled.complete_version_index_account is not None
    assert replacement_calls == 0
    assert (
        compiled.complete_version_index_account.operation_receipts
        == baseline.complete_version_index_account.operation_receipts
    )
    assert (
        compiled.complete_version_index_account
        == baseline.complete_version_index_account
    )
    assert compiled.timelines == baseline.timelines


def test_compilation_input_account_root_descriptor_is_not_traversed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from lawvm.core.timeline import compile_timelines_ex
    from lawvm.core.timeline_results import TimelineCompilationInputAccount

    base, operation = _ordinary_member_capture_subject()
    baseline = compile_timelines_ex(base, [operation])
    assert baseline.input_account is not None
    assert baseline.complete_history_input_account is not None
    assert baseline.complete_version_index_account is not None
    descriptor = TimelineCompilationInputAccount.__dict__["account_root"]
    assert isinstance(descriptor, property)
    original = descriptor.fget
    assert original is not None
    replacement_calls = 0

    def changed_root(account: TimelineCompilationInputAccount) -> str:
        nonlocal replacement_calls
        replacement_calls += 1
        root = original(account)
        return root[:-1] + ("0" if root[-1] != "0" else "1")

    monkeypatch.setattr(
        TimelineCompilationInputAccount,
        "account_root",
        property(changed_root),
    )
    compiled = compile_timelines_ex(base, [operation])
    assert compiled.input_account is not None
    assert compiled.complete_history_input_account is not None
    assert compiled.complete_version_index_account is not None
    assert replacement_calls == 0
    assert compiled.input_account == baseline.input_account
    assert (
        compiled.complete_history_input_account
        == baseline.complete_history_input_account
    )
    assert (
        compiled.complete_version_index_account
        == baseline.complete_version_index_account
    )
    assert compiled.timelines == baseline.timelines


def test_complete_index_root_property_replacement_is_not_traversed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from lawvm.core.timeline import compile_timelines_ex

    base, operation = _ordinary_member_capture_subject()
    baseline = compile_timelines_ex(base, [operation])
    assert baseline.complete_version_index_account is not None
    baseline_root = _complete_index_root(baseline.complete_version_index_account)
    descriptor = TimelineCompleteVersionIndexAccount.__dict__["complete_index_root"]
    assert isinstance(descriptor, property)
    original = descriptor.fget
    assert original is not None
    replacement_calls = 0

    def changed_root(account: TimelineCompleteVersionIndexAccount) -> str:
        nonlocal replacement_calls
        replacement_calls += 1
        root = original(account)
        return root[:-1] + ("0" if root[-1] != "0" else "1")

    monkeypatch.setattr(
        TimelineCompleteVersionIndexAccount,
        "complete_index_root",
        property(changed_root),
    )
    compiled = compile_timelines_ex(base, [operation])
    assert compiled.complete_version_index_account is not None
    assert replacement_calls == 0
    assert (
        compiled.complete_version_index_account
        == baseline.complete_version_index_account
    )
    assert (
        _complete_index_root(compiled.complete_version_index_account)
        == baseline_root
    )
    assert original(compiled.complete_version_index_account) == baseline_root
    assert compiled.timelines == baseline.timelines


def test_history_occurrence_schema_rebinding_is_not_traversed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.core.timeline_occurrence as occurrence_module
    from lawvm.core.timeline import compile_timelines_ex

    base, operation = _ordinary_member_capture_subject()
    baseline = compile_timelines_ex(base, [operation])
    assert baseline.complete_version_index_account is not None
    baseline_root = _complete_index_root(baseline.complete_version_index_account)

    monkeypatch.setattr(
        occurrence_module,
        "_TIMELINE_HISTORY_OCCURRENCE_ROOT_SCHEMA",
        "timeline.history_occurrence.candidate.rebound",
    )
    compiled = compile_timelines_ex(base, [operation])
    assert compiled.complete_version_index_account is not None
    assert (
        compiled.complete_version_index_account.operation_receipts
        == baseline.complete_version_index_account.operation_receipts
    )
    assert (
        _complete_index_root(compiled.complete_version_index_account)
        == baseline_root
    )
    assert compiled.timelines == baseline.timelines
