"""Independent checks for the original-enactment completeness join.

The checker does not re-read bytes and does not mint a completeness outcome.
"""

from enum import StrEnum

from lawvm.finland.base_source_set.account import BaseSourceSetFullWorkClaim
from lawvm.finland.original_enactment_source_completeness.account import (
    CompletenessComputationDisposition,
    CompletenessOutcome,
    CompletenessRowTerminal,
    OriginalEnactmentCompletenessComputation,
    absence_rows_match,
    family_rows_match,
    source_denominator_outcome_authorized,
)
from lawvm.finland.original_enactment_source_completeness.pins import (
    AMENDMENT_DIGEST,
    AMENDMENT_LABELS,
    AMENDMENT_REQUIREMENT_ID,
    CANONICAL_REQUIREMENT_IDS,
    DENOMINATOR_MEMBER_IDS,
    FRAGMENT_CLAIMED_SCOPE,
    HTML_PUBLICATION_DIGEST,
    HTML_PUBLICATION_LOCATOR,
    LATER_AMENDMENT_DIGESTS,
    OPEN_STOPS,
    ORIGINAL_ENACTMENT_DIGEST,
    ORIGINAL_ENACTMENT_REVISION_ID,
    PAIRING_GROUP,
    POPULATION_AMENDMENT,
    POPULATION_FRAGMENT,
    POPULATION_ORIGINAL,
    RECORDING_INCLUDED_LEGAL_CONTENT,
    RECORDING_PUBLICATION_WITNESS,
    SECTION_IDS,
)


class OriginalEnactmentCompletenessViolation(StrEnum):
    REFUSED_WITH_ACCOUNT = "refused_with_account"
    MISSING_ACCOUNT = "missing_account"
    ACCOUNTED_WITHOUT_PREDICATE = "accounted_without_complete_predicate"
    OPEN_DESPITE_PREDICATE = "open_despite_complete_predicate"
    SELECTED_LEGAL_STATE = "selected_legal_state_present"
    J1_CLOSED = "j1_closed"
    PUBLICATION_WITNESS_SELECTED = "publication_witness_selected_read"
    STOPS_CHANGED = "open_stops_changed"
    ABSENCE_CHECKED = "absence_checked_without_closed_universe"
    FAMILY_ROW = "family_row_without_checked_contribution"
    CHECK_ROOT_WITHOUT_FULL_DIGEST = "check_root_without_full_digest"
    PREFIX_JOIN_STORED_ROOT = "prefix_join_stored_root"
    FRAGMENT_SCOPE = "fragment_scope"
    POPULATIONS = "populations_not_distinct"
    AMENDMENT_CITATION = "amendment_citation"
    OPEN_DENOMINATOR = "open_denominator"
    OPEN_ROLES = "open_roles"
    OPEN_FRAGMENT_AS_ACT = "open_fragment_as_act"
    LABEL_DENOMINATOR_OPEN = "label_denominator_open"


def check_original_enactment_source_completeness(
    computation: OriginalEnactmentCompletenessComputation,
) -> tuple[OriginalEnactmentCompletenessViolation, ...]:
    """Return violations. Empty means the computation does not overclaim."""
    violations: list[OriginalEnactmentCompletenessViolation] = []
    if computation.disposition is CompletenessComputationDisposition.REFUSED:
        if computation.account is not None:
            violations.append(
                OriginalEnactmentCompletenessViolation.REFUSED_WITH_ACCOUNT
            )
        return tuple(violations)
    account = computation.account
    if account is None:
        violations.append(OriginalEnactmentCompletenessViolation.MISSING_ACCOUNT)
        return tuple(violations)
    if account.completeness_outcome is CompletenessOutcome.SOURCE_DENOMINATOR_ACCOUNTED:
        if not source_denominator_outcome_authorized(account):
            violations.append(
                OriginalEnactmentCompletenessViolation.ACCOUNTED_WITHOUT_PREDICATE
            )
    elif source_denominator_outcome_authorized(account):
        violations.append(
            OriginalEnactmentCompletenessViolation.OPEN_DESPITE_PREDICATE
        )
    if not family_rows_match(account):
        violations.append(OriginalEnactmentCompletenessViolation.FAMILY_ROW)
    if not absence_rows_match(account):
        violations.append(OriginalEnactmentCompletenessViolation.ABSENCE_CHECKED)
    if account.selected_legal_state_present:
        violations.append(OriginalEnactmentCompletenessViolation.SELECTED_LEGAL_STATE)
    if not account.j1_open:
        violations.append(OriginalEnactmentCompletenessViolation.J1_CLOSED)
    if account.publication_witness_is_selected_read:
        violations.append(
            OriginalEnactmentCompletenessViolation.PUBLICATION_WITNESS_SELECTED
        )
    if account.open_stops != OPEN_STOPS:
        violations.append(OriginalEnactmentCompletenessViolation.STOPS_CHANGED)
    if account.scoped_topology_check_root is not None and (
        account.assembly_content_digest != ORIGINAL_ENACTMENT_DIGEST
        or account.semantic_digest != ORIGINAL_ENACTMENT_DIGEST
        or account.revision_join_refused
    ):
        violations.append(
            OriginalEnactmentCompletenessViolation.CHECK_ROOT_WITHOUT_FULL_DIGEST
        )
    if account.revision_join_refused and account.scoped_topology_check_root is not None:
        violations.append(OriginalEnactmentCompletenessViolation.PREFIX_JOIN_STORED_ROOT)
    if (
        account.fragment_claimed_scope is not None
        and account.fragment_claimed_scope != FRAGMENT_CLAIMED_SCOPE
    ):
        violations.append(OriginalEnactmentCompletenessViolation.FRAGMENT_SCOPE)
    populations = {row.population_id: row for row in account.populations}
    if set(populations) != {
        POPULATION_ORIGINAL,
        POPULATION_FRAGMENT,
        POPULATION_AMENDMENT,
    }:
        violations.append(OriginalEnactmentCompletenessViolation.POPULATIONS)
    else:
        original = populations[POPULATION_ORIGINAL]
        fragment = populations[POPULATION_FRAGMENT]
        amendment = populations[POPULATION_AMENDMENT]
        if (
            original.member_keys == fragment.member_keys
            or set(amendment.member_keys) & set(SECTION_IDS)
            or original.identity == fragment.identity
            or original.identity == amendment.identity
        ):
            violations.append(OriginalEnactmentCompletenessViolation.POPULATIONS)
        if any(section_id not in original.member_keys for section_id in SECTION_IDS):
            violations.append(OriginalEnactmentCompletenessViolation.POPULATIONS)
    if (
        account.amendment_citation_requirement_id != AMENDMENT_REQUIREMENT_ID
        or account.amendment_citation_digest != AMENDMENT_DIGEST
        or account.amendment_citation_labels != AMENDMENT_LABELS
    ):
        violations.append(OriginalEnactmentCompletenessViolation.AMENDMENT_CITATION)
    declared = tuple(row.row_id for row in account.denominator_rows)
    if declared == AMENDMENT_LABELS and (
        computation.disposition is CompletenessComputationDisposition.ACCOUNT_OPEN
    ):
        violations.append(OriginalEnactmentCompletenessViolation.LABEL_DENOMINATOR_OPEN)
    if computation.disposition is CompletenessComputationDisposition.ACCOUNT_OPEN:
        if account.requirement_ids != CANONICAL_REQUIREMENT_IDS:
            violations.append(OriginalEnactmentCompletenessViolation.OPEN_ROLES)
        if declared != DENOMINATOR_MEMBER_IDS:
            violations.append(OriginalEnactmentCompletenessViolation.OPEN_DENOMINATOR)
        if account.semantic_digest != ORIGINAL_ENACTMENT_DIGEST:
            violations.append(OriginalEnactmentCompletenessViolation.OPEN_ROLES)
        if account.selected_revision_id != ORIGINAL_ENACTMENT_REVISION_ID:
            violations.append(OriginalEnactmentCompletenessViolation.OPEN_ROLES)
        if account.later_amendment_digests != LATER_AMENDMENT_DIGESTS:
            violations.append(OriginalEnactmentCompletenessViolation.OPEN_ROLES)
        if account.full_work_claim != str(BaseSourceSetFullWorkClaim.NOT_CLAIMED):
            violations.append(OriginalEnactmentCompletenessViolation.OPEN_ROLES)
        if account.base_source_pairing_group != PAIRING_GROUP:
            violations.append(OriginalEnactmentCompletenessViolation.OPEN_ROLES)
        if account.revision_join_refused:
            if account.scoped_topology_check_root is not None:
                violations.append(
                    OriginalEnactmentCompletenessViolation.PREFIX_JOIN_STORED_ROOT
                )
        elif (
            account.scoped_topology_check_root is None
            or account.assembly_content_digest != ORIGINAL_ENACTMENT_DIGEST
            or account.assembly_revision_id == account.selected_revision_id
        ):
            violations.append(
                OriginalEnactmentCompletenessViolation.CHECK_ROOT_WITHOUT_FULL_DIGEST
            )
        if len(account.selected_use_roots) != 3 or len(set(account.selected_use_roots)) != 3:
            violations.append(OriginalEnactmentCompletenessViolation.OPEN_ROLES)
        if account.fragment_contribution_keys == DENOMINATOR_MEMBER_IDS:
            violations.append(
                OriginalEnactmentCompletenessViolation.OPEN_FRAGMENT_AS_ACT
            )
        if account.body_recording != RECORDING_INCLUDED_LEGAL_CONTENT:
            violations.append(OriginalEnactmentCompletenessViolation.OPEN_DENOMINATOR)
        if (
            account.publication_witness_locator != HTML_PUBLICATION_LOCATOR
            or account.publication_witness_digest != HTML_PUBLICATION_DIGEST
        ):
            violations.append(OriginalEnactmentCompletenessViolation.OPEN_DENOMINATOR)
        by_id = {row.row_id: row for row in account.denominator_rows}
        attachment = by_id.get("compartment:attachment")
        supplement = by_id.get("compartment:supplement")
        publication = by_id.get("compartment:publication_media")
        body = by_id.get("compartment:body")
        allowed_absence = {
            CompletenessRowTerminal.ABSENCE_NOT_PROVED,
            CompletenessRowTerminal.ABSENCE_CHECKED,
        }
        if (
            attachment is None
            or attachment.terminal not in allowed_absence
            or supplement is None
            or supplement.terminal not in allowed_absence
            or publication is None
            or publication.terminal is not None
            or publication.recording != RECORDING_PUBLICATION_WITNESS
            or body is None
            or body.terminal is not None
            or body.recording != RECORDING_INCLUDED_LEGAL_CONTENT
        ):
            violations.append(OriginalEnactmentCompletenessViolation.OPEN_DENOMINATOR)
    return tuple(dict.fromkeys(violations))
