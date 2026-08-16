"""Corpus-scale, language-neutral invariant lint for replay expressions.

This is a report-only projection over validated replay-derived artifacts.  It
does not compare translated prose and it never changes legal state.  Instead,
for every selected pair of language expressions of the same work and effective
date, it compares the set of configured language-invariant tokens (citations,
numbers, dates, or context-typed symbols) and emits candidate observations.

The command deliberately says *parallel* rather than *bilingual*: a work may
have two, three, or twenty-four language expressions.  With no reference lane
it checks every unordered language pair; ``--reference-language`` gives a
linear reference-vs-all comparison for larger corpora.

Memory ownership is explicit.  A worker opens each SQLite artifact read-only,
loads one effective-date pair, emits its result, and closes both connections
before the task ends.  The parent keeps at most ``2 * workers`` futures and
streams JSONL records instead of retaining the corpus findings.  Worker
recycling is configurable for deployments that also carry source-root caches.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator, Sequence
from concurrent.futures import FIRST_COMPLETED, Future, ProcessPoolExecutor, wait
from dataclasses import dataclass
from datetime import date
import hashlib
import json
import multiprocessing
import os
from pathlib import Path
import sqlite3
import sys
from typing import TextIO, cast

from lawvm.ingest.parallel_text_witness import (
    ALL_KINDS,
    InvariantSpec,
    KIND_CITATION,
    ParallelTextDisagreement,
    cross_check_parallel_text,
)


TRANSITION_GRAPH_SCHEMA = "transition-graph.v2"
SUPPORTED_TRANSITION_GRAPH_SCHEMAS = frozenset(
    {"transition-graph.v1", TRANSITION_GRAPH_SCHEMA}
)
FAMILY_GRAPH_SCHEMA = "statute-family-graph.v2"
LEGACY_FAMILY_GRAPH_SCHEMA = "statute-family-graph.v1"
SUPPORTED_FAMILY_GRAPH_SCHEMAS = frozenset(
    {LEGACY_FAMILY_GRAPH_SCHEMA, FAMILY_GRAPH_SCHEMA}
)
SUMMARY_SCHEMA = "lawvm.parallel-lint-summary.v1"
RECORD_SCHEMA = "lawvm.parallel-lint-record.v1"
MAX_WORKERS = 8
DEFAULT_MEMORY_BUDGET_MIB = 4096
DEFAULT_WORKER_MEMORY_MIB = 768
DEFAULT_MAX_TASKS_PER_WORKER = 8
DEFAULT_KINDS = (KIND_CITATION,)

# ``content_blobs`` contain the complete IR subtree, including structural
# numbering/heading nodes.  This audit is deliberately about operative body
# text only: a ``num`` node's ``"1)"`` and a heading/label must never become a
# candidate token.  Keep the admission list explicit so a newly introduced
# structural kind cannot silently enter the witness surface.
_BODY_TEXT_KINDS = frozenset(
    {
        "content",
        "intro",
        "p",
        "i",
        "paragraph",
        "subparagraph",
        "subitem",
        "item",
        "sentence",
        "cell",
        "entry",
    }
)

# A stored IR subtree can carry labels on presentation nodes as well as on
# legal units.  Only the latter may become an audit address.  In particular,
# ``num``/heading labels are never promoted to witnesses.
_NON_ADDRESSABLE_KINDS = frozenset(
    {
        "num",
        "heading",
        "intro",
        "content",
        "p",
        "i",
        "block",
        "hcontainer",
        "crossHeading",
        "crossheading",
        "wrapUp",
        "omission",
        "recital",
        "preamble",
        "final",
        "header_cell",
    }
)


@dataclass(frozen=True, slots=True)
class ExpressionArtifact:
    """One independently validated expression (ordinary or family segment)."""

    path: Path
    work_id: str
    language: str
    schema_version: str
    dates: tuple[str, ...]
    state_fingerprint: str
    family_id: str | None = None
    segment_id: str | None = None
    title: str | None = None
    has_parallel_projection: bool = False

    @property
    def is_family_segment(self) -> bool:
        return self.family_id is not None


@dataclass(frozen=True, slots=True)
class LintDiagnostic:
    """A typed discovery/scheduling residual; never silently discarded."""

    code: str
    message: str
    path: str | None = None
    work_id: str | None = None
    language: str | None = None

    def as_record(self) -> dict[str, object]:
        return {
            "record_schema": RECORD_SCHEMA,
            "record_type": "diagnostic",
            "code": self.code,
            "message": self.message,
            "path": self.path,
            "work_id": self.work_id,
            "language": self.language,
        }


@dataclass(frozen=True, slots=True)
class DiscoveryResult:
    artifacts: tuple[ExpressionArtifact, ...]
    diagnostics: tuple[LintDiagnostic, ...] = ()


@dataclass(frozen=True, slots=True)
class LintPair:
    left: ExpressionArtifact
    right: ExpressionArtifact

    @property
    def pair_id(self) -> str:
        return (
            f"{self.left.work_id}:{self.left.language}"
            f"<->{self.right.language}"
        )


@dataclass(frozen=True, slots=True)
class AddressPath:
    """Parsed hierarchy used to choose the comparison frontier.

    Replay exports may expose a parent row alongside its descendants (for
    example a section and its subsections).  Comparing both would compare the
    same legal material twice, and comparing a parent on one side with a child
    on the other would mix incompatible units.  This small projection carrier
    keeps address topology explicit without assigning legal identity across
    languages.
    """

    raw: str
    root: str | None
    parts: tuple[tuple[str, str], ...]

    @classmethod
    def parse(cls, raw: str) -> "AddressPath":
        value = raw.strip()
        if not value:
            raise ValueError("address must be non-empty")
        root: str | None = None
        body = value
        if value.startswith("@"):
            root_part, separator, body = value.partition(" ")
            if not separator or not root_part[1:] or not body:
                raise ValueError(f"invalid compartment address {raw!r}")
            root = root_part[1:]
        pieces: list[tuple[str, str]] = []
        for piece in body.split("/"):
            kind, separator, label = piece.partition(":")
            if not separator or not kind or not label:
                raise ValueError(f"invalid address segment {piece!r} in {raw!r}")
            pieces.append((kind, label))
        if not pieces:
            raise ValueError(f"address has no path segments: {raw!r}")
        return cls(raw=value, root=root, parts=tuple(pieces))

    def is_strict_prefix_of(self, other: "AddressPath") -> bool:
        return (
            self.root == other.root
            and len(self.parts) < len(other.parts)
            and other.parts[: len(self.parts)] == self.parts
        )

    @property
    def leaf_kind(self) -> str:
        return self.parts[-1][0]

    def child(self, kind: str, label: str) -> "AddressPath":
        if not kind or not label:
            raise ValueError("address child kind and label must be non-empty")
        parts = (*self.parts, (kind, label))
        rendered = "/".join(f"{part_kind}:{part_label}" for part_kind, part_label in parts)
        if self.root is not None:
            rendered = f"@{self.root} {rendered}"
        return AddressPath(raw=rendered, root=self.root, parts=parts)


@dataclass(frozen=True, slots=True)
class ParallelLintFinding:
    """One candidate disagreement at a work/date/address expression."""

    pair_id: str
    work_id: str
    date: str
    address: str
    granularity: str
    disagreement: ParallelTextDisagreement
    left_path: str
    right_path: str
    left_segment_id: str | None = None
    right_segment_id: str | None = None
    left_text: str | None = None
    right_text: str | None = None

    def as_record(self) -> dict[str, object]:
        return {
            "record_schema": RECORD_SCHEMA,
            "record_type": "finding",
            "status": "candidate",
            "pair_id": self.pair_id,
            "work_id": self.work_id,
            "date": self.date,
            "address": self.address,
            "granularity": self.granularity,
            "kind": self.disagreement.kind,
            "canonical": self.disagreement.canonical,
            "present_in": self.disagreement.present_in,
            "absent_from": self.disagreement.absent_from,
            "surfaces": list(self.disagreement.surfaces),
            "left_path": self.left_path,
            "right_path": self.right_path,
            "left_segment_id": self.left_segment_id,
            "right_segment_id": self.right_segment_id,
            "left_text": self.left_text,
            "right_text": self.right_text,
        }


@dataclass(frozen=True, slots=True)
class PairScanResult:
    pair: LintPair
    common_dates: tuple[str, ...]
    left_only_dates: tuple[str, ...]
    right_only_dates: tuple[str, ...]
    compared_addresses: int
    left_only_addresses: int
    right_only_addresses: int
    findings: tuple[ParallelLintFinding, ...] = ()

    @property
    def pair_id(self) -> str:
        return self.pair.pair_id

    def as_record(self) -> dict[str, object]:
        return {
            "record_schema": RECORD_SCHEMA,
            "record_type": "pair_summary",
            "pair_id": self.pair_id,
            "work_id": self.pair.left.work_id,
            "left_language": self.pair.left.language,
            "right_language": self.pair.right.language,
            "left_path": str(self.pair.left.path),
            "right_path": str(self.pair.right.path),
            "left_segment_id": self.pair.left.segment_id,
            "right_segment_id": self.pair.right.segment_id,
            "common_dates": list(self.common_dates),
            "left_only_dates": list(self.left_only_dates),
            "right_only_dates": list(self.right_only_dates),
            "compared_addresses": self.compared_addresses,
            "left_only_addresses": self.left_only_addresses,
            "right_only_addresses": self.right_only_addresses,
            "finding_count": len(self.findings),
        }


@dataclass(frozen=True, slots=True)
class PairSelection:
    pairs: tuple[LintPair, ...]
    diagnostics: tuple[LintDiagnostic, ...] = ()


@dataclass(frozen=True, slots=True)
class LintSummary:
    languages: tuple[str, ...]
    requested_languages: tuple[str, ...]
    reference_language: str | None
    pairs_discovered: int
    pairs_scanned: int
    compared_addresses: int
    left_only_addresses: int
    right_only_addresses: int
    findings: int
    findings_by_kind: tuple[tuple[str, int], ...]
    diagnostics: int
    requested_workers: int
    effective_workers: int

    def as_dict(self) -> dict[str, object]:
        return {
            "schema": SUMMARY_SCHEMA,
            "languages": list(self.languages),
            "requested_languages": list(self.requested_languages),
            "reference_language": self.reference_language,
            "pairs_discovered": self.pairs_discovered,
            "pairs_scanned": self.pairs_scanned,
            "compared_addresses": self.compared_addresses,
            "left_only_addresses": self.left_only_addresses,
            "right_only_addresses": self.right_only_addresses,
            "findings": self.findings,
            "findings_by_kind": dict(self.findings_by_kind),
            "diagnostics": self.diagnostics,
            "requested_workers": self.requested_workers,
            "effective_workers": self.effective_workers,
        }


def _table_exists(conn: sqlite3.Connection, table: str) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
        ).fetchone()
        is not None
    )


def _open_readonly(path: Path) -> sqlite3.Connection:
    resolved = path.resolve()
    connection = sqlite3.connect(
        f"file:{resolved.as_posix()}?mode=ro", uri=True, check_same_thread=False
    )
    connection.row_factory = sqlite3.Row
    return connection


def _meta_values(conn: sqlite3.Connection, path: Path) -> dict[str, object]:
    if not _table_exists(conn, "meta"):
        raise ValueError(f"{path} has no meta table")
    values: dict[str, object] = {}
    for row in conn.execute("SELECT key, value FROM meta ORDER BY key"):
        key = row[0]
        raw = row[1]
        if not isinstance(key, str) or not isinstance(raw, str):
            raise ValueError(f"{path} meta has a non-text key/value")
        try:
            values[key] = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path} meta.{key} is not valid JSON") from exc
    return values


def _required_string(values: dict[str, object], key: str, path: Path) -> str:
    value = values.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{path} meta.{key} must be a non-empty string")
    return value.strip()


def _language_tag(value: str, path: Path) -> str:
    normalized = value.strip().replace("_", "-").lower()
    aliases = {"fin": "fi", "swe": "sv", "fi-fi": "fi", "sv-se": "sv"}
    normalized = aliases.get(normalized, normalized)
    if not normalized or any(part == "" for part in normalized.split("-")):
        raise ValueError(f"{path} has an invalid language tag {value!r}")
    return normalized


def _dates(raw: object, path: Path, field_name: str) -> tuple[str, ...]:
    if not isinstance(raw, list) or not all(isinstance(item, str) for item in raw):
        raise ValueError(f"{path} {field_name} must be a JSON string array")
    parsed: list[str] = []
    for item in (cast(str, value) for value in raw):
        try:
            parsed_date = date.fromisoformat(item)
        except ValueError as exc:
            raise ValueError(f"{path} {field_name} contains invalid date {item!r}") from exc
        parsed.append(parsed_date.isoformat())
    return tuple(sorted(set(parsed)))


def _state_fingerprint(
    conn: sqlite3.Connection,
    path: Path,
    *,
    segment_id: str | None,
) -> str:
    """Hash the validated active address/hash stream, not rendered text."""

    if segment_id is None:
        table = "active_at"
        if not _table_exists(conn, table):
            raise ValueError(f"{path} is missing required table {table!r}")
        rows = conn.execute(
            "SELECT date, address, content_hash FROM active_at "
            "ORDER BY date, address, content_hash"
        )
    else:
        table = "segment_active_at"
        if not _table_exists(conn, table):
            raise ValueError(f"{path} is missing required table {table!r}")
        rows = conn.execute(
            "SELECT date, address, content_hash FROM segment_active_at "
            "WHERE segment_id=? ORDER BY date, address, content_hash",
            (segment_id,),
        )
    digest = hashlib.sha256()
    for row in rows:
        if not all(isinstance(value, str) for value in row):
            raise ValueError(f"{path} active state has a non-text identity field")
        digest.update("\x00".join(cast(tuple[str, str, str], tuple(row))).encode("utf-8"))
        digest.update(b"\n")
    return digest.hexdigest()


def _read_transition_artifact(path: Path, conn: sqlite3.Connection) -> ExpressionArtifact:
    values = _meta_values(conn, path)
    schema = _required_string(values, "schema_version", path)
    if schema not in SUPPORTED_TRANSITION_GRAPH_SCHEMAS:
        raise ValueError(
            f"{path} schema is not one of {sorted(SUPPORTED_TRANSITION_GRAPH_SCHEMAS)}"
        )
    work_id = _required_string(values, "statute_id", path)
    language = _language_tag(_required_string(values, "lang", path), path)
    dates = _dates(values.get("change_dates"), path, "meta.change_dates")
    for table in ("active_at", "content_blobs"):
        if not _table_exists(conn, table):
            raise ValueError(f"{path} is missing required table {table!r}")
    title = values.get("title")
    return ExpressionArtifact(
        path=path,
        work_id=work_id,
        language=language,
        schema_version=schema,
        dates=dates,
        state_fingerprint=_state_fingerprint(conn, path, segment_id=None),
        title=title if isinstance(title, str) else None,
        has_parallel_projection=_table_exists(conn, "parallel_findings"),
    )


def _read_family_artifacts(path: Path, conn: sqlite3.Connection) -> tuple[ExpressionArtifact, ...]:
    values = _meta_values(conn, path)
    schema = _required_string(values, "schema_version", path)
    if schema not in SUPPORTED_FAMILY_GRAPH_SCHEMAS:
        raise ValueError(
            f"{path} schema is not one of {sorted(SUPPORTED_FAMILY_GRAPH_SCHEMAS)}"
        )
    family_id = _required_string(values, "family_id", path)
    root_language = _language_tag(_required_string(values, "lang", path), path)
    if not _table_exists(conn, "family_segments"):
        raise ValueError(f"{path} is missing required table 'family_segments'")
    for table in ("segment_active_at", "segment_content_blobs"):
        if not _table_exists(conn, table):
            raise ValueError(f"{path} is missing required table {table!r}")
    if schema == FAMILY_GRAPH_SCHEMA:
        for table in (
            "segment_derivation_edges",
            "segment_derivation_assessments",
            "segment_derivation_residuals",
        ):
            if not _table_exists(conn, table):
                raise ValueError(f"{path} is missing required v2 table {table!r}")
    rows = conn.execute(
        "SELECT segment_id, work_id, title, lang, change_dates "
        "FROM family_segments ORDER BY ordinal, segment_id"
    ).fetchall()
    if not rows:
        raise ValueError(f"{path} family_segments is empty")
    artifacts: list[ExpressionArtifact] = []
    seen_segments: set[str] = set()
    seen_works: set[str] = set()
    for row in rows:
        segment_id, work_id, title, raw_lang, raw_dates = tuple(row)
        if not all(isinstance(value, str) and value.strip() for value in (segment_id, work_id)):
            raise ValueError(f"{path} has an invalid family segment identity")
        if segment_id in seen_segments or work_id in seen_works:
            raise ValueError(f"{path} has duplicate family segment/work identity")
        seen_segments.add(segment_id)
        seen_works.add(work_id)
        language = _language_tag(raw_lang if isinstance(raw_lang, str) else root_language, path)
        if language != root_language:
            raise ValueError(
                f"{path} segment {segment_id!r} language {language!r} disagrees with family {root_language!r}"
            )
        segment_dates = _dates(
            json.loads(raw_dates) if isinstance(raw_dates, str) else raw_dates,
            path,
            f"segment {segment_id} change_dates",
        )
        artifacts.append(
            ExpressionArtifact(
                path=path,
                work_id=work_id.strip(),
                language=language,
                schema_version=schema,
                dates=segment_dates,
                state_fingerprint=_state_fingerprint(conn, path, segment_id=segment_id),
                family_id=family_id,
                segment_id=segment_id,
                title=title.strip() if isinstance(title, str) else None,
                has_parallel_projection=_table_exists(conn, "parallel_findings"),
            )
        )
    return tuple(artifacts)


def _discover_one(path: Path) -> tuple[ExpressionArtifact, ...]:
    try:
        with _open_readonly(path) as conn:
            values = _meta_values(conn, path)
            schema = _required_string(values, "schema_version", path)
            if schema in SUPPORTED_TRANSITION_GRAPH_SCHEMAS:
                return (_read_transition_artifact(path, conn),)
            if schema in SUPPORTED_FAMILY_GRAPH_SCHEMAS:
                return _read_family_artifacts(path, conn)
            raise ValueError(
                f"{path} has unsupported schema {schema!r}; expected "
                f"{TRANSITION_GRAPH_SCHEMA!r} or one of "
                f"{sorted(SUPPORTED_FAMILY_GRAPH_SCHEMAS)!r}"
            )
    except (OSError, sqlite3.Error, ValueError, TypeError, json.JSONDecodeError) as exc:
        raise ValueError(str(exc)) from exc


def discover_artifacts(db_dir: Path, *, recursive: bool = True) -> DiscoveryResult:
    """Discover ordinary and family-segment replay artifacts deterministically."""

    if not db_dir.is_dir():
        return DiscoveryResult(
            (),
            (
                LintDiagnostic(
                    "parallel_lint_input_not_directory",
                    f"artifact directory does not exist: {db_dir}",
                    path=str(db_dir),
                ),
            ),
        )
    paths = sorted(db_dir.rglob("*.db") if recursive else db_dir.glob("*.db"))
    artifacts: list[ExpressionArtifact] = []
    diagnostics: list[LintDiagnostic] = []
    for path in paths:
        if not path.is_file():
            continue
        try:
            artifacts.extend(_discover_one(path))
        except ValueError as exc:
            diagnostics.append(
                LintDiagnostic("parallel_lint_artifact_invalid", str(exc), path=str(path))
            )
    return DiscoveryResult(tuple(artifacts), tuple(diagnostics))


def _select_one(
    candidates: Sequence[ExpressionArtifact],
    *,
    work_id: str,
    language: str,
) -> tuple[ExpressionArtifact | None, tuple[LintDiagnostic, ...]]:
    """Resolve duplicate paths only with explicit replay-state evidence."""

    if len(candidates) == 1:
        return candidates[0], ()
    family = tuple(item for item in candidates if item.is_family_segment)
    if len(family) > 1:
        return None, (
            LintDiagnostic(
                "parallel_lint_duplicate_family_artifact",
                f"multiple family segments claim {work_id}/{language}: "
                + ", ".join(str(item.path) for item in family),
                work_id=work_id,
                language=language,
            ),
        )
    if len(family) == 1:
        return family[0], (
            LintDiagnostic(
                "parallel_lint_family_artifact_preferred",
                f"family segment {family[0].path} superseded {len(candidates) - 1} "
                f"ordinary duplicate(s) for {work_id}/{language}; rule "
                "parallel_lint.family_artifact_preferred",
                path=str(family[0].path),
                work_id=work_id,
                language=language,
            ),
        )
    fingerprints = {item.state_fingerprint for item in candidates}
    if len(fingerprints) != 1:
        return None, (
            LintDiagnostic(
                "parallel_lint_duplicate_state_ambiguous",
                f"ordinary artifacts for {work_id}/{language} have different "
                "validated active-state fingerprints: "
                + ", ".join(str(item.path) for item in candidates),
                work_id=work_id,
                language=language,
            ),
        )
    enriched = tuple(item for item in candidates if item.has_parallel_projection)
    chosen = sorted(enriched or candidates, key=lambda item: str(item.path))[0]
    return chosen, (
        LintDiagnostic(
            "parallel_lint_duplicate_same_state_deduplicated",
            f"ordinary artifacts for {work_id}/{language} have the same "
            "validated active-state fingerprint; selected one deterministically",
            path=str(chosen.path),
            work_id=work_id,
            language=language,
        ),
    )


def _normalize_languages(raw: str | None) -> tuple[str, ...]:
    if raw is None or not raw.strip():
        return ()
    values = tuple(_language_tag(part, Path("<--languages>")) for part in raw.split(","))
    if len(set(values)) != len(values):
        raise ValueError("--languages must not contain duplicate language tags")
    return values


def select_pairs(
    artifacts: Sequence[ExpressionArtifact],
    *,
    languages: Sequence[str] = (),
    reference_language: str | None = None,
) -> PairSelection:
    """Resolve expression pairs for all configured languages of each work."""

    requested = tuple(languages)
    reference = reference_language
    if reference is not None and reference not in requested and requested:
        raise ValueError("--reference-language must be included in --languages")
    grouped: dict[tuple[str, str], list[ExpressionArtifact]] = defaultdict(list)
    for artifact in artifacts:
        if requested and artifact.language not in requested:
            continue
        grouped[(artifact.work_id, artifact.language)].append(artifact)
    selected: dict[tuple[str, str], ExpressionArtifact] = {}
    diagnostics: list[LintDiagnostic] = []
    for key in sorted(grouped):
        chosen, rows = _select_one(
            grouped[key], work_id=key[0], language=key[1]
        )
        diagnostics.extend(rows)
        if chosen is not None:
            selected[key] = chosen
    work_ids = sorted({work_id for work_id, _ in selected})
    pairs: list[LintPair] = []
    for work_id in work_ids:
        by_language = {
            language: selected[(work_id, language)]
            for candidate_work, language in selected
            if candidate_work == work_id
        }
        present = tuple(sorted(by_language))
        if reference is not None:
            if reference not in by_language:
                if requested and reference in requested:
                    diagnostics.append(
                        LintDiagnostic(
                            "parallel_lint_reference_missing",
                            f"reference language {reference!r} is missing for {work_id}",
                            work_id=work_id,
                            language=reference,
                        )
                    )
                continue
            for language in present:
                if language != reference:
                    pairs.append(LintPair(by_language[reference], by_language[language]))
            continue
        for index, left_language in enumerate(present):
            for right_language in present[index + 1 :]:
                pairs.append(LintPair(by_language[left_language], by_language[right_language]))
        if len(present) < 2 and requested:
            diagnostics.append(
                LintDiagnostic(
                    "parallel_lint_counterpart_missing",
                    f"work {work_id} has only {len(present)} selected language expression(s); "
                    f"requested {', '.join(requested)}",
                    work_id=work_id,
                )
            )
    pairs.sort(key=lambda pair: pair.pair_id)
    return PairSelection(tuple(pairs), tuple(diagnostics))


def _node_projection_text(value: object) -> str:
    if not isinstance(value, dict):
        raise ValueError("content blob JSON must be an object")
    node = cast(dict[str, object], value)
    parts: list[str] = []
    kind = node.get("kind")
    text = node.get("text")
    body_text = isinstance(kind, str) and kind in _BODY_TEXT_KINDS
    if body_text and isinstance(text, str) and text.strip():
        parts.append(text.strip())
    children = node.get("children", [])
    if not isinstance(children, list):
        raise ValueError("content blob children must be an array")
    for child in children:
        child_text = _node_projection_text(child)
        if child_text:
            parts.append(child_text)
    return " ".join(parts)


def _projection_label(node: dict[str, object]) -> str | None:
    raw = node.get("label")
    if raw is None:
        return None
    if not isinstance(raw, str):
        raise ValueError("content blob node label must be a string or null")
    label = raw.strip()
    return label or None


def _projection_kind(node: dict[str, object]) -> str:
    raw = node.get("kind")
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("addressed content blob node kind must be a non-empty string")
    return raw.strip()


def _projection_address_component(
    node: dict[str, object],
) -> tuple[str, str] | None:
    label = _projection_label(node)
    if label is None:
        return None
    kind = _projection_kind(node)
    if kind in _NON_ADDRESSABLE_KINDS:
        return None
    return kind, label


def _projection_children(node: dict[str, object]) -> list[dict[str, object]]:
    raw = node.get("children", [])
    if not isinstance(raw, list):
        raise ValueError("content blob children must be an array")
    children: list[dict[str, object]] = []
    for child in raw:
        if not isinstance(child, dict):
            raise ValueError("content blob children must be objects")
        children.append(cast(dict[str, object], child))
    return children


def _projection_unique_label(
    node: dict[str, object],
    *,
    kind: str,
    label: str,
    used: dict[tuple[str, str], int],
) -> str:
    """Mirror exported duplicate-label address disambiguation.

    The audit is a projection only, but it must not silently collapse two
    enacted same-label siblings while expanding a subsection blob.  Reuse the
    export address convention (source id when available, otherwise ordinal)
    so the derived child address remains auditable and deterministic.
    """

    key = (kind, label)
    seen = used.get(key, 0)
    used[key] = seen + 1
    if seen == 0:
        return label
    attrs = node.get("attrs")
    if attrs is not None and not isinstance(attrs, dict):
        raise ValueError("content blob node attrs must be an object or null")
    source_key = ""
    if isinstance(attrs, dict):
        attrs_map = cast(dict[str, object], attrs)
        for attr_name in ("eId", "id"):
            raw_value = attrs_map.get(attr_name)
            if isinstance(raw_value, str) and raw_value.strip():
                source_key = raw_value.strip()
                break
    candidate = f"{label}#{source_key or seen + 1}"
    candidate_key = (kind, candidate)
    if candidate_key in used:
        ordinal = seen + 1
        while (kind, f"{candidate}#{ordinal}") in used:
            ordinal += 1
        candidate = f"{candidate}#{ordinal}"
    used[(kind, candidate)] = 1
    return candidate


def _deepest_blob_units(
    value: object,
    *,
    base_address: AddressPath,
) -> tuple[tuple[str, str], ...]:
    """Expand one stored subtree to its deepest addressed body units.

    Viewer artifacts intentionally store subsection-sized subtrees.  The
    language audit must not require a second export granularity: it descends
    those validated blobs itself, emits the deepest labeled node on each path,
    and projects only body text from that node.  Structural ``num``/heading
    nodes are traversed but never become text-bearing witnesses.
    """

    if not isinstance(value, dict):
        raise ValueError("content blob JSON must be an object")
    root = cast(dict[str, object], value)
    rows: list[tuple[str, str]] = []
    children_cache: dict[int, tuple[dict[str, object], ...]] = {}
    descendant_cache: dict[int, bool] = {}

    def children_for(node: dict[str, object]) -> tuple[dict[str, object], ...]:
        key = id(node)
        cached = children_cache.get(key)
        if cached is not None:
            return cached
        value_children = tuple(_projection_children(node))
        children_cache[key] = value_children
        return value_children

    def has_labeled_descendant(node: dict[str, object]) -> bool:
        key = id(node)
        cached = descendant_cache.get(key)
        if cached is not None:
            return cached
        result = False
        for child in children_for(node):
            if _projection_address_component(child) is not None:
                result = True
                break
            if has_labeled_descendant(child):
                result = True
                break
        descendant_cache[key] = result
        return result

    def append_leaf(node: dict[str, object], address: AddressPath) -> None:
        rows.append((address.raw, _node_projection_text(node)))

    def walk(
        node: dict[str, object],
        address: AddressPath,
        *,
        emit_leaf: bool = True,
    ) -> None:
        if not has_labeled_descendant(node):
            if emit_leaf:
                append_leaf(node, address)
            return
        sibling_uses: dict[tuple[str, str], int] = {}
        for child in children_for(node):
            component = _projection_address_component(child)
            if component is None:
                # Unlabelled wrappers (intro/content/num) remain in the
                # current address namespace.  A malformed/presentation node
                # may still wrap a legal child, so traverse it rather than
                # silently dropping the descendant.
                if has_labeled_descendant(child):
                    walk(child, address, emit_leaf=False)
                continue
            kind, label = component
            child_label = _projection_unique_label(
                child,
                kind=kind,
                label=label,
                used=sibling_uses,
            )
            child_address = address.child(kind, child_label)
            if has_labeled_descendant(child):
                walk(child, child_address)
            else:
                append_leaf(child, child_address)

    walk(root, base_address)
    return tuple(rows)


def _row_texts(
    rows: Iterable[sqlite3.Row],
    *,
    path: Path,
    date_value: str,
) -> dict[str, str]:
    texts: dict[str, str] = {}
    for row in rows:
        address = row[0]
        raw_blob = row[1]
        if not isinstance(address, str) or not address.strip():
            raise ValueError(f"{path} has an empty address on {date_value}")
        if isinstance(raw_blob, memoryview):
            raw_blob = raw_blob.tobytes()
        if not isinstance(raw_blob, (bytes, bytearray, str)):
            raise ValueError(f"{path} has a non-text blob on {date_value}/{address}")
        try:
            node = json.loads(raw_blob)
        except (TypeError, json.JSONDecodeError) as exc:
            raise ValueError(f"{path} has invalid content JSON on {date_value}/{address}") from exc
        base_address = AddressPath.parse(address)
        for projected_address, projected_text in _deepest_blob_units(
            node, base_address=base_address
        ):
            if projected_address in texts:
                raise ValueError(
                    f"{path} projects duplicate deepest address "
                    f"{date_value}/{projected_address}"
                )
            texts[projected_address] = projected_text
    return texts


def _texts_at(
    conn: sqlite3.Connection,
    artifact: ExpressionArtifact,
    date_value: str,
) -> dict[str, str]:
    if artifact.segment_id is None:
        rows = conn.execute(
            "SELECT active.address, blobs.content_json "
            "FROM active_at AS active "
            "JOIN content_blobs AS blobs ON blobs.content_hash=active.content_hash "
            "WHERE active.date=? ORDER BY active.address",
            (date_value,),
        )
    else:
        rows = conn.execute(
            "SELECT active.address, blobs.content_json "
            "FROM segment_active_at AS active "
            "JOIN segment_content_blobs AS blobs "
            "ON blobs.segment_id=active.segment_id AND blobs.content_hash=active.content_hash "
            "WHERE active.segment_id=? AND active.date=? ORDER BY active.address",
            (artifact.segment_id, date_value),
        )
    return _row_texts(rows, path=artifact.path, date_value=date_value)


def _clip_text(text: str, limit: int = 400) -> str:
    compact = " ".join(text.split())
    return compact if len(compact) <= limit else compact[: limit - 1] + "…"


def _comparison_frontier(
    left_texts: dict[str, str], right_texts: dict[str, str]
) -> tuple[tuple[str, AddressPath], ...]:
    """Return exact-address units at the deepest available pair granularity.

    The union is used deliberately: a parent is not comparable when either
    expression exposes a descendant beneath it.  This avoids a false parent
    comparison when one language has a finer export.  Only exact addresses in
    both expressions are returned; missing/cross-address correspondence stays
    outside this audit's scope.
    """

    parsed: dict[str, AddressPath] = {}
    for address in sorted(set(left_texts).union(right_texts)):
        parsed[address] = AddressPath.parse(address)
    prefixes: set[tuple[str | None, tuple[tuple[str, str], ...]]] = set()
    for path in parsed.values():
        for depth in range(1, len(path.parts)):
            prefixes.add((path.root, path.parts[:depth]))
    common = set(left_texts).intersection(right_texts)
    return tuple(
        (address, parsed[address])
        for address in sorted(common)
        if (parsed[address].root, parsed[address].parts) not in prefixes
    )


def scan_pair(
    pair: LintPair,
    *,
    spec: InvariantSpec,
    include_text: bool = False,
) -> PairScanResult:
    """Scan one pair with connection/date/text lifetimes scoped to this call."""

    left_dates = set(pair.left.dates)
    right_dates = set(pair.right.dates)
    common_dates = tuple(sorted(left_dates.intersection(right_dates)))
    findings: list[ParallelLintFinding] = []
    compared = 0
    left_only = 0
    right_only = 0
    with _open_readonly(pair.left.path) as left_conn, _open_readonly(pair.right.path) as right_conn:
        for date_value in common_dates:
            left_texts = _texts_at(left_conn, pair.left, date_value)
            right_texts = _texts_at(right_conn, pair.right, date_value)
            left_addresses = set(left_texts)
            right_addresses = set(right_texts)
            frontier = _comparison_frontier(left_texts, right_texts)
            compared += len(frontier)
            left_only += len(left_addresses - right_addresses)
            right_only += len(right_addresses - left_addresses)
            for address, address_path in frontier:
                disagreements = cross_check_parallel_text(
                    left_texts[address],
                    right_texts[address],
                    spec=spec,
                    left_label=pair.left.language,
                    right_label=pair.right.language,
                )
                for disagreement in disagreements:
                    findings.append(
                        ParallelLintFinding(
                            pair_id=pair.pair_id,
                            work_id=pair.left.work_id,
                            date=date_value,
                            address=address,
                            granularity=address_path.leaf_kind,
                            disagreement=disagreement,
                            left_path=str(pair.left.path),
                            right_path=str(pair.right.path),
                            left_segment_id=pair.left.segment_id,
                            right_segment_id=pair.right.segment_id,
                            left_text=_clip_text(left_texts[address]) if include_text else None,
                            right_text=_clip_text(right_texts[address]) if include_text else None,
                        )
                    )
            # Release the per-date maps before selecting the next checkpoint.
            left_texts.clear()
            right_texts.clear()
    findings.sort(
        key=lambda item: (
            item.date,
            item.address,
            item.disagreement.kind,
            item.disagreement.canonical,
            item.disagreement.present_in,
        )
    )
    return PairScanResult(
        pair=pair,
        common_dates=common_dates,
        left_only_dates=tuple(sorted(left_dates - right_dates)),
        right_only_dates=tuple(sorted(right_dates - left_dates)),
        compared_addresses=compared,
        left_only_addresses=left_only,
        right_only_addresses=right_only,
        findings=tuple(findings),
    )


def _available_memory_mib() -> int | None:
    try:
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) // 1024
    except (OSError, ValueError, IndexError):
        return None
    return None


def effective_workers(
    requested: int,
    *,
    memory_budget_mib: int = DEFAULT_MEMORY_BUDGET_MIB,
    worker_memory_mib: int = DEFAULT_WORKER_MEMORY_MIB,
) -> int:
    if requested < 0 or requested > MAX_WORKERS:
        raise ValueError(f"--workers must be between 0 and {MAX_WORKERS}")
    if memory_budget_mib < worker_memory_mib or worker_memory_mib < 128:
        raise ValueError("memory budget must be at least one worker budget (>=128 MiB)")
    cpu_limit = os.cpu_count() or 1
    wanted = requested or min(cpu_limit, MAX_WORKERS)
    bound = max(1, memory_budget_mib // worker_memory_mib)
    available = _available_memory_mib()
    if available is not None:
        bound = min(bound, max(1, available // (2 * worker_memory_mib)))
    return max(1, min(wanted, bound, MAX_WORKERS))


def _failed_scan_diagnostic(pair: LintPair, exc: BaseException) -> LintDiagnostic:
    return LintDiagnostic(
        "parallel_lint_pair_failed",
        f"{type(exc).__name__}: {exc}",
        work_id=pair.left.work_id,
        language=f"{pair.left.language},{pair.right.language}",
    )


def scan_pairs(
    pairs: Sequence[LintPair],
    *,
    spec: InvariantSpec,
    workers: int,
    max_tasks_per_worker: int = DEFAULT_MAX_TASKS_PER_WORKER,
    include_text: bool = False,
) -> tuple[tuple[PairScanResult, ...], tuple[LintDiagnostic, ...]]:
    """Scan pairs with bounded submission and deterministic result order."""

    if max_tasks_per_worker < 1:
        raise ValueError("--max-tasks-per-worker must be at least 1")
    results: list[PairScanResult] = []
    diagnostics: list[LintDiagnostic] = []
    for result, diagnostic in _iter_scan_results(
        pairs,
        spec=spec,
        workers=workers,
        max_tasks_per_worker=max_tasks_per_worker,
        include_text=include_text,
    ):
        if result is not None:
            results.append(result)
        if diagnostic is not None:
            diagnostics.append(diagnostic)
    return tuple(results), tuple(diagnostics)


def _iter_scan_results(
    pairs: Sequence[LintPair],
    *,
    spec: InvariantSpec,
    workers: int,
    max_tasks_per_worker: int,
    include_text: bool,
) -> Iterator[tuple[PairScanResult | None, LintDiagnostic | None]]:
    """Yield ordered pair outcomes while retaining at most two batches."""

    ordered = tuple(pairs)
    if workers <= 1 or len(ordered) <= 1:
        for pair in ordered:
            try:
                yield scan_pair(pair, spec=spec, include_text=include_text), None
            except (OSError, sqlite3.Error, ValueError, TypeError, json.JSONDecodeError) as exc:
                yield None, _failed_scan_diagnostic(pair, exc)
        return
    context = multiprocessing.get_context("spawn")
    pending: dict[Future[PairScanResult], tuple[int, LintPair]] = {}
    completed: dict[int, tuple[PairScanResult | None, LintDiagnostic | None]] = {}
    next_submit = 0
    next_yield = 0
    scheduler_error: BaseException | None = None
    try:
        with ProcessPoolExecutor(
            max_workers=workers,
            mp_context=context,
            max_tasks_per_child=max_tasks_per_worker,
        ) as pool:
            while next_submit < len(ordered) or pending:
                while next_submit < len(ordered) and len(pending) < workers * 2:
                    pair = ordered[next_submit]
                    pending[pool.submit(scan_pair, pair, spec=spec, include_text=include_text)] = (
                        next_submit,
                        pair,
                    )
                    next_submit += 1
                done, _ = wait(tuple(pending), return_when=FIRST_COMPLETED)
                for future in done:
                    index, pair = pending.pop(future)
                    try:
                        completed[index] = (future.result(), None)
                    # lawvm-failloud: worker failure becomes _failed_scan_diagnostic output.
                    except Exception as exc:  # noqa: BLE001 - worker boundary emits a typed diagnostic
                        completed[index] = (None, _failed_scan_diagnostic(pair, exc))
                while next_yield in completed:
                    yield completed.pop(next_yield)
                    next_yield += 1
    # lawvm-failloud: scheduler failure is converted into one _failed_scan_diagnostic per pending pair.
    except Exception as exc:  # noqa: BLE001 - scheduler boundary emits typed diagnostics
        scheduler_error = exc
    if scheduler_error is not None:
        while next_yield < len(ordered):
            yield None, _failed_scan_diagnostic(ordered[next_yield], scheduler_error)
            next_yield += 1


def _parse_kinds(raw: str) -> tuple[str, ...]:
    values = ALL_KINDS if raw.strip().lower() in {"", "all"} else tuple(
        item.strip().lower() for item in raw.split(",") if item.strip()
    )
    if not values:
        raise ValueError("--kinds must not be empty")
    unknown = tuple(item for item in values if item not in ALL_KINDS)
    if unknown:
        raise ValueError(f"unknown invariant kind(s): {', '.join(unknown)}")
    if len(set(values)) != len(values):
        raise ValueError("--kinds must not contain duplicates")
    return values


def _write_json_record(stream: TextIO, record: dict[str, object]) -> None:
    json.dump(record, stream, ensure_ascii=False, sort_keys=True)
    stream.write("\n")


def run(
    artifact_dir: Path,
    *,
    languages: Sequence[str] = (),
    reference_language: str | None = None,
    kinds: Sequence[str] = DEFAULT_KINDS,
    workers: int = 0,
    memory_budget_mib: int = DEFAULT_MEMORY_BUDGET_MIB,
    worker_memory_mib: int = DEFAULT_WORKER_MEMORY_MIB,
    max_tasks_per_worker: int = DEFAULT_MAX_TASKS_PER_WORKER,
    recursive: bool = True,
    include_text: bool = False,
    output: TextIO | None = None,
) -> LintSummary:
    """Run discovery, pair selection, and streaming scan for library callers."""

    if output is None:
        output = sys.stdout
    selected_languages = tuple(languages)
    effective = effective_workers(
        workers,
        memory_budget_mib=memory_budget_mib,
        worker_memory_mib=worker_memory_mib,
    )
    spec = InvariantSpec(name="parallel_lint", compare_kinds=tuple(kinds))
    discovery = discover_artifacts(artifact_dir, recursive=recursive)
    for diagnostic in discovery.diagnostics:
        _write_json_record(output, diagnostic.as_record())
    scoped_artifacts = (
        tuple(
            artifact
            for artifact in discovery.artifacts
            if not selected_languages or artifact.language in selected_languages
        )
    )
    available_languages = tuple(sorted({artifact.language for artifact in scoped_artifacts}))
    selection = select_pairs(
        discovery.artifacts,
        languages=selected_languages,
        reference_language=reference_language,
    )
    for diagnostic in selection.diagnostics:
        _write_json_record(output, diagnostic.as_record())
    findings_by_kind: Counter[str] = Counter()
    compared = 0
    left_only_addresses = 0
    right_only_addresses = 0
    findings_count = 0
    diagnostics_count = len(discovery.diagnostics) + len(selection.diagnostics)
    scanned = 0
    for result, diagnostic in _iter_scan_results(
        selection.pairs,
        spec=spec,
        workers=effective,
        max_tasks_per_worker=max_tasks_per_worker,
        include_text=include_text,
    ):
        if diagnostic is not None:
            _write_json_record(output, diagnostic.as_record())
            diagnostics_count += 1
            continue
        if result is None:
            continue
        scanned += 1
        compared += result.compared_addresses
        left_only_addresses += result.left_only_addresses
        right_only_addresses += result.right_only_addresses
        _write_json_record(output, result.as_record())
        for finding in result.findings:
            findings_count += 1
            findings_by_kind[finding.disagreement.kind] += 1
            _write_json_record(output, finding.as_record())
    summary = LintSummary(
        languages=available_languages,
        requested_languages=selected_languages,
        reference_language=reference_language,
        pairs_discovered=len(selection.pairs),
        pairs_scanned=scanned,
        compared_addresses=compared,
        left_only_addresses=left_only_addresses,
        right_only_addresses=right_only_addresses,
        findings=findings_count,
        findings_by_kind=tuple(sorted(findings_by_kind.items())),
        diagnostics=diagnostics_count,
        requested_workers=workers,
        effective_workers=effective,
    )
    return summary


def main(args: argparse.Namespace) -> None:
    try:
        languages = _normalize_languages(getattr(args, "languages", None))
        reference_raw = getattr(args, "reference_language", None)
        reference = (
            _language_tag(reference_raw, Path("<--reference-language>"))
            if reference_raw
            else None
        )
        if reference is not None and languages and reference not in languages:
            raise ValueError("--reference-language must be included in --languages")
        kinds = _parse_kinds(getattr(args, "kinds", "citation"))
        out_path = getattr(args, "out", None)
        summary_path = getattr(args, "summary_out", None)
        output: TextIO
        close_output = False
        if out_path:
            output = open(out_path, "w", encoding="utf-8")
            close_output = True
        else:
            output = sys.stdout
        try:
            summary = run(
                Path(args.artifact_dir),
                languages=languages,
                reference_language=reference,
                kinds=kinds,
                workers=int(getattr(args, "workers", 0)),
                memory_budget_mib=int(getattr(args, "memory_budget_mib", DEFAULT_MEMORY_BUDGET_MIB)),
                worker_memory_mib=int(getattr(args, "worker_memory_mib", DEFAULT_WORKER_MEMORY_MIB)),
                max_tasks_per_worker=int(
                    getattr(args, "max_tasks_per_worker", DEFAULT_MAX_TASKS_PER_WORKER)
                ),
                recursive=bool(getattr(args, "recursive", True)),
                include_text=bool(getattr(args, "include_text", False)),
                output=output,
            )
        finally:
            if close_output:
                output.close()
        if summary_path:
            Path(summary_path).write_text(
                json.dumps(summary.as_dict(), ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
        print(
            "parallel-lint: "
            f"{summary.pairs_scanned}/{summary.pairs_discovered} pairs, "
            f"{summary.findings} candidate findings, "
            f"{summary.diagnostics} diagnostics",
            file=sys.stderr,
        )
    except (OSError, ValueError) as exc:
        print(f"parallel-lint: error: {exc}", file=sys.stderr)
        raise SystemExit(2) from exc


__all__ = [
    "AddressPath",
    "ExpressionArtifact",
    "LintDiagnostic",
    "DiscoveryResult",
    "LintPair",
    "ParallelLintFinding",
    "PairScanResult",
    "PairSelection",
    "LintSummary",
    "discover_artifacts",
    "select_pairs",
    "scan_pair",
    "effective_workers",
    "run",
    "main",
]
