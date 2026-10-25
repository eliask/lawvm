"""Ordinary-remainder replacement for the first amendment vertical (D5-R4)."""


from dataclasses import dataclass
from enum import StrEnum

from lawvm.finland.source_compilation_plan.plan_account import (
    FinlandAmendmentVerticalPlanAccount,
    FinlandAmendmentVerticalPlanOutcome,
)
from lawvm.finland.source_compilation_plan.plan_member import (
    FinlandAmendmentSourcePlanDisposition,
)
from lawvm.substrate.roots import leaf_hash

_ORDINARY_REMAINDER_ACCOUNT_DOMAIN = (
    "fi.amendment_vertical.ordinary_remainder_account.v0"
)


class FinlandAmendmentVerticalOrdinaryRemainderOutcome(StrEnum):
    PASS = "OrdinaryRemainderEmptyPass"
    WITHHELD = "OrdinaryRemainderWithheld"
    CONTRADICTED = "OrdinaryRemainderContradicted"


@dataclass(frozen=True, slots=True)
class FinlandAmendmentVerticalOrdinaryRemainderAccount:
    """Returned/sunk conservation object replacing normalization partition."""

    outcome: FinlandAmendmentVerticalOrdinaryRemainderOutcome
    profile_id: str
    label_scope: tuple[str, ...]
    covered_labels: tuple[str, ...]
    ordinary_op_count: int
    detail: str | None
    account_root: str


def _account_root(
    *,
    outcome: FinlandAmendmentVerticalOrdinaryRemainderOutcome,
    profile_id: str,
    label_scope: tuple[str, ...],
    covered_labels: tuple[str, ...],
    ordinary_op_count: int,
    detail: str | None,
) -> str:
    return leaf_hash(
        _ORDINARY_REMAINDER_ACCOUNT_DOMAIN,
        {
            "outcome": outcome.value,
            "profile_id": profile_id,
            "label_scope": list(label_scope),
            "covered_labels": list(covered_labels),
            "ordinary_op_count": ordinary_op_count,
            "detail": detail,
        },
    )


def check_finland_amendment_vertical_ordinary_remainder_v0(
    *,
    plan_account: FinlandAmendmentVerticalPlanAccount,
    label_scope: tuple[str, ...],
    covered_labels: tuple[str, ...],
    ordinary_op_count: int,
    unit_invoked: bool,
    unit_accounted: bool,
    outside_family_ordinary_candidate: bool = False,
) -> FinlandAmendmentVerticalOrdinaryRemainderAccount:
    """Prove empty ordinary remainder or withhold with retained account.

    Does not call ``check_parser_operation_partition`` and does not fabricate
    ``FrontendNormalizationResult``.
    """
    profile_id = plan_account.subject.profile_id
    if outside_family_ordinary_candidate or ordinary_op_count > 0:
        outcome = FinlandAmendmentVerticalOrdinaryRemainderOutcome.WITHHELD
        detail = (
            "outside-family or nonempty ordinary material present; "
            "ordinary routing and conservation-dependent positive handoff withheld"
        )
        return FinlandAmendmentVerticalOrdinaryRemainderAccount(
            outcome=outcome,
            profile_id=profile_id,
            label_scope=label_scope,
            covered_labels=covered_labels,
            ordinary_op_count=ordinary_op_count,
            detail=detail,
            account_root=_account_root(
                outcome=outcome,
                profile_id=profile_id,
                label_scope=label_scope,
                covered_labels=covered_labels,
                ordinary_op_count=ordinary_op_count,
                detail=detail,
            ),
        )

    compile_rows = [
        row
        for row in plan_account.rows
        if row.disposition is FinlandAmendmentSourcePlanDisposition.COMPILE_AMENDMENT_SOURCE
    ]
    if plan_account.outcome is FinlandAmendmentVerticalPlanOutcome.PRODUCED:
        if not compile_rows:
            outcome = FinlandAmendmentVerticalOrdinaryRemainderOutcome.CONTRADICTED
            detail = "produced plan lacks CompileAmendmentSource row"
            return FinlandAmendmentVerticalOrdinaryRemainderAccount(
                outcome=outcome,
                profile_id=profile_id,
                label_scope=label_scope,
                covered_labels=covered_labels,
                ordinary_op_count=ordinary_op_count,
                detail=detail,
                account_root=_account_root(
                    outcome=outcome,
                    profile_id=profile_id,
                    label_scope=label_scope,
                    covered_labels=covered_labels,
                    ordinary_op_count=ordinary_op_count,
                    detail=detail,
                ),
            )
        if unit_invoked and not unit_accounted:
            outcome = FinlandAmendmentVerticalOrdinaryRemainderOutcome.WITHHELD
            detail = "unit invoked but coverage incomplete for in-scope labels"
            return FinlandAmendmentVerticalOrdinaryRemainderAccount(
                outcome=outcome,
                profile_id=profile_id,
                label_scope=label_scope,
                covered_labels=covered_labels,
                ordinary_op_count=ordinary_op_count,
                detail=detail,
                account_root=_account_root(
                    outcome=outcome,
                    profile_id=profile_id,
                    label_scope=label_scope,
                    covered_labels=covered_labels,
                    ordinary_op_count=ordinary_op_count,
                    detail=detail,
                ),
            )
        missing = tuple(label for label in label_scope if label not in covered_labels)
        if missing:
            outcome = FinlandAmendmentVerticalOrdinaryRemainderOutcome.WITHHELD
            detail = f"in-scope labels uncovered: {missing!r}"
            return FinlandAmendmentVerticalOrdinaryRemainderAccount(
                outcome=outcome,
                profile_id=profile_id,
                label_scope=label_scope,
                covered_labels=covered_labels,
                ordinary_op_count=ordinary_op_count,
                detail=detail,
                account_root=_account_root(
                    outcome=outcome,
                    profile_id=profile_id,
                    label_scope=label_scope,
                    covered_labels=covered_labels,
                    ordinary_op_count=ordinary_op_count,
                    detail=detail,
                ),
            )
        outcome = FinlandAmendmentVerticalOrdinaryRemainderOutcome.PASS
        detail = None
        return FinlandAmendmentVerticalOrdinaryRemainderAccount(
            outcome=outcome,
            profile_id=profile_id,
            label_scope=label_scope,
            covered_labels=covered_labels,
            ordinary_op_count=0,
            detail=detail,
            account_root=_account_root(
                outcome=outcome,
                profile_id=profile_id,
                label_scope=label_scope,
                covered_labels=covered_labels,
                ordinary_op_count=0,
                detail=detail,
            ),
        )

    # Non-positive plan: empty ordinary may pass only with known coverage.
    if unit_invoked and unit_accounted and not (
        set(label_scope) - set(covered_labels)
    ):
        outcome = FinlandAmendmentVerticalOrdinaryRemainderOutcome.PASS
        detail = "non-positive plan with complete non-positive coverage"
        return FinlandAmendmentVerticalOrdinaryRemainderAccount(
            outcome=outcome,
            profile_id=profile_id,
            label_scope=label_scope,
            covered_labels=covered_labels,
            ordinary_op_count=0,
            detail=detail,
            account_root=_account_root(
                outcome=outcome,
                profile_id=profile_id,
                label_scope=label_scope,
                covered_labels=covered_labels,
                ordinary_op_count=0,
                detail=detail,
            ),
        )
    outcome = FinlandAmendmentVerticalOrdinaryRemainderOutcome.WITHHELD
    detail = (
        "refusal/non-positive plan without checkable in-scope coverage; "
        "ordinary remainder withheld"
    )
    return FinlandAmendmentVerticalOrdinaryRemainderAccount(
        outcome=outcome,
        profile_id=profile_id,
        label_scope=label_scope,
        covered_labels=covered_labels,
        ordinary_op_count=ordinary_op_count,
        detail=detail,
        account_root=_account_root(
            outcome=outcome,
            profile_id=profile_id,
            label_scope=label_scope,
            covered_labels=covered_labels,
            ordinary_op_count=ordinary_op_count,
            detail=detail,
        ),
    )
