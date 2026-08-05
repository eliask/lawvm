"""Guard-liveness and strict-admission tests for the UK fold-exit gate."""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from lawvm.core.ir import IRNode, IRStatute
from lawvm.core.semantic_types import IRNodeKind
from lawvm.replay_adjudication import CompileAdjudication
from lawvm.uk_legislation.uk_amendment_replay import UKReplayPipeline
from lawvm.uk_legislation.replay_executor import replay_uk_ops
from lawvm.uk_legislation.strict_fold_exit_gate import (
    UK_STRICT_DOSSIER_ACCEPTED_KIND,
    UK_STRICT_DOSSIER_REJECTED_KIND,
    UKStrictDossierRejected,
    enforce_uk_strict_dossier,
)
from lawvm.uk_legislation.source_adjudication import (
    classify_uk_replay_adjudication_bucket,
)


def _statute() -> IRStatute:
    return IRStatute(
        statute_id="uk_strict_gate/1",
        title="",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", children=()),),
        ),
        supplements=(),
        metadata={"pit_date": "2020-01-01"},
    )


def _observation(kind: str, reason_code: str) -> CompileAdjudication:
    return CompileAdjudication(
        kind=kind,
        message="probe witness",
        source_statute="uk_strict_gate/1",
        blocking=False,
        phase="replay_products",
        detail={"reason_code": reason_code},
    )


def test_strict_gate_rejects_hard_probe_and_preserves_observation() -> None:
    rows = [
        _observation(
            "uk_replay_materialization_totality_silent_drop_observed",
            "silently_dropped_unit_observation",
        )
    ]

    with pytest.raises(UKStrictDossierRejected) as exc_info:
        enforce_uk_strict_dossier(
            rows,
            start_index=0,
            source_statute="uk_strict_gate/1",
            profile_name="uk_ingestion_v1_dossier",
        )

    assert rows[0].blocking is False
    assert rows[0].kind == "uk_replay_materialization_totality_silent_drop_observed"
    assert rows[-1].kind == UK_STRICT_DOSSIER_REJECTED_KIND
    assert rows[-1].blocking is True
    assert rows[-1].detail["owner_phase"] == "replay_invariants"
    assert rows[-1].detail["authority"] == "dossier_admission_only"
    assert rows[-1].detail["replayed_state_preserved"] is True
    assert exc_info.value.adjudications == tuple(rows)
    assert exc_info.value.assessment.triggers[0].reason_code == (
        "silently_dropped_unit_observation"
    )


def test_strict_gate_keeps_unclassified_wrapper_observation_nonblocking() -> None:
    rows = [
        _observation(
            "uk_replay_target_placement_observed",
            "insert_target_physical_path_differs",
        )
    ]

    assessment = enforce_uk_strict_dossier(
        rows,
        start_index=0,
        source_statute="uk_strict_gate/2",
        profile_name="uk_ingestion_v1_dossier",
    )

    assert assessment.admitted is True
    assert assessment.triggers == ()
    assert rows[-1].kind == UK_STRICT_DOSSIER_ACCEPTED_KIND
    assert rows[-1].blocking is False
    assert rows[-1].detail["owner_phase"] == "replay_invariants"


def test_strict_dossier_records_have_replay_buckets() -> None:
    assert (
        classify_uk_replay_adjudication_bucket(UK_STRICT_DOSSIER_ACCEPTED_KIND)
        == "nonblocking_observation"
    )
    assert (
        classify_uk_replay_adjudication_bucket(UK_STRICT_DOSSIER_REJECTED_KIND)
        == "replay_bug"
    )


def test_strict_profile_runs_gate_on_conserved_replay_fold(monkeypatch) -> None:
    monkeypatch.setenv("LAWVM_UK_STRICT_PROFILE", "uk_ingestion_v1_dossier")
    adjudications: list[CompileAdjudication] = []

    replay_uk_ops(
        _statute(),
        [],
        allow_oracle_alignment=False,
        adjudications_out=adjudications,
    )

    assert any(
        row.kind == UK_STRICT_DOSSIER_ACCEPTED_KIND and not row.blocking
        for row in adjudications
    )
    assert all(
        os.environ.get(flag) is None
        for flag in (
            "LAWVM_UK_MATERIALIZE_TOTALITY_PROBE",
            "LAWVM_UK_TIMELINE_INVARIANTS_PROBE",
        )
    )


def test_strict_profile_runs_gate_on_pipeline_fold(monkeypatch) -> None:
    monkeypatch.setenv("LAWVM_UK_STRICT_PROFILE", "uk_ingestion_v1_dossier")
    adjudications: list[CompileAdjudication] = []

    UKReplayPipeline(Path(".")).apply_ops(
        _statute(),
        [],
        allow_oracle_alignment=False,
        adjudications_out=adjudications,
    )

    assert any(
        row.kind == UK_STRICT_DOSSIER_ACCEPTED_KIND and not row.blocking
        for row in adjudications
    )


def test_strict_profile_rejects_known_probe_trigger_on_production_fold(monkeypatch) -> None:
    monkeypatch.setenv("LAWVM_UK_STRICT_PROFILE", "uk_ingestion_v1_dossier")

    import lawvm.uk_legislation.materialization_totality_probe as probe_module

    def emit_trigger(*, adjudications_out, source_statute, **_kwargs):
        assert adjudications_out is not None
        adjudications_out.append(
            _observation(
                "uk_replay_materialization_totality_silent_drop_observed",
                "silently_dropped_unit_observation",
            )
        )
        return []

    monkeypatch.setattr(
        probe_module,
        "probe_uk_materialization_totality",
        emit_trigger,
    )
    adjudications: list[CompileAdjudication] = []

    with pytest.raises(UKStrictDossierRejected):
        replay_uk_ops(
            _statute(),
            [],
            allow_oracle_alignment=False,
            adjudications_out=adjudications,
        )

    assert any(
        row.kind == UK_STRICT_DOSSIER_REJECTED_KIND and row.blocking
        for row in adjudications
    )
    assert any(
        row.kind == "uk_replay_materialization_totality_silent_drop_observed"
        and not row.blocking
        for row in adjudications
    )
