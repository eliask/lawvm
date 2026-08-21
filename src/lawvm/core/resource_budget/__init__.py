"""Cumulative ingress resource budgets with fail-loud exhaustion.

Pro 21e §17 intervention: archive safety's per-member cap is one resource
dimension.  This package owns the cumulative ``ResourceBudget`` +
``IngressAccount`` contract — every accepted and rejected member is
retained, and a limit terminates through a typed partial/blocked result
rather than a silent stderr skip or bare exception alone.

Nonclaims: budgets never authorize replay; exhaustion is evidence of a
blocked ingress, not success or absence.
"""

from lawvm.core.resource_budget.protocol import (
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
