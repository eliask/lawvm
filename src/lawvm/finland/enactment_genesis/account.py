"""Enactment-genesis account carriers and independent root constructors.

Root helpers are shared by producers and independent checkers so checkers can
recompute programme/claim roots without calling producers. Observation plane
only — see ``notes/LAWVM_BASE_ORIGIN_PROGRAM.md`` §6, §11.

Role-level ``SourceOccurrenceRow`` ledger and structural terminal ledger are
distinct denominators; roles are not collapsed into provisions.
"""

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from lawvm.finland.enactment_genesis.original_content_membership import (
        OriginalContentMembership,
    )

from lawvm.core.ir import IRNode
from lawvm.core.frozen_values import FrozenDict
from lawvm.core.semantic_types import IRNodeKind
from lawvm.substrate.canonical_json import JsonValue
from lawvm.finland.base_source_set.compartments import BaseCompartmentKind
from lawvm.finland.base_source_set.roles import BaseSourceRole
from lawvm.finland.enactment_genesis.request import (
    FI_ENACTMENT_GENESIS_INTERPRETATION_OBSERVATION_V1,
    FI_ENACTMENT_GENESIS_ORIGINAL_ENACTMENT_PROFILE_V0,
    FI_PLAIN_DIRECT_SECTION_CONTENT_V1,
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


class InterpretationDispositionKind(StrEnum):
    """Per-source disposition under the observation-interpretation facet."""

    POSITIVE_CANDIDATE = "positive_candidate"
    SCOPED_RESIDUAL = "scoped_residual"
    OUT_OF_OBSERVATION_SCOPE = "out_of_observation_scope"


class InterpretationCandidateKind(StrEnum):
    """Closed positive observation-candidate kinds for the first family."""

    TRANSPARENT_PROVISIONS_CARRIER = "transparent_provisions_carrier"
    SECTION_NODE = "section_node"


class InterpretationResidualRuleId(StrEnum):
    """Named residual reasons for the observation-interpretation facet."""

    UNSUPPORTED_POLICY = (
        "fi.enactment_genesis.interpretation.unsupported_policy"
    )
    UNRESOLVED_INTERPRETATION = (
        "fi.enactment_genesis.interpretation.unresolved"
    )
    OUTSIDE_FIRST_FAMILY = (
        "fi.enactment_genesis.interpretation.outside_first_family"
    )
    MIXED_OR_NONSECTION_WRAPPER_CHILDREN = (
        "fi.enactment_genesis.interpretation.mixed_or_nonsection_wrapper_children"
    )
    CARRIER_TEXT_TAIL_OR_UNKNOWN_ATTRIBUTE = (
        "fi.enactment_genesis.interpretation.carrier_text_tail_or_unknown_attribute"
    )
    NESTED_OR_FOREIGN_WRAPPER = (
        "fi.enactment_genesis.interpretation.nested_or_foreign_wrapper"
    )
    ATTACHMENTS_OR_REGION_UNRESOLVED = (
        "fi.enactment_genesis.interpretation.attachments_or_region_unresolved"
    )
    NESTED_CONTENT_UNINTERPRETED = (
        "fi.enactment_genesis.interpretation.nested_content_uninterpreted"
    )
    OUT_OF_POPULATION_RETAINED = (
        "fi.enactment_genesis.interpretation.out_of_population_retained"
    )
    SYNTAX_UNAVAILABLE = (
        "fi.enactment_genesis.interpretation.syntax_unavailable"
    )
    FORBIDDEN_POSITIVE_ARM = (
        "fi.enactment_genesis.interpretation.forbidden_positive_arm"
    )


class InterpretationResidualScopeKind(StrEnum):
    """Closed residual-scope alternatives (distinct from residual reason)."""

    SECTION_CANDIDATE_DESCENDANT = "section_candidate_descendant"
    NONCANDIDATE_SIBLING_SOURCE_SUBTREE = "noncandidate_sibling_source_subtree"
    OTHER_RETAINED_SOURCE_SCOPE = "other_retained_source_scope"
    SCOPE_UNAVAILABLE_OR_UNSUPPORTED = "scope_unavailable_or_unsupported"


# Exact first-family rule id (not a legal transparency ruling).
FI_INTERPRETATION_TRANSPARENT_PROVISIONS_WRAPPER_DIRECT_SECTIONS_V0 = (
    "fi.enactment_genesis.interpretation.transparent_provisions_wrapper_direct_sections_v0"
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

    def __post_init__(self) -> None:
        if (
            type(self.role) is not BaseSourceRole
            or type(self.compartment) is not BaseCompartmentKind
            or (self.content_digest is not None and type(self.content_digest) is not str)
            or (self.revision_id is not None and type(self.revision_id) is not str)
            or (self.selected_use_root is not None and type(self.selected_use_root) is not str)
            or (type(self.terminal) is not SourceOccurrenceTerminal)
            or (self.collapse_rule_id is not None and type(self.collapse_rule_id) is not str)
            or any(type(value) is not str for value in (self.occurrence_id, self.occurrence_root))
        ):
            raise TypeError("SourceOccurrenceRow requires exact immutable fields")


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

    def __post_init__(self) -> None:
        if (
            self.parent_occurrence_id is not None
            and type(self.parent_occurrence_id) is not str
            or type(self.channel) is not SourcePopulationChannel
            or type(self.region) is not SourceRegionKind
            or (type(self.terminal) is not SourceOccurrenceTerminal)
            or any(
                type(value) is not str
                for value in (
                    self.revision_id,
                    self.occurrence_id,
                    self.source_occurrence_leaf,
                    self.disposition_rule_id,
                    self.terminal_root,
                )
            )
        ):
            raise TypeError("StructuralSourceOccurrenceRow requires exact immutable fields")


@dataclass(frozen=True, slots=True)
class InterpretationResidualDecision:
    """Closed residual decision for one non-positive source occurrence."""

    disposition_kind: InterpretationDispositionKind
    residual_rule: InterpretationResidualRuleId
    witness_snippet: str | None


@dataclass(frozen=True, slots=True)
class InterpretationDispositionRow:
    """One per-source interpretation disposition (candidate facet, not terminal)."""

    revision_id: str
    occurrence_id: str
    disposition_kind: InterpretationDispositionKind
    residual_rule_id: InterpretationResidualRuleId | None
    candidate_id: str | None
    disposition_root: str

    def __post_init__(self) -> None:
        if (
            type(self.disposition_kind) is not InterpretationDispositionKind
            or (self.residual_rule_id is not None and type(self.residual_rule_id) is not InterpretationResidualRuleId)
            or (self.candidate_id is not None and type(self.candidate_id) is not str)
            or any(type(value) is not str for value in (self.revision_id, self.occurrence_id, self.disposition_root))
        ):
            raise TypeError("InterpretationDispositionRow requires exact immutable fields")


@dataclass(frozen=True, slots=True)
class TransparentCarrierProposalRow:
    """Observation proposal: transparent provisions carrier with zero own nodes."""

    candidate_id: str
    revision_id: str
    source_occurrence_id: str
    rule_id: str
    ordered_child_candidate_ids: tuple[str, ...]
    source_occurrence_leaf: str
    proposal_root: str

    def __post_init__(self) -> None:
        if type(self.ordered_child_candidate_ids) is not tuple or any(
            type(item) is not str for item in self.ordered_child_candidate_ids
        ):
            raise TypeError(
                "TransparentCarrierProposalRow.ordered_child_candidate_ids must be deeply immutable tuple[str, ...]"
            )
        if any(
            type(value) is not str
            for value in (
                self.candidate_id,
                self.revision_id,
                self.source_occurrence_id,
                self.rule_id,
                self.source_occurrence_leaf,
                self.proposal_root,
            )
        ):
            raise TypeError("TransparentCarrierProposalRow requires exact immutable fields")


@dataclass(frozen=True, slots=True)
class SectionNodeCandidateRow:
    """Observation proposal: one direct section-node candidate."""

    candidate_id: str
    revision_id: str
    source_occurrence_id: str
    rule_id: str
    source_occurrence_leaf: str
    subtree_evidence_root: str
    candidate_root: str

    def __post_init__(self) -> None:
        if any(
            type(value) is not str
            for value in (
                self.candidate_id,
                self.revision_id,
                self.source_occurrence_id,
                self.rule_id,
                self.source_occurrence_leaf,
                self.subtree_evidence_root,
                self.candidate_root,
            )
        ):
            raise TypeError("SectionNodeCandidateRow requires exact immutable fields")


@dataclass(frozen=True, slots=True)
class InterpretationSupportEdgeRow:
    """Ordered child-to-candidate support edge under a transparent carrier."""

    edge_id: str
    revision_id: str
    parent_candidate_id: str
    child_candidate_id: str
    child_source_occurrence_id: str
    ordinal: int
    edge_root: str

    def __post_init__(self) -> None:
        if (
            any(
                type(value) is not str
                for value in (
                    self.edge_id,
                    self.revision_id,
                    self.parent_candidate_id,
                    self.child_candidate_id,
                    self.child_source_occurrence_id,
                    self.edge_root,
                )
            )
            or type(self.ordinal) is not int
        ):
            raise TypeError("InterpretationSupportEdgeRow requires exact immutable fields")


@dataclass(frozen=True, slots=True)
class InterpretationResidualWitnessRow:
    """Scoped residual witness for a non-positive interpretation disposition.

    Scope association is independent of residual reason and of positive
    ``candidate_id`` on dispositions (non-positive dispositions keep
    ``candidate_id=None``). Exact local syntax evidence binds the frozen unit
    fields; a diagnostic snippet alone is not coverage.
    """

    revision_id: str
    occurrence_id: str
    residual_rule_id: InterpretationResidualRuleId
    witness_snippet: str | None
    scope_kind: InterpretationResidualScopeKind
    section_candidate_id: str | None
    section_source_occurrence_id: str | None
    source_region_root_occurrence_id: str | None
    source_body_occurrence_id: str | None
    syntax_unit_id: str | None
    source_occurrence_leaf: str | None
    local_syntax_evidence_root: str | None
    residual_root: str

    def __post_init__(self) -> None:
        if (
            type(self.residual_rule_id) is not InterpretationResidualRuleId
            or (self.witness_snippet is not None and type(self.witness_snippet) is not str)
            or type(self.scope_kind) is not InterpretationResidualScopeKind
            or (self.section_candidate_id is not None and type(self.section_candidate_id) is not str)
            or (self.section_source_occurrence_id is not None and type(self.section_source_occurrence_id) is not str)
            or (
                self.source_region_root_occurrence_id is not None
                and type(self.source_region_root_occurrence_id) is not str
            )
            or (self.source_body_occurrence_id is not None and type(self.source_body_occurrence_id) is not str)
            or (self.syntax_unit_id is not None and type(self.syntax_unit_id) is not str)
            or (self.source_occurrence_leaf is not None and type(self.source_occurrence_leaf) is not str)
            or (self.local_syntax_evidence_root is not None and type(self.local_syntax_evidence_root) is not str)
            or any(type(value) is not str for value in (self.revision_id, self.occurrence_id, self.residual_root))
        ):
            raise TypeError("InterpretationResidualWitnessRow requires exact immutable fields")


@dataclass(frozen=True, slots=True)
class InterpretationObservationFacet:
    """Typed interpretation-candidate facet over the structural denominator."""

    policy_id: str
    dispositions: tuple[InterpretationDispositionRow, ...]
    transparent_carriers: tuple[TransparentCarrierProposalRow, ...]
    section_candidates: tuple[SectionNodeCandidateRow, ...]
    support_edges: tuple[InterpretationSupportEdgeRow, ...]
    residual_witnesses: tuple[InterpretationResidualWitnessRow, ...]
    declared_disposition_count: int
    positive_carrier_count: int
    positive_section_count: int
    residual_count: int
    observation_root: str

    def __post_init__(self) -> None:
        if type(self.dispositions) is not tuple or any(
            type(item) is not InterpretationDispositionRow for item in self.dispositions
        ):
            raise TypeError(
                "InterpretationObservationFacet.dispositions must be deeply immutable tuple[InterpretationDispositionRow, ...]"
            )
        if type(self.transparent_carriers) is not tuple or any(
            type(item) is not TransparentCarrierProposalRow for item in self.transparent_carriers
        ):
            raise TypeError(
                "InterpretationObservationFacet.transparent_carriers must be deeply immutable tuple[TransparentCarrierProposalRow, ...]"
            )
        if type(self.section_candidates) is not tuple or any(
            type(item) is not SectionNodeCandidateRow for item in self.section_candidates
        ):
            raise TypeError(
                "InterpretationObservationFacet.section_candidates must be deeply immutable tuple[SectionNodeCandidateRow, ...]"
            )
        if type(self.support_edges) is not tuple or any(
            type(item) is not InterpretationSupportEdgeRow for item in self.support_edges
        ):
            raise TypeError(
                "InterpretationObservationFacet.support_edges must be deeply immutable tuple[InterpretationSupportEdgeRow, ...]"
            )
        if type(self.residual_witnesses) is not tuple or any(
            type(item) is not InterpretationResidualWitnessRow for item in self.residual_witnesses
        ):
            raise TypeError(
                "InterpretationObservationFacet.residual_witnesses must be deeply immutable tuple[InterpretationResidualWitnessRow, ...]"
            )
        if any(type(value) is not str for value in (self.policy_id, self.observation_root)) or any(
            type(value) is not int
            for value in (
                self.declared_disposition_count,
                self.positive_carrier_count,
                self.positive_section_count,
                self.residual_count,
            )
        ):
            raise TypeError("InterpretationObservationFacet requires exact immutable fields")


class PlainSectionContentDispositionKind(StrEnum):
    """Per-occurrence disposition under the plain-section content profile."""

    EMITTED_SECTION_CONTENT = "emitted_section_content"
    MAPPED_COMPONENT = "mapped_component"
    TRANSPARENT_CARRIER = "transparent_carrier"
    UNSUPPORTED_SHAPE = "unsupported_shape"
    OUT_OF_CONTENT_SCOPE = "out_of_content_scope"
    RETAINED_EVIDENCE = "retained_evidence"
    DUPLICATE_IDENTIFIER_BLOCKED = "duplicate_identifier_blocked"
    UNSUPPORTED_PROFILE = "unsupported_profile"


class PlainSectionComponentRole(StrEnum):
    SECTION = "section"
    NUM = "num"
    HEADING = "heading"
    SUBSECTION = "subsection"
    CONTENT_TEXT = "content_text"
    TRANSPARENT_CONTENT_CARRIER = "transparent_content_carrier"
    TRANSPARENT_WRAPPER_CONTEXT = "transparent_wrapper_context"


class PlainSectionResidualRuleId(StrEnum):
    """Named non-positive reasons for the plain-section content profile."""

    UNSUPPORTED_PROFILE = (
        "fi.enactment_genesis.plain_section.unsupported_profile"
    )
    UNSUPPORTED_SHAPE = (
        "fi.enactment_genesis.plain_section.unsupported_shape"
    )
    IDENTIFIER_CONFLICT = (
        "fi.enactment_genesis.plain_section.identifier_conflict"
    )
    DUPLICATE_EID = (
        "fi.enactment_genesis.plain_section.duplicate_eid"
    )
    OUT_OF_CONTENT_SCOPE = (
        "fi.enactment_genesis.plain_section.out_of_content_scope"
    )
    EMPTY_AFTER_BOUNDARY_TRIM = (
        "fi.enactment_genesis.plain_section.empty_after_boundary_trim"
    )
    UNRESOLVED_EXTERNAL_PLACEMENT = (
        "fi.enactment_genesis.plain_section.unresolved_external_placement"
    )
    UNRESOLVED_TEMPORAL_APPLICABILITY = (
        "fi.enactment_genesis.plain_section.unresolved_temporal_applicability"
    )


class PlainSectionNormalizationRuleId(StrEnum):
    """transport_cleanup family — XML boundary whitespace only."""

    XML_BOUNDARY_WHITESPACE = (
        "fi.enactment_genesis.transport_cleanup.xml_boundary_whitespace_v1"
    )


class BoundedContentBankClaim(StrEnum):
    """Nominal bank claim — never full-state / checked-origin / programme-complete."""

    BOUNDED_UNPLACED_CONTENT_ONLY = "BoundedUnplacedContentOnly"
    REFUSED = "BoundedContentBankRefused"
    EMPTY = "BoundedContentBankEmpty"


@dataclass(frozen=True, slots=True)
class PlainSectionNormalizationWitness:
    """Before/after witness for a named boundary-whitespace normalization."""

    rule_id: PlainSectionNormalizationRuleId
    source_occurrence_id: str
    revision_id: str
    before_text: str
    after_text: str
    witness_root: str

    def __post_init__(self) -> None:
        if type(self.rule_id) is not PlainSectionNormalizationRuleId or any(
            type(value) is not str
            for value in (
                self.source_occurrence_id,
                self.revision_id,
                self.before_text,
                self.after_text,
                self.witness_root,
            )
        ):
            raise TypeError("PlainSectionNormalizationWitness requires exact immutable fields")


@dataclass(frozen=True, slots=True)
class PlainSectionMappingRow:
    """Source occurrence → contribution component or transparent carrier."""

    mapping_id: str
    revision_id: str
    source_occurrence_id: str
    contribution_key: str | None
    component_role: PlainSectionComponentRole
    mapping_root: str

    def __post_init__(self) -> None:
        if (
            self.contribution_key is not None
            and type(self.contribution_key) is not str
            or type(self.component_role) is not PlainSectionComponentRole
            or any(
                type(value) is not str
                for value in (self.mapping_id, self.revision_id, self.source_occurrence_id, self.mapping_root)
            )
        ):
            raise TypeError("PlainSectionMappingRow requires exact immutable fields")


@dataclass(frozen=True, slots=True)
class PlainSectionResolutionWitness:
    """Explicit resolution of a prior unsupported structural terminal."""

    revision_id: str
    occurrence_id: str
    old_terminal: str
    old_terminal_root: str
    rule_id: str
    new_disposition: PlainSectionContentDispositionKind
    contribution_key: str | None
    resolution_root: str

    def __post_init__(self) -> None:
        if (
            type(self.new_disposition) is not PlainSectionContentDispositionKind
            or (self.contribution_key is not None and type(self.contribution_key) is not str)
            or any(
                type(value) is not str
                for value in (
                    self.revision_id,
                    self.occurrence_id,
                    self.old_terminal,
                    self.old_terminal_root,
                    self.rule_id,
                    self.resolution_root,
                )
            )
        ):
            raise TypeError("PlainSectionResolutionWitness requires exact immutable fields")


@dataclass(frozen=True, slots=True)
class PlainSectionContentDispositionRow:
    revision_id: str
    occurrence_id: str
    disposition_kind: PlainSectionContentDispositionKind
    residual_rule_id: PlainSectionResidualRuleId | None
    contribution_key: str | None
    disposition_root: str

    def __post_init__(self) -> None:
        if (
            type(self.disposition_kind) is not PlainSectionContentDispositionKind
            or (self.residual_rule_id is not None and type(self.residual_rule_id) is not PlainSectionResidualRuleId)
            or (self.contribution_key is not None and type(self.contribution_key) is not str)
            or any(type(value) is not str for value in (self.revision_id, self.occurrence_id, self.disposition_root))
        ):
            raise TypeError("PlainSectionContentDispositionRow requires exact immutable fields")


@dataclass(frozen=True, slots=True)
class PlainSectionContentContribution:
    """Unplaced section IRNode with complete support under the content profile."""

    contribution_key: str
    profile_id: str
    work_id: str
    revision_id: str
    source_section_eid: str
    source_section_occurrence_id: str
    section_value: IRNode
    content_value_root: str
    support_root: str
    evidence_root: str
    unresolved_external_placement: bool
    unresolved_temporal_applicability: bool
    contribution_root: str

    def __post_init__(self) -> None:
        if any(
            type(value) is not str
            for value in (
                self.contribution_key,
                self.profile_id,
                self.work_id,
                self.revision_id,
                self.source_section_eid,
                self.source_section_occurrence_id,
                self.content_value_root,
                self.support_root,
                self.evidence_root,
                self.contribution_root,
            )
        ) or any(
            type(value) is not bool
            for value in (self.unresolved_external_placement, self.unresolved_temporal_applicability)
        ):
            raise TypeError("PlainSectionContentContribution requires exact immutable fields")
        _require_immutable_section_value(self.section_value)


@dataclass(frozen=True, slots=True)
class PlainSectionContentAccount:
    """Total disposition account over topology occurrences for plain sections."""

    profile_id: str
    dispositions: tuple[PlainSectionContentDispositionRow, ...]
    contributions: tuple[PlainSectionContentContribution, ...]
    mappings: tuple[PlainSectionMappingRow, ...]
    normalizations: tuple[PlainSectionNormalizationWitness, ...]
    resolutions: tuple[PlainSectionResolutionWitness, ...]
    declared_disposition_count: int
    contribution_count: int
    unsupported_count: int
    account_root: str

    def __post_init__(self) -> None:
        if type(self.dispositions) is not tuple or any(
            type(item) is not PlainSectionContentDispositionRow for item in self.dispositions
        ):
            raise TypeError(
                "PlainSectionContentAccount.dispositions must be deeply immutable tuple[PlainSectionContentDispositionRow, ...]"
            )
        if type(self.contributions) is not tuple or any(
            type(item) is not PlainSectionContentContribution for item in self.contributions
        ):
            raise TypeError(
                "PlainSectionContentAccount.contributions must be deeply immutable tuple[PlainSectionContentContribution, ...]"
            )
        if type(self.mappings) is not tuple or any(type(item) is not PlainSectionMappingRow for item in self.mappings):
            raise TypeError(
                "PlainSectionContentAccount.mappings must be deeply immutable tuple[PlainSectionMappingRow, ...]"
            )
        if type(self.normalizations) is not tuple or any(
            type(item) is not PlainSectionNormalizationWitness for item in self.normalizations
        ):
            raise TypeError(
                "PlainSectionContentAccount.normalizations must be deeply immutable tuple[PlainSectionNormalizationWitness, ...]"
            )
        if type(self.resolutions) is not tuple or any(
            type(item) is not PlainSectionResolutionWitness for item in self.resolutions
        ):
            raise TypeError(
                "PlainSectionContentAccount.resolutions must be deeply immutable tuple[PlainSectionResolutionWitness, ...]"
            )
        if any(type(value) is not str for value in (self.profile_id, self.account_root)) or any(
            type(value) is not int
            for value in (self.declared_disposition_count, self.contribution_count, self.unsupported_count)
        ):
            raise TypeError("PlainSectionContentAccount requires exact immutable fields")


@dataclass(frozen=True, slots=True)
class BoundedPlainSectionContentBank:
    """Immediate compute receiver for unplaced plain-section contributions."""

    profile_id: str
    claim: BoundedContentBankClaim
    contributions: tuple[PlainSectionContentContribution, ...]
    content_account_root: str
    bank_root: str

    def __post_init__(self) -> None:
        if type(self.contributions) is not tuple or any(
            type(item) is not PlainSectionContentContribution for item in self.contributions
        ):
            raise TypeError(
                "BoundedPlainSectionContentBank.contributions must be deeply immutable tuple[PlainSectionContentContribution, ...]"
            )
        if type(self.claim) is not BoundedContentBankClaim or any(
            type(value) is not str for value in (self.profile_id, self.content_account_root, self.bank_root)
        ):
            raise TypeError("BoundedPlainSectionContentBank requires exact immutable fields")


@dataclass(frozen=True, slots=True)
class PlainSectionBuildPackage:
    """Named carrier for one successfully built plain-section contribution."""

    contribution: PlainSectionContentContribution
    mappings: tuple[PlainSectionMappingRow, ...]
    normalizations: tuple[PlainSectionNormalizationWitness, ...]
    resolutions: tuple[PlainSectionResolutionWitness, ...]
    dispositions: tuple[PlainSectionContentDispositionRow, ...]
    owned_occurrence_ids: frozenset[str]


@dataclass(frozen=True, slots=True)
class ExpectedPlainSectionNormalization:
    """Checker-derived expected boundary-whitespace normalization witness."""

    occurrence_id: str
    revision_id: str
    before_text: str
    after_text: str
    rule_id: PlainSectionNormalizationRuleId


@dataclass(frozen=True, slots=True)
class ExpectedPlainSectionMapping:
    """Checker-derived expected mapping row (positive component or wrapper)."""

    mapping_id: str
    revision_id: str
    source_occurrence_id: str
    contribution_key: str | None
    component_role: PlainSectionComponentRole


@dataclass(frozen=True, slots=True)
class ExpectedPlainSectionResolution:
    """Checker-derived expected resolution of a prior structural terminal."""

    revision_id: str
    occurrence_id: str
    old_terminal: str
    old_terminal_root: str
    rule_id: str
    new_disposition: PlainSectionContentDispositionKind
    contribution_key: str | None


@dataclass(frozen=True, slots=True)
class ExpectedPlainSectionDisposition:
    """Checker-derived expected per-occurrence content disposition."""

    revision_id: str
    occurrence_id: str
    disposition_kind: PlainSectionContentDispositionKind
    residual_rule_id: PlainSectionResidualRuleId | None
    contribution_key: str | None


@dataclass(frozen=True, slots=True)
class ExpectedPlainSectionContribution:
    """Checker-derived expected positive contribution (no producer re-entry)."""

    contribution_key: str
    source_section_eid: str
    source_section_occurrence_id: str
    revision_id: str
    content_value_root: str
    section_number: int
    subsection_count: int
    section_value: IRNode
    owned_occurrence_ids: frozenset[str]
    mapping_roles: tuple[tuple[str, PlainSectionComponentRole], ...]
    normalization_expectations: tuple[ExpectedPlainSectionNormalization, ...]
    syntax_subtree_evidence_root: str


@dataclass(frozen=True, slots=True)
class ExpectedPlainSectionRelation:
    """Complete checker-derived support / disposition / resolution relation."""

    contributions: tuple[ExpectedPlainSectionContribution, ...]
    mappings: tuple[ExpectedPlainSectionMapping, ...]
    normalizations: tuple[ExpectedPlainSectionNormalization, ...]
    resolutions: tuple[ExpectedPlainSectionResolution, ...]
    dispositions: tuple[ExpectedPlainSectionDisposition, ...]


@dataclass(frozen=True, slots=True)
class ExpectedPlainSectionBuildPackage:
    """Named carrier for one checker-derived plain-section build result."""

    contribution: ExpectedPlainSectionContribution
    mappings: tuple[ExpectedPlainSectionMapping, ...]
    normalizations: tuple[ExpectedPlainSectionNormalization, ...]
    resolutions: tuple[ExpectedPlainSectionResolution, ...]
    dispositions: tuple[ExpectedPlainSectionDisposition, ...]


@dataclass(frozen=True, slots=True)
class LegalContentContributionRow:
    """Legal-content contribution derived from frozen BSS compartments."""

    compartment: BaseCompartmentKind
    contributor_occurrence_ids: tuple[str, ...]
    contribution_root: str

    def __post_init__(self) -> None:
        if type(self.contributor_occurrence_ids) is not tuple or any(
            type(item) is not str for item in self.contributor_occurrence_ids
        ):
            raise TypeError(
                "LegalContentContributionRow.contributor_occurrence_ids must be deeply immutable tuple[str, ...]"
            )
        if type(self.compartment) is not BaseCompartmentKind or type(self.contribution_root) is not str:
            raise TypeError("LegalContentContributionRow requires exact immutable fields")


@dataclass(frozen=True, slots=True)
class GenesisMemberRow:
    """One genesis-programme member with intrinsic occurrence identity."""

    member_id: str
    occurrence_id: str
    role: BaseSourceRole
    compartment: BaseCompartmentKind
    content_digest: str
    revision_id: str
    selected_use_root: str | None
    terminal: GenesisMemberTerminal
    render_equality_key: str
    member_root: str

    def __post_init__(self) -> None:
        if (
            type(self.role) is not BaseSourceRole
            or type(self.compartment) is not BaseCompartmentKind
            or (self.selected_use_root is not None and type(self.selected_use_root) is not str)
            or (type(self.terminal) is not GenesisMemberTerminal)
            or any(
                type(value) is not str
                for value in (
                    self.member_id,
                    self.occurrence_id,
                    self.content_digest,
                    self.revision_id,
                    self.render_equality_key,
                    self.member_root,
                )
            )
        ):
            raise TypeError("GenesisMemberRow requires exact immutable fields")


@dataclass(frozen=True, slots=True)
class SourceToGenesisCrosswalkRow:
    source_occurrence_id: str
    genesis_member_id: str | None
    terminal: SourceOccurrenceTerminal
    crosswalk_root: str

    def __post_init__(self) -> None:
        if (
            self.genesis_member_id is not None
            and type(self.genesis_member_id) is not str
            or type(self.terminal) is not SourceOccurrenceTerminal
            or any(type(value) is not str for value in (self.source_occurrence_id, self.crosswalk_root))
        ):
            raise TypeError("SourceToGenesisCrosswalkRow requires exact immutable fields")


@dataclass(frozen=True, slots=True)
class PredecessorDeltaRow:
    observation_id: str
    fingerprint: str
    delta_class: PredecessorDeltaClass
    matched_member_id: str | None
    delta_root: str

    def __post_init__(self) -> None:
        if (
            type(self.delta_class) is not PredecessorDeltaClass
            or (self.matched_member_id is not None and type(self.matched_member_id) is not str)
            or any(type(value) is not str for value in (self.observation_id, self.fingerprint, self.delta_root))
        ):
            raise TypeError("PredecessorDeltaRow requires exact immutable fields")


@dataclass(frozen=True, slots=True)
class FinlandBaseElaborationAccount:
    source_occurrence_rows: tuple[SourceOccurrenceRow, ...]
    structural_occurrence_rows: tuple[StructuralSourceOccurrenceRow, ...]
    legal_content_rows: tuple[LegalContentContributionRow, ...]
    interpretation_observation: InterpretationObservationFacet
    plain_section_content: PlainSectionContentAccount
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

    def __post_init__(self) -> None:
        if type(self.source_occurrence_rows) is not tuple or any(
            type(item) is not SourceOccurrenceRow for item in self.source_occurrence_rows
        ):
            raise TypeError(
                "FinlandBaseElaborationAccount.source_occurrence_rows must be deeply immutable tuple[SourceOccurrenceRow, ...]"
            )
        if type(self.structural_occurrence_rows) is not tuple or any(
            type(item) is not StructuralSourceOccurrenceRow for item in self.structural_occurrence_rows
        ):
            raise TypeError(
                "FinlandBaseElaborationAccount.structural_occurrence_rows must be deeply immutable tuple[StructuralSourceOccurrenceRow, ...]"
            )
        if type(self.legal_content_rows) is not tuple or any(
            type(item) is not LegalContentContributionRow for item in self.legal_content_rows
        ):
            raise TypeError(
                "FinlandBaseElaborationAccount.legal_content_rows must be deeply immutable tuple[LegalContentContributionRow, ...]"
            )
        if (
            type(self.interpretation_observation) is not InterpretationObservationFacet
            or type(self.plain_section_content) is not PlainSectionContentAccount
            or type(self.frontier_terminal) is not EnactmentGenesisFrontierTerminal
            or (self.topology_root is not None and type(self.topology_root) is not str)
            or any(
                type(value) is not int
                for value in (
                    self.declared_occurrence_count,
                    self.declared_structural_count,
                    self.emitted_legal_count,
                    self.collapsed_count,
                    self.evidence_only_count,
                    self.publication_only_count,
                    self.proved_absence_count,
                    self.source_gap_count,
                    self.unsupported_count,
                    self.rejected_count,
                    self.unavailable_count,
                    self.contradicted_count,
                    self.structural_unsupported_count,
                    self.structural_evidence_only_count,
                    self.structural_unavailable_count,
                    self.structural_source_gap_count,
                    self.structural_other_count,
                )
            )
            or any(
                type(value) is not str
                for value in (self.topology_account_root, self.topology_computation_root, self.account_root)
            )
        ):
            raise TypeError("FinlandBaseElaborationAccount requires exact immutable fields")


@dataclass(frozen=True, slots=True)
class FinlandBaseElaborationComputation:
    request: FinlandEnactmentGenesisRequest
    outcome: EnactmentGenesisOutcome
    account: FinlandBaseElaborationAccount
    elaboration_root: str | None
    claim_root: str

    def __post_init__(self) -> None:
        if (
            type(self.request) is not FinlandEnactmentGenesisRequest
            or type(self.outcome) is not EnactmentGenesisOutcome
            or type(self.account) is not FinlandBaseElaborationAccount
            or (self.elaboration_root is not None and type(self.elaboration_root) is not str)
            or (type(self.claim_root) is not str)
        ):
            raise TypeError("FinlandBaseElaborationComputation requires exact immutable fields")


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

    def __post_init__(self) -> None:
        if type(self.members) is not tuple or any(type(item) is not GenesisMemberRow for item in self.members):
            raise TypeError(
                "FinlandEnactmentGenesisAccount.members must be deeply immutable tuple[GenesisMemberRow, ...]"
            )
        if type(self.crosswalk) is not tuple or any(
            type(item) is not SourceToGenesisCrosswalkRow for item in self.crosswalk
        ):
            raise TypeError(
                "FinlandEnactmentGenesisAccount.crosswalk must be deeply immutable tuple[SourceToGenesisCrosswalkRow, ...]"
            )
        if type(self.predecessor_deltas) is not tuple or any(
            type(item) is not PredecessorDeltaRow for item in self.predecessor_deltas
        ):
            raise TypeError(
                "FinlandEnactmentGenesisAccount.predecessor_deltas must be deeply immutable tuple[PredecessorDeltaRow, ...]"
            )
        if (
            type(self.frontier_terminal) is not EnactmentGenesisFrontierTerminal
            or type(self.full_work_claim) is not EnactmentGenesisFullWorkClaim
            or any(
                type(value) is not int
                for value in (
                    self.declared_member_count,
                    self.compiled_member_count,
                    self.nonpositive_member_count,
                    self.unexplained_delta_count,
                )
            )
            or (type(self.account_root) is not str)
        ):
            raise TypeError("FinlandEnactmentGenesisAccount requires exact immutable fields")


@dataclass(frozen=True, slots=True)
class FinlandEnactmentGenesisComputation:
    request: FinlandEnactmentGenesisRequest
    elaboration: FinlandBaseElaborationComputation
    outcome: EnactmentGenesisOutcome
    account: FinlandEnactmentGenesisAccount
    programme_root: str | None
    claim_root: str
    bounded_plain_section_content_bank: BoundedPlainSectionContentBank
    original_content_membership: "OriginalContentMembership | None" = None

    def __post_init__(self) -> None:
        if (
            type(self.request) is not FinlandEnactmentGenesisRequest
            or type(self.elaboration) is not FinlandBaseElaborationComputation
            or type(self.outcome) is not EnactmentGenesisOutcome
            or (type(self.account) is not FinlandEnactmentGenesisAccount)
            or (self.programme_root is not None and type(self.programme_root) is not str)
            or (type(self.bounded_plain_section_content_bank) is not BoundedPlainSectionContentBank)
            or (type(self.claim_root) is not str)
        ):
            raise TypeError("FinlandEnactmentGenesisComputation requires exact immutable fields")
        _require_immutable_original_content_membership(self.original_content_membership)


def _require_immutable_original_content_membership(value: "OriginalContentMembership | None") -> None:
    """Admit external membership at the genesis computation constructor."""
    from lawvm.finland.enactment_genesis.original_content_membership import (
        OriginalContentMembership,
        OriginalContentSectionMember,
    )

    if value is None:
        return
    if type(value) is not OriginalContentMembership:
        raise TypeError("OriginalContentMembership must be exact for genesis reuse")
    if type(value.members) is not tuple or any(
        type(item) is not OriginalContentSectionMember for item in value.members
    ):
        raise TypeError(
            "OriginalContentMembership.members must be deeply immutable tuple[OriginalContentSectionMember, ...]"
        )
    if type(value.population_root) is not str:
        raise TypeError("OriginalContentMembership.population_root must be an exact str")
    for member in value.members:
        if member.cell_binding_grammar is not None and type(member.cell_binding_grammar) is not str:
            raise TypeError("OriginalContentSectionMember.cell_binding_grammar must be deeply immutable str | None")
        if any(
            type(value) is not str
            for value in (
                member.revision_id,
                member.section_eid,
                member.section_occurrence_id,
                member.family_id,
                member.anchor_occurrence_id,
            )
        ):
            raise TypeError("OriginalContentSectionMember requires exact str fields")


def _require_immutable_section_value(node: IRNode) -> None:
    """Qualify retained IR contents without copying or changing the core owner."""
    if (
        type(node) is not IRNode
        or type(node.kind) is not IRNodeKind
        or (node.label is not None and type(node.label) is not str)
        or type(node.text) is not str
        or type(node.children) is not tuple
        or type(node.attrs) is not FrozenDict
    ):
        raise TypeError("PlainSectionContentContribution.section_value must be deeply immutable IRNode")
    _require_immutable_ir_attribute(node.attrs)
    for child in node.children:
        _require_immutable_section_value(child)


def _require_immutable_ir_attribute(value: JsonValue) -> None:
    if value is None or type(value) in (str, int, float, bool):
        return
    if type(value) is FrozenDict:
        for key, child in value.items():
            if type(key) is not str:
                raise TypeError("PlainSectionContentContribution IR attribute keys must be exact str")
            _require_immutable_ir_attribute(child)
        return
    if type(value) in (tuple, frozenset):
        for child in value:
            _require_immutable_ir_attribute(child)
        return
    raise TypeError("PlainSectionContentContribution IR attributes must be deeply immutable")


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


def interpretation_disposition_row_leaf(row: InterpretationDispositionRow) -> str:
    return leaf_hash(
        "fi.enactment_genesis.interpretation_disposition",
        {
            "revision_id": row.revision_id,
            "occurrence_id": row.occurrence_id,
            "disposition_kind": str(row.disposition_kind),
            "residual_rule_id": (
                None if row.residual_rule_id is None else str(row.residual_rule_id)
            ),
            "candidate_id": row.candidate_id,
            "disposition_root": row.disposition_root,
        },
    )


def transparent_carrier_proposal_leaf(row: TransparentCarrierProposalRow) -> str:
    return leaf_hash(
        "fi.enactment_genesis.transparent_carrier_proposal",
        {
            "candidate_id": row.candidate_id,
            "revision_id": row.revision_id,
            "source_occurrence_id": row.source_occurrence_id,
            "rule_id": row.rule_id,
            "ordered_child_candidate_ids": list(row.ordered_child_candidate_ids),
            "source_occurrence_leaf": row.source_occurrence_leaf,
            "proposal_root": row.proposal_root,
        },
    )


def section_node_candidate_leaf(row: SectionNodeCandidateRow) -> str:
    return leaf_hash(
        "fi.enactment_genesis.section_node_candidate",
        {
            "candidate_id": row.candidate_id,
            "revision_id": row.revision_id,
            "source_occurrence_id": row.source_occurrence_id,
            "rule_id": row.rule_id,
            "source_occurrence_leaf": row.source_occurrence_leaf,
            "subtree_evidence_root": row.subtree_evidence_root,
            "candidate_root": row.candidate_root,
        },
    )


def interpretation_support_edge_leaf(row: InterpretationSupportEdgeRow) -> str:
    return leaf_hash(
        "fi.enactment_genesis.interpretation_support_edge",
        {
            "edge_id": row.edge_id,
            "revision_id": row.revision_id,
            "parent_candidate_id": row.parent_candidate_id,
            "child_candidate_id": row.child_candidate_id,
            "child_source_occurrence_id": row.child_source_occurrence_id,
            "ordinal": row.ordinal,
            "edge_root": row.edge_root,
        },
    )


def interpretation_residual_witness_leaf(
    row: InterpretationResidualWitnessRow,
) -> str:
    return leaf_hash(
        "fi.enactment_genesis.interpretation_residual_witness",
        {
            "revision_id": row.revision_id,
            "occurrence_id": row.occurrence_id,
            "residual_rule_id": str(row.residual_rule_id),
            "witness_snippet": row.witness_snippet,
            "scope_kind": str(row.scope_kind),
            "section_candidate_id": row.section_candidate_id,
            "section_source_occurrence_id": row.section_source_occurrence_id,
            "source_region_root_occurrence_id": (
                row.source_region_root_occurrence_id
            ),
            "source_body_occurrence_id": row.source_body_occurrence_id,
            "syntax_unit_id": row.syntax_unit_id,
            "source_occurrence_leaf": row.source_occurrence_leaf,
            "local_syntax_evidence_root": row.local_syntax_evidence_root,
            "residual_root": row.residual_root,
        },
    )


def interpretation_disposition_root_for(
    *,
    revision_id: str,
    occurrence_id: str,
    disposition_kind: InterpretationDispositionKind,
    residual_rule_id: InterpretationResidualRuleId | None,
    candidate_id: str | None,
    policy_id: str,
) -> str:
    return leaf_hash(
        "fi.enactment_genesis.interpretation_disposition_value",
        {
            "revision_id": revision_id,
            "occurrence_id": occurrence_id,
            "disposition_kind": str(disposition_kind),
            "residual_rule_id": (
                None if residual_rule_id is None else str(residual_rule_id)
            ),
            "candidate_id": candidate_id,
            "policy_id": policy_id,
        },
    )


def transparent_carrier_proposal_root_for(
    *,
    candidate_id: str,
    revision_id: str,
    source_occurrence_id: str,
    rule_id: str,
    ordered_child_candidate_ids: tuple[str, ...],
    source_occurrence_leaf: str,
    policy_id: str,
) -> str:
    return leaf_hash(
        "fi.enactment_genesis.transparent_carrier_proposal_value",
        {
            "candidate_id": candidate_id,
            "revision_id": revision_id,
            "source_occurrence_id": source_occurrence_id,
            "rule_id": rule_id,
            "ordered_child_candidate_ids": list(ordered_child_candidate_ids),
            "source_occurrence_leaf": source_occurrence_leaf,
            "policy_id": policy_id,
        },
    )


def section_node_candidate_root_for(
    *,
    candidate_id: str,
    revision_id: str,
    source_occurrence_id: str,
    rule_id: str,
    source_occurrence_leaf: str,
    subtree_evidence_root: str,
    policy_id: str,
) -> str:
    return leaf_hash(
        "fi.enactment_genesis.section_node_candidate_value",
        {
            "candidate_id": candidate_id,
            "revision_id": revision_id,
            "source_occurrence_id": source_occurrence_id,
            "rule_id": rule_id,
            "source_occurrence_leaf": source_occurrence_leaf,
            "subtree_evidence_root": subtree_evidence_root,
            "policy_id": policy_id,
        },
    )


def interpretation_support_edge_root_for(
    *,
    edge_id: str,
    revision_id: str,
    parent_candidate_id: str,
    child_candidate_id: str,
    child_source_occurrence_id: str,
    ordinal: int,
    policy_id: str,
) -> str:
    return leaf_hash(
        "fi.enactment_genesis.interpretation_support_edge_value",
        {
            "edge_id": edge_id,
            "revision_id": revision_id,
            "parent_candidate_id": parent_candidate_id,
            "child_candidate_id": child_candidate_id,
            "child_source_occurrence_id": child_source_occurrence_id,
            "ordinal": ordinal,
            "policy_id": policy_id,
        },
    )


def interpretation_residual_root_for(
    *,
    revision_id: str,
    occurrence_id: str,
    residual_rule_id: InterpretationResidualRuleId,
    witness_snippet: str | None,
    scope_kind: InterpretationResidualScopeKind,
    section_candidate_id: str | None,
    section_source_occurrence_id: str | None,
    source_region_root_occurrence_id: str | None,
    source_body_occurrence_id: str | None,
    syntax_unit_id: str | None,
    source_occurrence_leaf: str | None,
    local_syntax_evidence_root: str | None,
    policy_id: str,
) -> str:
    return leaf_hash(
        "fi.enactment_genesis.interpretation_residual_value",
        {
            "revision_id": revision_id,
            "occurrence_id": occurrence_id,
            "residual_rule_id": str(residual_rule_id),
            "witness_snippet": witness_snippet,
            "scope_kind": str(scope_kind),
            "section_candidate_id": section_candidate_id,
            "section_source_occurrence_id": section_source_occurrence_id,
            "source_region_root_occurrence_id": (
                source_region_root_occurrence_id
            ),
            "source_body_occurrence_id": source_body_occurrence_id,
            "syntax_unit_id": syntax_unit_id,
            "source_occurrence_leaf": source_occurrence_leaf,
            "local_syntax_evidence_root": local_syntax_evidence_root,
            "policy_id": policy_id,
        },
    )


def interpretation_observation_root_for(
    *,
    policy_id: str,
    dispositions: tuple[InterpretationDispositionRow, ...],
    transparent_carriers: tuple[TransparentCarrierProposalRow, ...],
    section_candidates: tuple[SectionNodeCandidateRow, ...],
    support_edges: tuple[InterpretationSupportEdgeRow, ...],
    residual_witnesses: tuple[InterpretationResidualWitnessRow, ...],
    declared_disposition_count: int,
    positive_carrier_count: int,
    positive_section_count: int,
    residual_count: int,
) -> str:
    return leaf_hash(
        "fi.enactment_genesis.interpretation_observation",
        {
            "policy_id": policy_id,
            "dispositions": [
                interpretation_disposition_row_leaf(row) for row in dispositions
            ],
            "transparent_carriers": [
                transparent_carrier_proposal_leaf(row) for row in transparent_carriers
            ],
            "section_candidates": [
                section_node_candidate_leaf(row) for row in section_candidates
            ],
            "support_edges": [
                interpretation_support_edge_leaf(row) for row in support_edges
            ],
            "residual_witnesses": [
                interpretation_residual_witness_leaf(row)
                for row in residual_witnesses
            ],
            "declared_disposition_count": declared_disposition_count,
            "positive_carrier_count": positive_carrier_count,
            "positive_section_count": positive_section_count,
            "residual_count": residual_count,
            "genesis_policy": FI_ENACTMENT_GENESIS_ORIGINAL_ENACTMENT_PROFILE_V0,
            "default_interpretation_policy": (
                FI_ENACTMENT_GENESIS_INTERPRETATION_OBSERVATION_V1
            ),
        },
    )



def plain_section_ir_value_root(node: IRNode) -> str:
    """Content-value root over kind/label/text/children — attrs excluded."""
    return leaf_hash(
        "fi.enactment_genesis.plain_section.ir_node",
        {
            "kind": node.kind.value,
            "label": node.label,
            "text": node.text,
            "children": [plain_section_ir_value_root(child) for child in node.children],
        },
    )


def plain_section_normalization_witness_leaf(
    row: PlainSectionNormalizationWitness,
) -> str:
    return leaf_hash(
        "fi.enactment_genesis.plain_section.normalization_witness",
        {
            "rule_id": str(row.rule_id),
            "source_occurrence_id": row.source_occurrence_id,
            "revision_id": row.revision_id,
            "before_text": row.before_text,
            "after_text": row.after_text,
            "witness_root": row.witness_root,
        },
    )


def plain_section_mapping_row_leaf(row: PlainSectionMappingRow) -> str:
    return leaf_hash(
        "fi.enactment_genesis.plain_section.mapping",
        {
            "mapping_id": row.mapping_id,
            "revision_id": row.revision_id,
            "source_occurrence_id": row.source_occurrence_id,
            "contribution_key": row.contribution_key,
            "component_role": str(row.component_role),
            "mapping_root": row.mapping_root,
        },
    )


def plain_section_resolution_witness_leaf(
    row: PlainSectionResolutionWitness,
) -> str:
    return leaf_hash(
        "fi.enactment_genesis.plain_section.resolution",
        {
            "revision_id": row.revision_id,
            "occurrence_id": row.occurrence_id,
            "old_terminal": row.old_terminal,
            "old_terminal_root": row.old_terminal_root,
            "rule_id": row.rule_id,
            "new_disposition": str(row.new_disposition),
            "contribution_key": row.contribution_key,
            "resolution_root": row.resolution_root,
        },
    )


def plain_section_disposition_row_leaf(
    row: PlainSectionContentDispositionRow,
) -> str:
    return leaf_hash(
        "fi.enactment_genesis.plain_section.disposition",
        {
            "revision_id": row.revision_id,
            "occurrence_id": row.occurrence_id,
            "disposition_kind": str(row.disposition_kind),
            "residual_rule_id": (
                None if row.residual_rule_id is None else str(row.residual_rule_id)
            ),
            "contribution_key": row.contribution_key,
            "disposition_root": row.disposition_root,
        },
    )


def plain_section_contribution_leaf(row: PlainSectionContentContribution) -> str:
    return leaf_hash(
        "fi.enactment_genesis.plain_section.contribution",
        {
            "contribution_key": row.contribution_key,
            "profile_id": row.profile_id,
            "work_id": row.work_id,
            "revision_id": row.revision_id,
            "source_section_eid": row.source_section_eid,
            "source_section_occurrence_id": row.source_section_occurrence_id,
            "content_value_root": row.content_value_root,
            "support_root": row.support_root,
            "evidence_root": row.evidence_root,
            "unresolved_external_placement": row.unresolved_external_placement,
            "unresolved_temporal_applicability": (
                row.unresolved_temporal_applicability
            ),
            "contribution_root": row.contribution_root,
        },
    )


def plain_section_normalization_witness_root_for(
    *,
    rule_id: PlainSectionNormalizationRuleId,
    source_occurrence_id: str,
    revision_id: str,
    before_text: str,
    after_text: str,
    profile_id: str,
) -> str:
    return leaf_hash(
        "fi.enactment_genesis.plain_section.normalization_value",
        {
            "rule_id": str(rule_id),
            "source_occurrence_id": source_occurrence_id,
            "revision_id": revision_id,
            "before_text": before_text,
            "after_text": after_text,
            "profile_id": profile_id,
        },
    )


def plain_section_mapping_root_for(
    *,
    mapping_id: str,
    revision_id: str,
    source_occurrence_id: str,
    contribution_key: str | None,
    component_role: PlainSectionComponentRole,
    profile_id: str,
) -> str:
    return leaf_hash(
        "fi.enactment_genesis.plain_section.mapping_value",
        {
            "mapping_id": mapping_id,
            "revision_id": revision_id,
            "source_occurrence_id": source_occurrence_id,
            "contribution_key": contribution_key,
            "component_role": str(component_role),
            "profile_id": profile_id,
        },
    )


def plain_section_resolution_root_for(
    *,
    revision_id: str,
    occurrence_id: str,
    old_terminal: str,
    old_terminal_root: str,
    rule_id: str,
    new_disposition: PlainSectionContentDispositionKind,
    contribution_key: str | None,
    profile_id: str,
) -> str:
    return leaf_hash(
        "fi.enactment_genesis.plain_section.resolution_value",
        {
            "revision_id": revision_id,
            "occurrence_id": occurrence_id,
            "old_terminal": old_terminal,
            "old_terminal_root": old_terminal_root,
            "rule_id": rule_id,
            "new_disposition": str(new_disposition),
            "contribution_key": contribution_key,
            "profile_id": profile_id,
        },
    )


def plain_section_disposition_root_for(
    *,
    revision_id: str,
    occurrence_id: str,
    disposition_kind: PlainSectionContentDispositionKind,
    residual_rule_id: PlainSectionResidualRuleId | None,
    contribution_key: str | None,
    profile_id: str,
) -> str:
    return leaf_hash(
        "fi.enactment_genesis.plain_section.disposition_value",
        {
            "revision_id": revision_id,
            "occurrence_id": occurrence_id,
            "disposition_kind": str(disposition_kind),
            "residual_rule_id": (
                None if residual_rule_id is None else str(residual_rule_id)
            ),
            "contribution_key": contribution_key,
            "profile_id": profile_id,
        },
    )


def plain_section_contribution_root_for(
    *,
    contribution_key: str,
    profile_id: str,
    work_id: str,
    revision_id: str,
    source_section_eid: str,
    source_section_occurrence_id: str,
    content_value_root: str,
    support_root: str,
    evidence_root: str,
    unresolved_external_placement: bool,
    unresolved_temporal_applicability: bool,
) -> str:
    return leaf_hash(
        "fi.enactment_genesis.plain_section.contribution_value",
        {
            "contribution_key": contribution_key,
            "profile_id": profile_id,
            "work_id": work_id,
            "revision_id": revision_id,
            "source_section_eid": source_section_eid,
            "source_section_occurrence_id": source_section_occurrence_id,
            "content_value_root": content_value_root,
            "support_root": support_root,
            "evidence_root": evidence_root,
            "unresolved_external_placement": unresolved_external_placement,
            "unresolved_temporal_applicability": (
                unresolved_temporal_applicability
            ),
        },
    )


def plain_section_support_root_for(
    *,
    contribution_key: str,
    mapping_roots: tuple[str, ...],
    source_occurrence_leaves: tuple[str, ...],
    normalization_roots: tuple[str, ...],
) -> str:
    return leaf_hash(
        "fi.enactment_genesis.plain_section.support",
        {
            "contribution_key": contribution_key,
            "mapping_roots": list(mapping_roots),
            "source_occurrence_leaves": list(source_occurrence_leaves),
            "normalization_roots": list(normalization_roots),
        },
    )


def plain_section_evidence_root_for(
    *,
    contribution_key: str,
    source_section_eid: str,
    syntax_subtree_evidence_root: str,
    resolution_roots: tuple[str, ...],
) -> str:
    return leaf_hash(
        "fi.enactment_genesis.plain_section.evidence",
        {
            "contribution_key": contribution_key,
            "source_section_eid": source_section_eid,
            "syntax_subtree_evidence_root": syntax_subtree_evidence_root,
            "resolution_roots": list(resolution_roots),
        },
    )


def plain_section_content_account_root_for(
    *,
    profile_id: str,
    dispositions: tuple[PlainSectionContentDispositionRow, ...],
    contributions: tuple[PlainSectionContentContribution, ...],
    mappings: tuple[PlainSectionMappingRow, ...],
    normalizations: tuple[PlainSectionNormalizationWitness, ...],
    resolutions: tuple[PlainSectionResolutionWitness, ...],
    declared_disposition_count: int,
    contribution_count: int,
    unsupported_count: int,
) -> str:
    return leaf_hash(
        "fi.enactment_genesis.plain_section.content_account",
        {
            "profile_id": profile_id,
            "dispositions": [
                plain_section_disposition_row_leaf(row) for row in dispositions
            ],
            "contributions": [
                plain_section_contribution_leaf(row) for row in contributions
            ],
            "mappings": [plain_section_mapping_row_leaf(row) for row in mappings],
            "normalizations": [
                plain_section_normalization_witness_leaf(row)
                for row in normalizations
            ],
            "resolutions": [
                plain_section_resolution_witness_leaf(row) for row in resolutions
            ],
            "declared_disposition_count": declared_disposition_count,
            "contribution_count": contribution_count,
            "unsupported_count": unsupported_count,
            "default_profile": FI_PLAIN_DIRECT_SECTION_CONTENT_V1,
        },
    )


def bounded_plain_section_content_bank_root_for(
    *,
    profile_id: str,
    claim: BoundedContentBankClaim,
    contributions: tuple[PlainSectionContentContribution, ...],
    content_account_root: str,
) -> str:
    return leaf_hash(
        "fi.enactment_genesis.plain_section.bounded_bank",
        {
            "profile_id": profile_id,
            "claim": str(claim),
            "contributions": [
                plain_section_contribution_leaf(row) for row in contributions
            ],
            "content_account_root": content_account_root,
            "default_profile": FI_PLAIN_DIRECT_SECTION_CONTENT_V1,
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
    selected_use_root: str | None,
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
    interpretation_observation: InterpretationObservationFacet,
    plain_section_content: PlainSectionContentAccount,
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
            "interpretation_observation_root": (
                interpretation_observation.observation_root
            ),
            "plain_section_content_root": plain_section_content.account_root,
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
    interpretation_observation_root: str,
    bounded_content_bank_root: str,
    full_original_content_population_root: str | None,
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
            "interpretation_observation_root": interpretation_observation_root,
            "bounded_content_bank_root": bounded_content_bank_root,
            "full_original_content_population_root": (
                full_original_content_population_root
            ),
            "policy": FI_ENACTMENT_GENESIS_ORIGINAL_ENACTMENT_PROFILE_V0,
        },
    )


def genesis_claim_root_for(
    *,
    request_root: str,
    outcome: EnactmentGenesisOutcome,
    account_root: str,
    programme_root: str | None,
    interpretation_observation_root: str,
    bounded_content_bank_root: str,
    full_work_claim: EnactmentGenesisFullWorkClaim,
    full_original_content_population_root: str | None,
) -> str:
    """Outer genesis claim; always binds the returned observation result.

    Observation dependency revision ``observation_dependency_v0`` — binds every
    outcome (produced and non-produced). Does not discharge legal-programme
    value binding.
    """
    return leaf_hash(
        "fi.enactment_genesis.claim.observation_dependency_v0",
        {
            "request_root": request_root,
            "outcome": str(outcome),
            "account_root": account_root,
            "programme_root": programme_root,
            "interpretation_observation_root": interpretation_observation_root,
            "bounded_content_bank_root": bounded_content_bank_root,
            "full_work_claim": str(full_work_claim),
            "full_original_content_population_root": (
                full_original_content_population_root
            ),
            "policy": FI_ENACTMENT_GENESIS_ORIGINAL_ENACTMENT_PROFILE_V0,
        },
    )
