"""Independent checker for SelectedCompilerSourceInput computations."""

from enum import StrEnum

from lawvm.core.source_witness import SourceWitness
from lawvm.finland.compiler_source_selection.compiler_source_input import (
    CompilerSourceInputComputation,
    CompilerSourceInputOutcome,
    build_selected_compiler_source_input,
)
from lawvm.finland.compiler_source_selection.selected_read import (
    SelectedSourceReadOutcome,
)
from lawvm.finland.source_model import content_digest_witness


class CompilerSourceInputCheckViolation(StrEnum):
    OUTCOME_MISMATCH = "outcome_mismatch"
    INPUT_ABSENT = "input_absent"
    INPUT_UNEXPECTED = "input_unexpected"
    INPUT_ROOT_MISMATCH = "input_root_mismatch"
    BYTE_DIGEST_MISMATCH = "byte_digest_mismatch"
    READ_ACCOUNT_DRIFT = "read_account_drift"
    MISSING_BYTES_FOR_PRODUCED = "missing_bytes_for_produced"
    MISSING_WITNESS_FOR_PRODUCED = "missing_witness_for_produced"


def check_selected_compiler_source_input(
    computation: CompilerSourceInputComputation,
    *,
    owned_bytes: bytes | None = None,
    source_witness: SourceWitness | None = None,
) -> tuple[CompilerSourceInputCheckViolation, ...]:
    """Check outcome/input consistency; recompute when PRODUCED bytes are supplied."""
    violations: list[CompilerSourceInputCheckViolation] = []
    read_outcome = computation.read_account.outcome

    if read_outcome is SelectedSourceReadOutcome.UNAVAILABLE:
        if computation.outcome is not CompilerSourceInputOutcome.READ_UNAVAILABLE:
            violations.append(CompilerSourceInputCheckViolation.OUTCOME_MISMATCH)
        if computation.input is not None:
            violations.append(CompilerSourceInputCheckViolation.INPUT_UNEXPECTED)
        return tuple(dict.fromkeys(violations))

    if read_outcome is SelectedSourceReadOutcome.CONTRADICTED:
        if computation.outcome is not CompilerSourceInputOutcome.READ_CONTRADICTED:
            violations.append(CompilerSourceInputCheckViolation.OUTCOME_MISMATCH)
        if computation.input is not None:
            violations.append(CompilerSourceInputCheckViolation.INPUT_UNEXPECTED)
        return tuple(dict.fromkeys(violations))

    if read_outcome is not SelectedSourceReadOutcome.PRODUCED:
        if computation.outcome is CompilerSourceInputOutcome.CONSUMABLE:
            violations.append(CompilerSourceInputCheckViolation.OUTCOME_MISMATCH)
        if computation.input is not None:
            violations.append(CompilerSourceInputCheckViolation.INPUT_UNEXPECTED)
        return tuple(dict.fromkeys(violations))

    # PRODUCED read account path.
    if owned_bytes is None:
        violations.append(CompilerSourceInputCheckViolation.MISSING_BYTES_FOR_PRODUCED)
        return tuple(dict.fromkeys(violations))
    witness = source_witness
    if witness is None and computation.input is not None:
        witness = computation.input.source_witness
    if witness is None:
        violations.append(CompilerSourceInputCheckViolation.MISSING_WITNESS_FOR_PRODUCED)
        return tuple(dict.fromkeys(violations))

    expected = build_selected_compiler_source_input(
        owned_bytes=owned_bytes,
        source_witness=witness,
        read_account=computation.read_account,
    )
    if expected.outcome is not computation.outcome:
        violations.append(CompilerSourceInputCheckViolation.OUTCOME_MISMATCH)
    if expected.input is None or computation.input is None:
        violations.append(CompilerSourceInputCheckViolation.INPUT_ABSENT)
        return tuple(dict.fromkeys(violations))
    if computation.input.input_root != expected.input.input_root:
        violations.append(CompilerSourceInputCheckViolation.INPUT_ROOT_MISMATCH)
    if (
        content_digest_witness(owned_bytes).digest
        != computation.input.observed_content_digest
    ):
        violations.append(CompilerSourceInputCheckViolation.BYTE_DIGEST_MISMATCH)
    if computation.input.read_account_root != computation.read_account.account_root:
        violations.append(CompilerSourceInputCheckViolation.READ_ACCOUNT_DRIFT)

    return tuple(dict.fromkeys(violations))
