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

from dataclasses import dataclass, replace
from collections.abc import Callable
from datetime import date
import hashlib
import json
from enum import StrEnum
from typing import TYPE_CHECKING, Literal, Protocol, TypedDict, TypeIs, cast

from lawvm.core.preparatory_reference import PreparatoryReference, PreparatoryReferenceConfidence
from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.core.semantic_types import MetaClauseKind
from lawvm.finland.enactment_genesis import furniture_source_construction as furniture_source
from lawvm.finland.enactment_genesis.account import (
    FinlandEnactmentGenesisComputation,
)
from lawvm.finland.enactment_genesis.plain_section_content_syntax import (
    index_syntax_units,
)
from lawvm.finland.enactment_genesis.request import (
    FinlandEnactmentGenesisRequest,
    FinlandRevisionSyntaxBinding,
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
from lawvm.finland.references.eu_reference import (
    DIALECT_CROSS_REF,
    DIALECT_PREPARATORY,
    recognize_celex,
    recognize_eu_acts,
    recognize_oj_refs,
)
from lawvm.finland.references.preparatory_reference_extractor import (
    PreparatoryRefRecognizer,
    PreparatoryReferenceKind,
)
from lawvm.finland.johtolause.surface_model import (
    MetaClauseScope,
    MetaClauseTemporalShape,
    SurfaceMetaClause,
)
from lawvm.finland.regulated_action_validity import (
    receive_regulated_action_condition,
)
from lawvm.finland.enactment_genesis.furniture_source_construction import (
    DocumentaryCheckResult,
    FurnitureDocumentaryEvidence,
    _admits_original_source,
    check_furniture_documentary_evidence,
    furniture_documentary_species_holds,
    propose_furniture_documentary_evidence,
    FURNITURE_FAMILY_ID,
    FURNITURE_RETAINED_IDS,
    FurnitureRelation,
    furniture_relation_in_units,
)
from lawvm.finland.enactment_genesis.reusable_documentary_slots import (
    ReusableDocumentIdentityEvidence,
    ReusableSigningIssuanceEvidence,
    check_reusable_documentary_evidence_in_units,
    propose_reusable_documentary_evidence_in_units,
    reusable_documentary_evidence_species_holds,
)
from lawvm.finland.enactment_genesis.operative_source_construction import (
    OPERATIVE_FAMILY_ID,
    OPERATIVE_RETAINED_IDS,
    OperativeRelations,
    operative_relations_in_units,
)
from lawvm.substrate.roots import leaf_hash

if TYPE_CHECKING:
    from lawvm.finland.enactment_genesis.body_fragment_composition import (
        FragmentCandidateAssignmentRow, FragmentElaborationComputation,
    )
    from lawvm.finland.enactment_genesis.original_source_scope import (
        OriginalSourceScopeComputation,
    )
    from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
        WholeWorkOriginalConsumption, _OriginalBodyInputs,
    )
    from lawvm.finland.original_enactment_source_completeness import (
        InlinePreservedParagraphContribution,
        ExclusionListContribution,
        OriginalEnactmentSourceCompletenessAccount,
    )
    from lawvm.finland.regulated_action_validity.types import CheckResult, TextSpan

# ---------------------------------------------------------------------------
# Profile / family / rule constants
# ---------------------------------------------------------------------------

FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1 = "fi_fragment_programme_claim_population_v1"
FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST = "fi_fragment_programme_claim_population_v1/first"
# Premises profile for the three A2-F9 rules. Not /first and not
# a2_horizon_grouping_v1. Citation of those rules on /first refuses.
FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_F9_PREMISES = "fi_fragment_programme_claim_population_v1/a2_f9_premises_v1"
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
FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_PLAIN_SECTION_SOURCE_SCOPE = (
    "fi_fragment_programme_claim_population_v1/plain_section_source_scope_v1"
)
FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_PLAIN_SECTION_RICH_SOURCE_SCOPE = (
    "fi_fragment_programme_claim_population_v1/plain_section_rich_source_scope_v1"
)
FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_EVIDENCE = (
    "fi_fragment_programme_claim_population_v1/span_table_evidence_v1"
)
FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_PAYMENT_LIST_EVIDENCE = (
    "fi_fragment_programme_claim_population_v1/span_payment_list_evidence_v1"
)
# Combined table+list successor. Not /first, not F9, not J2, not the
# conjunction id, not j3_checked_account_ready_v1, not span_disposition_v1,
# and not either one-family evidence profile. Full-string equality is the
# only authorizing comparison. Not added to the J3 readiness profile conjunct.
# The first profile allowed to populate both extension tuples nonempty.
FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_EVIDENCE = (
    "fi_fragment_programme_claim_population_v1/span_table_list_evidence_v1"
)
# Construction-gap successor of the combined profile. Not a J3 readiness id.
# Full-string equality is the only authorizing comparison. Carries the same
# extension tuples as combined. Does not discharge heading rows.
FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_HEADING_CONSTRUCTION = (
    "fi_fragment_programme_claim_population_v1/span_table_list_heading_construction_v1"
)
FPCP_HEADING_CONTEXTUAL_CONSTRUCTION_GAP_V1 = "fpcp_heading_contextual_construction_gap_v1"
# Population binding for original 2023/127 sec_1–sec_8 headings. Exact text
# is required. A prefix, a suffix, or the same text on another section does
# not match and is not an irrelevance proof.
_HEADING_CONSTRUCTION_PINS: tuple[tuple[str, str], ...] = (
    ("sec_1", "Soveltamisala"),
    ("sec_2", "Korvausalueet"),
    ("sec_3", "Luonnonhaittakorvauksen myöntämisen yleiset edellytykset"),
    ("sec_4", "Luonnonhaittakorvauksen maksamisen yleiset edellytykset"),
    ("sec_5", "Luonnonhaittakorvauksen maksamisen rajoitukset"),
    ("sec_6", "Luonnonhaittakorvauksen määrä"),
    ("sec_7", "Maatilan koon vaikutus luonnonhaittakorvauksen määrään"),
    ("sec_8", "Euroopan komission päätöksen huomioon ottaminen"),
)
# Topic-relation successor of the gap profile. Not a J3 readiness id.
# Discharges only an exact pin row the gap profile already marked.
FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_HEADING_TOPIC_RELATION = (
    "fi_fragment_programme_claim_population_v1/span_table_list_heading_topic_relation_v1"
)
FPCP_HEADING_TOPIC_NO_TG_RELATION_V1 = "fpcp_heading_topic_no_tg_relation_v1"
_HEADING_TOPIC_IDS: dict[str, str] = {
    "sec_1": "heading_topic_scope_v1",
    "sec_2": "heading_topic_areas_v1",
    "sec_3": "heading_topic_granting_conditions_v1",
    "sec_4": "heading_topic_payment_conditions_v1",
    "sec_5": "heading_topic_payment_restrictions_v1",
    "sec_6": "heading_topic_amount_v1",
    "sec_7": "heading_topic_farm_size_v1",
    "sec_8": "heading_topic_commission_decision_v1",
}
# Signatory-identity successor of the topic profile. Not a J3 readiness id.
# Discharges only an exact role/person leaf the topic profile left blocking.
FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SIGNATORY_IDENTITY = (
    "fi_fragment_programme_claim_population_v1/span_table_list_signatory_identity_v1"
)
FPCP_SIGNATORY_IDENTITY_NO_TG_RELATION_V1 = "fpcp_signatory_identity_no_tg_relation_v1"
_SIGNATORY_PLACE_DATE_UNIT = "u://0/3/1/1/0/0"
_SIGNATORY_PLACE_DATE_TEXT = "Helsingissä 26.1.2023"
# unit id, local name, full leaf text, retained identity id
_SIGNATORY_IDENTITY_PINS: tuple[tuple[str, str, str, str], ...] = (
    (
        "u://0/3/1/1/0/1/0/0",
        "role",
        "Maa- ja metsätalousministeri",
        "signatory_role_agriculture_minister_v1",
    ),
    (
        "u://0/3/1/1/0/1/0/1",
        "person",
        "Antti Kurvinen",
        "signatory_person_antti_kurvinen_v1",
    ),
    (
        "u://0/3/1/1/0/1/1/0",
        "role",
        "Neuvotteleva virkamies",
        "signatory_role_negotiating_official_v1",
    ),
    (
        "u://0/3/1/1/0/1/1/1",
        "person",
        "Suvi Ruuska",
        "signatory_person_suvi_ruuska_v1",
    ),
)
# Work-title successor of the signatory profile. Not a J3 readiness id.
# Discharges only the one preface docTitle the signatory profile left blocking.
FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_WORK_TITLE = (
    "fi_fragment_programme_claim_population_v1/span_table_list_work_title_v1"
)
FPCP_WORK_TITLE_NO_TG_RELATION_V1 = "fpcp_work_title_no_tg_relation_v1"
_WORK_TITLE_UNIT = "u://0/1/0/1"
_WORK_TITLE_TEXT = "Valtioneuvoston asetus luonnonhaittakorvauksesta"
_WORK_TITLE_RETAINED = "work_title_natural_handicap_decree_v1"
_WORK_TITLE_NUMBER_UNIT = "u://0/1/0/0"
_WORK_TITLE_NUMBER_TEXT = "127/2023"
_WORK_TITLE_PREFACE_UNIT = "u://0/1"
# Preliminary-citation successor of the work-title profile. Not a J3 readiness id.
# Discharges only the one preliminaryWork citation the work-title profile left blocking.
FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_PRELIMINARY_CITATION = (
    "fi_fragment_programme_claim_population_v1/span_table_list_preliminary_citation_v1"
)
FPCP_PRELIMINARY_CITATION_NO_TG_RELATION_V1 = "fpcp_preliminary_citation_no_tg_relation_v1"
_PRELIMINARY_CITATION_UNIT = "u://0/3/1/0/0/0"
_PRELIMINARY_CITATION_TEXT = (
    "Euroopan parlamentin ja neuvoston asetus (EU) 2021/2115 (32021R2115) EUVL L 435, 6.12.2021, s. 1"
)
_PRELIMINARY_CITATION_RETAINED = "preliminary_work_citation_eu_2021_2115_v1"
_PRELIMINARY_CITATION_HEAD = "Euroopan parlamentin ja neuvoston asetus "
# Source-construction successor of the preliminary-citation profile.
# Not a J3 readiness id. One profile admits checked source-construction
# evidence: furniture, then the operative domain conditions on §§2–4 and §8.
# Each family keeps its own rule and retained id. Readiness stays the J3 id.
FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION = (
    "fi_fragment_programme_claim_population_v1/span_table_list_source_construction_v1"
)
# Exact-source successor: the canonical RAVC clause can be retained under the
# request's own revision coordinates. No span, residual or readiness promotion.
FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V2 = (
    "fi_fragment_programme_claim_population_v1/span_table_list_source_construction_v2"
)
FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V3 = (
    "fi_fragment_programme_claim_population_v1/span_table_list_source_construction_v3"
)
FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4 = (
    "fi_fragment_programme_claim_population_v1/span_table_list_source_construction_v4"
)
FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V5 = (
    "fi_fragment_programme_claim_population_v1/span_table_list_source_construction_v5"
)
FPCP_ORIGINAL_BODY_EMPTY_NA_V1 = "fpcp_original_body_member_empty_na_v1"


FI_FRAGMENT_COMMENCEMENT_SURFACE_OBSERVATION_V1 = "fi_fragment_commencement_surface_observation_v1"
FPCP_IRREL_EMPTY_CHANNEL_V1 = "fpcp_irrel_empty_channel_v1"
FPCP_IRREL_TEMPORAL_SECTION_LABEL_LEAF_V1 = "fpcp_irrel_temporal_section_label_leaf_v1"
FPCP_IRREL_TEMPORAL_HEADING_TITLE_TOKEN_V1 = "fpcp_irrel_temporal_heading_title_token_v1"
FPCP_IRREL_GROUPING_HEADING_TITLE_TOKEN_V1 = "fpcp_irrel_grouping_heading_title_token_v1"
FPCP_IRREL_GROUPING_SECTION_LABEL_LEAF_V1 = "fpcp_irrel_grouping_section_label_leaf_v1"
# Specified commencement/grouping lemma. Admitted only on the span-
# disposition successor, grouping relation only, when §8 premises recompute.
FPCP_IRREL_GROUPING_ADMITTED_FIXED_DATE_COMMENCEMENT_V1 = "fpcp_irrel_grouping_admitted_fixed_date_commencement_v1"
FPCP_IRREL_DOCUMENT_IDENTITY_V1 = "fpcp_irrel_document_identity_v1"
FPCP_IRREL_SIGNING_ISSUANCE_V1 = "fpcp_irrel_signing_issuance_v1"
FPCP_IRREL_CONCLUSIONS_FRAME_V1 = "fpcp_irrel_conclusions_frame_v1"
FPCP_IRREL_PLAIN_BODY_NO_META_CLAUSE_V1 = (
    "fpcp_irrel_plain_body_no_meta_clause_v1"
)
FPCP_IRREL_PLAIN_BODY_NO_GROUPING_CUE_V1 = (
    "fpcp_irrel_plain_body_no_grouping_cue_v1"
)
FPCP_IRREL_PREAMBLE_NO_META_CLAUSE_V1 = "fpcp_irrel_preamble_no_meta_clause_v1"
FPCP_IRREL_SECTION_HEADING_NO_CLAIM_V1 = (
    "fpcp_irrel_section_heading_no_claim_v1"
)
FPCP_IRREL_PARAGRAPH_NUM_MARKER_V1 = "fpcp_irrel_paragraph_num_marker_v1"
FPCP_IRREL_SCOPE_ONLY_APPLICABILITY_V1 = (
    "fpcp_irrel_scope_only_applicability_v1"
)
FPCP_EMPTY_NA_EQUIVALENCE_V1 = "fpcp_empty_na_equivalence_v1"
_INLINE_DEFINITION_JOIN_GRAMMAR_ID = "fi.inline_definition_join.v1"
_PLAN_MEMBERSHIP_ANTECEDENT_GRAMMAR_ID = "fi.plan_membership_antecedent.v1"
_RAVC_GRAMMAR_ID = "fi.regulated_action_validity_condition.v1"
_TERRITORIAL_APPLICABILITY_CUES = (
    "vesialue",
    "maantieteell",
    "rajajoki",
    "valtakunnanraja",
)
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
_PARAGRAPH_NUM_MARKER_RE = compile_classifier_regex(
    r"\d{1,3}\)",
    classifier_id="fpcp_paragraph_num_marker",
    required_literals=(")",),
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
GENESIS_GROUPING_DEPENDENCY_POPULATION = "genesis_grouping_dependency_population"

RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1 = "expiry_strategy_plan_validity_sec_1"
RESIDUAL_UNRECOVERED_TERRITORIAL_APPLICABILITY_SEC_5 = "unrecovered_territorial_applicability_sec_5"

# Sentence boundary over atom prose: terminal punctuation, then an uppercase start.
_SENTENCE_SPLIT = compile_classifier_regex(
    r"(?<=[.!?])\s*(?=[A-ZÄÖÅ])",
    classifier_id="fpcp_sentence_split",
)
_EID_ATTR_SUFFIX = "eId"


def _sentence_char_spans(text: str) -> tuple[tuple[int, int], ...]:
    """Non-whitespace sentence spans in one atom, in source order."""
    boundaries = list(_SENTENCE_SPLIT.finditer(text))
    starts = [0] + [match.end() for match in boundaries]
    ends = [match.start() for match in boundaries] + [len(text)]
    return tuple(
        (start, end)
        for start, end in zip(starts, ends, strict=True)
        if text[start:end].strip()
    )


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
    MEMBER_LOCAL_FIXED_DATE_COMMENCEMENT = "member_local_fixed_date_commencement"
    ACT_LEVEL_FIXED_DATE_EXPIRY = "act_level_fixed_date_expiry"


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
    COMPLETELY_CONSUMED_BY_ADMITTED_PRODUCTIONS = "completely_consumed_by_admitted_productions"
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
    BODY_MEMBER_GRAPH_MALFORMED = "fpcp_original_body_member_graph_malformed"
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
    PAYMENT_LIST_EVIDENCE_MALFORMED = "fpcp_payment_list_evidence_malformed"
    PAYMENT_LIST_SEMANTIC_MISMATCH = "fpcp_payment_list_semantic_mismatch"
    PAYMENT_LIST_RELATION_MISMATCH = "fpcp_payment_list_relation_mismatch"
    PAYMENT_LIST_FAVORABLE_WITHOUT_PROOF = "fpcp_payment_list_favorable_without_proof"
    TABLE_EVIDENCE_MALFORMED = "fpcp_table_evidence_malformed"
    TABLE_SEMANTIC_MISMATCH = "fpcp_table_semantic_mismatch"
    TABLE_RELATION_MISMATCH = "fpcp_table_relation_mismatch"
    TABLE_FAVORABLE_WITHOUT_PROOF = "fpcp_table_favorable_without_proof"
    COMBINED_EVIDENCE_MALFORMED = "fpcp_combined_evidence_malformed"
    COMBINED_EVIDENCE_CONFLICT = "fpcp_combined_evidence_conflict"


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
    from lawvm.finland.original_enactment_source_completeness.pins import (
        ORIGINAL_ENACTMENT_DIGEST,
        ORIGINAL_ENACTMENT_REVISION_ID,
    )

    if (
        account.semantic_digest != ORIGINAL_ENACTMENT_DIGEST
        or account.selected_revision_id != ORIGINAL_ENACTMENT_REVISION_ID
    ):
        return None
    candidates = tuple(item for item in account.inline_contributions if item.section_eid == "sec_1")
    if len(candidates) != 1:
        return None
    return _inline_source_span_shape(candidates[0])


def _inline_source_span_shape(
    contribution: "InlinePreservedParagraphContribution",
) -> InlineSourceSpanBinding | None:
    """J4 channel/layout shape only; byte rebind remains a separate obligation."""
    from lawvm.finland.original_enactment_source_completeness import SourceSpanRole
    from lawvm.finland.original_enactment_source_completeness.content_families import inline_contribution_is_checked
    from lawvm.finland.regulated_action_validity import NATIVE_ELEMENT_TEXT
    from lawvm.finland.regulated_action_validity.grammar import layout_covers, layout_tail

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


def rebind_inline_source_condition(binding: InlineSourceSpanBinding, source_bytes: bytes) -> "CheckResult | None":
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
class DispositionHashRow:
    """Six hashed disposition fields. Not an ``AtomDispositionKind``.

    The codec is ``disposition_hash_payload``. Row order and multiplicity
    stay in the payload. Historical root domains stay on the same keys.
    """

    atom_id: str
    relation_id: str
    disposition: str
    residual_id: str | None
    retained_classification: str | None
    witness_root: str


def disposition_hash_payload(row: DispositionHashRow) -> dict[str, str | None]:
    """Explicit codec for one hashed disposition row."""

    return {
        "atom_id": row.atom_id,
        "relation_id": row.relation_id,
        "disposition": row.disposition,
        "residual_id": row.residual_id,
        "retained_classification": row.retained_classification,
        "witness_root": row.witness_root,
    }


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
    # Span and construction evidence. Empty on /first, F9, J2, conjunction, and J3.
    # Must not enter those profiles' account-root payload.
    span_disposition_records: tuple[SpanRelationDispositionRecord, ...] = ()
    span_supersession: SpanSupersessionRecord | None = None
    table_extensions: tuple[GridEvidenceExtensionV1, ...] = ()
    payment_list_extensions: tuple[ListEvidenceExtensionV1, ...] = ()
    inline_source_scope_root: str | None = None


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
            "bound_occurrence_evidence_roots": list(bound_occurrence_evidence_roots),
            "composition_result": str(composition_result),
            "summary_claim_kind": (None if summary_claim_kind is None else str(summary_claim_kind)),
        },
    )


def attachment_evidence_root_for(
    *,
    attached_occurrence_evidence_roots: tuple[str, ...],
) -> str:
    return leaf_hash(
        "fi.fpcp.attachment_evidence",
        {
            "attached_occurrence_evidence_roots": list(attached_occurrence_evidence_roots),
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


def _source_construction_evidence_root(
    heading_construction_rows: tuple[DispositionHashRow, ...],
) -> str:
    """Hash family presence and every disposition row, multiplicity intact.

    ``families`` is derived from retained classifications already in the rows.
    It records that at least one row carries an id of that family. It is not
    evidence that the family was fully checked or received. Nothing outside
    this payload reads the label as a completeness proof.
    """

    retained_ids = {
        row.retained_classification for row in heading_construction_rows if row.retained_classification is not None
    }
    families = [
        family_id
        for family_id, accepted_ids in (
            (FURNITURE_FAMILY_ID, FURNITURE_RETAINED_IDS),
            (OPERATIVE_FAMILY_ID, OPERATIVE_RETAINED_IDS),
        )
        if not accepted_ids.isdisjoint(retained_ids)
    ]
    return leaf_hash(
        "fi.fpcp.source_construction.v1",
        {
            "families": families,
            "rows": [disposition_hash_payload(row) for row in heading_construction_rows],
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
    table_extensions: tuple[GridEvidenceExtensionV1, ...] = (),
    payment_list_extensions: tuple[ListEvidenceExtensionV1, ...] = (),
    heading_construction_rows: tuple[DispositionHashRow, ...] = (),
    inline_source_scope_root: str | None = None,
) -> str:
    _list_profile = FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_PAYMENT_LIST_EVIDENCE
    _table_profile = FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_EVIDENCE
    _combined_profile = FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_EVIDENCE
    # One-family profiles still reject the other family. Combined and its
    # heading-construction successor may carry both tuples nonempty.
    # Historical profiles reject either family's extensions.
    _both_profiles = (
        _combined_profile,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_HEADING_CONSTRUCTION,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_HEADING_TOPIC_RELATION,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SIGNATORY_IDENTITY,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_WORK_TITLE,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_PRELIMINARY_CITATION,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V2,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V3,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V5,
    )
    # Readiness keeps its own root domain. It is not an entry of the evidence
    # allowlist, and one extension family still fails closed below.
    _received_readiness = (
        profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY
        and bool(table_extensions)
        and bool(payment_list_extensions)
    )
    if not _received_readiness:
        if payment_list_extensions and profile_id not in (_list_profile, *_both_profiles):
            raise ValueError("fpcp_payment_list_evidence_malformed: incompatible profile")
        if table_extensions and profile_id not in (_table_profile, *_both_profiles):
            raise ValueError("fpcp_table_evidence_malformed: extension on historical profile")
        if table_extensions and payment_list_extensions and profile_id not in _both_profiles:
            raise ValueError("fpcp_combined_evidence_malformed: both families off combined profile")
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
    if _received_readiness:
        payload["span_disposition_records_root"] = leaf_hash(
            "fi.fpcp.span_disposition_records.table_list.v1",
            {"records": [_grid_span_projection(row) for row in span_disposition_records]},
        )
        payload["span_supersession_root"] = _span_supersession_root(span_supersession)
        payload["table_extension_roots"] = [row.extension_root for row in table_extensions]
        payload["payment_list_extension_roots"] = [row.extension_root for row in payment_list_extensions]
        payload["source_construction_root"] = _source_construction_evidence_root(heading_construction_rows)
        return leaf_hash("fi.fpcp.account.j3_checked_account_ready.v1", payload)
    # Span domain is a successor-only root key. Empty tuples on old profiles
    # must not mint a new key on that domain.
    if profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_DISPOSITION:
        payload["span_disposition_records_root"] = _span_disposition_records_root(span_disposition_records)
        payload["span_supersession_root"] = _span_supersession_root(span_supersession)
    if profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_EVIDENCE:
        payload["span_disposition_records_root"] = leaf_hash(
            "fi.fpcp.span_disposition_records.v2",
            {"records": [_grid_span_projection(row) for row in span_disposition_records]},
        )
        payload["span_supersession_root"] = _span_supersession_root(span_supersession)
        payload["table_extension_roots"] = [row.extension_root for row in table_extensions]
        return leaf_hash("fi.fpcp.account.table_evidence.v1", payload)
    if profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_PAYMENT_LIST_EVIDENCE:
        payload["span_disposition_records_root"] = leaf_hash(
            "fi.fpcp.span_disposition_records.payment_list.v1",
            {"records": [_grid_span_projection(row) for row in span_disposition_records]},
        )
        payload["span_supersession_root"] = _span_supersession_root(span_supersession)
        payload["payment_list_extension_roots"] = [e.extension_root for e in payment_list_extensions]
        return leaf_hash("fi.fpcp.account.payment_list_evidence.v1", payload)
    if profile_id in (
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_EVIDENCE,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_HEADING_CONSTRUCTION,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_HEADING_TOPIC_RELATION,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SIGNATORY_IDENTITY,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_WORK_TITLE,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_PRELIMINARY_CITATION,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V2,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V3,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V5,
    ):
        payload["span_disposition_records_root"] = leaf_hash(
            "fi.fpcp.span_disposition_records.table_list.v1",
            {"records": [_grid_span_projection(row) for row in span_disposition_records]},
        )
        payload["span_supersession_root"] = _span_supersession_root(span_supersession)
        payload["table_extension_roots"] = [row.extension_root for row in table_extensions]
        payload["payment_list_extension_roots"] = [row.extension_root for row in payment_list_extensions]
        if profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_HEADING_CONSTRUCTION:
            payload["heading_construction_root"] = leaf_hash(
                "fi.fpcp.heading_construction.v1",
                {"rows": [disposition_hash_payload(row) for row in heading_construction_rows]},
            )
            return leaf_hash("fi.fpcp.account.heading_construction.v1", payload)
        if profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_HEADING_TOPIC_RELATION:
            payload["heading_topic_relation_root"] = leaf_hash(
                "fi.fpcp.heading_topic_relation.v1",
                {"rows": [disposition_hash_payload(row) for row in heading_construction_rows]},
            )
            return leaf_hash("fi.fpcp.account.heading_topic_relation.v1", payload)
        if profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SIGNATORY_IDENTITY:
            payload["signatory_identity_root"] = leaf_hash(
                "fi.fpcp.signatory_identity.v1",
                {"rows": [disposition_hash_payload(row) for row in heading_construction_rows]},
            )
            return leaf_hash("fi.fpcp.account.signatory_identity.v1", payload)
        if profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_WORK_TITLE:
            payload["work_title_root"] = leaf_hash(
                "fi.fpcp.work_title.v1",
                {"rows": [disposition_hash_payload(row) for row in heading_construction_rows]},
            )
            return leaf_hash("fi.fpcp.account.work_title.v1", payload)
        if profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_PRELIMINARY_CITATION:
            payload["preliminary_citation_root"] = leaf_hash(
                "fi.fpcp.preliminary_citation.v1",
                {"rows": [disposition_hash_payload(row) for row in heading_construction_rows]},
            )
            return leaf_hash("fi.fpcp.account.preliminary_citation.v1", payload)
        if profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION:
            payload["source_construction_root"] = _source_construction_evidence_root(heading_construction_rows)
            return leaf_hash("fi.fpcp.account.source_construction.v1", payload)
        if profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V5:
            payload["source_construction_root"] = _source_construction_evidence_root(heading_construction_rows)
            return leaf_hash("fi.fpcp.account.source_construction.v5", payload)
        if profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4:
            payload["source_construction_root"] = _source_construction_evidence_root(heading_construction_rows)
            return leaf_hash("fi.fpcp.account.source_construction.v4", payload)
        if profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V3:
            payload["source_construction_root"] = _source_construction_evidence_root(heading_construction_rows)
            return leaf_hash("fi.fpcp.account.source_construction.v3", payload)
        if profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V2:
            payload["source_construction_root"] = _source_construction_evidence_root(heading_construction_rows)
            return leaf_hash("fi.fpcp.account.source_construction.v2", payload)
        return leaf_hash("fi.fpcp.account.table_list_evidence.v1", payload)
    if (
        profile_id
        == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_PLAIN_SECTION_RICH_SOURCE_SCOPE
    ):
        if not inline_source_scope_root:
            raise ValueError("fpcp_inline_source_scope_missing")
        payload["inline_source_scope_root"] = inline_source_scope_root
        return leaf_hash("fi.fpcp.account.plain_section_rich_source_scope.v1", payload)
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
        raw = unit.text if atom.channel is CoverageChannel.ELEMENT_TEXT else unit.tail
        return "" if raw is None else raw
    return ""


def _observe_meta_clauses(text: str) -> tuple[SurfaceMetaClause, ...]:
    """Observation seam — meta_parse only; cue is never sole admission."""
    if not text or not text.strip():
        return ()
    # FPCP observes both clauses when one sentence states commencement and
    # validity together; other consumers keep the single-classification
    # default.
    return tuple(
        extract_meta_surface_clauses(
            text,
            split_combined_commencement_expiry=True,
        )
    )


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
    occurrence_id = f"fpcp_occ:{atom.atom_id}:{payload.calendar_date}:{expression}"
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


def _admit_fixed_date_expiry(
    clause: SurfaceMetaClause,
    *,
    atom: CoverageAtom,
    text: str,
) -> TemporalApplicabilityClaimOccurrence | None:
    """Admit a whole-act fixed expiry only in an original whole-work source.

    The metadata owner stays conservative for amendment texts: a bare
    follow-on "Asetus on voimassa ..." may name the target act. The caller
    here is the original whole-work plain-section profile, which has
    established same-act context, so it opts into that anchor explicitly.
    """
    if clause.kind is not MetaClauseKind.EXPIRY:
        return None
    if clause.scope not in (
        MetaClauseScope.LAW_WIDE,
        MetaClauseScope.UNRESOLVED,
    ):
        return None
    from lawvm.finland.metadata import whole_law_expiry_date_from_text

    expiry = whole_law_expiry_date_from_text(
        text, bare_subject_same_act=True
    )
    if expiry is None:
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
        cue_rule_id="meta_parse:expiry",
        observation_seam_id=FI_FRAGMENT_COMMENCEMENT_SURFACE_OBSERVATION_V1,
    )
    expression = TemporalExpressionKind.ACT_LEVEL_FIXED_DATE_EXPIRY
    disposition = OccurrenceDisposition.ADMITTED_FIXED_DATE
    payload = FixedDateCommencementPayload(
        calendar_date=expiry.isoformat(),
        temporal_qualifier="",
    )
    binding = ExactScopeBinding(kind=BindingKind.ACT_WIDE, provision_ref=None)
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
        occurrence_id=f"fpcp_occ:{atom.atom_id}:{payload.calendar_date}:{expression}",
        construction_family_id=FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1,
        expression_kind=expression,
        payload=payload,
        target_binding=binding,
        syntax_witness=witness,
        disposition=disposition,
        occurrence_evidence_root=root,
    )


def _admit_temporal_occurrences(
    clauses: tuple[SurfaceMetaClause, ...],
    *,
    atom: CoverageAtom,
    text: str,
    admit_expiry: bool,
) -> tuple[TemporalApplicabilityClaimOccurrence, ...]:
    """Canonical admission for one atom; expiry is profile-gated."""
    # The whole-work validity reader returns one date. It cannot bind that
    # date to separate competing expiry occurrences in the same source atom.
    single_expiry = admit_expiry and sum(clause.kind is MetaClauseKind.EXPIRY for clause in clauses) == 1
    admitted: list[TemporalApplicabilityClaimOccurrence] = []
    for clause in clauses:
        commencement = _admit_fixed_date_commencement(
            clause, atom=atom, text=text
        )
        if commencement is not None:
            admitted.append(commencement)
        if single_expiry:
            expiry = _admit_fixed_date_expiry(clause, atom=atom, text=text)
            if expiry is not None:
                admitted.append(expiry)
    return tuple(admitted)


def _same_act_expiry_admitted(
    request: FinlandEnactmentGenesisRequest,
) -> bool:
    """The bare-subject expiry anchor is safe only for an original act."""
    from lawvm.finland.base_source_set.request import BaseSourceHorizon

    return request.source_horizon is BaseSourceHorizon.ORIGINAL_ENACTMENT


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
                    disposition_class=(AtomDispositionKind.RESIDUAL_OUTSIDE_PROFILE),
                ),
            )
    # Territorial applicability: meta_parse yields 0 hits on asetus-form
    # sovelletaan. The territorial cue is only a prefilter for retaining the
    # unknown-relevance residual; a cross-reference or material-scope clause
    # does not acquire this named residual.
    lowered = text.casefold()
    if (
        eid == "sec_5"
        and "sovelletaan" in lowered
        and not clauses
        and text.strip()
        and any(cue in lowered for cue in _TERRITORIAL_APPLICABILITY_CUES)
    ):
        return NamedResidualRow(
            residual_id=RESIDUAL_UNRECOVERED_TERRITORIAL_APPLICABILITY_SEC_5,
            relation_id=TEMPORAL_APPLICABILITY_POPULATION,
            locus_section_eid=eid,
            atom_id=atom.atom_id,
            disposition_class=AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE,
            residual_root=named_residual_root_for(
                residual_id=(RESIDUAL_UNRECOVERED_TERRITORIAL_APPLICABILITY_SEC_5),
                relation_id=TEMPORAL_APPLICABILITY_POPULATION,
                locus_section_eid=eid,
                atom_id=atom.atom_id,
                disposition_class=(AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE),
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
            tokens.append(_AlphaToken(text=text[index:end].casefold(), start=index, end=end))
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
        if any(not _whitespace_gap(text, window[pos], window[pos + 1]) for pos in range(need - 1)):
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
        if any(not _whitespace_gap(text, window[pos], window[pos + 1]) for pos in range(need - 1)):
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
    return bool(cues) and all(cue.result is CueObservationResult.ABSENT for cue in cues)


def _first_cue_hit(atom_id: str, text: str) -> PublishedCueObservation | None:
    for cue in _published_cue_observations(atom_id, text):
        if cue.result is CueObservationResult.HIT:
            return cue
    return None


def _atom_has_occurrence(
    atom: CoverageAtom,
    occurrences: tuple[TemporalApplicabilityClaimOccurrence, ...],
) -> bool:
    return any(occ.syntax_witness.coverage_atom_id == atom.atom_id for occ in occurrences)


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
    if _named_residual_for_atom(atom=atom, text=text, clauses=clauses) is not None:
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
        if occ.syntax_witness.revision_id == atom.revision_id and occ.syntax_witness.coverage_atom_id in candidate_ids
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
        content_row.disposition is not AtomDispositionKind.COMPLETELY_CONSUMED_BY_ADMITTED_PRODUCTIONS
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
        if neighbor_unit.local_name != "p" or neighbor_unit.namespace_uri != AKN_NS:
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
        label = _section_label_observation(request, atom, text, occurrences, index_cache)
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
                    disposition=(AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM),
                    irrelevance_rule_id=(FPCP_IRREL_TEMPORAL_HEADING_TITLE_TOKEN_V1),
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
                    disposition=(AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM),
                    irrelevance_rule_id=(FPCP_IRREL_GROUPING_HEADING_TITLE_TOKEN_V1),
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
        if atom.atom_id not in by_atom:
            # An atom without a baseline relation row has nothing to rewrite.
            continue
        rows = by_atom[atom.atom_id]
        temporal = rows.get(TEMPORAL_APPLICABILITY_POPULATION)
        grouping = rows.get(GENESIS_GROUPING_DEPENDENCY_POPULATION)
        if temporal is None or grouping is None:
            rewritten.extend(row for row in baseline_rows if row.atom_id == atom.atom_id)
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
    return s1 == "[1-9][0-9]{0,3} \u00a7" and s2 == "[1-9][0-9]{0,3} [a-z] \u00a7"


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
    if _named_residual_for_atom(atom=atom, text=text, clauses=clauses) is not None:
        return None
    leaf = _judged_leaf(request, atom, text, occurrences, index_cache)
    if leaf is None or leaf.unit.local_name != "num":
        return None
    if not _full_section_role(atom, leaf.parent):
        return None
    if not _exactly_one_label_shape(leaf.stripped):
        return None
    parent_eid = _unit_eid(leaf.parent)
    if parent_eid is None or parent_eid == "" or atom.section_eid is None or parent_eid != atom.section_eid:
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
        if atom.atom_id not in by_atom:
            # An atom without a baseline relation row has nothing to rewrite.
            continue
        rows = by_atom[atom.atom_id]
        temporal = rows.get(TEMPORAL_APPLICABILITY_POPULATION)
        grouping = rows.get(GENESIS_GROUPING_DEPENDENCY_POPULATION)
        if temporal is None or grouping is None:
            rewritten.extend(row for row in baseline_rows if row.atom_id == atom.atom_id)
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


def _source_revision_binding(
    request: FinlandEnactmentGenesisRequest,
) -> FinlandRevisionSyntaxBinding | None:
    """Admit the actual owned revision of the pinned exact-source example.

    This is custody correspondence, not source selection. Replacement is a
    reusable construction for this family or reviewed source-bound evidence.
    """
    from lawvm.finland.enactment_genesis.request import admit_revision_syntax_bindings
    from lawvm.finland.exact_source_topology.check import check_finland_exact_source_topology
    from lawvm.finland.original_enactment_source_completeness.pins import ORIGINAL_ENACTMENT_WORK_ID
    from lawvm.finland.regulated_action_validity import NATIVE_SOURCE_SHA256
    from lawvm.finland.source_model import content_digest_witness

    owned = request.exact_source_topology.request.owned_byte_rows
    bindings = request.revision_syntax_bindings
    attempts = request.exact_source_topology.account.attempts
    if request.work_id != ORIGINAL_ENACTMENT_WORK_ID or len(owned) != 1 or len(bindings) != 1 or len(attempts) != 1:
        return None
    row = owned[0]
    binding = bindings[0]
    attempt = attempts[0]
    if (
        row.observed_content_digest != NATIVE_SOURCE_SHA256
        or content_digest_witness(row.owned_bytes).digest != NATIVE_SOURCE_SHA256
        or binding.revision_id != row.revision_id
        or attempt.revision_id != row.revision_id
        or attempt.owned_bytes_digest != NATIVE_SOURCE_SHA256
        or bindings != admit_revision_syntax_bindings(request.exact_source_topology.request)
        or binding.syntax is None
    ):
        return None
    if attempt.syntax_root != binding.syntax.syntax_root:
        return None
    if (
        request.bound_topology_root != request.exact_source_topology.topology_root
        or check_finland_exact_source_topology(request.exact_source_topology.request, request.exact_source_topology).violations
    ):
        return None
    return binding


def source_revision_inline_condition_atom(
    request: FinlandEnactmentGenesisRequest,
) -> CoverageAtom | None:
    """Check the existing RAVC clause against this request's exact source slot.

    This is exact-source qualification of the pinned clause, not a new parser
    or source-selection decision. The complete 332-character tail is rebound;
    only the canonical owner's [161, 303) clause is classified. No completeness
    computer, body composition, or producer is called here.
    """
    return _source_revision_inline_condition_atom(request, _source_revision_binding(request))


def _source_revision_inline_condition_atom(
    request: FinlandEnactmentGenesisRequest,
    binding: FinlandRevisionSyntaxBinding | None,
) -> CoverageAtom | None:
    """Canonical clause check inside an already admitted immutable context."""
    from lawvm.finland.exact_source_topology.population import (
        SourcePopulationChannel,
        SourceRegionKind,
    )
    from lawvm.finland.regulated_action_validity import (
        NATIVE_ATOM_ID, NATIVE_CHANNEL, NATIVE_ELEMENT_TEXT, NATIVE_REVISION_ID,
        NATIVE_SOURCE_SHA256, NATIVE_UNIT_ID, SENTENCE_3, CheckStatus, TerminalId,
        check_regulated_action_validity_condition,
    )

    if binding is None or binding.syntax is None:
        return None
    row = request.exact_source_topology.request.owned_byte_rows[0]
    attempt = request.exact_source_topology.account.attempts[0]
    units = index_syntax_units(binding.syntax)
    unit = units.get(NATIVE_UNIT_ID)
    occurrences = tuple(o for o in attempt.occurrences if o.syntax_unit_id == NATIVE_UNIT_ID)
    if unit is None or len(occurrences) != 1:
        return None
    occurrence = occurrences[0]
    if (
        unit.namespace_uri != AKN_NS or unit.local_name != "i"
        or unit.text != NATIVE_ELEMENT_TEXT or len(unit.tail or "") != 332
        or occurrence.revision_id != row.revision_id
        or occurrence.channel is not SourcePopulationChannel.IN_POPULATION
        or occurrence.region is not SourceRegionKind.BODY
        or occurrence.namespace_uri != unit.namespace_uri
        or occurrence.local_name != unit.local_name
        or occurrence.source_path != unit.source_path
        or occurrence.occurrence_id != f"{row.revision_id}:{NATIVE_UNIT_ID}"
    ):
        return None
    checked = check_regulated_action_validity_condition(
        tail_text=unit.tail or "", revision_id=NATIVE_REVISION_ID,
        atom_id=NATIVE_ATOM_ID, channel=NATIVE_CHANNEL,
        source_sha256=NATIVE_SOURCE_SHA256, source_bytes=row.owned_bytes,
    )
    if (
        checked.check_status is not CheckStatus.CHECK_OK
        or checked.terminal_id is not TerminalId.T_RAV_CHECKED
        or checked.violations or checked.provenance is None
        or len(checked.provenance.consumed_spans) != 1
    ):
        return None
    consumed = checked.provenance.consumed_spans[0]
    if consumed.start != 161 or consumed.end != 303 or consumed.text != SENTENCE_3:
        return None
    atoms = tuple(
        atom for atom in reconstruct_coverage_atoms(request)
        if atom.revision_id == row.revision_id and atom.unit_id == NATIVE_UNIT_ID
        and atom.channel is CoverageChannel.ELEMENT_TAIL
    )
    return atoms[0] if len(atoms) == 1 else None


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
        # Full-atom consumption only when every sentence has its own admitted
        # occurrence. A single-sentence atom consumes through its admitted
        # clause even when that sentence states commencement and expiry.
        sentences = _sentence_char_spans(text)
        fully_covered = False
        single_occurrence_span: tuple[int, int] | None = None
        if len(sentences) == 1 and len(admitted_for_atom) == 1:
            fully_covered = True
            single_occurrence_span = (
                admitted_for_atom[0].syntax_witness.char_span_start,
                admitted_for_atom[0].syntax_witness.char_span_end,
            )
        elif len(sentences) == 1:
            fully_covered = True
        elif len(sentences) == len(admitted_for_atom):
            assigned: set[int] = set()
            fully_covered = True
            for occ in admitted_for_atom:
                start = occ.syntax_witness.char_span_start
                end = occ.syntax_witness.char_span_end
                matches = [
                    index
                    for index, (sentence_start, sentence_end) in enumerate(sentences)
                    if sentence_start <= start and end <= sentence_end
                ]
                if len(matches) != 1 or matches[0] in assigned:
                    fully_covered = False
                    break
                assigned.add(matches[0])
        if fully_covered:
            temporal_disposition = AtomDispositionKind.COMPLETELY_CONSUMED_BY_ADMITTED_PRODUCTIONS
            if single_occurrence_span is None:
                span_start = 0
                span_end = len(text)
            else:
                span_start, span_end = single_occurrence_span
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


def _scope_only_applicability_clause(
    clauses: tuple[SurfaceMetaClause, ...],
) -> bool:
    """Whether one meta clause states material scope, not a legal-time event."""

    if len(clauses) != 1:
        return False
    clause = clauses[0]
    return (
        clause.kind is MetaClauseKind.TRANSITION
        and clause.scope in (
            MetaClauseScope.UNRESOLVED,
            MetaClauseScope.LAW_WIDE,
        )
        and clause.temporal_shape is MetaClauseTemporalShape.UNRESOLVED
        and not clause.effective_date
        and not clause.target_instrument_id
        and not clause.target_instrument_version_ids
        and clause.provision is None
        and not clause.target_statute_id
        and not clause.temporal_qualifier
    )


def _apply_plain_section_source_scope_overlay(
    request: FinlandEnactmentGenesisRequest,
    atoms: tuple[CoverageAtom, ...],
    baseline_rows: tuple[AtomDispositionRow, ...] | list[AtomDispositionRow],
    source_scope: "OriginalSourceScopeComputation",
) -> list[AtomDispositionRow]:
    """Consume a unit only under its own text or documentary construction rule.

    Printed identity, signing issuance, and conclusions are named reusable
    documentary constructions. Plain body text and preamble are consumed only
    when the temporal meta-clause observer and the grouping cue observer find
    no cue for that exact relation. A recognized conditional or provision-
    local clause stays residual. The source-scope label alone never decides.
    """
    from lawvm.finland.enactment_genesis.original_source_scope import (
        LegalStateProfileDisposition,
        LegalStateProfileFamily,
        OriginalSourceCompartment,
        OriginalSourceDisposition,
        OriginalSourceDispositionKind,
    )
    from lawvm.finland.enactment_genesis.reusable_documentary_slots import (
        ReusableDocumentIdentityEvidence,
        ReusableSigningIssuanceEvidence,
    )

    units_by_revision = {
        binding.revision_id: index_syntax_units(binding.syntax)
        for binding in request.revision_syntax_bindings
        if binding.syntax is not None
    }
    identity_number_texts: dict[str, set[str]] = {}
    identity_title_texts: dict[str, set[str]] = {}
    for disposition in source_scope.source_dispositions:
        construction_ref = getattr(disposition, "construction_ref", None)
        if (
            disposition.revision_id is None
            or type(construction_ref) is not ReusableDocumentIdentityEvidence
        ):
            continue
        identity_number_texts.setdefault(disposition.revision_id, set()).update(
            {construction_ref.number, f"{construction_ref.number}/{construction_ref.year}"}
        )
        identity_title_texts.setdefault(disposition.revision_id, set()).add(
            construction_ref.title
        )

    def _documentary_rule(disposition: object) -> str | None:
        construction_ref = getattr(disposition, "construction_ref", None)
        if type(construction_ref) is ReusableDocumentIdentityEvidence:
            return FPCP_IRREL_DOCUMENT_IDENTITY_V1
        if type(construction_ref) is ReusableSigningIssuanceEvidence:
            return FPCP_IRREL_SIGNING_ISSUANCE_V1
        if (
            type(construction_ref) is LegalStateProfileDisposition
            and construction_ref.family
            is LegalStateProfileFamily.DOCUMENTARY_COMPARTMENT
            and construction_ref.compartment is OriginalSourceCompartment.CONCLUSIONS
        ):
            return FPCP_IRREL_CONCLUSIONS_FRAME_V1
        return None

    dispositions_by_key: dict[
        tuple[str, str, str], OriginalSourceDisposition
    ] = {}
    for disposition in source_scope.source_dispositions:
        if disposition.revision_id is None:
            continue
        unit_id = disposition.unit_id
        if type(unit_id) is not str:
            continue
        dispositions_by_key[
            (
                disposition.revision_id,
                unit_id,
                str(disposition.channel),
            )
        ] = disposition
    atoms_by_id = {atom.atom_id: atom for atom in atoms}
    rows: list[AtomDispositionRow] = []
    for row in baseline_rows:
        atom = atoms_by_id.get(row.atom_id)
        if (
            row.disposition
            not in (
                AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE,
                AtomDispositionKind.RESIDUAL_UNCONSUMED,
            )
            or atom is None
            or row.residual_id is not None
        ):
            rows.append(row)
            continue
        disposition = dispositions_by_key.get(
            (atom.revision_id, atom.unit_id, str(atom.channel))
        )
        if disposition is None:
            rows.append(row)
            continue
        construction_ref = getattr(disposition, "construction_ref", None)
        rule_id = _documentary_rule(disposition)
        if rule_id is None:
            text = _atom_text(request, atom)
            if (
                type(construction_ref) is LegalStateProfileDisposition
                and construction_ref.family
                is LegalStateProfileFamily.DOCUMENTARY_COMPARTMENT
                and construction_ref.compartment is OriginalSourceCompartment.PREFACE
                and disposition.terminal
                is OriginalSourceDispositionKind.DOCUMENTARY_EVIDENCE
                and atom.revision_id in identity_number_texts
                and text in identity_number_texts[atom.revision_id]
            ):
                rule_id = FPCP_IRREL_DOCUMENT_IDENTITY_V1
            elif (
                type(construction_ref) is WorkTitleEvidence
                and atom.revision_id in identity_title_texts
                and text in identity_title_texts[atom.revision_id]
            ):
                rule_id = FPCP_IRREL_DOCUMENT_IDENTITY_V1
            elif (
                disposition.terminal
                is OriginalSourceDispositionKind.LEGAL_CONTRIBUTION
                and atom.section_eid is not None
            ):
                if atom.revision_id in units_by_revision:
                    unit = units_by_revision[atom.revision_id].get(atom.unit_id)
                else:
                    unit = None
                if unit is not None:
                    if unit.local_name == "heading":
                        rule_id = FPCP_IRREL_SECTION_HEADING_NO_CLAIM_V1
                    elif (
                        unit.local_name == "num"
                        and _PARAGRAPH_NUM_MARKER_RE.fullmatch(text.strip())
                        is not None
                    ):
                        rule_id = FPCP_IRREL_PARAGRAPH_NUM_MARKER_V1
                    elif unit.local_name in {"p", "content"}:
                        clauses = _observe_meta_clauses(text)
                        if row.relation_id == TEMPORAL_APPLICABILITY_POPULATION:
                            if _scope_only_applicability_clause(clauses):
                                rule_id = FPCP_IRREL_SCOPE_ONLY_APPLICABILITY_V1
                            elif not clauses:
                                rule_id = FPCP_IRREL_PLAIN_BODY_NO_META_CLAUSE_V1
                        elif (
                            row.relation_id
                            == GENESIS_GROUPING_DEPENDENCY_POPULATION
                            and _first_cue_hit(atom.atom_id, text) is None
                        ):
                            rule_id = FPCP_IRREL_PLAIN_BODY_NO_GROUPING_CUE_V1
            elif (
                type(construction_ref) is LegalStateProfileDisposition
                and construction_ref.family
                is LegalStateProfileFamily.DOCUMENTARY_COMPARTMENT
                and construction_ref.compartment is OriginalSourceCompartment.PREAMBLE
                and not _observe_meta_clauses(text)
                and _first_cue_hit(atom.atom_id, text) is None
            ):
                rule_id = FPCP_IRREL_PREAMBLE_NO_META_CLAUSE_V1
        if rule_id is None:
            rows.append(row)
            continue
        witness = atom_disposition_witness_root_for(
            atom_id=row.atom_id,
            relation_id=row.relation_id,
            disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
            irrelevance_rule_id=rule_id,
            residual_id=None,
            consumed_span_start=None,
            consumed_span_end=None,
        )
        rows.append(
            replace(
                row,
                disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
                irrelevance_rule_id=rule_id,
                residual_id=None,
                consumed_span_start=None,
                consumed_span_end=None,
                witness_root=witness,
            )
        )
    return rows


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
    if len(matches) == 1:
        return matches[0]
    # A supported non-pinned original resolves its source bytes from the
    # request's own single revision binding. This is request-bound evidence,
    # not another statute-id exception.
    bindings = request.revision_syntax_bindings
    if len(bindings) != 1 or bindings[0].syntax is None:
        return None
    digest = bindings[0].owned_bytes_digest
    bound = [
        row.owned_bytes
        for row in request.exact_source_topology.request.owned_byte_rows
        if row.observed_content_digest == digest
    ]
    return bound[0] if len(bound) == 1 else None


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
        if char == "." and (index + 1 == len(host_text) or host_text[index + 1].isspace()):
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
    """Receive supplied clause evidence only after a fresh exact-byte rebind."""
    record = _sentence3_supersession_from_qualified_condition(binding=binding, ravc_result=ravc_result)
    if record is None or rebind_inline_source_condition(binding, source_bytes) is None:
        return None
    return record


def _sentence3_supersession_from_qualified_condition(
    *,
    binding: InlineSourceSpanBinding,
    ravc_result: "CheckResult",
) -> SpanSupersessionRecord | None:
    """Project canonical span semantics inside the immutable owning computation.

    Its caller just obtained this result from the canonical byte rebind for
    this same binding. External/default receiving retains the fresh check in
    `_recompute_sentence3_supersession`; no supplied status is a qualification.
    """
    from lawvm.finland.regulated_action_validity import (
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
    if len(consumed) != 1 or consumed[0].start != 161 or consumed[0].end != 303 or consumed[0].text != SENTENCE_3:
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
    return _sentence3_supersession_record()


def _sentence3_supersession_record() -> SpanSupersessionRecord:
    """Canonical retained preimage; construction alone does not prove RAVC."""
    from lawvm.finland.regulated_action_validity import NATIVE_ATOM_ID, RETAINED_REGULATED_ACTION_CONDITION, TerminalId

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
            temporal.disposition is not AtomDispositionKind.COMPLETELY_CONSUMED_BY_ADMITTED_PRODUCTIONS
            or temporal.consumed_span_start is None
            or temporal.consumed_span_end is None
        ):
            continue
        bound = tuple(
            occ
            for occ in occurrences
            if occ.syntax_witness.coverage_atom_id == atom.atom_id
            and occ.disposition is OccurrenceDisposition.ADMITTED_FIXED_DATE
            and occ.expression_kind
            in (
                TemporalExpressionKind.ACT_LEVEL_FIXED_DATE_COMMENCEMENT,
                TemporalExpressionKind.MEMBER_LOCAL_FIXED_DATE_COMMENCEMENT,
            )
        )
        if len(bound) != 1:
            continue
        occ = bound[0]
        if (
            occ.expression_kind is not TemporalExpressionKind.ACT_LEVEL_FIXED_DATE_COMMENCEMENT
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
            if row.atom_id == atom.atom_id and row.relation_id == GENESIS_GROUPING_DEPENDENCY_POPULATION:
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
            and row.irrelevance_rule_id == FPCP_IRREL_GROUPING_ADMITTED_FIXED_DATE_COMMENCEMENT_V1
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
        record_key = (row.atom_id, row.relation_id)
        # The span index holds only keys with at least one record.
        records = records_by_key[record_key] if record_key in records_by_key else []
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
                or record.terminal
                not in {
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


def _inline_span_record_traversal(
    records: list[SpanRelationDispositionRecord],
) -> list[SpanRelationDispositionRecord]:
    """The inline owner's serialization, before the shared finisher's rows.

    Definition host, term, continuation, plan and RAVC precede layout spans;
    each construction/span emits temporal then grouping. This orders proposed
    owner records only. Receivers compare with it; they never replace submitted
    records or infer byte/J4/RAVC validity from their placement.
    """
    roles = {
        role: index
        for index, role in enumerate(
            (
                "inline_definition_host",
                "inline_defined_term",
                "definition_continuation",
                "plan_membership_antecedent",
                "regulated_action_condition",
                "layout_whitespace",
            )
        )
    }
    # Stable sorts retain every input, including invalid roles/relations that
    # the receiving envelope separately rejects.
    by_relation = sorted(records, key=lambda r: r.relation_id != TEMPORAL_APPLICABILITY_POPULATION)
    return sorted(by_relation, key=lambda r: (roles.get(r.role, len(roles)), r.start))



def _source_revision_inline_atom_ids(
    request: FinlandEnactmentGenesisRequest,
    atoms: tuple[CoverageAtom, ...],
    source_binding: FinlandRevisionSyntaxBinding,
    inline: InlineSourceSpanBinding,
) -> frozenset[str] | None:
    """Exact-source correspondence for existing host/term/tail occurrences.

    The actual source binding was independently admitted at this boundary.
    J4 coordinates remain evidence; no source/request identity is rewritten.
    """
    from lawvm.finland.exact_source_topology.population import SourcePopulationChannel, SourceRegionKind

    syntax = source_binding.syntax
    if syntax is None:
        return None
    attempts = tuple(a for a in request.exact_source_topology.account.attempts if a.revision_id == source_binding.revision_id)
    if len(attempts) != 1:
        return None
    host, term, tail = inline.contribution.spans
    units = index_syntax_units(syntax)
    host_unit, term_unit = units.get(host.syntax_unit_id), units.get(term.syntax_unit_id)
    if (
        host_unit is None or term_unit is None
        or host_unit.local_name != "p" or term_unit.local_name != "i"
        or host_unit.namespace_uri != AKN_NS or term_unit.namespace_uri != AKN_NS
        or tuple(child.unit_id for child in host_unit.children) != (term_unit.unit_id,)
        or term_unit.children or tail.syntax_unit_id != term.syntax_unit_id
        or (host_unit.text or "") != host.text or len(host.text) != 582
        or (term_unit.text or "") != term.text or len(term.text) != 20
        or (term_unit.tail or "") != tail.text or len(tail.text) != 332
    ):
        return None
    host_occurrences = tuple(o for o in attempts[0].occurrences if o.syntax_unit_id == host_unit.unit_id)
    term_occurrences = tuple(o for o in attempts[0].occurrences if o.syntax_unit_id == term_unit.unit_id)
    if len(host_occurrences) != 1 or len(term_occurrences) != 1:
        return None
    host_occurrence, term_occurrence = host_occurrences[0], term_occurrences[0]
    if (
        term_occurrence.parent_occurrence_id != host_occurrence.occurrence_id
        or host_occurrence.ordered_child_ids != (term_occurrence.occurrence_id,)
    ):
        return None
    for unit, occurrence in ((host_unit, host_occurrence), (term_unit, term_occurrence)):
        if (
            occurrence.revision_id != source_binding.revision_id
            or occurrence.occurrence_id != f"{source_binding.revision_id}:{unit.unit_id}"
            or occurrence.region is not SourceRegionKind.BODY
            or occurrence.channel is not SourcePopulationChannel.IN_POPULATION
            or occurrence.source_path != unit.source_path
            or occurrence.namespace_uri != unit.namespace_uri
            or occurrence.local_name != unit.local_name
        ):
            return None
    expected = (
        (host_unit.unit_id, CoverageChannel.ELEMENT_TEXT, host.text),
        (term_unit.unit_id, CoverageChannel.ELEMENT_TEXT, term.text),
        (term_unit.unit_id, CoverageChannel.ELEMENT_TAIL, tail.text),
    )
    atoms_by_slot: dict[tuple[str, str, CoverageChannel], list[CoverageAtom]] = {}
    for atom in atoms:
        atoms_by_slot.setdefault((atom.revision_id, atom.unit_id, atom.channel), []).append(atom)
    bound: list[CoverageAtom] = []
    for unit_id, channel, text in expected:
        slot = (source_binding.revision_id, unit_id, channel)
        if slot not in atoms_by_slot:
            return None
        matches = atoms_by_slot[slot]
        if len(matches) != 1 or matches[0].section_eid != "sec_1" or _atom_text(request, matches[0]) != text:
            return None
        bound.append(matches[0])
    return frozenset(a.atom_id for a in bound)

def _apply_span_disposition_v1(
    request: FinlandEnactmentGenesisRequest,
    atoms: tuple[CoverageAtom, ...],
    baseline_rows: tuple[AtomDispositionRow, ...] | list[AtomDispositionRow],
    occurrences: tuple[TemporalApplicabilityClaimOccurrence, ...],
    *,
    completeness_account: "OriginalEnactmentSourceCompletenessAccount | None" = None,
    source_bytes: bytes | None = None,
    source_binding: FinlandRevisionSyntaxBinding | None = None,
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
            _apply_commencement_grouping_lemma(request, atoms, dispositions, occurrences),
            [],
            supersession=None,
        )
    binding, resolved_bytes = resolved
    host, term, tail_span = binding.contribution.spans
    layout = binding.tail_layout
    if tuple((span.role, span.start, span.end) for span in layout) != (_TAIL_LAYOUT_EXPECTED):
        return _finish_span_dispositions(
            atoms,
            _apply_commencement_grouping_lemma(request, atoms, dispositions, occurrences),
            [],
            supersession=None,
        )

    revision_id = NATIVE_REVISION_ID if source_binding is None else source_binding.revision_id
    host_atom_id = f"{revision_id}|{host.syntax_unit_id}|{CoverageChannel.ELEMENT_TEXT}"
    term_atom_id = f"{revision_id}|{term.syntax_unit_id}|{CoverageChannel.ELEMENT_TEXT}"
    tail_atom_id = NATIVE_ATOM_ID if source_binding is None else f"{revision_id}|{tail_span.syntax_unit_id}|{CoverageChannel.ELEMENT_TAIL}"
    actual_binding_ok = source_binding is None or _source_revision_inline_atom_ids(request, atoms, source_binding, binding) == frozenset((host_atom_id, term_atom_id, tail_atom_id))
    atoms_by_id = {atom.atom_id: atom for atom in atoms}
    channels_rebound = all(
        atom_id in atoms_by_id and _atom_text(request, atoms_by_id[atom_id]) == text
        for atom_id, text in (
            (host_atom_id, host.text),
            (term_atom_id, term.text),
            (tail_atom_id, tail_span.text),
        )
    )
    if not channels_rebound or not actual_binding_ok:
        return _finish_span_dispositions(
            atoms,
            _apply_commencement_grouping_lemma(request, atoms, dispositions, occurrences),
            [],
            supersession=None,
        )
    ravc_result = rebind_inline_source_condition(binding, resolved_bytes)
    if ravc_result is None:
        return _finish_span_dispositions(
            atoms,
            _apply_commencement_grouping_lemma(request, atoms, dispositions, occurrences),
            [],
            supersession=None,
        )
    span_records: list[SpanRelationDispositionRecord] = []

    # §5.1 inline definition join over host + term + continuation.
    host_ok = _host_predicate_holds(host.text)
    continuation = next(span for span in layout if span.role == "unconsumed_sentence_1")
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
            (tail_atom_id, continuation.text),
        )
    )
    for atom_id, role, start, end, text in (
        (host_atom_id, "inline_definition_host", 0, len(host.text), host.text),
        (term_atom_id, "inline_defined_term", 0, len(term.text), term.text),
        (
            tail_atom_id,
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
            accounted = definition_ok if relation == TEMPORAL_APPLICABILITY_POPULATION else definition_grouping_ok
            conclusion = "remaining_residual"
            if accounted:
                conclusion = (
                    "no_temporal_occurrence" if relation == TEMPORAL_APPLICABILITY_POPULATION else "no_grouping_edge"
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
                        SpanDispositionTerminal.CONSTRUCTION_ACCOUNTED
                        if accounted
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
            and ravc_result.value.temporal_relation.calendar_bounds is CalendarBounds.ABSENT
        )
    plan_grouping_ok = plan_ok and _cues_all_absent(tail_atom_id, plan_span.text)
    for relation in (
        TEMPORAL_APPLICABILITY_POPULATION,
        GENESIS_GROUPING_DEPENDENCY_POPULATION,
    ):
        accounted = plan_ok if relation == TEMPORAL_APPLICABILITY_POPULATION else plan_grouping_ok
        conclusion = "remaining_residual"
        if accounted:
            conclusion = (
                "no_calendar_bound_source_described_membership"
                if relation == TEMPORAL_APPLICABILITY_POPULATION
                else "no_intra_act_grouping_edge"
            )
        span_records.append(
            _span_record(
                atom_id=tail_atom_id,
                relation_id=relation,
                start=plan_span.start,
                end=plan_span.end,
                role="plan_membership_antecedent",
                grammar_id=_PLAN_MEMBERSHIP_ANTECEDENT_GRAMMAR_ID if accounted else "",
                terminal=(
                    SpanDispositionTerminal.CONSTRUCTION_ACCOUNTED
                    if accounted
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
            and ravc_result.value.lifecycle_class is LifecycleClass.REGULATED_ACTION_CONDITION
            and ravc_result.value.temporal_relation.calendar_bounds is CalendarBounds.ABSENT
        )
        grouping_ravc_ok = (
            temporal_ravc_ok
            and ravc_result.value.affected_scope is AffectedScope.REGULATED_ACTIONS_IN_CLAUSE
            and _cues_all_absent(tail_atom_id, SENTENCE_3)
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
                atom_id=tail_atom_id,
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
                atom_id=tail_atom_id,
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
                atom_id=tail_atom_id,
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
                atom_id=tail_atom_id,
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
                    atom_id=tail_atom_id,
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
                    atom_id=tail_atom_id,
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
                    atom_id=tail_atom_id,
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
        # The canonical result was freshly rebound above to this exact
        # immutable source/binding. Reuse its qualification within this one
        # computation; the public/default helper still checks supplied evidence.
        supersession = _sentence3_supersession_from_qualified_condition(
            binding=binding,
            ravc_result=ravc_result,
        )
        if supersession is not None and source_binding is not None:
            # Exact source admission + three-channel custody above binds the
            # existing canonical clause conclusion to this actual obligation.
            supersession = replace(supersession, atom_id=tail_atom_id)
    if supersession is not None:
        # Triggering atom only: clear the named residual id; siblings may still
        # block, so the temporal kind becomes residual_unknown_relevance.
        for index, row in enumerate(dispositions):
            if row.atom_id == supersession.atom_id and row.relation_id == TEMPORAL_APPLICABILITY_POPULATION:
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
    dispositions = _apply_commencement_grouping_lemma(request, atoms, dispositions, occurrences)
    return _finish_span_dispositions(
        atoms,
        dispositions,
        _inline_span_record_traversal(span_records),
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


def _original_body_subject_matches(
    cut2_root: str,
    keys: tuple[str, ...],
    cut2: "FragmentElaborationComputation",
    original: "WholeWorkOriginalConsumption",
) -> bool:
    from lawvm.finland.enactment_genesis.body_fragment_composition import _original_body_cut2_species_holds
    from lawvm.finland.enactment_genesis.whole_work_original_consumption import _original_receipt_header_species_holds

    return (
        type(cut2_root) is str and type(keys) is tuple and all(type(key) is str for key in keys)
        and _original_body_cut2_species_holds(cut2)
        and _original_receipt_header_species_holds(original)
        and cut2_root == cut2.account.account_root and keys == cut2.account.ordered_contribution_keys
    )


def produce_fragment_programme_claims(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    *,
    cut2_account_root: str,
    ordered_contribution_keys: tuple[str, ...],
    profile_id: str = FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST,
    completeness_account: "OriginalEnactmentSourceCompletenessAccount | None" = None,
    source_bytes: bytes | None = None,
    source_scope: "OriginalSourceScopeComputation | None" = None,
    body_cut2: "FragmentElaborationComputation | None" = None,
    body_original: "WholeWorkOriginalConsumption | None" = None,
) -> FragmentProgrammeClaimAccount:
    """Build a WITHHOLD-honest FPCP account for the exact composition subject.

    ``profile_id`` defaults to ``/first``. ``a2_f9_premises_v1``,
    ``a2_j2_grouping_section_label_v1``,
    ``a2_f9_j2_profile_conjunction_v1``,
    ``j3_checked_account_ready_v1``, ``span_disposition_v1``, and
    ``span_table_evidence_v1``, ``span_payment_list_evidence_v1``,
    ``span_table_list_evidence_v1``,
    ``span_table_list_heading_construction_v1``,
    ``span_table_list_heading_topic_relation_v1``, and
    ``span_table_list_signatory_identity_v1``,
    ``span_table_list_work_title_v1``,
    ``span_table_list_preliminary_citation_v1``, and
    ``span_table_list_source_construction_v1`` and its exact-source revision
    correspondence successors ``span_table_list_source_construction_v2`` and
    ``span_table_list_source_construction_v3`` and its complete inline
    correspondence successor ``span_table_list_source_construction_v4`` are
    explicit opt-in profiles.
    Any other id is stored as ``/first``. On the native ``2023/127`` grid,
    the readiness id assembles the source-construction evidence under that
    id. Every other readiness subject, the conjunction, and the span profile
    call F9 then J2. The span profile then applies span dispositions and the
    commencement lemma. None of those is the ``else`` branch.
    """
    if profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V5:
        if body_cut2 is None or body_original is None:
            raise GridSourceUnavailableError("original_body_typed_member_subject_required")
        if not _original_body_subject_matches(cut2_account_root, ordered_contribution_keys, body_cut2, body_original):
            raise GridSourceUnavailableError("original_body_member_subject_mismatch")
        return _produce_original_body_claim_account(
            request, genesis, body_cut2, body_original, source_bytes=source_bytes,
            completeness_account=completeness_account,
        )
    if profile_id in (FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V3, FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4):
        return _produce_source_revision_rich_account(
            request, genesis,
            cut2_account_root=cut2_account_root,
            ordered_contribution_keys=ordered_contribution_keys,
            completeness_account=completeness_account,
            source_bytes=source_bytes,
            active_profile=profile_id,
        )
    if profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_EVIDENCE:
        return _produce_table_evidence_account(
            request,
            genesis,
            cut2_account_root=cut2_account_root,
            ordered_contribution_keys=ordered_contribution_keys,
            completeness_account=completeness_account,
            source_bytes=source_bytes,
        )
    if profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_PAYMENT_LIST_EVIDENCE:
        return _produce_payment_list_evidence_account(
            request,
            genesis,
            cut2_account_root=cut2_account_root,
            ordered_contribution_keys=ordered_contribution_keys,
            completeness_account=completeness_account,
            source_bytes=source_bytes,
        )
    if profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_EVIDENCE:
        return _produce_table_list_evidence_account(
            request,
            genesis,
            cut2_account_root=cut2_account_root,
            ordered_contribution_keys=ordered_contribution_keys,
            completeness_account=completeness_account,
            source_bytes=source_bytes,
        )
    if profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_HEADING_CONSTRUCTION:
        return _produce_heading_construction_account(
            request,
            genesis,
            cut2_account_root=cut2_account_root,
            ordered_contribution_keys=ordered_contribution_keys,
            completeness_account=completeness_account,
            source_bytes=source_bytes,
        )
    if profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_HEADING_TOPIC_RELATION:
        return _produce_heading_topic_relation_account(
            request,
            genesis,
            cut2_account_root=cut2_account_root,
            ordered_contribution_keys=ordered_contribution_keys,
            completeness_account=completeness_account,
            source_bytes=source_bytes,
        )
    if profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SIGNATORY_IDENTITY:
        return _produce_signatory_identity_account(
            request,
            genesis,
            cut2_account_root=cut2_account_root,
            ordered_contribution_keys=ordered_contribution_keys,
            completeness_account=completeness_account,
            source_bytes=source_bytes,
        )
    if profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_WORK_TITLE:
        return _produce_work_title_account(
            request,
            genesis,
            cut2_account_root=cut2_account_root,
            ordered_contribution_keys=ordered_contribution_keys,
            completeness_account=completeness_account,
            source_bytes=source_bytes,
        )
    if profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_PRELIMINARY_CITATION:
        return _produce_preliminary_citation_account(
            request,
            genesis,
            cut2_account_root=cut2_account_root,
            ordered_contribution_keys=ordered_contribution_keys,
            completeness_account=completeness_account,
            source_bytes=source_bytes,
        )
    if profile_id in (
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V2,
    ):
        return _produce_source_construction_account(
            request,
            genesis,
            cut2_account_root=cut2_account_root,
            ordered_contribution_keys=ordered_contribution_keys,
            completeness_account=completeness_account,
            source_bytes=source_bytes,
            active_profile=profile_id,
        )
    if profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY:
        dependencies = _grid_dependencies(request, source_bytes, completeness_account)
        if dependencies.diagnostics == () and dependencies.source_bytes is not None and dependencies.j4 is not None:
            return _produce_j3_received_account(
                request,
                genesis,
                cut2_account_root=cut2_account_root,
                ordered_contribution_keys=ordered_contribution_keys,
                completeness_account=completeness_account,
                source_bytes=source_bytes,
            )
    atoms = reconstruct_coverage_atoms(request)
    occurrences: list[TemporalApplicabilityClaimOccurrence] = []
    dispositions: list[AtomDispositionRow] = []
    residuals: list[NamedResidualRow] = []
    span_records: tuple[SpanRelationDispositionRecord, ...] = ()
    span_supersession: SpanSupersessionRecord | None = None

    for atom in atoms:
        text = _atom_text(request, atom)
        clauses = _observe_meta_clauses(text)
        admitted = _admit_temporal_occurrences(
            clauses,
            atom=atom,
            text=text,
            admit_expiry=_same_act_expiry_admitted(request),
        )
        occurrences.extend(admitted)
        rows, named = _dispose_atom_relations(
            atom=atom,
            text=text,
            admitted_for_atom=admitted,
        )
        dispositions.extend(rows)
        residuals.extend(named)

    inline_source_scope_root: str | None = None
    if profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_F9_PREMISES:
        dispositions = _apply_f9_premises(
            request,
            atoms,
            dispositions,
            tuple(occurrences),
        )
        active_profile = FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_F9_PREMISES
    elif profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_J2_GROUPING_SECTION_LABEL:
        dispositions = _apply_j2_grouping_section_label(
            request,
            atoms,
            dispositions,
            tuple(occurrences),
        )
        active_profile = FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_J2_GROUPING_SECTION_LABEL
    elif profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_F9_J2_PROFILE_CONJUNCTION:
        dispositions = _apply_f9_then_j2_profile_conjunction(
            request,
            atoms,
            dispositions,
            tuple(occurrences),
        )
        active_profile = FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_F9_J2_PROFILE_CONJUNCTION
    elif profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY:
        dispositions = _apply_f9_then_j2_profile_conjunction(
            request,
            atoms,
            dispositions,
            tuple(occurrences),
        )
        active_profile = FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY
    elif profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_DISPOSITION:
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
    elif (
        profile_id
        == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_PLAIN_SECTION_SOURCE_SCOPE
    ):
        if source_scope is None:
            raise ValueError(
                "plain-section source-scope FPCP requires its qualified source scope"
            )
        dispositions = _apply_f9_then_j2_profile_conjunction(
            request,
            atoms,
            dispositions,
            tuple(occurrences),
        )
        dispositions = _apply_plain_section_source_scope_overlay(
            request,
            atoms,
            dispositions,
            source_scope,
        )
        # The plain-section source-scope profile still needs the §8
        # commencement-grouping lemma: a simple act-wide fixed-date
        # commencement is not a genesis grouping dependency. Without this
        # call the grouping row stays residual and the plain-direct-section
        # programme closure is withheld even though the temporal claim was
        # admitted.
        dispositions = _apply_commencement_grouping_lemma(
            request,
            atoms,
            dispositions,
            tuple(occurrences),
        )
        active_profile = (
            FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_PLAIN_SECTION_SOURCE_SCOPE
        )
    elif (
        profile_id
        == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_PLAIN_SECTION_RICH_SOURCE_SCOPE
    ):
        if source_scope is None:
            raise ValueError(
                "plain-section rich source-scope FPCP requires its qualified source scope"
            )
        from lawvm.finland.enactment_genesis.rich_inline_source_scope import (
            apply_inline_source_scope_overlay,
            produce_inline_source_scope_evidence,
        )

        dispositions = _apply_f9_then_j2_profile_conjunction(
            request,
            atoms,
            dispositions,
            tuple(occurrences),
        )
        dispositions = _apply_plain_section_source_scope_overlay(
            request,
            atoms,
            dispositions,
            source_scope,
        )
        inline_evidence = produce_inline_source_scope_evidence(
            request, genesis
        )
        dispositions = apply_inline_source_scope_overlay(
            request,
            atoms,
            dispositions,
            inline_evidence,
        )
        dispositions = _apply_commencement_grouping_lemma(
            request,
            atoms,
            dispositions,
            tuple(occurrences),
        )
        inline_source_scope_root = inline_evidence.evidence_root
        active_profile = (
            FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_PLAIN_SECTION_RICH_SOURCE_SCOPE
        )
    else:
        active_profile = FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST

    return _assemble_fpcp_account(
        request,
        genesis,
        cut2_account_root=cut2_account_root,
        ordered_contribution_keys=ordered_contribution_keys,
        active_profile=active_profile,
        atoms=atoms,
        occurrences=occurrences,
        dispositions=dispositions,
        residuals=residuals,
        span_records=span_records,
        span_supersession=span_supersession,
        inline_source_scope_root=inline_source_scope_root,
    )


def _member_empty_coverage_root(
    *,
    relation_id: str,
    empty_na_proposition_id: str,
    coverage_account_root: str,
    relevant_claim_count: int,
    blocking_unknown_count: int,
    member_cut2_root: str | None,
    member_keys: tuple[str, ...],
) -> str:
    if member_cut2_root is None:
        return empty_claim_coverage_root_for(
            relation_id=relation_id, empty_na_proposition_id=empty_na_proposition_id,
            coverage_account_root=coverage_account_root, relevant_claim_count=relevant_claim_count,
            blocking_unknown_count=blocking_unknown_count,
        )
    return leaf_hash("fi.fpcp.original_body.empty_coverage.v1", {
        "relation": relation_id, "proposition": empty_na_proposition_id,
        "source_coverage": coverage_account_root, "member_cut2": member_cut2_root,
        "member_keys": list(member_keys), "relevant": relevant_claim_count,
        "blocking": blocking_unknown_count,
    })


def _assemble_fpcp_account(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    *,
    cut2_account_root: str,
    ordered_contribution_keys: tuple[str, ...],
    active_profile: str,
    atoms: tuple[CoverageAtom, ...],
    occurrences: list[TemporalApplicabilityClaimOccurrence],
    dispositions: list[AtomDispositionRow],
    residuals: list[NamedResidualRow],
    span_records: tuple[SpanRelationDispositionRecord, ...],
    span_supersession: SpanSupersessionRecord | None,
    table_extensions: tuple[GridEvidenceExtensionV1, ...] = (),
    payment_list_extensions: tuple[ListEvidenceExtensionV1, ...] = (),
    heading_construction_rows: tuple[DispositionHashRow, ...] = (),
    member_assignments: "tuple[FragmentCandidateAssignmentRow, ...] | None" = None,
    inline_source_scope_root: str | None = None,
) -> FragmentProgrammeClaimAccount:
    """Shared canonical rollup; supplies no table meaning or relation decision."""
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
    commencement_act_wide = tuple(
        occ
        for occ in act_wide
        if occ.expression_kind
        in (
            TemporalExpressionKind.ACT_LEVEL_FIXED_DATE_COMMENCEMENT,
            TemporalExpressionKind.MEMBER_LOCAL_FIXED_DATE_COMMENCEMENT,
        )
    )
    attachment: ActLevelAttachment | None = None
    if commencement_act_wide:
        roots = tuple(
            occ.occurrence_evidence_root for occ in commencement_act_wide
        )
        attachment = ActLevelAttachment(
            attached_occurrence_ids=tuple(
                occ.occurrence_id for occ in commencement_act_wide
            ),
            attached_occurrence_evidence_roots=roots,
            attachment_evidence_root=attachment_evidence_root_for(attached_occurrence_evidence_roots=roots),
        )

    member_source = genesis.bounded_plain_section_content_bank.contributions if member_assignments is None else member_assignments
    contrib_by_key = {row.contribution_key: row for row in member_source}
    if any(key not in contrib_by_key for key in ordered_contribution_keys):
        raise GridSourceUnavailableError("fpcp_member_context_unavailable_for_profile")
    bundles: list[MemberTemporalClaimBundle] = []
    for key in ordered_contribution_keys:
        contrib = contrib_by_key[key]
        member_id = f"fragment_member:{key}"
        # Act-wide commencement binds every fragment member (M2).
        bound = list(commencement_act_wide)
        # Member-local admissions targeting this contribution (if any).
        for occ in occurrences:
            if occ.target_binding.kind is BindingKind.NAMED_PROVISION and occ not in bound:
                # First profile: retain for inspection; composition still
                # requires exact provision match — leave unbound unless the
                # contribution key embeds the provision ref.
                if occ.target_binding.provision_ref and occ.target_binding.provision_ref in key:
                    bound.append(occ)
        blocking = any(occ.disposition is OccurrenceDisposition.RESIDUAL_BLOCKS_CLOSURE for occ in bound)
        admitted_count = sum(1 for occ in bound if occ.disposition is OccurrenceDisposition.ADMITTED_FIXED_DATE)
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
                empty_na_proposition_id=(FPCP_ORIGINAL_BODY_EMPTY_NA_V1 if member_assignments is not None else FPCP_EMPTY_NA_EQUIVALENCE_V1),
                coverage_account_root=coverage_root,
                relevant_claim_count=0,
                blocking_unknown_count=0,
                coverage_root=_member_empty_coverage_root(
                    relation_id=relation,
                    empty_na_proposition_id=(FPCP_ORIGINAL_BODY_EMPTY_NA_V1 if member_assignments is not None else FPCP_EMPTY_NA_EQUIVALENCE_V1),
                    coverage_account_root=coverage_root,
                    relevant_claim_count=0,
                    blocking_unknown_count=0,
                    member_cut2_root=cut2_account_root if member_assignments is not None else None,
                    member_keys=ordered_contribution_keys,
                ),
            )
            empty_covs.append(cert)

    grouping_cov = next(
        (c for c in empty_covs if c.relation_id == GENESIS_GROUPING_DEPENDENCY_POPULATION),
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
        and all(b.composition_result is MemberCompositionResult.SINGLE_ADMITTED_APPLICABLE for b in bundles)
        and _blocking_unknown_count(TEMPORAL_APPLICABILITY_POPULATION) == 0
        and not named_residuals
    )
    grouping_complete = (
        grouping.disposition is GroupingArmDisposition.EVIDENCED_EMPTY_NA and grouping.empty_coverage is not None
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
        occurrence_evidence_roots=tuple(occ.occurrence_evidence_root for occ in occurrences),
        member_summary_roots=tuple(b.summary_evidence_root for b in bundles),
        attachment_evidence_root=(None if attachment is None else attachment.attachment_evidence_root),
        grouping_disposition=grouping.disposition,
        grouping_evidence_root=grouping.grouping_evidence_root,
        residual_roots=tuple(r.residual_root for r in named_residuals),
        coverage_account_root=coverage_root,
        empty_coverage_roots=tuple(c.coverage_root for c in empty_covs),
        outcome=outcome,
        span_disposition_records=span_records,
        span_supersession=span_supersession,
        table_extensions=table_extensions,
        payment_list_extensions=payment_list_extensions,
        heading_construction_rows=heading_construction_rows,
        inline_source_scope_root=inline_source_scope_root,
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
        table_extensions=table_extensions,
        payment_list_extensions=payment_list_extensions,
        inline_source_scope_root=inline_source_scope_root,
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
    source_scope: "OriginalSourceScopeComputation | None" = None,
    body_cut2: "FragmentElaborationComputation | None" = None,
    body_original: "WholeWorkOriginalConsumption | None" = None,
) -> tuple[FpcpCheckViolation, ...]:
    """Re-derive horizon/atoms/payloads/bindings/certs; refuse forgeries."""
    if account.profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V5:
        if body_cut2 is None or body_original is None:
            return (FpcpCheckViolation.SUBJECT_MISMATCH,)
        if not _original_body_subject_matches(cut2_account_root, ordered_contribution_keys, body_cut2, body_original):
            return (FpcpCheckViolation.SUBJECT_MISMATCH,)
        return _check_original_body_claim_account(
            request, genesis, account, body_cut2, body_original,
            source_bytes=source_bytes, completeness_account=completeness_account,
        )
    if account.profile_id in (FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V3, FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4):
        return _check_source_revision_rich_account(
            request, genesis, account,
            cut2_account_root=cut2_account_root,
            ordered_contribution_keys=ordered_contribution_keys,
            completeness_account=completeness_account,
            source_bytes=source_bytes,
        )
    if account.profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_PAYMENT_LIST_EVIDENCE:
        return _check_payment_list_evidence_account(
            request,
            genesis,
            account,
            cut2_account_root=cut2_account_root,
            ordered_contribution_keys=ordered_contribution_keys,
            completeness_account=completeness_account,
            source_bytes=source_bytes,
        )
    if account.profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_EVIDENCE:
        return _check_table_evidence_account(
            request,
            genesis,
            account,
            cut2_account_root=cut2_account_root,
            ordered_contribution_keys=ordered_contribution_keys,
            completeness_account=completeness_account,
            source_bytes=source_bytes,
        )
    if account.profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_EVIDENCE:
        return _check_table_list_evidence_account(
            request,
            genesis,
            account,
            cut2_account_root=cut2_account_root,
            ordered_contribution_keys=ordered_contribution_keys,
            completeness_account=completeness_account,
            source_bytes=source_bytes,
        )
    if account.profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_HEADING_CONSTRUCTION:
        return _check_heading_construction_account(
            request,
            genesis,
            account,
            cut2_account_root=cut2_account_root,
            ordered_contribution_keys=ordered_contribution_keys,
            completeness_account=completeness_account,
            source_bytes=source_bytes,
        )
    if account.profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_HEADING_TOPIC_RELATION:
        return _check_heading_topic_relation_account(
            request,
            genesis,
            account,
            cut2_account_root=cut2_account_root,
            ordered_contribution_keys=ordered_contribution_keys,
            completeness_account=completeness_account,
            source_bytes=source_bytes,
        )
    if account.profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SIGNATORY_IDENTITY:
        return _check_signatory_identity_account(
            request,
            genesis,
            account,
            cut2_account_root=cut2_account_root,
            ordered_contribution_keys=ordered_contribution_keys,
            completeness_account=completeness_account,
            source_bytes=source_bytes,
        )
    if account.profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_WORK_TITLE:
        return _check_work_title_account(
            request,
            genesis,
            account,
            cut2_account_root=cut2_account_root,
            ordered_contribution_keys=ordered_contribution_keys,
            completeness_account=completeness_account,
            source_bytes=source_bytes,
        )
    if account.profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_PRELIMINARY_CITATION:
        return _check_preliminary_citation_account(
            request,
            genesis,
            account,
            cut2_account_root=cut2_account_root,
            ordered_contribution_keys=ordered_contribution_keys,
            completeness_account=completeness_account,
            source_bytes=source_bytes,
        )
    if account.profile_id in (
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V2,
    ):
        return _check_source_construction_account(
            request,
            genesis,
            account,
            cut2_account_root=cut2_account_root,
            ordered_contribution_keys=ordered_contribution_keys,
            completeness_account=completeness_account,
            source_bytes=source_bytes,
        )
    if (
        account.profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY
        and account.table_extensions
        and account.payment_list_extensions
    ):
        return _check_j3_received_account(
            request,
            genesis,
            account,
            cut2_account_root=cut2_account_root,
            ordered_contribution_keys=ordered_contribution_keys,
            completeness_account=completeness_account,
            source_bytes=source_bytes,
        )
    violations: list[FpcpCheckViolation] = []
    if account.payment_list_extensions:
        violations.append(FpcpCheckViolation.PAYMENT_LIST_EVIDENCE_MALFORMED)
    if account.table_extensions:
        violations.append(FpcpCheckViolation.TABLE_EVIDENCE_MALFORMED)

    if account.profile_id not in (
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_F9_PREMISES,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_J2_GROUPING_SECTION_LABEL,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_F9_J2_PROFILE_CONJUNCTION,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_DISPOSITION,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_PLAIN_SECTION_SOURCE_SCOPE,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_PLAIN_SECTION_RICH_SOURCE_SCOPE,
    ):
        violations.append(FpcpCheckViolation.PROFILE_MISMATCH)

    if (
        account.work_id != request.work_id
        or account.bound_bss_claim_root != request.bound_bss_claim_root
        or account.bound_bss_source_set_root != request.bound_bss_source_set_root
        or account.int_p_bank_root != genesis.bounded_plain_section_content_bank.bank_root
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
        for occ in _admit_temporal_occurrences(
            _observe_meta_clauses(text),
            atom=atom,
            text=text,
            admit_expiry=_same_act_expiry_admitted(request),
        ):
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
            occ for occ in readmitted.values() if occ.syntax_witness.coverage_atom_id == atom.atom_id
        )
        rows, _named = _dispose_atom_relations(
            atom=atom,
            text=text,
            admitted_for_atom=admitted_for_atom,
        )
        baseline_rows.extend(rows)
    if account.profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_F9_PREMISES:
        baseline_rows = _apply_f9_premises(
            request,
            expected_atoms,
            baseline_rows,
            tuple(readmitted.values()),
        )
    elif account.profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_J2_GROUPING_SECTION_LABEL:
        baseline_rows = _apply_j2_grouping_section_label(
            request,
            expected_atoms,
            baseline_rows,
            tuple(readmitted.values()),
        )
    elif account.profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_F9_J2_PROFILE_CONJUNCTION:
        baseline_rows = _apply_f9_then_j2_profile_conjunction(
            request,
            expected_atoms,
            baseline_rows,
            tuple(readmitted.values()),
        )
    elif account.profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY:
        baseline_rows = _apply_f9_then_j2_profile_conjunction(
            request,
            expected_atoms,
            baseline_rows,
            tuple(readmitted.values()),
        )
    elif account.profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_DISPOSITION:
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
    elif account.profile_id in (
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_PLAIN_SECTION_SOURCE_SCOPE,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_PLAIN_SECTION_RICH_SOURCE_SCOPE,
    ):
        if source_scope is None:
            violations.append(FpcpCheckViolation.PROFILE_MISMATCH)
        else:
            baseline_rows = _apply_f9_then_j2_profile_conjunction(
                request,
                expected_atoms,
                baseline_rows,
                tuple(readmitted.values()),
            )
            baseline_rows = _apply_plain_section_source_scope_overlay(
                request,
                expected_atoms,
                baseline_rows,
                source_scope,
            )
            if (
                account.profile_id
                == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_PLAIN_SECTION_RICH_SOURCE_SCOPE
            ):
                from lawvm.finland.enactment_genesis.rich_inline_source_scope import (
                    apply_inline_source_scope_overlay,
                    produce_inline_source_scope_evidence,
                )

                inline_evidence = produce_inline_source_scope_evidence(
                    request, genesis
                )
                if not inline_evidence.bindings:
                    violations.append(FpcpCheckViolation.PROFILE_MISMATCH)
                if account.inline_source_scope_root != inline_evidence.evidence_root:
                    violations.append(FpcpCheckViolation.ATOM_TOTALITY)
                baseline_rows = apply_inline_source_scope_overlay(
                    request,
                    expected_atoms,
                    baseline_rows,
                    inline_evidence,
                )
            baseline_rows = _apply_commencement_grouping_lemma(
                request,
                expected_atoms,
                baseline_rows,
                tuple(readmitted.values()),
            )
    expected_dispositions: dict[tuple[str, str], AtomDispositionRow] = {}
    for row in baseline_rows:
        expected_dispositions[(row.atom_id, row.relation_id)] = row

    f9_profile = account.profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_F9_PREMISES
    j2_profile = account.profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_J2_GROUPING_SECTION_LABEL
    conjunction_profile = account.profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_F9_J2_PROFILE_CONJUNCTION
    successor_profile = account.profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY
    span_profile = account.profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_DISPOSITION
    plain_scope_profile = account.profile_id in (
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_PLAIN_SECTION_SOURCE_SCOPE,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_PLAIN_SECTION_RICH_SOURCE_SCOPE,
    )
    for row in account.atom_dispositions:
        expected_row = expected_dispositions.get((row.atom_id, row.relation_id))
        # H-KIND-OLD: relation_span_accounted is successor-only.
        if row.disposition is AtomDispositionKind.RELATION_SPAN_ACCOUNTED and not span_profile:
            violations.append(FpcpCheckViolation.ATOM_TOTALITY)
            continue
        claimed_irrel = row.disposition is AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM
        if claimed_irrel:
            text = atom_text_by_id.get(row.atom_id)
            if row.irrelevance_rule_id == FPCP_IRREL_EMPTY_CHANNEL_V1:
                # §3.3.4 premises: empty-channel ⇒ stripped reconstructed text
                # is empty. Refuse invented emptiness on nonempty atoms.
                if text is None or text.strip():
                    violations.append(FpcpCheckViolation.IRRELEVANCE_LEMMA)
            elif f9_profile and row.irrelevance_rule_id in _F9_PREMISE_RULE_IDS:
                # Membership is not authority. The expected-row comparison
                # below refuses a citation the recomputation does not reproduce.
                pass
            elif (
                j2_profile
                and row.relation_id == GENESIS_GROUPING_DEPENDENCY_POPULATION
                and row.irrelevance_rule_id == FPCP_IRREL_GROUPING_SECTION_LABEL_LEAF_V1
            ):
                # Grouping row only. Expected-row comparison refuses a
                # citation this overlay does not recompute.
                pass
            elif conjunction_profile and _conjunction_firing_set_membership(row):
                # Membership is not authority. The expected-row comparison
                # below refuses a citation the composition does not reproduce.
                pass
            elif successor_profile and _conjunction_firing_set_membership(row):
                # Same firing set. Not a second copy of the membership function.
                pass
            elif span_profile and _conjunction_firing_set_membership(row):
                # Span profile inherits the F9/J2 firing set from the overlays.
                pass
            elif (
                span_profile
                and row.relation_id == GENESIS_GROUPING_DEPENDENCY_POPULATION
                and row.irrelevance_rule_id == FPCP_IRREL_GROUPING_ADMITTED_FIXED_DATE_COMMENCEMENT_V1
            ):
                # Lemma citation. Expected-row comparison is authority.
                pass
            elif (
                plain_scope_profile
                and _conjunction_firing_set_membership(row)
            ):
                # The plain-section profile inherits the F9/J2 firing set.
                # Expected-row comparison remains authority.
                pass
            elif (
                plain_scope_profile
                and row.irrelevance_rule_id
                in (
                    FPCP_IRREL_DOCUMENT_IDENTITY_V1,
                    FPCP_IRREL_SIGNING_ISSUANCE_V1,
                    FPCP_IRREL_CONCLUSIONS_FRAME_V1,
                    FPCP_IRREL_PLAIN_BODY_NO_META_CLAUSE_V1,
                    FPCP_IRREL_PLAIN_BODY_NO_GROUPING_CUE_V1,
                    FPCP_IRREL_PREAMBLE_NO_META_CLAUSE_V1,
                    FPCP_IRREL_SECTION_HEADING_NO_CLAIM_V1,
                    FPCP_IRREL_PARAGRAPH_NUM_MARKER_V1,
                    FPCP_IRREL_SCOPE_ONLY_APPLICABILITY_V1,
                )
            ):
                # Named documentary construction. Expected-row comparison is
                # authority; the rule alone does not qualify the atom.
                pass
            elif (
                plain_scope_profile
                and row.relation_id == GENESIS_GROUPING_DEPENDENCY_POPULATION
                and row.irrelevance_rule_id
                == FPCP_IRREL_GROUPING_ADMITTED_FIXED_DATE_COMMENCEMENT_V1
            ):
                # The plain-section profile inherits the F9/J2 commencement
                # grouping lemma. Expected-row comparison is authority.
                pass
            else:
                violations.append(FpcpCheckViolation.IRRELEVANCE_LEMMA)
        if row.disposition is AtomDispositionKind.COMPLETELY_CONSUMED_BY_ADMITTED_PRODUCTIONS and (
            row.consumed_span_start is None or row.consumed_span_end is None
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
            or row.retained_classification != expected_row.retained_classification
        ):
            if claimed_irrel or expected_row.disposition is AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM:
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
    contrib_by_key = {row.contribution_key: row for row in genesis.bounded_plain_section_content_bank.contributions}
    act_wide_roots = tuple(
        occ.occurrence_evidence_root
        for occ in account.temporal_occurrences
        if occ.target_binding.kind is BindingKind.ACT_WIDE
        and occ.disposition is OccurrenceDisposition.ADMITTED_FIXED_DATE
        and occ.expression_kind
        in (
            TemporalExpressionKind.ACT_LEVEL_FIXED_DATE_COMMENCEMENT,
            TemporalExpressionKind.MEMBER_LOCAL_FIXED_DATE_COMMENCEMENT,
        )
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
            or bundle.source_section_occurrence_id != contrib.source_section_occurrence_id
        ):
            violations.append(FpcpCheckViolation.MEMBER_CARDINALITY)
        # Act-wide must bind every member.
        if act_wide_roots and not set(act_wide_roots).issubset(set(bundle.bound_occurrence_evidence_roots)):
            violations.append(FpcpCheckViolation.OCCURRENCE_BINDING)
        admitted = [
            oid
            for oid in bundle.bound_occurrence_ids
            if any(
                o.occurrence_id == oid and o.disposition is OccurrenceDisposition.ADMITTED_FIXED_DATE
                for o in account.temporal_occurrences
            )
        ]
        if bundle.composition_result is MemberCompositionResult.SINGLE_ADMITTED_APPLICABLE:
            if len(admitted) != 1:
                violations.append(FpcpCheckViolation.MEMBER_COMPOSITION)
            if bundle.summary_claim_kind is not SummaryClaimKind.SOURCE_CLAIM_RETAINED:
                violations.append(FpcpCheckViolation.MEMBER_COMPOSITION)
            expected_summary = member_summary_evidence_root_for(
                member_id=bundle.member_id,
                bound_occurrence_evidence_roots=(bundle.bound_occurrence_evidence_roots),
                composition_result=bundle.composition_result,
                summary_claim_kind=bundle.summary_claim_kind,
            )
            if bundle.summary_evidence_root != expected_summary:
                violations.append(FpcpCheckViolation.MEMBER_SUMMARY_ROOT)
        elif bundle.composition_result is MemberCompositionResult.WITHHELD_UNRESOLVED_COMPOSITION:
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
                attached_occurrence_evidence_roots=(att.attached_occurrence_evidence_roots)
            )
            if att.attachment_evidence_root != expected_att:
                violations.append(FpcpCheckViolation.ATTACHMENT_MISMATCH)
            # Member-local empty must not erase attachment.
            if any(
                b.summary_claim_kind is SummaryClaimKind.EVIDENCED_EMPTY_NA and not b.bound_occurrence_evidence_roots
                for b in account.member_bundles
            ):
                violations.append(FpcpCheckViolation.ATTACHMENT_ERASURE)

    # Named residuals must be present when horizon evidence requires them.
    expected_residual_ids: set[str] = set()
    for atom in expected_atoms:
        text = _atom_text(request, atom)
        clauses = _observe_meta_clauses(text)
        named = _named_residual_for_atom(atom=atom, text=text, clauses=clauses)
        if named is not None:
            # A matching stored record confirms only this recomputed exact
            # occurrence. Foreign atoms with the same family id still count.
            if (
                recomputed_span_supersession is not None
                and account.span_supersession == recomputed_span_supersession
                and named.atom_id == recomputed_span_supersession.atom_id
                and named.relation_id == recomputed_span_supersession.relation_id
                and named.residual_id == recomputed_span_supersession.superseded_residual_id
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
            or (cert.relation_id == TEMPORAL_APPLICABILITY_POPULATION and account.temporal_occurrences)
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
    elif account.grouping.disposition is GroupingArmDisposition.WITHHELD_RESIDUAL:
        if account.grouping.empty_coverage is not None:
            violations.append(FpcpCheckViolation.GROUPING_DISPOSITION)
    else:
        violations.append(FpcpCheckViolation.GROUPING_DISPOSITION)

    expected_coverage = coverage_account_root_for(
        atom_roots=tuple(a.atom_root for a in account.coverage_atoms),
        disposition_witness_roots=tuple(d.witness_root for d in account.atom_dispositions),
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
        occurrence_evidence_roots=tuple(o.occurrence_evidence_root for o in account.temporal_occurrences),
        member_summary_roots=tuple(b.summary_evidence_root for b in account.member_bundles),
        attachment_evidence_root=(
            None if account.act_level_attachment is None else account.act_level_attachment.attachment_evidence_root
        ),
        grouping_disposition=account.grouping.disposition,
        grouping_evidence_root=account.grouping.grouping_evidence_root,
        residual_roots=tuple(r.residual_root for r in account.named_residuals),
        coverage_account_root=account.coverage_account_root,
        empty_coverage_roots=tuple(c.coverage_root for c in account.empty_coverages),
        outcome=account.outcome,
        span_disposition_records=account.span_disposition_records,
        span_supersession=account.span_supersession,
        inline_source_scope_root=account.inline_source_scope_root,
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
            b.composition_result is MemberCompositionResult.SINGLE_ADMITTED_APPLICABLE for b in account.member_bundles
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
        and account.grouping.disposition is GroupingArmDisposition.EVIDENCED_EMPTY_NA
        and all(
            b.composition_result is MemberCompositionResult.SINGLE_ADMITTED_APPLICABLE for b in account.member_bundles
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
        if row.relation_id == relation_id and row.disposition in _BLOCKING_ATOM_DISPOSITIONS
    )


def _act_wide_admitted_evidence_roots(
    account: FragmentProgrammeClaimAccount,
) -> tuple[str, ...]:
    return tuple(
        occ.occurrence_evidence_root
        for occ in account.temporal_occurrences
        if occ.target_binding.kind is BindingKind.ACT_WIDE
        and occ.disposition is OccurrenceDisposition.ADMITTED_FIXED_DATE
        and occ.expression_kind
        in (
            TemporalExpressionKind.ACT_LEVEL_FIXED_DATE_COMMENCEMENT,
            TemporalExpressionKind.MEMBER_LOCAL_FIXED_DATE_COMMENCEMENT,
        )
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
        if bundle.contribution_key != key or bundle.member_id != f"fragment_member:{key}":
            return False
        if (
            bundle.composition_result is not MemberCompositionResult.SINGLE_ADMITTED_APPLICABLE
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
    expected = attachment_evidence_root_for(attached_occurrence_evidence_roots=act_wide)
    if attachment.attachment_evidence_root != expected:
        return False
    return all(
        _ordered_roots_include(act_wide, bundle.bound_occurrence_evidence_roots) for bundle in account.member_bundles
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
    expected = _member_empty_coverage_root(
        relation_id=GENESIS_GROUPING_DEPENDENCY_POPULATION,
        empty_na_proposition_id=(FPCP_ORIGINAL_BODY_EMPTY_NA_V1 if account.profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V5 else FPCP_EMPTY_NA_EQUIVALENCE_V1),
        coverage_account_root=account.coverage_account_root,
        relevant_claim_count=0,
        blocking_unknown_count=0,
        member_cut2_root=account.cut2_account_root if account.profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V5 else None,
        member_keys=account.ordered_contribution_keys,
    )
    return (
        coverage.coverage_root == expected
        and _blocking_disposition_count(account, GENESIS_GROUPING_DEPENDENCY_POPULATION) == 0
    )


def _recomputed_account_root(account: FragmentProgrammeClaimAccount) -> str:
    _list = FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_PAYMENT_LIST_EVIDENCE
    _table = FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_EVIDENCE
    _combined = FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_EVIDENCE
    _heading = FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_HEADING_CONSTRUCTION
    _topic = FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_HEADING_TOPIC_RELATION
    _signatory = FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SIGNATORY_IDENTITY
    _work_title = FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_WORK_TITLE
    _preliminary_citation = FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_PRELIMINARY_CITATION
    _source_construction = FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION
    _both = (
        _combined,
        _heading,
        _topic,
        _signatory,
        _work_title,
        _preliminary_citation,
        _source_construction,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V2,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V3,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V5,
    )
    _received_readiness = (
        account.profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY
        and bool(account.table_extensions)
        and bool(account.payment_list_extensions)
    )
    if not _received_readiness:
        if account.payment_list_extensions and account.profile_id not in (_list, *_both):
            return ""
        if account.table_extensions and account.profile_id not in (_table, *_both):
            return ""  # Invalid profile/input; cannot equal a canonical account root.
        if account.table_extensions and account.payment_list_extensions and account.profile_id not in _both:
            return ""
    return fragment_programme_claim_account_root_for(
        profile_id=account.profile_id,
        work_id=account.work_id,
        bound_bss_claim_root=account.bound_bss_claim_root,
        bound_bss_source_set_root=account.bound_bss_source_set_root,
        int_p_bank_root=account.int_p_bank_root,
        cut2_account_root=account.cut2_account_root,
        ordered_contribution_keys=account.ordered_contribution_keys,
        occurrence_evidence_roots=tuple(occ.occurrence_evidence_root for occ in account.temporal_occurrences),
        member_summary_roots=tuple(bundle.summary_evidence_root for bundle in account.member_bundles),
        attachment_evidence_root=(
            None if account.act_level_attachment is None else account.act_level_attachment.attachment_evidence_root
        ),
        grouping_disposition=account.grouping.disposition,
        grouping_evidence_root=account.grouping.grouping_evidence_root,
        residual_roots=tuple(row.residual_root for row in account.named_residuals),
        coverage_account_root=account.coverage_account_root,
        empty_coverage_roots=tuple(cert.coverage_root for cert in account.empty_coverages),
        outcome=account.outcome,
        span_disposition_records=account.span_disposition_records,
        span_supersession=account.span_supersession,
        table_extensions=account.table_extensions,
        payment_list_extensions=account.payment_list_extensions,
        heading_construction_rows=_heading_construction_projection(account.atom_dispositions),
        inline_source_scope_root=account.inline_source_scope_root,
    )


def _exact_checked_account_ready_laws(
    account: FragmentProgrammeClaimAccount,
    *,
    ordered_contribution_keys: tuple[str, ...],
) -> bool:
    """Read readiness laws after this boundary's fresh owning evaluation.

    This is a pure projection inside an immutable computation, not a public
    promotion predicate. The caller must independently receive the exact subject and its root.
    These outcome/coverage laws do not reserialize already checked evidence.
    """
    if (
        account.outcome is not FragmentProgrammeClaimOutcome.PRODUCED
        or account.named_residuals != ()
        or not account.member_bundles
        or not account.temporal_occurrences
        or _blocking_disposition_count(account, TEMPORAL_APPLICABILITY_POPULATION) != 0
        or _blocking_disposition_count(account, GENESIS_GROUPING_DEPENDENCY_POPULATION) != 0
        or not _retained_summary_law(account, ordered_contribution_keys)
        or not _attachment_law(account)
        or not _grouping_empty_coverage_law(account)
    ):
        return False
    return True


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

    The caller tuple is not the checker. A nonempty tuple is false. An empty
    tuple still requires this function to recompute
    ``check_fragment_programme_claims`` for the same request, genesis, and
    account, with source bytes taken from the request, and to find that
    result empty. This recompute is not a cache and not the later
    checked-computation boundary. This function does not store a verdict.
    """
    if account is None or violations:
        return False
    if (
        account.profile_id != FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY
        or account.work_id != request.work_id
        or account.bound_bss_claim_root != request.bound_bss_claim_root
        or account.bound_bss_source_set_root != request.bound_bss_source_set_root
        or account.int_p_bank_root != genesis.bounded_plain_section_content_bank.bank_root
        or account.cut2_account_root != cut2_account_root
        or account.ordered_contribution_keys != ordered_contribution_keys
        or account.account_root != _recomputed_account_root(account)
        or not account.account_root
    ):
        return False
    if not _exact_checked_account_ready_laws(
        account, ordered_contribution_keys=ordered_contribution_keys,
    ):
        return False
    recomputed = check_fragment_programme_claims(
        request,
        genesis,
        account,
        cut2_account_root=cut2_account_root,
        ordered_contribution_keys=ordered_contribution_keys,
        source_bytes=_source_bytes_from_request(request),
    )
    return not recomputed


def compute_fragment_programme_claims(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    *,
    cut2_account_root: str,
    ordered_contribution_keys: tuple[str, ...],
    profile_id: str = FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST,
    completeness_account: "OriginalEnactmentSourceCompletenessAccount | None" = None,
    source_bytes: bytes | None = None,
    source_scope: "OriginalSourceScopeComputation | None" = None,
    body_cut2: "FragmentElaborationComputation | None" = None,
    body_original: "WholeWorkOriginalConsumption | None" = None,
) -> FragmentProgrammeClaimComputation:
    """Produce + independently check; may mark CONTRADICTED on check failure.

    ``profile_id`` defaults to ``/first``. Callers that omit it store that id.
    """
    if profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V5:
        if body_cut2 is None or body_original is None:
            raise GridSourceUnavailableError("original_body_typed_member_subject_required")
        if not _original_body_subject_matches(cut2_account_root, ordered_contribution_keys, body_cut2, body_original):
            raise GridSourceUnavailableError("original_body_member_subject_mismatch")
        return _compute_original_body_claims(
            request, genesis, body_cut2, body_original, source_bytes=source_bytes,
            completeness_account=completeness_account,
        )
    account = produce_fragment_programme_claims(
        request,
        genesis,
        cut2_account_root=cut2_account_root,
        ordered_contribution_keys=ordered_contribution_keys,
        profile_id=profile_id,
        completeness_account=completeness_account,
        source_bytes=source_bytes,
        source_scope=source_scope,
    )
    violations = check_fragment_programme_claims(
        request,
        genesis,
        account,
        cut2_account_root=cut2_account_root,
        ordered_contribution_keys=ordered_contribution_keys,
        completeness_account=completeness_account,
        source_bytes=source_bytes,
        source_scope=source_scope,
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
                occurrence_evidence_roots=tuple(o.occurrence_evidence_root for o in account.temporal_occurrences),
                member_summary_roots=tuple(b.summary_evidence_root for b in account.member_bundles),
                attachment_evidence_root=(
                    None
                    if account.act_level_attachment is None
                    else account.act_level_attachment.attachment_evidence_root
                ),
                grouping_disposition=account.grouping.disposition,
                grouping_evidence_root=account.grouping.grouping_evidence_root,
                residual_roots=tuple(r.residual_root for r in account.named_residuals),
                coverage_account_root=account.coverage_account_root,
                empty_coverage_roots=tuple(c.coverage_root for c in account.empty_coverages),
                outcome=outcome,
                span_disposition_records=account.span_disposition_records,
                span_supersession=account.span_supersession,
                table_extensions=account.table_extensions,
                payment_list_extensions=account.payment_list_extensions,
                inline_source_scope_root=account.inline_source_scope_root,
            ),
            outcome=outcome,
            span_disposition_records=account.span_disposition_records,
            span_supersession=account.span_supersession,
            table_extensions=account.table_extensions,
            payment_list_extensions=account.payment_list_extensions,
            inline_source_scope_root=account.inline_source_scope_root,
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


# ---------------------------------------------------------------------------
# Closed original grant-parameter grids: retained evidence, never a permit.
# JSON mappings below are local, explicit codec preimages, not semantic carriers.
# ---------------------------------------------------------------------------

_GRANT_GRID_GRAMMAR = "fi.original_grant_parameter_grid.v1"
_GRID_CHECKER_VERSION = "fi.fpcp.table_independent_checker.v1"
_GRID_EXTENSION_VERSION = "fi.fpcp.table_evidence_extension.v1"
_GRID_SOURCE_SHA256 = "7e63b4f72a67c55813208b51cb6af4e232a79d90d6e41188aa5f692957163c39"
_GRID_REVISION = "rev:farchive:2023/127:7e63b4f72a67c558"
_GRID_TEMPORAL_RULE = "fpcp_table_grant_parameters_no_text_window_v1"
_GRID_GROUPING_RULE = "fpcp_table_grant_parameters_no_member_edge_v1"


class GridDiagnosticV1(StrEnum):
    DEPENDENCY_UNAVAILABLE = "grid_dependency_unavailable"
    EVIDENCE_MALFORMED = "grid_evidence_malformed"
    SOURCE_BINDING_MISMATCH = "grid_source_binding_mismatch"
    SEMANTIC_MISMATCH = "grid_semantic_mismatch"
    RELATION_MISMATCH = "grid_relation_mismatch"
    FAVORABLE_WITHOUT_PROOF = "grid_favorable_without_proof"


@dataclass(frozen=True, slots=True)
class GridSubjectV1:
    work_id: str
    revision_id: str
    source_sha256: str
    selected_read_root: str
    selected_use_roots: tuple[str, ...]
    base_source_set_root: str
    exact_topology_root: str
    scoped_topology_check_root: str
    request_root: str
    cut2_account_root: str
    int_p_bank_root: str
    ordered_contribution_keys: tuple[str, ...]
    baseline_coverage_root: str
    baseline_account_root: str
    baseline_profile_id: str
    j4_completeness_account_root: str


@dataclass(frozen=True, slots=True)
class ChannelBindingV1:
    atom_id: str
    atom_root: str
    revision_id: str
    unit_id: str
    channel: str
    section_eid: str
    section_occurrence_id: str
    table_occurrence_id: str | None
    row_occurrence_id: str | None
    cell_occurrence_id: str | None
    paragraph_occurrence_id: str
    row_index: int | None
    cell_index: int | None
    text: str
    text_digest: str
    text_length: int
    start: int
    end: int
    empty_kind: Literal["nonempty", "actual_empty"]


@dataclass(frozen=True, slots=True)
class AttributeV1:
    expanded_name: str
    exact_value: str


@dataclass(frozen=True, slots=True)
class SourceLedgerEntryV1:
    occurrence_id: str
    parent_occurrence_id: str | None
    ordinal: int
    node_kind: FrozenSyntaxUnitKind
    expanded_name: str | None
    attributes: tuple[AttributeV1, ...]
    text: str | None
    tail: str | None
    disposition: Literal["bound_channel", "accepted_structural_boundary", "other_owner", "blocking_residual"]
    atom_id: str | None
    owner_or_residual_id: str | None


GridRoleV1 = Literal[
    "lead_in",
    "unit",
    "financing_label",
    "area_label",
    "amount",
    "eligible_area_header",
    "share_header",
    "area_band",
    "share",
]
_GRID_ROLE_KINDS: tuple[GridRoleV1, ...] = (
    "lead_in",
    "unit",
    "financing_label",
    "area_label",
    "amount",
    "eligible_area_header",
    "share_header",
    "area_band",
    "share",
)


@dataclass(frozen=True, slots=True)
class BoundRoleV1:
    role_id: str
    binding_atom_id: str
    start: int
    end: int
    source_text: str
    role: GridRoleV1


@dataclass(frozen=True, slots=True)
class AmountIntersectionV1:
    area_role_id: str
    financing_role_id: str
    amount_role_id: str
    unit_role_id: str
    lead_in_role_id: str


@dataclass(frozen=True, slots=True)
class BandShareV1:
    area_band_role_id: str
    share_role_id: str
    eligible_area_header_role_id: str
    share_header_role_id: str
    lead_in_role_id: str


GridAssociationV1 = AmountIntersectionV1 | BandShareV1


@dataclass(frozen=True, slots=True)
class GrantGridMeaningV1:
    variant: Literal["area_financing_amount", "area_share"]
    grant_modality: Literal["may_grant"]
    subject: Literal["natural_constraint_compensation"]
    roles: tuple[BoundRoleV1, ...]
    associations: tuple[GridAssociationV1, ...]
    interpretation_version: str


@dataclass(frozen=True, slots=True)
class GridDecisionV1:
    relation_id: str
    rule_id: str
    rule_version: int
    records: tuple[SpanRelationDispositionRecord, ...]


@dataclass(frozen=True, slots=True)
class GridCandidateV1:
    subject: GridSubjectV1
    section_eid: str
    section_occurrence_id: str
    table_occurrence_id: str
    grammar_id: str
    bindings: tuple[ChannelBindingV1, ...]
    ledger: tuple[SourceLedgerEntryV1, ...]
    meaning: GrantGridMeaningV1
    decisions: tuple[GridDecisionV1, ...]


@dataclass(frozen=True, slots=True)
class GridRelationResultV1:
    relation_id: str
    rule_id: str
    rule_version: int
    result: Literal["verified", "unsupported", "violation"]
    diagnostics: tuple[GridDiagnosticV1, ...]
    expected_records_root: str | None


@dataclass(frozen=True, slots=True)
class GridCheckReceiptV1:
    checker_subject_root: str
    checker_version: str
    relation_results: tuple[GridRelationResultV1, ...]


@dataclass(frozen=True, slots=True)
class GridEvidenceExtensionV1:
    version: str
    candidate: GridCandidateV1
    source_binding_root: str
    meaning_root: str
    decision_roots: tuple[str, ...]
    producer_root: str
    checker_subject_root: str
    checker_receipt: GridCheckReceiptV1
    checker_root: str
    extension_root: str


@dataclass(frozen=True, slots=True)
class CrosswalkRowV1:
    revision_id: str
    atom_id: str
    unit_id: str
    channel: str
    relation_id: str
    baseline_profile_id: str
    successor_profile_id: str
    baseline_disposition: AtomDispositionRow
    successor_disposition: AtomDispositionRow
    baseline_witness_root: str
    successor_witness_root: str
    baseline_span_records: tuple[SpanRelationDispositionRecord, ...]
    successor_span_records: tuple[SpanRelationDispositionRecord, ...]
    source_binding_root: str | None
    meaning_root: str | None
    producer_decision_root: str | None
    checker_root: str | None
    transition: Literal["unchanged", "checked_grid_successor"]


@dataclass(frozen=True, slots=True)
class CrosswalkV1:
    version: str
    baseline_coverage_root: str
    baseline_account_root: str
    successor_coverage_root: str
    successor_account_root: str
    selected_read_root: str
    exact_topology_root: str
    source_sha256: str
    rows: tuple[CrosswalkRowV1, ...]


def _grid_span_projection(row: SpanRelationDispositionRecord) -> dict[str, object]:
    _grid_require(type(row) is SpanRelationDispositionRecord)
    return {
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


def _grid_row_projection(row: AtomDispositionRow) -> dict[str, object]:
    _grid_require(type(row) is AtomDispositionRow)
    return {
        "atom_id": row.atom_id,
        "relation_id": row.relation_id,
        "disposition": str(row.disposition),
        "irrelevance_rule_id": row.irrelevance_rule_id,
        "residual_id": row.residual_id,
        "consumed_span_start": row.consumed_span_start,
        "consumed_span_end": row.consumed_span_end,
        "witness_root": row.witness_root,
        "retained_classification": row.retained_classification,
    }


def _grid_subject_projection(row: GridSubjectV1) -> dict[str, object]:
    _grid_require(type(row) is GridSubjectV1)
    _grid_require(type(row.selected_use_roots) is tuple)
    _grid_require(type(row.ordered_contribution_keys) is tuple)
    return {
        "work_id": row.work_id,
        "revision_id": row.revision_id,
        "source_sha256": row.source_sha256,
        "selected_read_root": row.selected_read_root,
        "selected_use_roots": list(row.selected_use_roots),
        "base_source_set_root": row.base_source_set_root,
        "exact_topology_root": row.exact_topology_root,
        "scoped_topology_check_root": row.scoped_topology_check_root,
        "request_root": row.request_root,
        "cut2_account_root": row.cut2_account_root,
        "int_p_bank_root": row.int_p_bank_root,
        "ordered_contribution_keys": list(row.ordered_contribution_keys),
        "baseline_coverage_root": row.baseline_coverage_root,
        "baseline_account_root": row.baseline_account_root,
        "baseline_profile_id": row.baseline_profile_id,
        "j4_completeness_account_root": row.j4_completeness_account_root,
    }


def _grid_binding_projection(row: ChannelBindingV1) -> dict[str, object]:
    _grid_require(type(row) is ChannelBindingV1)
    return {
        "atom_id": row.atom_id,
        "atom_root": row.atom_root,
        "revision_id": row.revision_id,
        "unit_id": row.unit_id,
        "channel": row.channel,
        "section_eid": row.section_eid,
        "section_occurrence_id": row.section_occurrence_id,
        "table_occurrence_id": row.table_occurrence_id,
        "row_occurrence_id": row.row_occurrence_id,
        "cell_occurrence_id": row.cell_occurrence_id,
        "paragraph_occurrence_id": row.paragraph_occurrence_id,
        "row_index": row.row_index,
        "cell_index": row.cell_index,
        "text": row.text,
        "text_digest": row.text_digest,
        "text_length": row.text_length,
        "start": row.start,
        "end": row.end,
        "empty_kind": row.empty_kind,
    }


def _grid_attribute_projection(row: AttributeV1) -> dict[str, object]:
    _grid_require(type(row) is AttributeV1)
    return {"expanded_name": row.expanded_name, "exact_value": row.exact_value}


def _grid_ledger_projection(row: SourceLedgerEntryV1) -> dict[str, object]:
    _grid_require(type(row) is SourceLedgerEntryV1)
    _grid_require(type(row.attributes) is tuple)
    return {
        "occurrence_id": row.occurrence_id,
        "parent_occurrence_id": row.parent_occurrence_id,
        "ordinal": row.ordinal,
        "node_kind": str(row.node_kind),
        "expanded_name": row.expanded_name,
        "attributes": [_grid_attribute_projection(a) for a in row.attributes],
        "text": row.text,
        "tail": row.tail,
        "disposition": row.disposition,
        "atom_id": row.atom_id,
        "owner_or_residual_id": row.owner_or_residual_id,
    }


def _grid_role_projection(row: BoundRoleV1) -> dict[str, object]:
    _grid_require(type(row) is BoundRoleV1)
    return {
        "role_id": row.role_id,
        "binding_atom_id": row.binding_atom_id,
        "start": row.start,
        "end": row.end,
        "source_text": row.source_text,
        "role": row.role,
    }


def _grid_association_projection(row: GridAssociationV1) -> dict[str, object]:
    if isinstance(row, AmountIntersectionV1):
        return {
            "kind": "amount_intersection",
            "area_role_id": row.area_role_id,
            "financing_role_id": row.financing_role_id,
            "amount_role_id": row.amount_role_id,
            "unit_role_id": row.unit_role_id,
            "lead_in_role_id": row.lead_in_role_id,
        }
    _grid_require(type(row) is BandShareV1)
    return {
        "kind": "band_share",
        "area_band_role_id": row.area_band_role_id,
        "share_role_id": row.share_role_id,
        "eligible_area_header_role_id": row.eligible_area_header_role_id,
        "share_header_role_id": row.share_header_role_id,
        "lead_in_role_id": row.lead_in_role_id,
    }


def _grid_meaning_projection(row: GrantGridMeaningV1) -> dict[str, object]:
    _grid_require(type(row) is GrantGridMeaningV1)
    _grid_require(type(row.roles) is tuple)
    _grid_require(type(row.associations) is tuple)
    return {
        "variant": row.variant,
        "grant_modality": row.grant_modality,
        "subject": row.subject,
        "roles": [_grid_role_projection(r) for r in row.roles],
        "associations": [_grid_association_projection(a) for a in row.associations],
        "interpretation_version": row.interpretation_version,
    }


def _grid_decision_projection(row: GridDecisionV1) -> dict[str, object]:
    _grid_require(type(row) is GridDecisionV1)
    _grid_require(type(row.records) is tuple)
    return {
        "relation_id": row.relation_id,
        "rule_id": row.rule_id,
        "rule_version": row.rule_version,
        "records": [_grid_span_projection(r) for r in row.records],
    }


def _grid_candidate_projection(row: GridCandidateV1) -> dict[str, object]:
    _grid_require(type(row) is GridCandidateV1)
    _grid_require(type(row.bindings) is tuple)
    _grid_require(type(row.ledger) is tuple)
    _grid_require(type(row.decisions) is tuple)
    return {
        "subject": _grid_subject_projection(row.subject),
        "section_eid": row.section_eid,
        "section_occurrence_id": row.section_occurrence_id,
        "table_occurrence_id": row.table_occurrence_id,
        "grammar_id": row.grammar_id,
        "bindings": [_grid_binding_projection(b) for b in row.bindings],
        "ledger": [_grid_ledger_projection(e) for e in row.ledger],
        "meaning": _grid_meaning_projection(row.meaning),
        "decisions": [_grid_decision_projection(d) for d in row.decisions],
    }


def _grid_result_projection(row: GridRelationResultV1) -> dict[str, object]:
    _grid_require(type(row) is GridRelationResultV1 and type(row.diagnostics) is tuple)
    return {
        "relation_id": row.relation_id,
        "rule_id": row.rule_id,
        "rule_version": row.rule_version,
        "result": row.result,
        "diagnostics": [str(d) for d in row.diagnostics],
        "expected_records_root": row.expected_records_root,
    }


def _grid_receipt_projection(row: GridCheckReceiptV1) -> dict[str, object]:
    _grid_require(type(row) is GridCheckReceiptV1)
    _grid_require(type(row.relation_results) is tuple)
    return {
        "checker_subject_root": row.checker_subject_root,
        "checker_version": row.checker_version,
        "relation_results": [_grid_result_projection(r) for r in row.relation_results],
    }


class GridEvidenceExtensionProjection(TypedDict):
    version: str
    candidate: dict[str, object]
    source_binding_root: str
    meaning_root: str
    decision_roots: list[str]
    producer_root: str
    checker_subject_root: str
    checker_receipt: dict[str, object]
    checker_root: str
    extension_root: str


def grid_evidence_extension_projection(
    row: GridEvidenceExtensionV1,
) -> GridEvidenceExtensionProjection:
    """Exact closed hash/wire projection; no reflection or normalization."""
    _grid_require(type(row) is GridEvidenceExtensionV1)
    _grid_require(type(row.decision_roots) is tuple)
    return {
        "version": row.version,
        "candidate": _grid_candidate_projection(row.candidate),
        "source_binding_root": row.source_binding_root,
        "meaning_root": row.meaning_root,
        "decision_roots": list(row.decision_roots),
        "producer_root": row.producer_root,
        "checker_subject_root": row.checker_subject_root,
        "checker_receipt": _grid_receipt_projection(row.checker_receipt),
        "checker_root": row.checker_root,
        "extension_root": row.extension_root,
    }


class GridSourceUnavailableError(ValueError):
    """INCOMPLETE: actual source bytes are unavailable; no baseline is invented."""

    diagnostic = GridDiagnosticV1.DEPENDENCY_UNAVAILABLE
    status = "INCOMPLETE"


class GridEvidenceDecodeError(ValueError):
    """Typed-boundary failure: no receipt or receipt root can be constructed."""


@dataclass(frozen=True, slots=True)
class GridEvidenceDecodingV1:
    evidence: GridEvidenceExtensionV1 | None
    violations: tuple[FpcpCheckViolation, ...]


def _grid_require(condition: bool) -> None:
    if not condition:
        raise GridEvidenceDecodeError("fpcp_table_evidence_malformed")


def _grid_object(value: object, keys: str) -> dict[str, object]:
    # Local decoding workspace only; never returned as a semantic value.
    _grid_require(type(value) is dict)
    if not isinstance(value, dict):
        raise GridEvidenceDecodeError("object_required")
    _grid_require(set(value) == set(keys.split()))
    return cast(dict[str, object], value)  # Exact mapping checked at codec boundary.


def _grid_string(value: object) -> str:
    _grid_require(type(value) is str)
    if not isinstance(value, str):
        raise GridEvidenceDecodeError("string_required")
    _grid_require(len(value) <= 100_000 and not any(0xD800 <= ord(c) <= 0xDFFF for c in value))
    return value


def _grid_nullable_string(value: object) -> str | None:
    return None if value is None else _grid_string(value)


def _grid_integer(value: object) -> int:
    _grid_require(type(value) is int)
    if not isinstance(value, int):
        raise GridEvidenceDecodeError("integer_required")
    _grid_require(0 <= value <= 1_000_000)
    return value


def _grid_nullable_integer(value: object) -> int | None:
    return None if value is None else _grid_integer(value)


def _grid_boolean(value: object) -> bool:
    _grid_require(type(value) is bool)
    if not isinstance(value, bool):
        raise GridEvidenceDecodeError("boolean_required")
    return value


def _grid_array(value: object) -> list[object]:
    _grid_require(type(value) is list)
    if not isinstance(value, list):
        raise GridEvidenceDecodeError("array_required")
    _grid_require(len(value) <= 5_000)
    return cast(list[object], value)  # Exact array checked at codec boundary.


def _grid_choice[T: str](value: object, choices: tuple[T, ...]) -> T:
    _grid_require(type(value) is str)
    for choice in choices:
        if value == choice:
            return choice
    raise GridEvidenceDecodeError("unknown_discriminator")


def _grid_root(value: object) -> str:
    root = _grid_string(value)
    _grid_require(len(root) == 71 and root.startswith("sha256:") and all(c in "0123456789abcdef" for c in root[7:]))
    return root


def _grid_decode_subject(value: object) -> GridSubjectV1:
    d = _grid_object(
        value,
        "work_id revision_id source_sha256 selected_read_root selected_use_roots base_source_set_root exact_topology_root scoped_topology_check_root request_root cut2_account_root int_p_bank_root ordered_contribution_keys baseline_coverage_root baseline_account_root baseline_profile_id j4_completeness_account_root",
    )
    sha = _grid_string(d["source_sha256"])
    _grid_require(len(sha) == 64 and all(c in "0123456789abcdef" for c in sha))
    return GridSubjectV1(
        work_id=_grid_string(d["work_id"]),
        revision_id=_grid_string(d["revision_id"]),
        source_sha256=sha,
        selected_read_root=_grid_root(d["selected_read_root"]),
        selected_use_roots=tuple(_grid_root(r) for r in _grid_array(d["selected_use_roots"])),
        base_source_set_root=_grid_root(d["base_source_set_root"]),
        exact_topology_root=_grid_root(d["exact_topology_root"]),
        scoped_topology_check_root=_grid_root(d["scoped_topology_check_root"]),
        request_root=_grid_root(d["request_root"]),
        cut2_account_root=_grid_root(d["cut2_account_root"]),
        int_p_bank_root=_grid_root(d["int_p_bank_root"]),
        ordered_contribution_keys=tuple(_grid_string(k) for k in _grid_array(d["ordered_contribution_keys"])),
        baseline_coverage_root=_grid_root(d["baseline_coverage_root"]),
        baseline_account_root=_grid_root(d["baseline_account_root"]),
        baseline_profile_id=_grid_string(d["baseline_profile_id"]),
        j4_completeness_account_root=_grid_root(d["j4_completeness_account_root"]),
    )


def _grid_decode_binding(value: object) -> ChannelBindingV1:
    d = _grid_object(
        value,
        "atom_id atom_root revision_id unit_id channel section_eid section_occurrence_id table_occurrence_id row_occurrence_id cell_occurrence_id paragraph_occurrence_id row_index cell_index text text_digest text_length start end empty_kind",
    )
    binding = ChannelBindingV1(
        atom_id=_grid_string(d["atom_id"]),
        atom_root=_grid_root(d["atom_root"]),
        revision_id=_grid_string(d["revision_id"]),
        unit_id=_grid_string(d["unit_id"]),
        channel=_grid_choice(d["channel"], ("element_text",)),
        section_eid=_grid_string(d["section_eid"]),
        section_occurrence_id=_grid_string(d["section_occurrence_id"]),
        table_occurrence_id=_grid_nullable_string(d["table_occurrence_id"]),
        row_occurrence_id=_grid_nullable_string(d["row_occurrence_id"]),
        cell_occurrence_id=_grid_nullable_string(d["cell_occurrence_id"]),
        paragraph_occurrence_id=_grid_string(d["paragraph_occurrence_id"]),
        row_index=_grid_nullable_integer(d["row_index"]),
        cell_index=_grid_nullable_integer(d["cell_index"]),
        text=_grid_string(d["text"]),
        text_digest=_grid_string(d["text_digest"]),
        text_length=_grid_integer(d["text_length"]),
        start=_grid_integer(d["start"]),
        end=_grid_integer(d["end"]),
        empty_kind=_grid_choice(d["empty_kind"], ("nonempty", "actual_empty")),
    )
    # Retained full-channel intervals are decidable without selected bytes.
    # Actual source correspondence remains a separate stage-3 obligation.
    _grid_require(binding.start == 0 and binding.end == binding.text_length == len(binding.text))
    _grid_require(binding.empty_kind == ("nonempty" if binding.text else "actual_empty"))
    return binding


def _grid_decode_attribute(value: object) -> AttributeV1:
    d = _grid_object(value, "expanded_name exact_value")
    return AttributeV1(_grid_string(d["expanded_name"]), _grid_string(d["exact_value"]))


def _grid_decode_ledger(value: object) -> SourceLedgerEntryV1:
    d = _grid_object(
        value,
        "occurrence_id parent_occurrence_id ordinal node_kind expanded_name attributes text tail disposition atom_id owner_or_residual_id",
    )
    attributes = tuple(_grid_decode_attribute(a) for a in _grid_array(d["attributes"]))
    _grid_require(len({a.expanded_name for a in attributes}) == len(attributes))
    return SourceLedgerEntryV1(
        occurrence_id=_grid_string(d["occurrence_id"]),
        parent_occurrence_id=_grid_nullable_string(d["parent_occurrence_id"]),
        ordinal=_grid_integer(d["ordinal"]),
        node_kind=FrozenSyntaxUnitKind(_grid_choice(d["node_kind"], tuple(str(k) for k in FrozenSyntaxUnitKind))),
        expanded_name=_grid_nullable_string(d["expanded_name"]),
        attributes=attributes,
        text=_grid_nullable_string(d["text"]),
        tail=_grid_nullable_string(d["tail"]),
        disposition=_grid_choice(
            d["disposition"], ("bound_channel", "accepted_structural_boundary", "other_owner", "blocking_residual")
        ),
        atom_id=_grid_nullable_string(d["atom_id"]),
        owner_or_residual_id=_grid_nullable_string(d["owner_or_residual_id"]),
    )


def _grid_decode_role(value: object) -> BoundRoleV1:
    d = _grid_object(value, "role_id binding_atom_id start end source_text role")
    return BoundRoleV1(
        role_id=_grid_string(d["role_id"]),
        binding_atom_id=_grid_string(d["binding_atom_id"]),
        start=_grid_integer(d["start"]),
        end=_grid_integer(d["end"]),
        source_text=_grid_string(d["source_text"]),
        role=_grid_choice(d["role"], _GRID_ROLE_KINDS),
    )


def _grid_decode_association(value: object) -> GridAssociationV1:
    _grid_require(type(value) is dict)
    mapping = cast(dict[str, object], value)
    if mapping.get("kind") == "amount_intersection":
        d = _grid_object(value, "kind area_role_id financing_role_id amount_role_id unit_role_id lead_in_role_id")
        return AmountIntersectionV1(
            area_role_id=_grid_string(d["area_role_id"]),
            financing_role_id=_grid_string(d["financing_role_id"]),
            amount_role_id=_grid_string(d["amount_role_id"]),
            unit_role_id=_grid_string(d["unit_role_id"]),
            lead_in_role_id=_grid_string(d["lead_in_role_id"]),
        )
    d = _grid_object(
        value, "kind area_band_role_id share_role_id eligible_area_header_role_id share_header_role_id lead_in_role_id"
    )
    _grid_choice(d["kind"], ("band_share",))
    return BandShareV1(
        area_band_role_id=_grid_string(d["area_band_role_id"]),
        share_role_id=_grid_string(d["share_role_id"]),
        eligible_area_header_role_id=_grid_string(d["eligible_area_header_role_id"]),
        share_header_role_id=_grid_string(d["share_header_role_id"]),
        lead_in_role_id=_grid_string(d["lead_in_role_id"]),
    )


def _grid_decode_meaning(value: object) -> GrantGridMeaningV1:
    d = _grid_object(value, "variant grant_modality subject roles associations interpretation_version")
    roles = tuple(_grid_decode_role(r) for r in _grid_array(d["roles"]))
    _grid_require(len({role.role_id for role in roles}) == len(roles))
    return GrantGridMeaningV1(
        variant=_grid_choice(d["variant"], ("area_financing_amount", "area_share")),
        grant_modality=_grid_choice(d["grant_modality"], ("may_grant",)),
        subject=_grid_choice(d["subject"], ("natural_constraint_compensation",)),
        roles=roles,
        associations=tuple(_grid_decode_association(a) for a in _grid_array(d["associations"])),
        interpretation_version=_grid_choice(d["interpretation_version"], (_GRANT_GRID_GRAMMAR,)),
    )


def _grid_decode_span(value: object) -> SpanRelationDispositionRecord:
    d = _grid_object(
        value,
        "atom_id relation_id start end role grammar_id terminal conclusion retained_classification blocks_relation",
    )
    return SpanRelationDispositionRecord(
        atom_id=_grid_string(d["atom_id"]),
        relation_id=_grid_string(d["relation_id"]),
        start=_grid_integer(d["start"]),
        end=_grid_integer(d["end"]),
        role=_grid_string(d["role"]),
        grammar_id=_grid_string(d["grammar_id"]),
        terminal=SpanDispositionTerminal(_grid_choice(d["terminal"], tuple(str(t) for t in SpanDispositionTerminal))),
        conclusion=_grid_string(d["conclusion"]),
        retained_classification=_grid_nullable_string(d["retained_classification"]),
        blocks_relation=_grid_boolean(d["blocks_relation"]),
    )


def _grid_decode_decision(value: object) -> GridDecisionV1:
    d = _grid_object(value, "relation_id rule_id rule_version records")
    _grid_require(_grid_integer(d["rule_version"]) == 1)
    return GridDecisionV1(
        relation_id=_grid_choice(
            d["relation_id"], (TEMPORAL_APPLICABILITY_POPULATION, GENESIS_GROUPING_DEPENDENCY_POPULATION)
        ),
        rule_id=_grid_string(d["rule_id"]),
        rule_version=1,
        records=tuple(_grid_decode_span(r) for r in _grid_array(d["records"])),
    )


def _grid_retained_source_valid(candidate: GridCandidateV1) -> bool:
    """Internal binding/ledger coherence, without asserting source completeness.

    The ledger is a declared scoped preorder, not an independent source read.
    Its links, names, ordinals and bound channels must nevertheless agree with
    each other. Actual correspondence stays with the stage-3 source owners.
    """
    bindings, ledger = candidate.bindings, candidate.ledger
    if not bindings or not ledger:
        return False
    if (
        ledger[0].occurrence_id != candidate.section_occurrence_id
        or ledger[0].parent_occurrence_id is not None
        or ledger[0].ordinal != 0
        or ledger[0].node_kind is not FrozenSyntaxUnitKind.ELEMENT
    ):
        return False
    entries = {entry.occurrence_id: entry for entry in ledger}
    if len(entries) != len(ledger) or candidate.table_occurrence_id not in entries:
        return False
    ancestors: list[str] = []
    child_counts: dict[str, int] = {}
    for index, entry in enumerate(ledger):
        if (
            not entry.occurrence_id.startswith(candidate.subject.revision_id + ":")
            or not entry.owner_or_residual_id
            or (entry.node_kind is FrozenSyntaxUnitKind.ELEMENT) != (entry.expanded_name is not None)
            or entry.expanded_name == ""
            or any(not attribute.expanded_name for attribute in entry.attributes)
            or (entry.node_kind is not FrozenSyntaxUnitKind.ELEMENT and entry.attributes)
            or (entry.disposition == "bound_channel") != (entry.atom_id is not None)
        ):
            return False
        if index:
            while ancestors and ancestors[-1] != entry.parent_occurrence_id:
                ancestors.pop()
            if not ancestors or entries[ancestors[-1]].node_kind is not FrozenSyntaxUnitKind.ELEMENT:
                return False
            parent = ancestors[-1]
            if entry.ordinal != child_counts.get(parent, 0):
                return False
            child_counts[parent] = entry.ordinal + 1
        ancestors.append(entry.occurrence_id)

    bound_entries = tuple(e for e in ledger if e.disposition == "bound_channel")
    if tuple(e.atom_id for e in bound_entries) != tuple(b.atom_id for b in bindings):
        return False
    table = entries[candidate.table_occurrence_id]
    lead = entries.get(bindings[0].paragraph_occurrence_id)
    if (
        lead is None
        or table.node_kind is not FrozenSyntaxUnitKind.ELEMENT
        or table.parent_occurrence_id != lead.parent_occurrence_id
        or table.ordinal != lead.ordinal + 1
    ):
        return False
    for index, (binding, entry) in enumerate(zip(bindings, bound_entries, strict=True)):
        if (
            binding.revision_id != candidate.subject.revision_id
            or binding.section_eid != candidate.section_eid
            or binding.section_occurrence_id != candidate.section_occurrence_id
            or binding.paragraph_occurrence_id != entry.occurrence_id
            # Existing topology compute.walk and FPCP atomization own these
            # encodings. This checks their retained links; it mints no IDs.
            or binding.paragraph_occurrence_id != f"{binding.revision_id}:{binding.unit_id}"
            or binding.atom_id != f"{binding.revision_id}|{binding.unit_id}|{binding.channel}"
            or binding.text_digest != _text_digest(binding.text)
            or binding.atom_root
            != coverage_atom_root_for(
                atom_id=binding.atom_id,
                revision_id=binding.revision_id,
                unit_id=binding.unit_id,
                channel=CoverageChannel.ELEMENT_TEXT,
                section_eid=binding.section_eid,
                text_digest=binding.text_digest,
                text_length=binding.text_length,
            )
            or entry.node_kind is not FrozenSyntaxUnitKind.ELEMENT
            or (entry.text if entry.text is not None else "") != binding.text
            or child_counts.get(entry.occurrence_id, 0) != 0
            or entry.owner_or_residual_id != candidate.grammar_id
        ):
            return False
        if index == 0:
            if any(
                value is not None
                for value in (
                    binding.table_occurrence_id,
                    binding.row_occurrence_id,
                    binding.cell_occurrence_id,
                    binding.row_index,
                    binding.cell_index,
                )
            ):
                return False
            continue
        row = entries.get(binding.row_occurrence_id or "")
        cell = entries.get(binding.cell_occurrence_id or "")
        if (
            binding.table_occurrence_id != candidate.table_occurrence_id
            or row is None
            or cell is None
            or row.node_kind is not FrozenSyntaxUnitKind.ELEMENT
            or cell.node_kind is not FrozenSyntaxUnitKind.ELEMENT
            or row.parent_occurrence_id != table.occurrence_id
            or cell.parent_occurrence_id != row.occurrence_id
            or entry.parent_occurrence_id != cell.occurrence_id
            or binding.row_index != row.ordinal + 1
            or binding.cell_index != cell.ordinal + 1
        ):
            return False
    return True


def _grid_retained_meaning_valid(candidate: GridCandidateV1) -> bool:
    """Validate the declared union and references, not its Finnish reading."""
    meaning = candidate.meaning
    nonempty = tuple(b for b in candidate.bindings if b.text_length)
    if (
        tuple(r.binding_atom_id for r in meaning.roles) != tuple(b.atom_id for b in nonempty)
        or len({r.role_id for r in meaning.roles}) != len(meaning.roles)
        or len({r.binding_atom_id for r in meaning.roles}) != len(meaning.roles)
    ):
        return False
    for role, binding in zip(meaning.roles, nonempty, strict=True):
        if (
            not role.role_id
            or role.start != binding.start
            or role.end != binding.end
            or role.source_text != binding.text
            or (role.role == "lead_in") != (binding.table_occurrence_id is None)
        ):
            return False
    roles = {r.role_id: r for r in meaning.roles}
    bindings = {b.atom_id: b for b in nonempty}
    by_kind = {kind: tuple(r.role_id for r in meaning.roles if r.role == kind) for kind in _GRID_ROLE_KINDS}
    counts = (
        {"lead_in": 1, "unit": 1, "financing_label": 2, "area_label": 2, "amount": 4}
        if meaning.variant == "area_financing_amount"
        else {"lead_in": 1, "eligible_area_header": 1, "share_header": 1, "area_band": 3, "share": 3}
    )
    if any(len(ids) != counts.get(kind, 0) for kind, ids in by_kind.items()):
        return False
    if len(set(meaning.associations)) != len(meaning.associations):
        return False
    if meaning.variant == "area_financing_amount":
        if len(meaning.associations) != 4 or not all(type(a) is AmountIntersectionV1 for a in meaning.associations):
            return False
        intersections = tuple(a for a in meaning.associations if type(a) is AmountIntersectionV1)
        if tuple((a.area_role_id, a.financing_role_id) for a in intersections) != tuple(
            (area, financing) for area in by_kind["area_label"] for financing in by_kind["financing_label"]
        ):
            return False
        if tuple(a.amount_role_id for a in intersections) != by_kind["amount"]:
            return False
        for association in intersections:
            if association.unit_role_id != by_kind["unit"][0] or association.lead_in_role_id != by_kind["lead_in"][0]:
                return False
            area = bindings[roles[association.area_role_id].binding_atom_id]
            financing = bindings[roles[association.financing_role_id].binding_atom_id]
            amount = bindings[roles[association.amount_role_id].binding_atom_id]
            if area.row_occurrence_id != amount.row_occurrence_id or financing.cell_index != amount.cell_index:
                return False
    else:
        if len(meaning.associations) != 3 or not all(type(a) is BandShareV1 for a in meaning.associations):
            return False
        pairs = tuple(a for a in meaning.associations if type(a) is BandShareV1)
        if (
            tuple(a.area_band_role_id for a in pairs) != by_kind["area_band"]
            or tuple(a.share_role_id for a in pairs) != by_kind["share"]
        ):
            return False
        for pair in pairs:
            if (
                pair.eligible_area_header_role_id != by_kind["eligible_area_header"][0]
                or pair.share_header_role_id != by_kind["share_header"][0]
                or pair.lead_in_role_id != by_kind["lead_in"][0]
            ):
                return False
            band = bindings[roles[pair.area_band_role_id].binding_atom_id]
            share = bindings[roles[pair.share_role_id].binding_atom_id]
            if band.row_occurrence_id != share.row_occurrence_id:
                return False
    return True


def _grid_candidate_integrity_diagnostics(candidate: GridCandidateV1) -> tuple[GridDiagnosticV1, ...]:
    """One retained construction-graph law, shared by all availability paths
    and wire ingress after closed shape decoding. No source proof is inferred.
    Relation-local decision correspondence is checked by its envelope owner.
    """
    diagnostics: list[GridDiagnosticV1] = []
    if (
        candidate.subject.baseline_profile_id != FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_DISPOSITION
        or not _grid_retained_source_valid(candidate)
    ):
        diagnostics.append(GridDiagnosticV1.EVIDENCE_MALFORMED)
    if not _grid_retained_meaning_valid(candidate):
        diagnostics.append(GridDiagnosticV1.SEMANTIC_MISMATCH)
    return tuple(diagnostics)


def _grid_decision_envelope_valid(candidate: GridCandidateV1, index: int) -> bool:
    """Source-independent law shared by wire ingress and checker stage 5.

    Bindings supply retained occurrence order and lengths, not proof that they
    match the actual read. Each relation must cover each nonempty binding once,
    in that order, with full intervals and one coherent all-or-nothing outcome.
    """
    relation, rule = (
        (TEMPORAL_APPLICABILITY_POPULATION, _GRID_TEMPORAL_RULE)
        if index == 0
        else (GENESIS_GROUPING_DEPENDENCY_POPULATION, _GRID_GROUPING_RULE)
    )
    decision = candidate.decisions[index]
    nonempty = tuple(b for b in candidate.bindings if b.text_length)
    bound_roles = {role.binding_atom_id: role for role in candidate.meaning.roles}
    if (
        decision.relation_id != relation
        or decision.rule_id != rule
        or decision.rule_version != 1
        or tuple(r.atom_id for r in decision.records) != tuple(b.atom_id for b in nonempty)
    ):
        return False
    if len({r.blocks_relation for r in decision.records}) > 1:
        return False
    for record, binding in zip(decision.records, nonempty, strict=True):
        if (
            record.relation_id != relation
            or record.start != 0
            or record.end != binding.text_length
            or record.end <= record.start
            or record.retained_classification is not None
            or record.role not in _GRID_ROLE_KINDS
        ):
            return False
        bound_role = bound_roles.get(record.atom_id)
        if bound_role is not None and record.role != bound_role.role:
            return False
        if record.blocks_relation:
            if (
                record.terminal is not SpanDispositionTerminal.REMAINING_RESIDUAL
                or record.grammar_id != ""
                or record.conclusion != "remaining_residual"
            ):
                return False
        elif (
            record.terminal is not SpanDispositionTerminal.CONSTRUCTION_ACCOUNTED
            or record.grammar_id != _GRANT_GRID_GRAMMAR
            or record.conclusion != ("no_temporal_occurrence" if index == 0 else "no_fragment_member_edge")
        ):
            return False
    return True


def _grid_decode_candidate(value: object, *, check_integrity: bool = True) -> GridCandidateV1:
    d = _grid_object(
        value,
        "subject section_eid section_occurrence_id table_occurrence_id grammar_id bindings ledger meaning decisions",
    )
    decisions = tuple(_grid_decode_decision(r) for r in _grid_array(d["decisions"]))
    _grid_require(len(decisions) == 2)
    bindings = tuple(_grid_decode_binding(b) for b in _grid_array(d["bindings"]))
    ledger = tuple(_grid_decode_ledger(e) for e in _grid_array(d["ledger"]))
    _grid_require(len({b.atom_id for b in bindings}) == len(bindings))
    _grid_require(len({(b.unit_id, b.channel) for b in bindings}) == len(bindings))
    _grid_require(len({b.paragraph_occurrence_id for b in bindings}) == len(bindings))
    _grid_require(len({e.occurrence_id for e in ledger}) == len(ledger))
    candidate = GridCandidateV1(
        subject=_grid_decode_subject(d["subject"]),
        section_eid=_grid_string(d["section_eid"]),
        section_occurrence_id=_grid_string(d["section_occurrence_id"]),
        table_occurrence_id=_grid_string(d["table_occurrence_id"]),
        grammar_id=_grid_choice(d["grammar_id"], (_GRANT_GRID_GRAMMAR,)),
        bindings=bindings,
        ledger=ledger,
        meaning=_grid_decode_meaning(d["meaning"]),
        decisions=decisions,
    )
    if check_integrity:
        _grid_require(not _grid_candidate_integrity_diagnostics(candidate))
        _grid_require(all(_grid_decision_envelope_valid(candidate, index) for index in range(2)))
    return candidate


def _grid_decode_result(value: object) -> GridRelationResultV1:
    d = _grid_object(value, "relation_id rule_id rule_version result diagnostics expected_records_root")
    _grid_require(_grid_integer(d["rule_version"]) == 1)
    diagnostics = tuple(
        GridDiagnosticV1(_grid_choice(v, tuple(str(t) for t in GridDiagnosticV1)))
        for v in _grid_array(d["diagnostics"])
    )
    _grid_require(len(set(diagnostics)) == len(diagnostics))
    result = _grid_choice(d["result"], ("verified", "unsupported", "violation"))
    expected_result = (
        "violation"
        if any(c is not GridDiagnosticV1.DEPENDENCY_UNAVAILABLE for c in diagnostics)
        else "unsupported"
        if diagnostics
        else "verified"
    )
    _grid_require(result == expected_result)
    _grid_require((d["expected_records_root"] is not None) == (result == "verified"))
    return GridRelationResultV1(
        relation_id=_grid_string(d["relation_id"]),
        rule_id=_grid_string(d["rule_id"]),
        rule_version=1,
        result=result,
        diagnostics=diagnostics,
        expected_records_root=None if d["expected_records_root"] is None else _grid_root(d["expected_records_root"]),
    )


def _grid_decode_receipt(value: object) -> GridCheckReceiptV1:
    d = _grid_object(value, "checker_subject_root checker_version relation_results")
    results = tuple(_grid_decode_result(r) for r in _grid_array(d["relation_results"]))
    _grid_require(len(results) == 2)
    return GridCheckReceiptV1(
        checker_subject_root=_grid_root(d["checker_subject_root"]),
        checker_version=_grid_choice(d["checker_version"], (_GRID_CHECKER_VERSION,)),
        relation_results=results,
    )


def _grid_decode_extension(value: object, *, check_integrity: bool = True) -> GridEvidenceExtensionV1:
    d = _grid_object(
        value,
        "version candidate source_binding_root meaning_root decision_roots producer_root checker_subject_root checker_receipt checker_root extension_root",
    )
    roots = tuple(_grid_root(r) for r in _grid_array(d["decision_roots"]))
    _grid_require(len(roots) == 2)
    return GridEvidenceExtensionV1(
        version=_grid_choice(d["version"], (_GRID_EXTENSION_VERSION,)),
        candidate=_grid_decode_candidate(d["candidate"], check_integrity=check_integrity),
        source_binding_root=_grid_root(d["source_binding_root"]),
        meaning_root=_grid_root(d["meaning_root"]),
        decision_roots=roots,
        producer_root=_grid_root(d["producer_root"]),
        checker_subject_root=_grid_root(d["checker_subject_root"]),
        checker_receipt=_grid_decode_receipt(d["checker_receipt"]),
        checker_root=_grid_root(d["checker_root"]),
        extension_root=_grid_root(d["extension_root"]),
    )


def _grid_unique_json_pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    d: dict[str, object] = {}
    for key, value in pairs:
        _grid_require(key not in d)
        d[key] = value
    return d


def _grid_bad_json_constant(value: str) -> None:
    raise GridEvidenceDecodeError("nonfinite_json_number")


def _grid_json_integer(token: str) -> int:
    # The owned range is 0..1,000,000. Bound conversion itself before Python's
    # ambient digit limit can raise an untyped ValueError.
    _grid_require(len(token) <= 8)
    return int(token)


def _grid_json_depth(value: object, depth: int = 0) -> None:
    _grid_require(depth <= 32)
    if isinstance(value, dict):
        for child in value.values():
            _grid_json_depth(child, depth + 1)
    elif isinstance(value, list):
        for child in value:
            _grid_json_depth(child, depth + 1)
    else:
        _grid_require(type(value) in (str, int, bool, type(None)))


def decode_grid_evidence_extension_v1(payload: bytes) -> GridEvidenceDecodingV1:
    """Closed, bounded ingress. Malformed evidence never acquires a receipt root."""
    try:
        _grid_require(type(payload) is bytes and len(payload) <= 2_000_000)
        value = json.loads(
            payload,
            object_pairs_hook=_grid_unique_json_pairs,
            parse_constant=_grid_bad_json_constant,
            parse_int=_grid_json_integer,
        )
        _grid_json_depth(value)
        evidence = _grid_decode_extension(value)
    except GridEvidenceDecodeError, json.JSONDecodeError, UnicodeDecodeError, RecursionError:
        return GridEvidenceDecodingV1(None, (FpcpCheckViolation.TABLE_EVIDENCE_MALFORMED,))
    return GridEvidenceDecodingV1(evidence, ())


@dataclass(frozen=True, slots=True)
class _GridCellManifestV1:
    row: int
    column: int
    text: str
    role: GridRoleV1 | None


@dataclass(frozen=True, slots=True)
class _GridManifestV1:
    section_eid: str
    lead_in: str
    cells: tuple[_GridCellManifestV1, ...]


# Shared normative manifest, not independent source corroboration. Empty means
# an actual paragraph element with absent/empty text, never a missing paragraph.
_GRID_MANIFESTS = (
    _GridManifestV1(
        "sec_6",
        "Luonnonhaittakorvausta voidaan myöntää tukialueittain seuraava euromäärä hehtaarilta:",
        (
            _GridCellManifestV1(1, 1, "", None),
            _GridCellManifestV1(1, 2, "euroa ha", "unit"),
            _GridCellManifestV1(1, 3, "", None),
            _GridCellManifestV1(2, 1, "", None),
            _GridCellManifestV1(2, 2, "EU-osarahoitteinen luonnonhaittakorvaus", "financing_label"),
            _GridCellManifestV1(2, 3, "kokonaan kansallisesti rahoitettava luonnonhaittakorvaus", "financing_label"),
            _GridCellManifestV1(3, 1, "tukialue AB", "area_label"),
            _GridCellManifestV1(3, 2, "68", "amount"),
            _GridCellManifestV1(3, 3, "149", "amount"),
            _GridCellManifestV1(4, 1, "tukialue C", "area_label"),
            _GridCellManifestV1(4, 2, "93", "amount"),
            _GridCellManifestV1(4, 3, "149", "amount"),
        ),
    ),
    _GridManifestV1(
        "sec_7",
        "Luonnonhaittakorvausta voidaan myöntää maatilan koon mukaan seuraavasti:",
        (
            _GridCellManifestV1(1, 1, "tilan luonnonhaittakorvauksessa korvauskelpoinen ala", "eligible_area_header"),
            _GridCellManifestV1(1, 2, "myönnettävän korvauksen osuus täydestä korvauksesta", "share_header"),
            _GridCellManifestV1(2, 1, "150 hehtaariin asti", "area_band"),
            _GridCellManifestV1(2, 2, "100\u00a0%", "share"),
            _GridCellManifestV1(3, 1, "150 ha ylittävästä maatalousmaasta 300 hehtaariin asti", "area_band"),
            _GridCellManifestV1(3, 2, "90\u00a0%", "share"),
            _GridCellManifestV1(4, 1, "300 ha ylittävästä maatalousmaasta", "area_band"),
            _GridCellManifestV1(4, 2, "80\u00a0%", "share"),
        ),
    ),
)


@dataclass(frozen=True, slots=True)
class _GridSourceViewV1:
    section_eid: str
    section_occurrence_id: str
    table_occurrence_id: str
    bindings: tuple[ChannelBindingV1, ...]
    ledger: tuple[SourceLedgerEntryV1, ...]


@dataclass(frozen=True, slots=True)
class _GridDependenciesV1:
    """Immutable, boundary-local source context; never candidate evidence."""

    source_bytes: bytes | None
    j4: "OriginalEnactmentSourceCompletenessAccount | None"
    diagnostics: tuple[GridDiagnosticV1, ...]
    source_binding: FinlandRevisionSyntaxBinding | None = None
    span_baseline: FragmentProgrammeClaimAccount | None = None
    residual_obligations: tuple[NamedResidualRow, ...] = ()
    # The explicit historical proof context stays local to this evaluation.
    proof_cut2: "FragmentElaborationComputation | None" = None


def _grid_dependencies(
    request: FinlandEnactmentGenesisRequest,
    source_bytes: bytes | None,
    supplied_j4: "OriginalEnactmentSourceCompletenessAccount | None",
    *,
    actual_revision: bool = False,
) -> _GridDependenciesV1:
    """Fresh canonical J4 computation; supplied roots/checked flags never suffice."""
    from lawvm.finland.exact_source_topology.check import check_finland_exact_source_topology
    from lawvm.finland.exact_source_topology.syntax import admit_finland_frozen_source_syntax
    from lawvm.finland.original_enactment_source_completeness import (
        OriginalEnactmentCompletenessRequest,
        OriginalEnactmentReadAttempt,
        compute_original_enactment_source_completeness,
    )
    from lawvm.finland.original_enactment_source_completeness.check import check_original_enactment_source_completeness
    from lawvm.finland.original_enactment_source_completeness.pins import ORIGINAL_ENACTMENT_LOCATOR

    raw = source_bytes if source_bytes is not None else _source_bytes_from_request(request)
    if raw is None:
        return _GridDependenciesV1(None, None, (GridDiagnosticV1.DEPENDENCY_UNAVAILABLE,))
    if hashlib.sha256(raw).hexdigest() != _GRID_SOURCE_SHA256 or request.work_id != "2023/127":
        return _GridDependenciesV1(raw, None, (GridDiagnosticV1.DEPENDENCY_UNAVAILABLE,))
    source_binding = _source_revision_binding(request) if actual_revision else None
    if actual_revision:
        if source_binding is None or raw != request.exact_source_topology.request.owned_byte_rows[0].owned_bytes:
            return _GridDependenciesV1(raw, None, (GridDiagnosticV1.SOURCE_BINDING_MISMATCH,))
    else:
        fresh = admit_finland_frozen_source_syntax(raw)
        bindings = tuple(b for b in request.revision_syntax_bindings if b.revision_id == _GRID_REVISION)
        if (
            fresh.syntax is None
            or len(bindings) != 1
            or bindings[0].syntax != fresh.syntax
            or check_finland_exact_source_topology(request.exact_source_topology.request, request.exact_source_topology).violations
            or request.bound_topology_root != request.exact_source_topology.topology_root
        ):
            return _GridDependenciesV1(raw, None, (GridDiagnosticV1.SOURCE_BINDING_MISMATCH,))
    computation = compute_original_enactment_source_completeness(
        OriginalEnactmentCompletenessRequest(
            attempts=(
                OriginalEnactmentReadAttempt(
                    replica_id=ORIGINAL_ENACTMENT_LOCATOR,
                    work_id="2023/127",
                    owned_bytes=raw,
                ),
            )
        ),
    )
    j4 = computation.account
    if j4 is None or check_original_enactment_source_completeness(computation):
        return _GridDependenciesV1(raw, None, (GridDiagnosticV1.DEPENDENCY_UNAVAILABLE,))
    diagnostics = () if supplied_j4 is None or supplied_j4 == j4 else (GridDiagnosticV1.SOURCE_BINDING_MISMATCH,)
    return _GridDependenciesV1(raw, j4, diagnostics, source_binding)


def _grid_subject(
    request: FinlandEnactmentGenesisRequest,
    baseline: FragmentProgrammeClaimAccount,
    j4: "OriginalEnactmentSourceCompletenessAccount",
    source_binding: FinlandRevisionSyntaxBinding | None = None,
) -> GridSubjectV1 | None:
    if (
        j4.semantic_digest != _GRID_SOURCE_SHA256
        or j4.selected_read_root is None
        or j4.base_source_set_root is None
        or j4.exact_topology_root is None
        or j4.scoped_topology_check_root is None
        or j4.revision_join_refused
    ):
        return None
    return GridSubjectV1(
        work_id=request.work_id,
        revision_id=_GRID_REVISION if source_binding is None else source_binding.revision_id,
        source_sha256=_GRID_SOURCE_SHA256,
        selected_read_root=j4.selected_read_root,
        selected_use_roots=j4.selected_use_roots,
        base_source_set_root=j4.base_source_set_root,
        exact_topology_root=j4.exact_topology_root,
        scoped_topology_check_root=j4.scoped_topology_check_root,
        request_root=request.request_root,
        cut2_account_root=baseline.cut2_account_root,
        int_p_bank_root=baseline.int_p_bank_root,
        ordered_contribution_keys=baseline.ordered_contribution_keys,
        baseline_coverage_root=baseline.coverage_account_root,
        baseline_account_root=baseline.account_root,
        baseline_profile_id=baseline.profile_id,
        j4_completeness_account_root=j4.account_root,
    )


def _grid_source_view(
    request: FinlandEnactmentGenesisRequest,
    atoms: tuple[CoverageAtom, ...],
    j4: "OriginalEnactmentSourceCompletenessAccount",
    section_eid: str,
    source_binding: FinlandRevisionSyntaxBinding | None = None,
) -> _GridSourceViewV1 | None:
    """Decode/crosswalk canonical J4 occurrences; never recognize another table.

    J4's selected revision and the genesis revision have distinct owner IDs.
    Resolve the J4 unit suffix to an *existing* genesis topology occurrence;
    retain those actual occurrences, never mint a third identity scheme.
    This source adapter/ledger is a disclosed common-mode dependency.
    """
    revision_id = _GRID_REVISION if source_binding is None else source_binding.revision_id
    from lawvm.finland.exact_source_topology.syntax import expanded_name
    from lawvm.finland.original_enactment_source_completeness.content_families import table_contribution_is_checked

    tables = tuple(t for t in j4.operative_table_contributions if t.section_eid == section_eid)
    syntax_bindings = tuple(b for b in request.revision_syntax_bindings if b.revision_id == revision_id)
    attempts = tuple(a for a in request.exact_source_topology.account.attempts if a.revision_id == revision_id)
    if len(tables) != 1 or len(syntax_bindings) != 1 or len(attempts) != 1 or j4.selected_revision_id is None:
        return None
    table = tables[0]
    selected_revision_id = j4.selected_revision_id
    syntax = syntax_bindings[0].syntax
    if syntax is None or not table_contribution_is_checked(table):
        return None
    units = index_syntax_units(syntax)
    occurrences = {o.syntax_unit_id: o for o in attempts[0].occurrences}
    if len(occurrences) != len(attempts[0].occurrences):
        return None
    by_occurrence = {o.occurrence_id: o for o in attempts[0].occurrences}
    atoms_by_unit = {
        a.unit_id: a for a in atoms if a.revision_id == revision_id and a.channel is CoverageChannel.ELEMENT_TEXT
    }

    def resolve(j4_id: str) -> str | None:
        prefix = selected_revision_id + ":"
        if not j4_id.startswith(prefix):
            return None
        unit_id = j4_id[len(prefix) :]
        return unit_id if unit_id in occurrences and unit_id in units else None

    section_id = resolve(table.section_occurrence_id)
    table_id = resolve(table.table_occurrence_id)
    if section_id is None or table_id is None or occurrences[section_id].source_eid != section_eid:
        return None
    section_occ = occurrences[section_id]
    table_occ = occurrences[table_id]
    bound: list[ChannelBindingV1] = []
    if len(table.prose_siblings) != 1 or table.prose_siblings[0].order != 0:
        return None
    lead = table.prose_siblings[0]
    lead_id = resolve(lead.occurrence_id)
    if lead_id is None or occurrences[lead_id].parent_occurrence_id != table_occ.parent_occurrence_id:
        return None
    parent = by_occurrence.get(table_occ.parent_occurrence_id or "")
    if parent is None or parent.ordered_child_ids != (occurrences[lead_id].occurrence_id, table_occ.occurrence_id):
        return None

    def bind(
        unit_id: str, *, row_id: str | None, cell_id: str | None, row_index: int | None, cell_index: int | None
    ) -> ChannelBindingV1 | None:
        atom = atoms_by_unit.get(unit_id)
        unit = units[unit_id]
        text = unit.text if unit.text is not None else ""
        if (
            atom is None
            or unit.kind is not FrozenSyntaxUnitKind.ELEMENT
            or unit.local_name != "p"
            or unit.children
            or _atom_text(request, atom) != text
        ):
            return None
        return ChannelBindingV1(
            atom_id=atom.atom_id,
            atom_root=atom.atom_root,
            revision_id=atom.revision_id,
            unit_id=unit_id,
            channel=str(atom.channel),
            section_eid=section_eid,
            section_occurrence_id=section_occ.occurrence_id,
            table_occurrence_id=None if cell_id is None else table_occ.occurrence_id,
            row_occurrence_id=row_id,
            cell_occurrence_id=cell_id,
            paragraph_occurrence_id=occurrences[unit_id].occurrence_id,
            row_index=row_index,
            cell_index=cell_index,
            text=text,
            text_digest=atom.text_digest,
            text_length=atom.text_length,
            start=0,
            end=atom.text_length,
            empty_kind="actual_empty" if text == "" else "nonempty",
        )

    lead_binding = bind(lead_id, row_id=None, cell_id=None, row_index=None, cell_index=None)
    if lead_binding is None or lead_binding.text != lead.raw_text:
        return None
    bound.append(lead_binding)
    for cell in table.cells:
        if cell.content_occurrence_id is None:
            return None
        paragraph_id = resolve(cell.content_occurrence_id)
        row_id = resolve(cell.row_occurrence_id)
        cell_id = resolve(cell.cell_occurrence_id)
        if paragraph_id is None or row_id is None or cell_id is None:
            return None
        row_occ, cell_occ, paragraph_occ = occurrences[row_id], occurrences[cell_id], occurrences[paragraph_id]
        if (
            row_occ.parent_occurrence_id != table_occ.occurrence_id
            or cell_occ.parent_occurrence_id != row_occ.occurrence_id
            or paragraph_occ.parent_occurrence_id != cell_occ.occurrence_id
            or cell_occ.ordered_child_ids != (paragraph_occ.occurrence_id,)
            or table_occ.ordered_child_ids[cell.row_index : cell.row_index + 1] != (row_occ.occurrence_id,)
            or row_occ.ordered_child_ids[cell.col_index : cell.col_index + 1] != (cell_occ.occurrence_id,)
            or cell.raw_text
            != (units[cell_id].text or "") + (units[paragraph_id].text or "") + (units[paragraph_id].tail or "")
        ):
            return None
        binding = bind(
            paragraph_id,
            row_id=row_occ.occurrence_id,
            cell_id=cell_occ.occurrence_id,
            row_index=cell.row_index + 1,
            cell_index=cell.col_index + 1,
        )
        if binding is None:
            return None
        bound.append(binding)
    if len({b.atom_id for b in bound}) != len(bound):
        return None
    bound_by_unit = {b.unit_id: b for b in bound}
    ledger: list[SourceLedgerEntryV1] = []

    def walk(unit: FinlandFrozenSyntaxUnit, parent_id: str | None, ordinal: int) -> None:
        occurrence = occurrences.get(unit.unit_id)
        if occurrence is None:
            return
        binding = bound_by_unit.get(unit.unit_id)
        # Section labels/headings remain their actual FPCP rows. This ledger
        # does not discharge them. Structural whitespace is already owned by
        # the checked J4 contribution and existing empty-channel rule.
        disposition: Literal["bound_channel", "accepted_structural_boundary", "other_owner", "blocking_residual"]
        if binding is not None:
            disposition, owner = "bound_channel", _GRANT_GRID_GRAMMAR
        elif unit.local_name in ("num", "heading"):
            disposition, owner = "other_owner", FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_DISPOSITION
        elif not (unit.text or "").strip() and not (unit.tail or "").strip():
            disposition, owner = "accepted_structural_boundary", "fi_content_operative_table_v0"
        else:
            disposition, owner = "blocking_residual", "remaining_residual"
        ledger.append(
            SourceLedgerEntryV1(
                occurrence_id=occurrence.occurrence_id,
                parent_occurrence_id=parent_id,
                ordinal=ordinal,
                node_kind=unit.kind,
                expanded_name=expanded_name(unit.namespace_uri, unit.local_name)
                if unit.kind is FrozenSyntaxUnitKind.ELEMENT
                else None,
                attributes=tuple(AttributeV1(k, v) for k, v in unit.attributes),
                text=unit.text,
                tail=unit.tail,
                disposition=disposition,
                atom_id=None if binding is None else binding.atom_id,
                owner_or_residual_id=owner,
            )
        )
        for index, child in enumerate(unit.children):
            walk(child, occurrence.occurrence_id, index)

    walk(units[section_id], None, 0)
    # Exhaustive subtree traversal, including unsupported descendants. Missing
    # topology does not silently omit a source node from a purported proof.
    subtree = _dfs_units(units[section_id], section_eid=section_eid)
    if len(ledger) != len(subtree) or any(e.disposition == "blocking_residual" for e in ledger):
        return None
    return _GridSourceViewV1(
        section_eid, section_occ.occurrence_id, table_occ.occurrence_id, tuple(bound), tuple(ledger)
    )


def _grid_matches_manifest(view: _GridSourceViewV1, manifest: _GridManifestV1) -> bool:
    if view.section_eid != manifest.section_eid or len(view.bindings) != len(manifest.cells) + 1:
        return False
    lead, *cells = view.bindings
    return (
        lead.text == manifest.lead_in
        and lead.row_index is None
        and lead.cell_index is None
        and all(
            b.row_index == c.row
            and b.cell_index == c.column
            and b.text == c.text
            and b.empty_kind == ("actual_empty" if c.role is None else "nonempty")
            for b, c in zip(cells, manifest.cells, strict=True)
        )
    )


def _producer_grid_meaning(view: _GridSourceViewV1, manifest: _GridManifestV1) -> GrantGridMeaningV1:
    roles: list[BoundRoleV1] = []
    positions: dict[tuple[int | None, int | None], str] = {}
    for index, binding in enumerate(view.bindings):
        role: GridRoleV1 | None = "lead_in" if index == 0 else manifest.cells[index - 1].role
        if role is None:
            continue
        role_id = f"role:{binding.atom_id}"
        roles.append(BoundRoleV1(role_id, binding.atom_id, 0, binding.text_length, binding.text, role))
        positions[(binding.row_index, binding.cell_index)] = role_id
    lead = positions[(None, None)]
    associations: list[GridAssociationV1] = []
    if view.section_eid == "sec_6":
        for row in (3, 4):
            for column in (2, 3):
                associations.append(
                    AmountIntersectionV1(
                        area_role_id=positions[(row, 1)],
                        financing_role_id=positions[(2, column)],
                        amount_role_id=positions[(row, column)],
                        unit_role_id=positions[(1, 2)],
                        lead_in_role_id=lead,
                    )
                )
        variant: Literal["area_financing_amount", "area_share"] = "area_financing_amount"
    else:
        for row in (2, 3, 4):
            associations.append(
                BandShareV1(
                    area_band_role_id=positions[(row, 1)],
                    share_role_id=positions[(row, 2)],
                    eligible_area_header_role_id=positions[(1, 1)],
                    share_header_role_id=positions[(1, 2)],
                    lead_in_role_id=lead,
                )
            )
        variant = "area_share"
    return GrantGridMeaningV1(
        variant, "may_grant", "natural_constraint_compensation", tuple(roles), tuple(associations), _GRANT_GRID_GRAMMAR
    )


def _producer_grid_decisions(meaning: GrantGridMeaningV1) -> tuple[GridDecisionV1, ...]:
    # The closed whole-grid construction retains grant permission, financing,
    # quantities, unit and share conditions. Neither decision calculates awards.
    temporal = GridDecisionV1(
        TEMPORAL_APPLICABILITY_POPULATION,
        _GRID_TEMPORAL_RULE,
        1,
        tuple(
            _span_record(
                atom_id=role.binding_atom_id,
                relation_id=TEMPORAL_APPLICABILITY_POPULATION,
                start=role.start,
                end=role.end,
                role=role.role,
                grammar_id=_GRANT_GRID_GRAMMAR,
                terminal=SpanDispositionTerminal.CONSTRUCTION_ACCOUNTED,
                conclusion="no_temporal_occurrence",
            )
            for role in meaning.roles
        ),
    )
    grouping = GridDecisionV1(
        GENESIS_GROUPING_DEPENDENCY_POPULATION,
        _GRID_GROUPING_RULE,
        1,
        tuple(
            _span_record(
                atom_id=role.binding_atom_id,
                relation_id=GENESIS_GROUPING_DEPENDENCY_POPULATION,
                start=role.start,
                end=role.end,
                role=role.role,
                grammar_id=_GRANT_GRID_GRAMMAR,
                terminal=SpanDispositionTerminal.CONSTRUCTION_ACCOUNTED,
                conclusion="no_fragment_member_edge",
            )
            for role in meaning.roles
        ),
    )
    return temporal, grouping


@dataclass(frozen=True, slots=True)
class _GridCommitmentsV1:
    source_binding_root: str
    meaning_root: str
    decision_roots: tuple[str, ...]
    producer_root: str
    checker_subject_root: str


def _grid_commitments(candidate: GridCandidateV1) -> _GridCommitmentsV1:
    source = leaf_hash(
        "fi.fpcp.table_source_binding.v1",
        {
            "subject": _grid_subject_projection(candidate.subject),
            "section_eid": candidate.section_eid,
            "section_occurrence_id": candidate.section_occurrence_id,
            "table_occurrence_id": candidate.table_occurrence_id,
            "bindings": [_grid_binding_projection(b) for b in candidate.bindings],
            "ledger": [_grid_ledger_projection(e) for e in candidate.ledger],
        },
    )
    meaning = leaf_hash(
        "fi.fpcp.table_meaning.v1",
        {
            "source_binding_root": source,
            "grammar_id": candidate.grammar_id,
            "meaning": _grid_meaning_projection(candidate.meaning),
        },
    )
    decisions = tuple(
        leaf_hash(
            "fi.fpcp.table_producer_decision.v1",
            {
                "source_binding_root": source,
                "meaning_root": meaning,
                **_grid_decision_projection(d),
            },
        )
        for d in candidate.decisions
    )
    producer = leaf_hash(
        "fi.fpcp.table_producer.v1",
        {"source_binding_root": source, "meaning_root": meaning, "decision_roots": list(decisions)},
    )
    subject = leaf_hash(
        "fi.fpcp.table_checker_subject.v1",
        {
            "producer_root": producer,
            "request_root": candidate.subject.request_root,
            "baseline_account_root": candidate.subject.baseline_account_root,
            "source_sha256": candidate.subject.source_sha256,
            "checker_version": _GRID_CHECKER_VERSION,
        },
    )
    return _GridCommitmentsV1(source, meaning, decisions, producer, subject)


def _grid_expected_records_root(decision: GridDecisionV1) -> str:
    return leaf_hash("fi.fpcp.table_checker_expected_records.v1", _grid_decision_projection(decision))


def seal_grid_evidence_extension(candidate: GridCandidateV1, receipt: GridCheckReceiptV1) -> GridEvidenceExtensionV1:
    """Commit claims and retained receipt only. Resealing confers no proof."""
    roots = _grid_commitments(candidate)
    checker = leaf_hash("fi.fpcp.table_checker_result.v1", _grid_receipt_projection(receipt))
    return GridEvidenceExtensionV1(
        _GRID_EXTENSION_VERSION,
        candidate,
        roots.source_binding_root,
        roots.meaning_root,
        roots.decision_roots,
        roots.producer_root,
        roots.checker_subject_root,
        receipt,
        checker,
        leaf_hash("fi.fpcp.table_extension.v1", {"producer_root": roots.producer_root, "checker_root": checker}),
    )


@dataclass(frozen=True, slots=True)
class _AmountIncidenceV1:
    area_row: int
    financing_column: int
    amount_row: int
    amount_column: int


# The independent checker uses this explicit incidence population, not the
# producer's row/column construction loop or its role/decision functions.
_CHECKER_AMOUNT_INCIDENCE = (
    _AmountIncidenceV1(3, 2, 3, 2),
    _AmountIncidenceV1(3, 3, 3, 3),
    _AmountIncidenceV1(4, 2, 4, 2),
    _AmountIncidenceV1(4, 3, 4, 3),
)


def _checker_meaning_matches(candidate: GridCandidateV1, view: _GridSourceViewV1, manifest: _GridManifestV1) -> bool:
    meaning = candidate.meaning
    if (
        meaning.interpretation_version != _GRANT_GRID_GRAMMAR
        or meaning.grant_modality != "may_grant"
        or meaning.subject != "natural_constraint_compensation"
        or len(meaning.roles) != sum(b.empty_kind == "nonempty" for b in view.bindings)
        or len({r.role_id for r in meaning.roles}) != len(meaning.roles)
        or len({r.binding_atom_id for r in meaning.roles}) != len(meaning.roles)
    ):
        return False
    role_by_position: dict[tuple[int | None, int | None], BoundRoleV1] = {}
    nonempty = tuple(b for b in view.bindings if b.empty_kind == "nonempty")
    for binding, role in zip(nonempty, meaning.roles, strict=True):
        expected_role: GridRoleV1 | None = "lead_in"
        if binding.row_index is not None:
            entries = tuple(c for c in manifest.cells if (c.row, c.column) == (binding.row_index, binding.cell_index))
            if len(entries) != 1:
                return False
            expected_role = entries[0].role
        if (
            role.role != expected_role
            or role.binding_atom_id != binding.atom_id
            or role.role_id != f"role:{binding.atom_id}"
            or role.start != 0
            or role.end != binding.text_length
            or role.source_text != binding.text
        ):
            return False
        role_by_position[(binding.row_index, binding.cell_index)] = role
    lead = role_by_position[(None, None)].role_id
    expected: list[GridAssociationV1] = []
    if manifest.section_eid == "sec_6":
        if meaning.variant != "area_financing_amount":
            return False
        for incidence in _CHECKER_AMOUNT_INCIDENCE:
            expected.append(
                AmountIntersectionV1(
                    area_role_id=role_by_position[(incidence.area_row, 1)].role_id,
                    financing_role_id=role_by_position[(2, incidence.financing_column)].role_id,
                    amount_role_id=role_by_position[(incidence.amount_row, incidence.amount_column)].role_id,
                    unit_role_id=role_by_position[(1, 2)].role_id,
                    lead_in_role_id=lead,
                )
            )
    else:
        if meaning.variant != "area_share":
            return False
        # Eligible-area/share incidence: all three source rows, exactly once.
        for band_row, share_row in ((2, 2), (3, 3), (4, 4)):
            expected.append(
                BandShareV1(
                    area_band_role_id=role_by_position[(band_row, 1)].role_id,
                    share_role_id=role_by_position[(share_row, 2)].role_id,
                    eligible_area_header_role_id=role_by_position[(1, 1)].role_id,
                    share_header_role_id=role_by_position[(1, 2)].role_id,
                    lead_in_role_id=lead,
                )
            )
    return meaning.associations == tuple(expected)


def _checker_temporal_grid_decision(view: _GridSourceViewV1, manifest: _GridManifestV1) -> GridDecisionV1:
    # Checked Finnish composition: 'hehtaarilta' supplies the quantity unit;
    # 'korvauskelpoinen ala' supplies the hectare-band axis; 'osuus täydestä
    # korvauksesta' supplies the share dimension. 'asti' is bound to hectares,
    # not a date/window on legislative text. This closed role vocabulary has
    # no text-lifecycle operand. Any modifier/alternative is outside the grid.
    records: list[SpanRelationDispositionRecord] = []
    for index, binding in enumerate(view.bindings):
        role = "lead_in" if index == 0 else manifest.cells[index - 1].role
        if role is not None:
            records.append(
                SpanRelationDispositionRecord(
                    atom_id=binding.atom_id,
                    relation_id=TEMPORAL_APPLICABILITY_POPULATION,
                    start=0,
                    end=binding.text_length,
                    role=role,
                    grammar_id=_GRANT_GRID_GRAMMAR,
                    terminal=SpanDispositionTerminal.CONSTRUCTION_ACCOUNTED,
                    conclusion="no_temporal_occurrence",
                    retained_classification=None,
                    blocks_relation=False,
                )
            )
    return GridDecisionV1(TEMPORAL_APPLICABILITY_POPULATION, _GRID_TEMPORAL_RULE, 1, tuple(records))


def _checker_grouping_grid_decision(view: _GridSourceViewV1, manifest: _GridManifestV1) -> GridDecisionV1:
    # Separately: source areas, financing categories and eligible-area bands
    # designate grant parameters, not statutory fragment identities. Their
    # checked incidence expresses no member selection/coactivation relation.
    # This does not create an arm-level empty certificate or encode an edge.
    records: list[SpanRelationDispositionRecord] = []
    nonempty = tuple(b for b in view.bindings if b.text_length > 0)
    role_kinds = ("lead_in",) + tuple(c.role for c in manifest.cells if c.role is not None)
    for binding, role in zip(nonempty, role_kinds, strict=True):
        records.append(
            SpanRelationDispositionRecord(
                atom_id=binding.atom_id,
                relation_id=GENESIS_GROUPING_DEPENDENCY_POPULATION,
                start=0,
                end=len(binding.text),
                role=role,
                grammar_id=_GRANT_GRID_GRAMMAR,
                terminal=SpanDispositionTerminal.CONSTRUCTION_ACCOUNTED,
                conclusion="no_fragment_member_edge",
                retained_classification=None,
                blocks_relation=False,
            )
        )
    return GridDecisionV1(GENESIS_GROUPING_DEPENDENCY_POPULATION, _GRID_GROUPING_RULE, 1, tuple(records))


@dataclass(frozen=True, slots=True)
class GridCheckComputationV1:
    receipt: GridCheckReceiptV1 | None
    relation_results: tuple[GridRelationResultV1, ...]
    expected_decisions: tuple[GridDecisionV1, ...]
    violations: tuple[FpcpCheckViolation, ...]


def _grid_relation_result(decision: GridDecisionV1, diagnostics: list[GridDiagnosticV1]) -> GridRelationResultV1:
    codes = tuple(dict.fromkeys(diagnostics))
    result: Literal["verified", "unsupported", "violation"] = "verified"
    if any(c is not GridDiagnosticV1.DEPENDENCY_UNAVAILABLE for c in codes):
        result = "violation"
    elif codes:
        result = "unsupported"
    return GridRelationResultV1(
        decision.relation_id,
        decision.rule_id,
        1,
        result,
        codes,
        _grid_expected_records_root(decision) if result == "verified" else None,
    )


def _grid_outer_violations(results: tuple[GridRelationResultV1, ...]) -> tuple[FpcpCheckViolation, ...]:
    mapping = {
        GridDiagnosticV1.EVIDENCE_MALFORMED: FpcpCheckViolation.TABLE_EVIDENCE_MALFORMED,
        GridDiagnosticV1.SOURCE_BINDING_MISMATCH: FpcpCheckViolation.SUBJECT_MISMATCH,
        GridDiagnosticV1.SEMANTIC_MISMATCH: FpcpCheckViolation.TABLE_SEMANTIC_MISMATCH,
        GridDiagnosticV1.RELATION_MISMATCH: FpcpCheckViolation.TABLE_RELATION_MISMATCH,
        GridDiagnosticV1.FAVORABLE_WITHOUT_PROOF: FpcpCheckViolation.TABLE_FAVORABLE_WITHOUT_PROOF,
    }
    return tuple(dict.fromkeys(mapping[c] for r in results for c in r.diagnostics if c in mapping))


def _grid_favorable(decision: GridDecisionV1) -> bool:
    return any(
        type(r) is SpanRelationDispositionRecord
        and (not r.blocks_relation or r.terminal is SpanDispositionTerminal.CONSTRUCTION_ACCOUNTED)
        for r in decision.records
    )


def _grid_subject_matches_inputs(
    subject: GridSubjectV1,
    request: FinlandEnactmentGenesisRequest,
    baseline: FragmentProgrammeClaimAccount | None,
    *,
    cut2_account_root: str | None,
    int_p_bank_root: str | None,
    ordered_contribution_keys: tuple[str, ...] | None,
) -> bool:
    """Agreement with available inputs, independently of byte/J4 proof.

    Revision/digest come from the request's canonical syntax binding. The
    read/use/BSS/topology references in this subject belong to the actual J4
    computation, not the differently scoped genesis request roots. They and
    baseline roots need their actual owners; common declarations alone cannot
    prove them. A baseline here is only the checker's reconstructed baseline.
    """
    bindings = tuple(b for b in request.revision_syntax_bindings if b.revision_id == subject.revision_id)
    if (
        subject.work_id != request.work_id
        or subject.request_root != request.request_root
        or len(bindings) != 1
        or subject.source_sha256 != bindings[0].owned_bytes_digest
        or (cut2_account_root is not None and subject.cut2_account_root != cut2_account_root)
        or (int_p_bank_root is not None and subject.int_p_bank_root != int_p_bank_root)
        or (ordered_contribution_keys is not None and subject.ordered_contribution_keys != ordered_contribution_keys)
    ):
        return False
    return baseline is None or (
        subject.cut2_account_root == baseline.cut2_account_root
        and subject.int_p_bank_root == baseline.int_p_bank_root
        and subject.ordered_contribution_keys == baseline.ordered_contribution_keys
        and subject.baseline_profile_id == baseline.profile_id
        and subject.baseline_coverage_root == baseline.coverage_account_root
        and subject.baseline_account_root == baseline.account_root
    )


def _check_grid_candidate(
    request: FinlandEnactmentGenesisRequest,
    baseline: FragmentProgrammeClaimAccount | None,
    candidate: GridCandidateV1,
    dependencies: _GridDependenciesV1,
    extension: GridEvidenceExtensionV1 | None = None,
    *,
    cut2_account_root: str | None = None,
    int_p_bank_root: str | None = None,
    ordered_contribution_keys: tuple[str, ...] | None = None,
) -> GridCheckComputationV1:
    """Six ordered stages; never calls producer meaning or decision routines."""
    diagnostics: list[list[GridDiagnosticV1]] = [[], []]
    # 1. Availability. A later unsupported reading is appended at stage 4.
    for codes in diagnostics:
        if GridDiagnosticV1.DEPENDENCY_UNAVAILABLE in dependencies.diagnostics:
            codes.append(GridDiagnosticV1.DEPENDENCY_UNAVAILABLE)
    # 2. Closed decoding. Hash syntax is not proof. A failed decoding cannot
    # fabricate a typed receipt; readable favorable records still get stage 6.
    malformed = False
    integrity_diagnostics: tuple[GridDiagnosticV1, ...] = ()
    try:
        # Shape failure cannot supply a typed receipt. An internally
        # inconsistent but decodable graph can retain a fresh failure receipt;
        # it still rejects on wire ingress and at this receiving boundary.
        _grid_decode_candidate(_grid_candidate_projection(candidate), check_integrity=False)
        if extension is not None:
            _grid_decode_extension(grid_evidence_extension_projection(extension), check_integrity=False)
        integrity_diagnostics = _grid_candidate_integrity_diagnostics(candidate)
    except GridEvidenceDecodeError:
        malformed = True
        for codes in diagnostics:
            codes.append(GridDiagnosticV1.EVIDENCE_MALFORMED)
    if GridDiagnosticV1.EVIDENCE_MALFORMED in integrity_diagnostics:
        for codes in diagnostics:
            codes.append(GridDiagnosticV1.EVIDENCE_MALFORMED)
    # 3. Independently reconstruct actual subject/source bindings, including
    # the fresh mandatory J4 account. Do not stop other decidable checks merely
    # because a candidate root/subject mismatched.
    j4 = dependencies.j4
    expected_subject = None if j4 is None or baseline is None else _grid_subject(request, baseline, j4, dependencies.source_binding)
    view = (
        None
        if j4 is None or baseline is None
        else _grid_source_view(request, baseline.coverage_atoms, j4, candidate.section_eid, dependencies.source_binding)
    )
    source_mismatch = GridDiagnosticV1.SOURCE_BINDING_MISMATCH in dependencies.diagnostics
    decoded_subject = None
    try:
        decoded_subject = _grid_decode_subject(_grid_subject_projection(candidate.subject))
    except GridEvidenceDecodeError:
        pass  # Already reported at stage 2; no invented source comparison.
    if decoded_subject is not None:
        if not _grid_subject_matches_inputs(
            decoded_subject,
            request,
            baseline,
            cut2_account_root=cut2_account_root,
            int_p_bank_root=int_p_bank_root,
            ordered_contribution_keys=ordered_contribution_keys,
        ):
            source_mismatch = True
        if (
            dependencies.source_bytes is not None
            and hashlib.sha256(dependencies.source_bytes).hexdigest() != decoded_subject.source_sha256
        ):
            source_mismatch = True
        if expected_subject is not None and decoded_subject != expected_subject:
            source_mismatch = True
    if view is not None and (
        candidate.section_occurrence_id != view.section_occurrence_id
        or candidate.table_occurrence_id != view.table_occurrence_id
        or candidate.bindings != view.bindings
        or candidate.ledger != view.ledger
    ):
        source_mismatch = True
    if source_mismatch:
        for codes in diagnostics:
            codes.append(GridDiagnosticV1.SOURCE_BINDING_MISMATCH)
    # 4. Declarative matrix and supported Finnish reading. Exact bytes alone
    # are only a domain boundary; typed roles/incidence retain its conditions.
    if GridDiagnosticV1.SEMANTIC_MISMATCH in integrity_diagnostics:
        for codes in diagnostics:
            codes.append(GridDiagnosticV1.SEMANTIC_MISMATCH)
    manifests = tuple(m for m in _GRID_MANIFESTS if m.section_eid == candidate.section_eid)
    supported = view is not None and len(manifests) == 1 and _grid_matches_manifest(view, manifests[0])
    expected: tuple[GridDecisionV1, ...] = ()
    if supported and view is not None:
        manifest = manifests[0]
        meaning_decodable = True
        try:
            _grid_decode_meaning(_grid_meaning_projection(candidate.meaning))
        except GridEvidenceDecodeError:
            meaning_decodable = False
        if meaning_decodable and not _checker_meaning_matches(candidate, view, manifest):
            for codes in diagnostics:
                codes.append(GridDiagnosticV1.SEMANTIC_MISMATCH)
        # Meaning validation and each relation's source-derived records are
        # distinct computations. No cross-relation proof copying.
        expected = (_checker_temporal_grid_decision(view, manifest), _checker_grouping_grid_decision(view, manifest))
    elif not malformed:
        for codes in diagnostics:
            if GridDiagnosticV1.DEPENDENCY_UNAVAILABLE not in codes:
                codes.append(GridDiagnosticV1.DEPENDENCY_UNAVAILABLE)
    # 5. Source-derived relation records and retained commitments are separately
    # decidable; unrelated diagnostics do not suppress their comparisons.
    roots = None if malformed else _grid_commitments(candidate)
    global_commitment_mismatch = False
    if extension is not None and roots is not None:
        checker_root = leaf_hash("fi.fpcp.table_checker_result.v1", _grid_receipt_projection(extension.checker_receipt))
        global_commitment_mismatch = (
            extension.version != _GRID_EXTENSION_VERSION
            or extension.candidate != candidate
            or extension.source_binding_root != roots.source_binding_root
            or extension.meaning_root != roots.meaning_root
            or extension.producer_root != roots.producer_root
            or extension.checker_subject_root != roots.checker_subject_root
            or extension.checker_receipt.checker_subject_root != roots.checker_subject_root
            or extension.checker_receipt.checker_version != _GRID_CHECKER_VERSION
            or extension.checker_root != checker_root
            or extension.extension_root
            != leaf_hash(
                "fi.fpcp.table_extension.v1", {"producer_root": roots.producer_root, "checker_root": checker_root}
            )
        )
    expected_or_empty = expected or (
        GridDecisionV1(TEMPORAL_APPLICABILITY_POPULATION, _GRID_TEMPORAL_RULE, 1, ()),
        GridDecisionV1(GENESIS_GROUPING_DEPENDENCY_POPULATION, _GRID_GROUPING_RULE, 1, ()),
    )
    for index, (decision, codes) in enumerate(zip(expected_or_empty, diagnostics, strict=True)):
        if not malformed and not _grid_decision_envelope_valid(candidate, index):
            codes.append(GridDiagnosticV1.RELATION_MISMATCH)
        if expected and type(candidate.decisions) is tuple and index < len(candidate.decisions):
            try:
                supplied_decision = _grid_decode_decision(_grid_decision_projection(candidate.decisions[index]))
            except GridEvidenceDecodeError:
                pass  # Only the unavailable decision comparison is skipped.
            else:
                if supplied_decision != decision:
                    codes.append(GridDiagnosticV1.RELATION_MISMATCH)
        if global_commitment_mismatch or (
            extension is not None
            and roots is not None
            and extension.decision_roots[index] != roots.decision_roots[index]
        ):
            codes.append(GridDiagnosticV1.RELATION_MISMATCH)
        # 6. Always inspect syntactically readable claims, even without source.
        readable_decisions = candidate.decisions if type(candidate.decisions) is tuple else ()
        proposed = tuple(
            d
            for d in readable_decisions
            if type(d) is GridDecisionV1 and type(d.records) is tuple and d.relation_id == decision.relation_id
        )
        claimed_verified_receipt = (
            extension is not None
            and type(extension.checker_receipt) is GridCheckReceiptV1
            and type(extension.checker_receipt.relation_results) is tuple
            and index < len(extension.checker_receipt.relation_results)
            and type(extension.checker_receipt.relation_results[index]) is GridRelationResultV1
            and extension.checker_receipt.relation_results[index].result == "verified"
        )
        if extension is not None and roots is not None:
            # A fresh failure result is as decidable as success. Include the
            # candidate's stage-6 failure without trusting the retained receipt.
            fresh_codes = list(codes)
            if fresh_codes and any(_grid_favorable(d) for d in proposed):
                fresh_codes.append(GridDiagnosticV1.FAVORABLE_WITHOUT_PROOF)
            if extension.checker_receipt.relation_results[index] != _grid_relation_result(decision, fresh_codes):
                codes.append(GridDiagnosticV1.RELATION_MISMATCH)
        if codes and (any(_grid_favorable(d) for d in proposed) or claimed_verified_receipt):
            codes.append(GridDiagnosticV1.FAVORABLE_WITHOUT_PROOF)
    results = tuple(_grid_relation_result(d, codes) for d, codes in zip(expected_or_empty, diagnostics, strict=True))
    receipt = None if roots is None else GridCheckReceiptV1(roots.checker_subject_root, _GRID_CHECKER_VERSION, results)
    verified = tuple(d for d, result in zip(expected_or_empty, results, strict=True) if result.result == "verified")
    return GridCheckComputationV1(receipt, results, verified, _grid_outer_violations(results))


def check_grant_grid_candidate(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    baseline: FragmentProgrammeClaimAccount,
    candidate: GridCandidateV1,
    *,
    cut2_account_root: str,
    ordered_contribution_keys: tuple[str, ...],
    source_bytes: bytes | None = None,
    completeness_account: "OriginalEnactmentSourceCompletenessAccount | None" = None,
) -> GridCheckComputationV1:
    """Independent evidence check with a freshly reconstructed baseline."""
    dependencies = _grid_dependencies(request, source_bytes, completeness_account)
    if dependencies.source_bytes is None:
        return _check_grid_candidate(
            request,
            None,
            candidate,
            dependencies,
            cut2_account_root=cut2_account_root,
            int_p_bank_root=genesis.bounded_plain_section_content_bank.bank_root,
            ordered_contribution_keys=ordered_contribution_keys,
        )
    actual = _span_table_baseline(
        request,
        genesis,
        cut2_account_root=cut2_account_root,
        ordered_contribution_keys=ordered_contribution_keys,
        dependencies=dependencies,
    )
    if baseline != actual or check_fragment_programme_claims(
        request,
        genesis,
        actual,
        cut2_account_root=actual.cut2_account_root,
        ordered_contribution_keys=actual.ordered_contribution_keys,
        completeness_account=dependencies.j4,
        source_bytes=dependencies.source_bytes,
    ):
        dependencies = replace(
            dependencies, diagnostics=dependencies.diagnostics + (GridDiagnosticV1.SOURCE_BINDING_MISMATCH,)
        )
    return _check_grid_candidate(
        request,
        actual,
        candidate,
        dependencies,
        cut2_account_root=cut2_account_root,
        int_p_bank_root=genesis.bounded_plain_section_content_bank.bank_root,
        ordered_contribution_keys=ordered_contribution_keys,
    )


def _span_table_baseline(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    *,
    cut2_account_root: str,
    ordered_contribution_keys: tuple[str, ...],
    dependencies: _GridDependenciesV1,
) -> FragmentProgrammeClaimAccount:
    """Historical span account view; no new retained representation."""
    account, _residuals = _span_table_baseline_and_residuals(
        request, genesis,
        cut2_account_root=cut2_account_root,
        ordered_contribution_keys=ordered_contribution_keys,
        dependencies=dependencies,
    )
    return account


def _span_table_baseline_and_residuals(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    *,
    cut2_account_root: str,
    ordered_contribution_keys: tuple[str, ...],
    dependencies: _GridDependenciesV1,
) -> tuple[FragmentProgrammeClaimAccount, tuple[NamedResidualRow, ...]]:
    """Canonical pre-extension span account, without producer re-entry.

    Shares the existing baseline recognizers/rollup, not any grid meaning or
    relation logic. This direction (baseline → evidence → successor) is acyclic.
    """
    if dependencies.source_bytes is None:
        raise GridSourceUnavailableError("grid_dependency_unavailable: INCOMPLETE; no baseline")
    atoms = reconstruct_coverage_atoms(request)
    occurrences: list[TemporalApplicabilityClaimOccurrence] = []
    rows: list[AtomDispositionRow] = []
    residuals: list[NamedResidualRow] = []
    for atom in atoms:
        text = _atom_text(request, atom)
        admitted: list[TemporalApplicabilityClaimOccurrence] = []
        for clause in _observe_meta_clauses(text):
            occurrence = _admit_fixed_date_commencement(clause, atom=atom, text=text)
            if occurrence is not None:
                admitted.append(occurrence)
                occurrences.append(occurrence)
        atom_rows, named = _dispose_atom_relations(atom=atom, text=text, admitted_for_atom=tuple(admitted))
        rows.extend(atom_rows)
        residuals.extend(named)
    overlaid = _apply_f9_then_j2_profile_conjunction(request, atoms, rows, tuple(occurrences))
    span = _apply_span_disposition_v1(
        request,
        atoms,
        overlaid,
        tuple(occurrences),
        completeness_account=dependencies.j4,
        source_bytes=dependencies.source_bytes,
    )
    account = _assemble_fpcp_account(
        request,
        genesis,
        cut2_account_root=cut2_account_root,
        ordered_contribution_keys=ordered_contribution_keys,
        active_profile=FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_DISPOSITION,
        atoms=atoms,
        occurrences=occurrences,
        dispositions=span.dispositions,
        residuals=residuals,
        span_records=span.span_records,
        span_supersession=span.supersession,
    )
    return account, tuple(residuals)


def _table_successor_account(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    baseline: FragmentProgrammeClaimAccount,
    extensions: tuple[GridEvidenceExtensionV1, ...],
    decisions: tuple[GridDecisionV1, ...],
) -> FragmentProgrammeClaimAccount:
    accepted = {(r.atom_id, r.relation_id): r for d in decisions for r in d.records}
    rows: list[AtomDispositionRow] = []
    for row in baseline.atom_dispositions:
        if (row.atom_id, row.relation_id) in accepted:
            row = _rewrite_disposition_row(
                row,
                disposition=AtomDispositionKind.RELATION_SPAN_ACCOUNTED,
                irrelevance_rule_id=None,
                residual_id=None,
                consumed_span_start=None,
                consumed_span_end=None,
                retained_classification=None,
            )
        rows.append(row)
    # Replace only verified full-span grid records, in the baseline's canonical
    # record order. Every unrelated record, including multi-span atoms, survives.
    records = tuple(accepted.get((r.atom_id, r.relation_id), r) for r in baseline.span_disposition_records)
    return _assemble_fpcp_account(
        request,
        genesis,
        cut2_account_root=baseline.cut2_account_root,
        ordered_contribution_keys=baseline.ordered_contribution_keys,
        active_profile=FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_EVIDENCE,
        atoms=baseline.coverage_atoms,
        occurrences=list(baseline.temporal_occurrences),
        dispositions=rows,
        residuals=list(baseline.named_residuals),
        span_records=records,
        span_supersession=baseline.span_supersession,
        table_extensions=extensions,
    )


def _produce_table_evidence_account(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    *,
    cut2_account_root: str,
    ordered_contribution_keys: tuple[str, ...],
    completeness_account: "OriginalEnactmentSourceCompletenessAccount | None",
    source_bytes: bytes | None,
) -> FragmentProgrammeClaimAccount:
    dependencies = _grid_dependencies(request, source_bytes, completeness_account)
    if dependencies.source_bytes is None:
        raise GridSourceUnavailableError("grid_dependency_unavailable: INCOMPLETE; source bytes required")
    baseline = _span_table_baseline(
        request,
        genesis,
        cut2_account_root=cut2_account_root,
        ordered_contribution_keys=ordered_contribution_keys,
        dependencies=dependencies,
    )
    j4 = dependencies.j4
    subject = None if j4 is None else _grid_subject(request, baseline, j4, dependencies.source_binding)
    extensions: list[GridEvidenceExtensionV1] = []
    accepted: list[GridDecisionV1] = []
    if subject is not None and j4 is not None and not dependencies.diagnostics:
        for manifest in _GRID_MANIFESTS:
            view = _grid_source_view(request, baseline.coverage_atoms, j4, manifest.section_eid, dependencies.source_binding)
            if view is None or not _grid_matches_manifest(view, manifest):
                continue  # Actual baseline rows/records remain; no invented atom.
            meaning = _producer_grid_meaning(view, manifest)
            candidate = GridCandidateV1(
                subject,
                view.section_eid,
                view.section_occurrence_id,
                view.table_occurrence_id,
                _GRANT_GRID_GRAMMAR,
                view.bindings,
                view.ledger,
                meaning,
                _producer_grid_decisions(meaning),
            )
            checked = _check_grid_candidate(request, baseline, candidate, dependencies)
            if checked.receipt is not None:
                extensions.append(seal_grid_evidence_extension(candidate, checked.receipt))
                accepted.extend(checked.expected_decisions)
    return _table_successor_account(request, genesis, baseline, tuple(extensions), tuple(accepted))


def _grid_extension_population_violations(
    extensions: tuple[GridEvidenceExtensionV1, ...],
) -> tuple[FpcpCheckViolation, ...]:
    """Envelope law precedes source availability and individual proof results."""
    if type(extensions) is not tuple or any(
        type(e) is not GridEvidenceExtensionV1
        or type(e.candidate) is not GridCandidateV1
        or type(e.candidate.subject) is not GridSubjectV1
        for e in extensions
    ):
        return (FpcpCheckViolation.TABLE_EVIDENCE_MALFORMED,)
    sections = tuple(e.candidate.section_eid for e in extensions)
    occurrences = tuple(e.candidate.section_occurrence_id for e in extensions)
    if (
        len(set(sections)) != len(sections)
        or len(set(occurrences)) != len(occurrences)
        or sections != tuple(m.section_eid for m in _GRID_MANIFESTS if m.section_eid in sections)
    ):
        return (FpcpCheckViolation.TABLE_EVIDENCE_MALFORMED,)
    # Every grid in this successor declares the same pre-extension account and
    # J4 source subject. Equality checks consistency, never the truth of roots
    # whose owners are unavailable. No first-extension value becomes authority.
    if extensions and any(e.candidate.subject != extensions[0].candidate.subject for e in extensions[1:]):
        return (FpcpCheckViolation.SUBJECT_MISMATCH,)
    return ()


def _check_table_evidence_account(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    account: FragmentProgrammeClaimAccount,
    *,
    cut2_account_root: str,
    ordered_contribution_keys: tuple[str, ...],
    completeness_account: "OriginalEnactmentSourceCompletenessAccount | None",
    source_bytes: bytes | None,
) -> tuple[FpcpCheckViolation, ...]:
    if account.payment_list_extensions:
        return (FpcpCheckViolation.PAYMENT_LIST_EVIDENCE_MALFORMED,)
    dependencies = _grid_dependencies(request, source_bytes, completeness_account)
    if dependencies.source_bytes is None:
        return _check_unavailable_grid_account(
            request,
            genesis,
            account,
            dependencies,
            cut2_account_root=cut2_account_root,
            ordered_contribution_keys=ordered_contribution_keys,
        )
    baseline = _span_table_baseline(
        request,
        genesis,
        cut2_account_root=cut2_account_root,
        ordered_contribution_keys=ordered_contribution_keys,
        dependencies=dependencies,
    )
    # The actual receiving baseline must pass its own owning checker. It is
    # rebuilt from source and the old span law, never obtained from a favorable
    # candidate account or a recursive call to the producer.
    inherited = check_fragment_programme_claims(
        request,
        genesis,
        baseline,
        cut2_account_root=cut2_account_root,
        ordered_contribution_keys=ordered_contribution_keys,
        completeness_account=dependencies.j4,
        source_bytes=dependencies.source_bytes,
    )
    violations: list[FpcpCheckViolation] = []
    accepted: list[GridDecisionV1] = []
    results: list[GridRelationResultV1] = []
    extensions = account.table_extensions
    if type(extensions) is not tuple or any(
        type(e) is not GridEvidenceExtensionV1
        or type(e.candidate) is not GridCandidateV1
        or type(e.candidate.subject) is not GridSubjectV1
        for e in extensions
    ):
        violations.append(FpcpCheckViolation.TABLE_EVIDENCE_MALFORMED)
        extensions = ()
    population_violations = _grid_extension_population_violations(extensions)
    violations.extend(population_violations)
    for extension in extensions:
        checked = _check_grid_candidate(
            request,
            baseline,
            extension.candidate,
            dependencies,
            extension,
            cut2_account_root=cut2_account_root,
            int_p_bank_root=genesis.bounded_plain_section_content_bank.bank_root,
            ordered_contribution_keys=ordered_contribution_keys,
        )
        results.extend(checked.relation_results)
        if not population_violations and not inherited:
            accepted.extend(checked.expected_decisions)
    # Map ordered diagnostics first; preserve other canonical violations after.
    violations = list(_grid_outer_violations(tuple(results))) + violations + list(inherited)
    if GridDiagnosticV1.SOURCE_BINDING_MISMATCH in dependencies.diagnostics:
        violations.append(FpcpCheckViolation.SUBJECT_MISMATCH)
    hashable_extensions = tuple(e for e in extensions if type(e.extension_root) is str)
    expected = _table_successor_account(request, genesis, baseline, hashable_extensions, tuple(accepted))
    if account.coverage_atoms != expected.coverage_atoms:
        violations.append(FpcpCheckViolation.HORIZON_MISMATCH)
    if (
        account.atom_dispositions != expected.atom_dispositions
        or account.span_disposition_records != expected.span_disposition_records
    ):
        violations.append(FpcpCheckViolation.ATOM_TOTALITY)
        # A readable favorable grid claim in final rows also requires proof,
        # even when the extension/decision was omitted or unreadable.
        actual_rows = {(r.atom_id, r.relation_id): r for r in expected.atom_dispositions}
        favorable_row_without_proof = any(
            r.disposition not in _BLOCKING_ATOM_DISPOSITIONS
            and (
                (actual := actual_rows.get((r.atom_id, r.relation_id))) is None
                or actual.disposition in _BLOCKING_ATOM_DISPOSITIONS
            )
            for r in account.atom_dispositions
        )
        expected_spans = set(expected.span_disposition_records)
        favorable_span_without_proof = any(
            not r.blocks_relation and r not in expected_spans for r in account.span_disposition_records
        )
        if favorable_row_without_proof or favorable_span_without_proof:
            violations.append(FpcpCheckViolation.TABLE_FAVORABLE_WITHOUT_PROOF)
    if any(r not in account.named_residuals for r in baseline.named_residuals):
        violations.append(FpcpCheckViolation.RESIDUAL_DROPPED)
    if (
        account.work_id,
        account.bound_bss_claim_root,
        account.bound_bss_source_set_root,
        account.int_p_bank_root,
        account.cut2_account_root,
        account.ordered_contribution_keys,
    ) != (
        expected.work_id,
        expected.bound_bss_claim_root,
        expected.bound_bss_source_set_root,
        expected.int_p_bank_root,
        expected.cut2_account_root,
        expected.ordered_contribution_keys,
    ):
        violations.append(FpcpCheckViolation.SUBJECT_MISMATCH)
    if account.grouping != expected.grouping or account.empty_coverages != expected.empty_coverages:
        violations.append(FpcpCheckViolation.EMPTY_COVERAGE_FORGED)
    if account.outcome != expected.outcome:
        violations.append(FpcpCheckViolation.OUTCOME_INCONSISTENT)
    # Full retained-object comparison includes every inherited field, witness,
    # span, supersession, record order, receipt preimage and final commitment.
    # Same counts or a resealed account root cannot hide any such difference.
    if account != expected:
        violations.append(FpcpCheckViolation.ACCOUNT_ROOT)
    return tuple(dict.fromkeys(violations))


def table_evidence_crosswalk(
    request: FinlandEnactmentGenesisRequest,
    baseline: FragmentProgrammeClaimAccount,
    successor: FragmentProgrammeClaimAccount,
    *,
    source_bytes: bytes | None = None,
) -> CrosswalkV1:
    """Full qualification projection; callers must check both accounts first."""
    from lawvm.finland.exact_source_topology.check import check_finland_exact_source_topology

    _grid_require(baseline.profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_DISPOSITION)
    _grid_require(successor.profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_EVIDENCE)
    _grid_require(baseline.coverage_atoms == successor.coverage_atoms)
    before = {(r.atom_id, r.relation_id): r for r in baseline.atom_dispositions}
    after = {(r.atom_id, r.relation_id): r for r in successor.atom_dispositions}
    keys = tuple(
        (a.atom_id, relation)
        for a in baseline.coverage_atoms
        for relation in (TEMPORAL_APPLICABILITY_POPULATION, GENESIS_GROUPING_DEPENDENCY_POPULATION)
    )
    _grid_require(
        len(before) == len(baseline.atom_dispositions) == len(keys) == len(after) == len(successor.atom_dispositions)
    )
    _grid_require(set(before) == set(after) == set(keys))
    provenance: dict[tuple[str, str], tuple[GridEvidenceExtensionV1, str]] = {}
    for extension in successor.table_extensions:
        for decision, decision_root in zip(extension.candidate.decisions, extension.decision_roots, strict=True):
            for record in decision.records:
                key = (record.atom_id, record.relation_id)
                _grid_require(key not in provenance)
                provenance[key] = (extension, decision_root)
    rows: list[CrosswalkRowV1] = []
    for atom in baseline.coverage_atoms:
        for relation in (TEMPORAL_APPLICABILITY_POPULATION, GENESIS_GROUPING_DEPENDENCY_POPULATION):
            key = (atom.atom_id, relation)
            old_spans = tuple(r for r in baseline.span_disposition_records if (r.atom_id, r.relation_id) == key)
            new_spans = tuple(r for r in successor.span_disposition_records if (r.atom_id, r.relation_id) == key)
            changed = before[key] != after[key] or old_spans != new_spans
            evidence = provenance.get(key)
            _grid_require(not changed or evidence is not None)
            roots = None if not changed else evidence
            rows.append(
                CrosswalkRowV1(
                    atom.revision_id,
                    atom.atom_id,
                    atom.unit_id,
                    str(atom.channel),
                    relation,
                    baseline.profile_id,
                    successor.profile_id,
                    before[key],
                    after[key],
                    before[key].witness_root,
                    after[key].witness_root,
                    old_spans,
                    new_spans,
                    None if roots is None else roots[0].source_binding_root,
                    None if roots is None else roots[0].meaning_root,
                    None if roots is None else roots[1],
                    None if roots is None else roots[0].checker_root,
                    "checked_grid_successor" if changed else "unchanged",
                )
            )
    # Source context belongs to the actual read/topology owners, including a
    # fresh contradicted J4 read for an unsupported changed source. An extension
    # is optional evidence and cannot supply the enclosing source authority.
    revisions = {a.revision_id for a in baseline.coverage_atoms}
    byte_rows = tuple(r for r in request.exact_source_topology.request.owned_byte_rows if r.revision_id in revisions)
    _grid_require(len(byte_rows) == 1)
    raw = byte_rows[0].owned_bytes if source_bytes is None else source_bytes
    _grid_require(raw == byte_rows[0].owned_bytes)
    _grid_require(
        not check_finland_exact_source_topology(request.exact_source_topology.request, request.exact_source_topology).violations
    )
    _grid_require(request.bound_topology_root == request.exact_source_topology.topology_root)
    j4 = _completeness_account_for_span_inputs(raw)
    _grid_require(j4 is not None and j4.selected_read_root is not None)
    if j4 is None or j4.selected_read_root is None:
        raise GridEvidenceDecodeError("source_read_required")
    topology_root = j4.exact_topology_root if j4.exact_topology_root is not None else request.bound_topology_root
    _grid_require(topology_root is not None)
    if topology_root is None:
        raise GridEvidenceDecodeError("source_topology_required")
    return CrosswalkV1(
        "fi.fpcp.table_crosswalk.v1",
        baseline.coverage_account_root,
        baseline.account_root,
        successor.coverage_account_root,
        successor.account_root,
        j4.selected_read_root,
        topology_root,
        hashlib.sha256(raw).hexdigest(),
        tuple(rows),
    )


class TableCrosswalkRowProjection(TypedDict):
    revision_id: str
    atom_id: str
    unit_id: str
    channel: str
    relation_id: str
    baseline_profile_id: str
    successor_profile_id: str
    baseline_disposition: dict[str, object]
    successor_disposition: dict[str, object]
    baseline_witness_root: str
    successor_witness_root: str
    baseline_span_records: list[dict[str, object]]
    successor_span_records: list[dict[str, object]]
    source_binding_root: str | None
    meaning_root: str | None
    producer_decision_root: str | None
    checker_root: str | None
    transition: str


class TableEvidenceCrosswalkProjection(TypedDict):
    version: str
    baseline_coverage_root: str
    baseline_account_root: str
    successor_coverage_root: str
    successor_account_root: str
    selected_read_root: str
    exact_topology_root: str
    source_sha256: str
    rows: list[TableCrosswalkRowProjection]


def table_evidence_crosswalk_projection(
    row: CrosswalkV1,
) -> TableEvidenceCrosswalkProjection:
    return {
        "version": row.version,
        "baseline_coverage_root": row.baseline_coverage_root,
        "baseline_account_root": row.baseline_account_root,
        "successor_coverage_root": row.successor_coverage_root,
        "successor_account_root": row.successor_account_root,
        "selected_read_root": row.selected_read_root,
        "exact_topology_root": row.exact_topology_root,
        "source_sha256": row.source_sha256,
        "rows": [
            {
                "revision_id": r.revision_id,
                "atom_id": r.atom_id,
                "unit_id": r.unit_id,
                "channel": r.channel,
                "relation_id": r.relation_id,
                "baseline_profile_id": r.baseline_profile_id,
                "successor_profile_id": r.successor_profile_id,
                "baseline_disposition": _grid_row_projection(r.baseline_disposition),
                "successor_disposition": _grid_row_projection(r.successor_disposition),
                "baseline_witness_root": r.baseline_witness_root,
                "successor_witness_root": r.successor_witness_root,
                "baseline_span_records": [_grid_span_projection(s) for s in r.baseline_span_records],
                "successor_span_records": [_grid_span_projection(s) for s in r.successor_span_records],
                "source_binding_root": r.source_binding_root,
                "meaning_root": r.meaning_root,
                "producer_decision_root": r.producer_decision_root,
                "checker_root": r.checker_root,
                "transition": r.transition,
            }
            for r in row.rows
        ],
    }


def check_table_evidence_crosswalk(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    baseline: FragmentProgrammeClaimAccount,
    successor: FragmentProgrammeClaimAccount,
    crosswalk: CrosswalkV1,
    *,
    source_bytes: bytes | None = None,
) -> tuple[FpcpCheckViolation, ...]:
    """Verify both owning accounts and the entire ordered review projection."""
    violations = list(
        check_fragment_programme_claims(
            request,
            genesis,
            baseline,
            cut2_account_root=baseline.cut2_account_root,
            ordered_contribution_keys=baseline.ordered_contribution_keys,
            source_bytes=source_bytes,
        )
    )
    violations.extend(
        check_fragment_programme_claims(
            request,
            genesis,
            successor,
            cut2_account_root=baseline.cut2_account_root,
            ordered_contribution_keys=baseline.ordered_contribution_keys,
            source_bytes=source_bytes,
        )
    )
    if violations:
        return tuple(dict.fromkeys(violations))
    try:
        expected = table_evidence_crosswalk(request, baseline, successor, source_bytes=source_bytes)
    except GridEvidenceDecodeError:
        return (FpcpCheckViolation.TABLE_EVIDENCE_MALFORMED,)
    if crosswalk != expected:
        return (FpcpCheckViolation.TABLE_EVIDENCE_MALFORMED,)
    return ()


def _unavailable_inline_span_binding(
    request: FinlandEnactmentGenesisRequest,
) -> InlineSourceSpanBinding | None:
    """Locate only the existing J4/RAVC byte-dependent scope from retained syntax.

    This observation neither rebinds bytes nor supplies a J4 account/baseline.
    Submitted record grammars and favorable dispositions are not premises.
    """
    from lawvm.finland.original_enactment_source_completeness.content_families import project_unsupported_section
    from lawvm.finland.regulated_action_validity import NATIVE_ATOM_ID, NATIVE_REVISION_ID

    bindings: list[InlineSourceSpanBinding] = []
    for attempt in request.exact_source_topology.account.attempts:
        if attempt.revision_id != NATIVE_REVISION_ID:
            continue
        units = _revision_unit_index(request, attempt.revision_id, {})
        if units is None:
            continue
        by_id = {o.occurrence_id: o for o in attempt.occurrences}
        for occurrence in attempt.occurrences:
            unit = units.get(occurrence.syntax_unit_id)
            if unit is None or unit.local_name != "section" or occurrence.source_eid is None:
                continue
            projection = project_unsupported_section(
                section_eid=occurrence.source_eid,
                section=occurrence,
                by_id=by_id,
                units=units,
                blocked=False,
            )
            if projection.inline is None:
                continue
            binding = _inline_source_span_shape(projection.inline)
            if binding is not None and (
                f"{attempt.revision_id}|{binding.contribution.spans[2].syntax_unit_id}|element_tail" == NATIVE_ATOM_ID
            ):
                bindings.append(binding)
    return bindings[0] if len(bindings) == 1 else None


def _retained_inline_span_envelope_violations(
    binding: InlineSourceSpanBinding,
    atom: CoverageAtom,
    record: SpanRelationDispositionRecord,
) -> tuple[FpcpCheckViolation, ...]:
    """Check the existing owner's record envelope, never its byte-derived proof."""
    from lawvm.finland.original_enactment_source_completeness import SourceSpanRole
    from lawvm.finland.regulated_action_validity import RETAINED_REGULATED_ACTION_CONDITION

    # A complete honest unsupported channel is permitted without a construction.
    if record == _span_record(
        atom_id=atom.atom_id,
        relation_id=record.relation_id,
        start=0,
        end=atom.text_length,
        role="remaining_residual",
        grammar_id="",
        terminal=SpanDispositionTerminal.REMAINING_RESIDUAL,
        conclusion="remaining_residual",
    ):
        return ()
    host, term, tail = binding.contribution.spans
    role: str | None = None
    grammar = ""
    conclusion = ""
    retention: str | None = None
    temporal = record.relation_id == TEMPORAL_APPLICABILITY_POPULATION
    if atom.channel is CoverageChannel.ELEMENT_TEXT and (record.start, record.end) == (0, atom.text_length):
        if atom.unit_id == host.syntax_unit_id:
            role = "inline_definition_host"
        elif atom.unit_id == term.syntax_unit_id:
            role = "inline_defined_term"
        grammar = _INLINE_DEFINITION_JOIN_GRAMMAR_ID
        conclusion = "no_temporal_occurrence" if temporal else "no_grouping_edge"
    elif (
        atom.unit_id == tail.syntax_unit_id
        and atom.channel is CoverageChannel.ELEMENT_TAIL
        and tail.role is SourceSpanRole.TAIL
    ):
        for span in binding.tail_layout:
            if (record.start, record.end) != (span.start, span.end):
                continue
            if span.role == "unconsumed_sentence_1":
                role, grammar = "definition_continuation", _INLINE_DEFINITION_JOIN_GRAMMAR_ID
                conclusion = "no_temporal_occurrence" if temporal else "no_grouping_edge"
            elif span.role == "unconsumed_sentence_2":
                role, grammar = "plan_membership_antecedent", _PLAN_MEMBERSHIP_ANTECEDENT_GRAMMAR_ID
                conclusion = (
                    "no_calendar_bound_source_described_membership" if temporal else "no_intra_act_grouping_edge"
                )
            elif span.role == "consumed_sentence_3":
                role, grammar = "regulated_action_condition", _RAVC_GRAMMAR_ID
                conclusion = "retained_regulated_action_condition" if temporal else "no_fragment_member_edge"
                retention = RETAINED_REGULATED_ACTION_CONDITION if temporal else None
            elif span.role == "unconsumed_whitespace":
                role = "layout_whitespace"
                conclusion = "layout_only"
    if record.blocks_relation:
        grammar, conclusion, retention = "", "remaining_residual", None
    elif record.terminal is not (
        SpanDispositionTerminal.LAYOUT_ONLY
        if role == "layout_whitespace"
        else SpanDispositionTerminal.CONSTRUCTION_ACCOUNTED
    ):
        return (FpcpCheckViolation.ATOM_TOTALITY,)
    if role is None or record != _span_record(
        atom_id=atom.atom_id,
        relation_id=record.relation_id,
        start=record.start,
        end=record.end,
        role=role,
        grammar_id=grammar,
        terminal=record.terminal,
        conclusion=conclusion,
        retained_classification=retention,
    ):
        return (FpcpCheckViolation.ATOM_TOTALITY,)
    return ()


def _check_unavailable_grid_account(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    account: FragmentProgrammeClaimAccount,
    dependencies: _GridDependenciesV1,
    *,
    cut2_account_root: str,
    ordered_contribution_keys: tuple[str, ...],
) -> tuple[FpcpCheckViolation, ...]:
    """INCOMPLETE byte check; validate retained syntax/claims without a baseline."""
    violations: list[FpcpCheckViolation] = []
    extensions = account.table_extensions
    violations.extend(_grid_extension_population_violations(extensions))
    if type(extensions) is not tuple:
        extensions = ()
        violations.append(FpcpCheckViolation.TABLE_EVIDENCE_MALFORMED)
    results: list[GridRelationResultV1] = []
    for extension in extensions:
        if (
            type(extension) is not GridEvidenceExtensionV1
            or type(extension.candidate) is not GridCandidateV1
            or type(extension.candidate.subject) is not GridSubjectV1
        ):
            violations.append(FpcpCheckViolation.TABLE_EVIDENCE_MALFORMED)
            continue
        checked = _check_grid_candidate(
            request,
            None,
            extension.candidate,
            dependencies,
            extension,
            cut2_account_root=cut2_account_root,
            int_p_bank_root=genesis.bounded_plain_section_content_bank.bank_root,
            ordered_contribution_keys=ordered_contribution_keys,
        )
        results.extend(checked.relation_results)
    # Frozen syntax still owns a decidable population even though byte/read/J4
    # proof is unavailable. These checks do not reconstruct a span baseline.
    atoms = reconstruct_coverage_atoms(request)
    if account.coverage_atoms != atoms:
        violations.append(FpcpCheckViolation.HORIZON_MISMATCH)
    keys = {
        (a.atom_id, relation)
        for a in atoms
        for relation in (TEMPORAL_APPLICABILITY_POPULATION, GENESIS_GROUPING_DEPENDENCY_POPULATION)
    }
    if (
        len(account.atom_dispositions) != len(keys)
        or {(r.atom_id, r.relation_id) for r in account.atom_dispositions} != keys
    ):
        violations.append(FpcpCheckViolation.ATOM_TOTALITY)
    # Re-admit through the canonical syntax owner across the entire horizon.
    # This is syntax evidence, not a byte-derived span baseline.
    occurrences: list[TemporalApplicabilityClaimOccurrence] = []
    syntax_rows: list[AtomDispositionRow] = []
    syntax_residuals: list[NamedResidualRow] = []
    for atom in atoms:
        text = _atom_text(request, atom)
        admitted = _admit_temporal_occurrences(
            _observe_meta_clauses(text),
            atom=atom,
            text=text,
            admit_expiry=_same_act_expiry_admitted(request),
        )
        occurrences.extend(admitted)
        rows, named = _dispose_atom_relations(atom=atom, text=text, admitted_for_atom=admitted)
        syntax_rows.extend(rows)
        syntax_residuals.extend(named)
    syntax_rows = _apply_f9_then_j2_profile_conjunction(request, atoms, syntax_rows, tuple(occurrences))
    syntax_rows = _apply_commencement_grouping_lemma(request, atoms, syntax_rows, tuple(occurrences))
    if account.temporal_occurrences != tuple(occurrences):
        violations.append(FpcpCheckViolation.OCCURRENCE_PAYLOAD)
    # Check every retained occurrence preimage, including producer-only claims.
    for occurrence in account.temporal_occurrences:
        if occurrence.occurrence_evidence_root != occurrence_evidence_root_for(
            construction_family_id=occurrence.construction_family_id,
            expression_kind=occurrence.expression_kind,
            calendar_date=occurrence.payload.calendar_date,
            temporal_qualifier=occurrence.payload.temporal_qualifier,
            binding_kind=occurrence.target_binding.kind,
            provision_ref=occurrence.target_binding.provision_ref,
            syntax_witness=occurrence.syntax_witness,
            disposition=occurrence.disposition,
        ):
            violations.extend((FpcpCheckViolation.OCCURRENCE_ROOT, FpcpCheckViolation.ACCOUNT_ROOT))

    binding = _unavailable_inline_span_binding(request)
    deferred_atoms: set[str] = set()
    if binding is not None:
        from lawvm.finland.original_enactment_source_completeness import SourceSpanRole
        from lawvm.finland.regulated_action_validity import NATIVE_REVISION_ID

        deferred_atoms = {
            f"{NATIVE_REVISION_ID}|{span.syntax_unit_id}|{CoverageChannel.ELEMENT_TAIL if span.role is SourceSpanRole.TAIL else CoverageChannel.ELEMENT_TEXT}"
            for span in binding.contribution.spans
        }
    supersession = account.span_supersession
    if supersession is not None and (binding is None or supersession != _sentence3_supersession_record()):
        violations.append(FpcpCheckViolation.RESIDUAL_DROPPED)
        supersession = None
    if (
        supersession is not None
        and _span_record(
            atom_id=supersession.atom_id,
            relation_id=supersession.relation_id,
            start=supersession.start,
            end=supersession.end,
            role="regulated_action_condition",
            grammar_id=supersession.grammar_id,
            terminal=SpanDispositionTerminal.CONSTRUCTION_ACCOUNTED,
            conclusion="retained_regulated_action_condition",
            retained_classification=supersession.retained_classification,
        )
        not in account.span_disposition_records
    ):
        violations.append(FpcpCheckViolation.RESIDUAL_DROPPED)
        supersession = None
    # Only the existing inline owner's byte-derived semantics remain deferred.
    # Retained spans must still obey channel bounds, complete disjoint coverage,
    # terminal/blocking coherence, and the canonical row rollup.
    atoms_by_id = {a.atom_id: a for a in atoms}
    deferred_records = [r for r in account.span_disposition_records if r.atom_id in deferred_atoms]
    for atom_id in deferred_atoms:
        for relation in (TEMPORAL_APPLICABILITY_POPULATION, GENESIS_GROUPING_DEPENDENCY_POPULATION):
            records = sorted(
                (r for r in deferred_records if r.atom_id == atom_id and r.relation_id == relation),
                key=lambda r: r.start,
            )
            cursor = 0
            for record in records:
                if binding is not None:
                    violations.extend(_retained_inline_span_envelope_violations(binding, atoms_by_id[atom_id], record))
                if (
                    record.start != cursor
                    or record.end <= record.start
                    or record.end > atoms_by_id[atom_id].text_length
                    or record.blocks_relation
                    != (
                        record.terminal in (SpanDispositionTerminal.REMAINING_RESIDUAL, SpanDispositionTerminal.REFUSED)
                    )
                ):
                    violations.append(FpcpCheckViolation.ATOM_TOTALITY)
                # A layout claim has an independently observable whitespace
                # premise even when its surrounding construction needs bytes.
                if record.terminal is SpanDispositionTerminal.LAYOUT_ONLY and (
                    not _atom_text(request, atoms_by_id[atom_id])[record.start : record.end].isspace()
                    or record
                    != _span_record(
                        atom_id=atom_id,
                        relation_id=relation,
                        start=record.start,
                        end=record.end,
                        role="layout_whitespace",
                        grammar_id="",
                        terminal=SpanDispositionTerminal.LAYOUT_ONLY,
                        conclusion="layout_only",
                    )
                ):
                    violations.append(FpcpCheckViolation.ATOM_TOTALITY)
                cursor = record.end
            if cursor != atoms_by_id[atom_id].text_length:
                violations.append(FpcpCheckViolation.ATOM_TOTALITY)
    if any((r.atom_id, r.relation_id) not in keys for r in account.span_disposition_records):
        violations.append(FpcpCheckViolation.ATOM_TOTALITY)
    if supersession is not None:
        from lawvm.finland.regulated_action_validity import RETAINED_REGULATED_ACTION_CONDITION

        syntax_rows = [
            _rewrite_disposition_row(
                r,
                disposition=AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE,
                irrelevance_rule_id=r.irrelevance_rule_id,
                residual_id=None,
                consumed_span_start=r.consumed_span_start,
                consumed_span_end=r.consumed_span_end,
                retained_classification=RETAINED_REGULATED_ACTION_CONDITION,
            )
            if (r.atom_id, r.relation_id) == (supersession.atom_id, supersession.relation_id)
            else r
            for r in syntax_rows
        ]
    # Full-channel fallback residuals belong to the finisher's row traversal,
    # not the inline prefix. Reuse that traversal and the inline owner's order
    # to check the complete submitted array, including relative placement across
    # other retained records. Only the submitted preimages are reused here;
    # no actual byte-derived baseline or positive proof is constructed.
    inline_records = [r for r in deferred_records if r.role != "remaining_residual"]
    syntax_overlay = _finish_span_dispositions(
        atoms, syntax_rows, _inline_span_record_traversal(inline_records), supersession=supersession
    )
    if account.span_disposition_records != syntax_overlay.span_records:
        violations.append(FpcpCheckViolation.ATOM_TOTALITY)
    syntax_by_key = {(r.atom_id, r.relation_id): r for r in syntax_overlay.dispositions}
    if tuple((r.atom_id, r.relation_id) for r in account.atom_dispositions) != tuple(syntax_by_key):
        violations.append(FpcpCheckViolation.ATOM_TOTALITY)
    for row in account.atom_dispositions:
        if row != syntax_by_key.get((row.atom_id, row.relation_id)):
            violations.append(FpcpCheckViolation.ATOM_TOTALITY)
            if row.disposition not in _BLOCKING_ATOM_DISPOSITIONS:
                violations.append(FpcpCheckViolation.TABLE_FAVORABLE_WITHOUT_PROOF)
    expected_noninline = tuple(r for r in syntax_overlay.span_records if r.atom_id not in deferred_atoms)
    actual_noninline = tuple(r for r in account.span_disposition_records if r.atom_id not in deferred_atoms)
    if actual_noninline != expected_noninline:
        violations.append(FpcpCheckViolation.ATOM_TOTALITY)
        if any(not r.blocks_relation and r not in expected_noninline for r in actual_noninline):
            violations.append(FpcpCheckViolation.TABLE_FAVORABLE_WITHOUT_PROOF)
    for row in account.atom_dispositions:
        witness = atom_disposition_witness_root_for(
            atom_id=row.atom_id,
            relation_id=row.relation_id,
            disposition=row.disposition,
            irrelevance_rule_id=row.irrelevance_rule_id,
            residual_id=row.residual_id,
            consumed_span_start=row.consumed_span_start,
            consumed_span_end=row.consumed_span_end,
        )
        if row.witness_root != witness:
            violations.append(FpcpCheckViolation.ATOM_TOTALITY)
    for row in account.named_residuals:
        if row.residual_root != named_residual_root_for(
            residual_id=row.residual_id,
            relation_id=row.relation_id,
            locus_section_eid=row.locus_section_eid,
            atom_id=row.atom_id,
            disposition_class=row.disposition_class,
        ):
            violations.append(FpcpCheckViolation.RESIDUAL_DROPPED)
    if (
        account.work_id,
        account.bound_bss_claim_root,
        account.bound_bss_source_set_root,
        account.int_p_bank_root,
        account.cut2_account_root,
        account.ordered_contribution_keys,
    ) != (
        request.work_id,
        request.bound_bss_claim_root,
        request.bound_bss_source_set_root,
        genesis.bounded_plain_section_content_bank.bank_root,
        cut2_account_root,
        ordered_contribution_keys,
    ):
        violations.append(FpcpCheckViolation.SUBJECT_MISMATCH)
    # Recompute retained-input rollup/commitments only. This is not an actual
    # source baseline and cannot prove the unavailable span decisions.
    hashable_extensions = tuple(
        e for e in extensions if type(e) is GridEvidenceExtensionV1 and type(e.extension_root) is str
    )
    retained = _assemble_fpcp_account(
        request,
        genesis,
        cut2_account_root=cut2_account_root,
        ordered_contribution_keys=ordered_contribution_keys,
        active_profile=account.profile_id,
        atoms=account.coverage_atoms,
        occurrences=occurrences,
        dispositions=list(account.atom_dispositions),
        residuals=syntax_residuals,
        span_records=account.span_disposition_records,
        span_supersession=supersession,
        table_extensions=hashable_extensions,
    )
    if account.named_residuals != retained.named_residuals:
        violations.append(FpcpCheckViolation.RESIDUAL_DROPPED)
    if account.member_bundles != retained.member_bundles:
        violations.append(FpcpCheckViolation.MEMBER_COMPOSITION)
    if account.grouping != retained.grouping or account.empty_coverages != retained.empty_coverages:
        violations.append(FpcpCheckViolation.EMPTY_COVERAGE_FORGED)
    if account.act_level_attachment != retained.act_level_attachment:
        violations.append(FpcpCheckViolation.ATTACHMENT_MISMATCH)
    if account.coverage_account_root != retained.coverage_account_root or account.account_root != retained.account_root:
        violations.append(FpcpCheckViolation.ACCOUNT_ROOT)
    if account.outcome != retained.outcome:
        violations.append(FpcpCheckViolation.OUTCOME_INCONSISTENT)
    if account.outcome is FragmentProgrammeClaimOutcome.PRODUCED:
        violations.extend((FpcpCheckViolation.TABLE_FAVORABLE_WITHOUT_PROOF, FpcpCheckViolation.OUTCOME_INCONSISTENT))
    return tuple(dict.fromkeys((*_grid_outer_violations(tuple(results)), *violations)))


# Closed original payment-exclusion evidence. This is a sibling profile;
# neither its receipt nor the table sibling supplies mutation/readiness authority.
_PAYMENT_LIST_GRAMMAR = "fi.original_payment_exclusion_list.v1"
_LIST_CHECKER_VERSION = "fi.fpcp.payment_list_independent_checker.v1"
_LIST_EXTENSION_VERSION = "fi.fpcp.payment_list_evidence_extension.v1"
_LIST_TEMPORAL_RULE = "fpcp_payment_exclusion_no_text_window_v1"
_LIST_GROUPING_RULE = "fpcp_payment_exclusion_no_member_edge_v1"


class ListDiagnosticV1(StrEnum):
    DEPENDENCY_UNAVAILABLE = "payment_list_dependency_unavailable"
    EVIDENCE_MALFORMED = "payment_list_evidence_malformed"
    SOURCE_BINDING_MISMATCH = "payment_list_source_binding_mismatch"
    SEMANTIC_MISMATCH = "payment_list_semantic_mismatch"
    RELATION_MISMATCH = "payment_list_relation_mismatch"
    FAVORABLE_WITHOUT_PROOF = "payment_list_favorable_without_proof"


# Same existing source-context owner/projection; no second source identity.
ListSubjectV1 = GridSubjectV1


@dataclass(frozen=True, slots=True)
class ListChannelV1:
    atom_id: str
    atom_root: str
    revision_id: str
    unit_id: str
    channel: str
    section_eid: str
    section_occurrence_id: str
    subsection_occurrence_id: str
    paragraph_occurrence_id: str
    label_occurrence_id: str | None
    item_occurrence_id: str | None
    order: int | None
    kind: Literal["intro", "label", "item"]
    text: str
    text_digest: str
    text_length: int
    start: int
    end: int


ListRoleKindV1 = Literal[
    "intro_nonpayment",
    "item_label",
    "kitchen_garden",
    "woody_energy_crop_area",
    "other_hemp_area",
    "ornamental_willow_area",
    "agreement_non_agricultural_area",
    "agreement_area",
    "uncultivated_area",
]
_LIST_ROLES: tuple[ListRoleKindV1, ...] = (
    "intro_nonpayment",
    "item_label",
    "kitchen_garden",
    "woody_energy_crop_area",
    "other_hemp_area",
    "ornamental_willow_area",
    "agreement_non_agricultural_area",
    "agreement_area",
    "uncultivated_area",
)


@dataclass(frozen=True, slots=True)
class BoundListRoleV1:
    role_id: str
    atom_id: str
    start: int
    end: int
    source_text: str
    role: ListRoleKindV1
    item_order: int | None


@dataclass(frozen=True, slots=True)
class ListSpanV1:
    atom_id: str
    start: int
    end: int
    source_text: str


@dataclass(frozen=True, slots=True)
class ListGovernsV1:
    intro_role_id: str
    item_role_id: str


@dataclass(frozen=True, slots=True)
class ListLabelItemV1:
    label_role_id: str
    item_role_id: str


@dataclass(frozen=True, slots=True)
class ListHempComparisonV1:
    item_role_id: str
    excluded_span: ListSpanV1
    comparator_span: ListSpanV1


@dataclass(frozen=True, slots=True)
class ListLocalNegativeV1:
    item_role_id: str
    subject_span: ListSpanV1
    negative_span: ListSpanV1


@dataclass(frozen=True, slots=True)
class ListActReferenceV1:
    item_role_id: str
    name_span: ListSpanV1
    number_span: ListSpanV1 | None
    subdivision_span: ListSpanV1
    act_id: str
    section: int
    moment: int
    point: int


ListAssociationV1 = ListGovernsV1 | ListLabelItemV1 | ListHempComparisonV1 | ListLocalNegativeV1 | ListActReferenceV1


@dataclass(frozen=True, slots=True)
class ListMeaningV1:
    interpretation_version: str
    payment_predicate: Literal["nonpayment"]
    roles: tuple[BoundListRoleV1, ...]
    associations: tuple[ListAssociationV1, ...]


@dataclass(frozen=True, slots=True)
class ListDecisionV1:
    relation_id: str
    rule_id: str
    rule_version: int
    records: tuple[SpanRelationDispositionRecord, ...]


@dataclass(frozen=True, slots=True)
class ListCandidateV1:
    subject: ListSubjectV1
    j4_contribution: "ExclusionListContribution"
    bindings: tuple[ListChannelV1, ...]
    ledger: tuple[SourceLedgerEntryV1, ...]
    grammar_id: str
    meaning: ListMeaningV1
    decisions: tuple[ListDecisionV1, ...]


@dataclass(frozen=True, slots=True)
class ListRelationResultV1:
    relation_id: str
    rule_id: str
    rule_version: int
    result: Literal["verified", "unsupported", "violation"]
    diagnostics: tuple[ListDiagnosticV1, ...]
    expected_records_root: str | None


@dataclass(frozen=True, slots=True)
class ListCheckReceiptV1:
    checker_subject_root: str
    checker_version: str
    relation_results: tuple[ListRelationResultV1, ...]


@dataclass(frozen=True, slots=True)
class ListEvidenceExtensionV1:
    version: str
    candidate: ListCandidateV1
    binding_root: str
    meaning_root: str
    decision_roots: tuple[str, ...]
    producer_root: str
    checker_subject_root: str
    checker_receipt: ListCheckReceiptV1
    checker_root: str
    extension_root: str


@dataclass(frozen=True, slots=True)
class ListEvidenceDecodingV1:
    evidence: ListEvidenceExtensionV1 | None
    violations: tuple[FpcpCheckViolation, ...]


@dataclass(frozen=True, slots=True)
class ListCheckComputationV1:
    receipt: ListCheckReceiptV1 | None
    relation_results: tuple[ListRelationResultV1, ...]
    expected_decisions: tuple[ListDecisionV1, ...]
    violations: tuple[FpcpCheckViolation, ...]


def _list_channel_projection(b: ListChannelV1) -> dict[str, object]:
    _grid_require(type(b) is ListChannelV1)
    return {
        "atom_id": b.atom_id,
        "atom_root": b.atom_root,
        "revision_id": b.revision_id,
        "unit_id": b.unit_id,
        "channel": b.channel,
        "section_eid": b.section_eid,
        "section_occurrence_id": b.section_occurrence_id,
        "subsection_occurrence_id": b.subsection_occurrence_id,
        "paragraph_occurrence_id": b.paragraph_occurrence_id,
        "label_occurrence_id": b.label_occurrence_id,
        "item_occurrence_id": b.item_occurrence_id,
        "order": b.order,
        "kind": b.kind,
        "text": b.text,
        "text_digest": b.text_digest,
        "text_length": b.text_length,
        "start": b.start,
        "end": b.end,
    }


def _list_j4_projection(c: "ExclusionListContribution") -> dict[str, object]:
    from lawvm.finland.original_enactment_source_completeness.content_families import (
        ExclusionListContribution,
        ExclusionListItem,
    )

    _grid_require(type(c) is ExclusionListContribution)
    _grid_require(type(c.items) is tuple and all(type(i) is ExclusionListItem for i in c.items))
    return {
        "family_id": c.family_id,
        "section_eid": c.section_eid,
        "section_occurrence_id": c.section_occurrence_id,
        "subsection_occurrence_id": c.subsection_occurrence_id,
        "intro_occurrence_id": c.intro_occurrence_id,
        "intro_paragraph_occurrence_id": c.intro_paragraph_occurrence_id,
        "intro_text": c.intro_text,
        "items": [
            {
                "order": i.order,
                "paragraph_occurrence_id": i.paragraph_occurrence_id,
                "paragraph_eid": i.paragraph_eid,
                "label_occurrence_id": i.label_occurrence_id,
                "label_text": i.label_text,
                "item_occurrence_id": i.item_occurrence_id,
                "item_text": i.item_text,
            }
            for i in c.items
        ],
        "checked": c.checked,
    }


def _list_role_projection(r: BoundListRoleV1) -> dict[str, object]:
    _grid_require(type(r) is BoundListRoleV1)
    return {
        "role_id": r.role_id,
        "atom_id": r.atom_id,
        "start": r.start,
        "end": r.end,
        "source_text": r.source_text,
        "role": r.role,
        "item_order": r.item_order,
    }


def _list_span_projection(s: ListSpanV1) -> dict[str, object]:
    _grid_require(type(s) is ListSpanV1)
    return {"atom_id": s.atom_id, "start": s.start, "end": s.end, "source_text": s.source_text}


def _list_association_projection(a: ListAssociationV1) -> dict[str, object]:
    if type(a) is ListGovernsV1:
        return {"kind": "governs", "intro_role_id": a.intro_role_id, "item_role_id": a.item_role_id}
    if type(a) is ListLabelItemV1:
        return {"kind": "label_item", "label_role_id": a.label_role_id, "item_role_id": a.item_role_id}
    if type(a) is ListHempComparisonV1:
        return {
            "kind": "hemp_comparison",
            "item_role_id": a.item_role_id,
            "excluded_span": _list_span_projection(a.excluded_span),
            "comparator_span": _list_span_projection(a.comparator_span),
        }
    if type(a) is ListLocalNegativeV1:
        return {
            "kind": "local_negative",
            "item_role_id": a.item_role_id,
            "subject_span": _list_span_projection(a.subject_span),
            "negative_span": _list_span_projection(a.negative_span),
        }
    _grid_require(type(a) is ListActReferenceV1)
    a = cast(ListActReferenceV1, a)
    return {
        "kind": "act_reference",
        "item_role_id": a.item_role_id,
        "name_span": _list_span_projection(a.name_span),
        "number_span": None if a.number_span is None else _list_span_projection(a.number_span),
        "subdivision_span": _list_span_projection(a.subdivision_span),
        "act_id": a.act_id,
        "section": a.section,
        "moment": a.moment,
        "point": a.point,
    }


def _list_meaning_projection(m: ListMeaningV1) -> dict[str, object]:
    _grid_require(type(m) is ListMeaningV1)
    _grid_require(type(m.roles) is tuple and type(m.associations) is tuple)
    return {
        "interpretation_version": m.interpretation_version,
        "payment_predicate": m.payment_predicate,
        "roles": [_list_role_projection(r) for r in m.roles],
        "associations": [_list_association_projection(a) for a in m.associations],
    }


def _list_decision_projection(d: ListDecisionV1) -> dict[str, object]:
    _grid_require(type(d) is ListDecisionV1)
    _grid_require(type(d.records) is tuple)
    return {
        "relation_id": d.relation_id,
        "rule_id": d.rule_id,
        "rule_version": d.rule_version,
        "records": [_grid_span_projection(r) for r in d.records],
    }


def _list_candidate_projection(c: ListCandidateV1) -> dict[str, object]:
    _grid_require(type(c) is ListCandidateV1)
    _grid_require(type(c.bindings) is tuple and type(c.ledger) is tuple and type(c.decisions) is tuple)
    return {
        "subject": _grid_subject_projection(c.subject),
        "j4_contribution": _list_j4_projection(c.j4_contribution),
        "bindings": [_list_channel_projection(b) for b in c.bindings],
        "ledger": [_grid_ledger_projection(e) for e in c.ledger],
        "grammar_id": c.grammar_id,
        "meaning": _list_meaning_projection(c.meaning),
        "decisions": [_list_decision_projection(d) for d in c.decisions],
    }


def _list_result_projection(r: ListRelationResultV1) -> dict[str, object]:
    _grid_require(type(r) is ListRelationResultV1 and type(r.diagnostics) is tuple)
    return {
        "relation_id": r.relation_id,
        "rule_id": r.rule_id,
        "rule_version": r.rule_version,
        "result": r.result,
        "diagnostics": [str(d) for d in r.diagnostics],
        "expected_records_root": r.expected_records_root,
    }


def _list_receipt_projection(r: ListCheckReceiptV1) -> dict[str, object]:
    _grid_require(type(r) is ListCheckReceiptV1)
    _grid_require(type(r.relation_results) is tuple)
    return {
        "checker_subject_root": r.checker_subject_root,
        "checker_version": r.checker_version,
        "relation_results": [_list_result_projection(v) for v in r.relation_results],
    }


class PaymentListEvidenceExtensionProjection(TypedDict):
    version: str
    candidate: dict[str, object]
    binding_root: str
    meaning_root: str
    decision_roots: list[str]
    producer_root: str
    checker_subject_root: str
    checker_receipt: dict[str, object]
    checker_root: str
    extension_root: str


def payment_list_evidence_extension_projection(
    e: ListEvidenceExtensionV1,
) -> PaymentListEvidenceExtensionProjection:
    _grid_require(type(e) is ListEvidenceExtensionV1)
    _grid_require(type(e.decision_roots) is tuple)
    return {
        "version": e.version,
        "candidate": _list_candidate_projection(e.candidate),
        "binding_root": e.binding_root,
        "meaning_root": e.meaning_root,
        "decision_roots": list(e.decision_roots),
        "producer_root": e.producer_root,
        "checker_subject_root": e.checker_subject_root,
        "checker_receipt": _list_receipt_projection(e.checker_receipt),
        "checker_root": e.checker_root,
        "extension_root": e.extension_root,
    }


def _list_decode_channel(value: object) -> ListChannelV1:
    d = _grid_object(
        value,
        "atom_id atom_root revision_id unit_id channel section_eid section_occurrence_id subsection_occurrence_id paragraph_occurrence_id label_occurrence_id item_occurrence_id order kind text text_digest text_length start end",
    )
    b = ListChannelV1(
        _grid_string(d["atom_id"]),
        _grid_root(d["atom_root"]),
        _grid_string(d["revision_id"]),
        _grid_string(d["unit_id"]),
        _grid_choice(d["channel"], ("element_text",)),
        _grid_string(d["section_eid"]),
        _grid_string(d["section_occurrence_id"]),
        _grid_string(d["subsection_occurrence_id"]),
        _grid_string(d["paragraph_occurrence_id"]),
        _grid_nullable_string(d["label_occurrence_id"]),
        _grid_nullable_string(d["item_occurrence_id"]),
        _grid_nullable_integer(d["order"]),
        _grid_choice(d["kind"], ("intro", "label", "item")),
        _grid_string(d["text"]),
        _grid_string(d["text_digest"]),
        _grid_integer(d["text_length"]),
        _grid_integer(d["start"]),
        _grid_integer(d["end"]),
    )
    _grid_require(b.start == 0 < b.end == b.text_length == len(b.text) and b.text_digest == _text_digest(b.text))
    _grid_require(
        (b.order is None and b.label_occurrence_id is None and b.item_occurrence_id is None)
        if b.kind == "intro"
        else (b.order in range(1, 8) and b.label_occurrence_id is not None and b.item_occurrence_id is not None)
    )
    _grid_require(b.atom_id == f"{b.revision_id}|{b.unit_id}|{b.channel}")
    _grid_require(
        b.atom_root
        == coverage_atom_root_for(
            atom_id=b.atom_id,
            revision_id=b.revision_id,
            unit_id=b.unit_id,
            channel=CoverageChannel.ELEMENT_TEXT,
            section_eid=b.section_eid,
            text_digest=b.text_digest,
            text_length=b.text_length,
        )
    )
    return b


def _list_decode_j4(value: object) -> "ExclusionListContribution":
    from lawvm.finland.original_enactment_source_completeness.content_families import (
        ExclusionListContribution,
        ExclusionListItem,
    )

    d = _grid_object(
        value,
        "family_id section_eid section_occurrence_id subsection_occurrence_id intro_occurrence_id intro_paragraph_occurrence_id intro_text items checked",
    )
    items: list[ExclusionListItem] = []
    for raw in _grid_array(d["items"]):
        i = _grid_object(
            raw,
            "order paragraph_occurrence_id paragraph_eid label_occurrence_id label_text item_occurrence_id item_text",
        )
        items.append(
            ExclusionListItem(
                _grid_integer(i["order"]),
                _grid_string(i["paragraph_occurrence_id"]),
                _grid_string(i["paragraph_eid"]),
                _grid_string(i["label_occurrence_id"]),
                _grid_string(i["label_text"]),
                _grid_string(i["item_occurrence_id"]),
                _grid_string(i["item_text"]),
            )
        )
    return ExclusionListContribution(
        _grid_string(d["family_id"]),
        _grid_string(d["section_eid"]),
        _grid_string(d["section_occurrence_id"]),
        _grid_string(d["subsection_occurrence_id"]),
        _grid_string(d["intro_occurrence_id"]),
        _grid_string(d["intro_paragraph_occurrence_id"]),
        _grid_string(d["intro_text"]),
        tuple(items),
        _grid_boolean(d["checked"]),
    )


def _list_decode_span(value: object) -> ListSpanV1:
    d = _grid_object(value, "atom_id start end source_text")
    s = ListSpanV1(
        _grid_string(d["atom_id"]), _grid_integer(d["start"]), _grid_integer(d["end"]), _grid_string(d["source_text"])
    )
    _grid_require(s.start < s.end and s.end - s.start == len(s.source_text))
    return s


def _list_decode_association(value: object) -> ListAssociationV1:
    _grid_require(type(value) is dict)
    obj = cast(dict[str, object], value)
    kind = obj.get("kind")
    if kind == "governs":
        d = _grid_object(value, "kind intro_role_id item_role_id")
        return ListGovernsV1(_grid_string(d["intro_role_id"]), _grid_string(d["item_role_id"]))
    if kind == "label_item":
        d = _grid_object(value, "kind label_role_id item_role_id")
        return ListLabelItemV1(_grid_string(d["label_role_id"]), _grid_string(d["item_role_id"]))
    if kind == "hemp_comparison":
        d = _grid_object(value, "kind item_role_id excluded_span comparator_span")
        return ListHempComparisonV1(
            _grid_string(d["item_role_id"]),
            _list_decode_span(d["excluded_span"]),
            _list_decode_span(d["comparator_span"]),
        )
    if kind == "local_negative":
        d = _grid_object(value, "kind item_role_id subject_span negative_span")
        return ListLocalNegativeV1(
            _grid_string(d["item_role_id"]), _list_decode_span(d["subject_span"]), _list_decode_span(d["negative_span"])
        )
    _grid_require(kind == "act_reference")
    d = _grid_object(value, "kind item_role_id name_span number_span subdivision_span act_id section moment point")
    return ListActReferenceV1(
        _grid_string(d["item_role_id"]),
        _list_decode_span(d["name_span"]),
        None if d["number_span"] is None else _list_decode_span(d["number_span"]),
        _list_decode_span(d["subdivision_span"]),
        _grid_string(d["act_id"]),
        _grid_integer(d["section"]),
        _grid_integer(d["moment"]),
        _grid_integer(d["point"]),
    )


def _list_decode_role(value: object) -> BoundListRoleV1:
    r = _grid_object(value, "role_id atom_id start end source_text role item_order")
    return BoundListRoleV1(
        _grid_string(r["role_id"]),
        _grid_string(r["atom_id"]),
        _grid_integer(r["start"]),
        _grid_integer(r["end"]),
        _grid_string(r["source_text"]),
        _grid_choice(r["role"], _LIST_ROLES),
        _grid_nullable_integer(r["item_order"]),
    )


def _list_decode_meaning(value: object) -> ListMeaningV1:
    d = _grid_object(value, "interpretation_version payment_predicate roles associations")
    return ListMeaningV1(
        _grid_choice(d["interpretation_version"], (_PAYMENT_LIST_GRAMMAR,)),
        _grid_choice(d["payment_predicate"], ("nonpayment",)),
        tuple(_list_decode_role(r) for r in _grid_array(d["roles"])),
        tuple(_list_decode_association(a) for a in _grid_array(d["associations"])),
    )


def _list_decode_decision(value: object) -> ListDecisionV1:
    d = _grid_object(value, "relation_id rule_id rule_version records")
    return ListDecisionV1(
        _grid_string(d["relation_id"]),
        _grid_string(d["rule_id"]),
        _grid_integer(d["rule_version"]),
        tuple(_grid_decode_span(r) for r in _grid_array(d["records"])),
    )


def _list_decode_candidate(value: object) -> ListCandidateV1:
    d = _grid_object(value, "subject j4_contribution bindings ledger grammar_id meaning decisions")
    subject = _grid_decode_subject(d["subject"])
    _grid_require(subject.baseline_profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_DISPOSITION)
    c = ListCandidateV1(
        subject,
        _list_decode_j4(d["j4_contribution"]),
        tuple(_list_decode_channel(b) for b in _grid_array(d["bindings"])),
        tuple(_grid_decode_ledger(e) for e in _grid_array(d["ledger"])),
        _grid_choice(d["grammar_id"], (_PAYMENT_LIST_GRAMMAR,)),
        _list_decode_meaning(d["meaning"]),
        tuple(_list_decode_decision(v) for v in _grid_array(d["decisions"])),
    )
    _grid_require(len(c.decisions) == 2 and len(c.bindings) == 15)
    return c


def _list_decode_result(value: object) -> ListRelationResultV1:
    d = _grid_object(value, "relation_id rule_id rule_version result diagnostics expected_records_root")
    codes = tuple(
        ListDiagnosticV1(_grid_choice(x, tuple(str(v) for v in ListDiagnosticV1)))
        for x in _grid_array(d["diagnostics"])
    )
    result = _grid_choice(d["result"], ("verified", "unsupported", "violation"))
    root = None if d["expected_records_root"] is None else _grid_root(d["expected_records_root"])
    _grid_require(codes == tuple(v for v in ListDiagnosticV1 if v in codes))
    _grid_require(
        (result == "verified" and not codes and root is not None)
        or (
            root is None
            and bool(codes)
            and result
            == ("violation" if any(v is not ListDiagnosticV1.DEPENDENCY_UNAVAILABLE for v in codes) else "unsupported")
        )
    )
    return ListRelationResultV1(
        _grid_string(d["relation_id"]),
        _grid_string(d["rule_id"]),
        _grid_integer(d["rule_version"]),
        result,
        codes,
        root,
    )


def _list_decode_receipt(value: object) -> ListCheckReceiptV1:
    d = _grid_object(value, "checker_subject_root checker_version relation_results")
    results = tuple(_list_decode_result(r) for r in _grid_array(d["relation_results"]))
    _grid_require(len(results) == 2)
    _grid_require(
        tuple((r.relation_id, r.rule_id, r.rule_version) for r in results)
        == (
            (TEMPORAL_APPLICABILITY_POPULATION, _LIST_TEMPORAL_RULE, 1),
            (GENESIS_GROUPING_DEPENDENCY_POPULATION, _LIST_GROUPING_RULE, 1),
        )
    )
    return ListCheckReceiptV1(
        _grid_root(d["checker_subject_root"]), _grid_choice(d["checker_version"], (_LIST_CHECKER_VERSION,)), results
    )


def _list_decode_extension(value: object) -> ListEvidenceExtensionV1:
    d = _grid_object(
        value,
        "version candidate binding_root meaning_root decision_roots producer_root checker_subject_root checker_receipt checker_root extension_root",
    )
    roots = tuple(_grid_root(r) for r in _grid_array(d["decision_roots"]))
    _grid_require(len(roots) == 2)
    return ListEvidenceExtensionV1(
        _grid_choice(d["version"], (_LIST_EXTENSION_VERSION,)),
        _list_decode_candidate(d["candidate"]),
        _grid_root(d["binding_root"]),
        _grid_root(d["meaning_root"]),
        roots,
        _grid_root(d["producer_root"]),
        _grid_root(d["checker_subject_root"]),
        _list_decode_receipt(d["checker_receipt"]),
        _grid_root(d["checker_root"]),
        _grid_root(d["extension_root"]),
    )


def decode_payment_list_evidence_extension_v1(payload: bytes) -> ListEvidenceDecodingV1:
    """Bounded closed wire ingress. Structural contradictions reject here too."""
    try:
        _grid_require(type(payload) is bytes and len(payload) <= 2_000_000)
        obj = json.loads(
            payload,
            object_pairs_hook=_grid_unique_json_pairs,
            parse_constant=_grid_bad_json_constant,
            parse_int=_grid_json_integer,
        )
        _grid_json_depth(obj)
        evidence = _list_decode_extension(obj)
        _grid_require(not _list_retained_diagnostics(evidence.candidate))
        _grid_require(all(_list_decision_envelope_valid(evidence.candidate, i) for i in range(2)))
        _grid_require(_list_extension_commitments_match(evidence))
    except GridEvidenceDecodeError, json.JSONDecodeError, UnicodeDecodeError, RecursionError:
        return ListEvidenceDecodingV1(None, (FpcpCheckViolation.PAYMENT_LIST_EVIDENCE_MALFORMED,))
    return ListEvidenceDecodingV1(evidence, ())


@dataclass(frozen=True, slots=True)
class _ListSourceViewV1:
    contribution: "ExclusionListContribution"
    bindings: tuple[ListChannelV1, ...]
    ledger: tuple[SourceLedgerEntryV1, ...]


_LIST_INTRO = "Luonnonhaittakorvausta ei makseta:"
_LIST_ITEMS = (
    "kasvimaasta; ",
    "puuvartisten energiakasvien alasta;",
    "muun hampun kuin Euroopan unionin kokonaan rahoittamaan perustulotukeen oikeuttavan hampun alasta;",
    "punontaan käytettävän koristepajun alasta;",
    "eräistä maaseudun kehittämisen korvauksista annetun lain (1333/2022) 5 §:n 1 momentin 1 kohdassa tarkoitettuihin ympäristösopimuksiin sisältyvästä alasta, joka ei ole maatalousmaata;",
    "eräistä maaseudun kehittämisen korvauksista annetun lain 5 §:n 1 momentin 2 kohdassa tarkoitettuihin ympäristösopimuksiin sisältyvästä alasta;",
    "viljelemättömänä ilmoitetusta alasta.",
)


def _list_source_view(
    request: FinlandEnactmentGenesisRequest,
    atoms: tuple[CoverageAtom, ...],
    j4: "OriginalEnactmentSourceCompletenessAccount",
    source_binding: FinlandRevisionSyntaxBinding | None = None,
) -> _ListSourceViewV1 | None:
    """Adapt J4's single construction; no second list recognizer.

    Contribution/ledger IDs stay J4-owned. Resolve their unit suffixes to the
    existing genesis atoms, explicitly crosswalking the two owner contexts.
    """
    revision_id = _GRID_REVISION if source_binding is None else source_binding.revision_id
    from lawvm.finland.exact_source_topology.syntax import expanded_name
    from lawvm.finland.original_enactment_source_completeness.content_families import exclusion_contribution_is_checked

    contributions = tuple(c for c in j4.exclusion_contributions if c.section_eid == "sec_5")
    syntaxes = tuple(b for b in request.revision_syntax_bindings if b.revision_id == revision_id)
    attempts = tuple(a for a in request.exact_source_topology.account.attempts if a.revision_id == revision_id)
    if len(contributions) != 1 or len(syntaxes) != 1 or len(attempts) != 1 or j4.selected_revision_id is None:
        return None
    c = contributions[0]
    syntax = syntaxes[0].syntax
    if syntax is None or not exclusion_contribution_is_checked(c):
        return None
    units = index_syntax_units(syntax)
    occurrences = {o.syntax_unit_id: o for o in attempts[0].occurrences}
    by_atom_unit = {
        a.unit_id: a for a in atoms if a.revision_id == revision_id and a.channel is CoverageChannel.ELEMENT_TEXT
    }
    prefix = j4.selected_revision_id + ":"

    def resolve(identifier: str) -> FinlandFrozenSyntaxUnit | None:
        if not identifier.startswith(prefix):
            return None
        key = identifier[len(prefix) :]
        return units.get(key) if key in occurrences else None

    section = resolve(c.section_occurrence_id)
    sub = resolve(c.subsection_occurrence_id)
    intro = resolve(c.intro_occurrence_id)
    intro_p = resolve(c.intro_paragraph_occurrence_id)
    if section is None or sub is None or intro is None or intro_p is None:
        return None
    if len(c.items) != 7 or sub.children != (intro,) + tuple(
        u for i in c.items if (u := resolve(i.paragraph_occurrence_id)) is not None
    ):
        return None
    if sub not in section.children or intro.children != (intro_p,):
        return None
    bound: list[ListChannelV1] = []

    def bind(
        unit: FinlandFrozenSyntaxUnit,
        *,
        kind: Literal["intro", "label", "item"],
        order: int | None,
        paragraph: str,
        label: str | None,
        item: str | None,
        text: str,
    ) -> bool:
        atom = by_atom_unit.get(unit.unit_id)
        if (
            atom is None
            or unit.children
            or unit.kind is not FrozenSyntaxUnitKind.ELEMENT
            or unit.text != text
            or _atom_text(request, atom) != text
        ):
            return False
        bound.append(
            ListChannelV1(
                atom.atom_id,
                atom.atom_root,
                atom.revision_id,
                atom.unit_id,
                str(atom.channel),
                c.section_eid,
                c.section_occurrence_id,
                c.subsection_occurrence_id,
                paragraph,
                label,
                item,
                order,
                kind,
                text,
                atom.text_digest,
                atom.text_length,
                0,
                len(text),
            )
        )
        return True

    if (
        intro.local_name != "intro"
        or intro_p.local_name != "p"
        or not bind(
            intro_p,
            kind="intro",
            order=None,
            paragraph=c.intro_paragraph_occurrence_id,
            label=None,
            item=None,
            text=c.intro_text,
        )
    ):
        return None
    for i in c.items:
        para, label, item = (
            resolve(i.paragraph_occurrence_id),
            resolve(i.label_occurrence_id),
            resolve(i.item_occurrence_id),
        )
        if para is None or label is None or item is None or len(para.children) != 2:
            return None
        content = para.children[1]
        if (
            para.local_name != "paragraph"
            or label.local_name != "num"
            or item.local_name != "p"
            or content.local_name != "content"
            or para.children[0] != label
            or content.children != (item,)
        ):
            return None
        if not bind(
            label,
            kind="label",
            order=i.order,
            paragraph=i.paragraph_occurrence_id,
            label=i.label_occurrence_id,
            item=i.item_occurrence_id,
            text=i.label_text,
        ):
            return None
        if not bind(
            item,
            kind="item",
            order=i.order,
            paragraph=i.paragraph_occurrence_id,
            label=i.label_occurrence_id,
            item=i.item_occurrence_id,
            text=i.item_text,
        ):
            return None
    if len({b.atom_id for b in bound}) != 15:
        return None
    bound_by_unit = {b.unit_id: b for b in bound}
    ledger: list[SourceLedgerEntryV1] = []

    def walk(unit: FinlandFrozenSyntaxUnit, parent: FinlandFrozenSyntaxUnit | None, ordinal: int) -> bool:
        occurrence = occurrences.get(unit.unit_id)
        if occurrence is None or (
            parent is not None and occurrence.parent_occurrence_id != occurrences[parent.unit_id].occurrence_id
        ):
            return False
        if occurrence.ordered_child_ids != tuple(
            occurrences[ch.unit_id].occurrence_id for ch in unit.children if ch.unit_id in occurrences
        ):
            return False
        binding = bound_by_unit.get(unit.unit_id)
        disposition: Literal["bound_channel", "accepted_structural_boundary", "other_owner", "blocking_residual"]
        if binding is not None:
            disposition, owner = "bound_channel", None
        elif unit.local_name in ("num", "heading"):
            disposition, owner = "other_owner", FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_DISPOSITION
        elif not (unit.text or "").strip() and not (unit.tail or "").strip():
            disposition, owner = "accepted_structural_boundary", c.family_id
        else:
            disposition, owner = "blocking_residual", "remaining_residual"
        ledger.append(
            SourceLedgerEntryV1(
                prefix + unit.unit_id,
                None if parent is None else prefix + parent.unit_id,
                ordinal,
                unit.kind,
                expanded_name(unit.namespace_uri, unit.local_name)
                if unit.kind is FrozenSyntaxUnitKind.ELEMENT
                else None,
                tuple(AttributeV1(k, v) for k, v in unit.attributes),
                unit.text,
                unit.tail,
                disposition,
                None if binding is None else binding.atom_id,
                owner,
            )
        )
        return all(walk(ch, unit, index) for index, ch in enumerate(unit.children))

    if not walk(section, None, 0) or any(e.disposition == "blocking_residual" for e in ledger):
        return None
    return _ListSourceViewV1(c, tuple(bound), tuple(ledger))


def _list_exact_manifest(view: _ListSourceViewV1) -> bool:
    c = view.contribution
    return (
        c.section_eid == "sec_5"
        and c.intro_text == _LIST_INTRO
        and len(c.items) == 7
        and tuple(i.order for i in c.items) == tuple(range(1, 8))
        and tuple(i.item_text for i in c.items) == _LIST_ITEMS
        and tuple(i.label_text for i in c.items) == tuple(f"{i})\u2002" for i in range(1, 8))
        and len(view.bindings) == 15
    )


def _producer_list_meaning(view: _ListSourceViewV1) -> ListMeaningV1:
    roles: list[BoundListRoleV1] = []
    for index, binding in enumerate(view.bindings):
        role = (
            "intro_nonpayment"
            if binding.kind == "intro"
            else "item_label"
            if binding.kind == "label"
            else _LIST_ROLES[cast(int, binding.order) + 1]
        )
        roles.append(
            BoundListRoleV1(
                f"list-role:{index}", binding.atom_id, 0, binding.text_length, binding.text, role, binding.order
            )
        )
    associations: list[ListAssociationV1] = []
    for order in range(1, 8):
        label, item = roles[2 * order - 1], roles[2 * order]
        associations.extend(
            (ListGovernsV1(roles[0].role_id, item.role_id), ListLabelItemV1(label.role_id, item.role_id))
        )

        def span(start: int, end: int, item: BoundListRoleV1 = item) -> ListSpanV1:
            return ListSpanV1(item.atom_id, start, end, item.source_text[start:end])

        if order == 3:
            associations.append(ListHempComparisonV1(item.role_id, span(0, 11), span(17, 90)))
        if order == 5:
            associations.append(ListLocalNegativeV1(item.role_id, span(113, 153), span(160, 181)))
            associations.append(
                ListActReferenceV1(item.role_id, span(0, 56), span(58, 67), span(69, 96), "1333/2022", 5, 1, 1)
            )
        if order == 6:
            associations.append(ListActReferenceV1(item.role_id, span(0, 56), None, span(57, 84), "1333/2022", 5, 1, 2))
    return ListMeaningV1(_PAYMENT_LIST_GRAMMAR, "nonpayment", tuple(roles), tuple(associations))


def _producer_list_decisions(meaning: ListMeaningV1) -> tuple[ListDecisionV1, ...]:
    # The closed typed graph classifies seven land/agreement complements of
    # nonpayment. Comparison/local negative restrict categories; descriptive
    # references do not import an external timeline or select genesis members.
    temporal = ListDecisionV1(
        TEMPORAL_APPLICABILITY_POPULATION,
        _LIST_TEMPORAL_RULE,
        1,
        tuple(
            _span_record(
                atom_id=r.atom_id,
                relation_id=TEMPORAL_APPLICABILITY_POPULATION,
                start=r.start,
                end=r.end,
                role=r.role,
                grammar_id=_PAYMENT_LIST_GRAMMAR,
                terminal=SpanDispositionTerminal.CONSTRUCTION_ACCOUNTED,
                conclusion="no_temporal_occurrence",
            )
            for r in meaning.roles
        ),
    )
    grouping = ListDecisionV1(
        GENESIS_GROUPING_DEPENDENCY_POPULATION,
        _LIST_GROUPING_RULE,
        1,
        tuple(
            _span_record(
                atom_id=r.atom_id,
                relation_id=GENESIS_GROUPING_DEPENDENCY_POPULATION,
                start=r.start,
                end=r.end,
                role=r.role,
                grammar_id=_PAYMENT_LIST_GRAMMAR,
                terminal=SpanDispositionTerminal.CONSTRUCTION_ACCOUNTED,
                conclusion="no_fragment_member_edge",
            )
            for r in meaning.roles
        ),
    )
    return temporal, grouping


@dataclass(frozen=True, slots=True)
class _ListCommitmentsV1:
    binding_root: str
    meaning_root: str
    decision_roots: tuple[str, ...]
    producer_root: str
    checker_subject_root: str


def _list_commitments(c: ListCandidateV1) -> _ListCommitmentsV1:
    binding = leaf_hash(
        "fi.fpcp.payment_list_binding.v1",
        {
            "subject": _grid_subject_projection(c.subject),
            "j4_contribution": _list_j4_projection(c.j4_contribution),
            "bindings": [_list_channel_projection(b) for b in c.bindings],
            "ledger": [_grid_ledger_projection(e) for e in c.ledger],
        },
    )
    meaning = leaf_hash(
        "fi.fpcp.payment_list_meaning.v1",
        {"binding_root": binding, "grammar_id": c.grammar_id, "meaning": _list_meaning_projection(c.meaning)},
    )
    decisions = tuple(
        leaf_hash(
            "fi.fpcp.payment_list_producer_decision.v1",
            {"binding_root": binding, "meaning_root": meaning, **_list_decision_projection(d)},
        )
        for d in c.decisions
    )
    producer = leaf_hash(
        "fi.fpcp.payment_list_producer.v1",
        {"binding_root": binding, "meaning_root": meaning, "decision_roots": list(decisions)},
    )
    subject = leaf_hash(
        "fi.fpcp.payment_list_checker_subject.v1",
        {
            "producer_root": producer,
            "request_root": c.subject.request_root,
            "baseline_account_root": c.subject.baseline_account_root,
            "source_sha256": c.subject.source_sha256,
            "checker_version": _LIST_CHECKER_VERSION,
        },
    )
    return _ListCommitmentsV1(binding, meaning, decisions, producer, subject)


def seal_payment_list_evidence_extension(
    candidate: ListCandidateV1, receipt: ListCheckReceiptV1
) -> ListEvidenceExtensionV1:
    """Integrity constructor only. The receiving checker reruns all proof stages."""
    r = _list_commitments(candidate)
    checker = leaf_hash("fi.fpcp.payment_list_checker_result.v1", _list_receipt_projection(receipt))
    root = leaf_hash("fi.fpcp.payment_list_extension.v1", {"producer_root": r.producer_root, "checker_root": checker})
    return ListEvidenceExtensionV1(
        _LIST_EXTENSION_VERSION,
        candidate,
        r.binding_root,
        r.meaning_root,
        r.decision_roots,
        r.producer_root,
        r.checker_subject_root,
        receipt,
        checker,
        root,
    )


def _list_extension_commitments_match(e: ListEvidenceExtensionV1) -> bool:
    r = _list_commitments(e.candidate)
    return (
        e == seal_payment_list_evidence_extension(e.candidate, e.checker_receipt)
        and e.checker_receipt.checker_subject_root == r.checker_subject_root
    )


def _list_readable_scalar_matches(value: object, expected: object, decode: Callable[[object], object]) -> bool:
    """Diagnostic equality needs only this scalar's canonical codec.

    Unreadable is not equal, false, absent, or a contradiction. Stage 2 owns
    that failure; this observer never constructs or admits partial evidence.
    """
    try:
        decoded = decode(value)
        required = decode(expected)
    except GridEvidenceDecodeError:
        return True
    return decoded == required


def _list_readable_terminal(value: object) -> SpanDispositionTerminal | None:
    """Use the span codec's enum law for nominal and registered wire values."""
    if type(value) is SpanDispositionTerminal:
        return value
    try:
        return SpanDispositionTerminal(_grid_choice(value, tuple(str(t) for t in SpanDispositionTerminal)))
    except GridEvidenceDecodeError:
        return None


def _list_readable_span_matches(
    value: ListSpanV1 | None, *, atom_id: str | None, start: int, end: int, source_text: str, nullable: bool = False
) -> bool:
    if value is None:
        return not nullable  # Only an optional span has a readable absence.
    if type(value) is not ListSpanV1:
        return True
    return (
        (atom_id is None or _list_readable_scalar_matches(value.atom_id, atom_id, _grid_string))
        and _list_readable_scalar_matches(value.source_text, source_text, _grid_string)
        and all(_list_readable_scalar_matches(v, e, _grid_integer) for v, e in ((value.start, start), (value.end, end)))
    )


def _list_readable_association_matches(
    value: ListAssociationV1,
    *,
    expected_kind: type[ListGovernsV1]
    | type[ListLabelItemV1]
    | type[ListHempComparisonV1]
    | type[ListLocalNegativeV1]
    | type[ListActReferenceV1],
    item_order: int,
    item_id: str | None,
    peer_id: str | None,
    atom_id: str | None,
) -> bool:
    """Closed incidence obligations, each with only its own identity operands.

    Optional IDs mean an unavailable comparison premise, never a synthesized
    role or span. Fixed tags, reference loci and span coordinates do not need
    those IDs. No partial semantic carrier is constructed here.
    """
    kinds = (ListGovernsV1, ListLabelItemV1, ListHempComparisonV1, ListLocalNegativeV1, ListActReferenceV1)
    if type(value) not in kinds:
        return True
    if type(value) is not expected_kind:
        return False
    if item_id is not None and not _list_readable_scalar_matches(value.item_role_id, item_id, _grid_string):
        return False
    if isinstance(value, ListGovernsV1):
        return peer_id is None or _list_readable_scalar_matches(value.intro_role_id, peer_id, _grid_string)
    if isinstance(value, ListLabelItemV1):
        return peer_id is None or _list_readable_scalar_matches(value.label_role_id, peer_id, _grid_string)
    # Fixed source-bound boundaries and Finnish operands are simultaneous
    # obligations, never searched, shifted, normalized or used as a parser.
    if isinstance(value, ListHempComparisonV1):
        return _list_readable_span_matches(
            value.excluded_span, atom_id=atom_id, start=0, end=11, source_text="muun hampun"
        ) and _list_readable_span_matches(
            value.comparator_span,
            atom_id=atom_id,
            start=17,
            end=90,
            source_text="Euroopan unionin kokonaan rahoittamaan perustulotukeen oikeuttavan hampun",
        )
    if isinstance(value, ListLocalNegativeV1):
        return _list_readable_span_matches(
            value.subject_span,
            atom_id=atom_id,
            start=113,
            end=153,
            source_text="ympäristösopimuksiin sisältyvästä alasta",
        ) and _list_readable_span_matches(
            value.negative_span, atom_id=atom_id, start=160, end=181, source_text="ei ole maatalousmaata"
        )
    if isinstance(value, ListActReferenceV1):
        point = 1 if item_order == 5 else 2
        number_matches = (
            (value.number_span is None or type(value.number_span) is not ListSpanV1)
            if item_order == 6
            else (
                _list_readable_span_matches(
                    value.number_span, atom_id=atom_id, start=58, end=67, source_text="1333/2022", nullable=True
                )
            )
        )
        return (
            _list_readable_scalar_matches(value.act_id, "1333/2022", _grid_string)
            and all(
                _list_readable_scalar_matches(v, e, _grid_integer)
                for v, e in ((value.section, 5), (value.moment, 1), (value.point, point))
            )
            and _list_readable_span_matches(
                value.name_span,
                atom_id=atom_id,
                start=0,
                end=56,
                source_text="eräistä maaseudun kehittämisen korvauksista annetun lain",
            )
            and _list_readable_span_matches(
                value.subdivision_span,
                atom_id=atom_id,
                start=69 if item_order == 5 else 57,
                end=96 if item_order == 5 else 84,
                source_text=f"5 §:n 1 momentin {point} kohdassa",
            )
            and number_matches
        )
    return True


def _list_readable_decision_matches(value: ListDecisionV1, expected: ListDecisionV1) -> bool:
    """Actual expected records are available only after source proof.

    Their ordered fields and peers do not depend on a complete submitted
    decision decode. Intrinsic envelope checks remain a separate obligation.
    """
    try:
        decoded = _list_decode_decision(_list_decision_projection(value))
    except GridEvidenceDecodeError:
        pass  # Partial observations below add to, never weaken, the codec law.
    else:
        return decoded == expected
    if not (
        all(
            _list_readable_scalar_matches(v, e, _grid_string)
            for v, e in ((value.relation_id, expected.relation_id), (value.rule_id, expected.rule_id))
        )
        and _list_readable_scalar_matches(value.rule_version, expected.rule_version, _grid_integer)
    ):
        return False
    if type(value.records) is not tuple:
        return True
    if len(value.records) != len(expected.records):
        return False
    for record, required in zip(value.records, expected.records, strict=True):
        if type(record) is not SpanRelationDispositionRecord:
            continue
        if not (
            all(
                _list_readable_scalar_matches(v, e, _grid_string)
                for v, e in (
                    (record.atom_id, required.atom_id),
                    (record.relation_id, required.relation_id),
                    (record.role, required.role),
                    (record.grammar_id, required.grammar_id),
                    (record.conclusion, required.conclusion),
                )
            )
            and all(
                _list_readable_scalar_matches(v, e, _grid_integer)
                for v, e in ((record.start, required.start), (record.end, required.end))
            )
            and _list_readable_scalar_matches(
                record.retained_classification, required.retained_classification, _grid_nullable_string
            )
            and _list_readable_scalar_matches(record.blocks_relation, required.blocks_relation, _grid_boolean)
        ):
            return False
        terminal = _list_readable_terminal(record.terminal)
        if terminal is not None and terminal is not required.terminal:
            return False
    return True


def _checker_list_incidence_matches(c: ListCandidateV1, bindings: tuple[ListChannelV1, ...] | None) -> bool:
    """Independent declarative incidence law, including all committed boundaries.

    The governing nonpayment and the local non-agricultural negative occupy
    distinct nodes. The comparator defines other hemp, never a grant. The two
    references name the same Act and different agreement categories, without
    resolving any external provision or importing its applicability.
    """
    m = c.meaning
    if (
        type(m) is not ListMeaningV1
        or type(m.interpretation_version) is not str
        or m.interpretation_version != _PAYMENT_LIST_GRAMMAR
    ):
        return True  # No interpretation law for an unreadable/unknown version.
    roles = m.roles if type(m.roles) is tuple else ()
    if (
        not _list_readable_scalar_matches(m.payment_predicate, "nonpayment", _grid_string)
        or (bindings is not None and len(bindings) != 15)
        or (type(m.roles) is tuple and len(roles) != 15)
    ):
        return False
    # Role identity, role/channel agreement and individual associations have
    # separate prerequisites. A malformed association cannot hide another
    # readable edge, nor does it prevent inspecting role/channel agreement.
    ids = (
        tuple(r.role_id if type(r) is BoundListRoleV1 and type(r.role_id) is str else None for r in roles)
        if roles
        else (None,) * 15
    )
    readable_ids = tuple(role_id for role_id in ids if role_id is not None)
    if len(set(readable_ids)) != len(readable_ids):
        return False
    expected_kinds: tuple[ListRoleKindV1, ...] = (
        "intro_nonpayment",
        "item_label",
        "kitchen_garden",
        "item_label",
        "woody_energy_crop_area",
        "item_label",
        "other_hemp_area",
        "item_label",
        "ornamental_willow_area",
        "item_label",
        "agreement_non_agricultural_area",
        "item_label",
        "agreement_area",
        "item_label",
        "uncultivated_area",
    )
    for index, r in enumerate(roles):
        if type(r) is not BoundListRoleV1:
            continue
        if not (
            _list_readable_scalar_matches(r.role, expected_kinds[index], _grid_string)
            and _list_readable_scalar_matches(r.start, 0, _grid_integer)
            and _list_readable_scalar_matches(
                r.item_order, None if index == 0 else (index + 1) // 2, _grid_nullable_integer
            )
        ):
            return False
        b = None if bindings is None else bindings[index]
        if type(b) is ListChannelV1:
            if type(b.atom_id) is str and not _list_readable_scalar_matches(r.atom_id, b.atom_id, _grid_string):
                return False
            if type(b.text) is str and not (
                _list_readable_scalar_matches(r.source_text, b.text, _grid_string)
                and _list_readable_scalar_matches(r.end, len(b.text), _grid_integer)
            ):
                return False
    if type(m.associations) is not tuple:
        return True  # Role checks above do not depend on the edge array.
    if len(m.associations) != 18:
        return False
    offset = 0
    for n in range(1, 8):
        intro_id, label_id, item_id = ids[0], ids[2 * n - 1], ids[2 * n]
        kinds: tuple[
            type[ListGovernsV1]
            | type[ListLabelItemV1]
            | type[ListHempComparisonV1]
            | type[ListLocalNegativeV1]
            | type[ListActReferenceV1],
            ...,
        ] = (ListGovernsV1, ListLabelItemV1)
        if n == 3:
            kinds += (ListHempComparisonV1,)
        elif n == 5:
            kinds += (ListLocalNegativeV1, ListActReferenceV1)
        elif n == 6:
            kinds += (ListActReferenceV1,)
        b = None if bindings is None else bindings[2 * n]
        atom_id = b.atom_id if type(b) is ListChannelV1 and type(b.atom_id) is str else None
        for kind in kinds:
            if not _list_readable_association_matches(
                m.associations[offset],
                expected_kind=kind,
                item_order=n,
                item_id=item_id,
                peer_id=intro_id if kind is ListGovernsV1 else label_id,
                atom_id=atom_id,
            ):
                return False
            offset += 1
    # Equality with the declarative matrix does not excuse a contradictory
    # retained substring (also decidable when actual bytes are unavailable).
    by_atom = {b.atom_id: b for b in bindings or () if type(b) is ListChannelV1 and type(b.atom_id) is str}
    unknown_atom = bindings is None or any(type(b) is not ListChannelV1 or type(b.atom_id) is not str for b in bindings)
    for association in m.associations:
        spans: tuple[ListSpanV1, ...] = ()
        if type(association) is ListHempComparisonV1:
            spans = (association.excluded_span, association.comparator_span)
        elif type(association) is ListLocalNegativeV1:
            spans = (association.subject_span, association.negative_span)
        elif type(association) is ListActReferenceV1:
            spans = (association.name_span, association.subdivision_span) + (
                () if association.number_span is None else (association.number_span,)
            )
        for span in spans:
            try:
                span = _list_decode_span(_list_span_projection(span))
            except GridEvidenceDecodeError:
                continue  # This substring check needs only its own complete span.
            host = by_atom.get(span.atom_id)
            if host is None:
                if not unknown_atom:
                    return False
                continue  # An unreadable channel ID cannot prove absence.
            if type(host.text) is not str:
                continue
            if not 0 <= span.start < span.end <= len(host.text) or host.text[span.start : span.end] != span.source_text:
                return False
    return True


def _list_retained_source_valid(c: ListCandidateV1) -> bool:
    b, j = c.bindings, c.j4_contribution
    if len(b) != 15 or len(j.items) != 7 or len({v.atom_id for v in b}) != 15 or len({v.unit_id for v in b}) != 15:
        return False
    if tuple(i.order for i in j.items) != tuple(range(1, 8)):
        return False
    if (
        b[0].kind != "intro"
        or b[0].paragraph_occurrence_id != j.intro_paragraph_occurrence_id
        or b[0].text != j.intro_text
    ):
        return False
    if any(
        v.section_eid != j.section_eid
        or v.section_occurrence_id != j.section_occurrence_id
        or v.subsection_occurrence_id != j.subsection_occurrence_id
        or v.revision_id != c.subject.revision_id
        for v in b
    ):
        return False
    for index, item in enumerate(j.items, 1):
        label, content = b[2 * index - 1 : 2 * index + 1]
        if (label.kind, content.kind, label.order, content.order, label.text, content.text) != (
            "label",
            "item",
            index,
            index,
            item.label_text,
            item.item_text,
        ):
            return False
        if any(
            (v.paragraph_occurrence_id, v.label_occurrence_id, v.item_occurrence_id)
            != (item.paragraph_occurrence_id, item.label_occurrence_id, item.item_occurrence_id)
            for v in (label, content)
        ):
            return False
    entries = c.ledger
    if (
        not entries
        or entries[0].occurrence_id != j.section_occurrence_id
        or entries[0].parent_occurrence_id is not None
        or entries[0].ordinal != 0
    ):
        return False
    seen: set[str] = set()
    stack: list[str] = []
    children: dict[str, int] = {}
    bound_ids: list[str] = []
    binding_by_atom = {v.atom_id: v for v in b}
    for e in entries:
        if (
            (e.node_kind is FrozenSyntaxUnitKind.ELEMENT) != (e.expanded_name is not None)
            or e.expanded_name == ""
            or any(not a.expanded_name for a in e.attributes)
            or (e.node_kind is not FrozenSyntaxUnitKind.ELEMENT and e.attributes)
        ):
            return False
        if e.occurrence_id in seen or (e.parent_occurrence_id is None and seen):
            return False
        if e.parent_occurrence_id is not None:
            while stack and stack[-1] != e.parent_occurrence_id:
                stack.pop()
            if not stack or e.ordinal != children.get(e.parent_occurrence_id, 0):
                return False
            children[e.parent_occurrence_id] = e.ordinal + 1
        seen.add(e.occurrence_id)
        stack.append(e.occurrence_id)
        if e.disposition == "bound_channel":
            host = binding_by_atom.get(e.atom_id or "")
            if host is None or e.owner_or_residual_id is not None or e.text != host.text:
                return False
            occurrence = (
                host.paragraph_occurrence_id
                if host.kind == "intro"
                else host.label_occurrence_id
                if host.kind == "label"
                else host.item_occurrence_id
            )
            if e.occurrence_id != occurrence:
                return False
            bound_ids.append(host.atom_id)
        elif e.atom_id is not None or e.owner_or_residual_id is None:
            return False
    if bound_ids != [v.atom_id for v in b]:
        return False
    by_id = {e.occurrence_id: e for e in entries}
    # Every entry is a key, so a childless entry has an explicit empty vector.
    child_ids: dict[str, list[str]] = {e.occurrence_id: [] for e in entries}
    for e in entries:
        if e.parent_occurrence_id is not None:
            parent = by_id[e.parent_occurrence_id]
            if parent.node_kind is not FrozenSyntaxUnitKind.ELEMENT:
                return False
            child_ids[parent.occurrence_id].append(e.occurrence_id)
    section = by_id[j.section_occurrence_id]
    subsection = by_id.get(j.subsection_occurrence_id)
    intro = by_id.get(j.intro_occurrence_id)
    intro_p = by_id.get(j.intro_paragraph_occurrence_id)
    if (
        section.expanded_name != f"{{{AKN_NS}}}section"
        or AttributeV1("eId", j.section_eid) not in section.attributes
        or subsection is None
        or subsection.expanded_name != f"{{{AKN_NS}}}subsection"
        or subsection.parent_occurrence_id != section.occurrence_id
        or intro is None
        or intro.expanded_name != f"{{{AKN_NS}}}intro"
        or intro.parent_occurrence_id != subsection.occurrence_id
        or intro_p is None
        or intro_p.expanded_name != f"{{{AKN_NS}}}p"
        or child_ids[intro.occurrence_id] != [intro_p.occurrence_id]
        or child_ids[subsection.occurrence_id]
        != [intro.occurrence_id] + [i.paragraph_occurrence_id for i in j.items]
    ):
        return False
    for item in j.items:
        paragraph = by_id.get(item.paragraph_occurrence_id)
        label = by_id.get(item.label_occurrence_id)
        content_p = by_id.get(item.item_occurrence_id)
        if (
            paragraph is None
            or paragraph.expanded_name != f"{{{AKN_NS}}}paragraph"
            or paragraph.parent_occurrence_id != subsection.occurrence_id
            or AttributeV1("eId", item.paragraph_eid) not in paragraph.attributes
            or label is None
            or label.expanded_name != f"{{{AKN_NS}}}num"
            or content_p is None
            or content_p.expanded_name != f"{{{AKN_NS}}}p"
        ):
            return False
        item_children = child_ids[paragraph.occurrence_id]
        if len(item_children) != 2 or item_children[0] != label.occurrence_id:
            return False
        content = by_id[item_children[1]]
        if content.expanded_name != f"{{{AKN_NS}}}content" or child_ids[content.occurrence_id] != [
            content_p.occurrence_id
        ]:
            return False
    for binding in b:
        occurrence_id = (
            binding.paragraph_occurrence_id
            if binding.kind == "intro"
            else binding.label_occurrence_id
            if binding.kind == "label"
            else binding.item_occurrence_id
        )
        if occurrence_id is None or child_ids.get(occurrence_id) or not occurrence_id.endswith(":" + binding.unit_id):
            return False
    return True


def _list_readable_decision_header_matches(d: ListDecisionV1, index: int) -> bool:
    """Header disagreement needs each scalar's codec, not a full header.

    Unreadable operands are stage-2 failures. Readable wrong versions, rules
    and relations remain contradictions independently of their peers.
    """
    relation = TEMPORAL_APPLICABILITY_POPULATION if index == 0 else GENESIS_GROUPING_DEPENDENCY_POPULATION
    rule = _LIST_TEMPORAL_RULE if index == 0 else _LIST_GROUPING_RULE
    return (
        _list_readable_scalar_matches(d.relation_id, relation, _grid_string)
        and _list_readable_scalar_matches(d.rule_id, rule, _grid_string)
        and _list_readable_scalar_matches(d.rule_version, 1, _grid_integer)
    )


def _list_decision_envelope_valid(c: ListCandidateV1, index: int) -> bool:
    d = c.decisions[index]
    relation = TEMPORAL_APPLICABILITY_POPULATION if index == 0 else GENESIS_GROUPING_DEPENDENCY_POPULATION
    if not _list_readable_decision_header_matches(d, index):
        return False
    if type(d.records) is not tuple:
        return True  # Stage 2 owns the unreadable array.
    if len(d.records) != 15:
        return False
    if type(c.bindings) is tuple and len(c.bindings) != 15:
        return False
    if type(c.meaning) is ListMeaningV1 and type(c.meaning.roles) is tuple and len(c.meaning.roles) != 15:
        return False
    terminals: set[SpanDispositionTerminal] = set()
    for offset, record in enumerate(d.records):
        if type(record) is not SpanRelationDispositionRecord:
            continue  # An unreadable record does not hide its readable peers.
        terminal = _list_readable_terminal(record.terminal)
        if terminal is not None:
            terminals.add(terminal)
        if not _list_readable_scalar_matches(record.relation_id, relation, _grid_string):
            return False
        if terminal is SpanDispositionTerminal.CONSTRUCTION_ACCOUNTED:
            if not (
                _list_readable_scalar_matches(record.grammar_id, _PAYMENT_LIST_GRAMMAR, _grid_string)
                and _list_readable_scalar_matches(
                    record.conclusion,
                    "no_temporal_occurrence" if index == 0 else "no_fragment_member_edge",
                    _grid_string,
                )
                and _list_readable_scalar_matches(record.blocks_relation, False, _grid_boolean)
                and _list_readable_scalar_matches(record.retained_classification, None, _grid_nullable_string)
            ):
                return False
        elif terminal is not None and record.blocks_relation is False:
            return False
        if not _list_readable_scalar_matches(record.start, 0, _grid_integer):
            return False
        if type(c.bindings) is tuple and offset < len(c.bindings):
            binding = c.bindings[offset]
            if type(binding) is ListChannelV1:
                if not _list_readable_scalar_matches(record.atom_id, binding.atom_id, _grid_string):
                    return False
                if not _list_readable_scalar_matches(record.end, binding.text_length, _grid_integer):
                    return False
        if (
            terminal is SpanDispositionTerminal.CONSTRUCTION_ACCOUNTED
            and type(c.meaning) is ListMeaningV1
            and type(c.meaning.roles) is tuple
            and offset < len(c.meaning.roles)
        ):
            role = c.meaning.roles[offset]
            if type(role) is BoundListRoleV1:
                if not _list_readable_scalar_matches(record.role, role.role, _grid_string):
                    return False
    return len(terminals) <= 1


def _list_retained_diagnostics(c: ListCandidateV1) -> tuple[ListDiagnosticV1, ...]:
    codes: list[ListDiagnosticV1] = []
    try:
        _grid_require(type(c.bindings) is tuple and type(c.ledger) is tuple and type(c.subject) is GridSubjectV1)
        _grid_string(c.subject.revision_id)
        _list_decode_j4(_list_j4_projection(c.j4_contribution))
        for binding in c.bindings:
            _list_decode_channel(_list_channel_projection(binding))
        for entry in c.ledger:
            _grid_decode_ledger(_grid_ledger_projection(entry))
    except GridEvidenceDecodeError:
        pass  # Stage 2 owns shape; graph law needs these source components.
    else:
        if not _list_retained_source_valid(c):
            codes.append(ListDiagnosticV1.EVIDENCE_MALFORMED)
    # Incidence has no subject-root, ledger, J4 or decision prerequisite.
    # Its own local comparisons skip only unreadable operands.
    if not _checker_list_incidence_matches(c, c.bindings if type(c.bindings) is tuple else None):
        codes.append(ListDiagnosticV1.SEMANTIC_MISMATCH)
    # Per-relation decision contradictions are checked separately, so one
    # relation's failure cannot poison the other's independently proved result.
    return tuple(codes)


def _checker_list_temporal_decision(view: _ListSourceViewV1) -> ListDecisionV1:
    """Seven category complements of nonpayment; no text-activation predicate.

    Land/crop, eligible-hemp comparison, locally non-agricultural agreement
    area, descriptive Act subdivisions and an uncultivated declaration are
    category restrictions. Neither numeric locus is a commencement date.
    This does not compute eligibility or external agreement validity.
    """
    roles: tuple[ListRoleKindV1, ...] = (
        "kitchen_garden",
        "woody_energy_crop_area",
        "other_hemp_area",
        "ornamental_willow_area",
        "agreement_non_agricultural_area",
        "agreement_area",
        "uncultivated_area",
    )
    records: list[SpanRelationDispositionRecord] = []
    for index, b in enumerate(view.bindings):
        role: ListRoleKindV1 = (
            "intro_nonpayment" if index == 0 else "item_label" if index % 2 else roles[index // 2 - 1]
        )
        records.append(
            _span_record(
                atom_id=b.atom_id,
                relation_id=TEMPORAL_APPLICABILITY_POPULATION,
                start=0,
                end=b.text_length,
                role=role,
                grammar_id=_PAYMENT_LIST_GRAMMAR,
                terminal=SpanDispositionTerminal.CONSTRUCTION_ACCOUNTED,
                conclusion="no_temporal_occurrence",
            )
        )
    return ListDecisionV1(TEMPORAL_APPLICABILITY_POPULATION, _LIST_TEMPORAL_RULE, 1, tuple(records))


def _checker_list_grouping_decision(view: _ListSourceViewV1) -> ListDecisionV1:
    """List membership enumerates excluded areas, not statutory fragments.

    The locally descriptive agreement references retain point 1 versus point
    2 and the named Act. They do not select members or prescribe coactivation.
    Any actual cue HIT remains a separate blocking observation at rollup.
    """
    item_roles: dict[int, ListRoleKindV1] = {
        1: "kitchen_garden",
        2: "woody_energy_crop_area",
        3: "other_hemp_area",
        4: "ornamental_willow_area",
        5: "agreement_non_agricultural_area",
        6: "agreement_area",
        7: "uncultivated_area",
    }
    records: list[SpanRelationDispositionRecord] = []
    for b in view.bindings:
        role: ListRoleKindV1 = (
            "intro_nonpayment"
            if b.kind == "intro"
            else "item_label"
            if b.kind == "label"
            else item_roles[cast(int, b.order)]
        )
        records.append(
            _span_record(
                atom_id=b.atom_id,
                relation_id=GENESIS_GROUPING_DEPENDENCY_POPULATION,
                start=0,
                end=len(b.text),
                role=role,
                grammar_id=_PAYMENT_LIST_GRAMMAR,
                terminal=SpanDispositionTerminal.CONSTRUCTION_ACCOUNTED,
                conclusion="no_fragment_member_edge",
            )
        )
    return ListDecisionV1(GENESIS_GROUPING_DEPENDENCY_POPULATION, _LIST_GROUPING_RULE, 1, tuple(records))


def _list_expected_records_root(d: ListDecisionV1) -> str:
    return leaf_hash("fi.fpcp.payment_list_checker_expected_records.v1", _list_decision_projection(d))


def _list_relation_result(d: ListDecisionV1, codes: list[ListDiagnosticV1]) -> ListRelationResultV1:
    ordered = tuple(code for code in ListDiagnosticV1 if code in codes)
    result: Literal["verified", "unsupported", "violation"] = (
        "violation"
        if any(c is not ListDiagnosticV1.DEPENDENCY_UNAVAILABLE for c in ordered)
        else "unsupported"
        if ordered
        else "verified"
    )
    return ListRelationResultV1(
        d.relation_id, d.rule_id, 1, result, ordered, _list_expected_records_root(d) if result == "verified" else None
    )


def _list_outer_violations(results: tuple[ListRelationResultV1, ...]) -> tuple[FpcpCheckViolation, ...]:
    mapping = {
        ListDiagnosticV1.EVIDENCE_MALFORMED: FpcpCheckViolation.PAYMENT_LIST_EVIDENCE_MALFORMED,
        ListDiagnosticV1.SOURCE_BINDING_MISMATCH: FpcpCheckViolation.SUBJECT_MISMATCH,
        ListDiagnosticV1.SEMANTIC_MISMATCH: FpcpCheckViolation.PAYMENT_LIST_SEMANTIC_MISMATCH,
        ListDiagnosticV1.RELATION_MISMATCH: FpcpCheckViolation.PAYMENT_LIST_RELATION_MISMATCH,
        ListDiagnosticV1.FAVORABLE_WITHOUT_PROOF: FpcpCheckViolation.PAYMENT_LIST_FAVORABLE_WITHOUT_PROOF,
    }
    return tuple(dict.fromkeys(mapping[d] for r in results for d in r.diagnostics if d in mapping))


def _list_record_favorable(r: SpanRelationDispositionRecord) -> bool:
    """One claim law for candidate records and enclosing account records.

    Each readable positive operand suffices independently; an unreadable
    blocking flag never supplies False. Shape rejection remains separate.
    """
    return (
        r.blocks_relation is False
        or _list_readable_terminal(r.terminal) is SpanDispositionTerminal.CONSTRUCTION_ACCOUNTED
        or (type(r.conclusion) is str and r.conclusion in ("no_temporal_occurrence", "no_fragment_member_edge"))
    )


def _list_favorable(d: ListDecisionV1, relation_id: str) -> bool:
    # A record's readable scoped relation survives a malformed containing
    # header. Other relations' records cannot supply this relation's claim.
    return type(d.records) is tuple and any(
        type(r) is SpanRelationDispositionRecord
        and type(r.relation_id) is str
        and r.relation_id == relation_id
        and _list_record_favorable(r)
        for r in d.records
    )


def _list_subject_context_matches(
    submitted: GridSubjectV1,
    request: FinlandEnactmentGenesisRequest,
    actual: GridSubjectV1 | None,
    baseline: FragmentProgrammeClaimAccount | None,
    *,
    cut2_account_root: str,
    int_p_bank_root: str,
    ordered_contribution_keys: tuple[str, ...],
) -> bool:
    """Compare readable subject fields only against their available owners.

    Local scalar decoding uses the canonical codec laws. A missing root
    neither proves source truth nor erases an unrelated work/request mismatch.
    ``baseline`` and ``actual`` here are checker-reconstructed, never caller
    declarations standing in for unavailable source/J4 proof.
    """
    string_pairs = ((submitted.work_id, request.work_id),)
    root_pairs = (
        (submitted.request_root, request.request_root),
        (submitted.cut2_account_root, cut2_account_root),
        (submitted.int_p_bank_root, int_p_bank_root),
    )
    string_array_pairs = ((submitted.ordered_contribution_keys, ordered_contribution_keys),)
    root_array_pairs: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = ()
    if baseline is not None:
        string_pairs += ((submitted.baseline_profile_id, baseline.profile_id),)
        root_pairs += (
            (submitted.baseline_account_root, baseline.account_root),
            (submitted.baseline_coverage_root, baseline.coverage_account_root),
        )
    if actual is not None:
        string_pairs += ((submitted.revision_id, actual.revision_id),)
        root_pairs += (
            (submitted.selected_read_root, actual.selected_read_root),
            (submitted.base_source_set_root, actual.base_source_set_root),
            (submitted.exact_topology_root, actual.exact_topology_root),
            (submitted.scoped_topology_check_root, actual.scoped_topology_check_root),
            (submitted.j4_completeness_account_root, actual.j4_completeness_account_root),
        )
        root_array_pairs = ((submitted.selected_use_roots, actual.selected_use_roots),)
    for value, expected in string_pairs:
        try:
            decoded = _grid_string(value)
        except GridEvidenceDecodeError:
            continue
        if decoded != expected:
            return False
    for value, expected in root_pairs:
        try:
            decoded = _grid_root(value)
        except GridEvidenceDecodeError:
            continue
        if decoded != expected:
            return False
    for values, expected_values in string_array_pairs:
        if type(values) is tuple:
            if len(values) != len(expected_values):
                return False
            for value, expected in zip(values, expected_values, strict=True):
                try:
                    decoded = _grid_string(value)
                except GridEvidenceDecodeError:
                    continue
                if decoded != expected:
                    return False
    for values, expected_values in root_array_pairs:
        if type(values) is tuple:
            if len(values) != len(expected_values):
                return False
            for value, expected in zip(values, expected_values, strict=True):
                try:
                    decoded = _grid_root(value)
                except GridEvidenceDecodeError:
                    continue
                if decoded != expected:
                    return False
    if type(submitted.revision_id) is str:
        bindings = tuple(b for b in request.revision_syntax_bindings if b.revision_id == submitted.revision_id)
        if len(bindings) != 1:
            return False
        sha = submitted.source_sha256
        if type(sha) is str and len(sha) == 64 and all(c in "0123456789abcdef" for c in sha):
            if sha != bindings[0].owned_bytes_digest:
                return False
    return True


def _list_readable_commitments_match(e: ListEvidenceExtensionV1) -> bool:
    """Observe each retained v1 DAG edge from its own canonical preimage.

    Parent-root declarations are readable integrity operands even when their
    underlying components are unavailable. This observes self-consistency,
    not the truth of those declarations. Complete candidate decoding still
    owns receipt issuance and full reconstruction owns semantic acceptance.
    No diagnostic hash becomes a receipt or a partial accepted candidate.
    """
    if type(e.version) is not str or e.version != _LIST_EXTENSION_VERSION:
        return True  # No v1 interpretation of an unknown extension version.
    c = e.candidate
    pairs: list[tuple[object, str]] = []
    try:
        _grid_decode_subject(_grid_subject_projection(c.subject))
        _list_decode_j4(_list_j4_projection(c.j4_contribution))
        _grid_require(type(c.bindings) is tuple and len(c.bindings) == 15 and type(c.ledger) is tuple)
        for b in c.bindings:
            _list_decode_channel(_list_channel_projection(b))
        for entry in c.ledger:
            _grid_decode_ledger(_grid_ledger_projection(entry))
    except GridEvidenceDecodeError:
        pass  # No canonical binding preimage; receipt branch remains available.
    else:
        binding = leaf_hash(
            "fi.fpcp.payment_list_binding.v1",
            {
                "subject": _grid_subject_projection(c.subject),
                "j4_contribution": _list_j4_projection(c.j4_contribution),
                "bindings": [_list_channel_projection(b) for b in c.bindings],
                "ledger": [_grid_ledger_projection(entry) for entry in c.ledger],
            },
        )
        pairs.append((e.binding_root, binding))
    try:
        _grid_root(e.binding_root)
        _grid_choice(c.grammar_id, (_PAYMENT_LIST_GRAMMAR,))
        _list_decode_meaning(_list_meaning_projection(c.meaning))
    except GridEvidenceDecodeError:
        pass
    else:
        meaning = leaf_hash(
            "fi.fpcp.payment_list_meaning.v1",
            {
                "binding_root": e.binding_root,
                "grammar_id": c.grammar_id,
                "meaning": _list_meaning_projection(c.meaning),
            },
        )
        pairs.append((e.meaning_root, meaning))
    if type(c.decisions) is tuple:
        for index, decision in enumerate(c.decisions):
            try:
                _grid_root(e.binding_root)
                _grid_root(e.meaning_root)
                _list_decode_decision(_list_decision_projection(decision))
            except GridEvidenceDecodeError:
                continue
            else:
                root = leaf_hash(
                    "fi.fpcp.payment_list_producer_decision.v1",
                    {
                        "binding_root": e.binding_root,
                        "meaning_root": e.meaning_root,
                        **_list_decision_projection(decision),
                    },
                )
                if type(e.decision_roots) is tuple and index < len(e.decision_roots):
                    pairs.append((e.decision_roots[index], root))
    try:
        _grid_root(e.binding_root)
        _grid_root(e.meaning_root)
        _grid_require(type(e.decision_roots) is tuple and len(e.decision_roots) == 2)
        for root in e.decision_roots:
            _grid_root(root)
    except GridEvidenceDecodeError:
        pass
    else:
        producer = leaf_hash(
            "fi.fpcp.payment_list_producer.v1",
            {"binding_root": e.binding_root, "meaning_root": e.meaning_root, "decision_roots": list(e.decision_roots)},
        )
        pairs.append((e.producer_root, producer))
    try:
        _grid_root(e.producer_root)
        _grid_require(type(c.subject) is GridSubjectV1)
        _grid_root(c.subject.request_root)
        _grid_root(c.subject.baseline_account_root)
        sha = _grid_string(c.subject.source_sha256)
        _grid_require(len(sha) == 64 and all(char in "0123456789abcdef" for char in sha))
    except GridEvidenceDecodeError:
        pass
    else:
        subject = leaf_hash(
            "fi.fpcp.payment_list_checker_subject.v1",
            {
                "producer_root": e.producer_root,
                "request_root": c.subject.request_root,
                "baseline_account_root": c.subject.baseline_account_root,
                "source_sha256": c.subject.source_sha256,
                "checker_version": _LIST_CHECKER_VERSION,
            },
        )
        pairs.append((e.checker_subject_root, subject))
    try:
        receipt = _list_decode_receipt(_list_receipt_projection(e.checker_receipt))
    except GridEvidenceDecodeError:
        pass  # Producer/binding/meaning comparisons do not need a receipt.
    else:
        checker = leaf_hash("fi.fpcp.payment_list_checker_result.v1", _list_receipt_projection(receipt))
        pairs.append((e.checker_root, checker))
    if type(e.checker_receipt) is ListCheckReceiptV1 and not _list_readable_scalar_matches(
        e.checker_receipt.checker_subject_root, e.checker_subject_root, _grid_root
    ):
        return False  # The subject cross-link does not need receipt results.
    try:
        _grid_root(e.producer_root)
        _grid_root(e.checker_root)
    except GridEvidenceDecodeError:
        pass
    else:
        root = leaf_hash(
            "fi.fpcp.payment_list_extension.v1", {"producer_root": e.producer_root, "checker_root": e.checker_root}
        )
        pairs.append((e.extension_root, root))
    for submitted, expected in pairs:
        try:
            decoded = _grid_root(submitted)
        except GridEvidenceDecodeError:
            continue  # Malformed syntax is stage 2, not an invented mismatch.
        if decoded != expected:
            return False
    return True


def _check_list_candidate(
    request: FinlandEnactmentGenesisRequest,
    baseline: FragmentProgrammeClaimAccount | None,
    candidate: ListCandidateV1,
    dependencies: _GridDependenciesV1,
    extension: ListEvidenceExtensionV1 | None = None,
    *,
    cut2_account_root: str,
    int_p_bank_root: str,
    ordered_contribution_keys: tuple[str, ...],
) -> ListCheckComputationV1:
    """Six dependency-aware stages; no producer semantic/decision re-entry."""
    diagnostics: list[list[ListDiagnosticV1]] = [[], []]
    if GridDiagnosticV1.DEPENDENCY_UNAVAILABLE in dependencies.diagnostics:
        for codes in diagnostics:
            codes.append(ListDiagnosticV1.DEPENDENCY_UNAVAILABLE)
    malformed = False
    candidate_malformed = False
    try:
        _list_decode_candidate(_list_candidate_projection(candidate))
    except GridEvidenceDecodeError:
        candidate_malformed = True
        malformed = True
    if extension is not None:
        try:
            _list_decode_extension(payment_list_evidence_extension_projection(extension))
        except GridEvidenceDecodeError:
            malformed = True
    if malformed:
        for codes in diagnostics:
            codes.append(ListDiagnosticV1.EVIDENCE_MALFORMED)
    retained = _list_retained_diagnostics(candidate)
    for codes in diagnostics:
        codes.extend(retained)
    j4 = dependencies.j4
    view = None if j4 is None or baseline is None else _list_source_view(request, baseline.coverage_atoms, j4, dependencies.source_binding)
    subject = None if j4 is None or baseline is None else _grid_subject(request, baseline, j4, dependencies.source_binding)
    mismatch = GridDiagnosticV1.SOURCE_BINDING_MISMATCH in dependencies.diagnostics
    if type(candidate.subject) is GridSubjectV1:
        mismatch |= not _list_subject_context_matches(
            candidate.subject,
            request,
            subject,
            baseline,
            cut2_account_root=cut2_account_root,
            int_p_bank_root=int_p_bank_root,
            ordered_contribution_keys=ordered_contribution_keys,
        )
    if view is not None:
        mismatch |= (
            candidate.j4_contribution != view.contribution
            or candidate.bindings != view.bindings
            or candidate.ledger != view.ledger
        )
    if mismatch:
        for codes in diagnostics:
            codes.append(ListDiagnosticV1.SOURCE_BINDING_MISMATCH)
    supported = view is not None and _list_exact_manifest(view)
    expected: tuple[ListDecisionV1, ...] = ()
    if supported and view is not None:
        if not _checker_list_incidence_matches(candidate, view.bindings):
            for codes in diagnostics:
                codes.append(ListDiagnosticV1.SEMANTIC_MISMATCH)
        expected = (_checker_list_temporal_decision(view), _checker_list_grouping_decision(view))
    else:
        for codes in diagnostics:
            codes.append(ListDiagnosticV1.DEPENDENCY_UNAVAILABLE)
    expected_or_empty = expected or (
        ListDecisionV1(TEMPORAL_APPLICABILITY_POPULATION, _LIST_TEMPORAL_RULE, 1, ()),
        ListDecisionV1(GENESIS_GROUPING_DEPENDENCY_POPULATION, _LIST_GROUPING_RULE, 1, ()),
    )
    roots = None if candidate_malformed else _list_commitments(candidate)
    commitments_match = extension is None or _list_readable_commitments_match(extension)
    for index, (d, codes) in enumerate(zip(expected_or_empty, diagnostics, strict=True)):
        # A malformed unrelated field does not erase a decidable relation
        # contradiction. Decode and compare each available decision separately.
        readable = candidate.decisions if type(candidate.decisions) is tuple else ()
        if index < len(readable):
            if type(readable[index]) is ListDecisionV1 and not _list_decision_envelope_valid(candidate, index):
                codes.append(ListDiagnosticV1.RELATION_MISMATCH)
            if (
                type(readable[index]) is ListDecisionV1
                and expected
                and not _list_readable_decision_matches(readable[index], d)
            ):
                codes.append(ListDiagnosticV1.RELATION_MISMATCH)
        if not commitments_match:
            codes.append(ListDiagnosticV1.RELATION_MISMATCH)
        readable = candidate.decisions if type(candidate.decisions) is tuple else ()
        favorable = any(_list_favorable(v, d.relation_id) for v in readable if type(v) is ListDecisionV1)
        # Receipt freshness needs this candidate's typed subject and this
        # readable result, not successful decoding of unrelated envelope roots
        # or the other relation's result. Never bind a shape-invalid subject.
        if (
            extension is not None
            and roots is not None
            and type(extension.checker_receipt) is ListCheckReceiptV1
            and extension.checker_receipt.checker_version == _LIST_CHECKER_VERSION
            and type(extension.checker_receipt.relation_results) is tuple
            and index < len(extension.checker_receipt.relation_results)
        ):
            try:
                retained_result = _list_decode_result(
                    _list_result_projection(extension.checker_receipt.relation_results[index])
                )
            except GridEvidenceDecodeError:
                pass
            else:
                fresh = list(codes)
                if fresh and favorable:
                    fresh.append(ListDiagnosticV1.FAVORABLE_WITHOUT_PROOF)
                if retained_result != _list_relation_result(d, fresh):
                    codes.append(ListDiagnosticV1.RELATION_MISMATCH)
                favorable |= retained_result.result == "verified"
        if codes and favorable:
            codes.append(ListDiagnosticV1.FAVORABLE_WITHOUT_PROOF)
    results = tuple(_list_relation_result(d, codes) for d, codes in zip(expected_or_empty, diagnostics, strict=True))
    receipt = None if roots is None else ListCheckReceiptV1(roots.checker_subject_root, _LIST_CHECKER_VERSION, results)
    accepted = tuple(d for d, r in zip(expected_or_empty, results, strict=True) if r.result == "verified")
    return ListCheckComputationV1(receipt, results, accepted, _list_outer_violations(results))


def check_payment_list_candidate(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    baseline: FragmentProgrammeClaimAccount,
    candidate: ListCandidateV1,
    *,
    cut2_account_root: str,
    ordered_contribution_keys: tuple[str, ...],
    source_bytes: bytes | None = None,
    completeness_account: "OriginalEnactmentSourceCompletenessAccount | None" = None,
) -> ListCheckComputationV1:
    dependencies = _grid_dependencies(request, source_bytes, completeness_account)
    actual = None
    if dependencies.source_bytes is not None:
        actual = _span_table_baseline(
            request,
            genesis,
            cut2_account_root=cut2_account_root,
            ordered_contribution_keys=ordered_contribution_keys,
            dependencies=dependencies,
        )
        if actual != baseline or check_fragment_programme_claims(
            request,
            genesis,
            actual,
            cut2_account_root=cut2_account_root,
            ordered_contribution_keys=ordered_contribution_keys,
            completeness_account=dependencies.j4,
            source_bytes=dependencies.source_bytes,
        ):
            dependencies = replace(
                dependencies, diagnostics=dependencies.diagnostics + (GridDiagnosticV1.SOURCE_BINDING_MISMATCH,)
            )
    return _check_list_candidate(
        request,
        actual,
        candidate,
        dependencies,
        cut2_account_root=cut2_account_root,
        int_p_bank_root=genesis.bounded_plain_section_content_bank.bank_root,
        ordered_contribution_keys=ordered_contribution_keys,
    )


class PaymentListSourceUnavailableError(ValueError):
    """Actual source is required to reconstruct a receiving baseline: INCOMPLETE."""


def _payment_list_successor_account(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    baseline: FragmentProgrammeClaimAccount,
    extensions: tuple[ListEvidenceExtensionV1, ...],
    decisions: tuple[ListDecisionV1, ...],
) -> FragmentProgrammeClaimAccount:
    accepted = {(r.atom_id, r.relation_id): r for d in decisions for r in d.records}
    rows = [
        _rewrite_disposition_row(
            row,
            disposition=AtomDispositionKind.RELATION_SPAN_ACCOUNTED,
            irrelevance_rule_id=None,
            residual_id=None,
            consumed_span_start=None,
            consumed_span_end=None,
            retained_classification=None,
        )
        if (row.atom_id, row.relation_id) in accepted
        else row
        for row in baseline.atom_dispositions
    ]
    records = tuple(accepted.get((r.atom_id, r.relation_id), r) for r in baseline.span_disposition_records)
    return _assemble_fpcp_account(
        request,
        genesis,
        cut2_account_root=baseline.cut2_account_root,
        ordered_contribution_keys=baseline.ordered_contribution_keys,
        active_profile=FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_PAYMENT_LIST_EVIDENCE,
        atoms=baseline.coverage_atoms,
        occurrences=list(baseline.temporal_occurrences),
        dispositions=rows,
        residuals=list(baseline.named_residuals),
        span_records=records,
        span_supersession=baseline.span_supersession,
        payment_list_extensions=extensions,
    )


def _produce_payment_list_evidence_account(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    *,
    cut2_account_root: str,
    ordered_contribution_keys: tuple[str, ...],
    completeness_account: "OriginalEnactmentSourceCompletenessAccount | None",
    source_bytes: bytes | None,
) -> FragmentProgrammeClaimAccount:
    dependencies = _grid_dependencies(request, source_bytes, completeness_account)
    if dependencies.source_bytes is None:
        raise PaymentListSourceUnavailableError("payment_list_dependency_unavailable: INCOMPLETE; no actual baseline")
    baseline = _span_table_baseline(
        request,
        genesis,
        cut2_account_root=cut2_account_root,
        ordered_contribution_keys=ordered_contribution_keys,
        dependencies=dependencies,
    )
    j4 = dependencies.j4
    subject = None if j4 is None else _grid_subject(request, baseline, j4, dependencies.source_binding)
    view = None if j4 is None else _list_source_view(request, baseline.coverage_atoms, j4, dependencies.source_binding)
    extensions: tuple[ListEvidenceExtensionV1, ...] = ()
    accepted: tuple[ListDecisionV1, ...] = ()
    if subject is not None and view is not None and _list_exact_manifest(view) and not dependencies.diagnostics:
        meaning = _producer_list_meaning(view)
        candidate = ListCandidateV1(
            subject,
            view.contribution,
            view.bindings,
            view.ledger,
            _PAYMENT_LIST_GRAMMAR,
            meaning,
            _producer_list_decisions(meaning),
        )
        checked = _check_list_candidate(
            request,
            baseline,
            candidate,
            dependencies,
            cut2_account_root=cut2_account_root,
            int_p_bank_root=genesis.bounded_plain_section_content_bank.bank_root,
            ordered_contribution_keys=ordered_contribution_keys,
        )
        if checked.receipt is not None:
            extensions = (seal_payment_list_evidence_extension(candidate, checked.receipt),)
            accepted = checked.expected_decisions
    return _payment_list_successor_account(request, genesis, baseline, extensions, accepted)


def _check_payment_list_evidence_account(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    account: FragmentProgrammeClaimAccount,
    *,
    cut2_account_root: str,
    ordered_contribution_keys: tuple[str, ...],
    completeness_account: "OriginalEnactmentSourceCompletenessAccount | None",
    source_bytes: bytes | None,
) -> tuple[FpcpCheckViolation, ...]:
    dependencies = _grid_dependencies(request, source_bytes, completeness_account)
    baseline = (
        None
        if dependencies.source_bytes is None
        else _span_table_baseline(
            request,
            genesis,
            cut2_account_root=cut2_account_root,
            ordered_contribution_keys=ordered_contribution_keys,
            dependencies=dependencies,
        )
    )
    inherited = (
        ()
        if baseline is None
        else check_fragment_programme_claims(
            request,
            genesis,
            baseline,
            cut2_account_root=cut2_account_root,
            ordered_contribution_keys=ordered_contribution_keys,
            completeness_account=dependencies.j4,
            source_bytes=dependencies.source_bytes,
        )
    )
    violations: list[FpcpCheckViolation] = []
    results: list[ListRelationResultV1] = []
    accepted: list[ListDecisionV1] = []
    extensions = account.payment_list_extensions
    malformed = type(extensions) is not tuple or any(
        type(e) is not ListEvidenceExtensionV1 or type(e.candidate) is not ListCandidateV1 for e in extensions
    )
    if malformed:
        extensions = ()
    # The closed witness has exactly one possible section occurrence. Empty
    # is permitted for unsupported actual input, never duplicate admissions.
    if len(extensions) > 1:
        malformed = True
    if malformed:
        violations.append(FpcpCheckViolation.PAYMENT_LIST_EVIDENCE_MALFORMED)
    if account.table_extensions:
        violations.append(FpcpCheckViolation.TABLE_EVIDENCE_MALFORMED)
    for extension in extensions:
        checked = _check_list_candidate(
            request,
            baseline,
            extension.candidate,
            dependencies,
            extension,
            cut2_account_root=cut2_account_root,
            int_p_bank_root=genesis.bounded_plain_section_content_bank.bank_root,
            ordered_contribution_keys=ordered_contribution_keys,
        )
        results.extend(checked.relation_results)
        if not malformed and not inherited:
            accepted.extend(checked.expected_decisions)
    violations = list(_list_outer_violations(tuple(results))) + violations + list(inherited)
    # The enclosing population is a separate submitted record surface. Use
    # the canonical span codec for shape, independently of source availability
    # or an extension's successful decoding. A bad peer cannot hide a readable
    # claim, and malformed scalars cannot supply favorable values.
    readable_records = account.span_disposition_records if type(account.span_disposition_records) is tuple else ()
    try:
        _grid_require(type(account.span_disposition_records) is tuple)
        for record in readable_records:
            _grid_decode_span(_grid_span_projection(record))
    except GridEvidenceDecodeError:
        violations.insert(0, FpcpCheckViolation.PAYMENT_LIST_EVIDENCE_MALFORMED)
    if GridDiagnosticV1.SOURCE_BINDING_MISMATCH in dependencies.diagnostics:
        violations.append(FpcpCheckViolation.SUBJECT_MISMATCH)
    if baseline is None:
        # Readable list-positive records still require actual proof when an
        # extension was omitted. Inline predecessor records use their own
        # grammars and are not mislabeled as list claims.
        if any(
            type(r) is SpanRelationDispositionRecord
            and type(r.grammar_id) is str
            and r.grammar_id == _PAYMENT_LIST_GRAMMAR
            and _list_record_favorable(r)
            for r in readable_records
        ):
            violations.append(FpcpCheckViolation.PAYMENT_LIST_FAVORABLE_WITHOUT_PROOF)
        # Candidate contradictions remain decidable. No fabricated baseline,
        # rows or receipt root is returned as proof of actual account coverage.
        if violations:
            return tuple(dict.fromkeys(violations))
        raise PaymentListSourceUnavailableError(
            "payment_list_dependency_unavailable: INCOMPLETE; actual baseline unavailable"
        )
    hashable = tuple(e for e in extensions if type(e.extension_root) is str)
    expected = _payment_list_successor_account(request, genesis, baseline, hashable, tuple(accepted))
    if account.coverage_atoms != expected.coverage_atoms:
        violations.append(FpcpCheckViolation.HORIZON_MISMATCH)
    if (
        account.atom_dispositions != expected.atom_dispositions
        or account.span_disposition_records != expected.span_disposition_records
    ):
        violations.append(FpcpCheckViolation.ATOM_TOTALITY)
        expected_rows = {(r.atom_id, r.relation_id): r for r in expected.atom_dispositions}
        if any(
            r.disposition not in _BLOCKING_ATOM_DISPOSITIONS
            and (
                (actual := expected_rows.get((r.atom_id, r.relation_id))) is None
                or actual.disposition in _BLOCKING_ATOM_DISPOSITIONS
            )
            for r in account.atom_dispositions
        ) or any(
            type(r) is SpanRelationDispositionRecord
            and _list_record_favorable(r)
            and r not in expected.span_disposition_records
            for r in readable_records
        ):
            violations.append(FpcpCheckViolation.PAYMENT_LIST_FAVORABLE_WITHOUT_PROOF)
    if any(r not in account.named_residuals for r in baseline.named_residuals):
        violations.append(FpcpCheckViolation.RESIDUAL_DROPPED)
    if (
        account.work_id,
        account.bound_bss_claim_root,
        account.bound_bss_source_set_root,
        account.int_p_bank_root,
        account.cut2_account_root,
        account.ordered_contribution_keys,
    ) != (
        expected.work_id,
        expected.bound_bss_claim_root,
        expected.bound_bss_source_set_root,
        expected.int_p_bank_root,
        expected.cut2_account_root,
        expected.ordered_contribution_keys,
    ):
        violations.append(FpcpCheckViolation.SUBJECT_MISMATCH)
    if account.grouping != expected.grouping or account.empty_coverages != expected.empty_coverages:
        violations.append(FpcpCheckViolation.EMPTY_COVERAGE_FORGED)
    if account.outcome != expected.outcome:
        violations.append(FpcpCheckViolation.OUTCOME_INCONSISTENT)
    if account != expected:
        violations.append(FpcpCheckViolation.ACCOUNT_ROOT)
    return tuple(dict.fromkeys(violations))


def _table_list_successor_account(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    baseline: FragmentProgrammeClaimAccount,
    table_extensions: tuple[GridEvidenceExtensionV1, ...],
    payment_list_extensions: tuple[ListEvidenceExtensionV1, ...],
    table_decisions: tuple[GridDecisionV1, ...],
    list_decisions: tuple[ListDecisionV1, ...],
    *,
    active_profile: str = FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_EVIDENCE,
    inline: tuple[frozenset[str], SpanDispositionOverlayResult] | None = None,
    residual_obligations: tuple[NamedResidualRow, ...] | None = None,
    member_cut2: "FragmentElaborationComputation | None" = None,
) -> FragmentProgrammeClaimAccount:
    """Merge verified table and list records onto one span baseline."""
    table_accepted = {(r.atom_id, r.relation_id): r for d in table_decisions for r in d.records}
    list_accepted = {(r.atom_id, r.relation_id): r for d in list_decisions for r in d.records}
    if set(table_accepted) & set(list_accepted):
        # Conflict: keep baseline rows; checker emits COMBINED_EVIDENCE_CONFLICT.
        table_accepted = {}
        list_accepted = {}
    accepted = {**table_accepted, **list_accepted}
    inline_rows: dict[tuple[str, str], AtomDispositionRow] = {} if inline is None else {(row.atom_id, row.relation_id): row for row in inline[1].dispositions}
    source_rows = baseline.atom_dispositions if inline is None else (inline_rows.get((row.atom_id, row.relation_id), row) for row in baseline.atom_dispositions)
    rows = [
        _rewrite_disposition_row(
            row,
            disposition=AtomDispositionKind.RELATION_SPAN_ACCOUNTED,
            irrelevance_rule_id=None,
            residual_id=None,
            consumed_span_start=None,
            consumed_span_end=None,
            retained_classification=None,
        )
        if (row.atom_id, row.relation_id) in accepted
        else row
        for row in source_rows
    ]
    span_records = baseline.span_disposition_records
    supersession = baseline.span_supersession
    if inline is not None:
        atom_ids, overlay = inline
        span_records = tuple(r for r in overlay.span_records if r.atom_id in atom_ids) + tuple(r for r in span_records if r.atom_id not in atom_ids)
        supersession = overlay.supersession
    records = tuple(accepted.get((r.atom_id, r.relation_id), r) for r in span_records)
    return _assemble_fpcp_account(
        request,
        genesis,
        cut2_account_root=baseline.cut2_account_root if member_cut2 is None else member_cut2.account.account_root,
        ordered_contribution_keys=baseline.ordered_contribution_keys if member_cut2 is None else member_cut2.account.ordered_contribution_keys,
        active_profile=active_profile,
        atoms=baseline.coverage_atoms,
        occurrences=list(baseline.temporal_occurrences),
        dispositions=rows,
        residuals=list(baseline.named_residuals if residual_obligations is None else residual_obligations),
        span_records=records,
        span_supersession=supersession,
        table_extensions=table_extensions,
        payment_list_extensions=payment_list_extensions,
        heading_construction_rows=_heading_construction_projection(tuple(rows)),
        member_assignments=None if member_cut2 is None else member_cut2.account.assignments,
    )


def _produce_table_list_evidence_account(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    *,
    cut2_account_root: str,
    ordered_contribution_keys: tuple[str, ...],
    completeness_account: "OriginalEnactmentSourceCompletenessAccount | None",
    source_bytes: bytes | None,
    dependencies: _GridDependenciesV1 | None = None,
    composition_baseline: FragmentProgrammeClaimAccount | None = None,
    composition_profile: str = FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V3,
    inline: tuple[frozenset[str], SpanDispositionOverlayResult] | None = None,
    residual_obligations: tuple[NamedResidualRow, ...] | None = None,
    member_cut2: "FragmentElaborationComputation | None" = None,
) -> FragmentProgrammeClaimAccount:
    """Combined successor: reuse family producers' extension loops on one baseline."""
    dependencies = dependencies or _grid_dependencies(request, source_bytes, completeness_account)
    if dependencies.source_bytes is None:
        raise GridSourceUnavailableError("grid_dependency_unavailable: INCOMPLETE; source bytes required")
    baseline = dependencies.span_baseline or _span_table_baseline(
        request,
        genesis,
        cut2_account_root=cut2_account_root,
        ordered_contribution_keys=ordered_contribution_keys,
        dependencies=dependencies,
    )
    j4 = dependencies.j4
    subject = None if j4 is None else _grid_subject(request, baseline, j4, dependencies.source_binding)
    table_extensions: list[GridEvidenceExtensionV1] = []
    table_accepted: list[GridDecisionV1] = []
    if subject is not None and j4 is not None and not dependencies.diagnostics:
        for manifest in _GRID_MANIFESTS:
            view = _grid_source_view(request, baseline.coverage_atoms, j4, manifest.section_eid, dependencies.source_binding)
            if view is None or not _grid_matches_manifest(view, manifest):
                continue
            meaning = _producer_grid_meaning(view, manifest)
            candidate = GridCandidateV1(
                subject,
                view.section_eid,
                view.section_occurrence_id,
                view.table_occurrence_id,
                _GRANT_GRID_GRAMMAR,
                view.bindings,
                view.ledger,
                meaning,
                _producer_grid_decisions(meaning),
            )
            checked = _check_grid_candidate(request, baseline, candidate, dependencies)
            if checked.receipt is not None:
                table_extensions.append(seal_grid_evidence_extension(candidate, checked.receipt))
                table_accepted.extend(checked.expected_decisions)
    list_extensions: tuple[ListEvidenceExtensionV1, ...] = ()
    list_accepted: tuple[ListDecisionV1, ...] = ()
    view = None if j4 is None else _list_source_view(request, baseline.coverage_atoms, j4, dependencies.source_binding)
    if subject is not None and view is not None and _list_exact_manifest(view) and not dependencies.diagnostics:
        meaning = _producer_list_meaning(view)
        candidate = ListCandidateV1(
            subject,
            view.contribution,
            view.bindings,
            view.ledger,
            _PAYMENT_LIST_GRAMMAR,
            meaning,
            _producer_list_decisions(meaning),
        )
        checked = _check_list_candidate(
            request,
            baseline,
            candidate,
            dependencies,
            cut2_account_root=cut2_account_root,
            int_p_bank_root=genesis.bounded_plain_section_content_bank.bank_root,
            ordered_contribution_keys=ordered_contribution_keys,
        )
        if checked.receipt is not None:
            list_extensions = (seal_payment_list_evidence_extension(candidate, checked.receipt),)
            list_accepted = checked.expected_decisions
    return _table_list_successor_account(
        request,
        genesis,
        baseline if composition_baseline is None else composition_baseline,
        tuple(table_extensions),
        list_extensions,
        tuple(table_accepted),
        list_accepted,
        active_profile=(
            FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_EVIDENCE
            if composition_baseline is None else composition_profile
        ),
        inline=inline, residual_obligations=residual_obligations, member_cut2=member_cut2,
    )


def _heading_construction_projection(
    rows: tuple[AtomDispositionRow, ...],
) -> tuple[DispositionHashRow, ...]:
    return tuple(
        DispositionHashRow(
            atom_id=row.atom_id,
            relation_id=row.relation_id,
            disposition=str(row.disposition),
            residual_id=row.residual_id,
            retained_classification=row.retained_classification,
            witness_root=row.witness_root,
        )
        for row in rows
    )


def heading_construction_pin_matches(section_eid: str | None, text: str) -> bool:
    """Exact section and full heading text. Not a prefix and not a discharge."""
    if section_eid is None:
        return False
    return (section_eid, text) in _HEADING_CONSTRUCTION_PINS


def _mark_heading_construction_gap(
    request: FinlandEnactmentGenesisRequest,
    atoms: dict[str, CoverageAtom],
    row: AtomDispositionRow,
) -> AtomDispositionRow:
    if row.disposition is not AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE:
        return row
    atom = atoms.get(row.atom_id)
    if atom is None or atom.channel is not CoverageChannel.ELEMENT_TEXT:
        return row
    if not heading_construction_pin_matches(atom.section_eid, _atom_text(request, atom)):
        return row
    return _rewrite_disposition_row(
        row,
        disposition=AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE,
        irrelevance_rule_id=None,
        residual_id=FPCP_HEADING_CONTEXTUAL_CONSTRUCTION_GAP_V1,
        consumed_span_start=row.consumed_span_start,
        consumed_span_end=row.consumed_span_end,
        retained_classification=FPCP_HEADING_CONTEXTUAL_CONSTRUCTION_GAP_V1,
    )


def _produce_heading_construction_account(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    *,
    cut2_account_root: str,
    ordered_contribution_keys: tuple[str, ...],
    completeness_account: "OriginalEnactmentSourceCompletenessAccount | None",
    source_bytes: bytes | None,
    dependencies: _GridDependenciesV1 | None = None,
) -> FragmentProgrammeClaimAccount:
    """Combined evidence plus an explicit construction gap on the pinned headings.

    Does not prove irrelevance and does not change table or list decisions.
    """
    combined = _produce_table_list_evidence_account(
        request,
        genesis,
        cut2_account_root=cut2_account_root,
        ordered_contribution_keys=ordered_contribution_keys,
        completeness_account=completeness_account,
        source_bytes=source_bytes,
        dependencies=dependencies,
    )
    atoms = {atom.atom_id: atom for atom in combined.coverage_atoms}
    dispositions = tuple(_mark_heading_construction_gap(request, atoms, row) for row in combined.atom_dispositions)
    coverage = coverage_account_root_for(
        atom_roots=tuple(atom.atom_root for atom in combined.coverage_atoms),
        disposition_witness_roots=tuple(row.witness_root for row in dispositions),
    )
    draft = replace(
        combined,
        profile_id=(FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_HEADING_CONSTRUCTION),
        atom_dispositions=dispositions,
        coverage_account_root=coverage,
        account_root="",
    )
    return replace(draft, account_root=_recomputed_account_root(draft))


def _check_heading_construction_account(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    account: FragmentProgrammeClaimAccount,
    *,
    cut2_account_root: str,
    ordered_contribution_keys: tuple[str, ...],
    completeness_account: "OriginalEnactmentSourceCompletenessAccount | None",
    source_bytes: bytes | None,
) -> tuple[FpcpCheckViolation, ...]:
    """Rebuild the gap from the combined account and source text.

    Does not call ``_produce_heading_construction_account`` or
    ``_mark_heading_construction_gap``. A discharge, a gap on a non-pin,
    or a missing gap fails closed.
    """
    combined = _produce_table_list_evidence_account(
        request,
        genesis,
        cut2_account_root=cut2_account_root,
        ordered_contribution_keys=ordered_contribution_keys,
        completeness_account=completeness_account,
        source_bytes=source_bytes,
    )
    atoms = {atom.atom_id: atom for atom in combined.coverage_atoms}
    dispositions: list[AtomDispositionRow] = []
    for row in combined.atom_dispositions:
        atom = atoms.get(row.atom_id)
        text = "" if atom is None else _atom_text(request, atom)
        gap = (
            row.disposition is AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE
            and atom is not None
            and atom.channel is CoverageChannel.ELEMENT_TEXT
            and heading_construction_pin_matches(atom.section_eid, text)
        )
        if not gap:
            dispositions.append(row)
            continue
        dispositions.append(
            _rewrite_disposition_row(
                row,
                disposition=AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE,
                irrelevance_rule_id=None,
                residual_id=FPCP_HEADING_CONTEXTUAL_CONSTRUCTION_GAP_V1,
                consumed_span_start=row.consumed_span_start,
                consumed_span_end=row.consumed_span_end,
                retained_classification=FPCP_HEADING_CONTEXTUAL_CONSTRUCTION_GAP_V1,
            )
        )
    disposition_tuple = tuple(dispositions)
    coverage = coverage_account_root_for(
        atom_roots=tuple(atom.atom_root for atom in combined.coverage_atoms),
        disposition_witness_roots=tuple(row.witness_root for row in disposition_tuple),
    )
    expected = replace(
        combined,
        profile_id=(FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_HEADING_CONSTRUCTION),
        atom_dispositions=disposition_tuple,
        coverage_account_root=coverage,
        account_root="",
    )
    expected = replace(expected, account_root=_recomputed_account_root(expected))
    if account != expected:
        return (FpcpCheckViolation.ACCOUNT_ROOT,)
    return ()


def heading_topic_id(section_eid: str | None, text: str) -> str | None:
    """Topic id for one exact pin. A miss is not a discharge."""
    if section_eid is None or not heading_construction_pin_matches(section_eid, text):
        return None
    return _HEADING_TOPIC_IDS[section_eid]


def _mark_heading_topic_relation(
    request: FinlandEnactmentGenesisRequest,
    atoms: dict[str, CoverageAtom],
    row: AtomDispositionRow,
) -> AtomDispositionRow:
    if (
        row.disposition is not AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE
        or row.residual_id != FPCP_HEADING_CONTEXTUAL_CONSTRUCTION_GAP_V1
        or row.retained_classification != FPCP_HEADING_CONTEXTUAL_CONSTRUCTION_GAP_V1
    ):
        return row
    atom = atoms.get(row.atom_id)
    if atom is None or atom.channel is not CoverageChannel.ELEMENT_TEXT:
        return row
    text = _atom_text(request, atom)
    topic = heading_topic_id(atom.section_eid, text)
    if topic is None:
        return row
    return _rewrite_disposition_row(
        row,
        disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
        irrelevance_rule_id=FPCP_HEADING_TOPIC_NO_TG_RELATION_V1,
        residual_id=None,
        consumed_span_start=0,
        consumed_span_end=len(text),
        retained_classification=topic,
    )


def _produce_heading_topic_relation_account(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    *,
    cut2_account_root: str,
    ordered_contribution_keys: tuple[str, ...],
    completeness_account: "OriginalEnactmentSourceCompletenessAccount | None",
    source_bytes: bytes | None,
    dependencies: _GridDependenciesV1 | None = None,
) -> FragmentProgrammeClaimAccount:
    """Gap account plus the topic relation on each pinned heading row.

    Each relation is rewritten from its own gap row. Span terminals, table
    decisions, list decisions, and non-pin rows stay on the gap account.
    """
    gap = _produce_heading_construction_account(
        request,
        genesis,
        cut2_account_root=cut2_account_root,
        ordered_contribution_keys=ordered_contribution_keys,
        completeness_account=completeness_account,
        source_bytes=source_bytes,
        dependencies=dependencies,
    )
    atoms = {atom.atom_id: atom for atom in gap.coverage_atoms}
    dispositions = tuple(_mark_heading_topic_relation(request, atoms, row) for row in gap.atom_dispositions)
    coverage = coverage_account_root_for(
        atom_roots=tuple(atom.atom_root for atom in gap.coverage_atoms),
        disposition_witness_roots=tuple(row.witness_root for row in dispositions),
    )
    draft = replace(
        gap,
        profile_id=(FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_HEADING_TOPIC_RELATION),
        atom_dispositions=dispositions,
        coverage_account_root=coverage,
        account_root="",
    )
    return replace(draft, account_root=_recomputed_account_root(draft))


def _check_heading_topic_relation_account(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    account: FragmentProgrammeClaimAccount,
    *,
    cut2_account_root: str,
    ordered_contribution_keys: tuple[str, ...],
    completeness_account: "OriginalEnactmentSourceCompletenessAccount | None",
    source_bytes: bytes | None,
) -> tuple[FpcpCheckViolation, ...]:
    """Rebuild the topic relation from the gap account and source text.

    Does not call ``_produce_heading_topic_relation_account`` or
    ``_mark_heading_topic_relation``. One relation's row is not copied
    onto the other. An extra discharge or a wrong topic id fails closed.
    """
    gap = _produce_heading_construction_account(
        request,
        genesis,
        cut2_account_root=cut2_account_root,
        ordered_contribution_keys=ordered_contribution_keys,
        completeness_account=completeness_account,
        source_bytes=source_bytes,
    )
    atoms = {atom.atom_id: atom for atom in gap.coverage_atoms}
    dispositions: list[AtomDispositionRow] = []
    for row in gap.atom_dispositions:
        atom = atoms.get(row.atom_id)
        text = "" if atom is None else _atom_text(request, atom)
        topic = (
            None
            if atom is None or atom.channel is not CoverageChannel.ELEMENT_TEXT
            else heading_topic_id(atom.section_eid, text)
        )
        qualifies = (
            row.disposition is AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE
            and row.residual_id == FPCP_HEADING_CONTEXTUAL_CONSTRUCTION_GAP_V1
            and row.retained_classification == FPCP_HEADING_CONTEXTUAL_CONSTRUCTION_GAP_V1
            and topic is not None
        )
        if not qualifies:
            dispositions.append(row)
            continue
        dispositions.append(
            _rewrite_disposition_row(
                row,
                disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
                irrelevance_rule_id=FPCP_HEADING_TOPIC_NO_TG_RELATION_V1,
                residual_id=None,
                consumed_span_start=0,
                consumed_span_end=len(text),
                retained_classification=topic,
            )
        )
    disposition_tuple = tuple(dispositions)
    coverage = coverage_account_root_for(
        atom_roots=tuple(atom.atom_root for atom in gap.coverage_atoms),
        disposition_witness_roots=tuple(row.witness_root for row in disposition_tuple),
    )
    expected = replace(
        gap,
        profile_id=(FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_HEADING_TOPIC_RELATION),
        atom_dispositions=disposition_tuple,
        coverage_account_root=coverage,
        account_root="",
    )
    expected = replace(expected, account_root=_recomputed_account_root(expected))
    if account != expected:
        return (FpcpCheckViolation.ACCOUNT_ROOT,)
    return ()


def _syntax_parents(
    units: dict[str, FinlandFrozenSyntaxUnit],
) -> dict[str, FinlandFrozenSyntaxUnit]:
    parents: dict[str, FinlandFrozenSyntaxUnit] = {}
    for unit in units.values():
        for child in unit.children:
            parents[child.unit_id] = unit
    return parents


def _under_signatures_container(
    parents: dict[str, FinlandFrozenSyntaxUnit],
    unit_id: str,
) -> bool:
    seen: set[str] = set()
    current = parents.get(unit_id)
    while current is not None and current.unit_id not in seen:
        seen.add(current.unit_id)
        if current.local_name == "hcontainer" and any(
            key == "name" and value == "signatures" for key, value in current.attributes
        ):
            return True
        current = parents.get(current.unit_id)
    return False


def _signatory_source_leaf(
    units: dict[str, FinlandFrozenSyntaxUnit],
    *,
    unit_id: str,
    section_eid: str | None,
    channel: CoverageChannel,
    text: str,
    _source_parents: dict[str, FinlandFrozenSyntaxUnit] | None = None,
) -> tuple[FinlandFrozenSyntaxUnit, str] | None:
    """Identity id for one signatory leaf. A miss is not a discharge.

    The local name and the signatures container are construction witnesses.
    They are not the temporal or grouping conclusion. The place-date sibling
    is context and is not itself a qualifying leaf.
    """
    if section_eid is not None or channel is not CoverageChannel.ELEMENT_TEXT:
        return None
    identity: str | None = None
    expected_local: str | None = None
    for pin_unit, local_name, pin_text, pin_id in _SIGNATORY_IDENTITY_PINS:
        if pin_unit == unit_id and pin_text == text:
            identity = pin_id
            expected_local = local_name
            break
    if identity is None or expected_local is None:
        return None
    unit = units.get(unit_id)
    if unit is None or unit.local_name != expected_local or unit.text != text or unit.children:
        return None
    parents = _syntax_parents(units) if _source_parents is None else _source_parents
    parent = parents.get(unit_id)
    if parent is None or parent.local_name != "signature":
        return None
    if not _under_signatures_container(parents, unit_id):
        return None
    place = units.get(_SIGNATORY_PLACE_DATE_UNIT)
    if place is None or place.text != _SIGNATORY_PLACE_DATE_TEXT:
        return None
    return unit, identity


def signatory_identity_id_in_units(
    units: dict[str, FinlandFrozenSyntaxUnit],
    *, unit_id: str, section_eid: str | None, channel: CoverageChannel, text: str,
) -> str | None:
    source = _signatory_source_leaf(units, unit_id=unit_id, section_eid=section_eid, channel=channel, text=text)
    return None if source is None else source[1]


def signatory_identity_id(
    request: FinlandEnactmentGenesisRequest,
    atom: CoverageAtom,
) -> str | None:
    """Identity id for one coverage atom, read from its frozen syntax."""
    for binding in request.revision_syntax_bindings:
        if binding.revision_id != atom.revision_id or binding.syntax is None:
            continue
        return signatory_identity_id_in_units(
            index_syntax_units(binding.syntax),
            unit_id=atom.unit_id,
            section_eid=atom.section_eid,
            channel=atom.channel,
            text=_atom_text(request, atom),
        )
    return None


def _mark_signatory_identity(
    request: FinlandEnactmentGenesisRequest,
    atoms: dict[str, CoverageAtom],
    row: AtomDispositionRow,
) -> AtomDispositionRow:
    if (
        row.disposition is not AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE
        or row.residual_id is not None
        or row.retained_classification is not None
    ):
        return row
    atom = atoms.get(row.atom_id)
    if atom is None:
        return row
    identity = signatory_identity_id(request, atom)
    if identity is None:
        return row
    text = _atom_text(request, atom)
    return _rewrite_disposition_row(
        row,
        disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
        irrelevance_rule_id=FPCP_SIGNATORY_IDENTITY_NO_TG_RELATION_V1,
        residual_id=None,
        consumed_span_start=0,
        consumed_span_end=len(text),
        retained_classification=identity,
    )


def _produce_signatory_identity_account(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    *,
    cut2_account_root: str,
    ordered_contribution_keys: tuple[str, ...],
    completeness_account: "OriginalEnactmentSourceCompletenessAccount | None",
    source_bytes: bytes | None,
    dependencies: _GridDependenciesV1 | None = None,
) -> FragmentProgrammeClaimAccount:
    """Topic account plus the signatory relation on each pinned identity leaf.

    Each relation is rewritten from its own topic row. The place-date atom
    and every non-pin row stay on the topic account.
    """
    topic = _produce_heading_topic_relation_account(
        request,
        genesis,
        cut2_account_root=cut2_account_root,
        ordered_contribution_keys=ordered_contribution_keys,
        completeness_account=completeness_account,
        source_bytes=source_bytes,
        dependencies=dependencies,
    )
    atoms = {atom.atom_id: atom for atom in topic.coverage_atoms}
    dispositions = tuple(_mark_signatory_identity(request, atoms, row) for row in topic.atom_dispositions)
    coverage = coverage_account_root_for(
        atom_roots=tuple(atom.atom_root for atom in topic.coverage_atoms),
        disposition_witness_roots=tuple(row.witness_root for row in dispositions),
    )
    draft = replace(
        topic,
        profile_id=(FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SIGNATORY_IDENTITY),
        atom_dispositions=dispositions,
        coverage_account_root=coverage,
        account_root="",
    )
    return replace(draft, account_root=_recomputed_account_root(draft))


def _check_signatory_identity_account(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    account: FragmentProgrammeClaimAccount,
    *,
    cut2_account_root: str,
    ordered_contribution_keys: tuple[str, ...],
    completeness_account: "OriginalEnactmentSourceCompletenessAccount | None",
    source_bytes: bytes | None,
) -> tuple[FpcpCheckViolation, ...]:
    """Rebuild the signatory relation from the topic account and source text.

    Does not call ``_produce_signatory_identity_account`` or
    ``_mark_signatory_identity``. One relation's row is not copied onto
    the other. An extra discharge or a wrong identity id fails closed.
    """
    topic = _produce_heading_topic_relation_account(
        request,
        genesis,
        cut2_account_root=cut2_account_root,
        ordered_contribution_keys=ordered_contribution_keys,
        completeness_account=completeness_account,
        source_bytes=source_bytes,
    )
    atoms = {atom.atom_id: atom for atom in topic.coverage_atoms}
    dispositions: list[AtomDispositionRow] = []
    for row in topic.atom_dispositions:
        atom = atoms.get(row.atom_id)
        text = "" if atom is None else _atom_text(request, atom)
        identity = None if atom is None else signatory_identity_id(request, atom)
        qualifies = (
            row.disposition is AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE
            and row.residual_id is None
            and row.retained_classification is None
            and identity is not None
        )
        if not qualifies:
            dispositions.append(row)
            continue
        dispositions.append(
            _rewrite_disposition_row(
                row,
                disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
                irrelevance_rule_id=FPCP_SIGNATORY_IDENTITY_NO_TG_RELATION_V1,
                residual_id=None,
                consumed_span_start=0,
                consumed_span_end=len(text),
                retained_classification=identity,
            )
        )
    disposition_tuple = tuple(dispositions)
    coverage = coverage_account_root_for(
        atom_roots=tuple(atom.atom_root for atom in topic.coverage_atoms),
        disposition_witness_roots=tuple(row.witness_root for row in disposition_tuple),
    )
    expected = replace(
        topic,
        profile_id=(FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SIGNATORY_IDENTITY),
        atom_dispositions=disposition_tuple,
        coverage_account_root=coverage,
        account_root="",
    )
    expected = replace(expected, account_root=_recomputed_account_root(expected))
    if account != expected:
        return (FpcpCheckViolation.ACCOUNT_ROOT,)
    return ()


def _under_preface(
    parents: dict[str, FinlandFrozenSyntaxUnit],
    unit_id: str,
) -> bool:
    seen: set[str] = set()
    current = parents.get(unit_id)
    while current is not None and current.unit_id not in seen:
        seen.add(current.unit_id)
        if current.unit_id == _WORK_TITLE_PREFACE_UNIT and current.local_name == "preface":
            return True
        current = parents.get(current.unit_id)
    return False


def _work_title_source_leaf(
    units: dict[str, FinlandFrozenSyntaxUnit],
    *,
    unit_id: str,
    section_eid: str | None,
    channel: CoverageChannel,
    text: str,
    _source_parents: dict[str, FinlandFrozenSyntaxUnit] | None = None,
) -> FinlandFrozenSyntaxUnit | None:
    """Retained id for the preface title leaf. A miss is not a discharge.

    The local name is a construction witness, not the relation conclusion.
    The document-number sibling is context and is not itself a qualifying leaf.
    """
    if section_eid is not None or channel is not CoverageChannel.ELEMENT_TEXT:
        return None
    if unit_id != _WORK_TITLE_UNIT or text != _WORK_TITLE_TEXT:
        return None
    unit = units.get(unit_id)
    if unit is None or unit.local_name != "docTitle" or unit.text != text or unit.children:
        return None
    parents = _syntax_parents(units) if _source_parents is None else _source_parents
    parent = parents.get(unit_id)
    if parent is None or parent.local_name != "p":
        return None
    if not _under_preface(parents, unit_id):
        return None
    number = units.get(_WORK_TITLE_NUMBER_UNIT)
    if number is None or number.text != _WORK_TITLE_NUMBER_TEXT:
        return None
    return unit


def work_title_id_in_units(
    units: dict[str, FinlandFrozenSyntaxUnit],
    *, unit_id: str, section_eid: str | None, channel: CoverageChannel, text: str,
) -> str | None:
    source = _work_title_source_leaf(units, unit_id=unit_id, section_eid=section_eid, channel=channel, text=text)
    return None if source is None else _WORK_TITLE_RETAINED


def work_title_id(
    request: FinlandEnactmentGenesisRequest,
    atom: CoverageAtom,
) -> str | None:
    """Title id for one coverage atom, read from its frozen syntax."""
    for binding in request.revision_syntax_bindings:
        if binding.revision_id != atom.revision_id or binding.syntax is None:
            continue
        return work_title_id_in_units(
            index_syntax_units(binding.syntax),
            unit_id=atom.unit_id,
            section_eid=atom.section_eid,
            channel=atom.channel,
            text=_atom_text(request, atom),
        )
    return None


def _mark_work_title(
    request: FinlandEnactmentGenesisRequest,
    atoms: dict[str, CoverageAtom],
    row: AtomDispositionRow,
) -> AtomDispositionRow:
    if (
        row.disposition is not AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE
        or row.residual_id is not None
        or row.retained_classification is not None
    ):
        return row
    atom = atoms.get(row.atom_id)
    if atom is None:
        return row
    title = work_title_id(request, atom)
    if title is None:
        return row
    text = _atom_text(request, atom)
    return _rewrite_disposition_row(
        row,
        disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
        irrelevance_rule_id=FPCP_WORK_TITLE_NO_TG_RELATION_V1,
        residual_id=None,
        consumed_span_start=0,
        consumed_span_end=len(text),
        retained_classification=title,
    )


def _produce_work_title_account(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    *,
    cut2_account_root: str,
    ordered_contribution_keys: tuple[str, ...],
    completeness_account: "OriginalEnactmentSourceCompletenessAccount | None",
    source_bytes: bytes | None,
    dependencies: _GridDependenciesV1 | None = None,
) -> FragmentProgrammeClaimAccount:
    """Signatory account plus the work-title relation on the preface title.

    Each relation is rewritten from its own signatory row. The document
    number, the publication year, and every other row stay on that account.
    """
    signatory = _produce_signatory_identity_account(
        request,
        genesis,
        cut2_account_root=cut2_account_root,
        ordered_contribution_keys=ordered_contribution_keys,
        completeness_account=completeness_account,
        source_bytes=source_bytes,
        dependencies=dependencies,
    )
    atoms = {atom.atom_id: atom for atom in signatory.coverage_atoms}
    dispositions = tuple(_mark_work_title(request, atoms, row) for row in signatory.atom_dispositions)
    coverage = coverage_account_root_for(
        atom_roots=tuple(atom.atom_root for atom in signatory.coverage_atoms),
        disposition_witness_roots=tuple(row.witness_root for row in dispositions),
    )
    draft = replace(
        signatory,
        profile_id=FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_WORK_TITLE,
        atom_dispositions=dispositions,
        coverage_account_root=coverage,
        account_root="",
    )
    return replace(draft, account_root=_recomputed_account_root(draft))


def _check_work_title_account(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    account: FragmentProgrammeClaimAccount,
    *,
    cut2_account_root: str,
    ordered_contribution_keys: tuple[str, ...],
    completeness_account: "OriginalEnactmentSourceCompletenessAccount | None",
    source_bytes: bytes | None,
) -> tuple[FpcpCheckViolation, ...]:
    """Rebuild the title relation from the signatory account and source text.

    Does not call ``_produce_work_title_account`` or ``_mark_work_title``.
    One relation's row is not copied onto the other.
    """
    signatory = _produce_signatory_identity_account(
        request,
        genesis,
        cut2_account_root=cut2_account_root,
        ordered_contribution_keys=ordered_contribution_keys,
        completeness_account=completeness_account,
        source_bytes=source_bytes,
    )
    atoms = {atom.atom_id: atom for atom in signatory.coverage_atoms}
    dispositions: list[AtomDispositionRow] = []
    for row in signatory.atom_dispositions:
        atom = atoms.get(row.atom_id)
        text = "" if atom is None else _atom_text(request, atom)
        title = None if atom is None else work_title_id(request, atom)
        qualifies = (
            row.disposition is AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE
            and row.residual_id is None
            and row.retained_classification is None
            and title is not None
        )
        if not qualifies:
            dispositions.append(row)
            continue
        dispositions.append(
            _rewrite_disposition_row(
                row,
                disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
                irrelevance_rule_id=FPCP_WORK_TITLE_NO_TG_RELATION_V1,
                residual_id=None,
                consumed_span_start=0,
                consumed_span_end=len(text),
                retained_classification=title,
            )
        )
    disposition_tuple = tuple(dispositions)
    coverage = coverage_account_root_for(
        atom_roots=tuple(atom.atom_root for atom in signatory.coverage_atoms),
        disposition_witness_roots=tuple(row.witness_root for row in disposition_tuple),
    )
    expected = replace(
        signatory,
        profile_id=FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_WORK_TITLE,
        atom_dispositions=disposition_tuple,
        coverage_account_root=coverage,
        account_root="",
    )
    expected = replace(expected, account_root=_recomputed_account_root(expected))
    if account != expected:
        return (FpcpCheckViolation.ACCOUNT_ROOT,)
    return ()


def _hcontainer_named(
    parents: dict[str, FinlandFrozenSyntaxUnit],
    unit_id: str,
    name: str,
) -> FinlandFrozenSyntaxUnit | None:
    seen: set[str] = set()
    current = parents.get(unit_id)
    while current is not None and current.unit_id not in seen:
        seen.add(current.unit_id)
        if current.local_name == "hcontainer" and any(
            key == "name" and value == name for key, value in current.attributes
        ):
            return current
        current = parents.get(current.unit_id)
    return None


def _preliminary_citation_reference(text: str) -> PreparatoryReference | None:
    """True when the existing citation owners cover this exact leaf.

    A preparatory EXACT record is one conjunct. It is not the relation.
    """
    if text != _PRELIMINARY_CITATION_TEXT or len(text) != 96:
        return None
    if text[0:41] != _PRELIMINARY_CITATION_HEAD or text[55:57] != " (" or text[67:69] != ") ":
        return None
    preparatory_acts = recognize_eu_acts(text, dialect=DIALECT_PREPARATORY)
    cross_acts = recognize_eu_acts(text, dialect=DIALECT_CROSS_REF)
    preparatory_celex = recognize_celex(text, dialect=DIALECT_PREPARATORY)
    cross_celex = recognize_celex(text, dialect=DIALECT_CROSS_REF)
    journals = recognize_oj_refs(text)
    if (
        len(preparatory_acts) != 1
        or len(cross_acts) != 1
        or len(preparatory_celex) != 1
        or len(cross_celex) != 1
        or len(journals) != 1
    ):
        return None
    act = preparatory_acts[0]
    other = cross_acts[0]
    if (
        act.start != 41
        or act.end != 55
        or act.raw != "(EU) 2021/2115"
        or act.form != "EU"
        or act.number != "2115"
        or act.year != "2021"
        or act.role != "primary"
        or other.start != act.start
        or other.end != act.end
        or other.raw != act.raw
        or other.number != act.number
        or other.year != act.year
    ):
        return None
    celex = preparatory_celex[0]
    other_celex = cross_celex[0]
    if (
        celex.start != 57
        or celex.end != 67
        or celex.celex != "32021R2115"
        or celex.celex_type != "R"
        or other_celex.start != celex.start
        or other_celex.end != celex.end
        or other_celex.celex != celex.celex
        or other_celex.celex_type != celex.celex_type
    ):
        return None
    journal = journals[0]
    if (
        journal.start != 69
        or journal.end != len(text)
        or journal.series != "L"
        or journal.number != "435"
        or journal.date != "6.12.2021"
        or journal.page != "1"
    ):
        return None
    refs, _observations = PreparatoryRefRecognizer().recognize(text, "2023/127", (None, None))
    if len(refs) != 1:
        return None
    ref = refs[0]
    if (
        ref.kind is PreparatoryReferenceKind.EU_REGULATION
        and ref.canonical_id == "eu.celex.32021R2115"
        and ref.raw_text == "(EU) 2021/2115"
        and ref.oj_date == date(2021, 12, 6)
    ):
        return ref
    return None


def _preliminary_citation_partition(text: str) -> bool:
    return _preliminary_citation_reference(text) is not None


def _preliminary_source_reference(
    units: dict[str, FinlandFrozenSyntaxUnit],
    *,
    unit_id: str,
    section_eid: str | None,
    channel: CoverageChannel,
    text: str,
    _source_parents: dict[str, FinlandFrozenSyntaxUnit] | None = None,
) -> PreparatoryReference | None:
    """Retained id for the preliminary-work citation leaf. A miss is not a discharge.

    The container names are construction witnesses, not the relation conclusion.
    """
    if section_eid is not None or channel is not CoverageChannel.ELEMENT_TEXT:
        return None
    if unit_id != _PRELIMINARY_CITATION_UNIT:
        return None
    unit = units.get(unit_id)
    if unit is None or unit.local_name != "p" or unit.text != text or unit.children:
        return None
    parents = _syntax_parents(units) if _source_parents is None else _source_parents
    parent = parents.get(unit_id)
    if (
        parent is None
        or parent.local_name != "content"
        or len(parent.children) != 1
        or parent.children[0].unit_id != unit_id
    ):
        return None
    preliminary = _hcontainer_named(parents, unit_id, "preliminaryWork")
    if preliminary is None:
        return None
    if _hcontainer_named(parents, preliminary.unit_id, "conclusions") is None:
        return None
    return _preliminary_citation_reference(text)


def preliminary_citation_id_in_units(
    units: dict[str, FinlandFrozenSyntaxUnit],
    *, unit_id: str, section_eid: str | None, channel: CoverageChannel, text: str,
) -> str | None:
    source = _preliminary_source_reference(units, unit_id=unit_id, section_eid=section_eid, channel=channel, text=text)
    return None if source is None else _PRELIMINARY_CITATION_RETAINED


def preliminary_citation_id(
    request: FinlandEnactmentGenesisRequest,
    atom: CoverageAtom,
) -> str | None:
    """Citation id for one coverage atom, read from its frozen syntax."""
    for binding in request.revision_syntax_bindings:
        if binding.revision_id != atom.revision_id or binding.syntax is None:
            continue
        return preliminary_citation_id_in_units(
            index_syntax_units(binding.syntax),
            unit_id=atom.unit_id,
            section_eid=atom.section_eid,
            channel=atom.channel,
            text=_atom_text(request, atom),
        )
    return None


def _mark_preliminary_citation(
    request: FinlandEnactmentGenesisRequest,
    atoms: dict[str, CoverageAtom],
    row: AtomDispositionRow,
) -> AtomDispositionRow:
    if (
        row.disposition is not AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE
        or row.residual_id is not None
        or row.retained_classification is not None
    ):
        return row
    atom = atoms.get(row.atom_id)
    if atom is None:
        return row
    citation = preliminary_citation_id(request, atom)
    if citation is None:
        return row
    text = _atom_text(request, atom)
    return _rewrite_disposition_row(
        row,
        disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
        irrelevance_rule_id=FPCP_PRELIMINARY_CITATION_NO_TG_RELATION_V1,
        residual_id=None,
        consumed_span_start=0,
        consumed_span_end=len(text),
        retained_classification=citation,
    )


def _produce_preliminary_citation_account(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    *,
    cut2_account_root: str,
    ordered_contribution_keys: tuple[str, ...],
    completeness_account: "OriginalEnactmentSourceCompletenessAccount | None",
    source_bytes: bytes | None,
    dependencies: _GridDependenciesV1 | None = None,
) -> FragmentProgrammeClaimAccount:
    """Work-title account plus the citation relation on one preliminary-work leaf.

    Each relation is rewritten from its own work-title row. The year, the
    document number, the enacting formula, and every other row stay there.
    """
    work_title = _produce_work_title_account(
        request,
        genesis,
        cut2_account_root=cut2_account_root,
        ordered_contribution_keys=ordered_contribution_keys,
        completeness_account=completeness_account,
        source_bytes=source_bytes,
        dependencies=dependencies,
    )
    atoms = {atom.atom_id: atom for atom in work_title.coverage_atoms}
    dispositions = tuple(_mark_preliminary_citation(request, atoms, row) for row in work_title.atom_dispositions)
    coverage = coverage_account_root_for(
        atom_roots=tuple(atom.atom_root for atom in work_title.coverage_atoms),
        disposition_witness_roots=tuple(row.witness_root for row in dispositions),
    )
    draft = replace(
        work_title,
        profile_id=(FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_PRELIMINARY_CITATION),
        atom_dispositions=dispositions,
        coverage_account_root=coverage,
        account_root="",
    )
    return replace(draft, account_root=_recomputed_account_root(draft))


def _check_preliminary_citation_account(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    account: FragmentProgrammeClaimAccount,
    *,
    cut2_account_root: str,
    ordered_contribution_keys: tuple[str, ...],
    completeness_account: "OriginalEnactmentSourceCompletenessAccount | None",
    source_bytes: bytes | None,
) -> tuple[FpcpCheckViolation, ...]:
    """Rebuild the citation relation from the work-title account and source text.

    Does not call ``_produce_preliminary_citation_account`` or
    ``_mark_preliminary_citation``. One relation's row is not copied onto
    the other.
    """
    work_title = _produce_work_title_account(
        request,
        genesis,
        cut2_account_root=cut2_account_root,
        ordered_contribution_keys=ordered_contribution_keys,
        completeness_account=completeness_account,
        source_bytes=source_bytes,
    )
    atoms = {atom.atom_id: atom for atom in work_title.coverage_atoms}
    dispositions: list[AtomDispositionRow] = []
    for row in work_title.atom_dispositions:
        atom = atoms.get(row.atom_id)
        text = "" if atom is None else _atom_text(request, atom)
        citation = None if atom is None else preliminary_citation_id(request, atom)
        qualifies = (
            row.disposition is AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE
            and row.residual_id is None
            and row.retained_classification is None
            and citation is not None
        )
        if not qualifies:
            dispositions.append(row)
            continue
        dispositions.append(
            _rewrite_disposition_row(
                row,
                disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
                irrelevance_rule_id=FPCP_PRELIMINARY_CITATION_NO_TG_RELATION_V1,
                residual_id=None,
                consumed_span_start=0,
                consumed_span_end=len(text),
                retained_classification=citation,
            )
        )
    disposition_tuple = tuple(dispositions)
    coverage = coverage_account_root_for(
        atom_roots=tuple(atom.atom_root for atom in work_title.coverage_atoms),
        disposition_witness_roots=tuple(row.witness_root for row in disposition_tuple),
    )
    expected = replace(
        work_title,
        profile_id=(FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_PRELIMINARY_CITATION),
        atom_dispositions=disposition_tuple,
        coverage_account_root=coverage,
        account_root="",
    )
    expected = replace(expected, account_root=_recomputed_account_root(expected))
    if account != expected:
        return (FpcpCheckViolation.ACCOUNT_ROOT,)
    return ()


def furniture_relation_id(
    request: FinlandEnactmentGenesisRequest,
    atom: CoverageAtom,
) -> FurnitureRelation | None:
    """Furniture relation for one coverage atom, read from its frozen syntax."""
    for binding in request.revision_syntax_bindings:
        if binding.revision_id != atom.revision_id or binding.syntax is None:
            continue
        return furniture_relation_in_units(
            index_syntax_units(binding.syntax),
            unit_id=atom.unit_id,
            section_eid=atom.section_eid,
            channel=atom.channel,
            text=_atom_text(request, atom),
            work_id=request.work_id,
            revision_id=atom.revision_id,
        )
    return None


def operative_relation_id(
    request: FinlandEnactmentGenesisRequest,
    atom: CoverageAtom,
) -> OperativeRelations | None:
    """Operative T/G pair for one coverage atom, read from its frozen syntax."""
    for binding in request.revision_syntax_bindings:
        if binding.revision_id != atom.revision_id or binding.syntax is None:
            continue
        return operative_relations_in_units(
            index_syntax_units(binding.syntax),
            unit_id=atom.unit_id,
            section_eid=atom.section_eid,
            channel=atom.channel,
            text=_atom_text(request, atom),
            work_id=request.work_id,
            revision_id=atom.revision_id,
        )
    return None


def _source_construction_binding(
    request: FinlandEnactmentGenesisRequest,
    atom: CoverageAtom,
    relation_id: str,
) -> tuple[str, str] | None:
    """Rule id and retained id for one source-construction row.

    Furniture uses one witness for both populations. An operative paragraph
    uses a different retained id on each population. Neither result is copied
    onto the other row.
    """
    furniture = furniture_relation_id(request, atom)
    if furniture is not None:
        return (furniture.rule_id, furniture.retained_id)
    operative = operative_relation_id(request, atom)
    if operative is None:
        return None
    if relation_id == TEMPORAL_APPLICABILITY_POPULATION:
        return (operative.temporal_rule_id, operative.temporal_retained_id)
    if relation_id == GENESIS_GROUPING_DEPENDENCY_POPULATION:
        return (operative.grouping_rule_id, operative.grouping_retained_id)
    return None


def _mark_source_construction(
    request: FinlandEnactmentGenesisRequest,
    atoms: dict[str, CoverageAtom],
    row: AtomDispositionRow,
) -> AtomDispositionRow:
    if (
        row.disposition is not AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE
        or row.residual_id is not None
        or row.retained_classification is not None
    ):
        return row
    atom = atoms.get(row.atom_id)
    if atom is None:
        return row
    binding = _source_construction_binding(request, atom, row.relation_id)
    if binding is None:
        return row
    rule_id, retained_id = binding
    text = _atom_text(request, atom)
    return _rewrite_disposition_row(
        row,
        disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
        irrelevance_rule_id=rule_id,
        residual_id=None,
        consumed_span_start=0,
        consumed_span_end=len(text),
        retained_classification=retained_id,
    )


def _source_construction_disposition_rows(
    request: FinlandEnactmentGenesisRequest,
    citation: FragmentProgrammeClaimAccount,
) -> tuple[AtomDispositionRow, ...]:
    """Rewrite citation rows in place. Does not call a profile producer."""
    atoms = {atom.atom_id: atom for atom in citation.coverage_atoms}
    dispositions: list[AtomDispositionRow] = []
    for row in citation.atom_dispositions:
        atom = atoms.get(row.atom_id)
        text = "" if atom is None else _atom_text(request, atom)
        binding = None if atom is None else _source_construction_binding(request, atom, row.relation_id)
        qualifies = (
            row.disposition is AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE
            and row.residual_id is None
            and row.retained_classification is None
            and binding is not None
        )
        if not qualifies or binding is None:
            dispositions.append(row)
            continue
        rule_id, retained_id = binding
        dispositions.append(
            _rewrite_disposition_row(
                row,
                disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
                irrelevance_rule_id=rule_id,
                residual_id=None,
                consumed_span_start=0,
                consumed_span_end=len(text),
                retained_classification=retained_id,
            )
        )
    return tuple(dispositions)


def _produce_source_construction_account(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    *,
    cut2_account_root: str,
    ordered_contribution_keys: tuple[str, ...],
    completeness_account: "OriginalEnactmentSourceCompletenessAccount | None",
    source_bytes: bytes | None,
    active_profile: str = FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION,
    dependencies: _GridDependenciesV1 | None = None,
) -> FragmentProgrammeClaimAccount:
    """Citation rows plus furniture and operative source-construction rows.

    Each relation is rewritten from its own citation-account row. The shared
    assembler then derives outcome and grouping. The admitted §9 commencement
    stays the only temporal occurrence. Span records stay the citation records.
    """
    citation = _produce_preliminary_citation_account(
        request,
        genesis,
        cut2_account_root=cut2_account_root,
        ordered_contribution_keys=ordered_contribution_keys,
        completeness_account=completeness_account,
        source_bytes=source_bytes,
        dependencies=dependencies,
    )
    atoms = {atom.atom_id: atom for atom in citation.coverage_atoms}
    dispositions = tuple(_mark_source_construction(request, atoms, row) for row in citation.atom_dispositions)
    if active_profile == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V2:
        # Proposal only. The receiver independently binds the actual source and
        # checks the canonical clause before accepting this classification.
        from lawvm.finland.regulated_action_validity import NATIVE_UNIT_ID, RETAINED_REGULATED_ACTION_CONDITION

        dispositions = tuple(
            replace(row, retained_classification=RETAINED_REGULATED_ACTION_CONDITION)
            if row.relation_id == TEMPORAL_APPLICABILITY_POPULATION
            and atoms[row.atom_id].unit_id == NATIVE_UNIT_ID
            and atoms[row.atom_id].channel is CoverageChannel.ELEMENT_TAIL
            else row
            for row in dispositions
        )
    return _assemble_fpcp_account(
        request,
        genesis,
        cut2_account_root=cut2_account_root,
        ordered_contribution_keys=ordered_contribution_keys,
        active_profile=active_profile,
        atoms=citation.coverage_atoms,
        occurrences=list(citation.temporal_occurrences),
        dispositions=list(dispositions),
        residuals=list(citation.named_residuals),
        span_records=citation.span_disposition_records,
        span_supersession=citation.span_supersession,
        table_extensions=citation.table_extensions,
        payment_list_extensions=citation.payment_list_extensions,
        heading_construction_rows=_heading_construction_projection(dispositions),
    )


def _check_source_construction_account(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    account: FragmentProgrammeClaimAccount,
    *,
    cut2_account_root: str,
    ordered_contribution_keys: tuple[str, ...],
    completeness_account: "OriginalEnactmentSourceCompletenessAccount | None",
    source_bytes: bytes | None,
    dependencies: _GridDependenciesV1 | None = None,
    source_binding: FinlandRevisionSyntaxBinding | None = None,
) -> tuple[FpcpCheckViolation, ...]:
    """Rebuild source-construction rows from the citation account and source.

    Does not call ``_produce_source_construction_account`` or
    ``_mark_source_construction``. One relation's row is not copied onto
    the other. The shared row function, classifiers, and assembler may be called.
    """
    citation = _produce_preliminary_citation_account(
        request,
        genesis,
        cut2_account_root=cut2_account_root,
        ordered_contribution_keys=ordered_contribution_keys,
        completeness_account=completeness_account,
        source_bytes=source_bytes,
        dependencies=dependencies,
    )
    disposition_tuple = _source_construction_disposition_rows(request, citation)
    if account.profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V2:
        from lawvm.finland.regulated_action_validity import RETAINED_REGULATED_ACTION_CONDITION

        checked_atom = (
            source_revision_inline_condition_atom(request)
            if source_binding is None
            else _source_revision_inline_condition_atom(request, source_binding)
        )
        disposition_tuple = tuple(
            replace(row, retained_classification=RETAINED_REGULATED_ACTION_CONDITION)
            if checked_atom is not None and row.atom_id == checked_atom.atom_id
            and row.relation_id == TEMPORAL_APPLICABILITY_POPULATION
            else replace(row, retained_classification=None)
            if row.retained_classification == RETAINED_REGULATED_ACTION_CONDITION
            else row
            for row in disposition_tuple
        )
    expected = _assemble_fpcp_account(
        request,
        genesis,
        cut2_account_root=cut2_account_root,
        ordered_contribution_keys=ordered_contribution_keys,
        active_profile=account.profile_id,
        atoms=citation.coverage_atoms,
        occurrences=list(citation.temporal_occurrences),
        dispositions=list(disposition_tuple),
        residuals=list(citation.named_residuals),
        span_records=citation.span_disposition_records,
        span_supersession=citation.span_supersession,
        table_extensions=citation.table_extensions,
        payment_list_extensions=citation.payment_list_extensions,
        heading_construction_rows=_heading_construction_projection(disposition_tuple),
    )
    if account != expected:
        return (FpcpCheckViolation.ACCOUNT_ROOT,)
    return ()



def _source_revision_rich_dependencies(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    *,
    cut2_account_root: str,
    ordered_contribution_keys: tuple[str, ...],
    completeness_account: "OriginalEnactmentSourceCompletenessAccount | None",
    source_bytes: bytes | None,
) -> _GridDependenciesV1:
    """One actual-source/J4 admission and one unfiltered span population."""
    from lawvm.finland.enactment_genesis.body_fragment_composition import _source_owned_close_depth

    # J4 deliberately computes a nested composition. That dependency cannot
    # recursively request this same source owner, including on standalone
    # checker entry. The outer account is still checked in full below.
    token = _source_owned_close_depth.set(_source_owned_close_depth.get() + 1)
    try:
        dependencies = _grid_dependencies(request, source_bytes, completeness_account, actual_revision=True)
    finally:
        _source_owned_close_depth.reset(token)
    if dependencies.diagnostics or dependencies.source_binding is None or dependencies.j4 is None:
        return dependencies
    span, residuals = _span_table_baseline_and_residuals(
        request, genesis,
        cut2_account_root=cut2_account_root,
        ordered_contribution_keys=ordered_contribution_keys,
        dependencies=dependencies,
    )
    return replace(dependencies, span_baseline=span, residual_obligations=residuals)


def _source_revision_rich_baseline(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    dependencies: _GridDependenciesV1,
    *,
    cut2_account_root: str,
    ordered_contribution_keys: tuple[str, ...],
) -> FragmentProgrammeClaimAccount:
    """Reconstruct and check v2 with its unchanged historical rich context.

    The span account/J4 were admitted from the original request in this
    immutable boundary. Clearing the adapter context preserves v2 codecs,
    roots and legacy supported extensions; it does not rewrite source IDs.
    """
    legacy = replace(dependencies, source_binding=None)
    baseline = _produce_source_construction_account(
        request, genesis,
        cut2_account_root=cut2_account_root,
        ordered_contribution_keys=ordered_contribution_keys,
        completeness_account=dependencies.j4,
        source_bytes=dependencies.source_bytes,
        active_profile=FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V2,
        dependencies=legacy,
    )
    violations = _check_source_construction_account(
        request, genesis, baseline,
        cut2_account_root=cut2_account_root,
        ordered_contribution_keys=ordered_contribution_keys,
        completeness_account=dependencies.j4,
        source_bytes=dependencies.source_bytes,
        dependencies=legacy,
        source_binding=dependencies.source_binding,
    )
    if violations:
        raise GridSourceUnavailableError("source_revision_baseline_rejected: v2 baseline unavailable")
    return baseline



def _source_revision_inline_overlay(
    request: FinlandEnactmentGenesisRequest,
    baseline: FragmentProgrammeClaimAccount,
    dependencies: _GridDependenciesV1,
) -> tuple[frozenset[str], SpanDispositionOverlayResult] | None:
    source = dependencies.source_binding
    inline = None if dependencies.j4 is None else bind_inline_source_spans(dependencies.j4)
    if source is None or inline is None:
        return None
    # Declare the source family's complete target population before its
    # construction check. The canonical span owner below admits these exact
    # slots once; a failed proof leaves their baseline rows unchanged.
    host, term, tail = inline.contribution.spans
    atom_ids = frozenset((
        f"{source.revision_id}|{host.syntax_unit_id}|{CoverageChannel.ELEMENT_TEXT}",
        f"{source.revision_id}|{term.syntax_unit_id}|{CoverageChannel.ELEMENT_TEXT}",
        f"{source.revision_id}|{tail.syntax_unit_id}|{CoverageChannel.ELEMENT_TAIL}",
    ))
    overlay = _apply_span_disposition_v1(
        request,
        tuple(atom for atom in baseline.coverage_atoms if atom.atom_id in atom_ids),
        tuple(row for row in baseline.atom_dispositions if row.atom_id in atom_ids),
        baseline.temporal_occurrences,
        completeness_account=dependencies.j4,
        source_bytes=dependencies.source_bytes,
        source_binding=source,
    )
    return atom_ids, overlay

def _original_body_claim_dependencies(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    member_cut2: "FragmentElaborationComputation",
    original: "WholeWorkOriginalConsumption",
    *,
    source_bytes: bytes | None,
    completeness_account: "OriginalEnactmentSourceCompletenessAccount | None",
    original_inputs: "_OriginalBodyInputs | None" = None,
) -> _GridDependenciesV1:
    """Bind typed BODY members to canonical historical source-proof context.

    Public entry receives genesis/original/cut2 afresh. The body boundary may
    supply its actual source inputs after those ancestor owners have run in
    that immutable computation. No public entry accepts this local scratch.
    The citation on the original is not an ancestor of its own claim account.
    """
    from lawvm.finland.enactment_genesis.body_fragment_composition import (
        FragmentElaborationOutcome, _seal_cut2, _check_fragment_elaboration_from_inputs,
    )
    from lawvm.finland.enactment_genesis.request import FI_ORIGINAL_BODY_GENESIS_PROGRAMME_V1
    from lawvm.finland.enactment_genesis.check import check_finland_enactment_genesis
    from lawvm.finland.enactment_genesis.whole_work_original_consumption import _receive_original_body_inputs

    inputs = original_inputs
    if inputs is None:
        if check_finland_enactment_genesis(request, genesis):
            raise GridSourceUnavailableError("original_body_genesis_refused")
        inputs = _receive_original_body_inputs(genesis, original)
        if inputs is None or _check_fragment_elaboration_from_inputs(request, genesis, member_cut2, _original_inputs=inputs):
            raise GridSourceUnavailableError("original_body_member_context_refused")
    if (
        inputs.original is not original
        or member_cut2.profile_id != FI_ORIGINAL_BODY_GENESIS_PROGRAMME_V1
        or member_cut2.account.profile_id != FI_ORIGINAL_BODY_GENESIS_PROGRAMME_V1
        or member_cut2.outcome is not FragmentElaborationOutcome.PRODUCED
        or member_cut2.check_violations
    ):
        raise GridSourceUnavailableError("original_body_member_context_unavailable")
    # Inner v1 evidence genuinely binds this historical plain-five projection.
    # It is scratch for proof compatibility, never a Source4/C4 predecessor.
    proof = _seal_cut2(request, genesis)
    dependencies = _source_revision_rich_dependencies(
        request, genesis, cut2_account_root=proof.account.account_root,
        ordered_contribution_keys=proof.account.ordered_contribution_keys,
        completeness_account=completeness_account, source_bytes=source_bytes,
    )
    if dependencies.diagnostics or dependencies.span_baseline is None:
        raise GridSourceUnavailableError("original_body_source_proof_unavailable")
    by_occurrence = {source.occurrence.occurrence_id: source for source in inputs.sources}
    topology = {
        (attempt.revision_id, row.occurrence_id): row
        for attempt in request.exact_source_topology.account.attempts for row in attempt.occurrences
    }
    # Crosswalk the existing admitted source-tree edges, not a section label
    # search. CoverageAtom retains unit/revision/channel, while the original
    # context retains the exact section occurrence. Preserve that distinction.
    source_by_unit = {}
    for source in inputs.sources:
        pending = [source.occurrence]
        while pending:
            occurrence = pending.pop()
            unit_key = (source.revision_id, occurrence.syntax_unit_id)
            if unit_key in source_by_unit:
                raise GridSourceUnavailableError("original_body_source_occurrence_repeated")
            source_by_unit[unit_key] = source
            for child in occurrence.ordered_child_ids:
                bound = topology.get((source.revision_id, child))
                if bound is None:
                    raise GridSourceUnavailableError("original_body_source_child_unbound")
                pending.append(bound)
    observed: set[str] = set()
    for atom in dependencies.span_baseline.coverage_atoms:
        source = source_by_unit.get((atom.revision_id, atom.unit_id))
        if source is None and atom.section_eid is None:
            continue
        if source is None or atom.revision_id != source.revision_id or atom.section_eid != source.occurrence.source_eid:
            raise GridSourceUnavailableError("original_body_source_population_disagrees")
        observed.add(source.occurrence.occurrence_id)
    if observed != set(by_occurrence):
        raise GridSourceUnavailableError("original_body_source_population_incomplete")
    return replace(dependencies, proof_cut2=proof)


def _produce_original_body_claim_account(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    member_cut2: "FragmentElaborationComputation",
    original: "WholeWorkOriginalConsumption",
    *,
    source_bytes: bytes | None,
    completeness_account: "OriginalEnactmentSourceCompletenessAccount | None" = None,
    original_inputs: "_OriginalBodyInputs | None" = None,
) -> FragmentProgrammeClaimAccount:
    dependencies = _original_body_claim_dependencies(
        request, genesis, member_cut2, original, source_bytes=source_bytes,
        completeness_account=completeness_account, original_inputs=original_inputs,
    )
    proof = dependencies.proof_cut2
    if proof is None:
        raise GridSourceUnavailableError("original_body_proof_context_missing")
    baseline = _source_revision_rich_baseline(
        request, genesis, dependencies, cut2_account_root=proof.account.account_root,
        ordered_contribution_keys=proof.account.ordered_contribution_keys,
    )
    return _produce_table_list_evidence_account(
        request, genesis, cut2_account_root=proof.account.account_root,
        ordered_contribution_keys=proof.account.ordered_contribution_keys,
        completeness_account=dependencies.j4, source_bytes=dependencies.source_bytes,
        dependencies=dependencies, composition_baseline=baseline,
        composition_profile=FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V5,
        inline=_source_revision_inline_overlay(request, baseline, dependencies),
        residual_obligations=dependencies.residual_obligations,
        member_cut2=member_cut2,
    )


def _body_claim_strings(values: tuple[str | None, ...], *, optional: bool = False) -> bool:
    return all(type(value) is str or optional and value is None for value in values)


def _body_claim_enum(value: StrEnum, owner: type[StrEnum]) -> bool:
    return type(value) is owner and any(value is member for member in owner)


def _original_body_claim_species_holds(account: FragmentProgrammeClaimAccount) -> bool:
    """Close member/source primitives before equality or delegated reading.

    Existing grid/list codecs and semantic owners still receive their own
    extensions. This admits the enclosing graph; it supplies no disposition,
    date, member binding, coverage or readiness decision.
    """
    try:
        if type(account) is not FragmentProgrammeClaimAccount or not _body_claim_strings((account.profile_id, account.work_id, account.bound_bss_claim_root, account.int_p_bank_root, account.cut2_account_root, account.coverage_account_root, account.account_root)):
            return False
        if not _body_claim_strings((account.bound_bss_source_set_root,), optional=True) or not _body_claim_enum(account.outcome, FragmentProgrammeClaimOutcome):
            return False
        vectors = (account.ordered_contribution_keys, account.coverage_atoms, account.atom_dispositions, account.temporal_occurrences, account.member_bundles, account.named_residuals, account.empty_coverages, account.span_disposition_records, account.table_extensions, account.payment_list_extensions)
        if any(type(rows) is not tuple for rows in vectors) or not _body_claim_strings(account.ordered_contribution_keys):
            return False
        for row in account.coverage_atoms:
            if type(row) is not CoverageAtom or not _body_claim_strings((row.atom_id, row.revision_id, row.unit_id, row.text_digest, row.atom_root)):
                return False
            if not _body_claim_enum(row.channel, CoverageChannel) or not _body_claim_strings((row.section_eid,), optional=True) or type(row.text_length) is not int or row.text_length < 0:
                return False
        for row in account.atom_dispositions:
            if type(row) is not AtomDispositionRow or not _body_claim_strings((row.atom_id, row.relation_id, row.witness_root)) or not _body_claim_enum(row.disposition, AtomDispositionKind):
                return False
            if not _body_claim_strings((row.irrelevance_rule_id, row.residual_id, row.retained_classification), optional=True):
                return False
            if any(value is not None and (type(value) is not int or value < 0) for value in (row.consumed_span_start, row.consumed_span_end)):
                return False
        for row in account.temporal_occurrences:
            if type(row) is not TemporalApplicabilityClaimOccurrence or not _body_claim_strings((row.occurrence_id, row.construction_family_id, row.occurrence_evidence_root)):
                return False
            if not _body_claim_enum(row.expression_kind, TemporalExpressionKind) or not _body_claim_enum(row.disposition, OccurrenceDisposition):
                return False
            if type(row.payload) is not FixedDateCommencementPayload or not _body_claim_strings((row.payload.calendar_date, row.payload.temporal_qualifier)):
                return False
            binding = row.target_binding
            if type(binding) is not ExactScopeBinding or not _body_claim_enum(binding.kind, BindingKind) or not _body_claim_strings((binding.provision_ref,), optional=True):
                return False
            witness = row.syntax_witness
            if type(witness) is not CommencementSyntaxWitness or not _body_claim_strings((witness.revision_id, witness.coverage_atom_id, witness.surface_text_digest, witness.cue_rule_id, witness.observation_seam_id)):
                return False
            if type(witness.char_span_start) is not int or type(witness.char_span_end) is not int:
                return False
        for row in account.member_bundles:
            if type(row) is not MemberTemporalClaimBundle or not _body_claim_strings((row.member_id, row.contribution_key, row.source_section_occurrence_id)):
                return False
            if type(row.bound_occurrence_ids) is not tuple or type(row.bound_occurrence_evidence_roots) is not tuple or not _body_claim_strings((*row.bound_occurrence_ids, *row.bound_occurrence_evidence_roots)):
                return False
            if not _body_claim_enum(row.composition_result, MemberCompositionResult) or row.summary_claim_kind is not None and not _body_claim_enum(row.summary_claim_kind, SummaryClaimKind):
                return False
            if not _body_claim_strings((row.summary_evidence_root,), optional=True):
                return False
        attachment = account.act_level_attachment
        if attachment is not None and (type(attachment) is not ActLevelAttachment or type(attachment.attached_occurrence_ids) is not tuple or type(attachment.attached_occurrence_evidence_roots) is not tuple or not _body_claim_strings((*attachment.attached_occurrence_ids, *attachment.attached_occurrence_evidence_roots, attachment.attachment_evidence_root))):
            return False
        grouping = account.grouping
        if type(grouping) is not GroupingArm or not _body_claim_enum(grouping.disposition, GroupingArmDisposition) or type(grouping.edges) is not tuple or type(grouping.atomic_groups) is not tuple:
            return False
        if not _body_claim_strings((grouping.grouping_evidence_root,), optional=True):
            return False
        coverages = account.empty_coverages if grouping.empty_coverage is None else (*account.empty_coverages, grouping.empty_coverage)
        for row in coverages:
            if type(row) is not EmptyClaimEvidenceCoverage or not _body_claim_strings((row.relation_id, row.empty_na_proposition_id, row.coverage_account_root, row.coverage_root)) or type(row.relevant_claim_count) is not int or type(row.blocking_unknown_count) is not int:
                return False
        for row in account.named_residuals:
            if type(row) is not NamedResidualRow or not _body_claim_strings((row.residual_id, row.relation_id, row.residual_root)) or not _body_claim_strings((row.locus_section_eid, row.atom_id), optional=True) or not _body_claim_enum(row.disposition_class, AtomDispositionKind):
                return False
        for row in account.span_disposition_records:
            if type(row) is not SpanRelationDispositionRecord or not _body_claim_enum(row.terminal, SpanDispositionTerminal) or type(row.blocks_relation) is not bool:
                return False
            if not _body_claim_strings((row.atom_id, row.relation_id, row.role, row.grammar_id, row.conclusion)) or not _body_claim_strings((row.retained_classification,), optional=True) or type(row.start) is not int or type(row.end) is not int:
                return False
        supersession = account.span_supersession
        if supersession is not None and (type(supersession) is not SpanSupersessionRecord or not _body_claim_strings((supersession.superseded_residual_id, supersession.relation_id, supersession.atom_id, supersession.grammar_id, supersession.terminal_id, supersession.retained_classification)) or type(supersession.start) is not int or type(supersession.end) is not int):
            return False
        return True
    except AttributeError:
        return False


def _check_original_body_claim_account(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    account: FragmentProgrammeClaimAccount,
    member_cut2: "FragmentElaborationComputation",
    original: "WholeWorkOriginalConsumption",
    *,
    source_bytes: bytes | None,
    completeness_account: "OriginalEnactmentSourceCompletenessAccount | None" = None,
    original_inputs: "_OriginalBodyInputs | None" = None,
) -> tuple[FpcpCheckViolation, ...]:
    if not _original_body_claim_species_holds(account):
        return (FpcpCheckViolation.BODY_MEMBER_GRAPH_MALFORMED,)
    if account.profile_id != FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V5:
        return (FpcpCheckViolation.SUBJECT_MISMATCH,)
    dependencies = _original_body_claim_dependencies(
        request, genesis, member_cut2, original, source_bytes=source_bytes,
        completeness_account=completeness_account, original_inputs=original_inputs,
    )
    proof = dependencies.proof_cut2
    if proof is None:
        return (FpcpCheckViolation.SUBJECT_MISMATCH,)
    baseline = _source_revision_rich_baseline(
        request, genesis, dependencies, cut2_account_root=proof.account.account_root,
        ordered_contribution_keys=proof.account.ordered_contribution_keys,
    )
    return _check_table_list_evidence_account(
        request, genesis, account, cut2_account_root=proof.account.account_root,
        ordered_contribution_keys=proof.account.ordered_contribution_keys,
        completeness_account=dependencies.j4, source_bytes=dependencies.source_bytes,
        dependencies=dependencies, composition_baseline=baseline,
        composition_profile=FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V5,
        inline=_source_revision_inline_overlay(request, baseline, dependencies),
        residual_obligations=dependencies.residual_obligations,
        member_cut2=member_cut2,
    )


def _compute_original_body_claims(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    member_cut2: "FragmentElaborationComputation",
    original: "WholeWorkOriginalConsumption",
    *,
    source_bytes: bytes | None,
    completeness_account: "OriginalEnactmentSourceCompletenessAccount | None" = None,
    original_inputs: "_OriginalBodyInputs | None" = None,
) -> FragmentProgrammeClaimComputation:
    account = _produce_original_body_claim_account(
        request, genesis, member_cut2, original, source_bytes=source_bytes,
        completeness_account=completeness_account, original_inputs=original_inputs,
    )
    violations = _check_original_body_claim_account(
        request, genesis, account, member_cut2, original, source_bytes=source_bytes,
        completeness_account=completeness_account, original_inputs=original_inputs,
    )
    if violations and account.outcome is FragmentProgrammeClaimOutcome.PRODUCED:
        account = replace(account, outcome=FragmentProgrammeClaimOutcome.CONTRADICTED)
        account = replace(account, account_root=_recomputed_account_root(account))
    subject = fpcp_checker_subject_root_for(
        account_root=account.account_root, request_root=request.request_root,
        int_p_bank_root=account.int_p_bank_root, cut2_account_root=account.cut2_account_root,
    )
    return FragmentProgrammeClaimComputation(
        profile_id=account.profile_id, account=account, checker_subject_root=subject,
        check_result_root=fpcp_check_result_root_for(subject_root=subject, verdict="fail" if violations else "pass", violations=violations),
        check_violations=violations,
    )


def _produce_source_revision_rich_account(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    *,
    cut2_account_root: str,
    ordered_contribution_keys: tuple[str, ...],
    completeness_account: "OriginalEnactmentSourceCompletenessAccount | None",
    source_bytes: bytes | None,
    active_profile: str = FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V3,
) -> FragmentProgrammeClaimAccount:
    """Exact-source successors using the existing semantic family owners.

    V3 transfers rich source coordinates only; V4 also transfers the complete
    canonical inline walk and its exact temporal supersession. Missing family
    proof preserves its blocking rows. Neither profile selects a source or
    grants readiness, origin, effective state or legal-value query authority.
    """
    dependencies = _source_revision_rich_dependencies(
        request, genesis,
        cut2_account_root=cut2_account_root,
        ordered_contribution_keys=ordered_contribution_keys,
        completeness_account=completeness_account, source_bytes=source_bytes,
    )
    if dependencies.diagnostics or dependencies.span_baseline is None:
        raise GridSourceUnavailableError("source_revision_binding_unavailable: INCOMPLETE")
    baseline = _source_revision_rich_baseline(
        request, genesis, dependencies,
        cut2_account_root=cut2_account_root,
        ordered_contribution_keys=ordered_contribution_keys,
    )
    return _produce_table_list_evidence_account(
        request, genesis,
        cut2_account_root=cut2_account_root,
        ordered_contribution_keys=ordered_contribution_keys,
        completeness_account=dependencies.j4, source_bytes=dependencies.source_bytes,
        dependencies=dependencies, composition_baseline=baseline,
        composition_profile=active_profile,
        inline=_source_revision_inline_overlay(request, baseline, dependencies) if active_profile == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4 else None,
        residual_obligations=dependencies.residual_obligations if active_profile == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4 else None,
    )


def _check_source_revision_rich_account(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    account: FragmentProgrammeClaimAccount,
    *,
    cut2_account_root: str,
    ordered_contribution_keys: tuple[str, ...],
    completeness_account: "OriginalEnactmentSourceCompletenessAccount | None",
    source_bytes: bytes | None,
) -> tuple[FpcpCheckViolation, ...]:
    """Receive every supplied claim against actual bytes and complete populations.

    Candidate subjects never choose either baseline. Family absence is honest
    only when its v2 rows remain blocking; legacy v2 proofs cannot be dropped.
    """
    dependencies = _source_revision_rich_dependencies(
        request, genesis,
        cut2_account_root=cut2_account_root,
        ordered_contribution_keys=ordered_contribution_keys,
        completeness_account=completeness_account, source_bytes=source_bytes,
    )
    span = dependencies.span_baseline
    if dependencies.diagnostics or span is None:
        return (FpcpCheckViolation.SUBJECT_MISMATCH,)
    baseline = _source_revision_rich_baseline(
        request, genesis, dependencies,
        cut2_account_root=cut2_account_root,
        ordered_contribution_keys=ordered_contribution_keys,
    )
    return _check_table_list_evidence_account(
        request, genesis, account,
        cut2_account_root=cut2_account_root,
        ordered_contribution_keys=ordered_contribution_keys,
        completeness_account=dependencies.j4,
        source_bytes=dependencies.source_bytes,
        dependencies=dependencies,
        composition_baseline=baseline,
        composition_profile=account.profile_id,
        inline=_source_revision_inline_overlay(request, baseline, dependencies) if account.profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4 else None,
        residual_obligations=dependencies.residual_obligations if account.profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4 else None,
    )


def _produce_j3_received_account(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    *,
    cut2_account_root: str,
    ordered_contribution_keys: tuple[str, ...],
    completeness_account: "OriginalEnactmentSourceCompletenessAccount | None",
    source_bytes: bytes | None,
) -> FragmentProgrammeClaimAccount:
    """Source-construction evidence assembled once under the readiness id.

    Both extension tuples stay on the account. The root domain is the
    readiness domain, not the source-construction domain and not an
    evidence-allowlist entry.
    """
    citation = _produce_preliminary_citation_account(
        request,
        genesis,
        cut2_account_root=cut2_account_root,
        ordered_contribution_keys=ordered_contribution_keys,
        completeness_account=completeness_account,
        source_bytes=source_bytes,
    )
    dispositions = _source_construction_disposition_rows(request, citation)
    return _assemble_fpcp_account(
        request,
        genesis,
        cut2_account_root=cut2_account_root,
        ordered_contribution_keys=ordered_contribution_keys,
        active_profile=(FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY),
        atoms=citation.coverage_atoms,
        occurrences=list(citation.temporal_occurrences),
        dispositions=list(dispositions),
        residuals=list(citation.named_residuals),
        span_records=citation.span_disposition_records,
        span_supersession=citation.span_supersession,
        table_extensions=citation.table_extensions,
        payment_list_extensions=citation.payment_list_extensions,
        heading_construction_rows=_heading_construction_projection(dispositions),
    )


def _check_j3_received_account(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    account: FragmentProgrammeClaimAccount,
    *,
    cut2_account_root: str,
    ordered_contribution_keys: tuple[str, ...],
    completeness_account: "OriginalEnactmentSourceCompletenessAccount | None",
    source_bytes: bytes | None,
) -> tuple[FpcpCheckViolation, ...]:
    """Rebuild the received account from citation rows and source bytes.

    Does not call ``_produce_j3_received_account``,
    ``_produce_source_construction_account``, or
    ``_mark_source_construction``.
    """
    citation = _produce_preliminary_citation_account(
        request,
        genesis,
        cut2_account_root=cut2_account_root,
        ordered_contribution_keys=ordered_contribution_keys,
        completeness_account=completeness_account,
        source_bytes=source_bytes,
    )
    dispositions = _source_construction_disposition_rows(request, citation)
    expected = _assemble_fpcp_account(
        request,
        genesis,
        cut2_account_root=cut2_account_root,
        ordered_contribution_keys=ordered_contribution_keys,
        active_profile=(FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY),
        atoms=citation.coverage_atoms,
        occurrences=list(citation.temporal_occurrences),
        dispositions=list(dispositions),
        residuals=list(citation.named_residuals),
        span_records=citation.span_disposition_records,
        span_supersession=citation.span_supersession,
        table_extensions=citation.table_extensions,
        payment_list_extensions=citation.payment_list_extensions,
        heading_construction_rows=_heading_construction_projection(dispositions),
    )
    if account != expected:
        return (FpcpCheckViolation.ACCOUNT_ROOT,)
    return ()


def _check_table_list_evidence_account(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    account: FragmentProgrammeClaimAccount,
    *,
    cut2_account_root: str,
    ordered_contribution_keys: tuple[str, ...],
    completeness_account: "OriginalEnactmentSourceCompletenessAccount | None",
    source_bytes: bytes | None,
    dependencies: _GridDependenciesV1 | None = None,
    composition_baseline: FragmentProgrammeClaimAccount | None = None,
    composition_profile: str = FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V3,
    inline: tuple[frozenset[str], SpanDispositionOverlayResult] | None = None,
    residual_obligations: tuple[NamedResidualRow, ...] | None = None,
    member_cut2: "FragmentElaborationComputation | None" = None,
) -> tuple[FpcpCheckViolation, ...]:
    """Canonical combined family receiver and complete enclosing-account check.

    Source3 calls only after reconstructing/checking source2 in the same
    immutable boundary. Its original span denominator is shared, not chosen
    by the candidate. Historical callers retain the explicit span-v1 route.
    """
    dependencies = dependencies or _grid_dependencies(request, source_bytes, completeness_account)
    baseline = (
        None
        if dependencies.source_bytes is None
        else dependencies.span_baseline or _span_table_baseline(
            request,
            genesis,
            cut2_account_root=cut2_account_root,
            ordered_contribution_keys=ordered_contribution_keys,
            dependencies=dependencies,
        )
    )
    inherited = (
        ()
        if baseline is None or composition_baseline is not None
        else check_fragment_programme_claims(
            request,
            genesis,
            baseline,
            cut2_account_root=cut2_account_root,
            ordered_contribution_keys=ordered_contribution_keys,
            completeness_account=dependencies.j4,
            source_bytes=dependencies.source_bytes,
        )
    )
    violations: list[FpcpCheckViolation] = []
    table_extensions = account.table_extensions
    list_extensions = account.payment_list_extensions
    table_malformed = type(table_extensions) is not tuple or any(
        type(e) is not GridEvidenceExtensionV1 or type(e.candidate) is not GridCandidateV1 for e in table_extensions
    )
    list_malformed = type(list_extensions) is not tuple or any(
        type(e) is not ListEvidenceExtensionV1 or type(e.candidate) is not ListCandidateV1 for e in list_extensions
    )
    if table_malformed or list_malformed:
        violations.append(FpcpCheckViolation.COMBINED_EVIDENCE_MALFORMED)
        if table_malformed:
            table_extensions = ()
        if list_malformed:
            list_extensions = ()
    if len(list_extensions) > 1:
        violations.append(FpcpCheckViolation.COMBINED_EVIDENCE_MALFORMED)
        list_extensions = ()
    population_violations = _grid_extension_population_violations(table_extensions)
    if population_violations:
        violations.extend(population_violations)
    if composition_baseline is not None and (
        any(e not in table_extensions for e in composition_baseline.table_extensions)
        or any(e not in list_extensions for e in composition_baseline.payment_list_extensions)
        or baseline is None
        or composition_baseline.coverage_atoms != baseline.coverage_atoms
    ):
        violations.append(FpcpCheckViolation.COMBINED_EVIDENCE_MALFORMED)
    subjects = tuple(
        e.candidate.subject
        for e in (*table_extensions, *list_extensions)
        if type(e.candidate) in (GridCandidateV1, ListCandidateV1) and type(e.candidate.subject) is GridSubjectV1
    )
    if subjects and any(s != subjects[0] for s in subjects[1:]):
        violations.append(FpcpCheckViolation.SUBJECT_MISMATCH)

    table_accepted: list[GridDecisionV1] = []
    list_accepted: list[ListDecisionV1] = []
    table_results: list[GridRelationResultV1] = []
    list_results: list[ListRelationResultV1] = []
    for extension in table_extensions:
        checked = _check_grid_candidate(
            request,
            baseline,
            extension.candidate,
            dependencies,
            extension,
            cut2_account_root=cut2_account_root,
            int_p_bank_root=genesis.bounded_plain_section_content_bank.bank_root,
            ordered_contribution_keys=ordered_contribution_keys,
        )
        table_results.extend(checked.relation_results)
        if not population_violations and not inherited and baseline is not None:
            table_accepted.extend(checked.expected_decisions)
    for extension in list_extensions:
        checked = _check_list_candidate(
            request,
            baseline,
            extension.candidate,
            dependencies,
            extension,
            cut2_account_root=cut2_account_root,
            int_p_bank_root=genesis.bounded_plain_section_content_bank.bank_root,
            ordered_contribution_keys=ordered_contribution_keys,
        )
        list_results.extend(checked.relation_results)
        if not inherited and baseline is not None:
            list_accepted.extend(checked.expected_decisions)

    table_keys = {(r.atom_id, r.relation_id) for d in table_accepted for r in d.records}
    list_keys = {(r.atom_id, r.relation_id) for d in list_accepted for r in d.records}
    if table_keys & list_keys:
        violations.append(FpcpCheckViolation.COMBINED_EVIDENCE_CONFLICT)

    violations = (
        list(_grid_outer_violations(tuple(table_results)))
        + list(_list_outer_violations(tuple(list_results)))
        + violations
        + list(inherited)
    )
    if GridDiagnosticV1.SOURCE_BINDING_MISMATCH in dependencies.diagnostics:
        violations.append(FpcpCheckViolation.SUBJECT_MISMATCH)

    readable_records = account.span_disposition_records if type(account.span_disposition_records) is tuple else ()
    try:
        _grid_require(type(account.span_disposition_records) is tuple)
        for record in readable_records:
            _grid_decode_span(_grid_span_projection(record))
    except GridEvidenceDecodeError:
        violations.insert(0, FpcpCheckViolation.COMBINED_EVIDENCE_MALFORMED)

    if baseline is None:
        if any(
            type(r) is SpanRelationDispositionRecord
            and type(r.grammar_id) is str
            and r.grammar_id == _PAYMENT_LIST_GRAMMAR
            and _list_record_favorable(r)
            for r in readable_records
        ):
            violations.append(FpcpCheckViolation.PAYMENT_LIST_FAVORABLE_WITHOUT_PROOF)
        if any(
            type(r) is SpanRelationDispositionRecord
            and type(r.grammar_id) is str
            and r.grammar_id == _GRANT_GRID_GRAMMAR
            and not r.blocks_relation
            for r in readable_records
        ):
            violations.append(FpcpCheckViolation.TABLE_FAVORABLE_WITHOUT_PROOF)
        if violations:
            return tuple(dict.fromkeys(violations))
        raise GridSourceUnavailableError("grid_dependency_unavailable: INCOMPLETE; actual baseline unavailable")

    hashable_table = tuple(e for e in table_extensions if type(e.extension_root) is str)
    hashable_list = tuple(e for e in list_extensions if type(e.extension_root) is str)
    merge_table = table_accepted
    merge_list = list_accepted
    if table_keys & list_keys:
        merge_table = []
        merge_list = []
    expected = _table_list_successor_account(
        request,
        genesis,
        baseline if composition_baseline is None else composition_baseline,
        hashable_table,
        hashable_list,
        tuple(merge_table),
        tuple(merge_list),
        active_profile=(
            FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_EVIDENCE
            if composition_baseline is None
            else composition_profile
        ),
        inline=inline, residual_obligations=residual_obligations, member_cut2=member_cut2,
    )
    if account.coverage_atoms != expected.coverage_atoms:
        violations.append(FpcpCheckViolation.HORIZON_MISMATCH)
    if (
        account.atom_dispositions != expected.atom_dispositions
        or account.span_disposition_records != expected.span_disposition_records
    ):
        violations.append(FpcpCheckViolation.ATOM_TOTALITY)
        expected_rows = {(r.atom_id, r.relation_id): r for r in expected.atom_dispositions}
        # Family attribution requires exact grammar (design §4.2.2). Match the
        # unavailable path: never invent TABLE from an untagged disposition,
        # and never treat a table-grammar span as list-favorable.
        table_span_without_proof = any(
            type(r) is SpanRelationDispositionRecord
            and r.grammar_id == _GRANT_GRID_GRAMMAR
            and not r.blocks_relation
            and r not in expected.span_disposition_records
            for r in readable_records
        )
        list_span_without_proof = any(
            type(r) is SpanRelationDispositionRecord
            and type(r.grammar_id) is str
            and r.grammar_id == _PAYMENT_LIST_GRAMMAR
            and _list_record_favorable(r)
            and r not in expected.span_disposition_records
            for r in readable_records
        )
        spans_by_key: dict[tuple[str, str], list[SpanRelationDispositionRecord]] = {}
        for record in readable_records:
            if type(record) is SpanRelationDispositionRecord:
                spans_by_key.setdefault((record.atom_id, record.relation_id), []).append(record)
        table_row_without_proof = False
        list_row_without_proof = False
        for row in account.atom_dispositions:
            if row.disposition in _BLOCKING_ATOM_DISPOSITIONS:
                continue
            actual = expected_rows.get((row.atom_id, row.relation_id))
            if actual is not None and actual.disposition not in _BLOCKING_ATOM_DISPOSITIONS:
                continue
            # Grammar alone is not a favorable claim (COMB-IMPL-FAV-2): require
            # the same nonblocking / list-favorable predicate on a readable span.
            span_key = (row.atom_id, row.relation_id)
            # The span index holds only keys with at least one readable span.
            key_spans = spans_by_key[span_key] if span_key in spans_by_key else []
            if any(
                type(span.grammar_id) is str and span.grammar_id == _GRANT_GRID_GRAMMAR and not span.blocks_relation
                for span in key_spans
            ):
                table_row_without_proof = True
            if any(
                type(span.grammar_id) is str
                and span.grammar_id == _PAYMENT_LIST_GRAMMAR
                and _list_record_favorable(span)
                for span in key_spans
            ):
                list_row_without_proof = True
        if table_span_without_proof or table_row_without_proof:
            violations.append(FpcpCheckViolation.TABLE_FAVORABLE_WITHOUT_PROOF)
        if list_span_without_proof or list_row_without_proof:
            violations.append(FpcpCheckViolation.PAYMENT_LIST_FAVORABLE_WITHOUT_PROOF)
    if (
        residual_obligations is None and any(r not in account.named_residuals for r in baseline.named_residuals)
        or residual_obligations is not None and (
            account.named_residuals != expected.named_residuals
            or account.span_supersession != expected.span_supersession
        )
    ):
        violations.append(FpcpCheckViolation.RESIDUAL_DROPPED)
    if (
        account.work_id,
        account.bound_bss_claim_root,
        account.bound_bss_source_set_root,
        account.int_p_bank_root,
        account.cut2_account_root,
        account.ordered_contribution_keys,
    ) != (
        expected.work_id,
        expected.bound_bss_claim_root,
        expected.bound_bss_source_set_root,
        expected.int_p_bank_root,
        expected.cut2_account_root,
        expected.ordered_contribution_keys,
    ):
        violations.append(FpcpCheckViolation.SUBJECT_MISMATCH)
    if account.grouping != expected.grouping or account.empty_coverages != expected.empty_coverages:
        violations.append(FpcpCheckViolation.EMPTY_COVERAGE_FORGED)
    if account.outcome != expected.outcome:
        violations.append(FpcpCheckViolation.OUTCOME_INCONSISTENT)
    if account != expected:
        violations.append(FpcpCheckViolation.ACCOUNT_ROOT)
    return tuple(dict.fromkeys(violations))


@dataclass(frozen=True, slots=True)
class CombinedCrosswalkRowV1:
    revision_id: str
    atom_id: str
    unit_id: str
    channel: str
    relation_id: str
    baseline_profile_id: str
    successor_profile_id: str
    baseline_disposition: AtomDispositionRow
    successor_disposition: AtomDispositionRow
    baseline_witness_root: str
    successor_witness_root: str
    baseline_span_records: tuple[SpanRelationDispositionRecord, ...]
    successor_span_records: tuple[SpanRelationDispositionRecord, ...]
    table_source_binding_root: str | None
    table_meaning_root: str | None
    table_producer_decision_root: str | None
    table_checker_root: str | None
    list_binding_root: str | None
    list_meaning_root: str | None
    list_producer_decision_root: str | None
    list_checker_root: str | None
    transition: Literal[
        "unchanged",
        "checked_table_successor",
        "checked_list_successor",
    ]


@dataclass(frozen=True, slots=True)
class CombinedCrosswalkV1:
    version: str
    baseline_coverage_root: str
    baseline_account_root: str
    successor_coverage_root: str
    successor_account_root: str
    selected_read_root: str
    exact_topology_root: str
    source_sha256: str
    rows: tuple[CombinedCrosswalkRowV1, ...]


def combined_table_list_evidence_crosswalk(
    request: FinlandEnactmentGenesisRequest,
    baseline: FragmentProgrammeClaimAccount,
    successor: FragmentProgrammeClaimAccount,
    *,
    source_bytes: bytes | None = None,
) -> CombinedCrosswalkV1:
    """Full qualification projection; callers must check both accounts first."""
    from lawvm.finland.exact_source_topology.check import check_finland_exact_source_topology

    _grid_require(baseline.profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_DISPOSITION)
    _grid_require(successor.profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_EVIDENCE)
    _grid_require(baseline.coverage_atoms == successor.coverage_atoms)
    before = {(r.atom_id, r.relation_id): r for r in baseline.atom_dispositions}
    after = {(r.atom_id, r.relation_id): r for r in successor.atom_dispositions}
    keys = tuple(
        (a.atom_id, relation)
        for a in baseline.coverage_atoms
        for relation in (
            TEMPORAL_APPLICABILITY_POPULATION,
            GENESIS_GROUPING_DEPENDENCY_POPULATION,
        )
    )
    _grid_require(
        len(before) == len(baseline.atom_dispositions) == len(keys) == len(after) == len(successor.atom_dispositions)
    )
    _grid_require(set(before) == set(after) == set(keys))
    table_provenance: dict[tuple[str, str], tuple[GridEvidenceExtensionV1, str]] = {}
    for extension in successor.table_extensions:
        for decision, decision_root in zip(extension.candidate.decisions, extension.decision_roots, strict=True):
            for record in decision.records:
                key = (record.atom_id, record.relation_id)
                _grid_require(key not in table_provenance)
                table_provenance[key] = (extension, decision_root)
    list_provenance: dict[tuple[str, str], tuple[ListEvidenceExtensionV1, str]] = {}
    for extension in successor.payment_list_extensions:
        for decision, decision_root in zip(extension.candidate.decisions, extension.decision_roots, strict=True):
            for record in decision.records:
                key = (record.atom_id, record.relation_id)
                _grid_require(key not in list_provenance)
                _grid_require(key not in table_provenance)
                list_provenance[key] = (extension, decision_root)
    rows: list[CombinedCrosswalkRowV1] = []
    for atom in baseline.coverage_atoms:
        for relation in (
            TEMPORAL_APPLICABILITY_POPULATION,
            GENESIS_GROUPING_DEPENDENCY_POPULATION,
        ):
            key = (atom.atom_id, relation)
            old_spans = tuple(r for r in baseline.span_disposition_records if (r.atom_id, r.relation_id) == key)
            new_spans = tuple(r for r in successor.span_disposition_records if (r.atom_id, r.relation_id) == key)
            changed = before[key] != after[key] or old_spans != new_spans
            table_ev = table_provenance.get(key)
            list_ev = list_provenance.get(key)
            _grid_require(not (table_ev is not None and list_ev is not None))
            if changed:
                _grid_require((table_ev is not None) ^ (list_ev is not None))
            else:
                _grid_require(table_ev is None and list_ev is None)
            if table_ev is not None:
                transition: Literal[
                    "unchanged",
                    "checked_table_successor",
                    "checked_list_successor",
                ] = "checked_table_successor"
                table_roots = (
                    table_ev[0].source_binding_root,
                    table_ev[0].meaning_root,
                    table_ev[1],
                    table_ev[0].checker_root,
                )
                list_roots = (None, None, None, None)
            elif list_ev is not None:
                transition = "checked_list_successor"
                table_roots = (None, None, None, None)
                list_roots = (
                    list_ev[0].binding_root,
                    list_ev[0].meaning_root,
                    list_ev[1],
                    list_ev[0].checker_root,
                )
            else:
                transition = "unchanged"
                table_roots = (None, None, None, None)
                list_roots = (None, None, None, None)
            rows.append(
                CombinedCrosswalkRowV1(
                    atom.revision_id,
                    atom.atom_id,
                    atom.unit_id,
                    str(atom.channel),
                    relation,
                    baseline.profile_id,
                    successor.profile_id,
                    before[key],
                    after[key],
                    before[key].witness_root,
                    after[key].witness_root,
                    old_spans,
                    new_spans,
                    table_roots[0],
                    table_roots[1],
                    table_roots[2],
                    table_roots[3],
                    list_roots[0],
                    list_roots[1],
                    list_roots[2],
                    list_roots[3],
                    transition,
                )
            )
    revisions = {a.revision_id for a in baseline.coverage_atoms}
    byte_rows = tuple(r for r in request.exact_source_topology.request.owned_byte_rows if r.revision_id in revisions)
    _grid_require(len(byte_rows) == 1)
    raw = byte_rows[0].owned_bytes if source_bytes is None else source_bytes
    _grid_require(raw == byte_rows[0].owned_bytes)
    _grid_require(
        not check_finland_exact_source_topology(request.exact_source_topology.request, request.exact_source_topology).violations
    )
    _grid_require(request.bound_topology_root == request.exact_source_topology.topology_root)
    j4 = _completeness_account_for_span_inputs(raw)
    _grid_require(j4 is not None and j4.selected_read_root is not None)
    if j4 is None or j4.selected_read_root is None:
        raise GridEvidenceDecodeError("source_read_required")
    topology_root = j4.exact_topology_root if j4.exact_topology_root is not None else request.bound_topology_root
    _grid_require(topology_root is not None)
    if topology_root is None:
        raise GridEvidenceDecodeError("source_topology_required")
    return CombinedCrosswalkV1(
        "fi.fpcp.table_list_crosswalk.v1",
        baseline.coverage_account_root,
        baseline.account_root,
        successor.coverage_account_root,
        successor.account_root,
        j4.selected_read_root,
        topology_root,
        hashlib.sha256(raw).hexdigest(),
        tuple(rows),
    )


class CombinedCrosswalkRowProjection(TypedDict):
    revision_id: str
    atom_id: str
    unit_id: str
    channel: str
    relation_id: str
    baseline_profile_id: str
    successor_profile_id: str
    baseline_disposition: dict[str, object]
    successor_disposition: dict[str, object]
    baseline_witness_root: str
    successor_witness_root: str
    baseline_span_records: list[dict[str, object]]
    successor_span_records: list[dict[str, object]]
    table_source_binding_root: str | None
    table_meaning_root: str | None
    table_producer_decision_root: str | None
    table_checker_root: str | None
    list_binding_root: str | None
    list_meaning_root: str | None
    list_producer_decision_root: str | None
    list_checker_root: str | None
    transition: str


class CombinedTableListEvidenceCrosswalkProjection(TypedDict):
    version: str
    baseline_coverage_root: str
    baseline_account_root: str
    successor_coverage_root: str
    successor_account_root: str
    selected_read_root: str
    exact_topology_root: str
    source_sha256: str
    rows: list[CombinedCrosswalkRowProjection]


def combined_table_list_evidence_crosswalk_projection(
    row: CombinedCrosswalkV1,
) -> CombinedTableListEvidenceCrosswalkProjection:
    return {
        "version": row.version,
        "baseline_coverage_root": row.baseline_coverage_root,
        "baseline_account_root": row.baseline_account_root,
        "successor_coverage_root": row.successor_coverage_root,
        "successor_account_root": row.successor_account_root,
        "selected_read_root": row.selected_read_root,
        "exact_topology_root": row.exact_topology_root,
        "source_sha256": row.source_sha256,
        "rows": [
            {
                "revision_id": r.revision_id,
                "atom_id": r.atom_id,
                "unit_id": r.unit_id,
                "channel": r.channel,
                "relation_id": r.relation_id,
                "baseline_profile_id": r.baseline_profile_id,
                "successor_profile_id": r.successor_profile_id,
                "baseline_disposition": _grid_row_projection(r.baseline_disposition),
                "successor_disposition": _grid_row_projection(r.successor_disposition),
                "baseline_witness_root": r.baseline_witness_root,
                "successor_witness_root": r.successor_witness_root,
                "baseline_span_records": [_grid_span_projection(s) for s in r.baseline_span_records],
                "successor_span_records": [_grid_span_projection(s) for s in r.successor_span_records],
                "table_source_binding_root": r.table_source_binding_root,
                "table_meaning_root": r.table_meaning_root,
                "table_producer_decision_root": r.table_producer_decision_root,
                "table_checker_root": r.table_checker_root,
                "list_binding_root": r.list_binding_root,
                "list_meaning_root": r.list_meaning_root,
                "list_producer_decision_root": r.list_producer_decision_root,
                "list_checker_root": r.list_checker_root,
                "transition": r.transition,
            }
            for r in row.rows
        ],
    }


def check_combined_table_list_evidence_crosswalk(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    baseline: FragmentProgrammeClaimAccount,
    successor: FragmentProgrammeClaimAccount,
    crosswalk: CombinedCrosswalkV1,
    *,
    source_bytes: bytes | None = None,
) -> tuple[FpcpCheckViolation, ...]:
    """Verify both owning accounts and the entire ordered review projection."""
    violations = list(
        check_fragment_programme_claims(
            request,
            genesis,
            baseline,
            cut2_account_root=baseline.cut2_account_root,
            ordered_contribution_keys=baseline.ordered_contribution_keys,
            source_bytes=source_bytes,
        )
    )
    violations.extend(
        check_fragment_programme_claims(
            request,
            genesis,
            successor,
            cut2_account_root=baseline.cut2_account_root,
            ordered_contribution_keys=baseline.ordered_contribution_keys,
            source_bytes=source_bytes,
        )
    )
    if violations:
        return tuple(dict.fromkeys(violations))
    try:
        expected = combined_table_list_evidence_crosswalk(request, baseline, successor, source_bytes=source_bytes)
    except GridEvidenceDecodeError:
        return (FpcpCheckViolation.COMBINED_EVIDENCE_MALFORMED,)
    if crosswalk != expected:
        return (FpcpCheckViolation.COMBINED_EVIDENCE_MALFORMED,)
    return ()


@dataclass(frozen=True, slots=True)
class ListCrosswalkRowV1:
    revision_id: str
    atom_id: str
    unit_id: str
    channel: str
    relation_id: str
    baseline_profile_id: str
    successor_profile_id: str
    baseline_disposition: AtomDispositionRow
    successor_disposition: AtomDispositionRow
    baseline_witness_root: str
    successor_witness_root: str
    baseline_span_records: tuple[SpanRelationDispositionRecord, ...]
    successor_span_records: tuple[SpanRelationDispositionRecord, ...]
    binding_root: str | None
    meaning_root: str | None
    producer_decision_root: str | None
    checker_root: str | None
    transition: Literal["unchanged", "checked_list_successor"]


@dataclass(frozen=True, slots=True)
class ListCrosswalkV1:
    version: str
    baseline_coverage_root: str
    baseline_account_root: str
    successor_coverage_root: str
    successor_account_root: str
    selected_read_root: str
    exact_topology_root: str
    source_sha256: str
    rows: tuple[ListCrosswalkRowV1, ...]


def payment_list_evidence_crosswalk(
    request: FinlandEnactmentGenesisRequest,
    baseline: FragmentProgrammeClaimAccount,
    successor: FragmentProgrammeClaimAccount,
    *,
    source_bytes: bytes | None = None,
) -> ListCrosswalkV1:
    """Full qualification projection; callers must check both accounts first."""
    from lawvm.finland.exact_source_topology.check import check_finland_exact_source_topology

    _grid_require(baseline.profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_DISPOSITION)
    _grid_require(successor.profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_PAYMENT_LIST_EVIDENCE)
    _grid_require(baseline.coverage_atoms == successor.coverage_atoms)
    before = {(r.atom_id, r.relation_id): r for r in baseline.atom_dispositions}
    after = {(r.atom_id, r.relation_id): r for r in successor.atom_dispositions}
    keys = tuple(
        (a.atom_id, relation)
        for a in baseline.coverage_atoms
        for relation in (TEMPORAL_APPLICABILITY_POPULATION, GENESIS_GROUPING_DEPENDENCY_POPULATION)
    )
    _grid_require(
        len(before) == len(baseline.atom_dispositions) == len(keys) == len(after) == len(successor.atom_dispositions)
    )
    _grid_require(set(before) == set(after) == set(keys))
    provenance: dict[tuple[str, str], tuple[ListEvidenceExtensionV1, str]] = {}
    for extension in successor.payment_list_extensions:
        for decision, decision_root in zip(extension.candidate.decisions, extension.decision_roots, strict=True):
            for record in decision.records:
                key = (record.atom_id, record.relation_id)
                _grid_require(key not in provenance)
                provenance[key] = (extension, decision_root)
    rows: list[ListCrosswalkRowV1] = []
    for atom in baseline.coverage_atoms:
        for relation in (TEMPORAL_APPLICABILITY_POPULATION, GENESIS_GROUPING_DEPENDENCY_POPULATION):
            key = (atom.atom_id, relation)
            old_spans = tuple(r for r in baseline.span_disposition_records if (r.atom_id, r.relation_id) == key)
            new_spans = tuple(r for r in successor.span_disposition_records if (r.atom_id, r.relation_id) == key)
            changed = before[key] != after[key] or old_spans != new_spans
            evidence = provenance.get(key)
            _grid_require(not changed or evidence is not None)
            roots = None if not changed else evidence
            rows.append(
                ListCrosswalkRowV1(
                    atom.revision_id,
                    atom.atom_id,
                    atom.unit_id,
                    str(atom.channel),
                    relation,
                    baseline.profile_id,
                    successor.profile_id,
                    before[key],
                    after[key],
                    before[key].witness_root,
                    after[key].witness_root,
                    old_spans,
                    new_spans,
                    None if roots is None else roots[0].binding_root,
                    None if roots is None else roots[0].meaning_root,
                    None if roots is None else roots[1],
                    None if roots is None else roots[0].checker_root,
                    "checked_list_successor" if changed else "unchanged",
                )
            )
    # Source context belongs to the actual read/topology owners, including a
    # fresh contradicted J4 read for an unsupported changed source. An extension
    # is optional evidence and cannot supply the enclosing source authority.
    revisions = {a.revision_id for a in baseline.coverage_atoms}
    byte_rows = tuple(r for r in request.exact_source_topology.request.owned_byte_rows if r.revision_id in revisions)
    _grid_require(len(byte_rows) == 1)
    raw = byte_rows[0].owned_bytes if source_bytes is None else source_bytes
    _grid_require(raw == byte_rows[0].owned_bytes)
    _grid_require(
        not check_finland_exact_source_topology(request.exact_source_topology.request, request.exact_source_topology).violations
    )
    _grid_require(request.bound_topology_root == request.exact_source_topology.topology_root)
    j4 = _completeness_account_for_span_inputs(raw)
    _grid_require(j4 is not None and j4.selected_read_root is not None)
    if j4 is None or j4.selected_read_root is None:
        raise GridEvidenceDecodeError("source_read_required")
    topology_root = j4.exact_topology_root if j4.exact_topology_root is not None else request.bound_topology_root
    _grid_require(topology_root is not None)
    if topology_root is None:
        raise GridEvidenceDecodeError("source_topology_required")
    return ListCrosswalkV1(
        "fi.fpcp.payment_list_crosswalk.v1",
        baseline.coverage_account_root,
        baseline.account_root,
        successor.coverage_account_root,
        successor.account_root,
        j4.selected_read_root,
        topology_root,
        hashlib.sha256(raw).hexdigest(),
        tuple(rows),
    )


class PaymentListCrosswalkRowProjection(TypedDict):
    revision_id: str
    atom_id: str
    unit_id: str
    channel: str
    relation_id: str
    baseline_profile_id: str
    successor_profile_id: str
    baseline_disposition: dict[str, object]
    successor_disposition: dict[str, object]
    baseline_witness_root: str
    successor_witness_root: str
    baseline_span_records: list[dict[str, object]]
    successor_span_records: list[dict[str, object]]
    binding_root: str | None
    meaning_root: str | None
    producer_decision_root: str | None
    checker_root: str | None
    transition: str


class PaymentListEvidenceCrosswalkProjection(TypedDict):
    version: str
    baseline_coverage_root: str
    baseline_account_root: str
    successor_coverage_root: str
    successor_account_root: str
    selected_read_root: str
    exact_topology_root: str
    source_sha256: str
    rows: list[PaymentListCrosswalkRowProjection]


def payment_list_evidence_crosswalk_projection(
    row: ListCrosswalkV1,
) -> PaymentListEvidenceCrosswalkProjection:
    return {
        "version": row.version,
        "baseline_coverage_root": row.baseline_coverage_root,
        "baseline_account_root": row.baseline_account_root,
        "successor_coverage_root": row.successor_coverage_root,
        "successor_account_root": row.successor_account_root,
        "selected_read_root": row.selected_read_root,
        "exact_topology_root": row.exact_topology_root,
        "source_sha256": row.source_sha256,
        "rows": [
            {
                "revision_id": r.revision_id,
                "atom_id": r.atom_id,
                "unit_id": r.unit_id,
                "channel": r.channel,
                "relation_id": r.relation_id,
                "baseline_profile_id": r.baseline_profile_id,
                "successor_profile_id": r.successor_profile_id,
                "baseline_disposition": _grid_row_projection(r.baseline_disposition),
                "successor_disposition": _grid_row_projection(r.successor_disposition),
                "baseline_witness_root": r.baseline_witness_root,
                "successor_witness_root": r.successor_witness_root,
                "baseline_span_records": [_grid_span_projection(s) for s in r.baseline_span_records],
                "successor_span_records": [_grid_span_projection(s) for s in r.successor_span_records],
                "binding_root": r.binding_root,
                "meaning_root": r.meaning_root,
                "producer_decision_root": r.producer_decision_root,
                "checker_root": r.checker_root,
                "transition": r.transition,
            }
            for r in row.rows
        ],
    }


def check_payment_list_evidence_crosswalk(
    request: FinlandEnactmentGenesisRequest,
    genesis: FinlandEnactmentGenesisComputation,
    baseline: FragmentProgrammeClaimAccount,
    successor: FragmentProgrammeClaimAccount,
    crosswalk: ListCrosswalkV1,
    *,
    source_bytes: bytes | None = None,
) -> tuple[FpcpCheckViolation, ...]:
    """Verify both owning accounts and the entire ordered review projection."""
    violations = list(
        check_fragment_programme_claims(
            request,
            genesis,
            baseline,
            cut2_account_root=baseline.cut2_account_root,
            ordered_contribution_keys=baseline.ordered_contribution_keys,
            source_bytes=source_bytes,
        )
    )
    violations.extend(
        check_fragment_programme_claims(
            request,
            genesis,
            successor,
            cut2_account_root=baseline.cut2_account_root,
            ordered_contribution_keys=baseline.ordered_contribution_keys,
            source_bytes=source_bytes,
        )
    )
    if violations:
        return tuple(dict.fromkeys(violations))
    try:
        expected = payment_list_evidence_crosswalk(request, baseline, successor, source_bytes=source_bytes)
    except GridEvidenceDecodeError:
        return (FpcpCheckViolation.PAYMENT_LIST_EVIDENCE_MALFORMED,)
    if crosswalk != expected:
        return (FpcpCheckViolation.PAYMENT_LIST_EVIDENCE_MALFORMED,)
    return ()


# Source-to-documentary values extend the same exact-source constructions.
# They are neither old T/G retained IDs nor a full source-regime/authority law.
@dataclass(frozen=True, slots=True)
class WorkTitleEvidence:
    title: str


class SignatoryFieldKind(StrEnum):
    ROLE = "role"
    PERSON = "person"


@dataclass(frozen=True, slots=True)
class SignatoryEvidence:
    kind: SignatoryFieldKind
    text: str


@dataclass(frozen=True, slots=True)
class OriginalFrbrUriIdentity:
    """Declared canonical FRBR/ELI URI at a level - a URI statement,
    not a printed year/number or legal-identity attestation."""

    level: str
    role: str


@dataclass(frozen=True, slots=True)
class OriginalFrbrDateDeclaration:
    """Declared lifecycle date label at a FRBR level - a metadata
    statement about the URI level, not printed date or legal time."""

    level: str
    name: str


@dataclass(frozen=True, slots=True)
class OriginalExpressionElementId:
    """The element's declared unique identifier within this expression -
    the account's own coordinate basis, not legal meaning."""

    eid: str


@dataclass(frozen=True, slots=True)
class PreliminaryCitationEvidence:
    reference: PreparatoryReference


DocumentaryEvidence = (FurnitureDocumentaryEvidence | WorkTitleEvidence | SignatoryEvidence
                       | PreliminaryCitationEvidence | OriginalFrbrUriIdentity
                       | OriginalFrbrDateDeclaration | OriginalExpressionElementId
                       | ReusableDocumentIdentityEvidence | ReusableSigningIssuanceEvidence)

# Boundary-local source applicability, not a retained account or authority.
type _DeclaredDocumentaryFieldKind = Literal["work_title", "role", "person"]


def _declared_documentary_field_slots(
    units: dict[str, FinlandFrozenSyntaxUnit],
    parents: dict[str, FinlandFrozenSyntaxUnit],
    *, work_id: str,
) -> dict[str, _DeclaredDocumentaryFieldKind]:
    """Read the bounded Finlex declared-field frames once from original syntax.

    Values remain source statements, never office identity, legal authority,
    no-T/G classifications or a source-regime adequacy decision. Candidate
    fields do not participate in this original applicability population. The
    enclosing package owner already received this exact member's XML role,
    work/expression and bytes; this private read adds the field-frame law.
    """
    def named(unit: FinlandFrozenSyntaxUnit, name: str) -> bool:
        return (unit.kind is FrozenSyntaxUnitKind.ELEMENT
                and unit.namespace_uri == AKN_NS and unit.local_name == name)

    def white(text: str | None) -> bool:
        return text is None or text.isspace() or text == ""

    def unmodified(unit: FinlandFrozenSyntaxUnit) -> bool:
        return not unit.attributes and white(unit.text) and white(unit.tail)

    def wrapper(unit: FinlandFrozenSyntaxUnit, name: str) -> bool:
        attrs = dict(unit.attributes)
        return (named(unit, "hcontainer") and attrs.get("name") == name
                and set(attrs) <= {"name", "{http://data.finlex.fi/schema/finlex}outline"}
                and white(unit.text) and white(unit.tail))

    roots = tuple(unit for unit in units.values() if unit.unit_id not in parents and named(unit, "akomaNtoso"))
    if len(roots) != 1 or not unmodified(roots[0]) or len(roots[0].children) != 1:
        return {}
    root = roots[0]
    acts = tuple(unit for unit in root.children if named(unit, "act"))
    if (len(acts) != 1 or acts[0].attributes != (("contains", "originalVersion"), ("name", "main"))
        or not white(acts[0].text) or not white(acts[0].tail)):
        return {}
    act = acts[0]
    fields: dict[str, _DeclaredDocumentaryFieldKind] = {}
    prefaces = tuple(unit for unit in act.children if named(unit, "preface"))
    if len(prefaces) == 1:
        preface = prefaces[0]
        if unmodified(preface) and len(preface.children) == 1:
            paragraph = preface.children[0]
            if named(paragraph, "p") and unmodified(paragraph) and len(paragraph.children) == 2:
                number, title = paragraph.children
                year, separator, work_number = work_id.partition("/")
                if (separator and named(number, "docNumber") and named(title, "docTitle")
                    and not number.attributes and not title.attributes
                    and not number.children and not title.children
                    and number.text == f"{work_number}/{year}"
                    and white(number.tail) and white(title.tail)
                    and title.text is not None and not white(title.text)):
                    fields[title.unit_id] = "work_title"
    bodies = tuple(unit for unit in act.children if named(unit, "body"))
    if len(bodies) != 1 or not unmodified(bodies[0]):
        return fields
    for conclusions in bodies[0].children:
        if not wrapper(conclusions, "conclusions"):
            continue
        for signatures in conclusions.children:
            if not wrapper(signatures, "signatures") or len(signatures.children) != 1:
                continue
            content = signatures.children[0]
            if (not named(content, "content") or not unmodified(content)
                or any(not named(child, "p") for child in content.children)):
                continue
            for paragraph in content.children:
                if (not unmodified(paragraph) or not paragraph.children
                    or any(not named(child, "signature") for child in paragraph.children)):
                    continue
                for signature in paragraph.children:
                    if not unmodified(signature) or len(signature.children) != 2:
                        continue
                    role, person = signature.children
                    if (not named(role, "role") or not named(person, "person")
                        or role.children or person.children
                        or role.attributes != (("refersTo", ""),) or person.attributes != (("refersTo", ""),)
                        or role.text is None or white(role.text) or person.text is None or white(person.text)
                        or not white(role.tail) or not white(person.tail)):
                        continue
                    fields[role.unit_id] = "role"
                    fields[person.unit_id] = "person"
    return fields


def _propose_declared_documentary_field(
    kind: _DeclaredDocumentaryFieldKind, text: str,
) -> WorkTitleEvidence | SignatoryEvidence:
    return WorkTitleEvidence(text) if kind == "work_title" else SignatoryEvidence(SignatoryFieldKind(kind), text)


def _check_declared_documentary_field(
    kind: _DeclaredDocumentaryFieldKind, text: str, value: DocumentaryEvidence | None,
) -> DocumentaryCheckResult:
    """Compare a supplied field directly to this freshly read original slot."""
    if not documentary_evidence_species_holds(value):
        return DocumentaryCheckResult.MISMATCH
    matches = (type(value) is WorkTitleEvidence and value.title == text
               if kind == "work_title" else
               type(value) is SignatoryEvidence and value.kind.value == kind and value.text == text)
    return DocumentaryCheckResult.MATCHES if matches else DocumentaryCheckResult.MISMATCH


class _UnvalidatedDocumentaryEvidence(Protocol):
    """A supplied value at the documentary-evidence receiving boundary."""


def documentary_evidence_species_holds(
    value: _UnvalidatedDocumentaryEvidence,
) -> TypeIs[DocumentaryEvidence]:
    """Close the supplied evidence graph before comparison or source checking."""
    try:
        if furniture_documentary_species_holds(value):
            return True
        if reusable_documentary_evidence_species_holds(value):
            return True
        if type(value) is WorkTitleEvidence:
            return type(value.title) is str
        if type(value) is SignatoryEvidence:
            return type(value.text) is str and any(value.kind is kind for kind in SignatoryFieldKind)
        if type(value) is OriginalFrbrUriIdentity:
            return type(value.level) is str and type(value.role) is str
        if type(value) is OriginalFrbrDateDeclaration:
            return type(value.level) is str and type(value.name) is str
        if type(value) is OriginalExpressionElementId:
            return type(value.eid) is str and bool(value.eid)
        if type(value) is PreliminaryCitationEvidence:
            ref = value.reference
            return (
                type(ref) is PreparatoryReference
                and all(type(item) is str for item in (ref.source_statute_id, ref.raw_text))
                and all(item is None or type(item) is str for item in (
                    ref.canonical_id, ref.committee_abbrev, ref.eu_form, ref.celex,
                    ref.oj_series, ref.source_span_file,
                ))
                and all(item is None or type(item) is int for item in (
                    ref.he_year, ref.he_number, ref.eu_number, ref.eu_year, ref.oj_number,
                    ref.oj_page, ref.source_span_byte_offset, ref.source_span_byte_len,
                ))
                and (ref.oj_date is None or type(ref.oj_date) is date)
                and any(ref.kind is kind for kind in PreparatoryReferenceKind)
                and any(ref.confidence is confidence for confidence in PreparatoryReferenceConfidence)
                and type(ref.valid_at_interval) is tuple and len(ref.valid_at_interval) == 2
                and all(item is None or type(item) is date for item in ref.valid_at_interval)
            )
    except AttributeError:
        return False
    return False


def _nonfurniture_documentary_context_holds(
    units: dict[str, FinlandFrozenSyntaxUnit],
    parents: dict[str, FinlandFrozenSyntaxUnit],
    unit_id: str,
) -> bool:
    if unit_id == _WORK_TITLE_UNIT:
        slots = ((unit_id, "docTitle"), (_WORK_TITLE_NUMBER_UNIT, "docNumber"))
    elif unit_id == _PRELIMINARY_CITATION_UNIT:
        slots = ((unit_id, "p"),)
    else:
        local_name = next((name for pin_unit, name, _text, _identity in _SIGNATORY_IDENTITY_PINS if pin_unit == unit_id), None)
        if local_name is None:
            return False
        slots = ((unit_id, local_name), (_SIGNATORY_PLACE_DATE_UNIT, "p"))
    return furniture_source._documentary_expanded_context_holds(units, parents, slots)


def propose_documentary_evidence_in_units(
    units: dict[str, FinlandFrozenSyntaxUnit],
    *, unit_id: str, section_eid: str | None, channel: CoverageChannel,
    text: str, work_id: str, revision_id: str,
    _source_parents: dict[str, FinlandFrozenSyntaxUnit] | None = None,
) -> DocumentaryEvidence | None:
    """Nominate exact-source or reusable documentary values for source atoms.

    The exact 2023/127 qualification runs first so its typed furniture evidence
    is unchanged. The reusable shape-keyed families then handle other works
    without a statute-id dispatch.
    """
    if section_eid is not None or channel is not CoverageChannel.ELEMENT_TEXT:
        return None
    parents = _syntax_parents(units) if _source_parents is None else _source_parents
    if _admits_original_source(work_id, revision_id):
        other = _propose_nonfield_documentary_evidence_in_units(
            units, unit_id=unit_id, text=text, work_id=work_id, revision_id=revision_id, _source_parents=parents,
        )
        if other is not None:
            return other
        if _nonfurniture_documentary_context_holds(units, parents, unit_id):
            title = _work_title_source_leaf(units, unit_id=unit_id, section_eid=section_eid, channel=channel, text=text, _source_parents=parents)
            if title is not None:
                return WorkTitleEvidence(text)
            signatory = _signatory_source_leaf(units, unit_id=unit_id, section_eid=section_eid, channel=channel, text=text, _source_parents=parents)
            if signatory is not None:
                return SignatoryEvidence(SignatoryFieldKind(signatory[0].local_name), text)
    return propose_reusable_documentary_evidence_in_units(
        units,
        unit_id=unit_id,
        section_eid=section_eid,
        channel=channel,
        text=text,
        work_id=work_id,
        _source_parents=parents,
    )


def check_documentary_evidence_in_units(
    units: dict[str, FinlandFrozenSyntaxUnit], value: DocumentaryEvidence | None,
    *, unit_id: str, section_eid: str | None, channel: CoverageChannel,
    text: str, work_id: str, revision_id: str,
    _source_parents: dict[str, FinlandFrozenSyntaxUnit] | None = None,
) -> DocumentaryCheckResult:
    """Receive the value against original whole-atom frame and parser slots.

    No documentary proposer or old no-T/G ID adapter is called. Missing or
    wrong evidence for an applicable source atom is a mismatch, not an opt-out.
    Signing and stated identity/authority remain documentary, not legal time,
    real-world office identity, delegation validity or a legal-state member.
    """
    if section_eid is not None or channel is not CoverageChannel.ELEMENT_TEXT:
        return DocumentaryCheckResult.NOT_APPLICABLE
    parents = _syntax_parents(units) if _source_parents is None else _source_parents
    if _admits_original_source(work_id, revision_id):
        other = _check_nonfield_documentary_evidence_in_units(
            units, value,
            unit_id=unit_id, text=text, work_id=work_id, revision_id=revision_id, _source_parents=parents,
        )
        if other is not DocumentaryCheckResult.NOT_APPLICABLE:
            return other
        if _nonfurniture_documentary_context_holds(units, parents, unit_id):
            matches = False
            title = _work_title_source_leaf(units, unit_id=unit_id, section_eid=section_eid, channel=channel, text=text, _source_parents=parents)
            if title is not None:
                matches = type(value) is WorkTitleEvidence and documentary_evidence_species_holds(value) and value.title == title.text
            else:
                signatory = _signatory_source_leaf(units, unit_id=unit_id, section_eid=section_eid, channel=channel, text=text, _source_parents=parents)
                if signatory is not None:
                    matches = (
                        type(value) is SignatoryEvidence and documentary_evidence_species_holds(value)
                        and value.kind.value == signatory[0].local_name and value.text == signatory[0].text
                    )
                else:
                    return DocumentaryCheckResult.NOT_APPLICABLE
            return DocumentaryCheckResult.MATCHES if matches else DocumentaryCheckResult.MISMATCH
    checked = check_reusable_documentary_evidence_in_units(
        units,
        value,
        unit_id=unit_id,
        section_eid=section_eid,
        channel=channel,
        text=text,
        work_id=work_id,
        _source_parents=parents,
    )
    if checked is None:
        return DocumentaryCheckResult.NOT_APPLICABLE
    return DocumentaryCheckResult.MATCHES if checked else DocumentaryCheckResult.MISMATCH


def _propose_nonfield_documentary_evidence_in_units(
    units: dict[str, FinlandFrozenSyntaxUnit],
    *, unit_id: str, text: str, work_id: str, revision_id: str,
    _source_parents: dict[str, FinlandFrozenSyntaxUnit],
) -> FurnitureDocumentaryEvidence | PreliminaryCitationEvidence | None:
    """Other explicitly exact-source families; no title/signatory recovery."""
    if not _admits_original_source(work_id, revision_id):
        return None
    furniture = propose_furniture_documentary_evidence(
        units, unit_id=unit_id, text=text, work_id=work_id, revision_id=revision_id, _source_parents=_source_parents,
    )
    if furniture is not None:
        return furniture
    if unit_id != _PRELIMINARY_CITATION_UNIT or not _nonfurniture_documentary_context_holds(units, _source_parents, unit_id):
        return None
    reference = _preliminary_source_reference(
        units, unit_id=unit_id, section_eid=None, channel=CoverageChannel.ELEMENT_TEXT,
        text=text, _source_parents=_source_parents,
    )
    return None if reference is None else PreliminaryCitationEvidence(reference)


def _check_nonfield_documentary_evidence_in_units(
    units: dict[str, FinlandFrozenSyntaxUnit], value: DocumentaryEvidence | None,
    *, unit_id: str, text: str, work_id: str, revision_id: str,
    _source_parents: dict[str, FinlandFrozenSyntaxUnit],
) -> DocumentaryCheckResult:
    if not _admits_original_source(work_id, revision_id):
        return DocumentaryCheckResult.NOT_APPLICABLE
    furniture = check_furniture_documentary_evidence(
        units, value if furniture_documentary_species_holds(value) else None,
        unit_id=unit_id, text=text, work_id=work_id, revision_id=revision_id, _source_parents=_source_parents,
    )
    if furniture is not DocumentaryCheckResult.NOT_APPLICABLE:
        return furniture
    if unit_id != _PRELIMINARY_CITATION_UNIT or not _nonfurniture_documentary_context_holds(units, _source_parents, unit_id):
        return DocumentaryCheckResult.NOT_APPLICABLE
    reference = _preliminary_source_reference(
        units, unit_id=unit_id, section_eid=None, channel=CoverageChannel.ELEMENT_TEXT,
        text=text, _source_parents=_source_parents,
    )
    if reference is None:
        return DocumentaryCheckResult.NOT_APPLICABLE
    matches = type(value) is PreliminaryCitationEvidence and documentary_evidence_species_holds(value) and value.reference == reference
    return DocumentaryCheckResult.MATCHES if matches else DocumentaryCheckResult.MISMATCH
