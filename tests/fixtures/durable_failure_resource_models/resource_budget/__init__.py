"""Cumulative resource-budget evidence model for ingress accounting.

The test-only carriers retain accepted and rejected members, supplied counters,
and typed exhaustion. They do not establish measured acquisition or authorize
replay.
"""

from tests.fixtures.durable_failure_resource_models.resource_budget.protocol import (
    RESOURCE_BUDGET_PROTOCOL_ID,
    BudgetDimension,
    BudgetExhaustion,
    IngressAccount,
    IngressAccountStatus,
    IngressMemberDisposition,
    IngressMemberRecord,
    ResourceBudget,
    ResourceBudgetError,
    admit_ingress_member,
    complete_ingress_account,
    open_ingress_account,
)

__all__ = [
    "RESOURCE_BUDGET_PROTOCOL_ID",
    "BudgetDimension",
    "BudgetExhaustion",
    "IngressAccount",
    "IngressAccountStatus",
    "IngressMemberDisposition",
    "IngressMemberRecord",
    "ResourceBudget",
    "ResourceBudgetError",
    "admit_ingress_member",
    "complete_ingress_account",
    "open_ingress_account",
]
