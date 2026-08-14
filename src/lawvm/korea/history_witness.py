"""Evidence-only verification of legalize-KR revision history snapshots.

The released ``history/<title>.json`` files are useful source footing, but
their mere presence cannot prove that two detail XMLs are adjacent revisions.
This module owns the small, deterministic admission check used by the replay
benchmark: both typed promulgation coordinates must occur exactly once in the
title-scoped history, the matching commit messages must identify that title,
and the two entries must be adjacent.  A failed check remains a typed
residual; it never supplies a partial witness.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol, cast
import unicodedata

from lawvm.korea.observed_state import KoreanObservedState
from lawvm.korea.replay import KoreanRevisionChainWitness


_TITLE_LABELS = frozenset(
    {
        "법률",
        "대통령령",
        "총리령",
        "부령",
        "헌법",
        "조례",
        "규칙",
        "명령",
        "법령명",
    }
)


class KoreanHistoryArchive(Protocol):
    """Read-only archive seam required by history verification."""

    def get(self, locator: str, *, at: datetime | None = None) -> bytes | None: ...


class KoreanHistoryWitnessStatus(StrEnum):
    MISSING = "missing"
    VERIFIED = "verified"
    UNRESOLVED = "unresolved"
    AMBIGUOUS = "ambiguous"


@dataclass(frozen=True, slots=True)
class _HistoryDocument:
    """Parsed source-only history document retained by the bounded cache."""

    revisions: tuple["_HistoryRevision", ...]
    reason: str
    source_snippet: str
    sha256: str
    byte_length: int


class KoreanHistoryWitnessCache:
    """Per-run parsed-history cache for corpus-scale adjacent-pair replay.

    A law can have hundreds of adjacent detail pairs but one title-scoped
    history JSON.  Cache only its typed revisions and digest—not the raw bytes—
    so the benchmark does not retain a second copy of every history document.
    The cache is deliberately owned by one benchmark run; it never becomes a
    process-global semantic source.
    """

    def __init__(self) -> None:
        self._documents: dict[str, _HistoryDocument] = {}
        self._missing_locators: set[str] = set()

    def refresh_missing(self) -> None:
        """Forget negative lookups after a live archive gains new files.

        A mirror may populate ``history/*.json`` while a long replay
        benchmark is already running.  Negative lookup caching is useful for
        a static archive, but retaining it forever would make that run blind
        to a newly stored witness.  The benchmark calls this small seam only
        when its bounded archive-locator refresh observes a count change;
        parsed documents remain cached and are never reinterpreted.
        """

        self._missing_locators.clear()

    def resolve(
        self,
        archive: KoreanHistoryArchive,
        pre_state: KoreanObservedState,
        post_state: KoreanObservedState,
    ) -> KoreanHistoryWitnessResolution:
        return _resolve_korean_revision_chain_witness(
            archive,
            pre_state,
            post_state,
            document_cache=self._documents,
            missing_locators=self._missing_locators,
        )


@dataclass(frozen=True, slots=True)
class KoreanHistoryWitnessResolution:
    """Typed result of one title-scoped history admission check."""

    status: KoreanHistoryWitnessStatus
    history_locator: str
    witness: KoreanRevisionChainWitness | None = None
    reason: str = ""
    source_snippet: str = ""
    locator_rule_id: str = "kr.history.locator_exact.v1"

    def __post_init__(self) -> None:
        if not self.history_locator:
            raise ValueError("KoreanHistoryWitnessResolution.history_locator is required")
        if len(self.source_snippet) > 400:
            raise ValueError("KoreanHistoryWitnessResolution.source_snippet must be <= 400 characters")
        if not self.locator_rule_id:
            raise ValueError("KoreanHistoryWitnessResolution.locator_rule_id is required")
        if self.status is KoreanHistoryWitnessStatus.VERIFIED and self.witness is None:
            raise ValueError("verified history resolution requires a witness")
        if self.status is not KoreanHistoryWitnessStatus.VERIFIED and self.witness is not None:
            raise ValueError("non-verified history resolution cannot carry a witness")


@dataclass(frozen=True, slots=True)
class _HistoryRevision:
    index: int
    title: str
    promulgation_date: str
    promulgation_number: str
    message: str


def history_locator_for_title(title: str) -> str:
    """Return the release-cache locator for one exact law title."""

    if not title.strip():
        raise ValueError("history title must not be blank")
    # Legalize's published filename grammar canonicalizes the middle dot
    # used by some law.go.kr titles (U+00B7) to U+318D before writing
    # ``history/{title}.json``.  This is a source-locator normalization only;
    # it never changes the observed legal title or grants replay authority.
    normalized = _normalized_title(title).replace("·", "ㆍ")
    return f"kr://legalize/cache/history/{normalized}.json"


def _normalized_title(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).replace("·", "ㆍ").split())


def _title_key(value: str) -> str:
    """Normalize only the witnessed Legalize title-spacing variation.

    Detail XML uses the law.go.kr compact title (``법시행령``), while some
    released history files use the repository display title (``법 시행령``).
    This key is used for evidence matching only; it never changes an observed
    legal title or grants replay authority.
    """

    normalized = _normalized_title(value)
    for spaced, compact in (
        ("법률 시행령", "법률시행령"),
        ("법률 시행규칙", "법률시행규칙"),
        ("법 시행령", "법시행령"),
        ("법 시행규칙", "법시행규칙"),
    ):
        if normalized.endswith(spaced):
            return normalized[: -len(spaced)] + compact
        for separator in (" (", "("):
            marker = spaced + separator
            if marker in normalized and normalized.endswith(")"):
                prefix, suffix = normalized.rsplit(marker, 1)
                return prefix + compact + separator + suffix
    return normalized


def _history_locator_candidates(title: str) -> tuple[tuple[str, str], ...]:
    """Return exact and explicitly witnessed filename variants.

    Legalize history releases contain both compact titles and the display
    spelling for parent-law 시행령/시행규칙 files.  The variants are a closed
    source-locator rule, not an open-ended search fallback.
    """

    normalized = _normalized_title(title).replace("·", "ㆍ")
    values: list[tuple[str, str]] = [
        (f"kr://legalize/cache/history/{normalized}.json", "kr.history.locator_exact.v1")
    ]
    for compact, spaced in (
        ("법률시행령", "법률 시행령"),
        ("법률시행규칙", "법률 시행규칙"),
        ("법시행령", "법 시행령"),
        ("법시행규칙", "법 시행규칙"),
    ):
        if compact not in normalized:
            continue
        if not normalized.endswith(compact):
            continue
        variant = normalized[: -len(compact)] + spaced
        candidate = f"kr://legalize/cache/history/{variant}.json"
        if candidate not in {locator for locator, _ in values}:
            values.append((candidate, "kr.history.locator_suffix_spacing.v1"))
    return tuple(values)


def _date_coordinate(value: str) -> str:
    digits = "".join(character for character in value if character.isdigit())
    return digits if len(digits) == 8 else ""


def _message_fields(message: str) -> tuple[str, str, str]:
    title = ""
    date = ""
    number = ""
    for raw_line in message.splitlines():
        line = raw_line.strip()
        # Legalize commit messages put the title on the first line and the
        # promulgation coordinates together on one pipe-delimited line, e.g.
        # ``공포일자: 2026-03-17 | 공포번호: 12345``.  Keep accepting the
        # older one-field-per-line form because released history snapshots can
        # span pipeline generations.
        for field in (segment.strip() for segment in line.split("|")):
            key, separator, value = field.partition(":")
            if not separator:
                continue
            value = value.strip().strip('"')
            if key in _TITLE_LABELS and value:
                title = value
            elif key == "공포일자" and value:
                date = _date_coordinate(value)
            elif key == "공포번호" and value:
                number = value
    return title, date, number


def _direct_history_field(row: Mapping[str, object], keys: tuple[str, ...]) -> str:
    """Read one explicit Legalize cache scalar without widening JSON shape."""

    for key in keys:
        value = row.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
        if isinstance(value, int) and not isinstance(value, bool):
            return str(value)
    return ""


def _parse_history(raw: bytes) -> tuple[tuple[_HistoryRevision, ...], str, str]:
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        return (), "history_json_invalid", str(exc)[:400]
    if not isinstance(payload, list):
        return (), "history_json_not_list", str(type(payload).__name__)
    revisions: list[_HistoryRevision] = []
    for index, row in enumerate(payload):
        if not isinstance(row, Mapping):
            return (), "history_revision_row_invalid", str(row)[:400]
        row_map = cast(Mapping[str, object], row)
        commit = row_map.get("commit")
        if not isinstance(commit, Mapping):
            # Released Legalize-KR cache snapshots use a compact provider row
            # rather than GitHub's commit envelope.  This is still an
            # evidence-only history source: all three coordinates are read
            # from named fields and adjacency continues to depend on the
            # published row order.  Do not infer a missing field from a
            # neighbouring row or from the detail XML.
            direct_title = _direct_history_field(
                row_map,
                ("법령명한글", "법령명_한글", "법령명한글명"),
            )
            direct_date = _direct_history_field(row_map, ("공포일자",))
            direct_number = _direct_history_field(row_map, ("공포번호",))
            if direct_title or direct_date or direct_number:
                if not direct_title or not direct_date or not direct_number:
                    return (), "history_revision_coordinate_missing", str(row)[:400]
                date = _date_coordinate(direct_date)
                if not date:
                    return (), "history_revision_coordinate_missing", str(row)[:400]
                revisions.append(
                    _HistoryRevision(
                        index=index,
                        title=direct_title,
                        promulgation_date=date,
                        promulgation_number=direct_number,
                        message=(
                            f"법령명한글: {direct_title}\n"
                            f"공포일자: {date}\n"
                            f"공포번호: {direct_number}"
                        ),
                    )
                )
                continue
            return (), "history_revision_commit_missing", str(row)[:400]
        commit_map = cast(Mapping[str, object], commit)
        message = commit_map.get("message")
        if not isinstance(message, str) or not message.strip():
            return (), "history_revision_message_missing", str(row)[:400]
        title, date, number = _message_fields(message)
        if not title or not date or not number:
            return (), "history_revision_coordinate_missing", message[:400]
        revisions.append(
            _HistoryRevision(
                index=index,
                title=title,
                promulgation_date=date,
                promulgation_number=number,
                message=message,
            )
        )
    return tuple(revisions), "", ""


def _history_document(raw: bytes) -> _HistoryDocument:
    revisions, reason, source_snippet = _parse_history(raw)
    return _HistoryDocument(
        revisions=revisions,
        reason=reason,
        source_snippet=source_snippet,
        sha256=hashlib.sha256(raw).hexdigest(),
        byte_length=len(raw),
    )


def _candidate_titles(pre_state: KoreanObservedState, post_state: KoreanObservedState) -> tuple[str, ...]:
    titles: list[str] = []
    title_keys: set[str] = set()
    for state in (post_state, pre_state):
        identity = state.identity
        if identity is not None and identity.title and _title_key(identity.title) not in title_keys:
            titles.append(identity.title)
            title_keys.add(_title_key(identity.title))
    return tuple(titles)


def _title_matches(revision_title: str, candidate_titles: set[str]) -> bool:
    normalized = _title_key(revision_title)
    return any(
        normalized == candidate
        or normalized.startswith(f"{candidate} (")
        or normalized.startswith(f"{candidate}(")
        for candidate in candidate_titles
    )


def _verify_document(
    document: _HistoryDocument,
    *,
    history_locator: str,
    locator_rule_id: str,
    pre_state: KoreanObservedState,
    post_state: KoreanObservedState,
) -> KoreanHistoryWitnessResolution:
    if document.reason:
        return KoreanHistoryWitnessResolution(
            status=KoreanHistoryWitnessStatus.UNRESOLVED,
            history_locator=history_locator,
            reason=document.reason,
            source_snippet=document.source_snippet,
            locator_rule_id=locator_rule_id,
        )
    pre_identity = pre_state.identity
    post_identity = post_state.identity
    if pre_identity is None or post_identity is None:
        return KoreanHistoryWitnessResolution(
            status=KoreanHistoryWitnessStatus.UNRESOLVED,
            history_locator=history_locator,
            reason="history_state_identity_missing",
            locator_rule_id=locator_rule_id,
        )
    pre_matches = tuple(
        revision
        for revision in document.revisions
        if revision.promulgation_date == _date_coordinate(pre_identity.promulgation_date)
        and revision.promulgation_number == pre_identity.promulgation_number.strip()
    )
    post_matches = tuple(
        revision
        for revision in document.revisions
        if revision.promulgation_date == _date_coordinate(post_identity.promulgation_date)
        and revision.promulgation_number == post_identity.promulgation_number.strip()
    )
    if len(pre_matches) != 1 or len(post_matches) != 1:
        return KoreanHistoryWitnessResolution(
            status=KoreanHistoryWitnessStatus.UNRESOLVED,
            history_locator=history_locator,
            reason="history_revision_coordinate_not_unique",
            source_snippet=(pre_matches[0].message if pre_matches else post_matches[0].message if post_matches else "")[:400],
            locator_rule_id=locator_rule_id,
        )
    pre_revision = pre_matches[0]
    post_revision = post_matches[0]
    candidate_titles = {_title_key(title) for title in _candidate_titles(pre_state, post_state)}
    if not candidate_titles or any(
        not _title_matches(revision.title, candidate_titles)
        for revision in (pre_revision, post_revision)
    ):
        return KoreanHistoryWitnessResolution(
            status=KoreanHistoryWitnessStatus.UNRESOLVED,
            history_locator=history_locator,
            reason="history_revision_title_mismatch",
            source_snippet=(post_revision.message or pre_revision.message)[:400],
            locator_rule_id=locator_rule_id,
        )
    if abs(pre_revision.index - post_revision.index) != 1:
        return KoreanHistoryWitnessResolution(
            status=KoreanHistoryWitnessStatus.UNRESOLVED,
            history_locator=history_locator,
            reason="history_revisions_not_adjacent",
            source_snippet=(post_revision.message or pre_revision.message)[:400],
            locator_rule_id=locator_rule_id,
        )
    return KoreanHistoryWitnessResolution(
        status=KoreanHistoryWitnessStatus.VERIFIED,
        history_locator=history_locator,
        locator_rule_id=locator_rule_id,
        witness=KoreanRevisionChainWitness(
            pre_locator=pre_state.source_locator,
            post_locator=post_state.source_locator,
            history_locator=history_locator,
            sha256=document.sha256,
            byte_length=document.byte_length,
            normalization_rule_id=locator_rule_id,
        ),
    )


def _verify_candidate(
    raw: bytes,
    *,
    history_locator: str,
    locator_rule_id: str,
    pre_state: KoreanObservedState,
    post_state: KoreanObservedState,
) -> KoreanHistoryWitnessResolution:
    """Parse and verify one uncached history response."""

    return _verify_document(
        _history_document(raw),
        history_locator=history_locator,
        locator_rule_id=locator_rule_id,
        pre_state=pre_state,
        post_state=post_state,
    )


def _resolve_korean_revision_chain_witness(
    archive: KoreanHistoryArchive,
    pre_state: KoreanObservedState,
    post_state: KoreanObservedState,
    *,
    document_cache: dict[str, _HistoryDocument] | None = None,
    missing_locators: set[str] | None = None,
) -> KoreanHistoryWitnessResolution:
    """Admit one history witness only after exact coordinate adjacency proof."""

    titles = _candidate_titles(pre_state, post_state)
    if not titles:
        return KoreanHistoryWitnessResolution(
            status=KoreanHistoryWitnessStatus.UNRESOLVED,
            history_locator="kr://legalize/cache/history/<missing-title>.json",
            reason="history_title_missing",
        )
    candidates: list[KoreanHistoryWitnessResolution] = []
    for title in titles:
        for locator, locator_rule_id in _history_locator_candidates(title):
            if missing_locators is not None and locator in missing_locators:
                continue
            document = document_cache.get(locator) if document_cache is not None else None
            if document is None:
                raw = archive.get(locator)
                if raw is None:
                    if missing_locators is not None:
                        # Missing exact locators are common for the compact
                        # detail spelling; remember that negative lookup so a
                        # long revision chain does not repeat the same archive
                        # query for every adjacent pair.
                        missing_locators.add(locator)
                    continue
                document = _history_document(raw)
                if document_cache is not None:
                    document_cache[locator] = document
            if document is not None:
                candidates.append(
                    _verify_document(
                        document,
                        history_locator=locator,
                        locator_rule_id=locator_rule_id,
                        pre_state=pre_state,
                        post_state=post_state,
                    )
                )
    verified = tuple(
        candidate for candidate in candidates if candidate.status is KoreanHistoryWitnessStatus.VERIFIED
    )
    if len(verified) == 1:
        return verified[0]
    if len(verified) > 1:
        return KoreanHistoryWitnessResolution(
            status=KoreanHistoryWitnessStatus.AMBIGUOUS,
            history_locator=verified[0].history_locator,
            reason="history_candidate_ambiguous",
            locator_rule_id=verified[0].locator_rule_id,
        )
    if candidates:
        return candidates[0]
    return KoreanHistoryWitnessResolution(
        status=KoreanHistoryWitnessStatus.MISSING,
        history_locator=history_locator_for_title(titles[0]),
        reason="history_locator_missing",
    )


def resolve_korean_revision_chain_witness(
    archive: KoreanHistoryArchive,
    pre_state: KoreanObservedState,
    post_state: KoreanObservedState,
) -> KoreanHistoryWitnessResolution:
    """Admit one history witness only after exact coordinate adjacency proof."""

    return _resolve_korean_revision_chain_witness(archive, pre_state, post_state)


__all__ = [
    "KoreanHistoryWitnessResolution",
    "KoreanHistoryWitnessStatus",
    "KoreanHistoryWitnessCache",
    "KoreanHistoryArchive",
    "history_locator_for_title",
    "resolve_korean_revision_chain_witness",
]
