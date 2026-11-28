"""Table-specific special lowering for UK effects."""

from collections.abc import Mapping
from dataclasses import dataclass, replace as dc_replace
import json
from lxml import etree as ET
from typing import Any

from lawvm.core.ir import IRNode, LegalAddress, LegalOperation, OperationSource, TextPatchSpec, TextSelector
from lawvm.core.semantic_types import IRNodeKind, StructuralAction, TextPatchKindEnum
from lawvm.core.timeline_addresses import legal_address_identity_token
from lawvm.uk_legislation.addressing import _addr_leaf_kind
from lawvm.uk_legislation.effects import UKEffectRecord
from lawvm.uk_legislation.lowering_records import (
    _append_uk_effect_lowering_observation,
    _append_uk_effect_lowering_rejection,
)
from lawvm.uk_legislation.provenance_notes import (
    NOTE_TABLE_CELL_CHILD_LIST_INSERT_SELECTOR as _NOTE_TABLE_CELL_CHILD_LIST_INSERT_SELECTOR,
    NOTE_TABLE_CELL_SELECTOR as _NOTE_TABLE_CELL_SELECTOR,
    NOTE_TABLE_COLUMN_INSERT_SELECTOR as _NOTE_TABLE_COLUMN_INSERT_SELECTOR,
    NOTE_TABLE_ROW_INSERT_SELECTOR as _NOTE_TABLE_ROW_INSERT_SELECTOR,
    NOTE_TABLE_ROW_REPLACE_SELECTOR as _NOTE_TABLE_ROW_REPLACE_SELECTOR,
)
from lawvm.uk_legislation.source_table_entry_paragraph import (
    _source_carried_table_entry_paragraph_substitution,
)
from lawvm.uk_legislation.source_table_geometry import (
    uk_source_table_geometry_issues,
)
from lawvm.uk_legislation.source_parent_payloads import (
    SOURCE_PARENT_TABLE_ENTRY_INSERT_RE as _SOURCE_PARENT_TABLE_ENTRY_INSERT_RE,
    SOURCE_PARENT_TABLE_FIRST_SECOND_COLUMNS_INSERT_RE as _SOURCE_PARENT_TABLE_FIRST_SECOND_COLUMNS_INSERT_RE,
    _source_parent_instruction_with_payload,
    _source_parent_prefix_with_child_text,
)
from lawvm.uk_legislation.table_selectors import (
    UK_EMBEDDED_TABLE_STRUCTURAL_INSERTION_RULE_ID as _UK_EMBEDDED_TABLE_STRUCTURAL_INSERTION_RULE_ID,
    UK_EMBEDDED_TABLE_STRUCTURAL_SUBSTITUTION_RULE_ID as _UK_EMBEDDED_TABLE_STRUCTURAL_SUBSTITUTION_RULE_ID,
    UK_TABLE_COLUMN_INSERT_RULE_ID as _UK_TABLE_COLUMN_INSERT_RULE_ID,
    UK_TABLE_DEICTIC_SUBSECTION_INSERT_RULE_ID as _UK_TABLE_DEICTIC_SUBSECTION_INSERT_RULE_ID,
    UK_TABLE_COLUMN_ENTRY_OMISSION_TEXT_RULE_ID as _UK_TABLE_COLUMN_ENTRY_OMISSION_TEXT_RULE_ID,
    UK_TABLE_ENTRY_INLINE_TEXT_RULE_ID as _UK_TABLE_ENTRY_INLINE_TEXT_RULE_ID,
    UK_TABLE_ENTRY_INSTRUCTION_REJECTED_RULE_ID as _UK_TABLE_ENTRY_INSTRUCTION_REJECTED_RULE_ID,
    UK_TABLE_ENTRY_ROW_INSERT_RULE_ID as _UK_TABLE_ENTRY_ROW_INSERT_RULE_ID,
    UK_TABLE_ENTRY_ROW_REPLACE_RULE_ID as _UK_TABLE_ENTRY_ROW_REPLACE_RULE_ID,
    UK_TABLE_ENTRY_ROW_REPLACE_COLUMN_PRESERVATION_RULE_ID as _UK_TABLE_ENTRY_ROW_REPLACE_COLUMN_PRESERVATION_RULE_ID,
    UK_TABLE_ENTRY_GROUP_SOURCE_COLUMN_RULE_ID as _UK_TABLE_ENTRY_GROUP_SOURCE_COLUMN_RULE_ID,
    UK_TABLE_ENTRY_ROW_THIS_ACT_ALIAS_RULE_ID as _UK_TABLE_ENTRY_ROW_THIS_ACT_ALIAS_RULE_ID,
    UK_TABLE_DIRECT_PAYLOAD_CARRIER_RULE_ID as _UK_TABLE_DIRECT_PAYLOAD_CARRIER_RULE_ID,
    UK_TABLE_SOURCE_PARENT_CONTEXT_RULE_ID as _UK_TABLE_SOURCE_PARENT_CONTEXT_RULE_ID,
    UK_TABLE_SOURCE_PARENT_CONTEXT_BOUNDARY_RULE_ID as _UK_TABLE_SOURCE_PARENT_CONTEXT_BOUNDARY_RULE_ID,
    UK_TABLE_TYPED_TARGET_TABLE_CARRIER_RULE_ID as _UK_TABLE_TYPED_TARGET_TABLE_CARRIER_RULE_ID,
    UK_TABLE_TYPED_TARGET_ENTRY_GROUP_RELATING_ROW_RULE_ID as _UK_TABLE_TYPED_TARGET_ENTRY_GROUP_RELATING_ROW_RULE_ID,
    _uk_broad_table_entry_instruction,
    _uk_column_entry_list_row_payload,
    _uk_embedded_table_payload_structural_insertion,
    _uk_embedded_table_payload_structural_substitution,
    _uk_parent_target_before_table_marker,
    _uk_schedule_list_entry_table_payload,
    _uk_single_logical_table_entry_group_payload,
    _uk_single_table_column_payload,
    _uk_single_table_row_payload,
    _uk_table_column_entry_omission_text_patch_claim,
    _uk_table_column_insert_selector,
    _uk_table_column_text_patch_selector,
    _uk_table_entry_inline_text_selector,
    _uk_table_entry_row_insert_selector,
    _uk_table_entry_row_replace_selector,
    _uk_source_parent_table_entry_following_replacement_context,
    _uk_source_parent_table_entry_following_replacement_payload,
    bind_uk_table_cell_selector_source_witness,
    bind_uk_table_source_live_column_recovery,
    bind_uk_table_row_selector_source_witness,
    source_table_context_boundary_detail,
    source_names_explicit_table_carrier_provision,
)
from lawvm.uk_legislation.table_sources import (
    _UK_FLAT_REPEAL_SCHEDULE_QUOTED_WORDS_TEXT_REPEAL_RULE_ID,
    _UK_REPEAL_TABLE_COLUMN_ENTRY_TEXT_REPEAL_RULE_ID,
    _UK_REPEAL_TABLE_GROUPED_COLUMN_ENTRY_TEXT_REPEAL_RULE_ID,
    _UK_REPEAL_TABLE_SOURCE_ENTRY_TEXT_REPEAL_RULE_ID,
    _UK_REPEAL_TABLE_DEFINITION_CHILD_TEXT_REPEAL_RULE_ID,
    _UK_REPEAL_TABLE_DEFINITION_ENTRY_TEXT_REPEAL_RULE_ID,
    _UK_REPEAL_TABLE_PARENT_CHILD_TEXT_REPEAL_SPLIT_RULE_ID,
    _UK_REPEAL_TABLE_QUOTED_WORDS_TEXT_REPEAL_RULE_ID,
    _UK_REPEAL_TABLE_REFERENCE_TEXT_REPEAL_RULE_ID,
    _UK_REPEAL_TABLE_SENTENCE_TEXT_REPEAL_RULE_ID,
    _uk_table_driven_repeal_table_parent_child_text_repeal_split,
    _uk_table_driven_repeal_table_quoted_words_text_repeal,
    _uk_table_driven_repeal_table_structural_repeal,
    _uk_unmapped_affected_class_detail,
)
from lawvm.uk_legislation.witness_builders import (
    _uk_target_expansion_witness,
    _uk_temporal_group_id,
    _uk_text_rewrite_spec,
)
from lawvm.uk_legislation.witness_sidecars import (
    _payload_with_rewrite_witness,
    _uk_lowered_op_provenance_tags,
)
from lawvm.uk_legislation.witnesses import (
    UKEffectWitness,
    UKLoweredOperationWitness,
    UKProvisionExtractionWitness,
)
from lawvm.uk_legislation.xml_helpers import _tag

UK_EFFECT_BROAD_CONTAINER_REPEAL_TABLE_FEED_DESCENDANT_REPEAL = (
    "uk_effect_broad_container_repeal_table_feed_descendant_repeal"
)

_REPEAL_TABLE_EFFECT_TYPE_MARKERS = (
    "repeal",
    "revok",
    "omit",
    "omitted",
    "delete",
    "deleted",
    "cease",
)
_NON_REPEAL_TABLE_EFFECT_TYPE_MARKERS = (
    "insert",
    "substitut",
    "add",
    "modif",
    "appl",
    "extend",
    "restrict",
    "exclud",
)

# This is a routing prefilter only (§1.11): the canonical row selector below
# still owns every table-row admission, rejection, and source witness. Most
# word-level insertions have no table/entry/column/row construction marker and
# cannot enter this lane; preserve the structural amendment carrier as an
# admissible route because a typed payload may carry the table grammar outside
# the child text. The prefilter must never be used as replay authority.
_TABLE_ROW_INSERT_PREFILTER_MARKERS = (
    "table",
    "entry",
    "column",
    "row",
    "each",
    "following",
)


def _uk_table_row_insert_surface_prefilter(
    *,
    target_ref: str,
    target: LegalAddress,
    extracted_text: str | None,
    source_text: str | None,
    extracted_el: ET._Element | None,
) -> bool:
    """Route plausible table-row shapes to the canonical selector only.

    This guard is deliberately conservative and non-authorizing. It admits
    any target/source surface carrying a table-row construction marker and any
    typed Block/InlineAmendment carrier, then leaves the existing selector to
    prove the exact action, target, payload, and geometry. A false result may
    only skip this optional probe; it does not emit or discard an operation.
    """
    surface = " ".join(
        (
            str(target_ref or ""),
            str(target or ""),
            str(extracted_text or ""),
            str(source_text or ""),
        )
    ).casefold()
    if any(marker in surface for marker in _TABLE_ROW_INSERT_PREFILTER_MARKERS):
        return True
    return extracted_el is not None and _tag(extracted_el) in {
        "BlockAmendment",
        "InlineAmendment",
    }


UK_TABLE_NOTE_AFTER_FINAL_PARAGRAPH_INSERT_RULE_ID = (
    "uk_effect_table_note_after_final_paragraph_insert"
)

# This is a fixed source-language construction, not a target authorizer.  The
# structural checks below (one InlineAmendment and the exact source sentence)
# own the admission.  Parse the short instruction prefix and quote boundary
# without a long-text wildcard; the inline payload remains the typed witness.
_TABLE_NOTE_AFTER_FINAL_PARAGRAPH_PREFIX = (
    "after the paragraph at the end of the table insert"
)
_TABLE_NOTE_DASHES = frozenset({"—", "–", "-"})
_TABLE_NOTE_OPEN_QUOTES = frozenset({'"', "“", "‘", "'"})
_TABLE_NOTE_CLOSE_QUOTES = frozenset({'"', "”", "’", "'"})


def _table_note_after_final_paragraph_payload(
    extracted_text: str | None,
) -> str | None:
    """Return the quoted payload for the exact table-note instruction shell."""
    text = " ".join(str(extracted_text or "").split()).strip()
    if not text:
        return None
    folded = text.casefold()
    prefix = _TABLE_NOTE_AFTER_FINAL_PARAGRAPH_PREFIX
    if not folded.startswith(prefix):
        parts = folded.split(" ", 1)
        if len(parts) != 2 or not parts[0].isalnum() or not parts[1].startswith(prefix):
            return None
        prefix_start = len(parts[0]) + 1
    else:
        prefix_start = 0
    remainder = text[prefix_start + len(prefix) :].lstrip()
    if not remainder or remainder[0] not in _TABLE_NOTE_DASHES:
        return None
    remainder = remainder[1:].lstrip()
    if len(remainder) < 2:
        return None
    if remainder[0] not in _TABLE_NOTE_OPEN_QUOTES or remainder[-1] not in _TABLE_NOTE_CLOSE_QUOTES:
        return None
    payload = remainder[1:-1].strip()
    return payload if 0 < len(payload) <= 4000 else None


def _is_repeal_table_effect_type_candidate(effect_type: str | None) -> bool:
    """Return whether repeal-table lowering is semantically eligible.

    Repeal-table lowering is a source-table elaboration lane for repeal,
    omission, deletion, revocation, and cease-to-have-effect instructions.
    Blank or unknown feed types remain admissible because UK source tables can
    carry the operative repeal semantics when metadata is under-specific. Known
    insert/substitute/add/modify/apply families are excluded so this lane cannot
    become a fallback target finder for non-repeal effects.
    """
    normalized = str(effect_type or "").strip().lower()
    if not normalized:
        return True
    if any(marker in normalized for marker in _REPEAL_TABLE_EFFECT_TYPE_MARKERS):
        return True
    if any(marker in normalized for marker in _NON_REPEAL_TABLE_EFFECT_TYPE_MARKERS):
        return False
    return True


def _uk_target_is_descendant_of_broad_container(
    target: LegalAddress,
    broad_container_target: LegalAddress,
) -> bool:
    """Return True when *target* is the typed broad container or its descendant.

    Repeal-table source sometimes names only the container (``In Schedule 7—``)
    while the feed row carries the exact descendant.  This predicate lets us
    accept the feed target as the source-authorized structural repeal when the
    container has already been source-matched.  ``LegalAddress.has_prefix`` is
    intentional here: a rendered address omits sparse ordinals and cannot
    distinguish duplicate source occurrences.
    """
    return target.has_prefix(broad_container_target)


@dataclass(frozen=True)
class UKTableLoweringResult:
    handled: bool
    op: LegalOperation | None = None


@dataclass(frozen=True)
class UKTableBatchLoweringResult:
    handled: bool
    ops: tuple[LegalOperation, ...] = ()


@dataclass(frozen=True)
class UKTableCellContext:
    handled: bool
    target: LegalAddress
    table_cell_selector: dict[str, Any] | None = None
    selector_rule_id: str = ""
    source_carried_table_entry_paragraph_substitution: dict[str, Any] | None = None


_UK_TABLE_CELL_CHILD_LIST_INSERT_RULE_ID = "uk_effect_table_cell_child_list_insert"
_UK_TABLE_CELL_CHILD_LIST_INSERT_PAYLOAD_SHAPE_RULE_ID = (
    "uk_effect_table_cell_child_list_insert_payload_shape_rejected"
)

# Selector dictionaries are a local parser carrier, but their numeric fields
# cross into payload construction and therefore must be validated before any
# ``int(...)`` conversion.  A malformed witness is a blocking lowering
# residual, not an exception or a zero-column fallback.
_UK_TABLE_SELECTOR_NUMERIC_WITNESS_RULE_ID = (
    "uk_effect_table_entry_row_selector_numeric_witness_rejected"
)
_UK_SOURCE_TABLE_GEOMETRY_RULE_ID = "uk_effect_malformed_table_geometry"


def _uk_positive_table_selector_index(raw: Any) -> int | None:
    """Return a positive selector index, or ``None`` for a malformed witness."""
    if isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        value = raw
    elif isinstance(raw, str):
        text = raw.strip()
        if not text:
            return None
        try:
            value = int(text)
        except ValueError:
            return None
    else:
        return None
    return value if value >= 1 else None


def _uk_require_typed_positive_selector_index(raw: object, *, field: str) -> int:
    """Consume one selector index after the lowering boundary normalized it.

    The source selector validator accepts legacy digit strings and returns an
    integer carrier before payload construction.  Re-coercing here would let a
    direct or future bypass silently smuggle a boolean, float, or arbitrary
    string into the payload.  Keep this post-waist handoff exact and fail loud.
    """
    if type(raw) is not int or raw < 1:
        raise ValueError(
            f"{field} must be a positive typed integer after selector validation"
        )
    return raw


def _uk_require_typed_positive_selector_indices(
    raw: object,
    *,
    field: str,
) -> tuple[int, ...]:
    """Consume a non-empty normalized selector-index collection."""
    if not isinstance(raw, (list, tuple)) or not raw:
        raise ValueError(
            f"{field} must be a non-empty typed integer collection after selector validation"
        )
    return tuple(
        _uk_require_typed_positive_selector_index(index, field=field)
        for index in raw
    )


def _uk_table_selector_raw_detail(raw: Any) -> str:
    """Bound a malformed selector witness for the evidence ledger."""
    return str(raw)[:400]


def _reject_table_selector_numeric_witness(
    *,
    effect: UKEffectRecord,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    selector: dict[str, Any],
    field: str,
    raw: Any,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> UKTableLoweringResult:
    """Own malformed row-selector geometry before payload construction."""
    _append_uk_effect_lowering_rejection(
        lowering_rejections_out,
        rule_id=_UK_TABLE_SELECTOR_NUMERIC_WITNESS_RULE_ID,
        family="source_table_elaboration",
        reason_code="invalid_table_selector_numeric_witness",
        reason=(
            "UK table-row lowering received a malformed numeric selector "
            "witness; the source-owned row operation is blocked instead of "
            "coercing the value or constructing an unsafe payload."
        ),
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        detail={
            "selector_numeric_field": field,
            "selector_numeric_witness_raw": _uk_table_selector_raw_detail(raw),
            "selector_mode": str(selector.get("selector_mode") or ""),
            "source_payload_mode": str(selector.get("source_payload_mode") or ""),
            "source_payload_shape": str(selector.get("source_payload_shape") or ""),
        },
    )
    return UKTableLoweringResult(handled=True)


def _reject_malformed_source_table_geometry(
    *,
    effect: UKEffectRecord,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    selector: dict[str, Any],
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> bool:
    """Block table lowering before malformed source geometry becomes payload.

    Source table helpers historically treated malformed span attributes as
    unit spans while building a selector or payload.  A source-owned table
    operation must retain that witness and stop at the lowering waist; replay
    remains the second, independent guard for malformed geometry already
    present in an IR operation.
    """

    issues = uk_source_table_geometry_issues(extracted_el)
    if not issues:
        return False
    _append_uk_effect_lowering_rejection(
        lowering_rejections_out,
        rule_id=_UK_SOURCE_TABLE_GEOMETRY_RULE_ID,
        family="source_table_elaboration",
        reason_code="malformed_table_geometry_attribute",
        reason=(
            "UK source table carries an explicit malformed rowspan, morerows, "
            "or colspan attribute; lowering blocks instead of coercing it to "
            "a unit span or constructing a misleading table payload."
        ),
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        detail={
            "geometry_scope": "source_payload",
            "geometry_issue_count": len(issues),
            "geometry_witnesses": [issue.to_detail() for issue in issues[:8]],
            "selector_rule_id": str(selector.get("rule_id") or ""),
            "selector_mode": str(selector.get("selector_mode") or ""),
            "source_payload_mode": str(selector.get("source_payload_mode") or ""),
        },
    )
    return True


def try_lower_table_note_after_final_paragraph_insert(
    *,
    effect: UKEffectRecord,
    action: str,
    t_str: str,
    target: LegalAddress,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    sequence: int,
    effect_witness: UKEffectWitness,
    extraction_witness: UKProvisionExtractionWitness,
    original_targets_str: list[str],
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> UKTableLoweringResult:
    """Lower the bounded ``after the paragraph at the end of the Table`` form.

    This source construction inserts a prose note *after* the table, rather
    than a row *inside* it.  The source carries one quoted ``InlineAmendment``
    and therefore owns a direct paragraph payload.  Replay performs the
    source-authorized table uniqueness/finality check against the affected
    provision before inserting the sibling.
    """
    if action != "insert" or extracted_el is None or not extracted_text:
        return UKTableLoweringResult(handled=False)
    # A BlockAmendment is a row/list/table carrier and belongs to the row
    # family.  Do not reinterpret it as a prose note merely because its text
    # happens to contain the same words.
    if any(_tag(node) == "BlockAmendment" for node in extracted_el.iter()):
        return UKTableLoweringResult(handled=False)
    inline_amendments = [
        node for node in extracted_el.iter() if _tag(node) == "InlineAmendment"
    ]
    if len(inline_amendments) != 1:
        return UKTableLoweringResult(handled=False)
    captured_text = _table_note_after_final_paragraph_payload(extracted_text)
    if captured_text is None:
        return UKTableLoweringResult(handled=False)
    inline_text = " ".join(
        str(part) for part in inline_amendments[0].itertext()
    )
    inline_text = " ".join(inline_text.split())
    if len(inline_text) < 2 or inline_text[0] not in "\"“‘'" or inline_text[-1] not in "\"”’'":
        return UKTableLoweringResult(handled=False)
    payload_text = inline_text[1:-1].strip()
    if not payload_text or payload_text != captured_text:
        return UKTableLoweringResult(handled=False)
    if _addr_leaf_kind(target) not in {
        "section",
        "subsection",
        "paragraph",
        "schedule",
        "part",
        "chapter",
    }:
        return UKTableLoweringResult(handled=False)

    selector = {
        "rule_id": UK_TABLE_NOTE_AFTER_FINAL_PARAGRAPH_INSERT_RULE_ID,
        "selector_mode": "table_note_after_final_paragraph",
        "source_anchor": "paragraph_at_table_end",
        "target_ref": t_str,
        "original_target": legal_address_identity_token(target),
        "inserted_text": payload_text,
    }
    _append_uk_effect_lowering_observation(
        lowering_rejections_out,
        rule_id=UK_TABLE_NOTE_AFTER_FINAL_PARAGRAPH_INSERT_RULE_ID,
        family="source_table_elaboration",
        reason_code="source_table_note_after_final_paragraph",
        reason=(
            "UK source text explicitly inserts one quoted prose note after "
            "the paragraph at the end of a named table; lowering emits a "
            "paragraph payload and replay must require one final table in the "
            "affected provision before inserting its sibling."
        ),
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        detail=selector,
    )
    payload_node = IRNode(
        kind=IRNodeKind.PARAGRAPH,
        label=None,
        text=payload_text,
        attrs={
            "source_rule_id": UK_TABLE_NOTE_AFTER_FINAL_PARAGRAPH_INSERT_RULE_ID,
            "selector_mode": "table_note_after_final_paragraph",
            "source_anchor": "paragraph_at_table_end",
        },
        children=(),
    )
    return UKTableLoweringResult(
        handled=True,
        op=_build_table_payload_op(
            effect=effect,
            sequence=sequence,
            target=target,
            payload=payload_node,
            effect_witness=effect_witness,
            extraction_witness=extraction_witness,
            original_targets_str=original_targets_str,
            t_str=t_str,
            provenance_note=(
                "uk_table_note_after_final_paragraph_selector:"
                f"{json.dumps(selector, ensure_ascii=False)}"
            ),
            witness_rule_id=UK_TABLE_NOTE_AFTER_FINAL_PARAGRAPH_INSERT_RULE_ID,
        ),
    )


def _uk_definition_pseudo_parent_target(target: LegalAddress) -> LegalAddress | None:
    """Return the owning provision for feed pseudo-targets like s.167(1) defn."""
    for index, (kind, label) in enumerate(target.path):
        if kind.lower() == "paragraph" and label.strip().lower() == "defn":
            parent_path = target.path[:index]
            if parent_path and any(parent_kind == "section" for parent_kind, _ in parent_path):
                return dc_replace(
                    target,
                    path=parent_path,
                    ordinals=tuple(
                        (index, ordinal)
                        for index, ordinal in target.ordinals
                        if index < len(parent_path)
                    ),
                )
            return None
    return None


def try_lower_table_column_insert(
    *,
    effect: UKEffectRecord,
    action: str,
    t_str: str,
    target: LegalAddress,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    source_root: ET._Element | None,
    sequence: int,
    effect_witness: UKEffectWitness,
    extraction_witness: UKProvisionExtractionWitness,
    original_targets_str: list[str],
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> UKTableLoweringResult:
    table_column_insert_selector = (
        _uk_table_column_insert_selector(
            target_ref=t_str,
            target=target,
            extracted_text=extracted_text,
            extracted_el=extracted_el,
        )
        if action == "insert"
        else None
    )
    if table_column_insert_selector is None:
        return UKTableLoweringResult(handled=False)
    if _reject_malformed_source_table_geometry(
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        selector=table_column_insert_selector,
        lowering_rejections_out=lowering_rejections_out,
    ):
        return UKTableLoweringResult(handled=True)

    table_marker_parent = _uk_parent_target_before_table_marker(target)
    parent_target = table_marker_parent
    if (
        parent_target is not None
        and len(parent_target.path) >= 2
        and parent_target.path[-1] == ("subsection", "1")
        and parent_target.path[-2][0] == "section"
    ):
        table_column_insert_selector = {
            **table_column_insert_selector,
            "allow_implicit_subsection_one_table": True,
            "table_marker_parent_target": legal_address_identity_token(parent_target),
        }
        parent_target = dc_replace(
            parent_target,
            path=parent_target.path[:-1],
            ordinals=tuple(
                (index, ordinal)
                for index, ordinal in parent_target.ordinals
                if index < len(parent_target.path) - 1
            ),
        )

    source_column_payload = _uk_single_table_column_payload(extracted_el)
    if parent_target is None or source_column_payload is None:
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id=_UK_TABLE_COLUMN_INSERT_RULE_ID,
            family="source_table_elaboration",
            reason_code=(
                "table_marker_parent_missing"
                if parent_target is None
                else "between_columns_without_single_column_payload"
            ),
            reason=(
                "UK table-column insertion needs both a containing "
                "table target and an exactly one-column BlockAmendment "
                "table payload; lowering blocks instead of inventing "
                "column cells from flattened text."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": t_str,
                "target": legal_address_identity_token(target),
                **table_column_insert_selector,
            },
        )
        return UKTableLoweringResult(handled=True)

    _append_uk_effect_lowering_observation(
        lowering_rejections_out,
        rule_id=_UK_TABLE_COLUMN_INSERT_RULE_ID,
        family="source_table_elaboration",
        reason_code="explicit_between_columns_table_column_insert_selector",
        reason=(
            "UK table-column insertion lowered as a typed column "
            "insert; replay must prove the visual column boundary, "
            "row alignment, and span adjustments before mutating the table."
        ),
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        detail={
            "target_ref": t_str,
            "original_target": legal_address_identity_token(target),
            "containing_target": legal_address_identity_token(parent_target),
            **table_column_insert_selector,
        },
    )
    return UKTableLoweringResult(
        handled=True,
        op=_build_table_payload_op(
            effect=effect,
            sequence=sequence,
            target=parent_target,
            payload=source_column_payload,
            effect_witness=effect_witness,
            extraction_witness=extraction_witness,
            original_targets_str=original_targets_str,
            t_str=t_str,
            provenance_note=(
                f"{_NOTE_TABLE_COLUMN_INSERT_SELECTOR}"
                f"{json.dumps(table_column_insert_selector, ensure_ascii=False)}"
            ),
            witness_rule_id=_UK_TABLE_COLUMN_INSERT_RULE_ID,
        ),
    )


def try_lower_table_row_insert(
    *,
    effect: UKEffectRecord,
    action: str,
    t_str: str,
    target: LegalAddress,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    source_root: ET._Element | None,
    sequence: int,
    effect_witness: UKEffectWitness,
    extraction_witness: UKProvisionExtractionWitness,
    original_targets_str: list[str],
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> UKTableLoweringResult:
    selector_text = extracted_text
    if extracted_el is not None and _tag(extracted_el) in {"BlockAmendment", "InlineAmendment"}:
        payload_text = " ".join(str(part) for part in extracted_el.itertext()).strip()
        if payload_text:
            # The parent instruction may be carried in ``extracted_text`` for
            # recognition, but a Block/Inline amendment owns only its child
            # payload.  Parse the payload fragment and recover the parent via
            # ``source_root`` so the instruction cannot enter the inserted row.
            selector_text = payload_text
    table_row_insert_selector = (
        _uk_table_entry_row_insert_selector(
            target_ref=t_str,
            target=target,
            extracted_text=selector_text,
            extracted_el=extracted_el,
            source_root=source_root,
            source_reference=effect.affecting_provisions,
            source_title=effect.affecting_title,
        )
        if action == "insert"
        and _uk_table_row_insert_surface_prefilter(
            target_ref=t_str,
            target=target,
            extracted_text=selector_text,
            source_text=extracted_text,
            extracted_el=extracted_el,
        )
        else None
    )
    if table_row_insert_selector is None and action == "insert":
        boundary_detail = source_table_context_boundary_detail(
            extracted_el=extracted_el,
            source_root=source_root,
        )
        if boundary_detail is not None:
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id=_UK_TABLE_SOURCE_PARENT_CONTEXT_BOUNDARY_RULE_ID,
                family="source_table_elaboration",
                reason_code="outer_table_context_blocked_by_nearest_non_table_provision",
                reason=(
                    "UK table context on a broad outer source container was not "
                    "carried across a nearer non-table provision instruction."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=selector_text,
                detail=boundary_detail,
            )
    if (
        table_row_insert_selector is not None
        and action == "insert"
        and "source_parent_id" not in table_row_insert_selector
    ):
        # A distributed table instruction can already be fully recognizable
        # from the carried child (for example, ``in column 1 ... after ...``),
        # so the selector is returned before the payload-parent fallback runs.
        # Attach the nearest exact parent formula as evidence without changing
        # the selector's child-owned payload text.
        source_parent_table_entry_insert = _source_parent_prefix_with_child_text(
            extracted_el=extracted_el,
            source_root=source_root,
            extracted_text=selector_text,
            instruction_pattern=_SOURCE_PARENT_TABLE_ENTRY_INSERT_RE,
            stop_at_nearest_non_table_provision=True,
        )
        if source_parent_table_entry_insert is not None:
            table_row_insert_selector = {
                **table_row_insert_selector,
                "source_parent_id": source_parent_table_entry_insert["source_parent_id"],
                "source_parent_instruction": source_parent_table_entry_insert[
                    "source_parent_instruction"
                ],
            }
    source_parent_table_selected_columns_insert = (
        _source_parent_instruction_with_payload(
            extracted_el=extracted_el,
            source_root=source_root,
            extracted_text=selector_text,
            instruction_pattern=_SOURCE_PARENT_TABLE_FIRST_SECOND_COLUMNS_INSERT_RE,
            stop_at_nearest_non_table_provision=True,
        )
        if table_row_insert_selector is None and action == "insert"
        else None
    )
    if source_parent_table_selected_columns_insert is not None:
        table_row_insert_selector = _uk_table_entry_row_insert_selector(
            target_ref=t_str,
            target=target,
            extracted_text=source_parent_table_selected_columns_insert["combined_text"],
            extracted_el=extracted_el,
            source_root=source_root,
            source_reference=effect.affecting_provisions,
            source_title=effect.affecting_title,
        )
        if table_row_insert_selector is not None:
            table_row_insert_selector = {
                **table_row_insert_selector,
                "source_parent_id": source_parent_table_selected_columns_insert[
                    "source_parent_id"
                ],
                "source_parent_instruction": source_parent_table_selected_columns_insert[
                    "source_parent_instruction"
                ],
            }
    source_parent_table_entry_insert = (
        _source_parent_instruction_with_payload(
            extracted_el=extracted_el,
            source_root=source_root,
            extracted_text=selector_text,
            instruction_pattern=_SOURCE_PARENT_TABLE_ENTRY_INSERT_RE,
            stop_at_nearest_non_table_provision=True,
        )
        if table_row_insert_selector is None and action == "insert"
        else None
    )
    if source_parent_table_entry_insert is not None:
        table_row_insert_selector = _uk_table_entry_row_insert_selector(
            target_ref=t_str,
            target=target,
            extracted_text=source_parent_table_entry_insert["combined_text"],
            extracted_el=extracted_el,
            source_root=source_root,
            source_reference=effect.affecting_provisions,
            source_title=effect.affecting_title,
        )
        if table_row_insert_selector is not None:
            table_row_insert_selector = {
                **table_row_insert_selector,
                "source_parent_id": source_parent_table_entry_insert["source_parent_id"],
                "source_parent_instruction": source_parent_table_entry_insert[
                    "source_parent_instruction"
                ],
            }
    if table_row_insert_selector is None and action == "insert":
        source_parent_table_entry_insert = _source_parent_prefix_with_child_text(
            extracted_el=extracted_el,
            source_root=source_root,
            extracted_text=selector_text,
            instruction_pattern=_SOURCE_PARENT_TABLE_ENTRY_INSERT_RE,
            stop_at_nearest_non_table_provision=True,
        )
        if source_parent_table_entry_insert is not None:
            table_row_insert_selector = _uk_table_entry_row_insert_selector(
                target_ref=t_str,
                target=target,
                extracted_text=source_parent_table_entry_insert["combined_text"],
                extracted_el=extracted_el,
                source_root=source_root,
                source_reference=effect.affecting_provisions,
                source_title=effect.affecting_title,
            )
            if table_row_insert_selector is not None:
                table_row_insert_selector = {
                    **table_row_insert_selector,
                    "source_parent_id": source_parent_table_entry_insert["source_parent_id"],
                    "source_parent_instruction": source_parent_table_entry_insert[
                        "source_parent_instruction"
                    ],
                }
    if table_row_insert_selector is not None and _reject_malformed_source_table_geometry(
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=selector_text,
        selector=table_row_insert_selector,
        lowering_rejections_out=lowering_rejections_out,
    ):
        return UKTableLoweringResult(handled=True)
    validated_source_group_column: int | None = None
    validated_column_index: int | None = None
    validated_selected_column_indices: tuple[int, ...] = ()
    if table_row_insert_selector is not None:
        direct_table_payload_carrier = (
            str(table_row_insert_selector.get("source_payload_mode") or "")
            == "table_rows"
            and _uk_schedule_list_entry_table_payload(extracted_el) is not None
            # An explicit ``Table`` target already owns the table carrier.
            # Preserve that typed-target lane so a direct payload cannot
            # masquerade as source-named table evidence (the source clause
            # may only say ``after the entry ...``).
            and _uk_parent_target_before_table_marker(target) is None
        )
        if direct_table_payload_carrier:
            # The direct Tabular/BlockAmendment payload is an exact source
            # carrier for this row insertion.  Mark the selector as table
            # scoped before source-parent binding so an unrelated outer
            # instruction cannot promote it to a different column geometry.
            table_row_insert_selector = {
                **table_row_insert_selector,
                "source_names_table": True,
            }
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id=_UK_TABLE_DIRECT_PAYLOAD_CARRIER_RULE_ID,
                family="source_table_elaboration",
                reason_code="direct_tabular_payload_proves_table_carrier",
                reason=(
                    "UK table-row insertion carries a direct source-owned "
                    "tabular payload; replay may use the containing provision "
                    "as the table carrier, while source-parent text remains "
                    "witness-only and cannot widen column scope."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=selector_text,
                detail={
                    "target": legal_address_identity_token(target),
                    "selector_mode": str(
                        table_row_insert_selector.get("selector_mode") or ""
                    ),
                    "source_payload_mode": "table_rows",
                },
            )
        table_row_insert_selector = bind_uk_table_row_selector_source_witness(
            table_row_insert_selector,
            effect_target_title=effect.affected_title,
            extracted_el=extracted_el,
            source_root=source_root,
        )
        if (
            effect.source_table_column_recovery_rule_id
            or effect.source_table_column_recovery
        ):
            table_row_insert_selector = bind_uk_table_source_live_column_recovery(
                table_row_insert_selector,
                rule_id=effect.source_table_column_recovery_rule_id,
                recovery=effect.source_table_column_recovery,
            )
        source_group_rule_id = str(
            table_row_insert_selector.get(
                "source_table_entry_group_column_rule_id"
            )
            or ""
        )
        if source_group_rule_id == _UK_TABLE_ENTRY_GROUP_SOURCE_COLUMN_RULE_ID:
            source_group_column_raw = table_row_insert_selector.get(
                "source_table_entry_group_column_index"
            )
            source_group_column = _uk_positive_table_selector_index(
                source_group_column_raw
            )
            if source_group_column is None:
                return _reject_table_selector_numeric_witness(
                    effect=effect,
                    extracted_el=extracted_el,
                    extracted_text=selector_text,
                    selector=table_row_insert_selector,
                    field="source_table_entry_group_column_index",
                    raw=source_group_column_raw,
                    lowering_rejections_out=lowering_rejections_out,
                )
            validated_source_group_column = source_group_column
            table_row_insert_selector = {
                **table_row_insert_selector,
                "source_table_entry_group_column_index": source_group_column,
            }
        source_payload_mode = str(
            table_row_insert_selector.get("source_payload_mode") or ""
        )
        if source_payload_mode in {
            "column_entry_text",
            "column_entry_list_rows",
        }:
            column_index_raw = table_row_insert_selector.get("column_index")
            column_index = _uk_positive_table_selector_index(column_index_raw)
            if column_index is None:
                return _reject_table_selector_numeric_witness(
                    effect=effect,
                    extracted_el=extracted_el,
                    extracted_text=selector_text,
                    selector=table_row_insert_selector,
                    field="column_index",
                    raw=column_index_raw,
                    lowering_rejections_out=lowering_rejections_out,
                )
            validated_column_index = column_index
            table_row_insert_selector = {
                **table_row_insert_selector,
                "column_index": column_index,
            }
        if source_payload_mode == "selected_columns_entry_list_rows":
            selected_columns_raw = table_row_insert_selector.get("column_indices")
            if not isinstance(selected_columns_raw, (list, tuple)) or not selected_columns_raw:
                return _reject_table_selector_numeric_witness(
                    effect=effect,
                    extracted_el=extracted_el,
                    extracted_text=selector_text,
                    selector=table_row_insert_selector,
                    field="column_indices",
                    raw=selected_columns_raw,
                    lowering_rejections_out=lowering_rejections_out,
                )
            selected_columns: list[int] = []
            for raw_column in selected_columns_raw:
                parsed_column_index = _uk_positive_table_selector_index(raw_column)
                if parsed_column_index is None:
                    return _reject_table_selector_numeric_witness(
                        effect=effect,
                        extracted_el=extracted_el,
                        extracted_text=selector_text,
                        selector=table_row_insert_selector,
                        field="column_indices",
                        raw=selected_columns_raw,
                        lowering_rejections_out=lowering_rejections_out,
                    )
                selected_columns.append(parsed_column_index)
            normalized_selected_columns = tuple(selected_columns)
            if (
                str(table_row_insert_selector.get("source_payload_shape") or "")
                == "coordinated_first_second_columns_direct_text"
                and normalized_selected_columns != (1, 2)
            ):
                return _reject_table_selector_numeric_witness(
                    effect=effect,
                    extracted_el=extracted_el,
                    extracted_text=selector_text,
                    selector=table_row_insert_selector,
                    field="column_indices",
                    raw=selected_columns_raw,
                    lowering_rejections_out=lowering_rejections_out,
                )
            validated_selected_column_indices = normalized_selected_columns
            table_row_insert_selector = {
                **table_row_insert_selector,
                "column_indices": normalized_selected_columns,
            }
        if (
            str(table_row_insert_selector.get("source_table_context_rule_id") or "")
            == _UK_TABLE_SOURCE_PARENT_CONTEXT_RULE_ID
        ):
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id=_UK_TABLE_SOURCE_PARENT_CONTEXT_RULE_ID,
                family="source_table_elaboration",
                reason_code="source_parent_table_context_recovered",
                reason=(
                    "UK row insertion inherited an explicit table carrier from "
                    "the nearest source-parent instruction naming the same "
                    "target section."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "source_table_context_instruction": str(
                        table_row_insert_selector.get(
                            "source_table_context_instruction"
                        )
                        or ""
                    ),
                    "source_table_context_parent_id": str(
                        table_row_insert_selector.get("source_table_context_parent_id")
                        or ""
                    ),
                    "source_table_context_section": str(
                        table_row_insert_selector.get("source_table_context_section")
                        or ""
                    ),
                    "selector_mode": str(
                        table_row_insert_selector.get("selector_mode") or ""
                    ),
                    "target": legal_address_identity_token(target),
                },
            )
        if (
            str(
                table_row_insert_selector.get(
                    "source_table_entry_group_column_rule_id"
                )
                or ""
            )
            == _UK_TABLE_ENTRY_GROUP_SOURCE_COLUMN_RULE_ID
        ):
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id=_UK_TABLE_ENTRY_GROUP_SOURCE_COLUMN_RULE_ID,
                family="source_table_elaboration",
                reason_code="source_entry_group_column_witness_recovered",
                reason=(
                    "UK row insertion carried an explicit source column witness "
                    "for an entry-group payload; replay will resolve the named "
                    "cell and insert the whole source row after that physical row."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "source_selector_mode": str(
                        table_row_insert_selector.get("source_selector_mode") or ""
                    ),
                    "selector_mode": str(
                        table_row_insert_selector.get("selector_mode") or ""
                    ),
                    "source_table_entry_group_column_index": (
                        validated_source_group_column or 0
                    ),
                    "source_table_entry_group_column_instruction": str(
                        table_row_insert_selector.get(
                            "source_table_entry_group_column_instruction"
                        )
                        or ""
                    ),
                    "target": legal_address_identity_token(target),
                },
            )
        if (
            str(table_row_insert_selector.get("source_table_alias_rule_id") or "")
            == _UK_TABLE_ENTRY_ROW_THIS_ACT_ALIAS_RULE_ID
        ):
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id=_UK_TABLE_ENTRY_ROW_THIS_ACT_ALIAS_RULE_ID,
                family="source_table_elaboration",
                reason_code="source_target_title_this_act_alias_recovered",
                reason=(
                    "UK row insertion normalized a source-spelled affected Act "
                    "title to the table's source-owned 'this Act' heading."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "source_relating_text": str(
                        table_row_insert_selector.get("source_relating_text") or ""
                    ),
                    "source_table_alias_normalized_text": str(
                        table_row_insert_selector.get(
                            "source_table_alias_normalized_text"
                        )
                        or ""
                    ),
                    "source_table_alias_match_mode": str(
                        table_row_insert_selector.get(
                            "source_table_alias_match_mode"
                        )
                        or ""
                    ),
                    "target": legal_address_identity_token(target),
                },
            )
    if table_row_insert_selector is None:
        return UKTableLoweringResult(handled=False)

    table_marker_parent = _uk_parent_target_before_table_marker(target)
    parent_target = table_marker_parent
    if (
        parent_target is None
        and table_row_insert_selector.get("source_names_table")
        and _addr_leaf_kind(target)
        in {"section", "subsection", "paragraph", "schedule", "part", "chapter"}
    ):
        parent_target = target
    if (
        parent_target is None
        and str(table_row_insert_selector.get("source_payload_mode") or "") == "table_rows"
        and _addr_leaf_kind(target) == "subsection"
    ):
        parent_target = target
    if (
        parent_target is not None
        and str(table_row_insert_selector.get("selector_mode") or "")
        in {
            "column_entry",
            "column_final_entry",
            "each_column_entry",
            "each_column_final_entry",
            "selected_columns_entry",
            "entry_group_heading",
        }
        and (
            bool(table_row_insert_selector.get("source_names_table"))
            or table_marker_parent is not None
        )
    ):
        typed_target_table_carrier = (
            table_marker_parent is not None
            and not bool(table_row_insert_selector.get("source_names_table"))
        )
        table_row_insert_selector = {
            **table_row_insert_selector,
            "allow_unique_descendant_table": True,
            "table_marker_parent_target": legal_address_identity_token(parent_target),
            "table_carrier_recovery_rule": "uk_replay_table_carrier_unique_descendant_table",
            **(
                {
                    "table_carrier_source": "typed_effect_target",
                    "table_carrier_rule_id": _UK_TABLE_TYPED_TARGET_TABLE_CARRIER_RULE_ID,
                }
                if typed_target_table_carrier
                else {}
            ),
        }
        if (
            typed_target_table_carrier
            and str(table_row_insert_selector.get("selector_mode") or "")
            == "entry_group_heading"
        ):
            # ``entry_group_heading`` is deliberately strict: it only accepts
            # one-cell (or blank-carried) group rows.  A typed Table target can
            # still own a whole-row insertion whose source says ``after the
            # entry for ...`` while the physical preimage is a two-cell row.
            # Preserve the source mode and switch replay to the unique
            # all-cell anchor resolver; it remains exact/unique and therefore
            # fails closed on an ambiguous or absent preimage.
            table_row_insert_selector = {
                **table_row_insert_selector,
                "source_selector_mode": "entry_group_heading",
                "selector_mode": "relating_entry",
                "column_index": 1,
                "entry_index": 1,
                "table_carrier_entry_group_recovery_rule": (
                    _UK_TABLE_TYPED_TARGET_ENTRY_GROUP_RELATING_ROW_RULE_ID
                ),
            }
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id=_UK_TABLE_TYPED_TARGET_ENTRY_GROUP_RELATING_ROW_RULE_ID,
                family="source_table_elaboration",
                reason_code="typed_target_entry_group_two_cell_row_admitted",
                reason=(
                    "UK table-row insertion retained the source entry-group "
                    "witness but used the exact all-cell anchor resolver because "
                    "the typed Table target owns a physical multi-cell row."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "source_selector_mode": "entry_group_heading",
                    "replay_selector_mode": "relating_entry",
                    "target": legal_address_identity_token(target),
                    "containing_target": legal_address_identity_token(parent_target),
                },
            )
        if typed_target_table_carrier:
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id=_UK_TABLE_TYPED_TARGET_TABLE_CARRIER_RULE_ID,
                family="source_table_elaboration",
                reason_code="typed_target_table_carrier_admitted",
                reason=(
                    "UK table-row insertion used the typed affected target's "
                    "Table marker as the carrier witness; replay must still "
                    "prove exactly one descendant table."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "target": legal_address_identity_token(target),
                    "containing_target": legal_address_identity_token(parent_target),
                    "selector_mode": str(
                        table_row_insert_selector.get("selector_mode") or ""
                    ),
                },
            )
    if (
        parent_target is not None
        and len(parent_target.path) >= 2
        and parent_target.path[-1] == ("subsection", "1")
        and parent_target.path[-2][0] == "section"
    ):
        table_row_insert_selector = {
            **table_row_insert_selector,
            "allow_implicit_subsection_one_table": True,
            "table_marker_parent_target": legal_address_identity_token(parent_target),
        }
        parent_target = dc_replace(
            parent_target,
            path=parent_target.path[:-1],
            ordinals=tuple(
                (index, ordinal)
                for index, ordinal in parent_target.ordinals
                if index < len(parent_target.path) - 1
            ),
        )
    if parent_target is None:
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id="uk_effect_table_entry_row_insert_target_unresolved",
            family="source_table_elaboration",
            reason_code="table_marker_parent_missing",
            reason=(
                "UK table-row insertion source names a table entry, "
                "but the affected target could not be reduced to a "
                "containing provision for table-row replay."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": t_str,
                "target": legal_address_identity_token(target),
                **table_row_insert_selector,
            },
        )
        return UKTableLoweringResult(handled=True)

    entry_label_table_rows = (
        str(table_row_insert_selector.get("selector_mode") or "") == "entry_label"
        and str(table_row_insert_selector.get("source_payload_mode") or "") == "table_rows"
    )
    logical_entry_group_payload = (
        str(table_row_insert_selector.get("source_payload_mode") or "")
        == "logical_table_entry_group"
    )
    needs_single_source_row_payload = (
        str(table_row_insert_selector.get("source_payload_mode") or "") == "single_table_row"
        or (
            str(table_row_insert_selector.get("selector_mode") or "") == "entry_label"
            and not entry_label_table_rows
        )
    )
    source_row_payload = (
        _uk_single_table_row_payload(extracted_el)
        if needs_single_source_row_payload
        else None
    )
    source_table_payload = (
        _uk_schedule_list_entry_table_payload(extracted_el)
        if str(table_row_insert_selector.get("source_payload_mode") or "") == "table_rows"
        else None
    )
    source_column_entry_list_payload = (
        _uk_column_entry_list_row_payload(
            extracted_el,
            source_root=source_root,
            column_index=validated_column_index or 0,
        )
        if str(table_row_insert_selector.get("source_payload_mode") or "")
        == "column_entry_list_rows"
        else None
    )
    selected_column_indices = validated_selected_column_indices
    source_selected_columns_entry_list_payload = (
        _uk_column_entry_list_row_payload(
            extracted_el,
            source_root=source_root,
            column_indices=selected_column_indices,
            allow_direct_text=(
                str(table_row_insert_selector.get("source_payload_shape") or "")
                in {
                    "distinct_first_second_columns_direct_list_entry",
                    "coordinated_first_second_columns_direct_text",
                    "first_second_columns_direct_list_entry",
                }
            ),
        )
        if str(table_row_insert_selector.get("source_payload_mode") or "")
        == "selected_columns_entry_list_rows"
        else None
    )
    source_logical_entry_group_payload = (
        _uk_single_logical_table_entry_group_payload(extracted_el)
        if logical_entry_group_payload
        else None
    )
    if needs_single_source_row_payload and source_row_payload is None:
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id=_UK_TABLE_ENTRY_ROW_INSERT_RULE_ID,
            family="source_table_elaboration",
            reason_code=(
                "explicit_table_entry_label_insert_without_single_row_payload"
                if str(table_row_insert_selector.get("selector_mode") or "") == "entry_label"
                else "deictic_table_entry_insert_without_single_row_payload"
            ),
            reason=(
                "UK table-row insertion resolves a table-entry anchor, but "
                "the source does not carry exactly one BlockAmendment "
                "table row payload; lowering blocks instead of "
                "inventing a row from flattened text."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": t_str,
                "original_target": legal_address_identity_token(target),
                "containing_target": legal_address_identity_token(parent_target),
                "entry_shape": (
                    "deictic_table_entry"
                    if str(table_row_insert_selector.get("source_payload_mode") or "")
                    == "single_table_row"
                    else "numbered_entry"
                ),
                **table_row_insert_selector,
            },
        )
        return UKTableLoweringResult(handled=True)
    if logical_entry_group_payload and source_logical_entry_group_payload is None:
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id=_UK_TABLE_ENTRY_ROW_INSERT_RULE_ID,
            family="source_table_elaboration",
            reason_code="deictic_table_entry_insert_without_single_logical_entry_payload",
            reason=(
                "UK table-row insertion resolves a deictic table-entry "
                "anchor, but the source table payload is not exactly one "
                "logical entry group owned by a rowspanning first cell."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": t_str,
                "original_target": legal_address_identity_token(target),
                "containing_target": legal_address_identity_token(parent_target),
                "entry_shape": "deictic_logical_table_entry_group",
                **table_row_insert_selector,
            },
        )
        return UKTableLoweringResult(handled=True)
    if (
        str(table_row_insert_selector.get("source_payload_mode") or "") == "table_rows"
        and source_table_payload is None
    ):
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id=_UK_TABLE_ENTRY_ROW_INSERT_RULE_ID,
            family="source_table_elaboration",
            reason_code="explicit_table_entry_group_insert_without_table_payload",
            reason=(
                "UK table-entry group insertion names an entry anchor, "
                "but the source does not carry a BlockAmendment table "
                "payload; lowering blocks instead of inventing table "
                "rows from flattened text."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": t_str,
                "original_target": legal_address_identity_token(target),
                "containing_target": legal_address_identity_token(parent_target),
                **table_row_insert_selector,
            },
        )
        return UKTableLoweringResult(handled=True)
    if (
        str(table_row_insert_selector.get("source_payload_mode") or "")
        == "column_entry_list_rows"
        and source_column_entry_list_payload is None
    ):
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id=_UK_TABLE_ENTRY_ROW_INSERT_RULE_ID,
            family="source_table_elaboration",
            reason_code="column_entry_list_insert_without_owned_list_payload",
            reason=(
                "UK column-scoped table-row insertion resolved a parent "
                "column and child list payload, but the source no longer "
                "carries exactly one owned UnorderedList; lowering blocks "
                "instead of flattening list entries into one table cell."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": t_str,
                "original_target": legal_address_identity_token(target),
                "containing_target": legal_address_identity_token(parent_target),
                **table_row_insert_selector,
            },
        )
        return UKTableLoweringResult(handled=True)
    if (
        str(table_row_insert_selector.get("source_payload_mode") or "")
        == "selected_columns_entry_list_rows"
        and source_selected_columns_entry_list_payload is None
        and str(table_row_insert_selector.get("source_payload_shape") or "")
        != "coordinated_first_second_columns_direct_text"
    ):
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id=_UK_TABLE_ENTRY_ROW_INSERT_RULE_ID,
            family="source_table_elaboration",
            reason_code="selected_columns_table_entry_insert_without_owned_list_payload",
            reason=(
                "UK first-and-second-column table-row insertion resolved an "
                "explicit multi-column source parent, but the source does not "
                "carry exactly one owned list payload; lowering blocks instead "
                "of flattening text into two cells."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": t_str,
                "original_target": legal_address_identity_token(target),
                "containing_target": legal_address_identity_token(parent_target),
                **table_row_insert_selector,
            },
        )
        return UKTableLoweringResult(handled=True)
    direct_text_following_entry = (
        str(table_row_insert_selector.get("source_payload_shape") or "")
        == "direct_text_following_entry"
    )
    coordinated_direct_text = (
        str(table_row_insert_selector.get("source_payload_shape") or "")
        == "coordinated_first_second_columns_direct_text"
    )
    if (
        _source_parent_flat_block_text_table_row_insert(
            table_row_insert_selector,
            extracted_el,
        )
        and not direct_text_following_entry
        and not coordinated_direct_text
    ):
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id=_UK_TABLE_ENTRY_ROW_INSERT_RULE_ID,
            family="source_table_elaboration",
            reason_code="source_parent_table_row_insert_flat_text_payload",
            reason=(
                "UK source parent names a table-row insertion, but the "
                "BlockAmendment carries only direct Text rather than an "
                "owned row, paragraph, list, or table payload; lowering "
                "blocks instead of inventing table row structure from flat text."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": t_str,
                "original_target": legal_address_identity_token(target),
                "containing_target": legal_address_identity_token(parent_target),
                **table_row_insert_selector,
            },
        )
        return UKTableLoweringResult(handled=True)

    selector_rule_id = str(
        table_row_insert_selector.get("rule_id") or _UK_TABLE_ENTRY_ROW_INSERT_RULE_ID
    )
    is_deictic_subsection_insert = (
        selector_rule_id == _UK_TABLE_DEICTIC_SUBSECTION_INSERT_RULE_ID
    )
    _append_uk_effect_lowering_observation(
        lowering_rejections_out,
        rule_id=selector_rule_id,
        family="source_table_elaboration",
        reason_code=(
            "source_deictic_affecting_subsection_reference_column_final_entry"
            if is_deictic_subsection_insert
            else
            "source_parent_following_entry_direct_text_row"
            if direct_text_following_entry
            else "source_coordinated_first_second_columns_direct_text_row"
            if coordinated_direct_text
            else "explicit_table_entry_row_insert_selector"
        ),
        reason=(
            "UK source says to insert a reference to 'this subsection' at the "
            "end of a named table column; the source subsection id, affecting "
            "provision, and affecting-act title jointly render one typed cell "
            "reference, and replay must resolve the unique column final-entry "
            "position before inserting it."
            if is_deictic_subsection_insert
            else
            "UK source parent explicitly names a column entry and says "
            "to insert the following entry; the direct source text is "
            "lowered into the named column as a typed row with blank "
            "unmentioned cells, and replay must resolve the source-owned "
            "anchor before mutating table structure."
            if direct_text_following_entry
            else
            "UK source explicitly coordinates one quoted entry across the "
            "first and second columns; the canonical source recognizer owns "
            "both anchors and lowers the quoted text into two typed cells, "
            "with replay resolving each named column independently."
            if coordinated_direct_text
            else "UK table-row insertion lowered as a typed row insert; "
            "replay must resolve the source-owned table row before "
            "mutating table structure."
        ),
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        detail={
            "target_ref": t_str,
            "original_target": legal_address_identity_token(target),
            "containing_target": legal_address_identity_token(parent_target),
            **table_row_insert_selector,
        },
    )
    payload_node = _table_row_insert_payload(
        selector=table_row_insert_selector,
        source_row_payload=source_row_payload,
        source_table_payload=source_table_payload,
        source_column_entry_list_payload=source_column_entry_list_payload,
        source_selected_columns_entry_list_payload=source_selected_columns_entry_list_payload,
        source_logical_entry_group_payload=source_logical_entry_group_payload,
        logical_entry_group_payload=logical_entry_group_payload,
    )
    return UKTableLoweringResult(
        handled=True,
        op=_build_table_payload_op(
            effect=effect,
            sequence=sequence,
            target=parent_target,
            payload=payload_node,
            effect_witness=effect_witness,
            extraction_witness=extraction_witness,
            original_targets_str=original_targets_str,
            t_str=t_str,
            provenance_note=(
                f"{_NOTE_TABLE_ROW_INSERT_SELECTOR}"
                f"{json.dumps(table_row_insert_selector, ensure_ascii=False)}"
            ),
            witness_rule_id=selector_rule_id,
        ),
    )


def try_lower_table_row_replace(
    *,
    effect: UKEffectRecord,
    action: str,
    t_str: str,
    target: LegalAddress,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    source_root: ET._Element | None,
    sequence: int,
    effect_witness: UKEffectWitness,
    extraction_witness: UKProvisionExtractionWitness,
    original_targets_str: list[str],
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> UKTableLoweringResult:
    source_following_context = (
        _uk_source_parent_table_entry_following_replacement_context(
            target_ref=t_str,
            extracted_el=extracted_el,
            source_root=source_root,
        )
        if action == "replace"
        else None
    )
    table_row_replace_selector = (
        _uk_table_entry_row_replace_selector(
            target_ref=t_str,
            target=target,
            extracted_text=extracted_text,
            extracted_el=extracted_el,
            source_root=source_root,
            source_context=source_following_context,
        )
        if action == "replace"
        else None
    )
    if table_row_replace_selector is None:
        return UKTableLoweringResult(handled=False)
    if _reject_malformed_source_table_geometry(
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        selector=table_row_replace_selector,
        lowering_rejections_out=lowering_rejections_out,
    ):
        return UKTableLoweringResult(handled=True)

    table_marker_parent = _uk_parent_target_before_table_marker(target)
    parent_target = table_marker_parent
    if (
        parent_target is None
        and table_row_replace_selector.get("source_names_table")
        and _addr_leaf_kind(target)
        in {"section", "subsection", "paragraph", "schedule", "part", "chapter"}
    ):
        parent_target = target
    source_table_payload = (
        _uk_source_parent_table_entry_following_replacement_payload(
            source_following_context
        )
        if source_following_context is not None
        else _uk_schedule_list_entry_table_payload(extracted_el)
    )
    if parent_target is None or source_table_payload is None:
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id=_UK_TABLE_ENTRY_ROW_REPLACE_RULE_ID,
            family="source_table_elaboration",
            reason_code=(
                "table_marker_parent_missing"
                if parent_target is None
                else (
                    "table_entry_replace_direct_text_payload_missing"
                    if source_following_context is not None
                    else "table_entry_replace_without_table_payload"
                )
            ),
            reason=(
                "UK table-entry replacement needs both a containing table "
                "target and either a BlockAmendment table payload or an exact "
                "source-parent following-entries witness; lowering blocks "
                "instead of inventing replacement rows from flattened text."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": t_str,
                "target": legal_address_identity_token(target),
                **table_row_replace_selector,
            },
        )
        return UKTableLoweringResult(handled=True)

    _append_uk_effect_lowering_observation(
        lowering_rejections_out,
        rule_id=_UK_TABLE_ENTRY_ROW_REPLACE_RULE_ID,
        family="source_table_elaboration",
        reason_code="explicit_table_entry_row_replace_selector",
        reason=(
            "UK table-entry replacement lowered as a typed row-span replace; "
            "replay must resolve every named relating entry uniquely before "
            "mutating table structure."
        ),
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        detail={
            "target_ref": t_str,
            "original_target": legal_address_identity_token(target),
            "containing_target": legal_address_identity_token(parent_target),
            "replacement_row_count": len(source_table_payload.children),
            "source_column_only": source_following_context is not None,
            **table_row_replace_selector,
        },
    )
    payload_node = dc_replace(
        source_table_payload,
        attrs={
            **dict(source_table_payload.attrs or {}),
            "source_rule_id": "uk_table_entry_row_replace_payload",
            "relating_texts": tuple(table_row_replace_selector["relating_texts"]),
            **(
                {
                    "source_column_only": "true",
                    "source_column_index": str(
                        table_row_replace_selector.get("column_index") or ""
                    ),
                    "source_payload_shape": str(
                        table_row_replace_selector.get("source_payload_shape") or ""
                    ),
                    "source_parent_rule_id": str(
                        table_row_replace_selector.get("source_parent_rule_id") or ""
                    ),
                    "source_column_preservation_rule_id": (
                        _UK_TABLE_ENTRY_ROW_REPLACE_COLUMN_PRESERVATION_RULE_ID
                    ),
                }
                if source_following_context is not None
                else {}
            ),
        },
    )
    return UKTableLoweringResult(
        handled=True,
        op=_build_table_payload_op(
            effect=effect,
            sequence=sequence,
            target=parent_target,
            payload=payload_node,
            effect_witness=effect_witness,
            extraction_witness=extraction_witness,
            original_targets_str=original_targets_str,
            t_str=t_str,
            provenance_note=(
                f"{_NOTE_TABLE_ROW_REPLACE_SELECTOR}"
                f"{json.dumps(table_row_replace_selector, ensure_ascii=False)}"
            ),
            witness_rule_id=_UK_TABLE_ENTRY_ROW_REPLACE_RULE_ID,
            action=StructuralAction.REPLACE,
        ),
    )


def try_lower_table_cell_child_list_insert(
    *,
    effect: UKEffectRecord,
    action: str,
    t_str: str,
    target: LegalAddress,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    source_root: ET._Element | None,
    sequence: int,
    effect_witness: UKEffectWitness,
    extraction_witness: UKProvisionExtractionWitness,
    original_targets_str: list[str],
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> UKTableLoweringResult:
    if action != "insert":
        return UKTableLoweringResult(handled=False)
    table_entry_instruction = _uk_broad_table_entry_instruction(
        target_ref=t_str,
        target=target,
        extracted_text=extracted_text,
        extracted_el=extracted_el,
        source_root=source_root,
        effect_type=effect.effect_type,
    )
    if (
        not table_entry_instruction
        or table_entry_instruction.get("entry_shape") != "table_child_structural_insert"
    ):
        return UKTableLoweringResult(handled=False)

    def reject_payload_shape(
        *,
        reason_code: str,
        payload_field: str,
        payload_value: Any,
    ) -> UKTableLoweringResult:
        """Own a recognized table-child claim whose payload is not executable."""
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id=_UK_TABLE_CELL_CHILD_LIST_INSERT_PAYLOAD_SHAPE_RULE_ID,
            family="source_table_elaboration",
            reason_code=reason_code,
            reason=(
                "UK table-cell child-list insertion was recognized from the source, "
                "but its source-owned structural payload is malformed; lowering "
                "blocks the claim instead of falling through to a generic "
                "table/text lane."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": t_str,
                "target": legal_address_identity_token(target),
                "entry_shape": "table_child_structural_insert",
                "payload_field": payload_field,
                "payload_witness": _uk_table_selector_raw_detail(payload_value),
                "table_entry_instruction_witness": _uk_table_selector_raw_detail(
                    table_entry_instruction
                ),
            },
        )
        return UKTableLoweringResult(handled=True)

    parent_target = _uk_parent_target_before_table_marker(target)
    inserted_units = table_entry_instruction.get("inserted_ordered_list_units")
    if parent_target is None:
        return reject_payload_shape(
            reason_code="table_child_structural_insert_parent_target_missing",
            payload_field="parent_target",
            payload_value=parent_target,
        )
    if not isinstance(inserted_units, tuple):
        return reject_payload_shape(
            reason_code="table_child_structural_insert_ordered_list_payload_missing",
            payload_field="inserted_ordered_list_units",
            payload_value=inserted_units,
        )
    if len(inserted_units) != 1:
        return reject_payload_shape(
            reason_code="table_child_structural_insert_ordered_list_payload_cardinality",
            payload_field="inserted_ordered_list_units",
            payload_value=inserted_units,
        )
    inserted_unit = inserted_units[0]
    if not isinstance(inserted_unit, Mapping):
        return reject_payload_shape(
            reason_code="table_child_structural_insert_ordered_list_item_shape",
            payload_field="inserted_ordered_list_units[0]",
            payload_value=inserted_unit,
        )
    label_raw = inserted_unit.get("label")
    text_raw = inserted_unit.get("text")
    if not isinstance(label_raw, str) or not label_raw.strip():
        return reject_payload_shape(
            reason_code="table_child_structural_insert_ordered_list_item_label",
            payload_field="inserted_ordered_list_units[0].label",
            payload_value=label_raw,
        )
    if not isinstance(text_raw, str) or not text_raw.strip():
        return reject_payload_shape(
            reason_code="table_child_structural_insert_ordered_list_item_text",
            payload_field="inserted_ordered_list_units[0].text",
            payload_value=text_raw,
        )
    source_list_type_raw = inserted_unit.get("source_list_type", "")
    if not isinstance(source_list_type_raw, str):
        return reject_payload_shape(
            reason_code="table_child_structural_insert_ordered_list_item_type",
            payload_field="inserted_ordered_list_units[0].source_list_type",
            payload_value=source_list_type_raw,
        )
    source_list_decoration_raw = inserted_unit.get("source_list_decoration", "")
    if not isinstance(source_list_decoration_raw, str):
        return reject_payload_shape(
            reason_code="table_child_structural_insert_ordered_list_item_decoration",
            payload_field="inserted_ordered_list_units[0].source_list_decoration",
            payload_value=source_list_decoration_raw,
        )
    label = label_raw.strip()
    text = text_raw.strip()
    selector = {
        "rule_id": _UK_TABLE_CELL_CHILD_LIST_INSERT_RULE_ID,
        "selector_mode": "row_column_ordered_list_child",
        "target_ref": t_str,
        "original_target": legal_address_identity_token(target),
        "containing_target": legal_address_identity_token(parent_target),
        **table_entry_instruction,
    }
    _append_uk_effect_lowering_observation(
        lowering_rejections_out,
        rule_id=_UK_TABLE_CELL_CHILD_LIST_INSERT_RULE_ID,
        family="source_table_elaboration",
        reason_code="explicit_table_cell_child_list_anchor",
        reason=(
            "UK table-cell child-list insertion lowered as a bounded mutation "
            "inside one source-named table row, column, and ordered-list child."
        ),
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        detail=selector,
    )
    payload_node = IRNode(
        kind=IRNodeKind.ITEM,
        label=label,
        text=text,
        attrs={
            "source_rule_id": "uk_table_cell_child_list_insert_payload",
            "source_list_type": source_list_type_raw,
            "source_list_decoration": source_list_decoration_raw,
        },
    )
    return UKTableLoweringResult(
        handled=True,
        op=_build_table_payload_op(
            effect=effect,
            sequence=sequence,
            target=parent_target,
            payload=payload_node,
            effect_witness=effect_witness,
            extraction_witness=extraction_witness,
            original_targets_str=original_targets_str,
            t_str=t_str,
            provenance_note=(
                f"{_NOTE_TABLE_CELL_CHILD_LIST_INSERT_SELECTOR}"
                f"{json.dumps(selector, ensure_ascii=False)}"
            ),
            witness_rule_id=_UK_TABLE_CELL_CHILD_LIST_INSERT_RULE_ID,
        ),
    )


def try_lower_repeal_table_effect(
    *,
    effect: UKEffectRecord,
    t_str: str,
    target: LegalAddress,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    source_root: ET._Element | None,
    sequence: int,
    effect_witness: UKEffectWitness,
    extraction_witness: UKProvisionExtractionWitness,
    original_targets_str: list[str],
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> UKTableBatchLoweringResult:
    if not _is_repeal_table_effect_type_candidate(effect.effect_type):
        return UKTableBatchLoweringResult(handled=False)
    unmapped_affected_class = _uk_unmapped_affected_class_detail(effect)
    if unmapped_affected_class is not None and (
        lowering_rejections_out is None
        or not any(
            isinstance(row, dict)
            and row.get("rule_id") == "uk_effect_repeal_table_affected_class_unmapped"
            and row.get("effect_id") == effect.effect_id
            for row in lowering_rejections_out
        )
    ):
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id="uk_effect_repeal_table_affected_class_unmapped",
            family="source_repeal_table_elaboration",
            reason_code="affected_class_slug_unresolved",
            reason=(
                "UK repeal-table matching could not derive a document-type slug "
                "from the affected class or URI. The generic short-citation "
                "prefilter is withheld; title/year evidence may still prove the "
                "source row, but no guessed class slug is allowed."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail=unmapped_affected_class,
        )
    pseudo_definition_parent_target = _uk_definition_pseudo_parent_target(target)
    if pseudo_definition_parent_target is not None:
        pseudo_definition_text_repeal = _uk_table_driven_repeal_table_quoted_words_text_repeal(
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            source_root=source_root,
            target=pseudo_definition_parent_target,
            allow_structural_definition_entry=True,
        )
        if (
            pseudo_definition_text_repeal.recognized
            and pseudo_definition_text_repeal.original
            and pseudo_definition_text_repeal.rule_id
            == _UK_REPEAL_TABLE_DEFINITION_ENTRY_TEXT_REPEAL_RULE_ID
        ):
            pseudo_definition_originals = (
                pseudo_definition_text_repeal.original,
                *pseudo_definition_text_repeal.additional_originals,
            )
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id=_UK_REPEAL_TABLE_DEFINITION_ENTRY_TEXT_REPEAL_RULE_ID,
                family="source_repeal_table_elaboration",
                reason_code="unique_repeal_table_extent_row_definition_entry_from_pseudo_target",
                reason=(
                    "UK repeal-table source row matched the affected Act and "
                    "owning provision exactly, the feed target used a pseudo "
                    "definition child path, and the extent cell explicitly "
                    "names the definition entry; lowering emits a bounded "
                    "definition-entry text delete instead of structurally "
                    "repealing the pseudo path."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "target_ref": t_str,
                    "original_target": legal_address_identity_token(target),
                    "target": legal_address_identity_token(pseudo_definition_parent_target),
                    "table_index": pseudo_definition_text_repeal.table_index,
                    "row_text": pseudo_definition_text_repeal.row_text,
                    "enactment_cell": pseudo_definition_text_repeal.enactment_cell,
                    "extent_cell": pseudo_definition_text_repeal.extent_cell,
                    "enactment_match_basis": (
                        pseudo_definition_text_repeal.enactment_match_basis
                    ),
                    "original": pseudo_definition_text_repeal.original,
                    "originals": pseudo_definition_originals,
                    "occurrence": pseudo_definition_text_repeal.occurrence,
                    "end_occurrence": pseudo_definition_text_repeal.end_occurrence,
                    **(
                        pseudo_definition_text_repeal.source_group_scope.as_detail()
                        if pseudo_definition_text_repeal.source_group_scope is not None
                        else {}
                    ),
                    **(
                        pseudo_definition_text_repeal.source_comment_witness.as_detail()
                        if pseudo_definition_text_repeal.source_comment_witness is not None
                        else {}
                    ),
                    **(
                        pseudo_definition_text_repeal.source_target_recovery.as_detail()
                        if pseudo_definition_text_repeal.source_target_recovery is not None
                        else {}
                    ),
                },
            )
            return UKTableBatchLoweringResult(
                handled=True,
                ops=_build_repeal_table_text_ops(
                    effect=effect,
                    sequence=sequence,
                    target=(
                        pseudo_definition_text_repeal.replay_target
                        or pseudo_definition_parent_target
                    ),
                    originals=pseudo_definition_originals,
                    occurrence=pseudo_definition_text_repeal.occurrence,
                    end_occurrence=pseudo_definition_text_repeal.end_occurrence,
                    rule_id=_UK_REPEAL_TABLE_DEFINITION_ENTRY_TEXT_REPEAL_RULE_ID,
                    effect_witness=effect_witness,
                    extraction_witness=extraction_witness,
                    original_targets_str=original_targets_str,
                    t_str=t_str,
                ),
            )
        if pseudo_definition_text_repeal.recognized:
            _append_uk_effect_lowering_rejection(
                lowering_rejections_out,
                rule_id=f"{_UK_REPEAL_TABLE_DEFINITION_ENTRY_TEXT_REPEAL_RULE_ID}_unresolved",
                family="source_repeal_table_elaboration",
                reason_code=pseudo_definition_text_repeal.reason_code,
                reason=(
                    "UK repeal-table source exposed a pseudo definition "
                    "target, but the source table did not uniquely name a "
                    "definition entry in the owning provision."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "target_ref": t_str,
                    "original_target": legal_address_identity_token(target),
                    "target": legal_address_identity_token(pseudo_definition_parent_target),
                    "match_count": pseudo_definition_text_repeal.match_count,
                },
            )
            return UKTableBatchLoweringResult(handled=True)

    parent_child_text_split = _uk_table_driven_repeal_table_parent_child_text_repeal_split(
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        source_root=source_root,
        target=target,
    )
    if (
        parent_child_text_split.recognized
        and parent_child_text_split.match_count == 1
        and parent_child_text_split.parent_target is not None
        and parent_child_text_split.structural_target is not None
        and parent_child_text_split.text_selectors
    ):
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=_UK_REPEAL_TABLE_PARENT_CHILD_TEXT_REPEAL_SPLIT_RULE_ID,
            family="source_repeal_table_elaboration",
            reason_code=parent_child_text_split.reason_code,
            reason=(
                "UK repeal-table source row matched the affected parent "
                "provision, explicitly named a child structural repeal, "
                "and supplied bounded local text deletions; lowering emits "
                "separate typed operations so the parent feed target is not "
                "silently escalated or ignored."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": t_str,
                "target": legal_address_identity_token(target),
                "text_target": legal_address_identity_token(parent_child_text_split.parent_target),
                "structural_target": legal_address_identity_token(parent_child_text_split.structural_target),
                "text_selectors": parent_child_text_split.text_selectors,
                "table_index": parent_child_text_split.table_index,
                "row_text": parent_child_text_split.row_text,
                "enactment_cell": parent_child_text_split.enactment_cell,
                "extent_cell": parent_child_text_split.extent_cell,
                "enactment_match_basis": (
                    parent_child_text_split.enactment_match_basis
                ),
            },
        )
        return UKTableBatchLoweringResult(
            handled=True,
            ops=(
                *_build_repeal_table_text_ops(
                    effect=effect,
                    sequence=sequence,
                    target=parent_child_text_split.parent_target,
                    originals=parent_child_text_split.text_selectors,
                    occurrence=0,
                    end_occurrence=0,
                    rule_id=_UK_REPEAL_TABLE_PARENT_CHILD_TEXT_REPEAL_SPLIT_RULE_ID,
                    effect_witness=effect_witness,
                    extraction_witness=extraction_witness,
                    original_targets_str=original_targets_str,
                    t_str=t_str,
                    op_id_suffix="_text_repeal",
                ),
                _build_table_structural_repeal_op(
                    effect=effect,
                    sequence=sequence,
                    target=parent_child_text_split.structural_target,
                    effect_witness=effect_witness,
                    extraction_witness=extraction_witness,
                    original_targets_str=original_targets_str,
                    t_str=t_str,
                    witness_rule_id=_UK_REPEAL_TABLE_PARENT_CHILD_TEXT_REPEAL_SPLIT_RULE_ID,
                    op_id_suffix="_structural_repeal",
                ),
            ),
        )
    if parent_child_text_split.recognized:
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id=f"{_UK_REPEAL_TABLE_PARENT_CHILD_TEXT_REPEAL_SPLIT_RULE_ID}_unresolved",
            family="source_repeal_table_elaboration",
            reason_code=parent_child_text_split.reason_code,
            reason=(
                "UK repeal-table source appeared to name child and text "
                "repeals under a parent feed target, but did not resolve "
                "to one bounded row."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": t_str,
                "target": legal_address_identity_token(target),
                "match_count": parent_child_text_split.match_count,
            },
        )
        return UKTableBatchLoweringResult(handled=True)

    repeal_table_structural_repeal = _uk_table_driven_repeal_table_structural_repeal(
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        source_root=source_root,
        target=target,
    )
    if repeal_table_structural_repeal.recognized and repeal_table_structural_repeal.match_count == 1:
        reason_code = (
            repeal_table_structural_repeal.reason_code
            or "unique_repeal_table_extent_row_structural_repeal"
        )
        if reason_code == "mixed_structural_and_word_repeal_split":
            parent_target = dc_replace(
                target,
                path=target.path[:-1],
                special=None,
                ordinals=tuple(
                    (index, ordinal)
                    for index, ordinal in target.ordinals
                    if index < len(target.path) - 1
                ),
            )
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id="uk_effect_repeal_table_mixed_structural_word_repeal_split",
                family="source_repeal_table_elaboration",
                reason_code=reason_code,
                reason=(
                    "UK repeal-table source row explicitly names both a "
                    "structural target and an adjacent word deletion; lowering "
                    "emits separate typed operations so each mutation boundary "
                    "remains owned."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "target_ref": t_str,
                    "target": legal_address_identity_token(target),
                    "text_target": legal_address_identity_token(parent_target),
                    "text_selector": repeal_table_structural_repeal.mixed_word_selector,
                    "table_index": repeal_table_structural_repeal.table_index,
                    "row_text": repeal_table_structural_repeal.row_text,
                    "enactment_cell": repeal_table_structural_repeal.enactment_cell,
                    "extent_cell": repeal_table_structural_repeal.extent_cell,
                    "enactment_match_basis": repeal_table_structural_repeal.enactment_match_basis,
                },
            )
            return UKTableBatchLoweringResult(
                handled=True,
                ops=(
                    *_build_repeal_table_text_ops(
                        effect=effect,
                        sequence=sequence,
                        target=parent_target,
                        originals=(repeal_table_structural_repeal.mixed_word_selector,),
                        occurrence=0,
                        end_occurrence=0,
                        rule_id="uk_effect_repeal_table_mixed_structural_word_repeal_split",
                        effect_witness=effect_witness,
                        extraction_witness=extraction_witness,
                        original_targets_str=original_targets_str,
                        t_str=t_str,
                        op_id_suffix="_text_repeal",
                    ),
                    _build_table_structural_repeal_op(
                        effect=effect,
                        sequence=sequence,
                        target=target,
                        effect_witness=effect_witness,
                        extraction_witness=extraction_witness,
                        original_targets_str=original_targets_str,
                        t_str=t_str,
                        witness_rule_id=(
                            "uk_effect_repeal_table_mixed_structural_word_repeal_split"
                        ),
                        op_id_suffix="_structural_repeal",
                    ),
                ),
            )
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=repeal_table_structural_repeal.rule_id,
            family="source_repeal_table_elaboration",
            reason_code=reason_code,
            reason=(
                "UK repeal-table source row matched the affected Act and "
                "provision exactly, and its extent cell names a whole "
                "provision repeal; lowering emits a typed exact-target "
                "repeal instead of replaying the broad repeal schedule."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": t_str,
                "target": legal_address_identity_token(target),
                "table_index": repeal_table_structural_repeal.table_index,
                "row_text": repeal_table_structural_repeal.row_text,
                "enactment_cell": repeal_table_structural_repeal.enactment_cell,
                "extent_cell": repeal_table_structural_repeal.extent_cell,
                "enactment_match_basis": repeal_table_structural_repeal.enactment_match_basis,
                "split_from_mixed_extent_row": reason_code
                in {
                    "mixed_structural_and_word_repeal_split_structural_target",
                    "mixed_structural_and_definition_repeal_split_structural_target",
                    "flat_mixed_structural_and_word_repeal_split_structural_target",
                    "flat_mixed_structural_and_definition_repeal_split_structural_target",
                },
            },
        )
        return UKTableBatchLoweringResult(
            handled=True,
            ops=(
                _build_table_structural_repeal_op(
                    effect=effect,
                    sequence=sequence,
                    target=target,
                    effect_witness=effect_witness,
                    extraction_witness=extraction_witness,
                    original_targets_str=original_targets_str,
                    t_str=t_str,
                    witness_rule_id=repeal_table_structural_repeal.rule_id,
                ),
            ),
        )
    if repeal_table_structural_repeal.recognized:
        broad_container_address = repeal_table_structural_repeal.broad_container_address
        if (
            repeal_table_structural_repeal.reason_code
            == "broad_container_repeal_requires_grouped_feed_compilation"
            and broad_container_address is not None
            and _uk_target_is_descendant_of_broad_container(
                target, broad_container_address
            )
        ):
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id=UK_EFFECT_BROAD_CONTAINER_REPEAL_TABLE_FEED_DESCENDANT_REPEAL,
                family="source_repeal_table_elaboration",
                reason_code="broad_container_repeal_table_feed_descendant_derived",
                reason=(
                    "UK repeal-table source names a whole container repeal and "
                    "the feed row explicitly targets a descendant inside that "
                    "container; lowering emits a source-backed structural repeal "
                    "of the feed target without requiring a unique exact row match."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "target_ref": t_str,
                    "target": legal_address_identity_token(target),
                    "table_index": repeal_table_structural_repeal.table_index,
                    "row_text": repeal_table_structural_repeal.row_text,
                    "enactment_cell": repeal_table_structural_repeal.enactment_cell,
                    "extent_cell": repeal_table_structural_repeal.extent_cell,
                    "enactment_match_basis": repeal_table_structural_repeal.enactment_match_basis,
                    "broad_container_target": legal_address_identity_token(
                        broad_container_address
                    ),
                    "broad_container_address": legal_address_identity_token(
                        broad_container_address
                    ),
                },
            )
            return UKTableBatchLoweringResult(
                handled=True,
                ops=(
                    _build_table_structural_repeal_op(
                        effect=effect,
                        sequence=sequence,
                        target=target,
                        effect_witness=effect_witness,
                        extraction_witness=extraction_witness,
                        original_targets_str=original_targets_str,
                        t_str=t_str,
                        witness_rule_id=UK_EFFECT_BROAD_CONTAINER_REPEAL_TABLE_FEED_DESCENDANT_REPEAL,
                    ),
                ),
            )
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id=f"{repeal_table_structural_repeal.rule_id}_unresolved",
            family="source_repeal_table_elaboration",
            reason_code=repeal_table_structural_repeal.reason_code,
            reason=(
                "UK repeal-table source could not be resolved to one "
                "exact structural extent row for the affected target."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": t_str,
                "target": legal_address_identity_token(target),
                "match_count": repeal_table_structural_repeal.match_count,
                "table_index": repeal_table_structural_repeal.table_index,
                "row_text": repeal_table_structural_repeal.row_text,
                "enactment_cell": repeal_table_structural_repeal.enactment_cell,
                "extent_cell": repeal_table_structural_repeal.extent_cell,
                "enactment_match_basis": repeal_table_structural_repeal.enactment_match_basis,
                "broad_container_target": repeal_table_structural_repeal.broad_container_target,
            },
        )
        return UKTableBatchLoweringResult(handled=True)

    repeal_table_text_repeal = _uk_table_driven_repeal_table_quoted_words_text_repeal(
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        source_root=source_root,
        target=target,
    )
    if repeal_table_text_repeal.recognized and repeal_table_text_repeal.original:
        repeal_table_rule_id = repeal_table_text_repeal.rule_id
        if repeal_table_rule_id == _UK_REPEAL_TABLE_DEFINITION_ENTRY_TEXT_REPEAL_RULE_ID:
            reason_code = "unique_repeal_table_extent_row_definition_entry"
            reason = (
                "UK repeal-table source row matched the affected Act and "
                "provision exactly, and its extent cell names a definition "
                "entry repeal; lowering emits definition-entry text deletes "
                "instead of replaying the broad repeal schedule."
            )
        elif repeal_table_rule_id == _UK_REPEAL_TABLE_DEFINITION_CHILD_TEXT_REPEAL_RULE_ID:
            reason_code = "unique_repeal_table_extent_row_definition_child"
            reason = (
                "UK repeal-table source row matched the affected Act and "
                "provision exactly, and its extent cell names definition "
                "child repeals; lowering emits definition-child text deletes "
                "instead of replaying the broad repeal schedule."
            )
        elif repeal_table_rule_id == _UK_REPEAL_TABLE_SENTENCE_TEXT_REPEAL_RULE_ID:
            reason_code = "unique_repeal_table_extent_row_sentence"
            reason = (
                "UK repeal-table source row matched the affected Act and "
                "provision exactly, and its extent cell names an ordinal "
                "sentence repeal; lowering emits a sentence text delete "
                "instead of replaying the broad repeal schedule."
            )
        elif repeal_table_rule_id == _UK_REPEAL_TABLE_COLUMN_ENTRY_TEXT_REPEAL_RULE_ID:
            reason_code = "unique_repeal_table_extent_row_column_entry"
            reason = (
                "UK repeal-table source row matched the affected Act and "
                "provision exactly, and its extent cell names one table-column "
                "entry repeal; lowering emits a table-cell text delete instead "
                "of replaying the broad repeal schedule."
            )
        elif repeal_table_rule_id == _UK_REPEAL_TABLE_GROUPED_COLUMN_ENTRY_TEXT_REPEAL_RULE_ID:
            reason_code = "source_proved_grouped_repeal_table_column_entries"
            reason = (
                "The affecting Act's addressed amendment node supplies an "
                "exact first/second-column witness for an enumerated repeal-table "
                "entry list; lowering emits one text delete per source-listed "
                "entry while preserving the source grammar and column witness."
            )
        elif repeal_table_rule_id == _UK_REPEAL_TABLE_SOURCE_ENTRY_TEXT_REPEAL_RULE_ID:
            reason_code = "source_list_entry_instruction_text_patch"
            reason = (
                "The affecting Act's addressed child and parent instruction name "
                "one table entry to omit; lowering emits a source-owned text delete "
                "whose replay resolver must prove one unique live cell."
            )
        elif repeal_table_rule_id == _UK_REPEAL_TABLE_REFERENCE_TEXT_REPEAL_RULE_ID:
            reason_code = "unique_repeal_table_extent_row_reference"
            reason = (
                "UK repeal-table source row matched the affected Act and "
                "provision exactly, and its extent cell names one singular "
                "reference repeal; lowering emits a text delete for the named "
                "reference instead of replaying the broad repeal schedule."
            )
        elif repeal_table_rule_id == _UK_FLAT_REPEAL_SCHEDULE_QUOTED_WORDS_TEXT_REPEAL_RULE_ID:
            reason_code = "unique_flat_repeal_schedule_quoted_words"
            reason = (
                "UK flattened repeal-schedule source names the affected Act, "
                "target provision, and one quoted word-level repeal; lowering "
                "emits a text delete instead of replaying the broad repeal schedule."
            )
        else:
            reason_code = "unique_repeal_table_extent_row_quoted_words"
            reason = (
                "UK repeal-table source row matched the affected Act and "
                "provision exactly, and its extent cell names a quoted "
                "word-level repeal; lowering emits a text delete instead "
                "of replaying the broad repeal schedule."
            )
        repeal_table_originals = (
            repeal_table_text_repeal.original,
            *repeal_table_text_repeal.additional_originals,
        )
        repeal_table_target = repeal_table_text_repeal.replay_target or target
        repeal_table_selector = repeal_table_text_repeal.table_cell_selector
        # Repeal-table rows can carry the explicit feed pseudo-target
        # ``section:98/subsection:table`` while the enacted IR stores the table
        # below a real subsection/container.  Preserve that source-named
        # carrier as typed selector metadata.  Replay is then allowed to look
        # only below the explicit parent and must still prove one unique table
        # and one exact cell preimage; it never broadens an ordinary target.
        if (
            repeal_table_selector is not None
            and repeal_table_target.path
            and str(repeal_table_target.path[-1][1] or "").casefold() == "table"
        ):
            table_marker_parent = repeal_table_target.parent()
            if table_marker_parent is not None:
                repeal_table_selector = {
                    **repeal_table_selector,
                    "allow_unique_descendant_table": True,
                    "table_marker_parent_target": str(table_marker_parent),
                    "table_carrier_recovery_rule": (
                        "uk_replay_table_carrier_anchor_filtered_descendant_table"
                    ),
                }
        if repeal_table_selector is not None:
            repeal_table_selector = bind_uk_table_cell_selector_source_witness(
                repeal_table_selector
            )
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=repeal_table_rule_id,
            family="source_repeal_table_elaboration",
            reason_code=reason_code,
            reason=reason,
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": t_str,
                "target": legal_address_identity_token(target),
                "table_index": repeal_table_text_repeal.table_index,
                "row_text": repeal_table_text_repeal.row_text,
                "enactment_cell": repeal_table_text_repeal.enactment_cell,
                "extent_cell": repeal_table_text_repeal.extent_cell,
                "enactment_match_basis": repeal_table_text_repeal.enactment_match_basis,
                "original": repeal_table_text_repeal.original,
                "originals": repeal_table_originals,
                "occurrence": repeal_table_text_repeal.occurrence,
                "end_occurrence": repeal_table_text_repeal.end_occurrence,
                **(
                    {"table_cell_selector": repeal_table_selector}
                    if repeal_table_selector is not None
                    else {}
                ),
                **(
                    repeal_table_text_repeal.source_group_scope.as_detail()
                    if repeal_table_text_repeal.source_group_scope is not None
                    else {}
                ),
                **(
                    repeal_table_text_repeal.source_comment_witness.as_detail()
                    if repeal_table_text_repeal.source_comment_witness is not None
                    else {}
                ),
                **(
                    repeal_table_text_repeal.source_target_recovery.as_detail()
                    if repeal_table_text_repeal.source_target_recovery is not None
                    else {}
                ),
            },
        )
        provenance_note = (
            f"{_NOTE_TABLE_CELL_SELECTOR}"
            f"{json.dumps(repeal_table_selector, ensure_ascii=False)}"
            if repeal_table_selector is not None
            else ""
        )
        provenance_notes: tuple[str, ...] = ()
        if repeal_table_selector is not None:
            provenance_notes = tuple(
                (
                    f"{_NOTE_TABLE_CELL_SELECTOR}"
                    f"{json.dumps({**repeal_table_selector, 'match_text': original, 'text_patch_original': original}, ensure_ascii=False)}"
                )
                for original in repeal_table_originals
            )
        return UKTableBatchLoweringResult(
            handled=True,
            ops=_build_repeal_table_text_ops(
                effect=effect,
                sequence=sequence,
                target=_uk_contextual_word_repeal_text_target(
                    repeal_table_target,
                    originals=repeal_table_originals,
                ),
                originals=repeal_table_originals,
                occurrence=repeal_table_text_repeal.occurrence,
                end_occurrence=repeal_table_text_repeal.end_occurrence,
                rule_id=repeal_table_rule_id,
                effect_witness=effect_witness,
                extraction_witness=extraction_witness,
                original_targets_str=original_targets_str,
                t_str=t_str,
                provenance_note=provenance_note,
                provenance_notes=provenance_notes,
            ),
        )
    if repeal_table_text_repeal.recognized:
        reason = (
            "UK repeal-table source names a sentence deletion for the affected target, "
            "but UK replay does not yet have a typed sentence-delete selector for this lane."
            if repeal_table_text_repeal.reason_code == "sentence_repeal_requires_sentence_selector"
            else (
                "UK repeal-table source could not be resolved to one "
                "bounded quoted-words extent row for the affected target."
            )
        )
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id=f"{_UK_REPEAL_TABLE_QUOTED_WORDS_TEXT_REPEAL_RULE_ID}_unresolved",
            family="source_repeal_table_elaboration",
            reason_code=repeal_table_text_repeal.reason_code,
            reason=reason,
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": t_str,
                "target": legal_address_identity_token(target),
                "match_count": repeal_table_text_repeal.match_count,
                "table_index": repeal_table_text_repeal.table_index,
                "row_text": repeal_table_text_repeal.row_text,
                "enactment_cell": repeal_table_text_repeal.enactment_cell,
                "extent_cell": repeal_table_text_repeal.extent_cell,
                "enactment_match_basis": repeal_table_text_repeal.enactment_match_basis,
                **(
                    repeal_table_text_repeal.source_group_scope.as_detail()
                    if repeal_table_text_repeal.source_group_scope is not None
                    else {}
                ),
                **(
                    repeal_table_text_repeal.source_comment_witness.as_detail()
                    if repeal_table_text_repeal.source_comment_witness is not None
                    else {}
                ),
                **(
                    repeal_table_text_repeal.source_target_recovery.as_detail()
                    if repeal_table_text_repeal.source_target_recovery is not None
                    else {}
                ),
            },
        )
        return UKTableBatchLoweringResult(handled=True)
    return UKTableBatchLoweringResult(handled=False)


def try_lower_table_column_entry_omission(
    *,
    effect: UKEffectRecord,
    t_str: str,
    target: LegalAddress,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    source_root: ET._Element | None,
    sequence: int,
    effect_witness: UKEffectWitness,
    extraction_witness: UKProvisionExtractionWitness,
    original_targets_str: list[str],
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> UKTableBatchLoweringResult:
    effect_type_lower = str(effect.effect_type or "").lower()
    extracted_text_lower = str(extracted_text or "").lower()
    if not any(term in effect_type_lower for term in ("omit", "repeal")) and not any(
        term in extracted_text_lower for term in ("omit", "repeal")
    ):
        return UKTableBatchLoweringResult(handled=False)
    selector = _uk_table_column_entry_omission_text_patch_claim(
        target_ref=t_str,
        target=target,
        extracted_text=extracted_text,
        extracted_el=extracted_el,
        source_root=source_root,
    )
    if selector is None:
        return UKTableBatchLoweringResult(handled=False)
    rule_id = str(selector.get("rule_id") or _UK_TABLE_COLUMN_ENTRY_OMISSION_TEXT_RULE_ID)
    table_marker_parent = _uk_parent_target_before_table_marker(target)
    parent_target = (
        table_marker_parent
        if table_marker_parent is not None
        else (
            target
            if bool(selector.get("source_names_containing_target"))
            or "table" in " ".join((t_str, str(target))).lower()
            else None
        )
    )
    if parent_target is None:
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id=rule_id,
            family="source_table_elaboration",
            reason_code="table_marker_parent_missing",
            reason=(
                "UK source explicitly omits a single table-column entry, but "
                "the affected target could not be reduced to a containing "
                "provision for table-cell replay."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": t_str,
                "target": legal_address_identity_token(target),
                **selector,
            },
        )
        return UKTableBatchLoweringResult(handled=True)
    if (
        table_marker_parent is not None
        or "table" in t_str.lower()
        or bool(selector.get("source_names_containing_target"))
    ):
        selector = {
            **selector,
            "allow_unique_descendant_table": True,
            "table_marker_parent_target": legal_address_identity_token(parent_target),
            "table_carrier_recovery_rule": "uk_replay_table_carrier_anchor_filtered_descendant_table",
        }
    selector = bind_uk_table_cell_selector_source_witness(selector)
    _append_uk_effect_lowering_observation(
        lowering_rejections_out,
        rule_id=rule_id,
        family="source_table_elaboration",
        reason_code="explicit_table_column_entry_omission_selector",
        reason=(
            "UK source explicitly omits a single entry in a named table column. "
            "Lowering emits a table-cell text delete and replay must resolve "
            "one full-cell preimage before mutating text."
        ),
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        detail={
            "target_ref": t_str,
            "original_target": legal_address_identity_token(target),
            "containing_target": legal_address_identity_token(parent_target),
            **selector,
        },
    )
    return UKTableBatchLoweringResult(
        handled=True,
        ops=_build_repeal_table_text_ops(
            effect=effect,
            sequence=sequence,
            target=parent_target,
            originals=(str(selector["match_text"]),),
            occurrence=0,
            end_occurrence=0,
            rule_id=rule_id,
            effect_witness=effect_witness,
            extraction_witness=extraction_witness,
            original_targets_str=original_targets_str,
            t_str=t_str,
            provenance_note=(
                f"{_NOTE_TABLE_CELL_SELECTOR}{json.dumps(selector, ensure_ascii=False)}"
            ),
        ),
    )


def prepare_table_cell_text_patch_context(
    *,
    effect: UKEffectRecord,
    t_str: str,
    target: LegalAddress,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    source_root: ET._Element | None,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> UKTableCellContext:
    table_cell_selector = _uk_table_entry_inline_text_selector(
        target_ref=t_str,
        target=target,
        extracted_text=extracted_text,
        extracted_el=extracted_el,
        source_root=source_root,
    )
    if table_cell_selector is None:
        table_cell_selector = _uk_table_column_text_patch_selector(
            target_ref=t_str,
            target=target,
            extracted_text=extracted_text,
        )
    source_carried_table_entry_paragraph_substitution = (
        _source_carried_table_entry_paragraph_substitution(
            extracted_el=extracted_el,
            source_root=source_root,
            extracted_text=extracted_text,
            target_ref=t_str,
            target=target,
        )
        if table_cell_selector is None
        else None
    )
    if source_carried_table_entry_paragraph_substitution is not None:
        table_cell_selector = dict(
            source_carried_table_entry_paragraph_substitution["table_cell_selector"]
        )
    if table_cell_selector is None:
        embedded_table_structural_substitution = _uk_embedded_table_payload_structural_substitution(
            target_ref=t_str,
            target=target,
            extracted_text=extracted_text,
        )
        if embedded_table_structural_substitution is not None:
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id=_UK_EMBEDDED_TABLE_STRUCTURAL_SUBSTITUTION_RULE_ID,
                family="source_table_elaboration",
                reason_code="embedded_table_belongs_to_structural_substitution_payload",
                reason=(
                    "UK source text contains table words inside a structural "
                    "substitution payload; lowering preserves the structural "
                    "substitution path instead of treating the embedded "
                    "payload table as a standalone table-entry instruction."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail=embedded_table_structural_substitution,
            )
            return UKTableCellContext(handled=False, target=target)
        embedded_table_structural_insertion = _uk_embedded_table_payload_structural_insertion(
            target_ref=t_str,
            target=target,
            extracted_text=extracted_text,
        )
        if embedded_table_structural_insertion is not None:
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id=_UK_EMBEDDED_TABLE_STRUCTURAL_INSERTION_RULE_ID,
                family="source_table_elaboration",
                reason_code="embedded_table_belongs_to_structural_insertion_payload",
                reason=(
                    "UK source text contains table words inside a structural "
                    "insertion payload; lowering preserves the structural "
                    "insertion path instead of treating embedded payload text as "
                    "a standalone table-entry instruction."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail=embedded_table_structural_insertion,
            )
            return UKTableCellContext(handled=False, target=target)
        table_entry_instruction = _uk_broad_table_entry_instruction(
            target_ref=t_str,
            target=target,
            extracted_text=extracted_text,
            extracted_el=extracted_el,
            source_root=source_root,
            effect_type=effect.effect_type,
        )
        if table_entry_instruction:
            _append_uk_effect_lowering_rejection(
                lowering_rejections_out,
                rule_id=_UK_TABLE_ENTRY_INSTRUCTION_REJECTED_RULE_ID,
                family="source_table_elaboration",
                reason_code="table_entry_instruction_without_cell_target",
                reason=(
                    "UK source instruction targets a table entry or column, "
                    "but effect metadata names only a broader provision; "
                    "lowering must not replay it as a host repeal/replace."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail=table_entry_instruction,
            )
            return UKTableCellContext(handled=True, target=target)
        return UKTableCellContext(handled=False, target=target)

    # The selector parser owns the source citation.  Carry only its typed
    # singular stem forward; replay remains responsible for delimiter and
    # uniqueness checks against the live table state.
    table_cell_selector = bind_uk_table_cell_selector_source_witness(
        table_cell_selector
    )
    selector_rule_id = str(table_cell_selector.get("rule_id") or _UK_TABLE_ENTRY_INLINE_TEXT_RULE_ID)
    selector_mode = str(table_cell_selector.get("selector_mode") or "")
    table_marker_parent = _uk_parent_target_before_table_marker(target)
    parent_target = (
        target
        if (
            selector_mode in {
                "unique_column_text",
                "unique_entry_cell",
                "unique_table_text",
                "unique_relating_cells",
            }
            or (
                selector_mode == "unique_relating_cell"
                and bool(table_cell_selector.get("source_names_containing_target"))
            )
        )
        and table_marker_parent is None
        else table_marker_parent
    )
    # Relating-cell/relating-text selectors carry their own anchor (a quoted
    # entry label plus a column index) extracted from the source instruction.
    # When the effect metadata names only a broader table-owning container
    # (e.g. ``Sch. 1 Pt. 2``) and there is no inline table marker to peel off,
    # the container itself is the provision that holds the table. Anchor the
    # cell replay at the container and let replay resolve the unique descendant
    # table by the relating anchor — if the container holds more than one table
    # and the anchor does not disambiguate, replay leaves it as typed residue
    # (``table_not_unique``) rather than mutating the wrong cell.
    _RELATING_TABLE_OWNER_LEAF_KINDS = {
        "schedule",
        "part",
        "chapter",
        "section",
        "subsection",
        "paragraph",
        "subparagraph",
    }
    relating_anchor_descendant_recovery = (
        parent_target is None
        and table_marker_parent is None
        and selector_mode
        in {"unique_relating_cell", "unique_relating_text", "unique_relating_cells"}
        and _addr_leaf_kind(target) in _RELATING_TABLE_OWNER_LEAF_KINDS
        # If the source names an explicit carrier provision that was not the
        # affected target, the table lives under that other provision; falling
        # back to the target's own descendant table would mutate the wrong
        # cell, so leave it blocked rather than recovering.
        and not (
            source_names_explicit_table_carrier_provision(str(extracted_text or ""))
            and not bool(table_cell_selector.get("source_names_containing_target"))
        )
    )
    if relating_anchor_descendant_recovery:
        parent_target = target
    if (
        parent_target is not None
        and selector_mode
        in {
            "unique_column_text",
            "unique_relating_cell",
            "unique_table_text",
            "unique_relating_text",
            "unique_relating_cells",
        }
        and (
            "table" in t_str.lower()
            or table_cell_selector.get("source_context") == "metadata_target_column_only"
            or relating_anchor_descendant_recovery
            # The source-parent parser has already proved that the source
            # names this exact affected provision (for example, ``In section
            # 98 ... in the first column of the Table``).  That typed carrier
            # witness is sufficient to admit the provision's one descendant
            # table; replay still rejects zero or multiple candidates.
            or bool(table_cell_selector.get("source_names_containing_target"))
        )
    ):
        table_cell_selector = {
            **table_cell_selector,
            "allow_unique_descendant_table": True,
            "table_marker_parent_target": legal_address_identity_token(parent_target),
            "table_carrier_recovery_rule": "uk_replay_table_carrier_anchor_filtered_descendant_table",
        }
    if (
        parent_target is not None
        and len(parent_target.path) >= 2
        and parent_target.path[-1] == ("subsection", "1")
        and parent_target.path[-2][0] == "section"
    ):
        table_cell_selector = {
            **table_cell_selector,
            "allow_implicit_subsection_one_table": True,
            "table_marker_parent_target": legal_address_identity_token(parent_target),
        }
        parent_target = dc_replace(
            parent_target,
            path=parent_target.path[:-1],
            ordinals=tuple(
                (index, ordinal)
                for index, ordinal in parent_target.ordinals
                if index < len(parent_target.path) - 1
            ),
        )
    if parent_target is None:
        _append_uk_effect_lowering_rejection(
            lowering_rejections_out,
            rule_id="uk_effect_table_entry_inline_text_target_unresolved",
            family="source_table_elaboration",
            reason_code="table_marker_parent_missing",
            reason=(
                "UK table-entry word effect named a table cell, but "
                "the affected target could not be reduced to a containing "
                "provision for table-cell replay."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
        detail={
            "target_ref": t_str,
            "target": legal_address_identity_token(target),
            **table_cell_selector,
        },
        )
        return UKTableCellContext(handled=True, target=target)

    _append_uk_effect_lowering_observation(
        lowering_rejections_out,
        rule_id=selector_rule_id,
        family="source_table_elaboration",
        reason_code=(
            "explicit_table_column_preimage_selector"
            if selector_mode == "unique_column_text"
            else "explicit_table_entry_preimage_selector"
            if selector_mode == "unique_table_text"
            else "explicit_table_reference_group_selector"
            if selector_rule_id == "uk_effect_table_reference_group_cells_text_patch"
            else "source_parent_table_entry_paragraph_selector"
            if selector_mode == "unique_entry_cell"
            else "explicit_table_entry_column_selector"
        ),
        reason=(
            "UK table word effect lowered as a typed table-cell text "
            "patch; replay must resolve the source-owned table cell "
            "before mutating text."
        ),
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        detail={
            "target_ref": t_str,
            "original_target": legal_address_identity_token(target),
            "containing_target": legal_address_identity_token(parent_target),
            **table_cell_selector,
        },
    )
    return UKTableCellContext(
        handled=False,
        target=parent_target,
        table_cell_selector=table_cell_selector,
        selector_rule_id=selector_rule_id,
        source_carried_table_entry_paragraph_substitution=(
            source_carried_table_entry_paragraph_substitution
        ),
    )


def _source_parent_flat_block_text_table_row_insert(
    selector: dict[str, Any],
    extracted_el: ET._Element | None,
) -> bool:
    """Return true when source-parent table lowering would invent row structure."""
    if "source_parent_id" not in selector or extracted_el is None:
        return False
    if _tag(extracted_el) != "BlockAmendment":
        return False
    if str(selector.get("source_payload_mode") or "") not in {
        "column_entry_text",
        "each_column_entry_text",
        "each_column_final_entry_text",
        "selected_columns_entry_list_rows",
    }:
        return False
    if (
        str(selector.get("source_payload_shape") or "")
        in {
            "distinct_first_second_columns_direct_list_entry",
            "coordinated_first_second_columns_direct_text",
        }
    ):
        # This exact source construction is admitted by the typed payload
        # extractor only when the BlockAmendment has one direct Text child.
        # It is therefore not an unowned flattening fallback.
        return False
    return {_tag(child) for child in list(extracted_el)} == {"Text"}


def _coordinated_first_second_columns_direct_text_payload(
    selector: dict[str, Any],
) -> IRNode:
    """Build the exact two-cell payload for the historical coordinated form.

    Finance Act 1995 Schedule 8 paragraph 50 carries the quoted row on the
    source ``P1`` and puts the first/second-column destinations in sibling
    ``P3`` clauses; there is no ``BlockAmendment`` list container to parse.
    The canonical selector has already proved the complete construction and
    extracted the quoted payload, so this narrow lane materializes only the
    two explicitly named destination cells.  It is deliberately not a
    general flat-text fallback.
    """
    raw_columns = selector.get("column_indices")
    selected_columns = _uk_require_typed_positive_selector_indices(
        raw_columns,
        field="column_indices",
    )
    if selected_columns != (1, 2):
        raise ValueError(
            "coordinated direct table entry requires exactly first and second columns"
        )
    inserted_text = str(selector.get("inserted_text") or "").strip()
    if not inserted_text:
        raise ValueError("coordinated direct table entry requires non-empty quoted text")
    cells = tuple(
        IRNode(
            kind=IRNodeKind.CELL,
            label=None,
            text=inserted_text if index in selected_columns else "",
            attrs={
                "source_rule_id": (
                    "uk_table_coordinated_first_second_columns_direct_text_cell"
                ),
                "column_index": str(index),
                "column_scope": "selected_columns",
            },
        )
        for index in range(1, max(selected_columns) + 1)
    )
    return IRNode(
        kind=IRNodeKind.ROW,
        label=None,
        text="",
        attrs={
            "source_rule_id": (
                "uk_table_coordinated_first_second_columns_direct_text_payload"
            ),
            "source_payload_shape": str(selector["source_payload_shape"]),
            "target_column_scope": "selected_columns",
            "target_column_indices": "1,2",
            "source_construct_rule_id": str(
                selector.get("source_construct_rule_id") or ""
            ),
        },
        children=cells,
    )


def _table_row_insert_payload(
    *,
    selector: dict[str, Any],
    source_row_payload: IRNode | None,
    source_table_payload: IRNode | None,
    source_column_entry_list_payload: IRNode | None,
    source_selected_columns_entry_list_payload: IRNode | None,
    source_logical_entry_group_payload: IRNode | None,
    logical_entry_group_payload: bool,
) -> IRNode:
    if str(selector.get("source_payload_mode") or "") == "table_rows":
        if source_table_payload is None:
            raise AssertionError("invariant violated: source_table_payload is not None")
        selector_mode = str(selector.get("selector_mode") or "")
        return dc_replace(
            source_table_payload,
            attrs={
                **dict(source_table_payload.attrs or {}),
                "source_rule_id": "uk_table_entry_group_insert_payload"
                if selector_mode in {"entry_group_heading", "column_entry"}
                or selector_mode == "relating_entry"
                else "uk_table_final_entry_insert_payload"
                if selector_mode == "table_final_entry"
                else "uk_table_row_number_insert_payload"
                if selector_mode == "row_number"
                else "uk_table_entry_label_insert_payload",
                "anchor_direction": str(selector["direction"]),
                **(
                    {
                        "relating_text": str(selector["relating_text"]),
                    }
                    if selector_mode
                    in {
                        "entry_group_heading",
                        "column_entry",
                        "relating_entry",
                        "table_final_entry",
                    }
                    else {
                        "row_number": str(selector["row_number"]),
                    }
                    if selector_mode == "row_number"
                    else {
                        "anchor_entry_label": str(selector["anchor_entry_label"]),
                    }
                ),
            },
        )
    if str(selector.get("source_payload_mode") or "") == "column_entry_list_rows":
        if source_column_entry_list_payload is None:
            raise AssertionError("invariant violated: source_column_entry_list_payload is not None")
        return dc_replace(
            source_column_entry_list_payload,
            attrs={
                **dict(source_column_entry_list_payload.attrs or {}),
                "source_rule_id": "uk_table_column_entry_list_rows_payload",
                "anchor_direction": str(selector["direction"]),
                "relating_text": str(selector["relating_text"]),
            },
        )
    if (
        str(selector.get("source_payload_mode") or "")
        == "selected_columns_entry_list_rows"
    ):
        raw_selected_columns = selector.get("column_indices")
        selected_columns = _uk_require_typed_positive_selector_indices(
            raw_selected_columns,
            field="column_indices",
        )
        if (
            source_selected_columns_entry_list_payload is None
            and str(selector.get("source_payload_shape") or "")
            == "coordinated_first_second_columns_direct_text"
        ):
            return _coordinated_first_second_columns_direct_text_payload(selector)
        if source_selected_columns_entry_list_payload is None:
            raise AssertionError("invariant violated: source_selected_columns_entry_list_payload is not None")
        return dc_replace(
            source_selected_columns_entry_list_payload,
            attrs={
                **dict(source_selected_columns_entry_list_payload.attrs or {}),
                "source_rule_id": "uk_table_selected_columns_entry_list_rows_payload",
                "target_column_scope": "selected_columns",
                "target_column_indices": ",".join(
                    str(index) for index in selected_columns
                ),
                "relating_text": str(selector["relating_text"]),
            },
        )
    if logical_entry_group_payload:
        if source_logical_entry_group_payload is None:
            raise AssertionError("invariant violated: source_logical_entry_group_payload is not None")
        return dc_replace(
            source_logical_entry_group_payload,
            attrs={
                **dict(source_logical_entry_group_payload.attrs or {}),
                "source_rule_id": "uk_table_entry_logical_group_insert_payload",
                "relating_text": str(selector["relating_text"]),
                "source_context": str(selector.get("source_context") or ""),
            },
        )
    if (
        str(selector.get("selector_mode") or "") == "entry_label"
        or str(selector.get("source_payload_mode") or "") == "single_table_row"
    ):
        if source_row_payload is None:
            raise AssertionError("invariant violated: source_row_payload is not None")
        return dc_replace(
            source_row_payload,
            attrs={
                **dict(source_row_payload.attrs or {}),
                "source_rule_id": "uk_table_entry_row_insert_payload",
                **(
                    {
                        "anchor_entry_label": str(selector["anchor_entry_label"]),
                    }
                    if str(selector.get("selector_mode") or "") == "entry_label"
                    else {
                        "relating_text": str(selector["relating_text"]),
                        "source_context": str(selector.get("source_context") or ""),
                    }
                ),
            },
        )

    if str(selector.get("source_payload_mode") or "") == "each_column_entry_text":
        return IRNode(
            kind=IRNodeKind.ROW,
            label=None,
            attrs={
                "source_rule_id": "uk_table_entry_row_insert_payload",
                "target_column_scope": "each_column",
                "relating_text": str(selector["relating_text"]),
            },
            children=(
                IRNode(
                    kind=IRNodeKind.CELL,
                    label=None,
                    text=str(selector["inserted_text"]),
                    attrs={
                        "source_rule_id": "uk_table_entry_row_insert_cell",
                        "column_scope": "each_column",
                    },
                ),
            ),
        )

    column_index = _uk_require_typed_positive_selector_index(
        selector.get("column_index"),
        field="column_index",
    )
    return IRNode(
        kind=IRNodeKind.ROW,
        label=None,
        attrs={
            "source_rule_id": "uk_table_entry_row_insert_payload",
            "target_column_index": str(column_index),
            "relating_text": str(selector["relating_text"]),
        },
        children=tuple(
            IRNode(
                kind=IRNodeKind.CELL,
                label=None,
                text=(str(selector["inserted_text"]) if cell_index == column_index else ""),
                attrs={
                    "source_rule_id": "uk_table_entry_row_insert_cell",
                    "column_index": str(cell_index),
                },
            )
            for cell_index in range(1, column_index + 1)
        ),
    )


def _build_table_structural_repeal_op(
    *,
    effect: UKEffectRecord,
    sequence: int,
    target: LegalAddress,
    effect_witness: UKEffectWitness,
    extraction_witness: UKProvisionExtractionWitness,
    original_targets_str: list[str],
    t_str: str,
    witness_rule_id: str,
    op_id_suffix: str = "",
) -> LegalOperation:
    src = OperationSource(
        statute_id=effect.affecting_act_id,
        title=effect.affecting_title,
        effective=effect_witness.applicability.effective_date or "",
        raw_text=extraction_witness.extracted_text,
    )
    target_expansion_witness = _uk_target_expansion_witness(
        t_str,
        [t_str],
        original_targets_str=original_targets_str,
    )
    lowered_witness = UKLoweredOperationWitness(
        op_id=f"{effect.effect_id}{op_id_suffix}",
        sequence=sequence,
        action=StructuralAction.REPEAL,
        target=target,
        payload=None,
        source=src,
        effect_witness=effect_witness,
        extraction_witness=extraction_witness,
        target_expansion_witness=target_expansion_witness,
        text_rewrite_witness=None,
        insertion_anchor_witness=None,
    )
    return LegalOperation(
        op_id=lowered_witness.op_id,
        sequence=lowered_witness.sequence,
        action=StructuralAction.REPEAL,
        target=target,
        payload=None,
        source=src,
        group_id=_uk_temporal_group_id(effect),
        provenance_tags=_uk_lowered_op_provenance_tags(lowered_witness),
        witness_rule_id=witness_rule_id,
    )


def _build_repeal_table_text_ops(
    *,
    effect: UKEffectRecord,
    sequence: int,
    target: LegalAddress,
    originals: tuple[str, ...],
    occurrence: int,
    end_occurrence: int,
    rule_id: str,
    effect_witness: UKEffectWitness,
    extraction_witness: UKProvisionExtractionWitness,
    original_targets_str: list[str],
    t_str: str,
    op_id_suffix: str = "",
    provenance_note: str = "",
    provenance_notes: tuple[str, ...] = (),
) -> tuple[LegalOperation, ...]:
    src = OperationSource(
        statute_id=effect.affecting_act_id,
        title=effect.affecting_title,
        effective=effect_witness.applicability.effective_date or "",
        raw_text=extraction_witness.extracted_text,
    )
    target_expansion_witness = _uk_target_expansion_witness(
        t_str,
        [t_str],
        original_targets_str=original_targets_str,
    )
    ops: list[LegalOperation] = []
    for original_index, original in enumerate(originals):
        fragment_subs = [
            {
                "original": original,
                "replacement": "",
                "rule_id": rule_id,
                "occurrence": str(occurrence),
                "end_occurrence": str(end_occurrence),
            }
        ]
        text_patch = TextPatchSpec(
            kind=TextPatchKindEnum.DELETE,
            selector=TextSelector(
                match_text=original,
                occurrence=occurrence,
                end_occurrence=end_occurrence,
            ),
        )
        text_rewrite_witness = _uk_text_rewrite_spec(
            fragment_subs=fragment_subs,
            text_patch=text_patch,
            op_text_match=original,
            op_text_replacement="",
            op_text_occurrence=occurrence,
            op_text_end_occurrence=end_occurrence,
        )
        lowered_witness = UKLoweredOperationWitness(
            op_id=(
                f"{effect.effect_id}{op_id_suffix}"
                if len(originals) == 1
                else f"{effect.effect_id}{op_id_suffix}_{original_index}"
            ),
            sequence=sequence,
            action=StructuralAction.TEXT_PATCH,
            target=target,
            payload=None,
            source=src,
            effect_witness=effect_witness,
            extraction_witness=extraction_witness,
            target_expansion_witness=target_expansion_witness,
            text_rewrite_witness=text_rewrite_witness,
            insertion_anchor_witness=None,
        )
        ops.append(
            LegalOperation(
                op_id=lowered_witness.op_id,
                sequence=lowered_witness.sequence,
                action=StructuralAction.TEXT_PATCH,
                target=target,
                payload=None,
                source=src,
                group_id=_uk_temporal_group_id(effect),
                provenance_tags=(
                    *_uk_lowered_op_provenance_tags(lowered_witness),
                    *(
                        (
                            provenance_notes[original_index]
                            if original_index < len(provenance_notes)
                            else provenance_note,
                        )
                        if provenance_notes or provenance_note
                        else ()
                    ),
                ),
                text_patch=text_patch,
                witness_rule_id=rule_id,
            )
        )
    return tuple(ops)


def _uk_contextual_word_repeal_text_target(
    target: LegalAddress,
    *,
    originals: tuple[str, ...],
) -> LegalAddress:
    """Contextual sibling-boundary word selectors replay against the parent carrier."""
    if not any(original.startswith("TEXT_WORD_") for original in originals):
        return target
    parent = target.parent()
    return parent if parent is not None else target


def _build_table_payload_op(
    *,
    effect: UKEffectRecord,
    sequence: int,
    target: LegalAddress,
    payload: IRNode,
    effect_witness: UKEffectWitness,
    extraction_witness: UKProvisionExtractionWitness,
    original_targets_str: list[str],
    t_str: str,
    provenance_note: str,
    witness_rule_id: str,
    action: StructuralAction = StructuralAction.INSERT,
) -> LegalOperation:
    src = OperationSource(
        statute_id=effect.affecting_act_id,
        title=effect.affecting_title,
        effective=effect_witness.applicability.effective_date or "",
        raw_text=extraction_witness.extracted_text,
    )
    target_expansion_witness = _uk_target_expansion_witness(
        t_str,
        [t_str],
        original_targets_str=original_targets_str,
    )
    lowered_witness = UKLoweredOperationWitness(
        op_id=effect.effect_id,
        sequence=sequence,
        action=action,
        target=target,
        payload=payload,
        source=src,
        effect_witness=effect_witness,
        extraction_witness=extraction_witness,
        target_expansion_witness=target_expansion_witness,
        text_rewrite_witness=None,
        insertion_anchor_witness=None,
    )
    return LegalOperation(
        op_id=lowered_witness.op_id,
        sequence=lowered_witness.sequence,
        action=action,
        target=target,
        payload=_payload_with_rewrite_witness(payload, lowered_witness),
        source=src,
        group_id=_uk_temporal_group_id(effect),
        provenance_tags=(
            *_uk_lowered_op_provenance_tags(lowered_witness),
            provenance_note,
        ),
        witness_rule_id=witness_rule_id,
    )
