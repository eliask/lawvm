"""Pipeline intermediate capture for per-step error attribution.

Captures the input/output of each processing step per amendment,
enabling isolated testing and error attribution without pipeline changes.

Usage:
    from lawvm.core.pipeline_capture import AmendmentCapture, CaptureStore
    from lawvm.tools.boundary_clock import boundary_live_utc_clock

    replay_xml(request=ReplayXmlRequest(parent_id=sid))
    store = CaptureStore(clock=boundary_live_utc_clock())
    for c in captures:
        store.save(c)

    # Per-step testing:
    for c in store.load(statute_id):
        actual_ops = extract_ops(c.preamble_raw)
        assert actual_ops == c.peg_ops

API tier
--------
Internal debugging/capture surface. Stable enough for tooling, but not a
public semantic authority layer.

Note on field naming
--------------------
``preamble_raw`` and ``preamble_normalized`` replace earlier
frontend-specific field names. Persisted rows with an unknown field or
malformed JSON shape are rejected at this boundary instead of being silently
filtered into a partial capture.
"""
import json
import os
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import NamedTuple, TypedDict

from lawvm.core.utc_clock import Clock, utc_now_iso
from lawvm.substrate.canonical_json import JsonValue

@dataclass(match_args=False)
class AmendmentCapture:
    """Intermediate values from processing one amendment."""

    statute_id: str
    amendment_id: str

    # Step 1: amendment preamble / enacting-clause extraction.
    preamble_raw: str = ""          # from frontend preamble extraction
    preamble_normalized: str = ""   # after verb-normalization pass
    used_preamble_body_fallback: bool = False

    # Step 2: op extraction
    peg_ops: list[dict[str, JsonValue]] = field(default_factory=list)  # from PEG
    extraction_path: str = ""  # "grammar | fallback_heuristic" | "title_fallback | preamble_body"

    # Step 3: citation routing
    citation_match: bool = True    # did the preamble reference the parent?
    citation_action: str = ""      # "pass | skip_num_collision" | "skip_citation_mismatch"

    # Step 4: op normalization
    resolved_ops: list[dict[str, JsonValue]] = field(default_factory=list)  # after compile_amendment_ops
    failed_ops: list[dict[str, JsonValue]] = field(default_factory=list)

    # Step 5: body content
    body_section_labels: list[str] = field(default_factory=list)
    body_has_omissions: dict[str, bool] = field(default_factory=dict)

    # Step 6: apply results (per-section text snapshots)
    sections_modified: list[str] = field(default_factory=list)
    sections_inserted: list[str] = field(default_factory=list)
    sections_repealed: list[str] = field(default_factory=list)

    # Metadata
    effective_date: str = ""
    source_title: str = ""

class CaptureStats(TypedDict):
    """Fixed observation counters returned by :meth:`CaptureStore.stats`.

    The capture store is a debugging/projection surface, but its two counters
    are a stable shape.  Keeping that shape explicit prevents a generic
    ``dict[str, JsonValue]`` from crossing the store boundary without changing the
    established mapping API used by tooling.
    """

    total_amendments: int
    statutes: int


PIPELINE_CAPTURE_JSON_SHAPE_RULE_ID = "pipeline_capture.json.shape"

_CAPTURE_FIELD_NAMES = frozenset(
    {
        "statute_id",
        "amendment_id",
        "preamble_raw",
        "preamble_normalized",
        "used_preamble_body_fallback",
        "peg_ops",
        "extraction_path",
        "citation_match",
        "citation_action",
        "resolved_ops",
        "failed_ops",
        "body_section_labels",
        "body_has_omissions",
        "sections_modified",
        "sections_inserted",
        "sections_repealed",
        "effective_date",
        "source_title",
    }
)
_CAPTURE_STRING_FIELDS = frozenset(
    {
        "statute_id",
        "amendment_id",
        "preamble_raw",
        "preamble_normalized",
        "extraction_path",
        "citation_action",
        "effective_date",
        "source_title",
    }
)
_CAPTURE_BOOL_FIELDS = frozenset(
    {"used_preamble_body_fallback", "citation_match"}
)
_CAPTURE_STRING_LIST_FIELDS = frozenset(
    {
        "body_section_labels",
        "sections_modified",
        "sections_inserted",
        "sections_repealed",
    }
)
_CAPTURE_MAPPING_LIST_FIELDS = frozenset(
    {"peg_ops", "resolved_ops", "failed_ops"}
)


def _capture_mapping(value: JsonValue, *, owner: str) -> dict[str, JsonValue]:
    if not isinstance(value, Mapping):
        raise TypeError(
            f"{owner} must be a JSON object; got {type(value).__name__}; "
            f"rule_id={PIPELINE_CAPTURE_JSON_SHAPE_RULE_ID}"
        )
    if any(not isinstance(key, str) for key in value):
        raise TypeError(
            f"{owner} must use string keys; "
            f"rule_id={PIPELINE_CAPTURE_JSON_SHAPE_RULE_ID}"
        )
    return dict(value)


def _capture_string(value: JsonValue, *, owner: str) -> str:
    if type(value) is not str:
        raise TypeError(
            f"{owner} must be a string; got {type(value).__name__}; "
            f"rule_id={PIPELINE_CAPTURE_JSON_SHAPE_RULE_ID}"
        )
    return value


def _capture_bool(value: JsonValue, *, owner: str) -> bool:
    if type(value) is not bool:
        raise TypeError(
            f"{owner} must be a boolean; got {type(value).__name__}; "
            f"rule_id={PIPELINE_CAPTURE_JSON_SHAPE_RULE_ID}"
        )
    return value


def _capture_string_list(value: JsonValue, *, owner: str) -> list[str]:
    if type(value) is not list:
        raise TypeError(
            f"{owner} must be a JSON array; got {type(value).__name__}; "
            f"rule_id={PIPELINE_CAPTURE_JSON_SHAPE_RULE_ID}"
        )
    result: list[str] = []
    for index, item in enumerate(value):
        result.append(_capture_string(item, owner=f"{owner}[{index}]"))
    return result


def _capture_mapping_list(value: JsonValue, *, owner: str) -> list[dict[str, JsonValue]]:
    if type(value) is not list:
        raise TypeError(
            f"{owner} must be a JSON array; got {type(value).__name__}; "
            f"rule_id={PIPELINE_CAPTURE_JSON_SHAPE_RULE_ID}"
        )
    return [
        _capture_mapping(item, owner=f"{owner}[{index}]")
        for index, item in enumerate(value)
    ]


def _capture_omission_mapping(value: JsonValue, *, owner: str) -> dict[str, bool]:
    mapping = _capture_mapping(value, owner=owner)
    result: dict[str, bool] = {}
    for key, item in mapping.items():
        result[key] = _capture_bool(item, owner=f"{owner}.{key}")
    return result


def _amendment_capture_to_wire(capture: AmendmentCapture) -> dict[str, JsonValue]:
    return {
        "statute_id": capture.statute_id,
        "amendment_id": capture.amendment_id,
        "preamble_raw": capture.preamble_raw,
        "preamble_normalized": capture.preamble_normalized,
        "used_preamble_body_fallback": capture.used_preamble_body_fallback,
        "peg_ops": capture.peg_ops,
        "extraction_path": capture.extraction_path,
        "citation_match": capture.citation_match,
        "citation_action": capture.citation_action,
        "resolved_ops": capture.resolved_ops,
        "failed_ops": capture.failed_ops,
        "body_section_labels": capture.body_section_labels,
        "body_has_omissions": capture.body_has_omissions,
        "sections_modified": capture.sections_modified,
        "sections_inserted": capture.sections_inserted,
        "sections_repealed": capture.sections_repealed,
        "effective_date": capture.effective_date,
        "source_title": capture.source_title,
    }


def _capture_from_json(data_json: str) -> AmendmentCapture:
    try:
        decoded = json.loads(data_json)
    except json.JSONDecodeError as exc:
        raise ValueError(
            "pipeline capture row contains invalid JSON; "
            f"rule_id={PIPELINE_CAPTURE_JSON_SHAPE_RULE_ID}"
        ) from exc
    data = _capture_mapping(decoded, owner="pipeline capture row")
    unknown = sorted(set(data) - _CAPTURE_FIELD_NAMES)
    if unknown:
        raise ValueError(
            "pipeline capture row contains unknown fields "
            f"{unknown!r}; rule_id={PIPELINE_CAPTURE_JSON_SHAPE_RULE_ID}"
        )
    for field_name in ("statute_id", "amendment_id"):
        if field_name not in data:
            raise ValueError(
                f"pipeline capture row is missing required field {field_name!r}; "
                f"rule_id={PIPELINE_CAPTURE_JSON_SHAPE_RULE_ID}"
            )
    for field_name in _CAPTURE_STRING_FIELDS:
        if field_name in data:
            data[field_name] = _capture_string(
                data[field_name], owner=f"pipeline capture field {field_name!r}"
            )
    for field_name in _CAPTURE_BOOL_FIELDS:
        if field_name in data:
            data[field_name] = _capture_bool(
                data[field_name], owner=f"pipeline capture field {field_name!r}"
            )
    for field_name in _CAPTURE_STRING_LIST_FIELDS:
        if field_name in data:
            data[field_name] = _capture_string_list(
                data[field_name], owner=f"pipeline capture field {field_name!r}"
            )
    for field_name in _CAPTURE_MAPPING_LIST_FIELDS:
        if field_name in data:
            data[field_name] = _capture_mapping_list(
                data[field_name], owner=f"pipeline capture field {field_name!r}"
            )
    if "body_has_omissions" in data:
        data["body_has_omissions"] = _capture_omission_mapping(
            data["body_has_omissions"],
            owner="pipeline capture field 'body_has_omissions'",
        )
    return AmendmentCapture(**data)


_CREATE_SQL = """
CREATE TABLE IF NOT EXISTS pipeline_captures (
    statute_id   TEXT NOT NULL,
    amendment_id TEXT NOT NULL,
    data         TEXT NOT NULL,
    captured_at  TEXT NOT NULL,
    PRIMARY KEY (statute_id, amendment_id)
);
"""


class _AmendmentSortKey(NamedTuple):
    fallback_tier: int
    year: int
    number: int
    amendment_id: str


def _amendment_sort_key(amendment_id: str) -> _AmendmentSortKey:
    """Sort amendment ids by parsed year/number when available.

    Lexicographic ordering misplaces ids like ``2017/1000`` before
    ``2017/794``. Gold-capture consumers expect legal-ish source order, so
    prefer parsed numeric year/number and only fall back to the raw string
    when the id does not match the normal ``YYYY/NNN`` shape.
    """
    if type(amendment_id) is not str:
        raise TypeError(
            "amendment_id must be a string for capture ordering; "
            f"got {type(amendment_id).__name__}; "
            f"rule_id={PIPELINE_CAPTURE_JSON_SHAPE_RULE_ID}"
        )
    parts = amendment_id.split("/", 1)
    if len(parts) != 2:
        return _AmendmentSortKey(1, 0, 0, amendment_id)
    year_digits, number_digits = parts
    try:
        return _AmendmentSortKey(
            0, int(year_digits), int(number_digits), amendment_id
        )
    except ValueError:
        return _AmendmentSortKey(1, 0, 0, amendment_id)


class CaptureStore:
    """SQLite store for pipeline intermediate captures."""

    def __init__(
        self,
        db_path: str = ".cache/pipeline_gold.db",
        *,
        clock: Clock,
    ) -> None:
        os.makedirs(os.path.dirname(db_path) or ".", exist_ok=True)
        self._clock = clock
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.execute(_CREATE_SQL)
        self._conn.commit()

    def _saved_at_iso(self) -> str:
        return utc_now_iso(clock=self._clock)

    def save(self, capture: AmendmentCapture) -> None:
        self._conn.execute(
            "INSERT OR REPLACE INTO pipeline_captures VALUES (?, ?, ?, ?)",
            (
                capture.statute_id,
                capture.amendment_id,
                json.dumps(_amendment_capture_to_wire(capture), ensure_ascii=False),
                self._saved_at_iso(),
            ),
        )
        self._conn.commit()

    def save_batch(self, captures: list[AmendmentCapture]) -> None:
        self._conn.executemany(
            "INSERT OR REPLACE INTO pipeline_captures VALUES (?, ?, ?, ?)",
            [
                (c.statute_id, c.amendment_id,
                 json.dumps(_amendment_capture_to_wire(c), ensure_ascii=False),
                 self._saved_at_iso())
                for c in captures
            ],
        )
        self._conn.commit()

    def load(self, statute_id: str) -> list[AmendmentCapture]:
        rows = self._conn.execute(
            "SELECT data FROM pipeline_captures WHERE statute_id = ?",
            (statute_id,),
        ).fetchall()
        result = []
        for (data_json,) in rows:
            result.append(_capture_from_json(data_json))
        result.sort(key=lambda capture: _amendment_sort_key(capture.amendment_id))
        return result

    def load_amendment(self, statute_id: str, amendment_id: str) -> AmendmentCapture | None:
        row = self._conn.execute(
            "SELECT data FROM pipeline_captures WHERE statute_id = ? AND amendment_id = ?",
            (statute_id, amendment_id),
        ).fetchone()
        if not row:
            return None
        return _capture_from_json(row[0])

    def statutes(self) -> list[str]:
        return [r[0] for r in self._conn.execute(
            "SELECT DISTINCT statute_id FROM pipeline_captures ORDER BY statute_id"
        ).fetchall()]

    def stats(self) -> CaptureStats:
        total = self._conn.execute("SELECT COUNT(*) FROM pipeline_captures").fetchone()[0]
        statutes = self._conn.execute("SELECT COUNT(DISTINCT statute_id) FROM pipeline_captures").fetchone()[0]
        return {"total_amendments": total, "statutes": statutes}
