"""Qualification-only census for a UK structural crossheading insertion.

The source-owned ``INSERT before named target`` family is not a serving
whole-node operation profile.  These tests preserve the current production
evidence and bank the semantic checks a future exact insert account must own:
physical ordering, payload identity, and occupied-slot handling.
"""

from dataclasses import replace
import os
from pathlib import Path

from lxml import etree as ET
import pytest

from lawvm.corpus_store import resolve_farchive_path
from lawvm.core import tree_ops
from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation
from lawvm.core.operation_account_checker import (
    OperationAccountCheckCode,
    OperationAccountCheckStatus,
    OperationObservationCheckInput,
    check_operation_observations,
)
from lawvm.core.operation_closure import ClosureIssueCode, close_operation
from lawvm.core.operation_observation import capture_operation_observation
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.state_head import canonical_state_head
from lawvm.core.statute_tree_paths import diff_ir_statute_paths_identity_pruned
from lawvm.uk_legislation.effect_compiler import compile_effect_to_ir_ops
from lawvm.uk_legislation.effects import UKEffectRecord
from lawvm.uk_legislation.replay_executor import UKReplayExecutor
from lawvm.uk_legislation.source_context import evict_source_root_caches

_LEG_NS = "http://www.legislation.gov.uk/namespaces/legislation"
_CROSSHEADING_TEXT = "Sentences of detention passed during detention and training order"
_CROSSHEADING_RULE = "uk_effect_crossheading_structural_insert_before_target"
_CROSSHEADING_IDENTITY = "crossheading-before-section-253"


_UK_ARCHIVE = resolve_farchive_path("uk_legislation.farchive", explicit_env="LAWVM_UK_LEGISLATION_FARCHIVE_DB")[0]


def _crossheading_effect() -> tuple[UKEffectRecord, ET._Element]:
    extracted = ET.fromstring(
        f"""
        <P2 xmlns="{_LEG_NS}" id="paragraph-26-14">
          <Pnumber>26</Pnumber>
          <Text>Immediately before section 253 insert—
          “{_CROSSHEADING_TEXT}”.</Text>
        </P2>
        """
    )
    effect = UKEffectRecord(
        effect_id="uk-structural-crossheading-qualification",
        effect_type="inserted",
        applied=True,
        requires_applied=True,
        modified="2021-04-30",
        affected_uri="/id/ukpga/2020/17",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="2020",
        affected_number="17",
        affected_provisions="s. 253 cross-heading",
        affecting_uri="/id/ukpga/2021/11",
        affecting_class="UnitedKingdomPublicGeneralAct",
        affecting_year="2021",
        affecting_number="11",
        affecting_provisions="Sch. 13 para. 26(14)",
        affecting_title="Test Act",
        in_force_dates=[{"date": "2021-04-30", "prospective": "false"}],
    )
    return effect, extracted


def _operation() -> LegalOperation:
    effect, extracted = _crossheading_effect()
    lowering_rejections: list[dict[str, object]] = []
    operations = compile_effect_to_ir_ops(
        effect,
        extracted,
        sequence=0,
        lowering_rejections_out=lowering_rejections,
    )
    assert len(operations) == 1
    assert not [row for row in lowering_rejections if row.get("blocking")]
    operation = operations[0]
    assert operation.payload is not None
    assert operation.payload.kind is IRNodeKind.CROSSHEADING
    assert operation.payload.text == _CROSSHEADING_TEXT
    assert operation.payload.attrs["source_rule_id"] == _CROSSHEADING_RULE
    assert operation.payload.attrs["placement_mode"] == "before_named_target"
    assert operation.payload.attrs["identity_key"] == _CROSSHEADING_IDENTITY
    return operation


def _base_statute(*, occupied: bool = False) -> IRStatute:
    preceding = (
        (
            IRNode(
                kind=IRNodeKind.CROSSHEADING,
                text="An existing neighbouring crossheading",
            ),
        )
        if occupied
        else ()
    )
    chapter = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="2",
        children=preceding
        + (
            IRNode(kind=IRNodeKind.SECTION, label="253", text="section 253 body"),
            IRNode(kind=IRNodeKind.SECTION, label="254", text="section 254 body"),
        ),
    )
    part = IRNode(kind=IRNodeKind.PART, label="10", children=(chapter,))
    return IRStatute(
        statute_id="ukpga/2020/17",
        title="Sentencing Act",
        body=IRNode(kind=IRNodeKind.BODY, children=(part,)),
        supplements=(),
    )


def test_structural_crossheading_insert_production_observation_remains_unchecked() -> None:
    operation = _operation()
    closure = close_operation(operation)
    closure_codes = {residual.code for residual in closure.residuals}
    assert closure.is_blocked()
    assert ClosureIssueCode.SOURCE_ANCHOR_MISSING in closure_codes
    assert ClosureIssueCode.IDENTITY_UNRESOLVED in closure_codes

    receipts = []
    adjudications = []
    before = _base_statute()
    executor = UKReplayExecutor(
        before,
        adjudications_out=adjudications,
        write_receipts_out=receipts,
    )
    applied = executor.seam_apply_op(operation)
    after = executor.statute
    capture = applied.operation_observation

    assert applied.applied
    assert capture is not None
    assert capture.check.status is OperationAccountCheckStatus.UNCHECKABLE
    residual_codes = {residual.code for residual in capture.check.residuals}
    assert OperationAccountCheckCode.IDENTITY_UNRESOLVED in residual_codes
    assert OperationAccountCheckCode.OUTCOME_RESIDUAL in residual_codes
    assert OperationAccountCheckCode.RECEIPT_REQUIRED in residual_codes
    assert len(receipts) == 1
    assert receipts[0].op_id == operation.op_id
    assert receipts[0].bound_target_path == receipts[0].landed_primary_path
    anchor_path = (("lawvm_root", "body"), ("section", "253"))
    assert receipts[0].bound_target_path == anchor_path
    chapter_path = (("lawvm_root", "body"), ("part", "10"), ("chapter", "2"))
    assert receipts[0].created_paths == (chapter_path,)
    assert capture.snapshot.observed_paths == (chapter_path,)
    assert receipts[0].pre_hashes == receipts[0].post_hashes
    receipt_capture = capture_operation_observation(
        operation,
        before,
        after,
        receipt=receipts[0],
    )
    assert receipt_capture.check.status is OperationAccountCheckStatus.UNCHECKABLE
    assert receipt_capture.snapshot.audit_status == "clean"
    assert {residual.code for residual in receipt_capture.check.residuals} == {
        OperationAccountCheckCode.IDENTITY_UNRESOLVED,
    }

    anchor_only_receipt = replace(receipts[0], created_paths=(anchor_path,))
    anchor_only_capture = capture_operation_observation(
        operation,
        before,
        after,
        receipt=anchor_only_receipt,
    )
    assert anchor_only_capture.snapshot.observed_paths == (chapter_path,)
    assert anchor_only_capture.check.status is OperationAccountCheckStatus.UNCHECKABLE
    assert OperationAccountCheckCode.AUDIT_VIOLATION in {
        residual.code for residual in anchor_only_capture.check.residuals
    }
    resolved_rows = [
        row
        for row in adjudications
        if row.kind == "uk_replay_crossheading_structural_insert_resolved"
    ]
    assert len(resolved_rows) == 1
    assert resolved_rows[0].blocking is False

    parent = tree_ops.resolve(
        after.body,
        (("part", "10"), ("chapter", "2")),
    )
    assert parent is not None
    assert [child.kind for child in parent.children[:2]] == [
        IRNodeKind.CROSSHEADING,
        IRNodeKind.SECTION,
    ]
    assert parent.children[0].text == _CROSSHEADING_TEXT
    assert parent.children[1:] == before.body.children[0].children[0].children
    assert canonical_state_head(before) != canonical_state_head(after)


def test_structural_crossheading_insert_payload_substitution_lacks_landed_node_join() -> None:
    operation = _operation()
    assert operation.payload is not None
    substituted_payload = replace(
        operation.payload,
        text="Different crossheading payload",
        attrs={
            **operation.payload.attrs,
            "identity_key": "crossheading-before-section-254",
        },
    )
    substituted = replace(operation, payload=substituted_payload)
    assert substituted.op_id == operation.op_id
    assert substituted.target == operation.target
    assert substituted.source == operation.source
    assert substituted.payload is not operation.payload

    executor = UKReplayExecutor(_base_statute(), write_receipts_out=[])
    applied = executor.seam_apply_op(operation)
    capture = applied.operation_observation
    assert capture is not None
    check = check_operation_observations(
        OperationObservationCheckInput(
            operation=substituted,
            observation=capture.snapshot,
        )
    )
    # The operation identity does commit the payload, but the incumbent
    # observation seam has no expected-original account/root or landed-node
    # semantic comparison to turn that commitment into a payload mismatch.
    assert check.status is OperationAccountCheckStatus.UNCHECKABLE
    assert OperationAccountCheckCode.IDENTITY_UNRESOLVED in {
        residual.code for residual in check.residuals
    }
    original_codes = {residual.code for residual in capture.check.residuals}
    substituted_codes = {residual.code for residual in check.residuals}
    assert substituted_codes == original_codes
    assert capture.check.effect_id != check.effect_id
    assert capture.check.expected_account_root is not None
    assert check.expected_account_root is not None
    assert capture.check.expected_account_root != check.expected_account_root


def test_structural_crossheading_insert_occupied_slot_blocks_without_overwrite() -> None:
    operation = _operation()
    adjudications = []
    executor = UKReplayExecutor(
        _base_statute(occupied=True),
        adjudications_out=adjudications,
    )
    applied = executor.seam_apply_op(operation)
    assert not applied.applied
    blocking = [row for row in adjudications if row.blocking]
    assert len(blocking) == 1
    assert blocking[0].kind == "uk_replay_crossheading_structural_insert_conflict"
    parent = tree_ops.resolve(
        executor.statute.body,
        (("part", "10"), ("chapter", "2")),
    )
    assert parent is not None
    assert [child.kind for child in parent.children] == [
        IRNodeKind.CROSSHEADING,
        IRNodeKind.SECTION,
        IRNodeKind.SECTION,
    ]
    assert parent.children[0].text == "An existing neighbouring crossheading"


def test_structural_crossheading_insert_after_target_is_banked_as_ordering_falsifier() -> None:
    operation = _operation()
    before = _base_statute()
    target_path = (("part", "10"), ("chapter", "2"), ("section", "253"))
    parent_path = target_path[:-1]
    parent = tree_ops.resolve(before.body, parent_path)
    assert parent is not None
    target_index = next(
        index
        for index, child in enumerate(parent.children)
        if child.kind is IRNodeKind.SECTION and child.label == "253"
    )
    inserted = IRNode(
        kind=IRNodeKind.CROSSHEADING,
        text=_CROSSHEADING_TEXT,
        attrs=dict(operation.payload.attrs) if operation.payload is not None else {},
    )
    wrong_parent = replace(
        parent,
        children=parent.children[: target_index + 1]
        + (inserted,)
        + parent.children[target_index + 1 :],
    )
    wrong_body = tree_ops.replace_at(before.body, parent_path, wrong_parent)
    after = replace(before, body=wrong_body)
    # The generic observation surface sees a valid parent child-list write;
    # it has no physical predecessor/successor or exact insertion index.
    changed_paths = diff_ir_statute_paths_identity_pruned(before, after)
    assert changed_paths == (
        (("lawvm_root", "body"), ("part", "10"), ("chapter", "2")),
    )
    assert canonical_state_head(before) != canonical_state_head(after)
    assert operation.payload is not None
    assert inserted.text == operation.payload.text
    assert target_index == 0
    assert wrong_parent.children[0].label == "253"
    assert wrong_parent.children[1].kind is IRNodeKind.CROSSHEADING

    wrong_capture = capture_operation_observation(operation, before, after)
    assert wrong_capture.snapshot.observed_paths == changed_paths
    assert wrong_capture.check.status is OperationAccountCheckStatus.UNCHECKABLE
    assert OperationAccountCheckCode.IDENTITY_UNRESOLVED in {
        residual.code for residual in wrong_capture.check.residuals
    }
    correct_executor = UKReplayExecutor(_base_statute())
    correct_applied = correct_executor.seam_apply_op(operation)
    correct_capture = correct_applied.operation_observation
    assert correct_capture is not None
    # Both the correct and wrong insertion locations collapse to the same
    # parent child-list footprint, so the incumbent checker has no ordering
    # witness to distinguish them.
    assert correct_capture.snapshot.observed_paths == wrong_capture.snapshot.observed_paths


def _uk_archive_path() -> Path | None:
    candidates: list[Path] = []
    explicit = os.environ.get("LAWVM_UK_LEGISLATION_FARCHIVE_DB")
    if explicit:
        candidates.append(Path(explicit))
    candidates.append(
        _UK_ARCHIVE
    )
    return next((candidate for candidate in candidates if candidate.exists()), None)


@pytest.mark.slow
def test_real_structural_crossheading_occurrence_records_current_stop_evidence() -> None:
    archive_path = _uk_archive_path()
    if archive_path is None:
        pytest.skip("UK farchive unavailable")
    from farchive import Farchive

    from lawvm.uk_legislation.effect_source_selection import select_source_for_effect
    from lawvm.uk_legislation.effects import load_effects_for_statute_from_archive
    from lawvm.uk_legislation.uk_grafter import parse_uk_statute_ir_bytes

    effect_id = "key-2f5ebb04d2b4b50540c4634a81d5d529"
    with Farchive(archive_path, readonly=True) as archive:
        effect = next(
            effect
            for effect in load_effects_for_statute_from_archive("ukpga/2020/17", archive)
            if effect.effect_id == effect_id
        )
        selection = select_source_for_effect(
            effect=effect,
            archive=archive,
            applicability_mode="effective_date_plus_feed_applied",
            extraction_cache={},
            enacted_extraction_cache={},
            effect_diagnostics_out=[],
        )
        try:
            lowering_rejections: list[dict[str, object]] = []
            operations = compile_effect_to_ir_ops(
                effect,
                selection.extracted_el,
                source_root=selection.source_context.root,
                lowering_rejections_out=lowering_rejections,
                allow_payload_identity_synthesis=False,
            )
            assert len(operations) == 1
            operation = operations[0]
            assert operation.target == LegalAddress(path=(("section", "253"),))
            assert operation.payload is not None
            assert operation.payload.kind is IRNodeKind.CROSSHEADING
            assert operation.payload.text == _CROSSHEADING_TEXT
            assert operation.payload.attrs["source_rule_id"] == _CROSSHEADING_RULE
            assert operation.payload.attrs["placement_mode"] == "before_named_target"
            assert operation.payload.attrs["identity_key"] == _CROSSHEADING_IDENTITY
            assert operation.source is not None
            assert operation.source.statute_id == "ukpga/2021/11"
            assert operation.source.effective == "2021-04-30"
            assert operation.source.source_anchor is None
            assert not [row for row in lowering_rejections if row.get("blocking")]

            closure = close_operation(operation)
            assert closure.is_blocked()
            closure_codes = {residual.code for residual in closure.residuals}
            assert ClosureIssueCode.SOURCE_ANCHOR_MISSING in closure_codes
            assert ClosureIssueCode.IDENTITY_UNRESOLVED in closure_codes

            url = "https://www.legislation.gov.uk/ukpga/2020/17/enacted/data.xml"
            payload = archive.get(url)
            assert payload is not None
            base = parse_uk_statute_ir_bytes(
                payload,
                statute_id="ukpga/2020/17",
                version_label="enacted",
                source_path=url,
            )
            receipts = []
            snapshots = []
            adjudications = []
            executor = UKReplayExecutor(
                base,
                lo_ops_out=snapshots,
                adjudications_out=adjudications,
                write_receipts_out=receipts,
            )
            before = executor.statute
            applied = executor.seam_apply_op(operation)
            after = executor.statute
            capture = applied.operation_observation
            assert applied.applied
            assert before != after
            assert capture is not None
            assert capture.check.status is OperationAccountCheckStatus.UNCHECKABLE
            residual_codes = {residual.code for residual in capture.check.residuals}
            assert OperationAccountCheckCode.IDENTITY_UNRESOLVED in residual_codes
            assert OperationAccountCheckCode.OUTCOME_RESIDUAL in residual_codes
            assert OperationAccountCheckCode.RECEIPT_REQUIRED in residual_codes
            assert len(receipts) == 1
            assert receipts[0].op_id == operation.op_id
            assert receipts[0].bound_target_path == receipts[0].landed_primary_path
            assert receipts[0].bound_target_path[-1] == ("section", "253")
            chapter_path = (("lawvm_root", "body"), ("part", "PART 10"), ("chapter", "CHAPTER 2"))
            assert receipts[0].created_paths == (chapter_path,)
            assert capture.snapshot.observed_paths == (chapter_path,)
            assert receipts[0].pre_hashes == receipts[0].post_hashes
            receipt_capture = capture_operation_observation(
                operation,
                before,
                after,
                receipt=receipts[0],
            )
            assert receipt_capture.check.status is OperationAccountCheckStatus.UNCHECKABLE
            assert receipt_capture.snapshot.audit_status == "clean"
            assert {residual.code for residual in receipt_capture.check.residuals} == {
                OperationAccountCheckCode.IDENTITY_UNRESOLVED,
            }
            assert len(snapshots) == 1
            assert capture.snapshot.before_state_head == canonical_state_head(before)
            assert capture.snapshot.after_state_head == canonical_state_head(after)
            assert capture.snapshot.before_state_head != capture.snapshot.after_state_head
            assert any(
                row.kind == "uk_replay_crossheading_structural_insert_resolved"
                and row.blocking is False
                for row in adjudications
            )
        finally:
            evict_source_root_caches(selection.source_context.root)
