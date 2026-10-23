"""Enactment-genesis account carriers and independent root constructors.

Root helpers are shared by producers and independent checkers so checkers can
recompute programme/claim roots without calling producers. Observation plane
only — see ``notes/LAWVM_BASE_ORIGIN_PROGRAM.md`` §6, §11.

Role-level ``SourceOccurrenceRow`` ledger and structural terminal ledger are
distinct denominators; roles are not collapsed into provisions.
"""

from dataclasses import dataclass
from enum import StrEnum

from lawvm.finland.base_source_set.compartments import BaseCompartmentKind
from lawvm.finland.base_source_set.roles import BaseSourceRole
from lawvm.finland.enactment_genesis.request import (
    FI_ENACTMENT_GENESIS_ORIGINAL_ENACTMENT_PROFILE_V0,
    FinlandEnactmentGenesisRequest,
)
from lawvm.finland.exact_source_topology.population import (
    SourcePopulationChannel,
    SourceRegionKind,
)
from lawvm.substrate.roots import leaf_hash, set_root


class SourceOccurrenceTerminal(StrEnum):
    EMITTED_LEGAL_OCCURRENCE = "EmittedLegalOccurrence"
    COLLAPSED_INTO_LEGAL_OCCURRENCE = "CollapsedIntoLegalOccurrence"
    EVIDENCE_ONLY_SOURCE_OCCURRENCE = "EvidenceOnlySourceOccurrence"
    PUBLICATION_ONLY_SOURCE_OCCURRENCE = "PublicationOnlySourceOccurrence"
    PROVED_LEGAL_ABSENCE = "ProvedLegalAbsence"
    SOURCE_GAP_OCCURRENCE = "SourceGapOccurrence"
    UNSUPPORTED_SOURCE_OCCURRENCE = "UnsupportedSourceOccurrence"
    REJECTED_SOURCE_OCCURRENCE = "RejectedSourceOccurrence"
    UNAVAILABLE_SOURCE_OCCURRENCE = "UnavailableSourceOccurrence"
    CONTRADICTED_SOURCE_OCCURRENCE = "ContradictedSourceOccurrence"


class StructuralDispositionRuleId(StrEnum):
    """Named structural disposition reasons (observation / BANK only)."""

    UNRESOLVED_LEGAL_INTERPRETATION = (
        "fi.enactment_genesis.structural.unresolved_legal_interpretation"
    )
    RETAINED_OUT_OF_POPULATION_OBSERVATION = (
        "fi.enactment_genesis.structural.retained_out_of_population_observation"
    )


class GenesisMemberTerminal(StrEnum):
    COMPILED_GENESIS_OCCURRENCE = "CompiledGenesisOccurrence"
    WITHHELD_SOURCE_GAP = "WithheldSourceGap"
    WITHHELD_BSS_NOT_PRODUCED = "WithheldBssNotProduced"
    WITHHELD_UNEXPLAINED_DELTA = "WithheldUnexplainedDelta"
    CONTRADICTED = "ContradictedGenesisMember"
    EVIDENCE_ONLY = "EvidenceOnlyNonGenesis"
    PUBLICATION_ONLY = "PublicationOnlyNonGenesis"
    OUTSIDE_SCOPED = "OutsideScopedNonGenesis"


class EnactmentGenesisOutcome(StrEnum):
    PRODUCED = "EnactmentGenesisProduced"
    WITHHELD = "EnactmentGenesisWithheld"
    UNAVAILABLE = "EnactmentGenesisUnavailable"
    CONTRADICTED = "EnactmentGenesisContradicted"


class EnactmentGenesisFrontierTerminal(StrEnum):
    NONE = "NoGenesisFrontier"
    SOURCE_GAP_OCCURRENCE = "SourceGapOccurrence"
    BSS_NOT_PRODUCED = "BaseSourceSetNotProduced"
    UNEXPLAINED_PREDECESSOR_DELTA = "UnexplainedPredecessorDelta"
    LATER_AMENDMENT_RETROJECTION = "LaterAmendmentRetrojection"
    PROVED_ABSENCE_WITHOUT_RULE = "ProvedAbsenceWithoutRule"
    DUPLICATE_COLLAPSE_WITHOUT_PROOF = "DuplicateCollapseWithoutProof"
    TOPOLOGY_NOT_PRODUCED = "ExactSourceTopologyNotProduced"


class EnactmentGenesisFullWorkClaim(StrEnum):
    """Observation nonclaim for checked origin / serving — never a CLEAR mint."""

    NOT_CLAIMED = "FullWorkGenesisNotClaimed"
    WITHHELD_FRONTIER = "FullWorkClaimWithheldFrontier"
    OBSERVATION_ONLY = "FullWorkGenesisObservationOnly"


class PredecessorDeltaClass(StrEnum):
    MATCH = "match"
    TOPOLOGY_ONLY = "topology_only"
    NORMALIZATION = "normalization"
    FRONTIER = "frontier"
    UNEXPLAINED = "unexplained"


@dataclass(frozen=True, slots=True)
class SourceOccurrenceRow:
    """One declared role-level source occurrence disposition.

    Role ledger only — not the structural source-occurrence population.
    Identity is ``role:selected_use_root``; do not treat as a provision.
    """

    occurrence_id: str
    role: BaseSourceRole
    compartment: BaseCompartmentKind
    content_digest: str | None
    revision_id: str | None
    selected_use_root: str | None
    terminal: SourceOccurrenceTerminal
    collapse_rule_id: str | None
    occurrence_root: str


@dataclass(frozen=True, slots=True)
class StructuralSourceOccurrenceRow:
    """One §4.3 structural terminal for a checked source structural occurrence.

    Consumes ``FinlandSourceStructuralOccurrence`` identity from the exact
    source-topology account. Assigns observation structural dispositions
    only — unresolved in-population structure is
    ``UnsupportedSourceOccurrence``.
    """

    revision_id: str
    occurrence_id: str
    parent_occurrence_id: str | None
    channel: SourcePopulationChannel
    region: SourceRegionKind
    source_occurrence_leaf: str
    terminal: SourceOccurrenceTerminal
    disposition_rule_id: str
    terminal_root: str


@dataclass(frozen=True, slots=True)
class LegalContentContributionRow:
    """Legal-content contribution derived from frozen BSS compartments."""

    compartment: BaseCompartmentKind
    contributor_occurrence_ids: tuple[str, ...]
    contribution_root: str


@dataclass(frozen=True, slots=True)
class GenesisMemberRow:
    """One genesis-programme member with intrinsic occurrence identity."""

    member_id: str
    occurrence_id: str
    role: BaseSourceRole
    compartment: BaseCompartmentKind
    content_digest: str
    revision_id: str
    selected_use_root: str
    terminal: GenesisMemberTerminal
    render_equality_key: str
    member_root: str


@dataclass(frozen=True, slots=True)
class SourceToGenesisCrosswalkRow:
    source_occurrence_id: str
    genesis_member_id: str | None
    terminal: SourceOccurrenceTerminal
    crosswalk_root: str


@dataclass(frozen=True, slots=True)
class PredecessorDeltaRow:
    observation_id: str
    fingerprint: str
    delta_class: PredecessorDeltaClass
    matched_member_id: str | None
    delta_root: str


@dataclass(frozen=True, slots=True)
class FinlandBaseElaborationAccount:
    source_occurrence_rows: tuple[SourceOccurrenceRow, ...]
    structural_occurrence_rows: tuple[StructuralSourceOccurrenceRow, ...]
    legal_content_rows: tuple[LegalContentContributionRow, ...]
    frontier_terminal: EnactmentGenesisFrontierTerminal
    declared_occurrence_count: int
    declared_structural_count: int
    emitted_legal_count: int
    collapsed_count: int
    evidence_only_count: int
    publication_only_count: int
    proved_absence_count: int
    source_gap_count: int
    unsupported_count: int
    rejected_count: int
    unavailable_count: int
    contradicted_count: int
    structural_unsupported_count: int
    structural_evidence_only_count: int
    structural_unavailable_count: int
    structural_source_gap_count: int
    structural_other_count: int
    topology_account_root: str
    topology_computation_root: str
    topology_root: str | None
    account_root: str


@dataclass(frozen=True, slots=True)
class FinlandBaseElaborationComputation:
    request: FinlandEnactmentGenesisRequest
    outcome: EnactmentGenesisOutcome
    account: FinlandBaseElaborationAccount
    elaboration_root: str | None
    claim_root: str


@dataclass(frozen=True, slots=True)
class FinlandEnactmentGenesisAccount:
    members: tuple[GenesisMemberRow, ...]
    crosswalk: tuple[SourceToGenesisCrosswalkRow, ...]
    predecessor_deltas: tuple[PredecessorDeltaRow, ...]
    frontier_terminal: EnactmentGenesisFrontierTerminal
    full_work_claim: EnactmentGenesisFullWorkClaim
    declared_member_count: int
    compiled_member_count: int
    nonpositive_member_count: int
    unexplained_delta_count: int
    account_root: str


@dataclass(frozen=True, slots=True)
class FinlandEnactmentGenesisComputation:
    request: FinlandEnactmentGenesisRequest
    elaboration: FinlandBaseElaborationComputation
    outcome: EnactmentGenesisOutcome
    account: FinlandEnactmentGenesisAccount
    programme_root: str | None
    claim_root: str


def source_occurrence_row_leaf(row: SourceOccurrenceRow) -> str:
    return leaf_hash(
        "fi.enactment_genesis.source_occurrence",
        {
            "occurrence_id": row.occurrence_id,
            "role": str(row.role),
            "compartment": str(row.compartment),
            "content_digest": row.content_digest,
            "revision_id": row.revision_id,
            "selected_use_root": row.selected_use_root,
            "terminal": str(row.terminal),
            "collapse_rule_id": row.collapse_rule_id,
            "occurrence_root": row.occurrence_root,
        },
    )


def structural_occurrence_row_leaf(row: StructuralSourceOccurrenceRow) -> str:
    return leaf_hash(
        "fi.enactment_genesis.structural_occurrence",
        {
            "revision_id": row.revision_id,
            "occurrence_id": row.occurrence_id,
            "parent_occurrence_id": row.parent_occurrence_id,
            "channel": str(row.channel),
            "region": str(row.region),
            "source_occurrence_leaf": row.source_occurrence_leaf,
            "terminal": str(row.terminal),
            "disposition_rule_id": row.disposition_rule_id,
            "terminal_root": row.terminal_root,
        },
    )


def legal_content_row_leaf(row: LegalContentContributionRow) -> str:
    return leaf_hash(
        "fi.enactment_genesis.legal_content",
        {
            "compartment": str(row.compartment),
            "contributor_occurrence_ids": list(row.contributor_occurrence_ids),
            "contribution_root": row.contribution_root,
        },
    )


def genesis_member_row_leaf(row: GenesisMemberRow) -> str:
    return leaf_hash(
        "fi.enactment_genesis.member",
        {
            "member_id": row.member_id,
            "occurrence_id": row.occurrence_id,
            "role": str(row.role),
            "compartment": str(row.compartment),
            "content_digest": row.content_digest,
            "revision_id": row.revision_id,
            "selected_use_root": row.selected_use_root,
            "terminal": str(row.terminal),
            "render_equality_key": row.render_equality_key,
            "member_root": row.member_root,
        },
    )


def crosswalk_row_leaf(row: SourceToGenesisCrosswalkRow) -> str:
    return leaf_hash(
        "fi.enactment_genesis.crosswalk",
        {
            "source_occurrence_id": row.source_occurrence_id,
            "genesis_member_id": row.genesis_member_id,
            "terminal": str(row.terminal),
            "crosswalk_root": row.crosswalk_root,
        },
    )


def predecessor_delta_row_leaf(row: PredecessorDeltaRow) -> str:
    return leaf_hash(
        "fi.enactment_genesis.predecessor_delta",
        {
            "observation_id": row.observation_id,
            "fingerprint": row.fingerprint,
            "delta_class": str(row.delta_class),
            "matched_member_id": row.matched_member_id,
            "delta_root": row.delta_root,
        },
    )


def occurrence_root_for(
    *,
    occurrence_id: str,
    role: BaseSourceRole,
    compartment: BaseCompartmentKind,
    content_digest: str | None,
    revision_id: str | None,
    selected_use_root: str | None,
    terminal: SourceOccurrenceTerminal,
    collapse_rule_id: str | None,
) -> str:
    return leaf_hash(
        "fi.enactment_genesis.occurrence_value",
        {
            "occurrence_id": occurrence_id,
            "role": str(role),
            "compartment": str(compartment),
            "content_digest": content_digest,
            "revision_id": revision_id,
            "selected_use_root": selected_use_root,
            "terminal": str(terminal),
            "collapse_rule_id": collapse_rule_id,
            "policy": FI_ENACTMENT_GENESIS_ORIGINAL_ENACTMENT_PROFILE_V0,
        },
    )


def structural_terminal_root_for(
    *,
    revision_id: str,
    occurrence_id: str,
    parent_occurrence_id: str | None,
    channel: SourcePopulationChannel,
    region: SourceRegionKind,
    source_occurrence_leaf: str,
    terminal: SourceOccurrenceTerminal,
    disposition_rule_id: str,
) -> str:
    return leaf_hash(
        "fi.enactment_genesis.structural_terminal_value",
        {
            "revision_id": revision_id,
            "occurrence_id": occurrence_id,
            "parent_occurrence_id": parent_occurrence_id,
            "channel": str(channel),
            "region": str(region),
            "source_occurrence_leaf": source_occurrence_leaf,
            "terminal": str(terminal),
            "disposition_rule_id": disposition_rule_id,
            "policy": FI_ENACTMENT_GENESIS_ORIGINAL_ENACTMENT_PROFILE_V0,
        },
    )


def contribution_root_for(
    *,
    compartment: BaseCompartmentKind,
    contributor_occurrence_ids: tuple[str, ...],
) -> str:
    return leaf_hash(
        "fi.enactment_genesis.contribution_value",
        {
            "compartment": str(compartment),
            "contributor_occurrence_ids": list(contributor_occurrence_ids),
            "policy": FI_ENACTMENT_GENESIS_ORIGINAL_ENACTMENT_PROFILE_V0,
        },
    )


def member_root_for(
    *,
    member_id: str,
    occurrence_id: str,
    role: BaseSourceRole,
    compartment: BaseCompartmentKind,
    content_digest: str,
    revision_id: str,
    selected_use_root: str,
    terminal: GenesisMemberTerminal,
    render_equality_key: str,
) -> str:
    return leaf_hash(
        "fi.enactment_genesis.member_value",
        {
            "member_id": member_id,
            "occurrence_id": occurrence_id,
            "role": str(role),
            "compartment": str(compartment),
            "content_digest": content_digest,
            "revision_id": revision_id,
            "selected_use_root": selected_use_root,
            "terminal": str(terminal),
            "render_equality_key": render_equality_key,
            "policy": FI_ENACTMENT_GENESIS_ORIGINAL_ENACTMENT_PROFILE_V0,
        },
    )


def crosswalk_root_for(
    *,
    source_occurrence_id: str,
    genesis_member_id: str | None,
    terminal: SourceOccurrenceTerminal,
) -> str:
    return leaf_hash(
        "fi.enactment_genesis.crosswalk_value",
        {
            "source_occurrence_id": source_occurrence_id,
            "genesis_member_id": genesis_member_id,
            "terminal": str(terminal),
            "policy": FI_ENACTMENT_GENESIS_ORIGINAL_ENACTMENT_PROFILE_V0,
        },
    )


def delta_root_for(
    *,
    observation_id: str,
    fingerprint: str,
    delta_class: PredecessorDeltaClass,
    matched_member_id: str | None,
) -> str:
    return leaf_hash(
        "fi.enactment_genesis.delta_value",
        {
            "observation_id": observation_id,
            "fingerprint": fingerprint,
            "delta_class": str(delta_class),
            "matched_member_id": matched_member_id,
            "policy": FI_ENACTMENT_GENESIS_ORIGINAL_ENACTMENT_PROFILE_V0,
        },
    )


def elaboration_account_root_for(
    *,
    source_occurrence_rows: tuple[SourceOccurrenceRow, ...],
    structural_occurrence_rows: tuple[StructuralSourceOccurrenceRow, ...],
    legal_content_rows: tuple[LegalContentContributionRow, ...],
    frontier_terminal: EnactmentGenesisFrontierTerminal,
    declared_occurrence_count: int,
    declared_structural_count: int,
    emitted_legal_count: int,
    collapsed_count: int,
    evidence_only_count: int,
    publication_only_count: int,
    proved_absence_count: int,
    source_gap_count: int,
    unsupported_count: int,
    rejected_count: int,
    unavailable_count: int,
    contradicted_count: int,
    structural_unsupported_count: int,
    structural_evidence_only_count: int,
    structural_unavailable_count: int,
    structural_source_gap_count: int,
    structural_other_count: int,
    topology_account_root: str,
    topology_computation_root: str,
    topology_root: str | None,
) -> str:
    return leaf_hash(
        "fi.enactment_genesis.elaboration_account",
        {
            "source_occurrence_rows": [
                source_occurrence_row_leaf(row) for row in source_occurrence_rows
            ],
            "structural_occurrence_rows": [
                structural_occurrence_row_leaf(row)
                for row in structural_occurrence_rows
            ],
            "legal_content_rows": [
                legal_content_row_leaf(row) for row in legal_content_rows
            ],
            "frontier_terminal": str(frontier_terminal),
            "declared_occurrence_count": declared_occurrence_count,
            "declared_structural_count": declared_structural_count,
            "emitted_legal_count": emitted_legal_count,
            "collapsed_count": collapsed_count,
            "evidence_only_count": evidence_only_count,
            "publication_only_count": publication_only_count,
            "proved_absence_count": proved_absence_count,
            "source_gap_count": source_gap_count,
            "unsupported_count": unsupported_count,
            "rejected_count": rejected_count,
            "unavailable_count": unavailable_count,
            "contradicted_count": contradicted_count,
            "structural_unsupported_count": structural_unsupported_count,
            "structural_evidence_only_count": structural_evidence_only_count,
            "structural_unavailable_count": structural_unavailable_count,
            "structural_source_gap_count": structural_source_gap_count,
            "structural_other_count": structural_other_count,
            "topology_account_root": topology_account_root,
            "topology_computation_root": topology_computation_root,
            "topology_root": topology_root,
            "policy": FI_ENACTMENT_GENESIS_ORIGINAL_ENACTMENT_PROFILE_V0,
        },
    )


def elaboration_root_for(
    *,
    request_root: str,
    account_root: str,
    outcome: EnactmentGenesisOutcome,
) -> str:
    return leaf_hash(
        "fi.enactment_genesis.elaboration",
        {
            "request_root": request_root,
            "account_root": account_root,
            "outcome": str(outcome),
            "policy": FI_ENACTMENT_GENESIS_ORIGINAL_ENACTMENT_PROFILE_V0,
        },
    )


def elaboration_claim_root_for(
    *,
    request_root: str,
    outcome: EnactmentGenesisOutcome,
    account_root: str,
    elaboration_root: str | None,
) -> str:
    return leaf_hash(
        "fi.enactment_genesis.elaboration_claim",
        {
            "request_root": request_root,
            "outcome": str(outcome),
            "account_root": account_root,
            "elaboration_root": elaboration_root,
            "policy": FI_ENACTMENT_GENESIS_ORIGINAL_ENACTMENT_PROFILE_V0,
        },
    )


def genesis_account_root_for(
    *,
    members: tuple[GenesisMemberRow, ...],
    crosswalk: tuple[SourceToGenesisCrosswalkRow, ...],
    predecessor_deltas: tuple[PredecessorDeltaRow, ...],
    frontier_terminal: EnactmentGenesisFrontierTerminal,
    full_work_claim: EnactmentGenesisFullWorkClaim,
    declared_member_count: int,
    compiled_member_count: int,
    nonpositive_member_count: int,
    unexplained_delta_count: int,
) -> str:
    return leaf_hash(
        "fi.enactment_genesis.account",
        {
            "members": [genesis_member_row_leaf(row) for row in members],
            "crosswalk": [crosswalk_row_leaf(row) for row in crosswalk],
            "predecessor_deltas": [
                predecessor_delta_row_leaf(row) for row in predecessor_deltas
            ],
            "frontier_terminal": str(frontier_terminal),
            "full_work_claim": str(full_work_claim),
            "declared_member_count": declared_member_count,
            "compiled_member_count": compiled_member_count,
            "nonpositive_member_count": nonpositive_member_count,
            "unexplained_delta_count": unexplained_delta_count,
            "policy": FI_ENACTMENT_GENESIS_ORIGINAL_ENACTMENT_PROFILE_V0,
        },
    )


def programme_root_for(
    *,
    request_root: str,
    account_root: str,
    outcome: EnactmentGenesisOutcome,
    member_roots: tuple[str, ...],
    bss_source_set_root: str | None,
    bss_claim_root: str,
) -> str:
    members_root = set_root(
        "fi.enactment_genesis.programme.members",
        member_roots,
    )
    return leaf_hash(
        "fi.enactment_genesis.programme",
        {
            "request_root": request_root,
            "account_root": account_root,
            "outcome": str(outcome),
            "members_root": members_root,
            "bss_source_set_root": bss_source_set_root,
            "bss_claim_root": bss_claim_root,
            "policy": FI_ENACTMENT_GENESIS_ORIGINAL_ENACTMENT_PROFILE_V0,
        },
    )


def genesis_claim_root_for(
    *,
    request_root: str,
    outcome: EnactmentGenesisOutcome,
    account_root: str,
    programme_root: str | None,
    full_work_claim: EnactmentGenesisFullWorkClaim,
) -> str:
    return leaf_hash(
        "fi.enactment_genesis.claim",
        {
            "request_root": request_root,
            "outcome": str(outcome),
            "account_root": account_root,
            "programme_root": programme_root,
            "full_work_claim": str(full_work_claim),
            "policy": FI_ENACTMENT_GENESIS_ORIGINAL_ENACTMENT_PROFILE_V0,
        },
    )
