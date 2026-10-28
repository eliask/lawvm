"""Completeness account. Provisional carrier. It cannot say J4 is closed.

``SOURCE_DENOMINATOR_ACCOUNTED`` is named because the design names it. This
candidate's constructor rejects that value. ``selected_legal_state_present``
stays false. There is no ``j4_closure`` field and no checked-origin field.
"""

from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

from lawvm.finland.original_enactment_source_completeness.pins import (
    RECORDING_INCLUDED_LEGAL_CONTENT,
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
    ABSENCE_UNCERTIFIED = "absence_uncertified"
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
    account_root: str

    def __post_init__(self) -> None:
        if self.completeness_outcome is not CompletenessOutcome.OPEN:
            raise ValueError(
                "this candidate emits OPEN; "
                "SOURCE_DENOMINATOR_ACCOUNTED is not authorized"
            )
        if self.selected_legal_state_present:
            raise ValueError("selected_legal_state_present stays false")
        if not self.j1_open:
            raise ValueError("J1 stays open")
        if self.publication_witness_is_selected_read:
            raise ValueError("publication witness is not a selected read")
        for row in self.denominator_rows:
            if row.terminal is CompletenessRowTerminal.ABSENCE_CHECKED:
                raise ValueError("absence_checked is not authorized")
            if (
                row.recording == RECORDING_INCLUDED_LEGAL_CONTENT
                and row.terminal is not None
            ):
                raise ValueError(
                    "IncludedLegalContent is not stored as an emitted row"
                )
            if row.terminal in {
                CompletenessRowTerminal.EMITTED_INLINE_PRESERVED_PARAGRAPH,
                CompletenessRowTerminal.EMITTED_MULTI_PARAGRAPH_SUBSECTION,
                CompletenessRowTerminal.EMITTED_OPERATIVE_TABLE,
            }:
                raise ValueError(
                    "shape-preserving families are not emitted by this candidate"
                )


@dataclass(frozen=True, slots=True)
class OriginalEnactmentCompletenessComputation:
    disposition: CompletenessComputationDisposition
    account: OriginalEnactmentSourceCompletenessAccount | None
    reason: str
