"""Completeness account. Source-denominator carrier. It cannot say J4 is closed.

``SOURCE_DENOMINATOR_ACCOUNTED`` is emitted only when the complete predicate
holds. ``selected_legal_state_present`` stays false. There is no
``j4_closure`` field and no checked-origin field. J1 stays open.
"""

from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

from lawvm.finland.base_source_set.account import BaseSourceSetFullWorkClaim
from lawvm.finland.base_source_set.roles import (
    REQUIRED_BASE_SOURCE_ROLES,
    BaseSourceRoleTerminal,
)
from lawvm.finland.original_enactment_source_completeness.absence import (
    AbsenceAssessment,
    absence_compartment_is_checked,
)
from lawvm.finland.original_enactment_source_completeness.content_families import (
    ExclusionListContribution,
    InlinePreservedParagraphContribution,
    OperativeTableContribution,
    UnclassifiedContentOccurrence,
    exclusion_contribution_is_checked,
    inline_contribution_is_checked,
    table_contribution_is_checked,
)
from lawvm.finland.original_enactment_source_completeness.pins import (
    AMENDMENT_DIGEST,
    AMENDMENT_LABELS,
    AMENDMENT_REQUIREMENT_ID,
    DENOMINATOR_MEMBER_IDS,
    ORIGINAL_ENACTMENT_DIGEST,
    ORIGINAL_ENACTMENT_REVISION_ID,
    ORIGINAL_ENACTMENT_WORK_ID,
    RECORDING_INCLUDED_LEGAL_CONTENT,
    RECORDING_PUBLICATION_WITNESS,
)


class CompletenessOutcome(StrEnum):
    OPEN = "OPEN"
    SOURCE_DENOMINATOR_ACCOUNTED = "SOURCE_DENOMINATOR_ACCOUNTED"


class CompletenessRowTerminal(StrEnum):
    EMITTED_PLAIN_SECTION = "emitted_plain_section"
    EMITTED_INLINE_PRESERVED_PARAGRAPH = "emitted_inline_preserved_paragraph"
    EMITTED_MULTI_PARAGRAPH_SUBSECTION = "emitted_multi_paragraph_subsection"
    EMITTED_OPERATIVE_TABLE = "emitted_operative_table"
    METADATA_BOUND = "metadata_bound"
    TRANSPARENT_CARRIER = "transparent_carrier"
    PUBLICATION_ONLY_TOPOLOGY = "publication_only_topology"
    OUT_OF_POPULATION_RETAINED = "out_of_population_retained"
    UNSUPPORTED_SHAPE = "unsupported_shape"
    UNCLASSIFIED_CONTENT_SHAPE = "unclassified_content_shape"
    ABSENCE_NOT_PROVED = "absence_uncertified"
    ABSENCE_CHECKED = "absence_checked"
    CONTRADICTED = "contradicted"


TYPED_SOURCE_TERMINALS: frozenset[CompletenessRowTerminal] = frozenset(
    {
        CompletenessRowTerminal.EMITTED_PLAIN_SECTION,
        CompletenessRowTerminal.EMITTED_INLINE_PRESERVED_PARAGRAPH,
        CompletenessRowTerminal.EMITTED_MULTI_PARAGRAPH_SUBSECTION,
        CompletenessRowTerminal.EMITTED_OPERATIVE_TABLE,
        CompletenessRowTerminal.METADATA_BOUND,
        CompletenessRowTerminal.TRANSPARENT_CARRIER,
        CompletenessRowTerminal.PUBLICATION_ONLY_TOPOLOGY,
        CompletenessRowTerminal.OUT_OF_POPULATION_RETAINED,
        CompletenessRowTerminal.ABSENCE_CHECKED,
    }
)


class CompletenessComputationDisposition(StrEnum):
    ACCOUNT_OPEN = "account_open"
    ACCOUNT_CONTRADICTED = "account_contradicted"
    ACCOUNT_UNAVAILABLE = "account_unavailable"
    REFUSED = "refused"


@dataclass(frozen=True, slots=True)
class DenominatorRow:
    row_id: str
    terminal: CompletenessRowTerminal | None
    recording: str | None
    occurrence_id: str | None
    topology_kind: str | None


@dataclass(frozen=True, slots=True)
class PopulationRecord:
    population_id: str
    identity: str
    member_keys: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class RemainderRow:
    locator: str
    content_digest: str
    reason: str


@dataclass(frozen=True, slots=True)
class FamilyCheckRefusal:
    section_eid: str
    proposal_kind: str
    row_terminal: str
    paragraph_eid: str | None


@dataclass(frozen=True, slots=True)
class OriginalEnactmentSourceCompletenessAccount:
    requirement_set_id: str
    requirement_ids: tuple[str, ...]
    requirement_set_root: str
    selected_read_root: str | None
    selected_read_outcome: str
    semantic_digest: str | None
    selected_use_roots: tuple[str, ...]
    selected_revision_id: str | None
    base_source_set_root: str | None
    base_source_set_outcome: str | None
    base_source_pairing_group: str | None
    full_work_claim: str | None
    later_amendment_digests: tuple[str, ...]
    role_terminals: tuple[tuple[str, str], ...]
    exact_topology_root: str | None
    scoped_topology_check_root: str | None
    assembly_content_digest: str | None
    assembly_revision_id: str | None
    track_b_owner_selected_legal_state_present: bool | None
    revision_join_refused: bool
    denominator_rows: tuple[DenominatorRow, ...]
    fragment_contribution_keys: tuple[str, ...]
    fragment_contribution_eids: tuple[str, ...]
    fragment_claimed_scope: str | None
    fragment_composition_outcome: str | None
    amendment_citation_requirement_id: str
    amendment_citation_digest: str
    amendment_citation_labels: tuple[str, str]
    remainder_rows: tuple[RemainderRow, ...]
    populations: tuple[PopulationRecord, ...]
    completeness_outcome: CompletenessOutcome
    selected_legal_state_present: Literal[False]
    j1_open: Literal[True]
    open_stops: tuple[str, ...]
    body_recording: str | None
    publication_witness_locator: str | None
    publication_witness_digest: str | None
    publication_witness_is_selected_read: Literal[False]
    attachment_element_count: int | None
    family_refusals: tuple[FamilyCheckRefusal, ...]
    eid_admission_refused: tuple[str, ...]
    heading_disposal_refused: bool
    fragment_count_refused_as_act: bool
    closure_claim_refused: bool
    benign_emission_refused: bool
    absence_claim_refused: bool
    inline_contributions: tuple[InlinePreservedParagraphContribution, ...]
    exclusion_contributions: tuple[ExclusionListContribution, ...]
    operative_table_contributions: tuple[OperativeTableContribution, ...]
    unclassified_content: tuple[UnclassifiedContentOccurrence, ...]
    absence_assessment: AbsenceAssessment | None
    account_root: str

    def __post_init__(self) -> None:
        if self.selected_legal_state_present:
            raise ValueError("selected_legal_state_present stays false")
        if not self.j1_open:
            raise ValueError("J1 stays open")
        if self.publication_witness_is_selected_read:
            raise ValueError("publication witness is not a selected read")
        for row in self.denominator_rows:
            if (
                row.recording == RECORDING_INCLUDED_LEGAL_CONTENT
                and row.terminal is not None
            ):
                raise ValueError(
                    "IncludedLegalContent is not stored as an emitted row"
                )
        if not family_rows_match(self):
            raise ValueError("emitted family row lacks its checked contribution")
        if not absence_rows_match(self):
            raise ValueError(
                "absence row disagrees with the closed-universe assessment"
            )
        authorized = source_denominator_outcome_authorized(self)
        if (
            self.completeness_outcome
            is CompletenessOutcome.SOURCE_DENOMINATOR_ACCOUNTED
            and not authorized
        ):
            raise ValueError(
                "SOURCE_DENOMINATOR_ACCOUNTED requires the complete predicate"
            )
        if self.completeness_outcome is CompletenessOutcome.OPEN and authorized:
            raise ValueError(
                "complete predicate requires SOURCE_DENOMINATOR_ACCOUNTED"
            )


@dataclass(frozen=True, slots=True)
class OriginalEnactmentCompletenessComputation:
    disposition: CompletenessComputationDisposition
    account: OriginalEnactmentSourceCompletenessAccount | None
    reason: str


_FAMILY_TERMINALS = frozenset(
    {
        CompletenessRowTerminal.EMITTED_INLINE_PRESERVED_PARAGRAPH,
        CompletenessRowTerminal.EMITTED_MULTI_PARAGRAPH_SUBSECTION,
        CompletenessRowTerminal.EMITTED_OPERATIVE_TABLE,
    }
)
_RECORDING_ROWS = frozenset({"body", "compartment:body"})


def row_is_source_accounted(row: DenominatorRow) -> bool:
    """True for a typed source terminal or a named recording-only row."""
    if row.row_id in _RECORDING_ROWS:
        return (
            row.terminal is None
            and row.recording == RECORDING_INCLUDED_LEGAL_CONTENT
        )
    if row.row_id == "compartment:publication_media":
        return (
            row.terminal is None
            and row.recording == RECORDING_PUBLICATION_WITNESS
        )
    return row.terminal in TYPED_SOURCE_TERMINALS


def denominator_rows_are_source_accounted(
    rows: tuple[DenominatorRow, ...],
    role_terminals: tuple[tuple[str, str], ...],
) -> bool:
    if tuple(row.row_id for row in rows) != DENOMINATOR_MEMBER_IDS:
        return False
    if not rows or not all(row_is_source_accounted(row) for row in rows):
        return False
    bound = {role: terminal for role, terminal in role_terminals}
    for role in REQUIRED_BASE_SOURCE_ROLES:
        if bound.get(str(role)) != str(BaseSourceRoleTerminal.BOUND):
            return False
    return True


def family_rows_match(account: OriginalEnactmentSourceCompletenessAccount) -> bool:
    inline = {item.section_eid: item for item in account.inline_contributions}
    exclusion = {item.section_eid: item for item in account.exclusion_contributions}
    tables = {
        item.section_eid: item for item in account.operative_table_contributions
    }
    if (
        len(inline) != len(account.inline_contributions)
        or len(exclusion) != len(account.exclusion_contributions)
        or len(tables) != len(account.operative_table_contributions)
    ):
        return False
    seen_inline: set[str] = set()
    seen_exclusion: set[str] = set()
    seen_tables: set[str] = set()
    by_id = {row.row_id: row for row in account.denominator_rows}
    for row in account.denominator_rows:
        if row.terminal is CompletenessRowTerminal.EMITTED_INLINE_PRESERVED_PARAGRAPH:
            item = inline.get(row.row_id)
            if (
                item is None
                or not inline_contribution_is_checked(item)
                or item.section_occurrence_id != row.occurrence_id
            ):
                return False
            seen_inline.add(row.row_id)
        elif row.terminal is CompletenessRowTerminal.EMITTED_MULTI_PARAGRAPH_SUBSECTION:
            item_ex = exclusion.get(row.row_id)
            if (
                item_ex is None
                or not exclusion_contribution_is_checked(item_ex)
                or item_ex.section_occurrence_id != row.occurrence_id
            ):
                return False
            seen_exclusion.add(row.row_id)
        elif row.terminal is CompletenessRowTerminal.EMITTED_OPERATIVE_TABLE:
            item_table = tables.get(row.row_id)
            if (
                item_table is None
                or not table_contribution_is_checked(item_table)
                or item_table.section_occurrence_id != row.occurrence_id
            ):
                return False
            seen_tables.add(row.row_id)
        elif row.row_id in inline or row.row_id in exclusion or row.row_id in tables:
            return False
    if (
        seen_inline != set(inline)
        or seen_exclusion != set(exclusion)
        or seen_tables != set(tables)
    ):
        return False
    for item in account.unclassified_content:
        host = by_id.get(item.section_eid)
        if host is None or host.terminal is not CompletenessRowTerminal.UNSUPPORTED_SHAPE:
            return False
    for refusal in account.family_refusals:
        host = by_id.get(refusal.section_eid)
        if host is not None and host.terminal in _FAMILY_TERMINALS:
            return False
    return True


def absence_rows_match(account: OriginalEnactmentSourceCompletenessAccount) -> bool:
    by_id = {row.row_id: row for row in account.denominator_rows}
    compartments: tuple[tuple[str, Literal["attachment", "supplement"]], ...] = (
        ("compartment:attachment", "attachment"),
        ("compartment:supplement", "supplement"),
    )
    assessment = account.absence_assessment
    account_work = (
        assessment is not None and assessment.work_id == ORIGINAL_ENACTMENT_WORK_ID
    )
    for row_id, compartment in compartments:
        row = by_id.get(row_id)
        checked = account_work and absence_compartment_is_checked(assessment, compartment)
        if row is None:
            if checked:
                return False
            continue
        if checked:
            if row.terminal is not CompletenessRowTerminal.ABSENCE_CHECKED:
                return False
        elif row.terminal is CompletenessRowTerminal.ABSENCE_CHECKED:
            return False
    return True


def source_denominator_outcome_authorized(
    account: OriginalEnactmentSourceCompletenessAccount,
) -> bool:
    """Complete predicate for ``SOURCE_DENOMINATOR_ACCOUNTED``.

    Source accounting is not J4 closure, not a checked origin, and not a
    selected legal state. A fragment-count claim blocks the outcome.
    """
    if account.fragment_count_refused_as_act or not account.j1_open:
        return False
    if account.selected_legal_state_present:
        return False
    if account.semantic_digest != ORIGINAL_ENACTMENT_DIGEST:
        return False
    if account.selected_revision_id != ORIGINAL_ENACTMENT_REVISION_ID:
        return False
    if account.full_work_claim != str(BaseSourceSetFullWorkClaim.NOT_CLAIMED):
        return False
    if (
        account.amendment_citation_requirement_id != AMENDMENT_REQUIREMENT_ID
        or account.amendment_citation_digest != AMENDMENT_DIGEST
        or account.amendment_citation_labels != AMENDMENT_LABELS
    ):
        return False
    if account.unclassified_content:
        return False
    if not denominator_rows_are_source_accounted(
        account.denominator_rows, account.role_terminals
    ):
        return False
    if not family_rows_match(account) or not absence_rows_match(account):
        return False
    return True
