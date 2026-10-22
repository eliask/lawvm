"""Archive I/O adapter for an already-selected compiler source (W3A).

Uses the maintained process_pipeline staged-result validation so blocking
residuals / producer-profile failures cannot yield a clean consumable input.
Calls ``read_source_staged`` only for the selected amendment id.
"""

from typing import Protocol

from lawvm.core.source_read_result import (
    SourceReadProduced,
    SourceReadResult,
    SourceReadUnavailable,
)
from lawvm.core.source_witness import SourceWitness
from lawvm.finland.compiler_source_selection.selected_read import (
    SelectedSourceAttemptOutcome,
    SelectedSourceReadAccount,
    SelectedSourceReadAttempt,
    SelectedSourceReadRequest,
    bind_selected_source_read,
)
from lawvm.finland.process_pipeline import (
    _consume_staged_source_result,
    _validate_source_read_result_profile,
)
from lawvm.finland.source_model import content_digest_witness
from lawvm.finland.transparent_store import FiStagedSourceBindingInvalid


class SupportsStagedSourceRead(Protocol):
    def read_source_staged(self, sid: str) -> SourceReadResult: ...


def _attempt_from_validated_staged_result(
    request: SelectedSourceReadRequest,
    result: SourceReadResult,
    *,
    replica_id: str,
) -> SelectedSourceReadAttempt:
    selected_id = request.selected_use.selected_amendment_id
    if result.claim.request_id != selected_id:
        return SelectedSourceReadAttempt(
            replica_id=replica_id,
            selected_amendment_id=result.claim.request_id,
            expected_digest=request.expected_content_digest,
            observed_digest=None,
            outcome=SelectedSourceAttemptOutcome.CONTRADICTED,
        )
    try:
        validated = _validate_source_read_result_profile(
            result, amendment_id=selected_id
        )
    except FiStagedSourceBindingInvalid:
        observed = None
        if isinstance(result.value, SourceReadProduced):
            observed = content_digest_witness(result.value.data).digest
        return SelectedSourceReadAttempt(
            replica_id=replica_id,
            selected_amendment_id=selected_id,
            expected_digest=request.expected_content_digest,
            observed_digest=observed,
            outcome=SelectedSourceAttemptOutcome.CONTRADICTED,
        )

    if isinstance(validated.value, SourceReadUnavailable):
        return SelectedSourceReadAttempt(
            replica_id=replica_id,
            selected_amendment_id=selected_id,
            expected_digest=request.expected_content_digest,
            observed_digest=None,
            outcome=SelectedSourceAttemptOutcome.UNAVAILABLE,
        )

    try:
        xml_bytes, _witness, _admission = _consume_staged_source_result(
            validated, amendment_id=selected_id
        )
    except FiStagedSourceBindingInvalid:
        observed = None
        if isinstance(validated.value, SourceReadProduced):
            observed = content_digest_witness(validated.value.data).digest
        return SelectedSourceReadAttempt(
            replica_id=replica_id,
            selected_amendment_id=selected_id,
            expected_digest=request.expected_content_digest,
            observed_digest=observed,
            outcome=SelectedSourceAttemptOutcome.CONTRADICTED,
        )

    observed = content_digest_witness(xml_bytes).digest
    return SelectedSourceReadAttempt(
        replica_id=replica_id,
        selected_amendment_id=selected_id,
        expected_digest=request.expected_content_digest,
        observed_digest=observed,
        outcome=SelectedSourceAttemptOutcome.PRODUCED,
    )


def bind_selected_compiler_source_from_staged_result(
    request: SelectedSourceReadRequest,
    result: SourceReadResult,
    *,
    replica_id: str = "fi_farchive_primary",
) -> SelectedSourceReadAccount:
    attempt = _attempt_from_validated_staged_result(
        request, result, replica_id=replica_id
    )
    return bind_selected_source_read(request, (attempt,))


def read_selected_compiler_source_staged(
    store: SupportsStagedSourceRead,
    request: SelectedSourceReadRequest,
    *,
    replica_id: str = "fi_farchive_primary",
) -> SelectedSourceReadAccount:
    selected_id = request.selected_use.selected_amendment_id
    result = store.read_source_staged(selected_id)
    return bind_selected_compiler_source_from_staged_result(
        request, result, replica_id=replica_id
    )


def extract_validated_staged_bytes_and_witness(
    result: SourceReadResult,
    *,
    amendment_id: str,
) -> tuple[bytes, SourceWitness]:
    """Public helper: validated bytes + SourceWitness or raise."""
    validated = _validate_source_read_result_profile(
        result, amendment_id=amendment_id
    )
    xml_bytes, witness, _admission = _consume_staged_source_result(
        validated, amendment_id=amendment_id
    )
    if not isinstance(witness, SourceWitness):
        raise FiStagedSourceBindingInvalid(
            "FI staged source witness must be exactly SourceWitness"
        )
    return xml_bytes, witness
