"""Candidate joins from the maintained denominator to the retained first LO lowering."""

from dataclasses import dataclass
from typing import Protocol, TypeGuard

from lawvm.core.ir import LegalOperation
from lawvm.core.parse_witness import ParseWitness
from lawvm.finland.frontend_compile import _LegalOperationProduct
from lawvm.finland.johtolause import ClauseParseResult
from lawvm.finland.johtolause.source_expression_denominator import (
    SourceExpressionDenominatorAccount,
    SourceExpressionOverflowCategory,
    SourceExpressionUnit,
)
from lawvm.finland.ops import AmendmentOp


class _UnvalidatedSourceExpressionValue(Protocol):
    """A runtime value received at an exact source-expression guard boundary."""


def is_source_expression_denominator_account(
    value: _UnvalidatedSourceExpressionValue,
) -> TypeGuard[SourceExpressionDenominatorAccount]:
    return type(value) is SourceExpressionDenominatorAccount


def is_source_expression_overflow_category(
    value: _UnvalidatedSourceExpressionValue,
) -> TypeGuard[SourceExpressionOverflowCategory]:
    return type(value) is SourceExpressionOverflowCategory


SOURCE_EXPRESSION_OVERFLOW_CATEGORY_ACTIONS = SourceExpressionOverflowCategory.ACTIONS
SOURCE_EXPRESSION_OVERFLOW_CATEGORY_EXPRESSIONS = (
    SourceExpressionOverflowCategory.EXPRESSIONS
)
SOURCE_EXPRESSION_OVERFLOW_CATEGORY_RESIDUALS = (
    SourceExpressionOverflowCategory.RESIDUALS
)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ParserOperationExpressionCandidates:
    expression: SourceExpressionUnit
    original_operations: tuple[LegalOperation, ...]
    normalized_operations: tuple[AmendmentOp, ...]


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ParserOperationPartitionProposal:
    parse_result: ClauseParseResult
    original_product: _LegalOperationProduct
    normalized_operations: tuple[AmendmentOp, ...]
    expression_candidates: tuple[ParserOperationExpressionCandidates, ...]
    unbound_original_operations: tuple[LegalOperation, ...]
    unbound_normalized_operations: tuple[AmendmentOp, ...]


def _witness_binds_expression(
    witness: ParseWitness | None,
    expression: SourceExpressionUnit,
) -> bool:
    return (
        type(witness) is ParseWitness
        and witness.rule_id == expression.draft.witness_rule_id
        and witness.source_span == expression.draft.span
    )


def propose_parser_operation_partition(
    *,
    parse_result: ClauseParseResult,
    original_product: _LegalOperationProduct,
    normalized_operations: tuple[AmendmentOp, ...],
) -> ParserOperationPartitionProposal:
    """Group by exact typed parser witnesses without admitting any operation."""
    if type(parse_result) is not ClauseParseResult:
        raise TypeError("partition proposal requires exact ClauseParseResult")
    if type(original_product) is not _LegalOperationProduct:
        raise TypeError("partition proposal requires exact retained first-lowering product")
    if type(normalized_operations) is not tuple or any(
        type(operation) is not AmendmentOp for operation in normalized_operations
    ):
        raise TypeError("partition proposal requires an exact AmendmentOp tuple")
    if type(original_product.operations) is not tuple or any(
        type(operation) is not LegalOperation for operation in original_product.operations
    ):
        raise TypeError("partition proposal requires exact retained LegalOperation tuple")

    denominator = parse_result.source_expression_denominator
    expressions = denominator.expressions if type(denominator) is SourceExpressionDenominatorAccount else ()
    candidates: list[ParserOperationExpressionCandidates] = []
    for expression in expressions:
        original_members = tuple(
            operation
            for operation in original_product.operations
            if _witness_binds_expression(operation.parse_witness, expression)
        )
        normalized_members = tuple(
            operation
            for operation in normalized_operations
            if operation.lo is not None and _witness_binds_expression(operation.lo.parse_witness, expression)
        )
        candidates.append(
            ParserOperationExpressionCandidates(
                expression=expression,
                original_operations=original_members,
                normalized_operations=normalized_members,
            )
        )
    bound_original = tuple(member for candidate in candidates for member in candidate.original_operations)
    bound_normalized = tuple(member for candidate in candidates for member in candidate.normalized_operations)
    return ParserOperationPartitionProposal(
        parse_result=parse_result,
        original_product=original_product,
        normalized_operations=normalized_operations,
        expression_candidates=tuple(candidates),
        unbound_original_operations=tuple(
            operation
            for operation in original_product.operations
            if not any(member is operation for member in bound_original)
        ),
        unbound_normalized_operations=tuple(
            operation
            for operation in normalized_operations
            if not any(member is operation for member in bound_normalized)
        ),
    )
