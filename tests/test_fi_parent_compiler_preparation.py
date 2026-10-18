"""Named parent-compiler preparation predicates (exact process→prepared joins)."""

from lawvm.core.ir import LegalAddress, LegalOperation, OperationSource
from lawvm.core.semantic_types import StructuralAction
from lawvm.finland.parent_compiler_preparation import (
    FI_PARENT_DETACHED_HORIZON_ABSENT_MARK_PREPARATION_RULE_ID,
    FI_PARENT_REPEAL_EXPIRES_CLEAR_PREPARATION_RULE_ID,
    FI_PARENT_REPEAL_EXPIRES_CLEAR_THEN_DETACHED_HORIZON_ABSENT_MARK_PREPARATION_RULE_ID,
    MATERIALIZE_AS_ABSENT_UNDER_DETACHED_HORIZON_TAG,
    apply_detached_horizon_absent_mark,
    classify_parent_operation_preparation,
    normalize_one_repeal_op_source,
    parent_operation_is_detached_horizon_absent_mark_preparation,
)


def _repeal(*, expires: str, tags: tuple[str, ...] = ()) -> LegalOperation:
    return LegalOperation(
        op_id="prep_witness_repeal",
        sequence=1,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=(("chapter", "7"), ("section", "3"))),
        payload=None,
        source=OperationSource(
            statute_id="2017/411",
            title="",
            enacted="2017-01-01",
            effective="2021-06-01",
            expires=expires,
        ),
        provenance_tags=tags,
    )


def test_detached_horizon_absent_mark_preparation_is_exact_named_join() -> None:
    source = _repeal(expires="")
    prepared = apply_detached_horizon_absent_mark(source)
    assert prepared != source
    assert MATERIALIZE_AS_ABSENT_UNDER_DETACHED_HORIZON_TAG in prepared.provenance_tags
    assert parent_operation_is_detached_horizon_absent_mark_preparation(
        source_operation=source,
        prepared_operation=prepared,
    )
    classified = classify_parent_operation_preparation(
        source_operation=source,
        prepared_operation=prepared,
    )
    assert classified == (
        FI_PARENT_DETACHED_HORIZON_ABSENT_MARK_PREPARATION_RULE_ID,
        prepared,
    )


def test_repeal_expires_clear_then_detached_horizon_composes_exact_named_join() -> None:
    source = _repeal(expires="2030-01-01")
    cleared = normalize_one_repeal_op_source(source)
    prepared = apply_detached_horizon_absent_mark(cleared)
    classified = classify_parent_operation_preparation(
        source_operation=source,
        prepared_operation=prepared,
    )
    assert classified is not None
    assert (
        classified[0]
        == FI_PARENT_REPEAL_EXPIRES_CLEAR_THEN_DETACHED_HORIZON_ABSENT_MARK_PREPARATION_RULE_ID
    )
    # Pure expires-clear alone still classifies under its own rule.
    cleared_only = classify_parent_operation_preparation(
        source_operation=source,
        prepared_operation=cleared,
    )
    assert cleared_only == (
        FI_PARENT_REPEAL_EXPIRES_CLEAR_PREPARATION_RULE_ID,
        cleared,
    )


def test_unrelated_prepared_change_is_not_named_preparation() -> None:
    from dataclasses import replace

    source = _repeal(expires="")
    altered = replace(source, op_id="not_a_named_preparation")
    assert (
        classify_parent_operation_preparation(
            source_operation=source,
            prepared_operation=altered,
        )
        is None
    )
