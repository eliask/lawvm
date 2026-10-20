"""Source-qualified authority for simple Finland entry-into-force clauses.

This module does not parse a second temporal language.  It structurally selects
one exact ``entryIntoForce/content/p`` source unit, then delegates classification
and date lowering to the existing johtolause meta parser and temporal lowering.
Only the narrow, fully witnessed law-wide fixed-date family is admitted
as the ordering date. A closed earlier provision commencement may sit
beside that date.
"""

import datetime as dt
import hashlib
import re
from collections.abc import Mapping
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Literal, TypedDict, cast

import lxml.etree as etree

from lawvm.substrate.canonical_json import JsonValue
from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.core.semantic_types import MetaClauseKind
from lawvm.core.ir import LegalAddress
from lawvm.core.provenance import (
    SourceAnchor,
    compute_source_anchor,
    compute_source_anchor_after_unique_context,
)
from lawvm.core.temporal import ActivationKind, ActivationRule
from lawvm.finland.johtolause.meta_parse import (
    ENTRY_INTO_FORCE_REPEAL_TAIL_RULE_ID,
    PENDING_APPEAL_UNDER_NEW_LAW_RULE_ID,
    PENDING_MATTER_PRIOR_RULES_RULE_ID,
    PRECOMMENCEMENT_PENDING_PRIOR_RULES_RULE_ID,
    PRIOR_ACT_ASSESSMENT_SAVINGS_RULE_ID,
    REMAND_DECIDED_UNDER_NEW_LAW_RULE_ID,
    SPECIAL_RIGHT_CONTINUATION_RULE_ID,
    SPECIAL_RIGHT_GRANT_RULE_ID,
    _SENTENCE_SPLIT as _META_SENTENCE_SPLIT,
    EnactingFormulaOpeningKind,
    extract_meta_surface_clauses,
    extract_target_framed_meta_surface_clauses,
    recognize_affected_document_target_provision_frame,
    recognize_enacting_formula_opening,
    recognize_split_target_provision_frame,
    recognize_target_provision_frame,
)
from lawvm.finland.johtolause.api import prepare_clause_parser_evidence
from lawvm.finland.johtolause.affected_statute import (
    normalize_source_citation_id,
    parse_insertion_affected_statute,
    parse_routing_surface,
)
from lawvm.finland.johtolause.surface_model import (
    MetaClauseScope,
    MetaClauseTemporalShape,
    SurfaceMetaClause,
    _chapter_section_provision,
)
from lawvm.finland.metadata import (
    CommencementTemporalQualifier,
    ExactAddressCommencementOverride,
    RULE_FI_FIXED_TERM_DAY_FIRST,
    SeparateCommencementLawWitness,
    WholeLawValidityParse,
    _complete_section_subsection_commencement_effective_overrides_from_text,
    _normalize_fi_parse_text,
    _section_subsection_commencement_effective_overrides_from_text,
    parse_whole_law_validity,
    separate_commencement_law_witness,
)
from lawvm.finland.source_verb import SourceVerb
from lawvm.finland.temporal_lowering import (
    activation_rules_from_meta_clauses_with_findings,
)

FI_FIXED_ENTRY_INTO_FORCE_RULE_ID = "fi_entry_into_force_fixed_date_v1"
FI_ENTRY_INTO_FORCE_SAME_SENTENCE_WHOLE_ACT_VALIDITY_RULE_ID = (
    "fi_entry_into_force_same_sentence_whole_act_validity_v1"
)
# Companion carrier rule_id matches the qualification family reason.
FI_SAME_SENTENCE_WHOLE_ACT_VALIDITY_RULE_ID = (
    FI_ENTRY_INTO_FORCE_SAME_SENTENCE_WHOLE_ACT_VALIDITY_RULE_ID
)
_FUSED_COMMENCEMENT_COORDINATOR_RE = compile_classifier_regex(
    r"\s+ja\s+on\s+voimassa\b",
    re.IGNORECASE,
    classifier_id="finland.effective_date_authority.fused_commencement_coordinator",
    enable_prefilter=False,
)
FI_OWN_LAW_PROVISION_SCOPED_COMMENCEMENT_RULE_ID = (
    "fi_own_law_provision_scoped_commencement_v1"
)
_PROVISION_COMMENCEMENT_WITNESS = "meta_parse:commencement_target_provision"
FI_STATUTE_TEXT_WRAPPER_FIXED_DATE_RULE_ID = (
    "fi_statute_text_wrapper_fixed_entry_into_force_v1"
)
FI_ENACTING_CLAUSE_EMBEDDED_FIXED_DATE_RULE_ID = (
    "fi_enacting_clause_embedded_fixed_date_v1"
)
FI_STATUTE_TEXT_WRAPPER_TARGET_EXCLUSION_RULE_ID = (
    "fi_statute_text_wrapper_target_commencement_excluded_v1"
)
FI_CROSS_ACT_COMMENCEMENT_CHANGE_RULE_ID = (
    "fi_cross_act_commencement_change_fixed_exception_v1"
)
FI_CROSS_ACT_TERMINAL_OWN_FIXED_DATE_RULE_ID = (
    "fi_cross_act_terminal_own_fixed_entry_into_force_v1"
)
FI_CROSS_SOURCE_COMMENCEMENT_TRIGGER_RULE_ID = (
    "fi_cross_source_commencement_trigger_v1"
)
_AKN_NAMESPACE = "http://docs.oasis-open.org/legaldocml/ns/akn/3.0"
_FINLEX_NAMESPACE = "http://data.finlex.fi/schema/finlex"
FI_TYPED_ENTRY_INTO_FORCE_STEP = "typed_entry_into_force_clause"
FI_TYPED_ENTRY_INTO_FORCE_UNRESOLVED_STEP = "typed_entry_into_force_unresolved"
FI_TYPED_CROSS_SOURCE_COMMENCEMENT_STEP = (
    "typed_cross_source_commencement_trigger"
)
_ENTRY_INTO_FORCE_SOURCE_LOCATOR = "hcontainer:name=entryIntoForce/content/p[1]"


def _provision_scoped_commencement_locator(byte_offset: int) -> str:
    return (
        "hcontainer:name=entryIntoForce/content/p"
        f"[provision-scoped@byte:{byte_offset}]"
    )
_STATUTE_TEXT_WRAPPER_SOURCE_LOCATOR = (
    "hcontainer:name=statuteTextWrapper/content/p[unique-law-wide-fixed-date]"
)
_CROSS_ACT_TERMINAL_OWN_SOURCE_LOCATOR = (
    "hcontainer:name=statuteTextWrapper/content/"
    "p[unique-terminal-own-fixed-date]"
)
_ENACTING_CLAUSE_EMBEDDED_SOURCE_LOCATOR = (
    "preamble/formula:name=enactingClause/blockContainer/"
    "block:name=substitutions/clause[unique-law-wide-fixed-date]"
)
_CROSS_ACT_OPERATIVE_SOURCE_LOCATOR_PREFIX = (
    "preamble/formula:name=enactingClause/blockContainer/"
    "block:name=substitutions/verb[muuttaa@byte:"
)
_CROSS_ACT_AFFECTED_DOCUMENT_LOCATOR_PREFIX = (
    "preamble/formula:name=enactingClause/blockContainer/"
    "block:name=substitutions/affectedDocument[href@byte:"
)
_AUTHORITY_LOCATOR_BY_RULE_ID = {
    FI_FIXED_ENTRY_INTO_FORCE_RULE_ID: _ENTRY_INTO_FORCE_SOURCE_LOCATOR,
    FI_STATUTE_TEXT_WRAPPER_FIXED_DATE_RULE_ID: (
        _STATUTE_TEXT_WRAPPER_SOURCE_LOCATOR
    ),
    FI_ENACTING_CLAUSE_EMBEDDED_FIXED_DATE_RULE_ID: (
        _ENACTING_CLAUSE_EMBEDDED_SOURCE_LOCATOR
    ),
    FI_CROSS_ACT_TERMINAL_OWN_FIXED_DATE_RULE_ID: (
        _CROSS_ACT_TERMINAL_OWN_SOURCE_LOCATOR
    ),
}


class EffectiveDateAuthorityProjectionError(ValueError):
    """A projected typed authority is present but malformed."""


class EffectiveDateAuthoritySourceBindingError(ValueError):
    """A typed authority's anchor does not bind to the acquired source bytes."""


class ExcludedTargetStateCommencementProjection(TypedDict):
    """Typed projection of one non-authorizing target-state exclusion."""

    rule_id: str
    source_locator: str
    clause_text: str
    surface_rule_id: str
    scope: str
    anchor_byte_offset: int
    anchor_byte_len: int
    anchor_quote_hash: str


class SameSentenceWholeActValidityProjection(TypedDict):
    """Typed projection of one fused whole-act validity companion."""

    rule_id: str
    sentence_text: str
    validity_rule_id: str
    bound_kind: str
    valid_until: str
    effective_from: str
    earlier_termination_possible: bool
    source_artifact_id: str
    anchor_byte_offset: int
    anchor_byte_len: int
    anchor_quote_hash: str


class OwnLawProvisionScopedCommencementProjection(TypedDict):
    """Typed projection of one earlier provision-scoped commencement."""

    rule_id: str
    source_locator: str
    clause_text: str
    surface_rule_id: str
    scope: str
    target_statute_id: str
    provision_path: tuple[tuple[str, str], ...]
    effective_date: str
    temporal_qualifier: str
    anchor_byte_offset: int
    anchor_byte_len: int
    anchor_quote_hash: str


class FixedEntryIntoForceAuthorityProjection(TypedDict):
    """Typed JSON projection of one source-qualified temporal authority."""

    rule_id: str
    source_ref: str
    source_locator: str
    clause_text: str
    surface_rule_id: str
    scope: str
    temporal_shape: str
    effective_date: str
    activation_kind: str
    activation_effective_date: str
    activation_condition_ref: str
    activation_raw_text: str
    anchor_byte_offset: int
    anchor_byte_len: int
    anchor_quote_hash: str
    excluded_target_state_commencements: tuple[
        ExcludedTargetStateCommencementProjection, ...
    ]
    provision_scoped_commencements: tuple[
        OwnLawProvisionScopedCommencementProjection, ...
    ]


class FixedEntryIntoForceQualificationProjection(TypedDict):
    """Typed JSON projection of the total qualification account."""

    qualification_status: str
    reason_code: str
    clause_snippet: str
    authority: FixedEntryIntoForceAuthorityProjection | None
    cross_source_commencement_trigger: (
        CrossSourceCommencementTriggerProjection | None
    )
    cross_act_commencement_change: (
        CrossActCommencementChangeProjection | None
    )
    cross_act_commencement_residual: (
        CrossActCommencementResidualProjection | None
    )
    same_sentence_whole_act_validity: (
        SameSentenceWholeActValidityProjection | None
    )


class CrossActCommencementChangeProjection(TypedDict):
    """Typed JSON projection of one exact cross-act commencement schedule."""

    rule_id: str
    source_ref: str
    target_statute: str
    default_effective_date: str
    exception_effective_date: str
    exception_temporal_qualifier: str
    target_address_path: tuple[tuple[str, str], ...]
    schedule_clause_text: str
    source_locator: str
    anchor_byte_offset: int
    anchor_byte_len: int
    anchor_quote_hash: str
    operative_clause_text: str
    operative_verb: str
    operative_verb_text: str
    operative_source_locator: str
    operative_anchor_byte_offset: int
    operative_anchor_byte_len: int
    operative_anchor_quote_hash: str
    affected_document_href: str
    affected_document_source_locator: str
    affected_document_anchor_byte_offset: int
    affected_document_anchor_byte_len: int
    affected_document_anchor_quote_hash: str


class CrossActCommencementResidualProjection(TypedDict):
    """Typed projection of an owned but non-authorizing foreign schedule."""

    source_ref: str
    reason_code: str
    clause_snippet: str
    source_locator: str
    replay_authorized: bool


class CrossSourceCommencementTriggerProjection(TypedDict):
    """Typed projection of an admitted exact later-instrument trigger."""

    rule_id: str
    target_statute_id: str
    target_instrument_id: str
    trigger_source_ref: str
    trigger_source_provision_ref: str
    clause_text: str
    effective_date: str
    anchor_byte_offset: int
    anchor_byte_len: int
    anchor_quote_hash: str


class FixedEntryIntoForceQualificationStatus(StrEnum):
    QUALIFIED = "qualified"
    ABSENT = "absent"
    DEFERRED_TO_METADATA = "deferred_to_metadata"
    DEFERRED_TO_LEGACY_COMPATIBILITY = "deferred_to_legacy_compatibility"
    UNRESOLVED = "unresolved"


_QUALIFICATION_REASON_STATUS = {
    FI_FIXED_ENTRY_INTO_FORCE_RULE_ID: FixedEntryIntoForceQualificationStatus.QUALIFIED,
    FI_STATUTE_TEXT_WRAPPER_FIXED_DATE_RULE_ID: FixedEntryIntoForceQualificationStatus.QUALIFIED,
    FI_ENACTING_CLAUSE_EMBEDDED_FIXED_DATE_RULE_ID: FixedEntryIntoForceQualificationStatus.QUALIFIED,
    FI_CROSS_ACT_COMMENCEMENT_CHANGE_RULE_ID: FixedEntryIntoForceQualificationStatus.QUALIFIED,
    FI_CROSS_ACT_TERMINAL_OWN_FIXED_DATE_RULE_ID: FixedEntryIntoForceQualificationStatus.QUALIFIED,
    FI_CROSS_SOURCE_COMMENCEMENT_TRIGGER_RULE_ID: FixedEntryIntoForceQualificationStatus.QUALIFIED,
    FI_ENTRY_INTO_FORCE_SAME_SENTENCE_WHOLE_ACT_VALIDITY_RULE_ID: (
        FixedEntryIntoForceQualificationStatus.QUALIFIED
    ),
    "fi_entry_into_force_explicit_metadata_present": FixedEntryIntoForceQualificationStatus.DEFERRED_TO_METADATA,
    "fi_entry_into_force_source_unavailable": FixedEntryIntoForceQualificationStatus.ABSENT,
    "fi_entry_into_force_act_absent": FixedEntryIntoForceQualificationStatus.ABSENT,
    "fi_entry_into_force_act_ambiguous": FixedEntryIntoForceQualificationStatus.UNRESOLVED,
    "fi_entry_into_force_body_absent": FixedEntryIntoForceQualificationStatus.ABSENT,
    "fi_entry_into_force_body_ambiguous": FixedEntryIntoForceQualificationStatus.UNRESOLVED,
    "fi_entry_into_force_container_absent": FixedEntryIntoForceQualificationStatus.ABSENT,
    "fi_entry_into_force_source_unavailable_with_candidate": FixedEntryIntoForceQualificationStatus.UNRESOLVED,
    "fi_entry_into_force_act_absent_with_candidate": FixedEntryIntoForceQualificationStatus.UNRESOLVED,
    "fi_entry_into_force_body_absent_with_candidate": FixedEntryIntoForceQualificationStatus.UNRESOLVED,
    "fi_entry_into_force_container_outside_act_body": FixedEntryIntoForceQualificationStatus.UNRESOLVED,
    "fi_entry_into_force_container_ambiguous": FixedEntryIntoForceQualificationStatus.UNRESOLVED,
    "fi_entry_into_force_container_units_unaccounted": FixedEntryIntoForceQualificationStatus.UNRESOLVED,
    "fi_entry_into_force_content_ambiguous": FixedEntryIntoForceQualificationStatus.UNRESOLVED,
    "fi_entry_into_force_multi_paragraph_legacy_family_deferred": FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY,
    "fi_entry_into_force_unrecognized_clause_legacy_family_deferred": FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY,
    "fi_entry_into_force_compound_clause_legacy_family_deferred": FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY,
    "fi_entry_into_force_temporal_lowering_unresolved": FixedEntryIntoForceQualificationStatus.UNRESOLVED,
    "fi_entry_into_force_not_fixed_date": FixedEntryIntoForceQualificationStatus.UNRESOLVED,
    "fi_entry_into_force_anchor_nonunique_legacy_deferred": FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY,
    "fi_entry_into_force_anchor_noncontiguous_legacy_deferred": FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY,
    "fi_entry_into_force_explicit_metadata_invalid": FixedEntryIntoForceQualificationStatus.UNRESOLVED,
    "fi_entry_into_force_explicit_metadata_ambiguous": FixedEntryIntoForceQualificationStatus.UNRESOLVED,
    "fi_entry_into_force_explicit_metadata_outside_act_meta": FixedEntryIntoForceQualificationStatus.UNRESOLVED,
    "fi_entry_into_force_explicit_metadata_prose_conflict": FixedEntryIntoForceQualificationStatus.UNRESOLVED,
    "fi_entry_into_force_legacy_family_conflict": FixedEntryIntoForceQualificationStatus.UNRESOLVED,
    "fi_statute_text_wrapper_commencement_outside_act_body": FixedEntryIntoForceQualificationStatus.UNRESOLVED,
    "fi_statute_text_wrapper_commencement_container_ambiguous": FixedEntryIntoForceQualificationStatus.UNRESOLVED,
    "fi_statute_text_wrapper_commencement_content_ambiguous": FixedEntryIntoForceQualificationStatus.UNRESOLVED,
    "fi_statute_text_wrapper_commencement_units_unaccounted": FixedEntryIntoForceQualificationStatus.UNRESOLVED,
    "fi_statute_text_wrapper_commencement_ambiguous": FixedEntryIntoForceQualificationStatus.UNRESOLVED,
    "fi_statute_text_wrapper_commencement_legacy_family_deferred": FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY,
    "fi_entry_into_force_cross_layout_conflict": FixedEntryIntoForceQualificationStatus.UNRESOLVED,
    "fi_enacting_clause_embedded_commencement_outside_act_preamble": FixedEntryIntoForceQualificationStatus.UNRESOLVED,
    "fi_enacting_clause_embedded_commencement_shape_ambiguous": FixedEntryIntoForceQualificationStatus.UNRESOLVED,
    "fi_enacting_clause_embedded_commencement_scope_unresolved": FixedEntryIntoForceQualificationStatus.UNRESOLVED,
    "fi_enacting_clause_embedded_commencement_cross_layout_conflict": FixedEntryIntoForceQualificationStatus.UNRESOLVED,
    "fi_cross_act_commencement_target_unqualified": FixedEntryIntoForceQualificationStatus.UNRESOLVED,
    "fi_cross_act_commencement_wrapper_unqualified": FixedEntryIntoForceQualificationStatus.UNRESOLVED,
    "fi_cross_act_commencement_preamble_unqualified": FixedEntryIntoForceQualificationStatus.UNRESOLVED,
    "fi_cross_act_commencement_schedule_unqualified": FixedEntryIntoForceQualificationStatus.UNRESOLVED,
    "fi_cross_act_commencement_own_clause_unqualified": FixedEntryIntoForceQualificationStatus.UNRESOLVED,
    "fi_cross_act_commencement_anchor_unqualified": FixedEntryIntoForceQualificationStatus.UNRESOLVED,
    "fi_cross_act_commencement_provision_fixed_application_unrepresented": FixedEntryIntoForceQualificationStatus.UNRESOLVED,
    "fi_cross_act_commencement_pending_decree_unresolved": FixedEntryIntoForceQualificationStatus.UNRESOLVED,
}

_CROSS_ACT_COMMENCEMENT_RESIDUAL_REASON_CODES = frozenset(
    {
        "fi_cross_act_commencement_target_unqualified",
        "fi_cross_act_commencement_wrapper_unqualified",
        "fi_cross_act_commencement_preamble_unqualified",
        "fi_cross_act_commencement_schedule_unqualified",
        "fi_cross_act_commencement_own_clause_unqualified",
        "fi_cross_act_commencement_anchor_unqualified",
        "fi_cross_act_commencement_provision_fixed_application_unrepresented",
        "fi_cross_act_commencement_pending_decree_unresolved",
        "fi_cross_act_commencement_metadata_conflict",
        "fi_cross_act_commencement_metadata_deferred",
    }
)
_CROSS_ACT_COMMENCEMENT_RESIDUAL_SOURCE_LOCATOR = (
    "hcontainer:name=statuteTextWrapper/content/p[cross-act-candidate]"
)
_CROSS_ACT_TARGET_ADDRESS_LEVELS = frozenset(
    {"chapter", "section", "subsection", "item", "subitem"}
)


def _cross_act_address_label_is_canonical(
    level: str,
    label: str,
) -> bool:
    if not label or label != label.strip():
        return False
    if level in {"chapter", "section"}:
        return label.isdigit() or (
            len(label) > 1
            and label[:-1].isdigit()
            and label[-1] in "abcdefghijklmnopqrstuvwxyz"
        )
    if level in {"subsection", "item"}:
        return label.isdigit()
    if level == "subitem":
        return label.isdigit() or (
            len(label) == 1
            and label in "abcdefghijklmnopqrstuvwxyz"
        )
    return False


def _cross_act_target_address_is_supported(
    address: LegalAddress,
) -> bool:
    levels = tuple(level for level, _label in address.path)
    level_rank = {
        "chapter": 0,
        "section": 1,
        "subsection": 2,
        "item": 3,
        "subitem": 4,
    }
    return (
        bool(address.path)
        and address.special is None
        and not address.ordinals
        and address.root is None
        and all(
            level in _CROSS_ACT_TARGET_ADDRESS_LEVELS
            and _cross_act_address_label_is_canonical(level, label)
            for level, label in address.path
        )
        and levels[0] in {"chapter", "section"}
        and levels.count("section") == 1
        and len(set(levels)) == len(levels)
        and all(
            level_rank[levels[index]]
            < level_rank[levels[index + 1]]
            for index in range(len(levels) - 1)
        )
        and (
            "subitem" not in levels
            or "item" in levels
        )
    )


@dataclass(frozen=True, slots=True)
class CrossActCommencementChange:
    """A source act changing one exact effect of another act's schedule."""

    source_ref: str
    target_statute: str
    default_effective_date: dt.date
    target_address: LegalAddress
    exception_effective_date: dt.date
    exception_temporal_qualifier: CommencementTemporalQualifier
    schedule_clause_text: str
    source_locator: str
    source_anchor: SourceAnchor
    operative_clause_text: str
    operative_verb: SourceVerb
    operative_verb_text: str
    operative_source_locator: str
    operative_source_anchor: SourceAnchor
    affected_document_href: str
    affected_document_source_locator: str
    affected_document_source_anchor: SourceAnchor
    rule_id: str = FI_CROSS_ACT_COMMENCEMENT_CHANGE_RULE_ID

    def __post_init__(self) -> None:
        if type(self.source_ref) is not str or not self.source_ref:
            raise ValueError("cross-act commencement change requires source_ref")
        if (
            type(self.target_statute) is not str
            or not self.target_statute
            or self.target_statute == self.source_ref
        ):
            raise ValueError("cross-act commencement change requires a foreign target")
        if type(self.default_effective_date) is not dt.date:
            raise TypeError("cross-act commencement default date must be exact date")
        if type(self.exception_effective_date) is not dt.date:
            raise TypeError("cross-act commencement exception date must be exact date")
        if (
            type(self.exception_temporal_qualifier)
            is not CommencementTemporalQualifier
        ):
            raise TypeError(
                "cross-act commencement requires a typed temporal qualifier"
            )
        if self.exception_effective_date == self.default_effective_date:
            raise ValueError(
                "cross-act commencement change requires a date that differs "
                "from the target act's default"
            )
        if (
            self.exception_temporal_qualifier
            is CommencementTemporalQualifier.JO
            and self.exception_effective_date
            >= self.default_effective_date
        ):
            raise ValueError(
                "cross-act `jo` commencement must precede the default"
            )
        if (
            self.exception_temporal_qualifier
            is CommencementTemporalQualifier.VASTA
            and self.exception_effective_date
            <= self.default_effective_date
        ):
            raise ValueError(
                "cross-act `vasta` commencement must follow the default"
            )
        if type(self.target_address) is not LegalAddress:
            raise TypeError("cross-act commencement target must be exact LegalAddress")
        if not _cross_act_target_address_is_supported(
            self.target_address
        ):
            raise ValueError("cross-act commencement target uses an unsupported address shape")
        if type(self.schedule_clause_text) is not str or not self.schedule_clause_text:
            raise ValueError("cross-act commencement change requires schedule clause text")
        if (
            type(self.source_locator) is not str
            or not self.source_locator.startswith(
                "hcontainer:name=statuteTextWrapper/content/"
                "p[cross-act-schedule@byte:"
            )
        ):
            raise ValueError("cross-act commencement change requires a content-addressed locator")
        if type(self.source_anchor) is not SourceAnchor:
            raise TypeError("cross-act commencement change requires exact SourceAnchor")
        if self.source_anchor.source_artifact_id != self.source_ref:
            raise ValueError("cross-act schedule anchor artifact disagrees with source")
        clause_bytes = self.schedule_clause_text.encode("utf-8")
        if self.source_anchor.byte_len != len(clause_bytes):
            raise ValueError("cross-act schedule anchor length disagrees")
        if self.source_locator != (
            "hcontainer:name=statuteTextWrapper/content/"
            f"p[cross-act-schedule@byte:{self.source_anchor.byte_offset}]"
        ):
            raise ValueError("cross-act schedule locator disagrees with anchor")
        expected_hash = "sha256:" + hashlib.sha256(clause_bytes).hexdigest()
        if self.source_anchor.quote_hash != expected_hash:
            raise ValueError("cross-act schedule anchor hash disagrees")
        if (
            type(self.operative_clause_text) is not str
            or not self.operative_clause_text
        ):
            raise ValueError(
                "cross-act commencement change requires operative clause text"
            )
        if self.operative_verb is not SourceVerb.MUUTTAA:
            raise ValueError(
                "cross-act commencement change requires canonical MUUTTAA proof"
            )
        if (
            type(self.operative_verb_text) is not str
            or self.operative_verb_text != "muutetaan"
            or self.operative_verb_text not in self.operative_clause_text
        ):
            raise ValueError(
                "cross-act commencement requires the exact finite v1 "
                "operative verb witness"
            )
        operative_evidence = prepare_clause_parser_evidence(
            self.operative_clause_text
        )
        operative_verbs = tuple(
            token
            for token in operative_evidence.raw_tokens
            if token.cat == "VERB"
        )
        if (
            len(operative_verbs) != 1
            or operative_verbs[0].verb_code is not self.operative_verb
            or operative_verbs[0].text != self.operative_verb_text
        ):
            raise ValueError(
                "cross-act commencement operative clause parser proof disagrees"
            )
        if (
            type(self.affected_document_href) is not str
            or _statute_id_from_akn_href(self.affected_document_href)
            != self.target_statute
        ):
            raise ValueError(
                "cross-act affected-document href disagrees with target"
            )
        if type(self.operative_source_anchor) is not SourceAnchor:
            raise TypeError(
                "cross-act operative verb requires exact SourceAnchor"
            )
        if type(self.affected_document_source_anchor) is not SourceAnchor:
            raise TypeError(
                "cross-act affected-document href requires exact SourceAnchor"
            )
        if (
            type(self.operative_source_locator) is not str
            or self.operative_source_locator
            != (
                _CROSS_ACT_OPERATIVE_SOURCE_LOCATOR_PREFIX
                + str(self.operative_source_anchor.byte_offset)
                + "]"
            )
        ):
            raise ValueError(
                "cross-act operative locator disagrees with anchor"
            )
        if (
            type(self.affected_document_source_locator) is not str
            or self.affected_document_source_locator
            != (
                _CROSS_ACT_AFFECTED_DOCUMENT_LOCATOR_PREFIX
                + str(self.affected_document_source_anchor.byte_offset)
                + "]"
            )
        ):
            raise ValueError(
                "cross-act affected-document locator disagrees with anchor"
            )
        for subject, anchor, text in (
            (
                "operative verb",
                self.operative_source_anchor,
                self.operative_verb_text,
            ),
            (
                "affected-document href",
                self.affected_document_source_anchor,
                self.affected_document_href,
            ),
        ):
            if anchor.source_artifact_id != self.source_ref:
                raise ValueError(
                    f"cross-act {subject} anchor artifact disagrees"
                )
            text_bytes = text.encode("utf-8")
            if anchor.byte_len != len(text_bytes):
                raise ValueError(
                    f"cross-act {subject} anchor length disagrees"
                )
            expected_anchor_hash = (
                "sha256:" + hashlib.sha256(text_bytes).hexdigest()
            )
            if anchor.quote_hash != expected_anchor_hash:
                raise ValueError(
                    f"cross-act {subject} anchor hash disagrees"
                )
        if self.rule_id != FI_CROSS_ACT_COMMENCEMENT_CHANGE_RULE_ID:
            raise ValueError("cross-act commencement change has an unknown rule id")


@dataclass(frozen=True, slots=True)
class CrossActCommencementResidual:
    """An owned foreign-schedule candidate that has no replay authority."""

    source_ref: str
    reason_code: str
    clause_snippet: str
    source_locator: str = _CROSS_ACT_COMMENCEMENT_RESIDUAL_SOURCE_LOCATOR

    def __post_init__(self) -> None:
        if type(self.source_ref) is not str or not self.source_ref:
            raise ValueError("cross-act commencement residual requires source_ref")
        if (
            type(self.reason_code) is not str
            or self.reason_code
            not in _CROSS_ACT_COMMENCEMENT_RESIDUAL_REASON_CODES
        ):
            raise ValueError(
                "cross-act commencement residual has unknown reason_code"
            )
        if type(self.clause_snippet) is not str or not self.clause_snippet:
            raise ValueError(
                "cross-act commencement residual requires offending source text"
            )
        if len(self.clause_snippet) > 400:
            raise ValueError(
                "cross-act commencement residual source text must be bounded"
            )
        if (
            type(self.source_locator) is not str
            or self.source_locator
            != _CROSS_ACT_COMMENCEMENT_RESIDUAL_SOURCE_LOCATOR
        ):
            raise ValueError(
                "cross-act commencement residual requires its structural locator"
            )

    @property
    def replay_authorized(self) -> bool:
        """Residuals are evidence only and can never mutate legal state."""

        return False


@dataclass(frozen=True, slots=True)
class CrossSourceCommencementTrigger:
    """A later instrument exactly triggering one pending amendment version."""

    target_statute_id: str
    target_instrument_id: str
    trigger_source_ref: str
    trigger_source_provision_ref: str
    clause_text: str
    effective_date: dt.date
    source_anchor: SourceAnchor
    activation_rule: ActivationRule
    rule_id: str = FI_CROSS_SOURCE_COMMENCEMENT_TRIGGER_RULE_ID

    def __post_init__(self) -> None:
        if not all(
            type(value) is str and value
            for value in (
                self.target_statute_id,
                self.target_instrument_id,
                self.trigger_source_ref,
                self.trigger_source_provision_ref,
                self.clause_text,
            )
        ):
            raise ValueError(
                "cross-source commencement trigger requires exact identities"
            )
        if self.target_statute_id == self.trigger_source_ref:
            raise ValueError(
                "cross-source commencement trigger requires a later foreign source"
            )
        if type(self.effective_date) is not dt.date:
            raise TypeError("cross-source trigger effective date must be exactly date")
        if type(self.source_anchor) is not SourceAnchor:
            raise TypeError("cross-source trigger requires exact SourceAnchor")
        if self.source_anchor.source_artifact_id != self.trigger_source_ref:
            raise ValueError("cross-source trigger anchor disagrees with trigger source")
        clause_bytes = self.clause_text.encode("utf-8")
        if (
            self.source_anchor.byte_len != len(clause_bytes)
            or self.source_anchor.quote_hash
            != "sha256:" + hashlib.sha256(clause_bytes).hexdigest()
        ):
            raise ValueError("cross-source trigger anchor disagrees with clause")
        if type(self.activation_rule) is not ActivationRule:
            raise TypeError("cross-source trigger requires exact ActivationRule")
        if (
            self.activation_rule.kind != "fixed_date"
            or self.activation_rule.effective_date
            != self.effective_date.isoformat()
            or self.activation_rule.raw_text != self.clause_text
        ):
            raise ValueError(
                "cross-source trigger requires matching fixed-date activation"
            )
        if self.rule_id != FI_CROSS_SOURCE_COMMENCEMENT_TRIGGER_RULE_ID:
            raise ValueError("cross-source trigger has an unknown rule id")


@dataclass(frozen=True, slots=True)
class ExcludedTargetStateCommencement:
    """A nonterminal wrapper unit proved to govern the amended target state."""

    source_locator: str
    clause_text: str
    surface_rule_id: str
    scope: MetaClauseScope
    source_anchor: SourceAnchor
    rule_id: str = FI_STATUTE_TEXT_WRAPPER_TARGET_EXCLUSION_RULE_ID

    def __post_init__(self) -> None:
        if type(self.source_locator) is not str or not self.source_locator.startswith(
            "hcontainer:name=statuteTextWrapper/content/p[target-state@byte:"
        ):
            raise ValueError("target-state exclusion requires a content-addressed locator")
        if type(self.clause_text) is not str or not self.clause_text:
            raise ValueError("target-state exclusion requires clause text")
        if self.scope not in {
            MetaClauseScope.TARGET_PROVISION,
            MetaClauseScope.TARGET_INSTRUMENT,
        }:
            raise ValueError("target-state exclusion requires target scope")
        expected_witness = (
            "meta_parse:commencement_target_provision"
            if self.scope is MetaClauseScope.TARGET_PROVISION
            else "meta_parse:commencement_target_instrument"
        )
        if self.surface_rule_id != expected_witness:
            raise ValueError("target-state exclusion scope and parser witness disagree")
        if self.rule_id != FI_STATUTE_TEXT_WRAPPER_TARGET_EXCLUSION_RULE_ID:
            raise ValueError("target-state exclusion has an unknown rule id")
        if type(self.source_anchor) is not SourceAnchor:
            raise TypeError("target-state exclusion requires exact SourceAnchor")
        clause_bytes = self.clause_text.encode("utf-8")
        if self.source_anchor.byte_len != len(clause_bytes):
            raise ValueError("target-state exclusion anchor length disagrees")
        if self.source_locator != (
            "hcontainer:name=statuteTextWrapper/content/p[target-state@byte:"
            f"{self.source_anchor.byte_offset}]"
        ):
            raise ValueError("target-state exclusion locator disagrees with anchor")


@dataclass(frozen=True, slots=True)
class SameSentenceWholeActValidity:
    """Whole-act inclusive sunset cited from one unsplit fused sentence."""

    sentence_text: str
    validity_parse: WholeLawValidityParse
    source_anchor: SourceAnchor
    rule_id: str = FI_SAME_SENTENCE_WHOLE_ACT_VALIDITY_RULE_ID

    def __post_init__(self) -> None:
        if type(self.sentence_text) is not str or not self.sentence_text:
            raise ValueError("fused whole-act validity requires sentence text")
        if type(self.validity_parse) is not WholeLawValidityParse:
            raise TypeError("fused whole-act validity requires WholeLawValidityParse")
        parse = self.validity_parse
        if parse.bound_kind != "stated_expiry":
            raise ValueError("fused whole-act validity requires stated_expiry")
        if parse.earlier_termination_possible:
            raise ValueError("fused whole-act validity forbids earlier termination")
        if parse.valid_until is None or parse.effective_from is None:
            raise ValueError("fused whole-act validity requires both calendar bounds")
        if parse.valid_until <= parse.effective_from:
            raise ValueError("fused whole-act sunset must be strictly after commencement")
        if parse.ambiguous_years:
            raise ValueError("fused whole-act validity cannot carry ambiguous years")
        if self.rule_id != FI_SAME_SENTENCE_WHOLE_ACT_VALIDITY_RULE_ID:
            raise ValueError("fused whole-act validity has an unknown rule id")
        if type(self.source_anchor) is not SourceAnchor:
            raise TypeError("fused whole-act validity requires exact SourceAnchor")
        sentence_bytes = self.sentence_text.encode("utf-8")
        if self.source_anchor.byte_len != len(sentence_bytes):
            raise ValueError("fused whole-act validity anchor length disagrees")
        expected_hash = "sha256:" + hashlib.sha256(sentence_bytes).hexdigest()
        if self.source_anchor.quote_hash != expected_hash:
            raise ValueError("fused whole-act validity anchor hash disagrees")


@dataclass(frozen=True, slots=True)
class OwnLawProvisionScopedCommencement:
    """Earlier commencement of one chapter/section in the affected statute.

    The ordering date stays on the law-wide authority. This companion copies
    the jo-only surface date, the cue's chapter/section address, and the
    statute id the insertion writer stored.
    """

    source_locator: str
    clause_text: str
    surface_rule_id: str
    scope: MetaClauseScope
    target_statute_id: str
    provision: LegalAddress
    effective_date: dt.date
    temporal_qualifier: CommencementTemporalQualifier
    source_anchor: SourceAnchor
    rule_id: str = FI_OWN_LAW_PROVISION_SCOPED_COMMENCEMENT_RULE_ID

    def __post_init__(self) -> None:
        if (
            type(self.source_locator) is not str
            or self.source_locator.startswith("hcontainer:name=statuteTextWrapper")
        ):
            raise ValueError(
                "provision-scoped commencement cannot use a statuteTextWrapper locator"
            )
        if type(self.clause_text) is not str or not self.clause_text:
            raise ValueError("provision-scoped commencement requires clause text")
        if self.surface_rule_id != _PROVISION_COMMENCEMENT_WITNESS:
            raise ValueError(
                "provision-scoped commencement requires the target-provision witness"
            )
        if self.scope is not MetaClauseScope.TARGET_PROVISION:
            raise ValueError("provision-scoped commencement requires target-provision scope")
        if type(self.target_statute_id) is not str or not self.target_statute_id:
            raise ValueError("provision-scoped commencement requires a target statute id")
        if not _chapter_section_provision(self.provision):
            raise ValueError("provision-scoped commencement requires a chapter/section address")
        if type(self.effective_date) is not dt.date:
            raise TypeError("provision-scoped commencement date must be exactly date")
        if self.temporal_qualifier is not CommencementTemporalQualifier.JO:
            raise ValueError("provision-scoped commencement temporal qualifier must be jo")
        if self.rule_id != FI_OWN_LAW_PROVISION_SCOPED_COMMENCEMENT_RULE_ID:
            raise ValueError("provision-scoped commencement has an unknown rule id")
        if type(self.source_anchor) is not SourceAnchor:
            raise TypeError("provision-scoped commencement requires exact SourceAnchor")
        if self.source_locator != _provision_scoped_commencement_locator(
            self.source_anchor.byte_offset
        ):
            raise ValueError(
                "provision-scoped commencement locator disagrees with its anchor"
            )
        clause_bytes = self.clause_text.encode("utf-8")
        if (
            self.source_anchor.byte_len != len(clause_bytes)
            or self.source_anchor.quote_hash
            != "sha256:" + hashlib.sha256(clause_bytes).hexdigest()
        ):
            raise ValueError("provision-scoped commencement anchor disagrees with clause")


@dataclass(frozen=True, slots=True)
class FixedEntryIntoForceAuthority:
    """A fixed date proved by one parser-owned, byte-anchored source clause."""

    source_ref: str
    source_locator: str
    clause_text: str
    surface_rule_id: str
    scope: MetaClauseScope
    temporal_shape: MetaClauseTemporalShape
    effective_date: dt.date
    activation_rule: ActivationRule
    source_anchor: SourceAnchor
    excluded_target_state_commencements: tuple[
        ExcludedTargetStateCommencement, ...
    ] = ()
    provision_scoped_commencements: tuple[
        OwnLawProvisionScopedCommencement, ...
    ] = ()
    rule_id: str = FI_FIXED_ENTRY_INTO_FORCE_RULE_ID

    def __post_init__(self) -> None:
        if type(self.source_ref) is not str or not self.source_ref:
            raise ValueError("fixed entry-into-force authority requires source_ref")
        expected_locator = _AUTHORITY_LOCATOR_BY_RULE_ID.get(self.rule_id)
        if (
            type(self.source_locator) is not str
            or expected_locator is None
            or self.source_locator != expected_locator
        ):
            raise ValueError(
                "fixed entry-into-force authority has an unknown rule/locator pair"
            )
        if type(self.clause_text) is not str or not self.clause_text:
            raise ValueError("fixed entry-into-force authority requires clause text")
        if (
            type(self.surface_rule_id) is not str
            or self.surface_rule_id != "meta_parse:commencement"
        ):
            raise ValueError("fixed entry-into-force authority requires the commencement parser witness")
        if type(self.scope) is not MetaClauseScope or self.scope is not MetaClauseScope.LAW_WIDE:
            raise ValueError("fixed entry-into-force authority must be law-wide")
        if (
            type(self.temporal_shape) is not MetaClauseTemporalShape
            or self.temporal_shape is not MetaClauseTemporalShape.SIMPLE_FIXED_DATE
        ):
            raise ValueError("fixed entry-into-force authority requires a complete fixed-date clause")
        if (
            type(self.rule_id) is not str
            or self.rule_id not in _AUTHORITY_LOCATOR_BY_RULE_ID
        ):
            raise ValueError("fixed entry-into-force authority has an unknown rule id")
        if type(self.effective_date) is not dt.date:
            raise TypeError("fixed entry-into-force authority date must be exact date")
        if type(self.activation_rule) is not ActivationRule:
            raise TypeError("fixed entry-into-force authority rule must be exact ActivationRule")
        if type(self.source_anchor) is not SourceAnchor:
            raise TypeError("fixed entry-into-force authority anchor must be exact SourceAnchor")
        if type(self.excluded_target_state_commencements) is not tuple or any(
            type(exclusion) is not ExcludedTargetStateCommencement
            for exclusion in self.excluded_target_state_commencements
        ):
            raise TypeError("fixed authority exclusions must be exact typed carriers")
        if self.excluded_target_state_commencements and self.rule_id not in {
            FI_FIXED_ENTRY_INTO_FORCE_RULE_ID,
            FI_STATUTE_TEXT_WRAPPER_FIXED_DATE_RULE_ID,
        }:
            raise ValueError("unknown authority rule cannot carry target exclusions")
        if self.activation_rule.kind != "fixed_date":
            raise ValueError("fixed entry-into-force authority requires a fixed-date activation rule")
        if self.activation_rule.effective_date != self.effective_date.isoformat():
            raise ValueError("activation rule date disagrees with fixed entry-into-force authority")
        if self.activation_rule.raw_text != self.clause_text:
            raise ValueError("activation rule text disagrees with fixed entry-into-force authority")
        if self.source_anchor.source_artifact_id != self.source_ref:
            raise ValueError("source anchor artifact disagrees with fixed entry-into-force authority")
        if any(
            exclusion.source_anchor.source_artifact_id != self.source_ref
            for exclusion in self.excluded_target_state_commencements
        ):
            raise ValueError("target-state exclusion artifact disagrees with authority")
        clause_bytes = self.clause_text.encode("utf-8")
        if self.source_anchor.byte_len != len(clause_bytes):
            raise ValueError("source anchor length disagrees with fixed entry-into-force clause")
        expected_hash = "sha256:" + hashlib.sha256(clause_bytes).hexdigest()
        if self.source_anchor.quote_hash != expected_hash:
            raise ValueError("source anchor hash disagrees with fixed entry-into-force clause")
        if type(self.provision_scoped_commencements) is not tuple or any(
            type(companion) is not OwnLawProvisionScopedCommencement
            for companion in self.provision_scoped_commencements
        ):
            raise TypeError(
                "provision-scoped commencements must be exact typed carriers"
            )
        seen_provisions: set[tuple[str, LegalAddress]] = set()
        for companion in self.provision_scoped_commencements:
            if not companion.target_statute_id:
                raise ValueError(
                    "provision-scoped commencement requires a target statute id"
                )
            if companion.source_locator.startswith(
                "hcontainer:name=statuteTextWrapper"
            ):
                raise ValueError(
                    "provision-scoped commencement cannot use a statuteTextWrapper locator"
                )
            if companion.surface_rule_id == "meta_parse:commencement":
                raise ValueError(
                    "provision-scoped commencement cannot share the law-wide witness"
                )
            if companion.effective_date >= self.effective_date:
                raise ValueError(
                    "provision-scoped commencement must be strictly earlier "
                    "than the ordering date"
                )
            if companion.source_anchor.source_artifact_id != self.source_ref:
                raise ValueError(
                    "provision-scoped commencement artifact disagrees with authority"
                )
            identity = (companion.target_statute_id, companion.provision)
            if identity in seen_provisions:
                raise ValueError(
                    "provision-scoped commencements require distinct statute and address"
                )
            seen_provisions.add(identity)


@dataclass(frozen=True, slots=True)
class FixedEntryIntoForceQualification:
    """Total account of the narrow source-authority qualification attempt."""

    qualification_status: FixedEntryIntoForceQualificationStatus
    reason_code: str
    clause_snippet: str = ""
    authority: FixedEntryIntoForceAuthority | None = None
    cross_source_commencement_trigger: CrossSourceCommencementTrigger | None = None
    cross_act_commencement_change: CrossActCommencementChange | None = None
    cross_act_commencement_residual: CrossActCommencementResidual | None = None
    same_sentence_whole_act_validity: SameSentenceWholeActValidity | None = None

    def __post_init__(self) -> None:
        if type(self.qualification_status) is not FixedEntryIntoForceQualificationStatus:
            raise TypeError("qualification status must be exact FixedEntryIntoForceQualificationStatus")
        if type(self.reason_code) is not str or self.reason_code not in _QUALIFICATION_REASON_STATUS:
            raise ValueError("fixed entry-into-force qualification has unknown reason_code")
        if _QUALIFICATION_REASON_STATUS[self.reason_code] is not self.qualification_status:
            raise ValueError("qualification reason_code disagrees with status")
        if type(self.clause_snippet) is not str:
            raise TypeError("qualification clause_snippet must be exactly str")
        if self.authority is not None and type(self.authority) is not FixedEntryIntoForceAuthority:
            raise TypeError("qualification authority must be exact FixedEntryIntoForceAuthority")
        if (
            self.cross_source_commencement_trigger is not None
            and type(self.cross_source_commencement_trigger)
            is not CrossSourceCommencementTrigger
        ):
            raise TypeError(
                "qualification trigger must be exact CrossSourceCommencementTrigger"
            )
        if (
            self.cross_act_commencement_change is not None
            and type(self.cross_act_commencement_change)
            is not CrossActCommencementChange
        ):
            raise TypeError(
                "qualification cross-act change must be exact "
                "CrossActCommencementChange"
            )
        if (
            self.cross_act_commencement_residual is not None
            and type(self.cross_act_commencement_residual)
            is not CrossActCommencementResidual
        ):
            raise TypeError(
                "qualification cross-act residual must be exact "
                "CrossActCommencementResidual"
            )
        if (
            self.same_sentence_whole_act_validity is not None
            and type(self.same_sentence_whole_act_validity)
            is not SameSentenceWholeActValidity
        ):
            raise TypeError(
                "qualification fused validity must be exact "
                "SameSentenceWholeActValidity"
            )
        if len(self.clause_snippet) > 400:
            raise ValueError("fixed entry-into-force qualification clause snippet must be bounded")
        admitted_authority_count = sum(
            authority is not None
            for authority in (
                self.authority,
                self.cross_source_commencement_trigger,
            )
        )
        if (
            self.qualification_status
            is FixedEntryIntoForceQualificationStatus.QUALIFIED
        ) != (admitted_authority_count == 1):
            raise ValueError(
                "a qualified result requires exactly one admitted date authority"
            )
        if (
            self.authority is not None
            and self.clause_snippet != self.authority.clause_text[:400]
        ):
            raise ValueError("qualification clause snippet disagrees with fixed-date authority")
        if self.cross_act_commencement_change is not None and (
            self.qualification_status
            is not FixedEntryIntoForceQualificationStatus.QUALIFIED
            or self.reason_code != FI_CROSS_ACT_COMMENCEMENT_CHANGE_RULE_ID
            or self.authority is None
            or self.cross_act_commencement_change.source_ref
            != self.authority.source_ref
        ):
            raise ValueError(
                "cross-act commencement change requires its qualified own authority"
            )
        if self.cross_source_commencement_trigger is not None and (
            self.reason_code != FI_CROSS_SOURCE_COMMENCEMENT_TRIGGER_RULE_ID
            or self.cross_act_commencement_residual is None
            or self.cross_act_commencement_residual.source_ref
            != self.cross_source_commencement_trigger.target_statute_id
        ):
            raise ValueError(
                "cross-source trigger requires its preserved local residual"
            )
        if (
            self.cross_act_commencement_change is not None
            and self.cross_act_commencement_residual is not None
        ):
            raise ValueError(
                "a cross-act commencement candidate cannot be accepted and residual"
            )
        if self.cross_act_commencement_residual is not None:
            residual = self.cross_act_commencement_residual
            if (
                self.authority is not None
                and residual.source_ref != self.authority.source_ref
            ):
                raise ValueError(
                    "cross-act commencement residual source disagrees with authority"
                )
        fused_reason = (
            self.reason_code
            == FI_ENTRY_INTO_FORCE_SAME_SENTENCE_WHOLE_ACT_VALIDITY_RULE_ID
        )
        if fused_reason:
            if self.same_sentence_whole_act_validity is None or self.authority is None:
                raise ValueError(
                    "fused whole-act qualification requires authority and companion"
                )
            if self.authority.rule_id != FI_FIXED_ENTRY_INTO_FORCE_RULE_ID:
                raise ValueError(
                    "fused whole-act authority must remain the ordinary fixed-date rule"
                )
        elif self.same_sentence_whole_act_validity is not None:
            raise ValueError(
                "same-sentence whole-act validity is admitted only on the fused reason"
            )
        if self.same_sentence_whole_act_validity is not None:
            companion = self.same_sentence_whole_act_validity
            authority = self.authority
            assert authority is not None
            parse = companion.validity_parse
            if parse.effective_from != authority.effective_date:
                raise ValueError(
                    "fused whole-act validity commencement disagrees with authority"
                )
            if authority.clause_text not in companion.sentence_text:
                raise ValueError(
                    "fused whole-act sentence must contain the essive prefix clause"
                )
            if (
                companion.source_anchor.source_artifact_id
                != authority.source_anchor.source_artifact_id
            ):
                raise ValueError(
                    "fused whole-act validity artifact disagrees with authority"
                )
            prefix_bytes = authority.clause_text.encode("utf-8")
            sentence_bytes = companion.sentence_text.encode("utf-8")
            if not sentence_bytes.startswith(prefix_bytes):
                raise ValueError(
                    "fused whole-act sentence must begin with the essive prefix"
                )
            if (
                authority.source_anchor.byte_offset
                != companion.source_anchor.byte_offset
                or authority.source_anchor.byte_len != len(prefix_bytes)
            ):
                raise ValueError(
                    "fused whole-act essive prefix anchor disagrees with sentence"
                )


def _qualification(
    qualification_status: FixedEntryIntoForceQualificationStatus,
    reason_code: str,
    *,
    clause_snippet: str = "",
    authority: FixedEntryIntoForceAuthority | None = None,
    cross_source_commencement_trigger: CrossSourceCommencementTrigger | None = None,
    cross_act_commencement_change: CrossActCommencementChange | None = None,
    cross_act_commencement_residual: CrossActCommencementResidual | None = None,
    same_sentence_whole_act_validity: SameSentenceWholeActValidity | None = None,
) -> FixedEntryIntoForceQualification:
    return FixedEntryIntoForceQualification(
        qualification_status=qualification_status,
        reason_code=reason_code,
        clause_snippet=clause_snippet[:400],
        authority=authority,
        cross_source_commencement_trigger=cross_source_commencement_trigger,
        cross_act_commencement_change=cross_act_commencement_change,
        cross_act_commencement_residual=cross_act_commencement_residual,
        same_sentence_whole_act_validity=same_sentence_whole_act_validity,
    )


@dataclass(frozen=True, slots=True)
class _AccountedFixedCommencement:
    """Law-wide ordering clause plus admitted provision companions."""

    clause: SurfaceMetaClause
    provision_clauses: tuple[SurfaceMetaClause, ...]


def _is_closed_own_law_provision_commencement(clause: SurfaceMetaClause) -> bool:
    """The jo-only provision production, including the stored statute id."""

    witness = clause.witness
    return (
        clause.kind is MetaClauseKind.COMMENCEMENT
        and clause.scope is MetaClauseScope.TARGET_PROVISION
        and witness is not None
        and witness.rule_id == _PROVISION_COMMENCEMENT_WITNESS
        and clause.temporal_shape is MetaClauseTemporalShape.SIMPLE_FIXED_DATE
        and bool(clause.effective_date)
        and clause.temporal_qualifier == "jo"
        and _chapter_section_provision(clause.provision)
        and bool(clause.target_statute_id)
    )


def _own_law_provision_surface_ready(clause: SurfaceMetaClause) -> bool:
    """The same production before the insertion writer stores the statute id."""

    if clause.target_statute_id:
        return False
    witness = clause.witness
    return (
        clause.kind is MetaClauseKind.COMMENCEMENT
        and clause.scope is MetaClauseScope.TARGET_PROVISION
        and witness is not None
        and witness.rule_id == _PROVISION_COMMENCEMENT_WITNESS
        and clause.temporal_shape is MetaClauseTemporalShape.SIMPLE_FIXED_DATE
        and bool(clause.effective_date)
        and clause.temporal_qualifier == "jo"
        and _chapter_section_provision(clause.provision)
    )


def _amending_act_source_year(source_ref: str) -> int | None:
    year_text, separator, number_text = source_ref.partition("/")
    if separator != "/" or len(year_text) != 4 or not year_text.isdigit() or not number_text:
        return None
    return int(year_text)


def _enacting_clause_text(act: etree._Element) -> str | None:
    formulas = tuple(act.findall('.//{*}formula[@name="enactingClause"]'))
    if len(formulas) != 1:
        return None
    parts = tuple(formulas[0].itertext())
    if any(type(part) is not str for part in parts):
        raise TypeError("enacting clause text must contain exact strings")
    return "".join(cast(tuple[str, ...], parts))


def _bind_own_law_provision_statute(
    act: etree._Element,
    clauses: tuple[SurfaceMetaClause, ...],
    *,
    source_ref: str,
) -> tuple[SurfaceMetaClause, ...]:
    """Copy the insertion writer's statute id onto ready provision clauses.

    A missing id leaves those clauses unbound. The tail then fails and the
    container stays deferred. No other function fills the id.
    """

    if not any(_own_law_provision_surface_ready(clause) for clause in clauses):
        return clauses
    source_year = _amending_act_source_year(source_ref)
    enacting_clause = (
        _enacting_clause_text(act) if source_year is not None else None
    )
    statute_id = (
        parse_insertion_affected_statute(enacting_clause, source_year)
        if source_year is not None and enacting_clause is not None
        else None
    )
    if statute_id is None:
        return clauses
    return tuple(
        replace(clause, target_statute_id=statute_id)
        if _own_law_provision_surface_ready(clause)
        else clause
        for clause in clauses
    )


def _provision_companions_fit_ordering(
    selected: SurfaceMetaClause,
    provision_clauses: tuple[SurfaceMetaClause, ...],
) -> bool:
    try:
        ordering = dt.date.fromisoformat(selected.effective_date)
    except ValueError:
        return False
    seen: set[tuple[str, tuple[tuple[str, str], ...]]] = set()
    for clause in provision_clauses:
        provision = clause.provision
        if provision is None:
            return False
        try:
            companion_date = dt.date.fromisoformat(clause.effective_date)
        except ValueError:
            return False
        if companion_date >= ordering:
            return False
        identity = (clause.target_statute_id, provision.path)
        if identity in seen:
            return False
        seen.add(identity)
    return True


def _accounted_fixed_commencement(
    selected: SurfaceMetaClause,
    clauses: tuple[SurfaceMetaClause, ...],
) -> _AccountedFixedCommencement | None:
    provision_clauses = tuple(
        clause
        for clause in clauses
        if clause is not selected and _is_closed_own_law_provision_commencement(clause)
    )
    if not _provision_companions_fit_ordering(selected, provision_clauses):
        return None
    return _AccountedFixedCommencement(selected, provision_clauses)


@dataclass(frozen=True, slots=True)
class _FusedSameSentenceAccount:
    """Closed fused sentence with parser-owned commencement and validity facts."""

    sentence_text: str
    commencement_clause: SurfaceMetaClause
    commencement_prefix_text: str
    validity_parse: WholeLawValidityParse


def _paragraph_is_one_closed_sentence(paragraph_text: str) -> bool:
    normalized = " ".join(_normalize_fi_parse_text(paragraph_text).split())
    sentences = [
        segment.strip()
        for segment in _META_SENTENCE_SPLIT.split(normalized)
        if segment.strip()
    ]
    return len(sentences) == 1 and sentences[0] == normalized


def _try_closed_fused_same_sentence_paragraph(
    paragraph_text: str,
) -> _FusedSameSentenceAccount | None:
    """Admit one closed ``tulee voimaan … ja on voimassa …`` sentence."""

    if not _paragraph_is_one_closed_sentence(paragraph_text):
        return None
    coordinator = _FUSED_COMMENCEMENT_COORDINATOR_RE.search(paragraph_text)
    if coordinator is None:
        return None
    commencement_prefix_text = paragraph_text[: coordinator.start()].strip()
    if not commencement_prefix_text:
        return None
    normalized_sentence = _normalize_fi_parse_text(paragraph_text)
    validity_parse = parse_whole_law_validity(normalized_sentence)
    if validity_parse is None:
        return None
    if validity_parse.bound_kind != "stated_expiry":
        return None
    if validity_parse.earlier_termination_possible:
        return None
    if validity_parse.valid_until is None or validity_parse.effective_from is None:
        return None
    if validity_parse.valid_until <= validity_parse.effective_from:
        return None
    if validity_parse.ambiguous_years:
        return None
    if validity_parse.rule_id != RULE_FI_FIXED_TERM_DAY_FIRST:
        return None
    surface_clauses = tuple(extract_meta_surface_clauses(normalized_sentence))
    if len(surface_clauses) != 1:
        return None
    expiry_clause = surface_clauses[0]
    expiry_witness = expiry_clause.witness
    if (
        expiry_clause.kind is not MetaClauseKind.EXPIRY
        or expiry_witness is None
        or expiry_witness.rule_id != "meta_parse:expiry"
    ):
        return None
    normalized_clauses = " ".join(
        " ".join(clause.text.split()) for clause in surface_clauses
    )
    if " ".join(normalized_sentence.split()) != normalized_clauses:
        return None
    commencement_clauses = tuple(
        extract_meta_surface_clauses(
            _normalize_fi_parse_text(commencement_prefix_text)
        )
    )
    if len(commencement_clauses) != 1:
        return None
    commencement_clause = commencement_clauses[0]
    if (
        commencement_clause.kind is not MetaClauseKind.COMMENCEMENT
        or commencement_clause.scope is not MetaClauseScope.LAW_WIDE
        or commencement_clause.temporal_shape
        is not MetaClauseTemporalShape.SIMPLE_FIXED_DATE
        or commencement_clause.witness is None
        or commencement_clause.witness.rule_id != "meta_parse:commencement"
    ):
        return None
    try:
        commencement_date = dt.date.fromisoformat(commencement_clause.effective_date)
    except ValueError:
        return None
    if commencement_date != validity_parse.effective_from:
        return None
    return _FusedSameSentenceAccount(
        sentence_text=paragraph_text.strip(),
        commencement_clause=commencement_clause,
        commencement_prefix_text=commencement_prefix_text,
        validity_parse=validity_parse,
    )


# Transition witnesses that may sit beside one law-wide ordering date.
# ``meta_parse:transition`` is the broad classifier and is not an account.
_ACCOUNTED_TRANSITION_TAIL_WITNESSES = frozenset(
    {
        "meta_parse:precommencement_implementation_transition",
        "meta_parse:precommencement_implementation_transition_for_clause",
        "meta_parse:precommencement_applicability_transition",
        PRIOR_ACT_ASSESSMENT_SAVINGS_RULE_ID,
        PENDING_MATTER_PRIOR_RULES_RULE_ID,
        REMAND_DECIDED_UNDER_NEW_LAW_RULE_ID,
        SPECIAL_RIGHT_GRANT_RULE_ID,
        SPECIAL_RIGHT_CONTINUATION_RULE_ID,
        PENDING_APPEAL_UNDER_NEW_LAW_RULE_ID,
        PRECOMMENCEMENT_PENDING_PRIOR_RULES_RULE_ID,
    }
)


def _clause_is_accounted_transition_tail(clause: SurfaceMetaClause) -> bool:
    witness = clause.witness
    if witness is None:
        return False
    if (
        clause.kind is MetaClauseKind.OTHER
        and witness.rule_id == ENTRY_INTO_FORCE_REPEAL_TAIL_RULE_ID
    ):
        return True
    if clause.kind is not MetaClauseKind.TRANSITION:
        return False
    return witness.rule_id in _ACCOUNTED_TRANSITION_TAIL_WITNESSES


def _try_fused_same_sentence_across_paragraphs(
    paragraphs: tuple[etree._Element, ...],
) -> _FusedSameSentenceAccount | None:
    """Admit fused paragraph 0 plus only already-accounted sibling tails."""

    if not paragraphs:
        return None
    fused = _try_closed_fused_same_sentence_paragraph(_paragraph_text(paragraphs[0]))
    if fused is None:
        return None
    for paragraph in paragraphs[1:]:
        paragraph_text = _paragraph_text(paragraph)
        paragraph_clauses = tuple(extract_meta_surface_clauses(paragraph_text))
        if len(paragraph_clauses) != 1:
            return None
        clause = paragraph_clauses[0]
        if not _clause_is_accounted_transition_tail(clause):
            return None
        normalized_source = " ".join(paragraph_text.split())
        normalized_clauses = " ".join(
            " ".join(item.text.split()) for item in paragraph_clauses
        )
        if normalized_source != normalized_clauses:
            return None
    return fused


def _qualify_fused_same_sentence_whole_act_validity(
    account: _FusedSameSentenceAccount,
    *,
    source_ref: str,
    source_bytes: bytes,
) -> FixedEntryIntoForceQualification:
    commencement_clause = replace(
        account.commencement_clause,
        text=account.commencement_prefix_text,
    )
    base = _qualify_validated_fixed_clause(
        clause=commencement_clause,
        clause_text=account.commencement_prefix_text,
        source_ref=source_ref,
        source_bytes=source_bytes,
        source_locator=_ENTRY_INTO_FORCE_SOURCE_LOCATOR,
        rule_id=FI_FIXED_ENTRY_INTO_FORCE_RULE_ID,
    )
    if (
        base.qualification_status
        is not FixedEntryIntoForceQualificationStatus.QUALIFIED
        or base.authority is None
    ):
        return base
    sentence_anchor = compute_source_anchor(
        source_artifact_id=source_ref,
        raw_bytes=source_bytes,
        clause_text=account.sentence_text,
    )
    if sentence_anchor is None:
        occurrence_count = source_bytes.count(account.sentence_text.encode("utf-8"))
        return _qualification(
            FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY,
            (
                "fi_entry_into_force_anchor_nonunique_legacy_deferred"
                if occurrence_count > 1
                else "fi_entry_into_force_anchor_noncontiguous_legacy_deferred"
            ),
            clause_snippet=account.sentence_text,
        )
    companion = SameSentenceWholeActValidity(
        sentence_text=account.sentence_text,
        validity_parse=account.validity_parse,
        source_anchor=sentence_anchor,
    )
    return _qualification(
        FixedEntryIntoForceQualificationStatus.QUALIFIED,
        FI_ENTRY_INTO_FORCE_SAME_SENTENCE_WHOLE_ACT_VALIDITY_RULE_ID,
        clause_snippet=account.commencement_prefix_text,
        authority=base.authority,
        same_sentence_whole_act_validity=companion,
    )


def _typed_commencement_with_accounted_tail(
    clauses: tuple[SurfaceMetaClause, ...],
    paragraph_text: str,
) -> _AccountedFixedCommencement | None:
    """Select one fixed commencement when every compound tail is typed.

    Some Finlex entry-into-force paragraphs put a law-wide fixed date next to
    a separate named transition sentence.  The date authority may bind the
    commencement sentence only when the parser owns every sentence in the
    paragraph and each remaining clause is a named transition production, the
    repeal tail, or the closed provision-scoped commencement. A broad
    transition witness stays on the legacy/unresolved path.
    """

    fixed_commencements = tuple(
        clause
        for clause in clauses
        if (
            clause.kind is MetaClauseKind.COMMENCEMENT
            and clause.scope is MetaClauseScope.LAW_WIDE
            and clause.temporal_shape is MetaClauseTemporalShape.SIMPLE_FIXED_DATE
            and clause.witness is not None
        )
    )
    if len(fixed_commencements) != 1 or len(clauses) < 2:
        return None
    selected = fixed_commencements[0]
    for clause in clauses:
        if clause is selected:
            continue
        witness = clause.witness
        if (
            clause.kind is MetaClauseKind.TRANSITION
            and witness is not None
            and witness.rule_id in _ACCOUNTED_TRANSITION_TAIL_WITNESSES
        ):
            continue
        if (
            clause.kind is MetaClauseKind.OTHER
            and witness is not None
            and witness.rule_id == ENTRY_INTO_FORCE_REPEAL_TAIL_RULE_ID
        ):
            continue
        if _is_closed_own_law_provision_commencement(clause):
            continue
        return None
    normalized_source = " ".join(paragraph_text.split())
    normalized_clauses = " ".join(
        " ".join(clause.text.split()) for clause in clauses
    )
    if normalized_source != normalized_clauses:
        return None
    return _accounted_fixed_commencement(selected, clauses)


def _typed_commencement_across_paragraphs(
    paragraphs: tuple[etree._Element, ...],
    *,
    act: etree._Element,
    source_ref: str,
) -> _AccountedFixedCommencement | None:
    """Select one fixed commencement from a fully accounted paragraph group.

    Finlex has a second, structurally equivalent layout for the narrow
    law-wide family: the commencement sentence and its pre-commencement
    transition are separate ``content/p`` units instead of sentences in one
    paragraph.  Paragraph boundaries are not legal authority by themselves,
    so this helper admits the layout only after the canonical meta parser owns
    every non-empty paragraph and finds exactly one law-wide fixed date.  A
    competing commencement, an unparsed sentence, or any other meta family
    keeps the legacy residual visible. The closed provision-scoped
    commencement and the closed transition tails are admitted beside
    that date. A broad transition witness is not one of those tails.
    """

    if len(paragraphs) < 2:
        return None
    clauses: list[SurfaceMetaClause] = []
    for paragraph in paragraphs:
        paragraph_text = _paragraph_text(paragraph)
        paragraph_clauses = tuple(extract_meta_surface_clauses(paragraph_text))
        if not paragraph_clauses:
            return None
        normalized_source = " ".join(paragraph_text.split())
        normalized_clauses = " ".join(
            " ".join(clause.text.split()) for clause in paragraph_clauses
        )
        if normalized_source != normalized_clauses:
            return None
        clauses.extend(paragraph_clauses)
    clauses = list(
        _bind_own_law_provision_statute(
            act,
            tuple(clauses),
            source_ref=source_ref,
        )
    )

    fixed_commencements = tuple(
        clause
        for clause in clauses
        if (
            clause.kind is MetaClauseKind.COMMENCEMENT
            and clause.scope is MetaClauseScope.LAW_WIDE
            and clause.temporal_shape is MetaClauseTemporalShape.SIMPLE_FIXED_DATE
            and clause.witness is not None
        )
    )
    if len(fixed_commencements) != 1:
        return None
    selected = fixed_commencements[0]
    for clause in clauses:
        if clause is selected:
            continue
        witness = clause.witness
        if witness is None:
            return None
        if (
            clause.kind is MetaClauseKind.OTHER
            and witness.rule_id == ENTRY_INTO_FORCE_REPEAL_TAIL_RULE_ID
        ):
            continue
        if _is_closed_own_law_provision_commencement(clause):
            continue
        if clause.kind is not MetaClauseKind.TRANSITION:
            return None
        if witness.rule_id not in _ACCOUNTED_TRANSITION_TAIL_WITNESSES:
            return None
    return _accounted_fixed_commencement(selected, tuple(clauses))


def _attach_cross_act_commencement_residual(
    qualification: FixedEntryIntoForceQualification,
    residual: CrossActCommencementResidual,
) -> FixedEntryIntoForceQualification:
    """Carry a foreign-schedule residual beside the independent own-law result."""

    if (
        qualification.cross_act_commencement_change is not None
        or qualification.cross_act_commencement_residual is not None
    ):
        raise ValueError(
            "cross-act commencement accounting may be attached exactly once"
        )
    return FixedEntryIntoForceQualification(
        qualification_status=qualification.qualification_status,
        reason_code=qualification.reason_code,
        clause_snippet=qualification.clause_snippet,
        authority=qualification.authority,
        cross_source_commencement_trigger=(
            qualification.cross_source_commencement_trigger
        ),
        cross_act_commencement_residual=residual,
        same_sentence_whole_act_validity=(
            qualification.same_sentence_whole_act_validity
        ),
    )


def admit_cross_source_commencement_trigger(
    qualification: FixedEntryIntoForceQualification,
    *,
    target_statute_id: str,
    witness: SeparateCommencementLawWitness | None,
) -> FixedEntryIntoForceQualification:
    """Admit one exact later-instrument trigger over a preserved local residual."""

    if witness is None:
        return qualification
    if type(qualification) is not FixedEntryIntoForceQualification:
        raise TypeError("cross-source trigger admission requires exact qualification")
    if (
        qualification.qualification_status
        is not FixedEntryIntoForceQualificationStatus.UNRESOLVED
        or qualification.reason_code
        != "fi_cross_act_commencement_pending_decree_unresolved"
        or qualification.authority is not None
        or qualification.cross_source_commencement_trigger is not None
        or qualification.cross_act_commencement_residual is None
    ):
        raise ValueError(
            "cross-source trigger may resolve only the exact pending-decree residual"
        )
    if type(witness) is not SeparateCommencementLawWitness:
        raise TypeError(
            "cross-source trigger admission requires exact commencement witness"
        )
    if (
        type(target_statute_id) is not str
        or not target_statute_id
        or witness.target_statute_id != target_statute_id
        or witness.target_instrument_version_ids != (target_statute_id,)
        or not witness.target_instrument_id
        or witness.rule_id
        != "fi_separate_commencement_target_instrument_version_v1"
        or witness.source_anchor is None
    ):
        raise ValueError(
            "cross-source trigger witness does not bind the exact target version"
        )
    trigger = CrossSourceCommencementTrigger(
        target_statute_id=target_statute_id,
        target_instrument_id=witness.target_instrument_id,
        trigger_source_ref=witness.commencement_statute_id,
        trigger_source_provision_ref=witness.source_provision_ref,
        clause_text=witness.source_text,
        effective_date=witness.effective_date,
        source_anchor=witness.source_anchor,
        activation_rule=ActivationRule(
            kind="fixed_date",
            effective_date=witness.effective_date.isoformat(),
            raw_text=witness.source_text,
        ),
    )
    return _qualification(
        FixedEntryIntoForceQualificationStatus.QUALIFIED,
        FI_CROSS_SOURCE_COMMENCEMENT_TRIGGER_RULE_ID,
        clause_snippet=qualification.clause_snippet,
        cross_source_commencement_trigger=trigger,
        cross_act_commencement_residual=(
            qualification.cross_act_commencement_residual
        ),
    )


def _build_own_law_provision_commencements(
    *,
    provision_clauses: tuple[SurfaceMetaClause, ...],
    source_ref: str,
    source_bytes: bytes,
) -> tuple[OwnLawProvisionScopedCommencement, ...] | FixedEntryIntoForceQualification:
    """Copy stored provision facts onto companions. Do not re-read the sentence."""

    companions: list[OwnLawProvisionScopedCommencement] = []
    for clause in provision_clauses:
        if not _is_closed_own_law_provision_commencement(clause):
            return _qualification(
                FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY,
                "fi_entry_into_force_unrecognized_clause_legacy_family_deferred",
                clause_snippet=clause.text,
            )
        source_anchor = compute_source_anchor(
            source_artifact_id=source_ref,
            raw_bytes=source_bytes,
            clause_text=clause.text,
        )
        if source_anchor is None:
            occurrence_count = source_bytes.count(clause.text.encode("utf-8"))
            return _qualification(
                FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY,
                (
                    "fi_entry_into_force_anchor_nonunique_legacy_deferred"
                    if occurrence_count > 1
                    else "fi_entry_into_force_anchor_noncontiguous_legacy_deferred"
                ),
                clause_snippet=clause.text,
            )
        provision = clause.provision
        if provision is None:
            return _qualification(
                FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY,
                "fi_entry_into_force_unrecognized_clause_legacy_family_deferred",
                clause_snippet=clause.text,
            )
        try:
            companion_date = dt.date.fromisoformat(clause.effective_date)
        except ValueError:
            return _qualification(
                FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY,
                "fi_entry_into_force_unrecognized_clause_legacy_family_deferred",
                clause_snippet=clause.text,
            )
        companions.append(
            OwnLawProvisionScopedCommencement(
                source_locator=_provision_scoped_commencement_locator(
                    source_anchor.byte_offset
                ),
                clause_text=clause.text,
                surface_rule_id=_PROVISION_COMMENCEMENT_WITNESS,
                scope=MetaClauseScope.TARGET_PROVISION,
                target_statute_id=clause.target_statute_id,
                provision=provision,
                effective_date=companion_date,
                temporal_qualifier=CommencementTemporalQualifier.JO,
                source_anchor=source_anchor,
            )
        )
    return tuple(companions)


def _qualify_validated_fixed_clause(
    *,
    clause: SurfaceMetaClause,
    clause_text: str,
    source_ref: str,
    source_bytes: bytes,
    source_locator: str,
    rule_id: str,
    preceding_context_text: str = "",
    excluded_target_state_commencements: tuple[
        ExcludedTargetStateCommencement, ...
    ] = (),
    provision_clauses: tuple[SurfaceMetaClause, ...] = (),
) -> FixedEntryIntoForceQualification:
    """Lower and byte-bind one parser-validated fixed commencement clause.

    Only the selected law-wide clause is lowered. Provision companions are
    copied from the admitted sibling clauses.
    """

    lowering = activation_rules_from_meta_clauses_with_findings((clause,))
    if lowering.findings or len(lowering.activation_rules) != 1:
        return _qualification(
            FixedEntryIntoForceQualificationStatus.UNRESOLVED,
            "fi_entry_into_force_temporal_lowering_unresolved",
            clause_snippet=clause_text,
        )
    activation_rule = lowering.activation_rules[0]
    if activation_rule.kind != "fixed_date":
        return _qualification(
            FixedEntryIntoForceQualificationStatus.UNRESOLVED,
            "fi_entry_into_force_not_fixed_date",
            clause_snippet=clause_text,
        )
    source_anchor = compute_source_anchor(
        source_artifact_id=source_ref,
        raw_bytes=source_bytes,
        clause_text=clause_text,
    )
    if source_anchor is None and preceding_context_text:
        source_anchor = compute_source_anchor_after_unique_context(
            source_artifact_id=source_ref,
            raw_bytes=source_bytes,
            clause_text=clause_text,
            preceding_context_text=preceding_context_text,
        )
    if source_anchor is None:
        occurrence_count = source_bytes.count(clause_text.encode("utf-8"))
        return _qualification(
            FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY,
            (
                "fi_entry_into_force_anchor_nonunique_legacy_deferred"
                if occurrence_count > 1
                else "fi_entry_into_force_anchor_noncontiguous_legacy_deferred"
            ),
            clause_snippet=clause_text,
        )
    built_companions = _build_own_law_provision_commencements(
        provision_clauses=provision_clauses,
        source_ref=source_ref,
        source_bytes=source_bytes,
    )
    if type(built_companions) is FixedEntryIntoForceQualification:
        return built_companions
    # The branch above returned the qualification carrier.
    companions = cast(
        tuple[OwnLawProvisionScopedCommencement, ...],
        built_companions,
    )
    authority = FixedEntryIntoForceAuthority(
        source_ref=source_ref,
        source_locator=source_locator,
        clause_text=clause_text,
        surface_rule_id=(
            clause.witness.rule_id
            if clause.witness is not None
            else ""
        ),
        scope=clause.scope,
        temporal_shape=clause.temporal_shape,
        effective_date=dt.date.fromisoformat(activation_rule.effective_date),
        activation_rule=activation_rule,
        source_anchor=source_anchor,
        excluded_target_state_commencements=(
            excluded_target_state_commencements
        ),
        provision_scoped_commencements=companions,
        rule_id=rule_id,
    )
    return _qualification(
        FixedEntryIntoForceQualificationStatus.QUALIFIED,
        rule_id,
        clause_snippet=clause_text,
        authority=authority,
    )


def validate_legacy_compatibility_temporal_result(
    qualification: FixedEntryIntoForceQualification,
    *,
    effective_date: dt.date | None,
    effective_step: str,
) -> None:
    """Validate the maintained legacy owner's closed result vocabulary."""

    if (
        qualification.qualification_status
        is not FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY
    ):
        return
    if effective_step in {"text_regex", "publication_date", "separate_commencement_law"}:
        if type(effective_date) is not dt.date:
            raise ValueError("dated legacy compatibility step requires exact date")
        return
    if effective_step in {"contingent_text", "absent"}:
        if effective_date is not None:
            raise ValueError("undated legacy compatibility step cannot carry a date")
        return
    raise ValueError("legacy compatibility qualification has an unknown effective step")


def _bounded_descendant_text(element: etree._Element) -> str:
    parts = tuple(element.itertext())
    if any(type(part) is not str for part in parts):
        raise TypeError("entry-into-force XML text must contain exact strings")
    return "".join(cast(tuple[str, ...], parts)).strip()[:400]


def _bounded_failure_snippet(
    *,
    context: str,
    offending_text: str,
) -> str:
    """Keep the concrete offending unit visible inside the 400-char bound."""

    offender = offending_text.strip()
    if not offender:
        return context.strip()[:400]
    if len(offender) >= 400:
        return offender[:400]
    clean_context = context.strip()
    if not clean_context or len(offender) >= 397:
        return offender
    separator = " | "
    context_budget = max(
        0,
        400 - len(separator) - len(offender),
    )
    return (
        clean_context[:context_budget]
        + separator
        + offender
    )


def _bounded_source_unit_text(unit: etree._Element) -> str:
    if type(unit.tag) is str:
        return _bounded_descendant_text(unit)
    if type(unit.text) is str and unit.text.strip():
        return unit.text.strip()[:400]
    return f"unexpected XML unit {type(unit).__name__}"


def _legacy_family_has_conflicting_law_wide_rules(
    paragraphs: tuple[etree._Element, ...],
) -> bool:
    """Reject detectable conflicts before handing an unpromoted family back."""

    semantic_keys: set[tuple[str, str, str]] = set()
    for paragraph in paragraphs:
        text_parts = tuple(paragraph.itertext())
        if any(type(part) is not str for part in text_parts):
            raise TypeError("entry-into-force paragraph text must contain exact strings")
        paragraph_text = "".join(cast(tuple[str, ...], text_parts)).strip()
        clauses = tuple(
            clause
            for clause in extract_meta_surface_clauses(paragraph_text)
            if (
                clause.kind is MetaClauseKind.COMMENCEMENT
                and clause.scope is MetaClauseScope.LAW_WIDE
                and clause.temporal_shape
                in {
                    MetaClauseTemporalShape.SIMPLE_FIXED_DATE,
                    MetaClauseTemporalShape.NON_FIXED_LAW_WIDE,
                }
            )
        )
        lowering = activation_rules_from_meta_clauses_with_findings(clauses)
        semantic_keys.update(
            (rule.kind, rule.effective_date, rule.condition_ref)
            for rule in lowering.activation_rules
        )
    return len(semantic_keys) > 1


def _paragraph_text(paragraph: etree._Element) -> str:
    text_parts = tuple(paragraph.itertext())
    if any(type(part) is not str for part in text_parts):
        raise TypeError("entry-into-force paragraph text must contain exact strings")
    return "".join(cast(tuple[str, ...], text_parts)).strip()


def _element_qname_matches(
    element: etree._Element,
    *,
    localname: str,
    namespace: str | None,
) -> bool:
    """Return whether a real XML element has the exact source-vocabulary name."""

    if type(element.tag) is not str:
        return False
    qname = etree.QName(element)
    return qname.localname == localname and qname.namespace == namespace


def _element_attributes_are_closed(
    element: etree._Element,
    allowed: Mapping[str, str | None],
) -> bool:
    """Require every load-bearing attribute to be explicitly owned."""

    for attribute_name, value in element.attrib.items():
        if attribute_name not in allowed:
            return False
        expected = allowed[attribute_name]
        if expected is not None and value != expected:
            return False
    return True


def _direct_text_gaps_are_whitespace(element: etree._Element) -> bool:
    """Reject semantic text outside an element's explicitly owned children."""

    gaps = (element.text, *(child.tail for child in element))
    return all(
        gap is None
        or (type(gap) is str and not gap.strip())
        for gap in gaps
    )


def _contextual_target_commencement_clauses(
    *,
    preamble_text: str,
    paragraph: etree._Element,
) -> tuple[SurfaceMetaClause, ...]:
    """Return target-scoped commencement clauses or an empty rejection."""

    clauses = tuple(
        clause
        for clause in extract_target_framed_meta_surface_clauses(
            preamble_text=preamble_text,
            payload_text=_paragraph_text(paragraph),
        )
        if clause.kind is MetaClauseKind.COMMENCEMENT
    )
    if not clauses or any(
        clause.scope
        not in {
            MetaClauseScope.TARGET_PROVISION,
            MetaClauseScope.TARGET_INSTRUMENT,
        }
        or clause.witness is None
        for clause in clauses
    ):
        return ()
    return clauses


def _statute_wrapper_commencement_paragraphs(
    tree: etree._Element,
) -> tuple[etree._Element, ...]:
    """Inventory every parser-recognized commencement unit in flat wrappers.

    Terminality is an authorization predicate applied later.  Discovery must
    retain nonterminal claims so that a competing date cannot disappear merely
    because a publisher placed trailing material after it.
    """

    candidates: list[etree._Element] = []
    for wrapper in tree.findall('.//{*}hcontainer[@name="statuteTextWrapper"]'):
        contents = tuple(
            child
            for child in wrapper
            if (
                type(child.tag) is str
                and etree.QName(child).localname == "content"
            )
        )
        for content in contents:
            for paragraph in content:
                if type(paragraph.tag) is not str:
                    continue
                if any(
                    clause.kind is MetaClauseKind.COMMENCEMENT
                    for clause in extract_meta_surface_clauses(
                        _paragraph_text(paragraph)
                    )
                ):
                    candidates.append(paragraph)
    return tuple(candidates)


def _enacting_clause_embedded_commencement_blocks(
    tree: etree._Element,
) -> tuple[etree._Element, ...]:
    """Discover parser-owned commencement clauses in the historical formula lane."""

    candidates: list[etree._Element] = []
    for block in tree.findall(
        './/{*}preamble/{*}formula[@name="enactingClause"]/'
        '{*}blockContainer/{*}block[@name="substitutions"]'
    ):
        if any(
            clause.kind is MetaClauseKind.COMMENCEMENT
            for clause in extract_meta_surface_clauses(_paragraph_text(block))
        ):
            candidates.append(block)
    return tuple(candidates)


def _qualify_enacting_clause_embedded_commencement(
    *,
    act: etree._Element,
    broad_candidates: tuple[etree._Element, ...],
    source_ref: str,
    source_bytes: bytes,
) -> FixedEntryIntoForceQualification:
    """Qualify the one proved fixed-date sentence embedded in an action block."""

    snippet = " | ".join(_paragraph_text(block) for block in broad_candidates)[:400]
    preambles = tuple(act.findall("./{*}preamble"))
    direct_candidates = (
        _enacting_clause_embedded_commencement_blocks(act)
        if len(preambles) == 1
        else ()
    )
    if len(direct_candidates) != len(broad_candidates):
        return _qualification(
            FixedEntryIntoForceQualificationStatus.UNRESOLVED,
            "fi_enacting_clause_embedded_commencement_outside_act_preamble",
            clause_snippet=snippet,
        )
    formulas = (
        tuple(preambles[0].findall('./{*}formula[@name="enactingClause"]'))
        if len(preambles) == 1
        else ()
    )
    formula_children = (
        tuple(etree.QName(child).localname for child in formulas[0])
        if len(formulas) == 1
        else ()
    )
    block_containers = (
        tuple(
            child
            for child in formulas[0]
            if etree.QName(child).localname == "blockContainer"
        )
        if len(formulas) == 1
        else ()
    )
    blocks = (
        tuple(block_containers[0])
        if len(block_containers) == 1
        else ()
    )
    if (
        len(preambles) != 1
        or len(formulas) != 1
        or formula_children != ("p", "blockContainer")
        or len(block_containers) != 1
        or len(blocks) != 1
        or blocks[0].get("name") != "substitutions"
        or len(direct_candidates) != 1
        or direct_candidates[0] is not blocks[0]
    ):
        return _qualification(
            FixedEntryIntoForceQualificationStatus.UNRESOLVED,
            "fi_enacting_clause_embedded_commencement_shape_ambiguous",
            clause_snippet=snippet,
        )
    block_text = _paragraph_text(blocks[0])
    clauses = tuple(extract_meta_surface_clauses(block_text))
    commencement_clauses = tuple(
        clause
        for clause in clauses
        if clause.kind is MetaClauseKind.COMMENCEMENT
    )
    transition_clauses = tuple(
        clause
        for clause in clauses
        if clause.kind is MetaClauseKind.TRANSITION
    )
    if (
        len(commencement_clauses) != 1
        or len(transition_clauses) > 1
        or len(clauses)
        != len(commencement_clauses) + len(transition_clauses)
        or any(
            transition.witness is None
            or transition.witness.rule_id
            != "meta_parse:precommencement_implementation_transition"
            for transition in transition_clauses
        )
    ):
        return _qualification(
            FixedEntryIntoForceQualificationStatus.UNRESOLVED,
            "fi_enacting_clause_embedded_commencement_shape_ambiguous",
            clause_snippet=snippet,
        )
    clause = commencement_clauses[0]
    if (
        clause.kind is not MetaClauseKind.COMMENCEMENT
        or clause.scope is not MetaClauseScope.LAW_WIDE
        or clause.temporal_shape is not MetaClauseTemporalShape.SIMPLE_FIXED_DATE
        or clause.witness is None
    ):
        return _qualification(
            FixedEntryIntoForceQualificationStatus.UNRESOLVED,
            "fi_enacting_clause_embedded_commencement_scope_unresolved",
            clause_snippet=clause.text,
        )
    return _qualify_validated_fixed_clause(
        clause=clause,
        clause_text=clause.text,
        source_ref=source_ref,
        source_bytes=source_bytes,
        source_locator=_ENACTING_CLAUSE_EMBEDDED_SOURCE_LOCATOR,
        rule_id=FI_ENACTING_CLAUSE_EMBEDDED_FIXED_DATE_RULE_ID,
    )


@dataclass(frozen=True, slots=True)
class _WrapperTargetStateAccounting:
    """Closed result for proving flat-wrapper claims belong to the target."""

    exclusions: tuple[ExcludedTargetStateCommencement, ...] = ()
    reason_code: str = ""
    clause_snippet: str = ""

    @property
    def accepted(self) -> bool:
        return not self.reason_code


@dataclass(frozen=True, slots=True)
class _WrapperCommencementAnalysis:
    """Parser-owned classification of one discovered wrapper paragraph."""

    paragraph: etree._Element
    clauses: tuple[SurfaceMetaClause, ...]
    contextual_target_clauses: tuple[SurfaceMetaClause, ...]

    @property
    def is_simple_fixed_law_wide(self) -> bool:
        if len(self.clauses) != 1:
            return False
        clause = self.clauses[0]
        return (
            clause.kind is MetaClauseKind.COMMENCEMENT
            and clause.scope is MetaClauseScope.LAW_WIDE
            and clause.witness is not None
            and clause.text == _paragraph_text(self.paragraph)
            and clause.temporal_shape
            is MetaClauseTemporalShape.SIMPLE_FIXED_DATE
        )


def _account_wrapper_target_state(
    *,
    act: etree._Element,
    body: etree._Element,
    broad_candidates: tuple[etree._Element, ...],
    source_ref: str,
    source_bytes: bytes,
) -> _WrapperTargetStateAccounting:
    """Prove every wrapper commencement claim is amended-target payload."""

    wrappers = tuple(
        child
        for child in body
        if (
            type(child.tag) is str
            and etree.QName(child).localname == "hcontainer"
            and child.get("name") == "statuteTextWrapper"
        )
    )
    snippet = " | ".join(_paragraph_text(p) for p in broad_candidates)[:400]
    if len(wrappers) != 1:
        return _WrapperTargetStateAccounting(
            reason_code="fi_statute_text_wrapper_commencement_container_ambiguous",
            clause_snippet=snippet,
        )
    wrapper = wrappers[0]
    contents = tuple(
        child for child in wrapper if etree.QName(child).localname == "content"
    )
    if len(contents) != 1 or len(wrapper) != 1:
        return _WrapperTargetStateAccounting(
            reason_code="fi_statute_text_wrapper_commencement_content_ambiguous",
            clause_snippet=snippet,
        )
    content = contents[0]
    if any(
        etree.QName(child).localname not in {"p", "table"}
        or (
            etree.QName(child).localname == "table"
            and any(
            clause.kind is MetaClauseKind.COMMENCEMENT
            for clause in extract_meta_surface_clauses(_paragraph_text(child))
            )
        )
        for child in content
    ):
        return _WrapperTargetStateAccounting(
            reason_code="fi_statute_text_wrapper_commencement_units_unaccounted",
            clause_snippet=snippet,
        )
    direct_candidates = tuple(
        paragraph for paragraph in broad_candidates if paragraph.getparent() is content
    )
    if len(direct_candidates) != len(broad_candidates):
        return _WrapperTargetStateAccounting(
            reason_code="fi_statute_text_wrapper_commencement_outside_act_body",
            clause_snippet=snippet,
        )
    preambles = tuple(act.findall("./{*}preamble"))
    if len(preambles) != 1:
        return _WrapperTargetStateAccounting(
            reason_code="fi_entry_into_force_cross_layout_conflict",
            clause_snippet=snippet,
        )
    preamble_text = " ".join(
        "".join(
            cast(tuple[str, ...], tuple(preambles[0].itertext()))
        ).split()
    )
    exclusions: list[ExcludedTargetStateCommencement] = []
    for paragraph in direct_candidates:
        paragraph_text = _paragraph_text(paragraph)
        contextual_clauses = _contextual_target_commencement_clauses(
            preamble_text=preamble_text,
            paragraph=paragraph,
        )
        if not contextual_clauses or any(
            clause.scope
            not in {
                MetaClauseScope.TARGET_PROVISION,
                MetaClauseScope.TARGET_INSTRUMENT,
            }
            or clause.witness is None
            for clause in contextual_clauses
        ):
            return _WrapperTargetStateAccounting(
                reason_code="fi_entry_into_force_cross_layout_conflict",
                clause_snippet=snippet,
            )
        source_anchor = compute_source_anchor(
            source_artifact_id=source_ref,
            raw_bytes=source_bytes,
            clause_text=paragraph_text,
        )
        if source_anchor is None:
            occurrence_count = source_bytes.count(paragraph_text.encode("utf-8"))
            return _WrapperTargetStateAccounting(
                reason_code=(
                    "fi_entry_into_force_anchor_nonunique_legacy_deferred"
                    if occurrence_count > 1
                    else "fi_entry_into_force_anchor_noncontiguous_legacy_deferred"
                ),
                clause_snippet=snippet,
            )
        for contextual_clause in contextual_clauses:
            if contextual_clause.witness is None:
                raise ValueError("target-state contextual clause lost parser witness")
            exclusions.append(
                ExcludedTargetStateCommencement(
                    source_locator=(
                        "hcontainer:name=statuteTextWrapper/content/"
                        "p[target-state@byte:"
                        f"{source_anchor.byte_offset}]"
                    ),
                    clause_text=paragraph_text,
                    surface_rule_id=contextual_clause.witness.rule_id,
                    scope=contextual_clause.scope,
                    source_anchor=source_anchor,
                )
            )
    return _WrapperTargetStateAccounting(exclusions=tuple(exclusions))


def _metadata_conflicts_with_prose_commencement(
    *,
    metadata_date: dt.date,
    entry_containers: tuple[etree._Element, ...],
    wrapper_candidates: tuple[etree._Element, ...],
    formula_candidates: tuple[etree._Element, ...],
) -> bool:
    paragraphs = tuple(
        (
            *(
                paragraph
                for container in entry_containers
                for paragraph in container.findall("./{*}content/{*}p")
            ),
            *wrapper_candidates,
            *formula_candidates,
        )
    )
    commencement_clauses = tuple(
        clause
        for paragraph in paragraphs
        for clause in extract_meta_surface_clauses(_paragraph_text(paragraph))
        if clause.kind is MetaClauseKind.COMMENCEMENT
    )
    if not commencement_clauses:
        return False
    if any(
        clause.scope is not MetaClauseScope.LAW_WIDE
        or clause.temporal_shape is not MetaClauseTemporalShape.SIMPLE_FIXED_DATE
        for clause in commencement_clauses
    ):
        return True
    lowering = activation_rules_from_meta_clauses_with_findings(
        commencement_clauses
    )
    if lowering.findings or len(lowering.activation_rules) != len(
        commencement_clauses
    ):
        return True
    return any(
        rule.kind != "fixed_date"
        or rule.effective_date != metadata_date.isoformat()
        for rule in lowering.activation_rules
    )


def _has_amendment_wide_or_unresolved_commencement(
    elements: tuple[etree._Element, ...],
) -> bool:
    return any(
        clause.kind is MetaClauseKind.COMMENCEMENT
        and clause.scope
        in {
            MetaClauseScope.LAW_WIDE,
            MetaClauseScope.UNRESOLVED,
        }
        for element in elements
        for clause in extract_meta_surface_clauses(_paragraph_text(element))
    )


def _statute_id_from_akn_href(href: str) -> str | None:
    """Return an exact Finland statute id from the canonical AKN work href."""

    parts = href.split("/")
    if (
        len(parts) != 7
        or parts[:5] != ["", "akn", "fi", "act", "statute"]
        or len(parts[5]) != 4
        or not parts[5].isdigit()
        or not parts[6].isdigit()
    ):
        return None
    return f"{parts[5]}/{parts[6]}"


def _exact_cross_act_affected_documents(
    act: etree._Element,
) -> tuple[etree._Element, ...]:
    """Return only affected-document claims at the operative AKN frame."""

    return tuple(
        act.findall(
            "./{*}preamble/{*}formula[@name='enactingClause']/"
            "{*}blockContainer/{*}block[@name='substitutions']/"
            "{*}affectedDocument"
        )
    )


def _exact_cross_act_target_frame_text(
    act: etree._Element,
) -> str | None:
    """Compose the one closed AKN target-frame layout this family owns."""

    block_containers = tuple(
        act.findall(
            "./{*}preamble/{*}formula[@name='enactingClause']/"
            "{*}blockContainer"
        )
    )
    if len(block_containers) != 1:
        return None
    blocks = tuple(block_containers[0])
    if any(etree.QName(block).localname != "block" for block in blocks):
        return None
    block_names = tuple(block.get("name") for block in blocks)
    if block_names not in {
        ("substitutions",),
        ("substitutions", "substitutions-originals"),
    }:
        return None
    block_texts = tuple(
        normalized
        for block in blocks
        if (normalized := " ".join(_paragraph_text(block).split()))
    )
    if len(block_texts) != len(blocks):
        return None
    if len(blocks) == 2:
        first_text, continuation_text = block_texts
        if (
            tuple(blocks[1])
            or recognize_split_target_provision_frame(
                first_text,
                continuation_text,
            )
            is None
        ):
            return None
    text = " ".join(block_texts)
    return text or None


def _exact_cross_act_affected_document_tail_text(
    act: etree._Element,
) -> str | None:
    """Return text structurally following the one operative affectedDocument."""

    documents = _exact_cross_act_affected_documents(act)
    if len(documents) != 1:
        return None
    block_containers = tuple(
        act.findall(
            "./{*}preamble/{*}formula[@name='enactingClause']/"
            "{*}blockContainer"
        )
    )
    if len(block_containers) != 1:
        return None
    blocks = tuple(block_containers[0])
    if not blocks or documents[0].getparent() is not blocks[0]:
        return None
    following_text = [documents[0].tail or ""]
    found_document = False
    for child in blocks[0]:
        if child is documents[0]:
            found_document = True
            continue
        if not found_document:
            continue
        following_text.append(
            "".join(cast(tuple[str, ...], tuple(child.itertext())))
        )
        following_text.append(child.tail or "")
    following_text.extend(_paragraph_text(block) for block in blocks[1:])
    text = " ".join(" ".join(following_text).split())
    return text or None


def _exact_cross_act_bound_operative_verb_text(
    act: etree._Element,
    source_ref: str,
) -> str | None:
    """Prove one typed MUUTTAA head owns the displayed AKN target citation."""

    documents = _exact_cross_act_affected_documents(act)
    if len(documents) != 1:
        return None
    document = documents[0]
    operative_block = document.getparent()
    if operative_block is None:
        return None
    formulas = tuple(
        act.findall(
            "./{*}preamble/{*}formula[@name='enactingClause']"
        )
    )
    if len(formulas) != 1:
        return None
    opening_paragraphs = tuple(formulas[0].findall("./{*}p"))
    if len(opening_paragraphs) > 1:
        return None
    if opening_paragraphs:
        opening_text = _paragraph_text(opening_paragraphs[0])
        opening = recognize_enacting_formula_opening(opening_text)
        if (
            opening is None
            or opening.surface_text != opening_text
            or opening.kind
            not in {
                EnactingFormulaOpeningKind.PARLIAMENT_DECISION,
                EnactingFormulaOpeningKind.ASSIGNED_MINISTER_PRESENTATION,
                EnactingFormulaOpeningKind.CHURCH_ASSEMBLY_DECISION,
            }
        ):
            return None
    children = tuple(operative_block)
    if (
        len(children) != 2
        or children[1] is not document
        or etree.QName(children[0]).localname != "i"
        or tuple(children[0])
        or tuple(document)
        or (operative_block.text or "").strip()
    ):
        return None
    verb_element = children[0]
    verb_text = " ".join((verb_element.text or "").split())
    title_lead = verb_element.tail or ""
    normalized_title_lead = " ".join(title_lead.split())
    document_tail = document.tail or ""
    if (
        not normalized_title_lead.endswith("(")
        or not document_tail.lstrip().startswith(")")
    ):
        return None
    target_title_phrase = normalized_title_lead[:-1].strip()
    title_paragraphs = tuple(act.findall("./{*}preface/{*}p"))
    source_titles = tuple(act.findall("./{*}preface/{*}p/{*}docTitle"))
    if (
        not target_title_phrase
        or len(title_paragraphs) != 1
        or len(source_titles) != 1
        or tuple(source_titles[0])
    ):
        return None
    doc_numbers = tuple(
        title_paragraphs[0].findall("./{*}docNumber")
    )
    if doc_numbers:
        source_ref_parts = source_ref.split("/", 1)
        if (
            len(source_ref_parts) != 2
            or len(doc_numbers) != 1
            or tuple(doc_numbers[0])
            or _paragraph_text(doc_numbers[0])
            != f"{source_ref_parts[1]}/{source_ref_parts[0]}"
        ):
            return None
    source_title = " ".join((source_titles[0].text or "").split())
    expected_title = (
        "Laki "
        + target_title_phrase
        + " voimaantulosäännöksen muuttamisesta"
    ).casefold()
    if source_title.casefold() != expected_title:
        return None
    target_statute = _statute_id_from_akn_href(document.get("href") or "")
    if target_statute is None:
        return None
    target_year = int(target_statute.split("/", 1)[0])
    displayed_citation = _paragraph_text(document)
    if (
        normalize_source_citation_id(displayed_citation, target_year)
        != target_statute
    ):
        return None
    head_text = " ".join(
        (
            verb_text,
            normalized_title_lead,
            displayed_citation,
            document_tail.lstrip()[0],
        )
    )
    routing_surface = parse_routing_surface(
        head_text,
        source_year=target_year,
    )
    affected_head = routing_surface.affected_head
    if (
        affected_head is None
        or len(routing_surface.target_citations) != 1
        or not routing_surface.target_citations[0].matches_statute_id(
            target_statute
        )
        or normalize_source_citation_id(
            f"{affected_head.cited_num}/{affected_head.cited_year}",
            target_year,
        )
        != target_statute
    ):
        return None
    evidence = prepare_clause_parser_evidence(head_text)
    tokens = evidence.raw_tokens
    verbs = tuple(token for token in tokens if token.cat == "VERB")
    if (
        not tokens
        or len(verbs) != 1
        or tokens[0] is not verbs[0]
        or verbs[0].verb_code is not SourceVerb.MUUTTAA
        or verbs[0].text != "muutetaan"
        or verbs[0].text != verb_text
        or any(
            token.cat == "PUNCT" and token.text in {".", ";", ":"}
            for token in tokens
        )
    ):
        return None
    return verbs[0].text


def _cross_act_target_frame_is_qualified(
    substitution_text: str,
) -> bool:
    """Validate the parser-owned target production without granting authority."""

    target_frame = recognize_target_provision_frame(substitution_text)
    if (
        target_frame is None
        or target_frame.action_family != "commencement_provision"
    ):
        return False
    target_evidence = prepare_clause_parser_evidence(substitution_text)
    if any(token.cat == "LIITE" for token in target_evidence.raw_tokens):
        return False
    from lawvm.finland.johtolause import parse_clause

    canonical_target_parse = parse_clause(substitution_text)
    if canonical_target_parse.clause_ast.verb_groups:
        return False
    return True


def _cross_act_source_frame_is_closed(
    act: etree._Element,
) -> bool:
    """Require exact owned containers and whitespace-only inter-unit gaps."""

    if type(act.tag) is not str:
        return False
    namespace = etree.QName(act).namespace
    if namespace not in {None, _AKN_NAMESPACE}:
        return False
    root = act.getparent()
    if (
        root is None
        or not _element_qname_matches(
            root,
            localname="akomaNtoso",
            namespace=namespace,
        )
        or tuple(root) != (act,)
        or not _direct_text_gaps_are_whitespace(root)
        or not _element_attributes_are_closed(root, {})
        or not _element_attributes_are_closed(
            act,
            {
                "contains": "originalVersion",
                "name": "main",
            },
        )
    ):
        return False
    act_children = tuple(act)
    expected_act_children = ("meta", "preface", "preamble", "body")
    if (
        len(act_children) != len(expected_act_children)
        or any(
            not _element_qname_matches(
                child,
                localname=localname,
                namespace=namespace,
            )
            for child, localname in zip(
                act_children,
                expected_act_children,
                strict=True,
            )
        )
        or not _direct_text_gaps_are_whitespace(act)
    ):
        return False
    meta, preface, preamble, _body = act_children

    preface_children = tuple(preface)
    preamble_children = tuple(preamble)
    if (
        len(preface_children) != 1
        or not _element_qname_matches(
            preface_children[0],
            localname="p",
            namespace=namespace,
        )
        or len(preamble_children) != 1
        or not _element_qname_matches(
            preamble_children[0],
            localname="formula",
            namespace=namespace,
        )
        or preamble_children[0].get("name") != "enactingClause"
        or not _element_attributes_are_closed(meta, {})
        or not _element_attributes_are_closed(preface, {})
        or not _element_attributes_are_closed(preamble, {})
        or not _direct_text_gaps_are_whitespace(preface)
        or not _direct_text_gaps_are_whitespace(preamble)
    ):
        return False

    title_paragraph = preface_children[0]
    title_children = tuple(title_paragraph)
    title_child_names = tuple(
        etree.QName(child).localname
        if type(child.tag) is str
        else ""
        for child in title_children
    )
    if (
        title_child_names not in {
            ("docTitle",),
            ("docNumber", "docTitle"),
        }
        or any(
            not _element_qname_matches(
                child,
                localname=localname,
                namespace=namespace,
            )
            for child, localname in zip(
                title_children,
                title_child_names,
                strict=True,
            )
        )
        or not _direct_text_gaps_are_whitespace(title_paragraph)
        or not _element_attributes_are_closed(title_paragraph, {})
        or any(
            not _element_attributes_are_closed(child, {})
            for child in title_children
        )
    ):
        return False

    formula = preamble_children[0]
    formula_children = tuple(formula)
    formula_child_names = tuple(
        etree.QName(child).localname
        if type(child.tag) is str
        else ""
        for child in formula_children
    )
    if (
        formula_child_names
        not in {
            ("blockContainer",),
            ("p", "blockContainer"),
        }
        or any(
            not _element_qname_matches(
                child,
                localname=localname,
                namespace=namespace,
            )
            for child, localname in zip(
                formula_children,
                formula_child_names,
                strict=True,
            )
        )
        or not _direct_text_gaps_are_whitespace(formula)
        or not _element_attributes_are_closed(
            formula,
            {"name": "enactingClause"},
        )
    ):
        return False
    if len(formula_children) == 2:
        leading_paragraph = formula_children[0]
        leading_text = _paragraph_text(leading_paragraph)
        opening = recognize_enacting_formula_opening(leading_text)
        if (
            tuple(leading_paragraph)
            or opening is None
            or opening.surface_text != leading_text
        ):
            return False
    block_container = formula_children[-1]
    blocks = tuple(block_container)
    block_names = tuple(block.get("name") for block in blocks)
    return (
        bool(blocks)
        and block_names
        in {
            ("substitutions",),
            ("substitutions", "substitutions-originals"),
        }
        and all(
            _element_qname_matches(
                block,
                localname="block",
                namespace=namespace,
            )
            for block in blocks
        )
        and _direct_text_gaps_are_whitespace(block_container)
        and _element_attributes_are_closed(block_container, {})
        and all(
            _element_attributes_are_closed(
                block,
                {"name": block.get("name")},
            )
            for block in blocks
        )
    )


def _cross_act_source_frame_qnames_are_coherent(
    act: etree._Element,
) -> bool:
    """Require every load-bearing operative node to use the act vocabulary."""

    if type(act.tag) is not str:
        return False
    namespace = etree.QName(act).namespace
    if namespace not in {None, _AKN_NAMESPACE}:
        return False
    if not _element_qname_matches(
        act,
        localname="act",
        namespace=namespace,
    ):
        return False

    prefaces = tuple(act.findall("./{*}preface"))
    preambles = tuple(act.findall("./{*}preamble"))
    if len(prefaces) != 1 or len(preambles) != 1:
        return False
    title_paragraphs = tuple(prefaces[0].findall("./{*}p"))
    formulas = tuple(
        preambles[0].findall('./{*}formula[@name="enactingClause"]')
    )
    if len(title_paragraphs) != 1 or len(formulas) != 1:
        return False
    source_titles = tuple(title_paragraphs[0].findall("./{*}docTitle"))
    block_containers = tuple(formulas[0].findall("./{*}blockContainer"))
    if len(source_titles) != 1 or len(block_containers) != 1:
        return False
    blocks = tuple(block_containers[0])
    if not blocks:
        return False
    affected_documents = _exact_cross_act_affected_documents(act)
    verb_elements = tuple(
        act.findall(
            "./{*}preamble/{*}formula[@name='enactingClause']/"
            "{*}blockContainer/{*}block[@name='substitutions']/{*}i"
        )
    )
    if len(affected_documents) != 1 or len(verb_elements) != 1:
        return False

    required_elements = (
        (prefaces[0], "preface"),
        (title_paragraphs[0], "p"),
        (source_titles[0], "docTitle"),
        (preambles[0], "preamble"),
        (formulas[0], "formula"),
        (block_containers[0], "blockContainer"),
        (verb_elements[0], "i"),
        (affected_documents[0], "affectedDocument"),
    )
    return all(
        _element_qname_matches(
            element,
            localname=localname,
            namespace=namespace,
        )
        for element, localname in required_elements
    ) and all(
        _element_qname_matches(
            block,
            localname="block",
            namespace=namespace,
        )
        for block in blocks
    ) and _element_attributes_are_closed(
        verb_elements[0],
        {},
    ) and _element_attributes_are_closed(
        affected_documents[0],
        {"href": None},
    )


def _cross_act_conclusions_are_closed_benign(
    conclusions: etree._Element,
    *,
    namespace: str | None,
) -> bool:
    """Own the exact non-operative Finlex conclusions shape for this lane."""

    if (
        not _element_qname_matches(
            conclusions,
            localname="hcontainer",
            namespace=namespace,
        )
        or not _element_attributes_are_closed(
            conclusions,
            {
                "name": "conclusions",
                f"{{{_FINLEX_NAMESPACE}}}outline": (
                    "Esityöt ja allekirjoitukset"
                ),
            },
        )
        or not _direct_text_gaps_are_whitespace(conclusions)
    ):
        return False
    groups = tuple(conclusions)
    group_names = tuple(group.get("name") for group in groups)
    if group_names not in {
        ("signatures",),
        ("preliminaryWork", "signatures"),
    }:
        return False
    expected_outline_by_name = {
        "preliminaryWork": "Esityöt",
        "signatures": "Allekirjoitukset",
    }
    paragraphs_by_name: dict[str, tuple[etree._Element, ...]] = {}
    for group, group_name in zip(groups, group_names, strict=True):
        if group_name is None:
            return False
        if (
            not _element_qname_matches(
                group,
                localname="hcontainer",
                namespace=namespace,
            )
            or not _element_attributes_are_closed(
                group,
                {
                    "name": group_name,
                    f"{{{_FINLEX_NAMESPACE}}}outline": (
                        expected_outline_by_name[group_name]
                    ),
                },
            )
            or not _direct_text_gaps_are_whitespace(group)
        ):
            return False
        group_children = tuple(group)
        if len(group_children) != 1:
            return False
        group_content = group_children[0]
        if (
            not _element_qname_matches(
                group_content,
                localname="content",
                namespace=namespace,
            )
            or not _element_attributes_are_closed(group_content, {})
            or not _direct_text_gaps_are_whitespace(group_content)
        ):
            return False
        paragraphs = tuple(group_content)
        if not paragraphs or any(
            not _element_qname_matches(
                paragraph,
                localname="p",
                namespace=namespace,
            )
            or not _element_attributes_are_closed(paragraph, {})
            or not _paragraph_text(paragraph).strip()
            or extract_meta_surface_clauses(_paragraph_text(paragraph))
            for paragraph in paragraphs
        ):
            return False
        paragraphs_by_name[group_name] = paragraphs

    preliminary_paragraphs = (paragraphs_by_name["preliminaryWork"] if "preliminaryWork" in paragraphs_by_name else ())
    signature_paragraphs = paragraphs_by_name["signatures"]
    for paragraph in preliminary_paragraphs:
        if any(
            not _element_qname_matches(
                child,
                localname="ref",
                namespace=namespace,
            )
            or not _element_attributes_are_closed(
                child,
                {"href": None},
            )
            or tuple(child)
            for child in paragraph
        ):
            return False
    signature_elements = tuple(
        signature
        for paragraph in signature_paragraphs
        for signature in paragraph
    )
    church_assembly_signature_family = (
        len(signature_elements) == 3
        and _element_qname_matches(
            signature_elements[0],
            localname="signature",
            namespace=namespace,
        )
        and not tuple(signature_elements[0])
        and not signature_elements[0].attrib
        and _paragraph_text(signature_elements[0])
        == "Kirkolliskokouksen puolesta"
    )
    if any(
        tuple(paragraph)
        and not _direct_text_gaps_are_whitespace(paragraph)
        for paragraph in signature_paragraphs
    ):
        return False
    for signature_index, signature in enumerate(signature_elements):
        if (
            church_assembly_signature_family
            and signature_index == 0
        ):
            continue
        if (
            not _element_qname_matches(
                signature,
                localname="signature",
                namespace=namespace,
            )
            or not _element_attributes_are_closed(signature, {})
            or not _direct_text_gaps_are_whitespace(signature)
        ):
            return False
        role_and_person = tuple(signature)
        expected_children = (
            ("person", "role")
            if church_assembly_signature_family
            else ("role", "person")
        )
        if tuple(
                etree.QName(child).localname
                if type(child.tag) is str
                else None
                for child in role_and_person
        ) != expected_children or any(
            not _element_qname_matches(
                child,
                localname=localname,
                namespace=namespace,
            )
            or not _element_attributes_are_closed(
                child,
                {"refersTo": None},
            )
            or tuple(child)
            or not _paragraph_text(child).strip()
            for child, localname in zip(
                role_and_person,
                expected_children,
                strict=True,
            )
        ):
            return False
    return True


def _cross_act_content_frame_is_closed(
    *,
    act: etree._Element,
    content: etree._Element,
) -> bool:
    """Prove the wrapper units and their direct text gaps are fully owned."""

    if type(act.tag) is not str:
        return False
    namespace = etree.QName(act).namespace
    wrapper = content.getparent()
    body = wrapper.getparent() if wrapper is not None else None
    body_children = tuple(body) if body is not None else ()
    body_child_names = tuple(
        (
            child.get("name")
            if _element_qname_matches(
                child,
                localname="hcontainer",
                namespace=namespace,
            )
            else None
        )
        for child in body_children
    )
    wrapper_children = tuple(wrapper) if wrapper is not None else ()
    if (
        wrapper is None
        or body is None
        or body.getparent() is not act
        or not _element_qname_matches(
            body,
            localname="body",
            namespace=namespace,
        )
        or not _element_qname_matches(
            wrapper,
            localname="hcontainer",
            namespace=namespace,
        )
        or wrapper.get("name") != "statuteTextWrapper"
        or body_child_names
        not in {
            ("statuteTextWrapper",),
            ("statuteTextWrapper", "conclusions"),
        }
        or not body_children
        or body_children[0] is not wrapper
        or wrapper_children != (content,)
        or not _element_attributes_are_closed(body, {})
        or not _element_attributes_are_closed(
            wrapper,
            {
                "name": "statuteTextWrapper",
                f"{{{_FINLEX_NAMESPACE}}}outline": "Säädöksen teksti",
            },
        )
        or not _element_attributes_are_closed(content, {})
        or not _element_qname_matches(
            content,
            localname="content",
            namespace=namespace,
        )
        or not _direct_text_gaps_are_whitespace(body)
        or not _direct_text_gaps_are_whitespace(wrapper)
        or not _direct_text_gaps_are_whitespace(content)
        or (
            len(body_children) == 2
            and not _cross_act_conclusions_are_closed_benign(
                body_children[1],
                namespace=namespace,
            )
        )
    ):
        return False
    return all(
        _element_qname_matches(
            child,
            localname="p",
            namespace=namespace,
        )
        and _element_attributes_are_closed(child, {})
        for child in content
    )


def _has_structural_foreign_affected_document_candidate(
    act: etree._Element,
) -> bool:
    """Claim the conservative cross-act wrapper family after typed routing.

    The canonical target-frame recognizer owns action-family classification.
    Its ``amendment_payload`` result is conclusive and cannot be overwritten by
    a later raw-text cue.  Only a parser miss reaches the narrow lexical
    prefilter so malformed commencement-target frames remain typed residuals.
    """

    exact_documents = _exact_cross_act_affected_documents(act)
    if not exact_documents:
        return False
    target_frame_text = _exact_cross_act_target_frame_text(act)
    if target_frame_text is not None:
        target_frame = recognize_target_provision_frame(target_frame_text)
        if target_frame is not None:
            return target_frame.action_family in {
                "commencement_provision",
                "unresolved_commencement_candidate",
            }
    operative_parts: list[str] = []
    for document in exact_documents:
        operative_block = document.getparent()
        block_container = (
            operative_block.getparent()
            if operative_block is not None
            else None
        )
        if block_container is None:
            continue
        operative_parts.extend(
            _paragraph_text(block)
            for block in block_container
            if type(block.tag) is str
        )
    operative_surface = " ".join(operative_parts).casefold()
    # Surface text is only the parser-miss ownership prefilter. Once the exact
    # affected-document frame names the commencement target, payload
    # count/content cannot route it back into the generic wrapper lane.
    if (
        "voimaantulo" not in operative_surface
        or not any(
            target_noun_cue in operative_surface
            for target_noun_cue in ("säänn", "säänt")
        )
    ):
        return False
    return True


def _trailing_cross_act_wrapper_units_are_owned_benign_transitions(
    units: tuple[etree._Element, ...],
) -> bool:
    """Require full typed ownership of every benign trailing transition."""

    for unit in units:
        if etree.QName(unit).localname != "p" or tuple(unit):
            return False
        text = _paragraph_text(unit)
        clauses = tuple(extract_meta_surface_clauses(text))
        if (
            len(clauses) != 1
            or clauses[0].kind is not MetaClauseKind.TRANSITION
            or clauses[0].text != text
            or clauses[0].witness is None
            or clauses[0].witness.rule_id
            != "meta_parse:precommencement_implementation_transition"
        ):
            return False
    return True


def _trailing_cross_act_wrapper_units_are_owned_with_fixed_application(
    units: tuple[etree._Element, ...],
    *,
    application_clause_text: str,
) -> bool:
    """Own one fixed-application residual plus canonical benign transitions.

    The fixed-application clause remains non-authorizing.  This predicate only
    proves that it is the one parser-owned trailing unit preventing the
    independent terminal own-law commencement clause from being selected.
    """

    fixed_application_count = 0
    for unit in units:
        if etree.QName(unit).localname != "p" or tuple(unit):
            return False
        text = _paragraph_text(unit)
        clauses = tuple(extract_meta_surface_clauses(text))
        if (
            len(clauses) != 1
            or clauses[0].kind is not MetaClauseKind.TRANSITION
            or clauses[0].text != text
            or clauses[0].witness is None
        ):
            return False
        witness_rule_id = clauses[0].witness.rule_id
        if witness_rule_id == (
            "meta_parse:commencement_provision_fixed_application_v1"
        ):
            if text != application_clause_text:
                return False
            fixed_application_count += 1
            continue
        if witness_rule_id != (
            "meta_parse:precommencement_implementation_transition"
        ):
            return False
    return fixed_application_count == 1


def _trailing_cross_act_legacy_units_are_typed(
    units: tuple[etree._Element, ...],
) -> bool:
    """Allow compatibility routing only past full-span typed transitions."""

    for unit in units:
        if (
            type(unit.tag) is not str
            or etree.QName(unit).localname != "p"
            or tuple(unit)
        ):
            return False
        text = _paragraph_text(unit)
        clauses = tuple(extract_meta_surface_clauses(text))
        if (
            len(clauses) != 1
            or clauses[0].kind is not MetaClauseKind.TRANSITION
            or clauses[0].text != text
            or clauses[0].witness is None
        ):
            return False
    return True


def _cross_act_target_payload_has_unparsed_commencement_surface(
    units: tuple[etree._Element, ...],
) -> bool:
    """Route a parser miss in target payload to the typed residual lane.

    The literal is only a conservative prefilter: it never proves a date,
    scope, or lifecycle effect.  A sentence containing the surface word must
    have a commencement clause from the canonical meta parser; otherwise the
    terminal own-law boundary is not safe to authorize.
    """

    for unit in units:
        text = _paragraph_text(unit)
        for sentence in _META_SENTENCE_SPLIT.split(text):
            sentence = sentence.strip()
            if (
                "voimaan" in sentence.casefold()
                and not any(
                    clause.kind is MetaClauseKind.COMMENCEMENT
                    for clause in extract_meta_surface_clauses(sentence)
                )
            ):
                return True
    return False


def _typed_cross_act_temporal_frontier(
    units: tuple[etree._Element, ...],
) -> tuple[str, str] | None:
    """Return an exact typed frontier for unsupported cross-act timing.

    The canonical meta parser owns classification before this function runs.
    This function never interprets raw prose: it maps two parser-owned shapes
    to exclusion reasons because the executable cross-act carrier cannot bind
    a contingent decree or a retroactive application date for a special
    commencement-provision subsection.
    """

    for unit in units:
        text = _paragraph_text(unit)
        clauses = tuple(extract_meta_surface_clauses(text))
        if len(clauses) != 1:
            continue
        clause = clauses[0]
        witness = clause.witness
        if witness is None:
            continue
        if witness.rule_id == (
            "meta_parse:commencement_provision_fixed_application_v1"
        ):
            return (
                "fi_cross_act_commencement_provision_"
                "fixed_application_unrepresented",
                text,
            )
        if (
            clause.kind is MetaClauseKind.COMMENCEMENT
            and clause.scope is MetaClauseScope.LAW_WIDE
            and clause.temporal_shape
            is MetaClauseTemporalShape.NON_FIXED_LAW_WIDE
        ):
            lowering = activation_rules_from_meta_clauses_with_findings(
                (clause,)
            )
            if (
                not lowering.findings
                and len(lowering.activation_rules) == 1
                and lowering.activation_rules[0].kind == "pending_decree"
            ):
                return (
                    "fi_cross_act_commencement_pending_decree_unresolved",
                    text,
                )
    return None


def _qualify_cross_act_wrapper_commencement(
    *,
    act: etree._Element,
    content: etree._Element,
    source_ref: str,
    source_bytes: bytes,
    snippet: str,
) -> FixedEntryIntoForceQualification | None:
    """Qualify the structurally owned cross-act schedule replacement family.

    ``None`` means the wrapper has no cross-act affected-document claim and the
    ordinary wrapper qualifier remains the owner.  Once such a claim is
    present, every structural and parser condition is closed: an incomplete
    candidate is unresolved rather than reinterpreted by the legacy lane.
    """

    affected_documents = tuple(act.findall(".//{*}affectedDocument"))
    if not affected_documents:
        return None
    if not _has_structural_foreign_affected_document_candidate(act):
        return None
    if not _cross_act_content_frame_is_closed(
        act=act,
        content=content,
    ):
        wrapper = content.getparent()
        body = wrapper.getparent() if wrapper is not None else None
        body_units = tuple(body) if body is not None else ()
        trailing_units = (
            body_units[1:]
            if body_units and body_units[0] is wrapper
            else ()
        )
        offending_text = " | ".join(
            _bounded_source_unit_text(unit) for unit in trailing_units
        )
        return _qualification(
            FixedEntryIntoForceQualificationStatus.UNRESOLVED,
            "fi_cross_act_commencement_wrapper_unqualified",
            clause_snippet=_bounded_failure_snippet(
                context=snippet,
                offending_text=(
                    offending_text
                    or (
                        _bounded_descendant_text(body)
                        if body is not None
                        else _bounded_descendant_text(content)
                    )
                ),
            )
            or snippet,
        )
    if not _cross_act_source_frame_is_closed(act):
        source_root = act.getparent()
        source_context = (
            _bounded_descendant_text(source_root)
            if source_root is not None
            else _bounded_descendant_text(act)
        )
        source_preambles = tuple(act.findall("./{*}preamble"))
        operative_text = (
            _exact_cross_act_target_frame_text(act)
            or (
                _bounded_descendant_text(source_preambles[0])
                if source_preambles
                else source_context
            )
        )
        return _qualification(
            FixedEntryIntoForceQualificationStatus.UNRESOLVED,
            "fi_cross_act_commencement_preamble_unqualified",
            clause_snippet=_bounded_failure_snippet(
                context=source_context,
                offending_text=operative_text,
            )
            or snippet,
        )
    target_frame_text = _exact_cross_act_target_frame_text(act)
    exact_documents = _exact_cross_act_affected_documents(act)
    paragraphs = tuple(content)
    if len(paragraphs) < 2 or any(
        etree.QName(paragraph).localname != "p"
        for paragraph in paragraphs
    ):
        return _qualification(
            FixedEntryIntoForceQualificationStatus.UNRESOLVED,
            "fi_cross_act_commencement_wrapper_unqualified",
            clause_snippet=snippet,
        )
    typed_temporal_frontier = _typed_cross_act_temporal_frontier(paragraphs)
    schedule_paragraph = paragraphs[0]
    schedule_text = _paragraph_text(schedule_paragraph)
    own_candidates = tuple(
        paragraph
        for paragraph in paragraphs[1:]
        if (
            len(
                clauses := tuple(
                    clause
                    for clause in extract_meta_surface_clauses(
                        _paragraph_text(paragraph)
                    )
                    if clause.kind is MetaClauseKind.COMMENCEMENT
                )
            )
            == 1
            and clauses[0].scope is MetaClauseScope.LAW_WIDE
            and clauses[0].temporal_shape
            is MetaClauseTemporalShape.SIMPLE_FIXED_DATE
            and bool(clauses[0].effective_date)
            and clauses[0].text == _paragraph_text(paragraph)
            and clauses[0].witness is not None
        )
    )
    if len(own_candidates) > 1:
        return _qualification(
            FixedEntryIntoForceQualificationStatus.UNRESOLVED,
            "fi_cross_act_commencement_wrapper_unqualified",
            clause_snippet=snippet,
        )
    own_paragraph = (
        own_candidates[0]
        if own_candidates
        else paragraphs[1]
    )
    own_index = paragraphs.index(own_paragraph)
    target_payload_units = paragraphs[1:own_index]
    trailing_units = paragraphs[own_index + 1 :]
    own_text = _paragraph_text(own_paragraph)
    if tuple(own_paragraph):
        return _qualification(
            FixedEntryIntoForceQualificationStatus.UNRESOLVED,
            "fi_cross_act_commencement_own_clause_unqualified",
            clause_snippet=_bounded_descendant_text(own_paragraph),
        )
    preambles = tuple(act.findall("./{*}preamble"))
    preamble_text = (
        " ".join(
            "".join(
                cast(tuple[str, ...], tuple(preambles[0].itertext()))
            ).split()
        )
        if len(preambles) == 1
        else ""
    )
    preamble_evidence = prepare_clause_parser_evidence(preamble_text)
    own_qualification: FixedEntryIntoForceQualification | None = None
    own_clauses = tuple(
        clause
        for clause in extract_meta_surface_clauses(own_text)
        if clause.kind is MetaClauseKind.COMMENCEMENT
    )
    if (
        len(own_clauses) == 1
        and own_clauses[0].scope is MetaClauseScope.LAW_WIDE
        and own_clauses[0].temporal_shape
        is MetaClauseTemporalShape.SIMPLE_FIXED_DATE
        and bool(own_clauses[0].effective_date)
        and own_clauses[0].text == own_text
        and own_clauses[0].witness is not None
    ):
        own_rule_id = (
            FI_STATUTE_TEXT_WRAPPER_FIXED_DATE_RULE_ID
            if own_index == 1
            else FI_CROSS_ACT_TERMINAL_OWN_FIXED_DATE_RULE_ID
        )
        own_source_locator = (
            _STATUTE_TEXT_WRAPPER_SOURCE_LOCATOR
            if own_index == 1
            else _CROSS_ACT_TERMINAL_OWN_SOURCE_LOCATOR
        )
        own_attempt = _qualify_validated_fixed_clause(
            clause=own_clauses[0],
            clause_text=own_text,
            source_ref=source_ref,
            source_bytes=source_bytes,
            source_locator=own_source_locator,
            rule_id=own_rule_id,
            preceding_context_text=(
                _paragraph_text(paragraphs[own_index - 1])
                if own_index > 0
                else ""
            ),
        )
        if (
            own_attempt.qualification_status
            is FixedEntryIntoForceQualificationStatus.QUALIFIED
            and own_attempt.authority is not None
        ):
            own_qualification = own_attempt
    if own_qualification is not None:
        trailing_units_owned = (
            _trailing_cross_act_wrapper_units_are_owned_benign_transitions(
                trailing_units
            )
        )
        if (
            not trailing_units_owned
            and typed_temporal_frontier is not None
            and typed_temporal_frontier[0]
            == (
                "fi_cross_act_commencement_provision_"
                "fixed_application_unrepresented"
            )
        ):
            trailing_units_owned = (
                _trailing_cross_act_wrapper_units_are_owned_with_fixed_application(
                    trailing_units,
                    application_clause_text=typed_temporal_frontier[1],
                )
            )
        if not trailing_units_owned:
            own_qualification = None

    def reject_cross_act_candidate(
        reason_code: str,
        failure_snippet: str,
    ) -> FixedEntryIntoForceQualification:
        bounded_snippet = (
            failure_snippet or schedule_text or snippet
        )[:400]
        rejected = _qualification(
            FixedEntryIntoForceQualificationStatus.UNRESOLVED,
            reason_code,
            clause_snippet=bounded_snippet,
        )
        if own_qualification is None:
            return rejected
        return _attach_cross_act_commencement_residual(
            own_qualification,
            CrossActCommencementResidual(
                source_ref=source_ref,
                reason_code=reason_code,
                clause_snippet=bounded_snippet,
            ),
        )

    if typed_temporal_frontier is not None:
        reason_code, offending_clause = typed_temporal_frontier
        return reject_cross_act_candidate(
            reason_code,
            offending_clause,
        )

    if _cross_act_target_payload_has_unparsed_commencement_surface(
        target_payload_units
    ):
        return reject_cross_act_candidate(
            "fi_cross_act_commencement_wrapper_unqualified",
            " | ".join(
                _bounded_source_unit_text(unit)
                for unit in target_payload_units
            )[:400],
        )

    def preamble_failure_snippet() -> str:
        return _bounded_failure_snippet(
            context=_bounded_descendant_text(act),
            offending_text=target_frame_text or preamble_text or snippet,
        )

    def target_document_failure_snippet() -> str:
        document_rows = " | ".join(
            (
                "affectedDocument "
                f"href={document.get('href')!r} "
                "attributes="
                + ",".join(
                    f"{etree.QName(name).localname}={value!r}"
                    for name, value in sorted(document.attrib.items())
                )
                + f" text={_paragraph_text(document)!r}"
            )
            for document in affected_documents
        )
        return _bounded_failure_snippet(
            context=target_frame_text or preamble_text or snippet,
            offending_text=document_rows,
        )

    if not _cross_act_source_frame_qnames_are_coherent(act):
        return reject_cross_act_candidate(
            "fi_cross_act_commencement_preamble_unqualified",
            (
                target_document_failure_snippet()
                if affected_documents
                else preamble_failure_snippet()
            ),
        )
    if len(paragraphs) != 2 or any(
        type(paragraph.tag) is not str
        or etree.QName(paragraph).localname != "p"
        for paragraph in paragraphs
    ):
        offending_text = " | ".join(
            _bounded_source_unit_text(unit)
            for unit in (
                paragraphs[1:]
                if len(paragraphs) > 1
                else (content,)
            )
        )
        return reject_cross_act_candidate(
            "fi_cross_act_commencement_wrapper_unqualified",
            _bounded_failure_snippet(
                context=schedule_text,
                offending_text=offending_text,
            )
            or snippet,
        )
    if tuple(schedule_paragraph):
        return reject_cross_act_candidate(
            "fi_cross_act_commencement_schedule_unqualified",
            _bounded_descendant_text(schedule_paragraph),
        )
    if (
        target_frame_text is None
        or not _cross_act_target_frame_is_qualified(
            target_frame_text
        )
    ):
        return reject_cross_act_candidate(
            "fi_cross_act_commencement_target_unqualified",
            target_document_failure_snippet(),
        )
    affected_document_tail = (
        _exact_cross_act_affected_document_tail_text(act)
    )
    if (
        affected_document_tail is None
        or recognize_affected_document_target_provision_frame(
            affected_document_tail
        )
        is None
    ):
        return reject_cross_act_candidate(
            "fi_cross_act_commencement_target_unqualified",
            preamble_text or snippet,
        )
    if (
        len(affected_documents) != 1
        or len(exact_documents) != 1
        or affected_documents[0] is not exact_documents[0]
    ):
        return reject_cross_act_candidate(
            "fi_cross_act_commencement_target_unqualified",
            target_document_failure_snippet(),
        )
    target_statute = _statute_id_from_akn_href(
        exact_documents[0].get("href") or ""
    )
    if target_statute is None or target_statute == source_ref:
        return reject_cross_act_candidate(
            "fi_cross_act_commencement_target_unqualified",
            target_document_failure_snippet(),
        )
    target_year = int(target_statute.split("/", 1)[0])
    if (
        normalize_source_citation_id(
            _paragraph_text(exact_documents[0]),
            target_year,
        )
        != target_statute
    ):
        return reject_cross_act_candidate(
            "fi_cross_act_commencement_target_unqualified",
            target_document_failure_snippet(),
        )
    bound_operative_verb_text = (
        _exact_cross_act_bound_operative_verb_text(
            act,
            source_ref,
        )
    )
    if bound_operative_verb_text is None:
        return reject_cross_act_candidate(
            "fi_cross_act_commencement_preamble_unqualified",
            preamble_failure_snippet(),
        )

    construction_probes = (
        _section_subsection_commencement_effective_overrides_from_text(
            schedule_text,
            source_ref,
        )
    )
    if not construction_probes:
        return reject_cross_act_candidate(
            "fi_cross_act_commencement_schedule_unqualified",
            schedule_text or snippet,
        )
    schedule_sentences = tuple(
        sentence.strip()
        for sentence in _META_SENTENCE_SPLIT.split(schedule_text)
        if sentence.strip()
    )
    default_clauses: list[SurfaceMetaClause] = []
    exceptions: list[ExactAddressCommencementOverride] = []
    schedule_roles: list[str] = []
    all_schedule_sentences_owned = True
    for sentence_text in schedule_sentences:
        sentence_defaults = tuple(
            clause
            for clause in extract_meta_surface_clauses(sentence_text)
            if (
                clause.kind is MetaClauseKind.COMMENCEMENT
                and clause.scope is MetaClauseScope.LAW_WIDE
                and clause.temporal_shape
                is MetaClauseTemporalShape.SIMPLE_FIXED_DATE
                and clause.effective_date
            )
        )
        sentence_exceptions = (
            _complete_section_subsection_commencement_effective_overrides_from_text(
                sentence_text,
                target_statute,
            )
        )
        if len(sentence_defaults) == 1 and not sentence_exceptions:
            default_clauses.append(sentence_defaults[0])
            schedule_roles.append("default")
            continue
        if not sentence_defaults and len(sentence_exceptions) == 1:
            exception = sentence_exceptions[0]
            if (
                exception.target_statute == target_statute
                and len(exception.addresses) == 1
                and _cross_act_target_address_is_supported(
                    exception.addresses[0]
                )
            ):
                exceptions.append(exception)
                schedule_roles.append("exception")
                continue
        all_schedule_sentences_owned = False
        break
    if (
        not all_schedule_sentences_owned
        or len(schedule_sentences) != 2
        or schedule_roles != ["default", "exception"]
        or len(default_clauses) != 1
        or len(exceptions) != 1
    ):
        return reject_cross_act_candidate(
            "fi_cross_act_commencement_schedule_unqualified",
            snippet,
        )
    try:
        default_effective = dt.date.fromisoformat(
            default_clauses[0].effective_date
        )
    except ValueError:
        return reject_cross_act_candidate(
            "fi_cross_act_commencement_schedule_unqualified",
            snippet,
        )
    exception = exceptions[0]
    if exception.effective_date == default_effective:
        return reject_cross_act_candidate(
            "fi_cross_act_commencement_schedule_unqualified",
            schedule_text or snippet,
        )
    if (
        exception.temporal_qualifier
        is CommencementTemporalQualifier.JO
        and exception.effective_date >= default_effective
    ) or (
        exception.temporal_qualifier
        is CommencementTemporalQualifier.VASTA
        and exception.effective_date <= default_effective
    ):
        return reject_cross_act_candidate(
            "fi_cross_act_commencement_schedule_unqualified",
            schedule_text or snippet,
        )

    operative_verbs = tuple(
        token
        for token in preamble_evidence.raw_tokens
        if token.cat == "VERB"
    )
    terminators = tuple(
        token
        for token in preamble_evidence.raw_tokens
        if token.cat == "END"
    )
    contextual_defaults = tuple(
        clause
        for clause in extract_target_framed_meta_surface_clauses(
            preamble_text=preamble_text,
            payload_text=schedule_text,
        )
        if clause.kind is MetaClauseKind.COMMENCEMENT
    )
    if (
        len(preambles) != 1
        or len(operative_verbs) != 1
        or operative_verbs[0].verb_code is not SourceVerb.MUUTTAA
        or operative_verbs[0].text != bound_operative_verb_text
        or len(terminators) != 1
        or len(contextual_defaults) != 1
        or contextual_defaults[0].scope
        not in {
            MetaClauseScope.TARGET_PROVISION,
            MetaClauseScope.TARGET_INSTRUMENT,
        }
        or contextual_defaults[0].temporal_shape
        is not MetaClauseTemporalShape.SIMPLE_FIXED_DATE
        or contextual_defaults[0].effective_date
        != default_clauses[0].effective_date
        or contextual_defaults[0].text != default_clauses[0].text
        or contextual_defaults[0].witness is None
    ):
        return reject_cross_act_candidate(
            "fi_cross_act_commencement_preamble_unqualified",
            (preamble_text + " | " + schedule_text)[:400],
        )

    affected_document_href = exact_documents[0].get("href") or ""
    operative_block = exact_documents[0].getparent()
    if operative_block is None:
        return reject_cross_act_candidate(
            "fi_cross_act_commencement_preamble_unqualified",
            (preamble_text + " | " + schedule_text)[:400],
        )
    operative_clause_text = " ".join(
        _paragraph_text(operative_block).split()
    )
    operative_verb_text = bound_operative_verb_text
    operative_anchor = compute_source_anchor(
        source_artifact_id=source_ref,
        raw_bytes=source_bytes,
        clause_text=operative_verb_text,
    )
    affected_document_anchor = compute_source_anchor(
        source_artifact_id=source_ref,
        raw_bytes=source_bytes,
        clause_text=affected_document_href,
    )
    if operative_anchor is None or affected_document_anchor is None:
        return reject_cross_act_candidate(
            "fi_cross_act_commencement_anchor_unqualified",
            (preamble_text + " | " + schedule_text)[:400],
        )

    if own_qualification is None:
        return reject_cross_act_candidate(
            "fi_cross_act_commencement_own_clause_unqualified",
            snippet,
        )
    schedule_anchor = compute_source_anchor(
        source_artifact_id=source_ref,
        raw_bytes=source_bytes,
        clause_text=schedule_text,
    )
    if schedule_anchor is None:
        return reject_cross_act_candidate(
            "fi_cross_act_commencement_anchor_unqualified",
            snippet,
        )
    change = CrossActCommencementChange(
        source_ref=source_ref,
        target_statute=target_statute,
        default_effective_date=default_effective,
        target_address=exception.addresses[0],
        exception_effective_date=exception.effective_date,
        exception_temporal_qualifier=exception.temporal_qualifier,
        schedule_clause_text=schedule_text,
        source_locator=(
            "hcontainer:name=statuteTextWrapper/content/"
            f"p[cross-act-schedule@byte:{schedule_anchor.byte_offset}]"
        ),
        source_anchor=schedule_anchor,
        operative_clause_text=operative_clause_text,
        operative_verb=SourceVerb.MUUTTAA,
        operative_verb_text=operative_verb_text,
        operative_source_locator=(
            _CROSS_ACT_OPERATIVE_SOURCE_LOCATOR_PREFIX
            + str(operative_anchor.byte_offset)
            + "]"
        ),
        operative_source_anchor=operative_anchor,
        affected_document_href=affected_document_href,
        affected_document_source_locator=(
            _CROSS_ACT_AFFECTED_DOCUMENT_LOCATOR_PREFIX
            + str(affected_document_anchor.byte_offset)
            + "]"
        ),
        affected_document_source_anchor=affected_document_anchor,
    )
    return _qualification(
        FixedEntryIntoForceQualificationStatus.QUALIFIED,
        FI_CROSS_ACT_COMMENCEMENT_CHANGE_RULE_ID,
        clause_snippet=own_text,
        authority=own_qualification.authority,
        cross_act_commencement_change=change,
    )


def _qualify_statute_text_wrapper_commencement(
    *,
    act: etree._Element,
    body: etree._Element,
    broad_candidates: tuple[etree._Element, ...],
    source_ref: str,
    source_bytes: bytes,
) -> FixedEntryIntoForceQualification:
    """Qualify the historical flat-wrapper location without scanning raw text."""

    wrappers = tuple(
        child
        for child in body
        if (
            type(child.tag) is str
            and etree.QName(child).localname == "hcontainer"
            and child.get("name") == "statuteTextWrapper"
        )
    )
    direct_candidate_items: list[etree._Element] = []
    for paragraph in broad_candidates:
        content_parent = paragraph.getparent()
        wrapper_parent = (
            content_parent.getparent() if content_parent is not None else None
        )
        if wrapper_parent is not None and any(
            wrapper_parent is wrapper for wrapper in wrappers
        ):
            direct_candidate_items.append(paragraph)
    direct_candidates = tuple(direct_candidate_items)
    snippet = " | ".join(_paragraph_text(p) for p in broad_candidates)[:400]
    if len(direct_candidates) != len(broad_candidates):
        return _qualification(
            FixedEntryIntoForceQualificationStatus.UNRESOLVED,
            "fi_statute_text_wrapper_commencement_outside_act_body",
            clause_snippet=snippet,
        )
    if len(wrappers) != 1:
        return _qualification(
            FixedEntryIntoForceQualificationStatus.UNRESOLVED,
            "fi_statute_text_wrapper_commencement_container_ambiguous",
            clause_snippet=snippet,
        )
    wrapper = wrappers[0]
    contents = tuple(
        child
        for child in wrapper
        if (
            type(child.tag) is str
            and etree.QName(child).localname == "content"
        )
    )
    if len(contents) != 1 or len(wrapper) != 1:
        return _qualification(
            FixedEntryIntoForceQualificationStatus.UNRESOLVED,
            "fi_statute_text_wrapper_commencement_content_ambiguous",
            clause_snippet=snippet,
        )
    content = contents[0]
    cross_act_qualification = _qualify_cross_act_wrapper_commencement(
        act=act,
        content=content,
        source_ref=source_ref,
        source_bytes=source_bytes,
        snippet=snippet,
    )
    cross_act_rejection: FixedEntryIntoForceQualification | None = None
    allow_generic_own_authority = False
    if cross_act_qualification is not None:
        if cross_act_qualification.cross_act_commencement_change is not None:
            return cross_act_qualification
        if cross_act_qualification.cross_act_commencement_residual is not None:
            if (
                cross_act_qualification.qualification_status
                is FixedEntryIntoForceQualificationStatus.QUALIFIED
            ):
                if cross_act_qualification.authority is None:
                    raise ValueError(
                        "qualified cross-act residual lost own-law authority"
                    )
                return cross_act_qualification
            if (
                cross_act_qualification.qualification_status
                is FixedEntryIntoForceQualificationStatus.UNRESOLVED
                and cross_act_qualification.authority is None
            ):
                return cross_act_qualification
            raise ValueError(
                "cross-act residual has an incoherent qualification state"
            )
        if (
            cross_act_qualification.qualification_status
            is not FixedEntryIntoForceQualificationStatus.UNRESOLVED
            or cross_act_qualification.reason_code
            not in _CROSS_ACT_COMMENCEMENT_RESIDUAL_REASON_CODES
        ):
            raise ValueError(
                "cross-act commencement rejection lost its typed residual reason"
            )
        cross_act_residual = CrossActCommencementResidual(
            source_ref=source_ref,
            reason_code=cross_act_qualification.reason_code,
            clause_snippet=(
                cross_act_qualification.clause_snippet
                or _bounded_descendant_text(content)
                or _bounded_descendant_text(act)
            )[:400],
        )
        cross_act_rejection = cross_act_qualification
        allow_generic_own_authority = (
            _cross_act_source_frame_is_closed(act)
            and _cross_act_source_frame_qnames_are_coherent(act)
            and _cross_act_content_frame_is_closed(
                act=act,
                content=content,
            )
        )
    else:
        cross_act_residual = None
    if (
        cross_act_rejection is not None
        and allow_generic_own_authority
        and not broad_candidates
        and len(content) == 1
        and _element_qname_matches(
            content[0],
            localname="p",
            namespace=etree.QName(content).namespace,
        )
        and not tuple(content[0])
    ):
        if cross_act_residual is None:
            raise ValueError(
                "cross-act target payload deferral lost its residual account"
            )
        # One closed, plain target-payload unit contains no candidate for the
        # amending act's own commencement. Bank the foreign claim as a residual
        # and retain only the existing non-authoritative legacy ordering owner.
        # Delete this compatibility seam when selection can explicitly model a
        # source act with no own-law commencement clause.
        return _attach_cross_act_commencement_residual(
            _qualification(
                FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY,
                "fi_statute_text_wrapper_commencement_legacy_family_deferred",
                clause_snippet=cross_act_rejection.clause_snippet,
            ),
            cross_act_residual,
        )
    legacy_own_candidate_with_typed_tail = False
    if (
        allow_generic_own_authority
        and len(broad_candidates) == 1
        and not tuple(broad_candidates[0])
    ):
        candidate_index = next(
            (
                index
                for index, unit in enumerate(content)
                if unit is broad_candidates[0]
            ),
            -1,
        )
        terminal_text = _paragraph_text(broad_candidates[0])
        terminal_clauses = tuple(
            clause
            for clause in extract_meta_surface_clauses(terminal_text)
            if clause.kind is MetaClauseKind.COMMENCEMENT
        )
        trailing_units = tuple(content)[candidate_index + 1 :]
        typed_trailing_units = (
            _trailing_cross_act_legacy_units_are_typed(
                trailing_units,
            )
        )
        legacy_own_candidate_with_typed_tail = (
            candidate_index >= 0
            and len(terminal_clauses) == 1
            and terminal_clauses[0].scope is MetaClauseScope.LAW_WIDE
            and terminal_clauses[0].temporal_shape
            is MetaClauseTemporalShape.SIMPLE_FIXED_DATE
            and terminal_clauses[0].text == terminal_text
            and terminal_clauses[0].witness is not None
            and typed_trailing_units
        )

    def finish(
        qualification: FixedEntryIntoForceQualification,
    ) -> FixedEntryIntoForceQualification:
        if cross_act_residual is None:
            return qualification
        if (
            cross_act_rejection is not None
            and (
                not allow_generic_own_authority
                or (
                    (
                        qualification.qualification_status
                        is not FixedEntryIntoForceQualificationStatus.QUALIFIED
                        or qualification.authority is None
                    )
                    and not (
                        legacy_own_candidate_with_typed_tail
                        and qualification.qualification_status
                        is FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY
                    )
                )
            )
        ):
            qualification = cross_act_rejection
        return _attach_cross_act_commencement_residual(
            qualification,
            cross_act_residual,
        )

    if not len(content) or any(
        type(child.tag) is not str
        or etree.QName(child).localname not in {"p", "table"}
        or (
            etree.QName(child).localname == "table"
            and any(
                clause.kind is MetaClauseKind.COMMENCEMENT
                for clause in extract_meta_surface_clauses(
                    _paragraph_text(child)
                )
            )
        )
        for child in content
    ):
        return finish(
            _qualification(
                FixedEntryIntoForceQualificationStatus.UNRESOLVED,
                "fi_statute_text_wrapper_commencement_units_unaccounted",
                clause_snippet=snippet,
            )
        )

    preambles = tuple(act.findall("./{*}preamble"))
    if len(preambles) > 1:
        return finish(
            _qualification(
                FixedEntryIntoForceQualificationStatus.UNRESOLVED,
                "fi_statute_text_wrapper_commencement_ambiguous",
                clause_snippet=snippet,
            )
        )
    preamble_text = (
        " ".join(
            "".join(
                cast(tuple[str, ...], tuple(preambles[0].itertext()))
            ).split()
        )
        if preambles
        else ""
    )
    analyses = tuple(
        _WrapperCommencementAnalysis(
            paragraph=paragraph,
            clauses=tuple(extract_meta_surface_clauses(_paragraph_text(paragraph))),
            contextual_target_clauses=(
                _contextual_target_commencement_clauses(
                    preamble_text=preamble_text,
                    paragraph=paragraph,
                )
                if preamble_text
                else ()
            ),
        )
        for paragraph in direct_candidates
    )
    eligible = tuple(
        analysis
        for analysis in analyses
        if analysis.is_simple_fixed_law_wide
        and not analysis.contextual_target_clauses
    )
    if not eligible and analyses and all(
        analysis.contextual_target_clauses for analysis in analyses
    ):
        return finish(
            _qualification(
                FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY,
                "fi_statute_text_wrapper_commencement_legacy_family_deferred",
                clause_snippet=snippet,
            )
        )
    if len(eligible) != 1:
        if _legacy_family_has_conflicting_law_wide_rules(direct_candidates):
            return finish(
                _qualification(
                    FixedEntryIntoForceQualificationStatus.UNRESOLVED,
                    "fi_entry_into_force_legacy_family_conflict",
                    clause_snippet=snippet,
                )
            )
        return finish(
            _qualification(
                (
                    FixedEntryIntoForceQualificationStatus.UNRESOLVED
                    if len(eligible) > 1
                    else FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY
                ),
                (
                    "fi_statute_text_wrapper_commencement_ambiguous"
                    if len(eligible) > 1
                    else "fi_statute_text_wrapper_commencement_legacy_family_deferred"
                ),
                clause_snippet=snippet,
            )
        )
    selected_analysis = eligible[0]
    selected = selected_analysis.paragraph
    clause_text = _paragraph_text(selected)
    clauses = list(selected_analysis.clauses)
    excluded_target_state: list[ExcludedTargetStateCommencement] = []
    for analysis in analyses:
        paragraph = analysis.paragraph
        if paragraph is selected:
            continue
        paragraph_text = _paragraph_text(paragraph)
        contextual_clauses = analysis.contextual_target_clauses
        if not contextual_clauses:
            return finish(
                _qualification(
                    FixedEntryIntoForceQualificationStatus.UNRESOLVED,
                    "fi_statute_text_wrapper_commencement_ambiguous",
                    clause_snippet=(paragraph_text + " | " + snippet)[:400],
                )
            )
        source_anchor = compute_source_anchor(
            source_artifact_id=source_ref,
            raw_bytes=source_bytes,
            clause_text=paragraph_text,
        )
        if source_anchor is None:
            occurrence_count = source_bytes.count(paragraph_text.encode("utf-8"))
            return finish(
                _qualification(
                    FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY,
                    (
                        "fi_entry_into_force_anchor_nonunique_legacy_deferred"
                        if occurrence_count > 1
                        else "fi_entry_into_force_anchor_noncontiguous_legacy_deferred"
                    ),
                    clause_snippet=snippet,
                )
            )
        for contextual_clause in contextual_clauses:
            if contextual_clause.witness is None:
                raise ValueError("target-state contextual clause lost parser witness")
            excluded_target_state.append(
                ExcludedTargetStateCommencement(
                    source_locator=(
                        "hcontainer:name=statuteTextWrapper/content/"
                        "p[target-state@byte:"
                        f"{source_anchor.byte_offset}]"
                    ),
                    clause_text=paragraph_text,
                    surface_rule_id=contextual_clause.witness.rule_id,
                    scope=contextual_clause.scope,
                    source_anchor=source_anchor,
                )
            )
    if len(clauses) != 1:
        raise ValueError("selected wrapper authority lost its unique clause")
    clause = clauses[0]
    if (
        clause.kind is not MetaClauseKind.COMMENCEMENT
        or clause.scope is not MetaClauseScope.LAW_WIDE
        or clause.witness is None
        or clause.text != clause_text
        or clause.temporal_shape is not MetaClauseTemporalShape.SIMPLE_FIXED_DATE
    ):
        if _legacy_family_has_conflicting_law_wide_rules((selected,)):
            return finish(
                _qualification(
                    FixedEntryIntoForceQualificationStatus.UNRESOLVED,
                    "fi_entry_into_force_legacy_family_conflict",
                    clause_snippet=clause_text,
                )
            )
        return finish(
            _qualification(
                FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY,
                "fi_statute_text_wrapper_commencement_legacy_family_deferred",
                clause_snippet=clause_text,
            )
        )
    return finish(
        _qualify_validated_fixed_clause(
            clause=clause,
            clause_text=clause_text,
            source_ref=source_ref,
            source_bytes=source_bytes,
            source_locator=_STATUTE_TEXT_WRAPPER_SOURCE_LOCATOR,
            rule_id=FI_STATUTE_TEXT_WRAPPER_FIXED_DATE_RULE_ID,
            excluded_target_state_commencements=tuple(excluded_target_state),
        )
    )


def qualify_fixed_entry_into_force_authority(
    tree: etree._Element,
    *,
    source_ref: str,
    source_bytes: bytes | None,
) -> FixedEntryIntoForceQualification:
    """Account for and, when proved, admit one fixed commencement source unit."""

    broad_containers = tuple(
        tree.findall('.//{*}hcontainer[@name="entryIntoForce"]')
    )
    broad_wrappers = tuple(
        tree.findall('.//{*}hcontainer[@name="statuteTextWrapper"]')
    )
    broad_wrapper_candidates = _statute_wrapper_commencement_paragraphs(tree)
    broad_formula_candidates = _enacting_clause_embedded_commencement_blocks(tree)
    broad_metadata_entries = tuple(tree.findall(".//{*}dateEntryIntoForce"))
    broad_snippet = " | ".join(
        (
            *(
                _bounded_descendant_text(container)
                for container in broad_containers
            ),
            *(_paragraph_text(paragraph) for paragraph in broad_wrapper_candidates),
            *(_paragraph_text(block) for block in broad_formula_candidates),
            *((entry.get("date") or "") for entry in broad_metadata_entries),
        )
    )[:400]
    broad_candidate_present = bool(
        broad_containers
        or broad_wrapper_candidates
        or broad_formula_candidates
        or broad_metadata_entries
    )
    root_kind = etree.QName(tree).localname
    acts = (tree,) if root_kind == "act" else tuple(tree.findall("./{*}act"))
    if not acts:
        return _qualification(
            (
                FixedEntryIntoForceQualificationStatus.UNRESOLVED
                if broad_candidate_present
                else FixedEntryIntoForceQualificationStatus.ABSENT
            ),
            (
                "fi_entry_into_force_act_absent_with_candidate"
                if broad_candidate_present
                else "fi_entry_into_force_act_absent"
            ),
            clause_snippet=broad_snippet,
        )
    if len(acts) != 1:
        return _qualification(
            FixedEntryIntoForceQualificationStatus.UNRESOLVED,
            "fi_entry_into_force_act_ambiguous",
            clause_snippet=broad_snippet,
        )
    act = acts[0]
    foreign_cross_act_candidate = (
        _has_structural_foreign_affected_document_candidate(
            act,
        )
    )
    if foreign_cross_act_candidate:
        preamble = act.find("./{*}preamble")
        frame_snippet = (
            _bounded_descendant_text(preamble)
            if preamble is not None
            else ""
        )
        broad_snippet = " | ".join(
            part for part in (broad_snippet, frame_snippet) if part
        )[:400]

    def with_cross_act_residual(
        qualification: FixedEntryIntoForceQualification,
        *,
        reason_code: str,
        failure_snippet: str = "",
    ) -> FixedEntryIntoForceQualification:
        if not foreign_cross_act_candidate:
            return qualification
        return _attach_cross_act_commencement_residual(
            qualification,
            CrossActCommencementResidual(
                source_ref=source_ref,
                reason_code=reason_code,
                clause_snippet=(
                    failure_snippet
                    or qualification.clause_snippet
                    or _bounded_descendant_text(act)
                    or "unqualified cross-act source frame"
                )[:400],
            ),
        )

    act_formula_candidates = _enacting_clause_embedded_commencement_blocks(act)
    if len(act_formula_candidates) != len(broad_formula_candidates):
        return with_cross_act_residual(
            _qualification(
                FixedEntryIntoForceQualificationStatus.UNRESOLVED,
                "fi_enacting_clause_embedded_commencement_outside_act_preamble",
                clause_snippet=broad_snippet,
            ),
            reason_code="fi_cross_act_commencement_preamble_unqualified",
        )
    metadata_entries = tuple(
        (
            *act.findall("./{*}meta/{*}proprietary/{*}dateEntryIntoForce"),
            *act.findall("./{*}meta/{*}lifecycle/{*}dateEntryIntoForce"),
            *act.findall(
                "./{*}meta/{*}lifecycle/{*}eventRef/{*}dateEntryIntoForce"
            ),
        )
    )
    if len(metadata_entries) != len(broad_metadata_entries):
        return with_cross_act_residual(
            _qualification(
                FixedEntryIntoForceQualificationStatus.UNRESOLVED,
                "fi_entry_into_force_explicit_metadata_outside_act_meta",
                clause_snippet=broad_snippet,
            ),
            reason_code="fi_cross_act_commencement_metadata_conflict",
        )
    if len(metadata_entries) > 1:
        return with_cross_act_residual(
            _qualification(
                FixedEntryIntoForceQualificationStatus.UNRESOLVED,
                "fi_entry_into_force_explicit_metadata_ambiguous",
                clause_snippet=" | ".join(
                    (entry.get("date") or "") for entry in metadata_entries
                ),
            ),
            reason_code="fi_cross_act_commencement_metadata_conflict",
        )
    metadata_date: dt.date | None = None
    if metadata_entries:
        metadata_entry = metadata_entries[0]
        metadata_date_text = metadata_entry.get("date") or ""
        try:
            metadata_date = dt.date.fromisoformat(metadata_date_text)
        except ValueError:
            return with_cross_act_residual(
                _qualification(
                    FixedEntryIntoForceQualificationStatus.UNRESOLVED,
                    "fi_entry_into_force_explicit_metadata_invalid",
                    clause_snippet=(
                        metadata_date_text + " | " + broad_snippet
                    ).strip(" |")[:400],
                ),
                reason_code="fi_cross_act_commencement_metadata_conflict",
            )
    bodies = tuple(act.findall("./{*}body"))
    if not bodies:
        if metadata_date is not None and not (
            broad_containers
            or broad_wrapper_candidates
            or broad_formula_candidates
            or foreign_cross_act_candidate
        ):
            return _qualification(
                FixedEntryIntoForceQualificationStatus.DEFERRED_TO_METADATA,
                "fi_entry_into_force_explicit_metadata_present",
                clause_snippet=metadata_date.isoformat(),
            )
        return with_cross_act_residual(
            _qualification(
                (
                    FixedEntryIntoForceQualificationStatus.UNRESOLVED
                    if broad_containers
                    or broad_wrapper_candidates
                    or broad_formula_candidates
                    or foreign_cross_act_candidate
                    else FixedEntryIntoForceQualificationStatus.ABSENT
                ),
                (
                    "fi_entry_into_force_body_absent_with_candidate"
                    if broad_containers
                    or broad_wrapper_candidates
                    or broad_formula_candidates
                    or foreign_cross_act_candidate
                    else "fi_entry_into_force_body_absent"
                ),
                clause_snippet=broad_snippet,
            ),
            reason_code="fi_cross_act_commencement_wrapper_unqualified",
        )
    if len(bodies) != 1:
        return with_cross_act_residual(
            _qualification(
                FixedEntryIntoForceQualificationStatus.UNRESOLVED,
                "fi_entry_into_force_body_ambiguous",
                clause_snippet=broad_snippet,
            ),
            reason_code="fi_cross_act_commencement_wrapper_unqualified",
        )
    body = bodies[0]
    containers = tuple(
        child
        for child in body
        if (
            type(child.tag) is str
            and etree.QName(child).localname == "hcontainer"
            and child.get("name") == "entryIntoForce"
        )
    )
    if len(containers) != len(broad_containers):
        return with_cross_act_residual(
            _qualification(
                FixedEntryIntoForceQualificationStatus.UNRESOLVED,
                "fi_entry_into_force_container_outside_act_body",
                clause_snippet=broad_snippet,
            ),
            reason_code="fi_cross_act_commencement_wrapper_unqualified",
        )
    if len(containers) > 1:
        return with_cross_act_residual(
            _qualification(
                FixedEntryIntoForceQualificationStatus.UNRESOLVED,
                "fi_entry_into_force_container_ambiguous",
                clause_snippet=" | ".join(
                    _bounded_descendant_text(container)
                    for container in containers
                ),
            ),
            reason_code="fi_cross_act_commencement_wrapper_unqualified",
        )
    if containers:
        container = containers[0]
        if len(container) != 1:
            return with_cross_act_residual(
                _qualification(
                    FixedEntryIntoForceQualificationStatus.UNRESOLVED,
                    "fi_entry_into_force_container_units_unaccounted",
                    clause_snippet=_bounded_descendant_text(container),
                ),
                reason_code="fi_cross_act_commencement_wrapper_unqualified",
            )
        direct_contents = tuple(
            child
            for child in container
            if (
                type(child.tag) is str
                and etree.QName(child).localname == "content"
            )
        )
        if len(direct_contents) != 1:
            return with_cross_act_residual(
                _qualification(
                    FixedEntryIntoForceQualificationStatus.UNRESOLVED,
                    "fi_entry_into_force_content_ambiguous",
                    clause_snippet=_bounded_descendant_text(container),
                ),
                reason_code="fi_cross_act_commencement_wrapper_unqualified",
            )
        if any(
            type(child.tag) is not str
            or etree.QName(child).localname not in {"p", "table"}
            or (
                etree.QName(child).localname == "table"
                and any(
                clause.kind is MetaClauseKind.COMMENCEMENT
                for clause in extract_meta_surface_clauses(
                    _paragraph_text(child)
                )
                )
            )
            for child in direct_contents[0]
        ):
            return with_cross_act_residual(
                _qualification(
                    FixedEntryIntoForceQualificationStatus.UNRESOLVED,
                    "fi_entry_into_force_container_units_unaccounted",
                    clause_snippet=_bounded_descendant_text(container),
                ),
                reason_code="fi_cross_act_commencement_wrapper_unqualified",
            )
    wrappers = tuple(
        child
        for child in body
        if (
            type(child.tag) is str
            and etree.QName(child).localname == "hcontainer"
            and child.get("name") == "statuteTextWrapper"
        )
    )
    if foreign_cross_act_candidate and not containers:
        if source_bytes is None or not source_ref:
            return _qualification(
                FixedEntryIntoForceQualificationStatus.UNRESOLVED,
                "fi_entry_into_force_source_unavailable_with_candidate",
                clause_snippet=broad_snippet,
            )
        if containers or len(wrappers) != 1 or len(broad_wrappers) != 1:
            return with_cross_act_residual(
                _qualification(
                    FixedEntryIntoForceQualificationStatus.UNRESOLVED,
                    "fi_cross_act_commencement_wrapper_unqualified",
                    clause_snippet=broad_snippet,
                ),
                reason_code="fi_cross_act_commencement_wrapper_unqualified",
            )
        wrapper_contents = tuple(
            child
            for child in wrappers[0]
            if (
                type(child.tag) is str
                and etree.QName(child).localname == "content"
            )
        )
        if len(wrapper_contents) != 1 or len(wrappers[0]) != 1:
            return with_cross_act_residual(
                _qualification(
                    FixedEntryIntoForceQualificationStatus.UNRESOLVED,
                    "fi_cross_act_commencement_wrapper_unqualified",
                    clause_snippet=broad_snippet,
                ),
                reason_code="fi_cross_act_commencement_wrapper_unqualified",
            )
        wrapper_qualification = _qualify_statute_text_wrapper_commencement(
            act=act,
            body=body,
            broad_candidates=broad_wrapper_candidates,
            source_ref=source_ref,
            source_bytes=source_bytes,
        )
        if metadata_date is None:
            return wrapper_qualification
        prose_authority = wrapper_qualification.authority
        metadata_conflicts = (
            prose_authority is not None
            and prose_authority.effective_date != metadata_date
        )
        metadata_qualification = _qualification(
            (
                FixedEntryIntoForceQualificationStatus.UNRESOLVED
                if metadata_conflicts
                else FixedEntryIntoForceQualificationStatus.DEFERRED_TO_METADATA
            ),
            (
                "fi_entry_into_force_explicit_metadata_prose_conflict"
                if metadata_conflicts
                else "fi_entry_into_force_explicit_metadata_present"
            ),
            clause_snippet=(
                metadata_date.isoformat()
                + " | "
                + wrapper_qualification.clause_snippet
            )[:400],
        )
        cross_act_residual = (
            wrapper_qualification.cross_act_commencement_residual
        )
        if cross_act_residual is None:
            change = wrapper_qualification.cross_act_commencement_change
            if change is None:
                raise ValueError(
                    "structurally claimed cross-act wrapper lost its "
                    "change or residual account"
                )
            cross_act_residual = CrossActCommencementResidual(
                source_ref=source_ref,
                reason_code=(
                    "fi_cross_act_commencement_metadata_conflict"
                    if metadata_conflicts
                    else "fi_cross_act_commencement_metadata_deferred"
                ),
                clause_snippet=(
                    metadata_date.isoformat()
                    + " | "
                    + change.schedule_clause_text
                )[:400],
            )
        return _attach_cross_act_commencement_residual(
            metadata_qualification,
            cross_act_residual,
        )
    if broad_wrapper_candidates:
        if len(wrappers) != len(broad_wrappers):
            return with_cross_act_residual(
                _qualification(
                    FixedEntryIntoForceQualificationStatus.UNRESOLVED,
                    "fi_statute_text_wrapper_commencement_outside_act_body",
                    clause_snippet=broad_snippet,
                ),
                reason_code="fi_cross_act_commencement_wrapper_unqualified",
            )
        if len(wrappers) != 1:
            return with_cross_act_residual(
                _qualification(
                    FixedEntryIntoForceQualificationStatus.UNRESOLVED,
                    "fi_statute_text_wrapper_commencement_container_ambiguous",
                    clause_snippet=broad_snippet,
                ),
                reason_code="fi_cross_act_commencement_wrapper_unqualified",
            )
        wrapper_contents = tuple(
            child
            for child in wrappers[0]
            if (
                type(child.tag) is str
                and etree.QName(child).localname == "content"
            )
        )
        if len(wrapper_contents) != 1 or len(wrappers[0]) != 1:
            return with_cross_act_residual(
                _qualification(
                    FixedEntryIntoForceQualificationStatus.UNRESOLVED,
                    "fi_statute_text_wrapper_commencement_content_ambiguous",
                    clause_snippet=broad_snippet,
                ),
                reason_code="fi_cross_act_commencement_wrapper_unqualified",
            )
        if any(
            type(child.tag) is not str
            or etree.QName(child).localname not in {"p", "table"}
            or (
                etree.QName(child).localname == "table"
                and any(
                clause.kind is MetaClauseKind.COMMENCEMENT
                for clause in extract_meta_surface_clauses(
                    _paragraph_text(child)
                )
                )
            )
            for child in wrapper_contents[0]
        ):
            return with_cross_act_residual(
                _qualification(
                    FixedEntryIntoForceQualificationStatus.UNRESOLVED,
                    "fi_statute_text_wrapper_commencement_units_unaccounted",
                    clause_snippet=broad_snippet,
                ),
                reason_code="fi_cross_act_commencement_wrapper_unqualified",
            )
    standard_candidates = tuple(
        paragraph
        for container in containers
        for paragraph in container.findall("./{*}content/{*}p")
    )
    if (
        _has_amendment_wide_or_unresolved_commencement(
            broad_formula_candidates
        )
        and (
            _has_amendment_wide_or_unresolved_commencement(
                standard_candidates
            )
            or _has_amendment_wide_or_unresolved_commencement(
                broad_wrapper_candidates
            )
        )
    ):
        return with_cross_act_residual(
            _qualification(
                FixedEntryIntoForceQualificationStatus.UNRESOLVED,
                "fi_enacting_clause_embedded_commencement_cross_layout_conflict",
                clause_snippet=broad_snippet,
            ),
            reason_code="fi_cross_act_commencement_wrapper_unqualified",
        )
    cross_layout_exclusions: tuple[ExcludedTargetStateCommencement, ...] = ()
    if containers and broad_wrapper_candidates:
        if not source_ref or source_bytes is None:
            return with_cross_act_residual(
                _qualification(
                    FixedEntryIntoForceQualificationStatus.UNRESOLVED,
                    "fi_entry_into_force_source_unavailable_with_candidate",
                    clause_snippet=broad_snippet,
                ),
                reason_code="fi_cross_act_commencement_wrapper_unqualified",
            )
        wrapper_accounting = _account_wrapper_target_state(
            act=act,
            body=body,
            broad_candidates=broad_wrapper_candidates,
            source_ref=source_ref,
            source_bytes=source_bytes,
        )
        if not wrapper_accounting.accepted:
            return with_cross_act_residual(
                _qualification(
                    _QUALIFICATION_REASON_STATUS[
                        wrapper_accounting.reason_code
                    ],
                    wrapper_accounting.reason_code,
                    clause_snippet=wrapper_accounting.clause_snippet,
                ),
                reason_code="fi_cross_act_commencement_wrapper_unqualified",
            )
        cross_layout_exclusions = wrapper_accounting.exclusions
    if metadata_date is not None:
        if _metadata_conflicts_with_prose_commencement(
            metadata_date=metadata_date,
            entry_containers=containers,
            wrapper_candidates=(
                () if cross_layout_exclusions else broad_wrapper_candidates
            ),
            formula_candidates=tuple(
                block
                for block in broad_formula_candidates
                if any(
                    clause.scope
                    not in {
                        MetaClauseScope.TARGET_PROVISION,
                        MetaClauseScope.TARGET_INSTRUMENT,
                    }
                    for clause in extract_meta_surface_clauses(
                        _paragraph_text(block)
                    )
                    if clause.kind is MetaClauseKind.COMMENCEMENT
                )
            ),
        ):
            return with_cross_act_residual(
                _qualification(
                    FixedEntryIntoForceQualificationStatus.UNRESOLVED,
                    "fi_entry_into_force_explicit_metadata_prose_conflict",
                    clause_snippet=broad_snippet,
                ),
                reason_code="fi_cross_act_commencement_metadata_conflict",
            )
        return with_cross_act_residual(
            _qualification(
                FixedEntryIntoForceQualificationStatus.DEFERRED_TO_METADATA,
                "fi_entry_into_force_explicit_metadata_present",
                clause_snippet=(
                    metadata_date.isoformat()
                    + " | "
                    + broad_snippet
                )[:400],
            ),
            reason_code="fi_cross_act_commencement_metadata_deferred",
        )
    if not source_ref or source_bytes is None:
        return with_cross_act_residual(
            _qualification(
                (
                    FixedEntryIntoForceQualificationStatus.UNRESOLVED
                    if broad_containers
                    or broad_wrapper_candidates
                    or broad_formula_candidates
                    else FixedEntryIntoForceQualificationStatus.ABSENT
                ),
                (
                    "fi_entry_into_force_source_unavailable_with_candidate"
                    if broad_containers
                    or broad_wrapper_candidates
                    or broad_formula_candidates
                    else "fi_entry_into_force_source_unavailable"
                ),
                clause_snippet=broad_snippet,
            ),
            reason_code="fi_cross_act_commencement_wrapper_unqualified",
        )
    if not containers:
        if broad_wrapper_candidates:
            return _qualify_statute_text_wrapper_commencement(
                act=act,
                body=body,
                broad_candidates=broad_wrapper_candidates,
                source_ref=source_ref,
                source_bytes=source_bytes,
            )
        if broad_formula_candidates:
            return _qualify_enacting_clause_embedded_commencement(
                act=act,
                broad_candidates=broad_formula_candidates,
                source_ref=source_ref,
                source_bytes=source_bytes,
            )
        return _qualification(
            (
                FixedEntryIntoForceQualificationStatus.UNRESOLVED
                if broad_containers
                else FixedEntryIntoForceQualificationStatus.ABSENT
            ),
            (
                "fi_entry_into_force_container_outside_act_body"
                if broad_containers
                else "fi_entry_into_force_container_absent"
            ),
            clause_snippet=broad_snippet,
        )
    container = containers[0]
    contents = tuple(
        child for child in container if etree.QName(child).localname == "content"
    )
    paragraphs = tuple(
        child for child in contents[0] if etree.QName(child).localname == "p"
    )
    if len(paragraphs) != len(contents[0]):
        paragraphs = ()
    if len(paragraphs) != 1:
        if _legacy_family_has_conflicting_law_wide_rules(paragraphs):
            return with_cross_act_residual(
                _qualification(
                    FixedEntryIntoForceQualificationStatus.UNRESOLVED,
                    "fi_entry_into_force_legacy_family_conflict",
                    clause_snippet=_bounded_descendant_text(container),
                ),
                reason_code="fi_cross_act_commencement_wrapper_unqualified",
            )
        multi_paragraph = _typed_commencement_across_paragraphs(
            paragraphs,
            act=act,
            source_ref=source_ref,
        )
        if multi_paragraph is not None:
            return with_cross_act_residual(
                _qualify_validated_fixed_clause(
                    clause=multi_paragraph.clause,
                    clause_text=multi_paragraph.clause.text,
                    source_ref=source_ref,
                    source_bytes=source_bytes,
                    source_locator=_ENTRY_INTO_FORCE_SOURCE_LOCATOR,
                    rule_id=FI_FIXED_ENTRY_INTO_FORCE_RULE_ID,
                    provision_clauses=multi_paragraph.provision_clauses,
                ),
                reason_code="fi_cross_act_commencement_wrapper_unqualified",
            )
        fused_account = _try_fused_same_sentence_across_paragraphs(paragraphs)
        if fused_account is not None and source_bytes is not None:
            return with_cross_act_residual(
                _qualify_fused_same_sentence_whole_act_validity(
                    fused_account,
                    source_ref=source_ref,
                    source_bytes=source_bytes,
                ),
                reason_code="fi_cross_act_commencement_wrapper_unqualified",
            )
        return with_cross_act_residual(
            _qualification(
                FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY,
                "fi_entry_into_force_multi_paragraph_legacy_family_deferred",
                clause_snippet=_bounded_descendant_text(container),
            ),
            reason_code="fi_cross_act_commencement_wrapper_unqualified",
        )

    text_parts = tuple(paragraphs[0].itertext())
    if any(type(part) is not str for part in text_parts):
        raise TypeError("entry-into-force paragraph text must contain exact strings")
    clause_text = "".join(cast(tuple[str, ...], text_parts)).strip()
    fused_account = _try_closed_fused_same_sentence_paragraph(clause_text)
    if fused_account is not None and source_bytes is not None:
        return with_cross_act_residual(
            _qualify_fused_same_sentence_whole_act_validity(
                fused_account,
                source_ref=source_ref,
                source_bytes=source_bytes,
            ),
            reason_code="fi_cross_act_commencement_wrapper_unqualified",
        )
    clauses = _bind_own_law_provision_statute(
        act,
        tuple(extract_meta_surface_clauses(clause_text)),
        source_ref=source_ref,
    )
    accounted = (
        _AccountedFixedCommencement(clauses[0], ())
        if len(clauses) == 1
        else _typed_commencement_with_accounted_tail(clauses, clause_text)
    )
    if accounted is None:
        fused_account = _try_closed_fused_same_sentence_paragraph(clause_text)
        if fused_account is not None and source_bytes is not None:
            return with_cross_act_residual(
                _qualify_fused_same_sentence_whole_act_validity(
                    fused_account,
                    source_ref=source_ref,
                    source_bytes=source_bytes,
                ),
                reason_code="fi_cross_act_commencement_wrapper_unqualified",
            )
        if _legacy_family_has_conflicting_law_wide_rules(paragraphs):
            return with_cross_act_residual(
                _qualification(
                    FixedEntryIntoForceQualificationStatus.UNRESOLVED,
                    "fi_entry_into_force_legacy_family_conflict",
                    clause_snippet=clause_text,
                ),
                reason_code="fi_cross_act_commencement_wrapper_unqualified",
            )
        return with_cross_act_residual(
            _qualification(
                FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY,
                "fi_entry_into_force_unrecognized_clause_legacy_family_deferred",
                clause_snippet=clause_text,
            ),
            reason_code="fi_cross_act_commencement_wrapper_unqualified",
        )
    clause = accounted.clause
    if (
        clause.kind is not MetaClauseKind.COMMENCEMENT
        or clause.scope is not MetaClauseScope.LAW_WIDE
        or clause.witness is None
        or (len(clauses) == 1 and clause.text != clause_text)
        or clause.temporal_shape is not MetaClauseTemporalShape.SIMPLE_FIXED_DATE
    ):
        fused_account = _try_closed_fused_same_sentence_paragraph(clause_text)
        if fused_account is not None and source_bytes is not None:
            return with_cross_act_residual(
                _qualify_fused_same_sentence_whole_act_validity(
                    fused_account,
                    source_ref=source_ref,
                    source_bytes=source_bytes,
                ),
                reason_code="fi_cross_act_commencement_wrapper_unqualified",
            )
        if _legacy_family_has_conflicting_law_wide_rules(paragraphs):
            return with_cross_act_residual(
                _qualification(
                    FixedEntryIntoForceQualificationStatus.UNRESOLVED,
                    "fi_entry_into_force_legacy_family_conflict",
                    clause_snippet=clause_text,
                ),
                reason_code="fi_cross_act_commencement_wrapper_unqualified",
            )
        return with_cross_act_residual(
            _qualification(
                FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY,
                "fi_entry_into_force_compound_clause_legacy_family_deferred",
                clause_snippet=clause_text,
            ),
            reason_code="fi_cross_act_commencement_wrapper_unqualified",
        )

    return with_cross_act_residual(
        _qualify_validated_fixed_clause(
            clause=clause,
            clause_text=clause.text,
            source_ref=source_ref,
            source_bytes=source_bytes,
            source_locator=_ENTRY_INTO_FORCE_SOURCE_LOCATOR,
            rule_id=FI_FIXED_ENTRY_INTO_FORCE_RULE_ID,
            excluded_target_state_commencements=cross_layout_exclusions,
            provision_clauses=accounted.provision_clauses,
        ),
        reason_code="fi_cross_act_commencement_wrapper_unqualified",
    )


def qualify_entry_into_force_authority_with_cross_source_trigger(
    tree: etree._Element,
    *,
    source_ref: str,
    source_bytes: bytes | None,
) -> FixedEntryIntoForceQualification:
    """Qualify local commencement, then join one exact later trigger if needed."""

    qualification = qualify_fixed_entry_into_force_authority(
        tree,
        source_ref=source_ref,
        source_bytes=source_bytes,
    )
    if (
        qualification.reason_code
        != "fi_cross_act_commencement_pending_decree_unresolved"
    ):
        return qualification
    return admit_cross_source_commencement_trigger(
        qualification,
        target_statute_id=source_ref,
        witness=separate_commencement_law_witness(source_ref),
    )


def project_fixed_entry_into_force_authority(
    authority: FixedEntryIntoForceAuthority | None,
) -> FixedEntryIntoForceAuthorityProjection | None:
    """Project the typed authority into JSON-safe replay-plan lineage."""

    if authority is None:
        return None
    anchor = authority.source_anchor
    activation = authority.activation_rule
    return {
        "rule_id": authority.rule_id,
        "source_ref": authority.source_ref,
        "source_locator": authority.source_locator,
        "clause_text": authority.clause_text,
        "surface_rule_id": authority.surface_rule_id,
        "scope": authority.scope.value,
        "temporal_shape": authority.temporal_shape.value,
        "effective_date": authority.effective_date.isoformat(),
        "activation_kind": activation.kind,
        "activation_effective_date": activation.effective_date,
        "activation_condition_ref": activation.condition_ref,
        "activation_raw_text": activation.raw_text,
        "anchor_byte_offset": anchor.byte_offset,
        "anchor_byte_len": anchor.byte_len,
        "anchor_quote_hash": anchor.quote_hash,
        "excluded_target_state_commencements": tuple(
            ExcludedTargetStateCommencementProjection(
                rule_id=exclusion.rule_id,
                source_locator=exclusion.source_locator,
                clause_text=exclusion.clause_text,
                surface_rule_id=exclusion.surface_rule_id,
                scope=exclusion.scope.value,
                anchor_byte_offset=exclusion.source_anchor.byte_offset,
                anchor_byte_len=exclusion.source_anchor.byte_len,
                anchor_quote_hash=exclusion.source_anchor.quote_hash,
            )
            for exclusion in authority.excluded_target_state_commencements
        ),
        "provision_scoped_commencements": tuple(
            OwnLawProvisionScopedCommencementProjection(
                rule_id=companion.rule_id,
                source_locator=companion.source_locator,
                clause_text=companion.clause_text,
                surface_rule_id=companion.surface_rule_id,
                scope=companion.scope.value,
                target_statute_id=companion.target_statute_id,
                provision_path=companion.provision.path,
                effective_date=companion.effective_date.isoformat(),
                temporal_qualifier=companion.temporal_qualifier.value,
                anchor_byte_offset=companion.source_anchor.byte_offset,
                anchor_byte_len=companion.source_anchor.byte_len,
                anchor_quote_hash=companion.source_anchor.quote_hash,
            )
            for companion in authority.provision_scoped_commencements
        ),
    }


def _required_str(record: Mapping[str, object], key: str) -> str:
    if key not in record:
        raise EffectiveDateAuthorityProjectionError(
            f"typed effective-date authority requires string field {key!r}"
        )
    value = record[key]
    if type(value) is not str:
        raise EffectiveDateAuthorityProjectionError(
            f"typed effective-date authority requires string field {key!r}"
        )
    return value


def _required_int(record: Mapping[str, object], key: str) -> int:
    if key not in record:
        raise EffectiveDateAuthorityProjectionError(
            f"typed effective-date authority requires integer field {key!r}"
        )
    value = record[key]
    if type(value) is not int:
        raise EffectiveDateAuthorityProjectionError(
            f"typed effective-date authority requires integer field {key!r}"
        )
    return value


def _restore_target_state_exclusions(
    value: object,
    *,
    source_ref: str,
) -> tuple[ExcludedTargetStateCommencement, ...]:
    if not isinstance(value, (list, tuple)):
        raise EffectiveDateAuthorityProjectionError(
            "target-state exclusions must be an exact sequence"
        )
    exclusions: list[ExcludedTargetStateCommencement] = []
    expected_keys = {
        "rule_id",
        "source_locator",
        "clause_text",
        "surface_rule_id",
        "scope",
        "anchor_byte_offset",
        "anchor_byte_len",
        "anchor_quote_hash",
    }
    for item in value:
        if not isinstance(item, Mapping):
            raise EffectiveDateAuthorityProjectionError(
                "target-state exclusion must be a mapping"
            )
        record = cast(Mapping[str, object], item)
        if set(record.keys()) != expected_keys:
            raise EffectiveDateAuthorityProjectionError(
                "target-state exclusion has missing or surplus fields"
            )
        try:
            exclusions.append(
                ExcludedTargetStateCommencement(
                    rule_id=_required_str(record, "rule_id"),
                    source_locator=_required_str(record, "source_locator"),
                    clause_text=_required_str(record, "clause_text"),
                    surface_rule_id=_required_str(record, "surface_rule_id"),
                    scope=MetaClauseScope(_required_str(record, "scope")),
                    source_anchor=SourceAnchor(
                        source_artifact_id=source_ref,
                        byte_offset=_required_int(record, "anchor_byte_offset"),
                        byte_len=_required_int(record, "anchor_byte_len"),
                        quote_hash=_required_str(record, "anchor_quote_hash"),
                    ),
                )
            )
        except EffectiveDateAuthorityProjectionError:
            raise
        except (TypeError, ValueError) as exc:
            raise EffectiveDateAuthorityProjectionError(
                "target-state exclusion fields fail carrier validation"
            ) from exc
    return tuple(exclusions)


def _restore_provision_path(value: object) -> tuple[tuple[str, str], ...]:
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise EffectiveDateAuthorityProjectionError(
            "provision path must be a chapter/section pair"
        )
    path: list[tuple[str, str]] = []
    for segment in value:
        if (
            not isinstance(segment, (list, tuple))
            or len(segment) != 2
            or type(segment[0]) is not str
            or type(segment[1]) is not str
        ):
            raise EffectiveDateAuthorityProjectionError(
                "provision path segment must be a kind/label pair"
            )
        path.append((segment[0], segment[1]))
    return tuple(path)


def _restore_provision_scoped_commencements(
    value: object,
    *,
    source_ref: str,
) -> tuple[OwnLawProvisionScopedCommencement, ...]:
    if not isinstance(value, (list, tuple)):
        raise EffectiveDateAuthorityProjectionError(
            "provision-scoped commencements must be an exact sequence"
        )
    companions: list[OwnLawProvisionScopedCommencement] = []
    expected_keys = {
        "rule_id",
        "source_locator",
        "clause_text",
        "surface_rule_id",
        "scope",
        "target_statute_id",
        "provision_path",
        "effective_date",
        "temporal_qualifier",
        "anchor_byte_offset",
        "anchor_byte_len",
        "anchor_quote_hash",
    }
    for item in value:
        if not isinstance(item, Mapping):
            raise EffectiveDateAuthorityProjectionError(
                "provision-scoped commencement must be a mapping"
            )
        record = cast(Mapping[str, object], item)
        if set(record.keys()) != expected_keys:
            raise EffectiveDateAuthorityProjectionError(
                "provision-scoped commencement has missing or surplus fields"
            )
        try:
            companions.append(
                OwnLawProvisionScopedCommencement(
                    rule_id=_required_str(record, "rule_id"),
                    source_locator=_required_str(record, "source_locator"),
                    clause_text=_required_str(record, "clause_text"),
                    surface_rule_id=_required_str(record, "surface_rule_id"),
                    scope=MetaClauseScope(_required_str(record, "scope")),
                    target_statute_id=_required_str(record, "target_statute_id"),
                    provision=LegalAddress(
                        path=_restore_provision_path(record["provision_path"])
                    ),
                    effective_date=dt.date.fromisoformat(
                        _required_str(record, "effective_date")
                    ),
                    temporal_qualifier=CommencementTemporalQualifier(
                        _required_str(record, "temporal_qualifier")
                    ),
                    source_anchor=SourceAnchor(
                        source_artifact_id=source_ref,
                        byte_offset=_required_int(record, "anchor_byte_offset"),
                        byte_len=_required_int(record, "anchor_byte_len"),
                        quote_hash=_required_str(record, "anchor_quote_hash"),
                    ),
                )
            )
        except EffectiveDateAuthorityProjectionError:
            raise
        except (TypeError, ValueError) as exc:
            raise EffectiveDateAuthorityProjectionError(
                "provision-scoped commencement fields fail carrier validation"
            ) from exc
    return tuple(companions)


def restore_fixed_entry_into_force_authority(
    value: JsonValue,
) -> FixedEntryIntoForceAuthority | None:
    """Restore a replay-plan projection; present malformed data fails loud."""

    if value is None:
        return None
    if not isinstance(value, Mapping):
        raise EffectiveDateAuthorityProjectionError(
            "typed effective-date authority projection must be a mapping"
        )
    record = cast(Mapping[str, object], value)
    expected_keys = {
        "rule_id",
        "source_ref",
        "source_locator",
        "clause_text",
        "surface_rule_id",
        "scope",
        "temporal_shape",
        "effective_date",
        "activation_kind",
        "activation_effective_date",
        "activation_condition_ref",
        "activation_raw_text",
        "anchor_byte_offset",
        "anchor_byte_len",
        "anchor_quote_hash",
        "excluded_target_state_commencements",
        "provision_scoped_commencements",
    }
    actual_keys = tuple(record.keys())
    if any(type(key) is not str for key in actual_keys):
        raise EffectiveDateAuthorityProjectionError(
            "typed effective-date authority projection keys must be exact strings"
        )
    if set(actual_keys) != expected_keys:
        raise EffectiveDateAuthorityProjectionError(
            "typed effective-date authority projection has missing or surplus fields"
        )
    source_ref = _required_str(record, "source_ref")
    try:
        scope = MetaClauseScope(_required_str(record, "scope"))
        temporal_shape = MetaClauseTemporalShape(
            _required_str(record, "temporal_shape")
        )
        effective_date = dt.date.fromisoformat(_required_str(record, "effective_date"))
    except ValueError as exc:
        raise EffectiveDateAuthorityProjectionError(
            "typed effective-date authority has an invalid scope or ISO date"
        ) from exc
    try:
        activation = ActivationRule(
            kind=cast(ActivationKind, _required_str(record, "activation_kind")),
            effective_date=_required_str(record, "activation_effective_date"),
            condition_ref=_required_str(record, "activation_condition_ref"),
            raw_text=_required_str(record, "activation_raw_text"),
        )
        return FixedEntryIntoForceAuthority(
            rule_id=_required_str(record, "rule_id"),
            source_ref=source_ref,
            source_locator=_required_str(record, "source_locator"),
            clause_text=_required_str(record, "clause_text"),
            surface_rule_id=_required_str(record, "surface_rule_id"),
            scope=scope,
            temporal_shape=temporal_shape,
            effective_date=effective_date,
            activation_rule=activation,
            source_anchor=SourceAnchor(
                source_artifact_id=source_ref,
                byte_offset=_required_int(record, "anchor_byte_offset"),
                byte_len=_required_int(record, "anchor_byte_len"),
                quote_hash=_required_str(record, "anchor_quote_hash"),
            ),
            excluded_target_state_commencements=(
                _restore_target_state_exclusions(
                    record["excluded_target_state_commencements"],
                    source_ref=source_ref,
                )
            ),
            provision_scoped_commencements=(
                _restore_provision_scoped_commencements(
                    record["provision_scoped_commencements"],
                    source_ref=source_ref,
                )
            ),
        )
    except EffectiveDateAuthorityProjectionError:
        raise
    except (TypeError, ValueError) as exc:
        raise EffectiveDateAuthorityProjectionError(
            "typed effective-date authority fields fail carrier validation"
        ) from exc


def _project_cross_act_commencement_change(
    change: CrossActCommencementChange | None,
) -> CrossActCommencementChangeProjection | None:
    if change is None:
        return None
    anchor = change.source_anchor
    operative_anchor = change.operative_source_anchor
    affected_document_anchor = (
        change.affected_document_source_anchor
    )
    return {
        "rule_id": change.rule_id,
        "source_ref": change.source_ref,
        "target_statute": change.target_statute,
        "default_effective_date": change.default_effective_date.isoformat(),
        "exception_effective_date": (
            change.exception_effective_date.isoformat()
        ),
        "exception_temporal_qualifier": (
            change.exception_temporal_qualifier.value
        ),
        "target_address_path": change.target_address.path,
        "schedule_clause_text": change.schedule_clause_text,
        "source_locator": change.source_locator,
        "anchor_byte_offset": anchor.byte_offset,
        "anchor_byte_len": anchor.byte_len,
        "anchor_quote_hash": anchor.quote_hash,
        "operative_clause_text": change.operative_clause_text,
        "operative_verb": change.operative_verb.value,
        "operative_verb_text": change.operative_verb_text,
        "operative_source_locator": change.operative_source_locator,
        "operative_anchor_byte_offset": operative_anchor.byte_offset,
        "operative_anchor_byte_len": operative_anchor.byte_len,
        "operative_anchor_quote_hash": operative_anchor.quote_hash,
        "affected_document_href": change.affected_document_href,
        "affected_document_source_locator": (
            change.affected_document_source_locator
        ),
        "affected_document_anchor_byte_offset": (
            affected_document_anchor.byte_offset
        ),
        "affected_document_anchor_byte_len": (
            affected_document_anchor.byte_len
        ),
        "affected_document_anchor_quote_hash": (
            affected_document_anchor.quote_hash
        ),
    }


def _restore_cross_act_commencement_change(
    value: object,
) -> CrossActCommencementChange | None:
    if value is None:
        return None
    if not isinstance(value, Mapping):
        raise EffectiveDateAuthorityProjectionError(
            "cross-act commencement change projection must be a mapping"
        )
    record = cast(Mapping[str, object], value)
    expected_keys = {
        "rule_id",
        "source_ref",
        "target_statute",
        "default_effective_date",
        "exception_effective_date",
        "exception_temporal_qualifier",
        "target_address_path",
        "schedule_clause_text",
        "source_locator",
        "anchor_byte_offset",
        "anchor_byte_len",
        "anchor_quote_hash",
        "operative_clause_text",
        "operative_verb",
        "operative_verb_text",
        "operative_source_locator",
        "operative_anchor_byte_offset",
        "operative_anchor_byte_len",
        "operative_anchor_quote_hash",
        "affected_document_href",
        "affected_document_source_locator",
        "affected_document_anchor_byte_offset",
        "affected_document_anchor_byte_len",
        "affected_document_anchor_quote_hash",
    }
    if set(record.keys()) != expected_keys:
        raise EffectiveDateAuthorityProjectionError(
            "cross-act commencement change has missing or surplus fields"
        )
    raw_path = record["target_address_path"]
    if not isinstance(raw_path, (list, tuple)):
        raise EffectiveDateAuthorityProjectionError(
            "cross-act commencement target path must be a sequence"
        )
    path: list[tuple[str, str]] = []
    for step in raw_path:
        if (
            not isinstance(step, (list, tuple))
            or len(step) != 2
            or type(step[0]) is not str
            or type(step[1]) is not str
            or not step[0]
        ):
            raise EffectiveDateAuthorityProjectionError(
                "cross-act commencement target path has an invalid step"
            )
        path.append((step[0], step[1]))
    source_ref = _required_str(record, "source_ref")
    try:
        return CrossActCommencementChange(
            rule_id=_required_str(record, "rule_id"),
            source_ref=source_ref,
            target_statute=_required_str(record, "target_statute"),
            default_effective_date=dt.date.fromisoformat(
                _required_str(record, "default_effective_date")
            ),
            target_address=LegalAddress(path=tuple(path)),
            exception_effective_date=dt.date.fromisoformat(
                _required_str(record, "exception_effective_date")
            ),
            exception_temporal_qualifier=(
                CommencementTemporalQualifier(
                    _required_str(
                        record,
                        "exception_temporal_qualifier",
                    )
                )
            ),
            schedule_clause_text=_required_str(
                record, "schedule_clause_text"
            ),
            source_locator=_required_str(record, "source_locator"),
            source_anchor=SourceAnchor(
                source_artifact_id=source_ref,
                byte_offset=_required_int(record, "anchor_byte_offset"),
                byte_len=_required_int(record, "anchor_byte_len"),
                quote_hash=_required_str(record, "anchor_quote_hash"),
            ),
            operative_clause_text=_required_str(
                record,
                "operative_clause_text",
            ),
            operative_verb=SourceVerb(
                _required_str(record, "operative_verb")
            ),
            operative_verb_text=_required_str(
                record,
                "operative_verb_text",
            ),
            operative_source_locator=_required_str(
                record,
                "operative_source_locator",
            ),
            operative_source_anchor=SourceAnchor(
                source_artifact_id=source_ref,
                byte_offset=_required_int(
                    record,
                    "operative_anchor_byte_offset",
                ),
                byte_len=_required_int(
                    record,
                    "operative_anchor_byte_len",
                ),
                quote_hash=_required_str(
                    record,
                    "operative_anchor_quote_hash",
                ),
            ),
            affected_document_href=_required_str(
                record,
                "affected_document_href",
            ),
            affected_document_source_locator=_required_str(
                record,
                "affected_document_source_locator",
            ),
            affected_document_source_anchor=SourceAnchor(
                source_artifact_id=source_ref,
                byte_offset=_required_int(
                    record,
                    "affected_document_anchor_byte_offset",
                ),
                byte_len=_required_int(
                    record,
                    "affected_document_anchor_byte_len",
                ),
                quote_hash=_required_str(
                    record,
                    "affected_document_anchor_quote_hash",
                ),
            ),
        )
    except EffectiveDateAuthorityProjectionError:
        raise
    except (TypeError, ValueError) as exc:
        raise EffectiveDateAuthorityProjectionError(
            "cross-act commencement change fields fail carrier validation"
        ) from exc


def _project_cross_act_commencement_residual(
    residual: CrossActCommencementResidual | None,
) -> CrossActCommencementResidualProjection | None:
    if residual is None:
        return None
    return {
        "source_ref": residual.source_ref,
        "reason_code": residual.reason_code,
        "clause_snippet": residual.clause_snippet,
        "source_locator": residual.source_locator,
        "replay_authorized": residual.replay_authorized,
    }


def _restore_cross_act_commencement_residual(
    value: object,
) -> CrossActCommencementResidual | None:
    if value is None:
        return None
    if not isinstance(value, Mapping):
        raise EffectiveDateAuthorityProjectionError(
            "cross-act commencement residual projection must be a mapping"
        )
    record = cast(Mapping[str, object], value)
    if set(record.keys()) != {
        "source_ref",
        "reason_code",
        "clause_snippet",
        "source_locator",
        "replay_authorized",
    }:
        raise EffectiveDateAuthorityProjectionError(
            "cross-act commencement residual has missing or surplus fields"
        )
    if record["replay_authorized"] is not False:
        raise EffectiveDateAuthorityProjectionError(
            "cross-act commencement residual cannot carry replay authority"
        )
    try:
        return CrossActCommencementResidual(
            source_ref=_required_str(record, "source_ref"),
            reason_code=_required_str(record, "reason_code"),
            clause_snippet=_required_str(record, "clause_snippet"),
            source_locator=_required_str(record, "source_locator"),
        )
    except EffectiveDateAuthorityProjectionError:
        raise
    except (TypeError, ValueError) as exc:
        raise EffectiveDateAuthorityProjectionError(
            "cross-act commencement residual fields fail carrier validation"
        ) from exc


def _project_cross_source_commencement_trigger(
    trigger: CrossSourceCommencementTrigger | None,
) -> CrossSourceCommencementTriggerProjection | None:
    if trigger is None:
        return None
    return {
        "rule_id": trigger.rule_id,
        "target_statute_id": trigger.target_statute_id,
        "target_instrument_id": trigger.target_instrument_id,
        "trigger_source_ref": trigger.trigger_source_ref,
        "trigger_source_provision_ref": trigger.trigger_source_provision_ref,
        "clause_text": trigger.clause_text,
        "effective_date": trigger.effective_date.isoformat(),
        "anchor_byte_offset": trigger.source_anchor.byte_offset,
        "anchor_byte_len": trigger.source_anchor.byte_len,
        "anchor_quote_hash": trigger.source_anchor.quote_hash,
    }


def _restore_cross_source_commencement_trigger(
    value: object,
) -> CrossSourceCommencementTrigger | None:
    if value is None:
        return None
    if not isinstance(value, Mapping):
        raise EffectiveDateAuthorityProjectionError(
            "cross-source commencement trigger projection must be a mapping"
        )
    record = cast(Mapping[str, object], value)
    expected_keys = {
        "rule_id",
        "target_statute_id",
        "target_instrument_id",
        "trigger_source_ref",
        "trigger_source_provision_ref",
        "clause_text",
        "effective_date",
        "anchor_byte_offset",
        "anchor_byte_len",
        "anchor_quote_hash",
    }
    if set(record.keys()) != expected_keys:
        raise EffectiveDateAuthorityProjectionError(
            "cross-source commencement trigger has missing or surplus fields"
        )
    try:
        trigger_source_ref = _required_str(record, "trigger_source_ref")
        clause_text = _required_str(record, "clause_text")
        effective_date = dt.date.fromisoformat(
            _required_str(record, "effective_date")
        )
        return CrossSourceCommencementTrigger(
            target_statute_id=_required_str(record, "target_statute_id"),
            target_instrument_id=_required_str(
                record,
                "target_instrument_id",
            ),
            trigger_source_ref=trigger_source_ref,
            trigger_source_provision_ref=_required_str(
                record,
                "trigger_source_provision_ref",
            ),
            clause_text=clause_text,
            effective_date=effective_date,
            source_anchor=SourceAnchor(
                source_artifact_id=trigger_source_ref,
                byte_offset=_required_int(record, "anchor_byte_offset"),
                byte_len=_required_int(record, "anchor_byte_len"),
                quote_hash=_required_str(record, "anchor_quote_hash"),
            ),
            activation_rule=ActivationRule(
                kind="fixed_date",
                effective_date=effective_date.isoformat(),
                raw_text=clause_text,
            ),
            rule_id=_required_str(record, "rule_id"),
        )
    except EffectiveDateAuthorityProjectionError:
        raise
    except (TypeError, ValueError) as exc:
        raise EffectiveDateAuthorityProjectionError(
            "cross-source commencement trigger fields fail carrier validation"
        ) from exc


def _project_same_sentence_whole_act_validity(
    companion: SameSentenceWholeActValidity | None,
) -> SameSentenceWholeActValidityProjection | None:
    if companion is None:
        return None
    parse = companion.validity_parse
    anchor = companion.source_anchor
    if parse.valid_until is None or parse.effective_from is None:
        raise EffectiveDateAuthorityProjectionError(
            "fused whole-act validity projection requires both calendar bounds"
        )
    return {
        "rule_id": companion.rule_id,
        "sentence_text": companion.sentence_text,
        "validity_rule_id": parse.rule_id,
        "bound_kind": parse.bound_kind,
        "valid_until": parse.valid_until.isoformat(),
        "effective_from": parse.effective_from.isoformat(),
        "earlier_termination_possible": parse.earlier_termination_possible,
        "source_artifact_id": anchor.source_artifact_id,
        "anchor_byte_offset": anchor.byte_offset,
        "anchor_byte_len": anchor.byte_len,
        "anchor_quote_hash": anchor.quote_hash,
    }


def _restore_same_sentence_whole_act_validity(
    value: object,
) -> SameSentenceWholeActValidity | None:
    if value is None:
        return None
    if not isinstance(value, Mapping):
        raise EffectiveDateAuthorityProjectionError(
            "fused whole-act validity projection must be a mapping"
        )
    record = cast(Mapping[str, object], value)
    expected_keys = {
        "rule_id",
        "sentence_text",
        "validity_rule_id",
        "bound_kind",
        "valid_until",
        "effective_from",
        "earlier_termination_possible",
        "source_artifact_id",
        "anchor_byte_offset",
        "anchor_byte_len",
        "anchor_quote_hash",
    }
    if set(record.keys()) != expected_keys:
        raise EffectiveDateAuthorityProjectionError(
            "fused whole-act validity has missing or surplus fields"
        )
    try:
        return SameSentenceWholeActValidity(
            sentence_text=_required_str(record, "sentence_text"),
            validity_parse=WholeLawValidityParse(
                valid_until=dt.date.fromisoformat(
                    _required_str(record, "valid_until")
                ),
                rule_id=_required_str(record, "validity_rule_id"),
                bound_kind=cast(
                    Literal["stated_expiry", "upper_cap"],
                    _required_str(record, "bound_kind"),
                ),
                source_phrase_kind=None,
                earlier_termination_possible=bool(
                    record["earlier_termination_possible"]
                ),
                effective_from=dt.date.fromisoformat(
                    _required_str(record, "effective_from")
                ),
            ),
            source_anchor=SourceAnchor(
                source_artifact_id=_required_str(record, "source_artifact_id"),
                byte_offset=_required_int(record, "anchor_byte_offset"),
                byte_len=_required_int(record, "anchor_byte_len"),
                quote_hash=_required_str(record, "anchor_quote_hash"),
            ),
            rule_id=_required_str(record, "rule_id"),
        )
    except EffectiveDateAuthorityProjectionError:
        raise
    except (TypeError, ValueError) as exc:
        raise EffectiveDateAuthorityProjectionError(
            "fused whole-act validity fields fail carrier validation"
        ) from exc


def project_fixed_entry_into_force_qualification(
    qualification: FixedEntryIntoForceQualification | None,
) -> FixedEntryIntoForceQualificationProjection | None:
    """Project the total qualification account into replay-plan lineage."""

    if qualification is None:
        return None
    return {
        "qualification_status": qualification.qualification_status.value,
        "reason_code": qualification.reason_code,
        "clause_snippet": qualification.clause_snippet,
        "authority": project_fixed_entry_into_force_authority(
            qualification.authority
        ),
        "cross_source_commencement_trigger": (
            _project_cross_source_commencement_trigger(
                qualification.cross_source_commencement_trigger
            )
        ),
        "cross_act_commencement_change": (
            _project_cross_act_commencement_change(
                qualification.cross_act_commencement_change
            )
        ),
        "cross_act_commencement_residual": (
            _project_cross_act_commencement_residual(
                qualification.cross_act_commencement_residual
            )
        ),
        "same_sentence_whole_act_validity": (
            _project_same_sentence_whole_act_validity(
                qualification.same_sentence_whole_act_validity
            )
        ),
    }


def restore_fixed_entry_into_force_qualification(
    value: JsonValue,
) -> FixedEntryIntoForceQualification | None:
    """Restore a total qualification account; malformed projections fail loud."""

    if value is None:
        return None
    if not isinstance(value, Mapping):
        raise EffectiveDateAuthorityProjectionError(
            "typed entry-into-force qualification projection must be a mapping"
        )
    record = cast(Mapping[str, object], value)
    if set(record.keys()) != {
        "qualification_status",
        "reason_code",
        "clause_snippet",
        "authority",
        "cross_source_commencement_trigger",
        "cross_act_commencement_change",
        "cross_act_commencement_residual",
        "same_sentence_whole_act_validity",
    }:
        raise EffectiveDateAuthorityProjectionError(
            "typed entry-into-force qualification has missing or surplus fields"
        )
    try:
        qualification_status = FixedEntryIntoForceQualificationStatus(
            _required_str(record, "qualification_status")
        )
        return FixedEntryIntoForceQualification(
            qualification_status=qualification_status,
            reason_code=_required_str(record, "reason_code"),
            clause_snippet=_required_str(record, "clause_snippet"),
            authority=restore_fixed_entry_into_force_authority(
                cast(JsonValue, record["authority"])
            ),
            cross_source_commencement_trigger=(
                _restore_cross_source_commencement_trigger(
                    record["cross_source_commencement_trigger"]
                )
            ),
            cross_act_commencement_change=(
                _restore_cross_act_commencement_change(
                    record["cross_act_commencement_change"]
                )
            ),
            cross_act_commencement_residual=(
                _restore_cross_act_commencement_residual(
                    record["cross_act_commencement_residual"]
                )
            ),
            same_sentence_whole_act_validity=(
                _restore_same_sentence_whole_act_validity(
                    record["same_sentence_whole_act_validity"]
                )
            ),
        )
    except EffectiveDateAuthorityProjectionError:
        raise
    except (TypeError, ValueError) as exc:
        raise EffectiveDateAuthorityProjectionError(
            "typed entry-into-force qualification fields fail carrier validation"
        ) from exc
