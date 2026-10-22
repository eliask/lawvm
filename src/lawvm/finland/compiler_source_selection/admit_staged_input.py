"""Compose staged selected-read + nominal compiler-source input admission.

Observation/handoff prep only — does not construct ProcessAcquisitionContext.
Retains the original SourceReadResult and refusal detail so distinct failure
causes are not collapsed into identical admission objects.
"""

from dataclasses import dataclass

from lawvm.core.source_acquisition import SourceBundleAdmission
from lawvm.core.source_read_result import SourceReadResult
from lawvm.core.source_witness import SourceWitness
from lawvm.finland.compiler_source_selection.compiler_source_input import (
    CompilerSourceInputComputation,
    CompilerSourceInputOutcome,
    build_selected_compiler_source_input,
)
from lawvm.finland.compiler_source_selection.selected_read import (
    SelectedSourceAttemptOutcome,
    SelectedSourceReadOutcome,
    SelectedSourceReadRequest,
    bind_selected_source_read,
)
from lawvm.finland.compiler_source_selection.staged_selected_read import (
    SupportsStagedSourceRead,
    validate_selected_staged_source,
)


@dataclass(frozen=True, slots=True)
class StagedCompilerSourceAdmission:
    """Result of one selected-id staged read + input admission attempt."""

    staged_result_produced: bool
    owned_bytes: bytes | None
    source_witness: SourceWitness | None
    source_admission: SourceBundleAdmission | None
    input_computation: CompilerSourceInputComputation
    staged_result: SourceReadResult
    refusal_kind: str | None
    refusal_detail: str | None


def admit_selected_compiler_source_from_staged_store(
    store: SupportsStagedSourceRead,
    request: SelectedSourceReadRequest,
    *,
    replica_id: str = "fi_farchive_primary",
) -> StagedCompilerSourceAdmission:
    """Read the selected amendment once and admit nominal compiler input."""
    selected_id = request.selected_use.selected_amendment_id
    staged = store.read_source_staged(selected_id)
    validated = validate_selected_staged_source(
        request, staged, replica_id=replica_id
    )
    read_account = bind_selected_source_read(request, (validated.attempt,))

    if (
        validated.attempt.outcome is SelectedSourceAttemptOutcome.PRODUCED
        and read_account.outcome is SelectedSourceReadOutcome.PRODUCED
        and validated.owned_bytes is not None
        and validated.source_witness is not None
    ):
        computation = build_selected_compiler_source_input(
            owned_bytes=validated.owned_bytes,
            source_witness=validated.source_witness,
            read_account=read_account,
        )
        return StagedCompilerSourceAdmission(
            staged_result_produced=True,
            owned_bytes=validated.owned_bytes,
            source_witness=validated.source_witness,
            source_admission=validated.source_admission,
            input_computation=computation,
            staged_result=validated.staged_result,
            refusal_kind=None,
            refusal_detail=None,
        )

    computation = CompilerSourceInputComputation(
        outcome=(
            CompilerSourceInputOutcome.READ_UNAVAILABLE
            if read_account.outcome is SelectedSourceReadOutcome.UNAVAILABLE
            else CompilerSourceInputOutcome.READ_CONTRADICTED
            if read_account.outcome is SelectedSourceReadOutcome.CONTRADICTED
            else CompilerSourceInputOutcome.WITHHELD
        ),
        input=None,
        read_account=read_account,
    )
    return StagedCompilerSourceAdmission(
        staged_result_produced=False,
        owned_bytes=validated.owned_bytes,
        source_witness=validated.source_witness,
        source_admission=validated.source_admission,
        input_computation=computation,
        staged_result=validated.staged_result,
        refusal_kind=validated.refusal_kind,
        refusal_detail=validated.refusal_detail,
    )
