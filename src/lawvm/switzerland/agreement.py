"""Observed-checkpoint versus replayed-state comparison for Swiss expressions."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from lawvm.substrate.roots import leaf_hash
from lawvm.switzerland.dry_run import CHExpressionState


class CHAgreementRelation(StrEnum):
    EXACT = "exact"
    DIVERGENT = "divergent"
    BLOCKED = "blocked"
    UNCHECKABLE = "uncheckable"


@dataclass(frozen=True, slots=True)
class CHExpressionAgreement:
    expression_id: str
    observed_state_root: str | None
    replayed_state_root: str | None
    relation: CHAgreementRelation
    residual_ids: tuple[str, ...] = ()
    agreement_id: str = ""

    def __post_init__(self) -> None:
        if not self.expression_id.strip():
            raise ValueError("agreement expression ID is required")
        if not self.agreement_id:
            object.__setattr__(
                self,
                "agreement_id",
                leaf_hash(
                    "ch_expression_agreement",
                    {
                        "expression_id": self.expression_id,
                        "observed": self.observed_state_root,
                        "replayed": self.replayed_state_root,
                        "relation": self.relation.value,
                        "residual_ids": list(self.residual_ids),
                    },
                ),
            )


def compare_replayed_to_observed(
    replayed: CHExpressionState | None,
    observed_state_root: str | None,
    *,
    expression_id: str,
    blocked_residual_ids: tuple[str, ...] = (),
) -> CHExpressionAgreement:
    if blocked_residual_ids:
        return CHExpressionAgreement(expression_id, observed_state_root, replayed.state_root if replayed else None, CHAgreementRelation.BLOCKED, blocked_residual_ids)
    if replayed is None or observed_state_root is None:
        return CHExpressionAgreement(expression_id, observed_state_root, replayed.state_root if replayed else None, CHAgreementRelation.UNCHECKABLE, ("ch.agreement.observed_or_replayed_state_missing",))
    relation = CHAgreementRelation.EXACT if replayed.state_root == observed_state_root else CHAgreementRelation.DIVERGENT
    return CHExpressionAgreement(expression_id, observed_state_root, replayed.state_root, relation)


__all__ = ["CHAgreementRelation", "CHExpressionAgreement", "compare_replayed_to_observed"]
