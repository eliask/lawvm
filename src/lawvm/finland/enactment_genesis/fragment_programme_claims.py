"""Fragment programme claim population (FPCP) — WITHHOLD-honest Phase-1.

Family ``fi_fragment_programme_claim_population_v1`` / profile
``fi_fragment_programme_claim_population_v1/first``.

Implements a typed producer + independent checker that admits fixed-date
commencement as inspectable evidence, retains act-level attachment and named
residuals, and WITHHOLDS account ``PRODUCED`` under first-profile honesty
constraints (expiry / territorial / grouping-of-commencement). Does **not**
flip cut-4 helpers, project owned non-``MISSING_SEMANTICS`` cut-4 kinds, mint,
or serve.

Commencement surface observation reuses
``johtolause.meta_parse.extract_meta_surface_clauses`` (and cue span only via
``recognize_commencement_cue``). This module is not a second commencement
parser and does not read metadata / VTS / process-temporal / temporal_lowering
as claim authority.
"""

from dataclasses import dataclass
from enum import StrEnum
import re

from lawvm.core.semantic_types import MetaClauseKind
from lawvm.finland.enactment_genesis.account import (
    FinlandEnactmentGenesisComputation,
)
from lawvm.finland.enactment_genesis.plain_section_content_syntax import (
    index_syntax_units,
)
from lawvm.finland.enactment_genesis.request import (
    FinlandEnactmentGenesisRequest,
)
from lawvm.finland.exact_source_topology.syntax import FinlandFrozenSyntaxUnit
from lawvm.finland.johtolause.meta_parse import (
    extract_meta_surface_clauses,
    recognize_commencement_cue,
)
from lawvm.finland.johtolause.surface_model import (
    MetaClauseScope,
    MetaClauseTemporalShape,
    SurfaceMetaClause,
)
from lawvm.substrate.roots import leaf_hash

# ---------------------------------------------------------------------------
# Profile / family / rule constants
# ---------------------------------------------------------------------------

FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1 = (
    "fi_fragment_programme_claim_population_v1"
)
FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST = (
    "fi_fragment_programme_claim_population_v1/first"
)
FI_FRAGMENT_COMMENCEMENT_SURFACE_OBSERVATION_V1 = (
    "fi_fragment_commencement_surface_observation_v1"
)
FPCP_IRREL_EMPTY_CHANNEL_V1 = "fpcp_irrel_empty_channel_v1"
FPCP_EMPTY_NA_EQUIVALENCE_V1 = "fpcp_empty_na_equivalence_v1"

TEMPORAL_APPLICABILITY_POPULATION = "temporal_applicability_population"
GENESIS_GROUPING_DEPENDENCY_POPULATION = (
    "genesis_grouping_dependency_population"
)

RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1 = (
    "expiry_strategy_plan_validity_sec_1"
)
RESIDUAL_UNRECOVERED_TERRITORIAL_APPLICABILITY_SEC_5 = (
    "unrecovered_territorial_applicability_sec_5"
)

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s*(?=[A-ZÄÖÅ])")
_EID_ATTR_SUFFIX = "eId"


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------


class FragmentProgrammeClaimOutcome(StrEnum):
    PRODUCED = "produced"
    WITHHELD = "withheld"
    CONTRADICTED = "contradicted"


class OccurrenceDisposition(StrEnum):
    ADMITTED_FIXED_DATE = "admitted_fixed_date"
    RESIDUAL_BLOCKS_CLOSURE = "residual_blocks_closure"


class TemporalExpressionKind(StrEnum):
    ACT_LEVEL_FIXED_DATE_COMMENCEMENT = "act_level_fixed_date_commencement"
    MEMBER_LOCAL_FIXED_DATE_COMMENCEMENT = (
        "member_local_fixed_date_commencement"
    )


class BindingKind(StrEnum):
    ACT_WIDE = "act_wide"
    NAMED_PROVISION = "named_provision"


class MemberCompositionResult(StrEnum):
    SINGLE_ADMITTED_APPLICABLE = "single_admitted_applicable"
    WITHHELD_UNRESOLVED_COMPOSITION = "withheld_unresolved_composition"


class SummaryClaimKind(StrEnum):
    SOURCE_CLAIM_RETAINED = "source_claim_retained"
    EVIDENCED_EMPTY_NA = "evidenced_empty_na"


class CoverageChannel(StrEnum):
    ELEMENT_TEXT = "element_text"
    ELEMENT_TAIL = "element_tail"
    CONCATENATED_PROSE_UNIT = "concatenated_prose_unit"


class AtomDispositionKind(StrEnum):
    COMPLETELY_CONSUMED_BY_ADMITTED_PRODUCTIONS = (
        "completely_consumed_by_admitted_productions"
    )
    PROVED_IRRELEVANT_WHOLE_ATOM = "proved_irrelevant_whole_atom"
    RESIDUAL_UNCONSUMED = "residual_unconsumed"
    RESIDUAL_OUTSIDE_PROFILE = "residual_outside_profile"
    RESIDUAL_UNKNOWN_RELEVANCE = "residual_unknown_relevance"


class GroupingArmDisposition(StrEnum):
    EVIDENCED_EMPTY_NA = "evidenced_empty_na"
    WITHHELD_RESIDUAL = "withheld_residual"


class FpcpCheckViolation(StrEnum):
    PROFILE_MISMATCH = "fpcp_profile_mismatch"
    SUBJECT_MISMATCH = "fpcp_subject_mismatch"
    HORIZON_MISMATCH = "fpcp_horizon_mismatch"
    ATOM_TOTALITY = "fpcp_atom_totality"
    OCCURRENCE_PAYLOAD = "fpcp_occurrence_payload"
    OCCURRENCE_BINDING = "fpcp_occurrence_binding"
    OCCURRENCE_ROOT = "fpcp_occurrence_root"
    MEMBER_CARDINALITY = "fpcp_member_cardinality"
    MEMBER_COMPOSITION = "fpcp_member_composition"
    MEMBER_SUMMARY_ROOT = "fpcp_member_summary_root"
    ATTACHMENT_MISMATCH = "fpcp_attachment_mismatch"
    ATTACHMENT_ERASURE = "fpcp_attachment_erasure"
    GROUPING_DISPOSITION = "fpcp_grouping_disposition"
    EMPTY_COVERAGE_FORGED = "fpcp_empty_coverage_forged"
    RESIDUAL_DROPPED = "fpcp_residual_dropped"
    ACCOUNT_ROOT = "fpcp_account_root"
    OUTCOME_INCONSISTENT = "fpcp_outcome_inconsistent"
    FORGED_DATE = "fpcp_forged_date"
    PLANE_CROSSING = "fpcp_plane_crossing"
    IRRELEVANCE_LEMMA = "fpcp_irrelevance_lemma"


# ---------------------------------------------------------------------------
# Carriers
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class FixedDateCommencementPayload:
    calendar_date: str
    temporal_qualifier: str  # "" | "jo"


@dataclass(frozen=True, slots=True)
class ExactScopeBinding:
    kind: BindingKind
    provision_ref: str | None


@dataclass(frozen=True, slots=True)
class CommencementSyntaxWitness:
    revision_id: str
    coverage_atom_id: str
    char_span_start: int
    char_span_end: int
    surface_text_digest: str
    cue_rule_id: str
    observation_seam_id: str


@dataclass(frozen=True, slots=True)
class TemporalApplicabilityClaimOccurrence:
    occurrence_id: str
    construction_family_id: str
    expression_kind: TemporalExpressionKind
    payload: FixedDateCommencementPayload
    target_binding: ExactScopeBinding
    syntax_witness: CommencementSyntaxWitness
    disposition: OccurrenceDisposition
    occurrence_evidence_root: str


@dataclass(frozen=True, slots=True)
class MemberTemporalClaimBundle:
    member_id: str
    contribution_key: str
    source_section_occurrence_id: str
    bound_occurrence_ids: tuple[str, ...]
    bound_occurrence_evidence_roots: tuple[str, ...]
    composition_result: MemberCompositionResult
    summary_claim_kind: SummaryClaimKind | None
    summary_evidence_root: str | None


@dataclass(frozen=True, slots=True)
class ActLevelAttachment:
    attached_occurrence_ids: tuple[str, ...]
    attached_occurrence_evidence_roots: tuple[str, ...]
    attachment_evidence_root: str


@dataclass(frozen=True, slots=True)
class CoverageAtom:
    atom_id: str
    revision_id: str
    unit_id: str
    channel: CoverageChannel
    section_eid: str | None
    text_digest: str
    text_length: int
    atom_root: str


@dataclass(frozen=True, slots=True)
class AtomDispositionRow:
    atom_id: str
    relation_id: str
    disposition: AtomDispositionKind
    irrelevance_rule_id: str | None
    residual_id: str | None
    consumed_span_start: int | None
    consumed_span_end: int | None
    witness_root: str


@dataclass(frozen=True, slots=True)
class NamedResidualRow:
    residual_id: str
    relation_id: str
    locus_section_eid: str | None
    atom_id: str | None
    disposition_class: AtomDispositionKind
    residual_root: str


@dataclass(frozen=True, slots=True)
class EmptyClaimEvidenceCoverage:
    relation_id: str
    empty_na_proposition_id: str
    coverage_account_root: str
    relevant_claim_count: int
    blocking_unknown_count: int
    coverage_root: str


@dataclass(frozen=True, slots=True)
class GroupingArm:
    disposition: GroupingArmDisposition
    edges: tuple[()]
    atomic_groups: tuple[()]
    empty_coverage: EmptyClaimEvidenceCoverage | None
    grouping_evidence_root: str | None


@dataclass(frozen=True, slots=True)
class FragmentProgrammeClaimAccount:
    profile_id: str
    work_id: str
    bound_bss_claim_root: str
    bound_bss_source_set_root: str | None
    int_p_bank_root: str
    cut2_account_root: str
    ordered_contribution_keys: tuple[str, ...]
    coverage_atoms: tuple[CoverageAtom, ...]
    atom_dispositions: tuple[AtomDispositionRow, ...]
    temporal_occurrences: tuple[TemporalApplicabilityClaimOccurrence, ...]
    member_bundles: tuple[MemberTemporalClaimBundle, ...]
    act_level_attachment: ActLevelAttachment | None
    grouping: GroupingArm
    named_residuals: tuple[NamedResidualRow, ...]
    empty_coverages: tuple[EmptyClaimEvidenceCoverage, ...]
    coverage_account_root: str
    account_root: str
    outcome: FragmentProgrammeClaimOutcome


@dataclass(frozen=True, slots=True)
class FragmentProgrammeClaimComputation:
    profile_id: str
    account: FragmentProgrammeClaimAccount
    checker_subject_root: str
    check_result_root: str
    check_violations: tuple[FpcpCheckViolation, ...]


# ---------------------------------------------------------------------------
# Root constructors (shared by producer + independent checker)
# ---------------------------------------------------------------------------


def coverage_atom_root_for(
    *,
    atom_id: str,
    revision_id: str,
    unit_id: str,
    channel: CoverageChannel,
    section_eid: str | None,
    text_digest: str,
    text_length: int,
) -> str:
    return leaf_hash(
        "fi.fpcp.coverage_atom",
        {
            "atom_id": atom_id,
            "revision_id": revision_id,
            "unit_id": unit_id,
            "channel": str(channel),
            "section_eid": section_eid,
            "text_digest": text_digest,
            "text_length": text_length,
        },
    )


def atom_disposition_witness_root_for(
    *,
    atom_id: str,
    relation_id: str,
    disposition: AtomDispositionKind,
    irrelevance_rule_id: str | None,
    residual_id: str | None,
    consumed_span_start: int | None,
    consumed_span_end: int | None,
) -> str:
    return leaf_hash(
        "fi.fpcp.atom_disposition",
        {
            "atom_id": atom_id,
            "relation_id": relation_id,
            "disposition": str(disposition),
            "irrelevance_rule_id": irrelevance_rule_id,
            "residual_id": residual_id,
            "consumed_span_start": consumed_span_start,
            "consumed_span_end": consumed_span_end,
        },
    )


def occurrence_evidence_root_for(
    *,
    construction_family_id: str,
    expression_kind: TemporalExpressionKind,
    calendar_date: str,
    temporal_qualifier: str,
    binding_kind: BindingKind,
    provision_ref: str | None,
    syntax_witness: CommencementSyntaxWitness,
    disposition: OccurrenceDisposition,
) -> str:
    return leaf_hash(
        "fi.fpcp.occurrence_evidence",
        {
            "construction_family_id": construction_family_id,
            "expression_kind": str(expression_kind),
            "calendar_date": calendar_date,
            "temporal_qualifier": temporal_qualifier,
            "binding_kind": str(binding_kind),
            "provision_ref": provision_ref,
            "revision_id": syntax_witness.revision_id,
            "coverage_atom_id": syntax_witness.coverage_atom_id,
            "char_span_start": syntax_witness.char_span_start,
            "char_span_end": syntax_witness.char_span_end,
            "surface_text_digest": syntax_witness.surface_text_digest,
            "cue_rule_id": syntax_witness.cue_rule_id,
            "observation_seam_id": syntax_witness.observation_seam_id,
            "disposition": str(disposition),
        },
    )


def member_summary_evidence_root_for(
    *,
    member_id: str,
    bound_occurrence_evidence_roots: tuple[str, ...],
    composition_result: MemberCompositionResult,
    summary_claim_kind: SummaryClaimKind | None,
) -> str:
    return leaf_hash(
        "fi.fpcp.member_summary_evidence",
        {
            "member_id": member_id,
            "bound_occurrence_evidence_roots": list(
                bound_occurrence_evidence_roots
            ),
            "composition_result": str(composition_result),
            "summary_claim_kind": (
                None if summary_claim_kind is None else str(summary_claim_kind)
            ),
        },
    )


def attachment_evidence_root_for(
    *,
    attached_occurrence_evidence_roots: tuple[str, ...],
) -> str:
    return leaf_hash(
        "fi.fpcp.attachment_evidence",
        {
            "attached_occurrence_evidence_roots": list(
                attached_occurrence_evidence_roots
            ),
        },
    )


def named_residual_root_for(
    *,
    residual_id: str,
    relation_id: str,
    locus_section_eid: str | None,
    atom_id: str | None,
    disposition_class: AtomDispositionKind,
) -> str:
    return leaf_hash(
        "fi.fpcp.named_residual",
        {
            "residual_id": residual_id,
            "relation_id": relation_id,
            "locus_section_eid": locus_section_eid,
            "atom_id": atom_id,
            "disposition_class": str(disposition_class),
        },
    )


def empty_claim_coverage_root_for(
    *,
    relation_id: str,
    empty_na_proposition_id: str,
    coverage_account_root: str,
    relevant_claim_count: int,
    blocking_unknown_count: int,
) -> str:
    return leaf_hash(
        "fi.fpcp.empty_claim_coverage",
        {
            "relation_id": relation_id,
            "empty_na_proposition_id": empty_na_proposition_id,
            "coverage_account_root": coverage_account_root,
            "relevant_claim_count": relevant_claim_count,
            "blocking_unknown_count": blocking_unknown_count,
        },
    )


def coverage_account_root_for(
    *,
    atom_roots: tuple[str, ...],
    disposition_witness_roots: tuple[str, ...],
) -> str:
    return leaf_hash(
        "fi.fpcp.coverage_account",
        {
            "atom_roots": list(atom_roots),
            "disposition_witness_roots": list(disposition_witness_roots),
        },
    )


def fragment_programme_claim_account_root_for(
    *,
    profile_id: str,
    work_id: str,
    bound_bss_claim_root: str,
    bound_bss_source_set_root: str | None,
    int_p_bank_root: str,
    cut2_account_root: str,
    ordered_contribution_keys: tuple[str, ...],
    occurrence_evidence_roots: tuple[str, ...],
    member_summary_roots: tuple[str | None, ...],
    attachment_evidence_root: str | None,
    grouping_disposition: GroupingArmDisposition,
    grouping_evidence_root: str | None,
    residual_roots: tuple[str, ...],
    coverage_account_root: str,
    empty_coverage_roots: tuple[str, ...],
    outcome: FragmentProgrammeClaimOutcome,
) -> str:
    return leaf_hash(
        "fi.fpcp.account",
        {
            "profile_id": profile_id,
            "work_id": work_id,
            "bound_bss_claim_root": bound_bss_claim_root,
            "bound_bss_source_set_root": bound_bss_source_set_root,
            "int_p_bank_root": int_p_bank_root,
            "cut2_account_root": cut2_account_root,
            "ordered_contribution_keys": list(ordered_contribution_keys),
            "occurrence_evidence_roots": list(occurrence_evidence_roots),
            "member_summary_roots": list(member_summary_roots),
            "attachment_evidence_root": attachment_evidence_root,
            "grouping_disposition": str(grouping_disposition),
            "grouping_evidence_root": grouping_evidence_root,
            "residual_roots": list(residual_roots),
            "coverage_account_root": coverage_account_root,
            "empty_coverage_roots": list(empty_coverage_roots),
            "outcome": str(outcome),
        },
    )


def fpcp_checker_subject_root_for(
    *,
    account_root: str,
    request_root: str,
    int_p_bank_root: str,
    cut2_account_root: str,
) -> str:
    return leaf_hash(
        "fi.fpcp.checker_subject",
        {
            "account_root": account_root,
            "request_root": request_root,
            "int_p_bank_root": int_p_bank_root,
            "cut2_account_root": cut2_account_root,
        },
    )


def fpcp_check_result_root_for(
    *,
    subject_root: str,
    verdict: str,
    violations: tuple[FpcpCheckViolation, ...],
) -> str:
    return leaf_hash(
        "fi.fpcp.check_result",
        {
            "subject_root": subject_root,
            "verdict": verdict,
            "violations": [str(v) for v in violations],
        },
    )


def _text_digest(text: str) -> str:
    return leaf_hash("fi.fpcp.surface_text", {"text": text})


# ---------------------------------------------------------------------------
# Horizon reconstruction + commencement observation seam
# ---------------------------------------------------------------------------


def _unit_eid(unit: FinlandFrozenSyntaxUnit) -> str | None:
    for key, value in unit.attributes:
        if key == _EID_ATTR_SUFFIX or key.endswith(_EID_ATTR_SUFFIX):
            if value:
                return value
    return None


def _section_eid_from_unit_eid(eid: str | None) -> str | None:
    if eid is None:
        return None
    head = eid.split("__", 1)[0]
    if head.startswith("sec_"):
        return head
    return None


def _dfs_units(
    unit: FinlandFrozenSyntaxUnit,
    *,
    section_eid: str | None,
) -> list[tuple[FinlandFrozenSyntaxUnit, str | None]]:
    own = _section_eid_from_unit_eid(_unit_eid(unit)) or section_eid
    rows: list[tuple[FinlandFrozenSyntaxUnit, str | None]] = [(unit, own)]
    for child in unit.children:
        rows.extend(_dfs_units(child, section_eid=own))
    return rows


def reconstruct_coverage_atoms(
    request: FinlandEnactmentGenesisRequest,
) -> tuple[CoverageAtom, ...]:
    """Full DFS text+tail horizon independently of recognition hits."""
    atoms: list[CoverageAtom] = []
    for binding in request.revision_syntax_bindings:
        if binding.syntax is None or binding.syntax.document_element is None:
            continue
        units = _dfs_units(binding.syntax.document_element, section_eid=None)
        for unit, section_eid in units:
            for channel, raw in (
                (CoverageChannel.ELEMENT_TEXT, unit.text),
                (CoverageChannel.ELEMENT_TAIL, unit.tail),
            ):
                text = "" if raw is None else raw
                atom_id = f"{binding.revision_id}|{unit.unit_id}|{channel}"
                digest = _text_digest(text)
                atom = CoverageAtom(
                    atom_id=atom_id,
                    revision_id=binding.revision_id,
                    unit_id=unit.unit_id,
                    channel=channel,
                    section_eid=section_eid,
                    text_digest=digest,
                    text_length=len(text),
                    atom_root=coverage_atom_root_for(
                        atom_id=atom_id,
                        revision_id=binding.revision_id,
                        unit_id=unit.unit_id,
                        channel=channel,
                        section_eid=section_eid,
                        text_digest=digest,
                        text_length=len(text),
                    ),
                )
                atoms.append(atom)
    return tuple(atoms)


def _atom_text(
    request: FinlandEnactmentGenesisRequest,
    atom: CoverageAtom,
) -> str:
    for binding in request.revision_syntax_bindings:
        if binding.revision_id != atom.revision_id or binding.syntax is None:
            continue
        units = index_syntax_units(binding.syntax)
        unit = units.get(atom.unit_id)
        if unit is None:
            continue
        raw = (
            unit.text
            if atom.channel is CoverageChannel.ELEMENT_TEXT
            else unit.tail
        )
        return "" if raw is None else raw
    return ""


def _observe_meta_clauses(text: str) -> tuple[SurfaceMetaClause, ...]:
    """Observation seam — meta_parse only; cue is never sole admission."""
    if not text or not text.strip():
        return ()
    return tuple(extract_meta_surface_clauses(text))


def _admit_fixed_date_commencement(
    clause: SurfaceMetaClause,
    *,
    atom: CoverageAtom,
    text: str,
) -> TemporalApplicabilityClaimOccurrence | None:
    if clause.kind is not MetaClauseKind.COMMENCEMENT:
        return None
    if clause.temporal_shape is not MetaClauseTemporalShape.SIMPLE_FIXED_DATE:
        return None
    if not clause.effective_date:
        return None
    rule_id = "" if clause.witness is None else clause.witness.rule_id
    # Cue span observation only (not admission authority).
    _ = recognize_commencement_cue(clause.text or text)

    if clause.scope is MetaClauseScope.LAW_WIDE:
        expression = TemporalExpressionKind.ACT_LEVEL_FIXED_DATE_COMMENCEMENT
        binding = ExactScopeBinding(kind=BindingKind.ACT_WIDE, provision_ref=None)
        if rule_id not in ("", "meta_parse:commencement"):
            # Still admit when LAW_WIDE + fixed date; record observed rule.
            pass
    elif clause.scope is MetaClauseScope.TARGET_PROVISION:
        if clause.provision is None:
            return None
        if rule_id != "meta_parse:commencement_target_provision":
            return None
        expression = TemporalExpressionKind.MEMBER_LOCAL_FIXED_DATE_COMMENCEMENT
        provision_ref = str(clause.provision)
        binding = ExactScopeBinding(
            kind=BindingKind.NAMED_PROVISION,
            provision_ref=provision_ref,
        )
    else:
        return None

    surface = clause.text or text
    start = text.find(surface)
    if start < 0:
        start = 0
        end = len(text)
    else:
        end = start + len(surface)
    witness = CommencementSyntaxWitness(
        revision_id=atom.revision_id,
        coverage_atom_id=atom.atom_id,
        char_span_start=start,
        char_span_end=end,
        surface_text_digest=_text_digest(surface),
        cue_rule_id=rule_id or "meta_parse:commencement",
        observation_seam_id=FI_FRAGMENT_COMMENCEMENT_SURFACE_OBSERVATION_V1,
    )
    disposition = OccurrenceDisposition.ADMITTED_FIXED_DATE
    payload = FixedDateCommencementPayload(
        calendar_date=clause.effective_date,
        temporal_qualifier=clause.temporal_qualifier or "",
    )
    occurrence_id = (
        f"fpcp_occ:{atom.atom_id}:{payload.calendar_date}:{expression}"
    )
    root = occurrence_evidence_root_for(
        construction_family_id=FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1,
        expression_kind=expression,
        calendar_date=payload.calendar_date,
        temporal_qualifier=payload.temporal_qualifier,
        binding_kind=binding.kind,
        provision_ref=binding.provision_ref,
        syntax_witness=witness,
        disposition=disposition,
    )
    return TemporalApplicabilityClaimOccurrence(
        occurrence_id=occurrence_id,
        construction_family_id=FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1,
        expression_kind=expression,
        payload=payload,
        target_binding=binding,
        syntax_witness=witness,
        disposition=disposition,
        occurrence_evidence_root=root,
    )


def _named_residual_for_atom(
    *,
    atom: CoverageAtom,
    text: str,
    clauses: tuple[SurfaceMetaClause, ...],
) -> NamedResidualRow | None:
    eid = atom.section_eid
    for clause in clauses:
        if clause.kind is MetaClauseKind.EXPIRY and eid == "sec_1":
            return NamedResidualRow(
                residual_id=RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1,
                relation_id=TEMPORAL_APPLICABILITY_POPULATION,
                locus_section_eid=eid,
                atom_id=atom.atom_id,
                disposition_class=AtomDispositionKind.RESIDUAL_OUTSIDE_PROFILE,
                residual_root=named_residual_root_for(
                    residual_id=RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1,
                    relation_id=TEMPORAL_APPLICABILITY_POPULATION,
                    locus_section_eid=eid,
                    atom_id=atom.atom_id,
                    disposition_class=(
                        AtomDispositionKind.RESIDUAL_OUTSIDE_PROFILE
                    ),
                ),
            )
    # Territorial applicability: meta_parse yields 0 hits on asetus-form
    # sovelletaan; residual remains unknown-relevance (do not invent empty).
    lowered = text.casefold()
    if (
        eid == "sec_5"
        and "sovelletaan" in lowered
        and not clauses
        and text.strip()
    ):
        return NamedResidualRow(
            residual_id=RESIDUAL_UNRECOVERED_TERRITORIAL_APPLICABILITY_SEC_5,
            relation_id=TEMPORAL_APPLICABILITY_POPULATION,
            locus_section_eid=eid,
            atom_id=atom.atom_id,
            disposition_class=AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE,
            residual_root=named_residual_root_for(
                residual_id=(
                    RESIDUAL_UNRECOVERED_TERRITORIAL_APPLICABILITY_SEC_5
                ),
                relation_id=TEMPORAL_APPLICABILITY_POPULATION,
                locus_section_eid=eid,
                atom_id=atom.atom_id,
                disposition_class=(
                    AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE
                ),
            ),
        )
    return None


def _dispose_atom_relations(
    *,
    atom: CoverageAtom,
    text: str,
    admitted_for_atom: tuple[TemporalApplicabilityClaimOccurrence, ...],
) -> tuple[tuple[AtomDispositionRow, ...], tuple[NamedResidualRow, ...]]:
    clauses = _observe_meta_clauses(text)
    residuals: list[NamedResidualRow] = []
    named = _named_residual_for_atom(atom=atom, text=text, clauses=clauses)
    if named is not None:
        residuals.append(named)

    rows: list[AtomDispositionRow] = []
    stripped = text.strip()
    if not stripped:
        for relation in (
            TEMPORAL_APPLICABILITY_POPULATION,
            GENESIS_GROUPING_DEPENDENCY_POPULATION,
        ):
            witness = atom_disposition_witness_root_for(
                atom_id=atom.atom_id,
                relation_id=relation,
                disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
                irrelevance_rule_id=FPCP_IRREL_EMPTY_CHANNEL_V1,
                residual_id=None,
                consumed_span_start=None,
                consumed_span_end=None,
            )
            rows.append(
                AtomDispositionRow(
                    atom_id=atom.atom_id,
                    relation_id=relation,
                    disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
                    irrelevance_rule_id=FPCP_IRREL_EMPTY_CHANNEL_V1,
                    residual_id=None,
                    consumed_span_start=None,
                    consumed_span_end=None,
                    witness_root=witness,
                )
            )
        return tuple(rows), tuple(residuals)

    # Temporal disposition.
    if admitted_for_atom:
        # Full-atom consumption only when a single admitted clause covers the
        # sole sentence; otherwise residual unconsumed remainder.
        sentences = [s for s in _SENTENCE_SPLIT.split(text) if s.strip()]
        if len(sentences) <= 1 and len(admitted_for_atom) == 1:
            occ = admitted_for_atom[0]
            temporal_disposition = (
                AtomDispositionKind.COMPLETELY_CONSUMED_BY_ADMITTED_PRODUCTIONS
            )
            span_start = occ.syntax_witness.char_span_start
            span_end = occ.syntax_witness.char_span_end
            residual_id = None
        else:
            temporal_disposition = AtomDispositionKind.RESIDUAL_UNCONSUMED
            span_start = None
            span_end = None
            residual_id = None
    elif named is not None:
        temporal_disposition = named.disposition_class
        span_start = None
        span_end = None
        residual_id = named.residual_id
    elif any(c.kind is MetaClauseKind.EXPIRY for c in clauses):
        temporal_disposition = AtomDispositionKind.RESIDUAL_OUTSIDE_PROFILE
        span_start = None
        span_end = None
        residual_id = None
    else:
        temporal_disposition = AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE
        span_start = None
        span_end = None
        residual_id = None

    temporal_witness = atom_disposition_witness_root_for(
        atom_id=atom.atom_id,
        relation_id=TEMPORAL_APPLICABILITY_POPULATION,
        disposition=temporal_disposition,
        irrelevance_rule_id=None,
        residual_id=residual_id,
        consumed_span_start=span_start,
        consumed_span_end=span_end,
    )
    rows.append(
        AtomDispositionRow(
            atom_id=atom.atom_id,
            relation_id=TEMPORAL_APPLICABILITY_POPULATION,
            disposition=temporal_disposition,
            irrelevance_rule_id=None,
            residual_id=residual_id,
            consumed_span_start=span_start,
            consumed_span_end=span_end,
            witness_root=temporal_witness,
        )
    )

    # Grouping: first profile has no commencement-irrelevance lemma.
    # Nonempty atoms remain unknown/residual for grouping → blocks empty-cert.
    grouping_disposition = AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE
    grouping_witness = atom_disposition_witness_root_for(
        atom_id=atom.atom_id,
        relation_id=GENESIS_GROUPING_DEPENDENCY_POPULATION,
        disposition=grouping_disposition,
        irrelevance_rule_id=None,
        residual_id=None,
        consumed_span_start=None,
        consumed_span_end=None,
    )
    rows.append(
        AtomDispositionRow(
            atom_id=atom.atom_id,
            relation_id=GENESIS_GROUPING_DEPENDENCY_POPULATION,
            disposition=grouping_disposition,
            irrelevance_rule_id=None,
            residual_id=None,
            consumed_span_start=None,
            consumed_span_end=None,
            witness_root=grouping_witness,
        )
    )
    return tuple(rows), tuple(residuals)


# ---------------------------------------------------------------------------
# Producer
# ---------------------------------------------------------------------------


def produce_fragment_programme_claims(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    *,
    cut2_account_root: str,
    ordered_contribution_keys: tuple[str, ...],
) -> FragmentProgrammeClaimAccount:
    """Build a WITHHOLD-honest FPCP account for the exact composition subject."""
    atoms = reconstruct_coverage_atoms(request)
    occurrences: list[TemporalApplicabilityClaimOccurrence] = []
    dispositions: list[AtomDispositionRow] = []
    residuals: list[NamedResidualRow] = []

    for atom in atoms:
        text = _atom_text(request, atom)
        clauses = _observe_meta_clauses(text)
        admitted: list[TemporalApplicabilityClaimOccurrence] = []
        for clause in clauses:
            occ = _admit_fixed_date_commencement(
                clause, atom=atom, text=text
            )
            if occ is not None:
                admitted.append(occ)
                occurrences.append(occ)
        rows, named = _dispose_atom_relations(
            atom=atom,
            text=text,
            admitted_for_atom=tuple(admitted),
        )
        dispositions.extend(rows)
        residuals.extend(named)

    # Deduplicate named residuals by id (stable first-seen order).
    residual_by_id: dict[str, NamedResidualRow] = {}
    for row in residuals:
        residual_by_id.setdefault(row.residual_id, row)
    named_residuals = tuple(residual_by_id.values())

    act_wide = tuple(
        occ
        for occ in occurrences
        if occ.target_binding.kind is BindingKind.ACT_WIDE
        and occ.disposition is OccurrenceDisposition.ADMITTED_FIXED_DATE
    )
    attachment: ActLevelAttachment | None = None
    if act_wide:
        roots = tuple(occ.occurrence_evidence_root for occ in act_wide)
        attachment = ActLevelAttachment(
            attached_occurrence_ids=tuple(occ.occurrence_id for occ in act_wide),
            attached_occurrence_evidence_roots=roots,
            attachment_evidence_root=attachment_evidence_root_for(
                attached_occurrence_evidence_roots=roots
            ),
        )

    contrib_by_key = {
        row.contribution_key: row
        for row in genesis.bounded_plain_section_content_bank.contributions
    }
    bundles: list[MemberTemporalClaimBundle] = []
    for key in ordered_contribution_keys:
        contrib = contrib_by_key[key]
        member_id = f"fragment_member:{key}"
        # Act-wide commencement binds every fragment member (M2).
        bound = list(act_wide)
        # Member-local admissions targeting this contribution (if any).
        for occ in occurrences:
            if (
                occ.target_binding.kind is BindingKind.NAMED_PROVISION
                and occ not in bound
            ):
                # First profile: retain for inspection; composition still
                # requires exact provision match — leave unbound unless the
                # contribution key embeds the provision ref.
                if (
                    occ.target_binding.provision_ref
                    and occ.target_binding.provision_ref in key
                ):
                    bound.append(occ)
        blocking = any(
            occ.disposition is OccurrenceDisposition.RESIDUAL_BLOCKS_CLOSURE
            for occ in bound
        )
        admitted_count = sum(
            1
            for occ in bound
            if occ.disposition is OccurrenceDisposition.ADMITTED_FIXED_DATE
        )
        if blocking or admitted_count != 1:
            composition = MemberCompositionResult.WITHHELD_UNRESOLVED_COMPOSITION
            summary_kind: SummaryClaimKind | None = None
        else:
            composition = MemberCompositionResult.SINGLE_ADMITTED_APPLICABLE
            summary_kind = SummaryClaimKind.SOURCE_CLAIM_RETAINED
        bound_ids = tuple(occ.occurrence_id for occ in bound)
        bound_roots = tuple(occ.occurrence_evidence_root for occ in bound)
        summary_root = (
            None
            if summary_kind is None
            else member_summary_evidence_root_for(
                member_id=member_id,
                bound_occurrence_evidence_roots=bound_roots,
                composition_result=composition,
                summary_claim_kind=summary_kind,
            )
        )
        bundles.append(
            MemberTemporalClaimBundle(
                member_id=member_id,
                contribution_key=key,
                source_section_occurrence_id=contrib.source_section_occurrence_id,
                bound_occurrence_ids=bound_ids,
                bound_occurrence_evidence_roots=bound_roots,
                composition_result=composition,
                summary_claim_kind=summary_kind,
                summary_evidence_root=summary_root,
            )
        )

    coverage_root = coverage_account_root_for(
        atom_roots=tuple(a.atom_root for a in atoms),
        disposition_witness_roots=tuple(d.witness_root for d in dispositions),
    )

    def _blocking_unknown_count(relation_id: str) -> int:
        return sum(
            1
            for row in dispositions
            if row.relation_id == relation_id
            and row.disposition
            in {
                AtomDispositionKind.RESIDUAL_UNCONSUMED,
                AtomDispositionKind.RESIDUAL_OUTSIDE_PROFILE,
                AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE,
            }
        )

    def _relevant_claim_count(relation_id: str) -> int:
        if relation_id == TEMPORAL_APPLICABILITY_POPULATION:
            return len(occurrences)
        return 0

    empty_covs: list[EmptyClaimEvidenceCoverage] = []
    for relation in (
        TEMPORAL_APPLICABILITY_POPULATION,
        GENESIS_GROUPING_DEPENDENCY_POPULATION,
    ):
        relevant = _relevant_claim_count(relation)
        blocking = _blocking_unknown_count(relation)
        if relevant == 0 and blocking == 0:
            cert = EmptyClaimEvidenceCoverage(
                relation_id=relation,
                empty_na_proposition_id=FPCP_EMPTY_NA_EQUIVALENCE_V1,
                coverage_account_root=coverage_root,
                relevant_claim_count=0,
                blocking_unknown_count=0,
                coverage_root=empty_claim_coverage_root_for(
                    relation_id=relation,
                    empty_na_proposition_id=FPCP_EMPTY_NA_EQUIVALENCE_V1,
                    coverage_account_root=coverage_root,
                    relevant_claim_count=0,
                    blocking_unknown_count=0,
                ),
            )
            empty_covs.append(cert)

    grouping_cov = next(
        (
            c
            for c in empty_covs
            if c.relation_id == GENESIS_GROUPING_DEPENDENCY_POPULATION
        ),
        None,
    )
    if grouping_cov is not None:
        grouping = GroupingArm(
            disposition=GroupingArmDisposition.EVIDENCED_EMPTY_NA,
            edges=(),
            atomic_groups=(),
            empty_coverage=grouping_cov,
            grouping_evidence_root=grouping_cov.coverage_root,
        )
    else:
        grouping = GroupingArm(
            disposition=GroupingArmDisposition.WITHHELD_RESIDUAL,
            edges=(),
            atomic_groups=(),
            empty_coverage=None,
            grouping_evidence_root=None,
        )

    # First-profile PRODUCED is unreachable when grouping of a commencement
    # atom lacks an irrelevance lemma, or any named residual remains (§7.4).
    temporal_complete = (
        bool(act_wide)
        and all(
            b.composition_result
            is MemberCompositionResult.SINGLE_ADMITTED_APPLICABLE
            for b in bundles
        )
        and _blocking_unknown_count(TEMPORAL_APPLICABILITY_POPULATION) == 0
        and not named_residuals
    )
    grouping_complete = (
        grouping.disposition is GroupingArmDisposition.EVIDENCED_EMPTY_NA
        and grouping.empty_coverage is not None
    )
    if temporal_complete and grouping_complete and bundles:
        outcome = FragmentProgrammeClaimOutcome.PRODUCED
    else:
        outcome = FragmentProgrammeClaimOutcome.WITHHELD

    account_root = fragment_programme_claim_account_root_for(
        profile_id=FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST,
        work_id=request.work_id,
        bound_bss_claim_root=request.bound_bss_claim_root,
        bound_bss_source_set_root=request.bound_bss_source_set_root,
        int_p_bank_root=genesis.bounded_plain_section_content_bank.bank_root,
        cut2_account_root=cut2_account_root,
        ordered_contribution_keys=ordered_contribution_keys,
        occurrence_evidence_roots=tuple(
            occ.occurrence_evidence_root for occ in occurrences
        ),
        member_summary_roots=tuple(b.summary_evidence_root for b in bundles),
        attachment_evidence_root=(
            None if attachment is None else attachment.attachment_evidence_root
        ),
        grouping_disposition=grouping.disposition,
        grouping_evidence_root=grouping.grouping_evidence_root,
        residual_roots=tuple(r.residual_root for r in named_residuals),
        coverage_account_root=coverage_root,
        empty_coverage_roots=tuple(c.coverage_root for c in empty_covs),
        outcome=outcome,
    )
    return FragmentProgrammeClaimAccount(
        profile_id=FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST,
        work_id=request.work_id,
        bound_bss_claim_root=request.bound_bss_claim_root,
        bound_bss_source_set_root=request.bound_bss_source_set_root,
        int_p_bank_root=genesis.bounded_plain_section_content_bank.bank_root,
        cut2_account_root=cut2_account_root,
        ordered_contribution_keys=ordered_contribution_keys,
        coverage_atoms=atoms,
        atom_dispositions=tuple(dispositions),
        temporal_occurrences=tuple(occurrences),
        member_bundles=tuple(bundles),
        act_level_attachment=attachment,
        grouping=grouping,
        named_residuals=named_residuals,
        empty_coverages=tuple(empty_covs),
        coverage_account_root=coverage_root,
        account_root=account_root,
        outcome=outcome,
    )


# ---------------------------------------------------------------------------
# Independent checker (no producer re-entry)
# ---------------------------------------------------------------------------


def check_fragment_programme_claims(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    account: FragmentProgrammeClaimAccount,
    *,
    cut2_account_root: str,
    ordered_contribution_keys: tuple[str, ...],
) -> tuple[FpcpCheckViolation, ...]:
    """Re-derive horizon/atoms/payloads/bindings/certs; refuse forgeries."""
    violations: list[FpcpCheckViolation] = []

    if account.profile_id != FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST:
        violations.append(FpcpCheckViolation.PROFILE_MISMATCH)

    if (
        account.work_id != request.work_id
        or account.bound_bss_claim_root != request.bound_bss_claim_root
        or account.bound_bss_source_set_root != request.bound_bss_source_set_root
        or account.int_p_bank_root
        != genesis.bounded_plain_section_content_bank.bank_root
        or account.cut2_account_root != cut2_account_root
        or account.ordered_contribution_keys != ordered_contribution_keys
    ):
        violations.append(FpcpCheckViolation.SUBJECT_MISMATCH)

    expected_atoms = reconstruct_coverage_atoms(request)
    if len(account.coverage_atoms) != len(expected_atoms):
        violations.append(FpcpCheckViolation.HORIZON_MISMATCH)
    expected_by_id = {a.atom_id: a for a in expected_atoms}
    for atom in account.coverage_atoms:
        peer = expected_by_id.get(atom.atom_id)
        if peer is None or peer.atom_root != atom.atom_root:
            violations.append(FpcpCheckViolation.HORIZON_MISMATCH)
            break

    # Totality: every atom × both relations.
    disp_keys = {(d.atom_id, d.relation_id) for d in account.atom_dispositions}
    for atom in expected_atoms:
        for relation in (
            TEMPORAL_APPLICABILITY_POPULATION,
            GENESIS_GROUPING_DEPENDENCY_POPULATION,
        ):
            if (atom.atom_id, relation) not in disp_keys:
                violations.append(FpcpCheckViolation.ATOM_TOTALITY)

    # Re-admit commencement independently from horizon text.
    readmitted: dict[str, TemporalApplicabilityClaimOccurrence] = {}
    atom_text_by_id: dict[str, str] = {}
    for atom in expected_atoms:
        text = _atom_text(request, atom)
        atom_text_by_id[atom.atom_id] = text
        for clause in _observe_meta_clauses(text):
            occ = _admit_fixed_date_commencement(
                clause, atom=atom, text=text
            )
            if occ is not None:
                readmitted[occ.occurrence_id] = occ

    # Independently re-derive disposition kinds from reconstructed horizon
    # text + admitted occurrences (§3.3.4 / §6.3). Claimed kinds alone are
    # never authority — resealed PROVED_IRRELEVANT_WHOLE_ATOM must still
    # satisfy empty-channel premises (whitespace-stripped emptiness).
    expected_dispositions: dict[tuple[str, str], AtomDispositionRow] = {}
    for atom in expected_atoms:
        text = atom_text_by_id[atom.atom_id]
        admitted_for_atom = tuple(
            occ
            for occ in readmitted.values()
            if occ.syntax_witness.coverage_atom_id == atom.atom_id
        )
        rows, _named = _dispose_atom_relations(
            atom=atom,
            text=text,
            admitted_for_atom=admitted_for_atom,
        )
        for row in rows:
            expected_dispositions[(row.atom_id, row.relation_id)] = row

    for row in account.atom_dispositions:
        expected_row = expected_dispositions.get((row.atom_id, row.relation_id))
        claimed_irrel = (
            row.disposition is AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM
        )
        if claimed_irrel:
            if row.irrelevance_rule_id != FPCP_IRREL_EMPTY_CHANNEL_V1:
                violations.append(FpcpCheckViolation.IRRELEVANCE_LEMMA)
            else:
                # §3.3.4 premises: empty-channel ⇒ stripped reconstructed text
                # is empty. Refuse invented emptiness on nonempty atoms.
                text = atom_text_by_id.get(row.atom_id)
                if text is None or text.strip():
                    violations.append(FpcpCheckViolation.IRRELEVANCE_LEMMA)
        if (
            row.disposition
            is AtomDispositionKind.COMPLETELY_CONSUMED_BY_ADMITTED_PRODUCTIONS
            and (
                row.consumed_span_start is None or row.consumed_span_end is None
            )
        ):
            violations.append(FpcpCheckViolation.ATOM_TOTALITY)
        if expected_row is None:
            violations.append(FpcpCheckViolation.ATOM_TOTALITY)
        elif (
            row.disposition != expected_row.disposition
            or row.irrelevance_rule_id != expected_row.irrelevance_rule_id
            or row.residual_id != expected_row.residual_id
            or row.consumed_span_start != expected_row.consumed_span_start
            or row.consumed_span_end != expected_row.consumed_span_end
        ):
            if (
                claimed_irrel
                or expected_row.disposition
                is AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM
            ):
                violations.append(FpcpCheckViolation.IRRELEVANCE_LEMMA)
            else:
                violations.append(FpcpCheckViolation.ATOM_TOTALITY)
        expected_witness = atom_disposition_witness_root_for(
            atom_id=row.atom_id,
            relation_id=row.relation_id,
            disposition=row.disposition,
            irrelevance_rule_id=row.irrelevance_rule_id,
            residual_id=row.residual_id,
            consumed_span_start=row.consumed_span_start,
            consumed_span_end=row.consumed_span_end,
        )
        if row.witness_root != expected_witness:
            violations.append(FpcpCheckViolation.ATOM_TOTALITY)

    claimed_occ = {o.occurrence_id: o for o in account.temporal_occurrences}
    for occ_id, occ in readmitted.items():
        claimed = claimed_occ.get(occ_id)
        if claimed is None:
            violations.append(FpcpCheckViolation.OCCURRENCE_PAYLOAD)
            continue
        if claimed.payload.calendar_date != occ.payload.calendar_date:
            violations.append(FpcpCheckViolation.FORGED_DATE)
        if (
            claimed.payload != occ.payload
            or claimed.target_binding != occ.target_binding
            or claimed.expression_kind != occ.expression_kind
            or claimed.disposition != occ.disposition
        ):
            violations.append(FpcpCheckViolation.OCCURRENCE_PAYLOAD)
        expected_root = occurrence_evidence_root_for(
            construction_family_id=claimed.construction_family_id,
            expression_kind=claimed.expression_kind,
            calendar_date=claimed.payload.calendar_date,
            temporal_qualifier=claimed.payload.temporal_qualifier,
            binding_kind=claimed.target_binding.kind,
            provision_ref=claimed.target_binding.provision_ref,
            syntax_witness=claimed.syntax_witness,
            disposition=claimed.disposition,
        )
        if claimed.occurrence_evidence_root != expected_root:
            violations.append(FpcpCheckViolation.OCCURRENCE_ROOT)
        # Independent surface date must match claimed payload.
        if claimed.payload.calendar_date != occ.payload.calendar_date:
            violations.append(FpcpCheckViolation.FORGED_DATE)

    for occ in account.temporal_occurrences:
        if occ.occurrence_id not in readmitted:
            # Producer-only occurrence without independent surface support.
            violations.append(FpcpCheckViolation.OCCURRENCE_PAYLOAD)
        if occ.disposition is OccurrenceDisposition.ADMITTED_FIXED_DATE:
            if not occ.payload.calendar_date:
                violations.append(FpcpCheckViolation.OCCURRENCE_PAYLOAD)
            if occ.target_binding.kind is BindingKind.ACT_WIDE:
                if occ.target_binding.provision_ref is not None:
                    violations.append(FpcpCheckViolation.OCCURRENCE_BINDING)

    # Member bundles.
    keys = ordered_contribution_keys
    if len(account.member_bundles) != len(keys):
        violations.append(FpcpCheckViolation.MEMBER_CARDINALITY)
    contrib_by_key = {
        row.contribution_key: row
        for row in genesis.bounded_plain_section_content_bank.contributions
    }
    act_wide_roots = tuple(
        occ.occurrence_evidence_root
        for occ in account.temporal_occurrences
        if occ.target_binding.kind is BindingKind.ACT_WIDE
        and occ.disposition is OccurrenceDisposition.ADMITTED_FIXED_DATE
    )
    for key, bundle in zip(keys, account.member_bundles, strict=False):
        if len(account.member_bundles) != len(keys):
            break
        expected_member_id = f"fragment_member:{key}"
        contrib = contrib_by_key.get(key)
        if (
            bundle.member_id != expected_member_id
            or bundle.contribution_key != key
            or contrib is None
            or bundle.source_section_occurrence_id
            != contrib.source_section_occurrence_id
        ):
            violations.append(FpcpCheckViolation.MEMBER_CARDINALITY)
        # Act-wide must bind every member.
        if act_wide_roots and not set(act_wide_roots).issubset(
            set(bundle.bound_occurrence_evidence_roots)
        ):
            violations.append(FpcpCheckViolation.OCCURRENCE_BINDING)
        admitted = [
            oid
            for oid in bundle.bound_occurrence_ids
            if any(
                o.occurrence_id == oid
                and o.disposition is OccurrenceDisposition.ADMITTED_FIXED_DATE
                for o in account.temporal_occurrences
            )
        ]
        if (
            bundle.composition_result
            is MemberCompositionResult.SINGLE_ADMITTED_APPLICABLE
        ):
            if len(admitted) != 1:
                violations.append(FpcpCheckViolation.MEMBER_COMPOSITION)
            if (
                bundle.summary_claim_kind
                is not SummaryClaimKind.SOURCE_CLAIM_RETAINED
            ):
                violations.append(FpcpCheckViolation.MEMBER_COMPOSITION)
            expected_summary = member_summary_evidence_root_for(
                member_id=bundle.member_id,
                bound_occurrence_evidence_roots=(
                    bundle.bound_occurrence_evidence_roots
                ),
                composition_result=bundle.composition_result,
                summary_claim_kind=bundle.summary_claim_kind,
            )
            if bundle.summary_evidence_root != expected_summary:
                violations.append(FpcpCheckViolation.MEMBER_SUMMARY_ROOT)
        elif (
            bundle.composition_result
            is MemberCompositionResult.WITHHELD_UNRESOLVED_COMPOSITION
        ):
            if bundle.summary_claim_kind is SummaryClaimKind.EVIDENCED_EMPTY_NA:
                violations.append(FpcpCheckViolation.MEMBER_COMPOSITION)

    # Act-level attachment conservation (M2).
    if act_wide_roots:
        if account.act_level_attachment is None:
            violations.append(FpcpCheckViolation.ATTACHMENT_MISMATCH)
        else:
            att = account.act_level_attachment
            if tuple(att.attached_occurrence_evidence_roots) != act_wide_roots:
                violations.append(FpcpCheckViolation.ATTACHMENT_MISMATCH)
            expected_att = attachment_evidence_root_for(
                attached_occurrence_evidence_roots=(
                    att.attached_occurrence_evidence_roots
                )
            )
            if att.attachment_evidence_root != expected_att:
                violations.append(FpcpCheckViolation.ATTACHMENT_MISMATCH)
            # Member-local empty must not erase attachment.
            if any(
                b.summary_claim_kind is SummaryClaimKind.EVIDENCED_EMPTY_NA
                and not b.bound_occurrence_evidence_roots
                for b in account.member_bundles
            ):
                violations.append(FpcpCheckViolation.ATTACHMENT_ERASURE)

    # Named residuals must be present when horizon evidence requires them.
    expected_residual_ids: set[str] = set()
    for atom in expected_atoms:
        text = _atom_text(request, atom)
        clauses = _observe_meta_clauses(text)
        named = _named_residual_for_atom(
            atom=atom, text=text, clauses=clauses
        )
        if named is not None:
            expected_residual_ids.add(named.residual_id)
    claimed_residual_ids = {r.residual_id for r in account.named_residuals}
    if not expected_residual_ids.issubset(claimed_residual_ids):
        violations.append(FpcpCheckViolation.RESIDUAL_DROPPED)

    # Empty coverages: recompute counts; refuse caller zeros.
    def _blocking(relation_id: str) -> int:
        return sum(
            1
            for row in account.atom_dispositions
            if row.relation_id == relation_id
            and row.disposition
            in {
                AtomDispositionKind.RESIDUAL_UNCONSUMED,
                AtomDispositionKind.RESIDUAL_OUTSIDE_PROFILE,
                AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE,
            }
        )

    for cert in account.empty_coverages:
        if (
            cert.relevant_claim_count != 0
            or cert.blocking_unknown_count != 0
            or _blocking(cert.relation_id) != 0
            or (
                cert.relation_id == TEMPORAL_APPLICABILITY_POPULATION
                and account.temporal_occurrences
            )
        ):
            violations.append(FpcpCheckViolation.EMPTY_COVERAGE_FORGED)
        expected_cov = empty_claim_coverage_root_for(
            relation_id=cert.relation_id,
            empty_na_proposition_id=cert.empty_na_proposition_id,
            coverage_account_root=cert.coverage_account_root,
            relevant_claim_count=cert.relevant_claim_count,
            blocking_unknown_count=cert.blocking_unknown_count,
        )
        if cert.coverage_root != expected_cov:
            violations.append(FpcpCheckViolation.EMPTY_COVERAGE_FORGED)
        if cert.empty_na_proposition_id != FPCP_EMPTY_NA_EQUIVALENCE_V1:
            violations.append(FpcpCheckViolation.EMPTY_COVERAGE_FORGED)

    if account.grouping.disposition is GroupingArmDisposition.EVIDENCED_EMPTY_NA:
        if (
            account.grouping.empty_coverage is None
            or account.grouping.edges != ()
            or account.grouping.atomic_groups != ()
            or _blocking(GENESIS_GROUPING_DEPENDENCY_POPULATION) != 0
        ):
            violations.append(FpcpCheckViolation.GROUPING_DISPOSITION)
    elif (
        account.grouping.disposition is GroupingArmDisposition.WITHHELD_RESIDUAL
    ):
        if account.grouping.empty_coverage is not None:
            violations.append(FpcpCheckViolation.GROUPING_DISPOSITION)
    else:
        violations.append(FpcpCheckViolation.GROUPING_DISPOSITION)

    expected_coverage = coverage_account_root_for(
        atom_roots=tuple(a.atom_root for a in account.coverage_atoms),
        disposition_witness_roots=tuple(
            d.witness_root for d in account.atom_dispositions
        ),
    )
    if account.coverage_account_root != expected_coverage:
        violations.append(FpcpCheckViolation.ACCOUNT_ROOT)

    expected_account_root = fragment_programme_claim_account_root_for(
        profile_id=account.profile_id,
        work_id=account.work_id,
        bound_bss_claim_root=account.bound_bss_claim_root,
        bound_bss_source_set_root=account.bound_bss_source_set_root,
        int_p_bank_root=account.int_p_bank_root,
        cut2_account_root=account.cut2_account_root,
        ordered_contribution_keys=account.ordered_contribution_keys,
        occurrence_evidence_roots=tuple(
            o.occurrence_evidence_root for o in account.temporal_occurrences
        ),
        member_summary_roots=tuple(
            b.summary_evidence_root for b in account.member_bundles
        ),
        attachment_evidence_root=(
            None
            if account.act_level_attachment is None
            else account.act_level_attachment.attachment_evidence_root
        ),
        grouping_disposition=account.grouping.disposition,
        grouping_evidence_root=account.grouping.grouping_evidence_root,
        residual_roots=tuple(r.residual_root for r in account.named_residuals),
        coverage_account_root=account.coverage_account_root,
        empty_coverage_roots=tuple(
            c.coverage_root for c in account.empty_coverages
        ),
        outcome=account.outcome,
    )
    if account.account_root != expected_account_root:
        violations.append(FpcpCheckViolation.ACCOUNT_ROOT)

    # Plane-crossing: Int-P / genesis claim roots must not appear as FPCP
    # evidence roots.
    foreign = {
        genesis.bounded_plain_section_content_bank.bank_root,
        genesis.programme_root,
        genesis.claim_root,
        cut2_account_root,
    }
    for occ in account.temporal_occurrences:
        if occ.occurrence_evidence_root in foreign:
            violations.append(FpcpCheckViolation.PLANE_CROSSING)
    if account.account_root in foreign:
        violations.append(FpcpCheckViolation.PLANE_CROSSING)

    temporal_blocking = _blocking(TEMPORAL_APPLICABILITY_POPULATION)
    grouping_ok = (
        account.grouping.disposition is GroupingArmDisposition.EVIDENCED_EMPTY_NA
        and account.grouping.empty_coverage is not None
        and _blocking(GENESIS_GROUPING_DEPENDENCY_POPULATION) == 0
    )
    should_produce = (
        not account.named_residuals
        and temporal_blocking == 0
        and grouping_ok
        and bool(account.temporal_occurrences)
        and all(
            b.composition_result
            is MemberCompositionResult.SINGLE_ADMITTED_APPLICABLE
            for b in account.member_bundles
        )
        and account.member_bundles
    )
    if should_produce:
        if account.outcome is not FragmentProgrammeClaimOutcome.PRODUCED:
            violations.append(FpcpCheckViolation.OUTCOME_INCONSISTENT)
    else:
        if account.outcome is FragmentProgrammeClaimOutcome.PRODUCED:
            violations.append(FpcpCheckViolation.OUTCOME_INCONSISTENT)

    return tuple(dict.fromkeys(violations))


def shared_exact_subject_account_ready(
    account: FragmentProgrammeClaimAccount,
    violations: tuple[FpcpCheckViolation, ...],
) -> bool:
    """Canonical future helper predicate (Phase-2). Documented, not wired.

    Both cut-4 ``_source_owned_*`` helpers remain literal ``False`` for this
    packet; this function exists so Q-H8 can prove WITHHELD ⇒ not ready.
    """
    return (
        account.profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST
        and not violations
        and account.outcome is FragmentProgrammeClaimOutcome.PRODUCED
        and account.grouping.disposition
        is GroupingArmDisposition.EVIDENCED_EMPTY_NA
        and all(
            b.composition_result
            is MemberCompositionResult.SINGLE_ADMITTED_APPLICABLE
            for b in account.member_bundles
        )
        and bool(account.member_bundles)
        and not account.named_residuals
    )


def compute_fragment_programme_claims(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    *,
    cut2_account_root: str,
    ordered_contribution_keys: tuple[str, ...],
) -> FragmentProgrammeClaimComputation:
    """Produce + independently check; may mark CONTRADICTED on check failure."""
    account = produce_fragment_programme_claims(
        request,
        genesis,
        cut2_account_root=cut2_account_root,
        ordered_contribution_keys=ordered_contribution_keys,
    )
    violations = check_fragment_programme_claims(
        request,
        genesis,
        account,
        cut2_account_root=cut2_account_root,
        ordered_contribution_keys=ordered_contribution_keys,
    )
    outcome = account.outcome
    if violations and outcome is FragmentProgrammeClaimOutcome.PRODUCED:
        outcome = FragmentProgrammeClaimOutcome.CONTRADICTED
        account = FragmentProgrammeClaimAccount(
            profile_id=account.profile_id,
            work_id=account.work_id,
            bound_bss_claim_root=account.bound_bss_claim_root,
            bound_bss_source_set_root=account.bound_bss_source_set_root,
            int_p_bank_root=account.int_p_bank_root,
            cut2_account_root=account.cut2_account_root,
            ordered_contribution_keys=account.ordered_contribution_keys,
            coverage_atoms=account.coverage_atoms,
            atom_dispositions=account.atom_dispositions,
            temporal_occurrences=account.temporal_occurrences,
            member_bundles=account.member_bundles,
            act_level_attachment=account.act_level_attachment,
            grouping=account.grouping,
            named_residuals=account.named_residuals,
            empty_coverages=account.empty_coverages,
            coverage_account_root=account.coverage_account_root,
            account_root=fragment_programme_claim_account_root_for(
                profile_id=account.profile_id,
                work_id=account.work_id,
                bound_bss_claim_root=account.bound_bss_claim_root,
                bound_bss_source_set_root=account.bound_bss_source_set_root,
                int_p_bank_root=account.int_p_bank_root,
                cut2_account_root=account.cut2_account_root,
                ordered_contribution_keys=account.ordered_contribution_keys,
                occurrence_evidence_roots=tuple(
                    o.occurrence_evidence_root
                    for o in account.temporal_occurrences
                ),
                member_summary_roots=tuple(
                    b.summary_evidence_root for b in account.member_bundles
                ),
                attachment_evidence_root=(
                    None
                    if account.act_level_attachment is None
                    else account.act_level_attachment.attachment_evidence_root
                ),
                grouping_disposition=account.grouping.disposition,
                grouping_evidence_root=account.grouping.grouping_evidence_root,
                residual_roots=tuple(
                    r.residual_root for r in account.named_residuals
                ),
                coverage_account_root=account.coverage_account_root,
                empty_coverage_roots=tuple(
                    c.coverage_root for c in account.empty_coverages
                ),
                outcome=outcome,
            ),
            outcome=outcome,
        )
    elif violations and outcome is FragmentProgrammeClaimOutcome.WITHHELD:
        # Keep inspectable WITHHOLD account; surface violations on computation.
        pass

    subject = fpcp_checker_subject_root_for(
        account_root=account.account_root,
        request_root=request.request_root,
        int_p_bank_root=account.int_p_bank_root,
        cut2_account_root=account.cut2_account_root,
    )
    result_root = fpcp_check_result_root_for(
        subject_root=subject,
        verdict="pass" if not violations else "fail",
        violations=violations,
    )
    return FragmentProgrammeClaimComputation(
        profile_id=FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST,
        account=account,
        checker_subject_root=subject,
        check_result_root=result_root,
        check_violations=violations,
    )
