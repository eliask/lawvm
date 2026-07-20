"""Source-qualified authority for simple Finland entry-into-force clauses.

This module does not parse a second temporal language.  It structurally selects
one exact ``entryIntoForce/content/p`` source unit, then delegates classification
and date lowering to the existing johtolause meta parser and temporal lowering.
Only the narrow, fully witnessed law-wide fixed-date family is admitted.
"""

from __future__ import annotations

import datetime as dt
import hashlib
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import TypedDict, cast

import lxml.etree as etree

from lawvm.core.semantic_types import MetaClauseKind
from lawvm.core.provenance import SourceAnchor, compute_source_anchor
from lawvm.core.temporal import ActivationKind, ActivationRule
from lawvm.core.promotion_chain_carriers.hashing import JsonValue
from lawvm.finland.johtolause.meta_parse import (
    extract_meta_surface_clauses,
    extract_target_framed_meta_surface_clauses,
)
from lawvm.finland.johtolause.surface_model import (
    MetaClauseScope,
    MetaClauseTemporalShape,
    SurfaceMetaClause,
)
from lawvm.finland.temporal_lowering import (
    activation_rules_from_meta_clauses_with_findings,
)


FI_FIXED_ENTRY_INTO_FORCE_RULE_ID = "fi_entry_into_force_fixed_date_v1"
FI_STATUTE_TEXT_WRAPPER_FIXED_DATE_RULE_ID = (
    "fi_statute_text_wrapper_fixed_entry_into_force_v1"
)
FI_ENACTING_CLAUSE_EMBEDDED_FIXED_DATE_RULE_ID = (
    "fi_enacting_clause_embedded_fixed_date_v1"
)
FI_STATUTE_TEXT_WRAPPER_TARGET_EXCLUSION_RULE_ID = (
    "fi_statute_text_wrapper_target_commencement_excluded_v1"
)
FI_TYPED_ENTRY_INTO_FORCE_STEP = "typed_entry_into_force_clause"
FI_TYPED_ENTRY_INTO_FORCE_UNRESOLVED_STEP = "typed_entry_into_force_unresolved"
_ENTRY_INTO_FORCE_SOURCE_LOCATOR = "hcontainer:name=entryIntoForce/content/p[1]"
_STATUTE_TEXT_WRAPPER_SOURCE_LOCATOR = (
    "hcontainer:name=statuteTextWrapper/content/p[unique-law-wide-fixed-date]"
)
_ENACTING_CLAUSE_EMBEDDED_SOURCE_LOCATOR = (
    "preamble/formula:name=enactingClause/blockContainer/"
    "block:name=substitutions/clause[unique-law-wide-fixed-date]"
)
_AUTHORITY_LOCATOR_BY_RULE_ID = {
    FI_FIXED_ENTRY_INTO_FORCE_RULE_ID: _ENTRY_INTO_FORCE_SOURCE_LOCATOR,
    FI_STATUTE_TEXT_WRAPPER_FIXED_DATE_RULE_ID: (
        _STATUTE_TEXT_WRAPPER_SOURCE_LOCATOR
    ),
    FI_ENACTING_CLAUSE_EMBEDDED_FIXED_DATE_RULE_ID: (
        _ENACTING_CLAUSE_EMBEDDED_SOURCE_LOCATOR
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


class FixedEntryIntoForceQualificationProjection(TypedDict):
    """Typed JSON projection of the total qualification account."""

    qualification_status: str
    reason_code: str
    clause_snippet: str
    authority: FixedEntryIntoForceAuthorityProjection | None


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
}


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


@dataclass(frozen=True, slots=True)
class FixedEntryIntoForceQualification:
    """Total account of the narrow source-authority qualification attempt."""

    qualification_status: FixedEntryIntoForceQualificationStatus
    reason_code: str
    clause_snippet: str = ""
    authority: FixedEntryIntoForceAuthority | None = None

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
        if len(self.clause_snippet) > 400:
            raise ValueError("fixed entry-into-force qualification clause snippet must be bounded")
        if (self.qualification_status is FixedEntryIntoForceQualificationStatus.QUALIFIED) != (
            self.authority is not None
        ):
            raise ValueError("only a qualified result may carry fixed-date authority")
        if (
            self.authority is not None
            and self.clause_snippet != self.authority.clause_text[:400]
        ):
            raise ValueError("qualification clause snippet disagrees with fixed-date authority")


def _qualification(
    qualification_status: FixedEntryIntoForceQualificationStatus,
    reason_code: str,
    *,
    clause_snippet: str = "",
    authority: FixedEntryIntoForceAuthority | None = None,
) -> FixedEntryIntoForceQualification:
    return FixedEntryIntoForceQualification(
        qualification_status=qualification_status,
        reason_code=reason_code,
        clause_snippet=clause_snippet[:400],
        authority=authority,
    )


def _qualify_validated_fixed_clause(
    *,
    clause: SurfaceMetaClause,
    clause_text: str,
    source_ref: str,
    source_bytes: bytes,
    source_locator: str,
    rule_id: str,
    excluded_target_state_commencements: tuple[
        ExcludedTargetStateCommencement, ...
    ] = (),
) -> FixedEntryIntoForceQualification:
    """Lower and byte-bind one parser-validated fixed commencement clause."""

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
            if etree.QName(child).localname == "content"
        )
        for content in contents:
            for paragraph in content:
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
    if len(clauses) != 1:
        return _qualification(
            FixedEntryIntoForceQualificationStatus.UNRESOLVED,
            "fi_enacting_clause_embedded_commencement_shape_ambiguous",
            clause_snippet=snippet,
        )
    clause = clauses[0]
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
            etree.QName(child).localname == "hcontainer"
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
            etree.QName(child).localname == "hcontainer"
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
        if etree.QName(child).localname == "content"
    )
    if len(contents) != 1 or len(wrapper) != 1:
        return _qualification(
            FixedEntryIntoForceQualificationStatus.UNRESOLVED,
            "fi_statute_text_wrapper_commencement_content_ambiguous",
            clause_snippet=snippet,
        )
    content = contents[0]
    if not len(content) or any(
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
        return _qualification(
            FixedEntryIntoForceQualificationStatus.UNRESOLVED,
            "fi_statute_text_wrapper_commencement_units_unaccounted",
            clause_snippet=snippet,
        )
    preambles = tuple(act.findall("./{*}preamble"))
    if len(preambles) > 1:
        return _qualification(
            FixedEntryIntoForceQualificationStatus.UNRESOLVED,
            "fi_statute_text_wrapper_commencement_ambiguous",
            clause_snippet=snippet,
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
        return _qualification(
            FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY,
            "fi_statute_text_wrapper_commencement_legacy_family_deferred",
            clause_snippet=snippet,
        )
    if len(eligible) != 1:
        if _legacy_family_has_conflicting_law_wide_rules(direct_candidates):
            return _qualification(
                FixedEntryIntoForceQualificationStatus.UNRESOLVED,
                "fi_entry_into_force_legacy_family_conflict",
                clause_snippet=snippet,
            )
        return _qualification(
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
            return _qualification(
                FixedEntryIntoForceQualificationStatus.UNRESOLVED,
                "fi_statute_text_wrapper_commencement_ambiguous",
                clause_snippet=(paragraph_text + " | " + snippet)[:400],
            )
        source_anchor = compute_source_anchor(
            source_artifact_id=source_ref,
            raw_bytes=source_bytes,
            clause_text=paragraph_text,
        )
        if source_anchor is None:
            occurrence_count = source_bytes.count(paragraph_text.encode("utf-8"))
            return _qualification(
                FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY,
                (
                    "fi_entry_into_force_anchor_nonunique_legacy_deferred"
                    if occurrence_count > 1
                    else "fi_entry_into_force_anchor_noncontiguous_legacy_deferred"
                ),
                clause_snippet=snippet,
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
            return _qualification(
                FixedEntryIntoForceQualificationStatus.UNRESOLVED,
                "fi_entry_into_force_legacy_family_conflict",
                clause_snippet=clause_text,
            )
        return _qualification(
            FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY,
            "fi_statute_text_wrapper_commencement_legacy_family_deferred",
            clause_snippet=clause_text,
        )
    return _qualify_validated_fixed_clause(
        clause=clause,
        clause_text=clause_text,
        source_ref=source_ref,
        source_bytes=source_bytes,
        source_locator=_STATUTE_TEXT_WRAPPER_SOURCE_LOCATOR,
        rule_id=FI_STATUTE_TEXT_WRAPPER_FIXED_DATE_RULE_ID,
        excluded_target_state_commencements=tuple(excluded_target_state),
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
    act_formula_candidates = _enacting_clause_embedded_commencement_blocks(act)
    if len(act_formula_candidates) != len(broad_formula_candidates):
        return _qualification(
            FixedEntryIntoForceQualificationStatus.UNRESOLVED,
            "fi_enacting_clause_embedded_commencement_outside_act_preamble",
            clause_snippet=broad_snippet,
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
        return _qualification(
            FixedEntryIntoForceQualificationStatus.UNRESOLVED,
            "fi_entry_into_force_explicit_metadata_outside_act_meta",
            clause_snippet=broad_snippet,
        )
    if len(metadata_entries) > 1:
        return _qualification(
            FixedEntryIntoForceQualificationStatus.UNRESOLVED,
            "fi_entry_into_force_explicit_metadata_ambiguous",
            clause_snippet=" | ".join(
                (entry.get("date") or "") for entry in metadata_entries
            ),
        )
    metadata_date: dt.date | None = None
    if metadata_entries:
        metadata_entry = metadata_entries[0]
        metadata_date_text = metadata_entry.get("date") or ""
        try:
            metadata_date = dt.date.fromisoformat(metadata_date_text)
        except ValueError:
            return _qualification(
                FixedEntryIntoForceQualificationStatus.UNRESOLVED,
                "fi_entry_into_force_explicit_metadata_invalid",
                clause_snippet=(
                    metadata_date_text + " | " + broad_snippet
                ).strip(" |")[:400],
            )
    bodies = tuple(act.findall("./{*}body"))
    if not bodies:
        if metadata_date is not None and not (
            broad_containers
            or broad_wrapper_candidates
            or broad_formula_candidates
        ):
            return _qualification(
                FixedEntryIntoForceQualificationStatus.DEFERRED_TO_METADATA,
                "fi_entry_into_force_explicit_metadata_present",
                clause_snippet=metadata_date.isoformat(),
            )
        return _qualification(
            (
                FixedEntryIntoForceQualificationStatus.UNRESOLVED
                if broad_containers
                or broad_wrapper_candidates
                or broad_formula_candidates
                else FixedEntryIntoForceQualificationStatus.ABSENT
            ),
            (
                "fi_entry_into_force_body_absent_with_candidate"
                if broad_containers
                or broad_wrapper_candidates
                or broad_formula_candidates
                else "fi_entry_into_force_body_absent"
            ),
            clause_snippet=broad_snippet,
        )
    if len(bodies) != 1:
        return _qualification(
            FixedEntryIntoForceQualificationStatus.UNRESOLVED,
            "fi_entry_into_force_body_ambiguous",
            clause_snippet=broad_snippet,
        )
    body = bodies[0]
    containers = tuple(
        child
        for child in body
        if (
            etree.QName(child).localname == "hcontainer"
            and child.get("name") == "entryIntoForce"
        )
    )
    if len(containers) != len(broad_containers):
        return _qualification(
            FixedEntryIntoForceQualificationStatus.UNRESOLVED,
            "fi_entry_into_force_container_outside_act_body",
            clause_snippet=broad_snippet,
        )
    if len(containers) > 1:
        return _qualification(
            FixedEntryIntoForceQualificationStatus.UNRESOLVED,
            "fi_entry_into_force_container_ambiguous",
            clause_snippet=" | ".join(
                _bounded_descendant_text(container) for container in containers
            ),
        )
    if containers:
        container = containers[0]
        if len(container) != 1:
            return _qualification(
                FixedEntryIntoForceQualificationStatus.UNRESOLVED,
                "fi_entry_into_force_container_units_unaccounted",
                clause_snippet=_bounded_descendant_text(container),
            )
        direct_contents = tuple(
            child
            for child in container
            if etree.QName(child).localname == "content"
        )
        if len(direct_contents) != 1:
            return _qualification(
                FixedEntryIntoForceQualificationStatus.UNRESOLVED,
                "fi_entry_into_force_content_ambiguous",
                clause_snippet=_bounded_descendant_text(container),
            )
        if any(
            etree.QName(child).localname not in {"p", "table"}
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
            return _qualification(
                FixedEntryIntoForceQualificationStatus.UNRESOLVED,
                "fi_entry_into_force_container_units_unaccounted",
                clause_snippet=_bounded_descendant_text(container),
            )
    wrappers = tuple(
        child
        for child in body
        if (
            etree.QName(child).localname == "hcontainer"
            and child.get("name") == "statuteTextWrapper"
        )
    )
    if broad_wrapper_candidates:
        if len(wrappers) != len(broad_wrappers):
            return _qualification(
                FixedEntryIntoForceQualificationStatus.UNRESOLVED,
                "fi_statute_text_wrapper_commencement_outside_act_body",
                clause_snippet=broad_snippet,
            )
        if len(wrappers) != 1:
            return _qualification(
                FixedEntryIntoForceQualificationStatus.UNRESOLVED,
                "fi_statute_text_wrapper_commencement_container_ambiguous",
                clause_snippet=broad_snippet,
            )
        wrapper_contents = tuple(
            child
            for child in wrappers[0]
            if etree.QName(child).localname == "content"
        )
        if len(wrapper_contents) != 1 or len(wrappers[0]) != 1:
            return _qualification(
                FixedEntryIntoForceQualificationStatus.UNRESOLVED,
                "fi_statute_text_wrapper_commencement_content_ambiguous",
                clause_snippet=broad_snippet,
            )
        if any(
            etree.QName(child).localname not in {"p", "table"}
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
            return _qualification(
                FixedEntryIntoForceQualificationStatus.UNRESOLVED,
                "fi_statute_text_wrapper_commencement_units_unaccounted",
                clause_snippet=broad_snippet,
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
        return _qualification(
            FixedEntryIntoForceQualificationStatus.UNRESOLVED,
            "fi_enacting_clause_embedded_commencement_cross_layout_conflict",
            clause_snippet=broad_snippet,
        )
    cross_layout_exclusions: tuple[ExcludedTargetStateCommencement, ...] = ()
    if containers and broad_wrapper_candidates:
        if not source_ref or source_bytes is None:
            return _qualification(
                FixedEntryIntoForceQualificationStatus.UNRESOLVED,
                "fi_entry_into_force_source_unavailable_with_candidate",
                clause_snippet=broad_snippet,
            )
        wrapper_accounting = _account_wrapper_target_state(
            act=act,
            body=body,
            broad_candidates=broad_wrapper_candidates,
            source_ref=source_ref,
            source_bytes=source_bytes,
        )
        if not wrapper_accounting.accepted:
            return _qualification(
                _QUALIFICATION_REASON_STATUS[wrapper_accounting.reason_code],
                wrapper_accounting.reason_code,
                clause_snippet=wrapper_accounting.clause_snippet,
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
            return _qualification(
                FixedEntryIntoForceQualificationStatus.UNRESOLVED,
                "fi_entry_into_force_explicit_metadata_prose_conflict",
                clause_snippet=broad_snippet,
            )
        return _qualification(
            FixedEntryIntoForceQualificationStatus.DEFERRED_TO_METADATA,
            "fi_entry_into_force_explicit_metadata_present",
            clause_snippet=(metadata_date.isoformat() + " | " + broad_snippet)[:400],
        )
    if not source_ref or source_bytes is None:
        return _qualification(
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
    if len(paragraphs) != 1 or len(contents[0]) != 1:
        if _legacy_family_has_conflicting_law_wide_rules(paragraphs):
            return _qualification(
                FixedEntryIntoForceQualificationStatus.UNRESOLVED,
                "fi_entry_into_force_legacy_family_conflict",
                clause_snippet=_bounded_descendant_text(container),
            )
        return _qualification(
            FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY,
            "fi_entry_into_force_multi_paragraph_legacy_family_deferred",
            clause_snippet=_bounded_descendant_text(container),
        )

    text_parts = tuple(paragraphs[0].itertext())
    if any(type(part) is not str for part in text_parts):
        raise TypeError("entry-into-force paragraph text must contain exact strings")
    clause_text = "".join(cast(tuple[str, ...], text_parts)).strip()
    clauses = extract_meta_surface_clauses(clause_text)
    if len(clauses) != 1:
        if _legacy_family_has_conflicting_law_wide_rules(paragraphs):
            return _qualification(
                FixedEntryIntoForceQualificationStatus.UNRESOLVED,
                "fi_entry_into_force_legacy_family_conflict",
                clause_snippet=clause_text,
            )
        return _qualification(
            FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY,
            "fi_entry_into_force_unrecognized_clause_legacy_family_deferred",
            clause_snippet=clause_text,
        )
    clause = clauses[0]
    if (
        clause.kind is not MetaClauseKind.COMMENCEMENT
        or clause.scope is not MetaClauseScope.LAW_WIDE
        or clause.witness is None
        or clause.text != clause_text
        or clause.temporal_shape is not MetaClauseTemporalShape.SIMPLE_FIXED_DATE
    ):
        if _legacy_family_has_conflicting_law_wide_rules(paragraphs):
            return _qualification(
                FixedEntryIntoForceQualificationStatus.UNRESOLVED,
                "fi_entry_into_force_legacy_family_conflict",
                clause_snippet=clause_text,
            )
        return _qualification(
            FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY,
            "fi_entry_into_force_compound_clause_legacy_family_deferred",
            clause_snippet=clause_text,
        )

    return _qualify_validated_fixed_clause(
        clause=clause,
        clause_text=clause_text,
        source_ref=source_ref,
        source_bytes=source_bytes,
        source_locator=_ENTRY_INTO_FORCE_SOURCE_LOCATOR,
        rule_id=FI_FIXED_ENTRY_INTO_FORCE_RULE_ID,
        excluded_target_state_commencements=cross_layout_exclusions,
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
        )
    except EffectiveDateAuthorityProjectionError:
        raise
    except (TypeError, ValueError) as exc:
        raise EffectiveDateAuthorityProjectionError(
            "typed effective-date authority fields fail carrier validation"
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
        )
    except EffectiveDateAuthorityProjectionError:
        raise
    except (TypeError, ValueError) as exc:
        raise EffectiveDateAuthorityProjectionError(
            "typed entry-into-force qualification fields fail carrier validation"
        ) from exc
