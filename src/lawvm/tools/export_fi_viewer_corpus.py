"""Export the Finnish viewer corpus and write a complete manifest.

This is an orchestration tool around the existing certified transition-graph
exporter.  It does not decide which legal operations are valid: replay and
the transition-graph exporter remain the authority.  The tool owns only the
enumeration/accounting layer, so every requested ``(work, language)`` ends up
as either a published DB manifest entry or a typed failure row.

The default ``all`` scope enumerates every Finnish source work in the configured
Farchive for the FI expression.  The Swedish expression is restricted to the
parallel-source census (``data/finland/bench_corpus_sv.csv``) unless an
explicit work-list is supplied; that census is the repository's witnessed
FI↔SV replayable universe.  Use ``--scope sv-bench`` to export both languages
for that same bilingual universe.
"""

from __future__ import annotations

import argparse
import csv
import dataclasses
import hashlib
import json
import os
import re
import sqlite3
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

from lawvm.tools.export_transition_graph import (
    SCHEMA_VERSION as TRANSITION_GRAPH_SCHEMA_VERSION,
    ExportStats,
    export_transition_graph,
)
from lawvm.tools.transition_graph_profile import TransitionGraphExportProfile

_SAFE_FILE_PART_RE = re.compile(r"[^A-Za-z0-9._-]+")
_DEFAULT_SV_CENSUS = Path("data/finland/bench_corpus_sv.csv")
_MANIFEST_SCHEMA = "lawvm.viewer-manifest.v2"
_LANGUAGE_ALIASES = {
    "fi": "fi",
    "fi-fi": "fi",
    "fin": "fi",
    "sv": "sv",
    "fi-se": "sv",
    "swe": "sv",
}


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


def _canonical_work_id(raw: str) -> str:
    value = str(raw).strip()
    if value.count("/") != 1:
        raise ValueError(f"invalid Finland statute id {value!r}: expected year/number")
    year, number = value.split("/", 1)
    if not year.isdigit() or not number or not number.replace("-", "").isdigit():
        raise ValueError(f"invalid Finland statute id {value!r}: expected year/number")
    return f"{int(year):04d}/{number}"


def _read_work_list(path: Path) -> tuple[str, ...]:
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
        normalized.add(_canonical_work_id(value))
    return tuple(sorted(normalized))


def enumerate_finnish_work_ids(*, scope: str, work_list: Path | None) -> tuple[str, ...]:
    if work_list is not None:
        return _read_work_list(work_list)
    if scope == "sv-bench":
        return _read_work_list(_DEFAULT_SV_CENSUS)
    from lawvm.finland.corpus import get_corpus_store

    store = get_corpus_store(readonly=True)
    return tuple(sorted({_canonical_work_id(value) for value in store.list_statute_ids()}))


def _work_ids_by_language(
    *, languages: Sequence[str], scope: str, work_list: Path | None,
) -> dict[str, tuple[str, ...]]:
    if work_list is not None:
        shared = _read_work_list(work_list)
        return {language: shared for language in languages}
    if scope == "sv-bench":
        shared = _read_work_list(_DEFAULT_SV_CENSUS)
        return {language: shared for language in languages}
    # ``all`` means the complete FI source universe.  Swedish is only
    # exported for the witnessed FI↔SV parallel census unless the caller
    # supplies an explicit work list; otherwise a full FI run would create a
    # large failure ledger for IDs that have no Swedish source.
    result = {"fi": enumerate_finnish_work_ids(scope=scope, work_list=None)}
    if "sv" in languages:
        result["sv"] = _read_work_list(_DEFAULT_SV_CENSUS)
    return {language: result.get(language, ()) for language in languages}


def _safe_db_name(work_id: str, language: str) -> str:
    raw = f"{language}-{work_id.replace('/', '-')}.db"
    return _SAFE_FILE_PART_RE.sub("-", raw)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _profile_for(language: str) -> TransitionGraphExportProfile:
    from lawvm.finland.transition_graph_profile import finland_transition_graph_export_profile

    profile = finland_transition_graph_export_profile()
    if language == "fi":
        return profile
    if language == "sv":
        return dataclasses.replace(profile, lang="sv")
    raise ValueError(f"unsupported Finland viewer language {language!r}; expected fi or sv")


def _runner_for(language: str):
    from lawvm.finland.transition_graph_replay import run_fi_transition_graph_replay

    if language == "fi":
        return run_fi_transition_graph_replay
    if language == "sv":
        from lawvm.finland.expression_lane import FinlandExpressionLane

        lane = FinlandExpressionLane.fi_johtolause_sv_body()

        def run_sv(statute_id: str, *, profile: TransitionGraphExportProfile):
            return run_fi_transition_graph_replay(
                statute_id,
                profile=profile,
                expression_lane=lane,
            )

        return run_sv
    raise ValueError(f"unsupported Finland viewer language {language!r}; expected fi or sv")


def _entry_from_stats(
    stats: ExportStats,
    *,
    work_id: str,
    language: str,
    db_path: Path,
    manifest_path: Path,
) -> dict[str, object]:
    # Raw work ids are FI canonical selector ids.  A language-qualified id is
    # required for the Swedish sibling so the viewer's identity index cannot
    # silently let one expression overwrite the other.
    selector_id = work_id if language == "fi" else f"{work_id}~sv"
    aliases = [f"{work_id}@{language}", f"{work_id}:{language}"]
    return {
        "statute_id": selector_id,
        "work_id": work_id,
        "title": stats.title or work_id,
        "db": Path(os.path.relpath(db_path, start=manifest_path.parent)).as_posix(),
        "change_count": stats.n_change_dates,
        "lang": language,
        "jurisdiction": "fi",
        "aliases": aliases,
        "artifact_size_bytes": stats.db_size_bytes,
        "artifact_sha256": _sha256(db_path),
        "export_id": f"fi-transition-graph:{language}:{work_id}",
    }


def _entry_from_existing_db(
    db_path: Path,
    *,
    work_id: str,
    language: str,
    manifest_path: Path,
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
    if values.get("schema_version") != TRANSITION_GRAPH_SCHEMA_VERSION:
        raise ValueError(
            f"{db_path} meta.schema_version must be {TRANSITION_GRAPH_SCHEMA_VERSION!r}"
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
    if lang not in {language, "fi" if language == "fi" else "sv"}:
        raise ValueError(f"{db_path} meta.lang does not match requested {language!r}")
    if not isinstance(change_dates, list) or not all(isinstance(item, str) for item in change_dates):
        raise ValueError(f"{db_path} meta.change_dates must be a JSON date array")
    selector_id = work_id if language == "fi" else f"{work_id}~sv"
    return {
        "statute_id": selector_id,
        "work_id": work_id,
        "title": title,
        "db": Path(os.path.relpath(db_path, start=manifest_path.parent)).as_posix(),
        "change_count": len(change_dates),
        "lang": language,
        "jurisdiction": "fi",
        "aliases": [f"{work_id}@{language}", f"{work_id}:{language}"],
        "artifact_size_bytes": db_path.stat().st_size,
        "artifact_sha256": _sha256(db_path),
        "export_id": f"fi-transition-graph:{language}:{work_id}",
    }


def _entry_from_family_db(db_path: Path, *, manifest_path: Path) -> dict[str, object]:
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
    if values.get("schema_version") != "statute-family-graph.v1":
        raise ValueError(f"{db_path} meta.schema_version is not statute-family-graph.v1")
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
        segment_entries.append({
            "segment_id": segment_id,
            "work_id": work_id,
            "title": str(segment_title or work_id),
            "change_count": len(dates),
        })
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
        "schema": "statute-family-graph.v1",
        "statute_id": str(family_id),
        "family_artifact_key": str(family_id),
        "family_db": Path(os.path.relpath(db_path, start=manifest_path.parent)).as_posix(),
        "title": str(title),
        "jurisdiction": str(jurisdiction),
        "lang": str(language),
        "segments": segment_entries,
        "default_segment_id": segment_entries[0]["segment_id"],
        "aliases": cast(list[object], values["family_aliases"])
        if isinstance(values.get("family_aliases"), list) else [],
        "artifact_size_bytes": db_path.stat().st_size,
        "artifact_sha256": _sha256(db_path),
        "artifact_kind": "statute_family_graph",
    }


def export_fi_viewer_corpus(
    *,
    out_dir: str | Path,
    manifest_path: str | Path,
    languages: Sequence[str] = ("fi", "sv"),
    scope: str = "all",
    work_list: str | Path | None = None,
    limit: int | None = None,
    granularity: str = "subsection",
    dry_run: bool = False,
    skip_existing: bool = False,
    fail_on_error: bool = False,
    family_dbs: Sequence[str | Path] = (),
) -> ViewerCorpusExportResult:
    selected_languages = tuple(dict.fromkeys(
        _LANGUAGE_ALIASES.get(str(value).strip().lower(), str(value).strip().lower())
        for value in languages
    ))
    if not selected_languages or any(value not in {"fi", "sv"} for value in selected_languages):
        raise ValueError("languages must contain only fi and sv")
    if scope not in {"all", "sv-bench"}:
        raise ValueError("scope must be all or sv-bench")
    target_dir = Path(out_dir)
    manifest_file = Path(manifest_path)

    # Validate/composite family containers before enumerating per-work jobs.
    # A family entry is the canonical manifest owner for each of its segments;
    # exporting those same works again as standalone selector entries would
    # make the viewer reject duplicate canonical IDs and would silently defeat
    # the one-DB alias model.  Invalid family paths remain explicit failures
    # and do not suppress the ordinary work jobs.
    family_paths = tuple(Path(path) for path in family_dbs)
    if not family_paths:
        family_paths = tuple(
            sorted(path for path in target_dir.glob("*.db") if "family" in path.name.lower())
        )
    family_entries: list[dict[str, object]] = []
    family_failures: list[ViewerExportFailure] = []
    family_work_keys: set[tuple[str, str]] = set()
    for family_path in family_paths:
        try:
            family_entry = _entry_from_family_db(family_path, manifest_path=manifest_file)
            language = str(family_entry["lang"])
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
    entries: list[dict[str, object]] = []
    failures: list[ViewerExportFailure] = []
    reused_count = 0
    if not dry_run:
        target_dir.mkdir(parents=True, exist_ok=True)

    for work_id, language in jobs:
        db_path = target_dir / _safe_db_name(work_id, language)
        if skip_existing and db_path.exists():
            # Existing bytes are still accounted for in the manifest.  Read
            # the certified metadata through the normal stats-independent
            # SQLite surface rather than inventing a title or count.
            try:
                entries.append(
                    _entry_from_existing_db(
                        db_path,
                        work_id=work_id,
                        language=language,
                        manifest_path=manifest_file,
                    )
                )
                reused_count += 1
                continue
            except (OSError, sqlite3.Error, ValueError) as exc:
                failures.append(ViewerExportFailure(work_id, language, type(exc).__name__, str(exc)))
                continue
        if dry_run:
            continue
        try:
            profile = _profile_for(language)
            runner = _runner_for(language)
            from lawvm.finland.transition_graph_replay import materialize_fi_transition_graph_tree

            stats = export_transition_graph(
                work_id,
                db_path,
                granularity=granularity,
                quiet=True,
                profile=profile,
                replay_runner=runner,
                tree_materializer=materialize_fi_transition_graph_tree,
            )
            entries.append(_entry_from_stats(
                stats,
                work_id=work_id,
                language=language,
                db_path=db_path,
                manifest_path=manifest_file,
            ))
        except Exception as exc:  # noqa: BLE001 - every failed job is in the manifest ledger
            failures.append(ViewerExportFailure(work_id, language, type(exc).__name__, str(exc)))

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
        )

    entries.sort(key=lambda entry: (str(entry["statute_id"]), str(entry["lang"])))
    family_entries.sort(key=lambda entry: str(entry["statute_id"]))
    failures.sort(key=lambda row: (row.work_id, row.language))
    payload: dict[str, object] = {
        "schema": _MANIFEST_SCHEMA,
        "generated_at": datetime.now(UTC).replace(microsecond=0).isoformat(),
        "jurisdiction": "fi",
        "languages": list(selected_languages),
        "scope": scope,
        "requested_count": len(jobs),
        "exported_count": len(entries) - reused_count,
        "newly_exported_count": len(entries) - reused_count,
        "manifest_entry_count": len(entries) + len(family_entries),
        "skipped_count": reused_count,
        "reused_count": reused_count,
        "failure_count": len(failures),
        "statutes": [*entries, *family_entries],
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
        "family_failures": [dataclasses.asdict(row) for row in family_failures],
        # Failed jobs are not dropped from the accounting surface.  A caller
        # can rerun only these work/language pairs from this manifest.
        "failures": [dataclasses.asdict(row) for row in failures],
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
    )
    if fail_on_error and (failures or family_failures):
        raise RuntimeError(
            f"{len(failures) + len(family_failures)} viewer export jobs/artifacts failed; "
            f"see {manifest_file} failures[]/family_failures[]"
        )
    return result


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--out-dir", default="viewer/data", metavar="PATH")
    parser.add_argument("--manifest", default="viewer/statute-timeline-manifest-fi-all.json", metavar="PATH")
    parser.add_argument(
        "--languages", default="fi,sv", metavar="LIST",
        help="comma-separated fi/sv or locale aliases fi-FI,fi-SE",
    )
    parser.add_argument("--scope", choices=("all", "sv-bench"), default="all")
    parser.add_argument("--work-list", metavar="PATH", default=None, help="newline, CSV, or JSON statute list")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--granularity", choices=("subsection", "section", "chapter"), default="subsection")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--skip-existing", action="store_true")
    parser.add_argument("--fail-on-error", action="store_true")
    parser.add_argument(
        "--family-db", action="append", default=[], metavar="PATH",
        help=(
            "validated statute-family-graph.v1 SQLite artifact to include in the manifest "
            "(repeatable; when omitted, family*.db files in --out-dir are discovered)"
        ),
    )


def main(args: Any) -> None:
    languages = tuple(value.strip() for value in str(args.languages).split(",") if value.strip())
    result = export_fi_viewer_corpus(
        out_dir=args.out_dir,
        manifest_path=args.manifest,
        languages=languages,
        scope=args.scope,
        work_list=args.work_list,
        limit=args.limit,
        granularity=args.granularity,
        dry_run=args.dry_run,
        skip_existing=args.skip_existing,
        fail_on_error=args.fail_on_error,
        family_dbs=tuple(args.family_db),
    )
    print(json.dumps(dataclasses.asdict(result), ensure_ascii=False, indent=2, default=str))


__all__ = [
    "ViewerCorpusExportResult",
    "ViewerExportFailure",
    "enumerate_finnish_work_ids",
    "export_fi_viewer_corpus",
    "main",
]
