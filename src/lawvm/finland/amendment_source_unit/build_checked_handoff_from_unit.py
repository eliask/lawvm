"""Build FinlandCheckedCompiledExactSectionReplace from a checked unit value."""


from lawvm.finland.amendment_source_unit.compilation_account import (
    FinlandAmendmentSourceUnitCompilationAccount,
    FinlandAmendmentUnitCompilationOutcome,
)
from lawvm.finland.amendment_source_unit.compilation_value import (
    FinlandAmendmentCompilationValue,
)
from lawvm.finland.compiled_exact_section_replace_verification import (
    FinlandCompiledExactSectionReplaceVerificationAgreement,
    verify_finland_compiled_exact_section_replace,
)
from lawvm.finland.process_result_builder import FinlandCheckedCompiledExactSectionReplace


def build_finland_checked_compiled_exact_section_replace_from_unit_value(
    *,
    value: FinlandAmendmentCompilationValue,
    account: FinlandAmendmentSourceUnitCompilationAccount,
) -> FinlandCheckedCompiledExactSectionReplace:
    """Bridge already-checked unit product into the incumbent handoff species.

    Does not accept selected CONSUMED as authority. Re-verifies population+product
    before constructing the checked carrier.
    """
    if account.outcome is not FinlandAmendmentUnitCompilationOutcome.PRODUCED:
        raise ValueError("checked handoff requires produced unit account")
    if account.value is not value:
        if account.value is None or account.value.value_root != value.value_root:
            raise ValueError("unit value does not match produced account")
    verification = verify_finland_compiled_exact_section_replace(
        checked_population=value.member_population,
        product=value.compiled_product,
    )
    if type(verification) is not FinlandCompiledExactSectionReplaceVerificationAgreement:
        raise ValueError("unit product failed compiled exact section replace verification")
    return FinlandCheckedCompiledExactSectionReplace(
        account=value.compiled_product,
        agreement=verification,
    )
