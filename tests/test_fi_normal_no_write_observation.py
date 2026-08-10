from __future__ import annotations

import pytest

from lawvm.core.ir import LegalAddress, LegalOperation, OperationSource
from lawvm.core.provenance import SourceAnchor
from lawvm.core.semantic_types import StructuralAction
from lawvm.finland.fi_fi_attribution import (
    FI_IDEMPOTENT_REPEAT_RULE_ID,
    build_fi_fi_replay_evidence,
)
from lawvm.finland.johtolause import extract_law_level_text_patch_los
from lawvm.finland.no_write_observation import FiNormalNoWriteObservation


_ROOT = "sha256:" + "a" * 64
_TARGET = (("section", "3"), ("subsection", "2"))


def test_normal_no_write_projection_is_strict_and_round_trips() -> None:
    observation = FiNormalNoWriteObservation(
        operation_id="repeal-2",
        source_statute="1985/694",
        target_path=_TARGET,
        before_state_root=_ROOT,
        after_state_root=_ROOT,
        prior_repeal_operation_ids=("repeal-1",),
        source_anchor_present=True,
    )
    assert observation.repeat_proven
    assert FiNormalNoWriteObservation.from_observation(
        observation.to_observation()
    ) == observation
    with pytest.raises(ValueError, match="preserve the state root"):
        FiNormalNoWriteObservation(
            operation_id="repeal-2",
            source_statute="1985/694",
            target_path=_TARGET,
            before_state_root=_ROOT,
            after_state_root="sha256:" + "b" * 64,
        )
    projection = observation.to_observation()
    projection["replay_authorized"] = True
    with pytest.raises(ValueError, match="cannot authorize replay"):
        FiNormalNoWriteObservation.from_observation(projection)
    projection = observation.to_observation()
    projection["rule_id"] = "wrong-rule"
    with pytest.raises(ValueError, match="unexpected normal no-write observation rule"):
        FiNormalNoWriteObservation.from_observation(projection)


def test_normal_no_write_repeat_promotes_only_after_operation_join() -> None:
    operation = LegalOperation(
        op_id="repeal-2",
        sequence=2,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=_TARGET),
        source=OperationSource(
            statute_id="1985/694",
            source_anchor=SourceAnchor(
                source_artifact_id="1985/694",
                byte_offset=0,
                byte_len=1,
                quote_hash="sha256:" + "c" * 64,
            ),
        ),
    )
    observation = FiNormalNoWriteObservation(
        operation_id="repeal-2",
        source_statute="1985/694",
        target_path=_TARGET,
        before_state_root=_ROOT,
        after_state_root=_ROOT,
        prior_repeal_operation_ids=("repeal-1",),
        source_anchor_present=True,
    )
    evidence = build_fi_fi_replay_evidence(
        (operation,),
        (),
        normal_no_write_observations=(observation,),
    )
    assert len(evidence.idempotent_repeat_proofs) == 1
    proof = evidence.idempotent_repeat_proofs[0]
    assert proof.rule_id == FI_IDEMPOTENT_REPEAT_RULE_ID
    assert proof.repeat_operation_id == "repeal-2"
    assert proof.target_path == _TARGET


def test_normal_no_write_repeat_rejects_non_repeal_or_mismatched_target() -> None:
    operation = LegalOperation(
        op_id="replace-2",
        sequence=2,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=_TARGET),
        source=OperationSource(statute_id="1985/694"),
    )
    observation = FiNormalNoWriteObservation(
        operation_id="replace-2",
        source_statute="1985/694",
        target_path=_TARGET,
        before_state_root=_ROOT,
        after_state_root=_ROOT,
        prior_repeal_operation_ids=("repeal-1",),
    )
    with pytest.raises(ValueError, match="not joined to a repeal"):
        build_fi_fi_replay_evidence(
            (operation,), (), normal_no_write_observations=(observation,)
        )


def test_law_level_patch_source_anchor_is_carried_to_typed_operation() -> None:
    anchor = SourceAnchor(
        source_artifact_id="2025/572",
        byte_offset=4,
        byte_len=20,
        quote_hash="sha256:" + "d" * 64,
    )
    [operation] = extract_law_level_text_patch_los(
        'sana "vanha" korvataan sanalla "uusi"',
        amendment_id="2025/572",
        source_anchor=anchor,
    )
    assert operation.source is not None
    assert operation.source.source_anchor == anchor
