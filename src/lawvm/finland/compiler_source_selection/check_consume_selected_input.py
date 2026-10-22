"""Independent checker for selected-input → ProcessAcquisitionContext consume."""

from enum import StrEnum

from lawvm.finland.compiler_source_selection.compiler_source_input import (
    SelectedCompilerSourceInput,
)
from lawvm.finland.compiler_source_selection.consume_selected_input import (
    SelectedCompilerSourceConsumeResult,
)
from lawvm.finland.source_model import content_digest_witness
from lawvm.finland.transparent_store import (
    FiStagedSourceBindingInvalid,
    validate_fi_staged_source_binding,
)


class SelectedInputConsumeViolation(StrEnum):
    AMENDMENT_ID_MISMATCH = "amendment_id_mismatch"
    PARENT_ID_MISMATCH = "parent_id_mismatch"
    BYTE_DIGEST_MISMATCH = "byte_digest_mismatch"
    WITNESS_MISSING = "witness_missing"
    ADMISSION_MISSING = "admission_missing"
    SOURCE_IDENTITY_INVALID = "source_identity_invalid"
    CORRECTION_NOT_ISOLATED = "correction_not_isolated"
    POST_ACQUIRE_DIGEST_DRIFT = "post_acquire_digest_drift"
    ACQUIRE_MISSING = "acquire_missing"
    ACQUIRE_BYTES_MISMATCH = "acquire_bytes_mismatch"
    SELECTED_USE_AFFECTED_MISMATCH = "selected_use_affected_mismatch"
    SELECTED_USE_DIGEST_MISMATCH = "selected_use_digest_mismatch"
    EXPRESSION_UNSUPPORTED = "expression_unsupported"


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
    if selected_input.selected_use.work_binding_affected != expected_parent_id:
        violations.append(SelectedInputConsumeViolation.SELECTED_USE_AFFECTED_MISMATCH)
    if not selected_input.content_digest_matches_selected_use():
        violations.append(SelectedInputConsumeViolation.SELECTED_USE_DIGEST_MISMATCH)
    if selected_input.selected_use.expression_language != "fi":
        violations.append(SelectedInputConsumeViolation.EXPRESSION_UNSUPPORTED)
    if content_digest_witness(ctx.xml_bytes).digest != selected_input.observed_content_digest:
        violations.append(SelectedInputConsumeViolation.BYTE_DIGEST_MISMATCH)
    if consume.pre_acquire_byte_digest != selected_input.observed_content_digest:
        violations.append(SelectedInputConsumeViolation.BYTE_DIGEST_MISMATCH)
    if ctx.source_read_witness is None:
        violations.append(SelectedInputConsumeViolation.WITNESS_MISSING)
    if ctx.source_admission is None:
        violations.append(SelectedInputConsumeViolation.ADMISSION_MISSING)
    elif ctx.source_read_witness is not None:
        try:
            validate_fi_staged_source_binding(
                artifact_id=selected_input.selected_use.selected_amendment_id,
                source_bytes=ctx.xml_bytes,
                staged_source_witness=ctx.source_read_witness,
                source_admission=ctx.source_admission,
            )
        except FiStagedSourceBindingInvalid:
            violations.append(SelectedInputConsumeViolation.SOURCE_IDENTITY_INVALID)
    if (
        ctx.strict_profile is None
        or ctx.strict_profile.allows_source_correction_rules is not False
    ):
        violations.append(SelectedInputConsumeViolation.CORRECTION_NOT_ISOLATED)

    if require_acquire:
        if consume.acquisition is None:
            violations.append(SelectedInputConsumeViolation.ACQUIRE_MISSING)
        else:
            model = consume.acquisition.source_model
            if model.source_bytes != ctx.xml_bytes:
                violations.append(SelectedInputConsumeViolation.ACQUIRE_BYTES_MISMATCH)
            model_digest = (
                model.source_digest.digest if model.source_digest is not None else None
            )
            if model_digest != selected_input.observed_content_digest:
                violations.append(SelectedInputConsumeViolation.POST_ACQUIRE_DIGEST_DRIFT)
            if consume.post_acquire_source_digest != selected_input.observed_content_digest:
                violations.append(SelectedInputConsumeViolation.POST_ACQUIRE_DIGEST_DRIFT)

    return tuple(dict.fromkeys(violations))
