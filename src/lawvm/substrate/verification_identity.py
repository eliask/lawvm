"""Content-addressed identities for corpus and verification contexts.

The GB5 identity footing deliberately keeps several propositions separate:
the source-entry population, the corpus snapshot/import policy, the execution
environment, the descriptive capability profile, and the verification run.
These objects are evidence/control-plane carriers.  None of them is a replay
permit, a clean-result assertion, a currentness fact, or a release/finality
claim.

The existing :class:`~lawvm.substrate.source.SourceBundleVersion` remains the
owner of source-bundle identity and
:class:`~lawvm.core.frontend_contract.CapabilityProfile` remains the owner of
the descriptive profile body.  This module only commits the cross-context
references needed to make a run reproducible; it does not duplicate either
owner's semantic object.
"""

from dataclasses import dataclass, field, replace
from pathlib import PurePosixPath

from lawvm.substrate.canonical_json import JsonValue, nfc
from lawvm.substrate.hashes import is_sha256_identifier
from lawvm.substrate.roots import leaf_hash, map_root

CORPUS_SOURCE_ENTRY_SCHEMA = "lawvm.corpus_source_entry.v1"
CORPUS_SOURCE_ENTRY_MANIFEST_SCHEMA = "lawvm.corpus_source_entry_manifest.v1"
CORPUS_SNAPSHOT_IDENTITY_SCHEMA = "lawvm.corpus_snapshot_identity.v1"
EXECUTION_ENVIRONMENT_IDENTITY_SCHEMA = "lawvm.execution_environment_identity.v1"
CAPABILITY_PROFILE_IDENTITY_SCHEMA = "lawvm.capability_profile_identity.v1"
VERIFICATION_RUN_IDENTITY_SCHEMA = "lawvm.verification_run_identity.v1"

_SOURCE_ENTRY_DOMAIN = "corpus_source_entry"
_SOURCE_ENTRY_MANIFEST_DOMAIN = "corpus_source_entry_manifest"
_CORPUS_SNAPSHOT_DOMAIN = "corpus_snapshot_identity"
_EXECUTION_ENVIRONMENT_DOMAIN = "execution_environment_identity"
_CAPABILITY_PROFILE_DOMAIN = "capability_profile_identity"
_VERIFICATION_RUN_DOMAIN = "verification_run_identity"


class VerificationIdentityError(ValueError):
    """A GB5 identity carrier violates its closed schema."""


def _required_text(name: str, value: object) -> str:
    if type(value) is not str or not value.strip():
        raise VerificationIdentityError(f"{name} must be non-empty text")
    return nfc(value)


def _required_hash(name: str, value: object) -> str:
    text = _required_text(name, value)
    if not is_sha256_identifier(text):
        raise VerificationIdentityError(
            f"{name} must be a bare or sha256:-prefixed lower-case SHA-256 identifier"
        )
    return text if text.startswith("sha256:") else f"sha256:{text}"


def _relative_path(name: str, value: object) -> str:
    path = _required_text(name, value)
    pure = PurePosixPath(path)
    if (
        "\\" in path
        or pure.is_absolute()
        or not pure.parts
        or any(part in {"", ".", ".."} for part in pure.parts)
    ):
        raise VerificationIdentityError(
            f"{name} must be a normalized repository-relative POSIX path"
        )
    return path


@dataclass(frozen=True, slots=True, match_args=False)
class CorpusSourceEntry:
    """One source-entry row in the declared corpus population.

    ``raw_witness_hash`` identifies the exact bytes observed for this logical
    entry.  It is intentionally separate from the semantic source-unit and
    storage/blob hashes owned by the source substrate.
    """

    source_key: str
    source_role: str
    relative_path: str
    raw_witness_hash: str
    byte_length: int
    schema: str = CORPUS_SOURCE_ENTRY_SCHEMA

    def __post_init__(self) -> None:
        if self.schema != CORPUS_SOURCE_ENTRY_SCHEMA:
            raise VerificationIdentityError(f"unsupported source-entry schema: {self.schema!r}")
        object.__setattr__(self, "source_key", _required_text("source_key", self.source_key))
        object.__setattr__(self, "source_role", _required_text("source_role", self.source_role))
        object.__setattr__(self, "relative_path", _relative_path("relative_path", self.relative_path))
        object.__setattr__(self, "raw_witness_hash", _required_hash("raw_witness_hash", self.raw_witness_hash))
        if type(self.byte_length) is not int or self.byte_length < 0:
            raise VerificationIdentityError("byte_length must be a non-negative integer")

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": self.schema,
            "source_key": self.source_key,
            "source_role": self.source_role,
            "relative_path": self.relative_path,
            "raw_witness_hash": self.raw_witness_hash,
            "byte_length": self.byte_length,
        }

    @property
    def source_entry_id(self) -> str:
        return leaf_hash(_SOURCE_ENTRY_DOMAIN, self.to_canonical_dict())


@dataclass(frozen=True, slots=True, match_args=False)
class CorpusSourceEntryManifest:
    """A permutation-stable manifest of the source population for one snapshot."""

    entries: tuple[CorpusSourceEntry, ...]
    manifest_label: str
    schema: str = CORPUS_SOURCE_ENTRY_MANIFEST_SCHEMA
    entry_manifest_root: str = field(init=False)
    raw_witness_root: str = field(init=False)

    def __post_init__(self) -> None:
        if self.schema != CORPUS_SOURCE_ENTRY_MANIFEST_SCHEMA:
            raise VerificationIdentityError(
                f"unsupported source-entry manifest schema: {self.schema!r}"
            )
        if type(self.entries) is not tuple or any(
            type(entry) is not CorpusSourceEntry for entry in self.entries
        ):
            raise VerificationIdentityError(
                "entries must be a tuple of exact CorpusSourceEntry values"
            )
        object.__setattr__(self, "manifest_label", _required_text("manifest_label", self.manifest_label))
        by_key = [entry.source_key for entry in self.entries]
        by_path = [entry.relative_path for entry in self.entries]
        if len(by_key) != len(set(by_key)):
            raise VerificationIdentityError("source-entry manifest contains duplicate source_key values")
        if len(by_path) != len(set(by_path)):
            raise VerificationIdentityError("source-entry manifest contains duplicate relative_path values")
        ordered = tuple(sorted(self.entries, key=lambda entry: entry.source_key))
        object.__setattr__(self, "entries", ordered)
        object.__setattr__(
            self,
            "entry_manifest_root",
            map_root(
                _SOURCE_ENTRY_MANIFEST_DOMAIN,
                {entry.source_key: entry.source_entry_id for entry in ordered},
            ),
        )
        object.__setattr__(
            self,
            "raw_witness_root",
            map_root(
                f"{_SOURCE_ENTRY_MANIFEST_DOMAIN}.raw_witness",
                {entry.source_key: entry.raw_witness_hash for entry in ordered},
            ),
        )

    def with_fields(self, **changes: object) -> "CorpusSourceEntryManifest":
        """Named successor: patch init fields; recomputes manifest roots."""
        allowed = {"entries", "manifest_label", "schema"}
        unknown = set(changes) - allowed
        if unknown:
            raise TypeError(
                "CorpusSourceEntryManifest.with_fields() got unexpected field(s): "
                + ", ".join(sorted(unknown))
            )
        return replace(self, **changes)  # type: ignore[arg-type]

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": self.schema,
            "manifest_label": self.manifest_label,
            "entry_manifest_root": self.entry_manifest_root,
            "raw_witness_root": self.raw_witness_root,
            "entries": [entry.to_canonical_dict() for entry in self.entries],
        }

    @property
    def source_entry_manifest_id(self) -> str:
        return leaf_hash(_SOURCE_ENTRY_MANIFEST_DOMAIN, self.to_canonical_dict())


@dataclass(frozen=True, slots=True, match_args=False)
class CorpusSnapshotIdentity:
    """Identity of a declared corpus population plus its import policy."""

    corpus_id: str
    jurisdiction: str
    source_entry_manifest: CorpusSourceEntryManifest
    archive_container_witness_hash: str
    archive_format_version: str
    acquisition_version: str
    importer_version: str
    normalization_profile: str
    extraction_profile: str
    selection_policy_id: str
    schema: str = CORPUS_SNAPSHOT_IDENTITY_SCHEMA

    def __post_init__(self) -> None:
        if self.schema != CORPUS_SNAPSHOT_IDENTITY_SCHEMA:
            raise VerificationIdentityError(
                f"unsupported corpus snapshot schema: {self.schema!r}"
            )
        for field_name in ("corpus_id", "jurisdiction", "archive_format_version", "acquisition_version", "importer_version", "normalization_profile", "extraction_profile", "selection_policy_id"):
            object.__setattr__(self, field_name, _required_text(field_name, getattr(self, field_name)))
        if type(self.source_entry_manifest) is not CorpusSourceEntryManifest:
            raise VerificationIdentityError(
                "source_entry_manifest must be exactly CorpusSourceEntryManifest"
            )
        object.__setattr__(
            self,
            "archive_container_witness_hash",
            _required_hash("archive_container_witness_hash", self.archive_container_witness_hash),
        )

    @property
    def source_entry_manifest_id(self) -> str:
        return self.source_entry_manifest.source_entry_manifest_id

    @property
    def source_entry_manifest_root(self) -> str:
        return self.source_entry_manifest.entry_manifest_root

    @property
    def raw_witness_root(self) -> str:
        return self.source_entry_manifest.raw_witness_root

    @classmethod
    def from_manifest(
        cls,
        *,
        corpus_id: str,
        jurisdiction: str,
        manifest: CorpusSourceEntryManifest,
        archive_container_witness_hash: str,
        archive_format_version: str,
        acquisition_version: str,
        importer_version: str,
        normalization_profile: str,
        extraction_profile: str,
        selection_policy_id: str,
    ) -> "CorpusSnapshotIdentity":
        if type(manifest) is not CorpusSourceEntryManifest:
            raise VerificationIdentityError("manifest must be exactly CorpusSourceEntryManifest")
        return cls(
            corpus_id=corpus_id,
            jurisdiction=jurisdiction,
            source_entry_manifest=manifest,
            archive_container_witness_hash=archive_container_witness_hash,
            archive_format_version=archive_format_version,
            acquisition_version=acquisition_version,
            importer_version=importer_version,
            normalization_profile=normalization_profile,
            extraction_profile=extraction_profile,
            selection_policy_id=selection_policy_id,
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": self.schema,
            "corpus_id": self.corpus_id,
            "jurisdiction": self.jurisdiction,
            "source_entry_manifest_id": self.source_entry_manifest_id,
            "source_entry_manifest_root": self.source_entry_manifest_root,
            "raw_witness_root": self.raw_witness_root,
            "archive_container_witness_hash": self.archive_container_witness_hash,
            "archive_format_version": self.archive_format_version,
            "acquisition_version": self.acquisition_version,
            "importer_version": self.importer_version,
            "normalization_profile": self.normalization_profile,
            "extraction_profile": self.extraction_profile,
            "selection_policy_id": self.selection_policy_id,
        }

    @property
    def corpus_snapshot_id(self) -> str:
        return leaf_hash(_CORPUS_SNAPSHOT_DOMAIN, self.to_canonical_dict())


@dataclass(frozen=True, slots=True, match_args=False)
class ExecutionEnvironmentIdentity:
    """Identity of the software/runtime environment for a verification run."""

    repository_tree_root: str
    git_commit: str
    dirty_diff_root: str
    dependency_lock_root: str
    python_abi: str
    interpreter_implementation: str
    platform: str
    environment_profile_id: str
    schema: str = EXECUTION_ENVIRONMENT_IDENTITY_SCHEMA

    def __post_init__(self) -> None:
        if self.schema != EXECUTION_ENVIRONMENT_IDENTITY_SCHEMA:
            raise VerificationIdentityError(
                f"unsupported execution-environment schema: {self.schema!r}"
            )
        for field_name in (
            "git_commit",
            "dirty_diff_root",
            "python_abi",
            "interpreter_implementation",
            "platform",
            "environment_profile_id",
        ):
            object.__setattr__(self, field_name, _required_text(field_name, getattr(self, field_name)))
        for field_name in ("repository_tree_root", "dependency_lock_root"):
            object.__setattr__(self, field_name, _required_hash(field_name, getattr(self, field_name)))

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": self.schema,
            "repository_tree_root": self.repository_tree_root,
            "git_commit": self.git_commit,
            "dirty_diff_root": self.dirty_diff_root,
            "dependency_lock_root": self.dependency_lock_root,
            "python_abi": self.python_abi,
            "interpreter_implementation": self.interpreter_implementation,
            "platform": self.platform,
            "environment_profile_id": self.environment_profile_id,
        }

    @property
    def execution_environment_id(self) -> str:
        return leaf_hash(_EXECUTION_ENVIRONMENT_DOMAIN, self.to_canonical_dict())


@dataclass(frozen=True, slots=True, match_args=False)
class CapabilityProfileIdentity:
    """A passive reference to one descriptive capability-profile row."""

    jurisdiction: str
    capability_profile_id: str
    profile_root: str
    registry_root: str | None = None
    schema: str = CAPABILITY_PROFILE_IDENTITY_SCHEMA

    def __post_init__(self) -> None:
        if self.schema != CAPABILITY_PROFILE_IDENTITY_SCHEMA:
            raise VerificationIdentityError(
                f"unsupported capability-profile identity schema: {self.schema!r}"
            )
        for field_name in ("jurisdiction", "capability_profile_id"):
            object.__setattr__(self, field_name, _required_text(field_name, getattr(self, field_name)))
        object.__setattr__(self, "profile_root", _required_hash("profile_root", self.profile_root))
        if self.registry_root is not None:
            object.__setattr__(self, "registry_root", _required_hash("registry_root", self.registry_root))

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": self.schema,
            "jurisdiction": self.jurisdiction,
            "capability_profile_id": self.capability_profile_id,
            "profile_root": self.profile_root,
            "registry_root": self.registry_root,
            "replay_authorized": False,
            "authorizes_mutation": False,
        }

    @property
    def capability_profile_identity_id(self) -> str:
        return leaf_hash(_CAPABILITY_PROFILE_DOMAIN, self.to_canonical_dict())


@dataclass(frozen=True, slots=True, match_args=False)
class VerificationRunIdentity:
    """Identity of one checker/verification context, never its outcome."""

    run_label: str
    corpus_snapshot_id: str
    source_bundle_version_id: str
    execution_environment_id: str
    capability_profile_identity_id: str
    checker_profile_id: str
    checker_profile_root: str
    selection_policy_id: str
    verification_scope: str
    schema: str = VERIFICATION_RUN_IDENTITY_SCHEMA

    def __post_init__(self) -> None:
        if self.schema != VERIFICATION_RUN_IDENTITY_SCHEMA:
            raise VerificationIdentityError(
                f"unsupported verification-run schema: {self.schema!r}"
            )
        for field_name in (
            "run_label",
            "checker_profile_id",
            "selection_policy_id",
            "verification_scope",
        ):
            object.__setattr__(self, field_name, _required_text(field_name, getattr(self, field_name)))
        for field_name in (
            "corpus_snapshot_id",
            "source_bundle_version_id",
            "execution_environment_id",
            "capability_profile_identity_id",
            "checker_profile_root",
        ):
            object.__setattr__(self, field_name, _required_hash(field_name, getattr(self, field_name)))

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": self.schema,
            "run_label": self.run_label,
            "corpus_snapshot_id": self.corpus_snapshot_id,
            "source_bundle_version_id": self.source_bundle_version_id,
            "execution_environment_id": self.execution_environment_id,
            "capability_profile_identity_id": self.capability_profile_identity_id,
            "checker_profile_id": self.checker_profile_id,
            "checker_profile_root": self.checker_profile_root,
            "selection_policy_id": self.selection_policy_id,
            "verification_scope": self.verification_scope,
        }

    @property
    def verification_run_id(self) -> str:
        return leaf_hash(_VERIFICATION_RUN_DOMAIN, self.to_canonical_dict())


__all__ = [
    "CAPABILITY_PROFILE_IDENTITY_SCHEMA",
    "CORPUS_SNAPSHOT_IDENTITY_SCHEMA",
    "CORPUS_SOURCE_ENTRY_MANIFEST_SCHEMA",
    "CORPUS_SOURCE_ENTRY_SCHEMA",
    "EXECUTION_ENVIRONMENT_IDENTITY_SCHEMA",
    "VERIFICATION_RUN_IDENTITY_SCHEMA",
    "CapabilityProfileIdentity",
    "CorpusSnapshotIdentity",
    "CorpusSourceEntry",
    "CorpusSourceEntryManifest",
    "ExecutionEnvironmentIdentity",
    "VerificationIdentityError",
    "VerificationRunIdentity",
]
