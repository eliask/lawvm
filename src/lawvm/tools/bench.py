"""lawvm bench — corpus benchmark as first-class CLI with history.

Runs the full or partial benchmark, records results, and tracks score
trajectory over time. Detects regressions that individual score snapshots miss.

Usage:
    lawvm bench                              # run benchmark (all statutes)
    lawvm bench --label v22                  # tag this run
    lawvm bench --history                    # show score trajectory
    lawvm bench --regressions                # statutes worse than previous run
    lawvm bench --compare v17 v21            # diff two labeled runs
    lawvm bench --show v66                   # show worst performers from a past run
    lawvm bench --corpus .tmp/my_list.csv    # custom corpus list
    lawvm bench --top 20                     # report only worst 20

History is appended to LawVM/data/benchmark_history.csv.
Per-run per-statute results saved to LawVM/data/bench_runs/.
"""

from collections import Counter
from contextlib import closing, redirect_stderr, redirect_stdout
from dataclasses import dataclass, field
from datetime import date, datetime, UTC
import csv
from functools import lru_cache
import hashlib
import io
import importlib
import math
import json
import multiprocessing as mp
import os
import platform
import re
import sys
import subprocess
import sysconfig
import time
import warnings as py_warnings
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, cast
from collections.abc import Mapping

from lawvm.finland.ctsf_fi_rules import fi_printed_ordinal_wording
from lawvm.core.regex_safety import compile_classifier_regex

if TYPE_CHECKING:
    from lawvm.core.bench_contract import BenchStatus, BenchUnitResult

from rapidfuzz.distance import Indel as _RapidFuzzIndel
from lxml import etree

from lawvm.core.effect_lifecycle import EffectRef
from lawvm.core.ir import IRNode, LegalAddress
from lawvm.finland.consolidated_artifacts import ConsolidatedArtifactSelector
from lawvm.finland.consolidated_store import pin_selection_as_of
from lawvm.finland.corpus import get_ground_truth, get_ground_truth_bytes, get_ground_truth_tree
from lawvm.finland.editorial_notice import contains_repeal_notice
from lawvm.finland.effect_lifecycle_projection import TEMPORAL_EFFECT_RULE_ID
from lawvm.finland.helpers import _norm_num_token, canonical_structural_label
from lawvm.finland.cli_replay_support import (
    BlockingAmendmentSelectionResiduals,
    fi_bench_timeline_invariants_enabled,
    fi_timeline_invariants_opt_in_enabled,
)
from lawvm.finland.replay_entrypoint import (
    replay_xml,
)
from lawvm.finland.proof_surfaces import finland_bench_run_evidence_surface
from lawvm.finland.bench_run_manifest import (
    FinlandBenchVerificationBinding,
    FinlandBenchVerificationBindingError,
    FinlandBenchVerificationIdentity,
    FinlandBenchVerificationIdentityInputs,
    FinlandBenchRunDisposition,
    build_finland_bench_run_manifest,
    compare_finland_bench_verification_identities,
    load_finland_bench_verification_identity,
)
from lawvm.core.bench_diff_events import (
    BenchSemanticDiffEventRow,
    write_bench_semantic_event_rows,
)
from lawvm.tools.fi_sv_event_tally import (
    FiSvEventTallyRow,
    tally_fi_sv_events,
)
from lawvm.finland.effect_terminal_account import (
    FiSvEffectTerminalStatus,
    FiSvEffectTerminalCoverage,
    aggregate_fi_sv_effect_terminal_strata,
)
from lawvm.finland.replay_request import ReplayXmlRequest, ReplayXmlSinks, call_replay_xml
from lawvm.finland.sv_difference_attribution import (
    SvBaseSourceOracleCandidate,
    SvBaseSourceOracleDuplicateCandidate,
    SvBaseSourceOracleOmissionCandidate,
)
from lawvm.corpus_store import resolve_farchive_path
from lawvm.finland.transparent_store import is_known_missing_source
from lawvm.finland.xml_statute import serialize_text as _serialize_ir_text
from lawvm.semantic.projection import get_oracle_text_normalizer
from lawvm.semantic.model import SemanticStructureNode
from lawvm.substrate.verification_identity import ExecutionEnvironmentIdentity
from lawvm.tools.editorial_hygiene import (  # via shim (pulls registration)
    count_kumottu_bytes,
    finlex_oracle_presentation_witness_rules,
    finlex_oracle_relayout_text_key,
    normalize_finlex_oracle_comparison_text,
    strip_editorial_annotations,
)
from lawvm.tools.frontier import _run_oracle_checks_parallel
from lawvm.tools.pit_projection import comparison_ir_for_pit
from lawvm.tools.uk_replay_regime import add_uk_replay_regime_arguments
from lawvm.tools.bench_diagnostic_tiers import (
    bench_diagnostic_sidecar_rows,
    enrich_bench_finding_counts,
    format_tiered_bench_warning_summary,
    merge_bench_diagnostic_counts,
    merge_diagnostic_counter_dicts,
    print_bench_diagnostic_tier_rollup,
)
from lawvm.tools.replay_mode_arg import replay_mode_argument

# ---------------------------------------------------------------------------
# Live-filter helper (skip contentAbsent-oracle statutes)
# ---------------------------------------------------------------------------

_CONTENT_ABSENT_BYTES = b"contentAbsent"

_REPEALED_THRESHOLD = 0.5  # fraction of <section> elements that are kumottu → skip
_EMPTY_MAX_SECTIONS = 3  # ≤N sections AND 0 kumottu AND small body → EMPTY
_EMPTY_MAX_BYTES = 2000  # body text (tag-stripped) shorter than this → EMPTY
_ORACLE_STALE_DIAGNOSIS = "ORACLE_STALE"
_BLOCKED_RESIDUAL_STATUS = "BLOCKED_RESIDUAL"
_ORACLE_NONCOMMENSURABLE_STATUSES = frozenset(
    {
        "SV_ORACLE_OLDER",
        "SV_ORACLE_NEWER",
        "KEEPER_VERSION_SKEW",
        "NO_COMMENSURATE_ORACLE",
    }
)
# Compatibility name for the Swedish-only exclusion path.  The checkpoint
# carrier is emitted for both FI and SV; only the exclusion policy remains
# language-specific.
_SV_ORACLE_NONCOMMENSURABLE_STATUSES = _ORACLE_NONCOMMENSURABLE_STATUSES
_FI_BENCH_DEFAULT_MAX_WORKERS = 16
# Keep rows with a recent/known replay estimate near the hard per-row budget in
# a single-worker lane.  Four concurrent FI workers can make otherwise-safe
# 8--10s replays cross the 10s gate through shared archive/CPU contention; this
# is scheduling, not a performance exception.  Unknown rows remain in the
# parallel lane and are still measured by the hard gate.
_FI_REPLAY_SERIALIZATION_THRESHOLD_SECONDS = 8.0
# Non-scored statuses that are NOT crashes: the statute simply has no oracle to
# compare against (fully-superseded decree, missing source, oracle redirected to a
# different successor statute). These are excluded from scoring but must NOT be
# reported as "CRASHED" — only genuine exceptions (status == str(exception)) are.
_NONSCORED_STATUSES = frozenset(
    {
        "NO_TRUTH",
        "NO_ORACLE_TREE",
        "NO_ORACLE_SECS",
        "SOURCE_UNAVAILABLE",
        _ORACLE_STALE_DIAGNOSIS,
        _BLOCKED_RESIDUAL_STATUS,
    }
    | _SV_ORACLE_NONCOMMENSURABLE_STATUSES
)
_LATEST_CONSOLIDATED_SELECTOR = ConsolidatedArtifactSelector.latest_cached_editorial()
_BENCH_CONSOLIDATED_SELECTOR = ConsolidatedArtifactSelector.bench_comparable()

_GB5_EXECUTION_ENVIRONMENT_RULE_ID = (
    "fi.bench.verification_identity.owner_context.v1"
)
_GB5_EXECUTION_ENVIRONMENT_PROFILE_ID = "fi.bench.runner.execution_environment.v1"


class BenchExecutionEnvironmentUnavailable(RuntimeError):
    """A runner-owned execution identity cannot be constructed from its inputs."""

    rule_id = _GB5_EXECUTION_ENVIRONMENT_RULE_ID


def _bench_typed_blocked_residual(
    exc: BaseException,
) -> tuple[str, Counter[str]] | None:
    """Project governed replay blockers into a non-crash bench status.

    The replay spine must continue to refuse an unresolved source-selection or
    timeline-precedence decision. Those refusals are already typed residuals
    in their owning phases, so the benchmark must not flatten them into a
    generic exception (or silently turn them into a score). This helper is an
    evidence-only projection: it preserves a stable blocker status and a
    rule/conflict witness while leaving replay authority untouched.
    """

    from lawvm.core.timeline_selection import VersionSelectionAmbiguityError

    if isinstance(exc, BlockingAmendmentSelectionResiduals):
        diagnostics: Counter[str] = Counter()
        for residual in exc.residuals:
            diagnostics[f"bench_blocked_residual:{residual.rule_id}"] += 1
        return _BLOCKED_RESIDUAL_STATUS, diagnostics
    if isinstance(exc, VersionSelectionAmbiguityError):
        diagnostics = Counter()
        for conflict in exc.conflicts:
            diagnostics[
                f"bench_blocked_residual:timeline.{conflict.conflict_kind}"
            ] += 1
        return _BLOCKED_RESIDUAL_STATUS, diagnostics
    return None


def _runner_repository_root() -> Path:
    """Return the repository containing this runner, not the caller's cwd."""

    return Path(__file__).resolve().parents[3]


def _runner_git_output(repository_root: Path, *arguments: str) -> bytes:
    """Run one bounded read-only Git query for the runner identity."""

    try:
        completed = subprocess.run(
            ["git", *arguments],
            cwd=repository_root,
            capture_output=True,
            check=False,
        )
    except (OSError, ValueError) as error:
        raise BenchExecutionEnvironmentUnavailable(
            f"git query could not run ({' '.join(arguments)}): {error}"
        ) from error
    if completed.returncode != 0:
        detail = completed.stderr.decode("utf-8", errors="replace").strip()[:360]
        raise BenchExecutionEnvironmentUnavailable(
            f"git query failed ({' '.join(arguments)}): {detail or 'unknown git error'}"
        )
    return completed.stdout


def _runner_lock_path(repository_root: Path, lock_path: str) -> Path:
    if type(lock_path) is not str or not lock_path.strip():
        raise BenchExecutionEnvironmentUnavailable(
            "runner lock path must be non-empty text"
        )
    candidate = Path(lock_path)
    resolved = (candidate if candidate.is_absolute() else repository_root / candidate).resolve()
    try:
        resolved.relative_to(repository_root)
    except ValueError as error:
        raise BenchExecutionEnvironmentUnavailable(
            f"runner lock path escapes repository root: {lock_path!r}"
        ) from error
    if not resolved.is_file() or resolved.is_symlink():
        raise BenchExecutionEnvironmentUnavailable(
            f"runner lock path is not a regular file: {resolved}"
        )
    return resolved


def _runner_sha256(payload: bytes) -> str:
    return f"sha256:{hashlib.sha256(payload).hexdigest()}"


def _runner_tree_root(repository_root: Path) -> str:
    """Hash the committed Git tree listing; working changes live in dirty_root."""

    return _runner_sha256(_runner_git_output(repository_root, "ls-tree", "-r", "-z", "HEAD"))


def _runner_git_commit(repository_root: Path) -> str:
    raw = _runner_git_output(repository_root, "rev-parse", "--verify", "HEAD^{commit}")
    commit = raw.decode("ascii", errors="strict").strip()
    if not commit:
        raise BenchExecutionEnvironmentUnavailable("git HEAD resolved to empty text")
    return commit


def _runner_untracked_rows(repository_root: Path) -> list[dict[str, str]]:
    raw_paths = _runner_git_output(
        repository_root,
        "ls-files",
        "--others",
        "--exclude-standard",
        "-z",
    )
    rows: list[dict[str, str]] = []
    for raw_path in raw_paths.split(b"\0"):
        if not raw_path:
            continue
        relative_path = os.fsdecode(raw_path)
        relative = Path(relative_path)
        if relative.is_absolute() or ".." in relative.parts:
            raise BenchExecutionEnvironmentUnavailable(
                f"git reported an unsafe untracked path: {relative_path!r}"
            )
        path = repository_root / relative
        if path.is_symlink():
            rows.append(
                {
                    "kind": "symlink",
                    "path": relative_path,
                    "target": os.readlink(path),
                }
            )
        elif path.is_file():
            rows.append(
                {
                    "kind": "file",
                    "path": relative_path,
                    "sha256": _runner_sha256(path.read_bytes()),
                }
            )
        else:
            raise BenchExecutionEnvironmentUnavailable(
                f"git reported an untracked non-file path: {relative_path!r}"
            )
    return sorted(rows, key=lambda row: (row["path"], row["kind"]))


def _runner_dirty_diff_root(repository_root: Path) -> str:
    diff = _runner_git_output(repository_root, "diff", "--binary", "HEAD", "--")
    rows = _runner_untracked_rows(repository_root)
    if not diff and not rows:
        return "clean"
    body = {
        "rule_id": _GB5_EXECUTION_ENVIRONMENT_RULE_ID,
        "tracked_diff_sha256": _runner_sha256(diff),
        "untracked": rows,
    }
    encoded = json.dumps(
        body,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return _runner_sha256(encoded)


def _runner_python_abi() -> str:
    configured = sysconfig.get_config_var("SOABI")
    if isinstance(configured, str) and configured.strip():
        return configured.strip()
    cache_tag = getattr(sys.implementation, "cache_tag", None)
    if isinstance(cache_tag, str) and cache_tag.strip():
        return cache_tag.strip()
    raise BenchExecutionEnvironmentUnavailable(
        "Python runtime exposes neither SOABI nor implementation cache tag"
    )


def _build_runner_execution_environment_identity(
    *,
    repository_root: Path,
    lock_path: str,
) -> ExecutionEnvironmentIdentity:
    """Construct only the execution-environment GB5 component.

    The caller must provide the repository root and lock path explicitly.  The
    function hashes the committed tree and current tracked/untracked changes;
    it never treats a display label, timestamp, or process environment as a
    source/corpus/selection identity.
    """

    if not isinstance(repository_root, Path):
        raise BenchExecutionEnvironmentUnavailable(
            "runner repository root must be a pathlib Path"
        )
    root = repository_root.resolve()
    marker = root / ".git"
    if not root.is_dir() or not (marker.is_dir() or marker.is_file()):
        raise BenchExecutionEnvironmentUnavailable(
            f"runner repository root is not a Git checkout: {root}"
        )
    lock = _runner_lock_path(root, lock_path)
    return ExecutionEnvironmentIdentity(
        repository_tree_root=_runner_tree_root(root),
        git_commit=_runner_git_commit(root),
        dirty_diff_root=_runner_dirty_diff_root(root),
        dependency_lock_root=_runner_sha256(lock.read_bytes()),
        python_abi=_runner_python_abi(),
        interpreter_implementation=sys.implementation.name,
        platform=platform.platform(aliased=True),
        environment_profile_id=_GB5_EXECUTION_ENVIRONMENT_PROFILE_ID,
    )


@dataclass(frozen=True, slots=True)
class BenchBoundaryFailure:
    """Bounded witness for a non-scoring or cache-boundary bench failure."""

    stage: str
    detail: str
    statute_id: str = ""
    rule_id: str = "lawvm_bench_boundary_failed"

    def __post_init__(self) -> None:
        object.__setattr__(self, "stage", self.stage[:100])
        object.__setattr__(self, "detail", self.detail[:400])
        object.__setattr__(self, "statute_id", self.statute_id[:200])
        object.__setattr__(self, "rule_id", self.rule_id[:120])

    def as_message(self) -> str:
        subject = f"{self.statute_id}: " if self.statute_id else ""
        return f"{subject}{self.stage}: {self.detail}"

    def to_dict(self) -> dict[str, str]:
        return {
            "rule_id": self.rule_id,
            "stage": self.stage,
            "statute": self.statute_id,
            "detail": self.detail,
        }


def _expression_lane_source_unavailable(
    error: Exception,
) -> tuple[str, Counter[str]]:
    """Classify an absent FI-SV expression as a typed source ceiling.

    The FI-SV lane is deliberately exact: a missing Swedish expression cannot
    be repaired by reusing Finnish body text.  It is therefore a legitimate
    non-scored source-unavailable row, not an exception that should be reported
    as a benchmark crash.  Keep the exact missing expression as a diagnostic
    witness so the corpus closure gap remains auditable in the sidecar.
    """

    from lawvm.finland.expression_lane import ExpressionLaneSourceMissing

    if not isinstance(error, ExpressionLaneSourceMissing):
        raise TypeError("expected ExpressionLaneSourceMissing")
    key = (
        "source_unavailable:expression_lane:"
        f"{error.language.value}:{error.statute_id}"
    )
    return "SOURCE_UNAVAILABLE", Counter({key: 1})


def _oracle_commensurability(
    master: Any,
    diagnostics: Counter[str],
    *,
    expected_language: str,
    exclude_noncommensurate: bool,
) -> tuple[str | None, Counter[str]]:
    """Join a typed replay/oracle checkpoint into the bench evidence ledger.

    The replay already carries the selected-artifact adjudication.  Reusing that
    typed carrier keeps both Finland expression lanes from independently
    re-reading metadata (and from turning a cache miss into a crash).  The
    caller chooses whether a non-commensurate checkpoint excludes the score:
    Swedish comparison currently does; Finnish scoring retains its historical
    score while persisting the proof/status join in the manifest.
    """

    source_adjudication = getattr(master, "source_adjudication", None)
    commensurability = getattr(source_adjudication, "commensurability", None)
    if commensurability is not None:
        language = str(getattr(commensurability, "language", "") or "").strip().lower()
        if language and language != expected_language:
            merged = Counter(diagnostics)
            merged["oracle_commensurability:LANGUAGE_MISMATCH"] += 1
            merged["oracle_commensurability:NO_COMMENSURATE_ORACLE"] += 1
            if exclude_noncommensurate:
                return "NO_COMMENSURATE_ORACLE", merged
            return None, merged
        raw_status = getattr(commensurability, "status", "")
        status = str(getattr(raw_status, "value", raw_status) or "").strip()
        if language == "sv" and status:
            merged = Counter(diagnostics)
            merged[f"oracle_commensurability:{status}"] += 1
            proof = getattr(commensurability, "checkpoint_proof", None)
            proof_id = str(getattr(proof, "proof_id", "") or "").strip()
            if proof_id:
                merged[f"oracle_checkpoint_proof:{proof_id}"] += 1
            merged["oracle_suspect"] += 1
            if status in _ORACLE_NONCOMMENSURABLE_STATUSES:
                if not exclude_noncommensurate:
                    return None, merged
                return status, merged
            # An exact typed checkpoint is evidence, not a warning. Preserve
            # its proof ID in the diagnostic ledger while keeping the score.
            merged["oracle_suspect"] -= 1
            if merged["oracle_suspect"] <= 0:
                del merged["oracle_suspect"]
            return None, merged
        if status:
            merged = Counter(diagnostics)
            merged[f"oracle_commensurability:{status}"] += 1
            proof = getattr(commensurability, "checkpoint_proof", None)
            proof_id = str(getattr(proof, "proof_id", "") or "").strip()
            if proof_id:
                merged[f"oracle_checkpoint_proof:{proof_id}"] += 1
            if status in _ORACLE_NONCOMMENSURABLE_STATUSES and exclude_noncommensurate:
                return status, merged
            return None, merged
    suspect = str(getattr(source_adjudication, "oracle_suspect", "") or "").strip()
    if source_adjudication is not None and not suspect:
        # A production SV replay owns a typed commensurability carrier.  If a
        # legacy/product-skipped path omits it, the checkpoint is unproved and
        # must not fall through to a Finnish-style score.  Keep compatibility
        # with small test doubles that have no source-adjudication surface at
        # all; those are not a production replay result.
        merged = Counter(diagnostics)
        merged["oracle_commensurability:NO_COMMENSURATE_ORACLE"] += 1
        return "NO_COMMENSURATE_ORACLE", merged
    if not suspect:
        return None, diagnostics
    merged = Counter(diagnostics)
    merged["oracle_commensurability:ORACLE_STALE"] += 1
    merged["oracle_suspect"] += 1
    if exclude_noncommensurate:
        return _ORACLE_STALE_DIAGNOSIS, merged
    return None, merged


def _sv_oracle_commensurability(
    master: Any,
    diagnostics: Counter[str],
) -> tuple[str | None, Counter[str]]:
    """Return the non-scored SV status when replay and oracle are not commensurate."""

    return _oracle_commensurability(
        master,
        diagnostics,
        expected_language="sv",
        exclude_noncommensurate=True,
    )


def _fi_oracle_commensurability(
    master: Any,
    diagnostics: Counter[str],
) -> tuple[str | None, Counter[str]]:
    """Join FI checkpoint evidence without changing the FI score denominator."""

    return _oracle_commensurability(
        master,
        diagnostics,
        expected_language="fi",
        exclude_noncommensurate=False,
    )


def _sv_terminal_coverage(
    master: Any,
    diagnostics: Counter[str],
    *,
    coverage_out: list[FiSvEffectTerminalCoverage] | None = None,
) -> tuple[str | None, Counter[str]]:
    """Require the typed FI→SV effect occurrence proof before scoring.

    The terminal account is evidence only; this helper never changes replay.
    It prevents a comparator from treating an incomplete source-effect
    partition as a valid text score.  A small non-production test double may
    omit ``products`` entirely, in which case the helper leaves the old
    adapter contract intact.
    """

    products = getattr(master, "products", None)
    if products is None or not hasattr(products, "fi_sv_effect_terminal_coverage"):
        return None, diagnostics
    coverage = getattr(products, "fi_sv_effect_terminal_coverage", None)
    merged = Counter(diagnostics)
    if coverage is None:
        merged["fi_sv_terminal_coverage:missing"] += 1
        return "NO_TRUTH", merged
    if type(coverage) is not FiSvEffectTerminalCoverage:
        raise TypeError(
            "SV replay products carried a non-typed terminal-coverage value"
        )
    if coverage_out is not None:
        coverage_out.append(coverage)
    status_key = f"fi_sv_terminal_coverage:{'complete' if coverage.complete else 'incomplete'}"
    if not merged[status_key]:
        merged[status_key] += 1
    for status, count in coverage.status_counts:
        merged[f"fi_sv_terminal_status:{status.value}"] += count
    if coverage.complete:
        return None, merged
    for field_name in (
        "duplicate_source_keys",
        "duplicate_terminal_keys",
        "missing_source_keys",
    ):
        count = len(getattr(coverage, field_name))
        if count:
            merged[f"fi_sv_terminal_coverage_gap:{field_name}"] += count
    if coverage.duplicate_audit_count:
        merged["fi_sv_terminal_coverage_gap:duplicate_audit_count"] += (
            coverage.duplicate_audit_count
        )
    return "NO_TRUTH", merged


def _format_error_for_display(similarity: float, unit_status: str) -> str:
    if similarity >= 0:
        return f"{(1 - similarity) * 100:.2f}%"
    if unit_status in _NONSCORED_STATUSES:
        return "n/a"
    return "ERR"


def _format_similarity_for_csv(similarity: float, unit_status: str) -> str:
    if similarity >= 0:
        return f"{similarity:.6f}"
    if unit_status in _NONSCORED_STATUSES:
        return unit_status
    return "ERR"


def _format_bench_warning_summary(diagnostics: Counter[str]) -> str:
    return format_tiered_bench_warning_summary(diagnostics)


def _summarize_bench_replay_result_diagnostics(master: Any, captured_counts: Counter[str]) -> Counter[str]:
    """Merge captured warnings with typed replay evidence that bench otherwise drops."""
    return merge_bench_diagnostic_counts(captured_counts, enrich_bench_finding_counts(master))


def _merge_bench_structural_diagnostics(diagnostics: Counter[str], event_counts: dict[str, int]) -> Counter[str]:
    """Attach structural-diff event families to the persisted bench diagnostics."""
    merged = Counter(diagnostics)
    for kind, count in event_counts.items():
        if count:
            merged[f"structural:{kind}"] += count
    return merged


def _summarize_bench_warning_diagnostics(
    stdout_text: str,
    stderr_text: str,
    caught_warnings: list[py_warnings.WarningMessage],
) -> Counter[str]:
    counts: Counter[str] = Counter()

    def _add(kind: str) -> None:
        counts[kind] += 1

    for text in (stdout_text, stderr_text):
        for raw_line in text.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            if "COVERAGE.HIGH_UNCOVERED_BODY_DEGRADED" in line:
                _add("coverage_degraded")
            elif "WARNING tree invariant:" in line:
                _add("tree_invariant")
            elif "WARNING text duplication:" in line:
                _add("text_duplication")
            elif "WARNING source pathology:" in line:
                _add("source_pathology")
            elif "WARNING timeline invariant:" in line:
                _add("timeline_invariant")
            elif "WARNING product invariant:" in line:
                _add("product_invariant")
            elif "WARNING oracle suspect:" in line:
                _add("oracle_suspect")
            elif "WARNING" in line:
                _add("warning_other")

    for warning in caught_warnings:
        message = str(warning.message)
        if "empty same-day temporal interval" in message:
            _add("same_day_empty_interval")
        else:
            _add(warning.category.__name__.lower())

    return counts


def _bench_should_allocate_replay_meta(*, quiet: bool, diagnostic_replay: bool) -> bool:
    """Timeline invariant hook needs a live replay_meta_out dict to arm itself."""
    return (
        fi_timeline_invariants_opt_in_enabled()
        or fi_bench_timeline_invariants_enabled(diagnostic_replay=diagnostic_replay)
        or fi_bench_timeline_invariants_enabled(diagnostic_replay=not quiet)
    )


def _bench_replay_sinks(*, quiet: bool, diagnostic_replay: bool) -> ReplayXmlSinks | None:
    if not _bench_should_allocate_replay_meta(quiet=quiet, diagnostic_replay=diagnostic_replay):
        return None
    return ReplayXmlSinks(replay_meta_out={})


def _run_replay_with_bench_warning_capture(
    sid: str,
    *,
    mode: Literal["official_consolidation", "legal_pit"],
    diagnostic_replay: bool,
    replay_kwargs: dict[str, Any],
    lang: str = "fi",
) -> tuple[Any, Counter[str]]:
    unexpected_keys = set(replay_kwargs) - {
        "quiet",
        "build_full_products",
        "include_attachment_supplements",
        "oracle_selector",
        "as_of",
    }
    if unexpected_keys:
        raise TypeError(f"unexpected bench replay kwargs: {sorted(unexpected_keys)}")
    quiet = bool(replay_kwargs.get("quiet", False))
    expression_lane = None
    if lang == "sv":
        from lawvm.finland.expression_lane import FinlandExpressionLane
        from lawvm.finland.language import FinlandExpressionLanguage

        expression_lane = FinlandExpressionLane.fi_johtolause_payload_body(
            payload_language=FinlandExpressionLanguage.SV
        )
    elif lang != "fi":
        raise ValueError(f"unsupported Finland bench expression language {lang!r}")
    request = ReplayXmlRequest(
        parent_id=sid,
        mode=mode,
        quiet=quiet,
        build_full_products=bool(replay_kwargs.get("build_full_products", True)),
        include_attachment_supplements=bool(
            replay_kwargs.get("include_attachment_supplements", True)
        ),
        as_of=str(replay_kwargs.get("as_of") or "").strip(),
        oracle_selector=replay_kwargs.get("oracle_selector"),
        expression_lane=expression_lane,
    )
    timeline_env = "LAWVM_FI_ENABLE_TIMELINE_INVARIANTS"
    prev_timeline_env = os.environ.get(timeline_env)
    if fi_bench_timeline_invariants_enabled(diagnostic_replay=diagnostic_replay):
        os.environ[timeline_env] = "1"
    sinks = _bench_replay_sinks(quiet=quiet, diagnostic_replay=diagnostic_replay)
    stdout_buf = io.StringIO()
    stderr_buf = io.StringIO()
    try:
        with py_warnings.catch_warnings(record=True) as caught:
            py_warnings.simplefilter("always")
            with redirect_stdout(stdout_buf), redirect_stderr(stderr_buf):
                master = call_replay_xml(replay_xml, request=request, sinks=sinks)
    finally:
        if prev_timeline_env is None:
            os.environ.pop(timeline_env, None)
        else:
            os.environ[timeline_env] = prev_timeline_env
    warning_counts = _summarize_bench_warning_diagnostics(
        stdout_buf.getvalue(),
        stderr_buf.getvalue(),
        list(caught),
    )
    return master, _summarize_bench_replay_result_diagnostics(master, warning_counts)


def _filter_by_amend_count(
    corpus: list[tuple[int, str]],
    min_amend: int | None = None,
    max_amend: int | None = None,
) -> list[tuple[int, str]]:
    """Filter corpus by amendment count (first element of each tuple)."""
    result = [
        (c, sid) for c, sid in corpus if (min_amend is None or c >= min_amend) and (max_amend is None or c <= max_amend)
    ]
    skipped = len(corpus) - len(result)
    if max_amend == 0:
        label = "--filter-zero-amend"
    elif min_amend and min_amend > 0:
        label = "--filter-nonzero-amend"
    else:
        label = "--filter-amend-count"
    print(f"  {label}: {len(result)} kept, {skipped} excluded")
    return result


def _filter_by_decade(corpus: list[tuple[int, str]], decade: str) -> list[tuple[int, str]]:
    """Keep only statutes whose enactment year falls in the given decade string.

    decade: '1980s', '1990s', '2000s', etc.
    """
    result = [(c, sid) for c, sid in corpus if _decade(sid) == decade]
    skipped = len(corpus) - len(result)
    print(f"  --filter-decade {decade}: {len(result)} kept, {skipped} excluded")
    return result


def _repeal_fraction(data: bytes) -> float:
    """Fraction of <section> elements in oracle XML that contain kumottu attributions."""
    n_sections = data.count(b"<section")
    if n_sections == 0:
        return 0.0
    return min(1.0, count_kumottu_bytes(data) / n_sections)


def _is_empty_oracle(data: bytes) -> bool:
    """Return True if oracle looks silently-emptied (few sections, no kumottu, small body)."""
    import re as _re

    n_sections = data.count(b"<section")
    if n_sections > _EMPTY_MAX_SECTIONS:
        return False
    if count_kumottu_bytes(data) > 0:
        return False  # kumottu-annotated → use --filter-repealed for those
    body = _re.sub(rb"<[^>]+>", b" ", data).strip()
    return len(body) < _EMPTY_MAX_BYTES


def _apply_corpus_filters(
    corpus: list[tuple[int, str]],
    filter_live: bool,
    filter_repealed: bool,
    filter_empty: bool = False,
    repealed_threshold: float = _REPEALED_THRESHOLD,
    lang: str = "fi",
) -> list[tuple[int, str]]:
    """Apply --filter-live, --filter-repealed, and/or --filter-empty in a single ZIP pass.

    filter_live:     skip statutes whose latest oracle is contentAbsent.
    filter_repealed: skip statutes where ≥threshold fraction of <section>
                     elements contain kumottu attributions (L:lla / A:lla) —
                     i.e. mostly-repealed statutes whose oracle is repeal annotations.
    filter_empty:    skip statutes where oracle has ≤3 sections, 0 kumottu, <2000
                     bytes of body text (silently-emptied — Finlex deleted sections
                     without kumottu annotations).
    """
    if not filter_live and not filter_repealed and not filter_empty:
        return corpus

    labels = []
    if filter_live:
        labels.append("--filter-live")
    if filter_repealed:
        labels.append(f"--filter-repealed (≥{repealed_threshold:.0%} kumottu)")
    if filter_empty:
        labels.append("--filter-empty (≤3sec/0kumottu/<2000b)")
    print(f"Filtering {len(corpus)} statutes ({', '.join(labels)})...")

    result: list[tuple[int, str]] = []
    skipped_absent: list[str] = []
    skipped_repealed: list[str] = []
    skipped_empty: list[str] = []
    total = len(corpus)

    try:
        for i, (count, sid) in enumerate(corpus, 1):
            data = get_ground_truth_bytes(
                sid,
                selector=_BENCH_CONSOLIDATED_SELECTOR,
                lang=lang,
            )
            if data is None:
                if filter_live:
                    skipped_absent.append(sid)
                else:
                    result.append((count, sid))
                continue

            if filter_live and _CONTENT_ABSENT_BYTES in data:
                skipped_absent.append(sid)
                continue

            if filter_repealed and _repeal_fraction(data) >= repealed_threshold:
                skipped_repealed.append(sid)
                continue

            if filter_empty and _is_empty_oracle(data):
                skipped_empty.append(sid)
                continue

            result.append((count, sid))
            if i % 500 == 0:
                print(
                    f"  {i}/{total}: kept={len(result)} "
                    f"absent={len(skipped_absent)} repealed={len(skipped_repealed)} "
                    f"empty={len(skipped_empty)}",
                    flush=True,
                )
    except Exception as e:
        print(f"ERROR in _apply_corpus_filters: {e}", file=sys.stderr)
        raise

    if skipped_absent:
        print(f"  Absent (contentAbsent): {len(skipped_absent)}  e.g. {skipped_absent[:3]}")
    if skipped_repealed:
        print(f"  Repealed (≥{repealed_threshold:.0%} kumottu): {len(skipped_repealed)}  e.g. {skipped_repealed[:3]}")
    if skipped_empty:
        print(f"  Empty (silently emptied): {len(skipped_empty)}  e.g. {skipped_empty[:3]}")
    print(f"  Kept: {len(result)}/{total}")
    return result


# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------


def _data_dir() -> Path:
    """LawVM/data/ — sibling of src/."""
    here = Path(__file__).resolve()
    # src/lawvm/tools/bench.py → src/lawvm/tools → src/lawvm → src → LawVM
    return here.parent.parent.parent.parent / "data"


def _history_path() -> Path:
    return _data_dir() / "benchmark_history.csv"


def _runs_dir() -> Path:
    d = _data_dir() / "bench_runs"
    d.mkdir(parents=True, exist_ok=True)
    return d


_RUNTIME_SECONDS_RE = re.compile(r"^(?:0|[1-9][0-9]*)(?:\.[0-9]+)?$")
_DEFAULT_REPLAY_RUNTIME_LIMIT_SECONDS = 10.0
# Historical bench directories contain thousands of multi-megabyte evidence
# surfaces.  Scheduling must never parse the entire archive on every run: a
# bounded newest-history window is sufficient evidence, and cold/absent rows
# retain the deterministic amendment-count proxy.  The per-process cache below
# also prevents the execution-order and heavy-lane passes from loading the same
# JSON twice.
_RUNTIME_ESTIMATE_SCAN_LIMIT = 64


def _runtime_history_signature(runs_dir: Path) -> tuple[str, int, int]:
    """Return a cheap invalidation key for the newest benchmark CSV."""

    paths = sorted(path for path in runs_dir.glob("*.csv") if path.is_file())
    if not paths:
        return ("", 0, 0)
    newest = paths[-1]
    try:
        stat = newest.stat()
    except OSError:
        return (newest.name, 0, 0)
    return (newest.name, stat.st_size, stat.st_mtime_ns)


@dataclass(frozen=True, slots=True)
class ReplayRuntimeViolation:
    """One scored row that breached the replay-only runtime budget."""

    statute_id: str
    elapsed_seconds: float
    limit_seconds: float


@dataclass(frozen=True, slots=True)
class ReplayRuntimeBudgetDecision:
    """Exact per-run disposition of every replay-runtime violation."""

    violations: tuple[ReplayRuntimeViolation, ...]
    overridden_violations: tuple[ReplayRuntimeViolation, ...]
    blocking_violations: tuple[ReplayRuntimeViolation, ...]

    @property
    def gate_status(self) -> Literal["pass", "overridden", "failed"]:
        if self.blocking_violations:
            return "failed"
        if self.overridden_violations:
            return "overridden"
        return "pass"


@lru_cache(maxsize=8)
def _load_runtime_estimates_cached(
    mode: Literal["official_consolidation", "legal_pit"],
    runs_dir_text: str,
    _latest_signature: tuple[str, int, int],
) -> tuple[tuple[str, float], ...]:
    """Load the newest compatible per-statute runtime projection.

    This is scheduling evidence only: it never affects scoring, replay, or the
    saved result order.  A prior benchmark CSV is the only accepted source;
    malformed/non-benchmark rows are ignored, and callers fall back to the
    amendment-count proxy when a statute has no history.
    """

    runs_dir = Path(runs_dir_text)
    paths = sorted(
        (
            path
            for path in runs_dir.glob("*.csv")
            if path.is_file()
        ),
        # mtime is only a deterministic tie-break.  A copied/touched old run
        # must not become the scheduling authority; the evidence timestamp is
        # the run's semantic order below.
        key=lambda path: path.name,
    )
    candidates: list[tuple[str, Path]] = []
    # Only the newest bounded window is admissible scheduling evidence.  The
    # scorer remains independent of this optimization; missing history simply
    # uses the amendment-count order proxy.
    for path in paths[-_RUNTIME_ESTIMATE_SCAN_LIMIT:]:
        evidence_path = path.with_suffix(".evidence.json")
        if not evidence_path.exists():
            continue
        try:
            with evidence_path.open(encoding="utf-8") as handle:
                evidence = json.load(handle)
        except (OSError, json.JSONDecodeError):
            continue
        evidence_filters = evidence.get("filters") if isinstance(evidence, dict) else None
        evidence_mode = evidence_filters.get("mode") if isinstance(evidence_filters, dict) else None
        if evidence_mode == mode:
            evidence_detail = evidence.get("detail") if isinstance(evidence, dict) else None
            evidence_timestamp = (
                evidence_detail.get("timestamp")
                if isinstance(evidence_detail, dict)
                else None
            )
            if not evidence_timestamp and isinstance(evidence, dict):
                evidence_timestamp = evidence.get("timestamp")
            if not isinstance(evidence_timestamp, str) or not evidence_timestamp.strip():
                # Current run evidence always has a timestamp.  Unknown
                # provenance is not safe scheduling evidence.
                continue
            candidates.append((evidence_timestamp, path))
    candidates.sort(key=lambda item: (item[0], item[1].name), reverse=True)
    estimates: dict[str, float] = {}
    for _timestamp, path in candidates:
        try:
            handle = path.open(newline="", encoding="utf-8")
        except OSError:
            continue
        with handle:
            reader = csv.DictReader(handle)
            if not reader.fieldnames or not {
                "statute_id",
                "similarity",
                "status",
                "elapsed_s",
            }.issubset(reader.fieldnames):
                continue
            timing_column = (
                "replay_elapsed_s"
                if "replay_elapsed_s" in reader.fieldnames
                else "elapsed_s"
            )
            for row in reader:
                sid = (row.get("statute_id") or "").strip()
                status = (row.get("status") or "").strip()
                raw_elapsed = (row.get(timing_column) or "").strip()
                if status != "OK" or not sid or not _RUNTIME_SECONDS_RE.fullmatch(raw_elapsed):
                    continue
                parsed_elapsed = float(raw_elapsed)
                if not math.isfinite(parsed_elapsed) or parsed_elapsed < 0:
                    continue
                if sid not in estimates:
                    estimates[sid] = parsed_elapsed
    return tuple(sorted(estimates.items()))


def _load_runtime_estimates(
    *, mode: Literal["official_consolidation", "legal_pit"]
) -> dict[str, float]:
    """Load bounded, cached scheduling evidence for one benchmark mode."""

    runs_dir = _runs_dir()
    signature = _runtime_history_signature(runs_dir)
    return dict(
        _load_runtime_estimates_cached(
            mode,
            str(runs_dir),
            signature,
        )
    )


def _benchmark_execution_order(
    corpus: list[tuple[int, str]],
    *,
    mode: Literal["official_consolidation", "legal_pit"],
) -> list[tuple[int, tuple[int, str]]]:
    """Order work longest-first while preserving the caller's result indices.

    Historical elapsed time is the primary estimate.  Statutes absent from a
    prior run use amendment count as the explicit conservative proxy, retaining
    the old deterministic order for a cold corpus.  The original index is the
    final tie-break, so scheduling cannot change result ordering or semantics.
    """

    estimates = _load_runtime_estimates(mode=mode)
    return sorted(
        enumerate(corpus),
        key=lambda item: (
            0 if item[1][1] in estimates else 1,
            -(estimates.get(item[1][1], float(item[1][0]))),
            item[0],
        ),
    )


def _split_benchmark_lanes(
    corpus_indexed: list[tuple[int, tuple[int, str]]],
    *,
    mode: Literal["official_consolidation", "legal_pit"],
    workers: int,
) -> tuple[list[tuple[int, tuple[int, str]]], list[tuple[int, tuple[int, str]]]]:
    """Separate historically heavy rows from the bounded parallel lane.

    The historical estimate is only a scheduling signal.  It never changes
    scoring, authority, or the hard replay gate.  Rows at or above the
    conservative 8s threshold run one-at-a-time in the parent process; all
    other rows retain the requested worker pool.  Unknown rows stay parallel
    so a cold benchmark does not become accidentally serial.
    """

    if workers <= 1:
        return [], corpus_indexed
    estimates = _load_runtime_estimates(mode=mode)
    if not estimates:
        return [], corpus_indexed

    serialized: list[tuple[int, tuple[int, str]]] = []
    parallel: list[tuple[int, tuple[int, str]]] = []
    for indexed_item in corpus_indexed:
        _original_index, (_count, sid) = indexed_item
        estimate = estimates.get(sid)
        if (
            estimate is not None
            and math.isfinite(estimate)
            and estimate >= _FI_REPLAY_SERIALIZATION_THRESHOLD_SECONDS
        ):
            serialized.append(indexed_item)
        else:
            parallel.append(indexed_item)
    return serialized, parallel


def _replay_runtime_budget_violations(
    results: list[tuple[int, str, float, str, float]],
    *,
    replay_elapsed: Mapping[str, float],
) -> list[ReplayRuntimeViolation]:
    """Return rows over the hard runtime budget, including unapproved slow rows."""

    violations: list[ReplayRuntimeViolation] = []
    for _count, sid, _similarity, status, _elapsed in results:
        measured = replay_elapsed.get(sid)
        if measured is None:
            if status in _NONSCORED_STATUSES:
                continue
            violations.append(
                ReplayRuntimeViolation(
                    statute_id=sid,
                    elapsed_seconds=float("inf"),
                    limit_seconds=_DEFAULT_REPLAY_RUNTIME_LIMIT_SECONDS,
                )
            )
            continue
        if not math.isfinite(measured) or measured < 0:
            violations.append(
                ReplayRuntimeViolation(
                    statute_id=sid,
                    elapsed_seconds=float("inf"),
                    limit_seconds=_DEFAULT_REPLAY_RUNTIME_LIMIT_SECONDS,
                )
            )
            continue
        if measured > _DEFAULT_REPLAY_RUNTIME_LIMIT_SECONDS:
            violations.append(
                ReplayRuntimeViolation(
                    statute_id=sid,
                    elapsed_seconds=measured,
                    limit_seconds=_DEFAULT_REPLAY_RUNTIME_LIMIT_SECONDS,
                )
            )
    return sorted(
        violations,
        key=lambda row: (-row.elapsed_seconds, row.statute_id),
    )


def _enforce_replay_runtime_budget(
    decision: ReplayRuntimeBudgetDecision,
    *,
    slow_replay_justification: str = "",
) -> None:
    if not decision.violations:
        return
    if not decision.blocking_violations:
        print(
            "\nPERFORMANCE GATE OVERRIDDEN for exact statute IDs after "
            "explicit investigation: "
            f"{slow_replay_justification}",
            file=sys.stderr,
        )
        for violation in decision.overridden_violations:
            print(
                f"  {violation.statute_id}: {violation.elapsed_seconds:.2f}s "
                f"> {violation.limit_seconds:.2f}s",
                file=sys.stderr,
            )
        return
    print(
        "\nPERFORMANCE GATE FAILED: replay rows exceeded the default "
        f"{_DEFAULT_REPLAY_RUNTIME_LIMIT_SECONDS:g}s budget. "
        "Profile and fix each row before recording an exception.",
        file=sys.stderr,
    )
    for violation in decision.blocking_violations:
        print(
            f"  {violation.statute_id}: {violation.elapsed_seconds:.2f}s "
            f"> {violation.limit_seconds:.2f}s",
            file=sys.stderr,
        )
    raise SystemExit(2)


def _replay_runtime_budget_decision(
    results: list[tuple[int, str, float, str, float]],
    *,
    replay_elapsed: Mapping[str, float],
    allowed_slow_statute_ids: tuple[str, ...] = (),
) -> ReplayRuntimeBudgetDecision:
    """Partition measured violations by the exact per-run investigated set."""

    violations = tuple(
        _replay_runtime_budget_violations(
            results,
            replay_elapsed=replay_elapsed,
        )
    )
    allowed = frozenset(allowed_slow_statute_ids)
    overridden = tuple(
        violation
        for violation in violations
        if violation.statute_id in allowed
        and math.isfinite(violation.elapsed_seconds)
    )
    blocking = tuple(
        violation
        for violation in violations
        if violation.statute_id not in allowed
        or not math.isfinite(violation.elapsed_seconds)
    )
    return ReplayRuntimeBudgetDecision(
        violations=violations,
        overridden_violations=overridden,
        blocking_violations=blocking,
    )


# ---------------------------------------------------------------------------
# Scoring (mirror of batch_test.py)
# ---------------------------------------------------------------------------


def _normalize(t: str) -> str:
    # Broader editorial cleanup: call the concrete FI normalizer directly, since
    # the generic registry signature is (str) -> str and does not expose the
    # strip_editorial flag.
    return normalize_finlex_oracle_comparison_text(t, strip_editorial=True)


_CLEAN_RE = compile_classifier_regex(
    r"[^a-z0-9äöå]",
    classifier_id="tools.bench.clean",
    enable_prefilter=False,
)
_BENCH_ADDRESS_TOKEN_RE = compile_classifier_regex(
    r"^(?P<kind>[A-Za-z]+):(?P<label>.*)$",
    classifier_id="tools.bench.address_token",
    enable_prefilter=True,
)


def _clean(t: str) -> str:
    return _CLEAN_RE.sub("", _normalize(t).lower())


def _clean_pre_normalized_oracle(t: str) -> str:
    """Clean oracle text returned by get_ground_truth without re-running FI projection rules."""
    return _CLEAN_RE.sub("", strip_editorial_annotations(t).lower())


def _clean_oracle_section_text(t: str, *, lang: str = "fi") -> str:
    # ``lang`` selects the authentic expression, not a different jurisdiction
    # frontend.  FI and SV therefore share Finland's canonical oracle cleanup;
    # the language-specific source/oracle bytes are selected at the call site.
    del lang  # FI and SV share Finland's canonical comparison normalizer.
    return finlex_oracle_relayout_text_key(t)


def _bench_oracle_tree(
    sid: str, *, lang: str
) -> etree._Element | None:
    """Read one language-specific oracle and project its structure for FI code."""

    root = get_ground_truth_tree(
        sid,
        selector=_BENCH_CONSOLIDATED_SELECTOR,
        lang=lang,
    )
    if root is None or lang != "sv":
        return root
    # Register Swedish-owned oracle presentation recognizers at the frontend
    # seam.  The shared semantic projector remains language-neutral; it only
    # dispatches using the explicit jurisdiction below.
    importlib.import_module("lawvm.sweden.inline_repeal_stub")
    # Swedish chapter/part markers are source syntax, not a second address
    # grammar.  Reuse the explicit expression lane's structural projection so
    # section-key comparison remains on the ordinary Finland code path.
    from lawvm.finland.expression_lane import FinlandExpressionLane
    from lawvm.finland.language import FinlandExpressionLanguage

    lane = FinlandExpressionLane.fi_johtolause_payload_body(
        payload_language=FinlandExpressionLanguage.SV
    )
    return lane.normalized_payload_tree(etree.tostring(root, encoding="utf-8"))


def _comparison_ir(master: Any) -> Any:
    return comparison_ir_for_pit(master, query_type="in_force")


def _comparison_text(master: Any) -> str:
    return _serialize_ir_text(_comparison_ir(master))


def _levenshtein_comparison_text(master: Any) -> str:
    """Return the historical full replay text used by FI Levenshtein scoring.

    Structural scoring uses ``_comparison_ir`` so inactive PIT sections do not
    count as live legal structure.  The secondary full-text Levenshtein metric is
    a broad replay/oracle sanity check and historically compared the replay
    serializer against the consolidated oracle text.  Keep that surface stable:
    materialized/PIT projection can intentionally omit inactive context that the
    consolidated oracle text still carries, which makes the secondary metric
    measure projection policy rather than text replay agreement.
    """

    serialize_text = getattr(master, "serialize_text", None)
    if callable(serialize_text):
        return str(serialize_text())
    return _comparison_text(master)


def _levenshtein_ratio(left: str, right: str) -> float:
    """Return the same normalized indel similarity as ``python-Levenshtein.ratio``."""

    return float(_RapidFuzzIndel.normalized_similarity(left, right))


def _lev_sim_fast(sid: str, master: Any, *, lang: str = "fi") -> float:
    """Full-text Levenshtein similarity — secondary metric alongside structural score.

    Reuses the already-replayed master to avoid a second replay call.
    Returns -1.0 on any error.
    """
    try:
        c_res = _clean(_levenshtein_comparison_text(master))
        c_truth = _clean_pre_normalized_oracle(
            get_ground_truth(
                sid,
                selector=_BENCH_CONSOLIDATED_SELECTOR,
                lang=lang,
            )
        )
        if not c_truth:
            return -1.0
        return _levenshtein_ratio(c_res, c_truth)
    except Exception as exc:
        failure = BenchBoundaryFailure(
            stage="levenshtein_metric",
            statute_id=sid,
            detail=f"{type(exc).__name__}: {exc}",
            rule_id="lawvm_bench_levenshtein_failed",
        )
        py_warnings.warn(failure.as_message(), RuntimeWarning, stacklevel=2)
        return -1.0


def _is_oracle_crossheading_only(sd: dict[str, Any], events: list[dict[str, Any]]) -> bool:
    """Return True when a section's only diffs are crossHeading heading facets.

    Replay correctly hoists ``crossHeading`` elements as section heading facets
    while the oracle (Finlex consolidated) drops them.  These are oracle
    deficiencies, not replay bugs — scoring them as errors misleads the metric.

    Note: ``sd["text"]`` may be 1 here because ``diff_semantic_trees`` counts
    a missing heading facet as both an event *and* a text diff.  That counts
    the same oracle deficiency twice, so we exclude ``text`` from the guard
    condition and rely on the events list alone.
    """
    if sd.get("structural", 0) or sd.get("label", 0):
        return False
    if not events:
        return False
    return all(
        e.get("kind") == "facet_removed" and e.get("facet_kind") == "heading"
        for e in events
    )


_DIGIT_PREFIX_RE = compile_classifier_regex(
    r"^\d+[a-z]?\)\s+",
    classifier_id="tools.bench.digit_prefix",
    enable_prefilter=False,
)


def _is_digit_renesting_mismatch(sd: dict[str, Any], events: list[dict[str, Any]]) -> bool:
    """Return True when a section's diff is entirely from flat→merged digit renesting.

    The Finland parser normalises flat digit-item subsections (intro ending with
    ``:`` followed by ``N)``-prefixed siblings) into a single merged subsection
    with an intro facet and paragraph children.  Some oracle versions keep the
    original flat encoding (each numbered item in its own ``<subsection>``).
    When ALL text content is identical — just arranged differently — penalising
    the section is a false positive.

    Detection signature:
    - Has ``facet_removed(facet_kind='intro')`` — LawVM produced a johdanto
    - Has ``unit_missing_right(unit_kind='item')`` — LawVM's paragraph children
    - Has ``unit_missing_left(unit_kind='subsection')`` — oracle's flat siblings
    - No label changes
    - All event kinds are from the expected renesting set
    - After stripping ``N)`` prefixes from oracle texts, left and right text
      sets are identical (same content, different encoding)
    """
    if sd.get("label", 0):
        return False
    if not events:
        return False

    allowed_kinds = {
        "facet_removed",
        "unit_missing_right",
        "unit_missing_left",
        "wording_text_changed",
    }
    if not all(e.get("kind") in allowed_kinds for e in events):
        return False

    has_intro_removed = any(
        e.get("kind") == "facet_removed" and e.get("facet_kind") == "intro"
        for e in events
    )
    has_item_missing_right = any(
        e.get("kind") == "unit_missing_right" and e.get("unit_kind") == "item"
        for e in events
    )
    has_subsection_missing_left = any(
        e.get("kind") == "unit_missing_left" and e.get("unit_kind") == "subsection"
        for e in events
    )
    if not (has_intro_removed and has_item_missing_right and has_subsection_missing_left):
        return False

    # Verify text content is identical (modulo "N) " prefix on oracle flat items).
    # Collect all text fragments from each side, then check they form equal sets.
    left_texts: set[str] = set()
    right_texts: set[str] = set()

    def _strip_digit(t: str) -> str:
        return _DIGIT_PREFIX_RE.sub("", t, count=1)

    for e in events:
        kind = e.get("kind")
        lt = (e.get("left_text") or "").strip()
        rt = (e.get("right_text") or "").strip()
        if kind == "facet_removed" and e.get("facet_kind") == "intro":
            if lt:
                left_texts.add(lt)
        elif kind == "unit_missing_right":
            if lt:
                left_texts.add(lt)
        elif kind == "unit_missing_left":
            if rt:
                right_texts.add(_strip_digit(rt))
        elif kind == "wording_text_changed":
            if lt:
                left_texts.add(lt)
            if rt:
                right_texts.add(_strip_digit(rt))

    return bool(left_texts) and left_texts == right_texts


_TEXT_ONLY_EVENT_KINDS = {"wording_text_changed", "heading_text_changed", "intro_text_changed"}
_LINEBREAK_HYPHEN_RE = compile_classifier_regex(
    r"(?<=[^\W\d_])-\s+(?=[^\W\d_])",
    classifier_id="tools.bench.linebreak_hyphen",
    enable_prefilter=False,
)


def _is_wording_whitespace_only_diff(sd: dict[str, Any], events: list[dict[str, Any]]) -> bool:
    """Return True when a section's diff consists entirely of whitespace-only text changes.

    Detects OCR-era source pathology: words fused together in old scanned source
    (e.g. 'kuolemansyynselvittämiseksi') that the oracle editorially corrected
    ('kuolemansyyn selvittämiseksi').  After removing all spaces the texts are
    identical, so the actual content is the same.

    Also handles ``heading_text_changed`` events where OCR run-together words appear
    in the heading facet (e.g. 'kustannustenkorvaaminen' → 'kustannusten korvaaminen').
    For headings, trailing periods and spaces are stripped before the space-removal
    comparison, matching ``_normalize_heading_for_diff`` semantics in semantic/diff.py.

    Safety invariants:
    - No structural or label differences are present.
    - Every event is ``wording_text_changed`` or ``heading_text_changed``.
    - For every event, both left and right texts are non-empty, and they are
      equal after normalisation (space removal; trailing period strip for headings).
    """
    if sd.get("label", 0) or sd.get("structural", 0):
        return False
    if not events:
        return False
    if not all(e.get("kind") in _TEXT_ONLY_EVENT_KINDS for e in events):
        return False
    for e in events:
        lt = e.get("left_text") or ""
        rt = e.get("right_text") or ""
        if e.get("kind") == "heading_text_changed":
            lt = lt.rstrip(". ")
            rt = rt.rstrip(". ")
        lt = lt.replace(" ", "")
        rt = rt.replace(" ", "")
        if not lt or not rt:
            return False
        if lt != rt:
            return False
    return True


def _is_linebreak_hyphenation_only_diff(
    sd: dict[str, Any], events: list[dict[str, Any]]
) -> bool:
    """Return True for typography-only word wrapping in otherwise equal text.

    A hyphen is removed only when whitespace follows it and both neighbours are
    letters, the shape emitted by a line-wrapped source. A legal hyphen with no
    following whitespace, or any structural/label change, remains scored.
    """
    if sd.get("label", 0) or sd.get("structural", 0) or not events:
        return False
    if not all(e.get("kind") in _TEXT_ONLY_EVENT_KINDS for e in events):
        return False
    for event in events:
        left = event.get("left_text") or ""
        right = event.get("right_text") or ""
        if event.get("kind") == "heading_text_changed":
            left = left.rstrip(". ")
            right = right.rstrip(". ")
        if not left or not right:
            return False
        left = _LINEBREAK_HYPHEN_RE.sub("", left).replace(" ", "")
        right = _LINEBREAK_HYPHEN_RE.sub("", right).replace(" ", "")
        if left != right:
            return False
    return any(
        _LINEBREAK_HYPHEN_RE.search(event.get("left_text") or "")
        or _LINEBREAK_HYPHEN_RE.search(event.get("right_text") or "")
        for event in events
    )


# Use the jurisdiction-registered presentation detector (registered by
# the Finland module in its oracle_comparison.py). Bench itself does not
# import any jurisdiction package.
from lawvm.semantic.projection import is_presentation_structural_diff as _is_presentation_structural_diff


def _is_oracle_presentation_list_or_table(sd: dict[str, Any], events: list[dict[str, Any]]) -> bool:
    # Delegation to the registered dispatcher. Default jurisdiction "fi"
    # for current FI-centric bench usage.
    return _is_presentation_structural_diff(sd, events, "fi")


def _section_diff_is_bench_neutralized(
    sd: dict[str, Any], events: list[dict[str, Any]]
) -> bool:
    """Return True when the bench does NOT penalise this section's diff.

    This is the single source of truth for "the bench neutralizes this
    divergence" — the same predicate ``_structural_sim`` uses to skip a
    diverging section.  A section is neutralized when its only diffs are:
    - oracle-side crossHeading deficiencies,
    - flat→merged digit renesting encoding differences,
    - whitespace-only (OCR word-fusion) wording changes,
    - line-break hyphenation in otherwise equal text,
    - exact whole-section text relayout across sibling units, or
    - oracle presentation list/table layout differences.

    Editorial-only (kumottu tombstone) sections never reach this predicate —
    they are excluded upstream (``_sections_with_diffs`` drops ``editorial_only``
    and the ``non_editorial`` filter drops them again).  Callers that classify
    a raw section must therefore treat ``editorial_only`` as neutralized too.
    """
    return (
        bool(sd.get("exact_text_relayout"))
        or _is_oracle_crossheading_only(sd, events)
        or _is_digit_renesting_mismatch(sd, events)
        or _is_wording_whitespace_only_diff(sd, events)
        or _is_linebreak_hyphenation_only_diff(sd, events)
        or _is_oracle_presentation_list_or_table(sd, events)
    )


def _sv_oracle_duplicate_projection_rule_ids(
    *,
    language: str,
    section_diff: Mapping[str, object],
    events: list[object],
    event_rule_ids: Mapping[int, tuple[str, ...]],
) -> tuple[str, ...]:
    """Return duplicate-projection rules covering an entire SV section.

    The event-level attribution helper proves one candidate.  This section
    seam adds the second proof boundary: every producer event must carry that
    proof, and no wording/label flag may remain.  A mixed section therefore
    stays penalized instead of letting one oracle duplicate mask an unrelated
    divergence.
    """

    if language != "sv" or not events:
        return ()
    if section_diff.get("label") or section_diff.get("text"):
        return ()
    if not all(
        bool(event_rule_ids.get(id(event)))
        for event in events
    ):
        return ()
    return tuple(
        sorted(
            {
                rule_id
                for event in events
                for rule_id in event_rule_ids.get(id(event), ())
            }
        )
    )


def _seg_text_witness(normalized_text: str) -> str:
    """Auditable pointer for a neutralized segmentation-displacement pair.

    Embeds a short content hash plus a leading snippet of the matched
    (normalized) provision text so a reviewer can confirm the neutralization was
    a legitimate double-count, not a masked real divergence. Mirrors amb's
    opaque-but-self-evidencing witness style.
    """
    digest = hashlib.sha1(normalized_text.encode("utf-8")).hexdigest()[:12]
    snippet = normalized_text[:60].replace("\n", " ")
    return f"{digest}/{snippet!r}"


@dataclass(frozen=True, slots=True)
class _BenchSemanticScore:
    structural_similarity: float
    adjusted_levenshtein_similarity: float
    event_counts: Counter[str]
    # A comparison may be unavailable even when the oracle XML wrapper exists
    # (for example, a statute whose only published section is an excluded
    # repeal shell).  Keep that typed status beside the score so callers do
    # not accidentally score every replay section as ``left_only``.
    comparison_status: str = "OK"
    # Swedish comparison-only attribution.  The counters are populated only
    # for the SV expression lane; FI keeps its historical score surface.
    sv_attribution_cause_counts: Counter[str] = field(default_factory=Counter)
    sv_attribution_candidate_rule_counts: Counter[str] = field(default_factory=Counter)
    sv_attribution_projection_rule_counts: Counter[str] = field(default_factory=Counter)
    sv_attribution_raw_edit_mass: Counter[str] = field(default_factory=Counter)
    sv_attribution_cnf_edit_mass: Counter[str] = field(default_factory=Counter)
    # Events drawn only from PENALIZED sections (diverging and not neutralized).
    # ``event_counts`` counts every diverging section's events including
    # neutralized ones; the penalizing subset is what explains the structural
    # error and is the residue the unified-contract reconciliation checks
    # against (see lawvm.core.bench_contract.check_residue_reconciliation).
    penalized_event_counts: Counter[str] = field(default_factory=Counter)
    # amb (nondeterministic oracle-match) witnesses: one per section whose
    # penalty was forgiven because replay's text matched a genuine-but-not-chosen
    # oracle version (the oracle's version SELECTION is unreliable). Opaque
    # triage pointers, NOT reconciled against structural_err — they ride the
    # ``witnesses`` channel, never ``residue_buckets`` (an amb-neutralized
    # section has zero structural error, so a residue count would be phantom).
    amb_alternate_witnesses: tuple[str, ...] = ()
    # Complete producer events for an optional evidence-sidecar export.  These
    # rows are comparison projection only; they never affect replay or score.
    event_rows: tuple[BenchSemanticDiffEventRow, ...] = ()


def _empty_bench_semantic_score(
    structural_similarity: float,
    adjusted_levenshtein_similarity: float,
    *,
    comparison_status: str = "OK",
) -> _BenchSemanticScore:
    return _BenchSemanticScore(
        structural_similarity=structural_similarity,
        adjusted_levenshtein_similarity=adjusted_levenshtein_similarity,
        event_counts=Counter(),
        comparison_status=comparison_status,
        penalized_event_counts=Counter(),
        sv_attribution_cause_counts=Counter(),
        sv_attribution_candidate_rule_counts=Counter(),
        sv_attribution_projection_rule_counts=Counter(),
        sv_attribution_raw_edit_mass=Counter(),
        sv_attribution_cnf_edit_mass=Counter(),
    )


def _merge_sv_attribution_diagnostics(
    diagnostics: Counter[str], semantic_score: _BenchSemanticScore
) -> Counter[str]:
    """Attach comparison-only SV cause/mass counters to a bench row."""
    merged = Counter(diagnostics)
    for cause, count in semantic_score.sv_attribution_cause_counts.items():
        merged[f"sv_attribution_cause:{cause}"] += count
    for rule_id, count in semantic_score.sv_attribution_candidate_rule_counts.items():
        merged[f"sv_attribution_candidate_rule:{rule_id}"] += count
    for rule_id, count in semantic_score.sv_attribution_projection_rule_counts.items():
        merged[f"sv_attribution_projection_rule:{rule_id}"] += count
    for cause, mass in semantic_score.sv_attribution_raw_edit_mass.items():
        merged[f"sv_attribution_raw_edit_mass:{cause}"] += mass
    for cause, mass in semantic_score.sv_attribution_cnf_edit_mass.items():
        merged[f"sv_attribution_cnf_edit_mass:{cause}"] += mass
    return merged


_BENCH_ADDRESS_PATH_KINDS = frozenset(
    {"part", "chapter", "section", "subsection", "item", "subitem"}
)
_BENCH_PATH_KIND_ALIASES = {
    # The semantic comparison waist canonicalizes paragraph nodes to ``item``
    # (and subparagraph nodes to ``subitem``). Findings and LegalAddress
    # witnesses can still carry the source structural name; normalize that
    # representation at this projection seam so the witness remains exact
    # instead of being silently truncated. This never changes replay state.
    "paragraph": "item",
    "subparagraph": "subitem",
}


def _canonical_bench_path_kind(raw_kind: object) -> str:
    """Map typed structural aliases into the semantic comparison vocabulary."""

    kind = str(raw_kind or "").strip().lower()
    return _BENCH_PATH_KIND_ALIASES.get(kind, kind)


def _strict_bench_label(kind: str, raw_label: object) -> str | None:
    """Return a label only when it is already at the typed comparison waist.

    ``chapter:7kap``/``7 luku`` are source syntax, not semantic addresses.
    The replay/parser seams own their normalization; the benchmark must not
    re-derive it from a rendered event or terminal row.  Returning ``None``
    leaves the comparison join unresolved, which is the safe evidence-only
    outcome for a malformed projection.
    """

    kind = _canonical_bench_path_kind(kind)
    label = str(raw_label).strip()
    if not label:
        return None
    if kind in {"part", "chapter"}:
        canonical = canonical_structural_label(kind, label)
    else:
        canonical = _norm_num_token(label)
    return canonical if canonical == label else None


def _terminal_target_path(address: object) -> tuple[tuple[str, str], ...]:
    """Return the canonical section-descendant path owned by a terminal row.

    Terminal-account rows carry typed ``LegalAddress`` objects.  The benchmark
    uses only their section-and-descendant suffix for event attribution; part
    and chapter are already resolved by the section join immediately above the
    comparison loop.  Source-shaped labels therefore never become output
    coordinates here.
    """
    raw_path = getattr(address, "path", ())
    if not isinstance(raw_path, (tuple, list)):
        return ()
    started = False
    result: list[tuple[str, str]] = []
    for raw_step in raw_path:
        if not isinstance(raw_step, (tuple, list)) or len(raw_step) != 2:
            continue
        kind = _canonical_bench_path_kind(raw_step[0])
        label = str(raw_step[1]).strip()
        if kind not in _BENCH_ADDRESS_PATH_KINDS:
            continue
        if kind == "section":
            started = True
        if not started:
            continue
        strict_label = _strict_bench_label(kind, label)
        if strict_label is None:
            return ()
        result.append((kind, strict_label))
    return tuple(result)


def _terminal_section_key(address: object) -> str:
    """Return the canonical part/chapter/section key owned by a terminal row."""

    raw_path = getattr(address, "path", ())
    if not isinstance(raw_path, (tuple, list)):
        return ""
    pieces: list[str] = []
    saw_section = False
    for raw_step in raw_path:
        if not isinstance(raw_step, (tuple, list)) or len(raw_step) != 2:
            continue
        kind = _canonical_bench_path_kind(raw_step[0])
        if kind not in {"part", "chapter", "section"}:
            continue
        label = str(raw_step[1]).strip()
        strict_label = _strict_bench_label(kind, label)
        if strict_label is None:
            return ""
        pieces.append(f"{kind}:{strict_label}")
        if kind == "section":
            saw_section = True
            break
    return "/".join(pieces) if saw_section else ""


def _event_target_path(event: Mapping[str, object]) -> tuple[tuple[str, str], ...]:
    """Read the already-typed semantic path carried by one diff event."""
    raw_path: object = event.get("semantic_path")
    if raw_path is None:
        raw_path = event.get("semantic_path_parts")
    to_tokens = getattr(raw_path, "to_tokens", None)
    if callable(to_tokens):
        raw_path = to_tokens()
    if isinstance(raw_path, str):
        raw_path = tuple(part for part in raw_path.split("/") if part)
    if not isinstance(raw_path, (tuple, list)):
        return ()
    result: list[tuple[str, str]] = []
    started = False
    for raw_token in raw_path:
        if isinstance(raw_token, Mapping):
            token_mapping = cast(Mapping[str, object], raw_token)
            kind = _canonical_bench_path_kind(token_mapping.get("kind"))
            label = str(token_mapping.get("label") or "").strip()
        else:
            match = _BENCH_ADDRESS_TOKEN_RE.match(str(raw_token).strip())
            if match is None:
                continue
            kind = _canonical_bench_path_kind(match.group("kind"))
            label = match.group("label").strip()
        if kind not in _BENCH_ADDRESS_PATH_KINDS:
            continue
        if kind == "section":
            started = True
        if not started:
            continue
        strict_label = _strict_bench_label(kind, label)
        if strict_label is None:
            return ()
        result.append((kind, strict_label))
    return tuple(result)


def _terminal_rows_for_event(
    section_rows: tuple[object, ...], event: Mapping[str, object]
) -> tuple[object, ...]:
    """Join only terminal rows whose target is an ancestor of this event.

    The old section-wide join let one blocked historical operation explain
    every wording event in a section.  Ancestor-prefix matching preserves
    legitimate section/subsection effects while preventing an item-level
    residual from contaminating its siblings.  Ambiguous or mixed statuses are
    handled by the evidence selector below rather than by a guessed winner.
    """
    event_path = _event_target_path(event)
    if not event_path:
        return ()
    return tuple(
        row
        for row in section_rows
        if (
            target_path := _terminal_target_path(getattr(row, "target_address", None))
        )
        and len(target_path) <= len(event_path)
        and event_path[: len(target_path)] == target_path
    )


def _effect_target_matches_event(
    effect: EffectRef,
    *,
    event_path: tuple[tuple[str, str], ...],
    section_key: str,
) -> bool:
    """Match one typed source effect to an event's exact structural owner.

    ``EffectRef.target_address`` is already canonical.  The comparison event
    carries the section-relative typed path, so an effect may own the event
    only when its section key is the same structural section (possibly with a
    part/chapter prefix) and its target path is an ancestor of the event.  A
    chapter-only effect has no section suffix and is deliberately not admitted
    by this join.
    """

    target_address = effect.target_address
    target_path = _terminal_target_path(target_address)
    if target_address is None or not target_path or not event_path:
        return False
    effect_section = _terminal_section_key(target_address)
    if section_key:
        same_wrapped_section = (
            effect_section == section_key
            or effect_section.endswith("/" + section_key)
            or section_key.endswith("/" + effect_section)
        )
        if not same_wrapped_section:
            # The source expression can carry a chapter wrapper whose label
            # is not present (or is differently numbered) in the live
            # semantic event.  Admit only an exact section-relative suffix;
            # child/sibling labels still have to pass the ancestor test below.
            target_section = next(
                (label for kind, label in target_path if kind == "section"),
                None,
            )
            event_section = next(
                (label for kind, label in _comparison_section_path(section_key) if kind == "section"),
                None,
            )
            if target_section is None or event_section != target_section:
                return False
    if len(target_path) <= len(event_path) and event_path[: len(target_path)] == target_path:
        return True
    # Semantic event paths may omit a chapter/part wrapper that remains on a
    # typed effect address.  Align only at the first section boundary; this
    # preserves the ancestor rule without allowing a child effect to claim a
    # parent heading or sibling.
    section_index = next(
        (index for index, (kind, _label) in enumerate(target_path) if kind == "section"),
        None,
    )
    if section_index is None:
        return False
    target_suffix = target_path[section_index:]
    return len(target_suffix) <= len(event_path) and event_path[: len(target_suffix)] == target_suffix


def _terminal_evidence_for_event_rows(rows: tuple[object, ...]) -> dict[str, str]:
    """Build comparison evidence only when the event join has one status."""
    if not rows:
        return {}
    status_values = {
        str(getattr(getattr(row, "status", None), "value", getattr(row, "status", "")))
        for row in rows
    }
    status_values.discard("")
    typed_statuses: set[FiSvEffectTerminalStatus] = set()
    for value in status_values:
        try:
            typed_statuses.add(FiSvEffectTerminalStatus(value))
        except ValueError:
            # Unknown legacy/projection text remains in ``status_values`` and
            # cannot authorize a terminal-family interpretation.
            continue
    known_status_values = {status.value for status in typed_statuses}
    has_unknown_status = bool(status_values - known_status_values)
    mixed_source_missing = (
        not has_unknown_status
        and len(typed_statuses) > 1
        and FiSvEffectTerminalStatus.BLOCKED_SV_SOURCE_MISSING in typed_statuses
        and all(
            status is FiSvEffectTerminalStatus.DECLARED_NOOP
            or status
            in {
                FiSvEffectTerminalStatus.APPLIED_WITH_EXACT_SV_PAYLOAD,
                FiSvEffectTerminalStatus.APPLIED_PAYLOAD_FREE,
                FiSvEffectTerminalStatus.BLOCKED_SV_SOURCE_MISSING,
            }
            for status in typed_statuses
        )
    )
    mixed_applied_terminal = (
        not has_unknown_status
        and len(typed_statuses) > 1
        and typed_statuses <= {
            FiSvEffectTerminalStatus.APPLIED_WITH_EXACT_SV_PAYLOAD,
            FiSvEffectTerminalStatus.APPLIED_PAYLOAD_FREE,
            FiSvEffectTerminalStatus.DECLARED_NOOP,
        }
        and FiSvEffectTerminalStatus.APPLIED_PAYLOAD_FREE in typed_statuses
    )
    if len(status_values) != 1:
        # A mixed applied/blocked history is normally real residual evidence,
        # but no single row owns the event.  The one safe exception is a
        # source-missing blocker mixed only with applied/no-op rows: the
        # missing source is an explicit comparison cause, while the applied
        # rows document the unaffected part of the same section.
        if has_unknown_status or (not mixed_source_missing and not mixed_applied_terminal):
            return {}
        status = (
            "MIXED_BLOCKED_SV_SOURCE_MISSING"
            if mixed_source_missing
            else "MIXED_APPLIED_TERMINAL_HISTORY"
        )
    else:
        status = next(iter(status_values))
    evidence = {
        "fi_effect_occurrence_id": "|".join(
            sorted({str(getattr(row, "op_id", "")) for row in rows if str(getattr(row, "op_id", ""))})
        ),
        "sv_source_manifestation_id": "|".join(
            sorted(
                {
                    str(getattr(row, "source_statute", ""))
                    for row in rows
                    if str(getattr(row, "source_statute", ""))
                }
            )
        ),
        "sv_target_binding_status": (
            "unresolved"
            if has_unknown_status
            else "blocked"
            if any(
                status
                in {
                    FiSvEffectTerminalStatus.BLOCKED_TARGET_BINDING_MISSING,
                    FiSvEffectTerminalStatus.BLOCKED_TARGET_BINDING_AMBIGUOUS,
                }
                for status in typed_statuses
            )
            else "proved"
        ),
        "sv_payload_binding_status": (
            "unresolved"
            if has_unknown_status
            else "blocked"
            if any(
                status
                in {
                    FiSvEffectTerminalStatus.BLOCKED_PAYLOAD_MISSING,
                    FiSvEffectTerminalStatus.BLOCKED_PAYLOAD_AMBIGUOUS,
                }
                for status in typed_statuses
            )
            else "proved"
        ),
        "operation_terminal_status": status,
    }
    action_types = {
        str(getattr(row, "action_type", "") or "").strip().lower()
        for row in rows
        if str(getattr(row, "action_type", "") or "").strip()
    }
    if len(action_types) == 1:
        evidence["operation_action_type"] = next(iter(action_types))
    return evidence


def _source_effect_witnesses_for_event(
    *,
    source_effects: tuple[EffectRef, ...],
    terminal_rows: tuple[object, ...],
    work_id: str,
    event: Mapping[str, object] | None = None,
    section_key: str = "",
) -> tuple[EffectRef, ...]:
    """Join source effects to an event's exact typed target witness.

    A payload-bearing effect normally joins through the terminal account.  A
    payload-free operation (notably a FI repeal) can have no SV payload row,
    so the fallback is an exact target/effect-path join supplied by the typed
    semantic event and section key.  It never joins by a bare section label or
    rendered prose, and the resulting effects remain comparison evidence only.
    """

    if type(source_effects) is not tuple or any(
        type(effect) is not EffectRef for effect in source_effects
    ):
        raise TypeError("source_effects must be a tuple of EffectRef records")
    # The source-effect owner uses core IR names (``paragraph`` /
    # ``subparagraph``), while the FI/SV terminal/comparison waist uses its
    # semantic aliases (``item`` / ``subitem``).  Compare their already-typed
    # paths through the existing benchmark alias projection; never compare
    # raw ``LegalAddress`` objects and accidentally lose an exact witness.
    terminal_targets = frozenset(
        (
            str(getattr(row, "source_statute", "")).strip(),
            _terminal_target_path(getattr(row, "target_address", None)),
        )
        for row in terminal_rows
        if str(getattr(row, "source_statute", "")).strip()
        and type(getattr(row, "target_address", None)) is LegalAddress
    )
    event_path = _comparison_event_full_path(event) if event is not None else ()
    witnesses = tuple(
        effect
        for effect in source_effects
        if effect.target_statute == work_id
        and effect.target_address is not None
        and (
            (
                effect.source_instrument.instrument_id,
                _terminal_target_path(effect.target_address),
            )
            in terminal_targets
            or _effect_target_matches_event(
                effect,
                event_path=event_path,
                section_key=section_key,
            )
        )
    )
    return tuple(sorted(witnesses, key=lambda effect: effect.effect_id))


def _bench_semantic_event_row(
    *,
    work_id: str,
    language: str,
    state_coordinate: str,
    section_key: str,
    left_root_digest: str,
    right_root_digest: str,
    event: Mapping[str, object],
    comparison_disposition: str,
    attribution: tuple[tuple[str, ...], int | None, int | None] = ((), None, None),
    attribution_witness_refs: tuple[str, ...] = (),
    candidate_rule_ids: tuple[str, ...] = (),
    candidate_witness_refs: tuple[str, ...] = (),
    source_pathology_codes: tuple[str, ...] = (),
    oracle_presentation_rule_ids: tuple[str, ...] = (),
    terminal_evidence: Mapping[str, str] | None = None,
) -> BenchSemanticDiffEventRow:
    """Convert one producer event to the typed, evidence-only bench row."""

    raw_path = event.get("semantic_path", ())
    if not isinstance(raw_path, (list, tuple)):
        raise TypeError("semantic diff event semantic_path must be a sequence")
    path = tuple(str(token) for token in raw_path)
    event_id = str(event.get("event_id") or "").strip()
    if not event_id:
        raise ValueError("semantic diff event is missing its producer identity")
    causes, raw_mass, cnf_mass = attribution
    evidence = tuple(
        sorted(
            (str(key), str(value))
            for key, value in (terminal_evidence or {}).items()
            if str(key).strip() and str(value).strip()
        )
    )
    return BenchSemanticDiffEventRow(
        work_id=work_id,
        language=language,
        state_coordinate=state_coordinate,
        section_key=section_key,
        event_id=event_id,
        left_root_digest=left_root_digest,
        right_root_digest=right_root_digest,
        kind=str(event.get("kind") or "unknown"),
        semantic_path=path,
        match_basis=str(event.get("match_basis") or "unmatched"),
        unit_kind=str(event.get("unit_kind") or ""),
        unit_label=str(event.get("unit_label") or ""),
        facet_kind=str(event.get("facet_kind") or ""),
        left_text=str(event.get("left_text") or ""),
        right_text=str(event.get("right_text") or ""),
        left_badge=str(event.get("left_badge") or ""),
        right_badge=str(event.get("right_badge") or ""),
        oracle_diagnosis=str(event.get("oracle_diagnosis") or ""),
        comparison_disposition=comparison_disposition,
        attribution_causes=tuple(causes),
        attribution_witness_refs=attribution_witness_refs,
        candidate_rule_ids=candidate_rule_ids,
        candidate_witness_refs=candidate_witness_refs,
        source_pathology_codes=source_pathology_codes,
        oracle_presentation_rule_ids=oracle_presentation_rule_ids,
        terminal_evidence=evidence,
        raw_edit_mass=raw_mass,
        cnf_edit_mass=cnf_mass,
    )


def _editorial_event_attribution(
    event: Mapping[str, object],
    *,
    language: str,
) -> tuple[tuple[str, ...], int, int]:
    """Attribute a non-penalized editorial event without granting authority.

    Editorial-only sections bypass the ordinary event classifier because they
    are excluded from the structural denominator.  Swedish event accounting
    still needs to own those observations: a Finlex repeal shell is a typed
    tombstone/presentation residual, not an unclassified event.  The returned
    zero masses are deliberate; these events do not contribute to the legal
    text edit-distance denominator.
    """

    if language == "sv" and str(event.get("kind") or "").strip().lower() in {
        "editorial_repeal_notice",
        "empty_oracle_shell",
        "editorial_only",
    }:
        return (("SV_TOMBSTONE_PRESENTATION",), 0, 0)
    if language == "sv" and str(event.get("kind") or "").strip().lower() in {
        "unit_missing_left",
        "unit_missing_right",
    } and not str(event.get("left_text") or "").strip() and not str(
        event.get("right_text") or ""
    ).strip():
        # An empty unit on one side is a preserved tombstone shell, not an
        # unexplained Swedish payload omission.  Keep the observation on the
        # comparison plane; this never deletes or synthesizes legal state.
        return (("SV_TOMBSTONE_PRESENTATION",), 0, 0)
    return ((), 0, 0)


def _comparison_path_from_raw(value: object) -> tuple[tuple[str, str], ...]:
    """Read a typed structural path from a finding/address projection."""

    if isinstance(value, Mapping):
        value = cast(Mapping[str, object], value).get("path")
    else:
        value = getattr(value, "path", value)
    if isinstance(value, str):
        return _comparison_event_full_path(
            {"semantic_path": tuple(part for part in value.split("/") if part)}
        )
    if not isinstance(value, (tuple, list)):
        return ()
    if value and all(isinstance(raw_step, str) for raw_step in value):
        return _comparison_event_full_path({"semantic_path": value})
    path: list[tuple[str, str]] = []
    for raw_step in value:
        if isinstance(raw_step, Mapping):
            raw_mapping = cast(Mapping[str, object], raw_step)
            kind = _canonical_bench_path_kind(raw_mapping.get("kind"))
            label = str(raw_mapping.get("label") or "").strip()
        elif isinstance(raw_step, (tuple, list)) and len(raw_step) == 2:
            kind = _canonical_bench_path_kind(raw_step[0])
            label = str(raw_step[1]).strip()
        else:
            continue
        if kind not in _BENCH_ADDRESS_PATH_KINDS:
            continue
        strict_label = _strict_bench_label(kind, label)
        if strict_label is None:
            return ()
        path.append((kind, strict_label))
    return tuple(path)


def _comparison_event_full_path(event: Mapping[str, object]) -> tuple[tuple[str, str], ...]:
    """Return the full typed comparison path, including chapter/part owners."""

    raw_path: object = event.get("semantic_path_parts")
    if raw_path is None:
        raw_path = event.get("semantic_path")
    if isinstance(raw_path, str):
        raw_path = tuple(part for part in raw_path.split("/") if part)
    if not isinstance(raw_path, (tuple, list)):
        return ()
    parsed: list[tuple[str, str]] = []
    for raw_step in raw_path:
        if isinstance(raw_step, Mapping):
            raw_mapping = cast(Mapping[str, object], raw_step)
            kind = _canonical_bench_path_kind(raw_mapping.get("kind"))
            label = str(raw_mapping.get("label") or "").strip()
        else:
            match = _BENCH_ADDRESS_TOKEN_RE.match(str(raw_step).strip())
            if match is None:
                continue
            kind = _canonical_bench_path_kind(match.group("kind"))
            label = match.group("label").strip()
        if kind not in _BENCH_ADDRESS_PATH_KINDS:
            continue
        strict_label = _strict_bench_label(kind, label)
        if strict_label is None:
            return ()
        parsed.append((kind, strict_label))
    return tuple(parsed)


def _comparison_section_path(section_key: str) -> tuple[tuple[str, str], ...]:
    """Parse one canonical comparison section key into typed path steps."""

    if not section_key:
        return ()
    return _comparison_event_full_path(
        {"semantic_path": tuple(part for part in section_key.split("/") if part)}
    )


def _typed_section_key_compatible(left: str, right: str) -> bool:
    """Return whether two typed section owners can be joined conservatively.

    A source effect can retain a chapter wrapper that the comparison
    projection omitted or renumbered.  The section label remains a required
    discriminator; differing part owners remain incompatible, and callers
    must still reject an ambiguous set of compatible keys.  This is a typed
    path comparison, never a rendered-label fallback.
    """

    if not left or not right:
        return False
    if left == right or left.endswith("/" + right) or right.endswith("/" + left):
        return True
    left_path = _comparison_section_path(left)
    right_path = _comparison_section_path(right)
    if not left_path or not right_path:
        return False
    left_section = next(
        (label for kind, label in left_path if kind == "section"), None
    )
    right_section = next(
        (label for kind, label in right_path if kind == "section"), None
    )
    if left_section is None or left_section != right_section:
        return False
    left_part = next((label for kind, label in left_path if kind == "part"), None)
    right_part = next((label for kind, label in right_path if kind == "part"), None)
    return left_part is None or right_part is None or left_part == right_part


def _source_pathology_relative_target_path(
    target_path: tuple[tuple[str, str], ...],
    section_path: tuple[tuple[str, str], ...],
) -> tuple[tuple[str, str], ...] | None:
    """Project a typed finding path to the event's section-relative waist.

    Semantic diff events are rooted at one section, while findings may retain
    their canonical ``part/chapter/section`` owner prefix.  Strip only that
    prefix after checking every owner token against the current section key;
    a mismatching chapter/part remains unresolved rather than becoming a
    label-only match.
    """

    if not target_path:
        return None
    if not section_path:
        # Unit callers may provide a fully rooted event path.  Without the
        # section context there is no safe owner projection to perform.
        return target_path
    target_section_index = next(
        (index for index, (kind, _label) in enumerate(target_path) if kind == "section"),
        None,
    )
    if target_section_index is None:
        return target_path
    target_section = target_path[target_section_index]
    section_owner = {
        kind: label
        for kind, label in section_path
        if kind in {"part", "chapter", "section"}
    }
    target_owner = {
        kind: label
        for kind, label in target_path[: target_section_index + 1]
        if kind in {"part", "chapter", "section"}
    }
    if any(section_owner.get(kind) != label for kind, label in target_owner.items()):
        return None
    if section_owner.get("section") != target_section[1]:
        return None
    return target_path[target_section_index:]


def _source_pathology_finding_projection(
    finding: object,
) -> tuple[str, tuple[tuple[str, str], ...], str, tuple[str, ...]]:
    """Project one typed finding into ``(code, target_path, source, op_ids)``.

    This is a comparison-only projection.  It admits only fields already
    owned by the Finding carrier and never scans rendered messages or source
    prose for a target.
    """

    kind = str(getattr(finding, "kind", "")).strip()
    if not (
        kind == "ELAB.SOURCE_PATHOLOGY"
        or kind.startswith("APPLY.UNCOVERED_BODY")
        or kind == "APPLY.ATOMIC_SUBSECTION_RELABEL_WAVE_BLOCKED"
        or kind.startswith("BASE_")
        or kind.startswith("SCAN.XML_INGEST")
        or kind == "LABEL_EID_DIVERGENCE"
        or kind == "SOURCE.ABRIDGED_BASE_CHAPTER_UNRECONSTRUCTABLE"
        or kind
        in {
            "SOURCE.EXPRESSION_PAIR_CONTRADICTION",
            "SOURCE.EXPRESSION_PAIR_STRUCTURE_DIVERGENCE",
            "SOURCE.EXPRESSION_PAIR_STRUCTURE_RECONCILED",
            "SOURCE.EXPRESSION_BASE_STRUCTURE_DIVERGENCE",
            "ELAB.PAIRED_EXPRESSION_OPERATION_STRUCTURE_PROJECTION",
        }
    ):
        return "", (), "", ()
    source_statute = str(getattr(finding, "source_statute", "") or "").strip()
    detail = getattr(finding, "detail", {})
    mappings: list[Mapping[str, object]] = []
    if isinstance(detail, Mapping):
        mappings.append(cast(Mapping[str, object], detail))
        nested = detail.get("detail")
        if isinstance(nested, Mapping):
            mappings.append(cast(Mapping[str, object], nested))

    target_path: tuple[tuple[str, str], ...] = ()
    for mapping in mappings:
        for key in (
            "target_path",
            "target_address",
            "section_address",
            "operation_source_address",
            "path",
        ):
            candidate = _comparison_path_from_raw(mapping.get(key))
            if candidate:
                target_path = candidate
                break
        if target_path:
            break
    if not target_path:
        for mapping in mappings:
            steps: list[tuple[str, str]] = []
            for key, kind_name in (
                ("target_part", "part"),
                ("target_chapter", "chapter"),
                ("target_section", "section"),
                ("target_subsection", "subsection"),
                ("target_item", "item"),
                ("chapter_label", "chapter"),
            ):
                raw = str(mapping.get(key) or "").strip()
                if not raw:
                    continue
                strict_label = _strict_bench_label(kind_name, raw)
                if strict_label is None:
                    steps = []
                    break
                steps.append((kind_name, strict_label))
            if not steps:
                unit_kind = str(mapping.get("target_unit_kind") or "").strip().lower()
                raw_label = str(mapping.get("target_label") or "").strip()
                if unit_kind and raw_label and unit_kind in _BENCH_ADDRESS_PATH_KINDS:
                    strict_label = _strict_bench_label(unit_kind, raw_label)
                    if strict_label is not None:
                        steps.append((unit_kind, strict_label))
            if steps:
                target_path = tuple(steps)
                break

    code = ""
    for mapping in mappings:
        raw_code = str(mapping.get("code") or "").strip()
        if raw_code:
            code = raw_code
            break
    if not code:
        code = kind
    for mapping in mappings:
        reason = str(mapping.get("reason") or mapping.get("reason_code") or "").strip()
        if reason and (
            kind.startswith("APPLY.UNCOVERED_BODY")
            or kind == "APPLY.ATOMIC_SUBSECTION_RELABEL_WAVE_BLOCKED"
        ):
            code = f"{code}:{reason}"
            break
    if kind == "ELAB.PAIRED_EXPRESSION_OPERATION_STRUCTURE_PROJECTION":
        status = ""
        for mapping in mappings:
            # Production findings name this carrier ``projection_status``;
            # ``status`` is retained as the small synthetic/legacy adapter
            # shape.  Preserve the typed qualifier instead of projecting a
            # proved observation as an unqualified pathology code.
            candidate_status = str(
                mapping.get("projection_status") or mapping.get("status") or ""
            ).strip().lower()
            if candidate_status:
                status = candidate_status
                break
        if status:
            # Preserve the typed projection status in the evidence code.  A
            # proved projection is admissible for structural attribution;
            # unresolved/not-applicable projections remain visible residuals
            # and never acquire comparison authority by mere presence.
            code = f"{code}:{status}"
    op_ids: set[str] = set()
    for mapping in mappings:
        raw_op_id = str(mapping.get("op_id") or "").strip()
        if raw_op_id:
            op_ids.add(raw_op_id)
    return code, target_path, source_statute, tuple(sorted(op_ids))


def _source_pathology_codes_for_event(
    event: Mapping[str, object],
    findings: tuple[object, ...],
    terminal_rows: tuple[object, ...],
    *,
    section_key: str = "",
    work_id: str = "",
    source_effects: tuple[EffectRef, ...] = (),
) -> tuple[str, ...]:
    """Join source pathology findings to one event by exact typed scope."""

    event_path = _comparison_event_full_path(event)
    if not event_path:
        return ()
    section_path = _comparison_section_path(section_key)
    source_ids = {
        str(getattr(row, "source_statute", "") or "").strip()
        for row in terminal_rows
        if str(getattr(row, "source_statute", "") or "").strip()
    }
    source_ids.update(
        effect.source_instrument.instrument_id
        for effect in source_effects
        if _effect_target_matches_event(
            effect,
            event_path=event_path,
            section_key=section_key,
        )
    )
    row_keys = {
        (str(getattr(row, "op_id", "") or "").strip(), source_statute)
        for row in terminal_rows
        if (source_statute := str(getattr(row, "source_statute", "") or "").strip())
        and str(getattr(row, "op_id", "") or "").strip()
    }
    codes: set[str] = set()
    for finding in findings:
        code, target_path, source_statute, op_ids = _source_pathology_finding_projection(
            finding
        )
        if not code:
            continue
        source_owned_base_finding = code.startswith(
            (
                "BASE_",
                "SCAN.XML_INGEST",
                "LABEL_EID_DIVERGENCE",
                "SOURCE.ABRIDGED_BASE",
                "SOURCE.EXPRESSION_BASE_STRUCTURE_DIVERGENCE",
            )
        )
        # A finding's source identity is load-bearing.  If this event has no
        # terminal row for that exact source, leave the cause unresolved rather
        # than allowing a path-only join to smear one act's pathology onto an
        # unrelated event.
        if source_statute and source_statute not in source_ids and not (
            source_owned_base_finding and source_statute == work_id
        ):
            continue
        relative_target_path = _source_pathology_relative_target_path(
            target_path, section_path
        )
        if relative_target_path is not None and relative_target_path:
            if len(relative_target_path) <= len(event_path):
                # A finding may name a section without the chapter wrapper;
                # permit the suffix only for that explicitly scoped typed
                # section path.  Never compare bare rendered prose or ordinal
                # positions.
                prefix_match = event_path[: len(relative_target_path)] == relative_target_path
                suffix_match = event_path[-len(relative_target_path) :] == relative_target_path
                if prefix_match or suffix_match:
                    codes.add(code)
                    continue
            if not any(kind == "section" for kind, _label in relative_target_path):
                # Some semantic event paths intentionally omit the enclosing
                # chapter/part while the section key still carries it.  A
                # chapter-wide source-incomplete witness may join only when
                # that typed owner is the exact prefix of the current section
                # key and the event retains that section-relative suffix.
                if section_path[: len(relative_target_path)] == relative_target_path:
                    section_suffix = section_path[len(relative_target_path) :]
                    if section_suffix and (
                        event_path[: len(section_suffix)] == section_suffix
                        or event_path[-len(section_suffix) :] == section_suffix
                    ):
                        codes.add(code)
                        continue
        # Some typed pathology findings carry only the exact operation owner.
        # Admit those only when both source identity and op identity match a
        # terminal row already joined to this event's ancestor target.
        if str(getattr(finding, "kind", "")).strip() == (
            "SOURCE.EXPRESSION_PAIR_CONTRADICTION"
        ):
            # A paired-expression contradiction is section-scoped by the
            # typed ``missing_payload_section_labels`` carrier rather than by
            # one operation path: one source finding may cover several
            # Finnish operations.  Join only the event's canonical section
            # label, and only after the exact source-owner check above.  The
            # resulting code explains why a payload-missing terminal exists;
            # it does not grant the absent Swedish payload replay authority.
            missing_labels: set[str] = set()
            detail = getattr(finding, "detail", {})
            detail_mappings: list[Mapping[str, object]] = []
            if isinstance(detail, Mapping):
                detail_mappings.append(cast(Mapping[str, object], detail))
                nested = detail.get("detail")
                if isinstance(nested, Mapping):
                    detail_mappings.append(cast(Mapping[str, object], nested))
            for mapping in detail_mappings:
                raw_labels = mapping.get("missing_payload_section_labels")
                if isinstance(raw_labels, (tuple, list)):
                    for raw_label in raw_labels:
                        label = _strict_bench_label("section", raw_label)
                        if label is not None:
                            missing_labels.add(label)
            section_labels = {
                label for kind_name, label in section_path if kind_name == "section"
            }
            event_sections = {
                label for kind_name, label in event_path if kind_name == "section"
            }
            if missing_labels & section_labels & event_sections:
                codes.add(code)
                continue
        if op_ids and any((op_id, source_statute) in row_keys for op_id in op_ids):
            codes.add(code)
    return tuple(sorted(codes))


def _semantic_path_text(
    source_node: SemanticStructureNode,
    path: tuple[str, ...],
) -> str | None:
    """Read one already-typed semantic source unit by its event path.

    This helper is deliberately limited to the immutable ``base_ir`` carried
    by replay.  It never reparses source bytes and it never resolves a legal
    target; its result is a comparison witness only.
    """

    if not path:
        return None
    expected = path[0]
    node_key = f"{source_node.kind}:{source_node.label or ''}"
    if node_key != expected:
        return None
    if len(path) == 1:
        return str(source_node.text or "")
    next_path = path[1]
    for facet in source_node.facets:
        if str(facet.kind) == next_path and len(path) == 2:
            return str(facet.text or "")
    for child in source_node.children:
        child_key = f"{child.kind}:{child.label or ''}"
        if child_key != next_path:
            continue
        return _semantic_path_text(child, path[1:])
    return None


def _semantic_text_paths(
    source_node: SemanticStructureNode,
    prefix: tuple[str, ...] = (),
) -> tuple[tuple[tuple[str, ...], str], ...]:
    """Return typed source text units with their semantic paths.

    This is a comparison helper over an already-built semantic tree.  It does
    not inspect XML, rendered oracle text, or replay addresses, so matching a
    wording witness here cannot grant mutation authority.
    """

    current_path = prefix or (f"{source_node.kind}:{source_node.label or ''}",)
    rows: list[tuple[tuple[str, ...], str]] = []
    if str(source_node.text or "").strip():
        rows.append((current_path, str(source_node.text)))
    for facet in source_node.facets:
        facet_text = str(facet.text or "")
        if facet_text.strip():
            rows.append((current_path + (str(facet.kind),), facet_text))
    for child in source_node.children:
        child_path = current_path + (f"{child.kind}:{child.label or ''}",)
        rows.extend(_semantic_text_paths(child, child_path))
    return tuple(rows)


def _normalize_source_oracle_witness(text: str) -> str:
    """Normalize only transport whitespace for typed source/oracle witnesses."""

    collapsed = " ".join(str(text or "").split())
    return re.sub(r"\s+([,.;:!?])", r"\1", collapsed)


def _semantic_path_node(
    source_node: SemanticStructureNode,
    path: tuple[str, ...],
) -> SemanticStructureNode | None:
    """Resolve one structural node in an existing semantic tree.

    Composite units such as a subsection containing an intro and items have no
    direct ``text`` field.  The comparison seam still owns their typed node,
    so callers must resolve that node rather than falling back to rendered
    text or a positional label.
    """

    if not path:
        return None
    node_key = f"{source_node.kind}:{source_node.label or ''}"
    if node_key != path[0]:
        return None
    if len(path) == 1:
        return source_node
    next_key = path[1]
    for child in source_node.children:
        child_key = f"{child.kind}:{child.label or ''}"
        if child_key == next_key:
            return _semantic_path_node(child, path[1:])
    return None


def _semantic_subtree_witness(
    source_node: SemanticStructureNode,
) -> tuple[tuple[str, str], ...]:
    """Return a label-independent witness for one typed structural subtree.

    Labels are intentionally omitted: a duplicate oracle unit is expected to
    occur at a different address.  Node/facet kinds and normalized wording
    remain in source order, making the witness exact while keeping it a
    comparison-only digest input.
    """

    rows: list[tuple[str, str]] = [("node", source_node.kind)]
    node_text = _normalize_source_oracle_witness(source_node.text)
    if node_text:
        rows.append(("text", node_text))
    for facet in source_node.facets:
        rows.append(("facet", str(facet.kind)))
        facet_text = _normalize_source_oracle_witness(facet.text)
        if facet_text:
            rows.append(("facet_text", facet_text))
    for child in source_node.children:
        rows.extend(_semantic_subtree_witness(child))
    return tuple(rows)


def _semantic_nodes(
    source_node: SemanticStructureNode,
    prefix: tuple[str, ...] = (),
) -> tuple[tuple[tuple[str, ...], SemanticStructureNode], ...]:
    """Enumerate structural nodes and their typed semantic paths."""

    current_path = prefix or (f"{source_node.kind}:{source_node.label or ''}",)
    rows: list[tuple[tuple[str, ...], SemanticStructureNode]] = [
        (current_path, source_node)
    ]
    for child in source_node.children:
        child_path = current_path + (f"{child.kind}:{child.label or ''}",)
        rows.extend(_semantic_nodes(child, child_path))
    return tuple(rows)


def _source_effect_touches_event_path(
    effect: EffectRef,
    event_path: tuple[str, ...],
) -> bool:
    """Conservatively prove that a typed effect covers an event unit."""

    structural_path = tuple(token for token in event_path if ":" in token)
    # Lifecycle projection effects carry the commencement/expiry witness for
    # an instrument, not a structural mutation subject.  Their target is
    # intentionally ``None`` when the temporal event has no one exact
    # address.  Treating that metadata carrier as a wildcard made every
    # untouched SV wording event look covered, suppressing the existing
    # base-source/oracle candidate even when all executable effects were
    # disjoint.  The rule id is the typed owner of this distinction; no raw
    # clause or rendered text is consulted here.
    source_provision = effect.source_provision
    if (
        source_provision is not None
        and source_provision.rule_id == TEMPORAL_EFFECT_RULE_ID
    ):
        return False
    target_address = effect.target_address
    if target_address is None:
        return True
    target_path = tuple(f"{kind}:{label}" for kind, label in target_address.path)
    if not target_path or not structural_path:
        return True
    if structural_path[: len(target_path)] == target_path:
        return True
    # A semantic event path may omit a chapter/part wrapper that remains on a
    # typed effect address. Align only at the first section boundary: a
    # section-scoped (or broader) effect can cover the event, while a child
    # effect must not claim its parent heading/container.
    section_index = next(
        (index for index, token in enumerate(target_path) if token.startswith("section:")),
        None,
    )
    if section_index is None:
        # Without a section anchor and with an abbreviated event path, the
        # source scope is not provably disjoint; conservatively withhold the
        # candidate rather than treating missing context as proof of absence.
        return True
    target_suffix = target_path[section_index:]
    return structural_path[: len(target_suffix)] == target_suffix


def _sv_base_source_oracle_candidate(
    *,
    sid: str,
    master: Any,
    event: Mapping[str, object],
    source_effects: tuple[EffectRef, ...],
    commensurability: Any,
    source_sections: Mapping[str, IRNode],
) -> SvBaseSourceOracleCandidate | None:
    """Build an evidence-only base-source/oracle candidate when proved.

    The source tree is already parsed and carried by ``StatuteContext``.  A
    candidate is admitted only for an exact checkpoint, an untouched source
    unit, and a byte-faithful replay text witness.  Returning ``None`` keeps
    ambiguity visible rather than guessing that a wording change is editorial.
    """

    from lawvm.replay_adjudication import OracleCommensurabilityStatus
    from lawvm.semantic.structure import semantic_structure_from_ir

    if getattr(commensurability, "status", None) is not OracleCommensurabilityStatus.EXACT_COMMENSURATE:
        return None
    event_kind = str(event.get("kind") or "").strip().lower()
    if event_kind not in {"heading_text_changed", "intro_text_changed", "wording_text_changed"}:
        return None
    event_path_raw = event.get("semantic_path")
    if not isinstance(event_path_raw, (tuple, list)):
        return None
    event_path = tuple(str(token) for token in event_path_raw)
    if not event_path:
        return None
    section_key = event_path[0]
    source_section = source_sections.get(section_key)
    if source_section is None:
        return None
    source_semantic = semantic_structure_from_ir(source_section)
    if source_semantic is None:
        return None
    source_text = _semantic_path_text(source_semantic, event_path)
    left_text = str(event.get("left_text") or "")
    if source_text is None or _normalize_source_oracle_witness(source_text) != _normalize_source_oracle_witness(left_text):
        return None
    if any(_source_effect_touches_event_path(effect, event_path) for effect in source_effects):
        return None
    context = getattr(master, "ctx", None)
    base_xml_bytes = getattr(context, "base_xml_bytes", None)
    if not isinstance(base_xml_bytes, bytes) or not base_xml_bytes:
        return None
    oracle_manifestation_id = str(
        getattr(commensurability, "observed_manifestation_id", "") or ""
    ).strip()
    oracle_cutoff_date = str(
        getattr(commensurability, "keeper_date_consolidated", "") or ""
    ).strip()
    checkpoint_proof_id = str(
        getattr(getattr(commensurability, "checkpoint_proof", None), "proof_id", "")
        or ""
    ).strip()
    if not oracle_manifestation_id or not oracle_cutoff_date or not checkpoint_proof_id:
        return None
    source_effect_scope = [
        {
            "effect_id": effect.effect_id,
            "target": str(effect.target_address),
            "effective": effect.source_instrument.effective,
        }
        for effect in source_effects
    ]
    effect_scope_digest = hashlib.sha256(
        json.dumps(source_effect_scope, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    source_digest = hashlib.sha256(base_xml_bytes).hexdigest()
    normalized_source = " ".join(source_text.split())
    source_text_digest = hashlib.sha256(normalized_source.encode()).hexdigest()
    replay_text_digest = hashlib.sha256(" ".join(left_text.split()).encode()).hexdigest()
    return SvBaseSourceOracleCandidate(
        source_artifact_id=f"base-expression:{sid}:sv",
        source_artifact_digest=source_digest,
        source_unit_path="/".join(event_path),
        source_text_digest=source_text_digest,
        replay_text_digest=replay_text_digest,
        oracle_manifestation_id=oracle_manifestation_id,
        oracle_cutoff_date=oracle_cutoff_date,
        oracle_checkpoint_proof_id=checkpoint_proof_id,
        effect_scope_digest=effect_scope_digest,
    )


def _sv_base_source_oracle_duplicate_candidate(
    *,
    sid: str,
    master: Any,
    event: Mapping[str, object],
    source_effects: tuple[EffectRef, ...],
    commensurability: Any,
    source_sections: Mapping[str, IRNode],
    oracle_semantic: SemanticStructureNode | None = None,
) -> SvBaseSourceOracleDuplicateCandidate | None:
    """Build a candidate for an oracle-only duplicate of a base unit.

    Admission requires one exact typed base-unit witness and an oracle event at
    a disjoint path.  Leaf wording uses the existing text witness; composite
    units use an exact label-independent typed-subtree witness.  When an
    effect covers the source path it must not also cover the oracle-only path;
    when no effect touches either path, the untouched-base case is admitted as
    the same evidence family.  This deliberately remains a comparison
    candidate: it cannot delete the oracle unit or alter the replay fold.
    """

    from lawvm.replay_adjudication import OracleCommensurabilityStatus
    from lawvm.semantic.structure import semantic_structure_from_ir

    if getattr(commensurability, "status", None) is not OracleCommensurabilityStatus.EXACT_COMMENSURATE:
        return None
    if str(event.get("kind") or "").strip().lower() not in {
        "unit_missing_left",
        "empty_oracle_shell",
    }:
        return None
    event_path_raw = event.get("semantic_path")
    if not isinstance(event_path_raw, (tuple, list)):
        return None
    event_path = tuple(str(token) for token in event_path_raw)
    if not event_path:
        return None
    source_section = source_sections.get(event_path[0])
    if source_section is None:
        suffix_matches = tuple(
            node
            for key, node in source_sections.items()
            if key.endswith("/" + event_path[0])
        )
        if len(suffix_matches) == 1:
            source_section = suffix_matches[0]
    if source_section is None:
        return None
    source_semantic = semantic_structure_from_ir(source_section)
    if source_semantic is None:
        return None
    right_text = _normalize_source_oracle_witness(str(event.get("right_text") or ""))
    oracle_witness: tuple[tuple[str, str], ...] | None = None
    if right_text:
        matches = tuple(
            (path, _normalize_source_oracle_witness(text))
            for path, text in _semantic_text_paths(source_semantic)
            if path[-1] not in {"heading", "intro", "wording", "wrapUp"}
            if _normalize_source_oracle_witness(text) == right_text
        )
    else:
        # A composite oracle unit (for example a subsection with an intro and
        # item children) has no direct text.  Compare its typed subtree against
        # exactly one disjoint base-source subtree; labels are deliberately not
        # part of the witness because the duplicate is expected at a new path.
        if oracle_semantic is None:
            return None
        oracle_node = _semantic_path_node(oracle_semantic, event_path)
        if oracle_node is None:
            return None
        oracle_witness = _semantic_subtree_witness(oracle_node)
        if not any(kind == "text" or kind == "facet_text" for kind, _ in oracle_witness):
            return None
        matches = tuple(
            (path, _semantic_subtree_witness(node))
            for path, node in _semantic_nodes(source_semantic)
            if path[-1] not in {"heading", "intro", "wording", "wrapUp"}
            if node.kind == oracle_node.kind
            if _semantic_subtree_witness(node) == oracle_witness
        )
    if len(matches) != 1:
        return None
    source_path, source_witness = matches[0]
    if source_path == event_path:
        return None
    covering_effects = tuple(
        effect
        for effect in source_effects
        if _source_effect_touches_event_path(effect, source_path)
        and not _source_effect_touches_event_path(effect, event_path)
    )
    relevant_effects = tuple(
        effect
        for effect in source_effects
        if _source_effect_touches_event_path(effect, source_path)
        or _source_effect_touches_event_path(effect, event_path)
    )
    if not covering_effects and relevant_effects:
        return None
    pair = getattr(master, "base_expression_source_pair", None)
    payload_bytes = getattr(pair, "payload_bytes", None)
    if not isinstance(payload_bytes, bytes) or not payload_bytes:
        return None
    oracle_manifestation_id = str(
        getattr(commensurability, "observed_manifestation_id", "") or ""
    ).strip()
    oracle_cutoff_date = str(
        getattr(commensurability, "keeper_date_consolidated", "") or ""
    ).strip()
    checkpoint_proof_id = str(
        getattr(getattr(commensurability, "checkpoint_proof", None), "proof_id", "")
        or ""
    ).strip()
    if not oracle_manifestation_id or not oracle_cutoff_date or not checkpoint_proof_id:
        return None
    effect_scope = covering_effects if covering_effects else source_effects
    effect_scope_digest = hashlib.sha256(
        json.dumps(
            [
                {
                    "effect_id": effect.effect_id,
                    "target": str(effect.target_address),
                    "effective": effect.source_instrument.effective,
                }
                for effect in effect_scope
            ],
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()
    source_digest = hashlib.sha256(payload_bytes).hexdigest()
    if oracle_witness is None:
        source_text_material = str(source_witness)
        oracle_text_material = right_text
    else:
        source_text_material = json.dumps(
            source_witness, ensure_ascii=False, separators=(",", ":")
        )
        oracle_text_material = json.dumps(
            oracle_witness, ensure_ascii=False, separators=(",", ":")
        )
    source_text_digest = hashlib.sha256(source_text_material.encode()).hexdigest()
    oracle_text_digest = hashlib.sha256(oracle_text_material.encode()).hexdigest()
    return SvBaseSourceOracleDuplicateCandidate(
        source_artifact_id=f"base-expression:{sid}:sv",
        source_artifact_digest=source_digest,
        source_unit_path="/".join(source_path),
        oracle_unit_path="/".join(event_path),
        source_text_digest=source_text_digest,
        oracle_text_digest=oracle_text_digest,
        oracle_manifestation_id=oracle_manifestation_id,
        oracle_cutoff_date=oracle_cutoff_date,
        oracle_checkpoint_proof_id=checkpoint_proof_id,
        effect_scope_digest=effect_scope_digest,
    )


def _sv_base_source_oracle_omission_candidate(
    *,
    sid: str,
    master: Any,
    event: Mapping[str, object],
    source_effects: tuple[EffectRef, ...],
    commensurability: Any,
    source_sections: Mapping[str, IRNode],
    operation_action_type: str = "",
    segmentation_displaced: bool = False,
) -> SvBaseSourceOracleOmissionCandidate | None:
    """Build evidence for a base unit omitted by the selected oracle.

    This is deliberately comparison-only.  The helper joins one replay-only
    missing-right event to exactly one Swedish base-payload text unit and
    carries the typed effect scope/checkpoint as proof material.  It never
    changes the replay tree, and ambiguity (including repeated wording) is
    rejected rather than guessed.
    """

    from lawvm.replay_adjudication import OracleCommensurabilityStatus
    from lawvm.semantic.structure import semantic_structure_from_ir

    if getattr(commensurability, "status", None) is not OracleCommensurabilityStatus.EXACT_COMMENSURATE:
        return None
    if str(event.get("kind") or "").strip().lower() != "unit_missing_right":
        return None
    if segmentation_displaced:
        return None
    event_path_raw = event.get("semantic_path")
    if not isinstance(event_path_raw, (tuple, list)):
        return None
    replay_path = tuple(str(token) for token in event_path_raw)
    if not replay_path:
        return None
    replay_text = _normalize_source_oracle_witness(str(event.get("left_text") or ""))
    if not replay_text:
        return None
    source_section = source_sections.get(replay_path[0])
    if source_section is None:
        suffix_matches = tuple(
            node
            for key, node in source_sections.items()
            if key.endswith("/" + replay_path[0])
        )
        if len(suffix_matches) == 1:
            source_section = suffix_matches[0]
    if source_section is None:
        return None
    source_semantic = semantic_structure_from_ir(source_section)
    if source_semantic is None:
        return None
    matches = tuple(
        (path, _normalize_source_oracle_witness(text))
        for path, text in _semantic_text_paths(source_semantic)
        if path[-1] not in {"heading", "intro", "wording", "wrapUp"}
        if _normalize_source_oracle_witness(text) == replay_text
    )
    if len(matches) != 1:
        return None
    source_path, source_text = matches[0]
    if source_path != replay_path and operation_action_type.strip().lower() not in {
        "renumber",
        "move",
    }:
        return None
    if source_path != replay_path:
        oracle_cutoff = str(
            getattr(commensurability, "keeper_date_consolidated", "") or ""
        ).strip()
        if not oracle_cutoff:
            return None
        try:
            cutoff_date = date.fromisoformat(oracle_cutoff)
        except ValueError:
            return None
        relocation_effects = tuple(
            effect
            for effect in source_effects
            if _source_effect_touches_event_path(effect, source_path)
            or _source_effect_touches_event_path(effect, replay_path)
        )

        def _effect_before_cutoff(effect: EffectRef) -> bool:
            try:
                return date.fromisoformat(effect.source_instrument.effective) <= cutoff_date
            except ValueError:
                return False

        if not any(
            _effect_before_cutoff(effect)
            for effect in relocation_effects
            if effect.source_instrument.effective.strip()
        ):
            return None
    pair = getattr(master, "base_expression_source_pair", None)
    payload_bytes = getattr(pair, "payload_bytes", None)
    if not isinstance(payload_bytes, bytes) or not payload_bytes:
        return None
    oracle_manifestation_id = str(
        getattr(commensurability, "observed_manifestation_id", "") or ""
    ).strip()
    oracle_cutoff_date = str(
        getattr(commensurability, "keeper_date_consolidated", "") or ""
    ).strip()
    checkpoint_proof_id = str(
        getattr(getattr(commensurability, "checkpoint_proof", None), "proof_id", "")
        or ""
    ).strip()
    if not oracle_manifestation_id or not oracle_cutoff_date or not checkpoint_proof_id:
        return None
    relevant_effects = tuple(
        effect
        for effect in source_effects
        if _source_effect_touches_event_path(effect, source_path)
        or _source_effect_touches_event_path(effect, replay_path)
    )
    effect_scope = relevant_effects if relevant_effects else source_effects
    effect_scope_digest = hashlib.sha256(
        json.dumps(
            [
                {
                    "effect_id": effect.effect_id,
                    "target": str(effect.target_address),
                    "effective": effect.source_instrument.effective,
                }
                for effect in effect_scope
            ],
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()
    source_digest = hashlib.sha256(payload_bytes).hexdigest()
    source_text_digest = hashlib.sha256(source_text.encode()).hexdigest()
    replay_text_digest = hashlib.sha256(replay_text.encode()).hexdigest()
    return SvBaseSourceOracleOmissionCandidate(
        source_artifact_id=f"base-expression:{sid}:sv",
        source_artifact_digest=source_digest,
        source_unit_path="/".join(source_path),
        replay_unit_path="/".join(replay_path),
        source_text_digest=source_text_digest,
        replay_text_digest=replay_text_digest,
        oracle_manifestation_id=oracle_manifestation_id,
        oracle_cutoff_date=oracle_cutoff_date,
        oracle_checkpoint_proof_id=checkpoint_proof_id,
        effect_scope_digest=effect_scope_digest,
    )


def _semantic_section_score(
    sid: str,
    master: Any,
    *,
    text_scores: bool,
    lang: str = "fi",
    collect_event_rows: bool = False,
) -> _BenchSemanticScore:
    """Compute structural score and neutralized-section text score.

    The structural score already neutralizes known oracle/projection artifacts
    such as Finlex dropping a source ``crossHeading`` facet.  The ordinary full
    flattened Levenshtein path can count those same neutralized section diffs as
    text errors.  Preserve the raw full-text metric whenever structural has a
    real penalized diff; when structural is already perfect, allow the secondary
    text score to use the same neutralized section projection and never lower
    the raw full-text score.  Replay output is untouched; this is benchmark
    projection only.
    """
    from lawvm.core.ir_helpers import irnode_to_text
    from lawvm.core.ctsf import ctsf_telemetry
    from lawvm.finland.ctsf_fi_rules import FI_CTSF_WORDING_ELISIONS
    from lawvm.semantic.contracts import build_semantic_diff_support
    from lawvm.semantic.event_identity import (
        SemanticDiffEventIdentityContext,
        semantic_structure_digest,
    )
    from lawvm.semantic.structure import (
        semantic_structure_from_ir,
        semantic_structure_from_oracle,
    )
    from lawvm.tools.section_keys import (
        extract_ir_sections,
        extract_oracle_section_alternates,
        extract_oracle_sections,
        oracle_amb_alternate_match,
        reconcile_unique_unscoped_aliases,
    )
    from lawvm.finland.oracle_comparison import (
        is_segmentation_displacement_neutralized,
        segmentation_displacement_pairs,
    )
    from lawvm.finland.sv_difference_attribution import (
        SvDifferenceEvidence,
        SvSegmentationDisplacementWitness,
        attribute_sv_difference_events,
        sv_base_source_oracle_duplicate_projection_rule,
    )
    from lawvm.replay_adjudication import OracleCommensurabilityStatus
    from lawvm.tools.structural_review import is_oracle_content_absent
    from lawvm.xml_ingest import xml_element_to_text

    def clean_oracle_text(text: str) -> str:
        return _clean_oracle_section_text(text, lang=lang)

    oracle_root = _bench_oracle_tree(sid, lang=lang)
    if is_oracle_content_absent(oracle_root):
        return _empty_bench_semantic_score(
            -1.0,
            -1.0,
            comparison_status="NO_ORACLE_TREE",
        )

    replay_ir = _comparison_ir(master)
    replay_sections = extract_ir_sections(replay_ir)
    oracle_sections = extract_oracle_sections(oracle_root) if oracle_root is not None else {}
    # amb candidate set: the oracle version renderings extract_oracle_sections
    # discarded, keyed by the SAME (pre-reconcile) section key (aliased keys get
    # no alternates -> fall through to status-quo penalize, safe).
    oracle_alternates = (
        extract_oracle_section_alternates(oracle_root) if oracle_root is not None else {}
    )
    replay_sections, oracle_sections = reconcile_unique_unscoped_aliases(
        replay_sections,
        oracle_sections,
    )

    if not oracle_sections and replay_sections:
        # An XML body containing only excluded editorial/tombstone sections is
        # not a zero-length legal oracle.  Scoring replay-only sections here
        # would turn an unavailable comparison into a fabricated structural
        # mismatch and can dominate the corpus error (e.g. 1961/302).
        return _empty_bench_semantic_score(
            -1.0,
            -1.0,
            comparison_status="NO_ORACLE_SECS",
        )
    if not oracle_sections and not replay_sections:
        return _empty_bench_semantic_score(1.0, 1.0 if text_scores else -1.0)

    raw_lev = -1.0
    if text_scores:
        raw_replay_text = _clean(_levenshtein_comparison_text(master))
        raw_oracle_text = _clean_pre_normalized_oracle(
            get_ground_truth(
                sid,
                selector=_BENCH_CONSOLIDATED_SELECTOR,
                lang=lang,
            )
        )
        raw_lev = (
            -1.0
            if not raw_oracle_text
            else _levenshtein_ratio(raw_replay_text, raw_oracle_text)
        )
        if raw_lev < 0:
            text_scores = False
    section_keys = list(oracle_sections)
    section_keys.extend(key for key in replay_sections if key not in oracle_sections)
    # The late FI operation waist may intentionally omit an editorial ``part``
    # wrapper that the comparison projection retains.  Join only when the typed
    # target path has exactly one structural section-key suffix match; a bare
    # label or an ambiguous suffix remains unjoined rather than widening scope.
    terminal_section_key_by_target: dict[str, str] = {}
    for row in getattr(getattr(master, "products", None), "fi_sv_effect_terminal_account", ()) or ():
        rendered = _terminal_section_key(getattr(row, "target_address", None))
        if not rendered:
            continue
        candidates = tuple(
            key
            for key in section_keys
            if _typed_section_key_compatible(rendered, key)
        )
        if len(candidates) == 1:
            terminal_section_key_by_target.setdefault(rendered, candidates[0])

    non_editorial_count = 0
    penalized_count = 0
    event_counts: Counter[str] = Counter()
    penalized_event_counts: Counter[str] = Counter()
    sv_attribution_cause_counts: Counter[str] = Counter()
    sv_attribution_candidate_rule_counts: Counter[str] = Counter()
    sv_attribution_projection_rule_counts: Counter[str] = Counter()
    sv_attribution_raw_edit_mass: Counter[str] = Counter()
    sv_attribution_cnf_edit_mass: Counter[str] = Counter()
    amb_witnesses: list[str] = []
    event_rows: list[BenchSemanticDiffEventRow] = []
    replay_chunks: list[str] = []
    oracle_chunks: list[str] = []
    source_pathology_findings: tuple[object, ...] = (
        tuple(
            finding
            for finding in (getattr(master, "findings", ()) or ())
            if (
                str(getattr(finding, "kind", "")) == "ELAB.SOURCE_PATHOLOGY"
                or str(getattr(finding, "kind", "")).startswith("APPLY.UNCOVERED_BODY")
                or str(getattr(finding, "kind", ""))
                == "APPLY.ATOMIC_SUBSECTION_RELABEL_WAVE_BLOCKED"
                or str(getattr(finding, "kind", "")).startswith("BASE_")
                or str(getattr(finding, "kind", "")).startswith("SCAN.XML_INGEST")
                or str(getattr(finding, "kind", "")) == "LABEL_EID_DIVERGENCE"
                or str(getattr(finding, "kind", ""))
                == "SOURCE.ABRIDGED_BASE_CHAPTER_UNRECONSTRUCTABLE"
                or str(getattr(finding, "kind", ""))
                in {
                    "SOURCE.EXPRESSION_PAIR_STRUCTURE_DIVERGENCE",
                    "SOURCE.EXPRESSION_PAIR_STRUCTURE_RECONCILED",
                    "SOURCE.EXPRESSION_BASE_STRUCTURE_DIVERGENCE",
                    "SOURCE.EXPRESSION_PAIR_CONTRADICTION",
                    "ELAB.PAIRED_EXPRESSION_OPERATION_STRUCTURE_PROJECTION",
                }
            )
        )
        if lang == "sv"
        else ()
    )

    def terminal_rows_for_section(section_key: str) -> tuple[Any, ...]:
        """Join typed terminal rows to a section without inventing a label.

        ``FiSvEffectTerminal.target_address`` is the only admissible join key.
        A bare ``target_norm`` such as ``"8"`` is intentionally not used: the
        same section label can occur in several chapters/parts.
        """

        terminal_account = getattr(
            getattr(master, "products", None),
            "fi_sv_effect_terminal_account",
            (),
        )
        matched: list[Any] = []
        for row in terminal_account or ():
            rendered = _terminal_section_key(getattr(row, "target_address", None))
            if not rendered:
                continue
            joined_key = terminal_section_key_by_target.get(rendered, rendered)
            if joined_key == section_key or joined_key.startswith(section_key + "/"):
                matched.append(row)
        return tuple(matched)

    for key in section_keys:
        replay_node = replay_sections.get(key)
        oracle_node = oracle_sections.get(key)
        replay_sem = semantic_structure_from_ir(replay_node) if replay_node is not None else None
        oracle_sem = (
            semantic_structure_from_oracle(
                oracle_node,
                jurisdiction="sv" if lang == "sv" else "fi",
            )
            if oracle_node is not None
            else None
        )
        ctsf_report = (
            ctsf_telemetry(
                replay_sem, oracle_sem, wording_elisions=FI_CTSF_WORDING_ELISIONS
            )
            if replay_sem is not None and oracle_sem is not None
            else None
        )
        materialization_spec = getattr(
            getattr(master, "products", None), "materialization_spec", None
        )
        state_coordinate = str(getattr(materialization_spec, "as_of", "") or "bench")
        event_identity_context = SemanticDiffEventIdentityContext(
            work_id=sid,
            state_coordinate=state_coordinate,
            left_root_digest=semantic_structure_digest(replay_sem),
            right_root_digest=semantic_structure_digest(oracle_sem),
            comparison_scope=key,
        )
        support = build_semantic_diff_support(
            replay_sem,
            oracle_sem,
            event_identity_context=event_identity_context,
            ordinal_reader=fi_printed_ordinal_wording,
        )
        sd = support.get("semantic_diff")
        if not isinstance(sd, dict):
            continue
        events = sd.get("events", [])
        if not isinstance(events, list):
            events = []
        if sd.get("kind") == "editorial_only":
            if collect_event_rows:
                for event in events:
                    if isinstance(event, Mapping):
                        editorial_attribution = _editorial_event_attribution(
                            event,
                            language=lang,
                        )
                        if editorial_attribution[0]:
                            for cause in editorial_attribution[0]:
                                sv_attribution_cause_counts[cause] += 1
                        event_rows.append(
                            _bench_semantic_event_row(
                                work_id=sid,
                                language=lang,
                                state_coordinate=state_coordinate,
                                section_key=key,
                                left_root_digest=event_identity_context.left_root_digest,
                                right_root_digest=event_identity_context.right_root_digest,
                                event=event,
                                comparison_disposition="editorial",
                                attribution=editorial_attribution,
                            )
                        )
            continue

        non_editorial_count += 1
        event_attributions: dict[int, tuple[tuple[str, ...], int | None, int | None]] = {}
        event_candidate_rule_ids: dict[int, tuple[str, ...]] = {}
        event_attribution_witness_refs: dict[int, tuple[str, ...]] = {}
        event_candidate_witness_refs: dict[int, tuple[str, ...]] = {}
        event_duplicate_projection_rule_ids: dict[int, tuple[str, ...]] = {}
        event_terminal_evidence: dict[int, dict[str, str]] = {}
        event_source_pathology_codes: dict[int, tuple[str, ...]] = {}
        event_oracle_presentation_rule_ids: dict[int, tuple[str, ...]] = {}
        if (
            (sd.get("structural") or sd.get("label"))
            and replay_node is not None
            and oracle_node is not None
        ):
            replay_text = " ".join(irnode_to_text(replay_node).split())
            oracle_text = " ".join(xml_element_to_text(oracle_node).split())
            if (
                replay_text
                and oracle_text
                and finlex_oracle_relayout_text_key(replay_text)
                == finlex_oracle_relayout_text_key(oracle_text)
            ):
                # Comparison evidence only: sibling segmentation/relayout is
                # not a legal-state mutation and must never authorize replay.
                sd["exact_text_relayout"] = True
        if lang == "sv" and events:
            # Preserve an exact one-to-one displacement proof when attribution
            # is computed per event.  A pair without both producer identities
            # is not promoted across this seam; legacy projection rows remain
            # conservatively unclassified.
            segmentation_witnesses_by_event_id: dict[
                str, SvSegmentationDisplacementWitness
            ] = {}
            for pair in segmentation_displacement_pairs(events):
                left_event_id = pair.get("left_event_id", "").strip()
                right_event_id = pair.get("right_event_id", "").strip()
                normalized = pair.get("normalized", "").strip()
                if not left_event_id or not right_event_id or not normalized:
                    continue
                segmentation_witnesses_by_event_id[left_event_id] = (
                    SvSegmentationDisplacementWitness(
                        event_id=left_event_id,
                        counterpart_event_id=right_event_id,
                        normalized_text=normalized,
                        event_kind="unit_missing_right",
                        counterpart_kind="unit_missing_left",
                    )
                )
                segmentation_witnesses_by_event_id[right_event_id] = (
                    SvSegmentationDisplacementWitness(
                        event_id=right_event_id,
                        counterpart_event_id=left_event_id,
                        normalized_text=normalized,
                        event_kind="unit_missing_left",
                        counterpart_kind="unit_missing_right",
                    )
                )
            source_adjudication = getattr(master, "source_adjudication", None)
            if source_adjudication is None:
                source_adjudication = getattr(
                    getattr(master, "products", None), "source_adjudication", None
                )
            commensurability = getattr(source_adjudication, "commensurability", None)
            raw_status = getattr(commensurability, "status", None)
            if raw_status is not None:
                raw_status = OracleCommensurabilityStatus(
                    getattr(raw_status, "value", raw_status)
                )
            source_effects = getattr(getattr(master, "products", None), "source_effects", ())
            if source_effects is None:
                source_effects = ()
            source_sections: Mapping[str, IRNode] = {}
            base_ir = getattr(getattr(master, "ctx", None), "base_ir", None)
            if base_ir is not None:
                source_sections = extract_ir_sections(base_ir)
            base_payload_source_sections: Mapping[str, IRNode] = source_sections
            base_payload_source_ir = getattr(
                master, "base_expression_payload_source_ir", None
            )
            if base_payload_source_ir is not None:
                base_payload_source_sections = extract_ir_sections(
                    base_payload_source_ir
                )
            oracle_cutoff_date = str(
                getattr(commensurability, "keeper_date_consolidated", "") or ""
            ).strip()
            checkpoint_proof_id = str(
                getattr(
                    getattr(commensurability, "checkpoint_proof", None),
                    "proof_id",
                    "",
                )
                or ""
            ).strip()
            for event in events:
                if not isinstance(event, Mapping):
                    continue
                event_terminal_rows = _terminal_rows_for_event(
                    terminal_rows_for_section(key), event
                )
                terminal_evidence = _terminal_evidence_for_event_rows(
                    event_terminal_rows
                )
                source_effect_witnesses = _source_effect_witnesses_for_event(
                    source_effects=source_effects,
                    terminal_rows=event_terminal_rows,
                    work_id=sid,
                    event=event,
                    section_key=key,
                )
                source_pathology_codes = _source_pathology_codes_for_event(
                    event,
                    source_pathology_findings,
                    event_terminal_rows,
                    section_key=key,
                    work_id=sid,
                    source_effects=source_effects,
                )
                oracle_presentation_rule_ids = (
                    finlex_oracle_presentation_witness_rules(
                        str(event.get("left_text") or ""),
                        str(event.get("right_text") or ""),
                    )
                    if lang == "sv"
                    else ()
                )
                event_id = str(event.get("event_id") or "").strip()
                segmentation_displacement_witness = (
                    segmentation_witnesses_by_event_id.get(event_id)
                    if event_id
                    else None
                )
                base_source_oracle_candidate = _sv_base_source_oracle_candidate(
                    sid=sid,
                    master=master,
                    event=event,
                    source_effects=tuple(source_effects),
                    commensurability=commensurability,
                    source_sections=source_sections,
                )
                base_source_oracle_duplicate_candidate = (
                    _sv_base_source_oracle_duplicate_candidate(
                        sid=sid,
                        master=master,
                        event=event,
                        source_effects=tuple(source_effects),
                        commensurability=commensurability,
                        source_sections=base_payload_source_sections,
                        oracle_semantic=oracle_sem,
                    )
                )
                base_source_oracle_omission_candidate = (
                    _sv_base_source_oracle_omission_candidate(
                        sid=sid,
                        master=master,
                        event=event,
                        source_effects=tuple(source_effects),
                        commensurability=commensurability,
                        source_sections=base_payload_source_sections,
                        operation_action_type=str(
                            terminal_evidence.get("operation_action_type") or ""
                        ),
                        segmentation_displaced=(
                            segmentation_displacement_witness is not None
                        ),
                    )
                )
                attribution_rows = attribute_sv_difference_events(
                    evidence=SvDifferenceEvidence(
                        work_id=sid,
                        address=key,
                        observed_sv_comparison_state=(
                            getattr(commensurability, "observed_manifestation_id", "")
                            if commensurability is not None
                            else ""
                        ),
                        oracle_commensurability=raw_status,
                        exact_text_relayout=bool(sd.get("exact_text_relayout")),
                        source_pathology_codes=source_pathology_codes,
                        oracle_presentation_rule_ids=oracle_presentation_rule_ids,
                        ctsf_equal=(ctsf_report.ctsf_equal if ctsf_report is not None else None),
                        ctsf_residuals=(
                            (*ctsf_report.replay_residuals, *ctsf_report.oracle_residuals)
                            if ctsf_report is not None
                            else ()
                        ),
                        ctsf_elisions=(
                            (*ctsf_report.replay_elisions, *ctsf_report.oracle_elisions)
                            if ctsf_report is not None
                            else ()
                        ),
                        source_effect_witnesses=source_effect_witnesses,
                        oracle_cutoff_date=oracle_cutoff_date,
                        oracle_checkpoint_proof_id=checkpoint_proof_id,
                        base_source_oracle_candidate=base_source_oracle_candidate,
                        base_source_oracle_duplicate_candidate=(
                            base_source_oracle_duplicate_candidate
                        ),
                        base_source_oracle_omission_candidate=(
                            base_source_oracle_omission_candidate
                        ),
                        segmentation_displacement_witness=(
                            segmentation_displacement_witness
                        ),
                        **terminal_evidence,
                    ),
                    events=(event,),
                )
                event_source_pathology_codes[id(event)] = source_pathology_codes
                event_oracle_presentation_rule_ids[id(event)] = (
                    oracle_presentation_rule_ids
                )
                event_terminal_evidence[id(event)] = terminal_evidence
                event_candidate_rule_ids[id(event)] = tuple(
                    sorted(
                        {
                            rule_id
                            for row in attribution_rows
                            for rule_id in row.candidate_rule_ids
                        }
                    )
                )
                duplicate_projection_rule = (
                    sv_base_source_oracle_duplicate_projection_rule(
                        event_kind=str(event.get("kind") or ""),
                        attributions=attribution_rows,
                    )
                )
                event_duplicate_projection_rule_ids[id(event)] = (
                    (duplicate_projection_rule,)
                    if duplicate_projection_rule is not None
                    else ()
                )
                event_attribution_witness_refs[id(event)] = tuple(
                    sorted(
                        {
                            *{
                                f"oracle_presentation:{rule_id}"
                                for rule_id in oracle_presentation_rule_ids
                            },
                            *{
                                f"oracle_projection:{rule_id}"
                                for rule_id in event_duplicate_projection_rule_ids.get(
                                    id(event), ()
                                )
                            },
                            *{
                                f"{witness.rule_id}:{witness.event_id}->"
                                f"{witness.counterpart_event_id}"
                                for row in attribution_rows
                                for witness in (
                                    (row.segmentation_displacement_witness,)
                                    if row.segmentation_displacement_witness is not None
                                    else ()
                                )
                            },
                        }
                    )
                )
                event_candidate_witness_refs[id(event)] = tuple(
                    sorted(
                        {
                            *(
                                witness_ref
                                for row in attribution_rows
                                for candidate in row.oracle_suspect_candidates
                                for witness_ref in (
                                    f"effect:{candidate.effect_id}",
                                    f"source_provision:{candidate.source_provision_witness_id}",
                                    f"oracle_checkpoint:{candidate.checkpoint_proof_id}",
                                )
                            ),
                            *(
                                f"base_source:{candidate.source_artifact_id}:{candidate.source_unit_path}"
                                for row in attribution_rows
                                for candidate in (
                                    (row.base_source_oracle_candidate,)
                                    if row.base_source_oracle_candidate is not None
                                    else ()
                                )
                            ),
                            *(
                                f"base_source_duplicate:{candidate.source_artifact_id}:"
                                f"{candidate.source_unit_path}->{candidate.oracle_unit_path}"
                                for row in attribution_rows
                                for candidate in (
                                    (row.base_source_oracle_duplicate_candidate,)
                                    if row.base_source_oracle_duplicate_candidate
                                    is not None
                                    else ()
                                )
                            ),
                            *(
                                f"base_source_omission:{candidate.source_artifact_id}:"
                                f"{candidate.source_unit_path}->{candidate.replay_unit_path}"
                                for row in attribution_rows
                                for candidate in (
                                    (row.base_source_oracle_omission_candidate,)
                                    if row.base_source_oracle_omission_candidate
                                    is not None
                                    else ()
                                )
                            ),
                        }
                    )
                )
                event_attributions[id(event)] = (
                    tuple(sorted({row.cause.value for row in attribution_rows})),
                    sum((row.raw_edit_mass for row in attribution_rows), 0)
                    if attribution_rows
                    else None,
                    sum((row.cnf_edit_mass for row in attribution_rows), 0)
                    if attribution_rows
                    else None,
                )
                for row in attribution_rows:
                    cause = row.cause.value
                    sv_attribution_cause_counts[cause] += 1
                    for rule_id in row.candidate_rule_ids:
                        sv_attribution_candidate_rule_counts[rule_id] += 1
                    sv_attribution_raw_edit_mass[cause] += row.raw_edit_mass
                    sv_attribution_cnf_edit_mass[cause] += row.cnf_edit_mass
        has_diff = (
            bool(events)
            or bool(sd.get("structural", 0))
            or bool(sd.get("label", 0))
            or bool(sd.get("text", 0))
        )
        projection_rule_ids = _sv_oracle_duplicate_projection_rule_ids(
            language=lang,
            section_diff=sd,
            events=events,
            event_rule_ids=event_duplicate_projection_rule_ids,
        )
        duplicate_projection = bool(projection_rule_ids)
        if duplicate_projection:
            for rule_id in projection_rule_ids:
                sv_attribution_projection_rule_counts[rule_id] += len(events)
        neutralized = has_diff and (
            _section_diff_is_bench_neutralized(sd, events)
            or duplicate_projection
        )
        if has_diff and not neutralized and replay_node is not None:
            # amb: replay matched a genuine-but-not-chosen oracle version of this
            # exact slot -> source-attested, forgive the penalty + warn (the
            # oracle's version selection, not replay, was the mismatch source).
            amb_witness = oracle_amb_alternate_match(
                key,
                _clean(irnode_to_text(replay_node)),
                oracle_alternates.get(key),
                clean_oracle_text,
            )
            if amb_witness is not None:
                neutralized = True
                amb_witnesses.append(amb_witness)
                print(f"WARNING oracle suspect: version selection alternate match {amb_witness}")
        if has_diff and not neutralized:
            # Segmentation-displacement (amb-style): the SAME provision text
            # surfaces as both a unit_missing_left and a unit_missing_right in
            # this section -> one unit displaced to a different tree position,
            # zero information loss. Neutralize only when EXACT-normalized pairs
            # explain the section's ENTIRE diff (no unmatched/extra divergence);
            # a near-miss or genuinely-missing unit keeps the section penalized.
            seg_pairs = (
                segmentation_displacement_pairs(events)
                if is_segmentation_displacement_neutralized(sd, events)
                else []
            )
            if seg_pairs:
                neutralized = True
                for pair in seg_pairs:
                    witness = (
                        f"segmentation_displacement_match section={key} "
                        f"text=@{_seg_text_witness(pair['normalized'])}"
                    )
                    amb_witnesses.append(witness)
                    print(f"WARNING oracle suspect: segmentation displacement match {witness}")
        if collect_event_rows:
            comparison_disposition = "neutralized" if neutralized else "penalized"
            for event in events:
                if isinstance(event, Mapping):
                    event_rows.append(
                        _bench_semantic_event_row(
                            work_id=sid,
                            language=lang,
                            state_coordinate=state_coordinate,
                            section_key=key,
                            left_root_digest=event_identity_context.left_root_digest,
                            right_root_digest=event_identity_context.right_root_digest,
                            event=event,
                            comparison_disposition=comparison_disposition,
                            attribution=event_attributions.get(id(event), ((), None, None)),
                            attribution_witness_refs=event_attribution_witness_refs.get(
                                id(event), ()
                            ),
                            candidate_rule_ids=event_candidate_rule_ids.get(id(event), ()),
                            candidate_witness_refs=event_candidate_witness_refs.get(
                                id(event), ()
                            ),
                            source_pathology_codes=event_source_pathology_codes.get(id(event), ()),
                            oracle_presentation_rule_ids=event_oracle_presentation_rule_ids.get(
                                id(event), ()
                            ),
                            terminal_evidence=event_terminal_evidence.get(id(event)),
                        )
                    )
        for event in events:
            if isinstance(event, dict):
                event_counts[event.get("kind", "unknown")] += 1
        if has_diff and not neutralized:
            penalized_count += 1
            penalized_events_here = 0
            for event in events:
                if isinstance(event, dict):
                    penalized_event_counts[event.get("kind", "unknown")] += 1
                    penalized_events_here += 1
            if penalized_events_here == 0:
                # Section penalized via structural/label/text diff flags but with
                # no typed event entries. Record a typed residue family so the
                # structural error is never silently unexplained (the
                # unified-contract reconciliation invariant).
                for flag in ("structural", "label", "text"):
                    if sd.get(flag, 0):
                        penalized_event_counts[f"section_diff_{flag}"] += 1

        if not text_scores:
            continue
        replay_text = irnode_to_text(replay_node) if replay_node is not None else ""
        oracle_text = xml_element_to_text(oracle_node) if oracle_node is not None else ""
        if neutralized:
            cleaned = clean_oracle_text(oracle_text)
            replay_chunks.append(cleaned)
            oracle_chunks.append(cleaned)
        else:
            replay_chunks.append(_clean(replay_text))
            oracle_chunks.append(clean_oracle_text(oracle_text))

    structural_similarity = (
        1.0
        if non_editorial_count == 0
        else 1.0 - penalized_count / non_editorial_count
    )
    if not text_scores:
        adjusted_lev = -1.0
    else:
        adjusted_lev = raw_lev
        if structural_similarity == 1.0:
            section_oracle_text = "".join(oracle_chunks)
            if section_oracle_text:
                section_lev = _levenshtein_ratio(
                    "".join(replay_chunks),
                    section_oracle_text,
                )
                adjusted_lev = max(adjusted_lev, section_lev)
    return _BenchSemanticScore(
        structural_similarity=structural_similarity,
        adjusted_levenshtein_similarity=adjusted_lev,
        event_counts=event_counts,
        penalized_event_counts=penalized_event_counts,
        sv_attribution_cause_counts=sv_attribution_cause_counts,
        sv_attribution_candidate_rule_counts=sv_attribution_candidate_rule_counts,
        sv_attribution_projection_rule_counts=sv_attribution_projection_rule_counts,
        sv_attribution_raw_edit_mass=sv_attribution_raw_edit_mass,
        sv_attribution_cnf_edit_mass=sv_attribution_cnf_edit_mass,
        amb_alternate_witnesses=tuple(amb_witnesses),
        event_rows=tuple(event_rows),
    )


def _structural_review_language(lang: str) -> str:
    """Map the bench's expression tag to structural-review's language waist.

    The bench uses ``fi``/``sv`` for its expression lane, while the older
    structural-review API names the Finnish expression ``fin``.  Keep that
    spelling adaptation at this projection seam; callers must still pass the
    language explicitly so a Swedish diagnostic cannot silently compare
    against the Finnish oracle.
    """
    if lang in {"fi", "fin"}:
        return "fin"
    if lang == "sv":
        return "sv"
    raise ValueError(f"unsupported Finland bench structural language {lang!r}")


def bench_penalized_section_keys(
    sid: str,
    master: Any,
    *,
    lang: str = "fi",
) -> tuple[set[str], bool]:
    """Return ``(penalized_keys, oracle_absent)`` for a statute.

    ``penalized_keys`` is the exact set of section keys the bench's
    ``_structural_sim`` scores against (i.e. the sections that count against
    the similarity metric).  A key is penalized iff it has a non-editorial
    semantic diff with real events/structure AND none of the bench
    neutralization filters apply.  This is the view the bench actually
    penalizes — distinct from the consolidated-oracle text comparison
    ``oracle_check`` uses — and lets consumers (e.g. bench-triage) reconcile
    their classification with what the bench scores.

    The section keys are produced by ``compute_statute_section_diffs`` (via
    ``section_keys.extract_ir_sections`` / ``extract_oracle_sections``), the
    same key space ``oracle_check._classify_statute`` uses, so the two are
    directly comparable.
    """
    from lawvm.tools.structural_review import (
        compute_statute_section_diffs,
        _sections_with_diffs,
    )

    sections, oracle_absent = compute_statute_section_diffs(
        sid,
        oracle_selector_mode="bench_comparable",
        replay_master=master,
        support_mode="diff_only",
        lang=_structural_review_language(lang),
    )
    if oracle_absent:
        return set(), True
    non_editorial = {
        k: v
        for k, v in sections.items()
        if v.get("semantic_diff", {}).get("kind") != "editorial_only"
    }
    penalized: set[str] = set()
    for sec_key, sd, events in _sections_with_diffs({"sections": non_editorial}):
        if _section_diff_is_bench_neutralized(sd, events):
            continue
        if non_editorial.get(sec_key, {}).get("amb_alternate_match"):
            continue  # replay matched a non-chosen attested oracle version (amb)
        if non_editorial.get(sec_key, {}).get("seg_displacement_match"):
            continue  # whole-section diff is a unit displaced in the tree (zero info loss)
        penalized.add(sec_key)
    return penalized, False


def _structural_sim(
    sid: str,
    master: Any,
    *,
    lang: str = "fi",
) -> tuple[float, Counter[str]]:
    """Structural section score — consistent with ``structural-review --dump``.

    Returns ``(sim, event_counts)`` where:
    - ``sim`` is the fraction of non-editorial sections with no semantic diff
      events.  Sections only in oracle or only in replay each count as one
      divergence.  Editorial-only (kumottu tombstone) sections are excluded from
      both numerator and denominator.  Returns -1.0 if oracle is absent.
    - Sections whose only diffs are oracle-side crossHeading deficiencies
      (``facet_removed`` with ``facet_kind='heading'``) are not penalised.
    - Sections whose only diffs are flat→merged digit renesting encoding
      differences (same content, different structural layout) are not penalised.
    - Sections whose only diffs are wording changes where both sides are equal
      after removing all spaces (OCR word-fusion source pathology) are not penalised.
    - ``event_counts`` is a ``Counter`` of semantic diff event kinds across all
      diverging sections (e.g. ``unit_missing_left``, ``wording_text_changed``).
    """
    from lawvm.tools.structural_review import (
        compute_statute_section_diffs,
        _sections_with_diffs,
    )

    sections, oracle_absent = compute_statute_section_diffs(
        sid,
        oracle_selector_mode="bench_comparable",
        replay_master=master,
        support_mode="diff_only",
        lang=_structural_review_language(lang),
    )
    if oracle_absent:
        return -1.0, Counter()
    non_editorial = {
        k: v for k, v in sections.items()
        if v.get("semantic_diff", {}).get("kind") != "editorial_only"
    }
    if not non_editorial:
        return 1.0, Counter()
    diffs = _sections_with_diffs({"sections": non_editorial})
    event_counts: Counter[str] = Counter()
    penalised = 0
    for _sec_key, sd, events in diffs:
        for event in events:
            event_counts[event.get("kind", "unknown")] += 1
        if _section_diff_is_bench_neutralized(sd, events):
            continue
        if non_editorial.get(_sec_key, {}).get("amb_alternate_match"):
            continue  # replay matched a non-chosen attested oracle version (amb)
        penalised += 1
    return 1.0 - penalised / len(non_editorial), event_counts


def _score_sections_structural(
    sections: dict[str, Any],
) -> tuple[float, int, int, Counter[str]]:
    """Structural score for a pre-computed ``sections`` map.

    Factored out of :func:`_structural_sim` so alternate oracle-selector code
    paths (e.g. the all-historical-PIT mode) reuse the IDENTICAL neutralization
    + penalty accounting that produces the headline number, rather than
    reimplementing it. Returns ``(sim, n_non_editorial, n_penalized, events)``;
    ``sim`` is ``1.0`` when there are no non-editorial sections.
    """
    from lawvm.tools.structural_review import _sections_with_diffs

    non_editorial = {
        k: v for k, v in sections.items()
        if v.get("semantic_diff", {}).get("kind") != "editorial_only"
    }
    if not non_editorial:
        return 1.0, 0, 0, Counter()
    diffs = _sections_with_diffs({"sections": non_editorial})
    event_counts: Counter[str] = Counter()
    penalised = 0
    for _sec_key, sd, events in diffs:
        for event in events:
            event_counts[event.get("kind", "unknown")] += 1
        if _section_diff_is_bench_neutralized(sd, events):
            continue
        if non_editorial.get(_sec_key, {}).get("amb_alternate_match"):
            continue  # replay matched a non-chosen attested oracle version (amb)
        penalised += 1
    return (
        1.0 - penalised / len(non_editorial),
        len(non_editorial),
        penalised,
        event_counts,
    )


def _structural_sim_at_selector(
    sid: str,
    *,
    oracle_selector: Any,
    as_of: str,
    corpus: Any = None,
    lang: str = "fi",
) -> tuple[float, int, int, Counter[str]]:
    """Structural score of ``legal_pit`` replay@as_of vs one EXPLICIT oracle.

    This is the all-historical-PIT (``--mode all_pit``) per-snapshot scorer. It
    threads an explicit ``ConsolidatedArtifactSelector`` (typically
    ``exact_embedded_version(version_tag)``) and an ISO ``as_of`` cutoff through
    ``compute_statute_section_diffs``, then scores with the SAME machinery
    :func:`_structural_sim` uses (via :func:`_score_sections_structural`), so
    per-snapshot numbers are commensurable with the headline metric.

    Returns ``(sim, n_non_editorial, n_penalized, events)``; ``sim`` is
    ``-1.0`` when the oracle content is absent for this version.
    """
    from lawvm.tools.structural_review import compute_statute_section_diffs

    sections, oracle_absent = compute_statute_section_diffs(
        sid,
        corpus=corpus,
        mode="legal_pit",
        oracle_selector=oracle_selector,
        as_of=as_of,
        support_mode="diff_only",
        lang=_structural_review_language(lang),
    )
    if oracle_absent:
        return -1.0, 0, 0, Counter()
    return _score_sections_structural(sections)


def _score_one(
    sid: str,
    mode: Literal["official_consolidation", "legal_pit"] = "official_consolidation",
    *,
    diagnostic_replay: bool = False,
) -> tuple[str, float, str]:
    if is_known_missing_source(sid):
        return sid, -1.0, "SOURCE_UNAVAILABLE"
    try:
        master, _warning_counts = _run_replay_with_bench_warning_capture(
            sid,
            mode=mode,
            diagnostic_replay=diagnostic_replay,
            replay_kwargs={
                "quiet": not diagnostic_replay,
                "build_full_products": True,
                "include_attachment_supplements": False,
                "oracle_selector": _BENCH_CONSOLIDATED_SELECTOR,
            },
        )
        sim, _events = _structural_sim(sid, master)
        if sim < 0:
            return sid, -1.0, "NO_TRUTH"
        return sid, sim, "OK"
    except (NameError, TypeError, AttributeError):
        raise  # programming bugs — fail loud
    # lawvm-failloud: FI score tuple preserves the typed status/error witness.
    except Exception as e:
        from lawvm.finland.expression_lane import ExpressionLaneSourceMissing

        if isinstance(e, ExpressionLaneSourceMissing):
            status, _diagnostics = _expression_lane_source_unavailable(e)
            return sid, -1.0, status
        blocked = _bench_typed_blocked_residual(e)
        if blocked is not None:
            status, _diagnostics = blocked
            return sid, -1.0, status
        return sid, -1.0, str(e)


def _collect_bench_semantic_event_evidence(
    sid: str,
    master: Any,
    *,
    text_scores: bool,
    lang: str,
    semantic_event_rows_out: list[BenchSemanticDiffEventRow],
    warning_counts: Counter[str],
) -> tuple[_BenchSemanticScore, Counter[str]]:
    """Collect comparison evidence without granting it scoring authority.

    A Swedish row can be deliberately excluded from the accuracy denominator
    when its oracle checkpoint or terminal source-effect account is not
    commensurate.  The exclusion must not make the row disappear from the
    evidence ledger: when the caller requested the semantic sidecar, still run
    the typed comparison and retain its events, causes, and structural event
    counts.  The returned score remains observational; callers keep the
    exclusion status and never use these events to authorize replay.
    """

    semantic_score = _semantic_section_score(
        sid,
        master,
        text_scores=text_scores,
        lang=lang,
        collect_event_rows=True,
    )
    semantic_event_rows_out.extend(semantic_score.event_rows)
    merged = _merge_bench_structural_diagnostics(
        warning_counts,
        semantic_score.event_counts,
    )
    if lang == "sv":
        merged = _merge_sv_attribution_diagnostics(merged, semantic_score)
    return semantic_score, merged


def _score_one_with_warning_summary(
    sid: str,
    mode: Literal["official_consolidation", "legal_pit"] = "official_consolidation",
    *,
    diagnostic_replay: bool = False,
    fast: bool = False,
    text_scores: bool = True,
    replay_elapsed_out: list[float] | None = None,
    lang: str = "fi",
    semantic_event_rows_out: list[BenchSemanticDiffEventRow] | None = None,
    terminal_coverage_out: list[FiSvEffectTerminalCoverage] | None = None,
) -> tuple[str, float, str, float, Counter[str]]:
    """Return (sid, struct_sim, status, lev_sim, warning_counts).

    If *fast* is True, skip the expensive structural diff and use only
    the Levenshtein text similarity as both primary and secondary metric.
    This roughly halves per-statute bench time.
    """
    if is_known_missing_source(sid):
        return sid, -1.0, "SOURCE_UNAVAILABLE", -1.0, Counter()
    try:
        replay_started = time.perf_counter()
        try:
            master, warning_counts = _run_replay_with_bench_warning_capture(
                sid,
                mode=mode,
                diagnostic_replay=diagnostic_replay,
                replay_kwargs={
                    "quiet": not diagnostic_replay,
                    "build_full_products": True,
                    "include_attachment_supplements": False,
                    "oracle_selector": _BENCH_CONSOLIDATED_SELECTOR,
                },
                lang=lang,
            )
        finally:
            if replay_elapsed_out is not None:
                replay_elapsed_out.append(time.perf_counter() - replay_started)
        non_scored_status: str | None = None
        if lang == "sv":
            coverage_status, warning_counts = _sv_terminal_coverage(
                master,
                warning_counts,
                coverage_out=terminal_coverage_out,
            )
            if coverage_status is not None:
                non_scored_status = coverage_status
            else:
                non_scored_status, warning_counts = _sv_oracle_commensurability(
                    master,
                    warning_counts,
                )
            if non_scored_status is not None and semantic_event_rows_out is None:
                return sid, -1.0, non_scored_status, -1.0, warning_counts
        else:
            # FI replay products carry the same typed checkpoint proof. Join
            # it into the diagnostic/manifest account without changing the
            # historical Finnish score denominator.
            _ignored_status, warning_counts = _fi_oracle_commensurability(
                master,
                warning_counts,
            )
        if fast:
            # Fast mode has no semantic comparison from which to produce event
            # rows.  Preserve the historical non-scored disposition exactly.
            if non_scored_status is not None:
                return sid, -1.0, non_scored_status, -1.0, warning_counts
            lev_sim = _lev_sim_fast(sid, master, lang=lang) if text_scores else -1.0
            # Use lev as primary metric too; skip structural diff
            if lev_sim < 0:
                return sid, -1.0, "NO_TRUTH", lev_sim, warning_counts
            return sid, lev_sim, "OK", lev_sim, warning_counts
        if semantic_event_rows_out is not None:
            semantic_score, warning_counts = _collect_bench_semantic_event_evidence(
                sid,
                master,
                text_scores=text_scores,
                lang=lang,
                semantic_event_rows_out=semantic_event_rows_out,
                warning_counts=warning_counts,
            )
        else:
            semantic_score = _semantic_section_score(
                sid,
                master,
                text_scores=text_scores,
                lang=lang,
            )
        if semantic_event_rows_out is None:
            warning_counts = _merge_bench_structural_diagnostics(
                warning_counts,
                semantic_score.event_counts,
            )
            if lang == "sv":
                warning_counts = _merge_sv_attribution_diagnostics(
                    warning_counts, semantic_score
                )
        if non_scored_status is not None:
            return sid, -1.0, non_scored_status, -1.0, warning_counts
        if semantic_score.comparison_status != "OK":
            return (
                sid,
                -1.0,
                semantic_score.comparison_status,
                semantic_score.adjusted_levenshtein_similarity,
                warning_counts,
            )
        sim = semantic_score.structural_similarity
        lev_sim = semantic_score.adjusted_levenshtein_similarity
        if sim < 0:
            return sid, -1.0, "NO_TRUTH", lev_sim, warning_counts
        return sid, sim, "OK", lev_sim, warning_counts
    except (NameError, TypeError, AttributeError):
        raise  # programming bugs — fail loud
    # lawvm-failloud: semantic FI score tuple preserves the typed status/error witness.
    except Exception as e:
        from lawvm.finland.expression_lane import ExpressionLaneSourceMissing

        if isinstance(e, ExpressionLaneSourceMissing):
            status, diagnostics = _expression_lane_source_unavailable(e)
            return sid, -1.0, status, -1.0, diagnostics
        blocked = _bench_typed_blocked_residual(e)
        if blocked is not None:
            status, diagnostics = blocked
            return sid, -1.0, status, -1.0, diagnostics
        return sid, -1.0, str(e), -1.0, Counter()


# ---------------------------------------------------------------------------
# Unified cross-jurisdiction bench contract — Finland adapter
#
# The Finland comparator re-houses the existing structural/Levenshtein numbers
# into a contract BenchUnitResult without changing them. Registered at import
# time under the "fi" key; see lawvm.core.bench_comparator_registry and
# notes/UNIFIED_BENCH_CONTRACT.md.
# ---------------------------------------------------------------------------


def _fi_status_to_bench_status(fi_status: str) -> "BenchStatus":
    from lawvm.core.bench_contract import BenchStatus

    if fi_status == "OK":
        return BenchStatus.SCORED
    if fi_status == "SOURCE_UNAVAILABLE":
        return BenchStatus.SOURCE_UNAVAILABLE
    if fi_status == _ORACLE_STALE_DIAGNOSIS:
        return BenchStatus.ORACLE_STALE
    if fi_status == _BLOCKED_RESIDUAL_STATUS:
        return BenchStatus.BLOCKED_RESIDUAL
    if fi_status in _SV_ORACLE_NONCOMMENSURABLE_STATUSES:
        # The shared contract has one non-scored oracle axis. Preserve the
        # exact FI/SV disposition in ``raw_status``/manifest evidence rather
        # than misreporting an older/newer checkpoint as a crash.
        return BenchStatus.ORACLE_STALE
    if fi_status in {"NO_TRUTH", "NO_ORACLE_TREE", "NO_ORACLE_SECS"}:
        return BenchStatus.NO_TRUTH
    # Any other string is an exception message — a genuine crash.
    return BenchStatus.CRASH


def _bench_oracle_provenance_witnesses(sid: str) -> tuple[str, ...]:
    """Surface the oracle-selection qualifier as opaque witness pointers.

    A score is valid even when the oracle it scored against was accepted only
    under the 180-day Finlex-ahead tolerance, or when other candidate artifacts
    were screened out as incomparable.  That qualifier must be *visible* — an
    ordinary OK score with no qualifier would silently hide that the oracle was
    tolerance-accepted.  This reads the same cached selection the score used
    (no re-selection, no score change) and returns witness strings only when
    there is something to surface.
    """
    from lawvm.finland.corpus import get_oracle_selection_provenance

    provenance = get_oracle_selection_provenance(
        sid, selector=_BENCH_CONSOLIDATED_SELECTOR
    )
    if provenance is None:
        return ()
    witnesses: list[str] = []
    if provenance.tolerance_applied:
        witnesses.append(
            "oracle_selected_under_180day_tolerance"
            f" version_tag={provenance.chosen_version_tag}"
        )
    if provenance.rejected_version_tags:
        witnesses.append(
            "oracle_candidates_rejected_incomparable="
            + ",".join(provenance.rejected_version_tags)
        )
    return tuple(witnesses)


def fi_bench_unit_result(
    sid: str,
    mode: Literal["official_consolidation", "legal_pit"] = "official_consolidation",
    *,
    diagnostic_replay: bool = False,
    fast: bool = False,
    text_scores: bool = True,
    lang: Literal["fi", "sv"] = "fi",
) -> "BenchUnitResult":
    """Finland bench comparator — emit a contract ``BenchUnitResult`` for *sid*.

    ``lang`` selects the expression/oracle lane explicitly.  The jurisdiction
    comparator is shared by FI and FI–SV; defaulting to Finnish is retained for
    the historical FI API, but an SV caller must pass ``lang="sv"`` so the
    replay source pair, oracle, and checkpoint disposition stay on the same
    language lane.

    Maps the existing Finland fidelity numbers onto the two contract error axes
    without changing them:

    - ``structural_err = 1 - structural section similarity`` (``None`` in the
      ``fast`` path, which has no structural axis).
    - ``text_err = 1 - adjusted Levenshtein similarity`` (``None`` when no text
      score was computed).
    - ``residue_buckets`` = the typed structural-diff event families drawn from
      the **penalized** sections, so the structural error reconciles with its
      residue (see ``check_residue_reconciliation``).
    """
    from lawvm.core.bench_contract import BenchStatus, BenchUnitResult

    if lang not in {"fi", "sv"}:
        raise ValueError(f"unsupported Finland bench expression language {lang!r}")

    if is_known_missing_source(sid):
        return BenchUnitResult(unit_id=sid, bench_unit_status=BenchStatus.SOURCE_UNAVAILABLE)

    try:
        master, _warning_counts = _run_replay_with_bench_warning_capture(
            sid,
            mode=mode,
            diagnostic_replay=diagnostic_replay,
            replay_kwargs={
                "quiet": not diagnostic_replay,
                "build_full_products": True,
                "include_attachment_supplements": False,
                "oracle_selector": _BENCH_CONSOLIDATED_SELECTOR,
            },
            lang=lang,
        )
        warning_counts = _warning_counts
        checkpoint_witnesses: tuple[str, ...] = ()
        if lang == "sv":
            coverage_status, warning_counts = _sv_terminal_coverage(
                master,
                warning_counts,
            )
            if coverage_status is not None:
                return BenchUnitResult(
                    unit_id=sid,
                    bench_unit_status=_fi_status_to_bench_status(coverage_status),
                    witnesses=tuple(
                        sorted(
                            key
                            for key, value in warning_counts.items()
                            if value and key.startswith("fi_sv_terminal_coverage")
                        )
                    ),
                )
            stale_status, warning_counts = _sv_oracle_commensurability(
                master,
                warning_counts,
            )
            if stale_status is not None:
                return BenchUnitResult(
                    unit_id=sid,
                    bench_unit_status=_fi_status_to_bench_status(stale_status),
                    witnesses=tuple(
                        sorted(
                            key
                            for key, value in warning_counts.items()
                            if value and key.startswith("oracle_")
                        )
                    ),
                )
        else:
            _ignored_status, warning_counts = _fi_oracle_commensurability(
                master,
                warning_counts,
            )
            checkpoint_witnesses = tuple(
                sorted(
                    key
                    for key, value in warning_counts.items()
                    if value and key.startswith("oracle_")
                )
            )
        if fast:
            lev_sim = _lev_sim_fast(sid, master, lang=lang) if text_scores else -1.0
            if lev_sim < 0:
                return BenchUnitResult(unit_id=sid, bench_unit_status=BenchStatus.NO_TRUTH)
            # Fast path has no structural axis — only the text axis is attempted.
            return BenchUnitResult(
                unit_id=sid,
                bench_unit_status=BenchStatus.SCORED,
                structural_err=None,
                text_err=1.0 - lev_sim,
                witnesses=(
                    *checkpoint_witnesses,
                    *_bench_oracle_provenance_witnesses(sid),
                ),
            )

        score = _semantic_section_score(
            sid,
            master,
            text_scores=text_scores,
            lang=lang,
        )
        sim = score.structural_similarity
        if sim < 0:
            comparison_status = score.comparison_status
            if comparison_status == "OK":
                comparison_status = "NO_TRUTH"
            return BenchUnitResult(
                unit_id=sid,
                bench_unit_status=_fi_status_to_bench_status(
                    comparison_status
                ),
            )
        lev_sim = score.adjusted_levenshtein_similarity
        text_err = None if lev_sim < 0 else 1.0 - lev_sim
        residue = {k: int(v) for k, v in score.penalized_event_counts.items() if v}
        return BenchUnitResult(
            unit_id=sid,
            bench_unit_status=BenchStatus.SCORED,
            structural_err=1.0 - sim,
            text_err=text_err,
            residue_buckets=residue,
            witnesses=(
                *checkpoint_witnesses,
                *_bench_oracle_provenance_witnesses(sid),
                *score.amb_alternate_witnesses,
            ),
        )
    except (NameError, TypeError, AttributeError):
        raise  # programming bugs — fail loud
    # lawvm-failloud: BenchUnitResult carries CRASH and the exception witness.
    except Exception as e:
        blocked = _bench_typed_blocked_residual(e)
        if blocked is not None:
            status, diagnostics = blocked
            return BenchUnitResult(
                unit_id=sid,
                bench_unit_status=_fi_status_to_bench_status(status),
                witnesses=tuple(sorted(diagnostics)),
            )
        return BenchUnitResult(
            unit_id=sid,
            bench_unit_status=BenchStatus.CRASH,
            witnesses=(str(e),),
        )


def _register_fi_bench_comparator() -> None:
    from lawvm.core.bench_comparator_registry import register_bench_comparator

    register_bench_comparator("fi", fi_bench_unit_result)


_register_fi_bench_comparator()


def _section_score(
    sid: str,
    *,
    diagnostic_replay: bool = False,
    mode: Literal["official_consolidation", "legal_pit"] = "official_consolidation",
    lang: str = "fi",
) -> tuple[str, float, float, str]:
    """Return (sid, text_sim, section_sim, status).

    text_sim:    standard Levenshtein on full text (existing metric).
    section_sim: mean per-section Levenshtein similarity.

    Sections matched by normalized label (same normalization as diff.py).
    Oracle sections with no matching replay section score 0.
    Extra replay sections not in oracle are ignored (they don't inflate the mean).
    """
    if is_known_missing_source(sid):
        return sid, -1.0, -1.0, "SOURCE_UNAVAILABLE"
    try:
        from lawvm.tools.section_keys import (
            extract_ir_sections,
            extract_oracle_sections,
            reconcile_unique_unscoped_aliases,
        )

        master, _warning_counts = _run_replay_with_bench_warning_capture(
            sid,
            mode=mode,
            diagnostic_replay=diagnostic_replay,
            replay_kwargs={
                "quiet": not diagnostic_replay,
                "build_full_products": True,
                "include_attachment_supplements": False,
                "oracle_selector": _BENCH_CONSOLIDATED_SELECTOR,
            },
            lang=lang,
        )

        # Full-text similarity (existing metric)
        c_res = _clean(_levenshtein_comparison_text(master))
        c_truth = _clean_pre_normalized_oracle(
            get_ground_truth(
                sid,
                selector=_BENCH_CONSOLIDATED_SELECTOR,
                lang=lang,
            )
        )
        if not c_truth:
            return sid, -1.0, -1.0, "NO_TRUTH"
        text_sim = _levenshtein_ratio(c_res, c_truth)

        # Section-level similarity. Keys are full provision paths where needed,
        # so duplicate section numbers across chapters compare correctly.
        oracle_root = _bench_oracle_tree(sid, lang=lang)
        if oracle_root is None:
            return sid, text_sim, -1.0, "NO_ORACLE_TREE"

        replay_secs = extract_ir_sections(_comparison_ir(master))
        oracle_secs = extract_oracle_sections(oracle_root)
        replay_secs, oracle_secs = reconcile_unique_unscoped_aliases(replay_secs, oracle_secs)

        if not oracle_secs:
            return sid, text_sim, -1.0, "NO_ORACLE_SECS"

        scores: list[float] = []
        for key, o_el in oracle_secs.items():
            r_node = replay_secs.get(key)
            if r_node is None:
                scores.append(0.0)
                continue
            from lawvm.core.ir_helpers import irnode_to_text
            from lawvm.xml_ingest import xml_element_to_text
            norm = get_oracle_text_normalizer("fi")

            r_text = re.sub(r"[^a-z0-9äöå]", "", irnode_to_text(r_node).lower())
            o_raw = xml_element_to_text(o_el)
            o_norm = norm(o_raw)
            o_text = re.sub(r"[^a-z0-9äöå]", "", o_norm.lower())
            if not r_text and not o_text:
                scores.append(1.0)
            elif not r_text or not o_text:
                scores.append(0.0)
            else:
                scores.append(_levenshtein_ratio(r_text, o_text))

        section_sim = sum(scores) / len(scores)
        return sid, text_sim, section_sim, "OK"

    except (NameError, TypeError, AttributeError):
        raise  # programming bugs — fail loud
    # lawvm-failloud: section score tuple preserves the typed status/error witness.
    except Exception as e:
        from lawvm.finland.expression_lane import ExpressionLaneSourceMissing

        if isinstance(e, ExpressionLaneSourceMissing):
            status, _diagnostics = _expression_lane_source_unavailable(e)
            return sid, -1.0, -1.0, status
        blocked = _bench_typed_blocked_residual(e)
        if blocked is not None:
            status, _diagnostics = blocked
            return sid, -1.0, -1.0, status
        return sid, -1.0, -1.0, str(e)


def _section_score_with_warning_summary(
    sid: str,
    *,
    diagnostic_replay: bool = False,
    mode: Literal["official_consolidation", "legal_pit"] = "official_consolidation",
    replay_elapsed_out: list[float] | None = None,
    lang: str = "fi",
    semantic_event_rows_out: list[BenchSemanticDiffEventRow] | None = None,
    terminal_coverage_out: list[FiSvEffectTerminalCoverage] | None = None,
) -> tuple[str, float, float, str, Counter[str]]:
    if is_known_missing_source(sid):
        return sid, -1.0, -1.0, "SOURCE_UNAVAILABLE", Counter()
    try:
        from lawvm.tools.section_keys import (
            extract_ir_sections,
            extract_oracle_sections,
            reconcile_unique_unscoped_aliases,
        )

        replay_started = time.perf_counter()
        try:
            master, warning_counts = _run_replay_with_bench_warning_capture(
                sid,
                mode=mode,
                diagnostic_replay=diagnostic_replay,
                replay_kwargs={
                    "quiet": not diagnostic_replay,
                    "build_full_products": True,
                    "include_attachment_supplements": False,
                    "oracle_selector": _BENCH_CONSOLIDATED_SELECTOR,
                },
                lang=lang,
            )
        finally:
            if replay_elapsed_out is not None:
                replay_elapsed_out.append(time.perf_counter() - replay_started)

        non_scored_status: str | None = None
        if lang == "sv":
            coverage_status, warning_counts = _sv_terminal_coverage(
                master,
                warning_counts,
                coverage_out=terminal_coverage_out,
            )
            if coverage_status is not None:
                non_scored_status = coverage_status
            else:
                non_scored_status, warning_counts = _sv_oracle_commensurability(
                    master,
                    warning_counts,
                )
            if non_scored_status is not None:
                if semantic_event_rows_out is None:
                    return sid, -1.0, -1.0, non_scored_status, warning_counts
                _semantic_score, warning_counts = (
                    _collect_bench_semantic_event_evidence(
                        sid,
                        master,
                        text_scores=False,
                        lang=lang,
                        semantic_event_rows_out=semantic_event_rows_out,
                        warning_counts=warning_counts,
                    )
                )
                return sid, -1.0, -1.0, non_scored_status, warning_counts
        else:
            _ignored_status, warning_counts = _fi_oracle_commensurability(
                master,
                warning_counts,
            )

        c_res = _clean(_levenshtein_comparison_text(master))
        c_truth = _clean_pre_normalized_oracle(
            get_ground_truth(sid, selector=_BENCH_CONSOLIDATED_SELECTOR, lang=lang)
        )
        if not c_truth:
            return sid, -1.0, -1.0, "NO_TRUTH", warning_counts
        text_sim = _levenshtein_ratio(c_res, c_truth)

        oracle_root = _bench_oracle_tree(sid, lang=lang)
        if oracle_root is None:
            return sid, text_sim, -1.0, "NO_ORACLE_TREE", warning_counts

        replay_secs = extract_ir_sections(_comparison_ir(master))
        oracle_secs = extract_oracle_sections(oracle_root)
        replay_secs, oracle_secs = reconcile_unique_unscoped_aliases(replay_secs, oracle_secs)

        if not oracle_secs:
            return sid, text_sim, -1.0, "NO_ORACLE_SECS", warning_counts

        scores: list[float] = []
        for key, o_el in oracle_secs.items():
            r_node = replay_secs.get(key)
            if r_node is None:
                scores.append(0.0)
                continue
            from lawvm.core.ir_helpers import irnode_to_text
            from lawvm.xml_ingest import xml_element_to_text
            norm = get_oracle_text_normalizer("fi")

            r_text = re.sub(r"[^a-z0-9äöå]", "", irnode_to_text(r_node).lower())
            o_raw = xml_element_to_text(o_el)
            o_norm = norm(o_raw)
            o_text = re.sub(r"[^a-z0-9äöå]", "", o_norm.lower())
            if not r_text and not o_text:
                scores.append(1.0)
            elif not r_text or not o_text:
                scores.append(0.0)
            else:
                scores.append(_levenshtein_ratio(r_text, o_text))

        section_sim = sum(scores) / len(scores)
        if lang == "sv":
            # ``--section-score`` has its own lightweight text metric, but it
            # must expose the same complete SV cause/mass account as the main
            # structural bench. Reuse the already-built master; no second
            # replay is performed.
            if semantic_event_rows_out is not None:
                semantic_score = _semantic_section_score(
                    sid,
                    master,
                    text_scores=False,
                    lang=lang,
                    collect_event_rows=True,
                )
            else:
                semantic_score = _semantic_section_score(
                    sid,
                    master,
                    text_scores=False,
                    lang=lang,
                )
            if semantic_event_rows_out is not None:
                semantic_event_rows_out.extend(semantic_score.event_rows)
            warning_counts = _merge_sv_attribution_diagnostics(
                warning_counts, semantic_score
            )
        return sid, text_sim, section_sim, "OK", warning_counts

    except (NameError, TypeError, AttributeError):
        raise  # programming bugs — fail loud
    # lawvm-failloud: section score tuple preserves the typed status/error witness.
    except Exception as e:
        from lawvm.finland.expression_lane import ExpressionLaneSourceMissing

        if isinstance(e, ExpressionLaneSourceMissing):
            status, diagnostics = _expression_lane_source_unavailable(e)
            return sid, -1.0, -1.0, status, diagnostics
        blocked = _bench_typed_blocked_residual(e)
        if blocked is not None:
            status, diagnostics = blocked
            return sid, -1.0, -1.0, status, diagnostics
        return sid, -1.0, -1.0, str(e), Counter()


# ---------------------------------------------------------------------------
# Corpus loading
# ---------------------------------------------------------------------------


def _load_corpus(corpus_path: str) -> list[tuple[int, str]]:
    """Load corpus CSV. Format: N,YEAR/NUM (N = amendment count)."""
    with open(corpus_path, newline="", encoding="utf-8") as f:
        rows = list(csv.reader(f))
    result = []
    for row in rows:
        if len(row) < 2:
            continue
        try:
            count = int(row[0])
            sid = row[1].strip()
        except (ValueError, IndexError):
            continue
        result.append((count, sid))
    return result


def _default_corpus_path() -> str:
    here = Path(__file__).resolve()
    lawvm_dir = here.parent.parent.parent.parent
    # Primary: data/finland/bench_corpus.csv (3591 curated statutes)
    primary = lawvm_dir / "data" / "finland" / "bench_corpus.csv"
    if primary.exists():
        return str(primary)
    # Fallback: .tmp/batch_test_list.csv (legacy)
    return str(lawvm_dir / ".tmp" / "batch_test_list.csv")


def _default_sv_corpus_path() -> str:
    """Default SV-lane corpus (compiled by scripts/curate_sv_bench_corpus.py).

    CSV shape: n_fi_amendments,n_sv_amendments,sid. ``_load_corpus`` reads the
    first column as the amendment count and the second as the sid — for the SV
    corpus the sid is the THIRD column, so the loader is fed a normalised shape
    by :func:`_load_sv_corpus`.
    """
    here = Path(__file__).resolve()
    lawvm_dir = here.parent.parent.parent.parent
    return str(lawvm_dir / "data" / "finland" / "bench_corpus_sv.csv")


def _load_sv_corpus(corpus_path: str) -> list[tuple[int, str]]:
    """Load an SV-lane corpus as ``(amendment_count, sid)`` rows.

    The curated file carries ``n_fi,n_sv,sid``; accepting the ordinary
    two-column shape as well keeps an explicit ``--corpus`` override useful
    without changing the default curated lane.
    """
    with open(corpus_path, newline="", encoding="utf-8") as f:
        rows = list(csv.reader(f))
    result = []
    for row in rows:
        if len(row) < 2:
            continue
        try:
            count = int(row[0])
            sid = row[2].strip() if len(row) >= 3 else row[1].strip()
        except (ValueError, IndexError):
            continue
        result.append((count, sid))
    return result


# ---------------------------------------------------------------------------
# Verified-statutes ledger
# ---------------------------------------------------------------------------


def _verified_statutes_path() -> Path:
    here = Path(__file__).resolve()
    lawvm_dir = here.parent.parent.parent.parent
    return lawvm_dir / "notes" / "VERIFIED_STATUTES.csv"


def _load_verified_statutes() -> dict[str, tuple[str, int]]:
    """Load notes/VERIFIED_STATUTES.csv and return {statute_id: (status, min_correct_pct)}.

    For statutes with multiple rows, the most recent row by verified_date wins.
    Comment lines (starting with #) and the header row are skipped.
    Returns an empty dict if the file does not exist.
    min_correct_pct=0 means "no regression guard" (oracle was already wrong/unknown at classification).
    """
    path = _verified_statutes_path()
    if not path.exists():
        return {}

    latest: dict[str, tuple[str, str, int]] = {}  # sid -> (date, status, min_pct)
    with path.open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(
            (line for line in f if not line.lstrip().startswith("#")),
        )
        for row in reader:
            sid = (row.get("statute_id") or "").strip()
            status = (row.get("status") or "").strip()
            date = (row.get("verified_date") or "").strip()
            try:
                min_pct = int(row.get("min_correct_pct") or 0)
            except (ValueError, TypeError):
                min_pct = 0
            if not sid or not status:
                continue
            prev = latest.get(sid)
            if prev is None or date > prev[0]:
                latest[sid] = (date, status, min_pct)

    return {sid: (val[1], val[2]) for sid, val in latest.items()}


# ---------------------------------------------------------------------------
# Aggregate stats
# ---------------------------------------------------------------------------


def _compute_stats(results: list[tuple[str, float, str]]) -> dict:
    ok = [(sid, sim) for sid, sim, st in results if sim >= 0]
    n = len(ok)
    if n == 0:
        return dict(mean=0.0, n=0, perfect=0, above_99=0, above_95=0, below_90=0, errors=len(results) - n)
    sims = [sim for _, sim in ok]
    return dict(
        mean=sum(sims) / n,
        n=n,
        perfect=sum(1 for s in sims if s >= 0.9999),
        above_99=sum(1 for s in sims if s >= 0.99),
        above_95=sum(1 for s in sims if s >= 0.95),
        below_90=sum(1 for s in sims if s < 0.90),
        errors=len(results) - n,
    )


def _oracle_stale_adjusted_stats(
    results: list[tuple[int, str, float, str, float]],
    *,
    workers: int,
    mode: Literal["official_consolidation", "legal_pit"] = "official_consolidation",
    diagnostic_counts: dict[str, dict[str, int]] | None = None,
) -> dict[str, Any] | None:
    """Compute an oracle-stale-aware headline mean over the current bench rows.

    This is a reporting policy only: raw bench scores remain unchanged.  The
    adjusted headline excludes rows classified as ORACLE_STALE by oracle-check,
    which is where future-dated oracle-cutoff statutes land.
    """

    valid_rows = [(sid, sim) for _, sid, sim, _status, _elapsed in results if sim >= 0]
    if not valid_rows:
        return None

    oracle_checks = _run_oracle_checks_parallel(
        [sid for sid, _sim in valid_rows],
        workers=max(1, min(workers, len(valid_rows))),
        mode=mode,
        progress=False,
    )
    if diagnostic_counts is not None:
        for sid, oracle_info in oracle_checks.items():
            top_diagnosis = str(oracle_info.get("top_diagnosis") or "").strip()
            if top_diagnosis and top_diagnosis != "UNKNOWN":
                counts = diagnostic_counts.setdefault(sid, {})
                key = f"oracle_check:top_diagnosis:{top_diagnosis}"
                counts[key] = counts.get(key, 0) + 1

    kept: list[float] = []
    excluded: list[str] = []
    for sid, sim in valid_rows:
        oracle_info = oracle_checks.get(sid)
        if oracle_info and str(oracle_info.get("top_diagnosis") or "") == _ORACLE_STALE_DIAGNOSIS:
            excluded.append(sid)
            continue
        kept.append(sim)

    if not kept:
        return {
            "mean": None,
            "n": 0,
            "excluded": excluded,
            "oracle_checked": len(valid_rows),
        }

    return {
        "mean": sum(kept) / len(kept),
        "n": len(kept),
        "excluded": excluded,
        "oracle_checked": len(valid_rows),
    }


# ---------------------------------------------------------------------------
# Run benchmark
# ---------------------------------------------------------------------------


def _score_one_with_meta(
    args: tuple[
        int,
        str,
        Any,
        Literal["official_consolidation", "legal_pit"],
        bool,
        bool,
        str,
        bool,
    ],
) -> tuple[
    int,
    str,
    float,
    str,
    float,
    str,
    float,
    dict[str, int],
    float | None,
    tuple[BenchSemanticDiffEventRow, ...],
    FiSvEffectTerminalCoverage | None,
]:
    """Wrapper for parallel execution with optional evidence event rows."""
    count, sid, diagnostic_replay, mode, fast, text_scores, lang, collect_event_rows = args
    t0 = time.time()
    replay_elapsed_out: list[float] = []
    semantic_event_rows_out: list[BenchSemanticDiffEventRow] | None = (
        [] if collect_event_rows else None
    )
    terminal_coverage_out: list[FiSvEffectTerminalCoverage] = []
    sid, sim, status, lev_sim, warning_counts = _score_one_with_warning_summary(
        sid,
        mode=mode,
        diagnostic_replay=diagnostic_replay,
        fast=fast,
        text_scores=text_scores,
        replay_elapsed_out=replay_elapsed_out,
        lang=lang,
        semantic_event_rows_out=semantic_event_rows_out,
        terminal_coverage_out=terminal_coverage_out,
    )
    elapsed = time.time() - t0
    return (
        count,
        sid,
        sim,
        status,
        elapsed,
        _format_bench_warning_summary(warning_counts),
        lev_sim,
        dict(warning_counts),
        replay_elapsed_out[0] if replay_elapsed_out else None,
        tuple(semantic_event_rows_out or ()),
        terminal_coverage_out[0] if terminal_coverage_out else None,
    )


def _score_one_with_meta_section(
    args: tuple[int, str, bool, Literal["official_consolidation", "legal_pit"], str, bool],
) -> tuple[
    int,
    str,
    float,
    float,
    str,
    float,
    str,
    dict[str, int],
    float | None,
    tuple[BenchSemanticDiffEventRow, ...],
    FiSvEffectTerminalCoverage | None,
]:
    """Wrapper for parallel execution with --section-score.

    Takes (count, sid, diagnostic_replay, mode, lang, collect_event_rows).
    """
    count, sid, diagnostic_replay, mode, lang, collect_event_rows = args
    t0 = time.time()
    replay_elapsed_out: list[float] = []
    semantic_event_rows_out: list[BenchSemanticDiffEventRow] | None = (
        [] if collect_event_rows else None
    )
    terminal_coverage_out: list[FiSvEffectTerminalCoverage] = []
    sid, text_sim, section_sim, status, warning_counts = _section_score_with_warning_summary(
        sid,
        diagnostic_replay=diagnostic_replay,
        mode=mode,
        replay_elapsed_out=replay_elapsed_out,
        lang=lang,
        semantic_event_rows_out=semantic_event_rows_out,
        terminal_coverage_out=terminal_coverage_out,
    )
    elapsed = time.time() - t0
    return (
        count,
        sid,
        text_sim,
        section_sim,
        status,
        elapsed,
        _format_bench_warning_summary(warning_counts),
        dict(warning_counts),
        replay_elapsed_out[0] if replay_elapsed_out else None,
        tuple(semantic_event_rows_out or ()),
        terminal_coverage_out[0] if terminal_coverage_out else None,
    )


def _configure_fi_bench_worker(selection_as_of: str) -> None:
    pin_selection_as_of(datetime.strptime(selection_as_of, "%Y-%m-%d").date())


def _warm_fi_replay_indexes(*, verbose: bool) -> None:
    """Build the shared typed commencement index outside row replay timing.

    The index contains only typed witness values and clears source-root caches
    as it scans.  Forked workers inherit it copy-on-write; sequential benches
    pay the scan once.  Keeping this setup outside each row prevents a shared
    read-only corpus index from becoming a per-statute runtime violation.
    """

    from lawvm.finland.metadata import _separate_commencement_witness_index

    if _separate_commencement_witness_index.cache_info().currsize:
        return
    started = time.perf_counter()
    _separate_commencement_witness_index()
    if verbose:
        print(
            "Shared FI commencement witness index warm-up: "
            f"{time.perf_counter() - started:.2f}s"
        )


def _run_benchmark_section(
    corpus: list[tuple[int, str]],
    verbose: bool = True,
    workers: int = 1,
    diagnostic_replay: bool = False,
    mode: Literal["official_consolidation", "legal_pit"] = "official_consolidation",
    selection_as_of: date | None = None,
    diagnostic_summaries_out: dict[str, str] | None = None,
    diagnostic_counts_out: dict[str, dict[str, int]] | None = None,
    replay_elapsed_out: dict[str, float] | None = None,
    semantic_event_rows_out: dict[str, tuple[BenchSemanticDiffEventRow, ...]] | None = None,
    terminal_coverage_out: dict[str, FiSvEffectTerminalCoverage] | None = None,
    lang: str = "fi",
) -> list[tuple[int, str, float, float, str, float]]:
    """Run benchmark with section-level scoring.

    Returns list of (count, sid, text_sim, section_sim, status, elapsed).
    """
    if mode == "legal_pit":
        _warm_fi_replay_indexes(verbose=verbose)
    corpus_indexed = _benchmark_execution_order(corpus, mode=mode)
    total = len(corpus)

    serialized_indexed, parallel_indexed = _split_benchmark_lanes(
        corpus_indexed,
        mode=mode,
        workers=workers,
    )
    if serialized_indexed:
        if verbose:
            print(
                "Serializing "
                f"{len(serialized_indexed)} historically heavy FI section replays "
                f"(estimate >= {_FI_REPLAY_SERIALIZATION_THRESHOLD_SECONDS:g}s)"
            )
        serialized_results = _run_benchmark_section(
            [
                item
                for _original_index, item in sorted(
                    serialized_indexed,
                    key=lambda indexed_item: indexed_item[0],
                )
            ],
            verbose=verbose,
            workers=1,
            diagnostic_replay=diagnostic_replay,
            mode=mode,
            selection_as_of=selection_as_of,
            diagnostic_summaries_out=diagnostic_summaries_out,
            diagnostic_counts_out=diagnostic_counts_out,
            replay_elapsed_out=replay_elapsed_out,
            semantic_event_rows_out=semantic_event_rows_out,
            terminal_coverage_out=terminal_coverage_out,
            lang=lang,
        )
        if not parallel_indexed:
            return serialized_results
        parallel_results = _run_benchmark_section(
            [
                item
                for _original_index, item in sorted(
                    parallel_indexed,
                    key=lambda indexed_item: indexed_item[0],
                )
            ],
            verbose=verbose,
            workers=workers,
            diagnostic_replay=diagnostic_replay,
            mode=mode,
            selection_as_of=selection_as_of,
            diagnostic_summaries_out=diagnostic_summaries_out,
            diagnostic_counts_out=diagnostic_counts_out,
            replay_elapsed_out=replay_elapsed_out,
            semantic_event_rows_out=semantic_event_rows_out,
            terminal_coverage_out=terminal_coverage_out,
            lang=lang,
        )
        rows_by_sid: dict[str, list[tuple[int, str, float, float, str, float]]] = {}
        for row in (*serialized_results, *parallel_results):
            rows_by_sid.setdefault(row[1], []).append(row)
        merged: list[tuple[int, str, float, float, str, float] | None] = [None] * total
        for original_index, (_count, sid) in enumerate(corpus):
            candidates = rows_by_sid.get(sid)
            if not candidates:
                raise RuntimeError(f"benchmark section execution lost result for {sid}")
            merged[original_index] = candidates.pop()
        if any(row is None for row in merged):
            raise RuntimeError("benchmark section execution lost a result row")
        return [row for row in merged if row is not None]

    if workers > 1:
        from concurrent.futures import ProcessPoolExecutor, as_completed

        results: list[tuple[int, str, float, float, str, float]] = cast(list[tuple[int, str, float, float, str, float]], [None] * total)
        pool_kwargs = _fi_bench_pool_kwargs(selection_as_of)
        with ProcessPoolExecutor(max_workers=workers, **pool_kwargs) as pool:
            future_to_idx = {
                pool.submit(
                    _score_one_with_meta_section,
                    (
                        count,
                        sid,
                        diagnostic_replay,
                        mode,
                        lang,
                        semantic_event_rows_out is not None,
                    ),
                ): orig_idx
                for orig_idx, (count, sid) in corpus_indexed
            }
            done = 0
            for future in as_completed(future_to_idx):
                idx = future_to_idx[future]
                result = future.result()
                results[idx] = result[:6]
                if replay_elapsed_out is not None and result[8] is not None:
                    replay_elapsed_out[result[1]] = result[8]
                done += 1
                if diagnostic_summaries_out is not None:
                    diagnostic_summaries_out[result[1]] = result[6]
                if diagnostic_counts_out is not None:
                    diagnostic_counts_out[result[1]] = result[7]
                if semantic_event_rows_out is not None:
                    semantic_event_rows_out[result[1]] = result[9]
                if terminal_coverage_out is not None and result[10] is not None:
                    terminal_coverage_out[result[1]] = result[10]
                if verbose:
                    (
                        count,
                        sid,
                        text_sim,
                        section_sim,
                        status,
                        elapsed,
                        warning_summary,
                        _counts,
                        replay_elapsed,
                        _event_rows,
                        _terminal_coverage,
                    ) = result
                    t_err = _format_error_for_display(text_sim, status)
                    s_err = f"{(1 - section_sim) * 100:.2f}%" if section_sim >= 0 else "---"
                    extra = "" if status == "OK" else f"  {status}"
                    print(
                        f"[{done}/{total}] {count:2d}amend {sid:12s}"
                        f" → txt {t_err:>7s}  sec {s_err:>7s} ({elapsed:.1f}s){extra}"
                        f"{warning_summary}"
                    )
        return results

    results_by_index: list[tuple[int, str, float, float, str, float] | None] = [None] * total
    for i, (orig_idx, (count, sid)) in enumerate(corpus_indexed, start=1):
        t0 = time.time()
        replay_elapsed_out_row: list[float] = []
        score_kwargs: dict[str, Any] = {
            "diagnostic_replay": diagnostic_replay,
            "mode": mode,
            "lang": lang,
        }
        # Direct callers (including small extension seams) may use the scorer
        # without requesting timing evidence.  Production ``main`` supplies
        # the map, so only that path needs the optional keyword.
        if replay_elapsed_out is not None:
            score_kwargs["replay_elapsed_out"] = replay_elapsed_out_row
        semantic_event_rows_out_row: list[BenchSemanticDiffEventRow] | None = None
        if semantic_event_rows_out is not None:
            semantic_event_rows_out_row = []
            score_kwargs["semantic_event_rows_out"] = semantic_event_rows_out_row
        terminal_coverage_out_row: list[FiSvEffectTerminalCoverage] | None = None
        if terminal_coverage_out is not None:
            terminal_coverage_out_row = []
            score_kwargs["terminal_coverage_out"] = terminal_coverage_out_row
        sid, text_sim, section_sim, status, warning_counts = _section_score_with_warning_summary(
            sid, **score_kwargs
        )
        elapsed = time.time() - t0
        results_by_index[orig_idx] = (count, sid, text_sim, section_sim, status, elapsed)
        if replay_elapsed_out is not None and replay_elapsed_out_row:
            replay_elapsed_out[sid] = replay_elapsed_out_row[0]
        if semantic_event_rows_out is not None:
            semantic_event_rows_out[sid] = tuple(semantic_event_rows_out_row or ())
        if terminal_coverage_out is not None and terminal_coverage_out_row:
            terminal_coverage_out[sid] = terminal_coverage_out_row[0]
        warning_summary = _format_bench_warning_summary(warning_counts)
        if diagnostic_summaries_out is not None:
            diagnostic_summaries_out[sid] = warning_summary
        if diagnostic_counts_out is not None:
            diagnostic_counts_out[sid] = dict(warning_counts)
        if verbose:
            t_err = _format_error_for_display(text_sim, status)
            s_err = f"{(1 - section_sim) * 100:.2f}%" if section_sim >= 0 else "---"
            extra = "" if status == "OK" else f"  {status}"
            print(
                f"[{i}/{total}] {count:2d}amend {sid:12s} → txt {t_err:>7s}  sec {s_err:>7s}"
                f" ({elapsed:.1f}s){extra}{warning_summary}"
            )
    if any(row is None for row in results_by_index):
        raise RuntimeError("benchmark section execution lost a result row")
    return [row for row in results_by_index if row is not None]


def _run_benchmark(
    corpus: list[tuple[int, str]],
    verbose: bool = True,
    workers: int = 1,
    diagnostic_replay: bool = False,
    mode: Literal["official_consolidation", "legal_pit"] = "official_consolidation",
    fast: bool = False,
    text_scores: bool = True,
    selection_as_of: date | None = None,
    diagnostic_summaries_out: dict[str, str] | None = None,
    diagnostic_counts_out: dict[str, dict[str, int]] | None = None,
    replay_elapsed_out: dict[str, float] | None = None,
    semantic_event_rows_out: dict[str, tuple[BenchSemanticDiffEventRow, ...]] | None = None,
    terminal_coverage_out: dict[str, FiSvEffectTerminalCoverage] | None = None,
    lang: str = "fi",
) -> tuple[list[tuple[int, str, float, str, float]], dict[str, float] | None]:
    """Run benchmark, optionally parallel with ProcessPoolExecutor.

    Returns (results, lev_sims) where:
    - results is a list of (count, sid, struct_sim, status, elapsed)
    - lev_sims is a dict of {sid: lev_sim} for secondary display
    """
    if mode == "legal_pit":
        _warm_fi_replay_indexes(verbose=verbose)
    # Schedule historically longest rows first so parallel workers spend their
    # tail budget on known expensive replays before the short residue.
    corpus_indexed = _benchmark_execution_order(corpus, mode=mode)
    total = len(corpus)

    serialized_indexed, parallel_indexed = _split_benchmark_lanes(
        corpus_indexed,
        mode=mode,
        workers=workers,
    )
    if serialized_indexed:
        if verbose:
            print(
                "Serializing "
                f"{len(serialized_indexed)} historically heavy FI replays "
                f"(estimate >= {_FI_REPLAY_SERIALIZATION_THRESHOLD_SECONDS:g}s)"
            )
        serialized_results, serialized_lev_sims = _run_benchmark(
            [
                item
                for _original_index, item in sorted(
                    serialized_indexed,
                    key=lambda indexed_item: indexed_item[0],
                )
            ],
            verbose=verbose,
            workers=1,
            diagnostic_replay=diagnostic_replay,
            mode=mode,
            fast=fast,
            text_scores=text_scores,
            selection_as_of=selection_as_of,
            diagnostic_summaries_out=diagnostic_summaries_out,
            diagnostic_counts_out=diagnostic_counts_out,
            replay_elapsed_out=replay_elapsed_out,
            semantic_event_rows_out=semantic_event_rows_out,
            terminal_coverage_out=terminal_coverage_out,
            lang=lang,
        )
        if not parallel_indexed:
            return serialized_results, serialized_lev_sims
        parallel_results, parallel_lev_sims = _run_benchmark(
            [
                item
                for _original_index, item in sorted(
                    parallel_indexed,
                    key=lambda indexed_item: indexed_item[0],
                )
            ],
            verbose=verbose,
            workers=workers,
            diagnostic_replay=diagnostic_replay,
            mode=mode,
            fast=fast,
            text_scores=text_scores,
            selection_as_of=selection_as_of,
            diagnostic_summaries_out=diagnostic_summaries_out,
            diagnostic_counts_out=diagnostic_counts_out,
            replay_elapsed_out=replay_elapsed_out,
            semantic_event_rows_out=semantic_event_rows_out,
            terminal_coverage_out=terminal_coverage_out,
            lang=lang,
        )
        rows_by_sid: dict[str, list[tuple[int, str, float, str, float]]] = {}
        for row in (*serialized_results, *parallel_results):
            rows_by_sid.setdefault(row[1], []).append(row)
        merged: list[tuple[int, str, float, str, float] | None] = [None] * total
        for original_index, (_count, sid) in enumerate(corpus):
            candidates = rows_by_sid.get(sid)
            if not candidates:
                raise RuntimeError(f"benchmark execution lost result for {sid}")
            merged[original_index] = candidates.pop()
        if any(row is None for row in merged):
            raise RuntimeError("benchmark execution lost a result row")
        merged_lev_sims: dict[str, float] | None
        if serialized_lev_sims is None and parallel_lev_sims is None:
            merged_lev_sims = None
        else:
            merged_lev_sims = {}
            if serialized_lev_sims is not None:
                merged_lev_sims.update(serialized_lev_sims)
            if parallel_lev_sims is not None:
                merged_lev_sims.update(parallel_lev_sims)
        return [row for row in merged if row is not None], merged_lev_sims

    collect_lev_sims = text_scores or fast
    lev_sims: dict[str, float] | None = {} if collect_lev_sims else None

    if workers > 1:
        # Warm only the compact amendment relationship map.  Do NOT build the
        # consolidated-oracle path index here: that operation reads and
        # decompresses every XML artifact in the archive, and for a full
        # archive its transient working set is multi-gigabyte.  Workers select
        # the requested statute's oracle lazily through the normal store path.
        from lawvm.finland.amendment_selection import amendment_children_by_parent as _amendment_children_by_parent
        from lawvm.finland.corpus import _get_corpus_store

        _get_corpus_store()  # singleton store
        _amendment_children_by_parent()  # amendment index

        from concurrent.futures import ProcessPoolExecutor, as_completed

        results: list[tuple[int, str, float, str, float]] = cast(list[tuple[int, str, float, str, float]], [None] * total)
        pool_kwargs = _fi_bench_pool_kwargs(selection_as_of)
        with ProcessPoolExecutor(max_workers=workers, **pool_kwargs) as pool:
            future_to_idx = {
                pool.submit(
                    _score_one_with_meta,
                    (
                        count,
                        sid,
                        diagnostic_replay,
                        mode,
                        fast,
                        text_scores,
                        lang,
                        semantic_event_rows_out is not None,
                    ),
                ): orig_idx
                for orig_idx, (count, sid) in corpus_indexed
            }
            done = 0
            for future in as_completed(future_to_idx):
                idx = future_to_idx[future]
                result = future.result()
                (
                    count,
                    sid,
                    sim,
                    status,
                    elapsed,
                    warning_summary,
                    lev_sim,
                    warning_counts,
                    replay_elapsed,
                    event_rows,
                    terminal_coverage,
                ) = result
                results[idx] = (count, sid, sim, status, elapsed)
                if replay_elapsed_out is not None and replay_elapsed is not None:
                    replay_elapsed_out[sid] = replay_elapsed
                if lev_sims is not None:
                    lev_sims[sid] = lev_sim
                if diagnostic_summaries_out is not None:
                    diagnostic_summaries_out[sid] = warning_summary
                if diagnostic_counts_out is not None:
                    diagnostic_counts_out[sid] = warning_counts
                if semantic_event_rows_out is not None:
                    semantic_event_rows_out[sid] = event_rows
                if terminal_coverage_out is not None and result[10] is not None:
                    terminal_coverage_out[sid] = result[10]
                done += 1
                if verbose:
                    err = _format_error_for_display(sim, status)
                    lev_str = f" lev {(1 - lev_sim) * 100:.2f}%" if lev_sim >= 0 else ""
                    extra = "" if status == "OK" else f"  {status}"
                    print(f"[{done}/{total}] {count:2d}amend {sid:12s} → err {err:>7s}{lev_str} ({elapsed:.1f}s){extra}{warning_summary}")
        return results, lev_sims

    # Sequential fallback
    results_by_index: list[tuple[int, str, float, str, float] | None] = [None] * total
    for i, (orig_idx, (count, sid)) in enumerate(corpus_indexed, start=1):
        t0 = time.time()
        replay_elapsed_out_row: list[float] = []
        score_kwargs: dict[str, Any] = {
            "mode": mode,
            "diagnostic_replay": diagnostic_replay,
            "fast": fast,
            "text_scores": text_scores,
            "lang": lang,
        }
        if replay_elapsed_out is not None:
            score_kwargs["replay_elapsed_out"] = replay_elapsed_out_row
        semantic_event_rows_out_row: list[BenchSemanticDiffEventRow] | None = None
        if semantic_event_rows_out is not None:
            semantic_event_rows_out_row = []
            score_kwargs["semantic_event_rows_out"] = semantic_event_rows_out_row
        terminal_coverage_out_row: list[FiSvEffectTerminalCoverage] | None = None
        if terminal_coverage_out is not None:
            terminal_coverage_out_row = []
            score_kwargs["terminal_coverage_out"] = terminal_coverage_out_row
        sid, sim, status, lev_sim, warning_counts = _score_one_with_warning_summary(
            sid, **score_kwargs
        )
        elapsed = time.time() - t0
        results_by_index[orig_idx] = (count, sid, sim, status, elapsed)
        if replay_elapsed_out is not None and replay_elapsed_out_row:
            replay_elapsed_out[sid] = replay_elapsed_out_row[0]
        if semantic_event_rows_out is not None:
            semantic_event_rows_out[sid] = tuple(semantic_event_rows_out_row or ())
        if terminal_coverage_out is not None and terminal_coverage_out_row:
            terminal_coverage_out[sid] = terminal_coverage_out_row[0]
        if lev_sims is not None:
            lev_sims[sid] = lev_sim
        warning_summary = _format_bench_warning_summary(warning_counts)
        if diagnostic_summaries_out is not None:
            diagnostic_summaries_out[sid] = warning_summary
        if diagnostic_counts_out is not None:
            diagnostic_counts_out[sid] = dict(warning_counts)
        if verbose:
            err = _format_error_for_display(sim, status)
            lev_str = f" lev {(1 - lev_sim) * 100:.2f}%" if lev_sim >= 0 else ""
            extra = "" if status == "OK" else f"  {status}"
            print(f"[{i}/{total}] {count:2d}amend {sid:12s} → err {err:>7s}{lev_str} ({elapsed:.1f}s){extra}{warning_summary}")
    if any(row is None for row in results_by_index):
        raise RuntimeError("benchmark execution lost a result row")
    return [row for row in results_by_index if row is not None], lev_sims


def _bench_diagnostics_sidecar_path(run_path: Path) -> Path:
    return run_path.with_suffix(".diagnostics.jsonl")


def _bench_semantic_events_sidecar_path(run_path: Path) -> Path:
    return run_path.with_suffix(".semantic-events.jsonl")


def _bench_terminal_coverage_sidecar_path(run_path: Path) -> Path:
    return run_path.with_suffix(".terminal-coverage.jsonl")


def _save_bench_semantic_events_sidecar(
    *,
    run_path: Path,
    event_rows: Mapping[str, tuple[BenchSemanticDiffEventRow, ...]],
) -> tuple[Path | None, int]:
    """Persist the producer's complete semantic-event projection for a run."""

    rows = tuple(row for sid in sorted(event_rows) for row in event_rows[sid])
    if not rows:
        return None, 0
    out_path = _bench_semantic_events_sidecar_path(run_path)
    row_count = write_bench_semantic_event_rows(out_path, rows)
    return (out_path if row_count else None), row_count


def _save_bench_terminal_coverage_sidecar(
    *,
    run_path: Path,
    coverage_by_statute: Mapping[str, FiSvEffectTerminalCoverage],
) -> tuple[Path | None, int]:
    """Persist one typed terminal-account coverage proof per replayed unit.

    The sidecar is an evidence projection only.  It records the complete
    occurrence-partition proof (including duplicate and missing intrinsic
    keys) without serializing a portable replay capability or changing the
    score denominator.
    """

    if not coverage_by_statute:
        return None, 0
    out_path = _bench_terminal_coverage_sidecar_path(run_path)
    row_count = 0
    with out_path.open("w", encoding="utf-8") as handle:
        for statute_id in sorted(coverage_by_statute):
            coverage = coverage_by_statute[statute_id]
            if type(coverage) is not FiSvEffectTerminalCoverage:
                raise TypeError("terminal coverage sidecar requires typed coverage rows")
            handle.write(
                json.dumps(
                    coverage.to_observation(source_statute=statute_id),
                    ensure_ascii=False,
                    sort_keys=True,
                )
            )
            handle.write("\n")
            row_count += 1
    return out_path, row_count


def _fi_sv_semantic_event_tally(
    *,
    language: str,
    event_rows: Mapping[str, tuple[BenchSemanticDiffEventRow, ...]],
) -> dict[str, Any] | None:
    """Build the passive FI–SV external-diff tally for a saved run.

    The tally is derived from the same typed producer rows that are written to
    the JSONL sidecar.  It is deliberately computed only for the Swedish lane;
    an absent/empty sidecar is represented by ``None`` rather than by a false
    zero.  This remains an evidence projection and never participates in
    scoring, target resolution, or replay.
    """

    if language != "sv":
        return None
    rows = tuple(row for sid in sorted(event_rows) for row in event_rows[sid])
    if not rows:
        return None
    tally = tally_fi_sv_events(
        (FiSvEventTallyRow.from_event_row(row) for row in rows),
        language=language,
    )
    return tally.to_dict()


def _fi_sv_terminal_stratum_tally(
    *,
    language: str,
    coverage_by_statute: Mapping[str, FiSvEffectTerminalCoverage],
) -> dict[str, Any] | None:
    """Project one aggregate terminal-stratum tally for a saved SV run.

    This is a passive roll-up of the per-unit coverage sidecar.  It does not
    change scoring, resolve a target, or treat the conservative ``payload_mode``
    field as a subtree-cardinality claim.
    """

    if language != "sv" or not coverage_by_statute:
        return None
    coverages = tuple(
        coverage_by_statute[statute_id]
        for statute_id in sorted(coverage_by_statute)
    )
    if any(type(coverage) is not FiSvEffectTerminalCoverage for coverage in coverages):
        raise TypeError("terminal-stratum tally requires typed coverage rows")
    strata = aggregate_fi_sv_effect_terminal_strata(coverages)
    return {
        "rule_id": "fi.sv.effect_terminal_account.stratum.v1",
        "coverage_row_count": len(coverages),
        "complete_row_count": sum(1 for coverage in coverages if coverage.complete),
        "terminal_row_count": sum(
            coverage.terminal_row_count for coverage in coverages
        ),
        "stratum_count": len(strata),
        "strata": [stratum.to_observation() for stratum in strata],
    }


def _bench_manifest_path(run_path: Path) -> Path:
    return run_path.with_suffix(".manifest.json")


def _finland_bench_run_dispositions(
    results: list[tuple[int, str, float, str, float]],
    *,
    lev_sims: dict[str, float] | None,
    replay_elapsed: Mapping[str, float] | None,
    diagnostic_counts: Mapping[str, Mapping[str, int]] | None = None,
) -> tuple[FinlandBenchRunDisposition, ...]:
    """Convert every attempted legacy row into a typed manifest disposition."""

    dispositions: list[FinlandBenchRunDisposition] = []
    for count, sid, similarity, raw_status, elapsed in results:
        bench_status = _fi_status_to_bench_status(raw_status)
        row_diagnostics = diagnostic_counts.get(sid, {}) if diagnostic_counts else {}
        commensurability_status = "UNJOINED"
        commensurability_proof_id = ""
        for key, value in row_diagnostics.items():
            if not value:
                continue
            if key.startswith("oracle_commensurability:"):
                commensurability_status = key.partition(":")[2]
            elif key.startswith("oracle_checkpoint_proof:"):
                commensurability_proof_id = key.partition(":")[2]
        structural_similarity = similarity if raw_status == "OK" and similarity >= 0 else None
        text_similarity = None
        if lev_sims is not None:
            candidate = lev_sims.get(sid, -1.0)
            if candidate >= 0:
                text_similarity = candidate
        dispositions.append(
            FinlandBenchRunDisposition(
                unit_id=sid,
                amendment_count=count,
                bench_status=bench_status,
                raw_status=raw_status,
                structural_similarity=structural_similarity,
                text_similarity=text_similarity,
                elapsed_seconds=elapsed,
                replay_elapsed_seconds=(
                    replay_elapsed.get(sid) if replay_elapsed is not None else None
                ),
                commensurability_status=commensurability_status,
                commensurability_proof_id=commensurability_proof_id,
            )
        )
    return tuple(dispositions)


def _write_bench_run_manifest(
    *,
    run_path: Path,
    label: str,
    timestamp: str,
    mode: str,
    lang: str,
    corpus_path: str,
    selection_as_of: str,
    source_archive_path: str,
    lock_path: str,
    dispositions: tuple[FinlandBenchRunDisposition, ...],
    repository_root: Path | None = None,
) -> Path:
    """Persist a complete, typed disposition account beside one run CSV."""

    verification_identity_inputs: FinlandBenchVerificationIdentityInputs | None = None
    if repository_root is not None:
        try:
            execution_environment = _build_runner_execution_environment_identity(
                repository_root=repository_root,
                lock_path=lock_path,
            )
        except BenchExecutionEnvironmentUnavailable as error:
            failure = BenchBoundaryFailure(
                stage="verification_identity_execution_environment",
                detail=str(error),
                rule_id=BenchExecutionEnvironmentUnavailable.rule_id,
            )
            py_warnings.warn(
                f"{failure.rule_id}: {failure.as_message()}",
                RuntimeWarning,
                stacklevel=2,
            )
        else:
            verification_identity_inputs = FinlandBenchVerificationIdentityInputs(
                corpus_snapshot=None,
                source_bundle_version=None,
                execution_environment=execution_environment,
                capability_profile=None,
                checker_profile_id=None,
                checker_profile_root=None,
                selection_policy_id=None,
                verification_scope=None,
            )
    manifest = build_finland_bench_run_manifest(
        label=label,
        timestamp=timestamp,
        mode=mode,
        language=lang,
        corpus_path=corpus_path,
        selection_as_of=selection_as_of,
        source_archive_path=source_archive_path,
        lock_path=lock_path,
        dispositions=dispositions,
        verification_identity_inputs=verification_identity_inputs,
    )
    path = _bench_manifest_path(run_path)
    path.write_text(
        json.dumps(manifest.to_dict(), ensure_ascii=True, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return path


def _save_bench_diagnostic_sidecar(
    *,
    run_path: Path,
    label: str,
    results: list[tuple[int, str, float, str, float]],
    diagnostic_counts: dict[str, dict[str, int]],
) -> Path | None:
    """Persist structured per-statute diagnostic rows beside the bench CSV."""
    if not diagnostic_counts:
        return None
    out_path = _bench_diagnostics_sidecar_path(run_path)
    row_count = 0
    with out_path.open("w", encoding="utf-8") as handle:
        for amend_count, sid, _sim, _status, _elapsed in results:
            counts = diagnostic_counts.get(sid) or {}
            for row in bench_diagnostic_sidecar_rows(
                label=label,
                statute_id=sid,
                amendment_count=amend_count,
                counts=counts,
            ):
                handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True))
                handle.write("\n")
                row_count += 1
    if row_count == 0:
        if out_path.exists():
            out_path.unlink()
        return None
    return out_path


# ---------------------------------------------------------------------------
# Save / load run
# ---------------------------------------------------------------------------


def _save_run(
    results: list[tuple[int, str, float, str, float]],
    label: str,
    timestamp: str,
    section_results: list[tuple[int, str, float, float, str, float]] | None = None,
    lev_sims: dict[str, float] | None = None,
    diagnostic_summaries: dict[str, str] | None = None,
    replay_elapsed: Mapping[str, float] | None = None,
) -> Path:
    """Save per-statute results to bench_runs/.

    If section_results is provided (from --section-score), a section_similarity
    column is merged into the output CSV.
    If lev_sims is provided, a lev_similarity column is added.  If
    diagnostic_summaries is provided, a diagnostics_summary column preserves replay
    diagnostics that were already printed live during the run.
    """
    fname = f"{timestamp.replace(':', '').replace('-', '')[:15]}_{label}.csv"
    path = _runs_dir() / fname

    # Build section_sim lookup keyed by sid
    sec_sim_map: dict[str, float] = {}
    if section_results is not None:
        for row in section_results:
            _count, _sid, _text_sim, _section_sim, _status, _elapsed = row
            sec_sim_map[_sid] = _section_sim

    has_lev = lev_sims is not None
    has_diagnostics = diagnostic_summaries is not None
    has_replay_elapsed = replay_elapsed is not None
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        header = ["amendments", "statute_id", "similarity"]
        if sec_sim_map and has_lev:
            header += ["section_similarity", "lev_similarity"]
        elif sec_sim_map:
            header.append("section_similarity")
        elif has_lev:
            header.append("lev_similarity")
        header += ["status", "elapsed_s"]
        if has_replay_elapsed:
            header.append("replay_elapsed_s")
        if has_diagnostics:
            header.append("diagnostics_summary")
        w.writerow(header)
        for count, sid, sim, status, elapsed in results:
            sim_str = _format_similarity_for_csv(sim, status)
            row_vals: list[Any] = [count, sid, sim_str]
            if sec_sim_map:
                ssim = sec_sim_map.get(sid, -1.0)
                row_vals.append(_format_similarity_for_csv(ssim, status))
            if has_lev:
                assert lev_sims is not None
                lsim = lev_sims.get(sid, -1.0)
                row_vals.append(_format_similarity_for_csv(lsim, status))
            row_vals += [status, f"{elapsed:.1f}"]
            if has_replay_elapsed:
                assert replay_elapsed is not None
                measured = replay_elapsed.get(sid)
                row_vals.append("" if measured is None else f"{measured:.3f}")
            if has_diagnostics:
                row_vals.append((diagnostic_summaries or {}).get(sid, ""))
            w.writerow(row_vals)
    return path


def _bench_evidence_report_path(run_path: Path) -> Path:
    return run_path.with_suffix(".evidence.json")


def _write_bench_evidence_surface(
    *,
    run_path: Path,
    label: str,
    timestamp: str,
    mode: str,
    lang: str = "fi",
    corpus_path: str,
    stats: dict[str, Any],
    results: list[tuple[int, str, float, str, float]],
    workers: int,
    section_score: bool,
    fast_mode: bool,
    diagnostic_replay: bool,
    lev_sims: dict[str, float] | None,
    diagnostic_summaries: dict[str, str],
    oracle_stale_adjusted: dict[str, Any] | None,
    selection_as_of: str | None = None,
    replay_elapsed: Mapping[str, float] | None = None,
    performance_gate_status: str = "pass",
    performance_violations: list[ReplayRuntimeViolation] | None = None,
    performance_override_statute_ids: tuple[str, ...] = (),
    performance_override_justification: str = "",
    manifest_path: Path | None = None,
    dispositions: tuple[FinlandBenchRunDisposition, ...] = (),
    semantic_event_sidecar_path: Path | None = None,
    semantic_event_row_count: int = 0,
    semantic_event_weighted_count: int = 0,
    semantic_event_tally: Mapping[str, Any] | None = None,
    terminal_coverage_sidecar_path: Path | None = None,
    terminal_coverage_row_count: int = 0,
    terminal_stratum_tally: Mapping[str, Any] | None = None,
) -> Path:
    diagnostic_summary_counts: Counter[str] = Counter(
        summary for summary in diagnostic_summaries.values() if summary
    )
    status_counts: Counter[str] = Counter(status for _count, _sid, _sim, status, _elapsed in results)
    report_payload: dict[str, Any] = {
        "label": label,
        "timestamp": timestamp,
        "mode": mode,
        "language": lang,
        "corpus_path": corpus_path,
        "run_path": str(run_path),
        "history_path": str(_history_path()),
        "stats": stats,
        "status_counts": dict(sorted(status_counts.items())),
        "diagnostic_summary_counts": dict(sorted(diagnostic_summary_counts.items())),
        "diagnostic_summary_row_count": len(diagnostic_summaries),
        "section_score": section_score,
        "levenshtein_score": bool(lev_sims),
        "worker_count": workers,
        "fast_mode": fast_mode,
        "diagnostic_replay": diagnostic_replay,
        "oracle_stale_adjusted": oracle_stale_adjusted or {},
        "selection_as_of": selection_as_of or "",
        "performance": {
            "gate_status": performance_gate_status,
            "default_replay_limit_seconds": _DEFAULT_REPLAY_RUNTIME_LIMIT_SECONDS,
            "replay_elapsed_seconds": dict(sorted((replay_elapsed or {}).items())),
            "violations": [
                {
                    "statute_id": violation.statute_id,
                    "elapsed_seconds": violation.elapsed_seconds,
                    "limit_seconds": violation.limit_seconds,
                }
                for violation in (performance_violations or [])
            ],
            "override_statute_ids": list(performance_override_statute_ids),
            "override_justification": performance_override_justification,
        },
        "manifest_path": str(manifest_path) if manifest_path is not None else "",
        "semantic_event_sidecar_path": (
            str(semantic_event_sidecar_path)
            if semantic_event_sidecar_path is not None
            else ""
        ),
        "semantic_event_row_count": semantic_event_row_count,
        "semantic_event_weighted_count": semantic_event_weighted_count,
        "terminal_coverage_sidecar_path": (
            str(terminal_coverage_sidecar_path)
            if terminal_coverage_sidecar_path is not None
            else ""
        ),
        "terminal_coverage_row_count": terminal_coverage_row_count,
        "dispositions": [row.to_dict() for row in dispositions],
    }
    if semantic_event_tally is not None:
        report_payload["semantic_event_tally"] = dict(semantic_event_tally)
    if terminal_stratum_tally is not None:
        report_payload["terminal_stratum_tally"] = dict(terminal_stratum_tally)
    report = finland_bench_run_evidence_surface(report_payload)
    path = _bench_evidence_report_path(run_path)
    path.write_text(json.dumps(report, ensure_ascii=True, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def _load_run_by_label(label: str) -> list[tuple[str, float]] | None:
    """Load per-statute results for a labeled run. Returns [(sid, sim)]."""
    path = _run_path_by_label(label)
    if path is None:
        return None
    results = []
    with open(path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            sid = row["statute_id"]
            sim_str = row["similarity"]
            try:
                sim = float(sim_str)
            except ValueError:
                sim = -1.0
            results.append((sid, sim))
    return results


def _run_path_by_label(label: str) -> Path | None:
    """Return the latest saved run CSV matching ``label``."""
    candidates = sorted(_runs_dir().glob(f"*_{label}.csv"))
    if not candidates:
        return None
    return candidates[-1]


def _load_run_verification_identity(
    label: str,
) -> tuple[FinlandBenchVerificationIdentity | None, bool, str | None]:
    """Load one saved passive identity without affecting benchmark scores.

    The tuple is ``(identity, manifest_available, error)``.  JSON parsing is a
    projection boundary; malformed manifests remain visible to the comparison
    display and are never treated as a matching identity.
    """

    run_path = _run_path_by_label(label)
    if run_path is None:
        return None, False, None
    manifest_path = _bench_manifest_path(run_path)
    if not manifest_path.exists():
        return None, False, None
    try:
        return load_finland_bench_verification_identity(manifest_path), True, None
    except FinlandBenchVerificationBindingError as error:
        return None, True, str(error)


def _load_run_selection_as_of(label: str) -> str | None:
    """Load the FI oracle-selection horizon recorded next to a saved run."""
    run_path = _run_path_by_label(label)
    if run_path is None:
        return None
    evidence_path = run_path.with_suffix(".evidence.json")
    if not evidence_path.exists():
        return None
    try:
        data = json.loads(evidence_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    value = data.get("selection_as_of")
    if isinstance(value, str) and value:
        return value
    return None


def _load_run_language(label: str) -> str | None:
    """Load the expression language recorded for a saved benchmark run."""
    run_path = _run_path_by_label(label)
    if run_path is None:
        return None
    evidence_path = run_path.with_suffix(".evidence.json")
    if not evidence_path.exists():
        return None
    try:
        data = json.loads(evidence_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    value = data.get("language")
    if isinstance(value, str) and value in {"fi", "sv"}:
        return value
    return None


def _load_run_lev_sims(label: str) -> dict[str, float] | None:
    """Load lev_similarity column from a past run, if present."""
    path = _run_path_by_label(label)
    if path is None:
        return None
    result: dict[str, float] = {}
    with open(path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        if "lev_similarity" not in (reader.fieldnames or []):
            return None
        for row in reader:
            sid = row["statute_id"]
            try:
                result[sid] = float(row["lev_similarity"])
            except (ValueError, KeyError):
                result[sid] = -1.0
    return result


# ---------------------------------------------------------------------------
# History CSV
# ---------------------------------------------------------------------------

HISTORY_HEADER = [
    "timestamp",
    "label",
    "mean_score",
    "n_statutes",
    "n_perfect",
    "n_above_99",
    "n_above_95",
    "n_below_90",
]


def _append_history(timestamp: str, label: str, stats: dict) -> None:
    path = _history_path()
    write_header = not path.exists()
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if write_header:
            w.writerow(HISTORY_HEADER)
        w.writerow(
            [
                timestamp,
                label,
                f"{stats['mean']:.4f}",
                stats["n"],
                stats["perfect"],
                stats["above_99"],
                stats["above_95"],
                stats["below_90"],
            ]
        )


def _load_history() -> list[dict]:
    path = _history_path()
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


# ---------------------------------------------------------------------------
# Display functions
# ---------------------------------------------------------------------------


# Opt-in environment flag: when set to a truthy value, the Finland bench ALSO
# renders the shared cross-jurisdiction unified summary (via the bench contract)
# in addition to its legacy summary. Default (unset) leaves FI output exactly as
# it has always been, so the many FI bench tests stay green untouched.
_FI_BENCH_UNIFIED_ENV = "LAWVM_BENCH_UNIFIED"


def _fi_bench_unified_enabled() -> bool:
    return os.environ.get(_FI_BENCH_UNIFIED_ENV, "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def _fi_unit_results_from_rows(
    flat: list[tuple[str, float, str]],
    *,
    section_sims: dict[str, float] | None = None,
) -> list["BenchUnitResult"]:
    """Build contract ``BenchUnitResult``s from already-computed FI bench rows.

    Maps the existing per-statute numbers onto the two contract axes WITHOUT
    re-running replay (the expensive work is already done):

    - ``text_err = 1 - text_sim`` when a text score was computed (``sim >= 0``).
    - ``structural_err = 1 - section_sim`` when section scoring ran for the row
      (``section_sims`` provides it), else ``None`` (axis not attempted on the
      text-only run). When a structural axis is present the typed residue is not
      available from the flat rows, so reconciliation is skipped for those rows
      by leaving ``structural_err`` unset whenever no section score exists.
    - non-scored / crashed rows map onto the matching ``BenchStatus`` so the
      scored/non-scored/crashed partition matches the legacy summary exactly.
    """
    from lawvm.core.bench_contract import BenchStatus, BenchUnitResult

    _status_map = {
        "NO_TRUTH": BenchStatus.NO_TRUTH,
        "NO_ORACLE_TREE": BenchStatus.NO_TRUTH,
        "NO_ORACLE_SECS": BenchStatus.NO_TRUTH,
        "SOURCE_UNAVAILABLE": BenchStatus.SOURCE_UNAVAILABLE,
        _ORACLE_STALE_DIAGNOSIS: BenchStatus.ORACLE_STALE,
        _BLOCKED_RESIDUAL_STATUS: BenchStatus.BLOCKED_RESIDUAL,
    }
    _status_map.update(
        {
            status: BenchStatus.ORACLE_STALE
            for status in _SV_ORACLE_NONCOMMENSURABLE_STATUSES
        }
    )
    out: "list[BenchUnitResult]" = []
    for sid, sim, status in flat:
        if sim < 0:
            mapped = _status_map.get(status)
            if mapped is not None:
                # The shared contract requires a typed witness for a blocked
                # residual. The legacy flat row has no separate diagnostic
                # column, but its stable status string is the preserved
                # blocker receipt; do not drop it at this adapter seam.
                witnesses = (
                    (status,)
                    if mapped is BenchStatus.BLOCKED_RESIDUAL
                    else ()
                )
                out.append(
                    BenchUnitResult(
                        unit_id=sid,
                        bench_unit_status=mapped,
                        witnesses=witnesses,
                    )
                )
            else:
                # Genuine exception (status == str(exception)) — a crash.
                out.append(
                    BenchUnitResult(
                        unit_id=sid, bench_unit_status=BenchStatus.CRASH, witnesses=(status,)
                    )
                )
            continue
        structural_err: float | None = None
        if section_sims is not None:
            sec = section_sims.get(sid)
            if sec is not None and sec >= 0:
                structural_err = 1.0 - sec
        out.append(
            BenchUnitResult(
                unit_id=sid,
                bench_unit_status=BenchStatus.SCORED,
                structural_err=structural_err,
                text_err=1.0 - sim,
            )
        )
    return out


def _show_unified_summary_fi(
    flat: list[tuple[str, float, str]],
    label: str,
    *,
    section_sims: dict[str, float] | None = None,
) -> None:
    """Render the shared cross-jurisdiction summary for FI (env-var gated)."""
    from lawvm.core.bench_aggregate import render_summary

    unit_results = _fi_unit_results_from_rows(flat, section_sims=section_sims)
    for line in render_summary(unit_results, label, jurisdiction="fi"):
        print(line)


def _show_summary(
    results: list[tuple[int, str, float, str, float]],
    label: str,
    *,
    oracle_stale_adjusted: dict[str, Any] | None = None,
    verified: dict[str, tuple[str, int]] | None = None,
    lev_sims: dict[str, float] | None = None,
) -> None:
    flat = [(sid, sim, st) for _, sid, sim, st, _ in results]
    stats = _compute_stats(flat)
    _nonscored = [(sid, st) for sid, sim, st in flat if sim < 0]
    _crashed_n = sum(1 for _, st in _nonscored if st not in _NONSCORED_STATUSES)
    _blocked_n = sum(1 for _, st in _nonscored if st == _BLOCKED_RESIDUAL_STATUS)
    _excluded_n = len(_nonscored) - _crashed_n - _blocked_n
    status_counts = Counter(st for _, _sim, st in flat)
    print()
    print(f"=== BENCHMARK SUMMARY  label={label} ===")
    print(
        f"  Statutes   : {stats['n']} scored  "
        f"crashed: {_crashed_n}  excluded(no oracle/source): {_excluded_n}  "
        f"blocked residual: {_blocked_n}"
    )
    print(
        "  Row statuses: "
        + ", ".join(
            f"{status}={count}" for status, count in sorted(status_counts.items())
        )
    )
    if oracle_stale_adjusted is not None:
        if oracle_stale_adjusted["mean"] is None:
            print(
                f"  Oracle-aware mean error : n/a"
                f"  (excluded {len(oracle_stale_adjusted['excluded'])} ORACLE_STALE statutes)"
            )
        else:
            print(
                f"  Oracle-aware mean error : {(1 - float(oracle_stale_adjusted['mean'])) * 100:.2f}%"
                f"  (excluded {len(oracle_stale_adjusted['excluded'])} ORACLE_STALE statutes)"
            )
        if stats["n"] == 0:
            print("  Raw mean error          : n/a")
        else:
            print(f"  Raw mean error          : {(1 - stats['mean']) * 100:.2f}%")
    else:
        if stats["n"] == 0:
            print("  Mean error : n/a")
        else:
            print(f"  Mean error : {(1 - stats['mean']) * 100:.2f}%")
    print(
        f"  Perfect  : {stats['perfect']}  >=99%: {stats['above_99']}  "
        f">=95%: {stats['above_95']}  <90%: {stats['below_90']}"
    )
    if verified:
        total = stats["n"]
        _solved_statuses = {"CLEAN", "ACCEPTABLE"}

        def _vstatus(sid: str) -> str:
            tup = verified.get(sid)
            return tup[0] if tup else ""

        def _is_solved(sid: str, sim: float) -> bool:
            """True when statute is classified as solved AND hasn't regressed >0.1 pp.

            Regression guard only applies to CLEAN/min_pct=100 statutes: for those
            the bench score must stay at 100%.  ACCEPTABLE statutes may have varying
            bench scores by design (oracle divergence accepted), so no guard there.
            """
            tup = verified.get(sid)
            if tup is None:
                return False
            status, min_pct = tup
            if status not in _solved_statuses:
                return False
            # Regression guard: only for CLEAN/perfect (min_pct=100) cases.
            # ACCEPTABLE statutes have varying bench scores by design (oracle
            # divergence accepted), so no guard there — matching the docstring intent.
            if status == "CLEAN" and min_pct == 100 and sim < 0.999:
                return False  # was perfect, now regressed
            return True

        ok_pairs = [(sid, sim) for _, sid, sim, _, _ in results if sim >= 0]
        solved = sum(1 for sid, sim in ok_pairs if _is_solved(sid, sim))
        regressed = sum(
            1 for sid, sim in ok_pairs
            if _vstatus(sid) in _solved_statuses and not _is_solved(sid, sim)
        )
        known_issue = sum(1 for sid, _ in ok_pairs if _vstatus(sid) == "KNOWN_ISSUE")
        unclassified = sum(
            1 for sid, _ in ok_pairs
            if _vstatus(sid) not in _solved_statuses | {"KNOWN_ISSUE"}
        )
        residual = total - solved
        regressed_note = f", {regressed} regressed" if regressed else ""
        # Mean structural error for non-solved statutes
        residual_sims = [
            sim for sid, sim in ok_pairs
            if not _is_solved(sid, sim)
        ]
        residual_mean_err = (1.0 - (sum(residual_sims) / len(residual_sims))) if residual_sims else 0.0
        lev_part = ""
        if lev_sims:
            residual_levs = [lev_sims[sid] for sid, sim in ok_pairs if not _is_solved(sid, sim) and sid in lev_sims]
            if residual_levs:
                lev_part = f"  lev {(1.0 - sum(residual_levs)/len(residual_levs)) * 100:.2f}%"
        print(
            f"  Residual (excl. {solved} solved{regressed_note}):"
            f" mean err {residual_mean_err * 100:.2f}%{lev_part}"
            f"  ({residual} statutes: {known_issue} known-issue, {unclassified} unclassified)"
        )


def _show_worst(
    results: list[tuple[int, str, float, str, float]],
    top: int,
    lev_sims: dict[str, float] | None = None,
    verified: dict[str, tuple[str, int]] | None = None,
) -> None:
    ok = [(sid, sim) for _, sid, sim, st, _ in results if sim >= 0]
    worst = sorted(ok, key=lambda x: x[1])[:top]
    if not worst:
        return
    print(f"\n=== WORST {top} ===")
    for sid, sim in worst:
        lev_part = ""
        if lev_sims is not None:
            lev = lev_sims.get(sid, -1.0)
            lev_part = f"  lev {(1 - lev) * 100:.2f}%" if lev >= 0 else "  lev ---"
        tag = ""
        if verified:
            tup = verified.get(sid)
            if tup:
                vstatus, min_pct = tup
                if vstatus in ("CLEAN", "ACCEPTABLE"):
                    # Regression guard only for CLEAN/perfect — ACCEPTABLE divergences accepted by design
                    if vstatus == "CLEAN" and min_pct == 100 and sim < 0.999:
                        tag = "  [regressed]"
                    else:
                        tag = "  [solved]"
                elif vstatus == "KNOWN_ISSUE":
                    tag = "  [known]"
        print(f"  {sid:12s}  err {(1 - sim) * 100:.2f}%{lev_part}{tag}")


def _show_errors(results: list[tuple[int, str, float, str, float]]) -> None:
    """Print non-scored statutes at the very end so they're visible in tail output.

    Splits the sim<0 population into three genuinely different categories:
      * EXCLUDED — no oracle/source to compare against (NO_TRUTH, SOURCE_UNAVAILABLE,
        ORACLE_STALE). Not a defect: e.g. a fully-superseded decree whose oracle
        redirects to a successor statute. Excluded from the mean; NOT a crash.
      * BLOCKED — a typed source-faithful residual deliberately withheld replay.
        It is excluded from scoring but is not an implementation crash.
      * CRASHED — a real exception was raised during replay (status carries the
        exception text). These are actionable bugs.
    """
    nonscored = [(sid, st) for _, sid, sim, st, _ in results if sim < 0]
    if not nonscored:
        return
    blocked = [
        (sid, st) for sid, st in nonscored if st == _BLOCKED_RESIDUAL_STATUS
    ]
    excluded = [
        (sid, st)
        for sid, st in nonscored
        if st in _NONSCORED_STATUSES and st != _BLOCKED_RESIDUAL_STATUS
    ]
    crashed = [(sid, st) for sid, st in nonscored if st not in _NONSCORED_STATUSES]
    if excluded:
        print(
            f"\n=== EXCLUDED ({len(excluded)} statute(s), no oracle/source — "
            f"not scored, NOT crashes) ==="
        )
        for sid, status in excluded:
            print(f"  {sid:12s}  {status}")
    if blocked:
        print(
            f"\n=== BLOCKED ({len(blocked)} statute(s), typed residuals — "
            "replay intentionally withheld) ==="
        )
        for sid, status in blocked:
            print(f"  {sid:12s}  {status}")
    if crashed:
        print(f"\n=== ERRORS ({len(crashed)} statute(s) CRASHED — excluded from mean) ===")
        for sid, status in crashed:
            print(f"  {sid:12s}  {status}")
        print("^^^ These statutes crashed during bench and were excluded from scoring.")
        print("    Fix the crash or investigate with: uv run lawvm diff <SID>")


def _show_history(rows: list[dict]) -> None:
    if not rows:
        print("No benchmark history yet.")
        return
    print(f"{'Timestamp':<22}  {'Label':<10}  {'MeanErr':>8}  {'N':>5}  {'Perfect':>7}  {'>=99%':>6}  {'<90%':>5}")
    print("-" * 80)
    for row in rows:
        mean = float(row.get("mean_score", 0))
        print(
            f"  {row.get('timestamp', '?'):<20}  {row.get('label', '?'):<10}  "
            f"{(1 - mean) * 100:>6.2f}%  {row.get('n_statutes', '?'):>5}  "
            f"{row.get('n_perfect', '?'):>7}  {row.get('n_above_99', '?'):>6}  "
            f"{row.get('n_below_90', '?'):>5}"
        )


def _show_regressions(history: list[dict]) -> None:
    if len(history) < 2:
        print("Need at least 2 benchmark runs to show regressions.")
        return
    prev = history[-2]
    curr = history[-1]
    print(f"Comparing {prev['label']} → {curr['label']}")

    # Load per-statute data for both
    prev_data = _load_run_by_label(prev["label"])
    curr_data = _load_run_by_label(curr["label"])
    if prev_data is None or curr_data is None:
        print("Per-statute run data not found — only aggregate history available.")
        prev_mean = float(prev["mean_score"])
        curr_mean = float(curr["mean_score"])
        print(
            f"  {prev['label']}: mean_err={(1 - prev_mean) * 100:.2f}%  "
            f"perfect={prev['n_perfect']}  >=99%={prev['n_above_99']}"
        )
        print(
            f"  {curr['label']}: mean_err={(1 - curr_mean) * 100:.2f}%  "
            f"perfect={curr['n_perfect']}  >=99%={curr['n_above_99']}"
        )
        return

    prev_map = dict(prev_data)
    curr_map = dict(curr_data)

    regressions = []
    improvements = []
    for sid in sorted(set(prev_map) | set(curr_map)):
        p = prev_map.get(sid, -1.0)
        c = curr_map.get(sid, -1.0)
        if p < 0 or c < 0:
            continue
        delta = c - p
        if delta < -0.001:
            regressions.append((sid, p, c, delta))
        elif delta > 0.001:
            improvements.append((sid, p, c, delta))

    if regressions:
        print(f"\n  REGRESSIONS ({len(regressions)}):")
        for sid, p, c, d in sorted(regressions, key=lambda x: x[3]):
            print(f"    {sid:12s}  err {(1 - p) * 100:.2f}% → {(1 - c) * 100:.2f}%  ({-d * 100:+.2f}pp)")
    else:
        print("\n  No regressions.")

    if improvements:
        print(f"\n  IMPROVEMENTS ({len(improvements)}):")
        for sid, p, c, d in sorted(improvements, key=lambda x: -x[3])[:10]:
            print(f"    {sid:12s}  err {(1 - p) * 100:.2f}% → {(1 - c) * 100:.2f}%  ({-d * 100:+.2f}pp)")


def _decade(sid: str) -> str:
    """Extract decade string from statute ID (e.g. '1978/38' → '1970s')."""
    try:
        year = int(sid.split("/")[0])
        return f"{(year // 10) * 10}s"
    except (ValueError, IndexError):
        return "????"


def _corpus_stats(corpus: list[tuple[int, str]]) -> None:
    """Print corpus statistics by decade: N statutes, amendment count distribution."""
    from collections import defaultdict

    by_decade: dict[str, list[int]] = defaultdict(list)
    for count, sid in corpus:
        by_decade[_decade(sid)].append(count)

    total = len(corpus)
    zero_amend = sum(1 for c, _ in corpus if c == 0)
    print(f"\n=== CORPUS STATS ({total} statutes) ===")
    print(
        f"  0-amendment: {zero_amend} ({zero_amend / total:.0%})  "
        f"≥1-amendment: {total - zero_amend} ({(total - zero_amend) / total:.0%})"
    )
    print(f"\n  {'Decade':<8}  {'N':>5}  {'0-amend':>8}  {'AvgAmend':>10}  {'MaxAmend':>10}")
    print("  " + "-" * 50)
    for decade in sorted(by_decade):
        counts = by_decade[decade]
        n = len(counts)
        zero = sum(1 for c in counts if c == 0)
        avg = sum(counts) / n
        mx = max(counts)
        print(f"  {decade:<8}  {n:>5}  {zero:>7} ({zero * 100 // n:>2}%)  {avg:>10.1f}  {mx:>10}")


def _show_by_decade(data: list[tuple[str, float]], corpus: list[tuple[int, str]] | None = None) -> None:
    """Print score breakdown grouped by enactment decade.

    corpus: if provided, add mean amendment count column.
    """
    from collections import defaultdict

    by_decade: dict[str, list[float]] = defaultdict(list)
    amend_by_decade: dict[str, list[int]] = defaultdict(list)

    # Build amendment count lookup from corpus if available
    amend_map: dict[str, int] = {}
    if corpus:
        for count, sid in corpus:
            amend_map[sid] = count

    for sid, sim in data:
        if sim >= 0:
            by_decade[_decade(sid)].append(sim)
            if sid in amend_map:
                amend_by_decade[_decade(sid)].append(amend_map[sid])

    has_amend = bool(amend_map)
    header = f"  {'Decade':<8}  {'N':>5}  {'Mean':>7}  {'>=99%':>6}  {'<90%':>5}  {'<70%':>5}"
    if has_amend:
        header += f"  {'AvgAmend':>9}"
    print("\n=== BY DECADE ===")
    print(header)
    print("  " + "-" * (50 + (10 if has_amend else 0)))
    for decade in sorted(by_decade):
        sims = by_decade[decade]
        n = len(sims)
        mean = sum(sims) / n
        above_99 = sum(1 for s in sims if s >= 0.99)
        below_90 = sum(1 for s in sims if s < 0.90)
        below_70 = sum(1 for s in sims if s < 0.70)
        row = f"  {decade:<8}  {n:>5}  {mean:>7.2%}  {above_99:>6}  {below_90:>5}  {below_70:>5}"
        if has_amend and amend_by_decade[decade]:
            avg_a = sum(amend_by_decade[decade]) / len(amend_by_decade[decade])
            row += f"  {avg_a:>9.1f}"
        print(row)


def _show_run(label: str, top: int = 20, by_decade: bool = False, filter_decade: str | None = None) -> None:
    """Show worst performers from a past labeled run without re-running."""
    data = _load_run_by_label(label)
    if data is None:
        print(f"ERROR: no run found for label '{label}'", file=sys.stderr)
        sys.exit(1)

    lev_data = _load_run_lev_sims(label)

    if filter_decade:
        data = [(sid, sim) for sid, sim in data if _decade(sid) == filter_decade]

    sims = [sim for _, sim in data if sim >= 0]
    if not sims:
        print(f"ERROR: run '{label}' has no valid results", file=sys.stderr)
        sys.exit(1)

    mean = sum(sims) / len(sims)
    perfect = sum(1 for s in sims if s >= 1.0)
    above_99 = sum(1 for s in sims if s >= 0.99)
    above_95 = sum(1 for s in sims if s >= 0.95)
    below_90 = sum(1 for s in sims if s < 0.90)

    print(f"=== BENCHMARK RUN: {label} ===")
    print(f"  Statutes  : {len(sims)}  Mean error: {(1 - mean) * 100:.2f}%")
    print(f"  Perfect: {perfect}  >=99%: {above_99}  >=95%: {above_95}  <90%: {below_90}")

    if by_decade:
        _show_by_decade(data)

    worst = sorted(data, key=lambda x: x[1])[:top]
    print(f"\n=== WORST {top} ===")
    for sid, sim in worst:
        if sim >= 0:
            lev_part = ""
            if lev_data is not None:
                lev = lev_data.get(sid, -1.0)
                lev_part = f"  lev {(1 - lev) * 100:.2f}%" if lev >= 0 else "  lev ---"
            print(f"  {sid:12s}  err {(1 - sim) * 100:.2f}%{lev_part}")
    print()


def _show_compare(label_a: str, label_b: str, top: int = 20) -> None:
    from collections import defaultdict

    data_a = _load_run_by_label(label_a)
    data_b = _load_run_by_label(label_b)

    if data_a is None:
        print(f"ERROR: no run found for label '{label_a}'", file=sys.stderr)
        sys.exit(1)
    if data_b is None:
        print(f"ERROR: no run found for label '{label_b}'", file=sys.stderr)
        sys.exit(1)

    map_a = dict(data_a)
    map_b = dict(data_b)

    raw_diffs = []
    for sid in sorted(set(map_a) | set(map_b)):
        a = map_a.get(sid, -1.0)
        b = map_b.get(sid, -1.0)
        if a < 0 or b < 0:
            continue
        raw_diffs.append((sid, a, b, b - a))

    raw_regressions = [(s, a, b, d) for s, a, b, d in raw_diffs if d < -0.001]
    raw_improvements = [(s, a, b, d) for s, a, b, d in raw_diffs if d > 0.001]
    unchanged = [s for s, a, b, d in raw_diffs if abs(d) <= 0.001]

    shown_regressions = sorted(raw_regressions, key=lambda x: x[3])[:top]
    shown_improvements = sorted(raw_improvements, key=lambda x: -x[3])[:top]

    proof_cache: dict[str, dict[str, object]] = {}

    def with_proof(rows: list[tuple[str, float, float, float]]) -> list[tuple[str, float, float, float, dict[str, object]]]:
        out: list[tuple[str, float, float, float, dict[str, object]]] = []
        for sid, a, b, d in rows:
            proof = proof_cache.setdefault(sid, _bench_tail_proof_summary(sid))
            out.append((sid, a, b, d, proof))
        return out

    regressions = with_proof(shown_regressions)
    improvements = with_proof(shown_improvements)

    sims_a = [a for _, a, _b, _d in raw_diffs]
    sims_b = [b for _, _a, b, _d in raw_diffs]
    mean_a = sum(sims_a) / len(sims_a) if sims_a else 0.0
    mean_b = sum(sims_b) / len(sims_b) if sims_b else 0.0

    regression_tiers: dict[str, int] = defaultdict(int)
    improvement_tiers: dict[str, int] = defaultdict(int)
    for _sid, _a, _b, _d, proof in regressions:
        regression_tiers[str(proof.get("display_primary_tier") or "UNRESOLVED")] += 1
    for _sid, _a, _b, _d, proof in improvements:
        improvement_tiers[str(proof.get("display_primary_tier") or "UNRESOLVED")] += 1

    print(f"Comparing {label_a} vs {label_b}  (N={len(raw_diffs)})")
    left_identity, left_manifest_available, left_identity_error = (
        _load_run_verification_identity(label_a)
    )
    right_identity, right_manifest_available, right_identity_error = (
        _load_run_verification_identity(label_b)
    )
    verification_binding: FinlandBenchVerificationBinding = (
        compare_finland_bench_verification_identities(
            left=left_identity,
            right=right_identity,
            left_label=label_a,
            right_label=label_b,
            left_manifest_available=left_manifest_available,
            right_manifest_available=right_manifest_available,
        )
    )
    print(f"  Verification identity: {verification_binding.status.value}")
    for residual in verification_binding.residuals:
        print(f"    {residual.code.value}: {residual.detail}")
    for side, error in (("left", left_identity_error), ("right", right_identity_error)):
        if error is not None:
            print(f"    GB5.{side.upper()}_MANIFEST_INVALID: {error}")
    selection_a = _load_run_selection_as_of(label_a)
    selection_b = _load_run_selection_as_of(label_b)
    if selection_a or selection_b:
        print(f"  Selection as-of: {selection_a or 'unknown'} → {selection_b or 'unknown'}")
        if selection_a and selection_b and selection_a != selection_b:
            print(
                "  WARNING: runs used different FI oracle-selection horizons; "
                "date-driven oracle/source applicability drift can masquerade as score regression."
            )
    print(f"  Mean error: {(1 - mean_a) * 100:.2f}% → {(1 - mean_b) * 100:.2f}%  ({(mean_b - mean_a) * 100:+.2f}pp)")
    print(f"  Regressions: {len(raw_regressions)}  Improvements: {len(raw_improvements)}  Unchanged: {len(unchanged)}")

    if regressions:
        if len(raw_regressions) > len(regressions):
            print(f"  Showing worst {len(regressions)}/{len(raw_regressions)} regressions by error delta")
        print("  Regression display tiers:")
        for tier, n in sorted(regression_tiers.items(), key=lambda item: (-item[1], item[0])):
            print(f"    {tier:<28} {n:4d}")
        print(f"\n  REGRESSIONS ({len(regressions)} shown):")
        for sid, a, b, d, proof in regressions:
            tier = str(proof.get("display_primary_tier") or "UNRESOLVED")
            mixed = "yes" if proof.get("mixed_replay_risk") else "no"
            print(
                f"    {sid:12s}  err {(1 - a) * 100:.2f}% → {(1 - b) * 100:.2f}%  ({-d * 100:+.2f}pp)"
                f"  tier={tier} mixed={mixed}"
            )

    if improvements:
        if len(raw_improvements) > len(improvements):
            print(f"  Showing best {len(improvements)}/{len(raw_improvements)} improvements by error delta")
        print("  Improvement display tiers:")
        for tier, n in sorted(improvement_tiers.items(), key=lambda item: (-item[1], item[0])):
            print(f"    {tier:<28} {n:4d}")
        print(f"\n  IMPROVEMENTS ({len(improvements)} shown):")
        for sid, a, b, d, proof in improvements:
            tier = str(proof.get("display_primary_tier") or "UNRESOLVED")
            mixed = "yes" if proof.get("mixed_replay_risk") else "no"
            print(
                f"    {sid:12s}  err {(1 - a) * 100:.2f}% → {(1 - b) * 100:.2f}%  ({-d * 100:+.2f}pp)"
                f"  tier={tier} mixed={mixed}"
            )

    print()


# ---------------------------------------------------------------------------
# Failure-mode diagnosis (--diagnose, used with --show)
# ---------------------------------------------------------------------------

def _diag_num_text(el) -> str:
    num = el.find("{*}num")
    if num is None:
        num = el.find("num")
    if num is not None and num.text:
        return num.text.strip()
    return ""


def _bench_tail_proof_summary(statute_id: str) -> dict[str, object]:
    from lawvm.core.compile_metadata_default import build_default_compile_metadata
    from lawvm.tools.evidence import build_evidence_bundle, _display_primary_tier

    with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
        bundle = build_evidence_bundle(
            statute_id,
            mode="legal_pit",
            include_bisect=True,
            compile_metadata=build_default_compile_metadata(
                jurisdiction="fi",
                source_bundle_hash="sha256:bench-compare",
                build_id="cli.bench.compare.fi",
            ),
        )
    if bundle.get("error"):
        return {
            "primary_proof_tier": "ERROR",
            "display_primary_tier": "ERROR",
            "mixed_replay_risk": False,
        }
    proof_kinds = {
        str(item.get("kind") or "")
        for item in (bundle.get("proof_claims") or [])
        if str(item.get("kind") or "")
    }
    primary = str(bundle.get("primary_proof_tier") or "UNRESOLVED")
    display = _display_primary_tier(primary, proof_kinds)
    strict_reasons = {
        str(reason or "")
        for reason in (bundle.get("strict_fail_reasons") or [])
        if str(reason or "")
    }
    selected_section_kinds = {
        str(item.get("selected_kind") or "")
        for item in (bundle.get("section_claims") or [])
        if str(item.get("selected_kind") or "")
    }
    mixed = (
        primary != "PROVED_REPLAY_BUG"
        and "replay_divergence" in selected_section_kinds
        and bool(strict_reasons & {
            "APPLY.TREE_INVARIANT_VIOLATION",
            "APPLY.REPLAY_PRODUCT_INVARIANT_VIOLATION",
            "LOWER.CONTEXT_DEPENDENT_ANCHOR_RESOLUTION",
            "PARSE.EXTRACTION_FALLBACK",
            "APPLY.FALLBACK_WHOLE_SECTION_REPLACE",
            "ELAB.OMISSION_EXPANSION",
            "APPLY.UNCOVERED_BODY_RECOVERY",
        })
    )
    return {
        "primary_proof_tier": primary,
        "display_primary_tier": display,
        "mixed_replay_risk": mixed,
    }


def _diag_norm_num(s: str) -> str:
    return re.sub(r"[\s§.]", "", s).lower()


def _diag_el_text(el) -> str:
    from lawvm.core.ir import IRNode
    from lawvm.core.ir_helpers import irnode_to_text
    from lawvm.xml_ingest import xml_element_to_text

    if isinstance(el, IRNode):
        return irnode_to_text(el)
    return xml_element_to_text(el)


def _diag_extract_sections(root) -> dict[str, Any]:
    from lawvm.tools.section_keys import extract_oracle_sections

    return extract_oracle_sections(root)


def _diag_score(r_el, o_el) -> float:
    r = re.sub(r"[^a-z0-9äöå]", "", _diag_el_text(r_el).lower())
    o = re.sub(r"[^a-z0-9äöå]", "", _diag_el_text(o_el).lower())
    if not r and not o:
        return 1.0
    if not r or not o:
        return 0.0
    return _levenshtein_ratio(r, o)


def _classify_section_pair(r_el, o_el, o_text: str) -> str:
    """Classify a diverging section pair into a failure category."""
    if r_el is None:
        return "KUMOTTU_ORACLE" if contains_repeal_notice(o_text) else "UNCOVERED_INSERT"
    if o_el is None:
        return "EXTRA_REPLAY"
    # Both present, diverging content
    if contains_repeal_notice(o_text):
        return "KUMOTTU_ORACLE"
    return "CONTENT_DRIFT"


def _diagnose_run(
    label: str,
    top: int,
    filter_decade: str | None,
    *,
    lang: str = "fi",
) -> None:
    """Async: diagnose failure modes for worst performers in a saved bench run.

    Uses structural section diffs (same computation as bench score) to classify
    divergences by semantic event type.
    """
    from collections import defaultdict
    from lawvm.tools.structural_review import (
        compute_statute_section_diffs,
        _sections_with_diffs,
    )

    data = _load_run_by_label(label)
    if data is None:
        print(f"ERROR: no run found for label '{label}'", file=sys.stderr)
        sys.exit(1)

    if filter_decade:
        data = [(sid, sim) for sid, sim in data if _decade(sid) == filter_decade]

    worst = sorted([(sid, sim) for sid, sim in data if sim >= 0], key=lambda x: x[1])[:top]
    print(f"Diagnosing worst {len(worst)} statutes from run '{label}'...\n")

    agg: Counter[str] = Counter()
    proof_tier_counts: dict[str, int] = defaultdict(int)
    rows = []

    for sid, sim in worst:
        proof = _bench_tail_proof_summary(sid)
        proof_tier_counts[str(proof.get("display_primary_tier") or "UNRESOLVED")] += 1
        try:
            sections, oracle_absent = compute_statute_section_diffs(
                sid,
                oracle_selector_mode="bench_comparable",
                lang=_structural_review_language(lang),
            )
        except (NameError, TypeError, AttributeError):
            raise
        except Exception as exc:
            failure = BenchBoundaryFailure(
                stage="diagnose_section_diff",
                statute_id=sid,
                detail=f"{type(exc).__name__}: {exc}",
                rule_id="lawvm_bench_diagnose_section_diff_failed",
            )
            rows.append((sid, sim, Counter(), f"replay_error:{failure.detail}", proof))
            continue

        if oracle_absent:
            rows.append((sid, sim, Counter({"ORACLE_ABSENT": 1}), "", proof))
            agg["ORACLE_ABSENT"] += 1
            continue

        non_editorial = {
            k: v for k, v in sections.items()
            if v.get("semantic_diff", {}).get("kind") != "editorial_only"
        }
        counts: Counter[str] = Counter()
        for _sec_key, _sd, events in _sections_with_diffs({"sections": non_editorial}):
            for event in events:
                counts[event.get("kind", "unknown")] += 1
        agg.update(counts)
        rows.append((sid, sim, counts, "", proof))

    # Event display order — most actionable first
    _DIAG_CATS = [
        "unit_missing_left",   # section only in oracle → replay defect or source gap
        "unit_missing_right",  # section only in replay → extra/spurious in replay
        "wording_text_changed",
        "heading_text_changed",
        "facet_removed",
        "facet_added",
        "ORACLE_ABSENT",
    ]

    for sid, sim, counts, note, proof in rows:
        parts = [f"{c}={counts[c]}" for c in _DIAG_CATS if counts.get(c)]
        # also show any event kinds not in _DIAG_CATS
        extra = {k: v for k, v in counts.items() if k not in _DIAG_CATS and k != "PERFECT"}
        parts.extend(f"{k}={v}" for k, v in sorted(extra.items()))
        note_str = f"  [{note}]" if note else ""
        tier = str(proof.get("display_primary_tier") or "UNRESOLVED")
        mixed = "yes" if proof.get("mixed_replay_risk") else "no"
        print(f"  {sid:12s}  {sim:.1%}  {', '.join(parts) or '(no events)'}  tier={tier} mixed={mixed}{note_str}")

    total = sum(agg.values())
    print(f"\nAggregate divergences: {total} across {len(worst)} statutes")
    print("Display tiers:")
    for tier, n in sorted(proof_tier_counts.items(), key=lambda item: (-item[1], item[0])):
        print(f"  {tier:<28} {n:4d}")
    for cat in _DIAG_CATS:
        n = agg.get(cat, 0)
        if n:
            pct = n / total * 100 if total else 0
            print(f"  {cat:<30} {n:4d}  ({pct:.0f}%)")
    # Also show any extra event kinds
    for cat, n in sorted(agg.items()):
        if cat not in _DIAG_CATS and n:
            pct = n / total * 100 if total else 0
            print(f"  {cat:<30} {n:4d}  ({pct:.0f}%)")
    print()


# ---------------------------------------------------------------------------
# HTML oracle freshness check (--html-summary)
# ---------------------------------------------------------------------------


def _html_label_summary(
    sids_and_scores: list[tuple[str, float]], *, lang: str = "fi"
) -> None:
    """Report HTML oracle freshness impact on bench scores.

    Compares section counts between the corpus oracle and the live HTML oracle
    to identify statutes where the ZIP is stale (HTML has significantly more
    sections).  Reports mean error split by fresh vs stale oracles so the
    caller can read off an adjusted accuracy figure.

    No replay is performed — only ZIP and HTML metadata are used.
    """
    try:
        from lawvm.finland.finlex_html import html_section_labels
    except ImportError:
        print("\n  HTML summary: finlex_html module not available — skipped.")
        return

    # HTML data now lives in the main farchive DB — no separate cache file needed.

    stale_count = 0
    stale_error_sum = 0.0
    fresh_count = 0
    fresh_error_sum = 0.0
    skipped = 0

    for sid, score in sids_and_scores:
        if score < 0:
            skipped += 1
            continue

        try:
            year, num = sid.split("/", 1)
        except ValueError:
            skipped += 1
            continue

        # HTML section count from cache (cache_only: don't fetch live)
        html_labels = html_section_labels(year, num, max_age_hours=float("inf"))
        if html_labels is None:
            skipped += 1
            continue

        # corpus oracle section count
        oracle_data = get_ground_truth_bytes(
            sid,
            selector=_BENCH_CONSOLIDATED_SELECTOR,
            lang=lang,
        )
        if oracle_data is None:
            skipped += 1
            continue
        zip_count = oracle_data.count(b"<section")
        html_count = len(html_labels)

        error = 1.0 - score
        if html_count > zip_count + 1:  # HTML has significantly more sections
            stale_count += 1
            stale_error_sum += error
        else:
            fresh_count += 1
            fresh_error_sum += error

    total = stale_count + fresh_count
    if total == 0:
        print(f"\n  HTML summary: no comparable statutes found (skipped={skipped}).")
        return

    print(f"\n  HTML oracle freshness check ({total} statutes, {skipped} skipped):")
    if fresh_count:
        mean_fresh_err = fresh_error_sum / fresh_count
        print(
            f"    Fresh oracles:  {fresh_count} ({100 * fresh_count / total:.0f}%)"
            f"  mean error {mean_fresh_err * 100:.2f}%"
        )
    if stale_count:
        mean_stale_err = stale_error_sum / stale_count
        print(
            f"    Stale oracles:  {stale_count} ({100 * stale_count / total:.0f}%)"
            f"  mean error {mean_stale_err * 100:.2f}%"
        )
        if fresh_count:
            adjusted_error = fresh_error_sum / fresh_count
            print(
                f"    Adjusted error (fresh only): {adjusted_error * 100:.2f}%"
                f"  ({100 * (1.0 - adjusted_error):.2f}% accuracy)"
            )


# ---------------------------------------------------------------------------
# Warm oracle (pre-fetch API PITs for statutes lacking PIT versions)
# ---------------------------------------------------------------------------


def _warm_oracle(sids: list[str], *, force: bool = False) -> int:
    """Pre-fetch missing oracle cache entries before parallel benchmarking.

    Only runs when TransparentCorpusStore is active. The warm pass operates on
    the SQLite/API path only and never relies on corpus fallback state.

    Returns the number of statutes successfully cached during this pass.
    """
    from lawvm.corpus_store import get_corpus_store

    with closing(get_corpus_store()) as cs:
        try:
            from lawvm.finland.transparent_store import TransparentCorpusStore
        except ImportError:
            print("  --warm-oracle: TransparentCorpusStore module not available — skipped.")
            return 0

        if not isinstance(cs, TransparentCorpusStore):
            print(
                "  --warm-oracle requires TransparentCorpusStore "
                "(ensure data/finlex.farchive exists)"
            )
            return 0

        # Use the oracle path index for a fast existence check instead of
        # reading each oracle XML individually (which is extremely slow for
        # large corpora — each read_oracle() parses the full XML).
        try:
            oracle_index = cs.oracle_path_index()
            missing = [s for s in sids if s not in oracle_index]
        except Exception as exc:
            # Fallback: check each statute individually (slow path)
            failure = BenchBoundaryFailure(
                stage="warm_oracle_index",
                detail=f"{type(exc).__name__}: {exc}",
                rule_id="lawvm_bench_warm_oracle_index_failed",
            )
            print(f"  {json.dumps(failure.to_dict(), ensure_ascii=False)}", file=sys.stderr)
            missing = [s for s in sids if cs.read_oracle(s) is None]

        if not missing:
            print(f"  All {len(sids)} statutes already have cached oracle entries.")
            return 0

        print(f"  Warming {len(missing)} statutes with missing oracle cache entries...")
        fetched = 0
        for i, sid in enumerate(missing, 1):
            try:
                data = cs.refresh(sid, force=force)
                if data is not None:
                    fetched += 1
            except (NameError, TypeError, AttributeError):
                raise  # programming bugs — fail loud
            except Exception as exc:
                failure = BenchBoundaryFailure(
                    stage="warm_oracle_refresh",
                    statute_id=sid,
                    detail=f"{type(exc).__name__}: {exc}",
                    rule_id="lawvm_bench_warm_oracle_refresh_failed",
                )
                print(f"  {json.dumps(failure.to_dict(), ensure_ascii=False)}", file=sys.stderr)
            if i % 20 == 0 or i == len(missing):
                print(f"    [{i}/{len(missing)}] {fetched} fetched")

        return fetched


def _warm_sources(sids: list[str]) -> int:
    """Pre-fetch missing source/amendment XMLs referenced by the bench corpus.

    This serial pass prevents worker processes from fan-out fetching source
    acts or amendment acts during replay. For source XMLs, a one-time corpus
    bootstrap into SQLite is acceptable because the result is persisted and
    workers thereafter read only from SQLite.
    """
    from lawvm.corpus_store import get_corpus_store
    from lawvm.corpus_store import statute_url
    from lawvm.finland.amendment_selection import amendment_children_by_parent as _amendment_children_by_parent

    with closing(get_corpus_store()) as cs:
        try:
            from lawvm.finland.transparent_store import TransparentCorpusStore
        except ImportError:
            print("  source preflight: TransparentCorpusStore module not available — skipped.")
            return 0

        if not isinstance(cs, TransparentCorpusStore):
            return 0

        children = _amendment_children_by_parent()
        required_ids = set(sids)
        for sid in sids:
            required_ids.update(children.get(sid, ()))

        missing: list[str] = []
        for sid in sorted(required_ids):
            url = statute_url(sid)
            # Check primary archive (source/amendment XMLs live under finlex://sd/... locators)
            _get = getattr(cs._archive, "get", None) or getattr(cs._archive, "get_latest", None)
            if _get is not None and _get(url) is not None:
                continue
            missing.append(sid)

        if not missing:
            print(f"  All {len(required_ids)} source/amendment XMLs already exist in cache.")
            return 0

        print(f"  Warming {len(missing)} missing source/amendment XMLs...")
        fetched = 0
        for i, sid in enumerate(missing, 1):
            try:
                data = cs.refresh_source(sid)
                if data is not None:
                    fetched += 1
            except (NameError, TypeError, AttributeError):
                raise  # programming bugs — fail loud
            except Exception as exc:
                failure = BenchBoundaryFailure(
                    stage="warm_source_refresh",
                    statute_id=sid,
                    detail=f"{type(exc).__name__}: {exc}",
                    rule_id="lawvm_bench_warm_source_refresh_failed",
                )
                print(f"  {json.dumps(failure.to_dict(), ensure_ascii=False)}", file=sys.stderr)
            if i % 20 == 0 or i == len(missing):
                print(f"    [{i}/{len(missing)}] {fetched} fetched")

        return fetched


def _fi_bench_worker_count(args: Any) -> int:
    """Return the Finland bench worker count requested by CLI args."""
    explicit = getattr(args, "parallel", None)
    if explicit is None:
        return max(1, min(_FI_BENCH_DEFAULT_MAX_WORKERS, os.cpu_count() or 1))
    if explicit < 1:
        print("ERROR: --parallel must be a positive integer", file=sys.stderr)
        raise SystemExit(2)
    return explicit


def _fi_bench_pool_kwargs(selection_as_of: date | None) -> dict[str, Any]:
    """Build bounded FI worker-pool options with an explicit inherited-cache context.

    The FI runner deliberately warms read-only corpus indexes in the parent so
    workers can inherit them copy-on-write. Python 3.14's default forkserver
    context both defeats that design and requires a Unix-socket broker, which
    is unavailable in some constrained user sessions. Use ``fork`` where the
    host exposes it; other platforms retain their default context.
    """

    pool_kwargs: dict[str, Any] = {}
    if "fork" in mp.get_all_start_methods():
        pool_kwargs["mp_context"] = mp.get_context("fork")
    if selection_as_of is not None:
        pool_kwargs["initializer"] = _configure_fi_bench_worker
        pool_kwargs["initargs"] = (selection_as_of.isoformat(),)
    return pool_kwargs


def _fi_bench_selection_as_of(args: Any) -> date:
    """Return the FI bench oracle-selection horizon for this run."""
    raw = getattr(args, "selection_as_of", None)
    if not raw:
        return datetime.now(UTC).date()
    try:
        return datetime.strptime(str(raw), "%Y-%m-%d").date()
    except ValueError:
        print(
            f"ERROR: --selection-as-of must be YYYY-MM-DD, got {raw!r}",
            file=sys.stderr,
        )
        raise SystemExit(2)


def _format_bench_run_banner(
    *,
    statute_count: int,
    label: str,
    mode: str,
    workers: int,
    section_score_mode: bool,
    fast_mode: bool,
    text_scores: bool,
    diagnostic_replay: bool,
) -> str:
    return (
        f"Running benchmark: {statute_count} statutes  label={label}  "
        f"mode={mode}  workers={workers}"
        + ("  [+section-score]" if section_score_mode else "")
        + ("  [fast]" if fast_mode else "")
        + ("  [no-text-scores]" if not text_scores else "")
        + ("  [diagnostic-replay]" if diagnostic_replay else "  [quiet-replay]")
    )


# ---------------------------------------------------------------------------
# --mode all_pit : all-historical-PIT aux oracle target (#160)
#
# The default modes compare the replayed statute against ONE oracle snapshot.
# Finlex publishes MULTIPLE selected consolidations over a statute's life. This
# mode turns each published snapshot into a comparison point: replay legal_pit
# at the snapshot's as-of date and score vs THAT snapshot's own-version oracle,
# reusing the bench's structural section-diff + neutralization + penalty
# machinery (via _structural_sim_at_selector -> compute_statute_section_diffs
# with an explicit exact_embedded_version selector). The headline aux metric is
# the "min-over-life < latest" population: statutes whose worst mid-life score
# is below their latest score, i.e. hidden mid-life divergences the single-
# snapshot bench cannot see.
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _AllPitSnapshotResult:
    version_tag: str
    amendment_id: str
    as_of: str | None  # ISO date; None ⇒ unplaceable
    struct_sim: float     # in [0,1]; -1.0 ⇒ not scored (no/absent oracle)
    n_sections: int
    n_penalized: int
    # §11.8 namespaced status kind (VOCAB-02): snapshot-level phase status
    # ("OK" / "UNPLACEABLE:..." / "ERROR:..." / "ORACLE_CONTENT_ABSENT").
    phase_status: str


@dataclass(frozen=True)
class _AllPitStatuteResult:
    sid: str
    snapshots: tuple[_AllPitSnapshotResult, ...]
    # §11.8 namespaced status kind (VOCAB-02): non-OK ⇒ statute-level failure
    # (e.g. ERROR:...).
    phase_status: str = "OK"

    @property
    def scored(self) -> list[_AllPitSnapshotResult]:
        return [s for s in self.snapshots if s.struct_sim >= 0.0]

    @property
    def min_over_life(self) -> float | None:
        scored = self.scored
        return min((s.struct_sim for s in scored), default=None)

    @property
    def latest_scored(self) -> float | None:
        for snap in reversed(self.snapshots):
            if snap.struct_sim >= 0.0:
                return snap.struct_sim
        return None

    @property
    def has_hidden_mid_life_divergence(self) -> bool:
        mn = self.min_over_life
        latest = self.latest_scored
        return mn is not None and latest is not None and mn < latest - 1e-9


def _all_pit_score_one_statute(sid: str) -> _AllPitStatuteResult:
    """Score every published snapshot of *sid* against its own-version oracle.

    Module-level so it can be dispatched to a forked ProcessPoolExecutor worker
    (workers inherit the pre-warmed corpus/index caches via copy-on-write). Never
    raises — statute-level failures are reported as a non-OK statute status.
    """
    from lawvm.finland.corpus import _archive_from_source, get_corpus
    from lawvm.tools.fi_aux_pit_probe import plan_snapshots

    try:
        corpus = get_corpus()
        archive = _archive_from_source(corpus)
        if archive is None:
            return _AllPitStatuteResult(
                sid=sid, snapshots=(), phase_status="ERROR:no-archive"
            )
        plans = plan_snapshots(archive, sid)
    # lawvm-failloud: all-PIT result preserves the named phase-status witness.
    except Exception as exc:  # noqa: BLE001 — surface, don't crash the batch
        return _AllPitStatuteResult(sid=sid, snapshots=(), phase_status=f"ERROR:{exc}")

    snapshots: list[_AllPitSnapshotResult] = []
    for plan in plans:
        if plan.as_of is None:
            snapshots.append(
                _AllPitSnapshotResult(
                    version_tag=plan.version_tag,
                    amendment_id=plan.amendment_id,
                    as_of=None,
                    struct_sim=-1.0,
                    n_sections=0,
                    n_penalized=0,
                    phase_status=f"UNPLACEABLE:{plan.reason}",
                )
            )
            continue
        try:
            sim, n_sections, n_penalized, _events = _structural_sim_at_selector(
                sid,
                oracle_selector=ConsolidatedArtifactSelector.exact_embedded_version(
                    plan.version_tag
                ),
                as_of=plan.as_of.isoformat(),
                corpus=corpus,
            )
        # lawvm-failloud: all-PIT snapshot preserves the named phase-status witness.
        except Exception as exc:  # noqa: BLE001
            snapshots.append(
                _AllPitSnapshotResult(
                    version_tag=plan.version_tag,
                    amendment_id=plan.amendment_id,
                    as_of=plan.as_of.isoformat(),
                    struct_sim=-1.0,
                    n_sections=0,
                    n_penalized=0,
                    phase_status=f"ERROR:{exc}",
                )
            )
            continue
        snapshot_phase_status = "OK" if sim >= 0.0 else "ORACLE_CONTENT_ABSENT"
        snapshots.append(
            _AllPitSnapshotResult(
                version_tag=plan.version_tag,
                amendment_id=plan.amendment_id,
                as_of=plan.as_of.isoformat(),
                struct_sim=sim,
                n_sections=n_sections,
                n_penalized=n_penalized,
                phase_status=snapshot_phase_status,
            )
        )
    return _AllPitStatuteResult(sid=sid, snapshots=tuple(snapshots))


def _run_all_pit(
    sids: list[str],
    *,
    workers: int = 1,
    verbose: bool = True,
) -> list[_AllPitStatuteResult]:
    """Drive the all_pit scorer over *sids*, optionally in parallel."""
    total = len(sids)
    results: list[_AllPitStatuteResult] = cast(
        list[_AllPitStatuteResult], [None] * total
    )
    if workers > 1:
        # Warm only the compact amendment relationship map.  The consolidated
        # oracle path index scans/decompresses the entire archive and must not
        # be built in the parent (or inherited by every forked worker).
        from lawvm.finland.amendment_selection import (
            amendment_children_by_parent as _amendment_children_by_parent,
        )
        from lawvm.finland.corpus import _get_corpus_store

        _get_corpus_store()
        _amendment_children_by_parent()

        from concurrent.futures import ProcessPoolExecutor, as_completed

        # Reuse the FI runner's explicit inherited-cache context.  Python 3.14
        # defaults to forkserver on Linux; that both discards the warmed COW
        # indexes and can fail in constrained sessions before a worker starts.
        with ProcessPoolExecutor(
            max_workers=workers,
            **_fi_bench_pool_kwargs(None),
        ) as pool:
            future_to_idx = {
                pool.submit(_all_pit_score_one_statute, sid): idx
                for idx, sid in enumerate(sids)
            }
            done = 0
            for future in as_completed(future_to_idx):
                idx = future_to_idx[future]
                res = future.result()
                results[idx] = res
                done += 1
                if verbose:
                    _print_all_pit_statute(res, prefix=f"[{done}/{total}] ")
    else:
        for idx, sid in enumerate(sids):
            res = _all_pit_score_one_statute(sid)
            results[idx] = res
            if verbose:
                _print_all_pit_statute(res, prefix=f"[{idx + 1}/{total}] ")
    return list(results)


def _fmt_all_pit_sim(sim: float) -> str:
    return "   n/a" if sim < 0 else f"{100 * sim:6.2f}%"


def _print_all_pit_statute(res: _AllPitStatuteResult, *, prefix: str = "") -> None:
    if res.phase_status != "OK":
        print(f"\n{prefix}=== {res.sid} === {res.phase_status}")
        return
    print(f"\n{prefix}=== {res.sid}  ({len(res.snapshots)} published snapshots) ===")
    print(
        f"  {'as_of':<12} {'version':<10} {'amend':<10} {'struct':>7} "
        f"{'secs':>5} {'pen':>4}  status"
    )
    traj: list[str] = []
    for s in res.snapshots:
        as_of = s.as_of or "-"
        print(
            f"  {as_of:<12} {s.version_tag:<10} {s.amendment_id:<10} "
            f"{_fmt_all_pit_sim(s.struct_sim):>7} {s.n_sections:>5} "
            f"{s.n_penalized:>4}  {s.phase_status}"
        )
        traj.append("n/a" if s.struct_sim < 0 else f"{100 * s.struct_sim:.1f}")
    if res.scored:
        mn = res.min_over_life or 0.0
        latest = res.latest_scored
        print(f"  trajectory: {' -> '.join(traj)}")
        print(
            f"  min-over-life={100 * mn:.2f}%  "
            f"latest={_fmt_all_pit_sim(latest if latest is not None else -1.0).strip()}"
            f"  hidden-mid-life-divergence="
            f"{'YES' if res.has_hidden_mid_life_divergence else 'no'}"
        )


def _show_all_pit_summary(results: list[_AllPitStatuteResult]) -> None:
    """Print the all_pit aggregate: per-snapshot pool + headline min<latest."""
    ok = [r for r in results if r.phase_status == "OK"]
    failed = [r for r in results if r.phase_status != "OK"]
    n_snapshots = sum(len(r.snapshots) for r in ok)
    n_scored = sum(len(r.scored) for r in ok)
    scored_sims = [s.struct_sim for r in ok for s in r.scored]
    multi = [r for r in ok if len(r.scored) > 1]
    hidden = [r for r in ok if r.has_hidden_mid_life_divergence]

    print("\n" + "=" * 60)
    print("ALL-HISTORICAL-PIT AUX SUMMARY")
    print("=" * 60)
    print(f"  statutes scored           : {len(ok)}  ({len(failed)} failed)")
    print(f"  published snapshots        : {n_snapshots}  ({n_scored} scored)")
    if scored_sims:
        mean = sum(scored_sims) / len(scored_sims)
        print(f"  mean per-snapshot struct   : {100 * mean:.2f}%")
    print(f"  statutes with >1 scored snap: {len(multi)}")
    print(
        f"  HEADLINE hidden-mid-life    : {len(hidden)}"
        + (f"  ({100 * len(hidden) / len(multi):.1f}% of multi-snapshot)" if multi else "")
    )
    if hidden:
        print("\n  hidden mid-life divergences (min-over-life < latest):")
        for r in sorted(hidden, key=lambda x: (x.min_over_life or 0.0)):
            mn = r.min_over_life or 0.0
            latest = r.latest_scored or 0.0
            print(
                f"    {r.sid:12s}  min={100 * mn:6.2f}%  latest={100 * latest:6.2f}%"
                f"  ({len(r.scored)} scored snaps)"
            )
    if failed:
        print("\n  failed statutes:")
        for r in failed:
            print(f"    {r.sid:12s}  {r.phase_status}")


def _run_all_pit_mode(
    corpus: list[tuple[int, str]],
    *,
    workers: int,
    anchor_touch: bool = False,
    chunked: bool = False,
    chunk_size: int | None = None,
    run_dir: str | None = None,
    no_resume: bool = False,
) -> None:
    """Entry for ``lawvm bench --mode all_pit``: run + print + summarize.

    ``anchor_touch`` is ADDITIVE and opt-in: when False (the default) the output
    is byte-identical to the pre-existing all_pit report. When True, an extra
    per-anchor-gated touch-relation section (#183) is appended AFTER the standard
    summary — it never alters the standard lines.

    ``chunked`` (also ADDITIVE) swaps the single-shot ``_run_all_pit`` fan-out
    for the chunked/resumable :func:`all_pit_driver.run_all_pit_chunked` driver
    (#187), which bounds peak memory/process count so the full corpus can be
    swept without the OOM/contention deadlock. It produces the SAME
    ``_AllPitStatuteResult`` list, so ``_show_all_pit_summary`` and the anchor-
    touch report are byte-identical to a single-shot run over the same corpus.
    """
    sids = [sid for _, sid in corpus]
    if chunked:
        from lawvm.tools.all_pit_driver import (
            _DEFAULT_CHUNK_SIZE,
            run_all_pit_chunked,
        )

        results = run_all_pit_chunked(
            sids,
            workers=workers,
            chunk_size=chunk_size if chunk_size is not None else _DEFAULT_CHUNK_SIZE,
            run_dir=Path(run_dir) if run_dir else None,
            resume=not no_resume,
            verbose=True,
        )
        # Emit the per-statute detail the single-shot path streams live, so the
        # chunked path's aggregate is preceded by the same per-statute report.
        for idx, res in enumerate(results):
            _print_all_pit_statute(res, prefix=f"[{idx + 1}/{len(results)}] ")
    else:
        print(
            f"Running all-historical-PIT aux target: {len(sids)} statutes  "
            f"workers={workers}"
        )
        results = _run_all_pit(sids, workers=workers, verbose=True)
    _show_all_pit_summary(results)
    if anchor_touch:
        _show_all_pit_anchor_touch(sids, workers=workers)


def _show_all_pit_anchor_touch(sids: list[str], *, workers: int) -> None:
    """Append the frozen-anchor / touch-relation attribution report (#183).

    Runs the §3.3 attribution engine (per-anchor suspect gating + touch
    relation) over *sids* and prints a per-statute-gated summary. Additive: only
    reached when ``--anchor-touch`` is passed, and only prints AFTER the standard
    all_pit summary.
    """
    from lawvm.tools.fi_anchor_manifest import attribute_statute

    print("\n" + "=" * 60)
    print("ANCHOR TOUCH-RELATION ATTRIBUTION (#183, per-anchor gated)")
    print("=" * 60)
    attributions = []
    for sid in sids:
        try:
            attributions.append(attribute_statute(sid))
        except Exception as exc:  # noqa: BLE001 — surface, don't crash the batch
            failure = BenchBoundaryFailure(
                stage="anchor_touch_attribution",
                statute_id=sid,
                detail=f"{type(exc).__name__}: {exc}",
                rule_id="lawvm_bench_anchor_touch_failed",
            )
            print(f"  {sid:12s}  ERROR: {failure.as_message()}")
    ok = [a for a in attributions if a.status == "OK"]
    hidden = [a for a in ok if a.has_hidden_mid_life_divergence]
    n_candidate = sum(len(a.candidate_bug_observations) for a in ok)
    n_untyped = sum(len(a.untyped_observations) for a in ok)
    n_oracle = sum(
        1
        for a in ok
        for o in a.observations
        if o.verdict.startswith("oracle_suspect")
    )
    n_temporal = sum(
        1
        for a in ok
        for o in a.observations
        if o.verdict == "temporal_mismatch_commensurability"
    )
    print(f"  statutes attributed        : {len(ok)}")
    print(f"  hidden mid-life divergences: {len(hidden)}")
    print(f"  oracle-convicted (touch)   : {n_oracle}")
    print(f"  temporal/commensurability  : {n_temporal}")
    print(f"  BUG SIGNAL candidate+untyped: {n_candidate + n_untyped}"
          f"  (candidate={n_candidate} untyped={n_untyped})")
    for a in hidden:
        gate = "GATED-CLEAN" if a.is_gated_clean else "CANDIDATE-BUG"
        print(f"\n  {a.sid}  min={100 * (a.min_over_life or 0):.1f}%"
              f"  latest={100 * (a.latest_scored or 0):.1f}%  [{gate}]")
        for o in a.observations:
            print(f"    {o.section_key:<12} {o.verdict}")
            print(f"      window={o.window}  {o.evidence}")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def main(args) -> None:
    history_only = getattr(args, "history", False)
    compare = getattr(args, "compare", None)  # list of two labels
    regressions_only = getattr(args, "regressions", False)
    show_label = getattr(args, "show", None)
    label = getattr(args, "label", None)
    corpus_path = getattr(args, "corpus", None)
    lang = getattr(args, "lang", "fi") or "fi"
    top = getattr(args, "top", 20)
    by_decade = getattr(args, "by_decade", False)
    filter_decade = getattr(args, "filter_decade", None)
    diagnose = getattr(args, "diagnose", False)
    diagnostic_replay = getattr(args, "diagnostic_replay", False)
    bench_mode = getattr(args, "mode", "official_consolidation") or "official_consolidation"
    raw_slow_replay_statute_ids = tuple(
        str(statute_id)
        for statute_id in (getattr(args, "allow_slow_replay", None) or ())
    )
    if any(not statute_id.strip() for statute_id in raw_slow_replay_statute_ids):
        print(
            "ERROR: --allow-slow-replay requires a non-empty exact STATUTE_ID",
            file=sys.stderr,
        )
        raise SystemExit(2)
    allowed_slow_replay_statute_ids = tuple(
        dict.fromkeys(
            statute_id.strip()
            for statute_id in raw_slow_replay_statute_ids
        )
    )
    slow_replay_justification = str(getattr(args, "slow_replay_justification", "") or "").strip()
    if allowed_slow_replay_statute_ids and not slow_replay_justification:
        print(
            "ERROR: --allow-slow-replay requires --slow-replay-justification "
            "after a documented investigation",
            file=sys.stderr,
        )
        raise SystemExit(2)
    if slow_replay_justification and not allowed_slow_replay_statute_ids:
        print(
            "ERROR: --slow-replay-justification requires at least one exact "
            "--allow-slow-replay STATUTE_ID",
            file=sys.stderr,
        )
        raise SystemExit(2)
    non_gated_request = (
        bool(show_label)
        or history_only
        or regressions_only
        or bool(compare)
        or bool(getattr(args, "corpus_stats", False))
        or bench_mode == "all_pit"
    )
    if allowed_slow_replay_statute_ids and non_gated_request:
        print(
            "ERROR: --allow-slow-replay is supported only for a standard "
            "Finland official_consolidation or legal_pit benchmark run",
            file=sys.stderr,
        )
        raise SystemExit(2)

    # --show LABEL: show past run's worst without re-running
    if show_label:
        if diagnose:
            # A saved run carries its expression lane in the evidence surface.
            # Prefer that persisted, typed run metadata for the diagnostic
            # projection when the caller did not select a non-default lane;
            # otherwise an SV run would silently be re-diagnosed against the FI
            # oracle.
            diagnostic_lang = lang
            persisted_lang = _load_run_language(show_label)
            if diagnostic_lang == "fi" and persisted_lang is not None:
                diagnostic_lang = persisted_lang
            _diagnose_run(
                show_label,
                top,
                filter_decade,
                lang=diagnostic_lang,
            )
        else:
            _show_run(show_label, top, by_decade=by_decade, filter_decade=filter_decade)
        return

    # --history: just show history, no run needed
    if history_only:
        history = _load_history()
        _show_history(history)
        return

    # --regressions: compare last two runs
    if regressions_only:
        history = _load_history()
        _show_regressions(history)
        return

    # --compare A B
    if compare:
        if len(compare) != 2:
            print("ERROR: --compare requires exactly two labels", file=sys.stderr)
            sys.exit(1)
        _show_compare(compare[0], compare[1], top=top)
        return

    # Run benchmark
    if corpus_path is None:
        corpus_path = (
            _default_sv_corpus_path()
            if lang == "sv"
            else _default_corpus_path()
        )
    if not os.path.exists(corpus_path):
        print(f"ERROR: corpus file not found: {corpus_path}", file=sys.stderr)
        sys.exit(1)

    corpus = _load_sv_corpus(corpus_path) if lang == "sv" else _load_corpus(corpus_path)
    if not corpus:
        print(f"ERROR: corpus file empty or unparseable: {corpus_path}", file=sys.stderr)
        sys.exit(1)

    filter_live = getattr(args, "filter_live", False)
    filter_repealed = getattr(args, "filter_repealed", False)
    filter_empty = getattr(args, "filter_empty", False)
    if filter_live or filter_repealed or filter_empty:
        corpus = _apply_corpus_filters(
            corpus,
            filter_live,
            filter_repealed,
            filter_empty,
            lang=lang,
        )
        if not corpus:
            print("ERROR: no statutes remain after filtering.", file=sys.stderr)
            sys.exit(1)

    filter_zero_amend = getattr(args, "filter_zero_amend", False)
    filter_nonzero_amend = getattr(args, "filter_nonzero_amend", False)
    if filter_zero_amend:
        corpus = _filter_by_amend_count(corpus, max_amend=0)
        if not corpus:
            print("ERROR: no 0-amendment statutes in corpus.", file=sys.stderr)
            sys.exit(1)
    elif filter_nonzero_amend:
        corpus = _filter_by_amend_count(corpus, min_amend=1)
        if not corpus:
            print("ERROR: no statutes with amendments in corpus.", file=sys.stderr)
            sys.exit(1)

    if filter_decade:
        corpus = _filter_by_decade(corpus, filter_decade)
        if not corpus:
            print(f"ERROR: no statutes in decade {filter_decade!r}.", file=sys.stderr)
            sys.exit(1)

    if getattr(args, "corpus_stats", False):
        _corpus_stats(corpus)
        return

    statute_filter = getattr(args, "statute", None)
    if statute_filter:
        corpus = [(c, sid) for c, sid in corpus if sid == statute_filter]
        if not corpus:
            print(f"ERROR: statute {statute_filter!r} not found in corpus.", file=sys.stderr)
            sys.exit(1)

    limit_n = getattr(args, "limit", None)
    if limit_n is not None:
        corpus = corpus[:limit_n]

    all_sids = [sid for _, sid in corpus]
    all_sid_set = frozenset(all_sids)
    unknown_slow_replay_allowances = tuple(
        statute_id
        for statute_id in allowed_slow_replay_statute_ids
        if statute_id not in all_sid_set
    )
    if unknown_slow_replay_allowances:
        print(
            "ERROR: --allow-slow-replay statute IDs are not present in the "
            "effective benchmark corpus: "
            + ", ".join(unknown_slow_replay_allowances),
            file=sys.stderr,
        )
        raise SystemExit(2)

    # Source/oracle preflight is only needed when running against a live API
    # (TransparentCorpusStore with network). For local farchive benches,
    # assume all data is present and skip the expensive existence checks.
    if getattr(args, "warm_oracle", False):
        print(f"Source cache preflight ({len(all_sids)} statutes)...")
        n_source_fetched = _warm_sources(all_sids)
        if n_source_fetched:
            print(f"  Source cache preflight done: {n_source_fetched} XMLs fetched from API.")
            print()

    if getattr(args, "warm_oracle", False):
        print(f"Warm-oracle pass ({len(all_sids)} statutes)...")
        n_fetched = _warm_oracle(all_sids, force=True)
        print(f"  Warm-oracle done: {n_fetched} statutes fetched from API.")
        print()

    timestamp = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M")
    if label is None:
        label = f"run_{timestamp.replace(':', '').replace('-', '')[:13]}"

    section_score_mode = getattr(args, "section_score", False)
    fast_mode = getattr(args, "fast", False)
    text_scores = not bool(getattr(args, "no_text_scores", False))
    no_save = bool(getattr(args, "no_save", False))
    oracle_stale_headline = getattr(args, "oracle_aware_headline", False)
    workers = _fi_bench_worker_count(args)

    # Pin one commencement reference date for the whole run so oracle selection
    # is reproducible: every comparability decision in this run uses the same
    # ``as_of`` even if the wall clock crosses midnight mid-run. ``--selection-as-of``
    # additionally makes saved-run comparisons reproducible across days; without
    # it, the default is a single UTC-date snapshot for the current run.
    selection_as_of = _fi_bench_selection_as_of(args)
    pin_selection_as_of(selection_as_of)

    # all_pit is a distinct code path: it scores each statute against EVERY
    # published consolidation snapshot (not a single oracle), so it bypasses the
    # standard per-statute scoring/history/save flow entirely. It is a NEW mode;
    # official_consolidation / legal_pit are untouched.
    if bench_mode == "all_pit":
        _run_all_pit_mode(
            corpus,
            workers=workers,
            anchor_touch=bool(getattr(args, "anchor_touch", False)),
            chunked=bool(getattr(args, "chunked", False)),
            chunk_size=getattr(args, "all_pit_chunk_size", None),
            run_dir=getattr(args, "all_pit_run_dir", None),
            no_resume=bool(getattr(args, "all_pit_no_resume", False)),
        )
        return

    print(
        _format_bench_run_banner(
            statute_count=len(corpus),
            label=label,
            mode=bench_mode,
            workers=workers,
            section_score_mode=section_score_mode,
            fast_mode=fast_mode,
            text_scores=text_scores,
            diagnostic_replay=diagnostic_replay,
        )
    )
    print()

    section_results: list[tuple[int, str, float, float, str, float]] | None = None
    lev_sims: dict[str, float] | None = None
    diagnostic_summaries: dict[str, str] = {}
    diagnostic_counts: dict[str, dict[str, int]] = {}
    replay_elapsed: dict[str, float] = {}
    semantic_event_rows: dict[str, tuple[BenchSemanticDiffEventRow, ...]] | None = (
        {} if not no_save else None
    )
    terminal_coverage_rows: dict[str, FiSvEffectTerminalCoverage] | None = (
        {} if not no_save and lang == "sv" else None
    )
    if section_score_mode:
        section_results = _run_benchmark_section(
            corpus,
            verbose=True,
            workers=workers,
            diagnostic_replay=diagnostic_replay,
            mode=bench_mode,
            selection_as_of=selection_as_of,
            diagnostic_summaries_out=diagnostic_summaries,
            diagnostic_counts_out=diagnostic_counts,
            replay_elapsed_out=replay_elapsed,
            semantic_event_rows_out=semantic_event_rows,
            terminal_coverage_out=terminal_coverage_rows,
            lang=lang,
        )
        # Extract standard (text) results from section_results for summary/history
        results = [
            (count, sid, text_sim, status, elapsed)
            for count, sid, text_sim, _section_sim, status, elapsed in section_results
        ]
    else:
        results, lev_sims = _run_benchmark(
            corpus,
            verbose=True,
            workers=workers,
            diagnostic_replay=diagnostic_replay,
            mode=bench_mode,
            fast=fast_mode,
            text_scores=text_scores,
            selection_as_of=selection_as_of,
            diagnostic_summaries_out=diagnostic_summaries,
            diagnostic_counts_out=diagnostic_counts,
            replay_elapsed_out=replay_elapsed,
            semantic_event_rows_out=semantic_event_rows,
            terminal_coverage_out=terminal_coverage_rows,
            lang=lang,
        )

    runtime_decision = _replay_runtime_budget_decision(
        results,
        replay_elapsed=replay_elapsed,
        allowed_slow_statute_ids=allowed_slow_replay_statute_ids,
    )
    runtime_violations = list(runtime_decision.violations)
    performance_gate_status = runtime_decision.gate_status

    if diagnostic_counts:
        print_bench_diagnostic_tier_rollup(merge_diagnostic_counter_dicts(list(diagnostic_counts.values())))

    flat = [(sid, sim, st) for _, sid, sim, st, _ in results]
    stats = _compute_stats(flat)

    oracle_adjusted_summary = None
    if oracle_stale_headline:
        oracle_adjusted_summary = _oracle_stale_adjusted_stats(
            results,
            workers=workers,
            mode=bench_mode,
            diagnostic_counts=diagnostic_counts,
        )

    verified = _load_verified_statutes()
    _show_summary(results, label, oracle_stale_adjusted=oracle_adjusted_summary, verified=verified or None, lev_sims=lev_sims)
    if _fi_bench_unified_enabled():
        # Opt-in shared cross-jurisdiction summary (LAWVM_BENCH_UNIFIED). Reuses
        # the per-statute numbers already computed above; default output above is
        # unchanged. When section scoring ran, fold in the structural axis so the
        # FI worst-of headline binds on the worse of section/text divergence.
        section_sims: dict[str, float] | None = None
        if section_score_mode and section_results is not None:
            section_sims = {
                sid: section_sim
                for _count, sid, _text_sim, section_sim, _status, _elapsed in section_results
            }
        _show_unified_summary_fi(flat, label, section_sims=section_sims)
    if by_decade:
        _show_by_decade([(sid, sim) for _, sid, sim, _, _ in results], corpus=corpus)
    _show_worst(results, top, lev_sims=lev_sims, verified=verified or None)

    # Section-level summary
    if section_score_mode and section_results is not None:
        sec_sims = [
            section_sim for _, _sid, _text_sim, section_sim, _status, _elapsed in section_results if section_sim >= 0
        ]
        txt_sims = [text_sim for _, _sid, text_sim, _section_sim, _status, _elapsed in section_results if text_sim >= 0]
        if sec_sims and txt_sims:
            mean_sec = sum(sec_sims) / len(sec_sims)
            mean_txt = sum(txt_sims) / len(txt_sims)
            delta_pp = (mean_sec - mean_txt) * 100
            print()
            print(f"Section-level accuracy: {mean_sec * 100:.2f}%  (mean per-section similarity)")
            print(f"Full-text accuracy:     {mean_txt * 100:.2f}%  (standard Levenshtein)")
            print(f"Delta:                  {delta_pp:+.2f}pp")

    # Show lev_sims aggregate for non-section-score mode
    if lev_sims:
        valid_lev = [v for v in lev_sims.values() if v >= 0]
        if valid_lev:
            mean_lev = sum(valid_lev) / len(valid_lev)
            mean_struct = stats["mean"]
            print()
            print(f"Structural accuracy: {mean_struct * 100:.2f}%  (section-level structural diff, primary)")
            print(f"Levenshtein:         {mean_lev * 100:.2f}%  (full-text, secondary — tree-structure sanity)")

    if no_save:
        print("\nRun not saved (--no-save)")
    else:
        run_path = _save_run(
            results,
            label,
            timestamp,
            section_results=section_results,
            lev_sims=lev_sims,
            diagnostic_summaries=diagnostic_summaries,
            replay_elapsed=replay_elapsed,
        )
        dispositions = _finland_bench_run_dispositions(
            results,
            lev_sims=lev_sims,
            replay_elapsed=replay_elapsed,
            diagnostic_counts=diagnostic_counts,
        )
        manifest_path = _write_bench_run_manifest(
            run_path=run_path,
            label=label,
            timestamp=timestamp,
            mode=bench_mode,
            lang=lang,
            corpus_path=corpus_path,
            selection_as_of=selection_as_of.isoformat(),
            source_archive_path=str(resolve_farchive_path("finlex.farchive")[0]),
            lock_path="uv.lock",
            dispositions=dispositions,
            repository_root=_runner_repository_root(),
        )
        semantic_events_sidecar_path, semantic_event_row_count = (
            _save_bench_semantic_events_sidecar(
                run_path=run_path,
                event_rows=semantic_event_rows or {},
            )
        )
        terminal_coverage_sidecar_path, terminal_coverage_row_count = (
            _save_bench_terminal_coverage_sidecar(
                run_path=run_path,
                coverage_by_statute=terminal_coverage_rows or {},
            )
        )
        semantic_event_tally = _fi_sv_semantic_event_tally(
            language=lang,
            event_rows=semantic_event_rows or {},
        )
        semantic_event_weighted_count = int(
            semantic_event_tally.get("weighted_event_count", 0)
            if semantic_event_tally is not None
            else 0
        )
        terminal_stratum_tally = _fi_sv_terminal_stratum_tally(
            language=lang,
            coverage_by_statute=terminal_coverage_rows or {},
        )
        if runtime_decision.gate_status == "pass":
            _append_history(timestamp, label, stats)
        evidence_report_path = _write_bench_evidence_surface(
            run_path=run_path,
            label=label,
            timestamp=timestamp,
            mode=bench_mode,
            lang=lang,
            corpus_path=corpus_path,
            stats=stats,
            results=results,
            workers=workers,
            section_score=section_score_mode,
            fast_mode=fast_mode,
            diagnostic_replay=diagnostic_replay,
            lev_sims=lev_sims,
            diagnostic_summaries=diagnostic_summaries,
            oracle_stale_adjusted=oracle_adjusted_summary,
            selection_as_of=selection_as_of.isoformat(),
            replay_elapsed=replay_elapsed,
            performance_gate_status=performance_gate_status,
            performance_violations=runtime_violations,
            performance_override_statute_ids=tuple(
                violation.statute_id
                for violation in runtime_decision.overridden_violations
            ),
            performance_override_justification=slow_replay_justification,
            manifest_path=manifest_path,
            dispositions=dispositions,
            semantic_event_sidecar_path=semantic_events_sidecar_path,
            semantic_event_row_count=semantic_event_row_count,
            semantic_event_weighted_count=semantic_event_weighted_count,
            semantic_event_tally=semantic_event_tally,
            terminal_coverage_sidecar_path=terminal_coverage_sidecar_path,
            terminal_coverage_row_count=terminal_coverage_row_count,
            terminal_stratum_tally=terminal_stratum_tally,
        )

        diagnostics_sidecar_path = _save_bench_diagnostic_sidecar(
            run_path=run_path,
            label=label,
            results=results,
            diagnostic_counts=diagnostic_counts,
        )

        print(f"\nRun saved: {run_path}")
        print(f"History  : {_history_path()}")
        print(f"Evidence : {evidence_report_path}")
        print(f"Manifest : {manifest_path}")
        if diagnostics_sidecar_path is not None:
            print(f"Diagnostics: {diagnostics_sidecar_path}")
        if semantic_events_sidecar_path is not None:
            print(f"Semantic events: {semantic_events_sidecar_path}")
        if terminal_coverage_sidecar_path is not None:
            print(f"Terminal coverage: {terminal_coverage_sidecar_path}")

    # Show errors last — the most visible position for tail output
    _show_errors(results)

    # A benchmark that silently tolerates a slow replay turns a performance
    # regression into a scheduling problem. Keep the default hard; the only
    # escape hatch is an explicitly investigated, per-run override, which is
    # not a persisted exception ledger or a source of replay authority.
    _enforce_replay_runtime_budget(
        runtime_decision,
        slow_replay_justification=slow_replay_justification,
    )

    # Optional HTML oracle freshness check
    if getattr(args, "html_summary", False):
        sids_and_scores = [(sid, sim) for _, sid, sim, _, _ in results]
        _html_label_summary(sids_and_scores, lang=lang)


def register_cli(sub: Any, _j_parent: Any) -> None:
    """Register the 'bench' subcommand onto an argparse subparsers object."""
    _P = [_j_parent]
    bench_p = sub.add_parser(
        "bench",
        parents=_P,
        help="corpus benchmark with history",
        description=(
            "Run full corpus benchmark and record results. Tracks score trajectory over time and detects regressions."
        ),
    )
    bench_p.add_argument(
        "--label",
        metavar="LABEL",
        help="tag for this run, e.g. v22 (default: auto-generated timestamp)",
    )
    bench_p.add_argument(
        "--mode",
        default="official_consolidation",
        type=replay_mode_argument,
        choices=["official_consolidation", "legal_pit", "all_pit"],
        help=(
            "replay mode: official_consolidation (default) compares against the Finlex consolidated XML; "
            "legal_pit applies date-cutoff PIT materialization (excludes future-dated amendments "
            "and corrigendum patches, giving a cleaner accuracy signal against the legal record); "
            "all_pit (aux target) scores legal_pit replay@as-of against EVERY published consolidation "
            "snapshot's own-version oracle and reports the hidden-mid-life-divergence population "
            "(statutes whose worst mid-life score is below their latest)"
        ),
    )
    bench_p.add_argument(
        "--anchor-touch",
        dest="anchor_touch",
        action="store_true",
        help=(
            "(--mode all_pit only) additionally run the frozen-anchor "
            "touch-relation attribution engine (#183). Appended after the "
            "standard summary; does not change it."
        ),
    )
    bench_p.add_argument(
        "--chunked",
        dest="chunked",
        action="store_true",
        help=(
            "(--mode all_pit only) use the chunked/resumable all_pit driver "
            "(#187): bounded chunks + fresh bounded worker pool per chunk + "
            "per-chunk journal, so the full corpus sweeps without the "
            "OOM/contention deadlock and interrupted runs resume. Aggregate is "
            "identical to the single-shot path over the same corpus."
        ),
    )
    bench_p.add_argument(
        "--all-pit-chunk-size",
        dest="all_pit_chunk_size",
        type=int,
        default=None,
        metavar="N",
        help="(--mode all_pit --chunked) statutes per chunk (default: 64)",
    )
    bench_p.add_argument(
        "--all-pit-run-dir",
        dest="all_pit_run_dir",
        metavar="DIR",
        default=None,
        help=(
            "(--mode all_pit --chunked) run/journal directory "
            "(default: data/all_pit_runs/current)"
        ),
    )
    bench_p.add_argument(
        "--all-pit-no-resume",
        dest="all_pit_no_resume",
        action="store_true",
        help=(
            "(--mode all_pit --chunked) ignore + clear any existing journal and "
            "recompute every chunk from scratch"
        ),
    )
    bench_p.add_argument(
        "--corpus",
        metavar="CSV_PATH",
        help="path to corpus CSV (default: data/finland/bench_corpus.csv; fallback: .tmp/batch_test_list.csv)",
    )
    bench_p.add_argument(
        "--top",
        type=int,
        default=20,
        help="number of worst statutes to report (default: 20)",
    )
    bench_p.add_argument(
        "--history",
        action="store_true",
        help="show score trajectory from benchmark_history.csv",
    )
    bench_p.add_argument(
        "--regressions",
        action="store_true",
        help="show statutes that regressed vs previous run",
    )
    bench_p.add_argument(
        "--compare",
        nargs=2,
        metavar=("LABEL_A", "LABEL_B"),
        help="compare two labeled runs",
    )
    bench_p.add_argument(
        "--show",
        metavar="LABEL",
        help="show worst performers from a past labeled run (no re-run needed)",
    )
    bench_p.add_argument(
        "--filter-live",
        dest="filter_live",
        action="store_true",
        help="skip statutes whose consolidated oracle is contentAbsent (repealed/expired)",
    )
    bench_p.add_argument(
        "--filter-repealed",
        dest="filter_repealed",
        action="store_true",
        help="skip statutes where ≥50%% of oracle sections are kumottu (L:lla/A:lla) "
        "(individually-repealed statutes whose oracle is just repeal annotations)",
    )
    bench_p.add_argument(
        "--filter-empty",
        dest="filter_empty",
        action="store_true",
        help="skip statutes where oracle appears silently-emptied: ≤3 sections, "
        "0 kumottu annotations, <2000 bytes of body text",
    )
    bench_p.add_argument(
        "--parallel",
        type=int,
        default=None,
        metavar="N",
        help=(
            "parallel workers (FI default: min(16, cpu_count); UK/EE use "
            "jurisdiction-specific defaults); per-worker peak RSS ~860 MB after source-root "
            "eviction — heavy lanes still serialize via memory guard)"
        ),
    )
    bench_p.add_argument(
        "--by-decade",
        dest="by_decade",
        action="store_true",
        help="show score breakdown grouped by enactment decade (use with --show or live run)",
    )
    bench_p.add_argument(
        "--filter-decade",
        dest="filter_decade",
        metavar="DECADE",
        help="restrict corpus to statutes from DECADE (e.g. '1980s', '1990s')",
    )
    bench_p.add_argument(
        "--filter-zero-amend",
        dest="filter_zero_amend",
        action="store_true",
        help="keep only statutes with 0 amendments (isolates XML format failures from PEG failures)",
    )
    bench_p.add_argument(
        "--filter-nonzero-amend",
        dest="filter_nonzero_amend",
        action="store_true",
        help="keep only statutes with ≥1 amendment (focus on PEG/grafter accuracy)",
    )
    bench_p.add_argument(
        "--corpus-stats",
        dest="corpus_stats",
        action="store_true",
        help="print corpus statistics by decade (N statutes, amendment distribution) without running the benchmark",
    )
    bench_p.add_argument(
        "--source-closure-stats",
        dest="source_closure_stats",
        action="store_true",
        help=(
            "[-j uk --corpus-stats] also inspect replay-required affecting-act "
            "XML closure from the archive; slower than header-only corpus stats"
        ),
    )
    bench_p.add_argument(
        "--diagnose",
        action="store_true",
        help="with --show: classify failure modes for worst performers "
        "(KUMOTTU_ORACLE / UNCOVERED_INSERT / EXTRA_REPLAY / CONTENT_DRIFT / EMPTY_ORACLE)",
    )
    bench_p.add_argument(
        "--diagnostic-replay",
        action="store_true",
        help="use full replay materialization and replay notices instead of the default fast bench replay",
    )
    bench_p.add_argument(
        "--db",
        metavar="PATH",
        help="[-j ee/-j uk] Farchive DB path",
    )
    bench_p.add_argument(
        "--include-decrees",
        action="store_true",
        default=True,
        dest="include_decrees",
        help="[-j ee] include decree groups in addition to laws (default)",
    )
    bench_p.add_argument(
        "--laws-only",
        action="store_false",
        dest="include_decrees",
        help="[-j ee] restrict Estonia corpus loading to law schemas",
    )
    bench_p.add_argument(
        "--ee-corpus",
        metavar="CSV_PATH",
        dest="ee_corpus",
        help="[-j ee] path to corpus CSV (default: data/estonia/current_replayable_corpus.csv)",
    )
    bench_p.add_argument(
        "--reindex",
        action="store_true",
        help="[-j ee] force live re-index of the RT archive instead of reading corpus CSV",
    )
    bench_p.add_argument(
        "--statute",
        metavar="ID",
        help="run bench for a single statute ID (FI/EE/UK)",
    )
    bench_p.add_argument(
        "--types",
        nargs="+",
        metavar="TYPE",
        help="[-j uk] act types to include (default: ukpga asp asc nia)",
    )
    bench_p.add_argument(
        "--corpus-csv",
        action="store_true",
        dest="corpus_csv",
        help="[-j uk] build/refresh data/uk/bench_corpus.csv from archive and exit",
    )
    bench_p.add_argument(
        "--curate-corpus",
        metavar="CSV_PATH",
        help="[-j uk] write a source-complete curated corpus CSV and exit",
    )
    bench_p.add_argument(
        "--curate-preset",
        choices=[
            "canary",
            "tight",
            "stress",
            "modern-canary",
            "modern-tight",
            "hard-canary",
            "hard-tight",
            "hard-stress",
        ],
        help=(
            "[-j uk] curated corpus preset: canary=40, tight=200, stress=400, "
            "modern-canary=40, modern-tight=200, hard-canary=40, hard-tight=200, "
            "hard-stress=400. Hard presets require source-complete effectful rows "
            "and prefer heavier replay rows within each stratum. "
            "If --curate-corpus is omitted, writes the standard data/uk preset CSV"
        ),
    )
    bench_p.add_argument(
        "--curate-size",
        type=int,
        default=None,
        metavar="N",
        help="[-j uk --curate-corpus] maximum curated rows to write (default: preset size or 200)",
    )
    bench_p.add_argument(
        "--curate-require-source-closure",
        dest="curate_require_source_closure",
        action="store_true",
        help=(
            "[-j uk --curate-corpus] only curate rows whose replay-required "
            "affecting-act XML closure is full, or not required"
        ),
    )
    bench_p.add_argument(
        "--limit",
        type=int,
        metavar="N",
        help="[-j uk] process only first N statutes (for quick smoke tests)",
    )
    bench_p.add_argument(
        "--no-save",
        action="store_true",
        dest="no_save",
        help="print a bench report without writing run CSV/history artifacts",
    )
    bench_p.add_argument(
        "--allow-slow-replay",
        action="append",
        default=[],
        dest="allow_slow_replay",
        metavar="STATUTE_ID",
        help=(
            "allow one exact statute to exceed the hard 10s replay-row gate "
            "after a serious investigation; repeat per statute, requires "
            "--slow-replay-justification, and is not a persisted exception ledger"
        ),
    )
    bench_p.add_argument(
        "--slow-replay-justification",
        default="",
        metavar="TEXT",
        help="reason recorded in the passive evidence report when overriding the 10s replay gate",
    )
    bench_p.add_argument(
        "--summary-only",
        action="store_true",
        dest="summary_only",
        help="[-j uk] print bounded headline metrics instead of the full detailed report",
    )
    bench_p.add_argument(
        "--replay",
        action="store_true",
        help="[-j uk] also run amendment replay and report replayed vs enacted EID scores",
    )
    bench_p.add_argument(
        "--replay-adjudication-samples",
        nargs="+",
        metavar="KIND",
        help="[-j uk --replay] print bounded sample rows for selected replay adjudication kinds",
    )
    bench_p.add_argument(
        "--replay-adjudication-sample-limit",
        type=int,
        default=5,
        metavar="N",
        help="[-j uk --replay] samples per selected replay adjudication kind (default: 5)",
    )
    bench_p.add_argument(
        "--diagnostic-sample-lane",
        metavar="LANE",
        help=(
            "[-j uk --show] stream sample rows from a bench diagnostics sidecar "
            "for one lane, e.g. source_acquisition or lowering"
        ),
    )
    bench_p.add_argument(
        "--diagnostic-sample-rule",
        metavar="RULE_ID",
        help="[-j uk --show --diagnostic-sample-lane] restrict samples to one rule_id",
    )
    bench_p.add_argument(
        "--diagnostic-sample-pattern",
        metavar="PATTERN",
        help=(
            "[-j uk --show --diagnostic-sample-lane] restrict samples to one "
            "extracted source-preview pattern"
        ),
    )
    bench_p.add_argument(
        "--diagnostic-sample-blocking",
        action="store_true",
        help="[-j uk --show --diagnostic-sample-lane] only sample blocking diagnostics",
    )
    bench_p.add_argument(
        "--diagnostic-sample-limit",
        type=int,
        default=5,
        metavar="N",
        help="[-j uk --show --diagnostic-sample-lane] maximum sidecar samples to print (default: 5)",
    )
    bench_p.add_argument(
        "--diagnostic-pattern-summary",
        action="store_true",
        help=(
            "[-j uk --show --diagnostic-sample-lane] group matched diagnostics "
            "by extracted source-preview pattern"
        ),
    )
    add_uk_replay_regime_arguments(bench_p, help_prefix="[-j uk --replay]")
    bench_p.add_argument(
        "--no-commencement",
        action="store_true",
        dest="no_commencement",
        help="[-j uk] disable commencement filtering (on by default; use to compare raw EID scores)",
    )
    bench_p.add_argument(
        "--phase-timings",
        action="store_true",
        dest="phase_timings",
        help="[-j uk] print measured per-row phase timings for replay performance triage",
    )
    bench_p.add_argument(
        "--no-text-scores",
        action="store_true",
        dest="no_text_scores",
        help="skip diagnostic Levenshtein text similarity scoring for faster corpus sweeps",
    )
    bench_p.add_argument(
        "--selection-as-of",
        dest="selection_as_of",
        metavar="YYYY-MM-DD",
        help=(
            "[-j fi] pin the oracle-selection comparability horizon for reproducible "
            "saved-run comparisons (default: current UTC date)"
        ),
    )
    bench_p.add_argument(
        "--worker-max-tasks",
        type=int,
        default=None,
        metavar="N",
        help=(
            "[-j uk] recycle each parallel worker after N statutes to cap long-run "
            "worker RSS growth; slower, but useful for full-corpus replay sweeps"
        ),
    )
    bench_p.add_argument(
        "--min-year",
        type=int,
        metavar="YEAR",
        help="[-j uk] only include statutes from this year onward",
    )
    bench_p.add_argument(
        "--max-year",
        type=int,
        metavar="YEAR",
        help="[-j uk] only include statutes up to this year",
    )
    bench_p.add_argument(
        "--html-summary",
        dest="html_summary",
        action="store_true",
        help="after the bench run, compare corpus oracle section counts against the "
        "HTML oracle cache (from farchive) to quantify stale-oracle "
        "impact on bench scores",
    )
    bench_p.add_argument(
        "--oracle-aware-headline",
        dest="oracle_aware_headline",
        action="store_true",
        help="add an oracle-stale-aware headline mean that excludes statutes "
        "classified as ORACLE_STALE by oracle-check; raw scores remain unchanged",
    )
    bench_p.add_argument(
        "--section-score",
        dest="section_score",
        action="store_true",
        help="compute per-section Levenshtein similarity in addition to full-text "
        "score; reports mean section accuracy vs full-text accuracy and adds "
        "section_similarity column to the run CSV",
    )
    bench_p.add_argument(
        "--warm-oracle",
        dest="warm_oracle",
        action="store_true",
        help="before running, pre-fetch API PITs for statutes that lack a versioned "
        "oracle (fin@YYYYNNNN) in the corpus store; requires data/finlex.farchive; "
        "rate-limited at ~1 req/sec",
    )
