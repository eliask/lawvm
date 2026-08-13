"""House of Representatives ``制定法律`` acquisition lane.

The House publishes enacted Acts separately from the e-Gov consolidated-work
catalog.  This module acquires the session indexes and, when requested, exact
enacted-text pages.  The House manifestation is stored under its own source
role; it is never silently relabelled as a Gazette or e-Gov source.
"""

from __future__ import annotations

import json
import re
import subprocess
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import quote, urljoin

from lawvm.japan.models import (
    JPFetchFailure,
    JapanApiPayloadError,
    JapanNetworkError,
    JapanRevisionIdError,
    parse_law_history,
)
from lawvm.japan.sources import (
    open_japan_farchive_writer,
    resolve_japan_farchive_path,
)

if TYPE_CHECKING:
    from farchive import Farchive


HOUSE_ROOT_URL = "https://www.shugiin.go.jp/internet/itdb_housei.nsf/html/"
HOUSE_BASE_URL = f"{HOUSE_ROOT_URL}housei/"
HOUSE_MENU_URL = f"{HOUSE_BASE_URL}menu_all.htm"
_SESSION_RE = re.compile(r"(?:^|/)(?:kaiji|kai)0*(?P<number>\d+)_l\.htm$", re.I)
_HOUSE_TEXT_RE = re.compile(
    r"(?:^|/)(?:housei|houritsu)/[^/?#]+\.htm(?:$|[?#])"
    r"|(?:^|/)\d{8,}\.htm(?:$|[?#])",
    re.I,
)
_ACT_LAW_NUMBER_RE = re.compile(
    r"((?:明治|大正|昭和|平成|令和)\s*[^\s、。]*?年法律第[^\s、。]+号)"
)
_ERA_YEAR_RE = re.compile(r"(明治|大正|昭和|平成|令和)\s*([0-9０-９]+)")


@dataclass(frozen=True, slots=True)
class JPHouseSession:
    session_number: int
    label: str
    url: str

    def locator(self) -> str:
        return f"jp://source/house/session/{self.session_number:03d}/index.html"


@dataclass(frozen=True, slots=True)
class JPHouseAct:
    session_number: int
    promulgation_text: str
    law_number: str
    title: str
    text_url: str

    @property
    def source_key(self) -> str:
        return f"{self.session_number}:{self.law_number}:{self.text_url}"

    @property
    def locator_key(self) -> str:
        return quote(self.source_key, safe="")

    def record_locator(self) -> str:
        return f"jp://source/house/act/{self.locator_key}/record.json"

    def text_locator(self) -> str:
        return f"jp://source/house/act/{self.locator_key}/text.html"

    def as_dict(self) -> dict[str, object]:
        return {
            "session_number": self.session_number,
            "promulgation_text": self.promulgation_text,
            "law_number": self.law_number,
            "title": self.title,
            "text_url": self.text_url,
            "source_key": self.source_key,
            "record_locator": self.record_locator(),
            "text_locator": self.text_locator(),
        }


@dataclass(frozen=True, slots=True)
class JapanHouseOptions:
    db_path: Path | None = None
    min_interval_seconds: float = 2.0
    max_sessions: int | None = None
    target_law_numbers: tuple[str, ...] = ()
    from_egov_history: bool = True
    fetch_texts: bool = True
    progress_every: int = 10

    def __post_init__(self) -> None:
        if self.min_interval_seconds < 0:
            raise ValueError("min_interval_seconds cannot be negative")
        if self.max_sessions is not None and self.max_sessions <= 0:
            raise ValueError("max_sessions must be positive when supplied")
        if self.progress_every <= 0:
            raise ValueError("progress_every must be positive")


@dataclass(slots=True)
class JapanHouseReport:
    destination: str
    sessions_seen: int = 0
    sessions_fetched: int = 0
    acts_indexed: int = 0
    texts_fetched: int = 0
    texts_cached: int = 0
    failure_count: int = 0
    failures: list[JPFetchFailure] = field(default_factory=list)
    target_count: int = 0
    started_at: str = ""
    ended_at: str | None = None

    def as_dict(self) -> dict[str, object]:
        return {
            "destination": self.destination,
            "sessions_seen": self.sessions_seen,
            "sessions_fetched": self.sessions_fetched,
            "acts_indexed": self.acts_indexed,
            "texts_fetched": self.texts_fetched,
            "texts_cached": self.texts_cached,
            "failure_count": self.failure_count,
            "failures": [failure.as_dict() for failure in self.failures[-100:]],
            "target_count": self.target_count,
            "started_at": self.started_at,
            "ended_at": self.ended_at,
        }


def parse_house_session_menu(raw: bytes, *, base_url: str = HOUSE_BASE_URL) -> tuple[JPHouseSession, ...]:
    parser = _AnchorParser()
    parser.feed(_decode_html(raw))
    sessions: dict[int, JPHouseSession] = {}
    for anchor in parser.anchors:
        href = urljoin(base_url, anchor.href)
        match = _SESSION_RE.search(anchor.href)
        if match is None:
            continue
        number = int(match.group("number"))
        sessions[number] = JPHouseSession(
            session_number=number,
            label=_clean_text(anchor.text),
            url=href,
        )
    return tuple(sessions[number] for number in sorted(sessions, reverse=True))


def parse_house_session_page(
    raw: bytes, *, session_number: int, base_url: str = HOUSE_ROOT_URL
) -> tuple[JPHouseAct, ...]:
    parser = _TableParser()
    parser.feed(_decode_html(raw))
    acts: list[JPHouseAct] = []
    seen: set[str] = set()
    for row in parser.rows:
        if len(row.cells) < 3:
            continue
        href = next((item for item in row.hrefs if _HOUSE_TEXT_RE.search(item)), None)
        if href is None:
            continue
        cells = tuple(_clean_text(cell) for cell in row.cells)
        law_number = _extract_act_law_number(cells[2]) or _compose_law_number(
            cells[0], cells[1]
        )
        title = cells[2]
        if not law_number or not title:
            continue
        act = JPHouseAct(
            session_number=session_number,
            promulgation_text=cells[0],
            law_number=law_number,
            title=title,
            text_url=urljoin(base_url, href),
        )
        if act.source_key in seen:
            continue
        seen.add(act.source_key)
        acts.append(act)
    return tuple(acts)


def acquire_japan_house(options: JapanHouseOptions | None = None) -> JapanHouseReport:
    """Acquire House session indexes and target enacted Act texts."""
    if options is None:
        options = JapanHouseOptions()
    if options.db_path is None:
        destination, _rule = resolve_japan_farchive_path()
    else:
        destination = options.db_path
    writer = open_japan_farchive_writer(destination)
    archive = writer.__enter__()
    report = JapanHouseReport(
        destination=str(destination),
        started_at=datetime.now(timezone.utc).isoformat(),
    )
    try:
        _store_house_report(archive, report, kind="japan_house_acquisition_run")
        targets = {_normalize_law_number(value) for value in options.target_law_numbers}
        if options.from_egov_history:
            targets.update(_egov_amending_law_numbers(archive))
        report.target_count = len(targets)
        menu_raw = archive.get("jp://source/house/menu.html")
        if menu_raw is None:
            try:
                menu_raw = _fetch_url(HOUSE_MENU_URL, options.min_interval_seconds)
            except JapanNetworkError as exc:
                _record_failure(
                    archive,
                    report,
                    JPFetchFailure(
                        phase="house_menu",
                        url=HOUSE_MENU_URL,
                        locator="jp://source/house/menu.html",
                        rule_id="japan_house_menu_fetch_failed",
                        reason=str(exc),
                        detail=exc.detail,
                    ),
                )
                report.ended_at = datetime.now(timezone.utc).isoformat()
                _store_house_report(archive, report, kind="japan_house_acquisition_summary")
                return report
            archive.store(
                "jp://source/house/menu.html",
                menu_raw,
                storage_class="html",
                metadata={
                    "kind": "japan_house_session_menu",
                    "source_role": "official_enacted_act_index",
                    "source_url": HOUSE_MENU_URL,
                },
            )
        sessions = parse_house_session_menu(menu_raw)
        if options.max_sessions is not None:
            sessions = sessions[: options.max_sessions]
        for index, session in enumerate(sessions, start=1):
            report.sessions_seen += 1
            raw = archive.get(session.locator())
            if raw is None:
                try:
                    raw = _fetch_url(session.url, options.min_interval_seconds)
                except JapanNetworkError as exc:
                    _record_failure(
                        archive,
                        report,
                        JPFetchFailure(
                            phase="house_session",
                            url=session.url,
                            locator=session.locator(),
                            rule_id="japan_house_session_fetch_failed",
                            reason=str(exc),
                            detail=exc.detail,
                        ),
                    )
                    continue
                archive.store(
                    session.locator(),
                    raw,
                    storage_class="html",
                    metadata={
                        "kind": "japan_house_session_index",
                        "source_role": "official_enacted_act_index",
                        "source_url": session.url,
                        "session_number": session.session_number,
                    },
                )
                report.sessions_fetched += 1
            acts = parse_house_session_page(
                raw, session_number=session.session_number, base_url=session.url
            )
            report.acts_indexed += len(acts)
            for act in acts:
                archive.store(
                    act.record_locator(),
                    _json_bytes(act.as_dict()),
                    storage_class="json",
                    metadata={
                        "kind": "japan_house_enacted_act_record",
                        "source_role": "official_enacted_act_index",
                        "source_url": act.text_url,
                        "session_number": act.session_number,
                        "law_number": act.law_number,
                    },
                )
                if not options.fetch_texts or _normalize_law_number(act.law_number) not in targets:
                    continue
                if archive.get(act.text_locator()) is not None:
                    report.texts_cached += 1
                    continue
                try:
                    text_raw = _fetch_url(act.text_url, options.min_interval_seconds)
                except JapanNetworkError as exc:
                    _record_failure(
                        archive,
                        report,
                        JPFetchFailure(
                            phase="house_act",
                            url=act.text_url,
                            locator=act.text_locator(),
                            rule_id="japan_house_act_fetch_failed",
                            reason=str(exc),
                            detail=exc.detail,
                        ),
                    )
                    continue
                archive.store(
                    act.text_locator(),
                    text_raw,
                    storage_class="html",
                    metadata={
                        "kind": "japan_house_enacted_act_text",
                        "source_role": "official_enacted_act_text",
                        "source_url": act.text_url,
                        "session_number": act.session_number,
                        "law_number": act.law_number,
                        "title": act.title,
                    },
                )
                report.texts_fetched += 1
            if index % options.progress_every == 0:
                archive.store(
                    "jp://acquisition/japan-house-latest.json",
                    _json_bytes(report.as_dict()),
                    storage_class="json",
                    metadata={"kind": "japan_house_acquisition_progress"},
                )
                print(
                    f"  House sessions={report.sessions_seen:,} "
                    f"acts={report.acts_indexed:,} targets={report.target_count:,} "
                    f"texts={report.texts_fetched:,} failures={report.failure_count:,}",
                    flush=True,
                )
        report.ended_at = datetime.now(timezone.utc).isoformat()
        archive.store(
            "jp://acquisition/japan-house-latest.json",
            _json_bytes(report.as_dict()),
            storage_class="json",
            metadata={"kind": "japan_house_acquisition_summary"},
        )
        return report
    except BaseException as exc:
        _record_unhandled_house_failure(archive, report, exc)
        raise
    finally:
        writer.__exit__(None, None, None)


def _egov_amending_law_numbers(archive: "Farchive") -> set[str]:
    numbers: set[str] = set()
    for locator in archive.locators("jp://law/%/history.json"):
        raw = archive.get(locator)
        if raw is None:
            continue
        try:
            history = parse_law_history(raw, endpoint=locator)
        except (JapanApiPayloadError, JapanRevisionIdError):
            continue
        for revision in history.revisions:
            if revision.law_type == "Act" and revision.amendment_law_num:
                numbers.add(_normalize_law_number(revision.amendment_law_num))
    return numbers


def _normalize_law_number(value: str) -> str:
    return "".join(value.split()).replace("　", "")


def _extract_act_law_number(title: str) -> str | None:
    match = _ACT_LAW_NUMBER_RE.search(title)
    return match.group(1) if match is not None else None


def _compose_law_number(promulgation_text: str, number_text: str) -> str:
    """Build the House's canonical era/year/Act-number identity when needed.

    The session table puts the Act number in a separate numeric cell and does
    not repeat it in the title.  e-Gov's history API uses Japanese numerals, so
    this keeps the source identity comparable without treating the title's
    prose as legal authorization.
    """
    era_match = _ERA_YEAR_RE.search(promulgation_text)
    number_match = re.search(r"[0-9０-９]+", number_text)
    if era_match is None or number_match is None:
        return _clean_text(number_text)
    era = era_match.group(1)
    year = _to_int(era_match.group(2))
    number = _to_int(number_match.group(0))
    return f"{era}{_kanji_number(year)}年法律第{_kanji_number(number)}号"


def _to_int(value: str) -> int:
    return int(value.translate(str.maketrans("０１２３４５６７８９", "0123456789")))


def _kanji_number(value: int) -> str:
    if value < 0 or value > 9999:
        return str(value)
    if value == 0:
        return "零"
    digits = ("零", "一", "二", "三", "四", "五", "六", "七", "八", "九")
    result: list[str] = []
    for place, unit in ((1000, "千"), (100, "百"), (10, "十")):
        quotient, value = divmod(value, place)
        if quotient:
            if quotient != 1:
                result.append(digits[quotient])
            result.append(unit)
    if value:
        result.append(digits[value])
    return "".join(result)


def _fetch_url(url: str, min_interval_seconds: float) -> bytes:
    if min_interval_seconds > 0:
        time.sleep(min_interval_seconds)
    command = [
        "curl",
        "--fail-with-body",
        "--silent",
        "--show-error",
        "--location",
        "--retry",
        "4",
        "--retry-delay",
        "5",
        "--max-time",
        "120",
        "--user-agent",
        "LawVM-Japan/0.2 (+https://www.shugiin.go.jp/)",
        "--",
        url,
    ]
    try:
        result = subprocess.run(
            command,
            check=False,
            capture_output=True,
            timeout=150,
        )
    except subprocess.TimeoutExpired as exc:
        raise JapanNetworkError(
            url=url, reason="House curl process exceeded timeout", detail=str(exc)
        ) from exc
    except OSError as exc:
        raise JapanNetworkError(
            url=url, reason="House curl could not be started", detail=str(exc)
        ) from exc
    if result.returncode != 0:
        raise JapanNetworkError(
            url=url,
            reason=f"House curl exited with status {result.returncode}",
            detail=result.stderr.decode("utf-8", errors="replace"),
        )
    if not result.stdout:
        raise JapanNetworkError(url=url, reason="House response was empty")
    return result.stdout


def _record_failure(
    archive: "Farchive", report: JapanHouseReport, failure: JPFetchFailure
) -> None:
    report.failure_count += 1
    report.failures.append(failure)
    archive.store(
        f"jp://acquisition/japan-house/failure/{report.failure_count:08d}.json",
        _json_bytes(failure.as_dict()),
        storage_class="json",
        metadata={
            "kind": "japan_house_failure",
            "phase": failure.phase,
            "rule_id": failure.rule_id,
        },
    )


def _store_house_report(
    archive: "Farchive", report: JapanHouseReport, *, kind: str
) -> None:
    archive.store(
        "jp://acquisition/japan-house-latest.json",
        _json_bytes(report.as_dict()),
        storage_class="json",
        metadata={"kind": kind},
    )


def _record_unhandled_house_failure(
    archive: "Farchive", report: JapanHouseReport, exc: BaseException
) -> None:
    """Persist a terminal receipt for an exception outside fetch boundaries."""

    _record_failure(
        archive,
        report,
        JPFetchFailure(
            phase="house",
            url="internal://lawvm/japan/house",
            locator="jp://acquisition/japan-house-latest.json",
            rule_id="japan_house_unhandled_exception",
            reason=(
                "the House coordinator raised outside a typed "
                "fetch/parser result"
            ),
            detail=_exception_detail(exc),
            disposition="terminal",
        ),
    )
    report.ended_at = datetime.now(timezone.utc).isoformat()
    _store_house_report(archive, report, kind="japan_house_acquisition_summary")


def _exception_detail(exc: BaseException) -> str:
    detail = str(exc).strip() or "(exception had no message)"
    return f"exception_type={type(exc).__name__}; message={detail[:360]}"[:400]


@dataclass(frozen=True, slots=True)
class _Anchor:
    href: str
    text: str


class _AnchorParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.anchors: list[_Anchor] = []
        self._href: str | None = None
        self._text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "a" or self._href is not None:
            return
        value = next((item for key, item in attrs if key.lower() == "href"), None)
        if value:
            self._href = value
            self._text = []

    def handle_data(self, data: str) -> None:
        if self._href is not None:
            self._text.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "a" and self._href is not None:
            self.anchors.append(_Anchor(self._href, "".join(self._text)))
            self._href = None
            self._text = []


@dataclass(frozen=True, slots=True)
class _Row:
    cells: tuple[str, ...]
    hrefs: tuple[str, ...]


class _TableParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[_Row] = []
        self._cells: list[str] = []
        self._hrefs: list[str] = []
        self._cell_text: list[str] | None = None
        self._row_open = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        lowered = tag.lower()
        if lowered == "tr":
            self._row_open = True
            self._cells = []
            self._hrefs = []
        elif self._row_open and lowered in {"td", "th"}:
            self._cell_text = []
        elif self._row_open and lowered == "a" and self._cell_text is not None:
            value = next((item for key, item in attrs if key.lower() == "href"), None)
            if value:
                self._hrefs.append(value)

    def handle_data(self, data: str) -> None:
        if self._cell_text is not None:
            self._cell_text.append(data)

    def handle_endtag(self, tag: str) -> None:
        lowered = tag.lower()
        if lowered in {"td", "th"} and self._cell_text is not None:
            self._cells.append("".join(self._cell_text))
            self._cell_text = None
        elif lowered == "tr" and self._row_open:
            self.rows.append(_Row(tuple(self._cells), tuple(self._hrefs)))
            self._row_open = False
            self._cells = []
            self._hrefs = []


def _clean_text(value: str) -> str:
    return " ".join(value.replace("\xa0", " ").split())


def _decode_html(raw: bytes) -> str:
    """Decode House HTML using its declared legacy encoding.

    The House pages currently declare Shift_JIS even when the transport header
    is absent.  Keeping the declaration handling here is an acquisition/parser
    concern; it does not infer legal meaning from the decoded surface.
    """
    declaration = re.search(br"charset\s*=\s*[\"']?([A-Za-z0-9._-]+)", raw[:8192], re.I)
    if declaration is None:
        encoding = "utf-8"
    else:
        declared = declaration.group(1).decode("ascii", errors="ignore").lower()
        encoding = "cp932" if declared in {"shift_jis", "sjis", "x-sjis"} else declared
    try:
        return raw.decode(encoding, errors="replace")
    except LookupError:
        return raw.decode("utf-8", errors="replace")


def _json_bytes(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2).encode(
        "utf-8"
    )
