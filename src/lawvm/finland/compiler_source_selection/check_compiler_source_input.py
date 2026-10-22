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
from lawvm.substrate.roots import leaf_hash


class CompilerSourceInputCheckViolation(StrEnum):
    OUTCOME_MISMATCH = "outcome_mismatch"
    INPUT_ABSENT = "input_absent"
    INPUT_UNEXPECTED = "input_unexpected"
    INPUT_ROOT_MISMATCH = "input_root_mismatch"
    BYTE_DIGEST_MISMATCH = "byte_digest_mismatch"
    READ_ACCOUNT_DRIFT = "read_account_drift"
    MISSING_BYTES_FOR_PRODUCED = "missing_bytes_for_produced"
    MISSING_WITNESS_FOR_PRODUCED = "missing_witness_for_produced"
    SELECTED_USE_FIELD_MISMATCH = "selected_use_field_mismatch"
    SELECTED_USE_ROOT_MISMATCH = "selected_use_root_mismatch"
    AFFECTED_WORK_MISMATCH = "affected_work_mismatch"
    CARRIED_BYTES_MISMATCH = "carried_bytes_mismatch"
    CARRIED_WITNESS_MISMATCH = "carried_witness_mismatch"


_COMPILER_INPUT_POLICY_ID = "fi_w3a_selected_compiler_input_semantic_v1"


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

    request_use = computation.read_account.request.selected_use
    actual_use = computation.input.selected_use
    if (
        actual_use.selected_amendment_id != request_use.selected_amendment_id
        or actual_use.selected_revision_id != request_use.selected_revision_id
        or actual_use.content_digest != request_use.content_digest
        or actual_use.expression_language != request_use.expression_language
        or actual_use.source_unit_scope != request_use.source_unit_scope
        or actual_use.role != request_use.role
        or actual_use.work_binding_amending != request_use.work_binding_amending
        or actual_use.work_binding_affected != request_use.work_binding_affected
        or actual_use.requirement_id != request_use.requirement_id
    ):
        violations.append(CompilerSourceInputCheckViolation.SELECTED_USE_FIELD_MISMATCH)
    if actual_use.work_binding_affected != request_use.work_binding_affected:
        violations.append(CompilerSourceInputCheckViolation.AFFECTED_WORK_MISMATCH)

    if computation.input.owned_bytes != owned_bytes:
        violations.append(CompilerSourceInputCheckViolation.CARRIED_BYTES_MISMATCH)
    if (
        content_digest_witness(computation.input.owned_bytes).digest
        != computation.input.observed_content_digest
    ):
        violations.append(CompilerSourceInputCheckViolation.CARRIED_BYTES_MISMATCH)
    if computation.input.source_witness != witness:
        violations.append(CompilerSourceInputCheckViolation.CARRIED_WITNESS_MISMATCH)

    recomputed_use_root = leaf_hash(
        "fi.w3a.selected_use",
        {
            "requirement_id": actual_use.requirement_id,
            "selected_amendment_id": actual_use.selected_amendment_id,
            "selected_revision_id": actual_use.selected_revision_id,
            "content_digest": actual_use.content_digest,
            "expression_language": actual_use.expression_language,
            "source_unit_scope": actual_use.source_unit_scope,
            "role": actual_use.role,
            "amending": actual_use.work_binding_amending,
            "affected": actual_use.work_binding_affected,
            "policy": "fi_amendment_instruction_w3a_select_exact_revision_v1",
        },
    )
    if actual_use.selected_use_root != recomputed_use_root:
        violations.append(CompilerSourceInputCheckViolation.SELECTED_USE_ROOT_MISMATCH)
    if actual_use.selected_use_root != request_use.selected_use_root:
        violations.append(CompilerSourceInputCheckViolation.SELECTED_USE_ROOT_MISMATCH)

    recomputed_input_root_probe = leaf_hash(
        "fi.w3a.selected_compiler_source_input",
        {
            "selected_use_root": actual_use.selected_use_root,
            "selected_amendment_id": actual_use.selected_amendment_id,
            "selected_revision_id": actual_use.selected_revision_id,
            "expected_content_digest": computation.input.expected_content_digest,
            "observed_content_digest": computation.input.observed_content_digest,
            "expression_language": actual_use.expression_language,
            "policy": _COMPILER_INPUT_POLICY_ID,
        },
    )
    if computation.input.input_root != recomputed_input_root_probe:
        violations.append(CompilerSourceInputCheckViolation.INPUT_ROOT_MISMATCH)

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
