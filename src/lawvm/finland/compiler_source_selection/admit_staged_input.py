"""Compose staged selected-read + nominal compiler-source input admission.

Observation/handoff prep only — does not construct ProcessAcquisitionContext.
"""

from dataclasses import dataclass

from lawvm.core.source_acquisition import SourceBundleAdmission
from lawvm.core.source_read_result import SourceReadProduced
from lawvm.core.source_witness import SourceWitness
from lawvm.finland.compiler_source_selection.compiler_source_input import (
    CompilerSourceInputComputation,
    CompilerSourceInputOutcome,
    build_selected_compiler_source_input,
)
from lawvm.finland.compiler_source_selection.selected_read import (
    SelectedSourceReadOutcome,
    SelectedSourceReadRequest,
)
from lawvm.finland.compiler_source_selection.staged_selected_read import (
    SupportsStagedSourceRead,
    bind_selected_compiler_source_from_staged_result,
)


@dataclass(frozen=True, slots=True)
class StagedCompilerSourceAdmission:
    """Result of one selected-id staged read + input admission attempt."""

    staged_result_produced: bool
    owned_bytes: bytes | None
    source_witness: SourceWitness | None
    source_admission: SourceBundleAdmission | None
    input_computation: CompilerSourceInputComputation


def admit_selected_compiler_source_from_staged_store(
    store: SupportsStagedSourceRead,
    request: SelectedSourceReadRequest,
    *,
    replica_id: str = "fi_farchive_primary",
) -> StagedCompilerSourceAdmission:
    """Read the selected amendment once and admit nominal compiler input."""
    selected_id = request.selected_use.selected_amendment_id
    staged = store.read_source_staged(selected_id)
    read_account = bind_selected_compiler_source_from_staged_result(
        request, staged, replica_id=replica_id
    )

    if (
        read_account.outcome is SelectedSourceReadOutcome.PRODUCED
        and isinstance(staged.value, SourceReadProduced)
        and staged.account.evidence.witnesses
    ):
        witness0 = staged.account.evidence.witnesses[0]
        if isinstance(witness0, SourceWitness):
            owned = staged.value.data
            computation = build_selected_compiler_source_input(
                owned_bytes=owned,
                source_witness=witness0,
                read_account=read_account,
            )
            admission = staged.account.authority.source_admission
            return StagedCompilerSourceAdmission(
                staged_result_produced=True,
                owned_bytes=owned,
                source_witness=witness0,
                source_admission=admission if isinstance(admission, SourceBundleAdmission) else None,
                input_computation=computation,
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
        owned_bytes=None,
        source_witness=None,
        source_admission=None,
        input_computation=computation,
    )
