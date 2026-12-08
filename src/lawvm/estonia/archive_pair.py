"""Source binding for explicit, local Riigi Teataja edition comparisons."""

from dataclasses import dataclass
from datetime import date
import sqlite3

from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.estonia.rt_archive import (
    RTArchiveReader,
    RTSourceError,
    act_metadata,
    read_rt_act,
)
from lawvm.estonia.rt_xml import RTExternalAttachmentsUnavailable, require_rt_embedded_attachments


class EEArchivePairError(ValueError):
    """The explicit archived comparison cannot be produced."""


_RT_DATE = compile_classifier_regex(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}(?:Z|[+-](?:(?:0[0-9]|1[0-3]):[0-5][0-9]|14:00))?",
    classifier_id="ee.archive_pair.xml_date",
    enable_prefilter=False,
)


def require_archive_date(value: str, *, subject: str) -> date:
    """Read an ISO calendar date, including an RT XML Schema date offset."""
    try:
        if _RT_DATE.fullmatch(value):
            return date.fromisoformat(value[:10])
    except ValueError as exc:
        raise EEArchivePairError(f"ee_archive_pair_invalid_date: {subject}: {value!r}") from exc
    raise EEArchivePairError(f"ee_archive_pair_invalid_date: {subject}: {value!r}")


@dataclass(frozen=True, slots=True)
class _Edition:
    start: date
    end: date | None  # RT kehtivuseLopp, inclusive


@dataclass(frozen=True, slots=True)
class _ArchivedAct:
    xml: bytes
    group: str
    edition: _Edition | None


@dataclass(frozen=True, slots=True)
class BoundArchivePair:
    group: str
    base_start: date
    oracle_xml: bytes


class ArchiveOnlyRtSources:
    """One attempt's exact archive reads, with no transport or write capability."""

    def __init__(self, archive: RTArchiveReader, *, group: str) -> None:
        self._archive = archive
        self._group = group
        self._acts: dict[str, _ArchivedAct] = {}

    def read_xml(self, akt_viide: str) -> bytes:
        return self._read(akt_viide).xml

    def _read(self, akt_viide: str) -> _ArchivedAct:
        if not akt_viide.isascii() or not akt_viide.isdecimal():
            raise EEArchivePairError(f"ee_archive_pair_invalid_revision: {akt_viide!r}; expected a numeric aktViide")
        if akt_viide in self._acts:
            return self._acts[akt_viide]

        try:
            source = read_rt_act(self._archive, akt_viide)
        except RTSourceError as exc:
            raise EEArchivePairError(f"ee_archive_pair_{exc.kind}: {exc.locator}: {exc.detail}") from exc
        except (OSError, sqlite3.Error) as exc:
            raise EEArchivePairError(f"ee_archive_pair_read_failed: revision {akt_viide}: {exc}") from exc
        url = source.span.locator
        try:
            require_rt_embedded_attachments(source.value, url)
        except RTExternalAttachmentsUnavailable as exc:
            raise EEArchivePairError(str(exc)) from exc

        def metadata(path: str) -> str:
            try:
                return act_metadata(source.value, url, path)
            except RTSourceError as exc:
                raise EEArchivePairError(f"ee_archive_pair_{exc.kind}: {url}: {exc.detail}") from exc

        group = metadata("terviktekstiGrupiID")
        edition = None
        if metadata("tekstiliik") == "terviktekst":
            start = require_archive_date(metadata("kehtivus/kehtivuseAlgus"), subject=f"{akt_viide} start")
            last_day = metadata("kehtivus/kehtivuseLopp")
            end = require_archive_date(last_day, subject=f"{akt_viide} end") if last_day else None
            if end is not None and end < start:
                raise EEArchivePairError(f"ee_archive_pair_invalid_interval: {akt_viide}: {start} through {end}")
            edition = _Edition(start, end)
        act = _ArchivedAct(source.data, group, edition)
        self._acts[akt_viide] = act
        return act

    def require_pair(self, base_id: str, base_xml: bytes, oracle_id: str | None, as_of: str) -> BoundArchivePair:
        """Bind an applicable comparison edition and its same-work base or predecessor."""
        day = require_archive_date(as_of, subject="--as-of")
        if day.isoformat() != as_of or oracle_id is None:
            raise EEArchivePairError("ee_archive_pair_request: supply a YYYY-MM-DD date and comparison aktViide")
        base = self._read(base_id)
        oracle = self._read(oracle_id)
        if base.xml != base_xml:
            raise EEArchivePairError(f"ee_archive_pair_base_mismatch: {base_id}: planner input is not the archived base")
        for akt_viide, act in ((base_id, base), (oracle_id, oracle)):
            if not self._group or act.group != self._group:
                raise EEArchivePairError(
                    f"ee_archive_pair_group_mismatch: {akt_viide}: expected group {self._group}, found {act.group!r}"
                )
        if base.edition is None or oracle.edition is None:
            raise EEArchivePairError("ee_archive_pair_not_editions: base and comparison must be RT terviktekst editions")
        if day < oracle.edition.start or (oracle.edition.end is not None and day > oracle.edition.end):
            raise EEArchivePairError(
                f"ee_archive_pair_inapplicable_edition: {oracle_id} is not in force on {day} "
                f"(valid {oracle.edition.start} through {oracle.edition.end or 'open end'})"
            )
        # Distinct editions need a documented, gap-free handoff from the base.
        if base_id != oracle_id and (
            base.edition.end is None or (oracle.edition.start - base.edition.end).days != 1
        ):
            raise EEArchivePairError(f"ee_archive_pair_nonadjacent_editions: {base_id} does not immediately precede {oracle_id}")
        return BoundArchivePair(self._group, base.edition.start, oracle.xml)
