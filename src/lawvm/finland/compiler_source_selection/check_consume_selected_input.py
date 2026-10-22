"""Independent checker for selected-input → ProcessAcquisitionContext consume."""

from enum import StrEnum

from lawvm.finland.compiler_source_selection.compiler_source_input import (
    SelectedCompilerSourceInput,
)
from lawvm.finland.compiler_source_selection.consume_selected_input import (
    SelectedCompilerSourceConsumeResult,
    W3A_SELECTED_INPUT_STRICT_PROFILE,
)
from lawvm.finland.source_model import content_digest_witness


class SelectedInputConsumeViolation(StrEnum):
    AMENDMENT_ID_MISMATCH = "amendment_id_mismatch"
    PARENT_ID_MISMATCH = "parent_id_mismatch"
    BYTE_DIGEST_MISMATCH = "byte_digest_mismatch"
    WITNESS_MISSING = "witness_missing"
    STRICT_PROFILE_MISMATCH = "strict_profile_mismatch"
    POST_ACQUIRE_DIGEST_DRIFT = "post_acquire_digest_drift"
    ACQUIRE_MISSING = "acquire_missing"


def check_selected_compiler_source_consume(
    selected_input: SelectedCompilerSourceInput,
    consume: SelectedCompilerSourceConsumeResult,
    *,
    expected_parent_id: str,
    require_acquire: bool = True,
) -> tuple[SelectedInputConsumeViolation, ...]:
    violations: list[SelectedInputConsumeViolation] = []
    ctx = consume.context

    if ctx.amendment_id != selected_input.selected_use.selected_amendment_id:
        violations.append(SelectedInputConsumeViolation.AMENDMENT_ID_MISMATCH)
    if ctx.parent_id != expected_parent_id:
        violations.append(SelectedInputConsumeViolation.PARENT_ID_MISMATCH)
    if content_digest_witness(ctx.xml_bytes).digest != selected_input.observed_content_digest:
        violations.append(SelectedInputConsumeViolation.BYTE_DIGEST_MISMATCH)
    if consume.pre_acquire_byte_digest != selected_input.observed_content_digest:
        violations.append(SelectedInputConsumeViolation.BYTE_DIGEST_MISMATCH)
    if ctx.source_read_witness is None:
        violations.append(SelectedInputConsumeViolation.WITNESS_MISSING)
    if ctx.strict_profile != W3A_SELECTED_INPUT_STRICT_PROFILE:
        violations.append(SelectedInputConsumeViolation.STRICT_PROFILE_MISMATCH)

    if require_acquire:
        if consume.acquisition is None:
            violations.append(SelectedInputConsumeViolation.ACQUIRE_MISSING)
        elif consume.post_acquire_source_digest != selected_input.observed_content_digest:
            violations.append(SelectedInputConsumeViolation.POST_ACQUIRE_DIGEST_DRIFT)

    return tuple(dict.fromkeys(violations))
