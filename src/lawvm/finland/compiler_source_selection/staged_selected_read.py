"""Archive I/O adapter for an already-selected compiler source (W3A).

Uses the maintained process_pipeline staged-result validation *and* the
maintained source-identity validator so blocking residuals, producer-profile
failures, and witness/admission substitutions cannot yield a clean consumable
input. Calls ``read_source_staged`` only for the selected amendment id.
"""

from dataclasses import dataclass
from typing import Protocol

from lawvm.core.source_acquisition import SourceBundleAdmission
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
    _verify_staged_source_identity,
)
from lawvm.finland.source_model import content_digest_witness
from lawvm.finland.transparent_store import FiStagedSourceBindingInvalid


class SupportsStagedSourceRead(Protocol):
    def read_source_staged(self, sid: str) -> SourceReadResult: ...


@dataclass(frozen=True, slots=True)
class ValidatedStagedSourceAttempt:
    """One validated attempt plus retained source account / refusal detail."""

    attempt: SelectedSourceReadAttempt
    staged_result: SourceReadResult
    owned_bytes: bytes | None
    source_witness: SourceWitness | None
    source_admission: SourceBundleAdmission | None
    refusal_kind: str | None
    refusal_detail: str | None


def _attempt_from_validated_staged_result(
    request: SelectedSourceReadRequest,
    result: SourceReadResult,
    *,
    replica_id: str,
) -> ValidatedStagedSourceAttempt:
    selected_id = request.selected_use.selected_amendment_id
    expected = request.expected_content_digest

    def _contradicted(
        *,
        observed: str | None,
        refusal_kind: str,
        refusal_detail: str,
        owned: bytes | None = None,
        witness: SourceWitness | None = None,
        admission: SourceBundleAdmission | None = None,
    ) -> ValidatedStagedSourceAttempt:
        return ValidatedStagedSourceAttempt(
            attempt=SelectedSourceReadAttempt(
                replica_id=replica_id,
                selected_amendment_id=selected_id
                if result.claim.request_id == selected_id
                else result.claim.request_id,
                expected_digest=expected,
                observed_digest=observed,
                outcome=SelectedSourceAttemptOutcome.CONTRADICTED,
            ),
            staged_result=result,
            owned_bytes=owned,
            source_witness=witness,
            source_admission=admission,
            refusal_kind=refusal_kind,
            refusal_detail=refusal_detail,
        )

    if result.claim.request_id != selected_id:
        return _contradicted(
            observed=None,
            refusal_kind="request_id_mismatch",
            refusal_detail=(
                f"staged claim request_id {result.claim.request_id!r} "
                f"!= selected {selected_id!r}"
            ),
        )

    # Closed FI-only profile for this seam: refuse unsupported expressions
    # before byte admission (Astra residual: SV use + FI bytes).
    if request.selected_use.expression_language != "fi":
        return _contradicted(
            observed=None,
            refusal_kind="unsupported_expression_language",
            refusal_detail=(
                "W3A v0 staged admission accepts only expression_language='fi'; "
                f"got {request.selected_use.expression_language!r}"
            ),
        )

    try:
        validated = _validate_source_read_result_profile(
            result, amendment_id=selected_id
        )
    except FiStagedSourceBindingInvalid as exc:
        observed = None
        if isinstance(result.value, SourceReadProduced):
            observed = content_digest_witness(result.value.data).digest
        return _contradicted(
            observed=observed,
            refusal_kind="provider_profile_invalid",
            refusal_detail=str(exc),
        )

    if isinstance(validated.value, SourceReadUnavailable):
        return ValidatedStagedSourceAttempt(
            attempt=SelectedSourceReadAttempt(
                replica_id=replica_id,
                selected_amendment_id=selected_id,
                expected_digest=expected,
                observed_digest=None,
                outcome=SelectedSourceAttemptOutcome.UNAVAILABLE,
            ),
            staged_result=validated,
            owned_bytes=None,
            source_witness=None,
            source_admission=None,
            refusal_kind=str(validated.value.disposition),
            refusal_detail=validated.value.reason,
        )

    try:
        xml_bytes, witness, admission = _consume_staged_source_result(
            validated, amendment_id=selected_id
        )
    except FiStagedSourceBindingInvalid as exc:
        observed = None
        if isinstance(validated.value, SourceReadProduced):
            observed = content_digest_witness(validated.value.data).digest
        return _contradicted(
            observed=observed,
            refusal_kind="staged_account_invalid",
            refusal_detail=str(exc),
        )

    if not isinstance(witness, SourceWitness):
        return _contradicted(
            observed=content_digest_witness(xml_bytes).digest,
            refusal_kind="witness_type_invalid",
            refusal_detail="FI staged source witness must be exactly SourceWitness",
            owned=xml_bytes,
        )

    try:
        _verify_staged_source_identity(
            amendment_id=selected_id,
            source_bytes=xml_bytes,
            read_witness=witness,
            admission=admission if isinstance(admission, SourceBundleAdmission) else None,
        )
    except FiStagedSourceBindingInvalid as exc:
        return _contradicted(
            observed=content_digest_witness(xml_bytes).digest,
            refusal_kind="source_identity_invalid",
            refusal_detail=str(exc),
            owned=xml_bytes,
            witness=witness,
            admission=admission if isinstance(admission, SourceBundleAdmission) else None,
        )

    observed = content_digest_witness(xml_bytes).digest
    return ValidatedStagedSourceAttempt(
        attempt=SelectedSourceReadAttempt(
            replica_id=replica_id,
            selected_amendment_id=selected_id,
            expected_digest=expected,
            observed_digest=observed,
            outcome=SelectedSourceAttemptOutcome.PRODUCED,
        ),
        staged_result=validated,
        owned_bytes=xml_bytes,
        source_witness=witness,
        source_admission=admission if isinstance(admission, SourceBundleAdmission) else None,
        refusal_kind=None,
        refusal_detail=None,
    )


def bind_selected_compiler_source_from_staged_result(
    request: SelectedSourceReadRequest,
    result: SourceReadResult,
    *,
    replica_id: str = "fi_farchive_primary",
) -> SelectedSourceReadAccount:
    validated = _attempt_from_validated_staged_result(
        request, result, replica_id=replica_id
    )
    return bind_selected_source_read(request, (validated.attempt,))


def validate_selected_staged_source(
    request: SelectedSourceReadRequest,
    result: SourceReadResult,
    *,
    replica_id: str = "fi_farchive_primary",
) -> ValidatedStagedSourceAttempt:
    """Public retained-account validation for admission composition."""
    return _attempt_from_validated_staged_result(
        request, result, replica_id=replica_id
    )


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
    xml_bytes, witness, admission = _consume_staged_source_result(
        validated, amendment_id=amendment_id
    )
    if not isinstance(witness, SourceWitness):
        raise FiStagedSourceBindingInvalid(
            "FI staged source witness must be exactly SourceWitness"
        )
    _verify_staged_source_identity(
        amendment_id=amendment_id,
        source_bytes=xml_bytes,
        read_witness=witness,
        admission=admission if isinstance(admission, SourceBundleAdmission) else None,
    )
    return xml_bytes, witness
