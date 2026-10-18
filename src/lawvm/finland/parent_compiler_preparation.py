"""Named parent-compiler preparation rules shared by product assembly and ingress.

Ingress checkers must not import ``replay_products`` (closed AST surface). The
named preparation rules and their exact predicates live here so both owners can
join without a forbidden dependency edge.
"""

from collections.abc import Callable
from dataclasses import replace as dc_replace

from lawvm.core.ir import IRNode, LegalOperation
from lawvm.core.semantic_types import StructuralAction
from lawvm.core.timeline_results import PARENT_COMPILER_SUPPORTED_PREPARATION_RULE_IDS

FI_PARENT_REPEAL_EXPIRES_CLEAR_PREPARATION_RULE_ID = (
    "fi.replay.parent_compiler.repeal_expires_clear.v1"
)
FI_PARENT_DETACHED_HORIZON_ABSENT_MARK_PREPARATION_RULE_ID = (
    "fi.replay.parent_compiler.detached_horizon_absent_mark.v1"
)
FI_PARENT_REPEAL_EXPIRES_CLEAR_THEN_DETACHED_HORIZON_ABSENT_MARK_PREPARATION_RULE_ID = (
    "fi.replay.parent_compiler.repeal_expires_clear_then_detached_horizon_absent_mark.v1"
)

MATERIALIZE_AS_ABSENT_UNDER_DETACHED_HORIZON_ATTR = (
    "lawvm_materialize_as_absent_under_detached_horizon"
)
MATERIALIZE_AS_ABSENT_UNDER_DETACHED_HORIZON_TAG = (
    "lawvm:materialize_as_absent_under_detached_horizon"
)
# Compat aliases for call sites that historically used the private names.
_MATERIALIZE_AS_ABSENT_UNDER_DETACHED_HORIZON_ATTR = (
    MATERIALIZE_AS_ABSENT_UNDER_DETACHED_HORIZON_ATTR
)
_MATERIALIZE_AS_ABSENT_UNDER_DETACHED_HORIZON_TAG = (
    MATERIALIZE_AS_ABSENT_UNDER_DETACHED_HORIZON_TAG
)

for _rule_id in (
    FI_PARENT_REPEAL_EXPIRES_CLEAR_PREPARATION_RULE_ID,
    FI_PARENT_DETACHED_HORIZON_ABSENT_MARK_PREPARATION_RULE_ID,
    FI_PARENT_REPEAL_EXPIRES_CLEAR_THEN_DETACHED_HORIZON_ABSENT_MARK_PREPARATION_RULE_ID,
):
    if _rule_id not in PARENT_COMPILER_SUPPORTED_PREPARATION_RULE_IDS:
        raise RuntimeError(
            f"FI parent-compiler preparation rule {_rule_id!r} must stay in the Core allowlist"
        )


def normalize_one_repeal_op_source(op: LegalOperation) -> LegalOperation:
    """Apply the narrow repeal-expires clear to one operation, or return it unchanged."""

    payload = getattr(op, "payload", None)
    is_repeal_placeholder = bool(
        payload is not None
        and getattr(payload, "attrs", {}).get("lawvm_repeal_placeholder") == "1"
    )
    if not (
        op.source is not None
        and op.source.expires
        and (op.action is StructuralAction.REPEAL or is_repeal_placeholder)
    ):
        return op
    normalized_payload = op.payload
    if (
        normalized_payload is not None
        and is_repeal_placeholder
        and op.source.expires == op.source.effective
    ):
        normalized_payload = IRNode(
            kind=normalized_payload.kind,
            label=normalized_payload.label,
            text=normalized_payload.text,
            attrs={
                **dict(normalized_payload.attrs),
                MATERIALIZE_AS_ABSENT_UNDER_DETACHED_HORIZON_ATTR: "1",
            },
            children=normalized_payload.children,
        )
    return dc_replace(
        op,
        payload=normalized_payload,
        source=dc_replace(op.source, expires=""),
    )


def apply_detached_horizon_absent_mark(op: LegalOperation) -> LegalOperation:
    """Add the detached-horizon absent mark to one operation, or return it unchanged."""

    if MATERIALIZE_AS_ABSENT_UNDER_DETACHED_HORIZON_TAG in op.provenance_tags:
        return op
    payload = op.payload
    is_repeal_placeholder = bool(
        payload is not None and payload.attrs.get("lawvm_repeal_placeholder") == "1"
    )
    marked_payload = payload
    if is_repeal_placeholder and marked_payload is not None:
        marked_payload = IRNode(
            kind=marked_payload.kind,
            label=marked_payload.label,
            text=marked_payload.text,
            attrs={
                **dict(marked_payload.attrs),
                MATERIALIZE_AS_ABSENT_UNDER_DETACHED_HORIZON_ATTR: "1",
            },
            children=marked_payload.children,
        )
    return dc_replace(
        op,
        payload=marked_payload,
        provenance_tags=(
            *op.provenance_tags,
            MATERIALIZE_AS_ABSENT_UNDER_DETACHED_HORIZON_TAG,
        ),
    )


def apply_repeal_expires_clear_then_detached_horizon_absent_mark(
    op: LegalOperation,
) -> LegalOperation:
    """Compose expires-clear then detached-horizon mark for one operation."""

    return apply_detached_horizon_absent_mark(normalize_one_repeal_op_source(op))


def parent_operation_is_repeal_expires_clear_preparation(
    *,
    source_operation: LegalOperation,
    prepared_operation: LegalOperation,
) -> bool:
    """Whether prepared is exactly the named repeal-expires clear of source."""

    if prepared_operation == source_operation:
        return False
    return normalize_one_repeal_op_source(source_operation) == prepared_operation


def parent_operation_is_detached_horizon_absent_mark_preparation(
    *,
    source_operation: LegalOperation,
    prepared_operation: LegalOperation,
) -> bool:
    """Whether prepared is exactly the named detached-horizon mark of source."""

    if prepared_operation == source_operation:
        return False
    return apply_detached_horizon_absent_mark(source_operation) == prepared_operation


def parent_operation_is_repeal_expires_clear_then_detached_horizon_absent_mark_preparation(
    *,
    source_operation: LegalOperation,
    prepared_operation: LegalOperation,
) -> bool:
    """Whether prepared is exactly expires-clear then detached-horizon mark of source."""

    if prepared_operation == source_operation:
        return False
    return (
        apply_repeal_expires_clear_then_detached_horizon_absent_mark(source_operation)
        == prepared_operation
    )


ParentNamedPreparationPredicate = Callable[
    ...,
    bool,
]


def parent_named_preparation_predicate_for_rule(
    rule_id: str,
) -> ParentNamedPreparationPredicate | None:
    """Return the exact FI predicate for one Core-allowlisted preparation rule id."""

    return {
        FI_PARENT_REPEAL_EXPIRES_CLEAR_PREPARATION_RULE_ID: (
            parent_operation_is_repeal_expires_clear_preparation
        ),
        FI_PARENT_DETACHED_HORIZON_ABSENT_MARK_PREPARATION_RULE_ID: (
            parent_operation_is_detached_horizon_absent_mark_preparation
        ),
        FI_PARENT_REPEAL_EXPIRES_CLEAR_THEN_DETACHED_HORIZON_ABSENT_MARK_PREPARATION_RULE_ID: (
            parent_operation_is_repeal_expires_clear_then_detached_horizon_absent_mark_preparation
        ),
    }.get(rule_id)


def classify_parent_operation_preparation(
    *,
    source_operation: LegalOperation,
    prepared_operation: LegalOperation,
) -> tuple[str, LegalOperation] | None:
    """Return ``(rule_id, prepared)`` when prepared is exactly one named prep of source."""

    if prepared_operation == source_operation:
        return None
    for rule_id, predicate in (
        (
            FI_PARENT_REPEAL_EXPIRES_CLEAR_PREPARATION_RULE_ID,
            parent_operation_is_repeal_expires_clear_preparation,
        ),
        (
            FI_PARENT_DETACHED_HORIZON_ABSENT_MARK_PREPARATION_RULE_ID,
            parent_operation_is_detached_horizon_absent_mark_preparation,
        ),
        (
            FI_PARENT_REPEAL_EXPIRES_CLEAR_THEN_DETACHED_HORIZON_ABSENT_MARK_PREPARATION_RULE_ID,
            parent_operation_is_repeal_expires_clear_then_detached_horizon_absent_mark_preparation,
        ),
    ):
        if predicate(
            source_operation=source_operation,
            prepared_operation=prepared_operation,
        ):
            return (rule_id, prepared_operation)
    return None
