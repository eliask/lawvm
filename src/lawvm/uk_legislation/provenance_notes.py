"""Structured provenance-note keys and decoders for UK replay ops."""
import json
from dataclasses import dataclass
from typing import Any, cast
from collections.abc import Mapping

from lawvm.core.ir import LegalOperation
from lawvm.core.semantic_types import (
    FacetKind,
    structural_action_from_str,
)

NOTE_FRAGMENT_SUB = "fragment_substitution:"
NOTE_EFFECT_TYPE = "uk_effect_type:"
NOTE_ORIGINAL_REF = "original_ref:"
NOTE_RAW_TEXT = "raw_text:"
NOTE_REWRITE_WITNESS = "rewrite_witness:"
NOTE_TEXT_REWRITE_RULE = "text_rewrite_rule:"
NOTE_PRECEDING_EID = "preceding_eid:"
NOTE_METADATA_SOURCE_FALLBACK = "metadata_source_fallback:"
NOTE_CROSSHEADING_GROUP_REPEAL_SELECTOR = "crossheading_group_repeal_selector:"
NOTE_TABLE_CELL_SELECTOR = "table_cell_selector:"
NOTE_TABLE_ROW_INSERT_SELECTOR = "table_row_insert_selector:"
NOTE_TABLE_ROW_REPLACE_SELECTOR = "table_row_replace_selector:"
NOTE_HISTORICAL_TABLE_REPLACE_SELECTOR = "historical_table_replace_selector:"
NOTE_TABLE_COLUMN_INSERT_SELECTOR = "table_column_insert_selector:"
NOTE_TABLE_CELL_CHILD_LIST_INSERT_SELECTOR = "table_cell_child_list_insert_selector:"
NOTE_SCHEDULE_LIST_ENTRY_SELECTOR = "schedule_list_entry_selector:"
NOTE_SCHEDULE_LIST_ENTRY_TABLE_ROWS_SELECTOR = "schedule_list_entry_table_rows_selector:"
NOTE_SCHEDULE_TABLE_END_ROWS_SELECTOR = "schedule_table_end_rows_selector:"
NOTE_SCHEDULE_LIST_ENTRY_REPEAL_SELECTOR = "schedule_list_entry_repeal_selector:"
NOTE_SCHEDULE_LIST_ENTRY_REPLACE_SELECTOR = "schedule_list_entry_replace_selector:"
NOTE_SOURCE_LABEL_CHANGE_SUBSTITUTION = "source_label_change_substitution:"


@dataclass(frozen=True, slots=True)
class UKMalformedSelectorNote:
    """A recognized selector carrier that cannot be decoded as an object.

    Selector notes are typed evidence for a narrow replay lane. Treating an
    invalid note as ``None`` would make that lane disappear and let a generic
    operation path reinterpret the same operation. The replay boundary carries
    this bounded witness forward and blocks instead.
    """

    prefix: str
    reason: str
    raw_preview: str
    field_name: str = ""
    field_raw: str = ""


@dataclass(frozen=True, slots=True)
class UKMalformedRewriteWitnessNote:
    """A recognized rewrite-witness carrier that cannot be rehydrated.

    ``rewrite_witness:`` is a typed sidecar, not an optional hint.  If its JSON
    is corrupt (or its required witness shape is absent), replay must not let a
    primary text path continue after the carrier that owned the recovery has
    disappeared.  The bounded raw preview keeps the residual actionable
    without re-running lowering.
    """

    carrier: str
    reason: str
    raw_preview: str
    missing_keys: tuple[str, ...] = ()


_SELECTOR_NOTE_PREFIXES: tuple[str, ...] = (
    NOTE_CROSSHEADING_GROUP_REPEAL_SELECTOR,
    NOTE_TABLE_CELL_SELECTOR,
    NOTE_TABLE_ROW_INSERT_SELECTOR,
    NOTE_TABLE_ROW_REPLACE_SELECTOR,
    NOTE_HISTORICAL_TABLE_REPLACE_SELECTOR,
    NOTE_TABLE_COLUMN_INSERT_SELECTOR,
    NOTE_TABLE_CELL_CHILD_LIST_INSERT_SELECTOR,
    NOTE_SCHEDULE_LIST_ENTRY_SELECTOR,
    NOTE_SCHEDULE_LIST_ENTRY_TABLE_ROWS_SELECTOR,
    NOTE_SCHEDULE_TABLE_END_ROWS_SELECTOR,
    NOTE_SCHEDULE_LIST_ENTRY_REPEAL_SELECTOR,
    NOTE_SCHEDULE_LIST_ENTRY_REPLACE_SELECTOR,
)

# These fields are emitted as JSON booleans by the table-selector lowering
# waist.  They are not optional truthy hints: several authorize a recovery
# carrier or a source-witnessed alias.  Keep the list here, at the provenance
# boundary, so a string such as ``"false"`` cannot become authority through
# Python's generic ``bool(...)`` coercion after the typed carrier is decoded.
_SELECTOR_BOOLEAN_FIELDS = frozenset(
    {
        "allow_implicit_subsection_one_table",
        "allow_unique_descendant_table",
        "source_column_only",
        "source_live_column_recovery_invalid",
        "source_names_containing_target",
        "source_names_table",
        "source_reference_group",
    }
)

# These source-owned counters gate selector resolution or a physical-table
# claim. JSON booleans must not cross this waist as integers (``bool`` is an
# ``int`` subclass in Python).  The table/schedule lowerers have emitted
# unsigned digit strings for a few legacy carriers, so those strings remain
# admissible here and are still decoded by the phase-local integer helpers.
# ``expected_table_count`` retains its historical literal ``"1"`` compatibility
# carrier accepted by its replay comparison.
_SELECTOR_INTEGER_FIELDS = frozenset(
    {
        "after_column_index",
        "anchor_ordinal",
        "before_column_index",
        "beginning_insert_index",
        "column_index",
        "entry_index",
        "expected_table_count",
        "relation_column_index",
        "row_index",
        "row_number",
        "source_table_column_index",
        "source_table_entry_group_column_index",
        "source_table_row_number",
    }
)
_SELECTOR_INTEGER_STRING_COMPAT_FIELDS = frozenset(
    {
        "after_column_index",
        "before_column_index",
        "beginning_insert_index",
        "column_index",
        "entry_index",
        "relation_column_index",
        "row_index",
        "row_number",
        "source_table_column_index",
        "source_table_entry_group_column_index",
        "source_table_row_number",
    }
)

# Selected-column table selectors carry a source-owned column scope and, for
# live-column recovery, a source-column → live-column correspondence.  Both
# are nested numeric carriers rather than ordinary string lists; validate them
# before a resolver turns a malformed pair into an empty/default scope.
_SELECTOR_INTEGER_LIST_FIELDS = frozenset({"column_indices"})
_SELECTOR_INTEGER_PAIR_FIELDS = frozenset({"selected_column_live_anchor_indices"})

# Selected-column table insertion carries one typed ``[column, anchor]`` pair
# per source-named column. The replay resolver historically called ``str`` on
# the anchor member, which let a numeric/boolean/object carrier silently name a
# different live preimage. Keep this shape check at the provenance waist so a
# malformed pair cannot acquire replay authority downstream.
_SELECTOR_ANCHOR_PAIR_FIELDS = frozenset(
    {"selected_column_anchor_texts", "selected_column_anchor_match_texts"}
)

# Selector carriers use these strings as target/action or source-witness
# fields; accepting a present scalar through ``str(...)`` would let malformed
# JSON select a different replay lane (or erase the type of the source claim).
# The set is deliberately phase-local: these are the fields whose owning
# selector families currently promise string values at the provenance waist.
_SELECTOR_STRING_FIELDS = frozenset(
    {
        "anchor",
        "anchor_child_kind",
        "anchor_child_label",
        "anchor_entry_label",
        "anchor_text",
        "claim_id",
        "connector_text",
        "direction",
        "entry_label",
        "entry_carrier_family",
        "heading_text",
        "inserted_label",
        "inserted_text",
        "logical_target",
        "match_scope",
        "match_text",
        "placement_family",
        "replacement_payload_form",
        "replacement_text",
        "relation_scope",
        "relating_text",
        "rule_id",
        "row_index_mode",
        "source_anchor_form",
        "source_anchor_child_label",
        "source_anchor_normalized_text",
        "source_anchor_rule_id",
        "source_anchor_text",
        "source_antecedent_id",
        "source_antecedent_text",
        "source_deictic_antecedent_kind",
        "source_deictic_antecedent_id",
        "source_deictic_antecedent_text",
        "source_deictic_antecedent",
        "source_deictic_context",
        "source_deictic_reference",
        "source_deictic_resolution",
        "source_deictic_sibling_id",
        "source_deictic_source_id",
        "source_deictic_source_ref",
        "source_deictic_source_title",
        "source_entry_instruction_rule_id",
        "source_parent_id",
        "source_parent_mode",
        "source_parent_rule_id",
        "source_relating_anchor_preimage_rule_id",
        "source_relating_text",
        "source_table_alias_match_context",
        "source_table_alias_match_mode",
        "source_table_alias_match_stem",
        "source_table_alias_normalized_text",
        "source_table_alias_rule_id",
        "source_table_alias_source_text",
        "source_table_mode",
        "source_table_context_parent_id",
        "source_table_context_rule_id",
        "source_table_context_section",
        "source_table_context_instruction",
        "source_table_entry_group_column_rule_id",
        "source_table_witness_id",
        "source_table_witness_text",
        "source_recovery_rule_id",
        "source_context",
        "source_context_rule_id",
        "source_construct_rule_id",
        "source_column_preservation_rule_id",
        "source_live_column_recovery_rule_id",
        "source_payload_mode",
        "source_payload_element_id",
        "source_payload_shape",
        "source_inserted_text",
        "source_parent_instruction",
        "source_parent_range_start",
        "source_parent_section_label",
        "source_parent_subsection_label",
        "source_reference_group_act",
        "source_reference_group_text",
        "source_selector_mode",
        "source_row_id",
        "source_row_text",
        "source_sibling_id",
        "source_sibling_label",
        "source_sha256",
        "source_statute_id",
        "source_provision",
        "source_table_section",
        "source_principal_act_witness",
        "source_target_title",
        "source_target_title_witness",
        "table_carrier_rule_id",
        "table_carrier_source",
        "table_column_text_action",
        "table_label",
        "original_target",
        "preimage_mode",
        "selector_mode",
        "section_label",
        "table_column_entry_action",
        "table_child_anchor_kind",
        "table_child_anchor_label",
        "table_child_insert_direction",
    }
)

# Table and schedule selectors carry several source-named entries as arrays.
# Replay used to stringify each member before resolving it, so a
# numeric/boolean member could silently become a live row or schedule anchor.
# Keep the list container and every member typed before the selector reaches a
# replay resolver.
_SELECTOR_STRING_LIST_FIELDS = frozenset(
    {
        "anchors",
        "entry_labels",
        "relating_texts",
        "replacement_texts",
        "row_anchor_texts",
        "source_payload_entries",
        "source_table_alias_kinds",
        "source_deictic_source_id_witness",
    }
)


def _selector_field_raw_witness(value: object) -> str:
    """Return a bounded witness for a malformed selector field."""

    return str(value)[:120]


def _selector_boolean_shape_error(
    payload: dict[str, Any],
) -> tuple[str, str] | None:
    """Return the first present selector flag that is not a JSON boolean.

    Selector JSON is a persisted phase-boundary carrier.  A present value must
    retain its source type; accepting ``"false"`` or ``0`` and later applying
    ``bool(value)`` would silently widen a target-resolution or alias lane.
    Unknown fields remain forward-compatible and are validated by their owning
    selector family when that family gains a typed schema.
    """

    for field_name in sorted(_SELECTOR_BOOLEAN_FIELDS):
        if field_name not in payload:
            continue
        value = payload[field_name]
        if not isinstance(value, bool):
            return field_name, _selector_field_raw_witness(value)
    return None


def _selector_integer_shape_error(
    payload: dict[str, Any],
) -> tuple[str, str] | None:
    """Return the first present selector integer with the wrong shape."""

    for field_name in sorted(_SELECTOR_INTEGER_FIELDS):
        if field_name not in payload:
            continue
        value = payload[field_name]
        if isinstance(value, bool) or isinstance(value, float) or isinstance(
            value, (list, tuple, dict)
        ):
            return field_name, _selector_field_raw_witness(value)
        if isinstance(value, int):
            continue
        if field_name in _SELECTOR_INTEGER_STRING_COMPAT_FIELDS and isinstance(
            value, str
        ):
            normalized = value.strip()
            if normalized and normalized.isascii() and normalized.isdigit():
                continue
        if field_name == "expected_table_count" and value == "1":
            continue
        if not isinstance(value, int):
            return field_name, _selector_field_raw_witness(value)
    return None


def _selector_anchor_pair_shape_error(
    payload: dict[str, Any],
) -> tuple[str, str] | None:
    """Return the first malformed selected-column anchor pair.

    Column indices retain the legacy integer/digit-string carrier accepted by
    the table resolver; anchor text itself must already be a string. Empty
    lists remain a typed-but-semantic error owned by the table selector, while
    malformed members are blocked here before any ``str(...)`` normalization.
    """

    for field_name in sorted(_SELECTOR_ANCHOR_PAIR_FIELDS):
        if field_name not in payload:
            continue
        value = payload[field_name]
        if not isinstance(value, (list, tuple)):
            return field_name, "not_list"
        for item in value:
            if not isinstance(item, (list, tuple)) or len(item) != 2:
                return field_name, "item_not_pair"
            column_index, anchor = item
            if isinstance(column_index, bool) or not isinstance(
                column_index, (int, str)
            ):
                return field_name, "column_index_not_integer"
            if isinstance(column_index, str) and not column_index.strip().isdigit():
                return field_name, "column_index_not_integer"
            if not isinstance(anchor, str):
                return field_name, "anchor_not_string"
    return None


def _selector_integer_list_shape_error(
    payload: dict[str, Any],
) -> tuple[str, str] | None:
    """Return a malformed source-owned list of integer column indices."""

    for field_name in sorted(_SELECTOR_INTEGER_LIST_FIELDS):
        if field_name not in payload:
            continue
        value = payload[field_name]
        if isinstance(value, str):
            items: tuple[object, ...] = tuple(
                part.strip() for part in value.split(",") if part.strip()
            )
        elif isinstance(value, (list, tuple)):
            items = tuple(value)
        else:
            return field_name, "not_list"
        for item in items:
            if isinstance(item, bool) or not isinstance(item, (int, str)):
                return field_name, "item_not_integer"
            if isinstance(item, str) and not item.strip().isdigit():
                return field_name, "item_not_integer"
    return None


def _selector_integer_pair_shape_error(
    payload: dict[str, Any],
) -> tuple[str, str] | None:
    """Return a malformed source-column → live-column integer pair list."""

    for field_name in sorted(_SELECTOR_INTEGER_PAIR_FIELDS):
        if field_name not in payload:
            continue
        value = payload[field_name]
        if not isinstance(value, (list, tuple)):
            return field_name, "not_list"
        for item in value:
            if not isinstance(item, (list, tuple)) or len(item) != 2:
                return field_name, "item_not_pair"
            source_column, live_column = item
            for column_name, column in (
                ("source_column", source_column),
                ("live_column", live_column),
            ):
                if isinstance(column, bool) or not isinstance(column, (int, str)):
                    return field_name, f"{column_name}_not_integer"
                if isinstance(column, str) and not column.strip().isdigit():
                    return field_name, f"{column_name}_not_integer"
    return None


def _selector_string_shape_error(
    payload: dict[str, Any],
) -> tuple[str, str] | None:
    """Return the first present selector string field with wrong shape."""

    for field_name in sorted(_SELECTOR_STRING_FIELDS):
        if field_name not in payload:
            continue
        value = payload[field_name]
        if not isinstance(value, str):
            return field_name, _selector_field_raw_witness(value)
    return None


def _selector_string_list_shape_error(
    payload: dict[str, Any],
) -> tuple[str, str] | None:
    """Return the first malformed selector list of source-named strings."""

    for field_name in sorted(_SELECTOR_STRING_LIST_FIELDS):
        if field_name not in payload:
            continue
        value = payload[field_name]
        if not isinstance(value, (list, tuple)):
            return field_name, "not_list"
        for item in value:
            if not isinstance(item, str):
                return field_name, "item_not_string"
    return None


def _json_dict_note(op: LegalOperation, prefix: str) -> dict[str, Any] | None:
    for note in getattr(op, "provenance_tags", ()) or ():
        note_text = str(note)
        if not note_text.startswith(prefix):
            continue
        try:
            payload = json.loads(note_text[len(prefix) :])
        except json.JSONDecodeError:
            return None
        if isinstance(payload, dict):
            return payload
    return None


def _malformed_selector_note(op: LegalOperation) -> UKMalformedSelectorNote | None:
    """Return the first malformed recognized selector note, if any.

    This is deliberately separate from ``_json_dict_note``: the latter remains
    a small selector projection helper, while replay needs to distinguish an
    absent selector from a present-but-corrupt typed carrier. JSON objects are
    the only admitted selector payload shape; arrays, scalars, ``null``, and
    invalid JSON are all blocking evidence rather than a generic fallback.
    """

    for note in getattr(op, "provenance_tags", ()) or ():
        note_text = str(note)
        for prefix in _SELECTOR_NOTE_PREFIXES:
            if not note_text.startswith(prefix):
                continue
            raw_payload = note_text[len(prefix) :]
            try:
                payload = json.loads(raw_payload)
            except json.JSONDecodeError:
                return UKMalformedSelectorNote(
                    prefix=prefix,
                    reason="invalid_json",
                    raw_preview=note_text[:400],
                )
            if not isinstance(payload, dict):
                return UKMalformedSelectorNote(
                    prefix=prefix,
                    reason="non_object_payload",
                    raw_preview=note_text[:400],
                )
            boolean_shape_error = _selector_boolean_shape_error(payload)
            if boolean_shape_error is not None:
                field_name, field_raw = boolean_shape_error
                return UKMalformedSelectorNote(
                    prefix=prefix,
                    reason=f"invalid_typed_shape:{field_name}_not_boolean",
                    raw_preview=note_text[:400],
                    field_name=field_name,
                    field_raw=field_raw,
                )
            integer_shape_error = _selector_integer_shape_error(payload)
            if integer_shape_error is not None:
                field_name, field_raw = integer_shape_error
                return UKMalformedSelectorNote(
                    prefix=prefix,
                    reason=f"invalid_typed_shape:{field_name}_not_integer",
                    raw_preview=note_text[:400],
                    field_name=field_name,
                    field_raw=field_raw,
                )
            anchor_pair_shape_error = _selector_anchor_pair_shape_error(payload)
            if anchor_pair_shape_error is not None:
                field_name, reason = anchor_pair_shape_error
                return UKMalformedSelectorNote(
                    prefix=prefix,
                    reason=f"invalid_typed_shape:{field_name}_{reason}",
                    raw_preview=note_text[:400],
                    field_name=field_name,
                    field_raw=reason,
                )
            integer_list_shape_error = _selector_integer_list_shape_error(payload)
            if integer_list_shape_error is not None:
                field_name, reason = integer_list_shape_error
                return UKMalformedSelectorNote(
                    prefix=prefix,
                    reason=f"invalid_typed_shape:{field_name}_{reason}",
                    raw_preview=note_text[:400],
                    field_name=field_name,
                    field_raw=reason,
                )
            integer_pair_shape_error = _selector_integer_pair_shape_error(payload)
            if integer_pair_shape_error is not None:
                field_name, reason = integer_pair_shape_error
                return UKMalformedSelectorNote(
                    prefix=prefix,
                    reason=f"invalid_typed_shape:{field_name}_{reason}",
                    raw_preview=note_text[:400],
                    field_name=field_name,
                    field_raw=reason,
                )
            string_list_shape_error = _selector_string_list_shape_error(payload)
            if string_list_shape_error is not None:
                field_name, reason = string_list_shape_error
                return UKMalformedSelectorNote(
                    prefix=prefix,
                    reason=f"invalid_typed_shape:{field_name}_{reason}",
                    raw_preview=note_text[:400],
                    field_name=field_name,
                    field_raw=reason,
                )
            string_shape_error = _selector_string_shape_error(payload)
            if string_shape_error is not None:
                field_name, field_raw = string_shape_error
                return UKMalformedSelectorNote(
                    prefix=prefix,
                    reason=f"invalid_typed_shape:{field_name}_not_string",
                    raw_preview=note_text[:400],
                    field_name=field_name,
                    field_raw=field_raw,
                )
            break
    return None


_REWRITE_WITNESS_REQUIRED_KEYS = frozenset(
    {"effect_witness", "extraction_witness", "target_expansion_witness"}
)


def _rewrite_witness_shape_error(data: Mapping[str, Any]) -> str | None:
    """Return a stable reason for coercive rewrite-witness fields.

    The JSON-safe sidecar is a typed carrier.  ``_lowered_witness_from_payload_data``
    historically used ``dict.get(..., default)`` and ``int(...)`` while
    rehydrating it, which meant a present boolean, numeric string, or malformed
    nested container could become a different witness without a residual.  Keep
    omitted legacy optional fields compatible, but reject present values whose
    shape would otherwise be coerced.
    """

    def _string_field_error(
        container: Mapping[str, Any], field_name: str, *, allow_none: bool = False
    ) -> str | None:
        if field_name not in container:
            return None
        value = container[field_name]
        if allow_none and value is None:
            return None
        if not isinstance(value, str):
            return f"invalid_typed_shape:{field_name}_not_string"
        return None

    for field_name in sorted(_REWRITE_WITNESS_REQUIRED_KEYS):
        if not isinstance(data.get(field_name), Mapping):
            return f"invalid_typed_shape:{field_name}_not_object"

    error = _string_field_error(data, "op_id")
    if error is not None:
        return error

    for field_name in ("target", "source"):
        if field_name in data and not isinstance(data[field_name], Mapping):
            return f"invalid_typed_shape:{field_name}_not_object"

    if "action" in data:
        action = data["action"]
        if not isinstance(action, str):
            return "invalid_typed_shape:action_not_string"
        try:
            # Keep the codec's legacy text-patch aliases admissible while
            # rejecting an unknown action before the witness is rehydrated.
            structural_action_from_str(action)
        except ValueError:
            return "invalid_typed_shape:action_unknown"

    target_data = data.get("target")
    if isinstance(target_data, Mapping) and "path" in target_data:
        raw_path = target_data["path"]
        if not isinstance(raw_path, (list, tuple)):
            return "invalid_typed_shape:target_path_not_list"
        for item in raw_path:
            if not isinstance(item, (list, tuple)) or len(item) != 2:
                return "invalid_typed_shape:target_path_entry_not_pair"
            if any(not isinstance(value, str) for value in item):
                return "invalid_typed_shape:target_path_entry_not_string"
    if isinstance(target_data, Mapping) and "special" in target_data:
        special = target_data["special"]
        if special is not None:
            if not isinstance(special, str):
                return "invalid_typed_shape:target_special_not_string"
            try:
                FacetKind(special)
            except ValueError:
                return "invalid_typed_shape:target_special_unknown"
    if isinstance(target_data, Mapping) and "root" in target_data:
        root = target_data["root"]
        if root is not None and (not isinstance(root, str) or not root):
            return "invalid_typed_shape:target_root_not_nonempty_string"
    if isinstance(target_data, Mapping) and "ordinals" in target_data:
        raw_ordinals = target_data["ordinals"]
        if not isinstance(raw_ordinals, (list, tuple)):
            return "invalid_typed_shape:target_ordinals_not_list"
        seen_indices: set[int] = set()
        for pair in raw_ordinals:
            if not isinstance(pair, (list, tuple)) or len(pair) != 2:
                return "invalid_typed_shape:target_ordinal_entry_not_pair"
            index, ordinal = pair
            if (
                isinstance(index, bool)
                or not isinstance(index, int)
                or isinstance(ordinal, bool)
                or not isinstance(ordinal, int)
            ):
                return "invalid_typed_shape:target_ordinal_entry_not_integer"
            if index in seen_indices:
                return "invalid_typed_shape:target_ordinal_duplicate_index"
            if index < 0 or ordinal < 1:
                return "invalid_typed_shape:target_ordinal_out_of_range"
            seen_indices.add(index)

    source_data = data.get("source")
    if isinstance(source_data, Mapping):
        for field_name in ("statute_id", "title", "effective", "raw_text"):
            error = _string_field_error(source_data, field_name)
            if error is not None:
                return error

    effect_data = cast(Mapping[str, Any], data["effect_witness"])
    for field_name in (
        "effect_id",
        "affected_provisions_raw",
        "affecting_provisions_raw",
        "effect_type_raw",
        "comments_raw",
        "authority_layer",
    ):
        error = _string_field_error(effect_data, field_name)
        if error is not None:
            return error

    text_rewrite_data = data.get("text_rewrite_witness")
    if isinstance(text_rewrite_data, Mapping):
        for field_name in ("primary_match", "primary_replacement"):
            error = _string_field_error(text_rewrite_data, field_name, allow_none=True)
            if error is not None:
                return error
        error = _string_field_error(text_rewrite_data, "rewrite_source")
        if error is not None:
            return error

    insertion_anchor_data = data.get("insertion_anchor_witness")
    if isinstance(insertion_anchor_data, Mapping):
        for field_name in ("preceding_eid", "following_eid"):
            error = _string_field_error(insertion_anchor_data, field_name, allow_none=True)
            if error is not None:
                return error
        error = _string_field_error(insertion_anchor_data, "anchor_source")
        if error is not None:
            return error

    sequence = data.get("sequence")
    if "sequence" in data and (
        isinstance(sequence, bool) or not isinstance(sequence, int)
    ):
        return "invalid_typed_shape:sequence_not_integer"

    applicability = effect_data.get("applicability")
    if "applicability" in effect_data and not isinstance(applicability, Mapping):
        return "invalid_typed_shape:applicability_not_object"
    if isinstance(applicability, Mapping):
        error = _string_field_error(applicability, "effective_date", allow_none=True)
        if error is not None:
            return error
        error = _string_field_error(applicability, "effect_type_raw")
        if error is not None:
            return error
        for field_name in ("requires_applied", "applied"):
            if field_name not in applicability:
                continue
            if not isinstance(applicability[field_name], bool):
                return f"invalid_typed_shape:{field_name}_not_boolean"
        if "in_force_dates" in applicability and not isinstance(
            applicability["in_force_dates"], (list, tuple)
        ):
            return "invalid_typed_shape:in_force_dates_not_list"
        in_force_dates = applicability.get("in_force_dates")
        if isinstance(in_force_dates, (list, tuple)) and any(
            not isinstance(value, str) for value in in_force_dates
        ):
            return "invalid_typed_shape:in_force_dates_entry_not_string"

    expansion_data = cast(Mapping[str, Any], data["target_expansion_witness"])
    for field_name in ("original_ref", "expansion_source"):
        error = _string_field_error(expansion_data, field_name)
        if error is not None:
            return error
    if "expanded_refs" in expansion_data and not isinstance(
        expansion_data["expanded_refs"], (list, tuple)
    ):
        return "invalid_typed_shape:expanded_refs_not_list"
    expanded_refs = expansion_data.get("expanded_refs")
    if isinstance(expanded_refs, (list, tuple)) and any(
        not isinstance(value, str) for value in expanded_refs
    ):
        return "invalid_typed_shape:expanded_refs_entry_not_string"

    extraction_data = cast(Mapping[str, Any], data["extraction_witness"])
    for field_name in ("effect_id", "authority_layer", "extracted_text"):
        error = _string_field_error(extraction_data, field_name)
        if error is not None:
            return error
    for field_name in ("extracted_tag", "extraction_failure_kind"):
        error = _string_field_error(extraction_data, field_name, allow_none=True)
        if error is not None:
            return error
    for field_name in ("extracted_source_present", "metadata_fallback_used"):
        if field_name not in extraction_data:
            continue
        if not isinstance(extraction_data[field_name], bool):
            return f"invalid_typed_shape:{field_name}_not_boolean"

    if text_rewrite_data is not None:
        if not isinstance(text_rewrite_data, Mapping):
            return "invalid_typed_shape:text_rewrite_witness_not_object"
        for field_name in ("occurrence", "end_occurrence"):
            if field_name not in text_rewrite_data:
                continue
            value = text_rewrite_data[field_name]
            if isinstance(value, bool) or not isinstance(value, int):
                return f"invalid_typed_shape:{field_name}_not_integer"
        if "alternatives" in text_rewrite_data and not isinstance(
            text_rewrite_data["alternatives"], (list, tuple)
        ):
            return "invalid_typed_shape:alternatives_not_list"
        alternatives = text_rewrite_data.get("alternatives")
        if isinstance(alternatives, (list, tuple)):
            for item in alternatives:
                if (
                    not isinstance(item, (list, tuple))
                    or len(item) != 2
                    or any(not isinstance(value, str) for value in item)
                ):
                    return "invalid_typed_shape:alternatives_item_not_pair"

    if insertion_anchor_data is not None and not isinstance(
        insertion_anchor_data, Mapping
    ):
        return "invalid_typed_shape:insertion_anchor_witness_not_object"
    return None


def _decode_rewrite_witness_data(
    data: object,
    *,
    carrier: str,
    raw_preview: str,
) -> tuple[object | None, UKMalformedRewriteWitnessNote | None]:
    """Validate/rehydrate one JSON witness carrier without hiding failures.

    The actual typed conversion lives in ``witness_sidecars``.  This local
    decoder deliberately imports it lazily to avoid the existing module cycle
    (``witness_sidecars`` imports these note constants).  The return keeps the
    malformed carrier available to the replay boundary while callers that only
    need a witness can safely receive ``None``.
    """

    if not isinstance(data, Mapping):
        return None, UKMalformedRewriteWitnessNote(
            carrier=carrier,
            reason="non_object_payload",
            raw_preview=raw_preview[:400],
        )
    missing_keys = tuple(
        sorted(_REWRITE_WITNESS_REQUIRED_KEYS - set(data))
    )
    if missing_keys:
        return None, UKMalformedRewriteWitnessNote(
            carrier=carrier,
            reason="missing_required_keys",
            raw_preview=raw_preview[:400],
            missing_keys=missing_keys,
        )
    shape_error = _rewrite_witness_shape_error(cast(Mapping[str, Any], data))
    if shape_error is not None:
        return None, UKMalformedRewriteWitnessNote(
            carrier=carrier,
            reason=shape_error,
            raw_preview=raw_preview[:400],
        )
    # Importing here avoids provenance_notes ↔ witness_sidecars import cycle.
    from lawvm.uk_legislation.witness_sidecars import _lowered_witness_from_payload_data

    try:
        return _lowered_witness_from_payload_data(cast(Mapping[str, Any], data)), None
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError) as exc:
        return None, UKMalformedRewriteWitnessNote(
            carrier=carrier,
            reason=f"invalid_typed_shape:{type(exc).__name__}",
            raw_preview=raw_preview[:400],
        )


def _malformed_rewrite_witness_note(
    op: LegalOperation,
) -> UKMalformedRewriteWitnessNote | None:
    """Return the first malformed recognized rewrite-witness carrier."""

    payload = getattr(op, "payload", None)
    attrs = getattr(payload, "attrs", None) if payload is not None else None
    if isinstance(attrs, Mapping) and "rewrite_witness" in attrs:
        value = attrs.get("rewrite_witness")
        note = _decode_rewrite_witness_data(
            value,
            carrier="payload.rewrite_witness",
            raw_preview=repr(value),
        )[1]
        if note is not None:
            return note
    for note in getattr(op, "provenance_tags", ()) or ():
        note_text = str(note)
        if not note_text.startswith(NOTE_REWRITE_WITNESS):
            continue
        raw_payload = note_text[len(NOTE_REWRITE_WITNESS) :]
        try:
            parsed = json.loads(raw_payload) if raw_payload else None
        except json.JSONDecodeError:
            return UKMalformedRewriteWitnessNote(
                carrier="provenance_tag",
                reason="invalid_json",
                raw_preview=note_text[:400],
            )
        malformed = _decode_rewrite_witness_data(
            parsed,
            carrier="provenance_tag",
            raw_preview=note_text,
        )[1]
        if malformed is not None:
            return malformed
    return None


def _table_cell_selector(op: LegalOperation) -> dict[str, Any] | None:
    """Return UK table-cell selector data carried on a lowered text op."""
    return _json_dict_note(op, NOTE_TABLE_CELL_SELECTOR)


def _crossheading_group_repeal_selector(op: LegalOperation) -> dict[str, Any] | None:
    """Return UK cross-heading group repeal selector data."""
    return _json_dict_note(op, NOTE_CROSSHEADING_GROUP_REPEAL_SELECTOR)


def _table_row_insert_selector(op: LegalOperation) -> dict[str, Any] | None:
    """Return UK table-row insertion selector data carried on a lowered insert op."""
    return _json_dict_note(op, NOTE_TABLE_ROW_INSERT_SELECTOR)


def _table_row_replace_selector(op: LegalOperation) -> dict[str, Any] | None:
    """Return UK table-row replacement selector data carried on a lowered replace op."""
    return _json_dict_note(op, NOTE_TABLE_ROW_REPLACE_SELECTOR)


def _historical_table_replace_selector(op: LegalOperation) -> dict[str, Any] | None:
    """Return the source-pinned selector for a logical table substitution.

    A UK source may name ``s. 98 Table`` while the enacted IR stores the table
    below a transparent subsection/paragraph carrier.  This selector is emitted
    only by the validated historical-table lowering lane; replay uses it to
    resolve one physical descendant table, never to broaden a normal replace.
    """
    return _json_dict_note(op, NOTE_HISTORICAL_TABLE_REPLACE_SELECTOR)


def _table_column_insert_selector(op: LegalOperation) -> dict[str, Any] | None:
    """Return UK table-column insertion selector data carried on a lowered insert op."""
    return _json_dict_note(op, NOTE_TABLE_COLUMN_INSERT_SELECTOR)


def _table_cell_child_list_insert_selector(op: LegalOperation) -> dict[str, Any] | None:
    """Return UK table-cell child-list insertion selector data."""
    return _json_dict_note(op, NOTE_TABLE_CELL_CHILD_LIST_INSERT_SELECTOR)


def _schedule_list_entry_table_rows_selector(op: LegalOperation) -> dict[str, Any] | None:
    """Return UK schedule-list table-row insertion selector data."""
    return _json_dict_note(op, NOTE_SCHEDULE_LIST_ENTRY_TABLE_ROWS_SELECTOR)


def _schedule_table_end_rows_selector(op: LegalOperation) -> dict[str, Any] | None:
    """Return UK schedule table end-row insertion selector data."""
    return _json_dict_note(op, NOTE_SCHEDULE_TABLE_END_ROWS_SELECTOR)


def _schedule_list_entry_selector(op: LegalOperation) -> dict[str, Any] | None:
    """Return UK schedule-list-entry selector data carried on a lowered insert op."""
    return _json_dict_note(op, NOTE_SCHEDULE_LIST_ENTRY_SELECTOR)


def _schedule_list_entry_repeal_selector(op: LegalOperation) -> dict[str, Any] | None:
    """Return UK schedule-list-entry selector data carried on a lowered repeal op."""
    return _json_dict_note(op, NOTE_SCHEDULE_LIST_ENTRY_REPEAL_SELECTOR)


def _schedule_list_entry_replace_selector(op: LegalOperation) -> dict[str, Any] | None:
    """Return UK schedule-list-entry selector data carried on a lowered replace op."""
    return _json_dict_note(op, NOTE_SCHEDULE_LIST_ENTRY_REPLACE_SELECTOR)
