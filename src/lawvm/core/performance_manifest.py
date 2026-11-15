"""Content identity for one LawVM performance run.

The performance programme deliberately keeps run identity separate from legal
state.  A commit id alone is insufficient when an agent profiles a dirty
worktree, so this module provides a small, strict carrier for the exact source,
policy, dependency, and environment roots that governed one measurement.

The carrier is observation metadata.  It never grants replay authority and it
does not make cache admission decisions.
"""

import hashlib
import json
from dataclasses import dataclass
from enum import StrEnum
from collections.abc import Iterable, Mapping
from lawvm.substrate.canonical_json import JsonValue

MANIFEST_SCHEMA = "lawvm.performance_run_manifest.v1"


class PerformanceRunMode(StrEnum):
    """Measurement modes whose invalidation semantics differ."""

    COLD = "cold"
    WARM = "warm"
    LATE_EDIT = "late_edit"
    EARLY_EDIT = "early_edit"
    EVIDENCE_ONLY = "evidence_only"
    PROJECTION_ONLY = "projection_only"
    CORRUPT_CACHE = "corrupt_cache"
    CORPUS_PARALLEL = "corpus_parallel"
    DEVELOPER_LOOP = "developer_loop"


def _canonical_json(value: JsonValue) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def _reject_duplicate_keys(pairs: list[tuple[str, JsonValue]]) -> Mapping[str, JsonValue]:
    result: dict[str, JsonValue] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key!r}")
        result[key] = value
    return result


def _required_text(name: str, value: JsonValue) -> str:
    if type(value) is not str or not value.strip():
        raise ValueError(f"{name} must be non-empty text")
    return value


def _root_pairs(
    name: str,
    values: Iterable[tuple[str, str]],
) -> tuple[tuple[str, str], ...]:
    normalized: list[tuple[str, str]] = []
    seen: set[str] = set()
    for role, root in values:
        normalized_role = _required_text(f"{name}.role", role)
        normalized_root = _required_text(f"{name}[{normalized_role}]", root)
        if normalized_role in seen:
            raise ValueError(f"{name} contains duplicate role {normalized_role!r}")
        seen.add(normalized_role)
        normalized.append((normalized_role, normalized_root))
    return tuple(sorted(normalized))


def content_tree_root(entries: Iterable[tuple[str, bytes]]) -> str:
    """Hash a deterministic relative-path/bytes inventory.

    Callers choose the relevant inventory (source files, generated inputs, or
    an explicitly bounded worktree subset).  The function rejects absolute or
    parent-traversing paths so a caller cannot accidentally claim a root for a
    broader filesystem collection than intended.
    """

    normalized: list[tuple[str, bytes]] = []
    seen: set[str] = set()
    for relative_path, payload in entries:
        path = _required_text("content_tree_root.path", relative_path)
        if "\x00" in path or path.startswith("/") or path == ".." or path.startswith("../"):
            raise ValueError(f"content_tree_root path must be relative: {path!r}")
        if type(payload) is not bytes:
            raise TypeError("content_tree_root payloads must be bytes")
        if path in seen:
            raise ValueError(f"content_tree_root contains duplicate path {path!r}")
        seen.add(path)
        normalized.append((path, payload))
    normalized.sort(key=lambda item: item[0])
    rows = [
        {"path": path, "sha256": hashlib.sha256(payload).hexdigest(), "length": len(payload)}
        for path, payload in normalized
    ]
    return hashlib.sha256(_canonical_json(rows)).hexdigest()


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class PerformanceRunManifest:
    """Exact identity and environment account for one performance run."""

    workload_id: str
    repository_tree_root: str
    git_commit: str
    dirty_diff_root: str
    dependency_lock_root: str
    python_abi: str
    source_bundle_root: str
    stage_profile_roots: tuple[tuple[str, str], ...]
    policy_roots: tuple[tuple[str, str], ...]
    registry_roots: tuple[tuple[str, str], ...]
    command: tuple[str, ...]
    worker_count: int
    memory_limit_bytes: int
    swap_limit_bytes: int
    cold_or_warm: PerformanceRunMode
    filesystem_cache_state: str
    schema: str = MANIFEST_SCHEMA

    def __post_init__(self) -> None:
        if self.schema != MANIFEST_SCHEMA:
            raise ValueError(f"unsupported performance manifest schema: {self.schema!r}")
        object.__setattr__(
            self, "workload_id", _required_text("workload_id", self.workload_id)
        )
        object.__setattr__(
            self,
            "repository_tree_root",
            _required_text("repository_tree_root", self.repository_tree_root),
        )
        object.__setattr__(
            self, "git_commit", _required_text("git_commit", self.git_commit)
        )
        object.__setattr__(
            self, "dirty_diff_root", _required_text("dirty_diff_root", self.dirty_diff_root)
        )
        object.__setattr__(
            self,
            "dependency_lock_root",
            _required_text("dependency_lock_root", self.dependency_lock_root),
        )
        object.__setattr__(
            self, "python_abi", _required_text("python_abi", self.python_abi)
        )
        object.__setattr__(
            self,
            "source_bundle_root",
            _required_text("source_bundle_root", self.source_bundle_root),
        )
        object.__setattr__(
            self,
            "filesystem_cache_state",
            _required_text("filesystem_cache_state", self.filesystem_cache_state),
        )
        if not isinstance(self.cold_or_warm, PerformanceRunMode):
            raise TypeError("cold_or_warm must be PerformanceRunMode")
        command = tuple(self.command)
        if not command or not all(type(part) is str and part for part in command):
            raise ValueError("command must contain at least one non-empty string")
        object.__setattr__(self, "command", command)
        for field_name, value, minimum in (
            ("worker_count", self.worker_count, 1),
            ("memory_limit_bytes", self.memory_limit_bytes, 0),
            ("swap_limit_bytes", self.swap_limit_bytes, 0),
        ):
            if isinstance(value, bool) or type(value) is not int:
                raise TypeError(f"{field_name} must be an integer")
            if value < minimum:
                raise ValueError(f"{field_name} is out of range")
        object.__setattr__(self, "stage_profile_roots", _root_pairs("stage_profile_roots", self.stage_profile_roots))
        object.__setattr__(self, "policy_roots", _root_pairs("policy_roots", self.policy_roots))
        object.__setattr__(self, "registry_roots", _root_pairs("registry_roots", self.registry_roots))

    def to_wire(self) -> Mapping[str, JsonValue]:
        return {
            "schema": self.schema,
            "workload_id": self.workload_id,
            "repository_tree_root": self.repository_tree_root,
            "git_commit": self.git_commit,
            "dirty_diff_root": self.dirty_diff_root,
            "dependency_lock_root": self.dependency_lock_root,
            "python_abi": self.python_abi,
            "source_bundle_root": self.source_bundle_root,
            "stage_profile_roots": [
                {"name": name, "root": root} for name, root in self.stage_profile_roots
            ],
            "policy_roots": [
                {"name": name, "root": root} for name, root in self.policy_roots
            ],
            "registry_roots": [
                {"name": name, "root": root} for name, root in self.registry_roots
            ],
            "command": list(self.command),
            "worker_count": self.worker_count,
            "memory_limit_bytes": self.memory_limit_bytes,
            "swap_limit_bytes": self.swap_limit_bytes,
            "cold_or_warm": self.cold_or_warm.value,
            "filesystem_cache_state": self.filesystem_cache_state,
        }

    def canonical_bytes(self) -> bytes:
        return _canonical_json(self.to_wire())

    @property
    def digest(self) -> str:
        return hashlib.sha256(self.canonical_bytes()).hexdigest()

    @classmethod
    def from_bytes(cls, raw: bytes) -> "PerformanceRunManifest":  # pep649-forward-ref: runtime-name / icontract
        if type(raw) is not bytes:
            raise TypeError("PerformanceRunManifest.from_bytes expects bytes")
        try:
            decoded = json.loads(
                raw.decode("utf-8"), object_pairs_hook=_reject_duplicate_keys
            )
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("performance manifest is not valid UTF-8 JSON") from exc
        if not isinstance(decoded, dict):
            raise ValueError("performance manifest must be a JSON object")
        expected_keys = {
            "schema",
            "workload_id",
            "repository_tree_root",
            "git_commit",
            "dirty_diff_root",
            "dependency_lock_root",
            "python_abi",
            "source_bundle_root",
            "stage_profile_roots",
            "policy_roots",
            "registry_roots",
            "command",
            "worker_count",
            "memory_limit_bytes",
            "swap_limit_bytes",
            "cold_or_warm",
            "filesystem_cache_state",
        }
        if set(decoded) != expected_keys:
            raise ValueError("performance manifest fields do not match schema")

        def parse_roots(name: str) -> tuple[tuple[str, str], ...]:
            rows = decoded[name]
            if not isinstance(rows, list):
                raise ValueError(f"{name} must be a list")
            parsed: list[tuple[str, str]] = []
            for row in rows:
                if not isinstance(row, dict) or set(row) != {"name", "root"}:
                    raise ValueError(f"{name} row is malformed")
                parsed.append((_required_text(f"{name}.name", row["name"]), _required_text(f"{name}.root", row["root"])))
            return tuple(parsed)

        command = decoded["command"]
        if not isinstance(command, list):
            raise ValueError("performance manifest command must be a list")
        try:
            mode = PerformanceRunMode(decoded["cold_or_warm"])
        except (TypeError, ValueError) as exc:
            raise ValueError("performance manifest has an unknown run mode") from exc
        try:
            manifest = cls(
                workload_id=_required_text("workload_id", decoded["workload_id"]),
                repository_tree_root=_required_text("repository_tree_root", decoded["repository_tree_root"]),
                git_commit=_required_text("git_commit", decoded["git_commit"]),
                dirty_diff_root=_required_text("dirty_diff_root", decoded["dirty_diff_root"]),
                dependency_lock_root=_required_text("dependency_lock_root", decoded["dependency_lock_root"]),
                python_abi=_required_text("python_abi", decoded["python_abi"]),
                source_bundle_root=_required_text("source_bundle_root", decoded["source_bundle_root"]),
                stage_profile_roots=parse_roots("stage_profile_roots"),
                policy_roots=parse_roots("policy_roots"),
                registry_roots=parse_roots("registry_roots"),
                command=tuple(command),
                worker_count=decoded["worker_count"],
                memory_limit_bytes=decoded["memory_limit_bytes"],
                swap_limit_bytes=decoded["swap_limit_bytes"],
                cold_or_warm=mode,
                filesystem_cache_state=_required_text(
                    "filesystem_cache_state", decoded["filesystem_cache_state"]
                ),
            )
        except (TypeError, ValueError) as exc:
            raise ValueError("performance manifest contains invalid fields") from exc
        if manifest.canonical_bytes() != raw:
            raise ValueError("performance manifest is not canonically encoded")
        return manifest


__all__ = [
    "MANIFEST_SCHEMA",
    "PerformanceRunManifest",
    "PerformanceRunMode",
    "content_tree_root",
]
