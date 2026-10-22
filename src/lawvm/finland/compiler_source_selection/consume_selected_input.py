"""Build ProcessAcquisitionContext from SelectedCompilerSourceInput (pre-cutover).

Injects verified bound source values into PAC. Retains the caller's
StrictProfile except for isolating raw-source correction disposition
(``allows_source_correction_rules=False``). Does not edit process_pipeline.
"""

from dataclasses import dataclass, replace

from lawvm.core.compile_result import StrictProfile
from lawvm.core.source_acquisition import SourceBundleAdmission
from lawvm.finland.acquisition import amendment_lacks_operative_structure
from lawvm.finland.compiler_source_selection.compiler_source_input import (
    SelectedCompilerSourceInput,
)
from lawvm.finland.frontend_compile import _tree_title
from lawvm.finland.process_acquisition import (
    ProcessAcquisitionContext,
    ProcessAcquisitionResult,
)
from lawvm.finland.process_findings import ProcessFindingRecorder
from lawvm.finland.source_model import content_digest_witness


def isolate_raw_source_correction_disposition(profile: StrictProfile) -> StrictProfile:
    """Keep caller policy; force raw selected bytes retained for first cutover."""
    if profile is None:
        raise TypeError("isolate_raw_source_correction_disposition requires StrictProfile")
    return replace(
        profile,
        name=f"{profile.name}+w3a_raw_selected_source_v0",
        allows_source_correction_rules=False,
    )


@dataclass(frozen=True, slots=True)
class SelectedCompilerSourceConsumeResult:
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
    strict_profile: StrictProfile | None = None,
    finding_recorder: ProcessFindingRecorder | None = None,
    processed_amendment_titles: dict[str, str] | None = None,
) -> ProcessAcquisitionContext:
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
    if selected_input.content_digest_matches_selected_use() is False:
        raise ValueError("SelectedCompilerSourceInput digest disagrees with selected use")
    if source_admission is None:
        raise ValueError(
            "FI selected-input consume requires SourceBundleAdmission "
            "(parallel evidence account bound to the staged read)"
        )
    if strict_profile is None:
        raise ValueError(
            "bound selected consume requires an explicit StrictProfile "
            "(no default substitution)"
        )

    recorder = finding_recorder or ProcessFindingRecorder(process_findings=[])
    return ProcessAcquisitionContext(
        amendment_id=selected_input.selected_use.selected_amendment_id,
        parent_id=parent_id,
        parent_title=parent_title,
        parent_issue_date=parent_issue_date,
        xml_bytes=bytes(selected_input.owned_bytes),
        strict_profile=isolate_raw_source_correction_disposition(strict_profile),
        processed_amendment_titles={}
        if processed_amendment_titles is None
        else processed_amendment_titles,
        effect_relation_signals=[],
        finding_recorder=recorder,
        record_finding=recorder.record,
        replay_print=lambda _msg: None,
        tree_title=_tree_title,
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
    strict_profile: StrictProfile | None = None,
    finding_recorder: ProcessFindingRecorder | None = None,
    processed_amendment_titles: dict[str, str] | None = None,
    run_acquire: bool = True,
) -> SelectedCompilerSourceConsumeResult:
    context = process_acquisition_context_from_selected_input(
        selected_input,
        parent_id=parent_id,
        parent_title=parent_title,
        parent_issue_date=parent_issue_date,
        source_admission=source_admission,
        strict_profile=strict_profile,
        finding_recorder=finding_recorder,
        processed_amendment_titles=processed_amendment_titles,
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
                "under raw-selected-source disposition"
            )
        if acquisition.source_model.source_bytes != context.xml_bytes:
            raise ValueError("acquire() source_model bytes drifted from PAC xml_bytes")
    return SelectedCompilerSourceConsumeResult(
        context=context,
        acquisition=acquisition,
        pre_acquire_byte_digest=pre_digest,
        post_acquire_source_digest=post_digest,
    )
