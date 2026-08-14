"""Typed per-unit disposition rows for a Finland benchmark run."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
import hashlib
from pathlib import Path

from lawvm.core.bench_contract import BenchStatus
from lawvm.contracts import WireValue, to_wire_jsonable
from lawvm.substrate.hashes import is_sha256_identifier
from lawvm.substrate.source import SourceBundleVersion
from lawvm.substrate.verification_identity import (
    CapabilityProfileIdentity,
    CorpusSnapshotIdentity,
    ExecutionEnvironmentIdentity,
    VerificationRunIdentity,
)
from lawvm.substrate.roots import leaf_hash


FINLAND_BENCH_RUN_MANIFEST_SCHEMA = "lawvm.finland_bench_manifest.v3"
FINLAND_BENCH_RUN_MANIFEST_RULE_ID = "fi.bench.run_manifest.v3"
FINLAND_BENCH_VERIFICATION_IDENTITY_SCHEMA = (
    "lawvm.finland_bench_verification_identity.v1"
)
FINLAND_BENCH_VERIFICATION_IDENTITY_RULE_ID = "fi.bench.verification_identity.v1"


class FinlandBenchVerificationIdentityStatus(StrEnum):
    """Evidence status for the passive verification context account."""

    COMPLETE = "complete"
    MISSING = "missing"
    MISMATCH = "mismatch"


class FinlandBenchVerificationIdentityCode(StrEnum):
    """Stable, non-authorizing GB5 identity diagnostics."""

    CONTEXT_NOT_SUPPLIED = "GB5.IDENTITY_CONTEXT_NOT_SUPPLIED"
    CORPUS_SNAPSHOT_MISSING = "GB5.CORPUS_SNAPSHOT_MISSING"
    SOURCE_BUNDLE_MISSING = "GB5.SOURCE_BUNDLE_MISSING"
    EXECUTION_ENVIRONMENT_MISSING = "GB5.EXECUTION_ENVIRONMENT_MISSING"
    CAPABILITY_PROFILE_MISSING = "GB5.CAPABILITY_PROFILE_MISSING"
    CHECKER_PROFILE_MISSING = "GB5.CHECKER_PROFILE_MISSING"
    SELECTION_POLICY_MISSING = "GB5.SELECTION_POLICY_MISSING"
    VERIFICATION_SCOPE_MISSING = "GB5.VERIFICATION_SCOPE_MISSING"
    SELECTION_POLICY_MISMATCH = "GB5.SELECTION_POLICY_MISMATCH"
    CAPABILITY_JURISDICTION_MISMATCH = "GB5.CAPABILITY_JURISDICTION_MISMATCH"
    CHECKER_PROFILE_ROOT_INVALID = "GB5.CHECKER_PROFILE_ROOT_INVALID"


class FinlandBenchVerificationIdentityError(ValueError):
    """Malformed typed input at the passive benchmark identity waist."""


def _identity_text(value: object, field_name: str) -> str:
    if type(value) is not str or not value.strip():
        raise FinlandBenchVerificationIdentityError(
            f"{field_name} must be an exact non-empty string"
        )
    return value.strip()


def _identity_hash(value: object, field_name: str) -> str:
    text = _identity_text(value, field_name)
    if not is_sha256_identifier(text):
        raise FinlandBenchVerificationIdentityError(
            f"{field_name} must be a SHA-256 identity"
        )
    return text if text.startswith("sha256:") else f"sha256:{text}"


@dataclass(frozen=True, slots=True)
class FinlandBenchVerificationIdentityResidual:
    """One retained identity/input discrepancy; never a score or verdict."""

    code: FinlandBenchVerificationIdentityCode
    detail: str
    expected: str | None = None
    actual: str | None = None
    residual_id: str = field(init=False)

    def __post_init__(self) -> None:
        if not isinstance(self.code, FinlandBenchVerificationIdentityCode):
            raise FinlandBenchVerificationIdentityError(
                "identity residual code must be FinlandBenchVerificationIdentityCode"
            )
        object.__setattr__(self, "detail", _identity_text(self.detail, "detail"))
        for field_name in ("expected", "actual"):
            value = getattr(self, field_name)
            if value is not None:
                object.__setattr__(self, field_name, _identity_text(value, field_name))
        object.__setattr__(
            self,
            "residual_id",
            leaf_hash(
                "fi_bench_verification_identity_residual",
                self.to_canonical_dict(include_id=False),
            ),
        )

    def to_canonical_dict(self, *, include_id: bool = True) -> dict[str, WireValue]:
        value: dict[str, WireValue] = {
            "schema": FINLAND_BENCH_VERIFICATION_IDENTITY_SCHEMA,
            "rule_id": FINLAND_BENCH_VERIFICATION_IDENTITY_RULE_ID,
            "code": self.code.value,
            "detail": self.detail,
            "expected": self.expected,
            "actual": self.actual,
        }
        if include_id:
            value["residual_id"] = self.residual_id
        return value


@dataclass(frozen=True, slots=True)
class FinlandBenchVerificationIdentityInputs:
    """Recomputed identity components supplied by their owning producers.

    This carrier contains source/environment/profile objects, not a caller-
    asserted verification-run ID.  The run ID is constructed below from the
    exact component identities and is never accepted as proof.
    """

    corpus_snapshot: CorpusSnapshotIdentity | None
    source_bundle_version: SourceBundleVersion | None
    execution_environment: ExecutionEnvironmentIdentity | None
    capability_profile: CapabilityProfileIdentity | None
    checker_profile_id: str | None
    checker_profile_root: str | None
    selection_policy_id: str | None
    verification_scope: str | None

    def __post_init__(self) -> None:
        typed = (
            ("corpus_snapshot", self.corpus_snapshot, CorpusSnapshotIdentity),
            ("source_bundle_version", self.source_bundle_version, SourceBundleVersion),
            (
                "execution_environment",
                self.execution_environment,
                ExecutionEnvironmentIdentity,
            ),
            ("capability_profile", self.capability_profile, CapabilityProfileIdentity),
        )
        for field_name, value, expected_type in typed:
            if value is not None and type(value) is not expected_type:
                raise FinlandBenchVerificationIdentityError(
                    f"{field_name} must be exactly {expected_type.__name__} or None"
                )
        for field_name, value in (
            ("checker_profile_id", self.checker_profile_id),
            ("checker_profile_root", self.checker_profile_root),
            ("selection_policy_id", self.selection_policy_id),
            ("verification_scope", self.verification_scope),
        ):
            if value is not None and type(value) is not str:
                raise FinlandBenchVerificationIdentityError(
                    f"{field_name} must be an exact string or None"
                )


@dataclass(frozen=True, slots=True)
class FinlandBenchVerificationIdentity:
    """Complete/missing/mismatched passive identity account for one run."""

    run_label: str
    status: FinlandBenchVerificationIdentityStatus
    run_identity: VerificationRunIdentity | None
    residuals: tuple[FinlandBenchVerificationIdentityResidual, ...] = ()
    account_root: str = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "run_label", _identity_text(self.run_label, "run_label"))
        if not isinstance(self.status, FinlandBenchVerificationIdentityStatus):
            raise FinlandBenchVerificationIdentityError(
                "identity status must be FinlandBenchVerificationIdentityStatus"
            )
        if self.run_identity is not None and type(self.run_identity) is not VerificationRunIdentity:
            raise FinlandBenchVerificationIdentityError(
                "run_identity must be exactly VerificationRunIdentity or None"
            )
        if type(self.residuals) is not tuple or any(
            type(item) is not FinlandBenchVerificationIdentityResidual
            for item in self.residuals
        ):
            raise FinlandBenchVerificationIdentityError(
                "residuals must be a tuple of exact identity residuals"
            )
        ordered = tuple(sorted(self.residuals, key=lambda item: item.residual_id))
        object.__setattr__(self, "residuals", ordered)
        if self.status is FinlandBenchVerificationIdentityStatus.COMPLETE:
            if self.run_identity is None or ordered:
                raise FinlandBenchVerificationIdentityError(
                    "complete identity must have a run identity and no residuals"
                )
            if self.run_identity.run_label != self.run_label:
                raise FinlandBenchVerificationIdentityError(
                    "run identity label differs from account label"
                )
        elif not ordered:
            raise FinlandBenchVerificationIdentityError(
                "missing or mismatched identity must retain a diagnostic"
            )
        object.__setattr__(self, "account_root", leaf_hash(
            "fi_bench_verification_identity",
            self.to_canonical_dict(include_root=False),
        ))

    @property
    def verification_run_id(self) -> str | None:
        return None if self.run_identity is None else self.run_identity.verification_run_id

    def to_canonical_dict(self, *, include_root: bool = True) -> dict[str, WireValue]:
        value = _wire_mapping(
            {
                "schema": FINLAND_BENCH_VERIFICATION_IDENTITY_SCHEMA,
                "rule_id": FINLAND_BENCH_VERIFICATION_IDENTITY_RULE_ID,
                "run_label": self.run_label,
                "status": self.status.value,
                "run_identity": (
                    None
                    if self.run_identity is None
                    else self.run_identity.to_canonical_dict()
                ),
                "verification_run_id": self.verification_run_id,
                "residuals": [item.to_canonical_dict() for item in self.residuals],
            },
            path="FinlandBenchVerificationIdentity",
        )
        if include_root:
            value["account_root"] = self.account_root
        return value

    def to_dict(self) -> dict[str, WireValue]:
        return self.to_canonical_dict()


def _missing_identity_residual(
    code: FinlandBenchVerificationIdentityCode,
    detail: str,
) -> FinlandBenchVerificationIdentityResidual:
    return FinlandBenchVerificationIdentityResidual(code=code, detail=detail)


def build_finland_bench_verification_identity(
    *,
    run_label: str,
    inputs: FinlandBenchVerificationIdentityInputs,
) -> FinlandBenchVerificationIdentity:
    """Recompute a passive verification identity from owning typed objects."""

    if type(inputs) is not FinlandBenchVerificationIdentityInputs:
        raise FinlandBenchVerificationIdentityError(
            "inputs must be exactly FinlandBenchVerificationIdentityInputs"
        )
    residuals: list[FinlandBenchVerificationIdentityResidual] = []
    if all(
        value is None
        for value in (
            inputs.corpus_snapshot,
            inputs.source_bundle_version,
            inputs.execution_environment,
            inputs.capability_profile,
            inputs.checker_profile_id,
            inputs.checker_profile_root,
            inputs.selection_policy_id,
            inputs.verification_scope,
        )
    ):
        residuals.append(_missing_identity_residual(
            FinlandBenchVerificationIdentityCode.CONTEXT_NOT_SUPPLIED,
            "no owning verification-identity context was supplied",
        ))
    if inputs.corpus_snapshot is None:
        residuals.append(_missing_identity_residual(
            FinlandBenchVerificationIdentityCode.CORPUS_SNAPSHOT_MISSING,
            "the owning source-entry/corpus snapshot was not supplied",
        ))
    if inputs.source_bundle_version is None:
        residuals.append(_missing_identity_residual(
            FinlandBenchVerificationIdentityCode.SOURCE_BUNDLE_MISSING,
            "the owning source-bundle version was not supplied",
        ))
    if inputs.execution_environment is None:
        residuals.append(_missing_identity_residual(
            FinlandBenchVerificationIdentityCode.EXECUTION_ENVIRONMENT_MISSING,
            "the execution environment identity was not supplied",
        ))
    if inputs.capability_profile is None:
        residuals.append(_missing_identity_residual(
            FinlandBenchVerificationIdentityCode.CAPABILITY_PROFILE_MISSING,
            "the descriptive capability profile identity was not supplied",
        ))
    if inputs.checker_profile_id is None or not inputs.checker_profile_id.strip():
        residuals.append(_missing_identity_residual(
            FinlandBenchVerificationIdentityCode.CHECKER_PROFILE_MISSING,
            "checker_profile_id was not supplied",
        ))
    if inputs.checker_profile_root is None or not inputs.checker_profile_root.strip():
        residuals.append(_missing_identity_residual(
            FinlandBenchVerificationIdentityCode.CHECKER_PROFILE_MISSING,
            "checker_profile_root was not supplied",
        ))
    if inputs.selection_policy_id is None or not inputs.selection_policy_id.strip():
        residuals.append(_missing_identity_residual(
            FinlandBenchVerificationIdentityCode.SELECTION_POLICY_MISSING,
            "selection_policy_id was not supplied",
        ))
    if inputs.verification_scope is None or not inputs.verification_scope.strip():
        residuals.append(_missing_identity_residual(
            FinlandBenchVerificationIdentityCode.VERIFICATION_SCOPE_MISSING,
            "verification_scope was not supplied",
        ))
    if residuals:
        return FinlandBenchVerificationIdentity(
            run_label=run_label,
            status=FinlandBenchVerificationIdentityStatus.MISSING,
            run_identity=None,
            residuals=tuple(residuals),
        )

    assert inputs.corpus_snapshot is not None
    assert inputs.source_bundle_version is not None
    assert inputs.execution_environment is not None
    assert inputs.capability_profile is not None
    assert inputs.checker_profile_id is not None
    assert inputs.checker_profile_root is not None
    assert inputs.selection_policy_id is not None
    assert inputs.verification_scope is not None
    mismatch_residuals: list[FinlandBenchVerificationIdentityResidual] = []
    if inputs.selection_policy_id != inputs.corpus_snapshot.selection_policy_id:
        mismatch_residuals.append(FinlandBenchVerificationIdentityResidual(
            code=FinlandBenchVerificationIdentityCode.SELECTION_POLICY_MISMATCH,
            detail="run selection policy differs from the corpus snapshot policy",
            expected=inputs.corpus_snapshot.selection_policy_id,
            actual=inputs.selection_policy_id,
        ))
    if inputs.capability_profile.jurisdiction != inputs.corpus_snapshot.jurisdiction:
        mismatch_residuals.append(FinlandBenchVerificationIdentityResidual(
            code=FinlandBenchVerificationIdentityCode.CAPABILITY_JURISDICTION_MISMATCH,
            detail="capability jurisdiction differs from the corpus snapshot",
            expected=inputs.corpus_snapshot.jurisdiction,
            actual=inputs.capability_profile.jurisdiction,
        ))
    if not is_sha256_identifier(inputs.checker_profile_root):
        mismatch_residuals.append(FinlandBenchVerificationIdentityResidual(
            code=FinlandBenchVerificationIdentityCode.CHECKER_PROFILE_ROOT_INVALID,
            detail="checker profile root is not a SHA-256 identity",
            actual=inputs.checker_profile_root,
        ))
    if mismatch_residuals:
        return FinlandBenchVerificationIdentity(
            run_label=run_label,
            status=FinlandBenchVerificationIdentityStatus.MISMATCH,
            run_identity=None,
            residuals=tuple(mismatch_residuals),
        )

    run_identity = VerificationRunIdentity(
        run_label=run_label,
        corpus_snapshot_id=inputs.corpus_snapshot.corpus_snapshot_id,
        source_bundle_version_id=inputs.source_bundle_version.source_bundle_version_id,
        execution_environment_id=inputs.execution_environment.execution_environment_id,
        capability_profile_identity_id=inputs.capability_profile.capability_profile_identity_id,
        checker_profile_id=_identity_text(inputs.checker_profile_id, "checker_profile_id"),
        checker_profile_root=_identity_hash(inputs.checker_profile_root, "checker_profile_root"),
        selection_policy_id=_identity_text(inputs.selection_policy_id, "selection_policy_id"),
        verification_scope=_identity_text(inputs.verification_scope, "verification_scope"),
    )
    return FinlandBenchVerificationIdentity(
        run_label=run_label,
        status=FinlandBenchVerificationIdentityStatus.COMPLETE,
        run_identity=run_identity,
    )


@dataclass(frozen=True, slots=True)
class FinlandBenchRunDisposition:
    """One attempted corpus unit and its non-authoritative bench disposition."""

    unit_id: str
    amendment_count: int
    bench_status: BenchStatus
    raw_status: str
    structural_similarity: float | None
    text_similarity: float | None
    elapsed_seconds: float
    replay_elapsed_seconds: float | None = None
    commensurability_status: str = "UNJOINED"
    commensurability_proof_id: str = ""

    def __post_init__(self) -> None:
        if type(self.unit_id) is not str or not self.unit_id.strip():
            raise ValueError("unit_id must be non-empty text")
        if type(self.amendment_count) is not int or self.amendment_count < 0:
            raise ValueError("amendment_count must be a non-negative integer")
        if type(self.bench_status) is not BenchStatus:
            raise TypeError("bench_status must be BenchStatus")
        if type(self.raw_status) is not str or not self.raw_status.strip():
            raise ValueError("raw_status must be non-empty text")
        for field_name in ("structural_similarity", "text_similarity"):
            value = getattr(self, field_name)
            if value is not None and not 0.0 <= value <= 1.0:
                raise ValueError(f"{field_name} must be in [0, 1] or None")
        if self.elapsed_seconds < 0:
            raise ValueError("elapsed_seconds must be non-negative")
        if self.replay_elapsed_seconds is not None and self.replay_elapsed_seconds < 0:
            raise ValueError("replay_elapsed_seconds must be non-negative")
        for field_name in ("commensurability_status", "commensurability_proof_id"):
            if type(getattr(self, field_name)) is not str:
                raise TypeError(f"{field_name} must be text")
        if not self.commensurability_status.strip():
            raise ValueError("commensurability_status must be non-empty")

    def to_dict(self) -> dict[str, WireValue]:
        return _wire_mapping(
            {
                "unit_id": self.unit_id,
                "amendment_count": self.amendment_count,
                "bench_status": self.bench_status.value,
                "raw_status": self.raw_status,
                "structural_similarity": self.structural_similarity,
                "text_similarity": self.text_similarity,
                "elapsed_seconds": self.elapsed_seconds,
                "replay_elapsed_seconds": self.replay_elapsed_seconds,
                "commensurability_status": self.commensurability_status,
                "commensurability_proof_id": self.commensurability_proof_id,
            },
            path="FinlandBenchRunDisposition",
        )


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _source_archive_fingerprint(path: Path) -> str:
    """Return a bounded archive identity without hashing a multi-GB database.

    The Finlex farchive is itself a content-addressed store and can exceed
    several GiB.  A full-byte hash on every benchmark run would turn the
    manifest into a new heavy phase.  The canonical lightweight fingerprint
    is the archive size plus nanosecond mtime, matching the projection
    freshness contract; the algorithm is named in the value so it cannot be
    mistaken for a content digest.
    """

    if not path.exists():
        return ""
    stat = path.stat()
    payload = f"{stat.st_size}:{stat.st_mtime_ns}".encode("ascii")
    return "size_mtime_ns:sha256:" + hashlib.sha256(payload).hexdigest()[:24]


@dataclass(frozen=True, slots=True)
class FinlandBenchRunManifest:
    """Typed identity and complete disposition account for one saved run."""

    label: str
    timestamp: str
    mode: str
    language: str
    corpus_path: str
    selection_as_of: str
    corpus_sha256: str
    lock_sha256: str
    source_archive_path: str
    source_archive_fingerprint: str
    dispositions: tuple[FinlandBenchRunDisposition, ...]
    verification_identity: FinlandBenchVerificationIdentity

    def __post_init__(self) -> None:
        for field_name in (
            "label",
            "timestamp",
            "mode",
            "language",
            "corpus_path",
            "selection_as_of",
        ):
            if type(getattr(self, field_name)) is not str:
                raise TypeError(f"{field_name} must be text")
            if not getattr(self, field_name).strip():
                raise ValueError(f"{field_name} must be non-empty")
        if self.language not in {"fi", "sv"}:
            raise ValueError("language must be fi or sv")
        if type(self.corpus_sha256) is not str or type(self.lock_sha256) is not str:
            raise TypeError("manifest digests must be text")
        for field_name in ("source_archive_path", "source_archive_fingerprint"):
            if type(getattr(self, field_name)) is not str:
                raise TypeError(f"{field_name} must be text")
        if type(self.dispositions) is not tuple or any(
            type(row) is not FinlandBenchRunDisposition for row in self.dispositions
        ):
            raise TypeError("dispositions must be a tuple of typed rows")
        if type(self.verification_identity) is not FinlandBenchVerificationIdentity:
            raise TypeError(
                "verification_identity must be exactly "
                "FinlandBenchVerificationIdentity"
            )
        if self.verification_identity.run_label != self.label:
            raise ValueError(
                "verification identity label must equal benchmark manifest label"
            )
        unit_ids = [row.unit_id for row in self.dispositions]
        if len(unit_ids) != len(set(unit_ids)):
            raise ValueError("benchmark manifest contains duplicate unit IDs")

    def to_dict(self) -> dict[str, WireValue]:
        return _wire_mapping(
            {
                "schema": FINLAND_BENCH_RUN_MANIFEST_SCHEMA,
                "rule_id": FINLAND_BENCH_RUN_MANIFEST_RULE_ID,
                "label": self.label,
                "timestamp": self.timestamp,
                "mode": self.mode,
                "language": self.language,
                "corpus_path": self.corpus_path,
                "selection_as_of": self.selection_as_of,
                "corpus_sha256": self.corpus_sha256,
                "lock_sha256": self.lock_sha256,
                "source_archive_path": self.source_archive_path,
                "source_archive_fingerprint": self.source_archive_fingerprint,
                "unit_count": len(self.dispositions),
                "dispositions": [row.to_dict() for row in self.dispositions],
                "verification_identity": self.verification_identity.to_dict(),
            },
            path="FinlandBenchRunManifest",
        )


def _wire_mapping(value: object, *, path: str) -> dict[str, WireValue]:
    encoded = to_wire_jsonable(value, path=path)
    if type(encoded) is not dict:
        raise TypeError(f"{path} must encode to a mapping")
    return encoded


def build_finland_bench_run_manifest(
    *,
    label: str,
    timestamp: str,
    mode: str,
    language: str,
    corpus_path: str,
    selection_as_of: str,
    source_archive_path: str,
    lock_path: str,
    dispositions: tuple[FinlandBenchRunDisposition, ...],
    verification_identity_inputs: FinlandBenchVerificationIdentityInputs | None = None,
) -> FinlandBenchRunManifest:
    """Build a manifest while preserving explicit missing-file evidence."""

    corpus = Path(corpus_path)
    lock = Path(lock_path)
    archive = Path(source_archive_path)
    identity = build_finland_bench_verification_identity(
        run_label=label,
        inputs=(
            verification_identity_inputs
            if verification_identity_inputs is not None
            else FinlandBenchVerificationIdentityInputs(
                corpus_snapshot=None,
                source_bundle_version=None,
                execution_environment=None,
                capability_profile=None,
                checker_profile_id=None,
                checker_profile_root=None,
                selection_policy_id=None,
                verification_scope=None,
            )
        ),
    )
    return FinlandBenchRunManifest(
        label=label,
        timestamp=timestamp,
        mode=mode,
        language=language,
        corpus_path=corpus_path,
        selection_as_of=selection_as_of,
        corpus_sha256=_sha256_file(corpus) if corpus.is_file() else "",
        lock_sha256=_sha256_file(lock) if lock.is_file() else "",
        source_archive_path=(str(archive.resolve()) if archive.exists() else source_archive_path),
        source_archive_fingerprint=_source_archive_fingerprint(archive),
        dispositions=dispositions,
        verification_identity=identity,
    )


__all__ = (
    "FINLAND_BENCH_RUN_MANIFEST_RULE_ID",
    "FINLAND_BENCH_RUN_MANIFEST_SCHEMA",
    "FINLAND_BENCH_VERIFICATION_IDENTITY_RULE_ID",
    "FINLAND_BENCH_VERIFICATION_IDENTITY_SCHEMA",
    "FinlandBenchVerificationIdentity",
    "FinlandBenchVerificationIdentityCode",
    "FinlandBenchVerificationIdentityError",
    "FinlandBenchVerificationIdentityInputs",
    "FinlandBenchVerificationIdentityResidual",
    "FinlandBenchVerificationIdentityStatus",
    "FinlandBenchRunDisposition",
    "FinlandBenchRunManifest",
    "build_finland_bench_verification_identity",
    "build_finland_bench_run_manifest",
)
