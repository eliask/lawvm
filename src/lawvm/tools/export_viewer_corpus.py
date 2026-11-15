"""Export a jurisdiction's viewer corpus and write a complete manifest.

This is an orchestration tool around the existing replay-derived transition-graph
exporter.  It does not decide which legal operations are valid: replay and
the transition-graph exporter remain the source of the projected evidence.  The tool owns only the
enumeration/accounting layer, so every requested ``(work, language)`` ends up
as either a published DB manifest entry or a typed failure row.

The default Finnish invocation retains its existing corpus/census behavior,
but the exporter itself is not Finnish-specific: callers select a jurisdiction
adapter and language(s), and the same bounded worker pipeline can export UK or
another registered transition-graph jurisdiction.  ``all`` uses a native
enumerator when the adapter provides one; ``bench`` uses the adapter's
registered census.  A jurisdiction without a native enumerator requires an
explicit work list (or its registered benchmark census); it is never guessed
from a foreign corpus.
"""

import argparse
import csv
import dataclasses
import multiprocessing
import hashlib
import json
import os
import sqlite3
import tempfile
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, Future, wait
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

from lawvm.tools.export_transition_graph import (
    SCHEMA_VERSION as TRANSITION_GRAPH_SCHEMA_VERSION,
    ExportStats,
    export_transition_graph,
)
from lawvm.core.regex_safety import compile_classifier_regex

SUPPORTED_TRANSITION_GRAPH_SCHEMAS = frozenset(
    {"transition-graph.v1", TRANSITION_GRAPH_SCHEMA_VERSION}
)
from lawvm.tools.export_statute_family import (
    FAMILY_GRAPH_SCHEMA_VERSION,
    LEGACY_FAMILY_GRAPH_SCHEMA_VERSION,
    export_statute_family_db,
    read_successor_edges,
)
SUPPORTED_FAMILY_GRAPH_SCHEMAS = frozenset(
    {LEGACY_FAMILY_GRAPH_SCHEMA_VERSION, FAMILY_GRAPH_SCHEMA_VERSION}
)
from lawvm.tools.transition_graph_profile import TransitionGraphExportProfile
from lawvm.tools.transition_graph_profile import ExportTitleMetadata
from lawvm.tools.transition_graph_jurisdictions import (
    TransitionGraphJurisdictionAdapter,
    transition_graph_adapter_for_jurisdiction,
    transition_graph_task_scope,
)
from lawvm.ingest.parallel_text_witness import (
    FINLEX_VIEWER_INVARIANT_SPEC,
    ParallelTextDisagreement,
    cross_check_parallel_text,
)
from lawvm.core.statute_family import StatuteFamilyEdge

from lawvm.corpus_store import resolve_data_path

_SAFE_FILE_PART_RE = compile_classifier_regex(
    r"[^A-Za-z0-9._-]+",
    classifier_id="tools.export_viewer_corpus.SAFE_FILE_PART_RE",
    enable_prefilter=False,
)
_DEFAULT_CENSUS = {
    "fi": resolve_data_path("finland", "bench_corpus.csv"),
    "fi-sv": resolve_data_path("finland", "bench_corpus_sv.csv"),
    "uk": resolve_data_path("uk", "bench_corpus.csv"),
}
_MANIFEST_SCHEMA = "lawvm.viewer-manifest.v2"
_DEFAULT_WORKERS = 2
# Keep the default admission envelope below the repository's normal
# sub-gigabyte worker budget.  Callers can opt into a larger bounded envelope
# explicitly, but a plain export must not reserve multi-gigabyte workers.
_DEFAULT_WORKER_MEMORY_MIB = 768
_DEFAULT_MEMORY_BUDGET_MIB = 4096
_DEFAULT_MAX_TASKS_PER_WORKER = 1
_MAX_WORKERS = 8
_ARTIFACT_LAYOUT = "jurisdiction-year-sharded.v1"
_FAMILY_ARTIFACT_DIRNAME = "families"
_FAMILY_BUNDLE_RULE_ID = "viewer.statute_family.auto_bundle.explicit_edges.v1"
_LANGUAGE_ALIASES = {
    "fi": "fi",
    "fi-fi": "fi",
    "fin": "fi",
    "sv": "sv",
    "fi-se": "sv",
    "swe": "sv",
}

@dataclasses.dataclass(frozen=True, slots=True)
class ViewerExportJob:
    """Pickle-safe description of one independent transition-graph export."""

    work_id: str
    language: str
    jurisdiction: str
    db_path: Path
    manifest_path: Path
    granularity: str


@dataclasses.dataclass(frozen=True, slots=True)
class ViewerExportOutcome:
    """One worker disposition; exactly one of entry/failure is populated."""

    job: ViewerExportJob
    entry: dict[str, object] | None = None
    failure: ViewerExportFailure | None = None

    def __post_init__(self) -> None:
        if (self.entry is None) == (self.failure is None):
            raise ValueError("viewer export outcome must contain exactly one disposition")


@dataclasses.dataclass(frozen=True, slots=True)
class ViewerExportFailure:
    work_id: str
    language: str
    error_type: str
    message: str


@dataclasses.dataclass(frozen=True, slots=True)
class ViewerCorpusExportResult:
    manifest_path: str
    requested_count: int
    # Newly written artifacts. Reused/skipped artifacts are counted separately
    # and still appear in the manifest entries.
    exported_count: int
    failure_count: int
    skipped_count: int
    reused_count: int
    failures: tuple[ViewerExportFailure, ...]
    # Family artifacts are composed separately from requested work/language
    # jobs, but their disposition is still returned so callers need not reopen
    # the manifest just to discover a rejected family container.
    family_entry_count: int = 0
    family_failures: tuple[ViewerExportFailure, ...] = ()
    requested_workers: int = 0
    effective_workers: int = 0
    family_bundled_work_count: int = 0
    # A residual is non-blocking: the selected scope did not contain every
    # endpoint of an explicit component, so standalone artifacts remain the
    # honest projection for this run.
    family_residuals: tuple["ViewerFamilyResidual", ...] = ()


@dataclasses.dataclass(frozen=True, slots=True)
class ViewerFamilyResidual:
    """A promoted edge component not bundled in this scoped export."""

    family_id: str
    language: str
    reason_code: str
    missing_work_ids: tuple[str, ...]


@dataclasses.dataclass(frozen=True, slots=True)
class _FamilyBundleCandidate:
    """One connected successor component eligible for one language DB.

    ``work_ids`` are the canonical IDs from the already-exported segment
    artifacts.  ``edge_rows`` retain the source JSON objects byte-for-byte in
    meaning so a multi-component dossier can be narrowed without inventing a
    second edge representation.
    """

    language: str
    family_id: str
    work_ids: tuple[str, ...]
    edge_rows: tuple[dict[str, object], ...]


def _canonical_fi_work_id(raw: str) -> str:
    from lawvm.finland.statute_id import canonical_statute_id

    value = str(raw).strip()
    if value.count("/") != 1:
        raise ValueError(f"invalid Finnish statute id {value!r}: expected year/number")
    canonical = canonical_statute_id(value)
    year_or_number, separator, number_or_year = canonical.partition("/")
    if not separator or not year_or_number or not number_or_year:
        raise ValueError(f"invalid Finnish statute id {value!r}: expected year/number")
    if not year_or_number.replace("-", "").isdigit() or not number_or_year.isdigit():
        raise ValueError(f"invalid Finnish statute id {value!r}: expected year/number")
    return canonical


def _adapter_for(jurisdiction: str) -> TransitionGraphJurisdictionAdapter:
    return transition_graph_adapter_for_jurisdiction(jurisdiction)


def _canonical_work_id(raw: str, *, jurisdiction: str = "fi") -> str:
    value = str(raw).strip()
    if not value:
        raise ValueError("work id must be non-empty")
    if jurisdiction == "fi":
        return _canonical_fi_work_id(value)
    canonical = _adapter_for(jurisdiction).profile.canonical_statute_id(value)
    if not canonical:
        raise ValueError(f"jurisdiction {jurisdiction!r} returned an empty canonical work id")
    return canonical


def _read_work_list(path: Path, *, jurisdiction: str = "fi") -> tuple[str, ...]:
    """Read a newline, CSV, or JSON work list without guessing its identity."""

    text = path.read_text(encoding="utf-8")
    suffix = path.suffix.lower()
    raw_values: list[str] = []
    if suffix == ".json":
        payload = json.loads(text)
        if isinstance(payload, list):
            raw_values = [str(item) for item in payload]
        elif isinstance(payload, dict) and isinstance(payload.get("statutes"), list):
            raw_values = [str(item.get("work_id", item.get("statute_id", "")))
                          if isinstance(item, dict) else str(item)
                          for item in payload["statutes"]]
        else:
            raise ValueError(f"work list {path} must be a JSON array or {{statutes: [...]}}")
    elif suffix == ".csv":
        with path.open(newline="", encoding="utf-8") as handle:
            rows = list(csv.reader(handle))
        if not rows:
            raw_values = []
        else:
            header = [cell.strip().lower() for cell in rows[0]]
            field_index = next(
                (header.index(name) for name in ("sid", "statute_id", "work_id") if name in header),
                None,
            )
            if field_index is None:
                # The checked-in Swedish census is intentionally headerless
                # (n_fi_amendments,n_sv_amendments,sid); an explicit work list
                # must still be readable without guessing a legal identity.
                # Its final column is the documented statute id.
                raw_values = [row[-1] if row else "" for row in rows]
            else:
                raw_values = [row[field_index] if len(row) > field_index else "" for row in rows[1:]]
    else:
        raw_values = [line.strip() for line in text.splitlines()]

    normalized: set[str] = set()
    for raw in raw_values:
        value = str(raw).strip()
        if not value or value.startswith("#"):
            continue
        normalized.add(_canonical_work_id(value, jurisdiction=jurisdiction))
    return tuple(sorted(normalized))


def _census_path(jurisdiction: str, *, language: str | None = None) -> Path | None:
    if jurisdiction == "fi" and language == "sv":
        return _DEFAULT_CENSUS.get("fi-sv")
    return _DEFAULT_CENSUS.get(jurisdiction)


def enumerate_work_ids(
    *, jurisdiction: str, scope: str, work_list: Path | None,
    language: str | None = None,
) -> tuple[str, ...]:
    if scope not in {"all", "bench"}:
        raise ValueError("scope must be all or bench")
    if work_list is not None:
        return _read_work_list(work_list, jurisdiction=jurisdiction)
    if jurisdiction == "fi" and scope == "all":
        from lawvm.finland.corpus import get_corpus_store

        store = get_corpus_store(readonly=True)
        lane = language or "fi"
        list_expression_ids = getattr(store, "list_expression_statute_ids", None)
        if callable(list_expression_ids):
            values = list_expression_ids(lane)
        elif lane == "fi":
            # A custom/legacy CorpusStore may not expose the newer explicit
            # expression enumerator.  Its old list is authoritative only for
            # the Finnish lane; never use it as a Swedish fallback.
            values = store.list_statute_ids()
        else:
            raise ValueError(
                "Finnish Swedish all-scope enumeration requires an archive "
                "store with an explicit expression enumerator "
                "list_expression_statute_ids('sv')"
            )
        return tuple(sorted({
            _canonical_work_id(value, jurisdiction=jurisdiction) for value in values
        }))
    census = _census_path(jurisdiction)
    if census is None or not census.exists():
        raise ValueError(
            f"jurisdiction {jurisdiction!r} has no default {scope!r} census; provide --work-list"
        )
    return _read_work_list(census, jurisdiction=jurisdiction)


def _work_ids_by_language(
    *, jurisdiction: str = "fi", languages: Sequence[str], scope: str,
    work_list: Path | None,
) -> dict[str, tuple[str, ...]]:
    if work_list is not None:
        shared = _read_work_list(work_list, jurisdiction=jurisdiction)
        return {language: shared for language in languages}
    if jurisdiction == "fi" and scope == "all":
        return {
            language: enumerate_work_ids(
                jurisdiction=jurisdiction,
                scope=scope,
                work_list=None,
                language=language,
            )
            for language in languages
        }
    if scope == "bench" and jurisdiction == "fi":
        result: dict[str, tuple[str, ...]] = {}
        for language in languages:
            census = _census_path(jurisdiction, language=language)
            if census is None or not census.exists():
                raise ValueError(
                    f"Finnish language {language!r} has no witnessed bench census; "
                    "provide --work-list"
                )
            result[language] = _read_work_list(census, jurisdiction=jurisdiction)
        return result
    if scope == "bench":
        shared = enumerate_work_ids(jurisdiction=jurisdiction, scope=scope, work_list=None)
        return {language: shared for language in languages}
    shared = enumerate_work_ids(jurisdiction=jurisdiction, scope=scope, work_list=None)
    return {language: shared for language in languages}


def _safe_db_name(work_id: str, language: str) -> str:
    raw = f"{language}-{work_id.replace('/', '-')}.db"
    return _SAFE_FILE_PART_RE.sub("-", raw)


def _artifact_year(work_id: str, *, jurisdiction: str) -> str:
    """Return the witnessed publication year used for artifact sharding.

    This is an output-layout discriminator only; it does not authorize or
    reinterpret legal state.  Each registered jurisdiction has an explicit id
    grammar here so an unrecognised shape fails instead of falling into one
    giant catch-all directory.
    """

    if jurisdiction == "fi":
        from lawvm.finland.statute_id import split_year_num

        year_num = split_year_num(work_id)
        if year_num is None:
            raise ValueError(
                "VIEWER_ARTIFACT_SHARD_YEAR_UNRESOLVED: Finnish work id "
                f"{work_id!r} has no witnessed year component"
            )
        year, _number = year_num
        return year
    if jurisdiction == "uk":
        parts = work_id.split("/")
        if len(parts) < 3 or not parts[1].isdigit() or len(parts[1]) != 4:
            raise ValueError(
                "VIEWER_ARTIFACT_SHARD_YEAR_UNRESOLVED: UK work id "
                f"{work_id!r} has no witnessed four-digit year component"
            )
        return parts[1]
    raise ValueError(
        "VIEWER_ARTIFACT_SHARD_YEAR_UNSUPPORTED: no registered shard-year "
        f"rule for jurisdiction {jurisdiction!r}"
    )


def _artifact_db_path(
    target_dir: Path,
    *,
    work_id: str,
    language: str,
    jurisdiction: str,
) -> Path:
    """Return the sole generated-artifact path for one work expression.

    Ordinary transition DBs intentionally have no flat-layout fallback.  The
    jurisdiction/year directories are part of the v1 artifact layout and are
    created by the transition-graph exporter immediately before writing.
    """

    year = _artifact_year(work_id, jurisdiction=jurisdiction)
    return target_dir / jurisdiction / year / _safe_db_name(work_id, language)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _fi_profile_for(language: str) -> TransitionGraphExportProfile:
    from lawvm.finland.transition_graph_profile import finland_transition_graph_export_profile

    profile = finland_transition_graph_export_profile()
    if language == "fi":
        return profile
    if language == "sv":
        return dataclasses.replace(profile, lang="sv")
    raise ValueError(f"unsupported Finnish viewer language {language!r}; expected fi or sv")


def _profile_for_jurisdiction(
    jurisdiction: str, language: str,
) -> tuple[TransitionGraphJurisdictionAdapter, TransitionGraphExportProfile]:
    adapter = _adapter_for(jurisdiction)
    profile = (
        _fi_profile_for(language)
        if jurisdiction == "fi"
        else adapter.profile
        if language == adapter.profile.lang
        else dataclasses.replace(adapter.profile, lang=language)
    )
    return adapter, profile


def _fi_runner_for(language: str):
    from lawvm.finland.transition_graph_replay import run_fi_transition_graph_replay

    if language == "fi":
        return run_fi_transition_graph_replay
    if language == "sv":
        from lawvm.finland.expression_lane import FinlandExpressionLane
        from lawvm.finland.language import FinlandExpressionLanguage

        lane = FinlandExpressionLane.fi_johtolause_payload_body(
            payload_language=FinlandExpressionLanguage.SV,
            # A Swedish expression can legitimately have a missing source for
            # one amendment even when the act and its other amendments are
            # present in the local farchive.  Preserve that absence as a
            # typed evidence gap and continue with later available acts;
            # never substitute Finnish amendment prose.
            allow_missing_payload_source=True,
        )

        def run_sv(statute_id: str, *, profile: TransitionGraphExportProfile):
            return run_fi_transition_graph_replay(
                statute_id,
                profile=profile,
                expression_lane=lane,
            )

        return run_sv
    raise ValueError(f"unsupported Finnish viewer language {language!r}; expected fi or sv")


def _runner_for_jurisdiction(
    jurisdiction: str,
    language: str,
    adapter: TransitionGraphJurisdictionAdapter,
):
    if jurisdiction == "fi":
        return _fi_runner_for(language)
    return adapter.replay_runner


def _entry_from_stats(
    stats: ExportStats,
    *,
    work_id: str,
    language: str,
    db_path: Path,
    manifest_path: Path,
    jurisdiction: str = "fi",
    default_language: str = "fi",
    title_metadata: ExportTitleMetadata | None = None,
) -> dict[str, object]:
    # A language-qualified id is required for a non-default expression so the
    # viewer's identity index cannot silently let one expression overwrite the
    # other.  This applies equally to FI, UK, and future adapter languages.
    selector_id = work_id if language == default_language else f"{work_id}~{language}"
    aliases = [f"{work_id}@{language}", f"{work_id}:{language}"]
    metadata = title_metadata or ExportTitleMetadata(
        title=None,
        source="replay_bundle",
        status="source_resolver_not_registered",
    )
    entry: dict[str, object] = {
        "statute_id": selector_id,
        "work_id": work_id,
        "expression_group": f"{jurisdiction}:work:{work_id}",
        "title": metadata.title or stats.title or work_id,
        "title_source": metadata.source,
        "title_status": metadata.status,
        "db": Path(os.path.relpath(db_path, start=manifest_path.parent)).as_posix(),
        "change_count": stats.n_change_dates,
        "lang": language,
        "jurisdiction": jurisdiction,
        "aliases": aliases,
        "artifact_size_bytes": stats.db_size_bytes,
        "artifact_sha256": _sha256(db_path),
        "export_id": f"{jurisdiction}-transition-graph:{language}:{work_id}",
    }
    if metadata.locator:
        entry["title_source_locator"] = metadata.locator
    return entry


def _entry_from_existing_db(
    db_path: Path,
    *,
    work_id: str,
    language: str,
    manifest_path: Path,
    jurisdiction: str = "fi",
    default_language: str = "fi",
    title_metadata: ExportTitleMetadata | None = None,
) -> dict[str, object]:
    """Read and validate one reusable transition artifact.

    ``--skip-existing`` is a reuse disposition only after the artifact has
    passed the same identity/schema checks that make a newly exported DB
    publishable.  A corrupt or foreign SQLite file is a failed job, never both
    skipped and failed.
    """

    with sqlite3.connect(db_path) as conn:
        rows = conn.execute("SELECT key, value FROM meta").fetchall()
    values: dict[str, object] = {}
    for key, raw_value in rows:
        if not isinstance(key, str) or not isinstance(raw_value, str):
            raise ValueError(f"{db_path} meta contains a non-text key/value")
        try:
            values[key] = json.loads(raw_value)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{db_path} meta.{key} is not valid JSON") from exc
    if values.get("schema_version") not in SUPPORTED_TRANSITION_GRAPH_SCHEMAS:
        raise ValueError(
            f"{db_path} meta.schema_version must be one of "
            f"{sorted(SUPPORTED_TRANSITION_GRAPH_SCHEMAS)!r}"
        )
    if values.get("statute_id") != work_id:
        raise ValueError(
            f"{db_path} meta.statute_id does not match requested {work_id!r}"
        )
    title = values.get("title")
    lang = values.get("lang")
    change_dates = values.get("change_dates")
    if not isinstance(title, str) or not title.strip():
        raise ValueError(f"{db_path} meta.title must be non-empty text")
    if lang != language:
        raise ValueError(f"{db_path} meta.lang does not match requested {language!r}")
    stored_jurisdiction = values.get("jurisdiction")
    if stored_jurisdiction is not None and stored_jurisdiction != jurisdiction:
        raise ValueError(
            f"{db_path} meta.jurisdiction does not match requested {jurisdiction!r}"
        )
    if not isinstance(change_dates, list) or not all(isinstance(item, str) for item in change_dates):
        raise ValueError(f"{db_path} meta.change_dates must be a JSON date array")
    selector_id = work_id if language == default_language else f"{work_id}~{language}"
    metadata = title_metadata or ExportTitleMetadata(
        title=None,
        source="replay_bundle",
        status="source_resolver_not_registered",
    )
    entry: dict[str, object] = {
        "statute_id": selector_id,
        "work_id": work_id,
        "expression_group": f"{jurisdiction}:work:{work_id}",
        "title": metadata.title or title,
        "title_source": metadata.source,
        "title_status": metadata.status,
        "db": Path(os.path.relpath(db_path, start=manifest_path.parent)).as_posix(),
        "change_count": len(change_dates),
        "lang": language,
        "jurisdiction": jurisdiction,
        "aliases": [f"{work_id}@{language}", f"{work_id}:{language}"],
        "artifact_size_bytes": db_path.stat().st_size,
        "artifact_sha256": _sha256(db_path),
        "export_id": f"{jurisdiction}-transition-graph:{language}:{work_id}",
    }
    if metadata.locator:
        entry["title_source_locator"] = metadata.locator
    return entry


def _entry_from_family_db(
    db_path: Path,
    *,
    manifest_path: Path,
    title_resolver: Callable[[str, str], ExportTitleMetadata] | None = None,
) -> dict[str, object]:
    """Build a manifest entry for one validated namespaced family artifact.

    Family DBs are projection containers: their segment rows remain separate
    work identities, while the viewer opens the bytes once and switches the
    active namespace in memory.  The manifest therefore carries explicit
    ``segment_id``/``work_id`` pairs instead of asking the browser to infer
    table names from a title or date.
    """

    try:
        with sqlite3.connect(db_path) as conn:
            meta_rows = conn.execute("SELECT key, value FROM meta").fetchall()
            segments = conn.execute(
                "SELECT segment_id, work_id, title, change_dates FROM family_segments "
                "ORDER BY ordinal, segment_id"
            ).fetchall()
            table_names = {
                row[0] for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            required_tables = {
                "family_boundaries", "family_timeline_points", "family_boundary_effects",
            }
            missing_tables = sorted(required_tables - table_names)
            if missing_tables:
                raise ValueError(
                    f"{db_path} is missing required family tables: {', '.join(missing_tables)}"
                )
            boundary_rows = conn.execute(
                "SELECT boundary_id, predecessor_segment_id, successor_segment_id, "
                "effective_from, witness_id, witness_text, rule_id, relation_status, effects_json "
                "FROM family_boundaries ORDER BY boundary_id"
            ).fetchall()
            effect_rows = conn.execute(
                "SELECT boundary_id, effect, witness_id, witness_text, rule_id "
                "FROM family_boundary_effects ORDER BY boundary_id, effect_ordinal"
            ).fetchall()
            point_rows = conn.execute(
                "SELECT point_id, segment_id, point_kind, local_checkpoint_date, boundary_id "
                "FROM family_timeline_points ORDER BY axis_ordinal, point_id"
            ).fetchall()
    except (OSError, sqlite3.Error) as exc:
        raise ValueError(f"{db_path} is not a readable family SQLite artifact") from exc
    values: dict[str, object] = {}
    for key, raw_value in meta_rows:
        if not isinstance(key, str) or not isinstance(raw_value, str):
            raise ValueError(f"{db_path} family meta contains a non-text key/value")
        try:
            values[key] = json.loads(raw_value)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{db_path} meta.{key} is not valid JSON") from exc
    family_schema = values.get("schema_version")
    if family_schema not in SUPPORTED_FAMILY_GRAPH_SCHEMAS:
        raise ValueError(
            f"{db_path} meta.schema_version must be one of "
            f"{sorted(SUPPORTED_FAMILY_GRAPH_SCHEMAS)!r}"
        )
    if family_schema == FAMILY_GRAPH_SCHEMA_VERSION:
        missing_derivation_tables = sorted(
            {
                "segment_derivation_edges",
                "segment_derivation_assessments",
                "segment_derivation_residuals",
            } - table_names
        )
        if missing_derivation_tables:
            raise ValueError(
                f"{db_path} is missing required v2 derivation tables: "
                f"{', '.join(missing_derivation_tables)}"
            )
    family_id = values.get("family_id")
    title = values.get("title")
    jurisdiction = values.get("jurisdiction")
    language = values.get("lang")
    if not all(isinstance(value, str) and value.strip() for value in (family_id, title, jurisdiction, language)):
        raise ValueError(f"{db_path} family identity metadata is incomplete")
    if not segments:
        raise ValueError(f"{db_path} family_segments is empty")
    segment_entries: list[dict[str, object]] = []
    seen_ids: set[str] = set()
    seen_work_ids: set[str] = set()
    for segment_id, work_id, segment_title, raw_dates in segments:
        if not isinstance(segment_id, str) or not segment_id.strip():
            raise ValueError(f"{db_path} has an empty segment_id")
        if not isinstance(work_id, str) or not work_id.strip():
            raise ValueError(f"{db_path} has an empty family work_id")
        if segment_id in seen_ids or work_id in seen_work_ids:
            raise ValueError(f"{db_path} has duplicate family segment identity")
        seen_ids.add(segment_id)
        seen_work_ids.add(work_id)
        try:
            dates = json.loads(raw_dates) if isinstance(raw_dates, str) else raw_dates
        except json.JSONDecodeError as exc:
            raise ValueError(f"{db_path} change_dates is not valid JSON") from exc
        if not isinstance(dates, list) or not all(isinstance(date, str) for date in dates):
            raise ValueError(f"{db_path} segment {segment_id} change_dates is invalid")
        title_metadata = (
            title_resolver(work_id, str(language))
            if title_resolver is not None
            else ExportTitleMetadata(
                title=None,
                source="family_db_meta",
                status="source_resolver_not_registered",
            )
        )
        segment_entry: dict[str, object] = {
            "segment_id": segment_id,
            "work_id": work_id,
            "title": title_metadata.title or str(segment_title or work_id),
            "title_source": title_metadata.source,
            "title_status": title_metadata.status,
            # Keep the reciprocal year/number spelling as an explicit
            # selector alias.  The family DB's work_id remains authoritative;
            # this only preserves the two established Finlex/engine display
            # forms for navigation and old permalinks.
            "aliases": [
                f"{work_id.split('/', 1)[1]}/{work_id.split('/', 1)[0]}"
            ] if work_id.count('/') == 1 else [],
            "change_count": len(dates),
        }
        if title_metadata.locator:
            segment_entry["title_source_locator"] = title_metadata.locator
        segment_entries.append(segment_entry)
    segment_ids = {str(item["segment_id"]) for item in segment_entries}
    effects_by_boundary: dict[str, list[str]] = {}
    for boundary_id, effect, witness_id, witness_text, rule_id in effect_rows:
        if not all(isinstance(value, str) and value.strip() for value in (
            boundary_id, effect, witness_id, witness_text, rule_id,
        )):
            raise ValueError(f"{db_path} contains an under-witnessed boundary effect")
        effects_by_boundary.setdefault(boundary_id, []).append(effect)
    boundary_ids: set[str] = set()
    for row in boundary_rows:
        boundary_id, predecessor_id, successor_id, effective_from, witness_id, witness_text, rule_id, relation_status, effects_json = row
        if not isinstance(boundary_id, str) or not boundary_id.strip() or boundary_id in boundary_ids:
            raise ValueError(f"{db_path} has an invalid or duplicate boundary_id")
        boundary_ids.add(boundary_id)
        if predecessor_id not in segment_ids or successor_id not in segment_ids:
            raise ValueError(f"{db_path} boundary {boundary_id} references an unknown segment")
        if not all(isinstance(value, str) and value.strip() for value in (
            effective_from, witness_id, witness_text, rule_id, relation_status,
        )):
            raise ValueError(f"{db_path} boundary {boundary_id} is missing witness metadata")
        try:
            declared_effects = json.loads(effects_json)
        except (TypeError, json.JSONDecodeError) as exc:
            raise ValueError(f"{db_path} boundary {boundary_id} effects_json is invalid") from exc
        if not isinstance(declared_effects, list) or not all(isinstance(effect, str) for effect in declared_effects):
            raise ValueError(f"{db_path} boundary {boundary_id} effects_json must be a string array")
        witnessed_effects = effects_by_boundary.get(boundary_id, [])
        if sorted(set(declared_effects)) != sorted(set(witnessed_effects)):
            raise ValueError(
                f"{db_path} boundary {boundary_id} declared effects and witnessed effects disagree"
            )
    for point_id, segment_id, point_kind, local_date, boundary_id in point_rows:
        if segment_id not in segment_ids:
            raise ValueError(f"{db_path} timeline point {point_id!r} references an unknown segment")
        if point_kind not in {"origin", "checkpoint"}:
            raise ValueError(f"{db_path} timeline point {point_id!r} has an unknown point_kind")
        if point_kind == "checkpoint" and not isinstance(local_date, str):
            raise ValueError(f"{db_path} checkpoint point {point_id!r} lacks local date")
        if boundary_id is not None and boundary_id not in boundary_ids:
            raise ValueError(f"{db_path} timeline point {point_id!r} references an unknown boundary")
    return {
        "schema": str(family_schema),
        "statute_id": str(family_id),
        "family_artifact_key": str(family_id),
        "family_db": Path(os.path.relpath(db_path, start=manifest_path.parent)).as_posix(),
        "title": str(title),
        "jurisdiction": str(jurisdiction),
        "lang": str(language),
        # Family IDs are normally language-prefixed (fi-family/... and
        # sv-family/...).  Strip that projection prefix so corresponding
        # FI/SV chains receive one source-expression group without treating
        # the two independently replay-derived artifacts as one legal identity.
        "expression_group": (
            f"{jurisdiction}:family:{str(family_id)[len(str(language)) + 8:]}"
            if str(family_id).startswith(f"{language}-family/")
            else f"{jurisdiction}:family:{str(family_id)}"
        ),
        "segment_selector_suffix": "" if str(language) == "fi" else f"~{language}",
        "segments": segment_entries,
        "default_segment_id": segment_entries[0]["segment_id"],
        "aliases": cast(list[object], values["family_aliases"])
        if isinstance(values.get("family_aliases"), list) else [],
        "artifact_size_bytes": db_path.stat().st_size,
        "artifact_sha256": _sha256(db_path),
        "artifact_kind": "statute_family_graph",
    }


def _family_artifact_jurisdiction(db_path: Path) -> str | None:
    """Read only the jurisdiction discriminator used for auto-discovery.

    ``None`` means that the artifact could not be safely classified; callers
    then pass it through the full validator so the malformed file remains a
    visible family failure instead of disappearing from the accounting.
    """

    try:
        with sqlite3.connect(db_path) as conn:
            row = conn.execute(
                "SELECT value FROM meta WHERE key = 'jurisdiction'"
            ).fetchone()
    except (OSError, sqlite3.Error):
        return None
    if row is None or not isinstance(row[0], str):
        return None
    try:
        value = json.loads(row[0])
    except json.JSONDecodeError:
        return None
    return value if isinstance(value, str) and value.strip() else None


def _default_successor_edge_dossier(jurisdiction: str) -> Path | None:
    """Return the repository's promoted edge dossier for a jurisdiction.

    Only an explicitly published dossier is eligible here.  The path is
    anchored to the source tree rather than the caller's current directory so
    an export launched from a service unit cannot accidentally read a sibling
    file with the same relative name.  Other jurisdictions must opt in with a
    caller-provided path until they publish an equivalent dossier.
    """

    if jurisdiction != "fi":
        return None
    return Path(__file__).resolve().parents[3] / "data/finland/reference_successor_edges_fi.jsonl"


def _successor_edge_path(
    value: str | Path | None,
    *,
    jurisdiction: str,
    enabled: bool,
) -> Path | None:
    """Resolve the optional promoted-edge input without guessing a source."""

    if not enabled:
        return None
    if value is not None:
        path = Path(value).expanduser().resolve()
        if not path.is_file():
            raise ValueError(
                "VIEWER_FAMILY_SUCCESSOR_EDGES_MISSING: explicit successor-edge "
                f"dossier does not exist: {path}"
            )
        return path
    default = _default_successor_edge_dossier(jurisdiction)
    if default is not None and default.is_file():
        return default
    return None


def _read_successor_edge_rows(
    path: Path,
) -> tuple[tuple[dict[str, object], StatuteFamilyEdge], ...]:
    """Read validated edge objects alongside their original JSON rows.

    ``export_statute_family_db`` accepts a JSONL path, not an in-memory edge
    set.  Keeping the source rows lets the orchestration layer create a
    component-specific temporary dossier while preserving every witness and
    effect field exactly as supplied by the promotion gate.
    """

    raw_rows: list[dict[str, object]] = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise ValueError(f"cannot read successor-edge dossier {path}: {exc}") from exc
    for line_no, raw in enumerate(lines, 1):
        if not raw.strip():
            continue
        try:
            value = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError(
                f"successor-edge dossier line {line_no} is invalid: {exc.msg}"
            ) from exc
        if not isinstance(value, dict):
            raise ValueError(
                f"successor-edge dossier line {line_no} must be a JSON object"
            )
        raw_rows.append(cast(dict[str, object], value))
    edges = read_successor_edges(path)
    if len(raw_rows) != len(edges):
        raise ValueError(
            f"successor-edge dossier {path} changed while being read: "
            f"{len(raw_rows)} rows versus {len(edges)} validated edges"
        )
    return tuple(zip(raw_rows, edges, strict=True))


def _family_endpoint_key(raw: str, *, jurisdiction: str) -> str:
    """Apply the jurisdiction's explicit work-id canonicalizer to an edge."""

    return _canonical_work_id(raw, jurisdiction=jurisdiction)


def _family_db_name(family_id: str) -> str:
    return f"{_SAFE_FILE_PART_RE.sub('-', family_id.replace('/', '-'))}.db"


def _family_component_id(work_ids: Sequence[str]) -> str:
    """Create a stable projection id without treating it as legal identity."""

    ordered = tuple(sorted(work_ids))
    digest = hashlib.sha256("\n".join(ordered).encode("utf-8")).hexdigest()[:16]
    anchor = _SAFE_FILE_PART_RE.sub("-", ordered[0]).strip("-") or "component"
    return f"successor-chain-{anchor}-{digest}"


def _family_bundle_candidates(
    *,
    entries: Sequence[dict[str, object]],
    manifest_path: Path,
    selected_languages: Sequence[str],
    jurisdiction: str,
    edge_path: Path,
    family_work_keys: set[tuple[str, str]],
) -> tuple[
    tuple[_FamilyBundleCandidate, ...],
    tuple[ViewerExportFailure, ...],
    tuple[ViewerFamilyResidual, ...],
    int,
]:
    """Find complete connected successor components for each language.

    Components are formed from the explicit promoted edge graph only.  A
    component is eligible when every endpoint has a successfully exported
    segment artifact for that language and none is already owned by a family
    artifact.  Partial work lists therefore retain their standalone entries;
    they never get silently converted into a truncated family.
    """

    try:
        rows_and_edges = _read_successor_edge_rows(edge_path)
    except (OSError, ValueError) as exc:
        return (), (
            ViewerExportFailure(
                "successor-edge-dossier",
                "*",
                type(exc).__name__,
                str(exc),
            ),
        ), (), 0
    if not rows_and_edges:
        return (), (), (), 0

    # Resolve each artifact's canonical id once.  Entries are already
    # canonical in normal exports, but this explicit map also handles a
    # caller-supplied reusable DB whose source-facing alias was retained.
    available: dict[str, dict[str, tuple[str, Path]]] = {
        language: {} for language in selected_languages
    }
    failures: list[ViewerExportFailure] = []
    for entry in entries:
        language = entry.get("lang")
        work_id = entry.get("work_id")
        if not isinstance(language, str) or language not in available:
            continue
        if not isinstance(work_id, str) or not work_id.strip():
            continue
        db_path = _entry_db_path(entry, manifest_path)
        if db_path is None:
            continue
        try:
            canonical = _family_endpoint_key(work_id, jurisdiction=jurisdiction)
        except ValueError as exc:
            failures.append(ViewerExportFailure(
                work_id,
                language,
                "FamilySegmentIdentityUnresolved",
                str(exc),
            ))
            continue
        previous = available[language].get(canonical)
        if previous is not None and previous[0] != work_id:
            failures.append(ViewerExportFailure(
                work_id,
                language,
                "FamilySegmentIdentityCollision",
                f"canonical family endpoint {canonical!r} has both {previous[0]!r} and {work_id!r}",
            ))
            continue
        available[language][canonical] = (work_id, db_path)

    graph_edges: list[tuple[dict[str, object], StatuteFamilyEdge, str, str]] = []
    for raw_row, edge in rows_and_edges:
        try:
            predecessor = _family_endpoint_key(
                edge.predecessor_work_id, jurisdiction=jurisdiction,
            )
            successor = _family_endpoint_key(
                edge.successor_work_id, jurisdiction=jurisdiction,
            )
        except ValueError as exc:
            failures.append(ViewerExportFailure(
                f"{edge.predecessor_work_id}->{edge.successor_work_id}",
                "*",
                "FamilyEdgeIdentityUnresolved",
                str(exc),
            ))
            continue
        graph_edges.append((raw_row, edge, predecessor, successor))

    adjacency: dict[str, set[str]] = {}
    for _raw_row, _edge, predecessor, successor in graph_edges:
        adjacency.setdefault(predecessor, set()).add(successor)
        adjacency.setdefault(successor, set()).add(predecessor)

    components: list[tuple[str, ...]] = []
    unvisited = set(adjacency)
    while unvisited:
        start = min(unvisited)
        stack = [start]
        component_nodes: set[str] = set()
        while stack:
            node = stack.pop()
            if node not in unvisited:
                continue
            unvisited.remove(node)
            component_nodes.add(node)
            stack.extend(adjacency.get(node, ()))
        components.append(tuple(sorted(component_nodes)))

    candidates: list[_FamilyBundleCandidate] = []
    residuals: list[ViewerFamilyResidual] = []
    for component_ids in sorted(components):
        component_set = set(component_ids)
        component_rows = tuple(
            raw_row
            for raw_row, _edge, predecessor, successor in graph_edges
            if predecessor in component_set and successor in component_set
        )
        if not component_rows:
            continue
        family_suffix = _family_component_id(component_ids)
        for language in selected_languages:
            language_available = available[language]
            missing = sorted(node for node in component_ids if node not in language_available)
            if missing:
                # This is a scoped export (or a real language source gap),
                # not permission to manufacture a partial chain.  The
                # ordinary entries remain visible and the family can be built
                # on a later full run.  Keep the omitted edge component as an
                # explicit residual so the dossier row is not silently lost.
                residuals.append(ViewerFamilyResidual(
                    family_id=f"{language}-family/{family_suffix}",
                    language=language,
                    reason_code="family_component_scope_incomplete",
                    missing_work_ids=tuple(missing),
                ))
                continue
            if any(
                (language_available[node][0], language) in family_work_keys
                for node in component_ids
            ):
                continue
            candidates.append(_FamilyBundleCandidate(
                language=language,
                family_id=f"{language}-family/{family_suffix}",
                work_ids=component_ids,
                edge_rows=component_rows,
            ))
    return tuple(candidates), tuple(failures), tuple(residuals), len(rows_and_edges)


def _build_family_bundles(
    *,
    entries: Sequence[dict[str, object]],
    family_entries: list[dict[str, object]],
    family_work_keys: set[tuple[str, str]],
    target_dir: Path,
    manifest_path: Path,
    jurisdiction: str,
    selected_languages: Sequence[str],
    successor_edges: Path,
    skip_existing: bool,
) -> tuple[
    set[tuple[str, str]],
    tuple[ViewerExportFailure, ...],
    tuple[ViewerFamilyResidual, ...],
]:
    """Build and validate one family DB for every complete edge component."""

    candidates, candidate_failures, residuals, edge_count = _family_bundle_candidates(
        entries=entries,
        manifest_path=manifest_path,
        selected_languages=selected_languages,
        jurisdiction=jurisdiction,
        edge_path=successor_edges,
        family_work_keys=family_work_keys,
    )
    failures = list(candidate_failures)
    if edge_count == 0:
        return set(), tuple(failures), residuals

    # Build the lookup so each candidate's segment specification names
    # exactly the artifact metadata id and path.
    artifacts: dict[tuple[str, str], Path] = {}
    canonical_artifacts: dict[tuple[str, str], str] = {}
    for entry in entries:
        language = entry.get("lang")
        work_id = entry.get("work_id")
        db_path = _entry_db_path(entry, manifest_path)
        if (
            not isinstance(language, str)
            or not isinstance(work_id, str)
            or db_path is None
        ):
            continue
        try:
            canonical = _family_endpoint_key(work_id, jurisdiction=jurisdiction)
        except ValueError:
            continue
        artifacts[(language, canonical)] = db_path
        canonical_artifacts[(language, canonical)] = work_id

    all_edge_row_count = edge_count
    bundled: set[tuple[str, str]] = set()
    for candidate in candidates:
        try:
            first_work_id = canonical_artifacts[(candidate.language, candidate.work_ids[0])]
            year = _artifact_year(first_work_id, jurisdiction=jurisdiction)
            family_path = (
                target_dir / _FAMILY_ARTIFACT_DIRNAME / jurisdiction / year
                / _family_db_name(candidate.family_id)
            )
            segment_specs = tuple(
                (
                    canonical_artifacts[(candidate.language, work_id)],
                    artifacts[(candidate.language, work_id)],
                )
                for work_id in candidate.work_ids
            )
            if family_path.exists() and skip_existing:
                family_entry = _entry_from_family_db(
                    family_path,
                    manifest_path=manifest_path,
                    title_resolver=_adapter_for(jurisdiction).title_resolver,
                )
            else:
                family_path.parent.mkdir(parents=True, exist_ok=True)
                subset_path: Path | None = None
                edge_input = successor_edges
                if len(candidate.edge_rows) != all_edge_row_count:
                    handle = tempfile.NamedTemporaryFile(
                        mode="w",
                        encoding="utf-8",
                        prefix=".family-edges-",
                        suffix=".jsonl",
                        dir=family_path.parent,
                        delete=False,
                    )
                    subset_path = Path(handle.name)
                    try:
                        for row in candidate.edge_rows:
                            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
                    finally:
                        handle.close()
                    edge_input = subset_path
                try:
                    export_statute_family_db(
                        family_id=candidate.family_id,
                        segment_specs=segment_specs,
                        edge_path=edge_input,
                        out_path=family_path,
                    )
                finally:
                    if subset_path is not None:
                        subset_path.unlink(missing_ok=True)
                family_entry = _entry_from_family_db(
                    family_path,
                    manifest_path=manifest_path,
                    title_resolver=_adapter_for(jurisdiction).title_resolver,
                )
            if family_entry.get("jurisdiction") != jurisdiction:
                raise ValueError(
                    f"{family_path} jurisdiction {family_entry.get('jurisdiction')!r} "
                    f"does not match requested {jurisdiction!r}"
                )
            if family_entry.get("family_artifact_key") != candidate.family_id:
                raise ValueError(
                    f"{family_path} family id {family_entry.get('family_artifact_key')!r} "
                    f"does not match requested {candidate.family_id!r}"
                )
            if family_entry.get("lang") != candidate.language:
                raise ValueError(
                    f"{family_path} language {family_entry.get('lang')!r} "
                    f"does not match requested {candidate.language!r}"
                )
            actual_segments = {
                str(segment.get("work_id"))
                for segment in cast(list[dict[str, object]], family_entry.get("segments", []))
            }
            expected_segments = {
                canonical_artifacts[(candidate.language, work_id)]
                for work_id in candidate.work_ids
            }
            if actual_segments != expected_segments:
                raise ValueError(
                    f"{family_path} segments {sorted(actual_segments)!r} do not match "
                    f"the explicit edge component {sorted(expected_segments)!r}"
                )
            family_entries.append(family_entry)
            for work_id in expected_segments:
                bundled.add((work_id, candidate.language))
        except Exception as exc:  # noqa: BLE001 - family build is an accounting boundary
            failures.append(ViewerExportFailure(
                candidate.family_id,
                candidate.language,
                type(exc).__name__,
                str(exc),
            ))
    return bundled, tuple(failures), residuals


def _export_job_worker(job: ViewerExportJob) -> ViewerExportOutcome:
    """Run one export in a fresh, pickle-safe worker context.

    The worker constructs the jurisdiction adapter locally.  Passing live
    replay runners/profile closures through a process pool would either fail
    to pickle or retain a whole corpus cache in the parent process.
    """

    temporary_path: Path | None = None
    try:
        # Publish a complete SQLite artifact atomically.  The transition-graph
        # exporter creates/truncates its output before replay; pointing it at
        # the manifest path directly would leave a zero-byte or partial DB
        # behind when a worker is killed or its source lane raises.  Keep the
        # prior replay-derived artifact intact until the new one has returned
        # stats, then replace it in one filesystem operation.
        job.db_path.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary_name = tempfile.mkstemp(
            prefix=f".{job.db_path.name}.",
            suffix=".tmp",
            dir=job.db_path.parent,
        )
        os.close(fd)
        temporary_path = Path(temporary_name)
        temporary_path.unlink()
        adapter, profile = _profile_for_jurisdiction(job.jurisdiction, job.language)
        runner = _runner_for_jurisdiction(job.jurisdiction, job.language, adapter)
        with transition_graph_task_scope(adapter):
            stats = export_transition_graph(
                job.work_id,
                temporary_path,
                granularity=job.granularity,
                quiet=True,
                profile=profile,
                replay_runner=runner,
                tree_materializer=adapter.tree_materializer,
            )
            title_metadata = (
                adapter.title_resolver(job.work_id, job.language)
                if adapter.title_resolver is not None
                else None
            )
            os.replace(temporary_path, job.db_path)
            temporary_path = None
            return ViewerExportOutcome(
                job=job,
                entry=_entry_from_stats(
                    stats,
                    work_id=job.work_id,
                    language=job.language,
                    db_path=job.db_path,
                    manifest_path=job.manifest_path,
                    jurisdiction=job.jurisdiction,
                    default_language=adapter.profile.lang,
                    title_metadata=title_metadata,
                ),
            )
    except Exception as exc:  # noqa: BLE001 - every job receives a ledger row
        return ViewerExportOutcome(
            job=job,
            failure=ViewerExportFailure(
                job.work_id,
                job.language,
                type(exc).__name__,
                str(exc),
            ),
        )
    finally:
        # ``finally`` also covers worker interruption (KeyboardInterrupt or a
        # cancellation propagated by the process supervisor), so aborted
        # exports cannot accumulate misleading temporary database files.
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def _available_memory_mib() -> int | None:
    """Best-effort memory probe, preferring a container's cgroup limit."""

    cgroup_paths = (
        (Path("/sys/fs/cgroup/memory.max"), Path("/sys/fs/cgroup/memory.current")),
        (
            Path("/sys/fs/cgroup/memory/memory.limit_in_bytes"),
            Path("/sys/fs/cgroup/memory/memory.usage_in_bytes"),
        ),
    )
    for limit_path, current_path in cgroup_paths:
        try:
            raw_limit = limit_path.read_text(encoding="utf-8").strip()
            if raw_limit == "max":
                continue
            limit = int(raw_limit)
            if limit <= 0 or limit >= 1 << 60:
                continue
            raw_current = current_path.read_text(encoding="utf-8").strip()
            current = max(0, int(raw_current))
            return max(0, limit - current) // (1024 * 1024)
        except (OSError, ValueError):
            continue

    try:
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            if line.startswith("MemAvailable:"):
                value = line.split()[1]
                return int(value) // 1024
    except (OSError, ValueError, IndexError):
        return None
    return None


def _effective_worker_count(
    requested: int,
    *,
    memory_budget_mib: int,
    worker_memory_mib: int,
) -> int:
    if requested < 1 or requested > _MAX_WORKERS:
        raise ValueError(f"workers must be between 1 and {_MAX_WORKERS}")
    if memory_budget_mib < 512:
        raise ValueError("memory_budget_mib must be at least 512")
    if worker_memory_mib < 256:
        raise ValueError("worker_memory_mib must be at least 256")
    budget_workers = max(1, memory_budget_mib // worker_memory_mib)
    available = _available_memory_mib()
    if available is not None:
        # Reserve half of currently available memory for the parent, SQLite,
        # filesystem cache, and unrelated work.  This is intentionally a
        # conservative admission bound, not a claim that Python RSS is exact.
        budget_workers = min(budget_workers, max(1, available // (2 * worker_memory_mib)))
    return max(1, min(requested, budget_workers, _MAX_WORKERS))


def _parallel_export_outcomes(
    jobs: Sequence[ViewerExportJob],
    *,
    workers: int,
    max_tasks_per_worker: int,
) -> tuple[ViewerExportOutcome, ...]:
    """Run jobs with bounded submission and worker recycling.

    At most ``2 * workers`` futures are resident.  ``max_tasks_per_worker``
    defaults to one so jurisdiction/corpus caches are released by process exit
    instead of accumulating across a full corpus run.
    """

    if max_tasks_per_worker < 1:
        raise ValueError("max_tasks_per_worker must be at least 1")
    if workers <= 1 or len(jobs) <= 1:
        return tuple(_export_job_worker(job) for job in jobs)
    jobs_tuple = tuple(jobs)
    context = multiprocessing.get_context("spawn")
    outcomes: list[ViewerExportOutcome] = []
    job_iter = iter(jobs_tuple)
    pending: dict[Future[ViewerExportOutcome], ViewerExportJob] = {}
    scheduler_error: Exception | None = None

    def failed(job: ViewerExportJob, exc: Exception) -> ViewerExportOutcome:
        return ViewerExportOutcome(
            job=job,
            failure=ViewerExportFailure(
                job.work_id,
                job.language,
                type(exc).__name__,
                str(exc),
            ),
        )

    def _record_scheduler_failure(job: ViewerExportJob, exc: Exception) -> None:
        """Retain a scheduler/worker failure as the job's typed outcome."""
        outcomes.append(failed(job, exc))

    def _record_scheduler_error(exc: Exception) -> Exception:
        """Return the scheduler teardown failure for unscheduled-job ownership."""
        return exc

    def submit(pool: ProcessPoolExecutor, job: ViewerExportJob) -> None:
        try:
            pending[pool.submit(_export_job_worker, job)] = job
        except Exception as exc:  # noqa: BLE001 - preserve submission failures
            _record_scheduler_failure(job, exc)

    try:
        with ProcessPoolExecutor(
            max_workers=workers,
            mp_context=context,
            max_tasks_per_child=max_tasks_per_worker,
        ) as pool:
            for _ in range(min(len(jobs_tuple), workers * 2)):
                job = next(job_iter, None)
                if job is None:
                    break
                submit(pool, job)
            while pending:
                done, _ = wait(tuple(pending), return_when=FIRST_COMPLETED)
                for future in done:
                    job = pending.pop(future)
                    try:
                        outcomes.append(future.result())
                    except Exception as exc:  # noqa: BLE001 - preserve worker failure
                        _record_scheduler_failure(job, exc)
                    next_job = next(job_iter, None)
                    if next_job is not None:
                        submit(pool, next_job)
    except Exception as exc:  # noqa: BLE001 - keep every unscheduled job visible
        scheduler_error = _record_scheduler_error(exc)
    if scheduler_error is None:
        scheduler_error = RuntimeError(
            "viewer export scheduler stopped before dispatching all jobs"
        )
    recorded = {outcome.job for outcome in outcomes}
    for job in jobs_tuple:
        if job not in recorded:
            outcomes.append(failed(job, scheduler_error))
    return tuple(outcomes)


@dataclasses.dataclass(frozen=True, slots=True)
class ViewerParallelFinding:
    """One projection-only invariant warning for a bilingual expression row."""

    date: str
    address: str
    disagreement: ParallelTextDisagreement

    @property
    def finding_id(self) -> str:
        key = "\x00".join((
            self.date,
            self.address,
            self.disagreement.kind,
            self.disagreement.canonical,
            self.disagreement.present_in,
            self.disagreement.absent_from,
        ))
        return "parallel-invariant-v1:" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:32]

    def sql_values(self) -> tuple[str, str, str, str, str, str, str, str, str, str]:
        return (
            self.finding_id,
            self.date,
            self.address,
            self.disagreement.kind,
            "warning",
            "parallel.invariant.v1",
            self.disagreement.canonical,
            self.disagreement.present_in,
            self.disagreement.absent_from,
            json.dumps(self.disagreement.surfaces, ensure_ascii=False),
        )


def _sqlite_header(path: Path) -> bool:
    try:
        with path.open("rb") as handle:
            return handle.read(16) == b"SQLite format 3\x00"
    except OSError:
        return False


def _json_meta_values(conn: sqlite3.Connection, path: Path) -> dict[str, object]:
    rows = conn.execute("SELECT key, value FROM meta").fetchall()
    values: dict[str, object] = {}
    for key, raw_value in rows:
        if not isinstance(key, str) or not isinstance(raw_value, str):
            raise ValueError(f"{path} meta contains a non-text key/value")
        try:
            values[key] = json.loads(raw_value)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path} meta.{key} is not valid JSON") from exc
    return values


def _transition_dates(conn: sqlite3.Connection, path: Path) -> tuple[str, ...]:
    values = _json_meta_values(conn, path)
    if values.get("schema_version") not in SUPPORTED_TRANSITION_GRAPH_SCHEMAS:
        raise ValueError(
            f"{path} meta.schema_version must be one of "
            f"{sorted(SUPPORTED_TRANSITION_GRAPH_SCHEMAS)!r}"
        )
    raw_dates = values.get("change_dates")
    if not isinstance(raw_dates, list) or not all(isinstance(date, str) for date in raw_dates):
        raise ValueError(f"{path} meta.change_dates must be a JSON date array")
    for table in ("active_at", "content_blobs"):
        if conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
        ).fetchone() is None:
            raise ValueError(f"{path} is missing required table {table!r}")
    return tuple(sorted(set(raw_dates)))


def _node_projection_text(value: object) -> str:
    """Render the stored subtree into the same plain-text witness surface."""

    if not isinstance(value, dict):
        raise ValueError("content blob JSON must be an object")
    node = cast(dict[str, object], value)
    parts: list[str] = []
    text = node.get("text")
    if isinstance(text, str) and text.strip():
        parts.append(text.strip())
    children = node.get("children", [])
    if not isinstance(children, list):
        raise ValueError("content blob children must be an array")
    for child in children:
        child_text = _node_projection_text(child)
        if child_text:
            parts.append(child_text)
    return " ".join(parts)


def _texts_from_rows(
    rows: Sequence[tuple[object, object]],
    path: Path,
    date: str,
) -> dict[str, str]:
    texts: dict[str, str] = {}
    for address, raw_blob in rows:
        if not isinstance(address, str) or not address.strip():
            raise ValueError(f"{path} has an empty active_at address on {date}")
        if isinstance(raw_blob, memoryview):
            raw_blob = raw_blob.tobytes()
        if not isinstance(raw_blob, (bytes, bytearray, str)):
            raise ValueError(f"{path} has a non-text content blob on {date}/{address}")
        try:
            node = json.loads(raw_blob)
        except (TypeError, json.JSONDecodeError) as exc:
            raise ValueError(f"{path} content blob is not valid JSON on {date}/{address}") from exc
        texts[address] = _node_projection_text(node)
    return texts


def _expression_texts_at(
    conn: sqlite3.Connection,
    path: Path,
    date: str,
) -> dict[str, str]:
    rows = conn.execute(
        "SELECT active.address, blobs.content_json "
        "FROM active_at AS active "
        "JOIN content_blobs AS blobs ON blobs.content_hash = active.content_hash "
        "WHERE active.date=? ORDER BY active.address",
        (date,),
    ).fetchall()
    return _texts_from_rows(rows, path, date)


def _family_segment_dates(
    conn: sqlite3.Connection,
    path: Path,
    segment_id: str,
) -> tuple[str, ...]:
    row = conn.execute(
        "SELECT change_dates FROM family_segments WHERE segment_id=?", (segment_id,)
    ).fetchone()
    if row is None or not isinstance(row[0], str):
        raise ValueError(f"{path} family segment {segment_id!r} has no change_dates")
    try:
        dates = json.loads(row[0])
    except json.JSONDecodeError as exc:
        raise ValueError(f"{path} family segment {segment_id!r} change_dates is invalid") from exc
    if not isinstance(dates, list) or not all(isinstance(date, str) for date in dates):
        raise ValueError(f"{path} family segment {segment_id!r} change_dates is invalid")
    return tuple(sorted(set(dates)))


def _family_segment_texts_at(
    conn: sqlite3.Connection,
    path: Path,
    segment_id: str,
    date: str,
) -> dict[str, str]:
    rows = conn.execute(
        "SELECT active.address, blobs.content_json "
        "FROM segment_active_at AS active "
        "JOIN segment_content_blobs AS blobs "
        "ON blobs.segment_id=active.segment_id AND blobs.content_hash=active.content_hash "
        "WHERE active.segment_id=? AND active.date=? ORDER BY active.address",
        (segment_id, date),
    ).fetchall()
    return _texts_from_rows(rows, path, date)


def _parallel_findings_for_pair(
    left_db: Path,
    right_db: Path,
    *,
    left_language: str,
    right_language: str,
) -> tuple[ViewerParallelFinding, ...]:
    """Compute deterministic, same-date/same-address invariant observations."""

    if not _sqlite_header(left_db) or not _sqlite_header(right_db):
        # A monkeypatched/unit-test exporter may return a stats-shaped entry
        # without a real SQLite artifact.  There is no projection surface to
        # inspect in that case; the replay-derived export itself remains untouched.
        return ()
    with sqlite3.connect(left_db) as left_conn, sqlite3.connect(right_db) as right_conn:
        left_dates = _transition_dates(left_conn, left_db)
        right_dates = _transition_dates(right_conn, right_db)
        findings: list[ViewerParallelFinding] = []
        for date in sorted(set(left_dates).intersection(right_dates)):
            left_texts = _expression_texts_at(left_conn, left_db, date)
            right_texts = _expression_texts_at(right_conn, right_db, date)
            for address in sorted(set(left_texts).intersection(right_texts)):
                disagreements = cross_check_parallel_text(
                    left_texts[address],
                    right_texts[address],
                    spec=FINLEX_VIEWER_INVARIANT_SPEC,
                    left_label=left_language,
                    right_label=right_language,
                )
                findings.extend(
                    ViewerParallelFinding(date=date, address=address, disagreement=item)
                    for item in disagreements
                )
        return tuple(sorted(findings, key=lambda item: item.finding_id))


def _parallel_findings_for_family_pair(
    family_db: Path,
    segment_id: str,
    right_db: Path,
    *,
    left_language: str,
    right_language: str,
) -> tuple[ViewerParallelFinding, ...]:
    """Compare a namespaced family segment with a standalone expression DB."""

    if not _sqlite_header(family_db) or not _sqlite_header(right_db):
        return ()
    with sqlite3.connect(family_db) as family_conn, sqlite3.connect(right_db) as right_conn:
        left_dates = _family_segment_dates(family_conn, family_db, segment_id)
        right_dates = _transition_dates(right_conn, right_db)
        findings: list[ViewerParallelFinding] = []
        for date in sorted(set(left_dates).intersection(right_dates)):
            left_texts = _family_segment_texts_at(family_conn, family_db, segment_id, date)
            right_texts = _expression_texts_at(right_conn, right_db, date)
            for address in sorted(set(left_texts).intersection(right_texts)):
                disagreements = cross_check_parallel_text(
                    left_texts[address],
                    right_texts[address],
                    spec=FINLEX_VIEWER_INVARIANT_SPEC,
                    left_label=left_language,
                    right_label=right_language,
                )
                findings.extend(
                    ViewerParallelFinding(date=date, address=address, disagreement=item)
                    for item in disagreements
                )
        return tuple(sorted(findings, key=lambda item: item.finding_id))


def _write_parallel_findings(
    db_path: Path,
    findings: Sequence[ViewerParallelFinding],
    *,
    segment_id: str | None = None,
) -> None:
    """Replace this projection's owned rows idempotently; legal tables stay read-only."""

    with sqlite3.connect(db_path) as conn:
        if segment_id is None:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS parallel_findings ("
                "finding_id TEXT PRIMARY KEY, date TEXT NOT NULL, address TEXT NOT NULL, "
                "kind TEXT NOT NULL, severity TEXT NOT NULL, rule_id TEXT NOT NULL, "
                "canonical TEXT NOT NULL, present_in TEXT NOT NULL, absent_from TEXT NOT NULL, "
                "surfaces_json TEXT NOT NULL)"
            )
            conn.execute("DELETE FROM parallel_findings WHERE rule_id=?", ("parallel.invariant.v1",))
            conn.executemany(
                "INSERT INTO parallel_findings "
                "(finding_id,date,address,kind,severity,rule_id,canonical,present_in,absent_from,surfaces_json) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                [finding.sql_values() for finding in findings],
            )
            return
        conn.execute(
            "CREATE TABLE IF NOT EXISTS parallel_findings ("
            "segment_id TEXT NOT NULL, finding_id TEXT NOT NULL, date TEXT NOT NULL, "
            "address TEXT NOT NULL, kind TEXT NOT NULL, severity TEXT NOT NULL, "
            "rule_id TEXT NOT NULL, canonical TEXT NOT NULL, present_in TEXT NOT NULL, "
            "absent_from TEXT NOT NULL, surfaces_json TEXT NOT NULL, "
            "PRIMARY KEY (segment_id, finding_id))"
        )
        conn.execute(
            "DELETE FROM parallel_findings WHERE segment_id=? AND rule_id=?",
            (segment_id, "parallel.invariant.v1"),
        )
        conn.executemany(
            "INSERT INTO parallel_findings "
            "(segment_id,finding_id,date,address,kind,severity,rule_id,canonical,present_in,absent_from,surfaces_json) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            [(segment_id, *finding.sql_values()) for finding in findings],
        )


def _entry_db_path(entry: dict[str, object], manifest_path: Path) -> Path | None:
    raw_db = entry.get("db")
    if not isinstance(raw_db, str) or not raw_db.strip():
        return None
    path = Path(raw_db)
    return path if path.is_absolute() else manifest_path.parent / path


@dataclasses.dataclass(frozen=True, slots=True)
class _ViewerClockRecord:
    """One expression's work-level effective-date clock.

    FI/SV are separate source expressions, but an act identifier denotes one
    legal work.  The corpus manifest therefore admits only one effective-date
    sequence per ``(jurisdiction, work_id)``.  Publication/acquisition dates
    are deliberately not part of this carrier.
    """

    jurisdiction: str
    work_id: str
    language: str
    dates: tuple[str, ...]
    owner_path: Path
    family: bool
    projected_gap_dates: tuple[str, ...] = ()


def _transition_meta_dates(conn: sqlite3.Connection, path: Path) -> tuple[str, ...]:
    """Read only validated transition metadata needed for clock pairing."""

    values = _json_meta_values(conn, path)
    if values.get("schema_version") not in SUPPORTED_TRANSITION_GRAPH_SCHEMAS:
        raise ValueError(
            f"{path} meta.schema_version must be one of "
            f"{sorted(SUPPORTED_TRANSITION_GRAPH_SCHEMAS)!r}"
        )
    raw_dates = values.get("change_dates")
    if not isinstance(raw_dates, list) or not all(isinstance(date, str) for date in raw_dates):
        raise ValueError(f"{path} meta.change_dates must be a JSON date array")
    return tuple(sorted(set(raw_dates)))


def _transition_meta_projected_gap_dates(
    conn: sqlite3.Connection,
    path: Path,
) -> tuple[str, ...]:
    """Read persisted shared-clock gap observations without treating them as checkpoints."""

    values = _json_meta_values(conn, path)
    raw_gaps = values.get("source_gaps")
    if raw_gaps is None:
        return ()
    if not isinstance(raw_gaps, list):
        raise ValueError(f"{path} meta.source_gaps must be a JSON array")
    dates: set[str] = set()
    for index, row in enumerate(raw_gaps):
        if not isinstance(row, dict):
            raise ValueError(f"{path} meta.source_gaps[{index}] must be an object")
        typed_row = cast(dict[str, object], row)
        if typed_row.get("code") != "viewer.expression_work_clock_checkpoint_gap.v1":
            continue
        date = typed_row.get("effective_date")
        if isinstance(date, str) and date:
            dates.add(date)
    return tuple(sorted(dates))


def _family_entry_db_path(entry: dict[str, object], manifest_path: Path) -> Path | None:
    raw_db = entry.get("family_db")
    if not isinstance(raw_db, str) or not raw_db.strip():
        return None
    path = Path(raw_db)
    return path if path.is_absolute() else manifest_path.parent / path


def _project_shared_work_clock(
    members: Sequence[_ViewerClockRecord],
    *,
    work_id: str,
) -> None:
    """Project one assumed work clock onto ordinary language artifacts.

    A language replay can lack a checkpoint when its amendment XML is absent,
    but the Act's commencement/effective date still belongs on the shared
    work axis.  Add the missing date to that expression's metadata without
    inventing a checkpoint/hash; the viewer folds the local state and marks
    the date unavailable.  Family containers keep their independently
    published axis here and retain the assumption as manifest evidence.
    """
    union_dates = sorted({date for member in members for date in member.dates})
    if not union_dates:
        return
    for member in members:
        if member.family or tuple(union_dates) == member.dates:
            continue
        missing_dates = [date for date in union_dates if date not in member.dates]
        if not missing_dates:
            continue
        try:
            with sqlite3.connect(member.owner_path) as conn:
                values = _json_meta_values(conn, member.owner_path)
                raw_gaps = values.get("source_gaps")
                if raw_gaps is None:
                    gaps: list[dict[str, object]] = []
                elif not isinstance(raw_gaps, list):
                    raise ValueError("meta.source_gaps must be a JSON array")
                else:
                    gaps = []
                    for index, row in enumerate(raw_gaps):
                        if not isinstance(row, dict):
                            raise ValueError(
                                f"meta.source_gaps[{index}] must be an object"
                            )
                        gaps.append(cast(dict[str, object], row))
                existing = {
                    (str(row.get("effective_date") or ""), str(row.get("code") or ""))
                    for row in gaps
                }
                for date in missing_dates:
                    key = (date, "viewer.expression_work_clock_checkpoint_gap.v1")
                    if key in existing:
                        continue
                    gaps.append({
                        "source_id": "",
                        "language": member.language,
                        "effective_date": date,
                        "code": key[1],
                        "message": (
                            f"{member.language} has no validated amendment checkpoint "
                            f"for the shared {work_id} work date {date}; no other "
                            "language was substituted."
                        ),
                    })
                conn.execute(
                    "UPDATE meta SET value=? WHERE key='change_dates'",
                    (json.dumps(union_dates, ensure_ascii=False),),
                )
                if conn.execute(
                    "SELECT 1 FROM meta WHERE key='source_gaps'"
                ).fetchone() is None:
                    conn.execute(
                        "INSERT INTO meta(key,value) VALUES('source_gaps',?)",
                        (json.dumps(gaps, ensure_ascii=False),),
                    )
                else:
                    conn.execute(
                        "UPDATE meta SET value=? WHERE key='source_gaps'",
                        (json.dumps(gaps, ensure_ascii=False),),
                    )
                conn.commit()
        except (OSError, sqlite3.Error, ValueError) as exc:
            raise ValueError(
                f"{member.owner_path} could not project the shared work clock "
                f"for {work_id}: {exc}"
            ) from exc


def _collect_viewer_clock_records(
    entries: Sequence[dict[str, object]],
    family_entries: Sequence[dict[str, object]],
    *,
    manifest_path: Path,
) -> tuple[
    tuple[_ViewerClockRecord, ...],
    tuple[ViewerExportFailure, ...],
    tuple[ViewerExportFailure, ...],
]:
    records: list[_ViewerClockRecord] = []
    ordinary_failures: list[ViewerExportFailure] = []
    family_failures: list[ViewerExportFailure] = []
    for entry in entries:
        work_id = entry.get("work_id")
        language = entry.get("lang")
        path = _entry_db_path(entry, manifest_path)
        if (
            not isinstance(work_id, str) or not work_id.strip()
            or not isinstance(language, str) or not language.strip()
            or path is None or not _sqlite_header(path)
        ):
            continue
        try:
            with sqlite3.connect(path) as conn:
                dates = _transition_meta_dates(conn, path)
                projected_gap_dates = _transition_meta_projected_gap_dates(conn, path)
        except (OSError, sqlite3.Error, ValueError) as exc:
            ordinary_failures.append(ViewerExportFailure(
                work_id,
                language,
                "parallel_effective_clock_unreadable",
                str(exc),
            ))
            continue
        jurisdiction = entry.get("jurisdiction")
        if not isinstance(jurisdiction, str) or not jurisdiction.strip():
            continue
        records.append(_ViewerClockRecord(
            jurisdiction, work_id, language, dates, path, False, projected_gap_dates,
        ))

    for entry in family_entries:
        language = entry.get("lang")
        path = _family_entry_db_path(entry, manifest_path)
        if (
            not isinstance(language, str) or not language.strip()
            or path is None or not _sqlite_header(path)
        ):
            continue
        raw_segments = entry.get("segments")
        if not isinstance(raw_segments, list):
            continue
        try:
            with sqlite3.connect(path) as conn:
                for raw_segment in raw_segments:
                    if not isinstance(raw_segment, dict):
                        continue
                    segment = cast(dict[str, object], raw_segment)
                    work_id = segment.get("work_id")
                    segment_id = segment.get("segment_id")
                    if (
                        not isinstance(work_id, str) or not work_id.strip()
                        or not isinstance(segment_id, str) or not segment_id.strip()
                    ):
                        continue
                    dates = _family_segment_dates(conn, path, segment_id)
                    jurisdiction = entry.get("jurisdiction")
                    if not isinstance(jurisdiction, str) or not jurisdiction.strip():
                        continue
                    records.append(_ViewerClockRecord(
                        jurisdiction, work_id, language, dates, path, True,
                    ))
        except (OSError, sqlite3.Error, ValueError) as exc:
            family_id = str(entry.get("family_artifact_key") or entry.get("statute_id") or path.name)
            family_failures.append(ViewerExportFailure(
                family_id,
                language,
                "parallel_effective_clock_unreadable",
                str(exc),
            ))
    return tuple(records), tuple(ordinary_failures), tuple(family_failures)


def _validate_viewer_effective_clocks(
    entries: Sequence[dict[str, object]],
    family_entries: Sequence[dict[str, object]],
    *,
    manifest_path: Path,
) -> tuple[
    tuple[ViewerExportFailure, ...],
    tuple[ViewerExportFailure, ...],
    tuple[dict[str, object], ...],
]:
    """Record the v1 work-clock assumption without blocking source gaps.

    The legal work id owns one commencement/effective-date clock.  Independent
    language replays can omit a date when that language's amendment XML is
    absent, so a sequence mismatch is an explicit projection observation, not
    a reason to discard both otherwise usable artifacts.  The viewer pairs at
    the selected work date and marks an absent language checkpoint unavailable;
    this keeps the gap visible without substituting another language.
    """

    records, ordinary_read_failures, family_read_failures = _collect_viewer_clock_records(
        entries, family_entries, manifest_path=manifest_path,
    )
    ordinary_failures = list(ordinary_read_failures)
    family_failures = list(family_read_failures)
    assumptions: list[dict[str, object]] = []
    by_work: dict[tuple[str, str], list[_ViewerClockRecord]] = {}
    for record in records:
        by_work.setdefault((record.jurisdiction, record.work_id), []).append(record)
    for (_jurisdiction, work_id), members in sorted(by_work.items()):
        distinct = {member.dates for member in members}
        has_projected_gap = any(member.projected_gap_dates for member in members)
        if len(distinct) <= 1 and not has_projected_gap:
            continue
        assumptions.append({
            "rule_id": "viewer.expression_work_clock_assumption.v1",
            "jurisdiction": _jurisdiction,
            "work_id": work_id,
            "status": "assumed_shared_work_clock",
            "basis": (
                "language-specific source gaps can omit a checkpoint; the act's "
                "commencement/effective dates remain one work-level axis; the "
                "projection is retained as evidence on subsequent runs"
            ),
            "dates_by_language": {
                member.language: list(member.dates)
                for member in sorted(members, key=lambda item: item.language)
            },
            "projected_gap_dates_by_language": {
                member.language: list(member.projected_gap_dates)
                for member in sorted(members, key=lambda item: item.language)
                if member.projected_gap_dates
            },
        })
        if len(distinct) > 1:
            _project_shared_work_clock(members, work_id=work_id)
    return tuple(ordinary_failures), tuple(family_failures), tuple(assumptions)


def _attach_parallel_findings(
    entries: Sequence[dict[str, object]],
    *,
    manifest_path: Path,
    default_language: str,
) -> int:
    """Attach bilingual invariant rows to paired ordinary transition DBs.

    This is deliberately a post-export projection.  Python owns token
    extraction and comparison; the browser only displays the persisted warning
    rows and never reinterprets prose.  The return value is the number of rows
    written across all language pairs (not a legal-state count).
    """

    groups: dict[tuple[str, str], list[dict[str, object]]] = {}
    for entry in entries:
        jurisdiction = entry.get("jurisdiction")
        work_id = entry.get("work_id")
        language = entry.get("lang")
        if (
            not isinstance(jurisdiction, str) or not jurisdiction.strip()
            or not isinstance(work_id, str) or not work_id.strip()
            or not isinstance(language, str) or not language.strip()
        ):
            continue
        bucket = groups.setdefault((jurisdiction, work_id), [])
        bucket.append(entry)

    written = 0
    for members in groups.values():
        members_by_language = {
            str(member["lang"]): member for member in members
            if isinstance(member.get("lang"), str)
        }
        if len(members_by_language) < 2:
            continue
        left_language = default_language if default_language in members_by_language else sorted(members_by_language)[0]
        left_entry = members_by_language[left_language]
        left_db = _entry_db_path(left_entry, manifest_path)
        if left_db is None:
            continue
        for right_language in sorted(language for language in members_by_language if language != left_language):
            right_entry = members_by_language[right_language]
            right_db = _entry_db_path(right_entry, manifest_path)
            if right_db is None:
                continue
            if not _sqlite_header(left_db) or not _sqlite_header(right_db):
                # Keep synthetic/stats-only test doubles and any explicitly
                # non-SQLite projection entry out of this optional lane.
                continue
            findings = _parallel_findings_for_pair(
                left_db,
                right_db,
                left_language=left_language,
                right_language=right_language,
            )
            _write_parallel_findings(left_db, findings)
            _write_parallel_findings(right_db, findings)
            left_entry["artifact_size_bytes"] = left_db.stat().st_size
            left_entry["artifact_sha256"] = _sha256(left_db)
            right_entry["artifact_size_bytes"] = right_db.stat().st_size
            right_entry["artifact_sha256"] = _sha256(right_db)
            written += len(findings) * 2
    return written


def _attach_parallel_findings_to_families(
    family_entries: Sequence[dict[str, object]],
    expression_entries: Sequence[dict[str, object]],
    *,
    manifest_path: Path,
) -> int:
    """Attach the same projection-only invariant rows to family segments.

    A family container owns the FI segment namespaces while its counterpart
    expression may remain a standalone SV transition graph.  The legal state
    is never merged: only the typed, same-date warning projection is copied to
    the family segment and the standalone counterpart.
    """

    written = 0
    for family_entry in family_entries:
        # Legacy family artifacts are a read-only compatibility lane.  Their
        # common tables remain consumable, but this post-export projection owns
        # only the v2 family schema; never add a side table to a tracked v1
        # artifact while composing a viewer manifest.
        if family_entry.get("schema") != FAMILY_GRAPH_SCHEMA_VERSION:
            continue
        family_language = family_entry.get("lang")
        family_db = _family_entry_db_path(family_entry, manifest_path)
        raw_segments = family_entry.get("segments")
        if (
            not isinstance(family_language, str) or not family_language.strip()
            or family_db is None or not _sqlite_header(family_db)
            or not isinstance(raw_segments, list)
        ):
            continue
        for raw_segment in raw_segments:
            if not isinstance(raw_segment, dict):
                continue
            segment = cast(dict[str, object], raw_segment)
            work_id = segment.get("work_id")
            segment_id = segment.get("segment_id")
            if (
                not isinstance(work_id, str) or not work_id.strip()
                or not isinstance(segment_id, str) or not segment_id.strip()
            ):
                continue
            counterpart = next(
                (
                    entry for entry in expression_entries
                    if entry.get("work_id") == work_id
                    and entry.get("lang") != family_language
                ),
                None,
            )
            if counterpart is None:
                continue
            right_db = _entry_db_path(counterpart, manifest_path)
            right_language = counterpart.get("lang")
            if (
                right_db is None or not _sqlite_header(right_db)
                or not isinstance(right_language, str) or not right_language.strip()
            ):
                continue
            findings = _parallel_findings_for_family_pair(
                family_db,
                segment_id,
                right_db,
                left_language=family_language,
                right_language=right_language,
            )
            _write_parallel_findings(family_db, findings, segment_id=segment_id)
            _write_parallel_findings(right_db, findings)
            family_entry["artifact_size_bytes"] = family_db.stat().st_size
            family_entry["artifact_sha256"] = _sha256(family_db)
            counterpart["artifact_size_bytes"] = right_db.stat().st_size
            counterpart["artifact_sha256"] = _sha256(right_db)
            written += len(findings) * 2
    return written


def _refresh_manifest_artifact_metadata(
    entries: Sequence[dict[str, object]],
    family_entries: Sequence[dict[str, object]],
    *,
    manifest_path: Path,
) -> None:
    """Refresh byte provenance after projection tables or metadata changed.

    The bilingual findings and shared-work-clock projection are deliberately
    post-export writes.  Hashing only in the worker would therefore leave a
    ``--skip-existing`` manifest pointing at stale bytes.  Recompute every
    local SQLite descriptor immediately before composing the JSON projection;
    API-backed/virtual entries without a local path are left untouched.
    """

    for entry in [*entries, *family_entries]:
        path = (
            _family_entry_db_path(entry, manifest_path)
            if entry.get("schema") in SUPPORTED_FAMILY_GRAPH_SCHEMAS
            else _entry_db_path(entry, manifest_path)
        )
        if path is None:
            continue
        try:
            entry["artifact_size_bytes"] = path.stat().st_size
            entry["artifact_sha256"] = _sha256(path)
        except OSError as exc:
            raise ValueError(
                f"cannot refresh viewer artifact provenance for {path}: {exc}"
            ) from exc


def _append_manifest_expression(parent: dict[str, object], variant: dict[str, object]) -> None:
    """Attach one independently exported expression to its canonical row.

    The nested row retains the complete artifact descriptor, including its
    language-qualified selector id.  Grouping is a manifest projection only:
    no database bytes or legal identity are merged.
    """

    variant_id = str(variant.get("statute_id") or "").strip()
    if not variant_id:
        raise ValueError("manifest expression is missing statute_id")
    raw = parent.get("expressions")
    if raw is None:
        expressions: list[dict[str, object]] = []
    elif isinstance(raw, list) and all(isinstance(item, dict) for item in raw):
        expressions = cast(list[dict[str, object]], raw)
    else:
        raise ValueError(f"manifest row {parent.get('statute_id')!r} has invalid expressions")
    for previous in expressions:
        if str(previous.get("statute_id") or "").strip() == variant_id:
            raise ValueError(f"manifest expression id collision: {variant_id!r}")
    expressions.append(dict(variant))
    expressions.sort(key=lambda item: (str(item.get("lang") or ""), str(item.get("statute_id") or "")))
    parent["expressions"] = expressions


def _family_segment_for_work(entry: dict[str, object], work_id: str) -> dict[str, object] | None:
    segments = entry.get("segments")
    if not isinstance(segments, list):
        return None
    for raw_segment in cast(list[object], segments):
        if not isinstance(raw_segment, dict):
            continue
        segment = cast(dict[str, object], raw_segment)
        if str(segment.get("work_id") or segment.get("statute_id") or "").strip() == work_id:
            return segment
    return None


def _compose_grouped_manifest(
    entries: Sequence[dict[str, object]],
    family_entries: Sequence[dict[str, object]],
    *,
    default_language: str,
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    """Group language variants under one canonical selector row.

    Physical artifacts remain separate.  The only mutation is to the JSON
    projection: a default-language row owns an ``expressions`` list containing
    the other language descriptors.  Family containers use the same shape on
    each segment so a standalone counterpart can still be opened without a
    second top-level selector.
    """

    remaining = list(entries)
    grouped_families: list[dict[str, object]] = []
    consumed_entry_ids: set[int] = set()

    # First pair family containers.  This is keyed by the explicit expression
    # group emitted by the exporter; family IDs themselves are language-scoped
    # projection identifiers and must not be used as identity crosswalks.
    family_groups: dict[tuple[str, str], list[dict[str, object]]] = {}
    for family in family_entries:
        key = (str(family.get("jurisdiction") or ""), str(family.get("expression_group") or ""))
        family_groups.setdefault(key, []).append(family)
    for members in family_groups.values():
        members.sort(key=lambda item: (
            0 if str(item.get("lang") or "") == default_language else 1,
            str(item.get("lang") or ""),
            str(item.get("statute_id") or ""),
        ))
        parent = dict(members[0])
        parent_segments = [dict(segment) for segment in cast(list[dict[str, object]], parent.get("segments", []))]
        parent["segments"] = parent_segments
        parent_lang = str(parent.get("lang") or "")
        if parent_lang != default_language:
            # A language-only corpus still gets one canonical work selector;
            # the language remains in ``lang``/aliases, not in a duplicate
            # top-level ``~sv`` id.  This also keeps family segment virtual
            # selectors canonical when no default-language container exists.
            parent["statute_id"] = str(parent.get("work_id") or parent.get("statute_id") or "")
            parent["segment_selector_suffix"] = ""
        parent_work_ids = {
            str(segment.get("work_id") or segment.get("statute_id") or "").strip()
            for segment in parent_segments
        }
        for child in members[1:]:
            child_lang = str(child.get("lang") or "")
            if child_lang == parent_lang:
                raise ValueError(
                    f"manifest family expression language collision: {parent.get('statute_id')!r}/{child_lang}"
                )
            for segment in parent_segments:
                work_id = str(segment.get("work_id") or segment.get("statute_id") or "").strip()
                child_segment = _family_segment_for_work(child, work_id)
                if child_segment is None:
                    raise ValueError(
                        f"manifest family expression missing segment {work_id!r} for {child_lang!r}"
                    )
                variant = dict(child)
                variant["statute_id"] = str(
                    child_segment.get("statute_id")
                    or f"{work_id}~{child_lang}"
                )
                variant["work_id"] = work_id
                variant["segment_id"] = child_segment.get("segment_id")
                variant["segment"] = dict(child_segment)
                # Family-level aliases are intentionally unqualified
                # reciprocal IDs for the parent container.  A nested language
                # expression must not reuse them: they collide with the
                # canonical segment in a global manifest identity index.
                variant["aliases"] = [
                    f"{work_id}@{child_lang}",
                    f"{work_id}:{child_lang}",
                ]
                _append_manifest_expression(segment, variant)

        # A counterpart may be a standalone DB rather than a family DB. Attach
        # it at the matching segment and remove it from the top-level list.
        for candidate in remaining:
            if id(candidate) in consumed_entry_ids:
                continue
            if str(candidate.get("jurisdiction") or "") != str(parent.get("jurisdiction") or ""):
                continue
            work_id = str(candidate.get("work_id") or "").strip()
            language = str(candidate.get("lang") or "")
            if work_id not in parent_work_ids or language == parent_lang:
                continue
            segment = _family_segment_for_work(parent, work_id)
            if segment is None:
                continue
            _append_manifest_expression(segment, candidate)
            consumed_entry_ids.add(id(candidate))
        grouped_families.append(parent)

    # Ordinary transition-graph entries are grouped by their explicit work
    # expression group.  Select the default language when present; otherwise
    # use a deterministic lexical fallback and preserve the absence of the
    # default expression in the nested list.
    ordinary: dict[tuple[str, str], list[dict[str, object]]] = {}
    for entry in remaining:
        if id(entry) in consumed_entry_ids:
            continue
        key = (
            str(entry.get("jurisdiction") or ""),
            str(entry.get("work_id") or entry.get("statute_id") or "").strip(),
        )
        ordinary.setdefault(key, []).append(entry)
    grouped_entries: list[dict[str, object]] = []
    for members in ordinary.values():
        members.sort(key=lambda item: (
            0 if str(item.get("lang") or "") == default_language else 1,
            str(item.get("lang") or ""),
            str(item.get("statute_id") or ""),
        ))
        parent = dict(members[0])
        if str(parent.get("lang") or "") != default_language:
            parent["statute_id"] = str(parent.get("work_id") or parent.get("statute_id") or "")
        for child in members[1:]:
            _append_manifest_expression(parent, child)
        grouped_entries.append(parent)

    grouped_entries.sort(key=lambda item: str(item.get("statute_id") or ""))
    grouped_families.sort(key=lambda item: str(item.get("statute_id") or ""))
    return grouped_entries, grouped_families


def export_viewer_corpus(
    *,
    out_dir: str | Path,
    manifest_path: str | Path,
    jurisdiction: str = "fi",
    languages: Sequence[str] | None = None,
    scope: str = "all",
    work_list: str | Path | None = None,
    limit: int | None = None,
    granularity: str = "subsection",
    dry_run: bool = False,
    skip_existing: bool = False,
    fail_on_error: bool = False,
    family_dbs: Sequence[str | Path] = (),
    workers: int = _DEFAULT_WORKERS,
    memory_budget_mib: int = _DEFAULT_MEMORY_BUDGET_MIB,
    worker_memory_mib: int = _DEFAULT_WORKER_MEMORY_MIB,
    max_tasks_per_worker: int = _DEFAULT_MAX_TASKS_PER_WORKER,
    discover_family_dbs: bool = True,
    successor_edges: str | Path | None = None,
    auto_family_bundles: bool = True,
) -> ViewerCorpusExportResult:
    jurisdiction = str(jurisdiction or "").strip().lower()
    adapter = _adapter_for(jurisdiction)
    default_language = adapter.profile.lang
    requested_languages = (default_language,) if languages is None else languages
    selected_languages = tuple(dict.fromkeys(
        _LANGUAGE_ALIASES.get(str(value).strip().lower(), str(value).strip().lower())
        for value in requested_languages
    ))
    if not selected_languages:
        selected_languages = (default_language,)
    if any(not value for value in selected_languages):
        raise ValueError("languages must be non-empty")
    if jurisdiction == "fi" and any(value not in {"fi", "sv"} for value in selected_languages):
        raise ValueError("Finnish viewer exports support only fi and sv expressions")
    if jurisdiction != "fi" and any(value != default_language for value in selected_languages):
        raise ValueError(
            f"jurisdiction {jurisdiction!r} currently exposes only its registered "
            f"{default_language!r} expression"
        )
    if scope not in {"all", "bench"}:
        raise ValueError("scope must be all or bench")
    effective_workers = _effective_worker_count(
        workers,
        memory_budget_mib=memory_budget_mib,
        worker_memory_mib=worker_memory_mib,
    )
    # Keep filesystem paths absolute throughout orchestration.  Manifest
    # entries remain relative to the manifest for portability, but internal
    # reads/writes must not depend on the caller's current working directory.
    target_dir = Path(out_dir).expanduser().resolve()
    manifest_file = Path(manifest_path).expanduser().resolve()
    family_bundle_failures: list[ViewerExportFailure] = []
    try:
        successor_edge_path = _successor_edge_path(
            successor_edges,
            jurisdiction=jurisdiction,
            enabled=auto_family_bundles,
        )
    except ValueError as exc:
        successor_edge_path = None
        family_bundle_failures.append(ViewerExportFailure(
            "successor-edge-dossier",
            "*",
            type(exc).__name__,
            str(exc),
        ))

    # Validate/composite family containers before enumerating per-work jobs.
    # A family entry is the canonical manifest owner for each of its segments;
    # exporting those same works again as standalone selector entries would
    # make the viewer reject duplicate canonical IDs and would silently defeat
    # the one-DB alias model.  Invalid family paths remain explicit failures
    # and do not suppress the ordinary work jobs.
    explicit_family_paths = tuple(Path(path) for path in family_dbs)
    if explicit_family_paths:
        family_paths = tuple(path.expanduser().resolve() for path in explicit_family_paths)
    elif discover_family_dbs:
        family_root = target_dir / _FAMILY_ARTIFACT_DIRNAME
        family_paths = tuple(
            path for path in sorted(family_root.rglob("*.db"))
            if "family" in path.name.lower()
            and _family_artifact_jurisdiction(path) in {None, jurisdiction}
        )
    else:
        family_paths = ()
    family_entries: list[dict[str, object]] = []
    family_failures: list[ViewerExportFailure] = [*family_bundle_failures]
    family_work_keys: set[tuple[str, str]] = set()
    for family_path in family_paths:
        try:
            family_entry = _entry_from_family_db(
                family_path,
                manifest_path=manifest_file,
                title_resolver=adapter.title_resolver,
            )
            if family_entry["jurisdiction"] != jurisdiction:
                raise ValueError(
                    f"{family_path} jurisdiction {family_entry['jurisdiction']!r} does not match "
                    f"requested {jurisdiction!r}"
                )
            language = str(family_entry["lang"])
            if language not in selected_languages:
                raise ValueError(
                    f"{family_path} language {language!r} is not selected by --languages"
                )
            for segment in cast(list[dict[str, object]], family_entry["segments"]):
                work_id = segment.get("work_id")
                if not isinstance(work_id, str) or not work_id.strip():
                    raise ValueError(f"{family_path} contains a segment without work_id")
                key = (work_id, language)
                if key in family_work_keys:
                    raise ValueError(
                        f"{family_path} duplicates family segment {work_id!r} for language {language!r}"
                    )
                family_work_keys.add(key)
            family_entries.append(family_entry)
        except (OSError, sqlite3.Error, ValueError) as exc:
            family_failures.append(ViewerExportFailure(
                family_path.name, str(family_path), type(exc).__name__, str(exc)
            ))

    work_ids_by_language = _work_ids_by_language(
        jurisdiction=jurisdiction,
        languages=selected_languages,
        scope=scope,
        work_list=Path(work_list) if work_list is not None else None,
    )
    if limit is not None:
        if limit < 0:
            raise ValueError("limit must be non-negative")
        work_ids_by_language = {
            language: work_ids[:limit] for language, work_ids in work_ids_by_language.items()
        }
    jobs = tuple(
        (work_id, language)
        for language in selected_languages
        for work_id in work_ids_by_language.get(language, ())
        if (work_id, language) not in family_work_keys
    )
    output_owners: dict[Path, tuple[str, str]] = {}
    for work_id, language in jobs:
        db_path = _artifact_db_path(
            target_dir,
            work_id=work_id,
            language=language,
            jurisdiction=jurisdiction,
        )
        owner = (work_id, language)
        previous = output_owners.setdefault(db_path, owner)
        if previous != owner:
            raise ValueError(
                f"output path collision {db_path}: {previous!r} and {owner!r}"
            )
    entries: list[dict[str, object]] = []
    projection_entries: list[dict[str, object]] = []
    failures: list[ViewerExportFailure] = []
    reused_count = 0
    reused_keys: set[tuple[str, str]] = set()
    if not dry_run:
        target_dir.mkdir(parents=True, exist_ok=True)

    export_jobs: list[ViewerExportJob] = []
    for work_id, language in jobs:
        db_path = _artifact_db_path(
            target_dir,
            work_id=work_id,
            language=language,
            jurisdiction=jurisdiction,
        )
        if skip_existing and db_path.exists():
            # Existing bytes are still accounted for in the manifest.  Read
            # the replay-derived metadata through the normal stats-independent
            # SQLite surface rather than inventing a title or count.
            try:
                entries.append(
                    _entry_from_existing_db(
                        db_path,
                        work_id=work_id,
                        language=language,
                        manifest_path=manifest_file,
                        jurisdiction=jurisdiction,
                        default_language=default_language,
                        title_metadata=(
                            adapter.title_resolver(work_id, language)
                            if adapter.title_resolver is not None
                            else None
                        ),
                    )
                )
                reused_count += 1
                reused_keys.add((work_id, language))
                continue
            except (OSError, sqlite3.Error, ValueError) as exc:
                failures.append(ViewerExportFailure(work_id, language, type(exc).__name__, str(exc)))
                continue
        if dry_run:
            continue
        export_jobs.append(ViewerExportJob(
            work_id=work_id,
            language=language,
            jurisdiction=jurisdiction,
            db_path=db_path,
            manifest_path=manifest_file,
            granularity=granularity,
        ))

    if export_jobs and not dry_run:
        outcomes = _parallel_export_outcomes(
            tuple(export_jobs),
            workers=effective_workers,
            max_tasks_per_worker=max_tasks_per_worker,
        )
        for outcome in outcomes:
            if outcome.entry is not None:
                entries.append(outcome.entry)
                projection_entries.append(outcome.entry)
            elif outcome.failure is not None:
                failures.append(outcome.failure)

    # Existing family artifacts are already manifest owners.  Count their
    # segments alongside newly built bundles; this keeps a rerun with
    # ``--skip-existing`` honest about what is bundled even though no new
    # family build was needed.
    family_bundled_work_keys: set[tuple[str, str]] = set(family_work_keys)
    family_residuals: tuple[ViewerFamilyResidual, ...] = ()
    if not dry_run and successor_edge_path is not None:
        bundled, build_failures, family_residuals = _build_family_bundles(
            entries=entries,
            family_entries=family_entries,
            family_work_keys=family_work_keys,
            target_dir=target_dir,
            manifest_path=manifest_file,
            jurisdiction=jurisdiction,
            selected_languages=selected_languages,
            successor_edges=successor_edge_path,
            skip_existing=skip_existing,
        )
        family_bundled_work_keys.update(bundled)
        family_work_keys.update(bundled)
        family_failures.extend(build_failures)

    if dry_run:
        requested_count = len(jobs)
        return ViewerCorpusExportResult(
            manifest_path=str(manifest_file),
            requested_count=requested_count,
            exported_count=0,
            failure_count=0,
            skipped_count=0,
            reused_count=0,
            failures=(),
            family_entry_count=len(family_entries),
            family_failures=tuple(family_failures),
            family_bundled_work_count=len(family_bundled_work_keys),
            family_residuals=family_residuals,
            requested_workers=workers,
            effective_workers=effective_workers,
        )

    (
        clock_failures,
        family_clock_failures,
        clock_assumptions,
    ) = _validate_viewer_effective_clocks(
        entries,
        family_entries,
        manifest_path=manifest_file,
    )
    failures.extend(clock_failures)
    family_failures.extend(family_clock_failures)
    reused_count = sum(
        1 for entry in entries
        if (
            str(entry.get("work_id") or "").strip(),
            str(entry.get("lang") or ""),
        ) in reused_keys
    )
    projection_entries = list(entries)
    _attach_parallel_findings(
        projection_entries,
        manifest_path=manifest_file,
        default_language=default_language,
    )
    _attach_parallel_findings_to_families(
        family_entries,
        projection_entries,
        manifest_path=manifest_file,
    )
    _refresh_manifest_artifact_metadata(
        entries,
        family_entries,
        manifest_path=manifest_file,
    )
    entries.sort(key=lambda entry: (str(entry["statute_id"]), str(entry["lang"])))
    family_entries.sort(key=lambda entry: str(entry["statute_id"]))
    failures.sort(key=lambda row: (row.work_id, row.language))
    manifest_source_entries = [
        entry for entry in entries
        if (
            str(entry.get("work_id") or "").strip(),
            str(entry.get("lang") or ""),
        ) not in family_bundled_work_keys
    ]
    manifest_entries, manifest_family_entries = _compose_grouped_manifest(
        manifest_source_entries,
        family_entries,
        default_language=default_language,
    )
    payload: dict[str, object] = {
        "schema": _MANIFEST_SCHEMA,
        "artifact_layout": _ARTIFACT_LAYOUT,
        "generated_at": datetime.now(UTC).replace(microsecond=0).isoformat(),
        "jurisdiction": jurisdiction,
        "languages": list(selected_languages),
        "scope": scope,
        "requested_count": len(jobs),
        "exported_count": len(entries) - reused_count,
        "newly_exported_count": len(entries) - reused_count,
        "manifest_entry_count": len(manifest_entries) + len(manifest_family_entries),
        "skipped_count": reused_count,
        "reused_count": reused_count,
        "failure_count": len(failures),
        "statutes": [*manifest_entries, *manifest_family_entries],
        "families": [],
        "family_db_artifacts": [
            {
                "family_id": entry["family_artifact_key"],
                "db": entry["family_db"],
                "schema": entry["schema"],
                "segments": entry["segments"],
            }
            for entry in family_entries
        ],
        "family_entry_count": len(family_entries),
        "family_bundled_work_count": len(family_bundled_work_keys),
        "family_residuals": [dataclasses.asdict(row) for row in family_residuals],
        "family_bundling": {
            "rule_id": _FAMILY_BUNDLE_RULE_ID,
            "enabled": auto_family_bundles,
            "successor_edges": (
                Path(os.path.relpath(successor_edge_path, start=manifest_file.parent)).as_posix()
                if successor_edge_path is not None
                else None
            ),
            "successor_edges_sha256": (
                _sha256(successor_edge_path) if successor_edge_path is not None else None
            ),
            "authority": (
                "promoted_successor_edge_dossier"
                if successor_edge_path is not None
                else "not_configured"
            ),
            "standalone_artifacts_retained": True,
        },
        "family_failures": [dataclasses.asdict(row) for row in family_failures],
        "clock_assumptions": list(clock_assumptions),
        # Failed jobs are not dropped from the accounting surface.  A caller
        # can rerun only these work/language pairs from this manifest.
        "failures": [dataclasses.asdict(row) for row in failures],
        "parallelism": {
            "requested_workers": workers,
            "effective_workers": effective_workers,
            "memory_budget_mib": memory_budget_mib,
            "worker_memory_mib": worker_memory_mib,
            "max_tasks_per_worker": max_tasks_per_worker,
        },
    }
    manifest_file.parent.mkdir(parents=True, exist_ok=True)
    manifest_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    result = ViewerCorpusExportResult(
        manifest_path=str(manifest_file),
        requested_count=len(jobs),
        exported_count=len(entries) - reused_count,
        failure_count=len(failures),
        skipped_count=reused_count,
        reused_count=reused_count,
        failures=tuple(failures),
        family_entry_count=len(family_entries),
        family_failures=tuple(family_failures),
        family_bundled_work_count=len(family_bundled_work_keys),
        family_residuals=family_residuals,
        requested_workers=workers,
        effective_workers=effective_workers,
    )
    if fail_on_error and (failures or family_failures):
        raise RuntimeError(
            f"{len(failures) + len(family_failures)} viewer export jobs/artifacts failed; "
            f"see {manifest_file} failures[]/family_failures[]"
        )
    return result


def add_arguments(
    parser: argparse.ArgumentParser,
    *,
    default_manifest: str = "viewer/statute-timeline-manifest.json",
    default_languages: str | None = None,
) -> None:
    parser.add_argument("--out-dir", default="viewer/data", metavar="PATH")
    parser.add_argument("--manifest", default=default_manifest, metavar="PATH")
    parser.add_argument("--jurisdiction", default="fi", metavar="CODE")
    parser.add_argument(
        "--languages", default=default_languages, metavar="LIST",
        help="comma-separated expression/language labels (FI aliases fi-FI,fi-SE are accepted)",
    )
    parser.add_argument("--scope", choices=("all", "bench"), default="all")
    parser.add_argument("--work-list", metavar="PATH", default=None, help="newline, CSV, or JSON statute list")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--granularity", choices=("subsection", "section", "chapter"), default="subsection")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--skip-existing", action="store_true")
    parser.add_argument("--fail-on-error", action="store_true")
    parser.add_argument(
        "--workers", type=int, default=_DEFAULT_WORKERS, metavar="N",
        help=f"maximum worker processes (1-{_MAX_WORKERS}; default {_DEFAULT_WORKERS})",
    )
    parser.add_argument(
        "--memory-budget-mib", type=int, default=_DEFAULT_MEMORY_BUDGET_MIB, metavar="MIB",
        help=f"RAM admission budget for workers (default {_DEFAULT_MEMORY_BUDGET_MIB} MiB)",
    )
    parser.add_argument(
        "--worker-memory-mib", type=int, default=_DEFAULT_WORKER_MEMORY_MIB, metavar="MIB",
        help=f"reserved RAM per worker (default {_DEFAULT_WORKER_MEMORY_MIB} MiB)",
    )
    parser.add_argument(
        "--max-tasks-per-worker", type=int, default=_DEFAULT_MAX_TASKS_PER_WORKER, metavar="N",
        help="recycle a process after N exports (default 1; bounds corpus-cache growth)",
    )
    parser.add_argument(
        "--family-db", action="append", default=[], metavar="PATH",
        help=(
            "validated statute-family-graph.v1/v2 SQLite artifact to include in the manifest "
            "(repeatable; when omitted, family*.db files under --out-dir/families are discovered)"
        ),
    )
    parser.add_argument(
        "--no-family-discovery", action="store_true",
        help=(
            "do not auto-discover family*.db files under --out-dir/families "
            "(useful when rebuilding segment inputs)"
        ),
    )
    parser.add_argument(
        "--successor-edges",
        default=None,
        metavar="JSONL",
        help=(
            "promoted successor-edge JSONL used to auto-build family DBs; "
            "Finnish exports default to data/finland/reference_successor_edges_fi.jsonl "
            "when that dossier exists"
        ),
    )
    parser.add_argument(
        "--no-family-bundling",
        action="store_true",
        help="do not build family DBs from the promoted successor-edge dossier",
    )


def main(args: Any) -> None:
    jurisdiction = str(getattr(args, "jurisdiction", "fi") or "fi").strip().lower()
    raw_languages = getattr(args, "languages", None)
    languages = (
        tuple(value.strip() for value in str(raw_languages).split(",") if value.strip())
        if raw_languages else None
    )
    result = export_viewer_corpus(
        out_dir=getattr(args, "out_dir", "viewer/data"),
        manifest_path=getattr(args, "manifest", "viewer/statute-timeline-manifest.json"),
        jurisdiction=jurisdiction,
        languages=languages,
        scope=getattr(args, "scope", "all"),
        work_list=getattr(args, "work_list", None),
        limit=getattr(args, "limit", None),
        granularity=getattr(args, "granularity", "subsection"),
        dry_run=getattr(args, "dry_run", False),
        skip_existing=getattr(args, "skip_existing", False),
        fail_on_error=getattr(args, "fail_on_error", False),
        family_dbs=tuple(getattr(args, "family_db", ())),
        workers=getattr(args, "workers", _DEFAULT_WORKERS),
        memory_budget_mib=getattr(args, "memory_budget_mib", _DEFAULT_MEMORY_BUDGET_MIB),
        worker_memory_mib=getattr(args, "worker_memory_mib", _DEFAULT_WORKER_MEMORY_MIB),
        max_tasks_per_worker=getattr(
            args, "max_tasks_per_worker", _DEFAULT_MAX_TASKS_PER_WORKER,
        ),
        discover_family_dbs=not getattr(args, "no_family_discovery", False),
        successor_edges=getattr(args, "successor_edges", None),
        auto_family_bundles=not getattr(args, "no_family_bundling", False),
    )
    print(json.dumps(dataclasses.asdict(result), ensure_ascii=False, indent=2, default=str))


__all__ = [
    "ViewerCorpusExportResult",
    "ViewerExportFailure",
    "ViewerFamilyResidual",
    "enumerate_work_ids",
    "export_viewer_corpus",
    "main",
]
