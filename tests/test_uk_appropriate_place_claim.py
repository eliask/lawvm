"""Tests for the UK appropriate-place insert manual claim.

Covers (per AGENTS.md §15):
  - claim schema + dict round-trip
  - validator accepts a valid owned claim (each position form)
  - validator rejects unsupported / mismatched / anchored / occupied claims
    across all three stages (schema, source-binding, position-consistency)
  - gate emits the insert at the claimed position when validated, and withholds
    (no operation) when unvalidated
  - registry registration (proof semantic + candidate rule ids)
"""
from __future__ import annotations

import json
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import pytest

from lawvm.core.ir import IRNode, IRStatute, LegalAddress
from lawvm.core.semantic_types import IRNodeKind
from lawvm.tools.uk_semantic_claims import UK_OPERATION_FAMILY_PROOF_SEMANTICS
from lawvm.uk_legislation.appropriate_place_claim import (
    APPROPRIATE_PLACE_CANDIDATE_RULE_ID,
    APPROPRIATE_PLACE_DEFINITION_ENTRY_CANDIDATE_RULE_ID,
    APPROPRIATE_PLACE_DEFINITION_ENTRY_CLAIM_KIND,
    APPROPRIATE_PLACE_INDEX_ENTRY_CLAIM_KIND,
    APPROPRIATE_PLACE_INDEX_ENTRY_CANDIDATE_RULE_ID,
    APPROPRIATE_PLACE_INSERT_CLAIM_KIND,
    APPROPRIATE_PLACE_INSERT_EMITTED_RULE_ID,
    APPROPRIATE_PLACE_INSERT_WITHHELD_RULE_ID,
    APPROPRIATE_PLACE_INSERT_WITHHELD_UNSUPPORTED_CONTAINER_RULE_ID,
    APPROPRIATE_PLACE_INSERT_WITHHELD_UNSUPPORTED_POSITION_RULE_ID,
    APPROPRIATE_PLACE_INSERT_WITHHELD_TARGET_CARRIER_RULE_ID,
    APPROPRIATE_PLACE_POSITION_PROOF_SEMANTIC,
    CONTAINER_TABLE_ROW,
    CONTAINER_LOCAL_LIST_ENTRY,
    CLAIM_REJECTED_POSITION_RULE_ID,
    CLAIM_REJECTED_NUMERIC_WITNESS_RULE_ID,
    CLAIM_REJECTED_SCHEMA_RULE_ID,
    CLAIM_REJECTED_SOURCE_MISMATCH_RULE_ID,
    CLAIM_VALIDATED_RULE_ID,
    POSITION_ALPHABETICAL_INDEX,
    POSITION_FOLLOWING_SIBLING,
    POSITION_PRECEDING_SIBLING,
    AppropriatePlaceInsertClaim,
    claim_from_dict,
    gate_appropriate_place_insert,
    validate_appropriate_place_claim,
)
from lawvm.uk_legislation.manual_claim_templates import (
    UK_MANUAL_CLAIM_TEMPLATE_RULE_IDS,
)

# A real-shaped appropriate-place definition-entry insert snippet.
_DEF_SNIPPET = 'At the appropriate place insert "widget" means a small device.'
# A real-shaped general appropriate-place insert snippet (no named anchor).
_GEN_SNIPPET = "At the appropriate place insert the following entry."

_LIST = ("apple", "banana", "zebra")
_TABLE_ROWS = (
    ("Northern Ireland Troubles (Legacy and Reconciliation) Act 2023",),
    ("section 26", "revocation of immunity under that Act", "making of false statements"),
)


def _alpha_claim(**overrides: Any) -> AppropriatePlaceInsertClaim:
    base = AppropriatePlaceInsertClaim(
        claim_id="claim-1",
        claim_kind=APPROPRIATE_PLACE_DEFINITION_ENTRY_CLAIM_KIND,
        statute_id="ukpga/2008/17",
        effect_id="e-77",
        target_list_eid="s31-defs",
        entry_label="widget",
        entry_text='"widget" means a small device.',
        source_snippet=_DEF_SNIPPET,
        position_kind=POSITION_ALPHABETICAL_INDEX,
        alphabetical_index=1,
        claimant="reviewer",
        claim_status="proposed",
    )
    return replace(base, **overrides)


def _preceding_claim(**overrides: Any) -> AppropriatePlaceInsertClaim:
    base = AppropriatePlaceInsertClaim(
        claim_id="claim-2",
        claim_kind=APPROPRIATE_PLACE_INSERT_CLAIM_KIND,
        statute_id="ukpga/2008/17",
        effect_id="e-78",
        target_list_eid="s276-list",
        entry_label="mango",
        entry_text="mango entry text",
        source_snippet=_GEN_SNIPPET,
        position_kind=POSITION_PRECEDING_SIBLING,
        preceding_sibling_eid="banana",
    )
    return replace(base, **overrides)


# ── schema / round-trip ──────────────────────────────────────────────────────
def test_claim_dict_round_trip() -> None:
    claim = _alpha_claim()
    assert claim_from_dict(claim.to_dict()) == claim


def test_claim_from_dict_defaults() -> None:
    claim = claim_from_dict(
        {
            "claim_id": "c",
            "claim_kind": APPROPRIATE_PLACE_INSERT_CLAIM_KIND,
            "statute_id": "s",
            "effect_id": "e",
            "target_list_eid": "L",
            "entry_text": "t",
            "source_snippet": _GEN_SNIPPET,
            "position_kind": POSITION_ALPHABETICAL_INDEX,
            "alphabetical_index": 0,
        }
    )
    assert claim.alphabetical_index == 0
    assert claim.preceding_sibling_eid == ""
    assert claim.claim_status == "proposed"


@pytest.mark.parametrize("bad_index", [True, "1", 1.5, []])
def test_claim_from_dict_preserves_invalid_alphabetical_index_witness(
    bad_index: object,
) -> None:
    row: dict[str, object] = {
        "claim_id": "bad-index",
        "claim_kind": APPROPRIATE_PLACE_INSERT_CLAIM_KIND,
        "statute_id": "s",
        "effect_id": "e",
        "target_list_eid": "L",
        "entry_text": "t",
        "source_snippet": _GEN_SNIPPET,
        "position_kind": POSITION_PRECEDING_SIBLING,
        "preceding_sibling_eid": "existing",
        "alphabetical_index": bad_index,
    }

    claim = claim_from_dict(row)

    assert claim.alphabetical_index == -1
    assert claim.alphabetical_index_raw == str(bad_index)
    assert claim.to_dict()["alphabetical_index_raw"] == str(bad_index)
    validation = validate_appropriate_place_claim(claim)
    assert not validation.validated
    assert validation.rule_id == CLAIM_REJECTED_NUMERIC_WITNESS_RULE_ID
    assert validation.detail["alphabetical_index_raw"] == str(bad_index)


def test_claim_from_dict_preserves_alphabetical_index_witness_round_trip() -> None:
    row = _alpha_claim(alphabetical_index=-1, alphabetical_index_raw="NaN").to_dict()

    claim = claim_from_dict(row)

    assert claim.alphabetical_index == -1
    assert claim.alphabetical_index_raw == "NaN"
    assert claim_from_dict(claim.to_dict()) == claim


def test_multi_row_table_claim_round_trips_as_json_lists() -> None:
    claim = replace(
        _preceding_claim(),
        claim_kind=APPROPRIATE_PLACE_INDEX_ENTRY_CLAIM_KIND,
        target_list_eid="section-379",
        entry_label=_TABLE_ROWS[0][0],
        entry_text=_TABLE_ROWS[1][0],
        container_kind=CONTAINER_TABLE_ROW,
        relating_column_index=1,
        preceding_sibling_eid="Public Order Act 2023",
        table_rows=_TABLE_ROWS,
        target_address=LegalAddress(path=(("section", "379"),), root="body"),
    )

    encoded = claim.to_dict()
    assert encoded["table_rows"] == [list(row) for row in _TABLE_ROWS]
    # The persisted projection must be JSON-safe and restore the immutable
    # typed carrier without changing any source-owned cell.
    assert json.loads(json.dumps(encoded))["table_rows"] == encoded["table_rows"]
    assert claim_from_dict(encoded) == claim


@pytest.mark.parametrize(
    "bad_rows",
    ["not-a-row-list", [], [[]], [["ok", 3]], [[True]]],
)
def test_claim_from_dict_rejects_malformed_multi_row_payload(bad_rows: object) -> None:
    row: dict[str, object] = {
        "claim_id": "bad-table-rows",
        "claim_kind": APPROPRIATE_PLACE_INDEX_ENTRY_CLAIM_KIND,
        "statute_id": "ukpga/2020/17",
        "effect_id": "e-table",
        "target_list_eid": "section-379",
        "entry_label": "Act",
        "entry_text": "section 26",
        "source_snippet": _GEN_SNIPPET,
        "position_kind": POSITION_PRECEDING_SIBLING,
        "preceding_sibling_eid": "Public Order Act 2023",
        "container_kind": CONTAINER_TABLE_ROW,
        "relating_column_index": 1,
        "table_rows": bad_rows,
    }
    with pytest.raises(ValueError, match="table_rows"):
        claim_from_dict(row)


def test_validator_rejects_non_tuple_multi_row_carrier() -> None:
    # Direct construction is not the persisted JSON boundary; the schema gate
    # still rejects a dynamically malformed carrier before it can emit replay.
    malformed = replace(
        _preceding_claim(
            claim_kind=APPROPRIATE_PLACE_INDEX_ENTRY_CLAIM_KIND,
            target_list_eid="section-379",
            container_kind=CONTAINER_TABLE_ROW,
            relating_column_index=1,
        ),
        table_rows=[("Act", "section 26")] ,  # type: ignore[arg-type]
    )
    validation = validate_appropriate_place_claim(malformed)
    assert validation.validated is False
    assert validation.rule_id == CLAIM_REJECTED_SCHEMA_RULE_ID


@pytest.mark.parametrize(
    ("raw_column", "expected_raw"),
    [
        (None, "<missing>"),
        ("not-an-integer", "not-an-integer"),
        (0, "0"),
    ],
)
def test_table_row_claim_preserves_invalid_column_witness_and_withholds(
    raw_column: object,
    expected_raw: str,
) -> None:
    row: dict[str, object] = {
        "claim_id": "table-claim",
        "claim_kind": APPROPRIATE_PLACE_INDEX_ENTRY_CLAIM_KIND,
        "statute_id": "ukpga/2008/17",
        "effect_id": "e-table",
        "target_list_eid": "section-276",
        "entry_label": "Registered society",
        "entry_text": "Section 275",
        "source_snippet": _GEN_SNIPPET,
        "position_kind": POSITION_PRECEDING_SIBLING,
        "preceding_sibling_eid": "Registered provider (of social housing)",
        "container_kind": "table_row",
    }
    if raw_column is not None:
        row["relating_column_index"] = raw_column

    claim = claim_from_dict(row)

    assert claim.relating_column_index == 0
    assert claim.relating_column_index_raw == expected_raw
    assert claim.to_dict()["relating_column_index_raw"] == expected_raw
    validation = validate_appropriate_place_claim(claim)
    assert validation.validated is False
    assert validation.rule_id == CLAIM_REJECTED_NUMERIC_WITNESS_RULE_ID
    assert validation.detail["relating_column_index_raw"] == expected_raw


# ── validator: accept ────────────────────────────────────────────────────────
def test_validate_accepts_alphabetical_index_claim() -> None:
    v = validate_appropriate_place_claim(_alpha_claim(), target_list=_LIST)
    assert v.validated
    assert v.rule_id == CLAIM_VALIDATED_RULE_ID
    assert v.proof_semantic == APPROPRIATE_PLACE_POSITION_PROOF_SEMANTIC


def test_validate_accepts_preceding_sibling_claim() -> None:
    v = validate_appropriate_place_claim(_preceding_claim(), target_list=_LIST)
    assert v.validated


def test_validate_accepts_following_sibling_claim() -> None:
    claim = _preceding_claim(
        position_kind=POSITION_FOLLOWING_SIBLING,
        preceding_sibling_eid="",
        following_sibling_eid="zebra",
    )
    v = validate_appropriate_place_claim(claim, target_list=_LIST)
    assert v.validated


def test_validate_accepts_without_target_list() -> None:
    # No live view supplied: only internal consistency is checked.
    v = validate_appropriate_place_claim(_alpha_claim())
    assert v.validated


# ── validator: reject schema ─────────────────────────────────────────────────
def test_validate_rejects_unknown_kind() -> None:
    v = validate_appropriate_place_claim(_alpha_claim(claim_kind="nonsense"))
    assert not v.validated
    assert v.rule_id == CLAIM_REJECTED_SCHEMA_RULE_ID


def test_validate_rejects_unknown_position_kind() -> None:
    v = validate_appropriate_place_claim(_alpha_claim(position_kind="middle"))
    assert v.rule_id == CLAIM_REJECTED_SCHEMA_RULE_ID


def test_validate_rejects_preceding_missing_eid() -> None:
    v = validate_appropriate_place_claim(
        _preceding_claim(preceding_sibling_eid="")
    )
    assert v.rule_id == CLAIM_REJECTED_SCHEMA_RULE_ID


def test_validate_rejects_mixed_position_forms() -> None:
    v = validate_appropriate_place_claim(
        _preceding_claim(following_sibling_eid="zebra")
    )
    assert v.rule_id == CLAIM_REJECTED_SCHEMA_RULE_ID


def test_validate_rejects_empty_entry_payload() -> None:
    v = validate_appropriate_place_claim(
        _alpha_claim(entry_label="", entry_text="")
    )
    assert v.rule_id == CLAIM_REJECTED_SCHEMA_RULE_ID


def test_validate_rejects_negative_alphabetical_index() -> None:
    v = validate_appropriate_place_claim(_alpha_claim(alphabetical_index=-1))
    assert v.rule_id == CLAIM_REJECTED_SCHEMA_RULE_ID


def test_local_list_claim_rejects_alphabetical_index_without_exact_slot() -> None:
    claim = replace(
        _alpha_claim(),
        container_kind=CONTAINER_LOCAL_LIST_ENTRY,
        target_list_eid="section-276",
        target_address=LegalAddress(path=(("section", "276"),), root="body"),
    )
    validation = validate_appropriate_place_claim(claim, target_list=_LIST)
    assert validation.validated is False
    assert validation.rule_id == CLAIM_REJECTED_SCHEMA_RULE_ID

    gate = gate_appropriate_place_insert(claim, sequence=0, validated=True)
    assert gate.emitted is False
    assert gate.rule_id == APPROPRIATE_PLACE_INSERT_WITHHELD_UNSUPPORTED_POSITION_RULE_ID


# ── validator: reject source binding ─────────────────────────────────────────
def test_validate_rejects_free_form_source() -> None:
    # Not an appropriate-place insert shape => may not invent a placement.
    v = validate_appropriate_place_claim(
        _alpha_claim(source_snippet="Section 12 is repealed.")
    )
    assert v.rule_id == CLAIM_REJECTED_SOURCE_MISMATCH_RULE_ID


def test_validate_rejects_source_named_anchor() -> None:
    # The source already names a concrete anchor => deterministic, no claim.
    v = validate_appropriate_place_claim(
        _preceding_claim(
            source_snippet="after section 5 insert at the appropriate place the following"
        )
    )
    assert v.rule_id == CLAIM_REJECTED_SOURCE_MISMATCH_RULE_ID


@dataclass
class _FakeEffect:
    effect_id: str = ""
    comments: str = ""
    effect_type: str = ""
    source_text: str = ""
    raw_text: str = ""


def test_validate_rejects_effect_id_mismatch() -> None:
    effect = _FakeEffect(effect_id="other", comments=_GEN_SNIPPET)
    v = validate_appropriate_place_claim(_alpha_claim(), effect=effect)
    assert v.rule_id == CLAIM_REJECTED_SOURCE_MISMATCH_RULE_ID


def test_validate_rejects_effect_without_appropriate_place_shape() -> None:
    effect = _FakeEffect(effect_id="e-77", comments="Section 12 is repealed.")
    v = validate_appropriate_place_claim(_alpha_claim(), effect=effect)
    assert v.rule_id == CLAIM_REJECTED_SOURCE_MISMATCH_RULE_ID


def test_validate_accepts_matching_effect() -> None:
    effect = _FakeEffect(effect_id="e-77", comments=_DEF_SNIPPET)
    v = validate_appropriate_place_claim(
        _alpha_claim(), effect=effect, target_list=_LIST
    )
    assert v.validated


# ── validator: reject position consistency ───────────────────────────────────
def test_validate_rejects_empty_target_list() -> None:
    v = validate_appropriate_place_claim(_alpha_claim(), target_list=())
    assert v.rule_id == CLAIM_REJECTED_POSITION_RULE_ID


def test_validate_rejects_missing_named_sibling() -> None:
    v = validate_appropriate_place_claim(
        _preceding_claim(preceding_sibling_eid="ghost"), target_list=_LIST
    )
    assert v.rule_id == CLAIM_REJECTED_POSITION_RULE_ID


def test_validate_rejects_index_past_end() -> None:
    v = validate_appropriate_place_claim(
        _alpha_claim(alphabetical_index=9), target_list=_LIST
    )
    assert v.rule_id == CLAIM_REJECTED_POSITION_RULE_ID


def test_validate_rejects_occupied_slot() -> None:
    # The entry's own label already occupies the list => incompatible re-insert.
    v = validate_appropriate_place_claim(
        _alpha_claim(entry_label="apple"), target_list=_LIST
    )
    assert v.rule_id == CLAIM_REJECTED_POSITION_RULE_ID


def test_validate_accepts_append_at_end() -> None:
    # index == len is the append slot, which is admissible.
    v = validate_appropriate_place_claim(
        _alpha_claim(alphabetical_index=len(_LIST)), target_list=_LIST
    )
    assert v.validated


# ── gate: apply / withhold ───────────────────────────────────────────────────
def test_gate_withholds_generic_list_claim_until_replay_carrier_exists() -> None:
    claim = _alpha_claim(alphabetical_index=1)
    g = gate_appropriate_place_insert(
        claim, sequence=3, target_list=_LIST, validated=True
    )
    assert not g.emitted
    assert (
        g.rule_id
        == APPROPRIATE_PLACE_INSERT_WITHHELD_UNSUPPORTED_CONTAINER_RULE_ID
    )
    assert g.operation is None


def test_gate_emits_explicit_local_list_claim_and_replay_lands_named_sibling() -> None:
    claim = replace(
        _preceding_claim(),
        claim_id="local-list-claim",
        target_list_eid="section-276",
        target_address=LegalAddress(path=(("section", "276"),), root="body"),
        container_kind=CONTAINER_LOCAL_LIST_ENTRY,
    )
    validation = validate_appropriate_place_claim(
        claim, target_list=("banana",)
    )
    assert validation.validated, validation.to_dict()
    gate = gate_appropriate_place_insert(claim, sequence=3, validated=True)
    assert gate.emitted is True
    assert gate.operation is not None
    assert gate.operation.target == claim.target_address
    assert gate.operation.payload is not None
    assert gate.operation.payload.kind is IRNodeKind.SCHEDULE_ENTRY
    selector_tag = next(
        tag
        for tag in gate.operation.provenance_tags
        if tag.startswith("schedule_list_entry_selector:")
    )
    selector = json.loads(selector_tag.removeprefix("schedule_list_entry_selector:"))
    assert selector["entry_carrier_family"] == "non_schedule_local_list"
    assert selector["source_anchor_form"] == "manual_claim_named_sibling"

    base = IRStatute(
        statute_id=claim.statute_id,
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="276",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SCHEDULE_ENTRY,
                            text="banana",
                        ),
                    ),
                ),
            ),
        ),
    )
    from lawvm.uk_legislation.uk_amendment_replay import UKReplayPipeline

    adjudications: list = []
    receipts: list = []
    replayed = UKReplayPipeline(Path(".")).apply_ops(
        base,
        [gate.operation],
        adjudications_out=adjudications,
        write_receipts_out=receipts,
        allow_oracle_alignment=False,
    )
    section = replayed.body.children[0]
    assert [child.text for child in section.children] == [
        "banana",
        "mango entry text",
    ]
    assert receipts
    assert receipts[0].bound_target_path[0][0] == "lawvm_root"


def test_local_list_claim_requires_typed_body_target() -> None:
    claim = replace(
        _preceding_claim(),
        target_list_eid="section-276",
        container_kind=CONTAINER_LOCAL_LIST_ENTRY,
    )
    validation = validate_appropriate_place_claim(claim, target_list=("banana",))
    assert validation.validated is False
    assert validation.rule_id == "uk_appropriate_place_claim_rejected_target_carrier"
    gate = gate_appropriate_place_insert(claim, sequence=0, validated=True)
    assert gate.emitted is False
    assert gate.rule_id == APPROPRIATE_PLACE_INSERT_WITHHELD_TARGET_CARRIER_RULE_ID


def test_gate_withholds_named_generic_list_claim() -> None:
    g = gate_appropriate_place_insert(
        _preceding_claim(), sequence=0, target_list=_LIST, validated=True
    )
    assert not g.emitted
    assert (
        g.rule_id
        == APPROPRIATE_PLACE_INSERT_WITHHELD_UNSUPPORTED_CONTAINER_RULE_ID
    )
    assert g.operation is None


def test_gate_withholds_head_generic_list_claim() -> None:
    claim = _preceding_claim(
        position_kind=POSITION_FOLLOWING_SIBLING,
        preceding_sibling_eid="",
        following_sibling_eid="apple",
    )
    g = gate_appropriate_place_insert(
        claim, sequence=0, target_list=_LIST, validated=True
    )
    assert not g.emitted
    assert (
        g.rule_id
        == APPROPRIATE_PLACE_INSERT_WITHHELD_UNSUPPORTED_CONTAINER_RULE_ID
    )
    assert g.operation is None


def test_gate_withholds_head_generic_index_claim() -> None:
    g = gate_appropriate_place_insert(
        _alpha_claim(alphabetical_index=0), sequence=0, target_list=_LIST, validated=True
    )
    assert not g.emitted
    assert (
        g.rule_id
        == APPROPRIATE_PLACE_INSERT_WITHHELD_UNSUPPORTED_CONTAINER_RULE_ID
    )
    assert g.operation is None


def test_gate_withholds_when_not_validated() -> None:
    g = gate_appropriate_place_insert(
        _alpha_claim(), sequence=0, target_list=_LIST, validated=False
    )
    assert not g.emitted
    assert g.rule_id == APPROPRIATE_PLACE_INSERT_WITHHELD_RULE_ID
    assert g.operation is None


def test_gate_emits_source_owned_multi_row_table_payload() -> None:
    claim = replace(
        _preceding_claim(),
        claim_kind=APPROPRIATE_PLACE_INDEX_ENTRY_CLAIM_KIND,
        target_list_eid="section-379",
        entry_label=_TABLE_ROWS[0][0],
        entry_text=_TABLE_ROWS[1][0],
        container_kind=CONTAINER_TABLE_ROW,
        relating_column_index=1,
        preceding_sibling_eid="Public Order Act 2023",
        table_rows=_TABLE_ROWS,
        target_address=LegalAddress(path=(("section", "379"),), root="body"),
    )

    validation = validate_appropriate_place_claim(claim, target_list=("Public Order Act 2023",))
    assert validation.validated
    gate = gate_appropriate_place_insert(claim, sequence=4, validated=True)

    assert gate.emitted is True
    assert gate.operation is not None
    assert gate.operation.payload is not None
    assert str(gate.operation.payload.kind).lower().endswith("table")
    assert len(gate.operation.payload.children) == 2
    assert [
        tuple(cell.text for cell in row.children)
        for row in gate.operation.payload.children
    ] == list(_TABLE_ROWS)
    selector_tag = next(
        tag
        for tag in gate.operation.provenance_tags
        if tag.startswith("table_row_insert_selector:")
    )
    selector = json.loads(selector_tag.removeprefix("table_row_insert_selector:"))
    assert selector["source_payload_mode"] == "table_rows"


# ── registry registration ────────────────────────────────────────────────────
def test_proof_semantic_registered() -> None:
    assert (
        APPROPRIATE_PLACE_POSITION_PROOF_SEMANTIC in UK_OPERATION_FAMILY_PROOF_SEMANTICS
    )


def test_candidate_rule_ids_advertise_claim_template() -> None:
    assert (
        APPROPRIATE_PLACE_DEFINITION_ENTRY_CANDIDATE_RULE_ID
        in UK_MANUAL_CLAIM_TEMPLATE_RULE_IDS
    )
    assert (
        APPROPRIATE_PLACE_INDEX_ENTRY_CANDIDATE_RULE_ID
        in UK_MANUAL_CLAIM_TEMPLATE_RULE_IDS
    )
    assert APPROPRIATE_PLACE_CANDIDATE_RULE_ID in UK_MANUAL_CLAIM_TEMPLATE_RULE_IDS


def test_validator_and_gate_rule_ids_cataloged() -> None:
    from lawvm.tools.spec_ledger_uk_catalog import _UK_RULE_SPECS

    specs = _UK_RULE_SPECS
    for rule_id in (
        CLAIM_VALIDATED_RULE_ID,
        CLAIM_REJECTED_SCHEMA_RULE_ID,
        CLAIM_REJECTED_SOURCE_MISMATCH_RULE_ID,
        CLAIM_REJECTED_POSITION_RULE_ID,
        APPROPRIATE_PLACE_INSERT_EMITTED_RULE_ID,
        APPROPRIATE_PLACE_INSERT_WITHHELD_RULE_ID,
        APPROPRIATE_PLACE_INSERT_WITHHELD_UNSUPPORTED_CONTAINER_RULE_ID,
        "uk_appropriate_place_insert_withheld_unsupported_position",
    ):
        assert rule_id in specs
