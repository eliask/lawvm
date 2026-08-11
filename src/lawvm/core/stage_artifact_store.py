"""Typed local CAS primitives for complete, inert stage artifacts.

The store is deliberately generic at the byte boundary.  A concrete frontend
owns its payload schema and encoder/decoder; this module owns identity,
complete six-plane roots, integrity, atomic publication, and same-key
determinism.  A loaded artifact is reusable computation, never replay
authority or a portable permit.
"""

from __future__ import annotations

import base64
import fcntl
import hashlib
import json
import os
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Mapping, TypeAlias


CacheStatus: TypeAlias = Literal["hit", "miss", "rejected"]
STORE_SCHEMA = "lawvm.stage_artifact_store.v1"
IDENTITY_SCHEMA = "lawvm.stage_artifact_identity.v1"
ARTIFACT_SCHEMA = "lawvm.stage_artifact.v1"


def _require_root(name: str, value: str) -> str:
    if type(value) is not str or not value.strip():
        raise ValueError(f"{name} must be a non-empty string")
    return value


def _canonical_json(value: object) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def _sha256(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


@dataclass(frozen=True, slots=True)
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
        for name in (
            "stage_id",
            "stage_schema",
            "implementation_root",
            "semantic_input_root",
            "evidence_binding_root",
            "policy_root",
            "profile_root",
        ):
            object.__setattr__(self, name, _require_root(f"StageArtifactIdentity.{name}", getattr(self, name)))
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

    def to_wire(self) -> Mapping[str, object]:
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


@dataclass(frozen=True, slots=True)
class StagePlaneRoots:
    """Complete roots for the six LawVM stage planes."""

    value_root: str
    evidence_root: str
    residual_root: str
    finding_root: str
    coverage_root: str
    authority_root: str

    def __post_init__(self) -> None:
        for name in (
            "value_root",
            "evidence_root",
            "residual_root",
            "finding_root",
            "coverage_root",
            "authority_root",
        ):
            object.__setattr__(self, name, _require_root(f"StagePlaneRoots.{name}", getattr(self, name)))

    def to_wire(self) -> Mapping[str, str]:
        return {
            "value": self.value_root,
            "evidence": self.evidence_root,
            "residual": self.residual_root,
            "finding": self.finding_root,
            "coverage": self.coverage_root,
            "authority": self.authority_root,
        }


@dataclass(frozen=True, slots=True)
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
        if not isinstance(self.payload, bytes):
            raise TypeError("StageArtifact.payload must be bytes")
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

    def to_wire(self) -> Mapping[str, object]:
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
    def from_bytes(cls, raw: bytes) -> "StageArtifact":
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
        dependency_rows = identity_row.get("dependency_roots", [])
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


@dataclass(frozen=True, slots=True)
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


class StageArtifactDeterminismError(RuntimeError):
    """Raised when one exact key produces different complete artifacts."""


def _wire_string(row: Mapping[str, object], key: str) -> str:
    value = row.get(key)
    if not isinstance(value, str):
        raise ValueError(f"stage artifact field {key!r} must be a string")
    return value


class LocalStageArtifactStore:
    """Atomic local manifest store for verified immutable stage artifacts."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.manifests = self.root / "manifests"
        self.locks = self.root / "locks"
        self.tmp = self.root / "tmp"

    def _path(self, key: str) -> Path:
        _require_root("stage artifact key", key)
        return self.manifests / f"{key}.json"

    @contextmanager
    def _publication_lock(self, key: str):
        """Serialize same-key publication without making reads blocking.

        The lock file is a stable per-key inode.  ``flock`` is advisory, but
        all writers in this store use it; the final ``os.replace`` remains the
        crash-safe publication boundary and readers still see either the old
        complete artifact or the new complete artifact.
        """

        self.locks.mkdir(parents=True, exist_ok=True)
        lock_path = self.locks / f"{key}.lock"
        with lock_path.open("a+b") as handle:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)

    def read(self, identity: StageArtifactIdentity) -> CacheExplanation:
        """Read one exact key; corruption is a typed rejection, never a hit."""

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

    def write(self, artifact: StageArtifact) -> Path:
        """Publish an artifact atomically after deterministic self-validation."""

        expected_key = artifact.identity.digest
        path = self._path(expected_key)
        self.manifests.mkdir(parents=True, exist_ok=True)
        self.tmp.mkdir(parents=True, exist_ok=True)
        encoded = artifact.canonical_bytes()
        with self._publication_lock(expected_key):
            # Re-check after taking the lock.  This is the determinism gate
            # that makes concurrent same-key writers unable to silently pick
            # whichever result happened to publish last.
            existing = self.read(artifact.identity)
            if existing.status == "hit":
                assert existing.artifact is not None
                if existing.artifact.canonical_bytes() != encoded:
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
            fd, temporary_name = tempfile.mkstemp(
                prefix=f"{expected_key}.", suffix=".tmp", dir=self.tmp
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

    def explain(self, identity: StageArtifactIdentity) -> CacheExplanation:
        """Stable alias for tooling and future ``lawvm cache explain`` wiring."""

        return self.read(identity)


__all__ = [
    "CacheExplanation",
    "LocalStageArtifactStore",
    "StageArtifact",
    "StageArtifactDeterminismError",
    "StageArtifactIdentity",
    "StagePlaneRoots",
]
