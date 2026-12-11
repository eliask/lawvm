"""Finnish source attribution for an exact checked permanent section read."""

from collections import Counter
from dataclasses import dataclass
from datetime import date
from enum import Enum
from hashlib import sha256
from typing import TYPE_CHECKING, final

from lawvm.core.ir import IRNode, LegalAddress
from lawvm.core.provenance import MigrationEvent
from lawvm.core.selected_legal_state_cut import (
    BaseOriginUnavailable,
    CandidateDisposition,
    CheckedBaseLegalState,
    CutLocus,
    LocusOutcome,
    _check_selected_legal_state_admitted,
)
from lawvm.core.source_locator import SourceLocator
from lawvm.core.source_read_result import SourceReadProduced
from lawvm.core.timeline_occurrence import (
    BaseVersionProducer,
    CommittedContributionVersionProducer,
    TimelineProducedVersionOutputRole,
    TimelineProducedVersionRow,
)
from lawvm.core.timeline_results import TimelineCommittedVersionInput, TimelineParentCheckedCompositionRelation
from lawvm.core.tree_ops import resolve
from lawvm.finland import replay_entrypoint
from lawvm.finland.archive_store import statute_url
from lawvm.finland.corrigendum import BaseSourceCorrectionDisposition
from lawvm.finland.enactment_genesis.body_fragment_composition import (
    FragmentTemporalClaimKind,
    _source_owned_closure_from_account,
)
from lawvm.finland.enactment_genesis.fragment_programme_claims import (
    TEMPORAL_APPLICABILITY_POPULATION,
    AtomDispositionKind,
    CoverageChannel,
    FragmentProgrammeClaimAccount,
    SpanDispositionTerminal,
)
from lawvm.finland.enactment_genesis.operative_source_construction import (
    FPCP_DOMAIN_CONDITION_NO_TEXT_STATE_COMMENCEMENT_V1,
)
from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
    CheckedFinlandBaseOrigin,
    checked_commencement,
)
from lawvm.finland.parser_operation_partition_check import ParserOperationPartitionAgreement
from lawvm.finland.regulated_action_validity import RETAINED_REGULATED_ACTION_CONDITION, TerminalId
from lawvm.finland.replay_products import checked_replace_source_locator_provider
from lawvm.finland.replay_request import ReplayXmlRequest, _StockSectionRead
from lawvm.finland.statute import FiReplayRunStatus, ReplayResult, StatuteContext
from lawvm.finland.transparent_direct_section_family_assembly import (
    TransparentFamilyAssemblyBinding,
    TransparentFamilyAssemblyEvaluation,
    TransparentFamilyRouteMembership,
    _binding_mismatch_fields,
    _CheckedDatedCutCustody,
    _declared_binding,
    protected_family_may_compile_private_history,
)

if TYPE_CHECKING:
    from lawvm.finland.original_enactment_source_completeness.absence import (
        CapturedOriginalAbsenceAssessment,
        CapturedReadCompartmentAssessment,
        ReplayOriginalSourceCapture,
    )
    from lawvm.finland.replay_products import _InstalledCheckedReplaceWrite
    from lawvm.finland.replay_request import _OrdinaryDatedSectionRead


class CheckedPermanentSectionUnavailable(ValueError):
    """The checked answer could not be established; no compatibility permission."""


def _is_direct_section(address: LegalAddress) -> bool:
    return len(address.path) == 1 and address.path[0][0] == "section" and address == LegalAddress(path=address.path)


class OutsidePermanentSectionProfile(Enum):
    """Affirmative nonmembership, distinct from unavailable proof."""

    ADDRESS = "not_an_exact_direct_body_section"
    SOURCE_SHAPE = "checked_outside_direct_section_source_family"
    ORIGINAL_ADDRESS_NOT_ESTABLISHED = "original_address_not_established_before_commencement"
    FIXED_TERM_ORIGINAL = "checked_fixed_term_original"
    TEMPORARY = "checked_temporary_replacement"
    MIXED_HISTORY = "checked_nonreplacement_history"


@dataclass(frozen=True, slots=True, kw_only=True)
class _BoundOutsidePermanentSectionProfile:
    reason: OutsidePermanentSectionProfile
    binding: TransparentFamilyAssemblyBinding
    read: _StockSectionRead


@final
@dataclass(frozen=True, slots=True, kw_only=True, eq=False)
class _CheckedOriginalCommencementAbsence:
    """The checked original establishes this section, but has yet to commence at the read date."""

    read: _StockSectionRead
    binding: TransparentFamilyAssemblyBinding
    commencement: str
    base: CheckedBaseLegalState
    locator: SourceLocator


class _CheckedBeforeSelection(Exception):
    """Carry an already checked terminal out of assembly without selecting a cut."""

    def __init__(self, decision: _BoundOutsidePermanentSectionProfile | _CheckedOriginalCommencementAbsence):
        super().__init__("checked original boundary decided before selection")
        self.decision = decision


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


def _checked_original_document_locator(
    *, work_id: str, original: "CapturedReadCompartmentAssessment",
) -> SourceLocator:
    # The original check admitted this URI and digest from the captured bytes.
    assert original.locator is not None and original.content_digest is not None
    return SourceLocator(
        jurisdiction="fi", artifact_kind="base_statute_xml", statute_id=work_id,
        source_id=f"finlex:base_statute_xml:{work_id}", document_uri=original.locator,
        artifact_digest=original.content_digest, artifact_digest_algorithm="sha256",
        normalization_policy="finlex_statute_document_locator.v1",
        detail={"precision": "document", "hash_role": "excluded_from_derived_state_hash"},
    )


def _require_source_binding(
    *, evaluated: TransparentFamilyAssemblyBinding, expected: TransparentFamilyAssemblyBinding,
) -> None:
    mismatches = _binding_mismatch_fields(declared=evaluated, required=expected)
    if mismatches:
        raise CheckedPermanentSectionUnavailable("binding_profile_or_revision_mismatch: " + ", ".join(mismatches))


def _check_original_boundary(
    evaluation: TransparentFamilyAssemblyEvaluation, *, source: "ReplayOriginalSourceCapture",
    expected: TransparentFamilyAssemblyBinding, context: StatuteContext, read: _StockSectionRead,
) -> None:
    """Require this attempt's source footing before deciding scope or selecting a cut."""
    work_id = read.work_id
    payload = context.operative_body_xml_bytes
    population = source.population
    if population is None or population.work_id != work_id:
        raise CheckedPermanentSectionUnavailable("checked_main_original_capture_unavailable")
    captured = [
        row for query in population.queries for row in query.reads if row.locator == statute_url(work_id)
    ]
    if len(captured) != 1 or captured[0].owned_bytes != payload:
        raise CheckedPermanentSectionUnavailable("checked_main_original_capture_unavailable")
    if source.application is not None and source.application.disposition is not BaseSourceCorrectionDisposition.UNCHANGED:
        raise CheckedPermanentSectionUnavailable("checked_main_original_revision_unavailable")
    _require_source_binding(evaluated=evaluation.binding, expected=expected)
    if evaluation.route not in (TransparentFamilyRouteMembership.IN_FAMILY, TransparentFamilyRouteMembership.OUTSIDE_FAMILY):
        raise CheckedPermanentSectionUnavailable(evaluation.reason_code)
    if evaluation._replay_source is not source:
        raise CheckedPermanentSectionUnavailable("checked_main_original_capture_unavailable")

    def outside(reason: OutsidePermanentSectionProfile) -> _BoundOutsidePermanentSectionProfile:
        return _BoundOutsidePermanentSectionProfile(reason=reason, binding=expected, read=read)

    if evaluation.route is TransparentFamilyRouteMembership.OUTSIDE_FAMILY:
        if (
            evaluation.admission is not None or not evaluation.outside_family_residual_ids
            or evaluation.topology_check_violations or evaluation.genesis_check_violations
        ):
            raise CheckedPermanentSectionUnavailable("checked_structural_nonmembership_unavailable")
        raise _CheckedBeforeSelection(outside(OutsidePermanentSectionProfile.SOURCE_SHAPE))
    if evaluation.checked_origin is None:
        raise CheckedPermanentSectionUnavailable(evaluation.reason_code)
    original = _checked_main_original(
        work_id=work_id, payload=payload, assessment=evaluation.original_source_absence,
        origin=evaluation.checked_origin, base=evaluation.checked_base_premise,
    )
    if original.read is not captured[0]:
        raise CheckedPermanentSectionUnavailable("checked_main_original_capture_unavailable")
    base = evaluation.checked_base_premise
    assert type(base) is CheckedBaseLegalState  # The original check above admitted this premise.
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
    if not protected_family_may_compile_private_history(evaluation):
        raise CheckedPermanentSectionUnavailable(evaluation.reason_code)
    closure = origin.source_owned_closure
    if not closure.closed or closure.represented_conditions:
        raise CheckedPermanentSectionUnavailable("checked_permanent_original_unavailable")
    if date.fromisoformat(read.instant) < date.fromisoformat(commencement):
        # Only an exact section in the checked base supports absence. A miss in
        # that base authorizes compatibility instead of supplying absence evidence.
        if resolve(base.value.body, read.address.path) is None:
            decision = outside(OutsidePermanentSectionProfile.ORIGINAL_ADDRESS_NOT_ESTABLISHED)
        else:
            decision = _CheckedOriginalCommencementAbsence(
                read=read, binding=expected, commencement=commencement, base=base,
                locator=_checked_original_document_locator(work_id=work_id, original=original),
            )
        if read._pre_commencement.decision is not None:
            raise CheckedPermanentSectionUnavailable("checked_commencement_absence_evidence_unavailable")
        read._pre_commencement.decision = decision
        raise _CheckedBeforeSelection(decision)
    expiry_dates = {
        fact.calendar_date for fact in closure.fixed_dates
        if fact.claim_kind is FragmentTemporalClaimKind.SOURCE_FIXED_DATE_EXPIRY
    }
    expiry = evaluation.checked_original_fixed_term_expiry
    if expiry_dates or expiry is not None:
        if (
            expiry is None or expiry.statute_id != work_id or expiry.diagnostics or len(expiry.bounds) != 1
            or expiry.bounds[0].scope != "whole_statute" or expiry.bounds[0].statute_id != work_id
            or expiry.bounds[0].effective != commencement or expiry_dates != {expiry.bounds[0].valid_until}
        ):
            raise CheckedPermanentSectionUnavailable("checked_original_fixed_term_scope_unavailable")
        # The validity owner exposes this extraction only after a base-seed
        # receipt on its own replay. Scope admission does not serve the bound.
        raise _CheckedBeforeSelection(outside(OutsidePermanentSectionProfile.FIXED_TERM_ORIGINAL))


@dataclass(frozen=True, slots=True, kw_only=True)
class CheckedPermanentSectionProjection:
    read: replay_entrypoint._CheckedDatedWholeWork
    section: IRNode
    output: TimelineProducedVersionRow
    locator: SourceLocator


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False, eq=False)
class _CheckedPermanentSectionMiss:
    """Late unresolved arm of one stock read, pending address and coverage checks."""

    read: replay_entrypoint._CheckedDatedWholeWork
    custody: _CheckedDatedCutCustody
    migration_events: tuple[MigrationEvent, ...]


def _checked_section_winner(
    loci: list[CutLocus], outputs: tuple[TimelineProducedVersionRow, ...], body: IRNode,
) -> tuple[IRNode, TimelineProducedVersionRow]:
    """Retrieve the cut's output and node for the independent Core check."""
    if len(loci) != 1:
        raise CheckedPermanentSectionUnavailable("checked_section_locus_unavailable")
    winner_ids = [row.output_occurrence_id for row in loci[0].candidates
                  if row.disposition is CandidateDisposition.ELIGIBLE_SELECTED]
    winners = [row for row in outputs if row.output_key.key_root in winner_ids]
    section = resolve(body, loci[0].address.path)
    if len(winner_ids) != 1 or len(winners) != 1 or section is None:
        raise CheckedPermanentSectionUnavailable("checked_section_winner_unavailable")
    return section, winners[0]


def _receive_checked_replacement_writes(
    read: replay_entrypoint._CheckedDatedWholeWork, *, result: ReplayResult,
) -> "tuple[_InstalledCheckedReplaceWrite, ...] | OutsidePermanentSectionProfile":
    """Receive the complete installed Replace population from this dated attempt."""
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

    return writes


_FIXED_TERM_ORIGINAL_DIGEST = "2b2d7c6dccad582c7532a2a5af2529601d150456e2a216714dd8e06a6d933958"


def _require_checked_fixed_term_section(
    read: replay_entrypoint._CheckedDatedWholeWork, *, result: ReplayResult, custody: _CheckedDatedCutCustody,
) -> None:
    """Qualify the one archived 2021/186 in-term selector before rendering.

    This is exact-source qualification, not a fixed-term read profile. Replace
    the pins when the checked reader can prove the governing validity and full
    history for the requested instant without them.
    """
    amendment_digest = "4d07eeb203510c57edf10ed99d432cad8c56bc1d9bfb68f9f0c668b09fd09b13"
    if read.main_original.content_digest != _FIXED_TERM_ORIGINAL_DIGEST:
        raise CheckedPermanentSectionUnavailable("checked_fixed_term_original_revision_unavailable")

    origin = read.original_origin
    receiving = read.request.receiving_subject
    assert origin is not None and receiving is not None  # Bound by the dated receiver.
    expiry = custody.original_fixed_term_expiry
    receipt = result.products.genesis_base_seed_projection_receipt
    work_id = read.request.work_id
    if (
        expiry is None or expiry is not result.products._checked_original_fixed_term_expiry
        or receipt is None or receipt.base_statute_id != work_id
        or receipt.input_account_root != receiving.compiled.input_account.account_root
        or expiry.statute_id != work_id or expiry.diagnostics or len(expiry.bounds) != 1
    ):
        raise CheckedPermanentSectionUnavailable("checked_fixed_term_validity_unavailable")
    (bound,) = expiry.bounds
    if (
        bound.statute_id != work_id or bound.scope != "whole_statute"
        or bound.source_provision != LegalAddress(path=(("section", "4"),))
        or bound.effective != "2021-03-11" or bound.effective != checked_commencement(origin)
        or bound.valid_until != "2021-04-30" or bound.expires_on != "2021-05-01"
        or not bound.effective <= read.request.instant <= bound.valid_until
        or bound.bound_kind != "stated_expiry" or bound.earlier_termination_possible
        or origin.source_owned_closure.represented_conditions
    ):
        raise CheckedPermanentSectionUnavailable("checked_fixed_term_validity_unavailable")

    population = receiving.original.expected_population
    source_reads = read.run_account.source_read_results
    if (
        read.run_account.status is not FiReplayRunStatus.COMPLETE
        or population.selection_residuals
        or tuple(slot.source_work_id for slot in population.source_slots) != ("2021/194",)
        or len(source_reads) != 1
    ):
        raise CheckedPermanentSectionUnavailable("checked_fixed_term_history_population_unavailable")
    (source,) = source_reads
    if (
        source.claim.request_id != "2021/194" or source.claim.locator != statute_url("2021/194")
        or type(source.value) is not SourceReadProduced
        or sha256(source.value.data).hexdigest() != amendment_digest
    ):
        raise CheckedPermanentSectionUnavailable("checked_fixed_term_amendment_revision_unavailable")
    writes = _receive_checked_replacement_writes(read, result=result)
    if (
        not isinstance(writes, tuple) or len(writes) != 2
        or {write.output.address for write in writes} != {
            LegalAddress(path=(("section", "2"),)), LegalAddress(path=(("section", "3"),)),
        }
        or any(
            write.terminal.transition_instant != bound.effective
            or write.source_occurrence.source_revision_id != f"sha256:{amendment_digest}"
            for write in writes
        )
    ):
        raise CheckedPermanentSectionUnavailable("checked_fixed_term_history_population_unavailable")


def _require_original_wording_conditions(
    origin: CheckedFinlandBaseOrigin, account: FragmentProgrammeClaimAccount,
) -> None:
    """Consume only scope conclusions already checked by the source owners.

    The tail's regulated-action validity has no calendar bounds and applies
    to the actions named there. The four operative conditions govern payment
    and eligibility, including the unresolved Commission proviso. Their
    temporal disposition is only about published text state, not entitlement.
    """
    closure = origin.source_owned_closure
    if (
        not closure.closed or not closure.represented_conditions
        or any(fact.claim_kind is FragmentTemporalClaimKind.SOURCE_FIXED_DATE_EXPIRY for fact in closure.fixed_dates)
        or account.work_id != origin.work_id
        or _source_owned_closure_from_account(account, profile_read=True) != closure
    ):
        raise CheckedPermanentSectionUnavailable("checked_condition_population_unavailable")

    atoms = {atom.atom_id: atom for atom in account.coverage_atoms}
    evidence = {fact.evidence_root for fact in closure.represented_conditions}
    dispositions = tuple(
        row for row in account.atom_dispositions
        if row.relation_id == TEMPORAL_APPLICABILITY_POPULATION and row.witness_root in evidence
    )
    if len(dispositions) != len(evidence) or len({row.atom_id for row in dispositions}) != len(evidence):
        raise CheckedPermanentSectionUnavailable("checked_condition_population_unavailable")
    for row in dispositions:
        atom = atoms.get(row.atom_id)
        if atom is None or atom.revision_id != origin.source_regime.revision_id:
            raise CheckedPermanentSectionUnavailable("checked_condition_revision_unavailable")
        if row.retained_classification == RETAINED_REGULATED_ACTION_CONDITION:
            span = account.span_supersession
            covers = (
                atom.channel is CoverageChannel.ELEMENT_TAIL
                and row.disposition is AtomDispositionKind.RELATION_SPAN_ACCOUNTED and span is not None
                and span.atom_id == atom.atom_id and span.relation_id == row.relation_id
                and span.retained_classification == row.retained_classification
                and span.terminal_id == TerminalId.T_RAV_CHECKED
                and 0 <= span.start < span.end <= atom.text_length
                and row.consumed_span_start is None and row.consumed_span_end is None
                and any(
                    record.atom_id == atom.atom_id and record.relation_id == row.relation_id
                    and record.start == span.start and record.end == span.end
                    and record.grammar_id == span.grammar_id
                    and record.retained_classification == row.retained_classification
                    and record.terminal is SpanDispositionTerminal.CONSTRUCTION_ACCOUNTED and not record.blocks_relation
                    for record in account.span_disposition_records
                )
            )
        else:
            covers = (
                atom.channel is CoverageChannel.ELEMENT_TEXT
                and row.disposition is AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM
                and row.irrelevance_rule_id == FPCP_DOMAIN_CONDITION_NO_TEXT_STATE_COMMENCEMENT_V1
                and (row.consumed_span_start, row.consumed_span_end) == (0, atom.text_length)
            )
        if not covers:
            raise CheckedPermanentSectionUnavailable("checked_condition_wording_scope_unavailable")


def _require_checked_conditioned_original(
    read: replay_entrypoint._CheckedDatedWholeWork, *, result: ReplayResult, intent: "_OrdinaryDatedSectionRead",
    locus: CutLocus, output: TimelineProducedVersionRow,
) -> None:
    """Qualify a retained genesis occurrence after Core verifies the exact cut.

    This is exact-source qualification. Replace the bounded read when the
    general original-applicability owner can prove wording independence.
    """
    origin, receiving = read.original_origin, read.request.receiving_subject
    assert origin is not None and receiving is not None  # The dated receiver checked both.
    custody = intent._conditioned_original.cut
    if (
        custody is None or custody is not result.products._checked_dated_cut_custody
        or custody.request is not read.request or custody.outcome is not read.selection
    ):
        raise CheckedPermanentSectionUnavailable("checked_condition_genesis_custody_unavailable")
    receipt = custody.original_condition_receipt
    if receipt is None or receipt is not result.products.genesis_base_seed_projection_receipt:
        raise CheckedPermanentSectionUnavailable("checked_condition_genesis_custody_unavailable")
    crosswalk = receipt._condition_crosswalk
    account = crosswalk._condition_account if crosswalk is not None else None
    if crosswalk is None or type(account) is not FragmentProgrammeClaimAccount:
        raise CheckedPermanentSectionUnavailable("checked_condition_population_unavailable")
    if crosswalk._condition_origin is not origin:
        raise CheckedPermanentSectionUnavailable("checked_condition_origin_custody_unavailable")
    _require_original_wording_conditions(origin, account)

    version, producer = output.final_version, output.producer
    if (
        locus.outcome is not LocusOutcome.RETAIN_BASE_STATE
        or output.output_role is not TimelineProducedVersionOutputRole.BASE_STRUCTURAL_SEED
        or type(producer) is not BaseVersionProducer
        or producer.base_occurrence_root not in receipt.seeded_occurrence_roots
    ):
        raise CheckedPermanentSectionUnavailable("checked_condition_retained_genesis_winner_unavailable")
    commencement = checked_commencement(origin)
    if (
        commencement is None or version.effective != commencement or commencement > intent.instant
        or version.variant_kind != "permanent" or version.expires or version.applicability
        or not any(binding.base_seed_address == intent.address and binding.wave_instant == commencement
                   for binding in crosswalk.bindings)
    ):
        raise CheckedPermanentSectionUnavailable("checked_condition_genesis_effective_unavailable")

    # The checked composition owns history completeness for this read. The run
    # summary also covers the compatibility PIT projection, which is not an input.
    history = receiving.compiled.history_input
    population = receiving.original.expected_population
    if (
        type(history) is not TimelineParentCheckedCompositionRelation
        or population.selection_residuals or read.selection.cut.active_influence_roots
        or Counter(source.claim.request_id for source in read.run_account.source_read_results)
        != Counter(slot.source_work_id for slot in population.source_slots)
        or any(type(source.value) is not SourceReadProduced for source in read.run_account.source_read_results)
    ):
        raise CheckedPermanentSectionUnavailable("checked_condition_history_unavailable")
    composition = history.composition
    if (
        composition.sibling_source_negative is not None
        or any(interval.operation_occurrence_roots or interval.migration_event_occurrence_roots
               or interval.temporal_event_occurrence_roots for interval in composition.ordinary_intervals)
        or any(
            type(member) is not TimelineCommittedVersionInput or member.source_expiry
            or member.resolved_target_path[:1] == intent.address.path or not member.resolved_target_path
            for wave in composition.waves for member in wave.account.member_terminals
        )
    ):
        raise CheckedPermanentSectionUnavailable("checked_condition_history_dependency_unavailable")


def _project_checked_permanent_section(
    result: ReplayResult, *, request: ReplayXmlRequest, address: LegalAddress,
) -> CheckedPermanentSectionProjection | _CheckedPermanentSectionMiss | OutsidePermanentSectionProfile:
    """Project a section or offer a late miss from the same dated cut."""
    if not _is_direct_section(address):
        return OutsidePermanentSectionProfile.ADDRESS

    read = replay_entrypoint._receive_checked_dated_whole_work(result, request=request)
    if read is None:
        raise CheckedPermanentSectionUnavailable("checked_dated_cut_unavailable")
    work_id = read.request.work_id
    origin = read.original_origin
    original = read.main_original
    assert origin is not None  # The dated receiver checked the exact base/origin relation.
    commencement = checked_commencement(origin)
    if commencement is None or date.fromisoformat(read.request.instant) < date.fromisoformat(commencement):
        raise CheckedPermanentSectionUnavailable("checked_original_commencement_unavailable")
    receiving = read.request.receiving_subject
    assert receiving is not None  # The dated receiver checked this exact binding.
    loci = [row for row in read.selection.cut.loci if row.address == address]
    writes = _receive_checked_replacement_writes(read, result=result)
    if isinstance(writes, OutsidePermanentSectionProfile):
        return writes
    outputs = receiving.compiled.finish_bundle.produced_version_population.rows
    closure = origin.source_owned_closure
    if not closure.closed or closure.represented_conditions or any(
        fact.claim_kind is FragmentTemporalClaimKind.SOURCE_FIXED_DATE_EXPIRY for fact in closure.fixed_dates
    ):
        raise CheckedPermanentSectionUnavailable("checked_permanent_original_unavailable")
    if not loci and request._stock_section_read is not None:
        custody = result.products._checked_dated_cut_custody
        if (
            custody is None or custody.stock_section_read is not request._stock_section_read
            or read.run_account.findings is not result.findings
        ):
            raise CheckedPermanentSectionUnavailable("checked_permanent_read_custody_unavailable")
        return _CheckedPermanentSectionMiss(read=read, custody=custody, migration_events=result.products.migration_events)
    section, output = _checked_section_winner(loci, outputs, read.selection.value.body)
    (locus,) = loci
    if output.address != address or output.final_version.content != section:
        raise CheckedPermanentSectionUnavailable("checked_section_winner_disagrees_with_body")

    if (locus.outcome is LocusOutcome.RETAIN_BASE_STATE
        and output.output_role is TimelineProducedVersionOutputRole.BASE_STRUCTURAL_SEED):
        locator = _checked_original_document_locator(work_id=work_id, original=original)
    elif locus.outcome is LocusOutcome.SELECTED_VERSION and any(write.output is output for write in writes):
        locate = checked_replace_source_locator_provider(result.products, read.run_account.source_read_results)
        locator = locate(address, output.final_version) if locate is not None else None
        if locator is None:
            raise CheckedPermanentSectionUnavailable("checked_replace_locator_unavailable")
    else:
        raise CheckedPermanentSectionUnavailable("checked_section_origin_unavailable")
    return CheckedPermanentSectionProjection(read=read, section=section, output=output, locator=locator)


def _read_checked_permanent_section(
    intent: _StockSectionRead,
) -> (
    CheckedPermanentSectionProjection | _CheckedPermanentSectionMiss | _BoundOutsidePermanentSectionProfile
    | _CheckedOriginalCommencementAbsence
):
    if not _is_direct_section(intent.address):
        raise CheckedPermanentSectionUnavailable("checked_original_request_binding_unavailable")
    request = ReplayXmlRequest(
        parent_id=intent.work_id, mode="legal_pit", as_of=intent.instant, quiet=True, _stock_section_read=intent,
    )
    try:
        result = replay_entrypoint._attempt_checked_dated_replay(request=request)
    except _CheckedBeforeSelection as terminal:
        if isinstance(terminal.decision, _BoundOutsidePermanentSectionProfile) and terminal.decision.read is not intent:
            raise CheckedPermanentSectionUnavailable("checked_permanent_read_custody_unavailable") from terminal
        return terminal.decision
    if result is None:
        raise CheckedPermanentSectionUnavailable("checked_permanent_replay_unavailable")
    projection = _project_checked_permanent_section(result, request=request, address=intent.address)
    custody = result.products._checked_dated_cut_custody
    if custody is None or custody.stock_section_read is not intent or custody.stock_source_binding is None:
        raise CheckedPermanentSectionUnavailable("checked_permanent_read_custody_unavailable")
    if isinstance(projection, OutsidePermanentSectionProfile):
        _require_source_binding(
            evaluated=custody.stock_source_binding,
            expected=_declared_binding(work_id=intent.work_id, payload=custody.context.operative_body_xml_bytes),
        )
        # The section-account checker runs on positives. A late scope exit also
        # needs the independent whole-work check before it can open compatibility.
        errors = _check_selected_legal_state_admitted(custody.request, custody.outcome)
        if errors:
            raise CheckedPermanentSectionUnavailable("checked_permanent_cut: " + ", ".join(errors))
        return _BoundOutsidePermanentSectionProfile(
            reason=projection, binding=custody.stock_source_binding, read=intent,
        )
    if (
        projection.read.request is not custody.request
        or projection.read.selection is not custody.outcome
        or projection.read.original is not custody.original
        or projection.read.context is not custody.context
        or projection.read.run_account is not result.run_account
    ):
        raise CheckedPermanentSectionUnavailable("checked_permanent_read_custody_unavailable")
    return projection
