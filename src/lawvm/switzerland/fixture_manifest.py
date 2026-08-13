"""Tracked, non-authorizing references to an acquired Swiss cohort.

The live acquisition manifests are intentionally kept outside the source tree
and are content-addressed in ``data/switzerland.farchive``.  This module gives
tests and operators a small typed waist for checking that a tracked fixture
still points at exactly one source-complete transition.  It never promotes a
fixture to replay authority: a verified fixture is evidence for a later
claim/admission profile, not an operation permit.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import ClassVar, Protocol, cast

from lawvm.substrate.roots import leaf_hash
from lawvm.switzerland.source_dossier import CHSourceDossier, build_source_dossier
from lawvm.switzerland.identity import CHIdentityCrosswalk
from lawvm.switzerland.sources import (
    CHArtifactRole,
    CHArtifactWitness,
    CHConsolidationVersion,
    CHImpactWitness,
    CHLanguage,
    CHLanguageArtifactSet,
    CHManifestationRelation,
    CHSourceRole,
    CHTransitionBundle,
    CHTransitionKey,
)


class CHFixtureManifestError(ValueError):
    """A tracked fixture or its acquired projection is malformed."""


class _FixtureArchiveReader(Protocol):
    """The narrower farchive read signature used by the verification seam."""

    def get(self, locator: str, *, at: datetime | None = None) -> bytes | None: ...


class _DossierArchiveReader:
    """Adapt farchive's datetime-only optional coordinate to the dossier port."""

    def __init__(self, archive: _FixtureArchiveReader) -> None:
        self._archive = archive

    def get(self, locator: str, *, at: object | None = None) -> bytes | None:
        if at is not None and not isinstance(at, datetime):
            raise TypeError("fixture archive observation coordinate must be datetime")
        return self._archive.get(locator, at=at)


@dataclass(frozen=True, slots=True)
class CHFixtureArtifactExpectation:
    """The immutable byte identity pinned by a fixture manifest."""

    artifact_id: str
    archive_locator: str
    sha256: str
    byte_length: int
    language: CHLanguage
    artifact_role: CHArtifactRole


@dataclass(frozen=True, slots=True)
class CHFixtureManifest:
    """A source-only fixture pointer; booleans are deliberately non-granting."""

    fixture_id: str
    source_manifest_dir: str
    bundle_id: str
    transition_id: str
    expected_source_complete: bool
    expected_impact_count: int
    expected_publication_count: int
    required_languages: tuple[CHLanguage, ...]
    required_artifact_roles: tuple[CHArtifactRole, ...]
    artifacts: tuple[CHFixtureArtifactExpectation, ...]

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False


@dataclass(frozen=True, slots=True)
class CHFixtureVerification:
    """Result of checking a fixture against the archived acquisition dossier."""

    fixture: CHFixtureManifest
    bundle: CHTransitionBundle
    dossier: CHSourceDossier
    observed_artifact_ids: tuple[str, ...]
    identity_crosswalks: tuple[CHIdentityCrosswalk, ...]
    identity_migrations: tuple["CHFixtureIdentityMigration", ...] = ()
    residual_ids: tuple[str, ...] = ()

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    @property
    def source_complete(self) -> bool:
        return self.dossier.source_complete and not self.residual_ids


@dataclass(frozen=True, slots=True)
class CHFixtureIdentityMigration:
    """Explicit evidence for a legacy fixture identity crosswalk."""

    subject_uri: str
    old_identity_id: str
    new_identity_id: str
    semantic_equivalence_proved: bool
    evidence_refs: tuple[str, ...]

    def __post_init__(self) -> None:
        if not self.subject_uri.strip() or not self.old_identity_id.strip() or not self.new_identity_id.strip():
            raise ValueError("fixture identity migration subject/IDs are required")
        if self.old_identity_id == self.new_identity_id:
            raise ValueError("fixture identity migration must change the identity")
        if type(self.semantic_equivalence_proved) is not bool:
            raise TypeError("fixture identity migration proof must be bool")
        if not self.semantic_equivalence_proved:
            raise ValueError("fixture identity migration requires semantic-equivalence proof")
        if not self.evidence_refs or any(not ref.strip() for ref in self.evidence_refs):
            raise ValueError("fixture identity migration requires evidence references")


def _object(value: object, field_name: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        raise CHFixtureManifestError(f"ch_fixture.expected_object:{field_name}")
    return cast(Mapping[str, object], value)


def _required_text(raw: Mapping[str, object], field_name: str) -> str:
    value = raw.get(field_name)
    if type(value) is not str or not value.strip() or value != value.strip():
        raise CHFixtureManifestError(f"ch_fixture.required_text:{field_name}")
    return value


def _optional_text(raw: Mapping[str, object], field_name: str) -> str | None:
    value = raw.get(field_name)
    if value is None:
        return None
    if type(value) is not str or not value.strip() or value != value.strip():
        raise CHFixtureManifestError(f"ch_fixture.optional_text:{field_name}")
    return value


def _required_bool(raw: Mapping[str, object], field_name: str) -> bool:
    value = raw.get(field_name)
    if type(value) is not bool:
        raise CHFixtureManifestError(f"ch_fixture.required_bool:{field_name}")
    return value


def _required_int(raw: Mapping[str, object], field_name: str) -> int:
    value = raw.get(field_name)
    if type(value) is not int or value < 0:
        raise CHFixtureManifestError(f"ch_fixture.required_nonnegative_int:{field_name}")
    return value


def _sequence(raw: Mapping[str, object], field_name: str) -> tuple[object, ...]:
    value = raw.get(field_name)
    if isinstance(value, (str, bytes)) or not isinstance(value, Sequence):
        raise CHFixtureManifestError(f"ch_fixture.expected_sequence:{field_name}")
    return tuple(value)


def _sha256_digest(raw: bytes) -> str:
    return f"sha256:{hashlib.sha256(raw).hexdigest()}"


def _assert_false(raw: Mapping[str, object], field_name: str) -> None:
    if raw.get(field_name) is not False:
        raise CHFixtureManifestError(f"ch_fixture.non_authorizing_flag:{field_name}")


def _artifact(raw_value: object) -> CHArtifactWitness:
    raw = _object(raw_value, "artifact")
    artifact = CHArtifactWitness(
        work_uri=_required_text(raw, "work_uri"),
        expression_uri=_required_text(raw, "expression_uri"),
        manifestation_uri=_required_text(raw, "manifestation_uri"),
        exemplar_uri=_required_text(raw, "exemplar_uri"),
        exemplar_relation=CHManifestationRelation(_required_text(raw, "exemplar_relation")),
        language=CHLanguage(_required_text(raw, "language")),
        media_type=_required_text(raw, "media_type"),
        source_role=CHSourceRole(_required_text(raw, "source_role")),
        artifact_role=CHArtifactRole(_required_text(raw, "artifact_role")),
        retrieved_at=_required_text(raw, "retrieved_at"),
        archive_locator=_required_text(raw, "archive_locator"),
        sha256=_required_text(raw, "sha256"),
        byte_length=_required_int(raw, "byte_length"),
    )
    if _required_text(raw, "artifact_id") != artifact.artifact_id:
        raise CHFixtureManifestError("ch_fixture.artifact_id_mismatch")
    _assert_false(raw, "authorizes_mutation")
    _assert_false(raw, "replay_authorized")
    return artifact


def _impact(
    raw_value: object,
    *,
    identity_migrations: list[CHFixtureIdentityMigration] | None = None,
) -> CHImpactWitness:
    raw = _object(raw_value, "impact")
    labels: list[tuple[str, str]] = []
    for item in _sequence(raw, "impact_type_labels"):
        label = _object(item, "impact_type_labels[]")
        labels.append((_required_text(label, "language"), _required_text(label, "label")))
    impact = CHImpactWitness(
        impact_uri=_required_text(raw, "impact_uri"),
        source_node_uri=_required_text(raw, "source_node_uri"),
        source_work_uri=_required_text(raw, "source_work_uri"),
        target_node_uri=_required_text(raw, "target_node_uri"),
        target_work_uri=_required_text(raw, "target_work_uri"),
        impact_date=date.fromisoformat(_required_text(raw, "impact_date")),
        impact_type_uri=_optional_text(raw, "impact_type_uri"),
        impact_type_label=_optional_text(raw, "impact_type_label"),
        information_source_uri=_optional_text(raw, "information_source_uri"),
        consolidated_by_uri=_optional_text(raw, "consolidated_by_uri"),
        historical_impact=(
            None
            if raw.get("historical_impact") is None
            else _required_bool(raw, "historical_impact")
        ),
        target_subdivision_type=_optional_text(raw, "target_subdivision_type"),
        target_subdivision_label=_optional_text(raw, "target_subdivision_label"),
        raw_response_locator=_required_text(raw, "raw_response_locator"),
        resolved_consolidation_uri=_optional_text(raw, "resolved_consolidation_uri"),
        impact_type_labels=tuple(labels),
    )
    stored_id = _required_text(raw, "impact_id")
    if stored_id != impact.impact_id:
        if stored_id != impact.legacy_impact_id:
            raise CHFixtureManifestError("ch_fixture.impact_id_mismatch")
        if identity_migrations is None:
            raise CHFixtureManifestError("ch_fixture.impact_identity_migration_unowned")
        identity_migrations.append(
            CHFixtureIdentityMigration(
                subject_uri=impact.impact_uri,
                old_identity_id=stored_id,
                new_identity_id=impact.impact_id,
                semantic_equivalence_proved=True,
                evidence_refs=(impact.raw_response_locator, impact.impact_uri),
            )
        )
    _assert_false(raw, "authorizes_mutation")
    _assert_false(raw, "replay_authorized")
    return impact


def _version(
    raw_value: object,
    *,
    identity_migrations: list[CHFixtureIdentityMigration] | None = None,
) -> CHConsolidationVersion:
    raw = _object(raw_value, "version")
    version = CHConsolidationVersion(
        version_uri=_required_text(raw, "version_uri"),
        abstract_uri=_required_text(raw, "abstract_uri"),
        applicable_from=date.fromisoformat(_required_text(raw, "applicable_from")),
        applicable_through=(
            None
            if raw.get("applicable_through") is None
            else date.fromisoformat(_required_text(raw, "applicable_through"))
        ),
        published=(
            None
            if raw.get("published") is None
            else date.fromisoformat(_required_text(raw, "published"))
        ),
        expression_artifact_ids=tuple(
            _required_text({"value": value}, "value")
            for value in _sequence(raw, "expression_artifact_ids")
        ),
    )
    stored_version_id = _required_text(raw, "version_id")
    if stored_version_id != version.version_id:
        if stored_version_id != version.legacy_version_id:
            raise CHFixtureManifestError("ch_fixture.version_id_mismatch")
        if identity_migrations is None:
            raise CHFixtureManifestError("ch_fixture.version_identity_migration_unowned")
        identity_migrations.append(
            CHFixtureIdentityMigration(
                subject_uri=version.version_uri,
                old_identity_id=stored_version_id,
                new_identity_id=version.version_id,
                semantic_equivalence_proved=True,
                evidence_refs=(version.version_uri, version.abstract_uri),
            )
        )
    _assert_false(raw, "authorizes_mutation")
    _assert_false(raw, "replay_authorized")
    return version


def _key(raw_value: object) -> CHTransitionKey:
    raw = _object(raw_value, "transition_key")
    key = CHTransitionKey(
        target_consolidation_abstract_uri=_required_text(raw, "target_consolidation_abstract_uri"),
        resulting_consolidation_uri=_required_text(raw, "resulting_consolidation_uri"),
        applicability_date=date.fromisoformat(_required_text(raw, "applicability_date")),
    )
    if _required_text(raw, "transition_id") != key.transition_id:
        raise CHFixtureManifestError("ch_fixture.transition_id_mismatch")
    return key


def _language_sets(raw_value: object) -> tuple[CHLanguageArtifactSet, ...]:
    rows: list[CHLanguageArtifactSet] = []
    for item in raw_value if isinstance(raw_value, Sequence) else ():
        group = _object(item, "language_set")
        artifacts = tuple(_artifact(value) for value in _sequence(group, "artifacts"))
        rows.append(CHLanguageArtifactSet(CHLanguage(_required_text(group, "language")), artifacts))
    if not isinstance(raw_value, Sequence) or isinstance(raw_value, (str, bytes)):
        raise CHFixtureManifestError("ch_fixture.expected_sequence:language_sets")
    return tuple(rows)


def _bundle(
    raw_value: object,
    *,
    identity_migrations: list[CHFixtureIdentityMigration] | None = None,
) -> CHTransitionBundle:
    raw = _object(raw_value, "transition_bundle")
    before_raw = raw.get("before_version")
    after_raw = raw.get("after_version")
    bundle = CHTransitionBundle(
        key=_key(raw.get("key")),
        impact_witnesses=tuple(
            _impact(value, identity_migrations=identity_migrations)
            for value in _sequence(raw, "impact_witnesses")
        ),
        affecting_publications=tuple(
            _artifact(value) for value in _sequence(raw, "affecting_publications")
        ),
        before_expressions=_language_sets(raw.get("before_expressions")),
        after_expressions=_language_sets(raw.get("after_expressions")),
        source_expressions=_language_sets(raw.get("source_expressions")),
        source_complete=_required_bool(raw, "source_complete"),
        nonclaim_reasons=tuple(
            _required_text({"value": value}, "value")
            for value in _sequence(raw, "nonclaim_reasons")
        ),
        before_version=None if before_raw is None else _version(
            before_raw,
            identity_migrations=identity_migrations,
        ),
        after_version=None if after_raw is None else _version(
            after_raw,
            identity_migrations=identity_migrations,
        ),
    )
    stored_bundle_id = _required_text(raw, "bundle_id")
    if stored_bundle_id != bundle.bundle_id:
        legacy_identity = bundle._identity_dict()
        stored_impacts = _sequence(raw, "impact_witnesses")
        legacy_identity["impact_ids"] = [
            _required_text(_object(value, "impact"), "impact_id") for value in stored_impacts
        ]
        if before_raw is not None:
            legacy_identity["before_version_id"] = _required_text(
                _object(before_raw, "before_version"),
                "version_id",
            )
        if after_raw is not None:
            legacy_identity["after_version_id"] = _required_text(
                _object(after_raw, "after_version"),
                "version_id",
            )
        legacy_bundle_id = leaf_hash("ch_transition_bundle", legacy_identity)
        if stored_bundle_id != legacy_bundle_id:
            raise CHFixtureManifestError("ch_fixture.bundle_id_mismatch")
        if identity_migrations is None:
            raise CHFixtureManifestError("ch_fixture.bundle_identity_migration_unowned")
        identity_migrations.append(
            CHFixtureIdentityMigration(
                subject_uri=bundle.key.transition_id,
                old_identity_id=stored_bundle_id,
                new_identity_id=bundle.bundle_id,
                semantic_equivalence_proved=True,
                evidence_refs=(bundle.key.transition_id, *tuple(item.impact_uri for item in bundle.impact_witnesses)),
            )
        )
    _assert_false(raw, "authorizes_mutation")
    _assert_false(raw, "replay_authorized")
    return bundle


def load_fixture_manifest(path: Path) -> CHFixtureManifest:
    """Load and type-check a tracked fixture declaration."""

    try:
        raw_value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CHFixtureManifestError(f"ch_fixture.manifest_unreadable:{path}") from exc
    raw = _object(raw_value, "fixture_manifest")
    if _required_text(raw, "schema") != "lawvm.ch.switzerland.fixture_manifest.v1":
        raise CHFixtureManifestError("ch_fixture.schema_mismatch")
    expected: list[CHFixtureArtifactExpectation] = []
    for item in _sequence(raw, "artifacts"):
        artifact = _object(item, "fixture_artifacts[]")
        expected.append(
            CHFixtureArtifactExpectation(
                artifact_id=_required_text(artifact, "artifact_id"),
                archive_locator=_required_text(artifact, "archive_locator"),
                sha256=_required_text(artifact, "sha256"),
                byte_length=_required_int(artifact, "byte_length"),
                language=CHLanguage(_required_text(artifact, "language")),
                artifact_role=CHArtifactRole(_required_text(artifact, "artifact_role")),
            )
        )
    if len({item.artifact_id for item in expected}) != len(expected):
        raise CHFixtureManifestError("ch_fixture.duplicate_artifact_expectation")
    manifest = CHFixtureManifest(
        fixture_id=_required_text(raw, "fixture_id"),
        source_manifest_dir=_required_text(raw, "source_manifest_dir"),
        bundle_id=_required_text(raw, "bundle_id"),
        transition_id=_required_text(raw, "transition_id"),
        expected_source_complete=_required_bool(raw, "expected_source_complete"),
        expected_impact_count=_required_int(raw, "expected_impact_count"),
        expected_publication_count=_required_int(raw, "expected_publication_count"),
        required_languages=tuple(
            CHLanguage(_required_text({"value": value}, "value"))
            for value in _sequence(raw, "required_languages")
        ),
        required_artifact_roles=tuple(
            CHArtifactRole(_required_text({"value": value}, "value"))
            for value in _sequence(raw, "required_artifact_roles")
        ),
        artifacts=tuple(expected),
    )
    if manifest.authorizes_mutation or manifest.replay_authorized:
        raise CHFixtureManifestError("ch_fixture.manifest_authority_flag")
    return manifest


def _bundle_artifacts(bundle: CHTransitionBundle) -> tuple[CHArtifactWitness, ...]:
    rows: list[CHArtifactWitness] = []
    seen: set[str] = set()
    groups = (
        bundle.affecting_publications,
        *(group.artifacts for group in bundle.before_expressions),
        *(group.artifacts for group in bundle.after_expressions),
        *(group.artifacts for group in bundle.source_expressions),
    )
    for group in groups:
        for artifact in group:
            if artifact.artifact_id not in seen:
                seen.add(artifact.artifact_id)
                rows.append(artifact)
    return tuple(rows)


def _read_bundle(
    manifest: CHFixtureManifest,
    *,
    source_root: Path,
    identity_migrations: list[CHFixtureIdentityMigration],
) -> CHTransitionBundle:
    source_dir = Path(manifest.source_manifest_dir)
    path = (source_dir if source_dir.is_absolute() else source_root / source_dir) / "transition_bundles.jsonl"
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as exc:
        raise CHFixtureManifestError(f"ch_fixture.source_manifest_unreadable:{path}") from exc
    matches: list[CHTransitionBundle] = []
    for line in lines:
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError as exc:
            raise CHFixtureManifestError(f"ch_fixture.source_manifest_json:{path}") from exc
        raw = _object(value, "transition_bundle")
        if raw.get("bundle_id") == manifest.bundle_id:
            matches.append(_bundle(raw, identity_migrations=identity_migrations))
    if len(matches) != 1:
        raise CHFixtureManifestError(
            f"ch_fixture.bundle_cardinality:{manifest.bundle_id}:{len(matches)}"
        )
    return matches[0]


def verify_fixture_manifest(
    path: Path,
    archive: _FixtureArchiveReader,
) -> CHFixtureVerification:
    """Verify one tracked fixture against its live acquisition manifest/archive."""

    manifest = load_fixture_manifest(path)
    resolved_fixture = path.resolve()
    source_root = next(
        (
            parent
            for parent in (resolved_fixture.parent, *resolved_fixture.parents)
            if (parent / ".git").exists()
        ),
        Path.cwd(),
    )
    identity_migrations: list[CHFixtureIdentityMigration] = []
    bundle = _read_bundle(
        manifest,
        source_root=source_root,
        identity_migrations=identity_migrations,
    )
    if bundle.key.transition_id != manifest.transition_id:
        raise CHFixtureManifestError("ch_fixture.fixture_transition_mismatch")
    if bundle.source_complete != manifest.expected_source_complete:
        residuals = ["ch_fixture.source_complete_status_mismatch"]
    else:
        residuals = []
    if tuple(manifest.required_languages) != (
        CHLanguage.DE,
        CHLanguage.FR,
        CHLanguage.IT,
    ):
        raise CHFixtureManifestError("ch_fixture.required_languages_not_federal_scope")
    observed = _bundle_artifacts(bundle)
    observed_by_id = {artifact.artifact_id: artifact for artifact in observed}
    expected_by_id = {artifact.artifact_id: artifact for artifact in manifest.artifacts}
    if set(observed_by_id) != set(expected_by_id):
        residuals.append("ch_fixture.artifact_identity_set_mismatch")
    if len(bundle.impact_witnesses) != manifest.expected_impact_count:
        residuals.append("ch_fixture.impact_count_mismatch")
    if len(bundle.affecting_publications) != manifest.expected_publication_count:
        residuals.append("ch_fixture.publication_count_mismatch")
    for artifact_id, expected in expected_by_id.items():
        artifact = observed_by_id.get(artifact_id)
        if artifact is None:
            continue
        if (
            artifact.archive_locator != expected.archive_locator
            or artifact.sha256 != expected.sha256
            or artifact.byte_length != expected.byte_length
            or artifact.language is not expected.language
            or artifact.artifact_role is not expected.artifact_role
        ):
            residuals.append(f"ch_fixture.artifact_witness_mismatch:{artifact_id}")
        raw = archive.get(artifact.archive_locator)
        if raw is None:
            residuals.append(f"ch_fixture.archive_bytes_missing:{artifact_id}")
        else:
            if len(raw) != artifact.byte_length:
                residuals.append(f"ch_fixture.archive_length_mismatch:{artifact_id}")
            if _sha256_digest(raw) != artifact.sha256:
                residuals.append(f"ch_fixture.archive_digest_mismatch:{artifact_id}")
    for role in manifest.required_artifact_roles:
        if not any(artifact.artifact_role is role for artifact in observed):
            residuals.append(f"ch_fixture.required_role_missing:{role.value}")
    for language in manifest.required_languages:
        if not any(artifact.language is language for artifact in observed):
            residuals.append(f"ch_fixture.required_language_missing:{language.value}")
    dossier = build_source_dossier(bundle, _DossierArchiveReader(archive))
    # ``CHSourceDossier.residual_ids`` deliberately includes benign evidence
    # such as the retained rendered co-witness.  Fixture completeness is a
    # strict source gate, so carry only blocking findings (and the profile
    # closure bit) into this verification's residual account.
    residuals.extend(item.rule_id for item in dossier.findings if item.blocking)
    if not dossier.profile_complete:
        residuals.append("ch_fixture.source_profile_incomplete")
    crosswalks = tuple(
        CHIdentityCrosswalk(
            old_artifact_id=artifact.record.artifact_id,
            new_identity_id=artifact.record.identity_id,
            semantic_equivalence_proved=True,
            evidence_refs=(artifact.record.artifact_digest, artifact.record.archive_locator),
        )
        for artifact in dossier.artifacts
    )
    return CHFixtureVerification(
        fixture=manifest,
        bundle=bundle,
        dossier=dossier,
        observed_artifact_ids=tuple(artifact.artifact_id for artifact in observed),
        identity_crosswalks=crosswalks,
        identity_migrations=tuple(identity_migrations),
        residual_ids=tuple(sorted(set(residuals))),
    )


__all__ = [
    "CHFixtureArtifactExpectation",
    "CHFixtureManifest",
    "CHFixtureManifestError",
    "CHFixtureIdentityMigration",
    "CHFixtureVerification",
    "load_fixture_manifest",
    "verify_fixture_manifest",
]
