"""Sole selected-family adapter from checked member population to compiled product.

Duplicate ``adapt_finland_amendment_member_effect_population`` call sites collapse
into this unit-owned helper. Residual non-unit-owned process construction and
unit compile both consume it; they must not re-adapt.
"""


from lawvm.finland.amendment_member_effect import FinlandAmendmentMemberEffectPopulation
from lawvm.finland.compiled_exact_section_replace import (
    FinlandCompiledExactSectionReplaceAccount,
    adapt_finland_amendment_member_effect_population,
)
from lawvm.finland.compiled_exact_section_replace_verification import (
    FinlandCompiledExactSectionReplaceVerificationAgreement,
    FinlandCompiledExactSectionReplaceVerificationResult,
    verify_finland_compiled_exact_section_replace,
)
from lawvm.finland.process_result_builder import FinlandCheckedCompiledExactSectionReplace


def compile_finland_member_population_to_exact_section_replace_product(
    *,
    checked_population: FinlandAmendmentMemberEffectPopulation,
) -> tuple[
    FinlandCompiledExactSectionReplaceAccount,
    FinlandCompiledExactSectionReplaceVerificationResult,
]:
    """Adapt one checked population and independently verify the product."""

    compiled = adapt_finland_amendment_member_effect_population(
        checked_population=checked_population,
    )
    verification = verify_finland_compiled_exact_section_replace(
        checked_population=checked_population,
        product=compiled,
    )
    return compiled, verification


def build_finland_checked_compiled_exact_section_replace_from_population(
    *,
    checked_population: FinlandAmendmentMemberEffectPopulation,
) -> tuple[
    FinlandCheckedCompiledExactSectionReplace | None,
    FinlandCompiledExactSectionReplaceVerificationResult,
]:
    """Build the incumbent checked-handoff species via the unit-owned adapter.

    On agreement returns ``(checked_handoff, agreement)``. On any other
    verification carrier returns ``(None, verification)`` so residual process
    constructors can raise their typed terminal without re-adapting.
    """

    compiled, verification = (
        compile_finland_member_population_to_exact_section_replace_product(
            checked_population=checked_population,
        )
    )
    if type(verification) is FinlandCompiledExactSectionReplaceVerificationAgreement:
        return (
            FinlandCheckedCompiledExactSectionReplace(
                account=compiled,
                agreement=verification,
            ),
            verification,
        )
    return None, verification
