"""Finnish source attribution for an exact checked permanent section read."""

from collections import Counter
from dataclasses import dataclass, replace
from datetime import date
from enum import Enum
from hashlib import sha256
from typing import TYPE_CHECKING

from lawvm.core.ir import IRNode, LegalAddress
from lawvm.core.selected_legal_state_cut import (
    BaseOriginUnavailable,
    CandidateDisposition,
    CheckedBaseLegalState,
    LocusOutcome,
)
from lawvm.core.source_locator import SourceLocator
from lawvm.core.timeline_occurrence import (
    CommittedContributionVersionProducer,
    TimelineProducedVersionOutputRole,
    TimelineProducedVersionRow,
)
from lawvm.core.timeline_results import TimelineCommittedVersionInput, TimelineParentCheckedCompositionRelation
from lawvm.core.tree_ops import resolve
from lawvm.finland import replay_entrypoint
from lawvm.finland.archive_store import statute_url
from lawvm.finland.corrigendum import BaseSourceCorrectionDisposition
from lawvm.finland.enactment_genesis.body_fragment_composition import FragmentTemporalClaimKind
from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
    CheckedFinlandBaseOrigin,
    checked_commencement,
)
from lawvm.finland.parser_operation_partition_check import ParserOperationPartitionAgreement
from lawvm.finland.replay_products import checked_replace_source_locator_provider
from lawvm.finland.replay_request import ReplayXmlRequest
from lawvm.finland.statute import ReplayResult, StatuteContext
from lawvm.finland.transparent_direct_section_family_assembly import (
    TransparentFamilyAssemblyEvaluation,
    TransparentFamilyRouteMembership,
)

if TYPE_CHECKING:
    from lawvm.finland.original_enactment_source_completeness.absence import (
        CapturedOriginalAbsenceAssessment,
        CapturedOriginalPopulation,
        CapturedReadCompartmentAssessment,
    )


class CheckedPermanentSectionUnavailable(ValueError):
    """The positive projection could not be established; no compatibility permission."""


def _is_direct_section(address: LegalAddress) -> bool:
    return len(address.path) == 1 and address.path[0][0] == "section" and address == LegalAddress(path=address.path)


class OutsidePermanentSectionProfile(Enum):
    """Affirmative nonmembership, distinct from unavailable proof."""

    ADDRESS = "not_an_exact_direct_body_section"
    SOURCE_SHAPE = "checked_outside_direct_section_source_family"
    BEFORE_COMMENCEMENT = "before_checked_original_commencement"
    TEMPORARY = "checked_temporary_replacement"
    MIXED_HISTORY = "checked_nonreplacement_history"


class _OutsideBeforeSelection(Exception):
    """Return a source-owned nonmembership decision before constructing a cut."""

    def __init__(self, reason: OutsidePermanentSectionProfile):
        super().__init__(reason.value)
        self.reason = reason


def _checked_main_original(
    *, work_id: str, payload: bytes, assessment: "CapturedOriginalAbsenceAssessment | None",
    origin: CheckedFinlandBaseOrigin | None, base: CheckedBaseLegalState | BaseOriginUnavailable | None,
) -> "CapturedReadCompartmentAssessment":
    if assessment is None or assessment.assessment.work_id != work_id:
        raise CheckedPermanentSectionUnavailable("checked_main_original_unavailable")
    originals = [
        row for row in assessment.reads if row.locator == statute_url(work_id) and row.declared_language == "fin"
    ]
    correction = assessment.base_source_correction
    if len(originals) != 1 or (
        correction is not None and correction.disposition is not BaseSourceCorrectionDisposition.UNCHANGED
    ):
        raise CheckedPermanentSectionUnavailable("checked_main_original_unavailable")
    original = originals[0]
    digest = sha256(payload).hexdigest()
    if original.owned_bytes != payload or original.content_digest != digest:
        raise CheckedPermanentSectionUnavailable("checked_main_original_revision_unavailable")
    if (
        type(origin) is not CheckedFinlandBaseOrigin or type(base) is not CheckedBaseLegalState
        or base.origin_root != origin.origin_root or origin.work_id != work_id
        or origin.source_regime.fin_main_xml_digest != digest
    ):
        raise CheckedPermanentSectionUnavailable("checked_main_original_origin_unavailable")
    return original


def _check_original_boundary(
    evaluation: TransparentFamilyAssemblyEvaluation, *, population: "CapturedOriginalPopulation | None",
    context: StatuteContext, work_id: str, as_of: str | None, address: LegalAddress,
) -> None:
    """Use this attempt's original-source decision before requiring a positive cut."""
    payload = context.operative_body_xml_bytes
    if (
        not as_of or not _is_direct_section(address) or population is None
        or population.work_id != work_id or evaluation.binding.work_id != work_id
    ):
        raise CheckedPermanentSectionUnavailable("checked_original_request_binding_unavailable")
    captured = [
        row for query in population.queries for row in query.reads if row.locator == statute_url(work_id)
    ]
    if len(captured) != 1 or captured[0].owned_bytes != payload:
        raise CheckedPermanentSectionUnavailable("checked_main_original_capture_unavailable")
    if evaluation.route is TransparentFamilyRouteMembership.OUTSIDE_FAMILY:
        if evaluation.binding.content_digest != sha256(payload).hexdigest():
            raise CheckedPermanentSectionUnavailable("checked_main_original_revision_unavailable")
        raise _OutsideBeforeSelection(OutsidePermanentSectionProfile.SOURCE_SHAPE)
    if evaluation.checked_origin is None:
        raise CheckedPermanentSectionUnavailable(evaluation.reason_code)
    original = _checked_main_original(
        work_id=work_id, payload=payload, assessment=evaluation.original_source_absence,
        origin=evaluation.checked_origin, base=evaluation.checked_base_premise,
    )
    if original.read is not captured[0]:
        raise CheckedPermanentSectionUnavailable("checked_main_original_capture_unavailable")
    origin, planned, crosswalk = (
        evaluation.checked_origin, evaluation.planned_genesis_origin, evaluation.genesis_base_seed_crosswalk,
    )
    commencement = checked_commencement(origin)
    if (
        commencement is None or evaluation.checked_commencement != commencement or planned is None
        or planned.single_wave_instant() != commencement
        or planned.programme_reference_root != origin.programme.reference_root
        or crosswalk is None or crosswalk.checked_origin_root != origin.origin_root
        or crosswalk.origin_root != planned.origin_root
    ):
        raise CheckedPermanentSectionUnavailable("checked_original_commencement_unavailable")
    if date.fromisoformat(as_of) < date.fromisoformat(commencement):
        raise _OutsideBeforeSelection(OutsidePermanentSectionProfile.BEFORE_COMMENCEMENT)


@dataclass(frozen=True, slots=True, kw_only=True)
class CheckedPermanentSectionProjection:
    read: replay_entrypoint._CheckedDatedWholeWork
    section: IRNode
    output: TimelineProducedVersionRow
    locator: SourceLocator


def _project_checked_permanent_section(
    result: ReplayResult, *, request: ReplayXmlRequest, address: LegalAddress,
) -> CheckedPermanentSectionProjection | OutsidePermanentSectionProfile:
    """Project a named section from the dated-show receiver without selecting again."""
    if not _is_direct_section(address):
        return OutsidePermanentSectionProfile.ADDRESS

    read = replay_entrypoint._receive_checked_dated_whole_work(result, request=request)
    if read is None:
        raise CheckedPermanentSectionUnavailable("checked_dated_cut_unavailable")
    work_id = read.request.work_id
    origin = read.original_origin
    original = _checked_main_original(
        work_id=work_id, payload=read.context.operative_body_xml_bytes, assessment=read.original,
        origin=origin, base=read.request.base,
    )
    assert origin is not None  # The exact base/origin relation was checked above.
    commencement = checked_commencement(origin)
    if commencement is None or date.fromisoformat(read.request.instant) < date.fromisoformat(commencement):
        raise CheckedPermanentSectionUnavailable("checked_original_commencement_unavailable")
    receiving = read.request.receiving_subject
    assert receiving is not None  # The dated receiver checked this exact binding.
    history = receiving.compiled.history_input
    if type(history) is not TimelineParentCheckedCompositionRelation:
        raise CheckedPermanentSectionUnavailable("checked_replacement_history_unavailable")
    composition = history.composition
    if composition.sibling_source_negative is not None or any(
        interval.operation_occurrence_roots
        or interval.migration_event_occurrence_roots
        or interval.temporal_event_occurrence_roots
        for interval in composition.ordinary_intervals
    ):
        return OutsidePermanentSectionProfile.MIXED_HISTORY

    writes = result.products._installed_checked_replace_writes
    terminals = tuple(terminal for wave in composition.waves for terminal in wave.account.member_terminals)
    if (
        not isinstance(writes, tuple) or not writes
        or any(type(terminal) is not TimelineCommittedVersionInput for terminal in terminals)
        or Counter(id(write.terminal) for write in writes) != Counter(map(id, terminals))
    ):
        raise CheckedPermanentSectionUnavailable("checked_replace_write_population_unavailable")

    outputs = receiving.compiled.finish_bundle.produced_version_population.rows
    output_ids = {id(output) for output in outputs}
    read_ids = {id(source) for source in read.run_account.source_read_results}
    partitions: dict[int, ParserOperationPartitionAgreement] = {}
    counts: Counter[int] = Counter()
    for write in writes:
        partition = write.parser_partition
        producer = write.output.producer
        if (
            type(partition) is not ParserOperationPartitionAgreement
            or partition.evidence.inputs.consumed_staged_read is not write.source_read
            or id(write.source_read) not in read_ids
            or id(write.output) not in output_ids
            or type(producer) is not CommittedContributionVersionProducer
            or producer.contribution_occurrence_root != write.terminal.contribution_occurrence_root
            or write.output.address.path != write.terminal.resolved_target_path
        ):
            raise CheckedPermanentSectionUnavailable("checked_replace_partition_custody_unavailable")
        revision = partition.evidence.inputs.source_revision
        if revision is None or revision.manifestation.raw_witness_hash != write.source_occurrence.source_revision_id:
            raise CheckedPermanentSectionUnavailable("checked_replace_revision_unavailable")
        partitions[id(partition)] = partition
        counts[id(partition)] += 1
    if {id(write.source_read) for write in writes} != read_ids or any(
        partition.ordinary_operations or len(partition.selected_operations) != counts[key]
        for key, partition in partitions.items()
    ):
        raise CheckedPermanentSectionUnavailable("checked_replace_partition_population_unavailable")

    if any(write.terminal.source_expiry for write in writes):
        return OutsidePermanentSectionProfile.TEMPORARY
    if any(
        write.output.final_version.applicability or write.output.final_version.expires
        or write.output.final_version.variant_kind != "permanent"
        for write in writes
    ):
        raise CheckedPermanentSectionUnavailable("checked_permanent_version_unavailable")

    closure = origin.source_owned_closure
    if not closure.closed or closure.represented_conditions or any(
        fact.claim_kind is FragmentTemporalClaimKind.SOURCE_FIXED_DATE_EXPIRY for fact in closure.fixed_dates
    ):
        raise CheckedPermanentSectionUnavailable("checked_permanent_original_unavailable")

    loci = [row for row in read.selection.cut.loci if row.address == address]
    if len(loci) != 1:
        raise CheckedPermanentSectionUnavailable("checked_section_locus_unavailable")
    locus = loci[0]
    winner_ids = {row.output_occurrence_id for row in locus.candidates
                  if row.disposition is CandidateDisposition.ELIGIBLE_SELECTED}
    winners = [row for row in outputs if row.output_key.key_root in winner_ids]
    section = resolve(read.selection.value.body, address.path)
    if len(winner_ids) != 1 or len(winners) != 1 or section is None:
        raise CheckedPermanentSectionUnavailable("checked_section_winner_unavailable")
    output = winners[0]
    if output.address != address or output.final_version.content != section:
        raise CheckedPermanentSectionUnavailable("checked_section_winner_disagrees_with_body")

    if (locus.outcome is LocusOutcome.RETAIN_BASE_STATE
        and output.output_role is TimelineProducedVersionOutputRole.BASE_STRUCTURAL_SEED):
        assert original.content_digest is not None  # The captured digest matched the exact original bytes.
        locator = SourceLocator(
            jurisdiction="fi", artifact_kind="base_statute_xml", statute_id=work_id,
            source_id=f"finlex:base_statute_xml:{work_id}", document_uri=statute_url(work_id),
            artifact_digest=original.content_digest, artifact_digest_algorithm="sha256",
            normalization_policy="finlex_statute_document_locator.v1",
            detail={"precision": "document", "hash_role": "excluded_from_derived_state_hash"},
        )
    elif locus.outcome is LocusOutcome.SELECTED_VERSION and any(write.output is output for write in writes):
        locate = checked_replace_source_locator_provider(result.products, read.run_account.source_read_results)
        locator = locate(address, output.final_version) if locate is not None else None
        if locator is None:
            raise CheckedPermanentSectionUnavailable("checked_replace_locator_unavailable")
    else:
        raise CheckedPermanentSectionUnavailable("checked_section_origin_unavailable")
    return CheckedPermanentSectionProjection(read=read, section=section, output=output, locator=locator)


def _read_checked_permanent_section(
    *, request: ReplayXmlRequest, address: LegalAddress,
) -> CheckedPermanentSectionProjection | OutsidePermanentSectionProfile:
    if not _is_direct_section(address):
        return OutsidePermanentSectionProfile.ADDRESS
    try:
        result = replay_entrypoint._attempt_checked_dated_replay(
            request=replace(request, _checked_permanent_section_address=address),
        )
    except _OutsideBeforeSelection as outside:
        return outside.reason
    if result is None:
        raise CheckedPermanentSectionUnavailable("checked_permanent_replay_unavailable")
    projection = _project_checked_permanent_section(result, request=request, address=address)
    if isinstance(projection, OutsidePermanentSectionProfile):
        return projection
    custody = result.products._checked_dated_cut_custody
    if (
        custody is None or projection.read.request is not custody.request
        or projection.read.selection is not custody.outcome
        or projection.read.original is not custody.original
        or projection.read.context is not custody.context
        or projection.read.run_account is not result.run_account
    ):
        raise CheckedPermanentSectionUnavailable("checked_permanent_read_custody_unavailable")
    return projection
