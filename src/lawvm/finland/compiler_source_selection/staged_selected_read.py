"""Archive I/O adapter for an already-selected compiler source (W3A step 5 prep).

Calls ``read_source_staged`` only for the selected amendment id. Does not
reselect, consult oracle cutoffs, or edit ``process_pipeline``. Alternate
revisions are never requested.
"""

from typing import Protocol

from lawvm.core.source_read_result import (
    SourceReadProduced,
    SourceReadResult,
    SourceReadUnavailable,
)
from lawvm.core.source_witness import DigestWitness, SourceWitness
from lawvm.finland.compiler_source_selection.selected_read import (
    SelectedSourceAttemptOutcome,
    SelectedSourceReadAccount,
    SelectedSourceReadAttempt,
    SelectedSourceReadRequest,
    bind_selected_source_read,
)
from lawvm.finland.source_model import content_digest_witness
from lawvm.finland.transparent_store import (
    FiStagedSourceBindingInvalid,
    validate_fi_staged_source_binding,
)


class SupportsStagedSourceRead(Protocol):
    def read_source_staged(self, sid: str) -> SourceReadResult: ...


def _attempt_from_staged_result(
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
    if isinstance(result.value, SourceReadUnavailable):
        return SelectedSourceReadAttempt(
            replica_id=replica_id,
            selected_amendment_id=selected_id,
            expected_digest=request.expected_content_digest,
            observed_digest=None,
            outcome=SelectedSourceAttemptOutcome.UNAVAILABLE,
        )
    if not isinstance(result.value, SourceReadProduced):
        return SelectedSourceReadAttempt(
            replica_id=replica_id,
            selected_amendment_id=selected_id,
            expected_digest=request.expected_content_digest,
            observed_digest=None,
            outcome=SelectedSourceAttemptOutcome.CONTRADICTED,
        )

    source_bytes = result.value.data
    observed = content_digest_witness(source_bytes).digest
    witnesses = result.account.evidence.witnesses
    if len(witnesses) != 1 or not isinstance(witnesses[0], SourceWitness):
        return SelectedSourceReadAttempt(
            replica_id=replica_id,
            selected_amendment_id=selected_id,
            expected_digest=request.expected_content_digest,
            observed_digest=observed,
            outcome=SelectedSourceAttemptOutcome.CONTRADICTED,
        )
    witness = witnesses[0]
    try:
        validate_fi_staged_source_binding(
            artifact_id=selected_id,
            source_bytes=source_bytes,
            staged_source_witness=witness,
            source_admission=result.account.authority.source_admission,
        )
    except FiStagedSourceBindingInvalid:
        return SelectedSourceReadAttempt(
            replica_id=replica_id,
            selected_amendment_id=selected_id,
            expected_digest=request.expected_content_digest,
            observed_digest=observed,
            outcome=SelectedSourceAttemptOutcome.CONTRADICTED,
        )
    if witness.digest is None or not isinstance(witness.digest, DigestWitness):
        return SelectedSourceReadAttempt(
            replica_id=replica_id,
            selected_amendment_id=selected_id,
            expected_digest=request.expected_content_digest,
            observed_digest=observed,
            outcome=SelectedSourceAttemptOutcome.CONTRADICTED,
        )
    if witness.digest.digest != observed:
        return SelectedSourceReadAttempt(
            replica_id=replica_id,
            selected_amendment_id=selected_id,
            expected_digest=request.expected_content_digest,
            observed_digest=observed,
            outcome=SelectedSourceAttemptOutcome.CONTRADICTED,
        )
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
    """Bind a already-fetched staged result to the selected-read account."""
    attempt = _attempt_from_staged_result(request, result, replica_id=replica_id)
    return bind_selected_source_read(request, (attempt,))


def read_selected_compiler_source_staged(
    store: SupportsStagedSourceRead,
    request: SelectedSourceReadRequest,
    *,
    replica_id: str = "fi_farchive_primary",
) -> SelectedSourceReadAccount:
    """Read exact selected revision bytes via staged corpus I/O (no reselection)."""
    selected_id = request.selected_use.selected_amendment_id
    result = store.read_source_staged(selected_id)
    return bind_selected_compiler_source_from_staged_result(
        request, result, replica_id=replica_id
    )
