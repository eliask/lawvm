"""Typed apply-result conservation carrier + per-op receipt lane for UK replay.

Wave 5 (``notes/CORE_PIPELINE_UNIFICATION_DESIGN.md`` §4) closes the two largest
accidental divergences UK carried after its apply fold moved onto the unified
``core/apply_seam.apply_op`` kernel (``replay_uk_ops``): the CORE doc §2.1 #4
conserved-wrapper hole and #5 receipt-emission-from-production hole.

This module adds, WITHOUT touching the bare ``replay_uk_ops`` callers:

  * :class:`UKApplyResult` + :func:`replay_uk_ops_conserved` — the AGENTS.md §1.8
    conserved wrapper. It mirrors :func:`replay_uk_ops` exactly (same replay
    semantics, same ``lo_ops_out`` / ``adjudications_out`` / ``mutation_events_out``
    side channels) and returns a :class:`~lawvm.core.filter_result.FilterResult`
    partitioning EVERY input op into accepted (its binding landed in the output
    statute) or rejected (prepare-time filtered OR apply-time skipped). The
    contract is monotone: every input op ends up accepted or rejected, never
    silently dropped.

  * :func:`uk_replay_write_receipts` — the seam-synthesized per-op
    :class:`~lawvm.core.write_receipt.WriteReceipt` lane (mirrors
    ``norway/grafter.py::no_replay_write_receipts`` and
    ``eu/pipeline.py::eu_replay_write_receipts``), driving
    ``core/apply_seam.apply_op`` with ``emit_receipts=True`` so the receipt is the
    OUTPUT of the universal apply step (CORE §2.1 #5). Each receipt's
    bound→landed divergence (UK RENUMBER relabel) is owned by the named rule
    ``uk_section_renumber_relabel`` so ``WriteReceipt.divergence_explained`` holds.

THE PARTITION IS SEAM-SOURCED, NOT ADJUDICATION-KEYED. UK emits ~70 distinct
``uk_replay_*`` adjudication kinds, most of which are recovery-applied
(``*_applied`` / ``*_recovered`` / ``*_resolved``), totality-probe skips
(``*_probe_skipped``), or post-apply findings (``*_tree_invariant_violation``),
NOT per-op skips. Enumerating the genuine-skip subset (the EE/EU/NO/SE approach)
would be fragile against UK's surface. Instead the partition reads the seam's
per-op ``AppliedOp.applied`` signal directly (via ``replay_uk_ops``'s
``applied_op_outcomes_out`` sink): a PREPARED op is accepted iff its seam apply
landed a write; a prepared op that landed no write is apply-skipped; a
prepare-filtered op is rejected at prepare time (carrying the prepare
adjudication's witness). The outcome list is aligned to preparation provenance
positions, never reconstructed from ``op_id``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, List, Mapping, Optional, Sequence

from lawvm.core.filter_result import (
    FilterConservationReport,
    FilterResult,
    RejectedItem,
    assert_filter_conservation_report_matches_result,
    assert_filter_result_conservation,
)
from lawvm.core.ir import IRStatute, LegalOperation
from lawvm.core.mutation_events import MutationEvent
from lawvm.core.observed_write_audit import ObservedWriteAudit
from lawvm.core.provenance import MigrationEvent
from lawvm.core.totalization import Reject
from lawvm.core.write_receipt import WriteReceipt
from lawvm.replay_adjudication import CompileAdjudication
from lawvm.uk_legislation.replay_executor import (
    _prepare_replay_uk_ops,
    replay_uk_ops,
)
from lawvm.uk_legislation.totalization_table import UK_TOTALIZATION_TABLE
from lawvm.uk_legislation.uk_write_receipts import emit_uk_op_receipt
from lawvm.uk_legislation.effects import UKEffectRecord
from lawvm.uk_legislation.uk_operation_account import (
    UKApplyTerminal,
    UKOperationAccountEvidence,
    build_uk_operation_account_evidence,
)


@dataclass(frozen=True, slots=True)
class UKApplyResult:
    """Typed apply-result conservation carrier (AGENTS.md §1.8).

    Mirrors the :class:`~lawvm.core.filter_result.FilterResult` contract shape:
    every op in the input set is either in ``applied_ops`` (its binding landed in
    the output statute) or surfaces as a
    :class:`~lawvm.core.filter_result.RejectedItem` witness in ``skipped_items``
    with a ``reason`` / ``reason_code`` and ``blocking`` disposition. The mutation
    footprint (the IRStatute returned by :func:`replay_uk_ops`) is the ``statute``
    field.

    The ``filter_result`` field is the canonical ``FilterResult`` projection of
    the same accepted/rejected partition, so callers that already consume the
    shared core type can reuse it without unpacking ``applied_ops`` /
    ``skipped_items`` separately.

    The optional ``write_receipts`` and ``write_audits`` fields carry per-op
    landed-write receipts and independent observed-vs-declared audits
    (AGENTS.md §2.3) when the conserved wrapper is invoked with
    ``emit_receipts=True``. Defaults are empty tuples so receipt-free callers
    pay no per-op snapshot overhead. ``migration_events`` carries the newly
    projected UK renumber/move evidence from this fold; all three are additive
    evidence and never authorize or change a replay write. Mirrors the
    EU/SE/NO precedents.
    """

    statute: IRStatute
    filter_result: "FilterResult[LegalOperation]"
    conservation_report: FilterConservationReport
    write_receipts: tuple["WriteReceipt", ...] = ()
    write_audits: tuple[ObservedWriteAudit, ...] = ()
    migration_events: tuple[MigrationEvent, ...] = ()
    apply_terminals: tuple[UKApplyTerminal, ...] = ()
    operation_account: UKOperationAccountEvidence | None = None

    def __post_init__(self) -> None:
        if type(self.statute) is not IRStatute:
            raise TypeError("UK apply result statute must be IRStatute")
        if type(self.filter_result) is not FilterResult:
            raise TypeError("UK apply result filter_result must be FilterResult")
        if type(self.conservation_report) is not FilterConservationReport:
            raise TypeError(
                "UK apply result conservation_report must be FilterConservationReport"
            )
        for field_name, values in (
            ("write_receipts", self.write_receipts),
            ("write_audits", self.write_audits),
            ("migration_events", self.migration_events),
            ("apply_terminals", self.apply_terminals),
        ):
            if type(values) is not tuple:
                raise TypeError(f"UK apply result {field_name} must be a tuple")
        if any(type(receipt) is not WriteReceipt for receipt in self.write_receipts):
            raise TypeError("UK apply result write_receipts must contain WriteReceipt values")
        if any(type(audit) is not ObservedWriteAudit for audit in self.write_audits):
            raise TypeError(
                "UK apply result write_audits must contain ObservedWriteAudit values"
            )
        if any(type(event) is not MigrationEvent for event in self.migration_events):
            raise TypeError(
                "UK apply result migration_events must contain MigrationEvent values"
            )
        if any(type(terminal) is not UKApplyTerminal for terminal in self.apply_terminals):
            raise TypeError(
                "UK apply result apply_terminals must contain UKApplyTerminal values"
            )
        assert_filter_conservation_report_matches_result(
            self.filter_result, self.conservation_report
        )
        if self.operation_account is not None and type(self.operation_account) is not UKOperationAccountEvidence:
            raise TypeError("operation_account must be UKOperationAccountEvidence or None")

    @property
    def applied_ops(self) -> tuple["LegalOperation", ...]:
        return self.filter_result.accepted_items

    @property
    def skipped_items(self) -> tuple["RejectedItem[LegalOperation]", ...]:
        return self.filter_result.rejected_items


def replay_uk_ops_conserved(
    base: IRStatute,
    ops: list[LegalOperation] | tuple["LegalOperation", ...],
    *,
    eid_map: Optional[dict[str, str]] = None,
    text_map: Optional[dict[str, str]] = None,
    allow_oracle_alignment: bool = True,
    verbose: bool = False,
    lo_ops_out: Optional[List[LegalOperation]] = None,
    adjudications_out: Optional[List[CompileAdjudication]] = None,
    mutation_events_out: Optional[list[MutationEvent]] = None,
    migration_events_out: Optional[list[MigrationEvent]] = None,
    replay_phase_timings_out: Optional[dict[str, float]] = None,
    emit_receipts: bool = False,
    apply_terminals_out: Optional[list[UKApplyTerminal]] = None,
    effect_records: Optional[Sequence[UKEffectRecord]] = None,
    effect_diagnostics: Optional[Sequence[Mapping[str, Any]]] = None,
    operation_account_out: Optional[list[UKOperationAccountEvidence]] = None,
    effect_raw_by_artifact: Optional[Mapping[str, bytes]] = None,
) -> UKApplyResult:
    """Apply a UK op set with a typed conservation receipt (§1.8).

    Mirrors :func:`replay_uk_ops` exactly (same replay semantics, same
        ``lo_ops_out`` / ``adjudications_out`` / ``mutation_events_out`` side
        channels — when the caller passes them, both the conserved typed result AND
        the existing descriptive streams are populated). Returns a
    :class:`UKApplyResult` whose ``filter_result`` partitions every input op into
    accepted (its replay applied) or rejected (its replay was prepare-filtered or
    apply-skipped, with a witness carrying the reason). The contract is monotone:
    every input op ends up either accepted or rejected, never silently dropped.

    Identity. The ``op_id`` string is NOT a safe identity key on its own — it
    defaults to "" and is not guaranteed unique. An EMPTY ``op_id`` is rejected
    with a ``ValueError`` (it cannot be attributed to any lane). DUPLICATE
    ``op_id`` values are tolerated: real UK lowering emits same-op_id sibling
    ops (an effect's structural + text legs share a ``key-…`` op_id), and the
    bare ``replay_uk_ops`` fold applies ops POSITIONALLY (never by op_id). The
    preparation result therefore carries original input positions, and the
    seam returns one landed boolean per preparation-accepted position. An op is
    rejected iff (a) it was filtered at prepare time (``replay_prepare`` moved
    it to the rejected lane with a typed adjudication) OR (b) it was a prepared
    op whose seam apply landed NO write. This keeps duplicate-id legs distinct
    instead of assigning a landed-write budget to whichever duplicate appears
    first.

    When ``emit_receipts=True``, per-op landed-write receipts and independent
    audits are produced via :func:`uk_replay_write_receipts` and surfaced on
    :attr:`UKApplyResult.write_receipts` / :attr:`UKApplyResult.write_audits`
    (the §2.9 guard-liveness fix: an evidence lane that exists but is
    unreachable from production is the worst-case silent failure). Mirrors
    EU/SE/NO.
    """
    ops_list = list(ops)
    op_ids = [op.op_id for op in ops_list]
    if any(not op_id for op_id in op_ids):
        empty_positions = [i for i, op_id in enumerate(op_ids) if not op_id]
        raise ValueError(
            "replay_uk_ops_conserved requires every op to carry a non-empty op_id "
            "(the conservation partition keys on op_id and an empty op_id would be "
            f"silently dropped from the skipped lane). Empty op_id at positions {empty_positions}."
        )

    # Duplicate op_ids are tolerated; positional preparation provenance keeps
    # their accepted/rejected lanes distinct.
    # The following historical count-model notes are retained only for audit
    # provenance; the implementation below uses the positional carrier.
    # same-op_id sibling ops (an effect whose structural + text legs share a
    # ``key-…`` op_id; ``prepare`` itself keys on op_id via set membership and so
    # the bare ``replay_uk_ops`` fold — which applies ops POSITIONALLY, never by
    # op_id — is unaffected by the collision). To stay an OUTPUT-PRESERVING
    # superset of the bare fold over the production corpus, the conserved
    # partition is therefore a MULTISET partition keyed on op_id COUNTS rather
    # than op_id identity: for each op_id, (# input ops) == (# prepare-rejected)
    # + (# prepared); among the prepared, (# landed a write) are accepted and the
    # rest are apply-skipped. Totality still holds (accepted + rejected == input)
    # and, in the common unique-op_id case, this is byte-identical to a set-keyed
    # partition. A specific duplicate leg's accepted-vs-skipped lane is inherently
    # ambiguous — the bare positional fold does not distinguish same-op_id
    # siblings either — so the multiset attribution is the faithful reflection of
    # the fold, not a lossy approximation of it. (Legacy count commentary is
    # retained only as historical context; the implementation is positional.)

    # Recover the prepare partition: prepare-filtered ops are rejected at
    # prepare time with a typed adjudication carrying the witness. The prepare
    # step's ``filter_result`` keeps accepted (forwarded to the apply fold) and
    # rejected (filtered) ops, each rejected one paired with its adjudication.
    prepared = _prepare_replay_uk_ops(
        ops_list,
        base_ir=base,
        verbose=verbose,
        adjudications_out=None,  # don't double-emit; the apply run below emits
    )
    # Preparation carries exact input positions for both lanes. Keep the
    # rejection witness indexed by that position; op_id is descriptive only and
    # may repeat across independent legs.
    prepare_rejected_by_input_index = {
        input_index: rejected_item
        for input_index, rejected_item in zip(
            prepared.rejected_input_indices,
            prepared.filter_result.rejected_items,
            strict=True,
        )
    }

    # The conserved result owns a migration projection as part of its evidence
    # account.  Capture it by default; callers may additionally receive the same
    # newly-emitted events through ``migration_events_out``.  The sink remains
    # additive: it never changes which legal operation lands.
    migration_sink = migration_events_out if migration_events_out is not None else []
    migration_sink_start = len(migration_sink)

    # Drive the bare apply fold, recording one landed boolean per preparation-
    # accepted op. This is deliberately positional: duplicate op_ids can carry
    # different targets or one can be filtered while its sibling lands.
    # ``adjudications_out`` (when the caller passed one) is routed directly so the
    # caller's accumulator gets the full descriptive stream AND a mid-fold raise
    # preserves the witnesses emitted before it.
    applied_op_outcomes: list[bool] = []
    terminal_sink = apply_terminals_out if apply_terminals_out is not None else []
    terminal_sink_start = len(terminal_sink)
    applied_statute = replay_uk_ops(
        base,
        ops_list,
        eid_map=eid_map,
        text_map=text_map,
        allow_oracle_alignment=allow_oracle_alignment,
        verbose=verbose,
        lo_ops_out=lo_ops_out,
        adjudications_out=adjudications_out,
        mutation_events_out=mutation_events_out,
        migration_events_out=migration_sink,
        replay_phase_timings_out=replay_phase_timings_out,
        applied_op_outcomes_out=applied_op_outcomes,
        apply_terminals_out=terminal_sink,
        effect_records=effect_records,
        effect_diagnostics=effect_diagnostics,
    )

    if len(applied_op_outcomes) != len(prepared.accepted_input_indices):
        raise RuntimeError(
            "UK replay conservation received a seam outcome count that does "
            "not match preparation-accepted input positions"
        )
    outcomes_by_input_index: list[Optional[bool]] = [None] * len(ops_list)
    for input_index, landed in zip(
        prepared.accepted_input_indices,
        applied_op_outcomes,
        strict=True,
    ):
        outcomes_by_input_index[input_index] = landed
    for input_index in prepared.rejected_input_indices:
        outcomes_by_input_index[input_index] = False
    if any(outcome is None for outcome in outcomes_by_input_index):
        raise RuntimeError(
            "UK replay conservation could not account for every input operation "
            "after preparation"
        )

    accepted: list[LegalOperation] = []
    rejected: list[RejectedItem[LegalOperation]] = []
    for input_index, op in enumerate(ops_list):
        if outcomes_by_input_index[input_index]:
            accepted.append(op)
            continue
        prepare_rejected_item = prepare_rejected_by_input_index.get(input_index)
        if prepare_rejected_item is not None:
            # Filtered at prepare time — carry the exact positional witness.
            rejected.append(prepare_rejected_item)
            continue
        # Prepared but landed no write (target not found / no-op / unsupported
        # action that the dispatch skipped). The descriptive adjudication (when
        # ``adjudications_out`` was passed) carries the detail; the conserved
        # rejected lane is the per-op witness regardless.
        #
        # θ (§2.3): the disposition is the UK table's SEAM-SOURCED strict default
        # — ``UK_TOTALIZATION_TABLE.default`` — so the off-domain reason code has
        # a single source (``uk_legislation/totalization_table.py``). The UK is
        # the I1 ✓seam frontend: this cell is the DEFAULT precisely because the
        # accepted/rejected partition is derived from the seam applied-signal, not
        # enumerated per lane. Reading it through the table is byte-identical
        # (``default.code == "uk_apply_no_write"``).
        #
        # Reason-code namespace note: this is a conserved-wrapper
        # ``RejectedItem.reason_code``, NOT a ``CompileAdjudication`` kind. It is
        # deliberately NOT in the ``uk_replay_*`` namespace so it does not
        # collide with the adjudication-kind ownership registry that
        # ``tests/test_uk_source_adjudication.py`` enforces over every
        # ``uk_replay_*`` literal in the replay modules (the apply-skip's
        # descriptive adjudication, when ``adjudications_out`` is passed, carries
        # the owned ``uk_replay_target_not_found`` / ``uk_replay_*`` kind).
        no_write_disposition = UK_TOTALIZATION_TABLE.default
        assert isinstance(no_write_disposition, Reject)
        rejected.append(
            RejectedItem(
                item=op,
                reason="UK apply landed no write for this op (target not found, no-op, or unsupported action).",
                reason_code=no_write_disposition.code,
                blocking=False,
            )
        )

    write_receipts: tuple[WriteReceipt, ...] = ()
    write_audits: tuple[ObservedWriteAudit, ...] = ()
    if emit_receipts:
        audit_sink: list[ObservedWriteAudit] = []
        _, write_receipts = uk_replay_write_receipts(
            base,
            ops_list,
            eid_map=eid_map,
            text_map=text_map,
            allow_oracle_alignment=allow_oracle_alignment,
            write_audits_out=audit_sink,
        )
        write_audits = tuple(audit_sink)

    operation_account: UKOperationAccountEvidence | None = None
    if operation_account_out is not None:
        operation_account = build_uk_operation_account_evidence(
            effects=tuple(effect_records or ()),
            ops=ops_list,
            terminals=tuple(terminal_sink[terminal_sink_start:]),
            raw_by_artifact=effect_raw_by_artifact,
        )
        operation_account_out.append(operation_account)

    operation_account: UKOperationAccountEvidence | None = None
    if operation_account_out is not None:
        operation_account = build_uk_operation_account_evidence(
            effects=tuple(effect_records or ()),
            ops=ops_list,
            terminals=tuple(terminal_sink[terminal_sink_start:]),
            raw_by_artifact=effect_raw_by_artifact,
        )
        operation_account_out.append(operation_account)

    filter_result = FilterResult(
        accepted_items=tuple(accepted),
        rejected_items=tuple(rejected),
    )
    return UKApplyResult(
        statute=applied_statute,
        filter_result=filter_result,
        conservation_report=assert_filter_result_conservation(ops_list, filter_result),
        write_receipts=write_receipts,
        write_audits=write_audits,
        migration_events=tuple(migration_sink[migration_sink_start:]),
        apply_terminals=tuple(terminal_sink[terminal_sink_start:]),
        operation_account=operation_account,
    )


def uk_replay_write_receipts(
    base: IRStatute,
    ops: list[LegalOperation] | tuple[LegalOperation, ...],
    *,
    eid_map: Optional[dict[str, str]] = None,
    text_map: Optional[dict[str, str]] = None,
    allow_oracle_alignment: bool = True,
    write_audits_out: Optional[list[ObservedWriteAudit]] = None,
) -> tuple[IRStatute, tuple[WriteReceipt, ...]]:
    """Apply ops one at a time and emit per-op :class:`WriteReceipt` records (§2.3).

    Mirrors ``norway/grafter.py::no_replay_write_receipts`` and
    ``eu/pipeline.py::eu_replay_write_receipts``. For each op, applies it via
    :func:`replay_uk_ops` to a single-op list with a ``write_receipts_out`` sink,
    so UK's existing :func:`emit_uk_op_receipt` (the seam's receipt synthesis is
    byte-identical to it: the ``receipt_helper_prefix`` /
    ``renumber_migration_rule_ids`` on the UK profile match) produces the §2.3
    receipt from the actual before/after IR diff. Skipped ops (no body change)
    emit no receipt — the conserved FilterResult's rejected_items lane carries
    the witness instead.

    Per-op apply is NOT guaranteed body-equal to the full
    :func:`replay_uk_ops` fold when the replay branches on multi-op interlocks
    (e.g. renumber-before-insert ordering edges, same-source text-patch chains);
    like NO's renumber-vacate chain, that is a pre-existing property of the
    single-op receipt fold, orthogonal to the receipt CONTRACT this lane proves.
    ``write_audits_out`` is an optional additive sink aligned with the emitted
    receipts; skipped/no-op operations emit neither. Returns
    ``(final_statute, receipts_tuple)`` for backward compatibility.
    """
    current = base
    receipts: list[WriteReceipt] = []
    for op in ops:
        sink: list[WriteReceipt] = []
        audit_sink: list[ObservedWriteAudit] = []
        current = replay_uk_ops(
            current,
            [op],
            eid_map=eid_map,
            text_map=text_map,
            allow_oracle_alignment=allow_oracle_alignment,
            write_receipts_out=sink,
            write_audits_out=audit_sink,
        )
        receipts.extend(sink)
        if write_audits_out is not None:
            write_audits_out.extend(audit_sink)
    return current, tuple(receipts)


# ``emit_uk_op_receipt`` is re-exported here so the receipt synthesis used by the
# single-op fold above is importable alongside the conserved wrapper (the §2.3
# producer-side record). Kept as a module attribute reference (not a star-export)
# so static analysis sees the binding.
_emit_uk_op_receipt: Any = emit_uk_op_receipt
