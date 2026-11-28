"""Per-op WriteReceipt emission for the UK replay executor (AGENTS.md §2.3).

Mirrors the NO precedent ``tests/test_no_renumber_migration.py`` and the SE
analog. Exercises:

* the ``emit_uk_op_receipt`` helper at unit granularity (the typed §2.3 contract
  fields from a before/after IR body diff);
* the production lane ``replay_uk_ops(..., write_receipts_out=...)`` — one
  receipt per APPLIED op, multi-op effects emit one receipt each, receipts carry
  op id + target;
* the RENUMBER named-migration stamp (``uk_section_renumber_relabel``) so a
  relabel divergence audits as ``qualified`` (``divergence_explained`` True), and
  the rule id is registered in the UK spec-ledger catalog;
* grounding-neutrality: passing the sink does NOT change the replayed statute
  (the §2.7 byte-stable invariant) — the receipts are additive evidence.
"""
import json
from dataclasses import replace as dc_replace

from lawvm.core.ir import (
    IRNode,
    IRStatute,
    LegalAddress,
    LegalOperation,
    TextPatchSpec,
    TextSelector,
)
from lawvm.core.observed_write_audit import (
    ObservedWriteAudit,
    build_observed_write_audit,
)
from lawvm.core.provenance import OperationSource, compute_source_anchor
from lawvm.core.mutation_events import MutationEvent
from lawvm.core.statute_tree_paths import (
    diff_ir_statute_paths_identity_pruned,
    root_statute_tree_path,
    statute_forest_root_path,
)
from lawvm.core.semantic_types import FacetKind
from lawvm.core.semantic_types import IRNodeKind, StructuralAction, TextPatchKindEnum
from lawvm.core.write_receipt import WriteReceipt
from lawvm.uk_legislation.replay_executor import UKReplayExecutor, replay_uk_ops
from lawvm.uk_legislation.replay_conserved import replay_uk_ops_conserved
from lawvm.uk_legislation.canonicalize import canonicalize_uk_address
from lawvm.uk_legislation.uk_write_receipts import (
    UK_INSERT_COPY_ON_WRITE_PARENT_RULE_ID,
    UK_SECTION_RENUMBER_RELABEL_RULE_ID,
    UK_TABLE_ENTRY_ROW_INSERT_RULE_ID,
    emit_uk_op_receipt,
)
from lawvm.tools.spec_ledger_uk_catalog import _UK_RULE_SPECS

def _section(label: str, text: str) -> IRNode:
    return IRNode(kind=IRNodeKind.SECTION, label=label, text=text)


def _statute(*sections: IRNode, supplements: tuple[IRNode, ...] = ()) -> IRStatute:
    body = IRNode(kind=IRNodeKind.BODY, label="", children=tuple(sections))
    return IRStatute(
        statute_id="ukpga/2000/1",
        title="Test Act",
        body=body,
        supplements=supplements,
    )


def _schedule(label: str, text: str) -> IRNode:
    return IRNode(
        kind=IRNodeKind.SCHEDULE,
        label=label,
        children=(_section("1", text),),
    )


def _text_replace_op(op_id: str, section_label: str, match: str, replacement: str) -> LegalOperation:
    return LegalOperation(
        op_id=op_id,
        sequence=0,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(("section", section_label),)),
        text_patch=TextPatchSpec(
            selector=TextSelector(match_text=match),
            replacement=replacement,
            kind=TextPatchKindEnum.REPLACE,
        ),
    )


def test_emit_uk_op_receipt_unit_records_audited_fields() -> None:
    """The helper synthesizes op_id/action/target/footprint/hashes from a diff."""
    before = _statute(_section("1", "old text"))
    after = _statute(_section("1", "new text"))
    op = _text_replace_op("op-x", "1", "old", "new")

    receipt = emit_uk_op_receipt(before, after, op)

    assert receipt is not None
    assert receipt.op_id == "op-x"
    assert receipt.action == "text_replace"
    body_path = root_statute_tree_path((("section", "1"),), root=None)
    assert receipt.bound_target_path == body_path
    assert receipt.landed_primary_path == body_path
    assert receipt.replaced_paths == (body_path,)
    # pre/post hashes present and DIFFER (the text changed).
    key = "lawvm_root:body/section:1"
    assert key in receipt.pre_hashes and key in receipt.post_hashes
    assert receipt.pre_hashes[key] != receipt.post_hashes[key]
    assert receipt.divergence_explained() is True


def test_emit_uk_op_receipt_returns_none_on_no_op() -> None:
    """A no-op apply (no tree change) emits no receipt — the adjudication carries it."""
    before = _statute(_section("1", "same"))
    after = before
    op = _text_replace_op("op-noop", "1", "absent-anchor", "x")
    assert emit_uk_op_receipt(before, after, op) is None


def test_replay_uk_ops_emits_one_receipt_per_applied_op() -> None:
    """A multi-op effect emits one receipt per applied op, each carrying its op id."""
    statute = _statute(_section("1", "alpha"), _section("2", "beta"))
    ops = [
        _text_replace_op("op-1", "1", "alpha", "ALPHA"),
        _text_replace_op("op-2", "2", "beta", "BETA"),
    ]
    receipts: list[WriteReceipt] = []
    replay_uk_ops(statute, ops, write_receipts_out=receipts)

    assert [r.op_id for r in receipts] == ["op-1", "op-2"]
    assert [r.action for r in receipts] == ["text_replace", "text_replace"]
    assert [r.bound_target_path for r in receipts] == [
        root_statute_tree_path((("section", "1"),), root=None),
        root_statute_tree_path((("section", "2"),), root=None),
    ]
    for r in receipts:
        assert r.divergence_explained() is True


def test_replay_uk_ops_emits_independent_write_audits_with_receipts() -> None:
    statute = _statute(_section("1", "alpha"))
    ops = [_text_replace_op("op-1", "1", "alpha", "ALPHA")]
    receipts: list[WriteReceipt] = []
    audits: list[ObservedWriteAudit] = []

    replay_uk_ops(
        statute,
        ops,
        write_receipts_out=receipts,
        write_audits_out=audits,
    )

    assert [audit.op_id for audit in audits] == ["op-1"]
    assert audits[0].audit_status == "clean"
    assert audits[0].observed_changed_paths == audits[0].receipt_declared_paths


def test_replay_uk_ops_is_grounding_neutral() -> None:
    """Passing the sink does NOT change the replayed statute (byte-stable, §2.7)."""
    statute = _statute(_section("1", "alpha"), _section("2", "beta"))
    ops = [
        _text_replace_op("op-1", "1", "alpha", "ALPHA"),
        _text_replace_op("op-2", "2", "beta", "BETA"),
    ]
    receipts: list[WriteReceipt] = []
    with_sink = replay_uk_ops(statute, ops, write_receipts_out=receipts)
    without_sink = replay_uk_ops(statute, ops)

    assert with_sink.body == without_sink.body
    assert receipts  # the sink did collect (so the neutrality claim is non-vacuous)


def test_uk_write_receipt_carries_apply_owned_source_anchor() -> None:
    """The landed receipt retains the exact parser-owned byte anchor."""
    raw = b"old clause"
    anchor = compute_source_anchor(
        source_artifact_id="ukpga/2000/1",
        raw_bytes=raw,
        clause_text="old clause",
    )
    assert anchor is not None
    op = _text_replace_op("op-anchored", "1", "old", "new")
    op = dc_replace(
        op,
        source=OperationSource(
            statute_id="ukpga/2000/1",
            raw_text="old clause",
            source_anchor=anchor,
        ),
    )
    receipts: list[WriteReceipt] = []
    replay_uk_ops(_statute(_section("1", "old")), [op], write_receipts_out=receipts)
    assert len(receipts) == 1
    assert receipts[0].source_anchor == anchor


def test_uk_write_receipt_retains_declared_physical_recovery_boundary() -> None:
    """A wrapper/CoW path is carried with its named recovery rule."""
    before = _statute(_section("1", "old"))
    after = _statute(_section("1", "new"))
    op = _text_replace_op("op-recovery", "1", "old", "new")
    physical_path = root_statute_tree_path((('section', '1'),), root=None)
    receipt = emit_uk_op_receipt(
        before,
        after,
        op,
        declared_recovery_paths=(physical_path,),
        declared_recovery_rule_ids=("uk_replay_target_physical_path_bound",),
    )
    assert receipt is not None
    assert physical_path in receipt.declared_footprint()
    assert receipt.recovery_rule_ids == ("uk_replay_target_physical_path_bound",)


def test_replay_table_row_insert_receipt_tracks_physical_table_write() -> None:
    """A typed row insert declares the table copy-on-write, not its host section."""
    table = IRNode(
        kind=IRNodeKind.TABLE,
        children=(
            IRNode(
                kind=IRNodeKind.ROW,
                children=(
                    IRNode(kind=IRNodeKind.CELL, text="Anchor one"),
                    IRNode(kind=IRNodeKind.CELL, text="Anchor two"),
                ),
            ),
            IRNode(
                kind=IRNodeKind.ROW,
                children=(
                    IRNode(kind=IRNodeKind.CELL, text="Tail one"),
                    IRNode(kind=IRNodeKind.CELL, text="Tail two"),
                ),
            ),
        ),
    )
    before = _statute(
        IRNode(
            kind=IRNodeKind.SECTION,
            label="159",
            children=(
                IRNode(
                    kind=IRNodeKind.SUBSECTION,
                    label="5",
                    children=(table,),
                ),
            ),
        )
    )
    op = LegalOperation(
        op_id="table-row-receipt",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "159"), ("subsection", "5"))),
        payload=IRNode(
            kind=IRNodeKind.ROW,
            children=(
                IRNode(kind=IRNodeKind.CELL, text="Inserted one"),
                IRNode(kind=IRNodeKind.CELL, text="Inserted two"),
            ),
        ),
        provenance_tags=(
            "table_row_insert_selector:"
            + json.dumps({"selector_mode": "row_number", "direction": "after", "row_number": 1}),
        ),
    )
    receipts: list[WriteReceipt] = []
    after = replay_uk_ops(
        before,
        [op],
        write_receipts_out=receipts,
        allow_oracle_alignment=False,
    )

    assert len(receipts) == 1
    receipt = receipts[0]
    table_path = root_statute_tree_path(
        (("section", "159"), ("subsection", "5"), ("table", "")),
        root=None,
    )
    assert receipt.bound_target_path == root_statute_tree_path(
        (("section", "159"), ("subsection", "5")),
        root=None,
    )
    assert receipt.landed_primary_path == table_path
    assert receipt.created_paths == ()
    assert receipt.replaced_paths == (table_path,)
    assert receipt.recovery_rule_ids == (UK_TABLE_ENTRY_ROW_INSERT_RULE_ID,)
    assert UK_TABLE_ENTRY_ROW_INSERT_RULE_ID in _UK_RULE_SPECS
    assert receipt.pre_hashes["lawvm_root:body/section:159/subsection:5/table:"]
    assert receipt.post_hashes["lawvm_root:body/section:159/subsection:5/table:"]

    observed = diff_ir_statute_paths_identity_pruned(before, after)
    audit = build_observed_write_audit(
        before.body,
        after.body,
        receipt,
        observed_paths=observed,
    )
    assert audit.audit_status in {"clean", "qualified"}
    assert audit.undeclared_paths == ()
    assert audit.unobserved_declared_paths == ()


def test_uk_renumber_receipt_carries_named_migration_rule() -> None:
    """A RENUMBER receipt stamps the named migration rule so divergence is explained."""
    op = LegalOperation(
        op_id="op-renum",
        sequence=0,
        action=StructuralAction.RENUMBER,
        target=LegalAddress(path=(("section", "5"),)),
        destination=LegalAddress(path=(("section", "5A"),)),
    )
    # Simulate the landed relabel: section 5 -> 5A in the body.
    before = _statute(_section("5", "body of five"))
    after = _statute(_section("5A", "body of five"))

    receipt = emit_uk_op_receipt(before, after, op)

    assert receipt is not None
    assert receipt.action == "renumber"
    source_path = root_statute_tree_path((("section", "5"),), root=None)
    destination_path = root_statute_tree_path((("section", "5A"),), root=None)
    assert receipt.bound_target_path == source_path
    assert receipt.landed_primary_path == destination_path
    observed = diff_ir_statute_paths_identity_pruned(before, after)
    assert observed == (root_statute_tree_path((), root=None),)
    assert receipt.renumbered_paths == ()
    assert receipt.replaced_paths == observed
    assert receipt.declared_footprint() == observed
    assert receipt.migration_rule_ids == (UK_SECTION_RENUMBER_RELABEL_RULE_ID,)
    assert receipt.divergence_explained() is True
    # The identity-pruned diff is the body. The migration rule names the
    # section relabel; it does not replace the body path in the footprint.
    audit = build_observed_write_audit(
        before.body,
        after.body,
        receipt,
        observed_paths=observed,
    )
    assert audit.audit_status == "clean"
    assert audit.undeclared_paths == ()
    assert audit.unobserved_declared_paths == ()
    assert source_path not in receipt.declared_footprint()
    assert destination_path not in receipt.declared_footprint()


def test_uk_renumber_rule_registered_in_catalog() -> None:
    """The migration rule id is a registered UK spec-ledger rule (named owner)."""
    assert UK_SECTION_RENUMBER_RELABEL_RULE_ID in _UK_RULE_SPECS


def test_uk_repeal_receipt_marks_removed_and_blanks_post_hash() -> None:
    """A REPEAL records the removed path and a "" post hash (absent subtree)."""
    op = LegalOperation(
        op_id="op-repeal",
        sequence=0,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=(("section", "2"),)),
    )
    before = _statute(_section("1", "keep"), _section("2", "drop"))
    after = _statute(_section("1", "keep"))

    receipt = emit_uk_op_receipt(before, after, op)
    assert receipt is not None
    assert receipt.action == "repeal"
    observed = diff_ir_statute_paths_identity_pruned(before, after)
    assert receipt.removed_paths == observed
    assert receipt.declared_footprint() == observed
    assert receipt.post_hashes["lawvm_root:body/section:2"] == ""
    assert receipt.pre_hashes["lawvm_root:body/section:2"] != ""


def test_uk_schedule_replace_repeal_and_insert_receipts_are_rooted() -> None:
    """Production schedule writes retain a supplements-rooted receipt footprint."""
    schedule_statute = _statute(
        _section("1", "body"),
        supplements=(_schedule("1", "old schedule"),),
    )
    replace = LegalOperation(
        op_id="schedule-replace",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(("schedule", "1"), ("section", "1")),
            root="supplements",
        ),
        payload=_section("1", "new schedule"),
    )
    repeal = LegalOperation(
        op_id="schedule-repeal",
        sequence=1,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=(("schedule", "1"),), root="supplements"),
    )
    insert = LegalOperation(
        op_id="schedule-insert",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("schedule", "2"),), root="supplements"),
        payload=_schedule("2", "inserted schedule"),
    )

    for op in (replace, repeal, insert):
        receipts: list[WriteReceipt] = []
        result = replay_uk_ops(schedule_statute, [op], write_receipts_out=receipts)
        assert result is not schedule_statute
        assert len(receipts) == 1
        receipt = receipts[0]
        assert receipt.bound_target_path is not None
        assert receipt.bound_target_path[0] == ("lawvm_root", "supplements")
        assert receipt.declared_footprint()
        assert receipt.pre_hashes or receipt.post_hashes


def test_uk_insert_receipt_lists_the_observed_copy_on_write_parent() -> None:
    before = _statute(_section("1", "body"))
    op = LegalOperation(
        op_id="copy-on-write-insert",
        sequence=1,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=(("section", "2"),)),
        payload=_section("2", "inserted"),
    )
    receipts: list[WriteReceipt] = []
    after = replay_uk_ops(before, [op], write_receipts_out=receipts)

    assert len(receipts) == 1
    receipt = receipts[0]
    observed = diff_ir_statute_paths_identity_pruned(before, after)
    assert receipt.created_paths == observed
    assert receipt.declared_footprint() == observed
    assert receipt.recovery_rule_ids == (UK_INSERT_COPY_ON_WRITE_PARENT_RULE_ID,)
    assert UK_INSERT_COPY_ON_WRITE_PARENT_RULE_ID in _UK_RULE_SPECS
    audit = build_observed_write_audit(
        before,
        after,
        receipt,
    )
    assert audit.audit_status == "clean"
    assert audit.matched_rule_ids == ()
    assert audit.undeclared_paths == ()
    assert audit.unobserved_declared_paths == ()


def test_direct_executor_mutation_events_use_the_forest_root_frame() -> None:
    """The low-level executor must not leak rootless schedule event paths."""
    before = _statute(
        _section("1", "body"),
        supplements=(_schedule("1", "old schedule"),),
    )
    op = LegalOperation(
        op_id="direct-rooted-schedule-event",
        sequence=1,
        action=StructuralAction.REPLACE,
        # Exercise the legacy rootless carrier: the replay waist stamps the
        # supplements root before lookup and side-channel projection.
        target=LegalAddress(path=(("schedule", "1"), ("section", "1"))),
        payload=_section("1", "new schedule"),
    )
    events: list[MutationEvent] = []
    executor = UKReplayExecutor(before, mutation_events_out=events)

    executor.apply_op(op)

    assert executor.statute.body.children[0].text == "body"
    assert executor.statute.supplements[0].children[0].text == "new schedule"
    assert len(events) == 1
    event = events[0]
    expected = root_statute_tree_path(
        (("schedule", "1"), ("section", "1")),
        root="supplements",
    )
    assert event.resolved_target_path == expected
    assert event.replaced_paths == (expected,)


def test_uk_whole_act_repeal_receipt_covers_body_and_supplements() -> None:
    """Whole-act evidence uses a forest identity plus both compartment hashes."""
    before = _statute(
        _section("1", "body"),
        supplements=(_schedule("1", "schedule"),),
    )
    op = LegalOperation(
        op_id="whole-repeal",
        sequence=1,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=(), special=FacetKind.WHOLE_ACT),
    )
    receipts: list[WriteReceipt] = []
    mutation_events = []
    after = replay_uk_ops(
        before,
        [op],
        write_receipts_out=receipts,
        mutation_events_out=mutation_events,
    )

    assert after.body.children == ()
    assert after.supplements == ()
    assert len(receipts) == 1
    receipt = receipts[0]
    assert receipt.bound_target_path == statute_forest_root_path()
    assert receipt.landed_primary_path == statute_forest_root_path()
    assert receipt.removed_paths == (
        root_statute_tree_path((), root=None),
        root_statute_tree_path((), root="supplements"),
    )
    assert set(receipt.pre_hashes) == {
        "lawvm_root:body",
        "lawvm_root:supplements",
    }
    assert set(receipt.post_hashes) == set(receipt.pre_hashes)
    assert len(mutation_events) == 1
    assert mutation_events[0].resolved_target_path == statute_forest_root_path()
    assert mutation_events[0].removed_paths == (
        root_statute_tree_path((), root=None),
        root_statute_tree_path((), root="supplements"),
    )


def test_uk_replay_root_scopes_duplicate_schedule_eids_and_rejects_unknown_root() -> None:
    body_schedule = IRNode(
        kind=IRNodeKind.SCHEDULE,
        label="1",
        attrs={"eId": "schedule-1"},
        children=(_section("1", "body schedule"),),
    )
    supplement_schedule = IRNode(
        kind=IRNodeKind.SCHEDULE,
        label="1",
        attrs={"eId": "schedule-1"},
        children=(_section("1", "supplement schedule"),),
    )
    before = _statute(body_schedule, supplements=(supplement_schedule,))
    replace = LegalOperation(
        op_id="rooted-schedule-replace",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(("schedule", "1"), ("section", "1")),
            root="supplements",
        ),
        payload=_section("1", "supplement changed"),
    )
    adjudications = []
    events = []
    replayed = replay_uk_ops(
        before,
        [replace],
        adjudications_out=adjudications,
        mutation_events_out=events,
        allow_oracle_alignment=False,
    )
    assert replayed.body.children[0].children[0].text == "body schedule"
    assert replayed.supplements[0].children[0].text == "supplement changed"
    assert events
    for event in events:
        event_paths = (
            tuple(path for path in event.created_paths)
            + tuple(path for path in event.removed_paths)
            + tuple(path for path in event.replaced_paths)
        )
        assert all(path and path[0][0] == "lawvm_root" for path in event_paths)
        assert event.resolved_target_path is None or event.resolved_target_path[0][0] == "lawvm_root"

    unknown_root = dc_replace(
        replace,
        op_id="unknown-root",
        target=LegalAddress(
            path=(("section", "1"),),
            root="annex",
        ),
        payload=_section("1", "must not land"),
    )
    rejected_adjudications = []
    rejected = replay_uk_ops(
        before,
        [unknown_root],
        adjudications_out=rejected_adjudications,
        allow_oracle_alignment=False,
    )
    assert rejected == before
    assert any(
        item.detail["reason_code"] == "root_unknown_for_uk_statute"
        for item in rejected_adjudications
    )


def test_uk_replay_stamps_rootless_schedule_before_mutation() -> None:
    before = _statute(
        _section("1", "body"),
        supplements=(_schedule("1", "old schedule"),),
    )
    op = LegalOperation(
        op_id="rootless-schedule",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("schedule", "1"), ("section", "1"))),
        payload=_section("1", "new schedule"),
    )
    adjudications = []
    mutation_events = []
    write_receipts = []
    replayed = replay_uk_ops(
        before,
        [op],
        adjudications_out=adjudications,
        mutation_events_out=mutation_events,
        write_receipts_out=write_receipts,
        allow_oracle_alignment=False,
    )
    assert replayed.body.children[0].text == "body"
    assert replayed.supplements[0].children[0].text == "new schedule"
    assert all(item.kind != "uk_replay_schedule_root_stamped" for item in adjudications)
    assert mutation_events[0].resolved_target_path == root_statute_tree_path(
        (("schedule", "1"), ("section", "1")), root="supplements"
    )
    assert write_receipts[0].bound_target_path == root_statute_tree_path(
        (("schedule", "1"), ("section", "1")), root="supplements"
    )


def test_uk_canonicalize_preserves_explicit_root_and_replay_rejects_mismatch() -> None:
    """A path-shape canonicalizer must not reroute an explicit compartment."""
    body_root = LegalAddress(
        path=(("schedule", "1"), ("section", "1")),
        root="body",
    )
    unknown_root = LegalAddress(
        path=(("schedule", "1"), ("section", "1")),
        root="annex",
    )
    assert canonicalize_uk_address(body_root) == body_root
    assert canonicalize_uk_address(unknown_root) == unknown_root

    before = _statute(
        _section("1", "body"),
        supplements=(_schedule("1", "old schedule"),),
    )
    op = LegalOperation(
        op_id="explicit-body-schedule-root",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=canonicalize_uk_address(body_root),
        payload=_section("1", "must not land"),
    )
    adjudications = []
    assert replay_uk_ops(
        before,
        [op],
        adjudications_out=adjudications,
        allow_oracle_alignment=False,
    ) == before
    assert any(
        item.detail["reason_code"] == "root_path_mismatch_body_schedule"
        for item in adjudications
    )


def test_uk_noop_replay_preserves_identity_and_does_not_poison_next_write() -> None:
    before = _statute(_section("1", "same"))
    noop = LegalOperation(
        op_id="identical-replace",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "1"),)),
        payload=_section("1", "same"),
    )
    real = _text_replace_op("real-text", "1", "same", "changed")
    events: list = []
    receipts: list[WriteReceipt] = []
    applied_ids: set[str] = set()
    adjudications: list = []
    after = replay_uk_ops(
        before,
        [noop, real],
        mutation_events_out=events,
        write_receipts_out=receipts,
        applied_op_ids_out=applied_ids,
        adjudications_out=adjudications,
        allow_oracle_alignment=False,
    )
    clean = replay_uk_ops(before, [real], allow_oracle_alignment=False)

    assert after is not before
    assert after == clean
    assert applied_ids == {"real-text"}
    assert [receipt.op_id for receipt in receipts] == ["real-text"]
    assert all(event.op_id == "real-text" for event in events)

    conserved = replay_uk_ops_conserved(
        before,
        [noop],
        emit_receipts=True,
        allow_oracle_alignment=False,
    )
    assert conserved.statute is before
    assert conserved.filter_result.accepted_items == ()
    assert [item.item.op_id for item in conserved.filter_result.rejected_items] == [
        "identical-replace"
    ]
    assert conserved.write_receipts == ()


def test_uk_empty_whole_act_repeal_is_a_conserved_noop() -> None:
    before = _statute()
    op = LegalOperation(
        op_id="empty-whole-repeal",
        sequence=1,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=(), special=FacetKind.WHOLE_ACT),
    )
    events: list = []
    receipts: list[WriteReceipt] = []
    snapshots: list[LegalOperation] = []
    applied_ids: set[str] = set()
    after = replay_uk_ops(
        before,
        [op],
        mutation_events_out=events,
        write_receipts_out=receipts,
        lo_ops_out=snapshots,
        applied_op_ids_out=applied_ids,
        allow_oracle_alignment=False,
    )
    assert after is before
    assert events == []
    assert receipts == []
    assert snapshots == []
    assert applied_ids == set()

    conserved = replay_uk_ops_conserved(
        before,
        [op],
        emit_receipts=True,
        allow_oracle_alignment=False,
    )
    assert conserved.statute is before
    assert conserved.filter_result.accepted_items == ()
    assert [item.item.op_id for item in conserved.filter_result.rejected_items] == [
        op.op_id
    ]
    assert conserved.write_receipts == ()


def test_direct_executor_empty_whole_act_repeal_is_exact_noop() -> None:
    """The low-level UK executor must conserve the same no-op contract as the seam."""
    before = _statute()
    empty = dc_replace(
        before,
        body=dc_replace(before.body, children=()),
        supplements=(),
    )
    op = LegalOperation(
        op_id="direct-empty-whole-repeal",
        sequence=1,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=(), special=FacetKind.WHOLE_ACT),
    )
    events: list = []
    receipts: list[WriteReceipt] = []
    executor = UKReplayExecutor(
        empty,
        mutation_events_out=events,
        write_receipts_out=receipts,
    )

    executor.apply_op(op)

    assert executor.statute is empty
    assert executor.statute == empty
    assert events == []
    assert receipts == []


def test_direct_executor_identical_replace_is_exact_noop() -> None:
    """Direct structural replay must retract an equal replacement event."""
    before = _statute(_section("1", "same"))
    op = LegalOperation(
        op_id="direct-identical-replace",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "1"),)),
        payload=_section("1", "same"),
    )
    events: list = []
    receipts: list[WriteReceipt] = []
    executor = UKReplayExecutor(
        before,
        mutation_events_out=events,
        write_receipts_out=receipts,
    )

    executor.apply_op(op)

    assert executor.statute is before
    assert executor.statute == before
    assert events == []
    assert receipts == []


def test_uk_schedule_snapshot_target_keeps_supplements_root() -> None:
    schedule = IRNode(
        kind=IRNodeKind.SCHEDULE,
        label="1",
        children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="Schedule text."),),
    )
    statute = _statute(supplements=(schedule,))
    snapshots: list[LegalOperation] = []
    executor = UKReplayExecutor(statute, lo_ops_out=snapshots)
    op = LegalOperation(
        op_id="uk-schedule-snapshot-root",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(("schedule", "1"), ("section", "1")),
            root="supplements",
        ),
    )

    executor._emit_top_section_snapshot(op)

    assert len(snapshots) == 1
    assert snapshots[0].target == LegalAddress(
        path=(("schedule", "1"),),
        root="supplements",
    )
