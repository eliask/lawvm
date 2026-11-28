"""Strict identity and complete-account tests for transition artifacts."""

import hashlib
from dataclasses import replace

import pytest

from lawvm.core.transition_artifact import ReplayTransitionArtifactV0
from lawvm.core.transition_artifact import (
    ReplayTransitionJournal,
    ReplayTransitionJournalEntry,
    ReplayTransitionJournalResidual,
)
from lawvm.core.replay_contracts import ReplayCheckpointSignalOffsets, ReplaySignalRange

def _root(label: str) -> str:
    return f"sha256:{hashlib.sha256(label.encode()).hexdigest()}"


def _artifact() -> ReplayTransitionArtifactV0:
    return ReplayTransitionArtifactV0(
        transition_ref="fi:2017/320:step-4",
        checkpoint_ref="sha256:checkpoint00000000000000000000000000000000000000000000000000000000",
        atomic_group_ref="fi:2017/320:group-4",
        pre_state_root=_root("before"),
        post_state_root=_root("after"),
        operation_root=_root("operations"),
        apply_policy_root=_root("policy"),
        profile_root=_root("profile"),
        implementation_root=_root("implementation"),
        receipt_root=_root("receipts"),
        audit_root=_root("audits"),
        migration_root=_root("migration"),
        lineage_root=_root("lineage"),
        temporal_root=_root("temporal"),
        evidence_root=_root("evidence"),
        residual_root=_root("residual"),
        finding_root=_root("findings"),
        coverage_root=_root("coverage"),
        dependency_refs=("sha256:dependency000000000000000000000000000000000000000000000000000000",),
    )


def test_transition_artifact_roundtrip_and_key_bind_all_governed_inputs() -> None:
    artifact = _artifact()
    decoded = ReplayTransitionArtifactV0.from_bytes(artifact.canonical_bytes())

    assert decoded == artifact
    assert artifact.digest.startswith("sha256:")
    assert artifact.transition_key().startswith("sha256:")
    assert len(artifact.complete_account_roots()) == 10


def test_transition_artifact_rejects_missing_or_duplicate_account_fields() -> None:
    raw = _artifact().canonical_bytes()
    assert b'"coverage_root"' in raw
    with pytest.raises(ValueError, match="fields do not match"):
        ReplayTransitionArtifactV0.from_bytes(raw.replace(b'"coverage_root":', b'"coverage_removed":'))
    with pytest.raises(ValueError, match="duplicate JSON key"):
        ReplayTransitionArtifactV0.from_bytes(
            b'{"schema":"lawvm.transition_artifact.v0","schema":"other"}'
        )


def test_transition_artifact_rejects_unsorted_dependencies_and_bad_hashes() -> None:
    with pytest.raises(ValueError, match="sorted and unique"):
        replace(
            _artifact(),
            dependency_refs=("z", "a"),
        )
    with pytest.raises(ValueError, match="sha256: prefix"):
        replace(_artifact(), pre_state_root="not-a-root")


def test_transition_journal_validates_adjacent_complete_artifacts() -> None:
    first = _artifact()
    second = replace(
        first,
        transition_ref="fi:2017/320:step-5",
        checkpoint_ref="fi:2017/320:checkpoint-5",
        pre_state_root=first.post_state_root,
        post_state_root=_root("after-second"),
    )
    offsets = ReplayCheckpointSignalOffsets(
        compiled_ops=ReplaySignalRange(start=0, end=2),
        legal_operations=ReplaySignalRange(start=0, end=1),
    )
    journal = ReplayTransitionJournal(
        parent_id="1999/1",
        total_steps=2,
        entries=(
            ReplayTransitionJournalEntry(
                parent_id="1999/1",
                amendment_id="2017/320#4",
                step_index=0,
                total_steps=2,
                artifact=first,
                signal_offsets=offsets,
            ),
            ReplayTransitionJournalEntry(
                parent_id="1999/1",
                amendment_id="2017/320#5",
                step_index=1,
                total_steps=2,
                artifact=second,
                signal_offsets=ReplayCheckpointSignalOffsets(
                    compiled_ops=ReplaySignalRange(start=2, end=3),
                    legal_operations=ReplaySignalRange(start=1, end=2),
                ),
            ),
        ),
    )

    assert journal.complete() is True
    assert journal.digest.startswith("sha256:")
    assert journal.to_wire()["replay_authorized"] is False
    assert journal.to_wire()["complete"] is True


def test_transition_journal_retains_incomplete_step_as_typed_residual() -> None:
    artifact = _artifact()
    residual = ReplayTransitionJournalResidual(
        parent_id="1999/1",
        amendment_id="2017/320#5",
        step_index=1,
        reason="complete account artifact was not emitted",
        missing_proofs=("transition_artifact",),
    )
    journal = ReplayTransitionJournal(
        parent_id="1999/1",
        total_steps=2,
        entries=(
            ReplayTransitionJournalEntry(
                parent_id="1999/1",
                amendment_id="2017/320#4",
                step_index=0,
                total_steps=2,
                artifact=artifact,
                signal_offsets=ReplayCheckpointSignalOffsets(),
            ),
        ),
        residuals=(residual,),
    )

    assert journal.complete() is False
    assert journal.residuals == (residual,)
    assert journal.to_wire()["complete"] is False
    assert journal.to_wire()["residuals"] == [residual.to_wire()]


def test_transition_journal_rejects_nonadjacent_or_noncontiguous_entries() -> None:
    first = _artifact()
    nonadjacent = replace(
        first,
        transition_ref="fi:2017/320:step-5",
        pre_state_root=_root("wrong-before"),
        post_state_root=_root("after-second"),
    )
    with pytest.raises(ValueError, match="state roots are not adjacent"):
        ReplayTransitionJournal(
            parent_id="1999/1",
            total_steps=2,
            entries=(
                ReplayTransitionJournalEntry(
                    parent_id="1999/1",
                    amendment_id="2017/320#4",
                    step_index=0,
                    total_steps=2,
                    artifact=first,
                    signal_offsets=ReplayCheckpointSignalOffsets(),
                ),
                ReplayTransitionJournalEntry(
                    parent_id="1999/1",
                    amendment_id="2017/320#5",
                    step_index=1,
                    total_steps=2,
                    artifact=nonadjacent,
                    signal_offsets=ReplayCheckpointSignalOffsets(),
                ),
            ),
        )

    with pytest.raises(ValueError, match="contiguous from step 0"):
        ReplayTransitionJournal(
            parent_id="1999/1",
            total_steps=2,
            entries=(
                ReplayTransitionJournalEntry(
                    parent_id="1999/1",
                    amendment_id="2017/320#4",
                    step_index=1,
                    total_steps=2,
                    artifact=first,
                    signal_offsets=ReplayCheckpointSignalOffsets(),
                ),
            ),
        )
