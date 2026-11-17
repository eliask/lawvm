import json
import os
import stat
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from lawvm.corpus_store import resolve_data_path
from lawvm.finland.statute_id import (
    StatuteIdError,
    _source_doc_number_engine_id,
    split_year_num,
)

# FI corrigendum data inputs.  Every default path resolves at call time through
# ``resolve_data_path`` -- the same canonical ``data/`` root the farchive uses --
# so a checkout pointed at ``LAWVM_CANONICAL_DATA_ROOT`` never reads half its
# data from the canonical root and half from the repo checkout.
#
# REQUIRED inputs (absent => replay would serve different legal text, so the
# loader refuses with ``FiRequiredDataInputMissing``):
#   corrigendum_official_fi.jsonl       official Finlex corrigenda: patch
#                                       amendment johtolause/body text.
#   corrigendum_retry_overlays_fi.jsonl byte-exact patches that replace the
#                                       extracted (wrong, correct) of a row.
#   corrigendum_unresolvable_fi.yaml    rows that must NOT be applied.
#   source_defect_fixes_fi.yaml         LawVM-authored source-defect patches.
# Not read by replay (tool-side records; listed so their paths share the root):
#   corrigendum_adjudications_fi.jsonl  ``verified_in_source`` audit flags.
#   corrigendum_sources_fi.jsonl        corrigendum PDF provenance.
#   oracle_overrides_fi.yaml            comparison-plane adjudications.
_OFFICIAL_NAME = "corrigendum_official_fi.jsonl"
_ADJUDICATIONS_NAME = "corrigendum_adjudications_fi.jsonl"
_SOURCES_NAME = "corrigendum_sources_fi.jsonl"
_RETRY_OVERLAYS_NAME = "corrigendum_retry_overlays_fi.jsonl"
_ORACLE_OVERRIDES_NAME = "oracle_overrides_fi.yaml"
_UNRESOLVABLE_NAME = "corrigendum_unresolvable_fi.yaml"
_SOURCE_DEFECT_NAME = "source_defect_fixes_fi.yaml"
_MISAPPLIED_NAME = "corrigendum_misapplied_fi.jsonl"

FI_DATA_INPUT_MISSING_RULE_ID = "FI.DATA_INPUT_MISSING"
FI_DATA_INPUT_UNUSABLE_RULE_ID = "FI.DATA_INPUT_UNUSABLE"

# What replay would silently serve without each REQUIRED input.
OFFICIAL_ABSENT_EFFECT = "official Finlex corrigenda are not applied to amendment sources"
RETRY_OVERLAYS_ABSENT_EFFECT = (
    "verified retry-overlay patches are replaced by the raw extracted corrigendum rows"
)
UNRESOLVABLE_ABSENT_EFFECT = (
    "corrigendum rows adjudicated as not mechanically applicable are applied"
)
SOURCE_DEFECT_ABSENT_EFFECT = "adjudicated source-defect fixes are not applied"


class FiRequiredDataInputMissing(Exception):
    """A REQUIRED FI replay data input is absent at its resolved path.

    Raised at load, before any amendment source is served, because replaying
    without the input would silently produce different legal text (root
    AGENTS.md section 1.10).  Names the path tried and the data root it was
    resolved under.  Not an ``OSError``: a broad ``except OSError`` around a
    reader must not turn the refusal back into a silent default.
    """

    rule_id = FI_DATA_INPUT_MISSING_RULE_ID

    def __init__(self, *, path: Path, effect: str) -> None:
        self.path = path
        self.resolution_root = resolve_data_path()
        self.effect = effect
        canonical = os.environ.get("LAWVM_CANONICAL_DATA_ROOT") or "unset"
        super().__init__(
            f"{self.rule_id}: required FI replay data input is absent.\n"
            f"  path            : {path}\n"
            f"  resolution root : {self.resolution_root} "
            f"(LAWVM_CANONICAL_DATA_ROOT={canonical})\n"
            f"  without it      : {effect}\n"
            "  remedy          : restore the tracked file, or point "
            "LAWVM_CANONICAL_DATA_ROOT at a checkout whose data/ has it"
        )


class FiRequiredDataInputUnusable(Exception):
    """A required correction input cannot be read or decoded as its record shape."""

    rule_id = FI_DATA_INPUT_UNUSABLE_RULE_ID

    def __init__(self, *, path: Path, reason: str) -> None:
        self.path = path
        self.reason = reason
        super().__init__(f"{self.rule_id}: required FI replay data input is unusable.\n"
                         f"  path    : {path}\n  failure : {reason}")


def stat_fi_data_input(path: Path, *, effect: str) -> os.stat_result:
    """Check presence and file state without opening or parsing the input."""
    try:
        state = path.stat()
    except FileNotFoundError as exc:
        raise FiRequiredDataInputMissing(path=path, effect=effect) from exc
    except OSError as exc:
        raise FiRequiredDataInputUnusable(
            path=path, reason=f"{type(exc).__name__}: {exc}"
        ) from exc
    if not stat.S_ISREG(state.st_mode):
        raise FiRequiredDataInputUnusable(path=path, reason="expected a regular file")
    return state


def _read_required_input(path: Path, *, effect: str) -> str:
    stat_fi_data_input(path, effect=effect)
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise FiRequiredDataInputMissing(path=path, effect=effect) from exc
    except (OSError, UnicodeError) as exc:
        raise FiRequiredDataInputUnusable(
            path=path, reason=f"{type(exc).__name__}: {exc}"
        ) from exc


def _load_required_jsonl_records(
    path: Path, *, effect: str, validate: Callable[[JsonRow, Path, str], None],
) -> list[JsonRow]:
    records: list[JsonRow] = []
    for line_no, line in enumerate(_read_required_input(path, effect=effect).splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise FiRequiredDataInputUnusable(
                path=path, reason=f"line {line_no}: {type(exc).__name__}: {exc}"
            ) from exc
        if not isinstance(row, dict):
            raise FiRequiredDataInputUnusable(
                path=path, reason=f"line {line_no}: expected a JSON object"
            )
        validate(row, path, f"line {line_no}")
        records.append(row)
    return records


def _load_required_yaml_records(
    path: Path, *, effect: str, validate: Callable[[JsonRow, Path, str], None],
) -> list[JsonRow]:
    """Decode required YAML once; an empty document explicitly has no rows."""
    text = _read_required_input(path, effect=effect)
    try:
        raw = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise FiRequiredDataInputUnusable(
            path=path, reason=f"{type(exc).__name__}: {exc}"
        ) from exc
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise FiRequiredDataInputUnusable(path=path, reason="expected a YAML list of mappings")
    for index, row in enumerate(raw, 1):
        if not isinstance(row, dict):
            raise FiRequiredDataInputUnusable(
                path=path, reason=f"record {index}: expected a YAML mapping"
            )
        validate(row, path, f"record {index}")
    return raw


def _field_error(path: Path, position: str, field: str, reason: str) -> FiRequiredDataInputUnusable:
    return FiRequiredDataInputUnusable(path=path, reason=f"{position}: {field}: {reason}")


def _text_field(
    row: JsonRow, field: str, path: Path, position: str, *,
    optional: bool = False, nullable: bool = False, nonempty: bool = False,
) -> None:
    if optional and field not in row:
        return
    value = row.get(field)
    if nullable and value is None:
        return
    if type(value) is not str or (nonempty and not value.strip()):
        rule = "expected nonempty text" if nonempty else "expected text"
        raise _field_error(path, position, field, rule)


def _integer_field(
    row: JsonRow, field: str, path: Path, position: str, *, minimum: int,
) -> None:
    if field in row and (type(row[field]) is not int or row[field] < minimum):
        raise _field_error(path, position, field, f"expected an integer >= {minimum} (not bool)")


def _boolean_field(row: JsonRow, field: str, path: Path, position: str) -> None:
    if field in row and type(row[field]) is not bool:
        raise _field_error(path, position, field, "expected a boolean")


def correction_amendment_id(value: str) -> str:
    """Bind correction IDs using the canonical FI source-ID parser in full.

    Keep the correction corpus's existing modern-year binding: prefer the
    publisher ordering when its year is 1900..2050, otherwise the engine
    ordering. This preserves both 1776/1995 and 2015/1752. Lexical validity
    belongs to the exact publisher-ID parser, not the permissive normalizer.
    """
    try:
        publisher_id = _source_doc_number_engine_id(value.strip())
    except StatuteIdError:
        publisher_id = None
    if publisher_id is not None and 1900 <= int(publisher_id.split("/")[0]) <= 2050:
        return publisher_id
    parts = split_year_num(value)
    if parts is None:
        raise StatuteIdError("expected a complete Finnish statute ID")
    year, number = parts
    engine_id = _source_doc_number_engine_id(f"{number}/{year}")
    if engine_id != value.strip():
        raise StatuteIdError("expected an exact year/number ID without internal whitespace")
    if not 1900 <= int(year) <= 2050:
        raise StatuteIdError("cannot bind correction amendment outside the supported 1900..2050 year range")
    return engine_id


def _amendment_field(
    row: JsonRow, path: Path, position: str, *, optional: bool = False,
) -> None:
    _text_field(row, "amendment_id", path, position, optional=optional, nonempty=True)
    if optional and "amendment_id" not in row:
        return
    try:
        correction_amendment_id(row["amendment_id"])
    except ValueError as exc:
        raise _field_error(path, position, "amendment_id", f"cannot bind statute ID: {exc}") from exc


def _validate_official_record(
    row: JsonRow, path: Path, position: str, *, require_extraction: bool,
) -> None:
    # Validate all replay/matching/ordering fields before deriving stable_id.
    # Empty extracted text and parse_error are extraction residuals, not bad
    # record shapes. Audit extraction payloads remain evidence, not patches.
    _amendment_field(row, path, position)
    for field in ("correction_type", "wrong_text", "correct_text"):
        _text_field(row, field, path, position, optional=not require_extraction)
    for field in ("stable_id", "source_pdf", "statute_id", "location_desc", "extraction_source", "lang"):
        _text_field(row, field, path, position, optional=True)
    for field in ("parse_error", "date_published"):
        _text_field(row, field, path, position, optional=True, nullable=True)
    _integer_field(row, "correction_index", path, position, minimum=0)
    if not row.get("stable_id", "").strip() and not row.get("source_pdf", "").strip():
        raise _field_error(path, position, "source_pdf", "expected nonempty text to derive missing stable_id")


def _validate_retry_overlay_record(row: JsonRow, path: Path, position: str) -> None:
    _amendment_field(row, path, position)
    _text_field(row, "stable_id", path, position, nonempty=True)
    for field in ("rule_id", "family", "source_pdf_witness", "correction_type", "verified_at"):
        _text_field(row, field, path, position, optional=True)
    _boolean_field(row, "span_verified", path, position)
    patches = row.get("patches")
    if type(patches) is not list or not patches:
        raise _field_error(path, position, "patches", "expected a nonempty list of mappings")
    for index, patch in enumerate(patches, 1):
        patch_position = f"{position}, patches[{index}]"
        if type(patch) is not dict:
            raise _field_error(path, position, f"patches[{index}]", "expected a mapping")
        for field in ("wrong_text", "correct_text"):
            _text_field(patch, field, path, patch_position)
        # Check even a text-shaped non-executable patch's other fields before
        # the runtime classifies it as an extraction residual.
        _integer_field(patch, "expected_apply_count", path, patch_position, minimum=1)


def _validate_unresolvable_record(row: JsonRow, path: Path, position: str) -> None:
    _text_field(row, "stable_id", path, position, nonempty=True)
    _amendment_field(row, path, position, optional=True)
    for field in ("rule_id", "source_pdf_witness", "correction_type", "verified_at"):
        _text_field(row, field, path, position, optional=True)
    evidence = row.get("evidence")
    if type(evidence) is not dict:
        raise _field_error(path, position, "evidence", "expected a mapping")
    _text_field(evidence, "kind", path, f"{position}: evidence", nonempty=True)
    _text_field(evidence, "detail", path, f"{position}: evidence", optional=True)
    _boolean_field(evidence, "alternative_pit_filter", path, f"{position}: evidence")
    _boolean_field(row, "manual_review_required", path, position)


def _validate_source_defect_record(row: JsonRow, path: Path, position: str) -> None:
    _amendment_field(row, path, position)
    for field in ("wrong_text", "correct_text"):
        _text_field(row, field, path, position, nonempty=True)
    if row["wrong_text"].strip() == row["correct_text"].strip():
        raise _field_error(path, position, "correct_text", "must differ from wrong_text")
    for field in ("correction_type", "notes"):
        _text_field(row, field, path, position, optional=True)
    _integer_field(row, "expected_apply_count", path, position, minimum=1)


_OFFICIAL_FIELDS = [
    "stable_id",
    "source_pdf",
    "statute_id",
    "amendment_id",
    "lang",
    "correction_index",
    "correction_type",
    "location_desc",
    "wrong_text",
    "correct_text",
    "extraction_source",
    "date_published",
    "llm_extraction",
    "vision_extraction",
    "regex_extraction",
    "parse_error",
    "extract_agreed",
]

_ADJUDICATION_FIELDS = [
    "stable_id",
    "verified_in_source",
]

# Retry-overlay records — per-``stable_id`` overlays on official rows. Each
# overlay replaces the auto-extracted ``(wrong_text, correct_text)`` of one
# official row with one or more byte-exact ``patches`` that, applied
# together, realise the upstream-corrigendum effect.
#
# ``rule_id`` / ``family`` are labels (AGENTS.md §2.1 — not a heavy taxonomy
# at this layer). ``span_verified`` is the LLM-loop terminator: the
# ``wrong_text`` exists byte-exact in the source XML at the cited locator.
_RETRY_OVERLAY_FIELDS = [
    "stable_id",
    "rule_id",
    "family",
    "amendment_id",
    "source_pdf_witness",
    "correction_type",
    "span_verified",
    "verified_at",
    "patches",
]

# Unresolvable-corrigendum records — per-``stable_id`` overlay that declares
# the upstream-corrigendum item genuinely cannot be applied mechanically. The
# patch's effect may be purely semantic (no byte-level representation exists
# in source XML), or the source XML may not contain the referenced text at
# all, or applying it produces invalid XML no matter how the candidate is
# refined. This is NOT a retry (which is a verified byte-exact alternative);
# it is the typed-recording-of-impossibility counterpart. The official row is
# SKIPPED at load time, exactly as for retry overlays — but no patch is
# emitted. Instead, a typed finding records *why* it cannot apply, so the
# residual ledger is honest about the resolution rather than reporting a
# perpetual ``miss``.
#
# Witness kinds (closed vocabulary for the ``evidence.kind`` field; same as
# the schema block at the top of ``corrigendum_unresolvable_fi.yaml``):
#   source_missing_base_text      — base text corrigendum references is absent
#                                    from the acquired source XML (acquisition
#                                    defect — attachment not loaded).
#   byte_anchor_absent            — wrong_text has no byte-exact occurrence in
#                                    source XML after manual/agentic search.
#   semantic_only                 — corrigendum's effect requires semantic
#                                    interpretation not expressible as a
#                                    byte-level patch.
#   ambiguous_anchor_unresolvable — multiple byte-exact occurrences and no
#                                    scoped location_desc can disambiguate.
#
# NOTE: ``xml_invalid_after_apply`` is intentionally NOT a witness kind.
# LawVM patch operators must never author patches that, applied to XML
# bytes, produce malformed XML. The 71 ``post_patch_xml_invalid`` misapplied
# records remaining in the current ledger are operator-extraction bugs that
# need a retry-overlay with a correct XML-serialization-level patch — never a
# "give up, it's unresolvable" verdict.
_UNRESOLVABLE_FIELDS = [
    "stable_id",
    "rule_id",
    "amendment_id",
    "source_pdf_witness",
    "correction_type",
    "evidence",
    "verified_at",
]

# Oracle-override records — typed manual adjudication of Finlex consolidated
# text where LawVM replay is right and the oracle is stale. The schema is
# documented in detail at the top of ``oracle_overrides_fi.yaml``.
# ``override_kind`` / ``source_witness.kind`` are open string fields today;
# promoting them to typed enums is a follow-up once the corpus of overrides
# is large enough that a closed set amplifies review work.
_ORACLE_OVERRIDE_FIELDS = [
    "rule_id",
    "statute_id",
    "target_address",
    "override_kind",
    "source_witness",
    "evidence_summary",
    "strict_mode",
    "verified_at",
]

_SOURCE_FIELDS = [
    "source_pdf",
    "pdf_name",
    "statute_id",
    "amendment_id",
    "lang",
    "date_published",
    "date_status",
    "correction_item_count",
    "sha256",
    "size_bytes",
]

JsonRow = dict[str, Any]

@dataclass(frozen=True, slots=True)
class OracleOverrideLoadRejection:
    """A preserved invalid YAML entry; it is never silently discarded."""

    index: int
    reason_code: str
    reason: str
    rule_id: str | None = None
    statute_id: str | None = None


@dataclass(frozen=True, slots=True)
class OracleOverrideLoadReport:
    """Total accounting for one oracle-override YAML load."""

    source_path: Path
    raw_count: int
    accepted_records: tuple[JsonRow, ...]
    rejections: tuple[OracleOverrideLoadRejection, ...]

    @property
    def accepted_count(self) -> int:
        return len(self.accepted_records)

    @property
    def rejected_count(self) -> int:
        return len(self.rejections)

    @property
    def complete(self) -> bool:
        return self.raw_count == self.accepted_count and not self.rejections


def default_official_records_path() -> Path:
    return resolve_data_path("finland", _OFFICIAL_NAME)


def default_adjudication_records_path() -> Path:
    return resolve_data_path("finland", _ADJUDICATIONS_NAME)


def default_source_records_path() -> Path:
    return resolve_data_path("finland", _SOURCES_NAME)


def default_retry_overlays_path() -> Path:
    """Canonical upstream-corrigenda retry overlay records path."""
    return resolve_data_path("finland", _RETRY_OVERLAYS_NAME)


def default_oracle_overrides_path() -> Path:
    """Canonical oracle-override records path.

    The carrier for surface (b): typed manual adjudication of Finlex
    consolidated text where the oracle is wrong in any way (not just
    stale-editorial — wrong section, missing amendment effect, omitted
    repeal, transcription error, editorial-convention-vs-legal-truth
    mismatch, etc.). Mutates the *projection* / comparison plane, never
    the source XML — see AGENTS.md §2.10 and the spec at the top of
    ``oracle_overrides_fi.yaml``.
    """
    return resolve_data_path("finland", _ORACLE_OVERRIDES_NAME)


def default_unresolvable_overrides_path() -> Path:
    """Canonical unresolvable-corrigendum records path.

    Per-``stable_id`` overlays declaring an upstream-corrigendum item
    genuinely cannot be applied mechanically (source missing attachment,
    byte anchor absent post-search, semantic-only effect, ambiguous
    anchor). The official row is skipped at load time; a typed finding
    records why. See ``corrigendum_unresolvable_fi.yaml`` for the schema.
    """
    return resolve_data_path("finland", _UNRESOLVABLE_NAME)


def default_source_defect_fixes_path() -> Path:
    """Canonical LawVM-authored source-defect fix records path."""
    return resolve_data_path("finland", _SOURCE_DEFECT_NAME)


def default_misapplied_records_path() -> Path:
    """Canonical misapplied-corrigendum diagnostic ledger (a write target)."""
    return resolve_data_path("finland", _MISAPPLIED_NAME)


def _load_jsonl_records(path: Path) -> list[JsonRow]:
    records: list[JsonRow] = []
    with path.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            item = json.loads(line)
            if isinstance(item, dict):
                records.append(item)
    return records


def _stable_id(record: JsonRow) -> str:
    source_pdf = str(record.get("source_pdf") or "").strip()
    idx = int(record.get("correction_index") or 0)
    return f"{source_pdf}#{idx}"


def _statute_sort_key(statute_id: object) -> tuple[int, int]:
    """statute_id is always YEAR/NUM (e.g. '1999/132')."""
    value = str(statute_id or "").strip()
    if "/" not in value:
        return (9999, 999999)
    a, b = value.split("/", 1)
    if a.isdigit() and b.isdigit():
        return (int(a), int(b))
    return (9999, 999999)


def _amendment_sort_key(amendment_id: object) -> tuple[int, int]:
    """amendment_id is NUM/YEAR (e.g. '41/2013')."""
    value = str(amendment_id or "").strip()
    if "/" not in value:
        return (9999, 999999)
    a, b = value.split("/", 1)
    if a.isdigit() and b.isdigit() and len(b) == 4:
        return (int(b), int(a))
    if a.isdigit() and b.isdigit() and len(a) == 4:
        return (int(a), int(b))
    return (9999, 999999)


def _date_sort_key(value: object) -> tuple[int, int, int]:
    text = str(value or "").strip()
    if not text:
        return (9999, 99, 99)
    parts = text.split(".")
    if len(parts) == 3 and all(part.isdigit() for part in parts):
        day, month, year = (int(part) for part in parts)
        return (year, month, day)
    if len(text) == 10 and text[4] == "-" and text[7] == "-":
        y, m, d = text.split("-")
        if y.isdigit() and m.isdigit() and d.isdigit():
            return (int(y), int(m), int(d))
    return (9999, 99, 99)


def _official_sort_key(record: JsonRow) -> tuple[tuple[int, int], tuple[int, int, int], tuple[int, int], int, str]:
    # statute first — keeps all corrections for one statute contiguous in the file
    # then date — chronological audit trail within a statute
    # then amendment, index, pdf — deterministic tiebreaking
    return (
        _statute_sort_key(record.get("statute_id")),
        _date_sort_key(record.get("date_published")),
        _amendment_sort_key(record.get("amendment_id")),
        int(record.get("correction_index") or 0),
        str(record.get("source_pdf") or ""),
    )


def _source_sort_key(record: JsonRow) -> tuple[tuple[int, int, int], int, int, str]:
    date_published = _date_sort_key(record.get("date_published"))
    amendment_year, amendment_num = _amendment_sort_key(record.get("amendment_id"))
    return (
        date_published,
        amendment_year,
        amendment_num,
        str(record.get("source_pdf") or ""),
    )


def _merge_official_and_adjudications(
    official_records: list[JsonRow],
    adjudication_records: list[JsonRow],
) -> list[JsonRow]:
    adjudications_by_id = {
        str(row.get("stable_id") or ""): row for row in adjudication_records if row.get("stable_id")
    }
    combined: list[JsonRow] = []
    for official in official_records:
        stable_id = str(official.get("stable_id") or "")
        row = dict(official)
        row.update(adjudications_by_id[stable_id] if stable_id in adjudications_by_id else {})
        row["stable_id"] = stable_id
        combined.append(row)
    return combined


def load_official_records(
    path: Path | None = None, *, require_extraction: bool = False,
) -> list[JsonRow]:
    """Read checked official records, including unextracted tool-side evidence.

    Replay requires the three extraction fields. Tooling can also read records
    awaiting extraction; every present field has the same raw validation.
    """
    target = Path(path) if path is not None else default_official_records_path()

    def validate(row: JsonRow, source: Path, position: str) -> None:
        _validate_official_record(row, source, position, require_extraction=require_extraction)

    records = _load_required_jsonl_records(
        target, effect=OFFICIAL_ABSENT_EFFECT, validate=validate,
    )
    for row in records:
        if not row.get("stable_id", "").strip():
            row["stable_id"] = f"{row['source_pdf'].strip()}#{row.get('correction_index', 0)}"
    return records


def load_adjudication_records(path: Path | None = None) -> list[JsonRow]:
    target = Path(path) if path is not None else default_adjudication_records_path()
    if target.exists():
        records = _load_jsonl_records(target)
        for row in records:
            row["stable_id"] = str(row.get("stable_id") or "")
        return records
    return []


def load_source_records(path: Path | None = None) -> list[JsonRow]:
    target = Path(path) if path is not None else default_source_records_path()
    if target.exists():
        return _load_jsonl_records(target)
    return []


def load_patch_records(path: Path | None = None) -> list[JsonRow]:
    """Official rows merged with their ``verified_in_source`` adjudications.

    ``path`` names the official file (or, for tools, the adjudication file
    beside it).  Replay reads :func:`load_official_records` directly: the
    adjudication flags do not change any patch.
    """
    target = Path(path) if path is not None else default_official_records_path()
    if target.name == _ADJUDICATIONS_NAME:
        official = load_official_records(target.with_name(_OFFICIAL_NAME))
        adjudications = load_adjudication_records(target)
    else:
        official = load_official_records(target)
        adjudications = load_adjudication_records(target.with_name(_ADJUDICATIONS_NAME))
    return _merge_official_and_adjudications(official, adjudications)


def write_official_records(records: list[JsonRow], path: Path | None = None) -> Path:
    target = Path(path) if path is not None else default_official_records_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    normalized = []
    for record in sorted(records, key=_official_sort_key):
        row = {field: record.get(field) for field in _OFFICIAL_FIELDS}
        row["stable_id"] = str(record.get("stable_id") or _stable_id(record))
        normalized.append(row)
    with target.open("w", encoding="utf-8") as f:
        for record in normalized:
            f.write(json.dumps(record, ensure_ascii=False, sort_keys=False))
            f.write("\n")
    return target


def write_adjudication_records(records: list[JsonRow], path: Path | None = None) -> Path:
    target = Path(path) if path is not None else default_adjudication_records_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    normalized = []
    for record in sorted(records, key=lambda r: str(r.get("stable_id") or "")):
        row = {field: record.get(field) for field in _ADJUDICATION_FIELDS}
        row["stable_id"] = str(record.get("stable_id") or "")
        normalized.append(row)
    with target.open("w", encoding="utf-8") as f:
        for record in normalized:
            f.write(json.dumps(record, ensure_ascii=False, sort_keys=False))
            f.write("\n")
    return target


def load_retry_overlay_records(path: Path | None = None) -> list[JsonRow]:
    """Read raw retry-overlay dicts from the retry-overlay records file.

    The runtime loader ``lawvm.finland.corrigendum._load_retry_overlays``
    returns wrapped frozen dataclasses; this reader returns the raw dicts
    so tools that aggregate or rewrite the overlay file (e.g. ``reextract
    --update`` merging new candidates) operate on the canonical schema.
    """
    target = Path(path) if path is not None else default_retry_overlays_path()
    records = _load_required_jsonl_records(
        target, effect=RETRY_OVERLAYS_ABSENT_EFFECT, validate=_validate_retry_overlay_record,
    )
    seen: set[str] = set()
    for index, row in enumerate(records, 1):
        stable_id = row["stable_id"].strip()
        if stable_id in seen:
            raise _field_error(target, f"record {index}", "stable_id", f"duplicate overlay target {stable_id!r}")
        seen.add(stable_id)
    return records


def write_retry_overlay_records(records: list[JsonRow], path: Path | None = None) -> Path:
    """Persist retry-overlay records, normalised to ``_RETRY_OVERLAY_FIELDS``.

    Stable-ordered by ``stable_id`` for deterministic diffs. Drops records
    without a stable_id or with an empty ``patches`` list (matches the
    load-time validation in ``_load_retry_overlays`` — surfaces a typed
    diagnostic instead of silently dropping on the read side).
    """
    target = Path(path) if path is not None else default_retry_overlays_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    normalized = []
    for record in sorted(records, key=lambda r: str(r.get("stable_id") or "")):
        stable_id = str(record.get("stable_id") or "").strip()
        if not stable_id:
            continue
        patches = record.get("patches") or []
        if not patches:
            continue
        row = {field: record.get(field) for field in _RETRY_OVERLAY_FIELDS}
        row["stable_id"] = stable_id
        row["patches"] = list(patches)
        normalized.append(row)
    with target.open("w", encoding="utf-8") as f:
        for record in normalized:
            f.write(json.dumps(record, ensure_ascii=False, sort_keys=False))
            f.write("\n")
    return target


def write_source_records(records: list[JsonRow], path: Path | None = None) -> Path:
    target = Path(path) if path is not None else default_source_records_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    normalized = []
    for record in sorted(records, key=_source_sort_key):
        row = {field: record.get(field) for field in _SOURCE_FIELDS}
        normalized.append(row)
    with target.open("w", encoding="utf-8") as f:
        for record in normalized:
            f.write(json.dumps(record, ensure_ascii=False, sort_keys=False))
            f.write("\n")
    return target


def load_oracle_override_report(path: Path | None = None) -> OracleOverrideLoadReport:
    """Load overrides with complete accounting of accepted and rejected rows.

    The report is the canonical loader boundary.  Invalid entries remain
    visible as typed rejections, and duplicate subjects are rejected rather
    than resolved by YAML order.  No record here changes replay state.
    """
    target = Path(path) if path is not None else default_oracle_overrides_path()
    if not target.exists():
        return OracleOverrideLoadReport(target, 0, (), ())
    raw = yaml.safe_load(target.read_text(encoding="utf-8"))
    if raw is None:
        return OracleOverrideLoadReport(target, 0, (), ())
    if not isinstance(raw, list):
        raise ValueError(
            f"oracle_overrides_fi.yaml expected a YAML list, got {type(raw)!r}"
        )

    records: list[JsonRow] = []
    rejections: list[OracleOverrideLoadRejection] = []
    subjects: set[tuple[str, str, str]] = set()
    for index, entry in enumerate(raw):
        if not isinstance(entry, Mapping):
            rejections.append(
                OracleOverrideLoadRejection(index, "entry_not_mapping", "entry must be a YAML mapping")
            )
            continue
        record = dict(entry)
        rule_id = record.get("rule_id")
        statute_id = record.get("statute_id")
        if type(rule_id) is not str or not rule_id.strip():
            rejections.append(
                OracleOverrideLoadRejection(
                    index, "required_field", "rule_id must be non-empty text",
                    statute_id=statute_id if type(statute_id) is str else None,
                )
            )
            continue
        if type(statute_id) is not str or not statute_id.strip():
            rejections.append(
                OracleOverrideLoadRejection(
                    index, "required_field", "statute_id must be non-empty text",
                    rule_id=rule_id.strip(),
                )
            )
            continue
        target_address = record.get("target_address")
        if type(target_address) is not str or not target_address.strip():
            rejections.append(
                OracleOverrideLoadRejection(
                    index, "required_field", "target_address must be non-empty text",
                    rule_id=rule_id.strip(), statute_id=statute_id.strip(),
                )
            )
            continue
        subject = (statute_id.strip(), target_address.strip(), rule_id.strip())
        if subject in subjects:
            rejections.append(
                OracleOverrideLoadRejection(
                    index=index,
                    reason_code="duplicate_subject",
                    reason=(
                        "duplicate (statute_id, target_address, rule_id); "
                        "precedence cannot be inferred from file order"
                    ),
                    rule_id=rule_id.strip(),
                    statute_id=statute_id.strip(),
                )
            )
            continue
        subjects.add(subject)
        records.append(record)
    return OracleOverrideLoadReport(
        source_path=target,
        raw_count=len(raw),
        accepted_records=tuple(records),
        rejections=tuple(rejections),
    )


def load_oracle_override_records(path: Path | None = None) -> list[JsonRow]:
    """Compatibility view over :func:`load_oracle_override_report`.

    The historical list-shaped API remains available to callers that only
    need serialization.  Unlike the old implementation, it raises when the
    report contains rejected rows, so malformed configuration cannot vanish.
    Consumers that need diagnostics should use the typed report directly.
    """
    report = load_oracle_override_report(path)
    if report.rejections:
        details = "; ".join(
            f"index {row.index}: {row.reason_code}: {row.reason}"
            for row in report.rejections
        )
        raise ValueError(
            "oracle override load rejected one or more entries; "
            f"rule_id=finland.oracle_override.load; {details}"
        )
    return list(report.accepted_records)


def write_oracle_override_records(records: list[JsonRow], path: Path | None = None) -> Path:
    """Persist oracle-override records, normalised to ``_ORACLE_OVERRIDE_FIELDS``.

    Stable-ordered by ``(statute_id, target_address, rule_id)`` for
    deterministic diffs across operator edits. The schema is intentionally
    open (``override_kind`` / ``source_witness.kind`` are strings today);
    promoting them to typed enums is a follow-up once a corpus large
    enough to amplify review work has accumulated.
    """
    target = Path(path) if path is not None else default_oracle_overrides_path()
    target.parent.mkdir(parents=True, exist_ok=True)

    def _sort_key(r: JsonRow) -> tuple[str, str, str]:
        return (
            str(r.get("statute_id") or ""),
            str(r.get("target_address") or ""),
            str(r.get("rule_id") or ""),
        )

    normalized = [
        {field: record.get(field) for field in _ORACLE_OVERRIDE_FIELDS}
        for record in sorted(records, key=_sort_key)
    ]
    with target.open("w", encoding="utf-8") as f:
        yaml.safe_dump(
            normalized,
            f,
            allow_unicode=True,
            sort_keys=False,
            default_flow_style=False,
            width=120,
        )
    return target


def load_unresolvable_overrides(path: Path | None = None) -> list[JsonRow]:
    """Read unresolvable-corrigendum overlay records.

    REQUIRED: absence, read/parse failures and invalid record shapes refuse.
    An empty document has no records.
    """
    target = Path(path) if path is not None else default_unresolvable_overrides_path()
    return _load_required_yaml_records(
        target, effect=UNRESOLVABLE_ABSENT_EFFECT, validate=_validate_unresolvable_record,
    )


def load_source_defect_records(path: Path | None = None) -> list[JsonRow]:
    """Read fully checked source-defect fixes before amendment matching."""
    target = Path(path) if path is not None else default_source_defect_fixes_path()
    return _load_required_yaml_records(
        target, effect=SOURCE_DEFECT_ABSENT_EFFECT, validate=_validate_source_defect_record,
    )


def load_unresolvable_overlay_stable_ids(path: Path | None = None) -> set[str]:
    """Read stable IDs for unresolvable-corrigendum skip overlays.

    Use the same checked YAML records as tooling; a line scanner cannot
    establish that the required YAML input is usable.
    """
    return {record["stable_id"].strip() for record in load_unresolvable_overrides(path)}


def write_unresolvable_overrides(records: list[JsonRow], path: Path | None = None) -> Path:
    """Persist unresolvable-corrigendum overlay records.

    Stable-ordered by ``(amendment_id, stable_id, rule_id)`` for deterministic
    diffs across operator edits.
    """
    target = Path(path) if path is not None else default_unresolvable_overrides_path()
    target.parent.mkdir(parents=True, exist_ok=True)

    def _sort_key(r: JsonRow) -> tuple[str, str, str]:
        return (
            str(r.get("amendment_id") or ""),
            str(r.get("stable_id") or ""),
            str(r.get("rule_id") or ""),
        )

    normalized = [
        {field: record.get(field) for field in _UNRESOLVABLE_FIELDS}
        for record in sorted(records, key=_sort_key)
    ]
    with target.open("w", encoding="utf-8") as f:
        yaml.safe_dump(
            normalized,
            f,
            allow_unicode=True,
            sort_keys=False,
            default_flow_style=False,
            width=120,
        )
    return target
