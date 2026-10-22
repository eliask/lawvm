"""Build ProcessAcquisitionContext from SelectedCompilerSourceInput (pre-cutover).

Observation / handoff seam only. Does not edit process_pipeline, does not
delete amendment_selection choosers, and does not re-open the archive.
``acquire()`` may still apply corrigendum under permissive profiles; the W3A
consume profile retains raw selected bytes.
"""

from dataclasses import dataclass

from lawvm.core.compile_result import StrictProfile
from lawvm.core.source_acquisition import SourceBundleAdmission
from lawvm.finland.acquisition import amendment_lacks_operative_structure
from lawvm.finland.compiler_source_selection.compiler_source_input import (
    SelectedCompilerSourceInput,
)
from lawvm.finland.process_acquisition import (
    ProcessAcquisitionContext,
    ProcessAcquisitionResult,
)
from lawvm.finland.process_findings import ProcessFindingRecorder
from lawvm.finland.source_model import content_digest_witness


W3A_SELECTED_INPUT_STRICT_PROFILE = StrictProfile(
    name="finland_w3a_selected_compiler_input_v0",
    requires_explicit_effective_date=False,
    allows_target_guessing=False,
    allows_omission_expansion=False,
    allows_uncovered_body_recovery=False,
    allows_fallback_whole_section_replace=False,
    allows_estimated_dates=True,
    allows_context_dependent_anchor_resolution=False,
    allows_word_substitution=True,
    allows_source_correction_rules=False,
)


@dataclass(frozen=True, slots=True)
class SelectedCompilerSourceConsumeResult:
    """PAC construction + optional acquire under the W3A selected-input profile."""

    context: ProcessAcquisitionContext
    acquisition: ProcessAcquisitionResult | None
    pre_acquire_byte_digest: str
    post_acquire_source_digest: str | None


def process_acquisition_context_from_selected_input(
    selected_input: SelectedCompilerSourceInput,
    *,
    parent_id: str,
    parent_title: str = "",
    parent_issue_date: str = "",
    source_admission: SourceBundleAdmission | None = None,
) -> ProcessAcquisitionContext:
    """Construct PAC from nominal selected input without archive re-read.

    ``xml_bytes`` is a copy of owned bytes so later corrigendum disposition
    cannot mutate the caller's SelectedCompilerSourceInput buffer identity.
    """
    if selected_input.selected_use.work_binding_affected != parent_id:
        raise ValueError(
            "parent_id must equal selected use affected work binding: "
            f"{parent_id!r} != {selected_input.selected_use.work_binding_affected!r}"
        )
    if (
        selected_input.observed_content_digest
        != content_digest_witness(selected_input.owned_bytes).digest
    ):
        raise ValueError("SelectedCompilerSourceInput owned bytes disagree with observed digest")
    if selected_input.observed_content_digest != selected_input.expected_content_digest:
        raise ValueError("SelectedCompilerSourceInput expected/observed digest disagree")

    finding_recorder = ProcessFindingRecorder(process_findings=[])
    return ProcessAcquisitionContext(
        amendment_id=selected_input.selected_use.selected_amendment_id,
        parent_id=parent_id,
        parent_title=parent_title,
        parent_issue_date=parent_issue_date,
        xml_bytes=bytes(selected_input.owned_bytes),
        strict_profile=W3A_SELECTED_INPUT_STRICT_PROFILE,
        processed_amendment_titles={},
        effect_relation_signals=[],
        finding_recorder=finding_recorder,
        record_finding=finding_recorder.record,
        replay_print=lambda _msg: None,
        tree_title=lambda _tree: "",
        amendment_lacks_operative_structure=amendment_lacks_operative_structure,
        source_read_witness=selected_input.source_witness,
        source_admission=source_admission,
    )


def consume_selected_compiler_source_input(
    selected_input: SelectedCompilerSourceInput,
    *,
    parent_id: str,
    parent_title: str = "",
    parent_issue_date: str = "",
    source_admission: SourceBundleAdmission | None = None,
    run_acquire: bool = True,
) -> SelectedCompilerSourceConsumeResult:
    """Build PAC from selected input and optionally run acquire()."""
    context = process_acquisition_context_from_selected_input(
        selected_input,
        parent_id=parent_id,
        parent_title=parent_title,
        parent_issue_date=parent_issue_date,
        source_admission=source_admission,
    )
    pre_digest = content_digest_witness(context.xml_bytes).digest
    if pre_digest != selected_input.observed_content_digest:
        raise ValueError("PAC xml_bytes digest drifted from SelectedCompilerSourceInput")

    acquisition: ProcessAcquisitionResult | None = None
    post_digest: str | None = None
    if run_acquire:
        acquisition = context.acquire()
        source_digest = acquisition.source_model.source_digest
        post_digest = source_digest.digest if source_digest is not None else None
        if post_digest != selected_input.observed_content_digest:
            raise ValueError(
                "acquire() source digest drifted from SelectedCompilerSourceInput "
                "under W3A selected-input strict profile"
            )
    return SelectedCompilerSourceConsumeResult(
        context=context,
        acquisition=acquisition,
        pre_acquire_byte_digest=pre_digest,
        post_acquire_source_digest=post_digest,
    )
