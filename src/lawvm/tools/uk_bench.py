"""lawvm bench -j uk — UK legislation replay/oracle benchmark.

Scores each statute by comparing enacted, replayed, and optionally commenced
EID sets against the consolidated-current oracle XML. The benchmark is an
evidence surface: source status, replay regime, rejection counts, adjudications,
and bounded score witnesses are part of the result.

Scoring formula: |enacted_eids ∩ oracle_eids| / max(|enacted|, |oracle|)
(Jaccard-style, also used for replay and commencement score lanes).

Usage (from LawVM/):
    lawvm bench -j uk --label v1
    lawvm bench -j uk --label v2 --types ukpga asp
    lawvm bench -j uk --corpus data/uk/bench_corpus_smoke.csv --replay --no-save
    lawvm bench -j uk --manifest jurisdictions/uk/manifests/corpus_representative.json --replay --source-first-candidate --no-save
    lawvm bench -j uk --label uk_full --replay --worker-max-tasks 50
    lawvm bench -j uk --statute ukpga/2000/1 --no-save
    lawvm bench -j uk --limit 1 --parallel 1 --no-save
    lawvm bench -j uk --show v1
    lawvm bench -j uk --compare v1 v2
    lawvm bench -j uk --history
    lawvm bench -j uk --corpus-csv   # build/refresh data/uk/bench_corpus.csv
"""

import csv
import json
import hashlib
import inspect
import os
import re
import sys
import time
from collections import Counter
from dataclasses import dataclass, field, replace
from functools import lru_cache
from pathlib import Path
from typing import (
    TYPE_CHECKING,
    Any,
    NamedTuple,
    TypedDict,
    cast,
)
from collections.abc import Callable, Generator, Iterable, Mapping, Sequence
from lawvm.core.regex_safety import compile_classifier_regex

if TYPE_CHECKING:
    from lawvm.core.bench_contract import BenchUnitResult
    from lawvm.core.ir import IRStatute
    from lawvm.uk_legislation.effects import UKEffectFeedCapture, UKEffectRecord

import Levenshtein

from lawvm.contracts import to_wire_jsonable
from lawvm.core.compile_records import CompileRecord, is_blocking_compile_record
from lawvm.core.diagnostic_records import diagnostic_detail
from lawvm.core.evidence_surface_report import EvidenceSurfaceReport
from lawvm.core.ir import IRNode, LegalAddress
from lawvm.core.ir_helpers import is_zombie
from lawvm.substrate.hashes import is_sha256_identifier
from lawvm.replay_adjudication import CompileAdjudication
from farchive import Farchive
from lawvm.uk_legislation.canonicalize import canonicalize_compare_eid
from lawvm.uk_legislation.uk_grafter import (
    extract_eid_map_bytes,
    parse_uk_statute_ir_bytes,
)
from lawvm.uk_legislation.source_adjudication import (
    classify_uk_bench_comparison,
    classify_uk_commencement_current_projection,
    classify_uk_current_projection_eid_shape,
    classify_uk_replay_adjudication_bucket,
    classify_uk_replay_residual,
    is_core_uk_comparison,
    normalize_uk_replay_compare_eids,
    uk_prospective_only_presence_ambiguous_eids,
)
from lawvm.uk_legislation.oracle_suspect_claim import (
    claim_from_dict as _oracle_suspect_claim_from_dict,
    validated_oracle_suspect_eids as _validated_oracle_suspect_eids,
    ORACLE_SUSPECT_CLAIM_KIND as _ORACLE_SUSPECT_CLAIM_KIND,
    ORACLE_SUSPECT_CLAIM_STORE_RESIDUAL_RULE_ID as _ORACLE_SUSPECT_CLAIM_STORE_RESIDUAL_RULE_ID,
    legacy_oracle_suspect_profile_diagnostic as _legacy_oracle_suspect_profile_diagnostic,
    OracleSuspectClaim as _OracleSuspectClaim,
)
from lawvm.core.semantic_types import StructuralAction as _StructuralAction
from lawvm.uk_legislation.source_state import (
    is_uk_affecting_act_xml_source_observation,
    uk_source_parse_observations_from_ir,
    uk_source_xml_parse_rejection,
    uk_source_state_wire_tuple as _source_state,
)
from lawvm.uk_legislation.target_anchors import _fallback_target_eid
from lawvm.tools.uk_replay_regime import UKReplayRegime, normalize_uk_replay_regime

_REPO_ROOT = Path(__file__).resolve().parents[3]  # LawVM/
_DEFAULT_DB = _REPO_ROOT / "data" / "uk_legislation.farchive"
_ORACLE_SUSPECT_CLAIMS_DIR = _REPO_ROOT / "data" / "uk" / "oracle_suspect_claims"
_BENCH_DIR = _REPO_ROOT / "data" / "uk_bench_runs"
_HISTORY_CSV = _REPO_ROOT / "data" / "uk_benchmark_history.csv"
_CORPUS_CSV = _REPO_ROOT / "data" / "uk" / "bench_corpus.csv"
_TEXT_RATIO_CACHE_MAX_CHARS = 4096
_TEXT_RATIO_LOCAL_CACHE_MAX_PAIRS = 8192
_CURATE_PRESET_SIZES = {
    "canary": 40,
    "tight": 200,
    "stress": 400,
    "modern-canary": 40,
    "modern-tight": 200,
    "hard-canary": 40,
    "hard-tight": 200,
    "hard-stress": 400,
}
_CURATE_PRESET_FILENAMES = {
    "canary": "bench_corpus_smoke.csv",
    "tight": "bench_corpus_tight.csv",
    "stress": "bench_corpus_stress.csv",
    "modern-canary": "bench_corpus_modern_smoke.csv",
    "modern-tight": "bench_corpus_modern_tight.csv",
    "hard-canary": "bench_corpus_hard_smoke.csv",
    "hard-tight": "bench_corpus_hard_tight.csv",
    "hard-stress": "bench_corpus_hard_stress.csv",
}
_CURATE_PRESET_MIN_YEARS = {
    "modern-canary": 1990,
    "modern-tight": 1990,
}
_CURATE_HARD_PRESETS = frozenset({"hard-canary", "hard-tight", "hard-stress"})

def _oracle_suspect_claim_path(statute_id: str) -> Path:
    """Path to the authored oracle_suspect (D3) claim file for a statute."""
    stem = str(statute_id or "").replace("/", "__")
    return _ORACLE_SUSPECT_CLAIMS_DIR / f"{stem}.json"


def _oracle_suspect_claim_store_residual(
    *,
    statute_id: str,
    source_path: Path,
    reason_code: str,
    reason: str,
    raw_preview: object,
    row_index: int | None = None,
    exception: BaseException | None = None,
) -> dict[str, Any]:
    """Project one malformed compare-only claim-store unit as evidence.

    Oracle-suspect claims never authorize replay, but their persistence lane is
    still an input boundary.  Keep malformed roots/rows visible in the bench
    diagnostic sidecar instead of treating them as an empty claim set.
    """
    detail: dict[str, Any] = {
        "statute_id": statute_id,
        "source_path": str(source_path),
        "reason_code": reason_code,
        "raw_preview": repr(raw_preview)[:400],
    }
    if row_index is not None:
        detail["row_index"] = row_index
    if exception is not None:
        detail["exception_type"] = type(exception).__name__
        detail["exception_message"] = str(exception)[:300]
    return diagnostic_detail(
        rule_id=_ORACLE_SUSPECT_CLAIM_STORE_RESIDUAL_RULE_ID,
        family="oracle_suspect_claim_store",
        phase="benchmark_compare",
        reason=reason,
        blocking=False,
        **detail,
    )


def _resolve_oracle_suspect_eids(
    statute_id: str,
    ops: Sequence[Any],
    effects: Sequence[Any],
    oracle_eids: Iterable[str],
    validations_out: list[dict[str, Any]] | None = None,
) -> set[str]:
    """Load + validate authored oracle_suspect (D3) claims for *statute_id*.

    Returns the union of validated suspect eIds (compare form). Absent an
    authored file the set is empty and the caller's compare set is byte-unchanged
    (the presence drop is a no-op). Each claim is bound to reality by
    ``validate_oracle_suspect_claim``: a compiled REPEAL op must target the eId,
    the bound feed effect must be an APPLIED repeal, and the oracle must retain
    the eId live — the publisher self-contradiction. No inference, no forced
    replay.
    """
    path = _oracle_suspect_claim_path(statute_id)
    if not path.exists():
        return set()
    try:
        raw_text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        if validations_out is not None:
            validations_out.append(
                _oracle_suspect_claim_store_residual(
                    statute_id=statute_id,
                    source_path=path,
                    reason_code="uk_oracle_suspect_claim_store_read_error",
                    reason=(
                        "oracle_suspect claim store could not be read; no claim "
                        "was admitted to the comparison surface"
                    ),
                    raw_preview="",
                    exception=exc,
                )
            )
        return set()
    try:
        payload = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        if validations_out is not None:
            validations_out.append(
                _oracle_suspect_claim_store_residual(
                    statute_id=statute_id,
                    source_path=path,
                    reason_code="uk_oracle_suspect_claim_store_json_decode",
                    reason=(
                        "oracle_suspect claim store is not valid JSON; no claim "
                        "was admitted to the comparison surface"
                    ),
                    raw_preview=raw_text,
                    exception=exc,
                )
            )
        return set()
    if not isinstance(payload, dict):
        if validations_out is not None:
            validations_out.append(
                _oracle_suspect_claim_store_residual(
                    statute_id=statute_id,
                    source_path=path,
                    reason_code="uk_oracle_suspect_claim_store_root_not_object",
                    reason=(
                        "oracle_suspect claim store root is not an object; no "
                        "claim was admitted to the comparison surface"
                    ),
                    raw_preview=payload,
                )
            )
        return set()
    if "claims" not in payload:
        if validations_out is not None:
            validations_out.append(
                _oracle_suspect_claim_store_residual(
                    statute_id=statute_id,
                    source_path=path,
                    reason_code="uk_oracle_suspect_claim_store_claims_field_missing",
                    reason=(
                        "oracle_suspect claim store has no claims field; no claim "
                        "was admitted to the comparison surface"
                    ),
                    raw_preview=payload,
                )
            )
        return set()
    rows = payload["claims"]
    if not isinstance(rows, list):
        if validations_out is not None:
            validations_out.append(
                _oracle_suspect_claim_store_residual(
                    statute_id=statute_id,
                    source_path=path,
                    reason_code="uk_oracle_suspect_claim_store_claims_field_not_list",
                    reason=(
                        "oracle_suspect claim store claims field is not a list; "
                        "no claim was admitted to the comparison surface"
                    ),
                    raw_preview=rows,
                )
            )
        return set()
    claims: list[_OracleSuspectClaim] = []
    for row_index, row in enumerate(rows):
        if not isinstance(row, dict):
            if validations_out is not None:
                validations_out.append(
                    _oracle_suspect_claim_store_residual(
                        statute_id=statute_id,
                        source_path=path,
                        reason_code="uk_oracle_suspect_claim_store_row_not_object",
                        reason=(
                            "oracle_suspect claim row is not an object; the row "
                            "was retained as a residual and not admitted"
                        ),
                        raw_preview=row,
                        row_index=row_index,
                    )
                )
            continue
        row_mapping = cast(dict[str, object], row)
        if str(row_mapping.get("claim_kind") or "") != _ORACLE_SUSPECT_CLAIM_KIND:
            if validations_out is not None:
                validations_out.append(
                    _oracle_suspect_claim_store_residual(
                        statute_id=statute_id,
                        source_path=path,
                        reason_code="uk_oracle_suspect_claim_store_unknown_claim_kind",
                        reason=(
                            "oracle_suspect claim store row names an unknown or "
                            "different claim kind; the row was not admitted"
                        ),
                        raw_preview=row,
                        row_index=row_index,
                    )
                )
            continue
        try:
            claim = _oracle_suspect_claim_from_dict(row_mapping)
            claims.append(claim)
            if validations_out is not None:
                # Keep the old profile usable only for its comparison-only
                # presence projection, while recording the explicit refusal
                # to treat a bare-EID row as an exact proof claim.
                validations_out.append(
                    _legacy_oracle_suspect_profile_diagnostic(claim)
                )
        except (KeyError, TypeError, ValueError) as exc:
            if validations_out is not None:
                validations_out.append(
                    _oracle_suspect_claim_store_residual(
                        statute_id=statute_id,
                        source_path=path,
                        reason_code="uk_oracle_suspect_claim_store_deserialization_error",
                        reason=(
                            "oracle_suspect claim row failed typed deserialization; "
                            "the row was retained as a residual and not admitted"
                        ),
                        raw_preview=row,
                        row_index=row_index,
                        exception=exc,
                    )
                )
    if not claims:
        return set()
    repeal_op_target_eids = {
        _fallback_target_eid(op.target)
        for op in ops
        if getattr(op, "action", None) is _StructuralAction.REPEAL
    }
    applied_repeal_effect_ids = {
        str(getattr(effect, "effect_id", "") or "")
        for effect in effects
        if getattr(effect, "applied", False)
        and str(getattr(effect, "effect_type", "") or "").strip().lower().startswith(
            "repealed"
        )
    }
    return _validated_oracle_suspect_eids(
        claims,
        statute_id=statute_id,
        repeal_op_target_eids=repeal_op_target_eids,
        repeal_effect_ids_applied=applied_repeal_effect_ids,
        oracle_eids=oracle_eids,
        validations_out=validations_out,
    )
_CORPUS_FIELDNAMES = [
    "statute_id",
    "type",
    "year",
    "source_locator_form",
    "metadata_statute_id",
    "has_enacted",
    "has_consolidated",
    "n_effects",
    "n_effect_feed_pages",
    "enacted_url",
    "current_url",
    "enacted_source_status",
    "oracle_source_status",
    "enacted_source_size",
    "oracle_source_size",
    "enacted_source_sha256",
    "oracle_source_sha256",
]


class _UKBenchReplayRegimeResultFields(TypedDict):
    uk_source_purity_lane: str
    uk_source_semantics_clean: bool
    uk_source_first_candidate: bool
    uk_source_first_candidate_reasons: tuple[str, ...]

_PHASE_TIMING_KEYS = (
    "effect_counts",
    "source_load",
    "parse_enacted",
    "parse_oracle",
    "collect_enacted_eids",
    "score_enacted_eids",
    "text_score_enacted",
    "compile_ops",
    "compile_load_effects",
    "compile_filter_order_effects",
    "compile_source_select",
    "compile_source_required_check",
    "compile_source_context",
    "compile_source_extract_current",
    "compile_source_select_enacted",
    "compile_lower_effect",
    "compile_lower_prepare",
    "compile_lower_special",
    "compile_lower_target_prelude",
    "compile_lower_target_setup",
    "compile_lower_targets",
    "compile_lower_tail",
    "compile_source_pathology",
    "compile_filter_effect",
    "compile_final_order",
    "replay",
    "replay_prepare",
    "replay_executor_init",
    "replay_apply_insert",
    "replay_apply_repeal",
    "replay_apply_replace",
    "replay_apply_text_replace",
    "replay_apply_text_repeal",
    "replay_apply_renumber",
    "replay_apply_unknown",
    "replay_fold_text_duplication",
    "replay_to_ir",
    "oracle_align",
    "collect_replay_eids",
    "score_replay_eids",
    "replay_residuals",
    "text_score_replay",
    "replay_exception",
    "commencement",
    "commencement_exception",
)
_PHASE_TIMING_TOTAL_HEADER = "phase_total_s"
_PHASE_TIMING_HEADERS = tuple(f"phase_{name}_s" for name in _PHASE_TIMING_KEYS)

# Module-level state for worker processes (set before spawning ProcessPoolExecutor).
_WORKER_DB_PATH: str = ""
_WORKER_DO_REPLAY: bool = False
_WORKER_REPO_ROOT: str = ""
_WORKER_DO_COMMENCEMENT: bool = False
_WORKER_ALLOW_METADATA_BACKFILL: bool = True
_WORKER_ALLOW_ORACLE_ALIGNMENT: bool = True
_WORKER_APPLICABILITY_MODE: str = "effective_date_plus_feed_applied"
_WORKER_AUTHORITY_MODE: str = "current_mixed"
_WORKER_ALLOW_METADATA_ONLY_EFFECTS: bool = True
_WORKER_SCORE_TEXT: bool = True
_WORKER_RECORD_REPLAY_SUBPHASES: bool = False
_WORKER_REQUIRE_EFFECT_ACCOUNTING: bool = False

_UK_REPLAY_HEAVY_EFFECT_THRESHOLD = 50
_UK_REPLAY_HEAVY_SOURCE_BYTES_THRESHOLD = 12 * 1024 * 1024


def _configure_uk_bench_worker(
    db_path: str,
    do_replay: bool,
    repo_root: str,
    do_commencement: bool,
    allow_metadata_backfill: bool,
    allow_oracle_alignment: bool,
    applicability_mode: str,
    authority_mode: str,
    allow_metadata_only_effects: bool,
    score_text: bool,
    record_replay_subphases: bool,
    require_effect_accounting: bool,
) -> None:
    """Configure module globals used by ProcessPool worker rows."""
    global _WORKER_DB_PATH, _WORKER_DO_REPLAY, _WORKER_REPO_ROOT, _WORKER_DO_COMMENCEMENT
    global _WORKER_ALLOW_METADATA_BACKFILL, _WORKER_ALLOW_ORACLE_ALIGNMENT
    global _WORKER_ALLOW_METADATA_ONLY_EFFECTS, _WORKER_SCORE_TEXT
    global _WORKER_RECORD_REPLAY_SUBPHASES
    global _WORKER_REQUIRE_EFFECT_ACCOUNTING
    global _WORKER_APPLICABILITY_MODE, _WORKER_AUTHORITY_MODE

    _WORKER_DB_PATH = db_path
    _WORKER_DO_REPLAY = do_replay
    _WORKER_REPO_ROOT = repo_root
    _WORKER_DO_COMMENCEMENT = do_commencement
    _WORKER_ALLOW_METADATA_BACKFILL = allow_metadata_backfill
    _WORKER_ALLOW_ORACLE_ALIGNMENT = allow_oracle_alignment
    _WORKER_APPLICABILITY_MODE = applicability_mode
    _WORKER_AUTHORITY_MODE = authority_mode
    _WORKER_ALLOW_METADATA_ONLY_EFFECTS = allow_metadata_only_effects
    _WORKER_SCORE_TEXT = score_text
    _WORKER_RECORD_REPLAY_SUBPHASES = record_replay_subphases
    _WORKER_REQUIRE_EFFECT_ACCOUNTING = require_effect_accounting


_LEG_BASE = "https://www.legislation.gov.uk"
_UK_NUMERIC_SOURCE_ID_RE = compile_classifier_regex(
    r"[a-z]+/\d{4}/\d+",
    classifier_id="tools.uk_bench.UK_NUMERIC_SOURCE_ID_RE",
    enable_prefilter=True,
)
_UK_REGNAL_SOURCE_ID_RE = compile_classifier_regex(
    r"[a-z]+/[A-Za-z][A-Za-z0-9]*/[0-9]+-[0-9]+/\d+",
    classifier_id="tools.uk_bench.UK_REGNAL_SOURCE_ID_RE",
    enable_prefilter=True,
)
_UK_METADATA_VALUE_RE = re.compile(
    rb"<(?:[A-Za-z_][\w.-]*:)?(?P<name>Year|Number)\b[^>]{0,500}?\bValue=[\"'](?P<value>[^\"']{1,40})[\"']"
)

# Primary act types to include by default
_DEFAULT_TYPES = frozenset(["ukpga", "asp", "asc", "nia"])
_SCORE_WITNESS_LIMIT = 10
_SCORE_WITNESS_SCHEMA = "uk_bench_score_witness.v1"
_SCORE_WITNESS_FORMULA = "common/max(left,right)"
_HISTORY_HEADERS = (
    "label",
    "n_total",
    "n_ok",
    "n_core_ok",
    "row_status_counts",
    "enacted_source_status_counts",
    "oracle_source_status_counts",
    "score_mode",
    "avg_score",
    "n_perfect",
    "avg_raw_score",
    "avg_replay_score",
    "avg_commencement_score",
    "n_commencement_scored",
    "n_replay_scored",
    "n_replay_errors",
    "n_commencement_errors",
    "source_parse_observations",
    "source_parse_observation_rules",
    "source_parse_rejections",
    "source_parse_rejection_rules",
    "effect_source_pathology_counts",
    "manual_compile_status_counts",
    "manual_compile_rule_counts",
    "source_acquisition_observations",
    "source_acquisition_observation_rules",
    "source_acquisition_rejections",
    "source_acquisition_rejection_rules",
    "bench_exceptions",
    "bench_exception_rules",
    "effect_feed_observations",
    "effect_feed_observation_rules",
    "effect_feed_rejections",
    "effect_feed_rejection_rules",
    "authority_observations",
    "authority_observation_rules",
    "authority_rejections",
    "authority_rejection_rules",
    "lowering_observations",
    "lowering_observation_rules",
    "lowering_rejections",
    "lowering_rejection_rules",
    "blocking_lowering_rejections",
    "blocking_lowering_rejection_rules",
    "replay_adjudications",
    "replay_adjudication_kinds",
    "replay_adjudication_buckets",
    "uk_residual_claim_tiers",
    "uk_residual_claim_kinds",
    "uk_residual_section_claims",
    "score_witness_rows",
    "replay_regimes",
    "max_process_maxrss_kb",
    "max_process_maxrss_statute_id",
    "timestamp",
)


def _uk_bench_row_int(entry: dict[str, object], key: str) -> int:
    value = entry.get(key)
    if value is None or value == "":
        return 0
    try:
        return int(str(value).strip())
    except ValueError:
        return 0


def _uk_bench_parallel_submission_cost(entry: dict[str, object]) -> tuple[int, int, int, int]:
    """Estimate row cost for parallel scheduling, without changing result order."""
    source_size = _uk_bench_row_int(entry, "enacted_source_size") + _uk_bench_row_int(
        entry,
        "oracle_source_size",
    )
    return (
        _uk_bench_row_int(entry, "n_effects"),
        _uk_bench_row_int(entry, "n_effect_feed_pages"),
        source_size,
        _uk_bench_row_int(entry, "year"),
    )


def _uk_bench_replay_heavy_reasons(entry: dict[str, object]) -> tuple[str, ...]:
    """Return memory-risk reasons for rows that should not replay concurrently."""
    reasons: list[str] = []
    effect_pages = max(
        _uk_bench_row_int(entry, "n_effects"),
        _uk_bench_row_int(entry, "n_effect_feed_pages"),
    )
    source_size = _uk_bench_row_int(entry, "enacted_source_size") + _uk_bench_row_int(
        entry,
        "oracle_source_size",
    )
    if effect_pages >= _UK_REPLAY_HEAVY_EFFECT_THRESHOLD:
        reasons.append(f"effect_pages>={_UK_REPLAY_HEAVY_EFFECT_THRESHOLD}")
    if source_size >= _UK_REPLAY_HEAVY_SOURCE_BYTES_THRESHOLD:
        reasons.append(f"source_mb>={_UK_REPLAY_HEAVY_SOURCE_BYTES_THRESHOLD // (1024 * 1024)}")
    return tuple(reasons)


def _format_uk_bench_row_start(
    *,
    index: int,
    total: int,
    entry: Mapping[str, object],
    do_replay: bool,
) -> str:
    entry_dict = dict(entry)
    statute_id = str(entry.get("statute_id") or "")
    n_pages = _uk_bench_row_int(entry_dict, "n_effect_feed_pages")
    source_bytes = _uk_bench_row_int(entry_dict, "enacted_source_size") + _uk_bench_row_int(
        entry_dict,
        "oracle_source_size",
    )
    source_mb = source_bytes / (1024 * 1024)
    replay_text = " replay" if do_replay else ""
    heavy_reasons = _uk_bench_replay_heavy_reasons(entry_dict) if do_replay else ()
    heavy_text = f" heavy={','.join(heavy_reasons)}" if heavy_reasons else ""
    return (
        f"  [start {index}/{total}] {statute_id:<30}{replay_text} "
        f"effect_pages={n_pages} source_mb={source_mb:.1f}{heavy_text}"
    )


def _partition_uk_replay_heavy_entries(
    corpus: Sequence[dict[str, object]],
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    """Split replay corpus rows into ordinary parallel work and heavy isolated work."""
    ordinary: list[dict[str, object]] = []
    heavy: list[dict[str, object]] = []
    for entry in corpus:
        if _uk_bench_replay_heavy_reasons(entry):
            heavy.append(dict(entry))
        else:
            ordinary.append(dict(entry))
    return ordinary, heavy


# ---------------------------------------------------------------------------
# EID helpers
# ---------------------------------------------------------------------------


def _collect_eids(nodes: Sequence[IRNode], pit_date: str | None = None) -> set[str]:
    """Recursively collect all non-zombie eId/id attrs from an IR tree."""
    eids: set[str] = set()
    for n in nodes:
        if is_zombie(n, pit_date):
            continue
        eid = n.attrs.get("eId") or n.attrs.get("id")
        if eid:
            eids.add(eid)
        eids.update(_collect_eids(n.children, pit_date=pit_date))
    return eids


def _canonical_compare_index(eids: set[str]) -> dict[str, str]:
    """Map each eId's numbering-scheme-canonical form → a raw representative.

    Roman section/part ordinals collapse onto their Arabic form so the oracle
    comparison is numbering-scheme invariant (see ``canonicalize_compare_eid``).
    On an already-Arabic set this is the identity. First raw wins on the rare
    intra-side collision (a set never legitimately holds both ``section-II`` and
    ``section-2``).
    """
    index: dict[str, str] = {}
    for eid in eids:
        index.setdefault(canonicalize_compare_eid(eid), eid)
    return index


def _score_eids(enacted_eids: set[str], oracle_eids: set[str]) -> float:
    """Jaccard-style EID similarity score, numbering-scheme invariant.

    Compared on the Roman→Arabic-canonical form so an old Act's Roman section
    eIds (``section-II``) score as common with the oracle's Arabic (``section-2``)
    rather than as zero overlap. Comparison-layer only — compiled eIds are
    unchanged.
    """
    left = set(_canonical_compare_index(enacted_eids))
    right = set(_canonical_compare_index(oracle_eids))
    common = left & right
    denom = max(len(left), len(right), 1)
    return len(common) / denom


def _score_commenced_eids(commenced_eids: set[str], oracle_eids: set[str]) -> float:
    """Score commenced EIDs only when the commencement lane has evidence."""
    if not commenced_eids:
        return -1.0
    return _score_eids(commenced_eids, oracle_eids)


def _commenced_oracle_eids(oracle_eids: set[str], commenced_eids: set[str]) -> set[str]:
    """Return oracle EIDs within the same commencement lens as the left side.

    UK current XML may still expose not-yet-commenced provisions.  The
    commencement benchmark is therefore a temporal comparison lane, not a raw
    current-XML EID comparison with only one side filtered.
    """
    if not commenced_eids:
        return set()
    return oracle_eids & commenced_eids


def _build_eid_score_witness_rows(
    *,
    comparison_scope: str,
    left_side: str,
    left_eids: set[str],
    right_eids: set[str],
    sample_limit: int = _SCORE_WITNESS_LIMIT,
) -> tuple[_BenchScoreWitnessRow, ...]:
    # Match on the numbering-scheme-canonical form (Roman↔Arabic), but display the
    # RAW eIds in the only-in samples — so the witness CSV shows what is *genuinely*
    # unmatched after normalization (a `section-II` that aliases the oracle's
    # `section-2` no longer appears as a spurious only-in-enacted residual).
    left_index = _canonical_compare_index(left_eids)
    right_index = _canonical_compare_index(right_eids)
    common_canon = set(left_index) & set(right_index)
    left_only = sorted(raw for canon, raw in left_index.items() if canon not in right_index)
    right_only = sorted(raw for canon, raw in right_index.items() if canon not in left_index)
    left_count = len(left_index)
    right_count = len(right_index)
    score_value = (
        len(common_canon) / max(left_count, right_count, 1)
    )
    rows: list[_BenchScoreWitnessRow] = []
    for side, eids in ((left_side, left_only), ("only_in_oracle", right_only)):
        category_total = len(eids)
        for rank, eid in enumerate(eids[:sample_limit], start=1):
            rows.append(
                _BenchScoreWitnessRow(
                    comparison_scope=comparison_scope,
                    side=side,
                    eid=eid,
                    rank=rank,
                    category_total=category_total,
                    sample_limit=sample_limit,
                    truncated=category_total > sample_limit,
                    left_count=left_count,
                    right_count=right_count,
                    common_count=len(common_canon),
                    score_value=score_value,
                )
            )
    return tuple(rows)


def _source_sha256(blob: bytes | None) -> str:
    if blob is None:
        return ""
    return hashlib.sha256(blob).hexdigest()


def _bench_base_xml_state(blob: bytes | None, expected_sha256: str = "") -> tuple[str, int, str]:
    status, size = _source_state(blob)
    sha256 = _source_sha256(blob)
    if status == "available" and expected_sha256 and sha256 != expected_sha256:
        status = "revision_mismatch"
    return status, size, sha256


def _archive_locator_has_dated_observation(archive: Farchive, url: str) -> bool:
    """Return whether *url* has a persisted archive observation timestamp.

    A successful byte lookup is not a dated source chain: the archive must also
    retain the locator's ``observed_from`` and ``last_confirmed_at`` metadata.
    The check is deliberately read-only and uses the archive's existing
    locator index rather than inventing a timestamp from process time.
    """

    if not url:
        return False
    row = archive._conn.execute(
        "SELECT observed_from, last_confirmed_at "
        "FROM locator_span WHERE locator = ? "
        "ORDER BY observed_from DESC LIMIT 1",
        (url,),
    ).fetchone()
    if row is None:
        return False
    return int(row[0] or 0) > 0 and int(row[1] or 0) > 0


def _rule_counts(rows: Sequence[dict[str, Any]]) -> dict[str, int]:
    return dict(Counter(str(row.get("rule_id") or "unknown") for row in rows))


def _blocking_source_parse_rows(rows: Sequence[dict[str, Any]]) -> tuple[dict[str, Any], ...]:
    return tuple(row for row in rows if is_blocking_compile_record(CompileRecord.from_mapping(row)))


def _uk_bench_exception_observation(statute_id: str, exc: Exception) -> dict[str, Any]:
    return diagnostic_detail(
        rule_id="uk_bench_unclassified_exception",
        family="benchmark_execution",
        phase="benchmark",
        reason="UK benchmark row failed outside a narrower source/replay diagnostic lane.",
        blocking=True,
        statute_id=statute_id,
        exception_type=type(exc).__name__,
        exception_message=str(exc),
    )


def _bench_exception_result(
    entry: dict[str, Any],
    exc: Exception,
    *,
    allow_metadata_backfill: bool = True,
    allow_oracle_alignment: bool = True,
    applicability_mode: str = "effective_date_plus_feed_applied",
    authority_mode: str = "current_mixed",
    allow_metadata_only_effects: bool = True,
) -> _BenchResult:
    statute_id = str(entry.get("statute_id") or "")
    observations = (_uk_bench_exception_observation(statute_id, exc),)
    return _BenchResult(
        statute_id=statute_id,
        act_type=str(entry.get("type") or ""),
        year=int(entry.get("year") or 0),
        n_effects=int(entry.get("n_effects") or 0),
        n_effect_feed_pages=int(entry.get("n_effect_feed_pages") or entry.get("n_effects") or 0),
        n_enacted_eids=0,
        n_oracle_eids=0,
        n_common=0,
        score=0.0,
        bench_status="ERR",
        bench_exception_count=len(observations),
        bench_exception_rule_counts=_rule_counts(observations),
        bench_exception_observations=observations,
        enacted_source_status=str(entry.get("enacted_source_status") or "unknown"),
        oracle_source_status=str(entry.get("oracle_source_status") or "unknown"),
        enacted_source_size=int(entry.get("enacted_source_size") or 0),
        oracle_source_size=int(entry.get("oracle_source_size") or 0),
        enacted_source_sha256=str(entry.get("enacted_source_sha256") or ""),
        oracle_source_sha256=str(entry.get("oracle_source_sha256") or ""),
        enacted_source_url=str(entry.get("enacted_url") or ""),
        oracle_source_url=str(entry.get("current_url") or ""),
        uk_metadata_backfill_enabled=allow_metadata_backfill,
        uk_oracle_alignment_enabled=allow_oracle_alignment,
        uk_applicability_mode=applicability_mode,
        uk_authority_mode=authority_mode,
        uk_metadata_only_effects_enabled=allow_metadata_only_effects,
        **_uk_bench_replay_regime_result_fields(
            enacted_only=False,
            oracle_alignment_enabled=allow_oracle_alignment,
            metadata_backfill_op_count=0,
            allow_metadata_backfill=allow_metadata_backfill,
            allow_metadata_only_effects=allow_metadata_only_effects,
            applicability_mode=applicability_mode,
            authority_mode=authority_mode,
        ),
        error=f"{type(exc).__name__}: {exc}"[:200],
        comparison_class="exception",
        core_benchmark=False,
    )


def _uk_metadata_backfill_op_count(ops: Sequence[object]) -> int:
    count = 0
    for op in ops:
        witness = getattr(op, "witness", None)
        extraction_witness = getattr(witness, "extraction_witness", None)
        if bool(getattr(extraction_witness, "metadata_fallback_used", False)):
            count += 1
    return count


def _uk_bench_replay_regime_result_fields(
    *,
    enacted_only: bool,
    oracle_alignment_enabled: bool,
    metadata_backfill_op_count: int,
    allow_metadata_backfill: bool,
    allow_metadata_only_effects: bool,
    applicability_mode: str,
    authority_mode: str,
    source_unavailable_reason: str = "",
) -> _UKBenchReplayRegimeResultFields:
    if source_unavailable_reason:
        source_purity_lane = "not_run_source_unavailable"
    else:
        source_purity_lane = (
            "metadata_backfilled_with_oracle_adapter"
            if metadata_backfill_op_count and oracle_alignment_enabled
            else "metadata_backfilled_source_semantics"
            if metadata_backfill_op_count
            else "source_backed_with_oracle_adapter"
            if oracle_alignment_enabled
            else "source_backed_effects_assisted"
        )
    source_first_candidate_reasons: list[str] = []
    if source_unavailable_reason:
        source_first_candidate_reasons.append("source_unavailable")
    else:
        if enacted_only:
            source_first_candidate_reasons.append("enacted_only_baseline")
        if metadata_backfill_op_count:
            source_first_candidate_reasons.append("metadata_backfill_ops_present")
        if oracle_alignment_enabled:
            source_first_candidate_reasons.append("oracle_alignment_adapter_active")
        if allow_metadata_only_effects:
            source_first_candidate_reasons.append("metadata_only_effects_enabled")
        if applicability_mode != "effective_date_plus_feed_applied":
            source_first_candidate_reasons.append("applicability_selection_not_feed_applied")
        if authority_mode != "source_text_only":
            source_first_candidate_reasons.append("authority_mode_not_source_text_only")
    return {
        "uk_source_purity_lane": source_purity_lane,
        "uk_source_semantics_clean": bool(
            not source_unavailable_reason
            and not enacted_only
            and authority_mode == "source_text_only"
            and not metadata_backfill_op_count
            and not allow_metadata_only_effects
            and not oracle_alignment_enabled
        ),
        "uk_source_first_candidate": not source_first_candidate_reasons,
        "uk_source_first_candidate_reasons": tuple(source_first_candidate_reasons),
    }


# ---------------------------------------------------------------------------
# Text-similarity helpers
# ---------------------------------------------------------------------------


def _normalize_text(text: str) -> str:
    """Normalize text for comparison: lowercase, strip punctuation, collapse whitespace.

    Mirrors the normalization used by extract_eid_map / _normalize_text_for_grounding
    in uk_grafter.py so enacted/replayed and oracle texts are on equal footing.
    """
    text = re.sub(r"[^\w\s]", "", text.lower())
    return " ".join(text.split())


def _collect_text(node: IRNode) -> str:
    """Concatenate all text from node and descendants."""
    parts = []
    if node.text:
        parts.append(node.text.strip())
    for child in node.children:
        child_text = _collect_text(child)
        if child_text:
            parts.append(child_text)
    return " ".join(parts)


def _extract_eid_texts(ir: "IRStatute", eids: set[str]) -> dict[str, str]:
    """Map EID → normalized text content for the given set of EIDs.

    Walks body children and schedules; only collects nodes whose eId/id
    attr is in *eids*.  The returned text is normalized with _normalize_text
    to match the oracle text_map produced by extract_eid_map.
    """
    texts: dict[str, str] = {}

    def _walk(node: IRNode) -> str:
        parts: list[str] = []
        if node.text:
            parts.append(node.text.strip())
        for child in node.children:
            child_text = _walk(child)
            if child_text:
                parts.append(child_text)
        raw = " ".join(parts)
        eid = node.attrs.get("eId") or node.attrs.get("id")
        if eid and eid in eids and raw:
            texts[eid] = _normalize_text(raw)
        return raw

    for child in ir.body.children:
        _walk(child)
    for sch in ir.supplements:
        _walk(sch)
    return texts


@lru_cache(maxsize=65536)
def _cached_short_text_ratio(source_text: str, oracle_text: str) -> float:
    return Levenshtein.ratio(source_text, oracle_text)


def _bench_text_ratio(source_text: str, oracle_text: str) -> float:
    if source_text == oracle_text:
        return 1.0
    if len(source_text) + len(oracle_text) <= _TEXT_RATIO_CACHE_MAX_CHARS:
        return _cached_short_text_ratio(source_text, oracle_text)
    return Levenshtein.ratio(source_text, oracle_text)


def _bench_text_ratio_with_local_cache(
    source_text: str,
    oracle_text: str,
    local_cache: dict[tuple[str, str], float],
) -> float:
    if source_text == oracle_text:
        return 1.0
    key = (source_text, oracle_text)
    cached = local_cache.get(key)
    if cached is not None:
        return cached
    ratio = _bench_text_ratio(source_text, oracle_text)
    if len(local_cache) < _TEXT_RATIO_LOCAL_CACHE_MAX_PAIRS:
        local_cache[key] = ratio
    return ratio


class _TextSimilarityScore(NamedTuple):
    score: float
    compared_count: int


def _text_similarity_score(
    source_texts: dict[str, str],
    oracle_texts: dict[str, str],
    *,
    local_ratio_cache: dict[tuple[str, str], float] | None = None,
) -> _TextSimilarityScore:
    """Average Levenshtein ratio across common EIDs that have non-empty text.

    Returns (score, n_compared).  score is -1.0 when no EIDs are comparable.
    """
    common = set(source_texts) & set(oracle_texts)
    total = 0.0
    compared = 0
    # Only compare EIDs where both sides have actual text.
    for eid in common:
        source_text = source_texts[eid]
        oracle_text = oracle_texts[eid]
        if not source_text or not oracle_text:
            continue
        if local_ratio_cache is None:
            total += _bench_text_ratio(source_text, oracle_text)
        else:
            total += _bench_text_ratio_with_local_cache(
                source_text,
                oracle_text,
                local_ratio_cache,
            )
        compared += 1
    if not compared:
        return _TextSimilarityScore(-1.0, 0)
    return _TextSimilarityScore(total / compared, compared)


# ---------------------------------------------------------------------------
# Corpus enumeration from Farchive
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _UKCorpusSourceId:
    statute_id: str
    act_type: str
    year: int
    source_locator_form: str


def _extract_corpus_source_id_from_url(url: str, suffix: str) -> _UKCorpusSourceId | None:
    """Extract a UK statute source id from a legislation.gov.uk XML URL.

    Most archive locators use ``type/YYYY/number``.  Multiple Choices repairs
    also store leaf sources under regnal locators such as
    ``ukpga/Eliz2/3-4/18``.  Those leaves are real source witnesses and belong
    in the corpus index, but they must remain distinct from the ambiguous
    short-form numeric locator that produced the Multiple Choices page.
    """
    prefix = f"{_LEG_BASE}/"
    if not url.startswith(prefix):
        return None
    path = url[len(prefix) :]
    if not path.endswith(suffix):
        return None
    sid = path[: -len(suffix)]
    if _UK_NUMERIC_SOURCE_ID_RE.fullmatch(sid):
        act_type, year, _number = sid.split("/")
        return _UKCorpusSourceId(
            statute_id=sid,
            act_type=act_type,
            year=int(year),
            source_locator_form="numeric",
        )
    if _UK_REGNAL_SOURCE_ID_RE.fullmatch(sid):
        act_type = sid.split("/", 1)[0]
        return _UKCorpusSourceId(
            statute_id=sid,
            act_type=act_type,
            year=0,
            source_locator_form="regnal",
        )
    return None


def _uk_source_metadata_statute_id(
    statute_id: str,
    act_type: str,
    source_bytes: bytes | None,
) -> str:
    """Return best-effort metadata ``type/year/number`` without authorizing it.

    This is report evidence for regnal leaf rows.  It is intentionally not used
    to merge rows, find effect feeds, or choose a canonical source.
    """
    if not source_bytes:
        return ""
    metadata: dict[str, str] = {}
    for match in _UK_METADATA_VALUE_RE.finditer(source_bytes[:65536]):
        name = match.group("name").decode("ascii", errors="ignore")
        value = match.group("value").decode("ascii", errors="ignore")
        metadata.setdefault(name, value)
    year = metadata.get("Year", "")
    number = metadata.get("Number", "")
    if year.isdigit() and number.isdigit():
        return f"{act_type}/{year}/{number}"
    if _UK_NUMERIC_SOURCE_ID_RE.fullmatch(statute_id):
        return statute_id
    return ""


def _build_corpus_index(
    archive: Farchive,
    types: frozenset[str] | None = None,
) -> list[dict[str, Any]]:
    """Enumerate statutes in the archive that have both enacted and current XML.

    Returns list of dicts: {statute_id, type, year, has_enacted, has_consolidated,
                            n_effects, n_effect_feed_pages, enacted_url, current_url}.
    """
    conn = archive._conn

    # Find all enacted XML URLs
    enacted_rows = conn.execute(
        "SELECT DISTINCT locator FROM locator_span WHERE locator LIKE '%/enacted/data.xml'"
    ).fetchall()

    enacted_sids: dict[str, tuple[_UKCorpusSourceId, str]] = {}  # sid -> (source id, url)
    for (url,) in enacted_rows:
        source_id = _extract_corpus_source_id_from_url(url, "/enacted/data.xml")
        if source_id and (types is None or source_id.act_type in types):
            enacted_sids[source_id.statute_id] = (source_id, url)

    # Find all current (consolidated) XML URLs — not /enacted/ and not /changes/
    current_rows = conn.execute(
        "SELECT DISTINCT locator FROM locator_span "
        "WHERE locator LIKE '%/data.xml' "
        "  AND locator NOT LIKE '%/enacted/%' "
        "  AND locator NOT LIKE '%/changes/%'"
    ).fetchall()

    current_sids: dict[str, tuple[_UKCorpusSourceId, str]] = {}  # sid -> (source id, url)
    for (url,) in current_rows:
        source_id = _extract_corpus_source_id_from_url(url, "/data.xml")
        if source_id and (types is None or source_id.act_type in types):
            current_sids[source_id.statute_id] = (source_id, url)

    # Find statutes with effects feeds (any page)
    effects_rows = conn.execute(
        "SELECT DISTINCT locator FROM locator_span WHERE locator LIKE '%/data.feed%'"
    ).fetchall()

    effect_feed_page_counts: Counter[str] = Counter()
    for (url,) in effects_rows:
        # URL: /changes/affected/TYPE/YEAR/NUM/data.feed
        m = re.search(r"/changes/affected/([^/]+)/(\d+)/(\d+)/data\.feed", url)
        if m:
            sid = f"{m.group(1)}/{m.group(2)}/{m.group(3)}"
            effect_feed_page_counts[sid] += 1

    # Build corpus: only statutes with both enacted AND current
    both = set(enacted_sids) & set(current_sids)
    entries = []
    for sid in sorted(both):
        source_id, enacted_url = enacted_sids[sid]
        _current_source_id, current_url = current_sids[sid]
        enacted_bytes = archive.get(enacted_url)
        oracle_bytes = archive.get(current_url)
        enacted_source_status, enacted_source_size = _source_state(enacted_bytes)
        oracle_source_status, oracle_source_size = _source_state(oracle_bytes)
        metadata_statute_id = _uk_source_metadata_statute_id(
            sid,
            source_id.act_type,
            enacted_bytes or oracle_bytes,
        )
        metadata_parts = metadata_statute_id.split("/")
        metadata_year = int(metadata_parts[1]) if len(metadata_parts) == 3 and metadata_parts[1].isdigit() else 0
        year = source_id.year or metadata_year
        entries.append(
            {
                "statute_id": sid,
                "type": source_id.act_type,
                "year": int(year),
                "source_locator_form": source_id.source_locator_form,
                "metadata_statute_id": metadata_statute_id,
                "has_enacted": True,
                "has_consolidated": True,
                # Historical compatibility: n_effects currently means archived
                # effect-feed pages, not parsed effect rows.
                "n_effects": effect_feed_page_counts.get(sid, 0),
                "n_effect_feed_pages": effect_feed_page_counts.get(sid, 0),
                "enacted_url": enacted_url,
                "current_url": current_url,
                "enacted_source_status": enacted_source_status,
                "oracle_source_status": oracle_source_status,
                "enacted_source_size": enacted_source_size,
                "oracle_source_size": oracle_source_size,
                "enacted_source_sha256": _source_sha256(enacted_bytes),
                "oracle_source_sha256": _source_sha256(oracle_bytes),
            }
        )

    regnal_leaf_metadata_ids = {
        str(entry.get("metadata_statute_id") or "")
        for entry in entries
        if entry.get("source_locator_form") == "regnal"
        and entry.get("metadata_statute_id")
        and entry.get("enacted_source_status") == "available"
        and entry.get("oracle_source_status") == "available"
    }
    return [
        entry
        for entry in entries
        if not (
            entry.get("source_locator_form") == "numeric"
            and entry.get("statute_id") in regnal_leaf_metadata_ids
            and (
                entry.get("enacted_source_status") == "multiple_choices"
                or entry.get("oracle_source_status") == "multiple_choices"
            )
        )
    ]


# ---------------------------------------------------------------------------
# Bench result
# ---------------------------------------------------------------------------


@dataclass
class _BenchScoreWitnessRow:
    comparison_scope: str
    side: str
    eid: str
    rank: int
    category_total: int
    sample_limit: int
    truncated: bool
    left_count: int
    right_count: int
    common_count: int
    score_value: float


class _EffectRowCounts(NamedTuple):
    n_effect_rows: int
    rejection_count: int
    rejection_rule_counts: dict[str, int]
    observation_count: int
    observation_rule_counts: dict[str, int]
    observations: tuple[dict[str, Any], ...]
    effects: tuple["UKEffectRecord", ...] = ()


class _ResidualClaimClassification(NamedTuple):
    tier: str
    kind: str
    section_claim_count: int


class UKEffectAccountingError(RuntimeError):
    """Strict source-first gate failure for an unaccounted effect ledger."""

    def __init__(self, *, statute_id: str, violations: Sequence[str]) -> None:
        self.statute_id = str(statute_id or "")
        self.violations = tuple(str(item) for item in violations)
        super().__init__(
            f"UK effect accounting failed for {self.statute_id}: "
            + "; ".join(self.violations[:8])
        )


@dataclass(frozen=True, slots=True)
class UKEffectAccountingGateFailure:
    statute_id: str
    violations: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class UKGuardLivenessGateFailure:
    statute_id: str
    reason: str


def _coerce_effect_row_counts(value: _EffectRowCounts | tuple[Any, ...]) -> _EffectRowCounts:
    if isinstance(value, _EffectRowCounts):
        return value
    if len(value) == 6:
        (
            n_effect_rows,
            rejection_count,
            rejection_rule_counts,
            observation_count,
            observation_rule_counts,
            observations,
        ) = value
        effects: tuple["UKEffectRecord", ...] = ()
    else:
        (
            n_effect_rows,
            rejection_count,
            rejection_rule_counts,
            observation_count,
            observation_rule_counts,
            observations,
            effects,
        ) = value
    return _EffectRowCounts(
        n_effect_rows=int(n_effect_rows),
        rejection_count=int(rejection_count),
        rejection_rule_counts=dict(rejection_rule_counts),
        observation_count=int(observation_count),
        observation_rule_counts=dict(observation_rule_counts),
        observations=tuple(dict(obs) for obs in observations),
        effects=tuple(effects),
    )


@dataclass(frozen=True, slots=True)
class _ManifestBenchOutcome:
    enacted_lens: str
    withheld_reason: str


@dataclass
class _BenchResult:
    statute_id: str
    act_type: str
    year: int
    n_effects: int
    n_enacted_eids: int
    n_oracle_eids: int
    n_common: int
    score: float
    # Typed-open bench-result boundary: carries runtime "OK"/"EMPTY_ORACLE"/
    # "NO_ORACLE"/"NO_ENACTED"/"ERR"/"EXC:<type>:<msg>" strings, deliberately
    # left ``str`` (not enumerated) because it absorbs arbitrary exception text.
    bench_status: str
    n_effect_feed_pages: int = 0
    n_effect_rows: int = 0
    effect_feed_rejection_count: int = 0
    effect_feed_rejection_rule_counts: dict[str, int] = field(default_factory=dict)
    effect_feed_observation_count: int = 0
    effect_feed_observation_rule_counts: dict[str, int] = field(default_factory=dict)
    effect_feed_observations: tuple[dict[str, Any], ...] = ()
    effect_feed_count_error: str = ""
    bench_exception_count: int = 0
    bench_exception_rule_counts: dict[str, int] = field(default_factory=dict)
    bench_exception_observations: tuple[dict[str, Any], ...] = ()
    source_parse_observations: tuple[dict[str, Any], ...] = ()
    source_parse_rejection_count: int = 0
    source_parse_rejection_rule_counts: dict[str, int] = field(default_factory=dict)
    source_parse_observation_count: int = 0
    source_parse_observation_rule_counts: dict[str, int] = field(default_factory=dict)
    effect_diagnostics: tuple[dict[str, Any], ...] = ()
    effect_source_pathology_counts: dict[str, int] = field(default_factory=dict)
    manual_compile_status_counts: dict[str, int] = field(default_factory=dict)
    manual_compile_rule_counts: dict[str, int] = field(default_factory=dict)
    source_acquisition_observation_count: int = 0
    source_acquisition_observation_rule_counts: dict[str, int] = field(default_factory=dict)
    source_acquisition_rejection_count: int = 0
    source_acquisition_rejection_rule_counts: dict[str, int] = field(default_factory=dict)
    enacted_source_status: str = "unknown"
    oracle_source_status: str = "unknown"
    enacted_source_size: int = 0
    oracle_source_size: int = 0
    enacted_source_sha256: str = ""
    oracle_source_sha256: str = ""
    enacted_source_url: str = ""
    oracle_source_url: str = ""
    oracle_alignment_changed_count: int = 0
    oracle_alignment_oracle_assigned_count: int = 0
    oracle_alignment_local_fallback_count: int = 0
    oracle_alignment_transparent_wrapper_cleared_count: int = 0
    oracle_alignment_before_node_count: int = 0
    oracle_alignment_after_node_count: int = 0
    oracle_alignment_node_count_mismatch: bool = False
    oracle_alignment_match_method_counts: dict[str, int] = field(default_factory=dict)
    uk_metadata_backfill_enabled: bool = True
    uk_oracle_alignment_enabled: bool = True
    uk_applicability_mode: str = "effective_date_plus_feed_applied"
    uk_authority_mode: str = "current_mixed"
    uk_metadata_only_effects_enabled: bool = True
    uk_source_purity_lane: str = ""
    uk_source_semantics_clean: bool = False
    uk_source_first_candidate: bool = False
    uk_source_first_candidate_reasons: tuple[str, ...] = ()
    uk_authority_observation_count: int = 0
    uk_authority_observation_rule_counts: dict[str, int] = field(default_factory=dict)
    uk_authority_rejection_count: int = 0
    uk_authority_rejection_rule_counts: dict[str, int] = field(default_factory=dict)
    uk_authority_observations: tuple[dict[str, Any], ...] = ()
    lowering_observation_count: int = 0
    lowering_observation_rule_counts: dict[str, int] = field(default_factory=dict)
    lowering_rejection_count: int = 0
    lowering_rejection_rule_counts: dict[str, int] = field(default_factory=dict)
    blocking_lowering_rejection_count: int = 0
    blocking_lowering_rejection_rule_counts: dict[str, int] = field(default_factory=dict)
    lowering_rejections: tuple[dict[str, Any], ...] = ()
    error: str = ""
    # Replay fields (populated only when --replay is active)
    n_replayed_eids: int = 0
    n_replay_common: int = 0
    replay_score: float = -1.0  # -1 = not attempted
    n_ops: int = 0
    replay_error: str = ""
    replay_adjudication_count: int = 0
    replay_adjudication_kind_counts: dict[str, int] = field(default_factory=dict)
    replay_adjudications: tuple[dict[str, Any], ...] = ()
    # Compile-waist source-effect conservation.  These fields are additive
    # evidence; the strict source-first loop may promote a non-clean row to a
    # gate failure, but ordinary bench runs retain the row and its diagnostics.
    effect_accounting_clean: bool = False
    effect_accounting_disposition_counts: dict[str, int] = field(default_factory=dict)
    effect_accounting_violation_count: int = 0
    effect_accounting_violations: tuple[str, ...] = ()
    uk_residual_claim_tier: str = "UNRESOLVED"
    uk_residual_claim_kind: str = "not_run"
    uk_residual_claim_comparison_class: str = ""
    uk_residual_claim_core_comparison: bool = False
    uk_residual_only_in_replayed_count: int = 0
    uk_residual_only_in_oracle_count: int = 0
    uk_residual_section_claim_count: int = 0
    uk_residual_section_claim_emitted: bool = False
    score_witness_rows: tuple[_BenchScoreWitnessRow, ...] = ()
    # Text-similarity fields (common EIDs, Levenshtein ratio)
    text_score: float = -1.0  # enacted vs oracle; -1 = not computed
    n_text_compared: int = 0  # number of EIDs compared for text_score
    replay_text_score: float = -1.0  # replayed vs oracle; -1 = not computed
    # Commencement-filtered fields (populated only when --commencement is active)
    commencement_score: float = -1.0  # enacted vs oracle within commencement lens; -1 = not computed
    n_commenced_eids: int = 0  # how many enacted EIDs are commenced
    replay_commencement_score: float = -1.0  # replay vs oracle within commencement lens; -1 = not computed
    commencement_error: str = ""
    comparison_class: str = ""
    core_benchmark: bool = True
    duration_s: float = 0.0
    process_maxrss_kb: int = 0
    phase_timings: dict[str, float] = field(default_factory=dict)
    manifest_outcome: _ManifestBenchOutcome | None = None

    @property
    def score_withheld(self) -> bool:
        return self.manifest_outcome is not None and bool(self.manifest_outcome.withheld_reason)


# ---------------------------------------------------------------------------
# Unified cross-jurisdiction bench contract — UK adapter
#
# Re-house the existing UK EID-Jaccard and text-Levenshtein numbers into a
# contract BenchUnitResult without changing them. See
# lawvm.core.bench_comparator_registry and notes/UNIFIED_BENCH_CONTRACT.md.
# ---------------------------------------------------------------------------


def uk_bench_unit_result(result: "_BenchResult", *, has_commencement: bool = False) -> "BenchUnitResult":
    """Map a UK ``_BenchResult`` onto a contract ``BenchUnitResult``.

    - ``structural_err = 1 - EID Jaccard`` (the commencement-lensed score when a
      commencement run is active and available, else the plain EID score —
      exactly the existing primary-score selection).
    - ``text_err = 1 - text_score`` when a text score was computed, else
      ``None`` (axis not attempted).
    - ``residue_buckets`` count the EIDs not in the intersection
      (``eid_only_in_enacted`` / ``eid_only_in_oracle``), which is non-zero iff
      the Jaccard score is below 1 — so the structural error reconciles.
    """
    from lawvm.core.bench_contract import BenchStatus, BenchUnitResult

    status = result.bench_status
    if status == "OK":
        score = _bench_primary_score(result, has_commencement=has_commencement)
        if score < 0:
            # Commencement lane not attempted and no base score — non-scored.
            return BenchUnitResult(unit_id=result.statute_id, bench_unit_status=BenchStatus.NO_TRUTH)
        structural_err = 1.0 - score
        # The residue MUST reconcile with the SAME lens that produced the score.
        # The plain symmetric-difference EID counts (n_enacted_eids / n_oracle_eids
        # / n_common) describe the UNFILTERED lens; they are only a faithful
        # residue when the unfiltered score governs. When the commencement lens
        # governs (commencement_score used), those unfiltered counts are the
        # WRONG lens — a perfect commenced score can coexist with unfiltered
        # not-yet-commenced provisions, which would emit phantom residue at zero
        # error. The _BenchResult does not carry per-lens symmetric-difference
        # counts, so under the commencement lens we record only the residual
        # presence (gated on structural_err > 0), keeping the reconciliation
        # invariant exact.
        commencement_lens_used = (
            has_commencement and result.commencement_score >= 0.0
        )
        residue: dict[str, int] = {}
        if commencement_lens_used:
            if structural_err > 0:
                residue["eid_score_residual"] = 1
        else:
            only_in_enacted = max(0, result.n_enacted_eids - result.n_common)
            only_in_oracle = max(0, result.n_oracle_eids - result.n_common)
            if only_in_enacted:
                residue["eid_only_in_enacted"] = only_in_enacted
            if only_in_oracle:
                residue["eid_only_in_oracle"] = only_in_oracle
            if structural_err > 0 and not residue:
                # Score < 1 with an empty symmetric difference would be a contract
                # violation; record the residual fraction explicitly rather than
                # leaving the error silently unexplained.
                residue["eid_score_residual"] = 1
        text_err = None if result.text_score < 0 else 1.0 - result.text_score
        return BenchUnitResult(
            unit_id=result.statute_id,
            bench_unit_status=BenchStatus.SCORED,
            structural_err=structural_err,
            text_err=text_err,
            residue_buckets=residue,
        )
    if status in {"NO_ENACTED", "NO_ORACLE"}:
        return BenchUnitResult(unit_id=result.statute_id, bench_unit_status=BenchStatus.NO_TRUTH)
    # "ERR" or any other status — a genuine crash.
    witnesses = (result.error,) if result.error else ()
    return BenchUnitResult(
        unit_id=result.statute_id, bench_unit_status=BenchStatus.CRASH, witnesses=witnesses
    )


def _register_uk_bench_comparator() -> None:
    from lawvm.core.bench_comparator_registry import register_bench_comparator

    register_bench_comparator("uk", uk_bench_unit_result)


_register_uk_bench_comparator()


_REPORT_EVIDENCE_TUPLE_FIELDS = (
    "effect_feed_observations",
    "bench_exception_observations",
    "source_parse_observations",
    "effect_diagnostics",
    "uk_authority_observations",
    "lowering_rejections",
    "replay_adjudications",
    "score_witness_rows",
)


def _bench_result_report_copy(result: _BenchResult) -> _BenchResult:
    """Return a bounded-memory row copy for aggregate text reports.

    The full result is still streamed to CSV/JSONL sidecars before disposal.
    Aggregate report lists only need scalar counts, scores, status, URLs, and
    timings; retaining full diagnostic tuples for top-N lists can keep large
    per-row evidence payloads alive for an entire full-corpus run.
    """

    return replace(
        result,
        **{field_name: () for field_name in _REPORT_EVIDENCE_TUPLE_FIELDS},
    )


def _bench_primary_score(result: _BenchResult, *, has_commencement: bool) -> float:
    if has_commencement and result.commencement_score >= 0.0:
        return result.commencement_score
    return result.score


def _bench_primary_replay_score(result: _BenchResult, *, has_commencement: bool) -> float:
    if has_commencement and result.replay_commencement_score >= 0.0:
        return result.replay_commencement_score
    return result.replay_score


def _replay_regime_label(acc: "_BenchRunAccumulator") -> str:
    """Human label for the replay regime axis (source-first vs oracle-aligned).

    The regime tuple is ``(metadata_backfill, oracle_alignment, ...)``.  When
    ``oracle_alignment`` is enabled the replay LEANS ON THE ORACLE to place
    provisions, which inflates apparent capability relative to a pure
    source-first replay.  Labelling-only; the regime selection itself is
    computed elsewhere and is not changed here.
    """
    if not acc.regime_counts:
        return ""
    oracle_aligned_seen = any(bool(regime[1]) for regime in acc.regime_counts)
    source_first_seen = any(not bool(regime[1]) for regime in acc.regime_counts)
    if oracle_aligned_seen and source_first_seen:
        return "mixed (both source-first and oracle-aligned rows present)"
    if oracle_aligned_seen:
        return "oracle-aligned (leans on oracle to place provisions; inflates apparent capability vs source-first)"
    return "source-first (honest; does not consult oracle to place provisions)"


def _format_uk_bench_progress_score(result: _BenchResult, *, has_commencement: bool) -> str:
    primary_score = _bench_primary_score(result, has_commencement=has_commencement)
    if result.bench_status == "OK" and result.core_benchmark:
        return f"score={primary_score:.1%}"
    return f"score=n/a raw={primary_score:.1%}"


def _format_uk_bench_progress_replay(result: _BenchResult, *, has_commencement: bool) -> str:
    replay_score = _bench_primary_replay_score(result, has_commencement=has_commencement)
    if replay_score < 0.0:
        return ""
    if result.bench_status == "OK" and result.core_benchmark:
        return f" replay={replay_score:.1%}"
    return f" replay=n/a raw_replay={replay_score:.1%}"


def _format_uk_bench_progress_diagnostics(result: _BenchResult) -> str:
    comparison_class = result.comparison_class or "unknown"
    return (
        f"class={comparison_class} core={int(result.core_benchmark)} "
        f"effect_rows={result.n_effect_rows} "
        f"eids={result.n_enacted_eids}/{result.n_oracle_eids}/{result.n_common}"
    )


def _bench_compare_primary_score(result: _BenchResult) -> float:
    if result.replay_commencement_score >= 0.0:
        return result.replay_commencement_score
    if result.replay_score >= 0.0:
        return result.replay_score
    if result.commencement_score >= 0.0:
        return result.commencement_score
    return result.score


def _default_uk_bench_workers(*, do_replay: bool, cpu_count: int | None = None) -> int:
    """Return the default worker count for UK bench runs.

    Prior to commit 89e0e152 ("Evict UK source roots after compile phase to
    reduce peak RSS"), each replay worker could accumulate ~2.5 GB of XML parse
    trees, so the replay default was capped at 4.  After source-root eviction
    the per-worker peak RSS dropped to ~860 MB on the heaviest statutes; at that
    footprint even 16 workers stay well within a 16 GB memory budget.

    The default is now min(cpu_count, 8) for both replay and non-replay paths,
    matching the EE/FI non-replay convention.  The per-statute heavy-lane guard
    (``_partition_uk_replay_heavy_entries``) remains in place as the real
    memory-safety net.  Pass ``--parallel N`` to override.
    """
    cpus = max(1, cpu_count or os.cpu_count() or 1)
    return max(1, min(8, cpus))


def _process_maxrss_kb() -> int:
    """Return current process peak RSS in KiB where the platform exposes it."""
    try:
        import resource
    except ImportError:
        return 0
    try:
        maxrss = int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    except (OSError, AttributeError, ValueError):
        return 0
    if sys.platform == "darwin":
        return maxrss // 1024
    return maxrss


def _average_primary_ok_score(
    results: Sequence[_BenchResult],
    *,
    has_commencement: bool,
) -> float:
    ok_results = [
        result
        for result in results
        if result.bench_status == "OK" and result.n_oracle_eids > 0
    ]
    if not ok_results:
        return 0.0
    return sum(
        _bench_primary_score(result, has_commencement=has_commencement)
        for result in ok_results
    ) / len(ok_results)


class _BenchRunAccumulator:
    def __init__(
        self,
        has_commencement: bool,
        replay_adjudication_sample_kinds: Sequence[str] = (),
        replay_adjudication_sample_limit: int = 5,
    ) -> None:
        self.has_commencement = has_commencement
        self.replay_adjudication_sample_kinds = {
            str(k).strip() for k in replay_adjudication_sample_kinds if str(k).strip()
        }
        self.replay_adjudication_sample_limit = replay_adjudication_sample_limit

        self.total_count = 0
        self.ok_count = 0
        self.core_ok_count = 0
        self.noncore_ok_count = 0
        self.core_count = 0
        self.replayed_count = 0

        self.primary_scores: list[float] = []
        self.raw_scores: list[float] = []
        self.replay_scores: list[float] = []
        self.replayed_enacted_scores: list[float] = []
        self.core_replayed_enacted_scores: list[float] = []
        self.commencement_scores: list[float] = []
        self.core_scores: list[float] = []
        self.core_replay_scores: list[float] = []
        self.core_comm_scores: list[float] = []
        self.text_scores: list[float] = []
        self.replay_text_scores: list[float] = []

        self.replay_commencement_scores: list[float] = []
        self.replay_commencement_enacted_scores: list[float] = []
        self.core_replay_commencement_scores: list[float] = []
        self.core_total_ops = 0

        self.type_groups: dict[str, list[float]] = {}
        self.type_replay_groups: dict[str, list[float]] = {}
        self.type_perfect_counts: Counter[str] = Counter()
        self.type_counts: Counter[str] = Counter()

        self.row_status_counts: Counter[str] = Counter()
        self.comparison_class_counts: Counter[str] = Counter()
        self.noncore_all_comparison_class_counts: Counter[str] = Counter()
        self.noncore_comparison_class_counts: Counter[str] = Counter()
        self.enacted_source_counts: Counter[str] = Counter()
        self.oracle_source_counts: Counter[str] = Counter()

        self.source_parse_observation_rows = 0
        self.source_parse_observations_total = 0
        self.source_parse_observation_rule_counts: Counter[str] = Counter()
        self.source_parse_rejection_rows = 0
        self.source_parse_rejections_total = 0
        self.source_parse_rejection_rule_counts: Counter[str] = Counter()

        self.bench_exception_rows = 0
        self.bench_exceptions_total = 0
        self.bench_exception_rule_counts: Counter[str] = Counter()

        self.effect_feed_observation_rows = 0
        self.effect_feed_observations_total = 0
        self.effect_feed_observation_rule_counts: Counter[str] = Counter()
        self.effect_feed_rejection_rows = 0
        self.effect_feed_rejections_total = 0
        self.effect_feed_rejection_rule_counts: Counter[str] = Counter()

        self.authority_rejection_total = 0
        self.authority_rejection_rule_counts: Counter[str] = Counter()
        self.authority_observation_total = 0
        self.authority_observation_rule_counts: Counter[str] = Counter()

        self.replay_adjudication_total = 0
        self.replay_adjudication_kind_counts: Counter[str] = Counter()
        self.replay_adjudication_bucket_counts: Counter[str] = Counter()
        self.effect_source_pathology_counts: Counter[str] = Counter()
        self.manual_compile_status_counts: Counter[str] = Counter()
        self.manual_compile_rule_counts: Counter[str] = Counter()

        self.source_acquisition_observation_total = 0
        self.source_acquisition_observation_rule_counts: Counter[str] = Counter()
        self.source_acquisition_rejection_total = 0
        self.source_acquisition_rejection_rule_counts: Counter[str] = Counter()

        self.lowering_observation_total = 0
        self.lowering_rejection_total = 0
        self.blocking_lowering_rejection_total = 0
        self.lowering_observation_rule_counts: Counter[str] = Counter()
        self.lowering_rejection_rule_counts: Counter[str] = Counter()
        self.blocking_lowering_rejection_rule_counts: Counter[str] = Counter()

        self.residual_claim_tier_counts: Counter[str] = Counter()
        self.residual_claim_kind_counts: Counter[str] = Counter()

        self.with_effect_pages_count = 0
        self.with_effect_rows_count = 0
        self.avg_commenced_n_sum = 0
        self.total_ops = 0
        self.total_replay_adjudications = 0
        self.total_alignment_changes = 0
        self.total_alignment_oracle_assigned = 0
        self.total_alignment_local_fallback = 0
        self.total_alignment_transparent_wrapper_cleared = 0
        self.total_alignment_before_nodes = 0
        self.total_alignment_after_nodes = 0
        self.alignment_node_count_mismatch_rows = 0
        self.alignment_match_method_counts: Counter[str] = Counter()
        self.total_authority_rejections = 0
        self.total_authority_observations = 0
        self.replay_effect_source_pathology_counts: Counter[str] = Counter()
        self.replay_manual_compile_status_counts: Counter[str] = Counter()
        self.replay_manual_compile_rule_counts: Counter[str] = Counter()
        self.total_source_acquisition_observations = 0
        self.total_source_acquisition_rejections = 0
        self.total_lowering_observations = 0
        self.total_lowering_rejections = 0
        self.total_blocking_lowering_rejections = 0

        self.uk_residual_section_claims_total = 0

        self.regime_counts: Counter[tuple[bool, bool, bool, str, str]] = Counter()

        self.no_oracle_rows: list[_BenchResult] = []
        self.error_rows: list[_BenchResult] = []
        self.effect_feed_count_error_rows: list[_BenchResult] = []
        self.replay_errors: list[_BenchResult] = []
        self.commencement_errors: list[_BenchResult] = []
        self.replay_error_count = 0
        self.commencement_error_count = 0

        self.worst_core: list[_BenchResult] = []
        self.worst_replay_core: list[_BenchResult] = []
        self.worst_noncore: list[_BenchResult] = []
        self.slowest: list[_BenchResult] = []
        self.highest_rss: list[_BenchResult] = []
        self.slowest_phase_time: list[_BenchResult] = []
        self.regressions_comm: list[_BenchResult] = []
        self.improvements_comm: list[_BenchResult] = []
        self.regressions_raw: list[_BenchResult] = []
        self.improvements_raw: list[_BenchResult] = []

        self.phase_totals: Counter[str] = Counter()
        self.measured_total = 0.0
        self.row_total = 0.0
        self.timed_count = 0
        self.max_process_maxrss_kb = 0
        self.max_process_maxrss_statute_id = ""

        self.adjudication_samples_totals: Counter[str] = Counter()
        self.adjudication_samples: dict[str, list[tuple[_BenchResult, dict[str, Any]]]] = {
            kind: [] for kind in self.replay_adjudication_sample_kinds
        }

    def feed(self, r: _BenchResult) -> None:
        report_row: _BenchResult | None = None

        def _report_row() -> _BenchResult:
            nonlocal report_row
            if report_row is None:
                report_row = _bench_result_report_copy(r)
            return report_row

        self.total_count += 1

        self.row_status_counts[r.bench_status] += 1
        self.comparison_class_counts[r.comparison_class or "unknown"] += 1
        if r.core_benchmark:
            self.core_count += 1
        else:
            self.noncore_all_comparison_class_counts[r.comparison_class or "unknown"] += 1
        self.enacted_source_counts[r.enacted_source_status] += 1
        self.oracle_source_counts[r.oracle_source_status] += 1

        if r.bench_status in ("NO_ORACLE", "NO_ENACTED"):
            if len(self.no_oracle_rows) < 10:
                self.no_oracle_rows.append(_report_row())
        elif r.bench_status == "ERR":
            if len(self.error_rows) < 10:
                self.error_rows.append(_report_row())

        if r.effect_feed_count_error:
            if len(self.effect_feed_count_error_rows) < 10:
                self.effect_feed_count_error_rows.append(_report_row())
        if r.replay_error:
            self.replay_error_count += 1
            if len(self.replay_errors) < 10:
                self.replay_errors.append(_report_row())
        if r.commencement_error:
            self.commencement_error_count += 1
            if len(self.commencement_errors) < 10:
                self.commencement_errors.append(_report_row())

        if r.phase_timings:
            self.timed_count += 1
            self.measured_total += sum(r.phase_timings.values())
            self.row_total += r.duration_s
            self.phase_totals.update(r.phase_timings)

            self.slowest_phase_time.append(_report_row())
            self.slowest_phase_time.sort(key=lambda x: sum(x.phase_timings.values()), reverse=True)
            self.slowest_phase_time = self.slowest_phase_time[:10]

        if r.duration_s > 0.0:
            self.slowest.append(_report_row())
            self.slowest.sort(key=lambda x: x.duration_s, reverse=True)
            self.slowest = self.slowest[:10]
        if r.process_maxrss_kb > 0:
            if r.process_maxrss_kb > self.max_process_maxrss_kb:
                self.max_process_maxrss_kb = r.process_maxrss_kb
                self.max_process_maxrss_statute_id = r.statute_id
            self.highest_rss.append(_report_row())
            self.highest_rss.sort(key=lambda x: x.process_maxrss_kb, reverse=True)
            self.highest_rss = self.highest_rss[:10]

        if r.source_parse_observation_count > 0:
            self.source_parse_observation_rows += 1
            self.source_parse_observations_total += r.source_parse_observation_count
            self.source_parse_observation_rule_counts.update(r.source_parse_observation_rule_counts)
        if r.source_parse_rejection_count > 0:
            self.source_parse_rejection_rows += 1
            self.source_parse_rejections_total += r.source_parse_rejection_count
            self.source_parse_rejection_rule_counts.update(r.source_parse_rejection_rule_counts)

        if r.bench_exception_count > 0:
            self.bench_exception_rows += 1
            self.bench_exceptions_total += r.bench_exception_count
            self.bench_exception_rule_counts.update(r.bench_exception_rule_counts)

        if r.effect_feed_observation_count > 0:
            self.effect_feed_observation_rows += 1
            self.effect_feed_observations_total += r.effect_feed_observation_count
            self.effect_feed_observation_rule_counts.update(r.effect_feed_observation_rule_counts)
        if r.effect_feed_rejection_count > 0:
            self.effect_feed_rejection_rows += 1
            self.effect_feed_rejections_total += r.effect_feed_rejection_count
            self.effect_feed_rejection_rule_counts.update(r.effect_feed_rejection_rule_counts)

        self.authority_rejection_total += r.uk_authority_rejection_count
        self.authority_rejection_rule_counts.update(r.uk_authority_rejection_rule_counts)
        self.authority_observation_total += r.uk_authority_observation_count
        self.authority_observation_rule_counts.update(r.uk_authority_observation_rule_counts)

        self.replay_adjudication_total += r.replay_adjudication_count
        self.replay_adjudication_kind_counts.update(r.replay_adjudication_kind_counts)
        self.replay_adjudication_bucket_counts.update(
            _replay_adjudication_bucket_counts(r.replay_adjudication_kind_counts)
        )

        self.effect_source_pathology_counts.update(r.effect_source_pathology_counts)
        self.manual_compile_status_counts.update(r.manual_compile_status_counts)
        self.manual_compile_rule_counts.update(r.manual_compile_rule_counts)

        self.source_acquisition_observation_total += r.source_acquisition_observation_count
        self.source_acquisition_observation_rule_counts.update(
            r.source_acquisition_observation_rule_counts
        )
        self.source_acquisition_rejection_total += r.source_acquisition_rejection_count
        self.source_acquisition_rejection_rule_counts.update(
            r.source_acquisition_rejection_rule_counts
        )

        self.lowering_observation_total += r.lowering_observation_count
        self.lowering_rejection_total += r.lowering_rejection_count
        self.blocking_lowering_rejection_total += r.blocking_lowering_rejection_count
        self.lowering_observation_rule_counts.update(r.lowering_observation_rule_counts)
        self.lowering_rejection_rule_counts.update(r.lowering_rejection_rule_counts)
        self.blocking_lowering_rejection_rule_counts.update(
            r.blocking_lowering_rejection_rule_counts
        )

        self.residual_claim_tier_counts[r.uk_residual_claim_tier or "UNRESOLVED"] += 1
        self.residual_claim_kind_counts[r.uk_residual_claim_kind or "unknown"] += 1
        self.uk_residual_section_claims_total += r.uk_residual_section_claim_count

        if not r.score_withheld and r.bench_status == "OK" and r.n_oracle_eids > 0:
            self.ok_count += 1

            # History selects the same per-row lens that its score mode describes.
            # The report's ranking may instead use the unfiltered score throughout.
            self.primary_scores.append(_bench_primary_score(r, has_commencement=True))
            self.raw_scores.append(r.score)

            if r.core_benchmark:
                self.core_ok_count += 1
                self.core_scores.append(r.score)
                self.worst_core.append(_report_row())
                self.worst_core.sort(
                    key=lambda x: _bench_primary_score(x, has_commencement=self.has_commencement)
                )
                self.worst_core = self.worst_core[:15]
            else:
                self.noncore_ok_count += 1
                self.noncore_comparison_class_counts[r.comparison_class or "unknown"] += 1
                self.worst_noncore.append(_report_row())
                self.worst_noncore.sort(
                    key=lambda x: _bench_primary_score(x, has_commencement=self.has_commencement)
                )
                self.worst_noncore = self.worst_noncore[:10]

            if r.commencement_score >= 0.0:
                self.commencement_scores.append(r.commencement_score)
                if r.core_benchmark:
                    self.core_comm_scores.append(r.commencement_score)

            if r.replay_score >= 0.0:
                self.replayed_count += 1
                self.replay_scores.append(r.replay_score)
                self.replayed_enacted_scores.append(r.score)
                if r.core_benchmark:
                    self.core_replay_scores.append(r.replay_score)
                    self.core_replayed_enacted_scores.append(r.score)

            if r.text_score >= 0.0:
                self.text_scores.append(r.text_score)
                if r.replay_text_score >= 0.0:
                    self.replay_text_scores.append(r.replay_text_score)

            self.type_groups.setdefault(r.act_type, []).append(r.score)
            if r.replay_score >= 0.0:
                self.type_replay_groups.setdefault(r.act_type, []).append(r.replay_score)
            if r.score == 1.0:
                self.type_perfect_counts[r.act_type] += 1
            self.type_counts[r.act_type] += 1

            if r.commencement_score >= 0.0:
                self.avg_commenced_n_sum += r.n_commenced_eids

            if (r.n_effect_feed_pages or r.n_effects) > 0:
                self.with_effect_pages_count += 1
            if r.n_effect_rows > 0:
                self.with_effect_rows_count += 1

        if not r.score_withheld and r.replay_score >= 0.0:
            self.total_ops += max(r.n_ops, 0)
            if r.core_benchmark:
                self.core_total_ops += max(r.n_ops, 0)
            self.total_replay_adjudications += r.replay_adjudication_count
            self.total_alignment_changes += r.oracle_alignment_changed_count
            self.total_alignment_oracle_assigned += r.oracle_alignment_oracle_assigned_count
            self.total_alignment_local_fallback += r.oracle_alignment_local_fallback_count
            self.total_alignment_transparent_wrapper_cleared += (
                r.oracle_alignment_transparent_wrapper_cleared_count
            )
            self.total_alignment_before_nodes += r.oracle_alignment_before_node_count
            self.total_alignment_after_nodes += r.oracle_alignment_after_node_count
            if r.oracle_alignment_node_count_mismatch:
                self.alignment_node_count_mismatch_rows += 1
            self.alignment_match_method_counts.update(r.oracle_alignment_match_method_counts)

            self.total_authority_rejections += r.uk_authority_rejection_count
            self.total_authority_observations += r.uk_authority_observation_count
            self.replay_effect_source_pathology_counts.update(r.effect_source_pathology_counts)
            self.replay_manual_compile_status_counts.update(r.manual_compile_status_counts)
            self.replay_manual_compile_rule_counts.update(r.manual_compile_rule_counts)
            self.total_source_acquisition_observations += r.source_acquisition_observation_count
            self.total_source_acquisition_rejections += r.source_acquisition_rejection_count
            self.total_lowering_observations += r.lowering_observation_count
            self.total_lowering_rejections += r.lowering_rejection_count
            self.total_blocking_lowering_rejections += r.blocking_lowering_rejection_count

            if (
                r.core_benchmark
                and _bench_primary_replay_score(r, has_commencement=self.has_commencement) >= 0.0
            ):
                p_rep = _bench_primary_replay_score(r, has_commencement=self.has_commencement)
                if p_rep < 1.0:
                    self.worst_replay_core.append(_report_row())
                    self.worst_replay_core.sort(
                        key=lambda x: _bench_primary_replay_score(
                            x, has_commencement=self.has_commencement
                        )
                    )
                    self.worst_replay_core = self.worst_replay_core[:15]

            if r.commencement_score >= 0.0 and r.replay_commencement_score >= 0.0:
                self.replay_commencement_scores.append(r.replay_commencement_score)
                self.replay_commencement_enacted_scores.append(r.commencement_score)
                if r.core_benchmark:
                    self.core_replay_commencement_scores.append(r.replay_commencement_score)
                delta = r.replay_commencement_score - r.commencement_score
                if delta > 0.001:
                    self.improvements_comm.append(_report_row())
                    self.improvements_comm.sort(
                        key=lambda x: x.replay_commencement_score - x.commencement_score,
                        reverse=True,
                    )
                    self.improvements_comm = self.improvements_comm[:5]
                elif delta < -0.001:
                    self.regressions_comm.append(_report_row())
                    self.regressions_comm.sort(
                        key=lambda x: x.replay_commencement_score - x.commencement_score
                    )
                    self.regressions_comm = self.regressions_comm[:5]
            elif r.replay_score >= 0.0 and r.score >= 0.0:
                delta = r.replay_score - r.score
                if delta > 0.001:
                    self.improvements_raw.append(_report_row())
                    self.improvements_raw.sort(
                        key=lambda x: x.replay_score - x.score, reverse=True
                    )
                    self.improvements_raw = self.improvements_raw[:5]
                elif delta < -0.001:
                    self.regressions_raw.append(_report_row())
                    self.regressions_raw.sort(key=lambda x: x.replay_score - x.score)
                    self.regressions_raw = self.regressions_raw[:5]

            for adjudication in r.replay_adjudications:
                kind = str(adjudication.get("kind") or "")
                if kind in self.replay_adjudication_sample_kinds:
                    self.adjudication_samples_totals[kind] += 1
                    if (
                        len(self.adjudication_samples[kind])
                        < self.replay_adjudication_sample_limit
                    ):
                        self.adjudication_samples[kind].append((_report_row(), adjudication))

        self.regime_counts[
            (
                r.uk_metadata_backfill_enabled,
                r.uk_oracle_alignment_enabled,
                r.uk_metadata_only_effects_enabled,
                r.uk_applicability_mode,
                r.uk_authority_mode,
            )
        ] += 1



def _normalize_uk_bench_replay_regime(args: Any) -> UKReplayRegime:
    return normalize_uk_replay_regime(args)


# ---------------------------------------------------------------------------
# Score one statute
# ---------------------------------------------------------------------------


def _load_effect_row_counts(
    statute_id: str,
    archive: Farchive,
    *,
    capture: "UKEffectFeedCapture | None" = None,
) -> _EffectRowCounts:
    """Return parsed effect rows plus visible feed rejection/observation counts.

    ``n_effects`` in old bench CSVs means archived effect-feed pages.  Benchmark
    triage needs the post-parse row count because a present but malformed/empty
    feed is materially different from an actionable effect row.
    """
    from lawvm.uk_legislation.effects import load_effects_for_statute_from_archive

    feed_observations: list[dict[str, Any]] = []
    effects = load_effects_for_statute_from_archive(
        statute_id,
        archive,
        parse_rejections_out=feed_observations,
        capture=capture,
    )
    blocking_observations = [
        obs for obs in feed_observations if is_blocking_compile_record(CompileRecord.from_mapping(obs))
    ]
    feed_rejection_rule_counts = Counter(str(obs.get("rule_id") or "unknown") for obs in blocking_observations)
    feed_observation_rule_counts = Counter(str(obs.get("rule_id") or "unknown") for obs in feed_observations)
    return _EffectRowCounts(
        n_effect_rows=len(effects),
        rejection_count=len(blocking_observations),
        rejection_rule_counts=dict(feed_rejection_rule_counts),
        observation_count=len(feed_observations),
        observation_rule_counts=dict(feed_observation_rule_counts),
        observations=tuple(dict(obs) for obs in feed_observations),
        effects=tuple(effects),
    )


def _effect_feed_rejection_reason(observations: Sequence[Mapping[str, Any]]) -> str:
    return next(
        (str(obs.get("reason") or "The selected UK effect feed capture was rejected.")
         for obs in observations
         if is_blocking_compile_record(CompileRecord.from_mapping(obs))),
        "",
    )


def _score_statute(
    entry: dict[str, Any],
    archive: Farchive,
    do_replay: bool = False,
    repo_root: Path | None = None,
    do_commencement: bool = False,
    allow_metadata_backfill: bool = True,
    allow_oracle_alignment: bool = True,
    applicability_mode: str = "effective_date_plus_feed_applied",
    authority_mode: str = "current_mixed",
    allow_metadata_only_effects: bool = True,
    score_text: bool = True,
    record_replay_subphases: bool = False,
    require_effect_accounting: bool = False,
) -> _BenchResult:
    sid = entry["statute_id"]
    act_type = entry["type"]
    year = entry["year"]
    n_effects = entry["n_effects"]
    n_effect_feed_pages = entry.get("n_effect_feed_pages", n_effects)
    n_effect_rows = 0
    effect_feed_rejection_count = 0
    effect_feed_rejection_rule_counts: dict[str, int] = {}
    effect_feed_observation_count = 0
    effect_feed_observation_rule_counts: dict[str, int] = {}
    effect_feed_observations: tuple[dict[str, Any], ...] = ()
    parsed_effects_for_statute: tuple["UKEffectRecord", ...] = ()
    effect_records_for_replay: list["UKEffectRecord"] = []
    effect_feed_count_error = ""
    source_parse_observations: list[dict[str, Any]] = []

    enacted_url = entry["enacted_url"]
    current_url = entry["current_url"]
    enacted_source_status = "unknown"
    oracle_source_status = "unknown"
    enacted_source_size = 0
    oracle_source_size = 0
    enacted_source_sha256 = ""
    oracle_source_sha256 = ""
    authority_rejections: list[dict[str, Any]] = []
    lowering_rejections: list[dict[str, Any]] = []
    effect_diagnostics: list[dict[str, Any]] = []
    uk_authority_rejection_count = 0
    text_ratio_cache: dict[tuple[str, str], float] = {}
    uk_authority_rejection_rule_counts: dict[str, int] = {}
    uk_authority_observation_count = 0
    uk_authority_observation_rule_counts: dict[str, int] = {}
    lowering_rejection_count = 0
    lowering_rejection_rule_counts: dict[str, int] = {}
    lowering_observation_count = 0
    lowering_observation_rule_counts: dict[str, int] = {}
    blocking_lowering_rejection_count = 0
    blocking_lowering_rejection_rule_counts: dict[str, int] = {}
    effect_source_pathology_counts: dict[str, int] = {}
    manual_compile_status_counts: dict[str, int] = {}
    manual_compile_rule_counts: dict[str, int] = {}
    source_acquisition_observation_count = 0
    source_acquisition_observation_rule_counts: dict[str, int] = {}
    source_acquisition_rejection_count = 0
    source_acquisition_rejection_rule_counts: dict[str, int] = {}
    effect_accounting_clean = False
    effect_accounting_disposition_counts: dict[str, int] = {}
    effect_accounting_violations: tuple[str, ...] = ()
    phase_timings: dict[str, float] = {}
    phase_t0 = time.perf_counter()

    def _mark_phase(name: str) -> None:
        nonlocal phase_t0
        now = time.perf_counter()
        phase_timings[name] = phase_timings.get(name, 0.0) + (now - phase_t0)
        phase_t0 = now

    def _mark_external_phases(timings: Mapping[str, float]) -> None:
        nonlocal phase_t0
        for name, seconds in timings.items():
            if seconds <= 0:
                continue
            phase_timings[name] = phase_timings.get(name, 0.0) + seconds
        phase_t0 = time.perf_counter()

    capture: UKEffectFeedCapture | None = entry.get("manifest_effect_feed_capture")
    try:
        try:
            effect_row_counts = _coerce_effect_row_counts(
                _load_effect_row_counts(sid, archive, capture=capture)
            )
            n_effect_rows = effect_row_counts.n_effect_rows
            effect_feed_rejection_count = effect_row_counts.rejection_count
            effect_feed_rejection_rule_counts = effect_row_counts.rejection_rule_counts
            effect_feed_observation_count = effect_row_counts.observation_count
            effect_feed_observation_rule_counts = effect_row_counts.observation_rule_counts
            effect_feed_observations = effect_row_counts.observations
            parsed_effects_for_statute = effect_row_counts.effects
            effect_records_for_replay = list(parsed_effects_for_statute)
        except Exception as effect_count_exc:
            # Bench row scoring should survive acquisition/parse diagnostics,
            # but the source-fact loss must remain visible in saved runs.
            effect_feed_rejection_count = 1
            effect_feed_rejection_rule_counts = {"uk_effect_feed_count_error": 1}
            effect_feed_observation_count = 1
            effect_feed_observation_rule_counts = {"uk_effect_feed_count_error": 1}
            effect_feed_count_error = f"{type(effect_count_exc).__name__}: {effect_count_exc}"[:200]
            effect_feed_observations = (
                diagnostic_detail(
                    rule_id="uk_effect_feed_count_error",
                    family="source_pathology",
                    phase="acquisition",
                    reason="UK effect feed count failed during benchmark preflight.",
                    blocking=True,
                    statute_id=sid,
                    exception_type=type(effect_count_exc).__name__,
                    exception_message=str(effect_count_exc),
                ),
            )
            print(
                f"  EFFECT FEED COUNT ERROR {sid}: {effect_feed_count_error}",
                file=sys.stderr,
            )
        _mark_phase("effect_counts")

        enacted_bytes = archive.get(enacted_url)
        enacted_source_status, enacted_source_size, enacted_source_sha256 = _bench_base_xml_state(
            enacted_bytes, entry["enacted_source_sha256"] if capture is not None else "",
        )
        oracle_bytes = archive.get(current_url)
        oracle_source_status, oracle_source_size, oracle_source_sha256 = _bench_base_xml_state(
            oracle_bytes, entry["oracle_source_sha256"] if capture is not None else "",
        )
        _mark_phase("source_load")
        if enacted_source_status != "available":
            return _BenchResult(
                statute_id=sid,
                act_type=act_type,
                year=year,
                n_effects=n_effects,
                n_effect_feed_pages=n_effect_feed_pages,
                n_enacted_eids=0,
                n_oracle_eids=0,
                n_common=0,
                score=0.0,
                bench_status="NO_ENACTED",
                n_effect_rows=n_effect_rows,
                effect_feed_rejection_count=effect_feed_rejection_count,
                effect_feed_rejection_rule_counts=effect_feed_rejection_rule_counts,
                effect_feed_observation_count=effect_feed_observation_count,
                effect_feed_observation_rule_counts=effect_feed_observation_rule_counts,
                effect_feed_observations=effect_feed_observations,
                effect_feed_count_error=effect_feed_count_error,
                enacted_source_status=enacted_source_status,
                oracle_source_status=oracle_source_status,
                enacted_source_size=enacted_source_size,
                oracle_source_size=oracle_source_size,
                enacted_source_sha256=enacted_source_sha256,
                oracle_source_sha256=oracle_source_sha256,
                enacted_source_url=enacted_url,
                oracle_source_url=current_url,
                uk_metadata_backfill_enabled=allow_metadata_backfill,
                uk_oracle_alignment_enabled=allow_oracle_alignment,
                uk_applicability_mode=applicability_mode,
                uk_authority_mode=authority_mode,
                uk_metadata_only_effects_enabled=allow_metadata_only_effects,
                **_uk_bench_replay_regime_result_fields(
                    enacted_only=False,
                    oracle_alignment_enabled=allow_oracle_alignment,
                    metadata_backfill_op_count=0,
                    allow_metadata_backfill=allow_metadata_backfill,
                    allow_metadata_only_effects=allow_metadata_only_effects,
                    applicability_mode=applicability_mode,
                    authority_mode=authority_mode,
                    source_unavailable_reason="enacted_xml_unavailable",
                ),
                error="enacted XML missing or empty",
                comparison_class="no_enacted_eids",
                core_benchmark=False,
                phase_timings=dict(phase_timings),
            )
        assert enacted_bytes is not None

        if oracle_source_status != "available":
            return _BenchResult(
                statute_id=sid,
                act_type=act_type,
                year=year,
                n_effects=n_effects,
                n_effect_feed_pages=n_effect_feed_pages,
                n_enacted_eids=0,
                n_oracle_eids=0,
                n_common=0,
                score=0.0,
                bench_status="NO_ORACLE",
                n_effect_rows=n_effect_rows,
                effect_feed_rejection_count=effect_feed_rejection_count,
                effect_feed_rejection_rule_counts=effect_feed_rejection_rule_counts,
                effect_feed_observation_count=effect_feed_observation_count,
                effect_feed_observation_rule_counts=effect_feed_observation_rule_counts,
                effect_feed_observations=effect_feed_observations,
                effect_feed_count_error=effect_feed_count_error,
                enacted_source_status=enacted_source_status,
                oracle_source_status=oracle_source_status,
                enacted_source_size=enacted_source_size,
                oracle_source_size=oracle_source_size,
                enacted_source_sha256=enacted_source_sha256,
                oracle_source_sha256=oracle_source_sha256,
                enacted_source_url=enacted_url,
                oracle_source_url=current_url,
                uk_metadata_backfill_enabled=allow_metadata_backfill,
                uk_oracle_alignment_enabled=allow_oracle_alignment,
                uk_applicability_mode=applicability_mode,
                uk_authority_mode=authority_mode,
                uk_metadata_only_effects_enabled=allow_metadata_only_effects,
                **_uk_bench_replay_regime_result_fields(
                    enacted_only=False,
                    oracle_alignment_enabled=allow_oracle_alignment,
                    metadata_backfill_op_count=0,
                    allow_metadata_backfill=allow_metadata_backfill,
                    allow_metadata_only_effects=allow_metadata_only_effects,
                    applicability_mode=applicability_mode,
                    authority_mode=authority_mode,
                    source_unavailable_reason="oracle_xml_unavailable",
                ),
                error="current XML missing or empty",
                comparison_class="no_oracle_eids",
                core_benchmark=False,
                phase_timings=dict(phase_timings),
            )
        assert oracle_bytes is not None

        try:
            enacted_ir = parse_uk_statute_ir_bytes(
                enacted_bytes,
                statute_id=sid,
                version_label="enacted",
                source_path=enacted_url,
            )
            source_parse_observations.extend(uk_source_parse_observations_from_ir(enacted_ir))
        except Exception as enacted_parse_exc:
            source_parse_observations.append(
                uk_source_xml_parse_rejection(
                    statute_id=sid,
                    side="enacted",
                    source_url=enacted_url,
                    exc=enacted_parse_exc,
                )
            )
            raise
        _mark_phase("parse_enacted")
        try:
            oracle_eid_data = extract_eid_map_bytes(oracle_bytes)
        except Exception as oracle_parse_exc:
            source_parse_observations.append(
                uk_source_xml_parse_rejection(
                    statute_id=sid,
                    side="oracle",
                    source_url=current_url,
                    exc=oracle_parse_exc,
                )
            )
            raise
        _mark_phase("parse_oracle")
        oracle_eids: set[str] = set(oracle_eid_data.get("eid_map", {}).values())
        oracle_physical_eid_aliases = oracle_eid_data.get("physical_eid_aliases", {})
        oracle_visible_number_eid_aliases = oracle_eid_data.get("visible_number_eid_aliases", {})

        enacted_eids = _collect_eids(enacted_ir.body.children)
        for s in enacted_ir.supplements:
            enacted_eids.update(_collect_eids([s]))
        _mark_phase("collect_enacted_eids")

        # Align eId sets on their numbering-scheme-canonical form (Roman↔Arabic),
        # so an old Act's Roman ``section-II`` is counted common with the oracle's
        # Arabic ``section-2`` rather than as zero overlap. ``common`` holds the raw
        # ENACTED eIds that aligned (needed to walk the enacted IR for text).
        enacted_canon_index = _canonical_compare_index(enacted_eids)
        oracle_canon_index = _canonical_compare_index(oracle_eids)
        common_canon = set(enacted_canon_index) & set(oracle_canon_index)
        common = {enacted_canon_index[c] for c in common_canon}
        score = _score_eids(enacted_eids, oracle_eids)
        score_witness_rows = list(
            _build_eid_score_witness_rows(
                comparison_scope="raw",
                left_side="only_in_enacted",
                left_eids=enacted_eids,
                right_eids=oracle_eids,
            )
        )
        _mark_phase("score_enacted_eids")

        # ── Text similarity: enacted vs oracle ─────────────────────────
        oracle_text_map: dict[str, str] = oracle_eid_data.get("text_map", {})
        if score_text:
            # Compare text by canonical eId so Roman↔Arabic provisions align.
            enacted_texts = {
                canonicalize_compare_eid(k): v
                for k, v in _extract_eid_texts(enacted_ir, common).items()
            }
            oracle_texts_canon = {
                canonicalize_compare_eid(k): v for k, v in oracle_text_map.items()
            }
            text_similarity_score = _text_similarity_score(
                enacted_texts,
                oracle_texts_canon,
                local_ratio_cache=text_ratio_cache,
            )
            text_score = text_similarity_score.score
            n_text_compared = text_similarity_score.compared_count
            _mark_phase("text_score_enacted")
        else:
            text_score = -1.0
            n_text_compared = 0

        # ── Optional replay ────────────────────────────────────────────
        n_ops = 0
        n_replayed_eids = 0
        n_replay_common = 0
        replay_score = -1.0
        replay_text_score = -1.0
        replay_error = ""
        replay_compare_eids: set[str] = set()
        oracle_compare_eids: set[str] = set()
        replay_adjudication_count = 0
        replay_adjudication_kind_counts: dict[str, int] = {}
        replay_adjudications: list[Any] = []
        replay_adjudication_records: tuple[dict[str, Any], ...] = ()
        uk_residual_claim_tier = "UNRESOLVED"
        uk_residual_claim_kind = "not_run"
        uk_residual_claim_comparison_class = ""
        uk_residual_claim_core_comparison = False
        uk_residual_only_in_replayed_count = 0
        uk_residual_only_in_oracle_count = 0
        uk_residual_section_claim_count = 0
        uk_residual_section_claim_emitted = False
        oracle_alignment_changed_count = 0
        oracle_alignment_oracle_assigned_count = 0
        oracle_alignment_local_fallback_count = 0
        oracle_alignment_transparent_wrapper_cleared_count = 0
        oracle_alignment_before_node_count = 0
        oracle_alignment_after_node_count = 0
        oracle_alignment_node_count_mismatch = False
        oracle_alignment_match_method_counts: dict[str, int] = {}
        lowering_rejection_count = 0
        lowering_rejection_rule_counts: dict[str, int] = {}
        lowering_observation_count = 0
        lowering_observation_rule_counts: dict[str, int] = {}
        blocking_lowering_rejection_count = 0
        blocking_lowering_rejection_rule_counts: dict[str, int] = {}
        replayed_ir = None  # may be set below if do_replay succeeds
        capture_error = (
            _effect_feed_rejection_reason(effect_feed_observations) if capture is not None else ""
        )
        if do_replay and capture_error:
            replay_error = capture_error

        uk_replay_regime_fields = _uk_bench_replay_regime_result_fields(
            enacted_only=not do_replay,
            oracle_alignment_enabled=allow_oracle_alignment,
            metadata_backfill_op_count=0,
            allow_metadata_backfill=allow_metadata_backfill,
            allow_metadata_only_effects=allow_metadata_only_effects,
            applicability_mode=applicability_mode,
            authority_mode=authority_mode,
            source_unavailable_reason="effects_feed_unavailable" if replay_error else "",
        )

        if do_replay and repo_root is not None and not replay_error:
            def _record_compile_diagnostics() -> None:
                nonlocal effect_source_pathology_counts
                nonlocal manual_compile_status_counts
                nonlocal manual_compile_rule_counts
                nonlocal source_acquisition_observation_count
                nonlocal source_acquisition_observation_rule_counts
                nonlocal source_acquisition_rejection_count
                nonlocal source_acquisition_rejection_rule_counts
                nonlocal uk_authority_observation_count
                nonlocal uk_authority_observation_rule_counts
                nonlocal uk_authority_rejection_count
                nonlocal uk_authority_rejection_rule_counts
                nonlocal lowering_rejection_count
                nonlocal lowering_rejection_rule_counts
                nonlocal lowering_observation_count
                nonlocal lowering_observation_rule_counts
                nonlocal blocking_lowering_rejection_count
                nonlocal blocking_lowering_rejection_rule_counts

                effect_source_pathology_counts = dict(
                    Counter(
                        str(row.get("source_pathology") or "__none__")
                        for row in effect_diagnostics
                        if row.get("rule_id") == "uk_effect_source_pathology_classified"
                    )
                )
                manual_compile_status_counts = dict(
                    Counter(
                        str(row.get("manual_compile_status") or "__none__")
                        for row in effect_diagnostics
                        if row.get("rule_id") == "uk_manual_compile_frontier_classified"
                    )
                )
                manual_compile_rule_counts = dict(
                    Counter(
                        str(row.get("manual_compile_rule_id") or "__none__")
                        for row in effect_diagnostics
                        if row.get("rule_id") == "uk_manual_compile_frontier_classified"
                    )
                )
                source_acquisition_observations = [
                    row
                    for row in effect_diagnostics
                    if is_uk_affecting_act_xml_source_observation(row)
                ]
                source_acquisition_observation_count = len(source_acquisition_observations)
                source_acquisition_observation_rule_counts = dict(
                    Counter(
                        str(observation.get("rule_id") or "unknown")
                        for observation in source_acquisition_observations
                    )
                )
                source_acquisition_rejections = [
                    row
                    for row in source_acquisition_observations
                    if is_blocking_compile_record(CompileRecord.from_mapping(row))
                ]
                source_acquisition_rejection_count = len(source_acquisition_rejections)
                source_acquisition_rejection_rule_counts = dict(
                    Counter(
                        str(rejection.get("rule_id") or "unknown")
                        for rejection in source_acquisition_rejections
                    )
                )
                uk_authority_observation_count = len(authority_rejections)
                uk_authority_observation_rule_counts = dict(
                    Counter(str(rejection.get("rule_id") or "unknown") for rejection in authority_rejections)
                )
                blocking_authority_rejections = [
                    rejection for rejection in authority_rejections if is_blocking_compile_record(CompileRecord.from_mapping(rejection))
                ]
                uk_authority_rejection_count = len(blocking_authority_rejections)
                uk_authority_rejection_rule_counts = dict(
                    Counter(
                        str(rejection.get("rule_id") or "unknown")
                        for rejection in blocking_authority_rejections
                    )
                )
                lowering_observation_count = len(lowering_rejections)
                lowering_observation_rule_counts = dict(
                    Counter(str(rejection.get("rule_id") or "unknown") for rejection in lowering_rejections)
                )
                # Compatibility: historical CSV/history fields named all lowering
                # diagnostic rows as "rejections". Keep them as aliases while
                # exposing the explicit observation lane above.
                lowering_rejection_count = len(lowering_rejections)
                lowering_rejection_rule_counts = dict(lowering_observation_rule_counts)
                blocking_lowering_rejection_count = sum(
                    1 for rejection in lowering_rejections if is_blocking_compile_record(CompileRecord.from_mapping(rejection))
                )
                blocking_lowering_rejection_rule_counts = dict(
                    Counter(
                        str(rejection.get("rule_id") or "unknown")
                        for rejection in lowering_rejections
                        if is_blocking_compile_record(CompileRecord.from_mapping(rejection))
                    )
                )

            try:
                from lawvm.uk_legislation.uk_amendment_replay import (
                    UKReplayPipeline,
                )
                from lawvm.uk_legislation.replay_conserved import replay_uk_ops_conserved
                from lawvm.uk_legislation.oracle_align import align_uk_replay_to_oracle_with_report
                from lawvm.uk_legislation.manual_claim_store import (
                    load_manual_claims_for_statute,
                )
                from lawvm.uk_legislation.historical_source_chain_claim import (
                    build_historical_source_chain_effect,
                )
                from lawvm.uk_legislation.historical_source_chain_substitution_claim import (
                    build_historical_source_chain_substitution_effect,
                )
                from lawvm.uk_legislation.historical_table_chain_claim import (
                    build_historical_table_chain_substitution_effect,
                )
                from lawvm.uk_legislation.historical_table_effect_claim import (
                    build_historical_table_effect_effect,
                )

                pipeline = UKReplayPipeline(repo_root)
                compile_phase_timings: dict[str, float] = {}
                manual_claims = load_manual_claims_for_statute(sid)
                effect_diagnostics.extend(
                    residual.to_diagnostic()
                    for residual in manual_claims.store_residuals
                )
                manual_claim_kwargs = (
                    {}
                    if manual_claims.is_empty()
                    else manual_claims.compile_kwargs()
                )
                ops = pipeline.compile_ops_for_statute(
                    sid,
                    archive=archive,
                    allow_metadata_backfill=allow_metadata_backfill,
                    applicability_mode=applicability_mode,
                    authority_mode=authority_mode,
                    allow_metadata_only_effects=allow_metadata_only_effects,
                    authority_rejections_out=authority_rejections,
                    lowering_rejections_out=lowering_rejections,
                    effect_diagnostics_out=effect_diagnostics,
                    compile_phase_timings_out=compile_phase_timings,
                    preloaded_effects=(
                        parsed_effects_for_statute if capture is not None
                        else parsed_effects_for_statute or None
                    ),
                    **manual_claim_kwargs,
                )
                if compile_phase_timings:
                    _mark_external_phases(compile_phase_timings)
                else:
                    _mark_phase("compile_ops")
                from lawvm.uk_legislation.effect_accounting import (
                    build_uk_effect_accounting,
                    route_uk_effect_diagnostics,
                )

                validated_historical_claim_ids = {
                    str(row.get("claim_id") or "")
                    for row in effect_diagnostics
                    if row.get("rule_id")
                    == "uk_historical_source_chain_insertion_claim_validated"
                    and bool(row.get("validated"))
                }
                validated_historical_substitution_claim_ids = {
                    str(row.get("claim_id") or "")
                    for row in effect_diagnostics
                    if row.get("rule_id")
                    == "uk_historical_source_chain_substitution_claim_validated"
                    and bool(row.get("validated"))
                }
                validated_historical_table_substitution_claim_ids = {
                    str(row.get("claim_id") or "")
                    for row in effect_diagnostics
                    if row.get("rule_id")
                    == "uk_historical_table_chain_substitution_claim_validated"
                    and bool(row.get("validated"))
                }
                validated_historical_table_effect_claim_ids = {
                    str(row.get("claim_id") or "")
                    for row in effect_diagnostics
                    if row.get("rule_id")
                    == "uk_historical_table_effect_claim_validated"
                    and bool(row.get("validated"))
                }
                admitted_historical_effects = [
                    build_historical_source_chain_effect(claim)
                    for claim in manual_claims.historical_source_chain_claims
                    if claim.claim_id in validated_historical_claim_ids
                ]
                admitted_historical_substitution_effects = [
                    build_historical_source_chain_substitution_effect(claim)
                    for claim in manual_claims.historical_source_chain_substitution_claims
                    if claim.claim_id in validated_historical_substitution_claim_ids
                ]
                admitted_historical_table_substitution_effects = [
                    build_historical_table_chain_substitution_effect(claim)
                    for claim in manual_claims.historical_table_chain_substitution_claims
                    if claim.claim_id in validated_historical_table_substitution_claim_ids
                ]
                admitted_historical_table_effects = [
                    build_historical_table_effect_effect(claim)
                    for claim in manual_claims.historical_table_effect_claims
                    if claim.claim_id in validated_historical_table_effect_claim_ids
                ]
                effect_records_for_replay = [
                    *parsed_effects_for_statute,
                    *admitted_historical_effects,
                    *admitted_historical_substitution_effects,
                    *admitted_historical_table_substitution_effects,
                    *admitted_historical_table_effects,
                ]
                diagnostic_routing = route_uk_effect_diagnostics(effect_diagnostics)
                effect_accounting = build_uk_effect_accounting(
                    unit_id=sid,
                    effects=effect_records_for_replay,
                    ops=ops,
                    diagnostics=diagnostic_routing.effect_diagnostics,
                    group_observations=diagnostic_routing.group_observations,
                )
                effect_accounting_clean = effect_accounting.clean
                effect_accounting_disposition_counts = (
                    effect_accounting.disposition_counts()
                )
                effect_accounting_violations = effect_accounting.violations
                if require_effect_accounting:
                    effect_diagnostics.append(
                        {
                            "rule_id": "uk_effect_accounting_ledger",
                            "family": "replay_conservation",
                            "phase": "canonical_op_compilation",
                            "statute_id": sid,
                            "effect_count": len(effect_records_for_replay),
                            "emitted_op_count": effect_accounting.emitted_op_count,
                            "disposition_counts": effect_accounting_disposition_counts,
                            "violation_count": len(effect_accounting_violations),
                            "clean": effect_accounting_clean,
                            "blocking": False,
                            "authorization_status": (
                                "effect_accounting_verified"
                                if effect_accounting_clean
                                else "effect_accounting_gate_blocked"
                            ),
                        }
                    )
                if effect_accounting_violations and require_effect_accounting:
                    effect_diagnostics.extend(
                        {
                            "rule_id": "uk_effect_accounting_violation",
                            "family": "replay_conservation",
                            "phase": "canonical_op_compilation",
                            "reason": violation,
                            "blocking": bool(require_effect_accounting),
                            "statute_id": sid,
                            "authorization_status": (
                                "effect_accounting_gate_blocked"
                                if require_effect_accounting
                                else "effect_accounting_observation"
                            ),
                        }
                        for violation in effect_accounting_violations
                    )
                if require_effect_accounting and not effect_accounting_clean:
                    raise UKEffectAccountingError(
                        statute_id=sid,
                        violations=effect_accounting_violations,
                    )
                _record_compile_diagnostics()
                n_ops = len(ops)
                uk_replay_regime_fields = _uk_bench_replay_regime_result_fields(
                    enacted_only=False,
                    oracle_alignment_enabled=allow_oracle_alignment,
                    metadata_backfill_op_count=_uk_metadata_backfill_op_count(ops),
                    allow_metadata_backfill=allow_metadata_backfill,
                    allow_metadata_only_effects=allow_metadata_only_effects,
                    applicability_mode=applicability_mode,
                    authority_mode=authority_mode,
                )
                eid_map = oracle_eid_data.get("eid_map", {})
                text_map = oracle_eid_data.get("text_map", {})
                replay_phase_timings: dict[str, float] | None = (
                    {} if record_replay_subphases else None
                )
                # §1.8 / §2.1 #4-#5 (CORE_PIPELINE_UNIFICATION_DESIGN): route UK
                # production replay through the CONSERVED wrapper so it emits a
                # typed accepted/rejected conservation partition per op (and is the
                # reachable production site for the per-op WriteReceipt lane), not
                # the bare fold. The wrapper mirrors ``replay_uk_ops`` exactly and
                # returns its statute (byte-identical replay output — an additive
                # instrumentation superset); we consume ``.statute`` here so the
                # downstream oracle comparison is unchanged.
                replay_kwargs: dict[str, Any] = {
                    "eid_map": eid_map,
                    "text_map": text_map,
                    "allow_oracle_alignment": allow_oracle_alignment,
                    "adjudications_out": replay_adjudications,
                    "replay_phase_timings_out": replay_phase_timings,
                    "effect_records": effect_records_for_replay,
                    "effect_diagnostics": tuple(
                        (*effect_diagnostics, *lowering_rejections, *authority_rejections)
                    ),
                }
                # Keep the benchmark seam compatible with a deliberately small
                # replay adapter used by tooling/tests.  The production wrapper
                # accepts the two evidence-context keywords; an adapter that
                # does not expose them must not receive unknown kwargs, while
                # every supported context field remains present on the real
                # path.  Signature inspection is limited to this local plumbing
                # boundary; it never decides legal meaning or replay scope.
                replay_parameters = inspect.signature(replay_uk_ops_conserved).parameters
                if not any(
                    parameter.kind is inspect.Parameter.VAR_KEYWORD
                    for parameter in replay_parameters.values()
                ):
                    replay_kwargs = {
                        key: value
                        for key, value in replay_kwargs.items()
                        if key in replay_parameters
                    }
                uk_apply_result = replay_uk_ops_conserved(enacted_ir, ops, **replay_kwargs)
                replayed_ir = uk_apply_result.statute
                if replay_phase_timings:
                    _mark_external_phases(replay_phase_timings)
                else:
                    _mark_phase("replay")
                replay_adjudication_count = len(replay_adjudications)
                replay_adjudication_records = tuple(
                    _replay_adjudication_record(adjudication)
                    for adjudication in replay_adjudications
                )
                replay_adjudication_kind_counts = dict(
                    Counter(
                        str(record.get("kind") or "unknown")
                        for record in replay_adjudication_records
                    )
                )
                _apply_replay_preimage_frontier_to_effect_diagnostics(
                    effect_diagnostics,
                    replay_adjudication_records,
                )
                _record_compile_diagnostics()
                if allow_oracle_alignment:
                    alignment_result = align_uk_replay_to_oracle_with_report(
                        replayed_ir,
                        eid_map=eid_map,
                        text_map=text_map,
                    )
                    replayed_ir = alignment_result.statute
                    oracle_alignment_changed_count = alignment_result.report.changed_count
                    oracle_alignment_oracle_assigned_count = alignment_result.report.oracle_assigned_count
                    oracle_alignment_local_fallback_count = alignment_result.report.local_fallback_count
                    oracle_alignment_transparent_wrapper_cleared_count = (
                        alignment_result.report.transparent_wrapper_cleared_count
                    )
                    oracle_alignment_before_node_count = alignment_result.report.before_node_count
                    oracle_alignment_after_node_count = alignment_result.report.after_node_count
                    oracle_alignment_node_count_mismatch = alignment_result.report.node_count_mismatch
                    oracle_alignment_match_method_counts = dict(
                        alignment_result.report.match_method_counts
                    )
                    _mark_phase("oracle_align")
                replayed_eids = _collect_eids(replayed_ir.body.children)
                for s in replayed_ir.supplements:
                    replayed_eids.update(_collect_eids([s]))
                _mark_phase("collect_replay_eids")
                n_replayed_eids = len(replayed_eids)
                # #211 presence reconciliations (comparison-only, monotone):
                # whole-provision RetainText-repealed oracle eIds accept the
                # repeal-applied replay form; eIds owned by prospective-only
                # effects accept either form (temporal application of an
                # uncommenced effect is PIT/editorial dependent).
                presence_ambiguous_eids = uk_prospective_only_presence_ambiguous_eids(
                    effect_records_for_replay,
                    ops,
                    enacted_statute=enacted_ir,
                    replayed_statute=replayed_ir,
                )
                # D3 (#211/#219) author-owned oracle_suspect presence drop: an
                # authored claim types specific oracle-only eIds as a feed-vs-
                # consolidation contradiction (feed repealed + Applied, oracle
                # retains live unannotated). Validated against reality (compiled
                # REPEAL op + applied feed repeal + oracle-retained). Absent an
                # authored file the set is empty ⇒ compare set byte-unchanged.
                oracle_suspect_eids = _resolve_oracle_suspect_eids(
                    sid,
                    ops,
                    parsed_effects_for_statute or (),
                    oracle_eids,
                    validations_out=effect_diagnostics,
                )
                replay_compare_eids, oracle_compare_eids = normalize_uk_replay_compare_eids(
                    replayed_eids,
                    oracle_eids,
                    oracle_physical_eid_aliases=oracle_physical_eid_aliases,
                    oracle_visible_number_eid_aliases=oracle_visible_number_eid_aliases,
                    oracle_retained_repeal_eids=oracle_eid_data.get(
                        "retain_text_fully_repealed_eids", ()
                    ),
                    presence_ambiguous_eids=presence_ambiguous_eids,
                    oracle_suspect_eids=oracle_suspect_eids,
                )
                replay_common = replay_compare_eids & oracle_compare_eids
                n_replay_common = len(replay_common)
                replay_score = _score_eids(replay_compare_eids, oracle_compare_eids)
                _mark_phase("score_replay_eids")
                only_in_replayed = replay_compare_eids - oracle_compare_eids
                only_in_oracle = oracle_compare_eids - replay_compare_eids
                uk_residual_claim_comparison_class = classify_uk_bench_comparison(
                    n_enacted_eids=len(enacted_eids),
                    n_oracle_eids=len(oracle_eids),
                    n_effects=n_effect_rows,
                    raw_score=replay_score,
                    effect_source_pathology_counts=effect_source_pathology_counts,
                )
                current_projection_shape = classify_uk_current_projection_eid_shape(
                    enacted_eids=enacted_eids,
                    oracle_eids=oracle_eids,
                )
                if (
                    current_projection_shape
                    and uk_residual_claim_comparison_class == "commensurable"
                    and replay_score < 1.0
                ):
                    uk_residual_claim_comparison_class = current_projection_shape
                uk_residual_claim_core_comparison = is_core_uk_comparison(
                    uk_residual_claim_comparison_class
                )
                residual_claim = _classify_uk_residual_claim_for_bench(
                    comparison_class=uk_residual_claim_comparison_class,
                    only_in_replayed=only_in_replayed,
                    only_in_oracle=only_in_oracle,
                    replay_adjudication_kind_counts=replay_adjudication_kind_counts,
                    lowering_observations=lowering_rejections,
                )
                uk_residual_claim_tier = residual_claim.tier
                uk_residual_claim_kind = residual_claim.kind
                uk_residual_section_claim_count = residual_claim.section_claim_count
                uk_residual_only_in_replayed_count = len(only_in_replayed)
                uk_residual_only_in_oracle_count = len(only_in_oracle)
                uk_residual_section_claim_emitted = bool(uk_residual_section_claim_count)
                score_witness_rows.extend(
                    _build_eid_score_witness_rows(
                        comparison_scope="replay",
                        left_side="only_in_replay",
                        left_eids=replay_compare_eids,
                        right_eids=oracle_compare_eids,
                    )
                )
                _mark_phase("replay_residuals")
                if score_text:
                    replayed_texts = _extract_eid_texts(replayed_ir, replayed_eids & oracle_eids)
                    replay_text_score = _text_similarity_score(
                        replayed_texts,
                        oracle_text_map,
                        local_ratio_cache=text_ratio_cache,
                    ).score
                    _mark_phase("text_score_replay")
            except Exception as replay_exc:
                # Replay failure is non-fatal — record it but keep enacted score.
                # Log the error so it is visible in bench output (not silently swallowed).
                print(
                    f"  REPLAY ERROR {sid}: {type(replay_exc).__name__}: {replay_exc}",
                    file=sys.stderr,
                )
                _record_compile_diagnostics()
                if replay_adjudications:
                    replay_adjudication_records = tuple(
                        _replay_adjudication_record(adjudication)
                        for adjudication in replay_adjudications
                    )
                    replay_adjudication_count = len(replay_adjudication_records)
                    replay_adjudication_kind_counts = dict(
                        Counter(
                            str(record.get("kind") or "unknown")
                            for record in replay_adjudication_records
                        )
                    )
                    _apply_replay_preimage_frontier_to_effect_diagnostics(
                        effect_diagnostics,
                        replay_adjudication_records,
                    )
                    _record_compile_diagnostics()
                    residual_claim = _classify_uk_residual_claim_for_bench(
                        comparison_class="commensurable",
                        only_in_replayed=set(),
                        only_in_oracle=set(),
                        replay_adjudication_kind_counts=replay_adjudication_kind_counts,
                        lowering_observations=lowering_rejections,
                    )
                    uk_residual_claim_tier = residual_claim.tier
                    uk_residual_claim_kind = residual_claim.kind
                    uk_residual_section_claim_count = residual_claim.section_claim_count
                    uk_residual_claim_comparison_class = "replay_exception"
                    uk_residual_claim_core_comparison = False
                    uk_residual_section_claim_emitted = bool(uk_residual_section_claim_count)
                replay_score = -1.0
                n_ops = -1  # signals error
                replay_error = f"{type(replay_exc).__name__}: {replay_exc}"[:200]
                _mark_phase("replay_exception")

        # ── Optional commencement filtering ─────────────────────────────
        commencement_score = -1.0
        n_commenced_eids = 0
        replay_commencement_score = -1.0
        commencement_error = ""
        commenced_replayed: set[str] = set()
        commenced_oracle_for_replay: set[str] = set()

        if do_commencement and capture_error:
            commencement_error = capture_error
        elif do_commencement:
            commencement_feed_observations: list[dict[str, Any]] = []
            try:
                from lawvm.uk_legislation.uk_amendment_replay import (
                    commencement_eid_set,
                )

                if capture is not None or parsed_effects_for_statute:
                    all_effects = list(effect_records_for_replay)
                else:
                    from lawvm.uk_legislation.effects import (
                        load_effects_for_statute_from_archive,
                    )

                    all_effects = load_effects_for_statute_from_archive(
                        sid,
                        archive,
                        parse_rejections_out=commencement_feed_observations,
                    )
                commenced = commencement_eid_set(
                    all_effects,
                    enacted_ir,
                    applicability_mode=applicability_mode,
                    observations_out=commencement_feed_observations,
                )
                commenced_enacted = enacted_eids & commenced
                commenced_oracle = _commenced_oracle_eids(oracle_eids, commenced)
                n_commenced_eids = len(commenced_enacted)
                commencement_score = _score_commenced_eids(commenced_enacted, commenced_oracle)
                score_witness_rows.extend(
                    _build_eid_score_witness_rows(
                        comparison_scope="commencement",
                        left_side="only_in_commenced_enacted",
                        left_eids=commenced_enacted,
                        right_eids=commenced_oracle,
                    )
                )
                if replayed_ir is not None:
                    _replayed_eids_all = _collect_eids(replayed_ir.body.children)
                    for s in replayed_ir.supplements:
                        _replayed_eids_all.update(_collect_eids([s]))
                    commenced_replayed_raw = _replayed_eids_all & commenced
                    commenced_replayed, commenced_oracle_for_replay = normalize_uk_replay_compare_eids(
                        commenced_replayed_raw,
                        commenced_oracle,
                        oracle_physical_eid_aliases=oracle_physical_eid_aliases,
                        oracle_visible_number_eid_aliases=oracle_visible_number_eid_aliases,
                    )
                    replay_commencement_score = _score_commenced_eids(
                        commenced_replayed,
                        commenced_oracle_for_replay,
                    )
                    score_witness_rows.extend(
                        _build_eid_score_witness_rows(
                            comparison_scope="replay_commencement",
                            left_side="only_in_commenced_replay",
                            left_eids=commenced_replayed,
                            right_eids=commenced_oracle_for_replay,
                        )
                    )
                _mark_phase("commencement")
            # lawvm-failloud: typed commencement_error remains on the bench result.
            except Exception as comm_exc:
                print(
                    f"  COMMENCEMENT ERROR {sid}: {type(comm_exc).__name__}: {comm_exc}",
                    file=sys.stderr,
                )
                commencement_error = f"{type(comm_exc).__name__}: {comm_exc}"[:200]
                _mark_phase("commencement_exception")
            if commencement_feed_observations:
                commencement_blocking_feed_observations = [
                    obs
                    for obs in commencement_feed_observations
                    if is_blocking_compile_record(CompileRecord.from_mapping(obs))
                ]
                effect_feed_rejection_count += len(commencement_blocking_feed_observations)
                effect_feed_observation_count += len(commencement_feed_observations)
                effect_feed_observations = (
                    *effect_feed_observations,
                    *(dict(obs) for obs in commencement_feed_observations),
                )
                effect_feed_rejection_counter = Counter(effect_feed_rejection_rule_counts)
                effect_feed_rejection_counter.update(
                    str(obs.get("rule_id") or "unknown")
                    for obs in commencement_blocking_feed_observations
                )
                effect_feed_rejection_rule_counts = dict(effect_feed_rejection_counter)
                effect_feed_observation_counter = Counter(effect_feed_observation_rule_counts)
                effect_feed_observation_counter.update(
                    str(obs.get("rule_id") or "unknown") for obs in commencement_feed_observations
                )
                effect_feed_observation_rule_counts = dict(effect_feed_observation_counter)

        comparison_class = classify_uk_bench_comparison(
            n_enacted_eids=len(enacted_eids),
            n_oracle_eids=len(oracle_eids),
            n_effects=n_effect_rows,
            raw_score=score,
            effect_source_pathology_counts=effect_source_pathology_counts,
        )
        current_projection_shape = classify_uk_current_projection_eid_shape(
            enacted_eids=enacted_eids,
            oracle_eids=oracle_eids,
        )
        if current_projection_shape and comparison_class == "commensurable" and score < 1.0:
            comparison_class = current_projection_shape
        commencement_projection_shape = classify_uk_commencement_current_projection(
            replay_compare_eids=replay_compare_eids,
            oracle_compare_eids=oracle_compare_eids,
            commenced_replay_eids=commenced_replayed,
            commenced_oracle_eids=commenced_oracle_for_replay,
        )
        if commencement_projection_shape and comparison_class == "commensurable":
            comparison_class = commencement_projection_shape
        if (
            commencement_projection_shape
            and uk_residual_claim_comparison_class == "commensurable"
        ):
            uk_residual_claim_comparison_class = commencement_projection_shape
            uk_residual_claim_core_comparison = is_core_uk_comparison(
                uk_residual_claim_comparison_class
            )
            residual_claim = _classify_uk_residual_claim_for_bench(
                comparison_class=uk_residual_claim_comparison_class,
                only_in_replayed=replay_compare_eids - oracle_compare_eids,
                only_in_oracle=oracle_compare_eids - replay_compare_eids,
                replay_adjudication_kind_counts=replay_adjudication_kind_counts,
                lowering_observations=lowering_rejections,
            )
            uk_residual_claim_tier = residual_claim.tier
            uk_residual_claim_kind = residual_claim.kind
            uk_residual_section_claim_count = residual_claim.section_claim_count
            uk_residual_section_claim_emitted = bool(uk_residual_section_claim_count)
        source_parse_rejections = _blocking_source_parse_rows(source_parse_observations)

        return _BenchResult(
            statute_id=sid,
            act_type=act_type,
            year=year,
            n_effects=n_effects,
            n_effect_feed_pages=n_effect_feed_pages,
            n_enacted_eids=len(enacted_eids),
            n_oracle_eids=len(oracle_eids),
            n_common=len(common),
            score=score,
            bench_status="OK",
            n_effect_rows=n_effect_rows,
            effect_feed_rejection_count=effect_feed_rejection_count,
            effect_feed_rejection_rule_counts=effect_feed_rejection_rule_counts,
            effect_feed_observation_count=effect_feed_observation_count,
            effect_feed_observation_rule_counts=effect_feed_observation_rule_counts,
            effect_feed_observations=effect_feed_observations,
            effect_feed_count_error=effect_feed_count_error,
            source_parse_rejection_count=len(source_parse_rejections),
            source_parse_rejection_rule_counts=_rule_counts(source_parse_rejections),
            source_parse_observation_count=len(source_parse_observations),
            source_parse_observation_rule_counts=_rule_counts(source_parse_observations),
            source_parse_observations=tuple(source_parse_observations),
            enacted_source_status=enacted_source_status,
            oracle_source_status=oracle_source_status,
            enacted_source_size=enacted_source_size,
            oracle_source_size=oracle_source_size,
            enacted_source_sha256=enacted_source_sha256,
            oracle_source_sha256=oracle_source_sha256,
            enacted_source_url=enacted_url,
            oracle_source_url=current_url,
            n_replayed_eids=n_replayed_eids,
            n_replay_common=n_replay_common,
            replay_score=replay_score,
            n_ops=n_ops,
            replay_error=replay_error,
            replay_adjudication_count=replay_adjudication_count,
            replay_adjudication_kind_counts=replay_adjudication_kind_counts,
            replay_adjudications=replay_adjudication_records,
            effect_accounting_clean=effect_accounting_clean,
            effect_accounting_disposition_counts=effect_accounting_disposition_counts,
            effect_accounting_violation_count=len(effect_accounting_violations),
            effect_accounting_violations=effect_accounting_violations,
            uk_residual_claim_tier=uk_residual_claim_tier,
            uk_residual_claim_kind=uk_residual_claim_kind,
            uk_residual_claim_comparison_class=uk_residual_claim_comparison_class,
            uk_residual_claim_core_comparison=uk_residual_claim_core_comparison,
            uk_residual_only_in_replayed_count=uk_residual_only_in_replayed_count,
            uk_residual_only_in_oracle_count=uk_residual_only_in_oracle_count,
            uk_residual_section_claim_count=uk_residual_section_claim_count,
            uk_residual_section_claim_emitted=uk_residual_section_claim_emitted,
            oracle_alignment_changed_count=oracle_alignment_changed_count,
            oracle_alignment_oracle_assigned_count=oracle_alignment_oracle_assigned_count,
            oracle_alignment_local_fallback_count=oracle_alignment_local_fallback_count,
            oracle_alignment_transparent_wrapper_cleared_count=(
                oracle_alignment_transparent_wrapper_cleared_count
            ),
            oracle_alignment_before_node_count=oracle_alignment_before_node_count,
            oracle_alignment_after_node_count=oracle_alignment_after_node_count,
            oracle_alignment_node_count_mismatch=oracle_alignment_node_count_mismatch,
            oracle_alignment_match_method_counts=oracle_alignment_match_method_counts,
            uk_metadata_backfill_enabled=allow_metadata_backfill,
            uk_oracle_alignment_enabled=allow_oracle_alignment,
            uk_applicability_mode=applicability_mode,
            uk_authority_mode=authority_mode,
            uk_metadata_only_effects_enabled=allow_metadata_only_effects,
            **uk_replay_regime_fields,
            uk_authority_observation_count=uk_authority_observation_count,
            uk_authority_observation_rule_counts=uk_authority_observation_rule_counts,
            uk_authority_rejection_count=uk_authority_rejection_count,
            uk_authority_rejection_rule_counts=uk_authority_rejection_rule_counts,
            uk_authority_observations=tuple(authority_rejections),
            lowering_rejection_count=lowering_rejection_count,
            lowering_rejection_rule_counts=lowering_rejection_rule_counts,
            lowering_observation_count=lowering_observation_count,
            lowering_observation_rule_counts=lowering_observation_rule_counts,
            blocking_lowering_rejection_count=blocking_lowering_rejection_count,
            blocking_lowering_rejection_rule_counts=blocking_lowering_rejection_rule_counts,
            lowering_rejections=tuple(lowering_rejections),
            effect_diagnostics=tuple(effect_diagnostics),
            effect_source_pathology_counts=effect_source_pathology_counts,
            manual_compile_status_counts=manual_compile_status_counts,
            manual_compile_rule_counts=manual_compile_rule_counts,
            source_acquisition_observation_count=source_acquisition_observation_count,
            source_acquisition_observation_rule_counts=source_acquisition_observation_rule_counts,
            source_acquisition_rejection_count=source_acquisition_rejection_count,
            source_acquisition_rejection_rule_counts=source_acquisition_rejection_rule_counts,
            text_score=text_score,
            n_text_compared=n_text_compared,
            replay_text_score=replay_text_score,
            commencement_score=commencement_score,
            n_commenced_eids=n_commenced_eids,
            replay_commencement_score=replay_commencement_score,
            commencement_error=commencement_error,
            comparison_class=comparison_class,
            core_benchmark=is_core_uk_comparison(comparison_class),
            score_witness_rows=tuple(score_witness_rows),
            phase_timings=dict(phase_timings),
        )

    # lawvm-failloud: typed _BenchResult exception observations preserve the failure.
    except Exception as exc:
        bench_exception_observations: tuple[dict[str, Any], ...] = ()
        if not source_parse_observations:
            bench_exception_observations = (_uk_bench_exception_observation(sid, exc),)
        source_parse_rejections = _blocking_source_parse_rows(source_parse_observations)
        # One bad statute must not abort the whole bench run, so we catch broadly
        # here.  But the error must be visible — include the exception type so
        # programming bugs (NameError, TypeError, …) are distinguishable from
        # expected failures (ET.ParseError, FileNotFoundError).
        return _BenchResult(
            statute_id=sid,
            act_type=act_type,
            year=year,
            n_effects=n_effects,
            n_effect_feed_pages=n_effect_feed_pages,
            n_enacted_eids=0,
            n_oracle_eids=0,
            n_common=0,
            score=0.0,
            bench_status="ERR",
            n_effect_rows=n_effect_rows,
            effect_feed_rejection_count=effect_feed_rejection_count,
            effect_feed_rejection_rule_counts=effect_feed_rejection_rule_counts,
            effect_feed_observation_count=effect_feed_observation_count,
            effect_feed_observation_rule_counts=effect_feed_observation_rule_counts,
            effect_feed_observations=effect_feed_observations,
            effect_feed_count_error=effect_feed_count_error,
            bench_exception_count=len(bench_exception_observations),
            bench_exception_rule_counts=_rule_counts(bench_exception_observations),
            bench_exception_observations=bench_exception_observations,
            source_parse_rejection_count=len(source_parse_rejections),
            source_parse_rejection_rule_counts=_rule_counts(source_parse_rejections),
            source_parse_observation_count=len(source_parse_observations),
            source_parse_observation_rule_counts=_rule_counts(source_parse_observations),
            source_parse_observations=tuple(source_parse_observations),
            effect_diagnostics=tuple(effect_diagnostics),
            enacted_source_status=enacted_source_status,
            oracle_source_status=oracle_source_status,
            enacted_source_size=enacted_source_size,
            oracle_source_size=oracle_source_size,
            enacted_source_sha256=enacted_source_sha256,
            oracle_source_sha256=oracle_source_sha256,
            enacted_source_url=enacted_url,
            oracle_source_url=current_url,
            uk_metadata_backfill_enabled=allow_metadata_backfill,
            uk_oracle_alignment_enabled=allow_oracle_alignment,
            uk_applicability_mode=applicability_mode,
            uk_authority_mode=authority_mode,
            uk_metadata_only_effects_enabled=allow_metadata_only_effects,
            **_uk_bench_replay_regime_result_fields(
                enacted_only=not do_replay,
                oracle_alignment_enabled=allow_oracle_alignment,
                metadata_backfill_op_count=0,
                allow_metadata_backfill=allow_metadata_backfill,
                allow_metadata_only_effects=allow_metadata_only_effects,
                applicability_mode=applicability_mode,
                authority_mode=authority_mode,
            ),
            uk_authority_observation_count=uk_authority_observation_count,
            uk_authority_observation_rule_counts=uk_authority_observation_rule_counts,
            uk_authority_rejection_count=uk_authority_rejection_count,
            uk_authority_rejection_rule_counts=uk_authority_rejection_rule_counts,
            uk_authority_observations=tuple(authority_rejections),
            lowering_observation_count=lowering_observation_count,
            lowering_observation_rule_counts=lowering_observation_rule_counts,
            lowering_rejection_count=lowering_rejection_count,
            lowering_rejection_rule_counts=lowering_rejection_rule_counts,
            blocking_lowering_rejection_count=blocking_lowering_rejection_count,
            blocking_lowering_rejection_rule_counts=blocking_lowering_rejection_rule_counts,
            lowering_rejections=tuple(lowering_rejections),
            effect_source_pathology_counts=effect_source_pathology_counts,
            manual_compile_status_counts=manual_compile_status_counts,
            manual_compile_rule_counts=manual_compile_rule_counts,
            source_acquisition_observation_count=source_acquisition_observation_count,
            source_acquisition_observation_rule_counts=source_acquisition_observation_rule_counts,
            source_acquisition_rejection_count=source_acquisition_rejection_count,
            source_acquisition_rejection_rule_counts=source_acquisition_rejection_rule_counts,
            effect_accounting_clean=effect_accounting_clean,
            effect_accounting_disposition_counts=effect_accounting_disposition_counts,
            effect_accounting_violation_count=len(effect_accounting_violations),
            effect_accounting_violations=effect_accounting_violations,
            error=f"{type(exc).__name__}: {exc}"[:200],
            comparison_class="exception",
            core_benchmark=False,
            phase_timings=dict(phase_timings),
        )


# ---------------------------------------------------------------------------
# Run bench
# ---------------------------------------------------------------------------


def _score_statute_worker(entry: dict[str, Any]) -> _BenchResult:
    """Top-level picklable wrapper for parallel execution.

    Opens its own Farchive per worker process using module-level globals set
    by the pool initializer (_configure_uk_bench_worker). The configured path
    has no snapshot seal, so a WAL-aware read-only handle must retain every
    committed source blob, including content absent from the main file.
    """
    row_t0 = time.perf_counter()
    try:
        archive = Farchive(Path(_WORKER_DB_PATH), readonly=True)
    # lawvm-failloud: typed worker archive-open result preserves the failure.
    except Exception as exc:
        result = _bench_exception_result(
            entry,
            exc,
            allow_metadata_backfill=_WORKER_ALLOW_METADATA_BACKFILL,
            allow_oracle_alignment=_WORKER_ALLOW_ORACLE_ALIGNMENT,
            applicability_mode=_WORKER_APPLICABILITY_MODE,
            authority_mode=_WORKER_AUTHORITY_MODE,
            allow_metadata_only_effects=_WORKER_ALLOW_METADATA_ONLY_EFFECTS,
        )
        result.duration_s = time.perf_counter() - row_t0
        result.process_maxrss_kb = _process_maxrss_kb()
        return result
    try:
        result = _score_statute(
            entry,
            archive,
            do_replay=_WORKER_DO_REPLAY,
            repo_root=Path(_WORKER_REPO_ROOT) if _WORKER_REPO_ROOT else None,
            do_commencement=_WORKER_DO_COMMENCEMENT,
            allow_metadata_backfill=_WORKER_ALLOW_METADATA_BACKFILL,
            allow_oracle_alignment=_WORKER_ALLOW_ORACLE_ALIGNMENT,
            applicability_mode=_WORKER_APPLICABILITY_MODE,
            authority_mode=_WORKER_AUTHORITY_MODE,
            allow_metadata_only_effects=_WORKER_ALLOW_METADATA_ONLY_EFFECTS,
            score_text=_WORKER_SCORE_TEXT,
            record_replay_subphases=_WORKER_RECORD_REPLAY_SUBPHASES,
            require_effect_accounting=_WORKER_REQUIRE_EFFECT_ACCOUNTING,
        )
    # lawvm-failloud: typed worker score result preserves the failure.
    except Exception as exc:
        result = _bench_exception_result(
            entry,
            exc,
            allow_metadata_backfill=_WORKER_ALLOW_METADATA_BACKFILL,
            allow_oracle_alignment=_WORKER_ALLOW_ORACLE_ALIGNMENT,
            applicability_mode=_WORKER_APPLICABILITY_MODE,
            authority_mode=_WORKER_AUTHORITY_MODE,
            allow_metadata_only_effects=_WORKER_ALLOW_METADATA_ONLY_EFFECTS,
        )
    finally:
        archive.close()
    result.duration_s = time.perf_counter() - row_t0
    result.process_maxrss_kb = _process_maxrss_kb()
    return result


_SCORE_WITNESS_HEADERS = [
    "schema",
    "label",
    "statute_id",
    "comparison_scope",
    "score_formula",
    "left_label",
    "right_label",
    "side",
    "eid",
    "rank",
    "category_total",
    "sample_limit",
    "truncated",
    "left_count",
    "right_count",
    "common_count",
    "score_value",
    "comparison_class",
    "core_benchmark",
    "enacted_source_status",
    "oracle_source_status",
    "enacted_source_size",
    "oracle_source_size",
    "enacted_source_sha256",
    "oracle_source_sha256",
    "enacted_source_url",
    "oracle_source_url",
    "uk_metadata_backfill_enabled",
    "uk_oracle_alignment_enabled",
    "uk_metadata_only_effects_enabled",
    "uk_applicability_mode",
    "uk_authority_mode",
]


def _get_csv_headers(
    has_commencement: bool,
    has_replay: bool,
    has_text: bool,
    has_commencement_error: bool,
) -> list[str]:
    if has_commencement:
        headers = [
            "statute_id",
            "act_type",
            "year",
            "n_effects",
            "n_effect_feed_pages",
            "n_effect_rows",
            "effect_feed_rejection_count",
            "effect_feed_rejection_rule_counts",
            "effect_feed_observation_count",
            "effect_feed_observation_rule_counts",
            "effect_feed_count_error",
            "bench_exception_count",
            "bench_exception_rule_counts",
            "bench_exception_observations",
            "source_parse_rejection_count",
            "source_parse_rejection_rule_counts",
            "source_parse_observation_count",
            "source_parse_observation_rule_counts",
            "effect_source_pathology_counts",
            "manual_compile_status_counts",
            "manual_compile_rule_counts",
            "source_acquisition_observation_count",
            "source_acquisition_observation_rule_counts",
            "source_acquisition_rejection_count",
            "source_acquisition_rejection_rule_counts",
            "enacted_source_status",
            "oracle_source_status",
            "enacted_source_size",
            "oracle_source_size",
            "enacted_source_sha256",
            "oracle_source_sha256",
            "enacted_source_url",
            "oracle_source_url",
            "n_enacted_eids",
            "n_oracle_eids",
            "n_common",
            "score",
            "raw_score",
            "n_commenced_eids",
            "bench_status",
            "error",
            "comparison_class",
            "core_benchmark",
            "duration_s",
            "process_maxrss_kb",
            _PHASE_TIMING_TOTAL_HEADER,
            *_PHASE_TIMING_HEADERS,
        ]
    else:
        headers = [
            "statute_id",
            "act_type",
            "year",
            "n_effects",
            "n_effect_feed_pages",
            "n_effect_rows",
            "effect_feed_rejection_count",
            "effect_feed_rejection_rule_counts",
            "effect_feed_observation_count",
            "effect_feed_observation_rule_counts",
            "effect_feed_count_error",
            "bench_exception_count",
            "bench_exception_rule_counts",
            "bench_exception_observations",
            "source_parse_rejection_count",
            "source_parse_rejection_rule_counts",
            "source_parse_observation_count",
            "source_parse_observation_rule_counts",
            "effect_source_pathology_counts",
            "manual_compile_status_counts",
            "manual_compile_rule_counts",
            "source_acquisition_observation_count",
            "source_acquisition_observation_rule_counts",
            "source_acquisition_rejection_count",
            "source_acquisition_rejection_rule_counts",
            "enacted_source_status",
            "oracle_source_status",
            "enacted_source_size",
            "oracle_source_size",
            "enacted_source_sha256",
            "oracle_source_sha256",
            "enacted_source_url",
            "oracle_source_url",
            "n_enacted_eids",
            "n_oracle_eids",
            "n_common",
            "score",
            "bench_status",
            "error",
            "comparison_class",
            "core_benchmark",
            "duration_s",
            "process_maxrss_kb",
            _PHASE_TIMING_TOTAL_HEADER,
            *_PHASE_TIMING_HEADERS,
        ]
    if has_replay:
        if has_commencement:
            headers += [
                "n_replayed_eids",
                "n_replay_common",
                "replay_score",
                "replay_commencement_score",
                "n_ops",
                "replay_error",
                "replay_adjudication_count",
                "replay_adjudication_kind_counts",
                "uk_residual_claim_tier",
                "uk_residual_claim_kind",
                "uk_residual_claim_comparison_class",
                "uk_residual_claim_core_comparison",
                "uk_residual_only_in_replayed_count",
                "uk_residual_only_in_oracle_count",
                "uk_residual_section_claim_count",
                "uk_residual_section_claim_emitted",
                "oracle_alignment_changed_count",
                "oracle_alignment_oracle_assigned_count",
                "oracle_alignment_local_fallback_count",
                "oracle_alignment_transparent_wrapper_cleared_count",
                "oracle_alignment_before_node_count",
                "oracle_alignment_after_node_count",
                "oracle_alignment_node_count_mismatch",
                "oracle_alignment_match_method_counts",
                "uk_metadata_backfill_enabled",
                "uk_oracle_alignment_enabled",
                "uk_metadata_only_effects_enabled",
                "uk_applicability_mode",
                "uk_authority_mode",
                "uk_source_purity_lane",
                "uk_source_semantics_clean",
                "uk_source_first_candidate",
                "uk_source_first_candidate_reasons",
                "uk_authority_observation_count",
                "uk_authority_observation_rule_counts",
                "uk_authority_rejection_count",
                "uk_authority_rejection_rule_counts",
                "lowering_observation_count",
                "lowering_observation_rule_counts",
                "lowering_rejection_count",
                "lowering_rejection_rule_counts",
                "blocking_lowering_rejection_count",
                "blocking_lowering_rejection_rule_counts",
            ]
        else:
            headers += [
                "n_replayed_eids",
                "n_replay_common",
                "replay_score",
                "n_ops",
                "replay_error",
                "replay_adjudication_count",
                "replay_adjudication_kind_counts",
                "uk_residual_claim_tier",
                "uk_residual_claim_kind",
                "uk_residual_claim_comparison_class",
                "uk_residual_claim_core_comparison",
                "uk_residual_only_in_replayed_count",
                "uk_residual_only_in_oracle_count",
                "uk_residual_section_claim_count",
                "uk_residual_section_claim_emitted",
                "oracle_alignment_changed_count",
                "oracle_alignment_oracle_assigned_count",
                "oracle_alignment_local_fallback_count",
                "oracle_alignment_transparent_wrapper_cleared_count",
                "oracle_alignment_before_node_count",
                "oracle_alignment_after_node_count",
                "oracle_alignment_node_count_mismatch",
                "oracle_alignment_match_method_counts",
                "uk_metadata_backfill_enabled",
                "uk_oracle_alignment_enabled",
                "uk_metadata_only_effects_enabled",
                "uk_applicability_mode",
                "uk_authority_mode",
                "uk_source_purity_lane",
                "uk_source_semantics_clean",
                "uk_source_first_candidate",
                "uk_source_first_candidate_reasons",
                "uk_authority_observation_count",
                "uk_authority_observation_rule_counts",
                "uk_authority_rejection_count",
                "uk_authority_rejection_rule_counts",
                "lowering_observation_count",
                "lowering_observation_rule_counts",
                "lowering_rejection_count",
                "lowering_rejection_rule_counts",
                "blocking_lowering_rejection_count",
                "blocking_lowering_rejection_rule_counts",
            ]
    if has_commencement_error:
        headers += ["commencement_error"]
    if has_text:
        headers += ["text_score", "n_text_compared", "replay_text_score"]
    return headers


def _get_csv_row(
    r: _BenchResult,
    has_commencement: bool,
    has_replay: bool,
    has_text: bool,
    has_commencement_error: bool,
) -> list[Any]:
    primary_score = _bench_primary_score(r, has_commencement=has_commencement)
    if has_commencement:
        row = [
            r.statute_id,
            r.act_type,
            r.year,
            r.n_effects,
            r.n_effect_feed_pages or r.n_effects,
            r.n_effect_rows,
            r.effect_feed_rejection_count,
            json.dumps(r.effect_feed_rejection_rule_counts, sort_keys=True),
            r.effect_feed_observation_count,
            json.dumps(r.effect_feed_observation_rule_counts, sort_keys=True),
            r.effect_feed_count_error,
            r.bench_exception_count,
            json.dumps(r.bench_exception_rule_counts, sort_keys=True),
            json.dumps(list(r.bench_exception_observations), sort_keys=True),
            r.source_parse_rejection_count,
            json.dumps(r.source_parse_rejection_rule_counts, sort_keys=True),
            r.source_parse_observation_count,
            json.dumps(r.source_parse_observation_rule_counts, sort_keys=True),
            json.dumps(r.effect_source_pathology_counts, sort_keys=True),
            json.dumps(r.manual_compile_status_counts, sort_keys=True),
            json.dumps(r.manual_compile_rule_counts, sort_keys=True),
            r.source_acquisition_observation_count,
            json.dumps(r.source_acquisition_observation_rule_counts, sort_keys=True),
            r.source_acquisition_rejection_count,
            json.dumps(r.source_acquisition_rejection_rule_counts, sort_keys=True),
            r.enacted_source_status,
            r.oracle_source_status,
            r.enacted_source_size,
            r.oracle_source_size,
            r.enacted_source_sha256,
            r.oracle_source_sha256,
            r.enacted_source_url,
            r.oracle_source_url,
            r.n_enacted_eids,
            r.n_oracle_eids,
            r.n_common,
            f"{primary_score:.4f}",
            f"{r.score:.4f}",
            r.n_commenced_eids,
            r.bench_status,
            r.error,
            r.comparison_class,
            "1" if r.core_benchmark else "0",
            f"{r.duration_s:.3f}",
            r.process_maxrss_kb,
            *_phase_timing_csv_values(r),
        ]
    else:
        row = [
            r.statute_id,
            r.act_type,
            r.year,
            r.n_effects,
            r.n_effect_feed_pages or r.n_effects,
            r.n_effect_rows,
            r.effect_feed_rejection_count,
            json.dumps(r.effect_feed_rejection_rule_counts, sort_keys=True),
            r.effect_feed_observation_count,
            json.dumps(r.effect_feed_observation_rule_counts, sort_keys=True),
            r.effect_feed_count_error,
            r.bench_exception_count,
            json.dumps(r.bench_exception_rule_counts, sort_keys=True),
            json.dumps(list(r.bench_exception_observations), sort_keys=True),
            r.source_parse_rejection_count,
            json.dumps(r.source_parse_rejection_rule_counts, sort_keys=True),
            r.source_parse_observation_count,
            json.dumps(r.source_parse_observation_rule_counts, sort_keys=True),
            json.dumps(r.effect_source_pathology_counts, sort_keys=True),
            json.dumps(r.manual_compile_status_counts, sort_keys=True),
            json.dumps(r.manual_compile_rule_counts, sort_keys=True),
            r.source_acquisition_observation_count,
            json.dumps(r.source_acquisition_observation_rule_counts, sort_keys=True),
            r.source_acquisition_rejection_count,
            json.dumps(r.source_acquisition_rejection_rule_counts, sort_keys=True),
            r.enacted_source_status,
            r.oracle_source_status,
            r.enacted_source_size,
            r.oracle_source_size,
            r.enacted_source_sha256,
            r.oracle_source_sha256,
            r.enacted_source_url,
            r.oracle_source_url,
            r.n_enacted_eids,
            r.n_oracle_eids,
            r.n_common,
            f"{r.score:.4f}",
            r.bench_status,
            r.error,
            r.comparison_class,
            "1" if r.core_benchmark else "0",
            f"{r.duration_s:.3f}",
            r.process_maxrss_kb,
            *_phase_timing_csv_values(r),
        ]
    if has_replay:
        if has_commencement:
            row += [
                r.n_replayed_eids,
                r.n_replay_common,
                f"{r.replay_score:.4f}" if r.replay_score >= 0.0 else "",
                f"{r.replay_commencement_score:.4f}" if r.replay_commencement_score >= 0.0 else "",
                r.n_ops,
                r.replay_error,
                r.replay_adjudication_count,
                json.dumps(r.replay_adjudication_kind_counts, sort_keys=True),
                r.uk_residual_claim_tier,
                r.uk_residual_claim_kind,
                r.uk_residual_claim_comparison_class,
                "1" if r.uk_residual_claim_core_comparison else "0",
                r.uk_residual_only_in_replayed_count,
                r.uk_residual_only_in_oracle_count,
                r.uk_residual_section_claim_count,
                "1" if r.uk_residual_section_claim_emitted else "0",
                r.oracle_alignment_changed_count,
                r.oracle_alignment_oracle_assigned_count,
                r.oracle_alignment_local_fallback_count,
                r.oracle_alignment_transparent_wrapper_cleared_count,
                r.oracle_alignment_before_node_count,
                r.oracle_alignment_after_node_count,
                "1" if r.oracle_alignment_node_count_mismatch else "0",
                json.dumps(r.oracle_alignment_match_method_counts, sort_keys=True),
                "1" if r.uk_metadata_backfill_enabled else "0",
                "1" if r.uk_oracle_alignment_enabled else "0",
                "1" if r.uk_metadata_only_effects_enabled else "0",
                r.uk_applicability_mode,
                r.uk_authority_mode,
                r.uk_source_purity_lane,
                "1" if r.uk_source_semantics_clean else "0",
                "1" if r.uk_source_first_candidate else "0",
                json.dumps(list(r.uk_source_first_candidate_reasons), sort_keys=True),
                r.uk_authority_observation_count,
                json.dumps(r.uk_authority_observation_rule_counts, sort_keys=True),
                r.uk_authority_rejection_count,
                json.dumps(r.uk_authority_rejection_rule_counts, sort_keys=True),
                r.lowering_observation_count,
                json.dumps(r.lowering_observation_rule_counts, sort_keys=True),
                r.lowering_rejection_count,
                json.dumps(r.lowering_rejection_rule_counts, sort_keys=True),
                r.blocking_lowering_rejection_count,
                json.dumps(r.blocking_lowering_rejection_rule_counts, sort_keys=True),
            ]
        else:
            row += [
                r.n_replayed_eids,
                r.n_replay_common,
                f"{r.replay_score:.4f}" if r.replay_score >= 0.0 else "",
                r.n_ops,
                r.replay_error,
                r.replay_adjudication_count,
                json.dumps(r.replay_adjudication_kind_counts, sort_keys=True),
                r.uk_residual_claim_tier,
                r.uk_residual_claim_kind,
                r.uk_residual_claim_comparison_class,
                "1" if r.uk_residual_claim_core_comparison else "0",
                r.uk_residual_only_in_replayed_count,
                r.uk_residual_only_in_oracle_count,
                r.uk_residual_section_claim_count,
                "1" if r.uk_residual_section_claim_emitted else "0",
                r.oracle_alignment_changed_count,
                r.oracle_alignment_oracle_assigned_count,
                r.oracle_alignment_local_fallback_count,
                r.oracle_alignment_transparent_wrapper_cleared_count,
                r.oracle_alignment_before_node_count,
                r.oracle_alignment_after_node_count,
                "1" if r.oracle_alignment_node_count_mismatch else "0",
                json.dumps(r.oracle_alignment_match_method_counts, sort_keys=True),
                "1" if r.uk_metadata_backfill_enabled else "0",
                "1" if r.uk_oracle_alignment_enabled else "0",
                "1" if r.uk_metadata_only_effects_enabled else "0",
                r.uk_applicability_mode,
                r.uk_authority_mode,
                r.uk_source_purity_lane,
                "1" if r.uk_source_semantics_clean else "0",
                "1" if r.uk_source_first_candidate else "0",
                json.dumps(list(r.uk_source_first_candidate_reasons), sort_keys=True),
                r.uk_authority_observation_count,
                json.dumps(r.uk_authority_observation_rule_counts, sort_keys=True),
                r.uk_authority_rejection_count,
                json.dumps(r.uk_authority_rejection_rule_counts, sort_keys=True),
                r.lowering_observation_count,
                json.dumps(r.lowering_observation_rule_counts, sort_keys=True),
                r.lowering_rejection_count,
                json.dumps(r.lowering_rejection_rule_counts, sort_keys=True),
                r.blocking_lowering_rejection_count,
                json.dumps(r.blocking_lowering_rejection_rule_counts, sort_keys=True),
            ]
    if has_commencement_error:
        row += [r.commencement_error]
    if has_text:
        row += [
            f"{r.text_score:.4f}" if r.text_score >= 0.0 else "",
            r.n_text_compared,
            f"{r.replay_text_score:.4f}" if r.replay_text_score >= 0.0 else "",
        ]
    return row


def _get_score_witness_dict_rows(r: _BenchResult, label: str) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for witness in r.score_witness_rows:
        left_label, right_label = _score_witness_labels(witness.comparison_scope)
        rows.append({
            "schema": _SCORE_WITNESS_SCHEMA,
            "label": label,
            "statute_id": r.statute_id,
            "comparison_scope": witness.comparison_scope,
            "score_formula": _SCORE_WITNESS_FORMULA,
            "left_label": left_label,
            "right_label": right_label,
            "side": witness.side,
            "eid": witness.eid,
            "rank": witness.rank,
            "category_total": witness.category_total,
            "sample_limit": witness.sample_limit,
            "truncated": "1" if witness.truncated else "0",
            "left_count": witness.left_count,
            "right_count": witness.right_count,
            "common_count": witness.common_count,
            "score_value": f"{witness.score_value:.4f}",
            "comparison_class": r.comparison_class,
            "core_benchmark": "1" if r.core_benchmark else "0",
            "enacted_source_status": r.enacted_source_status,
            "oracle_source_status": r.oracle_source_status,
            "enacted_source_size": r.enacted_source_size,
            "oracle_source_size": r.oracle_source_size,
            "enacted_source_sha256": r.enacted_source_sha256,
            "oracle_source_sha256": r.oracle_source_sha256,
            "enacted_source_url": r.enacted_source_url,
            "oracle_source_url": r.oracle_source_url,
            "uk_metadata_backfill_enabled": (
                "1" if r.uk_metadata_backfill_enabled else "0"
            ),
            "uk_oracle_alignment_enabled": "1" if r.uk_oracle_alignment_enabled else "0",
            "uk_metadata_only_effects_enabled": (
                "1" if r.uk_metadata_only_effects_enabled else "0"
            ),
            "uk_applicability_mode": r.uk_applicability_mode,
            "uk_authority_mode": r.uk_authority_mode,
        })
    return rows


def _run_bench_parallel_entries(
    entries: Sequence[dict[str, Any]],
    archive: Farchive,
    *,
    do_replay: bool,
    repo_root: Path | None,
    workers: int,
    do_commencement: bool,
    allow_metadata_backfill: bool,
    allow_oracle_alignment: bool,
    applicability_mode: str,
    authority_mode: str,
    allow_metadata_only_effects: bool,
    score_text: bool,
    record_replay_subphases: bool,
    require_effect_accounting: bool,
    worker_max_tasks_per_child: int | None,
    progress_start: Callable[[int, int, Mapping[str, object]], None] | None = None,
    progress_start_offset: int = 0,
    progress_total: int | None = None,
) -> Generator[_BenchResult]:
    from concurrent.futures import Future, ProcessPoolExecutor, as_completed

    worker_config = (
        str(archive._db_path),
        do_replay,
        str(repo_root) if repo_root is not None else "",
        do_commencement,
        allow_metadata_backfill,
        allow_oracle_alignment,
        applicability_mode,
        authority_mode,
        allow_metadata_only_effects,
        score_text,
        record_replay_subphases,
        require_effect_accounting,
    )
    # Always pass the initializer so worker config survives forkserver/spawn
    # re-import (the start method on this host is forkserver on py3.14, which
    # re-imports the module in each worker and resets module globals — relying
    # on fork-inherited values is not safe; #210 / #223).
    pool_kwargs: dict[str, Any] = {
        "max_workers": workers,
        "initializer": _configure_uk_bench_worker,
        "initargs": worker_config,
    }
    if worker_max_tasks_per_child is not None:
        pool_kwargs["max_tasks_per_child"] = worker_max_tasks_per_child
    pool = ProcessPoolExecutor(**pool_kwargs)

    with pool:
        future_to_entry: dict[Future[_BenchResult], dict[str, Any]] = {}
        submission_order = sorted(
            entries,
            key=_uk_bench_parallel_submission_cost,
            reverse=True,
        )
        next_submission = 0
        max_in_flight = max(1, workers * 2)

        def _submit_next() -> _BenchResult | None:
            nonlocal next_submission
            if next_submission >= len(submission_order):
                return None
            entry = submission_order[next_submission]
            next_submission += 1
            if progress_start is not None:
                progress_start(
                    progress_start_offset + next_submission,
                    progress_total if progress_total is not None else len(submission_order),
                    entry,
                )
            try:
                future_to_entry[pool.submit(_score_statute_worker, entry)] = entry
            # lawvm-failloud: typed submit result preserves the worker failure.
            except Exception as exc:
                return _bench_exception_result(
                    entry,
                    exc,
                    allow_metadata_backfill=allow_metadata_backfill,
                    allow_oracle_alignment=allow_oracle_alignment,
                    applicability_mode=applicability_mode,
                    authority_mode=authority_mode,
                    allow_metadata_only_effects=allow_metadata_only_effects,
                )
            return None

        while next_submission < len(submission_order) and len(future_to_entry) < max_in_flight:
            submit_error = _submit_next()
            if submit_error is not None:
                yield submit_error

        while future_to_entry:
            completed_iter = iter(as_completed(future_to_entry))
            try:
                future = next(completed_iter)
            except StopIteration:
                break
            # Pop before calling result(): completed futures retain their
            # returned _BenchResult, so keeping them in this dict defeats
            # streaming and can exhaust memory on full-corpus local Linux environment runs.
            entry = future_to_entry.pop(future)
            try:
                r = future.result()
            # lawvm-failloud: typed future result preserves the worker failure.
            except Exception as exc:
                r = _bench_exception_result(
                    entry,
                    exc,
                    allow_metadata_backfill=allow_metadata_backfill,
                    allow_oracle_alignment=allow_oracle_alignment,
                    applicability_mode=applicability_mode,
                    authority_mode=authority_mode,
                    allow_metadata_only_effects=allow_metadata_only_effects,
                )
            yield r
            while next_submission < len(submission_order) and len(future_to_entry) < max_in_flight:
                submit_error = _submit_next()
                if submit_error is not None:
                    yield submit_error


def _run_bench(
    corpus: list[dict[str, Any]],
    archive: Farchive,
    do_replay: bool = False,
    repo_root: Path | None = None,
    workers: int = 1,
    do_commencement: bool = False,
    allow_metadata_backfill: bool = True,
    allow_oracle_alignment: bool = True,
    applicability_mode: str = "effective_date_plus_feed_applied",
    authority_mode: str = "current_mixed",
    allow_metadata_only_effects: bool = True,
    score_text: bool = True,
    record_replay_subphases: bool = False,
    require_effect_accounting: bool = False,
    worker_max_tasks_per_child: int | None = None,
    progress_start: Callable[[int, int, Mapping[str, object]], None] | None = None,
) -> Generator[_BenchResult]:
    if workers > 1 or worker_max_tasks_per_child is not None:
        ordinary_corpus = list(corpus)
        heavy_corpus: list[dict[str, object]] = []
        if do_replay and workers > 1:
            ordinary_corpus, heavy_corpus = _partition_uk_replay_heavy_entries(corpus)
        if ordinary_corpus:
            yield from _run_bench_parallel_entries(
                ordinary_corpus,
                archive,
                do_replay=do_replay,
                repo_root=repo_root,
                workers=workers,
                do_commencement=do_commencement,
                allow_metadata_backfill=allow_metadata_backfill,
                allow_oracle_alignment=allow_oracle_alignment,
                applicability_mode=applicability_mode,
                authority_mode=authority_mode,
                allow_metadata_only_effects=allow_metadata_only_effects,
                score_text=score_text,
                record_replay_subphases=record_replay_subphases,
                require_effect_accounting=require_effect_accounting,
                worker_max_tasks_per_child=worker_max_tasks_per_child,
                progress_start=progress_start,
                progress_start_offset=0,
                progress_total=len(corpus),
            )
        if heavy_corpus:
            yield from _run_bench_parallel_entries(
                heavy_corpus,
                archive,
                do_replay=do_replay,
                repo_root=repo_root,
                workers=1,
                do_commencement=do_commencement,
                allow_metadata_backfill=allow_metadata_backfill,
                allow_oracle_alignment=allow_oracle_alignment,
                applicability_mode=applicability_mode,
                authority_mode=authority_mode,
                allow_metadata_only_effects=allow_metadata_only_effects,
                score_text=score_text,
                record_replay_subphases=record_replay_subphases,
                require_effect_accounting=require_effect_accounting,
                worker_max_tasks_per_child=1,
                progress_start=progress_start,
                progress_start_offset=len(ordinary_corpus),
                progress_total=len(corpus),
            )
        return

    # Sequential fallback.
    total = len(corpus)
    for i, entry in enumerate(corpus, start=1):
        if progress_start is not None:
            progress_start(i, total, entry)
        row_t0 = time.perf_counter()
        try:
            r = _score_statute(
                entry,
                archive,
                do_replay=do_replay,
                repo_root=repo_root,
                do_commencement=do_commencement,
                allow_metadata_backfill=allow_metadata_backfill,
                allow_oracle_alignment=allow_oracle_alignment,
                applicability_mode=applicability_mode,
                authority_mode=authority_mode,
                allow_metadata_only_effects=allow_metadata_only_effects,
                score_text=score_text,
                record_replay_subphases=record_replay_subphases,
                require_effect_accounting=require_effect_accounting,
            )
        # lawvm-failloud: typed sequential result preserves the worker failure.
        except Exception as exc:
            r = _bench_exception_result(
                entry,
                exc,
                allow_metadata_backfill=allow_metadata_backfill,
                allow_oracle_alignment=allow_oracle_alignment,
                applicability_mode=applicability_mode,
                authority_mode=authority_mode,
                allow_metadata_only_effects=allow_metadata_only_effects,
            )
        r.duration_s = time.perf_counter() - row_t0
        r.process_maxrss_kb = _process_maxrss_kb()
        yield r


# ---------------------------------------------------------------------------
# Reporting
# ---------------------------------------------------------------------------


def _compact_rule_counts(counts: dict[str, int]) -> str:
    if not counts:
        return "none"
    return ",".join(f"{rule_id}:{counts[rule_id]}" for rule_id in sorted(counts))


def _replay_adjudication_bucket_counts(
    kind_counts: dict[str, int] | Counter[str],
) -> Counter[str]:
    bucket_counts: Counter[str] = Counter()
    for kind, count in kind_counts.items():
        bucket_counts[classify_uk_replay_adjudication_bucket(str(kind))] += int(count)
    return bucket_counts


_UK_SOURCE_BACKED_RENUMBER_RULE_IDS = frozenset(
    {
        "uk_effect_metadata_sibling_renumber_lowered",
        "uk_effect_source_text_renumber_destination_corrected",
    }
)


def _uk_address_string_to_compare_eid(address: str) -> str:
    path: list[tuple[str, str]] = []
    for segment in str(address or "").split("/"):
        if not segment or ":" not in segment:
            return ""
        kind, label = segment.split(":", 1)
        kind = kind.strip()
        label = label.strip()
        if not kind:
            return ""
        path.append((kind, label))
    if not path:
        return ""
    return _fallback_target_eid(LegalAddress(path=tuple(path), special=None))


def _source_backed_renumber_residual_kind(
    *,
    only_in_replayed: set[str],
    only_in_oracle: set[str],
    lowering_observations: Sequence[dict[str, Any]],
) -> str:
    if not only_in_oracle:
        return ""
    for observation in lowering_observations:
        if str(observation.get("rule_id") or "") not in _UK_SOURCE_BACKED_RENUMBER_RULE_IDS:
            continue
        source_eid = _uk_address_string_to_compare_eid(str(observation.get("source_target") or ""))
        if not source_eid or source_eid not in only_in_oracle:
            continue
        if only_in_replayed:
            return "uk_source_backed_renumber_oracle_branch_mixed_residual_eids"
        return "uk_source_backed_renumber_oracle_only_residual_eids"
    return ""


def _classify_uk_residual_claim_for_bench(
    *,
    comparison_class: str,
    only_in_replayed: set[str],
    only_in_oracle: set[str],
    replay_adjudication_kind_counts: dict[str, int],
    lowering_observations: Sequence[dict[str, Any]] = (),
) -> _ResidualClaimClassification:
    """Classify replay residuals for bench reporting without changing scoring."""
    if not comparison_class:
        return _ResidualClaimClassification(
            tier="UNRESOLVED",
            kind="not_run",
            section_claim_count=0,
        )
    if not is_core_uk_comparison(comparison_class):
        return _ResidualClaimClassification(
            tier="UNRESOLVED",
            kind=comparison_class,
            section_claim_count=0,
        )
    adjudication_kinds = tuple(
        kind for kind, count in replay_adjudication_kind_counts.items() if int(count) > 0
    )
    if only_in_replayed or only_in_oracle or adjudication_kinds:
        tier, kind = classify_uk_replay_residual(
            only_in_replayed=only_in_replayed,
            only_in_oracle=only_in_oracle,
            adjudication_kinds=adjudication_kinds,
        )
        if tier != "PROVED_REPLAY_BUG":
            source_backed_kind = _source_backed_renumber_residual_kind(
                only_in_replayed=only_in_replayed,
                only_in_oracle=only_in_oracle,
                lowering_observations=lowering_observations,
            )
            if source_backed_kind:
                return _ResidualClaimClassification(
                    tier="UNRESOLVED",
                    kind=source_backed_kind,
                    section_claim_count=0,
                )
        return _ResidualClaimClassification(
            tier=tier,
            kind=kind,
            section_claim_count=1 if tier == "PROVED_REPLAY_BUG" else 0,
        )
    return _ResidualClaimClassification(
        tier="UNRESOLVED",
        kind="no_strong_claim",
        section_claim_count=0,
    )


_UK_REPLAY_TEXT_PATCH_PREIMAGE_FRONTIER_KINDS = frozenset(
    {
        "uk_replay_heading_text_preimage_gap",
        "uk_replay_text_insert_anchor_preimage_gap",
        "uk_replay_text_monetary_amount_preimage_gap",
        "uk_replay_text_parenthetical_omission_preimage_gap",
        "uk_replay_text_patch_preimage_drift",
        "uk_replay_text_patch_preimage_drift_multi_prior_same_target",
    }
)
_UK_MANUAL_TEXT_PATCH_PREIMAGE_CHAIN_GAP_RULE_ID = (
    "uk_manual_frontier_text_patch_preimage_chain_gap"
)
_UK_MANUAL_TEXT_PATCH_PREIMAGE_CHAIN_GAP_REASON = (
    "Replay proved that the compiled text patch's quoted preimage is absent at "
    "apply time; acquire or prove the missing intermediate source chain before "
    "treating this row as deterministic frontend support."
)
_UK_MANUAL_TEXT_PATCH_PREIMAGE_AUTHORIZATION_RECONCILED_RULE_ID = (
    "uk_manual_frontier_preimage_gap_authorization_reconciled"
)


def _apply_replay_preimage_frontier_to_effect_diagnostics(
    effect_diagnostics: list[dict[str, Any]],
    replay_adjudication_records: Iterable[dict[str, Any]],
) -> None:
    """Align bench manual-frontier diagnostics with replay preimage evidence.

    Compile-time manual-frontier classification cannot see the live replay
    state. If replay later proves an exact text-patch preimage gap for the
    same effect/op ID, the row is not deterministic support; it is a visible
    source-chain frontier.
    """
    preimage_gap_by_op_id = {
        str(record.get("op_id") or ""): str(record.get("kind") or "")
        for record in replay_adjudication_records
        if str(record.get("kind") or "") in _UK_REPLAY_TEXT_PATCH_PREIMAGE_FRONTIER_KINDS
        and str(record.get("op_id") or "")
    }
    if not preimage_gap_by_op_id:
        return
    for row in effect_diagnostics:
        if row.get("rule_id") != "uk_manual_compile_frontier_classified":
            continue
        effect_id = str(row.get("effect_id") or "")
        replay_kind = preimage_gap_by_op_id.get(effect_id)
        if not replay_kind:
            continue
        row["manual_compile_status"] = "source_insufficient"
        row["manual_compile_rule_id"] = _UK_MANUAL_TEXT_PATCH_PREIMAGE_CHAIN_GAP_RULE_ID
        row["manual_compile_reason"] = _UK_MANUAL_TEXT_PATCH_PREIMAGE_CHAIN_GAP_REASON
        row["replay_adjudication_kind"] = replay_kind

        # Replay evidence is a later proof boundary than compile-time
        # classification.  Keep every authorization projection monotone with
        # that new evidence: a row that is now source-insufficient cannot leave
        # an earlier ``effect_execution_authorization=True`` packet behind.
        # Rebuild the typed packet through the same owner used by lowering
        # rather than hand-editing only one status field.
        from lawvm.uk_legislation.execution_authorization import (
            uk_execution_authorization_from_manual_frontier,
        )

        authorization = uk_execution_authorization_from_manual_frontier(
            manual_compile_status="source_insufficient",
            manual_compile_rule_id=_UK_MANUAL_TEXT_PATCH_PREIMAGE_CHAIN_GAP_RULE_ID,
            owner_phase=str(row.get("owner_phase") or "canonical_op_compilation"),
            strict_disposition=str(row.get("strict_disposition") or "record"),
            quirks_disposition=row.get("quirks_disposition", "record"),
            validator_status=str(row.get("validator_status") or ""),
        ).to_dict()
        row["execution_authorization"] = authorization
        row["assessment_verdict"] = authorization["assessment_verdict"]
        row["executable"] = False
        row["effect_execution_authorization"] = False
        row["authorization_status"] = authorization["authorization_status"]
        row["authorization_rule_id"] = authorization["authorization_rule_id"]
        row["required_proofs"] = authorization["required_proofs"]
        row["safe_default"] = authorization["safe_default"]
        row["forbidden_shortcuts"] = authorization["forbidden_shortcuts"]
        row["validator_status"] = authorization["validator_status"]
        row["authorization_reconciliation_rule_id"] = (
            _UK_MANUAL_TEXT_PATCH_PREIMAGE_AUTHORIZATION_RECONCILED_RULE_ID
        )
        row["authorization_reconciliation_reason"] = (
            "Replay preimage evidence downgraded the compile-time authorization "
            "to source_insufficient; all authorization projections were rebuilt."
        )

        # Some callers already carry a projected frontier work item.  Update it
        # in place as well; do not let a nested projection retain stale replay
        # authority after the owning diagnostic has been downgraded.
        frontier_work_item = row.get("frontier_work_item")
        if isinstance(frontier_work_item, dict):
            frontier_work_item["assessment_verdict"] = authorization["assessment_verdict"]
            frontier_work_item["executable"] = False
            frontier_work_item["effect_execution_authorization"] = False
            frontier_work_item["authorization_status"] = authorization[
                "authorization_status"
            ]
            frontier_work_item["required_proofs"] = authorization["required_proofs"]
            frontier_work_item["safe_default"] = authorization["safe_default"]
            frontier_work_item["forbidden_shortcuts"] = authorization[
                "forbidden_shortcuts"
            ]
            detail = frontier_work_item.get("detail")
            if isinstance(detail, dict):
                detail["execution_authorization"] = authorization


def _bench_row_evidence_context(result: _BenchResult) -> str:
    regime = (
        f"metadata_backfill={int(result.uk_metadata_backfill_enabled)}"
        f";oracle_alignment={int(result.uk_oracle_alignment_enabled)}"
        f";metadata_only_effects={int(result.uk_metadata_only_effects_enabled)}"
        f";applicability={result.uk_applicability_mode}"
        f";authority={result.uk_authority_mode}"
    )
    source_hashes = ""
    if result.enacted_source_sha256 or result.oracle_source_sha256:
        source_hashes = (
            f"source_hashes=enacted:{result.enacted_source_sha256 or '(none)'}"
            f"/oracle:{result.oracle_source_sha256 or '(none)'} "
        )
    return (
        f"status={result.bench_status} "
        f"class={result.comparison_class or 'unknown'} "
        f"sources=enacted:{result.enacted_source_status}/oracle:{result.oracle_source_status} "
        f"source_sizes=enacted:{result.enacted_source_size}/oracle:{result.oracle_source_size} "
        f"source_urls=enacted:{result.enacted_source_url or '(none)'}"
        f"/oracle:{result.oracle_source_url or '(none)'} "
        f"{source_hashes}"
        f"regime={regime} "
        f"duration_s={result.duration_s:.3f} "
        f"source_purity={result.uk_source_purity_lane or 'unknown'} "
        f"source_clean={int(result.uk_source_semantics_clean)} "
        f"source_first={int(result.uk_source_first_candidate)} "
        f"source_first_reasons={_compact_rule_counts(dict(Counter(result.uk_source_first_candidate_reasons)))} "
        f"ops={result.n_ops} "
        f"source_parse_observations={result.source_parse_observation_count} "
        f"source_parse_rejections={result.source_parse_rejection_count} "
        f"source_pathologies={_compact_rule_counts(result.effect_source_pathology_counts)} "
        f"manual_frontier={_compact_rule_counts(result.manual_compile_status_counts)} "
        f"source_acquisition_observations={result.source_acquisition_observation_count} "
        f"source_acquisition_rejections={result.source_acquisition_rejection_count} "
        f"bench_exceptions={result.bench_exception_count} "
        f"feed_observations={result.effect_feed_observation_count} "
        f"feed_rejections={result.effect_feed_rejection_count} "
        f"feed_count_error={int(bool(result.effect_feed_count_error))} "
        f"authority_observations={result.uk_authority_observation_count} "
        f"authority_blocking_rejections={result.uk_authority_rejection_count} "
        f"lowering_observations={result.lowering_observation_count} "
        f"lowering_rejections={result.lowering_rejection_count} "
        f"blocking_lowering={result.blocking_lowering_rejection_count} "
        f"residual_claim={result.uk_residual_claim_tier}/{result.uk_residual_claim_kind} "
        f"residual_comparison={result.uk_residual_claim_comparison_class or 'unknown'} "
        f"residual_sides=replayed:{result.uk_residual_only_in_replayed_count}"
        f"/oracle:{result.uk_residual_only_in_oracle_count} "
        f"residual_section_claims={result.uk_residual_section_claim_count} "
        f"adjudication_buckets={_compact_rule_counts(dict(_replay_adjudication_bucket_counts(result.replay_adjudication_kind_counts)))} "
        f"adjudications={result.replay_adjudication_count}"
    )


def _short_sample_value(value: object, *, limit: int = 120) -> str:
    text = " ".join(str(value or "").split())
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 1)].rstrip() + "…"


def _print_replay_adjudication_samples(
    results: Sequence[_BenchResult],
    *,
    kinds: Sequence[str],
    limit: int,
) -> None:
    requested = {str(kind or "").strip() for kind in kinds if str(kind or "").strip()}
    if not requested or limit <= 0:
        return
    samples_by_kind: dict[str, list[tuple[_BenchResult, dict[str, Any]]]] = {
        kind: [] for kind in sorted(requested)
    }
    totals: Counter[str] = Counter()
    for result in results:
        for adjudication in result.replay_adjudications:
            kind = str(adjudication.get("kind") or "")
            if kind not in requested:
                continue
            totals[kind] += 1
            if len(samples_by_kind[kind]) < limit:
                samples_by_kind[kind].append((result, adjudication))
    if not totals:
        print("  Replay adjudication samples: none for requested kinds")
        return
    print("  Replay adjudication samples:")
    for kind in sorted(requested):
        total = totals.get(kind, 0)
        if not total:
            continue
        samples = samples_by_kind[kind]
        omitted = max(0, total - len(samples))
        print(f"    {kind}: shown={len(samples)} total={total} omitted={omitted}")
        for result, adjudication in samples:
            detail = adjudication.get("detail")
            detail_map = detail if isinstance(detail, dict) else {}
            parts = [
                result.statute_id,
                f"source={adjudication.get('source_statute') or ''}",
                f"op={adjudication.get('op_id') or ''}",
            ]
            target = detail_map.get("target")
            if target:
                parts.append(f"target={target}")
            text_match = detail_map.get("text_match")
            if text_match:
                parts.append(f"text_match={_short_sample_value(text_match)}")
            replacement = detail_map.get("replacement_text")
            if replacement:
                parts.append(f"replacement={_short_sample_value(replacement)}")
            source_shape = detail_map.get("source_shape")
            if source_shape:
                parts.append(f"source_shape={source_shape}")
            print("      " + " ".join(parts))


def _print_slowest_rows(
    results: Sequence[_BenchResult] | _BenchRunAccumulator,
    *,
    has_commencement: bool,
    limit: int = 10,
) -> None:
    if isinstance(results, _BenchRunAccumulator):
        slowest = results.slowest[:limit]
    else:
        timed = [result for result in results if result.duration_s > 0.0]
        if not timed:
            return
        slowest = sorted(timed, key=lambda result: result.duration_s, reverse=True)[:limit]
    print(f"\nSlowest {len(slowest)} rows by wall time:")
    for result in slowest:
        score = _bench_primary_score(result, has_commencement=has_commencement)
        replay_score = _bench_primary_replay_score(result, has_commencement=has_commencement)
        replay_fragment = ""
        if replay_score >= 0.0:
            replay_fragment = f" replay={replay_score:.1%}"
        print(
            f"  {result.statute_id:<30} {result.duration_s:7.2f}s "
            f"score={score:.1%}{replay_fragment} "
            f"ops={result.n_ops:5d} "
            f"effect_rows={result.n_effect_rows:5d} "
            f"effect_pages={(result.n_effect_feed_pages or result.n_effects):5d} "
            f"source_mb={(result.enacted_source_size + result.oracle_source_size) / 1_000_000:.1f} "
            f"rss_mb={result.process_maxrss_kb / 1024:.0f} "
            f"class={result.comparison_class or 'unknown'} "
            f"status={result.bench_status}"
        )


def _print_highest_rss_rows(
    results: Sequence[_BenchResult] | _BenchRunAccumulator,
    *,
    has_commencement: bool,
    limit: int = 10,
) -> None:
    if isinstance(results, _BenchRunAccumulator):
        rows = results.highest_rss[:limit]
    else:
        measured = [result for result in results if result.process_maxrss_kb > 0]
        if not measured:
            return
        rows = sorted(measured, key=lambda result: result.process_maxrss_kb, reverse=True)[:limit]
    if not rows:
        return
    print(f"\nRows after highest {len(rows)} process max RSS observations:")
    for result in rows:
        score = _bench_primary_score(result, has_commencement=has_commencement)
        replay_score = _bench_primary_replay_score(result, has_commencement=has_commencement)
        replay_fragment = ""
        if replay_score >= 0.0:
            replay_fragment = f" replay={replay_score:.1%}"
        print(
            f"  {result.statute_id:<30} "
            f"rss_mb={result.process_maxrss_kb / 1024:.0f} "
            f"score={score:.1%}{replay_fragment} "
            f"wall={result.duration_s:.2f}s "
            f"ops={result.n_ops:5d} "
            f"effect_rows={result.n_effect_rows:5d} "
            f"source_mb={(result.enacted_source_size + result.oracle_source_size) / 1_000_000:.1f} "
            f"class={result.comparison_class or 'unknown'} "
            f"status={result.bench_status}"
        )


def _print_phase_timing_rows(
    results: Sequence[_BenchResult] | _BenchRunAccumulator,
    *,
    limit: int = 10,
) -> None:
    if isinstance(results, _BenchRunAccumulator):
        acc = results
    else:
        acc = _BenchRunAccumulator(has_commencement=False)
        for r in results:
            acc.feed(r)

    if acc.timed_count == 0:
        print("\nNo measured phase timings available in this run.")
        return

    top_phase_text = " ".join(
        f"{name}={seconds:.2f}s"
        for name, seconds in acc.phase_totals.most_common(8)
        if seconds > 0.001
    )
    print("\nPhase timing totals:")
    print(
        f"  rows={acc.timed_count} measured={acc.measured_total:.2f}s "
        f"row={acc.row_total:.2f}s"
    )
    if top_phase_text:
        print(f"  phases: {top_phase_text}")

    slowest_rows = acc.slowest_phase_time[:limit]
    print(f"\nSlowest {len(slowest_rows)} rows by measured phase time:")
    for result in slowest_rows:
        total = sum(result.phase_timings.values())
        phases = sorted(
            result.phase_timings.items(),
            key=lambda item: item[1],
            reverse=True,
        )
        phase_text = " ".join(
            f"{name}={seconds:.2f}s"
            for name, seconds in phases[:6]
            if seconds > 0.001
        )
        print(
            f"  {result.statute_id:<30} measured={total:7.2f}s "
            f"row={result.duration_s:7.2f}s ops={result.n_ops:5d} {phase_text}"
        )


def _phase_timing_csv_values(result: _BenchResult) -> list[str]:
    phase_timings = result.phase_timings
    total = sum(phase_timings.values())
    values = [f"{total:.3f}" if total > 0.0 else ""]
    values.extend(
        f"{phase_timings[key]:.3f}" if key in phase_timings else ""
        for key in _PHASE_TIMING_KEYS
    )
    return values


def _load_phase_timings(row: Mapping[str, str]) -> dict[str, float]:
    phase_timings: dict[str, float] = {}
    for key in _PHASE_TIMING_KEYS:
        raw_value = row.get(f"phase_{key}_s", "")
        if not raw_value:
            continue
        seconds = float(raw_value)
        if seconds > 0.0:
            phase_timings[key] = seconds
    return phase_timings


def _print_report_legend(acc: "_BenchRunAccumulator") -> None:
    """Self-documenting legend so every printed number names its four axes.

    The summary overloads four orthogonal axes; without this legend a reader
    cannot tell what (e.g.) "unfiltered" means or that the headline EID score is
    structural coverage rather than text fidelity.
    """
    has_commencement = len(acc.commencement_scores) > 0
    has_replay = acc.replayed_count > 0
    print("\nHow to read this report (four orthogonal axes):")
    print(
        "  - Run mode:    enacted-baseline (ops=0, measures how AMENDED an act is — NOT fidelity)"
        " vs replay (applies amendments; this is the fidelity lane)"
    )
    print(
        "  - Metric:      EID score = STRUCTURAL COVERAGE (are all provisions present?, Jaccard over eIds)."
        "  Text similarity = a SEPARATE Levenshtein lane over common eIds only (blind to missing provisions)."
    )
    print(
        "  - Lens:        commenced/in-force = in-force provisions only (the headline lens)."
        "  unfiltered = ALL provisions incl. not-yet-commenced (temporal noise → lower; diagnostic only)."
    )
    if has_replay:
        print(f"  - Replay regime: {_replay_regime_label(acc)}")
    if has_replay and has_commencement:
        print(
            "  PRIMARY FIDELITY FIGURE = Replay (commenced) Replayed avg, below."
            "  The enacted-baseline EID score measures amendment volume, not fidelity."
        )
    elif has_replay:
        print(
            "  PRIMARY FIDELITY FIGURE = Replay Replayed avg, below."
            "  The enacted-baseline EID score measures amendment volume, not fidelity."
        )
    else:
        print("  The numbers below measure the enacted baseline. No replay scores are available.")


def _print_report(
    results: list[_BenchResult] | _BenchRunAccumulator,
    label: str,
    *,
    replay_adjudication_sample_kinds: Sequence[str] = (),
    replay_adjudication_sample_limit: int = 5,
    summary_only: bool = False,
) -> None:
    if isinstance(results, _BenchRunAccumulator):
        acc = results
    else:
        acc = _BenchRunAccumulator(
            has_commencement=(
                not any(r.manifest_outcome is not None for r in results)
                and any(r.commencement_score >= 0.0 for r in results if r.bench_status == "OK" and r.n_oracle_eids > 0)
            ),
            replay_adjudication_sample_kinds=replay_adjudication_sample_kinds,
            replay_adjudication_sample_limit=replay_adjudication_sample_limit,
        )
        for r in results:
            acc.feed(r)

    def _source_line(r: _BenchResult) -> str:
        source_hashes = ""
        if r.enacted_source_sha256 or r.oracle_source_sha256:
            source_hashes = (
                f" hashes=enacted:{r.enacted_source_sha256 or '(none)'}"
                f" oracle:{r.oracle_source_sha256 or '(none)'}"
            )
        return (
            f"    sources: enacted={r.enacted_source_status} ({r.enacted_source_size} bytes) "
            f"url={r.enacted_source_url or '(none)'} "
            f"oracle={r.oracle_source_status} ({r.oracle_source_size} bytes) "
            f"url={r.oracle_source_url or '(none)'}"
            f"{source_hashes}"
        )

    all_rows_are_replayed = acc.replayed_count == acc.total_count

    print(f"\n=== UK Bench: {label} ===")
    print(
        f"Total: {acc.total_count}, Scored OK: {acc.ok_count}, "
        f"Source-unavailable: {len(acc.no_oracle_rows)}, Errors: {len(acc.error_rows)}"
    )
    if acc.row_status_counts.get("OK", 0) != acc.ok_count:
        print(f"Status OK rows: {acc.row_status_counts.get('OK', 0)}")
    print(f"Row statuses: {dict(sorted(acc.row_status_counts.items()))}")
    print(f"Comparison classes: {dict(sorted(acc.comparison_class_counts.items()))}")
    print(f"Core benchmark rows: {acc.core_count}")
    noncore_count = acc.total_count - acc.core_count
    print(f"Non-core/evidence rows: {noncore_count}")
    if acc.noncore_all_comparison_class_counts:
        print(
            "Non-core/evidence classes: "
            + ", ".join(
                f"{k}={v}" for k, v in sorted(acc.noncore_all_comparison_class_counts.items())
            )
        )
    if acc.replayed_count > 0:
        print(f"Score mode: enacted baseline + replay ({acc.replayed_count} replayed rows)")
    else:
        print("Score mode: enacted baseline only (no replay scores available)")
    print(
        "Source status: "
        f"enacted={dict(sorted(acc.enacted_source_counts.items()))} "
        f"oracle={dict(sorted(acc.oracle_source_counts.items()))}"
    )
    _print_report_legend(acc)
    if summary_only:
        _print_summary_only_report(acc)
        return
    if acc.source_parse_observation_rows:
        print(
            f"Source parse observations: rows={acc.source_parse_observation_rows} "
            f"total={acc.source_parse_observations_total}"
        )
        if acc.source_parse_observation_rule_counts:
            print(
                "Source parse observation rules: "
                + ", ".join(
                    f"{rule_id}={count}"
                    for rule_id, count in sorted(acc.source_parse_observation_rule_counts.items())
                )
            )
    if acc.source_parse_rejection_rows:
        print(
            f"Source parse blocking rejections: rows={acc.source_parse_rejection_rows} "
            f"total={acc.source_parse_rejections_total}"
        )
        if acc.source_parse_rejection_rule_counts:
            print(
                "Source parse rejection rules: "
                + ", ".join(
                    f"{rule_id}={count}"
                    for rule_id, count in sorted(acc.source_parse_rejection_rule_counts.items())
                )
            )
    if acc.bench_exception_rows:
        print(
            f"Bench exceptions: rows={acc.bench_exception_rows} "
            f"total={acc.bench_exceptions_total}"
        )
        if acc.bench_exception_rule_counts:
            print(
                "Bench exception rules: "
                + ", ".join(
                    f"{rule_id}={count}"
                    for rule_id, count in sorted(acc.bench_exception_rule_counts.items())
                )
            )
    if acc.effect_feed_count_error_rows:
        print(f"Effect-feed count errors: rows={len(acc.effect_feed_count_error_rows)}")
        for r in acc.effect_feed_count_error_rows[:10]:
            print(f"  {r.statute_id}: {r.effect_feed_count_error}")
    if acc.effect_feed_observation_rows:
        print(
            f"Effect-feed observations: rows={acc.effect_feed_observation_rows} "
            f"total={acc.effect_feed_observations_total}"
        )
        if acc.effect_feed_observation_rule_counts:
            print(
                "Effect-feed observation rules: "
                + ", ".join(
                    f"{rule_id}={count}"
                    for rule_id, count in sorted(acc.effect_feed_observation_rule_counts.items())
                )
            )
    if acc.effect_feed_rejection_rows:
        print(
            f"Effect-feed blocking rejections: rows={acc.effect_feed_rejection_rows} "
            f"total={acc.effect_feed_rejections_total}"
        )
        if acc.effect_feed_rejection_rule_counts:
            print(
                "Effect-feed rejection rules: "
                + ", ".join(
                    f"{rule_id}={count}"
                    for rule_id, count in sorted(acc.effect_feed_rejection_rule_counts.items())
                )
            )
    if acc.authority_observation_total and not all_rows_are_replayed:
        print(f"All-row authority observations: {acc.authority_observation_total}")
        if acc.authority_observation_rule_counts:
            print(
                "All-row authority observation rules: "
                + ", ".join(
                    f"{rule_id}={count}"
                    for rule_id, count in sorted(acc.authority_observation_rule_counts.items())
                )
            )
    if acc.authority_rejection_total and not all_rows_are_replayed:
        print(f"All-row blocking authority rejections: {acc.authority_rejection_total}")
        if acc.authority_rejection_rule_counts:
            print(
                "All-row blocking authority rejection rules: "
                + ", ".join(
                    f"{rule_id}={count}"
                    for rule_id, count in sorted(acc.authority_rejection_rule_counts.items())
                )
            )
    if acc.replay_adjudication_total and not all_rows_are_replayed:
        print(f"All-row replay adjudications: {acc.replay_adjudication_total}")
        if acc.replay_adjudication_kind_counts:
            print(
                "All-row replay adjudication kinds: "
                + ", ".join(
                    f"{kind}={count}"
                    for kind, count in sorted(acc.replay_adjudication_kind_counts.items())
                )
            )
        if acc.replay_adjudication_bucket_counts:
            print(
                "All-row replay adjudication buckets: "
                + ", ".join(
                    f"{bucket}={count}"
                    for bucket, count in sorted(acc.replay_adjudication_bucket_counts.items())
                )
            )
    if acc.effect_source_pathology_counts and not all_rows_are_replayed:
        print(
            "All-row effect source pathologies: "
            + ", ".join(
                f"{pathology}={count}"
                for pathology, count in sorted(acc.effect_source_pathology_counts.items())
            )
        )
    if acc.manual_compile_status_counts and not all_rows_are_replayed:
        print(
            "All-row manual compile frontier statuses: "
            + ", ".join(
                f"{status}={count}"
                for status, count in sorted(acc.manual_compile_status_counts.items())
            )
        )
        if acc.manual_compile_rule_counts:
            print(
                "All-row manual compile frontier rules: "
                + ", ".join(
                    f"{rule_id}={count}"
                    for rule_id, count in sorted(acc.manual_compile_rule_counts.items())
                )
            )
    if acc.source_acquisition_observation_total and not all_rows_are_replayed:
        print(f"All-row source acquisition observations: {acc.source_acquisition_observation_total}")
        if acc.source_acquisition_observation_rule_counts:
            print(
                "All-row source acquisition observation rules: "
                + ", ".join(
                    f"{rule_id}={count}"
                    for rule_id, count in sorted(acc.source_acquisition_observation_rule_counts.items())
                )
            )
    if acc.source_acquisition_rejection_total and not all_rows_are_replayed:
        print(f"All-row source acquisition rejections: {acc.source_acquisition_rejection_total}")
        if acc.source_acquisition_rejection_rule_counts:
            print(
                "All-row source acquisition rejection rules: "
                + ", ".join(
                    f"{rule_id}={count}"
                    for rule_id, count in sorted(acc.source_acquisition_rejection_rule_counts.items())
                )
            )
    if acc.lowering_observation_total and not all_rows_are_replayed:
        print(f"All-row lowering observations: {acc.lowering_observation_total}")
        if acc.lowering_observation_rule_counts:
            print(
                "All-row lowering observation rules: "
                + ", ".join(
                    f"{rule_id}={count}"
                    for rule_id, count in sorted(acc.lowering_observation_rule_counts.items())
                )
            )
    if acc.lowering_rejection_total and not all_rows_are_replayed:
        print(
            "All-row lowering rejections: "
            f"total={acc.lowering_rejection_total} "
            f"blocking={acc.blocking_lowering_rejection_total}"
        )
        if acc.lowering_rejection_rule_counts:
            print(
                "All-row lowering rejection rules: "
                + ", ".join(
                    f"{rule_id}={count}"
                    for rule_id, count in sorted(acc.lowering_rejection_rule_counts.items())
                )
            )
        if acc.blocking_lowering_rejection_rule_counts:
            print(
                "All-row blocking lowering rejection rules: "
                + ", ".join(
                    f"{rule_id}={count}"
                    for rule_id, count in sorted(acc.blocking_lowering_rejection_rule_counts.items())
                )
            )
    if acc.no_oracle_rows:
        print(f"Source unavailable rows ({len(acc.no_oracle_rows)}):")
        for r in acc.no_oracle_rows[:10]:
            print(
                f"  {r.statute_id}: status={r.bench_status} "
                f"enacted={r.enacted_source_status} ({r.enacted_source_size} bytes) "
                f"oracle={r.oracle_source_status} ({r.oracle_source_size} bytes)"
            )
            if r.enacted_source_url or r.oracle_source_url:
                print(
                    f"    sources: enacted={r.enacted_source_url or '(none)'} "
                    f"oracle={r.oracle_source_url or '(none)'}"
                    + (
                        f" hashes=enacted:{r.enacted_source_sha256 or '(none)'}"
                        f" oracle:{r.oracle_source_sha256 or '(none)'}"
                        if r.enacted_source_sha256 or r.oracle_source_sha256
                        else ""
                    )
                )
    if acc.error_rows:
        print(f"Error rows ({len(acc.error_rows)}):")
        for r in acc.error_rows[:10]:
            print(
                f"  {r.statute_id}: {r.error} "
                f"enacted={r.enacted_source_status} ({r.enacted_source_size} bytes) "
                f"oracle={r.oracle_source_status} ({r.oracle_source_size} bytes)"
            )
            if r.bench_exception_rule_counts:
                rules = ", ".join(
                    f"{rule_id}={count}"
                    for rule_id, count in sorted(r.bench_exception_rule_counts.items())
                )
                print(f"    bench_exception_rules: {rules}")
            if r.enacted_source_url or r.oracle_source_url:
                print(
                    f"    sources: enacted={r.enacted_source_url or '(none)'} "
                    f"oracle={r.oracle_source_url or '(none)'}"
                    + (
                        f" hashes=enacted:{r.enacted_source_sha256 or '(none)'}"
                        f" oracle:{r.oracle_source_sha256 or '(none)'}"
                        if r.enacted_source_sha256 or r.oracle_source_sha256
                        else ""
                    )
                )

    if not acc.ok_count:
        print("No valid results to report.")
        return

    # Determine whether commencement scores are available — use as primary when yes.
    has_commencement = len(acc.commencement_scores) > 0

    avg_raw = sum(acc.raw_scores) / len(acc.raw_scores)
    med_score_raw = sorted(acc.raw_scores)[len(acc.raw_scores) // 2]
    perfect_raw = sum(1 for score in acc.raw_scores if score == 1.0)
    ge90_raw = sum(1 for score in acc.raw_scores if score >= 0.9)
    ge80_raw = sum(1 for score in acc.raw_scores if score >= 0.8)
    with_effect_pages = acc.with_effect_pages_count
    with_effect_rows = acc.with_effect_rows_count
    if acc.core_ok_count > 0:
        core_avg_raw = sum(acc.core_scores) / len(acc.core_scores)
        print(f"Core raw avg: {core_avg_raw:.1%}")
    if acc.noncore_ok_count > 0:
        print("Non-core classes: " + ", ".join(f"{k}={v}" for k, v in sorted(acc.noncore_comparison_class_counts.items())))

    if has_commencement:
        # Commencement scores are primary; raw scores shown as secondary.
        avg_comm = sum(acc.commencement_scores) / len(acc.commencement_scores)
        med_comm = sorted(acc.commencement_scores)[len(acc.commencement_scores) // 2]
        perfect_comm = sum(1 for score in acc.commencement_scores if score == 1.0)
        ge90_comm = sum(1 for score in acc.commencement_scores if score >= 0.9)
        ge80_comm = sum(1 for score in acc.commencement_scores if score >= 0.8)
        avg_commenced_n = acc.avg_commenced_n_sum / len(acc.commencement_scores)
        print(
            f"\nEnacted-baseline structural-coverage EID score (commenced/in-force, N={len(acc.commencement_scores)}):"
        )
        print("  [diagnostic: enacted vs oracle eId coverage = amendment volume, not fidelity; see Replay block for fidelity]")
        print(f"  Average:        {avg_comm:.1%}    (all incl. not-yet-commenced: {avg_raw:.1%})")
        print(f"  Median:         {med_comm:.1%}    (all incl. not-yet-commenced: {med_score_raw:.1%})")
        print(
            f"  Perfect (1.0):  {perfect_comm} ({100 * perfect_comm / len(acc.commencement_scores):.0f}%)"
            f"    (all incl. not-yet-commenced: {perfect_raw})"
        )
        print(f"  >=90%:          {ge90_comm} ({100 * ge90_comm / len(acc.commencement_scores):.0f}%)    (all incl. not-yet-commenced: {ge90_raw})")
        print(f"  >=80%:          {ge80_comm} ({100 * ge80_comm / len(acc.commencement_scores):.0f}%)    (all incl. not-yet-commenced: {ge80_raw})")
        print(f"  Avg commenced EIDs: {avg_commenced_n:.0f}")
        print(f"  With parsed effect rows>0: {with_effect_rows}")
        print(f"  With effect-feed pages>0: {with_effect_pages}")
        if len(acc.core_comm_scores) > 0:
            avg_core_comm = sum(acc.core_comm_scores) / len(acc.core_comm_scores)
            print(f"  Core commenced avg: {avg_core_comm:.1%}")
    else:
        # No commencement data — show raw scores normally.
        print(f"\nEnacted-baseline structural-coverage EID score (all provisions, N={acc.ok_count}):")
        print("  [diagnostic: enacted vs oracle eId coverage = amendment volume, not fidelity; see Replay block for fidelity]")
        print(f"  Average:        {avg_raw:.1%}")
        print(f"  Median:         {med_score_raw:.1%}")
        print(f"  Perfect (1.0):  {perfect_raw} ({100 * perfect_raw / len(acc.raw_scores):.0f}%)")
        print(f"  >=90%:          {ge90_raw} ({100 * ge90_raw / len(acc.raw_scores):.0f}%)")
        print(f"  >=80%:          {ge80_raw} ({100 * ge80_raw / len(acc.raw_scores):.0f}%)")
        print(f"  With parsed effect rows>0: {with_effect_rows}")
        print(f"  With effect-feed pages>0: {with_effect_pages}")

    # Replay summary (only when --replay was active)
    if acc.replayed_count > 0:
        avg_replay_raw = sum(acc.replay_scores) / len(acc.replay_scores)
        avg_enacted_raw = sum(acc.replayed_enacted_scores) / len(acc.replayed_enacted_scores)
        perfect_replay_raw = sum(1 for score in acc.replay_scores if score == 1.0)
        if len(acc.core_replay_scores) > 0:
            core_enacted_raw = sum(acc.core_replayed_enacted_scores) / len(acc.core_replayed_enacted_scores)
            core_replay_raw = sum(acc.core_replay_scores) / len(acc.core_replay_scores)
        else:
            core_enacted_raw = core_replay_raw = 0.0

        if len(acc.regime_counts) == 1:
            (
                metadata_backfill,
                oracle_alignment,
                metadata_only_effects,
                applicability_mode,
                authority_mode,
            ), _count = next(iter(acc.regime_counts.items()))
            print(f"\nReplay regime: {_replay_regime_label(acc)}")
            print(
                "  flags: "
                f"metadata_backfill={metadata_backfill} "
                f"oracle_alignment={oracle_alignment} "
                f"metadata_only_effects={metadata_only_effects} "
                f"applicability={applicability_mode} "
                f"authority={authority_mode}"
            )
        else:
            print(f"\nReplay regimes: {_replay_regime_label(acc)}")
            for (
                metadata_backfill,
                oracle_alignment,
                metadata_only_effects,
                applicability_mode,
                authority_mode,
            ), count in sorted(acc.regime_counts.items(), key=lambda item: (-item[1], item[0])):
                print(
                    f"  N={count}: metadata_backfill={metadata_backfill} "
                    f"oracle_alignment={oracle_alignment} "
                    f"metadata_only_effects={metadata_only_effects} "
                    f"applicability={applicability_mode} "
                    f"authority={authority_mode}"
                )
        if acc.total_authority_observations:
            print(f"  Authority observations: {acc.total_authority_observations}")
            if acc.authority_observation_rule_counts:
                print(
                    "  Authority observation rules: "
                    + ", ".join(
                        f"{rule_id}={count}"
                        for rule_id, count in sorted(acc.authority_observation_rule_counts.items())
                    )
                )
        if acc.total_authority_rejections:
            print(f"  Blocking authority rejections: {acc.total_authority_rejections}")
            if acc.authority_rejection_rule_counts:
                print(
                    "  Blocking authority rejection rules: "
                    + ", ".join(
                        f"{rule_id}={count}"
                        for rule_id, count in sorted(acc.authority_rejection_rule_counts.items())
                    )
                )
        if acc.total_replay_adjudications:
            print(f"  Replay adjudications: {acc.total_replay_adjudications}")
            if acc.replay_adjudication_kind_counts:
                print(
                    "  Replay adjudication kinds: "
                    + ", ".join(
                        f"{kind}={count}"
                        for kind, count in sorted(acc.replay_adjudication_kind_counts.items())
                    )
                )
            if acc.replay_adjudication_bucket_counts:
                print(
                    "  Replay adjudication buckets: "
                    + ", ".join(
                        f"{bucket}={count}"
                        for bucket, count in sorted(acc.replay_adjudication_bucket_counts.items())
                    )
                )
            if acc.adjudication_samples_totals:
                print("  Replay adjudication samples:")
                for kind in sorted(acc.replay_adjudication_sample_kinds):
                    total = acc.adjudication_samples_totals.get(kind, 0)
                    if not total:
                        continue
                    samples = acc.adjudication_samples[kind]
                    omitted = max(0, total - len(samples))
                    print(f"    {kind}: shown={len(samples)} total={total} omitted={omitted}")
                    for result, adjudication in samples:
                        detail = adjudication.get("detail")
                        detail_map = detail if isinstance(detail, dict) else {}
                        parts = [
                            result.statute_id,
                            f"source={adjudication.get('source_statute') or ''}",
                            f"op={adjudication.get('op_id') or ''}",
                        ]
                        target = detail_map.get("target")
                        if target:
                            parts.append(f"target={target}")
                        text_match = detail_map.get("text_match")
                        if text_match:
                            parts.append(f"text_match={_short_sample_value(text_match)}")
                        replacement = detail_map.get("replacement_text")
                        if replacement:
                            parts.append(f"replacement={_short_sample_value(replacement)}")
                        source_shape = detail_map.get("source_shape")
                        if source_shape:
                            parts.append(f"source_shape={source_shape}")
                        print("      " + " ".join(parts))
        if acc.replay_effect_source_pathology_counts:
            print(
                "  Effect source pathologies: "
                + ", ".join(
                    f"{pathology}={count}"
                    for pathology, count in sorted(acc.replay_effect_source_pathology_counts.items())
                )
            )
        if acc.replay_manual_compile_status_counts:
            print(
                "  Manual compile frontier statuses: "
                + ", ".join(
                    f"{status}={count}"
                    for status, count in sorted(acc.replay_manual_compile_status_counts.items())
                )
            )
            if acc.replay_manual_compile_rule_counts:
                print(
                    "  Manual compile frontier rules: "
                    + ", ".join(
                        f"{rule_id}={count}"
                        for rule_id, count in sorted(acc.replay_manual_compile_rule_counts.items())
                    )
                )
        if acc.total_source_acquisition_observations:
            print(f"  Source acquisition observations: {acc.total_source_acquisition_observations}")
            if acc.source_acquisition_observation_rule_counts:
                print(
                    "  Source acquisition observation rules: "
                    + ", ".join(
                        f"{rule_id}={count}"
                        for rule_id, count in sorted(acc.source_acquisition_observation_rule_counts.items())
                    )
                )
        if acc.total_source_acquisition_rejections:
            print(f"  Source acquisition rejections: {acc.total_source_acquisition_rejections}")
            if acc.source_acquisition_rejection_rule_counts:
                print(
                    "  Source acquisition rejection rules: "
                    + ", ".join(
                        f"{rule_id}={count}"
                        for rule_id, count in sorted(acc.source_acquisition_rejection_rule_counts.items())
                    )
                )
        if acc.total_lowering_observations:
            print(f"  Lowering observations: {acc.total_lowering_observations}")
            if acc.lowering_observation_rule_counts:
                print(
                    "  Lowering observation rules: "
                    + ", ".join(
                        f"{rule_id}={count}"
                        for rule_id, count in sorted(acc.lowering_observation_rule_counts.items())
                    )
                )
        if acc.total_lowering_rejections:
            print(
                "  Lowering rejections: "
                f"total={acc.total_lowering_rejections} "
                f"blocking={acc.total_blocking_lowering_rejections}"
            )
            if acc.lowering_rejection_rule_counts:
                print(
                    "  Lowering rejection rules: "
                    + ", ".join(
                        f"{rule_id}={count}"
                        for rule_id, count in sorted(acc.lowering_rejection_rule_counts.items())
                    )
                )
            if acc.blocking_lowering_rejection_rule_counts:
                print(
                    "  Blocking lowering rejection rules: "
                    + ", ".join(
                        f"{rule_id}={count}"
                        for rule_id, count in sorted(acc.blocking_lowering_rejection_rule_counts.items())
                    )
                )

        if has_commencement:
            if acc.replay_commencement_scores:
                avg_replay_comm = sum(acc.replay_commencement_scores) / len(acc.replay_commencement_scores)
                avg_enacted_comm = sum(acc.replay_commencement_enacted_scores) / len(acc.replay_commencement_enacted_scores)
                delta_comm = avg_replay_comm - avg_enacted_comm
                perfect_replay_comm = sum(1 for score in acc.replay_commencement_scores if score == 1.0)
                print(
                    f"\n>>> PRIMARY FIDELITY — Replay structural-coverage EID score "
                    f"(commenced/in-force, regime: {_replay_regime_label(acc)}, "
                    f"N={len(acc.replay_commencement_scores)}, {acc.total_ops} ops total):"
                )
                print(f"  Enacted avg:    {avg_enacted_comm:.1%}    (all incl. not-yet-commenced: {avg_enacted_raw:.1%})  [baseline before replay]")
                print(
                    f"  Replayed avg:   {avg_replay_comm:.1%} ({delta_comm:+.1%})    (all incl. not-yet-commenced: {avg_replay_raw:.1%})  <-- HEADLINE FIDELITY"
                )
                print(
                    f"  Perfect replay: {perfect_replay_comm} ({100 * perfect_replay_comm / len(acc.replay_commencement_scores):.0f}%)"
                )
                print(
                    "  [interpretation: any structural-coverage gap on old heavily-amended acts reflects unlowered/placement residual, not text errors]"
                )
                print(f"  Improved:       {len(acc.improvements_comm)}  Regressed: {len(acc.regressions_comm)}")
                if acc.total_alignment_changes:
                    print(
                        f"  Oracle EID alignment: changed={acc.total_alignment_changes} "
                        f"oracle_assigned={acc.total_alignment_oracle_assigned} "
                        f"local_fallback={acc.total_alignment_local_fallback} "
                        f"transparent_wrapper_cleared={acc.total_alignment_transparent_wrapper_cleared} "
                        f"before_nodes={acc.total_alignment_before_nodes} "
                        f"after_nodes={acc.total_alignment_after_nodes} "
                        f"node_count_mismatch_rows={acc.alignment_node_count_mismatch_rows}"
                    )
                    if acc.alignment_match_method_counts:
                        print(
                            "  Oracle EID alignment methods: "
                            + ", ".join(
                                f"{method}={count}"
                                for method, count in sorted(acc.alignment_match_method_counts.items())
                            )
                        )
                if acc.regressions_comm:
                    print("\n  Top regressions:")
                    for r in acc.regressions_comm:
                        print(
                            f"    {r.statute_id:<30} {r.commencement_score:.1%} -> {r.replay_commencement_score:.1%}"
                            f"  {_bench_row_evidence_context(r)}"
                        )
                if acc.improvements_comm:
                    print("\n  Top improvements:")
                    for r in acc.improvements_comm:
                        print(
                            f"    {r.statute_id:<30} {r.commencement_score:.1%} -> {r.replay_commencement_score:.1%}"
                            f"  {_bench_row_evidence_context(r)}"
                        )
        else:
            improved = len(acc.improvements_raw)
            regressed = len(acc.regressions_raw)
            delta = avg_replay_raw - avg_enacted_raw
            print(
                f"\n>>> PRIMARY FIDELITY — Replay structural-coverage EID score "
                f"(all provisions, regime: {_replay_regime_label(acc)}, "
                f"N={acc.replayed_count}, {acc.total_ops} ops total):"
            )
            print(f"  Enacted avg:    {avg_enacted_raw:.1%}  [baseline before replay]")
            print(f"  Replayed avg:   {avg_replay_raw:.1%} ({delta:+.1%})  <-- HEADLINE FIDELITY")
            if acc.core_count > 0 and len(acc.core_replay_scores) > 0:
                print(
                    f"  Core replay avg: {core_replay_raw:.1%} "
                    f"({core_replay_raw - core_enacted_raw:+.1%}, N={len(acc.core_replay_scores)})"
                )
            print(f"  Perfect replay: {perfect_replay_raw} ({100 * perfect_replay_raw / acc.replayed_count:.0f}%)")
            print(f"  Improved:       {improved}  Regressed: {regressed}")
            if acc.total_alignment_changes:
                print(
                    f"  Oracle EID alignment: changed={acc.total_alignment_changes} "
                    f"oracle_assigned={acc.total_alignment_oracle_assigned} "
                    f"local_fallback={acc.total_alignment_local_fallback} "
                    f"transparent_wrapper_cleared={acc.total_alignment_transparent_wrapper_cleared} "
                    f"before_nodes={acc.total_alignment_before_nodes} "
                    f"after_nodes={acc.total_alignment_after_nodes} "
                    f"node_count_mismatch_rows={acc.alignment_node_count_mismatch_rows}"
                )
                if acc.alignment_match_method_counts:
                    print(
                        "  Oracle EID alignment methods: "
                        + ", ".join(
                            f"{method}={count}"
                            for method, count in sorted(acc.alignment_match_method_counts.items())
                        )
                    )
            if acc.regressions_raw:
                print("\n  Top regressions:")
                for r in acc.regressions_raw:
                    print(
                        f"    {r.statute_id:<30} {r.score:.1%} -> {r.replay_score:.1%}  "
                        f"{_bench_row_evidence_context(r)}"
                    )
            if acc.improvements_raw:
                print("\n  Top improvements:")
                for r in acc.improvements_raw:
                    print(
                        f"    {r.statute_id:<30} {r.score:.1%} -> {r.replay_score:.1%}  "
                        f"{_bench_row_evidence_context(r)}"
                    )

    if acc.replay_errors:
        print(f"\nReplay errors ({len(acc.replay_errors)}):")
        for r in acc.replay_errors:
            print(f"  {r.statute_id}: {r.replay_error}")
            print(_source_line(r))

    if acc.commencement_errors:
        print(f"\nCommencement errors ({len(acc.commencement_errors)}):")
        for r in acc.commencement_errors:
            print(f"  {r.statute_id}: {r.commencement_error}")
            print(_source_line(r))

    # Text similarity summary
    if acc.text_scores:
        avg_text_enacted = sum(acc.text_scores) / len(acc.text_scores)
        print(
            f"\nText similarity — SEPARATE metric (Levenshtein over common eIds only; "
            f"BLIND to missing provisions, N={len(acc.text_scores)} EIDs):"
        )
        print(f"  Enacted avg:    {avg_text_enacted:.1%}")
        if acc.replay_text_scores:
            avg_text_replay = sum(acc.replay_text_scores) / len(acc.replay_text_scores)
            avg_text_enacted_sub = sum(acc.text_scores[:len(acc.replay_text_scores)]) / len(acc.replay_text_scores)
            delta_text = avg_text_replay - avg_text_enacted_sub
            print(f"  Replayed avg:   {avg_text_replay:.1%} ({delta_text:+.1%})")

    # By type
    print("\nBy type:")
    for t in sorted(acc.type_counts):
        grp = acc.type_groups.get(t, [])
        a = sum(grp) / len(grp) if grp else 0.0
        p = acc.type_perfect_counts.get(t, 0)
        replay_grp = acc.type_replay_groups.get(t, [])
        if replay_grp:
            ar = sum(replay_grp) / len(replay_grp)
            print(f"  {t:<8} N={acc.type_counts[t]:5d}  enacted={a:.1%}  replay={ar:.1%}  perfect={p}")
        else:
            print(f"  {t:<8} N={acc.type_counts[t]:5d}  avg={a:.1%}  perfect={p}")

    rank_by_commencement = has_commencement and acc.has_commencement

    def _primary_score_for_row(r: _BenchResult) -> float:
        return _bench_primary_score(r, has_commencement=rank_by_commencement)

    def _primary_replay_score_for_row(r: _BenchResult) -> float:
        return _bench_primary_replay_score(r, has_commencement=rank_by_commencement)

    def _score_fragment_for_row(r: _BenchResult) -> str:
        primary = _primary_score_for_row(r)
        if rank_by_commencement and r.commencement_score >= 0.0:
            return f"score={primary:.1%} raw={r.score:.1%}"
        return f"score={primary:.1%}"

    def _replay_fragment_for_row(r: _BenchResult) -> str:
        primary_replay = _primary_replay_score_for_row(r)
        if primary_replay < 0.0:
            return ""
        if rank_by_commencement and r.replay_commencement_score >= 0.0:
            return f"  replay={primary_replay:.1%} raw_replay={r.replay_score:.1%} ops={r.n_ops}"
        return f"  replay={primary_replay:.1%} ops={r.n_ops}"

    # Worst rows: separate core replay frontier from non-core structural/no-truth rows.
    worst_score_label = "EID score"
    if has_commencement:
        worst_score_label = "commenced EID score" if rank_by_commencement else "unfiltered EID score"
    worst_core = [r for r in acc.worst_core if _primary_score_for_row(r) < 1.0]
    if worst_core:
        print(f"\nWorst {len(worst_core)} core rows (by {worst_score_label}):")
        for r in worst_core:
            base = (
                f"  {r.statute_id:<30} {_score_fragment_for_row(r)}  "
                f"enacted={r.n_enacted_eids:4d} oracle={r.n_oracle_eids:4d} "
                f"common={r.n_common:4d} effect_rows={r.n_effect_rows:4d} "
                f"effect_pages={(r.n_effect_feed_pages or r.n_effects):4d} "
                f"class={r.comparison_class}"
            )
            base += _replay_fragment_for_row(r)
            print(base)
            print(_source_line(r))

    worst_replay_score_label = "replay EID score"
    if has_commencement:
        worst_replay_score_label = (
            "replay commenced EID score" if rank_by_commencement else "unfiltered replay EID score"
        )
    if acc.worst_replay_core:
        print(f"\nWorst {len(acc.worst_replay_core)} core replay rows (by {worst_replay_score_label}):")
        for r in acc.worst_replay_core:
            base = (
                f"  {r.statute_id:<30} {_score_fragment_for_row(r)}  "
                f"enacted={r.n_enacted_eids:4d} oracle={r.n_oracle_eids:4d} "
                f"common={r.n_common:4d} effect_rows={r.n_effect_rows:4d} "
                f"effect_pages={(r.n_effect_feed_pages or r.n_effects):4d} "
                f"class={r.comparison_class}"
            )
            base += _replay_fragment_for_row(r)
            print(base)
            print(_source_line(r))

    if acc.worst_noncore:
        print(f"\nWorst {len(acc.worst_noncore)} non-core rows:")
        for r in acc.worst_noncore:
            print(
                f"  {r.statute_id:<30} {_score_fragment_for_row(r)} "
                f"enacted={r.n_enacted_eids:4d} oracle={r.n_oracle_eids:4d} "
                f"effect_rows={r.n_effect_rows:4d} effect_pages={(r.n_effect_feed_pages or r.n_effects):4d} "
                f"class={r.comparison_class}"
            )
            print(_source_line(r))

    _print_slowest_rows(acc, has_commencement=rank_by_commencement)
    _print_highest_rss_rows(acc, has_commencement=rank_by_commencement)


def _print_summary_only_report(acc: _BenchRunAccumulator) -> None:
    def _score_summary(values: Sequence[float]) -> tuple[float, float]:
        average = sum(values) / len(values)
        sorted_scores = sorted(values)
        mid = len(sorted_scores) // 2
        if len(sorted_scores) % 2:
            return average, sorted_scores[mid]
        return average, (sorted_scores[mid - 1] + sorted_scores[mid]) / 2

    if not acc.ok_count:
        print("No valid results to report.")
        return
    has_commencement = len(acc.commencement_scores) > 0
    primary_scores = acc.commencement_scores if has_commencement else acc.raw_scores
    primary_label = "commenced/in-force" if has_commencement else "all provisions"
    if primary_scores:
        average, median = _score_summary(primary_scores)
        print(
            f"Enacted-baseline structural-coverage EID score ({primary_label}, "
            f"N={len(primary_scores)}): avg={average:.1%} median={median:.1%}  "
            "[amendment volume, not fidelity]"
        )
        core_primary_scores = acc.core_comm_scores if has_commencement else acc.core_scores
        if core_primary_scores and len(core_primary_scores) != len(primary_scores):
            core_average, core_median = _score_summary(core_primary_scores)
            print(
                f"Core enacted-baseline structural-coverage EID score ({primary_label}, N={len(core_primary_scores)}): "
                f"avg={core_average:.1%} median={core_median:.1%}"
            )
    if acc.replay_scores:
        replay_average = sum(acc.replay_scores) / len(acc.replay_scores)
        print(
            f"Replay structural-coverage EID score (all provisions, regime: {_replay_regime_label(acc)}, "
            f"N={len(acc.replay_scores)}, ops={acc.total_ops}): avg={replay_average:.1%}"
        )
        if acc.core_replay_scores and len(acc.core_replay_scores) != len(acc.replay_scores):
            core_replay_average = sum(acc.core_replay_scores) / len(acc.core_replay_scores)
            print(
                f"Core replay structural-coverage EID score (all provisions, N={len(acc.core_replay_scores)}, ops={acc.core_total_ops}): "
                f"avg={core_replay_average:.1%}"
            )
    if acc.replay_commencement_scores:
        replay_comm_average = sum(acc.replay_commencement_scores) / len(
            acc.replay_commencement_scores
        )
        print(
            f">>> PRIMARY FIDELITY — Replay structural-coverage EID score (commenced/in-force, "
            f"regime: {_replay_regime_label(acc)}, N={len(acc.replay_commencement_scores)}): "
            f"avg={replay_comm_average:.1%}"
        )
        if (
            acc.core_replay_commencement_scores
            and len(acc.core_replay_commencement_scores) != len(acc.replay_commencement_scores)
        ):
            core_replay_comm_average = sum(acc.core_replay_commencement_scores) / len(
                acc.core_replay_commencement_scores
            )
            print(
                f"Core replay structural-coverage EID score (commenced/in-force, "
                f"N={len(acc.core_replay_commencement_scores)}): avg={core_replay_comm_average:.1%}"
            )
    print(
        "Evidence totals: "
        f"source_parse_obs={acc.source_parse_observations_total} "
        f"source_parse_rejections={acc.source_parse_rejections_total} "
        f"source_acquisition_obs={acc.source_acquisition_observation_total} "
        f"source_acquisition_rejections={acc.source_acquisition_rejection_total} "
        f"effect_feed_obs={acc.effect_feed_observations_total} "
        f"effect_feed_rejections={acc.effect_feed_rejections_total} "
        f"lowering_obs={acc.lowering_observation_total} "
        f"lowering_rejections={acc.lowering_rejection_total} "
        f"blocking_lowering={acc.blocking_lowering_rejection_total} "
        f"replay_adjudications={acc.replay_adjudication_total}"
    )
    if acc.highest_rss:
        peak = acc.highest_rss[0]
        print(f"Peak observed process RSS: {peak.process_maxrss_kb / 1024:.0f}MB after {peak.statute_id}")


def _score_witness_path(label: str) -> Path:
    return _BENCH_DIR / f"{label}.score_witnesses.csv"


def _bench_diagnostics_path(label: str) -> Path:
    return _BENCH_DIR / f"{label}.diagnostics.jsonl"


def _bench_diagnostics_report_path(label: str) -> Path:
    return _BENCH_DIR / f"{label}.diagnostics.report.json"


def _score_witness_labels(comparison_scope: str) -> tuple[str, str]:
    if comparison_scope == "raw":
        return "enacted", "oracle"
    if comparison_scope == "replay":
        return "replay", "oracle"
    if comparison_scope == "commencement":
        return "commenced_enacted", "commenced_oracle"
    if comparison_scope == "replay_commencement":
        return "commenced_replay", "commenced_oracle"
    return comparison_scope or "left", "oracle"


def _count_csv_data_rows(path: Path) -> int:
    if not path.exists():
        return 0
    with open(path, newline="", encoding="utf-8") as handle:
        return max(sum(1 for _row in csv.reader(handle)) - 1, 0)


def _count_jsonl_rows(path: Path) -> int:
    if not path.exists():
        return 0
    with open(path, encoding="utf-8") as handle:
        return sum(1 for line in handle if line.strip())


def _format_file_size(path: Path) -> str:
    size = path.stat().st_size
    if size >= 1_000_000_000:
        return f"{size / 1_000_000_000:.1f}GB"
    if size >= 1_000_000:
        return f"{size / 1_000_000:.1f}MB"
    if size >= 1_000:
        return f"{size / 1_000:.1f}KB"
    return f"{size}B"


def _save_score_witness_rows(results: list[_BenchResult], label: str) -> int:
    out_path = _score_witness_path(label)
    handle = None
    writer: csv.DictWriter[str] | None = None
    count = 0
    for result in results:
        for row in _get_score_witness_dict_rows(result, label):
            if writer is None:
                handle = open(out_path, "w", newline="", encoding="utf-8")
                writer = csv.DictWriter(handle, fieldnames=_SCORE_WITNESS_HEADERS)
                writer.writeheader()
            writer.writerow(row)
            count += 1
    if handle is not None:
        handle.close()
    if count == 0:
        if out_path.exists():
            out_path.unlink()
        return 0
    return count


def _replay_adjudication_record(adjudication: Any) -> dict[str, Any]:
    if isinstance(adjudication, CompileAdjudication):
        return {
            "kind": adjudication.kind,
            "message": adjudication.message,
            "source_statute": adjudication.source_statute,
            "op_id": adjudication.op_id,
            "detail": dict(adjudication.detail),
        }
    # Compatibility for older tests/fakes that expose only a kind-like shape.
    return {
        "kind": str(getattr(adjudication, "kind", "") or "unknown"),
        "message": str(getattr(adjudication, "message", "") or ""),
        "source_statute": str(getattr(adjudication, "source_statute", "") or ""),
        "op_id": str(getattr(adjudication, "op_id", "") or ""),
        "detail": dict(getattr(adjudication, "detail", {}) or {}),
    }


def _bench_diagnostic_rows_for_result(result: _BenchResult, label: str) -> list[dict[str, Any]]:
    def _effect_diagnostic_lane(record: dict[str, Any]) -> str:
        rule_id = str(record.get("rule_id") or "")
        if is_uk_affecting_act_xml_source_observation(record):
            return "source_acquisition"
        if rule_id == "uk_effect_source_pathology_classified":
            return "effect_source_pathology"
        if rule_id == "uk_manual_compile_frontier_classified":
            return "manual_compile_frontier"
        return "effect_diagnostic"

    def _diagnostic_row_blocking(lane: str, record: dict[str, Any]) -> bool:
        if lane in {
            "effect_feed",
            "source_acquisition",
            "effect_source_pathology",
            "manual_compile_frontier",
        }:
            return is_blocking_compile_record(CompileRecord.from_mapping(record))
        if "blocking" in record or record.get("strict_disposition"):
            return is_blocking_compile_record(CompileRecord.from_mapping(record))
        return False

    leading_lanes: tuple[tuple[str, tuple[dict[str, Any], ...]], ...] = (
        ("source_parse", result.source_parse_observations),
        ("effect_feed", result.effect_feed_observations),
    )
    trailing_lanes: tuple[tuple[str, tuple[dict[str, Any], ...]], ...] = (
        ("authority", result.uk_authority_observations),
        ("lowering", result.lowering_rejections),
        ("replay_adjudication", result.replay_adjudications),
        ("bench_exception", result.bench_exception_observations),
    )
    rows: list[dict[str, Any]] = []

    def _append_row(lane: str, index: int, record: dict[str, Any]) -> None:
        rule_id = str(record.get("rule_id") or record.get("kind") or "")
        replay_adjudication_bucket = (
            classify_uk_replay_adjudication_bucket(rule_id)
            if lane == "replay_adjudication" and rule_id
            else ""
        )
        rows.append(
            {
                "schema": "uk_bench_diagnostic.v1",
                "label": label,
                "statute_id": result.statute_id,
                "diagnostic_lane": lane,
                "index": index,
                "rule_id": rule_id,
                "replay_adjudication_bucket": replay_adjudication_bucket,
                "blocking": _diagnostic_row_blocking(lane, record),
                "record": to_wire_jsonable(dict(record)),
            }
        )

    for lane, records in leading_lanes:
        for index, record in enumerate(records):
            _append_row(lane, index, record)
    effect_lane_indexes: Counter[str] = Counter()
    for record in result.effect_diagnostics:
        lane = _effect_diagnostic_lane(record)
        index = effect_lane_indexes[lane]
        effect_lane_indexes[lane] += 1
        _append_row(lane, index, record)
    for lane, records in trailing_lanes:
        for index, record in enumerate(records):
            _append_row(lane, index, record)
    return rows


def _save_bench_diagnostic_rows(results: list[_BenchResult], label: str) -> int:
    out_path = _bench_diagnostics_path(label)
    count = 0
    handle = None
    for result in results:
        for row in _bench_diagnostic_rows_for_result(result, label):
            if handle is None:
                handle = open(out_path, "w", encoding="utf-8")
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True))
            handle.write("\n")
            count += 1
    if handle is not None:
        handle.close()
    if count == 0:
        if out_path.exists():
            out_path.unlink()
        return 0
    return count


def _counter_jsonable(counter: Mapping[str, int]) -> dict[str, int]:
    return {str(key): int(value) for key, value in sorted(counter.items())}


def _bench_diagnostics_report_jsonable(
    acc: _BenchRunAccumulator,
    *,
    label: str,
    diagnostic_count: int,
    score_witness_count: int,
    written_paths: Sequence[Path],
) -> dict[str, Any]:
    summary = {
        "label": label,
        "n_total": acc.total_count,
        "n_ok": acc.ok_count,
        "n_core_ok": acc.core_ok_count,
        "row_status_counts": _counter_jsonable(acc.row_status_counts),
        "comparison_class_counts": _counter_jsonable(acc.comparison_class_counts),
        "enacted_source_status_counts": _counter_jsonable(acc.enacted_source_counts),
        "oracle_source_status_counts": _counter_jsonable(acc.oracle_source_counts),
        "score_mode": _primary_score_mode(acc) if acc.ok_count else "none",
        "diagnostic_rows": diagnostic_count,
        "score_witness_rows": score_witness_count,
        "source_parse_observations": acc.source_parse_observations_total,
        "source_parse_rejections": acc.source_parse_rejections_total,
        "source_parse_observation_rule_counts": _counter_jsonable(
            acc.source_parse_observation_rule_counts
        ),
        "source_parse_rejection_rule_counts": _counter_jsonable(
            acc.source_parse_rejection_rule_counts
        ),
        "source_acquisition_observations": acc.source_acquisition_observation_total,
        "source_acquisition_rejections": acc.source_acquisition_rejection_total,
        "source_acquisition_observation_rule_counts": _counter_jsonable(
            acc.source_acquisition_observation_rule_counts
        ),
        "source_acquisition_rejection_rule_counts": _counter_jsonable(
            acc.source_acquisition_rejection_rule_counts
        ),
        "effect_feed_observations": acc.effect_feed_observations_total,
        "effect_feed_rejections": acc.effect_feed_rejections_total,
        "effect_feed_observation_rule_counts": _counter_jsonable(
            acc.effect_feed_observation_rule_counts
        ),
        "effect_feed_rejection_rule_counts": _counter_jsonable(
            acc.effect_feed_rejection_rule_counts
        ),
        "manual_compile_status_counts": _counter_jsonable(acc.manual_compile_status_counts),
        "manual_compile_rule_counts": _counter_jsonable(acc.manual_compile_rule_counts),
        "lowering_observations": acc.lowering_observation_total,
        "lowering_rejections": acc.lowering_rejection_total,
        "blocking_lowering_rejections": acc.blocking_lowering_rejection_total,
        "lowering_observation_rule_counts": _counter_jsonable(
            acc.lowering_observation_rule_counts
        ),
        "lowering_rejection_rule_counts": _counter_jsonable(
            acc.lowering_rejection_rule_counts
        ),
        "blocking_lowering_rejection_rule_counts": _counter_jsonable(
            acc.blocking_lowering_rejection_rule_counts
        ),
        "replay_adjudications": acc.replay_adjudication_total,
        "replay_adjudication_kind_counts": _counter_jsonable(
            acc.replay_adjudication_kind_counts
        ),
        "replay_adjudication_bucket_counts": _counter_jsonable(
            acc.replay_adjudication_bucket_counts
        ),
        "uk_residual_claim_tier_counts": _counter_jsonable(
            acc.residual_claim_tier_counts
        ),
        "uk_residual_claim_kind_counts": _counter_jsonable(
            acc.residual_claim_kind_counts
        ),
    }
    return EvidenceSurfaceReport(
        jurisdiction="uk",
        report_kind="uk_bench_diagnostics_report",
        schema="lawvm.uk_bench_diagnostics_report.v1",
        truth_claim="uk_bench_diagnostics_and_scores_regression_evidence_not_source_truth",
        replay_claims=bool(acc.replayed_count or acc.replay_adjudication_total),
        canonical_effect_claims=False,
        candidate_effect_claims=False,
        dry_run_claims=False,
        agreement_claims=True,
        summary=summary,
        filters={"label": label},
        filtered_summary=summary,
        rows=(),
        rows_truncated=False,
        evidence_jsonl={
            "path": str(_bench_diagnostics_path(label)),
            "schema": "uk_bench_diagnostic.v1",
            "row_count": diagnostic_count,
        },
        written_paths=tuple(str(path) for path in written_paths),
        detail={
            "source_footing": "farchive_enacted_xml_plus_current_xml_oracle_eid_sets",
            "agreement_surface": "bench_score_witnesses_and_diagnostic_sidecars",
            "diagnostic_surface": "phase_owned_compile_replay_and_source_diagnostics",
            "safe_default": "treat_scores_and_diagnostics_as_regression_evidence_until_source_proof",
            "forbidden_shortcuts": (
                "oracle_score_as_source_truth",
                "diagnostic_row_as_execution_authorization",
                "candidate_effect_as_replay_authority",
                "manual_frontier_row_as_replay_permission",
            ),
        },
    ).to_dict()


def _write_bench_diagnostics_report(
    acc: _BenchRunAccumulator,
    *,
    label: str,
    diagnostic_count: int,
    score_witness_count: int,
) -> Path | None:
    report_path = _bench_diagnostics_report_path(label)
    if diagnostic_count == 0:
        if report_path.exists():
            report_path.unlink()
        return None
    written_paths = [
        _BENCH_DIR / f"{label}.csv",
        _bench_diagnostics_path(label),
    ]
    if score_witness_count:
        written_paths.append(_score_witness_path(label))
    written_paths.append(report_path)
    report = _bench_diagnostics_report_jsonable(
        acc,
        label=label,
        diagnostic_count=diagnostic_count,
        score_witness_count=score_witness_count,
        written_paths=written_paths,
    )
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return report_path


def _format_history_average(values: list[float]) -> str:
    if not values:
        return ""
    return f"{sum(values) / len(values):.4f}"


def _history_needs_header() -> bool:
    if not _HISTORY_CSV.exists() or _HISTORY_CSV.stat().st_size == 0:
        return True
    latest_header: list[str] | None = None
    with open(_HISTORY_CSV, newline="", encoding="utf-8") as handle:
        for raw_row in csv.reader(handle):
            if raw_row and raw_row[0] == "label":
                latest_header = raw_row
    return tuple(latest_header or ()) != _HISTORY_HEADERS


def _parse_json_rule_counts(raw_counts: str) -> dict[str, int]:
    if not raw_counts:
        return {}
    parsed_counts = json.loads(raw_counts)
    if not isinstance(parsed_counts, dict):
        return {}
    return {
        str(rule_id): int(count)
        for rule_id, count in parsed_counts.items()
        if isinstance(count, int)
    }


def _parse_json_observation_rows(raw_rows: str) -> tuple[dict[str, Any], ...]:
    if not raw_rows:
        return ()
    parsed_rows = json.loads(raw_rows)
    if not isinstance(parsed_rows, list):
        return ()
    return tuple(dict(row) for row in parsed_rows if isinstance(row, dict))


def _load_bench_diagnostic_rows(label: str) -> dict[str, dict[str, tuple[dict[str, Any], ...]]]:
    path = _bench_diagnostics_path(label)
    if not path.exists():
        return {}
    rows_by_statute_lane: dict[str, dict[str, list[tuple[int, dict[str, Any]]]]] = {}
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            parsed_row = json.loads(line)
            if not isinstance(parsed_row, dict):
                continue
            if parsed_row.get("schema") != "uk_bench_diagnostic.v1":
                continue
            statute_id = str(parsed_row.get("statute_id") or "")
            lane = str(parsed_row.get("diagnostic_lane") or "")
            record = parsed_row.get("record")
            if not statute_id or not lane or not isinstance(record, dict):
                continue
            index_raw = parsed_row.get("index", 0)
            index = index_raw if isinstance(index_raw, int) else 0
            lane_rows = rows_by_statute_lane.setdefault(statute_id, {}).setdefault(lane, [])
            lane_rows.append((index, dict(record)))
    return {
        statute_id: {
            lane: tuple(record for _index, record in sorted(records, key=lambda item: item[0]))
            for lane, records in lane_rows.items()
        }
        for statute_id, lane_rows in rows_by_statute_lane.items()
    }


def _diagnostic_record_preview(record: Mapping[str, Any]) -> str:
    effect_id = str(record.get("effect_id") or "")
    affecting_act_id = str(record.get("affecting_act_id") or "")
    affecting_provisions = str(record.get("affecting_provisions") or "")
    locator = str(record.get("locator") or "")
    reason = " ".join(str(record.get("reason") or "").split())
    if len(reason) > 180:
        reason = reason[:177].rstrip() + "..."
    parts = []
    if effect_id:
        parts.append(f"effect={effect_id}")
    if affecting_act_id:
        parts.append(f"affecting={affecting_act_id}")
    if affecting_provisions:
        parts.append(f"provisions={affecting_provisions}")
    if locator:
        parts.append(f"locator={locator}")
    if reason:
        parts.append(f"reason={reason}")
    return " ".join(parts)


_DIAGNOSTIC_PREVIEW_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("literal_ellipsis_source", compile_classifier_regex(
        r"^\s*\.\.\.\s*$",
        classifier_id="tools.uk_bench.DIAGNOSTIC_PREVIEW_PATTERNS",
        enable_prefilter=False,
    )),
    ("definition_omission", compile_classifier_regex(
        r"\bomit\s+the\s+definition\s+of\b",
        re.I,
        classifier_id="tools.uk_bench.DIAGNOSTIC_PREVIEW_PATTERNS_2",
        enable_prefilter=False,
    )),
    (
        "entry_beginning_substitution",
        compile_classifier_regex(
            r"\bfor\s+the\s+entry\s+beginning\s+[“\"'‘]",
            re.I,
            classifier_id="tools.uk_bench.DIAGNOSTIC_PREVIEW_PATTERNS_3",
            enable_prefilter=False,
        ),
    ),
    (
        "entry_substitution",
        re.compile(r"\bfor\s+the\s+entry\s+(?:relating\s+to\s+)?[“\"'‘]?", re.I),
    ),
    (
        "entry_omission",
        compile_classifier_regex(
            r"\bomit\s+the\s+entry\s+[“\"'‘]",
            re.I,
            classifier_id="tools.uk_bench.DIAGNOSTIC_PREVIEW_PATTERNS_4",
            enable_prefilter=False,
        ),
    ),
    (
        "after_entry_insertion",
        re.compile(r"\bafter\s+(?:that\s+entry|(?:the\s+)?(?:first|second|third|final)\s+entry|the\s+entry\s+for)\b", re.I),
    ),
    (
        "beginning_each_child_insertion",
        compile_classifier_regex(
            r"\bat\s+the\s+beginning\s+of\s+each\s+of\s+"
            r"(?:paragraphs|sub-paragraphs|subsections)\b",
            re.I,
            classifier_id="tools.uk_bench.DIAGNOSTIC_PREVIEW_PATTERNS_5",
            enable_prefilter=False,
        ),
    ),
    (
        "paragraph_substitution",
        compile_classifier_regex(
            r"\bfor\s+paragraph\s+\([^)]+\)\s+substitute",
            re.I,
            classifier_id="tools.uk_bench.DIAGNOSTIC_PREVIEW_PATTERNS_6",
            enable_prefilter=False,
        ),
    ),
    (
        "structural_subunit_substitution",
        compile_classifier_regex(
            r"\bfor\s+(?:sub-)?paragraphs?\s+\([^)]+\)\s+and\s+\([^)]+\)\s+substitute",
            re.I,
            classifier_id="tools.uk_bench.DIAGNOSTIC_PREVIEW_PATTERNS_7",
            enable_prefilter=False,
        ),
    ),
    (
        "referential_pronoun_substitution",
        compile_classifier_regex(
            r"\bwhere\s+(?:it|they)\s+refers?\s+to\b",
            re.I,
            classifier_id="tools.uk_bench.DIAGNOSTIC_PREVIEW_PATTERNS_8",
            enable_prefilter=False,
        ),
    ),
    (
        "after_child_insertion",
        compile_classifier_regex(
            r"\bafter\s+(?:paragraph|sub-paragraph|subsection)\s+\([^)]+\),?\s+insert\b",
            re.I,
            classifier_id="tools.uk_bench.DIAGNOSTIC_PREVIEW_PATTERNS_9",
            enable_prefilter=False,
        ),
    ),
    (
        "at_end_block_insertion",
        compile_classifier_regex(
            r"\bat\s+the\s+end\s+insert\s*[—-]",
            re.I,
            classifier_id="tools.uk_bench.DIAGNOSTIC_PREVIEW_PATTERNS_10",
            enable_prefilter=False,
        ),
    ),
    (
        "malformed_quoted_substitution",
        re.compile(
            r"\bfor\s+(?:the\s+)?words?\s+[“\"'‘].+?[”\"'’]\s+"
            r"\bthere\s+(?:is|are|shall\s+be)\s+substituted\s+[“\"'‘][^”\"'’]*$",
            re.I,
        ),
    ),
    (
        "words_following_paragraphs_omission",
        compile_classifier_regex(
            r"\bomit\s+the\s+words\s+following\s+the\s+paragraphs\b",
            re.I,
            classifier_id="tools.uk_bench.DIAGNOSTIC_PREVIEW_PATTERNS_11",
            enable_prefilter=False,
        ),
    ),
    (
        "range_to_end_substitution",
        re.compile(r"\bfor\s+(?:the\s+)?words?\s+from\b.+\bto\s+the\s+end\b", re.I),
    ),
    (
        "range_substitution",
        re.compile(r"\bfor\s+(?:the\s+)?words?\s+from\b.+\bto\b", re.I),
    ),
    (
        "quoted_word_substitution",
        re.compile(
            r"\bfor\s+(?:the\s+)?words?\s+[“\"'‘].+"
            r"\b(?:substitute|there\s+(?:is|are|shall\s+be)\s+substituted)\b",
            re.I,
        ),
    ),
    (
        "table_end_insertion",
        compile_classifier_regex(
            r"\bin\s+the\s+table\b.+\bat\s+the\s+end\b",
            re.I,
            classifier_id="tools.uk_bench.DIAGNOSTIC_PREVIEW_PATTERNS_12",
            enable_prefilter=False,
        ),
    ),
    (
        "appropriate_place",
        compile_classifier_regex(
            r"\bappropriate\s+place\b",
            re.I,
            classifier_id="tools.uk_bench.DIAGNOSTIC_PREVIEW_PATTERNS_13",
            enable_prefilter=False,
        ),
    ),
)


def _diagnostic_preview_pattern(record: Mapping[str, Any]) -> str:
    text = " ".join(str(record.get("extracted_text_preview") or "").split())
    if not text:
        return "no_extracted_preview"
    for name, pattern in _DIAGNOSTIC_PREVIEW_PATTERNS:
        if pattern.search(text):
            return name
    if re.search(r"\b(substitute|insert|omit|repeal|leave\s+out)\b", text, re.I):
        return "unclassified_instruction_text"
    return "other_source_shape"


def _print_bench_diagnostic_samples(
    label: str,
    *,
    lane: str,
    rule_id: str = "",
    pattern: str = "",
    blocking_only: bool = False,
    limit: int = 5,
    pattern_summary: bool = False,
) -> None:
    path = _bench_diagnostics_path(label)
    if not path.exists():
        print(f"\nDiagnostic samples: sidecar not found for {label}")
        return
    sample_limit = max(0, limit)
    matched = 0
    lane_total = 0
    rule_counts: Counter[str] = Counter()
    statute_counts: Counter[str] = Counter()
    pattern_counts: Counter[str] = Counter()
    samples: list[dict[str, Any]] = []
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            parsed_row = json.loads(line)
            if not isinstance(parsed_row, dict):
                continue
            if parsed_row.get("schema") != "uk_bench_diagnostic.v1":
                continue
            if str(parsed_row.get("diagnostic_lane") or "") != lane:
                continue
            lane_total += 1
            current_rule = str(parsed_row.get("rule_id") or "")
            if rule_id and current_rule != rule_id:
                continue
            if blocking_only and not bool(parsed_row.get("blocking")):
                continue
            record = parsed_row.get("record")
            current_pattern = (
                _diagnostic_preview_pattern(record) if isinstance(record, dict) else "unknown"
            )
            if pattern and current_pattern != pattern:
                continue
            matched += 1
            rule_counts[current_rule or "unknown"] += 1
            statute_counts[str(parsed_row.get("statute_id") or "unknown")] += 1
            if pattern_summary:
                pattern_counts[current_pattern] += 1
            if len(samples) < sample_limit:
                samples.append(parsed_row)

    print(
        "\nDiagnostic samples: "
        f"lane={lane} "
        f"rule={rule_id or '*'} "
        f"pattern={pattern or '*'} "
        f"blocking_only={blocking_only} "
        f"matched={matched} "
        f"lane_total={lane_total}"
    )
    if rule_counts:
        print(
            "  Rules: "
            + ", ".join(
                f"{key}={count}" for key, count in sorted(rule_counts.items())
            )
        )
    if statute_counts:
        print(
            "  Statutes: "
            + ", ".join(
                f"{key}={count}" for key, count in sorted(statute_counts.items())
            )
        )
    if pattern_summary and pattern_counts:
        print(
            "  Patterns: "
            + ", ".join(
                f"{key}={count}" for key, count in pattern_counts.most_common()
            )
        )
    for row in samples:
        raw_record = row.get("record")
        record: Mapping[str, Any] = raw_record if isinstance(raw_record, dict) else {}
        pattern_part = (
            f"pattern={_diagnostic_preview_pattern(record)} "
            if pattern_summary
            else ""
        )
        print(
            "  "
            f"{row.get('statute_id')} "
            f"rule={row.get('rule_id') or '-'} "
            f"blocking={bool(row.get('blocking'))} "
            f"{pattern_part}"
            + _diagnostic_record_preview(record)
        )


def _append_history(
    results: list[_BenchResult] | _BenchRunAccumulator,
    label: str,
    score_witness_count: int,
) -> None:
    if isinstance(results, _BenchRunAccumulator):
        acc = results
    else:
        acc = _BenchRunAccumulator(
            has_commencement=any(
                r.commencement_score >= 0.0
                for r in results
                if r.bench_status == "OK" and r.n_oracle_eids > 0
            ),
        )
        for r in results:
            acc.feed(r)

    primary_scores = acc.primary_scores
    replay_scores = acc.replay_scores
    commencement_scores = acc.commencement_scores
    row_status_counts = acc.row_status_counts
    enacted_source_status_counts = acc.enacted_source_counts
    oracle_source_status_counts = acc.oracle_source_counts

    regime_counts: Counter[str] = Counter()
    for (mb, oa, moe, app, auth), count in acc.regime_counts.items():
        key = (
            f"metadata_backfill={int(mb)}"
            f";oracle_alignment={int(oa)}"
            f";metadata_only_effects={int(moe)}"
            f";applicability={app}"
            f";authority={auth}"
        )
        regime_counts[key] = count

    observation_rule_counts = acc.effect_feed_observation_rule_counts
    effect_feed_rejection_rule_counts = acc.effect_feed_rejection_rule_counts
    source_parse_observation_rule_counts = acc.source_parse_observation_rule_counts
    source_parse_rejection_rule_counts = acc.source_parse_rejection_rule_counts
    effect_source_pathology_counts = acc.effect_source_pathology_counts
    manual_compile_status_counts = acc.manual_compile_status_counts
    manual_compile_rule_counts = acc.manual_compile_rule_counts
    source_acquisition_observation_rule_counts = acc.source_acquisition_observation_rule_counts
    source_acquisition_rejection_rule_counts = acc.source_acquisition_rejection_rule_counts
    bench_exception_rule_counts = acc.bench_exception_rule_counts
    authority_observation_rule_counts = acc.authority_observation_rule_counts
    authority_rule_counts = acc.authority_rejection_rule_counts
    lowering_observation_rule_counts = acc.lowering_observation_rule_counts
    lowering_rule_counts = acc.lowering_rejection_rule_counts
    blocking_lowering_rule_counts = acc.blocking_lowering_rejection_rule_counts
    replay_adjudication_kind_counts = acc.replay_adjudication_kind_counts
    replay_adjudication_bucket_counts = acc.replay_adjudication_bucket_counts
    residual_claim_tier_counts = acc.residual_claim_tier_counts
    residual_claim_kind_counts = acc.residual_claim_kind_counts

    _HISTORY_CSV.parent.mkdir(parents=True, exist_ok=True)
    with open(_HISTORY_CSV, "a", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(_HISTORY_HEADERS))
        if _history_needs_header():
            writer.writeheader()
        writer.writerow(
            {
                "label": label,
                "n_total": acc.total_count,
                "n_ok": acc.ok_count,
                "n_core_ok": acc.core_ok_count,
                "row_status_counts": json.dumps(
                    dict(sorted(row_status_counts.items())),
                    sort_keys=True,
                ),
                "enacted_source_status_counts": json.dumps(
                    dict(sorted(enacted_source_status_counts.items())),
                    sort_keys=True,
                ),
                "oracle_source_status_counts": json.dumps(
                    dict(sorted(oracle_source_status_counts.items())),
                    sort_keys=True,
                ),
                "score_mode": _primary_score_mode(acc) if acc.ok_count else "none",
                "avg_score": _format_history_average(primary_scores),
                "n_perfect": sum(1 for score in primary_scores if score == 1.0),
                "avg_raw_score": _format_history_average(acc.raw_scores),
                "avg_replay_score": _format_history_average(replay_scores),
                "avg_commencement_score": _format_history_average(commencement_scores),
                "n_commencement_scored": len(commencement_scores),
                "n_replay_scored": len(replay_scores),
                "n_replay_errors": acc.replay_error_count,
                "n_commencement_errors": acc.commencement_error_count,
                "source_parse_observations": acc.source_parse_observations_total,
                "source_parse_observation_rules": json.dumps(
                    dict(sorted(source_parse_observation_rule_counts.items())),
                    sort_keys=True,
                ),
                "source_parse_rejections": acc.source_parse_rejections_total,
                "source_parse_rejection_rules": json.dumps(
                    dict(sorted(source_parse_rejection_rule_counts.items())),
                    sort_keys=True,
                ),
                "effect_source_pathology_counts": json.dumps(
                    dict(sorted(effect_source_pathology_counts.items())),
                    sort_keys=True,
                ),
                "manual_compile_status_counts": json.dumps(
                    dict(sorted(manual_compile_status_counts.items())),
                    sort_keys=True,
                ),
                "manual_compile_rule_counts": json.dumps(
                    dict(sorted(manual_compile_rule_counts.items())),
                    sort_keys=True,
                ),
                "source_acquisition_observations": acc.source_acquisition_observation_total,
                "source_acquisition_observation_rules": json.dumps(
                    dict(sorted(source_acquisition_observation_rule_counts.items())),
                    sort_keys=True,
                ),
                "source_acquisition_rejections": acc.source_acquisition_rejection_total,
                "source_acquisition_rejection_rules": json.dumps(
                    dict(sorted(source_acquisition_rejection_rule_counts.items())),
                    sort_keys=True,
                ),
                "bench_exceptions": acc.bench_exceptions_total,
                "bench_exception_rules": json.dumps(
                    dict(sorted(bench_exception_rule_counts.items())),
                    sort_keys=True,
                ),
                "effect_feed_observations": acc.effect_feed_observations_total,
                "effect_feed_observation_rules": json.dumps(
                    dict(sorted(observation_rule_counts.items())),
                    sort_keys=True,
                ),
                "effect_feed_rejections": acc.effect_feed_rejections_total,
                "effect_feed_rejection_rules": json.dumps(
                    dict(sorted(effect_feed_rejection_rule_counts.items())),
                    sort_keys=True,
                ),
                "authority_observations": acc.authority_observation_total,
                "authority_observation_rules": json.dumps(
                    dict(sorted(authority_observation_rule_counts.items())),
                    sort_keys=True,
                ),
                "authority_rejections": acc.authority_rejection_total,
                "authority_rejection_rules": json.dumps(
                    dict(sorted(authority_rule_counts.items())),
                    sort_keys=True,
                ),
                "lowering_observations": acc.lowering_observation_total,
                "lowering_observation_rules": json.dumps(
                    dict(sorted(lowering_observation_rule_counts.items())),
                    sort_keys=True,
                ),
                "lowering_rejections": acc.lowering_rejection_total,
                "lowering_rejection_rules": json.dumps(
                    dict(sorted(lowering_rule_counts.items())),
                    sort_keys=True,
                ),
                "blocking_lowering_rejections": acc.blocking_lowering_rejection_total,
                "blocking_lowering_rejection_rules": json.dumps(
                    dict(sorted(blocking_lowering_rule_counts.items())),
                    sort_keys=True,
                ),
                "replay_adjudications": acc.replay_adjudication_total,
                "replay_adjudication_kinds": json.dumps(
                    dict(sorted(replay_adjudication_kind_counts.items())),
                    sort_keys=True,
                ),
                "replay_adjudication_buckets": json.dumps(
                    dict(sorted(replay_adjudication_bucket_counts.items())),
                    sort_keys=True,
                ),
                "uk_residual_claim_tiers": json.dumps(
                    dict(sorted(residual_claim_tier_counts.items())),
                    sort_keys=True,
                ),
                "uk_residual_claim_kinds": json.dumps(
                    dict(sorted(residual_claim_kind_counts.items())),
                    sort_keys=True,
                ),
                "uk_residual_section_claims": acc.uk_residual_section_claims_total,
                "score_witness_rows": score_witness_count,
                "replay_regimes": json.dumps(dict(sorted(regime_counts.items())), sort_keys=True),
                "max_process_maxrss_kb": acc.max_process_maxrss_kb,
                "max_process_maxrss_statute_id": acc.max_process_maxrss_statute_id,
                "timestamp": time.strftime("%Y-%m-%d %H:%M"),
            }
        )


def _format_history_percent(value: str) -> str:
    if not value:
        return "n/a"
    try:
        return f"{float(value):.1%}"
    except ValueError:
        return value


def _format_history_rss_mb(value: str) -> str:
    if not value:
        return "n/a"
    try:
        kb = int(value)
    except ValueError:
        return value
    if kb <= 0:
        return "n/a"
    return f"{kb / 1024:.0f}MB"


def _history_rows() -> list[tuple[str, dict[str, str]]]:
    rows: list[tuple[str, dict[str, str]]] = []
    header: list[str] = []
    schema = "unknown"
    with open(_HISTORY_CSV, newline="", encoding="utf-8") as handle:
        for raw_row in csv.reader(handle):
            if not raw_row:
                continue
            if raw_row[0] == "label":
                header = raw_row
                if _is_current_history_header(raw_row):
                    schema = "current"
                elif _is_legacy_history_header(raw_row):
                    schema = "legacy"
                else:
                    schema = "unknown"
                continue
            if not header:
                continue
            padded_row = raw_row + [""] * max(len(header) - len(raw_row), 0)
            rows.append((schema, dict(zip(header, padded_row, strict=False))))
    return rows


def _is_current_history_header(header: Sequence[str]) -> bool:
    fields = set(header)
    required_fields = {
        "label",
        "n_total",
        "n_ok",
        "n_core_ok",
        "row_status_counts",
        "score_mode",
        "avg_raw_score",
        "score_witness_rows",
        "replay_regimes",
        "timestamp",
    }
    return header[:4] == ["label", "n_total", "n_ok", "n_core_ok"] and required_fields <= fields


def _is_legacy_history_header(header: Sequence[str]) -> bool:
    return header[:6] == [
        "label",
        "n_total",
        "n_ok",
        "avg_score",
        "n_perfect",
        "timestamp",
    ]


def _show_history() -> None:
    rows = _history_rows()
    if not rows:
        print("No UK bench history rows.")
        return
    print("\n=== UK Bench History ===")
    for schema, row in rows:
        if schema == "current":
            print(
                f"{row.get('label', '')}: "
                f"score={_format_history_percent(row.get('avg_score', ''))} "
                f"mode={row.get('score_mode', 'unknown')} "
                f"ok={row.get('n_ok', '0')}/{row.get('n_total', '0')} "
                f"core={row.get('n_core_ok', '0')} "
                f"perfect={row.get('n_perfect', '0')} "
                f"raw={_format_history_percent(row.get('avg_raw_score', ''))} "
                f"replay={_format_history_percent(row.get('avg_replay_score', ''))} "
                f"commencement={_format_history_percent(row.get('avg_commencement_score', ''))} "
                f"witness_rows={row.get('score_witness_rows', '0')} "
                f"max_rss={_format_history_rss_mb(row.get('max_process_maxrss_kb', ''))} "
                f"rss_row={row.get('max_process_maxrss_statute_id', '') or 'n/a'} "
                f"at={row.get('timestamp', '')}"
            )
            print(
                "  evidence: "
                f"source_parse_obs={row.get('source_parse_observations', '0')} "
                f"source_parse_rejections={row.get('source_parse_rejections', '0')} "
                f"source_acquisition_obs={row.get('source_acquisition_observations', '0')} "
                f"source_acquisition_rejections={row.get('source_acquisition_rejections', '0')} "
                f"bench_exceptions={row.get('bench_exceptions', '0')} "
                f"feed_obs={row.get('effect_feed_observations', '0')} "
                f"feed_rejections={row.get('effect_feed_rejections', '0')} "
                f"authority_obs={row.get('authority_observations', '0')} "
                f"authority_blocking_rejections={row.get('authority_rejections', '0')} "
                f"lowering_obs={row.get('lowering_observations', '0')} "
                f"lowering_rejections={row.get('lowering_rejections', '0')} "
                f"blocking_lowering={row.get('blocking_lowering_rejections', '0')} "
                f"adjudications={row.get('replay_adjudications', '0')} "
                f"residual_section_claims={row.get('uk_residual_section_claims', '0')} "
                f"replay_errors={row.get('n_replay_errors', '0')} "
                f"commencement_errors={row.get('n_commencement_errors', '0')}"
            )
            row_status_counts = row.get("row_status_counts", "")
            enacted_source_counts = row.get("enacted_source_status_counts", "")
            oracle_source_counts = row.get("oracle_source_status_counts", "")
            if (
                (row_status_counts and row_status_counts != "{}")
                or (enacted_source_counts and enacted_source_counts != "{}")
                or (oracle_source_counts and oracle_source_counts != "{}")
            ):
                print(
                    "  source_status: "
                    f"rows={row_status_counts or '{}'} "
                    f"enacted={enacted_source_counts or '{}'} "
                    f"oracle={oracle_source_counts or '{}'}"
                )
            observation_rules = row.get("effect_feed_observation_rules", "")
            source_parse_observation_rules = row.get("source_parse_observation_rules", "")
            if source_parse_observation_rules and source_parse_observation_rules != "{}":
                print(f"  source_parse_observation_rules: {source_parse_observation_rules}")
            source_parse_rejection_rules = row.get("source_parse_rejection_rules", "")
            if source_parse_rejection_rules and source_parse_rejection_rules != "{}":
                print(f"  source_parse_rejection_rules: {source_parse_rejection_rules}")
            effect_source_pathology_counts = row.get("effect_source_pathology_counts", "")
            if effect_source_pathology_counts and effect_source_pathology_counts != "{}":
                print(f"  effect_source_pathology_counts: {effect_source_pathology_counts}")
            manual_compile_status_counts = row.get("manual_compile_status_counts", "")
            if manual_compile_status_counts and manual_compile_status_counts != "{}":
                print(f"  manual_compile_status_counts: {manual_compile_status_counts}")
            manual_compile_rule_counts = row.get("manual_compile_rule_counts", "")
            if manual_compile_rule_counts and manual_compile_rule_counts != "{}":
                print(f"  manual_compile_rule_counts: {manual_compile_rule_counts}")
            source_acquisition_observation_rules = row.get(
                "source_acquisition_observation_rules",
                "",
            )
            if (
                source_acquisition_observation_rules
                and source_acquisition_observation_rules != "{}"
            ):
                print(
                    "  source_acquisition_observation_rules: "
                    f"{source_acquisition_observation_rules}"
                )
            source_acquisition_rejection_rules = row.get("source_acquisition_rejection_rules", "")
            if source_acquisition_rejection_rules and source_acquisition_rejection_rules != "{}":
                print(f"  source_acquisition_rejection_rules: {source_acquisition_rejection_rules}")
            bench_exception_rules = row.get("bench_exception_rules", "")
            if bench_exception_rules and bench_exception_rules != "{}":
                print(f"  bench_exception_rules: {bench_exception_rules}")
            if observation_rules and observation_rules != "{}":
                print(f"  feed_observation_rules: {observation_rules}")
            feed_rejection_rules = row.get("effect_feed_rejection_rules", "")
            if feed_rejection_rules and feed_rejection_rules != "{}":
                print(f"  feed_rejection_rules: {feed_rejection_rules}")
            authority_observation_rules = row.get("authority_observation_rules", "")
            if authority_observation_rules and authority_observation_rules != "{}":
                print(f"  authority_observation_rules: {authority_observation_rules}")
            authority_rules = row.get("authority_rejection_rules", "")
            if authority_rules and authority_rules != "{}":
                print(f"  authority_blocking_rejection_rules: {authority_rules}")
            lowering_observation_rules = row.get("lowering_observation_rules", "")
            if lowering_observation_rules and lowering_observation_rules != "{}":
                print(f"  lowering_observation_rules: {lowering_observation_rules}")
            lowering_rules = row.get("lowering_rejection_rules", "")
            if lowering_rules and lowering_rules != "{}":
                print(f"  lowering_rejection_rules: {lowering_rules}")
            blocking_lowering_rules = row.get("blocking_lowering_rejection_rules", "")
            if blocking_lowering_rules and blocking_lowering_rules != "{}":
                print(f"  blocking_lowering_rejection_rules: {blocking_lowering_rules}")
            adjudication_kinds = row.get("replay_adjudication_kinds", "")
            if adjudication_kinds and adjudication_kinds != "{}":
                print(f"  replay_adjudication_kinds: {adjudication_kinds}")
            adjudication_buckets = row.get("replay_adjudication_buckets", "")
            if adjudication_buckets and adjudication_buckets != "{}":
                print(f"  replay_adjudication_buckets: {adjudication_buckets}")
            residual_claim_tiers = row.get("uk_residual_claim_tiers", "")
            if residual_claim_tiers and residual_claim_tiers != "{}":
                print(f"  uk_residual_claim_tiers: {residual_claim_tiers}")
            residual_claim_kinds = row.get("uk_residual_claim_kinds", "")
            if residual_claim_kinds and residual_claim_kinds != "{}":
                print(f"  uk_residual_claim_kinds: {residual_claim_kinds}")
            regimes = row.get("replay_regimes", "")
            if regimes and regimes != "{}":
                print(f"  regimes: {regimes}")
        elif schema == "legacy":
            print(
                f"{row.get('label', '')}: "
                f"score={_format_history_percent(row.get('avg_score', ''))} "
                f"ok={row.get('n_ok', '0')}/{row.get('n_total', '0')} "
                f"perfect={row.get('n_perfect', '0')} "
                f"at={row.get('timestamp', '')} "
                "schema=legacy"
            )
        else:
            print(", ".join(f"{key}={value}" for key, value in row.items()))


def _save_results(results: list[_BenchResult], label: str) -> None:
    _BENCH_DIR.mkdir(parents=True, exist_ok=True)
    out_path = _BENCH_DIR / f"{label}.csv"

    has_replay = any(
        r.replay_score >= 0.0
        or r.replay_commencement_score >= 0.0
        or r.n_ops != 0
        or r.replay_error
        or r.replay_adjudication_count
        for r in results
    )
    has_text = any(r.text_score >= 0.0 for r in results)
    has_commencement = any(
        r.commencement_score >= 0.0 or r.replay_commencement_score >= 0.0
        for r in results
    )
    has_commencement_error = any(r.commencement_error for r in results)

    with open(out_path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        # When commencement is active, lead with commencement_score as primary
        # "score" column and keep raw EID score as "raw_score".
        if has_commencement:
            headers = [
                "statute_id",
                "act_type",
                "year",
                "n_effects",
                "n_effect_feed_pages",
                "n_effect_rows",
                "effect_feed_rejection_count",
                "effect_feed_rejection_rule_counts",
                "effect_feed_observation_count",
                "effect_feed_observation_rule_counts",
                "effect_feed_count_error",
                "bench_exception_count",
                "bench_exception_rule_counts",
                "bench_exception_observations",
                "source_parse_rejection_count",
                "source_parse_rejection_rule_counts",
                "source_parse_observation_count",
                "source_parse_observation_rule_counts",
                "effect_source_pathology_counts",
                "manual_compile_status_counts",
                "manual_compile_rule_counts",
                "source_acquisition_observation_count",
                "source_acquisition_observation_rule_counts",
                "source_acquisition_rejection_count",
                "source_acquisition_rejection_rule_counts",
                "enacted_source_status",
                "oracle_source_status",
                "enacted_source_size",
                "oracle_source_size",
                "enacted_source_sha256",
                "oracle_source_sha256",
                "enacted_source_url",
                "oracle_source_url",
                "n_enacted_eids",
                "n_oracle_eids",
                "n_common",
                "score",
                "raw_score",
                "n_commenced_eids",
                "bench_status",
                "error",
                "comparison_class",
                "core_benchmark",
                "duration_s",
                "process_maxrss_kb",
                _PHASE_TIMING_TOTAL_HEADER,
                *_PHASE_TIMING_HEADERS,
            ]
        else:
            headers = [
                "statute_id",
                "act_type",
                "year",
                "n_effects",
                "n_effect_feed_pages",
                "n_effect_rows",
                "effect_feed_rejection_count",
                "effect_feed_rejection_rule_counts",
                "effect_feed_observation_count",
                "effect_feed_observation_rule_counts",
                "effect_feed_count_error",
                "bench_exception_count",
                "bench_exception_rule_counts",
                "bench_exception_observations",
                "source_parse_rejection_count",
                "source_parse_rejection_rule_counts",
                "source_parse_observation_count",
                "source_parse_observation_rule_counts",
                "effect_source_pathology_counts",
                "manual_compile_status_counts",
                "manual_compile_rule_counts",
                "source_acquisition_observation_count",
                "source_acquisition_observation_rule_counts",
                "source_acquisition_rejection_count",
                "source_acquisition_rejection_rule_counts",
                "enacted_source_status",
                "oracle_source_status",
                "enacted_source_size",
                "oracle_source_size",
                "enacted_source_sha256",
                "oracle_source_sha256",
                "enacted_source_url",
                "oracle_source_url",
                "n_enacted_eids",
                "n_oracle_eids",
                "n_common",
                "score",
                "bench_status",
                "error",
                "comparison_class",
                "core_benchmark",
                "duration_s",
                "process_maxrss_kb",
                _PHASE_TIMING_TOTAL_HEADER,
                *_PHASE_TIMING_HEADERS,
            ]
        if has_replay:
            if has_commencement:
                headers += [
                    "n_replayed_eids",
                    "n_replay_common",
                    "replay_score",
                    "replay_commencement_score",
                    "n_ops",
                    "replay_error",
                    "replay_adjudication_count",
                    "replay_adjudication_kind_counts",
                    "uk_residual_claim_tier",
                    "uk_residual_claim_kind",
                    "uk_residual_claim_comparison_class",
                    "uk_residual_claim_core_comparison",
                    "uk_residual_only_in_replayed_count",
                    "uk_residual_only_in_oracle_count",
                    "uk_residual_section_claim_count",
                    "uk_residual_section_claim_emitted",
                    "oracle_alignment_changed_count",
                    "oracle_alignment_oracle_assigned_count",
                    "oracle_alignment_local_fallback_count",
                    "oracle_alignment_transparent_wrapper_cleared_count",
                    "oracle_alignment_before_node_count",
                    "oracle_alignment_after_node_count",
                    "oracle_alignment_node_count_mismatch",
                    "oracle_alignment_match_method_counts",
                    "uk_metadata_backfill_enabled",
                    "uk_oracle_alignment_enabled",
                    "uk_metadata_only_effects_enabled",
                    "uk_applicability_mode",
                    "uk_authority_mode",
                    "uk_source_purity_lane",
                    "uk_source_semantics_clean",
                    "uk_source_first_candidate",
                    "uk_source_first_candidate_reasons",
                    "uk_authority_observation_count",
                    "uk_authority_observation_rule_counts",
                    "uk_authority_rejection_count",
                    "uk_authority_rejection_rule_counts",
                    "lowering_observation_count",
                    "lowering_observation_rule_counts",
                    "lowering_rejection_count",
                    "lowering_rejection_rule_counts",
                    "blocking_lowering_rejection_count",
                    "blocking_lowering_rejection_rule_counts",
                ]
            else:
                headers += [
                    "n_replayed_eids",
                    "n_replay_common",
                    "replay_score",
                    "n_ops",
                    "replay_error",
                    "replay_adjudication_count",
                    "replay_adjudication_kind_counts",
                    "uk_residual_claim_tier",
                    "uk_residual_claim_kind",
                    "uk_residual_claim_comparison_class",
                    "uk_residual_claim_core_comparison",
                    "uk_residual_only_in_replayed_count",
                    "uk_residual_only_in_oracle_count",
                    "uk_residual_section_claim_count",
                    "uk_residual_section_claim_emitted",
                    "oracle_alignment_changed_count",
                    "oracle_alignment_oracle_assigned_count",
                    "oracle_alignment_local_fallback_count",
                    "oracle_alignment_transparent_wrapper_cleared_count",
                    "oracle_alignment_before_node_count",
                    "oracle_alignment_after_node_count",
                    "oracle_alignment_node_count_mismatch",
                    "oracle_alignment_match_method_counts",
                    "uk_metadata_backfill_enabled",
                    "uk_oracle_alignment_enabled",
                    "uk_metadata_only_effects_enabled",
                    "uk_applicability_mode",
                    "uk_authority_mode",
                    "uk_source_purity_lane",
                    "uk_source_semantics_clean",
                    "uk_source_first_candidate",
                    "uk_source_first_candidate_reasons",
                    "uk_authority_observation_count",
                    "uk_authority_observation_rule_counts",
                    "uk_authority_rejection_count",
                    "uk_authority_rejection_rule_counts",
                    "lowering_observation_count",
                    "lowering_observation_rule_counts",
                    "lowering_rejection_count",
                    "lowering_rejection_rule_counts",
                    "blocking_lowering_rejection_count",
                    "blocking_lowering_rejection_rule_counts",
                ]
        if has_commencement_error:
            headers += ["commencement_error"]
        if has_text:
            headers += ["text_score", "n_text_compared", "replay_text_score"]
        w.writerow(headers)
        for r in results:
            # Primary score = commencement_score when available, else raw score.
            primary_score = _bench_primary_score(r, has_commencement=has_commencement)
            if has_commencement:
                row = [
                    r.statute_id,
                    r.act_type,
                    r.year,
                    r.n_effects,
                    r.n_effect_feed_pages or r.n_effects,
                    r.n_effect_rows,
                    r.effect_feed_rejection_count,
                    json.dumps(r.effect_feed_rejection_rule_counts, sort_keys=True),
                    r.effect_feed_observation_count,
                    json.dumps(r.effect_feed_observation_rule_counts, sort_keys=True),
                    r.effect_feed_count_error,
                    r.bench_exception_count,
                    json.dumps(r.bench_exception_rule_counts, sort_keys=True),
                    json.dumps(list(r.bench_exception_observations), sort_keys=True),
                    r.source_parse_rejection_count,
                    json.dumps(r.source_parse_rejection_rule_counts, sort_keys=True),
                    r.source_parse_observation_count,
                    json.dumps(r.source_parse_observation_rule_counts, sort_keys=True),
                    json.dumps(r.effect_source_pathology_counts, sort_keys=True),
                    json.dumps(r.manual_compile_status_counts, sort_keys=True),
                    json.dumps(r.manual_compile_rule_counts, sort_keys=True),
                    r.source_acquisition_observation_count,
                    json.dumps(r.source_acquisition_observation_rule_counts, sort_keys=True),
                    r.source_acquisition_rejection_count,
                    json.dumps(r.source_acquisition_rejection_rule_counts, sort_keys=True),
                    r.enacted_source_status,
                    r.oracle_source_status,
                    r.enacted_source_size,
                    r.oracle_source_size,
                    r.enacted_source_sha256,
                    r.oracle_source_sha256,
                    r.enacted_source_url,
                    r.oracle_source_url,
                    r.n_enacted_eids,
                    r.n_oracle_eids,
                    r.n_common,
                    f"{primary_score:.4f}",
                    f"{r.score:.4f}",
                    r.n_commenced_eids,
                    r.bench_status,
                    r.error,
                    r.comparison_class,
                    "1" if r.core_benchmark else "0",
                    f"{r.duration_s:.3f}",
                    r.process_maxrss_kb,
                    *_phase_timing_csv_values(r),
                ]
            else:
                row = [
                    r.statute_id,
                    r.act_type,
                    r.year,
                    r.n_effects,
                    r.n_effect_feed_pages or r.n_effects,
                    r.n_effect_rows,
                    r.effect_feed_rejection_count,
                    json.dumps(r.effect_feed_rejection_rule_counts, sort_keys=True),
                    r.effect_feed_observation_count,
                    json.dumps(r.effect_feed_observation_rule_counts, sort_keys=True),
                    r.effect_feed_count_error,
                    r.bench_exception_count,
                    json.dumps(r.bench_exception_rule_counts, sort_keys=True),
                    json.dumps(list(r.bench_exception_observations), sort_keys=True),
                    r.source_parse_rejection_count,
                    json.dumps(r.source_parse_rejection_rule_counts, sort_keys=True),
                    r.source_parse_observation_count,
                    json.dumps(r.source_parse_observation_rule_counts, sort_keys=True),
                    json.dumps(r.effect_source_pathology_counts, sort_keys=True),
                    json.dumps(r.manual_compile_status_counts, sort_keys=True),
                    json.dumps(r.manual_compile_rule_counts, sort_keys=True),
                    r.source_acquisition_observation_count,
                    json.dumps(r.source_acquisition_observation_rule_counts, sort_keys=True),
                    r.source_acquisition_rejection_count,
                    json.dumps(r.source_acquisition_rejection_rule_counts, sort_keys=True),
                    r.enacted_source_status,
                    r.oracle_source_status,
                    r.enacted_source_size,
                    r.oracle_source_size,
                    r.enacted_source_sha256,
                    r.oracle_source_sha256,
                    r.enacted_source_url,
                    r.oracle_source_url,
                    r.n_enacted_eids,
                    r.n_oracle_eids,
                    r.n_common,
                    f"{r.score:.4f}",
                    r.bench_status,
                    r.error,
                    r.comparison_class,
                    "1" if r.core_benchmark else "0",
                    f"{r.duration_s:.3f}",
                    r.process_maxrss_kb,
                    *_phase_timing_csv_values(r),
                ]
            if has_replay:
                if has_commencement:
                    row += [
                        r.n_replayed_eids,
                        r.n_replay_common,
                        f"{r.replay_score:.4f}" if r.replay_score >= 0.0 else "",
                        f"{r.replay_commencement_score:.4f}" if r.replay_commencement_score >= 0.0 else "",
                        r.n_ops,
                        r.replay_error,
                        r.replay_adjudication_count,
                        json.dumps(r.replay_adjudication_kind_counts, sort_keys=True),
                        r.uk_residual_claim_tier,
                        r.uk_residual_claim_kind,
                        r.uk_residual_claim_comparison_class,
                        "1" if r.uk_residual_claim_core_comparison else "0",
                        r.uk_residual_only_in_replayed_count,
                        r.uk_residual_only_in_oracle_count,
                        r.uk_residual_section_claim_count,
                        "1" if r.uk_residual_section_claim_emitted else "0",
                        r.oracle_alignment_changed_count,
                        r.oracle_alignment_oracle_assigned_count,
                        r.oracle_alignment_local_fallback_count,
                        r.oracle_alignment_transparent_wrapper_cleared_count,
                        r.oracle_alignment_before_node_count,
                        r.oracle_alignment_after_node_count,
                        "1" if r.oracle_alignment_node_count_mismatch else "0",
                        json.dumps(r.oracle_alignment_match_method_counts, sort_keys=True),
                        "1" if r.uk_metadata_backfill_enabled else "0",
                        "1" if r.uk_oracle_alignment_enabled else "0",
                        "1" if r.uk_metadata_only_effects_enabled else "0",
                        r.uk_applicability_mode,
                        r.uk_authority_mode,
                        r.uk_source_purity_lane,
                        "1" if r.uk_source_semantics_clean else "0",
                        "1" if r.uk_source_first_candidate else "0",
                        json.dumps(list(r.uk_source_first_candidate_reasons), sort_keys=True),
                        r.uk_authority_observation_count,
                        json.dumps(r.uk_authority_observation_rule_counts, sort_keys=True),
                        r.uk_authority_rejection_count,
                        json.dumps(r.uk_authority_rejection_rule_counts, sort_keys=True),
                        r.lowering_observation_count,
                        json.dumps(r.lowering_observation_rule_counts, sort_keys=True),
                        r.lowering_rejection_count,
                        json.dumps(r.lowering_rejection_rule_counts, sort_keys=True),
                        r.blocking_lowering_rejection_count,
                        json.dumps(r.blocking_lowering_rejection_rule_counts, sort_keys=True),
                    ]
                else:
                    row += [
                        r.n_replayed_eids,
                        r.n_replay_common,
                        f"{r.replay_score:.4f}" if r.replay_score >= 0.0 else "",
                        r.n_ops,
                        r.replay_error,
                        r.replay_adjudication_count,
                        json.dumps(r.replay_adjudication_kind_counts, sort_keys=True),
                        r.uk_residual_claim_tier,
                        r.uk_residual_claim_kind,
                        r.uk_residual_claim_comparison_class,
                        "1" if r.uk_residual_claim_core_comparison else "0",
                        r.uk_residual_only_in_replayed_count,
                        r.uk_residual_only_in_oracle_count,
                        r.uk_residual_section_claim_count,
                        "1" if r.uk_residual_section_claim_emitted else "0",
                        r.oracle_alignment_changed_count,
                        r.oracle_alignment_oracle_assigned_count,
                        r.oracle_alignment_local_fallback_count,
                        r.oracle_alignment_transparent_wrapper_cleared_count,
                        r.oracle_alignment_before_node_count,
                        r.oracle_alignment_after_node_count,
                        "1" if r.oracle_alignment_node_count_mismatch else "0",
                        json.dumps(r.oracle_alignment_match_method_counts, sort_keys=True),
                        "1" if r.uk_metadata_backfill_enabled else "0",
                        "1" if r.uk_oracle_alignment_enabled else "0",
                        "1" if r.uk_metadata_only_effects_enabled else "0",
                        r.uk_applicability_mode,
                        r.uk_authority_mode,
                        r.uk_source_purity_lane,
                        "1" if r.uk_source_semantics_clean else "0",
                        "1" if r.uk_source_first_candidate else "0",
                        json.dumps(list(r.uk_source_first_candidate_reasons), sort_keys=True),
                        r.uk_authority_observation_count,
                        json.dumps(r.uk_authority_observation_rule_counts, sort_keys=True),
                        r.uk_authority_rejection_count,
                        json.dumps(r.uk_authority_rejection_rule_counts, sort_keys=True),
                        r.lowering_observation_count,
                        json.dumps(r.lowering_observation_rule_counts, sort_keys=True),
                        r.lowering_rejection_count,
                        json.dumps(r.lowering_rejection_rule_counts, sort_keys=True),
                        r.blocking_lowering_rejection_count,
                        json.dumps(r.blocking_lowering_rejection_rule_counts, sort_keys=True),
                    ]
            if has_commencement_error:
                row += [r.commencement_error]
            if has_text:
                row += [
                    f"{r.text_score:.4f}" if r.text_score >= 0.0 else "",
                    r.n_text_compared,
                    f"{r.replay_text_score:.4f}" if r.replay_text_score >= 0.0 else "",
                ]
            w.writerow(row)

    print(f"\nResults saved: {out_path}")
    score_witness_count = _save_score_witness_rows(results, label)
    if score_witness_count:
        print(
            f"Score witnesses saved: {_score_witness_path(label)} "
            f"rows={score_witness_count}"
        )
    diagnostic_count = _save_bench_diagnostic_rows(results, label)
    if diagnostic_count:
        print(
            f"Bench diagnostics saved: {_bench_diagnostics_path(label)} "
            f"rows={diagnostic_count}"
        )
        report_acc = _BenchRunAccumulator(
            has_commencement=any(
                r.commencement_score >= 0.0
                for r in results
                if r.bench_status == "OK" and r.n_oracle_eids > 0
            ),
        )
        for result in results:
            report_acc.feed(result)
        report_path = _write_bench_diagnostics_report(
            report_acc,
            label=label,
            diagnostic_count=diagnostic_count,
            score_witness_count=score_witness_count,
        )
        if report_path is not None:
            print(f"Bench diagnostics report saved: {report_path}")
    else:
        report_path = _bench_diagnostics_report_path(label)
        if report_path.exists():
            report_path.unlink()

    _append_history(results, label, score_witness_count)


# ---------------------------------------------------------------------------
# Show / compare
# ---------------------------------------------------------------------------


def _load_run(label: str, *, include_diagnostics: bool = True) -> list[_BenchResult]:
    path = _BENCH_DIR / f"{label}.csv"
    if not path.exists():
        print(f"No saved run with label '{label}'. Available:", file=sys.stderr)
        for p in sorted(_BENCH_DIR.glob("*.csv")):
            print(f"  {p.stem}", file=sys.stderr)
        sys.exit(1)

    diagnostic_rows_by_statute = (
        _load_bench_diagnostic_rows(label) if include_diagnostics else {}
    )
    results = []
    with open(path, encoding="utf-8") as f:
        reader = csv.DictReader(f)
        has_raw_score_col = "raw_score" in (reader.fieldnames or [])
        for row in reader:
            statute_id = row["statute_id"]
            n_commenced_eids = int(row.get("n_commenced_eids") or "0")
            manifest_outcome = None
            if "manifest_disposition" in row:
                disposition = row["manifest_disposition"]
                reason = row["manifest_withheld_reason"]
                if "manifest_enacted_lens" in row:
                    lens = row["manifest_enacted_lens"]
                elif row["bench_status"] != "OK" or int(row["n_oracle_eids"]) == 0:
                    lens = ""
                elif has_raw_score_col:
                    # Earlier manifest CSVs wrote the count but omitted the lens.
                    lens = "in-force" if n_commenced_eids > 0 else "unfiltered fallback"
                else:
                    lens = "unfiltered"
                if (
                    disposition not in {"scored", "withheld"}
                    or reason is None
                    or bool(reason) != (disposition == "withheld")
                    or lens not in {"", "in-force", "unfiltered", "unfiltered fallback"}
                ):
                    raise ValueError(f"Invalid manifest outcome in {path} for {statute_id}")
                manifest_outcome = _ManifestBenchOutcome(lens, reason)
            diagnostic_rows = diagnostic_rows_by_statute.get(statute_id, {})
            rs_raw = row.get("replay_score", "")
            replay_score = float(rs_raw) if rs_raw else -1.0
            n_ops_raw = row.get("n_ops", "0")
            n_ops = int(n_ops_raw) if n_ops_raw else 0
            replay_adjudication_count = int(row.get("replay_adjudication_count", "0") or 0)
            raw_replay_adjudication_kind_counts = row.get("replay_adjudication_kind_counts", "")
            replay_adjudication_kind_counts: dict[str, int] = {}
            if raw_replay_adjudication_kind_counts:
                parsed_replay_adjudication_kind_counts = json.loads(raw_replay_adjudication_kind_counts)
                if isinstance(parsed_replay_adjudication_kind_counts, dict):
                    replay_adjudication_kind_counts = {
                        str(kind): int(count)
                        for kind, count in parsed_replay_adjudication_kind_counts.items()
                        if isinstance(count, int)
                    }
            residual_claim_fields_present = "uk_residual_claim_tier" in row
            uk_residual_claim_tier = row.get("uk_residual_claim_tier", "") or "UNRESOLVED"
            uk_residual_claim_kind = (
                row.get("uk_residual_claim_kind", "")
                or ("unknown_legacy_missing" if not residual_claim_fields_present else "unknown")
            )
            uk_residual_claim_comparison_class = row.get("uk_residual_claim_comparison_class", "")
            uk_residual_claim_core_comparison = row.get(
                "uk_residual_claim_core_comparison",
                "0",
            ) in ("1", "True", "true")
            uk_residual_only_in_replayed_count = int(
                row.get("uk_residual_only_in_replayed_count", "0") or 0
            )
            uk_residual_only_in_oracle_count = int(
                row.get("uk_residual_only_in_oracle_count", "0") or 0
            )
            uk_residual_section_claim_count = int(
                row.get("uk_residual_section_claim_count", "0") or 0
            )
            uk_residual_section_claim_emitted = row.get(
                "uk_residual_section_claim_emitted",
                "0",
            ) in ("1", "True", "true")
            ts_raw = row.get("text_score", "")
            text_score = float(ts_raw) if ts_raw else -1.0
            rts_raw = row.get("replay_text_score", "")
            replay_text_score = float(rts_raw) if rts_raw else -1.0
            n_text_cmp_raw = row.get("n_text_compared", "0")
            n_text_compared = int(n_text_cmp_raw) if n_text_cmp_raw else 0
            # commencement_score is stored in the 'score' column (primary) when the
            # CSV has a 'raw_score' column (commencement-mode run).  A dedicated
            # 'commencement_score' column does not exist in the CSV — the save/load
            # convention is: score=commencement, raw_score=raw EID score when
            # commencement was active.
            if manifest_outcome is not None and manifest_outcome.enacted_lens != "in-force":
                # A raw fallback can occupy the CSV's score column.
                commencement_score = -1.0
            elif has_raw_score_col:
                # score column = commencement score when commenced EIDs exist;
                # with n_commenced_eids == 0 the row fell back to raw score.
                if "n_commenced_eids" in row and n_commenced_eids == 0:
                    commencement_score = -1.0
                else:
                    commencement_score = float(row["score"])
            else:
                cs_raw = row.get("commencement_score", "")
                commencement_score = float(cs_raw) if cs_raw else -1.0
            rcs_raw = row.get("replay_commencement_score", "")
            replay_commencement_score = float(rcs_raw) if rcs_raw else -1.0
            # When raw_score column is present, r.score holds the raw EID score
            # so that _print_report comparisons (r.replay_score vs r.score) remain
            # consistent (both are raw scores in the non-commencement branch).
            raw_score_val = float(row["raw_score"]) if has_raw_score_col else float(row["score"])
            n_effects = int(row["n_effects"])
            n_effect_feed_pages = int(row.get("n_effect_feed_pages", n_effects) or n_effects)
            n_effect_rows = int(row.get("n_effect_rows", n_effects) or n_effects)
            effect_feed_rejection_count = int(row.get("effect_feed_rejection_count", "0") or 0)
            effect_feed_rejection_rule_counts = _parse_json_rule_counts(
                row.get("effect_feed_rejection_rule_counts", "")
            )
            effect_feed_observation_count = int(row.get("effect_feed_observation_count", "0") or 0)
            effect_feed_observation_rule_counts = _parse_json_rule_counts(
                row.get("effect_feed_observation_rule_counts", "")
            )
            effect_feed_count_error = row.get("effect_feed_count_error", "")
            bench_exception_count = int(row.get("bench_exception_count", "0") or 0)
            bench_exception_rule_counts = _parse_json_rule_counts(
                row.get("bench_exception_rule_counts", "")
            )
            bench_exception_observations = _parse_json_observation_rows(
                row.get("bench_exception_observations", "")
            )
            if not bench_exception_observations:
                bench_exception_observations = diagnostic_rows.get("bench_exception", ())
            source_parse_observations = diagnostic_rows.get("source_parse", ())
            effect_feed_observations = diagnostic_rows.get("effect_feed", ())
            effect_diagnostics = (
                diagnostic_rows.get("source_acquisition", ())
                + diagnostic_rows.get("effect_source_pathology", ())
                + diagnostic_rows.get("manual_compile_frontier", ())
                + diagnostic_rows.get("effect_diagnostic", ())
            )
            uk_authority_observations = diagnostic_rows.get("authority", ())
            lowering_rejections = diagnostic_rows.get("lowering", ())
            replay_adjudications = diagnostic_rows.get("replay_adjudication", ())
            source_parse_rejection_count = int(row.get("source_parse_rejection_count", "0") or 0)
            source_parse_rejection_rule_counts = _parse_json_rule_counts(
                row.get("source_parse_rejection_rule_counts", "")
            )
            source_parse_observation_count = int(row.get("source_parse_observation_count", "0") or 0)
            source_parse_observation_rule_counts = _parse_json_rule_counts(
                row.get("source_parse_observation_rule_counts", "")
            )
            effect_source_pathology_counts = _parse_json_rule_counts(
                row.get("effect_source_pathology_counts", "")
            )
            manual_compile_status_counts = _parse_json_rule_counts(
                row.get("manual_compile_status_counts", "")
            )
            manual_compile_rule_counts = _parse_json_rule_counts(
                row.get("manual_compile_rule_counts", "")
            )
            source_acquisition_observation_count = int(
                row.get("source_acquisition_observation_count", "0") or 0
            )
            source_acquisition_observation_rule_counts = _parse_json_rule_counts(
                row.get("source_acquisition_observation_rule_counts", "")
            )
            source_acquisition_rejection_count = int(row.get("source_acquisition_rejection_count", "0") or 0)
            source_acquisition_rejection_rule_counts = _parse_json_rule_counts(
                row.get("source_acquisition_rejection_rule_counts", "")
            )
            enacted_source_status = row.get("enacted_source_status") or "unknown"
            oracle_source_status = row.get("oracle_source_status") or "unknown"
            enacted_source_size = int(row.get("enacted_source_size", "0") or 0)
            oracle_source_size = int(row.get("oracle_source_size", "0") or 0)
            enacted_source_sha256 = row.get("enacted_source_sha256") or ""
            oracle_source_sha256 = row.get("oracle_source_sha256") or ""
            enacted_source_url = (
                row.get("enacted_source_url")
                or f"{_LEG_BASE}/{row['statute_id']}/enacted/data.xml"
            )
            oracle_source_url = row.get("oracle_source_url") or f"{_LEG_BASE}/{row['statute_id']}/data.xml"
            oracle_alignment_changed_count = int(row.get("oracle_alignment_changed_count", "0") or 0)
            oracle_alignment_oracle_assigned_count = int(
                row.get("oracle_alignment_oracle_assigned_count", "0") or 0
            )
            oracle_alignment_local_fallback_count = int(
                row.get("oracle_alignment_local_fallback_count", "0") or 0
            )
            oracle_alignment_transparent_wrapper_cleared_count = int(
                row.get("oracle_alignment_transparent_wrapper_cleared_count", "0") or 0
            )
            oracle_alignment_before_node_count = int(
                row.get("oracle_alignment_before_node_count", "0") or 0
            )
            oracle_alignment_after_node_count = int(
                row.get("oracle_alignment_after_node_count", "0") or 0
            )
            oracle_alignment_node_count_mismatch = row.get(
                "oracle_alignment_node_count_mismatch",
                "0",
            ) in (
                "1",
                "True",
                "true",
            )
            raw_alignment_match_method_counts = row.get("oracle_alignment_match_method_counts", "")
            oracle_alignment_match_method_counts: dict[str, int] = {}
            if raw_alignment_match_method_counts:
                parsed_method_counts = json.loads(raw_alignment_match_method_counts)
                if isinstance(parsed_method_counts, dict):
                    oracle_alignment_match_method_counts = {
                        str(method): int(count)
                        for method, count in parsed_method_counts.items()
                        if isinstance(count, int)
                    }
            uk_metadata_backfill_enabled = row.get("uk_metadata_backfill_enabled", "1") in (
                "1",
                "True",
                "true",
            )
            uk_oracle_alignment_enabled = row.get("uk_oracle_alignment_enabled", "1") in (
                "1",
                "True",
                "true",
            )
            uk_metadata_only_effects_enabled = row.get(
                "uk_metadata_only_effects_enabled",
                "1",
            ) in (
                "1",
                "True",
                "true",
            )
            uk_applicability_mode = row.get("uk_applicability_mode") or "effective_date_plus_feed_applied"
            uk_authority_mode = row.get("uk_authority_mode") or "current_mixed"
            uk_source_purity_lane = row.get("uk_source_purity_lane", "")
            uk_source_semantics_clean = row.get("uk_source_semantics_clean", "0") in (
                "1",
                "True",
                "true",
            )
            uk_source_first_candidate = row.get("uk_source_first_candidate", "0") in (
                "1",
                "True",
                "true",
            )
            raw_source_first_candidate_reasons = row.get(
                "uk_source_first_candidate_reasons",
                "",
            )
            uk_source_first_candidate_reasons: tuple[str, ...] = ()
            if raw_source_first_candidate_reasons:
                parsed_source_first_candidate_reasons = json.loads(
                    raw_source_first_candidate_reasons
                )
                if isinstance(parsed_source_first_candidate_reasons, list):
                    uk_source_first_candidate_reasons = tuple(
                        str(reason) for reason in parsed_source_first_candidate_reasons
                    )
            uk_authority_observation_count = int(row.get("uk_authority_observation_count", "0") or 0)
            raw_authority_observation_rule_counts = row.get("uk_authority_observation_rule_counts", "")
            uk_authority_observation_rule_counts: dict[str, int] = {}
            if raw_authority_observation_rule_counts:
                parsed_authority_observation_rule_counts = json.loads(
                    raw_authority_observation_rule_counts
                )
                if isinstance(parsed_authority_observation_rule_counts, dict):
                    uk_authority_observation_rule_counts = {
                        str(rule_id): int(count)
                        for rule_id, count in parsed_authority_observation_rule_counts.items()
                        if isinstance(count, int)
                    }
            uk_authority_rejection_count = int(row.get("uk_authority_rejection_count", "0") or 0)
            raw_authority_rejection_rule_counts = row.get("uk_authority_rejection_rule_counts", "")
            uk_authority_rejection_rule_counts: dict[str, int] = {}
            if raw_authority_rejection_rule_counts:
                parsed_authority_rule_counts = json.loads(raw_authority_rejection_rule_counts)
                if isinstance(parsed_authority_rule_counts, dict):
                    uk_authority_rejection_rule_counts = {
                        str(rule_id): int(count)
                        for rule_id, count in parsed_authority_rule_counts.items()
                        if isinstance(count, int)
                    }
            lowering_rejection_count = int(row.get("lowering_rejection_count", "0") or 0)
            raw_lowering_rejection_rule_counts = row.get("lowering_rejection_rule_counts", "")
            lowering_rejection_rule_counts: dict[str, int] = {}
            if raw_lowering_rejection_rule_counts:
                parsed_lowering_rule_counts = json.loads(raw_lowering_rejection_rule_counts)
                if isinstance(parsed_lowering_rule_counts, dict):
                    lowering_rejection_rule_counts = {
                        str(rule_id): int(count)
                        for rule_id, count in parsed_lowering_rule_counts.items()
                        if isinstance(count, int)
                    }
            lowering_observation_count = int(
                row.get("lowering_observation_count", "") or lowering_rejection_count
            )
            raw_lowering_observation_rule_counts = row.get(
                "lowering_observation_rule_counts",
                "",
            )
            lowering_observation_rule_counts: dict[str, int] = dict(lowering_rejection_rule_counts)
            if raw_lowering_observation_rule_counts:
                parsed_lowering_observation_rule_counts = json.loads(
                    raw_lowering_observation_rule_counts
                )
                if isinstance(parsed_lowering_observation_rule_counts, dict):
                    lowering_observation_rule_counts = {
                        str(rule_id): int(count)
                        for rule_id, count in parsed_lowering_observation_rule_counts.items()
                        if isinstance(count, int)
                    }
            blocking_lowering_rejection_count = int(row.get("blocking_lowering_rejection_count", "0") or 0)
            raw_blocking_lowering_rejection_rule_counts = row.get(
                "blocking_lowering_rejection_rule_counts",
                "",
            )
            blocking_lowering_rejection_rule_counts: dict[str, int] = {}
            if raw_blocking_lowering_rejection_rule_counts:
                parsed_blocking_lowering_rule_counts = json.loads(
                    raw_blocking_lowering_rejection_rule_counts
                )
                if isinstance(parsed_blocking_lowering_rule_counts, dict):
                    blocking_lowering_rejection_rule_counts = {
                        str(rule_id): int(count)
                        for rule_id, count in parsed_blocking_lowering_rule_counts.items()
                        if isinstance(count, int)
                    }
            comparison_class = row.get("comparison_class", "")
            core_benchmark_raw = row.get("core_benchmark", "")
            if core_benchmark_raw:
                core_benchmark = core_benchmark_raw in ("1", "True", "true")
            elif comparison_class:
                core_benchmark = is_core_uk_comparison(comparison_class)
            else:
                core_benchmark = True
            duration_s = float(row.get("duration_s", "0") or 0.0)
            process_maxrss_kb = int(row.get("process_maxrss_kb", "0") or 0)
            phase_timings = _load_phase_timings(row)
            results.append(
                _BenchResult(
                    statute_id=statute_id,
                    act_type=row["act_type"],
                    year=int(row["year"]),
                    n_effects=n_effects,
                    n_effect_feed_pages=n_effect_feed_pages,
                    n_effect_rows=n_effect_rows,
                    effect_feed_rejection_count=effect_feed_rejection_count,
                    effect_feed_rejection_rule_counts=effect_feed_rejection_rule_counts,
                    effect_feed_observation_count=effect_feed_observation_count,
                    effect_feed_observation_rule_counts=effect_feed_observation_rule_counts,
                    effect_feed_observations=effect_feed_observations,
                    effect_feed_count_error=effect_feed_count_error,
                    bench_exception_count=bench_exception_count,
                    bench_exception_rule_counts=bench_exception_rule_counts,
                    bench_exception_observations=bench_exception_observations,
                    source_parse_rejection_count=source_parse_rejection_count,
                    source_parse_rejection_rule_counts=source_parse_rejection_rule_counts,
                    source_parse_observation_count=source_parse_observation_count,
                    source_parse_observation_rule_counts=source_parse_observation_rule_counts,
                    source_parse_observations=source_parse_observations,
                    effect_diagnostics=effect_diagnostics,
                    effect_source_pathology_counts=effect_source_pathology_counts,
                    manual_compile_status_counts=manual_compile_status_counts,
                    manual_compile_rule_counts=manual_compile_rule_counts,
                    source_acquisition_observation_count=source_acquisition_observation_count,
                    source_acquisition_observation_rule_counts=(
                        source_acquisition_observation_rule_counts
                    ),
                    source_acquisition_rejection_count=source_acquisition_rejection_count,
                    source_acquisition_rejection_rule_counts=source_acquisition_rejection_rule_counts,
                    enacted_source_status=enacted_source_status,
                    oracle_source_status=oracle_source_status,
                    enacted_source_size=enacted_source_size,
                    oracle_source_size=oracle_source_size,
                    enacted_source_sha256=enacted_source_sha256,
                    oracle_source_sha256=oracle_source_sha256,
                    enacted_source_url=enacted_source_url,
                    oracle_source_url=oracle_source_url,
                    n_enacted_eids=int(row["n_enacted_eids"]),
                    n_oracle_eids=int(row["n_oracle_eids"]),
                    n_common=int(row["n_common"]),
                    score=raw_score_val,
                    bench_status=row["bench_status"],
                    error=row.get("error", ""),
                    n_replayed_eids=int(row.get("n_replayed_eids", 0) or 0),
                    n_replay_common=int(row.get("n_replay_common", 0) or 0),
                    replay_score=replay_score,
                    n_ops=n_ops,
                    replay_error=row.get("replay_error", ""),
                    replay_adjudication_count=replay_adjudication_count,
                    replay_adjudication_kind_counts=replay_adjudication_kind_counts,
                    replay_adjudications=replay_adjudications,
                    uk_residual_claim_tier=uk_residual_claim_tier,
                    uk_residual_claim_kind=uk_residual_claim_kind,
                    uk_residual_claim_comparison_class=uk_residual_claim_comparison_class,
                    uk_residual_claim_core_comparison=uk_residual_claim_core_comparison,
                    uk_residual_only_in_replayed_count=uk_residual_only_in_replayed_count,
                    uk_residual_only_in_oracle_count=uk_residual_only_in_oracle_count,
                    uk_residual_section_claim_count=uk_residual_section_claim_count,
                    uk_residual_section_claim_emitted=uk_residual_section_claim_emitted,
                    oracle_alignment_changed_count=oracle_alignment_changed_count,
                    oracle_alignment_oracle_assigned_count=oracle_alignment_oracle_assigned_count,
                    oracle_alignment_local_fallback_count=oracle_alignment_local_fallback_count,
                    oracle_alignment_transparent_wrapper_cleared_count=(
                        oracle_alignment_transparent_wrapper_cleared_count
                    ),
                    oracle_alignment_before_node_count=oracle_alignment_before_node_count,
                    oracle_alignment_after_node_count=oracle_alignment_after_node_count,
                    oracle_alignment_node_count_mismatch=oracle_alignment_node_count_mismatch,
                    oracle_alignment_match_method_counts=oracle_alignment_match_method_counts,
                    uk_metadata_backfill_enabled=uk_metadata_backfill_enabled,
                    uk_oracle_alignment_enabled=uk_oracle_alignment_enabled,
                    uk_metadata_only_effects_enabled=uk_metadata_only_effects_enabled,
                    uk_applicability_mode=uk_applicability_mode,
                    uk_authority_mode=uk_authority_mode,
                    uk_source_purity_lane=uk_source_purity_lane,
                    uk_source_semantics_clean=uk_source_semantics_clean,
                    uk_source_first_candidate=uk_source_first_candidate,
                    uk_source_first_candidate_reasons=uk_source_first_candidate_reasons,
                    uk_authority_observation_count=uk_authority_observation_count,
                    uk_authority_observation_rule_counts=uk_authority_observation_rule_counts,
                    uk_authority_rejection_count=uk_authority_rejection_count,
                    uk_authority_rejection_rule_counts=uk_authority_rejection_rule_counts,
                    uk_authority_observations=uk_authority_observations,
                    lowering_observation_count=lowering_observation_count,
                    lowering_observation_rule_counts=lowering_observation_rule_counts,
                    lowering_rejection_count=lowering_rejection_count,
                    lowering_rejection_rule_counts=lowering_rejection_rule_counts,
                    blocking_lowering_rejection_count=blocking_lowering_rejection_count,
                    blocking_lowering_rejection_rule_counts=blocking_lowering_rejection_rule_counts,
                    lowering_rejections=lowering_rejections,
                    text_score=text_score,
                    n_text_compared=n_text_compared,
                    replay_text_score=replay_text_score,
                    commencement_score=commencement_score,
                    n_commenced_eids=n_commenced_eids,
                    replay_commencement_score=replay_commencement_score,
                    commencement_error=row.get("commencement_error", ""),
                    comparison_class=comparison_class,
                    core_benchmark=core_benchmark,
                    duration_s=duration_s,
                    process_maxrss_kb=process_maxrss_kb,
                    phase_timings=phase_timings,
                    manifest_outcome=manifest_outcome,
                )
            )
    return results


def _show_run(
    label: str,
    *,
    phase_timings: bool = False,
    replay_adjudication_sample_kinds: Sequence[str] = (),
    replay_adjudication_sample_limit: int = 5,
    diagnostic_sample_lane: str = "",
    diagnostic_sample_rule: str = "",
    diagnostic_sample_pattern: str = "",
    diagnostic_sample_blocking: bool = False,
    diagnostic_sample_limit: int = 5,
    diagnostic_pattern_summary: bool = False,
    summary_only: bool = False,
) -> None:
    include_diagnostics = bool(replay_adjudication_sample_kinds) and not summary_only
    results = _load_run(
        label,
        include_diagnostics=include_diagnostics,
    )
    manifest_scores: "dict[str, list[BenchUnitResult]]" = {}
    if any(r.manifest_outcome is not None for r in results):
        for r in results:
            outcome = r.manifest_outcome
            if outcome is not None and outcome.enacted_lens and not r.score_withheld:
                manifest_scores.setdefault(outcome.enacted_lens, []).append(
                    uk_bench_unit_result(r, has_commencement=outcome.enacted_lens == "in-force")
                )
        _print_manifest_score_summaries(manifest_scores, label)
    _print_report(
        results,
        label,
        replay_adjudication_sample_kinds=replay_adjudication_sample_kinds,
        replay_adjudication_sample_limit=replay_adjudication_sample_limit,
        summary_only=summary_only,
    )
    _print_saved_manifest_cohort(label, results)
    if phase_timings and not summary_only:
        _print_phase_timing_rows(results)
    score_witness_path = _score_witness_path(label)
    score_witness_count = _count_csv_data_rows(score_witness_path)
    if score_witness_count:
        print(f"\nScore witness sidecar: {score_witness_path} rows={score_witness_count}")
    diagnostics_path = _bench_diagnostics_path(label)
    if diagnostics_path.exists():
        if summary_only:
            print(
                f"Bench diagnostics sidecar: {diagnostics_path} "
                f"size={_format_file_size(diagnostics_path)} rows=not-counted"
            )
        else:
            diagnostics_count = _count_jsonl_rows(diagnostics_path)
            if diagnostics_count:
                print(f"Bench diagnostics sidecar: {diagnostics_path} rows={diagnostics_count}")
    if diagnostic_sample_lane:
        _print_bench_diagnostic_samples(
            label,
            lane=diagnostic_sample_lane,
            rule_id=diagnostic_sample_rule,
            pattern=diagnostic_sample_pattern,
            blocking_only=diagnostic_sample_blocking,
            limit=diagnostic_sample_limit,
            pattern_summary=diagnostic_pattern_summary,
        )


def _primary_score_mode(
    results: list[_BenchResult] | _BenchRunAccumulator,
    *,
    replay_primary: bool = False,
) -> str:
    if isinstance(results, _BenchRunAccumulator):
        commencement_count = len(results.commencement_scores)
        ok_count = results.ok_count
    else:
        commencement_count = sum(1 for r in results if r.commencement_score >= 0.0)
        ok_count = len(results)
        if replay_primary:
            replay_count = sum(
                1
                for r in results
                if r.replay_score >= 0.0 or r.replay_commencement_score >= 0.0
            )
            if replay_count == ok_count and ok_count > 0:
                return "replay-primary"
            if replay_count > 0:
                return "mixed replay/raw"
    if commencement_count == 0:
        return "raw"
    if commencement_count == ok_count:
        return "commencement"
    return "mixed"


def _compare_enacted_lens(result: _BenchResult) -> str:
    outcome = result.manifest_outcome
    if outcome is not None and outcome.enacted_lens:
        return "in-force" if outcome.enacted_lens == "in-force" else "unfiltered"
    if result.commencement_score >= 0.0:
        return "in-force"
    return "unfiltered"


def _compare_primary_score_slot(result: _BenchResult) -> str:
    if result.replay_commencement_score >= 0.0:
        return "replay-commencement"
    if result.replay_score >= 0.0:
        return "replay-raw"
    if result.commencement_score >= 0.0:
        return "commencement"
    return "raw"


def _compare_score_lane(result: _BenchResult) -> tuple[str, str]:
    slot = _compare_primary_score_slot(result)
    if slot == "replay-commencement":
        return (slot, "in-force")
    if slot == "replay-raw":
        return (slot, "unfiltered")
    return (slot, _compare_enacted_lens(result))


def _compare_runs(label_a: str, label_b: str, *, summary_only: bool = False) -> None:
    def _primary_scores(results: list[_BenchResult]) -> dict[str, float]:
        return {r.statute_id: _bench_compare_primary_score(r) for r in results}

    def _status_counts(results: list[_BenchResult], field: str) -> dict[str, int]:
        return dict(sorted(Counter(str(getattr(r, field) or "unknown") for r in results).items()))

    def _regime_counts(results: list[_BenchResult]) -> dict[str, int]:
        counts: Counter[str] = Counter()
        for r in results:
            key = (
                f"metadata_backfill={int(r.uk_metadata_backfill_enabled)}"
                f";oracle_alignment={int(r.uk_oracle_alignment_enabled)}"
                f";metadata_only_effects={int(r.uk_metadata_only_effects_enabled)}"
                f";applicability={r.uk_applicability_mode}"
                f";authority={r.uk_authority_mode}"
            )
            counts[key] += 1
        return dict(sorted(counts.items()))

    def _sum_field(results: list[_BenchResult], field: str) -> int:
        return sum(int(getattr(r, field) or 0) for r in results)

    def _merged_rule_counts(results: list[_BenchResult], field: str) -> dict[str, int]:
        counts: Counter[str] = Counter()
        for r in results:
            counts.update(getattr(r, field) or {})
        return dict(sorted(counts.items()))

    def _alignment_counts(results: list[_BenchResult]) -> dict[str, int]:
        return {
            "changed": _sum_field(results, "oracle_alignment_changed_count"),
            "oracle_assigned": _sum_field(results, "oracle_alignment_oracle_assigned_count"),
            "local_fallback": _sum_field(results, "oracle_alignment_local_fallback_count"),
            "transparent_wrapper_cleared": _sum_field(
                results,
                "oracle_alignment_transparent_wrapper_cleared_count",
            ),
            "before_nodes": _sum_field(results, "oracle_alignment_before_node_count"),
            "after_nodes": _sum_field(results, "oracle_alignment_after_node_count"),
            "node_mismatch_rows": sum(1 for r in results if r.oracle_alignment_node_count_mismatch),
        }

    def _average_common_field(
        results: list[_BenchResult],
        field: str,
        statute_ids: set[str],
    ) -> tuple[int, float | None]:
        values = [
            float(getattr(result, field))
            for result in results
            if result.statute_id in statute_ids and float(getattr(result, field)) >= 0.0
        ]
        if not values:
            return 0, None
        return len(values), sum(values) / len(values)

    def _format_score_summary(summary: tuple[int, float | None]) -> str:
        count, average = summary
        if average is None:
            return f"n={count} avg=n/a"
        return f"n={count} avg={average:.1%}"

    def _format_seconds_delta(before: float, after: float) -> str:
        return f"{before:.2f}s -> {after:.2f}s ({after - before:+.2f}s)"

    def _phase_timing_summary(
        results: list[_BenchResult],
        statute_ids: set[str],
    ) -> tuple[int, float, float, dict[str, float]]:
        phase_totals: Counter[str] = Counter()
        measured_total = 0.0
        row_total = 0.0
        count = 0
        for result in results:
            if result.statute_id not in statute_ids or not result.phase_timings:
                continue
            count += 1
            measured_total += sum(result.phase_timings.values())
            row_total += result.duration_s
            phase_totals.update(result.phase_timings)
        return count, measured_total, row_total, dict(phase_totals)

    def _format_phase_delta_summary(
        phases_a: Mapping[str, float],
        phases_b: Mapping[str, float],
    ) -> str:
        keys = set(phases_a) | set(phases_b)
        if not keys:
            return ""
        ranked_keys = sorted(
            keys,
            key=lambda key: (abs(phases_b.get(key, 0.0) - phases_a.get(key, 0.0)), key),
            reverse=True,
        )
        return " ".join(
            f"{key}={phases_b.get(key, 0.0) - phases_a.get(key, 0.0):+.2f}s"
            for key in ranked_keys[:8]
        )

    results_a = _load_run(label_a, include_diagnostics=False)
    results_b = _load_run(label_b, include_diagnostics=False)
    scored_a = [r for r in results_a if not r.score_withheld]
    scored_b = [r for r in results_b if not r.score_withheld]
    score_mode_a = _primary_score_mode(scored_a, replay_primary=True) if scored_a or not results_a else "none"
    score_mode_b = _primary_score_mode(scored_b, replay_primary=True) if scored_b or not results_b else "none"
    score_witness_path_a = _score_witness_path(label_a)
    score_witness_path_b = _score_witness_path(label_b)
    score_witness_count_a = _count_csv_data_rows(score_witness_path_a)
    score_witness_count_b = _count_csv_data_rows(score_witness_path_b)
    results_by_id_a = {result.statute_id: result for result in results_a}
    results_by_id_b = {result.statute_id: result for result in results_b}

    def _missing_replay_examples(results: list[_BenchResult]) -> str:
        examples = [
            result.statute_id
            for result in results
            if result.replay_commencement_score < 0.0
            and result.replay_score < 0.0
            and (
                result.commencement_score >= 0.0
                or result.score >= 0.0
            )
        ][:5]
        return ", ".join(examples)

    print(f"\n=== UK Bench Compare: {label_a} -> {label_b} ===")
    print(f"Score mode: {score_mode_a} -> {score_mode_b}")
    _print_saved_manifest_cohort(label_a, results_a)
    if label_b != label_a:
        _print_saved_manifest_cohort(label_b, results_b)

    a = _primary_scores(scored_a)
    b = _primary_scores(scored_b)
    common = set(a) & set(b)
    manifest_compare = any(r.manifest_outcome is not None for r in results_a) or any(
        r.manifest_outcome is not None for r in results_b
    )
    check_a = [results_by_id_a[sid] for sid in sorted(common)] if manifest_compare else scored_a
    check_b = [results_by_id_b[sid] for sid in sorted(common)] if manifest_compare else scored_b
    check_mode_a = _primary_score_mode(check_a, replay_primary=True) if check_a else "none"
    check_mode_b = _primary_score_mode(check_b, replay_primary=True) if check_b else "none"

    if check_mode_a == "mixed replay/raw" or check_mode_b == "mixed replay/raw":
        if check_mode_a == "mixed replay/raw":
            print(
                "ERROR: baseline mixes replay-primary rows with fallback raw/"
                "commencement rows; compare would silently average different score lanes"
            )
            examples = _missing_replay_examples(check_a)
            if examples:
                print(f"  Missing baseline replay-primary examples: {examples}")
        if check_mode_b == "mixed replay/raw":
            print(
                "ERROR: current mixes replay-primary rows with fallback raw/"
                "commencement rows; compare would silently average different score lanes"
            )
            examples = _missing_replay_examples(check_b)
            if examples:
                print(f"  Missing current replay-primary examples: {examples}")
        return

    if manifest_compare:
        lane_mismatches = []
        for sid in sorted(common):
            left_lane = _compare_score_lane(results_by_id_a[sid])
            right_lane = _compare_score_lane(results_by_id_b[sid])
            if left_lane != right_lane:
                lane_mismatches.append(
                    f"{sid} ({left_lane[0]}/{left_lane[1]} vs {right_lane[0]}/{right_lane[1]})"
                )
        if lane_mismatches:
            print(
                "ERROR: incompatible comparison lanes across common statutes "
                f"({', '.join(lane_mismatches[:5])}); refusing cross-lens diff"
            )
            return
    only_a = set(a) - set(b)
    only_b = set(b) - set(a)

    improved = [(k, a[k], b[k]) for k in common if b[k] > a[k] + 0.001]
    regressed = [(k, a[k], b[k]) for k in common if b[k] < a[k] - 0.001]

    avg_a = sum(a[k] for k in common) / len(common) if common else 0
    avg_b = sum(b[k] for k in common) / len(common) if common else 0
    average_line = f"Average: {avg_a:.1%} -> {avg_b:.1%} ({avg_b - avg_a:+.1%})"
    if not common and any(r.manifest_outcome is not None for results in (results_a, results_b) for r in results):
        average_line = "Average unavailable (no common scored statutes)"
    only_label_a = f"{label_a} (left)" if label_a == label_b else label_a
    only_label_b = f"{label_b} (right)" if label_a == label_b else label_b

    print(f"Common statutes: {len(common)}")
    print(f"Only in {only_label_a}: {len(only_a)}")
    print(f"Only in {only_label_b}: {len(only_b)}")
    print(
        "Score witness sidecars: "
        f"{label_a}={score_witness_path_a} rows={score_witness_count_a} -> "
        f"{label_b}={score_witness_path_b} rows={score_witness_count_b}"
    )
    if summary_only:
        print(
            "Row statuses: "
            f"{_status_counts(results_a, 'bench_status')} -> {_status_counts(results_b, 'bench_status')}"
        )
        print(
            "Core benchmark rows: "
            f"{sum(1 for r in results_a if r.core_benchmark)} -> "
            f"{sum(1 for r in results_b if r.core_benchmark)}"
        )
        print(
            "Source status enacted: "
            f"{_status_counts(results_a, 'enacted_source_status')} -> "
            f"{_status_counts(results_b, 'enacted_source_status')}"
        )
        print(
            "Source status oracle: "
            f"{_status_counts(results_a, 'oracle_source_status')} -> "
            f"{_status_counts(results_b, 'oracle_source_status')}"
        )
        print(
            "Evidence totals: "
            f"source_parse_obs={_sum_field(results_a, 'source_parse_observation_count')}"
            f"->{_sum_field(results_b, 'source_parse_observation_count')} "
            f"source_acquisition_obs={_sum_field(results_a, 'source_acquisition_observation_count')}"
            f"->{_sum_field(results_b, 'source_acquisition_observation_count')} "
            f"lowering_rejections={_sum_field(results_a, 'lowering_rejection_count')}"
            f"->{_sum_field(results_b, 'lowering_rejection_count')} "
            f"blocking_lowering={_sum_field(results_a, 'blocking_lowering_rejection_count')}"
            f"->{_sum_field(results_b, 'blocking_lowering_rejection_count')} "
            f"replay_adjudications={_sum_field(results_a, 'replay_adjudication_count')}"
            f"->{_sum_field(results_b, 'replay_adjudication_count')}"
        )
        print(average_line)
        print(f"Improved: {len(improved)}, Regressed: {len(regressed)}")
        return
    print(f"Row statuses: {_status_counts(results_a, 'bench_status')} -> {_status_counts(results_b, 'bench_status')}")
    print(
        "Comparison classes: "
        f"{_status_counts(results_a, 'comparison_class')} -> "
        f"{_status_counts(results_b, 'comparison_class')}"
    )
    print(
        "Core benchmark rows: "
        f"{sum(1 for r in results_a if r.core_benchmark)} -> "
        f"{sum(1 for r in results_b if r.core_benchmark)}"
    )
    print(
        "Source status enacted: "
        f"{_status_counts(results_a, 'enacted_source_status')} -> "
        f"{_status_counts(results_b, 'enacted_source_status')}"
    )
    print(
        "Source status oracle: "
        f"{_status_counts(results_a, 'oracle_source_status')} -> "
        f"{_status_counts(results_b, 'oracle_source_status')}"
    )
    print(f"Replay regimes: {_regime_counts(results_a)} -> {_regime_counts(results_b)}")
    print(
        "Source parse observations: "
        f"{_sum_field(results_a, 'source_parse_observation_count')} "
        f"{_merged_rule_counts(results_a, 'source_parse_observation_rule_counts')} -> "
        f"{_sum_field(results_b, 'source_parse_observation_count')} "
        f"{_merged_rule_counts(results_b, 'source_parse_observation_rule_counts')}"
    )
    print(
        "Source parse rejections: "
        f"{_sum_field(results_a, 'source_parse_rejection_count')} "
        f"{_merged_rule_counts(results_a, 'source_parse_rejection_rule_counts')} -> "
        f"{_sum_field(results_b, 'source_parse_rejection_count')} "
        f"{_merged_rule_counts(results_b, 'source_parse_rejection_rule_counts')}"
    )
    print(
        "Effect source pathologies: "
        f"{_merged_rule_counts(results_a, 'effect_source_pathology_counts')} -> "
        f"{_merged_rule_counts(results_b, 'effect_source_pathology_counts')}"
    )
    print(
        "Manual compile frontier statuses: "
        f"{_merged_rule_counts(results_a, 'manual_compile_status_counts')} -> "
        f"{_merged_rule_counts(results_b, 'manual_compile_status_counts')}"
    )
    print(
        "Manual compile frontier rules: "
        f"{_merged_rule_counts(results_a, 'manual_compile_rule_counts')} -> "
        f"{_merged_rule_counts(results_b, 'manual_compile_rule_counts')}"
    )
    print(
        "Source acquisition observations: "
        f"{_sum_field(results_a, 'source_acquisition_observation_count')} "
        f"{_merged_rule_counts(results_a, 'source_acquisition_observation_rule_counts')} -> "
        f"{_sum_field(results_b, 'source_acquisition_observation_count')} "
        f"{_merged_rule_counts(results_b, 'source_acquisition_observation_rule_counts')}"
    )
    print(
        "Source acquisition rejections: "
        f"{_sum_field(results_a, 'source_acquisition_rejection_count')} "
        f"{_merged_rule_counts(results_a, 'source_acquisition_rejection_rule_counts')} -> "
        f"{_sum_field(results_b, 'source_acquisition_rejection_count')} "
        f"{_merged_rule_counts(results_b, 'source_acquisition_rejection_rule_counts')}"
    )
    print(
        "Bench exceptions: "
        f"{_sum_field(results_a, 'bench_exception_count')} "
        f"{_merged_rule_counts(results_a, 'bench_exception_rule_counts')} -> "
        f"{_sum_field(results_b, 'bench_exception_count')} "
        f"{_merged_rule_counts(results_b, 'bench_exception_rule_counts')}"
    )
    print(
        "Effect-feed observations: "
        f"{_sum_field(results_a, 'effect_feed_observation_count')} "
        f"{_merged_rule_counts(results_a, 'effect_feed_observation_rule_counts')} -> "
        f"{_sum_field(results_b, 'effect_feed_observation_count')} "
        f"{_merged_rule_counts(results_b, 'effect_feed_observation_rule_counts')}"
    )
    print(
        "Effect-feed rejections: "
        f"{_sum_field(results_a, 'effect_feed_rejection_count')} "
        f"{_merged_rule_counts(results_a, 'effect_feed_rejection_rule_counts')} -> "
        f"{_sum_field(results_b, 'effect_feed_rejection_count')} "
        f"{_merged_rule_counts(results_b, 'effect_feed_rejection_rule_counts')}"
    )
    print(
        "Effect-feed count errors: "
        f"{sum(1 for r in results_a if r.effect_feed_count_error)} -> "
        f"{sum(1 for r in results_b if r.effect_feed_count_error)}"
    )
    print(
        "Authority observations: "
        f"{_sum_field(results_a, 'uk_authority_observation_count')} "
        f"{_merged_rule_counts(results_a, 'uk_authority_observation_rule_counts')} -> "
        f"{_sum_field(results_b, 'uk_authority_observation_count')} "
        f"{_merged_rule_counts(results_b, 'uk_authority_observation_rule_counts')}"
    )
    print(
        "Blocking authority rejections: "
        f"{_sum_field(results_a, 'uk_authority_rejection_count')} "
        f"{_merged_rule_counts(results_a, 'uk_authority_rejection_rule_counts')} -> "
        f"{_sum_field(results_b, 'uk_authority_rejection_count')} "
        f"{_merged_rule_counts(results_b, 'uk_authority_rejection_rule_counts')}"
    )
    print(
        "Replay adjudications: "
        f"{_sum_field(results_a, 'replay_adjudication_count')} "
        f"{_merged_rule_counts(results_a, 'replay_adjudication_kind_counts')} -> "
        f"{_sum_field(results_b, 'replay_adjudication_count')} "
        f"{_merged_rule_counts(results_b, 'replay_adjudication_kind_counts')}"
    )
    print(
        "Lowering observations: "
        f"{_sum_field(results_a, 'lowering_observation_count')} "
        f"{_merged_rule_counts(results_a, 'lowering_observation_rule_counts')} -> "
        f"{_sum_field(results_b, 'lowering_observation_count')} "
        f"{_merged_rule_counts(results_b, 'lowering_observation_rule_counts')}"
    )
    print(
        "Lowering rejections: "
        f"total={_sum_field(results_a, 'lowering_rejection_count')} "
        f"blocking={_sum_field(results_a, 'blocking_lowering_rejection_count')} "
        f"{_merged_rule_counts(results_a, 'lowering_rejection_rule_counts')} "
        "-> "
        f"total={_sum_field(results_b, 'lowering_rejection_count')} "
        f"blocking={_sum_field(results_b, 'blocking_lowering_rejection_count')} "
        f"{_merged_rule_counts(results_b, 'lowering_rejection_rule_counts')}"
    )
    print(
        "Blocking lowering rules: "
        f"{_merged_rule_counts(results_a, 'blocking_lowering_rejection_rule_counts')} -> "
        f"{_merged_rule_counts(results_b, 'blocking_lowering_rejection_rule_counts')}"
    )
    print(f"Oracle alignment: {_alignment_counts(results_a)} -> {_alignment_counts(results_b)}")
    print(
        "Oracle alignment methods: "
        f"{_merged_rule_counts(results_a, 'oracle_alignment_match_method_counts')} -> "
        f"{_merged_rule_counts(results_b, 'oracle_alignment_match_method_counts')}"
    )
    print(
        "Text scores: "
        f"{_format_score_summary(_average_common_field(results_a, 'text_score', common))} -> "
        f"{_format_score_summary(_average_common_field(results_b, 'text_score', common))}"
    )
    print(
        "Replay text scores: "
        f"{_format_score_summary(_average_common_field(results_a, 'replay_text_score', common))} -> "
        f"{_format_score_summary(_average_common_field(results_b, 'replay_text_score', common))}"
    )
    timed_common = {
        statute_id
        for statute_id in common
        if results_by_id_a[statute_id].phase_timings
        and results_by_id_b[statute_id].phase_timings
    }
    phase_count_a, measured_a, row_time_a, phases_a = _phase_timing_summary(
        results_a,
        timed_common,
    )
    phase_count_b, measured_b, row_time_b, phases_b = _phase_timing_summary(
        results_b,
        timed_common,
    )
    if phase_count_a and phase_count_b:
        print(
            "Phase timings: "
            f"common_rows={min(phase_count_a, phase_count_b)} "
            f"measured={_format_seconds_delta(measured_a, measured_b)} "
            f"row={_format_seconds_delta(row_time_a, row_time_b)}"
        )
        phase_delta_summary = _format_phase_delta_summary(phases_a, phases_b)
        if phase_delta_summary:
            print(f"Phase timing deltas: {phase_delta_summary}")
    print(average_line)
    print(f"Improved: {len(improved)}, Regressed: {len(regressed)}")

    if regressed:
        regressed.sort(key=lambda x: x[1] - x[2], reverse=True)
        print(f"\nRegressions (top {min(10, len(regressed))}):")
        for sid, va, vb in regressed[:10]:
            print(
                f"  {sid}: {va:.1%} -> {vb:.1%} ({vb - va:+.1%}) "
                f"{_bench_row_evidence_context(results_by_id_b[sid])}"
            )

    if improved:
        improved.sort(key=lambda x: x[2] - x[1], reverse=True)
        print(f"\nImprovements (top {min(10, len(improved))}):")
        for sid, va, vb in improved[:10]:
            print(
                f"  {sid}: {va:.1%} -> {vb:.1%} ({vb - va:+.1%}) "
                f"{_bench_row_evidence_context(results_by_id_b[sid])}"
            )


# ---------------------------------------------------------------------------
# Corpus CSV build
# ---------------------------------------------------------------------------


def _build_corpus_csv(archive: Farchive, types: frozenset[str] | None = None) -> None:
    """Build or refresh data/uk/bench_corpus.csv from the archive."""
    print("Building UK bench corpus index from archive...")
    entries = _build_corpus_index(archive, types=types)
    print(f"  Found {len(entries)} statutes with enacted + consolidated XML")

    _CORPUS_CSV.parent.mkdir(parents=True, exist_ok=True)
    with open(_CORPUS_CSV, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=_CORPUS_FIELDNAMES)
        w.writeheader()
        for e in entries:
            w.writerow(
                {
                    "statute_id": e["statute_id"],
                    "type": e["type"],
                    "year": e["year"],
                    "source_locator_form": e.get("source_locator_form", ""),
                    "metadata_statute_id": e.get("metadata_statute_id", ""),
                    "has_enacted": str(e["has_enacted"]),
                    "has_consolidated": str(e["has_consolidated"]),
                    "n_effects": e["n_effects"],
                    "n_effect_feed_pages": e["n_effect_feed_pages"],
                    "enacted_url": e["enacted_url"],
                    "current_url": e["current_url"],
                    "enacted_source_status": e["enacted_source_status"],
                    "oracle_source_status": e["oracle_source_status"],
                    "enacted_source_size": e["enacted_source_size"],
                    "oracle_source_size": e["oracle_source_size"],
                    "enacted_source_sha256": e["enacted_source_sha256"],
                    "oracle_source_sha256": e["oracle_source_sha256"],
                }
            )

    print(f"  Written: {_CORPUS_CSV}")
    tc = Counter(e["type"] for e in entries)
    for t, n in sorted(tc.items()):
        print(f"    {t}: {n}")


def _parse_uk_statute_id(statute_id: str) -> tuple[str, int]:
    parts = statute_id.split("/")
    if len(parts) < 3 or not parts[0]:
        raise ValueError(f"invalid UK statute id in corpus CSV: {statute_id!r}")
    return parts[0], int(parts[1]) if parts[1].isdigit() else 0


def _bool_cell(value: object, *, default: bool) -> bool:
    if value is None or value == "":
        return default
    return str(value).strip().lower() in {"1", "true", "yes", "y"}


def _int_cell(value: object, *, default: int = 0) -> int:
    if value is None or value == "":
        return default
    return int(str(value).strip())


def _uk_corpus_entry_from_row(row: dict[str, object]) -> dict[str, object]:
    statute_id = str(row.get("statute_id") or row.get("id") or "").strip()
    if not statute_id:
        raise ValueError("UK corpus CSV row is missing statute_id")
    act_type, year = _parse_uk_statute_id(statute_id)
    act_type = str(row.get("type") or act_type)
    year = _int_cell(row.get("year"), default=year)
    n_effects = _int_cell(row.get("n_effects"), default=0)
    n_effect_feed_pages = _int_cell(row.get("n_effect_feed_pages"), default=n_effects)
    source_locator_form = str(row.get("source_locator_form") or "").strip()
    if not source_locator_form:
        source_locator_form = "numeric" if _UK_NUMERIC_SOURCE_ID_RE.fullmatch(statute_id) else "regnal"
    return {
        "statute_id": statute_id,
        "type": act_type,
        "year": year,
        "source_locator_form": source_locator_form,
        "metadata_statute_id": row.get("metadata_statute_id") or "",
        "has_enacted": _bool_cell(row.get("has_enacted"), default=True),
        "has_consolidated": _bool_cell(row.get("has_consolidated"), default=True),
        "n_effects": n_effects,
        "n_effect_feed_pages": n_effect_feed_pages,
        "enacted_url": row.get("enacted_url") or f"{_LEG_BASE}/{statute_id}/enacted/data.xml",
        "current_url": row.get("current_url") or f"{_LEG_BASE}/{statute_id}/data.xml",
        "enacted_source_status": row.get("enacted_source_status") or "unknown",
        "oracle_source_status": row.get("oracle_source_status") or "unknown",
        "enacted_source_size": _int_cell(row.get("enacted_source_size"), default=0),
        "oracle_source_size": _int_cell(row.get("oracle_source_size"), default=0),
        "enacted_source_sha256": row.get("enacted_source_sha256") or "",
        "oracle_source_sha256": row.get("oracle_source_sha256") or "",
    }


def _load_default_corpus_index() -> dict[str, dict[str, object]]:
    if not _CORPUS_CSV.exists():
        return {}
    entries: dict[str, dict[str, object]] = {}
    with open(_CORPUS_CSV, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        if not reader.fieldnames or "statute_id" not in reader.fieldnames:
            return {}
        for row in reader:
            entry = _uk_corpus_entry_from_row(dict(row))
            entries[str(entry["statute_id"])] = entry
    return entries


def _default_corpus_has_source_status_fields() -> bool:
    if not _CORPUS_CSV.exists():
        return False
    with open(_CORPUS_CSV, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        fields = set(reader.fieldnames or ())
    return {"enacted_source_status", "oracle_source_status"}.issubset(fields)


def _load_corpus_csv(
    types: frozenset[str] | None = None,
    archive: Farchive | None = None,
    corpus_csv: Path | None = None,
) -> list[dict[str, Any]]:
    """Load bench corpus from CSV.

    The default UK corpus can be built from the archive. A custom corpus is an
    explicit curated benchmark input and must already exist. It may be either a
    full generated UK corpus CSV or a simple one-column ``statute_id`` list.
    """
    corpus_path = corpus_csv or _CORPUS_CSV
    if not corpus_path.exists():
        if corpus_csv is None and archive is not None:
            _build_corpus_csv(archive, types=types)
        else:
            hint = "\nRun: lawvm bench -j uk --corpus-csv" if corpus_csv is None else ""
            raise FileNotFoundError(f"Corpus CSV not found: {corpus_path}{hint}")

    entries = []
    with open(corpus_path, newline="", encoding="utf-8") as f:
        first_line = f.readline()
        f.seek(0)
        first_cells = [cell.strip() for cell in next(csv.reader([first_line]), [])]
        has_header = "statute_id" in first_cells or "id" in first_cells
        if has_header:
            reader = csv.DictReader(f)
            for row in reader:
                entry = _uk_corpus_entry_from_row(dict(row))
                if types and entry["type"] not in types:
                    continue
                entries.append(entry)
        else:
            default_index = _load_default_corpus_index()
            reader = csv.reader(f)
            for row in reader:
                if not row:
                    continue
                statute_id = row[0].strip()
                if not statute_id or statute_id.startswith("#"):
                    continue
                entry = dict(default_index.get(statute_id) or _uk_corpus_entry_from_row({"statute_id": statute_id}))
                if types and entry["type"] not in types:
                    continue
                entries.append(entry)
    return entries


def _load_corpus_manifest(path: Path) -> list[dict[str, Any]]:
    """Read the declared population and its exact archive locators in source order."""
    from lawvm.uk_legislation.effects import UKEffectFeedCapture, UKEffectFeedPageRevision

    document: object = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(document, dict) or not isinstance(document.get("sources"), list):
        raise ValueError("expected a JSON object with a sources array")

    entries = []
    seen: set[str] = set()
    for index, source in enumerate(document["sources"], start=1):
        statute_id = source.get("id") if isinstance(source, dict) else None
        if not isinstance(statute_id, str) or not (
            _UK_NUMERIC_SOURCE_ID_RE.fullmatch(statute_id)
            or _UK_REGNAL_SOURCE_ID_RE.fullmatch(statute_id)
        ):
            raise ValueError(f"source {index} has an invalid statute id: {statute_id!r}")
        if statute_id in seen:
            raise ValueError(f"source {index} repeats {statute_id}")
        seen.add(statute_id)

        act_type, _ = _parse_uk_statute_id(statute_id)
        if source.get("category", act_type) != act_type:
            raise ValueError(f"{statute_id} has a category that differs from its statute id")

        artifacts = source.get("artifacts")
        if not isinstance(artifacts, list) or any(
            not isinstance(artifact, dict) or not isinstance(artifact.get("url"), str)
            for artifact in artifacts
        ):
            raise ValueError(f"{statute_id} must declare artifacts with URL strings")
        urls = [artifact["url"] for artifact in artifacts]
        current_url = f"{_LEG_BASE}/{statute_id}/data.xml"
        originals = [
            url
            for url in urls
            if url in {
                f"{_LEG_BASE}/{statute_id}/enacted/data.xml",
                f"{_LEG_BASE}/{statute_id}/made/data.xml",
            }
        ]
        if len(originals) != 1 or urls.count(current_url) != 1:
            raise ValueError(f"{statute_id} must declare one enacted or made XML and one current XML")
        base_hashes = {
            artifact["url"]: artifact.get("sha256")
            for artifact in artifacts if artifact["url"] in {originals[0], current_url}
        }
        for url, digest in base_hashes.items():
            if not isinstance(digest, str) or len(digest) != 64 or not is_sha256_identifier(digest):
                raise ValueError(f"{statute_id} must pin a lowercase SHA-256 for {url}")

        pages = source.get("effect_feed_capture", [])
        if not isinstance(pages, list) or any(
            not isinstance(page, dict)
            or not isinstance(page.get("url"), str)
            or not isinstance(page.get("sha256"), str)
            for page in pages
        ):
            raise ValueError(f"{statute_id} must declare effect feed pages with URL and SHA-256 strings")
        try:
            capture = UKEffectFeedCapture(tuple(
                UKEffectFeedPageRevision(page["url"], page["sha256"]) for page in pages
            ))
        except ValueError as exc:
            raise ValueError(f"{statute_id}: {exc}") from exc

        entry = _uk_corpus_entry_from_row({
            "statute_id": statute_id,
            "enacted_url": originals[0],
            "current_url": current_url,
            "enacted_source_sha256": base_hashes[originals[0]],
            "oracle_source_sha256": base_hashes[current_url],
        })
        entry["manifest_effect_feed_capture"] = capture
        entry["n_effects"] = entry["n_effect_feed_pages"] = len(capture.pages)
        entries.append(entry)
    return entries


def _load_corpus(
    *,
    archive: Farchive | None,
    types: frozenset[str],
    corpus_path: Path | None,
    manifest_path: Path | None,
) -> list[dict[str, Any]]:
    if manifest_path is None:
        if corpus_path is None:
            return _load_corpus_csv(types=types, archive=archive)
        return _load_corpus_csv(types=types, archive=archive, corpus_csv=corpus_path)

    entries = _load_corpus_manifest(manifest_path)
    if archive is None:
        return entries
    for entry in entries:
        for side, url_key, present_key in (
            ("enacted", "enacted_url", "has_enacted"),
            ("oracle", "current_url", "has_consolidated"),
        ):
            blob = archive.get(entry[url_key])
            status, size, _ = _bench_base_xml_state(blob, entry[f"{side}_source_sha256"])
            entry[present_key] = status == "available"
            entry[f"{side}_source_status"] = status
            entry[f"{side}_source_size"] = size
    return entries


def _manifest_withheld_reason(
    result: _BenchResult, *, do_replay: bool, do_commencement: bool,
) -> str:
    missing = []
    for name, status, url in (
        ("enacted or made XML", result.enacted_source_status, result.enacted_source_url),
        ("current XML", result.oracle_source_status, result.oracle_source_url),
    ):
        if url and status not in {"available", "unknown"}:
            missing.append(f"{name} {status.replace('_', ' ')} in archive ({url})")
    if missing:
        return ", ".join(missing)
    if result.bench_status != "OK":
        return result.error or result.bench_status
    if result.n_oracle_eids == 0:
        return "current XML has no comparable provision IDs"
    if do_replay:
        return (result.replay_error or "replay score unavailable") if result.replay_score < 0 else ""
    if do_commencement and result.commencement_error:
        return result.commencement_error
    return ""


def _manifest_enacted_lens(result: _BenchResult, *, do_commencement: bool) -> str:
    if result.bench_status != "OK" or not result.n_oracle_eids:
        return ""
    if not do_commencement:
        return "unfiltered"
    return "in-force" if result.commencement_score >= 0.0 else "unfiltered fallback"


def _format_manifest_outcome(result: _BenchResult, outcome: _ManifestBenchOutcome) -> str:
    lens = outcome.enacted_lens
    disposition = f"withheld: {outcome.withheld_reason}" if outcome.withheld_reason else "scored"
    if lens and outcome.withheld_reason:
        score = _bench_primary_score(result, has_commencement=lens == "in-force")
        disposition += f" ({lens} enacted EID score {score:.1%})"
    elif lens:
        disposition += f" (enacted EIDs: {lens})"
        if lens == "unfiltered fallback":
            disposition += f" — {result.commencement_error or 'No comparable in-force provision IDs.'}"
    return f"  {result.statute_id} [{result.act_type}] {disposition}"


def _print_manifest_cohort(mode: str, outcomes: Sequence[tuple[bool, str]]) -> None:
    withheld = sum(is_withheld for is_withheld, _ in outcomes)
    print(
        f"\nUK manifest cohort ({mode}): "
        f"declared={len(outcomes)} scored={len(outcomes) - withheld} withheld={withheld}"
    )
    for _, row in outcomes:
        print(row)


def _print_saved_manifest_cohort(label: str, results: Sequence[_BenchResult]) -> None:
    outcomes = [
        (r.score_withheld, _format_manifest_outcome(r, r.manifest_outcome))
        for r in results if r.manifest_outcome is not None
    ]
    if outcomes:
        _print_manifest_cohort(f"saved run {label}", outcomes)


def _print_manifest_score_summaries(
    scores: "Mapping[str, list[BenchUnitResult]]", label: str,
) -> None:
    from lawvm.core.bench_aggregate import render_summary

    for lens in sorted(scores):
        print(f"Enacted comparison summary ({lens} EIDs)")
        for line in render_summary(scores[lens], label, jurisdiction="uk"):
            print(line)
    if not scores:
        print("No enacted comparisons were available.")


def _effect_bucket(entry: dict[str, object]) -> str:
    n_effects = _int_cell(entry.get("n_effect_feed_pages"), default=_int_cell(entry.get("n_effects"), default=0))
    if n_effects == 0:
        return "0"
    if n_effects <= 5:
        return "1-5"
    if n_effects <= 25:
        return "6-25"
    return "26+"


def _entry_decade(entry: dict[str, object]) -> str:
    year = _int_cell(entry.get("year"), default=0)
    return f"{(year // 10) * 10}s" if year else "unknown"


def _is_source_complete_entry(entry: dict[str, object]) -> bool:
    return (
        str(entry.get("enacted_source_status") or "unknown") == "available"
        and str(entry.get("oracle_source_status") or "unknown") == "available"
    )


def _corpus_source_closure_summary(
    entries: Sequence[dict[str, object]],
    *,
    archive: Farchive,
    applicability_mode: str,
) -> dict[str, object]:
    from lawvm.uk_legislation.effects import (
        get_affecting_act_xml_from_archive,
        uk_effect_requires_affecting_source_for_replay,
    )

    row_closure_counts: Counter[str] = Counter()
    row_closure_statuses: dict[str, str] = {}
    row_required_act_ids: dict[str, tuple[str, ...]] = {}
    required_act_status_cache: dict[str, str] = {}
    required_act_locator_cache: dict[str, str] = {}
    required_effect_count = 0
    effect_row_count = 0
    required_act_ref_count = 0
    feed_observation_count = 0
    feed_rejection_count = 0
    feed_observation_rule_counts: Counter[str] = Counter()
    feed_rejection_rule_counts: Counter[str] = Counter()
    for entry in entries:
        statute_id = str(entry.get("statute_id") or "")
        if not statute_id:
            row_closure_counts["missing_statute_id"] += 1
            continue
        capture = cast("UKEffectFeedCapture | None", entry.get("manifest_effect_feed_capture"))
        feed = _load_effect_row_counts(statute_id, archive, capture=capture)
        effect_row_count += feed.n_effect_rows
        feed_observation_count += feed.observation_count
        feed_rejection_count += feed.rejection_count
        feed_observation_rule_counts.update(feed.observation_rule_counts)
        feed_rejection_rule_counts.update(feed.rejection_rule_counts)
        if capture is not None and feed.rejection_count:
            row_closure_counts["effect_feed_rejected"] += 1
            row_closure_statuses[statute_id] = "effect_feed_rejected"
            continue

        required_act_ids: set[str] = set()
        for effect in feed.effects:
            if not uk_effect_requires_affecting_source_for_replay(
                effect,
                applicability_mode=applicability_mode,
            ):
                continue
            required_effect_count += 1
            act_id = str(effect.affecting_act_id or "")
            if act_id:
                required_act_ids.add(act_id)
        required_act_ref_count += len(required_act_ids)
        row_required_act_ids[statute_id] = tuple(sorted(required_act_ids))
        if not required_act_ids:
            closure_status = "not_required"
            row_closure_counts[closure_status] += 1
            row_closure_statuses[statute_id] = closure_status
            continue

        statuses: list[str] = []
        for act_id in sorted(required_act_ids):
            if act_id not in required_act_status_cache:
                required_act_locator_cache[act_id] = (
                    f"{_LEG_BASE}/{act_id}/data.xml"
                )
                required_act_status_cache[act_id] = _source_state(
                    get_affecting_act_xml_from_archive(act_id, archive)
                )[0]
            statuses.append(required_act_status_cache[act_id])
        if statuses and all(status == "available" for status in statuses):
            closure_status = "full"
        elif any(status == "available" for status in statuses):
            closure_status = "partial"
        else:
            closure_status = "missing"
        row_closure_counts[closure_status] += 1
        row_closure_statuses[statute_id] = closure_status

    return {
        "effect_row_count": effect_row_count,
        "required_effect_count": required_effect_count,
        "required_affecting_act_ref_count": required_act_ref_count,
        "unique_required_affecting_act_count": len(required_act_status_cache),
        "row_closure_counts": dict(sorted(row_closure_counts.items())),
        "row_closure_statuses": dict(sorted(row_closure_statuses.items())),
        "row_required_affecting_act_ids": dict(sorted(row_required_act_ids.items())),
        "required_affecting_act_source_status_counts": dict(
            sorted(Counter(required_act_status_cache.values()).items())
        ),
        "required_affecting_act_locators": dict(
            sorted(required_act_locator_cache.items())
        ),
        "effect_feed_observation_count": feed_observation_count,
        "effect_feed_observation_rule_counts": dict(
            sorted(feed_observation_rule_counts.items())
        ),
        "effect_feed_rejection_count": feed_rejection_count,
        "effect_feed_rejection_rule_counts": dict(
            sorted(feed_rejection_rule_counts.items())
        ),
    }


@dataclass(frozen=True, slots=True)
class UKSourceClosureViolation:
    """One row that cannot enter the source-first replay lane.

    This is deliberately a gate witness rather than a filter: a tight replay
    run must fail before compiling a row whose enacted/oracle XML or required
    affecting-act XML is absent.  Keeping the statute id and reason codes in a
    typed carrier prevents a missing source from being mistaken for a benign
    zero-op result.
    """

    statute_id: str
    reason_codes: tuple[str, ...]


def _source_closure_gate_violations(
    entries: Sequence[dict[str, object]],
    *,
    source_closure_summary: Mapping[str, object],
    archive: Farchive | None = None,
) -> tuple[UKSourceClosureViolation, ...]:
    """Return source-closure violations for a selected replay corpus.

    The gate is intentionally stricter than the curation helper.  It checks
    both sides of the source chain: base enacted/oracle XML must be marked
    available *and hash-backed* in the corpus manifest, and every
    replay-required affecting act must be ``full`` or ``not_required`` in the
    archive-backed closure map.  When ``archive`` is supplied, the two base
    locators are read and their bytes are checked against those manifest
    hashes as well.  Unknown/missing manifest fields are violations, never
    implicit pass-through.
    """

    raw_statuses = source_closure_summary.get("row_closure_statuses")
    closure_statuses: Mapping[str, object] = (
        cast(Mapping[str, object], raw_statuses)
        if isinstance(raw_statuses, Mapping)
        else {}
    )
    raw_row_act_ids = source_closure_summary.get("row_required_affecting_act_ids")
    row_act_ids: Mapping[str, object] = (
        cast(Mapping[str, object], raw_row_act_ids)
        if isinstance(raw_row_act_ids, Mapping)
        else {}
    )
    raw_act_locators = source_closure_summary.get("required_affecting_act_locators")
    act_locators: Mapping[str, object] = (
        cast(Mapping[str, object], raw_act_locators)
        if isinstance(raw_act_locators, Mapping)
        else {}
    )
    violations: list[UKSourceClosureViolation] = []
    for entry in entries:
        statute_id = str(entry.get("statute_id") or "")
        reasons: list[str] = []
        if not statute_id:
            reasons.append("missing_statute_id")
        if str(entry.get("enacted_source_status") or "") != "available":
            reasons.append("enacted_source_unavailable")
        if str(entry.get("oracle_source_status") or "") != "available":
            reasons.append("oracle_source_unavailable")
        enacted_hash = str(entry.get("enacted_source_sha256") or "")
        oracle_hash = str(entry.get("oracle_source_sha256") or "")
        if not enacted_hash:
            reasons.append("enacted_source_hash_missing")
        if not oracle_hash:
            reasons.append("oracle_source_hash_missing")
        if archive is not None:
            for side, url_key, expected_hash in (
                ("enacted", "enacted_url", enacted_hash),
                ("oracle", "current_url", oracle_hash),
            ):
                url = str(entry.get(url_key) or "")
                blob = archive.get(url) if url else None
                status, _size = _source_state(blob)
                if status != "available":
                    reasons.append(f"{side}_source_archive_unavailable")
                elif expected_hash and _source_sha256(blob) != expected_hash:
                    reasons.append(f"{side}_source_hash_mismatch")
            raw_required_ids = row_act_ids.get(statute_id)
            required_ids = (
                tuple(str(item) for item in raw_required_ids)
                if isinstance(raw_required_ids, (tuple, list))
                else ()
            )
            for act_id in required_ids:
                locator = str(act_locators.get(act_id) or "")
                if not _archive_locator_has_dated_observation(archive, locator):
                    reasons.append(
                        "affecting_source_observation_missing:" + act_id
                    )
        closure_status = str(closure_statuses.get(statute_id) or "")
        if closure_status == "effect_feed_rejected":
            reasons.append("manifest_effect_feed_unavailable")
        elif closure_status not in {"full", "not_required"}:
            reasons.append(
                "affecting_source_closure_"
                + (closure_status or "unknown")
            )
        if reasons:
            violations.append(
                UKSourceClosureViolation(
                    statute_id=statute_id or "<missing>",
                    reason_codes=tuple(sorted(set(reasons))),
                )
            )
    return tuple(violations)


def _print_corpus_stats(
    entries: Sequence[dict[str, object]],
    *,
    source_closure_summary: Mapping[str, object] | None = None,
) -> None:
    by_type = Counter(str(entry.get("type") or "unknown") for entry in entries)
    by_decade = Counter(_entry_decade(entry) for entry in entries)
    by_effect_bucket = Counter(_effect_bucket(entry) for entry in entries)
    enacted_status = Counter(str(entry.get("enacted_source_status") or "unknown") for entry in entries)
    oracle_status = Counter(str(entry.get("oracle_source_status") or "unknown") for entry in entries)
    source_complete = sum(1 for entry in entries if _is_source_complete_entry(entry))
    effectful = sum(1 for entry in entries if _effect_bucket(entry) != "0")
    source_complete_effectful = sum(
        1 for entry in entries if _is_source_complete_entry(entry) and _effect_bucket(entry) != "0"
    )
    print("\n=== UK Corpus Stats ===")
    print(f"Total rows: {len(entries)}")
    print(f"Source-complete rows: {source_complete}")
    print(f"Effectful rows: {effectful}")
    print(f"Source-complete effectful rows: {source_complete_effectful}")
    print(f"By type: {dict(sorted(by_type.items()))}")
    print(f"By decade: {dict(sorted(by_decade.items()))}")
    print(f"By effect pages: {dict(sorted(by_effect_bucket.items()))}")
    print(f"Enacted source status: {dict(sorted(enacted_status.items()))}")
    print(f"Oracle source status: {dict(sorted(oracle_status.items()))}")
    if source_closure_summary is not None:
        print("Affecting source closure: current XML required for replay")
        print(f"  Effect rows inspected: {source_closure_summary['effect_row_count']}")
        print(
            "  Replay source-required effects: "
            f"{source_closure_summary['required_effect_count']}"
        )
        print(
            "  Required affecting-act refs: "
            f"{source_closure_summary['required_affecting_act_ref_count']}"
        )
        print(
            "  Unique required affecting acts: "
            f"{source_closure_summary['unique_required_affecting_act_count']}"
        )
        print(f"  Rows by closure: {source_closure_summary['row_closure_counts']}")
        print(
            "  Required affecting-act source status: "
            f"{source_closure_summary['required_affecting_act_source_status_counts']}"
        )
        print(
            "  Effect feed observations: "
            f"{source_closure_summary['effect_feed_observation_count']} "
            f"{source_closure_summary['effect_feed_observation_rule_counts']}"
        )
        print(
            "  Effect feed rejections: "
            f"{source_closure_summary['effect_feed_rejection_count']} "
            f"{source_closure_summary['effect_feed_rejection_rule_counts']}"
        )


def _filter_replay_source_closed_entries(
    entries: Sequence[dict[str, object]],
    *,
    source_closure_summary: Mapping[str, object],
) -> list[dict[str, object]]:
    raw_statuses = source_closure_summary.get("row_closure_statuses")
    if not isinstance(raw_statuses, Mapping):
        return list(entries)
    status_by_statute = cast(Mapping[str, object], raw_statuses)
    allowed_statuses = {"full", "not_required"}
    selected: list[dict[str, object]] = []
    for entry in entries:
        statute_id = str(entry.get("statute_id") or "")
        if str(status_by_statute.get(statute_id) or "") in allowed_statuses:
            selected.append(dict(entry))
    return selected


def _stratified_source_complete_sample(
    entries: Sequence[dict[str, object]],
    *,
    size: int,
    hard: bool = False,
) -> list[dict[str, object]]:
    if size < 1:
        raise ValueError("--curate-size must be a positive integer")
    groups: dict[tuple[str, str, str], list[dict[str, object]]] = {}
    for entry in entries:
        if not _is_source_complete_entry(entry):
            continue
        if hard and _effect_bucket(entry) == "0":
            continue
        key = (
            str(entry.get("type") or "unknown"),
            _entry_decade(entry),
            _effect_bucket(entry),
        )
        groups.setdefault(key, []).append(entry)
    for group in groups.values():
        if hard:
            group.sort(
                key=lambda entry: (
                    *(-value for value in _uk_bench_parallel_submission_cost(dict(entry))),
                    str(entry.get("statute_id") or ""),
                )
            )
        else:
            group.sort(key=lambda entry: str(entry.get("statute_id") or ""))

    def hard_group_key(key: tuple[str, str, str]) -> tuple[int, int, int, int, tuple[str, str, str]]:
        head = groups[key][0]
        cost = _uk_bench_parallel_submission_cost(dict(head))
        return (-cost[0], -cost[1], -cost[2], -cost[3], key)

    selected: list[dict[str, object]] = []
    group_keys = sorted(groups, key=hard_group_key) if hard else sorted(groups)
    while len(selected) < size and group_keys:
        next_keys: list[tuple[str, str, str]] = []
        for key in group_keys:
            group = groups[key]
            if group and len(selected) < size:
                selected.append(group.pop(0))
            if group:
                next_keys.append(key)
        group_keys = sorted(next_keys, key=hard_group_key) if hard else next_keys
    return selected


def _write_curated_corpus(
    entries: Sequence[dict[str, object]],
    *,
    output: Path,
    size: int,
    hard: bool = False,
) -> list[dict[str, object]]:
    selected = _stratified_source_complete_sample(entries, size=size, hard=hard)
    output.parent.mkdir(parents=True, exist_ok=True)
    with open(output, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=_CORPUS_FIELDNAMES)
        writer.writeheader()
        for entry in selected:
            writer.writerow({field: entry.get(field, "") for field in _CORPUS_FIELDNAMES})
    return selected


class _CuratedCorpusRequest(NamedTuple):
    output: Path | None
    size: int
    preset: str


def _curated_corpus_request(args: Any) -> _CuratedCorpusRequest:
    preset = str(getattr(args, "curate_preset", "") or "")
    if preset and preset not in _CURATE_PRESET_SIZES:
        raise ValueError(f"unknown UK curate preset: {preset}")
    raw_size = getattr(args, "curate_size", None)
    size = int(raw_size) if raw_size is not None else _CURATE_PRESET_SIZES.get(preset, 200)
    raw_output = getattr(args, "curate_corpus", None)
    if raw_output:
        output = Path(raw_output)
    elif preset:
        output = _CORPUS_CSV.parent / _CURATE_PRESET_FILENAMES[preset]
    else:
        output = None
    return _CuratedCorpusRequest(output=output, size=size, preset=preset)


# ---------------------------------------------------------------------------
# CLI entry
# ---------------------------------------------------------------------------


def main(args) -> None:
    corpus_arg = getattr(args, "corpus", None)
    corpus_path = Path(corpus_arg) if corpus_arg else None
    manifest_arg = getattr(args, "manifest", None)
    manifest_path = Path(manifest_arg) if manifest_arg else None
    if manifest_path is not None and corpus_path is not None:
        print("error: choose either --manifest or --corpus", file=sys.stderr)
        sys.exit(2)
    if corpus_path is not None and corpus_path.suffix.lower() == ".json":
        print("error: use --manifest for a UK source manifest. --corpus takes CSV.", file=sys.stderr)
        sys.exit(2)

    types_arg = getattr(args, "types", None)
    types_filter = frozenset(types_arg) if types_arg else _DEFAULT_TYPES
    do_replay = getattr(args, "replay", False)
    if manifest_path is not None:
        conflicts = [
            "--" + name.replace("_", "-")
            for name in ("types", "min_year", "max_year", "statute", "limit")
            if getattr(args, name, None) is not None
        ] + [
            "--" + name.replace("_", "-")
            for name in ("corpus_csv", "curate_corpus", "curate_preset", "history", "show", "compare")
            if getattr(args, name, False)
        ]
        if conflicts:
            print(
                "error: the manifest defines the complete cohort; incompatible options: "
                + ", ".join(conflicts),
                file=sys.stderr,
            )
            sys.exit(2)
        if getattr(args, "uk_source_first_candidate", False) and not do_replay:
            print("error: --source-first-candidate requires --replay for a manifest run", file=sys.stderr)
            sys.exit(2)

    if args.history:
        if not _HISTORY_CSV.exists():
            print("No UK bench history yet. Run a bench first.")
            return
        _show_history()
        return

    replay_adjudication_sample_limit = int(
        getattr(args, "replay_adjudication_sample_limit", 5) or 0
    )
    if replay_adjudication_sample_limit < 0:
        print(
            "error: --replay-adjudication-sample-limit must be zero or a positive integer",
            file=sys.stderr,
        )
        sys.exit(2)
    diagnostic_sample_limit = int(
        getattr(args, "diagnostic_sample_limit", 5) or 0
    )
    if diagnostic_sample_limit < 0:
        print(
            "error: --diagnostic-sample-limit must be zero or a positive integer",
            file=sys.stderr,
        )
        sys.exit(2)
    replay_adjudication_sample_kinds = tuple(
        getattr(args, "replay_adjudication_samples", None) or ()
    )

    if args.show:
        _show_run(
            args.show,
            phase_timings=getattr(args, "phase_timings", False),
            replay_adjudication_sample_kinds=replay_adjudication_sample_kinds,
            replay_adjudication_sample_limit=replay_adjudication_sample_limit,
            diagnostic_sample_lane=str(getattr(args, "diagnostic_sample_lane", "") or ""),
            diagnostic_sample_rule=str(getattr(args, "diagnostic_sample_rule", "") or ""),
            diagnostic_sample_pattern=str(
                getattr(args, "diagnostic_sample_pattern", "") or ""
            ),
            diagnostic_sample_blocking=bool(
                getattr(args, "diagnostic_sample_blocking", False)
            ),
            diagnostic_sample_limit=diagnostic_sample_limit,
            diagnostic_pattern_summary=bool(
                getattr(args, "diagnostic_pattern_summary", False)
            ),
            summary_only=getattr(args, "summary_only", False),
        )
        return

    if args.compare:
        _compare_runs(
            args.compare[0],
            args.compare[1],
            summary_only=getattr(args, "summary_only", False),
        )
        return

    limit = getattr(args, "limit", None)
    if limit is not None and limit < 0:
        print("error: --limit must be zero or a positive integer", file=sys.stderr)
        sys.exit(2)
    curated_corpus_request = _curated_corpus_request(args)
    if curated_corpus_request.output is not None and curated_corpus_request.size < 1:
        print("error: --curate-size must be a positive integer", file=sys.stderr)
        sys.exit(2)
    _par = getattr(args, "parallel", None)
    if _par is not None and _par < 1:
        print("error: --parallel must be a positive integer", file=sys.stderr)
        sys.exit(2)
    worker_max_tasks = getattr(args, "worker_max_tasks", None)
    if worker_max_tasks is not None and worker_max_tasks < 1:
        print("error: --worker-max-tasks must be a positive integer", file=sys.stderr)
        sys.exit(2)
    min_year = getattr(args, "min_year", None)
    max_year = getattr(args, "max_year", None)
    if min_year is None and curated_corpus_request.preset in _CURATE_PRESET_MIN_YEARS:
        min_year = _CURATE_PRESET_MIN_YEARS[curated_corpus_request.preset]
    if min_year is not None and max_year is not None and min_year > max_year:
        print("error: --min-year must be less than or equal to --max-year", file=sys.stderr)
        sys.exit(2)

    db_path = Path(args.db) if getattr(args, "db", None) else _DEFAULT_DB
    archive = Farchive(db_path, readonly=True) if db_path.exists() else None
    if archive is None and manifest_path is None:
        print(f"Archive not found: {db_path}", file=sys.stderr)
        print("Run: uv run lawvm uk-corpus all", file=sys.stderr)
        sys.exit(1)

    # --corpus-csv: build/refresh corpus CSV and exit
    if getattr(args, "corpus_csv", False):
        assert archive is not None
        _build_corpus_csv(archive, types=types_filter)
        archive.close()
        return

    if curated_corpus_request.output is not None and corpus_path is None:
        assert archive is not None
        if not _default_corpus_has_source_status_fields():
            print("Default UK corpus lacks source-status fields; rebuilding before curation...")
            _build_corpus_csv(archive, types=types_filter)

    label = getattr(args, "label", None) or time.strftime("uk_%Y%m%d_%H%M")

    if manifest_path is not None:
        print(f"Loading UK bench manifest {manifest_path} (all declared types)...")
    else:
        print(f"Loading UK bench corpus (types: {sorted(types_filter)})...")
        if corpus_path is not None:
            print(f"  Corpus path: {corpus_path}")
    try:
        corpus = _load_corpus(
            archive=archive,
            types=types_filter,
            corpus_path=corpus_path,
            manifest_path=manifest_path,
        )
    except (OSError, ValueError) as exc:
        if archive is not None:
            archive.close()
        if manifest_path is None:
            raise
        print(f"error: cannot load UK bench manifest {manifest_path}: {exc}", file=sys.stderr)
        sys.exit(2)
    if archive is None:
        print(f"UK manifest cohort: declared={len(corpus)} scored=0 withheld={len(corpus)}")
        for entry in corpus:
            print(f"  {entry['statute_id']} [{entry['type']}] withheld: archive not found ({db_path})")
        sys.exit(1)
    print(f"  Corpus: {len(corpus)} statutes")

    if not corpus:
        print("No statutes in corpus.", file=sys.stderr)
        archive.close()
        sys.exit(1)

    # Optional year filter
    if min_year:
        corpus = [e for e in corpus if e["year"] >= min_year]
    if max_year:
        corpus = [e for e in corpus if e["year"] <= max_year]
    if min_year or max_year:
        print(f"  Year filter: {min_year or '...'}-{max_year or '...'} → {len(corpus)} statutes")

    if getattr(args, "corpus_stats", False):
        source_closure_summary = None
        if getattr(args, "source_closure_stats", False):
            source_closure_summary = _corpus_source_closure_summary(
                corpus,
                archive=archive,
                applicability_mode=str(
                    getattr(args, "uk_applicability_mode", None)
                    or "effective_date_plus_feed_applied"
                ),
            )
        _print_corpus_stats(
            corpus,
            source_closure_summary=source_closure_summary,
        )
        archive.close()
        return

    if curated_corpus_request.output is not None:
        curate_require_source_closure = bool(
            getattr(args, "curate_require_source_closure", False)
        )
        source_closure_summary = None
        if curate_require_source_closure:
            source_closure_summary = _corpus_source_closure_summary(
                corpus,
                archive=archive,
                applicability_mode=str(
                    getattr(args, "uk_applicability_mode", None)
                    or "effective_date_plus_feed_applied"
                ),
            )
            before_count = len(corpus)
            corpus = _filter_replay_source_closed_entries(
                corpus,
                source_closure_summary=source_closure_summary,
            )
            print(
                "  Replay source-closed filter: "
                f"{before_count} -> {len(corpus)} statutes"
            )
        hard_curate = curated_corpus_request.preset in _CURATE_HARD_PRESETS
        selected = _write_curated_corpus(
            corpus,
            output=curated_corpus_request.output,
            size=curated_corpus_request.size,
            hard=hard_curate,
        )
        if curated_corpus_request.preset:
            print(f"  Curated preset: {curated_corpus_request.preset}")
        if hard_curate:
            print(f"  Curated source-complete hard corpus: {curated_corpus_request.output}")
        else:
            print(f"  Curated source-complete corpus: {curated_corpus_request.output}")
        if curate_require_source_closure:
            print("  Required replay source closure: full/not_required")
        print(f"  Requested rows: {curated_corpus_request.size}")
        print(f"  Written rows: {len(selected)}")
        selected_source_closure_summary = None
        if curate_require_source_closure or getattr(args, "source_closure_stats", False):
            selected_source_closure_summary = _corpus_source_closure_summary(
                selected,
                archive=archive,
                applicability_mode=str(
                    getattr(args, "uk_applicability_mode", None)
                    or "effective_date_plus_feed_applied"
                ),
            )
        _print_corpus_stats(
            selected,
            source_closure_summary=selected_source_closure_summary,
        )
        archive.close()
        return

    statute_filter = (getattr(args, "statute", None) or "").strip()
    if statute_filter:
        corpus = [e for e in corpus if e["statute_id"] == statute_filter]
        print(f"  Statute filter: {statute_filter} → {len(corpus)} statutes")
        if not corpus:
            print(f"ERROR: statute {statute_filter!r} not found in UK bench corpus.", file=sys.stderr)
            archive.close()
            sys.exit(1)

    if not corpus and limit != 0:
        print("ERROR: no statutes remain after UK bench filters.", file=sys.stderr)
        archive.close()
        sys.exit(1)

    # Optional: apply --limit for quick smoke tests
    if limit is not None:
        corpus = corpus[:limit]
        print(f"  Limited to first {limit} statutes")

    replay_regime = _normalize_uk_bench_replay_regime(args)
    require_source_closure = bool(getattr(args, "require_source_closure", False))
    require_effect_accounting = bool(
        getattr(args, "require_effect_accounting", False)
    )
    guard_liveness = bool(getattr(args, "guard_liveness", False))
    if require_source_closure and not do_replay:
        print(
            "error: --require-source-closure is only valid with --replay; "
            "otherwise no replay source chain is being evaluated",
            file=sys.stderr,
        )
        archive.close()
        sys.exit(2)
    if require_effect_accounting and not do_replay:
        print(
            "error: --require-effect-accounting is only valid with --replay; "
            "otherwise no canonical replay operation stream is being evaluated",
            file=sys.stderr,
        )
        archive.close()
        sys.exit(2)
    if guard_liveness and not do_replay:
        print(
            "error: --guard-liveness is only valid with --replay; otherwise "
            "the UK fold-exit replay probes have no production fold to audit",
            file=sys.stderr,
        )
        archive.close()
        sys.exit(2)
    if guard_liveness:
        for probe_flag in (
            "LAWVM_UK_MATERIALIZE_TOTALITY_PROBE",
            "LAWVM_UK_MUTATION_BOUNDARY_PER_OP",
            "LAWVM_UK_IDENTITY_INTRINSIC_PROBE",
            "LAWVM_UK_LINEAGE_ACYCLIC_PROBE",
            "LAWVM_UK_COMMENCEMENT_EFFECT_TOTALITY_PROBE",
            "LAWVM_UK_OVERLAY_AUTHORIZATION_PROBE",
            "LAWVM_UK_OBSERVATION_PROMOTED_TO_AUTHORITY_PROBE",
            "LAWVM_UK_UNKNOWN_ATTESTATION_POLICY_PROBE",
            "LAWVM_UK_TIMELINE_INVARIANTS_PROBE",
            "LAWVM_UK_TARGET_PLACEMENT_PROBE",
            "LAWVM_UK_CITATION_GRAPH_TOTALITY_PROBE",
            "LAWVM_UK_TEMPORAL_EXTENT_TOTALITY_PROBE",
        ):
            os.environ[probe_flag] = "1"
        os.environ["LAWVM_UK_GUARD_LIVENESS"] = "1"
        # The profile is intentionally the deny-by-default UK preset.  Loading
        # it makes every strict-profile consume site observable in the same
        # worker process while preserving the over-retention-safe disposition.
        os.environ.setdefault("LAWVM_UK_STRICT_PROFILE", "uk_ingestion_v1")
    if require_source_closure:
        closure_summary = _corpus_source_closure_summary(
            corpus,
            archive=archive,
            applicability_mode=replay_regime.applicability_mode,
        )
        closure_violations = _source_closure_gate_violations(
            corpus,
            source_closure_summary=closure_summary,
            archive=archive,
        )
        print(
            "Replay source-closure gate: "
            f"rows={len(corpus)} "
            f"required_effects={closure_summary['required_effect_count']} "
            f"required_affecting_act_refs={closure_summary['required_affecting_act_ref_count']} "
            f"statuses={closure_summary['row_closure_counts']}"
        )
        if closure_violations:
            print(
                "error: source-first replay requires enacted/oracle XML and "
                "full/not_required affecting-source closure; refusing to run "
                f"{len(closure_violations)} row(s)",
                file=sys.stderr,
            )
            for violation in closure_violations[:20]:
                print(
                    f"  {violation.statute_id}: "
                    f"{','.join(violation.reason_codes)}",
                    file=sys.stderr,
                )
            if len(closure_violations) > 20:
                print(
                    f"  ... {len(closure_violations) - 20} more",
                    file=sys.stderr,
                )
            archive.close()
            sys.exit(2)
        print("  Source-closure gate: PASS (full/not_required for every row)")
    if do_replay:
        print("Replay mode: will run amendment replay for each statute")
        print(
            "Replay regime: "
            f"metadata_backfill={replay_regime.allow_metadata_backfill} "
            f"oracle_alignment={replay_regime.allow_oracle_alignment} "
            f"metadata_only_effects={replay_regime.allow_metadata_only_effects} "
            f"applicability={replay_regime.applicability_mode} "
            f"authority={replay_regime.authority_mode}"
        )
        if guard_liveness:
            print(
                "Guard-liveness mode: all UK totality probes enabled on the "
                "conserved fold-exit (deny-by-default strict profile)"
            )

    do_commencement = not getattr(args, "no_commencement", False)
    if do_commencement:
        print("Commencement mode: filtering EID scores to commenced provisions (use --no-commencement to disable)")
    score_text = not getattr(args, "no_text_scores", False)
    if not score_text:
        print("Text similarity scoring disabled (--no-text-scores); EID scores and replay diagnostics still run.")

    # Parallelism: None means --parallel was not passed → use cpu-count-bounded
    # default (min(cpu_count, 8)). Pass --parallel N to override.
    workers = _par if _par is not None else _default_uk_bench_workers(do_replay=do_replay)
    do_save = not getattr(args, "no_save", False)

    csv_file = None
    csv_writer = None
    witness_file = None
    witness_writer = None
    diag_file = None

    score_witness_count = 0
    diagnostic_count = 0

    headers = _get_csv_headers(
        has_commencement=do_commencement,
        has_replay=do_replay,
        has_text=score_text,
        has_commencement_error=do_commencement,
    )
    if manifest_path is not None:
        headers += ["manifest_disposition", "manifest_withheld_reason", "manifest_enacted_lens"]
    acc = _BenchRunAccumulator(
        has_commencement=do_commencement and manifest_path is None,
        replay_adjudication_sample_kinds=replay_adjudication_sample_kinds,
        replay_adjudication_sample_limit=replay_adjudication_sample_limit,
    )

    if do_save:
        _BENCH_DIR.mkdir(parents=True, exist_ok=True)
        csv_path = _BENCH_DIR / f"{label}.csv"
        witness_path = _score_witness_path(label)
        diag_path = _bench_diagnostics_path(label)

        csv_file = open(csv_path, "w", newline="", encoding="utf-8")
        csv_writer = csv.writer(csv_file)
        csv_writer.writerow(headers)

        witness_file = open(witness_path, "w", newline="", encoding="utf-8")
        witness_writer = csv.DictWriter(witness_file, fieldnames=_SCORE_WITNESS_HEADERS)
        witness_writer.writeheader()

        diag_file = open(diag_path, "w", encoding="utf-8")

    worker_recycling = (
        f", worker_max_tasks={worker_max_tasks}" if worker_max_tasks is not None else ""
    )
    progress_total = acc.total_count + len(corpus)
    print(f"Scoring {len(corpus)} statutes (workers={workers}{worker_recycling})...")
    if do_replay and workers > 1:
        _, replay_heavy_entries = _partition_uk_replay_heavy_entries(corpus)
        if replay_heavy_entries:
            examples = ", ".join(
                str(entry.get("statute_id") or "") for entry in replay_heavy_entries[:5]
            )
            if len(replay_heavy_entries) > 5:
                examples += f", ... {len(replay_heavy_entries) - 5} more"
            print(
                "Replay memory guard: "
                f"{len(replay_heavy_entries)} heavy row(s) will run in a "
                f"single recycled worker lane ({examples})"
            )
    run_kwargs: dict[str, Any] = {
        "do_replay": do_replay,
        "repo_root": _REPO_ROOT,
        "workers": workers,
        "do_commencement": do_commencement,
        "allow_metadata_backfill": replay_regime.allow_metadata_backfill,
        "allow_oracle_alignment": replay_regime.allow_oracle_alignment,
        "applicability_mode": replay_regime.applicability_mode,
        "authority_mode": replay_regime.authority_mode,
        "allow_metadata_only_effects": replay_regime.allow_metadata_only_effects,
        "score_text": score_text,
        "record_replay_subphases": getattr(args, "phase_timings", False),
    }
    if require_effect_accounting:
        run_kwargs["require_effect_accounting"] = True
    if worker_max_tasks is not None:
        run_kwargs["worker_max_tasks_per_child"] = worker_max_tasks

    def _print_row_start(index: int, total: int, entry: Mapping[str, object]) -> None:
        print(
            _format_uk_bench_row_start(
                index=index,
                total=total,
                entry=entry,
                do_replay=do_replay,
            ),
            file=sys.stderr,
            flush=True,
        )

    run_kwargs["progress_start"] = _print_row_start

    unit_results: "list[BenchUnitResult]" = []
    manifest_results: "dict[str, list[BenchUnitResult]]" = {}
    manifest_outcomes: dict[str, tuple[bool, str]] = {}
    accounting_gate_failures: list[UKEffectAccountingGateFailure] = []
    guard_liveness_failures: list[UKGuardLivenessGateFailure] = []
    try:
        for r in _run_bench(corpus, archive, **run_kwargs):
            manifest_reason = ""
            enacted_lens = ""
            if manifest_path is not None:
                manifest_reason = _manifest_withheld_reason(
                    r, do_replay=do_replay, do_commencement=do_commencement,
                )
                enacted_lens = _manifest_enacted_lens(r, do_commencement=do_commencement)
                r.manifest_outcome = _ManifestBenchOutcome(enacted_lens, manifest_reason)
                if enacted_lens and not manifest_reason:
                    manifest_results.setdefault(enacted_lens, []).append(
                        uk_bench_unit_result(r, has_commencement=enacted_lens == "in-force")
                    )
                disposition = _format_manifest_outcome(r, r.manifest_outcome)
                if not manifest_reason and not do_commencement and not do_replay:
                    capture_error = _effect_feed_rejection_reason(r.effect_feed_observations)
                    if capture_error:
                        disposition += f" — effect feed unavailable: {capture_error}"
                manifest_outcomes[r.statute_id] = r.score_withheld, disposition
            else:
                unit_results.append(uk_bench_unit_result(r, has_commencement=do_commencement))
            acc.feed(r)
            if r.effect_accounting_violation_count:
                accounting_gate_failures.append(
                    UKEffectAccountingGateFailure(
                        statute_id=r.statute_id,
                        violations=tuple(r.effect_accounting_violations),
                    )
                )
            elif require_effect_accounting and manifest_reason and r.replay_score < 0:
                accounting_gate_failures.append(
                    UKEffectAccountingGateFailure(
                        statute_id=r.statute_id,
                        violations=(manifest_reason,),
                    )
                )
            if guard_liveness and not any(
                str(adjudication.get("kind") or "")
                == "uk_replay_guard_liveness_executed"
                for adjudication in r.replay_adjudications
            ):
                guard_liveness_failures.append(
                    UKGuardLivenessGateFailure(
                        statute_id=r.statute_id,
                        reason=(
                            "conserved replay fold returned no "
                            "uk_replay_guard_liveness_executed receipt"
                        ),
                    )
                )
            if guard_liveness:
                skipped_probe_kinds = tuple(
                    str(adjudication.get("kind") or "")
                    for adjudication in r.replay_adjudications
                    if str(adjudication.get("kind") or "").endswith(
                        "_probe_skipped"
                    )
                )
                if skipped_probe_kinds:
                    guard_liveness_failures.append(
                        UKGuardLivenessGateFailure(
                            statute_id=r.statute_id,
                            reason=(
                                "one or more fold-exit probes emitted a skip: "
                                + ",".join(skipped_probe_kinds[:8])
                            ),
                        )
                    )

            done = acc.total_count

            score_fragment = (
                "withheld"
                if manifest_reason
                else _format_uk_bench_progress_score(r, has_commencement=do_commencement)
            )
            replay_fragment = (
                _format_uk_bench_progress_replay(r, has_commencement=do_commencement)
                if do_replay
                else ""
            )
            diagnostic_fragment = _format_uk_bench_progress_diagnostics(r)

            print(
                f"  [{done}/{progress_total}] {r.statute_id:<30} "
                f"{score_fragment}{replay_fragment} "
                f"({r.duration_s:.2f}s) status={r.bench_status} {diagnostic_fragment}",
                file=sys.stderr,
            )

            if do_save:
                assert csv_writer is not None
                assert witness_writer is not None
                assert diag_file is not None
                csv_row = _get_csv_row(
                    r,
                    has_commencement=do_commencement,
                    has_replay=do_replay,
                    has_text=score_text,
                    has_commencement_error=do_commencement,
                )
                if manifest_path is not None:
                    csv_row.extend(("withheld" if manifest_reason else "scored", manifest_reason, enacted_lens))
                csv_writer.writerow(csv_row)

                w_rows = _get_score_witness_dict_rows(r, label)
                for w_row in w_rows:
                    witness_writer.writerow(w_row)
                    score_witness_count += 1

                diag_rows = _bench_diagnostic_rows_for_result(r, label)
                for diag_row in diag_rows:
                    diag_file.write(json.dumps(diag_row, ensure_ascii=False, sort_keys=True) + "\n")
                    diagnostic_count += 1

            del r
    finally:
        archive.close()

        if csv_file:
            csv_file.close()
        if witness_file:
            witness_file.close()
        if diag_file:
            diag_file.close()

    if do_save:
        if score_witness_count == 0:
            witness_path = _score_witness_path(label)
            if witness_path.exists():
                witness_path.unlink()
        else:
            print(f"Score witnesses saved: {_score_witness_path(label)} rows={score_witness_count}")

        if diagnostic_count == 0:
            diag_path = _bench_diagnostics_path(label)
            if diag_path.exists():
                diag_path.unlink()
            report_path = _bench_diagnostics_report_path(label)
            if report_path.exists():
                report_path.unlink()
        else:
            print(f"Bench diagnostics saved: {_bench_diagnostics_path(label)} rows={diagnostic_count}")
            report_path = _write_bench_diagnostics_report(
                acc,
                label=label,
                diagnostic_count=diagnostic_count,
                score_witness_count=score_witness_count,
            )
            if report_path is not None:
                print(f"Bench diagnostics report saved: {report_path}")

        print(f"Results saved: {_BENCH_DIR / f'{label}.csv'}")

        _append_history(acc, label, score_witness_count)

    # Unified cross-jurisdiction headline (worst-of structural EID + text axes),
    # rendered by default. The detailed bespoke UK report below is preserved in
    # full — its load-bearing diagnostics (commencement lens, replay regime,
    # adjudication buckets, source/effect-feed lanes) carry information the
    # unified summary intentionally does not.
    from lawvm.core.bench_aggregate import render_summary

    print()
    if manifest_path is None:
        for line in render_summary(unit_results, label, jurisdiction="uk"):
            print(line)
    else:
        _print_manifest_score_summaries(manifest_results, label)

    if replay_adjudication_sample_kinds:
        _print_report(
            acc,
            label,
            replay_adjudication_sample_kinds=replay_adjudication_sample_kinds,
            replay_adjudication_sample_limit=replay_adjudication_sample_limit,
            summary_only=getattr(args, "summary_only", False),
        )
    else:
        _print_report(acc, label, summary_only=getattr(args, "summary_only", False))

    if getattr(args, "phase_timings", False) and not getattr(args, "summary_only", False):
        _print_phase_timing_rows(acc)

    if manifest_path is not None:
        if not do_replay:
            manifest_mode = "enacted comparison"
        elif replay_regime == UKReplayRegime.source_first():
            manifest_mode = "source-first candidate replay"
        elif replay_regime.allow_oracle_alignment:
            manifest_mode = "oracle-aligned replay"
        else:
            manifest_mode = "custom replay, oracle alignment disabled"
        _print_manifest_cohort(
            manifest_mode, [manifest_outcomes[entry["statute_id"]] for entry in corpus],
        )

    if require_effect_accounting:
        if accounting_gate_failures:
            print(
                "Effect-accounting gate: FAIL "
                f"rows={len(accounting_gate_failures)}",
                file=sys.stderr,
            )
            for failure in accounting_gate_failures[:20]:
                print(
                    f"  {failure.statute_id}: "
                    f"{'; '.join(failure.violations[:8])}",
                    file=sys.stderr,
                )
            if len(accounting_gate_failures) > 20:
                print(
                    f"  ... {len(accounting_gate_failures) - 20} more",
                    file=sys.stderr,
                )
            sys.exit(1)
        print("Effect-accounting gate: PASS (every selected row is conserved)")

    if guard_liveness:
        if guard_liveness_failures:
            print(
                "Guard-liveness gate: FAIL "
                f"rows={len(guard_liveness_failures)}",
                file=sys.stderr,
            )
            for failure in guard_liveness_failures[:20]:
                print(
                    f"  {failure.statute_id}: {failure.reason}",
                    file=sys.stderr,
                )
            if len(guard_liveness_failures) > 20:
                print(
                    f"  ... {len(guard_liveness_failures) - 20} more",
                    file=sys.stderr,
                )
            sys.exit(1)
        print("Guard-liveness gate: PASS (conserved fold receipt observed for every row)")
