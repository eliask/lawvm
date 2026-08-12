"""Owned manual-compilation claim for a UK "appropriate place" insert.

A family of UK amendments insert material *at the appropriate place* with NO
named anchor, e.g.::

    "At the appropriate place insert— [entry]"

The alphabetical/ordering slot that "appropriate place" denotes is an EDITORIAL
determination the source does not specify. Replay cannot derive the insertion
position from the affected statute's source alone, so the effect is correctly
parked on the manual-compilation frontier (AGENTS.md §2.1) and never executed:
inferring a position from live text or oracle order would be a forbidden silent
target hijack (§1.1) / unowned migration (§1.6).

Witnesses (effect feed): Housing & Regeneration Act 2008 (``ukpga/2008/17``)
s.31(12) ← ``uksi/2018/1040``; s.276 ← ``ukpga/2014/14``.

Today LawVM has a *sensor* for this shape — the lowering tail rejects the insert
with ``uk_effect_appropriate_place_insert_rejected`` /
``..._definition_entry_insert_rejected`` (``effect_lowering_tail.py``), keeping
the row on the manual frontier
(``uk_manual_frontier_appropriate_place_definition_entry_candidate`` /
``..._index_entry_candidate``). This module is the missing *claim half*: an
owned, typed, deterministically-validated determination of the POSITION so that
— and only when — such a claim exists, lowering may emit the insert at the
claimed position.

Contract (mirrors ``contingent_commencement_claim.py`` / M1):

- A claim PROPOSES legal meaning (the resolved position). It does not directly
  mutate state.
- A deterministic validator binds the claim's bounded source snippet to a REAL
  appropriate-place insert with NO source-named anchor (rejecting free-form
  overrides and anchored inserts that lowering can already place), then checks
  the claimed position is admissible against the target list.
- A validated claim is necessary, but not sufficient, to cross into replay:
  the final gate also requires a typed replay carrier for the owned container.
  This is why the current generic list/entry form remains evidence-only while
  the table-row form can emit an INSERT operation.
- With NO claim authored, lowering is byte-unchanged: the effect stays on the
  manual frontier exactly as today.

The owned position is one of two witnessed forms:

- a NAMED SIBLING the entry goes after (``preceding_sibling_eid``) or before
  (``following_sibling_eid``) — the reviewer has named the concrete neighbour the
  editorial "appropriate place" resolves to; or
- an explicit ALPHABETICAL-ORDER INDEX (``alphabetical_index``) into the target
  list — the slot the entry sorts into. The validator never infers either; it
  only accepts an owned one and checks it is real and not incompatibly occupied.

The owned CONTAINER is one of three shapes (``container_kind``):

- the default list/entry container — retained as an evidence-only placement
  claim. It remains evidence-only until the caller opts into an explicit typed
  carrier; or
- ``local_list_entry`` — a section/subsection body list whose existing
  ``non_schedule_local_list`` replay lane owns direct ``SCHEDULE_ENTRY``
  siblings. This carrier requires a typed body target and a named sibling; it
  deliberately does not infer an alphabetical index; or
- a ``table_row`` container — the affected provision is a ``SECTION → TABLE →
  ROW*`` index/definition table (e.g. ``ukpga/2008/17`` s.276 "Index of defined
  terms"). The gate then emits the SAME table-row INSERT op the production
  table-row lowering lane produces (a ROW payload of cells targeting the
  containing provision, carrying a ``table_row_insert_selector:`` ``column_entry``
  note), so the existing table-row apply path materializes the row AFTER the owned
  preceding-sibling cell — or BLOCKS if that anchor is absent/ambiguous, never
  over-applying. The container kind is owned, not inferred from the live IR.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field, replace as dc_replace
from typing import Any, Optional, Sequence

from lawvm.core.ir import IRNode, LegalAddress, LegalOperation, OperationSource
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.timeline_addresses import legal_address_identity_token
from lawvm.uk_legislation.canonicalize import UK_SUPPLEMENTS_ROOT
from lawvm.uk_legislation.effect_lowering_tail import (
    _looks_like_appropriate_place_insert_text,
)
from lawvm.uk_legislation.manual_claim_fields import uk_claim_string_field
from lawvm.uk_legislation.phase_discipline import UK_PHASE_EFFECT_METADATA_FRONTEND
from lawvm.uk_legislation.source_adjudication import (
    _looks_like_appropriate_place_definition_entry_insert_instruction,
    _looks_like_appropriate_place_index_entry_insert_instruction,
    _looks_like_appropriate_place_insert_instruction,
)
from lawvm.uk_legislation.source_definition_fragments import (
    _looks_like_appropriate_place_definition_entry_insert_text,
)
from lawvm.uk_legislation.witness_sidecars import _payload_with_rewrite_witness
from lawvm.uk_legislation.witnesses import UKLoweredOperationWitness

# ── Claim kind + rule ids ────────────────────────────────────────────────────
APPROPRIATE_PLACE_INSERT_CLAIM_KIND = "appropriate_place_insert"
APPROPRIATE_PLACE_DEFINITION_ENTRY_CLAIM_KIND = "appropriate_place_definition_entry"
APPROPRIATE_PLACE_INDEX_ENTRY_CLAIM_KIND = "appropriate_place_index_entry"
_CLAIM_KINDS = frozenset(
    {
        APPROPRIATE_PLACE_INSERT_CLAIM_KIND,
        APPROPRIATE_PLACE_DEFINITION_ENTRY_CLAIM_KIND,
        APPROPRIATE_PLACE_INDEX_ENTRY_CLAIM_KIND,
    }
)

# Manual-frontier rule ids this claim resolves. Both already advertise an owned
# claim template in ``UK_MANUAL_CLAIM_TEMPLATE_RULE_IDS``; this claim supplies the
# missing POSITION fact for them.
APPROPRIATE_PLACE_DEFINITION_ENTRY_CANDIDATE_RULE_ID = (
    "uk_manual_frontier_appropriate_place_definition_entry_candidate"
)
APPROPRIATE_PLACE_INDEX_ENTRY_CANDIDATE_RULE_ID = (
    "uk_manual_frontier_appropriate_place_index_entry_candidate"
)
APPROPRIATE_PLACE_CANDIDATE_RULE_ID = "uk_manual_frontier_appropriate_place_candidate"

# Proof-semantic id for the claim's owned determination (already registered in
# ``UK_OPERATION_FAMILY_PROOF_SEMANTICS``).
APPROPRIATE_PLACE_POSITION_PROOF_SEMANTIC = "appropriate_place_anchor_or_ordering_claim"

# Validator rule ids (named per §0/§7: every owned determination is traceable).
CLAIM_VALIDATED_RULE_ID = "uk_appropriate_place_claim_validated"
CLAIM_REJECTED_SCHEMA_RULE_ID = "uk_appropriate_place_claim_rejected_schema"
CLAIM_REJECTED_SOURCE_MISMATCH_RULE_ID = (
    "uk_appropriate_place_claim_rejected_source_mismatch"
)
CLAIM_REJECTED_POSITION_RULE_ID = "uk_appropriate_place_claim_rejected_position"
CLAIM_REJECTED_NUMERIC_WITNESS_RULE_ID = (
    "uk_appropriate_place_claim_rejected_numeric_witness"
)
CLAIM_REJECTED_TARGET_CARRIER_RULE_ID = (
    "uk_appropriate_place_claim_rejected_target_carrier"
)

# Gate rule ids.
APPROPRIATE_PLACE_INSERT_EMITTED_RULE_ID = (
    "uk_appropriate_place_insert_emitted_at_claimed_position"
)
APPROPRIATE_PLACE_INSERT_WITHHELD_RULE_ID = (
    "uk_appropriate_place_insert_withheld_unvalidated"
)
# The default generic list/entry claim remains an evidence-only placement
# record.  ``local_list_entry`` below is the explicit carrier for the narrower
# section/subsection sibling form owned by the existing replay lane.
APPROPRIATE_PLACE_INSERT_WITHHELD_UNSUPPORTED_CONTAINER_RULE_ID = (
    "uk_appropriate_place_insert_withheld_unsupported_container"
)
APPROPRIATE_PLACE_INSERT_WITHHELD_UNSUPPORTED_POSITION_RULE_ID = (
    "uk_appropriate_place_insert_withheld_unsupported_position"
)
APPROPRIATE_PLACE_INSERT_WITHHELD_TARGET_CARRIER_RULE_ID = (
    "uk_appropriate_place_insert_withheld_target_carrier"
)

# Position kinds. The claim owns exactly one.
POSITION_PRECEDING_SIBLING = "preceding_sibling"
POSITION_FOLLOWING_SIBLING = "following_sibling"
POSITION_ALPHABETICAL_INDEX = "alphabetical_index"
_POSITION_KINDS = frozenset(
    {POSITION_PRECEDING_SIBLING, POSITION_FOLLOWING_SIBLING, POSITION_ALPHABETICAL_INDEX}
)

# Container kinds. The default ("") is a list/entry placement record, retained
# as evidence until a typed local-list replay carrier exists. The
# ``table_row`` container is the index/definition TABLE shape (SECTION → TABLE →
# ROW*): the entry is a table ROW of cells inserted after the resolved preceding
# ROW. The container kind is OWNED, not inferred — the reviewer who verified the
# position also asserts the live container is a table. It is only honoured with a
# named PRECEDING sibling (the apply-time table-row selector anchors on the cell
# text of the row the new row follows), so the gate never has to derive the
# preceding cell from a live sibling order it was not handed.
CONTAINER_LIST_ENTRY = ""
CONTAINER_LOCAL_LIST_ENTRY = "local_list_entry"
CONTAINER_TABLE_ROW = "table_row"
_CONTAINER_KINDS = frozenset(
    {CONTAINER_LIST_ENTRY, CONTAINER_LOCAL_LIST_ENTRY, CONTAINER_TABLE_ROW}
)

# Provenance-note prefix the apply path's table-row selector decoder reads. Kept
# local (rather than importing the lowering module) so the gate has no dependency
# on the table-lowering lane; the string is the shared on-op contract.
_NOTE_TABLE_ROW_INSERT_SELECTOR = "table_row_insert_selector:"

# A source-named anchor token. Its PRESENCE in the source snippet means the
# insert is NOT actually anchor-free and lowering can already place it, so a
# claim must not override it. Used by the source-binding stage.
#
# Only the directional prepositions ``after`` / ``before`` (optionally
# ``immediately``) are treated as anchors. ``following`` / ``preceding`` are
# deliberately NOT in the alternation: in this corpus they overwhelmingly appear
# as the enumerator "insert the following entry/paragraph", which is NOT a sibling
# anchor. The anchor must also be immediately followed by a NUMBERED unit
# reference (a label token), so "after section 5"/"before paragraph 3(a)" match
# but "after consultation" / "before the Secretary of State" do not.
_SOURCE_NAMED_ANCHOR_RE = re.compile(
    r"\b(?:immediately\s+)?(?:after|before)\s+"
    r"(?:paragraph|sub-?paragraph|section|subsection|article|entry|item|head(?:ing)?|"
    r"definition|s\.|ss\.|para\.?|reg\.?|regulation)\s+"
    r"[\"“]?[0-9A-Za-z]",
    re.I,
)


def _looks_like_appropriate_place_source(text: str) -> bool:
    """True when *text* is a real appropriate-place insert in either shape.

    Binds via the existing manual-frontier classifiers — the general
    appropriate-place insert recognizer and the definition-entry variant. The
    classifiers are the arbiter of whether the shape is real; the claim may not
    invent the family.
    """
    return _looks_like_appropriate_place_insert_text(
        text
    ) or _looks_like_appropriate_place_definition_entry_insert_text(text)


def _looks_like_appropriate_place_classifier_family(text: str) -> bool:
    """True when the manual-frontier CLASSIFIER would bind *text* to the family.

    The frontier classifier (``source_adjudication``) recognizes the
    "(at|in) the appropriate place insert—" family — including the ``in``-form and
    the trimmed inner fragment the affecting-source extractor yields for a real
    feed effect — via ``_looks_like_appropriate_place_insert_instruction`` (and its
    definition-entry / index-entry variants). The EXTRACTED-source binding stage of
    this claim reuses exactly those recognizers so the validator binds IFF the
    classifier classified the effect into this family — never a second, divergent
    pattern. The stricter ``_looks_like_appropriate_place_source`` recognizers above
    remain the floor for the authored ``source_snippet``; this recognizer is the
    classifier-faithful surface for the real extracted affecting source.
    """
    return (
        _looks_like_appropriate_place_insert_instruction(text)
        or _looks_like_appropriate_place_definition_entry_insert_instruction(text)
        or _looks_like_appropriate_place_index_entry_insert_instruction(text)
        or _looks_like_appropriate_place_source(text)
    )


def _source_names_an_anchor(text: str) -> bool:
    """True when the source already names a concrete sibling anchor.

    If the source itself names "after section 5 ..." the insert is deterministic
    and never reaches the manual frontier; a claim may not override it.
    """
    norm = " ".join((text or "").split())
    return bool(_SOURCE_NAMED_ANCHOR_RE.search(norm))


@dataclass(frozen=True, slots=True)
class AppropriatePlaceInsertClaim:
    """Owned determination resolving a UK appropriate-place insert's position.

    Fields:

    - ``claim_id``: stable id for the claim row.
    - ``claim_kind``: ``appropriate_place_insert`` /
      ``appropriate_place_definition_entry`` / ``appropriate_place_index_entry``.
    - ``statute_id`` / ``effect_id``: the affected statute and the bound effect.
    - ``target_list_eid``: the eid of the list/container the entry is inserted
      into (the "appropriate place" is a slot inside this list).
    - ``entry_label`` / ``entry_text``: the entry being inserted (its label, if
      any, and its text body). Carried so the gate can build the insert payload.
    - ``source_snippet``: bounded quote of the appropriate-place insert source the
      claim binds to. The validator rejects the claim if this snippet is not a
      real appropriate-place insert, or if it ALREADY names an anchor.
    - ``position_kind``: ``preceding_sibling`` / ``following_sibling`` /
      ``alphabetical_index`` — which owned position form is used.
    - ``preceding_sibling_eid`` / ``following_sibling_eid``: the named neighbour
      (one is set per the matching ``position_kind``).
    - ``alphabetical_index``: the explicit 0-based slot index into the target list
      (set when ``position_kind == alphabetical_index``).
    - ``alphabetical_index_raw``: bounded witness retained when a persisted claim
      carries a malformed alphabetical index; the validator rejects it before
      any position gate can consume the sentinel.
    - ``claimant`` / ``claim_status``: provenance and lifecycle.
    - ``relating_column_index_raw``: bounded source witness retained when a
      persisted table-row claim carries a malformed or missing column index;
      the validator rejects it before it can reach the table-row gate.
    - ``table_rows``: optional, explicitly authored multi-row payload for a
      table-row claim.  Each inner tuple is one source-owned row and each cell
      is preserved verbatim.  The legacy ``entry_label`` / ``entry_text``
      fields remain required as the claim's scalar entry witness; when
      ``table_rows`` is present the emitted payload is a TABLE containing these
      rows rather than a synthetic two-cell ROW.
    - ``target_address``: the typed address of the owned containing provision.
      It is required for replayable ``table_row`` claims; ``target_list_eid``
      remains a bounded source/oracle display witness and never supplies legal
      identity by itself.
    """

    claim_id: str
    claim_kind: str
    statute_id: str
    effect_id: str
    target_list_eid: str
    entry_label: str
    entry_text: str
    source_snippet: str
    position_kind: str
    preceding_sibling_eid: str = ""
    following_sibling_eid: str = ""
    alphabetical_index: int = -1
    alphabetical_index_raw: str = ""
    container_kind: str = CONTAINER_LIST_ENTRY
    relating_column_index: int = 1
    claimant: str = ""
    claim_status: str = "proposed"
    relating_column_index_raw: str = ""
    table_rows: tuple[tuple[str, ...], ...] = ()
    target_address: Optional[LegalAddress] = None

    def to_dict(self) -> dict[str, Any]:
        row: dict[str, Any] = {
            "claim_id": self.claim_id,
            "claim_kind": self.claim_kind,
            "statute_id": self.statute_id,
            "effect_id": self.effect_id,
            "target_list_eid": self.target_list_eid,
            "entry_label": self.entry_label,
            "entry_text": self.entry_text,
            "source_snippet": self.source_snippet,
            "position_kind": self.position_kind,
            "preceding_sibling_eid": self.preceding_sibling_eid,
            "following_sibling_eid": self.following_sibling_eid,
            "alphabetical_index": self.alphabetical_index,
            "container_kind": self.container_kind,
            "relating_column_index": self.relating_column_index,
            "claimant": self.claimant,
            "claim_status": self.claim_status,
        }
        if self.alphabetical_index_raw:
            row["alphabetical_index_raw"] = self.alphabetical_index_raw
        if self.relating_column_index_raw:
            row["relating_column_index_raw"] = self.relating_column_index_raw
        if self.table_rows:
            # JSON is the persisted carrier; do not leak tuples into a store
            # projection even though the in-memory claim is immutable/typed.
            row["table_rows"] = [list(cells) for cells in self.table_rows]
        if self.target_address is not None:
            row["target_address"] = {
                "path": [[kind, label] for kind, label in self.target_address.path],
                "ordinals": [
                    [path_index, ordinal]
                    for path_index, ordinal in self.target_address.ordinals
                ],
                "root": self.target_address.root,
            }
        return row


@dataclass(frozen=True, slots=True)
class AppropriatePlaceClaimValidation:
    """Deterministic validation result for an appropriate-place claim."""

    claim_id: str
    statute_id: str
    effect_id: str
    validated: bool
    rule_id: str
    proof_semantic: str
    reason: str
    detail: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        row: dict[str, Any] = {
            "claim_id": self.claim_id,
            "statute_id": self.statute_id,
            "effect_id": self.effect_id,
            "validated": self.validated,
            "rule_id": self.rule_id,
            "proof_semantic": self.proof_semantic,
            "reason": self.reason,
            "owner_phase": UK_PHASE_EFFECT_METADATA_FRONTEND,
        }
        for key in sorted(self.detail):
            row.setdefault(key, self.detail[key])
        return row


def claim_from_dict(row: Any) -> AppropriatePlaceInsertClaim:
    """Build a claim carrier from a mapping row.

    This is a plain deserializer; it does not validate — call
    ``validate_appropriate_place_claim``.
    """
    if not isinstance(row, Mapping):
        raise ValueError("appropriate-place claim row must be an object")
    raw_index = row.get("alphabetical_index")
    if raw_index is None:
        alphabetical_index = -1
        alphabetical_index_raw = ""
    elif type(raw_index) is int:
        alphabetical_index = raw_index
        alphabetical_index_raw = ""
    else:
        # This is a typed position carrier. Do not let bool/float/string
        # coercion turn malformed authored input into an executable slot. Keep
        # the bounded witness on the claim so the ordinary validator and
        # production diagnostic path can account for the row.
        alphabetical_index = -1
        alphabetical_index_raw = str(raw_index)[:400]
    persisted_index_raw = row.get("alphabetical_index_raw")
    if persisted_index_raw not in (None, ""):
        # Preserve an already-witnessed malformed value across a store
        # round-trip (the executable index is the non-authorizing sentinel).
        alphabetical_index_raw = str(persisted_index_raw)[:400]
    container_kind = uk_claim_string_field(
        row, "container_kind", default=CONTAINER_LIST_ENTRY
    )
    raw_column = row.get("relating_column_index")
    relating_column_index_raw = ""
    if container_kind == CONTAINER_TABLE_ROW:
        if raw_column is None:
            relating_column_index = 0
            relating_column_index_raw = "<missing>"
        elif isinstance(raw_column, bool):
            relating_column_index = 0
            relating_column_index_raw = str(raw_column)[:400]
        elif isinstance(raw_column, int):
            relating_column_index = raw_column
            if relating_column_index < 1:
                relating_column_index_raw = str(raw_column)[:400]
        elif isinstance(raw_column, str):
            try:
                relating_column_index = int(raw_column.strip())
            except ValueError:
                relating_column_index = 0
                relating_column_index_raw = raw_column[:400]
            else:
                if relating_column_index < 1:
                    relating_column_index_raw = raw_column[:400]
        else:
            relating_column_index = 0
            relating_column_index_raw = str(raw_column)[:400]
    else:
        try:
            relating_column_index = int(raw_column) if raw_column is not None else 1
        except (TypeError, ValueError):
            relating_column_index = 1
    raw_table_rows = row.get("table_rows")
    table_rows: tuple[tuple[str, ...], ...] = ()
    if raw_table_rows is not None:
        if not isinstance(raw_table_rows, list):
            raise ValueError("manual claim field 'table_rows' must be a list of rows")
        if not raw_table_rows:
            raise ValueError(
                "manual claim field 'table_rows' must contain at least one row"
            )
        parsed_rows: list[tuple[str, ...]] = []
        for row_index, raw_table_row in enumerate(raw_table_rows):
            if not isinstance(raw_table_row, list) or not raw_table_row:
                raise ValueError(
                    "manual claim field 'table_rows' row "
                    f"{row_index} must be a non-empty list of cell strings"
                )
            cells: list[str] = []
            for cell_index, raw_cell in enumerate(raw_table_row):
                if not isinstance(raw_cell, str):
                    raise ValueError(
                        "manual claim field 'table_rows' cell "
                        f"{row_index}/{cell_index} must be a string"
                    )
                cells.append(raw_cell)
            parsed_rows.append(tuple(cells))
        table_rows = tuple(parsed_rows)
    raw_target_address = row.get("target_address")
    target_address = (
        None
        if raw_target_address is None
        else _claim_target_address_from_data(raw_target_address)
    )
    return AppropriatePlaceInsertClaim(
        claim_id=uk_claim_string_field(row, "claim_id"),
        claim_kind=uk_claim_string_field(row, "claim_kind"),
        statute_id=uk_claim_string_field(row, "statute_id"),
        effect_id=uk_claim_string_field(row, "effect_id"),
        target_list_eid=uk_claim_string_field(row, "target_list_eid"),
        entry_label=uk_claim_string_field(row, "entry_label"),
        entry_text=uk_claim_string_field(row, "entry_text"),
        source_snippet=uk_claim_string_field(row, "source_snippet"),
        position_kind=uk_claim_string_field(row, "position_kind"),
        preceding_sibling_eid=uk_claim_string_field(row, "preceding_sibling_eid"),
        following_sibling_eid=uk_claim_string_field(row, "following_sibling_eid"),
        alphabetical_index=alphabetical_index,
        alphabetical_index_raw=alphabetical_index_raw,
        container_kind=container_kind,
        relating_column_index=relating_column_index,
        relating_column_index_raw=relating_column_index_raw,
        claimant=uk_claim_string_field(row, "claimant"),
        claim_status=uk_claim_string_field(row, "claim_status", default="proposed"),
        table_rows=table_rows,
        target_address=target_address,
    )


def _claim_target_address_from_data(value: Any) -> LegalAddress:
    """Decode the lossless typed target carrier from a persisted claim row."""
    if not isinstance(value, Mapping):
        raise ValueError("manual claim field 'target_address' must be an object")
    raw_path = value.get("path")
    if not isinstance(raw_path, Sequence) or isinstance(raw_path, (str, bytes)):
        raise ValueError("manual claim target_address.path must be a sequence")
    path: list[tuple[str, str]] = []
    for item in raw_path:
        if not isinstance(item, Sequence) or isinstance(item, (str, bytes)) or len(item) != 2:
            raise ValueError("manual claim target_address.path entries must be [kind, label]")
        kind, label = item
        if not isinstance(kind, str) or not isinstance(label, str) or not kind:
            raise ValueError("manual claim target_address.path entries must contain non-empty strings")
        path.append((kind, label))
    if not path:
        raise ValueError("manual claim target_address.path must be non-empty")
    root = value.get("root")
    if root is not None and (not isinstance(root, str) or not root):
        raise ValueError("manual claim target_address.root must be a non-empty string")
    raw_ordinals = value.get("ordinals", ())
    if not isinstance(raw_ordinals, Sequence) or isinstance(raw_ordinals, (str, bytes)):
        raise ValueError("manual claim target_address.ordinals must be a sequence")
    ordinals: list[tuple[int, int]] = []
    for item in raw_ordinals:
        if not isinstance(item, Sequence) or isinstance(item, (str, bytes)) or len(item) != 2:
            raise ValueError(
                "manual claim target_address.ordinals entries must be [path_index, ordinal]"
            )
        path_index, ordinal = item
        if type(path_index) is not int or type(ordinal) is not int:
            raise ValueError(
                "manual claim target_address.ordinals entries must contain integers"
            )
        ordinals.append((path_index, ordinal))
    return LegalAddress(path=tuple(path), ordinals=tuple(ordinals), root=root)


def _effect_appropriate_place_source_text(
    effect: Any, extracted_source_text: Optional[str] = None
) -> str:
    """Best-effort source-text surface for an effect's appropriate-place binding.

    The appropriate-place shape can live in the effect type/verb phrase or an
    attached source snippet; we concatenate available surfaces so the binding
    check is robust to which surface carries the phrasing. The classifier is the
    arbiter of whether the shape is real.

    On REAL feed effects the effect attributes are empty — the "at the appropriate
    place insert" prose lives in the extracted affecting XML, which the replay
    pipeline passes in as ``extracted_source_text`` (the same surface the manual-
    frontier classifier binds). When supplied it is concatenated first; the effect
    attributes remain as a fallback so synthetic unit-fixture effects keep binding.
    """
    parts: list[str] = []
    if extracted_source_text:
        parts.append(str(extracted_source_text))
    for attr in ("source_text", "raw_text", "effect_type", "comments"):
        value = getattr(effect, attr, "") or ""
        if value:
            parts.append(str(value))
    return " ".join(parts)


def validate_appropriate_place_claim(
    claim: AppropriatePlaceInsertClaim,
    *,
    effect: Optional[Any] = None,
    target_list: Optional[Sequence[str]] = None,
    extracted_source_text: Optional[str] = None,
) -> AppropriatePlaceClaimValidation:
    """Deterministically validate one appropriate-place insert claim.

    Checks, in order:

    1. **Schema** — claim kind, position kind, ids, and the entry payload are
       well-formed; the named-sibling forms carry exactly the matching eid and the
       alphabetical form carries a non-negative index.
    2. **Source binding** — the claim's ``source_snippet`` matches a real
       appropriate-place insert (reusing the manual-frontier classifiers) AND does
       NOT already name a concrete anchor (an anchored insert is deterministic and
       never on the manual frontier — a claim may not override it). When an
       ``effect`` is supplied, its ids must match the claim and its source surface
       must ALSO carry the appropriate-place shape.
    3. **Position consistency** — when a ``target_list`` (the existing sibling eid
       sequence) is supplied: the target list is non-empty; a named sibling is a
       real member of it; an alphabetical index is within ``[0, len]`` (``len`` is
       the append slot); and the resolved slot is not already occupied by the
       entry's own label (an incompatible re-insert of an already-present entry).

    The validator NEVER infers a position; it only accepts an owned one.
    """
    base = {
        "claim_id": claim.claim_id,
        "statute_id": claim.statute_id,
        "effect_id": claim.effect_id,
        "proof_semantic": APPROPRIATE_PLACE_POSITION_PROOF_SEMANTIC,
    }

    # 1. Schema.
    if claim.alphabetical_index_raw:
        return AppropriatePlaceClaimValidation(
            validated=False,
            rule_id=CLAIM_REJECTED_NUMERIC_WITNESS_RULE_ID,
            reason=(
                "claim carries a malformed alphabetical_index witness; the "
                "claim cannot authorize an appropriate-place insertion"
            ),
            detail={
                "claim_kind": claim.claim_kind,
                "position_kind": claim.position_kind,
                "alphabetical_index_raw": claim.alphabetical_index_raw,
            },
            **base,
        )
    if claim.relating_column_index_raw:
        return AppropriatePlaceClaimValidation(
            validated=False,
            rule_id=CLAIM_REJECTED_NUMERIC_WITNESS_RULE_ID,
            reason=(
                "table_row claim carries a malformed or missing "
                "relating_column_index witness; the claim cannot authorize "
                "a table-row insertion"
            ),
            detail={
                "claim_kind": claim.claim_kind,
                "position_kind": claim.position_kind,
                "relating_column_index_raw": claim.relating_column_index_raw,
            },
            **base,
        )
    schema_error = _schema_error(claim)
    if schema_error:
        return AppropriatePlaceClaimValidation(
            validated=False,
            rule_id=CLAIM_REJECTED_SCHEMA_RULE_ID,
            reason=schema_error,
            detail={"claim_kind": claim.claim_kind, "position_kind": claim.position_kind},
            **base,
        )
    # 2. Source binding. The authored snippet binds via the SAME classifier-faithful
    # recognizer the extracted-source stage uses, so a reviewer may quote the real
    # affecting source (including the ``in the appropriate place insert—`` form the
    # classifier classifies but the stricter lowering recognizer does not).
    if not _looks_like_appropriate_place_classifier_family(claim.source_snippet):
        return AppropriatePlaceClaimValidation(
            validated=False,
            rule_id=CLAIM_REJECTED_SOURCE_MISMATCH_RULE_ID,
            reason=(
                "claim source_snippet does not match an appropriate-place insert "
                "shape; the claim may not invent a placement for a free-form effect"
            ),
            detail={"source_snippet": claim.source_snippet[:240]},
            **base,
        )
    if _source_names_an_anchor(claim.source_snippet):
        return AppropriatePlaceClaimValidation(
            validated=False,
            rule_id=CLAIM_REJECTED_SOURCE_MISMATCH_RULE_ID,
            reason=(
                "claim source_snippet already names a concrete anchor; the insert "
                "is deterministic and a claim may not override a source-named anchor"
            ),
            detail={"source_snippet": claim.source_snippet[:240]},
            **base,
        )
    if effect is not None:
        effect_id = str(getattr(effect, "effect_id", "") or "")
        if effect_id and claim.effect_id and effect_id != claim.effect_id:
            return AppropriatePlaceClaimValidation(
                validated=False,
                rule_id=CLAIM_REJECTED_SOURCE_MISMATCH_RULE_ID,
                reason=(
                    "claim effect_id does not match the bound effect; claim must "
                    "bind to the real appropriate-place insert effect"
                ),
                detail={"bound_effect_id": effect_id},
                **base,
            )
        effect_source = _effect_appropriate_place_source_text(
            effect, extracted_source_text
        )
        if not _looks_like_appropriate_place_classifier_family(effect_source):
            return AppropriatePlaceClaimValidation(
                validated=False,
                rule_id=CLAIM_REJECTED_SOURCE_MISMATCH_RULE_ID,
                reason=(
                    "bound effect source does not carry an appropriate-place insert "
                    "shape; claim is not anchored to a real appropriate-place insert"
                ),
                detail={"effect_source_preview": effect_source[:240]},
                **base,
            )

    target_address_error = _target_address_error(claim)
    if target_address_error:
        return AppropriatePlaceClaimValidation(
            validated=False,
            rule_id=CLAIM_REJECTED_TARGET_CARRIER_RULE_ID,
            reason=target_address_error,
            detail={
                "target_list_eid": claim.target_list_eid,
                "target_address": claim.to_dict().get("target_address"),
            },
            **base,
        )

    # 3. Position consistency.
    position_error = _position_error(claim, target_list)
    if position_error:
        return AppropriatePlaceClaimValidation(
            validated=False,
            rule_id=CLAIM_REJECTED_POSITION_RULE_ID,
            reason=position_error,
            detail={
                "position_kind": claim.position_kind,
                "preceding_sibling_eid": claim.preceding_sibling_eid,
                "following_sibling_eid": claim.following_sibling_eid,
                "alphabetical_index": claim.alphabetical_index,
                "target_list_size": (len(target_list) if target_list is not None else -1),
            },
            **base,
        )

    return AppropriatePlaceClaimValidation(
        validated=True,
        rule_id=CLAIM_VALIDATED_RULE_ID,
        reason=(
            "owned appropriate-place position is well-formed, bound to a real "
            "anchor-free appropriate-place insert, and admissible in the target list"
        ),
        detail={
            "position_kind": claim.position_kind,
            "target_list_eid": claim.target_list_eid,
            "entry_label": claim.entry_label,
        },
        **base,
    )


def _schema_error(claim: AppropriatePlaceInsertClaim) -> str:
    if claim.claim_kind not in _CLAIM_KINDS:
        return f"unsupported claim_kind {claim.claim_kind!r}"
    if not claim.claim_id:
        return "missing claim_id"
    if not claim.statute_id:
        return "missing statute_id"
    if not claim.effect_id:
        return "missing effect_id"
    if not claim.target_list_eid:
        return "missing target_list_eid"
    if not claim.source_snippet:
        return "missing source_snippet"
    if not (claim.entry_label or claim.entry_text):
        return "missing entry payload (entry_label/entry_text both empty)"
    if claim.container_kind not in _CONTAINER_KINDS:
        return f"unsupported container_kind {claim.container_kind!r}"
    if claim.container_kind == CONTAINER_TABLE_ROW:
        # The legacy single-row carrier has two cells; both remain required even
        # when an explicitly authored multi-row payload is present, so the
        # scalar witness can never silently disappear at the gate.
        if not (claim.entry_label and claim.entry_text):
            return (
                "table_row container requires both entry_label and entry_text "
                "(the two row cells)"
            )
        # The apply-time table-row selector anchors on the cell text of the row
        # the new row follows, so a table_row claim must own a PRECEDING sibling.
        if claim.position_kind != POSITION_PRECEDING_SIBLING:
            return (
                "table_row container requires the preceding_sibling position "
                "(the cell text of the row the new row follows)"
            )
        if claim.relating_column_index < 1:
            return "table_row container requires a positive relating_column_index"
        if claim.table_rows:
            if not isinstance(claim.table_rows, tuple):
                return "table_rows must be a tuple of non-empty cell tuples"
            for row_index, table_row in enumerate(claim.table_rows):
                if not isinstance(table_row, tuple) or not table_row:
                    return (
                        "table_rows row "
                        f"{row_index} must be a non-empty tuple of cell strings"
                    )
                if any(not isinstance(cell, str) for cell in table_row):
                    return (
                        "table_rows row "
                        f"{row_index} contains a non-string cell"
                    )
    elif claim.container_kind == CONTAINER_LOCAL_LIST_ENTRY:
        if claim.table_rows:
            return "table_rows is only supported by the table_row container"
        if claim.position_kind not in {
            POSITION_PRECEDING_SIBLING,
            POSITION_FOLLOWING_SIBLING,
        }:
            return (
                "local_list_entry requires a named preceding_sibling or "
                "following_sibling position; an alphabetical index needs a "
                "separate exact-slot carrier"
            )
    elif claim.table_rows:
        return "table_rows is only supported by the table_row container"
    if claim.position_kind == POSITION_PRECEDING_SIBLING:
        if not claim.preceding_sibling_eid:
            return "preceding_sibling position requires preceding_sibling_eid"
        if claim.following_sibling_eid or claim.alphabetical_index >= 0:
            return "preceding_sibling position must not carry other position forms"
        return ""
    if claim.position_kind == POSITION_FOLLOWING_SIBLING:
        if not claim.following_sibling_eid:
            return "following_sibling position requires following_sibling_eid"
        if claim.preceding_sibling_eid or claim.alphabetical_index >= 0:
            return "following_sibling position must not carry other position forms"
        return ""
    if claim.position_kind == POSITION_ALPHABETICAL_INDEX:
        if claim.alphabetical_index < 0:
            return "alphabetical_index position requires a non-negative alphabetical_index"
        if claim.preceding_sibling_eid or claim.following_sibling_eid:
            return "alphabetical_index position must not carry a named sibling"
        return ""
    return f"unsupported position_kind {claim.position_kind!r}"


def _target_address_error(claim: AppropriatePlaceInsertClaim) -> str:
    """Validate typed claim containers against their eid display witness."""
    if claim.container_kind not in {
        CONTAINER_TABLE_ROW,
        CONTAINER_LOCAL_LIST_ENTRY,
    }:
        return ""
    target = claim.target_address
    if target is None:
        return (
            f"{claim.container_kind} container requires a typed target_address; "
            "target_list_eid is retained only as a display/source witness"
        )
    if target.special is not None or not target.path:
        return (
            f"{claim.container_kind} target_address must be an ordinary "
            "non-empty legal address"
        )
    expected_kind, expected_label = _table_container_path_part(claim)
    actual_kind, actual_label = target.path[-1]
    if (
        actual_kind != expected_kind
        or str(actual_label).strip().casefold() != str(expected_label).strip().casefold()
    ):
        return (
            f"{claim.container_kind} target_address terminal path does not match "
            "target_list_eid "
            f"witness ({expected_kind}-{expected_label})"
        )
    if claim.container_kind == CONTAINER_LOCAL_LIST_ENTRY:
        if expected_kind not in {"section", "subsection"}:
            return (
                "local_list_entry target_address must terminate at a section or "
                "subsection carrier"
            )
        if target.root not in (None, "body"):
            return "local_list_entry target_address must carry root=None or root='body'"
    elif expected_kind == "schedule":
        if target.root != UK_SUPPLEMENTS_ROOT:
            return "schedule table_row target_address must carry root='supplements'"
    elif target.root not in (None, "body"):
        return "body table_row target_address must carry root=None or root='body'"
    return ""


def _position_error(
    claim: AppropriatePlaceInsertClaim,
    target_list: Optional[Sequence[str]],
) -> str:
    if target_list is None:
        # No live view supplied: schema already proved the owned position is
        # internally consistent. Consistency against the list is checked at the
        # gate when a list is available.
        return ""
    members = [str(m) for m in target_list]
    if not members:
        return "claimed target list is empty; the appropriate-place container does not exist"
    if claim.position_kind == POSITION_PRECEDING_SIBLING:
        if claim.preceding_sibling_eid not in members:
            return (
                f"claimed preceding sibling {claim.preceding_sibling_eid!r} is not a "
                f"member of the target list"
            )
        return ""
    if claim.position_kind == POSITION_FOLLOWING_SIBLING:
        if claim.following_sibling_eid not in members:
            return (
                f"claimed following sibling {claim.following_sibling_eid!r} is not a "
                f"member of the target list"
            )
        return ""
    # alphabetical_index: valid slots are 0..len (len == append at end).
    if claim.alphabetical_index > len(members):
        return (
            f"claimed alphabetical_index {claim.alphabetical_index} is past the end of "
            f"the target list (size {len(members)})"
        )
    # Reject an incompatible re-insert: the entry's own label already occupies the
    # list (inserting it again would duplicate a present entry).
    if claim.entry_label and claim.entry_label in members:
        return (
            f"entry label {claim.entry_label!r} is already present in the target list; "
            f"the claimed slot is occupied by the entry itself"
        )
    return ""


@dataclass(frozen=True, slots=True)
class AppropriatePlaceInsertGateResult:
    """Whether a validated claim emits its insert, and at which anchor."""

    claim_id: str
    effect_id: str
    emitted: bool
    rule_id: str
    reason: str
    anchor_eid: str = ""
    operation: Optional[LegalOperation] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "claim_id": self.claim_id,
            "effect_id": self.effect_id,
            "emitted": self.emitted,
            "rule_id": self.rule_id,
            "reason": self.reason,
            "anchor_eid": self.anchor_eid,
            "owner_phase": UK_PHASE_EFFECT_METADATA_FRONTEND,
        }


def _claim_table_row_payload(claim: AppropriatePlaceInsertClaim) -> IRNode:
    """Build the row/table payload for a table-row appropriate-place insert.

    The shape mirrors what the normal UK table-row lowering lane emits for a
    single-row insert: a ``ROW`` of ``CELL`` cells, tagged with the
    ``uk_table_entry_label_insert_payload`` source rule the apply path recognizes.
    Cell texts are the OWNED entry label (column 1) and entry text (column 2).
    When a claim carries ``table_rows``, preserve the complete source-owned
    payload as a TABLE; replay already has a typed multi-row table carrier and
    inserts every row atomically at the one owned anchor.
    """
    def _row(cells: tuple[str, ...]) -> IRNode:
        return IRNode(
            kind=IRNodeKind.ROW,
            children=tuple(IRNode(kind=IRNodeKind.CELL, text=cell) for cell in cells),
            attrs={"source_rule_id": "uk_table_entry_label_insert_payload"},
        )

    if claim.table_rows:
        return IRNode(
            kind=IRNodeKind.TABLE,
            children=tuple(_row(cells) for cells in claim.table_rows),
            attrs={
                "source_rule_id": "uk_table_entry_label_insert_payload",
                "source_payload_mode": "table_rows",
            },
        )
    return _row((claim.entry_label, claim.entry_text))


def _table_row_insert_operation(
    claim: AppropriatePlaceInsertClaim,
    *,
    sequence: int,
    source: Optional[OperationSource],
) -> LegalOperation:
    """Emit a table-row INSERT op the existing apply path materializes.

    The op targets the CONTAINING provision (``target_list_eid``) — not a
    ``list/entry`` path — and carries a ``table_row_insert_selector:`` provenance
    note. The selector reuses the production ``column_entry`` mode: insert AFTER
    the unique row whose ``relating_column_index`` cell text is the owned
    preceding sibling. ``apply_ops`` resolves the descendant table, finds the
    anchor row, and splices the ROW payload — or BLOCKS (``entry_not_found`` /
    ``table_not_unique``) if the anchor is absent or ambiguous, so a stale or
    wrong anchor never over-applies.
    """
    target = claim.target_address
    if target is None:
        raise ValueError(
            "uk_appropriate_place_insert_target_carrier_missing: validated "
            "table_row claim has no typed target_address"
        )
    selector = {
        "selector_mode": "column_entry",
        "column_index": claim.relating_column_index,
        "relating_text": claim.preceding_sibling_eid,
        "direction": "after",
        "source_payload_mode": (
            "table_rows" if claim.table_rows else "single_table_row"
        ),
        # UK section tables are commonly wrapped in an implicit subsection
        # (for example s.379(1)).  The typed table_row claim owns the table
        # carrier, so the existing resolver may inspect that one subsection;
        # it still rejects zero/multiple carriers and never scans unrelated
        # descendants.
        "allow_implicit_subsection_one_table": True,
    }
    note = f"{_NOTE_TABLE_ROW_INSERT_SELECTOR}{json.dumps(selector, ensure_ascii=False)}"
    return LegalOperation(
        op_id=f"{claim.effect_id}_appropriate_place_{claim.claim_id}",
        sequence=sequence,
        action=StructuralAction.INSERT,
        target=target,
        payload=_claim_table_row_payload(claim),
        anchor=None,
        source=source,
        provenance_tags=(
            "uk_manual_claim",
            APPROPRIATE_PLACE_POSITION_PROOF_SEMANTIC,
            f"position_kind:{claim.position_kind}",
            f"container_kind:{CONTAINER_TABLE_ROW}",
            note,
        ),
        witness_rule_id=APPROPRIATE_PLACE_INSERT_EMITTED_RULE_ID,
    )


def _table_container_path_part(claim: AppropriatePlaceInsertClaim) -> tuple[str, str]:
    """Address (kind, label) for the table-row target path.

    The apply-time table-row resolver finds the table by walking the named
    containing provision's children, addressed by its structural kind and LABEL
    (a section path component is the bare section number, e.g. ``section-276`` ⇒
    ``("section", "276")``). We default to ``section``, which covers the
    witnessed index/definition tables, and fall back to the raw eid as the label
    when no recognised prefix is present.
    """
    eid = claim.target_list_eid
    for prefix, kind in (
        ("section-", "section"),
        ("schedule-", "schedule"),
        ("paragraph-", "paragraph"),
        ("subsection-", "subsection"),
    ):
        if eid.startswith(prefix):
            return kind, eid[len(prefix) :]
    return "section", eid


def _local_list_insert_operation(
    claim: AppropriatePlaceInsertClaim,
    *,
    sequence: int,
    source: Optional[OperationSource],
) -> LegalOperation:
    """Emit the existing typed non-schedule local-list insert carrier.

    This is deliberately narrower than the generic manual claim: the target is
    an explicit section/subsection address and placement is an owned named
    sibling.  Replay's ``non_schedule_local_list`` selector then proves the
    unique live ``SCHEDULE_ENTRY`` anchor before copy-on-write insertion.
    """
    target = claim.target_address
    if target is None:
        raise ValueError(
            "uk_appropriate_place_insert_target_carrier_missing: validated "
            "local_list_entry claim has no typed target_address"
        )
    if claim.position_kind == POSITION_PRECEDING_SIBLING:
        direction = "after"
        anchor_text = claim.preceding_sibling_eid
    elif claim.position_kind == POSITION_FOLLOWING_SIBLING:
        direction = "before"
        anchor_text = claim.following_sibling_eid
    else:
        raise ValueError(
            "uk_appropriate_place_insert_unsupported_position: local_list_entry "
            "claims require a named sibling"
        )
    # The local-list waist stores one textual ``SCHEDULE_ENTRY``.  The claim's
    # ``entry_text`` is the source-owned full payload when present; ``entry_label``
    # is only the fallback for a label-only claim and is not concatenated (which
    # would duplicate a label already carried in the payload text).
    payload_text = (claim.entry_text or claim.entry_label).strip()
    payload = IRNode(
        kind=IRNodeKind.SCHEDULE_ENTRY,
        text=payload_text,
        attrs={"source_rule_id": "uk_manual_claim_local_list_entry_insert_payload"},
    )
    selector = {
        "rule_id": "uk_effect_non_schedule_list_entry_insert",
        "direction": direction,
        "anchor_text": anchor_text,
        "inserted_text": payload_text,
        "target_ref": claim.target_list_eid,
        "target": legal_address_identity_token(target),
        "entry_carrier_family": "non_schedule_local_list",
        "source_anchor_form": "manual_claim_named_sibling",
        "source_payload_mode": "manual_claim",
    }
    note = f"schedule_list_entry_selector:{json.dumps(selector, ensure_ascii=False)}"
    return LegalOperation(
        op_id=f"{claim.effect_id}_appropriate_place_{claim.claim_id}",
        sequence=sequence,
        action=StructuralAction.INSERT,
        target=target,
        payload=payload,
        source=source,
        provenance_tags=(
            "uk_manual_claim",
            APPROPRIATE_PLACE_POSITION_PROOF_SEMANTIC,
            f"position_kind:{claim.position_kind}",
            f"container_kind:{CONTAINER_LOCAL_LIST_ENTRY}",
            note,
        ),
        witness_rule_id=APPROPRIATE_PLACE_INSERT_EMITTED_RULE_ID,
    )


def gate_appropriate_place_insert(
    claim: AppropriatePlaceInsertClaim,
    *,
    sequence: int,
    target_list: Optional[Sequence[str]] = None,
    validated: bool = False,
    source: Optional[OperationSource] = None,
) -> AppropriatePlaceInsertGateResult:
    """Emit a replayable appropriate-place insert at the claimed position.

    Precondition: ``validated`` reflects the result of
    ``validate_appropriate_place_claim`` for this claim. An unvalidated claim
    withholds (returns no operation). The default generic list/entry claim
    remains evidence-only; the explicit ``local_list_entry`` and ``table_row``
    carriers are the only forms with a typed UK replay owner.
    """
    if not validated:
        return AppropriatePlaceInsertGateResult(
            claim_id=claim.claim_id,
            effect_id=claim.effect_id,
            emitted=False,
            rule_id=APPROPRIATE_PLACE_INSERT_WITHHELD_RULE_ID,
            reason=(
                "appropriate-place claim is not validated; the insert is withheld "
                "and the effect stays on the manual frontier"
            ),
        )

    # The default list/entry form is still an evidence-only claim shape.  The
    # explicit local-list carrier below is the only generic-list form allowed
    # across the evidence → legal-state boundary; it owns a typed target and a
    # named sibling and delegates to the existing replay selector.
    if claim.container_kind == CONTAINER_LOCAL_LIST_ENTRY:
        target_address_error = _target_address_error(claim)
        if target_address_error:
            return AppropriatePlaceInsertGateResult(
                claim_id=claim.claim_id,
                effect_id=claim.effect_id,
                emitted=False,
                rule_id=APPROPRIATE_PLACE_INSERT_WITHHELD_TARGET_CARRIER_RULE_ID,
                reason=target_address_error,
            )
        if claim.position_kind not in {
            POSITION_PRECEDING_SIBLING,
            POSITION_FOLLOWING_SIBLING,
        }:
            return AppropriatePlaceInsertGateResult(
                claim_id=claim.claim_id,
                effect_id=claim.effect_id,
                emitted=False,
                rule_id=APPROPRIATE_PLACE_INSERT_WITHHELD_UNSUPPORTED_POSITION_RULE_ID,
                reason=(
                    "local_list_entry claim has no exact replay carrier for its "
                    "alphabetical/index position"
                ),
            )
        operation = _local_list_insert_operation(
            claim, sequence=sequence, source=source
        )
        return AppropriatePlaceInsertGateResult(
            claim_id=claim.claim_id,
            effect_id=claim.effect_id,
            emitted=True,
            rule_id=APPROPRIATE_PLACE_INSERT_EMITTED_RULE_ID,
            reason=(
                "validated local-list claim emits a schedule-entry insert at the "
                "owned named sibling"
            ),
            anchor_eid=(
                claim.preceding_sibling_eid
                if claim.position_kind == POSITION_PRECEDING_SIBLING
                else claim.following_sibling_eid
            ),
            operation=operation,
        )

    if claim.container_kind != CONTAINER_TABLE_ROW:
        return AppropriatePlaceInsertGateResult(
            claim_id=claim.claim_id,
            effect_id=claim.effect_id,
            emitted=False,
            rule_id=APPROPRIATE_PLACE_INSERT_WITHHELD_UNSUPPORTED_CONTAINER_RULE_ID,
            reason=(
                "appropriate-place claim has no typed UK replay carrier for its "
                "generic list/entry container; the placement remains on the "
                "manual frontier until a local-list selector is owned"
            ),
        )

    # Table-row container: the affected provision is a SECTION → TABLE → ROW*
    # shape (an index / definition table), so a list/entry op cannot materialize.
    # Emit the table-row-shaped op the production table-row apply path consumes,
    # anchored AFTER the owned preceding-sibling cell. The schema guarantees a
    # named preceding sibling for this container, so the anchor is fully owned.
    if claim.container_kind == CONTAINER_TABLE_ROW:
        target_address_error = _target_address_error(claim)
        if target_address_error:
            return AppropriatePlaceInsertGateResult(
                claim_id=claim.claim_id,
                effect_id=claim.effect_id,
                emitted=False,
                rule_id=APPROPRIATE_PLACE_INSERT_WITHHELD_TARGET_CARRIER_RULE_ID,
                reason=target_address_error,
            )
        operation = _table_row_insert_operation(
            claim, sequence=sequence, source=source
        )
        return AppropriatePlaceInsertGateResult(
            claim_id=claim.claim_id,
            effect_id=claim.effect_id,
            emitted=True,
            rule_id=APPROPRIATE_PLACE_INSERT_EMITTED_RULE_ID,
            reason=(
                "validated appropriate-place claim emits a table-row insert after "
                "the claimed preceding-sibling row in the target table"
            ),
            anchor_eid=claim.preceding_sibling_eid,
            operation=operation,
        )

    raise AssertionError(
        "validated appropriate-place claim reached an unsupported container "
        "after the gate guard"
    )


def attach_appropriate_place_replay_witness(
    claim: AppropriatePlaceInsertClaim,
    operation: LegalOperation,
    witness: UKLoweredOperationWitness,
) -> LegalOperation:
    """Attach the compile-owned source witness to a claimed INSERT operation.

    A validated manual claim is evidence until the compile seam binds it to the
    exact effect/source extraction.  The source-first authority filter therefore
    requires the same typed lowered-operation witness carried by ordinary
    lowering.  This helper is deliberately a subject check, not an authorization
    flag: it accepts only a witness whose operation/effect/target/action agree
    with the already-emitted claim operation, then stores the canonical sidecar
    that the authority filter decodes.
    """
    if operation.op_id != witness.op_id:
        raise ValueError(
            "appropriate-place replay witness op_id does not match emitted operation"
        )
    if operation.action is not witness.action:
        raise ValueError(
            "appropriate-place replay witness action does not match emitted operation"
        )
    if operation.target != witness.target:
        raise ValueError(
            "appropriate-place replay witness target does not match emitted operation"
        )
    if witness.effect_witness.effect_id != claim.effect_id:
        raise ValueError(
            "appropriate-place replay witness effect does not match the bound claim"
        )
    if operation.payload is None:
        raise ValueError(
            "appropriate-place replay witness requires the emitted payload carrier"
        )
    return dc_replace(
        operation,
        payload=_payload_with_rewrite_witness(operation.payload, witness),
    )
