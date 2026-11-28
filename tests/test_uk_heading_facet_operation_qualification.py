"""Qualification-only census for one UK heading-facet TEXT_ALL operation.

The family remains outside the serving whole-node operation/checker profile.
These tests bank the real operation's current closure, receipt, and observation
stop evidence plus the two semantic falsifiers that a future facet owner must
reject: body-widening and payload substitution.
"""

from dataclasses import replace
import os
from pathlib import Path

import pytest

from lawvm.corpus_store import resolve_farchive_path
from lawvm.core import tree_ops
from lawvm.core.apply_seam import (
    IR_STATUTE_PATH_METRIC,
    ApplyProfile,
    MaterializeResult,
    apply_op,
)
from lawvm.core.ir import (
    IRNode,
    IRStatute,
    LegalAddress,
    LegalOperation,
    OperationSource,
    TextPatchKindEnum,
    TextPatchSpec,
    TextSelector,
)
from lawvm.core.operation_account_checker import (
    OperationAccountCheckCode,
    OperationAccountCheckStatus,
    OperationObservationCheckInput,
    check_operation_observations,
)
from lawvm.core.operation_closure import ClosureIssueCode, close_operation
from lawvm.core.semantic_types import FacetKind, IRNodeKind, StructuralAction
from lawvm.core.state_head import canonical_state_head
from lawvm.uk_legislation.replay_executor import UKReplayExecutor
from lawvm.uk_legislation.source_context import evict_source_root_caches


_UK_ARCHIVE = resolve_farchive_path("uk_legislation.farchive", explicit_env="LAWVM_UK_LEGISLATION_FARCHIVE_DB")[0]

def _heading_operation(*, replacement: str = "Administrative reduction in rank or rate") -> LegalOperation:
    return LegalOperation(
        op_id="uk-heading-facet-qualification",
        sequence=19,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(
            path=(("section", "332"),),
            special=FacetKind.HEADING,
        ),
        payload=None,
        source=OperationSource(
            statute_id="ukpga/2011/18",
            effective="2012-04-02",
            raw_text='For the heading to that section, substitute "Administrative reduction in rank or rate".',
        ),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="TEXT_ALL", occurrence=0),
            replacement=replacement,
        ),
    )


def _base_statute() -> IRStatute:
    return IRStatute(
        statute_id="ukpga/2006/52",
        title="Armed Forces Act 2006",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="332",
                    children=(
                        IRNode(kind=IRNodeKind.HEADING, text="Old heading"),
                        IRNode(
                            kind=IRNodeKind.P,
                            label="1",
                            text="Body wording remains unchanged.",
                        ),
                    ),
                ),
            ),
        ),
    )


def test_heading_facet_closure_and_production_observation_remain_blocked() -> None:
    operation = _heading_operation()
    closure = close_operation(operation)
    closure_codes = {residual.code for residual in closure.residuals}
    assert closure.is_blocked()
    assert ClosureIssueCode.FACET_REPLAY_UNSUPPORTED in closure_codes
    assert ClosureIssueCode.SOURCE_ANCHOR_MISSING in closure_codes
    assert ClosureIssueCode.IDENTITY_UNRESOLVED in closure_codes

    receipts = []
    adjudications = []
    executor = UKReplayExecutor(
        _base_statute(),
        adjudications_out=adjudications,
        write_receipts_out=receipts,
    )
    applied = executor.seam_apply_op(operation)
    capture = applied.operation_observation

    assert applied.applied
    assert capture is not None
    assert capture.check.status is OperationAccountCheckStatus.UNSUPPORTED
    residual_codes = {residual.code for residual in capture.check.residuals}
    assert OperationAccountCheckCode.ACTION_UNSUPPORTED in residual_codes
    assert OperationAccountCheckCode.TARGET_FACET_UNSUPPORTED in residual_codes
    assert OperationAccountCheckCode.IDENTITY_UNRESOLVED in residual_codes
    assert len(receipts) == 1
    assert receipts[0].bound_target_path == receipts[0].landed_primary_path
    assert receipts[0].bound_target_path[-1] == ("section", "332")
    section = tree_ops.resolve(executor.statute.body, (("section", "332"),))
    assert section is not None
    assert section.children[0].text == "Administrative reduction in rank or rate"
    assert section.children[1].text == "Body wording remains unchanged."


def test_facet_body_widening_is_banked_as_an_unadmitted_falsifier() -> None:
    operation = _heading_operation()
    before = _base_statute()
    widened_heading = IRNode(
        kind=IRNodeKind.HEADING,
        text="Administrative reduction in rank or rate",
    )
    widened_body = IRNode(
        kind=IRNodeKind.P,
        label="1",
        text="Unrelated body mutation must never be admitted by a facet owner.",
    )

    def materialize(state: IRStatute, _op: LegalOperation) -> MaterializeResult[IRStatute]:
        section_path = tree_ops.find(state.body, "section", "332")
        assert section_path is not None
        heading_path = section_path + (("heading", ""),)
        body_path = section_path + (("p", "1"),)
        body = tree_ops.replace_at(state.body, heading_path, widened_heading)
        body = tree_ops.replace_at(body, body_path, widened_body)
        return MaterializeResult(new_state=replace(state, body=body))

    applied = apply_op(
        before,
        operation,
        provenance=operation.source,
        profile=ApplyProfile(
            jurisdiction="uk-heading-facet-qualification",
            materializer=materialize,
            region_metric=IR_STATUTE_PATH_METRIC,
            boundary_mode="off",
            emit_receipts=True,
        ),
    )
    capture = applied.operation_observation
    assert capture is not None
    assert capture.check.status is OperationAccountCheckStatus.UNSUPPORTED
    assert OperationAccountCheckCode.TARGET_FACET_UNSUPPORTED in {
        residual.code for residual in capture.check.residuals
    }
    changed_paths = capture.snapshot.observed_paths
    assert any(path[-1] == ("heading", "") for path in changed_paths)
    assert any(path[-1] == ("p", "1") for path in changed_paths)


def test_facet_payload_substitution_stays_unchecked_under_the_current_profile() -> None:
    operation = _heading_operation()
    assert operation.text_patch is not None
    substituted = replace(
        operation,
        text_patch=replace(
            operation.text_patch,
            replacement="Different heading payload",
        ),
    )
    assert substituted.op_id == operation.op_id
    assert substituted.target == operation.target
    assert substituted.text_patch is not None
    assert substituted.text_patch.replacement != operation.text_patch.replacement

    receipts = []
    executor = UKReplayExecutor(
        _base_statute(),
        write_receipts_out=receipts,
    )
    applied = executor.seam_apply_op(operation)
    capture = applied.operation_observation
    assert capture is not None
    check = check_operation_observations(
        OperationObservationCheckInput(
            operation=substituted,
            observation=capture.snapshot,
        )
    )
    assert check.status is OperationAccountCheckStatus.UNSUPPORTED
    assert OperationAccountCheckCode.TARGET_FACET_UNSUPPORTED in {
        residual.code for residual in check.residuals
    }


def _uk_archive_path() -> Path | None:
    candidates = []
    explicit = os.environ.get("LAWVM_UK_LEGISLATION_FARCHIVE_DB")
    if explicit:
        candidates.append(Path(explicit))
    candidates.append(
        _UK_ARCHIVE
    )
    return next((candidate for candidate in candidates if candidate.exists()), None)


@pytest.mark.slow
def test_real_heading_facet_occurrence_records_the_current_stop_evidence() -> None:
    archive_path = _uk_archive_path()
    if archive_path is None:
        pytest.skip("UK farchive unavailable")
    from farchive import Farchive

    from lawvm.uk_legislation.effect_compiler import compile_effect_to_ir_ops
    from lawvm.uk_legislation.effect_source_selection import select_source_for_effect
    from lawvm.uk_legislation.effects import load_effects_for_statute_from_archive
    from lawvm.uk_legislation.uk_grafter import parse_uk_statute_ir_bytes

    effect_id = "key-7bea8f382e147b299a208912598794f8"
    with Farchive(archive_path, readonly=True) as archive:
        effect = next(
            effect
            for effect in load_effects_for_statute_from_archive("ukpga/2006/52", archive)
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
            assert operation.target == LegalAddress(
                path=(("section", "332"),),
                special=FacetKind.HEADING,
            )
            assert operation.text_patch is not None
            assert operation.text_patch.selector.match_text == "TEXT_ALL"
            assert operation.text_patch.replacement == (
                "Administrative reduction in rank or rate"
            )
            assert operation.source is not None
            assert operation.source.statute_id == "ukpga/2011/18"
            assert operation.source.effective == "2012-04-02"
            assert operation.source.source_anchor is None
            assert not [row for row in lowering_rejections if row.get("blocking")]

            closure = close_operation(operation)
            assert closure.is_blocked()
            assert ClosureIssueCode.FACET_REPLAY_UNSUPPORTED in {
                residual.code for residual in closure.residuals
            }
            assert ClosureIssueCode.SOURCE_ANCHOR_MISSING in {
                residual.code for residual in closure.residuals
            }
            assert ClosureIssueCode.IDENTITY_UNRESOLVED in {
                residual.code for residual in closure.residuals
            }

            url = "https://www.legislation.gov.uk/ukpga/2006/52/enacted/data.xml"
            payload = archive.get(url)
            assert payload is not None
            base = parse_uk_statute_ir_bytes(
                payload,
                statute_id="ukpga/2006/52",
                version_label="enacted",
                source_path=url,
            )
            receipts = []
            snapshots = []
            executor = UKReplayExecutor(
                base,
                lo_ops_out=snapshots,
                write_receipts_out=receipts,
            )
            before = executor.statute
            applied = executor.seam_apply_op(operation)
            after = executor.statute
            capture = applied.operation_observation
            assert applied.applied
            assert before != after
            assert capture is not None
            assert capture.check.status is OperationAccountCheckStatus.UNSUPPORTED
            residual_codes = {residual.code for residual in capture.check.residuals}
            assert OperationAccountCheckCode.ACTION_UNSUPPORTED in residual_codes
            assert OperationAccountCheckCode.TARGET_FACET_UNSUPPORTED in residual_codes
            assert OperationAccountCheckCode.IDENTITY_UNRESOLVED in residual_codes
            assert len(receipts) == 1
            assert receipts[0].op_id == operation.op_id
            assert receipts[0].bound_target_path == receipts[0].landed_primary_path
            assert receipts[0].bound_target_path[-1] == ("section", "332")
            assert len(snapshots) == 1
            assert capture.snapshot.before_state_head == canonical_state_head(before)
            assert capture.snapshot.after_state_head == canonical_state_head(after)
            assert capture.snapshot.before_state_head != capture.snapshot.after_state_head
        finally:
            evict_source_root_caches(selection.source_context.root)
