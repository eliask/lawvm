import json
import os
import subprocess
import sys
import textwrap
from dataclasses import fields, is_dataclass, replace
from typing import Any, Literal

import pytest

from lawvm.substrate.canonical_json import canonical_json_bytes
from lawvm.core.ir import IRNode, LegalAddress, ProvisionVersion
from lawvm.core.ir_helpers import irnode_content_hash
from lawvm.core.semantic_types import IRNodeKind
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
    TimelineOutputRootDomain,
    TimelineOutputRootInventory,
    TimelineOutputRootInventoryEntry,
    _require_timeline_output_root_inventory,
    _timeline_diagnostic_primitive,
    _timeline_occurrence_mapping_root,
    _timeline_output_account_root,
    _timeline_value_map_root,
)
from lawvm.core.timeline_results import TimelineIssue
from lawvm.core.timeline_identity import timeline_identity_hash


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
) -> tuple[TimelineMapWorkspaceFinishBundle, ProvisionVersion]:
    producer = _operation_producer(producer_root)
    version = _version(text)
    workspace = TimelineMapWorkspace(legacy_input_account_root=_ROOT_A)
    workspace.declare_producer_population(_population(producer))
    landing = (
        workspace.land_operation_primary
        if role == "primary"
        else workspace.land_payload_descendant
    )
    landing(
        address=LegalAddress(path=(("section", address_label),)),
        version=version,
        occurrence_coordinate=0,
        candidate_occurrence_root=producer_root,
        operation_occurrence_root=producer_root,
        execution_terminal_receipt_root=producer_root,
    )
    return workspace.finish(), version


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
        "sha256:3467d4c85efa7b0adfa6b5ada968ca8333e833e4c88811714b002a06c32e8032",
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
    frozen_snapshot = (
        product.serving_value_map_projection,
        product.placement_relation_projection,
        product.output_account.canonical_preimage,
        _roots(bundle),
    )

    object.__setattr__(version, "effective", "2099-01-01")
    object.__setattr__(
        bundle.produced_version_population.rows[0],
        "row_root",
        _ROOT_C,
    )
    assert (
        product.serving_value_map_projection,
        product.placement_relation_projection,
        product.output_account.canonical_preimage,
        _roots(bundle),
    ) == frozen_snapshot
    _require_timeline_output_root_inventory(product.root_inventory)

    object.__setattr__(
        product.root_inventory.value_map,
        "baseline_root",
        _ROOT_C,
    )
    with pytest.raises(ValueError, match="baseline does not recompute"):
        _require_timeline_output_root_inventory(product.root_inventory)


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
    )
    verbose = TimelineIssue(
        kind="temporal_event_not_matched",
        message="different presentation wording",
        address=None,
        source_statute="fixture",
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
