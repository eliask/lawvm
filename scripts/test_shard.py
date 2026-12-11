#!/usr/bin/env python3
"""Run named LawVM pytest shards.

This is an iteration/matrix helper.  The canonical local gate remains
``scripts/ci.sh``.
"""
import argparse
import ast
import fnmatch
import hashlib
import importlib.util
import json
import math
import os
import queue
import shutil
import subprocess
import sys
import threading
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Literal, TextIO, TypeAlias, cast

REPO_ROOT = Path(__file__).resolve().parents[1]
TEST_DIR = REPO_ROOT / "tests"


def _load_ci_baseline_reds() -> Any:
    """Load the ledger module beside this script.

    ``scripts/`` is not a package.  A path load keeps ``ty`` and pytest able
    to execute this file without putting the script directory on ``sys.path``.
    """

    path = Path(__file__).resolve().with_name("ci_baseline_reds.py")
    spec = importlib.util.spec_from_file_location("ci_baseline_reds", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load baseline-red ledger from {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


ci_baseline_reds = _load_ci_baseline_reds()

TEST_COLLECTION_MANIFEST_SCHEMA = "lawvm.pytest.test_collection_manifest.v1"
TEST_COLLECTION_MANIFEST_GENERATOR_REVISION = "test-shard-collection-v1"
# Local/CI cache only — not a git golden. Rebuild from the tree whenever needed;
# committing this JSON caused large history churn for no ownership gain.
DEFAULT_SHARD_MARK_EXPRESSION = "not network and not slow"
TEST_COLLECTION_MANIFEST_PATH = REPO_ROOT / ".tmp" / "test_collection_manifest_v1.json"

# Pytest workers are bounded per shard rather than globally maximized.  The
# Finland source shard contains a real-corpus candidate-account file whose
# tests are independent but materially more expensive than the rest of the
# suite; eight workers cut its measured wall time from 1048s to 631s under an
# 8-core/24 GiB cgroup.  The tools CLI debug shard is likewise independent and
# measured 106s at four workers versus 85s at eight workers under the same
# cap.  Callers can still set LAWVM_PYTEST_WORKERS explicitly (including 0 for
# a serial diagnostic run).
_DEFAULT_PYTEST_WORKERS = "4"
_SHARD_PYTEST_WORKER_DEFAULTS: dict[str, str] = {
    "finland_sources": "8",
    "tools_cli_debug": "8",
}
# Whole-graph AST/inventory ratchets that fail in seconds and must run
# before the frontend marathon.  Keep this list cheap: no corpus replay.
FAIL_FAST_AST_RATCHET_FILES: tuple[str, ...] = (
    "tests/test_quoted_annotation_policy_ratchet.py",
    "tests/test_core_typing_budget_ratchet.py",
    "tests/test_core_dict_get_guess_ratchet.py",
)
FAIL_FAST_INVENTORY_RATCHET_FILES: tuple[str, ...] = (
    "tests/test_naming_hygiene_ratchet.py",
    "tests/test_module_role_consistency.py",
)
FAIL_FAST_RATCHET_FILES: tuple[str, ...] = (
    *FAIL_FAST_AST_RATCHET_FILES,
    *FAIL_FAST_INVENTORY_RATCHET_FILES,
)
# Concrete shards that still own those ratchets plus neighbouring
# whole-graph gates.  Execution order puts these first so a remaining
# ratchet still dies before uk/finland_sources.
FAIL_FAST_SHARDS: tuple[str, ...] = (
    "core_discipline_gates",
    "core_ir_contracts",
)
# Owner, 2026-09-11: 32G is the aggregate ceiling for the sum of packed
# shards on this ~96G host, leaving headroom for other work.  It is not a
# per-shard budget.  Direct shard runs default to 8G when no cap is set.
_VALID_CI_MEMCAPS = frozenset(f"{gib}G" for gib in range(1, 33))
DEFAULT_CI_AGGREGATE_MEMCAP = "32G"
DEFAULT_DIRECT_SHARD_MEMCAP = "8G"
# Keep one GiB outside measured shard RSS for pytest/uv/systemd bookkeeping and
# short-lived allocation spikes.  This is an aggregate scheduling headroom,
# not a per-shard memory limit.
PARALLEL_SHARD_HEADROOM_BYTES = 1 * 1024**3
# Conservative budget for an unprofiled shard. The 2026-09-11 shard p95s
# were below 7 GiB. Packing reserves 8 GiB when a measurement is missing.
# A lower requested cap also defaults to pytest without xdist workers.
MISSING_SHARD_RSS_BYTES = 8 * 1024**3
_CGROUP_ROOT = Path("/sys/fs/cgroup")


# The canonical runner keeps pytest's assertion rewriting by default.  A local
# developer may opt into the measured fast collection control with
# ``LAWVM_PYTEST_ASSERT_MODE=plain``; it changes only failure-reporting detail,
# never test selection or execution semantics.  Keep this explicit rather than
# silently weakening diagnostics in CI.
_PYTEST_ASSERT_MODES = frozenset({"rewrite", "plain"})

WorkResourceClass: TypeAlias = Literal[
    "unknown", "light", "source_root", "replay", "corpus"
]
WorkDispositionStatus: TypeAlias = Literal[
    "attempted", "completed", "failed", "oom", "timeout", "cancelled"
]


@dataclass(frozen=True, slots=True)
class WorkEstimate:
    """Performance-only estimate for one independently schedulable unit.

    The identity and ordinal are the coordinator's stable ordering facts.  The
    remaining fields are advisory measurements/features; they never select or
    reorder legal operations.  Missing measurements are represented explicitly
    so callers can apply a conservative fallback instead of guessing zero.
    """

    work_id: str
    output_ordinal: int
    wall_seconds_p95: float | None = None
    cpu_seconds_p95: float | None = None
    rss_bytes_p95: int | None = None
    source_size_bytes: int | None = None
    operation_count: int | None = None
    resource_class: WorkResourceClass = "unknown"
    required_resources: tuple[str, ...] = ()
    cache_locality_key: str | None = None

    def __post_init__(self) -> None:
        if type(self.work_id) is not str or not self.work_id.strip():
            raise ValueError("WorkEstimate.work_id must be non-empty text")
        if type(self.output_ordinal) is not int or self.output_ordinal < 0:
            raise ValueError("WorkEstimate.output_ordinal must be non-negative")
        for field_name in ("wall_seconds_p95", "cpu_seconds_p95"):
            value = getattr(self, field_name)
            if value is not None and (
                isinstance(value, bool)
                or type(value) is not float
                or value < 0
                or not math.isfinite(value)
            ):
                raise ValueError(f"WorkEstimate.{field_name} must be finite and non-negative")
        for field_name in ("rss_bytes_p95", "source_size_bytes", "operation_count"):
            value = getattr(self, field_name)
            if value is not None and (type(value) is not int or value < 0):
                raise ValueError(f"WorkEstimate.{field_name} must be a non-negative integer")
        if self.resource_class not in {"unknown", "light", "source_root", "replay", "corpus"}:
            raise ValueError("WorkEstimate.resource_class is invalid")
        resources = tuple(self.required_resources)
        if any(type(item) is not str or not item.strip() for item in resources):
            raise ValueError("WorkEstimate.required_resources must contain non-empty text")
        if resources != tuple(sorted(set(resources))):
            raise ValueError("WorkEstimate.required_resources must be sorted and unique")
        object.__setattr__(self, "required_resources", resources)
        if self.cache_locality_key is not None and (
            type(self.cache_locality_key) is not str or not self.cache_locality_key.strip()
        ):
            raise ValueError("WorkEstimate.cache_locality_key must be non-empty text or None")


@dataclass(frozen=True, slots=True)
class WorkDisposition:
    """Complete performance disposition for one attempted work unit."""

    work_id: str
    output_ordinal: int
    status: WorkDispositionStatus
    elapsed_seconds: float
    peak_rss_bytes: int | None = None
    artifact_roots: tuple[str, ...] = ()
    diagnostic: str | None = None
    attempt: int = 1
    exit_code: int | None = None

    def __post_init__(self) -> None:
        if type(self.work_id) is not str or not self.work_id.strip():
            raise ValueError("WorkDisposition.work_id must be non-empty text")
        if type(self.output_ordinal) is not int or self.output_ordinal < 0:
            raise ValueError("WorkDisposition.output_ordinal must be non-negative")
        if self.status not in {
            "attempted",
            "completed",
            "failed",
            "oom",
            "timeout",
            "cancelled",
        }:
            raise ValueError("WorkDisposition.status is invalid")
        if (
            isinstance(self.elapsed_seconds, bool)
            or type(self.elapsed_seconds) is not float
            or self.elapsed_seconds < 0
            or not math.isfinite(self.elapsed_seconds)
        ):
            raise ValueError("WorkDisposition.elapsed_seconds must be finite and non-negative")
        if self.peak_rss_bytes is not None and (
            type(self.peak_rss_bytes) is not int or self.peak_rss_bytes < 0
        ):
            raise ValueError("WorkDisposition.peak_rss_bytes must be non-negative or None")
        roots = tuple(self.artifact_roots)
        if any(type(root) is not str or not root.strip() for root in roots):
            raise ValueError("WorkDisposition.artifact_roots must contain non-empty text")
        if roots != tuple(sorted(set(roots))):
            raise ValueError("WorkDisposition.artifact_roots must be sorted and unique")
        object.__setattr__(self, "artifact_roots", roots)
        if self.diagnostic is not None and (
            type(self.diagnostic) is not str or not self.diagnostic.strip()
        ):
            raise ValueError("WorkDisposition.diagnostic must be non-empty text or None")
        if self.status != "completed" and (
            self.diagnostic is None or not self.diagnostic.strip()
        ):
            raise ValueError("non-completed work dispositions require a diagnostic")
        if type(self.attempt) is not int or self.attempt < 1:
            raise ValueError("WorkDisposition.attempt must be positive")
        if self.exit_code is not None and (
            type(self.exit_code) is not int or isinstance(self.exit_code, bool)
        ):
            raise ValueError("WorkDisposition.exit_code must be an integer or None")

    def to_wire(self) -> dict[str, object]:
        """Return the complete JSON-boundary disposition projection."""

        return {
            "work_id": self.work_id,
            "output_ordinal": self.output_ordinal,
            "status": self.status,
            "elapsed_seconds": self.elapsed_seconds,
            "peak_rss_bytes": self.peak_rss_bytes,
            "artifact_roots": list(self.artifact_roots),
            "diagnostic": self.diagnostic,
            "attempt": self.attempt,
            "exit_code": self.exit_code,
        }

    @classmethod
    def from_wire(cls, value: object) -> "WorkDisposition":
        """Decode one strict timing-boundary disposition."""

        if type(value) is not dict:
            raise TypeError("WorkDisposition wire value must be an object")
        expected = {
            "work_id",
            "output_ordinal",
            "status",
            "elapsed_seconds",
            "peak_rss_bytes",
            "artifact_roots",
            "diagnostic",
            "attempt",
            "exit_code",
        }
        if set(value) != expected:
            raise ValueError("WorkDisposition wire fields are not exact")
        raw = cast(dict[str, object], value)
        artifact_roots = raw["artifact_roots"]
        if type(artifact_roots) is not list:
            raise TypeError("WorkDisposition.artifact_roots wire value must be a list")
        if not all(type(item) is str for item in artifact_roots):
            raise TypeError("WorkDisposition.artifact_roots wire values must be text")
        return cls(
            work_id=cast(str, raw["work_id"]),
            output_ordinal=cast(int, raw["output_ordinal"]),
            status=cast(WorkDispositionStatus, raw["status"]),
            elapsed_seconds=cast(float, raw["elapsed_seconds"]),
            peak_rss_bytes=cast(int | None, raw["peak_rss_bytes"]),
            artifact_roots=tuple(cast(list[str], artifact_roots)),
            diagnostic=cast(str | None, raw["diagnostic"]),
            attempt=cast(int, raw["attempt"]),
            exit_code=cast(int | None, raw["exit_code"]),
        )


@dataclass(frozen=True, slots=True)
class TimingDispositionRejection:
    """A typed reason why one timing record cannot calibrate scheduling."""

    record_index: int
    reason: str

    def __post_init__(self) -> None:
        if type(self.record_index) is not int or self.record_index < 0:
            raise ValueError("TimingDispositionRejection.record_index must be non-negative")
        if type(self.reason) is not str or not self.reason.strip():
            raise ValueError("TimingDispositionRejection.reason must be non-empty text")


@dataclass(frozen=True, slots=True)
class WorkDispositionHistory:
    """Complete typed view of one JSONL timing-history selection.

    A history with any rejection is deliberately incomplete.  Callers may
    inspect its accepted dispositions for diagnostics, but the memory-cap
    adapter below refuses to derive a worker limit from it.  This keeps a
    malformed or partially migrated timing file from becoming implicit
    scheduling authority.
    """

    source: str
    run_id: str | None
    dispositions: tuple[WorkDisposition, ...]
    rejections: tuple[TimingDispositionRejection, ...] = ()

    def __post_init__(self) -> None:
        if type(self.source) is not str or not self.source.strip():
            raise ValueError("WorkDispositionHistory.source must be non-empty text")
        if self.run_id is not None and (
            type(self.run_id) is not str or not self.run_id.strip()
        ):
            raise ValueError("WorkDispositionHistory.run_id must be non-empty text or None")
        if type(self.dispositions) is not tuple or not all(
            isinstance(item, WorkDisposition) for item in self.dispositions
        ):
            raise TypeError("WorkDispositionHistory.dispositions must be typed values")
        if type(self.rejections) is not tuple or not all(
            isinstance(item, TimingDispositionRejection) for item in self.rejections
        ):
            raise TypeError("WorkDispositionHistory.rejections must be typed values")

    @property
    def complete(self) -> bool:
        """Whether every selected record was a valid typed disposition."""

        return not self.rejections


@dataclass(slots=True)
class _PeakRssState:
    """Mutable observation cell owned by one short-lived sampler thread."""

    peak_bytes: int = 0
    cgroup_paths: tuple[Path, ...] | None = None
    pid: int = 0
    use_cgroup: bool = True


def _proc_cgroup_path(pid: int) -> Path | None:
    """Return the unified cgroup directory for ``pid`` when discoverable."""

    cgroup_path = Path(f"/proc/{pid}/cgroup")
    try:
        lines = cgroup_path.read_text(encoding="ascii").splitlines()
    except (FileNotFoundError, PermissionError, OSError):
        return None
    for line in lines:
        hierarchy, separator, relative = line.partition("::")
        if hierarchy != "0" or not separator or not relative:
            continue
        parts = tuple(part for part in relative.split("/") if part)
        if any(part in {".", ".."} for part in parts):
            return None
        return _CGROUP_ROOT.joinpath(*parts)
    return None


def _process_tree_cgroup_paths(pid: int) -> tuple[Path, ...]:
    """Return distinct cgroups visible in one process tree."""

    pending = [pid]
    seen: set[int] = set()
    paths: set[Path] = set()
    while pending:
        current = pending.pop()
        if current in seen or current <= 0:
            continue
        seen.add(current)
        path = _proc_cgroup_path(current)
        if path is not None:
            paths.add(path)
        pending.extend(_proc_children(current))
    return tuple(paths)


def _cgroup_memory_peak_paths(pid: int) -> tuple[Path, ...]:
    """Return the deepest cgroup paths that account for ``pid``."""

    paths = _process_tree_cgroup_paths(pid)
    scope_paths = {path for path in paths if path.name.endswith(".scope")}
    candidates = scope_paths or set(paths)
    return tuple(
        sorted(
            (
                path
                for path in candidates
                if not any(
                    path != other and path in other.parents for other in candidates
                )
            ),
            key=str,
        )
    )


def _read_cgroup_memory_peak(paths: tuple[Path, ...]) -> int | None:
    """Read and sum memory.peak for already resolved cgroup paths."""

    total = 0
    measured = False
    for path in paths:
        peak_path = path / "memory.peak"
        try:
            raw = peak_path.read_text(encoding="ascii").strip()
        except (FileNotFoundError, PermissionError, OSError):
            continue
        try:
            value = int(raw)
        except ValueError:
            continue
        if value >= 0:
            total += value
            measured = True
    return total if measured else None


def _cgroup_memory_peak_bytes(pid: int) -> int | None:
    """Read aggregate cgroup peak RSS for a scope owning ``pid``.

    A transient ``systemd-run --scope`` launcher can be the sampled PID while
    systemd reparents the actual command into a scope child.  Prefer the
    deepest ``*.scope`` cgroup visible below the launcher; otherwise use its
    own cgroup.  If several unrelated cgroups are visible, sum their peaks.
    """

    return _read_cgroup_memory_peak(_cgroup_memory_peak_paths(pid))


def _proc_children(pid: int) -> tuple[int, ...]:
    """Return direct Linux children for ``pid`` when procfs exposes them.

    Missing processes are normal at process exit, so the observation degrades
    to an empty tuple.  This helper is performance telemetry only; it never
    influences test selection or legal execution order.
    """

    children_path = Path(f"/proc/{pid}/task/{pid}/children")
    try:
        raw = children_path.read_text(encoding="ascii").strip()
    except (FileNotFoundError, PermissionError, OSError):
        return ()
    if not raw:
        # uv can hand the command to a short-lived helper whose parentage is
        # visible in /proc/<child>/stat but not in the launcher's children
        # file.  Use that read-only parent scan only for the empty-file case;
        # ordinary sampling remains O(tree-size).
        descendants: list[int] = []
        for stat_path in Path("/proc").glob("[0-9]*/stat"):
            try:
                stat = stat_path.read_text(encoding="ascii")
            except (FileNotFoundError, PermissionError, OSError):
                continue
            closing_paren = stat.rfind(")")
            if closing_paren < 0:
                continue
            fields = stat[closing_paren + 2 :].split()
            if len(fields) < 2:
                continue
            try:
                parent = int(fields[1])
                child = int(stat_path.parent.name)
            except ValueError:
                continue
            if parent == pid and child > 0:
                descendants.append(child)
        return tuple(sorted(set(descendants)))
    children: list[int] = []
    for token in raw.split():
        try:
            child = int(token)
        except ValueError:
            # A malformed proc entry is an unavailable measurement, not a
            # reason to fail an otherwise valid test shard.
            continue
        if child > 0:
            children.append(child)
    return tuple(children)


def _proc_rss_bytes(pid: int) -> int | None:
    """Read one process' current resident set from procfs, if available."""

    status_path = Path(f"/proc/{pid}/status")
    try:
        lines = status_path.read_text(encoding="ascii").splitlines()
    except (FileNotFoundError, PermissionError, OSError):
        return None
    for line in lines:
        if not (line.startswith("VmRSS:") or line.startswith("VmHWM:")):
            continue
        fields = line.split()
        if len(fields) < 2:
            continue
        try:
            value_kib = int(fields[1])
        except ValueError:
            continue
        if value_kib >= 0:
            return value_kib * 1024
    return None


def _process_tree_rss_bytes(pid: int) -> int | None:
    """Conservatively sum RSS for a process and its visible descendants."""

    pending = [pid]
    seen: set[int] = set()
    total = 0
    measured = False
    while pending:
        current = pending.pop()
        if current in seen or current <= 0:
            continue
        seen.add(current)
        value = _proc_rss_bytes(current)
        if value is not None:
            total += value
            measured = True
        pending.extend(_proc_children(current))
    return total if measured else None


def _observe_peak_rss_bytes(
    pid: int,
    state: _PeakRssState,
    *,
    include_tree_floor: bool,
) -> int | None:
    """Observe cgroup peak first, with an optional live-tree floor.

    ``memory.peak`` is the only source that survives a child exit, so it is
    the primary observation whenever a readable cgroup is available.  A live
    procfs tree is also sampled for the synchronous finishing observation:
    cgroup accounting can lag the resident pages visible in ``VmRSS`` by a
    small amount, and the latter is the lower-bound sanity check needed by the
    sampler's upper-bound-ish contract.
    """

    cgroup_peak: int | None = None
    if state.use_cgroup:
        if state.cgroup_paths is None:
            paths = _cgroup_memory_peak_paths(pid)
            # Do not retain a parent service cgroup before systemd has moved a
            # transient launcher into its private ``*.scope``.
            if any(path.name.endswith(".scope") for path in paths):
                state.cgroup_paths = paths
            cgroup_peak = _read_cgroup_memory_peak(paths)
        else:
            cgroup_peak = _read_cgroup_memory_peak(state.cgroup_paths)

    if cgroup_peak is not None:
        if not include_tree_floor:
            return cgroup_peak
        tree_rss = _process_tree_rss_bytes(pid)
        return max(cgroup_peak, tree_rss or 0)
    return _process_tree_rss_bytes(pid)


def _start_peak_rss_sampler(
    pid: int,
    *,
    use_cgroup: bool = True,
) -> tuple[threading.Event, threading.Thread, _PeakRssState]:
    """Start a bounded sampler for one child process tree or cgroup."""

    stop = threading.Event()
    state = _PeakRssState(pid=pid, use_cgroup=use_cgroup)

    def sample() -> None:
        while True:
            observed = _observe_peak_rss_bytes(pid, state, include_tree_floor=False)
            if observed is not None:
                state.peak_bytes = max(state.peak_bytes, observed)
            if stop.wait(0.05):
                observed = _observe_peak_rss_bytes(pid, state, include_tree_floor=True)
                if observed is not None:
                    state.peak_bytes = max(state.peak_bytes, observed)
                return

    thread = threading.Thread(
        target=sample,
        name=f"lawvm-rss-{pid}",
        daemon=True,
    )
    thread.start()
    return stop, thread, state


def _finish_peak_rss_sampler(
    sampler: tuple[threading.Event, threading.Thread, _PeakRssState],
) -> int | None:
    """Stop one sampler and return ``None`` when procfs gave no measurement."""

    stop, thread, state = sampler
    # Capture a synchronous live-tree floor before waiting for the sampler
    # thread.  Callers that have not reaped their child yet therefore get a
    # final resident-page observation, while cgroup.peak still covers the
    # normal post-reap path.
    observed = _observe_peak_rss_bytes(
        state.pid,
        state,
        include_tree_floor=True,
    )
    if observed is not None:
        state.peak_bytes = max(state.peak_bytes, observed)
    stop.set()
    thread.join(timeout=1.0)
    observed = _observe_peak_rss_bytes(
        state.pid,
        state,
        include_tree_floor=True,
    )
    if observed is not None:
        state.peak_bytes = max(state.peak_bytes, observed)
    return state.peak_bytes or None


def disposition_for_exit_code(
    *,
    work_id: str,
    output_ordinal: int,
    elapsed_seconds: float,
    exit_code: int,
    peak_rss_bytes: int | None = None,
) -> WorkDisposition:
    """Map a child exit into a typed, diagnostic-bearing disposition."""

    if exit_code == 0:
        status: WorkDispositionStatus = "completed"
        diagnostic = None
    elif exit_code == 137:
        status = "oom"
        diagnostic = "child exited 137 (likely cgroup OOM)"
    elif exit_code == 124:
        status = "timeout"
        diagnostic = "child exited 124 (timeout)"
    elif exit_code == 143:
        status = "cancelled"
        diagnostic = "child exited 143 (SIGTERM/cancellation)"
    else:
        status = "failed"
        diagnostic = f"child exited {exit_code}"
    return WorkDisposition(
        work_id=work_id,
        output_ordinal=output_ordinal,
        status=status,
        elapsed_seconds=float(elapsed_seconds),
        peak_rss_bytes=peak_rss_bytes,
        diagnostic=diagnostic,
        exit_code=exit_code,
    )


def memory_derived_worker_cap(
    *,
    configured_max: int,
    available_cores: int,
    reserve_cores: int,
    memory_budget_bytes: int,
    measured_p95_worker_rss_bytes: int | None,
    conservative_fallback_rss_bytes: int,
) -> int:
    """Return a fail-closed worker cap from explicit CPU/RSS budgets.

    A missing RSS history uses the caller-provided conservative fallback.  The
    helper refuses a budget that cannot fit one worker instead of silently
    returning zero or exceeding the external cgroup cap.
    """

    for name, value in (
        ("configured_max", configured_max),
        ("available_cores", available_cores),
        ("reserve_cores", reserve_cores),
        ("memory_budget_bytes", memory_budget_bytes),
        ("conservative_fallback_rss_bytes", conservative_fallback_rss_bytes),
    ):
        if type(value) is not int or value < 0:
            raise ValueError(f"{name} must be a non-negative integer")
    if configured_max < 1:
        raise ValueError("configured_max must be positive")
    if available_cores <= reserve_cores:
        raise ValueError("available_cores must exceed reserve_cores")
    if conservative_fallback_rss_bytes < 1:
        raise ValueError("conservative_fallback_rss_bytes must be positive")
    if measured_p95_worker_rss_bytes is not None and (
        type(measured_p95_worker_rss_bytes) is not int
        or measured_p95_worker_rss_bytes < 1
    ):
        raise ValueError("measured_p95_worker_rss_bytes must be positive or None")
    worker_rss = measured_p95_worker_rss_bytes or conservative_fallback_rss_bytes
    if memory_budget_bytes < worker_rss:
        raise ValueError("memory budget cannot fit one conservative worker")
    memory_cap = memory_budget_bytes // worker_rss
    return min(configured_max, available_cores - reserve_cores, memory_cap)


def p95_peak_rss_bytes(
    dispositions: tuple[WorkDisposition, ...],
) -> int | None:
    """Return the conservative nearest-rank p95 peak RSS, if observed."""

    if not all(isinstance(item, WorkDisposition) for item in dispositions):
        raise TypeError("p95_peak_rss_bytes expects WorkDisposition values")
    observed = sorted(
        item.peak_rss_bytes
        for item in dispositions
        if item.peak_rss_bytes is not None and item.peak_rss_bytes > 0
    )
    if not observed:
        return None
    rank = max(0, math.ceil(0.95 * len(observed)) - 1)
    return observed[rank]


@dataclass(frozen=True, slots=True)
class ShardHistoryEstimate:
    """Measured p95 resource estimates for one concrete pytest shard."""

    shard: str
    elapsed_seconds_p95: float | None
    peak_rss_bytes_p95: int | None

    def __post_init__(self) -> None:
        if type(self.shard) is not str or not self.shard.strip():
            raise ValueError("ShardHistoryEstimate.shard must be non-empty text")
        for field_name in ("elapsed_seconds_p95",):
            value = getattr(self, field_name)
            if value is not None and (
                isinstance(value, bool)
                or type(value) is not float
                or value < 0
                or not math.isfinite(value)
            ):
                raise ValueError(f"ShardHistoryEstimate.{field_name} must be finite and non-negative")
        if self.peak_rss_bytes_p95 is not None and (
            type(self.peak_rss_bytes_p95) is not int or self.peak_rss_bytes_p95 < 1
        ):
            raise ValueError("ShardHistoryEstimate.peak_rss_bytes_p95 must be positive or None")


def _nearest_rank_p95(values: list[int] | list[float]) -> int | float | None:
    """Return a deterministic nearest-rank p95 for non-empty observations."""

    if not values:
        return None
    ordered = sorted(values)
    rank = max(0, math.ceil(0.95 * len(ordered)) - 1)
    return ordered[rank]


def shard_history_estimates(
    path: Path,
    shards: tuple[str, ...],
) -> dict[str, ShardHistoryEstimate]:
    """Extract per-shard p95 timing/RSS observations from JSONL history.

    Malformed or foreign records are observations without scheduling authority;
    they are ignored here and therefore leave that shard missing.  Packing
    then uses ``MISSING_SHARD_RSS_BYTES`` instead of treating the shard as
    zero-cost.
    """

    elapsed_by_shard: dict[str, list[float]] = {shard: [] for shard in shards}
    rss_by_shard: dict[str, list[int]] = {shard: [] for shard in shards}
    for record in load_shard_timing_records(path):
        if record.get("kind") != "lawvm_pytest_shard_timing":
            continue
        shard = record.get("shard")
        if not isinstance(shard, str) or shard not in elapsed_by_shard:
            continue
        elapsed = record.get("elapsed_seconds")
        if isinstance(elapsed, (int, float)) and not isinstance(elapsed, bool) and elapsed >= 0:
            elapsed_by_shard[shard].append(float(elapsed))
        raw_disposition = record.get("work_disposition")
        if raw_disposition is None:
            continue
        try:
            disposition = WorkDisposition.from_wire(raw_disposition)
        except (TypeError, ValueError):
            continue
        expected_work_id = f"pytest-shard:{shard}"
        if disposition.work_id != expected_work_id:
            continue
        peak = disposition.peak_rss_bytes
        if peak is not None and peak > 0:
            rss_by_shard[shard].append(peak)

    estimates: dict[str, ShardHistoryEstimate] = {}
    for shard in shards:
        elapsed = _nearest_rank_p95(elapsed_by_shard[shard])
        rss = _nearest_rank_p95(rss_by_shard[shard])
        estimates[shard] = ShardHistoryEstimate(
            shard=shard,
            elapsed_seconds_p95=float(elapsed) if elapsed is not None else None,
            peak_rss_bytes_p95=int(rss) if rss is not None else None,
        )
    return estimates


def memory_derived_worker_cap_from_dispositions(
    *,
    configured_max: int,
    available_cores: int,
    reserve_cores: int,
    memory_budget_bytes: int,
    dispositions: tuple[WorkDisposition, ...],
    conservative_fallback_rss_bytes: int,
) -> int:
    """Derive a cap from typed history without treating missing history as zero."""

    return memory_derived_worker_cap(
        configured_max=configured_max,
        available_cores=available_cores,
        reserve_cores=reserve_cores,
        memory_budget_bytes=memory_budget_bytes,
        measured_p95_worker_rss_bytes=p95_peak_rss_bytes(dispositions),
        conservative_fallback_rss_bytes=conservative_fallback_rss_bytes,
    )


def memory_derived_worker_cap_from_history(
    *,
    configured_max: int,
    available_cores: int,
    reserve_cores: int,
    memory_budget_bytes: int,
    history: WorkDispositionHistory,
    conservative_fallback_rss_bytes: int,
) -> int:
    """Derive a cap only from a complete, explicitly selected history."""

    if not isinstance(history, WorkDispositionHistory):
        raise TypeError("history must be WorkDispositionHistory")
    if not history.complete:
        first = history.rejections[0]
        raise ValueError(
            "timing disposition history is incomplete; "
            f"record {first.record_index}: {first.reason}"
        )
    return memory_derived_worker_cap_from_dispositions(
        configured_max=configured_max,
        available_cores=available_cores,
        reserve_cores=reserve_cores,
        memory_budget_bytes=memory_budget_bytes,
        dispositions=history.dispositions,
        conservative_fallback_rss_bytes=conservative_fallback_rss_bytes,
    )


def order_work_estimates(
    estimates: tuple[WorkEstimate, ...],
) -> tuple[WorkEstimate, ...]:
    """Order independent work longest-first while preserving canonical ties."""

    if not all(isinstance(estimate, WorkEstimate) for estimate in estimates):
        raise TypeError("order_work_estimates expects WorkEstimate values")

    def sort_key(estimate: WorkEstimate) -> tuple[float, float, int]:
        # Unknown estimates sort last; a caller may still apply a conservative
        # resource cap, but must not let an absent measurement look expensive.
        wall = estimate.wall_seconds_p95 if estimate.wall_seconds_p95 is not None else -1.0
        rss = estimate.rss_bytes_p95 if estimate.rss_bytes_p95 is not None else -1.0
        return (-wall, -rss, estimate.output_ordinal)

    return tuple(sorted(estimates, key=sort_key))

# LawVM's deterministic compiler does not use BLAS-style numeric kernels.  A
# transitive optional dependency (for example NumPy imported by a test helper)
# can nevertheless initialize a large native thread pool in every xdist
# worker.  Keep that hidden multiplier bounded; callers doing a deliberate
# numeric workload can opt into a larger budget with LAWVM_NATIVE_THREADS.
_NATIVE_THREAD_ENV_VARS: tuple[str, ...] = (
    "OMP_NUM_THREADS",
    "OMP_THREAD_LIMIT",
    "OPENBLAS_NUM_THREADS",
    "MKL_NUM_THREADS",
    "BLIS_NUM_THREADS",
    "GOTO_NUM_THREADS",
    "NUMEXPR_NUM_THREADS",
    "VECLIB_MAXIMUM_THREADS",
)


def _native_thread_env(base_env: dict[str, str] | None = None) -> dict[str, str]:
    """Return a child environment with one explicit native-thread budget.

    The budget is intentionally independent of pytest/xdist worker count:
    process-level parallelism is the runner's visible scheduling control, while
    native math libraries are not part of LawVM's semantic execution path.
    """

    env = dict(os.environ if base_env is None else base_env)
    raw_budget = env.get("LAWVM_NATIVE_THREADS", "1").strip()
    if not raw_budget.isdigit() or int(raw_budget) < 1:
        raise ValueError("LAWVM_NATIVE_THREADS must be a positive integer")
    for name in _NATIVE_THREAD_ENV_VARS:
        env[name] = raw_budget
    return env

EXCLUDED_TESTS = {
    "test_fi_citation_routing.py": "large skip-heavy/gold-style corpus route inventory",
}

SHARD_PATTERNS: dict[str, tuple[str, ...]] = {
    "boundary": (
        "test_fi_conformance.py",
    ),
    # LawVM Semantic HTTP API package (src/lawvm/api/) and its tests.
    "api": (
        "test_api_domain.py",
        "test_api_service.py",
        "test_api_http.py",
        "test_api_regime_artifacts.py",
        "test_api_interval_and_version_projection.py",
        "test_transition_projection_conservation.py",
        # Service/HTTP interaction file; the name does not match test_api_*.py.
        "test_interaction_2026_10_30_api.py",
    ),
    # Distributable-substrate tests (tests/substrate/).
    # These live under the tests/substrate/ subdirectory; their shard patterns
    # use the "substrate/" prefix so _all_test_files() + run_shard resolve them
    # correctly.  The wildcard catches all existing substrate unit tests plus
    # the committed prototype-pack acceptance test (§17).
    "substrate": (
        "substrate/test_*.py",
        "test_injected_clock_determinism.py",
        "test_core_ambient_effects_ratchet.py",
        "test_fi_pipeline_gold_batch.py",
        "test_fi_manual_claims_native.py",
        "test_fi_manual_claims_slice3.py",
        "test_fi_xml_manual_frontier_claims.py",
        "test_fi_validate_claims_cli.py",
        "test_fi_propose_claims_cli.py",
        # Repo-root substrate interaction file. The substrate/ prefix glob does
        # not match it, and it is not a tests/substrate/ unit test.
        "test_interaction_2026_10_30_substrate.py",
        "test_audit_2026_10_30_checker_roots.py",
    ),
    "estonia_sources": (
        "test_clause_ast_ee_validation.py",
        "test_ee_act_identity_registry.py",
        "test_ee_archive_guard.py",
        "test_ee_archive_only_pair_reader.py",
        "test_ee_bench.py",
        "test_ee_authority_grounding.py",
        "test_ee_source_consumer_census.py",
        "test_ee_source_binding_observation.py",
        "test_ee_snapshot_identity.py",
        "test_ee_compare_normalization.py",
        "test_ee_consolidation_candidates_cli.py",
        "test_ee_consolidation_error_candidates.py",
        "test_ee_cli_readonly_replay.py",
        "test_ee_fetch_diagnostics.py",
        "test_ee_fetch.py",
        "test_ee_frontier.py",
        "test_ee_guard_liveness.py",
        "test_ee_inline_directive_shape_a.py",
        "test_ee_invariant_bisect.py",
        "test_ee_structural_invariants.py",
        "test_ee_unrecognized_source_shape.py",
        "test_ee_inspect_source.py",
        "test_ee_new_tools.py",
        "test_ee_pair_planning.py",
        "test_ee_replay_summary.py",
        "test_ee_replayability_frontier.py",
        "test_ee_reporting_tools.py",
        "test_ee_residual_inventory.py",
        "test_ee_self_consistency.py",
        "test_ee_source_adjudication.py",
        "test_ee_source_anchor.py",
        "test_ee_tool_promotions.py",
        "test_ee_op_provenance_totality.py",
        # Fail-loud guard-liveness companions for the EE source/tool lanes.
        "test_ee_anchor_manifest_fail_loud.py",
        "test_ee_bench_fail_loud.py",
        "test_ee_corpus_fail_loud.py",
        "test_ee_corpus_inventory.py",
        "test_ee_rt_discovery.py",
        "test_ee_source_acquisition.py",
        "test_ee_frontier_fail_loud.py",
        "test_ee_self_consistency_fail_loud.py",
    ),
    "estonia_replay_semantics": (
        "test_ee_amendment_subject_replay.py",
        "test_ee_apply_conserved.py",
        "test_ee_apply_semantics.py",
        "test_ee_apply_filter_result.py",
        # §2.9 guard-liveness: EE as first non-UK/non-FI consumer of the core
        # per-op mutation-boundary (D1) + commencement-effect totality (D7) audits.
        "test_ee_per_op_audit_probe.py",
        # §2.5 retirement parity gate for the EE same-moment cross-act detector.
        "test_ee_cross_act_same_moment_parity.py",
        # D7 deepcopy migration tests for estonia/target_resolution.py.
        "test_ee_target_resolution_deepcopy.py",
        # Typed-until-nest pins for estonia/target_resolution parse-rejection
        # coverage (TargetResolutionCoverage stays typed through nest).
        "test_ee_target_resolution_typed.py",
        "test_ee_blame_provision_walk.py",
        "test_ee_instruction_waist.py",
        "test_ee_parser_normalization.py",
        "test_ee_global_text_replace_exclusion_fail_closed.py",
        "test_ee_cross_act_transitional_repeal_finding.py",
        "test_ee_html_op_item_split_accounting.py",
        "test_ee_subitem_target_case_forms.py",
        "test_ee_same_moment_ambiguity.py",
        # Wave 0 ordering-kernel cutover parallel-run equality gate (EE).
        "test_ee_order_ops_parallel_run.py",
        # Wave 3 apply-seam cutover parallel-run equality gate (EE) + the first
        # real frontend ingestion of core ``assert_coverage_totality``.
        "test_ee_apply_seam_parallel_run.py",
        "test_ee_coverage_totality_ingestion.py",
        # XP-06 (#107): EE per-op WriteReceipt emission — closes the carrier gap
        # (EE was the only frontend with zero WriteReceipt construction sites)
        # via estonia/ee_write_receipts.emit_ee_op_receipt threaded into
        # apply_ee_ops through the additive write_receipts_out opt-in sink.
        "test_ee_write_receipt.py",
        # Qualification-only section-renumber programme ordering census; it
        # drives the real apply seam without changing replay authority.
        "test_ee_section_renumber_order_qualification.py",
        # Qualification-only payload-less section-range selection census; it
        # drives the real apply seam without changing replay authority.
        "test_ee_section_range_selection_qualification.py",
        # Qualification-only payload-less subsection label-range selection
        # census; it drives the real apply seam without changing authority.
        "test_ee_subsection_label_range_selection_qualification.py",
        # Qualification-only payload-bearing item-range replacement census;
        # it drives the real apply seam without changing authority.
        "test_ee_item_range_replace_selection_qualification.py",
        # Qualification-only sentence-scoped section replacement census; it
        # drives the real apply seam without changing authority.
        "test_ee_sentence_scoped_section_replace_qualification.py",
        # Qualification-only subsection introductory-text scope census; it
        # drives the real apply seam without changing authority.
        "test_ee_subsection_intro_scope_qualification.py",
        # Qualification-only case-inflected text rewrite census; it drives the
        # real apply seam without changing morphology or replay authority.
        "test_ee_case_inflected_text_rewrite_qualification.py",
        # Qualification-only global text-rewrite exclusion census; it drives
        # the real apply seam without changing exclusion or replay authority.
        "test_ee_global_text_rewrite_exclusion_qualification.py",
        # Qualification-only global text-rewrite chapter-scope census; it
        # drives the real apply seam without changing scope or replay authority.
        "test_ee_global_text_rewrite_scope_qualification.py",
        # Qualification-only global text-rewrite selector census; it drives
        # the real apply seam without changing selector or replay authority.
        "test_ee_global_text_rewrite_selector_qualification.py",
        # Qualification-only global text-rewrite mode census; it drives the
        # real apply seam without changing mode or replay authority.
        "test_ee_global_text_rewrite_mode_qualification.py",
        # Qualification-only global text-rewrite replacement-value census; it
        # drives the real apply seam without changing payload or replay authority.
        "test_ee_global_text_rewrite_replacement_qualification.py",
        # Bounded structural-repeal state/root pilot: typed target binding,
        # occupancy transitions, sealed legal-state values, and independent
        # checker/release witnesses stay with replay semantics.
        "test_ee_repeal_state_bounded.py",
        # #108-EE: LS-01 per-op mutation-boundary BLOCK mode. The chapter-nesting
        # declaration fix (_ee_resolved_boundary_prefixes) drives the real-corpus
        # boundary-escape count to 0, then flips boundary_mode "off" -> "block".
        "test_ee_boundary_enforcement.py",
    ),
    "estonia_replay_logic": (
        "test_ee_exact_section_replace.py",
        "test_ee_replay_logic.py",
        # Cancelled-pending ref filter parses each amendment once.
        "test_ee_cancelled_pending_ref_single_parse.py",
        # Typed-until-nest pins for estonia/replay RT-XML source-lane evidence.
        "test_ee_replay_source_lane_typed.py",
        "test_ee_structural_op_witness_tagging.py",
        "test_ee_witness_attribution.py",
    ),
    "japan_sources": (
        "test_japan_*.py",
        # IAE-03 two-waist false-locality transfer witness for the Japan XML
        # amendment observation profile.
        "test_iae_two_waist_discovery.py",
        # Phrase-replacement interaction file; the name does not match test_japan_*.py.
        "test_interaction_2026_10_30_japan_phrase.py",
    ),
    "norway": (
        "test_no_*.py",
        "test_norway_*.py",
        # Lane N observation-only cross-frontend falsifier hostiles (tests-local checker).
        "test_lane_n_norway_cross_frontend_pure_hostiles.py",
        # Norway text-replace interaction file; the name does not match test_norway_*.py.
        "test_interaction_2026_10_30_norway.py",
    ),
    "new_zealand_sources": (
        "test_new_zealand_acquisition.py",
        "test_new_zealand_closure.py",
        "test_new_zealand_dates.py",
        "test_new_zealand_dependencies.py",
        "test_new_zealand_html_source.py",
        # Source-artifact owner test for the bounded second-family history
        # qualification; keep it with NZ acquisition/history rather than
        # letting the shard validator route it to misc.
        "test_new_zealand_source_artifact.py",
        "test_new_zealand_source_tree.py",
        "test_new_zealand_version_diff.py",
        # Read-only NZ second-family source-history crosswalk; version labels
        # and diffs remain evidence while substrate owners stay blocked.
        "test_new_zealand_source_history_qualification.py",
        # Archive-backed source-history account; source/evidence-plane only.
        "test_new_zealand_source_history_adapter.py",
        "test_nz_legal_text_compose.py",
    ),
    "korea_sources": (
        "test_korea_acquisition.py",
        "test_korea_legalize.py",
        "test_korea_observed_index.py",
        "test_korea_observed_state.py",
        "test_korea_source_benchmark.py",
        "test_korea_stream_mirror.py",
        "test_korea_replay.py",
        "test_korea_replay_benchmark.py",
        "test_korea_history_witness.py",
        # Typed-until-nest pins for korea/acquisition source-lane evidence.
        "test_korea_source_lane_typed.py",
    ),
    "new_zealand_effects": (
        "test_new_zealand_actual_replay.py",
        "test_new_zealand_actual_replay_structural.py",
        "test_new_zealand_actual_replay_corpus_smoke.py",
        "test_new_zealand_bench_regression.py",
        "test_new_zealand_chain_replay.py",
        "test_new_zealand_chain_replay_corpus.py",
        "test_new_zealand_chain_replay_idempotency_smoke.py",
        "test_nz_same_moment_ambiguity.py",
        "test_new_zealand_commencement.py",
        "test_new_zealand_dry_run.py",
        # Version-id parse memo. Same dry-run reader as the file above.
        "test_new_zealand_archived_version_parse_cache.py",
        "test_new_zealand_dry_run_corpus.py",
        "test_new_zealand_dry_run_divergence.py",
        "test_new_zealand_dry_run_insert.py",
        "test_new_zealand_dry_run_north_star.py",
        "test_new_zealand_dry_run_oracle.py",
        "test_new_zealand_dry_run_replace.py",
        "test_new_zealand_dry_run_text_replace.py",
        "test_new_zealand_effect_candidates.py",
        "test_new_zealand_effect_preflight.py",
        "test_new_zealand_effect_readiness.py",
        "test_new_zealand_instruction_payload_words.py",
        "test_new_zealand_instruction_workqueue.py",
        "test_new_zealand_substitution_scope_refusal.py",
        "test_new_zealand_oracle_normalization.py",
        "test_new_zealand_self_consistency.py",
        "test_nz_surface_reuse.py",
        "test_new_zealand_text_comparison.py",
    ),
    "new_zealand_reports": (
        "test_new_zealand_agreement.py",
        "test_new_zealand_agreement_taxonomy.py",
        "test_new_zealand_bench.py",
        "test_new_zealand_bench_corpus.py",
        "test_new_zealand_benchmark.py",
        "test_new_zealand_benchmark_declaration.py",
        "test_new_zealand_evidence_pack.py",
        "test_new_zealand_frontier_work_items.py",
        "test_new_zealand_operation_surface.py",
        "test_new_zealand_payload_surface.py",
        "test_new_zealand_spec_ledger.py",
    ),
    # Poland owns a source-first frontend with a conservative semantic v1.
    # Keep its tests on a dedicated bounded shard without advertising it as a
    # complete corpus replay frontend in the broader ``frontends`` group.
    "poland": (
        "test_poland_*.py",
        "test_poland_amendment_leaf_admission.py",
    ),
    "sweden_fetch": (
        "test_sweden_fetch.py",
    ),
    "sweden_misc": (
        "test_sweden_grafter.py",
        "test_sweden_tools.py",
        # Swedish inline-repeal stub is the small source/replay contract that
        # does not match the broader ``test_sweden_*`` family globs.
        "test_sweden_source_history.py",
        # Read-only second-frontend cross-plan audit: Sweden source-account
        # facts remain separate from finite-selection/CNF/public owners.
        "test_sweden_second_frontend_qualification.py",
        "test_sv_inline_repeal_stub.py",
        # iter4 W1 C2: applies-raise scan-lane bucketing integration test (drives
        # apply_raise through scan_se_official_replay_act → asserts
        # BenchStatus.CRASH, not SOURCE_UNAVAILABLE).
        "test_se_apply_raise_bucketing.py",
        # SE conserved apply wrapper fire-drill tests (AGENTS.md §1.8, §2.9).
        "test_se_apply_conserved.py",
        # Official-act lowering needs an action phrase per planned effect.
        "test_se_official_clause_action_witness.py",
        # Unclaimed payload, and a word substitution beside another effect.
        "test_se_unclaimed_payload_and_mixed_clause.py",
        # Later-chain reverse renumber placeholder removal finding.
        "test_se_later_chain_placeholder_removal.py",
        # §1.7 same-moment cross-act ambiguity pre-pass wired into apply_se_ops
        # through lawvm.core.cross_act_same_moment.
        "test_se_same_moment_ambiguity.py",
        # Wave 0 ordering-kernel parallel-run equality gate: old direct-detector
        # path == new order_ops(se_ordering_profile()) path on the SE corpus
        # (ordered ops + findings), driving the real apply_se_ops fold.
        "test_se_order_ops_parallel_run.py",
        # §2.9 per-op mutation-boundary probe wired into apply_se_ops
        # (observation-only, env-gated, default-off; consumes the core
        # lawvm.core.mutation_boundary_proof.audit_op_mutation_boundary).
        "test_se_mutation_boundary_per_op_probe.py",
        # Wave 2 apply-seam cutover parallel-run equality gate: seam-based
        # apply_se_ops == pre-cutover materialized statute + adjudications, AND
        # the seam-synthesized WriteReceipts are byte-identical to SE's existing
        # se_replay_write_receipts production emitter (the Wave-2 deliverable).
        "test_se_apply_seam_parallel_run.py",
        # Byte-span SourceAnchor arm for Sweden : REACHABLE via a
        # separate UTF-8 anchor artifact (json.dumps(act, ensure_ascii=False)) +
        # per-op clause raw_text. The canonical compile artifact is UNCHANGED;
        # only the anchor source is re-encoded. Pins per-op granularity, byte-exact
        # re-verification, honest None, and grounding-neutrality.
        "test_se_source_anchor.py",
        # EV-05 execution-authorization proof carrier: SE mints/reads a typed
        # ExecutionAuthorization from each op's affecting-act identity so the
        # universal apply-seam EV-05 observe gate goes quiet on authorized ops
        # and fires on the unauthorized residue (observe-only, byte-identical).
        # AM-01 is intentionally NOT wired (SE has no Parsed-vs-Recovered signal).
        "test_se_proof_carrier.py",
        # Sweden replay interaction file (grafter targets plus official-chain
        # conservation). The name matches neither sweden_fetch nor test_sweden_*.py.
        "test_interaction_2026_10_30_sweden.py",
    ),
    "uk": (
        "test_uk_*.py",
        "test_uk_whole_act_action_family.py",
        "test_ops_uk.py",
        "test_regex_batch6_perf.py",
        # #186 §4.2 item 4 / §7 delta #4: UK_LABEL_ALGEBRA, the DECLARED,
        # conformance-tested mirror of UK's numeric-stem + ``4A`` / ``4ZA`` insert
        # label calculus. Each op is bound to UK's ACTUAL label code
        # (_label_sort_key / _clean_num / _next_same_stem_alnum_label). Not matched
        # by the ``test_uk_*`` glob (name is ``test_label_algebra_uk``), so pinned
        # explicitly. Parallel-first: grafter insert-path routing deferred.
        "test_label_algebra_uk.py",
        # UK interaction file; the name does not match test_uk_*.py.
        "test_interaction_2026_10_30_uk.py",
        # Cross-frontend text-occurrence and unique-target interaction files.
        # They sit with the UK replay text/target tests (test_uk_text_selectors.py,
        # test_uk_replay_target_lookup_typed.py). A second pin would double-own
        # any file the test_uk_* glob already matches, so these exact names only.
        "test_interaction_2026_10_30_occurrence.py",
        "test_interaction_2026_10_30_unique_target.py",
        "test_audit_2026_10_30_occurrence_selection.py",
    ),
    "eu": (
        "test_eu_*.py",
        # Tests nested under tests/eu/ subdirectory.
        "eu/test_eu_*.py",
        # EU replay interaction file; the name does not match test_eu_*.py.
        "test_interaction_2026_10_30_eu_replay.py",
        "test_audit_2026_10_30_eu_replay.py",
    ),
    "starter": (
        # Generic scaffold/starter frontend tests. The U.S. federal jurisdiction
        # frontend tests (``test_jurisdiction_starter_us_federal_*.py``) are owned
        # by the dedicated ``us_federal`` shard below, so this glob is scoped to
        # the blocked-P5 scaffold test to avoid double-ownership.
        "test_blocked_p5_scaffold.py",
        "test_open_law_frontend.py",
        "test_open_law_belief_revision.py",
        "test_scaffold_tool.py",
        "test_switzerland_*.py",
    ),
    "us_federal": (
        "test_jurisdiction_starter_us_federal_*.py",
        "test_us_act_name_registry.py",
        "test_us_classification_tables.py",
        "test_us_release_points.py",
        "test_us_release_point_coordinate.py",
        "test_us_measurement.py",
        "test_us_classifier_admission.py",
        "test_us_temporal_overlays.py",
        "test_us_codification_ledger.py",
        "test_us_structured_state.py",
        "test_us_amendatory_effective_condition.py",
        "test_us_amendatory_each_place_scope.py",
        "test_us_target_prose_href_disagreement.py",
        "test_us_nonpositive_unquoted_citation.py",
        "test_us_source_account.py",
        "test_us_source_anchor.py",
        "test_us_table3_import.py",
        "test_us_table3_resolver.py",
        "test_us_usc_release_import.py",
        "test_us_uslm_parser.py",
        "test_us_write_receipts.py",
        "test_us_apply_seam_boundary.py",
        # EV-05 execution-authorization proof carrier for the US char-span apply
        # lane (``us_federal/apply_profile.py`` mint/read + resolver wiring).
        "test_us_proof_carrier.py",
        # task #105: US same-moment cross-act conflict detection + ordering parity
        # (``us_federal/us_ordering.py`` routed through the shared ``order_ops``).
        "test_us_same_moment.py",
        # #186 §4.2 item 4 / §7 delta #4: US_LABEL_ALGEBRA, the DECLARED,
        # conformance-tested mirror of the US Code numeric-stem + ``106A`` letter
        # insert label calculus. Each op is bound to the SHARED label code the US
        # frontend orders on (default_label_sort_key / normalized_label_key); the
        # successor is synthesized from that decomposition (no standalone US
        # next-label helper). Not matched by the ``test_jurisdiction_starter_*`` /
        # ``test_us_*`` globs (name is ``test_label_algebra_us``), so pinned
        # explicitly. Parallel-first: grafter insert-path routing deferred.
        "test_label_algebra_us.py",
    ),
    "finland_sources": (
        # Source-coordinate provenance joins acquisition-owned XML paths with
        # parser-owned evidence; its real witness remains evidence-only.
        "test_fi_source_coordinate_provenance.py",
        # P0 FI pilot DRAFT scope manifest (1021/2000 → 283/1995 §2): the
        # source-owned occurrence enumeration + honest pre-D2 per-axis statuses.
        "test_fi_draft_scope_manifest.py",
        "test_fi_amendment_index.py",
        "test_fi_effective_date_authority.py",
        "test_fi_candidate_account.py",
        "test_fi_draft_pilot_default_route.py",
        "test_fi_validation_traversal.py",
        "test_fi_transition_reconstruction.py",
        "test_fi_candidate_qualification.py",
        "test_fi_closed_label_account.py",
        "test_fi_machine_cue_account.py",
        "test_fi_substitutions_occurrence.py",
        "test_fi_amendment_selection_residuals.py",
        "test_fi_applicable_amendment_selection_check.py",
        # W3A compiler-source selection (requirement/universe/read/input + C1
        # process WAIST #1 handoff). Interim pin on finland_sources until a
        # dedicated compiler_source_selection shard exists.
        "test_w3a_nofallback_pure_hostiles.py",
        "test_w3a_compiler_source_selection_universe.py",
        "test_w3a_compiler_source_selection_selection_read.py",
        "test_w3a_compiler_source_selection_staged_input.py",
        "test_w3a_compiler_source_selection_pac_consume.py",
        "test_w3a_compiler_source_selection_process_handoff.py",
        "test_w3a_compiler_source_selection_maintained_caller.py",
        "test_w3a_compiler_source_selection_checker_regressions.py",
        # The selection checker does not call the producer as its expected decision.
        "test_fi_selection_checker_independent.py",
        "test_w3a_isolate_raw_source_correction.py",
        "test_w3a_selected_compilation_account.py",
        "test_w3a_selected_compilation_failure.py",
        # W3B Gate-3 observation scaffold (tests-local source-unit conservation
        # checker only; not production compiler authority). Interim pin until
        # dedicated source_unit_compilation shard exists.
        "test_w3b_source_unit_pure_hostiles.py",
        # Amendment-vertical source-plan + source-unit S0/S1 owners (Finland-local).
        "test_fi_amendment_source_plan_unit_s0.py",
        # Selected digest and revision join the receiving hash and formula revision.
        "test_fi_unit_selected_revision_join.py",
        # A PRODUCED plan cannot carry a noncompile required row.
        "test_fi_plan_produced_noncompile_row.py",
        "test_fi_amendment_source_plan_unit_owned_redirect.py",
        "test_fi_amendment_source_plan_unit_selected_branch_census.py",
        # W3B post-CLOSE Route B fail-closed maintained-compat obligation.
        "test_w3b_post_close_compat_route_b_fail_closed.py",
        "test_fi_filter_conservation.py",
        "test_fi_source_xml_label_policy_audit.py",
        "test_fi_backfill_finlex_consolidated_versions.py",
        "test_fi_by_name.py",
        "test_fi_corpus_archive_guard.py",
        "test_fi_source_readonly_archives.py",
        "test_fi_corpus_graph.py",
        "test_fi_corpus_lints.py",
        "test_fi_editorial_filter.py",
        "test_fi_editorial_num_label.py",
        "test_fi_editorial_notice.py",
        "test_corpus_surface_graph_export.py",
        "test_fi_finlex_*.py",
        "test_fi_name_registry_build.py",
        "test_fi_scan_absent_ajantasa.py",
        "test_fi_scan_annotations.py",
        "test_fi_source_model.py",
        "test_fi_source_dump.py",
        # Read-only FI ReplayResult source-history crosswalk: checkpoint labels
        # remain evidence while the durable source-account/universe owner is
        # explicitly blocked.
        "test_fi_source_history_qualification.py",
        # The explicit source-formula carriage exercises acquisition, parser,
        # and the maintained physical-occurrence account on one process seam.
        "test_fi_source_formula_carriage.py",
        "test_fi_amendment_member_effect.py",
        "test_fi_actual_enacted_fixed_date_plan.py",
        # The 2023/127 candidate universe is not consulted for another parent.
        "test_fi_owned_original_source_universe.py",
        "test_fi_actual_enacted_fixed_date_plan_boundary.py",
        "test_fi_actual_enacted_fixed_date_plan_verification.py",
        "test_fi_actual_enacted_fixed_date_plan_verification_adversarial.py",
        "test_fi_compiled_exact_section_replace.py",
        "test_fi_compiled_exact_section_replace_determinism.py",
        "test_fi_compiled_exact_section_replace_verification.py",
        "test_fi_compiled_exact_section_replace_verification_adversarial.py",
        "test_fi_exact_prestate_admission.py",
        "test_fi_structural_replace_transition.py",
        # One eligible row plus one unavailable row stays unavailable.
        "test_fi_binder_terminal_first.py",
        "test_fi_structural_replace_consumer.py",
        "test_fi_selected_family_predecessor_absence.py",
        # Selected-binding completer exception-surface + account-conservation
        # adversarial tests — same selected-family/shard owner.
        "test_fi_selected_binding_exception_surface.py",
        "test_fi_second_eligible_shape.py",
        "test_fi_history_pit_e2.py",
        # Checked-transition history ingress: the Finland adapter and its
        # receiving checker reseal the same real fixtures as the 2C tests.
        "test_fi_checked_transition_history_ingress.py",
        "test_fi_checked_transition_history_ingress_check.py",
        # Member-emission family checks exercise the same FI ingress and Core
        # receiving relation with action-specific payload carriers.
        "test_fi_intro_facet_member_emission.py",
        "test_fi_item_paragraph_member_emission.py",
        "test_fi_section_child_snapshot_member_emission.py",
        "test_fi_section_insert_member_emission.py",
        "test_fi_section_repeal_member_emission.py",
        "test_fi_single_section_removal_member_emission.py",
        "test_fi_sparse_target_complete_member_emission.py",
        "test_fi_subsection_insert_member_emission.py",
        "test_fi_temporary_section_replace_member_emission.py",
        # Selected unit partition and actual invocation subject at the same
        # FI receiving owner (real maintained pairs + substitution adversarial).
        "test_fi_selected_unit_partition_receiving.py",
        "test_fi_unassigned_sparse_emission.py",
        # FI source-LO transport, emission-projection custody, commitment
        # seals, and native process-return controls for unassigned sparse
        # emission — same FI ingress owner as the sibling emission tests.
        "test_fi_sparse_source_lo_transport.py",
        "test_fi_sparse_emission_projection.py",
        "test_lane_f_absent_originals_pure_hostile.py",
        "test_lane_f_endpoint_mismatch_pure_hostile.py",
        "test_lane_f_state_region_pure_hostile.py",
        "test_lane_f_duplicate_path_pure_hostile.py",
        "test_lane_f_scope_narrow_envelope_pure_hostile.py",
        "test_fi_sparse_projection_commitments.py",
        "test_fi_sparse_projection_native.py",
        "test_fi_maintained_checked_history.py",
        "test_fi_parent_compiler_preparation.py",
        "test_fi_parent_outside_dispatch.py",
        "test_fi_outside_ordinary_composition.py",
        # Anchored FI historical-source bundle adapter: source/evidence-plane
        # crosswalk qualification belongs with the existing source-history
        # owner rather than falling into the unassigned-test residual.
        "test_fi_source_history_adapter.py",
        # Real commencement qualification exercises the same source/effective-
        # date owner and must not remain an unassigned affected-gate residual.
        "test_fi_qualified_commencement_real.py",
        "test_fi_r4a_selection_owner_audit.py",
        "test_fi_r6b_archive_history_census.py",
        # FI-C0 creation-witness census: real replay occurrence population plus
        # synthetic exact ABSENT -> SUBSTANTIVE falsifiers.
        "test_fi_creation_witness_census.py",
        # W3C FI-BASE shadow observation hostiles (tests-local; no CheckedFinlandBaseOrigin).
        "test_w3c_fibase_shadow_pure_hostiles.py",
        # Observation-only Finland base-source-set compute + independent checker
        # (DQ §28 first land; no genesis mint / serving cutover).
        "test_fi_base_source_set.py",
        "test_fi_base_source_set_witnesses.py",
        # Observation-only Finland exact source topology (§2.1; BANK; no mint).
        "test_fi_exact_source_topology.py",
        "test_fi_exact_source_topology_witnesses.py",
        "test_fi_exact_source_topology_linear.py",
        "test_fi_exact_source_topology_check_reuse.py",
        # Scoped source→legal topology evidence (§2.2 / W4A-2; BANK; no mint).
        "test_fi_scoped_source_legal_topology.py",
        # Observation-only Finland enactment-genesis shadow (§14 step 3; BANK).
        "test_fi_enactment_genesis.py",
        "test_fi_enactment_genesis_witnesses.py",
        # WITHHOLD-honest FPCP producer/checker + refusal handoff, including
        # source-span disposition successor qualification (no helper flip).
        "test_fi_fragment_programme_claims.py",
        # Operative paragraph grammar and J3 receiving for the
        # source-construction account. Same FPCP owner. No checked-origin mint.
        "test_fi_operative_source_construction.py",
        "test_fi_source_construction_j3_fail_closed.py",
        # Versioned exact-source clause, rich and complete inline accounting;
        # source-owned fragment readiness, with full-work origin withheld.
        "test_fi_source_revision_inline_condition.py",
        "test_fi_source_revision_inline_spans.py",
        "test_fi_source_revision_rich_correspondence.py",
        "test_fi_source_owned_programme_readiness.py",
        "test_fi_original_section_construction.py",
        "test_fi_heading_optional_plain_section.py",
        "test_fi_original_body_programme.py",
        "test_fi_original_source_scope.py",
        "test_fi_checked_base_class_close.py",
        "test_fi_reusable_documentary_slots.py",
        # Composition checker on the 2023/127 readiness opt-in. No origin mint.
        "test_fi_j3_composition_check.py",
        # External citation of that fragment programme. Full-work origin stays unset.
        "test_fi_fragment_programme_checked_reference.py",
        # J4 original-enactment source-completeness join. Observation account
        # stays OPEN; no checked origin and no selected-legal-state mint.
        # J1 regulated-action validity condition. Checker plus FPCP retention.
        # The condition is not decree expiry and does not discharge the residual.
        "test_fi_regulated_action_validity_condition.py",
        "test_fi_j4_original_enactment_source_completeness.py",
        # Checked absence requires the work, both queries, and a real read.
        "test_fi_absence_exact_subject.py",
        # Citation roots are not copied from the candidate; depth is per context.
        "test_fi_composition_citation_and_depth.py",
        # Transparent direct-section family assembly: route + non-positive
        # refusal only (bounded; no positive assembly / mint / serving).
        "test_transparent_direct_section_family_assembly_refusal.py",
        # Independent predecessor capture (native XML + static seed rows;
        # BANK; no mint / serving / prepare_replay_plan claim).
        "test_fi_independent_predecessor_capture.py",
        # FI-C0B canonical INSERT/apply population and the conditional FI-C1
        # observation-only projection; all rows remain evidence, never replay
        # or admission authority.
        "test_fi_creation_canonical_population.py",
        # A3a banked ordinary-candidate population scaffold; evidence-only and
        # intentionally not wired to replay/apply authority.
        "test_fi_ordinary_candidate_population.py",
        # D2+D3 e2e: native-PDF SourceDocumentIR ingest + determinism firewall
        # (plan .claude/plans/calm-kindling-wand.md).
        "test_fi_source_document_pdf.py",
        # Proposal-carrier → enacted-infra lowering (branch_lowering.py): a
        # draft-HE CandidateOperation/ConditionalBranch projects into
        # core.ir.LegalOperation + branch_authority carriers, never replay-authorized.
        "test_fi_he_branch_lowering.py",
        "test_fi_branch_conflicts.py",
        # `lawvm fi-he-branch`: farchive HE PDF → conditional branches (+ materialize).
        "test_fi_he_branch_cli.py",
        "test_fi_he_branch_fail_loud.py",
        "test_fi_he_payload_adjudicate_fail_loud.py",
        "test_fi_he_rx_audit_packet_fail_loud.py",
        # Integration-M1 producer: HE PDF↔XML proposed-op disposition adapter emits a
        # lawvm.assessment_bundle/v1 (total universe + per-op disposition census).
        "test_he_disposition_adapter.py",
        # FI statute disposition adapter: only malformed reference XML is contained;
        # every other lowering defect propagates.
        "test_statute_disposition_adapter.py",
        "test_fi_he_operation_claim_overlay.py",
        # #21 wire-conformance GOLDEN: a synthetic lawvm.assessment_bundle/v1 pinned to
        # tests/fixtures/he_assessment_bundle_golden.json (the cross-repo validation consumes it).
        "test_he_assessment_bundle_golden.py",
        # #53b wire-projection LOCK: the HE RX wire cells are declared_pdf_unicode_mapping /
        # unicode_codepoints / payload-only (no action/target smuggled), guard-liveness included.
        "test_wire_projection_declared_mapping_lock.py",
        # #53b docs-language ratchet: tracked prose must not describe the 44 / wire RX as
        # operation-tuple / visible-PDF / full-document exactness (negation-aware, guard-liveness).
        "test_notes_wire_rx_language_ratchet.py",
        # #25 Integration-M1 PRODUCER run on ONE real born-digital HE (HE 1/2023) from the
        # farchive: production reader → assess → honest disposition census + poisoned-reference
        # invariance + independent re-enumeration cross-check (skips cleanly if farchive absent).
        "test_integration_m1_real_he.py",
        # #37 equivalence-census UNIVERSAL HE op-equivalence census over a FROZEN pre-declared slice (every
        # 2023 government-proposal with both witnesses): iterate the manifest, assess every unit of
        # every HE, freeze the aggregate disposition census counts, and re-prove every reliance-grade
        # REFERENCE_EXACT cell (skips cleanly if the farchive is absent; marked slow).
        "test_he_op_equivalence_census.py",
        # RX blind-audit packet generator: render each of the 44 frozen reliance-grade RX HE
        # op-cells to poppler pixels + emit the blind review packet / private candidate envelope / sealed
        # unit map; assert exactly-44 / structural blindness / unit-map round-trip / content-addressed
        # provenance / neutral MATERIAL_FIELDS (skips cleanly if the farchive is absent; marked slow).
        "test_fi_he_rx_audit_packet.py",
        # #57 adversarial source/reference-INDEPENDENCE of the RX blind-audit Stage-A crop: the crop
        # locus binds to the FROZEN SOURCE occurrence, never to the candidate/reference comparison —
        # poisoned-candidate / wrong-locus / duplicate-text invariance (hermetic: no farchive/poppler).
        "test_fi_he_rx_audit_crop_independence.py",
        # #48 equivalence-census UNIVERSAL STATUTE IR-equivalence census over a FROZEN statute slice: the
        # INDEPENDENT PDF↔XML section lane (pdfium spine source vs lxml XML reference — disjoint
        # lineages), frozen census + occurrence conservation + the source-lowerer independence
        # firewall (skips cleanly if the farchive is absent; marked slow).
        "test_statute_ir_equivalence_census.py",
        # Phase 0 FI↔SV parallel authentic-expression SOURCE census: offline per-(work,language)
        # cell availability + PIT version-set arithmetic + sampled neutral structural-topology
        # alignment over a fake farchive; corpus-gated @slow smoke for the real archive.
        "test_fi_parallel_source_census.py",
        # Phase 2-precursor BL-STRUCT-01 address-universe alignment account: Swedish/Finnish
        # label normalizer + per-work exact/divergent/structural_divergent/unreadable verdicts
        # + the global fin=matched+fi_only / swe=matched+swe_only partition, over a fake farchive.
        "test_fi_parallel_address_align.py",
        # PIT-pair alignment census (Q16): shared consolidated version pairs aligned with the
        # same neutral machinery, per-work all-exact aggregation + date-consolidation skew.
        "test_fi_parallel_pit_align.py",
        # Amendment-chain binding census (QA1 4B): amendment-act detection via the docTitle
        # 'muuttamisesta' signal + per-amender SV availability and payload-alignment verdicts.
        "test_fi_parallel_amendment_chain.py",
        # Rail A observed PIT state inventory: per-(work, language, version) source-hashed
        # versioned_observed states, version classification, shared alignment verdicts.
        "test_fi_parallel_observed_pits.py",
        # D4 source-occurrence collision classifier: version-stacked PIT collisions classified
        # by raw #eId/#ordinal disambiguator (revision_suffix_only / duplicate_label / ...).
        "test_fi_parallel_collision_classify.py",
        # QA3 Tranche 4 snapshot-to-event resolver: consecutive SV PIT snapshot deltas bound to
        # legislative-event candidates (republication / exact_single_event / multi_event_snapshot
        # / unresolved / contradicted) with an honest binding_basis (delta / pairing / compiled proof).
        "test_fi_parallel_snapshot_events.py",
        # QA3 Tranche 5 P4-0 fixture selection: Gold/Silver/Rejected grade ladder with the
        # no-intervening-target-effect account + payload-binding equality over the real 2012/688.
        "test_fi_parallel_p4_select.py",
        # QA3 Tranche 6 P4 single-REPLACE vertical: A3 comparison vector over the Silver
        # fixture (semantic exact/divergent/blocked, changed paths, real-archive replay).
        "test_fi_parallel_p4_replay.py",
        # QA3 A6 technical census: FI-only PIT tags (sv-equivalent classification +
        # legal-boundary decomposition) and FI-only amenders (no SV original).
        "test_fi_parallel_fi_only.py",
        # SV generation-target census: 8-way universe buckets +
        # per-work generation targets (SV source + FI PIT, no SV PIT) with amendment
        # chains and SV payload availability.
        "test_fi_parallel_sv_generation.py",
        # #51 statute-PDF ACQUISITION tool: pure-logic (seed-frozen reproducible sampling over the
        # full universe, %PDF guard, retry-only-on-transient, total manifest counting) + the
        # replay-firewall hygiene (no module top-level-imports the network acquisition tool).
        "test_fi_statute_pdf_acquire.py",
        "test_fi_statute_pdf_acquire_firewall.py",
        # #55 historical SCANNED statute ACQUISITION tool (digi.kansalliskirjasto.fi → dedicated
        # fi_statute_historical.farchive): typed outcomes summing to the universe, empty-.txt =
        # empty_ok, idempotent resume, page-count/availability STOP gates + the replay firewall.
        "test_fi_statute_historical_acquire.py",
        "test_fi_statute_historical_acquire_firewall.py",
        # Derived-IR store: content-addressed cache of LawVM IR parsed from PDFs.
        "test_fi_parsed_store.py",
        # Bulk parse driver: bounded per-PDF concurrency + struct/flat lane routing.
        "test_fi_parse_attachments_concurrency.py",
        # Scanned / text-poor corpus census (fi_scan_stratum): pdfium text-layer
        # coverage → born_digital / mixed / scanned strata; hermetic thresholds +
        # deterministic content-key CSV ordering (the vision-fidelity hard-case set).
        "test_fi_scan_stratum.py",
        # Cross-language (fin<->swe) invariant-token parallel witness: the pure
        # citation/amount cross-check + the fi-parallel-witness driver's seed
        # injector and rendering (zero-shared-prior misread verifier).
        "test_parallel_text_witness.py",
        # v2 span-copy build-script wire: explicit structural build script
        # (hierarchy, tables, content-addressed images, span vs inline leaves).
        "test_fi_struct_build_wire.py",
        # Store-boundary guard rejecting HTTP-error bodies archived as PDF blobs
        # (finland/pdf_blob_guard.py) + the report-only junk-PDF farchive scan.
        "test_fi_pdf_blob_guard.py",
        # Draft-HE corpus-sweep status vocabulary (scripts/he_corpus_sweep.py):
        # clean / partial / failed classification of the deterministic lowering.
        "test_he_corpus_sweep.py",
        # Draft-HE materialize + cross-bill conflict report
        # (scripts/he_draft_materialize_report.py): pure (statute, section)
        # cross-bill collision grouping + typed materialize-status skips.
        "test_fi_he_materialize_report.py",
        "test_fi_statute_name_aliases.py",
        "test_fi_statute_name_full_registry.py",
        "test_fi_statute_name_registry.py",
        "test_fi_statute_id_ordering.py",
        "test_fi_transparent_store.py",
        "test_fi_consolidated_selection_retention.py",
        # D1 expression-aware store surface (QA3 §10 Tranche 3): the new test
        # drives TransparentCorpusStore expression reads through the production
        # path, so it rides the finland_sources shard with its store sibling.
        "test_fi_expression_source_access.py",
        # Explicit FI-johto/SV-body source pairing seam: exact expression
        # witnesses, no-Finnish-fallback residual, and typed store admission.
        "test_fi_expression_lane.py",
        "test_fi_alignment_residual.py",
        "test_fi_parameter_update.py",
        "test_fi_payload_binding_alias.py",
        "test_fi_source_formula.py",
        "test_fi_source_text_quality.py",
        "test_fi_vts.py",
        "test_fi_vts_saving_exception.py",
        
        "test_fi_r4a_selection_owner_audit.py",
        "test_fi_r6b_archive_history_census.py",
        # SM2 official correction observation: source-history-backed response
        # metadata and typed evidence-only relation, never replay authority.
        "test_fi_official_correction_observation.py",
    ),
    "finland_parse_payload": (
        "test_fi_attachment_ir.py",
        # FI PDF spine Phase 1 — attachment-PDF spine as a graftable base.
        "test_fi_pdf_spine_base.py",
        # FI PDF spine Phase 2 (Option B) — AKN-XML serialisation of the spine
        # (part_N__chp_N__sec_N eIds) so the section_resolver/oracle path
        # resolves against the PDF-derived base; generalisation to a second
        # §-structured in-force PDF-only statute (2008/721).
        "test_fi_pdf_spine_xml.py",
        # SDOC-13 unified tree merge helper — attachments as APPENDIX
        # siblings of BODY under one HCONTAINER root.
        "test_fi_attachment_merge.py",
        # Task #147 — Regime-B budget-PDF mojibake decoder (font-scoped
        # glyph-offset decode in pdf_layout.py).
        "test_fi_pdf_mojibake_decode.py",
        # SDOC invariants — pinned against the D0 attachment-IR fixture.
        "test_fi_sdoc_invariants.py",
        # D4 footnote scoped collation (doc3 D4).
        "test_fi_footnote_collation.py",
        "test_fi_body_*.py",
        "test_fi_definition_introducer.py",
        "test_fi_definition_projection.py",
        "test_fi_clause_ast_curated.py",
        "test_fi_clause_patterns.py",
        "test_fi_clause_segment.py",
        "test_fi_clause_surface.py",
        "test_fi_condition_exception_parse.py",
        "test_fi_definition_parse.py",
        "test_fi_delegation_parse.py",
        "test_fi_delegation_canonical.py",
        "test_fi_johtolause_morph_derived_lexicon.py",
        "test_fi_modal_projection.py",
        "test_fi_num_in_intro_recovery.py",
        "test_fi_modal_parse.py",
        "test_fi_profile_normalize.py",
        "test_fi_se_tools_regex_perf.py",
        "test_fi_sentence_parse.py",
        "test_fi_source_pathology_observations.py",
        "test_fi_xml_boundary_static.py",
        "test_fi_xml_ir.py",
        "test_fi_ingest_continuation_veto.py",
        "test_fi_frontend_observations.py",
        "test_fi_grammar_*.py",
        "test_fi_source_expression_population.py",
        # Request-free source-expression denominator emitted by every maintained
        # parse_clause call, and its independent reconstruction checker.
        "test_fi_source_expression_denominator.py",
        "test_fi_source_expression_denominator_check.py",
        # Process-edge binding of that denominator to the acquired clause,
        # acquisition selection, and independently supplied work pair.
        "test_fi_parser_denominator_receiving.py",
        "test_fi_parser_denominator_receiving_check.py",
        # Request-free five-way exact whole-section eligibility and its
        # producer-owned source subject/checker.
        "test_fi_parser_denominator_eligibility.py",
        "test_fi_parser_denominator_eligibility_check.py",
        "test_fi_parser_operation_partition_check.py",
        "test_fi_johtolause_api.py",
        "test_fi_lower_*.py",
        "test_fi_normalize.py",
        "test_fi_parse_clause.py",
        "test_fi_parse_explain.py",
        "test_fi_payload_normalize.py",
        "test_fi_sparse_tail_claims.py",
        "test_fi_source_syntax_graph.py",
        "test_fi_source_syntax_stage.py",
        "test_fi_token_partition_coverage.py",
        "test_fi_union_ownership_census.py",
        "test_fi_source_revision_physical_occurrence.py",
        # FI/SV source-correction census is source-plane evidence and must not
        # become an unowned test merely because its module is comparison-only.
        "test_fi_sv_source_corrections.py",
        "test_payload_surface.py",
        "test_fi_peg_audit.py",
        "test_fi_peg_curated.py",
        "test_fi_peg_rule_registry.py",
        "test_fi_qualified_jolloin_renumber.py",
        "test_fi_totality_predicate.py",
        "test_fi_f1_whole_section_mutation_matrix.py",
        "test_fi_lettered_subsection_targets.py",
    ),
    "finland_replay_compile": (
        "test_fi_compile.py",
        "test_fi_strict_profile_binding.py",
        "test_fi_cited_scope_artifact.py",
        "test_fi_exact_node_replace_seal.py",
        "test_fi_replay_metadata.py",
        "test_fi_appendix_insertion_refusal.py",
    ),
    "finland_replay_grafter": (
        "test_fi_grafter_fallback.py",
    ),
    "finland_replay_products_core": (
        "test_fi_replay_products.py",
        # Suffix-wave omission receipts. Same projector as the file above.
        "test_fi_suffix_wave_rekey_omissions.py",
        "test_fi_source_group_binding.py",
        "test_fi_base_final_provisions_allowance.py",
        "test_fi_seam_raw_text_witness.py",
        "test_fi_effect_terminal_account.py",
        "test_fi_source_adjudication.py",
        "test_fi_fi_attribution.py",
        "test_fi_fi_dossier_totality.py",
        "test_fi_fi_plan_surfaces.py",
        "test_fi_sv_difference_attribution.py",
        # FI/SV semantic-event tally is a typed evidence-plane projection of
        # the same comparison account; keep its contract test with the
        # producer-owned replay/product evidence shard.
        "test_fi_sv_event_tally.py",
        # Duplicate pure-kumotaan REPEAL suppression regression (kumotaan_replay.py:406 +
        # PureKumotaanInjectedRepeal witness for §2.10 monotone evidence).
        "test_fi_duplicate_repeal_suppression.py",
        # §39 misparenting regression — operative section railed into attachments wrapper
        # vs re-homed into statuteProvisionsWrapper (replay_products.py:1125).
        "test_fi_sec39_misparenting.py",
        "test_fi_fi_selection_residual.py",
        "test_fi_first_transition_capture.py",
        "test_fi_fi_checkpoints.py",
        "test_fi_normal_no_write_observation.py",
        "test_fi_parameter_update_numeric.py",
        "test_fi_replay_all_fail_loud.py",
        "test_fi_replay_cli_selected_legal_state.py",
        "test_fi_dated_read_eligibility.py",
        # Real PIT consumer regression for whole-section true removals and
        # their surviving replacement timeline.
        "test_fi_true_section_removal_pit.py",
        "test_fi_original_source_attempt.py",
    ),
    "finland_replay_products_support": (
        "test_fi_replay_fold_timeline_audit.py",
        "test_fi_replay_pipeline.py",
        # Explicit PIT horizon/expiry coordinate regression for future-effective
        # FI repeal handling.
        "test_fi_replay_horizon_coordinate.py",
        "test_fi_process_temporal_postprocessing.py",
        "test_fi_replay_revision.py",
        "test_fi_session_regressions_2026_04.py",
        "test_fi_provision_state_consumer_contract.py",
        # ReplayState's lazy indexed snapshot bridge is a replay-product
        # support contract and must remain covered by the explicit shard.
        "test_replay_state_indexed_snapshot.py",
    ),
    "finland_replay_rules": (
        "test_fi_corrigendum_*.py",
        "test_corrigendum_fail_loud.py",
        "test_corrigendum_liite_truncation.py",
        # §1.10 guard-liveness tests for scripts/diff_pdf_xml_corrigenda.py.
        "test_diff_pdf_xml_corrigenda_fail_loud.py",
        "test_fi_guard_liveness.py",
        "test_fi_apply_guard_envelope.py",
        "test_fi_apply_guard_mutation_witness.py",
        "test_fi_apply_guard_mutation_runner.py",
        "test_filter_conservation_ratchet.py",
        "test_scope_source_ratchet.py",
        "test_fi_post_process_repeal_consolidation.py",
        "test_fi_repeal_payload_invariant.py",
        "test_fi_uncovered_dispose.py",
        "test_fi_uncovered_recovery_helpers.py",
        "test_fi_uncovered_target_resolve.py",
        "test_fi_apply_intent_facade.py",
        "test_fi_apply_resolved_op.py",
        # Typed Finland apply interaction file. It drives apply_resolved_op,
        # so it stays on this shard rather than core_tree_apply's test_fi_apply.py.
        "test_interaction_2026_10_30_fi_apply.py",
        "test_audit_2026_10_30_fi_successor.py",
        "test_fi_dotted_subprovision.py",
        "test_fi_renumber_destination_payload_recovery.py",
        "test_fi_promotion_occupancy.py",
        # Occupancy matches root and ordinal, and keeps a finite expiry.
        "test_fi_occupancy_address_expiry.py",
        # CO5 dependency/group evidence exposed by the real FI closed-batch
        # owner; no atomic-commit or predecessor binding is inferred.
        "test_fi_promotion_dependency.py",
        # CO7 actual-operation account reconstruction is evidence-only; the
        # production FI fixture preserves its source-identity blocker.
        "test_fi_operation_account_qualification.py",
        # A6 ordinary two-member operation account closes the real 2023/127
        # singleton population while retaining sequential/non-atomic evidence.
        "test_fi_ordinary_operation_account.py",
        # Terminal outcome conservation is a replay-owner evidence seam; it
        # does not grant apply authority or create a second operation kernel.
        "test_fi_operation_outcome_qualification.py",
        "test_fi_apply_authority_stage.py",
        "test_fi_apply_loop_state.py",
        # Approach A process-local account of carried live subsections on a
        # sparse whole-subsection REPLACE; observation-only, no emission reopen.
        "test_fi_subsection_context_replace_proof.py",
        "test_fi_dotted_subprovision.py",
        "test_fi_replay_cache_scope.py",
        "test_fi_broken_detection.py",
        "test_fi_statute_lifecycle_lookup.py",
        "test_fi_chapter_bleed_root_section_momentti.py",
        "test_fi_chapter_labelled_subheading_recovery.py",
        "test_fi_chapter_nimike_heading_recovery.py",
        "test_fi_compile_group_scope_recovery.py",
        "test_fi_cross_statute_chapter.py",
        "test_fi_elliptical_resolve.py",
        "test_fi_enclosing_anaphora.py",
        "test_fi_eu_repeal_embedded.py",
        "test_fi_process_route_rejection.py",
        "test_fi_invariant_bisect_chapter_seeding.py",
        "test_fi_invariant_bisect_descendant_sibling_loss.py",
        "test_fi_timeline_export_plan.py",
        "test_fi_timeline_hook.py",
        "test_fi_timeline_robust_corpus.py",
        "test_fi_timeline_version_dedupe.py",
        "test_fi_temporary_expiry_tombstone.py",
        "test_fi_temporary_chapter_expiry.py",
        "test_fi_temporary_scope_unresolved.py",
        "test_fi_scoped_section_resolver.py",
        "test_fi_resolve.py",
        "test_fi_resolve_defined_terms.py",
        "test_fi_future_repeal.py",
        "test_fi_editorial_adjudication.py",
        "test_fi_replay_base_evidence.py",
        "test_fi_replay_capture.py",
        "test_fi_replay_state.py",
        "test_fi_resolution_conformance.py",
        # #186 θ (theta) TotalizationTable extended to Finland. FI is
        # observation-based (off-domain occupancy is a non-blocking observation;
        # the op still applies) with a three-outcome mutation-event ledger, so the
        # deliverable is a DECLARED FI_TOTALIZATION_TABLE with routing DEFERRED;
        # this test binds each declared cell to FI's ACTUAL runtime code at the
        # source level (the faithful-spec guard).
        "test_totalization_conformance_fi.py",
        # #186 §4.2 item 4 / §7 delta #4: FI_LABEL_ALGEBRA, the DECLARED,
        # conformance-tested mirror of Finland's Arabic + lettered ``14 a §``
        # section-label calculus. Each op is bound to FI's ACTUAL label code
        # (_section_sort_key / _norm_num_token / next_letter_label), plus
        # neutral-type order-law + parse round-trip unit tests. Parallel-first:
        # grafter insert-path routing deferred to the load-bearing follow-up.
        "test_label_algebra_fi.py",
        "test_fi_item_number_display.py",
        "test_fi_tail_prose_absorb.py",
        "test_fi_penal_sentencing_wrapup_fold.py",
        "test_fi_unnumbered_peer_reparent.py",
        "test_fi_cross_refs.py",
        "test_fi_xstatute_coordination.py",
        "test_fi_delegation.py",
        "test_fi_ontology.py",
        "test_fi_profile.py",
        "test_fi_rulebook.py",
        "test_fi_rulebook_cli.py",
        "test_fi_rulebook_export.py",
        "test_fi_rulebook_registries.py",
        "test_fi_actor_mention.py",
        "test_fi_he_acquisition.py",
        "test_fi_he_projection.py",
        "test_fi_proposal_bundle.py",
        "test_fi_trigger_coverage_certificate.py",
        "test_fi_pool_mention.py",
        "test_fi_query_cli_surface.py",
        "test_fi_annotation_reliability.py",
        "test_fi_freetext_addresses.py",
        "test_fi_reference_projection.py",
        "test_fi_reference_mention.py",
        "test_fi_telos_section_flag.py",
        "test_fi_wrapup_preservation.py",
        "test_fi_family_census.py",
        "test_fi_legacy_strippers_loadbearing.py",
        "test_fi_normalize_fallback_heuristic_census.py",
        "test_fi_ref_legacy_regex_residue_census.py",
        # writer E + F + G additions
        "test_fi_proposal_history.py",
        "test_fi_proposals_competing.py",
        "test_fi_sections_text.py",
        "test_fi_export_interlinks.py",
        "test_fi_projection_stage.py",
        "test_fi_interlink_placement_v0.py",
        "test_fi_inline_citation.py",
        "test_fi_preparatory_reference.py",
        # manual claims slices 1+2+3
        "test_fi_cmd_claim.py",
        "test_fi_inline_statute_resolution.py",
        "test_fi_manual_claims_primitive.py",
        "test_fi_manual_claims_storage.py",
        "test_export_fi_refs_authority.py",
        "test_export_projection_coverage_leak.py",
        # v3 graph-native claims (Step 2 + Step 3 CLI migration)
        "test_fi_strict_profile_v3.py",
        "test_fi_cmd_migrate_manual_claims.py",
        "test_fi_cmd_claim_v3.py",
        # proof surfaces + section resolver
        "test_fi_proof_surfaces.py",
        # Typed-until-nest pins for recovery_temporal_proof_projector evidence.
        "test_fi_recovery_temporal_proof_projector_typed.py",
        "test_fi_section_resolver.py",
        # frontier claims + claim kinds
        "test_fi_inline_statute_resolution_canonicalization.py",
        # proposal/validation backends + lifecycle
        "test_fi_proposal_backend.py",
        # frontier scan + corpus existence + provision-ref locator
        "test_fi_corpus_existence_check.py",
        "test_fi_frontier_scan_inline_citations.py",
        "test_fi_provision_ref_locator.py",
        "test_fi_qwen_local_backend.py",
        "test_fi_retraction_lifecycle.py",
        "test_fi_source_provider.py",
        "test_fi_payload_realization_audit.py",
    ),
    "evidence_claims": (
        "test_evidence.py",
        "test_best_section_similarity.py",
        "test_evidence_support.py",
        # Algebra-integration claim and authority shadow surfaces remain
        # evidence/projection-only until their proof owners are qualified.
        "test_authority_verifier_foundation.py",
        "test_public_claim_evaluation.py",
        "test_public_claim_integration.py",
        "test_public_claim_lifecycle.py",
        "test_artifact_lifecycle.py",
        "test_projection_loss.py",
        "test_assessment_reason_export_boundary.py",
        "test_durable_op_failure_and_resource_budget.py",
        "test_public_claim_surface.py",
        "test_public_claim_typed_boundary.py",
        "test_public_schema_ratification.py",
        # R7a decision guard: the transition-account atom remains outside the
        # supported public-claim universe until a named consumer exists.
        "test_r7a_public_claim_decision.py",
        # v3 evidence policy + kernel
        "test_evidence_policy.py",
        "test_evidence_kernel.py",
        # signed_by does not treat key-string equality as verification.
        "test_evidence_signed_by_metadata.py",
        # Finite evidence/claim-precedence policy-bundle model checking with
        # exact counterexamples (internal schema only; no public ratification).
        "test_policy_bundle_check.py",
        # build-consumption recorder + retraction-taint projection
        "test_fi_build_consumption.py",
        # R7A public-claim decision carrier and its fail-closed witness.
        "test_r7a_public_claim_decision.py",
    ),
    "evidence_core": (
        "test_adjudication_evidence.py",
        "test_certified_transition.py",
        "test_fi_capture.py",
        "test_chain_completeness.py",
        "test_proof_algebra.py",
        "test_section_evidence_context.py",
        "test_section_invariant_evidence.py",
        "test_fi_section_strict_lineage.py",
        "test_statute_proof_algebra.py",
        "test_strict_payload_confidence.py",
        "test_fi_version_drift.py",
        # Drift witness projection consumes typed source evidence and belongs
        # with the evidence-plane drift contract, not an unowned misc lane.
        "test_drift_oracle_witness.py",
        "test_drift_fail_loud.py",
        "test_ev_residual_ledger_and_self_evidencing.py",
        # Declared non-guarantees as root-committed evidence-plane objects.
        "test_assumption_register.py",
        "test_se_assumptions.py",
        # SE agreement-residual projector (typed evidence-plane dossier).
        "test_se_agreement_residuals.py",
        # SE coverage-scan universe — committed content-addressed corpus root.
        "test_se_coverage_universe.py",
        # SE archive-write monotonicity ledger (KNOW-01 + §1.6).
        "test_se_overwrite_event_ledger.py",
        # Shared evidence/projection contract tests must remain explicitly
        # owned so the shard validator cannot silently route them to misc.
        "test_agreement_residual.py",
        "test_candidate_set_coverage.py",
        "test_evidence_surface_report.py",
        "test_execution_authorization.py",
        "test_frontend_phase_surface.py",
        "test_frontier_work_item.py",
        "test_frontier_obligation_cycles.py",
        "test_potential_operation.py",
        "test_proof_obligations.py",
        "test_frozen_detail_payload_replay_maps.py",
        "test_frozen_detail_nested_mutation.py",
        "test_regex_recognition_coverage_metadata.py",
        "test_source_completeness_status.py",
        "test_source_locator.py",
        "test_source_pathology_projection.py",
        "test_source_unit_coverage.py",
        "test_source_witness.py",
        "test_proof_surface_metadata.py",
        # Shared projection-row boundary validators; keep this contract in the
        # evidence/projection lane with the other typed projection carriers.
        "test_projection_rows.py",
        "test_verification_contracts_typed_detail.py",
    ),
    "evidence_reports": (
        "test_fi_explain_facade.py",
        "test_fi_strict_report.py",
        # Source-history binding / use / review / corrigendum qualification.
        "test_source_work_binding.py",
        "test_source_use_declaration.py",
        "test_extraction_correction_review.py",
        "test_official_corrigendum_binding.py",
        # Source-history/correction account and the non-FI crosswalk remain
        # evidence-plane qualification, not replay authority.
        "test_source_account_checker.py",
        "test_source_history.py",
        "test_source_acquisition_crosswalk.py",
        "test_source_acquisition_frozen_detail.py",
    ),
    "properties_timeline": (
        "test_timeline_properties.py",
    ),
    "properties": (
        "test_fi_apply_properties.py",
        "test_crosshair_kernels.py",
        "test_fi_decomposition.py",
        "test_exhaustive_enumeration.py",
        "test_kernel_properties.py",
        "test_fi_merge_properties.py",
        "test_mutmut_kills.py",
        "test_fi_payload_normalize_properties.py",
        "test_fi_replay_stateful_properties.py",
        "test_stateful_properties.py",
        "test_fi_tree_ops_properties.py",
        "test_z3_proofs.py",
        "test_tla_invariant_mirror.py",
    ),
    "core_discipline_gates": (
        "test_archive_safety.py",
        "test_replay_conservation.py",
        "test_downgrade_witness.py",
        "test_downgrade_witness_lint.py",
        "test_dual_registration_completeness.py",
        "test_authority_boundary_ratchet.py",
        # Static complexity ledger for the accidental-complexity review.  This
        # is a measurement/projection contract, not replay authority; keep its
        # deterministic fixture tests beside the other architecture ratchets.
        "test_inventory_complexity.py",
        # Diff-relative advisory report. Findings do not fail the build.
        "test_complexity_diff_report.py",
        "test_audit_2026_10_30_complexity_base.py",
        # Python 3.14 language-feature census and module-role/firewall join;
        # observation-only audit surface, not replay authority.
        "test_inventory_python_language_features.py",
        # A1 prerequisite census: count repeated production-path FI apply-drill
        # envelopes before any declarative harness refactor.
        "test_inventory_guard_drill_repetitions.py",
        # A2 observation-only owner/restatement census; it must not become a
        # second finding registry or authority spine.
        "test_inventory_rule_restatements.py",
        # E1 test-evidence census: reviewed metadata plus explicit
        # unclassified residuals.  This is observation-only and does not
        # authorize replay or test deletion.
        "test_inventory_test_evidence.py",
        "test_source_witness_liveness_ratchet.py",
        # Frontend compatibility manifests must retain exact positive
        # production-path witnesses until their duplicate-emitting lanes retire.
        "test_frontend_compatibility_manifest_liveness.py",
        # iter2 W6 Fix 5 (guard-liveness review F3): meta-test asserting
        # ``tests/conftest.py``'s xfail-drift prefixes still XFAIL (catches
        # silent XPASS drift under ``strict=False``). Marked ``@slow`` —
        # re-runs all 22 drift prefixes via subprocess when opted in.
        "test_xfail_drift_markers.py",
        # Audit-invariant registry program (lanes L2a/L2b/L3/L5): control-flow,
        # determinism-spine, typed-carrier, identity-leak, and replay-determinism gates.
        "test_fail_loud_ratchet.py",
        # Determinism firewall (Fable 5 #5): whole-graph ratchet — no
        # replay/projection-cone module may import an LLM client
        # (ingest.llm_backends.* or the FI qwen backend). Sits with the
        # determinism/fail-loud gates.
        # See notes/DETERMINISM_FIREWALL.md.
        "test_determinism_firewall.py",
        "test_confidence_control_ratchet.py",
        # Ladder step 3: core-scoped AST discipline gates (private carriers,
        # dict.get literal guesses, eval/pickle hard zero, frontend-import debt).
        "test_core_private_carrier_ratchet.py",
        "test_core_dict_get_guess_ratchet.py",
        "test_empty_container_dict_get_ratchet.py",
        "test_dataclass_reflection_ratchet.py",
        "test_core_typing_budget_ratchet.py",
        "test_is_partition_always_called.py",
        "test_core_dataclass_kw_only_ratchet.py",
        "test_assert_never_exhaustiveness_ratchet.py",
        "test_quoted_annotation_policy_ratchet.py",
        "test_sys_path_mutation_ratchet.py",
        "test_open_encoding_ratchet.py",
        "test_layer_import_graph_ratchet.py",
        # Half-quoted union poison hard-zero in core+substrate.
        "test_half_quoted_union_ratchet.py",
        # deep-ownership deep-ownership census + declining new-site ratchet.
        "test_inventory_deep_ownership.py",
        "test_deep_ownership_ratchet.py",
        "test_replace_call_site_curtain.py",
        "test_replace_register_axes.py",
        "test_generic_semantic_patch_ratchet.py",
        "test_py121_buffer_alias_admission.py",
        # population-multiplicity census + LP-3 hard-zero teeth.
        "test_population_multiplicity_census.py",
        "test_population_multiplicity_ratchet.py",
        "test_population_first_last_subscript_ratchet.py",
        "test_population_admission.py",
        "test_core_eval_pickle_ratchet.py",
        "test_core_frontend_import_ratchet.py",
        "test_determinism_spine_ratchet.py",
        "test_typed_carrier_boundary_ratchet.py",
        "test_typed_carrier_boundary_witnesses.py",
        "test_core_reflection_ratchet.py",
        "test_waist_contract_ratchet.py",
        # Static-ratchet completers wave (CONTRACT-01/02, VOCAB-02, FW-08):
        # waist field/type contract, namespaced status and confidence, and
        # frozen-residue structural sensors.
        "test_waist_field_contract_ratchet.py",
        "test_vocab_namespaced_status_ratchet.py",
        "test_frozen_residue_sensors_ratchet.py",
        "test_identity_intrinsic_audit.py",
        "test_synthetic_label_leak.py",
        "test_replay_determinism.py",
        # F REPLAY.NONDETERMINISM guard-liveness fire-drill : drives the
        # replay-determinism audit into its firing state over the production
        # replay spine; sits next to its clean-corpus sibling above.
        "test_replay_determinism_firedrill.py",
        # Audit-invariant registry program (PROJECTION plane): row PROJ-01
        # (projection re-derivability from committed matter) + row PROJ-02
        # (tree-wide no-author-set-effect_execution_authorization-at-projection sweep).
        "test_projection_rederivability.py",
        # D9 PROJECTION.REDERIVATION_DRIFT guard-liveness fire-drill :
        # drives the projection-rederivation audit into its firing state over the
        # production seam-projection producer (real committed bundle rows).
        "test_projection_rederivation_firedrill.py",
        "test_projection_author_set_authority.py",
        "test_explicit_address_level.py",
        "test_guard_liveness_totality.py",
        # Claim-surface backbone (Pro invariant-mining §13 step 1+3 + §4): the
        # generated coverage gate — every declared public claim has a live
        # accounting path; zero invariants in the forbidden implicit_convention
        # bucket.
        "test_claim_surface_coverage.py",
        # Claim-surface backbone, continued: the finite-axis invariant GENERATOR
        # (Pro §13 step 1 — invariants generated from claim shape; undischarged
        # obligation = typed gap); the MUST-trace ledger + drift detector (step 5);
        # and the per-handle non-guarantee binding gate (every declared
        # allowed_non_guarantee handle resolves to a registered assumption).
        "test_invariant_generator.py",
        "test_must_trace.py",
        "test_claim_assumption_binding.py",
        # Audit-invariant registry program (CROSS-JURISDICTION, §2.3): row
        # XJUR-02 — no hidden replay kernel in a frontend (static boundary audit;
        # monotone ratchet over a discovered-debt baseline).
        "test_hidden_replay_kernel_ratchet.py",
        # Audit-invariant registry program (PROMOTION-CHAIN integrity, §0):
        # rows PROMOTE-02 (authorization scope-match), CHAIN-01/02 (completeness +
        # monotonicity), PROMOTE-01 (retraction down-chain propagation).
        "test_promotion_chain_integrity.py",
        # Import of promotion-chain hashing must not load transition-account
        # validation. Same promotion-chain owner as the integrity row above.
        "test_promotion_chain_hashing_import.py",
        # Authority containment (S0, Pro 2026-07-17 §1): the unwired
        # execution-permit minter and its legacy permit carrier were deleted
        # (no production importer); the no-call-site fence pins the absence
        # of legacy-permit names in production code; apply-outcome consistency
        # is evidence-not-authority; negative-reachability ratchet
        # (no strict consolidated-law publisher).
        "test_authority_containment.py",
        # Consolidation step 2: the canonical OLD package's two first-link carriers
        # (SourceWitnessSet + CandidateSet) — correspondence safety, typed residuals,
        # and the shared materiality canonicalizer (record commitment == claim commitment).
        "test_promotion_first_link_carriers.py",
        # Consolidation step 3: the typed TransitionContextDescriptor commitment
        # (one of the three non-dossier permit roots) — deterministic identity,
        # live recompute, schema-set + head-family binding. Evidence-only.
        "test_promotion_transition_context.py",
        # Consolidation step 3.2: the closed jurisdiction-neutral ExecutionSubjectDescriptor
        # (the exact operation(s) a permit may execute) — closed-shape totality, non-canonical
        # rejection, CandidateClaim-target representability, load-bearing-field sensitivity,
        # and live-recompute tamper detection. Evidence-only.
        "test_promotion_execution_subject.py",
        # Consolidation §5 step 4 (SKELETON): the closed 15-leaf transition account —
        # TransitionAccountLeafKind closedness, nested record leaf hashes, deterministic
        # account root, every-vocabulary-key-present. Cross-category invariants deferred.
        "test_promotion_transition_account.py",
        # Apply-time target binding is also a promotion-chain evidence carrier;
        # keep its closed detail contract beside the transition-account tests.
        "test_resolver_binding_contract.py",
        # Private RC0 neutral-account reconstruction comparison: exact decoded
        # value equality with total rejected/unsupported/uncheckable outcomes.
        "test_transition_account_reconstruction_rc0.py",
        "test_parse_totality_policy.py",
        "test_frozen_slots_discipline.py",
        # LawVM Python exact-exception register (semantic hard-zero deviations).
        "test_lawvm_python_exception_register.py",
        "test_lawvm_python_rule_index.py",
        "test_lawvm_python_standard_adoption_dry_run.py",
        "test_object_setattr_discipline.py",
        # PY-142 match_args discipline: shrink-only baseline for semantic-profile
        # @dataclass carriers missing explicit match_args=False (core + substrate).
        "test_match_args_discipline_ratchet.py",
        # Shrink-only baseline for bare isinstance(..., int) admission.
        "test_isinstance_int_unguarded_ratchet.py",
        # WAVE5 P-11: shrink-only UNTYPED_COERCE int()/float()/round() curtain.
        "test_numeric_conversion_curtain_ratchet.py",
        # PY-320 decorator caches: hard zero outside bounded pure scalar memos.
        "test_semantic_decorator_caches_ratchet.py",
        # PY-320 manual caches: hard zero outside local memos / cache services.
        "test_manual_semantic_caches_ratchet.py",
        # Context-manager suppress/cleanup — suppress/ExitStack/truthy __exit__/
        # unowned swallow CM / finally CF+raise-replace hard zero; mechanical
        # @contextmanager + named_swallow banked shrink-only (core+substrate).
        "test_context_manager_suppress_cleanup_ratchet.py",
        # Shrink-only banked @property on frozen dataclass carriers;
        # hard-zero cached_property + custom __get__/__set__/__delete__.
        "test_descriptor_property_inertness_ratchet.py",
        # Hard-zero class/mapping/sequence patterns plus property binds.
        "test_class_pattern_profile_ratchet.py",
        # C-02 / TASK-302: hard-zero frozen/plain/module __new__; bank metaclass.
        "test_semantic_custom_new_ratchet.py",
        # Bank module __getattr__ re-exports and tooling shims shrink-only.
        "test_module_getattr_lazy_export_ratchet.py",
        # O-06 / TASK-300: hard-zero exact-name for + same-container mutation.
        "test_mutation_during_iteration_ratchet.py",
        # F-05 / TASK-330: hard-zero singledispatch / singledispatchmethod.
        "test_singledispatch_dispatch_ratchet.py",
        # C-09 / TASK-320: shrink-only ownership-shaped copy/deepcopy census
        # (core+substrate); hook/adversarial probes are non-hits.
        "test_copy_deepcopy_ownership_ratchet.py",
        # C-10 / TASK-321: hard-zero pickle/copy lifecycle hooks in core+substrate
        # outside the categorical denial-only and constructor-replay shapes.
        "test_carrier_lifecycle_hooks_ratchet.py",
        # O-05 / TASK-323: ChainMap hard-zero + defaultdict/Counter retained census.
        "test_auto_insert_mappings_ratchet.py",
        # lxml confined to the named xml_parse/akn_projection boundary
        # modules; pyarrow/ortools hard-zero in core+substrate.
        "test_third_party_object_protocols_ratchet.py",
        # Shrink-only TypeGuard/TypeIs bank; overclaimed Mapping debt.
        "test_typeguard_predicate_ratchet.py",
        # Hard-zero get_type_hints/annotationlib in core+substrate.
        "test_runtime_annotation_curtain_ratchet.py",
        "test_python_profile_assignment_ratchet.py",
        "test_icontract_curtain_ratchet.py",
        "test_core_exc_lazy_async_ratchet.py",
        "test_exception_doctrine_falsifiers.py",
        "test_frozen_carrier_replace_successor.py",
        "test_residual_hygiene_gates.py",
        "test_successor_producer_no_generic_patch.py",
        "test_successor_residual_no_generic_patch.py",
        "test_python_capability_gates_ratchet.py",
        "test_inventory_ast_bindings.py",
        "test_semantic_effect_audit_harness.py",
        "test_semantic_effect_audit_perturbations.py",
        # PY-402 runtime qualification: bounded semantic import+pytest packet under
        # ``python -O`` (production asserts stripped; load-bearing asserts fail loud).
        "test_python_optimize_semantic_smoke.py",
        "test_lawvm_python_contract_1.py",
        "test_strict_profile_registry.py",
    ),
    # Pro 21d §6.4 starter: producer-closed constructor-owner AST gate. Kept as
    # its own bounded shard so pin-red discipline ratchets cannot block the
    # producer-legitimacy hard-zero.
    "producer_closed_owners": (
        "test_producer_closed_constructor_owner_gate.py",
        # Claim-specific TCB side-channel: kept on this bounded shard so pin-red
        # evidence/properties ratchets cannot block the common-cause falsifier.
        "test_claim_tcb_manifest.py",
    ),
    "core_ir_contracts": (
        "test_quirks_disposition_enum.py",
        # Annotated token view keeps omitted and explicit-empty selections apart.
        "test_annotated_token_view_selection.py",
        "test_text_instruction_scope.py",
        "test_scope_confidence_contract.py",
        # Typed-carrier mirror of ``test_scope_confidence_contract.py`` for the
        # ``ClaimAssertion`` / ``ExecutionAuthorizationResult`` /
        # ``CompileAdjudicationProtocol`` Protocols at the core boundary
        # (AGENTS.md §1.9 typed carriers over dynamic shape + §1.10 fail-loud).
        "test_typed_carrier_protocols.py",
        # D1 node-kind registry: governed IRNodeKind specs + validator.
        "test_core_node_kind_registry.py",
        # D0 source-document ingestion carrier: SourceDocumentIR node + assurance
        # ladder + anchors/extraction/coverage/residual taxonomy.
        "test_source_document_carrier.py",
        # Track-A FROZEN two-level-pipeline ingest carriers (§5.5): SpanRef /
        # FreeformRegion / ConvergenceInfo / PageSimulacrum / DeFacsimileClaim +
        # the NodeMetadata ↔ attrs closed-vocab codec, and the new additive
        # MATH_REGION / VERBATIM_REGION freeform node kinds.
        "test_ingest_carriers.py",
        # Ingest interaction file at tests/ root. test_ingest_* lives on this
        # shard; the ingest name is a shard group, not a leaf owner.
        "test_interaction_2026_10_30_ingest.py",
        # Track-B Level-1 (faithful per-page simulacra): freeform MATH/VERBATIM
        # wire parse+lowering, per-line geometry + metadata capture, the
        # patch-to-convergence gate + termination (empty_patch/fixpoint/
        # oscillation/max_iters/gated_single_pass/truncated), the
        # unwitnessed_content tripwire, furniture-kept-as-hint, and the
        # PageSimulacrum store round-trip.
        "test_ingest_page_level.py",
        # §8 Level-1 agentic re-read (garble recovery): the shared visual primitive
        # (render_region_crop content-addressed locator + typed raise), deterministic
        # suspect surfacing (cross-reader disagreement PRIMARY + lexical
        # implausibility SECONDARY, never on length alone), the gated re-read
        # (≥2-independent cross-reader-agreement only — single-reader plausibility
        # proposes, never certifies) replacing the leaf via the existing patch
        # mechanism, zero-re-reads on a clean page, and determinism
        # (byte-identical simulacrum + JSON round-trip carrying the new rereads field).
        "test_ingest_reread.py",
        # Cold multi-line region reader + systemic pdfium lock (#250): the
        # calibration/§9 cold-read adapter (``read_region_cold``) returns a WHOLE
        # region's multi-line transcription while the §8 ``reread_region`` correction
        # path stays one-line; the calibration ``live_region_reader`` hook binds the
        # cold reader (real multi-line over a fake vision, honest empty on an
        # un-croppable region); and the ONE shared ``ingest.visual.PDFIUM_LOCK`` is
        # genuinely held around every pdfium call (a concurrent thread cannot acquire
        # it mid-render) and is the SAME object across page_elements / calibration.
        "test_ingest_cold_region_reader.py",
        # Thread-safe token + throughput ledger (observability): the vision choke
        # point ``_post_chat`` records one tagged row per model call (input/output
        # tokens from ``usage``, prompt/decode tok/s from llama.cpp ``timings``, wall
        # time around the round-trip); concurrent N×M calls accumulate with no lost
        # updates; thread-local ``meter_unit`` pdf/page tags survive a real
        # ThreadPool and roll up; missing usage/timings degrades to a typed partial
        # row; ``summary()`` computes wall-vs-compute tok/s + the GPU-utilization
        # ratio; the meter never perturbs the parse result (determinism firewall).
        "test_ingest_token_meter.py",
        # meta.v2 typography lane: pdfplumber char-span → pypdfium2 PageLine
        # geometry alignment (fake spans), font-name → family/bold/italic parse,
        # document-adaptive size_class (relative to page median), char-grouping
        # collapse, the typo.* keys' encode/decode round-trip + node lowering,
        # graceful absence when unalignable / pdfplumber-absent, and a live
        # 1-page real-PDF extraction (skips when the pdf extra is absent).
        "test_ingest_typography.py",
        # Track-C Level-2 de-facsimile: the PURE fold + idempotence, verify_ledger
        # (phantom-drop / invented-REJOIN-text / multiset / claim-disjointness /
        # NUMERIC-change gates), the windowed adjudicator (line-reply parse,
        # repetition-loop withhold, truncation → per-window deterministic
        # fallback), and the HE-2015/1 defect fixtures.
        "test_ingest_defacsimile.py",
        # M3 stigmergic (blackboard) de-facsimile composer (§7): metadata
        # mark pre-seeding (FURNITURE?/GARBLE/OPEN), the typed+extensible
        # affordance dispatch table (VIEW/EXPAND/PAGE/NOTES/NOTE/PREFIX/DEFER,
        # crop injected/faked), controller scheduling to a stigmergic fixpoint,
        # budget-exhaustion → context_exhausted fallback, the content-addressed
        # workspace journal round-trip + determinism, verify_ledger still gating,
        # the M1 single-pass path unchanged, and put_workspace/get_workspace.
        "test_ingest_blackboard.py",
        # Track-C de-facsimile ledger persistence (Decision 5): put_ledger /
        # get_ledger sibling-blob round-trip + manifest op/tier histograms.
        "test_ingest_defacsimile_ledger_store.py",
        # Integration: the converged two-level de-facsimile parse lane end-to-end
        # (parse_defacsimile_and_cache) — Level-1 simulacra persisted, Level-2
        # verified ledger persisted, canonical IR produced, idempotent cache hit.
        "test_ingest_defacsimile_parse_lane.py",
        # Deterministic born-digital geom lane (ingest.born_digital): span-copy
        # segmentation + coverage gate + struct_geom fast-path on synthetic
        # PageElements (hermetic, no PDF lib / model). Ingest-carrier family.
        "test_ingest_born_digital.py",
        # Deterministic OMISSION census (ingest.coverage_census): the coverage-ledger
        # verifier that audits DROPPED units (the blind spot every extracted-unit
        # verifier misses) — unclaimed source ink -> pdf.omission_suspect, page/§
        # ordinal gaps -> pdf.sequence_gap, furniture distinguished by geometry.
        # Seeded-drop proof + clean-page no-false-flag (hermetic). Ingest-carrier.
        "test_ingest_coverage_census.py",
        # Jurisdiction-agnostic glyph-substitution text-layer repair primitive
        # (ingest.text_layer_repair): validated re.sub against a known shape +
        # independent-constraint validator (the general multi-witness token
        # reconciliation the FI cite slash-as-"1" repair delegates to). Ingest-carrier.
        "test_text_layer_repair.py",
        # The CORROBORATE edge (ingest.corroboration): typed EscalationPending +
        # CorroborationReceipt + offline-safe corroborate() driving a candidate through
        # an injected vision witness (agree/verdict-changed off the canonical
        # cross_reader_disagrees/more_plausible primitives). Ingest-carrier family.
        "test_corroboration.py",
        # Corroboration SOUNDNESS (T0.5a/T0.5d): agreement decided by the audited
        # non-masking fold quotient (classify_reads/text_equivalence), NOT a token-Jaccard
        # floor — the negation-flip + empty-candidate false agreements are gone, replaced by
        # a CLOSED AgreementVerdict; and the candidate-FREE BlindReadTask carrier proves the
        # first read has no programmatic path to the candidate. Ingest-carrier family.
        "test_corroboration_soundness.py",
        # Deterministic PDF semantic-split screen (ingest.source_semantic_split): types a
        # scan+hidden-OCR SANDWICH (visible content = image XObject; text layer = render-
        # invisible OCR objects) so the untrusted OCR text layer is never silently read as
        # the document's own glyphs. Hermetic synthetic sandwich/clean/logo signatures +
        
        "test_source_semantic_split.py",
        # Durable model-I/O side-channel log (env-gated append-only JSONL; images
        # stored as sha256/len metadata, never the blob). Ingest-carrier family.
        "test_ingest_model_io_log.py",
        # D1 coverage metric + owned-content quality detectors.
        "test_source_document_coverage.py",
        # P0 source-owned occurrence identity + omission-honest pilot scope
        # manifest (jurisdiction-neutral core carrier; off the authority waist).
        "test_source_instruction_scope.py",
        # Producer-neutral adjudication layer: assurance_for + Adjudicator.
        "test_source_document_adjudication.py",
        "test_source_document_proposal.py",
        # Workflow-LLM adjudicator: reconcile candidates → composed node + tier.
        "test_source_document_llm_adjudicator.py",
        # Draft-HE → ConditionalBranch ("if enacted, then …") extraction.
        "test_fi_he_conditional_branch.py",
        # Reproducible draft-HE acquisition (lausuntopalvelu / hankeikkuna URL).
        "test_fi_lausuntopalvelu.py",
        # Nemotron-Parse thin client: process-isolated vision producer
        # (subprojects/nemotron_parse) — wire contract + isolation ratchet.
        "test_fi_nemotron_client.py",
        # Docling structural producer: learned-layout + TableFormer cell grids.
        "test_fi_docling_producer.py",
        # Cross-page composition: per-page trees → one whole-document IR.
        "test_source_document_composition.py",
        # Materialize a conditional branch against enacted law (if-enacted diff).
        "test_fi_materialize.py",
        "test_fi_address_parse.py",
        "test_irnodekind_stringly_typed_gate.py",
        "test_fi_admissible_binding.py",
        "test_branch_authority.py",
        "test_core_identity_ledger.py",
        "test_core_provision_identity.py",
        # QA2 expression/effect/state-claim constitution: LegalExpressionRef identity
        # excludes build provenance, observed vs replayed claims stay separate types,
        # effect core carries no language payload, Finlex adapter never guesses.
        "test_core_expression_account.py",
        # QA3 A7 expression-aware certificate subject design carrier: v1 subject.expression
        # (derived expression_id), versioned-successor schema, parallel-claim composition.
        "test_core_certificate_subject.py",
        # Expected-expression policy: sparse predicate rules, typed
        # AuthorityCitation ("no citation, no policy"), role/effect/status orthogonal,
        # conflict algebra fails closed, strict gated on approval, claim-scoped blocking.
        "test_expression_policy.py",
        "test_fi_branch_graph_parser.py",
        "test_fi_bitemporal.py",
        "test_branch_projection.py",
        "test_canonical_intent_kinds.py",
        "test_fi_canonical_op_stage.py",
        "test_fi_canonical_op_stage_carrier.py",
        "test_fi_op_coverage_totality.py",
        "test_fi_clause_ast.py",
        "test_fi_coordination_parser.py",
        "test_core_locator.py",
        "test_core_unit_registry_contracts.py",
        "test_fi_effect_lowering.py",
        "test_fi_provision_scoped_expiry_lowering.py",
        "test_fi_dates_recognizer.py",
        "test_filter_result.py",
        "test_filter_result_pending_cell.py",
        # #186 §5.5 / §7 delta #7: group_id atomicity — a rejected member rejects
        # the whole group with a per-member witness, partition stays total+disjoint.
        "test_filter_result_group_atomicity.py",
        "test_fi_intent_compat.py",
        "test_fi_optype_strenum.py",
        "test_ir_*.py",
        # Tree-occurrence semantics belong with the Core state snapshot
        # carriers, alongside the existing IR snapshot contract glob.
        "test_state_snapshot_occurrences.py",
        # #186 §5.4: optional ordinal disambiguator on LegalAddress path elements
        # (duplicate-label resolution) + resolve_with_ordinals contract.
        "test_legal_address_ordinal.py",
        # #186 §5.3 / §7 delta #6: optional address-ROOT compartment selector on
        # LegalAddress (body vs supplements/bilaga) — body byte-identity + the
        # supplements-root resolution lane.
        "test_legal_address_compartment_root.py",
        "test_fi_meta_parse.py",
        "test_fi_metadata_temporal.py",
        "test_fi_parser_facade.py",
        "test_fi_provision_index.py",
        "test_apply_decline_ratchet.py",
        "test_deprecated_callsite_ratchet.py",
        "test_target_write_ratchet.py",
        "test_module_role_consistency.py",
        "test_naming_hygiene_ratchet.py",
        # The jurisdiction-agnostic Disposition contract (core/source_document/
        # disposition.py) — the three-state fidelity-claim substrate the future
        
        # + reading-substrate-boundary family in this core shard.
        "test_disposition.py",
        "test_reading_substrate_boundary.py",
        "test_regex_perf_gate.py",
        "test_regex_prefilter.py",
        "test_regex_ratchet.py",
        "test_regex_capability_constructors.py",
        # The shared recognizer kernel and rule registry every frontend grammar builds on.
        "test_core_recognizer.py",
        "test_core_rule_registry.py",
        # Cache and classifier-regex interaction file. Regex gate tests on this
        # shard are the nearest owner; the name matches no test_regex_* glob.
        "test_interaction_2026_10_30_cache_regex.py",
        "test_roman.py",
        "test_stage_result.py",
        "test_universe_accounting.py",
        "test_fi_scope.py",
        "test_fi_scope_own_heading_facet_subsumption.py",
        "test_fi_scope_base_identity.py",
        "test_fi_scope_regex_perf.py",
        "test_fi_section_keys.py",
        "test_selector.py",
        "test_fi_shared_contracts.py",
        "test_source_lane.py",
        "test_source_path_index.py",
        "test_source_version_window.py",
        "test_span_anchor.py",
        "test_statute_facets.py",
        "test_target_resolution.py",
        "test_fi_target_scope.py",
        "test_target_selector_codec.py",
        "test_target_selector_consistency.py",
        "test_target_selector_facades.py",
        "test_unicode_folds.py",
        "test_fi_unit_registry.py",
        # Address-closed profile check. One core value relation, not frontend replay.
        "test_address_closed_legal_state.py",
        # Hand-built address-closed state must store the normalized profile fields.
        "test_address_closed_state_normalized_fields.py",
        # Address-closed V1 value: forest closure, versioned root, index law.
        "test_address_closed_legal_state_value.py",
    ),
    "core_tree_apply": (
        # Rooted IRStatute compartment accounting exercises the core apply seam
        # and its mutation-boundary metric, including supplement roots.
        "test_apply_seam_ir_statute_metric.py",
        # Core all-or-none operation-group admission/rollback and conserved
        # member receipts, including explicit ordering independent of transport.
        "test_operation_group.py",
        "test_fi_annotations_views.py",
        "test_fi_apply_ir_ops.py",
        "test_fi_apply_unscoped_section_insert_nesting.py",
        "test_observed_write_audit.py",
        "test_fi_apply.py",
        "test_fi_apply_sibling_mutation_runner.py",
        "test_fi_receipt_coverage_mutation_runner.py",
        "test_fi_receipt_coverage_mutation_witness.py",
        "test_fi_recovery_kind_enum.py",
        "test_indexed_tree_snapshot.py",
        # Structural-hash scope on snapshot build, plus the frontier identity memo.
        "test_hash_walk_reuse.py",
        # Frontier update keeps the after-root structural-hash scope.
        "test_indexed_tree_frontier_hash_reuse.py",
        # Totality predicate + per-site guard-liveness for
        # lawvm.core.named_swallow (§1.10 no-silent-default +
        # §2.6 rule-of-three crystallisation).
        "test_named_swallow_totality.py",
        "test_fi_apply_write_receipt_seam.py",
        "test_write_receipt_hash_contract.py",
        "test_fi_apply_replay_authority.py",
        # Wave N3a PR1 (BOUND_TARGET_PATH_NORMALIZATION_DESIGN): wrapper-strip +
        # kind-alias canonicalization for the op-level WriteReceipt.bound_target_path.
        "test_fi_receipt_path_norm.py",
        "test_fi_receipt_prefix_eq.py",
        "test_fi_item_relabel_replay.py",
        "test_fi_chapter_seed.py",
        "test_fi_chapter_membership_transfer_binding.py",
        "test_fi_constraints.py",
        "test_destructive_repair_ledger.py",
        "test_invariant_detectors.py",
        "test_fi_law_level_text_patch.py",
        "test_legal_operation_text_patch.py",
        "test_fi_merge.py",
        # Duplicate-aware indexed IR lookup is a core apply/target-resolution
        # guard; keep its ambiguity and no-broadening witnesses on this shard.
        "test_indexed_tree_snapshot.py",
        "test_fi_migration_ledger.py",
        "test_mutation_boundary.py",
        # Conservation and tree-ops interaction files. They exercise the same
        # apply/mutation waist as test_mutation_boundary.py and test_tree_ops_*.py.
        "test_interaction_2026_10_30_conservation.py",
        "test_interaction_2026_10_30_tree_ops.py",
        "test_tree_ops_move_witnessed.py",
        "test_core_mutation_boundary_audit.py",
        "test_mutation_events.py",
        "test_mutation_gaps.py",
        "test_normalize_structure.py",
        "test_fi_occupancy.py",
        "test_opaque_marker_boundary.py",
        "test_fi_text_amend.py",
        "test_tree_ops_ambiguity.py",
        "test_tree_ops_exact_write_target.py",
        "test_tree_ops_scoped_label_query.py",
        # W4 topology lab: pure synthetic hostiles (serving NO; observation fixtures).
        "test_w4_topology_lab_pure_hostiles.py",
        # W4D finite-state lab: partition closure hostiles (serving NO; observation fixtures).
        "test_w4d_finite_state_pure_hostiles.py",
        # W4E identity continuity lab: same-slot Replace hostiles (serving NO; observation fixtures).
        "test_w4e_identity_continuity_pure_hostiles.py",
        "test_tree_ops_stage.py",
        "test_tree_ops_roman_labels.py",
        "test_core_tree_invariant_scan_families.py",
        # iter2 W5 H3: shared §1.7 cross-act same-moment conflict detector
        # (extracted out of EE/UK into ``lawvm.core.cross_act_same_moment``).
        # Synthetic op-driven coverage mirroring the §2.9 test pyramid; placed
        # alongside ``test_named_swallow_totality.py`` / ``test_fi_recovery_kind_enum.py``
        # in ``core_tree_apply`` per the iter2 W6 shard-registration hint.
        "test_core_cross_act_same_moment.py",
        # Wave 0 unified ordering kernel (lawvm.core.op_ordering.order_ops),
        # which WRAPS the shared cross-act same-moment detector. Synthetic
        # algebra coverage (temporal+sequence order, delegated same-moment
        # detection, validated-claim resolution, lex-posterior tiebreak).
        "test_core_op_ordering.py",
        # Universal apply-seam gate battery (synthetic-profile coverage):
        # authorization, boundary, occupancy, and provenance observations, plus
        # EE's first real occupancy gate after a clean-corpus measurement.
        "test_apply_seam_authorization_gate.py",
        "test_apply_seam_boundary_unification.py",
        "test_apply_seam_invariant_account.py",
        "test_apply_seam_phase_local_admission.py",
        "test_mutating_apply_profile_admission_block.py",
        "test_apply_seam_occupancy_gate.py",
        "test_apply_seam_provenance_gate.py",
        "test_ee_occupancy_enforcement.py",
        # EV-05 PROOF CARRIER on core/ir.LegalOperation + the generic seam
        # resolver (the framework change CROSS_JURISDICTION_PARITY names), and EE
        # as the first MINTING frontend: a real ExecutionAuthorization minted from
        # each op's amending-act identity (EV-05 quiet for known authority, fires
        # on the unauthorized residue) + a real Parsed-vs-Recovered AM-01 verdict
        # from EE's scope_confidence rung. Both observe-only (observations lane).
        "test_op_execution_authorization_carrier.py",
        "test_ee_proof_carrier.py",
        # LS-01 boundary block-mode promotion gate (measure-then-flip): the
        # per-frontend boundary-escape measurement over the production apply lanes
        # + the safety-first kept-observe decision (no frontend flipped; EE/UK
        # have real latent escapes, NO/SE op-set-clean but corpus-unverified here).
        "test_apply_seam_boundary_blockmode.py",
        # Receipt-totality contract (observe). The receipt analogue of
        # coverage-totality over the accumulated per-op
        # receipt ledger (landed-writes <-> receipts is a bijection), surfaced as
        # a non-blocking APPLY.RECEIPT_TOTALITY_OBSERVED on the separate
        # observations lane (its STAGED strict twin APPLY.RECEIPT_TOTALITY_REQUIRED
        # registered but unrouted). Synthetic-profile mechanism coverage.
        "test_receipt_totality.py",
        "test_audit_2026_10_30_receipt_identity.py",
        "test_write_receipt_hash_contract.py",
        # XP-06 cross-jurisdiction invariant-parity audit: the read-mostly
        # analysis that builds the invariant x frontend parity matrix from the
        # real ApplyProfile registrations (AST-scanned) + the FI reference upper
        # bound, and emits typed INVARIANT_COVERAGE_DIVERGENCE rows (e.g. EE's
        # LS-03 occupancy=block vs the other tree frontends' no-op default).
        "test_cross_jurisdiction_parity.py",
        # Ledger #29 cross-frontend RENUMBER WriteReceipt certificate census:
        # each production emitter lane (EE/EU/NO/SE/UK/US) must satisfy the same
        # dossier predicates (migration_rule_ids, boundary authorization,
        # apply-outcome consistency, structural-stage cleanliness) plus a static
        # guard over every ``renumber_migration_rule_ids=`` ApplyProfile site.
        "test_renumber_write_receipt_certificate_census.py",
        # #186 θ (theta) TotalizationTable: the DECLARED, conformance-tested spec
        # of the grafters' off-domain (precondition-failure) behaviour. The core
        # neutral θ type (Reject/NoopIdempotent/Recover) + SE (strict default) &
        # NO (rich recovery) tables, with each declared (action, failure_class)
        # cell bound to the ACTUAL runtime disposition via the real conserved
        # apply path. Parallel-first: control-flow routing deferred to the
        # load-bearing follow-up.
        "test_totalization_conformance.py",
        # #186 §4.2 item 4 / §7 delta #4: the neutral LabelAlgebra seam
        # (parse / successor-set / order / collision) + EE_LABEL_ALGEBRA, the
        # DECLARED, conformance-tested mirror of Estonia's superscript ``§10¹`` /
        # lettered ``14a`` label calculus. Each op is bound to EE's ACTUAL label
        # code (default_label_sort_key / normalized_label_key / _normalize_num),
        # plus neutral-type order-law + parse round-trip unit tests.
        # Parallel-first: grafter relabel-path routing deferred to the follow-up.
        "test_label_algebra.py",
        # Canonical-operation closure/outcome/account checks at the apply seam.
        "test_operation_account_checker.py",
        "test_operation_calculus_completion.py",
        "test_operation_calculus_apply_seam.py",
        # Explicit text-selector selection is part of effect and producer
        # identity. Legacy selectors with no selection keep their bytes.
        "test_operation_selector_selection_identity.py",
        # CO7 production family qualification matrix: real apply-owned
        # observations remain total while unsupported families stay typed
        # blockers.  This is evidence-plane coverage, not replay authority.
        "test_operation_family_matrix.py",
        # CO7 production observation owner and its apply-seam guard-liveness
        # tests remain in the property/accounting lane until broader family
        # qualification is complete.
        "test_operation_observation_capture.py",
        "test_state_head.py",
    ),
    "core_compile_projection": (
        "test_canonical_intent_projection.py",
        "test_compile_metadata_default_fail_loud.py",
        "test_akn_projection.py",
        "test_fi_document_invariants.py",
        "test_fi_effect_lifecycle_projection.py",
        "test_fi_compile_facade.py",
        "test_compile_records.py",
        "test_compile_record_carrier.py",
        "test_compile_result.py",
        "test_compile_views.py",
        "test_emitters_compile_metadata_required.py",
        "test_export_emitters_compile_metadata_round2.py",
        "test_fi_graph_build_contract.py",
        "test_pipeline_capture.py",
        "test_fi_provenance.py",
        "test_hyperlinks.py",
        "test_verify_chain.py",
        # Step 1: provenance graph substrate
        "test_provenance_graph.py",
        "test_fi_provenance_graph_facade.py",
        "test_provenance_graph_storage.py",
        "test_unique_byte_run_texts.py",
        # Step 5: compile metadata + reproducibility fingerprints
        "test_compile_metadata.py",
        "test_compile_metadata_verify.py",
        "test_compile_facade_v3.py",
        "test_export_emitters_compile_metadata.py",
        "test_build_index_db_compile_metadata.py",
        "test_payload_realization.py",
        # Stage CAS artifacts are compile/projection-plane commitments; their
        # canonical round-trip and identity firewall belong with this shard.
        "test_compiled_source_artifact.py",
        "test_stage_artifact_store.py",
        # Performance manifests, dossiers, and runtime artifact wiring are
        # likewise typed compile/projection accounting surfaces.  Keep their
        # contract tests explicit so the shard validator cannot silently route
        # a new performance lane through the unreviewed misc bucket.
        "test_performance_manifest.py",
        "test_performance_dossier.py",
        "test_stage_artifact_runtime.py",
        # Closed per-stage dependency schemas for cacheable stages.
        "test_stage_dependency_schema.py",
        # Production-path determinism matrix (bound inputs / ambient residual).
        "test_determinism_matrix.py",
        # Typed stage-cache reuse admission.
        "test_stage_reuse_admission.py",
        # Evidence-only; no public schema / mutation authority. Housed here so
        # --affected stays bounded while evidence_claims carries an unrelated
        # base JsonValue-alias residual on this pin.
        # IAE materialization account qualification consumes the existing
        # ReplayProducts materialization stage and belongs with its bounded
        # stage-artifact/proof-transaction owner.
        "test_iae_fi_materialization_account.py",
        # IAE-02 compares the same owner-routed stage-account artifact without
        # admitting replay, currentness, or cache reuse.
        "test_iae_stage_account_compare.py",
        "test_proof_transaction.py",
        "test_transition_artifact.py",
        "test_transition_artifact_compare.py",
        # Standalone exact whole-node REPLACE transition checker (detached
        # language-neutral facts; never imports apply/replay mutation paths).
        "test_exact_node_replace_check.py",
        # Exact-node replacement translation validation: constructive reference
        # cut plus a differential account against the live checker.
        # Read-only CNF projection and independent expected-universe checks.
        "test_cnf_checker.py",
        "test_cnf_congruence.py",
        "test_cnf_foundation.py",
        "test_cnf_selected_state_adapter.py",
        # Replay-product dossier is a read-only CNF projection boundary; it
        # records missing owner bindings rather than granting qualification.
        "test_cnf_replay_dossier.py",
        # Owner-frontier guard-liveness: the UK replay fold (and optional real
        # FI ReplayResult witness) must run in the bounded CNF projection shard.
        "test_cnf_owner_frontier.py",
        "test_cnf_selected_state_qualification.py",
    ),
    "core_materialization_invariants": (
        "test_fi_materialization_invariants.py",
        "test_fi_materialization_totality.py",
        "test_crossjur_materialization_universe.py",
        # Address-only occupancy is the Core materialization invariant for
        # explicit negative slots and their checked PIT rebasing.
        "test_address_occupancy_legal_state.py",
        "test_address_occupancy_materialization.py",
    ),
    "core_replay_timeline": (
        "test_part_snapshot_section_retention.py",
        "test_replay_lints.py",
        "test_replay_metamorphic.py",
        "test_replay_small_model.py",
        "test_fi_timeline.py",
        "test_commencement_totality_audit.py",
        "test_citation_graph_totality_audit.py",
        "test_compare_eid_parity_audit.py",
        "test_oracle_divergence_kernel.py",
        "test_oracle_default_policy_parity.py",
        # NB: test_uk_oracle_divergence_parallel_run.py is intentionally NOT pinned
        # here — it matches the "uk" shard's test_uk_*.py glob, and the flat
        # fnmatch matcher has no per-shard exclusion, so a second explicit pin
        # would double-own it (fails validate()). It runs in the "uk" shard.
        "test_replay_determinism_audit.py",
        "test_provenance_totality_audit.py",
        "test_coverage_totality_audit.py",
        "test_overlay_default_effect_execution_authorization_false.py",
        "test_audit_observation_promoted_to_authority.py",
        "test_audit_attestation_policy_gap.py",
        "test_know_invariants.py",
        "test_timeline_invariants.py",
        "test_timeline_lineage_contracts.py",
        "test_audit_2026_10_30_lineage_occupancy.py",
        "test_timeline_materialization_stage.py",
        # Materialization §13 falsifiers against the default consumer — same
        # core timeline/materialization owner as the stage test above.
        "test_materialization_complete_value_falsifiers.py",
        # Base-less overlay still grafts a selected grandchild.
        "test_timeline_baseless_grandchild_overlay.py",
        # Exact-scope payload paths indexed once per operation list.
        "test_timeline_requested_payload_paths.py",
        # PIT materialization interaction file; same owner as the stage test above.
        "test_interaction_2026_10_30_timeline.py",
        "test_audit_2026_10_30_timeline_workspace.py",
        "test_timeline_landing_copy_budget.py",
        "test_timeline_duplicate_payload_ordinals.py",
        "test_timeline_schedule_root_alias.py",
        "test_timeline_promotion.py",
        "test_timeline_results_contracts.py",
        "test_timeline_results_exact_type_falsifiers.py",
        "test_timeline_parent_exact_type_consumers.py",
        # Core-neutral checked-transition history input carriers, CORE-1
        # checker, CORE-2 producer derivation, and the pure influence relation.
        "test_timeline_history_input_account.py",
        "test_timeline_source_compilation_required_effect.py",
        "test_timeline_parent_storage_path.py",
        "test_compile_timelines_ex_checked_history.py",
        "test_verified_parent_timeline_compilation.py",
        "test_verified_checked_parent_timeline_compilation.py",
        # Selected legal-state cut and pure assembly over the same verified finish.
        "test_selected_legal_state_cut.py",
        "test_timeline_execution_history.py",
        "test_timeline_raw_query_observation.py",
        # History compile admission keeps one mode and the old refusal strings.
        "test_history_compile_admission.py",
        # One compile attempt builds one timeline input account.
        "test_timeline_input_account_built_once.py",
        # Planner-owned genesis origin carrier and independent partition/date
        # checker over the existing timeline-plan algebra.
        "test_planned_genesis_origin.py",
        # Parent-process terminals project custody and record edits.
        "test_parent_process_terminal_projection.py",
        "test_parent_process_terminal_edits.py",
        # Core-neutral projected sparse process-account receiving (FI
        # projects; Core receives the sealed account).
        "test_core_timeline_projected_sparse.py",
        "test_timeline_ordinary_history_composition.py",
        "test_replay_products_checked_history.py",
        "test_checked_history_later_consumers.py",
        "test_timeline_input_occurrence_ref.py",
        "test_timeline_frozen_output_product.py",
        "test_timeline_frozen_output_section_species.py",
        "test_timeline_finish_work_counts.py",
        # Indexed ownership is not reclassified, and anchors do not invent children.
        "test_timeline_ownership_collision.py",
        "test_timeline_exact_anchor.py",
        "test_timeline_output_verification.py",
        "test_timeline_output_codec_differential.py",
        "test_timeline_occurrence_projection.py",
        "test_timeline_selection_contracts.py",
        "test_temporary_expiry_presence.py",
        "test_fi_precedence_mutation_runner.py",
        "test_fi_precedence_mutation_witness.py",
        "test_statute_validity_query_contract.py",
        "test_timeline_sparse_overlay_contract.py",
        # Pinned FI timeline adjudication rows are projection/evidence
        # witnesses for the timeline owner, including their optional archive
        # identity check.
        "test_fi_timeline_adjudication_fixture.py",
        # GB6 read-only row dossiers preserve fixture witnesses and reviewer
        # handoff fields; they never mutate timeline state.
        "test_fi_timeline_adjudication_dossiers.py",
    ),
    "core_surface_semantic": (
        "test_core_firewall_no_fi_definition_phrases.py",
        # iter2 W5 H1: AST-scan no-leak test for the §2.3 core/frontend firewall
        # fix that moved ``lawvm.core.pool_mention`` (Finnish fiscal doctrine)
        # into ``lawvm.finland.pool_mention_primitive``. Mirrors the precedent
        # of ``test_core_firewall_no_fi_definition_phrases.py`` above.
        "test_core_firewall_no_fi_fiscal_doctrine.py",
        # AST-scan §2.3 firewall test — no ``lawvm.finland.<module>``
        # implementation-level paths anywhere in ``lawvm.core.*``. Mirrors the
        # ``test_core_firewall_no_fi_fiscal_doctrine.py`` precedent after
        # implementation-level Finland paths were lifted out of core.
        "test_core_firewall_no_finland_module_paths.py",
        "test_core_firewall_no_fi_editorial_language.py",
        # AST-scan §2.3 firewall test — the FI ``he_draft`` document-role idiom
        # (source_role="he_draft") must never leak into ``lawvm.core`` as a
        # machine identifier. Mirrors the sibling firewall no-leak tests above.
        "test_core_firewall_no_he_draft_source_role.py",
        "test_comparison_normalization.py",
        "test_comparison_normalization_shared_lifts.py",
        "test_composite_interaction_reference_model.py",
        "test_fi_abstraction_modules.py",
        "test_fi_actor_modal.py",
        "test_fi_anaphora.py",
        "test_fi_annotation_independence.py",
        "test_fi_cross_lens_passes.py",
        "test_fi_defined_terms.py",
        "test_fi_definition_graph.py",
        "test_fi_definition_lint_precision.py",
        "test_fi_delegation_edge_adapter.py",
        "test_fi_delegation_instrument.py",
        "test_fi_deontic_core_lens.py",
        "test_fi_deontic_frame_edges.py",
        "test_fi_eu_directive.py",
        "test_fi_eu_nickname_binding.py",
        "test_fi_eu_reference_year_first_suffix.py",
        "test_fi_exception_condition.py",
        "test_fi_export_parity.py",
        "test_fi_frame_affordances.py",
        "test_fi_frame_id_collisions.py",
        "test_fi_frame_relations.py",
        "test_fi_derivation_edges.py",
        "test_fi_graph_build.py",
        "test_fi_graph_parity.py",
        "test_fi_interlink_target_subsection.py",
        "test_fi_interlink_targets.py",
        "test_fi_interlinks.py",
        "test_fi_internal_ref_span_boundary.py",
        "test_fi_internal_refs.py",
        "test_fi_lemma_gate.py",
        "test_fi_lemma_index.py",
        "test_fi_lens_anaphora.py",
        "test_fi_lens_defined_terms.py",
        "test_fi_lens_definitions.py",
        "test_fi_lens_frames.py",
        "test_fi_lens_references.py",
        "test_fi_lens_temporal_actor.py",
        "test_fi_lens_token_migration.py",
        "test_fi_morph_analyze_open.py",
        "test_fi_case_frame.py",
        "test_fi_case_frame_group.py",
        "test_fi_morph_overlay.py",
        "test_fi_morphology.py",
        "test_fi_norm_composition.py",
        "test_fi_norm_subject_and_procedure_edges.py",
        "test_fi_op_provenance.py",
        "test_fi_overlay_projection.py",
        "test_fi_procedure.py",
        "test_fi_ref_lints.py",
        "test_fi_reference_span_alignment.py",
        "test_fi_references_delegation.py",
        "test_fi_registry_nicknames.py",
        "test_fi_sanction.py",
        "test_fi_sanction_reference.py",
        "test_fi_segmentation_graph.py",
        "test_fi_source_identity_stage.py",
        "test_fi_source_unit_stage.py",
        "test_fi_term_use.py",
        "test_fi_treaty_article.py",
        "test_fi_treaty_vague.py",
        "test_fi_core_graph.py",
        "test_diagnostic_records.py",
        "test_elaboration_context_contracts.py",
        "test_fi_parse_witness.py",
        "test_phase_result_*.py",
        "test_semantic_*.py",
        "test_fi_semantic_*.py",
        # Semantic-repeal interaction file. test_semantic_*.py does not match
        # this name, so the pin does not need an owner override.
        "test_interaction_2026_10_30_semantic_repeal.py",
        "test_solver_slot_assignment.py",
        "test_fi_sched_window_totality.py",
        "test_fi_scope_lattice_totality.py",
        "test_fi_surface_*.py",
        "test_table_*.py",
        "test_fi_table_*.py",
        "test_temporal_pit_seeds.py",
        "test_temporal_resolution.py",
        "test_fi_temporal*.py",
        "test_fi_token_actor_modal.py",
        "test_fi_token_delegation.py",
        "test_fi_token_model.py",
        "test_fi_token_procedure.py",
        "test_fi_token_sanction.py",
        "test_fi_tokenize_char_offsets.py",
        "test_fi_tokentape.py",
        "test_interlinks.py",
        "test_fi_projection_rows.py",
        "test_invariant_surface_matrix.py",
        "test_legal_surface_graph.py",
        "test_legal_surface_lints.py",
        "test_reference_sets.py",
        "test_surface_lints.py",
    ),
    "tools_cli_debug_hotspot": (
        "test_fi_cli_debug_tools.py",
    ),
    "tools_cli_oracle": (
        "test_fi_oracle_check.py",
        "test_fi_oracle_projection.py",
        "test_oracle_text.py",
    ),
    "tools_cli_debug": (
        "test_check_consistency.py",
        "test_bisect_support_fail_loud.py",
        "test_coverage_totality_report.py",
        # T4a LS-05 scope-confidence totality-gap census: additive provenance
        # derivation + deterministic pure grouping (hermetic, no corpus).
        "test_fi_scope_gap_census.py",
        # Step 3.2b-i: FI execution-subject adapter — ResolvedOp -> closed
        # executable projection accepted by the frozen neutral carrier, + fail-closed
        # guards on absent runner reads. Hermetic (synthetic ResolvedOp).
        "test_fi_execution_subject_adapter.py",
        # Step 3.2b-ii (V2): FI action/intent/claim reconciliation kernel — pure,
        # fail-closed and outside the one-writer waist. Hermetic.
        "test_fi_execution_subject_reconcile.py",
        "test_lawvm_profile_cli.py",
        "test_proof_gate_summary.py",
        "test_fi_self_consistency.py",
        "test_spec_authority.py",
        # #191 oracle-defect external-confirmation rail (keeper acknowledgments).
        "test_oracle_defect_confirmation.py",
        "test_spec_ledger.py",
        "test_spec_ledger_discovery.py",
        # §8(7) frontier ranking: B × S × EIG replaces raw firing-count as the rank key.
        "test_spec_ledger_frontier.py",
        "test_spec_ledger_uk.py",
        "test_spec_ledger_uk_catalog.py",
        "test_spec_ledger_uk_catalog_supplement.py",
        "test_spec_ledger_report.py",
        "test_spec_ledger_ee_catalog.py",
        "test_spec_ledger_se_catalog.py",
        "test_spec_ledger_ee.py",
        "test_spec_ledger_no.py",
        "test_spec_ledger_se.py",
        "test_spec_ledger_eu.py",
        "test_spec_ledger_no_catalog.py",
        "test_spec_ledger_nz_catalog.py",
        # iter4 W1 C1: new EU spec_ledger catalog (mirror of SE/EE/the-UK precedent
        # shape; 5-test anti-drift guard — coverage + dead + non-empty + excluded
        # + dir-present). Previously EU had NO AST-discovery catalog at all.
        "test_spec_ledger_eu_catalog.py",
        "test_delegate_tool.py",
        "test_fi_spec_ledger_catalog.py",
        # #181 spec-ledger enrichment: S/P rule_role + falsifier + ≺/≈ glue guards.
        "test_fi_spec_ledger_meta.py",
        "test_spec_ledger_meta.py",
        # #184 Canonical Text-State Form v0: projection + control-pair admission
        # gate (incl. negative rejection test) + migrated editorial rules + the
        # spec-ledger glue unification + bench byte-identity guard.
        "test_ctsf.py",
        # #197 CTSF Phase 2: STATE_INDEX commensurability layer (each typed
        # residual + the commensurability-first short-circuit), the two
        # newly-migrated label-redundancy rules (+ negative gate test), the
        # parallel residual-set report, and the bench byte-identity guard.
        "test_ctsf_phase2.py",
        "test_ctsf_frontend_wording_elision.py",
        "test_diagnose_phase.py",
        "test_diff.py",
        "test_dump.py",
        "test_dump_json_hashes.py",
        "test_dump_tombstone_render.py",
        # `lawvm show` — pretty human-readable statute tree; counterpart to dump.
        "test_tools_show.py",
        "test_tools_show_uncertainty.py",
        "test_fi_freshness_tool.py",
        "test_fi_provision_state.py",
        "test_cli_provision_state.py",
        "test_fi_bound_provision_state_cli.py",
        "test_fi_checked_conditioned_original_cli.py",
        "test_fi_parse_view.py",
        "test_fi_refs_view.py",
        "test_bill_analysis.py",
        "test_bill_counterfactual_effects.py",
        "test_dangling_references.py",
        "test_dangling_temporal_cause.py",
        "test_cross_reference_integrity_report.py",
        # test_eu_reference_report.py is owned by the `eu` shard's test_eu_* glob.
        "test_reference_integrity_demo_report.py",
        "test_provision_state_window_unmaterialized.py",
        # Exact, descendant, and suffix reads honor required-effect influence.
        "test_public_leaf_influence.py",
        "test_read_provision.py",
        "test_reconcile.py",
        # The maintained checked reconcile-batch CLI admission controls
        # (console route, receipt/custody binding, refusal population).
        "test_fi_reconcile_batch_admission.py",
        "test_explain_snippet.py",
        "test_fi_reconcile_sweep.py",
        "test_fi_reconcile_sweep_fail_loud.py",
        "test_coverage_totality_report.py",
        "test_replay_cli_contract.py",
        "test_fi_replay_all_cli.py",
        # CLI and provision read-path interaction files. They stay with the
        # general tools/CLI owner (test_read_provision.py, replay CLI contract).
        "test_interaction_2026_10_30_cli.py",
        # Dropped CLI flags and unsupported jurisdictions exit 2.
        "test_cli_dropped_flag_failures.py",
        "test_interaction_2026_10_30_read_path.py",
        "test_audit_2026_10_30_as_of_lexical.py",
        "test_verify_facade_execution.py",
        "test_verify_observations.py",
        # General tool guard-liveness tests.  They stay with the existing
        # general tools owner rather than falling into an implicit misc lane.
        "test_bisect_support_fail_loud.py",
        "test_coverage_totality_report.py",
        "test_fi_reconcile_sweep_fail_loud.py",
    ),
    "tools_ctsf_gate": (
        # CTSF residual-set-diff gate surface. Split out of tools_cli_debug so
        # baseline and gate-module edits do not pull unrelated CLI/debug tests.
        "test_ctsf_gate.py",
        "test_ctsf_gate_ee.py",
        "test_ctsf_gate_uk.py",
        "test_ctsf_gate_eu.py",
        "test_ctsf_gate_nz.py",
        "test_ctsf_gate_se.py",
        "test_ctsf_gate_no.py",
        "test_ctsf_gate_us.py",
        # CTSF mis-typing canary: a secondary audit re-derives billability from each
        # residual's raw rule_id (independent of the classifier's family verdict) and
        # surfaces any billable-rule residual typed into a non-failing family — proving a
        # mis-typed replay-bug can't ride an 11-family non-failing space to a green gate.
        "test_ctsf_gate_family_typing_canary.py",
        "test_ctsf_predecessor_audit.py",
        "test_ctsf_unaccounted_amendment.py",
        "test_op_diff.py",
    ),
    "tools_runtime_io": (
        "test_corpus_store_path_validation.py",
        "test_corpus_sweep.py",
        "test_corpus_xml_parser_ratchet.py",
        "test_xml_parse_hardened.py",
        "test_fi_acquisition.py",
        "test_fi_source_anchor.py",
        "test_fi_process_acquisition_digest_consumer.py",
        "test_fi_consolidated_artifacts.py",
        "test_branch_demo.py",
        "test_certificate_bundle.py",
        "test_cert_emit_registry_disposition.py",
        "test_certificate_stage_roots.py",
        "test_fi_export_sql.py",
        "test_fi_export_transition_graph.py",
        # Same-instant FI rematerialization keeps the carried influence subject.
        "test_fi_rematerialization_retains_subject.py",
        "test_export_fi_actors_fail_loud.py",
        "test_export_fi_pools_fail_loud.py",
        "test_export_fi_sections_text_fail_loud.py",
        "test_export_fi_he_branch_ops_fail_loud.py",
        "test_export_viewer_corpus.py",
        "test_parallel_lint.py",
        "test_parallel_lint_fail_loud.py",
        "test_projection_freshness_fail_loud.py",
        "test_bilingual.py",
        "test_sql_query_fail_loud.py",
        "test_statute_family.py",
        "test_script_ir_section_collectors.py",
        "test_export_regime_history.py",
        "test_regime_history.py",
        "test_graph_export.py",
        "test_markdown_git_export.py",
        "test_export_markdown_git_safe_path.py",
        # iter2 W6 Fix 2 (MEDIUM-3): curl argv ``--`` separator for NO + EE
        # fetch paths (argument-injection guard).
        "test_curl_separator.py",
        "test_import_zip.py",
        "test_parallel_corpus_determinism.py",
        "test_projection_freshness.py",
        "test_projection_rederivation_audit.py",
        "test_tier_2_storage.py",
        "test_worker_pool.py",
        "test_fi_parse_compare.py",
        "test_script_ir_section_collectors.py",
        # Track-C spec-§2 A/B: intelligent XML-vs-PDF adjudication over a
        # de-facsimiled reconstruction; acceptance = EXTRA+STRUCTURE down,
        # MISSING not up, NUMERIC unchanged (mocked adjudicator, hermetic).
        "test_fi_parse_compare_defacsimile_ab.py",
        # Corpus-scale end-to-end A/B harness (fi-parse-corpus): enumeration +
        # PDF/XML sibling pairing, worst-first ranking, success-criterion
        # aggregate, and byte-identical determinism (scripted stub processor,
        # hermetic — the live corpus sweep is operator-invoked, not CI).
        "test_fi_parse_corpus.py",
        # Reliability calibration U-curve harness (fi-calibration): region
        # subdivision, per-config end-to-end post-stitch scoring, ceiling
        # detection + 0.7x operating-point derating, adaptive-policy version-tag
        # fold, and proxy validation (fake reader, hermetic — the live GPU sweep
        # is operator-invoked, not CI).
        "test_fi_calibration.py",
        # Vision transcription-error calibration harness (fi-vision-read-calibration):
        # GT extraction/validation, CER/WER/hallucination metrics, crop/reflow geometry,
        # read-cache keying, and the config-grid runner + multi-read consensus (stub
        # backend, hermetic — no :8080 / libvoikko call in CI).
        "test_fi_vision_read_calibration.py",
        # VoI-staged corpus reliability sweep driver (fi-sweep): escalating
        # superset-nested stratified stages, the per-stage NUMERIC-exact + accept-
        # regression gate (PROCEED clean / STOP on regression, dropping the next
        # tranche), deterministic dry-run plan, resume skipping completed PDFs, and
        # the ranked residual-defect-class report (fake processor, hermetic — the
        # full GPU run is operator-invoked, not CI).
        "test_fi_sweep.py",
        # PDF→IR amendment EXACTNESS eval harness (fi-amendment-ir-compare):
        # op IR-equivalence (PDF→ops vs XML→ops) + the payload BODY-text diff,
        # and the corpus aggregation/JSONL driver. Hermetic siblings of the
        # fi-parse-compare / fi-parse-corpus A/B harnesses above.
        "test_fi_amendment_ir_compare.py",
        "test_fi_amendment_ir_corpus.py",
        "test_fi_amendment_ir_payload.py",
        # HE proposed-effect IR EXACTNESS eval harness (fi-he-ir-compare, phase 2):
        # the scripted-witness op-equivalence diff + the corpus driver.
        "test_fi_he_ir_compare.py",
        "test_fi_he_ir_corpus.py",
        # HE-payload Disposition derivation (Doc-4 seed): the FI-specific
        # payload status→Disposition mapping + the additive per-Disposition census.
        "test_fi_he_payload_disposition.py",
        # T3.2 independent HE lowering + dual-apply: the pure sentinel dual-applier
        # and the independent AKN-reference lowerer that promote to a two-independent
        # -paths ReferenceExact. Hermetic siblings of the HE op-equivalence family.
        "test_fi_he_dual_apply.py",
        "test_fi_he_independent_lowering.py",
        # Typed lineage-disjointness predicate (lawvm.core.lowering_lineage):
        # the jurisdiction-general PROOF of two-path independence the HE dual-apply /
        # independent-promotion gate now rests on (replacing the lowering_id string
        # inequality). Hermetic; a sibling of the HE dual-apply family it serves.
        "test_lowering_lineage.py",
        # T2.1 hidden accepted-unit audit harness: the report-only Clopper-Pearson
        # error bar plus blind review population over the accepted HE payload/independent
        # population. Driven by the same fi-he-ir-corpus sweep.
        "test_accepted_unit_audit.py",
        # HE op-equivalence DECLARED spec (P3.2): the content-addressed
        # HEOpEquivalenceSpec descriptor + the nearest-wrong material-mutant
        # masking battery that MEASURES the shared-parser false-accept rate.
        "test_fi_he_op_equivalence_spec.py",
        "test_fi_he_equivalence_masking.py",
        # HE-IR-compare supporting lanes (LLM transport INJECTED, hermetic): the
        # johtolause span-tagger + its determinism-firewall cache, the payload-
        # divergence adjudicator, and the payload-verdict content-addressed store.
        "test_fi_he_johtolause_tagger.py",
        "test_fi_he_payload_adjudicator.py",
        "test_fi_he_payload_verdict_store.py",
        # Legally-inert encoding quotient (finland.op_equivalence) the payload
        # compare folds over: inert invisible/whitespace collapse, visible-glyph
        # differences fall through as typed residuals.
        "test_fi_op_equivalence.py",
        # Phase-3 appendix-structure prototype (fi-appendix-structure): pure
        # numeric-completeness / cross-witness metrics + Docling-node → table-IR
        # lowering on plain data (hermetic; the docling/pdfium seam is not driven).
        "test_fi_appendix_structure.py",
        # Level-1 producer usefulness A/B (fi-producer-compare): reused NUMERIC /
        # WER / word-coverage scorers + per-page union combo, typed-failure
        # discipline, token attribution (scripted fake producers, hermetic).
        "test_fi_producer_compare.py",
        "test_fi_producer_compare_fail_loud.py",
        # Phase-3 vision witness layer: holistic sanity screen (garble/gestalt,
        # never graduates) + false-graduation canary ratchet (frozen mutant gold) +
        # the end-to-end vision-lane wiring proof (build_statute_report + derived-IR
        # sink + corroborate edge, hermetic with a scripted region reader).
        "test_fi_appendix_vision_screen.py",
        "test_fi_appendix_vision_canary.py",
        "test_fi_appendix_vision_wiring.py",
        # MinerU firewalled table producer: pure HTML grid-occupancy parse + MineruTable
        # → StructuredTable lowering + the born-digital text-layer VERIFY GATE (glyph
        # errors typed, never graduated) + store-replay / cold-offline control flow. The
        # subprocess seam (external py3.12 venv) is never driven in CI.
        "test_mineru_producer.py",
        # MinerU appendix-table CELL Disposition census (T1.2 cell family): the additive,
        # honest projection over the existing per-cell verify states — closed/total mapping
        # (unknown state fails loud), reconciliation with the raw status counts, the additive
        # --mineru-disposition-census wire contract, and the HARD zero-positive invariant
        # (no cell is Corroborated/ReferenceExact without a calibrated bound).
        "test_fi_appendix_cell_disposition.py",
        # False-graduation canary (fi-verification-canary): the error bar on "verified".
        # Seeds known errors and drives the REAL gates — op-equivalence quotient, vision
        # consensus reconcile (Gate A/B), MinerU table verify — measuring the per-class
        # false-graduation rate (fold non-masking, Gate-B correlated false-corroboration,
        # the omitted-cell census blind-spot). Stub witnesses, hermetic (no :8080/subprocess).
        "test_fi_verification_canary.py",
        # Runtime-I/O/export tool guard-liveness tests.
        "test_export_fi_actors_fail_loud.py",
        "test_export_fi_he_branch_ops_fail_loud.py",
        "test_export_fi_pools_fail_loud.py",
        "test_export_fi_sections_text_fail_loud.py",
        "test_fi_producer_compare_fail_loud.py",
        "test_parallel_lint_fail_loud.py",
        "test_projection_freshness_fail_loud.py",
        "test_sql_query_fail_loud.py",
        "test_corpus_sweep.py",
    ),
    "tools_audit_restructure": (
        "test_fi_restructure_plan.py",
    ),
    "tools_audit_blame": (
        "test_blame.py",
    ),
    "tools_audit_release": (
        "test_fi_audit.py",
        "test_audit_staleness_fail_loud.py",
        "test_disagreement_fail_loud.py",
        "test_fi_annotation_witness.py",
        "test_fi_audit_channels.py",
        "test_tool_fail_loud_carriers.py",
        "test_fi_audit_scripts.py",
        "test_ci_shards.py",
        "test_critical_path_frontier.py",
        "test_review_delta.py",
        "test_fi_failures.py",
        "test_fi_failures_typed_scope.py",
        "test_finding_registry.py",
        "test_viewer_finding_catalog.py",
        "test_fi_helpers.py",
        "test_publication_guarantees.py",
        "test_release_docs.py",
        "test_measure_legal_address_notation.py",
        "test_address_label_residue.py",
        "test_corpus_frontend_sweep.py",
        "test_legal_inclusion_demo.py",
        "test_distribution_release_gates.py",
        "test_runtime_frame_reserve.py",
        # Public wording/runtime contract is a release-facing projection
        # guard; it has no jurisdiction replay dependency.
        "test_public_runtime_contract.py",
        "test_fi_source_normalize.py",
        "test_fi_step_attribution.py",
        "test_structural_*.py",
        "test_invariant_harvest.py",
        "test_fi_recall_audit.py",
        "test_fi_uncovered_recovery_audit.py",
        "test_audit_staleness_fail_loud.py",
    ),
    "tools_bench_inventory": (
        "test_bench_report.py",
        "test_bench_failures.py",
        "test_bench_triage.py",
        "test_bench.py",
        "test_bench_failures.py",
        "test_bench_anchor_set.py",
        "test_bench_contract.py",
        "test_bench_contract_adapters.py",
        "test_fi_bench_contract_adapter.py",
        "test_fi_bench_comparable.py",
        "test_fi_bench_corpus_denominator_v1.py",
        "test_fi_aux_pit_probe.py",
        "test_fi_aux_pit_bench.py",
        "test_all_pit_driver.py",
        "test_fi_anchor_manifest.py",
        "test_temporal_holdout.py",
        "test_fi_oracle_amb_match.py",
        "test_fi_segmentation_neutralizer.py",
        "test_bench_curate.py",
        "test_parse_bench.py",
        "test_parse_characterize.py",
        "test_parse_characterize_fail_loud.py",
        "test_fi_corpus.py",
        "test_divergence_heuristics.py",
        "test_frontier.py",
        "test_frontier_fail_loud.py",
        "test_fi_gold_tool.py",
        "test_fi_metadata.py",
        "test_parser_smell_inventory.py",
        "test_refs_bench.py",
        "test_replay_adjudication_inventory.py",
        "test_replay_debt_inventory.py",
        "test_report_query.py",
        "test_residual_ledger.py",
        "test_seeded_fault_study.py",
        "test_bench_failures.py",
        "test_frontier_fail_loud.py",
        "test_parse_characterize_fail_loud.py",
    ),
}

SHARD_GROUPS: dict[str, tuple[str, ...]] = {
    "frontends": (
        "estonia",
        "eu",
        "finland",
        "korea_sources",
        "japan",
        "new_zealand",
        "norway",
        "starter",
        "sweden",
        "uk",
        "us_federal",
    ),
    "modules": ("core", "evidence", "properties", "properties_timeline", "substrate", "tools"),
    "evidence": ("evidence_claims", "evidence_core", "evidence_reports"),
    "core": (
        "core_discipline_gates",
        "core_ir_contracts",
        "core_tree_apply",
        "core_compile_projection",
        "core_materialization_invariants",
        "core_replay_timeline",
        "core_surface_semantic",
        "producer_closed_owners",
    ),
    "tools": (
        "tools_ctsf_gate",
        "tools_cli_debug_hotspot",
        "tools_cli_oracle",
        "tools_cli_debug",
        "tools_runtime_io",
        "tools_audit_restructure",
        "tools_audit_blame",
        "tools_audit_release",
        "tools_bench_inventory",
    ),
    "estonia": ("estonia_sources", "estonia_replay_semantics", "estonia_replay_logic"),
    "finland": (
        "finland_sources",
        "finland_parse_payload",
        "finland_replay_compile",
        "finland_replay_grafter",
        "finland_replay_products_core",
        "finland_replay_products_support",
        "finland_replay_rules",
    ),
    "japan": ("japan_sources",),
    "new_zealand": ("new_zealand_sources", "new_zealand_effects", "new_zealand_reports"),
    "sweden": ("sweden_fetch", "sweden_misc"),
    # FAST VALIDATION PATH for ingest-local edits (src/lawvm/ingest/**, its
    # finland/source_document shim, and the fi_parse_*/fi_calibration drivers).
    #
    # WHY THIS EXISTS: ``--affected src/lawvm/ingest/...`` maps (below, in
    # SOURCE_SHARD_PREFIXES) to the whole ``finland`` + ``core`` GROUPS plus
    # ``tools_runtime_io`` — 15 shards / ~580 test files — because the ingest
    # modules are transitively
    # imported by the full Finland-replay + core closure (facades / CLIs /
    # registries pull ``source_document`` which pulls ``ingest`` at import time).
    # That map is deliberately conservative and STAYS conservative (a real
    # cross-cutting edit must keep pulling the broad set), so the closure cannot
    # be safely narrowed by import analysis alone — every replay/core shard has
    # at least one test that transitively imports the ingest cone.
    #
    # This ``ingest`` group is the AGENT CONVENTION to use INSTEAD of
    # ``--affected`` while iterating on an ingest-LOCAL change:
    #
    #     ./scripts/ci.sh --shards ingest        # or scripts/validate_ingest.sh
    #
    # It is the BOUNDED, SUFFICIENT set: every test that DIRECTLY exercises
    # ingest behaviour (all ``test_ingest_*`` + ``source_document_*`` in
    # ``core_ir_contracts``; the FI PDF-parse tests in ``finland_sources`` /
    # ``finland_parse_payload``; ``fi_calibration`` / ``fi_parse_*`` in
    # ``tools_runtime_io``) PLUS the whole-graph ratchets an ingest edit can trip
    # (module-role / naming-hygiene / regex in ``core_ir_contracts``;
    # determinism-firewall / discipline gates in ``core_discipline_gates``).
    # ~248 files / 5 shards vs. 580 / 15. It drops only the heavy full-corpus
    # REPLAY shards (finland_replay_*, core_tree_apply / _replay_timeline /
    # _surface_semantic) that load the Finland corpus but never run ingest.
    #
    # This is a convenience gate, NOT a coverage reduction: the full
    # ``./scripts/ci.sh`` remains the pre-push authority.
    "ingest": (
        "finland_sources",
        "finland_parse_payload",
        "core_ir_contracts",
        "core_discipline_gates",
        "tools_runtime_io",
    ),
    # Inner loop for timeline/output/occurrence iteration.  ``--affected
    # src/lawvm/core/`` still maps to ``all``; use this group instead of
    # waiting on every frontend shard.  Full ``./scripts/ci.sh`` remains
    # the pre-push authority.
    "core_timeline": (
        "core_discipline_gates",
        "core_ir_contracts",
        "core_tree_apply",
        "core_compile_projection",
        "core_materialization_invariants",
        "core_replay_timeline",
        "core_surface_semantic",
        "producer_closed_owners",
        "properties_timeline",
    ),
}

SOURCE_SHARD_PREFIXES: tuple[tuple[str, tuple[str, ...]], ...] = (
    # Jurisdiction-owned ledger adapters and catalogs also feed the public CLI report.
    ("src/lawvm/estonia/spec_ledger_", ("estonia", "tools_cli_debug")),
    ("src/lawvm/eu/spec_ledger_", ("eu", "tools_cli_debug")),
    ("src/lawvm/finland/spec_ledger_", ("finland", "tools_cli_debug")),
    ("src/lawvm/new_zealand/spec_ledger_", ("new_zealand", "tools_cli_debug")),
    ("src/lawvm/norway/spec_ledger_", ("norway", "tools_cli_debug")),
    ("src/lawvm/sweden/spec_ledger_", ("sweden", "tools_cli_debug")),
    ("src/lawvm/uk_legislation/spec_ledger_", ("uk", "tools_cli_debug")),
    ("src/lawvm/us_federal/spec_ledger_", ("us_federal", "tools_cli_debug")),
    # Authored UK manual-compilation claims are replay inputs, not documentation;
    # changes must select the bounded UK frontend shard.
    ("data/uk/manual_claims/", ("uk",)),
    # The source-closed hard corpus controls UK replay admission and therefore
    # must select the same bounded frontend shard as the code it exercises.
    ("data/uk/bench_corpus_hard_tight_source_closed.csv", ("uk",)),
    (
        "data/finland/corrigendum_manual.yaml",
        ("finland_replay_products_core", "finland_replay_rules"),
    ),
    (
        "data/finland/source_defect_fixes_fi.yaml",
        ("finland_replay_products_core", "finland_replay_rules"),
    ),
    (
        "data/finland/reference_successor_promotion_claims_fi.jsonl",
        ("core_surface_semantic",),
    ),
    # P4-0 fixture manifest: the tracked selection record for the bilingual
    # Silver vertical; changes must exercise the selection-tool tests.
    ("data/fi/fixtures/", ("finland_sources",)),
    ("src/lawvm/contracts.py", ("core",)),
    ("src/lawvm/graph_build.py", ("core", "tools_cli_debug")),
    ("src/lawvm/semantic/", ("core", "finland", "tools_cli_debug")),
    ("src/lawvm/xml_ingest.py", ("core", "finland", "tools_cli_debug")),
    ("src/lawvm/estonia/", ("estonia",)),
    ("src/lawvm/eu/", ("eu",)),
    ("tests/eu/fixtures/", ("eu",)),
    # Tracked source-system support surfaces sit under ``jurisdictions/``;
    # manifests and API/bench inputs must exercise the same bounded frontend
    # shard as the code that consumes them.
    ("jurisdictions/eu/manifests/", ("eu",)),
    ("jurisdictions/uk/manifests/", ("uk",)),
    ("jurisdictions/uk/openapi/", ("uk",)),
    ("jurisdictions/us/bench/", ("us_federal",)),
    ("jurisdictions/us/manifests/", ("us_federal",)),
    # FI conformance fixtures are test-support inputs owned by the same bounded
    # source/extraction shard as the tests that consume them.  Keep this prefix
    # explicit so an affected run cannot silently ignore fixture-only changes.
    ("tests/fi_conformance_corpus/", ("finland_sources",)),
    ("src/lawvm/finland/", ("finland",)),
    ("src/lawvm/japan/", ("japan",)),
    (
        "tests/fixtures/he_candidate_frontier_sources/",
        ("finland_sources",),
    ),
    # Neutral two-level PDF→IR ingest machinery (Track A move). Its tests did NOT
    # move (the finland compat shim keeps their imports working), so a change to
    # ingest source must trigger those tests — which live in BOTH the finland
    # shard-group (``finland_sources``: struct-build/parsed-store) and the core
    # shard-group (``core_ir_contracts``: llm-adjudicator/nemotron/docling +
    # ``core_discipline_gates``: determinism-firewall).
    #
    # This map stays deliberately CONSERVATIVE (whole finland + core groups plus
    # ``tools_runtime_io``): ingest modules are transitively imported across the
    # full replay/core closure, so ``--affected src/lawvm/ingest/...`` runs 15
    # shards / ~580 files (~13 min). ``tools_runtime_io`` is included because
    # ``fi_calibration`` / ``fi_parse_compare`` / ``fi_parse_corpus`` DIRECTLY
    # import ``lawvm.ingest`` yet live outside the finland/core groups (a former
    # coverage gap). For fast local iteration on an ingest-LOCAL edit, use the
    # bounded ``ingest`` shard GROUP instead (``./scripts/ci.sh --shards ingest``
    # or ``scripts/validate_ingest.sh``); see the ``ingest`` entry in
    # SHARD_GROUPS. Full ``./scripts/ci.sh`` remains the pre-push authority.
    ("src/lawvm/ingest/", ("finland", "core", "tools_runtime_io")),
    ("src/lawvm/new_zealand/", ("new_zealand",)),
    ("src/lawvm/korea/", ("korea_sources",)),
    ("src/lawvm/poland/", ("poland",)),
    ("src/lawvm/norway/", ("norway",)),
    ("src/lawvm/open_law/", ("starter",)),
    ("src/lawvm/switzerland/", ("starter",)),
    ("jurisdictions/switzerland/fixtures/", ("starter",)),
    ("src/lawvm/sweden/", ("sweden",)),
    ("src/lawvm/uk_legislation/", ("uk",)),
    ("src/lawvm/us_federal/", ("us_federal",)),
    ("src/lawvm/api/", ("api",)),
    ("src/lawvm/core/exact_node_replace_check/", ("core_compile_projection",)),
    ("src/lawvm/core/", ("all",)),
    # LAWVM-PY-CONTRACT-1 tooling package: static extraction only; gate on
    # discipline shard (not the generic tools_cli_debug catch-all).
    ("src/lawvm/tools/python_contract/", ("core_discipline_gates",)),
    ("src/lawvm/blocked_p5_scaffold.py", ("starter",)),
    ("src/lawvm/substrate/", ("substrate",)),
    ("tests/fixtures/poland/", ("poland",)),
)

TOOLING_SHARD_PATHS: dict[str, tuple[str, ...]] = {
    ".gitignore": ("tools_audit_release",),
    "scripts/ci.sh": ("tools_audit_release",),
    "scripts/ci_sharded.sh": ("tools_audit_release",),
    # Process-local optional workflow tools and their focused tests belong to
    # the tooling/release shard; they do not import LawVM semantics.
    "scripts/agent_run.py": ("tools_audit_release",),
    "scripts/critical_path_frontier.py": ("tools_audit_release",),
    "scripts/ci_baseline_reds.py": ("tools_audit_release",),
    "scripts/golden_gather.py": ("tools_audit_release",),
    "scripts/pit_coverage_analysis.py": ("tools_audit_release",),
    "scripts/measure_legal_address_notation.py": ("tools_audit_release",),
    "src/lawvm/core/address_label_residue.py": ("tools_audit_release",),
    "src/lawvm/tools/corpus_frontend_sweep.py": ("tools_audit_release",),
    "scripts/sweep_frontend_corpora.py": ("tools_audit_release",),
    "scripts/legal_inclusion_demo.py": ("tools_audit_release",),
    "scripts/agent_context.py": ("tools_audit_release",),
    "scripts/review_delta.py": ("tools_audit_release",),
    # Non-test support module shared by the LawVM API test suite (not collected
    # as a test file itself); an edit must exercise the API shard.
    "tests/api_support.py": ("api",),
    # Switzerland frontend test support is imported by the starter-owned
    # multilingual/replay tests; keep edits to the shared helper on that same
    # bounded shard so an affected run cannot silently skip its consumers.
    "tests/_switzerland_test_support.py": ("starter",),
    # A1 envelope helper is a test-plane adapter over the existing FI guard
    # drills; it must stay on the same bounded replay-rules shard.
    "tests/fi_apply_guard_envelope.py": ("finland_replay_rules",),
    # Corpus-pin replay helper is a test-plane adapter over the FI replay
    # evidence sinks; edits must exercise the bounded replay-rules shard.
    "tests/corpus_pin_helpers.py": ("finland_replay_rules",),
    "tests/pinned_manifestation_archive.py": ("finland_sources",),
    # The parser-smell inventory is imported by the raw-regex, frozen-residue
    # and inventory tests. Keep all of those direct owners
    # in the bounded closure; otherwise editing the sensor itself would pass
    # an affected gate without exercising the ratchets it governs.
    "scripts/inventory_parser_smells.py": (
        "core_discipline_gates",
        "core_ir_contracts",
        "tools_bench_inventory",
    ),
    # The import-graph inventory is shared by the module-role, determinism
    # firewall, and substrate-boundary ratchets.  Keep edits to its parser on
    # the two bounded shards that exercise those consumers.
    "scripts/inventory_module_roles.py": (
        "core_discipline_gates",
        "core_ir_contracts",
    ),
    "scripts/inventory_complexity.py": (
        "core_discipline_gates",
        "core_ir_contracts",
    ),
    "scripts/complexity_diff_report.py": ("core_discipline_gates",),
    "scripts/inventory_python_language_features.py": (
        "core_discipline_gates",
        "core_ir_contracts",
    ),
    "scripts/inventory_test_evidence.py": (
        "core_discipline_gates",
        "core_ir_contracts",
    ),
    "scripts/inventory_guard_drill_repetitions.py": ("core_discipline_gates",),
    "scripts/inventory_control_flow_smells.py": ("core_discipline_gates",),
    # Retained affected-path tombstones for the deleted FI dynamic-refusal
    # inventory. Historical diffs must still select the Finland source shard;
    # these mappings do not restore either artifact or its policy.
    "scripts/inventory_selected_family_refuse_freeze.py": ("finland_sources",),
    # A2 rule-restatement inventory is a read-only projection over the existing
    # FINDING_REGISTRY owner; keep its focused tests in the discipline shard.
    "scripts/inventory_rule_restatements.py": ("core_discipline_gates",),
    # Observation-only FI E2 source-mutant runner and its saved campaign are
    # owned by the same semantic-matrix shard as the witness contract.
    "scripts/fi_semantic_mutation_runner.py": ("core_surface_semantic",),
    "scripts/fi_apply_sibling_mutation_runner.py": ("core_tree_apply",),
    "scripts/fi_receipt_coverage_mutation_runner.py": ("core_tree_apply",),
    "scripts/fi_apply_guard_mutation_runner.py": ("finland_replay_rules",),
    "scripts/fi_precedence_mutation_runner.py": ("core_replay_timeline",),
    "tests/data/frozen_residue_sensor_baseline.json": ("core_discipline_gates",),
    "tests/data/frozen_residue_sensor_frontier.json": ("core_discipline_gates",),
    # Pre-change parity golden for the request-free source-expression
    # denominator; its consumer test rides the parser shard.
    "tests/data/fi_source_expression_denominator_parity.json": ("finland_parse_payload",),
    "tests/data/fail_loud_ratchet_baseline.json": ("core_discipline_gates",),
    "tests/data/core_fail_loud_ratchet_baseline.json": ("core_discipline_gates",),
    "tests/data/core_private_carrier_ratchet_baseline.json": ("core_discipline_gates",),
    "tests/data/core_dict_get_guess_ratchet_baseline.json": ("core_discipline_gates",),
    "tests/data/empty_container_dict_get_ratchet_baseline.json": (
        "core_discipline_gates",
    ),
    "tests/data/dataclass_reflection_ratchet_baseline.json": (
        "core_discipline_gates",
    ),
    "tests/data/core_frontend_import_ratchet_baseline.json": ("core_discipline_gates",),
    "tests/data/selected_family_refuse_freeze_baseline.json": ("finland_sources",),
    "tests/data/typed_carrier_boundary_ratchet_baseline.json": (
        "core_discipline_gates",
    ),
    "tests/data/typed_carrier_boundary_approved_adapters.json": ("core_discipline_gates",),
    "tests/data/typed_carrier_boundary_witness_manifest.json": ("core_discipline_gates",),
    "scripts/inventory_deprecated_callsites.py": ("core_ir_contracts",),
    "scripts/capture_gold.py": ("tools_runtime_io", "finland_replay_compile"),
    "tests/data/fi_retired_surface_parser_golden.json": ("finland_parse_payload",),
    "tests/fixtures/fi_retired_surface_parser.py": ("finland_parse_payload",),
    "tests/fixtures/fi_curated_cases.py": (
        "finland_parse_payload", "finland_sources", "core_surface_semantic",
    ),
    "tests/data/core_reflection_ratchet_baseline.json": (
        "core_discipline_gates",
    ),
    "tests/data/lawvm_python_exception_register.json": ("core_discipline_gates",),
    "tests/test_lawvm_python_exception_register.py": ("core_discipline_gates",),
    "tests/data/lawvm_python_rule_index.json": ("core_discipline_gates",),
    "tests/test_lawvm_python_rule_index.py": ("core_discipline_gates",),
    "scripts/generate_lawvm_python_rule_index.py": ("core_discipline_gates",),
    "tests/test_lawvm_python_standard_adoption_dry_run.py": ("core_discipline_gates",),
    "examples/lawvm_python_standard_adoption/conformance.toml": ("core_discipline_gates",),
    "examples/lawvm_python_standard_adoption/toy_package/__init__.py": (
        "core_discipline_gates",
    ),
    "notes/LAWVM_PYTHON_REFERENCE_PROFILE.md": ("core_discipline_gates",),
    "notes/LAWVM_PYTHON_CONFORMANCE.md": ("core_discipline_gates",),
    "notes/LAWVM_PYTHON_RATIONALE.md": ("core_discipline_gates",),
    "notes/LAWVM_PYTHON_VERIFICATION_EXTENSION.md": ("core_discipline_gates",),
    "tests/data/object_setattr_discipline_baseline.json": ("core_discipline_gates",),
    "tests/test_object_setattr_discipline.py": ("core_discipline_gates",),
    "scripts/inventory_object_setattr.py": ("core_discipline_gates",),
    "scripts/inventory_match_args_discipline.py": ("core_discipline_gates",),
    "tests/data/match_args_discipline_baseline.json": ("core_discipline_gates",),
    "tests/test_match_args_discipline_ratchet.py": ("core_discipline_gates",),
    "scripts/inventory_mapping_key_semantics.py": ("core_discipline_gates",),
    "tests/data/isinstance_int_unguarded_baseline.json": ("core_discipline_gates",),
    "tests/test_isinstance_int_unguarded_ratchet.py": ("core_discipline_gates",),
    "scripts/inventory_numeric_conversion.py": ("core_discipline_gates",),
    "tests/data/numeric_conversion_untyped_coerce_baseline.json": (
        "core_discipline_gates",
    ),
    "tests/test_numeric_conversion_curtain_ratchet.py": ("core_discipline_gates",),
    "scripts/inventory_semantic_decorator_caches.py": ("core_discipline_gates",),
    "tests/test_semantic_decorator_caches_ratchet.py": ("core_discipline_gates",),
    "scripts/inventory_manual_semantic_caches.py": ("core_discipline_gates",),
    "tests/test_manual_semantic_caches_ratchet.py": ("core_discipline_gates",),
    "scripts/inventory_context_manager_suppress_cleanup.py": ("core_discipline_gates",),
    "tests/data/context_manager_suppress_cleanup_baseline.json": (
        "core_discipline_gates",
    ),
    "tests/test_context_manager_suppress_cleanup_ratchet.py": ("core_discipline_gates",),
    "scripts/inventory_descriptor_property_inertness.py": ("core_discipline_gates",),
    "tests/data/descriptor_property_inertness_baseline.json": ("core_discipline_gates",),
    "tests/test_descriptor_property_inertness_ratchet.py": ("core_discipline_gates",),
    "scripts/inventory_class_pattern_profile.py": ("core_discipline_gates",),
    "tests/data/class_pattern_profile_baseline.json": ("core_discipline_gates",),
    "tests/test_class_pattern_profile_ratchet.py": ("core_discipline_gates",),
    "scripts/inventory_semantic_custom_new.py": ("core_discipline_gates",),
    "tests/data/semantic_custom_new_baseline.json": ("core_discipline_gates",),
    "tests/test_semantic_custom_new_ratchet.py": ("core_discipline_gates",),
    "scripts/inventory_module_getattr_lazy_exports.py": ("core_discipline_gates",),
    "tests/data/module_getattr_lazy_export_baseline.json": ("core_discipline_gates",),
    "tests/test_module_getattr_lazy_export_ratchet.py": ("core_discipline_gates",),
    "scripts/inventory_mutation_during_iteration.py": ("core_discipline_gates",),
    "tests/test_mutation_during_iteration_ratchet.py": ("core_discipline_gates",),
    "scripts/inventory_singledispatch_dispatch.py": ("core_discipline_gates",),
    "tests/test_singledispatch_dispatch_ratchet.py": ("core_discipline_gates",),
    "scripts/inventory_copy_deepcopy_ownership.py": ("core_discipline_gates",),
    "tests/data/copy_deepcopy_ownership_baseline.json": ("core_discipline_gates",),
    "tests/test_copy_deepcopy_ownership_ratchet.py": ("core_discipline_gates",),
    "scripts/inventory_carrier_lifecycle_hooks.py": ("core_discipline_gates",),
    "tests/data/carrier_lifecycle_hooks_baseline.json": ("core_discipline_gates",),
    "tests/test_carrier_lifecycle_hooks_ratchet.py": ("core_discipline_gates",),
    "scripts/inventory_auto_insert_mappings.py": ("core_discipline_gates",),
    "tests/test_auto_insert_mappings_ratchet.py": ("core_discipline_gates",),
    "tests/data/auto_insert_mappings_baseline.json": ("core_discipline_gates",),
    "scripts/inventory_typeguard_predicates.py": ("core_discipline_gates",),
    "tests/data/typeguard_predicate_baseline.json": ("core_discipline_gates",),
    "tests/test_typeguard_predicate_ratchet.py": ("core_discipline_gates",),
    "scripts/inventory_runtime_annotation_consumers.py": ("core_discipline_gates",),
    "tests/data/runtime_annotation_curtain_baseline.json": ("core_discipline_gates",),
    "tests/test_runtime_annotation_curtain_ratchet.py": ("core_discipline_gates",),
    "tests/data/python_profile_assignment_baseline.json": ("core_discipline_gates",),
    "tests/data/semantic_ambient_effects_baseline.json": ("substrate",),
    "tests/test_python_profile_assignment_ratchet.py": ("core_discipline_gates",),
    "tests/test_core_ambient_effects_ratchet.py": ("substrate",),
    "tests/data/icontract_curtain_baseline.json": ("core_discipline_gates",),
    "tests/test_icontract_curtain_ratchet.py": ("core_discipline_gates",),
    "scripts/inventory_python_profile_assignment.py": ("core_discipline_gates",),
    "scripts/inventory_semantic_ambient_effects.py": ("substrate",),
    "scripts/inventory_icontract_usage.py": ("core_discipline_gates",),
    "tests/data/semantic_exc_lazy_async_baseline.json": ("core_discipline_gates",),
    "tests/test_core_exc_lazy_async_ratchet.py": ("core_discipline_gates",),
    "scripts/inventory_semantic_exc_lazy_async.py": ("core_discipline_gates",),
    "scripts/inventory_third_party_object_protocols.py": ("core_discipline_gates",),
    "tests/data/third_party_object_protocols_baseline.json": (
        "core_discipline_gates",
    ),
    "tests/test_third_party_object_protocols_ratchet.py": ("core_discipline_gates",),
    "scripts/inventory_exception_doctrine.py": ("core_discipline_gates",),
    "scripts/inventory_structural_pattern_matching.py": ("core_discipline_gates",),
    "scripts/inventory_frozen_carrier_successors.py": ("core_discipline_gates",),
    "tests/test_frozen_carrier_replace_successor.py": ("core_discipline_gates",),
    "tests/test_residual_hygiene_gates.py": ("core_discipline_gates",),
    "tests/data/golden_semantic_state_root_pins.json": ("core_discipline_gates",),
    "tests/test_successor_producer_no_generic_patch.py": ("core_discipline_gates",),
    "tests/test_successor_residual_no_generic_patch.py": ("core_discipline_gates",),
    "scripts/inventory_producer_closed_constructors.py": ("producer_closed_owners",),
    "tests/test_producer_closed_constructor_owner_gate.py": ("producer_closed_owners",),
    "tests/data/producer_closed_constructor_owners.json": ("producer_closed_owners",),
    "src/lawvm/core/cnf_checker.py": ("producer_closed_owners",),
    "src/lawvm/core/policy_bundle_check/__init__.py": ("evidence_claims",),
    "src/lawvm/core/evidence_policy.py": ("evidence_claims",),
    "src/lawvm/core/stage_reuse_admission.py": ("core_compile_projection",),
    "tests/data/frozen_carrier_replace_safe_register.json": ("core_discipline_gates",),
    "tests/data/frozen_carrier_shape_debt_bank.json": ("core_discipline_gates",),
    "scripts/inventory_python_capability_gates.py": ("core_discipline_gates",),
    "scripts/inventory_ast_bindings.py": ("core_discipline_gates",),
    "scripts/inventory_semantic_effect_audit.py": ("core_discipline_gates",),
    "scripts/semantic_effect_subprocess_runner.py": ("core_discipline_gates",),
    "tests/data/python_capability_gates_baseline.json": ("core_discipline_gates",),
    "tests/test_python_capability_gates_ratchet.py": ("core_discipline_gates",),
    "tests/test_inventory_ast_bindings.py": ("core_discipline_gates",),
    "tests/test_semantic_effect_audit_harness.py": ("core_discipline_gates",),
    "tests/test_semantic_effect_audit_perturbations.py": ("core_discipline_gates",),
    "scripts/python_optimize_semantic_smoke.py": ("core_discipline_gates",),
    "tests/test_python_optimize_semantic_smoke.py": ("core_discipline_gates",),
    "tests/test_lawvm_python_contract_1.py": ("core_discipline_gates",),
    "scripts/lawvm_python_contract_report.py": ("core_discipline_gates",),
    # Ladder step 3 core discipline ratchets — explicit affected-path ownership so
    # edits to the gate or its baseline cannot map to misc.
    "tests/test_core_reflection_ratchet.py": ("core_discipline_gates",),
    "tests/test_core_private_carrier_ratchet.py": ("core_discipline_gates",),
    "tests/test_core_dict_get_guess_ratchet.py": ("core_discipline_gates",),
    "tests/test_empty_container_dict_get_ratchet.py": ("core_discipline_gates",),
    "tests/test_dataclass_reflection_ratchet.py": ("core_discipline_gates",),
    "tests/test_core_eval_pickle_ratchet.py": ("core_discipline_gates",),
    "tests/test_core_frontend_import_ratchet.py": ("core_discipline_gates",),
    "tests/test_core_typing_budget_ratchet.py": ("core_discipline_gates",),
    "tests/test_is_partition_always_called.py": ("core_discipline_gates",),
    "tests/data/core_typing_budget_ratchet_baseline.json": ("core_discipline_gates",),
    "tests/test_core_dataclass_kw_only_ratchet.py": ("core_discipline_gates",),
    "tests/data/core_dataclass_kw_only_ratchet_baseline.json": ("core_discipline_gates",),
    "tests/data/core_dataclass_frozen_slots_debt_baseline.json": ("core_discipline_gates",),
    "tests/test_assert_never_exhaustiveness_ratchet.py": ("core_discipline_gates",),
    "tests/data/assert_never_exhaustiveness_ratchet_baseline.json": ("core_discipline_gates",),
    "tests/test_quoted_annotation_policy_ratchet.py": ("core_discipline_gates",),
    "tests/data/quoted_annotation_debt_baseline.json": ("core_discipline_gates",),
    "tests/test_sys_path_mutation_ratchet.py": ("core_discipline_gates",),
    "tests/data/sys_path_mutation_ratchet_baseline.json": ("core_discipline_gates",),
    "tests/test_open_encoding_ratchet.py": ("core_discipline_gates",),
    "tests/data/open_encoding_ratchet_baseline.json": ("core_discipline_gates",),
    "tests/test_layer_import_graph_ratchet.py": ("core_discipline_gates",),
    "tests/data/layer_import_graph_ratchet_baseline.json": ("core_discipline_gates",),
    "tests/test_half_quoted_union_ratchet.py": ("core_discipline_gates",),
    "tests/test_inventory_deep_ownership.py": ("core_discipline_gates",),
    "tests/test_deep_ownership_ratchet.py": ("core_discipline_gates",),
    "scripts/inventory_replace_call_sites.py": ("core_discipline_gates",),
    "tests/test_replace_call_site_curtain.py": ("core_discipline_gates",),
    "tests/data/replace_call_site_transitional_bank.json": ("core_discipline_gates",),
    "scripts/inventory_replace_register_axes.py": ("core_discipline_gates",),
    "tests/test_replace_register_axes.py": ("core_discipline_gates",),
    "tests/data/frozen_carrier_successor_policy_register.json": (
        "core_discipline_gates",
    ),
    "scripts/inventory_generic_semantic_patch.py": ("core_discipline_gates",),
    "tests/test_generic_semantic_patch_ratchet.py": ("core_discipline_gates",),
    "tests/test_py121_buffer_alias_admission.py": ("core_discipline_gates",),
    "tests/data/deep_ownership_baseline.json": ("core_discipline_gates",),
    "tests/test_population_multiplicity_census.py": ("core_discipline_gates",),
    "tests/test_population_multiplicity_ratchet.py": ("core_discipline_gates",),
    "tests/test_population_first_last_subscript_ratchet.py": ("core_discipline_gates",),
    "tests/test_population_admission.py": ("core_discipline_gates",),
    "tests/data/population_first_last_subscript_baseline.json": ("core_discipline_gates",),
    "tests/test_injected_clock_determinism.py": ("substrate",),
    "tests/test_fi_manual_claims_native.py": ("substrate",),
    "tests/test_fi_manual_claims_slice3.py": ("substrate",),
    "tests/test_fi_xml_manual_frontier_claims.py": ("substrate",),
    "tests/test_fi_validate_claims_cli.py": ("substrate",),
    "tests/test_fi_propose_claims_cli.py": ("substrate",),
    "scripts/inventory_deep_ownership.py": ("core_discipline_gates",),
    "scripts/population_multiplicity_census.py": ("core_discipline_gates",),
    "src/lawvm/core/utc_clock.py": ("substrate",),
    "src/lawvm/tools/boundary_clock.py": ("substrate",),
    "src/lawvm/tools/drift.py": ("substrate",),
    "src/lawvm/tools/cmd_validate_claims.py": ("substrate",),
    "src/lawvm/tools/cmd_propose_claims.py": ("substrate",),
    "src/lawvm/tools/cmd_claim.py": ("substrate",),
    "src/lawvm/tools/audit_trail.py": ("substrate",),
    "src/lawvm/tools/fi_pipeline_gold_batch.py": ("substrate",),
    "tests/test_fi_pipeline_gold_batch.py": ("substrate",),
    "src/lawvm/core/manual_claims/native.py": ("substrate",),
    "src/lawvm/core/manual_claims/composer.py": ("substrate",),
    "src/lawvm/core/semantic_stream_store.py": ("substrate",),
    "src/lawvm/core/authority_verifier.py": ("evidence_claims",),
    "src/lawvm/core/public_claim_surface.py": ("evidence_claims",),
    "src/lawvm/core/public_schema_ratification.py": ("evidence_claims",),
    "src/lawvm/core/assessment_bundle.py": ("evidence_claims", "finland_sources"),
    "src/lawvm/finland/assessment_bundle_wire.py": ("evidence_claims", "finland_sources"),
    "src/lawvm/core/projection_loss/__init__.py": ("evidence_claims",),
    "src/lawvm/core/projection_loss/receipt.py": ("evidence_claims",),
    "src/lawvm/core/projection_loss/reason_projection.py": ("evidence_claims",),
    "src/lawvm/core/exact_node_replace_check/__init__.py": ("core_compile_projection",),
    "src/lawvm/core/exact_node_replace_check/carriers.py": ("core_compile_projection",),
    "src/lawvm/core/exact_node_replace_check/check.py": ("core_compile_projection",),
    "tests/fixtures/legal_state_commit_model/__init__.py": ("substrate",),
    "tests/fixtures/legal_state_commit_model/account.py": ("substrate",),
    "tests/fixtures/legal_state_commit_model/carriers.py": ("substrate",),
    "tests/fixtures/legal_state_commit_model/store.py": ("substrate",),
    "tests/fixtures/legal_state_commit_model/README.md": ("substrate",),
    "src/lawvm/core/claim_tcb/__init__.py": ("producer_closed_owners",),
    "src/lawvm/core/claim_tcb/manifest.py": ("producer_closed_owners",),
    "tests/test_claim_tcb_manifest.py": ("producer_closed_owners",),
    "src/lawvm/core/operation_account_checker.py": (
        "properties",
        "producer_closed_owners",
    ),
    "src/lawvm/core/determinism_matrix.py": ("core_compile_projection",),
    "tests/test_determinism_matrix.py": ("core_compile_projection",),
    "tests/test_stage_reuse_admission.py": ("core_compile_projection",),
    "src/lawvm/core/distribution_manifest.py": ("tools_audit_release",),
    "src/lawvm/core/required_semantic_gates.py": ("tools_audit_release",),
    "src/lawvm/tools/release_gates.py": ("tools_audit_release",),
    "docs/distribution_manifest.json": ("tools_audit_release",),
    "docs/security-privacy.md": ("tools_audit_release",),
    "notes/SEMANTIC_RELEASE_HYGIENE.md": ("tools_audit_release",),
    "src/lawvm/core/assumption_register.py": ("evidence_core", "substrate"),
    "src/lawvm/core/frontier_work_item.py": ("evidence_core",),
    "src/lawvm/core/frontier_obligation_cycles.py": ("evidence_core",),
    "src/lawvm/core/pipeline_capture.py": ("core_compile_projection",),
    "src/lawvm/core/proof_surfaces.py": ("core_compile_projection",),
    # Retained affected-path tombstone for the deleted proof_surface_graph
    # observation facade. Historical diffs must still select the compile/
    # projection shard that owned its dedicated test; this mapping does not
    # restore the module or schema lawvm.proof_surface_graph.v0.
    "src/lawvm/core/proof_surface_graph.py": ("core_compile_projection",),
    "tests/test_proof_surface_graph.py": ("core_compile_projection",),
    "src/lawvm/tools/export_fi_refs.py": ("substrate",),
    "src/lawvm/substrate/dataclass_mapping.py": ("core_discipline_gates",),
    "notes/QUOTED_ANNOTATION_PEP649_POLICY.md": ("core_discipline_gates",),
    "tests/data/vocab02_bare_confidence_baseline.json": (
        "core_discipline_gates",
    ),
    "tests/data/fi_semantic_mutation_run_v1.json": ("core_surface_semantic",),
    "tests/data/fi_apply_sibling_mutation_run_v1.json": ("core_tree_apply",),
    "tests/data/fi_receipt_coverage_mutation_run_v1.json": ("core_tree_apply",),
    "tests/data/fi_precedence_mutation_run_v1.json": ("core_replay_timeline",),
    "tests/data/timeline_projection_regression_current.json": (
        "core_replay_timeline",
    ),
    # The broad UK baseline is a UK replay diagnostic producer and its D10
    # classification audit is exercised by the shared Finland guard-liveness
    # consumer test. Keep both direct owners in the affected closure so a
    # JSON/report-waist change cannot bypass either production lane.
    "scripts/uk_broad_baseline.py": ("finland_replay_rules", "uk"),
    # The UK LegalAddress inventory is a static audit owner for the
    # constructor/ordinal ratchet; route edits through the production UK shard
    # so the catalog cannot be changed without exercising its consumers.
    "scripts/inventory_uk_legal_addresses.py": ("uk",),
    "notes/UK_LEGAL_ADDRESS_INVENTORY.json": ("uk",),
    # The manual-claim carrier inventory is the typed authority-boundary
    # ratchet; route edits through the UK shard so catalog changes exercise the
    # production claim store consumers.
    "scripts/inventory_uk_manual_claim_carriers.py": ("uk",),
    "notes/UK_MANUAL_CLAIM_CARRIER_INVENTORY.json": ("uk",),
    # The source-first causal baseline is a typed UK evidence producer; route
    # edits through the UK shard so its production review seam remains live.
    "scripts/uk_source_first_causal_baseline.py": ("uk",),
    "src/lawvm/tools/uk_causal_baseline.py": ("uk",),
    # The legacy manual effects fetcher writes the same UK source surface as
    # the archive-backed acquisition path; route its production changes through
    # the UK shard instead of leaving ``--affected`` unable to classify them.
    "scripts/uk_fetch_effects.py": ("uk",),
    # UK oracle/effective-effect review scripts are read-only projection
    # producers exercised by their explicit UK review tests.
    "scripts/uk_applied_effect_current_review.py": ("uk",),
    "scripts/uk_effective_oracle_review.py": ("uk",),
    "scripts/uk_oracle_extra_review.py": ("uk",),
    # The remaining UK acquisition/replay command wrappers consume the same
    # jurisdiction support surface and need the bounded UK shard as well.
    "scripts/uk_fetch_affecting_acts.py": ("uk",),
    "scripts/uk_inspect_metadata_effects.py": ("uk",),
    "scripts/uk_replay_statute.py": ("uk",),
    "scripts/uk_statute_audit.py": ("uk",),
    # The discoverable US bench wrapper is a thin entry point over the federal
    # frontend; route it to that shard rather than treating it as unowned
    # generic tooling.
    "scripts/us_bench.py": ("us_federal",),
    "scripts/test_shard.py": ("tools_audit_release",),
    "scripts/eu_replay_smoke_check.py": ("eu",),
    "scripts/import_poland_eli.py": ("poland",),
    "scripts/acquire_poland_source_stack.py": ("poland",),
    "scripts/census_poland_sources.py": ("poland",),
    "scripts/census_poland_amendments.py": ("poland",),
    "scripts/audit_poland_relations.py": ("poland",),
    "scripts/audit_poland_amendment_completeness.py": ("poland",),
    "scripts/plan_poland_history_closure.py": ("poland",),
    "scripts/execute_poland_history_closure.py": ("poland",),
    "scripts/execute_poland_checkpoint_acquisition.py": ("poland",),
    "scripts/audit_poland_checkpoint_preamble.py": ("poland",),
    "scripts/build_poland_checkpoint_index.py": ("poland",),
    "scripts/attach_poland_checkpoint.py": ("poland",),
    "scripts/rebuild_poland_source_account.py": ("poland",),
    "scripts/census_poland_eu_relations.py": ("poland",),
    "scripts/benchmark_poland_replay.py": ("poland",),
    "scripts/acquire_poland_official_pdfs.py": ("poland",),
    "scripts/classify_poland_farchive.py": ("poland",),
    "scripts/repack_poland_farchive.py": ("poland",),
    "scripts/test_shard.sh": ("tools_audit_release",),
    # The Korean full-run launcher is an acquisition entry point; changes to
    # its safety gates must exercise the hermetic lane-accounting tests.
    "scripts/launch_korea_acquisitions.sh": ("korea_sources",),
    "scripts/launch_korea_observed_index.sh": ("korea_sources",),
    "scripts/launch_korea_source_bench.sh": ("korea_sources",),
    "scripts/launch_korea_replay_bench.sh": ("korea_sources",),
    "scripts/launch_korea_public_acquisitions.sh": ("korea_sources",),
    "scripts/launch_korea_mirror.sh": ("korea_sources",),
    "scripts/release_hygiene.sh": ("tools_audit_release",),
    # Document-invariant audit entry points are projection/source accounting
    # owners; keep them on the same bounded shard as their typed tests.
    "scripts/audit_fi_document_invariants.py": ("core_compile_projection",),
    # The viewer manifest is a re-derivable projection surface, not legal state.
    "viewer/statute-timeline-manifest.json": ("api", "core_compile_projection"),
    "viewer/statute-timeline-sample-work-list.json": ("api",),
    "viewer/statute-timeline-family-segment-work-list.json": ("api",),
    "viewer/statute-timeline-fi-sample-and-family-work-list.json": ("api",),
    # The statute timeline viewer consumes the read-only export catalog and
    # transition-graph projection; keep its JS/i18n/CSS/docs/smoke lane on the
    # same bounded API shard so a viewer change cannot bypass its contract.
    "viewer/statute-timeline.js": ("api",),
    "viewer/statute-timeline.i18n.js": ("api",),
    "viewer/statute-timeline.css": ("api",),
    "viewer/statute-timeline.html": ("api",),
    "viewer/finding-catalog.js": ("api", "core_ir_contracts"),
    "viewer/README.md": ("api",),
    "viewer/test/viewer_smoke.py": ("api",),
    "viewer/test/api_catalog_pin_node.test.js": ("api",),
    "viewer/test/fold_memo_node.test.js": ("api",),
    "viewer/test/session_content_node.test.js": ("api",),
    "viewer/test/session_content_smoke.py": ("api",),
    "viewer/test/structural_hash_fixtures.json": ("api",),
    "viewer/test/viewer_node_harness.cjs": ("api",),

    "src/lawvm/tools/viewer_finding_catalog.py": ("api", "core_ir_contracts"),
    "scripts/generate_viewer_finding_catalog.py": ("api", "core_ir_contracts"),
    "tests/test_viewer_finding_catalog.py": ("api", "core_ir_contracts"),
}
TOOL_SOURCE_SHARD_GROUPS: dict[tuple[str, ...], tuple[str, ...]] = {
    ("starter",): (
        "src/lawvm/tools/switzerland.py",
        "src/lawvm/tools/switzerland_census.py",
    ),
    ("poland",): (
        "src/lawvm/tools/pl_source_census.py",
        "src/lawvm/tools/pl_amendment_census.py",
        "src/lawvm/tools/pl_checkpoint_census.py",
        "src/lawvm/tools/pl_relation_audit.py",
        "src/lawvm/tools/pl_checkpoint_compare.py",
        "src/lawvm/tools/pl_self_consistency.py",
    ),
    # Finnish source-document invariant audit owns the projection test seam;
    # keep the tool on the same bounded compile/projection shard.
    ("core_compile_projection",): (
        "src/lawvm/tools/fi_document_invariant_audit.py",
    ),
    # The viewer finding catalog is a re-derivable projection producer; keep
    # its source module with the API and core contract tests that consume it.
    ("api", "core_ir_contracts"): (
        "src/lawvm/tools/viewer_finding_catalog.py",
    ),
    # GB6 timeline adjudication rows are a read-only projection of the
    # timeline fixture and belong with the timeline evidence owner.
    ("core_replay_timeline",): (
        "src/lawvm/tools/fi_timeline_adjudication_dossiers.py",
    ),
    # IAE-02's bounded comparator consumes the certificate-bundle stage-account
    # artifact and remains on the same evidence-only replay-products support
    # surface as its guard-liveness tests.
    ("finland_replay_products_support",): (
        "src/lawvm/tools/stage_account_compare.py",
    ),
    # P0 FI pilot DRAFT scope manifest tool — a thin read-only printer over the
    # finland/core builder; exercised by the finland_sources shard's
    # test_fi_draft_scope_manifest.py.
    ("finland_sources",): (
        "src/lawvm/tools/fi_draft_scope_manifest.py",
    ),
    ("estonia", "tools_cli_debug"): (
        "src/lawvm/tools/ee_anchor_manifest.py",
        "src/lawvm/tools/ee_bench.py",
        "src/lawvm/tools/ee_blame.py",
        "src/lawvm/tools/ee_chain_quality.py",
        "src/lawvm/tools/ee_consolidation_candidates.py",
        "src/lawvm/tools/ee_corpus.py",
        "src/lawvm/tools/ee_diagnostic_replay.py",
        "src/lawvm/tools/ee_explain.py",
        "src/lawvm/tools/ee_frontier.py",
        "src/lawvm/tools/ee_inspect_source.py",
        "src/lawvm/tools/ee_pair_status.py",
        "src/lawvm/tools/ee_replay.py",
        "src/lawvm/tools/ee_reporting.py",
        "src/lawvm/tools/ee_residual_inventory.py",
        "src/lawvm/tools/ee_residual_proposal.py",
        "src/lawvm/tools/ee_self_consistency.py",
    ),
    ("eu", "tools_cli_debug"): (
        "src/lawvm/tools/eu_anchor_manifest.py",
        "src/lawvm/tools/eu_reference_report.py",
        "src/lawvm/tools/eu_replay.py",
        "src/lawvm/tools/eu_reul.py",
    ),
    ("evidence", "tools_cli_debug"): (
        "src/lawvm/tools/_evidence_helpers.py",
        "src/lawvm/tools/evidence.py",
        "src/lawvm/tools/evidence_claim_algebra.py",
        "src/lawvm/tools/evidence_claims.py",
        "src/lawvm/tools/evidence_context.py",
        "src/lawvm/tools/evidence_render.py",
        "src/lawvm/tools/evidence_section_rules.py",
        "src/lawvm/tools/evidence_statute_rules.py",
        "src/lawvm/tools/strict_report.py",
    ),
    ("finland", "tools_cli_debug"): (
        "src/lawvm/tools/fi_adjudication_audit.py",
        "src/lawvm/tools/fi_anchor_manifest.py",
        "src/lawvm/tools/fi_aux_pit_probe.py",
        "src/lawvm/tools/fi_invariant_audit.py",
        "src/lawvm/tools/fi_parse_explain.py",
        "src/lawvm/tools/fi_parse_view.py",
        "src/lawvm/tools/fi_periodic_table.py",
        "src/lawvm/tools/fi_proposal_bundle.py",
        "src/lawvm/tools/fi_scan_stratum.py",
        "src/lawvm/tools/fi_parallel_witness.py",
        "src/lawvm/tools/fi_proposal_history.py",
        "src/lawvm/tools/fi_proposal_show.py",
        "src/lawvm/tools/fi_proposals_competing.py",
        "src/lawvm/tools/fi_proposals_query.py",
        "src/lawvm/tools/fi_refs_view.py",
        # T4a LS-05 scope-confidence totality-gap census (read-only; drives FI
        # replay via compile_fi_facade to collect the emitted finding, then a
        # pure deterministic grouping). Test is hermetic in tools_cli_debug.
        "src/lawvm/tools/fi_scope_confidence_gap_census.py",
        # FI-C0 creation-witness census is a read-only projection over the
        # existing occurrence sink; its focused tests drive a real replay and
        # must remain in the Finland tools shard.
        "src/lawvm/tools/fi_creation_witness_census.py",
        "src/lawvm/tools/fi_source_label_audit.py",
        "src/lawvm/tools/fi_timeline_robust_sweep.py",
        "src/lawvm/tools/finland_rulebook.py",
        "src/lawvm/tools/sync_fi_proposals.py",
    ),
    # FI/SV semantic-event tally is a read-only projection of the typed
    # comparison account; its contract test belongs to the producer-owned
    # Finland replay/products evidence shard.
    ("finland_replay_products_core",): (
        "src/lawvm/tools/fi_sv_event_tally.py",
    ),
    # RC2 private A6 evidence-bundle preflight is exercised by the ordinary
    # operation-account refusal/closure tests on the replay-rules shard.
    ("finland_replay_rules",): (
        "src/lawvm/tools/a6_private_bundle_preflight.py",
    ),
    ("finland", "tools_runtime_io"): (
        "src/lawvm/tools/branch_demo.py",
        "src/lawvm/tools/build_index_db.py",
        "src/lawvm/tools/certificate_bundle.py",
        "src/lawvm/tools/corpus_io.py",
        "src/lawvm/tools/export_fi_actors.py",
        "src/lawvm/tools/fi_he_branch.py",
        "src/lawvm/tools/fi_parse_attachments.py",
        "src/lawvm/tools/fi_parse_compare.py",
        "src/lawvm/tools/fi_parse_corpus.py",
        "src/lawvm/tools/fi_calibration.py",
        "src/lawvm/tools/fi_sweep.py",
        # Vision transcription-error calibration harness (fi-vision-read-calibration):
        # reading-order GT extraction + validation, render/aspect geometry (band/
        # single-line crops, pad-to-square, word-gap reflow-stack, overlap tiles), the
        # content-addressed read cache, the config-grid runner, and the multi-read
        # consensus + agreement-predicts-correctness measurement (stub reader, hermetic
        # — the live GPU sweep is operator-invoked, not CI).
        "src/lawvm/tools/fi_vision_read_calibration.py",
        # PDF→IR EXACTNESS eval harnesses (siblings of fi_parse_compare/corpus):
        # amendment-IR + HE proposed-effect IR compare/corpus drivers, the HE
        # payload-divergence adjudicator, the phase-3 appendix-structure tool, and
        # the Level-1 producer-usefulness A/B.
        "src/lawvm/tools/fi_amendment_ir_compare.py",
        "src/lawvm/tools/fi_amendment_ir_corpus.py",
        "src/lawvm/tools/fi_he_ir_compare.py",
        "src/lawvm/tools/fi_he_ir_corpus.py",
        # Hidden accepted-unit audit harness (report-only Clopper-Pearson error bar
        # plus blind review population over the accepted HE payload/independent population).
        "src/lawvm/tools/accepted_unit_audit.py",
        "src/lawvm/tools/fi_he_accepted_audit.py",
        # Integration-M1 producer CLI: emit an HE PDF↔XML op-disposition AssessmentBundle
        # (thin over lawvm.finland.he_disposition_adapter.assess_he_operations).
        "src/lawvm/tools/fi_he_assessment_bundle.py",
        # equivalence-census (#37) universal HE op-equivalence disposition census: iterate the frozen
        # pre-declared slice manifest (lawvm.finland.he_op_equivalence_slice), assess EVERY HE, aggregate
        # the full census, re-prove every reliance-grade REFERENCE_EXACT cell.
        "src/lawvm/tools/fi_he_op_census.py",
        # RX blind-audit packet generator: render the 44 frozen reliance-grade RX HE op-cells to
        # poppler pixels (renderer independent of the pdfium reading path) and emit blind review
        # packets / private candidate-op envelopes / sealed opaque<->claim unit map for
        
        "src/lawvm/tools/fi_he_rx_audit_packet.py",
        # equivalence-census (#48) universal STATUTE IR-equivalence disposition census: iterate the frozen
        # statute slice manifest (lawvm.finland.statute_ir_equivalence_slice), assess EVERY statute's sections
        # over the INDEPENDENT PDF↔XML lane, aggregate the full census, re-prove every RX cell.
        "src/lawvm/tools/fi_statute_ir_census.py",
        # Phase 0 FI↔SV parallel authentic-expression SOURCE census (offline, read-only):
        # enumerate every (work, language) source cell, measure original/PIT/attachment/corrigenda
        # pairing + a sampled neutral structural-topology alignment. Source-plane measurement only.
        "src/lawvm/tools/fi_parallel_source_census.py",
        # Phase 2-precursor BL-STRUCT-01 address-universe alignment account (offline, read-only):
        # per-work fin/swe address-universe verdicts after a Finnish/Swedish label normalizer +
        # the global partition check. Source-plane measurement only; no replay authority.
        "src/lawvm/tools/fi_parallel_address_align.py",
        # PIT-pair alignment census (offline, read-only): shared consolidated version pairs,
        # per-work all-exact aggregation + date-consolidation skew. Source-plane measurement only.
        "src/lawvm/tools/fi_parallel_pit_align.py",
        # Amendment-chain binding census (offline, read-only): amendment-act detection + per-amender
        # SV availability and payload-alignment verdicts. Source-plane measurement only.
        "src/lawvm/tools/fi_parallel_amendment_chain.py",
        # Rail A observed PIT state inventory (offline, read-only): per-(work, language, version)
        # source-hashed versioned_observed states + version classification. Source-plane only.
        "src/lawvm/tools/fi_parallel_observed_pits.py",
        # D4 source-occurrence collision classifier (offline, read-only): version-stacked PIT
        # collisions classified by raw disambiguator; unclassified blocks a clean claim.
        "src/lawvm/tools/fi_parallel_collision_classify.py",
        # QA3 Tranche 4 snapshot-to-event resolver (offline, read-only): consecutive SV PIT
        # snapshot deltas bound to legislative-event candidates with an honest binding_basis
        # (delta_only / candidate_pairing / compiled_event_proof).
        "src/lawvm/tools/fi_parallel_snapshot_events.py",
        # QA3 Tranche 5 P4-0 fixture selection (offline, read-only): Gold/Silver/Rejected grade
        # ladder with the no-intervening-target-effect account + payload-binding equality.
        "src/lawvm/tools/fi_parallel_p4_select.py",
        # QA3 Tranche 6 P4 single-REPLACE vertical (offline, read-only): A3 comparison vector
        # over the Silver fixture via the core tree-op seam (replace_at_required).
        "src/lawvm/tools/fi_parallel_p4_replay.py",
        # QA3 A6 technical census (offline, read-only): FI-only PIT tags + FI-only amenders.
        "src/lawvm/tools/fi_parallel_fi_only.py",
        # SV generation-target census (offline, read-only): universe buckets +
        # per-work generation targets with amendment chains and SV payload availability.
        "src/lawvm/tools/fi_parallel_sv_generation.py",
        # #51 SPECIAL opendata full-text statute PDF ACQUISITION tool (network I/O, firewalled from
        # replay): enumerate the sd XML universe, draw a seed-frozen sample, fetch each statute's
        # opendata PDF into a DEDICATED farchive under the exact census locators (+ copied reference
        # XML), types outcomes (acquired / pdf_unavailable / fetch_error). Grows the statute census.
        "src/lawvm/tools/fi_statute_pdf_acquire.py",
        # #55 historical SCANNED statute acquisition (digi.kansalliskirjasto.fi → dedicated
        # fi_statute_historical.farchive; network-firewalled, resumable, typed-outcome census).
        "src/lawvm/tools/fi_statute_historical_acquire.py",
        # HE op-equivalence DECLARED spec + masking measurement (P3.2): the content-
        # addressed HEOpEquivalenceSpec descriptor and the nearest-wrong material-mutant
        # battery that MEASURES the shared-parser equivalence's false-accept rate.
        "src/lawvm/tools/fi_he_op_equivalence_spec.py",
        "src/lawvm/tools/fi_he_equivalence_masking.py",
        "src/lawvm/tools/fi_he_payload_adjudicate.py",
        "src/lawvm/tools/fi_appendix_structure.py",
        # False-graduation canary (test_fi_verification_canary.py): drives the real
        # op-equivalence / vision-reconcile / MinerU-verify gates on seeded known errors.
        "src/lawvm/tools/fi_verification_canary.py",
        "src/lawvm/tools/fi_producer_compare.py",
        # Phase-3 vision witness layer (siblings of fi_appendix_structure): the
        # holistic sanity SCREEN (garble-scan + gestalt predicate, recall-critical,
        # never graduates) and the false-graduation validation harness/canary.
        "src/lawvm/tools/fi_appendix_vision_screen.py",
        "src/lawvm/tools/fi_appendix_vision_eval.py",
        "src/lawvm/tools/export_fi_he_branch_ops.py",
        "src/lawvm/tools/export_fi_he_corpus.py",
        "src/lawvm/tools/export_fi_inline_citations.py",
        "src/lawvm/tools/export_fi_interlinks.py",
        "src/lawvm/tools/export_fi_pools.py",
        "src/lawvm/tools/export_fi_preparatory_refs.py",
        "src/lawvm/tools/export_fi_refs.py",
        "src/lawvm/tools/export_fi_sections_text.py",
        "src/lawvm/tools/export_markdown_git.py",
        "src/lawvm/tools/export_parquet.py",
        "src/lawvm/tools/export_persistence.py",
        "src/lawvm/tools/export_transition_graph.py",
        "src/lawvm/tools/import_zip.py",
        "src/lawvm/tools/projection_freshness.py",
        "src/lawvm/tools/sync_finlex_latest.py",
        "src/lawvm/tools/tier2_state.py",
    ),
    ("new_zealand", "tools_cli_debug"): (
        "src/lawvm/tools/nz_anchor_manifest.py",
        "src/lawvm/tools/nz_bench.py",
        "src/lawvm/tools/nz_self_consistency.py",
    ),
    ("norway", "tools_cli_debug"): (
        "src/lawvm/tools/no_anchor_manifest.py",
        "src/lawvm/tools/no_bench.py",
        "src/lawvm/tools/no_blockers.py",
        "src/lawvm/tools/no_commencement_backfill.py",
        "src/lawvm/tools/no_commencement_candidates.py",
        "src/lawvm/tools/no_commencement_evidence_plan.py",
        "src/lawvm/tools/no_commencement_phrases.py",
        "src/lawvm/tools/no_commencement_report.py",
        "src/lawvm/tools/no_commencement_validate.py",
        "src/lawvm/tools/no_coverage.py",
        "src/lawvm/tools/no_debug.py",
        "src/lawvm/tools/no_divergence.py",
        "src/lawvm/tools/no_frontier.py",
        "src/lawvm/tools/no_impact.py",
        "src/lawvm/tools/no_index.py",
        "src/lawvm/tools/no_ingest.py",
        "src/lawvm/tools/no_inventory.py",
        "src/lawvm/tools/no_law.py",
        "src/lawvm/tools/no_missing_base.py",
        "src/lawvm/tools/no_op_trace.py",
        "src/lawvm/tools/no_progress.py",
        "src/lawvm/tools/no_replay.py",
        "src/lawvm/tools/no_source.py",
        "src/lawvm/tools/no_source_excerpt.py",
        "src/lawvm/tools/no_statsrad.py",
        "src/lawvm/tools/no_verify.py",
        "src/lawvm/tools/no_verify_partition.py",
        "src/lawvm/tools/no_verify_scan.py",
        "src/lawvm/tools/no_verify_workqueue.py",
        "src/lawvm/tools/no_workqueue.py",
    ),
    ("sweden", "tools_cli_debug"): (
        "src/lawvm/tools/se_anchor_manifest.py",
        "src/lawvm/tools/se_bench.py",
        "src/lawvm/tools/sweden.py",
    ),
    ("tools_ctsf_gate",): (
        "src/lawvm/tools/ctsf_gate.py",
        "src/lawvm/tools/ctsf_gate_corpus.py",
        "src/lawvm/tools/op_diff.py",
    ),
    ("tools_audit_blame",): ("src/lawvm/tools/blame.py",),
    ("tools_audit_release",): (
        "src/lawvm/tools/audit.py",
        "src/lawvm/tools/audit_channels.py",
        "src/lawvm/tools/audit_trail.py",
        "src/lawvm/tools/corpus_frontend_sweep.py",
        "src/lawvm/tools/release_gates.py",
        "src/lawvm/tools/failures.py",
        "src/lawvm/tools/freshness.py",
        "src/lawvm/tools/invariant_harvest.py",
        "src/lawvm/tools/recall_audit.py",
        "src/lawvm/tools/step_attribution.py",
        "src/lawvm/tools/structural_grep.py",
    ),
    ("tools_audit_restructure",): ("src/lawvm/tools/structural_review.py",),
    ("tools_bench_inventory",): (
        "src/lawvm/tools/bench.py",
        "src/lawvm/tools/bench_curate.py",
        "src/lawvm/tools/bench_diagnostic_tiers.py",
        "src/lawvm/tools/bench_hydrate.py",
        "src/lawvm/tools/bench_regression_guard.py",
        "src/lawvm/tools/bench_report.py",
        "src/lawvm/tools/bench_residual_gate.py",
        "src/lawvm/tools/bench_triage.py",
        "src/lawvm/tools/parse_bench.py",
        "src/lawvm/tools/refs_bench.py",
        "src/lawvm/tools/seeded_fault_study.py",
        # E3 FI pipeline-capture batch account; observation-only production
        # path, kept beside the existing bench inventory tools.
        "src/lawvm/tools/fi_pipeline_gold_batch.py",
    ),
    ("tools_runtime_io",): (
        "src/lawvm/tools/_parallel_corpus.py",
        "src/lawvm/tools/_worker_pool.py",
        "src/lawvm/tools/corpus_sweep.py",
        "src/lawvm/tools/export_viewer_corpus.py",
        "src/lawvm/tools/parallel_lint.py",
        "src/lawvm/tools/export_statute_family.py",
        "src/lawvm/tools/export_regime_history.py",
        "src/lawvm/tools/rebuild_indexes.py",
    ),
    # These typed UK comparison/account producers are exercised by the UK
    # structural/accounting shard directly; keep their affected closure
    # bounded to that owner rather than selecting the unrelated CLI catalog
    # shard (which contains broad cross-jurisdiction catalog tests).
    ("uk",): (
        "src/lawvm/tools/uk_accepted_subset_audit.py",
        "src/lawvm/tools/uk_structural_comparison_v2.py",
        "src/lawvm/tools/uk_divergence_account.py",
        "src/lawvm/tools/uk_causal_baseline.py",
        "src/lawvm/tools/uk_coordinate_manifest.py",
        "src/lawvm/tools/uk_operation_account_residual_portfolio.py",
    ),
    ("uk", "tools_cli_debug"): (
        "src/lawvm/tools/uk_acquire.py",
        "src/lawvm/tools/uk_anchor_manifest.py",
        "src/lawvm/tools/uk_bench.py",
        "src/lawvm/tools/uk_branch_demo.py",
        "src/lawvm/tools/uk_branch_import.py",
        "src/lawvm/tools/uk_candidates.py",
        "src/lawvm/tools/uk_claim_templates.py",
        "src/lawvm/tools/uk_corpus.py",
        "src/lawvm/tools/uk_cross_statute_graph.py",
        "src/lawvm/tools/uk_effect.py",
        "src/lawvm/tools/uk_effects.py",
        "src/lawvm/tools/uk_eids.py",
        "src/lawvm/tools/uk_live_targets.py",
        "src/lawvm/tools/uk_manual_frontier.py",
        "src/lawvm/tools/uk_misses.py",
        "src/lawvm/tools/uk_oracle_check.py",
        "src/lawvm/tools/uk_replay.py",
        "src/lawvm/tools/uk_replay_regime.py",
        "src/lawvm/tools/uk_self_consistency.py",
        "src/lawvm/tools/uk_semantic_claims.py",
        "src/lawvm/tools/uk_structural_review.py",
    ),
    ("us_federal",): (
        "src/lawvm/tools/spec_ledger_us_catalog.py",
    ),
    ("us_federal", "tools_cli_debug"): (
        "src/lawvm/tools/us_anchor_manifest.py",
        "src/lawvm/tools/us_classification.py",
        "src/lawvm/tools/us_self_consistency.py",
    ),
}
_GENERAL_TOOL_SOURCE_PATHS = (
    "src/lawvm/tools/__init__.py",
    "src/lawvm/tools/_cli_duckdb.py",
    "src/lawvm/tools/_cli_output.py",
    "src/lawvm/tools/_compile_report_record.py",
    "src/lawvm/tools/_section_debug.py",
    "src/lawvm/tools/actors_query.py",
    "src/lawvm/tools/all_pit_driver.py",
    "src/lawvm/tools/bilingual.py",
    "src/lawvm/tools/bill_analysis.py",
    "src/lawvm/tools/bill_counterfactual_effects.py",
    "src/lawvm/tools/bisect.py",
    "src/lawvm/tools/bisect_section.py",
    "src/lawvm/tools/bisect_support.py",
    "src/lawvm/tools/bitemporal_refs.py",
    "src/lawvm/tools/boundary_clock.py",
    "src/lawvm/tools/build.py",
    "src/lawvm/tools/build_statute_name_registry.py",
    "src/lawvm/tools/capture.py",
    "src/lawvm/tools/capture_models.py",
    "src/lawvm/tools/census.py",
    "src/lawvm/tools/cite.py",
    "src/lawvm/tools/classify.py",
    "src/lawvm/tools/classify_result.py",
    "src/lawvm/tools/cli.py",
    "src/lawvm/tools/cmd_claim.py",
    "src/lawvm/tools/cmd_follow_refs.py",
    "src/lawvm/tools/cmd_migrate_manual_claims.py",
    "src/lawvm/tools/cmd_pit_diff.py",
    "src/lawvm/tools/cmd_pit_timeline.py",
    "src/lawvm/tools/cmd_propose_claims.py",
    "src/lawvm/tools/cmd_recipes.py",
    "src/lawvm/tools/cmd_telos.py",
    "src/lawvm/tools/cmd_topic.py",
    "src/lawvm/tools/cmd_validate_claims.py",
    "src/lawvm/tools/consistency.py",
    "src/lawvm/tools/corpus_surface_graph.py",
    "src/lawvm/tools/corrigendum.py",
    "src/lawvm/tools/coverage.py",
    "src/lawvm/tools/coverage_totality_report.py",
    "src/lawvm/tools/cross_reference_integrity_report.py",
    "src/lawvm/tools/dangling_references.py",
    "src/lawvm/tools/dangling_temporal_cause.py",
    "src/lawvm/tools/delegate.py",
    "src/lawvm/tools/destructive_repair_ledger.py",
    "src/lawvm/tools/diagnose_phase.py",
    "src/lawvm/tools/diff.py",
    "src/lawvm/tools/disagreement.py",
    "src/lawvm/tools/divergence_core.py",
    "src/lawvm/tools/divergence_heuristics.py",
    "src/lawvm/tools/drift.py",
    "src/lawvm/tools/dump.py",
    "src/lawvm/tools/editorial_hygiene.py",
    "src/lawvm/tools/explain.py",
    "src/lawvm/tools/export.py",
    "src/lawvm/tools/faults.py",
    "src/lawvm/tools/frontier.py",
    "src/lawvm/tools/gold.py",
    "src/lawvm/tools/graph_query.py",
    "src/lawvm/tools/hyperlinks.py",
    "src/lawvm/tools/inline_citations_query.py",
    "src/lawvm/tools/inspect_amendment.py",
    "src/lawvm/tools/invariant_bisect.py",
    "src/lawvm/tools/lower_audit.py",
    "src/lawvm/tools/open_law.py",
    "src/lawvm/tools/ops.py",
    "src/lawvm/tools/oracle_check.py",
    "src/lawvm/tools/oracle_classify.py",
    "src/lawvm/tools/oracle_context.py",
    "src/lawvm/tools/oracle_defect_confirmation.py",
    "src/lawvm/tools/oracle_defect_confirmation_cli.py",
    "src/lawvm/tools/oracle_text.py",
    "src/lawvm/tools/parse_characterize.py",
    "src/lawvm/tools/parse_johto.py",
    "src/lawvm/tools/peg_audit.py",
    "src/lawvm/tools/peg_rules.py",
    "src/lawvm/tools/phase_witness.py",
    "src/lawvm/tools/pit_projection.py",
    "src/lawvm/tools/pools_query.py",
    "src/lawvm/tools/preparatory_refs_query.py",
    "src/lawvm/tools/product_debug.py",
    "src/lawvm/tools/profile.py",
    "src/lawvm/tools/provenance.py",
    "src/lawvm/tools/provision_state.py",
    "src/lawvm/tools/query.py",
    "src/lawvm/tools/read_provision.py",
    "src/lawvm/tools/reconcile.py",
    "src/lawvm/tools/reconcile_sweep.py",
    "src/lawvm/tools/reference_integrity_demo_report.py",
    "src/lawvm/tools/refs_query.py",
    "src/lawvm/tools/replay_all.py",
    "src/lawvm/tools/replay_debug.py",
    "src/lawvm/tools/replay_inspect.py",
    "src/lawvm/tools/replay_mode_arg.py",
    "src/lawvm/tools/replay_payloads.py",
    "src/lawvm/tools/replay_plan.py",
    "src/lawvm/tools/report_models.py",
    "src/lawvm/tools/report_query.py",
    "src/lawvm/tools/residual_ledger.py",
    "src/lawvm/tools/scaffold.py",
    "src/lawvm/tools/section_keys.py",
    "src/lawvm/tools/self_consistency.py",
    "src/lawvm/tools/show.py",
    "src/lawvm/tools/simulate.py",
    "src/lawvm/tools/snapshot_debug.py",
    "src/lawvm/tools/solver_slot_assignment.py",
    "src/lawvm/tools/source_dump.py",
    "src/lawvm/tools/spec_authority.py",
    "src/lawvm/tools/spec_ledger.py",
    "src/lawvm/tools/spec_ledger_discovery.py",
    "src/lawvm/tools/spec_ledger_ee_catalog.py",
    "src/lawvm/tools/spec_ledger_eu_catalog.py",
    "src/lawvm/tools/spec_ledger_fi_catalog_meta.py",
    "src/lawvm/tools/spec_ledger_fi_catalog_supplement.py",
    "src/lawvm/tools/spec_ledger_glue.py",
    "src/lawvm/tools/spec_ledger_no_catalog.py",
    "src/lawvm/tools/spec_ledger_nz_catalog.py",
    "src/lawvm/tools/spec_ledger_report.py",
    "src/lawvm/tools/spec_ledger_se_catalog.py",
    "src/lawvm/tools/spec_ledger_uk_catalog.py",
    "src/lawvm/tools/spec_ledger_uk_catalog_meta.py",
    "src/lawvm/tools/spec_ledger_uk_catalog_supplement.py",
    "src/lawvm/tools/sql_query.py",
    "src/lawvm/tools/surface_graph.py",
    "src/lawvm/tools/surface_lints.py",
    "src/lawvm/tools/temporal_holdout.py",
    "src/lawvm/tools/timeline.py",
    "src/lawvm/tools/timeline_integrity.py",
    "src/lawvm/tools/trace_section.py",
    "src/lawvm/tools/transition_graph_interlinks.py",
    "src/lawvm/tools/transition_graph_jurisdictions.py",
    "src/lawvm/tools/transition_graph_overlays.py",
    "src/lawvm/tools/transition_graph_profile.py",
    "src/lawvm/tools/verify.py",
    "src/lawvm/tools/verify_chain.py",
    "src/lawvm/tools/verify_consistency.py",
    "src/lawvm/tools/version_drift.py",
)
TOOL_SOURCE_SHARD_PATHS: dict[str, tuple[str, ...]] = {
    path: shards
    for shards, paths in {
        **TOOL_SOURCE_SHARD_GROUPS,
        ("tools_cli_debug",): _GENERAL_TOOL_SOURCE_PATHS,
    }.items()
    for path in paths
}
TOOLING_BLOCKED_PREFIXES = (
    "scripts/",
    "src/lawvm/tools/",
)
SOURCE_SHARD_PATHS: dict[str, tuple[str, ...]] = {
    # Frozen durable-failure and resource-budget behavior remains test evidence.
    # Route only its exact fixture files to the evidence owner.
    "tests/fixtures/durable_failure_resource_models/__init__.py": ("evidence_claims",),
    "tests/fixtures/durable_failure_resource_models/durable_op_failure/__init__.py": ("evidence_claims",),
    "tests/fixtures/durable_failure_resource_models/durable_op_failure/protocol.py": ("evidence_claims",),
    "tests/fixtures/durable_failure_resource_models/durable_op_failure/stage_durable_write.py": ("evidence_claims",),
    "tests/fixtures/durable_failure_resource_models/resource_budget/__init__.py": ("evidence_claims",),
    "tests/fixtures/durable_failure_resource_models/resource_budget/protocol.py": ("evidence_claims",),
    "tests/fixtures/durable_failure_resource_models/README.md": ("evidence_claims",),
    "tests/fixtures/durable_failure_resource_models/golden_expectations.json": ("evidence_claims",),
    # Directory selectors are accepted as well as individual Poland files so
    # the bounded gate can be invoked with the natural package path.
    "src/lawvm/poland": ("poland",),
    "tests/fixtures/poland": ("poland",),
    # This shared projection carrier is imported by every frontend and by the
    # core/evidence/tooling consumers that serialize adjudication.  Keep its
    # affected closure explicit: without this exact mapping a change to the
    # module is rejected as unknown and cannot receive a bounded CI gate.
    "src/lawvm/replay_adjudication.py": ("frontends", "modules"),
    "src/lawvm/provision_state.py": ("frontends", "modules"),
    "src/lawvm/provision_state_response.py": ("frontends", "modules"),
    "src/lawvm/timeline_integrity.py": ("frontends", "modules"),
    "src/lawvm/spec_ledger_report.py": ("frontends", "modules"),
    # Shared archive/corpus path validation is consumed by every frontend and
    # module shard; keep its affected closure explicit for the bounded gate.
    "src/lawvm/corpus_store.py": ("frontends", "modules"),
    # Console-script entry wrapper; the real CLI is reached through it.
    "src/lawvm/runtime_frame_reserve.py": ("tools_audit_release",),
    # Helper modules imported wholesale by test_promotion_chain_integrity.py.
    # They intentionally do not use the test_ prefix, so affected selection
    # needs an explicit owner instead of silently treating them as unknown.
    "tests/promotion_chain_carrier_cases_core.py": ("core_discipline_gates",),
    "tests/promotion_chain_carrier_cases_negative.py": ("core_discipline_gates",),
    # Historical wire/root fixtures are consumed by the first-link carrier tests.
    "tests/data/promotion_candidate_claim_v1.json": ("core_discipline_gates",),
    "tests/data/promotion_materiality_v1_roots.json": ("core_discipline_gates",),
    "tests/fixtures/public_reliance_model/__init__.py": ("substrate",),
    "tests/fixtures/public_reliance_model/assumption_expiry.py": ("substrate",),
    "tests/fixtures/public_reliance_model/certificate.py": ("substrate",),
    "tests/fixtures/public_reliance_model/queries.py": ("substrate",),
    # The banked independent checker models are exercised both by the direct
    # substrate trace tests and by the real certificate-bundle artifact tests.
    "src/lawvm/substrate/__init__.py": ("substrate", "tools_runtime_io"),
    "src/lawvm/substrate/certificate_checker.py": ("substrate", "tools_runtime_io"),
    "src/lawvm/substrate/trace_checker.py": ("substrate", "tools_runtime_io"),
    "tests/fixtures/certificate_checker_model/__init__.py": (
        "substrate",
        "tools_runtime_io",
    ),
    "tests/fixtures/certificate_checker_model/README.md": (
        "substrate",
        "tools_runtime_io",
    ),
    "tests/fixtures/certificate_checker_model/certificate_checker.py": (
        "substrate",
        "tools_runtime_io",
    ),
    "tests/fixtures/certificate_checker_model/trace_checker.py": (
        "substrate",
        "tools_runtime_io",
    ),
    # The dossier and successor tests consume this frozen evidence package;
    # route only its exact package files and README to both direct owners.
    "tests/fixtures/result_containment_model/__init__.py": (
        "core_compile_projection",
        "core_discipline_gates",
    ),
    "tests/fixtures/result_containment_model/result_containment.py": (
        "core_compile_projection",
        "core_discipline_gates",
    ),
    "tests/fixtures/result_containment_model/README.md": (
        "core_compile_projection",
        "core_discipline_gates",
    ),
    # #21 golden AssessmentBundle fixture (consumed by test_he_assessment_bundle_golden.py).
    "tests/fixtures/he_assessment_bundle_golden.json": ("finland_sources",),
    "tests/data/ctsf_gate_residual_baseline.json": ("tools_ctsf_gate",),
    "tests/data/ctsf_gate_ee_residual_baseline.json": ("tools_ctsf_gate",),
    "tests/data/ctsf_gate_eu_residual_baseline.json": ("tools_ctsf_gate",),
    "tests/data/ctsf_gate_no_residual_baseline.json": ("tools_ctsf_gate",),
    "tests/data/ctsf_gate_nz_residual_baseline.json": ("tools_ctsf_gate",),
    "tests/data/ctsf_gate_se_residual_baseline.json": ("tools_ctsf_gate",),
    "tests/data/ctsf_gate_uk_residual_baseline.json": ("tools_ctsf_gate",),
    "tests/data/ctsf_gate_us_residual_baseline.json": ("tools_ctsf_gate",),
    # T4a LS-05 scope-gap census golden (consumed by test_fi_scope_gap_census.py).
    "tests/data/fi_scope_gap_census_golden.json": ("tools_cli_debug",),
    # The producer-map golden is the second committed input consumed by the
    # same hermetic census test; keep it on that exact bounded shard as well.
    "tests/data/fi_scope_confidence_producer_map_golden.json": ("tools_cli_debug",),
    # Approach A population-disposition census excerpts (consumed by
    # test_fi_unassigned_sparse_emission.py on finland_sources).
    "tests/data/fi_population_disposition_census_excerpt.json": ("finland_sources",),
    "tests/data/fi_population_disposition_census_2025_827_excerpt.json": (
        "finland_sources",
    ),
    "tests/data/module_roles_baseline.json": ("core_ir_contracts",),
    "tests/data/naming_hygiene_ratchet_baseline.json": ("core_ir_contracts",),
    "tests/data/test_epistemic_manifest_v1.json": ("core_discipline_gates", "core_ir_contracts"),
    "tests/data/fi_semantic_mutation_matrix_v1.json": ("core_surface_semantic",),
    "tests/data/fi_f1_whole_section_mutation_matrix_v1.json": ("core_surface_semantic",),
    "tests/data/fi_apply_guard_envelopes_v2.json": ("finland_replay_rules",),
    "tests/data/fi_apply_guard_mutation_run_v1.json": ("finland_replay_rules",),
    # FI↔SV bench-corpus curation is a source census input and a bench input;
    # keep both bounded owners explicit when the generator changes.
    "scripts/curate_sv_bench_corpus.py": (
        "finland_sources",
        "tools_bench_inventory",
    ),
    "tests/data/replay_coverage_snapshot.json": ("core_ir_contracts",),
    "tests/data/regex_ratchet_baseline.json": ("core_ir_contracts",),
    # The Finland evidence-policy registry is read by both the evidence-kernel
    # tests and the manual-frontier/source-claim replay tests.
    "data/fi/v1/evidence_policy/lawvm.fi.v1.evidence_policy.v0.json": (
        "evidence_claims",
        "finland_replay_rules",
    ),
    "src/lawvm/core/ctsf_gate.py": ("tools_ctsf_gate",),
    "src/lawvm/core/certificate_hashing.py": ("tools_ctsf_gate", "core_discipline_gates"),
    "src/lawvm/tools/ctsf_gate.py": ("tools_ctsf_gate",),
    "src/lawvm/tools/ctsf_gate_corpus.py": ("tools_ctsf_gate",),
    # XP-06 parity is read-mostly audit/report code. It is not on the replay
    # execution path, so edits need the parity shard, not every frontend shard.
    "src/lawvm/core/cross_jurisdiction_parity.py": ("core_tree_apply",),
}
# ``tests/conftest.py`` wraps every test run (frame-stack reservation hook).
GLOBAL_CHANGE_PATHS = frozenset({"pyproject.toml", "uv.lock", "tests/conftest.py"})
DOCUMENTATION_PREFIXES = (
    "docs/",
    "notes/",
    "jurisdictions/us/spec/",
    "jurisdictions/switzerland/spec/",
)
# Process-isolated subprojects (own pyproject + heavy deps main CI never
# installs; e.g. subprojects/nemotron_parse). Their tests run in their own
# env (`uv run --project subprojects/<name> pytest`), so a change there has
# no bounded MAIN-repo shard impact. The main-side wire contract is pinned by
# main tests (e.g. test_fi_nemotron_client.py), which map via their own paths.
ISOLATED_SUBPROJECT_PREFIXES = ("subprojects/",)
TOP_LEVEL_DOCUMENTATION_PATHS = frozenset({
    "AGENTS.md",
    "CHANGELOG.md",
    "LICENSE",
    "README.md",
    "jurisdictions/README.md",
    "jurisdictions/eu/README.md",
    "jurisdictions/uk/README.md",
    "jurisdictions/us/README.md",
    "jurisdictions/uk/openapi/README.md",
    "RELEASE_V0_1.md",
    "ROADMAP.md",
    "ROADMAP_V0_1.md",
    "ROADMAP_V1_0.md",
})

ALL_SHARDS = ("all",)

# Root-level test files whose shard owner is fixed despite broader glob overlap
# (e.g. ``test_semantic_*.py`` in ``core_surface_semantic``).
TEST_SHARD_OWNER_OVERRIDES: dict[str, str] = {
    "test_semantic_effect_audit_harness.py": "core_discipline_gates",
    "test_semantic_effect_audit_perturbations.py": "core_discipline_gates",
    "test_semantic_decorator_caches_ratchet.py": "core_discipline_gates",
    "test_semantic_custom_new_ratchet.py": "core_discipline_gates",
    "test_manual_semantic_caches_ratchet.py": "core_discipline_gates",
    "test_python_optimize_semantic_smoke.py": "core_discipline_gates",
    # Selected FI occupancy is a replay-product consumer contract, kept on
    # the existing producer-owned products shard.
    "test_fi_selected_occupancy.py": "finland_replay_products_core",
}


def _all_test_files() -> list[str]:
    flat = sorted(path.name for path in TEST_DIR.glob("test_*.py"))
    # Also include tests nested one level deep under named subdirectories
    # (e.g. tests/substrate/test_*.py).  These are returned as
    # "<subdir>/test_name.py" so that SHARD_PATTERNS can reference them with
    # the subdir prefix and run_shard resolves them via TEST_DIR / filename.
    sub: list[str] = []
    for subdir in sorted(TEST_DIR.iterdir()):
        if subdir.is_dir() and not subdir.name.startswith(".") and not subdir.name.startswith("_"):
            sub.extend(
                f"{subdir.name}/{path.name}"
                for path in sorted(subdir.glob("test_*.py"))
            )
    return flat + sub


def _matches(patterns: tuple[str, ...], filename: str) -> bool:
    return any(fnmatch.fnmatchcase(filename, pattern) for pattern in patterns)


def explicit_matches(filename: str) -> list[str]:
    override = TEST_SHARD_OWNER_OVERRIDES.get(filename)
    if override is not None:
        return [override]
    return [
        shard
        for shard, patterns in SHARD_PATTERNS.items()
        if _matches(patterns, filename)
    ]


class TestCollectionManifestError(ValueError):
    """Raised when a collection manifest is malformed or cannot be built."""


def _strict_mapping(
    value: object,
    *,
    label: str,
    required: frozenset[str],
    allowed: frozenset[str],
) -> dict[str, object]:
    if type(value) is not dict:
        raise TestCollectionManifestError(f"{label} must be a JSON object")
    mapping = cast(dict[object, object], value)
    keys = set(mapping)
    if not all(type(key) is str for key in keys):
        raise TestCollectionManifestError(f"{label} keys must be strings")
    text_keys = cast(set[str], keys)
    missing = sorted(required - text_keys)
    unknown = sorted(text_keys - allowed)
    if missing or unknown:
        detail: list[str] = []
        if missing:
            detail.append("missing=" + ",".join(missing))
        if unknown:
            detail.append("unknown=" + ",".join(unknown))
        raise TestCollectionManifestError(f"{label} fields: " + "; ".join(detail))
    return cast(dict[str, object], mapping)


def _text_tuple(value: object, *, label: str) -> tuple[str, ...]:
    if type(value) is not list or not all(type(item) is str for item in value):
        raise TestCollectionManifestError(f"{label} must be a list of strings")
    return tuple(cast(list[str], value))


def _pytest_mark_name(node: ast.AST) -> str | None:
    if not isinstance(node, ast.Attribute) or not isinstance(node.value, ast.Attribute):
        return None
    parent = node.value
    if parent.attr != "mark" or not isinstance(parent.value, ast.Name):
        return None
    return node.attr if parent.value.id == "pytest" else None


def _static_test_metadata(source: bytes, *, path: Path) -> tuple[tuple[str, ...], int, int]:
    try:
        tree = ast.parse(source.decode("utf-8"), filename=str(path))
    except (UnicodeDecodeError, SyntaxError) as exc:
        raise TestCollectionManifestError(
            f"TEST_COLLECTION_MANIFEST.PARSE_FAILURE: {path}: {exc}"
        ) from exc
    markers = {
        name
        for node in ast.walk(tree)
        if (name := _pytest_mark_name(node)) is not None
    }
    parametrized_cases = sum(
        1
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and _pytest_mark_name(node.func) == "parametrize"
    )
    assertions = sum(1 for node in ast.walk(tree) if isinstance(node, ast.Assert))
    return tuple(sorted(markers)), assertions, parametrized_cases


def _collection_size_class(*, byte_count: int, assertion_count: int) -> str:
    if byte_count >= 1_000_000 or assertion_count >= 2_000:
        return "large"
    if byte_count >= 256_000 or assertion_count >= 500:
        return "medium"
    return "small"


@dataclass(frozen=True, slots=True)
class TestCollectionFile:
    """One content-addressed, scheduling-only test-file manifest row."""

    path: str
    content_sha256: str
    size_bytes: int
    owner_shards: tuple[str, ...]
    markers: tuple[str, ...]
    resource_needs: tuple[str, ...]
    assertion_count: int
    parametrized_case_count: int
    collection_size_class: str
    execution_size_class: str
    excluded_reason: str | None

    def __post_init__(self) -> None:
        if not self.path.startswith("tests/") or self.path.endswith("/"):
            raise TestCollectionManifestError(
                f"TEST_COLLECTION_MANIFEST.PATH: invalid test path {self.path!r}"
            )
        if (
            type(self.content_sha256) is not str
            or len(self.content_sha256) != 64
            or any(char not in "0123456789abcdef" for char in self.content_sha256)
        ):
            raise TestCollectionManifestError(
                f"TEST_COLLECTION_MANIFEST.DIGEST: invalid digest for {self.path!r}"
            )
        for name, value in (
            ("size_bytes", self.size_bytes),
            ("assertion_count", self.assertion_count),
            ("parametrized_case_count", self.parametrized_case_count),
        ):
            if type(value) is not int or value < 0:
                raise TestCollectionManifestError(
                    f"TEST_COLLECTION_MANIFEST.{name.upper()}: invalid {self.path!r}"
                )
        for name, value in (
            ("owner_shards", self.owner_shards),
            ("markers", self.markers),
            ("resource_needs", self.resource_needs),
        ):
            if type(value) is not tuple or not all(type(item) is str for item in value):
                raise TestCollectionManifestError(
                    f"TEST_COLLECTION_MANIFEST.{name.upper()}: invalid {self.path!r}"
                )
            if tuple(sorted(set(value))) != value:
                raise TestCollectionManifestError(
                    f"TEST_COLLECTION_MANIFEST.{name.upper()}: values must be sorted and unique"
                )
        if self.collection_size_class not in {"small", "medium", "large"}:
            raise TestCollectionManifestError(
                "TEST_COLLECTION_MANIFEST.COLLECTION_CLASS: unsupported value"
            )
        if self.execution_size_class not in {"unmeasured", "small", "medium", "large"}:
            raise TestCollectionManifestError(
                "TEST_COLLECTION_MANIFEST.EXECUTION_CLASS: unsupported value"
            )
        if self.excluded_reason is not None and type(self.excluded_reason) is not str:
            raise TestCollectionManifestError(
                "TEST_COLLECTION_MANIFEST.EXCLUDED_REASON: expected string or null"
            )

    def to_wire(self) -> dict[str, object]:
        return {
            "path": self.path,
            "content_sha256": self.content_sha256,
            "size_bytes": self.size_bytes,
            "owner_shards": list(self.owner_shards),
            "markers": list(self.markers),
            "resource_needs": list(self.resource_needs),
            "assertion_count": self.assertion_count,
            "parametrized_case_count": self.parametrized_case_count,
            "collection_size_class": self.collection_size_class,
            "execution_size_class": self.execution_size_class,
            "excluded_reason": self.excluded_reason,
        }

    @classmethod
    def from_wire(cls, value: object) -> "TestCollectionFile":
        row = _strict_mapping(
            value,
            label="TestCollectionFile",
            required=frozenset(
                {
                    "path",
                    "content_sha256",
                    "size_bytes",
                    "owner_shards",
                    "markers",
                    "resource_needs",
                    "assertion_count",
                    "parametrized_case_count",
                    "collection_size_class",
                    "execution_size_class",
                    "excluded_reason",
                }
            ),
            allowed=frozenset(
                {
                    "path",
                    "content_sha256",
                    "size_bytes",
                    "owner_shards",
                    "markers",
                    "resource_needs",
                    "assertion_count",
                    "parametrized_case_count",
                    "collection_size_class",
                    "execution_size_class",
                    "excluded_reason",
                }
            ),
        )
        if type(row["path"]) is not str or type(row["content_sha256"]) is not str:
            raise TestCollectionManifestError("TestCollectionFile path/digest must be text")
        if type(row["size_bytes"]) is not int or type(row["assertion_count"]) is not int:
            raise TestCollectionManifestError("TestCollectionFile integer fields are invalid")
        if type(row["parametrized_case_count"]) is not int:
            raise TestCollectionManifestError("TestCollectionFile parametrized count is invalid")
        if type(row["collection_size_class"]) is not str or type(row["execution_size_class"]) is not str:
            raise TestCollectionManifestError("TestCollectionFile size classes must be text")
        excluded = row["excluded_reason"]
        if excluded is not None and type(excluded) is not str:
            raise TestCollectionManifestError("TestCollectionFile excluded_reason is invalid")
        return cls(
            path=row["path"],
            content_sha256=row["content_sha256"],
            size_bytes=row["size_bytes"],
            owner_shards=_text_tuple(row["owner_shards"], label="owner_shards"),
            markers=_text_tuple(row["markers"], label="markers"),
            resource_needs=_text_tuple(row["resource_needs"], label="resource_needs"),
            assertion_count=row["assertion_count"],
            parametrized_case_count=row["parametrized_case_count"],
            collection_size_class=row["collection_size_class"],
            execution_size_class=row["execution_size_class"],
            excluded_reason=excluded,
        )


@dataclass(frozen=True, slots=True)
class TestCollectionManifest:
    """Strict generated inventory used to validate shard-file selection."""

    schema: str
    generator_revision: str
    files: tuple[TestCollectionFile, ...]

    def __post_init__(self) -> None:
        if self.schema != TEST_COLLECTION_MANIFEST_SCHEMA:
            raise TestCollectionManifestError("unsupported collection-manifest schema")
        if self.generator_revision != TEST_COLLECTION_MANIFEST_GENERATOR_REVISION:
            raise TestCollectionManifestError("unsupported collection-manifest generator")
        paths = tuple(entry.path for entry in self.files)
        if tuple(sorted(set(paths))) != paths:
            raise TestCollectionManifestError(
                "TEST_COLLECTION_MANIFEST.PATHS: entries must be sorted and unique"
            )

    def to_wire(self) -> dict[str, object]:
        return {
            "schema": self.schema,
            "generator_revision": self.generator_revision,
            "files": [entry.to_wire() for entry in self.files],
        }

    def canonical_bytes(self) -> bytes:
        return (
            json.dumps(
                self.to_wire(),
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
            + b"\n"
        )

    @property
    def content_sha256(self) -> str:
        return hashlib.sha256(self.canonical_bytes()).hexdigest()

    @classmethod
    def from_wire(cls, value: object) -> "TestCollectionManifest":
        row = _strict_mapping(
            value,
            label="TestCollectionManifest",
            required=frozenset({"schema", "generator_revision", "files"}),
            allowed=frozenset({"schema", "generator_revision", "files"}),
        )
        if type(row["schema"]) is not str or type(row["generator_revision"]) is not str:
            raise TestCollectionManifestError("collection manifest schema fields must be text")
        if type(row["files"]) is not list:
            raise TestCollectionManifestError("collection manifest files must be a list")
        return cls(
            schema=row["schema"],
            generator_revision=row["generator_revision"],
            files=tuple(TestCollectionFile.from_wire(item) for item in cast(list[object], row["files"])),
        )

    def write(self, path: Path = TEST_COLLECTION_MANIFEST_PATH) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(self.canonical_bytes())


def build_test_collection_manifest() -> TestCollectionManifest:
    """Build the manifest from current files and the reviewed shard table."""

    entries: list[TestCollectionFile] = []
    for filename in sorted(_all_test_files()):
        path = TEST_DIR / filename
        source = path.read_bytes()
        markers, assertions, parametrized_cases = _static_test_metadata(source, path=path)
        excluded_reason = EXCLUDED_TESTS.get(filename)
        matches = tuple(explicit_matches(filename))
        if excluded_reason is not None:
            if matches:
                raise TestCollectionManifestError(
                    "TEST_COLLECTION_MANIFEST.EXCLUDED_FILE_ASSIGNED: "
                    f"{filename} -> {', '.join(matches)}"
                )
            owners = ()
        else:
            if len(matches) != 1:
                raise TestCollectionManifestError(
                    "TEST_COLLECTION_MANIFEST.OWNERSHIP: "
                    f"{filename} has {len(matches)} explicit shard matches"
                )
            owners = matches
        resource_needs = tuple(
            marker
            for marker in markers
            if marker in {"network", "slow"}
            or marker.startswith("needs_")
            or marker.startswith("requires_")
        )
        entries.append(
            TestCollectionFile(
                path=f"tests/{filename}",
                content_sha256=hashlib.sha256(source).hexdigest(),
                size_bytes=len(source),
                owner_shards=owners,
                markers=markers,
                resource_needs=resource_needs,
                assertion_count=assertions,
                parametrized_case_count=parametrized_cases,
                collection_size_class=_collection_size_class(
                    byte_count=len(source), assertion_count=assertions
                ),
                execution_size_class="unmeasured",
                excluded_reason=excluded_reason,
            )
        )
    return TestCollectionManifest(
        schema=TEST_COLLECTION_MANIFEST_SCHEMA,
        generator_revision=TEST_COLLECTION_MANIFEST_GENERATOR_REVISION,
        files=tuple(entries),
    )


def load_test_collection_manifest(
    path: Path = TEST_COLLECTION_MANIFEST_PATH,
) -> TestCollectionManifest:
    """Load one canonical manifest and reject malformed/non-canonical JSON."""

    try:
        raw = path.read_bytes()
        value = json.loads(raw.decode("utf-8"))
        manifest = TestCollectionManifest.from_wire(value)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, TestCollectionManifestError) as exc:
        if isinstance(exc, TestCollectionManifestError):
            raise
        raise TestCollectionManifestError(
            f"TEST_COLLECTION_MANIFEST.LOAD_FAILURE: {path}: {exc}"
        ) from exc
    if raw != manifest.canonical_bytes():
        raise TestCollectionManifestError(
            f"TEST_COLLECTION_MANIFEST.NON_CANONICAL: {path}"
        )
    return manifest


def validate_test_collection_manifest(
    path: Path = TEST_COLLECTION_MANIFEST_PATH,
) -> list[str]:
    """Return typed, human-actionable stale/missing manifest diagnostics."""

    try:
        actual = load_test_collection_manifest(path)
    except TestCollectionManifestError as exc:
        return [str(exc)]
    try:
        expected = build_test_collection_manifest()
    except TestCollectionManifestError as exc:
        return [str(exc)]
    if actual.schema != expected.schema or actual.generator_revision != expected.generator_revision:
        return ["TEST_COLLECTION_MANIFEST.SCHEMA_OR_GENERATOR_MISMATCH"]
    actual_by_path = {entry.path: entry for entry in actual.files}
    expected_by_path = {entry.path: entry for entry in expected.files}
    diagnostics: list[str] = []
    for missing in sorted(expected_by_path.keys() - actual_by_path.keys()):
        diagnostics.append(f"TEST_COLLECTION_MANIFEST.MISSING_ENTRY: {missing}")
    for extra in sorted(actual_by_path.keys() - expected_by_path.keys()):
        diagnostics.append(f"TEST_COLLECTION_MANIFEST.EXTRA_ENTRY: {extra}")
    for path_name in sorted(actual_by_path.keys() & expected_by_path.keys()):
        if actual_by_path[path_name] != expected_by_path[path_name]:
            diagnostics.append(f"TEST_COLLECTION_MANIFEST.STALE_ENTRY: {path_name}")
    return diagnostics


def shard_assignments() -> dict[str, list[str]]:
    assignments = {shard: [] for shard in SHARD_PATTERNS}
    assignments["misc"] = []
    for filename in _all_test_files():
        if filename in EXCLUDED_TESTS:
            continue
        matches = explicit_matches(filename)
        if len(matches) == 1:
            assignments[matches[0]].append(filename)
        elif len(matches) == 0:
            assignments["misc"].append(filename)
        else:
            # validate() reports this as an error; keep deterministic assignment
            # for list/debug output.
            assignments[matches[0]].append(filename)
    return {key: sorted(value) for key, value in assignments.items()}


def expand_shard_names(shards: list[str]) -> list[str]:
    """Expand named shard groups while preserving order and de-duplicating."""

    expanded: list[str] = []

    def expand_one(shard: str, ancestry: tuple[str, ...]) -> None:
        if shard == "all":
            expanded.clear()
            expanded.append("all")
            return
        members = SHARD_GROUPS.get(shard)
        if members is None:
            if shard not in expanded:
                expanded.append(shard)
            return
        if shard in ancestry:
            raise ValueError(f"Shard group cycle: {' -> '.join((*ancestry, shard))}")
        for member in members:
            if expanded == ["all"]:
                return
            expand_one(member, (*ancestry, shard))

    for shard in shards:
        expand_one(shard, ())
        if expanded == ["all"]:
            return expanded
    return expanded


def validate() -> int:
    files = set(_all_test_files())
    assigned: dict[str, list[str]] = {}
    duplicate_errors: list[str] = []
    dead_patterns: list[str] = []
    for shard, patterns in SHARD_PATTERNS.items():
        for pattern in patterns:
            if not any(fnmatch.fnmatchcase(filename, pattern) for filename in files):
                dead_patterns.append(f"{shard}: {pattern}")
    for filename in sorted(files - set(EXCLUDED_TESTS)):
        matches = explicit_matches(filename)
        if len(matches) > 1:
            duplicate_errors.append(f"{filename}: {', '.join(matches)}")
        assigned[filename] = matches or ["misc"]

    missing_exclusions = sorted(set(EXCLUDED_TESTS) - files)
    unknown_excluded = sorted(set(EXCLUDED_TESTS) & set(assigned))
    assignments = shard_assignments()
    unassigned_errors = assignments["misc"]
    if missing_exclusions:
        print("Excluded tests do not exist:", ", ".join(missing_exclusions), file=sys.stderr)
    if unknown_excluded:
        print("Excluded tests were also assigned:", ", ".join(unknown_excluded), file=sys.stderr)
    if unassigned_errors:
        print("Tests not assigned to an explicit shard:", file=sys.stderr)
        for filename in unassigned_errors:
            print(f"  {filename}", file=sys.stderr)
    if duplicate_errors:
        print("Tests matched multiple explicit shards:", file=sys.stderr)
        for item in duplicate_errors:
            print(f"  {item}", file=sys.stderr)
    if dead_patterns:
        print("Shard patterns matched no files:", file=sys.stderr)
        for item in dead_patterns:
            print(f"  {item}", file=sys.stderr)
    for shard in sorted(assignments):
        print(f"{shard}: {len(assignments[shard])}")
    for filename, reason in sorted(EXCLUDED_TESTS.items()):
        print(f"excluded: {filename} ({reason})")
    return 1 if missing_exclusions or unknown_excluded or unassigned_errors or duplicate_errors or dead_patterns else 0


def shard_timing_record(
    *,
    shard: str,
    file_count: int,
    elapsed_seconds: float,
    exit_code: int,
    run_id: str | None = None,
    disposition: WorkDisposition | None = None,
) -> dict[str, Any]:
    record: dict[str, Any] = {
        "kind": "lawvm_pytest_shard_timing",
        "shard": shard,
        "file_count": file_count,
        "elapsed_seconds": round(elapsed_seconds, 3),
        "exit_code": exit_code,
        "status": "passed" if exit_code == 0 else "failed",
    }
    if run_id:
        record["run_id"] = run_id
    if disposition is not None:
        if not isinstance(disposition, WorkDisposition):
            raise TypeError("shard timing disposition must be WorkDisposition")
        record["work_disposition"] = disposition.to_wire()
    return record


def append_shard_timing_record(path: Path, record: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, sort_keys=True) + "\n")


def load_shard_timing_records(path: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    if not path.exists():
        return records
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        stripped = line.strip()
        if not stripped:
            continue
        try:
            record = json.loads(stripped)
        except json.JSONDecodeError as exc:
            records.append({
                "kind": "lawvm_pytest_shard_timing_invalid",
                "line_number": line_number,
                "error": str(exc),
            })
            continue
        if not isinstance(record, dict):
            records.append({
                "kind": "lawvm_pytest_shard_timing_invalid",
                "line_number": line_number,
                "error": "timing record is not a JSON object",
            })
            continue
        records.append(record)
    return records


def load_work_disposition_history(
    path: Path,
    *,
    run_id: str | None = None,
) -> WorkDispositionHistory:
    """Load typed dispositions without dropping malformed timing records.

    The JSONL file is an observation boundary, not scheduling authority.  A
    missing/unknown disposition, malformed wire value, or duplicate
    ``(work_id, attempt)`` is retained as a typed rejection.  The caller may
    use accepted rows for diagnostics, but only a complete history is eligible
    for the explicit memory-cap adapter.
    """

    if run_id is not None and (type(run_id) is not str or not run_id.strip()):
        raise ValueError("run_id must be non-empty text or None")
    records = load_shard_timing_records(path)
    dispositions: list[WorkDisposition] = []
    rejections: list[TimingDispositionRejection] = []
    seen_attempts: set[tuple[str, int]] = set()
    for record_index, record in enumerate(records):
        record_run_id = record.get("run_id")
        if run_id is not None and record_run_id != run_id:
            continue
        kind = record.get("kind")
        if kind == "lawvm_pytest_shard_timing_invalid":
            rejections.append(
                TimingDispositionRejection(
                    record_index=record_index,
                    reason=str(record.get("error") or "invalid timing record"),
                )
            )
            continue
        if kind != "lawvm_pytest_shard_timing":
            rejections.append(
                TimingDispositionRejection(
                    record_index=record_index,
                    reason="unknown timing record kind",
                )
            )
            continue
        raw_disposition = record.get("work_disposition")
        if raw_disposition is None:
            rejections.append(
                TimingDispositionRejection(
                    record_index=record_index,
                    reason="timing record has no typed work_disposition",
                )
            )
            continue
        try:
            disposition = WorkDisposition.from_wire(raw_disposition)
        except (TypeError, ValueError) as exc:
            rejections.append(
                TimingDispositionRejection(
                    record_index=record_index,
                    reason=f"work_disposition:{type(exc).__name__}:{exc}",
                )
            )
            continue
        attempt_key = (disposition.work_id, disposition.attempt)
        if attempt_key in seen_attempts:
            rejections.append(
                TimingDispositionRejection(
                    record_index=record_index,
                    reason=(
                        "duplicate work disposition attempt: "
                        f"{disposition.work_id!r} attempt {disposition.attempt}"
                    ),
                )
            )
            continue
        seen_attempts.add(attempt_key)
        dispositions.append(disposition)
    return WorkDispositionHistory(
        source=str(path),
        run_id=run_id,
        dispositions=tuple(dispositions),
        rejections=tuple(rejections),
    )


def shard_timing_balance_report(
    path: Path,
    *,
    imbalance_threshold: float = 2.0,
    run_id: str | None = None,
) -> dict[str, Any]:
    """Summarize latest shard timings without changing shard membership."""

    assignments = shard_assignments()
    raw_records = load_shard_timing_records(path)
    invalid_records = [
        record for record in raw_records if record.get("kind") == "lawvm_pytest_shard_timing_invalid"
    ]
    latest_by_shard: dict[str, dict[str, Any]] = {}
    valid_record_count = 0
    for record in raw_records:
        if record.get("kind") != "lawvm_pytest_shard_timing":
            continue
        shard = record.get("shard")
        elapsed = record.get("elapsed_seconds")
        file_count = record.get("file_count")
        record_run_id = record.get("run_id")
        if not isinstance(shard, str) or not shard:
            invalid_records.append({
                "kind": "lawvm_pytest_shard_timing_invalid",
                "error": "timing record missing shard",
                "record": record,
            })
            continue
        if not isinstance(elapsed, (int, float)) or elapsed < 0:
            invalid_records.append({
                "kind": "lawvm_pytest_shard_timing_invalid",
                "error": "timing record missing non-negative elapsed_seconds",
                "record": record,
            })
            continue
        if not isinstance(file_count, int) or file_count < 0:
            invalid_records.append({
                "kind": "lawvm_pytest_shard_timing_invalid",
                "error": "timing record missing non-negative file_count",
                "record": record,
            })
            continue
        if record_run_id is not None and not isinstance(record_run_id, str):
            invalid_records.append({
                "kind": "lawvm_pytest_shard_timing_invalid",
                "error": "timing record run_id is not a string",
                "record": record,
            })
            continue
        if run_id is not None and record_run_id != run_id:
            continue
        valid_record_count += 1
        latest_by_shard[shard] = record
    latest_run_ids = sorted({
        run_id
        for record in latest_by_shard.values()
        if isinstance((run_id := record.get("run_id")), str) and run_id
    })
    shard_rows: list[dict[str, object]] = [
        {
            "shard": shard,
            "elapsed_seconds": round(float(record["elapsed_seconds"]), 3),
            "file_count": int(record["file_count"]),
            "seconds_per_file": round(
                float(record["elapsed_seconds"]) / int(record["file_count"]),
                3,
            )
            if int(record["file_count"]) > 0
            else None,
            "status": str(record.get("status") or ""),
        }
        for shard, record in sorted(latest_by_shard.items())
    ]
    def _elapsed_desc_key(row: dict[str, object]) -> tuple[float, str]:
        elapsed = row["elapsed_seconds"]
        if not isinstance(elapsed, float):
            raise TypeError("shard row elapsed_seconds must be a float")
        return (-elapsed, str(row["shard"]))

    shard_rows.sort(key=_elapsed_desc_key)
    elapsed_values = [
        value
        for row in shard_rows
        if isinstance((value := row["elapsed_seconds"]), float)
    ]
    total_elapsed = round(sum(elapsed_values), 3)
    average_elapsed = round(total_elapsed / len(elapsed_values), 3) if elapsed_values else 0.0
    max_elapsed = max(elapsed_values) if elapsed_values else 0.0
    nonzero_values = [value for value in elapsed_values if value > 0]
    min_nonzero_elapsed = min(nonzero_values) if nonzero_values else 0.0
    imbalance_ratio = round(max_elapsed / min_nonzero_elapsed, 3) if min_nonzero_elapsed else 0.0
    overweight_shards = [
        str(row["shard"])
        for row in shard_rows
        if average_elapsed > 0
        and isinstance(row["elapsed_seconds"], float)
        and row["elapsed_seconds"] >= average_elapsed * imbalance_threshold
    ]
    single_file_hotspots = [
        str(row["shard"])
        for row in shard_rows
        if row["shard"] in overweight_shards and cast(int, row["file_count"]) == 1
    ]
    single_file_hotspot_profiles = [
        {
            "shard": shard,
            "file": f"tests/{filenames[0]}" if len(filenames := assignments.get(shard, [])) == 1 else None,
            "command": (
                f"LAWVM_PYTEST_WORKERS=0 ./scripts/test_shard.sh run {shard} -- --durations=25"
            ),
        }
        for shard in single_file_hotspots
    ]
    splittable_hotspots = [
        str(row["shard"])
        for row in shard_rows
        if row["shard"] in overweight_shards and cast(int, row["file_count"]) > 1
    ]
    return {
        "kind": "lawvm_pytest_shard_balance_report",
        "source": str(path),
        "run_id_filter": run_id,
        "record_count": len(raw_records),
        "valid_record_count": valid_record_count,
        "invalid_record_count": len(invalid_records),
        "latest_shard_count": len(shard_rows),
        "latest_run_ids": latest_run_ids,
        "imbalance_threshold": imbalance_threshold,
        "total_elapsed_seconds": total_elapsed,
        "average_elapsed_seconds": average_elapsed,
        "max_elapsed_seconds": round(max_elapsed, 3),
        "min_nonzero_elapsed_seconds": round(min_nonzero_elapsed, 3),
        "imbalance_ratio": imbalance_ratio,
        "overweight_shards": overweight_shards,
        "single_file_hotspots": single_file_hotspots,
        "single_file_hotspot_profiles": single_file_hotspot_profiles,
        "splittable_hotspots": splittable_hotspots,
        "shards": shard_rows,
        "invalid_records": invalid_records,
    }


def _pytest_selector_filename(arg: str) -> str | None:
    if not arg or arg == "--" or arg.startswith("-"):
        return None
    selector_path = arg.split("::", 1)[0]
    path = Path(selector_path)
    if path.suffix != ".py":
        return None
    return path.name


def filter_filenames_by_pytest_selectors(filenames: list[str], pytest_args: list[str]) -> tuple[list[str], list[str]]:
    """Narrow shard files when explicit pytest file/node selectors are supplied."""

    selected_names = [
        filename
        for arg in pytest_args
        if (filename := _pytest_selector_filename(arg)) is not None
    ]
    if not selected_names:
        return filenames, []
    available = set(filenames)
    unknown = sorted({filename for filename in selected_names if filename not in available})
    selected = [filename for filename in filenames if filename in set(selected_names)]
    return selected, unknown


def _ensure_aggregate_memcap_scope() -> None:
    """Re-exec under one aggregate systemd cap so packed shards share MemoryMax.

    ``scripts/ci.sh`` already owns that scope.  A direct ``run-batch`` must
    not let each child open a full-cap sibling scope.
    """

    memcap = os.environ.get("LAWVM_CI_MEMCAP", "").strip() or DEFAULT_CI_AGGREGATE_MEMCAP
    if os.environ.get("LAWVM_CI_SYSTEMD_SCOPE") == memcap:
        return
    os.environ["LAWVM_CI_MEMCAP"] = memcap
    wrapped = _memcap_wrap_cmd([sys.executable, *sys.argv])
    env = os.environ.copy()
    env["LAWVM_CI_SYSTEMD_SCOPE"] = memcap
    env["LAWVM_CI_MEMCAP"] = memcap
    os.execvpe(wrapped[0], wrapped, env)


def _memcap_wrap_cmd(cmd: list[str]) -> list[str]:
    """Return cmd wrapped in a systemd memory-capped scope, or cmd unchanged.

    Controlled by LAWVM_CI_MEMCAP (e.g. ``8G``).  When the variable is unset
    the returned command is byte-identical to the input.  The canonical
    ``scripts/ci.sh`` gate places all checks and shards in one aggregate scope;
    its marker makes this per-shard helper a no-op so the aggregate cap remains
    the authority.  For a direct capped shard run, failure to create a user
    scope is a hard diagnostic rather than an uncapped fallback.
    """
    memcap = os.environ.get("LAWVM_CI_MEMCAP", "").strip()
    if not memcap:
        if os.environ.get("LAWVM_CI_SYSTEMD_SCOPE", "").strip():
            return cmd
        memcap = DEFAULT_DIRECT_SHARD_MEMCAP
    # Keep direct shard invocation within the same aggregate ceiling as the
    # canonical ``scripts/ci.sh`` entrypoint.  A direct shard is allowed to
    # choose a lower cap, but must never turn the helper into an uncapped
    # escape hatch above the 32G aggregate.
    if memcap not in _VALID_CI_MEMCAPS:
        raise RuntimeError(
            "LAWVM_CI_RESOURCE_CAP_INVALID: aggregate cap must be 1G..32G "
            f"(got {memcap})"
        )
    if os.environ.get("LAWVM_CI_SYSTEMD_SCOPE") == memcap:
        return cmd
    if not shutil.which("systemd-run"):
        raise RuntimeError(
            "LAWVM_CI_RESOURCE_SCOPE_UNAVAILABLE: systemd-run is required for "
            f"LAWVM_CI_MEMCAP={memcap}; refusing uncapped shard execution"
        )
    # Quick probe: verify a user scope can actually be created before committing
    # to the real run. This catches "no user session" (e.g. bare containers).
    probe = subprocess.run(
        ["systemd-run", "--user", "--scope", "-q", "--", "true"],
        capture_output=True,
    )
    if probe.returncode != 0:
        probe_err = probe.stderr.decode(errors="replace").strip()
        raise RuntimeError(
            "LAWVM_CI_RESOURCE_SCOPE_UNAVAILABLE: systemd user scope probe "
            f"failed for LAWVM_CI_MEMCAP={memcap} (exit {probe.returncode}: "
            f"{probe_err or '(no stderr)'}); refusing uncapped shard execution"
        )
    return [
        "systemd-run",
        "--user",
        "--scope",
        "-q",
        "-p", f"MemoryMax={memcap}",
        "-p", "MemorySwapMax=2G",
        "--",
        *cmd,
    ]


def _report_memcap_oom(shard: str, exit_code: int) -> None:
    """Print a distinct diagnostic block when the cgroup likely OOM-killed the shard."""
    memcap = os.environ.get("LAWVM_CI_MEMCAP", "").strip()
    signal_name = {143: "SIGTERM (143)", 137: "SIGKILL (137)"}.get(exit_code, str(exit_code))
    print(
        f"\n"
        f"!!! SHARD KILLED: shard={shard!r} exit={signal_name}"
        f" — likely cgroup OOM under LAWVM_CI_MEMCAP={memcap}\n"
        f"!!! To inspect:  journalctl --user | grep -i oom\n"
        f"!!! Maximum aggregate cap: export LAWVM_CI_MEMCAP=32G  (current: {memcap})\n"
        f"!!! To disable:   unset LAWVM_CI_MEMCAP\n",
        flush=True,
    )


def _pytest_workers_for_shard(shard: str) -> str:
    """Return the bounded worker setting for one shard.

    An explicit worker setting takes precedence. Below the conservative
    budget for one unprofiled shard, run pytest in-process to avoid the
    additional memory of xdist workers. Otherwise use the shard default.
    """

    override = os.environ.get("LAWVM_PYTEST_WORKERS")
    if override is not None:
        return override
    aggregate_budget = _aggregate_memory_cap_bytes()
    if aggregate_budget is not None and aggregate_budget < MISSING_SHARD_RSS_BYTES:
        return "0"
    return _SHARD_PYTEST_WORKER_DEFAULTS.get(shard, _DEFAULT_PYTEST_WORKERS)


def available_ci_cores() -> int:
    """Return the CPU budget for packing pytest workers across a batch.

    ``LAWVM_CI_AVAILABLE_CORES`` is the explicit test/override.  Otherwise
    ``os.cpu_count()`` is the host observation, failing closed to 1 when
    the platform does not report a count.
    """

    raw = os.environ.get("LAWVM_CI_AVAILABLE_CORES")
    if raw is not None:
        stripped = raw.strip()
        if not stripped.isdigit() or int(stripped) < 1:
            raise ValueError("LAWVM_CI_AVAILABLE_CORES must be a positive integer")
        return int(stripped)
    count = os.cpu_count()
    if count is None or type(count) is not int or count < 1:
        return 1
    return count


def batch_pytest_worker_cap(*, batch_size: int, available_cores: int) -> int:
    """Return the per-shard xdist cap so a batch does not oversubscribe cores."""

    if type(batch_size) is not int or batch_size < 1:
        raise ValueError("batch_size must be a positive integer")
    if type(available_cores) is not int or available_cores < 1:
        raise ValueError("available_cores must be a positive integer")
    return max(1, available_cores // batch_size)


def pytest_workers_for_batch_member(
    shard: str,
    *,
    batch_size: int,
    available_cores: int,
) -> str:
    """Cap a shard's default workers for one packed batch.

    An explicit ``LAWVM_PYTEST_WORKERS`` remains authoritative.  Serial
    ``0`` stays serial.  Otherwise the shard default is min'd with
    cores/batch_size.
    """

    if os.environ.get("LAWVM_PYTEST_WORKERS") is not None:
        return _pytest_workers_for_shard(shard)
    configured = _pytest_workers_for_shard(shard)
    if configured == "0":
        return "0"
    if not configured.isdigit() or int(configured) < 1:
        raise ValueError(
            f"shard {shard!r} worker default must be a positive integer or 0"
        )
    cap = batch_pytest_worker_cap(
        batch_size=batch_size,
        available_cores=available_cores,
    )
    return str(min(int(configured), cap))


def _pytest_assert_args() -> list[str]:
    """Return the explicit pytest assertion-mode args for one shard run."""

    mode = os.environ.get("LAWVM_PYTEST_ASSERT_MODE", "rewrite").strip().lower()
    if mode not in _PYTEST_ASSERT_MODES:
        choices = ", ".join(sorted(_PYTEST_ASSERT_MODES))
        raise ValueError(
            "LAWVM_PYTEST_ASSERT_MODE must be one of "
            f"{choices}; got {mode!r}"
        )
    return ["--assert=plain"] if mode == "plain" else []


def _shard_junit_path(shard: str) -> Path | None:
    """Return the per-shard junit path when the CI run asked for one."""

    raw = os.environ.get("LAWVM_CI_JUNIT_DIR", "").strip()
    if not raw:
        return None
    directory = Path(raw)
    directory.mkdir(parents=True, exist_ok=True)
    safe = shard.replace("/", "_").replace("\\", "_")
    return directory / f"{safe}.xml"


def _record_serial_shard_exit(shard: str, exit_code: int, elapsed_seconds: float) -> None:
    """Append one exit line unless the batch parent owns the account."""

    if os.environ.get("LAWVM_CI_BATCH_CHILD") == "1":
        return
    raw = os.environ.get("LAWVM_CI_JUNIT_DIR", "").strip()
    if not raw:
        return
    path = Path(raw) / "exits.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(
        {
            "shard": shard,
            "exit_code": exit_code,
            "elapsed_seconds": round(float(elapsed_seconds), 3),
        }
    )
    with path.open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")


def _finish_shard(shard: str, exit_code: int, elapsed_seconds: float) -> int:
    _record_serial_shard_exit(shard, exit_code, elapsed_seconds)
    return exit_code


def run_shard(shard: str, *, pytest_args: list[str], timing_jsonl: str | None = None) -> int:
    assignments = shard_assignments()
    if shard == "all":
        filenames = [
            filename
            for names in assignments.values()
            for filename in names
        ]
        filenames = sorted(filenames)
    elif shard in SHARD_GROUPS:
        filenames = sorted(
            filename
            for member in expand_shard_names([shard])
            for filename in assignments[member]
        )
    else:
        if shard not in assignments:
            choices = ", ".join(["all", *sorted(assignments), *sorted(SHARD_GROUPS)])
            print(f"Unknown shard {shard!r}. Choices: {choices}", file=sys.stderr)
            return _finish_shard(shard, 2, 0.0)
        filenames = assignments[shard]
    filenames, unknown_selectors = filter_filenames_by_pytest_selectors(filenames, pytest_args)
    if unknown_selectors:
        print(
            f"Selectors outside shard {shard!r}: {', '.join(unknown_selectors)}",
            file=sys.stderr,
        )
        return _finish_shard(shard, 2, 0.0)
    if not filenames:
        print(f"Shard {shard} has no test files.")
        return _finish_shard(shard, 0, 0.0)

    workers = _pytest_workers_for_shard(shard)
    xdist_args = ["-p", "no:xdist"] if workers == "0" else ["-n", workers, "--dist", "loadgroup"]
    try:
        assert_args = _pytest_assert_args()
    except ValueError as exc:
        print(f"Invalid pytest assertion mode: {exc}", file=sys.stderr)
        return _finish_shard(shard, 2, 0.0)
    # Do not stop at the first failure.  The baseline ledger and the shard
    # table need every failed, errored, and skipped node in this shard.
    cmd = [
        "uv",
        "run",
        "python",
        "-m",
        "pytest",
        "--override-ini=addopts=",
        *assert_args,
        "-q",
        "-ra",
        *xdist_args,
        "-m",
        DEFAULT_SHARD_MARK_EXPRESSION,
        *(str(TEST_DIR / filename) for filename in filenames),
        *pytest_args,
    ]
    junit_path = _shard_junit_path(shard)
    if junit_path is not None:
        cmd.extend(["--junitxml", str(junit_path)])
    memcap = os.environ.get("LAWVM_CI_MEMCAP", "").strip()
    try:
        effective_cmd = _memcap_wrap_cmd(cmd)
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr, flush=True)
        return _finish_shard(shard, 2, 0.0)
    print(
        f"=== shard {shard}: {len(filenames)} files; pytest workers={workers} ===",
        flush=True,
    )
    started = time.perf_counter()
    process = subprocess.Popen(
        effective_cmd,
        cwd=REPO_ROOT,
        env=_native_thread_env(),
    )
    # A direct capped shard is placed in a private transient scope.  The
    # canonical ci.sh path already owns one aggregate scope, so its process
    # tree sampler must not charge sibling shards to every record.
    sampler = _start_peak_rss_sampler(
        process.pid,
        use_cgroup=bool(effective_cmd and effective_cmd[0] == "systemd-run"),
    )
    try:
        exit_code = process.wait()
    finally:
        peak_rss_bytes = _finish_peak_rss_sampler(sampler)
    elapsed = time.perf_counter() - started
    if memcap and exit_code in (143, 137):
        _report_memcap_oom(shard, exit_code)
    disposition = disposition_for_exit_code(
        work_id=f"pytest-shard:{shard}",
        output_ordinal=0,
        elapsed_seconds=elapsed,
        exit_code=exit_code,
        peak_rss_bytes=peak_rss_bytes,
    )
    record = shard_timing_record(
        shard=shard,
        file_count=len(filenames),
        elapsed_seconds=elapsed,
        exit_code=exit_code,
        run_id=os.environ.get("LAWVM_SHARD_TIMING_RUN_ID"),
        disposition=disposition,
    )
    print(
        f"=== shard {shard} {record['status']}: {record['elapsed_seconds']:.3f}s ===",
        flush=True,
    )
    if timing_jsonl:
        append_shard_timing_record(Path(timing_jsonl), record)
    return _finish_shard(shard, exit_code, elapsed)


@dataclass(frozen=True, slots=True)
class ParallelShardResult:
    """Complete result account for one child in a bounded shard batch."""

    shard: str
    file_count: int
    elapsed_seconds: float
    exit_code: int
    output: str
    output_ordinal: int = 0
    peak_rss_bytes: int | None = None
    log_path: str = ""

    @property
    def status(self) -> str:
        return "passed" if self.exit_code == 0 else "failed"

    @property
    def disposition(self) -> WorkDisposition:
        """Expose a complete typed disposition for the attempted child."""
        return disposition_for_exit_code(
            work_id=f"pytest-shard:{self.shard}",
            output_ordinal=self.output_ordinal,
            elapsed_seconds=float(self.elapsed_seconds),
            exit_code=self.exit_code,
            peak_rss_bytes=self.peak_rss_bytes,
        )


def order_shards_for_execution(shards: list[str]) -> list[str]:
    """Put fail-fast ratchet shards first; keep remaining relative order."""

    if not shards:
        raise ValueError("at least one shard is required")
    if len(shards) != len(set(shards)):
        raise ValueError("parallel shard batches must not contain duplicates")
    fail_fast = [shard for shard in FAIL_FAST_SHARDS if shard in shards]
    rest = [shard for shard in shards if shard not in FAIL_FAST_SHARDS]
    return fail_fast + rest


def pack_rss_bytes(estimate: ShardHistoryEstimate) -> int:
    """Return the RSS figure used to pack ``estimate`` into a batch."""

    rss = estimate.peak_rss_bytes_p95
    if rss is None:
        return MISSING_SHARD_RSS_BYTES
    return rss


def _resolved_concrete_shards(shards: list[str]) -> list[str]:
    """Expand group names and reject duplicates or unknown concrete shards."""

    if not shards:
        raise ValueError("at least one shard is required")
    requested_parts = [expand_shard_names([shard]) for shard in shards]
    if any(part == ["all"] for part in requested_parts) and len(requested_parts) > 1:
        raise ValueError("the all shard cannot be combined with other shards")
    requested_flat = [item for part in requested_parts for item in part]
    if len(requested_flat) != len(set(requested_flat)):
        raise ValueError("parallel shard batches must not contain duplicates")
    expanded = expand_shard_names(shards)
    if expanded == ["all"]:
        expanded = sorted(shard_assignments())
    assignments = shard_assignments()
    unknown = sorted(set(expanded) - set(assignments))
    if unknown:
        raise ValueError(
            "unknown concrete shard(s): " + ", ".join(unknown)
        )
    return expanded


def _aggregate_memory_cap_bytes() -> int | None:
    """Return the configured aggregate cap, or None when it cannot pack."""

    memcap = os.environ.get("LAWVM_CI_MEMCAP", "").strip()
    if memcap in _VALID_CI_MEMCAPS:
        return int(memcap.removesuffix("G")) * 1024**3
    return None


def _ci_batch_run_id() -> str:
    """Return the CI run id used to group per-shard logs."""

    explicit = os.environ.get("LAWVM_CI_TIMING_RUN_ID", "").strip()
    if explicit:
        return explicit
    return time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + f"-{os.getpid()}"


def _ci_shard_log_dir(run_id: str) -> Path:
    """Return ``.tmp/ci-shard-logs/<run_id>/``, creating it if needed."""

    if type(run_id) is not str or not run_id.strip():
        raise ValueError("CI shard run id must be non-empty text")
    safe = run_id.replace("/", "_").replace("\\", "_")
    path = REPO_ROOT / ".tmp" / "ci-shard-logs" / safe
    path.mkdir(parents=True, exist_ok=True)
    return path


def _reserved_pytest_worker_count(worker_setting: str) -> int:
    """Return the CPU reservation implied by one child's pytest worker setting."""

    if type(worker_setting) is not str:
        raise TypeError("pytest worker setting must be text")
    if worker_setting == "0":
        return 1
    if not worker_setting.isdigit() or int(worker_setting) < 1:
        raise ValueError("pytest worker setting must be a positive integer or 0")
    return int(worker_setting)


def _shard_estimates_for_batch(
    shards: list[str],
    *,
    history_path: Path | None = None,
) -> dict[str, ShardHistoryEstimate]:
    """Load p95 estimates, using explicit missing RSS rather than zero."""

    if history_path is None:
        configured_history = os.environ.get(
            "LAWVM_CI_TIMING_HISTORY_JSONL",
            str(REPO_ROOT / ".tmp" / "ci-shard-timings" / "history.jsonl"),
        ).strip()
        history_path = (
            None
            if configured_history in {"", "0", "none"}
            else Path(configured_history)
        )
    if history_path is None:
        return {
            shard: ShardHistoryEstimate(
                shard=shard,
                elapsed_seconds_p95=None,
                peak_rss_bytes_p95=None,
            )
            for shard in shards
        }
    return shard_history_estimates(history_path, tuple(shards))


def _warn_missing_shard_rss(
    shards: list[str],
    estimates: dict[str, ShardHistoryEstimate],
) -> None:
    missing_rss = [
        shard
        for shard in shards
        if estimates[shard].peak_rss_bytes_p95 is None
    ]
    if missing_rss:
        print(
            "LAWVM_CI_PARALLEL_SHARDS_MISSING_RSS: using "
            f"{MISSING_SHARD_RSS_BYTES} conservative bytes for "
            f"{', '.join(missing_rss)}",
            file=sys.stderr,
            flush=True,
        )


def _pending_shards_longest_first(
    shards: list[str],
    *,
    estimates: dict[str, ShardHistoryEstimate],
    canonical_index: dict[str, int],
) -> list[str]:
    """Order pending shards longest-first; canonical index breaks ties."""

    def measured_elapsed(shard: str) -> float:
        elapsed = estimates[shard].elapsed_seconds_p95
        return elapsed if elapsed is not None else 0.0

    return sorted(
        shards,
        key=lambda shard: (-measured_elapsed(shard), canonical_index[shard]),
    )


def _parallel_shard_fits(
    *,
    running_count: int,
    running_rss_bytes: int,
    running_workers: int,
    shard_rss_bytes: int,
    shard_workers: int,
    max_parallel: int,
    rss_budget_bytes: int | None,
    available_cores: int,
) -> bool:
    """Return whether one more shard may start under width, RSS, and CPU caps."""

    if type(running_count) is not int or running_count < 0:
        raise ValueError("running_count must be a non-negative integer")
    if running_count >= max_parallel:
        return False
    if running_count == 0:
        return True
    if running_workers + shard_workers > available_cores:
        return False
    if (
        rss_budget_bytes is not None
        and running_rss_bytes + shard_rss_bytes > rss_budget_bytes
    ):
        return False
    return True


def _pack_shard_batches(
    shards: list[str],
    *,
    max_parallel: int,
    estimates: dict[str, ShardHistoryEstimate],
    canonical_index: dict[str, int],
    rss_budget: int,
) -> list[tuple[str, ...]]:
    """Fill each wave with the longest shards that still fit RSS and width."""

    def measured_elapsed(shard: str) -> float:
        elapsed = estimates[shard].elapsed_seconds_p95
        return elapsed if elapsed is not None else 0.0

    remaining = sorted(
        shards,
        key=lambda shard: (-measured_elapsed(shard), canonical_index[shard]),
    )
    batches: list[tuple[str, ...]] = []
    while remaining:
        batch: list[str] = []
        rss_sum = 0
        deferred: list[str] = []
        for shard in remaining:
            shard_rss = pack_rss_bytes(estimates[shard])
            if not batch:
                batch.append(shard)
                rss_sum = shard_rss
                continue
            if len(batch) < max_parallel and rss_sum + shard_rss <= rss_budget:
                batch.append(shard)
                rss_sum += shard_rss
                continue
            deferred.append(shard)
        remaining = deferred
        batches.append(tuple(sorted(batch, key=canonical_index.__getitem__)))
    return batches


def parallel_shard_batches(
    shards: list[str],
    *,
    max_parallel: int,
    history_path: Path | None = None,
    memory_cap_bytes: int | None = None,
    headroom_bytes: int = PARALLEL_SHARD_HEADROOM_BYTES,
) -> tuple[tuple[str, ...], ...]:
    """Return deterministic, resource-aware batches for shard execution.

    Group expansion happens before batching and duplicate concrete shards are
    rejected rather than silently running the same tests twice.  ``all`` is
    expanded to the current explicit assignment table, including ``misc``;
    this mirrors ``run_shard all`` while still allowing bounded concurrency.

    Up to ``max_parallel`` shards share a wave when the aggregate cap leaves
    the explicit headroom.  Each wave takes the longest remaining shards that
    still fit width and RSS so long jobs overlap instead of running in
    successive heavy-plus-light pairs.  Missing p95 RSS uses
    ``MISSING_SHARD_RSS_BYTES`` and is reported on stderr; a missing or
    invalid cap still falls back to serial batches.  Fail-fast ratchet shards
    still lead serial order and in-batch reporting; they do not occupy an
    exclusive prefix wave.
    """

    if type(max_parallel) is not int or max_parallel < 1:
        raise ValueError("max_parallel must be a positive integer")
    expanded = _resolved_concrete_shards(shards)
    serial = tuple((shard,) for shard in order_shards_for_execution(expanded))
    if max_parallel == 1:
        return serial
    if type(headroom_bytes) is not int or headroom_bytes < 0:
        raise ValueError("headroom_bytes must be a non-negative integer")

    estimates = _shard_estimates_for_batch(expanded, history_path=history_path)
    _warn_missing_shard_rss(expanded, estimates)

    if memory_cap_bytes is None:
        memory_cap_bytes = _aggregate_memory_cap_bytes()
    if memory_cap_bytes is None or type(memory_cap_bytes) is not int or memory_cap_bytes < 1:
        print(
            "LAWVM_CI_PARALLEL_SHARDS_FALLBACK_SERIAL: aggregate memory cap "
            "is unavailable or invalid",
            file=sys.stderr,
            flush=True,
        )
        return serial
    if memory_cap_bytes <= headroom_bytes:
        print(
            "LAWVM_CI_PARALLEL_SHARDS_FALLBACK_SERIAL: aggregate memory cap "
            "does not leave scheduling headroom",
            file=sys.stderr,
            flush=True,
        )
        return serial

    ordered = order_shards_for_execution(expanded)
    canonical_index = {shard: index for index, shard in enumerate(ordered)}
    packed = _pack_shard_batches(
        ordered,
        max_parallel=max_parallel,
        estimates=estimates,
        canonical_index=canonical_index,
        rss_budget=memory_cap_bytes - headroom_bytes,
    )
    return tuple(packed)


@dataclass(frozen=True, slots=True)
class _LiveParallelShard:
    """One started child plus the RSS/CPU reservation it still holds."""

    shard: str
    process: subprocess.Popen[str]
    started: float
    sampler: tuple[threading.Event, threading.Thread, _PeakRssState]
    reserved_rss_bytes: int
    reserved_workers: int
    log_path: Path


@dataclass(frozen=True, slots=True)
class _ParallelShardExited:
    """The child has exited; its scheduling slot can be reused."""

    shard: str


@dataclass(frozen=True, slots=True)
class _ParallelShardReady:
    """Child output and peak RSS are both known."""

    result: ParallelShardResult


_ParallelShardEvent: TypeAlias = (
    _ParallelShardExited | _ParallelShardReady | BaseException
)


def _announce_parallel_shard_result(
    result: ParallelShardResult,
    *,
    lock: threading.Lock,
) -> None:
    """Print one child's status immediately; callers serialize stdout."""

    status_token = "FAILED" if result.exit_code != 0 else "passed"
    header = (
        f"=== parallel shard {result.shard}: "
        f"{result.file_count} files; status={result.status} ==="
    )
    footer = (
        f"=== parallel shard {result.shard} {status_token}: "
        f"{result.elapsed_seconds:.3f}s ==="
    )
    with lock:
        print(header, flush=True)
        if result.output:
            print(result.output, end="" if result.output.endswith("\n") else "\n")
        if result.log_path:
            print(f"log: {result.log_path}", flush=True)
        print(footer, flush=True)


def _collect_live_parallel_shard(
    live: _LiveParallelShard,
    *,
    log_handle: TextIO,
    assignments: dict[str, list[str]],
    canonical_ordinals: dict[str, int],
    on_child_exit: Callable[[str], None],
) -> ParallelShardResult:
    """Wait for one child, persist its log, and freeze elapsed time.

    ``on_child_exit`` runs before peak-RSS shutdown. That shutdown walks
    procfs and can outlast the gap between a short child and a sibling, so
    the caller must order timing records from the exit callback rather than
    from when this function returns.
    """

    try:
        output, _ = live.process.communicate()
        # Freeze each child's elapsed time as soon as its own wait
        # completes.  Sampler shutdown is telemetry cleanup and may
        # include procfs work that varies by child; charging it here
        # can make a short child appear to have the same duration as
        # its longer sibling after timing values are rounded.
        elapsed_seconds = time.perf_counter() - live.started
        on_child_exit(live.shard)
    finally:
        peak_rss_bytes = _finish_peak_rss_sampler(live.sampler)
        log_handle.close()
    if output is not None:
        live.log_path.write_text(output, encoding="utf-8")
        recorded_output = output
    else:
        recorded_output = live.log_path.read_text(encoding="utf-8")
    exit_code = live.process.returncode
    if exit_code is None:
        raise RuntimeError(
            f"parallel shard {live.shard!r} completed without an exit code"
        )
    return ParallelShardResult(
        shard=live.shard,
        file_count=len(assignments[live.shard]),
        elapsed_seconds=elapsed_seconds,
        exit_code=exit_code,
        output=recorded_output,
        output_ordinal=canonical_ordinals[live.shard],
        peak_rss_bytes=peak_rss_bytes,
        log_path=str(live.log_path),
    )


def _write_batch_exit_account(observations: list[Any]) -> None:
    """Replace the serial exit log with the batch parent's complete account."""

    raw = os.environ.get("LAWVM_CI_JUNIT_DIR", "").strip()
    if not raw:
        return
    path = Path(raw) / "exits.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        for observation in observations:
            handle.write(
                json.dumps(
                    {
                        "shard": observation.shard,
                        "exit_code": observation.exit_code,
                        "elapsed_seconds": round(float(observation.elapsed_seconds), 3),
                    }
                )
                + "\n"
            )


def _shard_observations_for_results(results: list[ParallelShardResult]) -> list[Any]:
    observations: list[Any] = []
    for result in results:
        junit_path = _shard_junit_path(result.shard)
        junit_text = ""
        if junit_path is not None and junit_path.is_file():
            junit_text = junit_path.read_text(encoding="utf-8")
        observations.append(
            ci_baseline_reds.observe_shard(
                shard=result.shard,
                exit_code=result.exit_code,
                elapsed_seconds=result.elapsed_seconds,
                log_text=result.output,
                junit_text=junit_text,
            )
        )
    return observations


def run_shard_batch(
    shards: list[str],
    *,
    max_parallel: int,
    timing_jsonl: str | None = None,
    baseline_path: str | None = None,
    allow_baseline_reds: bool = False,
) -> int:
    """Run every selected shard, then print the attribution table.

    Each child invokes the normal ``run`` command, so shard-level pytest
    worker limits, native-thread limits, source-root lifetimes, and optional
    systemd memory scopes remain owned by the existing path.  The parent
    writes per-shard logs and releases a child's slot when that child
    exits.  Announcements and timing records stay in that exit order even
    if peak-RSS shutdown finishes a later sibling first.  A shard failure does not
    cancel later shards.  The returned status is nonzero when a required
    stage failed.  ``allow_baseline_reds`` waives only exact ledger matches.
    """

    if type(max_parallel) is not int or max_parallel < 1:
        raise ValueError("max_parallel must be a positive integer")
    if max_parallel > 1 and not os.environ.get("LAWVM_CI_MEMCAP", "").strip():
        raise ValueError("max_parallel > 1 requires LAWVM_CI_MEMCAP")
    if max_parallel > 1:
        _ensure_aggregate_memcap_scope()

    expanded = _resolved_concrete_shards(shards)
    ordered = order_shards_for_execution(expanded)
    canonical_index = {shard: index for index, shard in enumerate(ordered)}
    canonical_ordinals = dict(canonical_index)
    assignments = shard_assignments()
    estimates = _shard_estimates_for_batch(expanded)
    _warn_missing_shard_rss(expanded, estimates)

    headroom_bytes = PARALLEL_SHARD_HEADROOM_BYTES
    memory_cap_bytes = _aggregate_memory_cap_bytes()
    serial_fallback = (
        max_parallel == 1
        or memory_cap_bytes is None
        or type(memory_cap_bytes) is not int
        or memory_cap_bytes < 1
        or memory_cap_bytes <= headroom_bytes
    )
    if serial_fallback and max_parallel > 1:
        if memory_cap_bytes is None or type(memory_cap_bytes) is not int or memory_cap_bytes < 1:
            print(
                "LAWVM_CI_PARALLEL_SHARDS_FALLBACK_SERIAL: aggregate memory cap "
                "is unavailable or invalid",
                file=sys.stderr,
                flush=True,
            )
        else:
            print(
                "LAWVM_CI_PARALLEL_SHARDS_FALLBACK_SERIAL: aggregate memory cap "
                "does not leave scheduling headroom",
                file=sys.stderr,
                flush=True,
            )
    if serial_fallback:
        effective_max = 1
        rss_budget_bytes: int | None = None
        pending = list(ordered)
        worker_batch_size = 1
    else:
        if memory_cap_bytes is None:
            raise RuntimeError("parallel packing requires an aggregate memory cap")
        effective_max = max_parallel
        rss_budget_bytes = memory_cap_bytes - headroom_bytes
        pending = _pending_shards_longest_first(
            expanded,
            estimates=estimates,
            canonical_index=canonical_index,
        )
        worker_batch_size = max_parallel

    child_environment = _native_thread_env()
    # The batch parent owns timing records and the exit account.  Do not let
    # children append to the same files concurrently.
    child_environment.pop("LAWVM_SHARD_TIMING_JSONL", None)
    child_environment["LAWVM_CI_BATCH_CHILD"] = "1"
    child_script = Path(__file__).resolve()
    available_cores = available_ci_cores()
    log_dir = _ci_shard_log_dir(_ci_batch_run_id())
    stdout_lock = threading.Lock()
    timing_lock = threading.Lock()
    completions: queue.SimpleQueue[_ParallelShardEvent] = queue.SimpleQueue()
    live_by_shard: dict[str, _LiveParallelShard] = {}
    watchers: list[threading.Thread] = []
    completed: list[ParallelShardResult] = []
    running_rss_bytes = 0
    running_workers = 0
    inflight = 0
    next_child_exit = 0
    next_completion_to_emit = 0
    child_exit_order: dict[str, int] = {}
    child_exit_lock = threading.Lock()
    pending_completions: dict[int, ParallelShardResult] = {}

    def _stop_live_children() -> None:
        for live in live_by_shard.values():
            live.sampler[0].set()
            live.process.terminate()

    def _on_child_exit(shard: str) -> None:
        nonlocal next_child_exit
        with child_exit_lock:
            if shard in child_exit_order:
                raise RuntimeError(f"parallel shard {shard!r} exited twice")
            child_exit_order[shard] = next_child_exit
            next_child_exit += 1
        # Publish the exit before peak-RSS shutdown so a short child keeps
        # its place even when a sibling's sampler returns first.
        completions.put(_ParallelShardExited(shard))

    def _start_shard(
        shard: str,
        *,
        reserved_rss_bytes: int,
        reserved_workers: int,
        worker_setting: str,
    ) -> None:
        nonlocal running_rss_bytes, running_workers, inflight
        command = [sys.executable, str(child_script), "run", shard]
        shard_environment = dict(child_environment)
        if os.environ.get("LAWVM_PYTEST_WORKERS") is None:
            shard_environment["LAWVM_PYTEST_WORKERS"] = worker_setting
        log_path = log_dir / f"{shard}.log"
        log_handle = log_path.open("w", encoding="utf-8")
        started = time.perf_counter()
        try:
            process = subprocess.Popen(
                command,
                cwd=REPO_ROOT,
                env=shard_environment,
                stdout=log_handle,
                stderr=subprocess.STDOUT,
                text=True,
            )
        except OSError:
            log_handle.close()
            raise
        sampler = _start_peak_rss_sampler(
            process.pid,
            use_cgroup=not bool(os.environ.get("LAWVM_CI_SYSTEMD_SCOPE")),
        )
        live = _LiveParallelShard(
            shard=shard,
            process=process,
            started=started,
            sampler=sampler,
            reserved_rss_bytes=reserved_rss_bytes,
            reserved_workers=reserved_workers,
            log_path=log_path,
        )
        live_by_shard[shard] = live
        running_rss_bytes += reserved_rss_bytes
        running_workers += reserved_workers

        def _watch() -> None:
            try:
                result = _collect_live_parallel_shard(
                    live,
                    log_handle=log_handle,
                    assignments=assignments,
                    canonical_ordinals=canonical_ordinals,
                    on_child_exit=_on_child_exit,
                )
            except Exception as exc:
                completions.put(exc)
                return
            completions.put(_ParallelShardReady(result))

        watcher = threading.Thread(
            target=_watch,
            name=f"lawvm-shard-{shard}",
            daemon=False,
        )
        watchers.append(watcher)
        watcher.start()
        inflight += 1

    def _launch_ready_shards() -> None:
        nonlocal pending
        still_pending: list[str] = []
        for shard in pending:
            worker_setting = pytest_workers_for_batch_member(
                shard,
                batch_size=worker_batch_size,
                available_cores=available_cores,
            )
            reserved_workers = _reserved_pytest_worker_count(worker_setting)
            reserved_rss_bytes = pack_rss_bytes(estimates[shard])
            if not _parallel_shard_fits(
                running_count=len(live_by_shard),
                running_rss_bytes=running_rss_bytes,
                running_workers=running_workers,
                shard_rss_bytes=reserved_rss_bytes,
                shard_workers=reserved_workers,
                max_parallel=effective_max,
                rss_budget_bytes=rss_budget_bytes,
                available_cores=available_cores,
            ):
                still_pending.append(shard)
                continue
            _start_shard(
                shard,
                reserved_rss_bytes=reserved_rss_bytes,
                reserved_workers=reserved_workers,
                worker_setting=worker_setting,
            )
        pending = still_pending

    def _emit_finished_shard(finished: ParallelShardResult) -> None:
        nonlocal inflight
        completed.append(finished)
        inflight -= 1
        _announce_parallel_shard_result(finished, lock=stdout_lock)
        if timing_jsonl:
            with timing_lock:
                append_shard_timing_record(
                    Path(timing_jsonl),
                    shard_timing_record(
                        shard=finished.shard,
                        file_count=finished.file_count,
                        elapsed_seconds=finished.elapsed_seconds,
                        exit_code=finished.exit_code,
                        run_id=os.environ.get("LAWVM_SHARD_TIMING_RUN_ID"),
                        disposition=finished.disposition,
                    ),
                )

    def _handle_event(event: _ParallelShardEvent) -> None:
        nonlocal running_rss_bytes, running_workers, next_completion_to_emit
        if isinstance(event, BaseException):
            _stop_live_children()
            raise event
        if isinstance(event, _ParallelShardExited):
            live = live_by_shard.pop(event.shard)
            running_rss_bytes -= live.reserved_rss_bytes
            running_workers -= live.reserved_workers
            return
        order = child_exit_order[event.result.shard]
        pending_completions[order] = event.result
        while next_completion_to_emit in pending_completions:
            finished = pending_completions.pop(next_completion_to_emit)
            next_completion_to_emit += 1
            _emit_finished_shard(finished)

    try:
        while True:
            _launch_ready_shards()
            if inflight == 0:
                break
            _handle_event(completions.get())
            while True:
                try:
                    already_done = completions.get_nowait()
                except queue.Empty:
                    break
                _handle_event(already_done)
    except Exception:
        _stop_live_children()
        raise
    finally:
        for watcher in watchers:
            watcher.join()

    completed.sort(key=lambda result: result.output_ordinal)
    observations = _shard_observations_for_results(completed)
    for shard in pending:
        observations.append(
            ci_baseline_reds.observe_shard(
                shard=shard,
                exit_code=1,
                elapsed_seconds=0.0,
                log_text="",
            )
        )
    _write_batch_exit_account(observations)
    resolved_baseline = ci_baseline_reds.resolve_baseline(baseline_path)
    ledger = () if resolved_baseline is None else ci_baseline_reds.load_baseline(resolved_baseline)
    report = ci_baseline_reds.classify(ledger, observations)
    allow = allow_baseline_reds or os.environ.get("LAWVM_CI_ALLOW_BASELINE_REDS") == "1"
    summary = ci_baseline_reds.format_summary(
        observations,
        report,
        allow_baseline_reds=allow,
        baseline_path=None if resolved_baseline is None else str(resolved_baseline),
    )
    with stdout_lock:
        print(summary, end="", flush=True)
    return ci_baseline_reds.gate_exit_code(
        report,
        observations,
        allow_baseline_reds=allow,
    )


def list_shards() -> int:
    assignments = shard_assignments()
    print("all")
    for shard in sorted(SHARD_GROUPS):
        print(shard)
    for shard in sorted(assignments):
        print(shard)
    return 0


def list_files(shard: str) -> int:
    assignments = shard_assignments()
    if shard == "all":
        filenames = sorted(filename for names in assignments.values() for filename in names)
    elif shard in SHARD_GROUPS:
        filenames = sorted(filename for member in expand_shard_names([shard]) for filename in assignments[member])
    else:
        filenames = assignments.get(shard)
        if filenames is None:
            print(f"Unknown shard {shard!r}", file=sys.stderr)
            return 2
    for filename in filenames:
        print(f"tests/{filename}")
    return 0


def collection_manifest_command(path: Path, *, write: bool, json_output: bool) -> int:
    """Generate or validate the strict content-addressed collection manifest."""

    if write:
        manifest = build_test_collection_manifest()
        manifest.write(path)
        print(
            f"wrote {path} ({len(manifest.files)} files; "
            f"sha256={manifest.content_sha256})"
        )
        return 0
    diagnostics = validate_test_collection_manifest(path)
    if diagnostics:
        for diagnostic in diagnostics:
            print(diagnostic, file=sys.stderr)
        return 1
    manifest = load_test_collection_manifest(path)
    if json_output:
        print(json.dumps(manifest.to_wire(), ensure_ascii=False, sort_keys=True))
    else:
        print(
            f"valid {path}: {len(manifest.files)} files; "
            f"sha256={manifest.content_sha256}"
        )
    return 0


class TestSelectionError(ValueError):
    """The default node sets could not be compared."""


# Read the post-filter items, independently of the terminal reporter and marker metadata.
_COLLECT_NODE_IDS = """\
import json
from pathlib import Path
import sys
import pytest

class Recorder:
    def pytest_collection_finish(self, session):
        Path(sys.argv[1]).write_text(json.dumps([item.nodeid for item in session.items]), encoding="utf-8")

raise SystemExit(pytest.main(sys.argv[2:], plugins=[Recorder()]))
"""


def _selection_subprocess(
    tree: Path, args: list[str], *, stage: str, accepted_codes: tuple[int, ...] = (0,),
) -> None:
    env = _native_thread_env()
    env.pop("PYTEST_ADDOPTS", None)
    env.update(PYTHONPATH=str(tree / "src"), PYTHONDONTWRITEBYTECODE="1")
    try:
        result = subprocess.run(
            [sys.executable, *args], cwd=tree, env=env,
            capture_output=True, text=True, timeout=120, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise TestSelectionError(f"{stage} failed in {tree}: {exc}") from exc
    if result.returncode not in accepted_codes:
        detail = "\n".join(filter(None, (result.stdout.strip(), result.stderr.strip())))
        raise TestSelectionError(f"{stage} failed in {tree} (exit {result.returncode}):\n{detail}")


def _selection_manifest(tree: Path, scratch: Path) -> dict[str, TestCollectionFile]:
    path = scratch / TEST_COLLECTION_MANIFEST_PATH.name
    _selection_subprocess(
        tree, ["scripts/test_shard.py", "collection-manifest", "--write", "--path", str(path)],
        stage="Manifest generation",
    )
    return {entry.path: entry for entry in load_test_collection_manifest(path).files}


def _default_node_ids(tree: Path, files: list[str], scratch: Path) -> set[str]:
    if not files:
        return set()
    output = scratch / "collected.json"
    _selection_subprocess(
        tree,
        ["-c", _COLLECT_NODE_IDS, str(output), "--collect-only", "--rootdir=.",
         "-o", "addopts=", "-p", "no:xdist", "-p", "no:cacheprovider",
         "-m", DEFAULT_SHARD_MARK_EXPRESSION, *files],
        stage="Default collection",
        accepted_codes=(0, 5),  # pytest exit 5: no tests selected
    )
    try:
        value = json.loads(output.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise TestSelectionError(f"No valid collection record from {tree}: {exc}") from exc
    if not isinstance(value, list) or not all(isinstance(node, str) for node in value):
        raise TestSelectionError(f"Invalid node IDs from {tree}")
    nodes = set(cast(list[str], value))
    if len(nodes) != len(value) or {node.split("::", 1)[0] for node in nodes} - set(files):
        raise TestSelectionError(f"Duplicate or out-of-scope node IDs from {tree}")
    return nodes


def _selection_file_label(entry: TestCollectionFile | None) -> str:
    if entry is None:
        return "file absent"
    shards = ", ".join(entry.owner_shards) or "none"
    needs = ", ".join(entry.resource_needs) or "none"
    return f"shards: {shards}; file resource needs: {needs}"


def collection_delta_command(
    old_tree: Path, new_tree: Path, *, shard: str | None, files: list[str] | None,
) -> int:
    """Compare observed default shard collection under the same marker expression."""
    old_tree, new_tree = old_tree.resolve(), new_tree.resolve()
    try:
        with tempfile.TemporaryDirectory(prefix="lawvm-collection-delta-") as directory:
            old_scratch, new_scratch = Path(directory) / "old", Path(directory) / "new"
            old_rows = _selection_manifest(old_tree, old_scratch)
            new_rows = _selection_manifest(new_tree, new_scratch)
            if shard is not None:
                paths = {entry.path for rows in (old_rows, new_rows)
                         for entry in rows.values() if shard in entry.owner_shards}
                if not paths:
                    raise TestSelectionError(f"No files owned by shard {shard!r} in either tree")
            else:
                paths = set(files or ())
                if unknown := sorted(paths - (old_rows.keys() | new_rows.keys())):
                    raise TestSelectionError(f"Files absent from both manifests: {', '.join(unknown)}")
            old_files = sorted(path for path in paths if path in old_rows and old_rows[path].owner_shards)
            new_files = sorted(path for path in paths if path in new_rows and new_rows[path].owner_shards)
            old_nodes = _default_node_ids(old_tree, old_files, old_scratch)
            new_nodes = _default_node_ids(new_tree, new_files, new_scratch)
    except (TestCollectionManifestError, TestSelectionError) as exc:
        print(str(exc), file=sys.stderr)
        return 2

    print(f"Old tree: {old_tree}\nNew tree: {new_tree}")
    print(f"Default marker expression: {DEFAULT_SHARD_MARK_EXPRESSION}")
    scope = f"shard {shard} in either tree" if shard is not None else "explicit files"
    print(f"Scope: {scope} ({len(paths)} files); files assigned old/new: {len(old_files)}/{len(new_files)}")
    print(f"Selected for collection: {len(old_nodes)} -> {len(new_nodes)} (no tests executed)")
    lost, gained = old_nodes - new_nodes, new_nodes - old_nodes
    if not (lost or gained):
        print("No default selection delta.")
    for change, nodes in (("Lost from default", lost), ("Gained in default", gained)):
        for node in sorted(nodes):
            path = node.split("::", 1)[0]
            print(f"{change}: {node}")
            print(f"  old: {_selection_file_label(old_rows.get(path))}")
            print(f"  new: {_selection_file_label(new_rows.get(path))}")
    return 0


def shard_plan(shard: str = "all") -> dict[str, Any]:
    assignments = shard_assignments()
    if shard != "all" and shard not in assignments and shard not in SHARD_GROUPS:
        choices = ", ".join(["all", *sorted(assignments), *sorted(SHARD_GROUPS)])
        raise ValueError(f"Unknown shard {shard!r}. Choices: {choices}")
    selected = sorted(assignments) if shard == "all" else expand_shard_names([shard])
    shards: list[dict[str, Any]] = [
        {
            "name": name,
            "patterns": list(SHARD_PATTERNS.get(name, ())),
            "files": [f"tests/{filename}" for filename in assignments[name]],
            "file_count": len(assignments[name]),
        }
        for name in selected
    ]
    assigned_count = sum(len(assignments[name]) for name in selected)
    return {
        "kind": "lawvm_pytest_shard_plan",
        "selected": shard,
        "assigned_file_count": assigned_count,
        "shards": shards,
        "excluded_tests": [
            {
                "file": f"tests/{filename}",
                "reason": reason,
            }
            for filename, reason in sorted(EXCLUDED_TESTS.items())
        ],
    }


def affected_path_plan(raw_path: str) -> dict[str, Any]:
    path = raw_path.strip()
    normalized = path.replace("\\", "/")
    selector_path = normalized.split("::", 1)[0]
    filename = Path(selector_path).name
    test_selector = (
        selector_path.removeprefix("tests/")
        if selector_path.startswith("tests/")
        else filename
    )

    def plan(shards: list[str], reason: str) -> dict[str, Any]:
        return {
            "path": raw_path,
            "shards": shards,
            "expanded_shards": _affected_shards_from_path_plans([{"shards": shards}]),
            "reason": reason,
        }

    def unknown(reason: str) -> dict[str, Any]:
        return {
            "path": raw_path,
            "shards": [],
            "expanded_shards": [],
            "reason": reason,
            "blocking": True,
            "fix": (
                "add an affected-shard mapping in scripts/test_shard.py, or run "
                "./scripts/ci.sh / ./scripts/ci.sh --shards 'frontends modules' explicitly"
            ),
        }

    if not path:
        return plan(
            list(ALL_SHARDS),
            "empty input path is not mapped to a bounded shard; run all affected shards",
        )
    if normalized in GLOBAL_CHANGE_PATHS:
        return plan(list(ALL_SHARDS), "global dependency change forces all affected shards")
    if normalized in TOOLING_SHARD_PATHS:
        shards = TOOLING_SHARD_PATHS[normalized]
        return plan(list(shards), f"known tooling path {normalized} maps to {', '.join(shards)}")
    if normalized in SOURCE_SHARD_PATHS:
        shards = SOURCE_SHARD_PATHS[normalized]
        return plan(list(shards), f"known source path {normalized} maps to {', '.join(shards)}")
    if normalized in TOOL_SOURCE_SHARD_PATHS:
        shards = TOOL_SOURCE_SHARD_PATHS[normalized]
        return plan(list(shards), f"known tool source path {normalized} maps to {', '.join(shards)}")
    if selector_path.startswith("tests/") and filename.startswith("test_") and filename.endswith(".py"):
        if filename in EXCLUDED_TESTS:
            return plan(
                list(ALL_SHARDS),
                f"excluded test: {EXCLUDED_TESTS[filename]}; run all affected shards",
            )
        matches = explicit_matches(test_selector)
        if matches:
            return plan(sorted(matches), "test file matches explicit shard pattern")
        return plan(["misc"], "test file has no explicit shard pattern and maps to misc")
    for prefix, shards in SOURCE_SHARD_PREFIXES:
        # A changed directory is a valid affected-path selector when its
        # contents are owned by an explicit source prefix.  Keep the boundary
        # exact: ``tests/fi_conformance_corpus`` should match
        # ``tests/fi_conformance_corpus/`` but an unrelated sibling such as
        # ``tests/fi_conformance_corpus_old`` must remain an unknown path.
        prefix_root = prefix.rstrip("/")
        if normalized == prefix_root or normalized.startswith(prefix):
            if shards == ALL_SHARDS:
                return plan(
                    list(ALL_SHARDS),
                    f"core/dependency prefix {prefix} forces all affected shards",
                )
            return plan(list(shards), f"known frontend prefix {prefix} maps to {', '.join(shards)}")
    if normalized.startswith(DOCUMENTATION_PREFIXES) or normalized in TOP_LEVEL_DOCUMENTATION_PATHS:
        return plan([], "documentation path has no bounded pytest shard impact")
    if normalized.startswith(ISOLATED_SUBPROJECT_PREFIXES):
        return plan(
            [],
            "process-isolated subproject (own pyproject/env); no bounded main-repo shard impact",
        )
    if normalized.startswith(TOOLING_BLOCKED_PREFIXES):
        prefixes = ", ".join(TOOLING_BLOCKED_PREFIXES)
        return unknown(
            f"tooling path under {prefixes} has no explicit affected-shard mapping"
        )
    return unknown("unknown path is not mapped to a bounded shard")


def affected_path_plans(paths: list[str]) -> list[dict[str, Any]]:
    return [affected_path_plan(path) for path in paths]


def _blocking_affected_path_plans(path_plans: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [item for item in path_plans if item.get("blocking") is True]


def _affected_shards_from_path_plans(path_plans: list[dict[str, Any]]) -> list[str]:
    affected: set[str] = set()
    for item in path_plans:
        affected.update(item["shards"])
    if "all" in affected:
        return ["all"]
    if not affected:
        return []
    return sorted(expand_shard_names(sorted(affected)))


def affected_shards(paths: list[str]) -> list[str]:
    """Map changed repo paths to a conservative bounded-test shard set."""

    if not paths:
        return ["all"]
    path_plans = affected_path_plans(paths)
    blocking = _blocking_affected_path_plans(path_plans)
    if blocking:
        joined = "; ".join(f"{item['path']}: {item['reason']}" for item in blocking)
        raise ValueError(f"cannot compute affected shards for unknown path(s): {joined}")
    return _affected_shards_from_path_plans(path_plans)


def affected_plan(paths: list[str]) -> dict[str, Any]:
    path_plans = affected_path_plans(paths)
    shards = _affected_shards_from_path_plans(path_plans)
    return {
        "kind": "lawvm_pytest_affected_shards",
        "input_paths": list(paths),
        "shards": shards,
        "blocking_paths": _blocking_affected_path_plans(path_plans),
        "paths": path_plans,
    }


def print_affected(paths: list[str], *, json_output: bool = False) -> int:
    plan = affected_plan(paths)
    blocking = plan["blocking_paths"]
    if json_output:
        print(json.dumps(plan, indent=2, sort_keys=True))
        return 2 if blocking else 0
    if blocking:
        print("Cannot compute --affected shard set for unknown path(s):", file=sys.stderr)
        for item in blocking:
            print(f"  {item['path']}: {item['reason']}", file=sys.stderr)
            print(f"    fix: {item['fix']}", file=sys.stderr)
        return 2
    for shard in plan["shards"]:
        print(shard)
    return 0


def print_expanded(shards: list[str]) -> int:
    for shard in expand_shard_names(shards):
        print(shard)
    return 0


def print_plan(shard: str, *, json_output: bool = False) -> int:
    try:
        plan = shard_plan(shard)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    if json_output:
        print(json.dumps(plan, indent=2, sort_keys=True))
        return 0
    for item in plan["shards"]:
        print(f"{item['name']}: {item['file_count']} files")
        for filename in item["files"]:
            print(f"  {filename}")
    if shard == "all":
        print(f"assigned: {plan['assigned_file_count']}")
        for item in plan["excluded_tests"]:
            print(f"excluded: {item['file']} ({item['reason']})")
    return 0


def print_timing_balance(
    path: str,
    *,
    json_output: bool = False,
    imbalance_threshold: float = 2.0,
    run_id: str | None = None,
) -> int:
    report = shard_timing_balance_report(
        Path(path),
        imbalance_threshold=imbalance_threshold,
        run_id=run_id,
    )
    if json_output:
        print(json.dumps(report, indent=2, sort_keys=True))
        return 0 if report["invalid_record_count"] == 0 else 1
    print(f"timing records: {report['valid_record_count']} valid, {report['invalid_record_count']} invalid")
    if report["run_id_filter"]:
        print(f"run id filter: {report['run_id_filter']}")
    print(f"latest shards: {report['latest_shard_count']}")
    if report["latest_run_ids"]:
        print("latest run ids:", ", ".join(report["latest_run_ids"]))
    print(f"total elapsed: {report['total_elapsed_seconds']:.3f}s")
    print(f"average shard: {report['average_elapsed_seconds']:.3f}s")
    print(f"imbalance ratio: {report['imbalance_ratio']:.3f}")
    if report["overweight_shards"]:
        print("overweight shards:", ", ".join(report["overweight_shards"]))
    if report["single_file_hotspots"]:
        print("single-file hotspots:", ", ".join(report["single_file_hotspots"]))
    if report["single_file_hotspot_profiles"]:
        print("single-file hotspot profiling commands:")
        for profile in report["single_file_hotspot_profiles"]:
            file_label = profile["file"] or "(file unknown for shard)"
            print(f"  {profile['shard']}: {file_label}")
            print(f"    {profile['command']}")
    if report["splittable_hotspots"]:
        print("multi-file split candidates:", ", ".join(report["splittable_hotspots"]))
    for row in report["shards"]:
        seconds_per_file = row["seconds_per_file"]
        per_file = "n/a" if seconds_per_file is None else f"{seconds_per_file:.3f}s/file"
        print(
            f"{row['shard']}: {row['elapsed_seconds']:.3f}s "
            f"({row['file_count']} files, {per_file}, {row['status']})"
        )
    return 0 if report["invalid_record_count"] == 0 else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("validate")
    subparsers.add_parser("list")
    list_files_parser = subparsers.add_parser("files")
    list_files_parser.add_argument("shard")
    plan_parser = subparsers.add_parser("plan")
    plan_parser.add_argument("shard", nargs="?", default="all")
    plan_parser.add_argument("--json", action="store_true", dest="json_output")
    affected_parser = subparsers.add_parser("affected")
    affected_parser.add_argument("--json", action="store_true", dest="json_output")
    affected_parser.add_argument("paths", nargs="*")
    expand_parser = subparsers.add_parser("expand")
    expand_parser.add_argument("shards", nargs="+")
    order_parser = subparsers.add_parser(
        "order-execution",
        help="print concrete shards with fail-fast ratchet shards first",
    )
    order_parser.add_argument("shards", nargs="+")
    fail_fast_parser = subparsers.add_parser(
        "fail-fast-files",
        help="print cheap whole-graph ratchet files for the pre-shard stage",
    )
    fail_fast_parser.add_argument(
        "group",
        nargs="?",
        choices=("all", "ast", "inventory"),
        default="all",
    )
    collection_manifest_parser = subparsers.add_parser(
        "collection-manifest",
        help=(
            "generate or validate the content-addressed test collection manifest "
            "(local/CI cache under .tmp/; not tracked in git)"
        ),
    )
    collection_manifest_parser.add_argument(
        "--path",
        type=Path,
        default=TEST_COLLECTION_MANIFEST_PATH,
    )
    collection_manifest_parser.add_argument("--write", action="store_true")
    collection_manifest_parser.add_argument("--json", action="store_true", dest="json_output")
    collection_delta_parser = subparsers.add_parser(
        "collection-delta",
        help="report default pytest node gains and losses between two local trees (collection only)",
        description=("Use trusted, stable checkouts and the current uv environment for both trees. "
                     "Resource needs come from the file-level collection manifests."),
    )
    collection_delta_parser.add_argument("old_tree", type=Path)
    collection_delta_parser.add_argument("new_tree", type=Path)
    scope = collection_delta_parser.add_mutually_exclusive_group(required=True)
    scope.add_argument("--shard", help="compare files owned by this concrete shard in either tree")
    scope.add_argument("--files", nargs="+", help="compare these repo-relative test files")
    timings_parser = subparsers.add_parser("timings")
    timings_parser.add_argument("path")
    timings_parser.add_argument("--json", action="store_true", dest="json_output")
    timings_parser.add_argument(
        "--imbalance-threshold",
        type=float,
        default=2.0,
        help="flag shards at or above average elapsed seconds multiplied by this value",
    )
    timings_parser.add_argument(
        "--run-id",
        default=None,
        help="summarize only timing records with this run_id",
    )
    run_parser = subparsers.add_parser("run")
    run_parser.add_argument(
        "--timing-jsonl",
        default=os.environ.get("LAWVM_SHARD_TIMING_JSONL"),
        help="append a JSONL timing record for this shard run",
    )
    run_parser.add_argument("shard")
    run_parser.add_argument("pytest_args", nargs=argparse.REMAINDER)
    batch_parser = subparsers.add_parser(
        "run-batch",
        help="run named shards in bounded parallel batches",
    )
    batch_parser.add_argument(
        "--max-parallel",
        type=int,
        default=os.environ.get("LAWVM_CI_PARALLEL_SHARDS", "1"),
        help="maximum concurrent shard processes",
    )
    batch_parser.add_argument(
        "--timing-jsonl",
        default=os.environ.get("LAWVM_SHARD_TIMING_JSONL"),
        help="append deterministic batch timing records",
    )
    batch_parser.add_argument(
        "--baseline",
        default=None,
        help="baseline-red ledger JSON; default is tests/data/ci_baseline_reds.json when present",
    )
    batch_parser.add_argument(
        "--allow-baseline-reds",
        action="store_true",
        help="exit 0 when every test failure is an exact baseline-red match",
    )
    batch_parser.add_argument("shards", nargs="+")
    args = parser.parse_args(argv)

    if args.command == "validate":
        return validate()
    if args.command == "list":
        return list_shards()
    if args.command == "files":
        return list_files(args.shard)
    if args.command == "plan":
        return print_plan(args.shard, json_output=args.json_output)
    if args.command == "affected":
        return print_affected(args.paths, json_output=args.json_output)
    if args.command == "expand":
        return print_expanded(args.shards)
    if args.command == "order-execution":
        expanded = expand_shard_names(args.shards)
        if expanded == ["all"]:
            expanded = sorted(shard_assignments())
        for shard in order_shards_for_execution(expanded):
            print(shard)
        return 0
    if args.command == "fail-fast-files":
        groups = {
            "all": FAIL_FAST_RATCHET_FILES,
            "ast": FAIL_FAST_AST_RATCHET_FILES,
            "inventory": FAIL_FAST_INVENTORY_RATCHET_FILES,
        }
        for path in groups[args.group]:
            print(path)
        return 0
    if args.command == "collection-manifest":
        return collection_manifest_command(
            args.path,
            write=args.write,
            json_output=args.json_output,
        )
    if args.command == "collection-delta":
        return collection_delta_command(args.old_tree, args.new_tree, shard=args.shard, files=args.files)
    if args.command == "timings":
        return print_timing_balance(
            args.path,
            json_output=args.json_output,
            imbalance_threshold=args.imbalance_threshold,
            run_id=args.run_id,
        )
    if args.command == "run":
        return run_shard(args.shard, pytest_args=args.pytest_args, timing_jsonl=args.timing_jsonl)
    if args.command == "run-batch":
        try:
            return run_shard_batch(
                args.shards,
                max_parallel=args.max_parallel,
                timing_jsonl=args.timing_jsonl,
                baseline_path=args.baseline,
                allow_baseline_reds=args.allow_baseline_reds,
            )
        except ValueError as exc:
            print(f"Invalid parallel shard batch: {exc}", file=sys.stderr)
            return 2
    raise AssertionError(args.command)


if __name__ == "__main__":
    raise SystemExit(main())
