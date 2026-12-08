"""Discover Riigi Teataja revisions, publication days and chronology from API JSON.

The public API JSON lanes state which consolidated revisions, publication days
and daily chronology rows the publisher reports.  They are discovery evidence,
not legal text: replay and comparison still read the act XML admitted through
:mod:`lawvm.estonia.rt_archive`, and no discovery result stands in for it.

Every discovery keeps the accounting the source supplied: the reported daily
total, the pages it read, every row it admitted and every condition that
prevented a complete-population claim.  A publication-part filter projects rows
after that accounting and never changes it.
"""

import json
import math
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from enum import StrEnum
from functools import cache, partial
from itertools import pairwise
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from lawvm.core.diagnostic_records import diagnostic_detail
from lawvm.core.frozen_values import FrozenDiagnosticValue, require_frozen_diagnostic_mapping
from lawvm.core.quirks_disposition import QuirksDisposition
from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.estonia.rt_archive import (
    RT_API,
    RTArchiveReader,
    RTSourceError,
    act_metadata,
    api_act_locator,
    legacy_act_locator,
    read_checked_span,
    read_rt_act,
)
from lawvm.estonia.rt_xml import RTExternalAttachmentsUnavailable, require_rt_embedded_attachments, rt_group_id


class RTDiscoveryStatus(StrEnum):
    """What a discovery result can claim about the population it reports."""

    COMPLETE = "complete"
    MISSING = "missing"
    MALFORMED = "malformed"
    INCOMPLETE = "incomplete"
    DUPLICATE = "duplicate"
    INCONSISTENT = "inconsistent"
    AMBIGUOUS_EMPTY = "ambiguous_empty"
    HISTORICAL = "historical"
    UNVERIFIED = "unverified"


# Least-claimable first: the first observed status names the primary blocker.
# ``COMPLETE`` is the fallthrough because it is the only status that claims the
# whole declared population was read.
_STATUS_PRECEDENCE: tuple[RTDiscoveryStatus, ...] = (
    RTDiscoveryStatus.MISSING,
    RTDiscoveryStatus.MALFORMED,
    RTDiscoveryStatus.INCONSISTENT,
    RTDiscoveryStatus.INCOMPLETE,
    RTDiscoveryStatus.HISTORICAL,
    RTDiscoveryStatus.DUPLICATE,
    RTDiscoveryStatus.AMBIGUOUS_EMPTY,
    RTDiscoveryStatus.UNVERIFIED,
    RTDiscoveryStatus.COMPLETE,
)

_MISSING_SOURCE_KINDS = frozenset({"missing_source", "missing_blob"})


def _worst_status(statuses: Iterable[RTDiscoveryStatus]) -> RTDiscoveryStatus:
    observed = set(statuses)
    for status in _STATUS_PRECEDENCE:
        if status in observed:
            return status
    return RTDiscoveryStatus.COMPLETE


@dataclass(frozen=True, slots=True)
class RTDiscoveryFinding:
    """A typed discovery finding: what the source showed and why it blocked a claim."""

    rule_id: str
    reason: str
    locator: str
    detail: dict[str, object] = field(default_factory=dict)
    family: str = "source_pathology"
    phase: str = "discovery"
    blocking: bool = True
    strict_disposition: str = "block"
    quirks_disposition: QuirksDisposition = QuirksDisposition.RECORD

    def as_detail(self) -> dict[str, FrozenDiagnosticValue]:
        payload: dict[str, FrozenDiagnosticValue] = dict(
            diagnostic_detail(
                rule_id=self.rule_id,
                family=self.family,
                phase=self.phase,
                reason=self.reason,
                blocking=self.blocking,
                strict_disposition=self.strict_disposition,
                quirks_disposition=self.quirks_disposition,
            )
        )
        payload["locator"] = self.locator
        payload["detail"] = require_frozen_diagnostic_mapping(self.detail, path="RTDiscoveryFinding.detail")
        return payload


def _finding(
    rule_id: str,
    reason: str,
    locator: str,
    detail: dict[str, object] | None = None,
    *,
    blocking: bool = True,
) -> RTDiscoveryFinding:
    return RTDiscoveryFinding(
        rule_id=rule_id,
        reason=reason,
        locator=locator,
        detail=detail or {},
        blocking=blocking,
        strict_disposition="block" if blocking else "record",
    )


def _source_finding(
    exc: RTSourceError, rule_id: str, locator: str, detail: dict[str, object] | None = None
) -> RTDiscoveryFinding:
    payload: dict[str, object] = {"source_error_kind": exc.kind, "source_error": exc.detail}
    payload.update(detail or {})
    return _finding(rule_id, exc.detail or exc.kind, locator, payload)


def _source_status(exc: RTSourceError) -> RTDiscoveryStatus:
    return RTDiscoveryStatus.MISSING if exc.kind in _MISSING_SOURCE_KINDS else RTDiscoveryStatus.MALFORMED


@cache
def _tallinn_zone() -> ZoneInfo:
    try:
        return ZoneInfo("Europe/Tallinn")
    except ZoneInfoNotFoundError as exc:
        raise RTSourceError(
            "missing_timezone_data", "Europe/Tallinn", "the Estonian effective-date calendar is unavailable"
        ) from exc


@dataclass(frozen=True, slots=True)
class RTInstant:
    """An RT wire instant with its exact text and its Estonian calendar date.

    Riigi Teataja writes a midnight Estonian effective moment as the previous
    day ``21:00Z`` (EEST) or ``22:00Z`` (EET).  The calendar date a reader or a
    point-in-time query uses is the Tallinn date, so it is carried next to the
    instant instead of being re-derived by truncating the UTC text.
    """

    raw: str
    utc: datetime
    legal_date: date


def parse_rt_instant(raw: object, locator: str, where: str) -> RTInstant:
    """Admit one RT timestamp with an explicit offset; refuse to guess a zone."""

    if type(raw) is not str or not raw.strip():
        raise RTSourceError("invalid_json_envelope", locator, f"{where} is not a timestamp: {raw!r}")
    text = raw.strip()
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise RTSourceError("invalid_json_envelope", locator, f"{where} is not ISO 8601: {text!r}") from exc
    if parsed.tzinfo is None:
        raise RTSourceError("invalid_json_envelope", locator, f"{where} has no UTC offset: {text!r}")
    utc = parsed.astimezone(UTC)
    return RTInstant(raw=text, utc=utc, legal_date=utc.astimezone(_tallinn_zone()).date())


_PUBLICATION_NOTICE = compile_classifier_regex(
    r"(RT (?:I|II|III|IV|V)(?: lisa)?), (\d{1,2})\.(\d{1,2})\.(\d{4}), (\d{1,6})",
    classifier_id="ee_rt_publication_notice",
    enable_prefilter=False,
)
_PUBLICATION_PART = compile_classifier_regex(
    r"RT (?:I|II|III|IV|V)(?: lisa)?",
    classifier_id="ee_rt_publication_part",
    enable_prefilter=False,
)


def validate_publication_part(part: str) -> str:
    """Accept only a Riigi Teataja part token, e.g. ``RT I``, ``RT III``, ``RT I lisa``."""

    if type(part) is not str or _PUBLICATION_PART.fullmatch(part) is None:
        raise ValueError(f"not a Riigi Teataja publication part: {part!r}")
    return part


@dataclass(frozen=True, slots=True)
class RTPublicationNotice:
    """``publicationNotice`` split into part, publication date and part number."""

    raw: str
    part: str
    day: date
    number: str


def parse_publication_notice(raw: object, locator: str, where: str) -> RTPublicationNotice:
    if type(raw) is not str:
        raise RTSourceError("invalid_json_envelope", locator, f"{where} is not a string: {raw!r}")
    text = raw.strip()
    match = _PUBLICATION_NOTICE.fullmatch(text)
    if match is None:
        raise RTSourceError("invalid_json_envelope", locator, f"{where} is not an RT citation: {text!r}")
    part, day_text, month_text, year_text, number = match.groups()
    try:
        day = date(int(year_text), int(month_text), int(day_text))
    except ValueError as exc:
        raise RTSourceError("invalid_json_envelope", locator, f"{where} names an impossible date: {text!r}") from exc
    return RTPublicationNotice(raw=text, part=part, day=day, number=number)


def normalize_publication_day(value: date | str) -> date:
    """Admit a publication day from a ``date`` or an exact ``YYYY-MM-DD`` string."""

    if type(value) is date:
        return value
    if type(value) is str:
        try:
            parsed = date.fromisoformat(value)
        except ValueError as exc:
            raise ValueError(f"publication day is not YYYY-MM-DD: {value!r}") from exc
        if parsed.isoformat() != value:
            raise ValueError(f"publication day is not YYYY-MM-DD: {value!r}")
        return parsed
    raise ValueError(f"publication day is not a date: {value!r}")


def redaction_list_locator(group: str) -> str:
    return f"{RT_API}/akt/{rt_group_id(group)}/redaktsioonid"


def publication_month_locator(year: int, month: int) -> str:
    if type(year) is not int or not 1900 <= year <= 2999:
        raise ValueError(f"publication year is not a four-digit year: {year!r}")
    if type(month) is not int or not 1 <= month <= 12:
        raise ValueError(f"publication month is not 1-12: {month!r}")
    return f"{RT_API}/akt/kronoloogia/kuupaevad?aasta={year}&kuu={month}"


def chronology_page_locator(day: date | str, offset: int) -> str:
    publication_day = normalize_publication_day(day)
    if type(offset) is not int or offset < 0:
        raise ValueError(f"chronology offset is not a non-negative count: {offset!r}")
    return f"{RT_API}/akt/kronoloogia?date={publication_day.isoformat()}&searchAfter={offset}"


class _DuplicateJSONKey(ValueError):
    """A JSON object repeats a member name, so its value would depend on decoder order."""

    def __init__(self, key: str) -> None:
        self.key = key
        super().__init__(f"duplicate object member {key!r}")


class _NonFiniteJSONNumber(ValueError):
    """A JSON envelope carries NaN or an infinity, which JSON does not define."""

    def __init__(self, token: str) -> None:
        self.token = token
        super().__init__(f"non-finite JSON number {token!r}")


def _closed_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise _DuplicateJSONKey(key)
        result[key] = value
    return result


def _reject_non_finite_constant(token: str) -> object:
    raise _NonFiniteJSONNumber(token)


def _finite_json_float(token: str) -> float:
    value = float(token)
    if not math.isfinite(value):
        raise _NonFiniteJSONNumber(token)
    return value


def admit_json(data: bytes, locator: str) -> object:
    """Admit archived JSON bytes without guessing which member or character was meant.

    The source lanes are small machine envelopes, so a repeated object member or
    a byte that is not UTF-8 is a source pathology rather than an encoding
    choice: ``{"kokku": 38, "kokku": 0}`` has no last-wins answer that a reader
    may rely on, and replacement characters would silently rewrite admitted
    content.  A ``NaN`` or infinity constant is refused at the same boundary:
    it is not JSON, and a typed envelope that ignores the member still carries a
    value a reader cannot reproduce.  The witness is decoded with replacement
    only for the diagnostic.
    """

    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        witness = data[:320].decode("utf-8", errors="replace")
        raise RTSourceError("invalid_utf8", locator, f"{exc}; response starts {witness!r}") from exc
    try:
        return json.loads(
            text,
            object_pairs_hook=_closed_object,
            parse_constant=_reject_non_finite_constant,
            parse_float=_finite_json_float,
        )
    except _DuplicateJSONKey as exc:
        raise RTSourceError("duplicate_object_key", locator, f"{exc}; response starts {text[:320]!r}") from exc
    except _NonFiniteJSONNumber as exc:
        raise RTSourceError("non_finite_json_constant", locator, f"{exc}; response starts {text[:320]!r}") from exc
    except ValueError as exc:
        raise RTSourceError("invalid_json", locator, f"{exc}; response starts {text[:320]!r}") from exc


def _json(data: bytes, locator: str) -> object:
    return admit_json(data, locator)


def _object(value: object, locator: str, where: str) -> dict[str, object]:
    if type(value) is not dict:
        raise RTSourceError("invalid_json_envelope", locator, f"{where} is not a JSON object: {type(value).__name__}")
    result: dict[str, object] = {}
    for key, item in value.items():
        if type(key) is not str:
            raise RTSourceError("invalid_json_envelope", locator, f"{where} has a non-string key: {key!r}")
        result[key] = item
    return result


def _array(value: object, locator: str, where: str) -> list[object]:
    if type(value) is not list:
        raise RTSourceError("invalid_json_envelope", locator, f"{where} is not a JSON array: {type(value).__name__}")
    result: list[object] = [item for item in value]
    return result


def _required(obj: dict[str, object], key: str, locator: str, where: str) -> object:
    if key not in obj:
        raise RTSourceError("invalid_json_envelope", locator, f"{where} has no {key!r}")
    return obj[key]


def _text(value: object, locator: str, where: str) -> str:
    if type(value) is not str:
        raise RTSourceError("invalid_json_envelope", locator, f"{where} is not a string: {value!r}")
    return value


def _revision(value: object, locator: str, where: str) -> str:
    if type(value) is not int or value <= 0:
        raise RTSourceError(
            "invalid_json_envelope", locator, f"{where} is not a positive integer act revision: {value!r}"
        )
    return str(value)


def _count(value: object, locator: str, where: str) -> int:
    if type(value) is not int or value < 0:
        raise RTSourceError("invalid_json_envelope", locator, f"{where} is not a row count: {value!r}")
    return value


def _optional_bool(obj: dict[str, object], key: str, locator: str, where: str) -> bool | None:
    value = obj.get(key)
    if value is None or type(value) is bool:
        return value
    raise RTSourceError("invalid_json_envelope", locator, f"{where}.{key} is not a boolean: {value!r}")


@dataclass(frozen=True, slots=True)
class RTRedactionEntry:
    """One consolidated revision from the redaction list of an act group."""

    revision: str
    effective: RTInstant | None
    published_at: RTInstant | None
    body_text_start: RTInstant | None
    in_force: bool | None
    not_yet_in_force: bool | None
    invalidated: bool | None


def decode_redaction_list(data: bytes, locator: str) -> tuple[tuple[RTRedactionEntry, ...], str | None]:
    """Admit a redaction-list envelope; refuse a shape that would lose revisions."""

    document = _object(_json(data, locator), locator, "redaction list")
    raw_entries = _array(_required(document, "redaktsioonid", locator, "redaction list"), locator, "redaktsioonid")
    entries: list[RTRedactionEntry] = []
    for index, item in enumerate(raw_entries):
        where = f"redaktsioonid[{index}]"
        entry = _object(item, locator, where)
        entries.append(
            RTRedactionEntry(
                revision=_revision(_required(entry, "id", locator, where), locator, f"{where}.id"),
                effective=_optional_instant(entry, "kehtivuseAlgus", locator, where),
                published_at=_optional_instant(entry, "avaldamiseKuupaev", locator, where),
                body_text_start=_optional_instant(entry, "tavatekstAlgus", locator, where),
                in_force=_optional_bool(entry, "onHetkelKehtivKuvada", locator, where),
                not_yet_in_force=_optional_bool(entry, "mitteJoustunud", locator, where),
                invalidated=_optional_bool(entry, "kehtivKehtetus", locator, where),
            )
        )
    current_raw = document.get("kehtivRedaktsioon")
    current = None if current_raw is None else _revision(current_raw, locator, "kehtivRedaktsioon")
    return tuple(entries), current


def _optional_instant(obj: dict[str, object], key: str, locator: str, where: str) -> RTInstant | None:
    value = obj.get(key)
    if value is None:
        return None
    return parse_rt_instant(value, locator, f"{where}.{key}")


class RTMemberDisposition(StrEnum):
    """What one exact act XML read establishes about a required group member."""

    CURRENT = "current"
    HISTORICAL = "historical"
    UNHELD = "unheld"
    REJECTED = "rejected"
    UNBOUND = "unbound"
    WRONG_GROUP = "wrong_group"


@dataclass(frozen=True, slots=True)
class RTMemberBinding:
    """One required revision read from its exact act XML locator.

    ``span_id``/``digest`` are retained for every read attempt that reached a
    span, so a rejected or historical member still names the bytes that were
    checked.  ``current`` says whether that span is the resolved head of its
    locator; ``current`` as a disposition means the read is both the resolved
    head and bound to the declared group.
    """

    role: str
    revision: str
    disposition: RTMemberDisposition
    locator: str
    lane: str
    span_id: int
    digest: str
    current: bool
    group: str
    reason: str

    @property
    def evidence(self) -> str:
        """The exact span fact a report prints for this member."""

        return (
            f"{self.revision}@{self.locator}#{self.span_id}:{self.digest or '-'}"
            f":current={str(self.current).lower()}:group={self.group or '-'}"
        )


def _member_lane(locator: str, revision: str) -> str:
    if locator == api_act_locator(revision):
        return "api_xml"
    if locator == legacy_act_locator(revision):
        return "legacy_xml"
    return "other"


def read_member_binding(
    archive: RTArchiveReader,
    revision: str,
    *,
    role: str,
    group: str | None,
    require_embedded_attachments: bool = False,
) -> RTMemberBinding:
    """Read one required act XML and record what it binds, without promoting it.

    ``group`` is the consolidation group the revision must belong to, or
    ``None`` when the read only has to establish the exact current revision
    (for example an amending act, which belongs to its own group).
    Pair inventory also requires embedded attachments; group discovery counts
    held member XML without claiming that the member is usable for replay.
    """

    try:
        act = read_rt_act(archive, revision)
    except RTSourceError as exc:
        unheld = exc.kind in _MISSING_SOURCE_KINDS
        return RTMemberBinding(
            role=role,
            revision=revision,
            disposition=RTMemberDisposition.UNHELD if unheld else RTMemberDisposition.REJECTED,
            locator=exc.locator,
            lane=_member_lane(exc.locator, revision),
            span_id=0,
            digest="",
            current=False,
            group="",
            reason=f"{exc.kind}: {exc.detail}" if exc.detail else exc.kind,
        )
    span = act.span
    found = ""
    disposition = RTMemberDisposition.CURRENT if act.current else RTMemberDisposition.HISTORICAL
    reason = "" if act.current else "the newest span for this revision was not admitted; an older valid span answered"
    if group is not None:
        try:
            found = act_metadata(act.value, span.locator, "terviktekstiGrupiID")
        except RTSourceError as exc:
            disposition = RTMemberDisposition.UNBOUND
            reason = f"group metadata is not bound: {exc.kind}"
        else:
            if not found:
                disposition = RTMemberDisposition.UNBOUND
                reason = "act XML carries no terviktekstiGrupiID"
            elif found != group:
                disposition = RTMemberDisposition.WRONG_GROUP
                reason = f"act XML reports terviktekstiGrupiID {found}"
    if require_embedded_attachments and disposition is RTMemberDisposition.CURRENT:
        try:
            require_rt_embedded_attachments(act.value, span.locator)
        except RTExternalAttachmentsUnavailable as exc:
            disposition = RTMemberDisposition.REJECTED
            reason = str(exc)
    return RTMemberBinding(
        role=role,
        revision=revision,
        disposition=disposition,
        locator=span.locator,
        lane=_member_lane(span.locator, revision),
        span_id=span.span_id,
        digest=span.digest,
        current=act.current,
        group=found,
        reason=reason,
    )


def _member_finding(
    rule_id: str, reason: str, locator: str, members: tuple[RTMemberBinding, ...], *, blocking: bool
) -> RTDiscoveryFinding:
    return _finding(
        rule_id,
        reason,
        locator,
        {"members": tuple(member.evidence for member in members)},
        blocking=blocking,
    )


@dataclass(frozen=True, slots=True)
class RTRedactionList:
    """Consolidated revisions a group reports, with the accounting behind the claim."""

    group: str
    locator: str
    entries: tuple[RTRedactionEntry, ...]
    current_revision: str | None
    discovery_status: RTDiscoveryStatus
    findings: tuple[RTDiscoveryFinding, ...]
    span_id: int = 0
    digest: str = ""
    current: bool = False
    list_status: RTDiscoveryStatus = RTDiscoveryStatus.COMPLETE
    members: tuple[RTMemberBinding, ...] = ()

    @property
    def revisions(self) -> tuple[str, ...]:
        return tuple(entry.revision for entry in self.entries)

    @property
    def members_checked(self) -> tuple[str, ...]:
        """Revisions whose exact act XML is current and group-bound."""

        return tuple(
            member.revision for member in self.members if member.disposition is RTMemberDisposition.CURRENT
        )

    @property
    def members_unheld(self) -> tuple[str, ...]:
        return tuple(
            member.revision for member in self.members if member.disposition is RTMemberDisposition.UNHELD
        )

    def revision_at(self, day: date | str) -> RTRedactionEntry | None:
        """Return the revision effective on ``day`` by its Estonian calendar date.

        When two revisions share that date the discovery is ``INCONSISTENT`` and
        this returns the first one in source order; it never picks by list order
        silently.
        """

        publication_day = normalize_publication_day(day)
        chosen: RTRedactionEntry | None = None
        chosen_date: date | None = None
        for entry in self.entries:
            if entry.effective is None or entry.effective.legal_date > publication_day:
                continue
            if chosen_date is None or entry.effective.legal_date > chosen_date:
                chosen, chosen_date = entry, entry.effective.legal_date
        return chosen


def discover_redaction_list(
    archive: RTArchiveReader, group: str, *, verify_members: bool = False
) -> RTRedactionList:
    """Read the archived redaction list of one act group.

    An empty list cannot be told apart from an unknown group in this response,
    so it is reported as ``AMBIGUOUS_EMPTY`` rather than as "no redactions".
    """

    locator = redaction_list_locator(group)
    statuses: list[RTDiscoveryStatus] = []
    findings: list[RTDiscoveryFinding] = []
    entries: tuple[RTRedactionEntry, ...] = ()
    current_revision: str | None = None
    span_id = 0
    digest = ""
    current = False
    try:
        checked = read_checked_span(archive, locator, lambda data: decode_redaction_list(data, locator))
    except RTSourceError as exc:
        statuses.append(_source_status(exc))
        findings.append(
            _source_finding(exc, _source_rule("ee_rt_redaction_list", _source_status(exc)), locator)
        )
    else:
        span_id, digest, current = checked.span.span_id, checked.span.digest, checked.current
        entries, current_revision = checked.value
        if not current:
            statuses.append(RTDiscoveryStatus.HISTORICAL)
            findings.append(
                _finding(
                    "ee_rt_redaction_list_historical",
                    "the newest archived redaction-list span was not admitted; an older valid span answered",
                    locator,
                    {"span_id": span_id},
                )
            )
        occurrences: dict[str, int] = {}
        for entry in entries:
            occurrences[entry.revision] = occurrences.get(entry.revision, 0) + 1
        duplicates = tuple(revision for revision, count in occurrences.items() if count > 1)
        if duplicates:
            statuses.append(RTDiscoveryStatus.DUPLICATE)
            findings.append(
                _finding(
                    "ee_rt_redaction_list_duplicate_revision",
                    "the list repeats a consolidated revision",
                    locator,
                    {"revisions": duplicates},
                )
            )
        undated = tuple(entry.revision for entry in entries if entry.effective is None)
        if undated:
            statuses.append(RTDiscoveryStatus.INCONSISTENT)
            findings.append(
                _finding(
                    "ee_rt_redaction_list_missing_effective",
                    "a listed revision has no effective start, so no point-in-time selection is possible",
                    locator,
                    {"revisions": undated},
                )
            )
        collisions: dict[date, list[str]] = {}
        for entry in entries:
            if entry.effective is not None:
                collisions.setdefault(entry.effective.legal_date, []).append(entry.revision)
        collided = {day: revisions for day, revisions in collisions.items() if len(revisions) > 1}
        if collided:
            statuses.append(RTDiscoveryStatus.INCONSISTENT)
            findings.append(
                _finding(
                    "ee_rt_redaction_list_effective_collision",
                    "two consolidated revisions of one group take effect on the same Estonian date",
                    locator,
                    {
                        "collisions": tuple(
                            f"{day.isoformat()}:{','.join(revisions)}" for day, revisions in collided.items()
                        )
                    },
                )
            )
        if not entries:
            statuses.append(RTDiscoveryStatus.AMBIGUOUS_EMPTY)
            findings.append(
                _finding(
                    "ee_rt_redaction_list_empty_ambiguous",
                    "an empty redaction list cannot be told apart from an unknown consolidation group",
                    locator,
                    {"group": group, "current_revision": current_revision},
                )
            )
        elif current_revision is not None and current_revision not in occurrences:
            statuses.append(RTDiscoveryStatus.INCONSISTENT)
            findings.append(
                _finding(
                    "ee_rt_redaction_list_current_not_member",
                    "the reported current revision is not one of the listed revisions",
                    locator,
                    {"current_revision": current_revision, "group": group},
                )
            )

    list_status = _worst_status(statuses)
    members: tuple[RTMemberBinding, ...] = ()
    if verify_members and entries:
        members = tuple(
            read_member_binding(archive, entry.revision, role="redaction_member", group=group) for entry in entries
        )
        by_disposition = _group_members(members)
        wrong_group = by_disposition[RTMemberDisposition.WRONG_GROUP]
        if wrong_group:
            statuses.append(RTDiscoveryStatus.INCONSISTENT)
            findings.append(
                _member_finding(
                    "ee_rt_redaction_list_member_group_mismatch",
                    "a listed revision's act XML reports another consolidation group",
                    locator,
                    wrong_group,
                    blocking=True,
                )
            )
        unbound = by_disposition[RTMemberDisposition.UNBOUND]
        if unbound:
            findings.append(
                _member_finding(
                    "ee_rt_redaction_list_member_unbound",
                    "a listed revision's act XML carries no usable consolidation-group binding",
                    locator,
                    unbound,
                    blocking=True,
                )
            )
        historical = by_disposition[RTMemberDisposition.HISTORICAL]
        if historical:
            findings.append(
                _member_finding(
                    "ee_rt_redaction_list_member_historical",
                    "a listed revision's newest act XML span was not admitted; an older valid span answered",
                    locator,
                    historical,
                    blocking=True,
                )
            )
        rejected = by_disposition[RTMemberDisposition.REJECTED]
        if rejected:
            findings.append(
                _member_finding(
                    "ee_rt_redaction_list_member_rejected",
                    "a listed revision's act XML bytes were held but refused",
                    locator,
                    rejected,
                    blocking=True,
                )
            )
        unheld = by_disposition[RTMemberDisposition.UNHELD]
        if unheld:
            findings.append(
                _member_finding(
                    "ee_rt_redaction_list_members_unheld",
                    "no act XML was held for these listed revisions, so their group binding stays unverified",
                    locator,
                    unheld,
                    blocking=False,
                )
            )
        if len(members) != len(by_disposition[RTMemberDisposition.CURRENT]):
            statuses.append(RTDiscoveryStatus.UNVERIFIED)

    return RTRedactionList(
        group=group,
        locator=locator,
        entries=entries,
        current_revision=current_revision,
        discovery_status=_worst_status(statuses),
        findings=tuple(findings),
        span_id=span_id,
        digest=digest,
        current=current,
        list_status=list_status,
        members=members,
    )


def _source_rule(prefix: str, source_status: RTDiscoveryStatus) -> str:
    return f"{prefix}_{'missing' if source_status is RTDiscoveryStatus.MISSING else 'malformed'}"


def _group_members(
    members: tuple[RTMemberBinding, ...],
) -> dict[RTMemberDisposition, tuple[RTMemberBinding, ...]]:
    grouped: dict[RTMemberDisposition, list[RTMemberBinding]] = {disposition: [] for disposition in RTMemberDisposition}
    for member in members:
        grouped[member.disposition].append(member)
    return {disposition: tuple(found) for disposition, found in grouped.items()}


@dataclass(frozen=True, slots=True)
class RTPublicationMonth:
    """Publication days of one calendar month, with their admission status."""

    year: int
    month: int
    locator: str
    days: tuple[date, ...]
    discovery_status: RTDiscoveryStatus
    findings: tuple[RTDiscoveryFinding, ...]
    span_id: int = 0
    digest: str = ""
    current: bool = False


def decode_publication_month(data: bytes, locator: str) -> tuple[date, ...]:
    """Admit the publication-day array; each element must be an exact ISO day."""

    items = _array(_json(data, locator), locator, "publication days")
    days: list[date] = []
    for index, item in enumerate(items):
        text = _text(item, locator, f"publication days[{index}]")
        try:
            days.append(normalize_publication_day(text))
        except ValueError as exc:
            raise RTSourceError(
                "invalid_json_envelope", locator, f"publication days[{index}]: {exc}"
            ) from exc
    return tuple(days)


def discover_publication_month(archive: RTArchiveReader, year: int, month: int) -> RTPublicationMonth:
    """Read the archived publication days of one month."""

    locator = publication_month_locator(year, month)
    statuses: list[RTDiscoveryStatus] = []
    findings: list[RTDiscoveryFinding] = []
    days: tuple[date, ...] = ()
    span_id = 0
    digest = ""
    current = False
    try:
        checked = read_checked_span(archive, locator, lambda data: decode_publication_month(data, locator))
    except RTSourceError as exc:
        statuses.append(_source_status(exc))
        findings.append(
            _source_finding(exc, _source_rule("ee_rt_publication_month", _source_status(exc)), locator)
        )
    else:
        span_id, digest, current = checked.span.span_id, checked.span.digest, checked.current
        days = checked.value
        if not current:
            statuses.append(RTDiscoveryStatus.HISTORICAL)
            findings.append(
                _finding(
                    "ee_rt_publication_month_historical",
                    "the newest archived publication-day span was not admitted; an older valid span answered",
                    locator,
                    {"span_id": span_id},
                )
            )
        occurrences: dict[date, int] = {}
        for day in days:
            occurrences[day] = occurrences.get(day, 0) + 1
        duplicates = tuple(sorted(day.isoformat() for day, count in occurrences.items() if count > 1))
        if duplicates:
            statuses.append(RTDiscoveryStatus.DUPLICATE)
            findings.append(
                _finding(
                    "ee_rt_publication_month_duplicate_day",
                    "the month repeats a publication day",
                    locator,
                    {"days": duplicates},
                )
            )
        outside = tuple(day.isoformat() for day in days if (day.year, day.month) != (year, month))
        if outside:
            statuses.append(RTDiscoveryStatus.INCONSISTENT)
            findings.append(
                _finding(
                    "ee_rt_publication_month_day_outside_month",
                    "the response carries publication days of another month",
                    locator,
                    {"year": year, "month": month, "days": outside},
                )
            )
    return RTPublicationMonth(
        year=year,
        month=month,
        locator=locator,
        days=days,
        discovery_status=_worst_status(statuses),
        findings=tuple(findings),
        span_id=span_id,
        digest=digest,
        current=current,
    )


@dataclass(frozen=True, slots=True)
class RTChronologyRow:
    """One daily chronology row for a publication notice."""

    revision: str
    publication_notice: RTPublicationNotice
    published_at: RTInstant
    validity_start: RTInstant | None
    validity_end: RTInstant | None
    text_type: str
    publication_status: str
    invalidated: bool | None


@dataclass(frozen=True, slots=True)
class RTChronologyPage:
    """One stored chronology page and the total the page reports."""

    day: date
    offset: int
    locator: str
    reported_total: int
    rows: tuple[RTChronologyRow, ...]
    span_id: int
    digest: str
    current: bool


@dataclass(frozen=True, slots=True)
class RTDayCollectionPage:
    """One page a writer declares it requested for a day collection."""

    offset: int
    span_id: int
    digest: str

    def __post_init__(self) -> None:
        if type(self.offset) is not int or self.offset < 0:
            raise ValueError(f"collection page offset is not a non-negative count: {self.offset!r}")
        if type(self.span_id) is not int or self.span_id <= 0:
            raise ValueError(f"collection page span id is not a positive id: {self.span_id!r}")
        if type(self.digest) is not str or not self.digest:
            raise ValueError(f"collection page digest is not a content digest: {self.digest!r}")


@dataclass(frozen=True, slots=True)
class RTDayCollection:
    """Acquisition evidence that a day's pages belong to one attempted read.

    A pin freezes bytes per locator; it does not say that the pages of a day
    were requested, received and ordered in one attempt.  This record carries
    that claim from the writer: the request day, the ordered page offsets it
    asked for, and the exact span and digest it received for each.  A discovery
    that cannot match its reads to one such record reports the day unverified.
    The match is two-way: a read offset the record does not declare and a
    declared offset the read never produced are both refusals.
    """

    collection_id: str
    day: date
    pages: tuple[RTDayCollectionPage, ...]

    def __post_init__(self) -> None:
        if type(self.collection_id) is not str or not self.collection_id:
            raise ValueError(f"day collection has no acquisition id: {self.collection_id!r}")
        if type(self.day) is not date:
            raise ValueError(f"day collection names no publication day: {self.day!r}")
        if not self.pages:
            raise ValueError("day collection declares no pages")
        offsets = [page.offset for page in self.pages]
        if offsets[0] != 0:
            raise ValueError(f"day collection does not start at offset 0: {offsets!r}")
        if any(left >= right for left, right in pairwise(offsets)):
            raise ValueError(f"day collection page offsets are not strictly increasing: {offsets!r}")


@dataclass(frozen=True, slots=True)
class RTChronologyDiscovery:
    """Daily chronology rows with the pagination accounting behind them."""

    day: date
    pages: tuple[RTChronologyPage, ...]
    reported_total: int | None
    discovery_status: RTDiscoveryStatus
    findings: tuple[RTDiscoveryFinding, ...]
    collection_id: str = ""
    collection_bound: bool = False

    @property
    def rows(self) -> tuple[RTChronologyRow, ...]:
        return tuple(row for page in self.pages for row in page.rows)

    @property
    def accounted_rows(self) -> int:
        return sum(len(page.rows) for page in self.pages)

    @property
    def unaccounted_rows(self) -> int:
        return 0 if self.reported_total is None else self.reported_total - self.accounted_rows

    @property
    def excess_rows(self) -> int:
        return max(0, -self.unaccounted_rows)

    def rows_for_parts(self, parts: Iterable[str]) -> tuple[RTChronologyRow, ...]:
        """Project rows of the named RT parts; accounting stays over all parts."""

        wanted = frozenset(validate_publication_part(part) for part in parts)
        return tuple(row for row in self.rows if row.publication_notice.part in wanted)


def decode_chronology_page(data: bytes, locator: str) -> tuple[int, tuple[RTChronologyRow, ...]]:
    """Admit one chronology page: reported total plus typed publication rows."""

    document = _object(_json(data, locator), locator, "chronology page")
    total = _count(_required(document, "kokku", locator, "chronology page"), locator, "kokku")
    raw_rows = _array(_required(document, "tulemused", locator, "chronology page"), locator, "tulemused")
    rows: list[RTChronologyRow] = []
    for index, item in enumerate(raw_rows):
        where = f"tulemused[{index}]"
        row = _object(item, locator, where)
        rows.append(
            RTChronologyRow(
                revision=_revision(_required(row, "id", locator, where), locator, f"{where}.id"),
                publication_notice=parse_publication_notice(
                    _required(row, "publicationNotice", locator, where), locator, f"{where}.publicationNotice"
                ),
                published_at=parse_rt_instant(
                    _required(row, "avaldamiseKp", locator, where), locator, f"{where}.avaldamiseKp"
                ),
                validity_start=_optional_instant(row, "validityDateStart", locator, where),
                validity_end=_optional_instant(row, "validityDateEnd", locator, where),
                text_type=_text(_required(row, "tekstiliik", locator, where), locator, f"{where}.tekstiliik"),
                publication_status=_text(_required(row, "status", locator, where), locator, f"{where}.status"),
                invalidated=_optional_bool(row, "kehtivKehtetus", locator, where),
            )
        )
    return total, tuple(rows)


def discover_chronology(
    archive: RTArchiveReader, day: date | str, *, collection: RTDayCollection | None = None
) -> RTChronologyDiscovery:
    """Read one publication day's chronology pages from the archive.

    The refresh stops as soon as the fetched row count reaches ``kokku`` and
    never stores the terminal page the API would return for the next offset, so
    a complete result is claimed from the reported total and the requested
    offsets, not from a terminal empty page.

    Per-locator arithmetic cannot show that those offsets were read in one
    attempt.  A complete claim therefore also requires ``collection``: the
    writer's record of the exact request day, offsets, spans and digests of
    that day's read.  Without it the rows are still accounted, but the
    discovery is ``UNVERIFIED``.  A declared offset that no read produced also
    prevents the match; the recorded rows are kept either way.
    """

    publication_day = normalize_publication_day(day)
    pages: list[RTChronologyPage] = []
    findings: list[RTDiscoveryFinding] = []
    statuses: list[RTDiscoveryStatus] = []
    attempted_offsets: list[int] = []
    stale_offsets: list[int] = []
    reported_total: int | None = None
    offset = 0
    while reported_total is None or sum(len(page.rows) for page in pages) < reported_total:
        attempted_offsets.append(offset)
        locator = chronology_page_locator(publication_day, offset)
        try:
            checked = read_checked_span(archive, locator, partial(decode_chronology_page, locator=locator))
        except RTSourceError as exc:
            source_status = _source_status(exc)
            if offset == 0:
                page_status = source_status
            else:
                page_status = (
                    RTDiscoveryStatus.INCOMPLETE if source_status is RTDiscoveryStatus.MISSING else source_status
                )
            statuses.append(page_status)
            rule = (
                "ee_rt_chronology_page_malformed"
                if source_status is RTDiscoveryStatus.MALFORMED
                else "ee_rt_chronology_page_missing"
            )
            findings.append(_source_finding(exc, rule, locator, {"offset": offset}))
            break
        total, rows = checked.value
        pages.append(
            RTChronologyPage(
                day=publication_day,
                offset=offset,
                locator=locator,
                reported_total=total,
                rows=rows,
                span_id=checked.span.span_id,
                digest=checked.span.digest,
                current=checked.current,
            )
        )
        if not checked.current:
            stale_offsets.append(offset)
        if reported_total is None:
            reported_total = total
        elif total != reported_total:
            statuses.append(RTDiscoveryStatus.INCONSISTENT)
            findings.append(
                _finding(
                    "ee_rt_chronology_total_mismatch",
                    "pagination pages report different totals for the same publication day",
                    locator,
                    {"offset": offset, "first_total": reported_total, "page_total": total},
                )
            )
            break
        offset += len(rows)
        if not rows and offset < reported_total:
            statuses.append(RTDiscoveryStatus.INCONSISTENT)
            findings.append(
                _finding(
                    "ee_rt_chronology_empty_page",
                    "an empty page arrived before the reported total was fetched",
                    locator,
                    {"offset": offset, "reported_total": reported_total},
                )
            )
            break
        if offset > reported_total:
            statuses.append(RTDiscoveryStatus.INCONSISTENT)
            findings.append(
                _finding(
                    "ee_rt_chronology_over_total",
                    "a page delivered more rows than the reported total allows",
                    locator,
                    {"offset": offset, "reported_total": reported_total},
                )
            )
            break

    if stale_offsets:
        statuses.append(RTDiscoveryStatus.HISTORICAL)
        findings.append(
            _finding(
                "ee_rt_chronology_page_historical",
                "a rejected newest chronology page span was answered by an older valid span",
                chronology_page_locator(publication_day, stale_offsets[0]),
                {"offsets": tuple(stale_offsets)},
            )
        )

    collection_bound = False
    if collection is None:
        statuses.append(RTDiscoveryStatus.UNVERIFIED)
        findings.append(
            _finding(
                "ee_rt_chronology_collection_unbound",
                "the day's pages were read from per-locator archive heads; no admitted acquisition record binds them to one day collection",
                chronology_page_locator(publication_day, 0),
                {
                    "day": publication_day.isoformat(),
                    "reported_total": reported_total,
                    "accounted_rows": sum(len(page.rows) for page in pages),
                    "pages": _page_evidence(pages),
                },
            )
        )
    else:
        collection_statuses, collection_findings, collection_bound = _verify_day_collection(
            publication_day, pages, collection, attempted_offsets=tuple(attempted_offsets)
        )
        statuses.extend(collection_statuses)
        findings.extend(collection_findings)

    rows = tuple(row for page in pages for row in page.rows)
    occurrences: dict[str, int] = {}
    for row in rows:
        occurrences[row.revision] = occurrences.get(row.revision, 0) + 1
    duplicates = tuple(revision for revision, count in occurrences.items() if count > 1)
    if duplicates:
        statuses.append(RTDiscoveryStatus.DUPLICATE)
        findings.append(
            _finding(
                "ee_rt_chronology_duplicate_revision",
                "the day's pages report the same act revision more than once",
                chronology_page_locator(publication_day, 0),
                {"revisions": duplicates, "accounted_rows": len(rows)},
            )
        )
    outside = tuple(
        f"{row.revision}:{row.publication_notice.raw}"
        for row in rows
        if row.publication_notice.day != publication_day
    )
    if outside:
        statuses.append(RTDiscoveryStatus.INCONSISTENT)
        findings.append(
            _finding(
                "ee_rt_chronology_row_outside_day",
                "a chronology row is published on another day than the page requested",
                chronology_page_locator(publication_day, 0),
                {"day": publication_day.isoformat(), "rows": outside},
            )
        )
    instant_mismatch = tuple(
        f"{row.revision}:{row.publication_notice.raw}:{row.published_at.legal_date.isoformat()}"
        for row in rows
        if row.published_at.legal_date != row.publication_notice.day
    )
    if instant_mismatch:
        statuses.append(RTDiscoveryStatus.INCONSISTENT)
        findings.append(
            _finding(
                "ee_rt_chronology_publication_instant_mismatch",
                "the publication instant's Estonian date disagrees with the row's publication notice",
                chronology_page_locator(publication_day, 0),
                {"rows": instant_mismatch},
            )
        )

    accounted = sum(len(page.rows) for page in pages)
    bound = collection_bound and reported_total is not None and accounted == reported_total
    return RTChronologyDiscovery(
        day=publication_day,
        pages=tuple(pages),
        reported_total=reported_total,
        discovery_status=_worst_status(statuses),
        findings=tuple(findings),
        collection_id=collection.collection_id if collection is not None else "",
        collection_bound=bound,
    )


def _page_evidence(pages: list[RTChronologyPage] | tuple[RTChronologyPage, ...]) -> tuple[str, ...]:
    return tuple(f"{page.offset}:{page.span_id}:{page.digest}:current={str(page.current).lower()}" for page in pages)


def _verify_day_collection(
    publication_day: date,
    pages: list[RTChronologyPage],
    collection: RTDayCollection,
    *,
    attempted_offsets: tuple[int, ...] = (),
) -> tuple[list[RTDiscoveryStatus], list[RTDiscoveryFinding], bool]:
    """Bind every read page to the writer's record of one day attempt.

    A read that produced no page is not an early exit: offset 0 keeps the source
    failure ``discover_chronology`` recorded for it, and every other declared
    offset the attempt never reached is named here as unattempted, so a failed
    day cannot be reported as a matching collection.
    """

    statuses: list[RTDiscoveryStatus] = []
    findings: list[RTDiscoveryFinding] = []
    locator = chronology_page_locator(publication_day, 0)
    if collection.day != publication_day:
        statuses.append(RTDiscoveryStatus.INCONSISTENT)
        findings.append(
            _finding(
                "ee_rt_chronology_collection_day_mismatch",
                "the admitted day collection records another publication day than the one requested",
                locator,
                {
                    "requested_day": publication_day.isoformat(),
                    "collection_id": collection.collection_id,
                    "collection_day": collection.day.isoformat(),
                },
            )
        )
        return statuses, findings, False

    declared = {page.offset: page for page in collection.pages}
    read_offsets = tuple(page.offset for page in pages)
    unlisted = tuple(offset for offset in read_offsets if offset not in declared)
    if unlisted:
        statuses.append(RTDiscoveryStatus.INCONSISTENT)
        findings.append(
            _finding(
                "ee_rt_chronology_collection_page_unlisted",
                "a page was read at an offset the admitted day collection did not request",
                locator,
                {
                    "collection_id": collection.collection_id,
                    "day": publication_day.isoformat(),
                    "offsets": unlisted,
                    "declared_offsets": tuple(sorted(declared)),
                },
            )
        )
    attempted = frozenset((*read_offsets, *attempted_offsets))
    unread = tuple(offset for offset in sorted(declared) if offset not in attempted)
    if unread:
        statuses.append(RTDiscoveryStatus.INCONSISTENT)
        findings.append(
            _finding(
                "ee_rt_chronology_collection_page_unread",
                "the admitted day collection declared an offset the day's read never produced",
                chronology_page_locator(publication_day, unread[0]),
                    {
                        "collection_id": collection.collection_id,
                        "day": publication_day.isoformat(),
                        "offsets": unread,
                        "declared_offsets": tuple(sorted(declared)),
                        "read_offsets": read_offsets,
                    },
            )
        )
    mismatched = tuple(
        f"{page.offset}:declared={declared[page.offset].span_id}/{declared[page.offset].digest}:"
        f"read={page.span_id}/{page.digest}"
        for page in pages
        if page.offset in declared
        and (declared[page.offset].span_id, declared[page.offset].digest) != (page.span_id, page.digest)
    )
    if mismatched:
        statuses.append(RTDiscoveryStatus.INCONSISTENT)
        findings.append(
            _finding(
                "ee_rt_chronology_collection_span_mismatch",
                "a read page is not the span the admitted day collection recorded",
                locator,
                {
                    "collection_id": collection.collection_id,
                    "day": publication_day.isoformat(),
                    "pages": mismatched,
                },
            )
        )
    # A collection with no decoded page has no read that could match it; the
    # caller must not read `not unread` here as agreement.
    bound = bool(pages) and not unlisted and not unread and not mismatched
    return statuses, findings, bound
