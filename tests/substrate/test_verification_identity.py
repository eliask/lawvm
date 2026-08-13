"""Pins for the passive GB5 corpus/verification identity carriers."""

from __future__ import annotations

from dataclasses import replace

import pytest

from lawvm.substrate.verification_identity import (
    CapabilityProfileIdentity,
    CorpusSnapshotIdentity,
    CorpusSourceEntry,
    CorpusSourceEntryManifest,
    ExecutionEnvironmentIdentity,
    VerificationIdentityError,
    VerificationRunIdentity,
)


def _hash(letter: str) -> str:
    return "sha256:" + letter * 64


def _manifest() -> CorpusSourceEntryManifest:
    return CorpusSourceEntryManifest(
        manifest_label="fi.fixture.entries.v1",
        entries=(
            CorpusSourceEntry(
                source_key="fi:act:2023/127",
                source_role="affected",
                relative_path="fi/2023/127.xml",
                raw_witness_hash=_hash("a"),
                byte_length=11,
            ),
            CorpusSourceEntry(
                source_key="fi:act:2026/87",
                source_role="amendment",
                relative_path="fi/2026/87.xml",
                raw_witness_hash=_hash("b"),
                byte_length=13,
            ),
        ),
    )


def _snapshot(manifest: CorpusSourceEntryManifest | None = None) -> CorpusSnapshotIdentity:
    return CorpusSnapshotIdentity.from_manifest(
        corpus_id="fi:fixture:2026-08-13",
        jurisdiction="fi",
        manifest=_manifest() if manifest is None else manifest,
        archive_container_witness_hash=_hash("c"),
        archive_format_version="farchive.v2",
        acquisition_version="acquisition.fi.v4",
        importer_version="importer.fi.v7",
        normalization_profile="normalize.fi.v3",
        extraction_profile="extract.fi.akn.v2",
        selection_policy_id="selection.fi.archival_exact.v1",
    )


def _environment() -> ExecutionEnvironmentIdentity:
    return ExecutionEnvironmentIdentity(
        repository_tree_root=_hash("d"),
        git_commit="b7b72f088b50df5192819007a3b1db33748fefb6",
        dirty_diff_root="clean",
        dependency_lock_root=_hash("e"),
        python_abi="cp314",
        interpreter_implementation="cpython",
        platform="linux-x86_64",
        environment_profile_id="lawvm.ci.clean.v1",
    )


def _capability() -> CapabilityProfileIdentity:
    return CapabilityProfileIdentity(
        jurisdiction="fi",
        capability_profile_id="fi.replay.historical.strict.v1",
        profile_root=_hash("f"),
        registry_root=_hash("0"),
    )


def test_source_manifest_is_permutation_stable_and_population_bound() -> None:
    manifest = _manifest()
    reversed_manifest = CorpusSourceEntryManifest(
        manifest_label=manifest.manifest_label,
        entries=tuple(reversed(manifest.entries)),
    )

    assert manifest.entry_manifest_root == reversed_manifest.entry_manifest_root
    assert manifest.raw_witness_root == reversed_manifest.raw_witness_root
    assert manifest.source_entry_manifest_id == reversed_manifest.source_entry_manifest_id

    changed = replace(
        manifest.entries[0],
        raw_witness_hash=_hash("9"),
    )
    changed_manifest = CorpusSourceEntryManifest(
        manifest_label=manifest.manifest_label,
        entries=(changed, manifest.entries[1]),
    )
    assert changed_manifest.entry_manifest_root != manifest.entry_manifest_root
    assert changed_manifest.raw_witness_root != manifest.raw_witness_root


def test_snapshot_binds_population_and_each_import_axis() -> None:
    snapshot = _snapshot()
    assert snapshot.corpus_snapshot_id.startswith("sha256:")
    assert snapshot.source_entry_manifest_id == _manifest().source_entry_manifest_id
    assert snapshot.to_canonical_dict()["archive_container_witness_hash"] == _hash("c")

    for field_name, replacement in (
        ("archive_container_witness_hash", _hash("9")),
        ("archive_format_version", "farchive.v3"),
        ("importer_version", "importer.fi.v8"),
        ("extraction_profile", "extract.fi.akn.v3"),
        ("selection_policy_id", "selection.fi.keeper_latest.v1"),
    ):
        assert replace(snapshot, **{field_name: replacement}).corpus_snapshot_id != snapshot.corpus_snapshot_id


def test_context_identities_are_distinct_and_verification_has_no_outcome_flag() -> None:
    snapshot = _snapshot()
    environment = _environment()
    capability = _capability()
    run = VerificationRunIdentity(
        run_label="fi-fixture-run-1",
        corpus_snapshot_id=snapshot.corpus_snapshot_id,
        source_bundle_version_id=_hash("1"),
        execution_environment_id=environment.execution_environment_id,
        capability_profile_identity_id=capability.capability_profile_identity_id,
        checker_profile_id="checker.l1.structure.v1",
        checker_profile_root=_hash("2"),
        selection_policy_id="selection.fi.archival_exact.v1",
        verification_scope="fi:fixture:2026-08-13",
    )

    assert environment.execution_environment_id != capability.capability_profile_identity_id
    assert run.verification_run_id.startswith("sha256:")
    assert "valid" not in run.to_canonical_dict()
    assert "status" not in run.to_canonical_dict()
    assert capability.to_canonical_dict()["replay_authorized"] is False
    assert capability.to_canonical_dict()["authorizes_mutation"] is False
    assert replace(run, checker_profile_id="checker.l2.source.v1").verification_run_id != run.verification_run_id


@pytest.mark.parametrize(
    ("field_name", "value"),
    (
        ("raw_witness_hash", "not-a-hash"),
        ("relative_path", "../outside.xml"),
        ("relative_path", "/absolute.xml"),
    ),
)
def test_source_entry_rejects_unowned_identity_shapes(field_name: str, value: str) -> None:
    with pytest.raises(VerificationIdentityError):
        if field_name == "raw_witness_hash":
            CorpusSourceEntry(
                source_key="fi:act:1/1",
                source_role="amendment",
                relative_path="fi/1/1.xml",
                raw_witness_hash=value,
                byte_length=1,
            )
        else:
            CorpusSourceEntry(
                source_key="fi:act:1/1",
                source_role="amendment",
                relative_path=value,
                raw_witness_hash=_hash("a"),
                byte_length=1,
            )


def test_manifest_rejects_duplicate_population_keys() -> None:
    entry = CorpusSourceEntry(
        source_key="fi:act:1/1",
        source_role="amendment",
        relative_path="fi/1/1.xml",
        raw_witness_hash=_hash("a"),
        byte_length=1,
    )
    with pytest.raises(VerificationIdentityError, match="duplicate source_key"):
        CorpusSourceEntryManifest(
            manifest_label="duplicate",
            entries=(entry, entry),
        )
