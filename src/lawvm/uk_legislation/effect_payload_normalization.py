"""Payload normalization observations for UK effect lowering."""

from dataclasses import dataclass, replace as dc_replace
from enum import StrEnum
from lxml import etree as ET
from lawvm.core.regex_safety import compile_classifier_regex
from typing import Any
from collections.abc import Callable

from lawvm.core.ir import IRNode, LegalAddress
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.timeline_addresses import legal_address_identity_token
from lawvm.core.tree_ops import _NESTING_ORDER
from lawvm.uk_legislation.addressing import (
    _addr_container,
    _addr_field,
    _addr_leaf_kind,
    _addr_leaf_label,
)
from lawvm.uk_legislation.canonicalize import uk_kind_matches
from lawvm.uk_legislation.effects import UKEffectRecord
from lawvm.uk_legislation.effect_payload_rejections import (
    reject_body_section_replace_with_unmatched_schedule_payload,
    reject_broad_schedule_flat_replace_payload,
    reject_non_substantive_structural_payload,
)
from lawvm.uk_legislation.lowering_records import _append_uk_effect_lowering_observation
from lawvm.uk_legislation.metadata_rewrites import _select_whole_schedule_element
from lawvm.uk_legislation.apply_rebuild import uk_ir_node_kind
from lawvm.uk_legislation.payload_conversion import _to_mutable_node
from lawvm.uk_legislation.payload_identity import (
    _synthesize_payload_descendant_eids,
    _synthesize_whole_schedule_payload_descendant_eids,
)
from lawvm.uk_legislation.source_payload_elaboration import (
    _retarget_instruction_element_to_target,
    _source_payload_matches_target_leaf,
    _trailing_subordinate_owner,
    _with_trailing_subordinate_siblings,
)
from lawvm.uk_legislation.source_payload_helpers import (
    UK_FLAT_P1PARA_SCHEDULE_PARAGRAPH_INSERT_RULE_ID,
    _direct_payload_text,
    _flat_p1para_schedule_paragraph_insert_payload,
    _inserted_section_p1group_heading_text,
    _prepend_inserted_section_heading_carrier,
)
from lawvm.uk_legislation.uk_grafter import (
    _LEG_NS,
    _clean_num,
    _get_kind,
    _parse_chapter,
    _parse_p1group,
    _parse_numbered_provision,
    _parse_part,
    _parse_pblock,
    _parse_schedule_single,
    _parse_section,
    _slugify,
    _text_content,
)
from lawvm.uk_legislation.xml_helpers import _direct_structural_num, _tag
from lawvm.core.quirks_disposition import QuirksDisposition

_UK_EFFECT_PAYLOAD_LABEL_REALIGNED_TO_TARGET_LEAF_RULE_ID = (
    "uk_effect_payload_label_realigned_to_target_leaf"
)
_UK_EFFECT_PAYLOAD_KIND_REALIGNED_TO_TARGET_LEAF_RULE_ID = (
    "uk_effect_payload_kind_realigned_to_target_leaf"
)


_UK_EFFECT_REPEAL_PAYLOAD_DROPPED_RULE_ID = (
    "uk_effect_repeal_payload_dropped"
)


_UK_EFFECT_SCHEDULE_PART_P1GROUP_WRAPPER_RULE_ID = (
    "uk_effect_schedule_part_paragraph_p1group_wrapper_lowered"
)
_UK_EFFECT_SCHEDULE_SUBPARAGRAPH_DEFINITION_ENTRIES_RULE_ID = (
    "uk_effect_schedule_subparagraph_definition_entries_lowered"
)
_UK_EFFECT_SCHEDULE_DIRECT_P_ENTRY_RULE_ID = (
    "uk_effect_schedule_direct_p_entry_promoted_to_paragraph"
)
_UK_EFFECT_QUOTED_STRUCTURAL_PAYLOAD_LABEL_RULE_ID = (
    "uk_effect_quoted_structural_payload_label_normalized"
)


_UK_STRUCTURAL_PAYLOAD_LABEL_QUOTE_RE = compile_classifier_regex(
    r"^[\s“\"'‘]+|[\s”\"'’.)]+$",
    classifier_id="uk_legislation.effect_payload_normalization.uk_structural_payload_label_quote_re",
    enable_prefilter=False
)


def _quoted_structural_payload_label_match(
    raw_label: str,
    target_label: str,
) -> tuple[bool, bool, str]:
    """Match a payload label, recording the narrow XML quote repair.

    Some legislation.gov.uk amendment payloads put an opening quotation mark
    in the ``Pnumber`` of the inserted structural child (``“g``), because the
    quote belongs to the surrounding inline text rather than the label.  The
    label remains source-owned when stripping only the boundary quote makes it
    equal to the explicit effect-feed target.  The second tuple value tells
    the caller to emit the named observation; no other label broadening is
    permitted.
    """
    if not target_label:
        return True, False, raw_label
    if _clean_num(raw_label) == _clean_num(target_label):
        return True, False, raw_label
    normalized = _UK_STRUCTURAL_PAYLOAD_LABEL_QUOTE_RE.sub("", str(raw_label)).strip()
    if normalized != raw_label and _clean_num(normalized) == _clean_num(target_label):
        return True, True, normalized
    return False, False, raw_label


def _is_schedule_target(target: LegalAddress) -> bool:
    """Return whether the target address lives under a schedule."""
    return bool(target.path) and _addr_container(target) == "schedule"


def _synthetic_paragraph_wrapping_table(table_node: IRNode) -> IRNode:
    """Wrap a bare table node in an unlabelled paragraph for schedule-p1group grouping.

    ``P1group`` does not admit ``table`` children directly, but a ``P1group`` of
    paragraphs can contain a paragraph whose sole child is a table.  This keeps
    schedule ``Part`` payloads structurally canonical without losing the table.
    """
    attrs = dict(table_node.attrs)
    attrs["source_rule_id"] = _UK_EFFECT_SCHEDULE_PART_P1GROUP_WRAPPER_RULE_ID
    attrs["source_tag"] = table_node.attrs.get("source_tag", "Table")
    attrs["promoted_from_kind"] = "table"
    return IRNode(
        kind=IRNodeKind.PARAGRAPH,
        label=None,
        text="",
        attrs=attrs,
        children=(table_node,),
    )


def _normalize_inserted_schedule_part_p1group_wrapping(
    payload_node_mut: IRNode | None,
    curr_action: str,
    target: LegalAddress,
    effect: UKEffectRecord,
    target_ref: str,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> IRNode | None:
    """Wrap direct paragraph-level children of an inserted schedule part in p1group.

    UK affecting XML sometimes places ``P1`` paragraphs or tables directly inside
    a ``<Part>`` of a schedule (e.g. ``after Part 3 insert— Part 3A ... 15A`` or
    ``Part 4A ... table``).  Canonical UK schedule structure requires an
    intermediate ``P1group`` between ``Part`` and ``paragraph``/``table``.  When a
    schedule-part insert/replace payload lacks that wrapper, this normalization
    inserts one p1group per contiguous run of paragraph/table-level children and
    records the transformation.
    """
    if payload_node_mut is None:
        return None
    if curr_action not in ("insert", "replace"):
        return payload_node_mut
    if not _is_schedule_target(target):
        return payload_node_mut
    if _addr_leaf_kind(target) != "part":
        return payload_node_mut
    if payload_node_mut.kind.value != "part":
        return payload_node_mut

    children_needing_wrap = {"paragraph", "subparagraph", "item", "point", "table"}
    existing_grouping_kinds = {"p1group", "pblock", "crossheading", "crossHeading"}
    wrapped_run_count = 0
    new_children: list[IRNode] = []
    current_run: list[IRNode] = []

    def _flush_run() -> None:
        nonlocal current_run, wrapped_run_count
        if not current_run:
            return
        run_children: list[IRNode] = []
        for child in current_run:
            if child.kind.value == "table":
                run_children.append(_synthetic_paragraph_wrapping_table(child))
            else:
                run_children.append(child)
        if len(run_children) == 1 and run_children[0].kind.value == "p1group":
            new_children.append(run_children[0])
        else:
            wrapper = IRNode(
                kind=IRNodeKind.P1GROUP,
                label=None,
                text="",
                attrs={
                    "source_rule_id": _UK_EFFECT_SCHEDULE_PART_P1GROUP_WRAPPER_RULE_ID,
                    "source_tag": "synthetic",
                },
                children=tuple(run_children),
            )
            new_children.append(wrapper)
            wrapped_run_count += 1
        current_run = []

    for child in payload_node_mut.children:
        if child.kind.value in children_needing_wrap:
            current_run.append(child)
        elif child.kind.value in existing_grouping_kinds:
            _flush_run()
            new_children.append(child)
        else:
            _flush_run()
            new_children.append(child)
    _flush_run()

    if wrapped_run_count == 0:
        return payload_node_mut

    # PR2 (audit XJUR-02 / AGENTS.md §2.3): build a new IRNode via
    # ``dataclasses.replace`` rather than mutating ``children`` in place.
    payload_node_mut = dc_replace(payload_node_mut, children=list(new_children))
    _append_uk_effect_lowering_observation(
        lowering_rejections_out,
        rule_id=_UK_EFFECT_SCHEDULE_PART_P1GROUP_WRAPPER_RULE_ID,
        family="payload_normalization",
        reason_code="schedule_part_paragraph_run_wrapped_in_p1group",
        reason=(
            "UK schedule part insert/replace payload carried paragraph/table-level children "
            "directly under the part; lowering wrapped them in p1group to match "
            "canonical schedule structure."
        ),
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        detail={
            "target_ref": target_ref,
            "target": legal_address_identity_token(target),
            "wrapped_run_count": wrapped_run_count,
            "action": curr_action,
            "strict_disposition": "record",
            "quirks_disposition": QuirksDisposition.APPLY,
        },
    )
    return payload_node_mut


def _normalize_inserted_schedule_part_direct_child_p1group_wrapping(
    payload_node_mut: IRNode | None,
    curr_action: str,
    target: LegalAddress,
    effect: UKEffectRecord,
    target_ref: str,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> IRNode | None:
    """Wrap a paragraph/table payload inserted directly under a schedule Part.

    Some schedule amendments target ``Part X/paragraph N`` but the extracted
    payload is a bare paragraph (or table) that would be inserted as a direct
    child of the Part.  That violates canonical schedule nesting; we wrap it in
    an unlabelled P1group before replay.
    """
    if payload_node_mut is None:
        return None
    if curr_action not in ("insert", "replace"):
        return payload_node_mut
    if not _is_schedule_target(target):
        return payload_node_mut
    if len(target.path) < 2 or target.path[-2][0] != "part":
        return payload_node_mut
    child_kind = payload_node_mut.kind.value
    if child_kind not in {"paragraph", "subparagraph", "item", "point", "table"}:
        return payload_node_mut

    inner_node = payload_node_mut
    if child_kind == "table":
        inner_node = _synthetic_paragraph_wrapping_table(payload_node_mut)

    wrapper = IRNode(
        kind=IRNodeKind.P1GROUP,
        label=None,
        text="",
        attrs={
            "source_rule_id": _UK_EFFECT_SCHEDULE_PART_P1GROUP_WRAPPER_RULE_ID,
            "source_tag": "synthetic",
        },
        children=(inner_node,),
    )
    _append_uk_effect_lowering_observation(
        lowering_rejections_out,
        rule_id=_UK_EFFECT_SCHEDULE_PART_P1GROUP_WRAPPER_RULE_ID,
        family="payload_normalization",
        reason_code="schedule_part_direct_child_wrapped_in_p1group",
        reason=(
            "UK schedule part target addressed a paragraph/table child directly under the part; "
            "lowering wrapped it in p1group to match canonical schedule structure."
        ),
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        detail={
            "target_ref": target_ref,
            "target": legal_address_identity_token(target),
            "child_kind": child_kind,
            "action": curr_action,
            "strict_disposition": "record",
            "quirks_disposition": QuirksDisposition.APPLY,
        },
    )
    return wrapper


def _normalize_inserted_whole_schedule_part_p1group_wrapping(
    payload_node_mut: IRNode | None,
    curr_action: str,
    target: LegalAddress,
    effect: UKEffectRecord,
    target_ref: str,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> IRNode | None:
    """Normalize direct Part paragraphs inside a whole-schedule payload.

    A whole schedule can be inserted by a single effect.  In that shape the
    payload root is ``schedule`` rather than ``part``, so the existing Part
    normalizer cannot see direct ``paragraph`` children nested below it.  The
    UK source XML legitimately uses that form (for example Schedule 3A Part
    II), while the canonical IR requires a transparent ``p1group``/``pblock``
    container between a Part and its paragraphs.  Walk only the payload and
    reuse the existing, witnessed Part normalization at each Part boundary;
    never inspect or mutate the live replay tree here.
    """
    if payload_node_mut is None:
        return None
    if curr_action not in ("insert", "replace"):
        return payload_node_mut
    if not _is_schedule_target(target) or _addr_leaf_kind(target) != "schedule":
        return payload_node_mut
    if payload_node_mut.kind.value != "schedule":
        return payload_node_mut

    schedule_label = _addr_field(target, "schedule") or payload_node_mut.label or ""
    if not schedule_label:
        return payload_node_mut

    def _walk(node: IRNode) -> IRNode:
        children = [_walk(child) for child in node.children]
        if any(
            new_child is not old_child
            for new_child, old_child in zip(children, node.children, strict=True)
        ):
            node = dc_replace(node, children=children)
        if node.kind.value != "part":
            return node
        part_label = node.label or ""
        if not part_label:
            return node
        part_target = dc_replace(
            target,
            path=(("schedule", schedule_label), ("part", part_label)),
            special=None,
            ordinals=tuple(
                (index, ordinal)
                for index, ordinal in target.ordinals
                if index < 2
            ),
        )
        return _normalize_inserted_schedule_part_p1group_wrapping(
            node,
            curr_action=curr_action,
            target=part_target,
            effect=effect,
            target_ref=target_ref,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            lowering_rejections_out=lowering_rejections_out,
        ) or node

    return _walk(payload_node_mut)


def _normalize_schedule_subparagraph_definition_schedule_entries(
    payload_node_mut: IRNode | None,
    curr_action: str,
    target: LegalAddress,
    effect: UKEffectRecord,
    target_ref: str,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> IRNode | None:
    """Promote schedule_entry definition items out of schedule subparagraphs.

    In schedule-paragraph source XML, ``<UnorderedList Class="Definition">``
    items inside a ``P2para`` are currently lowered as ``schedule_entry``
    children of the enclosing ``subparagraph``.  That nesting is structurally
    invalid (``subparagraph`` does not admit ``schedule_entry``).  Because such
    definition lists are semantically clause text, this normalization promotes
    each ``schedule_entry`` child to a sibling ``paragraph`` under the nearest
    paragraph ancestor, preserving source order and text.
    """
    if payload_node_mut is None:
        return None
    if curr_action not in ("insert", "replace"):
        return payload_node_mut
    if not _is_schedule_target(target):
        return payload_node_mut

    promoted_count = 0

    def _walk(
        node: IRNode, *, is_root: bool = False
    ) -> tuple[IRNode, list[IRNode]]:
        """Return ``(new_node, promoted_siblings)`` for *node*.

        PR2 (audit XJUR-02 / AGENTS.md §2.3): no in-place mutation of the
        parsed payload node. Each level rebuilds its children via
        ``dataclasses.replace`` and returns a fresh ``IRNode``.

        *promoted_siblings* are synthetic PARAGRAPH nodes derived from
        schedule_entry children of a subparagraph descendant (when that
        descendant is not itself the root). The caller inserts the
        promoted siblings into its new children list immediately after
        the affected subparagraph node, preserving the original
        reversed-insertion ordering (entry order is preserved).
        """
        nonlocal promoted_count
        surviving_children = list(node.children)
        promoted_entries: list[IRNode] = []
        if not is_root and node.kind.value == "subparagraph":
            entries: list[IRNode] = []
            others: list[IRNode] = []
            for child in surviving_children:
                if child.kind.value == "schedule_entry" and not child.children:
                    entries.append(child)
                else:
                    others.append(child)
            if entries:
                surviving_children = others
                promoted_entries = [
                    IRNode(
                        kind=IRNodeKind.PARAGRAPH,
                        label=None,
                        text=entry.text,
                        attrs={
                            **dict(entry.attrs),
                            "source_rule_id": (
                                _UK_EFFECT_SCHEDULE_SUBPARAGRAPH_DEFINITION_ENTRIES_RULE_ID
                            ),
                            "source_tag": entry.attrs.get("source_tag", "ListItem"),
                            "promoted_from_kind": "schedule_entry",
                        },
                    )
                    for entry in entries
                ]
                promoted_count += len(promoted_entries)

        new_children: list[IRNode] = []
        for child in surviving_children:
            new_child, child_promoted = _walk(child, is_root=False)
            new_children.append(new_child)
            if child_promoted:
                new_children.extend(child_promoted)

        new_node = dc_replace(node, children=list(new_children))
        return new_node, promoted_entries

    payload_node_mut, _root_promoted = _walk(payload_node_mut, is_root=True)
    if promoted_count == 0:
        return payload_node_mut

    _append_uk_effect_lowering_observation(
        lowering_rejections_out,
        rule_id=_UK_EFFECT_SCHEDULE_SUBPARAGRAPH_DEFINITION_ENTRIES_RULE_ID,
        family="payload_normalization",
        reason_code="schedule_subparagraph_definition_entries_promoted_to_paragraph",
        reason=(
            "UK schedule-paragraph definition list items were lowered as "
            "schedule_entry children of a subparagraph; lowering promoted them to "
            "paragraph siblings under the enclosing paragraph to match canonical "
            "nesting."
        ),
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        detail={
            "target_ref": target_ref,
            "target": legal_address_identity_token(target),
            "promoted_count": promoted_count,
            "action": curr_action,
            "strict_disposition": "record",
            "quirks_disposition": QuirksDisposition.APPLY,
        },
    )
    return payload_node_mut


def _normalize_whole_schedule_direct_p_entries(
    payload_node_mut: IRNode | None,
    curr_action: str,
    target: LegalAddress,
    effect: UKEffectRecord,
    target_ref: str,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> IRNode | None:
    """Promote source ``P`` entries on a whole-schedule payload to paragraphs.

    The affecting-act XML for a whole schedule can put substantive prose in a
    direct ``<P>`` under ``<ScheduleBody>``.  The shared schedule parser keeps
    such a source ``P`` as a ``schedule_entry`` (the normal representation for
    schedule list prose), but a top-level schedule admits paragraphs rather than
    schedule entries.  Restrict this recovery to the exact source witness
    (``source_tag=P`` and ``source_context=schedule_body``), preserving all
    source attributes and leaving list-item entries untouched.  This is a
    payload-only normalization; it never inspects or rewrites the live tree.
    """
    if payload_node_mut is None:
        return None
    if curr_action not in ("insert", "replace"):
        return payload_node_mut
    if not _is_schedule_target(target) or _addr_leaf_kind(target) != "schedule":
        return payload_node_mut
    if payload_node_mut.kind.value != "schedule":
        return payload_node_mut

    promoted_count = 0
    new_children: list[IRNode] = []
    for child in payload_node_mut.children:
        source_tag = str(child.attrs.get("source_tag") or "")
        source_context = str(child.attrs.get("source_context") or "")
        if (
            child.kind.value == "schedule_entry"
            and not child.children
            and source_tag == "P"
            and source_context == "schedule_body"
        ):
            attrs = dict(child.attrs)
            original_rule_id = str(attrs.get("source_rule_id") or "")
            if original_rule_id:
                attrs["source_original_rule_id"] = original_rule_id
            attrs["source_rule_id"] = _UK_EFFECT_SCHEDULE_DIRECT_P_ENTRY_RULE_ID
            attrs["promoted_from_kind"] = "schedule_entry"
            new_children.append(
                IRNode(
                    kind=IRNodeKind.PARAGRAPH,
                    label=None,
                    text=child.text,
                    attrs=attrs,
                )
            )
            promoted_count += 1
        else:
            new_children.append(child)

    if promoted_count == 0:
        return payload_node_mut

    payload_node_mut = dc_replace(payload_node_mut, children=new_children)
    _append_uk_effect_lowering_observation(
        lowering_rejections_out,
        rule_id=_UK_EFFECT_SCHEDULE_DIRECT_P_ENTRY_RULE_ID,
        family="payload_normalization",
        reason_code="whole_schedule_direct_p_entry_promoted_to_paragraph",
        reason=(
            "UK whole-schedule payload carried substantive source <P> prose as a "
            "schedule_entry under the schedule root; lowering promoted only those "
            "source-tagged entries to unlabelled paragraphs, which the canonical "
            "schedule container admits."
        ),
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        detail={
            "target_ref": target_ref,
            "target": legal_address_identity_token(target),
            "promoted_count": promoted_count,
            "action": curr_action,
            "source_tag": "P",
            "source_context": "schedule_body",
            "strict_disposition": "record",
            "quirks_disposition": QuirksDisposition.APPLY,
        },
    )
    return payload_node_mut


@dataclass(frozen=True)
class UKFlatP1paraScheduleParagraphInsertLowering:
    content_ir: dict[str, Any] | None
    lowered: bool = False


@dataclass(frozen=True)
class UKStructuralPayloadExtraction:
    content_ir: dict[str, Any] | None
    actual_el: ET._Element | None
    flat_p1para_schedule_insert_lowered: bool
    source_structural_payload_matches_target: bool
    unbound_p5: bool = False


@dataclass(frozen=True)
class UKPayloadNodePreparation:
    payload_node: IRNode | None
    skip_effect: bool = False


_UK_TYPED_DEFINITION_ENTRY_TEXT_PATCH_RULE_IDS = frozenset(
    {
        "uk_effect_source_carried_definition_entry_substitution_text_patch",
        "uk_effect_source_carried_definition_entry_insert_text_patch",
        "uk_effect_appropriate_place_definition_entry_insert_text_patch",
    }
)


def _has_typed_definition_entry_text_patch(
    fragment_subs: list[dict[str, Any]] | None,
) -> bool:
    """Return whether source parsing already owns a definition-entry text patch."""
    for fragment in fragment_subs or ():
        rule_id = str(fragment.get("rule_id") or "")
        original = str(fragment.get("original") or "")
        if rule_id in _UK_TYPED_DEFINITION_ENTRY_TEXT_PATCH_RULE_IDS:
            return True
        if original.startswith(("TEXT_DEFINITION_ENTRY_", "TEXT_APPROPRIATE_DEFINITION_ENTRY_")):
            return True
    return False


def _uk_core_kind_alias_value(kind: str) -> str:
    """Return the core IR kind value for UK-local aliases used in addresses."""
    kind_value = str(kind or "").lower()
    if kind_value == "point":
        return "item"
    return kind_value


_UK_EFFECT_INSERTED_SCHEDULE_P1GROUP_CROSSHEADING_WRAPPER_RULE_ID = (
    "uk_effect_inserted_schedule_p1group_crossheading_wrapper_lowered"
)


def _find_schedule_p1group_wrapper_payload_element(
    extracted_el: ET._Element | None,
    payload_match_target: LegalAddress,
) -> ET._Element | None:
    """Return a P1group wrapper whose inner P1 matches a schedule paragraph target.

    UK affecting XML sometimes wraps inserted schedule paragraphs in a
    ``P1group/Title`` that supplies the intended crossheading (e.g. ``The
    Harbours Act 1964 (c. 40)``).  The matching inner ``P1`` supplies the
    paragraph number.  When present, the whole ``P1group`` should be lowered as
    the payload so the crossheading wrapper is preserved.
    """
    if extracted_el is None:
        return None
    if (
        _addr_container(payload_match_target) != "schedule"
        or _addr_leaf_kind(payload_match_target) != "paragraph"
    ):
        return None
    target_label = _addr_leaf_label(payload_match_target) or ""
    if not target_label:
        return None
    target_clean = _clean_num(target_label)
    for am in extracted_el.iter():
        if _tag(am) not in ("BlockAmendment", "InlineAmendment"):
            continue
        for child in list(am):
            if _tag(child) != "P1group":
                continue
            inner_p1s = [c for c in child if _tag(c) == "P1"]
            if not inner_p1s:
                continue
            if any(
                _clean_num(_direct_structural_num(p1)) == target_clean
                for p1 in inner_p1s
            ):
                return _with_trailing_subordinate_siblings(child, am)
    return None


def _is_foreign_physical_source_id(identity: str) -> bool:
    """Return True for legislation.gov.uk physical ids like ``p02828``."""
    if not identity or identity[0] != "p" or len(identity) < 4:
        return False
    return identity[1:4].isdigit()


def _maybe_lower_inserted_schedule_p1group_crossheading_wrapper(
    *,
    content_ir: dict[str, Any] | None,
    actual_el: ET._Element | None,
    target: LegalAddress,
    effect: UKEffectRecord,
    target_ref: str,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> dict[str, Any] | None:
    """Convert an inserted schedule P1group wrapper into a crossheading Pblock.

    UK affecting XML sometimes wraps inserted schedule paragraphs in a
    ``P1group`` whose ``Title`` supplies the intended crossheading.  The oracle
    materialises this as a ``<Pblock id=\"...crossheading-...\">`` containing
    the inserted paragraphs.  Lowering converts the ``P1group`` to a
    ``CROSSHEADING`` node, assigns a schedule-scoped crossheading EID, and gives
    each child paragraph a flat schedule EID.
    """
    if content_ir is None or actual_el is None:
        return content_ir
    if _tag(actual_el) != "P1group":
        return content_ir
    if _addr_container(target) != "schedule" or _addr_leaf_kind(target) != "paragraph":
        return content_ir
    schedule_label = _addr_field(target, "schedule")
    if not schedule_label:
        return content_ir
    schedule_root = f"schedule-{_clean_num(schedule_label)}"
    title_el = actual_el.find(f"./{{{_LEG_NS}}}Title")
    heading_text = _text_content(title_el) if title_el is not None else ""
    if not heading_text:
        return content_ir
    # The current-oracle crossheading slug appears to strip hyphens before
    # slugifying compound words (e.g. "Levelling-Up" -> "levellingup"), so
    # we remove ASCII hyphens here to stay commensurable.
    heading_slug = _slugify(heading_text.replace("-", ""))
    if not heading_slug:
        return content_ir
    wrapper_eid = f"{schedule_root}-crossheading-{heading_slug}"

    result = dict(content_ir)
    result["kind"] = IRNodeKind.CROSSHEADING.value
    result["attrs"] = dict(result.get("attrs") or {})
    result["attrs"]["eId"] = wrapper_eid
    result["attrs"].pop("id", None)
    result["attrs"]["source_tag"] = "P1group"
    result["attrs"]["source_rule_id"] = (
        _UK_EFFECT_INSERTED_SCHEDULE_P1GROUP_CROSSHEADING_WRAPPER_RULE_ID
    )

    child_eids: list[str] = []
    children = list(result.get("children") or [])
    for child in children:
        child_kind = str(child.get("kind") or "").lower()
        child_label = str(child.get("label") or "").strip()
        clean_label = _clean_num(child_label) if child_label else ""
        if not clean_label:
            continue
        if child_kind == "paragraph":
            child_eid = f"{schedule_root}-paragraph-{clean_label}"
        elif child_kind in ("subparagraph", "item", "point", "p2", "p3", "p4"):
            child_eid = f"{schedule_root}-{child_kind}-{clean_label}"
        else:
            continue
        child["attrs"] = dict(child.get("attrs") or {})
        child["attrs"]["eId"] = child_eid
        child["attrs"].pop("id", None)
        child_eids.append(child_eid)

    def _scrub_foreign_ids(node: dict[str, Any]) -> None:
        attrs = node.get("attrs")
        if isinstance(attrs, dict):
            identity = str(attrs.get("eId") or attrs.get("id") or "")
            if _is_foreign_physical_source_id(identity):
                attrs.pop("eId", None)
                attrs.pop("id", None)
        for c in node.get("children") or []:
            _scrub_foreign_ids(c)

    _scrub_foreign_ids(result)

    _append_uk_effect_lowering_observation(
        lowering_rejections_out,
        rule_id=_UK_EFFECT_INSERTED_SCHEDULE_P1GROUP_CROSSHEADING_WRAPPER_RULE_ID,
        family="payload_normalization",
        reason_code="inserted_schedule_paragraph_p1group_wrapper_lowered_to_crossheading",
        reason=(
            "UK inserted schedule paragraph payload is wrapped in a P1group whose "
            "Title supplies the intended crossheading; lowering converts the "
            "P1group to a CROSSHEADING Pblock and assigns flat schedule EIDs to "
            "the wrapper and its paragraph children."
        ),
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        detail={
            "target_ref": target_ref,
            "target": legal_address_identity_token(target),
            "schedule_root": schedule_root,
            "wrapper_eid": wrapper_eid,
            "heading_text_preview": heading_text[:200],
            "child_eids": child_eids,
        },
    )
    return result


def lower_flat_p1para_schedule_paragraph_insert_payload(
    *,
    effect: UKEffectRecord,
    action: str,
    target_ref: str,
    payload_match_target: LegalAddress,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    fallback_target_eid: Callable[[LegalAddress], str],
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> UKFlatP1paraScheduleParagraphInsertLowering:
    if action != "insert" or extracted_el is None:
        return UKFlatP1paraScheduleParagraphInsertLowering(content_ir=None)
    flat_p1para_payload = _flat_p1para_schedule_paragraph_insert_payload(
        extracted_el,
        payload_match_target,
        fallback_target_eid=fallback_target_eid,
    )
    if flat_p1para_payload is None:
        return UKFlatP1paraScheduleParagraphInsertLowering(content_ir=None)
    flat_p1para_payload_detail = dict(
        flat_p1para_payload.pop("_lawvm_detail", {}) or {}
    )
    _append_uk_effect_lowering_observation(
        lowering_rejections_out,
        rule_id=UK_FLAT_P1PARA_SCHEDULE_PARAGRAPH_INSERT_RULE_ID,
        family="payload_normalization",
        reason_code="flat_blockamendment_p1para_labelled_schedule_paragraph",
        reason=(
            "UK inserted schedule paragraph source payload is a flat "
            "BlockAmendment/P1para with a direct text run beginning with "
            "the target paragraph label; lowering uses that labelled text "
            "as the paragraph payload and records sibling heading text as "
            "unresolved rather than replaying the whole instruction."
        ),
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        detail={
            "target_ref": target_ref,
            "target": str(payload_match_target),
            **flat_p1para_payload_detail,
        },
    )
    return UKFlatP1paraScheduleParagraphInsertLowering(
        content_ir=flat_p1para_payload,
        lowered=True,
    )


def prepend_inserted_p1group_heading_carrier(
    *,
    effect: UKEffectRecord,
    target_ref: str,
    target: LegalAddress,
    content_ir: dict[str, Any],
    actual_el: ET._Element,
    extracted_el: ET._Element,
    extracted_text: str | None,
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> bool:
    inserted_heading_text = _inserted_section_p1group_heading_text(
        actual_el,
        extracted_el,
        target,
    )
    target_leaf_kind = _addr_leaf_kind(target) or ""
    heading_source_rule_id = (
        "uk_inserted_section_p1group_heading_carrier"
        if target_leaf_kind == "section"
        else "uk_inserted_p1group_heading_carrier"
    )
    heading_observation_rule_id = (
        "uk_effect_inserted_section_p1group_heading_carrier_lowered"
        if target_leaf_kind == "section"
        else "uk_effect_inserted_p1group_heading_carrier_lowered"
    )
    if not inserted_heading_text or not _prepend_inserted_section_heading_carrier(
        content_ir,
        heading_text=inserted_heading_text,
        source_rule_id=heading_source_rule_id,
    ):
        return False
    _append_uk_effect_lowering_observation(
        lowering_rejections_out,
        rule_id=heading_observation_rule_id,
        family="payload_normalization",
        reason_code=f"inserted_{target_leaf_kind}_wrapped_by_p1group_title",
        reason=(
            "UK inserted provision payload is wrapped by a P1group "
            "Title; lowering preserves that title as a target-owned "
            "heading carrier instead of relying on a shared live parent group"
        ),
        effect=effect,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        detail={
            "target_ref": target_ref,
            "target": legal_address_identity_token(target),
            "source_tag": "P1group",
            "heading_text_preview": inserted_heading_text[:200],
        },
    )
    return True


def extract_uk_structural_payload_ir(
    *,
    effect: UKEffectRecord,
    action: str,
    target_ref: str,
    target: LegalAddress,
    payload_match_target: LegalAddress,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    fallback_target_eid: Callable[[LegalAddress], str],
    lowering_rejections_out: list[dict[str, Any]] | None,
) -> UKStructuralPayloadExtraction:
    content_ir: dict[str, Any] | None = None
    actual_el: ET._Element | None = None
    flat_p1para_schedule_insert_lowered = False
    source_structural_payload_matches_target = False
    unbound_p5 = False
    if extracted_el is None:
        return UKStructuralPayloadExtraction(
            content_ir=content_ir,
            actual_el=actual_el,
            flat_p1para_schedule_insert_lowered=flat_p1para_schedule_insert_lowered,
            source_structural_payload_matches_target=source_structural_payload_matches_target,
        )

    flat_p1para_lowering = lower_flat_p1para_schedule_paragraph_insert_payload(
        effect=effect,
        action=action,
        target_ref=target_ref,
        payload_match_target=payload_match_target,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        fallback_target_eid=fallback_target_eid,
        lowering_rejections_out=lowering_rejections_out,
    )
    if flat_p1para_lowering.lowered:
        content_ir = flat_p1para_lowering.content_ir
        flat_p1para_schedule_insert_lowered = True

    actual_el = _select_whole_schedule_element(extracted_el, target)
    if actual_el is None and action == "insert" and _addr_container(target) == "schedule" and len(target.path) > 1:
        schedule_root_target = dc_replace(
            target,
            path=target.path[:1],
            special=None,
            ordinals=tuple(
                (index, ordinal)
                for index, ordinal in target.ordinals
                if index < 1
            ),
        )
        actual_el = _select_whole_schedule_element(extracted_el, schedule_root_target)
    if content_ir is None and actual_el is None and action == "insert":
        actual_el = _find_schedule_p1group_wrapper_payload_element(
            extracted_el=extracted_el,
            payload_match_target=payload_match_target,
        )
    if content_ir is None and actual_el is None:
        actual_el, unbound_p5 = _find_matching_structural_payload_element(
            extracted_el=extracted_el,
            payload_match_target=payload_match_target,
        )

    if content_ir is None and actual_el is None and not unbound_p5:
        actual_el = _extracted_element_as_payload(
            extracted_el=extracted_el,
            payload_match_target=payload_match_target,
            extracted_text=extracted_text,
        )
        unbound_p5 = unbound_p5 or (actual_el is None and _tag(extracted_el) == "P5")
    elif content_ir is None and actual_el is not None and actual_el is not extracted_el:
        actual_el = _with_trailing_subordinate_siblings(actual_el, extracted_el)

    quoted_payload_label_override: str | None = None
    if content_ir is None and actual_el is not None:
        raw_payload_label = _direct_structural_num(actual_el)
        target_payload_label = _addr_leaf_label(payload_match_target) or ""
        _matches, quoted_label_normalized, normalized_payload_label = (
            _quoted_structural_payload_label_match(
                raw_payload_label,
                target_payload_label,
            )
        )
        if quoted_label_normalized:
            quoted_payload_label_override = normalized_payload_label
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id=_UK_EFFECT_QUOTED_STRUCTURAL_PAYLOAD_LABEL_RULE_ID,
                family="payload_normalization",
                reason_code="quoted_structural_payload_label_matches_explicit_target",
                reason=(
                    "UK amendment XML carried an opening or closing quotation mark "
                    "on a structural payload Pnumber; the bounded label repair "
                    "matches the explicit effect target and does not alter the "
                    "payload text or any sibling node."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "target_ref": target_ref,
                    "target": str(payload_match_target),
                    "source_tag": _tag(actual_el),
                    "raw_payload_label": raw_payload_label,
                    "normalized_payload_label": normalized_payload_label,
                    "source_rule_id": _UK_EFFECT_QUOTED_STRUCTURAL_PAYLOAD_LABEL_RULE_ID,
                },
            )

    if content_ir is None and actual_el is not None:
        parse_context = "schedule" if _addr_container(target) == "schedule" else ""
        is_eur = effect.affected_class == "EuropeanUnionRegulation" or "/eur/" in getattr(effect, "affected_uri", "")
        content_ir = _parse_structural_payload_element(actual_el, parse_context=parse_context, is_eur=is_eur)
        if content_ir is not None:
            direct_text = _direct_payload_text(actual_el)
            if direct_text:
                content_ir["text"] = direct_text
            if quoted_payload_label_override:
                # ``content_ir`` is a fresh parser dict, so rebuilding its
                # label is a payload normalization rather than a mutation of
                # the source XML node.  Keep the original Pnumber in the
                # observation above as the source witness.
                content_ir["label"] = quoted_payload_label_override
            prepend_inserted_p1group_heading_carrier(
                effect=effect,
                target_ref=target_ref,
                target=target,
                content_ir=content_ir,
                actual_el=actual_el,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                lowering_rejections_out=lowering_rejections_out,
            )
            content_ir = _maybe_lower_inserted_schedule_p1group_crossheading_wrapper(
                content_ir=content_ir,
                actual_el=actual_el,
                target=target,
                effect=effect,
                target_ref=target_ref,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                lowering_rejections_out=lowering_rejections_out,
            )
            source_structural_payload_matches_target = _source_payload_matches_target_leaf(
                content_ir,
                payload_match_target,
            )

    return UKStructuralPayloadExtraction(
        content_ir=content_ir,
        actual_el=actual_el,
        flat_p1para_schedule_insert_lowered=flat_p1para_schedule_insert_lowered,
        source_structural_payload_matches_target=source_structural_payload_matches_target,
        unbound_p5=actual_el is None and unbound_p5,
    )


def prepare_uk_operation_payload_node(
    *,
    effect: UKEffectRecord,
    curr_action: str,
    content_ir: dict[str, Any] | None,
    target_ref: str,
    target: LegalAddress,
    payload_match_target: LegalAddress,
    target_replacement_leaf_override: str | None,
    target_replacement_leaf_kind: str | None,
    actual_el: ET._Element | None,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    allow_payload_identity_synthesis: bool,
    lowering_rejections_out: list[dict[str, Any]] | None,
    fragment_subs: list[dict[str, Any]] | None = None,
) -> UKPayloadNodePreparation:
    """Prepare the structural payload node and enforce payload safety gates."""
    payload_node_mut: IRNode | None = _to_mutable_node(content_ir) if content_ir else None
    if (
        payload_node_mut is not None
        and target_replacement_leaf_override
        and target_replacement_leaf_kind
        and payload_node_mut.kind.value == _uk_core_kind_alias_value(target_replacement_leaf_kind)
    ):
        # PR2 (audit XJUR-02 / AGENTS.md §2.3): no in-place mutation of the
        # parsed payload node; rebuild a fresh IRNode via
        # ``dataclasses.replace`` for any post-construction adjustment.
        payload_node_mut = dc_replace(
            payload_node_mut, label=target_replacement_leaf_override
        )

    if payload_node_mut is not None and curr_action in ("insert", "replace"):
        leaf_kind = _addr_leaf_kind(target) or ""
        leaf_label = _addr_leaf_label(target) or ""
        payload_kind = payload_node_mut.kind.value
        leafish_kinds = {"section", "subsection", "paragraph", "subparagraph", "item", "point"}
        canonical_leaf_kind = _uk_core_kind_alias_value(leaf_kind)
        parent_kind: str | None = None
        parent_allowed_children: set[str] | None = None
        if len(target.path) >= 2:
            parent_kind = _uk_core_kind_alias_value(target.path[-2][0])
            parent_allowed_children = _NESTING_ORDER.get(parent_kind)
        payload_kind_would_violate_parent = (
            curr_action == "replace"
            and parent_allowed_children is not None
            and payload_kind not in parent_allowed_children
        )
        if (
            leaf_kind
            and leaf_label
            and payload_kind == canonical_leaf_kind
            and not _clean_num(payload_node_mut.label or "")
        ):
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id=_UK_EFFECT_PAYLOAD_LABEL_REALIGNED_TO_TARGET_LEAF_RULE_ID,
                family="payload_realignment",
                reason_code="payload_blank_label_realigned_to_target_leaf",
                reason=(
                    "UK insert/replace payload has a blank label but its kind matches the "
                    "target leaf kind; the payload label is realigned to the target "
                    "leaf label so the node carries the expected address."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "action": curr_action,
                    "original_payload_label": "",
                    "new_payload_label": leaf_label,
                    "payload_kind": payload_kind,
                    "target_leaf_kind": leaf_kind,
                    "target_leaf_label": leaf_label,
                    "strict_disposition": "block",
                    "quirks_disposition": QuirksDisposition.APPLY,
                },
            )
            payload_node_mut = dc_replace(payload_node_mut, label=leaf_label)
        if (
            leaf_kind in leafish_kinds
            and payload_kind in leafish_kinds
            and payload_kind != canonical_leaf_kind
            and _clean_num(payload_node_mut.label or "") == _clean_num(leaf_label)
            and (curr_action == "insert" or payload_kind_would_violate_parent)
        ):
            _append_uk_effect_lowering_observation(
                lowering_rejections_out,
                rule_id=_UK_EFFECT_PAYLOAD_KIND_REALIGNED_TO_TARGET_LEAF_RULE_ID,
                family="payload_realignment",
                reason_code="payload_kind_realigned_to_canonical_target_leaf_kind",
                reason=(
                    "UK insert/replace payload has a leafish kind that differs from the "
                    "canonical target leaf kind but whose label number matches the "
                    "target leaf label; the payload kind is realigned to the canonical "
                    "target leaf kind so the node has the expected structure."
                    " For replace actions this guard is limited to payloads that would be "
                    "structurally invalid under the target's parent container."
                ),
                effect=effect,
                extracted_el=extracted_el,
                extracted_text=extracted_text,
                detail={
                    "action": curr_action,
                    "original_payload_kind": payload_kind,
                    "new_payload_kind": canonical_leaf_kind,
                    "payload_label": payload_node_mut.label or "",
                    "target_leaf_kind": leaf_kind,
                    "target_leaf_label": leaf_label,
                    "strict_disposition": "block",
                    "quirks_disposition": QuirksDisposition.APPLY,
                },
            )
            # Critical kind-mutation site (audit XJUR-02 / AGENTS.md §2.3):
            # `kind` is the IRNode's canonical type discriminator. PR2 replaces
            # the in-place write with a fresh node built via
            # ``dataclasses.replace`` (option (a) per the task brief) — the
            # payload_node is constructed upstream by ``_to_mutable_node`` and
            # is not visible at this call site, so the kind cannot be pushed
            # into the original constructor (option (b)) without an upstream
            # refactor.
            payload_node_mut = dc_replace(
                payload_node_mut, kind=uk_ir_node_kind(leaf_kind)
            )

    if payload_node_mut is not None and curr_action in ("insert", "replace"):
        payload_node_mut = _normalize_inserted_schedule_part_p1group_wrapping(
            payload_node_mut,
            curr_action=curr_action,
            target=target,
            effect=effect,
            target_ref=target_ref,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            lowering_rejections_out=lowering_rejections_out,
        )
        payload_node_mut = _normalize_inserted_schedule_part_direct_child_p1group_wrapping(
            payload_node_mut,
            curr_action=curr_action,
            target=target,
            effect=effect,
            target_ref=target_ref,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            lowering_rejections_out=lowering_rejections_out,
        )
        payload_node_mut = _normalize_inserted_whole_schedule_part_p1group_wrapping(
            payload_node_mut,
            curr_action=curr_action,
            target=target,
            effect=effect,
            target_ref=target_ref,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            lowering_rejections_out=lowering_rejections_out,
        )
        payload_node_mut = _normalize_schedule_subparagraph_definition_schedule_entries(
            payload_node_mut,
            curr_action=curr_action,
            target=target,
            effect=effect,
            target_ref=target_ref,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            lowering_rejections_out=lowering_rejections_out,
        )
        payload_node_mut = _normalize_whole_schedule_direct_p_entries(
            payload_node_mut,
            curr_action=curr_action,
            target=target,
            effect=effect,
            target_ref=target_ref,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            lowering_rejections_out=lowering_rejections_out,
        )

    if payload_node_mut is not None and curr_action in ("insert", "replace"):
        payload_identity_target = payload_match_target if curr_action == "replace" else target
        payload_node_mut = _synthesize_whole_schedule_payload_descendant_eids(
            payload_node_mut,
            target=payload_identity_target,
            effect=effect,
            lowering_records_out=lowering_rejections_out,
            allow_payload_identity_synthesis=allow_payload_identity_synthesis,
        )
        payload_node_mut = _synthesize_payload_descendant_eids(
            payload_node_mut,
            target=payload_identity_target,
            effect=effect,
            lowering_records_out=lowering_rejections_out,
            allow_payload_identity_synthesis=allow_payload_identity_synthesis,
        )

    if payload_node_mut is not None and curr_action in ("repeal", "text_repeal"):
        # The generic single-target lowering path synthesises a payload from
        # ``content_ir`` for every action and only gates null-rejection for
        # insert/replace, so a REPEAL/TEXT_REPEAL can carry a spurious payload
        # into the operation builder (e.g. ``ukpga/2020/1`` Sch.1 para.1, a
        # whole-act repeal, synthesised an ``IRNode(kind=SECTION, text='The
        # whole Act is repealed.')``).  Materialization forces ``content=None``
        # for repeals regardless of payload, so this is inert at replay; we drop
        # the synthesised content here so the repeal-payload=None invariant is
        # structurally enforced and the closed hole stays auditable.
        dropped_kind = payload_node_mut.kind.value
        dropped_label = payload_node_mut.label or ""
        _append_uk_effect_lowering_observation(
            lowering_rejections_out,
            rule_id=_UK_EFFECT_REPEAL_PAYLOAD_DROPPED_RULE_ID,
            family="payload_normalization",
            reason_code="repeal_payload_dropped_to_none",
            reason=(
                "UK repeal/text_repeal lowering carried a synthesised structural "
                f"payload (kind={dropped_kind!r}, label={dropped_label!r}) into the "
                "generic single-target mint boundary; repeals never carry content, "
                "so lowering coerced the payload to None to keep the "
                "repeal-payload=None invariant structurally enforced."
            ),
            effect=effect,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            detail={
                "target_ref": target_ref,
                "target": legal_address_identity_token(target),
                "action": curr_action,
                "dropped_payload_kind": dropped_kind,
                "dropped_payload_label": dropped_label,
                "strict_disposition": "record",
                "quirks_disposition": QuirksDisposition.APPLY,
            },
        )
        payload_node_mut = None

    if reject_non_substantive_structural_payload(
        effect=effect,
        curr_action=curr_action,
        t_str=target_ref,
        payload_node_mut=payload_node_mut,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        lowering_rejections_out=lowering_rejections_out,
    ):
        return UKPayloadNodePreparation(payload_node=None, skip_effect=True)
    if not _has_typed_definition_entry_text_patch(fragment_subs):
        if reject_broad_schedule_flat_replace_payload(
            effect=effect,
            curr_action=curr_action,
            t_str=target_ref,
            target=target,
            payload_node_mut=payload_node_mut,
            actual_el=actual_el,
            extracted_el=extracted_el,
            extracted_text=extracted_text,
            lowering_rejections_out=lowering_rejections_out,
        ):
            return UKPayloadNodePreparation(payload_node=None, skip_effect=True)
    if reject_body_section_replace_with_unmatched_schedule_payload(
        effect=effect,
        curr_action=curr_action,
        t_str=target_ref,
        target=target,
        payload_node_mut=payload_node_mut,
        actual_el=actual_el,
        extracted_el=extracted_el,
        extracted_text=extracted_text,
        lowering_rejections_out=lowering_rejections_out,
    ):
        return UKPayloadNodePreparation(payload_node=None, skip_effect=True)

    return UKPayloadNodePreparation(
        payload_node=payload_node_mut,
    )


def _find_matching_structural_payload_element(
    *,
    extracted_el: ET._Element,
    payload_match_target: LegalAddress,
) -> tuple[ET._Element | None, bool]:
    target_num = _addr_leaf_label(payload_match_target)
    p5_target = _numbered_payload_target_level(payload_match_target) == 5
    shallower_match: ET._Element | None = None
    p5_match: ET._Element | None = None
    unbound_p5 = False
    for am in extracted_el.iter():
        if _tag(am) not in _AMENDMENT_PAYLOAD_CONTAINERS:
            continue
        for child in am.iter():
            ct = _tag(child)
            if ct not in _STRUCTURAL_PAYLOAD_TAGS:
                continue
            matches, _quoted_label_normalized, _ = _quoted_structural_payload_label_match(
                _direct_structural_num(child),
                target_num or "",
            )
            if ct == "P5":
                if matches and p5_target and _p5_quote_ancestry_matches(child, payload_match_target, am):
                    if p5_match is not None:
                        return None, True
                    p5_match = child
                else:
                    unbound_p5 = True
            elif not matches:
                continue
            elif not p5_target:
                return _with_trailing_subordinate_siblings(child, am), False
            elif shallower_match is None:
                shallower_match = _with_trailing_subordinate_siblings(child, am)
    if p5_match is not None:
        return p5_match, False
    if p5_target and unbound_p5:
        return None, True
    return shallower_match, unbound_p5


def _numbered_payload_target_level(target: LegalAddress) -> int:
    owner_kind = "paragraph" if _is_schedule_target(target) else "section"
    owner = next(
        (index for index, (kind, _) in enumerate(target.path) if kind == owner_kind),
        len(target.path),
    )
    if owner == len(target.path):
        return 0
    descendants = target.path[owner + 1:]
    # A lettered provision may follow P1 directly, omitting the P2 subunit.
    return 1 + len(descendants) + int(bool(descendants and descendants[0][0] in {"item", "paragraph"}))


def _p5_quote_ancestry_matches(
    element: ET._Element, target: LegalAddress, container: ET._Element | None = None,
) -> bool:
    """Match numbered owners within one quote and exclude embedded instructions."""
    ancestor_steps = iter(reversed(target.path[:-1]))
    context = _addr_container(target)
    found_quote = False
    current = element
    while True:
        flat_owner = _trailing_subordinate_owner(current) if not found_quote else None
        ancestor = flat_owner if flat_owner is not None else current.getparent()
        if ancestor is None:
            return found_quote
        current = ancestor
        tag = _tag(ancestor)
        if tag in _AMENDMENT_PAYLOAD_CONTAINERS:
            if found_quote or (container is not None and ancestor is not container):
                return False
            found_quote = True
        if found_quote:
            continue
        if tag in _NUMBERED_PROVISION_PAYLOAD_TAGS or tag in {"P1", "Section", "Part", "Chapter", "Schedule"}:
            target_step = next(ancestor_steps, None)
            if target_step is None or not uk_kind_matches(
                node_kind=_get_kind(tag, context), target_kind=target_step[0],
            ):
                return False
            matches, _, _ = _quoted_structural_payload_label_match(
                _direct_structural_num(ancestor), target_step[1],
            )
            if not matches:
                return False


def _extracted_element_as_payload(
    *,
    extracted_el: ET._Element,
    payload_match_target: LegalAddress,
    extracted_text: str | None,
) -> ET._Element | None:
    tag = _tag(extracted_el)
    if tag not in _STRUCTURAL_PAYLOAD_TAGS:
        return None
    target_num = _addr_leaf_label(payload_match_target)
    extracted_num = _direct_structural_num(extracted_el)
    if tag == "P5":
        matches, _, _ = _quoted_structural_payload_label_match(extracted_num, target_num or "")
        if matches and _numbered_payload_target_level(payload_match_target) == 5 and _p5_quote_ancestry_matches(
            extracted_el, payload_match_target,
        ):
            return extracted_el
        return None
    if not target_num or _clean_num(extracted_num) == _clean_num(target_num):
        return extracted_el
    return _retarget_instruction_element_to_target(
        extracted_el,
        payload_match_target,
        extracted_text,
    )


class UKQuotedPayloadBinding(StrEnum):
    ABSENT = "absent"
    BOUND = "bound"
    CONFLICTING = "conflicting"


def quoted_numbered_payload_binding(extracted_el: ET._Element, target: LegalAddress) -> UKQuotedPayloadBinding:
    if _tag(extracted_el) == "P5":
        candidate = _extracted_element_as_payload(
            extracted_el=extracted_el, payload_match_target=target, extracted_text=None,
        )
        unbound = candidate is None
    else:
        candidate, unbound = _find_matching_structural_payload_element(
            extracted_el=extracted_el, payload_match_target=target,
        )
    if candidate is not None and _tag(candidate) == f"P{_numbered_payload_target_level(target)}":
        return UKQuotedPayloadBinding.BOUND
    return UKQuotedPayloadBinding.CONFLICTING if unbound else UKQuotedPayloadBinding.ABSENT


def _parse_structural_payload_element(
    actual_el: ET._Element,
    *,
    parse_context: str,
    is_eur: bool = False,
) -> dict[str, Any] | None:
    tag = _tag(actual_el)
    if tag == "Part":
        return _parse_part(
            actual_el, parse_context, force_active=True, pit_date=None, is_eur=is_eur
        ).to_jsonable_dict()
    if tag in ("Chapter", "EUChapter"):
        return _parse_chapter(
            actual_el, parse_context, force_active=True, pit_date=None, is_eur=is_eur
        ).to_jsonable_dict()
    if tag == "Pblock":
        return _parse_pblock(
            actual_el, parse_context, force_active=True, pit_date=None, is_eur=is_eur
        ).to_jsonable_dict()
    if tag == "P1group":
        return _parse_p1group(
            actual_el, parse_context, force_active=True, pit_date=None, is_eur=is_eur
        ).to_jsonable_dict()
    if tag in ("Section", "P1", "Article", "Rule", "ConventionRights", "EUSection"):
        return _parse_section(
            actual_el, parse_context, force_active=True, pit_date=None, is_eur=is_eur
        ).to_jsonable_dict()
    if tag in _NUMBERED_PROVISION_PAYLOAD_TAGS:
        return _parse_numbered_provision(
            actual_el, parse_context or "body", force_active=True, pit_date=None, is_eur=is_eur
        ).to_jsonable_dict()
    if tag == "Schedule":
        return _parse_schedule_single(
            actual_el, "schedule", force_active=True, pit_date=None, is_eur=is_eur
        ).to_jsonable_dict()
    return None


_AMENDMENT_PAYLOAD_CONTAINERS = frozenset({"BlockAmendment", "InlineAmendment"})
_NUMBERED_PROVISION_PAYLOAD_TAGS = ("Subsection", "P2", "P3", "P4", "P5")
_STRUCTURAL_PAYLOAD_TAGS = {
    "Part",
    "Chapter",
    "EUChapter",
    "Pblock",
    "P1group",
    "Section",
    "P1",
    "Article",
    "Rule",
    *_NUMBERED_PROVISION_PAYLOAD_TAGS,
    "Schedule",
}
