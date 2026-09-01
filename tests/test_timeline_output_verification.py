import hashlib
import json
from types import FunctionType
from typing import Any

import pytest

from lawvm.core.ir import (
    IRNode,
    IRStatute,
    LegalAddress,
    LegalOperation,
    ProvisionVersion,
)
from lawvm.core.ir_helpers import irnode_content_hash
from lawvm.core.operation_calculus import project_operation_identity
from lawvm.core.parse_witness import ParseWitness
from lawvm.core.provenance import OperationSource
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.timeline import compile_timelines_ex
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
from lawvm.finland.apply_loop_state import (
    FinlandTimelineHistoryEffectFact,
    FinlandTimelineHistoryMigrationSubject,
    FinlandTimelineHistoryRecognizerCoalescenceAccount,
    _timeline_history_emission,
    coalesce_final_timeline_history_candidates,
)


_ROOT_A = "sha256:" + ("ab" * 32)
_ROOT_B = "sha256:" + ("cd" * 32)
_ROOT_C = "sha256:" + ("ef" * 32)
_PRODUCER_MUTANT_ROOT = _ROOT_C


def _canonical_bytes(value: Any) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def _root(value: Any) -> str:
    return "sha256:" + hashlib.sha256(_canonical_bytes(value)).hexdigest()


def _version(text: str = "verified") -> ProvisionVersion:
    content = IRNode(kind=IRNodeKind.SECTION, label="1", text=text)
    return ProvisionVersion(
        effective="1990-01-01",
        enacted="1990-01-01",
        content=content,
        content_hash=irnode_content_hash(content),
    )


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


def _finish_one() -> TimelineFrozenOutputProduct:
    producer = _operation_producer(_ROOT_A)
    workspace = TimelineMapWorkspace(legacy_input_account_root=_ROOT_A)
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
        address=LegalAddress(path=(("section", "1"),)),
        version=_version(),
        occurrence_coordinate=0,
        candidate_occurrence_root=_ROOT_A,
        operation_occurrence_root=_ROOT_A,
        execution_terminal_receipt_root=_ROOT_A,
    )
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
        "standalone_event_terminals",
        "residual_commitments",
        "coverage",
    )
    account_preimage = _canonical_bytes(account_primitive)
    section_fields = {
        name: _canonical_bytes(account_primitive[name]) for name in section_names
    }
    forged_account = _raw_carrier(
        TimelineFrozenOutputAccount,
        **section_fields,
        canonical_preimage=account_preimage,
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


def _assert_disagreement(
    result: TimelineOutputVerificationAgreement
    | TimelineOutputVerificationDisagreement,
    *codes: TimelineOutputVerificationDisagreementCode,
) -> TimelineOutputVerificationDisagreement:
    assert type(result) is TimelineOutputVerificationDisagreement
    assert result.code in codes
    return result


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
    assert (
        result.occurrence_mapping_root
        == product.root_inventory.occurrence_mapping.baseline_root
    )
    assert (
        result.output_account_root
        == product.root_inventory.output_account.baseline_root
    )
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
        "account.standalone_event_terminals",
        "account.residual_commitments",
        "account.coverage",
        "account.canonical_preimage",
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
    ("mutant", "expected"),
    (
        ("output_subject", TimelineOutputVerificationDisagreementCode.OUTPUT_SUBJECT),
        ("producer_formula", TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION),
        ("residual_tree", TimelineOutputVerificationDisagreementCode.RESIDUAL_ACCOUNTING),
        ("coverage_cache", TimelineOutputVerificationDisagreementCode.COVERAGE),
    ),
)
def test_deeper_root_deciding_primitive_mutants_are_detected(
    mutant: str,
    expected: TimelineOutputVerificationDisagreementCode,
) -> None:
    product = _finish_one()

    def mutate(account: dict[str, Any]) -> None:
        if mutant == "output_subject":
            row, = account["produced_outputs"]["rows"]
            row["output_subject"]["identity_root"] = _ROOT_C
        elif mutant == "producer_formula":
            producer, = account["declared_population"]["partitions"]["operation"]
            producer["producer_root"] = _ROOT_C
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

    _assert_disagreement(verify_timeline_frozen_output(forged), expected)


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
            "timeline.output_account_root.internal.v3",
            "timeline.output_account.complete_declared_output_account.v3",
        ),
    )

    producer_root = producer_function(product.output_account.canonical_preimage)
    assert producer_root == _ROOT_C
    _assert_disagreement(
        verify_timeline_frozen_output(
            _product_with_account_baseline(product, producer_root)
        ),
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

    producer_root = occurrence_module._timeline_output_account_root(
        product.output_account.canonical_preimage
    )
    assert producer_root == _ROOT_C
    _assert_disagreement(
        verify_timeline_frozen_output(
            _product_with_account_baseline(product, producer_root)
        ),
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
    producer_root = occurrence_module._timeline_output_account_root(
        product.output_account.canonical_preimage
    )
    closure_cache["root"] = _ROOT_B
    assert (
        occurrence_module._timeline_output_account_root(
            product.output_account.canonical_preimage
        )
        == _ROOT_B
    )

    _assert_disagreement(
        verify_timeline_frozen_output(
            _product_with_account_baseline(product, producer_root)
        ),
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
                    children=tuple(
                        IRNode(kind=IRNodeKind.SECTION, label=label, text="old")
                        for label in labels
                    ),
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


def test_authorized_coalescence_succeeds_and_unauthorized_pair_collides() -> None:
    target = LegalAddress(path=(("chapter", "3"), ("section", "27a")))
    retained = _history_operation(
        op_id="retained-vts",
        sequence=17,
        target=target,
        rule_id="fi.repeal_vts_voimaantulo",
    )
    duplicate = _history_operation(
        op_id="coalesced-uncovered",
        sequence=91,
        target=target,
        rule_id="fi.recovery.uncovered_kumotaan",
    )

    admitted = coalesce_final_timeline_history_candidates(
        (duplicate, retained),
        parent_statute_id="1982/710",
        amendment_id="2005/937",
    )
    refused = coalesce_final_timeline_history_candidates(
        (retained, duplicate),
        parent_statute_id="1963/473",
        amendment_id="2005/937",
    )

    assert admitted.candidates == (retained,)
    assert len(admitted.recognizer_accounts) == 1
    compile_timelines_ex(_history_base("27a"), list(admitted.candidates))
    assert refused.candidates == (retained, duplicate)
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
    assert project_operation_identity(first).effect_id == project_operation_identity(
        second
    ).effect_id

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
    subject = FinlandTimelineHistoryMigrationSubject(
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
        node.module
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module is not None
    }

    assert tuple(signature.parameters) == ("product",)
    assert signature.return_annotation is not inspect.Signature.empty
    assert "lawvm.core.timeline_occurrence" not in imported_modules
