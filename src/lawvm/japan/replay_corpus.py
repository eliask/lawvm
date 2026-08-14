"""Manifest-driven corpus replay qualification for the Japan frontend.

The edge census identifies source/checkpoint strata, but it does not execute a
typed source-to-replay path.  This module owns the next, deliberately narrow
waist: a caller supplies an explicit case manifest (House manifestation,
pre-checkpoint revision and an exact clause quote), and the production dossier
path is run for every retained case.  The result is an evidence projection,
not an execution permit.

The manifest is intentionally explicit.  Selecting a row because it happened
to be easy to discover, or silently dropping a case whose source is missing,
would make the error rate meaningless.  Every supplied case therefore gets a
receipt, including expected source/selection failures and bounded case errors.
"""

from __future__ import annotations

from collections import Counter, OrderedDict
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
from typing import Literal, TextIO, cast

from lawvm.core.stage_result import Residual
from lawvm.japan.amendment_ast import JPAmendmentClause
from lawvm.japan.amendment_parser import parse_japanese_amendments
from lawvm.japan.house_text import parse_house_manifestation
from lawvm.japan.sources import JapanArchiveReader
from lawvm.japan.transition_census import (
    JPTransitionCensusStreamSummary,
    JPTransitionEdge,
    build_japan_transition_census,
    stream_japan_transition_census,
)

__all__ = [
    "JAPAN_REPLAY_CORPUS_RULE_ID",
    "JAPAN_REPLAY_MANIFEST_RULE_ID",
    "JPCorpusReplayCase",
    "JPReplayShard",
    "JPReplayManifestInput",
    "JPReplayManifestReport",
    "JPReplayCaseReceipt",
    "JPReplayCorpusReport",
    "JPReplayCorpusFileWriteReport",
    "build_japan_replay_case_manifest",
    "parse_japan_replay_manifest",
    "parse_japan_replay_cases",
    "JPReplayManifestFileScan",
    "JPReplayManifestFileWriteReport",
    "scan_japan_replay_manifest_file",
    "iter_japan_replay_manifest_file",
    "build_japan_replay_manifest_file",
]


JAPAN_REPLAY_CORPUS_RULE_ID = "japan.replay.corpus_account.v1"
JAPAN_REPLAY_MANIFEST_RULE_ID = "japan.replay.manifest_builder.v1"
JAPAN_REPLAY_MANIFEST_SCHEMA_VERSION = "lawvm.japan.replay_manifest.v1"
_ORIGINAL_TRANSITION_CENSUS_BUILDER = build_japan_transition_census
JPReplayCaseStatus = Literal[
    "clean",
    "partial",
    "blocked",
    "checkpoint_mismatch",
    "error",
]


@dataclass(frozen=True, slots=True)
class JPReplayShard:
    """Typed, deterministic partition of one replay-case manifest.

    Sharding is an orchestration aid only: each shard remains an incomplete
    evidence projection until all shard receipts are joined by ``case_id``.
    The ordinal is the manifest's case-array ordinal, never a legal identity.
    """

    index: int
    count: int
    partition: Literal["ordinal", "house_locator"] = "ordinal"

    def __post_init__(self) -> None:
        if type(self.index) is not int or type(self.count) is not int:
            raise TypeError("replay shard index/count must be integers")
        if self.count <= 0:
            raise ValueError("replay shard count must be positive")
        if self.index < 0 or self.index >= self.count:
            raise ValueError("replay shard index must be within shard count")
        if self.partition not in {"ordinal", "house_locator"}:
            raise ValueError("replay shard partition is unsupported")

    def owns(self, ordinal: int) -> bool:
        if type(ordinal) is not int or ordinal < 0:
            raise ValueError("manifest case ordinal must be a non-negative integer")
        return ordinal % self.count == self.index

    def owns_case(self, case: JPCorpusReplayCase, ordinal: int) -> bool:
        """Return ownership under the declared deterministic partition."""

        if not isinstance(case, JPCorpusReplayCase):
            raise TypeError("replay shard case must be JPCorpusReplayCase")
        if self.partition == "ordinal":
            return self.owns(ordinal)
        digest = hashlib.sha256(case.house_locator.encode("utf-8")).digest()
        return int.from_bytes(digest[:8], "big") % self.count == self.index


@dataclass(frozen=True, slots=True)
class JPCorpusReplayCase:
    """One exact, source-bound dossier invocation.

    ``old_text`` may be empty for a structural family.  The current dossier
    selector then remains conservative and emits a typed selection residual;
    the row is still retained in the corpus account instead of being omitted.
    """

    case_id: str
    house_locator: str
    revision_id: str
    old_text: str = ""
    expected_post_revision_id: str = ""
    clause_id: str = ""
    clause_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for name in ("case_id", "house_locator", "revision_id"):
            value = getattr(self, name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"{name} must be non-empty text")
        if type(self.old_text) is not str or type(self.expected_post_revision_id) is not str:
            raise TypeError("replay case text fields must be strings")
        if type(self.clause_id) is not str:
            raise TypeError("clause_id must be text")
        if type(self.clause_ids) is not tuple or any(
            type(item) is not str or not item.strip() for item in self.clause_ids
        ):
            raise TypeError("clause_ids must be a tuple of non-empty text")
        if len(set(self.clause_ids)) != len(self.clause_ids):
            raise ValueError("clause_ids must be unique")
        # Older manifests encoded the typed clause identity in case_id but did
        # not project a separate field.  Recover that identity at the JSON
        # compatibility seam; never choose among same-text clauses by order.
        if not self.clause_id and ":clause:" in self.case_id:
            _prefix, clause_id = self.case_id.rsplit(":clause:", 1)
            if clause_id.strip():
                object.__setattr__(self, "clause_id", clause_id)
        if not self.clause_ids and self.clause_id:
            object.__setattr__(self, "clause_ids", (self.clause_id,))
        elif self.clause_ids and not self.clause_id:
            object.__setattr__(self, "clause_id", self.clause_ids[0])

    def as_dict(self) -> dict[str, object]:
        return {
            "case_id": self.case_id,
            "house_locator": self.house_locator,
            "revision_id": self.revision_id,
            "old_text": self.old_text,
            "expected_post_revision_id": self.expected_post_revision_id,
            "clause_id": self.clause_id,
            "clause_ids": list(self.clause_ids),
        }


@dataclass(frozen=True, slots=True)
class JPReplayManifestFileScan:
    """Bounded-memory account for one JSON replay manifest file.

    The full manifest retains every residual row, so materialising it with
    ``json.loads`` makes the replay reader's memory use proportional to the
    evidence ledger rather than to the cases being executed.  This carrier
    keeps only typed scalar scope metadata, case/residual counts, and a digest
    over canonical residual rows.  The rows remain in the source artifact and
    are never treated as replay authority.
    """

    metadata: Mapping[str, object]
    top_level_kind: Literal["object", "list"]
    case_count: int
    residual_count: int
    residuals_present: bool
    residual_sha256: str
    total_case_count: int
    retained_case_count: int
    omitted_case_count: int
    source_scope_complete: bool
    scope_limit: int | None

    def __post_init__(self) -> None:
        if self.top_level_kind not in {"object", "list"}:
            raise ValueError("manifest scan top-level kind is invalid")
        for name in (
            "case_count",
            "residual_count",
            "total_case_count",
            "retained_case_count",
            "omitted_case_count",
        ):
            value = getattr(self, name)
            if type(value) is not int or value < 0:
                raise ValueError(f"manifest scan {name} must be non-negative")
        if self.total_case_count != self.case_count + self.omitted_case_count:
            raise ValueError("manifest scan case scope is not conserved")
        if self.retained_case_count != self.case_count:
            raise ValueError("manifest scan retained case count disagrees")
        if type(self.source_scope_complete) is not bool:
            raise TypeError("manifest scan source_scope_complete must be boolean")
        if type(self.residuals_present) is not bool:
            raise TypeError("manifest scan residuals_present must be boolean")
        if self.scope_limit is not None and (
            type(self.scope_limit) is not int or self.scope_limit <= 0
        ):
            raise ValueError("manifest scan scope_limit must be positive")
        if (
            type(self.residual_sha256) is not str
            or len(self.residual_sha256) != 64
            or any(character not in "0123456789abcdef" for character in self.residual_sha256)
        ):
            raise ValueError("manifest scan residual_sha256 must be lowercase hex")


@dataclass(frozen=True, slots=True)
class JPReplayManifestFileWriteReport:
    """Bounded-memory receipt for a staged manifest-file write."""

    output_path: Path
    total_case_count: int
    retained_case_count: int
    omitted_case_count: int
    scanned_edge_count: int
    candidate_edge_count: int
    unselected_edge_count: int
    census_total_edge_count: int
    census_omitted_edge_count: int
    residual_count: int
    residual_sha256: str
    accounting_complete: bool
    source_complete_case_scope: bool
    case_scope_limit: int | None = None
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.output_path, Path):
            raise TypeError("manifest write output_path must be Path")
        for name in (
            "total_case_count",
            "retained_case_count",
            "omitted_case_count",
            "scanned_edge_count",
            "candidate_edge_count",
            "unselected_edge_count",
            "census_total_edge_count",
            "census_omitted_edge_count",
            "residual_count",
        ):
            value = getattr(self, name)
            if type(value) is not int or value < 0:
                raise ValueError(f"manifest write {name} must be non-negative")
        if self.total_case_count != self.retained_case_count + self.omitted_case_count:
            raise ValueError("manifest write case account is not conserved")
        if self.scanned_edge_count != self.candidate_edge_count + self.unselected_edge_count:
            raise ValueError("manifest write edge account is not conserved")
        if self.census_total_edge_count != (
            self.scanned_edge_count + self.census_omitted_edge_count
        ):
            raise ValueError("manifest write census account is not conserved")
        if type(self.accounting_complete) is not bool:
            raise TypeError("manifest write accounting_complete must be boolean")
        if type(self.source_complete_case_scope) is not bool:
            raise TypeError("manifest write source_complete_case_scope must be boolean")
        if self.case_scope_limit is not None and (
            type(self.case_scope_limit) is not int or self.case_scope_limit <= 0
        ):
            raise ValueError("manifest write case_scope_limit must be positive")
        if (
            type(self.residual_sha256) is not str
            or len(self.residual_sha256) != 64
            or any(character not in "0123456789abcdef" for character in self.residual_sha256)
        ):
            raise ValueError("manifest write residual_sha256 must be lowercase hex")
        if self.replay_authorized:
            raise ValueError("manifest writes are evidence, not authority")

    def as_dict(self) -> dict[str, object]:
        return {
            "schema_version": JAPAN_REPLAY_MANIFEST_SCHEMA_VERSION,
            "rule_id": JAPAN_REPLAY_MANIFEST_RULE_ID,
            "output_path": str(self.output_path),
            "total_case_count": self.total_case_count,
            "retained_case_count": self.retained_case_count,
            "omitted_case_count": self.omitted_case_count,
            "case_scope_limit": self.case_scope_limit,
            "scanned_edge_count": self.scanned_edge_count,
            "candidate_edge_count": self.candidate_edge_count,
            "unselected_edge_count": self.unselected_edge_count,
            "census_total_edge_count": self.census_total_edge_count,
            "census_omitted_edge_count": self.census_omitted_edge_count,
            "residual_count": self.residual_count,
            "residual_sha256": self.residual_sha256,
            "accounting_complete": self.accounting_complete,
            "source_complete_case_scope": self.source_complete_case_scope,
            "replay_authorized": self.replay_authorized,
        }


class _IncrementalJSONReader:
    """Small stdlib-only incremental JSON reader for one top-level document."""

    _CHUNK_SIZE = 1024 * 1024
    _MAX_VALUE_BUFFER = 32 * 1024 * 1024

    def __init__(self, path: Path) -> None:
        self.path = path
        self._stream = path.open("r", encoding="utf-8")
        self._decoder = json.JSONDecoder()
        self._buffer = ""
        self._position = 0
        self._eof = False

    def __enter__(self) -> "_IncrementalJSONReader":
        return self

    def __exit__(self, exc_type: object, exc_value: object, traceback: object) -> None:
        self._stream.close()

    def _fill(self) -> None:
        if self._position:
            self._buffer = self._buffer[self._position :]
            self._position = 0
        if self._eof:
            return
        chunk = self._stream.read(self._CHUNK_SIZE)
        if chunk == "":
            self._eof = True
        else:
            self._buffer += chunk

    def _skip_whitespace(self) -> None:
        while True:
            while self._position < len(self._buffer) and self._buffer[
                self._position
            ].isspace():
                self._position += 1
            if self._position < len(self._buffer) or self._eof:
                return
            self._fill()

    def peek(self) -> str:
        self._skip_whitespace()
        if self._position >= len(self._buffer):
            raise ValueError("manifest JSON ended before a value")
        return self._buffer[self._position]

    def consume(self, expected: str) -> None:
        actual = self.peek()
        if actual != expected:
            raise ValueError(
                f"manifest JSON expected {expected!r}, observed {actual!r}"
            )
        self._position += 1

    def decode(self) -> object:
        self._skip_whitespace()
        while True:
            start = self._position
            try:
                value, end = self._decoder.raw_decode(self._buffer, start)
            except json.JSONDecodeError as exc:
                if self._eof:
                    raise ValueError(
                        f"manifest JSON value is malformed near offset {start}"
                    ) from exc
                if len(self._buffer) - start > self._MAX_VALUE_BUFFER:
                    raise ValueError(
                        "manifest JSON value exceeds the bounded streaming buffer"
                    ) from exc
                self._fill()
                continue
            self._position = end
            return value

    def ensure_eof(self) -> None:
        self._skip_whitespace()
        if self._position < len(self._buffer):
            raise ValueError("manifest JSON has trailing data")

    def array_values(self) -> Iterator[object]:
        self.consume("[")
        if self.peek() == "]":
            self._position += 1
            return
        while True:
            yield self.decode()
            delimiter = self.peek()
            self._position += 1
            if delimiter == "]":
                return
            if delimiter != ",":
                raise ValueError(
                    f"manifest JSON array expected ',' or ']', observed {delimiter!r}"
                )


_REPLAY_CASE_KEYS = {
    "case_id",
    "house_locator",
    "revision_id",
    "old_text",
    "expected_post_revision_id",
    "clause_id",
    "clause_ids",
}


def _replay_case_from_mapping(item: object, index: int) -> JPCorpusReplayCase:
    if not isinstance(item, Mapping):
        raise ValueError(f"replay case {index} must be a JSON object")
    row = cast(Mapping[str, object], item)
    extra = set(row) - _REPLAY_CASE_KEYS
    required = {"case_id", "house_locator", "revision_id"}
    missing = required - set(row)
    if extra or missing:
        raise ValueError(
            f"replay case {index} has invalid keys "
            f"(missing={sorted(missing)!r}, extra={sorted(extra)!r})"
        )
    values: dict[str, object] = {}
    for key in _REPLAY_CASE_KEYS:
        if key not in row:
            continue
        item_value = row[key]
        if key == "clause_ids":
            if not isinstance(item_value, list) or any(
                not isinstance(value, str) for value in item_value
            ):
                raise ValueError(f"replay case {index}.clause_ids must be a text list")
            values[key] = tuple(item_value)
            continue
        if not isinstance(item_value, str):
            raise ValueError(f"replay case {index}.{key} must be text")
        values[key] = item_value
    return _case_from_values(values)


def _case_from_values(values: Mapping[str, object]) -> JPCorpusReplayCase:
    """Construct the typed case after the JSON boundary validated each field."""

    return JPCorpusReplayCase(
        case_id=cast(str, values["case_id"]),
        house_locator=cast(str, values["house_locator"]),
        revision_id=cast(str, values["revision_id"]),
        old_text=cast(str, values.get("old_text", "")),
        expected_post_revision_id=cast(
            str, values.get("expected_post_revision_id", "")
        ),
        clause_id=cast(str, values.get("clause_id", "")),
        clause_ids=cast(tuple[str, ...], values.get("clause_ids", ())),
    )


def _validate_manifest_residual_row(item: object, index: int) -> None:
    if not isinstance(item, Mapping):
        raise ValueError(f"manifest residual {index} must be a JSON object")
    row = cast(Mapping[str, object], item)
    for key in ("kind", "reason"):
        value = row.get(key)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"manifest residual {index}.{key} must be non-empty text")
    for key in ("scope", "source_unit_id", "text"):
        value = row.get(key, "")
        if not isinstance(value, str):
            raise ValueError(f"manifest residual {index}.{key} must be text")
    blocking = row.get("blocking", True)
    if type(blocking) is not bool:
        raise ValueError(f"manifest residual {index}.blocking must be boolean")


def _canonical_manifest_row(value: object) -> bytes:
    return (
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        .encode("utf-8")
    )


def _scan_json_manifest_document(
    reader: _IncrementalJSONReader,
) -> tuple[
    Literal["object", "list"],
    dict[str, object],
    int,
    int,
    bool,
    str,
    set[str],
]:
    """Scan one document, retaining metadata but never arrays of cases/residuals."""

    top_level = reader.peek()
    metadata: dict[str, object] = {}
    case_count = 0
    residual_count = 0
    residuals_present = False
    residual_digest = hashlib.sha256()
    case_ids: set[str] = set()

    if top_level == "[":
        for index, item in enumerate(reader.array_values()):
            case = _replay_case_from_mapping(item, index)
            if case.case_id in case_ids:
                raise ValueError("replay case manifest contains duplicate case_id values")
            case_ids.add(case.case_id)
            case_count += 1
        return (
            "list",
            metadata,
            case_count,
            residual_count,
            residuals_present,
            residual_digest.hexdigest(),
            case_ids,
        )
    if top_level != "{":
        raise ValueError("Japan replay manifest must start with a JSON object or list")

    reader.consume("{")
    keys: set[str] = set()
    if reader.peek() == "}":
        reader.consume("}")
        return (
            "object",
            metadata,
            case_count,
            residual_count,
            residuals_present,
            residual_digest.hexdigest(),
            case_ids,
        )
    while True:
        key = reader.decode()
        if not isinstance(key, str):
            raise ValueError("manifest object keys must be text")
        if key in keys:
            raise ValueError(f"manifest contains duplicate top-level key {key!r}")
        keys.add(key)
        reader.consume(":")
        if key == "cases":
            for index, item in enumerate(reader.array_values()):
                case = _replay_case_from_mapping(item, index)
                if case.case_id in case_ids:
                    raise ValueError(
                        "replay case manifest contains duplicate case_id values"
                    )
                case_ids.add(case.case_id)
                case_count += 1
        elif key == "residuals":
            residuals_present = True
            for index, item in enumerate(reader.array_values()):
                _validate_manifest_residual_row(item, index)
                residual_digest.update(_canonical_manifest_row(item))
                residual_digest.update(b"\n")
                residual_count += 1
        else:
            metadata[key] = reader.decode()
        delimiter = reader.peek()
        reader.consume(delimiter)
        if delimiter == "}":
            return (
                "object",
                metadata,
                case_count,
                residual_count,
                residuals_present,
                residual_digest.hexdigest(),
                case_ids,
            )
        if delimiter != ",":
            raise ValueError(
                f"manifest object expected ',' or '}}', observed {delimiter!r}"
            )


def _validated_manifest_scope(
    metadata: Mapping[str, object],
    *,
    case_count: int,
    residual_count: int,
    residuals_present: bool,
    residual_sha256: str,
) -> tuple[int, int, int, bool, int | None]:
    declared_residual_count = metadata.get("residual_count")
    if declared_residual_count is not None:
        if type(declared_residual_count) is not int or declared_residual_count < 0:
            raise ValueError("replay manifest residual_count must be non-negative")
        if declared_residual_count != residual_count:
            raise ValueError(
                "replay manifest residual_count disagrees with streamed rows"
            )
    declared_digest = metadata.get("residual_sha256")
    if declared_digest is not None:
        if (
            type(declared_digest) is not str
            or len(declared_digest) != 64
            or any(character not in "0123456789abcdef" for character in declared_digest)
        ):
            raise ValueError("replay manifest residual_sha256 must be lowercase hex")
        if declared_digest != residual_sha256:
            raise ValueError(
                "replay manifest residual_sha256 disagrees with streamed rows"
            )
    total_case_count = _manifest_metadata_int(metadata, "total_case_count", case_count)
    omitted_case_count = _manifest_metadata_int(
        metadata, "omitted_case_count", total_case_count - case_count
    )
    retained_case_count = _manifest_metadata_int(
        metadata, "retained_case_count", case_count
    )
    if retained_case_count != case_count:
        raise ValueError("replay manifest retained_case_count disagrees with cases")
    source_scope_complete = metadata.get("source_complete_case_scope", False)
    if type(source_scope_complete) is not bool:
        raise ValueError("replay manifest source_complete_case_scope must be boolean")
    scope_limit = metadata.get("case_scope_limit")
    if scope_limit is not None and (
        type(scope_limit) is not int or scope_limit <= 0
    ):
        raise ValueError("replay manifest case_scope_limit must be positive")
    if source_scope_complete:
        if not residuals_present:
            raise ValueError(
                "source_complete_case_scope requires the builder residual list"
            )
        _validate_source_complete_builder_manifest(
            metadata,
            case_count=case_count,
            total_case_count=total_case_count,
            omitted_case_count=omitted_case_count,
            scope_limit=scope_limit,
            residual_count=residual_count,
        )
    return (
        total_case_count,
        retained_case_count,
        omitted_case_count,
        source_scope_complete,
        scope_limit,
    )


def scan_japan_replay_manifest_file(path: Path) -> JPReplayManifestFileScan:
    """Scan a manifest with bounded memory and validate its scope receipt."""

    try:
        with _IncrementalJSONReader(path) as reader:
            (
                top_level_kind,
                metadata,
                case_count,
                residual_count,
                residuals_present,
                digest,
                _ids,
            ) = (
                _scan_json_manifest_document(reader)
            )
            reader.ensure_eof()
    except (OSError, UnicodeDecodeError, UnicodeError, ValueError) as exc:
        raise ValueError(
            f"JAPAN_REPLAY_MANIFEST_STREAM_READ_FAILED: {path}: {str(exc)[:360]}"
        ) from exc
    (
        total_case_count,
        retained_case_count,
        omitted_case_count,
        source_scope_complete,
        scope_limit,
    ) = _validated_manifest_scope(
        metadata,
        case_count=case_count,
        residual_count=residual_count,
        residuals_present=residuals_present,
        residual_sha256=digest,
    )
    return JPReplayManifestFileScan(
        metadata=metadata,
        top_level_kind=top_level_kind,
        case_count=case_count,
        residual_count=residual_count,
        residuals_present=residuals_present,
        residual_sha256=digest,
        total_case_count=total_case_count,
        retained_case_count=retained_case_count,
        omitted_case_count=omitted_case_count,
        source_scope_complete=source_scope_complete,
        scope_limit=scope_limit,
    )


def iter_japan_replay_manifest_file(
    path: Path, *, validate_tail: bool = True
) -> Iterator[JPCorpusReplayCase]:
    """Yield case rows without retaining the residual ledger.

    ``scan_japan_replay_manifest_file`` is the authoritative full-document
    validation pass.  A replay caller that has already completed that pass may
    set ``validate_tail=False`` to stop after the case array; otherwise the
    default consumes the residual tail as a second integrity check.
    """

    try:
        with _IncrementalJSONReader(path) as reader:
            top_level = reader.peek()
            seen: set[str] = set()
            count = 0
            if top_level == "[":
                values = reader.array_values()
                for index, item in enumerate(values):
                    case = _replay_case_from_mapping(item, index)
                    if case.case_id in seen:
                        raise ValueError(
                            "replay case manifest contains duplicate case_id values"
                        )
                    seen.add(case.case_id)
                    count += 1
                    yield case
            elif top_level == "{":
                reader.consume("{")
                keys: set[str] = set()
                if reader.peek() != "}":
                    while True:
                        key = reader.decode()
                        if not isinstance(key, str):
                            raise ValueError("manifest object keys must be text")
                        if key in keys:
                            raise ValueError(
                                f"manifest contains duplicate top-level key {key!r}"
                            )
                        keys.add(key)
                        reader.consume(":")
                        if key == "cases":
                            for index, item in enumerate(reader.array_values()):
                                case = _replay_case_from_mapping(item, index)
                                if case.case_id in seen:
                                    raise ValueError(
                                        "replay case manifest contains duplicate case_id values"
                                    )
                                seen.add(case.case_id)
                                count += 1
                                yield case
                            if not validate_tail:
                                return
                        else:
                            # The first pass has already validated residual rows
                            # and scalar scope.  Decode and discard non-case
                            # values on this second, replay-only pass.
                            if key == "residuals":
                                for _item in reader.array_values():
                                    pass
                            else:
                                reader.decode()
                        delimiter = reader.peek()
                        reader.consume(delimiter)
                        if delimiter == "}":
                            break
                        if delimiter != ",":
                            raise ValueError(
                                "manifest object expected ',' or '}'"
                            )
            else:
                raise ValueError("Japan replay manifest must start with object or list")
            reader.ensure_eof()
            if count != len(seen):
                raise ValueError("manifest case identity account is not conserved")
    except (OSError, UnicodeDecodeError, UnicodeError, ValueError) as exc:
        raise ValueError(
            f"JAPAN_REPLAY_MANIFEST_STREAM_READ_FAILED: {path}: {str(exc)[:360]}"
        ) from exc


@dataclass(frozen=True, slots=True)
class JPReplayManifestInput:
    """Validated case manifest plus any conserved source-scope metadata."""

    cases: tuple[JPCorpusReplayCase, ...]
    total_case_count: int
    omitted_case_count: int = 0
    # A typed case list is an explicit selection unless the source-census
    # builder's receipt has proved completeness.  Keep the carrier fail-closed
    # even when a caller constructs it directly instead of crossing the JSON
    # boundary (which also defaults this bit to false).
    source_scope_complete: bool = False
    scope_limit: int | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "cases", tuple(self.cases))
        if not all(isinstance(item, JPCorpusReplayCase) for item in self.cases):
            raise TypeError("manifest cases must contain JPCorpusReplayCase values")
        if len({item.case_id for item in self.cases}) != len(self.cases):
            raise ValueError("manifest case IDs must be unique")
        for name in ("total_case_count", "omitted_case_count"):
            value = getattr(self, name)
            if type(value) is not int or value < 0:
                raise ValueError(f"{name} must be a non-negative integer")
        if self.total_case_count != len(self.cases) + self.omitted_case_count:
            raise ValueError("manifest case scope is not conserved")
        if type(self.source_scope_complete) is not bool:
            raise TypeError("source_scope_complete must be boolean")
        if self.scope_limit is not None and (
            type(self.scope_limit) is not int or self.scope_limit <= 0
        ):
            raise ValueError("scope_limit must be positive when supplied")


@dataclass(frozen=True, slots=True)
class JPReplayManifestReport:
    """Deterministic source-to-case manifest construction account.

    Non-qualifying edges are retained as residuals rather than silently
    disappearing from the denominator.  ``accounting_complete`` means every
    edge in the scanned census was either expanded into at least one exact
    quote case or received a typed residual; it does *not* mean every edge is
    replayable.
    """

    cases: tuple[JPCorpusReplayCase, ...]
    total_case_count: int
    scanned_edge_count: int
    candidate_edge_count: int
    unselected_edge_count: int
    census_total_edge_count: int
    census_omitted_edge_count: int
    residuals: tuple[Residual, ...]
    case_scope_limit: int | None = None
    rule_id: str = JAPAN_REPLAY_MANIFEST_RULE_ID
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "cases", tuple(self.cases))
        if not all(isinstance(item, JPCorpusReplayCase) for item in self.cases):
            raise TypeError("cases must contain JPCorpusReplayCase values")
        if len({item.case_id for item in self.cases}) != len(self.cases):
            raise ValueError("manifest case IDs must be unique")
        object.__setattr__(self, "residuals", tuple(self.residuals))
        if not all(isinstance(item, Residual) for item in self.residuals):
            raise TypeError("manifest residuals must contain Residual values")
        for name in (
            "total_case_count",
            "scanned_edge_count",
            "candidate_edge_count",
            "unselected_edge_count",
            "census_total_edge_count",
            "census_omitted_edge_count",
        ):
            value = getattr(self, name)
            if type(value) is not int or value < 0:
                raise ValueError(f"{name} must be a non-negative integer")
        if self.scanned_edge_count != (
            self.candidate_edge_count + self.unselected_edge_count
        ):
            raise ValueError("manifest edge account is not conserved")
        if self.total_case_count < len(self.cases):
            raise ValueError("total_case_count cannot be smaller than retained cases")
        if self.census_total_edge_count != (
            self.scanned_edge_count + self.census_omitted_edge_count
        ):
            raise ValueError("census edge scope is not conserved")
        if self.candidate_edge_count > self.total_case_count:
            raise ValueError("candidate edge count exceeds generated cases")
        if self.case_scope_limit is not None and (
            type(self.case_scope_limit) is not int or self.case_scope_limit <= 0
        ):
            raise ValueError("case_scope_limit must be positive when supplied")
        if self.rule_id != JAPAN_REPLAY_MANIFEST_RULE_ID:
            raise ValueError("rule_id is not caller-selectable")
        if self.replay_authorized:
            raise ValueError("manifest reports are evidence, not authority")

    @property
    def omitted_case_count(self) -> int:
        return self.total_case_count - len(self.cases)

    @property
    def accounting_complete(self) -> bool:
        return (
            self.scanned_edge_count
            == self.candidate_edge_count + self.unselected_edge_count
            and self.census_total_edge_count
            == self.scanned_edge_count + self.census_omitted_edge_count
            and len(self.residuals) >= self.unselected_edge_count
        )

    @property
    def source_complete_case_scope(self) -> bool:
        return (
            self.census_omitted_edge_count == 0
            and self.omitted_case_count == 0
            and self.case_scope_limit is None
            and self.accounting_complete
        )

    def as_dict(self) -> dict[str, object]:
        return {
            "schema_version": JAPAN_REPLAY_MANIFEST_SCHEMA_VERSION,
            "rule_id": self.rule_id,
            "cases": [item.as_dict() for item in self.cases],
            "total_case_count": self.total_case_count,
            "retained_case_count": len(self.cases),
            "omitted_case_count": self.omitted_case_count,
            "scanned_edge_count": self.scanned_edge_count,
            "candidate_edge_count": self.candidate_edge_count,
            "unselected_edge_count": self.unselected_edge_count,
            "census_total_edge_count": self.census_total_edge_count,
            "census_omitted_edge_count": self.census_omitted_edge_count,
            "case_scope_limit": self.case_scope_limit,
            "residuals": [
                {
                    "kind": item.kind,
                    "reason": item.reason,
                    "scope": item.scope,
                    "source_unit_id": item.source_unit_id,
                    "text": item.text,
                    "blocking": item.blocking,
                }
                for item in self.residuals
            ],
            "accounting_complete": self.accounting_complete,
            "source_complete_case_scope": self.source_complete_case_scope,
            "replay_authorized": self.replay_authorized,
        }


@dataclass(frozen=True, slots=True)
class _HouseParseRecord:
    """Cache only typed House parse output; raw source roots are not retained."""

    clauses: tuple[JPAmendmentClause, ...] = ()
    residuals: tuple[Residual, ...] = ()
    parse_error: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "clauses", tuple(self.clauses))
        object.__setattr__(self, "residuals", tuple(self.residuals))
        if not all(isinstance(item, JPAmendmentClause) for item in self.clauses):
            raise TypeError("House parse cache clauses must be typed")
        if not all(isinstance(item, Residual) for item in self.residuals):
            raise TypeError("House parse cache residuals must be typed")
        if type(self.parse_error) is not str:
            raise TypeError("House parse cache parse_error must be text")


@dataclass(frozen=True, slots=True)
class _ManifestBuildSummary:
    total_case_count: int
    retained_case_count: int
    scanned_edge_count: int
    candidate_edge_count: int
    unselected_edge_count: int
    census_total_edge_count: int
    census_omitted_edge_count: int
    residual_count: int
    residual_sha256: str


def _manifest_residual_dict(item: Residual) -> dict[str, object]:
    return {
        "kind": item.kind,
        "reason": item.reason,
        "scope": item.scope,
        "source_unit_id": item.source_unit_id,
        "text": item.text,
        "blocking": item.blocking,
    }


def _stream_replay_transition_census(
    archive: JapanArchiveReader,
    *,
    max_edges: int | None,
    emit_edge: Callable[[JPTransitionEdge], None],
) -> JPTransitionCensusStreamSummary:
    """Use the bounded census walker, retaining a legacy test seam.

    Older unit tests replace ``build_japan_transition_census`` with a tiny
    synthetic object.  That adapter remains observation-only and is never the
    production path; the real builder uses the callback-based stream so edge
    rows do not accumulate in memory.
    """

    if build_japan_transition_census is not _ORIGINAL_TRANSITION_CENSUS_BUILDER:
        census = build_japan_transition_census(archive, max_edges=max_edges)
        for edge in census.edges:
            emit_edge(edge)
        return JPTransitionCensusStreamSummary(
            history_count=0,
            revision_row_count=0,
            malformed_history_count=0,
            malformed_house_record_count=0,
            scope_cap=max_edges,
            emitted_edge_count=len(census.edges),
            total_edge_count=census.total_edge_count,
            omitted_edge_count=census.omitted_edge_count,
            residuals=tuple(census.residuals),
        )
    return stream_japan_transition_census(
        archive,
        max_edges=max_edges,
        emit_edge=emit_edge,
    )


def _build_japan_replay_manifest_rows(
    archive: JapanArchiveReader,
    *,
    max_edges: int | None,
    max_cases: int | None,
    emit_case: Callable[[JPCorpusReplayCase], None],
    emit_residual: Callable[[Residual], None],
) -> _ManifestBuildSummary:
    """Walk the conserved census once and emit cases/residuals to a sink.

    The walker deliberately owns no output collection.  The legacy report
    builder can collect rows for small tests, while the production writer sends
    them directly to staged JSON arrays.  The edge census itself is callback-
    streamed, so the full archive does not retain tens of thousands of rich
    ``JPTransitionEdge`` objects at once.
    """

    if max_edges is not None and max_edges <= 0:
        raise ValueError("max_edges must be positive when supplied")
    if max_cases is not None and max_cases <= 0:
        raise ValueError("max_cases must be positive when supplied")
    residual_digest = hashlib.sha256()
    residual_count = 0

    def record_residual(item: Residual) -> None:
        nonlocal residual_count
        emit_residual(item)
        residual_digest.update(_canonical_manifest_row(_manifest_residual_dict(item)))
        residual_digest.update(b"\n")
        residual_count += 1

    total_case_count = 0
    retained_case_count = 0
    candidate_edges = 0
    unselected_edges = 0
    # House parse output is typed evidence, but retaining every parsed Act
    # across a 41k-edge census recreates the source-root memory leak in a less
    # obvious form.  Keep a bounded identity-keyed LRU; repeated edges still
    # reuse hot Acts, and eviction is an explicit source-root lifecycle seam.
    parsed_house_by_locator: OrderedDict[str, _HouseParseRecord] = OrderedDict()
    seen_case_ids: set[str] = set()

    def process_edge(edge: JPTransitionEdge) -> None:
        nonlocal total_case_count, retained_case_count, candidate_edges, unselected_edges
        if edge.pre_revision_id is None:
            unselected_edges += 1
            record_residual(
                _manifest_residual(
                    edge.edge_id,
                    "japan_replay_manifest_predecessor_missing",
                    "an exact-quote case requires an explicit predecessor revision",
                )
            )
            return
        house_manifestations = tuple(
            item
            for item in edge.source_bundle.manifestations
            if item.role == "house_enacted_act_text"
        )
        if len(house_manifestations) != 1:
            unselected_edges += 1
            record_residual(
                _manifest_residual(
                    edge.edge_id,
                    "japan_replay_manifest_house_source_ambiguous",
                    (
                        "expected exactly one House enacted-text manifestation; "
                        f"observed {len(house_manifestations)}"
                    ),
                )
            )
            return
        house = house_manifestations[0]
        raw = archive.get(house.locator)
        if raw is None:
            unselected_edges += 1
            record_residual(
                _manifest_residual(
                    edge.edge_id,
                    "japan_replay_manifest_house_source_missing",
                    "the edge named a House text locator whose bytes are unavailable",
                    source_unit_id=house.locator,
                )
            )
            return
        parsed_record = parsed_house_by_locator.pop(house.locator, None)
        if parsed_record is None:
            try:
                manifestation = parse_house_manifestation(
                    raw,
                    locator=house.locator,
                    artifact_id=house.locator,
                )
                parsed = parse_japanese_amendments(manifestation)
                parsed_record = _HouseParseRecord(
                    clauses=parsed.value.clauses,
                    residuals=parsed.residuals,
                )
            except (UnicodeError, TypeError, ValueError) as exc:
                parsed_record = _HouseParseRecord(
                    parse_error=f"{type(exc).__name__}: {exc}"[:400]
                )
            for item in parsed_record.residuals:
                record_residual(item)
        parsed_house_by_locator[house.locator] = parsed_record
        while len(parsed_house_by_locator) > 64:
            parsed_house_by_locator.popitem(last=False)
        if parsed_record.parse_error:
            unselected_edges += 1
            record_residual(
                _manifest_residual(
                    edge.edge_id,
                    "japan_replay_manifest_house_parse_unresolved",
                    "canonical House parsing failed while building the case manifest",
                    source_unit_id=house.locator,
                    text=parsed_record.parse_error,
                )
            )
            return
        exact_quotes = tuple(
            clause
            for clause in parsed_record.clauses
            if clause.family == "exact_quote" and clause.old_text.text
        )
        if not exact_quotes:
            unselected_edges += 1
            residual_text = " | ".join(
                item.text for item in parsed_record.residuals if item.text
            )
            record_residual(
                _manifest_residual(
                    edge.edge_id,
                    "japan_replay_manifest_no_exact_quote_candidate",
                    "the canonical parser owned no non-empty exact-quote clause",
                    source_unit_id=house.locator,
                    text=(residual_text or house.locator)[:400],
                )
            )
            return
        # One House Act manifestation can amend many target works.  Scope
        # cases by the edge's typed target-work identity before admitting an
        # exact quote; otherwise every clause in a multi-work Act is replayed
        # against the wrong statute (payload-smuggling across edges).
        edge_target_law_num = edge.target_law_num
        scoped_quotes = (
            exact_quotes
            if not edge_target_law_num
            else tuple(
                clause
                for clause in exact_quotes
                if clause.target_work is not None
                and _normalise_law_number(clause.target_work.law_number)
                == _normalise_law_number(edge_target_law_num)
            )
        )
        for clause in exact_quotes:
            if clause in scoped_quotes:
                continue
            record_residual(
                _manifest_residual(
                    f"{edge.edge_id}:clause:{clause.clause_id}",
                    "japan_replay_manifest_target_work_mismatch",
                    (
                        "the House clause is not scoped to the edge target work; "
                        "it remains evidence but cannot enter this replay case"
                    ),
                    source_unit_id=clause.source_unit_id,
                    text=(
                        f"edge_target={edge_target_law_num}; "
                        f"clause_target={clause.target_work.law_number if clause.target_work else ''}"
                    ),
                )
            )
        if not scoped_quotes:
            unselected_edges += 1
            record_residual(
                _manifest_residual(
                    edge.edge_id,
                    "japan_replay_manifest_target_scope_unresolved",
                    "the edge has no parser-owned exact quote scoped to its target work",
                    source_unit_id=house.locator,
                    text=f"target_law_num={edge_target_law_num}",
                )
            )
            return
        candidate_edges += 1
        case = JPCorpusReplayCase(
            case_id=f"{edge.edge_id}:clauses",
            house_locator=house.locator,
            revision_id=edge.pre_revision_id,
            old_text=scoped_quotes[0].old_text.text,
            expected_post_revision_id=edge.post_revision_id,
            clause_ids=tuple(item.clause_id for item in scoped_quotes),
        )
        if case.case_id in seen_case_ids:
            raise ValueError(
                "JAPAN_REPLAY_MANIFEST_DUPLICATE_CASE_ID: " + case.case_id
            )
        seen_case_ids.add(case.case_id)
        total_case_count += 1
        if max_cases is None or retained_case_count < max_cases:
            emit_case(case)
            retained_case_count += 1

    census = _stream_replay_transition_census(
        archive,
        max_edges=max_edges,
        emit_edge=process_edge,
    )
    for item in census.residuals:
        record_residual(item)

    return _ManifestBuildSummary(
        total_case_count=total_case_count,
        retained_case_count=retained_case_count,
        scanned_edge_count=census.emitted_edge_count,
        candidate_edge_count=candidate_edges,
        unselected_edge_count=unselected_edges,
        census_total_edge_count=census.total_edge_count,
        census_omitted_edge_count=census.omitted_edge_count,
        residual_count=residual_count,
        residual_sha256=residual_digest.hexdigest(),
    )


def build_japan_replay_case_manifest(
    archive: JapanArchiveReader,
    *,
    max_edges: int | None = None,
    max_cases: int | None = None,
) -> JPReplayManifestReport:
    """Expand archived edge/source evidence into an in-memory report.

    This compatibility/reporting path is intended for bounded scopes and
    tests.  Production full-corpus output should use
    :func:`build_japan_replay_manifest_file`, which stages arrays on disk.
    """

    cases: list[JPCorpusReplayCase] = []
    residuals: list[Residual] = []
    summary = _build_japan_replay_manifest_rows(
        archive,
        max_edges=max_edges,
        max_cases=max_cases,
        emit_case=cases.append,
        emit_residual=residuals.append,
    )
    return JPReplayManifestReport(
        cases=tuple(cases),
        total_case_count=summary.total_case_count,
        scanned_edge_count=summary.scanned_edge_count,
        candidate_edge_count=summary.candidate_edge_count,
        unselected_edge_count=summary.unselected_edge_count,
        census_total_edge_count=summary.census_total_edge_count,
        census_omitted_edge_count=summary.census_omitted_edge_count,
        residuals=tuple(residuals),
        case_scope_limit=max_cases,
    )


class _JSONArrayWriter:
    """Write one JSON array incrementally without retaining its rows."""

    def __init__(self, stream: TextIO) -> None:
        self._stream = stream
        self._first = True
        self._closed = False
        stream.write("[")

    def write(self, value: object) -> None:
        if self._closed:
            raise ValueError("JSON array writer is already closed")
        if not self._first:
            self._stream.write(",")
        self._stream.write(
            json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        )
        self._first = False

    def close(self) -> None:
        if self._closed:
            return
        self._stream.write("]")
        self._stream.flush()
        self._closed = True


def _write_manifest_field(
    stream: TextIO,
    key: str,
    value: object,
    *,
    first: bool,
) -> bool:
    if not first:
        stream.write(",")
    stream.write(json.dumps(key, ensure_ascii=False, separators=(",", ":")))
    stream.write(":")
    stream.write(json.dumps(value, ensure_ascii=False, separators=(",", ":")))
    return False


def _copy_json_array(source_path: Path, destination: TextIO) -> None:
    with source_path.open("r", encoding="utf-8") as source:
        shutil.copyfileobj(source, destination, length=1024 * 1024)


def build_japan_replay_manifest_file(
    archive: JapanArchiveReader,
    output_path: Path,
    *,
    max_edges: int | None = None,
    max_cases: int | None = None,
) -> JPReplayManifestFileWriteReport:
    """Write a conserved replay manifest with bounded heap memory.

    Cases and residuals are staged as JSON arrays on disk while the source
    census is walked.  The final object is assembled only after all scalar
    counts and the residual digest are known, then atomically renamed into
    place.  No caller-provided flag grants replay authority.
    """

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix=".japan-replay-manifest-", dir=str(output_path.parent)
    ) as staging_dir:
        staging_root = Path(staging_dir)
        cases_path = staging_root / "cases.json"
        residuals_path = staging_root / "residuals.json"
        with (
            cases_path.open("w", encoding="utf-8") as cases_stream,
            residuals_path.open("w", encoding="utf-8") as residuals_stream,
        ):
            cases_writer = _JSONArrayWriter(cases_stream)
            residuals_writer = _JSONArrayWriter(residuals_stream)
            try:
                summary = _build_japan_replay_manifest_rows(
                    archive,
                    max_edges=max_edges,
                    max_cases=max_cases,
                    emit_case=lambda item: cases_writer.write(item.as_dict()),
                    emit_residual=lambda item: residuals_writer.write(
                        _manifest_residual_dict(item)
                    ),
                )
            finally:
                cases_writer.close()
                residuals_writer.close()

        omitted_case_count = summary.total_case_count - summary.retained_case_count
        accounting_complete = (
            summary.scanned_edge_count
            == summary.candidate_edge_count + summary.unselected_edge_count
            and summary.census_total_edge_count
            == summary.scanned_edge_count + summary.census_omitted_edge_count
            and summary.residual_count >= summary.unselected_edge_count
        )
        source_scope_complete = (
            accounting_complete
            and summary.census_omitted_edge_count == 0
            and omitted_case_count == 0
            and max_cases is None
        )
        temporary_output = staging_root / "manifest.json"
        with temporary_output.open("w", encoding="utf-8") as output:
            output.write("{")
            first = True
            scalar_fields = (
                ("schema_version", JAPAN_REPLAY_MANIFEST_SCHEMA_VERSION),
                ("rule_id", JAPAN_REPLAY_MANIFEST_RULE_ID),
                ("total_case_count", summary.total_case_count),
                ("retained_case_count", summary.retained_case_count),
                ("omitted_case_count", omitted_case_count),
                ("case_scope_limit", max_cases),
                ("scanned_edge_count", summary.scanned_edge_count),
                ("candidate_edge_count", summary.candidate_edge_count),
                ("unselected_edge_count", summary.unselected_edge_count),
                ("census_total_edge_count", summary.census_total_edge_count),
                ("census_omitted_edge_count", summary.census_omitted_edge_count),
                ("residual_count", summary.residual_count),
                ("residual_sha256", summary.residual_sha256),
            )
            for key, value in scalar_fields:
                first = _write_manifest_field(output, key, value, first=first)
            if not first:
                output.write(",")
            output.write('"cases":')
            _copy_json_array(cases_path, output)
            output.write(',"residuals":')
            _copy_json_array(residuals_path, output)
            output.write(",\"accounting_complete\":")
            output.write(json.dumps(accounting_complete))
            output.write(",\"source_complete_case_scope\":")
            output.write(json.dumps(source_scope_complete))
            output.write(',"replay_authorized":false}')
            output.write("\n")
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary_output, output_path)

    return JPReplayManifestFileWriteReport(
        output_path=output_path,
        total_case_count=summary.total_case_count,
        retained_case_count=summary.retained_case_count,
        omitted_case_count=omitted_case_count,
        scanned_edge_count=summary.scanned_edge_count,
        candidate_edge_count=summary.candidate_edge_count,
        unselected_edge_count=summary.unselected_edge_count,
        census_total_edge_count=summary.census_total_edge_count,
        census_omitted_edge_count=summary.census_omitted_edge_count,
        residual_count=summary.residual_count,
        residual_sha256=summary.residual_sha256,
        accounting_complete=accounting_complete,
        source_complete_case_scope=source_scope_complete,
        case_scope_limit=max_cases,
    )


def _normalise_law_number(value: str) -> str:
    """Normalize only transport whitespace in a typed Japanese work number."""

    return value.replace(" ", "").replace("\u3000", "")


def _manifest_residual(
    edge_id: str,
    kind: str,
    reason: str,
    *,
    source_unit_id: str = "",
    text: str = "",
) -> Residual:
    return Residual(
        kind=kind,
        reason=reason,
        scope=edge_id,
        source_unit_id=source_unit_id,
        text=text[:400],
        blocking=True,
    )


@dataclass(frozen=True, slots=True)
class JPReplayCaseReceipt:
    """Outcome for one retained case; no status carries replay authority."""

    case: JPCorpusReplayCase
    status: JPReplayCaseStatus
    residual_kinds: tuple[str, ...] = ()
    detail: str = ""
    replay_applied: bool = False
    source_replay_valid: bool = False
    checkpoint_agreement: bool | None = None
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.case, JPCorpusReplayCase):
            raise TypeError("receipt.case must be JPCorpusReplayCase")
        if self.status not in {
            "clean",
            "partial",
            "blocked",
            "checkpoint_mismatch",
            "error",
        }:
            raise ValueError("invalid replay case status")
        object.__setattr__(self, "residual_kinds", tuple(self.residual_kinds))
        if any(type(item) is not str or not item.strip() for item in self.residual_kinds):
            raise TypeError("residual_kinds must contain non-empty text")
        if type(self.detail) is not str:
            raise TypeError("detail must be text")
        for name in ("replay_applied", "source_replay_valid", "replay_authorized"):
            if type(getattr(self, name)) is not bool:
                raise TypeError(f"{name} must be boolean")
        if self.replay_authorized:
            raise ValueError("corpus replay receipts are evidence, not authority")
        if self.checkpoint_agreement is not None and type(self.checkpoint_agreement) is not bool:
            raise TypeError("checkpoint_agreement must be bool or None")

    def as_dict(self) -> dict[str, object]:
        return {
            **self.case.as_dict(),
            "status": self.status,
            "residual_kinds": list(self.residual_kinds),
            "detail": self.detail,
            "replay_applied": self.replay_applied,
            "source_replay_valid": self.source_replay_valid,
            "checkpoint_agreement": self.checkpoint_agreement,
            "replay_authorized": self.replay_authorized,
        }


def _validate_replay_shard_fields(
    shard_index: int | None,
    shard_count: int | None,
    shard_partition: str | None,
) -> None:
    """Validate the optional report projection for one deterministic shard."""

    if shard_index is None and shard_count is None and shard_partition is None:
        return
    if shard_index is None or shard_count is None or shard_partition is None:
        raise ValueError(
            "replay shard index, count and partition must be supplied together"
        )
    if shard_partition not in {"ordinal", "house_locator"}:
        raise ValueError("replay shard partition is unsupported")
    JPReplayShard(
        shard_index,
        shard_count,
        cast(Literal["ordinal", "house_locator"], shard_partition),
    )


@dataclass(frozen=True, slots=True)
class JPReplayCorpusReport:
    """Conserved account over the supplied replay-case manifest."""

    scope_label: str
    receipts: tuple[JPReplayCaseReceipt, ...]
    total_case_count: int
    omitted_case_count: int = 0
    scope_limit: int | None = None
    source_scope_complete: bool = True
    rule_id: str = JAPAN_REPLAY_CORPUS_RULE_ID
    replay_authorized: bool = False
    shard_index: int | None = None
    shard_count: int | None = None
    shard_partition: str | None = None

    def __post_init__(self) -> None:
        if type(self.scope_label) is not str or not self.scope_label.strip():
            raise ValueError("scope_label must be non-empty text")
        object.__setattr__(self, "receipts", tuple(self.receipts))
        if not all(isinstance(item, JPReplayCaseReceipt) for item in self.receipts):
            raise TypeError("receipts must contain JPReplayCaseReceipt values")
        if len({item.case.case_id for item in self.receipts}) != len(self.receipts):
            raise ValueError("replay case IDs must be unique")
        for name in ("total_case_count", "omitted_case_count"):
            value = getattr(self, name)
            if type(value) is not int or value < 0:
                raise ValueError(f"{name} must be a non-negative integer")
        if self.total_case_count != len(self.receipts) + self.omitted_case_count:
            raise ValueError("replay corpus account does not conserve omitted cases")
        if self.scope_limit is not None and (
            type(self.scope_limit) is not int or self.scope_limit <= 0
        ):
            raise ValueError("scope_limit must be positive when supplied")
        if type(self.source_scope_complete) is not bool:
            raise TypeError("source_scope_complete must be boolean")
        if self.rule_id != JAPAN_REPLAY_CORPUS_RULE_ID:
            raise ValueError("rule_id is not caller-selectable")
        if self.replay_authorized:
            raise ValueError("corpus replay reports are evidence, not authority")
        _validate_replay_shard_fields(
            self.shard_index, self.shard_count, self.shard_partition
        )

    @property
    def status_counts(self) -> dict[str, int]:
        return dict(Counter(item.status for item in self.receipts))

    @property
    def residual_counts(self) -> dict[str, int]:
        counts: Counter[str] = Counter()
        for receipt in self.receipts:
            counts.update(receipt.residual_kinds)
        return dict(counts)

    @property
    def clean_count(self) -> int:
        return sum(item.status == "clean" for item in self.receipts)

    @property
    def nonclean_count(self) -> int:
        return len(self.receipts) - self.clean_count

    @property
    def replay_error_rate(self) -> float | None:
        """Non-clean retained cases divided by retained cases.

        The denominator is the explicit case manifest, not an inferred subset.
        A zero value is meaningful only when ``scope_complete`` is true.
        """

        if not self.receipts:
            return None
        return self.nonclean_count / len(self.receipts)

    @property
    def scope_complete(self) -> bool:
        return self.omitted_case_count == 0 and self.source_scope_complete

    @property
    def zero_error_rate(self) -> bool:
        return self.scope_complete and bool(self.receipts) and self.nonclean_count == 0

    def as_dict(self) -> dict[str, object]:
        return {
            "schema_version": "lawvm.japan.replay_corpus.v1",
            "rule_id": self.rule_id,
            "scope_label": self.scope_label,
            "total_case_count": self.total_case_count,
            "retained_case_count": len(self.receipts),
            "omitted_case_count": self.omitted_case_count,
            "scope_limit": self.scope_limit,
            "source_scope_complete": self.source_scope_complete,
            "scope_complete": self.scope_complete,
            "status_counts": self.status_counts,
            "clean_count": self.clean_count,
            "nonclean_count": self.nonclean_count,
            "replay_error_rate": self.replay_error_rate,
            "zero_error_rate": self.zero_error_rate,
            "residual_counts": self.residual_counts,
            "replay_authorized": self.replay_authorized,
            "shard_index": self.shard_index,
            "shard_count": self.shard_count,
            "shard_partition": self.shard_partition,
            "receipts": [item.as_dict() for item in self.receipts],
        }


@dataclass(frozen=True, slots=True)
class JPReplayCorpusFileWriteReport:
    """Scalar receipt for a disk-streamed corpus replay result.

    A full source-complete manifest can contain tens of thousands of cases.
    Keeping the per-case receipts in this carrier would recreate the memory
    failure that the streaming manifest reader avoids, so the receipts stay in
    the atomically-written JSON artifact and this value carries only their
    conserved counts and canonical digest.
    """

    output_path: Path
    scope_label: str
    total_case_count: int
    retained_case_count: int
    omitted_case_count: int
    scope_limit: int | None
    source_scope_complete: bool
    status_counts: tuple[tuple[str, int], ...]
    clean_count: int
    nonclean_count: int
    residual_counts: tuple[tuple[str, int], ...]
    receipt_count: int
    receipt_sha256: str
    manifest_residual_sha256: str
    replay_authorized: bool = False
    shard_index: int | None = None
    shard_count: int | None = None
    shard_partition: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.output_path, Path):
            raise TypeError("replay write output_path must be Path")
        if type(self.scope_label) is not str or not self.scope_label.strip():
            raise ValueError("scope_label must be non-empty text")
        for name in (
            "total_case_count",
            "retained_case_count",
            "omitted_case_count",
            "clean_count",
            "nonclean_count",
            "receipt_count",
        ):
            value = getattr(self, name)
            if type(value) is not int or value < 0:
                raise ValueError(f"replay write {name} must be non-negative")
        if self.total_case_count != self.retained_case_count + self.omitted_case_count:
            raise ValueError("replay write case account is not conserved")
        if self.retained_case_count != self.receipt_count:
            raise ValueError("replay write receipt count disagrees with retained cases")
        if self.clean_count + self.nonclean_count != self.receipt_count:
            raise ValueError("replay write status account is not conserved")
        if self.scope_limit is not None and (
            type(self.scope_limit) is not int or self.scope_limit <= 0
        ):
            raise ValueError("scope_limit must be positive when supplied")
        if type(self.source_scope_complete) is not bool:
            raise TypeError("source_scope_complete must be boolean")
        object.__setattr__(self, "status_counts", tuple(self.status_counts))
        object.__setattr__(self, "residual_counts", tuple(self.residual_counts))
        valid_statuses = {
            "clean",
            "partial",
            "blocked",
            "checkpoint_mismatch",
            "error",
        }
        status_keys = [key for key, _value in self.status_counts]
        if len(set(status_keys)) != len(status_keys) or any(
            key not in valid_statuses for key in status_keys
        ):
            raise ValueError("replay write status_counts has invalid or duplicate keys")
        if any(type(key) is not str or not key.strip() for key, _value in self.residual_counts):
            raise ValueError("replay write residual_counts keys must be non-empty text")
        if len({key for key, _value in self.residual_counts}) != len(self.residual_counts):
            raise ValueError("replay write residual_counts has duplicate keys")
        for name, rows in (
            ("status_counts", self.status_counts),
            ("residual_counts", self.residual_counts),
        ):
            if any(type(key) is not str or type(value) is not int or value < 0 for key, value in rows):
                raise ValueError(f"replay write {name} must contain non-negative counts")
        if sum(value for _key, value in self.status_counts) != self.receipt_count:
            raise ValueError("replay write status_counts do not conserve receipts")
        for name in ("receipt_sha256", "manifest_residual_sha256"):
            value = getattr(self, name)
            if (
                type(value) is not str
                or len(value) != 64
                or any(character not in "0123456789abcdef" for character in value)
            ):
                raise ValueError(f"replay write {name} must be lowercase hex")
        if self.replay_authorized:
            raise ValueError("corpus replay writes are evidence, not authority")
        _validate_replay_shard_fields(
            self.shard_index, self.shard_count, self.shard_partition
        )

    @property
    def status_counts_dict(self) -> dict[str, int]:
        return dict(self.status_counts)

    @property
    def residual_counts_dict(self) -> dict[str, int]:
        return dict(self.residual_counts)

    @property
    def scope_complete(self) -> bool:
        return self.omitted_case_count == 0 and self.source_scope_complete

    @property
    def replay_error_rate(self) -> float | None:
        if not self.receipt_count:
            return None
        return self.nonclean_count / self.receipt_count

    @property
    def zero_error_rate(self) -> bool:
        return self.scope_complete and bool(self.receipt_count) and self.nonclean_count == 0

    def as_dict(self) -> dict[str, object]:
        return {
            "schema_version": "lawvm.japan.replay_corpus.v1",
            "rule_id": JAPAN_REPLAY_CORPUS_RULE_ID,
            "output_path": str(self.output_path),
            "scope_label": self.scope_label,
            "total_case_count": self.total_case_count,
            "retained_case_count": self.retained_case_count,
            "omitted_case_count": self.omitted_case_count,
            "scope_limit": self.scope_limit,
            "source_scope_complete": self.source_scope_complete,
            "scope_complete": self.scope_complete,
            "status_counts": self.status_counts_dict,
            "clean_count": self.clean_count,
            "nonclean_count": self.nonclean_count,
            "replay_error_rate": self.replay_error_rate,
            "zero_error_rate": self.zero_error_rate,
            "residual_counts": self.residual_counts_dict,
            "receipt_count": self.receipt_count,
            "receipt_sha256": self.receipt_sha256,
            "manifest_residual_sha256": self.manifest_residual_sha256,
            "replay_authorized": self.replay_authorized,
            "shard_index": self.shard_index,
            "shard_count": self.shard_count,
            "shard_partition": self.shard_partition,
        }


def parse_japan_replay_manifest(raw: object) -> JPReplayManifestInput:
    """Parse cases and conserve builder scope metadata at the JSON boundary.

    A bare list (or an object that omits ``source_complete_case_scope``) is an
    explicit case selection, not proof that the selection spans the corpus.
    Keeping that bit false prevents a hand-picked clean list from becoming a
    false zero-error completion claim; only the source census builder can emit
    the explicit completeness assertion.
    """

    value: object = raw
    metadata: Mapping[str, object] = {}
    if isinstance(value, Mapping):
        mapping = cast(Mapping[str, object], value)
        metadata = mapping
        value = mapping.get("cases")
    if not isinstance(value, list):
        raise ValueError("Japan replay case manifest must be a JSON list or {cases: [...]}")
    cases: list[JPCorpusReplayCase] = []
    for index, item in enumerate(value):
        if not isinstance(item, Mapping):
            raise ValueError(f"replay case {index} must be a JSON object")
        row = cast(Mapping[str, object], item)
        allowed = {
            "case_id",
            "house_locator",
            "revision_id",
            "old_text",
            "expected_post_revision_id",
            "clause_id",
            "clause_ids",
        }
        extra = set(row) - allowed
        required = {"case_id", "house_locator", "revision_id"}
        missing = required - set(row)
        if extra or missing:
            raise ValueError(
                f"replay case {index} has invalid keys "
                f"(missing={sorted(missing)!r}, extra={sorted(extra)!r})"
            )
        values: dict[str, object] = {}
        for key in allowed:
            if key not in row:
                continue
            item_value = row[key]
            if key == "clause_ids":
                if not isinstance(item_value, list) or any(
                    not isinstance(value, str) for value in item_value
                ):
                    raise ValueError(
                        f"replay case {index}.clause_ids must be a text list"
                    )
                values[key] = tuple(item_value)
                continue
            if not isinstance(item_value, str):
                raise ValueError(f"replay case {index}.{key} must be text")
            values[key] = item_value
        cases.append(_case_from_values(values))
    if len({item.case_id for item in cases}) != len(cases):
        raise ValueError("replay case manifest contains duplicate case_id values")
    total_case_count = _manifest_metadata_int(
        metadata, "total_case_count", len(cases)
    )
    omitted_case_count = _manifest_metadata_int(
        metadata, "omitted_case_count", total_case_count - len(cases)
    )
    retained_case_count = _manifest_metadata_int(
        metadata, "retained_case_count", len(cases)
    )
    if retained_case_count != len(cases):
        raise ValueError("replay manifest retained_case_count disagrees with cases")
    source_scope_complete = metadata.get("source_complete_case_scope", False)
    if type(source_scope_complete) is not bool:
        raise ValueError("replay manifest source_complete_case_scope must be boolean")
    scope_limit = metadata.get("case_scope_limit")
    if scope_limit is not None and (
        type(scope_limit) is not int or scope_limit <= 0
    ):
        raise ValueError("replay manifest case_scope_limit must be positive")
    if source_scope_complete:
        _validate_source_complete_builder_manifest(
            metadata,
            cases=cases,
            total_case_count=total_case_count,
            omitted_case_count=omitted_case_count,
            scope_limit=scope_limit,
        )
    return JPReplayManifestInput(
        cases=tuple(cases),
        total_case_count=total_case_count,
        omitted_case_count=omitted_case_count,
        source_scope_complete=source_scope_complete,
        scope_limit=scope_limit,
    )


def _validate_source_complete_builder_manifest(
    metadata: Mapping[str, object],
    *,
    cases: list[JPCorpusReplayCase] | None = None,
    case_count: int | None = None,
    total_case_count: int,
    omitted_case_count: int,
    scope_limit: int | None,
    residual_count: int | None = None,
) -> None:
    """Require the source-complete claim's builder/accounting receipt.

    ``source_complete_case_scope`` is a projection claim, not a caller-granted
    flag.  A hand-written mapping that merely sets it to ``true`` must not be
    able to promote a clean subset into a corpus-wide zero-error result.  The
    manifest builder's schema/rule and its conserved edge account are the
    minimum machine-checkable provenance at this JSON boundary.
    """

    if metadata.get("schema_version") != JAPAN_REPLAY_MANIFEST_SCHEMA_VERSION:
        raise ValueError(
            "source_complete_case_scope requires the replay manifest builder schema"
        )
    if metadata.get("rule_id") != JAPAN_REPLAY_MANIFEST_RULE_ID:
        raise ValueError(
            "source_complete_case_scope requires the replay manifest builder rule"
        )
    if metadata.get("accounting_complete") is not True:
        raise ValueError(
            "source_complete_case_scope requires accounting_complete=true"
        )
    if scope_limit is not None:
        raise ValueError(
            "source_complete_case_scope cannot be asserted on a capped manifest"
        )
    required_counts = (
        "scanned_edge_count",
        "candidate_edge_count",
        "unselected_edge_count",
        "census_total_edge_count",
        "census_omitted_edge_count",
    )
    counts: dict[str, int] = {}
    for key in required_counts:
        value = metadata.get(key)
        if type(value) is not int or value < 0:
            raise ValueError(
                "source_complete_case_scope requires non-negative builder "
                f"count {key}"
            )
        counts[key] = value
    if counts["scanned_edge_count"] != (
        counts["candidate_edge_count"] + counts["unselected_edge_count"]
    ):
        raise ValueError("source-complete replay manifest edge account is not conserved")
    if counts["census_total_edge_count"] != (
        counts["scanned_edge_count"] + counts["census_omitted_edge_count"]
    ):
        raise ValueError("source-complete replay manifest census account is not conserved")
    if counts["census_omitted_edge_count"] != 0:
        raise ValueError(
            "source_complete_case_scope requires an uncapped source census"
        )
    if cases is not None and case_count is not None:
        raise ValueError("source-complete validation received duplicate case accounts")
    observed_case_count = len(cases) if cases is not None else case_count
    if observed_case_count is None:
        raise ValueError("source-complete validation requires a case account")
    if omitted_case_count != 0 or total_case_count != observed_case_count:
        raise ValueError(
            "source_complete_case_scope requires every generated case to be retained"
        )
    if counts["candidate_edge_count"] > total_case_count:
        raise ValueError("source-complete replay manifest candidate count exceeds cases")
    residuals = metadata.get("residuals")
    if residuals is not None and not isinstance(residuals, list):
        raise ValueError("source_complete_case_scope builder residuals must be a list")
    observed_residual_count = (
        len(residuals)
        if isinstance(residuals, list)
        else residual_count
    )
    if observed_residual_count is None:
        raise ValueError(
            "source_complete_case_scope requires a builder residual list or stream count"
        )
    if type(observed_residual_count) is not int or observed_residual_count < 0:
        raise ValueError("source-complete residual count must be non-negative")
    if observed_residual_count < counts["unselected_edge_count"]:
        raise ValueError(
            "source-complete replay manifest does not conserve unselected edges"
        )


def parse_japan_replay_cases(raw: object) -> tuple[JPCorpusReplayCase, ...]:
    """Parse only case rows for callers that do not consume scope metadata."""

    return parse_japan_replay_manifest(raw).cases


def _manifest_metadata_int(
    metadata: Mapping[str, object], key: str, default: int
) -> int:
    value = metadata.get(key, default)
    if type(value) is not int or value < 0:
        raise ValueError(f"replay manifest {key} must be a non-negative integer")
    return value
