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

A checked regulated-action condition may be stored on the temporal
disposition as ``retained_classification``. That string is not an
``AtomDispositionKind``. It does not remove a named residual, does not
consume the atom, and does not make ``PRODUCED`` reachable.
"""

from dataclasses import dataclass
from enum import StrEnum
import re
from typing import TYPE_CHECKING

from lawvm.core.regex_safety import compile_classifier_regex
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
from lawvm.finland.exact_source_topology.population import AKN_NS
from lawvm.finland.exact_source_topology.syntax import (
    FinlandFrozenSyntaxUnit,
    FrozenSyntaxUnitKind,
)
from lawvm.finland.johtolause.meta_parse import (
    extract_meta_surface_clauses,
    recognize_commencement_cue,
)
from lawvm.finland.johtolause.surface_model import (
    MetaClauseScope,
    MetaClauseTemporalShape,
    SurfaceMetaClause,
)
from lawvm.finland.regulated_action_validity import (
    receive_regulated_action_condition,
)
from lawvm.substrate.roots import leaf_hash

if TYPE_CHECKING:
    from lawvm.finland.original_enactment_source_completeness import (
        InlinePreservedParagraphContribution,
        OriginalEnactmentSourceCompletenessAccount,
    )
    from lawvm.finland.regulated_action_validity.types import CheckResult, TextSpan

# ---------------------------------------------------------------------------
# Profile / family / rule constants
# ---------------------------------------------------------------------------

FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1 = (
    "fi_fragment_programme_claim_population_v1"
)
FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST = (
    "fi_fragment_programme_claim_population_v1/first"
)
# Premises profile for the three A2-F9 rules. Not /first and not
# a2_horizon_grouping_v1. Citation of those rules on /first refuses.
FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_F9_PREMISES = (
    "fi_fragment_programme_claim_population_v1/a2_f9_premises_v1"
)
# Grouping section-label profile. Not /first, not a2_f9_premises_v1,
# and not a2_horizon_grouping_v1. The rule is not an F9 premise.
FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_J2_GROUPING_SECTION_LABEL = (
    "fi_fragment_programme_claim_population_v1/a2_j2_grouping_section_label_v1"
)
# Conjunction of the two accepted overlays. Not /first, not either accepted
# profile, and not a2_horizon_grouping_v1. Full-string equality is the
# authorizing comparison. The caller is beside those overlays, not inside them.
FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_F9_J2_PROFILE_CONJUNCTION = (
    "fi_fragment_programme_claim_population_v1/a2_f9_j2_profile_conjunction_v1"
)
# Successor checked-account profile. Not /first, not F9, not J2, not the
# conjunction id, and not a2_horizon_grouping_v1. Full-string equality is
# the only authorizing comparison. Provisional construction name.
FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY = (
    "fi_fragment_programme_claim_population_v1/j3_checked_account_ready_v1"
)
# Source-span disposition successor. Not /first, not F9, not J2, not the
# conjunction id, not j3_checked_account_ready_v1, and not
# a2_horizon_grouping_v1. Explicit branch beside those overlays. Full-string
# equality is the only authorizing comparison. Not added to the J3 readiness
# profile conjunct.
FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_DISPOSITION = (
    "fi_fragment_programme_claim_population_v1/span_disposition_v1"
)
FI_FRAGMENT_COMMENCEMENT_SURFACE_OBSERVATION_V1 = (
    "fi_fragment_commencement_surface_observation_v1"
)
FPCP_IRREL_EMPTY_CHANNEL_V1 = "fpcp_irrel_empty_channel_v1"
FPCP_IRREL_TEMPORAL_SECTION_LABEL_LEAF_V1 = (
    "fpcp_irrel_temporal_section_label_leaf_v1"
)
FPCP_IRREL_TEMPORAL_HEADING_TITLE_TOKEN_V1 = (
    "fpcp_irrel_temporal_heading_title_token_v1"
)
FPCP_IRREL_GROUPING_HEADING_TITLE_TOKEN_V1 = (
    "fpcp_irrel_grouping_heading_title_token_v1"
)
FPCP_IRREL_GROUPING_SECTION_LABEL_LEAF_V1 = (
    "fpcp_irrel_grouping_section_label_leaf_v1"
)
# Specified commencement/grouping lemma. Admitted only on the span-
# disposition successor, grouping relation only, when §8 premises recompute.
FPCP_IRREL_GROUPING_ADMITTED_FIXED_DATE_COMMENCEMENT_V1 = (
    "fpcp_irrel_grouping_admitted_fixed_date_commencement_v1"
)
FPCP_EMPTY_NA_EQUIVALENCE_V1 = "fpcp_empty_na_equivalence_v1"
_INLINE_DEFINITION_JOIN_GRAMMAR_ID = "fi.inline_definition_join.v1"
_PLAN_MEMBERSHIP_ANTECEDENT_GRAMMAR_ID = "fi.plan_membership_antecedent.v1"
_RAVC_GRAMMAR_ID = "fi.regulated_action_validity_condition.v1"
_TAIL_LAYOUT_EXPECTED = (
    ("unconsumed_sentence_1", 0, 24),
    ("unconsumed_whitespace", 24, 25),
    ("unconsumed_sentence_2", 25, 160),
    ("unconsumed_whitespace", 160, 161),
    ("consumed_sentence_3", 161, 303),
    ("unconsumed_whitespace", 303, 332),
)

_F9_PREMISE_RULE_IDS: frozenset[str] = frozenset(
    {
        FPCP_IRREL_TEMPORAL_SECTION_LABEL_LEAF_V1,
        FPCP_IRREL_TEMPORAL_HEADING_TITLE_TOKEN_V1,
        FPCP_IRREL_GROUPING_HEADING_TITLE_TOKEN_V1,
    }
)

# SectionLabelLeafShape_A2. Full match only. Section sign is U+00A7.
_SECTION_LABEL_S1 = compile_classifier_regex(
    "[1-9][0-9]{0,3} \u00a7",
    classifier_id="fpcp_section_label_leaf_s1_a2",
)
_SECTION_LABEL_S2 = compile_classifier_regex(
    "[1-9][0-9]{0,3} [a-z] \u00a7",
    classifier_id="fpcp_section_label_leaf_s2_a2",
)

# HeadingTitleTokenTable_A2. One row. Equality is not the discharge.
_HEADING_TITLE_TOKEN_TABLE_A2: tuple[str, ...] = ("Voimaantulo",)

_SECTION_ROLE_NUM_LABEL = "section_num_label"
_SECTION_ROLE_HEADING = "section_heading"

# PublishedGroupingCueVocabulary_A2 (§4.2.2). Closed. Order is the scan order.
_CUE_ATOMIC_COACTIVATION = "atomic_coactivation_group"
_CUE_DIRECTED_DEPENDENCY = "directed_dependency_edge"
_CUE_VOCABULARY_A2: tuple[tuple[str, str], ...] = (
    (
        "fpcp_cue_atomic_coactivation_yhdessa_kanssa_v1",
        _CUE_ATOMIC_COACTIVATION,
    ),
    (
        "fpcp_cue_atomic_coactivation_samanaikaisesti_kuin_v1",
        _CUE_ATOMIC_COACTIVATION,
    ),
    (
        "fpcp_cue_atomic_coactivation_samaan_aikaan_kuin_v1",
        _CUE_ATOMIC_COACTIVATION,
    ),
    (
        "fpcp_cue_atomic_coactivation_yhta_aikaa_kanssa_v1",
        _CUE_ATOMIC_COACTIVATION,
    ),
    (
        "fpcp_cue_directed_dependency_riippuu_v1",
        _CUE_DIRECTED_DEPENDENCY,
    ),
    (
        "fpcp_cue_directed_dependency_edellyttaen_v1",
        _CUE_DIRECTED_DEPENDENCY,
    ),
    (
        "fpcp_cue_directed_dependency_sen_jalkeen_kun_v1",
        _CUE_DIRECTED_DEPENDENCY,
    ),
)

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
    # Successor-only rollup; the five old profiles retain their emitted set.
    RELATION_SPAN_ACCOUNTED = "relation_span_accounted"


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


class FpcpLeafPremiseResult(StrEnum):
    MATCH = "match"
    REJECT = "reject"


class CueObservationResult(StrEnum):
    ABSENT = "absent"
    HIT = "hit"


@dataclass(frozen=True, slots=True)
class InlineSourceSpanBinding:
    """Checked writer shape and tail layout; grants no disposition authority."""

    contribution: "InlinePreservedParagraphContribution"
    tail_layout: tuple["TextSpan", ...]


def bind_inline_source_spans(
    account: "OriginalEnactmentSourceCompletenessAccount",
) -> InlineSourceSpanBinding | None:
    """Bind the pinned writer surface without changing its coordinate space.

    This is only the source-shape seam. It does not rebind source bytes,
    check constructions, supersede residuals, or authorize an atom row.
    The local imports avoid a genesis/writer package initialization cycle.
    """
    from lawvm.finland.original_enactment_source_completeness import (
        SourceSpanRole,
    )
    from lawvm.finland.original_enactment_source_completeness.content_families import (
        inline_contribution_is_checked,
    )
    from lawvm.finland.original_enactment_source_completeness.pins import (
        ORIGINAL_ENACTMENT_DIGEST,
        ORIGINAL_ENACTMENT_REVISION_ID,
    )
    from lawvm.finland.regulated_action_validity import NATIVE_ELEMENT_TEXT
    from lawvm.finland.regulated_action_validity.grammar import (
        layout_covers,
        layout_tail,
    )

    if (
        account.semantic_digest != ORIGINAL_ENACTMENT_DIGEST
        or account.selected_revision_id != ORIGINAL_ENACTMENT_REVISION_ID
    ):
        return None
    candidates = tuple(
        item for item in account.inline_contributions if item.section_eid == "sec_1"
    )
    if len(candidates) != 1:
        return None
    contribution = candidates[0]
    if not inline_contribution_is_checked(contribution):
        return None
    spans = contribution.spans
    if tuple(span.role for span in spans) != (
        SourceSpanRole.HOST_TEXT,
        SourceSpanRole.INLINE,
        SourceSpanRole.TAIL,
    ):
        return None
    host, term, tail = spans
    if (
        term.text != NATIVE_ELEMENT_TEXT
        or term.inline_occurrence_id != tail.inline_occurrence_id
        or term.syntax_unit_id != tail.syntax_unit_id
        or not host.text.rstrip().endswith("(")
        or any(
            char == "." and (index + 1 == len(host.text) or host.text[index + 1].isspace())
            for index, char in enumerate(host.text)
        )
    ):
        return None
    layout = layout_tail(tail.text)
    expected = (
        ("unconsumed_sentence_1", 0, 24),
        ("unconsumed_whitespace", 24, 25),
        ("unconsumed_sentence_2", 25, 160),
        ("unconsumed_whitespace", 160, 161),
        ("consumed_sentence_3", 161, 303),
        ("unconsumed_whitespace", 303, 332),
    )
    if (
        not layout_covers(layout, len(tail.text))
        or tuple((span.role, span.start, span.end) for span in layout) != expected
        or layout[-1].reason != "trailing_whitespace"
    ):
        return None
    return InlineSourceSpanBinding(contribution=contribution, tail_layout=layout)


def rebind_inline_source_condition(
    binding: InlineSourceSpanBinding, source_bytes: bytes
) -> "CheckResult | None":
    """Rebind the writer's channels to native bytes and run the RAVC checker.

    This remains evidence for a future successor account, not a disposition
    or a residual supersession. Writer concatenation offsets are untouched.
    """
    from lawvm.finland.exact_source_topology.syntax import (
        admit_finland_frozen_source_syntax,
    )
    from lawvm.finland.original_enactment_source_completeness.content_families import (
        inline_contribution_is_checked,
    )
    from lawvm.finland.regulated_action_validity import (
        NATIVE_ATOM_ID,
        NATIVE_CHANNEL,
        NATIVE_REVISION_ID,
        NATIVE_SOURCE_SHA256,
        CheckStatus,
        TerminalId,
        check_regulated_action_validity_condition,
    )
    from lawvm.finland.regulated_action_validity.grammar import layout_tail

    if not inline_contribution_is_checked(binding.contribution):
        return None
    if len(binding.contribution.spans) != 3:
        return None
    admission = admit_finland_frozen_source_syntax(source_bytes)
    if admission.syntax is None:
        return None
    units = index_syntax_units(admission.syntax)
    host, term, tail = binding.contribution.spans
    host_unit = units.get(host.syntax_unit_id)
    inline_unit = units.get(term.syntax_unit_id)
    if (
        host_unit is None
        or inline_unit is None
        or (host_unit.text or "") != host.text
        or (inline_unit.text or "") != term.text
        or (inline_unit.tail or "") != tail.text
        or term.syntax_unit_id != tail.syntax_unit_id
        or binding.tail_layout != layout_tail(tail.text)
    ):
        return None
    result = check_regulated_action_validity_condition(
        tail_text=tail.text,
        revision_id=NATIVE_REVISION_ID,
        atom_id=NATIVE_ATOM_ID,
        channel=NATIVE_CHANNEL,
        source_sha256=NATIVE_SOURCE_SHA256,
        source_bytes=source_bytes,
    )
    if (
        result.check_status is not CheckStatus.CHECK_OK
        or result.terminal_id is not TerminalId.T_RAV_CHECKED
        or result.violations
    ):
        return None
    return result


class SpanDispositionTerminal(StrEnum):
    CONSTRUCTION_ACCOUNTED = "construction_accounted"
    LAYOUT_ONLY = "layout_only"
    REMAINING_RESIDUAL = "remaining_residual"
    REFUSED = "refused"


@dataclass(frozen=True, slots=True)
class SpanRelationDispositionRecord:
    """Per-span temporal or grouping conclusion. Not an AtomDispositionKind."""

    atom_id: str
    relation_id: str
    start: int
    end: int
    role: str
    grammar_id: str
    terminal: SpanDispositionTerminal
    conclusion: str
    retained_classification: str | None
    blocks_relation: bool


@dataclass(frozen=True, slots=True)
class SpanSupersessionRecord:
    """Recomputed §7 supersession of expiry_strategy_plan_validity_sec_1."""

    superseded_residual_id: str
    relation_id: str
    atom_id: str
    start: int
    end: int
    grammar_id: str
    terminal_id: str
    retained_classification: str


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
    retained_classification: str | None = None


@dataclass(frozen=True, slots=True)
class SpanDispositionOverlayResult:
    dispositions: list[AtomDispositionRow]
    span_records: tuple[SpanRelationDispositionRecord, ...]
    supersession: SpanSupersessionRecord | None


@dataclass(frozen=True, slots=True)
class NamedResidualRow:
    residual_id: str
    relation_id: str
    locus_section_eid: str | None
    atom_id: str | None
    disposition_class: AtomDispositionKind
    residual_root: str


@dataclass(frozen=True, slots=True)
class FpcpLeafPremiseObservation:
    """Recomputed MATCH/REJECT fact for one F9 premise. Not an account row."""

    atom_id: str
    revision_id: str
    relation_id: str
    rule_id: str
    channel: CoverageChannel
    parent_unit_id: str
    parent_local_name: str
    parent_source_path: str
    section_eid: str
    section_role: str
    support_occurrence_id: str
    result: FpcpLeafPremiseResult


@dataclass(frozen=True, slots=True)
class PublishedCueObservation:
    """One §4.2.2 cue scan on one atom. Not stored on the account."""

    atom_id: str
    relation_id: str
    rule_id: str
    result: CueObservationResult
    span_start: int | None
    span_end: int | None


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
    # Span-profile-only domain. Empty on /first, F9, J2, conjunction, and J3.
    # Must not enter those profiles' account-root payload.
    span_disposition_records: tuple[SpanRelationDispositionRecord, ...] = ()
    span_supersession: SpanSupersessionRecord | None = None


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


def _span_disposition_records_root(
    records: tuple[SpanRelationDispositionRecord, ...],
) -> str:
    return leaf_hash(
        "fi.fpcp.span_disposition_records",
        {
            "records": [
                {
                    "atom_id": row.atom_id,
                    "relation_id": row.relation_id,
                    "start": row.start,
                    "end": row.end,
                    "role": row.role,
                    "grammar_id": row.grammar_id,
                    "terminal": str(row.terminal),
                    "conclusion": row.conclusion,
                    "retained_classification": row.retained_classification,
                    "blocks_relation": row.blocks_relation,
                }
                for row in records
            ]
        },
    )


def _span_supersession_root(
    record: SpanSupersessionRecord | None,
) -> str | None:
    if record is None:
        return None
    return leaf_hash(
        "fi.fpcp.span_supersession",
        {
            "superseded_residual_id": record.superseded_residual_id,
            "relation_id": record.relation_id,
            "atom_id": record.atom_id,
            "start": record.start,
            "end": record.end,
            "grammar_id": record.grammar_id,
            "terminal_id": record.terminal_id,
            "retained_classification": record.retained_classification,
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
    span_disposition_records: tuple[SpanRelationDispositionRecord, ...] = (),
    span_supersession: SpanSupersessionRecord | None = None,
) -> str:
    payload: dict[str, object] = {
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
    }
    # Span domain is a successor-only root key. Empty tuples on old profiles
    # must not mint a new key on that domain.
    if profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_DISPOSITION:
        payload["span_disposition_records_root"] = _span_disposition_records_root(
            span_disposition_records
        )
        payload["span_supersession_root"] = _span_supersession_root(span_supersession)
    return leaf_hash("fi.fpcp.account", payload)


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


@dataclass(frozen=True, slots=True)
class _AlphaToken:
    text: str
    start: int
    end: int


@dataclass(frozen=True, slots=True)
class _JudgedLeaf:
    unit: FinlandFrozenSyntaxUnit
    parent: FinlandFrozenSyntaxUnit
    stripped: str


def _heading_table_landed() -> bool:
    return _HEADING_TITLE_TOKEN_TABLE_A2 == ("Voimaantulo",)


def _cue_vocabulary_landed() -> bool:
    return _CUE_VOCABULARY_A2 == (
        (
            "fpcp_cue_atomic_coactivation_yhdessa_kanssa_v1",
            "atomic_coactivation_group",
        ),
        (
            "fpcp_cue_atomic_coactivation_samanaikaisesti_kuin_v1",
            "atomic_coactivation_group",
        ),
        (
            "fpcp_cue_atomic_coactivation_samaan_aikaan_kuin_v1",
            "atomic_coactivation_group",
        ),
        (
            "fpcp_cue_atomic_coactivation_yhta_aikaa_kanssa_v1",
            "atomic_coactivation_group",
        ),
        (
            "fpcp_cue_directed_dependency_riippuu_v1",
            "directed_dependency_edge",
        ),
        (
            "fpcp_cue_directed_dependency_edellyttaen_v1",
            "directed_dependency_edge",
        ),
        (
            "fpcp_cue_directed_dependency_sen_jalkeen_kun_v1",
            "directed_dependency_edge",
        ),
    )


def _revision_unit_index(
    request: FinlandEnactmentGenesisRequest,
    revision_id: str,
    cache: dict[str, dict[str, FinlandFrozenSyntaxUnit] | None],
) -> dict[str, FinlandFrozenSyntaxUnit] | None:
    if revision_id in cache:
        return cache[revision_id]
    matches = [
        binding
        for binding in request.revision_syntax_bindings
        if binding.revision_id == revision_id and binding.syntax is not None
    ]
    if len(matches) != 1:
        cache[revision_id] = None
        return None
    syntax = matches[0].syntax
    if syntax is None:
        cache[revision_id] = None
        return None
    indexed = index_syntax_units(syntax)
    cache[revision_id] = indexed
    return indexed


def _recover_path_parent(
    unit: FinlandFrozenSyntaxUnit,
    index: dict[str, FinlandFrozenSyntaxUnit],
) -> FinlandFrozenSyntaxUnit | None:
    path = unit.source_path
    if path == "/" or "/" not in path:
        return None
    parent_path, child_index_text = path.rsplit("/", 1)
    if parent_path == "":
        return None
    try:
        child_index = int(child_index_text)
    except ValueError:
        return None
    if str(child_index) != child_index_text or child_index < 0:
        return None
    parent = index.get(f"u:{parent_path}")
    if parent is None:
        return None
    if child_index >= len(parent.children):
        return None
    if parent.children[child_index].unit_id != unit.unit_id:
        return None
    return parent


def _alpha_tokens(text: str) -> tuple[_AlphaToken, ...]:
    tokens: list[_AlphaToken] = []
    index = 0
    length = len(text)
    while index < length:
        if text[index].isalpha():
            end = index + 1
            while end < length and text[end].isalpha():
                end += 1
            tokens.append(
                _AlphaToken(text=text[index:end].casefold(), start=index, end=end)
            )
            index = end
        else:
            index += 1
    return tuple(tokens)


def _whitespace_gap(text: str, left: _AlphaToken, right: _AlphaToken) -> bool:
    gap = text[left.end : right.start]
    return 1 <= len(gap) <= 3 and gap.isspace()


def _phrase_span(
    text: str,
    tokens: tuple[_AlphaToken, ...],
    words: tuple[str, ...],
) -> tuple[int, int] | None:
    need = len(words)
    folded = tuple(word.casefold() for word in words)
    for start in range(0, len(tokens) - need + 1):
        window = tokens[start : start + need]
        if tuple(token.text for token in window) != folded:
            continue
        if any(
            not _whitespace_gap(text, window[pos], window[pos + 1])
            for pos in range(need - 1)
        ):
            continue
        return window[0].start, window[-1].end
    return None


def _token_gap_span(
    tokens: tuple[_AlphaToken, ...],
    earlier: str,
    later: str,
    *,
    max_gap: int,
) -> tuple[int, int] | None:
    earlier_folded = earlier.casefold()
    later_folded = later.casefold()
    for index, token in enumerate(tokens):
        if token.text != earlier_folded:
            continue
        for follower in tokens[index + 1 :]:
            if follower.text != later_folded:
                continue
            gap = follower.start - token.end
            if 0 < gap <= max_gap:
                return token.start, follower.end
            break
    return None


def _phrase_then_gap_span(
    text: str,
    tokens: tuple[_AlphaToken, ...],
    words: tuple[str, ...],
    later: str,
    *,
    max_gap: int,
) -> tuple[int, int] | None:
    need = len(words)
    folded = tuple(word.casefold() for word in words)
    later_folded = later.casefold()
    for start in range(0, len(tokens) - need + 1):
        window = tokens[start : start + need]
        if tuple(token.text for token in window) != folded:
            continue
        if any(
            not _whitespace_gap(text, window[pos], window[pos + 1])
            for pos in range(need - 1)
        ):
            continue
        end_token = window[-1]
        for follower in tokens[start + need :]:
            if follower.text != later_folded:
                continue
            gap = follower.start - end_token.end
            if 0 < gap <= max_gap:
                return window[0].start, follower.end
            break
    return None


def _cue_span(
    rule_id: str,
    text: str,
    tokens: tuple[_AlphaToken, ...],
) -> tuple[int, int] | None:
    if rule_id == "fpcp_cue_atomic_coactivation_yhdessa_kanssa_v1":
        return _token_gap_span(tokens, "yhdessä", "kanssa", max_gap=80)
    if rule_id == "fpcp_cue_atomic_coactivation_samanaikaisesti_kuin_v1":
        return _phrase_span(text, tokens, ("samanaikaisesti", "kuin"))
    if rule_id == "fpcp_cue_atomic_coactivation_samaan_aikaan_kuin_v1":
        return _phrase_span(text, tokens, ("samaan", "aikaan", "kuin"))
    if rule_id == "fpcp_cue_atomic_coactivation_yhta_aikaa_kanssa_v1":
        return _phrase_then_gap_span(
            text,
            tokens,
            ("yhtä", "aikaa"),
            "kanssa",
            max_gap=40,
        )
    if rule_id == "fpcp_cue_directed_dependency_riippuu_v1":
        for token in tokens:
            if token.text in ("riippuu", "riippuen"):
                return token.start, token.end
        return None
    if rule_id == "fpcp_cue_directed_dependency_edellyttaen_v1":
        for token in tokens:
            if token.text == "edellyttäen":
                return token.start, token.end
        return None
    if rule_id == "fpcp_cue_directed_dependency_sen_jalkeen_kun_v1":
        return _phrase_span(text, tokens, ("sen", "jälkeen", "kun"))
    return None


def _published_cue_observations(
    atom_id: str,
    text: str,
) -> tuple[PublishedCueObservation, ...]:
    if not _cue_vocabulary_landed():
        return ()
    tokens = _alpha_tokens(text)
    rows: list[PublishedCueObservation] = []
    for rule_id, relation_id in _CUE_VOCABULARY_A2:
        span = _cue_span(rule_id, text, tokens)
        if span is None:
            rows.append(
                PublishedCueObservation(
                    atom_id=atom_id,
                    relation_id=relation_id,
                    rule_id=rule_id,
                    result=CueObservationResult.ABSENT,
                    span_start=None,
                    span_end=None,
                )
            )
        else:
            rows.append(
                PublishedCueObservation(
                    atom_id=atom_id,
                    relation_id=relation_id,
                    rule_id=rule_id,
                    result=CueObservationResult.HIT,
                    span_start=span[0],
                    span_end=span[1],
                )
            )
    return tuple(rows)


def _cues_all_absent(atom_id: str, text: str) -> bool:
    cues = _published_cue_observations(atom_id, text)
    return bool(cues) and all(
        cue.result is CueObservationResult.ABSENT for cue in cues
    )


def _first_cue_hit(atom_id: str, text: str) -> PublishedCueObservation | None:
    for cue in _published_cue_observations(atom_id, text):
        if cue.result is CueObservationResult.HIT:
            return cue
    return None


def _atom_has_occurrence(
    atom: CoverageAtom,
    occurrences: tuple[TemporalApplicabilityClaimOccurrence, ...],
) -> bool:
    return any(
        occ.syntax_witness.coverage_atom_id == atom.atom_id
        for occ in occurrences
    )


def _one_channel_partition(raw: str) -> str | None:
    stripped = raw.strip()
    if not stripped:
        return None
    parts = [part for part in _SENTENCE_SPLIT.split(raw) if part.strip()]
    if len(parts) != 1 or parts[0].strip() != stripped:
        return None
    return stripped


def _judged_leaf(
    request: FinlandEnactmentGenesisRequest,
    atom: CoverageAtom,
    text: str,
    occurrences: tuple[TemporalApplicabilityClaimOccurrence, ...],
    index_cache: dict[str, dict[str, FinlandFrozenSyntaxUnit] | None],
) -> _JudgedLeaf | None:
    """§4 duties shared by the three premise rules. None means do not fire."""
    if atom.channel is not CoverageChannel.ELEMENT_TEXT:
        return None
    if not _cues_all_absent(atom.atom_id, text):
        return None
    if _atom_has_occurrence(atom, occurrences):
        return None
    clauses = _observe_meta_clauses(text)
    if (
        _named_residual_for_atom(atom=atom, text=text, clauses=clauses)
        is not None
    ):
        return None
    index = _revision_unit_index(request, atom.revision_id, index_cache)
    if index is None:
        return None
    unit = index.get(atom.unit_id)
    if unit is None:
        return None
    raw = "" if unit.text is None else unit.text
    if text != raw:
        return None
    stripped = _one_channel_partition(raw)
    if stripped is None:
        return None
    if unit.kind is not FrozenSyntaxUnitKind.ELEMENT:
        return None
    if unit.namespace_uri != AKN_NS:
        return None
    if unit.children or unit.attributes:
        return None
    parent = _recover_path_parent(unit, index)
    if parent is None:
        return None
    return _JudgedLeaf(unit=unit, parent=parent, stripped=stripped)


def _full_section_role(atom: CoverageAtom, parent: FinlandFrozenSyntaxUnit) -> bool:
    """Full-string eId equality. Does not call ``_section_eid_from_unit_eid``."""
    if parent.local_name != "section" or parent.namespace_uri != AKN_NS:
        return False
    if atom.section_eid is None:
        return False
    parent_eid = _unit_eid(parent)
    if parent_eid is None:
        return False
    return parent_eid == atom.section_eid


def _exactly_one_label_shape(stripped: str) -> bool:
    s1 = _SECTION_LABEL_S1.fullmatch(stripped) is not None
    s2 = _SECTION_LABEL_S2.fullmatch(stripped) is not None
    return s1 != s2


def _seal_disposition_row(
    *,
    atom: CoverageAtom,
    relation_id: str,
    disposition: AtomDispositionKind,
    irrelevance_rule_id: str | None,
    residual_id: str | None,
    consumed_span_start: int | None = None,
    consumed_span_end: int | None = None,
) -> AtomDispositionRow:
    return AtomDispositionRow(
        atom_id=atom.atom_id,
        relation_id=relation_id,
        disposition=disposition,
        irrelevance_rule_id=irrelevance_rule_id,
        residual_id=residual_id,
        consumed_span_start=consumed_span_start,
        consumed_span_end=consumed_span_end,
        witness_root=atom_disposition_witness_root_for(
            atom_id=atom.atom_id,
            relation_id=relation_id,
            disposition=disposition,
            irrelevance_rule_id=irrelevance_rule_id,
            residual_id=residual_id,
            consumed_span_start=consumed_span_start,
            consumed_span_end=consumed_span_end,
        ),
    )


def _section_label_observation(
    request: FinlandEnactmentGenesisRequest,
    atom: CoverageAtom,
    text: str,
    occurrences: tuple[TemporalApplicabilityClaimOccurrence, ...],
    index_cache: dict[str, dict[str, FinlandFrozenSyntaxUnit] | None],
) -> FpcpLeafPremiseObservation | None:
    leaf = _judged_leaf(request, atom, text, occurrences, index_cache)
    if leaf is None or leaf.unit.local_name != "num":
        return None
    if not _full_section_role(atom, leaf.parent):
        return None
    if not _exactly_one_label_shape(leaf.stripped):
        return None
    parent_eid = _unit_eid(leaf.parent)
    if parent_eid is None or parent_eid != atom.section_eid:
        return None
    return FpcpLeafPremiseObservation(
        atom_id=atom.atom_id,
        revision_id=atom.revision_id,
        relation_id=TEMPORAL_APPLICABILITY_POPULATION,
        rule_id=FPCP_IRREL_TEMPORAL_SECTION_LABEL_LEAF_V1,
        channel=CoverageChannel.ELEMENT_TEXT,
        parent_unit_id=leaf.parent.unit_id,
        parent_local_name=leaf.parent.local_name,
        parent_source_path=leaf.parent.source_path,
        section_eid=parent_eid,
        section_role=_SECTION_ROLE_NUM_LABEL,
        support_occurrence_id="",
        result=FpcpLeafPremiseResult.MATCH,
    )


def _candidate_atoms(
    atom: CoverageAtom,
    parent: FinlandFrozenSyntaxUnit,
    atoms: tuple[CoverageAtom, ...],
    index: dict[str, FinlandFrozenSyntaxUnit],
) -> tuple[CoverageAtom, ...]:
    prefix = parent.source_path + "/"
    chosen: list[CoverageAtom] = []
    for other in atoms:
        if other.atom_id == atom.atom_id:
            continue
        if other.revision_id != atom.revision_id:
            continue
        if other.section_eid != atom.section_eid:
            continue
        if other.channel is not CoverageChannel.ELEMENT_TEXT:
            continue
        unit = index.get(other.unit_id)
        if unit is None or not unit.source_path.startswith(prefix):
            continue
        chosen.append(other)
    return tuple(chosen)


def _heading_support_occurrence_id(
    request: FinlandEnactmentGenesisRequest,
    atom: CoverageAtom,
    text: str,
    leaf: _JudgedLeaf,
    atoms: tuple[CoverageAtom, ...],
    occurrences: tuple[TemporalApplicabilityClaimOccurrence, ...],
    temporal_41: dict[str, AtomDispositionRow],
    index: dict[str, FinlandFrozenSyntaxUnit],
) -> str | None:
    """HeadingCommencementSupport. None is false. Token equality is not enough."""
    if leaf.unit.local_name != "heading":
        return None
    if not _full_section_role(atom, leaf.parent):
        return None
    if not _heading_table_landed():
        return None
    table = _HEADING_TITLE_TOKEN_TABLE_A2
    if len(table) != 1 or leaf.stripped != table[0]:
        return None
    if _observe_meta_clauses(text):
        return None
    candidates = _candidate_atoms(atom, leaf.parent, atoms, index)
    candidate_ids = {candidate.atom_id for candidate in candidates}
    associated = [
        occ
        for occ in occurrences
        if occ.syntax_witness.revision_id == atom.revision_id
        and occ.syntax_witness.coverage_atom_id in candidate_ids
    ]
    if len(associated) != 1:
        return None
    occ = associated[0]
    if occ.disposition is not OccurrenceDisposition.ADMITTED_FIXED_DATE:
        return None
    if occ.expression_kind not in (
        TemporalExpressionKind.ACT_LEVEL_FIXED_DATE_COMMENCEMENT,
        TemporalExpressionKind.MEMBER_LOCAL_FIXED_DATE_COMMENCEMENT,
    ):
        return None
    if occ.construction_family_id != FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1:
        return None
    if occ.payload.temporal_qualifier != "":
        return None
    content_id = occ.syntax_witness.coverage_atom_id
    content_row = temporal_41.get(content_id)
    if content_row is None:
        return None
    if (
        content_row.disposition
        is not AtomDispositionKind.COMPLETELY_CONSUMED_BY_ADMITTED_PRODUCTIONS
        or content_row.consumed_span_start != occ.syntax_witness.char_span_start
        or content_row.consumed_span_end != occ.syntax_witness.char_span_end
    ):
        return None
    for neighbor in candidates:
        if neighbor.atom_id == content_id:
            continue
        neighbor_unit = index.get(neighbor.unit_id)
        if neighbor_unit is None:
            return None
        if (
            neighbor_unit.local_name != "p"
            or neighbor_unit.namespace_uri != AKN_NS
        ):
            continue
        if _atom_has_occurrence(neighbor, occurrences):
            continue
        neighbor_text = _atom_text(request, neighbor)
        neighbor_row = temporal_41.get(neighbor.atom_id)
        if neighbor_row is None:
            return None
        date_bearing = bool(_observe_meta_clauses(neighbor_text))
        scope_changing = (
            neighbor_row.disposition
            in {
                AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE,
                AtomDispositionKind.RESIDUAL_UNCONSUMED,
                AtomDispositionKind.RESIDUAL_OUTSIDE_PROFILE,
            }
            or neighbor_row.residual_id is not None
        )
        if date_bearing or scope_changing:
            return None
    return occ.occurrence_id


def _heading_observation(
    request: FinlandEnactmentGenesisRequest,
    atom: CoverageAtom,
    text: str,
    *,
    relation_id: str,
    rule_id: str,
    atoms: tuple[CoverageAtom, ...],
    occurrences: tuple[TemporalApplicabilityClaimOccurrence, ...],
    temporal_41: dict[str, AtomDispositionRow],
    index_cache: dict[str, dict[str, FinlandFrozenSyntaxUnit] | None],
) -> FpcpLeafPremiseObservation | None:
    leaf = _judged_leaf(request, atom, text, occurrences, index_cache)
    if leaf is None:
        return None
    index = _revision_unit_index(request, atom.revision_id, index_cache)
    if index is None:
        return None
    support_id = _heading_support_occurrence_id(
        request,
        atom,
        text,
        leaf,
        atoms,
        occurrences,
        temporal_41,
        index,
    )
    if not support_id:
        return None
    parent_eid = _unit_eid(leaf.parent)
    if parent_eid is None or parent_eid != atom.section_eid:
        return None
    return FpcpLeafPremiseObservation(
        atom_id=atom.atom_id,
        revision_id=atom.revision_id,
        relation_id=relation_id,
        rule_id=rule_id,
        channel=CoverageChannel.ELEMENT_TEXT,
        parent_unit_id=leaf.parent.unit_id,
        parent_local_name=leaf.parent.local_name,
        parent_source_path=leaf.parent.source_path,
        section_eid=parent_eid,
        section_role=_SECTION_ROLE_HEADING,
        support_occurrence_id=support_id,
        result=FpcpLeafPremiseResult.MATCH,
    )


def _label_authorizes(obs: FpcpLeafPremiseObservation | None) -> bool:
    return (
        obs is not None
        and obs.result is FpcpLeafPremiseResult.MATCH
        and obs.rule_id == FPCP_IRREL_TEMPORAL_SECTION_LABEL_LEAF_V1
        and obs.relation_id == TEMPORAL_APPLICABILITY_POPULATION
        and obs.section_role == _SECTION_ROLE_NUM_LABEL
        and obs.support_occurrence_id == ""
        and obs.channel is CoverageChannel.ELEMENT_TEXT
        and obs.parent_local_name == "section"
        and obs.section_eid != ""
        and obs.parent_unit_id != ""
    )


def _heading_authorizes(
    obs: FpcpLeafPremiseObservation | None,
    *,
    relation_id: str,
    rule_id: str,
) -> bool:
    return (
        obs is not None
        and obs.result is FpcpLeafPremiseResult.MATCH
        and obs.rule_id == rule_id
        and obs.relation_id == relation_id
        and obs.section_role == _SECTION_ROLE_HEADING
        and obs.support_occurrence_id != ""
        and obs.channel is CoverageChannel.ELEMENT_TEXT
        and obs.parent_local_name == "section"
        and obs.section_eid != ""
        and obs.parent_unit_id != ""
    )


def _is_empty_channel_row(row: AtomDispositionRow) -> bool:
    return (
        row.disposition is AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM
        and row.irrelevance_rule_id == FPCP_IRREL_EMPTY_CHANNEL_V1
    )


def _f9_relation_rows(
    request: FinlandEnactmentGenesisRequest,
    atom: CoverageAtom,
    text: str,
    *,
    temporal: AtomDispositionRow,
    grouping: AtomDispositionRow,
    atoms: tuple[CoverageAtom, ...],
    occurrences: tuple[TemporalApplicabilityClaimOccurrence, ...],
    temporal_41: dict[str, AtomDispositionRow],
    index_cache: dict[str, dict[str, FinlandFrozenSyntaxUnit] | None],
) -> tuple[AtomDispositionRow, AtomDispositionRow]:
    """§8 order on the premises profile. Does not copy a row across relations.

    Empty-channel rows stay. The F8 commencement lemma is not in this profile.
    """
    if _is_empty_channel_row(temporal) and _is_empty_channel_row(grouping):
        return temporal, grouping
    temporal_out = temporal
    grouping_out = grouping
    if _cue_vocabulary_landed():
        label = _section_label_observation(
            request, atom, text, occurrences, index_cache
        )
        if _label_authorizes(label):
            temporal_out = _seal_disposition_row(
                atom=atom,
                relation_id=TEMPORAL_APPLICABILITY_POPULATION,
                disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
                irrelevance_rule_id=FPCP_IRREL_TEMPORAL_SECTION_LABEL_LEAF_V1,
                residual_id=None,
            )
        else:
            heading_temporal = _heading_observation(
                request,
                atom,
                text,
                relation_id=TEMPORAL_APPLICABILITY_POPULATION,
                rule_id=FPCP_IRREL_TEMPORAL_HEADING_TITLE_TOKEN_V1,
                atoms=atoms,
                occurrences=occurrences,
                temporal_41=temporal_41,
                index_cache=index_cache,
            )
            if _heading_authorizes(
                heading_temporal,
                relation_id=TEMPORAL_APPLICABILITY_POPULATION,
                rule_id=FPCP_IRREL_TEMPORAL_HEADING_TITLE_TOKEN_V1,
            ):
                temporal_out = _seal_disposition_row(
                    atom=atom,
                    relation_id=TEMPORAL_APPLICABILITY_POPULATION,
                    disposition=(
                        AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM
                    ),
                    irrelevance_rule_id=(
                        FPCP_IRREL_TEMPORAL_HEADING_TITLE_TOKEN_V1
                    ),
                    residual_id=None,
                )
        hit = _first_cue_hit(atom.atom_id, text)
        if hit is not None:
            grouping_out = _seal_disposition_row(
                atom=atom,
                relation_id=GENESIS_GROUPING_DEPENDENCY_POPULATION,
                disposition=AtomDispositionKind.RESIDUAL_OUTSIDE_PROFILE,
                irrelevance_rule_id=None,
                residual_id=hit.rule_id,
            )
        else:
            heading_grouping = _heading_observation(
                request,
                atom,
                text,
                relation_id=GENESIS_GROUPING_DEPENDENCY_POPULATION,
                rule_id=FPCP_IRREL_GROUPING_HEADING_TITLE_TOKEN_V1,
                atoms=atoms,
                occurrences=occurrences,
                temporal_41=temporal_41,
                index_cache=index_cache,
            )
            if _heading_authorizes(
                heading_grouping,
                relation_id=GENESIS_GROUPING_DEPENDENCY_POPULATION,
                rule_id=FPCP_IRREL_GROUPING_HEADING_TITLE_TOKEN_V1,
            ):
                grouping_out = _seal_disposition_row(
                    atom=atom,
                    relation_id=GENESIS_GROUPING_DEPENDENCY_POPULATION,
                    disposition=(
                        AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM
                    ),
                    irrelevance_rule_id=(
                        FPCP_IRREL_GROUPING_HEADING_TITLE_TOKEN_V1
                    ),
                    residual_id=None,
                )
    return temporal_out, grouping_out


def _apply_f9_premises(
    request: FinlandEnactmentGenesisRequest,
    atoms: tuple[CoverageAtom, ...],
    baseline_rows: tuple[AtomDispositionRow, ...] | list[AtomDispositionRow],
    occurrences: tuple[TemporalApplicabilityClaimOccurrence, ...],
) -> list[AtomDispositionRow]:
    by_atom: dict[str, dict[str, AtomDispositionRow]] = {}
    for row in baseline_rows:
        by_atom.setdefault(row.atom_id, {})[row.relation_id] = row
    temporal_41 = {
        atom_id: rows[TEMPORAL_APPLICABILITY_POPULATION]
        for atom_id, rows in by_atom.items()
        if TEMPORAL_APPLICABILITY_POPULATION in rows
    }
    index_cache: dict[str, dict[str, FinlandFrozenSyntaxUnit] | None] = {}
    rewritten: list[AtomDispositionRow] = []
    for atom in atoms:
        rows = by_atom.get(atom.atom_id, {})
        temporal = rows.get(TEMPORAL_APPLICABILITY_POPULATION)
        grouping = rows.get(GENESIS_GROUPING_DEPENDENCY_POPULATION)
        if temporal is None or grouping is None:
            rewritten.extend(
                row for row in baseline_rows if row.atom_id == atom.atom_id
            )
            continue
        text = _atom_text(request, atom)
        rewritten.extend(
            _f9_relation_rows(
                request,
                atom,
                text,
                temporal=temporal,
                grouping=grouping,
                atoms=atoms,
                occurrences=occurrences,
                temporal_41=temporal_41,
                index_cache=index_cache,
            )
        )
    return rewritten


def _grouping_section_label_patterns_landed() -> bool:
    """The two live classifier lines. A drifted pattern is outside the firing set."""
    s1 = getattr(_SECTION_LABEL_S1, "pattern", None)
    s2 = getattr(_SECTION_LABEL_S2, "pattern", None)
    return (
        s1 == "[1-9][0-9]{0,3} \u00a7"
        and s2 == "[1-9][0-9]{0,3} [a-z] \u00a7"
    )


def _grouping_section_label_observation(
    request: FinlandEnactmentGenesisRequest,
    atom: CoverageAtom,
    text: str,
    occurrences: tuple[TemporalApplicabilityClaimOccurrence, ...],
    index_cache: dict[str, dict[str, FinlandFrozenSyntaxUnit] | None],
) -> FpcpLeafPremiseObservation | None:
    """Recompute the grouping ``<num>`` leaf from the frozen unit.

    Constructed with the grouping relation and this rule id. Does not call
    ``_section_label_observation`` and does not read a temporal disposition.
    """
    if not _grouping_section_label_patterns_landed():
        return None
    if not _cue_vocabulary_landed():
        return None
    if atom.channel is not CoverageChannel.ELEMENT_TEXT:
        return None
    if _atom_has_occurrence(atom, occurrences):
        return None
    clauses = _observe_meta_clauses(text)
    if (
        _named_residual_for_atom(atom=atom, text=text, clauses=clauses)
        is not None
    ):
        return None
    leaf = _judged_leaf(request, atom, text, occurrences, index_cache)
    if leaf is None or leaf.unit.local_name != "num":
        return None
    if not _full_section_role(atom, leaf.parent):
        return None
    if not _exactly_one_label_shape(leaf.stripped):
        return None
    parent_eid = _unit_eid(leaf.parent)
    if (
        parent_eid is None
        or parent_eid == ""
        or atom.section_eid is None
        or parent_eid != atom.section_eid
    ):
        return None
    if leaf.parent.unit_id == "" or atom.revision_id == "" or atom.atom_id == "":
        return None
    return FpcpLeafPremiseObservation(
        atom_id=atom.atom_id,
        revision_id=atom.revision_id,
        relation_id=GENESIS_GROUPING_DEPENDENCY_POPULATION,
        rule_id=FPCP_IRREL_GROUPING_SECTION_LABEL_LEAF_V1,
        channel=CoverageChannel.ELEMENT_TEXT,
        parent_unit_id=leaf.parent.unit_id,
        parent_local_name=leaf.parent.local_name,
        parent_source_path=leaf.parent.source_path,
        section_eid=parent_eid,
        section_role=_SECTION_ROLE_NUM_LABEL,
        support_occurrence_id="",
        result=FpcpLeafPremiseResult.MATCH,
    )


def _grouping_section_label_authorizes(
    obs: FpcpLeafPremiseObservation | None,
    atom: CoverageAtom,
) -> bool:
    """Grouping seal predicate. ``_label_authorizes`` stays the temporal predicate."""
    return (
        obs is not None
        and obs.result is FpcpLeafPremiseResult.MATCH
        and obs.rule_id == FPCP_IRREL_GROUPING_SECTION_LABEL_LEAF_V1
        and obs.relation_id == GENESIS_GROUPING_DEPENDENCY_POPULATION
        and obs.section_role == _SECTION_ROLE_NUM_LABEL
        and obs.support_occurrence_id == ""
        and obs.channel is CoverageChannel.ELEMENT_TEXT
        and obs.parent_local_name == "section"
        and obs.section_eid != ""
        and obs.parent_unit_id != ""
        and obs.revision_id != ""
        and obs.revision_id == atom.revision_id
        and obs.atom_id == atom.atom_id
        and obs.section_eid == atom.section_eid
    )


def _j2_relation_rows(
    request: FinlandEnactmentGenesisRequest,
    atom: CoverageAtom,
    text: str,
    *,
    temporal: AtomDispositionRow,
    grouping: AtomDispositionRow,
    occurrences: tuple[TemporalApplicabilityClaimOccurrence, ...],
    index_cache: dict[str, dict[str, FinlandFrozenSyntaxUnit] | None],
) -> tuple[AtomDispositionRow, AtomDispositionRow]:
    """Profile order for the grouping row. The temporal row is not rewritten.

    Empty channel, then a published cue HIT, then this rule, then the
    baseline grouping row. Cue HIT is decided before the observation:
    ``_judged_leaf`` returns None on HIT, and that None is not branch 4.
    """
    if _is_empty_channel_row(temporal) and _is_empty_channel_row(grouping):
        return temporal, grouping
    if _cue_vocabulary_landed():
        hit = _first_cue_hit(atom.atom_id, text)
        if hit is not None:
            return temporal, _seal_disposition_row(
                atom=atom,
                relation_id=GENESIS_GROUPING_DEPENDENCY_POPULATION,
                disposition=AtomDispositionKind.RESIDUAL_OUTSIDE_PROFILE,
                irrelevance_rule_id=None,
                residual_id=hit.rule_id,
            )
    observation = _grouping_section_label_observation(
        request,
        atom,
        text,
        occurrences,
        index_cache,
    )
    if _grouping_section_label_authorizes(observation, atom):
        return temporal, _seal_disposition_row(
            atom=atom,
            relation_id=GENESIS_GROUPING_DEPENDENCY_POPULATION,
            disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
            irrelevance_rule_id=FPCP_IRREL_GROUPING_SECTION_LABEL_LEAF_V1,
            residual_id=None,
        )
    return temporal, grouping


def _apply_j2_grouping_section_label(
    request: FinlandEnactmentGenesisRequest,
    atoms: tuple[CoverageAtom, ...],
    baseline_rows: tuple[AtomDispositionRow, ...] | list[AtomDispositionRow],
    occurrences: tuple[TemporalApplicabilityClaimOccurrence, ...],
) -> list[AtomDispositionRow]:
    """Third profile overlay. Checker and producer both call this function.

    Does not call ``_apply_f9_premises`` or ``_section_label_observation``.
    """
    by_atom: dict[str, dict[str, AtomDispositionRow]] = {}
    for row in baseline_rows:
        by_atom.setdefault(row.atom_id, {})[row.relation_id] = row
    index_cache: dict[str, dict[str, FinlandFrozenSyntaxUnit] | None] = {}
    rewritten: list[AtomDispositionRow] = []
    for atom in atoms:
        rows = by_atom.get(atom.atom_id, {})
        temporal = rows.get(TEMPORAL_APPLICABILITY_POPULATION)
        grouping = rows.get(GENESIS_GROUPING_DEPENDENCY_POPULATION)
        if temporal is None or grouping is None:
            rewritten.extend(
                row for row in baseline_rows if row.atom_id == atom.atom_id
            )
            continue
        text = _atom_text(request, atom)
        rewritten.extend(
            _j2_relation_rows(
                request,
                atom,
                text,
                temporal=temporal,
                grouping=grouping,
                occurrences=occurrences,
                index_cache=index_cache,
            )
        )
    return rewritten


def _retained_regulated_action_classification(
    *,
    atom: CoverageAtom,
    text: str,
) -> str | None:
    """Store a receiver decision. This module does not recognize the family."""

    decision = receive_regulated_action_condition(
        tail_text=text,
        revision_id=atom.revision_id,
        atom_id=atom.atom_id,
        channel=str(atom.channel),
        relation_id=TEMPORAL_APPLICABILITY_POPULATION,
    )
    if (
        decision.refused
        or decision.grouping_write
        or decision.consumes_atom
        or decision.emits_expiry_instant
        or decision.emits_commencement_instant
        or decision.selects_members
    ):
        return None
    return decision.retained_classification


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
    retained_classification = _retained_regulated_action_classification(
        atom=atom,
        text=text,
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
            retained_classification=retained_classification,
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


def _apply_f9_then_j2_profile_conjunction(
    request: FinlandEnactmentGenesisRequest,
    atoms: tuple[CoverageAtom, ...],
    baseline_rows: tuple[AtomDispositionRow, ...] | list[AtomDispositionRow],
    occurrences: tuple[TemporalApplicabilityClaimOccurrence, ...],
) -> list[AtomDispositionRow]:
    """Caller for the conjunction profile. Not a line inside either overlay.

    Normative order is the baseline rows, then ``_apply_f9_premises``, then
    ``_apply_j2_grouping_section_label``. Reverse order is not this caller.
    Does not read a cut-4 helper and does not add a precedence rule.
    """
    after_f9 = _apply_f9_premises(
        request,
        atoms,
        baseline_rows,
        occurrences,
    )
    return _apply_j2_grouping_section_label(
        request,
        atoms,
        after_f9,
        occurrences,
    )


def _source_bytes_from_request(
    request: FinlandEnactmentGenesisRequest,
) -> bytes | None:
    from lawvm.finland.original_enactment_source_completeness.pins import (
        ORIGINAL_ENACTMENT_DIGEST,
    )

    matches = [
        row.owned_bytes
        for row in request.exact_source_topology.request.owned_byte_rows
        if row.observed_content_digest == ORIGINAL_ENACTMENT_DIGEST
    ]
    if len(matches) != 1:
        return None
    return matches[0]


def _completeness_account_for_span_inputs(
    source_bytes: bytes,
) -> "OriginalEnactmentSourceCompletenessAccount | None":
    from lawvm.finland.original_enactment_source_completeness import (
        OriginalEnactmentCompletenessRequest,
        OriginalEnactmentReadAttempt,
        compute_original_enactment_source_completeness,
    )
    from lawvm.finland.original_enactment_source_completeness.pins import (
        ORIGINAL_ENACTMENT_LOCATOR,
        ORIGINAL_ENACTMENT_WORK_ID,
    )

    computation = compute_original_enactment_source_completeness(
        OriginalEnactmentCompletenessRequest(
            attempts=(
                OriginalEnactmentReadAttempt(
                    replica_id=ORIGINAL_ENACTMENT_LOCATOR,
                    work_id=ORIGINAL_ENACTMENT_WORK_ID,
                    owned_bytes=source_bytes,
                ),
            ),
        )
    )
    return computation.account


def _resolve_span_binding(
    request: FinlandEnactmentGenesisRequest,
    *,
    completeness_account: "OriginalEnactmentSourceCompletenessAccount | None",
    source_bytes: bytes | None,
) -> tuple[InlineSourceSpanBinding, bytes] | None:
    resolved_bytes = source_bytes
    if resolved_bytes is None:
        resolved_bytes = _source_bytes_from_request(request)
    if resolved_bytes is None:
        return None
    account = completeness_account
    if account is None:
        account = _completeness_account_for_span_inputs(resolved_bytes)
    if account is None:
        return None
    binding = bind_inline_source_spans(account)
    if binding is None:
        return None
    return binding, resolved_bytes


def _span_record(
    *,
    atom_id: str,
    relation_id: str,
    start: int,
    end: int,
    role: str,
    grammar_id: str,
    terminal: SpanDispositionTerminal,
    conclusion: str,
    retained_classification: str | None = None,
) -> SpanRelationDispositionRecord:
    blocks = terminal in {
        SpanDispositionTerminal.REMAINING_RESIDUAL,
        SpanDispositionTerminal.REFUSED,
    }
    return SpanRelationDispositionRecord(
        atom_id=atom_id,
        relation_id=relation_id,
        start=start,
        end=end,
        role=role,
        grammar_id=grammar_id,
        terminal=terminal,
        conclusion=conclusion,
        retained_classification=retained_classification,
        blocks_relation=blocks,
    )


def _host_predicate_holds(host_text: str) -> bool:
    if not host_text.rstrip().endswith("("):
        return False
    for index, char in enumerate(host_text):
        if char == "." and (
            index + 1 == len(host_text) or host_text[index + 1].isspace()
        ):
            return False
    return True


def _rewrite_disposition_row(
    row: AtomDispositionRow,
    *,
    disposition: AtomDispositionKind,
    irrelevance_rule_id: str | None,
    residual_id: str | None,
    consumed_span_start: int | None,
    consumed_span_end: int | None,
    retained_classification: str | None,
) -> AtomDispositionRow:
    witness = atom_disposition_witness_root_for(
        atom_id=row.atom_id,
        relation_id=row.relation_id,
        disposition=disposition,
        irrelevance_rule_id=irrelevance_rule_id,
        residual_id=residual_id,
        consumed_span_start=consumed_span_start,
        consumed_span_end=consumed_span_end,
    )
    return AtomDispositionRow(
        atom_id=row.atom_id,
        relation_id=row.relation_id,
        disposition=disposition,
        irrelevance_rule_id=irrelevance_rule_id,
        residual_id=residual_id,
        consumed_span_start=consumed_span_start,
        consumed_span_end=consumed_span_end,
        witness_root=witness,
        retained_classification=retained_classification,
    )


def _recompute_sentence3_supersession(
    *,
    binding: InlineSourceSpanBinding,
    source_bytes: bytes,
    ravc_result: "CheckResult",
) -> SpanSupersessionRecord | None:
    from lawvm.finland.regulated_action_validity import (
        NATIVE_ATOM_ID,
        RETAINED_REGULATED_ACTION_CONDITION,
        SENTENCE_3,
        CalendarBounds,
        CheckStatus,
        TerminalId,
    )
    from lawvm.finland.regulated_action_validity.types import LifecycleClass

    tail = binding.contribution.spans[2].text
    if len(tail) != 332:
        return None
    provenance = ravc_result.provenance
    value = ravc_result.value
    if (
        ravc_result.check_status is not CheckStatus.CHECK_OK
        or ravc_result.terminal_id is not TerminalId.T_RAV_CHECKED
        or provenance is None
        or value is None
        or value.lifecycle_class is not LifecycleClass.REGULATED_ACTION_CONDITION
        or value.temporal_relation.calendar_bounds is not CalendarBounds.ABSENT
    ):
        return None
    consumed = provenance.consumed_spans
    if (
        len(consumed) != 1
        or consumed[0].start != 161
        or consumed[0].end != 303
        or consumed[0].text != SENTENCE_3
    ):
        return None
    clauses = _observe_meta_clauses(tail)
    expiry = [clause for clause in clauses if clause.kind is MetaClauseKind.EXPIRY]
    if len(expiry) != 1 or expiry[0].text != SENTENCE_3:
        return None
    # Unique EXPIRY observation must fall inside the sentence-3 span.
    located = tail.find(expiry[0].text)
    if located != 161 or located + len(expiry[0].text) != 303:
        return None
    if binding.contribution.spans[2].text[161:303] != SENTENCE_3:
        return None
    # Source bytes must rebind; forged wide/stored supersession is ignored.
    if rebind_inline_source_condition(binding, source_bytes) is None:
        return None
    return SpanSupersessionRecord(
        superseded_residual_id=RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1,
        relation_id=TEMPORAL_APPLICABILITY_POPULATION,
        atom_id=NATIVE_ATOM_ID,
        start=161,
        end=303,
        grammar_id=_RAVC_GRAMMAR_ID,
        terminal_id=str(TerminalId.T_RAV_CHECKED),
        retained_classification=RETAINED_REGULATED_ACTION_CONDITION,
    )


def _apply_commencement_grouping_lemma(
    request: FinlandEnactmentGenesisRequest,
    atoms: tuple[CoverageAtom, ...],
    dispositions: list[AtomDispositionRow],
    occurrences: tuple[TemporalApplicabilityClaimOccurrence, ...],
) -> list[AtomDispositionRow]:
    """Seal one grouping row when §8 premises recompute. Temporal unchanged."""

    by_key = {(row.atom_id, row.relation_id): row for row in dispositions}
    rewritten = list(dispositions)
    for atom in atoms:
        if atom.channel is not CoverageChannel.ELEMENT_TEXT:
            continue
        temporal = by_key.get((atom.atom_id, TEMPORAL_APPLICABILITY_POPULATION))
        grouping = by_key.get((atom.atom_id, GENESIS_GROUPING_DEPENDENCY_POPULATION))
        if temporal is None or grouping is None:
            continue
        if (
            temporal.disposition
            is not AtomDispositionKind.COMPLETELY_CONSUMED_BY_ADMITTED_PRODUCTIONS
            or temporal.consumed_span_start is None
            or temporal.consumed_span_end is None
        ):
            continue
        bound = tuple(
            occ
            for occ in occurrences
            if occ.syntax_witness.coverage_atom_id == atom.atom_id
            and occ.disposition is OccurrenceDisposition.ADMITTED_FIXED_DATE
        )
        if len(bound) != 1:
            continue
        occ = bound[0]
        if (
            occ.expression_kind
            is not TemporalExpressionKind.ACT_LEVEL_FIXED_DATE_COMMENCEMENT
            or occ.target_binding.kind is not BindingKind.ACT_WIDE
            or occ.syntax_witness.char_span_start != temporal.consumed_span_start
            or occ.syntax_witness.char_span_end != temporal.consumed_span_end
        ):
            continue
        text = _atom_text(request, atom)
        if not _cues_all_absent(atom.atom_id, text):
            continue
        # Heading token stays on its own rule; lemma refuses the title atom.
        if text.strip() in _HEADING_TITLE_TOKEN_TABLE_A2:
            continue
        sealed = _rewrite_disposition_row(
            grouping,
            disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
            irrelevance_rule_id=FPCP_IRREL_GROUPING_ADMITTED_FIXED_DATE_COMMENCEMENT_V1,
            residual_id=None,
            consumed_span_start=None,
            consumed_span_end=None,
            retained_classification=grouping.retained_classification,
        )
        for index, row in enumerate(rewritten):
            if (
                row.atom_id == atom.atom_id
                and row.relation_id == GENESIS_GROUPING_DEPENDENCY_POPULATION
            ):
                rewritten[index] = sealed
                break
    return rewritten


def _finish_span_dispositions(
    atoms: tuple[CoverageAtom, ...],
    dispositions: list[AtomDispositionRow],
    span_records: list[SpanRelationDispositionRecord],
    *,
    supersession: SpanSupersessionRecord | None,
) -> SpanDispositionOverlayResult:
    """Roll up complete channel walks and explicitly retain unchecked families."""
    atoms_by_id = {atom.atom_id: atom for atom in atoms}
    records_by_key: dict[tuple[str, str], list[SpanRelationDispositionRecord]] = {}
    for record in span_records:
        records_by_key.setdefault((record.atom_id, record.relation_id), []).append(record)
    rewritten: list[AtomDispositionRow] = []
    for row in dispositions:
        if (
            row.relation_id == GENESIS_GROUPING_DEPENDENCY_POPULATION
            and row.disposition is AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM
            and row.irrelevance_rule_id
            == FPCP_IRREL_GROUPING_ADMITTED_FIXED_DATE_COMMENCEMENT_V1
        ):
            # Every exit shares this conclusion carrier, including failed
            # inline-writer/rebind paths. Bounds cover the grouping atom's
            # channel, not an empty marker at the start of that channel.
            span_records.append(
                _span_record(
                    atom_id=row.atom_id,
                    relation_id=row.relation_id,
                    start=0,
                    end=atoms_by_id[row.atom_id].text_length,
                    role="admitted_fixed_date_commencement",
                    grammar_id=FPCP_IRREL_GROUPING_ADMITTED_FIXED_DATE_COMMENCEMENT_V1,
                    terminal=SpanDispositionTerminal.CONSTRUCTION_ACCOUNTED,
                    conclusion="admitted_fixed_date_commencement_grouping_row",
                )
            )
        if row.disposition not in _BLOCKING_ATOM_DISPOSITIONS:
            rewritten.append(row)
            continue
        atom = atoms_by_id[row.atom_id]
        records = records_by_key.get((row.atom_id, row.relation_id), [])
        if not records:
            span_records.append(
                _span_record(
                    atom_id=row.atom_id,
                    relation_id=row.relation_id,
                    start=0,
                    end=atom.text_length,
                    role="remaining_residual",
                    grammar_id="",
                    terminal=SpanDispositionTerminal.REMAINING_RESIDUAL,
                    conclusion="remaining_residual",
                )
            )
            rewritten.append(row)
            continue
        cursor = 0
        complete = True
        for record in sorted(records, key=lambda record: record.start):
            if (
                record.start != cursor
                or record.end <= record.start
                or record.end > atom.text_length
                or record.blocks_relation
                or record.terminal not in {
                    SpanDispositionTerminal.CONSTRUCTION_ACCOUNTED,
                    SpanDispositionTerminal.LAYOUT_ONLY,
                }
            ):
                complete = False
                break
            cursor = record.end
        if complete and cursor == atom.text_length and row.residual_id is None:
            row = _rewrite_disposition_row(
                row,
                disposition=AtomDispositionKind.RELATION_SPAN_ACCOUNTED,
                irrelevance_rule_id=None,
                residual_id=None,
                consumed_span_start=None,
                consumed_span_end=None,
                retained_classification=row.retained_classification,
            )
        rewritten.append(row)
    return SpanDispositionOverlayResult(
        dispositions=rewritten,
        span_records=tuple(span_records),
        supersession=supersession,
    )


def _apply_span_disposition_v1(
    request: FinlandEnactmentGenesisRequest,
    atoms: tuple[CoverageAtom, ...],
    baseline_rows: tuple[AtomDispositionRow, ...] | list[AtomDispositionRow],
    occurrences: tuple[TemporalApplicabilityClaimOccurrence, ...],
    *,
    completeness_account: "OriginalEnactmentSourceCompletenessAccount | None" = None,
    source_bytes: bytes | None = None,
) -> SpanDispositionOverlayResult:
    """Successor overlay after F9 then J2. Does not edit F9/J2 rule bodies.

    Fail-closed when the writer contribution is missing, unchecked, or the
    tail layout disagrees with the §3.3 six-span walk: dispositions stay the
    conjunction overlay and the expiry residual is not dropped.
    """
    from lawvm.finland.regulated_action_validity import (
        ANTECEDENT_PHRASE,
        NATIVE_ATOM_ID,
        NATIVE_ELEMENT_TEXT,
        NATIVE_REVISION_ID,
        NATIVE_SOURCE_SHA256,
        RETAINED_REGULATED_ACTION_CONDITION,
        SENTENCE_1,
        SENTENCE_2,
        SENTENCE_3,
        CalendarBounds,
        CheckStatus,
        TerminalId,
        receive_regulated_action_condition,
    )
    from lawvm.finland.regulated_action_validity.types import (
        AffectedScope,
        LifecycleClass,
        ReferentStatus,
    )

    dispositions = list(baseline_rows)
    resolved = _resolve_span_binding(
        request,
        completeness_account=completeness_account,
        source_bytes=source_bytes,
    )
    if resolved is None:
        return _finish_span_dispositions(
            atoms,
            _apply_commencement_grouping_lemma(
                request, atoms, dispositions, occurrences
            ),
            [],
            supersession=None,
        )
    binding, resolved_bytes = resolved
    host, term, tail_span = binding.contribution.spans
    layout = binding.tail_layout
    if tuple((span.role, span.start, span.end) for span in layout) != (
        _TAIL_LAYOUT_EXPECTED
    ):
        return _finish_span_dispositions(
            atoms,
            _apply_commencement_grouping_lemma(
                request, atoms, dispositions, occurrences
            ),
            [],
            supersession=None,
        )

    host_atom_id = (
        f"{NATIVE_REVISION_ID}|{host.syntax_unit_id}|{CoverageChannel.ELEMENT_TEXT}"
    )
    term_atom_id = (
        f"{NATIVE_REVISION_ID}|{term.syntax_unit_id}|{CoverageChannel.ELEMENT_TEXT}"
    )
    atoms_by_id = {atom.atom_id: atom for atom in atoms}
    channels_rebound = all(
        atom_id in atoms_by_id
        and _atom_text(request, atoms_by_id[atom_id]) == text
        for atom_id, text in (
            (host_atom_id, host.text),
            (term_atom_id, term.text),
            (NATIVE_ATOM_ID, tail_span.text),
        )
    )
    ravc_result = rebind_inline_source_condition(binding, resolved_bytes)
    if not channels_rebound or ravc_result is None:
        return _finish_span_dispositions(
            atoms,
            _apply_commencement_grouping_lemma(
                request, atoms, dispositions, occurrences
            ),
            [],
            supersession=None,
        )
    span_records: list[SpanRelationDispositionRecord] = []

    # §5.1 inline definition join over host + term + continuation.
    host_ok = _host_predicate_holds(host.text)
    continuation = next(
        span for span in layout if span.role == "unconsumed_sentence_1"
    )
    definition_ok = (
        host_ok
        and term.text == NATIVE_ELEMENT_TEXT
        and continuation.text == SENTENCE_1
        and continuation.start == 0
        and continuation.end == 24
        and "tarkoitetaan" not in host.text.casefold()
        and not any(
            clause.kind in {MetaClauseKind.COMMENCEMENT, MetaClauseKind.EXPIRY}
            for clause in (
                *_observe_meta_clauses(host.text),
                *_observe_meta_clauses(term.text),
                *_observe_meta_clauses(continuation.text),
            )
        )
    )
    definition_grouping_ok = definition_ok and all(
        _cues_all_absent(atom_id, text)
        for atom_id, text in (
            (host_atom_id, host.text),
            (term_atom_id, term.text),
            (NATIVE_ATOM_ID, continuation.text),
        )
    )
    for atom_id, role, start, end, text in (
        (host_atom_id, "inline_definition_host", 0, len(host.text), host.text),
        (term_atom_id, "inline_defined_term", 0, len(term.text), term.text),
        (
            NATIVE_ATOM_ID,
            "definition_continuation",
            continuation.start,
            continuation.end,
            continuation.text,
        ),
    ):
        for relation in (
            TEMPORAL_APPLICABILITY_POPULATION,
            GENESIS_GROUPING_DEPENDENCY_POPULATION,
        ):
            accounted = (
                definition_ok if relation == TEMPORAL_APPLICABILITY_POPULATION
                else definition_grouping_ok
            )
            conclusion = "remaining_residual"
            if accounted:
                conclusion = (
                    "no_temporal_occurrence"
                    if relation == TEMPORAL_APPLICABILITY_POPULATION
                    else "no_grouping_edge"
                )
            span_records.append(
                _span_record(
                    atom_id=atom_id,
                    relation_id=relation,
                    start=start,
                    end=end,
                    role=role,
                    grammar_id=_INLINE_DEFINITION_JOIN_GRAMMAR_ID if accounted else "",
                    terminal=(
                        SpanDispositionTerminal.CONSTRUCTION_ACCOUNTED if accounted
                        else SpanDispositionTerminal.REMAINING_RESIDUAL
                    ),
                    conclusion=conclusion,
                )
            )

    # §5.2 plan membership / antecedent on sentence 2.
    plan_span = next(span for span in layout if span.role == "unconsumed_sentence_2")
    plan_ok = False
    if ravc_result is not None and ravc_result.value is not None:
        referent = ravc_result.value.referent
        antecedent = referent.antecedent_span
        plan_ok = (
            plan_span.text == SENTENCE_2
            and plan_span.start == 25
            and plan_span.end == 160
            and ANTECEDENT_PHRASE in plan_span.text
            and antecedent is not None
            and antecedent.text == ANTECEDENT_PHRASE
            and referent.referent_status is ReferentStatus.SOURCE_DESCRIBED
            and referent.instrument_id is None
            and ravc_result.value.temporal_relation.calendar_bounds
            is CalendarBounds.ABSENT
        )
    plan_grouping_ok = plan_ok and _cues_all_absent(NATIVE_ATOM_ID, plan_span.text)
    for relation in (
        TEMPORAL_APPLICABILITY_POPULATION,
        GENESIS_GROUPING_DEPENDENCY_POPULATION,
    ):
        accounted = (
            plan_ok if relation == TEMPORAL_APPLICABILITY_POPULATION
            else plan_grouping_ok
        )
        conclusion = "remaining_residual"
        if accounted:
            conclusion = (
                "no_calendar_bound_source_described_membership"
                if relation == TEMPORAL_APPLICABILITY_POPULATION
                else "no_intra_act_grouping_edge"
            )
        span_records.append(
            _span_record(
                atom_id=NATIVE_ATOM_ID,
                relation_id=relation,
                start=plan_span.start,
                end=plan_span.end,
                role="plan_membership_antecedent",
                grammar_id=_PLAN_MEMBERSHIP_ANTECEDENT_GRAMMAR_ID if accounted else "",
                terminal=(
                    SpanDispositionTerminal.CONSTRUCTION_ACCOUNTED if accounted
                    else SpanDispositionTerminal.REMAINING_RESIDUAL
                ),
                conclusion=conclusion,
            )
        )

    # §5.3 / §6 RAVC sentence-3 conclusions. One parser only.
    s3 = next(span for span in layout if span.role == "consumed_sentence_3")
    temporal_ravc_ok = False
    grouping_ravc_ok = False
    if ravc_result is not None and ravc_result.value is not None:
        temporal_ravc_ok = (
            ravc_result.check_status is CheckStatus.CHECK_OK
            and ravc_result.terminal_id is TerminalId.T_RAV_CHECKED
            and s3.start == 161
            and s3.end == 303
            and s3.text == SENTENCE_3
            and ravc_result.value.lifecycle_class
            is LifecycleClass.REGULATED_ACTION_CONDITION
            and ravc_result.value.temporal_relation.calendar_bounds
            is CalendarBounds.ABSENT
        )
        grouping_ravc_ok = (
            temporal_ravc_ok
            and ravc_result.value.affected_scope
            is AffectedScope.REGULATED_ACTIONS_IN_CLAUSE
            and _cues_all_absent(NATIVE_ATOM_ID, SENTENCE_3)
        )
        # Grouping ReceiveDecision flags alone do not authorize the token;
        # require the same check_ok premises and refuse when grouping receive
        # is refused or incorrectly carries a temporal retention.
        grouping_decision = receive_regulated_action_condition(
            tail_text=tail_span.text,
            revision_id=NATIVE_REVISION_ID,
            atom_id=NATIVE_ATOM_ID,
            channel="element_tail",
            relation_id=GENESIS_GROUPING_DEPENDENCY_POPULATION,
            source_sha256=NATIVE_SOURCE_SHA256,
            source_bytes=resolved_bytes,
        )
        if (
            grouping_decision.refused
            or grouping_decision.retained_classification is not None
            or grouping_decision.grouping_write
            or grouping_decision.selects_members
        ):
            grouping_ravc_ok = False
    if temporal_ravc_ok:
        span_records.append(
            _span_record(
                atom_id=NATIVE_ATOM_ID,
                relation_id=TEMPORAL_APPLICABILITY_POPULATION,
                start=161,
                end=303,
                role="regulated_action_condition",
                grammar_id=_RAVC_GRAMMAR_ID,
                terminal=SpanDispositionTerminal.CONSTRUCTION_ACCOUNTED,
                conclusion="retained_regulated_action_condition",
                retained_classification=RETAINED_REGULATED_ACTION_CONDITION,
            )
        )
    else:
        span_records.append(
            _span_record(
                atom_id=NATIVE_ATOM_ID,
                relation_id=TEMPORAL_APPLICABILITY_POPULATION,
                start=s3.start,
                end=s3.end,
                role="regulated_action_condition",
                grammar_id="",
                terminal=SpanDispositionTerminal.REMAINING_RESIDUAL,
                conclusion="remaining_residual",
            )
        )
    if grouping_ravc_ok:
        span_records.append(
            _span_record(
                atom_id=NATIVE_ATOM_ID,
                relation_id=GENESIS_GROUPING_DEPENDENCY_POPULATION,
                start=161,
                end=303,
                role="regulated_action_condition",
                grammar_id=_RAVC_GRAMMAR_ID,
                terminal=SpanDispositionTerminal.CONSTRUCTION_ACCOUNTED,
                conclusion="no_fragment_member_edge",
            )
        )
    else:
        span_records.append(
            _span_record(
                atom_id=NATIVE_ATOM_ID,
                relation_id=GENESIS_GROUPING_DEPENDENCY_POPULATION,
                start=s3.start,
                end=s3.end,
                role="regulated_action_condition",
                grammar_id="",
                terminal=SpanDispositionTerminal.REMAINING_RESIDUAL,
                conclusion="remaining_residual",
            )
        )

    # §5.4 layout whitespace, including [303, 332) as layout_only both relations.
    for span in layout:
        if span.role != "unconsumed_whitespace":
            continue
        if not span.text.isspace():
            span_records.append(
                _span_record(
                    atom_id=NATIVE_ATOM_ID,
                    relation_id=TEMPORAL_APPLICABILITY_POPULATION,
                    start=span.start,
                    end=span.end,
                    role="layout_whitespace",
                    grammar_id="",
                    terminal=SpanDispositionTerminal.REMAINING_RESIDUAL,
                    conclusion="remaining_residual",
                )
            )
            span_records.append(
                _span_record(
                    atom_id=NATIVE_ATOM_ID,
                    relation_id=GENESIS_GROUPING_DEPENDENCY_POPULATION,
                    start=span.start,
                    end=span.end,
                    role="layout_whitespace",
                    grammar_id="",
                    terminal=SpanDispositionTerminal.REMAINING_RESIDUAL,
                    conclusion="remaining_residual",
                )
            )
            continue
        for relation in (
            TEMPORAL_APPLICABILITY_POPULATION,
            GENESIS_GROUPING_DEPENDENCY_POPULATION,
        ):
            span_records.append(
                _span_record(
                    atom_id=NATIVE_ATOM_ID,
                    relation_id=relation,
                    start=span.start,
                    end=span.end,
                    role="layout_whitespace",
                    grammar_id="",
                    terminal=SpanDispositionTerminal.LAYOUT_ONLY,
                    conclusion="layout_only",
                )
            )

    supersession = None
    if ravc_result is not None:
        supersession = _recompute_sentence3_supersession(
            binding=binding,
            source_bytes=resolved_bytes,
            ravc_result=ravc_result,
        )
    if supersession is not None:
        # Triggering atom only: clear the named residual id; siblings may still
        # block, so the temporal kind becomes residual_unknown_relevance.
        for index, row in enumerate(dispositions):
            if (
                row.atom_id == supersession.atom_id
                and row.relation_id == TEMPORAL_APPLICABILITY_POPULATION
            ):
                dispositions[index] = _rewrite_disposition_row(
                    row,
                    disposition=AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE,
                    irrelevance_rule_id=row.irrelevance_rule_id,
                    residual_id=None,
                    consumed_span_start=row.consumed_span_start,
                    consumed_span_end=row.consumed_span_end,
                    retained_classification=RETAINED_REGULATED_ACTION_CONDITION,
                )
                break

    # §8 commencement lemma after span dispositions.
    dispositions = _apply_commencement_grouping_lemma(
        request, atoms, dispositions, occurrences
    )
    return _finish_span_dispositions(
        atoms,
        dispositions,
        span_records,
        supersession=supersession,
    )


def _conjunction_firing_set_membership(row: AtomDispositionRow) -> bool:
    """Citation gate for the conjunction profile. Not a discharge.

    Empty channel is decided before this gate. Membership lets a firing-set
    citation through to the expected-row comparison. It does not seal.
    """
    rule_id = row.irrelevance_rule_id
    if row.relation_id == TEMPORAL_APPLICABILITY_POPULATION:
        return (
            rule_id == FPCP_IRREL_TEMPORAL_SECTION_LABEL_LEAF_V1
            or rule_id == FPCP_IRREL_TEMPORAL_HEADING_TITLE_TOKEN_V1
        )
    if row.relation_id == GENESIS_GROUPING_DEPENDENCY_POPULATION:
        return (
            rule_id == FPCP_IRREL_GROUPING_HEADING_TITLE_TOKEN_V1
            or rule_id == FPCP_IRREL_GROUPING_SECTION_LABEL_LEAF_V1
        )
    return False


# ---------------------------------------------------------------------------
# Producer
# ---------------------------------------------------------------------------


def produce_fragment_programme_claims(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    *,
    cut2_account_root: str,
    ordered_contribution_keys: tuple[str, ...],
    profile_id: str = FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST,
    completeness_account: "OriginalEnactmentSourceCompletenessAccount | None" = None,
    source_bytes: bytes | None = None,
) -> FragmentProgrammeClaimAccount:
    """Build a WITHHOLD-honest FPCP account for the exact composition subject.

    ``profile_id`` defaults to ``/first``. ``a2_f9_premises_v1``,
    ``a2_j2_grouping_section_label_v1``,
    ``a2_f9_j2_profile_conjunction_v1``,
    ``j3_checked_account_ready_v1``, and ``span_disposition_v1`` are
    explicit opt-in profiles. Any other id is stored as ``/first``. The
    conjunction, J3, and span profiles call F9 then J2. The span profile
    then applies span dispositions and the commencement lemma. None of
    those is the ``else`` branch.
    """
    atoms = reconstruct_coverage_atoms(request)
    occurrences: list[TemporalApplicabilityClaimOccurrence] = []
    dispositions: list[AtomDispositionRow] = []
    residuals: list[NamedResidualRow] = []
    span_records: tuple[SpanRelationDispositionRecord, ...] = ()
    span_supersession: SpanSupersessionRecord | None = None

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

    if profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_F9_PREMISES:
        dispositions = _apply_f9_premises(
            request,
            atoms,
            dispositions,
            tuple(occurrences),
        )
        active_profile = FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_F9_PREMISES
    elif (
        profile_id
        == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_J2_GROUPING_SECTION_LABEL
    ):
        dispositions = _apply_j2_grouping_section_label(
            request,
            atoms,
            dispositions,
            tuple(occurrences),
        )
        active_profile = (
            FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_J2_GROUPING_SECTION_LABEL
        )
    elif (
        profile_id
        == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_F9_J2_PROFILE_CONJUNCTION
    ):
        dispositions = _apply_f9_then_j2_profile_conjunction(
            request,
            atoms,
            dispositions,
            tuple(occurrences),
        )
        active_profile = (
            FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_F9_J2_PROFILE_CONJUNCTION
        )
    elif (
        profile_id
        == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY
    ):
        dispositions = _apply_f9_then_j2_profile_conjunction(
            request,
            atoms,
            dispositions,
            tuple(occurrences),
        )
        active_profile = (
            FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY
        )
    elif (
        profile_id
        == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_DISPOSITION
    ):
        after_overlays = _apply_f9_then_j2_profile_conjunction(
            request,
            atoms,
            dispositions,
            tuple(occurrences),
        )
        span_overlay = _apply_span_disposition_v1(
            request,
            atoms,
            after_overlays,
            tuple(occurrences),
            completeness_account=completeness_account,
            source_bytes=source_bytes,
        )
        dispositions = span_overlay.dispositions
        span_records = span_overlay.span_records
        span_supersession = span_overlay.supersession
        active_profile = FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_DISPOSITION
    else:
        active_profile = FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST

    # Supersede only the checked atom/relation occurrence, before family-id
    # deduplication. Another atom's obligation must keep that family present.
    residual_by_id: dict[str, NamedResidualRow] = {}
    for row in residuals:
        if (
            span_supersession is not None
            and row.atom_id == span_supersession.atom_id
            and row.relation_id == span_supersession.relation_id
            and row.residual_id == span_supersession.superseded_residual_id
        ):
            continue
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
        profile_id=active_profile,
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
        span_disposition_records=span_records,
        span_supersession=span_supersession,
    )
    return FragmentProgrammeClaimAccount(
        profile_id=active_profile,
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
        span_disposition_records=span_records,
        span_supersession=span_supersession,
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
    completeness_account: "OriginalEnactmentSourceCompletenessAccount | None" = None,
    source_bytes: bytes | None = None,
) -> tuple[FpcpCheckViolation, ...]:
    """Re-derive horizon/atoms/payloads/bindings/certs; refuse forgeries."""
    violations: list[FpcpCheckViolation] = []

    if account.profile_id not in (
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_F9_PREMISES,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_J2_GROUPING_SECTION_LABEL,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_F9_J2_PROFILE_CONJUNCTION,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_DISPOSITION,
    ):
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
    recomputed_span_supersession: SpanSupersessionRecord | None = None
    baseline_rows: list[AtomDispositionRow] = []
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
        baseline_rows.extend(rows)
    if (
        account.profile_id
        == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_F9_PREMISES
    ):
        baseline_rows = _apply_f9_premises(
            request,
            expected_atoms,
            baseline_rows,
            tuple(readmitted.values()),
        )
    elif (
        account.profile_id
        == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_J2_GROUPING_SECTION_LABEL
    ):
        baseline_rows = _apply_j2_grouping_section_label(
            request,
            expected_atoms,
            baseline_rows,
            tuple(readmitted.values()),
        )
    elif (
        account.profile_id
        == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_F9_J2_PROFILE_CONJUNCTION
    ):
        baseline_rows = _apply_f9_then_j2_profile_conjunction(
            request,
            expected_atoms,
            baseline_rows,
            tuple(readmitted.values()),
        )
    elif (
        account.profile_id
        == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY
    ):
        baseline_rows = _apply_f9_then_j2_profile_conjunction(
            request,
            expected_atoms,
            baseline_rows,
            tuple(readmitted.values()),
        )
    elif (
        account.profile_id
        == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_DISPOSITION
    ):
        after_overlays = _apply_f9_then_j2_profile_conjunction(
            request,
            expected_atoms,
            baseline_rows,
            tuple(readmitted.values()),
        )
        span_overlay = _apply_span_disposition_v1(
            request,
            expected_atoms,
            after_overlays,
            tuple(readmitted.values()),
            completeness_account=completeness_account,
            source_bytes=source_bytes,
        )
        baseline_rows = span_overlay.dispositions
        recomputed_span_supersession = span_overlay.supersession
        if account.span_disposition_records != span_overlay.span_records:
            violations.append(FpcpCheckViolation.ATOM_TOTALITY)
        if account.span_supersession != span_overlay.supersession:
            violations.append(FpcpCheckViolation.ATOM_TOTALITY)
    expected_dispositions: dict[tuple[str, str], AtomDispositionRow] = {}
    for row in baseline_rows:
        expected_dispositions[(row.atom_id, row.relation_id)] = row

    f9_profile = (
        account.profile_id
        == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_F9_PREMISES
    )
    j2_profile = (
        account.profile_id
        == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_J2_GROUPING_SECTION_LABEL
    )
    conjunction_profile = (
        account.profile_id
        == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_F9_J2_PROFILE_CONJUNCTION
    )
    successor_profile = (
        account.profile_id
        == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY
    )
    span_profile = (
        account.profile_id
        == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_DISPOSITION
    )
    for row in account.atom_dispositions:
        expected_row = expected_dispositions.get((row.atom_id, row.relation_id))
        # H-KIND-OLD: relation_span_accounted is successor-only.
        if (
            row.disposition is AtomDispositionKind.RELATION_SPAN_ACCOUNTED
            and not span_profile
        ):
            violations.append(FpcpCheckViolation.ATOM_TOTALITY)
            continue
        claimed_irrel = (
            row.disposition is AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM
        )
        if claimed_irrel:
            text = atom_text_by_id.get(row.atom_id)
            if row.irrelevance_rule_id == FPCP_IRREL_EMPTY_CHANNEL_V1:
                # §3.3.4 premises: empty-channel ⇒ stripped reconstructed text
                # is empty. Refuse invented emptiness on nonempty atoms.
                if text is None or text.strip():
                    violations.append(FpcpCheckViolation.IRRELEVANCE_LEMMA)
            elif (
                f9_profile and row.irrelevance_rule_id in _F9_PREMISE_RULE_IDS
            ):
                # Membership is not authority. The expected-row comparison
                # below refuses a citation the recomputation does not reproduce.
                pass
            elif (
                j2_profile
                and row.relation_id == GENESIS_GROUPING_DEPENDENCY_POPULATION
                and row.irrelevance_rule_id
                == FPCP_IRREL_GROUPING_SECTION_LABEL_LEAF_V1
            ):
                # Grouping row only. Expected-row comparison refuses a
                # citation this overlay does not recompute.
                pass
            elif (
                conjunction_profile
                and _conjunction_firing_set_membership(row)
            ):
                # Membership is not authority. The expected-row comparison
                # below refuses a citation the composition does not reproduce.
                pass
            elif (
                successor_profile
                and _conjunction_firing_set_membership(row)
            ):
                # Same firing set. Not a second copy of the membership function.
                pass
            elif (
                span_profile
                and _conjunction_firing_set_membership(row)
            ):
                # Span profile inherits the F9/J2 firing set from the overlays.
                pass
            elif (
                span_profile
                and row.relation_id == GENESIS_GROUPING_DEPENDENCY_POPULATION
                and row.irrelevance_rule_id
                == FPCP_IRREL_GROUPING_ADMITTED_FIXED_DATE_COMMENCEMENT_V1
            ):
                # Lemma citation. Expected-row comparison is authority.
                pass
            else:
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
            or row.retained_classification
            != expected_row.retained_classification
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
            # A matching stored record confirms only this recomputed exact
            # occurrence. Foreign atoms with the same family id still count.
            if (
                recomputed_span_supersession is not None
                and account.span_supersession == recomputed_span_supersession
                and named.atom_id == recomputed_span_supersession.atom_id
                and named.relation_id == recomputed_span_supersession.relation_id
                and named.residual_id
                == recomputed_span_supersession.superseded_residual_id
            ):
                continue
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
        span_disposition_records=account.span_disposition_records,
        span_supersession=account.span_supersession,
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


_BLOCKING_ATOM_DISPOSITIONS: frozenset[AtomDispositionKind] = frozenset(
    {
        AtomDispositionKind.RESIDUAL_UNCONSUMED,
        AtomDispositionKind.RESIDUAL_OUTSIDE_PROFILE,
        AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE,
    }
)


def _blocking_disposition_count(
    account: FragmentProgrammeClaimAccount,
    relation_id: str,
) -> int:
    return sum(
        1
        for row in account.atom_dispositions
        if row.relation_id == relation_id
        and row.disposition in _BLOCKING_ATOM_DISPOSITIONS
    )


def _act_wide_admitted_evidence_roots(
    account: FragmentProgrammeClaimAccount,
) -> tuple[str, ...]:
    return tuple(
        occ.occurrence_evidence_root
        for occ in account.temporal_occurrences
        if occ.target_binding.kind is BindingKind.ACT_WIDE
        and occ.disposition is OccurrenceDisposition.ADMITTED_FIXED_DATE
    )


def _ordered_roots_include(need: tuple[str, ...], have: tuple[str, ...]) -> bool:
    index = 0
    for root in have:
        if index < len(need) and root == need[index]:
            index += 1
    return index == len(need)


def _retained_summary_law(
    account: FragmentProgrammeClaimAccount,
    ordered_contribution_keys: tuple[str, ...],
) -> bool:
    """One retained bundle per contribution key, in that order."""
    if len(account.member_bundles) != len(ordered_contribution_keys):
        return False
    admitted_roots = {
        occ.occurrence_evidence_root
        for occ in account.temporal_occurrences
        if occ.disposition is OccurrenceDisposition.ADMITTED_FIXED_DATE
    }
    for key, bundle in zip(
        ordered_contribution_keys,
        account.member_bundles,
        strict=True,
    ):
        # Cut-4 member ids are fragment_member:{key}. The projection uses
        # the bundle id, so the two strings are the same row.
        if (
            bundle.contribution_key != key
            or bundle.member_id != f"fragment_member:{key}"
        ):
            return False
        if (
            bundle.composition_result
            is not MemberCompositionResult.SINGLE_ADMITTED_APPLICABLE
            or bundle.summary_claim_kind is not SummaryClaimKind.SOURCE_CLAIM_RETAINED
            or bundle.summary_evidence_root is None
            or not bundle.bound_occurrence_evidence_roots
        ):
            return False
        if not set(bundle.bound_occurrence_evidence_roots).issubset(admitted_roots):
            return False
        expected = member_summary_evidence_root_for(
            member_id=bundle.member_id,
            bound_occurrence_evidence_roots=bundle.bound_occurrence_evidence_roots,
            composition_result=MemberCompositionResult.SINGLE_ADMITTED_APPLICABLE,
            summary_claim_kind=SummaryClaimKind.SOURCE_CLAIM_RETAINED,
        )
        if bundle.summary_evidence_root != expected:
            return False
    return True


def _attachment_law(account: FragmentProgrammeClaimAccount) -> bool:
    act_wide = _act_wide_admitted_evidence_roots(account)
    attachment = account.act_level_attachment
    if attachment is None or not act_wide:
        return False
    if attachment.attached_occurrence_evidence_roots != act_wide:
        return False
    expected = attachment_evidence_root_for(
        attached_occurrence_evidence_roots=act_wide
    )
    if attachment.attachment_evidence_root != expected:
        return False
    return all(
        _ordered_roots_include(act_wide, bundle.bound_occurrence_evidence_roots)
        for bundle in account.member_bundles
    )


def _grouping_empty_coverage_law(account: FragmentProgrammeClaimAccount) -> bool:
    grouping = account.grouping
    coverage = grouping.empty_coverage
    if (
        grouping.disposition is not GroupingArmDisposition.EVIDENCED_EMPTY_NA
        or grouping.edges != ()
        or grouping.atomic_groups != ()
        or coverage is None
        or grouping.grouping_evidence_root is None
        or grouping.grouping_evidence_root != coverage.coverage_root
    ):
        return False
    expected = empty_claim_coverage_root_for(
        relation_id=GENESIS_GROUPING_DEPENDENCY_POPULATION,
        empty_na_proposition_id=FPCP_EMPTY_NA_EQUIVALENCE_V1,
        coverage_account_root=account.coverage_account_root,
        relevant_claim_count=0,
        blocking_unknown_count=0,
    )
    return (
        coverage.coverage_root == expected
        and _blocking_disposition_count(
            account, GENESIS_GROUPING_DEPENDENCY_POPULATION
        )
        == 0
    )


def _recomputed_account_root(account: FragmentProgrammeClaimAccount) -> str:
    return fragment_programme_claim_account_root_for(
        profile_id=account.profile_id,
        work_id=account.work_id,
        bound_bss_claim_root=account.bound_bss_claim_root,
        bound_bss_source_set_root=account.bound_bss_source_set_root,
        int_p_bank_root=account.int_p_bank_root,
        cut2_account_root=account.cut2_account_root,
        ordered_contribution_keys=account.ordered_contribution_keys,
        occurrence_evidence_roots=tuple(
            occ.occurrence_evidence_root for occ in account.temporal_occurrences
        ),
        member_summary_roots=tuple(
            bundle.summary_evidence_root for bundle in account.member_bundles
        ),
        attachment_evidence_root=(
            None
            if account.act_level_attachment is None
            else account.act_level_attachment.attachment_evidence_root
        ),
        grouping_disposition=account.grouping.disposition,
        grouping_evidence_root=account.grouping.grouping_evidence_root,
        residual_roots=tuple(
            row.residual_root for row in account.named_residuals
        ),
        coverage_account_root=account.coverage_account_root,
        empty_coverage_roots=tuple(
            cert.coverage_root for cert in account.empty_coverages
        ),
        outcome=account.outcome,
        span_disposition_records=account.span_disposition_records,
        span_supersession=account.span_supersession,
    )


def shared_exact_checked_account_ready(
    account: FragmentProgrammeClaimAccount | None,
    violations: tuple[FpcpCheckViolation, ...],
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    *,
    cut2_account_root: str,
    ordered_contribution_keys: tuple[str, ...],
) -> bool:
    """Shared exact checked-account predicate. False unless every conjunct holds.

    Both cut-4 helpers consult this function on the successor opt-in. An
    absent, foreign, stale, contradictory, or blocking subject is false for
    both. There is no arm-local true. A stored bool is not this predicate.
    """
    if account is None or violations:
        return False
    if (
        account.profile_id
        != FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY
        or account.work_id != request.work_id
        or account.bound_bss_claim_root != request.bound_bss_claim_root
        or account.bound_bss_source_set_root != request.bound_bss_source_set_root
        or account.int_p_bank_root
        != genesis.bounded_plain_section_content_bank.bank_root
        or account.cut2_account_root != cut2_account_root
        or account.ordered_contribution_keys != ordered_contribution_keys
        or account.account_root != _recomputed_account_root(account)
        or account.outcome is not FragmentProgrammeClaimOutcome.PRODUCED
        or account.named_residuals != ()
        or not account.member_bundles
        or not account.temporal_occurrences
        or _blocking_disposition_count(account, TEMPORAL_APPLICABILITY_POPULATION)
        != 0
        or _blocking_disposition_count(
            account, GENESIS_GROUPING_DEPENDENCY_POPULATION
        )
        != 0
        or not _retained_summary_law(account, ordered_contribution_keys)
        or not _attachment_law(account)
        or not _grouping_empty_coverage_law(account)
    ):
        return False
    return True


def compute_fragment_programme_claims(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    *,
    cut2_account_root: str,
    ordered_contribution_keys: tuple[str, ...],
    profile_id: str = FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST,
    completeness_account: "OriginalEnactmentSourceCompletenessAccount | None" = None,
    source_bytes: bytes | None = None,
) -> FragmentProgrammeClaimComputation:
    """Produce + independently check; may mark CONTRADICTED on check failure.

    ``profile_id`` defaults to ``/first``. Callers that omit it store that id.
    """
    account = produce_fragment_programme_claims(
        request,
        genesis,
        cut2_account_root=cut2_account_root,
        ordered_contribution_keys=ordered_contribution_keys,
        profile_id=profile_id,
        completeness_account=completeness_account,
        source_bytes=source_bytes,
    )
    violations = check_fragment_programme_claims(
        request,
        genesis,
        account,
        cut2_account_root=cut2_account_root,
        ordered_contribution_keys=ordered_contribution_keys,
        completeness_account=completeness_account,
        source_bytes=source_bytes,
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
                span_disposition_records=account.span_disposition_records,
                span_supersession=account.span_supersession,
            ),
            outcome=outcome,
            span_disposition_records=account.span_disposition_records,
            span_supersession=account.span_supersession,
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
        profile_id=account.profile_id,
        account=account,
        checker_subject_root=subject,
        check_result_root=result_root,
        check_violations=violations,
    )
