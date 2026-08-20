"""Lossless primary-owner portfolio for UK operation-account residuals.

This is a read-only audit projection over the canonical UK operation account.
It does not rebind effects, resolve targets, lower operations, or select a
winner.  Every residual row already present in the account is retained exactly
once and assigned a deterministic *next owner*; the complete original reason
set remains attached to the typed row.  A missing or incomplete account stays
in the report's violations instead of being repaired by a guessed row.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import ClassVar

from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.roots import leaf_hash, map_root, seq_root
from lawvm.uk_legislation.uk_operation_account import (
    UKOperationAccountEvidence,
    UKOperationAccountRow,
    UKOperationAccountRowStatus,
)


PORTFOLIO_SCHEMA = "lawvm.uk.operation_account_residual_portfolio.v1"
PORTFOLIO_RULE_ID = "audit.uk.operation_account_residual_portfolio.v1"


class UKResidualPortfolioOwner(StrEnum):
    """The next owner that can make progress on a residual row."""

    SOURCE_ANCHOR = "source_anchor_owner"
    EFFECT_POPULATION = "effect_population_owner"
    EFFECT_DISAMBIGUATION = "effect_disambiguation_owner"
    EFFECT_MOMENT = "effect_moment_owner"
    MULTI = "multi_owner"
    UNCLASSIFIED = "unclassified"


@dataclass(frozen=True, slots=True)
class UKResidualPortfolioRow:
    """One retained residual account row and its primary next owner."""

    account_row: UKOperationAccountRow
    primary_owner: UKResidualPortfolioOwner
    classification_rule_id: str = PORTFOLIO_RULE_ID
    row_root: str = ""

    def __post_init__(self) -> None:
        if type(self.account_row) is not UKOperationAccountRow:
            raise TypeError("account_row must be exactly UKOperationAccountRow")
        if self.account_row.row_status is not UKOperationAccountRowStatus.RESIDUAL:
            raise ValueError("a residual portfolio row requires a residual account row")
        if type(self.primary_owner) is not UKResidualPortfolioOwner:
            raise TypeError("primary_owner must be UKResidualPortfolioOwner")
        if type(self.classification_rule_id) is not str or not self.classification_rule_id.strip():
            raise ValueError("classification_rule_id must be non-empty")
        expected = leaf_hash(
            "uk.operation_account_residual_portfolio.row",
            self.account_row.to_projection(),
        )
        if self.row_root and self.row_root != expected:
            raise ValueError("row_root does not match the complete account row")
        object.__setattr__(self, "row_root", expected)

    @property
    def input_index(self) -> int:
        """Execution-order evidence, never semantic identity."""

        return self.account_row.input_index

    @property
    def reason_codes(self) -> tuple[str, ...]:
        """The complete original residual reason set."""

        return self.account_row.reason_codes

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": PORTFOLIO_SCHEMA,
            "rule_id": self.classification_rule_id,
            "input_index": self.input_index,
            "op_id": self.account_row.op_id,
            "row_root": self.row_root,
            "account_row": self.account_row.to_projection(),
            "reason_codes": list(self.reason_codes),
            "primary_owner": self.primary_owner.value,
        }


@dataclass(frozen=True, slots=True)
class UKOperationAccountResidualPortfolio:
    """A complete, non-authorizing residual-owner projection."""

    account_root: str
    input_count: int
    residual_rows: tuple[UKResidualPortfolioRow, ...]
    account_violations: tuple[str, ...] = ()
    portfolio_root: str = ""

    schema: ClassVar[str] = PORTFOLIO_SCHEMA
    rule_id: ClassVar[str] = PORTFOLIO_RULE_ID
    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.account_root) is not str or not self.account_root.startswith("sha256:"):
            raise ValueError("account_root must be a sha256-prefixed account identity")
        if type(self.input_count) is not int or self.input_count < 0:
            raise ValueError("input_count must be a non-negative int")
        if type(self.residual_rows) is not tuple or any(
            type(row) is not UKResidualPortfolioRow for row in self.residual_rows
        ):
            raise TypeError("residual_rows must contain exact UKResidualPortfolioRow values")
        indices = tuple(row.input_index for row in self.residual_rows)
        if indices != tuple(sorted(indices)) or len(indices) != len(set(indices)):
            raise ValueError("residual_rows must be ordered by unique input_index")
        if type(self.account_violations) is not tuple or any(
            type(code) is not str or not code.strip() for code in self.account_violations
        ):
            raise TypeError("account_violations must be a tuple of non-empty strings")
        expected = self._recompute_root()
        if self.portfolio_root and self.portfolio_root != expected:
            raise ValueError("portfolio_root does not match the retained portfolio")
        object.__setattr__(self, "portfolio_root", expected)

    def _recompute_root(self) -> str:
        row_roots = tuple(row.row_root for row in self.residual_rows)
        ordered_assignments = {
            str(row.input_index): leaf_hash(
                "uk.operation_account_residual_portfolio.assignment",
                {
                    "row_root": row.row_root,
                    "primary_owner": row.primary_owner.value,
                    "classification_rule_id": row.classification_rule_id,
                },
            )
            for row in self.residual_rows
        }
        return leaf_hash(
            "uk.operation_account_residual_portfolio",
            {
                "schema": self.schema,
                "rule_id": self.rule_id,
                "account_root": self.account_root,
                "input_count": self.input_count,
                "residual_rows_root": seq_root(
                    "uk.operation_account_residual_portfolio.rows", row_roots
                ),
                "assignments_root": map_root(
                    "uk.operation_account_residual_portfolio.assignments",
                    ordered_assignments,
                ),
                "account_violations": list(self.account_violations),
                "replay_authorized": False,
                "authorizes_mutation": False,
            },
        )

    @property
    def complete(self) -> bool:
        """Whether the source account is complete, not whether it is qualified."""

        return self.input_count >= len(self.residual_rows) and not self.account_violations

    @property
    def unclassified_rows(self) -> tuple[UKResidualPortfolioRow, ...]:
        return tuple(
            row
            for row in self.residual_rows
            if row.primary_owner is UKResidualPortfolioOwner.UNCLASSIFIED
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": self.schema,
            "rule_id": self.rule_id,
            "account_root": self.account_root,
            "input_count": self.input_count,
            "residual_rows": [row.to_canonical_dict() for row in self.residual_rows],
            "account_violations": list(self.account_violations),
            "portfolio_root": self.portfolio_root,
            "replay_authorized": False,
            "authorizes_mutation": False,
        }


def _owner_categories(
    reason_codes: tuple[str, ...],
) -> tuple[UKResidualPortfolioOwner, ...]:
    """Return every owner family directly named by the retained diagnostics."""

    codes = tuple(code.casefold() for code in reason_codes)
    categories: list[UKResidualPortfolioOwner] = []
    if any(
        any(
            token in code
            for token in (
                "source_anchor",
                "occurrence_anchor",
                "source_artifact",
                "quote",
                "span",
            )
        )
        for code in codes
    ):
        categories.append(UKResidualPortfolioOwner.SOURCE_ANCHOR)
    if any(
        any(token in code for token in ("effect_missing", "binding_effect_missing", "population"))
        for code in codes
    ):
        categories.append(UKResidualPortfolioOwner.EFFECT_POPULATION)
    if any("ambiguous" in code or "disambigu" in code for code in codes):
        categories.append(UKResidualPortfolioOwner.EFFECT_DISAMBIGUATION)
    if any("moment" in code or "effective" in code for code in codes):
        categories.append(UKResidualPortfolioOwner.EFFECT_MOMENT)
    return tuple(dict.fromkeys(categories))


def classify_uk_residual_owner(
    row: UKOperationAccountRow,
) -> UKResidualPortfolioOwner:
    """Classify one existing residual without interpreting its legal content."""

    if type(row) is not UKOperationAccountRow:
        raise TypeError("row must be exactly UKOperationAccountRow")
    if row.row_status is not UKOperationAccountRowStatus.RESIDUAL:
        raise ValueError("only residual account rows enter the portfolio")
    categories = _owner_categories(row.reason_codes)
    if len(categories) == 1:
        return categories[0]
    if len(categories) > 1:
        return UKResidualPortfolioOwner.MULTI
    return UKResidualPortfolioOwner.UNCLASSIFIED


def build_uk_operation_account_residual_portfolio(
    account: UKOperationAccountEvidence,
) -> UKOperationAccountResidualPortfolio:
    """Build a lossless primary-owner report over one canonical account."""

    if type(account) is not UKOperationAccountEvidence:
        raise TypeError("account must be exactly UKOperationAccountEvidence")
    residual_rows = tuple(
        UKResidualPortfolioRow(
            account_row=row,
            primary_owner=classify_uk_residual_owner(row),
        )
        for row in account.rows
        if row.row_status is UKOperationAccountRowStatus.RESIDUAL
    )
    return UKOperationAccountResidualPortfolio(
        account_root=account.evidence_digest,
        input_count=account.input_count,
        residual_rows=residual_rows,
        account_violations=account.violations,
    )


__all__ = [
    "PORTFOLIO_RULE_ID",
    "PORTFOLIO_SCHEMA",
    "UKOperationAccountResidualPortfolio",
    "UKResidualPortfolioOwner",
    "UKResidualPortfolioRow",
    "build_uk_operation_account_residual_portfolio",
    "classify_uk_residual_owner",
]
