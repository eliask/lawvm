"""Closed receiving/eligibility/formula evidence for amendment unit composition."""


from dataclasses import dataclass

from lawvm.finland.parser_denominator_eligibility_check import (
    FinlandParserDenominatorEligibilityAgreement,
)
from lawvm.finland.parser_denominator_receiving_check import (
    FinlandParserDenominatorReceivingAgreement,
)
from lawvm.finland.source_revision_physical_occurrence import (
    FinlandSourceFormulaOccurrenceAccount,
)


@dataclass(frozen=True, slots=True)
class FinlandAmendmentUnitClosedEvidence:
    """Typed closed evidence required for independent unit composition check.

    Missing required receiving/eligibility/formula evidence is non-positive
    evidence, not permission to skip formula-subject predicates. Formula
    evidence is non-optional for positive composition.
    """

    receiving_agreement: FinlandParserDenominatorReceivingAgreement | None
    eligibility_agreement: FinlandParserDenominatorEligibilityAgreement | None
    formula_account: FinlandSourceFormulaOccurrenceAccount | None = None

    @property
    def is_complete(self) -> bool:
        return (
            type(self.receiving_agreement)
            is FinlandParserDenominatorReceivingAgreement
            and type(self.eligibility_agreement)
            is FinlandParserDenominatorEligibilityAgreement
            and type(self.formula_account) is FinlandSourceFormulaOccurrenceAccount
        )
