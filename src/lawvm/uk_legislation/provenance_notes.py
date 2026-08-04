"""Structured provenance-note keys and decoders for UK replay ops."""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from lawvm.core.ir import LegalOperation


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
            break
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
