from __future__ import annotations

from typing import Any, cast

import pytest

from lawvm.finland.uncovered_recovery_state import (
    FI_RECOVERY_UNCOVERED_BODY_RULE_ID,
    UncoveredCandidateAudit,
)
from lawvm.finland.apply_resolved_op import (
    FI_APPLY_RESOLVED_OP_RULE_ID,
    ApplyResolvedOpAudit,
)
from lawvm.finland.effect_terminal_account import (
    FiSvEffectTerminalStatus,
    FiSvEffectTerminal,
)
from lawvm.finland.apply_supplemental_recovery import ApplySupplementalRecoveryResult
from lawvm.finland.replay_evidence_projection import (
    ReplayEvidenceProjectionRequest,
    ReplayEvidenceProjectionResult,
    project_replay_evidence,
)


def test_replay_evidence_projection_result_is_keyword_only_and_slotted() -> None:
    result = ReplayEvidenceProjectionResult(
        mutation_invariant_reports=(),
        apply_mutation_boundary_violations=(),
    )

    assert not hasattr(result, "__dict__")
    assert not hasattr(type(result), "__match_args__")
    with pytest.raises(TypeError):
        cast(Any, ReplayEvidenceProjectionResult)((), ())


def test_supplemental_recovery_result_is_keyword_only_and_slotted() -> None:
    result = ApplySupplementalRecoveryResult(
        state=cast(Any, object()),
        executed_restructure_plan_ids=frozenset(),
    )

    assert not hasattr(result, "__dict__")
    assert not hasattr(type(result), "__match_args__")
    with pytest.raises(TypeError):
        cast(Any, ApplySupplementalRecoveryResult)(cast(Any, object()), frozenset())


def test_uncovered_candidate_audit_projects_to_replay_meta() -> None:
    observation = UncoveredCandidateAudit(
        section="7",
        chapter="3",
        part="",
        disposition="INSERT",
        reason="uncovered_body_section",
        op_id="uncovered_insert_7",
    ).to_observation(source_statute="1996/1261")
    replay_meta: dict[str, object] = {}

    project_replay_evidence(
        ReplayEvidenceProjectionRequest(
            parent_id="1996/1261",
            replay_findings=[],
            source_pathologies=[],
            elaboration_observations=[cast(dict[str, object], observation)],
            sparse_slot_bindings=[],
            sparse_leftovers=[],
            regex_recognition_coverages=[],
            commencement_expiry_overrides=[],
            write_audits=[],
            mutation_events=[],
            restructure_plans=[],
            source_pathologies_out=[],
            replay_meta_out=replay_meta,
            strict_profile=None,
            replay_print=lambda _message: None,
        )
    )

    assert replay_meta["uncovered_body_candidate_audits"] == [
        {
            "source_statute": "1996/1261",
            "rule_id": FI_RECOVERY_UNCOVERED_BODY_RULE_ID,
            "target_section": "7",
            "target_chapter": "3",
            "target_part": "",
            "disposition": "INSERT",
            "reason": "uncovered_body_section",
            "op_id": "uncovered_insert_7",
        }
    ]


def test_apply_resolved_op_audit_projects_to_replay_meta() -> None:
    observation = ApplyResolvedOpAudit(
        source_statute="12/2015",
        source_effective="",
        source_expires="",
        op_id="replace_1",
        action_type="REPLACE",
        description="replace section 1",
        target_unit_kind="section",
        target_norm="1",
        target_chapter="",
        target_part="",
        target_paragraph="",
        target_item="",
        target_special="",
        disposition="APPLIED",
    ).to_observation()
    replay_meta: dict[str, object] = {}

    project_replay_evidence(
        ReplayEvidenceProjectionRequest(
            parent_id="100/2010",
            replay_findings=[],
            source_pathologies=[],
            elaboration_observations=[cast(dict[str, object], observation)],
            sparse_slot_bindings=[],
            sparse_leftovers=[],
            regex_recognition_coverages=[],
            commencement_expiry_overrides=[],
            write_audits=[],
            mutation_events=[],
            restructure_plans=[],
            source_pathologies_out=[],
            replay_meta_out=replay_meta,
            strict_profile=None,
            replay_print=lambda _message: None,
        )
    )

    assert replay_meta["apply_resolved_op_audits"] == [
        {
            "source_statute": "12/2015",
            "rule_id": FI_APPLY_RESOLVED_OP_RULE_ID,
            "source_effective": "",
            "source_expires": "",
            "op_id": "replace_1",
            "action_type": "REPLACE",
            "description": "replace section 1",
            "target_unit_kind": "section",
            "target_norm": "1",
            "target_chapter": "",
            "target_part": "",
            "target_paragraph": "",
            "target_item": "",
            "target_special": "",
            "disposition": "APPLIED",
        }
    ]


def test_sv_effect_terminal_observation_remains_in_elaboration_account() -> None:
    observation = FiSvEffectTerminal(
        source_statute="12/2015",
        op_id="repeal_1",
        action_type="repeal",
        target_norm="1",
        disposition="APPLIED",
        status=FiSvEffectTerminalStatus.APPLIED_PAYLOAD_FREE,
        payload_mode="payload_free",
        reason="typed payload-free repeal",
    ).to_observation()
    replay_meta: dict[str, object] = {}

    project_replay_evidence(
        ReplayEvidenceProjectionRequest(
            parent_id="100/2010",
            replay_findings=[],
            source_pathologies=[],
            elaboration_observations=[cast(dict[str, object], observation)],
            sparse_slot_bindings=[],
            sparse_leftovers=[],
            regex_recognition_coverages=[],
            commencement_expiry_overrides=[],
            write_audits=[],
            mutation_events=[],
            restructure_plans=[],
            source_pathologies_out=[],
            replay_meta_out=replay_meta,
            strict_profile=None,
            replay_print=lambda _message: None,
        )
    )

    rows = replay_meta["elaboration_observations"]
    assert isinstance(rows, list)
    assert isinstance(rows[0], dict)
    row = cast(dict[str, object], rows[0])
    assert row["kind"] == "APPLY.SV_EFFECT_TERMINAL"
