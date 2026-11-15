"""Typed local CAS primitives for complete, inert stage artifacts.

The store is deliberately generic at the byte boundary.  A concrete frontend
owns its payload schema and encoder/decoder; this module owns identity,
complete six-plane roots, integrity, atomic publication, and same-key
determinism.  A loaded artifact is reusable computation, never replay
authority or a portable permit.
"""

from lawvm.substrate.canonical_json import JsonValue
import base64
import fcntl
import hashlib
import json
import os
import tempfile
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import (
    TYPE_CHECKING,
    Generic,
    Literal,
    NamedTuple,
    Protocol,
    TypeAlias,
    TypeVar,
)
from collections.abc import Callable, Mapping

from lawvm.core.determinism_matrix import (
    STAGE_CAS_IDENTITY_EXCLUDED_MANIFEST_FIELDS,
)
from lawvm.core.performance_manifest import PerformanceRunManifest
from lawvm.core.stage_dependency_schema import (
    StageDependencySchema,
    validate_stage_dependency_declaration,
)
if TYPE_CHECKING:
    from lawvm.core.stage_artifact_compare import StageArtifactComparison
    from lawvm.core.stage_reuse_admission import (
        StageReuseAccount,
        StageReuseRequest,
    )

CacheStatus: TypeAlias = Literal["hit", "miss", "rejected"]
STORE_SCHEMA = "lawvm.stage_artifact_store.v1"
IDENTITY_SCHEMA = "lawvm.stage_artifact_identity.v1"
ARTIFACT_SCHEMA = "lawvm.stage_artifact.v1"
RUNTIME_SCHEMA = "lawvm.stage_artifact_runtime.v1"
CONTRADICTION_SCHEMA = "lawvm.stage_artifact_contradiction.internal.v0"  # store-local quarantine record
_QUARANTINE_REASON = "artifact_contradiction"


class StageCacheScope(StrEnum):
    """The explicitly selected lifetime of one stage artifact cache."""

    NONE = "none"
    REQUEST = "request"
    PROCESS = "process"
    SAME_REVISION_DISK = "same_revision_disk"


RuntimeCacheStatus: TypeAlias = Literal["disabled", "hit", "miss", "rejected"]
ParityStatus: TypeAlias = Literal["not_checked", "equivalent", "mismatch"]
ServedResult: TypeAlias = Literal["reference", "cache"]
PayloadT = TypeVar("PayloadT")


def _require_root(name: str, value: str) -> str:
    if type(value) is not str or not value.strip():
        raise ValueError(f"{name} must be a non-empty string")
    return value


def _canonical_json(value: JsonValue) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def _sha256(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class StageArtifactIdentity:
    """Exact identity of one cacheable phase waist."""

    stage_id: str
    stage_schema: str
    implementation_root: str
    semantic_input_root: str
    evidence_binding_root: str
    policy_root: str
    profile_root: str
    dependency_roots: tuple[tuple[str, str], ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, 'stage_id', _require_root("StageArtifactIdentity.stage_id", self.stage_id))
        object.__setattr__(self, 'stage_schema', _require_root("StageArtifactIdentity.stage_schema", self.stage_schema))
        object.__setattr__(self, 'implementation_root', _require_root("StageArtifactIdentity.implementation_root", self.implementation_root))
        object.__setattr__(self, 'semantic_input_root', _require_root("StageArtifactIdentity.semantic_input_root", self.semantic_input_root))
        object.__setattr__(self, 'evidence_binding_root', _require_root("StageArtifactIdentity.evidence_binding_root", self.evidence_binding_root))
        object.__setattr__(self, 'policy_root', _require_root("StageArtifactIdentity.policy_root", self.policy_root))
        object.__setattr__(self, 'profile_root', _require_root("StageArtifactIdentity.profile_root", self.profile_root))
        roots = tuple(self.dependency_roots)
        normalized: list[tuple[str, str]] = []
        seen_roles: set[str] = set()
        for role, root in roots:
            normalized_role = _require_root(
                "StageArtifactIdentity.dependency_roots.role", role
            )
            if normalized_role in seen_roles:
                raise ValueError(
                    "StageArtifactIdentity.dependency_roots roles must be unique"
                )
            seen_roles.add(normalized_role)
            normalized.append(
                (
                    normalized_role,
                    _require_root("StageArtifactIdentity.dependency_roots.root", root),
                )
            )
        object.__setattr__(self, "dependency_roots", tuple(sorted(normalized)))

    def to_wire(self) -> Mapping[str, JsonValue]:
        # This is a fresh JSON-boundary value on every call.  The dataclass
        # itself remains frozen; returning a plain mapping avoids leaking a
        # ``MappingProxyType`` into the JSON encoder.
        return {
            "schema": IDENTITY_SCHEMA,
            "stage_id": self.stage_id,
            "stage_schema": self.stage_schema,
            "implementation_root": self.implementation_root,
            "semantic_input_root": self.semantic_input_root,
            "evidence_binding_root": self.evidence_binding_root,
            "policy_root": self.policy_root,
            "profile_root": self.profile_root,
            "dependency_roots": [
                {"role": role, "root": root}
                for role, root in self.dependency_roots
            ],
        }

    def canonical_bytes(self) -> bytes:
        return _canonical_json(self.to_wire())

    @property
    def digest(self) -> str:
        return _sha256(self.canonical_bytes())


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class StagePlaneRoots:
    """Complete roots for the six LawVM stage planes."""

    value_root: str
    evidence_root: str
    residual_root: str
    finding_root: str
    coverage_root: str
    authority_root: str

    def __post_init__(self) -> None:
        object.__setattr__(self, 'value_root', _require_root("StagePlaneRoots.value_root", self.value_root))
        object.__setattr__(self, 'evidence_root', _require_root("StagePlaneRoots.evidence_root", self.evidence_root))
        object.__setattr__(self, 'residual_root', _require_root("StagePlaneRoots.residual_root", self.residual_root))
        object.__setattr__(self, 'finding_root', _require_root("StagePlaneRoots.finding_root", self.finding_root))
        object.__setattr__(self, 'coverage_root', _require_root("StagePlaneRoots.coverage_root", self.coverage_root))
        object.__setattr__(self, 'authority_root', _require_root("StagePlaneRoots.authority_root", self.authority_root))

    def to_wire(self) -> Mapping[str, str]:
        return {
            "value": self.value_root,
            "evidence": self.evidence_root,
            "residual": self.residual_root,
            "finding": self.finding_root,
            "coverage": self.coverage_root,
            "authority": self.authority_root,
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class StageArtifact:
    """Complete immutable artifact payload for one exact stage identity."""

    identity: StageArtifactIdentity
    payload_schema: str
    payload: bytes
    plane_roots: StagePlaneRoots
    artifact_schema: str = ARTIFACT_SCHEMA

    def __post_init__(self) -> None:
        if self.artifact_schema != ARTIFACT_SCHEMA:
            raise ValueError(f"unsupported artifact schema: {self.artifact_schema!r}")
        _require_root("StageArtifact.payload_schema", self.payload_schema)
        if type(self.payload) is not bytes:
            raise TypeError(
                "StageArtifact.payload must be exact bytes "
                "(copy buffer aliases at the admission boundary; PY-121)"
            )
        if not isinstance(self.identity, StageArtifactIdentity):
            raise TypeError("StageArtifact.identity must be StageArtifactIdentity")
        if not isinstance(self.plane_roots, StagePlaneRoots):
            raise TypeError("StageArtifact.plane_roots must be StagePlaneRoots")

    @property
    def payload_digest(self) -> str:
        return _sha256(self.payload)

    @property
    def key(self) -> str:
        return self.identity.digest

    def to_wire(self) -> Mapping[str, JsonValue]:
        return {
            "store_schema": STORE_SCHEMA,
            "artifact_schema": self.artifact_schema,
            "identity": self.identity.to_wire(),
            "payload_schema": self.payload_schema,
            "payload_digest": self.payload_digest,
            "payload_length": len(self.payload),
            "plane_roots": self.plane_roots.to_wire(),
            "payload_b64": base64.b64encode(self.payload).decode("ascii"),
        }

    def canonical_bytes(self) -> bytes:
        return _canonical_json(self.to_wire())

    @classmethod
    def from_bytes(cls, raw: bytes) -> "StageArtifact":  # pep649-forward-ref: runtime-name / icontract
        """Decode and verify one stored artifact, failing closed on mismatch."""

        if not isinstance(raw, bytes):
            raise TypeError("StageArtifact.from_bytes expects bytes")
        decoded = json.loads(raw.decode("utf-8"))
        if not isinstance(decoded, dict) or decoded.get("store_schema") != STORE_SCHEMA:
            raise ValueError("stage artifact store schema mismatch")
        if decoded.get("artifact_schema") != ARTIFACT_SCHEMA:
            raise ValueError("stage artifact schema mismatch")
        identity_row = decoded.get("identity")
        if not isinstance(identity_row, dict):
            raise ValueError("stage artifact identity is missing")
        dependency_rows = (
            identity_row["dependency_roots"]
            if "dependency_roots" in identity_row
            else []
        )
        if not isinstance(dependency_rows, list):
            raise ValueError("stage artifact dependency_roots must be a list")
        dependencies: list[tuple[str, str]] = []
        for row in dependency_rows:
            if not isinstance(row, dict) or not isinstance(row.get("role"), str) or not isinstance(row.get("root"), str):
                raise ValueError("stage artifact dependency row is malformed")
            dependencies.append((row["role"], row["root"]))
        identity = StageArtifactIdentity(
            stage_id=_wire_string(identity_row, "stage_id"),
            stage_schema=_wire_string(identity_row, "stage_schema"),
            implementation_root=_wire_string(identity_row, "implementation_root"),
            semantic_input_root=_wire_string(identity_row, "semantic_input_root"),
            evidence_binding_root=_wire_string(identity_row, "evidence_binding_root"),
            policy_root=_wire_string(identity_row, "policy_root"),
            profile_root=_wire_string(identity_row, "profile_root"),
            dependency_roots=tuple(dependencies),
        )
        if identity_row.get("schema") != IDENTITY_SCHEMA:
            raise ValueError("stage artifact identity schema mismatch")
        plane_row = decoded.get("plane_roots")
        if not isinstance(plane_row, dict):
            raise ValueError("stage artifact plane_roots is missing")
        plane_roots = StagePlaneRoots(
            value_root=_wire_string(plane_row, "value"),
            evidence_root=_wire_string(plane_row, "evidence"),
            residual_root=_wire_string(plane_row, "residual"),
            finding_root=_wire_string(plane_row, "finding"),
            coverage_root=_wire_string(plane_row, "coverage"),
            authority_root=_wire_string(plane_row, "authority"),
        )
        payload_b64 = decoded.get("payload_b64")
        payload_schema = decoded.get("payload_schema")
        payload_digest = decoded.get("payload_digest")
        payload_length = decoded.get("payload_length")
        if not isinstance(payload_b64, str) or not isinstance(payload_schema, str):
            raise ValueError("stage artifact payload fields are malformed")
        if (
            not isinstance(payload_digest, str)
            or type(payload_length) is not int
            or payload_length < 0
        ):
            raise ValueError("stage artifact payload integrity fields are malformed")
        try:
            payload = base64.b64decode(payload_b64.encode("ascii"), validate=True)
        except (ValueError, UnicodeEncodeError) as exc:
            raise ValueError("stage artifact payload is not valid base64") from exc
        if len(payload) != payload_length or _sha256(payload) != payload_digest:
            raise ValueError("stage artifact payload digest/length mismatch")
        artifact = cls(
            identity=identity,
            payload_schema=payload_schema,
            payload=payload,
            plane_roots=plane_roots,
        )
        if _canonical_json(artifact.to_wire()) != raw:
            raise ValueError("stage artifact is not in canonical encoding")
        return artifact


@dataclass(frozen=True, slots=True, match_args=False)
class CacheExplanation:
    """Typed observable outcome of one local-CAS read."""

    status: CacheStatus
    key: str
    reason: str
    artifact: StageArtifact | None = None

    def __post_init__(self) -> None:
        if self.status == "hit" and self.artifact is None:
            raise ValueError("cache hit must carry an artifact")
        if self.status != "hit" and self.artifact is not None:
            raise ValueError("cache miss/reject must not carry an artifact")
        _require_root("CacheExplanation.key", self.key)
        _require_root("CacheExplanation.reason", self.reason)


class _ReadCacheResult(NamedTuple):
    explanation: CacheExplanation | None
    artifact: StageArtifact | None
    prior_explanation: CacheExplanation | None


class StageArtifactDeterminismError(RuntimeError):
    """Raised when one exact key produces different complete artifacts."""


def _wire_string(row: Mapping[str, JsonValue], key: str) -> str:
    value = row.get(key)
    if not isinstance(value, str):
        raise ValueError(f"stage artifact field {key!r} must be a string")
    return value


def _require_contradiction(first: StageArtifact, second: StageArtifact) -> None:
    from lawvm.core.stage_artifact_compare import compare_stage_artifacts

    if first.identity != second.identity:
        raise ValueError("contradiction artifacts must have the same identity")
    if compare_stage_artifacts(first, second).equivalent:
        raise ValueError("contradiction requires different complete artifacts")


def _contradiction_bytes(first: StageArtifact, second: StageArtifact) -> bytes:
    # Receive existing canonical artifacts rather than trusting their caches.
    first_raw, second_raw = first.canonical_bytes(), second.canonical_bytes()
    _require_contradiction(StageArtifact.from_bytes(first_raw), StageArtifact.from_bytes(second_raw))
    return _canonical_json({
        "schema": CONTRADICTION_SCHEMA,
        "first": base64.b64encode(first_raw).decode("ascii"),
        "second": base64.b64encode(second_raw).decode("ascii"),
    })


def _receive_contradiction(raw: bytes, identity: StageArtifactIdentity) -> None:
    row = json.loads(raw)
    if type(row) is not dict or set(row) != {"schema", "first", "second"}:
        raise ValueError("invalid contradiction fields")
    if row["schema"] != CONTRADICTION_SCHEMA:
        raise ValueError("invalid contradiction schema")
    if type(row["first"]) is not str or type(row["second"]) is not str:
        raise ValueError("contradiction artifacts must be encoded strings")
    first_raw = base64.b64decode(row["first"], validate=True)
    second_raw = base64.b64decode(row["second"], validate=True)
    first = StageArtifact.from_bytes(first_raw)
    second = StageArtifact.from_bytes(second_raw)
    if first.identity != identity or second.identity != identity:
        raise ValueError("contradiction identity mismatch")
    _require_contradiction(first, second)
    canonical = _canonical_json({
        "schema": CONTRADICTION_SCHEMA,
        "first": base64.b64encode(first_raw).decode("ascii"),
        "second": base64.b64encode(second_raw).decode("ascii"),
    })
    if canonical != raw:
        raise ValueError("noncanonical contradiction encoding")


def _fsync_directory(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _durable_mkdir(path: Path) -> None:
    missing = []
    current = path
    while not current.exists():
        missing.append(current)
        current = current.parent
    for directory in reversed(missing):
        directory.mkdir(exist_ok=True)
        _fsync_directory(directory.parent)


class LocalStageArtifactStore:
    """Atomic local manifest store for verified immutable stage artifacts."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.manifests = self.root / "manifests"
        self.locks = self.root / "locks"
        self.tmp = self.root / "tmp"
        self.quarantine = self.root / "quarantine"

    def _path(self, key: str) -> Path:
        _require_root("stage artifact key", key)
        return self.manifests / f"{key}.json"

    @contextmanager
    def _publication_lock(self, key: str):
        """Serialize same-key admission, publication and contradiction recording.

        The lock file is a stable per-key inode.  ``flock`` is advisory, but
        all writers in this store use it; the final ``os.replace`` remains the
        atomic publication boundary. Reads admitted before a contradiction
        are in flight; subsequent reads observe its absorbing exclusion.
        """

        _durable_mkdir(self.locks)
        lock_path = self.locks / f"{key}.lock"
        with lock_path.open("a+b") as handle:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)

    def read(self, identity: StageArtifactIdentity) -> CacheExplanation:
        """Read one exact key; corruption is a typed rejection, never a hit."""

        with self._publication_lock(identity.digest):
            return self._quarantine_rejection_locked(identity) or self._read_locked(identity)

    def _quarantine_rejection_locked(
        self, identity: StageArtifactIdentity,
    ) -> CacheExplanation | None:
        try:
            raw = (self.quarantine / f"{identity.digest}.json").read_bytes()
        except FileNotFoundError:
            return None
        except OSError as exc:
            return CacheExplanation("rejected", identity.digest, f"{_QUARANTINE_REASON}:read_error:{type(exc).__name__}")
        try:
            _receive_contradiction(raw, identity)
        except (UnicodeError, ValueError, TypeError) as exc:
            return CacheExplanation("rejected", identity.digest, f"{_QUARANTINE_REASON}:invalid:{type(exc).__name__}")
        return CacheExplanation("rejected", identity.digest, _QUARANTINE_REASON)

    def _read_locked(self, identity: StageArtifactIdentity) -> CacheExplanation:
        path = self._path(identity.digest)
        try:
            raw = path.read_bytes()
        except FileNotFoundError:
            return CacheExplanation("miss", identity.digest, "artifact_not_present")
        except OSError as exc:
            return CacheExplanation("rejected", identity.digest, f"artifact_read_error:{type(exc).__name__}")
        try:
            artifact = StageArtifact.from_bytes(raw)
        except (UnicodeError, ValueError, TypeError, json.JSONDecodeError) as exc:
            return CacheExplanation("rejected", identity.digest, f"artifact_invalid:{type(exc).__name__}")
        if artifact.identity.digest != identity.digest or artifact.identity != identity:
            return CacheExplanation("rejected", identity.digest, "identity_mismatch")
        return CacheExplanation("hit", identity.digest, "artifact_verified", artifact)

    def _record_contradiction_locked(
        self, first: StageArtifact, encoded: bytes,
    ) -> None:
        rejection = self._quarantine_rejection_locked(first.identity)
        if rejection is not None:
            if rejection.reason != _QUARANTINE_REASON:
                raise StageArtifactDeterminismError(rejection.reason)
        else:
            _durable_mkdir(self.quarantine)
            _durable_mkdir(self.tmp)
            path = self.quarantine / f"{first.identity.digest}.json"
            self._publish_locked(first, path, encoded)
        # Another process may have created an ancestor but not yet synced
        # its directory entry, or failed after replacing the first pair.
        # Every successful observation completes the barrier without rewriting it.
        for parent in self.quarantine.parents:
            _fsync_directory(parent)
        _fsync_directory(self.quarantine)

    def record_contradiction(self, first: StageArtifact, second: StageArtifact) -> None:
        """Retain the first complete contradiction; never choose a winner."""
        encoded = _contradiction_bytes(first, second)
        with self._publication_lock(first.identity.digest):
            self._record_contradiction_locked(first, encoded)

    def _publish_locked(
        self,
        artifact: StageArtifact,
        path: Path,
        encoded: bytes,
    ) -> Path:
        fd, temporary_name = tempfile.mkstemp(
            prefix=f"{artifact.identity.digest}.", suffix=".tmp", dir=self.tmp
        )
        temporary = Path(temporary_name)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(encoded)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, path)
        finally:
            try:
                temporary.unlink()
            except FileNotFoundError:
                pass
        return path

    def write(self, artifact: StageArtifact) -> Path:
        """Publish an artifact atomically after deterministic self-validation."""

        expected_key = artifact.identity.digest
        path = self._path(expected_key)
        _durable_mkdir(self.manifests)
        _durable_mkdir(self.tmp)
        encoded = artifact.canonical_bytes()
        with self._publication_lock(expected_key):
            # Re-check after taking the lock.  This is the determinism gate
            # that makes concurrent same-key writers unable to silently pick
            # whichever result happened to publish last.
            rejection = self._quarantine_rejection_locked(artifact.identity)
            if rejection is not None:
                raise StageArtifactDeterminismError(rejection.reason)
            existing = self._read_locked(artifact.identity)
            if existing.status == "hit":
                if existing.artifact is None:
                    raise ValueError("cache hit must carry an artifact")
                if existing.artifact.canonical_bytes() != encoded:
                    self._record_contradiction_locked(
                        existing.artifact,
                        _contradiction_bytes(existing.artifact, artifact),
                    )
                    # Keep the comparison import local: the comparator owns a
                    # typed view over this envelope and imports ``StageArtifact``
                    # from this module.
                    from lawvm.core.stage_artifact_compare import (
                        compare_stage_artifacts,
                    )

                    comparison = compare_stage_artifacts(existing.artifact, artifact)
                    fields = ",".join(
                        mismatch.field for mismatch in comparison.mismatches
                    )
                    raise StageArtifactDeterminismError(
                        "same stage key produced different artifact: "
                        f"{expected_key} ({fields or 'canonical_bytes'})"
                    )
                return path
            return self._publish_locked(artifact, path, encoded)

    def repair_rejected(
        self,
        artifact: StageArtifact,
        observed: CacheExplanation,
    ) -> Path:
        """Repair a semantically rejected record without hiding races."""

        expected_key = artifact.identity.digest
        path = self._path(expected_key)
        _durable_mkdir(self.manifests)
        _durable_mkdir(self.tmp)
        encoded = artifact.canonical_bytes()
        observed_bytes = (
            observed.artifact.canonical_bytes()
            if observed.status == "hit" and observed.artifact is not None
            else None
        )
        with self._publication_lock(expected_key):
            rejection = self._quarantine_rejection_locked(artifact.identity)
            if rejection is not None:
                raise StageArtifactDeterminismError(rejection.reason)
            current = self._read_locked(artifact.identity)
            if current.status == "hit":
                if current.artifact is None:
                    raise ValueError("cache hit must carry an artifact")
                current_bytes = current.artifact.canonical_bytes()
                if current_bytes == encoded:
                    return path
                if observed_bytes is None or current_bytes != observed_bytes:
                    self._record_contradiction_locked(
                        current.artifact,
                        _contradiction_bytes(current.artifact, artifact),
                    )
                    raise StageArtifactDeterminismError(
                        "stage artifact changed while rejected record was being repaired: "
                        f"{expected_key}"
                    )
            return self._publish_locked(artifact, path, encoded)

    def explain(self, identity: StageArtifactIdentity) -> CacheExplanation:
        """Stable alias for tooling and future ``lawvm cache explain`` wiring."""

        return self.read(identity)


class StagePayloadCodec(Protocol[PayloadT]):
    """Explicit serializer/decoder for one typed stage payload."""

    @property
    def payload_schema(self) -> str: ...

    def encode(self, value: PayloadT) -> bytes:
        """Encode a validated payload deterministically."""

    def decode(self, raw: bytes) -> PayloadT:
        """Decode one payload, failing closed on malformed bytes."""

    def validate(self, value: PayloadT) -> None:
        """Validate the typed payload's local semantic shape."""


class StageArtifactComparator(Protocol):
    """Complete-envelope comparator supplied by the owning phase."""

    def __call__(  # pep649-forward-ref: import cycle with stage_artifact_compare
        self,
        expected: StageArtifact,
        actual: StageArtifact,
    ) -> "StageArtifactComparison":  # pep649-forward-ref: import cycle with stage_artifact_compare
        """Return every parity difference, not only the first one."""


class StageArtifactCache(Protocol):
    """Minimal cache seam used by the reference-gated runtime."""

    def read(self, identity: StageArtifactIdentity) -> CacheExplanation:
        """Read one exact identity without granting authority."""

    def write(self, artifact: StageArtifact) -> Path | None:
        """Publish one complete artifact atomically or deterministically."""

    def record_contradiction(self, first: StageArtifact, second: StageArtifact) -> None:
        """Persist an absorbing exclusion with both complete artifacts."""

    def repair_rejected(
        self,
        artifact: StageArtifact,
        observed: CacheExplanation,
    ) -> Path | None:
        """Replace a record rejected by the caller's typed validator."""


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class StageSpec(Generic[PayloadT]):
    """Registration contract for one cacheable compiler waist.

    The spec is deliberately a registry record rather than a decorator.  It
    names the input/output schemas, all identity roots, cache lifetime, and
    the typed hooks needed to validate and compare a complete six-plane
    artifact.  The hooks are runtime configuration; none is serialized into a
    manifest or persisted in the local CAS.

    ``dependency_schema`` is the stage-owned closed set of dependency roles.
    ``dependency_roots`` is the caller's binding for those roles and is
    validated against the schema at construction; omitting a required role
    fails closed.  Cache serving additionally requires a positive
    :class:`~lawvm.core.stage_reuse_admission.StageReuseDecision` for an
    active :class:`~lawvm.core.stage_reuse_admission.StageReuseRequest`.
    """

    stage_id: str
    stage_schema: str
    input_schema: str
    output_schema: str
    implementation_root: str
    semantic_input_root: str
    evidence_binding_root: str
    policy_root: str
    profile_root: str
    dependency_schema: StageDependencySchema
    dependency_roots: tuple[tuple[str, str], ...]
    cache_scope: StageCacheScope
    authority_revalidation_required: bool
    codec: StagePayloadCodec[PayloadT]
    validator: Callable[[StageArtifact], None]
    comparator: StageArtifactComparator

    def __post_init__(self) -> None:
        object.__setattr__(self, 'stage_id',
            _require_root("StageSpec.stage_id", self.stage_id),
        )
        object.__setattr__(self, 'stage_schema',
            _require_root("StageSpec.stage_schema", self.stage_schema),
        )
        object.__setattr__(self, 'input_schema',
            _require_root("StageSpec.input_schema", self.input_schema),
        )
        object.__setattr__(self, 'output_schema',
            _require_root("StageSpec.output_schema", self.output_schema),
        )
        object.__setattr__(self, 'implementation_root',
            _require_root("StageSpec.implementation_root", self.implementation_root),
        )
        object.__setattr__(self, 'semantic_input_root',
            _require_root("StageSpec.semantic_input_root", self.semantic_input_root),
        )
        object.__setattr__(self, 'evidence_binding_root',
            _require_root("StageSpec.evidence_binding_root", self.evidence_binding_root),
        )
        object.__setattr__(self, 'policy_root',
            _require_root("StageSpec.policy_root", self.policy_root),
        )
        object.__setattr__(self, 'profile_root',
            _require_root("StageSpec.profile_root", self.profile_root),
        )
        if type(self.dependency_schema) is not StageDependencySchema:
            raise TypeError(
                "StageSpec.dependency_schema must be StageDependencySchema"
            )
        if self.dependency_schema.stage_id != self.stage_id:
            raise ValueError(
                "StageSpec.dependency_schema.stage_id must equal StageSpec.stage_id"
            )
        if not isinstance(self.cache_scope, StageCacheScope):
            raise TypeError("StageSpec.cache_scope must be StageCacheScope")
        if type(self.authority_revalidation_required) is not bool:
            raise TypeError("StageSpec.authority_revalidation_required must be bool")
        completeness = validate_stage_dependency_declaration(
            self.dependency_schema,
            tuple(self.dependency_roots),
        )
        object.__setattr__(self, "dependency_roots", completeness.roots)
        payload_schema = self.codec.payload_schema
        if type(payload_schema) is not str or not payload_schema.strip():
            raise ValueError("StageSpec.codec.payload_schema must be non-empty text")
        if payload_schema != self.output_schema:
            raise ValueError(
                "StageSpec.output_schema must equal StageSpec.codec.payload_schema"
            )
        if not callable(self.validator) or not callable(self.comparator):
            raise TypeError("StageSpec.validator and comparator must be callable")

    def identity_for(self, manifest: PerformanceRunManifest) -> StageArtifactIdentity:
        """Build a same-revision identity without including worker/process data.

        Ambient manifest fields excluded from the identity key are owned by
        ``lawvm.core.determinism_matrix`` for ``stage.cas_identity``
        (``STAGE_CAS_IDENTITY_EXCLUDED_MANIFEST_FIELDS``). Under the current
        quarantine those exclusions are ambient residuals, not proven
        irrelevance; :func:`~lawvm.core.determinism_matrix.stage_cas_ambient_residual_guard`
        must run on the production path before a residual-free assurance claim.
        """

        if not isinstance(manifest, PerformanceRunManifest):
            raise TypeError("StageSpec.identity_for expects PerformanceRunManifest")
        # Keep the exclusion set load-bearing so a matrix/edit drift fails loud
        # at import/use rather than silently widening identity.
        if not STAGE_CAS_IDENTITY_EXCLUDED_MANIFEST_FIELDS:
            raise RuntimeError(
                "stage CAS identity exclusion set from determinism_matrix is empty"
            )
        dependencies = list(self.dependency_roots)
        manifest_roots = [
            ("manifest.repository_tree", manifest.repository_tree_root),
            ("manifest.git_commit", manifest.git_commit),
            ("manifest.dirty_diff", manifest.dirty_diff_root),
            ("manifest.dependency_lock", manifest.dependency_lock_root),
            ("manifest.python_abi", manifest.python_abi),
            ("manifest.source_bundle", manifest.source_bundle_root),
        ]
        manifest_roots.extend(
            (f"manifest.stage_profile.{name}", root)
            for name, root in manifest.stage_profile_roots
        )
        manifest_roots.extend(
            (f"manifest.policy.{name}", root) for name, root in manifest.policy_roots
        )
        manifest_roots.extend(
            (f"manifest.registry.{name}", root)
            for name, root in manifest.registry_roots
        )
        dependencies.extend(manifest_roots)
        return StageArtifactIdentity(
            stage_id=self.stage_id,
            # Input/output schema ids are identity-bearing.  Keeping them in
            # the canonical stage-schema field avoids widening the v1 envelope
            # while ensuring an input-schema change cannot hit an old result.
            stage_schema=(
                f"{self.stage_schema}|input:{self.input_schema}|output:{self.output_schema}"
            ),
            implementation_root=self.implementation_root,
            semantic_input_root=self.semantic_input_root,
            evidence_binding_root=self.evidence_binding_root,
            policy_root=self.policy_root,
            profile_root=self.profile_root,
            dependency_roots=tuple(dependencies),
        )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class StageRunMetrics:
    """Per-run accounting for cache behavior and reference parity."""

    cache_scope: StageCacheScope
    cache_status: RuntimeCacheStatus
    reference_runs: int
    cache_reads: int
    cache_writes: int
    parity_checks: int
    parity_status: ParityStatus
    retained_bytes: int
    served_result: ServedResult = "reference"

    def __post_init__(self) -> None:
        if not isinstance(self.cache_scope, StageCacheScope):
            raise TypeError("StageRunMetrics.cache_scope must be StageCacheScope")
        if self.cache_status not in {"disabled", "hit", "miss", "rejected"}:
            raise ValueError("StageRunMetrics.cache_status is invalid")
        if self.parity_status not in {"not_checked", "equivalent", "mismatch"}:
            raise ValueError("StageRunMetrics.parity_status is invalid")
        if self.served_result not in {"reference", "cache"}:
            raise ValueError("StageRunMetrics.served_result is invalid")
        value = self.reference_runs
        if isinstance(value, bool) or type(value) is not int or value < 0:
            raise ValueError("StageRunMetrics.reference_runs must be non-negative")
        value = self.cache_reads
        if isinstance(value, bool) or type(value) is not int or value < 0:
            raise ValueError("StageRunMetrics.cache_reads must be non-negative")
        value = self.cache_writes
        if isinstance(value, bool) or type(value) is not int or value < 0:
            raise ValueError("StageRunMetrics.cache_writes must be non-negative")
        value = self.parity_checks
        if isinstance(value, bool) or type(value) is not int or value < 0:
            raise ValueError("StageRunMetrics.parity_checks must be non-negative")
        value = self.retained_bytes
        if isinstance(value, bool) or type(value) is not int or value < 0:
            raise ValueError("StageRunMetrics.retained_bytes must be non-negative")
        if self.served_result == "reference" and self.reference_runs != 1:
            raise ValueError(
                "reference-served StageRunMetrics.reference_runs must be exactly one"
            )
        if self.served_result == "cache":
            if self.reference_runs != 0:
                raise ValueError(
                    "cache-served StageRunMetrics.reference_runs must be zero"
                )
            if self.cache_status != "hit":
                raise ValueError("cache-served metrics require a cache hit")
            if self.cache_reads != 1 or self.cache_writes != 0:
                raise ValueError(
                    "cache-served metrics require one read and no write"
                )
            if self.parity_status != "not_checked" or self.parity_checks:
                raise ValueError("cache-served metrics cannot claim reference parity")
        if self.cache_status == "disabled" and self.cache_reads:
            raise ValueError("disabled cache cannot report a read")
        if self.parity_status == "not_checked" and self.parity_checks:
            raise ValueError("unchecked parity cannot report a parity check")
        if self.parity_status != "not_checked" and self.parity_checks != 1:
            raise ValueError("checked parity must report exactly one parity check")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class StageRuntimeTotals:
    """Monotone aggregate counters for one runtime instance."""

    runs: int
    reference_runs: int
    cache_reads: int
    cache_hits: int
    cache_misses: int
    cache_rejections: int
    cache_writes: int
    parity_checks: int
    parity_mismatches: int
    retained_bytes: int
    cache_served: int = 0

    def __post_init__(self) -> None:
        value = self.runs
        if isinstance(value, bool) or type(value) is not int or value < 0:
            raise ValueError("StageRuntimeTotals.runs must be non-negative")
        value = self.reference_runs
        if isinstance(value, bool) or type(value) is not int or value < 0:
            raise ValueError("StageRuntimeTotals.reference_runs must be non-negative")
        value = self.cache_reads
        if isinstance(value, bool) or type(value) is not int or value < 0:
            raise ValueError("StageRuntimeTotals.cache_reads must be non-negative")
        value = self.cache_hits
        if isinstance(value, bool) or type(value) is not int or value < 0:
            raise ValueError("StageRuntimeTotals.cache_hits must be non-negative")
        value = self.cache_misses
        if isinstance(value, bool) or type(value) is not int or value < 0:
            raise ValueError("StageRuntimeTotals.cache_misses must be non-negative")
        value = self.cache_rejections
        if isinstance(value, bool) or type(value) is not int or value < 0:
            raise ValueError("StageRuntimeTotals.cache_rejections must be non-negative")
        value = self.cache_writes
        if isinstance(value, bool) or type(value) is not int or value < 0:
            raise ValueError("StageRuntimeTotals.cache_writes must be non-negative")
        value = self.parity_checks
        if isinstance(value, bool) or type(value) is not int or value < 0:
            raise ValueError("StageRuntimeTotals.parity_checks must be non-negative")
        value = self.parity_mismatches
        if isinstance(value, bool) or type(value) is not int or value < 0:
            raise ValueError("StageRuntimeTotals.parity_mismatches must be non-negative")
        value = self.retained_bytes
        if isinstance(value, bool) or type(value) is not int or value < 0:
            raise ValueError("StageRuntimeTotals.retained_bytes must be non-negative")
        value = self.cache_served
        if isinstance(value, bool) or type(value) is not int or value < 0:
            raise ValueError("StageRuntimeTotals.cache_served must be non-negative")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class StageRunResult:
    """Reference result plus the complete cache/parity account."""

    identity: StageArtifactIdentity
    artifact: StageArtifact
    cache_explanation: CacheExplanation | None
    comparison: "StageArtifactComparison | None"  # pep649-forward-ref: import cycle with stage_artifact_compare
    metrics: StageRunMetrics
    served_result: ServedResult = "reference"
    reuse_account: "StageReuseAccount | None" = None  # pep649-forward-ref: import cycle with stage_reuse_admission

    def __post_init__(self) -> None:
        from lawvm.core.stage_reuse_admission import (
            StageReuseAccount as reuse_account_cls,
            decision_admits_serve,
        )

        if self.artifact.identity != self.identity:
            raise ValueError("StageRunResult artifact identity does not match result identity")
        if self.served_result not in {"reference", "cache"}:
            raise ValueError("StageRunResult.served_result is invalid")
        if self.metrics.served_result != self.served_result:
            raise ValueError("StageRunResult served result disagrees with metrics")
        if self.served_result == "cache" and self.comparison is not None:
            raise ValueError("cache-served result cannot carry reference parity")
        if self.served_result == "cache":
            if self.reuse_account is None:
                raise ValueError("cache-served result requires a StageReuseAccount")
            if not decision_admits_serve(
                self.reuse_account.decision, self.reuse_account.request
            ):
                raise ValueError(
                    "cache-served result requires a positive StageReuseDecision "
                    "bound to the active request"
                )
        if self.reuse_account is not None and type(self.reuse_account) is not reuse_account_cls:
            raise TypeError("StageRunResult.reuse_account must be StageReuseAccount")
        if self.comparison is None and self.metrics.parity_status != "not_checked":
            raise ValueError("checked parity requires a comparison")
        if self.comparison is not None:
            expected_status: ParityStatus = (
                "equivalent" if self.comparison.equivalent else "mismatch"
            )
            if self.metrics.parity_status != expected_status:
                raise ValueError("StageRunResult parity status disagrees with comparison")


@dataclass(slots=True, match_args=False)
class _MutableStageRuntimeTotals:
    runs: int = 0
    reference_runs: int = 0
    cache_reads: int = 0
    cache_hits: int = 0
    cache_misses: int = 0
    cache_rejections: int = 0
    cache_writes: int = 0
    parity_checks: int = 0
    parity_mismatches: int = 0
    retained_bytes: int = 0
    cache_served: int = 0


class StageAuthorityRevalidationRequired(RuntimeError):
    """Raised when a stage marked authority-sensitive has no admission probe."""


class StageAuthorityRevalidationError(RuntimeError):
    """Typed rejection from the current exact-subject/state admission probe."""


class StageRuntime(Generic[PayloadT]):
    """Reference-gated exact stage runtime.

    The default path validates a would-be cache hit, recomputes the reference
    stage, compares complete artifacts, and returns the reference artifact.
    Serving a cached artifact requires an explicit :class:`StageReuseRequest`
    that yields a positive :class:`~lawvm.core.stage_reuse_admission.StageReuseDecision`
    bound to that request.  Reuse admission is inert and never grants
    legal-state authority.  A mismatch remains visible in ``StageRunResult``;
    it cannot silently alter legal state.  Cache misses and rejected records
    likewise cannot alter the reference result.
    """

    def __init__(
        self,
        spec: StageSpec[PayloadT],
        manifest: PerformanceRunManifest,
        *,
        disk_store: StageArtifactCache | None = None,
        memory_store: StageArtifactCache | None = None,
    ) -> None:
        if not isinstance(spec, StageSpec):
            raise TypeError("StageRuntime.spec must be StageSpec")
        if not isinstance(manifest, PerformanceRunManifest):
            raise TypeError("StageRuntime.manifest must be PerformanceRunManifest")
        self.spec = spec
        self.manifest = manifest
        self.identity = spec.identity_for(manifest)
        if spec.cache_scope is StageCacheScope.SAME_REVISION_DISK:
            if disk_store is None:
                raise ValueError(
                    "same_revision_disk StageSpec requires an injected disk_store"
                )
            self._store = disk_store
        elif spec.cache_scope in {StageCacheScope.REQUEST, StageCacheScope.PROCESS}:
            self._store = memory_store or InMemoryStageArtifactStore()
        else:
            self._store = None
        self._totals = _MutableStageRuntimeTotals()

    def _validate_artifact(self, artifact: StageArtifact) -> None:
        if not isinstance(artifact, StageArtifact):
            raise TypeError("stage builder must return StageArtifact")
        if artifact.identity != self.identity:
            raise ValueError("stage artifact identity does not match StageSpec inputs")
        if artifact.payload_schema != self.spec.output_schema:
            raise ValueError("stage artifact payload schema does not match StageSpec")
        decoded = self.spec.codec.decode(artifact.payload)
        self.spec.codec.validate(decoded)
        encoded = self.spec.codec.encode(decoded)
        if type(encoded) is not bytes:
            raise TypeError("StageSpec.codec.encode must return bytes")
        if encoded != artifact.payload:
            raise ValueError("stage payload is not in canonical codec encoding")
        self.spec.validator(artifact)

    def _authority_check(
        self,
        artifact: StageArtifact,
        revalidator: Callable[[StageArtifact], None] | None,
    ) -> None:
        if not self.spec.authority_revalidation_required:
            return
        if revalidator is None:
            raise StageAuthorityRevalidationRequired(
                f"stage {self.spec.stage_id!r} requires current authority revalidation"
            )
        revalidator(artifact)

    def _read_cache(
        self,
        revalidator: Callable[[StageArtifact], None] | None,
    ) -> _ReadCacheResult:
        if self._store is None:
            return _ReadCacheResult(None, None, None)
        explanation = self._store.read(self.identity)
        if explanation.status != "hit":
            return _ReadCacheResult(explanation, None, explanation)
        if explanation.artifact is None:
            raise ValueError("cache hit must carry an artifact")
        try:
            self._validate_artifact(explanation.artifact)
            self._authority_check(explanation.artifact, revalidator)
        except (
            UnicodeError,
            ValueError,
            TypeError,
            StageAuthorityRevalidationError,
        ) as exc:
            return _ReadCacheResult(
                CacheExplanation(
                    "rejected",
                    self.identity.digest,
                    f"artifact_validation:{type(exc).__name__}",
                ),
                None,
                explanation,
            )
        return _ReadCacheResult(explanation, explanation.artifact, explanation)

    def explain(
        self,
        *,
        authority_revalidator: Callable[[StageArtifact], None] | None = None,
    ) -> CacheExplanation | None:
        """Explain the exact envelope/validator state without building it."""

        explanation, _, _ = self._read_cache(authority_revalidator)
        return explanation

    def run(
        self,
        reference_builder: Callable[[], StageArtifact],
        *,
        authority_revalidator: Callable[[StageArtifact], None] | None = None,
        reuse_request: "StageReuseRequest | None" = None,  # pep649-forward-ref: import cycle with stage_reuse_admission
    ) -> StageRunResult:
        """Run one stage and return a reference or positively admitted cache.

        Cache serving is opt-in via ``reuse_request``.  The runtime evaluates
        that request against the candidate and serves only when
        :func:`~lawvm.core.stage_reuse_admission.decision_admits_serve` is
        true.  Reject/unchecked dispositions fall through to the reference
        path; exceptions from the reuse checker are protocol failures and
        are not converted into serve/reject semantics.  A cache hit is never
        served merely because its envelope or authority assessment decoded
        successfully.
        """

        if not callable(reference_builder):
            raise TypeError("StageRuntime.run expects a callable reference_builder")
        from lawvm.core.stage_reuse_admission import (
            StageReuseError,
            StageReuseRequest as reuse_request_cls,
            account_stage_reuse,
            decision_admits_serve,
        )

        if reuse_request is not None and type(reuse_request) is not reuse_request_cls:
            raise TypeError("StageRuntime.run reuse_request must be StageReuseRequest")
        if reuse_request is not None and reuse_request.artifact_identity != self.identity:
            raise StageReuseError(
                "StageReuseRequest.artifact_identity must equal the active StageRuntime identity"
            )
        if (
            reuse_request is not None
            and reuse_request.dependency_schema != self.spec.dependency_schema
        ):
            raise StageReuseError(
                "StageReuseRequest.dependency_schema must equal StageSpec.dependency_schema"
            )
        cache_explanation, cached, observed = self._read_cache(authority_revalidator)
        cache_status: RuntimeCacheStatus = (
            "disabled" if cache_explanation is None else cache_explanation.status
        )
        reuse_account = None

        from lawvm.core.determinism_matrix import stage_cas_ambient_residual_guard

        # Live ambient residual guard (ambient-identity quarantine): identity exclusions are
        # ambient_residual, not proven_irrelevant. Always account them on the
        # production path so the guard cannot stay dead; blocking residuals are
        # retained for assurance consumers and do not silently clear.
        self._last_stage_cas_ambient_residuals = stage_cas_ambient_residual_guard()

        if cached is not None and reuse_request is not None:
            reuse_account = account_stage_reuse(reuse_request, cached)
            if decision_admits_serve(reuse_account.decision, reuse_request):
                retained_bytes = (
                    len(cached.payload)
                    if self.spec.cache_scope
                    in {StageCacheScope.REQUEST, StageCacheScope.PROCESS}
                    else 0
                )
                metrics = StageRunMetrics(
                    cache_scope=self.spec.cache_scope,
                    cache_status="hit",
                    reference_runs=0,
                    cache_reads=1,
                    cache_writes=0,
                    parity_checks=0,
                    parity_status="not_checked",
                    retained_bytes=retained_bytes,
                    served_result="cache",
                )
                self._totals.runs += 1
                self._totals.cache_reads += 1
                self._totals.cache_hits += 1
                self._totals.cache_served += 1
                self._totals.retained_bytes += retained_bytes
                return StageRunResult(
                    identity=self.identity,
                    artifact=cached,
                    cache_explanation=cache_explanation,
                    comparison=None,
                    metrics=metrics,
                    served_result="cache",
                    reuse_account=reuse_account,
                )
            cache_explanation = CacheExplanation(
                "rejected",
                self.identity.digest,
                f"stage_reuse:{reuse_account.decision.reason_code}",
            )
            cache_status = "rejected"
            cached = None

        reference = reference_builder()
        self._validate_artifact(reference)
        self._authority_check(reference, authority_revalidator)

        comparison: "StageArtifactComparison | None" = None  # pep649-forward-ref: import cycle with stage_artifact_compare
        parity_status: ParityStatus = "not_checked"
        if cached is not None:
            comparison = self.spec.comparator(cached, reference)
            parity_status = "equivalent" if comparison.equivalent else "mismatch"
            if not comparison.equivalent or cached.canonical_bytes() != reference.canonical_bytes():
                if self._store is None:
                    raise ValueError("cached artifact requires its owning store")
                self._store.record_contradiction(cached, reference)

        cache_writes = 0
        quarantined = (
            cache_explanation is not None
            and cache_explanation.reason.startswith(_QUARANTINE_REASON)
        )
        if self._store is not None and cached is None and not quarantined:
            if cache_explanation is not None and cache_explanation.status == "rejected":
                if observed is None:
                    raise ValueError(
                        "rejected cache repair requires the observed cache explanation"
                    )
                self._store.repair_rejected(reference, observed)
            else:
                self._store.write(reference)
            cache_writes = 1

        retained_bytes = (
            len(reference.payload)
            if self.spec.cache_scope in {StageCacheScope.REQUEST, StageCacheScope.PROCESS}
            else 0
        )
        metrics = StageRunMetrics(
            cache_scope=self.spec.cache_scope,
            cache_status=cache_status,
            reference_runs=1,
            cache_reads=0 if cache_explanation is None else 1,
            cache_writes=cache_writes,
            parity_checks=0 if comparison is None else 1,
            parity_status=parity_status,
            retained_bytes=retained_bytes,
            served_result="reference",
        )
        self._totals.runs += 1
        self._totals.reference_runs += 1
        self._totals.cache_reads += metrics.cache_reads
        if cache_status == "hit":
            self._totals.cache_hits += 1
        elif cache_status == "miss":
            self._totals.cache_misses += 1
        elif cache_status == "rejected":
            self._totals.cache_rejections += 1
        self._totals.cache_writes += cache_writes
        self._totals.parity_checks += metrics.parity_checks
        self._totals.parity_mismatches += (
            1 if parity_status == "mismatch" else 0
        )
        self._totals.retained_bytes += retained_bytes
        return StageRunResult(
            identity=self.identity,
            artifact=reference,
            cache_explanation=cache_explanation,
            comparison=comparison,
            metrics=metrics,
            served_result="reference",
            reuse_account=reuse_account,
        )

    @property
    def totals(self) -> StageRuntimeTotals:
        """Return an immutable snapshot of this runtime's counters."""

        return StageRuntimeTotals(
            runs=self._totals.runs,
            reference_runs=self._totals.reference_runs,
            cache_reads=self._totals.cache_reads,
            cache_hits=self._totals.cache_hits,
            cache_misses=self._totals.cache_misses,
            cache_rejections=self._totals.cache_rejections,
            cache_writes=self._totals.cache_writes,
            parity_checks=self._totals.parity_checks,
            parity_mismatches=self._totals.parity_mismatches,
            retained_bytes=self._totals.retained_bytes,
            cache_served=self._totals.cache_served,
        )


class InMemoryStageArtifactStore:
    """Small process/request cache used only when explicitly injected."""

    def __init__(self) -> None:
        self._artifacts: dict[str, StageArtifact] = {}
        self._contradictions: dict[str, bytes] = {}
        self._lock = threading.RLock()

    def read(self, identity: StageArtifactIdentity) -> CacheExplanation:
        with self._lock:
            if identity.digest in self._contradictions:
                try:
                    _receive_contradiction(self._contradictions[identity.digest], identity)
                except (UnicodeError, ValueError, TypeError) as exc:
                    return CacheExplanation("rejected", identity.digest, f"{_QUARANTINE_REASON}:invalid:{type(exc).__name__}")
                return CacheExplanation("rejected", identity.digest, _QUARANTINE_REASON)
            artifact = self._artifacts.get(identity.digest)
            if artifact is None:
                return CacheExplanation("miss", identity.digest, "artifact_not_present")
            if artifact.identity != identity:
                return CacheExplanation("rejected", identity.digest, "identity_mismatch")
            return CacheExplanation("hit", identity.digest, "artifact_verified", artifact)

    def write(self, artifact: StageArtifact) -> Path | None:
        with self._lock:
            if artifact.identity.digest in self._contradictions:
                raise StageArtifactDeterminismError(_QUARANTINE_REASON)
            existing = self._artifacts.get(artifact.identity.digest)
            if existing is not None and existing.canonical_bytes() != artifact.canonical_bytes():
                self.record_contradiction(existing, artifact)
                raise StageArtifactDeterminismError(
                    "same stage key produced different artifact: "
                    f"{artifact.identity.digest}"
                )
            self._artifacts[artifact.identity.digest] = artifact
            return None

    def record_contradiction(self, first: StageArtifact, second: StageArtifact) -> None:
        encoded = _contradiction_bytes(first, second)
        with self._lock:
            existing = self._contradictions.get(first.identity.digest)
            if existing is not None:
                _receive_contradiction(existing, first.identity)
                return
            self._contradictions[first.identity.digest] = encoded

    def repair_rejected(
        self,
        artifact: StageArtifact,
        observed: CacheExplanation,
    ) -> Path | None:
        with self._lock:
            if artifact.identity.digest in self._contradictions:
                raise StageArtifactDeterminismError(_QUARANTINE_REASON)
            current = self._artifacts.get(artifact.identity.digest)
            if current is not None:
                current_bytes = current.canonical_bytes()
                artifact_bytes = artifact.canonical_bytes()
                if current_bytes == artifact_bytes:
                    return None
                if observed.status != "hit" or observed.artifact is None:
                    self.record_contradiction(current, artifact)
                    raise StageArtifactDeterminismError(
                        "stage artifact changed while rejected record was being repaired: "
                        f"{artifact.identity.digest}"
                    )
                if current_bytes != observed.artifact.canonical_bytes():
                    self.record_contradiction(current, artifact)
                    raise StageArtifactDeterminismError(
                        "stage artifact changed while rejected record was being repaired: "
                        f"{artifact.identity.digest}"
                    )
            self._artifacts[artifact.identity.digest] = artifact
            return None


__all__ = [
    "CacheExplanation",
    "InMemoryStageArtifactStore",
    "LocalStageArtifactStore",
    "ParityStatus",
    "RuntimeCacheStatus",
    "ServedResult",
    "StageArtifact",
    "StageArtifactCache",
    "StageArtifactComparator",
    "StageArtifactDeterminismError",
    "StageArtifactIdentity",
    "StageAuthorityRevalidationError",
    "StageAuthorityRevalidationRequired",
    "StageCacheScope",
    "StageDependencySchema",
    "StagePayloadCodec",
    "StagePlaneRoots",
    "StageReuseAccount",
    "StageReuseError",
    "StageReuseRequest",
    "StageRunMetrics",
    "StageRunResult",
    "StageRuntime",
    "StageRuntimeTotals",
    "StageSpec",
]

# Re-export reuse carriers after this module's types exist (avoids import cycle).
from lawvm.core.stage_reuse_admission import (  # noqa: E402
    StageReuseAccount,
    StageReuseError,
    StageReuseRequest,
)
