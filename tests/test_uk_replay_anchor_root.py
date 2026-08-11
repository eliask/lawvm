"""Production insertion-anchor root scoping regressions."""

from __future__ import annotations

from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation, OperationSource
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.uk_legislation.replay_executor import UKReplayExecutor
from lawvm.uk_legislation.witness_sidecars import _payload_with_rewrite_witness
from lawvm.uk_legislation.witnesses import (
    UKApplicabilityWitness,
    UKEffectWitness,
    UKInsertionAnchorWitness,
    UKLoweredOperationWitness,
    UKProvisionExtractionWitness,
    UKTargetExpansionWitness,
)


def _section(label: str, text: str, eid: str) -> IRNode:
    return IRNode(
        kind=IRNodeKind.SECTION,
        label=label,
        text=text,
        attrs={"eId": eid},
    )


def _insertion_with_body_only_anchor(
    payload: IRNode,
    target: LegalAddress,
) -> LegalOperation:
    witness = UKLoweredOperationWitness(
        op_id="schedule-anchor-root",
        sequence=1,
        action=StructuralAction.INSERT,
        target=target,
        payload=payload,
        source=OperationSource(
            statute_id="ukpga/2000/1",
            title="Test Act",
            effective="",
            raw_text="insert the new schedule section",
        ),
        effect_witness=UKEffectWitness(
            effect_id="effect-1",
            affected_provisions_raw="Sch. 1 s. 2",
            affecting_provisions_raw="s. 2",
            effect_type_raw="insert",
            comments_raw="",
            authority_layer="AFFECTING_ACT_TEXT",
            applicability=UKApplicabilityWitness(
                effective_date=None,
                in_force_dates=(),
                requires_applied=False,
                applied=True,
                effect_type_raw="insert",
            ),
        ),
        extraction_witness=UKProvisionExtractionWitness(
            effect_id="effect-1",
            authority_layer="AFFECTING_ACT_TEXT",
            extracted_tag=None,
            extracted_text="insert the new schedule section",
            extracted_source_present=True,
            metadata_fallback_used=False,
            extraction_failure_kind=None,
        ),
        target_expansion_witness=UKTargetExpansionWitness(
            original_ref="Sch. 1 s. 2",
            expanded_refs=("Sch. 1 s. 2",),
            expansion_source="explicit_source",
        ),
        text_rewrite_witness=None,
        insertion_anchor_witness=UKInsertionAnchorWitness(
            preceding_eid="section-0",
            anchor_source="test_body_only_anchor",
        ),
    )
    return LegalOperation(
        op_id=witness.op_id,
        sequence=witness.sequence,
        action=witness.action,
        target=target,
        payload=_payload_with_rewrite_witness(payload, witness),
        source=witness.source,
    )


def test_schedule_insert_anchor_cannot_cross_body_root() -> None:
    """A body-only anchor must not steal an explicitly schedule-rooted insert."""

    body = IRNode(
        kind=IRNodeKind.BODY,
        label="",
        children=(_section("0", "body anchor", "section-0"),),
    )
    schedule = IRNode(
        kind=IRNodeKind.SCHEDULE,
        label="1",
        attrs={"eId": "schedule-1"},
        children=(_section("1", "existing schedule section", "schedule-1-section-1"),),
    )
    before = IRStatute(
        statute_id="ukpga/2000/1",
        title="Test Act",
        body=body,
        supplements=(schedule,),
    )
    target = LegalAddress(
        path=(("schedule", "1"), ("section", "2")),
        root="supplements",
    )
    operation = _insertion_with_body_only_anchor(
        _section("2", "new schedule section", ""),
        target,
    )
    adjudications = []
    executor = UKReplayExecutor(before, adjudications_out=adjudications)

    applied = executor.seam_apply_op(operation)

    assert applied.applied is True
    assert tuple((node.label, node.text) for node in executor.statute.body.children) == (
        ("0", "body anchor"),
    )
    assert tuple(
        (node.label, node.text) for node in executor.statute.supplements[0].children
    ) == (
        ("1", "existing schedule section"),
        ("2", "new schedule section"),
    )
    mismatch = [
        item
        for item in adjudications
        if item.kind == "uk_replay_insertion_anchor_root_mismatch"
    ]
    assert len(mismatch) == 1
    assert mismatch[0].detail["reason_code"] == "insertion_anchor_root_mismatch"
    assert mismatch[0].detail["anchor_eid"] == "section-0"


def test_schedule_insert_parent_eid_fallback_cannot_cross_body_root() -> None:
    """A missing schedule parent must not fall back to a colliding body EID."""

    body = IRNode(
        kind=IRNodeKind.BODY,
        label="",
        children=(
            IRNode(
                kind=IRNodeKind.PARAGRAPH,
                label="1",
                text="body collision",
                attrs={"eId": "schedule-1-paragraph-1"},
            ),
        ),
    )
    schedule = IRNode(
        kind=IRNodeKind.SCHEDULE,
        label="1",
        attrs={"eId": "schedule-1"},
        children=(
            IRNode(kind=IRNodeKind.PARAGRAPH, label="3", text="schedule sibling"),
        ),
    )
    before = IRStatute(
        statute_id="ukpga/2000/2",
        title="Test Act",
        body=body,
        supplements=(schedule,),
    )
    target = LegalAddress(
        path=(
            ("schedule", "1"),
            ("paragraph", "1"),
            ("subparagraph", "2"),
        ),
        root="supplements",
    )
    operation = LegalOperation(
        op_id="schedule-parent-eid-root",
        sequence=1,
        action=StructuralAction.INSERT,
        target=target,
        payload=IRNode(
            kind=IRNodeKind.SUBPARAGRAPH,
            label="2",
            text="new schedule subparagraph",
        ),
        source=OperationSource(statute_id="ukpga/2000/3", title="Amending Act"),
    )
    executor = UKReplayExecutor(before, adjudications_out=[])

    applied = executor.seam_apply_op(operation)

    assert applied.applied is False
    assert executor.statute is before
    assert executor.statute.body.children[0].children == ()
    assert tuple(child.label for child in executor.statute.supplements[0].children) == ("3",)
    assert executor.adjudications_out
    assert any(
        item.kind == "uk_replay_schedule_paragraph_carrier_gap"
        for item in executor.adjudications_out
    )


def test_unknown_root_is_rejected_before_replay_lookup() -> None:
    """An unknown compartment cannot fall through to the colliding body EID."""

    before = IRStatute(
        statute_id="ukpga/2000/4",
        title="Test Act",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="body"),),
        ),
    )
    operation = LegalOperation(
        op_id="unknown-root-replay",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "1"),), root="annex"),
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="must not land"),
        source=OperationSource(statute_id="ukpga/2000/5", title="Amending Act"),
    )
    executor = UKReplayExecutor(before, adjudications_out=[])

    applied = executor.seam_apply_op(operation)

    assert applied.applied is False
    assert executor.statute is before
    assert executor.statute.body.children[0].text == "body"
    assert executor.adjudications_out
    assert executor.adjudications_out[0].kind == "uk_replay_malformed_target_address"
    assert executor.adjudications_out[0].detail["reason_code"] == (
        "root_unknown_for_uk_statute"
    )
