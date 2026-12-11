"""Receive an explicit governing reconcile batch from one checked Finnish replay.

This qualifies a retained-original read on the reviewed source, not a general
original-topology recognizer. Use an owned typed body placement relation in
place of the pinned occurrence before admitting other original revisions.
"""

from collections import Counter
from contextlib import closing
from dataclasses import dataclass, field, replace
from hashlib import sha256
from typing import TYPE_CHECKING, final

from lawvm.core.ir import LegalAddress
from lawvm.core.locator import parse_locator_string
from lawvm.core.selected_legal_state_cut import (
    CheckedPermanentMaterializationRefusal,
    LocusOutcome,
    TimelineProducedVersionOutputRole,
    _account_checked_permanent_cut,
    _VerifiedCheckedSectionMaterialization,
    _verify_checked_permanent_section_account,
)
from lawvm.corpus_store import get_corpus_store
from lawvm.finland import replay_entrypoint
from lawvm.finland.checked_permanent_section_read import (
    CheckedPermanentSectionUnavailable,
    _checked_section_winner,
)
from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
    WholeWorkOriginalConsumptionStatus,
    checked_commencement,
    receive_owned_whole_work_original_scope,
)
from lawvm.finland.original_enactment_source_completeness.pins import ORIGINAL_ENACTMENT_DIGEST
from lawvm.finland.replay_request import dated_whole_work_replay_request

if TYPE_CHECKING:
    from lawvm.finland.replay_request import ReplayXmlRequest
    from lawvm.finland.statute import FiReplayRunAccount, ReplayResult
    from lawvm.finland.transparent_direct_section_family_assembly import _CheckedDatedCutCustody

# Body occurrence in the exact owned revision above; the original receiver
# supplies each section's placement, including the transparent wrapper join.
_ORIGINAL_BODY = "rev:owned:2023/127:u://0/3"


class CheckedReconcileBatchUnavailable(ValueError):
    """The selected checked route cannot supply the entire requested batch."""


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _ReconcileSelector:
    selector: str
    address: LegalAddress


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False, eq=False)
class _ReconcileBatchRead:
    """A fresh, call-local binding, not a reusable replay permit."""

    work_id: str
    instant: str
    selectors: tuple[_ReconcileSelector, ...]
    original: bytes = field(repr=False)


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False, eq=False)
class _ReconcileBatchReceipt:
    """The producer's exact batch binding, returned account and checked cut custody."""

    read: _ReconcileBatchRead
    run_account: "FiReplayRunAccount"
    cut_custody: "_CheckedDatedCutCustody"


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _CheckedReconcileSection:
    selector: _ReconcileSelector
    materialization: _VerifiedCheckedSectionMaterialization


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _CheckedReconcileBatch:
    whole_work: replay_entrypoint._CheckedDatedWholeWork
    sections: tuple[_CheckedReconcileSection, ...]


def _bind_reconcile_batch(
    *, work_id: str, as_of: str, selectors: tuple[str, ...], original: bytes | None,
) -> _ReconcileBatchRead:
    if not original or sha256(original).hexdigest() != ORIGINAL_ENACTMENT_DIGEST:
        raise CheckedReconcileBatchUnavailable(f"reconcile_batch_original_revision: {work_id}")
    scope = receive_owned_whole_work_original_scope(work_id=work_id, payload=original)
    if scope.consumption_status is not WholeWorkOriginalConsumptionStatus.CONSUMED:
        raise CheckedReconcileBatchUnavailable(f"reconcile_batch_original_scope: {work_id}: {scope.withhold_reason}")
    direct_sections = Counter(
        section.label for row in scope.sections
        if row.placement_parent_occurrence_id == _ORIGINAL_BODY and (section := row.section_value) is not None
    )
    bindings: list[_ReconcileSelector] = []
    for selector in selectors:
        locator = parse_locator_string(selector)
        if locator is None or not locator.is_top_level_section() or str(locator) != selector:
            raise CheckedReconcileBatchUnavailable(f"reconcile_batch_selector_scope: {selector}")
        label = locator.segments[0].label
        if direct_sections[label] != 1:
            raise CheckedReconcileBatchUnavailable(f"reconcile_batch_selector_original_placement: {selector}")
        bindings.append(_ReconcileSelector(selector=selector, address=LegalAddress(path=(("section", label),))))
    return _ReconcileBatchRead(work_id=work_id, instant=as_of, selectors=tuple(bindings), original=original)


def _receive_reconcile_batch(
    result: "ReplayResult", *, request: "ReplayXmlRequest",
) -> _CheckedReconcileBatch:
    binding = request._reconcile_batch_read
    receipt = result._reconcile_batch_receipt
    if binding is None or receipt is None or receipt.run_account is not result.run_account:
        raise CheckedReconcileBatchUnavailable("reconcile_batch_receipt_detached")
    if receipt.read is not binding:
        if receipt.read.selectors != binding.selectors:
            raise CheckedReconcileBatchUnavailable("reconcile_batch_selector_population")
        raise CheckedReconcileBatchUnavailable("reconcile_batch_foreign_attempt")
    if receipt.cut_custody is not result.products._checked_dated_cut_custody:
        raise CheckedReconcileBatchUnavailable("reconcile_batch_cut_custody_mismatch")
    checked = replay_entrypoint._receive_checked_dated_whole_work(result, request=request)
    if checked is None:
        raise CheckedReconcileBatchUnavailable("reconcile_batch_checked_cut")
    if checked.main_original.owned_bytes != binding.original:
        raise CheckedReconcileBatchUnavailable("reconcile_batch_original_revision")
    origin = checked.original_origin
    commencement = checked_commencement(origin) if origin is not None else None
    if commencement is None or binding.instant < commencement:
        raise CheckedReconcileBatchUnavailable("reconcile_batch_original_commencement")

    cut_request, outcome = checked.request, checked.selection
    subject = cut_request.receiving_subject
    if subject is None:
        raise CheckedReconcileBatchUnavailable("reconcile_batch_checked_history")
    outputs = subject.compiled.finish_bundle.produced_version_population.rows
    candidate = _account_checked_permanent_cut(cut_request, outcome)
    rows: list[_CheckedReconcileSection] = []
    for member in binding.selectors:
        address = member.address
        loci = [row for row in outcome.cut.loci if row.address == address]
        try:
            section, output = _checked_section_winner(loci, outputs, outcome.value.body)
            if (
                loci[0].outcome is not LocusOutcome.RETAIN_BASE_STATE
                or output.output_role is not TimelineProducedVersionOutputRole.BASE_STRUCTURAL_SEED
            ):
                raise CheckedPermanentSectionUnavailable("reconcile_batch_not_original_seed")
            accepted = _verify_checked_permanent_section_account(
                cut_request, outcome, address=address, output=output, section=section, candidate=candidate,
            )
        except (CheckedPermanentSectionUnavailable, CheckedPermanentMaterializationRefusal) as refusal:
            raise CheckedReconcileBatchUnavailable(f"{member.selector}: {refusal}") from refusal
        rows.append(_CheckedReconcileSection(selector=member, materialization=accepted))
    return _CheckedReconcileBatch(whole_work=checked, sections=tuple(rows))


def _read_checked_reconcile_batch(
    *, work_id: str, as_of: str, selectors: tuple[str, ...],
) -> _CheckedReconcileBatch:
    """Bind the original and the complete ordered population before replay."""
    if len(selectors) < 2 or not replay_entrypoint.supports_checked_dated_whole_work(work_id):
        raise CheckedReconcileBatchUnavailable(f"reconcile_batch_outside_profile: {work_id}")
    with closing(get_corpus_store(readonly=True)) as corpus:
        binding = _bind_reconcile_batch(
            work_id=work_id, as_of=as_of, selectors=selectors, original=corpus.read_source(work_id),
        )
    request = replace(
        dated_whole_work_replay_request(parent_id=binding.work_id, as_of=binding.instant),
        _reconcile_batch_read=binding,
    )
    result = replay_entrypoint._attempt_checked_dated_replay(request=request)
    if result is None:
        raise CheckedReconcileBatchUnavailable("reconcile_batch_checked_cut")
    return _receive_reconcile_batch(result, request=request)
