import re
from lawvm.core.regex_safety import compile_classifier_regex
from lxml import etree as ET
from dataclasses import dataclass
from typing import Any

from lawvm.core.timeline_addresses import legal_address_identity_token
from lawvm.uk_legislation.effects import UKEffectRecord
from lawvm.uk_legislation.lowering_actions import (
    is_uk_benign_application_overlay_effect_type,
    is_uk_non_textual_modification_effect_type,
    is_uk_territorial_extent_with_modifications_effect_type,
)
from lawvm.uk_legislation.lowering_records import (
    _append_uk_effect_lowering_observation,
    _append_uk_effect_lowering_rejection,
)
from lawvm.uk_legislation.metadata_rewrites import _uk_unsupported_metadata_renumber_rejection
from lawvm.uk_legislation.nlp_parser import parse_fragment_substitution
from lawvm.uk_legislation.source_context import (
    _preview_source_text,
    _source_ancestor_chain,
)
from lawvm.uk_legislation.source_definition_fragments import (
    _looks_like_definition_entry_payload,
)
from lawvm.uk_legislation.source_fragment_context import (
    _source_local_instruction_text_for_carried_payload,
)
from lawvm.uk_legislation.source_parent_payloads import (
    UK_SOURCE_PARENT_WHOLE_SCHEDULE_INSERT_RULE_ID,
    _source_parent_at_end_added_payload,
    _source_parent_substitution_range_payload,
    _source_parent_whole_schedule_insert_payload,
)
from lawvm.uk_legislation.source_text_reclassifications import (
    _empty_effect_type_as_if_words_omitted,
    _empty_effect_type_commencement_source,
    _empty_effect_type_incorporation_of_enactments_source,
    _source_parent_application_modification_context,
)
from lawvm.uk_legislation.source_application_formulas import (
    application_formula_source_evidence,
)
from lawvm.uk_legislation.table_sources import (
    _uk_repeal_schedule_source_text,
    _uk_repeal_table_gateway_text,
)
from lawvm.uk_legislation.target_parser import _split_metadata_provisions
from lawvm.uk_legislation.xml_helpers import _tag, _text_content

_SOURCE_ACTION_INSTRUCTION_RE = re.compile(
    r"(?ix)"
    r"(?P<repeal>"
    r"\b(?:repeal\w*|omit\w*|revoke\w*|remove\w*)\s+(?:the\s+)?"
    r"(?:whole\s+acts?|acts?|sections?|subsections?|sub-?paragraphs?|paragraphs?|"
    r"items?|entr(?:y|ies)|schedules?|parts?|definitions?|words?)\b"
    r"|\b(?:whole\s+acts?|acts?|sections?|subsections?|sub-?paragraphs?|paragraphs?|"
    r"items?|entr(?:y|ies)|schedules?|parts?|definitions?|words?)\b[^.;]{0,140}?"
    r"\b(?:is|are|shall\s+be)\s+(?:repealed|omitted|revoked)\b"
    r")|(?P<replace>"
    r"\bfor\s+(?:the\s+)?(?:whole\s+acts?|acts?|sections?|subsections?|"
    r"sub-?paragraphs?|paragraphs?|items?|entr(?:y|ies)|schedules?|parts?|definitions?|"
    r"words?)\b[^.;]{0,260}?\bsubstitut\w*\b"
    r"|\breplace\w*\s+(?:the\s+)?(?:whole\s+acts?|acts?|sections?|subsections?|"
    r"sub-?paragraphs?|paragraphs?|items?|entr(?:y|ies)|schedules?|parts?|definitions?|words?)\b"
    r"|\b(?:whole\s+acts?|acts?|sections?|subsections?|sub-?paragraphs?|paragraphs?|"
    r"items?|entr(?:y|ies)|schedules?|parts?|definitions?|words?)\b[^.;]{0,140}?"
    r"\b(?:is|are|shall\s+be)\s+replaced\b"
    # A source row may carry a complete named-definition substitution while
    # the feed class is only ``amended``: ``in the definition of “X” etc.,
    # for “Y” there shall be substituted “Z”``.  This bounded production owns
    # only the action family; the canonical definition parser below still
    # proves the term, preimage, replacement, and target refinement.
    r"|\bin\s+(?:the\s+)?(?:definition|entry)\s+of\s+"
    r"[\u201c\"'\u2018][^\u201d\"'\u2019]{1,240}[\u201d\"'\u2019]"
    r"(?:\s+etc\.)?[^.;]{0,180}?\bfor\s+"
    r"[\u201c\"'\u2018][^\u201d\"'\u2019]{1,500}[\u201d\"'\u2019]"
    r"\s+(?:there\s+shall\s+be\s+)?substitut\w*\b"
    r"|\b(?:from|between)\b[^.;]{0,220}?\bto\b[^.;]{0,100}?"
    r"\b(?:substitut\w*|replac\w*)\b"
    r")|(?P<insert>"
    r"\b(?:after|before)\s+(?:the\s+)?(?:whole\s+acts?|acts?|sections?|"
    r"subsections?|sub-?paragraphs?|paragraphs?|items?|entr(?:y|ies)|schedules?|parts?|"
    r"definitions?|words?)\b[^.;]{0,120}?\binsert\w*\b"
    # A UK definition-list production may qualify the placement phrase with
    # its named list (for example, ``at the appropriate place in Schedule 1
    # (list of definitions) insert—``).  This is one bounded source grammar
    # production: the action recognizer owns only ``insert``; the definition
    # payload parser and replay carrier prove the exact target and local
    # alphabetical boundary later.
    r"|\b(?:at|in)\s+(?:(?:an?|the)\s+)?appropriate\s+"
    r"(?:places?|alphabetical\s+position)\b[^.;]{0,180}?\binsert\w*\b"
    r"|\b(?:there\s+)?(?:is|are|shall\s+be)\s+inserted\b"
    # A few CLML rows put the placement phrase after the operative verb:
    # ``insert at the appropriate place—``.  Keep the em-dash (or bounded
    # hyphen) in this production so a contextual mention cannot authorize an
    # insert merely by containing the words ``insert`` and ``appropriate``.
    r"|\binsert\w*\s+(?:at|in)\s+(?:(?:an?|the)\s+)?appropriate\s+"
    r"(?:places?|alphabetical\s+position)\b[^.;]{0,180}?[—–-]"
    r"|\binsert\w*\s+(?:the\s+)?(?:whole\s+acts?|acts?|sections?|subsections?|"
    r"sub-?paragraphs?|paragraphs?|items?|entr(?:y|ies)|schedules?|parts?|definitions?|words?)\b"
    r")"
)

_SOURCE_ACTION_SURFACE_RE = compile_classifier_regex(
    r"\b(?:repeal\w*|omit\w*|revoke\w*|remove\w*|"
    r"substitut\w*|replac\w*|insert\w*)\b",
    flags=re.I,
          classifier_id="uk_legislation.source_action_inference.source_action_surface_re",
          enable_prefilter=True,
)
_SOURCE_ACTION_REPEAL_SURFACE_RE = compile_classifier_regex(
    r"\b(?:repeal\w*|omit\w*|revoke\w*|remove\w*)\b",
    flags=re.I,
          classifier_id="uk_legislation.source_action_inference.source_action_repeal_surface_re",
          enable_prefilter=True,
)
_SOURCE_ACTION_REPLACE_SURFACE_RE = compile_classifier_regex(
    r"\b(?:substitut\w*|replac\w*)\b",
    flags=re.I,
          classifier_id="uk_legislation.source_action_inference.source_action_replace_surface_re",
          enable_prefilter=True,
)
_SOURCE_ACTION_RANGE_SURFACE_RE = compile_classifier_regex(
    r"\b(?:from|between)\b[^.;]{0,320}?\bto\b",
    flags=re.I,
          classifier_id="uk_legislation.source_action_inference.source_action_range_surface_re",
          enable_prefilter=True,
)


@dataclass(frozen=True, slots=True)
class UKSourceActionWitness:
    """One source-language amendment instruction recognized by the parser.

    The witness is deliberately smaller than a replay operation: it records
    only the action family and the bounded source production that proved it.
    Target binding and payload ownership remain downstream typed phases.
    """

    action: str
    production: str
    source_text: str


def parse_uk_source_action_instruction(
    source_text: str,
) -> UKSourceActionWitness | None:
    """Parse one explicit structural action production from source prose.

    This is the sole grammar recognizer for the missing-action lane.  A bare
    verb mention (for example ``does not repeal`` or ``replace ... in
    practice``) is not an instruction and returns ``None``; callers must keep
    that residual visible instead of allowing a substring to authorize replay.
    """
    normalized = " ".join((source_text or "").split()).strip()
    if not normalized:
        return None
    matches = tuple(_SOURCE_ACTION_INSTRUCTION_RE.finditer(normalized))
    action_by_group = {
        "repeal": "repeal",
        "replace": "replace",
        "insert": "insert",
    }
    for group, action in action_by_group.items():
        for match in matches:
            if match.group(group) is None:
                continue
            return UKSourceActionWitness(
                action=action,
                production=f"uk_source_action:{group}",
                source_text=match.group(0)[:400],
            )
    return None


def _surface_action_candidate(source_text: str) -> str | None:
    """Return a routing-only surface candidate, never replay authority."""
    normalized = " ".join((source_text or "").split()).strip()
    if _SOURCE_ACTION_SURFACE_RE.search(normalized) is not None:
        lowered = normalized.lower()
        if _SOURCE_ACTION_REPEAL_SURFACE_RE.search(lowered) is not None:
            return "repeal"
        if _SOURCE_ACTION_REPLACE_SURFACE_RE.search(lowered) is not None:
            return "replace"
        return "insert"
    if _SOURCE_ACTION_RANGE_SURFACE_RE.search(normalized) is not None:
        return "replace"
    return None


def _source_has_repeal_schedule_table(
    *,
    extracted_el: ET._Element | None,
    source_root: ET._Element | None,
    extracted_text: str,
) -> bool:
    """Prove that a surface mention belongs to an extracted repeal table.

    The table-source owner supplies the semantic shape; a title/word mention
    alone is not enough to authorize a structural repeal action.
    """
    roots: tuple[ET._Element | None, ET._Element | None] = (
        extracted_el,
        source_root,
    )
    for root in roots:
        if root is None or not any(_tag(node).lower() == "table" for node in root.iter()):
            continue
        if (
            root is source_root
            and root is not extracted_el
            and not _uk_repeal_table_gateway_text(extracted_text)
        ):
            continue
        root_text = _text_content(root)
        if _uk_repeal_schedule_source_text(extracted_text) or _uk_repeal_schedule_source_text(root_text):
            return True
    return False


def _parse_repeal_schedule_table_action(
    *,
    extracted_el: ET._Element | None,
    source_root: ET._Element | None,
    extracted_text: str,
) -> UKSourceActionWitness | None:
    if not _source_has_repeal_schedule_table(
        extracted_el=extracted_el,
        source_root=source_root,
        extracted_text=extracted_text,
    ):
        return None
    normalized = " ".join((extracted_text or "").split()).strip()
    witness_text = normalized
    if not _uk_repeal_schedule_source_text(witness_text):
        for root in (extracted_el, source_root):
            if root is None:
                continue
            candidate = _text_content(root)
            if _uk_repeal_schedule_source_text(candidate):
                witness_text = " ".join(candidate.split()).strip()
                break
    if not _uk_repeal_schedule_source_text(witness_text):
        return None
    return UKSourceActionWitness(
        action="repeal",
        production="uk_source_action:repeal_schedule_table",
        source_text=witness_text[:400],
    )


@dataclass(frozen=True)
class UKActionInference:
    action: str | None
    blocked: bool = False
    source_parent_substitution_range_payload: dict[str, Any] | None = None
    source_parent_at_end_added_payload: dict[str, Any] | None = None
    source_action_witness: UKSourceActionWitness | None = None


@dataclass(frozen=True, slots=True)
class _UKSourceParentDefinitionActionEvidence:
    """Typed proof that a carried definition payload has a parent action."""

    witness: UKSourceActionWitness
    source_parent_id: str
    source_parent_text: str


def _source_parent_definition_action_evidence(
    *,
    extracted_el: ET._Element | None,
    source_root: ET._Element | None,
    extracted_text: str | None,
) -> _UKSourceParentDefinitionActionEvidence | None:
    """Recover an action from a source parent that owns a definition payload.

    A ``BlockAmendment`` often carries only the quoted definition entry while
    the immediately enclosing paragraph carries ``for the definition ...
    substituted`` or ``insert at the appropriate place``.  The payload shape
    and the explicit definition-scoped parent formula are both required; a
    generic parent verb or a definition-shaped sentence alone is insufficient.
    """
    payload = " ".join((extracted_text or "").split()).strip()
    if (
        extracted_el is None
        or source_root is None
        or not payload
        or not _looks_like_definition_entry_payload(payload, include_includes=True)
    ):
        return None
    ancestors = _source_ancestor_chain(source_root, extracted_el)
    for ancestor_index, ancestor in enumerate(ancestors):
        parent_text = " ".join(
            _source_local_instruction_text_for_carried_payload(ancestor).split()
        ).strip()
        if not parent_text or parent_text == payload:
            continue
        lowered = parent_text.lower()
        if "definition" not in lowered and "defined words" not in lowered:
            continue
        witness = parse_uk_source_action_instruction(parent_text)
        if witness is None or witness.action not in {"insert", "replace"}:
            continue
        if witness.action == "replace":
            if "for the definition of" not in lowered:
                continue
        elif not (
            "appropriate place" in lowered
            or "after the definition of" in lowered
            or "before the definition of" in lowered
        ):
            continue
        source_parent_id = str(ancestor.get("id") or ancestor.get("eId") or "")
        if not source_parent_id:
            source_parent_id = next(
                (
                    str(candidate.get("id") or candidate.get("eId") or "")
                    for candidate in ancestors[ancestor_index + 1 :]
                    if candidate.get("id") or candidate.get("eId")
                ),
                "",
            )
        return _UKSourceParentDefinitionActionEvidence(
            witness=witness,
            source_parent_id=source_parent_id,
            source_parent_text=parent_text,
        )
    return None


def append_no_supported_action_rejection(
    *,
    effect: UKEffectRecord,
    effect_type: str,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> None:
    """Record the terminal missing-action lane after source inference fails."""
    application_formula = None
    if not str(effect_type or "").strip():
        application_formula = application_formula_source_evidence(extracted_text or "")
    if application_formula is not None:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id="uk_effect_application_overlay_no_textual_action_observed",
            family="applicability_scope",
            reason_code="application_formula_no_textual_action",
            reason=(
                "UK source carries a bounded application formula (the named "
                "provisions have effect instead of/in place of, or in relation "
                "to another provision) with no textual amendment action. The "
                "formula changes applicability rather than the affected Act's "
                "printed text, so lowering emits a non-blocking observation "
                "and no replay operation."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "effect_type_normalized": effect_type,
                "source_formula_production": application_formula.production,
                "source_formula_relation": application_formula.relation,
                "source_formula_preview": application_formula.source_text,
            },
        )
        return
    if is_uk_benign_application_overlay_effect_type(effect_type):
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id="uk_effect_application_overlay_no_textual_action_observed",
            family="applicability_scope",
            reason_code="application_overlay_no_textual_action",
            reason=(
                "UK effect is a non-textual application/extent overlay "
                "(applied / modified / excluded / extended / power conferred / "
                "transfer of functions / earlier-affecting-provision housekeeping); "
                "it does not mutate the affected Act's consolidated text, so "
                "lowering correctly produces no replay operation. Recorded as a "
                "non-blocking observation rather than a missing-action rejection."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={"effect_type_normalized": effect_type},
        )
        return
    unsupported_renumber = _uk_unsupported_metadata_renumber_rejection(effect)
    if unsupported_renumber is not None:
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id=unsupported_renumber.rule_id,
            family="lineage_normalization",
            reason_code=unsupported_renumber.reason_code,
            reason=unsupported_renumber.reason,
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "effect_type_normalized": effect_type,
                "source_target": legal_address_identity_token(
                    unsupported_renumber.source_target
                ),
                "destination": legal_address_identity_token(
                    unsupported_renumber.destination
                ),
            },
        )
        return
    _append_uk_effect_lowering_rejection(
        lowering_rejections_out,
        rule_id="uk_effect_lowering_no_supported_action_rejected",
        family="unsupported_or_unresolved_action",
        reason_code="no_supported_action",
        reason=(
            "UK effect lowered to no replay operations because no supported "
            "action could be inferred"
        ),
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        detail={"effect_type_normalized": effect_type},
    )


def _empty_effect_type_application_modification_table_source(text: str) -> bool:
    """Return true for application/modification tables, not amendment tables."""
    normalized = " ".join((text or "").split()).strip().lower()
    if not normalized:
        return False
    return (
        "nature of provision" in normalized
        and "modifications and limitations" in normalized
        and "enactment" in normalized[:300]
    )


def _source_section_target_matches_affected_provision(
    *,
    text: str,
    affected_provisions: str,
) -> bool:
    source_match = re.search(
        r"\bin\s+section\s+(?P<section>[0-9A-Za-z]+)\s*"
        r"\((?P<subsection>[0-9A-Za-z]+)\)",
        text,
        flags=re.I,
    )
    if source_match is None:
        # UK drafting often places the host Act citation between the section
        # and subsection references (``in section 13 of the 1990 Act, in
        # subsection (1)``).  Keep the bridge bounded and require the typed
        # ``in subsection`` marker; a free ``(1)`` elsewhere is not target
        # authority.
        source_match = re.search(
            r"\bin\s+section\s+(?P<section>[0-9A-Za-z]+)\b"
            r"[^.;]{0,120}?\bin\s+subsection\s*"
            r"\((?P<subsection>[0-9A-Za-z]+)\)",
            text,
            flags=re.I,
        )
    affected_match = re.fullmatch(
        r"\s*s\.\s*(?P<section>[0-9A-Za-z]+)\s*"
        r"\((?P<subsection>[0-9A-Za-z]+)\)\s*",
        affected_provisions or "",
        flags=re.I,
    )
    if source_match is None or affected_match is None:
        return False
    return (
        source_match.group("section").lower() == affected_match.group("section").lower()
        and source_match.group("subsection").lower()
        == affected_match.group("subsection").lower()
    )


_EMPTY_TYPE_TEXT_INSERTION_FRAGMENT_RULES = frozenset(
    {
        "uk_effect_after_quoted_anchor_insert_text_patch",
        "uk_effect_at_end_text_insertion_patch",
        "uk_effect_compound_lettered_text_patch_instruction",
    }
)


def _empty_effect_type_text_insertions(
    *,
    text: str,
    affected_provisions: str,
) -> tuple[dict[str, Any], ...]:
    normalized = " ".join((text or "").split()).strip()
    if not normalized:
        return ()
    if re.search(r"\b(?:there\s+is\s+inserted|insert)\b", normalized, flags=re.I) is None:
        return ()
    fragments = tuple(dict(fragment) for fragment in parse_fragment_substitution(normalized))
    if not fragments:
        return ()
    for fragment in fragments:
        rule_id = str(fragment.get("rule_id") or "")
        original = str(fragment.get("original") or "")
        replacement = str(fragment.get("replacement") or "")
        if (
            rule_id not in _EMPTY_TYPE_TEXT_INSERTION_FRAGMENT_RULES
            or not original
            or not replacement
            or replacement == original
        ):
            return ()
    has_at_end_fragment = any(
        str(fragment.get("rule_id") or "") == "uk_effect_at_end_text_insertion_patch"
        for fragment in fragments
    )
    if (len(fragments) > 1 or has_at_end_fragment) and not _source_section_target_matches_affected_provision(
        text=normalized,
        affected_provisions=affected_provisions,
    ):
        return ()
    return fragments


def infer_uk_effect_action_from_source(
    *,
    effect: UKEffectRecord,
    effect_type: str,
    initial_action: str | None,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    source_root: ET._Element | None,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> UKActionInference:
    """Infer a missing UK effect action from source-local evidence.

    This owns only the missing-action inference phase. It may emit blocking
    diagnostics and mark the row blocked, but it does not build replay ops.
    """
    if initial_action or extracted_el is None:
        return UKActionInference(action=initial_action)

    if is_uk_territorial_extent_with_modifications_effect_type(effect_type):
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id="uk_effect_territorial_extent_with_modifications_rejected",
            family="applicability_scope",
            reason_code="territorial_extent_with_modifications_out_of_scope",
            reason=(
                "UK effect extends the affected provision to an external "
                "territory (Isle of Man / Channel Islands / Jersey / Guernsey) "
                "with modifications. This declares a territorially-scoped variant "
                "text, not an amendment of the principal UK consolidation. The "
                "modifying Schedule body carries drafting verbs (omit / insert / "
                "substitute) that operate on the variant extent text, so lowering "
                "must NOT sniff them into a structural repeal/replace of the "
                "affected provision in the principal text. LawVM has no "
                "extent-variant model, so the effect is blocked to the manual "
                "compile frontier (M4 extent-variant axis)."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "effect_type_normalized": effect_type,
                "affected_provisions": effect.affected_provisions,
                "extent_variant_axis": "M4",
            },
        )
        return UKActionInference(action=None, blocked=True)

    if _empty_effect_type_commencement_source(extracted_text or ""):
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id="uk_effect_commencement_source_rejected",
            family="applicability_scope",
            reason_code="commencement_source_out_of_scope",
            reason=(
                "UK effect has no explicit text/tree action and the source "
                "is a commencement instrument; structural replay must not "
                "synthesize a mutation from in-force language."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={"effect_type_normalized": effect_type},
        )
        return UKActionInference(action=None, blocked=True)

    application_modification_context = _source_parent_application_modification_context(
        extracted_el=extracted_el,
        source_root=source_root,
    )
    if application_modification_context:
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id="uk_effect_application_modification_payload_rejected",
            family="applicability_scope",
            reason_code="application_modification_payload_out_of_scope",
            reason=(
                "UK effect has no explicit effect type and the extracted "
                "BlockAmendment payload is governed by a parent "
                "application-modification formula; structural replay must "
                "not treat it as an unconditional current-text amendment."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "parent_context_preview": _preview_source_text(
                    application_modification_context,
                    limit=240,
                ),
            },
        )
        return UKActionInference(action=None, blocked=True)

    if _empty_effect_type_application_modification_table_source(extracted_text or ""):
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id="uk_effect_application_modification_table_rejected",
            family="applicability_scope",
            reason_code="application_modification_table_out_of_scope",
            reason=(
                "UK effect has no explicit text/tree action and the extracted "
                "source is an application/modification table; structural replay "
                "must not infer repeal or replacement from unrelated table cells."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={"effect_type_normalized": effect_type},
        )
        return UKActionInference(action=None, blocked=True)

    if _empty_effect_type_as_if_words_omitted(extracted_text or ""):
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id="uk_effect_empty_type_as_if_words_omitted_rejected",
            family="temporal_recovery",
            reason_code="empty_effect_type_temporary_as_if_word_omission",
            reason=(
                "UK effect has no explicit effect type and the source uses "
                "temporary 'shall have effect as if words were omitted' "
                "language; lowering must not infer a structural repeal of "
                "the broad affected provision."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={"affected_provisions": effect.affected_provisions},
        )
        return UKActionInference(action=None, blocked=True)

    if _empty_effect_type_incorporation_of_enactments_source(extracted_text or ""):
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id="uk_effect_incorporation_of_enactments_source_rejected",
            family="applicability_scope",
            reason_code="incorporation_of_enactments_out_of_scope",
            reason=(
                "UK effect has no explicit text/tree action and the source is "
                "an Order's 'the following provisions ... shall be incorporated "
                "in this Order' enactments-uptake article; structural replay "
                "must not lower it as a mutation of the host provisions (the "
                "Order incorporates them into its own scheme, it does not amend "
                "them, and its 'from ... to the end' exception caveats otherwise "
                "false-match the range-substitution heuristic)."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "effect_type_normalized": effect_type,
                "affected_provisions": effect.affected_provisions,
            },
        )
        return UKActionInference(action=None, blocked=True)

    # A typeless ``shall apply ... as if it were a repeal`` clause is an
    # application relation, not a printed-text repeal.  The canonical formula
    # recognizer owns this production; returning an unblocked empty action lets
    # the terminal lowering lane emit its non-blocking typed observation.  Do
    # this before the action-like surface prefilter, whose word-level ``repeal``
    # candidate would otherwise create a blocking unresolved-action finding.
    if application_formula_source_evidence(extracted_text or "") is not None:
        return UKActionInference(action=None)

    text_insertions = _empty_effect_type_text_insertions(
        text=extracted_text or "",
        affected_provisions=effect.affected_provisions,
    )
    if text_insertions:
        compound = len(text_insertions) > 1
        has_at_end = any(
            str(fragment.get("rule_id") or "") == "uk_effect_at_end_text_insertion_patch"
            for fragment in text_insertions
        )
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=(
                "uk_effect_empty_type_compound_target_local_text_insertions_inferred"
                if compound and has_at_end
                else
                "uk_effect_empty_type_compound_quoted_anchor_word_insertions_inferred"
                if compound
                else "uk_effect_empty_type_quoted_anchor_word_insertion_inferred"
            ),
            family="source_action_inference",
            reason_code=(
                "empty_effect_type_compound_target_local_text_insertions"
                if compound and has_at_end
                else
                "empty_effect_type_compound_quoted_anchor_word_insertions"
                if compound
                else "empty_effect_type_quoted_anchor_word_insertion"
            ),
            reason=(
                "UK effect has no explicit effect type, but the source row "
                "explicitly inserts target-local text fragments; lowering "
                "treats the row as source-owned text rewrite rather than a "
                "structural insertion."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "fragment_count": len(text_insertions),
                "original": str(text_insertions[0].get("original") or ""),
                "replacement": str(
                    text_insertions[0].get("replacement") or ""
                ),
                "fragment_rule_ids": tuple(
                    str(fragment.get("rule_id") or "")
                    for fragment in text_insertions
                ),
            },
        )
        return UKActionInference(action="replace")

    # A carried definition payload may contain no action verb at all: the
    # complete instruction lives in its source parent.  Admit only the typed
    # definition-scoped parent production; generic parent verbs remain on the
    # unresolved/source-payload residual lanes below.
    source_parent_definition_action = _source_parent_definition_action_evidence(
        extracted_el=extracted_el,
        source_root=source_root,
        extracted_text=extracted_text,
    )
    if source_parent_definition_action is not None:
        evidence = source_parent_definition_action
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id="uk_effect_source_parent_definition_action_inferred",
            family="source_action_inference",
            reason_code="definition_payload_parent_action_proved",
            reason=(
                "UK extracted a definition-entry payload without its action verb; "
                "the nearest source parent supplies a complete, definition-scoped "
                f"{evidence.witness.action} formula. Lowering carries that typed "
                "source witness forward instead of treating the payload as a "
                "generic text fragment."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "source_parent_id": evidence.source_parent_id,
                "source_parent_context_preview": _preview_source_text(
                    evidence.source_parent_text,
                    limit=400,
                ),
                "source_action_production": evidence.witness.production,
                "source_action_preview": evidence.witness.source_text,
                "action": evidence.witness.action,
            },
        )
        return UKActionInference(
            action=evidence.witness.action,
            source_action_witness=evidence.witness,
        )

    # §1.11 prefilter — only fires when the substring predicate below WOULD have
    # matched an action-verb in the modifying Schedule body of a non-textual-
    # modification effect type (applied/modified/excluded/restricted/disapplied
    # with parentheses-suffix qualifications). Without this guard, the substring
    # predicate silently surfaces-shadowed the variant-body verbs into a
    # structural repeal/replace/insert of the principal text. The benign overlay
    # lane (no action-verb in text) is left alone: it falls through to the
    # ``append_no_supported_action_rejection`` terminal ``is_uk_benign_application_overlay_effect_type``
    # observation (§1.8 conservation). The verb vocabulary is a closed
    # discriminator (``is_uk_non_textual_modification_effect_type``), not a
    # free-text surface match.
    def _block_non_textual_overlay(action: str) -> UKActionInference | None:
        """If ``effect_type`` is a non-textual modification verb, emit the
        blocking ``uk_effect_applied_by_action_inference_blocked`` finding and
        return the blocked inference carrier. Returns None when the effect type
        is NOT a non-textual modification (caller proceeds with ``action``)."""
        if not is_uk_non_textual_modification_effect_type(effect_type):
            return None
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id="uk_effect_applied_by_action_inference_blocked",
            family="applicability_scope",
            reason_code="non_textual_modification_overlay",
            reason=(
                "UK effect type is a non-textual modification overlay verb "
                "(applied / modified / excluded / restricted / disapplied, with "
                "parentheses-suffix qualifications) and the extracted Schedule "
                "body carries drafting verbs that the substring action-inference "
                "would have surface-shadowed into a structural "
                f"{action} of the principal text. The text describes the variant "
                "body of the overlay, not a principal-text mutation; structural "
                "replay must not infer an action from a free-text surface match."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "effect_type_normalized": effect_type,
                "affected_provisions": effect.affected_provisions,
                "would_have_inferred_action": action,
                "manual_compile_frontier_axis": "M5_overlay",
            },
        )
        return UKActionInference(action=None, blocked=True)

    surface_action = _surface_action_candidate(extracted_text or "")
    if surface_action is not None:
        blocked = _block_non_textual_overlay(surface_action)
        if blocked is not None:
            return blocked
        source_action_witness = parse_uk_source_action_instruction(
            extracted_text or ""
        )
        if source_action_witness is None:
            source_action_witness = _parse_repeal_schedule_table_action(
                extracted_el=extracted_el,
                source_root=source_root,
                extracted_text=extracted_text or "",
            )

        if source_action_witness is None:
            if is_uk_benign_application_overlay_effect_type(effect_type):
                return UKActionInference(action=None)
            _append_uk_effect_lowering_rejection(
                lowering_rejections_out,
                rule_id="uk_effect_source_action_inference_unresolved_rejected",
                family="source_action_inference",
                reason_code="source_action_instruction_unresolved",
                reason=(
                    "UK source text contains an action-like surface token, but "
                    "the canonical source-action recognizer found no complete "
                    "amendment instruction. Replay must not infer an action from "
                    "a contextual mention, negation, or unrelated date range."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "surface_action_candidate": surface_action,
                    "recognizer": "uk_source_action_instruction",
                    "source_text_preview": _preview_source_text(
                        extracted_text or "", limit=320
                    ),
                },
            )
            return UKActionInference(action=None, blocked=True)
        return UKActionInference(
            action=source_action_witness.action,
            source_action_witness=source_action_witness,
        )

    source_parent_whole_schedule_insert = _source_parent_whole_schedule_insert_payload(
        extracted_el=extracted_el,
        source_root=source_root,
        extracted_text=extracted_text,
        target_refs=_split_metadata_provisions(effect.affected_provisions),
    )
    if source_parent_whole_schedule_insert is not None:
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=UK_SOURCE_PARENT_WHOLE_SCHEDULE_INSERT_RULE_ID,
            family="source_action_inference",
            reason_code="empty_effect_type_source_parent_whole_schedule_insert",
            reason=(
                "UK effect has no explicit effect type, but the source parent "
                "formula explicitly inserts a whole Schedule payload; lowering "
                "infers only the source-witnessed insert action."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail=source_parent_whole_schedule_insert,
        )
        return UKActionInference(action="insert")

    source_parent_substitution_range_payload = _source_parent_substitution_range_payload(
        extracted_el=extracted_el,
        source_root=source_root,
        extracted_text=extracted_text,
        target_refs=_split_metadata_provisions(effect.affected_provisions),
    )
    if source_parent_substitution_range_payload is not None:
        return UKActionInference(
            action="replace",
            source_parent_substitution_range_payload=source_parent_substitution_range_payload,
        )

    source_parent_at_end_added_payload = _source_parent_at_end_added_payload(
        extracted_el=extracted_el,
        source_root=source_root,
        extracted_text=extracted_text,
        target_refs=_split_metadata_provisions(effect.affected_provisions),
    )
    if source_parent_at_end_added_payload is not None:
        return UKActionInference(
            action="insert",
            source_parent_at_end_added_payload=source_parent_at_end_added_payload,
        )

    return UKActionInference(action=None)
